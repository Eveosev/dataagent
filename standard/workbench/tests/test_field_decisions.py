"""Decisions must be bound to the user's question and an authorized, exact asset version."""

import base64

import pytest
from test_api import accept, post, stage, state

from workbench.server import discovery

DATA = """流量计,设备编号,采集时间,读数 (m³)
A,D8,2026-01-04 08:00,9.30
A,D8,2026-01-04 08:15,9.88
A,D8,2026-01-04 08:30,10.09"""


def book(c, **kw):
    base = "/api/" + state(c)["id"] + "/"
    key = accept(c, base, stage(c, base, "抄表.log", DATA, **kw))
    tid = post(c, base + "tasks")["id"]
    return base, key, tid


def ask(c, base, task, text, **kw):
    turn = post(c, base + "ask", {"task": task, "question": text, **kw})["id"]
    return next(t for t in state(c)["turns"] if t["id"] == turn)["answer"]


def test_real_file_decision_reopens_across_tasks_and_is_versioned(client):
    c = client
    base, key, tid = book(c)
    raw = ask(c, base, tid, "@抄表 查看前 2 行原始记录。")
    assert raw["kind"] == "sample" and raw["table"]["r"][-1][-1] == "9.88"
    assert not state(c)["assets"][0].get("readingRules")
    assert ask(c, base, tid, "计算 08:00 到 08:15 的用水量")["kind"] == "reading_question"
    first = state(c)["turns"][-1]["id"]
    r = ask(c, base, tid, "这是累计读数。", reply_to=first)
    assert r["kind"] == "reading" and r["basis"] == "confirmed" and r["value"] == "0.58"
    assert (
        c.post(
            base + "ask", json={"task": tid, "question": "时段用量", "reply_to": first}
        ).status_code
        == 409
    )
    fresh = post(c, base + "tasks")["id"]
    r = ask(c, base, fresh, "@抄表 计算第二个时段的用水量")
    assert r["basis"] == "project" and r["value"] == "0.21"
    column = "读数 (m³)"
    assert state(c)["assets"][0]["readingRules"] == {column: "counter"}
    change = base + "reading-rule/" + key
    payload = {"version": 1, "field": column, "method": "period", "expected": "counter"}
    post(c, change, payload)
    assert c.post(change, json=payload).status_code == 409
    r = ask(c, base, fresh, "@抄表 计算第二个时段的用水量")
    assert r["value"] == "10.09"
    assert state(c)["turns"][2]["answer"]["value"] == "0.58"
    updated = stage(c, base, "抄表.log", DATA.replace("9.30", "9.31"))
    post(
        c,
        base + "import",
        [{"token": updated["token"], "mode": "replace", "expected": updated["match"]}],
    )
    assert not state(c)["assets"][0].get("readingRules")
    assert c.post(change, json={**payload, "expected": "period", "method": None}).status_code == 409
    assert ask(c, base, tid, "@抄表 计算用水量")["kind"] == "reading_question"
    assert ask(c, base, tid, "先不算")["kind"] == "reading_skipped"
    assert not state(c)["assets"][0].get("readingRules")


def test_follow_up_after_a_whole_table_calculation(client):
    base, _, tid = book(client)
    assert ask(client, base, tid, "@抄表 有多少条记录")["kind"] == "analysis"
    assert ask(client, base, tid, "查看前两条记录")["kind"] == "sample"
    assert ask(client, base, tid, "有多少条记录")["kind"] == "analysis"
    assert ask(client, base, tid, "计算用水量")["kind"] == "reading_question"


