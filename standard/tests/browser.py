"""End-to-end browser checks. Run explicitly with the command in README."""

import os
import subprocess
import sys
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

BASE = Path(__file__).resolve().parents[1]


@pytest.fixture
def app(tmp_path):
    exe = os.environ.get("DATAAGENT_TEST_LAUNCHER")
    command = [exe] if exe else [sys.executable, "-m", "dataagent_standard"]
    with subprocess.Popen(
        command + ["--home", str(tmp_path / "private"), "--port", "0"],
        cwd=BASE,
        stdout=subprocess.PIPE,
        text=True,
        env={
            k: v
            for k, v in os.environ.items()
            if k != "DATAAGENT_ACCESS_TOKEN"
            and not k.startswith(("DATAAGENT_DUPLEX_", "DATAAGENT_MODEL"))
        },
    ) as proc:
        try:
            link = proc.stdout.readline().strip().split()[-1]
            with sync_playwright() as manager:
                engine = os.getenv("DA_BROWSER", "chromium")
                channel = os.getenv("DA_BROWSER_CHANNEL")
                b = (
                    getattr(manager, engine).launch(channel=channel)
                    if channel
                    else getattr(manager, engine).launch()
                )
                page = b.new_page(
                    viewport={"width": 1440, "height": 900}, locale="zh-CN", accept_downloads=True
                )
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on(
                    "console", lambda m: errors.append(m.text[:120]) if m.type == "error" else None
                )
                page.set_default_timeout(7000)
                page.goto(link)
                expect(page.locator(".da-primary-number")).to_have_text("8,436,758", timeout=30000)
                assert "access=" not in page.url
                yield page
                assert not errors, errors
                b.close()
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()


def shot(page, name):
    if target := os.environ.get("DATAAGENT_SCREENSHOTS"):
        path = Path(target) / f"{name}.png"
        path.parent.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=path, animations="disabled")


def button(p, text):
    return p.get_by_role("button", name=text, exact=True)


def close(page):
    button(page, "关闭抽屉").click()
    expect(page.locator("#drawer")).not_to_be_visible()


def nav(page, label):
    page.locator(".rail").get_by_role("link", name=label, exact=True).click()


def test_workbench(app):
    p = app
    expect(p.locator(".da-hit")).to_have_count(6)
    shot(p, "workbench")
    p.locator(".da-hit").first.click()
    expect(p.locator("#drawer")).to_contain_text("华东")
    close(p)
    button(p, "SQL").click()
    expect(p.locator("#drawer")).to_contain_text("GROUP BY 1")
    close(p)
    button(p, "明细").click()
    expect(p.locator("#drawer")).to_contain_text("405")
    shot(p, "trace")
    button(p, "下一页").click()
    expect(p.locator(".da-paging")).to_contain_text("21 – 40")
    close(p)
    button(p, "表格").click()
    expect(p.locator(".da-chart .da-grid")).to_contain_text("2,310,893")
    button(p, "折线图").click()
    expect(p.locator(".da-plot .trend")).to_have_count(2)
    button(p, "改为按渠道分组").click()
    expect(p.locator(".da-result h1")).to_have_text("各渠道营收")
    expect(p.locator(".da-hit")).to_have_count(3)
    button(p, "采用结果").click()
    button(p, "打开结果画布").click()
    expect(p.locator(".da-map-card")).to_have_count(2)
    button(p, "放大").click()
    shot(p, "map")
    expect(p.locator("#drawerTitle")).to_have_text("结果画布")
    close(p)
    button(p, "加入看板").click()
    expect(button(p, "移出看板")).to_be_visible()
    nav(p, "收藏看板")
    expect(p.locator(".da-boards")).to_contain_text("各渠道营收")
    button(p, "打开分析").click()
    button(p, "导出").click()
    with p.expect_download() as event:
        p.get_by_role("link", name="HTML 报告").click()
    assert "8,436,758" in event.value.path().read_text()
    close(p)
    p.get_by_label("数据问题").fill("能预测明年利润吗")
    button(p, "发送").click()
    expect(p.locator("#build")).to_contain_text("尚未明确")
    close(p)
    nav(p, "业务口径")
    button(p, "运行评测").click()
    expect(p.locator(".da-stack")).to_contain_text("一致")
    button(p, "导出知识包").click()
    with p.expect_download() as event:
        p.get_by_role("link", name="下载 Skills 压缩包").click()
    assert event.value.path().read_bytes()[:2] == b"PK"
    close(p)


