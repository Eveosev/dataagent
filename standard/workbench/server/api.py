"""Authenticated loopback HTTP interface. Only fixed, user-scoped commands reach the store."""

import base64
import binascii
import csv
import hmac
import io
import logging
import secrets
import sqlite3
from pathlib import Path
from time import monotonic
from typing import Literal
from urllib.parse import quote

from fastapi import BackgroundTasks, FastAPI, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from pydantic import Field, SecretStr

from dataagent_standard.analysis import Input
from dataagent_standard.duplex_settings import DuplexDraft, DuplexSettings
from dataagent_standard.model_settings import ModelDraft, ModelSettings
from dataagent_standard.planner import Clarify

from . import adaptive, compute, discovery, intent, live, service, sources
from .common import Problem, encode, stop, title
from .conversation import Conversations
from .runtime import LocalRuntime, Runtime

DIST = Path(__file__).resolve().parent.parent / "dist"
LOG = logging.getLogger("dataagent.workbench")
MAX_REQUEST = (sources.MAX_BYTES * 4) // 3 + 500_000


class NewProject(Input):
    name: str = ""
    example: int | None = None


class Rename(Input):
    name: str


class Meaning(Input):
    version: int = Field(gt=0)
    subject: str = Field(default="", max_length=80)
    grain: str = Field(default="", max_length=200)


class DateRule(Input):
    version: int = Field(gt=0)
    field: str | None
    expected: str = Field(min_length=1)


class ReadingRule(Input):
    version: int = Field(gt=0)
    field: str = Field(min_length=1)
    expected: Literal["counter", "period"]
    method: Literal["counter", "period"] | None


class ReaderApproval(Input):
    revision: str = Field(min_length=1, max_length=100)
    fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")
    hint: str = Field(default="", max_length=480)
    sample: str = Field(min_length=1, max_length=1200)


class LocalGrant(Input):
    ticket: str
    fields: list[str] = Field(default_factory=list, max_length=256)
    purpose: str = Field(min_length=1, max_length=250)


class Stage(Input):
    name: str
    data: str
    reader: ReaderApproval | None = None
    password: SecretStr | None = Field(default=None, max_length=1024)
    localHint: str = Field(default="", max_length=480)
    origin: Literal["upload", "fde"] = "upload"
    fields: list[str] = Field(default_factory=list, max_length=256)
    relative: str = Field(default="", max_length=1024)
    purpose: str = Field(default="当前项目的分析与核对", min_length=1, max_length=250)


class FolderChoice(Input):
    location: str = Field(default="", min_length=1, max_length=4096)
    signature: str = Field(default="", pattern=r"^[0-9a-f]{64}$")


class RegistryRead(Input):
    source_id: str
    revision: int
    fields: list[str] = Field(default_factory=list, max_length=256)


class Selection(Input):
    token: str
    mode: Literal["add", "replace", "copy"] = "add"
    expected: dict | None = None


class Relate(Input):
    a: str
    b: str
    key: str
    rightKey: str
    confirm: bool = False
    versions: dict[str, int] | None = None


class Conditions(Input):
    ids: list[str] = Field(min_length=1, max_length=2)
    plan: dict


class Focus(Input):
    turn: str = Field(min_length=1, max_length=80)
    preview: bool = False
    grouped: bool = False
    group: str | None = Field(default=None, max_length=32768)


class Question(Input):
    focus: Focus | None = None
    task: str
    question: str = Field(min_length=1, max_length=10_000)
    ids: list[str] | None = None
    plan: dict | None = None
    versions: dict[str, int] | None = None
    model: bool = False
    replay: str | None = None
    voice: str | None = None


class TaskQuestion(Question):
    reply_to: str | None = Field(default=None, min_length=1, max_length=80)


class Conversation(TaskQuestion):
    requestId: str = Field(pattern=r"^[A-Za-z0-9_-]{8,80}$")
    mode: Literal["auto", "chat", "data"] = "auto"


