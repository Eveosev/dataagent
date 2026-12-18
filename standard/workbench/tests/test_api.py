"""Loopback transport, upload transactions, FDE receipts and access boundaries."""

import base64
import re
import secrets

import pytest
from fastapi.testclient import TestClient

from workbench.server import api, discovery, service

ORIGIN = "http://127.0.0.1:48100"


def state(c):
    r = c.get("/api/state")
    assert r.status_code == 200, r.text[:180]
    return r.json()


def post(c, path, data=None):
    r = c.post(path, json=data if data is not None else {})
    assert r.status_code == 200, r.text[:140]
    return r.json()


def stage(c, base, name, txt, **opts):
    return post(
        c, base + "stage", {"name": name, "data": base64.b64encode(txt.encode()).decode(), **opts}
    )[0]


def accept(c, base, stage):
    return post(c, base + "import", [{"token": stage["token"]}])[0]["id"]


def test_auth_and_transaction_isolation(client):
    c = client
    pid = state(c)["id"]
    base = f"/api/{pid}/"
    for headers in [
        {"origin": "https://invalid.local"},
        {"x-dataagent": "wrong"},
        {"sec-fetch-site": "cross-site"},
        {"host": "localhost"},
    ]:
        assert c.get("/api/state", headers=headers).status_code == 403
    a = stage(c, base, "数据.csv", "品类,数量\n=SUM(A1),9\n@x,3")
    assert not state(c)["assets"]
    first = post(c, base + "tasks")["id"]
    other = "/api/" + post(c, "/api/projects", {"name": "项目二"})["id"] + "/"
    assert c.post(other + "import", json=[{"token": a["token"]}]).status_code == 409
    assert (
        c.post(base + "import", json=[{"token": a["token"]}, {"token": "invalid"}]).status_code
        == 409
    )
    assert not c.get("/api/state", params={"project": pid}).json()["assets"]
    key = accept(c, base, a)
    assert c.get(other + "asset/" + key).status_code == 403
    assert c.post(other + "ask", json={"task": first, "question": "记录数"}).status_code == 404
    second = post(c, other + "tasks")["id"]
    assert (
        c.post(
            other + "ask", json={"task": second, "question": "数量合计", "ids": [key]}
        ).status_code
        == 403
    )
    assert c.post(
        other + "ask", json={"task": second, "question": f"⟪{key}⟫数量合计"}
    ).status_code in (400, 403)
    turn = post(c, base + "ask", {"task": first, "question": "@数据 数量合计"})["id"]
    assert c.get(other + "proof/" + turn).status_code == 404
    assert c.post(base + "import", json=[{"token": a["token"]}]).status_code == 409
    export = c.get(base + "proof/" + turn + "?export=true")
    assert export.status_code == 200
    assert "'=SUM" in export.text and "'@x" in export.text
    assert c.get(base + "proof/" + turn + "?limit=550").status_code == 400
    assert c.get(base + "proof/" + turn + "?offset=1&limit=1").json()["total"] == 2


@pytest.mark.skipif(not discovery.VERSION, reason="FDE Harness unavailable")
def test_fde_local_projects_only_retain_the_authorized_projection(client):
    c = client
    base = "/api/" + state(c)["id"] + "/"
    text = "站点,样本,风速,保密\n" + "\n".join(f"A,{i},{i % 8},HIDDEN-{i}" for i in range(112))
    a = stage(c, base, "风场.csv", text, origin="fde", fields=["站点", "样本", "风速"])
    assert a["headers"] == ["站点", "样本", "风速"] and a["count"] == 112
    assert "HIDDEN" not in str(a) and "保密" not in str(a)
    assert a["receipt"]["policy_digest"] and a["receipt"]["mode"] == "local"
    key = accept(c, base, a)
    tid = post(c, base + "tasks")["id"]
    q = {"task": tid, "question": "@风场 平均风速"}
    turn = post(c, base + "ask", q)["id"]
    job = post(c, base + "preview", q)["id"]
    report = post(c, base + "save/" + turn, {"name": "平均风速"})["id"]
    before = state(c)
    assert before["previews"][0]["id"] == job
    assert before["turns"][0]["answer"]["total"]["v"] == 3.5
    rows = c.get(base + "proof/" + turn).json()
    assert rows["total"] == 112 and "HIDDEN" not in str(rows)
    assert c.get(base + "asset/" + key + "?limit=200").json()["rows"][-1][-2:] == ["111", "7"]
    post(c, base + "revoke/" + key)
    after = state(c)
    assert all(a["blocked"] for a in after["assets"])
    assert after["turns"][0]["answer"]["kind"] == "blocked" and not after["previews"]
    assert c.get(base + "asset/" + key).status_code == 403
    assert c.get(base + "proof/" + turn).status_code == 403
    assert c.post(base + "adopt/" + job, json={}).status_code == 403
    assert c.post(base + "ask", json={**q, "question": "打开", "ids": [report]}).status_code == 403


