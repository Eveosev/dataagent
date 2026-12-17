"""Studio cards must open in one drawer without changing the analysis or the saved scope."""

import browser
from browser import button, close, nav, shot
from playwright.sync_api import expect

app = browser.app


def test_card_and_chart_share_the_studio_drawer(app):
    p = app
    p.get_by_label("数据问题").fill("这个草稿不能丢")
    entry = p.locator(".da-thread .chat-graph-card").first
    expect(entry).to_contain_text("各区域营收")
    entry.focus()
    p.keyboard.press("Enter")
    panel = p.locator("#drawer.studio-drawer[open]")
    expect(panel.locator(".drawer-tabs .studio-segment-lens")).to_have_count(1)
    expect(panel.locator(".card .da-hit")).to_have_count(6)
    expect(panel).to_contain_text("8,436,758")
    panel.locator(".da-hit").first.press("Enter")
    expect(panel.locator(".da-point")).to_contain_text("2,310,893")
    expect(button(panel, "选中并追问")).to_be_visible()
    shot(p, "drawer-result")
    button(panel, "分析依据").click()
    expect(panel).to_contain_text("独立复算")
    button(panel, "回查明细").last.click()
    expect(panel).to_contain_text("比较期匹配")
    expect(panel.locator(".drawer-tabs [aria-pressed=true]")).to_have_text("来源明细")
    button(panel, "下一页").click()
    expect(panel.locator(".da-paging")).to_contain_text("21 – 40")
    button(panel, "SQL").click()
    expect(panel).to_contain_text("GROUP BY 1")
    button(panel, "图表").click()
    expect(panel.locator(".da-point")).to_contain_text("华东")
    expect(p.locator("dialog[open]")).to_have_count(1)
    p.keyboard.press("Escape")
    expect(entry).to_be_focused()
    expect(p.get_by_label("数据问题")).to_have_value("这个草稿不能丢")
    expect(p.locator("#drawer .drawer-content")).to_be_empty()
    button(p, "展开图表").click()
    expect(panel.locator(".da-point")).to_have_count(0)
    close(p)
    button(p, "编辑条件").click()
    expect(panel.locator(".drawer-tabs")).to_have_count(0)
    expect(panel.locator("#build")).to_be_visible()
    close(p)


def test_preview_card_keeps_original_proof_separate_and_trace_in_context(app):
    p = app
    button(p, "启动 SkyLive").click()
    p.get_by_label("数据问题").fill("只看华东，按渠道分组")
    button(p, "发送").click()
    expect(p.locator(".da-primary-number")).to_have_text("2,310,893")
    p.get_by_label("数据问题").fill("改口前的草稿")
    panel = p.locator("#drawer.studio-drawer[open]")
    preview = p.locator(".da-thread .chat-graph-card").filter(has_text="未保存")
    preview.click()
    expect(panel).to_contain_text("华东各渠道营收")
    expect(panel.locator(".da-hit")).to_have_count(3)
    expect(panel.locator(".drawer-tabs button")).to_have_count(2)
    button(panel, "分析依据").click()
    expect(panel).to_contain_text("只读预览")
    expect(panel.locator("[data-act=evidence],[data-act=sql]")).to_have_count(0)
    close(p)
    button(p, "查看分析依据").click()
    expect(panel).to_contain_text("8,436,758")
    expect(panel.locator("[data-act=evidence],[data-act=sql]")).to_have_count(0)
    close(p)
    button(p, "查看追踪").click()
    expect(panel.locator(".da-tr-browser")).to_contain_text("生成预览")
    expect(panel).to_contain_text("上下文管理器")
    assert p.url.endswith("#collaborate")
    shot(p, "drawer-trace")
    close(p)
    expect(button(p, "结束协作")).to_be_visible()
    expect(p.get_by_label("数据问题")).to_have_value("改口前的草稿")
    expect(p.locator(".da-primary-number")).to_have_text("2,310,893")
    button(p, "回退").click()
    expect(p.locator(".da-primary-number")).to_have_text("8,436,758")


