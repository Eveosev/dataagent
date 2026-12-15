"""Figma SkyLive journeys on the real analysis service, including interrupted requests."""

import browser
from browser import button, nav, shot
from playwright.sync_api import expect

app = browser.app


def start(p):
    button(p, "启动 SkyLive").click()
    orb = button(p, "展开 SkyLive")
    expect(orb).to_be_visible()
    return orb


def field(p):
    return p.get_by_label("协作指令", exact=True)


def ask(p, q):
    if not field(p).is_visible():
        button(p, "展开 SkyLive").click()
    field(p).fill(q)
    field(p).press("Enter")


def test_overlay_is_quiet_movable_and_leaves_the_workbench_intact(app):
    p = app
    p.set_viewport_size({"width": 1280, "height": 800})
    p.get_by_label("数据问题").fill("保留的草稿")
    expect(p.locator('[data-nav="collaborate"]')).to_have_count(0)
    chart = p.locator(".da-chart")
    before = chart.bounding_box()
    shot(p, "entry")
    orb = start(p)
    expect(field(p)).not_to_be_visible()
    expect(button(p, "结束协作")).to_be_visible()
    expect(p.get_by_label("数据问题")).to_be_visible()
    assert chart.bounding_box() == before
    assert 44 <= orb.bounding_box()["width"] <= 50
    shot(p, "idle")
    ox, oy = [orb.bounding_box()[k] + 24 for k in ("x", "y")]
    p.mouse.move(ox, oy)
    p.mouse.down()
    p.mouse.move(ox - 150, oy - 120, steps=10)
    p.mouse.up()
    expect(orb).to_be_visible()
    assert abs(orb.bounding_box()["x"] - (ox - 174)) < 3
    orb.dblclick()
    p.keyboard.press("Escape") if field(p).is_visible() else None
    assert abs(orb.bounding_box()["x"] - (ox - 24)) < 3
    orb.click()
    expect(field(p)).to_be_focused()
    shot(p, "input")
    field(p).fill("没发出的问题")
    p.locator(".da-primary-number").click()
    expect(orb).to_be_visible()
    orb.click()
    expect(field(p)).to_have_value("没发出的问题")
    p.keyboard.press("Escape")
    expect(orb).to_be_visible()
    p.keyboard.press("Escape")
    expect(button(p, "启动 SkyLive")).to_be_visible()
    expect(p.get_by_label("数据问题")).to_have_value("保留的草稿")
    assert chart.bounding_box() == before


def test_full_figma_flow_and_history(app):
    p = app
    p.set_viewport_size({"width": 1280, "height": 800})
    start(p)
    ask(p, "哪个区域营收最高？")
    reply = p.locator(".da-co-reply")
    expect(reply).to_contain_text("华东营收最高")
    expect(reply).to_contain_text("2,310,893 元，占总营收的 27.4%")
    shot(p, "east")
    button(p, "追问华东").click()
    expect(field(p)).to_have_value("只看这个，按渠道分组")
    shot(p, "followup")
    field(p).fill("只看这个地区，把本季度营收按渠道分组，同时保留上季度的数据作比较。")
    shot(p, "long")
    before = field(p).input_value()
    button(p, "收起长问题").click()
    expect(field(p)).to_have_value("只看这个，按渠道分组")
    button(p, "协作选项").click()
    button(p, "恢复长问题").click()
    expect(field(p)).to_have_value(before)
    field(p).press("Enter")
    expect(p.locator(".da-preview-bar")).to_contain_text("华东渠道预览 · 未保存")
    expect(p.locator(".da-result h1")).to_contain_text("华东各渠道营收")
    shot(p, "preview")
    p.locator(".da-hit").nth(1).click()
    expect(reply).to_contain_text("经销贡献最大")
    expect(reply).to_contain_text("42.79%")
    expect(reply).to_contain_text("经销净增 260,242 元，华东净增 608,145 元。")
    shot(p, "growth")
    button(p, "回退").click()
    expect(button(p, "追问华东")).to_be_visible()
    expect(p.locator(".da-primary-number")).to_have_text("8,436,758")
    button(p, "追问华东").click()
    field(p).press("Enter")
    button(p, "谁贡献了最多增长？").click()
    expect(reply).to_contain_text("42.79%")
    button(p, "结束协作").click()
    expect(reply).to_have_count(0)
    expect(button(p, "采用结果")).to_be_visible()
    shot(p, "kept")
    button(p, "采用结果").click()
    expect(p.locator(".da-toast")).to_have_text("已保存到分析历史")
    expect(button(p, "采用结果")).to_have_count(0)
    expect(p.locator(".da-primary-number")).to_have_text("2,310,893")
    expect(p.locator(".da-answer").last).to_contain_text("42.79%")
    expect(p.locator(".da-answer").last).to_contain_text("260,242")
    expect(p.locator(".da-answer").last).to_contain_text(
        "华东净增 608,145 元，其中经销净增 260,242 元"
    )
    expect(p.locator(".da-message").last).to_have_text("只看华东，按渠道分组")
    expect(p.locator(".da-answer").first).to_contain_text("8,436,758")
    shot(p, "saved")
    button(p, "查看上次分析依据").click()
    expect(p.locator("#drawer")).to_contain_text("8,436,758")
    expect(p.locator("#drawer [data-act=evidence]")).to_have_count(0)
    browser.close(p)
    start(p).click()
    expect(p.locator(".da-toast")).not_to_be_visible()
    expect(field(p)).to_be_focused()
    button(p, "结束协作").click()
    button(p, "查看增长贡献").click()
    expect(reply).to_contain_text("42.79%")
    button(p, "返回区域总览").click()
    expect(p.locator(".da-primary-number")).to_have_text("8,436,758")
    button(p, "分析历史").click()
    expect(p.locator("#drawer [data-act=run]")).to_have_count(2)