@pytest.mark.skipif(not discovery.VERSION, reason="FDE Harness unavailable")
def test_pre_authorized_registry_binds_to_one_project(client, store, tmp_path):
    c = client
    root = (tmp_path / "source").resolve()
    root.mkdir()
    store.registry = root
    rule = {
        "path": "风向.csv",
        "title": "风向资料",
        "purpose": "测试读取范围",
        "fields": ["位置", "风向", "读数"],
    }
    (root / rule["path"]).write_text("位置,风向,读数,内部备注\nA,东,2,private\nB,北,3,private\n")
    discovery.change(root, "grant", rule)
    discovery.invoke("source_register", root, {"path": rule["path"]})
    base = "/api/" + state(c)["id"] + "/"
    card = post(c, base + "bind")[0]
    spec = {k: card[k] for k in ("source_id", "revision")}
    assert c.post(base + "read", json={**spec, "fields": ["内部备注"]}).status_code == 403
    preview = post(c, base + "read", {**spec, "fields": rule["fields"]})[0]
    key = accept(c, base, preview)
    tid = post(c, base + "tasks")["id"]
    turn = post(c, base + "ask", {"task": tid, "question": "@风向 读数合计"})["id"]
    assert state(c)["turns"][0]["answer"]["total"]["v"] == 5
    other = "/api/" + post(c, "/api/projects", {"name": "另一个"})["id"] + "/"
    assert c.post(other + "bind", json={}).status_code == 409
    assert c.post(other + "read", json=spec).status_code == 403
    discovery.change(root, "ungrant", {"path": rule["path"]})
    assert c.get(base + "asset/" + key).status_code == 403
    assert c.get(base + "proof/" + turn).status_code == 403


@pytest.mark.parametrize("index", range(len(service.sample_info())))
def test_examples_use_the_same_compute_path(client, index):
    pid = post(client, "/api/projects", {"example": index})["id"]
    d = state(client)
    assert d["id"] == pid and d["turns"] and d["assets"]
    assert all(t["answer"]["kind"] in ("analysis", "profile", "quotes") for t in d["turns"])
    assert post(client, "/api/projects", {"example": index})["id"] == pid


def test_unconfigured_model_never_executes(client):
    c = client
    base = "/api/" + state(c)["id"] + "/"
    accept(c, base, stage(c, base, "风速.csv", "位置,读数\nA,2\nB,3"))
    task = post(c, base + "tasks")["id"]
    post(c, base + "ask", {"task": task, "question": "@风速 读数合计", "model": True})
    r = state(c)["turns"][0]["answer"]
    assert r["kind"] == "clarify" and "模型" in r["summary"]


def test_preview_http_is_idempotent_and_cancellable(client):
    c = client
    base = "/api/" + state(c)["id"] + "/"
    accept(c, base, stage(c, base, "风速.csv", "位置,读数\nA,2\nB,3"))
    task = post(c, base + "tasks")["id"]
    q = {"task": task, "question": "@风速 读数合计"}
    job = post(c, base + "preview", q)["id"]
    assert not state(c)["turns"] and state(c)["previews"][0]["answer"]["total"]["v"] == 5
    assert post(c, base + "adopt/" + job) == post(c, base + "adopt/" + job)
    job = post(c, base + "preview", q)["id"]
    post(c, base + "cancel/" + job)
    assert not state(c)["previews"]
    assert c.post(base + "adopt/" + job, json={}).status_code in (404, 409)
    assert len(state(c)["turns"]) == 1