def test_board_and_canvas_use_studio_and_keep_their_origins(app):
    p = app
    button(p, "加入看板").click()
    expect(button(p, "移出看板")).to_be_visible()
    button(p, "打开结果画布").click()
    panel = p.locator("#drawer.studio-drawer[open]")
    expect(panel.locator(".da-map-card.card")).to_have_count(1)
    expect(p.locator("dialog.da-map")).to_have_count(0)
    button(panel, "缩小").click()
    button(panel, "适应画布").click()
    shot(p, "drawer-canvas")
    close(p)
    nav(p, "收藏看板")
    card = p.locator(".da-boards button.da-mini")
    card.click()
    expect(panel.locator(".da-hit")).to_have_count(6)
    button(panel, "分析依据").click()
    expect(panel).to_contain_text("示例订单.csv")
    expect(panel.locator("[data-act=edit],[data-act=focus]")).to_have_count(0)
    assert p.url.endswith("#board")
    p.keyboard.press("Escape")
    expect(card).to_be_focused()
    button(p, "打开分析").click()
    expect(p.locator(".da-primary-number")).to_have_text("8,436,758")


def test_phone_drawer_uses_current_chart_and_keeps_tables_inside(app):
    p = app
    p.set_viewport_size({"width": 390, "height": 844})
    button(p, "折线图").click()
    button(p, "对话").click()
    entry = p.locator(".da-thread .chat-graph-card")
    entry.click()
    panel = p.locator("#drawer.studio-drawer[open]")
    expect(panel.locator(".da-plot .trend")).to_have_count(2)
    shot(p, "drawer-phone")
    for width in (390, 320, 768):
        p.set_viewport_size({"width": width, "height": 844})
        for view in ("分析依据", "来源明细", "SQL", "图表"):
            button(panel, view).click()
            expect(panel.locator(".drawer-tabs [aria-pressed=true]")).to_have_text(view)
            if view == "来源明细":
                expect(panel.locator(".da-grid")).to_be_visible()
            if view == "SQL":
                panel.locator(".drawer-content").evaluate("el=>el.scrollTop=245")
                strip = panel.locator(".drawer-tabs")
                expect(strip).to_be_in_viewport(ratio=1)
                assert (
                    strip.evaluate("el=>getComputedStyle(el).backgroundColor") != "rgba(0, 0, 0, 0)"
                )
                if width == 390:
                    shot(p, "drawer-sql-phone")
            assert panel.locator(".drawer-content").evaluate("el=>el.scrollWidth<=el.clientWidth+1")
            assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    close(p)
    expect(p.locator(".da-chat")).to_be_visible()
    button(p, "结果").click()
    button(p, "表格").click()
    button(p, "展开图表").click()
    expect(panel.locator(".da-grid")).to_contain_text("华东")
    button(panel, "华东").click()
    button(panel, "选中并追问").click()
    expect(p.locator("#ask")).to_contain_text("华东")
    expect(p.get_by_label("数据问题")).to_be_focused()


def test_detail_request_cannot_replace_another_tab_or_reopen_a_closed_drawer(app):
    p = app
    # Delay only the response, leaving the actual route, SQL and pagination intact.
    p.evaluate("""() => {
      const original = window.fetch
      window.fetch = async (...args) => {
        const response = await original(...args)
        if (String(args[0]).includes('/evidence?')) {
          await new Promise(resolve => {
            window.releasePage = () => {
              document.body.removeAttribute('data-page-held')
              resolve()
            }
            document.body.setAttribute('data-page-held', 'true')
          })
        }
        return response
      }
    }""")
    button(p, "明细").click()
    panel = p.locator("#drawer[open]")
    expect(p.locator("body")).to_have_attribute("data-page-held", "true")
    button(panel, "SQL").click()
    expect(panel).to_contain_text("GROUP BY 1")
    p.evaluate("window.releasePage(); window.releasePage = null")
    expect(panel.locator(".da-grid")).to_have_count(0)
    button(panel, "来源明细").click()
    expect(p.locator("body")).to_have_attribute("data-page-held", "true")
    close(p)
    button(p, "编辑条件").click()
    p.evaluate("window.releasePage()")
    expect(panel.locator("#build")).to_be_visible()
    expect(panel.locator(".da-grid")).to_have_count(0)
    close(p)


