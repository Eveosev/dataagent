"""Drive the packaged UI against a test provider. Settings never use a project."""

from browser_ingestion import files
from browser_support import btn, field, page_for, serve, snap, submit
from browser_workspace import accept
from playwright.sync_api import expect
from test_connection import KEY, server

SOURCE = '{"events":[{"n":13},{"n":25}]}'
READ = 'records = json(text)["events"]\nheaders = ["数量"]\nrow = [record["n"]]'


def test_test_settings_then_model_error_and_recovery(tmp_path):
    with (
        server((200, "OK"), (401, "customer " + KEY), (200, "OK"), (200, READ)) as (config, calls),
        serve(tmp_path) as url,
        page_for(url) as p,
    ):
        btn(p, "设置").click()
        p.get_by_label("服务地址", exact=True).fill(config["base_url"])
        p.get_by_label("模型名称", exact=True).fill(config["model"])
        p.get_by_label("API Key", exact=True).fill(KEY)
        p.get_by_role("checkbox", name="保存在本机配置文件", exact=False).check()
        btn(p, "测试连接").click()
        expect(p.get_by_role("dialog")).to_contain_text("连接成功")
        assert len(calls) == 1 and "OK" in str(calls[0][2])
        assert not (tmp_path / "service" / "model.json").exists()
        p.get_by_label("模型名称", exact=True).fill("example-model")
        expect(p.get_by_role("dialog")).not_to_contain_text("连接成功")
        btn(p, "保存配置").click()
        expect(p.get_by_role("dialog")).to_have_count(0)
        files(p, {"台账.events": SOURCE})
        accept(p, 1)
        btn(p, "仅允许这一次").click()
        job = p.locator(".import-job")
        expect(job).to_contain_text("HTTP 401")
        expect(job).not_to_contain_text(KEY)
        expect(job).not_to_contain_text("customer")
        snap(p, "模型请求失败")
        btn(p, "模型设置").click()
        expect(p.get_by_role("checkbox", name="保存在本机配置文件", exact=False)).to_be_checked()
        expect(p.get_by_label("API Key", exact=True)).to_have_value("")
        p.get_by_label("API Key", exact=True).fill("use-new-key")
        btn(p, "测试连接").click()
        expect(p.get_by_role("dialog")).to_contain_text("连接成功")
        snap(p, "测试连接")
        assert (
            len(calls) == 3
            and calls[-1][1] == "Bearer use-new-key"
            and "events" not in str(calls[-1])
        )
        btn(p, "保存配置").click()
        expect(p.get_by_role("dialog")).to_have_count(0)
        expect(btn(p, "仅允许这一次")).to_be_visible()
        assert len(calls) == 3
        btn(p, "仅允许这一次").click()
        expect(job).to_have_count(0)
        assert len(calls) == 4 and calls[-1][1] == "Bearer use-new-key"
        btn(p, "新建任务").click()
        expect(p.locator(".empty-chat")).to_be_visible()
        submit(p, "@台账 数量合计")
        expect(p.locator(".single-number")).to_have_text("38")


def test_preview_routes_to_normal_task(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        files(p, {"试验.events": SOURCE})
        p.get_by_role("checkbox", name="预览后加入").click()
        btn(p, "在对话中处理").click()
        expect(p.get_by_role("dialog")).to_have_count(0)
        expect(btn(p, "按回复重试")).to_be_visible()
        expect(p.locator("[data-native-chat-prompt-editor]")).to_have_count(1)
        expect(p.locator(".question")).to_have_count(0)
        snap(p, "对话中处理")
        field(p).fill("按换行读取")
        field(p).press("Enter")
        expect(p.locator(".recovery")).to_contain_text("预览并确认")
        snap(p, "恢复后继续对话")
        btn(p, "预览资料").click()
        expect(p.get_by_role("dialog")).to_contain_text("试验")
        accept(p, 1)
        expect(p.locator(".tree")).to_contain_text("试验")
