"""Workbook exploration must change the physical rows used by the query engine."""

import json
from io import BytesIO
from zipfile import ZipFile

import pytest
import test_api
from openpyxl import Workbook
from test_api import analyze

client = test_api.client


def workbook(*sheets):
    book = Workbook()
    for i, (name, rows) in enumerate(sheets):
        sheet = book.create_sheet() if i else book.active
        sheet.title = name.lstrip("!")
        if name.startswith("!"):
            sheet.sheet_state = "hidden"
        for row in rows:
            sheet.append(row)
    output = BytesIO()
    book.save(output)
    return output.getvalue()


def mixed():
    return workbook(
        ("说明", [["编制说明"]]),
        ("总览", [["渠道", "合计"], ["线下", 75]]),
        (
            "华南",
            [
                ["2026 年报表"],
                [],
                ["按支付时间统计"],
                [],
                [None, "客户", "金额", "渠道"],
                [None, "保密客户甲", 50, "线下"],
                [],
                [None, "保密客户乙", 25, "线下"],
                [None, "汇总", 75],
            ],
        ),
        ("空白", []),
        ("!后台", [["内部密码"], ["hidden-secret"]]),
    )


def upload(c, body=None):
    r = c.post("/api/sources?name=private-name.xlsx&explore=true", content=body or mixed())
    assert r.status_code == 200, r.text[:250]
    return "/api/workbooks/" + r.json()["key"], r.json()


def config(c):
    r = c.post(
        "/api/settings/model",
        json={
            "base_url": "http://127.0.0.1:1/v1",
            "model": "fixture-explorer",
            "reasoning_effort": "high",
        },
    )
    assert r.is_success
    return {"goal": "按客户分析实际支付金额", "model_revision": r.json()["revision"]}


def plan():
    return {
        "action": "plan",
        "summary": "按客户分析可使用华南明细，总览单独留存核对。",
        "regions": [
            {
                "sheet": 3,
                "range": "B5:D8",
                "header_rows": 1,
                "role": "detail",
                "reason": "排除最后的合计行",
            },
            {
                "sheet": 2,
                "range": "A1:B2",
                "header_rows": 1,
                "role": "summary",
                "reason": "汇总口径",
            },
        ],
        "questions": ["按客户看金额合计"],
    }


def model(monkeypatch, *actions):
    received = []

    def reply(connection, messages, **_):
        assert connection.model == "fixture-explorer" and connection.reasoning_effort == "high"
        received.append(json.dumps(messages, ensure_ascii=False))
        return json.dumps(actions[min(len(received) - 1, len(actions) - 1)], ensure_ascii=False)

    monkeypatch.setattr("dataagent_standard.chat_transport.chat", reply)
    return received


def result(c, meta, field):
    path = analyze(c, "/api/sources/" + meta["id"], {"op": "sum", "field": field})
    return c.get(path).json()["current"]["total"]["value"], c.get(path + "/evidence").json()[
        "records"
    ]


def test_direct_upload_keeps_separate_sources_and_sheet_evidence(client):
    body = workbook(
        ("目录", [["使用说明"]]),
        ("一月", [["金额"], [4], [6]]),
        ("二月", [["金额"], [5]]),
        ("空白", []),
    )
    r = client.post("/api/sources?name=月报.xlsx", content=body)
    assert r.is_success, r.text[:200]
    sources = client.get("/api/workspace").json()["sources"]
    assert {s["table"] for s in sources} == {"一月", "二月"}
    for source in sources:
        total, rows = result(client, source, "金额")
        assert total == {"一月": 10, "二月": 5}[source["table"]]
        assert rows[0]["anchor"]["selector"]["sheet"] == source["table"]
        context = client.get("/api/sources/" + source["id"]).json()
        assert len(context["workbook"]["sources"]) == 2
    updated = client.post("/api/sources?name=新月报.xlsx&previous=" + r.json()["id"], content=body)
    assert updated.json()["compatible"] and updated.json()["table"] == r.json()["table"]
    assert len(client.get("/api/workspace").json()["sources"]) == 3


def test_local_exploration_review_and_cancel_leave_no_sources(client, monkeypatch):
    calls = model(monkeypatch, plan())
    config(client)
    path, preview = upload(client)
    assert not calls and preview["mode"] == "local"
    assert [s["state"] for s in preview["sheets"]] == ["short", "ready", "ready", "empty", "hidden"]
    assert "hidden-secret" not in json.dumps(preview)
    assert not client.get("/api/workspace").json()["sources"]
    region = next(r for r in preview["regions"] if r["sheet"] == 3)
    assert region["range"] == "B5:D9" and region["fields"] == ["客户", "金额", "渠道"]
    assert client.delete(path).is_success
    assert client.post(path + "/import", json={"version": preview["version"]}).status_code == 404
    assert not client.get("/api/workspace").json()["sources"]


