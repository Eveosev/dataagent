"""The live-collaboration probe checks a draft without saving or activating it."""

import pytest
from fastapi.testclient import TestClient

from dataagent_standard.webapp import create_app

TOKEN = "collaboration-test-only_" * 2
MODEL = "/api/settings/model"
PROBE = MODEL + "/test-collaboration"
KEY = "fixture-key-never-return"
DRAFT = {"base_url": "http://127.0.0.1:9001/v1", "model": "fixture", "api_key": KEY}


@pytest.fixture
def client(tmp_path, monkeypatch):
    for name in ("DATAAGENT_MODEL", "DATAAGENT_MODEL_URL", "DATAAGENT_MODEL_KEY"):
        monkeypatch.delenv(name, raising=False)
    with TestClient(create_app(tmp_path, TOKEN, demo=False), base_url="http://127.0.0.1") as c:
        assert c.post(PROBE, json=DRAFT).status_code == 401
        assert c.post("/api/auth", json={"token": TOKEN}).is_success
        yield c


def test_collaboration_probe_only_sends_fixed_message_and_never_saves(
    client, tmp_path, monkeypatch
):
    calls = []

    def respond(connection, messages):
        calls.append((connection, messages))
        return "private provider output"

    monkeypatch.setattr("dataagent_standard.chat_transport.chat", respond)
    before = client.get(MODEL).json()
    response = client.post(PROBE, json={**DRAFT, "remember": True})
    assert response.is_success and response.json() == {"ok": True}
    ((connection, messages),) = calls
    assert connection.api_key == KEY
    assert messages == [{"role": "user", "content": "连接测试。请只回复 OK。"}]
    assert client.get(MODEL).json() == before
    assert not (tmp_path / "model.json").exists()


def test_reuse_only_for_the_same_endpoint_and_current_revision(client, monkeypatch):
    calls = []

    def respond(connection, messages):
        calls.append(connection)
        return "OK"

    monkeypatch.setattr("dataagent_standard.chat_transport.chat", respond)
    state = client.post(MODEL, json=DRAFT).json()
    draft = {**DRAFT, "api_key": "", "reuse_key": True, "revision": state["revision"]}
    for changes in ({"base_url": "https://elsewhere.invalid/v1"}, {"revision": "outdated"}):
        response = client.post(PROBE, json={**draft, **changes})
        assert response.status_code == 422 and KEY not in response.text
    assert not calls
    assert client.post(PROBE, json=draft).is_success
    assert len(calls) == 1 and calls[0].api_key == KEY
    assert client.get(MODEL).json() == state


def test_transport_failure_does_not_echo_credentials_or_change_active_settings(client, monkeypatch):
    def denied(*args):
        raise OSError("provider error included " + KEY)

    monkeypatch.setattr("dataagent_standard.chat_transport._request", denied)
    state = client.post(MODEL, json=DRAFT).json()
    response = client.post(PROBE, json={**DRAFT, "model": "different"})
    assert response.status_code == 422
    assert KEY not in response.text and "provider error" not in response.text
    assert client.get(MODEL).json() == state
