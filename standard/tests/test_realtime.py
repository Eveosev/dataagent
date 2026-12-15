"""Concurrency and trust boundaries of the local live workbench."""

import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi.testclient import TestClient

from dataagent_standard.webapp import create_app

API = "/api/analysis"


@pytest.fixture
def live(tmp_path):
    token = "t" * 40
    with TestClient(create_app(tmp_path, token), base_url="http://localhost") as c:
        assert c.get(API + "/traces").status_code == 401
        assert c.post("/api/auth", json={"token": token}).is_success
        ws = c.app.state.library
        key = ws.index()["sources"][0]["id"]
        rid = ws.context(key)["history"][0]["id"]
        response = c.post(API + "/sessions", json={"run": rid})
        assert response.status_code == 200
        start = response.json()
        yield c, ws, key, API + "/sessions/" + start["session"], start


def turn(view, n, question, **extra):
    return dict(base=view["base"], turn_seq=n, op_id=f"op-{n}", question=question, **extra)


def get_preview(c, path):
    state = c.get(path).json()
    assert state["status"] == "preview", state
    return c.get(path + "/results/" + state["preview_ref"]).json()


def test_latest_only_even_when_old_result_has_same_region(live, monkeypatch):
    c, ws, key, path, start = live
    started, release = Event(), Event()
    real = ws.preview

    def delayed(*args, **kwargs):
        result = real(*args, **kwargs)
        if result["current"]["total"]["value"] == 2310893:
            started.set()
            assert release.wait(10)
        return result

    monkeypatch.setattr(ws, "preview", delayed)
    with ThreadPoolExecutor() as pool:
        old = pool.submit(c.post, path + "/turns", json=turn(start, 1, "只看华东，换成按渠道"))
        try:
            assert started.wait(5)
            assert c.post(path + "/turns", json=turn(start, 2, "换成华南")).status_code == 202
            assert get_preview(c, path)["current"]["total"]["value"] == 1877020
            second = c.get(path).json()
            assert c.post(path + "/turns", json=turn(second, 3, "只看华东直营")).status_code == 202
        finally:
            release.set()
        assert old.result().status_code == 202
    assert get_preview(c, path)["current"]["total"]["value"] == 936574
    assert len(ws.context(key)["history"]) == 1
    events = c.get(API + "/traces/" + start["session"]).json()["events"]
    assert [e["generation"] for e in events if e["kind"] == "preview"] == [2, 3]
    assert events[-1]["kind"] == "stale" and events[-1]["generation"] == 1
    assert events[-1]["context"]["total"] == 936574
    assert events[-1]["parent"] in {e["event_id"] for e in events if e["generation"] == 1}


def test_dedup_out_of_order_resume_and_adoption(live):
    c, ws, key, path, start = live
    focus = next(x["ref"] for x in start["focus_refs"] if x["label"] == "华南")
    op = turn(start, 13, "只看这个，换成按渠道", focus_ref=focus)
    first = c.post(path + "/turns", json=op)
    assert first.status_code == 202
    assert c.post(path + "/turns", json=turn(start, 12, "只看华东")).status_code == 409
    assert c.post(path + "/turns", json=op).json() == first.json()
    assert c.post(path + "/turns", json={**op, "question": "换华东"}).status_code == 409
    status = c.get(path).json()
    assert status["generation"] == 1 and status["turn_seq"] == 13
    assert c.post(path + "/turns", json=turn(start, 14, "只看华东")).status_code == 409
    assert (
        c.post(path + "/turns", json=turn(status, 14, "只看这个", focus_ref=focus)).status_code
        == 409
    )
    stream = c.get(path + "/events?after=1")
    assert stream.headers["content-type"].startswith("text/event-stream")
    events = [json.loads(line[5:]) for line in stream.text.splitlines() if line.startswith("data:")]
    assert [e["type"] for e in events] == ["proposal", "query", "preview_ready"]
    assert events[0]["stream_seq"] == 2
    preview = get_preview(c, path)
    assert preview["current"]["total"]["value"] == 1877020
    assert "indices" not in preview["current"] and "_signature" not in preview
    assert "query" not in preview["current"]
    assert len(ws.context(key)["history"]) == 1
    body = {
        "op_id": "save-1",
        "generation": 1,
        "preview_ref": status["preview_ref"],
        "base": status["base"],
    }
    saved = c.post(path + "/adopt", json=body)
    assert saved.status_code == 200
    assert c.post(path + "/adopt", json=body).json() == saved.json()
    assert saved.json()["run"] == preview["id"]
    assert len(ws.context(key)["history"]) == 2
    assert c.get(path + "/results/" + status["preview_ref"]).status_code == 404
    assert c.delete(path).is_success
    assert c.get(path).status_code == 404
    assert c.get(API + "/traces/" + start["session"]).json()["events"][-1]["kind"] == "adopted"


