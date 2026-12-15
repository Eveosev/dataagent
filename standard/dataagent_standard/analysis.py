"""Only typed plans cross the execution boundary. The database is a read-only snapshot."""

import math
import sqlite3
from calendar import monthrange
from contextlib import closing
from datetime import date, timedelta
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(min_length=1, max_length=120)]
Day = Annotated[str, StringConstraints(pattern=r"^\d{4}-\d{2}-\d{2}$")]
OPERATIONS = {
    "sum": "合计",
    "avg": "平均值",
    "min": "最小值",
    "max": "最大值",
    "count": "记录数",
    "distinct": "去重计数",
}


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class Filter(Input):
    field: Name
    value: str | float = Field(...)


class Measure(Input):
    op: Literal["sum", "avg", "min", "max", "count", "distinct"]
    field: Name | None = None
    subtract: Name | None = None
    filters: list[Filter] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def check(self):
        if (self.op == "count") != (self.field is None):
            raise ValueError("请选择要汇总的字段，记录数无需字段")
        if self.subtract and (self.op in ("distinct", "count") or self.field == self.subtract):
            raise ValueError("请给出不同的数值列")
        if len({f.field for f in self.filters}) != len(self.filters):
            raise ValueError("同一个筛选字段只能选择一个值")
        if any(len(str(f.value)) > 512 for f in self.filters):
            raise ValueError("筛选值过长")
        return self

    def expression(self):
        if self.op == "count":
            text = OPERATIONS[self.op]
        else:
            arg = self.field + (f" − {self.subtract}" if self.subtract else "")
            text = f"{OPERATIONS[self.op]}（{arg}）"
        return text + "".join(f" · {f.field} = {f.value}" for f in self.filters)


class Plan(Measure):
    group: Name | None = None
    bucket: Literal["day", "month", "quarter", "year"] | None = None
    date: Name | None = None
    period: Literal["all", "month", "quarter", "year", "custom"] = "all"
    start: Day | None = None
    end: Day | None = None
    compare: Literal["none", "previous", "year"] = "none"
    chart: Literal["bar", "line", "table"] = "bar"

    @model_validator(mode="after")
    def periods(self):
        if self.bucket and not self.group:
            raise ValueError("时间分组需要日期列")
        if self.period != "all" and not self.date:
            raise ValueError("请选择日期列")
        if self.period == "custom":
            if (
                not self.start
                or not self.end
                or date.fromisoformat(self.start) > date.fromisoformat(self.end)
            ):
                raise ValueError("请选择完整且有效的起止日期")
        elif self.start or self.end:
            raise ValueError("指定起止日期时请使用自定义时间范围")
        if self.compare != "none" and self.period == "all":
            raise ValueError("比较分析需要明确的时间范围")
        if self.compare != "none" and self.group == self.date:
            raise ValueError("时间趋势请关闭跨期对比，或按区域等维度对比")
        return self

    def measure(self):
        return self.model_dump(include=set(Measure.model_fields), exclude_none=True)


