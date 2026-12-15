"""Run alongside browser.py. Replay must never invoke the analysis or adoption APIs."""

from urllib.parse import parse_qs, urljoin, urlparse

import browser
from browser import button, nav, shot
from playwright.sync_api import expect

app = browser.app


def check_read_only(requests):
    assert requests
    for method, path in requests:
        assert method == "GET"
        if path.startswith("/api/"):
            assert path.startswith("/api/analysis/traces")


def test_duplex_replay(app):
    page = app
    page.get_by_label("数据问题").fill("保留工作台草稿")
    requests = []
    page.on("request", lambda req: requests.append((req.method, urlparse(req.url).path)))
    nav(page, "追踪记录")
    expect(page.get_by_label("追踪会话")).to_have_value("demo")
    expect(page.locator("#view")).to_contain_text("未调用模型")
    detail = page.get_by_role("region", name="事件详情")
    timeline = page.get_by_role("slider", name="定位事件")

    # T34. Move in both directions. The preview must not be visible before event 27.
    page.locator('[data-seq="11"]').click()
    expect(detail).to_contain_text("华东")
    expect(detail).to_contain_text("播放进度")
    expect(detail).not_to_contain_text("1,877,020")
    timeline.press("ArrowRight")
    expect(detail).to_contain_text("华南")
    expect(detail).to_contain_text("华东")
    expect(detail).to_contain_text("渠道")
    button(page, "下一条").click()
    expect(detail).to_contain_text("丢弃原因")
    expect(detail).to_contain_text("华东")
    expect(detail).to_contain_text("华南")
    shot(page, "traces-stale")
    timeline.press("ArrowRight")
    expect(detail).to_contain_text("丢弃原因")
    page.get_by_label("事件类型").select_option("discarded")
    expect(page.locator("[data-seq]")).to_have_count(2)
    page.get_by_label("事件类型").select_option("")
    button(page, "下一条").click()
    expect(detail).to_contain_text("监听")
    timeline.press("End")
    expect(detail).to_contain_text("1,877,020")
    expect(detail).to_contain_text("工具")
    shot(page, "traces-preview")
    page.get_by_label("事件类型").select_option("preview")
    expect(page.locator("[data-seq]")).to_have_count(1)
    button(page, "来源 #25").click()
    expect(page.locator('[data-seq="25"]')).to_have_attribute("aria-current", "step")
    expect(detail).not_to_contain_text("1,877,020")

    # T39. Keep the inspected event when refreshing and leave the working session intact.
    for _ in range(3):
        button(page, "刷新记录").click()
        expect(button(page, "刷新记录")).to_be_enabled()
        expect(detail).not_to_contain_text("1,877,020")
    for width in (320, 768, 1024, 375):
        page.set_viewport_size({"width": width, "height": 812})
        assert detail.evaluate("section => section.scrollWidth <= section.clientWidth")
        assert page.locator(".da-tr-detail").evaluate("d => d.scrollWidth <= d.clientWidth")
    timeline.press("End")
    expect(detail).to_contain_text("1,877,020")
    assert page.locator(".da-tr-detail").evaluate("d => d.scrollWidth <= d.clientWidth")
    shot(page, "traces-mobile-total")
    page.locator('[data-seq="11"]').click()
    expect(detail).not_to_contain_text("1,877,020")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert page.get_by_label("追踪会话").evaluate(
        "s => s.getBoundingClientRect().right >= s.parentElement.lastElementChild.getBoundingClientRect().right"
    )
    shot(page, "traces-mobile")
    check_read_only(requests)
    page.set_viewport_size({"width": 1440, "height": 900})
    button(page, "返回工作台").click()
    expect(page.get_by_label("数据问题")).to_have_value("保留工作台草稿")


