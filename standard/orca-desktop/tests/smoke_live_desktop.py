"""Test the actual packaged Electron window against a loopback duplex provider.

Use generated Web Audio / canvas tracks inside the synthetic project. Do not
invoke system capture, touch user settings, or grant media permission.
"""

import argparse
import plistlib
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from smoke_desktop import DATA_TAB, HERE, button, launch, panel, shot, stop_isolated_helpers, until

sys.path.insert(0, str(HERE.parents[1] / "workbench/tests"))
from browser_live import provider

GENERATORS = """() => {
    const devices = navigator.mediaDevices
    if (!devices || !window.isSecureContext) throw new Error("No secure media context")
    let tracks=[], contexts=[], canvases=[]
    const synthetic = async ({video,audio}) => {
      let stream
      if (video && !audio) {
        const canvas = document.createElement("canvas")
        canvas.width=640
        canvas.height=360
        const c=canvas.getContext("2d")
        let step=0
        const render=() => {
          c.fillStyle="#142435"
          c.fillRect(0,0,640,360)
          c.fillStyle="#b8dddb"
          c.font="24px sans-serif"
          c.fillText("SkyLive   /   模拟画面",52,76)
          c.fillStyle="#70c5ba"
          for(let i=0;i<17;i++){
            const h=76+40*Math.cos(i/3+step/3)
            c.fillRect(52+i*32,294-h,22,h)
          }
          step++
        }
        render()
        const timer=setInterval(render,170)
        canvases.push([canvas,timer])
        stream=canvas.captureStream(6)
      } else if (audio && !video) {
        const ctx = new AudioContext()
        const tone=ctx.createOscillator(), gain=ctx.createGain(), dest=ctx.createMediaStreamDestination()
        gain.gain.value=.16
        tone.frequency.value=275
        tone.connect(gain).connect(dest)
        tone.start()
        await ctx.resume()
        contexts.push(ctx)
        stream=dest.stream
      } else throw new Error("unexpected test inputs")
      tracks.push(...stream.getTracks())
      return stream
    }
    Object.defineProperty(devices,'getUserMedia',{value:synthetic})
    Object.defineProperty(devices,'getDisplayMedia',{value:()=>Promise.reject(new Error("no display in tests"))})
    window.testState = () => tracks.map(t=>[t.kind,t.readyState])
    window.testEnd = () => {canvases.forEach(([,t])=>clearInterval(t));contexts.forEach(c=>c.close())}
    return devices.getUserMedia===synthetic && window.parent !== window
}"""


def exercise(app, captures, mode):
    messages = []
    with tempfile.TemporaryDirectory(prefix="da-media-", dir="/tmp") as tmp:
        root = Path(tmp)
        try:
            with (
                provider(messages) as conf,
                sync_playwright() as pw,
                launch(pw, app, root, 1, conf) as p,
            ):
                f = panel(p)
                assert f.evaluate(GENERATORS)
                button(f, "导入资料").click()
                f.locator("input[type=file]").first.set_input_files(
                    {
                        "name": "借阅记录.csv",
                        "mimeType": "text/csv",
                        "buffer": "类别,读者编号\n科普,A1\n工具,B2\n科普,A1\n少儿,C3\n".encode(),
                    }
                )
                f.get_by_text("加入项目", exact=False).last.click()
                expect(f.locator(".asset-node")).to_have_count(1)
                button(f, "SkyLive 视频对话").click()
                d = f.get_by_role("dialog")
                d.get_by_text(mode, exact=True).first.click()
                d.get_by_role("checkbox").first.check()
                button(f, "开始对话").click()
                try:
                    expect(button(f, "打断讲解")).to_be_enabled(timeout=15000)
                    button(f, "打断讲解").click()
                    expect(f.locator(".latest-marker")).to_contain_text("打断")
                    expect(f.locator(".sky-preview")).to_contain_text("读者编号", timeout=14000)
                    expect(f.locator("[data-wave] > svg")).to_be_visible()
                    button(f, "麦克风静音").click()
                    button(f, "打开麦克风").click()

                    def enough():
                        packets = [m for m in messages if isinstance(m, tuple)]
                        if mode == "摄像头":
                            return len({m[1] for m in packets if m[0] == "video"}) >= 2
                        return len(packets) >= 2 and all(m[0] == "audio" for m in packets)

                    until(enough, 13)
                    shot(p, captures, "10-" + mode)
                    state = f.evaluate("testState()")
                    expected = ["audio", "video"] if mode == "摄像头" else ["audio"]
                    assert sorted(s[0] for s in state) == expected and all(
                        s[1] == "live" for s in state
                    )
                    # Use the actual shell shortcut to switch away from this data editor.
                    p.keyboard.press("Meta+t")
                    p.locator(".xterm:visible").first.wait_for(timeout=18000)
                    until(lambda: "closed" in messages, 10)
                    assert all(s[1] == "ended" for s in f.evaluate("testState()"))
                    f.evaluate("testEnd()")
                    p.locator(DATA_TAB).first.click()
                    expect(button(panel(p), "SkyLive 视频对话")).to_be_visible()
                    print(
                        "Electron |",
                        mode,
                        "duplex, interrupt, mute, preview, tab switch released",
                        expected,
                        flush=True,
                    )
                except Exception:
                    if not f.is_detached():
                        print("panel", f.locator("body").inner_text()[-406:], flush=True)
                        print(
                            "synthetic streams",
                            f.evaluate("testState()"),
                            "messages",
                            len(messages),
                            flush=True,
                        )
                        shot(p, captures, "诊断-" + mode)
                    raise
        finally:
            stop_isolated_helpers(root)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("app", type=Path)
    ap.add_argument("--captures", type=Path)
    args = ap.parse_args()
    app = args.app.resolve(strict=True)
    with (app / "Contents/Info.plist").open("rb") as plist:
        assert plistlib.load(plist)["CFBundleIdentifier"] == "co.modelbest.dataagent.desktop"
    subprocess.run(["codesign", "--verify", "--deep", "--strict", app], check=True)
    if args.captures:
        args.captures.mkdir(exist_ok=False, parents=True)
    for mode in ["仅语音", "摄像头"]:
        exercise(app, args.captures, mode)
