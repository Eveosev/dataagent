"""Reusable loopback-only test harness. No installed browser profile or real devices."""

import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[2]
CAPTURES = os.environ.get("DATAAGENT_SCREENSHOTS")


@contextmanager
def serve(tmp_path, env=None):
    clean_env = {k: v for k, v in os.environ.items() if not k.startswith("DATAAGENT_")}
    home = tmp_path / "service"
    cwd = ROOT
    command = [sys.executable, "-B", "-u", "-m", "workbench"]
    if bundle := os.environ.get("DATAAGENT_TEST_BUNDLE"):
        cwd = Path(bundle).resolve() / "Contents/Resources/service"
        clean_env["DATAAGENT_MINT_HOST"] = str(cwd / "bin/mint-host")
        command = [
            str(cwd / "runtime/python/bin/python3.12"),
            "-IBu",
            "-c",
            (
                "import sys,runpy;sys.path[:0]=['.','runtime/site'];"
                "runpy.run_module('workbench',run_name='__main__')"
            ),
        ]
    with subprocess.Popen(
        [*command, "--desktop", "--home", str(home)],
        cwd=cwd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env={**clean_env, **(env or {})},
    ) as service:
        try:
            url = service.stdout.readline().strip()
            assert url.startswith("http://127.0.0.1:")
            yield url
        finally:
            if service.poll() is None:
                service.stdin.write("x")
                service.stdin.flush()
            try:
                service.wait(timeout=8)
            except subprocess.TimeoutExpired:
                service.terminate()
                service.wait(timeout=4)
            errors = service.stderr.read()
            assert not errors and not service.returncode, errors[:800]


@contextmanager
def page_for(url, args=(), width=1506, height=929):
    errors = []
    with sync_playwright() as driver:
        settings = {
            "args": [
                "--mute-audio",
                "--disable-background-networking",
                "--disable-features=Translate",
                *args,
            ],
            "headless": True,
        }
        if shell := os.environ.get("PLAYWRIGHT_CHROMIUM_EXECUTABLE"):
            settings["executable_path"] = shell
        browser = driver.chromium.launch(**settings)
        p = browser.new_page(
            locale="zh-CN", viewport={"width": width, "height": height}, accept_downloads=True
        )
        p.set_default_timeout(5500)
        p.on("pageerror", lambda error: errors.append(error.stack or str(error)))
        p.on(
            "console",
            lambda m: errors.append(m.text[:350]) if m.type in ("error", "warning") else None,
        )
        p.on(
            "request",
            lambda req: (
                errors.append("unexpected origin")
                if req.url.startswith("http") and urlparse(req.url).netloc != urlparse(url).netloc
                else None
            ),
        )
        p.on(
            "response",
            lambda r: (
                errors.append("HTTP " + str(r.status) + " " + urlparse(r.url).path)
                if r.status >= 400
                else None
            ),
        )
        try:
            p.goto(url)
            expect(p.locator(".app")).to_be_visible()
            yield p
        except BaseException:
            snap(p, "failed")
            print("Browser", errors[:3], p.locator("body").inner_text()[-340:])
            raise
        finally:
            browser.close()
    assert not errors, errors[:4]


def snap(p, name):
    if not CAPTURES:
        return
    path = Path(CAPTURES)
    path.mkdir(exist_ok=True, parents=True)
    p.wait_for_timeout(200)
    p.screenshot(path=path / (name + ".png"), animations="disabled")


def btn(p, s):
    return p.get_by_role("button", name=s, exact=True).first


def tap(p, s):
    p.get_by_text(s, exact=True).last.click()


def pick(p, s):
    p.get_by_role("tab", name=s, exact=True).first.click()


def field(p):
    return p.locator("[data-native-chat-prompt-editor]").last


def submit(p, q):
    f = field(p)
    f.fill(q)
    f.press("Enter")


def example(p):
    btn(p, "打开示例项目").click()
    tap(p, "城市图书馆")
    expect(p.locator(".response.analysis").first).to_be_visible()
