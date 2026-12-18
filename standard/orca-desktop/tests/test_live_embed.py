"""Replay full-duplex through the actual staged iframe and Python bundle.

All browser devices, voices, and requests are synthetic. Never ask for system access.
Set DATAAGENT_SERVICE to the staged folder (or Contents/Resources/dataagent-service).
"""

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest
from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent / "workbench/tests"))
from browser_live import media_flags, provider

BUNDLE = os.getenv("DATAAGENT_SERVICE")
pytestmark = pytest.mark.skipif(not BUNDLE, reason="needs a built native runtime")
BOOT = 'import sys,runpy;sys.path[:0]=[".", "runtime/site"];runpy.run_module("orca_panel", run_name="__main__")'


@contextmanager
def staged(tmp, config):
    runtime = Path(BUNDLE).resolve()
    with subprocess.Popen(
        [
            runtime / "runtime/python/bin/python3.12",
            "-IBu",
            "-c",
            BOOT,
            str(tmp / "state"),
            "月度统计",
        ],
        cwd=runtime,
        text=True,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={
            "DATAAGENT_MINT_HOST": str(runtime / "bin/mint-host"),
            "PATH": os.environ["PATH"],
            "HOME": str(tmp),
            "LANG": "zh_CN.UTF-8",
            **config,
        },
    ) as service:
        try:
            hello = json.loads(service.stdout.readline())
            assert hello["origin"].startswith("http://127.0.0.1:")
            yield hello
        finally:
            service.stdin.close()
            try:
                service.wait(timeout=10)
            except subprocess.TimeoutExpired:
                service.kill()
                raise
            assert service.returncode == 0


def capture_host(parent, child, hello):
    # The frame receives an in-memory key only from its parent, as in Electron.
    parent.evaluate(
        """({origin,key}) => {
      const frame = document.createElement("iframe")
      frame.sandbox = "allow-scripts allow-same-origin allow-downloads allow-forms"
      frame.allow = "microphone; camera; display-capture; clipboard-write; autoplay"
      frame.style.cssText = "position:absolute;inset:0;width:100%;height:100%;border:0"
      window.addEventListener("message", e => {
        if(e.source !== frame.contentWindow || e.origin !== origin || e.data.channel !== "dataagent") return
        if(e.data.kind === "ready") e.source.postMessage({
          channel: "dataagent", kind: "initialize", key, dark:true,
          tokens:{"--background":"#0d1117","--border":"#30363d","--foreground":"#e6edf3",
                  "--muted-foreground":"#8a929b","--popover":"#161b22","--sidebar":"#010409"}
        }, origin)
      })
      frame.src = origin + "/"
      document.body.append(frame)
    }""",
        {"origin": hello["origin"], "key": hello["key"]},
    )
    expect(child.locator(".app")).to_be_visible()


def btn(child, name):
    return child.get_by_role("button", name=name, exact=True).first


@pytest.mark.parametrize("mode", ["仅语音", "摄像头"])
def test_synthetic_duplex_transport(tmp_path, mode):
    messages, errors = [], []
    html = tmp_path / "probe.html"
    html.write_text("<!doctype html><meta charset=utf-8><body></body>")
    with provider(messages) as conf, staged(tmp_path, conf) as hello, sync_playwright() as pw:
        browser = pw.chromium.launch(
            headless=True,
            executable_path=os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"),
            args=["--mute-audio", "--disable-background-networking", *media_flags(tmp_path)],
        )
        try:
            p = browser.new_page(locale="zh-CN", viewport={"width": 1210, "height": 800})
            p.set_default_timeout(6500)
            p.on("pageerror", lambda e: errors.append(str(e)[:140]))
            p.on("response", lambda r: errors.append(str(r.status)) if r.status >= 400 else None)
            p.goto(html.as_uri())
            child = p.frame_locator("iframe")
            capture_host(p, child, hello)
            btn(child, "导入资料").click()
            child.locator("input[type=file]").first.set_input_files(
                {
                    "name": "借阅记录.csv",
                    "mimeType": "text/csv",
                    "buffer": "类别,读者编号\n科普,A1\n工具,B2\n科普,A1\n少儿,C3\n".encode(),
                }
            )
            child.get_by_text("加入项目", exact=False).last.click()
            expect(child.locator(".asset-node")).to_have_count(1)
            btn(child, "SkyLive 视频对话").click()
            child.get_by_role("dialog").get_by_text(mode, exact=True).first.click()
            child.get_by_role("dialog").get_by_role("checkbox").first.check()
            btn(child, "开始对话").click()
            expect(btn(child, "打断讲解")).to_be_enabled(timeout=11000)
            btn(child, "打断讲解").click()
            expect(child.locator(".latest-marker")).to_contain_text("打断")
            expect(child.locator(".sky-preview")).to_contain_text("读者编号", timeout=8000)
            expect(child.locator("[data-wave] > svg")).to_be_visible()
            expect(child.locator("[data-wave] svg g").first.locator("line").first).to_be_attached()
            expect(child.locator("[data-wave] svg g").last.locator("line").first).to_be_attached()
            btn(child, "麦克风静音").click()
            btn(child, "打开麦克风").click()
            p.wait_for_timeout(1400)
            packets = [m[0] for m in messages if isinstance(m, tuple)]
            if mode == "仅语音":
                assert packets and set(packets) == {"audio"}
            else:
                assert packets.count("video") >= 2
                assert (
                    len({m[1] for m in messages if isinstance(m, tuple) and m[0] == "video"}) >= 2
                )
            # Simulate native tab visibility. Capture must stop without leaving the user in a call.
            p.evaluate(
                """origin=>document.querySelector('iframe').contentWindow.postMessage(
              {channel:'dataagent',kind:'visibility',visible:false},origin)""",
                hello["origin"],
            )
            expect(btn(child, "SkyLive 视频对话")).to_be_visible()
            p.wait_for_timeout(400)
            assert "closed" in messages
            assert not errors, errors
        except BaseException:
            if p.frames[1:]:
                print("panel", p.frames[1].locator("body").inner_text()[-370:])
            print("error types", errors[:3], "packets", len(messages))
            raise
        finally:
            browser.close()
