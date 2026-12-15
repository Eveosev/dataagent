"""The collaboration overlay shares the live turn manager, including its trust boundaries."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
import test_realtime
from test_realtime import API, get_preview, turn

live = test_realtime.live


def configure(client):
    return client.post(
        "/api/settings/model",
        json={
            "base_url": "http://127.0.0.1:1/v1",
            "model": "loopback",
            "api_key": "offline-test-key",
        },
    ).json()["revision"]


def task(state, n, question, mode="do", revision=None, **kwargs):
    return turn(
        state, n, question, collaboration={"mode": mode, "model_revision": revision}, **kwargs
    )


def test_in_app_guidance_preserves_view_and_reuses_focus(live, monkeypatch):
    c, ws, key, path, start = live
    configure(c)
    resp = c.post(path + "/turns", json=task(start, 1, "圈出华东", "look"))
    assert resp.status_code == 202
    state = c.get(path).json()
    assert state["status"] == "guided" and state["base"] == start["base"]
    assert state["guidance"]["label"] == "华东"
    east = next(x["ref"] for x in state["focus_refs"] if x["label"] == "华东")
    assert c.post(
        path + "/turns", json=task(state, 2, "只看这个，换成按渠道", focus_ref=east)
    ).is_success
    assert get_preview(c, path)["current"]["total"]["value"] == 2310893
    preview = c.get(path).json()
    monkeypatch.setattr(ws, "preview", lambda *_: pytest.fail("guidance must not query"))
    assert c.post(path + "/turns", json=task(preview, 3, "谁贡献了最多增长", "look")).is_success
    state = c.get(path).json()
    assert state["guidance"]["label"] == "经销" and "42.79" in state["guidance"]["text"]
    assert state["preview_ref"] == preview["preview_ref"]
    assert c.post(path + "/turns", json=task(state, 4, "怎么切换图表", "teach")).is_success
    assert c.get(path).json()["guidance"]["anchor"] == "types"
    assert len(ws.context(key)["history"]) == 1
    assert not any(
        e["context"]["model"] for e in c.get(API + "/traces/" + start["session"]).json()["events"]
    )


def test_projection_and_model_confirmation(live, monkeypatch):
    c, ws, key, path, start = live
    rev = configure(c)
    focus = next(x["ref"] for x in start["focus_refs"] if x["label"] == "华东")
    captured = []

    def model(conn, messages, **kwargs):
        captured.append(json.loads(messages[-1]["content"]))
        view = captured[-1]
        field = next(k for k, v in view["dimensions"].items() if v == "渠道")
        return json.dumps(
            {
                "action": "preview",
                "change": {"group_by": field, "filter_on": view["selection"]["ref"]},
            }
        )

    monkeypatch.setattr("dataagent_standard.collaboration.chat", model)
    body = task(start, 1, "这个区域按销售渠道拆一下", "do", rev, focus_ref=focus)
    ticket = c.post(path + "/turns", json=body)
    assert ticket.status_code == 202
    state = c.get(path).json()
    assert state["status"] == "review" and state["preview_ref"] is None
    assert state["review"]["plan"]["group"] == "渠道"
    assert state["review"]["plan"]["filters"][-1] == {"field": "区域", "value": "华东"}
    assert c.post(path + "/turns", json=body).json() == ticket.json() and len(captured) == 1
    sent = json.dumps(captured, ensure_ascii=False)
    assert all(
        x not in sent
        for x in [
            "华东",
            "已支付",
            "2310893",
            "SO-",
            "offline-test-key",
            state["session"],
            rev,
            focus,
            "SELECT",
            start["base"]["run"],
        ]
    )
    assert captured[0]["schema"] == "analysis.context/1"
    assert captured[0]["view"]["metric"]["locked"] is True
    assert c.post(
        path + "/reviews",
        json={"generation": 1, "proposal_ref": state["review"]["proposal_ref"], "accept": True},
    ).is_success
    result = get_preview(c, path)
    assert result["current"]["total"]["value"] == 2310893
    assert result["method"] == "model"
    assert len(ws.context(key)["history"]) == 1
    trace = c.get(API + "/traces/" + start["session"])
    assert "offline-test-key" not in trace.text and body["question"] not in trace.text
    assert any(e["kind"] == "model" and e["context"]["model"] for e in trace.json()["events"])


def test_interrupt_rejects_late_model_and_stale_settings(live, monkeypatch):
    c, ws, key, path, start = live
    rev = configure(c)
    started = Event()
    cancelled = Event()

    def model(conn, messages, *, cancel):
        started.set()
        if cancel.wait(6):
            cancelled.set()
        return '{"action":"preview","change":{"chart":"table"}}'

    monkeypatch.setattr("dataagent_standard.collaboration.chat", model)
    with ThreadPoolExecutor() as pool:
        old = pool.submit(c.post, path + "/turns", json=task(start, 1, "切成表格", "do", rev))
        assert started.wait(3)
        assert c.post(path + "/turns", json=task(start, 2, "哪一组营收最高", "look")).is_success
        assert old.result().is_success and cancelled.is_set()
    state = c.get(path).json()
    assert state["status"] == "guided" and state["guidance"]["label"] == "华东"
    assert c.post("/api/settings/model/clear", json={"revision": rev}).is_success
    assert c.post(path + "/turns", json=task(state, 3, "换成表格", "do", rev)).status_code == 422
    assert c.get(path).json()["generation"] == 2 and len(ws.context(key)["history"]) == 1
    events = c.get(API + "/traces/" + state["session"]).json()["events"]
    assert any(e["kind"] == "stale" for e in events)
    assert not any(e["kind"] == "query" for e in events)


def test_invalid_actions_and_modes_cannot_write_or_read_extra_data(live, monkeypatch):
    c, ws, key, path, start = live
    rev = configure(c)
    monkeypatch.setattr(ws, "preview", lambda *_: pytest.fail("invalid actions cannot run"))
    for n, reply in enumerate(
        [
            '{"action":"preview","change":{"group_by":"unknown"}}',
            '{"action":"preview","change":{"filter_on":"bad"}}',
            '{"action":"preview","change":{"group_by":"d1","sql":"SELECT PRIVATE_MARKER"}}',
            '{"action":"adopt","run":"PRIVATE_MARKER"}',
            '{"action":"explain","measure":"net_delta","scope":"selection","total":999}',
            '{"action":"preview","change":{"chart":"bar","chart":"line"}}',
            '{"action":"preview","change":{"chart":"table"}}',
            '{"action":"preview","change":{}}',
            "PRIVATE_MARKER",
        ],
        1,
    ):
        monkeypatch.setattr(
            "dataagent_standard.collaboration.chat", lambda *a, data=reply, **kw: data
        )
        assert c.post(
            path + "/turns", json=task(start, n, "帮我看看", "look" if n == 7 else "do", rev)
        ).is_success
        state = c.get(path).json()
        assert state["status"] == "error" and not state["preview_ref"] and not state["review"]
        assert "PRIVATE_MARKER" not in str(state)
    assert len(ws.context(key)["history"]) == 1
    assert "PRIVATE_MARKER" not in c.get(API + "/traces/" + state["session"]).text


def test_stale_metric_not_sent_to_provider(live, monkeypatch):
    c, ws, key, path, start = live
    revision = configure(c)
    actual = ws.mentioned_filters
    calls = []

    def revoke(*args):
        ws.revoke(key, "营收", 1)
        return actual(*args)

    monkeypatch.setattr(ws, "mentioned_filters", revoke)
    monkeypatch.setattr(
        "dataagent_standard.collaboration.chat", lambda *a, **k: calls.append(a) or "{}"
    )
    assert (
        c.post(path + "/turns", json=task(start, 1, "圈出华东", "look", revision)).status_code
        == 202
    )
    assert c.get(path).json()["status"] == "error"
    assert not calls


def test_model_approval_survives_guidance_but_not_connection_change(live, monkeypatch):
    c, ws, key, path, start = live
    rev = configure(c)
    monkeypatch.setattr(
        "dataagent_standard.collaboration.chat",
        lambda *a, **k: '{"action":"preview","change":{"chart":"table"}}',
    )
    body = task(start, 1, "换成表格", "do", rev)
    body["collaboration"]["direct_preview"] = True
    assert c.post(path + "/turns", json=body).is_success
    assert get_preview(c, path)["chart"]["chart"] == "table"
    assert c.post(
        path + "/turns", json=task(c.get(path).json(), 2, "解释这张图", "look")
    ).is_success
    state = c.get(path).json()
    assert state["status"] == "guided"
    assert c.post("/api/settings/model/clear", json={"revision": rev}).is_success
    payload = {k: state[k] for k in ("base", "preview_ref", "generation")}
    assert c.post(path + "/adopt", json={**payload, "op_id": "save-model"}).status_code == 409
    assert c.get(path + "/results/" + state["preview_ref"]).status_code == 409
    assert c.post(
        path + "/revert", json={"base": state["base"], "generation": state["generation"]}
    ).is_success
    assert not c.get(path).json()["preview_ref"] and len(ws.context(key)["history"]) == 1


def test_model_current_view_net_delta_is_not_largest_region(live, monkeypatch):
    c, _, _, path, start = live
    rev = configure(c)
    monkeypatch.setattr(
        "dataagent_standard.collaboration.chat",
        lambda *a, **k: '{"action":"explain","measure":"net_delta","scope":"current_view"}',
    )
    assert c.post(path + "/turns", json=task(start, 1, "本期净增额是多少", "look", rev)).is_success
    note = c.get(path).json()["guidance"]
    assert note["label"] is None and "1,546,597" in note["text"]


def test_explicit_model_correction_and_metric_lock(live, monkeypatch):
    c, ws, key, path, _ = live
    rev = configure(c)

    def model(conn, messages, *, cancel):
        ctx = json.loads(messages[-1]["content"])
        mention = ctx["mentions"][0]
        return json.dumps({"action": "preview", "change": {"filter_on": mention["ref"]}})

    monkeypatch.setattr("dataagent_standard.collaboration.chat", model)
    for seq, (question, total) in enumerate(
        [("只看华东", 2310893), ("等等，换华南", 1877020), ("只看未支付", None)], 1
    ):
        body = task(c.get(path).json(), seq, question, "do", rev)
        body["collaboration"]["direct_preview"] = True
        assert c.post(path + "/turns", json=body).is_success
        if total:
            assert get_preview(c, path)["current"]["total"]["value"] == total
        else:
            assert c.get(path).json()["status"] == "error"
    assert len(ws.context(key)["history"]) == 1


def test_without_a_mode_each_turn_can_guide_explain_or_change_the_view(live):
    c, ws, key, path, state = live

    def ask(question):
        nonlocal state
        body = turn(state, state["turn_seq"] + 1, question, collaboration={})
        assert c.post(path + "/turns", json=body).status_code == 202
        state = c.get(path).json()
        return state

    assert ask("帮我看看哪个区域营收最高")["guidance"]["label"] == "华东"
    assert ask("怎么按渠道分组")["guidance"]["anchor"] == "filters"
    assert not state["preview_ref"]
    assert ask("按渠道分组")["status"] == "preview"
    preview_ref = state["preview_ref"]
    assert get_preview(c, path)["plan"]["group"] == "渠道"
    assert ask("教我怎么切换图表")["guidance"]["anchor"] == "types"
    assert state["preview_ref"] == preview_ref
    assert ask("换成折线图")["status"] == "preview"
    assert get_preview(c, path)["chart"]["chart"] == "line"
    assert len(ws.context(key)["history"]) == 1


def test_auto_restricts_model_previews_by_request_even_with_direct_preview(live, monkeypatch):
    c, ws, key, path, start = live
    rev = configure(c)
    sent = []

    def model(conn, messages, **kwargs):
        sent.append(json.loads(messages[-1]["content"]))
        return '{"action":"preview","change":{"chart":"line"}}'

    monkeypatch.setattr("dataagent_standard.collaboration.chat", model)
    for i, question in enumerate(
        ["怎么换成折线图", "解释这张图", "圈出华东", "哪个区域营收最高", "换成折线图"],
        1,
    ):
        body = turn(
            start, i, question, collaboration={"model_revision": rev, "direct_preview": True}
        )
        assert c.post(path + "/turns", json=body).status_code == 202
        state = c.get(path).json()
        assert sent[-1]["mode"] == "auto"
        if question != "换成折线图":
            assert "preview" not in sent[-1]["allowed_actions"]
            assert not state["preview_ref"] and not state["review"]
            assert "帮我做" not in (state["error"] or "")
        else:
            assert "preview" in sent[-1]["allowed_actions"]
            assert get_preview(c, path)["chart"]["chart"] == "line"
    assert len(ws.context(key)["history"]) == 1
