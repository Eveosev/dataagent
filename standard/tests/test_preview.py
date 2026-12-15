"""Real local plans, execution and evidence for the live preview path."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest

from dataagent_standard import workspace
from dataagent_standard.analysis import Plan
from dataagent_standard.plugins import MintTools
from dataagent_standard.workspace import Conflict, Missing, Workspace


@pytest.fixture
def example(tmp_path):
    with MintTools() as host:
        ws = Workspace(tmp_path, host)
        key = ws.index()["sources"][0]["id"]
        parent = ws.context(key)["history"][0]["id"]
        yield ws, key, parent


def test_six_regions_resolve_like_explicit_filters_and_preserve_metric(example, monkeypatch):
    ws, key, parent = example
    root = ws.result(parent)
    monkeypatch.setattr(ws.harness, "adopt", lambda *_: pytest.fail("preview adopted evidence"))
    assert len(root["rows"]) == 6
    for row in reversed(root["rows"]):
        focus = {"field": "区域", "value": row["label"]}
        q = "只看这个，按渠道拆开"
        proposal = ws.followup(key, q, parent, focus=focus)
        assert proposal == ws.followup(key, f"只看{row['label']}，换成按渠道", parent)
        assert not proposal["review"]
        assert proposal["plan"] == {
            **root["plan"],
            "group": "渠道",
            "filters": [*root["metric"]["measure"]["filters"], focus],
        }
        draft = ws.preview(key, q, Plan(**proposal["plan"]), parent)
        public = workspace.public_preview(draft)
        assert public["current"]["total"]["value"] == row["value"]
        assert public["prior"]["total"]["value"] == row["base"]
        assert len(public["rows"]) == len(public["chart"]["points"]) == 3
        assert public["metric"] == public["active_metric"] == root["metric"]
        assert public["unit"] == "元" and public["title"] == "营收"
        assert public["evidence"] is None and "_signature" not in public
        assert all("indices" not in public[k] for k in ("current", "prior"))
        with pytest.raises(Missing):
            ws.result(draft["id"])
    assert len(ws.context(key)["history"]) == 1


def test_revision_changes_only_temporary_filters(example):
    ws, key, parent = example
    prior = None
    for question, total in (
        ("只看华东，换成按渠道", 2310893),
        ("等等，改成华南", 1877020),
        ("只看华东直营", 936574),
    ):
        proposal = ws.followup(key, question, parent, prior)
        assert not proposal["review"]
        prior = proposal["plan"]
        assert prior["group"] == "渠道" and prior["compare"] == "previous"
        draft = ws.preview(key, question, Plan(**prior), parent)
        assert draft["current"]["total"]["value"] == total
    assert prior["filters"] == [
        {"field": "状态", "value": "已支付"},
        {"field": "区域", "value": "华东"},
        {"field": "渠道", "value": "直营"},
    ]


def test_missing_or_stale_focus_and_metric_conflicts_require_review(example):
    ws, key, parent = example
    root = ws.result(parent)["plan"]
    for q, focus in (
        ("只看这个，换成按渠道", None),
        ("只看这个", {"field": "渠道", "value": "直营"}),
        ("只看这个", {"field": "区域", "value": "不存在"}),
        ("只看华东和华南", None),
        ("只看未支付", None),
        ("按渠道看记录数", None),
        ("只看这个和华东", {"field": "区域", "value": "华南"}),
    ):
        proposal = ws.followup(key, q, parent, focus=focus)
        assert proposal["review"] and proposal["reason"] and proposal["plan"] == root
    restricted = ws.followup(key, "只看华东", parent)["plan"]
    south = {"field": "区域", "value": "华南"}
    assert ws.followup(key, "只看这个", parent, restricted, south)["review"]
    with pytest.raises(Conflict):
        ws.preview(key, "覆盖", Plan(**{**root, "filters": []}), parent)


def test_concurrent_adoption_writes_one_run_with_original_evidence(example, monkeypatch):
    ws, key, parent = example
    question = "只看华东，按渠道拆"
    plan = ws.followup(key, question, parent)["plan"]
    draft = ws.preview(key, question, Plan(**plan), parent)
    calls = []
    adopt = ws.harness.adopt

    def once(*args):
        calls.append(args[-1])
        return adopt(*args)

    monkeypatch.setattr(ws.harness, "adopt", once)
    monkeypatch.setattr(workspace, "execute", lambda *_: pytest.fail("adoption recomputed"))
    with ThreadPoolExecutor(max_workers=10) as pool:
        saved = list(pool.map(lambda _: ws.adopt_preview(key, draft), range(10)))
    assert calls == [draft["id"]]
    result = ws.result(draft["id"])
    assert saved == [result] * 10
    assert result["active_metric"] == result["metric"] == ws.result(parent)["metric"]
    assert result["rows"] == draft["rows"] and result["parent"] == parent
    assert ws.evidence(result["id"], "current", 0, 5)["total"] == result["current"]["check"]["rows"]
    assert len(ws.context(key)["history"]) == 2
    assert len(ws.context(key)["versions"]) == 1
    assert Workspace(ws.home, ws.host).adopt_preview(key, draft) == result


def test_adoption_rejects_tampering_cross_source_and_revoked_metric(example):
    ws, key, parent = example
    question = "只看华东"
    plan = ws.followup(key, question, parent)["plan"]
    draft = ws.preview(key, question, Plan(**plan), parent)
    tampered = deepcopy(draft)
    tampered["current"]["total"]["value"] = 1
    with pytest.raises(Conflict):
        ws.adopt_preview(key, tampered)
    with pytest.raises(Conflict):
        ws.adopt_preview(key, workspace.public_preview(draft))
    with pytest.raises(Conflict):
        ws.adopt_preview("different-source", draft)
    ws.revoke(key, "营收", 1)
    with pytest.raises(Conflict, match="口径"):
        ws.adopt_preview(key, draft)
    assert ws.followup(key, question, parent)["review"]
    assert len(ws.context(key)["history"]) == 1


def test_interrupted_adoption_never_blindly_replays_external_step(example, monkeypatch):
    ws, key, parent = example
    plan = ws.result(parent)["plan"]
    draft = ws.preview(key, "保留", Plan(**plan), parent)
    calls = []

    def interrupted(source, question, rid):
        calls.append(rid)
        raise RuntimeError("lost receipt")

    monkeypatch.setattr(ws.harness, "adopt", interrupted)
    with pytest.raises(RuntimeError, match="lost receipt"):
        ws.adopt_preview(key, draft)
    with pytest.raises(Conflict, match="核对"):
        ws.adopt_preview(key, draft)
    assert calls == [draft["id"]]
    assert len(ws.context(key)["history"]) == 1


def test_followup_on_uncertified_analysis_preserves_raw_measure(example):
    ws, key, _ = example
    raw = Plan(op="sum", field="支付金额", group="区域")
    parent = ws.run(key, "按区域看支付金额", raw)
    assert parent["metric"] is parent["active_metric"] is None
    proposal = ws.followup(key, "按渠道", parent["id"])
    assert not proposal["review"]
    assert Plan(**proposal["plan"]) == raw.model_copy(update={"group": "渠道"})
    trend = ws.followup(key, "按月趋势", parent["id"], prior=proposal["plan"])
    expected = Plan(op="sum", field="支付金额", group="日期", bucket="month", chart="line")
    assert not trend["review"] and Plan(**trend["plan"]) == expected
    draft = ws.preview(key, "按月趋势", expected, parent["id"])
    assert draft["metric"] is draft["active_metric"] is None
    assert draft["current"]["total"] == parent["current"]["total"]
    assert len(draft["rows"]) > 1
    unclear = ws.followup(key, "按不存在的维度", parent["id"], prior=trend["plan"])
    assert unclear["review"] and unclear["reason"] and unclear["plan"] == trend["plan"]


def test_spoken_corrections_preserve_channel_group_and_replace_region(example):
    ws, key, parent = example
    focus = {"field": "区域", "value": "华东"}
    east = ws.followup(key, "只看这个，换成按渠道", parent, focus=focus)
    assert not east["review"] and east["plan"]["group"] == "渠道"
    assert east["plan"]["filters"][-1] == focus
    for question in ("等等，换华南", "换成华南"):
        south = ws.followup(key, question, parent, prior=east["plan"])
        assert not south["review"]
        assert south["plan"] == {
            **east["plan"],
            "filters": [{"field": "状态", "value": "已支付"}, {"field": "区域", "value": "华南"}],
        }
        draft = ws.preview(key, question, Plan(**south["plan"]), parent)
        assert draft["current"]["total"]["value"] == 1877020