def csv_export(name, fields, rows):
    buf = io.StringIO(newline="")
    writer = csv.writer(buf)

    def safe(v):
        if isinstance(v, str) and v.lstrip().startswith(("=", "+", "-", "@", "\t", "\r", "\n")):
            try:
                float(v)
            except ValueError:
                return "'" + v
        return v

    writer.writerow(list(map(safe, fields)))
    for r in rows:
        writer.writerow(list(map(safe, r)))
    return Response(
        buf.getvalue().encode("utf-8-sig"),
        media_type="text/csv",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(name + ".csv", safe="")
        },
    )


def page(offset, limit):
    if offset < 0 or not 1 <= limit <= 250:
        stop("页码或每页行数超出范围。")
    return slice(offset, offset + limit)


def preview_work(store, pid, job, data, last=None):
    answer = None
    raw = data.question
    try:
        with store.connect() as db:
            p = store.session(db, pid)
            raw, answer = service.respond(
                p, preview_context=last, **data.model_dump(exclude={"voice", "focus"})
            )
    except (ValueError, RuntimeError, ArithmeticError, OSError, sqlite3.Error) as err:
        LOG.warning("preview failed (%s)", type(err).__name__)
    finally:
        with store.connect(write=True) as db:
            p = store.session(db, pid)
            service.finish_preview(p, job, raw, answer)
            status = db.execute("SELECT status FROM previews WHERE id=?", (job,)).fetchone()[0]
        session = store.sessions.get((pid, data.task))
        if session and status == "ready":
            session.result(job, data.question, answer, data.voice)


