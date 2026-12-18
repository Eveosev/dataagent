"""Drive the real task UI and local service with an isolated model and workspace."""

import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

from browser_support import btn, field, page_for, serve, snap, submit
from browser_workspace import accept, files
from playwright.sync_api import expect
from test_connection import KEY, server

COMPLETED = '.response.assistant[data-status="completed"]'
STOPPED = '.response.assistant[data-status="stopped"]'


def model_env(config):
    return {
        "DATAAGENT_MODEL_URL": config["base_url"],
        "DATAAGENT_MODEL": config["model"],
        "DATAAGENT_MODEL_KEY": config["api_key"],
    }


@contextmanager
def streaming_model():
    """Leave the first HTTP stream open until the client closes its end."""
    calls, disconnected = [], Event()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            calls.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            first = len(calls) == 1
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            text = "先明确**听众**" if first else "今天我们一起讨论园区指引。"
            event = {"choices": [{"delta": {"content": text}}]}
            self.wfile.write(("data: " + json.dumps(event, ensure_ascii=False) + "\n\n").encode())
            if first:
                self.connection.settimeout(12)
                if not self.connection.recv(1):
                    disconnected.set()
            else:
                self.wfile.write(b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n')
                self.wfile.write(b"data: [DONE]\n\n")

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as host:
        thread = Thread(target=host.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        try:
            yield (
                {
                    "base_url": f"http://127.0.0.1:{host.server_port}/v1",
                    "model": "draft-model",
                    "api_key": KEY,
                },
                calls,
                disconnected,
            )
        finally:
            host.shutdown()
            thread.join()


def test_empty_project_stream_stop_retry_and_reopen(tmp_path):
    question = "请帮我写一句简短的会议开场白。"
    with streaming_model() as (config, calls, disconnected):
        env = model_env(config)
        with serve(tmp_path, env) as url, page_for(url) as p:
            btn(p, "新建任务").click()
            expect(p.locator(".empty-chat")).to_be_visible()
            expect(p.locator(".model-choice")).to_have_text(config["model"])
            submit(p, question)
            # No end marker has been sent. A buffered response cannot satisfy this check.
            expect(p.locator(".response.streaming strong")).to_have_text("听众")
            expect(p.locator(".question")).to_have_count(1)
            expect(field(p)).to_have_text("")
            snap(p, "空项目流式对话")
            btn(p, "停止生成").click()
            expect(p.locator(STOPPED)).to_be_visible()
            assert disconnected.wait(2)
            assert len(calls) == 1 and calls[0]["stream"] is True
            expect(p.locator(".response.streaming")).to_have_count(0)
            btn(p, "重试").click()
            expect(p.locator(COMPLETED)).to_contain_text("今天我们一起讨论园区指引。")
            expect(p.locator(".response.clarify")).to_have_count(0)
            assert len(calls) == 2 and all(question in str(c["messages"]) for c in calls)
            # Wait for a real layout save so opening a fresh browser can recover this task.
            with p.expect_response(
                lambda response: (
                    response.url.endswith("/layout")
                    and "草稿留到稍后再发" in (response.request.post_data or "")
                )
            ):
                field(p).fill("草稿留到稍后再发")
            snap(p, "停止后重试")

        with serve(tmp_path, env) as url, page_for(url) as p:
            expect(p.locator(STOPPED)).to_have_count(1)
            expect(p.locator(COMPLETED)).to_contain_text("今天我们一起讨论园区指引。")
            expect(field(p)).to_contain_text("草稿留到稍后再发")
            assert len(calls) == 2
            submit(p, "继续写下一句。")
            expect(p.locator(COMPLETED)).to_have_count(2)
            assert len(calls) == 3
            messages = str(calls[-1]["messages"])
            assert all(s in messages for s in (question, "园区指引", "继续写下一句"))
            assert "草稿留到稍后再发" not in messages


def test_unrelated_chat_keeps_assets_local_and_tasks_separate(tmp_path):
    with (
        server((200, "用一句话概括主题。"), (200, "周末见。")) as (config, calls),
        serve(tmp_path, model_env(config)) as url,
        page_for(url) as p,
    ):
        files(p, {"值班表.csv": "排班编号,时长\nPRIVATE-X1,2\nPRIVATE-X2,3"})
        accept(p, 1)
        btn(p, "新建任务").click()
        submit(p, "演讲开头如何吸引听众？")
        expect(p.locator(COMPLETED)).to_contain_text("用一句话概括主题。")
        expect(p.locator(".response.analysis, .response.clarify")).to_have_count(0)
        submit(p, "@值班表 时长合计")
        expect(p.locator(".single-number")).to_have_text("5")
        assert len(calls) == 1
        btn(p, "新建任务").click()
        expect(p.locator(".empty-chat")).to_be_visible()
        submit(p, "给朋友发条周末见面的短消息。")
        expect(p.locator(COMPLETED)).to_contain_text("周末见。")
        assert len(calls) == 2
        assert "演讲开头" not in str(calls[-1][2]) and "概括主题" not in str(calls[-1][2])
        for _, _, body in calls:
            assert "PRIVATE-X" not in str(body) and "排班编号" not in str(body)
        snap(p, "项目内独立对话")


def test_failed_provider_reply_offers_settings_and_retries_without_secret(tmp_path):
    with (
        server((401, "private " + KEY), (200, "请求已恢复。")) as (config, calls),
        serve(tmp_path, model_env(config)) as url,
        page_for(url) as p,
    ):
        btn(p, "新建任务").click()
        submit(p, "给这次讨论拟一个标题。")
        failed = p.locator('.response.assistant[data-status="failed"]')
        expect(failed).to_contain_text("401")
        expect(failed).not_to_contain_text(KEY)
        expect(failed).not_to_contain_text("private")
        expect(btn(p, "模型设置")).to_be_visible()
        btn(p, "重试").click()
        expect(p.locator(COMPLETED)).to_contain_text("请求已恢复。")
        assert len(calls) == 2


def test_unconfigured_chat_retries_after_setting_model_without_upload(tmp_path):
    with (
        server((200, "可以，先确定要解决的问题。")) as (config, calls),
        serve(tmp_path) as url,
        page_for(url) as p,
    ):
        btn(p, "新建任务").click()
        submit(p, "我想策划一次工作坊，你有什么建议？")
        expect(p.locator('.response.assistant[data-status="failed"]')).to_contain_text("配置")
        expect(p.locator(".response.clarify")).to_have_count(0)
        btn(p, "配置模型").click()
        p.get_by_label("服务地址", exact=True).fill(config["base_url"])
        p.get_by_label("模型名称", exact=True).fill(config["model"])
        p.get_by_label("API Key", exact=True).fill(KEY)
        btn(p, "保存配置").click()
        expect(p.get_by_role("dialog")).to_have_count(0)
        assert not calls
        btn(p, "重试").click()
        expect(p.locator(COMPLETED)).to_contain_text("可以，先确定要解决的问题。")
        assert len(calls) == 1 and "工作坊" in str(calls[0][2]["messages"])
