"""Run explicitly with tests/browser.py. All model traffic stays on loopback."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import browser
import pytest
from browser import button, nav, shot
from playwright.sync_api import expect

app = browser.app
KEY = "fixture-only-key-81463"
MODEL = "fixture-chat"


@pytest.fixture(autouse=True)
def no_external_key(monkeypatch):
    # browser.app already removes the endpoint, model name and access token.
    monkeypatch.delenv("DATAAGENT_MODEL_KEY", raising=False)


@pytest.fixture
def provider():
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append((self.path, self.headers.get("Authorization"), body))
            msg = {"role": "assistant", "content": '{"op":"count","group":"区域"}'}
            base = {"id": "fixture", "model": MODEL, "created": 12345678}
            if self.path.endswith("/responses"):
                result = {
                    "status": "completed",
                    "output": [
                        {
                            "type": "message",
                            "role": "assistant",
                            "content": [{"type": "output_text", "text": msg["content"]}],
                        }
                    ],
                }
                mime = "application/json"
                data = json.dumps(result)
            elif body.get("stream"):
                base["object"] = "chat.completion.chunk"
                mime = "text/event-stream"
                data = ""
                for delta, finish in [(msg, None), ({}, "stop")]:
                    chunk = {"index": 0, "delta": delta, "finish_reason": finish}
                    data += "data: " + json.dumps(dict(base, choices=[chunk])) + "\n\n"
                data += "data: [DONE]\n\n"
            else:
                base["object"] = "chat.completion"
                mime = "application/json"
                choice = {"index": 0, "message": msg, "finish_reason": "stop"}
                data = json.dumps(dict(base, choices=[choice]))
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data.encode())))
            self.end_headers()
            self.wfile.write(data.encode())

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", requests
        finally:
            server.shutdown()
            thread.join()


def test_openai_shortcut_responses_and_default_effort(app, provider):
    p = app
    endpoint, requests = provider
    nav(p, "设置")
    form = p.locator("#model-settings")
    url = form.locator("input[name=base_url]")
    key = form.locator("input[name=api_key]")
    effort = form.locator("[name=reasoning_effort]")
    # A key entered before the URL may only follow the first selected address.
    key.fill("fixture-before-url")
    button(p, "填入 OpenAI 地址").click()
    expect(url).to_have_value("https://api.openai.com/v1")
    expect(form.locator(".da-endpoint")).to_contain_text(
        "https://api.openai.com/v1/chat/completions"
    )
    expect(key).to_have_value("fixture-before-url")
    url.fill(endpoint + "/responses")
    expect(key).to_have_value("")
    expect(form.locator(".da-endpoint")).to_contain_text(endpoint + "/responses")
    form.locator("[name=model]").fill(MODEL)
    key.fill(KEY)
    effort.select_option("xhigh")
    expect(p.locator(".da-model-panel .da-tag")).to_have_text("待保存")
    button(p, "测试连接").click()
    expect(form.get_by_role("status")).to_contain_text("连接成功", timeout=30000)
    effort.select_option("")
    button(p, "测试协作").click()
    expect(form.get_by_role("status")).to_contain_text("协作连接成功", timeout=30000)
    assert len(requests) == 2
    for path, auth, body in requests:
        assert path == "/v1/responses" and auth == f"Bearer {KEY}"
        assert body["model"] == MODEL and body["store"] is False and body["input"]
        assert "reasoning_effort" not in body and "messages" not in body
    assert requests[0][2]["reasoning"] == {"effort": "xhigh"}
    assert "reasoning" not in requests[1][2]
    p.set_viewport_size({"width": 390, "height": 844})
    expect(effort).to_be_visible()
    assert p.evaluate("document.documentElement.scrollWidth <= innerWidth")
    shot(p, "model-settings-mobile")


def test_model_settings(app, provider):
    p = app
    endpoint, requests = provider
    use_model = p.locator("#ask input[name=model]")
    url = p.locator("input[name=base_url]")
    model = p.locator("input[name=model]")
    key = p.locator("input[name=api_key]")
    remember = p.locator("input[name=remember]")
    effort = p.locator("#model-settings [name=reasoning_effort]")
    message = p.locator("#model-settings").get_by_role("status")
    status = p.locator(".da-model-panel .da-tag")

    def fill():
        url.fill(endpoint)
        model.fill(MODEL)
        key.fill(KEY)
        effort.select_option("high", timeout=1800)

    expect(use_model).not_to_be_visible()
    expect(p.locator(".rail-footer").get_by_role("link", name="设置")).to_be_visible()
    p.get_by_label("数据问题").fill("区域订单数")
    button(p, "配置模型").click()
    button(p, "返回工作台").click()
    expect(p.get_by_label("数据问题")).to_have_value("区域订单数")
    nav(p, "设置")
    expect(status).to_have_text("未配置")
    expect(key).to_have_attribute("type", "password")
    expect(remember).not_to_be_checked()
    expect(effort).to_have_value("", timeout=1800)
    shot(p, "model-settings")
    fill()
    expect(p.locator("#model-settings .da-endpoint")).to_contain_text(
        endpoint + "/chat/completions"
    )
    button(p, "测试连接").click()
    expect(message).to_contain_text("连接成功", timeout=30000)
    assert len(requests) == 1
    probe = json.dumps(requests[0][2]["messages"], ensure_ascii=False)
    assert "支付金额" not in probe and "SO-00001" not in probe

    # A successful probe alone must not activate the provider.
    p.reload()
    expect(status).to_have_text("未配置")
    expect(model).not_to_have_value(MODEL)
    expect(effort).to_have_value("")
    expect(key).to_have_value("")
    fill()
    remember.check()
    button(p, "保存配置").click()
    expect(message).to_contain_text("配置已保存")
    expect(key).to_have_value("")
    p.reload()
    expect(url).to_have_value(endpoint)
    expect(model).to_have_value(MODEL)
    expect(effort).to_have_value("high")
    expect(key).to_have_value("")
    expect(remember).to_be_checked()
    expect(status).to_have_text("已配置")
    assert KEY not in p.content()
    assert KEY not in p.evaluate("JSON.stringify([localStorage,sessionStorage])")
    nav(p, "分析工作台")
    expect(use_model).to_be_visible()
    expect(use_model).not_to_be_checked()

    question = "按区域统计订单数"
    p.get_by_label("数据问题").fill(question)
    use_model.check()
    button(p, "发送").click()
    expect(p.locator("#build select[name=op]")).to_have_value("count", timeout=30000)
    expect(p.locator("#build select[name=group]")).to_have_value("区域")
    expect(p.locator(".da-primary-number")).to_have_text("8,436,758")
    assert len(requests) == 2
    prompt = json.dumps(requests[1][2]["messages"], ensure_ascii=False)
    assert question in prompt and "支付金额" in prompt and "SO-00001" not in prompt
    for path, auth, body in requests:
        assert path == "/v1/chat/completions"
        assert auth == f"Bearer {KEY}" and body["model"] == MODEL
        assert body["reasoning_effort"] == "high"
    button(p, "运行分析").click()
    expect(p.locator(".da-primary-number")).to_have_text("1,728")

    # A changed endpoint must not inherit the saved API key, even for a probe.
    nav(p, "设置")
    key.fill("another-test-key")
    url.fill(endpoint.removesuffix("/v1") + "/other/v1")
    expect(key).to_have_value("")
    expect(remember).not_to_be_checked()
    button(p, "测试连接").click()
    expect(message).to_contain_text("连接成功", timeout=30000)
    assert len(requests) == 3
    assert requests[2][:2] == ("/other/v1/chat/completions", None)
    button(p, "清除配置").click()
    button(p, "确认清除").click()
    expect(status).to_have_text("未配置")
    p.reload()
    expect(model).not_to_have_value(MODEL)
    nav(p, "分析工作台")
    p.get_by_label("数据问题").fill("改为按渠道分组")
    expect(use_model).not_to_be_visible()
    button(p, "发送").click()
    expect(p.locator(".da-result h1")).to_contain_text("各渠道")
    assert len(requests) == 3


def test_phone_settings(app):
    p = app
    p.set_viewport_size({"width": 390, "height": 844})
    p.locator(".workspace-mobile-nav").get_by_role("link", name="设置", exact=True).click()
    expect(p.locator("input[name=api_key]")).to_be_visible()
    expect(button(p, "保存配置")).to_be_visible()
    assert p.evaluate("document.documentElement.scrollWidth<=390")
    shot(p, "model-settings-phone")
    button(p, "能力与版本").click()
    expect(p.get_by_text("Mint Host", exact=True)).to_be_visible()
    assert p.evaluate("document.documentElement.scrollWidth<=390")
