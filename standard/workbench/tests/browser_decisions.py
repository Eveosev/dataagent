"""Real renderer, API, SQLite store and local file readers, including a restart."""

from browser_ingestion import files
from browser_support import btn, page_for, serve, snap, submit
from browser_workspace import accept
from playwright.sync_api import expect

DATA = """电表编号|采集时间|读数 (kWh)
E-101|2026-11-01 00:00|00863.20
E-101|2026-11-01 00:15|00863.54
E-101|2026-11-01 00:30|00863.85
E-101|2026-11-01 00:45|00864.19"""


def test_import_uninterrupted_then_ask_and_reuse(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        files(p, {"网关记录.dat": DATA, "设备名录": "电表编号|站点\nE-101|中心站\nE-102|南站"})
        accept(p, 2)
        expect(p.locator(".import-job")).to_have_count(0)
        expect(p.locator(".asset-node")).to_have_count(2)
        expect(p.locator("body")).not_to_contain_text("补充说明")
        expect(p.locator("body")).not_to_contain_text("累计读数")
        snap(p, "导入后")
        btn(p, "新建任务").click()
        expect(p.locator(".empty-chat")).to_be_visible()
        submit(p, "@网关记录 查看前 4 行原始记录")
        expect(p.locator(".response.sample")).to_contain_text("00863.54")
        expect(p.locator(".reading-question")).to_have_count(0)
        submit(p, "计算 00:00 到 00:15 的用电量")
        expect(p.locator(".reading-question")).to_contain_text("读数 (kWh)")
        snap(p, "计算时确认")
        btn(p, "累计读数").click()
        expect(p.locator(".reading-result")).to_contain_text("0.34 kWh")
        expect(p.locator(".reading-result")).to_contain_text("已保存项目口径")
        btn(p, "查看口径").click()
        expect(p.locator(".reading-rules")).to_contain_text("累计读数")
        snap(p, "确认后")
    with serve(tmp_path) as url, page_for(url) as p:
        btn(p, "新建任务").click()
        expect(p.locator(".empty-chat")).to_be_visible()
        submit(p, "@网关记录 计算 00:15 到 00:30 的用电量")
        expect(p.locator(".reading-result")).to_contain_text("0.31 kWh")
        expect(p.locator(".reading-result")).to_contain_text("沿用项目口径")
        expect(p.locator(".reading-question")).to_have_count(0)
        btn(p, "查看口径").click()
        snap(p, "新任务复用")
        btn(p, "修改").click()
        btn(p, "改为时段用量").click()
        expect(p.locator(".reading-rules")).to_contain_text("时段用量")
        expect(p.locator(".reading-result")).to_contain_text("0.31 kWh")
        submit(p, "@网关记录 计算 00:15 到 00:30 的用电量")
        expect(p.locator(".reading-result").last).to_contain_text("863.85 kWh")
        btn(p, "修改").click()
        btn(p, "清除口径").click()
        expect(p.locator(".reading-rules")).to_have_count(0)
        submit(p, "@网关记录 计算前 15 分钟的用电量")
        btn(p, "先不算").click()
        expect(p.locator(".reading_skipped")).to_be_visible()
        submit(p, "@网关记录 计算前 15 分钟的用电量")
        expect(p.locator(".reading-question .decision-actions")).to_be_visible()
        submit(p, "这是累计读数")
        expect(p.locator(".reading-result").last).to_contain_text("0.34 kWh")


def test_date_meaning_at_analysis_time(tmp_path):
    export = "下单日期,发货日期,件数\n2026-08-30,2026-09-01,15\n2026-09-01,2026-09-02,30"
    with serve(tmp_path) as url, page_for(url) as p:
        files(p, {"订单明细.export": export})
        accept(p, 1)
        expect(p.locator(".tree")).to_contain_text("订单明细")
        btn(p, "新建任务").click()
        expect(p.locator(".empty-chat")).to_be_visible()
        submit(p, "@订单明细 件数合计")
        expect(p.locator(".response.analysis")).to_contain_text("45")
        submit(p, "按月统计件数合计")
        expect(p.locator(".date_question")).to_contain_text("多个日期字段")
        snap(p, "选择统计日期")
        btn(p, "发货日期").click()
        expect(p.locator(".analysis").last).to_contain_text("已保存项目口径")
        summary = p.locator(".analysis").last.locator(":scope > p").first
        expect(summary).to_have_text("2026-09 的件数合计为 45。")
        btn(p, "查看口径").click()
        expect(p.locator(".reading-rules")).to_contain_text("发货日期")
        btn(p, "新建任务").click()
        expect(p.locator(".empty-chat")).to_be_visible()
        submit(p, "@订单明细 按月统计记录数")
        expect(p.locator(".analysis")).to_contain_text("沿用项目口径")
        snap(p, "沿用统计日期")