def test_review_interrupt_and_rollback(live):
    c, ws, key, path, start = live
    assert c.post(path + "/turns", json=turn(start, 1, "只看这个")).status_code == 202
    state = c.get(path).json()
    assert state["status"] == "review"
    proposal = state["review"]
    body = {
        "generation": 1,
        "proposal_ref": proposal["proposal_ref"],
        "accept": True,
        "plan": proposal["plan"],
    }
    assert c.post(path + "/reviews", json=body).is_success
    first = get_preview(c, path)
    assert c.post(path + "/reviews", json=body).status_code == 409
    assert c.post(
        path + "/turns", json=turn(c.get(path).json(), 2, "只看华南，按渠道拆")
    ).is_success
    assert c.post(path + "/interrupt", json={"generation": 1}).json()["stopped"] is False
    assert get_preview(c, path)["current"]["total"]["value"] == 1877020
    state = c.get(path).json()
    undo = c.post(path + "/revert", json={"generation": 2, "base": state["base"]})
    assert undo.is_success and get_preview(c, path)["id"] == first["id"]
    assert (
        c.post(path + "/revert", json={"generation": 2, "base": state["base"]}).status_code == 409
    )
    assert len(ws.context(key)["history"]) == 1


def test_non_demo_trace_contains_no_private_values(live):
    c, _, _, _, _ = live
    data = "分组,机密金额\n机密门店,725831\n".encode()
    key = c.post("/api/sources?name=private.csv", content=data).json()["id"]
    plan = {"op": "sum", "field": "机密金额", "group": "分组"}
    rid = c.post("/api/sources/" + key + "/run", json={"question": "私密", "plan": plan}).json()[
        "id"
    ]
    state = c.post(API + "/sessions", json={"run": rid}).json()
    path = API + "/sessions/" + state["session"]
    assert c.post(
        path + "/turns", json=turn(state, 1, "只看这个", focus_ref=state["focus_refs"][0]["ref"])
    ).is_success
    body = c.get(API + "/traces/" + state["session"]).text
    assert all(s not in body for s in ["私密", "只看这个", "机密", "725831", "private.csv", rid])


def test_interrupt_is_generation_scoped_before_query(live, monkeypatch):
    c, ws, key, path, start = live
    started, release = Event(), Event()
    followup = ws.followup

    def hold(*args):
        if args[1] == "只看华东":
            started.set()
            assert release.wait(8)
        return followup(*args)

    monkeypatch.setattr(ws, "followup", hold)
    with ThreadPoolExecutor() as pool:
        old = pool.submit(c.post, path + "/turns", json=turn(start, 1, "只看华东"))
        try:
            assert started.wait(5)
            stop = c.post(path + "/interrupt", json={"generation": 1})
            assert stop.json() == {"stopped": True, "backend": "unknown"}
            assert c.post(path + "/turns", json=turn(start, 2, "只看华南，换成按渠道")).is_success
            assert not c.post(path + "/interrupt", json={"generation": 1}).json()["stopped"]
        finally:
            release.set()
        assert old.result().status_code == 202
    events = c.get(API + "/traces/" + start["session"]).json()["events"]
    assert [e["kind"] for e in events if e["generation"] == 1] == ["accepted", "interrupt", "stale"]
    assert get_preview(c, path)["current"]["total"]["value"] == 1877020
    assert len(ws.context(key)["history"]) == 1


