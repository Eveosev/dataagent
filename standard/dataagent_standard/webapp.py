"""Single-user HTTP boundary. Authenticate before reading any upload or user data."""

import asyncio
import hashlib
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from tempfile import TemporaryFile
from typing import Annotated, Literal

from fastapi import FastAPI, Query, Request, Response, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import Field, StringConstraints, ValidationError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .analysis import Input, Plan, visualize
from .chat_transport import chat_probe
from .duplex_settings import DuplexConnection, DuplexDraft, DuplexTarget
from .exports import csv_report, html_report, knowledge_zip
from .intake import MAX_BYTES, SelectTable, is_workbook
from .model_settings import ModelAddress, ModelDraft
from .planner import complete
from .plugins import ROOT, MintTools
from .realtime import Sessions, router
from .voice_api import voice_socket
from .voice_gateway import open_gateway
from .workbook_api import Reviews
from .workbook_api import router as workbook_router
from .workspace import Conflict, Missing, Workspace

Question = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
MetricName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48)]
Id = Annotated[str, StringConstraints(pattern="^[a-f0-9]{32}$")]


class Auth(Input):
    token: str = Field(max_length=512)


class Ask(Input):
    question: Question
    parent: Id | None = None
    model: bool = False
    model_revision: str | None = None


class ClearModel(Input):
    revision: str | None = None


class Analyze(Input):
    question: Question
    plan: Plan
    method: Literal["local", "editor", "model"] = "editor"
    parent: Id | None = None


class SetPin(Input):
    pinned: bool


class Revision(Input):
    name: MetricName
    expected: int = Field(ge=0)


class Confirmation(Revision):
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
    unit: str = Field(default="", max_length=16)


def error(status, message, **items):
    return JSONResponse({"detail": message, **items}, status_code=status)


