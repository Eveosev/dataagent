"""Run explicitly. Workbook, fake provider and workspace all stay on loopback."""

import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import browser
import pytest
from browser import button, close, shot
from playwright.sync_api import expect
from test_explore import mixed, plan

app = browser.app


def choose(page):
    page.locator("input[type=file]").set_input_files(
        {
            "name": "区域销售.xlsx",
            "mimeType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "buffer": mixed(),
        }
    )


def test_review_workbook_and_override_without_model(app):
    p = app
    button(p, "导入数据").click()
    expect(p.locator("#drawer")).not_to_contain_text("保留单张工作表")
    choose(p)
    expect(p.locator("#drawerTitle")).to_have_text("探索工作簿")
    expect(p.locator(".da-explore")).to_contain_text("B5:D9")
    expect(p.locator(".da-explore")).not_to_contain_text("hidden-secret")
    shot(p, "explore-local")
    p.get_by_label("数据区域", exact=True).fill("B5:D8")
    button(p, "更新预览").click()
    expect(p.locator(".da-explore")).to_contain_text("已按你的设置调整")
    p.set_viewport_size({"width": 390, "height": 844})
    expect(button(p, "导入 2 个区域")).to_be_visible()
    shot(p, "explore-mobile")
    assert p.locator(".drawer-content").evaluate("el=>el.scrollWidth<=el.clientWidth+1")
    p.set_viewport_size({"width": 1440, "height": 900})
    button(p, "导入 2 个区域").click()
    expect(p.locator(".da-facts")).to_contain_text("华南")
    expect(p.locator(".da-facts")).to_contain_text("2 行")
    expect(p.locator(".da-source-choice")).to_have_count(3)
    p.locator(".da-source-choice").filter(has_text="总览").click()
    expect(p.locator(".da-facts")).to_contain_text("总览")
    expect(p.locator(".da-facts")).to_contain_text("1 行")
    p.locator(".da-page-title").get_by_role("button", name="导入数据").click()
    choose(p)
    expect(p.locator("#drawerTitle")).to_have_text("探索工作簿")
    with p.expect_response(lambda r: "/api/workbooks/" in r.url and r.request.method == "DELETE"):
        close(p)
    assert len(p.request.get(p.url.split("#")[0] + "api/workspace").json()["sources"]) == 3


def test_keep_local_preview_after_unavailable_model_and_use_sum_hint(app):
    p = app
    assert p.request.post(
        p.url.split("#")[0] + "api/settings/model",
        data={"base_url": "http://127.0.0.1:1/v1", "model": "offline-test"},
    ).ok
    p.reload()
    button(p, "导入数据").click()
    choose(p)
    expect(p.locator(".da-explore")).to_contain_text("可能重复")
    button(p, "AI 探索").click()
    expect(p.locator(".da-x-status.error")).to_contain_text("预览")
    expect(p.get_by_label("数据区域", exact=True)).to_have_value("B5:D9")
    button(p, "排除末行").click()
    expect(p.get_by_label("数据区域", exact=True)).to_have_value("B5:D8")
    expect(p.locator(".da-x-omitted")).to_contain_text("汇总")
    button(p, "导入 2 个区域").click()
    expect(p.locator(".da-facts")).to_contain_text("2 行")


@pytest.fixture
def explorer():
    received = []
    actions = [{"action": "check_total", "sheet": 3, "range": "C6:C9"}, plan()]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            received.append(
                (self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            )
            msg = json.dumps(actions[min(len(received) - 1, len(actions) - 1)], ensure_ascii=False)
            if self.path.endswith("responses"):
                result = {
                    "status": "completed",
                    "output": [
                        {
                            "type": "message",
                            "role": "assistant",
                            "content": [{"type": "output_text", "text": msg}],
                        }
                    ],
                }
            else:
                result = {
                    "choices": [
                        {
                            "index": 0,
                            "message": {"role": "assistant", "content": msg},
                            "finish_reason": "stop",
                        }
                    ]
                }
            body = json.dumps(result).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/v1", received
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.parametrize("suffix", ["", "/responses"])
def test_upload_and_explore_with_configured_model(app, explorer, suffix):
    p = app
    endpoint, received = explorer
    assert p.request.post(
        p.url.split("#")[0] + "api/settings/model",
        data={"base_url": endpoint + suffix, "model": "探索测试", "reasoning_effort": "medium"},
    ).ok
    p.reload()
    button(p, "导入数据").click()
    p.get_by_label("上传时用 AI 探索 Excel").check()
    p.get_by_label("分析目标").fill("各客户的实际金额是多少")
    shot(p, "explore-import")
    choose(p)
    expect(p.locator(".da-explore")).to_contain_text("按客户分析可使用华南明细")
    assert len(received) == 2
    assert "实际金额" in str(received) and "保密客户" not in str(received)
    path, body = received[-1]
    assert path == "/v1" + (suffix or "/chat/completions")
    assert (body["reasoning"]["effort"] if suffix else body["reasoning_effort"]) == "medium"
    expect(p.get_by_label("数据区域", exact=True)).to_have_value("B5:D8")
    shot(p, "explore-ai")
    p.set_viewport_size({"width": 390, "height": 844})
    shot(p, "explore-ai-mobile")
    assert p.locator(".drawer-content").evaluate("el=>el.scrollWidth<=el.clientWidth+1")
    p.set_viewport_size({"width": 1440, "height": 900})
    button(p, "导入 2 个区域").click()
    expect(p.locator(".da-facts")).to_contain_text("2 行")
    shot(p, "explore-sources")
    p.reload()
    expect(p.locator(".da-workbook")).to_contain_text("排除最后的合计行")
    button(p, "按客户看金额合计").click()
    expect(p.get_by_label("数据问题")).to_have_value("按客户看金额合计")
    button(p, "发送").click()
    expect(p.locator(".da-primary-number")).to_have_text("75", timeout=30000)
    assert len(received) == 2
    shot(p, "explore-result")


def test_configure_after_upload_explore_without_sending_before_consent(app, explorer):
    p = app
    endpoint, requests = explorer
    button(p, "导入数据").click()
    choose(p)
    with p.expect_popup() as event:
        p.get_by_role("link", name="配置模型 API").click()
    settings = event.value
    expect(settings.locator("#model-settings")).to_be_visible()
    settings.locator("#model-settings [name=base_url]").fill(endpoint)
    settings.locator("#model-settings [name=model]").fill("导入时配置")
    button(settings, "保存配置").click()
    expect(settings.locator(".da-model-panel .da-tag")).to_have_text("已配置")
    settings.close()
    p.bring_to_front()
    button(p, "刷新配置").click()
    expect(p.locator(".da-x-goal")).to_contain_text("导入时配置")
    assert not requests
    p.get_by_label("分析目标").fill("不要重复计算合计")
    button(p, "AI 探索").click()
    expect(p.get_by_label("数据区域", exact=True)).to_have_value("B5:D8")
    assert len(requests) == 2 and "保密客户" not in str(requests)
    button(p, "恢复本地识别").click()
    expect(p.get_by_label("数据区域", exact=True)).to_have_value("B5:D9")
    close(p)
