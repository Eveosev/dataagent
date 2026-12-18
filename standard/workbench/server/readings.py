"""Consumption over an ordered series. Raw rows are never rewritten by a field decision."""

import itertools
import re
from datetime import datetime, timedelta
from decimal import Decimal, localcontext

from .common import stop

_USAGE = re.compile(
    r"用[水电气油热能]?量|耗[水电气油热能]?量|消耗量|用[电水气油]|电量|能耗|耗[水电气油]|用了多少|多少度电|"
    r"相邻.{0,8}(?:差|变化|增量)|\bconsumption\b",
    re.IGNORECASE,
)
_OTHER = re.compile(
    r"字段|原始|原文|概览|预览|明细|行数|记录数|多少[条行列]|几[条行列]|结构|"
    r"平均|最大|最小|最高|最低|中位|去重|重复|缺失|空值|计数|求和|加总|总和|合计|总计|"
    r"分布|分组|趋势|排名|排行|对比|同比|环比|变化率|图表|多少钱|单价|费用|列名|查找|检索|搜索|成本|"
    r"定义|含义|意思|还是|或者|是否|区别|什么|是(?:每段|时段|每个时段|区间)用量[吗？?]|"
    r"(?:不|别|无需|无须)(?:要|用|需要)?(?:是|按|采用|作为|选择|以|计算|算|累计|累积)|非累计"
)
_READING = re.compile(
    r"读数|示数|表值|度数|累计|累积|用量|耗量|用电量|电量|能耗|水量|气量|增量|"
    r"reading|counter|consumption|kwh|^(?:数值|测量值|value)(?:$|[ _（(])",
    re.IGNORECASE,
)
_TIME = re.compile(
    r"时间|时刻|日期|时间戳|timestamp|datetime|(?:^|[ _])(?:date|time)$|^ts$", re.IGNORECASE
)
_DEVICE = re.compile(
    r"^(?:编号|表号|序列号|门店|设备|站点|测点|测量点|仪表|电表|水表|气表|传感器|探头|表计|机组|节点|终端|仪器|meter|"
    r"device|sensor|station|machine|site|channel)(?:[ _-]?(?:号|名|名称|编号|标识符?|编码|代码|id|no|number|code|name))?$",
    re.IGNORECASE,
)
_UNIT = re.compile(
    r"[(（\[【]([^()（）\[\]【】]{1,20})[)）\]】]$|(?:^|[\s_/-])(kwh|mwh|wh|m³|m3|kg|l)$",
    re.IGNORECASE,
)
_COUNTER = re.compile(r"累计|累积|总表|counter|cumulative", re.IGNORECASE)
_PERIOD = re.compile(
    r"(?:时段|分段|分时|区间|每段|每\s*\d+\s*(?:分钟|小时))(?:用[电水气油热]?量|[电水气]量)|单段|增量|interval",
    re.IGNORECASE,
)


def wants_reading(text):
    """Exclude ordinary queries before loading any snapshots."""
    if not _USAGE.search(text):
        return False
    compact = re.sub(r"\s+", "", text)
    return not _OTHER.search(compact) and not re.fullmatch(
        r"(?:这列|这个|它|数据)?(?:是|为)?(?:每段|时段|分时|每\d+分钟|区间)用量[。吗？?]*", compact
    )


def _field(asset, text, candidates, role):
    if len(candidates) > 1:
        candidates = [f for f in candidates if f in text]
        if len(candidates) != 1:
            stop(f"有多列可作为{role}，请在问题中写明列名。")
    if not candidates:
        stop(f"没有找到{role}列，请核对表头和授权范围。")
    key = candidates[0]
    if key in asset.get("unresolved", []):
        stop(f"「{key}」含错误或未缓存的公式，请重算后更新资料。")
    return key


def _one_series(asset, text, headers):
    """Never take a difference across devices, even if their samples interleave."""
    rows = list(enumerate(asset["rows"]))
    if not rows:
        stop("请先导入有记录的明细表。")
    identifiers = []
    for col, field in enumerate(headers):
        if not _DEVICE.fullmatch(field) and field.lower() != "id":
            continue
        values = {r[col] for _, r in rows}
        if field.lower() == "id" and len(values) == len(rows) and "" not in values:
            continue  # unique record key
        if "" in values or field in asset.get("unresolved", []):
            stop(f"「{field}」有缺失或错误，无法判断记录是否来自同一设备。")
        # Bare numbers may refer to clock times, dates or durations. Require
        # numeric IDs to be quoted so that 00:15 can never select meter 15.
        quoted = re.findall(r"「([^」]+)」", text)
        codes = [
            s for s in re.findall(r"[\w.-]+", text, flags=re.ASCII) if re.search("[a-zA-Z]", s)
        ]
        selected = values.intersection(codes + quoted)
        if len(values) > 1:
            if len(selected) != 1:
                stop(f"「{field}」有多个值。请用引号指定一个设备，例如写成「设备编号值」。")
            rows = [(i, r) for i, r in rows if r[col] in selected]
            values = selected
        value = next(iter(values))
        if value in selected:
            text = text.replace("「" + value + "」", "")
            if value in codes:
                text = re.sub(
                    r"(?<![\w.-])" + re.escape(value) + r"(?![\w.-])", "", text, flags=re.ASCII
                )
        identifiers.append(field + " " + value[:80])
    return rows, "、".join(identifiers), text