def download(data, mime, name):
    return Response(
        data, media_type=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


def create_app(home: Path, token: str, *, demo=True, allowed_host=None):
    home = Path(home)
    if not token or not token.isascii() or len(token) < 32:
        raise ValueError("启动凭据需至少 32 个 ASCII 字符")
    session = secrets.token_urlsafe(40)
    cookie = "da_" + hashlib.sha256(str(home.resolve()).encode()).hexdigest()[:12]

    @asynccontextmanager
    async def lifespan(app):
        with MintTools() as host:
            app.state.library = Workspace(home, host, demo=demo)
            app.state.analysis = Sessions(app.state.library)
            app.state.reviews = Reviews(app.state.library)
            if callback := getattr(app.state, "when_ready", None):
                asyncio.get_running_loop().call_later(0.3, callback)
            try:
                yield
            finally:
                app.state.reviews.close()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.include_router(router)
    app.include_router(workbook_router)
    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1", "localhost", *([allowed_host] if allowed_host else [])],
    )

    def library():
        return app.state.library

    @app.middleware("http")
    async def boundary(request, call_next):
        path = request.url.path
        origin = request.headers.get("origin")
        if (origin and origin != f"{request.url.scheme}://{request.url.netloc}") or (
            request.headers.get("sec-fetch-site") == "cross-site" and path.startswith("/api/")
        ):
            return error(403, "仅允许同源访问")
        if request.method == "DELETE":
            if request.headers.get("content-length", "0") != "0" or request.headers.get(
                "transfer-encoding"
            ):
                return error(413, "结束会话不接受请求体")
        elif request.method not in ("GET", "HEAD"):
            try:
                length = int(request.headers.get("content-length", "-1"))
            except ValueError:
                length = -1
            upload = path == "/api/sources" and request.method == "POST"
            excel = upload and is_workbook(request.query_params.get("name", ""))
            transfer = request.headers.get("transfer-encoding", "").lower()
            streamed = excel and "content-length" not in request.headers and transfer == "chunked"
            if not streamed and (length < 0 or transfer):
                return error(413, "请提供明确的请求长度")
            if upload and not excel and length > MAX_BYTES:
                return error(413, "此格式的文件不能超过 8 MiB")
            if not upload and length > 64 * 1024:
                return error(413, "请求内容过大")
            if (
                path != "/api/sources"
                and request.headers.get("content-type", "").split(";")[0] != "application/json"
            ):
                return error(415, "需要 JSON 请求")
        if path.startswith("/api/") and path != "/api/auth":
            supplied = request.cookies.get(cookie, "")
            if not secrets.compare_digest(supplied.encode(), session.encode()):
                return error(401, "请用本次启动链接进入工作区")
        response = await call_next(request)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Content-Security-Policy": "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
            }
        )
        return response

    @app.exception_handler(SelectTable)
    async def tables(request, exc):
        return error(409, str(exc), tables=exc.tables)

    @app.exception_handler(Missing)
    async def missing(request, exc):
        return error(404, str(exc))

    @app.exception_handler(Conflict)
    async def conflict(request, exc):
        return error(409, str(exc))

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(ValidationError)
    async def validation(request, exc):
        first = exc.errors()[0]
        msg = first["msg"]
        if first["type"] == "value_error":
            return error(422, msg.removeprefix("Value error, "))
        return error(422, "请检查必填项、输入长度、字段类型与日期格式")

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return error(422, str(exc)[:260])

    @app.exception_handler(RuntimeError)
    @app.exception_handler(OSError)
    async def unavailable(request, exc):
        logging.getLogger("dataagent").warning("local service failure: %s", type(exc).__name__)
        return error(503, "本地工作区或 Mint Host 暂不可用，请检查权限和运行环境")

    @app.post("/api/auth")
    def authenticate(body: Auth, request: Request, response: Response):
        if not secrets.compare_digest(body.token.encode(), token.encode()):
            return error(401, "启动链接已失效，请使用本次启动时的链接")
        response.set_cookie(
            cookie,
            session,
            httponly=True,
            samesite="strict",
            secure=request.url.scheme == "https",
            path="/api",
        )
        return {"ok": True}

    @app.get("/api/workspace")
    def index():
        return library().index()

    @app.get("/api/settings/model")
    def settings():
        return library().models.state()

    @app.post("/api/settings/model/preview")
    def preview_model(body: ModelAddress):
        return {"endpoint": body.endpoint()}

    @app.post("/api/settings/model/test")
    def test_connection(body: ModelDraft):
        connection = library().models.resolve(body)
        complete(connection, "连接测试。请只回复 OK。")
        return {"ok": True}

    @app.post("/api/settings/model/test-collaboration")
    def test_collaboration(body: ModelDraft):
        chat_probe(library().models.resolve(body))
        return {"ok": True}

    @app.post("/api/settings/model")
    def save_connection(body: ModelDraft):
        return library().models.save(body)

    @app.post("/api/settings/model/clear")
    def clear_connection(body: ClearModel):
        return library().models.clear(body.revision)

    @app.websocket("/api/analysis/sessions/{sid}/voice")
    async def audio(ws: WebSocket, sid: Id):
        await voice_socket(ws, sid, cookie, session)

    @app.get("/api/settings/duplex")
    def duplex_settings():
        return library().duplex.state()

    @app.post("/api/settings/duplex/preview")
    def preview_duplex(body: DuplexTarget):
        return {"endpoint": DuplexConnection(**body.model_dump()).endpoint(preview=True)}

    @app.post("/api/settings/duplex/test")
    async def probe_duplex(body: DuplexDraft):
        connection = library().duplex.resolve(body)
        async with open_gateway(connection) as gateway:
            return gateway.capabilities()

    @app.post("/api/settings/duplex")
    def save_duplex(body: DuplexDraft):
        return library().duplex.save(body)

    @app.post("/api/settings/duplex/clear")
    def clear_duplex(body: ClearModel):
        return library().duplex.clear(body.revision)

    @app.post("/api/sources")
    async def upload(
        request: Request,
        name: str = Query(min_length=1, max_length=180),
        table: str | None = None,
        previous: Id | None = None,
        explore: bool = False,
    ):
        if is_workbook(name):
            # XLSX requires a seekable ZIP. Keep a private file only for this request,
            # including on parse errors and interrupted uploads.
            with TemporaryFile(dir=home) as book:
                async for chunk in request.stream():
                    if chunk:
                        await run_in_threadpool(book.write, chunk)
                if "content-length" in request.headers and book.tell() != int(
                    request.headers["content-length"]
                ):
                    return error(400, "文件未完整上传，请重新选择工作簿")
                receive = app.state.reviews.start if explore else library().add_source
                return await run_in_threadpool(receive, name, book, table, previous)
        body = await request.body()
        return await run_in_threadpool(library().add_source, name, body, table, previous)

    @app.get("/api/sources/{key}")
    def context(key: Id):
        return library().context(key)

    @app.post("/api/sources/{key}/propose")
    def propose(key: Id, body: Ask):
        return library().propose(key, body.question, body.parent, body.model, body.model_revision)

    @app.post("/api/sources/{key}/run")
    def run(key: Id, body: Analyze):
        return library().run(key, body.question, body.plan, body.parent, body.method)

    @app.post("/api/sources/{key}/revoke")
    def revoke(key: Id, body: Revision):
        return library().revoke(key, body.name, body.expected)

    @app.post("/api/sources/{key}/evaluate")
    def evaluate(key: Id):
        return library().evaluate(key)

    @app.get("/api/sources/{key}/skills")
    def skills(key: Id):
        return download(
            knowledge_zip(library().context(key)), "application/zip", "dataagent-skills.zip"
        )

    @app.get("/api/runs/{rid}")
    def result(rid: Id):
        return library().result(rid)

    @app.get("/api/runs/{rid}/chart")
    def visualization(rid: Id, kind: Literal["line", "table", "bar"]):
        rows = library().result(rid)["rows"]
        return visualize(library().host, rows, kind)

    @app.get("/api/runs/{rid}/evidence")
    def evidence(
        rid: Id,
        scope: Literal["current", "prior"] = "current",
        offset: int = Query(0, ge=0),
        limit: int = Query(20, ge=1, le=100),
    ):
        return library().evidence(rid, scope, offset, limit)

    @app.post("/api/runs/{rid}/pin")
    def pin(rid: Id, body: SetPin):
        return library().pin(rid, body.pinned)

    @app.post("/api/runs/{rid}/confirm")
    def confirm(rid: Id, body: Confirmation):
        return library().confirm(rid, body.name, body.unit, body.note, body.expected)

    @app.get("/api/runs/{rid}/report.{ext}")
    def export(rid: Id, ext: Literal["csv", "html"]):
        r = library().result(rid)
        if ext == "csv":
            return download(csv_report(r), "text/csv", "analysis.csv")
        s = library().context(r["source_id"])["source"]
        return download(html_report(r, s), "text/html", "analysis.html")

    @app.get("/")
    def page():
        return FileResponse(ROOT / "web/index.html")

    app.mount("/studio-ui", StaticFiles(directory=ROOT / "assets/studio-ui"))
    app.mount("/web", StaticFiles(directory=ROOT / "web"))
    return app
