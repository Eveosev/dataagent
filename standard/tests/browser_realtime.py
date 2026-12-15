"""Run with the Studio browser suite. Uses the app's real data and loopback APIs."""

from urllib.parse import urlparse

import browser
from browser import button, close, nav, shot
from playwright.sync_api import expect

app = browser.app


def ask(page, question):
    page.get_by_label("数据问题").fill(question)
    button(page, "发送").click()


def test_replace_workbench_request_in_flight(app):
    p = app
    held, operations = [], []

    def stall(route):
        operations.append(route.request.post_data_json)
        if len(operations) == 1:
            held.append((route, route.fetch()))
        else:
            route.continue_()

    p.route("**/turns", stall)
    button(p, "表格").click()
    button(p, "华东").click()
    button(p, "选中并追问").click()
    expect(p.locator("#ask")).to_contain_text("华东")
    ask(p, "只看这个，换成按渠道")
    expect(button(p, "停止")).to_be_visible()
    for _ in range(100):
        if held:
            break
        p.wait_for_timeout(20)
    assert len(held) == 1
    # The result is already computed but its acknowledgement has not arrived at the UI.
    url = held[0][0].request.url.removesuffix("/turns")
    assert p.request.get(url + "/events").ok
    ask(p, "等等，换华南")
    expect(p.locator(".da-primary-number")).to_have_text("1,877,020")
    assert len(operations) == 2 and operations[0]["op_id"] != operations[1]["op_id"]
    assert operations[0]["focus_ref"] and "focus_ref" not in operations[1]
    p.get_by_label("数据问题").fill("未提交的草稿")
    route, reply = held.pop()
    route.fulfill(response=reply)
    p.wait_for_timeout(120)
    expect(p.locator(".da-primary-number")).to_have_text("1,877,020")
    expect(p.get_by_label("数据问题")).to_have_value("未提交的草稿")
    expect(button(p, "采用结果")).to_be_visible()
    button(p, "分析历史").click()
    expect(p.locator(".da-record")).to_have_count(1)
    close(p)
    shot(p, "realtime-replaced")
    button(p, "查看追踪").click()
    expect(p.locator("#view")).to_contain_text("生成预览")
    button(p, "返回工作台").click()
    expect(p.locator(".da-primary-number")).to_have_text("1,877,020")
    expect(p.get_by_label("数据问题")).to_have_value("未提交的草稿")
    button(p, "回退").click()
    expect(p.locator(".da-primary-number")).to_have_text("8,436,758")


def test_focus_preview_undo_adopt_and_replay(app):
    p = app
    p.locator(".da-hit").first.click()
    button(p, "选中并追问").click()
    expect(p.locator("#ask")).to_contain_text("华东")
    ask(p, "只看这个，换成按渠道")
    expect(p.locator(".da-primary-number")).to_have_text("2,310,893")
    expect(p.locator(".da-hit")).to_have_count(3)
    expect(button(p, "导出")).not_to_be_visible()
    ask(p, "只看华东直营")
    expect(p.locator(".da-primary-number")).to_have_text("936,574")
    button(p, "回退").click()
    expect(p.locator(".da-primary-number")).to_have_text("2,310,893")
    button(p, "采用结果").click()
    expect(button(p, "导出")).to_be_visible()
    button(p, "明细").click()
    expect(p.locator(".da-paging")).to_be_visible()
    close(p)
    button(p, "分析历史").click()
    expect(p.locator(".da-record")).to_have_count(2)
    close(p)
    nav(p, "追踪记录")
    expect(p.locator("#view")).to_contain_text("采用结果")
    p.reload()
    expect(p.locator("#view")).to_contain_text("采用结果")
    nav(p, "分析工作台")
    expect(p.locator(".da-primary-number")).to_have_text("2,310,893")


def test_local_review_phone_and_stop(app):
    p = app
    p.set_viewport_size({"width": 390, "height": 844})
    button(p, "对话").click()
    ask(p, "只看这个，按渠道拆")
    expect(p.locator("#build")).to_be_visible()
    button(p, "预览结果").click()
    expect(button(p, "采用结果")).to_be_visible()
    assert p.evaluate("document.documentElement.scrollWidth <= 390")
    shot(p, "realtime-phone")
    button(p, "回退").click()
    expect(button(p, "采用结果")).not_to_be_visible()
    button(p, "对话").click()
    delayed = []
    p.route("**/turns", lambda route: delayed.append(route))
    with p.expect_request(lambda req: urlparse(req.url).path.endswith("/turns")):
        ask(p, "只看华东，换成按渠道")
    button(p, "停止").click()
    delayed.pop().continue_()
    expect(button(p, "停止")).not_to_be_visible()
    button(p, "结果").click()
    expect(p.locator(".da-primary-number")).to_have_text("8,436,758")


def test_stop_does_not_wait_for_old_ticket(app):
    p = app
    delayed = []

    def delay_first(route):
        if route.request.post_data_json["turn_seq"] == 1:
            delayed.append((route, route.fetch()))
        else:
            route.continue_()

    p.route("**/turns", delay_first)
    with p.expect_request("**/turns"):
        ask(p, "只看华东，换成按渠道")
    button(p, "停止").click()
    assert delayed
    ask(p, "只看华南，换成按渠道")
    expect(p.locator(".da-primary-number")).to_have_text("1,877,020")
    route, response = delayed.pop()
    with p.expect_response("**/interrupt"):
        route.fulfill(response=response)
    expect(p.locator(".da-primary-number")).to_have_text("1,877,020")
    expect(button(p, "采用结果")).to_be_enabled()


def test_close_review_keeps_previous_preview(app):
    p = app
    ask(p, "只看华东，按渠道拆")
    expect(p.locator(".da-primary-number")).to_have_text("2,310,893")
    ask(p, "只看这个")
    expect(p.locator("#build")).to_be_visible()
    close(p)
    button(p, "采用结果").click()
    expect(button(p, "导出")).to_be_visible()
    expect(p.locator(".da-primary-number")).to_have_text("2,310,893")
