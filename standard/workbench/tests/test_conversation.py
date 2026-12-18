"""P0 product contract. Exercise two execution adapters against the same project history."""

import json
import re
import secrets
from contextlib import contextmanager

from fastapi.testclient import TestClient

from workbench.server import api, service
from workbench.server.runtime import LocalRuntime
from workbench.server.store import Database

ORIGIN = "http://127.0.0.1:48201"


class RecordingRuntime(LocalRuntime):
    name = "test-adapter"

    def __init__(self):
        self.requests = []
        self.tools = []

    def stream(self, run, messages, connection):
        self.requests.append((run, messages))
        yield "🌱"
        yield "继续"

    def dispatch(self, run, tool):
        self.tools.append((run, tool.name))
        super().dispatch(run, tool)


@contextmanager
def application(store, runtime):
    secret = secrets.token_urlsafe(24)
    app = api.create_app(store, ORIGIN, secret, runtime=runtime)
    with TestClient(app, base_url=ORIGIN) as client:
        page = client.get("/enter", params={"key": secret})
        csrf = re.search(r'name="dataagent" content="([^"]+)"', page.text)[1]
        client.headers.update({"origin": ORIGIN, "x-dataagent": csrf})
        yield client


def post(c, pid, task, q, request=None, **kw):
    response = c.post(
        f"/api/{pid}/conversation",
        json={"task": task, "question": q, "requestId": request or secrets.token_hex(12), **kw},
    )
    assert response.status_code == 200, response.text
    return [json.loads(line) for line in response.text.splitlines()]


def turns(c):
    return c.get("/api/state").json()["turns"]


def test_adapter_switch_preserves_product_ids_and_replays_receipts(store, upload):
    with store.connect(write=True) as db:
        p = store.session(db)
        pid, task = p.pid, p.new_task()
        key = upload(p, "监测.csv", "点位,温度\nPRIVATE,21\nB,25")
    route = f"/api/{pid}/conversation"
    runtime = RecordingRuntime()
    with application(store, runtime) as c:
        assert c.get("/api/state").json()["runtime"] == {"protocol": 1, "name": "test-adapter"}
        q = "Python 的 @property 是什么？"
        events = post(c, pid, task, q, "request01")
        assert [e["type"] for e in events] == ["start", "delta", "delta", "done"]
        assert [e["sequence"] for e in events[1:]] == [1, 2, 3]
        assert [e["from"] for e in events[1:3]] == [0, 2]
        assert post(c, pid, task, q, "request01")[0]["id"] == events[-1]["id"]
        assert (
            c.post(
                route, json={"task": task, "question": "不同", "requestId": "request01"}
            ).status_code
            == 409
        )
        assert len(runtime.requests) == 1
        run, history = runtime.requests[0]
        assert (run.project, run.task, run.request) == (pid, task, "request01")
        assert "PRIVATE" not in str(history) and "温度" not in str(history)
        assert turns(c)[0]["answer"]["summary"] == "🌱继续"
        query = f"⟪{key}⟫ 温度平均值"
        first = post(c, pid, task, query, "request02", versions={key: 1})[-1]
        assert first["type"] == "done" and len(runtime.tools) == 1
        assert post(c, pid, task, query, "request02", versions={key: 1})[0]["replay"]
        assert len(runtime.tools) == 1
        prior = turns(c)[-1]["answer"]
        assert prior["total"]["v"] == 23
    with application(Database(store.home, store.host), LocalRuntime()) as c:
        assert post(c, pid, task, query, versions={key: 1})[-1]["type"] == "done"
        assert turns(c)[-1]["answer"] == prior
    alt = RecordingRuntime()
    with application(Database(store.home, store.host), alt) as c:
        post(c, pid, task, "帮我构思一个科普标题")
        context = str(alt.requests[0][1])
        assert q in context and "🌱继续" in context and "温度" not in context
        assert all(t["task"] == task for t in turns(c))


def test_only_explicit_chat_references_send_names_and_columns(store, upload):
    with store.connect(write=True) as db:
        p = store.session(db)
        pid, task = p.pid, p.new_task()
        key = upload(p, "运力.csv", "站点,载重\nPRIVATE,21\nB,25")
        other = store.create_project(db, "隔离")
        alt = store.session(db, other)
        foreign, foreign_key = alt.new_task(), upload(alt, "隔离.csv", "空位\n2\n3")
        db.execute("UPDATE prefs SET value=? WHERE key='active'", (pid,))
    rt = RecordingRuntime()
    with application(store, rt) as c:
        path = f"/api/{pid}/conversation"
        body = {
            "task": task,
            "question": f"⟪{key}⟫ 建议如何分析",
            "mode": "chat",
            "requestId": "reference001",
        }
        for changes, status in [
            ({"task": foreign}, 404),
            ({"versions": {key: 9}}, 409),
            ({"question": f"⟪{foreign_key}⟫"}, 400),
        ]:
            assert c.post(path, json=body | changes).status_code == status
        assert not rt.requests
        assert c.post(path, json=body | {"versions": {key: 1}}).status_code == 200
        text = str(rt.requests[0][1])
        assert "站点" in text and "载重" in text and "PRIVATE" not in text and key not in text
        assert turns(c)[-1]["answer"]["versions"] == {key: 1}
        with store.connect(write=True) as db:
            db.execute("UPDATE assets SET revoked=1 WHERE id=?", (key,))
        blocked = turns(c)[0]
        assert blocked["answer"]["kind"] == "blocked"
        assert blocked["answer"]["requestId"] == "reference001" and not blocked["question"]
        post(c, pid, task, "请帮我写文案")
        assert "载重" not in str(rt.requests[-1][1])


def test_restart_retains_partial_reply_and_never_resubmits(store):
    with store.connect(write=True) as db:
        p = store.session(db)
        pid, task = p.pid, p.new_task()
        reply = {
            "kind": "chat",
            "status": "running",
            "requestId": "orphaned",
            "summary": "已收到的部分",
        }
        turn = service.append(p, task, "第一问", reply)
        db.execute(
            "INSERT INTO conversation_requests VALUES(?,?,?,?,?,?)",
            (pid, task, "orphaned", "previous", turn, "running"),
        )
    rt = RecordingRuntime()
    with application(Database(store.home, store.host), rt) as c:
        old = turns(c)[0]["answer"]
        assert old["status"] == "interrupted" and old["summary"] == "已收到的部分"
        assert not rt.requests
        post(c, pid, task, "新提问")
        assert "已收到的部分" not in str(rt.requests[0][1])


def test_dispatch_cannot_commit_an_invented_answer(store, upload):
    class RefusingRuntime(RecordingRuntime):
        def dispatch(self, run, tool):
            return "invented", {"kind": "analysis", "total": {"v": 77}}

    with store.connect(write=True) as db:
        p = store.session(db)
        task = p.new_task()
        upload(p, "工时.csv", "人数\n3\n4")
    with application(store, RefusingRuntime()) as c:
        event = post(c, p.pid, task, "@工时 人数合计")[-1]
        assert event["type"] == "error" and not turns(c)
        assert not c.post(f"/api/{p.pid}/conversation/{event['requestId']}/cancel", json={}).json()[
            "cancelled"
        ]
