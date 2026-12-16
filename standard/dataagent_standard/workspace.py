"""Local, single-user library. Sources and computed results are immutable snapshots."""

import hmac
import json
import secrets
import sqlite3
from collections import Counter
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from itertools import islice
from pathlib import Path
from threading import RLock
from uuid import uuid4

from .analysis import Plan, compile_query, execute, periods
from .duplex_settings import DuplexSettings
from .explore import Review, Selection, compatible_scope
from .guidance import view_insights
from .harness import VERSION, Harness
from .intake import ingest, is_workbook, validate_name
from .model_settings import ModelSettings
from .planner import Clarify, default_plan, followup_plan, local_plan, model_plan
from .plugins import ROOT
from .sheet_store import SheetRows
from .workbook import Workbook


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


def public_preview(preview):
    """Hide server-only row locators and the adoption signature from the client."""
    result = {k: v for k, v in preview.items() if k != "_signature"}
    for key in ("current", "prior"):
        if result[key]:
            result[key] = {k: v for k, v in result[key].items() if k != "indices"}
    result["insights"] = view_insights(result)
    return result


def _match_metric(metrics, plan):
    key = _measure_key(plan.measure())
    return next((m for m in metrics if m["active"] and _measure_key(m["measure"]) == key), None)


def _check_measure(plan, baseline):
    measure = plan.measure()
    if any(measure.get(k) != baseline.get(k) for k in ("op", "field", "subtract")) or any(
        f not in measure["filters"] for f in baseline.get("filters", [])
    ):
        raise Conflict("实时追问保留原指标和口径筛选。如需变更，请回退并关闭实时预览。")


