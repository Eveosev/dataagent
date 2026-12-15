from copy import deepcopy

import pytest

from dataagent_standard.analysis import Plan
from dataagent_standard.guidance import describe, local_action
from dataagent_standard.planner import Clarify
from dataagent_standard.plugins import MintTools
from dataagent_standard.workspace import Workspace


@pytest.fixture(scope="module")
def results(tmp_path_factory):
    with MintTools() as host:
        ws = Workspace(tmp_path_factory.mktemp("guide"), host)
        key = ws.index()["sources"][0]["id"]
        region = ws.result(ws.context(key)["history"][0]["id"])
        q = "只看华东，按渠道拆开"
        plan = Plan(**ws.followup(key, q, region["id"])["plan"])
        channels = ws.preview(key, q, plan, region["id"])
        return region, channels


def answer(question, view, focus=None, mode="look"):
    action = local_action(question, view, focus, mode)
    return describe(view, action, focus)


def test_numeric_answers_are_derived_from_the_current_view_without_mutation(results):
    region, channels = results
    before = deepcopy(results)
    for q in ("高亮华东", "帮我圈出华东", "圈出图上的华东", "哪个区域最高？"):
        reply = answer(q, region)
        assert reply["label"] == "华东" and reply["anchor"] == "point"
        assert "2,310,893" in reply["text"]
    focus = {"field": "区域", "value": "华东"}
    assert "1,702,748" in answer("解释这个", region, focus)["text"]
    delta = answer("哪个区域带来的增量最大？", region)
    assert delta["label"] == "华东" and "39.32%" in delta["text"]
    assert answer("哪个渠道最高", channels)["label"] == "直营"
    growth = answer("谁贡献了最多增长", channels)
    assert growth["label"] == "经销" and "贡献最大" in growth["text"]
    for value in ("477,982", "738,224", "260,242", "608,145", "42.79%"):
        assert value in growth["text"]
    assert results == before


def test_guide_anchors_and_query_fallback(results):
    region, _ = results
    for q, anchor in (
        ("教我怎么看某个分组", "chart"),
        ("教我怎么改图", "types"),
        ("如何核对口径", "evidence"),
        ("怎样添加筛选条件", "filters"),
        ("怎么采用结果", "adopt"),
    ):
        assert answer(q, region)["anchor"] == anchor
    assert answer("切换折线图", region, mode="teach")["anchor"] == "types"
    assert answer("教我怎么查华东的渠道构成", region)["label"] == "华东"
    assert answer("解释总计", region)["anchor"] == "summary"
    for q in ("只看这个，换成按渠道", "等等，换华南", "换成表格"):
        assert local_action(q, region, None, "do") is None


def test_value_questions_keep_the_chart_while_explicit_filters_go_to_preview(results):
    region, _ = results
    focus = {"field": "区域", "value": "华东"}
    for q in ("华东营收是多少？", "这个有多少", "这个呢？"):
        assert answer(q, region, focus, "auto")["label"] == "华东"
    assert "8,436,758" in answer("本期营收是多少", region, focus, "auto")["text"]
    for q in ("华东利润是多少", "上期华东营收是多少", "营收占比是多少"):
        with pytest.raises(Clarify):
            answer(q, region, focus, "auto")
    for q in ("只看华东", "只看华东，营收是多少", "按渠道分组，营收是多少"):
        assert local_action(q, region, focus) is None


def test_ambiguous_references_and_invalid_model_actions_are_rejected(results):
    region, _ = results
    for q in ("解释这个", "高亮华东和华南", "圈出无此分组", "高亮华东并删除全部数据"):
        with pytest.raises(Clarify):
            answer(q, region)
    with pytest.raises(Clarify):
        answer("解释这个", region, {"field": "渠道", "value": "华东"})
    for action in (
        {"kind": "explain", "target": "group", "label": "不存在"},
        {"kind": "explain", "target": "top", "text": "未经核验的数字"},
        {"kind": "execute", "target": "chart"},
        {"kind": "highlight", "target": "script"},
    ):
        with pytest.raises(Clarify):
            describe(region, action, None)