def _shift(day, months):
    year, month = divmod(day.year * 12 + day.month - 1 + months, 12)
    if not 1 <= year <= 9999:
        raise ValueError("日期超出支持范围")
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def periods(plan, source):
    if plan.period == "all":
        return [None]
    column = next(
        (c for c in source["columns"] if c["name"] == plan.date and c["kind"] == "date"), None
    )
    if not column:
        raise ValueError("请选择有效的日期字段")
    latest = date.fromisoformat(column["max"])
    months = {"month": 1, "quarter": 3, "year": 12}.get(plan.period)
    if months:
        start = latest.replace(month=((latest.month - 1) // months) * months + 1, day=1)
        finish = _shift(start, months) - timedelta(days=1)
        end = min(finish, latest)
    else:
        start, end = date.fromisoformat(plan.start), date.fromisoformat(plan.end)
    spans = [(start, end)]
    if plan.compare == "year":
        spans.append((_shift(start, -12), _shift(end, -12)))
    elif plan.compare == "previous":
        if months:
            earlier = _shift(start, -months)
            # Compare a partial period with an equal number of elapsed days, at most a full period.
            until = start - timedelta(days=1)
            spans.append((earlier, until if end == finish else min(until, earlier + (end - start))))
        else:
            length = end - start + timedelta(days=1)
            spans.append((start - length, start - timedelta(days=1)))
    if any(s.year < 1 or e.year > 9998 for s, e in spans):
        raise ValueError("日期范围超出支持上限")
    return [{"start": s.isoformat(), "end": e.isoformat()} for s, e in spans]


def _bind(source, plan, span):
    columns = {c["name"]: c["kind"] for c in source["columns"]}
    result = plan.model_dump(
        include={"op", "field", "subtract", "group", "bucket", "filters"}, exclude_none=True
    )
    for f in result["filters"]:
        if columns.get(f["field"]) == "number":
            try:
                value = float(f["value"])
            except ValueError as exc:
                raise ValueError("数值列需要数字筛选值") from exc
            if not math.isfinite(value):
                raise ValueError("无效数值")
            f["value"] = value
        elif not isinstance(f["value"], str):
            raise ValueError("文本列请使用文本筛选值")
    if span:
        result.update(
            date=plan.date,
            start=span["start"],
            end=(date.fromisoformat(span["end"]) + timedelta(days=1)).isoformat(),
        )
    return result


def _snapshot(source, db):
    definitions = []
    for c in source["columns"]:
        quoted = '"' + c["name"].replace('"', '""') + '"'
        definitions.append(quoted + (" REAL" if c["kind"] == "number" else " TEXT"))
    db.execute('CREATE TABLE "data" (' + ",".join(definitions) + ")")
    markers = ",".join("?" for _ in definitions)
    db.executemany(f'INSERT INTO "data" VALUES ({markers})', source["records"])
    db.commit()
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")


def compile_query(host, source, plan, span):
    spec = _bind(source, plan, span)
    return host.call(
        "data_query",
        columns=[{"name": c["name"], "kind": c["kind"]} for c in source["columns"]],
        plan=spec,
    )


def _run(host, db, source, plan, span):
    sql = compile_query(host, source, plan, span)

    def fetch(key):
        return db.execute(sql[key], sql["params"])

    groups = [dict(row) for row in fetch("sql")]
    total = dict(fetch("totalSql").fetchone())
    detail = fetch("detailSql").fetchall()
    check = host.call(
        "data_validate", op=plan.op, values=[r[1] for r in detail], actual=total["value"]
    )
    if (
        not check["ok"]
        or any(check[k] != total[k] for k in ("rows", "used"))
        or any(sum(g[k] for g in groups) != total[k] for k in ("rows", "used"))
    ):
        raise ValueError("合计值或覆盖行数复核未通过，已停止生成报告")
    return {
        "total": total,
        "groups": groups,
        "span": span,
        "query": sql,
        "check": check,
        "indices": [r[0] - 1 for r in detail],
    }


def change(value, base):
    if value is None or base in (None, 0):
        return None
    return (value - base) / abs(base)


def execute(host, source, plan):
    try:
        spans = periods(plan, source)
    except (OverflowError, ValueError) as exc:
        raise ValueError("时间范围无效，请检查日期列与比较周期") from exc
    with closing(sqlite3.connect(":memory:")) as db:
        _snapshot(source, db)
        results = [_run(host, db, source, plan, span) for span in spans]
    current = results[0]
    prior = results[1] if len(results) > 1 else None
    rows = current.pop("groups")
    if prior:
        history = {r["label"]: r for r in prior.pop("groups")}
        if plan.group:
            present = {r["label"] for r in rows}
            rows.extend(
                {"label": k, "value": None, "rows": 0, "used": 0}
                for k in history
                if k not in present
            )
        for row in rows:
            old = history.get(row["label"])
            row["base"] = old["value"] if old else None
            row["change"] = change(row["value"], row["base"])
    if (
        not plan.group
        and not current["total"]["rows"]
        and (not prior or not prior["total"]["rows"])
    ):
        rows = []
    points = [{k: r[k] for k in ("label", "value")} for r in rows]
    chart = host.call("data_visualize", chart=plan.chart, points=points)
    return {
        "plan": plan.model_dump(exclude_none=True),
        "expression": plan.expression(),
        "current": current,
        "prior": prior,
        "rows": rows,
        "chart": chart,
        "change": change(current["total"]["value"], prior["total"]["value"]) if prior else None,
    }
