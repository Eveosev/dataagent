"""Stable final transcripts for local intent routing. These don't test a speech model."""

import pytest

from dataagent_standard.analysis import Plan
from dataagent_standard.guidance import describe, local_action
from dataagent_standard.planner import Clarify
from dataagent_standard.plugins import MintTools
from dataagent_standard.workspace import Workspace

EAST = {"field": "区域", "value": "华东"}
CHANNELS = {"field": "渠道", "value": "经销"}


@pytest.fixture(scope="module")
def example(tmp_path_factory):
    with MintTools() as host:
        ws = Workspace(tmp_path_factory.mktemp("speech"), host)
        source = ws.index()["sources"][0]["id"]
        root = ws.result(ws.context(source)["history"][0]["id"])
        plan = ws.followup(source, "只看华东，按渠道分组", root["id"])["plan"]
        by_channel = ws.preview(source, "华东", Plan(**plan), root["id"])
        yield ws, source, root, by_channel
        assert len(ws.context(source)["history"]) == 1


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("哪个区域营收最高？", "华东"),
        ("哪一个区域的营收是第一名？", "华东"),
        ("本期营收最高的是哪个区域？", "华东"),
        ("把华东高亮一下。", "华东"),
        ("解释这个。", "华东"),
        ("解释一下选中的这个。", "华东"),
        ("圈出华南！", "华南"),
        ("高亮西北", "西北"),
        ("本期华东营收是多少？", "华东"),
        ("本期营收是多少？", "8,436,758"),
        ("比上期净增了多少？", "1,546,597"),
        ("怎么核对统计口径？", "evidence"),
        ("怎么按渠道分组？", "filters"),
        ("教我怎么切换成折线图", "types"),
        ("如何保存预览？", "adopt"),
    ],
)
def test_region_read_only_utterances(example, q, expected):
    _, _, view, _ = example
    reply = describe(view, local_action(q, view, EAST), EAST)
    assert expected in (reply["label"], reply["anchor"]) or expected in reply["text"]


@pytest.mark.parametrize(
    ("q", "expected"),
    [
        ("哪个渠道最高？", "直营"),
        ("哪个渠道增长贡献最大？", "42.79%"),
        ("谁贡献了最多的增长？", "260,242"),
        ("这个渠道贡献了多少增长", "经销"),
        ("请圈出线上", "线上"),
        ("直营净增了多少？", "186,935"),
        ("华东净增多少？", "608,145"),
    ],
)
def test_drilled_down_utterances(example, q, expected):
    _, _, _, view = example
    reply = describe(view, local_action(q, view, CHANNELS), CHANNELS)
    assert expected in reply["text"]


@pytest.mark.parametrize(
    ("q", "region"),
    [
        ("只看这个，按渠道分组。", "华东"),
        ("只看这个地区，把本季度营收按渠道分组，同时保留上季度的数据作比较。", "华东"),
        ("只看这个区域，按渠道拆开", "华东"),
        ("等等，只看华南，改为按渠道分组", "华南"),
        ("只要华北，按渠道看", "华北"),
        ("只看华东，按渠道拆分", "华东"),
        ("不要华东，改看华南，按渠道分组", "华南"),
        ("只看华东，不对，换华南，按渠道分组", "华南"),
        ("只看华东，按渠道分组，保留上季度对比", "华东"),
        ("二零二六年第三季度只看华东，按渠道分组", "华东"),
        ("2026 年第 3 季度只看华东，按渠道分组", "华东"),
    ],
)
def test_spoken_corrections_are_unambiguous_with_an_explicit_replacement(example, q, region):
    ws, key, view, _ = example
    assert local_action(q, view, EAST) is None
    result = ws.followup(key, q, view["id"], focus=EAST)
    assert not result["review"], q
    assert result["plan"] == dict(
        view["plan"],
        group="渠道",
        filters=[*view["plan"]["filters"], {"field": "区域", "value": region}],
    )


@pytest.mark.parametrize(
    "q",
    [
        "不要看华东",
        "只看这个，用两百元代替营收",
        "华东还是华南",
        "按渠道分组，把订单发给同事",
        "只看华东和华南",
        "2026 年第二季度只看华东，按渠道分组",
        "只看华东，保留上年度的数据",
        "选中第一和第二名",
        "把这个地区的营收乘以二",
        "华东不要改为华南",
        "利润最高是哪里？",
    ],
)
def test_negations_ambiguous_numbers_and_unsupported_actions_require_clarification(example, q):
    ws, key, view, _ = example
    try:
        action = local_action(q, view, EAST)
        if action:
            describe(view, action, EAST)
            pytest.fail("unexpected answer")
        assert ws.followup(key, q, view["id"], focus=EAST)["review"]
    except Clarify:
        pass