def _metadata(source):
    return {k: v for k, v in source.items() if k not in ("records", "anchors", "_sheet")}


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
        self.duplex = DuplexSettings(self.home)
        self.harness = Harness(self.home)
        self.lock = RLock()
        self._preview_key = secrets.token_bytes(32)
        with self._db() as db:
            db.executescript("""
              CREATE TABLE IF NOT EXISTS sources(id TEXT PRIMARY KEY, meta TEXT, snapshot TEXT);
              CREATE TABLE IF NOT EXISTS workbooks(id TEXT PRIMARY KEY, report TEXT NOT NULL);
              CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, source TEXT REFERENCES sources(id),
                    summary TEXT, body TEXT, pinned INTEGER NOT NULL DEFAULT 0);
              CREATE TABLE IF NOT EXISTS metrics(source TEXT REFERENCES sources(id),
                    name TEXT, version INTEGER, body TEXT, PRIMARY KEY(source,name,version));
              CREATE TABLE IF NOT EXISTS preview_adoptions(
                    id TEXT PRIMARY KEY, source TEXT REFERENCES sources(id), digest TEXT NOT NULL);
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

    def _source(self, name, body, table, previous, db=None):
        s = ingest(self.host, name, body, uid(), table, db=db)
        s.update(created=now(), demo=False, previous=previous, fde=self.harness.observe(s))
        return s

    @staticmethod
    def _save_source(db, s):
        snapshot = (
            {"sheet": s["_sheet"]} if "_sheet" in s else {k: s[k] for k in ("records", "anchors")}
        )
        db.execute(
            "INSERT INTO sources VALUES(?,?,?)",
            (s["id"], encode(_metadata(s)), encode(snapshot)),
        )

    def add_source(self, name, body, table=None, previous=None):
        if is_workbook(name):
            review = self.review_workbook(name, body, table, previous)
            with closing(review.book):
                return self.save_workbook(review, Selection(version=review.version))
        with self.lock, self._db() as db:
            if previous:
                old = self._meta(db, previous)
            s = self._source(name, body, table, previous, db)
            if previous:
                s["compatible"] = old["schema"] == s["schema"]
                s["candidates"] = (
                    [m for m in self._metrics(db, previous) if m["active"]]
                    if s["compatible"]
                    else []
                )
            self._save_source(db, s)
            return _metadata(s)

    def review_workbook(self, name, body, table=None, previous=None):
        validate_name(name)
        old = None
        if previous:
            with self._db() as db:
                old = self._meta(db, previous)
            table = table or old.get("worksheet")
        book = Workbook(name, body)
        try:
            chosen = None
            if table:
                chosen = next(
                    (s.sheet for s in book.sheets.values() if s.title == table and s.bounds), None
                )
                if not chosen and not previous:
                    raise ValueError("所选工作表没有可读取的数据")
            if previous and not chosen:
                chosen = book.local_regions()[0].sheet
            return Review(book, previous, chosen, old)
        except Exception:
            book.close()
            raise

    def save_workbook(self, review, selection):
        regions = review.selected(selection)
        counts = Counter(r.sheet for r in regions)
        book = review.book
        batch = uid()
        report = {**review.report, "sources": []}
        if regions[0] != next(r for r in review.regions if r.include):
            report["questions"] = []
        with self.lock, self._db() as db:
            old = self._meta(db, review.previous) if review.previous else None
            saved = []
            for i, region in enumerate(regions):
                title = book.sheets[region.sheet].title
                label = f"{title} · {region.range}" if counts[region.sheet] > 1 else title
                source = book.snapshot(db, self.host, uid(), region, label=label)
                previous = review.previous if i == 0 else None
                source.update(created=now(), demo=False, previous=previous, workbook_id=batch)
                if previous:
                    same = compatible_scope(old, book, region)
                    source["compatible"] = same and old["schema"] == source["schema"]
                    source["candidates"] = (
                        [m for m in self._metrics(db, previous) if m["active"]]
                        if source["compatible"]
                        else []
                    )
                saved.append(source)
                report["sources"].append({k: source[k] for k in ("id", "table", "rows", "region")})
            # Publish the primary source last so that it is also the default after reload.
            for source in reversed(saved):
                source["fde"] = self.harness.observe(source)
                self._save_source(db, source)
            db.execute("INSERT INTO workbooks VALUES(?,?)", (batch, encode(report)))
            return {**_metadata(saved[0]), "workbook": report}

    @staticmethod
    def _meta(db, key):
        return _lookup(db, "SELECT meta FROM sources WHERE id=?", key)

    def _load(self, db, key):
        source = self._meta(db, key)
        snapshot = _lookup(db, "SELECT snapshot FROM sources WHERE id=?", key)
        if "sheet" in snapshot:
            source["records"] = SheetRows(self.path, key, source["columns"], snapshot["sheet"])
        else:
            source.update(snapshot)
        return source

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
                    "duplex": self.duplex.public(),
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
                "workbook": (
                    _lookup(db, "SELECT report FROM workbooks WHERE id=?", s["workbook_id"])
                    if s.get("workbook_id")
                    else None
                ),
                "sample": list(islice(s["records"], 10)),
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

    @staticmethod
    def _base(db, key, parent, metrics):
        summary = _lookup(db, "SELECT summary FROM runs WHERE id=? AND source=?", parent, key)
        plan = Plan(**summary["plan"])
        metric = summary["metric"] or _match_metric(metrics, plan)
        return summary["plan"], metric

    @staticmethod
    def _check_metric(metric, metrics):
        if metric and (not metric["active"] or metric not in metrics):
            raise Conflict("口径已更新或撤销，请重新核对分析")

    def mentioned_filters(self, key, question, dimensions):
        """Issue a reference only for unambiguous values explicitly typed in this turn."""
        with self._db() as db:
            source = self._load(db, key)
        matched = {}
        for i, column in enumerate(source["columns"]):
            if column["name"] not in dimensions or column["kind"] != "text":
                continue
            for row in source["records"]:
                value = row[i]
                if value and 2 <= len(value) <= 80 and value in question:
                    matched.setdefault(value, set()).add(column["name"])
        matches = []
        for value, fields in matched.items():
            if len(fields) > 1 or any(value != other and value in other for other in matched):
                raise Clarify("存在同名或重叠的筛选值，请点选要分析的分组。")
            matches.append({"field": next(iter(fields)), "value": value})
        return matches

    def validate_live(self, root, plan=None):
        """Recheck current authority at input, publication and result-read boundaries."""
        key = root["source_id"]
        with self._db() as db:
            source = self._meta(db, key)
            metrics = self._metrics(db, key)
        if source["revision"] != root["revision"]:
            raise Conflict("数据快照已变化，请重新打开分析")
        metric = root.get("metric") or root.get("active_metric")
        self._check_metric(metric, metrics)
        if not metric and _match_metric(metrics, Plan(**root["plan"])):
            raise Conflict("业务口径已更新，请重新打开分析")
        if plan:
            fields = {
                plan.group,
                plan.field,
                plan.subtract,
                plan.date,
                *(f.field for f in plan.filters),
            }
            if fields - {None} - {c["name"] for c in source["columns"]}:
                raise ValueError("分析条件中包含未知字段")
            _check_measure(plan, metric["measure"] if metric else root["plan"])

    def followup(self, key, question, parent, prior=None, focus=None):
        with self._db() as db:
            s = self._load(db, key)
            metrics = self._metrics(db, key)
            base, metric = self._base(db, key, parent, metrics)
        previous = prior or base
        try:
            self._check_metric(metric, metrics)
            measure = metric["measure"] if metric else base
            _check_measure(Plan(**previous), measure)
            plan = followup_plan(question, s, metrics, previous, focus)
            _check_measure(plan, measure)
        except (Clarify, Conflict) as exc:
            return {"review": True, "reason": str(exc), "method": "editor", "plan": previous}
        return {
            "review": False,
            "reason": "",
            "method": "local",
            "plan": plan.model_dump(exclude_none=True),
        }

    def preview(self, key, question, plan, parent=None, method="local"):
        with self._db() as db:
            s = self._load(db, key)
            metrics = self._metrics(db, key)
            if parent:
                base, metric = self._base(db, key, parent, metrics)
                self._check_metric(metric, metrics)
                _check_measure(plan, metric["measure"] if metric else base)
            else:
                metric = _match_metric(metrics, plan)
        result = self._compute(s, question, plan, parent, method, metric)
        fixed = metric["measure"]["filters"] if metric else []
        result.update(
            scope_filters=[f for f in result["plan"]["filters"] if f not in fixed],
            pinned=False,
            active_metric=metric,
        )
        result["_signature"] = hmac.new(
            self._preview_key, encode(result).encode(), sha256
        ).hexdigest()
        return result

    def adopt_preview(self, key, preview):
        """Adopt exactly the computed result. Never repeat an uncertain external call."""
        result = dict(preview)
        signature = result.pop("_signature", None)
        if result.get("source_id") != key or not isinstance(signature, str):
            raise Conflict("无效的预览或数据源")
        body = encode(result).encode()
        digest = sha256(body).hexdigest()
        rid = result.get("id")
        with self.lock, self._db() as db:
            db.execute("BEGIN IMMEDIATE")
            reserved = db.execute(
                "SELECT digest FROM preview_adoptions WHERE id=? AND source=?", (rid, key)
            ).fetchone()
            if reserved:
                if digest != reserved[0]:
                    raise Conflict("预览内容已变化，请重新计算")
                if db.execute("SELECT 1 FROM runs WHERE id=? AND source=?", (rid, key)).fetchone():
                    return self.result(rid)
                raise Conflict("采用回执待核对，请勿重复提交")
            if not hmac.compare_digest(
                signature, hmac.new(self._preview_key, body, sha256).hexdigest()
            ):
                raise Conflict("预览失效或内容已变化，请重新计算")
            s = self._meta(db, key)
            if result["revision"] != s["revision"]:
                raise Conflict("数据快照已变化，请重新计算")
            self._prior(db, key, result["parent"])
            self._check_metric(result["metric"], self._metrics(db, key))
            db.execute("INSERT INTO preview_adoptions VALUES (?,?,?)", (rid, key, digest))
            # Reserve before FDE. A reservation with no run means the outcome is unknown.
            db.commit()
            db.execute("BEGIN IMMEDIATE")
            self._check_metric(result["metric"], self._metrics(db, key))
            result.pop("pinned")
            result.pop("active_metric")
            return self._save_run(db, s, result)

    def run(self, key, question, plan, parent=None, method="editor"):
        with self.lock, self._db() as db:
            s = self._load(db, key)
            self._prior(db, key, parent)
            return self._run(db, s, question, plan, parent, method)

    def _run(self, db, s, question, plan, parent, method):
        metric = _match_metric(self._metrics(db, s["id"]), plan)
        result = self._compute(s, question, plan, parent, method, metric)
        return self._save_run(db, s, result)

    def _compute(self, s, question, plan, parent, method, metric):
        result = execute(self.host, s, plan)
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
            id=uid(),
            source_id=s["id"],
            created=now(),
            question=question,
            method=method,
            title=title,
            unit=metric["unit"] if metric else "",
            parent=parent,
            metric=metric,
            evidence=None,
            revision=s["revision"],
        )
        return result

    def _save_run(self, db, s, result):
        rid = result["id"]
        result["evidence"] = self.harness.adopt(s, result["question"], rid)
        db.execute(
            "INSERT INTO runs(id,source,summary,body) VALUES (?,?,?,?)",
            (rid, s["id"], encode(_head(result)), encode(result)),
        )
        return self._present(db, result, False)

    def _present(self, db, result, pinned):
        result = public_preview(result)
        metrics = self._metrics(db, result["source_id"])
        if "scope_filters" in result and result["metric"]:
            metric = result["metric"]
            active = metric if metric in metrics and metric["active"] else None
        else:
            active = _match_metric(metrics, Plan(**result["plan"]))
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
            page = indices[offset : offset + limit]
            rows = s["records"]
            return {
                "total": len(indices),
                "offset": offset,
                "fields": [c["name"] for c in s["columns"]],
                "records": rows.evidence(db, page)
                if isinstance(rows, SheetRows)
                else [{"index": i, "values": rows[i], "anchor": s["anchors"][i]} for i in page],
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