def test_unknown_group_does_not_enter_trace_or_supersede_a_valid_input(live):
    c, ws, key, path, start = live
    plan = ws.result(start["base"]["run"])["plan"]
    marker = "不应记录的字段"
    body = turn(start, 1, "只看华东", plan={**plan, "group": marker})
    assert c.post(path + "/turns", json=body).status_code == 422
    assert c.get(path).json()["generation"] == 0
    assert c.post(path + "/turns", json=turn(start, 2, "只看华南")).is_success
    assert marker not in c.get(API + "/traces/" + start["session"]).text
    assert len(ws.context(key)["history"]) == 1


@pytest.mark.parametrize("revoke_during_compute", [True, False])
def test_revoked_metric_blocks_publication_and_result_access(
    live, monkeypatch, revoke_during_compute
):
    c, ws, key, path, start = live
    real = ws.preview

    def compute(*args):
        preview = real(*args)
        if revoke_during_compute:
            ws.revoke(key, "营收", 1)
        return preview

    monkeypatch.setattr(ws, "preview", compute)
    assert c.post(path + "/turns", json=turn(start, 1, "只看华东")).is_success
    if revoke_during_compute:
        state = c.get(path).json()
        assert state["status"] == "error" and not state["preview_ref"]
        events = c.get(API + "/traces/" + start["session"]).json()["events"]
        assert "preview" not in [e["kind"] for e in events]
    else:
        view = c.get(path).json()
        ws.revoke(key, "营收", 1)
        assert c.get(path + "/results/" + view["preview_ref"]).status_code == 409
        assert c.post(path + "/turns", json=turn(view, 2, "只看华南")).status_code == 409
    assert len(ws.context(key)["history"]) == 1


def test_live_boundary_custom_metric_and_empty_close_request(live):
    c, _, _, path, start = live
    rid = start["base"]["run"]
    assert c.request("DELETE", path, content=b"unexpected").status_code == 413
    assert c.post(
        "/api/runs/" + rid + "/confirm",
        json={"name": "营收", "expected": 1, "unit": "元", "note": "新版本"},
    ).is_success
    session = c.post(API + "/sessions", json={"run": rid}).json()
    # The run's original version has expired. A new ordinary analysis binds the new one.
    assert (
        c.post(
            API + "/sessions/" + session["session"] + "/turns", json=turn(session, 1, "只看华东")
        ).status_code
        == 409
    )
    base = c.get("/api/runs/" + rid).json()
    rid = c.post(
        "/api/sources/" + base["source_id"] + "/run",
        json={"question": "本期营收", "plan": base["plan"]},
    ).json()["id"]
    session = c.post(API + "/sessions", json={"run": rid}).json()
    path = API + "/sessions/" + session["session"]
    assert c.post(path + "/turns", json=turn(session, 1, "只看华东")).is_success
    preview = get_preview(c, path)
    assert preview["metric"]["version"] == 2
    assert '"query"' not in json.dumps(preview)


@pytest.mark.parametrize("stop", [False, True])
def test_late_preview_replacement_is_bound_to_its_accepted_selection(live, stop):
    c, ws, key, path, state = live
    east, south = state["focus_refs"][:2]
    initial = turn(state, 1, "只看这个，按渠道分组", focus_ref=east["ref"], collaboration={})
    receipt = c.post(path + "/turns", json=initial).json()
    assert get_preview(c, path)["current"]["total"]["value"] == 2310893
    if stop:
        assert c.post(path + "/interrupt", json={"generation": receipt["generation"]}).json()[
            "stopped"
        ]
    question = turn(
        state, 2, "等等，换华南", replaces="op-1", focus_ref=east["ref"], collaboration={}
    )
    assert c.post(path + "/turns", json=dict(question, focus_ref=south["ref"])).status_code == 409
    assert c.post(path + "/turns", json=question).status_code == 202
    result = get_preview(c, path)
    assert result["current"]["total"]["value"] == 1877020
    assert len(ws.context(key)["history"]) == 1