def test_ai_inspects_and_redirects_real_import_and_evidence(client, monkeypatch):
    calls = model(monkeypatch, {"action": "inspect", "sheet": 3, "range": "B5:D9"}, plan())
    path, local = upload(client)
    r = client.post(path + "/explore", json=config(client))
    assert r.is_success, r.text[:200]
    preview = r.json()
    assert len(calls) == 2 and "实际支付金额" in calls[0] and "金额" in calls[0]
    assert all(
        t not in calls[-1]
        for t in ("保密客户", "hidden-secret", "private-name", "后台", "内部密码")
    )
    assert preview["mode"] == "model" and preview["regions"][0]["rows"] == 2
    assert preview["regions"][0]["range"] == "B5:D8"
    assert preview["regions"][0]["after"][0]["row"] == 9
    assert preview["regions"][0]["after"][0]["values"][:2] == ["汇总", "75"]
    assert preview["steps"][0]["action"] == "inspect"
    assert client.post(path + "/import", json={"version": local["version"]}).status_code == 409
    assert not client.get("/api/workspace").json()["sources"]
    r = client.post(path + "/import", json={"version": preview["version"]})
    assert r.is_success, r.text[:200]
    s = r.json()
    assert s["table"] == "华南" and s["workbook"]["mode"] == "model"
    total, rows = result(client, s, "金额")
    assert total == 75 and [row["anchor"]["selector"]["range"] for row in rows] == ["B6", "B8"]
    assert len(client.get("/api/workspace").json()["sources"]) == 2
    assert client.post(path + "/import", json={"version": preview["version"]}).status_code == 404


def test_allow_samples_is_explicit_and_inspection_is_bounded(client, monkeypatch):
    calls = model(monkeypatch, {"action": "inspect", "sheet": 3, "range": "B5:D9"}, plan())
    path, _ = upload(client)
    r = client.post(path + "/explore", json={**config(client), "include_samples": True})
    assert r.is_success and "保密客户" in calls[-1] and "hidden-secret" not in calls[-1]


def test_reexploring_for_a_new_goal_does_not_replay_samples(client, monkeypatch):
    summary = {
        "action": "plan",
        "summary": "本次仅核对渠道总览。",
        "regions": [{"sheet": 2, "range": "A1:B2", "role": "summary"}],
    }
    calls = model(monkeypatch, plan(), summary)
    path, _ = upload(client)
    form = config(client)
    detail = client.post(path + "/explore", json={**form, "include_samples": True}).json()
    assert "保密客户" in calls[0] and detail["regions"][0]["sheet"] == 3
    changed = client.post(path + "/explore", json={**form, "goal": "我想改看渠道总览"}).json()
    assert len(calls) == 2 and "改看渠道总览" in calls[1] and "保密客户" not in calls[1]
    assert changed["regions"][0]["sheet"] == 2
    assert client.post(path + "/import", json={"version": detail["version"]}).status_code == 409
    saved = client.post(path + "/import", json={"version": changed["version"]}).json()
    assert saved["table"] == "总览" and len(saved["workbook"]["sources"]) == 1
    assert result(client, saved, "合计")[0] == 75


@pytest.mark.parametrize(
    "bad",
    [
        {"action": "sql", "sql": "SELECT * FROM data"},
        {"action": "inspect", "sheet": 5, "range": "A1:A2"},
        {"action": "plan", "summary": "无效区域", "regions": [{"sheet": 3, "range": "B5:XFD99"}]},
        {
            "action": "plan",
            "summary": "重复",
            "regions": [{"sheet": 3, "range": "B5:D8"}, {"sheet": 3, "range": "B5:C9"}],
        },
    ],
)
def test_unsafe_proposals_keep_local_plan_available(client, monkeypatch, bad):
    calls = model(monkeypatch, bad)
    path, local = upload(client)
    form = config(client)
    assert (
        client.post(path + "/explore", json={**form, "model_revision": "stale"}).status_code == 422
    )
    assert not calls
    response = client.post(path + "/explore", json=form)
    assert response.status_code == 422 and "hidden-secret" not in response.text
    assert not client.get("/api/workspace").json()["sources"]
    r = client.post(path + "/import", json={"version": local["version"]})
    assert r.is_success and r.json()["workbook"]["mode"] == "local"


