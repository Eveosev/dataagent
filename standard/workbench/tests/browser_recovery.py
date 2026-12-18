"""Reading hints use the task composer but never its persisted draft or model context."""

from browser_ingestion import files, model_service
from browser_support import btn, field, page_for, serve, snap
from browser_workspace import accept
from playwright.sync_api import expect


def enter(p):
    btn(p, "新建任务").click()
    expect(p.locator(".empty-chat")).to_be_visible()
    field(p).fill("保留普通任务的草稿")
    files(p, {"导出记录.dat": '{"events":[{"value":11},{"value":15}]}'})
    accept(p, 1)
    btn(p, "只在本机处理").click()
    btn(p, "在对话中处理").click()
    expect(p.locator(".recovery")).to_be_visible()
    expect(p.locator(".dock [data-native-chat-prompt-editor]")).to_have_count(1)
    expect(p.locator(".recovery input, .recovery form, .question")).to_have_count(0)
    expect(field(p)).to_have_text("")


def test_local_hints_reuse_task_composer_and_preserve_analysis_draft(tmp_path):
    with model_service() as (env, seen), serve(tmp_path, env) as url, page_for(url) as p:
        enter(p)
        snap(p, "本机读取对话")
        field(p).fill("按换行读取")
        btn(p, "按回复重试").click()
        expect(p.locator(".recovery")).to_contain_text("可以继续分析")
        expect(p.locator(".question")).to_have_text("按换行读取")
        expect(field(p)).to_have_text("保留普通任务的草稿")
        expect(btn(p, "发送问题")).to_be_visible()
        assert not seen


def test_hint_newline_escape_and_retry(tmp_path):
    with model_service() as (env, seen), serve(tmp_path, env) as url, page_for(url) as p:
        enter(p)
        field(p).fill("未发送")
        field(p).press("Shift+Enter")
        expect(p.locator(".question")).to_have_count(0)
        field(p).press("Escape")
        expect(field(p)).to_have_text("保留普通任务的草稿")
        btn(p, "在对话中处理").click()
        expect(btn(p, "按回复重试")).to_be_visible()
        field(p).fill("按换行读取")
        field(p).press("Enter")
        expect(p.locator(".recovery")).to_contain_text("可以继续分析")
        expect(field(p)).to_have_text("保留普通任务的草稿")
        assert not seen


def test_retry_isolated_across_tasks_and_never_becomes_analysis(tmp_path):
    with model_service() as (env, seen), serve(tmp_path, env) as url, page_for(url) as p:
        enter(p)
        captured = []
        p.on("request", lambda req: captured.append((req.url, req.post_data or "")))
        field(p).fill("私有提示语")
        btn(p, "新建任务").click()
        expect(btn(p, "发送问题")).to_be_visible()
        expect(field(p)).to_have_text("")
        field(p).fill("另一个任务")
        p.locator("[role=tab]").nth(1).click()
        expect(field(p)).to_have_text("私有提示语")
        field(p).press("Enter")
        expect(p.locator(".question")).to_have_text("私有提示语")
        expect(btn(p, "按换行读取")).to_be_visible()
        expect(field(p)).to_have_text("")
        btn(p, "按换行读取").click()
        expect(p.locator(".recovery")).to_contain_text("可以继续分析")
        expect(field(p)).to_have_text("保留普通任务的草稿")
        assert not seen
        assert not any(
            "私有提示语" in body for url, body in captured if not url.endswith("/prepare")
        )
