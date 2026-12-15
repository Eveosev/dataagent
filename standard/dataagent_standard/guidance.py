"""Read-only annotations and explanations. Values come only from the current result."""

import re
from decimal import ROUND_HALF_UP, Decimal

from .planner import Clarify

_GUIDES = {
    "chart": ("types", "在图表右上角选择柱状图、折线图或表格。切换图形会保留统计口径。"),
    "filters": ("filters", "点击分析结果底部的公式，调整分组、周期或筛选，核对后预览结果。"),
    "evidence": ("evidence", "点击结果底部的「已复核」，查看统计口径、时间范围和独立复算结果。"),
    "adopt": ("adopt", "预览后先核对范围和数值，再点「采用结果」写入分析历史。"),
    "group": ("chart", "点击图表中的分组即可选中，再用「这个」指代它继续提问。"),
    "total": ("summary", "先看本期汇总，再核对图表上方的时间范围和比较期。"),
}
_POINT = r"高亮|圈出|圈一下|标出|选中|标记"
_EXPLAIN = r"解释|讲解|解读|说明|介绍|讲讲"
_SELECTION = r"这个|这一个|这一项|这里|选中项|选中的"
_GROWTH = r"贡献|净增|增量|增长(?:额|最多|最大|最高|了?多少)"
_TOP = r"最高|最大(?!值)|最多|第一名"
_VALUE = r"(?:是|有)?多少(?:呢|啊)?$|^(?:" + _SELECTION + r")呢$"


def view_intent(question: str) -> str | None:
    """Recognize questions about the current view before allowing a new preview."""
    text = re.sub(r"[\s，。！？,?!]", "", question)
    if re.search("教我|怎么|如何|怎样|在哪|哪里|操作步骤", text):
        return "guide"
    if re.search(_POINT, re.sub("(?:选中|高亮)的", "", text)):
        return "highlight"
    if any(re.search(pattern, text) for pattern in (_EXPLAIN, _GROWTH, _TOP)):
        return "explain"
    if re.search(_VALUE, text) and not re.search("只看|只要|换成|改为|按|分组|筛选", text):
        return "explain"
    return None


def _selection(view, focus, label):
    if not focus or focus.get("field") != view["plan"].get("group") or focus.get("value") is None:
        raise Clarify("请先选中图表或表格里的一个分组")
    if label is not None and label != focus["value"]:
        raise Clarify("选区与指定分组不一致，请重新选择")
    return focus["value"]


def local_action(question: str, view: dict, focus: dict | None, mode: str = "auto") -> dict | None:
    """Recognize requests about this view; leave ordinary query changes to the planner."""
    text = re.sub(r"[\s，。！？,?!]", "", question)
    kind = "guide" if mode == "teach" else view_intent(text)
    if not kind:
        return None
    growth = re.search(_GROWTH, text)
    top = re.search(_TOP, text)
    if re.search("增长率|增幅|涨幅", text):
        raise Clarify("增幅和净增额不同，请选择净增额或打开分组详情查看变化率")
    action = {"kind": kind}
    labels = [
        r["label"] for r in view["rows"] if r["label"] is not None and str(r["label"]) in text
    ]
    if len(labels) > 1:
        raise Clarify("问题中有多个分组，请先选一个")
    if labels:
        action["label"] = labels[0]
    if growth or top or (kind == "explain" and re.search(_VALUE, text)):
        # Only answer a value or ranking for the current metric and dimension.
        residue = text
        scope = view.get("scope_filters", [])
        if len(scope) == 1 and not labels and scope[0] in view["plan"].get("filters", []):
            residue = residue.removeprefix(str(scope[0]["value"]))
        metric = (view.get("active_metric") or {}).get("name") or view["title"]
        for term in (*labels, view["plan"].get("group"), metric):
            if term is not None:
                residue = residue.replace(str(term), "")
        if not growth and not top:
            residue = re.sub(
                _SELECTION + "|请问|本期|当前|整体|合计|总计|的|是|有|多少|呢|啊", "", residue
            )
            if residue:
                raise Clarify("请按当前分组和指标提问，或先调整分析条件")
            if re.search(_SELECTION, text):
                action["label"] = _selection(view, focus, action.get("label"))
            return dict(action, target="group" if "label" in action else "total")
        residue = re.sub(
            _SELECTION
            + "|"
            + _POINT
            + "|"
            + _EXPLAIN
            + "|请|给我|帮我|告诉我|帮忙|教我|怎么|如何|看|本期|当前|我问的是|带来"
            "|贡献率|贡献|增长额|增长|净增额|净增|增量|最多|最高|最大|第一名"
            "|整体|总体|合计|总计|总共|总|比较期|上期|相比|比|较"
            "|哪一个|哪个|哪种|哪一|哪|分组|组|谁|多少|的|了|是|排|一下|有|呢",
            "",
            residue,
        )
        if residue:
            raise Clarify("请按当前分组和指标提问，或先调整分析条件")
        if growth and re.search(_SELECTION, text):
            action["label"] = _selection(view, focus, action.get("label"))
        if growth and not top and "label" not in action and not re.search("贡献|谁|哪", text):
            return dict(action, target="delta")
        return dict(action, target="growth" if growth else "top")
    if kind == "guide":
        for pattern, target in (
            ("口径|核对|依据|证据|明细", "evidence"),
            ("保存|采用", "adopt"),
            ("筛选|只看|条件|调整分组|改分组|换分组|按.+分组|换成按", "filters"),
            ("改图|切换|换图|图表类型|柱状图|折线图|表格", "chart"),
        ):
            if re.search(pattern, text):
                return {"kind": "guide", "target": target}
    if kind == "highlight":
        subject = re.sub(
            r"请|帮我|给我|把|一下|在?图表?[上中]的?|出来|区域|分组|渠道|" + _POINT, "", text
        )
        if not re.fullmatch(_SELECTION, subject) and (not labels or subject != str(labels[0])):
            raise Clarify("请指定当前图表中的一个分组")
    if labels:
        return dict(action, target="group")
    if re.search(_SELECTION, text):
        return dict(action, target="selected")
    if re.search("分组|哪一组|某一组", text):
        return dict(action, target="group")
    if re.search("总计|合计|整体|总体|汇总|结果|这张图", text):
        return dict(action, target="total")
    if focus and re.fullmatch(r"(?:请|帮我)?(?:" + _EXPLAIN + ")(?:一下)?", text):
        return dict(action, target="selected")
    if kind == "guide":
        raise Clarify("请说清想了解哪一步，例如「怎么换成折线图」。")
    raise Clarify("请先选择要说明的分组，或说明要看汇总")