def create_app(store, origin, secret, *, runtime: Runtime | None = None):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    store.model = ModelSettings(store.home)
    store.duplex = DuplexSettings(store.home)
    store.sessions = {}
    store.runtime = runtime or LocalRuntime()
    turns = Conversations(store, store.runtime)
    orca = getattr(store, "orca", None)
    hostname = origin.split("//")[1]
    cookie = "da_" + hostname.rsplit(":", 1)[-1]
    csrf = secrets.token_urlsafe(28)

    def authorized(request):
        return request.headers.get("host") == hostname and secrets.compare_digest(
            request.cookies.get(cookie, "").encode(), secret.encode()
        )

    @app.middleware("http")
    async def security(request, call_next):
        headers = request.headers
        if headers.get("host") != hostname or headers.get("origin") not in (None, origin):
            return Response(status_code=403)
        if (
            request.url.path == "/enter"
            and request.method == "GET"
            and (
                orca.redeem(request.query_params.get("key", ""))
                if orca
                else secrets.compare_digest(
                    request.query_params.get("key", "").encode(), secret.encode()
                )
            )
        ):
            response = RedirectResponse("/", status_code=303)
            response.set_cookie(cookie, secret, httponly=True, samesite="strict")
        elif not authorized(request):
            return Response(
                "请使用 DataAgent 启动入口打开。", status_code=403, media_type="text/plain"
            )
        else:
            if request.url.path.startswith("/api/"):
                if orca and request.url.path == "/api/projects":
                    return JSONResponse(
                        {"error": "请在 DataAgent 中打开一个项目文件夹。"}, status_code=403
                    )
                if (
                    headers.get("x-dataagent") != csrf
                    or headers.get("sec-fetch-site") == "cross-site"
                ):
                    return Response(status_code=403)
                if request.method != "GET":
                    length = headers.get("content-length", "")
                    if (
                        not length.isdigit()
                        or len(length) > 10
                        or int(length) > MAX_REQUEST
                        or "transfer-encoding" in headers
                    ):
                        return JSONResponse({"error": "文件或请求过大。"}, status_code=413)
            response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Content-Security-Policy": (
                    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                    "img-src 'self' data: blob:; font-src 'self'; media-src 'self' blob:; "
                    f"connect-src 'self' ws://{hostname}; worker-src 'self' blob:; "
                    "base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'none'"
                ),
            }
        )
        return response

    @app.exception_handler(Problem)
    async def handled(request, exc):
        return JSONResponse(dict(error=str(exc), **exc.info), status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def invalid(request, exc):
        if request.url.path in ("/api/settings/model/test", "/api/settings/model"):
            field = exc.errors()[0]["loc"][-1]
            reason = {
                "base_url": "请填写 HTTPS 服务地址，或使用本机 HTTP 地址。请勿在地址中包含密钥或参数。",
                "api_key": "密钥不能包含空格、换行或非 ASCII 字符。",
                "model": "请填写服务商提供的模型名称。",
            }.get(field, "请检查文本模型配置。")
            return JSONResponse({"error": reason}, status_code=422)
        return JSONResponse({"error": "输入参数不符合要求，请核对后重试。"}, status_code=422)

    @app.exception_handler(sqlite3.Error)
    async def database_error(request, exc):
        LOG.error("Storage error (%s)", type(exc).__name__)
        return JSONResponse(
            {"error": "无法读写本机项目库，请检查可用空间与文件权限。"}, status_code=503
        )

    @app.get("/")
    def index():
        page = (DIST / "index.html").read_text().replace("__DATAAGENT_CSRF__", csrf)
        return Response(page, media_type="text/html")

    @app.get("/web/voice-capture.js")
    def worklet():
        return FileResponse(DIST / "voice-capture.js", media_type="text/javascript")

    @app.get("/static/{name}")
    def static(name: str):
        if name not in {
            "workbench.js",
            "workbench.css",
            "voice-capture.js",
            "icon.svg",
            "notices.txt",
        }:
            stop("不存在。", 404)
        return FileResponse(DIST / name)

    @app.get("/api/state")
    def state(project: str | None = None):
        with store.connect() as db:
            result = store.session(db, project).describe()
            result.update(
                orca=bool(orca),
                runtime={"name": store.runtime.name, "protocol": 1},
                examples=[item["name"] for item in service.sample_info()],
                fde=discovery.VERSION,
                canBind=bool(
                    store.registry
                    and not result["registryName"]
                    and not db.execute(
                        "SELECT 1 FROM projects WHERE registry=?", (str(store.registry),)
                    ).fetchone()
                ),
                model=store.model.state(),
                duplex=store.duplex.state(),
            )
        if orca:
            result["references"] = orca.references(result["assets"])
        return result

    if orca:

        @app.post("/api/{pid}/orca-chat")
        def orca_chat(pid: str):
            if pid != orca.pid:
                stop("当前项目已改变，请刷新后再试。", 409)
            return {"surface": orca.new_chat()}

        @app.post("/api/{pid}/choose-fde")
        def choose_fde(pid: str):
            if pid != orca.pid:
                stop("当前项目已改变，请刷新后再试。", 409)
            selected = orca.choose_fde()
            return register_fde(pid, selected) if selected else None

    @app.post("/api/projects")
    def new_project(item: NewProject):
        with store.connect(write=True) as db:
            pid = (
                service.import_sample(store, db, item.example)
                if item.example is not None
                else store.create_project(db, item.name)
            )
            db.execute("INSERT OR REPLACE INTO prefs VALUES('active',?)", (pid,))
            return {"id": pid}

    @app.post("/api/{pid}/activate")
    def activate(pid: str):
        with store.connect(write=True) as db:
            store.session(db, pid)
            db.execute("INSERT OR REPLACE INTO prefs VALUES('active',?)", (pid,))
        return {"id": pid}

    @app.post("/api/{pid}/layout")
    def layout(pid: str, value: dict):
        text = encode(value)
        if len(text.encode()) > 1_000_000:
            stop("项目布局或草稿过大。")
        with store.connect(write=True) as db:
            db.execute("UPDATE projects SET layout=? WHERE id=?", (text, pid))
        return {"saved": True}

    @app.post("/api/{pid}/rename/{item}")
    def rename(pid: str, item: str, data: Rename):
        name = title(data.name)
        with store.connect(write=True) as db:
            p = store.session(db, pid)
            if item == pid:
                if db.execute(
                    "SELECT id FROM projects WHERE name=? AND id!=?", (name, pid)
                ).fetchone():
                    stop("已有同名项目。")
                db.execute("UPDATE projects SET name=? WHERE id=?", (name, pid))
            elif item in p.assets:
                p.available(item)
                if any(a["name"] == name and a["id"] != item for a in p.assets.values()):
                    stop("已有同名资产。")
                db.execute("UPDATE assets SET name=? WHERE id=? AND project=?", (name, item, pid))
            else:
                p.task(item)
                db.execute("UPDATE tasks SET name=? WHERE id=? AND project=?", (name, item, pid))
        return {"id": item}

    @app.post("/api/{pid}/meaning/{key}")
    def meaning(pid: str, key: str, item: Meaning):
        with store.connect(write=True) as db:
            p = store.session(db, pid)
            p.describe_table(key, item.version, item.subject.strip(), item.grain.strip())
        return {"ok": True}

    @app.post("/api/{pid}/date-rule/{key}")
    def edit_date(pid: str, key: str, item: DateRule):
        with store.connect(write=True) as db:
            p = store.session(db, pid)
            p.change_date_field(key, **item.model_dump())
        return {"ok": True}

    @app.post("/api/{pid}/reading-rule/{key}")
    def edit_rule(pid: str, key: str, item: ReadingRule):
        with store.connect(write=True) as db:
            p = store.session(db, pid)
            p.change_reading_rule(key, **item.model_dump())
        return {"ok": True}

    @app.get("/api/{pid}/lineage/{turn}")
    def lineage(pid: str, turn: str, preview: bool = False):
        with store.connect() as db:
            p = store.session(db, pid)
            _, r = p.entry(turn, preview)
            return {key: p.metadata_for(key, version) for key, version in r["versions"].items()}

    def parse_file(pid, item):
        # Validate project and path before any model use; don't hold a DB
        # transaction during parsing, network calls or retries.
        with store.connect() as db:
            store.session(db, pid)
        if item.relative:
            parts = item.relative.split("/")
            if (
                item.origin != "fde"
                or parts[-1] != item.name
                or any(
                    not name or name.startswith(".") or "\\" in name or "\x00" in name
                    for name in parts
                )
            ):
                stop("来源相对位置不合法。")
        try:
            data = base64.b64decode(item.data, validate=True)
        except (ValueError, binascii.Error):
            stop("文件传输不完整。")
        password = item.password.get_secret_value() if item.password else ""
        if item.reader and (password or item.localHint):
            stop("请单独确认本次读取范围。")
        result = adaptive.prepare(store, item.name, data, item.reader, password=password)
        if item.localHint and not password and result[2]:
            from .retry import try_local

            asset = try_local(store.host, item.name, data, item.localHint)
            if asset:
                return [asset], [], None
        return result

    def grant_local(asset, relative, fields, purpose):
        result = discovery.project_local(store.host, asset, fields, purpose)
        if relative:
            result["receipt"]["selectedPath"] = relative
        return result

    @app.post("/api/{pid}/prepare")
    def prepare(pid: str, item: Stage):
        try:
            assets, skipped, reader = parse_file(pid, item)
        except Problem as exc:
            if exc.info.get("modelIssue"):
                return {
                    "items": [],
                    "reader": None,
                    "skipped": [],
                    "modelIssue": True,
                    "error": str(exc),
                }
            if exc.info.get("passwordRequired"):
                return {
                    "items": [],
                    "reader": None,
                    "skipped": [],
                    "passwordRequired": True,
                    "error": str(exc),
                }
            if not exc.info.get("unreadable"):
                raise
            # A readable result and an inconclusive parser run are both valid
            # outcomes of preparation. Neither confirms an import.
            return {"items": [], "reader": None, "skipped": [], "unreadable": str(exc)}
        if item.origin == "fde":
            # Temporary tickets reveal only schema. An FDE read is a separate
            # action and returns its own import token for the approved fields.
            items = []
            try:
                for asset in assets:
                    ticket = store.ungranted.put(pid, {"asset": asset, "relative": item.relative})
                    items.append(
                        {
                            "ticket": ticket,
                            "name": asset["name"],
                            "type": asset["type"],
                            "sheet": asset.get("sheet"),
                            "count": asset["count"],
                            "fields": asset["headers"] if asset["type"] == "table" else [],
                            "reader": asset.get("reader"),
                        }
                    )
            except Problem:
                store.ungranted.discard(pid, [x["ticket"] for x in items])
                raise
        else:
            with store.connect() as db:
                items = store.session(db, pid).stage(assets)
        return {"items": items, "reader": reader, "skipped": skipped}

    @app.post("/api/{pid}/grant-local")
    def grant(pid: str, item: LocalGrant):
        selected = store.ungranted.get(pid, item.ticket)
        asset = grant_local(selected["asset"], selected["relative"], item.fields, item.purpose)
        with store.connect() as db:
            return store.session(db, pid).stage([asset])

    @app.post("/api/{pid}/stage")
    def stage(pid: str, item: Stage):
        # Compatibility for existing clients that already supply a projection.
        assets, skipped, reader = parse_file(pid, item)
        if not assets:
            stop(reader["reason"], 422)
        if item.origin == "fde":
            assets = [grant_local(a, item.relative, item.fields, item.purpose) for a in assets]
        with store.connect() as db:
            staged = store.session(db, pid).stage(assets)
            if skipped:
                staged[0]["skippedSheets"] = skipped
            return staged

    @app.post("/api/{pid}/discard")
    def discard(pid: str, items: list[str]):
        store.staging.discard(pid, items)
        store.ungranted.discard(pid, items)
        return {"ok": True}

    @app.post("/api/{pid}/import")
    def persist(pid: str, items: list[Selection]):
        if not 1 <= len(items) <= 100 or len({x.token for x in items}) != len(items):
            stop("请选择 1 到 100 项资料。")
        result = []
        with store.connect(write=True) as db:
            p = store.session(db, pid)
            for item in items:
                asset = store.staging.get(pid, item.token)
                key, status = p.store_snapshot(asset, item.mode, item.expected)
                result.append({"id": key, "status": status})
        store.staging.discard(pid, [x.token for x in items])
        return result

    @app.post("/api/{pid}/bind")
    def bind(pid: str, folder: FolderChoice | None = None):
        root = store.registry
        if folder and (folder.location or folder.signature):
            expected = hmac.digest(
                secret.encode(), (pid + "\0" + folder.location).encode(), "sha256"
            ).hex()
            if not store.desktop or not secrets.compare_digest(expected, folder.signature):
                stop("请从本项目的目录选择器连接 FDE。", 403)
            try:
                root = Path(folder.location).resolve(strict=True)
            except (OSError, ValueError, RuntimeError):
                stop("无法打开所选位置，请确认项目目录。")
        return register_fde(pid, root)

    def register_fde(pid, root):
        if not root:
            stop("当前没有可以绑定的 FDE 目录。", 409)
        if not (root / ".fde").is_dir() or (root / ".fde").is_symlink():
            stop("请选择包含 .fde 的已登记项目。仅导入文件时可以使用「选择文件夹」。")
        cards = discovery.discover(root)
        with store.connect(write=True) as db:
            p = store.session(db, pid)
            if (
                p.row["registry"]
                or db.execute("SELECT 1 FROM projects WHERE registry=?", (str(root),)).fetchone()
            ):
                stop("这个项目或目录已有绑定。为隔离项目，请选择尚未绑定的目录。", 409)
            db.execute("UPDATE projects SET registry=? WHERE id=?", (str(root), pid))
            return cards

    @app.post("/api/{pid}/disconnect")
    def disconnect(pid: str):
        with store.connect(write=True) as db:
            store.session(db, pid)
            db.execute("UPDATE projects SET registry=NULL WHERE id=?", (pid,))
        return {"disconnected": True}

    @app.get("/api/{pid}/registry")
    def registry(pid: str):
        with store.connect() as db:
            return store.session(db, pid).cards()

    @app.post("/api/{pid}/read")
    def read(pid: str, item: RegistryRead):
        with store.connect() as db:
            p = store.session(db, pid)
            if not p.cards():
                stop("当前项目没有已授权的 FDE 目录。", 403)
            return p.stage(discovery.from_registry(p.host, p.registry_root, **item.model_dump()))

    @app.post("/api/{pid}/revoke/{key}")
    def revoke(pid: str, key: str):
        with store.connect(write=True) as db:
            p = store.session(db, pid)
            if p.available(key)["origin"] != "fde":
                stop("只能撤销 FDE 来源授权。")
            db.execute("UPDATE assets SET revoked=1 WHERE id=? AND project=?", (key, pid))
        return {"revoked": True}

    @app.post("/api/{pid}/relation")
    def relation(pid: str, item: Relate):
        with store.connect(write=item.confirm) as db:
            return store.session(db, pid).relate(
                item.a, item.b, item.key, item.rightKey, item.confirm, item.versions
            )

    @app.post("/api/{pid}/unlink/{edge}")
    def unlink(pid: str, edge: str):
        with store.connect(write=True) as db:
            store.session(db, pid).unlink(edge)
        return {"ok": True}

    @app.get("/api/{pid}/asset/{key}")
    def asset(
        pid: str,
        key: str,
        version: int | None = None,
        offset: int = 0,
        limit: int = 100,
        q: str = "",
        export: bool = False,
    ):
        section = page(offset, limit)
        with store.connect() as db:
            p = store.session(db, pid)
            a = p.load(key, version)
            data = a.get("rows", [])
            fields = ["原始位置", *a.get("headers", [])]
            if a["type"] == "doc":
                data = [[line] for line in a["lines"]]
                fields = ["原始位置", "原文"]
            if a["type"] == "schema":
                data = a["cols"]
                fields = ["序号", "字段", "声明"]
            if a["type"] == "report":
                stop("请打开成果查看对应的分析记录。")
            anchors = a.get("anchors") or [str(i + 1) for i in range(len(data))]
            ids = [
                i
                for i, r in enumerate(data)
                if not q or any(q.casefold() in x.casefold() for x in r)
            ]

            def row(i):
                return [anchors[i], *data[i]]

            if export:
                return csv_export(a["name"], fields, (row(i) for i in ids))
            meta = {
                k: a.get(k)
                for k in (
                    "name",
                    "type",
                    "version",
                    "count",
                    "columns",
                    "warnings",
                    "receipt",
                    "file",
                )
            }
            return {
                "total": len(ids),
                "offset": offset,
                "fields": fields,
                "rows": [row(i) for i in ids[section]],
                "meta": meta,
            }

    @app.post("/api/{pid}/tasks")
    def new_task(pid: str):
        with store.connect(write=True) as db:
            return {"id": store.session(db, pid).new_task()}

    @app.post("/api/{pid}/archive/{tid}")
    def archive(pid: str, tid: str, archived: bool = True):
        with store.connect(write=True) as db:
            p = store.session(db, pid)
            p.task(tid)
            db.execute(
                "UPDATE tasks SET archived=? WHERE id=? AND project=?", (int(archived), tid, pid)
            )
        return {"archived": archived}

    @app.post("/api/{pid}/coverage")
    def coverage(pid: str, item: Conditions):
        if len(set(item.ids)) != len(item.ids):
            stop("请为关联选择两份不同的资料。")
        with store.connect() as db:
            p = store.session(db, pid)
            space = p.space(item.ids)
            try:
                return compute.coverage(space, intent.validate(item.plan))
            except Problem as exc:
                if exc.status != 400:
                    raise
                return {"issue": str(exc)}

    @app.post("/api/{pid}/conversation")
    def conversation(pid: str, item: Conversation):
        return StreamingResponse(turns.begin(pid, item), media_type="application/x-ndjson")

    @app.post("/api/{pid}/conversation/{request_id}/cancel")
    def cancel_turn(pid: str, request_id: str):
        return turns.cancel(pid, request_id)

    @app.post("/api/{pid}/ask")
    def ask(pid: str, item: TaskQuestion):
        with store.connect() as db:
            p = store.session(db, pid)
            previous = db.execute(
                "SELECT id FROM turns WHERE task=? ORDER BY rowid DESC LIMIT 1", (item.task,)
            ).fetchone()
            picked = service.selected_context(p, item.task, item.question, item.focus)
            raw, answer = service.respond(
                p, preview_context=picked, **item.model_dump(exclude={"voice", "focus"})
            )
        with store.connect(write=True) as db:
            p = store.session(db, pid)
            latest = db.execute(
                "SELECT id FROM turns WHERE task=? ORDER BY rowid DESC LIMIT 1", (item.task,)
            ).fetchone()
            if latest != previous:
                stop("这条任务刚有新回答，请重新核对追问上下文。", 409)
            return {"id": service.append(p, item.task, raw, answer)}

    @app.post("/api/{pid}/save/{turn}")
    def save(pid: str, turn: str, item: Rename):
        with store.connect(write=True) as db:
            return {"id": service.save_report(store.session(db, pid), turn, item.name)}

    @app.get("/api/{pid}/proof/{turn}")
    def proof(
        pid: str,
        turn: str,
        group: str | None = None,
        empty: bool = False,
        offset: int = 0,
        limit: int = 60,
        preview: bool = False,
        export: bool = False,
        summary: bool = False,
    ):
        section = page(offset, limit)
        with store.connect() as db:
            p = store.session(db, pid)
            _, answer = p.entry(turn, preview)
            if summary and export:
                if "table" in answer:
                    return csv_export(answer["title"], answer["table"]["h"], answer["table"]["r"])
                if answer["kind"] == "quotes":
                    return csv_export(
                        answer["title"],
                        ["资料", "位置", "原文"],
                        (
                            [p.available(x["k"])["name"], x["locator"], x["line"]]
                            for x in answer["hits"]
                        ),
                    )
                if answer["kind"] != "analysis":
                    stop("这次回答没有可导出的统计结果。")
                plan = intent.validate(answer["plan"])
                return csv_export(
                    answer["title"],
                    [plan.group or "范围", plan.measure, "记录数", "有效数"],
                    ([x["label"], x["v"], x["n"], x["valid"]] for x in answer.get("values", [])),
                )
            if answer["kind"] not in ("analysis", "empty"):
                stop("此回答没有可回查的数据行。")
            space = p.space(answer["ids"], answer)
            fields, rows, original = compute.evidence(
                space, intent.validate(answer["plan"]), group, empty or group is not None
            )
            if export:
                return csv_export(answer["title"] + " · 明细", fields, map(original, rows))
            return {
                "total": len(rows),
                "offset": offset,
                "fields": fields,
                "rows": list(map(original, rows[section])),
                "split": len(space.sources[0]["headers"]) + 1 if len(space.sources) > 1 else 0,
            }

    @app.post("/api/{pid}/preview")
    def preview(pid: str, item: Question, background: BackgroundTasks):
        if item.model:
            stop("实时预览使用本机计算。")
        with store.connect(write=True) as db:
            p = store.session(db, pid)
            last = service.selected_context(
                p, item.task, item.question, item.focus
            ) or service.preview_context(p, item.task)
            job = service.start_preview(p, item.task, item.question)
        background.add_task(preview_work, store, pid, job, item, last)
        return {"id": job}

    @app.post("/api/{pid}/adopt/{job}")
    def adopt(pid: str, job: str):
        with store.connect(write=True) as db:
            return {"id": service.adopt_preview(store.session(db, pid), job)}

    @app.post("/api/{pid}/cancel/{job}")
    def cancel(pid: str, job: str):
        with store.connect(write=True) as db:
            db.execute(
                """UPDATE previews SET status='cancelled',question='',answer=NULL WHERE project=? AND id=?
                       AND status IN ('running','ready','interrupted')""",
                (pid, job),
            )
        return {"ok": True}

    def configure(target, draft):
        try:
            return target.save(draft)
        except (ValueError, OSError):
            stop("无法保存配置，请核对地址、协议、模型名和密钥。")

    @app.post("/api/settings/model/test")
    def test_model(item: ModelDraft):
        # Resolve unsaved values and reuse a key only for the exact saved service.
        # Never include a project, past messages, file samples or the provider's reply.
        try:
            connection = store.model.resolve(item)
        except ValueError:
            return {"ok": False, "error": "配置已变化或无法沿用原密钥，请重新打开设置并核对密钥。"}
        start = monotonic()
        try:
            intent.complete(connection, "连接测试。请只回复 OK。")
        except Clarify as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "elapsedMs": round((monotonic() - start) * 1000)}

    @app.post("/api/settings/model")
    def model(item: ModelDraft):
        return configure(store.model, item)

    @app.post("/api/settings/duplex")
    def duplex(item: DuplexDraft):
        return configure(store.duplex, item)

    @app.websocket("/api/{pid}/live/{tid}/voice")
    async def socket(peer: WebSocket, pid: str, tid: str):
        if not authorized(peer) or peer.headers.get("origin") != origin:
            await peer.close(code=1008)
            return
        await live.connect(peer, store, pid, tid)

    return app
