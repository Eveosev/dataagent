"""Project-scoped storage. Snapshot rows are insert-only, including after a refresh."""

import json
import sqlite3
import threading
import time
import zlib
from contextlib import contextmanager
from pathlib import Path

from . import discovery, relations
from .common import Problem, digest, encode, now, stop, title, uid, unique_name

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;
CREATE TABLE IF NOT EXISTS projects(
 id TEXT PRIMARY KEY,name TEXT NOT NULL,example TEXT,created INTEGER NOT NULL,
 layout TEXT NOT NULL DEFAULT '{}',registry TEXT);
CREATE TABLE IF NOT EXISTS prefs(key TEXT PRIMARY KEY,value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS tasks(
 project TEXT NOT NULL REFERENCES projects(id),id TEXT PRIMARY KEY,name TEXT NOT NULL,
 created INTEGER NOT NULL, archived INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS assets(
 project TEXT NOT NULL REFERENCES projects(id),id TEXT PRIMARY KEY,name TEXT NOT NULL,
 version INTEGER NOT NULL,identity TEXT NOT NULL,revoked INTEGER NOT NULL DEFAULT 0,
 UNIQUE(project,name));
CREATE TABLE IF NOT EXISTS meanings(
 asset TEXT NOT NULL REFERENCES assets(id),version INTEGER NOT NULL,subject TEXT NOT NULL,grain TEXT NOT NULL,
 PRIMARY KEY(asset,version));
CREATE TABLE IF NOT EXISTS snapshots(
 asset TEXT NOT NULL REFERENCES assets(id),version INTEGER NOT NULL,metadata TEXT NOT NULL,
 payload BLOB NOT NULL, PRIMARY KEY(asset,version));
CREATE TABLE IF NOT EXISTS reading_rules(
 asset TEXT NOT NULL,version INTEGER NOT NULL,field TEXT NOT NULL,
 method TEXT NOT NULL CHECK(method IN ('counter','period')),
 PRIMARY KEY(asset,version,field),
 FOREIGN KEY(asset,version) REFERENCES snapshots(asset,version));
CREATE TABLE IF NOT EXISTS date_rules(
 asset TEXT NOT NULL,version INTEGER NOT NULL,field TEXT NOT NULL,
 PRIMARY KEY(asset,version),FOREIGN KEY(asset,version) REFERENCES snapshots(asset,version));
CREATE TABLE IF NOT EXISTS relations(
 project TEXT NOT NULL REFERENCES projects(id),id TEXT PRIMARY KEY,data TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS turns(
 project TEXT NOT NULL REFERENCES projects(id),task TEXT NOT NULL REFERENCES tasks(id),
 id TEXT PRIMARY KEY,created INTEGER NOT NULL,question TEXT NOT NULL,answer TEXT NOT NULL,
 live INTEGER NOT NULL DEFAULT 0);
CREATE INDEX IF NOT EXISTS task_turns ON turns(task,created);
CREATE TABLE IF NOT EXISTS conversation_requests(
 project TEXT NOT NULL REFERENCES projects(id), task TEXT NOT NULL REFERENCES tasks(id),
 request TEXT NOT NULL, fingerprint TEXT NOT NULL, turn TEXT REFERENCES turns(id),
 state TEXT NOT NULL, PRIMARY KEY(project,request));
CREATE UNIQUE INDEX IF NOT EXISTS active_conversation ON conversation_requests(task)
 WHERE state='running';
CREATE TABLE IF NOT EXISTS previews(
 project TEXT NOT NULL REFERENCES projects(id),task TEXT NOT NULL REFERENCES tasks(id),
 id TEXT PRIMARY KEY,created INTEGER NOT NULL,question TEXT NOT NULL,answer TEXT,status TEXT NOT NULL,
 adopted TEXT);
CREATE INDEX IF NOT EXISTS preview_tasks ON previews(task,created);
"""


def compact(asset):
    return {k: v for k, v in asset.items() if k not in ("rows", "lines", "anchors")}


class Staging:
    """Unsaved previews stay in process memory, bound to one project with a short TTL."""

    def __init__(self):
        self.lock = threading.Lock()
        self.items = {}

    def put(self, project, asset):
        with self.lock:
            cutoff = time.monotonic() - 1800
            self.items = {k: v for k, v in self.items.items() if v[0] >= cutoff}
            entry = uid("tmp_")
            data = zlib.compress(encode(asset).encode(), 1)
            if (
                len(self.items) >= 200
                or sum(len(x[2]) for x in self.items.values()) + len(data) > 96 * 1024**2
            ):
                stop("待导入的资料过多，请先关闭预览或分批导入。")
            self.items[entry] = (time.monotonic(), project, data)
            return entry

    def get(self, project, entry):
        with self.lock:
            item = self.items.get(entry)
            if not item or item[1] != project or time.monotonic() - item[0] > 1800:
                stop("导入预览已失效，请重新选择文件。", 409)
            return json.loads(zlib.decompress(item[2]))

    def discard(self, project, ids):
        with self.lock:
            for entry in ids:
                if entry in self.items and self.items[entry][1] == project:
                    del self.items[entry]


class Database:
    def __init__(self, home, host, registry=None, *, desktop=False):
        self.home = Path(home).expanduser().resolve()
        self.home.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.path = self.home / "projects.sqlite3"
        self.host = host
        self.staging = Staging()
        # Before field approval, no handle here may ever be used with /import.
        self.ungranted = Staging()
        self.desktop = desktop
        self.registry = Path(registry).expanduser().resolve() if registry else None
        with self.connect() as db:
            db.executescript(SCHEMA)
            db.execute("UPDATE previews SET status='interrupted' WHERE status='running'")
            # The desktop has one owner. Never replay a network or tool call on startup.
            for row in db.execute(
                """SELECT t.id,t.answer FROM turns t JOIN conversation_requests r ON t.id=r.turn
                   WHERE r.state='running'"""
            ).fetchall():
                answer = json.loads(row["answer"])
                answer.update(status="interrupted")
                db.execute("UPDATE turns SET answer=? WHERE id=?", (encode(answer), row["id"]))
            db.execute("UPDATE conversation_requests SET state='interrupted' WHERE state='running'")
            if not db.execute("SELECT 1 FROM projects").fetchone():
                self.create_project(db, "我的项目")

    @contextmanager
    def connect(self, write=False):
        db = sqlite3.connect(self.path, timeout=12)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def create_project(db, name, example=None):
        name = title(name)
        names = {r[0] for r in db.execute("SELECT name FROM projects")}
        if name in names and not example:
            stop("已有同名项目，请换一个名称。")
        pid = uid("p")
        db.execute(
            "INSERT INTO projects(id,name,example,created) VALUES(?,?,?,?)",
            (pid, unique_name(name, names), example, now()),
        )
        db.execute("INSERT OR REPLACE INTO prefs VALUES('active',?)", (pid,))
        return pid

    def session(self, db, pid=None):
        if not pid:
            pid = db.execute("SELECT value FROM prefs WHERE key='active'").fetchone()[0]
        return Project(self, db, pid)


class Project:
    def __init__(self, store, db, pid):
        self.store, self.db, self.pid = store, db, pid
        self.host = store.host
        self.row = db.execute("SELECT * FROM projects WHERE id=?", (pid,)).fetchone()
        if not self.row:
            stop("找不到这个项目。", 404)
        self._cards = None
        self._past_grants = {}
        self.assets = {}
        for r in db.execute(
            """SELECT a.id,a.name,a.version,a.revoked,s.metadata,m.subject,m.grain FROM assets a
            JOIN snapshots s ON s.asset=a.id AND s.version=a.version
            LEFT JOIN meanings m ON m.asset=a.id AND m.version=a.version
            WHERE a.project=? ORDER BY a.rowid""",
            (pid,),
        ):
            a = json.loads(r["metadata"])
            a.update(name=r["name"], id=r["id"], version=r["version"])
            if r["subject"] or r["grain"]:
                a["meaning"] = {"subject": r["subject"], "grain": r["grain"]}
            if r["revoked"] or not self.allowed(a):
                a = self.mask(a)
            self.assets[a["id"]] = a
        for rule in db.execute(
            """SELECT r.asset,r.field,r.method FROM reading_rules r JOIN assets a
               ON a.id=r.asset AND a.version=r.version WHERE a.project=?""",
            (pid,),
        ):
            asset = self.assets[rule["asset"]]
            if not asset.get("blocked"):
                asset.setdefault("readingRules", {})[rule["field"]] = rule["method"]
        for rule in db.execute(
            """SELECT r.asset,r.field FROM date_rules r JOIN assets a
               ON a.id=r.asset AND a.version=r.version WHERE a.project=?""",
            (pid,),
        ):
            asset = self.assets[rule["asset"]]
            if not asset.get("blocked"):
                asset["dateField"] = rule["field"]
        self.links = [
            json.loads(r[0])
            for r in db.execute("SELECT data FROM relations WHERE project=?", (pid,))
        ]
        for a in list(self.assets.values()):
            if a["type"] == "report" and not a.get("blocked") and self.blocked(a["answer"]):
                self.assets[a["id"]] = self.mask(a)
        for edge in self.links:
            if any(
                self.assets.get(k, {}).get("blocked") or self.assets[k]["version"] != version
                for k, version in edge["versions"].items()
            ):
                edge.update(valid=False, rule="来源已更新或不可用，请重新核对。")

    @staticmethod
    def mask(a):
        return {k: a.get(k) for k in ("id", "name", "version", "type", "origin")} | {
            "blocked": True
        }

    @property
    def registry_root(self):
        value = self.row["registry"]
        if not value:
            return None
        if not self.store.desktop and value != str(self.store.registry):
            return None
        root = Path(value)
        try:
            if (
                root.resolve(strict=True) != root
                or not (root / ".fde").is_dir()
                or (root / ".fde").is_symlink()
            ):
                return None
        except (RuntimeError, OSError):
            return None
        return root

    def cards(self):
        if self._cards is None:
            root = self.registry_root
            if not root:
                return []
            self._cards = discovery.discover(root)
        return self._cards

    def allowed(self, asset):
        receipt = asset.get("receipt", {})
        if receipt.get("mode") != "registry":
            return True
        if receipt.get("registry") != digest(self.row["registry"]):
            return False
        try:
            return any(
                c["source_id"] == receipt["source_id"]
                and c["policy_digest"] == receipt["policy_digest"]
                for c in self.cards()
            )
        except Problem:
            return False

    def blocked(self, result):
        for key in result.get("used", []):
            meta = self.assets.get(key)
            if not meta or meta.get("blocked"):
                return True
            version = result.get("versions", {}).get(key)
            if version is None or version == meta["version"] or meta["origin"] != "fde":
                continue
            pair = (key, version)
            if pair not in self._past_grants:
                row = self.db.execute(
                    "SELECT metadata FROM snapshots WHERE asset=? AND version=?", pair
                ).fetchone()
                self._past_grants[pair] = bool(row and self.allowed(json.loads(row["metadata"])))
            if not self._past_grants[pair]:
                return True
        return False

    def stale(self, result):
        if any(
            self.assets.get(k, {}).get("version") != v
            for k, v in result.get("versions", {}).items()
        ):
            return True
        edge = result.get("edge")
        return bool(edge and not any(x["id"] == edge["id"] and x["valid"] for x in self.links))

    def available(self, key):
        a = self.assets.get(key)
        if not a or a.get("blocked"):
            stop("该资料不属于当前项目或授权已失效。", 403)
        return a

    def load(self, key, version=None):
        meta = self.available(key)
        if version is None:
            version = meta["version"]
        r = self.db.execute(
            "SELECT payload FROM snapshots WHERE asset=? AND version=?", (key, version)
        ).fetchone()
        if not r:
            stop("未找到请求的资料版本。", 404)
        a = json.loads(zlib.decompress(r["payload"]))
        if not self.allowed(a) or (a["type"] == "report" and self.blocked(a["answer"])):
            stop("该版本的授权已失效。", 403)
        a.update(id=key, version=version, name=meta["name"])
        return a

    def describe_table(self, key, version, subject, grain):
        current = self.available(key)
        if current["type"] != "table" or current["version"] != version:
            stop("只能说明当前版本的明细表，请刷新后再试。", 409)
        self.db.execute(
            "INSERT OR REPLACE INTO meanings(asset,version,subject,grain) VALUES(?,?,?,?)",
            (key, version, subject, grain),
        )

    def change_date_field(self, key, version, field, expected):
        asset = self.available(key)
        if asset["version"] != version or asset.get("dateField") != expected:
            stop("日期口径或资料已变化，请刷新后再确认。", 409)
        if field is None:
            self.db.execute("DELETE FROM date_rules WHERE asset=? AND version=?", (key, version))
            asset.pop("dateField", None)
            return
        if not any(c["kind"] == "date" and c["name"] == field for c in asset.get("columns", [])):
            stop("该列不是当前资料的日期字段。")
        self.db.execute("INSERT OR REPLACE INTO date_rules VALUES(?,?,?)", (key, version, field))
        asset["dateField"] = field

    def change_reading_rule(self, key, version, field, method, expected):
        """Check the asset, current grant, version and previous decision in the write transaction."""
        asset = self.available(key)
        if asset["version"] != version or field not in asset.get("headers", []):
            stop("资料版本或字段已变化，请重新选择资料。", 409)
        rules = asset.setdefault("readingRules", {})
        if rules.get(field) != expected:
            stop("该字段的计算口径已变化，请刷新后再确认。", 409)
        if method is None:
            self.db.execute(
                "DELETE FROM reading_rules WHERE asset=? AND version=? AND field=?",
                (key, version, field),
            )
            rules.pop(field, None)
        else:
            self.db.execute(
                "INSERT OR REPLACE INTO reading_rules VALUES(?,?,?,?)",
                (key, version, field, method),
            )
            rules[field] = method

    def metadata_for(self, key, version):
        current = self.available(key)
        if current["version"] == version:
            return current
        r = self.db.execute(
            """SELECT s.metadata,m.subject,m.grain FROM snapshots s
            LEFT JOIN meanings m ON m.asset=s.asset AND m.version=s.version
            WHERE s.asset=? AND s.version=?""",
            (key, version),
        ).fetchone()
        if not r:
            stop("找不到引用的历史版本。", 404)
        data = json.loads(r["metadata"])
        if not self.allowed(data):
            stop("历史版本已受限。", 403)
        if r["subject"] or r["grain"]:
            data["meaning"] = {"subject": r["subject"], "grain": r["grain"]}
        return data

    @staticmethod
    def identity(a):
        return encode(
            [
                a["origin"],
                a["file"],
                a.get("sheet"),
                a.get("receipt", {}).get("mode"),
                a.get("receipt", {}).get("selectedPath") or a.get("receipt", {}).get("path"),
            ]
            + ([a["receipt"]["registry"]] if a.get("receipt", {}).get("registry") else [])
        )

    def match(self, a):
        identity = self.identity(a)
        primary = None
        # Copies have independent IDs. Recognize their exact content on re-import,
        # but never silently direct a changed file to a copy instead of the original.
        for r in self.db.execute(
            """SELECT id,identity FROM assets WHERE project=? AND NOT revoked
               AND (identity=? OR substr(identity,1,length(?)+1)=? || '-')
               ORDER BY identity=? DESC,rowid DESC""",
            (self.pid, identity, identity, identity, identity),
        ):
            old = self.assets.get(r["id"])
            if old and not old.get("blocked"):
                same = old["fingerprint"] == a["fingerprint"]
                if old.get("receipt", {}).get("mode") == "registry":
                    same = same and old["receipt"]["revision"] == a["receipt"]["revision"]
                found = {
                    "id": old["id"],
                    "name": old["name"],
                    "version": old["version"],
                    "same": same,
                }
                if same:
                    return found
                if primary is None and r["identity"] == identity:
                    primary = found
        return primary

    def stage(self, items):
        previews = []
        for item in items:
            token = self.store.staging.put(self.pid, item)
            previews.append(
                dict(
                    token=token,
                    **compact(item),
                    match=self.match(item),
                    sample=(item.get("rows") or item.get("lines") or item.get("cols") or [])[:3],
                )
            )
        return previews

    def store_snapshot(self, data, mode=None, expected=None):
        if not self.allowed(data):
            stop("FDE 授权已失效，请重新探查。", 403)
        match = self.match(data) if data["type"] != "report" else None
        if match and match["same"]:
            return match["id"], "duplicate"
        if match and mode not in ("replace", "copy"):
            stop("同名来源已有不同内容，请选择更新或另存。", 409)
        if mode == "replace" and (
            not match or not expected or any(match[k] != expected.get(k) for k in ("id", "version"))
        ):
            stop("预览后原资料已改变，请重新导入。", 409)
        if match and mode == "replace":
            key, version = match["id"], match["version"] + 1
            old = self.assets[key]
            if old.get("receipt", {}).get("fields") and set(old["receipt"]["fields"]) - set(
                data.get("receipt", {}).get("fields", [])
            ):
                stop("字段授权缩小，请撤销原来源授权后另存。", 409)
            data.update(name=old["name"])
            self.db.execute(
                "UPDATE assets SET version=? WHERE id=? AND project=?", (version, key, self.pid)
            )
        else:
            key, version = uid("a"), 1
            data["name"] = unique_name(data["name"], {x["name"] for x in self.assets.values()})
            identity = self.identity(data)
            if match:
                identity += "-" + key
            self.db.execute(
                "INSERT INTO assets(project,id,name,version,identity) VALUES(?,?,?,?,?)",
                (self.pid, key, data["name"], version, identity),
            )
        data.update(id=key, version=version, created=now())
        meta = compact(data)
        self.db.execute(
            "INSERT INTO snapshots VALUES(?,?,?,?)",
            (key, version, encode(meta), zlib.compress(encode(data).encode(), 3)),
        )
        self.assets[key] = meta
        return key, "updated" if version > 1 else "added"

    def task(self, tid):
        task = self.db.execute(
            "SELECT * FROM tasks WHERE project=? AND id=?", (self.pid, tid)
        ).fetchone()
        if not task:
            stop("找不到当前项目的任务。", 404)
        return task

    def new_task(self, name="新对话"):
        tid = uid("t")
        self.db.execute(
            "INSERT INTO tasks(project,id,name,created) VALUES(?,?,?,?)",
            (self.pid, tid, title(name), now()),
        )
        return tid

    def entry(self, turn, preview=False):
        table = "previews" if preview else "turns"
        r = self.db.execute(
            f"SELECT * FROM {table} WHERE project=? AND id=?", (self.pid, turn)
        ).fetchone()
        if not r or not r["answer"]:
            stop("找不到这次分析记录。", 404)
        result = json.loads(r["answer"])
        if self.blocked(result):
            stop("依赖的资料不可用，历史结果已锁定。", 403)
        return r, result

    def space(self, ids, result=None):
        if not 1 <= len(ids) <= 2 or len(set(ids)) != len(ids):
            stop("每次请选择一张或两张不同的明细表。")
        versions = result["versions"] if result else {}
        edge = (
            result.get("edge")
            if result
            else next((e for e in self.links if {e["a"], e["b"]} == set(ids)), None)
        )
        return relations.join([self.load(k, versions.get(k)) for k in ids], edge)

    def relate(self, a, b, key, right_key, confirm=False, expected=None):
        values = relations.check(self.load(a), self.load(b), key, right_key)
        if not confirm:
            return values
        if not values["valid"]:
            stop(values["rule"])
        if expected != values["versions"]:
            stop("资料已变更，请重新核对。", 409)
        for old in list(self.links):
            if {a, b} == {old["a"], old["b"]}:
                self.unlink(old["id"])
        values.update(id=uid("e"), created=now())
        self.db.execute(
            "INSERT INTO relations VALUES(?,?,?)", (self.pid, values["id"], encode(values))
        )
        self.links.append(values)
        return values

    def unlink(self, eid):
        self.db.execute("DELETE FROM relations WHERE project=? AND id=?", (self.pid, eid))
        self.links = [x for x in self.links if x["id"] != eid]

    def describe(self):
        """Metadata, task history and selected project only. Raw tables stay on disk."""
        listing = []
        for row in self.db.execute("SELECT id,name,example FROM projects ORDER BY created"):
            listing.append(
                dict(row)
                | {
                    "tasks": [
                        dict(t)
                        for t in self.db.execute(
                            """SELECT t.id,t.name,t.archived,COALESCE(MAX(r.created),t.created) AS updated
                FROM tasks t LEFT JOIN turns r ON t.id=r.task WHERE t.project=?
                GROUP BY t.id ORDER BY updated DESC,t.rowid DESC""",
                            (row["id"],),
                        )
                    ]
                }
            )
        answers = []
        for t in self.db.execute("SELECT * FROM turns WHERE project=? ORDER BY rowid", (self.pid,)):
            answer = json.loads(t["answer"])
            hidden = self.blocked(answer)
            if hidden:
                answer = {
                    **({"requestId": answer["requestId"]} if "requestId" in answer else {}),
                    "kind": "blocked",
                    "title": "访问已受限",
                    "summary": "所引用的资料已撤销授权。",
                }
            else:
                answer["stale"] = self.stale(answer)
            answers.append(
                dict(t) | {"answer": answer, "question": "" if hidden else t["question"]}
            )
        previews = []
        for t in self.db.execute(
            """SELECT * FROM previews WHERE project=?
            AND status IN ('ready','running','interrupted') ORDER BY rowid""",
            (self.pid,),
        ):
            answer = json.loads(t["answer"]) if t["answer"] else None
            if not answer or not self.blocked(answer):
                if answer:
                    answer["stale"] = self.stale(answer)
                previews.append(dict(t) | {"answer": answer})
        assets = list(self.assets.values())
        for a in assets:
            if a["type"] == "report" and not a.get("blocked"):
                a["stale"] = self.stale(a["answer"])
        links = [
            e for e in self.links if not any(self.assets[k].get("blocked") for k in e["versions"])
        ]
        guesses = []
        for guess in relations.candidates(assets, links):
            guesses.append(guess)
            if len(guesses) == 150:
                break
        return {
            "id": self.pid,
            "name": self.row["name"],
            "projects": listing,
            "assets": assets,
            "links": links + guesses,
            "turns": answers,
            "previews": previews,
            "layout": json.loads(self.row["layout"]),
            "registry": bool(self.registry_root),
            "registryName": Path(self.row["registry"]).name if self.row["registry"] else None,
        }