def comparison(results, now, then):
    v = deepcopy(results[1])
    for key, values in [("current", now), ("prior", then)]:
        v[key]["total"]["value"] = sum(values)
    v["rows"] = [
        {"label": label, "value": a, "base": b, "rows": 1, "used": 1}
        for label, a, b in zip(("甲组", "乙组", "丙组"), now, then, strict=True)
    ]
    return v


def test_growth_ties_decline_zero_and_negative_share(results):
    q = "谁贡献了最多增长"
    tied = comparison(results, [9, 8, 1], [5, 4, 4])
    reply = answer(q, tied)
    assert reply["label"] is None and reply["anchor"] == "chart"
    assert "甲组" in reply["text"] and "乙组" in reply["text"] and "并列" in reply["text"]
    assert "-60.00%" in answer("丙组的增长贡献是多少", tied)["text"]
    zero = answer(q, comparison(results, [5, 5, 5], [4, 6, 5]))
    assert "贡献率无定义" in zero["text"] and "%" not in zero["text"]
    decline = answer(q, comparison(results, [1, 1, 1], [6, 4, 3]))
    assert "下降" in decline["text"] and "%" not in decline["text"]


def test_growth_requires_validated_additive_comparable_data(results):
    for op in ("avg", "distinct", "max", "min"):
        v = deepcopy(results[1])
        v["plan"]["op"] = op
        with pytest.raises(Clarify):
            answer("谁贡献了最多增长", v)
    for change in (
        lambda v: v.update(prior=None),
        lambda v: v["rows"][0].update(base=None),
        lambda v: v["rows"][0].update(value=None),
        lambda v: v["current"]["check"].update(ok=False),
        lambda v: v["rows"].pop(),
    ):
        v = deepcopy(results[1])
        change(v)
        with pytest.raises(Clarify):
            answer("谁贡献了最多增长", v)


def test_selected_growth_uses_that_group_and_never_guesses_a_different_metric(results):
    region, channels = results
    focus = {"field": "渠道", "value": "直营"}
    reply = answer("这个分组贡献了多少增长", channels, focus)
    assert reply["label"] == "直营" and "186,935" in reply["text"] and "30.74%" in reply["text"]
    for q in ("这个分组贡献了多少增长", "哪个区域利润最高", "哪个渠道最高"):
        with pytest.raises(Clarify):
            answer(q, region)
    for q in ("各区域支付金额最大值", "只看选中的这个，按渠道拆开"):
        assert local_action(q, region, None, "do") is None


def test_instructional_request_does_not_guess_an_unrelated_group(results):
    region, _ = results
    assert answer("怎么换成折线图？", region)["anchor"] == "types"
    assert answer("按渠道分组", region, mode="teach")["anchor"] == "filters"
    assert answer("解释选中的这个", region, {"field": "区域", "value": "华北"})["label"] == "华北"
    with pytest.raises(Clarify):
        answer("解释不存在的分组", region, {"field": "区域", "value": "华北"})


def test_missing_or_ambiguous_selected_growth_fails_closed(results):
    region, _ = results
    for focus in (
        {"field": "区域"},
        {"field": "区域", "value": None},
        {"field": "渠道", "value": "华东"},
    ):
        with pytest.raises(Clarify):
            answer("这个贡献了多少增长", region, focus)
    for q in ("哪一组营收最高", "圈出营收最高的分组"):
        assert answer(q, region)["label"] == "华东"
    assert answer("怎么切换图表", region, mode="teach")["anchor"] == "types"