def test_manual_range_headerless_data_and_no_partial_import(client):
    path, review = upload(client, workbook(("无表头", [["a", 4], ["b", 7], ["末尾", 11]])))
    edit = {"version": review["version"], "index": 0, "range": "A1:B2", "header_rows": 0}
    assert client.post(path + "/adjust", json={**edit, "range": "A1:B20"}).status_code == 422
    reply = client.post(path + "/adjust", json=edit)
    assert reply.is_success, reply.text[:200]
    p = reply.json()
    assert p["regions"][0]["rows"] == 2 and p["mode"] == "manual"
    assert (
        client.post(
            path + "/import", json={"version": p["version"], "selected": [0, 4]}
        ).status_code
        == 422
    )
    assert not client.get("/api/workspace").json()["sources"]
    s = client.post(path + "/import", json={"version": p["version"]}).json()
    assert result(client, s, s["columns"][1]["name"])[0] == 11


def test_cached_formulas_are_values_only_and_missing_cache_is_explicit(client):
    raw = workbook(("结果", [["输入", "已缓存", "无缓存"], [7, "=A2*2", "=A2*3"]]))
    out = BytesIO()
    with ZipFile(BytesIO(raw)) as src, ZipFile(out, "w") as dst:
        for name in src.namelist():
            dst.writestr(
                name, src.read(name).replace(b"<f>A2*2</f><v></v>", b"<f>A2*2</f><v>14</v>")
            )
    r = client.post("/api/sources?name=计算.xlsx", content=out.getvalue())
    assert r.is_success, r.text[:200]
    meta = r.json()
    assert meta["warnings"] and "=A2" not in r.text
    assert result(client, meta, "已缓存")[0] == 14
    assert result(client, meta, "输入")[0] == 7
    reply = client.post(
        "/api/sources/" + meta["id"] + "/run",
        json={"question": "合计", "plan": {"op": "sum", "field": "无缓存"}},
    )
    assert reply.status_code == 422 and "缓存" in reply.text


def test_model_can_test_a_total_and_a_key_without_collecting_values(client, monkeypatch):
    data = workbook(
        ("事实", [["客户", "收入"], ["保密甲", 1437], ["保密乙", 6432], ["全部", 7869]]),
        ("名录", [["客户", "分区"], ["保密甲", "秘密区域"], ["保密乙", "秘密地区"]]),
    )
    actions = [
        {"action": "check_total", "sheet": 1, "range": "B2:B4"},
        {
            "action": "compare",
            "sheet": 1,
            "range": "A2:A3",
            "other_sheet": 2,
            "other_range": "A2:A3",
        },
        {
            "action": "plan",
            "summary": "最后一行与明细合计一致，名录两个客户键均可匹配。",
            "regions": [
                {"sheet": 1, "range": "A1:B3", "role": "detail"},
                {"sheet": 2, "range": "A1:B3", "role": "lookup"},
            ],
        },
    ]
    calls = model(monkeypatch, *actions)
    path, _ = upload(client, data)
    r = client.post(path + "/explore", json=config(client))
    assert r.is_success, r.text[:200]
    assert len(calls) == 3
    assert not any(word in calls[-1] for word in ["保密甲", "秘密区域", "6432", "7869"])
    steps = r.json()["steps"]
    assert steps[0]["result"]["matches"] is True
    assert steps[1]["result"]["shared"] == 2 and steps[1]["result"]["right_unique"]


def test_model_can_split_one_sheet_into_two_distinct_snapshots(client, monkeypatch):
    data = workbook(
        (
            "混排",
            [
                ["姓名", "金额", None, "区域", "费用"],
                ["甲", 11, None, "南", 4],
                ["乙", 20, None, "北", 6],
            ],
        )
    )
    model(
        monkeypatch,
        {
            "action": "plan",
            "summary": "两块表粒度不同。",
            "regions": [{"sheet": 1, "range": "A1:B3"}, {"sheet": 1, "range": "D1:E3"}],
        },
    )
    path, _ = upload(client, data)
    p = client.post(path + "/explore", json=config(client)).json()
    r = client.post(path + "/import", json={"version": p["version"], "primary": 1})
    assert r.is_success, r.text[:200]
    source = r.json()
    assert source["worksheet"] == "混排" and "D1:E3" in source["table"]
    total, rows = result(client, source, "费用")
    assert total == 10 and rows[1]["anchor"]["selector"] == {
        "kind": "excel_cell",
        "sheet": "混排",
        "range": "D3",
    }
    assert len({s["table"] for s in client.get("/api/workspace").json()["sources"]}) == 2


def test_two_level_merged_headers_and_numbered_duplicate_labels(client):
    wb = Workbook()
    ws = wb.active
    ws.append(["地区", "销售", None, "地区"])
    ws.merge_cells("B1:C1")
    ws.append([None, "本月", "上月", None])
    ws.append(["华北", 2, 5, "南"])
    out = BytesIO()
    wb.save(out)
    path, p = upload(client, out.getvalue())
    current = client.post(
        path + "/adjust",
        json={"version": p["version"], "index": 0, "range": "A1:D3", "header_rows": 2},
    )
    assert current.is_success, current.text[:200]
    fields = current.json()["regions"][0]["fields"]
    assert fields[1:3] == ["销售 / 本月", "销售 / 上月"] and len(set(fields)) == 4


