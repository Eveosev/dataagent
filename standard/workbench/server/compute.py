"""Compute over a locked snapshot, retain source row offsets for later evidence."""

import math
import operator
import re
import statistics
from collections import defaultdict
from datetime import date

from dataagent_standard.analysis import Plan as StandardPlan
from dataagent_standard.analysis import execute, visualize

from .common import label, stop
from .intent import NUMERIC

ORDERS = {">": operator.gt, "<": operator.lt, "<=": operator.le, ">=": operator.ge}
MAX_GROUPS = 1000


def number(value):
    try:
        num = float(value)
        if math.isfinite(num):
            return num
    except ValueError:
        pass
    stop("筛选条件需要有限数值。")


def predicate(space, condition):
    f = condition
    pos, value = space.index(f.key), f.value.strip()
    kind = space.kinds[f.key]
    if f.cmp == "empty":
        return lambda r: not r[pos]
    if f.cmp == "present":
        return lambda r: bool(r[pos])
    if f.cmp == "~":
        return lambda r: value.casefold() in r[pos].casefold()
    compare = {**ORDERS, "=": operator.eq, "!=": operator.ne}[f.cmp]
    if kind == "number":
        val = number(value)
        return lambda r: bool(r[pos]) and compare(float(r[pos]), val)
    if kind == "date":
        try:
            if date.fromisoformat(value).isoformat() != value:
                raise ValueError
        except ValueError:
            stop("日期筛选请使用完整的 YYYY-MM-DD 日期。")
        return lambda r: bool(r[pos]) and compare(r[pos][:10], value)
    elif f.cmp in ORDERS:
        stop("大小比较需要数值列或日期列。")
    return lambda r: bool(r[pos]) and compare(r[pos], value)


def filtered(space, plan):
    predicates = [predicate(space, item) for item in plan.filters]
    return (
        [r for r in space.rows if all(fn(r[2]) for fn in predicates)] if predicates else space.rows
    )


