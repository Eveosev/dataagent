"""Smoke-test a signed DataAgent.app with two isolated, synthetic Orca projects.

The browser attaches to only the newly launched binary's private loopback port.
No account, real microphone, camera, model prompt or existing workspace is used.
"""

import argparse
import json
import os
import plistlib
import re
import shlex
import shutil
import signal
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

HERE = Path(__file__).resolve().parent
FIX = HERE / "fixtures"
PROFILE = Path("home/Library/Application Support/DataAgent Desktop")
DATA_TAB = '[data-tab-id$="/项目数据"]:visible'
CHAT_TAB = '[data-tab-title="Codex Chat"]:visible'
EDITOR = "[data-native-chat-prompt-editor=true]:visible"
FRAMES = 'iframe[title="DataAgent 项目数据"]:visible'


def until(check, limit=15):
    deadline = time.monotonic() + limit
    while time.monotonic() < deadline:
        if value := check():
            return value
        time.sleep(0.12)
    raise AssertionError("Timed out waiting for the local desktop")


def stop_isolated_helpers(root):
    for file in (root / PROFILE / "daemon").glob("*.pid"):
        try:
            pid = json.loads(file.read_text())["pid"]
            if type(pid) is not int or pid < 2:
                continue
            cmd = subprocess.run(
                ["ps", "-p", str(pid), "-o", "command="],
                check=False,
                text=True,
                capture_output=True,
            ).stdout
            # A pid file alone never gives authority to signal another application.
            if str(root) in cmd and (
                "DataAgent Helper.app/" in cmd or "orca-terminal-host --listen" in cmd
            ):
                os.kill(pid, signal.SIGTERM)
        except (FileNotFoundError, ProcessLookupError):
            continue


@contextmanager
def launch(playwright, app, root, run, duplex=None):
    home = root / "home"
    temporary = root / "tmp"
    for folder in (home, temporary):
        folder.mkdir(mode=0o700, exist_ok=True)
    env = {
        "PATH": "/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin:"
        + str(Path(shutil.which("node")).parent),
        "HOME": str(home),
        "CFFIXED_USER_HOME": str(home),
        "TMPDIR": str(temporary),
        "SHELL": "/bin/zsh",
        "USER": os.getenv("USER", "test"),
        "LOGNAME": os.getenv("USER", "test"),
        "LANG": "zh_CN.UTF-8",
        "GIT_OPTIONAL_LOCKS": "0",
        "ORCA_DISABLE_MACOS_LOGIN_SHELL": "1",
        "ORCA_BACKGROUND_LAUNCH": "1",
    }
    if duplex:
        assert set(duplex) == {
            "DATAAGENT_DUPLEX_URL",
            "DATAAGENT_DUPLEX_PROTOCOL",
            "DATAAGENT_DUPLEX_MODEL",
        }
        assert re.fullmatch(r"ws://127\.0\.0\.1:[0-9]+", duplex["DATAAGENT_DUPLEX_URL"])
        env.update(duplex)
    log = root / f"launch-{run}.log"
    with log.open("wb") as out:
        proc = subprocess.Popen(
            [
                app / "Contents/MacOS/DataAgent",
                "--remote-debugging-port=0",
                "--remote-debugging-address=127.0.0.1",
                "--lang=zh-CN",
                "--mute-audio",
            ],
            cwd=root,
            env=env,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
        try:

            def port():
                if proc.poll() is not None:
                    raise AssertionError("Test instance exited before its window was ready")
                return re.search(
                    r"DevTools listening on ws://127\.0\.0\.1:(\d+)",
                    log.read_text(errors="replace"),
                )

            address = f"http://127.0.0.1:{until(port, 30)[1]}"
            browser = playwright.chromium.connect_over_cdp(address, timeout=15000)

            context = browser.contexts[0]
            if not context.pages:
                context.wait_for_event("page", timeout=23000)

            def desktop():
                for ctx in browser.contexts:
                    for tab in ctx.pages:
                        if "renderer/index.html" in tab.url:
                            return tab
                # Give Playwright a chance to process the new page event.
                if browser.contexts and browser.contexts[0].pages:
                    browser.contexts[0].pages[0].wait_for_timeout(120)
                return None

            page = until(desktop, 25)
            page.set_default_timeout(10000)
            page.set_viewport_size({"width": 1504, "height": 927})
            page.get_by_test_id("project-data").first.wait_for(timeout=25000)
            assert (root / PROFILE).is_dir()
            yield page
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=25)


def panel(page):
    node = page.locator(FRAMES).first
    node.wait_for(timeout=22000)
    frame = node.element_handle().content_frame()
    frame.locator(".app").wait_for(timeout=22000)
    assert frame.url.startswith("http://127.0.0.1:")
    return frame


def button(scope, name):
    return scope.get_by_role("button", name=name, exact=True).first


def shot(page, folder, name):
    if folder:
        page.mouse.move(4, 4)
        page.wait_for_timeout(290)
        page.screenshot(path=folder / (name + ".png"), animations="disabled", scale="css")


