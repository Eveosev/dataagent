"""Work through the UI as an analyst. Fixtures are independent of the bundled example projects."""

from io import BytesIO

import pytest
from browser_support import btn, example, field, page_for, pick, serve, snap, submit, tap
from openpyxl import Workbook
from playwright.sync_api import expect
from test_lineage import BASE, REF


def files(p, contents, *, fde=False):
    if fde:
        btn(p, "探查资料 · FDE Harness").click()
    else:
        btn(p, "导入项目资料").click()
    p.get_by_role("checkbox", name="预览后加入", exact=True).check()
    chooser = p.get_by_label("选择本机文件")
    chooser.set_input_files(
        [
            {
                "name": k,
                "mimeType": "application/octet-stream",
                "buffer": v.encode() if isinstance(v, str) else v,
            }
            for k, v in contents.items()
        ]
    )


def accept(p, n):
    btn(p, f"加入项目 · {n} 项").click()
    expect(p.get_by_role("dialog")).to_have_count(0)


def confirm(p):
    expect(p.locator(".audit.pass")).to_contain_text("4 / 4")
    p.locator(".confirm-check input").check()
    btn(p, "确认关联").click()
    expect(p.get_by_role("dialog")).to_have_count(0)


def new_project(p, name):
    btn(p, "新建项目").click()
    p.locator("[role=dialog] input").fill(name)
    btn(p, "创建项目").click()
    expect(p.locator(".start-here")).to_contain_text(name)