def _timestamp(s):
    # Assign a common leap year only to compare partial dates. Display the original labels.
    s = s.replace("/", "-").replace("：", ":")
    if re.fullmatch(r"\d{1,2}:\d{2}(?::\d{2})?", s):
        s, mode = "2000-01-01 " + s.zfill(8 if s.count(":") == 2 else 5), "time"
    elif re.match(r"^\d\d-\d\d[ T]", s):
        s, mode = "2000-" + s, "month"
    else:
        mode = "date"
    try:
        return datetime.fromisoformat(s), mode
    except ValueError:
        stop("时间缺失或格式不明确，请核对日期和时刻。")


_CLOCK = re.compile(r"(?<!\d)(?:(?:\d{4}-)?\d\d-\d\d[ T])?\d{1,2}:\d{2}(?::\d{2})?(?!\d)")
_ORDINAL = re.compile(r"第\s*(\d{1,5}|[一二三四五六七八九十])\s*个?\s*(?:时间|时|区间)?段")
_DURATION = re.compile(r"(?:最初|前|开始的?|第一个)\s*(\d{1,6}|一)\s*(?:个)?(分钟|小时|秒)")
# Do not let a valid clock pair or ordinal consume a query with an unhandled date.
_CALENDAR = re.compile(
    r"[年月日周天]|星期|季度|最近|[今昨明](?:早|晨|晚|夜)|(?:凌晨|早上|上午|下午|晚上)|"
    r"\d{1,2}号|\d{1,4}[-.]\d{1,2}|(?<!\d)\d{8}(?!\d)"
)


def _window(text, times):
    """Indices of observed endpoints. Missing or ambiguous endpoints are never interpolated."""
    text = text.replace("：", ":").replace("/", "-")
    if re.search(
        r"筛选|只看|仅看|只算|只统计|仅限|分组|分别|各个|每个设备|按[日月周年]|上周|本月|今天|昨天|"
        r"[<>=]|大于|小于|超过|低于|高于|等于|条件|统计各",
        text,
    ):
        stop("请先限定到一个设备和一个时间范围，再计算用量。")
    if _CALENDAR.search(_CLOCK.sub("", text)):
        stop("请使用表中的完整起止日期和时刻，避免混入其他日期的记录。")
    clocks = _CLOCK.findall(text)
    if clocks:
        if len(clocks) != 2:
            stop("请提供起止两个时刻。")

        def find(s):
            x, mode = _timestamp(s)
            if mode == "time":
                matches = [i for i, t in enumerate(times) if t.time() == x.time()]
            elif mode == "month":
                matches = [
                    i for i, t in enumerate(times) if t.timetuple()[1:6] == x.timetuple()[1:6]
                ]
            else:
                matches = [i for i, t in enumerate(times) if t.replace(tzinfo=None) == x]
            if len(matches) != 1:
                stop(f"「{s}」未匹配到唯一记录，请使用表内的日期和时刻。")
            return matches[0]

        start, end = map(find, clocks)
        if start >= end:
            stop("结束时刻必须晚于起始时刻。")
        return start, end, False
    if len(_ORDINAL.findall(text)) > 1:
        stop("请一次指定一个时段，或给出两个起止时刻。")
    if m := _ORDINAL.search(text):
        n = int(m[1]) if m[1].isdigit() else "一二三四五六七八九十".index(m[1]) + 1
        if n < 1 or n >= len(times):
            stop(f"当前只有 {len(times) - 1} 个相邻时段，请核对范围。")
        return n - 1, n, False
    if m := _DURATION.search(text.replace("第一小时", "前1小时")):
        seconds = int(m[1].replace("一", "1")) * {"分钟": 60, "小时": 3600, "秒": 1}[m[2]]
        for i, t in enumerate(times[1:], 1):
            if t - times[0] == timedelta(seconds=seconds):
                return 0, i, False
        stop("这段时间的结束时刻没有对应记录，请选择已有时刻。")
    if re.search(r"首段|第一个时段|首个时段", text):
        return 0, 1, False
    if "最后一段" in text:
        return len(times) - 2, len(times) - 1, False
    if re.search(
        r"第|前|后|分钟|小时|时刻|时点|[\d:]|到|至|上个时段|下个时段|下一段",
        text,
    ):
        stop("请指定表内两个具体时刻，或写明第几个时段。")
    if len(times) > 2 and re.search(r"相邻|每段|各段|各时段|每个时段", text):
        stop("请选择要计算的时段，例如「第二个时段」或写明起止时刻。")
    return 0, len(times) - 1, True