def test_refresh_same_workbook_remembers_exclusions_and_changed_scope_isolated(client):
    raw = mixed()
    path, report = upload(client, raw)
    edit = client.post(
        path + "/adjust",
        json={"version": report["version"], "index": 0, "range": "B5:D8", "header_rows": 1},
    ).json()
    first = client.post(path + "/import", json={"version": edit["version"], "selected": [0]}).json()
    url = "/api/sources?name=更新.xlsx&previous=" + first["id"]
    again = client.post(url, content=raw).json()
    assert again["compatible"] and again["region"]["range"] == "B5:D8"
    assert result(client, again, "金额")[0] == 75
    changed = workbook(("华南", [["客户", "金额", "渠道"], ["新客户", 9, "其他"]]))
    preview = client.post(url + "&explore=true", content=changed).json()
    assert preview["review_note"]
    after = client.post(
        "/api/workbooks/" + preview["key"] + "/import", json={"version": preview["version"]}
    ).json()
    assert not after["compatible"] and after["candidates"] == []
    assert result(client, first, "金额")[0] == 75


def test_model_can_correct_an_invalid_region_without_reuploading(client, monkeypatch):
    bad = plan()
    bad["regions"][0]["range"] = "B5:D50"
    calls = model(monkeypatch, bad, plan())
    path, _ = upload(client)
    response = client.post(path + "/explore", json=config(client))
    assert response.is_success and len(calls) == 2
    assert response.json()["regions"][0]["range"] == "B5:D8"
    assert "保密客户" not in calls[-1]


def test_notes_and_numeric_ids_are_not_fatal(client):
    body = workbook(
        ("说明", [["说明"], ["操作步骤"], ["录入规则"], ["请先核对"]]),
        ("原始", [["编号", "数量"], [9100000000000072, 3], [9100000000000074, 2]]),
    )
    r = client.post("/api/sources?name=多表.xlsx", content=body)
    assert r.is_success, r.text[:100]
    source = r.json()
    assert source["table"] == "原始" and source["columns"][0]["kind"] == "text"
    data = client.get("/api/sources/" + source["id"]).json()
    assert data["sample"][0][0] == "9100000000000072"


def test_header_depth_is_determined_by_the_workbook(client):
    body = workbook(("多级", [[f"区域{i}", "金额"] for i in range(22)] + [["东", 2], ["南", 9]]))
    path, preview = upload(client, body)
    r = client.post(
        path + "/adjust",
        json={"version": preview["version"], "index": 0, "range": "A1:B24", "header_rows": 22},
    )
    assert r.is_success, r.text[:100]
    area = r.json()["regions"][0]
    assert area["rows"] == 2 and area["fields"][1] == "金额"


def test_local_evidence_does_not_silently_drop_equal_last_value(client):
    path, local = upload(client)
    area = local["regions"][0]
    assert area["range"] == "B5:D9"
    assert area["possible_total"] == {"row": 9, "fields": ["金额"], "without": "B5:D8"}
    assert not local["regions"][1]["possible_total"]
    changed = client.post(
        path + "/adjust",
        json={"version": local["version"], "index": 0, "range": "B5:D8", "header_rows": 1},
    )
    assert not changed.json()["regions"][0]["possible_total"]


def test_provider_outage_returns_current_preview_without_auto_import(client):
    path, local = upload(client)
    r = client.post(path + "/explore", json=config(client))
    assert r.is_success, r.text[:100]
    assert r.json()["version"] == local["version"] and r.json()["mode"] == "local"
    assert "预览" in r.json()["notice"]
    assert not client.get("/api/workspace").json()["sources"]


def test_an_exploration_can_be_stopped_without_discarding_the_file(client, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from dataagent_standard.planner import Clarify

    path, local = upload(client)
    waiting = Event()

    def wait_for_stop(*_, cancel, **__):
        waiting.set()
        assert cancel.wait(8)
        raise Clarify("已停止接收模型回答")

    monkeypatch.setattr("dataagent_standard.chat_transport.chat", wait_for_stop)
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(client.post, path + "/explore", json=config(client))
        assert waiting.wait(5)
        assert client.post(path + "/import", json={"version": local["version"]}).status_code == 409
        assert client.post(path + "/stop", json={}).is_success
        reply = pending.result(timeout=10)
    assert reply.is_success and "停止" in reply.json()["notice"]
    assert client.post(path + "/import", json={"version": local["version"]}).is_success
