"""Ground a question in the selected schema. Unconsumed constraints stop execution."""

import json
import re
from typing import Literal

from pydantic import Field, ValidationError, model_validator

from dataagent_standard.analysis import Input
from dataagent_standard.chat_transport import chat
from dataagent_standard.planner import Clarify

from .common import encode, stop

OPS = {
    "count": "记录数",
    "unique": "去重计数",
    "sum": "合计",
    "avg": "平均值",
    "min": "最小值",
    "max": "最大值",
    "median": "中位数",
    "missing": "缺失数",
    "duplicate": "重复数",
}
NUMERIC = {"avg", "sum", "median", "min", "max"}
BUCKETS = {"day": "日", "month": "月", "quarter": "季度", "year": "年"}
TOKENS = {
    "unique": r"去重(?:后的?)?(?:计数|统计|人数|数量|个数)?|不重复(?:的)?|不同的?|唯一值(?:计数)?|\b(?:count\s+)?(?:distinct|unique)\b",
    "missing": r"缺失(?:值|数|量|情况)?|空值(?:数|量)?|为空|\b(?:missing|nulls?)\b",
    "duplicate": r"重复(?:值|数|项|记录)?|\bduplicates?\b",
    "median": r"中位数?|\bmedian\b",
    "avg": r"平均(?:值|数)?|均值|\b(?:average|mean|avg)\b",
    "min": r"最低(?:值)?|最小(?:值)?|\bmin(?:imum)?\b",
    "max": r"最高(?:值)?|最大(?:值)?|\bmax(?:imum)?\b",
    "sum": r"求和|合计|加总|总和|总计|总量|总(?=￦)|\b(?:sum|total)\b",
    "count": r"记录数|行数|总数|次数|计数|数量|条数|(?:一共|总共)?(?:有)?(?:多少|几)(?:条|行|笔|次|个)|\b(?:count|how many)\b",
}
COMPARE = {
    "==": "=",
    "＝": "=",
    "为": "=",
    "等于": "=",
    "不等于": "!=",
    "不小于": ">=",
    "不大于": "<=",
    "大于": ">",
    "小于": "<",
    "至少": ">=",
    "至多": "<=",
    "超过": ">",
    "低于": "<",
    "包含": "~",
}
COMPARISON = (
    r"(>=|<=|!=|==|=|＝|>|<|不等于|不小于|不大于|等于|大于|小于|至少|至多|超过|低于|为|包含)"
)
FILTER = r"(?:筛选出?|仅看|只看|只统计|只算|只要|仅限|限定|其中|where\b|filter\b)"
VALUE = r"""(?:"([^"]+)"|「([^」]+)」|“([^”]+)”|'([^']+)'|([^，。；,;？!！?\s]+))"""
IGNORE = re.compile(
    r"[\s，。、！：；,.:;!?？()]|请|帮我|能否|我想|一下|这张表|这份表|这份数据|这张|数据表|"
    r"的|对应|显示|结果|是多少|有多少|多少|进行|计算|统计|查看|看看|分别|各自|列出|展示|"
    r"改为|改成|改用|再看|换成|换为|对比|变化|趋势|画图|绘图|图表|分组|分布|明细|汇总|"
    r"记录|重新|分析|按照|按|以|和|用|与|及|值|做|求|算|了|是|吧|呢|"
    r"\b(?:the|of|what|is|are|how|many|rows|records|and|show|me|please|calculate|group|per)\b",
    re.IGNORECASE,
)
OVERVIEW = re.compile(
    r"(?:请|帮我|先|我想|分析|概览|字段|数据|资料|检查|质量|体检|看看|结构|查看|有哪些|什么|了解|"
    r"一下|表|信息|的|这份|里|有|原文|介绍|overview|profile|describe|schema|[？?。！\s])*$",
    re.IGNORECASE,
)
REF = re.compile(r"⟪([A-Za-z0-9_]+)⟫")


class Filter(Input):
    key: str = Field(min_length=1, max_length=256)
    cmp: Literal["=", "!=", ">", "<", ">=", "<=", "~", "empty", "present"]
    value: str = Field(default="", max_length=1024)

    @model_validator(mode="after")
    def has_value(self):
        if self.cmp not in {"empty", "present"} and not self.value.strip():
            raise ValueError("筛选内容为空")
        return self