def test_session_sources_and_filters(app):
    # T33. Two interleaved sessions with the same collector IDs, paginated and out of time order.
    page = app
    sessions = ["s1", "s2", "missing", "ambiguous", "wrong-session"]
    visits = []

    def serve(route):
        url = urlparse(route.request.url)
        if url.path == "/api/analysis/traces":
            items = [{"id": s, "title": s, "demo": False, "count": 3} for s in sessions]
            return route.fulfill(json={"sessions": items})
        session = url.path.split("/")[-1]
        after = int(parse_qs(url.query)["after"][0])
        visits.append((session, after))
        if session == "wrong-session":
            return route.fulfill(json={"id": "s2", "events": [], "has_more": False})
        start = 50 if session == "s2" else 49
        events = [
            {
                "seq": start + 2 * n,
                "event_id": key,
                "ts_ms": 1000 * (3 - n),
                "kind": "preview" if n == 2 else "input",
                "parent": "p25" if n == 2 else None,
                "generation": n + 1,
                "context": {"turn_seq": n + 1, "version": n + 1, "focus": session, "model": False},
                "meta": {"response_id": f"r{n}", "private_text": "hidden-raw-prompt"},
            }
            for n, key in enumerate(
                [
                    "other" if session == "missing" else "p25",
                    "p25" if session == "ambiguous" else "x",
                    "pv",
                ]
            )
        ]
        batch = [e for e in events if e["seq"] > after]
        route.fulfill(
            json={"id": session, "demo": False, "events": batch[:2], "has_more": len(batch) > 2}
        )

    page.route("**/api/analysis/traces**", serve)
    nav(page, "追踪记录")
    session = page.get_by_label("追踪会话")
    detail = page.get_by_role("region", name="事件详情")
    for sid, seq in [("s1", 49), ("s2", 50)]:
        session.select_option(sid)
        expect(detail).to_contain_text(sid)
        button(page, f"来源 #{seq}").click()
        expect(page.locator(f'[data-seq="{seq}"]')).to_have_attribute("aria-current", "step")
        assert (sid, seq + 2) in visits
        expect(page.locator("#view")).not_to_contain_text("hidden-raw-prompt")
        page.get_by_label("输入轮次").select_option("2")
        expect(page.locator("[data-seq]")).to_have_count(1)
        page.get_by_label("回答编号").select_option("r2")
        expect(detail).to_contain_text("没有匹配")
        button(page, "清除筛选").click()
        expect(page.locator("[data-seq]")).to_have_count(3)
    for sid in ["missing", "ambiguous"]:
        session.select_option(sid)
        expect(detail).to_contain_text(sid)
        expect(detail).to_contain_text("无法确认来源")
        expect(detail.get_by_role("button", name="来源")).to_have_count(0)
    session.select_option("wrong-session")
    expect(page.locator("#view")).to_contain_text("无法读取追踪记录")
    expect(page.locator("[data-seq]")).to_have_count(0)
    expect(page.locator("#view")).not_to_contain_text("无法确认来源")
    sessions.remove("wrong-session")
    button(page, "刷新记录").click()
    expect(page.locator("#view")).to_contain_text("当前会话暂无可查看的追踪记录")
    expect(page.locator("[data-seq]")).to_have_count(0)
    session.select_option("s1")
    expect(detail).to_contain_text("s1")


def test_adoption_replay_preserves_history(app):
    # T39. Prepare an actual local preview and adoption, then watch for unexpected effects.
    page = app
    api = urljoin(page.url, "/api/")
    client = page.request
    key = client.get(api + "workspace").json()["sources"][0]["id"]
    source = api + "sources/" + key
    run = client.get(source).json()["history"][0]["id"]
    sessions = api + "analysis/sessions"
    start = client.post(sessions, data={"run": run}).json()
    path = sessions + "/" + start["session"]
    ref = next(f["ref"] for f in start["focus_refs"] if f["label"] == "华南")
    turn = {
        "focus_ref": ref,
        "base": start["base"],
        "turn_seq": 1,
        "op_id": "op-1",
        "question": "只看这个，换成按渠道",
    }
    assert client.post(path + "/turns", data=turn).ok
    assert "preview_ready" in client.get(path + "/events?after=0").text()
    status = client.get(path).json()
    adopt = {key: status[key] for key in ("base", "generation", "preview_ref")}
    assert client.post(path + "/adopt", data={**adopt, "op_id": "save-1"}).ok
    history = client.get(source).json()["history"]
    assert len(history) == 2

    original = client.get(path).json()
    requests = []
    page.on("request", lambda req: requests.append((req.method, urlparse(req.url).path)))
    nav(page, "追踪记录")
    expect(page.get_by_label("追踪会话")).to_have_value(start["session"])
    detail = page.get_by_role("region", name="事件详情")
    expect(detail).to_contain_text("采用结果")
    page.get_by_label("回答编号").select_option("R1")
    expect(detail).to_contain_text("采用结果")
    button(page, "上一条").click()
    expect(detail).to_contain_text("1,877,020")
    button(page, "上一条").click()
    expect(detail).to_contain_text("query")
    expect(detail).to_contain_text("原选区 华南")
    shot(page, "traces-local")
    for _ in range(3):
        timeline = page.get_by_role("slider", name="定位事件")
        timeline.press("Home")
        expect(detail).not_to_contain_text("1,877,020")
        timeline.press("End")
        expect(detail).to_contain_text("采用结果")
        button(page, "刷新记录").click()
        expect(button(page, "刷新记录")).to_be_enabled()
    check_read_only(requests)
    assert client.get(source).json()["history"] == history
    assert client.get(path).json() == original


def test_pending_trace_resumes_from_global_sequence(app):
    page = app
    cursors = []
    events = [
        {"seq": 41, "event_id": "q", "kind": "query", "generation": 1},
        {"seq": 56, "event_id": "p", "kind": "preview", "generation": 1, "parent": "q"},
    ]

    def serve(route):
        url = urlparse(route.request.url)
        if url.path == "/api/analysis/traces":
            return route.fulfill(json={"sessions": [{"id": "s", "title": "s", "demo": False}]})
        after = int(parse_qs(url.query)["after"][0])
        cursors.append(after)
        batch = [e for e in events if e["seq"] > after][:1]
        route.fulfill(json={"id": "s", "events": batch, "has_more": False})

    page.route("**/api/analysis/traces**", serve)
    nav(page, "追踪记录")
    detail = page.get_by_role("region", name="事件详情")
    expect(detail).to_contain_text("执行查询")
    expect(detail).to_contain_text("快照不可用")
    expect(detail).to_contain_text("生成预览")
    assert cursors == [0, 41]
    button(page, "来源 #41").click()
    expect(detail).to_contain_text("执行查询")