def test_guidance_card_shows_the_selected_group_without_sending_a_question(app):
    p = app
    button(p, "启动 SkyLive").click()
    p.locator(".da-result .da-hit").first.click()
    reply = p.locator(".da-co-reply")
    expect(reply).to_contain_text("27.4%")
    calls = []
    p.on("request", lambda req: calls.append(req.url) if req.method == "POST" else None)
    button(reply, "查看分组详情").click()
    panel = p.locator("#drawer[open]")
    expect(panel.locator(".da-point")).to_contain_text("27.4%")
    expect(panel.locator(".da-hit[aria-pressed=true]")).to_have_count(1)
    panel.locator(".da-hit").nth(1).click()
    expect(panel.locator(".da-point")).to_contain_text("华南")
    expect(panel.locator(".da-hit[aria-pressed=true]")).to_have_attribute("data-point", "1")
    p.set_viewport_size({"width": 1152, "height": 768})
    button(panel, "分析依据").click()
    button(panel, "图表").click()
    expect(panel.locator(".da-hit[aria-pressed=true]")).to_have_attribute("data-point", "1")
    close(p)
    expect(button(reply, "查看分组详情")).to_be_focused()
    expect(button(p, "追问华东")).to_be_visible()
    assert not calls


def test_studio_drawer_ends_voice_without_auto_reopening_mic(app):
    from browser_duplex import start_audio
    from test_voice_gateway import gateway

    p = app
    with gateway("openai") as (config, _events):
        start_audio(p, config)
        assert p.evaluate("simMic.track.readyState") == "live"
        button(p, "展开图表").click()
        expect(p.locator("#drawer .da-plot")).to_be_visible()
        assert p.evaluate("simMic.track.readyState") == "ended"
        close(p)
        expect(button(p, "结束协作")).to_be_visible()
        expect(button(p, "静音麦克风")).not_to_be_visible()
        assert p.evaluate("simMic.captures") == 1


def test_table_card_in_board_and_map_keeps_saved_shape_and_snapshot(app):
    p = app
    p.get_by_label("实时预览").uncheck()
    button(p, "编辑条件").click()
    p.locator("#build select[name=chart]").select_option("table")
    button(p, "运行分析").click()
    expect(p.locator(".da-result table")).to_be_visible()
    button(p, "打开结果画布").click()
    expect(p.locator("#drawer .da-map-card.chosen .da-mini-rows")).to_contain_text("华东")
    close(p)
    button(p, "加入看板").click()
    expect(button(p, "移出看板")).to_be_visible()
    button(p, "导入数据").click()
    p.locator("input[type=file]").set_input_files(
        {"name": "另一份.csv", "mimeType": "text/csv", "buffer": "产品,价格\n新商品,88\n".encode()}
    )
    expect(p.locator(".da-source-layout")).to_contain_text("另一份.csv")
    nav(p, "收藏看板")
    card = p.locator(".da-boards button.da-mini")
    expect(card.locator(".da-mini-rows")).to_contain_text("2,310,893")
    card.click()
    panel = p.locator("#drawer[open]")
    expect(panel.locator("table")).to_contain_text("华东")
    expect(panel.locator("[data-act=focus],[data-act=drill]")).to_have_count(0)
    button(panel, "分析依据").click()
    expect(panel).to_contain_text("示例订单.csv")
    expect(panel).not_to_contain_text("另一份.csv")
    p.mouse.click(80, 100)
    expect(panel).to_have_count(0)
    expect(card).to_be_focused()
    expect(p.locator("#source-select option:checked")).to_have_text("另一份.csv")


def test_previous_result_card_and_canvas_return_to_the_same_analysis(app):
    p = app
    p.get_by_label("数据问题").fill("只看华东，按渠道分组")
    button(p, "发送").click()
    expect(p.locator(".da-primary-number")).to_have_text("2,310,893")
    button(p, "采用结果").click()
    panel = p.locator("#drawer[open]")
    p.locator(".da-thread .chat-graph-card[data-from=previous]").click()
    expect(panel.locator(".da-hit")).to_have_count(6)
    expect(panel.locator(".drawer-tabs button")).to_have_count(2)
    expect(panel).to_contain_text("8,436,758")
    close(p)
    expect(p.locator(".da-primary-number")).to_have_text("2,310,893")
    button(p, "打开结果画布").click()
    cards = panel.locator(".da-map-card")
    expect(cards).to_have_count(2)
    for card in cards.all():
        expect(card).to_be_in_viewport(ratio=0.99)
    shot(p, "drawer-comparison")
    cards.first.get_by_role("button").click()
    expect(panel).to_have_count(0)
    expect(p.locator(".da-primary-number")).to_have_text("8,436,758")
    p.get_by_label("实时预览").uncheck()
    p.locator(".da-result .da-hit").first.click()
    button(panel, "只分析该分组").click()
    expect(panel.locator("#build")).to_contain_text("华东")
    expect(p.locator("dialog[open]")).to_have_count(1)
