import json
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from dataagent_standard.webapp import create_app

URL = "http://127.0.0.1:8765"
TOKEN = "local-test-token-" + "3" * 35
ENDPOINT = "/api/settings/duplex"
CONFIG = {
    "base_url": "https://voice.example.org/v1",
    "model": "test-audio",
    "api_key": "private-voice-fixture",
    "protocol": "openai",
}


def test_independent_duplex_connection_key_storage_revision_and_clear(tmp_path):
    app = create_app(tmp_path, TOKEN)
    with TestClient(app, base_url=URL) as c:
        assert c.get(ENDPOINT).status_code == 401
        assert c.post("/api/auth", json={"token": TOKEN}).is_success
        before = c.get("/api/settings/model").json()
        state = c.get(ENDPOINT).json()
        assert not state["ready"]
        saved = c.post(ENDPOINT, json=dict(CONFIG, revision=state["revision"]))
        assert saved.is_success, saved.text
        assert saved.json()["ready"] and saved.json()["has_key"]
        assert CONFIG["api_key"] not in saved.text + (tmp_path / "duplex.json").read_text()
        assert (tmp_path / "duplex.json").stat().st_mode & 0o077 == 0
        assert c.get("/api/settings/model").json() == before
        public = c.get("/api/workspace")
        assert CONFIG["api_key"] not in public.text
        assert public.json()["platform"]["duplex"]["ready"]
        assert c.post(ENDPOINT, json=dict(CONFIG, revision=state["revision"])).status_code == 422
        for change in ({"base_url": "https://elsewhere.test"}, {"protocol": "vllm"}):
            assert (
                c.post(
                    ENDPOINT, json=dict(CONFIG, api_key="", reuse_key=True, **change)
                ).status_code
                == 422
            )
        assert c.post(ENDPOINT, json=dict(CONFIG, remember=True)).is_success
        assert json.loads((tmp_path / "duplex.json").read_bytes())["api_key"] == CONFIG["api_key"]
        assert not c.post(ENDPOINT + "/clear", json={"revision": state["revision"]}).is_success
        assert not c.post(ENDPOINT + "/clear", json={}).json()["ready"]
        assert not (tmp_path / "duplex.json").exists()


def test_duplex_addresses_and_permissions(tmp_path, monkeypatch):
    from dataagent_standard.duplex_settings import DuplexConnection, DuplexDraft, DuplexSettings

    for protocol, base, path, params in (
        ("openai", "https://voice.test/v1", "/v1/realtime", {"model": ["test-audio"]}),
        ("openai", "wss://voice.test/custom", "/custom", {"model": ["test-audio"]}),
        ("minicpm", "wss://voice.test/v1/realtime?mode=audio", "/v1/realtime", {"mode": ["audio"]}),
        ("minicpm", "wss://voice.test", "/v1/realtime", {"mode": ["audio"]}),
        ("minicpm", "wss://voice.test/v1/realtime?mode=video", "/v1/realtime", {"mode": ["audio"]}),
        ("vllm", "ws://127.0.0.1:9191/v1/realtime?duplex=1", "/v1/realtime", {"duplex": ["1"]}),
    ):
        conn = DuplexConnection(**dict(CONFIG, base_url=base, protocol=protocol))
        dest = urlsplit(conn.endpoint())
        assert dest.scheme == ("ws" if protocol == "vllm" else "wss")
        assert dest.path == path and parse_qs(dest.query) == params
    legacy = DuplexConnection(
        **dict(CONFIG, protocol="minicpm-legacy", base_url="wss://a.test/ws/duplex/{session_id}")
    )
    assert legacy.endpoint().startswith("wss://a.test/ws/duplex/audio_duplex_")
    assert legacy.endpoint() != legacy.endpoint()
    for invalid in (
        "ws://voice.test",
        "http://10.0.0.2:8010",
        "wss://x:y@voice.test",
        "https://voice.test/v1/chat/completions",
        "wss://voice.test/?key=private-voice-fixture",
        "wss://voice.test#foo",
        "file:///private",
        "ws://127.0.0.1:0",
    ):
        with pytest.raises(ValueError):
            DuplexConnection(**dict(CONFIG, base_url=invalid))
    monkeypatch.setenv("DATAAGENT_DUPLEX_URL", "wss://voice.test/v1")
    monkeypatch.setenv("DATAAGENT_DUPLEX_MODEL", "tiny")
    monkeypatch.setenv("DATAAGENT_DUPLEX_KEY", "voice-only")
    settings = DuplexSettings(tmp_path)
    assert settings.active().api_key == "voice-only" and settings.state()["env_key"]
    assert "voice-only" not in json.dumps(settings.state())
    settings.save(DuplexDraft(**CONFIG))
    assert DuplexSettings(tmp_path).state()["needs_key"]
    with pytest.raises(ValueError):
        DuplexSettings(tmp_path).active()
