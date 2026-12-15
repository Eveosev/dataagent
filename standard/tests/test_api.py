import json
from io import BytesIO
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from dataagent_standard.webapp import create_app

URL = "http://127.0.0.1:8765"
TOKEN = "local-test-token-" + "1" * 35


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path, TOKEN, demo=False)
    with TestClient(app, base_url=URL) as c:
        assert c.post("/api/auth", json={"token": TOKEN}).is_success
        yield c


def upload(client, data="team,amount\nx,21\ny,42\nx,8\n", suffix="", name="t.csv"):
    reply = client.post("/api/sources?name=" + name + suffix, content=data.encode())
    assert reply.status_code == 200, reply.text[:160]
    return "/api/sources/" + reply.json()["id"]


def analyze(client, source, plan, question="Sum", **extra):
    reply = client.post(source + "/run", json=dict(question=question, plan=plan, **extra))
    assert reply.status_code == 200, reply.text[:160]
    return "/api/runs/" + reply.json()["id"]


def test_auth_cross_origin_and_limits(tmp_path):
    with TestClient(create_app(tmp_path, TOKEN, demo=False), base_url=URL) as c:
        assert c.get("/api/workspace").status_code == 401
        assert c.post("/api/auth", json={"token": "bad"}).status_code == 401
        assert (
            c.post(
                "/api/auth", json={"token": TOKEN}, headers={"origin": "https://unrelated.invalid"}
            ).status_code
            == 403
        )
        response = c.post("/api/auth", json={"token": TOKEN}, headers={"origin": URL})
        assert "httponly" in response.headers["set-cookie"].lower()
        assert c.get("/api/workspace").json()["sources"] == []
        assert c.get("/api/workspace", headers={"host": "elsewhere.invalid"}).status_code == 400
        assert c.get("/api/workspace", headers={"origin": "null"}).status_code == 403
        assert c.post("/api/sources?name=t.csv", content=b"x" * 8_388_609).status_code == 413
        assert c.post("/api/sources?name=../secret.csv", content=b"x\n1\n").status_code == 422
        assert c.get("/web/..%2Fmint.toml").status_code == 404


def test_revision_history_regression_and_scope(client):
    c = client
    s = upload(c)
    path = analyze(c, s, {"op": "sum", "field": "amount", "group": "team"})
    result = c.get(path).json()
    assert result["current"]["total"]["value"] == 71
    assert result["active_metric"] is None and "indices" not in result["current"]
    assert result["chart"]["points"][0]["label"] == "y"
    assert c.get(path + "/chart?kind=line").json()["chart"] == "line"
    assert c.get(path + "/evidence?limit=1&offset=2").json()["records"][0]["anchor"]["selector"][
        "keys"
    ] == {"row": 4}
    body = {"name": "费用", "unit": "元", "expected": 0, "note": "按小组汇总"}
    first = c.post(path + "/confirm", json=body)
    assert first.status_code == 200 and first.json()["version"] == 1
    assert c.post(path + "/confirm", json=body).status_code == 409
    proposal = c.post(s + "/propose", json={"question": "费用"}).json()
    assert proposal["plan"]["field"] == "amount" and not proposal["review"]
    assert c.post(s + "/evaluate", json={}).json()[0]["ok"]
    changed = analyze(c, s, {"op": "avg", "field": "amount"})
    assert c.post(changed + "/confirm", json={**body, "expected": 1}).json()["version"] == 2
    assert c.get(path).json()["active_metric"] is None
    assert c.get(changed).json()["active_metric"]["version"] == 2
    assert c.post(changed + "/pin", json={"pinned": True}).json()["pinned"]
    assert c.get("/api/workspace").json()["pinned"][0]["id"] == changed.split("/")[-1]
    previous = s.rsplit("/", 1)[1]
    refreshed = upload(c, "team,amount\nA,88\n", "&previous=" + previous)
    new = c.get(refreshed).json()
    assert (
        new["source"]["compatible"] and len(new["source"]["candidates"]) == 1 and not new["metrics"]
    )
    assert c.post(refreshed + "/propose", json={"question": "费用"}).json()["review"]
    invalid = c.post(
        refreshed + "/run",
        json={"question": "foreign", "parent": result["id"], "plan": {"op": "count"}},
    )
    assert invalid.status_code == 404
    drifted = upload(c, "team,cost\nA,88\n", "&previous=" + previous)
    assert not c.get(drifted).json()["source"]["compatible"]
    assert c.post(s + "/revoke", json={"name": "费用", "expected": 1}).status_code == 409
    assert c.post(s + "/revoke", json={"name": "费用", "expected": 2}).is_success
    assert [m["version"] for m in c.get(s).json()["versions"]] == [3, 2, 1]
    assert not c.get(changed).json()["active_metric"]


def test_exports_and_sql_boundary(client):
    c = client
    s = upload(c, "team,cost\n=2+2,13\n<script>,17\n")
    path = analyze(
        c, s, {"op": "sum", "field": "cost", "group": "team"}, "<script>alert(1)</script>"
    )
    assert "<script>" not in c.get(path + "/report.html").text
    assert "'=2+2" in c.get(path + "/report.csv").text
    with ZipFile(BytesIO(c.get(s + "/skills").content)) as z:
        assert z.testzip() is None
        kb = json.loads(z.read("source-knowledge/references/catalog.json"))
        assert all("examples" not in col for col in kb["columns"])
        assert "<script>" not in str(kb)
    for plan in [
        {"op": "count", "sql": "DELETE FROM data"},
        {"op": "count", "group": "unknown"},
        {"op": "sum", "field": "team"},
        {
            "op": "count",
            "period": "custom",
            "date": "team",
            "start": "2026-01-01",
            "end": "2025-12-31",
        },
    ]:
        assert c.post(s + "/run", json={"question": "test", "plan": plan}).status_code == 422
    empty = analyze(
        c, s, {"op": "avg", "field": "cost", "filters": [{"field": "team", "value": "absent"}]}
    )
    assert (
        c.post(empty + "/confirm", json={"name": "费用", "expected": 0, "note": "示例"}).status_code
        == 422
    )


def test_quoted_fields_and_anchors(client):
    s = upload(client, '[{"金额":1,"order/id":"001"}]', name="orders.json")
    context = client.get(s).json()
    assert [c["name"] for c in context["source"]["columns"]] == ["金额", "order/id"]
    path = analyze(client, s, {"op": "sum", "field": "金额", "group": "order/id"})
    assert client.get(path).json()["rows"][0]["label"] == "001"
    assert (
        client.get(path + "/evidence").json()["records"][0]["anchor"]["selector"]["pointer"]
        == "/0/金额"
    )


def test_model_draft_rejects_unknown_fields_and_requires_review(client, monkeypatch):
    from dataagent_standard import workspace
    from dataagent_standard.analysis import Plan

    s = upload(client)
    assert client.post(
        "/api/settings/model", json={"base_url": "https://test.invalid/v1", "model": "mock"}
    ).is_success
    monkeypatch.setattr(workspace, "model_plan", lambda *_: Plan(op="sum", field="cost"))
    answer = client.post(s + "/propose", json={"question": "总成本", "model": True}).json()
    assert answer["review"] and answer["method"] == "editor" and "不匹配" in answer["reason"]
    assert answer["plan"]["field"] != "cost"
    monkeypatch.setattr(workspace, "model_plan", lambda *_: Plan(op="sum", field="amount"))
    answer = client.post(s + "/propose", json={"question": "金额", "model": True}).json()
    assert answer["review"] and answer["method"] == "model"
    assert client.get(s).json()["history"] == []