def test_upload_relations_proof_and_versioned_result(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        snap(p, "新项目")
        new_project(p, "航段观测")
        files(p, {"航段读数.csv": BASE, "机型对照.csv": REF})
        accept(p, 2)
        expect(p.locator(".asset-node")).to_have_count(2)
        expect(p.locator(".wire.candidate")).to_have_count(1)
        btn(p, "新建任务").click()
        f = field(p)
        f.click()
        p.keyboard.insert_text("@航段")
        expect(p.locator("[role=option]")).to_have_count(1)
        f.press("Enter")
        expect(p.locator(".mention")).to_have_count(1)
        p.keyboard.insert_text(" @机型")
        f.press("Enter")
        expect(p.locator(".mention")).to_have_count(2)
        p.keyboard.insert_text(" 按制造方里程合计")
        snap(p, "引用资料")
        f.press("Enter")
        expect(p.locator(".response.clarify")).to_contain_text("核对")
        btn(p, "核对关联").click()
        snap(p, "核对关系")
        confirm(p)
        btn(p, "关联已确认，继续分析").click()
        result = p.locator(".response.analysis").first
        expect(result.locator(".bars").first).to_contain_text("28")
        name = p.locator("[role=tab][aria-selected=true]").get_attribute("aria-label")
        result.locator(".bars button").first.click()
        proof = p.locator(".evidence-list")
        expect(proof).to_contain_text("F1")
        expect(proof).to_contain_text("F4")
        expect(proof).to_contain_text("一厂")
        snap(p, "双表证据")
        result.get_by_text("保存为成果").click()
        p.locator("[role=dialog] input").fill("分厂里程")
        btn(p, "保存").click()
        expect(p.get_by_role("dialog")).to_have_count(0)
        btn(p, "新建对话").first.click()
        expect(p.locator(".empty-chat")).to_be_visible()
        submit(p, "@分厂里程 查看原结果")
        expect(p.locator(".response").last).to_contain_text("28")
        files(p, {"航段读数.csv": BASE.replace(",10,", ",30,")})
        p.get_by_label("同名处理").select_option("replace")
        accept(p, 1)
        expect(p.locator(".wire.candidate")).to_have_count(1)
        pick(p, name)
        expect(p.locator(".response.analysis").first).to_contain_text("来源或关系已变化")
        p.locator(".response.analysis").first.locator(".bars button").first.click()
        expect(proof).to_contain_text("10")
        btn(p, "用最新版本重算").click()
        expect(p.locator(".response").last).to_contain_text("核对")
        p.locator(".response").last.get_by_text("核对关联").click()
        confirm(p)
        p.locator(".response").last.get_by_text("关联已确认，继续分析").click()
        expect(p.locator(".response.analysis").last.locator(".bars")).to_contain_text("48")
        p.locator(".response.analysis").last.locator(".bars button").first.click()
        expect(proof).to_contain_text("30")
        snap(p, "来源更新")
        with p.expect_download() as download:
            p.locator(".response.analysis").last.get_by_role("button", name="导出结果").click()
        assert "一厂,48" in download.value.path().read_text(encoding="utf-8-sig")
        p.wait_for_timeout(320)
    with serve(tmp_path) as second, page_for(second) as p:
        expect(p.locator(".response.analysis")).to_have_count(2)
        expect(p.locator(".response.analysis").first.locator(".bars")).to_contain_text("28")
        expect(p.locator(".response.analysis").last.locator(".bars")).to_contain_text("48")


def test_fde_fields_sql_document_and_duplicate_guard(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        files(p, {"航段读数.csv": BASE})
        accept(p, 1)
        files(
            p,
            {
                "机型对照.csv": "机型,制造方,备注,保密\nA,一厂,正常,HIDE\nB,二厂,正常,HIDE\nA,一厂,缺失,HIDE",
                "作业手册.md": "# 作业手册\n只保留已采集的载荷。\n核对机型。",
                "维修档案.sql": "CREATE TABLE tests (部门号 integer, 机型 varchar(14), 进度 FLOAT);",
            },
            fde=True,
        )
        p.get_by_role("checkbox", name="保密").uncheck()
        snap(p, "授权范围")
        btn(p, "授权并探查 3 项").click()
        expect(p.locator(".staged")).to_have_count(3)
        assert "HIDE" not in p.get_by_role("dialog").inner_text()
        accept(p, 3)
        expect(p.locator("[data-node]")).to_have_count(4)
        expect(p.locator(".asset-node.structure")).to_contain_text("维修档案")
        btn(p, "新建任务").click()
        submit(p, "@航段读数 @机型对照 按制造方里程合计")
        btn(p, "核对关联").click()
        expect(p.locator(".audit.fail")).to_contain_text("重复")
        expect(btn(p, "确认关联")).to_be_disabled()
        snap(p, "阻止重复关联")
        btn(p, "取消").click()
        submit(p, "@作业手册 查找「载荷」")
        p.locator(".quote").first.click()
        expect(p.locator(".inspector")).to_contain_text("核对机型")
        snap(p, "引文定位")
        submit(p, "@机型对照 记录数")
        expect(p.locator(".single-number")).to_contain_text("3")
        p.locator(".response").last.locator(".answer-refs button").first.click()
        btn(p, "撤销本项目访问").click()
        p.locator("[role=dialog] button.primary").click()
        expect(p.locator(".response.blocked").last).to_contain_text("访问已受限")
        expect(p.locator(".single-number")).to_have_count(0)


def test_only_selected_worksheets_and_stable_workspace(tmp_path):
    book = Workbook()
    sheets = [book.active, book.create_sheet("湿度"), book.create_sheet("计划中")]
    sheets[0].title = "温度"
    for sheet in sheets:
        sheet.append(["日期", "读数"])
        sheet.append(["2026-10-01", 2])
        sheet.append(["2026-10-01", 4])
        sheet.append(["2026-10-02", 5])
    sheets[-1].sheet_state = "hidden"
    data = BytesIO()
    book.save(data)
    with serve(tmp_path) as url, page_for(url) as p:
        files(
            p,
            {
                "环境监测.xlsx": data.getvalue(),
                "独立读数.json": '[{"量":7}]',
                "说明.txt": "温度应使用摄氏度。",
                "工站.tsv": "设备\t厂家\nA\t甲\n",
            },
        )
        expect(p.locator(".staged")).to_have_count(5)
        assert "计划中" not in p.locator("[role=dialog]").inner_text()
        p.get_by_role("checkbox", name="湿度").uncheck()
        accept(p, 4)
        expect(p.locator(".asset-node")).to_have_count(4)
        btn(p, "新建任务").click()
        submit(p, "@温度 @说明 按日平均读数")
        expect(p.locator(".response")).to_contain_text("2026-10-01")
        expect(p.locator(".response")).to_contain_text("2026-10-02")
        expect(p.locator(".trend")).to_be_visible()
        p.locator(".trend g[role=button]").first.press("Enter")
        expect(p.locator(".evidence-list")).to_contain_text("温度 · 2")
        snap(p, "按日趋势")
        field(p).fill("新草稿 A")
        btn(p, "新建对话").click()
        expect(field(p)).to_have_text("")
        field(p).fill("新草稿 B")
        p.wait_for_timeout(330)
        p.reload()
        expect(field(p)).to_have_text("新草稿 B")
        p.locator("[role=tab]").nth(1).click()
        expect(field(p)).to_have_text("新草稿 A")


def drag(p, source, x, y):
    box = source.bounding_box()
    sx, sy = box["x"] + box["width"] * 0.43, box["y"] + box["height"] * 0.54
    p.mouse.move(sx, sy)
    p.mouse.down()
    p.mouse.move(sx + 14, sy + 1, steps=4)
    p.wait_for_timeout(85)
    p.mouse.move(x, y, steps=16)
    p.wait_for_timeout(180)
    p.mouse.up()
    p.wait_for_timeout(225)


def test_text_task_navigation_and_keyboard_actions(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        example(p)
        p.mouse.move(700, 190)
        row = p.locator(".task-row.active")
        expect(row.locator(".line")).to_have_attribute("aria-current", "page")
        expect(
            p.locator(".task-row .line svg, .da-tab .glyph.task, .status-bar svg")
        ).to_have_count(0)
        more = row.locator(".on-hover")
        expect(more).to_have_css("opacity", "0")
        row.locator(".line").focus()
        p.keyboard.press("Tab")
        expect(more).to_be_focused()
        expect(more).to_have_css("opacity", "1")
        p.keyboard.press("Enter")
        expect(p.get_by_role("menuitem", name="重命名任务")).to_be_visible()
        expect(p.get_by_role("menuitem", name="归档任务")).to_be_visible()
        p.keyboard.press("Escape")
        p.get_by_title("任务列表").click()
        expect(p.get_by_placeholder("搜索任务名称")).to_be_visible()
        p.keyboard.press("Escape")
        for label in ("数据关系", "来源与版本", "任务记录", "项目资产"):
            switch = p.locator(".inspector-tabs").get_by_role("button", name=label, exact=True)
            switch.click()
            expect(switch).to_have_attribute("aria-pressed", "true")
        btn(p, "使用帮助").click()
        expect(p.get_by_role("dialog")).to_contain_text("条件")
        p.keyboard.press("Escape")
        btn(p, "设置").click()
        expect(p.get_by_role("dialog")).to_be_visible()


def test_native_orca_tabs_drag_split_merge_and_reopen(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        example(p)
        snap(p, "项目工作区")
        pick(p, "数据关系画布")
        expect(p.locator(".asset-node")).to_have_count(5)
        expect(p.locator(".wire")).to_have_count(4)
        snap(p, "项目关系")
        graph = p.get_by_role("tab", name="数据关系画布", exact=True)
        tabs = p.locator(".da-tab")
        first = tabs.first.bounding_box()
        drag(p, graph, first["x"] + 8, first["y"] + 16)
        expect(tabs.first).to_have_attribute("aria-label", "数据关系画布")
        pick(p, "各服务区借期对比")
        slot = p.locator(".pane-slot").first.bounding_box()
        drag(p, graph, slot["x"] + slot["width"] - 24, slot["y"] + slot["height"] * 0.48)
        expect(p.locator(".da-pane")).to_have_count(2)
        expect(p.locator(".asset-node")).to_have_count(5)
        expect(p.locator(".response")).to_have_count(1)
        snap(p, "对话分屏")
        p.wait_for_timeout(300)
        p.reload()
        expect(p.locator(".da-pane")).to_have_count(2)
        expect(p.locator(".response")).to_have_count(1)
        btn(p, "标签与分屏").click()
        tap(p, "合并所有分屏")
        expect(p.locator(".da-pane")).to_have_count(1)
        expect(tabs).to_have_count(3)


@pytest.mark.parametrize("width", [390, 510, 820, 1100, 1280])
def test_core_flow_all_sizes(tmp_path, width):
    with serve(tmp_path) as url, page_for(url, width=width, height=830) as p:
        example(p)
        p.locator(".bars button").first.click()
        expect(p.locator(".evidence-list")).to_contain_text("借阅记录")
        snap(p, "证据-" + str(width))
        if width < 1080:
            btn(p, "收起资料栏").click()
        btn(p, "SkyLive 视频对话").click()
        btn(p, "开启文字预览").click()
        submit(p, "@借阅记录 按类别读者编号去重计数")
        expect(btn(p, "采用")).to_be_enabled()
        snap(p, "采用-" + str(width))
        btn(p, "采用").click()
        expect(p.locator(".response.analysis").last).to_contain_text("119")
        btn(p, "结束").click()
        btn(p, "结束会话").click()
        expect(field(p)).to_be_visible()
        assert p.locator(".app").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
        snap(p, "对话-" + str(width))


def test_preview_and_saved_scope_remain_bound_to_the_latest_reference(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        example(p)
        files(
            p,
            {
                "门店用电.csv": "抄表日期,地区,用电量\n2026-07-10,华东,30\n2026-07-10,华南,50\n2026-07-11,华东,45"
            },
        )
        accept(p, 1)
        pick(p, "各服务区借期对比")
        btn(p, "SkyLive 视频对话").click()
        btn(p, "开启文字预览").click()
        q = "@门店用电 只看华东，用电量合计"
        submit(p, q)
        expect(p.locator(".sky-preview .single-number")).to_have_text("75")
        expect(p.locator(".sky-preview .question")).to_contain_text("门店用电")
        btn(p, "采用").click()
        expect(p.locator(".response").last.locator(".single-number")).to_have_text("75")
        btn(p, "结束").click()
        btn(p, "结束会话").click()
        p.locator(".response").last.get_by_text("保存为成果").click()
        p.locator("[role=dialog] input").fill("区域合计")
        btn(p, "保存").click()
        btn(p, "新建对话").click()
        expect(p.locator(".empty-chat")).to_be_visible()
        submit(p, "@区域合计 查看原结果")
        expect(p.locator(".single-number")).to_have_text("75")
        submit(p, "@区域合计 改成平均")
        expect(p.locator(".single-number").last).to_have_text("37.5")
        snap(p, "成果复用")


def test_table_meaning_and_old_reference_path(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        files(p, {"航段读数.csv": BASE, "机型对照.csv": REF})
        accept(p, 2)
        node = p.locator(".asset-node").filter(has_text="航段读数")
        node.click()
        btn(p, "添加说明").click()
        p.get_by_label("业务对象").fill("民航航段")
        p.get_by_label("一行代表什么").fill("一次已完成的航段观测")
        btn(p, "保存说明").click()
        expect(node).to_contain_text("已完成的航段")
        p.locator(".wire.candidate text").first.click(force=True)
        expect(p.locator(".meaning-panel").last).to_contain_text("已完成的航段")
        confirm(p)
        btn(p, "新建任务").click()
        submit(p, "@航段读数 @机型对照 按制造方里程合计")
        expect(p.locator(".response")).to_contain_text("28")
        name = p.locator("[role=tab][aria-selected=true]").get_attribute("aria-label")
        files(p, {"航段读数.csv": BASE.replace(",10,", ",30,")})
        p.get_by_label("同名处理").select_option("replace")
        accept(p, 1)
        expect(node).not_to_contain_text("已完成的航段")
        pick(p, name)
        btn(p, "查看引用路径").click()
        expect(p.locator(".trace-row")).to_contain_text("来源已更新")
        expect(node).to_contain_text("已完成的航段")
        expect(node).to_contain_text("引用 v1")
        node.click()
        expect(p.locator(".inspector")).to_contain_text("航段读数 · v1")
        expect(p.locator(".inspector .records")).to_contain_text("10")
        snap(p, "历史引用路径")
        btn(p, "查看全部").click()
        expect(node).not_to_contain_text("已完成的航段")


def test_draft_mention_requires_review_after_update(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        files(p, {"航段读数.csv": BASE})
        accept(p, 1)
        btn(p, "新建任务").click()
        f = field(p)
        f.click()
        p.keyboard.insert_text("@")
        f.press("Enter")
        p.keyboard.insert_text("里程合计")
        expect(p.locator(".mention")).to_have_text("@航段读数")
        files(p, {"航段读数.csv": BASE.replace(",10,", ",30,")})
        p.get_by_label("同名处理").select_option("replace")
        accept(p, 1)
        pick(p, "新对话")
        expect(p.locator(".mention")).to_have_count(1)
        btn(p, "发送问题").click()
        expect(p.locator(".notice")).to_contain_text("重新 @")
        expect(p.locator(".response")).to_have_count(0)


def test_drag_right_tree_task_reference_archive_search_and_isolation(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        example(p)
        btn(p, "新建对话").click()
        expect(p.locator(".empty-chat")).to_be_visible()
        a = p.locator(".asset-row").filter(has_text="借阅记录")
        a.drag_to(field(p))
        expect(p.locator(".mention")).to_have_count(1)
        p.keyboard.insert_text(" 记录数")
        btn(p, "发送问题").click()
        expect(p.locator(".response .single-number")).to_have_text("258")
        task = p.locator("[role=tab][aria-selected=true]").get_attribute("aria-label")
        p.locator(".project-rows .line").filter(has_text=task).first.click(button="right")
        tap(p, "归档任务")
        expect(p.locator(".archive")).to_contain_text("1")
        p.locator(".archive").click()
        p.locator(".choices button").first.click()
        expect(p.locator(".response .single-number")).to_have_text("258")
        new_project(p, "新的项目")
        expect(p.locator(".inspector")).not_to_contain_text("借阅记录")
        btn(p, "新建任务").click()
        field(p).fill("@")
        expect(p.locator("[role=option]")).to_have_count(0)
        p.keyboard.press("Escape")
        p.keyboard.press("Control+k")
        p.get_by_role("dialog").get_by_role("textbox").fill(task)
        p.keyboard.press("Enter")
        expect(p.locator(".response .single-number")).to_have_text("258")


def test_ask_about_the_selected_group_in_text_and_live(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        files(p, {"光照.csv": "编号,场所,亮度\nA,明厅,20\nB,暗室,7\nC,明厅,10"})
        accept(p, 1)
        btn(p, "新建对话").first.click()
        submit(p, "@光照 按场所平均亮度")
        p.locator(".bars button").filter(has_text="明厅").click()
        btn(p, "追问这一组").click()
        expect(field(p)).to_contain_text("这一组")
        p.keyboard.insert_text("有多少条记录？")
        snap(p, "选中追问")
        field(p).press("Enter")
        expect(p.locator(".response.analysis").last.locator(".single-number")).to_contain_text("2")
        expect(p.locator(".response.analysis h3").last).to_contain_text("场所 = 明厅")
        p.locator(".bars button").filter(has_text="暗室").click()
        btn(p, "SkyLive 视频对话").click()
        tap(p, "当前内容")
        expect(p.locator(".source-preview canvas")).to_be_visible()
        btn(p, "开启文字预览").click()
        submit(p, "这组亮度合计")
        expect(p.locator(".sky-preview .single-number")).to_have_text("7")
        expect(p.locator(".sky-preview h3")).to_contain_text("场所 = 暗室")
        btn(p, "结束").click()
        btn(p, "结束会话").click()
        btn(p, "采用").click()
        expect(p.locator(".response.analysis").last.locator(".single-number")).to_have_text("7")


def test_condition_builder_shows_the_rows_actually_used(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        files(p, {"测量.csv": "编号,产线,净重\nR1,北,0\nR2,东,20\nR3,北,15\nR4,西,"})
        accept(p, 1)
        btn(p, "新建任务").click()
        btn(p, "编辑分析条件").click()
        p.get_by_label("计算方式", exact=True).select_option("sum")
        p.get_by_label("统计字段", exact=True).select_option("净重")
        p.get_by_label("分组字段", exact=True).select_option("产线")
        area = p.locator(".analysis-coverage")
        expect(area).to_contain_text("4 / 4")
        expect(area).to_contain_text("共 3 组")
        expect(area).to_contain_text("1 行为空")
        btn(p, "添加筛选").click()
        p.get_by_label("筛选字段", exact=True).select_option("净重")
        p.get_by_label("比较方式", exact=True).select_option(">")
        val = p.get_by_label("筛选值", exact=True)
        val.fill("不确定")
        expect(area).to_contain_text("数值")
        expect(btn(p, "运行分析")).to_be_disabled()
        val.fill("0")
        expect(area).to_contain_text("2 / 4")
        expect(area).to_contain_text("共 2 组")
        expect(p.locator(".response")).to_have_count(0)
        snap(p, "分析条件")
        btn(p, "运行分析").click()
        expect(p.locator(".response.analysis")).to_contain_text("35")
        expect(p.locator(".response.analysis")).to_contain_text("2 / 4")


def test_bad_sheet_visible_and_project_actions_reachable(tmp_path):
    book = Workbook()
    book.active.title = "书目说明"
    book.active.append(["标题", "标题"])
    book.active.append(["名称", "说明"])
    s = book.create_sheet("参照")
    s.append(["题名", "页码"])
    s.append(["基础篇", 2])
    book.create_sheet("不显示的记录").sheet_state = "hidden"
    data = BytesIO()
    book.save(data)
    with serve(tmp_path) as url, page_for(url) as p:
        files(p, {"馆藏.xlsx": data.getvalue()})
        expect(p.locator(".sheet-skips")).to_contain_text("书目说明")
        expect(p.get_by_role("dialog")).not_to_contain_text("不显示的记录")
        accept(p, 1)
        expect(p.locator(".asset-node")).to_have_count(1)
        row = p.locator(".project-row").first
        row.hover()
        assert p.locator("[data-sidebar-content-viewport]").evaluate(
            "el=>el.scrollWidth<=el.clientWidth"
        )
        btn(p, "我的项目菜单").click()
        tap(p, "重命名项目")
        p.locator("[role=dialog] input").fill("我的独立研究项目")
        btn(p, "保存").click()
        row.hover()
        btn(p, "在我的独立研究项目新建对话").click()
        expect(field(p)).to_be_visible()
