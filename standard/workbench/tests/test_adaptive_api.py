"""Verify ingestion, permission boundaries and model-assisted retries via the loopback API."""

import base64
import json
import struct

import pytest
from test_api import accept, post, state

from workbench.server import adaptive


@pytest.fixture
def endpoint(client, monkeypatch):
    seen = []
    replies = []

    def fake(_connection, messages, **kwargs):
        seen.append(messages)
        return replies.pop(0)

    monkeypatch.setattr(adaptive, "chat", fake)
    post(
        client,
        "/api/settings/model",
        {
            "model": "fixture",
            "base_url": "http://127.0.0.1:19130/v1",
        },
    )
    return client, "/api/" + state(client)["id"] + "/", seen, replies


def payload(data, name="private-name", origin="upload"):
    return {"data": base64.b64encode(data).decode(), "name": name, "origin": origin}


def consent(c, preview):
    return {
        "revision": state(c)["model"]["revision"],
        "fingerprint": preview["reader"]["fingerprint"],
        "sample": preview["reader"]["sample"],
    }


def test_content_detection_never_calls_model_on_native_success(endpoint):
    c, base, seen, _ = endpoint
    for file in ("plain", "stations.custom", "误传.pdf"):
        native = post(c, base + "prepare", payload(b"station;value\nA;12\nB;14", file))
        assert native["items"][0]["headers"] == ["station", "value"]
        assert native["reader"] is None
    assert not seen


def test_fde_scope_cannot_be_imported_and_is_separate_per_project(endpoint):
    c, base, seen, _ = endpoint
    f = payload(b"id|value|secret\nB|14|HIDDEN\nA|12|OTHER", "sensors.telemetry", "fde")
    prepared = post(c, base + "prepare", {**f, "relative": "folder/sensors.telemetry"})
    ticket = prepared["items"][0]["ticket"]
    assert not prepared["reader"] and "HIDDEN" not in str(prepared)
    assert c.post(base + "import", json=[{"token": ticket}]).status_code == 409
    approval = {"ticket": ticket, "fields": ["id", "value"], "purpose": "核对数值"}
    assert c.post(base + "grant-local", json={**approval, "fields": ["other"]}).status_code == 403
    other = "/api/" + post(c, "/api/projects", {"name": "隔离"})["id"] + "/"
    assert c.post(other + "grant-local", json=approval).status_code == 409
    preview = post(c, base + "grant-local", approval)[0]
    assert "HIDDEN" not in str(preview) and "secret" not in str(preview)
    assert preview["receipt"]["selectedPath"] == "folder/sensors.telemetry"
    assert preview["sample"] == [["B", "14"], ["A", "12"]]
    post(c, base + "discard", [ticket, preview["token"]])
    assert c.post(base + "grant-local", json=approval).status_code == 409
    assert not seen


@pytest.mark.parametrize("origin", ["upload", "fde"])
def test_review_redact_retry_and_analyze(endpoint, origin):
    c, base, seen, replies = endpoint
    data = json.dumps(
        {"readings": [{"site": "secret-station", "v": i} for i in range(70)]}
    ).encode()
    f = payload(data, "private-name.odd", origin)
    review = post(c, base + "prepare", f)
    assert not seen and not review["items"] and review["reader"]
    assert len(review["reader"]["sample"]) <= 1200
    approved = {**consent(c, review), "sample": '{"readings":[{"site":"***","v":0}]}'}
    assert state(c)["assets"] == []
    local = {**f, "reader": approved}
    assert (
        c.post(
            base + "prepare", json={**local, "reader": {**approved, "revision": "old"}}
        ).status_code
        == 409
    )
    assert (
        c.post(base + "prepare", json={**local, "data": payload(data + b" ")["data"]}).status_code
        == 409
    )
    assert (
        c.post(base + "prepare", json={**local, "relative": "../private-name.odd"}).status_code
        == 400
    )
    assert not seen
    replies.extend(
        [
            "import os",
            'records = json(text)["readings"]\nheaders = ["站点","读数"]\nrow = [record["site"],record["v"]]',
        ]
    )
    result = post(c, base + "prepare", local)
    assert len(seen) == 2 and "repair" in seen[-1][-1]["content"]
    assert all(x not in str(seen) for x in ["secret-station", "private-name", "fingerprint"])
    item = result["items"][0]
    assert item["count"] == 70 and item["reader"]["attempts"] == 2
    if origin == "fde":
        assert "secret-station" not in str(item) and "token" not in item
        item = post(
            c,
            base + "grant-local",
            {"ticket": item["ticket"], "fields": ["读数"], "purpose": "核算"},
        )[0]
        assert "secret-station" not in str(item) and item["receipt"]["fields"] == ["读数"]
    assert not state(c)["assets"]
    assert item["reader"]["kind"] == "ai"
    key = accept(c, base, item)
    tid = post(c, base + "tasks")["id"]
    post(c, base + "ask", {"task": tid, "question": "读数合计", "ids": [key]})
    assert state(c)["turns"][-1]["answer"]["total"]["v"] == sum(range(70))
    assert len(seen) == 2


def test_binary_model_reader_and_failure_is_recoverable(endpoint):
    c, base, seen, replies = endpoint
    f = payload(b"RAWD" + struct.pack("<HHHH", 3, 8, 4, 2))
    review = post(c, base + "prepare", f)
    assert not review["reader"]["codec"]
    local = {**f, "reader": consent(c, review)}
    replies.extend(["UNREADABLE", "records = 1\nline = record"])
    failed = post(c, base + "prepare", local)
    assert not failed["items"] and "两次" in failed["unreadable"]
    assert failed["reader"] is None
    assert not state(c)["assets"] and len(seen) == 2
    replies.append('records = unpack("<HH",raw[4:])\nheaders=["id","score"]\nrow=record')
    result = post(c, base + "prepare", local)
    assert result["items"][0]["sample"] == [["3", "8"], ["4", "2"]]
    assert result["items"][0]["reader"]["attempts"] == 1


def test_mixed_formats_and_no_model_configuration(client):
    base = "/api/" + state(client)["id"] + "/"
    f = payload(b"\x00\x01\x02")
    result = post(client, base + "prepare", f)
    assert not result["items"] and result["reader"]["sample"] == "00 01 02"
    failure = client.post(base + "prepare", json={**f, "reader": consent(client, result)})
    assert failure.status_code == 409
    plain = post(client, base + "prepare", payload(b"sensor A=12\nsensor B=7"))
    assert plain["items"][0]["type"] == "doc"
    assert plain["reader"] and not state(client)["assets"]