def group_key(row, index, kind, bucket):
    if index is None:
        return "全部"
    v = row[index]
    if not v:
        return None
    if kind == "number":
        return label(float(v))
    if bucket == "quarter":
        return v[:4] + "-Q" + str((int(v[5:7]) + 2) // 3)
    return v[: {"year": 4, "month": 7, "day": 10}[bucket]] if bucket else v


def group_rows(space, plan, rows):
    pos = space.index(plan.group) if plan.group else None
    kind = space.kinds.get(plan.group)
    groups = defaultdict(list)
    for item in rows:
        key = group_key(item[2], pos, kind, plan.bucket)
        groups[key].append(item)
        if len(groups) > MAX_GROUPS:
            stop("超过 1,000 个分组，请先缩小范围或调整分组粒度。")
    return groups


def aggregate(op, pos, kind, rows):
    n = len(rows)
    if op == "count":
        return {"v": n, "n": n, "valid": n}
    vals = [r[pos] for _, _, r in rows if r[pos]]
    if kind == "number":
        vals = list(map(float, vals))
    used = len(vals)
    if op == "missing":
        value = n - used
    elif op == "unique":
        value = len(set(vals))
    elif op == "duplicate":
        value = used - len(set(vals))
    elif not used:
        value = None
    elif op == "median":
        value = statistics.median(vals)
    elif op == "avg":
        value = math.fsum(vals) / used
    else:
        value = {"min": min, "max": max, "sum": math.fsum}[op](vals)
    return {"v": value, "n": n, "valid": used}


def verify(expected, observed):
    if expected["n"] != observed["rows"] or expected["valid"] != observed["used"]:
        stop("原始记录数与查询结果不符，已停止输出。")
    v, got = expected["v"], observed["value"]
    if v == got or (
        v is not None and got is not None and math.isclose(v, got, rel_tol=1e-10, abs_tol=1e-9)
    ):
        return
    stop("独立复算与查询结果不一致，已停止输出。")


def standard(host, space, plan, rows, grouped, total, temporal):
    # Alias columns at the SQL boundary. No submitted names, filters or raw SQL are interpolated.
    keys = list(dict.fromkeys(x for x in [plan.field, plan.group] if x)) or [space.fields[0]]
    indexes = [space.index(k) for k in keys] if plan.field or plan.group else [0]
    aliases = {k: f"c{i}" for i, k in enumerate(keys)}
    columns = [{"name": aliases[k], "kind": space.kinds[k]} for k in keys]

    def typed(v, col):
        if not v:
            return None
        if plan.bucket == "day" and col["name"] == aliases.get(plan.group):
            return v[:10]
        return float(v) if col["kind"] == "number" else v

    data = {
        "columns": columns,
        "records": [
            [typed(r[j], col) for j, col in zip(indexes, columns, strict=True)] for _, _, r in rows
        ],
    }
    request = StandardPlan(
        op="distinct" if plan.op == "unique" else plan.op,
        group=aliases.get(plan.group),
        bucket=plan.bucket or None,
        field=aliases.get(plan.field),
        chart="line" if temporal else "bar",
    )
    try:
        out = execute(host, data, request)
    except (RuntimeError, ValueError, ArithmeticError):
        stop("查询未通过本机引擎复核，请核对字段类型、数据规模或数值精度。")
    verify(total, out["current"]["total"])
    if len(grouped) != len(out["rows"]):
        stop("分组数复核未通过。")
    for row in out["rows"]:
        key = label(row["label"]) if row["label"] is not None else None
        if key not in grouped:
            stop("分组标签复核未通过。")
        verify(grouped[key], row)
    return {
        "engine": "DataAgent · query / validate",
        "verified": True,
        "query": out["current"]["query"]["sql"],
        "columns": aliases,
        "chart": out["chart"],
    }


def prepare(space, plan):
    m = space.index(plan.field) if plan.field else None
    kind = space.kinds.get(plan.field)
    if plan.op in NUMERIC and kind != "number":
        if not any(row[m] for _, _, row in space.rows):
            stop(f"「{plan.field}」整列为空，无法进行数值计算。")
        stop("请选择数值字段。含文本的列不能直接求和或计算均值。")
    temporal = space.kinds.get(plan.group) == "date"
    if plan.bucket and not temporal:
        stop("时间分组需要一个日期字段。")
    rows = filtered(space, plan)
    groups = group_rows(space, plan, rows)
    return m, kind, temporal, rows, groups


def coverage(space, plan):
    m, _, _, rows, groups = prepare(space, plan)
    return {
        "matched": len(rows),
        "overall": len(space.rows),
        "blank": sum(1 for _, _, r in rows if not r[m]) if m is not None else 0,
        "groups": len(groups) if plan.group else None,
    }


def calculate(host, space, plan):
    m, kind, temporal, rows, groups = prepare(space, plan)
    result = {
        "kind": "analysis",
        "title": plan.title,
        "plan": plan.model_dump(),
        "ids": space.ids,
        "matched": len(rows),
        "overall": len(space.rows),
        "edge": space.edge,
        "temporal": temporal,
    }
    if not rows:
        return dict(result, kind="empty", summary="没有符合条件的记录。请检查筛选值或范围。")
    total = aggregate(plan.op, m, kind, rows)
    groups = {k: aggregate(plan.op, m, kind, items) for k, items in groups.items()}
    values = [dict(label=k, **val) for k, val in groups.items()]
    values.sort(
        key=lambda v: (
            (v["label"] is None, v["label"] or "")
            if temporal
            else (v["v"] is None, -(v["v"] or 0), v["label"] or "")
        )
    )
    if plan.op in {"missing", "median", "duplicate"}:
        chart = visualize(
            host,
            [{"label": x["label"], "value": x["v"]} for x in values],
            "line" if temporal else "bar",
        )
        proof = {"engine": "DataAgent · 本机统计", "verified": False, "chart": chart}
    else:
        proof = standard(host, space, plan, rows, groups, total, temporal)
    notes = []
    if plan.op in NUMERIC and total["valid"] < len(rows):
        notes.append(f"跳过 {len(rows) - total['valid']} 条空值。")
    if plan.op == "unique":
        notes.append("不含空值。整体独立去重，各组可能存在重叠。")
    if plan.op == "duplicate":
        notes.append("每个非空值保留首次记录，其余计为重复。")
    if space.edge:
        a, b = space.sources
        notes.append(
            f"按「{a['name']}」逐行匹配「{b['name']}」，关联前后均为 {len(space.rows):,} 行。"
        )
    return dict(result, values=values, total=total, proof=proof, notes=" ".join(notes))


def evidence(space, plan, group=None, grouped=False):
    rows = filtered(space, plan)
    if grouped:
        rows = group_rows(space, plan, rows).get(group, [])
    fields = []
    for source in space.sources:
        prefix = source["name"] + " · " if len(space.sources) > 1 else ""
        fields.append(prefix + "原始位置")
        fields.extend(prefix + k for k in source["headers"])

    def original(item):
        record = []
        for src, i in zip(space.sources, item):
            record.extend([src["anchors"][i], *src["rows"][i]])
        return record

    return fields, rows, original


def overview(assets):
    if len(assets) == 1:
        a = assets[0]
        if a["type"] == "table":
            cols = a["columns"]
            missing = sum(c["missing"] for c in cols)
            names = [c["name"] for c in cols if c["candidate"]]
            types = {"date": "日期", "number": "数值", "text": "文本"}
            return {
                "kind": "profile",
                "title": a["name"] + " · 资料概览",
                "summary": f"{a['count']:,} 行 · {len(cols)} 列 · {missing:,} 个空单元格",
                "notes": "每行唯一的候选字段为 " + "、".join(names[:5])
                if names
                else "没有单列能唯一标识所有记录。",
                "table": {
                    "h": ["字段", "类型", "去重", "缺失"],
                    "r": [[c["name"], types[c["kind"]], c["distinct"], c["missing"]] for c in cols],
                },
            }
        if a["type"] == "schema":
            return {
                "kind": "profile",
                "title": a["name"] + " · 仅结构",
                "summary": "只读取了字段声明。取得明细后才能计算行数或指标。",
                "table": {"h": ["字段", "声明"], "r": a["cols"]},
            }
    names = {"table": "张表", "schema": "结构", "doc": "文档", "report": "成果"}
    return {
        "kind": "profile",
        "title": "资料概览",
        "summary": f"本次查看 {len(assets)} 项资料。",
        "table": {
            "h": ["资料", "类型", "来源"],
            "r": [[a["name"], names[a["type"]], a["file"]] for a in assets],
        },
    }


def quotes(docs, text):
    query = re.search(r'[「“"【]([^」”"】]+)[」”"】]', text)
    term = (
        query[1]
        if query
        else re.sub(
            r"(?:分别|提到|有关|关于|查找|搜索|检索|摘录|帮我|找出|在哪|原文|查看|看看|内容|资料|里面|包含|显示|的|哪些|[，、。？!]|^和)",
            "",
            text,
        ).strip()
    )
    hits, count = [], 0
    for doc in docs:
        for i, line in enumerate(doc["lines"]):
            if line.strip() and term.casefold() in line.casefold():
                count += 1
                if len(hits) < 150:
                    hits.append(
                        {"k": doc["id"], "i": i, "locator": doc["anchors"][i], "line": line[:2000]}
                    )
    return {
        "kind": "quotes",
        "title": f"查找「{term[:100]}」" if term else "原文摘录",
        "term": term,
        "hits": hits,
        "summary": f"在 {len(docs)} 份文档中找到 {count} 条原文。"
        + ("显示前 150 条。" if count > len(hits) else "")
        if count
        else "没有找到匹配原文，请更换关键词。",
    }