def check_service(profile):
    (tool,) = (profile / "DataProjects").glob("*/tools/dataagent")

    def invoke(*args):
        result = subprocess.run(
            [tool, *args], cwd=profile, text=True, check=True, capture_output=True, timeout=15
        )
        value = json.loads(result.stdout)
        assert value["ok"] is True
        return value

    assets = {a["name"]: a for a in invoke("catalog")["assets"]}
    assert set(assets) == {"传感记录", "设备清单", "各站点设备耗时", "维护工单"}
    report = invoke("report", assets["各站点设备耗时"]["id"], "1")["answer"]
    assert report["total"] == {"v": 21, "n": 4, "valid": 4}
    assert {x["label"]: x["v"] for x in report["values"]} == {"一号站": 8, "二号站": 5, "三号站": 8}
    schema = invoke("schema", assets["维护工单"]["id"], "1")
    assert [x["name"] for x in schema["columns"]] == ["设备编号", "项目", "费用"]
    print("CLI | report 8+5+8=21, FDE returned only the authorized fields", flush=True)


def data_flow(page, folder):
    f = panel(page)
    button(f, "导入资料").wait_for()
    shot(page, folder, "01-新项目")
    button(f, "导入资料").click()
    f.locator("input[type=file]").first.set_input_files(
        [FIX / "传感记录.csv", FIX / "设备清单.csv"]
    )
    f.get_by_text("加入项目 · 2 项", exact=True).click()
    expect(f.locator(".asset-node")).to_have_count(2)
    f.locator(".wire.candidate rect").first.click()
    d = f.get_by_role("dialog")
    d.get_by_role("checkbox").last.check()
    shot(page, folder, "02-核对关联")
    button(d, "确认关联").click()
    expect(f.locator(".wire.candidate rect")).to_have_count(0)
    button(f, "分析条件").click()
    for key, value in [
        ("关联资料", "设备清单"),
        ("计算方式", "合计"),
        ("统计字段", "耗时 · 数值"),
        ("分组字段", "站点 · 文本"),
    ]:
        f.get_by_label(key, exact=True).select_option(label=value)
    button(f, "运行分析").click()
    expect(f.locator("body")).to_contain_text("整体合计 21")
    f.get_by_text("核对明细", exact=False).first.click()
    expect(f.locator("body")).to_contain_text("原始位置 5 ↔ 4")
    shot(page, folder, "03-分析依据")
    f.get_by_text("保存为成果", exact=True).first.click()
    d.get_by_role("textbox").first.fill("各站点设备耗时")
    button(d, "保存").click()
    expect(d).to_have_count(0)
    button(f, "返回关系画布").click()
    expect(f.locator(".asset-node")).to_have_count(3)
    button(f, "FDE 探查").click()
    f.locator("input[type=file]").first.set_input_files(FIX / "维护工单.csv")
    f.get_by_role("checkbox", name="内部信息", exact=True).uncheck()
    shot(page, folder, "04-选择字段")
    f.get_by_text("授权并探查 1 项", exact=True).click()
    expect(f.locator(".asset-node")).to_have_count(4, timeout=17000)
    expect(f.locator("g[data-edge]")).to_have_count(5)
    expect(f.locator("g[data-edge-label]")).to_have_count(5)
    expect(f.locator(".graph-canvas")).not_to_contain_text("内部信息")
    page.wait_for_timeout(500)
    shot(page, folder, "05-项目画布")
    print("Data | import, join, row proof, result, restricted FDE discovery and graph", flush=True)


def chat_flow(page, folder):
    f = panel(page)
    f.get_by_text("传感记录", exact=True).last.hover()
    button(f, "引用到对话 · 传感记录").click()
    e = page.locator(EDITOR).first
    expect(e).to_contain_text("@资料/传感记录-", timeout=20000)
    e.click()
    page.keyboard.insert_text("@")
    for text in ["项目数据 · v1", "分析成果 · v1", "FDE · v1", "研究提纲.md"]:
        expect(page.get_by_role("option").filter(has_text=text).first).to_be_visible(timeout=10500)
    shot(page, folder, "06-原生对话引用")
    page.get_by_role("option").filter(has_text="维护工单").first.click()
    expect(e).to_contain_text("@资料/FDE-")
    draft = e.inner_text()
    assert draft.count("-v1.md") == 2
    page.locator(DATA_TAB).first.click()
    f = panel(page)
    button(f, "任务记录").click()
    f.get_by_text("Codex Chat", exact=True).first.click()
    expect(page.locator(CHAT_TAB)).to_have_count(1)
    expect(e).to_have_text(draft)
    page.locator(DATA_TAB).first.click()
    f = panel(page)
    button(f, "导入").click()
    f.locator("input[type=file]").first.set_input_files(
        {"name": "未提交.csv", "mimeType": "text/csv", "buffer": "年级,人数\n一年级,16\n".encode()}
    )
    staged = f.get_by_text("未提交.csv", exact=True).first
    expect(staged).to_be_visible()
    page.locator(CHAT_TAB).first.click()
    expect(e).to_have_text(draft)
    page.locator(DATA_TAB).first.click()
    expect(staged).to_be_visible()
    button(f, "取消").click()
    print(
        "Chat | same draft, two native asset references, ordinary file and pending import retained",
        flush=True,
    )
    return draft