def test_view_delta_is_not_the_largest_group_contribution(results):
    region, channels = results
    for q in ("本期净增额是多少", "总净增额", "整体增长了多少", "本期营收比上期净增了多少"):
        detail = answer(q, region, {"field": "区域", "value": "华东"})
        assert detail["anchor"] == "summary" and detail["label"] is None
        for value in ("8,436,758", "6,890,161", "1,546,597"):
            assert value in detail["text"]
        assert "608,145" not in detail["text"] and "%" not in detail["text"]
    delta = describe(channels, {"kind": "explain", "target": "delta"}, None)
    assert delta == answer("本期增量", channels)
    assert "608,145" in delta["text"] and "260,242" not in delta["text"]
    assert answer("谁贡献了最多增长", channels)["label"] == "经销"


def test_delta_uses_verified_period_totals_even_without_grouping(results):
    view = deepcopy(results[0])
    view["plan"].pop("group")
    view["rows"] = []
    assert "1,546,597" in answer("净增额", view)["text"]
    view["current"], view["prior"] = view["prior"], view["current"]
    assert "减少 1,546,597" in answer("净增额", view)["text"]
    view["prior"] = deepcopy(view["current"])
    assert "持平" in answer("净增额", view)["text"]
    view["prior"]["check"]["ok"] = False
    with pytest.raises(Clarify):
        answer("净增额", view)
    view["prior"] = None
    with pytest.raises(Clarify):
        answer("净增额", view)


def test_collaboration_guides_point_to_live_controls(results):
    region, _ = results
    for q in ("教我怎么看某个分组", "教我怎么看华东"):
        text = answer(q, region)["text"]
        assert "选中" in text and "选中并追问" not in text
    assert "底部" in answer("怎么修改筛选条件", region)["text"]
    assert "公式" in answer("怎么修改筛选条件", region)["text"]
    assert "已复核" in answer("怎么核对口径", region)["text"]


def test_skylive_point_cards_use_only_checked_totals(results):
    region, channels = results
    top = answer("哪个区域营收最高？", region)
    assert top["card"] == {
        "title": "华东营收最高",
        "detail": "2,310,893 元，占总营收的 27.4%",
    }
    assert "27.4%" in top["text"]
    growth = answer("谁贡献了最多增长？", channels)
    assert growth["card"] == {
        "title": "经销贡献最大",
        "percent": "42.79%",
        "detail": "经销净增 260,242 元，华东净增 608,145 元。",
        "progress": 42.79,
    }
    assert (
        answer("这个贡献了多少增长", channels, {"field": "渠道", "value": "经销"})["card"]
        == growth["card"]
    )
    second = answer("直营贡献了多少增长", channels)["card"]
    assert "最大" not in second["title"] and second["percent"] == "30.74%"
    for op in ("avg", "distinct", "min", "max"):
        view = deepcopy(region)
        view["plan"]["op"] = op
        assert "%" not in str(answer("哪一组最高", view))
    incomplete = deepcopy(region)
    incomplete["rows"].pop()
    assert "%" not in str(answer("哪一组最高", incomplete))
    negative = comparison(results, [6, 1, 1], [2, 2, 3])
    assert "progress" not in answer("谁贡献了最多增长", negative).get("card", {})


def test_skylive_long_input_preserves_exact_quarter_and_metric(tmp_path):
    with MintTools() as host:
        ws = Workspace(tmp_path, host)
        key = ws.index()["sources"][0]["id"]
        region = ws.result(ws.context(key)["history"][0]["id"])
        focus = {"field": "区域", "value": "华东"}
        short = ws.followup(key, "只看这个，按渠道分组", region["id"], focus=focus)
        long = ws.followup(
            key,
            "只看这个地区，把本季度营收按渠道分组，同时保留上季度的数据作比较。",
            region["id"],
            focus=focus,
        )
        assert long["plan"] == short["plan"]
        assert long["plan"]["compare"] == "previous" and long["plan"]["period"] == "quarter"
        assert long["plan"]["group"] == "渠道"
        assert {"field": "区域", "value": "华东"} in long["plan"]["filters"]
        for q in ("只看这个渠道，按区域分组", "只看这个，把上年度利润按渠道分组"):
            assert ws.followup(key, q, region["id"], focus=focus)["review"]