def test_live_follow_up_uses_latest_preview_but_not_another_task(client):
    c = client
    base = "/api/" + state(c)["id"] + "/"
    accept(c, base, stage(c, base, "光照.csv", "位置,光照\nA,20\nB,30"))
    accept(c, base, stage(c, base, "温湿度.csv", "位置,湿度\nA,54\nB,66"))
    task = post(c, base + "tasks")["id"]
    post(c, base + "ask", {"task": task, "question": "@光照 平均光照"})
    post(c, base + "preview", {"task": task, "question": "@温湿度 平均湿度"})
    job = post(c, base + "preview", {"task": task, "question": "改成合计"})["id"]
    r = state(c)["previews"][0]
    assert r["id"] == job and r["answer"]["total"]["v"] == 120
    post(c, base + "cancel/" + job)
    post(c, base + "ask", {"task": task, "question": "改成合计"})
    assert state(c)["turns"][-1]["answer"]["total"]["v"] == 50


@pytest.mark.skipif(not discovery.VERSION, reason="FDE Harness unavailable")
def test_desktop_selected_directory_cannot_be_reused_by_another_project(store, tmp_path):
    import hmac

    from workbench.server.store import Database

    secret = secrets.token_urlsafe(32)
    store.desktop = True
    root = (tmp_path / "authorized").resolve()
    root.mkdir()
    rule = {"path": "测试.csv", "purpose": "只读探查", "title": "测试", "fields": ["分组", "读数"]}
    (root / rule["path"]).write_text("分组,读数,私有字段\nA,120,hidden\n")
    discovery.change(root, "grant", rule)
    discovery.invoke("source_register", root, {"path": rule["path"]})
    with TestClient(api.create_app(store, ORIGIN, secret), base_url=ORIGIN) as c:
        page = c.get("/enter", params={"key": secret})
        c.headers.update(
            {
                "x-dataagent": re.search(r'name="dataagent" content="([^"]+)"', page.text)[1],
                "origin": ORIGIN,
            }
        )
        pid = state(c)["id"]
        base = "/api/" + pid + "/"
        signature = hmac.digest(secret.encode(), (pid + "\0" + str(root)).encode(), "sha256").hex()
        ticket = {"location": str(root), "signature": signature}
        other = "/api/" + post(c, "/api/projects", {"name": "独立项目"})["id"] + "/"
        assert c.post(other + "bind", json=ticket).status_code == 403
        assert c.post(base + "bind", json={**ticket, "location": str(tmp_path)}).status_code == 403
        card = post(c, base + "bind", ticket)[0]
        assert "私有字段" not in str(card)
        a = post(c, base + "read", {k: card[k] for k in ("source_id", "revision")})[0]
        key = accept(c, base, a)
        # Reopen without any command-line directory. Only the desktop may use the saved root.
        for desktop in (True, False):
            second = Database(store.home, store.host, desktop=desktop)
            with second.connect() as db:
                p = second.session(db, pid)
                assert bool(p.assets[key].get("blocked")) is not desktop
        assert c.get(base + "asset/" + key).status_code == 200
        post(c, base + "disconnect")
        assert c.get(base + "asset/" + key).status_code == 403
        assert post(c, base + "bind", ticket)
        assert c.get(base + "asset/" + key).status_code == 200


def test_model_response_is_validated_and_never_executed_before_review(client, monkeypatch):
    from workbench.server import intent

    calls = []
    c = client
    base = "/api/" + state(c)["id"] + "/"
    post(c, "/api/settings/model", {"model": "test-only", "base_url": "http://127.0.0.1:1"})
    key = accept(
        c, base, stage(c, base, "音色.csv", "位置,响度,内部编码\nA,2,private123\nB,5,private123")
    )
    tid = post(c, base + "tasks")["id"]
    args = {"task": tid, "question": "@音色 计算各位置的总响度", "model": True}

    def complete(_conn, prompt):
        calls.append(prompt)
        return '{"op":"sum","field":"响度","group":"位置"}'

    monkeypatch.setattr(intent, "complete", complete)
    post(c, base + "ask", args)
    r = state(c)["turns"][-1]["answer"]
    assert len(calls) == 1 and "private123" not in calls[0]
    assert r["kind"] == "proposal" and "total" not in r and r["ids"] == [key]
    post(c, base + "ask", {**args, "ids": [key], "model": False, "plan": r["plan"]})
    assert state(c)["turns"][-1]["answer"]["total"]["v"] == 7
    monkeypatch.setattr(intent, "complete", lambda *_: '{"query":"SELECT * FROM t","op":"count"}')
    post(c, base + "ask", args)
    assert state(c)["turns"][-1]["answer"]["kind"] == "clarify"