def test_parallel_questions_do_not_overwrite_or_leak(client):
    c = client
    base, key, tid = book(c)
    other = post(c, base + "tasks")["id"]
    for task in (tid, other):
        assert ask(c, base, task, "@抄表 计算用水量")["kind"] == "reading_question"
    first, second = [t["id"] for t in state(c)["turns"]]
    q = {"task": other, "question": "时段用量", "reply_to": first}
    assert c.post(base + "ask", json=q).status_code == 409
    assert ask(c, base, tid, "累计读数")["basis"] == "confirmed"
    assert c.post(base + "ask", json={**q, "reply_to": second}).status_code == 409
    assert ask(c, base, other, "累计读数", reply_to=second)["basis"] == "project"
    post(
        c,
        base + "reading-rule/" + key,
        {"version": 1, "field": "读数 (m³)", "expected": "counter", "method": None},
    )
    assert ask(c, base, tid, "@抄表 计算用水量")["kind"] == "reading_question"
    assert ask(c, base, tid, "累计读数还是时段用量？")["kind"] != "reading"
    assert not state(c)["assets"][0].get("readingRules")
    post(c, "/api/projects", {"name": "隔离项目"})
    elsewhere, key2, tid2 = book(c)
    assert key2 != key
    assert ask(c, elsewhere, tid2, "@抄表 计算用水量")["kind"] == "reading_question"
    assert (
        c.post(
            elsewhere + "reading-rule/" + key,
            json={"version": 1, "field": "读数 (m³)", "expected": "counter", "method": None},
        ).status_code
        == 403
    )


@pytest.mark.skipif(not discovery.VERSION, reason="FDE Harness unavailable")
def test_revoked_decisions_and_samples_are_masked(client):
    c = client
    base, key, tid = book(c, origin="fde", fields=["采集时间", "读数 (m³)"])
    assert ask(c, base, tid, "@抄表 预览原始记录")["table"]["h"] == ["采集时间", "读数 (m³)"]
    assert ask(c, base, tid, "@抄表 计算用水量")["kind"] == "reading_question"
    assert ask(c, base, tid, "累计读数")["value"] == "0.79"
    post(c, base + "revoke/" + key)
    d = state(c)
    assert "readingRules" not in d["assets"][0] and all(
        t["answer"]["kind"] == "blocked" for t in d["turns"]
    )
    assert "9.88" not in str(d)


def test_local_retry_uses_reported_format_and_never_calls_model(client, monkeypatch):
    from workbench.server import adaptive

    monkeypatch.setattr(adaptive, "chat", lambda *args, **kwargs: pytest.fail("local only"))
    c = client
    url = "/api/" + state(c)["id"] + "/prepare"
    data = {"name": "raw.json", "data": base64.b64encode("第一行\n第二行".encode()).decode()}
    assert not post(c, url, data)["items"]
    result = post(c, url, {**data, "localHint": "按换行读取"})
    assert result["items"][0]["count"] == 2 and result["items"][0]["type"] == "doc"
    assert not result["reader"] and not state(c)["assets"]


def test_multiple_dates_resolve_only_for_calendar_grouping(client):
    c = client
    base = "/api/" + state(c)["id"] + "/"
    key = accept(
        c,
        base,
        stage(
            c,
            base,
            "工单.csv",
            "创建时间,完成时间,工时\n2026-04-30,2026-05-01,5\n2026-05-01,2026-05-02,8",
        ),
    )
    tid = post(c, base + "tasks")["id"]
    assert ask(c, base, tid, "@工单 工时合计")["total"]["v"] == 13
    assert not state(c)["assets"][0].get("dateField")
    r = ask(c, base, tid, "@工单 按月统计工时合计")
    assert r["kind"] == "date_question" and r["options"] == ["创建时间", "完成时间"]
    r = ask(c, base, tid, "按「完成时间」")
    assert r["dateBasis"]["basis"] == "confirmed"
    assert len(r["values"]) == 1 and r["values"][0]["v"] == 13
    task = post(c, base + "tasks")["id"]
    r = ask(c, base, task, "@工单 按月统计记录数")
    assert r["dateBasis"] == {"field": "完成时间", "basis": "project"}
    assert r["values"][0]["v"] == 2
    post(c, base + "date-rule/" + key, {"version": 1, "field": "创建时间", "expected": "完成时间"})
    r = ask(c, base, task, "@工单 按月统计记录数")
    assert len(r["values"]) == 2
    post(c, base + "date-rule/" + key, {"version": 1, "field": None, "expected": "创建时间"})
    assert ask(c, base, task, "@工单 按月统计记录数")["kind"] == "date_question"
