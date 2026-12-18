"""Drive the real upload UI, loopback model transport, generated parser and FDE harness."""

import json
import struct
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from browser_support import btn, page_for, serve, snap, submit
from browser_workspace import accept
from playwright.sync_api import expect
from test_unlock import PASSWORD, protected_office


@contextmanager
def model_service(*programs):
    seen = []

    class Chat(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            assert self.path == "/v1/chat/completions"
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            seen.append(request)
            code = programs[len(seen) - 1]
            reply = json.dumps(
                {
                    "choices": [
                        {"message": {"role": "assistant", "content": code}, "finish_reason": "stop"}
                    ]
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

    with ThreadingHTTPServer(("127.0.0.1", 0), Chat) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield (
                {
                    "DATAAGENT_MODEL_URL": f"http://127.0.0.1:{server.server_port}/v1",
                    "DATAAGENT_MODEL": "本机测试模型",
                },
                seen,
            )
        finally:
            server.shutdown()
            thread.join(2)


def files(p, contents, *, fde=False, preview=False):
    btn(p, "探查资料 · FDE Harness" if fde else "导入项目资料").click()
    if preview:
        p.get_by_role("checkbox", name="预览后加入", exact=True).check()
    picker = p.get_by_label("选择本机文件")
    assert picker.get_attribute("accept") is None
    picker.set_input_files(
        [
            {
                "name": name,
                "mimeType": "application/octet-stream",
                "buffer": v.encode() if isinstance(v, str) else v,
            }
            for name, v in contents.items()
        ]
    )


def test_model_settings_in_place_retry_and_mixed_batch(tmp_path):
    code = 'records = json(text)["events"]\nheaders = ["设备", "次数"]\nrow = [record["key"],record["n"]]'
    with (
        model_service("import os", code) as (env, seen),
        serve(tmp_path) as url,
        page_for(url) as p,
    ):
        files(
            p,
            {
                "巡检.events": '{"events":[{"key":"无法外传","n":19},{"key":"A2","n":8}]}',
                "清单": "位置;编号\n楼上;1\n楼下;2",
            },
        )
        expect(p.get_by_role("dialog")).not_to_contain_text("AI")
        expect(p.get_by_role("dialog")).not_to_contain_text("格式说明")
        snap(p, "直接加入文件")
        accept(p, 2)
        job = p.locator(".import-job.failed")
        expect(job).to_contain_text("巡检.events")
        expect(p.locator(".tree")).to_contain_text("清单")
        expect(job).to_contain_text("在对话中处理")
        assert not seen
        snap(p, "文件逐项就绪")
        btn(p, "模型设置").click()
        p.get_by_label("服务地址", exact=True).fill(env["DATAAGENT_MODEL_URL"])
        p.get_by_label("模型名称", exact=True).fill(env["DATAAGENT_MODEL"])
        btn(p, "保存配置").click()
        job.get_by_role("button", name="确认授权").click()
        job.get_by_text("查看并编辑本次发送的内容").click()
        sample = p.get_by_label("发送给模型的样本")
        sample.fill('{"events":[{"key":"匿名","n":19}]}')
        p.get_by_label("随样本发送的备注").fill("按 events 分行")
        assert not seen
        snap(p, "确认样本")
        btn(p, "仅允许这一次").click()
        expect(p.locator(".import-job")).to_have_count(0)
        assert len(seen) == 2 and "无法外传" not in str(seen) and "巡检.events" not in str(seen)
        expect(p.locator(".asset-node")).to_have_count(2)
        btn(p, "新建任务").click()
        submit(p, "@巡检 次数合计")
        expect(p.locator(".single-number")).to_have_text("27")
        assert len(seen) == 2


def test_fde_binary_generated_reader_scoped_fields(tmp_path):
    code = 'records = unpack("<HH",raw[4:])\nheaders = ["编号","测量值"]\nrow = record'
    with model_service(code) as (env, seen), serve(tmp_path, env) as url, page_for(url) as p:
        files(p, {"监测.packet": b"DREC" + struct.pack("<HHHH", 5410, 32, 5432, 45)}, fde=True)
        btn(p, "授权并探查 1 项").click()
        expect(p.locator(".import-job.permission")).to_be_visible()
        assert not seen
        p.get_by_text("查看并编辑本次发送的内容").click()
        p.get_by_label("随样本发送的备注").fill("文件头 4 字节，其余为两列小端无符号 16 位整数。")
        btn(p, "仅允许这一次").click()
        p.get_by_role("checkbox", name="编号", exact=True).uncheck()
        snap(p, "探查新格式")
        btn(p, "授权并加入").click()
        expect(p.locator(".import-job")).to_have_count(0)
        expect(p.locator(".asset-node")).to_have_count(1)
        expect(p.locator(".asset-node")).to_contain_text("测量值")
        expect(p.locator(".asset-node")).not_to_contain_text("编号")
        btn(p, "新建任务").click()
        submit(p, "@监测 测量值合计")
        expect(p.locator(".single-number")).to_have_text("77")
        assert len(seen) == 1


def test_retry_after_unreadable_does_not_drop_ready_files(tmp_path):
    with (
        model_service("UNREADABLE", "UNREADABLE") as (env, seen),
        serve(tmp_path, env) as url,
        page_for(url, width=390) as p,
    ):
        btn(p, "显示项目栏").click()
        files(p, {"样本.unknown": b"\x00\xff\xab\x04", "可读.dat": "条目|数量\nA|42"})
        accept(p, 2)
        btn(p, "显示资料栏").click()
        btn(p, "仅允许这一次").click()
        expect(p.locator(".import-job.failed")).to_contain_text("两次")
        assert len(seen) == 2
        assert p.locator(".tree").evaluate("x=>x.scrollWidth<=x.clientWidth+1")
        snap(p, "读取失败")
        btn(p, "重试").click()
        btn(p, "只在本机处理").click()
        assert len(seen) == 2
        btn(p, "移除").click()
        btn(p, "收起资料栏").click()
        expect(p.locator(".asset-node")).to_have_count(1)


def test_fde_folder_inspects_only_checked_files(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        directory = tmp_path / "传感器"
        directory.mkdir()
        (directory / "stations").write_text("站点\t编号\nA\t123")
        (directory / "private.custom").write_text("不应自动发送")
        btn(p, "探查资料 · FDE Harness").click()
        inspected = []
        p.on(
            "request",
            lambda req: (
                inspected.append(req.post_data_json["name"])
                if req.url.endswith("/prepare")
                else None
            ),
        )
        p.get_by_label("选择探查目录").set_input_files(directory)
        expect(p.locator(".grant")).to_have_count(2)
        assert not inspected
        p.get_by_role("checkbox", name="stations").check()
        expect(p.get_by_role("checkbox", name="编号", exact=True)).to_be_checked()
        assert inspected == ["stations"]
        btn(p, "授权并探查 1 项").click()
        expect(p.locator(".asset-node")).to_have_count(1)
        expect(p.locator(".import-job")).to_have_count(0)
        assert inspected == ["stations"]


def test_conflict_never_overwrites_without_selection(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        files(p, {"清单": "位置;数量\n楼上;1\n楼下;2"})
        accept(p, 1)
        expect(p.locator(".import-job")).to_have_count(0)
        files(p, {"清单": "位置;数量\n楼上;4\n楼下;5"})
        accept(p, 1)
        expect(p.locator(".import-job.conflict")).to_contain_text("已有 v1")
        expect(btn(p, "确认加入")).to_be_disabled()
        btn(p, "更新版本").click()
        btn(p, "确认加入").click()
        expect(p.locator(".import-job")).to_have_count(0)
        btn(p, "新建任务").click()
        submit(p, "@清单 数量合计")
        expect(p.locator(".single-number")).to_have_text("9")


def test_failed_import_can_recover_in_conversation_without_sending_sample(tmp_path):
    with model_service() as (env, seen), serve(tmp_path, env) as url, page_for(url) as p:
        files(p, {"导出记录.dat": '{"events":[{"value":11},{"value":15}]}'})
        accept(p, 1)
        btn(p, "只在本机处理").click()
        btn(p, "在对话中处理").click()
        btn(p, "按换行读取").click()
        expect(p.locator(".recovery")).to_contain_text("可以继续分析")
        expect(p.locator(".import-job")).to_have_count(0)
        assert not seen


def test_preview_can_be_enabled_after_files_are_selected(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        files(p, {"图书": "名称,数量\n香蕉,2", "销售清单": "名称,金额\n苹果,8"})
        p.get_by_role("checkbox", name="图书").uncheck()
        # The preview replaces the file checklist immediately, including this checkbox.
        p.get_by_role("checkbox", name="预览后加入").click()
        expect(p.locator(".staged")).to_have_count(1)
        expect(p.locator(".staged")).to_contain_text("苹果")
        accept(p, 1)
        expect(p.locator(".asset-node")).to_have_count(1)


def test_fde_preview_grant_still_allows_field_changes(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        files(p, {"日志.dat": "设备;编号;备注\nA;1;private"}, fde=True, preview=True)
        p.get_by_role("checkbox", name="备注", exact=True).uncheck()
        btn(p, "授权并探查 1 项").click()
        expect(p.locator(".staged")).to_contain_text("编号")
        expect(p.locator(".staged")).not_to_contain_text("private")
        btn(p, "返回授权范围").click()
        expect(p.get_by_role("checkbox", name="备注", exact=True)).not_to_be_checked()
        btn(p, "授权并探查 1 项").click()
        accept(p, 1)
        expect(p.locator(".asset-node")).to_have_count(1)


def test_password_retry_is_local_and_does_not_block_others(tmp_path):
    with model_service() as (env, seen), serve(tmp_path, env) as url, page_for(url) as p:
        files(p, {"私有.xlsx": protected_office(), "测点.raw": "设备|能量\nA|26"})
        accept(p, 2)
        expect(p.locator(".import-job.password")).to_be_visible()
        expect(p.locator(".tree")).to_contain_text("测点")
        p.get_by_label("文件密码").fill("bad")
        btn(p, "解锁文件").click()
        expect(p.get_by_label("文件密码")).to_have_value("")
        p.get_by_label("文件密码").fill(PASSWORD)
        btn(p, "解锁文件").click()
        expect(p.locator(".import-job")).to_have_count(0)
        expect(p.locator(".asset-node")).to_have_count(2)
        assert not seen
