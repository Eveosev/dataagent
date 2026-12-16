"""Authenticated, workspace-scoped connection settings. No external provider is used."""

import json
import stat
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from dataagent_standard.webapp import create_app

TOKEN = "unit-test-only_" * 4
PATH = "/api/settings/model"
KEY = "test-key-never-return"
FORM = {"base_url": "https://example.invalid/v1/chat/completions/", "model": "local-test"}
URL = "http://127.0.0.1:8765"


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    for name in (
        "DATAAGENT_MODEL",
        "DATAAGENT_MODEL_URL",
        "DATAAGENT_MODEL_KEY",
        "DATAAGENT_MODEL_REASONING_EFFORT",
    ):
        monkeypatch.delenv(name, raising=False)


@contextmanager
def workspace(home):
    with TestClient(create_app(home, TOKEN, demo=False), base_url=URL) as client:
        assert client.get(PATH).status_code == 401
        assert client.post(PATH, json=FORM).status_code == 401
        assert client.post("/api/auth", json={"token": TOKEN}).is_success
        yield client


def test_private_save_reuse_and_clear(tmp_path):
    with workspace(tmp_path) as client:
        assert not client.get(PATH).json()["ready"]
        payload = {**FORM, "api_key": KEY, "remember": True}
        saved = client.post(PATH, json=payload)
        assert saved.is_success and saved.json()["has_key"] and saved.json()["remember"]
        assert saved.json()["base_url"] == "https://example.invalid/v1"
        assert stat.S_IMODE((tmp_path / "model.json").stat().st_mode) == 0o600
        for reply in (saved, client.get(PATH), client.get("/api/workspace")):
            assert KEY not in reply.text
        assert KEY not in (tmp_path / "library.sqlite").read_text(errors="ignore")
    with workspace(tmp_path) as client:
        info = client.get(PATH).json()
        assert info["ready"] and info["has_key"]
        reuse = {**FORM, "reuse_key": True, "remember": True, "model": "other"}
        for path in (PATH, PATH + "/test"):
            bad = client.post(path, json={**reuse, "base_url": "https://elsewhere.invalid/v1"})
            assert bad.status_code == 422 and KEY not in bad.text
        assert client.post(PATH, json=reuse).json()["has_key"]
        assert client.get(PATH).json()["model"] == "other"
        assert not client.post(PATH + "/clear", json={}).json()["ready"]
        assert not (tmp_path / "model.json").exists()
        assert not client.get("/api/workspace").json()["platform"]["model"]


def test_session_key_and_keyless_endpoint(tmp_path):
    with workspace(tmp_path) as client:
        result = client.post(PATH, json={**FORM, "api_key": KEY}).json()
        assert result["ready"] and not result["remember"]
        assert KEY not in (tmp_path / "model.json").read_text()
    with workspace(tmp_path) as client:
        state = client.get(PATH).json()
        assert state["needs_key"] and not state["ready"] and not state["has_key"]
        assert client.post(PATH, json={**FORM, "reuse_key": True}).status_code == 422
        local = {**FORM, "base_url": "http://[::1]:11434/v1/"}
        assert client.post(PATH, json=local).json()["ready"]
    with workspace(tmp_path) as client:
        assert client.get(PATH).json()["ready"]


def test_validate_and_do_not_reflect_secrets(tmp_path):
    with workspace(tmp_path) as client:
        for url in (
            "http://external.invalid",
            "file:///etc/hosts",
            "https://a:b@host/",
            "https://localhost/?key=" + KEY,
            "https://host/#" + KEY,
            "http://localhost:99999",
            "https://missing:port",
            "https://",
            "http://localhost\\@host",
            "http://[::1]bad",
            "https://host/a\nb",
        ):
            reply = client.post(PATH, json={**FORM, "api_key": KEY, "base_url": url})
            assert reply.status_code == 422 and KEY not in reply.text, url
        response = client.post(PATH, json={**FORM, "api_key": KEY + "\r\n"})
        assert response.status_code == 422 and KEY not in response.text
        assert not client.get(PATH).json()["ready"]
        assert not (tmp_path / "model.json").exists()


def test_env_fallback_and_probe(tmp_path, monkeypatch):
    monkeypatch.setenv("DATAAGENT_MODEL_URL", FORM["base_url"])
    monkeypatch.setenv("DATAAGENT_MODEL", FORM["model"])
    monkeypatch.setenv("DATAAGENT_MODEL_KEY", KEY)
    calls = []

    def reply(*args, **kwargs):
        from subprocess import CompletedProcess

        calls.append(kwargs)
        return CompletedProcess([], 0, "OK", "")

    with workspace(tmp_path) as client:
        monkeypatch.setattr("dataagent_standard.planner.subprocess.run", reply)
        env = client.get(PATH).json()
        assert env["source"] == "environment" and env["has_key"]
        result = client.post(PATH + "/test", json={**FORM, "reuse_key": True})
        assert result.is_success and KEY not in result.text
        assert len(calls) == 1 and calls[0]["env"]["DATAAGENT_MODEL_KEY"] == KEY
        assert KEY not in calls[0]["input"] and "columns" not in calls[0]["input"]
        assert client.get(PATH).json() == env and not (tmp_path / "model.json").exists()
        assert (
            client.post(PATH, json={**FORM, "remember": True, "reuse_key": True}).status_code == 422
        )
        assert client.post(PATH, json=FORM).json()["source"] == "workspace"
        assert KEY not in json.dumps(json.loads((tmp_path / "model.json").read_text()))
        assert client.post(PATH + "/clear", json={}).json()["source"] == "environment"