def test_large_excel_upload_and_analysis(app, tmp_path):
    from workbook_fixture import write_large_book

    p = app
    filename = write_large_book(tmp_path / "年度订单.XLSX")
    button(p, "导入数据").click()
    p.locator("input[type=file]").set_input_files(filename)
    expect(p.locator(".da-source-layout")).to_contain_text("年度订单.XLSX", timeout=60000)
    expect(p.locator(".da-facts")).to_contain_text("12,000 行")
    button(p, "开始分析").click()
    p.get_by_label("数据问题").fill("按区域看金额合计")
    button(p, "发送").click()
    expect(p.locator(".da-primary-number")).to_have_text("12,006", timeout=30000)
    p.reload()
    expect(p.locator(".da-primary-number")).to_have_text("12,006", timeout=30000)


def test_upload_edit_and_confirm(app):
    p = app
    button(p, "导入数据").click()
    p.locator("input[type=file]").set_input_files(
        {
            "name": "客户.csv",
            "mimeType": "text/csv",
            "buffer": "区域,金额\n华南,12\n华东,30\n".encode(),
        }
    )
    expect(p.locator(".da-source-layout")).to_contain_text("客户.csv")
    shot(p, "sources")
    button(p, "开始分析").click()
    p.get_by_label("数据问题").fill("按区域看金额合计")
    button(p, "发送").click()
    expect(p.locator(".da-primary-number")).to_have_text("42")
    button(p, "编辑条件").click()
    p.locator("select[name=op]").select_option("avg")
    shot(p, "editor")
    button(p, "运行分析").click()
    expect(p.locator(".da-primary-number")).to_have_text("21")
    button(p, "确认口径").click()
    p.locator("input[name=name]").fill("平均单价")
    p.locator("input[name=unit]").fill("元")
    p.locator("textarea[name=note]").fill("按地区汇总，空值不参与计算。")
    button(p, "确认并保存").click()
    expect(button(p, "已确认口径")).to_be_visible()
    p.reload()
    expect(p.locator(".da-result h1")).to_contain_text("平均单价")
    nav(p, "业务口径")
    shot(p, "metrics")
    button(p, "撤销").click()
    button(p, "确认撤销").click()
    expect(p.locator(".da-page")).to_contain_text("尚无已确认口径")
    p.locator("#source-select").select_option(label="示例订单.csv")
    expect(p.locator(".da-rule")).to_contain_text("营收")


def test_phone(app):
    p = app
    p.set_viewport_size({"width": 390, "height": 844})
    expect(p.locator(".workspace-mobile-nav")).to_be_visible()
    expect(p.locator(".da-result")).to_be_visible()
    assert p.evaluate("document.documentElement.scrollWidth<=390")
    shot(p, "phone")
    button(p, "对话").click()
    # Live follow-ups stay within the current quarter; ordinary analyses can start fresh.
    p.get_by_label("数据问题").fill("按月看营收趋势")
    button(p, "发送").click()
    expect(p.locator(".da-hit")).to_have_count(3)
    button(p, "回退").click()
    expect(p.locator(".da-hit")).to_have_count(6)
    button(p, "对话").click()
    p.get_by_label("实时预览").uncheck()
    p.get_by_label("数据问题").fill("按月看营收趋势")
    button(p, "发送").click()
    expect(p.locator(".da-plot .trend")).to_have_count(1)
    expect(p.locator(".da-hit")).to_have_count(12)
    button(p, "示例口径").click()
    expect(p.locator("#drawer")).to_be_visible()
    close(p)
    p.locator(".workspace-mobile-nav").get_by_role("link", name="数据来源").click()
    expect(p.locator(".da-source-layout")).to_be_visible()
    assert p.evaluate("document.documentElement.scrollWidth<=390")