def test_collaboration_keyboard_and_local_settings(app):
    p = app
    p.get_by_label("数据问题").fill("日常问题")
    p.keyboard.press("Control+Shift+Space")
    expect(button(p, "展开 SkyLive")).to_be_visible()
    expect(p.get_by_label("数据问题")).to_be_focused()
    p.keyboard.press("Control+Shift+Space")
    expect(field(p)).to_be_focused()
    button(p, "协作选项").click()
    button(p, "设置模型").click()
    expect(p.locator(".da-model-panel")).to_be_visible()
    nav(p, "分析工作台")
    expect(p.get_by_label("数据问题")).to_have_value("日常问题")


def test_direct_bar_selection_and_cancelled_trial_restore_the_same_evidence(app):
    p = app
    start(p)
    p.locator(".da-hit").first.click()
    reply = p.locator(".da-co-reply")
    expect(reply).to_contain_text("27.4%")
    p.locator(".da-hit").first.click()
    expect(field(p)).to_have_value("只看这个，按渠道分组")
    field(p).fill("只看这个地区，把本季度营收按渠道分组，同时保留上季度的数据作比较。")
    button(p, "收起长问题").click()
    expect(field(p)).to_have_value("只看这个，按渠道分组")
    ticket = []

    def hold(route):
        ticket.append((route, route.fetch()))

    p.route("**/turns", hold)
    field(p).press("Enter")
    expect(button(p, "停止")).to_be_visible()
    expect(reply).to_contain_text("27.4%")
    shot(p, "pending")
    button(p, "停止").click()
    for _ in range(100):
        if ticket:
            break
        p.wait_for_timeout(15)
    route, reply_ticket = ticket[0]
    with p.expect_response("**/interrupt") as interrupted:
        route.fulfill(response=reply_ticket)
    assert interrupted.value.ok
    expect(button(p, "追问华东")).to_be_visible()
    expect(reply).to_contain_text("27.4%")
    expect(button(p, "采用结果")).to_have_count(0)
    expect(p.locator(".da-primary-number")).to_have_text("8,436,758")


def test_small_screens_keep_the_active_controls_in_reach(app):
    p = app

    def within(selector):
        p.wait_for_function(
            """selector => {
          const node=document.querySelector(selector)
          if (!node || !node.offsetWidth) return false
          const b=node.getBoundingClientRect()
          return b.left>=-1 && b.top>=-1 && b.right<=innerWidth+1 && b.bottom<=innerHeight+1
        }""",
            arg=selector,
            timeout=2500,
        )

    p.set_viewport_size({"width": 390, "height": 844})
    start(p).click()
    field(p).fill("只看这个地区，把本季度营收按渠道分组，同时保留上季度的数据作比较。")
    for width, height in [(320, 568), (800, 620), (1024, 720), (390, 844)]:
        p.set_viewport_size({"width": width, "height": height})
        within(".da-co-input")
        within(".da-co-input button[type=submit]")
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
    shot(p, "mobile-long")
    field(p).fill("哪个区域营收最高？")
    field(p).press("Enter")
    within(".da-co-reply")
    button(p, "追问华东").click()
    field(p).press("Enter")
    expect(p.locator(".da-primary-number")).to_have_text("2,310,893")
    for width, height in [(320, 568), (800, 620), (1024, 720), (390, 844)]:
        p.set_viewport_size({"width": width, "height": height})
        within(".da-preview-bar [data-act=adopt]")
        within(".sky-suggestion")
        p.evaluate(
            "() => new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)))"
        )
        p.wait_for_function(
            """() => {
           const target=document.querySelector('.sky-dock').getBoundingClientRect()
           const label=[...document.querySelectorAll('.da-period span, .da-period:not(:has(span)), .sky-comparison')].find(el =>
              el.offsetWidth && el.innerText.includes('2026.04.01'))
           if (!label) return false
           const range=document.createRange()
           range.selectNodeContents(label)
           const box=range.getBoundingClientRect()
           return box.bottom<=target.top || box.right<=target.left || box.top>=target.bottom
        }""",
            timeout=1500,
        )
        assert p.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
    shot(p, "mobile-preview")
