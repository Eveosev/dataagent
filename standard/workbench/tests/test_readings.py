"""Timed consumption is explicit, tied to one series and a precise window."""

import pytest

from workbench.server import readings
from workbench.server.common import Problem


def series(*rows, fields=("采集时间", "示数 (m³)")):
    records = rows or [
        ["01:40", "0019.9"],
        ["02:10", "0020.1"],
        ["02:40", "0021.3"],
    ]
    return {
        "type": "table",
        "headers": list(fields),
        "rows": records,
        "anchors": [str(n) for n in range(2, len(records) + 2)],
    }


@pytest.mark.parametrize(
    "text",
    [
        "查看前 4 行原始记录",
        "有哪些字段",
        "读数合计",
        "多少行",
        "按日用电量合计",
        "只看华东，用电量合计",
        "时段用量最大值",
        "平均用水量",
        "用量列的缺失数",
        "描述读数",
    ],
)
def test_ordinary_analysis(text):
    assert not readings.wants_reading(text)
    assert readings.analyze(series(), text, {}) is None


def test_question_and_replay():
    q = "计算 01:40 到 02:10 的用水量"
    a = series()
    pending = readings.analyze(a, q, {})
    assert pending["kind"] == "reading_question"
    assert pending["field"] == "示数 (m³)"
    assert pending["unit"] == "m³"
    assert pending["timeField"] == "采集时间"
    assert pending["start"] == {"value": "19.9", "index": 0, "time": "01:40", "row": "2"}
    assert pending["end"]["row"] == "3"
    counter = readings.analyze(a, q, {pending["field"]: "counter"})
    assert counter["kind"] == "reading" and counter["value"] == "0.2"
    assert counter["basis"] == "project"
    assert "20.1" in counter["formula"] and "19.9" in counter["formula"]
    interval = readings.analyze(a, q, {pending["field"]: "period"})
    assert interval["value"] == "20.1"
    assert "首条" in interval["summary"] or "起点" in interval["summary"]
    assert readings.analyze(a, q, {"读数": "counter"})["kind"] == "reading_question"


def test_whole_window_and_subset():
    a = series()
    field = a["headers"][1]
    for choice, value in (("counter", "1.4"), ("period", "61.3")):
        total = readings.analyze(a, "算总用量", {field: choice})
        assert total["value"] == value
    assert "含首条" in total["summary"]
    bounded = readings.analyze(a, "01:40 到 02:40 用量", {field: "period"})
    assert bounded["value"] == "41.4"
    second = readings.analyze(a, "第二个时段的用量", {field: "counter"})
    assert second["value"] == "1.2" and second["start"]["row"] == "3"
    assert readings.analyze(a, "计算最初 30 分钟的用量", {field: "counter"})["value"] == "0.2"


def test_input_formats_explicit_method_and_id():
    a = series(
        ["P-12", "11-01 00:00", "00863.20"],
        ["P-12", "11-01 00:15", "00863.54"],
        fields=("电表编号", "采集时间", "读数 (kWh)"),
    )
    pending = readings.analyze(a, "计算 00:00 至 00:15 的用电量", {})
    assert pending["kind"] == "reading_question" and pending["unit"] == "kWh"
    result = readings.analyze(a, "按累计读数计算用电量", {"读数 (kWh)": "period"})
    assert result["value"] == "0.34" and result["basis"] == "question"
    assert "P-12" in result["summary"]
    a["headers"][-1] = "时段用量（kWh）"
    assert readings.analyze(a, "算总用电量", {})["basis"] == "header"


def test_explicit_device_and_overnight():
    a = series(
        ["2026-11-01T23:45:00", "B", "40"],
        ["2026-11-01T23:45:00", "A", "10.3"],
        ["2026-11-02", "B", "76"],
        ["2026-11-02", "A", "11.3"],
        fields=("Timestamp", "meter_id", "Meter Reading [kWh]"),
    )
    with pytest.raises(Problem):
        readings.analyze(a, "计算用量", {})
    answer = readings.analyze(a, "A 23:45 到 00:00 用量", {"Meter Reading [kWh]": "counter"})
    assert answer["value"] == "1.0" and answer["start"]["row"] == "3"
    assert answer["end"]["row"] == "5"


@pytest.mark.parametrize(
    "rows",
    [
        [["01:40", "10"]],
        [["01:40", "10"], ["01:40", "20"]],
        [["02:10", "20"], ["01:40", "10"]],
        [["01:40", "20"], ["", "30"]],
        [["01:40", "20"], ["02:10", ""]],
        [["01:40", "N/A"], ["02:10", "20"]],
        [["01:40", "1e700000"], ["02:10", "0"]],
        [["23:30", "1"], ["00:30", "5"]],
        [["01:40", "30"], ["01:50", "1"], ["02:10", "50"]],
    ],
)
def test_bad_series(rows):
    with pytest.raises(Problem):
        readings.analyze(series(*rows), "计算用量", {"示数 (m³)": "counter"})


@pytest.mark.parametrize(
    "q",
    [
        "第二十段用量",
        "昨天的用量",
        "00:30 到 02:10 耗量",
        "02:40 到 01:40 的用量",
        "02:10 用量",
        "02:10 到 02:15 的用量",
        "前 7 分钟的用量",
        "上周总用量",
    ],
)
def test_unknown_bounds_never_default_to_total(q):
    with pytest.raises(Problem):
        readings.analyze(series(), q, {"示数 (m³)": "counter"})


