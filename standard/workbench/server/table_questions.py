"""Local table lookups and the two turns of a field interpretation decision."""

import re

from . import compute, intent, readings
from .common import stop

_SHOW = re.compile(
    r"(?:请|帮我|我想|先|看|查看|显示|列出|给我|展示|预览|一下|这份|这张|表|的|原始|原文|数据|记录|明细|样例|内容|原表|样本|[。！？?])*"
)
_LIMIT = re.compile(r"前([0-9]{1,5}|一|两|二|三|四|五|六|七|八|九|十)(?:行|条)")
_DECISIONS = {
    "counter": re.compile(
        r"(?:累计(?:读数|值|数值|表值)?|累积(?:读数|值)?|相减|差值|两次读数相减|前者|第一种)"
    ),
    "period": re.compile(
        r"(?:时段|各时段|每时段|每个时段|单段|每段|区间|分段|分时|本段|单次|每(?:\d+|十五)(?:分钟|小时))(?:的)?(?:用量|消耗量|电量|用电量|值|读数)|后者|第二种|增量"
    ),
    "skip": re.compile(r"(?:先不算|暂不计算|先不计算|跳过|稍后|不确定|先跳过|不知道|暂时不算)"),
}


def _preview_size(text):
    clean = re.sub(r"\s", "", text)
    match = _LIMIT.search(clean)
    if match:
        if not _SHOW.fullmatch(clean[: match.start()] + clean[match.end() :]):
            return None
        num = match[1].replace("两", "二")
        n = int(num) if num.isdigit() else "〇一二三四五六七八九十".index(num)
        if n < 1:
            stop("请指定至少一行记录。")
        return min(n, 20)
    if re.search(r"原始|预览|样例|样本|明细|原表", clean) and _SHOW.fullmatch(clean):
        return 5
    return None


def is_table_question(text):
    return _preview_size(text) is not None or readings.wants_reading(text)


def inspect_table(p, key, text):
    meta = p.available(key)
    limit = _preview_size(text)
    if limit is not None:
        asset = p.load(key)
        # Turn history is part of state. Bound the inline sample, not the source snapshot.
        fields = asset["headers"][:12]
        rows = [
            [v[:240] + "…" if len(v) > 240 else v for v in r[:12]] for r in asset["rows"][:limit]
        ]
        return {
            "kind": "sample",
            "title": f"{asset['name']} · 原始记录",
            "summary": f"共 {asset['count']:,} 行、{len(asset['headers'])} 列。"
            f"显示前 {len(rows)} 行"
            + ("、前 12 列。" if len(fields) < len(asset["headers"]) else "。"),
            "table": {"h": fields, "r": rows},
        }
    if readings.wants_reading(text):
        result = readings.analyze(p.load(key), text, meta.get("readingRules", {}))
        if result:
            result["request"] = text
        return result
    return None


def _choice(text):
    # Only a direct assertion can create a project default. A question, a negation
    # or an unrelated follow-up should never be turned into a durable decision.
    clean = re.sub(r"[\s，,。！!]", "", text)
    if len(clean) > 60:
        return None
    clean = re.sub(
        r"^(?:请|就|这个|这是|是|按|用|采用|应该是|这列是|它是|数据是|确认为)+", "", clean
    )
    if _DECISIONS["skip"].fullmatch(clean):
        return "skip"
    clean = re.sub(r"(?:来计算|计算|处理|来算|算吧|算|即可|就行|吧|的)$", "", clean)
    return next((k for k, pat in _DECISIONS.items() if pat.fullmatch(clean)), None)


def decision_for(previous, text):
    """Recognize an answer to the active decision without running its calculation."""
    date_prompt = previous and previous["kind"] == "date_question"
    decision = _choice(text)
    field = None
    if date_prompt:
        field = next(
            (
                s
                for s in previous["options"]
                if text.strip() in {s, f"按{s}", f"按「{s}」", f"用{s}"}
            ),
            None,
        )
        decision = "date" if field else "skip" if decision == "skip" else None
    return decision, field


def reply(p, task, previous, text, reply_to):
    """Resolve exactly the last prompt of this task, never another task's last selection."""
    decision, field = decision_for(previous, text)
    date_prompt = previous and previous["kind"] == "date_question"
    if (
        not decision
        or not previous
        or previous["kind"] not in ("reading_question", "date_question")
    ):
        if reply_to:
            stop("待确认的问题已改变，请打开当前任务重新核对。", 409)
        return None
    if reply_to:
        latest = p.db.execute(
            "SELECT id FROM turns WHERE project=? AND task=? ORDER BY rowid DESC LIMIT 1",
            (p.pid, task),
        ).fetchone()
        if not latest or latest[0] != reply_to:
            stop("任务已有新回复，请重新核对。", 409)
    if p.blocked(previous):
        stop("引用的资料已受限。", 403)
    if p.stale(previous):
        stop("资料已更新，请在新版本上重新提问。", 409)
    key = previous["used"][0]
    bound = {"used": [key], "versions": previous["versions"]}
    if decision == "skip":
        return dict(
            bound,
            kind="reading_skipped",
            title="已保留原始资料",
            summary="这次先不计算，资料仍可预览和引用。",
        )
    if date_prompt:
        current = p.available(key).get("dateField")
        if current and current != field:
            stop("统计日期已在另一任务中确定，请在资料详情中核对。", 409)
        plan = intent.validate({**previous["datePlan"], "group": field})
        answer = compute.calculate(p.host, p.space([key]), plan)
        return dict(
            answer,
            **bound,
            dateBasis={"field": field, "basis": "project" if current else "confirmed"},
        )
    field = previous["field"]
    rules = p.available(key).get("readingRules", {})
    if field in rules and rules[field] != decision:
        stop("其他任务已确定此列的口径。请在资料详情中核对或修改。", 409)
    result = readings.analyze(p.load(key), previous["request"], {**rules, field: decision})
    if (
        not result
        or result["kind"] != "reading"
        or result["field"] != field
        or result["method"] != decision
    ):
        stop("资料或计算条件已变化，请重新提问。", 409)
    return dict(
        result,
        **bound,
        request=previous["request"],
        basis="project" if field in rules else "confirmed",
    )


def commit_rule(p, answer):
    """Called in the same write transaction as the calculation result."""
    if answer.get("snapshot"):
        return
    if "dateBasis" in answer or answer["kind"] == "date_question":
        key = answer["used"][0]
        date = answer.get("dateBasis", {})
        if date.get("basis") == "confirmed":
            p.change_date_field(key, answer["versions"][key], date["field"], None)
        elif p.available(key).get("dateField") != date.get("field"):
            stop("统计日期已变化，请刷新后再试。", 409)
    if answer["kind"] not in ("reading_question", "reading"):
        return
    key = answer["used"][0]
    field = answer["field"]
    current = p.available(key).get("readingRules", {}).get(field)
    if answer.get("basis") == "confirmed":
        p.change_reading_rule(key, answer["versions"][key], field, answer["method"], None)
    elif (answer.get("basis") == "project" and current != answer["method"]) or (
        answer["kind"] == "reading_question" and current
    ):
        stop("计算期间字段口径已改变，请重新提问。", 409)
