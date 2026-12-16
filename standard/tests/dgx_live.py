"""Opt-in macOS check with synthetic Mandarin, a test workspace and a real local DGX tunnel."""

import base64
import json
import os
import subprocess
import sys
import time
import wave
from urllib.request import ProxyHandler, build_opener

import browser
import pytest
from browser import button, nav, shot
from playwright.sync_api import expect
from test_voice_o5 import PROFILE

app = browser.app

# Only the microphone source is synthetic. Web Audio still resamples the 16 kHz WAV
# into a 48 kHz MediaStream and plays back the actual 24 kHz model response at zero gain.
SOURCE = """(() => {
  const m=window.dgxTest={calls:0, samples:0, peak:0, rates:[]}
  const connect=AudioBufferSourceNode.prototype.connect
  AudioBufferSourceNode.prototype.connect=function(destination,...args) {
    if (destination===this.context.destination) {
      const sink=this.context.createGain()
      sink.gain.value=0
      sink.connect(destination)
      m.rates.push(this.buffer.sampleRate)
      m.samples+=this.buffer.length
      for (const sample of this.buffer.getChannelData(0)) m.peak=Math.max(m.peak, Math.abs(sample))
      return connect.call(this,sink)
    }
    return connect.call(this,destination,...args)
  }
  m.capture=async ({audio,video})=>{
    if (!audio || video) throw Error('expected audio only')
    m.calls++
    const ctx=new AudioContext({sampleRate:48000})
    const dest=ctx.createMediaStreamDestination()
    const source=ctx.createConstantSource()
    source.offset.value=0
    source.connect(dest)
    source.start()
    await ctx.resume()
    m.track=dest.stream.getAudioTracks()[0]
    m.play=b64=>{
      const bytes=Uint8Array.from(atob(b64), c=>c.charCodeAt(0))
      const pcm=new Int16Array(bytes.buffer)
      const b=ctx.createBuffer(1,pcm.length,16000)
      const ch=b.getChannelData(0)
      for (let i=0; i<pcm.length; i++) ch[i]=pcm[i]/32768
      const src=ctx.createBufferSource()
      src.buffer=b
      src.connect(dest)
      src.start(ctx.currentTime+0.15)
    }
    return dest.stream
  }
  Object.defineProperty(navigator,'mediaDevices',{configurable:true,value:{getUserMedia:m.capture}})
})()"""


def synthesize(folder, i, text):
    target = folder / f"utterance-{i}.wav"
    subprocess.run(
        [
            "say",
            "-v",
            "Tingting",
            "-r",
            "180",
            "-o",
            str(target),
            "--data-format=LEI16@16000",
            text,
        ],
        check=True,
    )
    with wave.open(str(target)) as f:
        assert (f.getnchannels(), f.getsampwidth(), f.getframerate()) == (1, 2, 16000)
        return base64.b64encode(f.readframes(f.getnframes())).decode()


def idle(timeout=5):
    with build_opener(ProxyHandler({})).open(
        "http://127.0.0.1:8045/health", timeout=timeout
    ) as response:
        data = json.load(response)
    assert data["ready"] is True and data["model"] == PROFILE["model"]
    assert type(data["busy"]) is bool
    return not data["busy"]


def wait_for_release():
    # A short-lived tunnel timeout during cleanup does not prove the slot is busy.
    # Only an explicit ready, idle response from this model counts as success.
    start = time.monotonic()
    last = "busy"
    while (remaining := start + 16 - time.monotonic()) > 0:
        try:
            if idle(timeout=min(3, remaining)):
                print(f"DGX released in {time.monotonic() - start:.2f}s", flush=True)
                return
            last = "busy"
        except OSError as exc:
            last = type(exc).__name__
        time.sleep(0.25)
    pytest.fail(f"DGX never reported an idle slot in 16 seconds ({last})")