def test_environment_key_is_never_copied_to_disk(tmp_path, monkeypatch):
    monkeypatch.setenv("DATAAGENT_MODEL_URL", FORM["base_url"])
    monkeypatch.setenv("DATAAGENT_MODEL", FORM["model"])
    monkeypatch.setenv("DATAAGENT_MODEL_KEY", KEY)
    reuse = {**FORM, "reuse_key": True}
    with workspace(tmp_path) as client:
        original = client.get(PATH).json()["revision"]
        assert client.post(PATH, json=reuse).json()["env_key"]
        assert client.post(PATH + "/clear", json={"revision": original}).status_code == 422
        assert client.post(PATH, json={**reuse, "remember": True}).status_code == 422
        assert KEY not in (tmp_path / "model.json").read_text()
    with workspace(tmp_path) as client:
        assert client.get(PATH).json()["env_key"]
    monkeypatch.setenv("DATAAGENT_MODEL_URL", "https://other.invalid/v1")
    with workspace(tmp_path) as client:
        state = client.get(PATH).json()
        assert state["needs_key"] and not state["ready"] and not state["has_key"]


@pytest.mark.parametrize(
    ("error", "effort", "hint"),
    [
        ("HTTP 401", "", "API Key"),
        ("HTTP 400：上游错误响应内容已隐藏", "high", "模型默认"),
        ("HTTP 422：上游错误响应内容已隐藏", "", "请求参数"),
        ("HTTP 400：reasoning_effort", "low", "Thinking Effort"),
        ("限流 429：上游错误响应内容已隐藏", "low", "限流"),
    ],
)
def test_probe_redacts_provider_error_and_preserves_settings(
    tmp_path, monkeypatch, error, effort, hint
):
    import subprocess

    def denied(*args, **kwargs):
        raise subprocess.CalledProcessError(1, "cpmrt", stderr=error + " " + KEY)

    with workspace(tmp_path) as client:
        previous = client.post(PATH, json=FORM).json()
        monkeypatch.setattr("dataagent_standard.planner.subprocess.run", denied)
        result = client.post(
            PATH + "/test", json={**FORM, "api_key": KEY, "reasoning_effort": effort}
        )
        assert result.status_code == 422 and hint in result.text and KEY not in result.text
        assert previous == client.get(PATH).json()


def test_openai_effort_is_optional_private_and_persistent(tmp_path):
    with workspace(tmp_path) as client:
        assert client.get(PATH).json()["reasoning_effort"] == ""
        for value in ("", "none", "minimal", "low", "medium", "high", "xhigh", "max"):
            r = client.post(PATH, json={**FORM, "api_key": KEY, "reasoning_effort": value})
            assert r.is_success and r.json()["reasoning_effort"] == value
            assert KEY not in r.text + (tmp_path / "model.json").read_text()
        saved = client.get(PATH).json()
        assert client.get("/api/settings/duplex").json()["reasoning_effort"] == ""
        for bad in ("auto-maybe", "HIGH", True, ["low"]):
            r = client.post(PATH, json={**FORM, "api_key": KEY, "reasoning_effort": bad})
            assert r.status_code == 422 and KEY not in r.text
        assert client.get(PATH).json() == saved
    with workspace(tmp_path) as client:
        restored = client.get(PATH).json()
        assert restored["needs_key"] and restored["reasoning_effort"] == "max"
        assert client.post(PATH, json=FORM).json()["reasoning_effort"] == ""


def test_model_url_preview_uses_provider_path_and_never_saves(tmp_path):
    with workspace(tmp_path) as client:
        previous = client.get(PATH).json()
        for url, expected in (
            ("https://api.openai.com", "https://api.openai.com/v1/chat/completions"),
            (FORM["base_url"], "https://example.invalid/v1/chat/completions"),
            ("https://mock.test/prefix", "https://mock.test/prefix/chat/completions"),
        ):
            r = client.post(PATH + "/preview", json={"base_url": url})
            assert r.is_success and r.json() == {"endpoint": expected}
        assert client.post(PATH + "/preview", json={**FORM, "api_key": KEY}).status_code == 422
        for url in ("https://mock.test/v1/realtime", "https://x.test/v1?api_key=" + KEY):
            r = client.post(PATH + "/preview", json={"base_url": url})
            assert r.status_code == 422 and KEY not in r.text
        assert client.get(PATH).json() == previous
        assert not (tmp_path / "model.json").exists()
