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


def test_preview_uses_real_routing_without_credentials_or_persistence(tmp_path):
    with TestClient(create_app(tmp_path, TOKEN), base_url=URL) as c:
        preview = ENDPOINT + "/preview"
        assert c.post(preview, json={}).status_code == 401
        assert c.post("/api/auth", json={"token": TOKEN}).is_success
        before = c.get(ENDPOINT).json()
        for protocol, base, target in (
            ("openai", "https://a.test/tools/v1", "wss://a.test/tools/v1/realtime?model=a%2Fb"),
            ("openai", "wss://a.test/speech", "wss://a.test/speech?model=a%2Fb"),
            ("o5-realtime", "https://o5.test/", "wss://o5.test/agentcpm?mode=audio"),
            ("o5-realtime", "https://o5.test/v2/rt", "wss://o5.test/v2/rt?mode=audio"),
            ("o5-realtime", "wss://s.test/rt?mode=audio", "wss://s.test/rt?mode=audio"),
            ("agentcpm-o5", "http://127.0.0.1:8045", "ws://127.0.0.1:8045/agentcpm"),
            ("minicpm-legacy", "https://a.test", "wss://a.test/ws/duplex/{session_id}"),
            ("vllm", "https://a.test/v1", "wss://a.test/v1/realtime?duplex=1"),
        ):
            req = {"base_url": base, "protocol": protocol, "model": "a/b"}
            r = c.post(preview, json=req)
            assert r.is_success, r.text
            assert r.json() == {"endpoint": target}
        for body in (dict(req, api_key="hidden"), dict(req, base_url="wss://a.test?key=hidden")):
            res = c.post(preview, json=body)
            assert res.status_code == 422 and "hidden" not in res.text
        assert c.get(ENDPOINT).json() == before
        assert not (tmp_path / "duplex.json").exists()


def test_replacing_model_or_endpoint_never_transfers_the_key_to_another_service(tmp_path):
    from dataagent_standard.duplex_settings import DuplexConnection, DuplexDraft, DuplexSettings

    store = DuplexSettings(tmp_path)
    base = "wss://gateway.test/speech"
    cfg = dict(CONFIG, base_url=base + "?model=test-audio", remember=True)
    state = store.save(DuplexDraft(**cfg))
    assert state["base_url"] == base
    replacement = DuplexDraft(protocol="openai", base_url=base, model="new", reuse_key=True)
    assert store.resolve(replacement).endpoint() == base + "?model=new"
    assert store.resolve(replacement).api_key == CONFIG["api_key"]
    for change in [{"protocol": "o5-realtime"}, {"base_url": "https://new.test"}]:
        with pytest.raises(ValueError):
            store.resolve(replacement.model_copy(update=change))
    custom = {
        "protocol": "o5-realtime",
        "base_url": base,
        "model": "profile-02",
        "use_model_profile": True,
    }
    state = store.save(DuplexDraft(**custom))
    assert state["use_model_profile"] and not state["has_key"]
    assert DuplexSettings(tmp_path).active().use_model_profile
    assert CONFIG["api_key"] not in (tmp_path / "duplex.json").read_text()
    assert state["host"] == "gateway.test"
    for change in (
        {"protocol": "openai"},
        {"base_url": "http://example.org"},
        {"base_url": "wss://example.org?model=profile-02"},
        {"base_url": "wss://example.org/v1/chat/completions"},
        {"share_summary": True},
        {"voice": "secret"},
    ):
        with pytest.raises(ValueError):
            DuplexConnection(**dict(custom, **change))
    with pytest.raises(ValueError):
        DuplexConnection(**custom).endpoint(video=True)