class Plan(Input):
    op: Literal["count", "sum", "avg", "median", "min", "max", "unique", "missing", "duplicate"]
    field: str = Field(default="", max_length=256)
    group: str = Field(default="", max_length=256)
    bucket: Literal["", "day", "month", "quarter", "year"] = ""
    filters: list[Filter] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def coherent(self):
        if bool(self.field) == (self.op == "count") or (self.bucket and not self.group):
            raise ValueError("请选择字段和计算方式")
        return self

    @property
    def measure(self):
        return " · ".join(filter(None, [self.field, OPS[self.op]]))

    @property
    def title(self):
        group = "按" + self.group if self.group else ""
        if self.bucket:
            group += "（" + BUCKETS[self.bucket] + "）"
        names = {"empty": "为空", "present": "非空", "~": "包含"}
        return " · ".join(
            filter(
                None,
                [
                    group,
                    self.measure,
                    *[f"{f.key} {names.get(f.cmp, f.cmp)} {f.value}".strip() for f in self.filters],
                ],
            )
        )


def mentions(question, assets, *, allow_plain_at=False):
    names = sorted(((a["name"], a["id"]) for a in assets), key=lambda x: -len(x[0]))

    def replace(m):
        for name, asset_id in names:
            if m[1].startswith(name):
                return "⟪" + asset_id + "⟫" + m[1][len(name) :]
        return m[0]

    # Literal email addresses in filters and quotation searches are not asset references.
    mention = r"(?<![A-Za-z0-9_+.%\-])[@＠]"
    raw = re.sub(mention + r"([^@＠\n⟪]+)", replace, question)
    ids = list(dict.fromkeys(REF.findall(raw)))
    text = REF.sub(" ", raw).lstrip(" \n，,、和及与").strip()
    if allow_plain_at and not ids and not re.search(r"[⟪⟫]", text):
        # Plain text can include decorators, handles and references to @ itself.
        return raw, ids, text
    if re.search(mention + r"|[⟪⟫]", text) or set(ids) - {a["id"] for a in assets}:
        stop("这个引用不在当前项目里。请从 @ 列表中重新选择。", choices=True)
    return raw, ids, text