def _reply(text, anchor, label=None):
    return {"text": text, "anchor": anchor, "label": label}


def _value(value):
    if type(value) not in (float, int) or not (n := Decimal(str(value))).is_finite():
        raise Clarify("部分分组没有可比数值，请先核对记录和时间范围")
    return n


def _number(value):
    return (
        format(value, ",f").rstrip("0").rstrip(".")
        if value.as_tuple().exponent < 0
        else format(value, ",f")
    )


def _group(view, label):
    rows = [r for r in view["rows"] if r["label"] == label and r["rows"]]
    if not view["plan"].get("group") or label is None or len(rows) != 1:
        raise Clarify("无法唯一定位当前分组，请重新选择")
    return rows[0]


def _ranked(view, growth, label, name, unit):
    rows = view["rows"]
    if not view["plan"].get("group") or not rows:
        raise Clarify("请先选择分组并确认有可比较的记录")
    current = [_value(r["value"]) for r in rows]
    if growth:
        if view["plan"]["op"] not in ("sum", "count"):
            raise Clarify("增长贡献需要可加总的指标，平均值和去重计数等不能直接相加")
        if not view.get("prior"):
            raise Clarify("请先指定比较期，再看各分组的净增额")
        previous = [_value(r.get("base")) for r in rows]
        for part, amounts in ((view["current"], current), (view["prior"], previous)):
            if part["check"].get("missing") or sum(amounts) != _value(part["total"]["value"]):
                raise Clarify("分组数据不完整或合计不一致，请先核对分析依据")
        scores = [a - b for a, b in zip(current, previous, strict=True)]
    else:
        scores = current
    highest = max(scores)
    winners = [r for r, n in zip(rows, scores, strict=True) if n == highest]
    if label is not None and growth:
        row = _group(view, label)
        highest = _value(row["value"]) - _value(row["base"])
        winners = [row]
    elif label is not None and not any(r["label"] == label for r in winners):
        raise Clarify("指定分组与当前最高值不匹配，请核对分组")
    if any(r["label"] is None for r in winners):
        raise Clarify("排名包含空分组，请先核对数据")
    tied = len(winners) > 1
    names = "、".join(str(r["label"]) for r in winners)
    key = None if tied else winners[0]["label"]
    anchor = "chart" if tied else "point"
    tie = "并列" if tied else ""
    if not growth:
        detail = f"{_number(highest)}{unit}"
        summary = f"{names}{name}最高"
        total = sum(current)
        if (
            view["plan"]["op"] in ("sum", "count")
            and not view["current"]["check"].get("missing")
            and total > 0
            and min(current) >= 0
            and total == _value(view["current"]["total"]["value"])
        ):
            percent = (highest * 100 / total).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
            detail += f"，占总{name}的 {percent}%"
            summary += f"，占 {percent}%"
        reply = _reply(f"{names}本期{tie}最高，{'各' if tied else ''}为 {detail}。", anchor, key)
        if not tied:
            reply["card"] = {"title": f"{names}{name}最高", "detail": detail}
            reply["summary"] = summary + "。"
        return reply
    total = sum(scores)
    if tied:
        text = f"{names}并列，每组"
    else:
        row = winners[0]
        lead = "贡献最大，" if label is None and total > 0 else ""
        before, after = _number(_value(row["base"])), _number(_value(row["value"]))
        text = f"{names}{lead}从 {before}{unit}变为 {after}{unit}，"
    text += ("净增 " if highest >= 0 else "减少 ") + _number(abs(highest)) + unit
    if total == 0:
        text += "。整体净增额为零，贡献率无定义。"
    elif total < 0:
        text += f"。整体下降 {_number(-total)}{unit}。"
    else:
        share = (highest * 100 / total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        text += f"，占整体净增额 {_number(total)}{unit}的 {share}%。"
    reply = _reply(text, anchor, key)
    if total > 0 and not tied:
        scope = "、".join(str(f["value"]) for f in view.get("scope_filters", [])) or "整体"
        change = "净增" if highest >= 0 else "减少"
        leader = highest == max(scores) and scores.count(highest) == 1
        card = {
            "title": f"{names}贡献最大" if leader else f"{names}增长贡献",
            "percent": f"{share}%",
            "detail": f"{names}{change} {_number(abs(highest))}{unit}，{scope}净增 {_number(total)}{unit}。",
        }
        if 0 <= share <= 100:
            card["progress"] = float(share)
        reply["card"] = card
        reply["summary"] = (
            f"{scope}净增 {_number(total)}{unit}，其中{names}{change} {_number(abs(highest))}{unit}"
        )
    return reply


def describe(view: dict, action: dict, focus: dict | None) -> dict:
    """Resolve only approved targets; model-proposed copy and numbers are never used."""
    if not isinstance(action, dict) or set(action) - {"kind", "target", "label"}:
        raise Clarify("请只指定要查看的位置")
    kind, target, label = action.get("kind"), action.get("target"), action.get("label")
    if kind not in ("highlight", "explain", "guide") or target not in (
        *_GUIDES,
        "selected",
        "top",
        "growth",
        "delta",
    ):
        raise Clarify("当前只支持在分析结果中标注、讲解和引导")
    if target == "selected":
        label = _selection(view, focus, label)
    row = _group(view, label) if label is not None else None
    if target in ("chart", "filters", "evidence", "adopt") or (
        kind == "guide" and target in _GUIDES and not row
    ):
        anchor, text = _GUIDES[target]
        return _reply(text, anchor)
    if target in ("selected", "group") and row and kind == "guide":
        return _reply(
            f"点击图表中的「{label}」即可选中，再用「这个」指代它继续提问。", "point", label
        )
    if not view["current"]["check"]["ok"] or (
        view.get("prior") and not view["prior"]["check"]["ok"]
    ):
        raise Clarify("复算未通过，请先核对分析依据")
    metric = view.get("active_metric") or {}
    name = metric.get("name", view["title"])
    unit = metric.get("unit", view.get("unit", ""))
    unit = " " + unit if unit else ""
    if target in ("top", "growth"):
        return _ranked(view, target == "growth", label, name, unit)
    if target == "delta":
        if label is not None or not view.get("prior"):
            raise Clarify("请先指定比较期，再核对整体净增额")
        current, prior = view["current"], view["prior"]
        if any(
            part["check"].get("empty") or part["check"].get("missing") for part in (current, prior)
        ):
            raise Clarify("两期数据不完整，请先核对分析依据")
        # Use both independently computed period totals, including for non-additive metrics.
        now = _value(current["total"]["value"])
        before = _value(prior["total"]["value"])
        delta = now - before
        change = (
            "两期持平"
            if delta == 0
            else ("净增 " if delta > 0 else "减少 ") + _number(abs(delta)) + unit
        )
        return _reply(
            f"本期{name}为 {_number(now)}{unit}，比较期为 {_number(before)}{unit}，{change}。",
            "summary",
        )
    if target == "total":
        value = _value(view["current"]["total"]["value"])
        return _reply(f"本期{name}为 {_number(value)}{unit}。", "summary")
    if not row:
        raise Clarify("请明确要查看的分组")
    value = _number(_value(row["value"]))
    text = f"{label}本期{name}为 {value}{unit}"
    if row.get("base") is not None:
        text += f"，比较期为 {_number(_value(row['base']))}{unit}"
    return _reply(text + "。", "point", row["label"])


def view_insights(view):
    """Rank checked aggregates once per displayed view, including a reopened run."""
    cards = {}
    if not view.get("rows") or not view["plan"].get("group") or view["plan"].get("bucket"):
        return cards
    for target in ("top", "growth"):
        try:
            reply = describe(view, {"kind": "explain", "target": target}, None)
        except Clarify:
            continue
        if reply.get("card"):
            cards[target] = reply
    return cards
