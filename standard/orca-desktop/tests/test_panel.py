"""End-to-end access boundaries of the private Orca editor, using real data and ASGI."""

import re
import secrets
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "service"), str(ROOT.parent)]

from dataagent_standard.plugins import MintTools
from workbench.server import sources
from workbench.server.common import Problem
from workbench.server.project_tools import run

ORIGIN = "http://127.0.0.1:43219"


@pytest.fixture(scope="module")
def host():
    with MintTools() as tools:
        yield tools


def panel(tmp_path, host, name="质量核查"):
    from orca_panel import create_panel, open_project

    store = open_project(tmp_path, host, name)
    token = secrets.token_urlsafe(32)
    app = create_panel(store, ORIGIN, token, "host-only-signature-key")
    client = TestClient(app, base_url=ORIGIN)
    index = client.get("/")
    assert index.status_code == 200
    assert token not in index.text
    assert "frame-ancestors file:" in index.headers["content-security-policy"]
    csrf = re.search(r'name="dataagent" content="([^"]+)"', index.text)[1]
    client.headers.update(
        {"X-DataAgent": csrf, "Authorization": "Bearer " + token, "Origin": ORIGIN}
    )
    return store, client, token


def put(store, name, text, updating=False):
    with store.connect(write=True) as db:
        project = store.session(db)
        (asset,) = sources.parse(project.host, name, text.encode())
        args = {"mode": "replace", "expected": project.match(asset)} if updating else {}
        return project.store_snapshot(asset, **args)[0]


def test_sibling_projects_cannot_read_each_others_data_or_cross_after_rename(tmp_path, host):
    a, ca, _ = panel(tmp_path / "alpha", host)
    b, cb, _ = panel(tmp_path / "beta", host)
    asset = put(a, "采样.csv", "设备,数量\nA,7\nB,2")
    pid = a.orca.pid
    assert pid != b.orca.pid
    assert ca.get("/api/state").json()["assets"][0]["id"] == asset
    assert cb.get("/api/state").json()["assets"] == []
    assert cb.get("/api/state?project=" + pid).status_code >= 400
    assert cb.post("/api/projects", json={"name": "旁路切换"}).status_code == 403
    again, reopened, _ = panel(tmp_path / "alpha", host, "月度质检")
    state = reopened.get("/api/state").json()
    assert (state["id"], state["name"], state["orca"]) == (pid, "月度质检", True)
    assert [entry["id"] for entry in state["assets"]] == [asset]
    assert again.orca.pid == pid


def test_no_ambient_cookie_authority_or_reusable_login_link(tmp_path, host):
    store, c, key = panel(tmp_path, host)
    assert c.get("/api/state").status_code == 200
    assert c.get("/api/state", headers={"origin": "https://external.invalid"}).status_code == 403
    assert c.get("/api/state", headers={"host": "external.invalid"}).status_code == 403
    assert c.get("/api/state", headers={"X-DataAgent": "stale"}).status_code == 403
    assert c.get("/enter", params={"key": key}).status_code == 403
    assert not c.cookies
    bad = {"Authorization": "Bearer forged", "cookie": "da_43219=" + key}
    assert c.get("/api/state", headers=bad).status_code == 403
    del c.headers["Authorization"]
    assert c.get("/api/state").status_code == 403
    assert c.post(f"/api/{store.orca.pid}/tasks", json={}).status_code == 403
    with (
        pytest.raises(WebSocketDisconnect) as failed,
        c.websocket_connect(f"/api/{store.orca.pid}/live/t1/voice", subprotocols=["da.forged"]),
    ):
        pytest.fail("An unauthenticated client entered SkyLive")
    assert failed.value.code == 1008


def test_native_mention_never_exports_rows_or_silently_retargets_current_version(tmp_path, host):
    store, c, _ = panel(tmp_path, host)
    asset = put(store, "采样.csv", "设备,数量\n机密标签,7\nB,2")
    pid = store.orca.pid
    catalog = run(store, pid, ["catalog"])
    assert "机密标签" not in str(catalog)
    assert run(store, pid, ["analyze", asset, "1", "数量合计"])["answer"]["total"]["v"] == 9
    put(store, "采样.csv", "设备,数量\nC,11", True)
    with pytest.raises(Problem):
        run(store, pid, ["analyze", asset, "1", "数量合计"])
    assert not c.get("/api/state").json()["turns"]