@pytest.mark.skipif(
    sys.platform != "darwin" or os.getenv("DATAAGENT_DGX_LIVE") != "1",
    reason="Requires macOS and an explicitly enabled, idle DGX tunnel",
)
def test_live_dgx(app, tmp_path):
    p = app
    utterances = ["哪个区域营收最高？", "只看这个，按渠道分组。", "谁贡献了最多增长？"]
    audio = [synthesize(tmp_path, i, q) for i, q in enumerate(utterances)]
    resume = synthesize(tmp_path, len(audio), "等等，换华南。")
    assert idle(), "Check the tunnel or wait for the current session to end"
    p.add_init_script(SOURCE)
    p.reload()
    assert p.evaluate("navigator.mediaDevices.getUserMedia===dgxTest.capture")
    nav(p, "设置")
    button(p, "实时语音").click()
    form = p.locator("#duplex-settings")
    form.locator("[name=protocol]").select_option(PROFILE["protocol"])
    expect(form.locator("[name=base_url]")).to_have_value(PROFILE["base_url"])
    button(form, "保存配置").click()
    expect(p.locator(".da-duplex-panel .da-tag")).to_have_text("已配置")
    nav(p, "分析工作台")
    button(p, "启动 SkyLive").click()
    button(p, "展开 SkyLive").click()
    button(p, "语音输入").click()
    expect(p.locator(".da-co [name=local_dictation]")).to_be_checked()
    assert not p.locator(".da-co [name=sidecar]").is_checked()
    events = []

    def log(data):
        if isinstance(data, str):
            message = json.loads(data)
            t = message.get("type")
            if t in ("caption", "question", "notice", "error", "ready"):
                events.append(t)
                print(t, message.get("text", message.get("message", "")), flush=True)

    def watch(ws):
        ws.on("framereceived", log)
        ws.on(
            "framesent",
            lambda data: (
                print("interrupted", flush=True)
                if isinstance(data, str) and json.loads(data).get("type") == "interrupt"
                else None
            ),
        )

    p.on("websocket", watch)
    button(p, "开始连续对话").click()
    end = button(p, "结束连续对话")
    try:
        expect(button(p, "静音麦克风")).to_be_visible(timeout=161000)
        assert not idle()
        reply = p.locator(".da-co-reply")
        for i, clip in enumerate(audio):
            p.evaluate("(b64)=>dgxTest.play(b64)", clip)
            if i == 0:
                expect(reply).to_contain_text("27.4%", timeout=20000)
                expect(reply).to_contain_text("2,310,893")
                expect(reply).to_contain_text("华东")
            elif i == 1:
                expect(p.locator(".da-primary-number")).to_have_text("2,310,893", timeout=20000)
                expect(button(p, "采用结果")).to_be_visible()
            else:
                expect(reply).to_contain_text("42.79%", timeout=20000)
            shot(p, f"dgx-live-{i + 1}")
            print("verified", i + 1, reply.inner_text(), flush=True)
        assert events.count("question") == 3
        for _ in range(80):
            if p.evaluate("dgxTest.samples>24000"):
                break
            p.wait_for_timeout(200)
        assert p.evaluate(
            "dgxTest.calls===1 && dgxTest.rates.every(rate=>rate===24000) && dgxTest.samples>24000 && dgxTest.peak>0.01"
        )
        print("output samples", p.evaluate("dgxTest.samples"))
        button(p, "静音麦克风").click()
        expect(button(p, "恢复麦克风")).to_be_visible()
        # At least one whole input unit is due even when the browser stops capturing.
        p.wait_for_timeout(1250)
        assert not p.evaluate("dgxTest.track.enabled")
        assert not idle()
        button(p, "恢复麦克风").click()
        assert p.evaluate("dgxTest.track.enabled")
        p.evaluate("(b64)=>dgxTest.play(b64)", resume)
        expect(p.locator(".da-primary-number")).to_have_text("1,877,020", timeout=20000)
        assert events.count("question") == 4
        print("verified resume", p.locator(".da-primary-number").inner_text(), flush=True)
        shot(p, "dgx-live-resume")
    finally:
        if end.is_visible():
            end.click()
        wait_for_release()
    assert p.evaluate("dgxTest.track.readyState") == "ended"