def extract(space, query, prior=None, *, date_choice=None):
    fields = space.fields
    keys = sorted(fields, key=len, reverse=True)
    text = query.strip()
    opts = {"field": "", "group": "", "op": "count", "bucket": "", "filters": []}
    if prior:
        opts.update(prior)
    filters = list(opts["filters"])
    changed = False
    if re.search(r"取消筛选|清除筛选|移除筛选|所有记录|全部记录|全部数据|不筛选|恢复全部", text):
        filters.clear()
        changed = True
        text = re.sub(
            r"取消筛选|清除筛选|移除筛选|所有记录|全部记录|全部数据|不筛选|恢复全部", "", text
        )
    if re.search(r"取消分组|不分组|合在一起", text):
        opts.update(group="", bucket="")
        changed = True
        text = re.sub(r"取消分组|不分组|合在一起", "", text)

    touched = set()

    def add(key, cmp, value):
        nonlocal filters, changed
        if key in touched:
            stop("同一列出现多个筛选条件，请在分析条件中逐条设置。")
        filters = [f for f in filters if f["key"] != key]
        filters.append({"key": key, "cmp": cmp, "value": value})
        touched.add(key)
        changed = True

    if "￦" in text:
        stop("请使用可选的字段名称。")

    # A column named "t" must never consume the t in "count" or "total".
    # Restrict ASCII token boundaries, still allowing mixed phrases such as 按id分组.
    def name_pattern(key):
        before = r"(?<![a-zA-Z0-9_])" if re.match("[a-zA-Z0-9_]", key) else ""
        after = r"(?![a-zA-Z0-9_])" if re.search("[a-zA-Z0-9_]$", key) else ""
        return before + "(?ai:" + re.escape(key) + ")" + after

    names = "|".join(map(name_pattern, keys))
    canonical = {x.casefold(): x for x in keys}

    def condition(m):
        key, op = canonical[m[1].casefold()], m[2]
        val = next(v for v in m.groups()[2:] if v is not None)
        if op in ("为", "等于", "=") and val in ("空", "空值"):
            add(key, "empty", "")
        else:
            add(key, COMPARE.get(op, op), val)
        return " "

    text = re.sub(rf"(?:{FILTER}\s*)?({names})\s*{COMPARISON}\s*{VALUE}", condition, text)

    def implicit(m):
        value = next(v for v in m.groups() if v is not None)
        matches = [
            k for i, k in enumerate(fields) if any(row[i] == value for _, _, row in space.rows)
        ]
        if len(matches) != 1:
            stop(f"无法将「{value[:60]}」唯一对应到某一列，请指明“字段 = 值”。")
        add(matches[0], "=", value)
        return " "

    text = re.sub(FILTER + r"\s*" + VALUE, implicit, text, flags=re.IGNORECASE)
    opts.update(filters=filters)

    def token(m):
        return f"￦{fields.index(canonical[m[0].casefold()])}￦"

    text = re.sub(names, token, text)
    group_match = re.search(
        r"(?:按照|按|以|各|每|(?:group\s+)?by\b|per\b)\s*"
        r"(?:照)?\s*(￦\d+￦|日期|天|日|月|季度|年|day|month|quarter|year)",
        text,
        re.IGNORECASE,
    )
    if group_match:
        key = group_match[1]
        if key.startswith("￦"):
            opts.update(group=fields[int(key[1:-1])], bucket="")
        else:
            dates = [k for k in fields if space.kinds[k] == "date"]
            if len(dates) > 1 and date_choice is not None:
                date_choice["options"] = dates
                # Do not execute an underspecified plan. Validate the rest of the
                # query first, so an unrelated error cannot create a date rule.
                dates = [date_choice.get("field") or ""]
            if len(dates) != 1:
                stop("请在分析条件中选择一个日期字段。")
            grain = {
                "日期": "day",
                "日": "day",
                "天": "day",
                "月": "month",
                "季度": "quarter",
                "年": "year",
            }.get(key, key.lower())
            opts.update(group=dates[0], bucket=grain)
        changed = True
        text = text[: group_match.start()] + " " + text[group_match.end() :]
    if re.search(r"按|每年|每月|每日|\bby\b", text):
        stop("分组字段不明确，请在分析条件中指定。")
    requested = []
    for op, pattern in TOKENS.items():
        text, n = re.subn(pattern, " ", text, flags=re.IGNORECASE)
        if n:
            requested.append(op)
    if len(requested) > 1 and "count" in requested:
        requested.remove("count")
    if len(requested) > 1:
        stop("一次请选择一种计算方式。")
    measures = list(dict.fromkeys(fields[int(n)] for n in re.findall(r"￦(\d+)￦", text)))
    op = requested[0] if requested else ("sum" if "汇总" in text and len(measures) == 1 else "")
    if op:
        opts["op"] = op
        changed = True
    elif not prior and not (group_match and not measures):
        stop("请指定计算方式，例如记录数、合计、均值或去重计数。")
    if len(measures) > 1:
        stop("出现多个统计字段，请区分计算列和分组列。")
    if opts["op"] == "count":
        if measures and measures[0] != opts["group"]:
            stop("统计全部记录，还是字段的去重数？请核对计算方式。")
        opts["field"] = ""
    elif measures:
        opts["field"] = measures[0]
        changed = True
    elif not opts["field"]:
        numbers = [k for k in fields if space.kinds[k] == "number" and k != opts["group"]]
        if len(numbers) == 1 and opts["op"] in NUMERIC:
            opts["field"] = numbers[0]
        else:
            stop("请指明要计算的字段。")
    rest = IGNORE.sub("", re.sub(r"￦\d+￦", "", text))
    if rest or not changed:
        stop(f"还有条件未识别「{rest[:48] or query[:48]}」，已暂停计算。请核对分析条件。")
    if date_choice and date_choice.get("options") and not date_choice.get("field"):
        date_choice["plan"] = opts
        return None
    return validate(opts)


def validate(data):
    try:
        return Plan.model_validate(data)
    except ValidationError:
        stop("请核对计算方式、字段、分组和筛选条件。")


def complete(connection, prompt):
    """Use the same bounded text transport for analysis, settings and file reading."""
    return chat(connection, [{"role": "user", "content": prompt}], stream=False, timeout=90)


def propose(space, question, prior, connection, complete_plan=None):
    if not connection:
        stop("尚未配置文本模型，可以使用本机分析或手动选择条件。")
    # Only the question, schema, and optional prior conditions are shared on explicit request.
    prompt = (
        "根据用户问题和字段名给出一个只读分析计划。只输出满足以下 JSON Schema 的对象。"
        "不得返回 SQL，不要猜测筛选值、日期范围或不存在的字段，不明确时返回 {}。"
        "field 是指标字段，group 是可选分组，count 的 field 留空。"
        + encode(Plan.model_json_schema())
        + "\n"
        + encode({"fields": space.kinds, "question": question, "previous": prior})
    )
    try:
        result = (complete_plan or complete)(connection, prompt)
        fenced = re.fullmatch(r"```(?:json)?\s*([\s\S]+?)\s*```", result.strip(), re.IGNORECASE)
        data = json.loads(fenced[1] if fenced else result)
        return Plan.model_validate(data)
    except Clarify as exc:
        stop(str(exc), modelIssue=True)
    except (ValueError, RuntimeError, OSError):
        stop("模型没有返回可以核对的条件，未执行查询。请改用本机分析或手动选择。")
