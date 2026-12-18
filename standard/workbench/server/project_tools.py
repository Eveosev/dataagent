"""Read-only DataAgent commands for a launcher bound to a single Orca project."""

import re
import sqlite3
import sys
from contextlib import closing, nullcontext
from itertools import islice
from pathlib import Path

from dataagent_standard.plugins import MintTools

from . import relations, service
from .common import Problem, encode, stop
from .store import Database, Project

USAGE = [
    "./dataagent catalog",
    "./dataagent schema ASSET_ID VERSION",
    "./dataagent analyze ASSET_ID VERSION '数量合计'",
    "./dataagent analyze ASSET_ID VERSION '按地区数量合计' --join SECOND_ID SECOND_VERSION",
]
_TABLE = ("id", "name", "type", "origin", "count", "version")
_LINK = ("id", "a", "b", "key", "rightKey", "versions", "valid", "cardinality", "guess")
_RESULT = (
    "kind",
    "title",
    "summary",
    "plan",
    "used",
    "versions",
    "total",
    "values",
    "matched",
    "overall",
    "notes",
    "options",
    "value",
    "unit",
    "method",
    "dateBasis",
)


class _Reader(Database):
    def __init__(self, home, host):
        # Database.__init__ migrates the DB and interrupts live previews on startup.
        self.path = Path(home).expanduser().resolve() / "projects.sqlite3"
        self.host = host
        self.desktop = True
        self.registry = None


class _Scope(Project):
    # service.respond checks task membership. The only task in this scope is
    # synthetic, has no history, and cannot be selected through argv.
    def task(self, tid):
        if tid != "tool":
            stop("不允许读取任务。", 403)
        return {"id": tid, "project": self.pid}


def _pick(value, keys):
    return {k: value[k] for k in keys if k in value}


def _catalog(p):
    visible = {k: a for k, a in p.assets.items() if not a.get("blocked")}
    links = [
        _pick(link, _LINK)
        for link in p.links
        if link["a"] in visible
        and link["b"] in visible
        and link["versions"] == {k: visible[k]["version"] for k in (link["a"], link["b"])}
    ]
    guesses = relations.candidates(list(visible.values()), links)
    return {
        "project": {"id": p.pid, "name": p.row["name"]},
        "assets": [_pick(a, _TABLE) for a in visible.values()],
        "relations": links,
        "candidates": [_pick(edge, _LINK) for edge in islice(guesses, 150)],
    }


def _bound(p, key, raw):
    asset = p.available(key)
    if not re.fullmatch(r"[1-9][0-9]{0,17}", raw) or int(raw) != asset["version"]:
        stop("资料版本不一致，请用 catalog 核对当前版本。", 409)
    return asset


def _schema(asset):
    columns = [
        _pick(c, ("name", "kind", "missing", "distinct", "candidate"))
        for c in asset.get("columns", [])
    ]
    if asset["type"] == "schema":
        columns = [{"name": name, "kind": kind} for name, kind in asset["cols"]]
    return _pick(asset, (*_TABLE, "dateField", "readingRules", "unresolved", "meaning")) | {
        "columns": columns
    }


def _analyze(p, args):
    asset, version, text = args[:3]
    targets = [_bound(p, asset, version)]
    if len(args) == 6:
        targets.append(_bound(p, args[4], args[5]))
    versions = {a["id"]: a["version"] for a in targets}
    if len(versions) != len(targets) or any(a["type"] != "table" for a in targets):
        stop("分析需要一张授权明细表，可加一张已确认关联的补充表。")
    if len(versions) == 2 and not any(
        link["valid"] and not link.get("guess") and link["versions"] == versions for link in p.links
    ):
        stop("请先在项目画布核对并确认这两个版本的关联。", 409)
    # Explicit IDs are the only references. The question is plain text and
    # only ever reaches the local natural-language planner, never a SQL engine.
    if (
        not text.strip()
        or len(text) > 2000
        or text.startswith("-")
        or re.search(
            r"[@＠⟪⟫]|(?i:\b(?:select|with|pragma|attach|update|delete|insert|create|drop|alter|replace|sql)\b)",
            text,
        )
    ):
        stop("仅接受自然语言统计问题，引用请用资料 ID 和版本。")
    _, result = service.respond(p, "tool", text, ids=list(versions), versions=versions, model=False)
    if result["kind"] not in {
        "analysis",
        "empty",
        "clarify",
        "date_question",
        "reading",
        "reading_question",
        "profile",
    }:
        stop("此命令只返回统计结果，请用 schema 核对字段。")
    if set(result["used"]) != set(versions) or result["versions"] != versions or p.blocked(result):
        stop("分析范围与授权不一致。", 403)
    # The grant or source version can change while the local engine computes.
    # Reopen a fresh snapshot, including a fresh registry-policy check.
    p.db.rollback()
    p.db.execute("BEGIN")
    latest = _Scope(p.store, p.db, p.pid)
    if latest.blocked(result):
        stop("分析期间授权已失效。", 403)
    if latest.stale(result):
        stop("分析期间资料或关联已更新，请重新核对。", 409)
    # No SQL proof text, source paths, raw examples, or unrestricted rows.
    answer = _pick(result, _RESULT)
    if "proof" in result:
        answer["verified"] = bool(result["proof"].get("verified"))
    return {"answer": answer}


def run(store, pid, argv):
    """Return one scoped result or raise Problem. Never fall back to the active project."""
    if not isinstance(pid, str) or not pid.strip():
        stop("未绑定项目。", 403)
    args = list(argv)
    if args in ([], ["help"], ["--help"]):
        return {"usage": USAGE}
    with closing(sqlite3.connect(store.path.as_uri() + "?mode=ro", uri=True, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        project = _Scope(store, db, pid)
        if args == ["catalog"]:
            return _catalog(project)
        if len(args) == 3 and args[0] == "schema":
            return _schema(_bound(project, *args[1:]))
        if (len(args) == 4 or (len(args) == 7 and args[4] == "--join")) and args[0] == "analyze":
            return _analyze(project, args[1:])
        stop("命令或参数不正确。请运行 ./dataagent help。")


def main(home, pid, argv):
    """Launcher supplies the trusted workspace and project ID separately from argv."""
    try:
        args = list(argv)
        with MintTools() if args[:1] == ["analyze"] else nullcontext() as host:
            payload = run(_Reader(home, host), pid, args)
        print(encode({"ok": True, **payload}))
        return 0
    except Problem as exc:
        print(encode({"ok": False, "status": exc.status, "error": str(exc)}))
    except (OSError, sqlite3.Error, RuntimeError, ValueError, ArithmeticError):
        print(
            encode(
                {"ok": False, "status": 500, "error": "无法读取项目，请核对项目库和本机运行时。"}
            )
        )
    return 1


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(main("", "", []))
    sys.exit(main(sys.argv[1], sys.argv[2], sys.argv[3:]))