def preview_flow(page, folder):
    f = panel(page)
    button(f, "SkyLive 视频对话").click()
    button(f, "开启文字预览").wait_for()
    shot(page, folder, "07-选择共享")
    button(f, "开启文字预览").click()
    e = f.locator("[contenteditable=true]").first
    e.click()
    page.keyboard.insert_text("@传感记录 耗时合计")
    page.keyboard.press("Enter")
    expect(f.locator(".sky-preview")).to_contain_text("21")
    expect(f.locator(".sky-preview")).to_contain_text("尚未写入对话")
    shot(page, folder, "08-试算与采用")
    button(f, "采用").click()
    button(f, "结束").click()
    button(f, "结束会话").click()
    expect(f.locator("body")).to_contain_text("SkyLive · 已采用")
    button(f, "返回关系画布").click()
    expect(f.locator(".asset-node")).to_have_count(4)
    print("SkyLive | text preview, explicit acceptance, retained evidence", flush=True)


def shell_marker(page, folder, name, prefix):
    terminal = page.locator(".xterm:visible").first
    terminal.wait_for(timeout=17000)
    page.wait_for_timeout(690)
    terminal.click()
    # Write only under the private fixture directory, independently of the shell's current dir.
    path = folder / name

    page.keyboard.insert_text(
        prefix + "printf '%s' \"$DATAAGENT_SMOKE\" > " + shlex.quote(str(path))
    )
    page.keyboard.press("Enter")
    until(path.is_file, 10)
    assert path.read_text() == "active"


def workspace_flow(page, root, folder):
    f = panel(page)
    f.locator(".graph-canvas").click(position={"x": 26, "y": 27})
    page.keyboard.press("Meta+t")
    shell_marker(page, root, "before.txt", "export DATAAGENT_SMOKE=active; ")
    button(page, "切换右侧边栏").click()
    expect(page.get_by_text("研究提纲.md", exact=True).first).to_be_visible()
    button(page, "切换右侧边栏").click()
    page.locator(DATA_TAB).first.click()
    button(page, "新建数据项目").click()
    page.get_by_label("项目名称").fill("环境观测")
    button(page, "创建项目").click()
    other = page.frame_locator(FRAMES).first
    expect(other.get_by_role("main").get_by_text("环境观测", exact=True).first).to_be_visible(
        timeout=22000
    )
    expect(button(other, "导入资料")).to_be_visible()
    expect(button(other, "FDE 探查")).to_be_visible()
    expect(button(other, "数据关系画布 0 个节点")).to_be_visible()
    expect(other.locator(".asset-node")).to_have_count(0)
    expect(other.locator("body")).not_to_contain_text("传感记录")
    expect(page.locator(CHAT_TAB)).to_have_count(0)
    shot(page, folder, "09-项目切换")
    page.get_by_role("option").filter(has_text="我的项目").first.click()
    expect(other.locator(".asset-node")).to_have_count(4, timeout=19000)
    expect(page.locator(CHAT_TAB)).to_have_count(1)
    page.wait_for_timeout(1000)
    print(
        "Orca | terminal, files, data project creation, project isolation and switching", flush=True
    )


def recovery(page, root, draft):
    expect(page.locator(DATA_TAB)).to_have_count(1, timeout=22000)
    page.locator(DATA_TAB).first.click()
    f = panel(page)
    expect(f.locator(".asset-node")).to_have_count(4)
    expect(f.locator("g[data-edge]")).to_have_count(5)
    page.locator(CHAT_TAB).first.click()
    expect(page.locator(EDITOR).first).to_have_text(draft, timeout=14000)
    page.locator("[data-tab-id]:visible").filter(has_text="我的项目").first.click()
    shell_marker(page, root, "after.txt", "")
    print("Restore | graph, unsent draft and original live terminal after app restart", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("app", type=Path)
    ap.add_argument("--captures", type=Path)
    args = ap.parse_args()
    app = args.app.resolve(strict=True)
    with (app / "Contents/Info.plist").open("rb") as handle:
        assert plistlib.load(handle)["CFBundleIdentifier"] == "co.modelbest.dataagent.desktop"
    subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
    if args.captures:
        args.captures.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="da-e2e-", dir="/tmp") as tmp:
        root = Path(tmp)
        try:
            with sync_playwright() as pw:
                expect.set_options(timeout=9500)
                with launch(pw, app, root, 1) as p:
                    profile = root / PROFILE
                    data_flow(p, args.captures)
                    check_service(profile)
                    (workspace,) = (profile / "Workspaces").glob("*/我的项目")
                    (workspace / "研究提纲.md").write_text("示例文件，仅供回归验证。")
                    draft = chat_flow(p, args.captures)
                    preview_flow(p, args.captures)
                    workspace_flow(p, root, args.captures)
                with launch(pw, app, root, 2) as p:
                    recovery(p, root, draft)
        finally:
            stop_isolated_helpers(root)


if __name__ == "__main__":
    main()
