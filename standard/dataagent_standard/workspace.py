"""Local, single-user library. Sources and computed results are immutable snapshots."""

import json
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from threading import RLock
from uuid import uuid4

from .analysis import Plan, compile_query, execute, periods
from .harness import VERSION, Harness
from .intake import ingest
from .model_settings import ModelSettings
from .planner import Clarify, default_plan, local_plan, model_plan
from .plugins import ROOT


class Missing(LookupError):
    pass


class Conflict(ValueError):
    pass


def encode(obj):
    return json.dumps(
        obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True
    )


def uid():
    return uuid4().hex


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")


def _measure_key(measure):
    return encode(
        {**measure, "filters": sorted(measure.get("filters", []), key=lambda x: x["field"])}
    )


def _metadata(source):
    return {k: v for k, v in source.items() if k not in ("records", "anchors")}


def _head(result):
    return {
        k: result[k]
        for k in (
            "id",
            "source_id",
            "created",
            "question",
            "expression",
            "plan",
            "title",
            "unit",
            "parent",
            "metric",
            "method",
        )
    }


def _lookup(db, sql, *params):
    row = db.execute(sql, params).fetchone()
    if not row:
        raise Missing("未找到该数据快照或分析")
    return json.loads(row[0])


class Workspace:
    def __init__(self, home, host, *, demo=True):
        self.home = Path(home).resolve()
        self.home.mkdir(parents=True, mode=0o700, exist_ok=True)
        self.path = self.home / "library.sqlite"
        self.host = host
        self.models = ModelSettings(self.home)
        self.harness = Harness(self.home)
        self.lock = RLock()
        with self._db() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, meta TEXT, snapshot TEXT);
              CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, source TEXT REFERENCES sources(id),
                    summary TEXT, body TEXT, pinned INTEGER NOT NULL DEFAULT 0);
              CREATE TABLE IF NOT EXISTS metrics(source TEXT REFERENCES sources(id),
                    name TEXT, version INTEGER, body TEXT, PRIMARY KEY(source,name,version));
              CREATE INDEX IF NOT EXISTS source_runs ON runs(source);
            """)
            empty = not db.execute("SELECT 1 FROM sources LIMIT 1").fetchone()
        if demo and empty:
            self._example()

    @contextmanager
    def _db(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                yield db
        finally:
            db.close()

    def _example(self):
        case = json.loads((ROOT / "samples" / "quarterly.json").read_bytes())
        s = self._source("示例订单.csv", (ROOT / "samples/orders.csv").read_bytes(), None, None)
        s["demo"] = True
        plan = Plan(**case["measure"], **case["plan"])
        metric = {
            "name": "营收",
            "unit": "元",
            "note": "示例按支付日期汇总已支付订单，扣除退款。仅适用于合成订单。",
            "measure": plan.measure(),
            "version": 1,
            "source_id": s["id"],
            "active": True,
            "origin": "example",
            "expression": plan.expression(),
            "created": now(),
            "revision": s["revision"],
        }
        with self._db() as db:
            self._save_source(db, s)
            self._save_metric(db, metric)
            self._run(db, s, case["question"], plan, None, "example")

    def _source(self, name, body, table, previous):
        s = ingest(self.host, name, body, uid(), table)
        s.update(created=now(), demo=False, previous=previous, fde=self.harness.observe(s))
        return s

    @staticmethod
    def _save_source(db, s):
        db.execute(
            "INSERT INTO sources VALUES(?,?,?)",
            (s["id"], encode(_metadata(s)), encode({k: s[k] for k in ("records", "anchors")})),
        )

    def add_source(self, name, body, table=None, previous=None):
        with self.lock, self._db() as db:
            if previous:
                old = self._meta(db, previous)
            s = self._source(name, body, table, previous)
            if previous:
                s["compatible"] = old["schema"] == s["schema"]
                s["candidates"] = (
                    [m for m in self._metrics(db, previous) if m["active"]]
                    if s["compatible"]
                    else []
                )
            self._save_source(db, s)
            return _metadata(s)

    @staticmethod
    def _meta(db, key):
        return _lookup(db, "SELECT meta FROM sources WHERE id=?", key)

    def _load(self, db, key):
        return {
            **self._meta(db, key),
            **_lookup(db, "SELECT snapshot FROM sources WHERE id=?", key),
        }

    @staticmethod
    def _metrics(db, key, history=False):
        versions = [
            json.loads(row[0])
            for row in db.execute(
                "SELECT body FROM metrics WHERE source=? ORDER BY rowid DESC", (key,)
            )
        ]
        if history:
            return versions
        current = {}
        for m in versions:
            current.setdefault(m["name"], m)
        return list(current.values())

    @staticmethod
    def _save_metric(db, m):
        db.execute(
            "INSERT INTO metrics VALUES (?,?,?,?)",
            (m["source_id"], m["name"], m["version"], encode(m)),
        )

    def index(self):
        model = self.models.state()
        with self._db() as db:
            sources = []
            for row in db.execute("SELECT meta FROM sources ORDER BY rowid DESC"):
                m = json.loads(row[0])
                sources.append(
                    {
                        k: m[k]
                        for k in (
                            "id",
                            "name",
                            "table",
                            "rows",
                            "created",
                            "demo",
                            "previous",
                            "kind",
                        )
                    }
                )
            pinned = [
                json.loads(r[0])
                for r in db.execute("SELECT summary FROM runs WHERE pinned=1 ORDER BY rowid DESC")
            ]
            return {
                "sources": sources,
                "pinned": pinned,
                "platform": {
                    "mint": self.host.engine,
                    "fde": VERSION,
                    "model": model["ready"],
                    "model_name": model["model"],
                    "model_revision": model["revision"],
                    "tools": [
                        {"name": name, "description": tool["description"], "plugin": tool["source"]}
                        for name, tool in self.host.catalog.items()
                    ],
                    "studio": json.loads((ROOT / "components.lock.json").read_bytes())["studio"][
                        "version"
                    ],
                },
            }

    def context(self, key):
        with self._db() as db:
            s = self._load(db, key)
            metrics = self._metrics(db, key)
            history = [
                dict(json.loads(r[0]), pinned=bool(r[1]))
                for r in db.execute(
                    "SELECT summary,pinned FROM runs WHERE source=? ORDER BY rowid DESC LIMIT 100",
                    (key,),
                )
            ]
            return {
                "source": _metadata(s),
                "sample": s["records"][:10],
                "history": history,
                "metrics": metrics,
                "versions": self._metrics(db, key, True),
                "suggested": default_plan(s, metrics).model_dump(exclude_none=True),
            }

    def propose(self, key, question, parent=None, use_model=False, model_revision=None):
        with self._db() as db:
            s = self._load(db, key)
            metrics = self._metrics(db, key)
            prior = self._prior(db, key, parent)
        try:
            plan = (
                model_plan(question, s, self.models.active(model_revision))
                if use_model
                else local_plan(question, s, metrics, prior)
            )
            # Never let a missing field silently become the first option in the editor.
            if use_model:
                try:
                    compile_query(self.host, s, plan, periods(plan, s)[0])
                except (ValueError, OverflowError) as invalid:
                    raise Clarify(
                        "模型建议的字段或类型与当前快照不匹配，请选择实际字段"
                    ) from invalid
        except Clarify as exc:
            return {
                "review": True,
                "reason": str(exc),
                "method": "editor",
                "plan": prior or default_plan(s, metrics).model_dump(exclude_none=True),
            }
        return {
            "review": use_model,
            "reason": "请先核对 AgentCPM 建议的字段与口径" if use_model else "",
            "method": "model" if use_model else "local",
            "plan": plan.model_dump(exclude_none=True),
        }

    @staticmethod
    def _prior(db, key, parent):
        if parent:
            return _lookup(db, "SELECT summary FROM runs WHERE id=? AND source=?", parent, key)[
                "plan"
            ]
        return None

    def run(self, key, question, plan, parent=None, method="editor"):
        with self.lock, self._db() as db:
            s = self._load(db, key)
            self._prior(db, key, parent)
            return self._run(db, s, question, plan, parent, method)

    def _run(self, db, s, question, plan, parent, method):
        result = execute(self.host, s, plan)
        rid = uid()
        evidence = self.harness.adopt(s, question, rid)
        metric = next(
            (
                m
                for m in self._metrics(db, s["id"])
                if m["active"] and _measure_key(m["measure"]) == _measure_key(plan.measure())
            ),
            None,
        )
        title = (
            metric["name"]
            if metric
            else {"sum": plan.field, "count": "记录数"}.get(
                plan.op, plan.expression().split(" · ")[0]
            )
        )
        if plan.subtract and not metric:
            title = plan.field + " − " + plan.subtract
        result.update(
            id=rid,
            source_id=s["id"],
            created=now(),
            question=question,
            method=method,
            title=title,
            unit=metric["unit"] if metric else "",
            parent=parent,
            metric=metric,
            evidence=evidence,
            revision=s["revision"],
        )
        db.execute(
            "INSERT INTO runs(id,source,summary,body) VALUES (?,?,?,?)",
            (rid, s["id"], encode(_head(result)), encode(result)),
        )
        return self._present(db, result, False)

    def _present(self, db, result, pinned):
        for k in ("current", "prior"):
            if result[k]:
                result[k].pop("indices", None)
        active = next(
            (
                m
                for m in self._metrics(db, result["source_id"])
                if m["active"]
                and _measure_key(m["measure"]) == _measure_key(Plan(**result["plan"]).measure())
            ),
            None,
        )
        result.update(pinned=pinned, active_metric=active)
        return result

    def result(self, rid):
        with self._db() as db:
            data = _lookup(db, "SELECT body FROM runs WHERE id=?", rid)
            pinned = db.execute("SELECT pinned FROM runs WHERE id=?", (rid,)).fetchone()[0]
            return self._present(db, data, bool(pinned))

    def pin(self, rid, value):
        with self.lock, self._db() as db:
            if not db.execute("UPDATE runs SET pinned=? WHERE id=?", (int(value), rid)).rowcount:
                raise Missing("分析不存在")
            return {"pinned": value}

    def evidence(self, rid, scope, offset, limit):
        with self._db() as db:
            r = _lookup(db, "SELECT body FROM runs WHERE id=?", rid)
            s = self._load(db, r["source_id"])
            if scope not in ("current", "prior") or not r[scope]:
                raise Missing("未找到对应周期")
            indices = r[scope]["indices"]
            return {
                "total": len(indices),
                "offset": offset,
                "fields": [c["name"] for c in s["columns"]],
                "records": [
                    {"index": i, "values": s["records"][i], "anchor": s["anchors"][i]}
                    for i in indices[offset : offset + limit]
                ],
            }

    def confirm(self, rid, name, unit, note, expected):
        with self.lock, self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            r = _lookup(db, "SELECT body FROM runs WHERE id=?", rid)
            check = r["current"]["check"]
            if not check["ok"] or check["empty"] or not check["used"]:
                raise ValueError("未通过复核或无有效数据，不能确认口径")
            old = next((m for m in self._metrics(db, r["source_id"]) if m["name"] == name), None)
            if expected != (old["version"] if old else 0):
                raise Conflict("口径已更新，请刷新并复核变更")
            plan = Plan(**r["plan"])
            cert = {
                "source_id": r["source_id"],
                "revision": r["revision"],
                "name": name,
                "unit": unit,
                "note": note,
                "version": expected + 1,
                "origin": "local",
                "created": now(),
                "active": True,
                "measure": plan.measure(),
                "expression": plan.expression(),
                "run": rid,
                "plan": r["plan"],
                "query": r["current"]["query"],
                "expected": r["current"]["total"],
            }
            cert["digest"] = sha256(encode(cert).encode()).hexdigest()
            self._save_metric(db, cert)
            return cert

    def revoke(self, key, name, expected):
        with self.lock, self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            m = next((m for m in self._metrics(db, key) if m["name"] == name), None)
            if not m or m["version"] != expected or not m["active"]:
                raise Conflict("口径已撤销或版本已更新")
            item = {
                **m,
                "active": False,
                "created": now(),
                "version": expected + 1,
                "origin": "revoked",
            }
            item.pop("digest", None)
            self._save_metric(db, item)
            return item

    def evaluate(self, key):
        checks = []
        with self._db() as db:
            s = self._load(db, key)
            for m in self._metrics(db, key):
                if not m["active"]:
                    continue
                if m["origin"] == "example":
                    case = json.loads((ROOT / "samples/quarterly.json").read_bytes())
                    plan = Plan(**case["plan"], **case["measure"])
                    goal = case["expect"]
                    expected = goal["value"]
                    r = execute(self.host, s, plan)
                    ok = (
                        {row["label"]: row["value"] for row in r["rows"]} == goal["groups"]
                        and r["prior"]["total"]["value"] == goal["previous"]
                        and r["current"]["total"]["rows"] == goal["rows"]
                    )
                else:
                    r = execute(self.host, s, Plan(**m["plan"]))
                    expected = m["expected"]["value"]
                    ok = (
                        r["current"]["total"] == m["expected"]
                        and r["current"]["query"] == m["query"]
                    )
                value = r["current"]["total"]["value"]
                checks.append(
                    {
                        "name": m["name"],
                        "version": m["version"],
                        "ok": ok and value == expected,
                        "expected": expected,
                        "actual": value,
                        "origin": m["origin"],
                    }
                )
        return checks
