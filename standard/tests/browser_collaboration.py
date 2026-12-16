"""Exercise the workbench overlay and a real HTTP Chat Completions fixture."""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import browser
import pytest
from browser import button, nav, shot
from playwright.sync_api import expect

app = browser.app


@pytest.fixture
def endpoint():
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, self.headers["Authorization"], data))
            if len(data["messages"]) == 1:
                content = "OK"
            else:
                context = json.loads(data["messages"][-1]["content"])
                if "怎么" in context["question"]:
                    content = '{"action":"guide","target":"filters"}'
                elif "渠道" in context["question"]:
                    field = next(k for k, v in context["dimensions"].items() if v == "渠道")
                    content = json.dumps(
                        {
                            "action": "preview",
                            "change": {"group_by": field, "filter_on": "selected"},
                        }
                    )
                else:
                    content = '{"action":"explain","measure":"contribution","scope":"current_view"}'
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            for piece in (content[:4], content[4:]):
                self.wfile.write(
                    (
                        "data: "
                        + json.dumps({"choices": [{"index": 0, "delta": {"content": piece}}]})
                        + "\n\n"
                    ).encode()
                )
            self.wfile.write(
                b'data: {"choices":[{"index":0,"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
            )

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as srv:
        thread = Thread(target=srv.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{srv.server_port}/v1", calls
        finally:
            srv.shutdown()
            thread.join()


def ask(page, text):
    field = page.get_by_label("协作指令", exact=True)
    if not field.is_visible():
        if button(page, "展开 SkyLive").is_visible():
            button(page, "展开 SkyLive").click()
        else:
            page.keyboard.press("Control+Shift+Space")
    if not field.is_visible():
        button(page, "输入其他问题").click()
    field.fill(text)
    field.press("Enter")


def single_input(panel):
    expect(panel.get_by_role("textbox")).to_have_count(1)
    expect(panel.get_by_role("tab")).to_have_count(0)
    expect(panel.locator("[data-mode]")).to_have_count(0)
    for label in ("帮我看", "教我做", "帮我做"):
        expect(button(panel, label)).to_have_count(0)


def test_skylive_launcher_is_visible_and_opens_the_current_chart(app):
    p = app
    launch = button(p, "启动 SkyLive")
    expect(launch).to_be_visible()
    expect(launch).to_be_in_viewport(ratio=1)
    shot(p, "skylive-entry")
    p.get_by_label("数据问题").fill("我的草稿")
    launch.click()
    panel = p.get_by_role("region", name="实时协作")
    expect(button(panel, "展开 SkyLive")).to_be_visible()
    expect(panel.get_by_role("textbox")).not_to_be_visible()
    expect(launch).not_to_be_visible()
    expect(p.locator(".da-primary-number")).to_have_text("8,436,758")
    expect(button(p, "开始听写")).not_to_be_visible()
    assert p.url.endswith("#collaborate")
    button(p, "结束协作").click()
    expect(launch).to_be_visible()
    expect(p.get_by_label("数据问题")).to_have_value("我的草稿")
    for width in (320, 390, 768, 1024):
        p.set_viewport_size({"width": width, "height": 844})
        expect(launch).to_be_in_viewport(ratio=1)
        expect(p.get_by_label("切换数据来源")).to_be_in_viewport(ratio=1)
        expect(button(p, "搜索页面")).to_be_in_viewport(ratio=1)
        assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if width == 390:
            shot(p, "skylive-entry-mobile")
            launch.click()
            expect(button(panel, "展开 SkyLive")).to_be_visible()
            button(p, "结束协作").click()
    nav(p, "设置")
    expect(launch).not_to_be_visible()


def test_guide_highlight_and_quick_correction(app):
    p = app
    if not button(p, "启动 SkyLive").is_visible():
        nav(p, "分析工作台")
    button(p, "启动 SkyLive").click()
    button(p, "展开 SkyLive").click()
    panel = p.get_by_role("region", name="实时协作")
    expect(panel).to_be_visible()
    single_input(panel)
    shot(p, "collaboration")
    ask(p, "帮我看看哪个区域营收最高")
    expect(panel).to_contain_text("2,310,893")
    expect(p.locator(".da-hit.da-co-mark")).to_have_attribute("data-point", "0")
    ask(p, "怎么按渠道分组？")
    expect(p.locator(".da-basis [data-act=edit].da-co-target")).to_be_visible()
    expect(button(p, "采用结果")).not_to_be_visible()
    expect(panel.locator("[data-co=deselect]")).to_contain_text("华东")
    expect(p.locator(".da-primary-number")).to_have_text("8,436,758")
    button(panel, "追问华东").click()
    p.get_by_label("协作指令", exact=True).press("Enter")
    expect(p.locator(".da-primary-number")).to_have_text("2,310,893")
    expect(panel.locator("[data-co=deselect]")).not_to_be_visible()
    button(panel, "谁贡献了最多增长？").click()
    expect(panel).to_contain_text("42.79%")
    expect(p.locator(".da-hit.da-co-mark")).to_have_attribute("data-point", "1")
    shot(p, "collaboration-growth")
    ask(p, "等等，换华南")
    expect(p.locator(".da-primary-number")).to_have_text("1,877,020")
    ask(p, "教我怎么切换图表")
    expect(p.locator(".da-types")).to_have_class("da-types da-co-target")
    p.keyboard.press("Control+Shift+Space")
    button(p, "收起协作").click()
    p.keyboard.press("Control+Shift+Space")
    button(p, "结束协作").click()
    expect(panel).not_to_be_visible()
    expect(button(p, "采用结果")).to_be_visible()
    p.keyboard.press("Control+Shift+Space")
    expect(panel).to_be_visible()
    nav(p, "追踪记录")
    expect(panel).not_to_be_visible()
    expect(p.locator("#view")).to_contain_text("协作讲解")


def test_overlay_model_gate_and_preview(app, endpoint):
    p = app
    url, calls = endpoint
    key = "fixture-only-collaboration"
    nav(p, "设置")
    p.locator("input[name=base_url]").fill(url)
    p.locator("input[name=model]").fill("mock-openai")
    p.locator("#model-settings [name=reasoning_effort]").select_option("medium", timeout=1800)
    p.locator("input[name=api_key]").fill(key)
    button(p, "测试协作").click()
    expect(p.locator(".da-connection-result")).to_contain_text("成功")
    button(p, "保存配置").click()
    expect(p.locator(".da-model-panel .da-tag")).to_have_text("已配置")
    if not button(p, "启动 SkyLive").is_visible():
        nav(p, "分析工作台")
    button(p, "启动 SkyLive").click()
    button(p, "展开 SkyLive").click()
    panel = p.get_by_role("region", name="实时协作")
    expect(panel).to_contain_text("mock-openai")
    expect(p.get_by_label("协作使用模型")).not_to_be_checked()
    assert len(calls) == 1
    button(p, "协作选项").click()
    p.get_by_label("协作使用模型").check()
    p.locator(".da-hit").first.click()
    expect(panel).to_contain_text("华东")
    ask(p, "怎么按渠道分组？")
    expect(p.locator(".da-basis [data-act=edit].da-co-target")).to_be_visible()
    expect(button(p, "预览结果")).not_to_be_visible()
    expect(panel.locator("[data-co=deselect]")).to_contain_text("华东")
    ask(p, "请把这个地区换成按渠道")
    expect(panel).to_contain_text("区域")
    button(p, "预览结果").click()
    expect(p.locator(".da-primary-number")).to_have_text("2,310,893")
    assert len(calls) == 3
    path, auth, body = calls[-1]
    assert path == "/v1/chat/completions" and auth == "Bearer " + key
    assert body["model"] == "mock-openai" and body["stream"]
    prompt = json.dumps(body["messages"], ensure_ascii=False)
    assert all(s not in prompt for s in ("2310893", "华东", "已支付", "订单号", key))
    assert '"selected"' in body["messages"][-1]["content"]
    ask(p, "哪个贡献最多")
    expect(panel).to_contain_text("42.79%")
    assert len(calls) == 4 and key not in p.content()
    assert all(req["reasoning_effort"] == "medium" for _, _, req in calls)
    shot(p, "collaboration-connected")
    nav(p, "追踪记录")
    expect(p.locator("#view")).to_contain_text("模型理解")
    expect(p.locator("#view")).to_contain_text("使用模型")


def test_mobile_and_direct_link(app):
    p = app
    p.set_viewport_size({"width": 390, "height": 844})
    p.goto(p.url.split("#")[0] + "#collaborate")
    p.reload()
    button(p, "展开 SkyLive").click()
    expect(p.get_by_label("协作指令", exact=True)).to_be_visible()
    single_input(p.get_by_role("region", name="实时协作"))
    button(p, "协作选项").click()
    button(p, "哪个区域营收最高？").click()
    field = p.get_by_label("协作指令", exact=True)
    field.press("Enter")
    expect(p.locator(".da-hit.da-co-mark")).to_have_count(1)
    assert p.evaluate("document.documentElement.scrollWidth<=390")
    shot(p, "collaboration-mobile")
    button(p, "结束协作").click()
    expect(p.locator(".da-hit.da-co-mark")).to_have_count(0)