def _method(field, text, meanings):
    # Asking for a period's consumption does not assert the raw data was recorded per period.
    if not re.search(r"还是|或者|不是|不按", text):
        for marker in re.finditer(r"(?:按照?|作为|采用|当成|是|视为|以)\s*[「“]?", text):
            if _COUNTER.match(text, marker.end()):
                return "counter", "question"
            if _PERIOD.match(text, marker.end()):
                return "period", "question"
    if meanings.get(field) in ("counter", "period"):
        return meanings[field], "project"
    if _COUNTER.search(field):
        return "counter", "header"
    if _PERIOD.search(field):
        return "period", "header"
    return None, None


def _decimal(raw):
    # A bounded exponent keeps formatting and sums bounded even on untrusted CSV input.
    if not re.fullmatch(r"[+-]?(?:\d{1,40}(?:\.\d{0,30})?|\.\d{1,30})(?:[Ee][+-]?\d{1,2})?", raw):
        stop("读数缺失或不是有效数值，请核对源记录。")
    return Decimal(raw)


def analyze(asset, text, meanings):
    """Resolve a question against one authorized, version-locked table snapshot."""
    if not wants_reading(text) or asset["type"] != "table":
        return None
    headers = asset["headers"]
    time_field = _field(asset, text, [f for f in headers if _TIME.search(f)], "时间")
    candidates = [
        f
        for f in headers
        if _READING.search(f)
        and f != time_field
        and not _DEVICE.fullmatch(f)
        and not re.search(r"单位|备注|说明|含义|类型|名称|编号|编码|时间", f)
    ]
    field = _field(asset, text, candidates, "读数")
    for name in headers:
        if name not in (time_field, field) and ("按" + name in text or "各" + name in text):
            stop("暂不支持按其他字段分组计算时段用量。请指定一个设备和一个时段。")
    series, device, scope_text = _one_series(asset, text, headers)
    if len(series) < 2:
        stop("至少需要两个时刻的记录才能比较读数。")
    ti, vi = headers.index(time_field), headers.index(field)
    times = []
    modes = set()
    for _, row in series:
        moment, mode = _timestamp(row[ti])
        times.append(moment)
        modes.add(mode)
    if len(modes) != 1 or len({t.utcoffset() for t in times}) != 1:
        stop("时间格式或时区不一致，请统一后再计算。")
    if any(t <= s for s, t in itertools.pairwise(times)):
        stop("时间重复或顺序不明，请核对设备编号、跨日日期和时间顺序。")
    start, end, whole = _window(scope_text.replace(field, ""), times)
    values = [_decimal(r[vi]) for _, r in series[start : end + 1]]
    unit_match = _UNIT.search(field)
    unit = (unit_match[1] or unit_match[2]).strip() if unit_match else ""
    if _PERIOD.search(unit) or _COUNTER.search(unit):
        unit = ""
    suffix = " " + unit if unit else ""

    def point(pos, value):
        index, row = series[pos]
        return {
            "time": row[ti],
            "value": format(value, "f"),
            "row": asset["anchors"][index],
            "index": index,
        }

    result = {
        "field": field,
        "timeField": time_field,
        "unit": unit,
        "start": point(start, values[0]),
        "end": point(end, values[-1]),
        "intervals": end - start,
    }
    scope = (
        (device + "，" if device else "") + result["start"]["time"] + " 至 " + result["end"]["time"]
    )
    method, basis = _method(field, text, meanings)
    if not method:
        return dict(
            result,
            kind="reading_question",
            title="确认读数含义",
            summary=(f"{device} 的" if device else "")
            + f"「{field}」是累计读数，还是每个时段结束时记下的当段用量？",
        )
    with localcontext() as ctx:
        # Up to 40 integer + 30 decimal places, exponent ±99, 50,000 rows.
        ctx.prec = 280
        if method == "counter":
            if any(y < x for x, y in itertools.pairwise(values)):
                stop("累计读数在所选时段内回落，可能有归零、换表或漏记。请核对原始记录后再计算。")
            value = values[-1] - values[0]
            rule = f"{values[-1]:f} − {values[0]:f}"
            summary = f"{scope}，按累计读数相减"
        else:
            amounts = values if whole else values[1:]
            value = sum(amounts)
            rule = (
                " + ".join(f"{v:f}" for v in amounts)
                if len(amounts) <= 4
                else f"{len(amounts)} 条时段用量求和"
            )
            if len(amounts) == 1:
                rule = "取结束时刻的读数"
            summary = f"{scope}，按时段结束时间统计（{'含首条记录' if whole else '不含起点记录'}）"
    return dict(
        result,
        kind="reading",
        method=method,
        basis=basis,
        value=format(value, "f"),
        formula=f"{rule} = {value:f}{suffix}",
        title="用量计算",
        summary=f"{summary}，用量为 {value:f}{suffix}。",
    )