def test_loopback_responses_planner_shares_no_raw_rows_and_needs_confirmation(client):
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    seen = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            seen.append(
                (self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            )
            result = {
                "status": "completed",
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [
                            {
                                "type": "output_text",
                                "text": '{"op":"avg","field":"功率","group":"设备"}',
                            }
                        ],
                    }
                ],
            }
            data = json.dumps(result).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    c = client
    base = "/api/" + state(c)["id"] + "/"
    key = accept(
        c, base, stage(c, base, "采集.csv", "设备,功率,记录人\nR,5,secret-cell\nR,20,test-cell")
    )
    tid = post(c, base + "tasks")["id"]
    args = {"task": tid, "question": "@采集 各设备的功率均值", "model": True}
    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            endpoint = f"http://127.0.0.1:{server.server_port}/v1/responses"
            post(c, "/api/settings/model", {"model": "isolated-test", "base_url": endpoint})
            post(c, base + "ask", args)
        finally:
            server.shutdown()
            worker.join(3)
    assert len(seen) == 1
    path, body = seen[0]
    assert path == "/v1/responses" and not body["store"] and body["model"] == "isolated-test"
    assert "secret-cell" not in str(body) and "test-cell" not in str(body)
    assert "功率" in str(body["input"])
    proposal = state(c)["turns"][-1]["answer"]
    assert proposal["kind"] == "proposal" and "values" not in proposal
    post(c, base + "ask", {**args, "model": False, "plan": proposal["plan"], "ids": [key]})
    assert state(c)["turns"][-1]["answer"]["total"]["v"] == 12.5


def test_focus_is_limited_to_a_real_group_in_the_active_task(client):
    c = client
    base = "/api/" + state(c)["id"] + "/"
    key = accept(
        c,
        base,
        stage(
            c,
            base,
            "测试窗.csv",
            "批次,时间,故障数\nA,2024-02-29,7\nB,2024-03-31,17\nA,2024-04-01,27\n,2024-04-05,30",
        ),
    )
    tid = post(c, base + "tasks")["id"]
    other = post(c, base + "tasks")["id"]
    turn = post(c, base + "ask", {"task": tid, "question": "@测试窗 按季度故障数合计"})["id"]
    focus = {"turn": turn, "grouped": True, "group": "2024-Q1"}
    msg = {"task": tid, "question": "这一组有多少条记录？", "focus": focus}
    for invalid in [
        {"task": other},
        {"focus": dict(focus, group="2023-Q1")},
        {"focus": dict(focus, grouped=False)},
    ]:
        assert c.post(base + "ask", json={**msg, **invalid}).status_code == 409
    post(c, base + "ask", msg)
    picked = state(c)["turns"][-1]["answer"]
    assert picked["total"]["v"] == 2 and not picked["plan"]["group"]
    assert [x["value"] for x in picked["plan"]["filters"]] == ["2024-01-01", "2024-03-31"]
    post(c, base + "ask", dict(msg, question="这一组取消筛选，记录数"))
    assert state(c)["turns"][-1]["answer"]["kind"] == "clarify"
    post(c, base + "ask", dict(msg, question="这一组平均故障数"))
    assert state(c)["turns"][-1]["answer"]["total"]["v"] == 12
    post(c, base + "ask", dict(msg, task=other, question="@测试窗 记录数"))
    assert state(c)["turns"][-1]["answer"]["total"]["v"] == 4
    job = post(c, base + "preview", {"task": tid, "question": "@测试窗 按批次故障数合计"})["id"]
    post(
        c,
        base + "preview",
        {
            **msg,
            "question": "这组平均故障数",
            "focus": {"turn": job, "preview": True, "grouped": True, "group": None},
        },
    )
    r = state(c)["previews"][0]["answer"]
    assert r["plan"]["filters"][0]["cmp"] == "empty" and r["total"]["v"] == 30
    assert r["used"] == [key]