def test_native_reference_is_actionable_scoped_and_contains_no_samples(tmp_path, host):
    import json
    import subprocess

    store, c, _ = panel(tmp_path, host)
    asset = put(store, "月度 采集.csv", "设备,数量\n内部标签,7\nB,2")
    refs = c.get("/api/desktop/references")
    assert refs.status_code == 200
    (ref,) = refs.json()
    assert ref["name"] == "月度 采集" and ref["version"] == 1 and ref["id"] == asset
    path = Path(ref["path"])
    assert path.is_relative_to(tmp_path.resolve()) and path.is_file()
    note = path.read_text()
    assert f"schema {asset} 1" in note and str(tmp_path / "tools" / "dataagent") in note
    assert "内部标签" not in note and "内部标签" not in refs.text
    tool = tmp_path / "tools" / "dataagent"
    checked = subprocess.run(
        [tool, "analyze", asset, "1", "数量合计"], capture_output=True, text=True, check=True
    )
    assert json.loads(checked.stdout)["answer"]["total"]["v"] == 9
    put(store, "月度 采集.csv", "设备,数量\nV,22", True)
    (updated,) = c.get("/api/desktop/references").json()
    assert updated["version"] == 2 and updated["path"] != ref["path"]
    assert (
        subprocess.run([tool, "schema", asset, "1"], capture_output=True, check=False).returncode
        != 0
    )
    assert f"schema {asset} 1" in path.read_text()


def test_binding_signature_authorizes_only_the_user_selected_fde_directory(tmp_path, host):
    import hmac

    store, c, key = panel(tmp_path / "state", host)
    chosen = tmp_path / "allowed"
    from workbench.server import discovery

    chosen.mkdir()
    rule = {
        "path": "监测.csv",
        "title": "测试探查",
        "purpose": "只探查读数",
        "fields": ["站点", "读数"],
    }
    (chosen / "监测.csv").write_text("站点,读数,密级\nA,3,内部\nB,8,内部\n")
    discovery.change(chosen, "grant", rule)
    discovery.invoke("source_register", chosen, {"path": rule["path"]})
    pid = store.orca.pid
    signature = hmac.digest(key.encode(), (pid + "\0" + str(chosen)).encode(), "sha256").hex()
    route = f"/api/{pid}/bind"
    bad = c.post(route, json={"location": str(chosen.parent), "signature": signature})
    assert bad.status_code == 403
    assert c.post(route, json={"location": str(chosen), "signature": signature}).status_code == 403
    signed = hmac.digest(
        b"host-only-signature-key", (pid + "\0" + str(chosen)).encode(), "sha256"
    ).hex()
    bound = c.post(route, json={"location": str(chosen), "signature": signed})
    assert bound.status_code == 200, bound.text
    (card,) = bound.json()
    data = {k: card[k] for k in ("source_id", "revision")}
    assert c.post(f"/api/{pid}/read", json={**data, "fields": ["密级"]}).status_code == 403
    (ready,) = c.post(f"/api/{pid}/read", json={**data, "fields": rule["fields"]}).json()
    assert c.post(f"/api/{pid}/import", json=[{"token": ready["token"]}]).status_code == 200
    (ref,) = c.get("/api/desktop/references").json()
    assert ref["origin"] == "fde" and "密级" not in Path(ref["path"]).read_text()
    assert run(store, pid, ["analyze", ref["id"], "1", "读数合计"])["answer"]["total"]["v"] == 11
    discovery.change(chosen, "ungrant", {"path": rule["path"]})
    assert c.get("/api/desktop/references").json() == []
    with pytest.raises(Problem):
        run(store, pid, ["schema", ref["id"], "1"])


def test_real_browser_can_negotiate_live_transport_without_ambient_cookies(tmp_path, host):
    store, c, key = panel(tmp_path, host)
    task = c.post(f"/api/{store.orca.pid}/tasks", json={}).json()["id"]
    protocol = "da." + key
    with c.websocket_connect(
        f"/api/{store.orca.pid}/live/{task}/voice",
        subprotocols=[protocol],
        headers={"origin": ORIGIN, "host": ORIGIN.split("//")[1]},
    ) as sock:
        assert sock.accepted_subprotocol == protocol
        sock.send_text("not a valid voice configuration")
        assert sock.receive_json()["type"] == "error"


def test_readonly_summary_checks_report_and_all_input_versions(tmp_path, host):
    store, c, _key = panel(tmp_path, host)
    pid = store.orca.pid
    table = put(store, "点检.csv", "设备,数量\n内部设备A,7\nB,2")
    tid = c.post(f"/api/{pid}/tasks", json={}).json()["id"]
    turn = c.post(
        f"/api/{pid}/ask",
        json={"task": tid, "ids": [table], "versions": {table: 1}, "question": "数量合计"},
    ).json()["id"]
    rid = c.post(f"/api/{pid}/save/{turn}", json={"name": "点检汇总"}).json()["id"]
    refs = c.get("/api/desktop/references").json()
    note = Path(next(r["path"] for r in refs if r["id"] == rid)).read_text()
    assert f"report {rid} 1" in note
    from orca_report import summary

    with store.connect() as db:
        p = store.session(db, pid)
        result = summary(p, rid, "1")
        assert result["answer"]["total"]["v"] == 9
        assert result["answer"]["versions"] == {table: 1}
        assert "内部设备A" not in str(result) and "proof" not in str(result)
        assert "内部设备A" not in note and "数量合计" not in note
        with pytest.raises(Problem):
            summary(p, rid, "2")
        with pytest.raises(Problem):
            summary(p, table, "1")
    put(store, "点检.csv", "设备,数量\nC,22", True)
    with store.connect() as db, pytest.raises(Problem):
        summary(store.session(db, pid), rid, "1")
