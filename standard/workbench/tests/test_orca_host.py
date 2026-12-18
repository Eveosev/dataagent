"""The Orca integration must never submit a message or require data to start a chat."""

import json
import re
import subprocess

import pytest
from fastapi.testclient import TestClient

from workbench.server import api, discovery, orca_host

ORIGIN = "http://127.0.0.1:47734"


@pytest.fixture
def hosted(store):
    project = store.home / "工程"
    project.mkdir()
    store.desktop = True
    with store.connect() as db:
        pid = store.session(db).pid
    session = orca_host.OrcaSession(pid, project, store.home, background=True)
    store.orca = session
    with TestClient(api.create_app(store, ORIGIN, "private-cookie"), base_url=ORIGIN) as client:
        assert client.get("/enter?key=private-cookie").status_code == 403
        url = session.entry(ORIGIN)
        root = client.get(url)
        assert root.status_code == 200
        assert not session.redeem(url.split("=")[1])
        client.headers.update(
            {
                "x-dataagent": re.search(r'name="dataagent" content="([^"]+)"', root.text)[1],
                "origin": ORIGIN,
            }
        )
        yield client, session


def test_empty_chat_is_native_no_prompt_no_data_task(hosted, monkeypatch):
    c, session = hosted
    calls = []

    def command(*args):
        calls.append(args)
        if args[:2] == ("agent", "installed"):
            return {
                "agents": [
                    {"id": "codex", "default": False},
                    {"id": "antigravity", "default": True},
                ]
            }
        return {"outcome": {"kind": "structured"}}

    monkeypatch.setattr(orca_host, "cli", command)
    base = f"/api/{session.pid}/"
    assert c.post("/api/projects", json={"name": "another"}).status_code == 403
    assert c.post("/api/other/orca-chat", json={}).status_code == 409
    assert c.post(base + "orca-chat", json={}, headers={"x-dataagent": "wrong"}).status_code == 403
    assert not calls
    assert c.post(base + "orca-chat", json={}).json() == {"surface": "structured"}
    assert calls[-1] == (
        "agent",
        "launch",
        "--agent",
        "antigravity",
        "--worktree",
        session.selector,
        "--surface",
        "chat",
    )
    state = c.get("/api/state").json()
    assert state["orca"] and state["assets"] == state["turns"] == []


def test_native_fde_binding_ignores_web_paths(hosted, monkeypatch, tmp_path):
    c, session = hosted
    root = tmp_path / "fde"
    root.mkdir()
    (root / "site.csv").write_text("站点,内部\n甲,private\n")
    discovery.change(
        root, "grant", {"path": "site.csv", "title": "站点", "purpose": "核对", "fields": ["站点"]}
    )
    discovery.invoke("source_register", root, {"path": "site.csv"})
    endpoint = f"/api/{session.pid}/choose-fde"
    monkeypatch.setattr(session, "choose_fde", lambda: None)
    assert c.post(endpoint, json={"location": str(root)}).json() is None
    assert not c.get("/api/state").json()["registry"]
    monkeypatch.setattr(session, "choose_fde", lambda: root)
    card = c.post(endpoint, json={}).json()[0]
    assert card["coverage"]["fields"] == ["站点"]
    assert c.get("/api/state").json()["registry"]


def test_generated_command_and_reference_isolation(tmp_path, host, upload):
    project = tmp_path / "team's 工程"
    project.mkdir()
    root = tmp_path / "Local"
    home = orca_host.workspace(project, root)
    assert orca_host.workspace(project, root) == home
    store = orca_host.Database(home, host)
    with store.connect(write=True) as db:
        p = store.session(db)
        key = upload(p, "energy.csv", "地区,读数\n甲,40\n")
        pid = p.pid
    orca_host.install_command(project, home, pid)
    invoke = subprocess.run([project / "dataagent", "catalog"], capture_output=True, check=True)
    assert json.loads(invoke.stdout)["assets"][0]["id"] == key
    other = tmp_path / "other"
    other.mkdir()
    marker = ".dataagent-project"
    (other / marker).write_text((project / marker).read_text())
    with pytest.raises(ValueError):
        orca_host.workspace(other, root)
    (project / "dataagent").write_text("user content")
    with pytest.raises(ValueError):
        orca_host.install_command(project, home, pid)
    assert (project / "dataagent").read_text() == "user content"


def test_native_mentions_only_link_authorized_assets(hosted):
    _, session = hosted
    local = {"id": "a3311", "version": 3, "name": "../工作表", "origin": "upload"}
    fde = {"id": "a2454", "version": 1, "origin": "fde", "name": "不公开的名称", "rows": ["secret"]}
    refs = session.references([local, fde, {**fde, "id": "a9999", "blocked": True}])
    assert set(refs) == {"a3311", "a2454"}
    assert "工作表" in refs["a3311"] and "不公开" not in refs["a2454"]
    path = session.folder / refs["a2454"]
    assert "[DataAgent a2454 v1]" in path.read_text() and "secret" not in path.read_text()
    path.write_text("manual changes")
    assert not session.references([fde])
    assert path.read_text() == "manual changes"


def test_reopen_skips_duplicate_chat_and_leaves_other_pages_alone(hosted, monkeypatch):
    _, session = hosted
    calls = []
    page = {"browserPageId": "page", "url": ORIGIN + "/"}

    def command(*args):
        calls.append(args)
        return {
            ("repo", "add"): {"repo": {"id": "registered"}},
            ("agent", "installed"): {"agents": [{"id": "claude", "default": True}]},
            ("agent", "launch"): {"outcome": {"kind": "structured"}},
            ("tab", "create"): page,
            ("tab", "list"): {"tabs": [page]},
        }.get(args[:2], {})

    monkeypatch.setattr(orca_host, "cli", command)
    session.show(ORIGIN)
    session.show(ORIGIN)
    session.show("http://127.0.0.1:47999")
    assert [c[:2] for c in calls].count(("agent", "launch")) == 1
    assert [c[:2] for c in calls].count(("tab", "create")) == 1
    assert calls[-1][:3] == ("goto", "--page", "page")
    assert "key=" not in (session.home / "browser.json").read_text()
    page["url"] = "https://example.com"
    session.show(ORIGIN)
    assert calls[-1][:2] == ("tab", "create")