def test_incomplete_or_ambiguous():
    a = series(["01:40", "2", "2"], ["02:10", "4", "3"], fields=("时间", "读数甲", "读数乙"))
    with pytest.raises(Problem):
        readings.analyze(a, "计算用量", {})
    assert readings.analyze(a, "读数乙相邻变化", {})["field"] == "读数乙"
    a["unresolved"] = ["读数乙"]
    with pytest.raises(Problem):
        readings.analyze(a, "读数乙相邻变化", {})
    with pytest.raises(Problem):
        readings.analyze(series(fields=("采集时间", "温度")), "计算用电量", {})
    with pytest.raises(Problem):
        readings.analyze(series(fields=("来源", "读数")), "计算用量", {})
    days = series(
        ["2026-11-01 10:00", "11"],
        ["2026-11-01 11:00", "12"],
        ["2026-11-02 10:00", "13"],
        ["2026-11-02 11:00", "14"],
    )
    with pytest.raises(Problem):
        readings.analyze(days, "10:00 到 11:00 的用量", {})


def test_device_selection_never_inferred_from_clock_tokens():
    a = series(
        ["01:00", "00", "10"],
        ["01:15", "15", "30"],
        ["01:30", "00", "12"],
        ["01:45", "15", "40"],
        fields=("time", "device_id", "reading"),
    )
    with pytest.raises(Problem):
        readings.analyze(a, "01:00 到 01:30 的总用量", {})
    assert readings.analyze(a, "「15」的总用量", {"reading": "counter"})["value"] == "10"
    a["rows"][1][1] = a["rows"][3][1] = "W-13"
    assert readings.analyze(a, "W-13 的总用量", {"reading": "counter"})["value"] == "10"


def test_units_no_implicit_rule_for_plain_numbers():
    assert (
        readings.analyze(series(fields=("time", "时段用电量")), "总用电量", {})["method"]
        == "period"
    )
    assert (
        readings.analyze(series(fields=("time", "累计流量")), "总耗量", {})["method"] == "counter"
    )
    result = readings.analyze(series(fields=("time", "数值")), "第一段消耗量", {})
    assert result["kind"] == "reading_question" and result["unit"] == ""
    assert readings.analyze(series(), "根据累计值分析读数平均值", {}) is None
    assert readings.analyze(series(), "用电单价", {}) is None


def test_explicit_date_does_not_match_another_day():
    a = series(
        ["2027-02-15 05:00", "2.50"],
        ["2027-02-15 06:00", "2.52"],
        ["2027-02-16 05:00", "3.50"],
        ["2027-02-16 06:00", "3.80"],
    )
    rule = {"示数 (m³)": "counter"}
    answer = readings.analyze(a, "2027-02-16 05:00 至 2027-02-16 06:00 总用量", rule)
    assert answer["value"] == "0.30" and answer["end"]["row"] == "5"
    with pytest.raises(Problem):
        readings.analyze(a, "2027-02-17 05:00 至 2027-02-17 06:00 总用量", rule)


def test_unsupported_slicing_never_silently_aggregates():
    a = series(["01:30", "北院", "1"], ["02:45", "南院", "5"], fields=("时间", "地区", "读数"))
    for query in ["按地区算用量", "只算北院的用量", "第一段和第二段的用量"]:
        with pytest.raises(Problem):
            readings.analyze(a, query, {"读数": "counter"})


def test_period_reference_is_not_semantic_confirmation():
    a = series()
    assert readings.analyze(a, "请按第一时段用量计算", {})["kind"] == "reading_question"
    assert readings.analyze(a, "按时段用量计算", {})["method"] == "period"


@pytest.mark.parametrize(
    "question",
    [
        "按地区用电量分布",
        "记录数",
        "用电量有多少条记录",
        "用电量排行榜",
        "用电量变化趋势",
        "累计读数还是时段用量？",
        "这个是时段用量吗",
        "时段用量的定义",
        "这是每段用量？",
        "不是累计读数，是时段用量",
        "不按累计读数计算用量",
        "请不要按累计读数来计算用量",
        "用量不是按每段计算的",
        "不计算时段用量",
        "不需要计算用量",
    ],
)
def test_no_decision_or_recalculation_for_intent_negation_or_general_question(question):
    assert not readings.wants_reading(question)
    assert readings.analyze(series(), question, {"示数 (m³)": "counter"}) is None


@pytest.mark.parametrize(
    "question",
    [
        "计算 2027-02-16 的用电量",
        "计算 2027-02-16 第一段的用量",
        "2月16号 01:40 到 02:10 用量",
        "计算星期五的第一个时段用量",
        "上周一的前 30 分钟用量",
        "本季度用电量",
        "昨晚用电量",
        "昨天 01:40 至 02:10 的用量",
        "计算 2027/02/16 前 30 分钟用量",
        "2027年2月16日 01:40 到 02:10 用量",
    ],
)
def test_calendar_qualifier_never_ignored(question):
    with pytest.raises(Problem):
        readings.analyze(series(), question, {"示数 (m³)": "counter"})


@pytest.mark.parametrize(
    "question",
    [
        "计算 00:00 到 01:00 的用电量",
        "计算第一小时的用量",
        "前 60 分钟用了多少电",
        "计算前 1 小时的用量",
        "累计读数 00:00 至 01:00 用量是多少？",
    ],
)
def test_precise_duration_and_explicit_clock(question):
    table = series(["00:00", "12.02"], ["01:00", "12.24"], ["02:00", "13.91"])
    assert readings.analyze(table, question, {"示数 (m³)": "counter"})["value"] == "0.22"
