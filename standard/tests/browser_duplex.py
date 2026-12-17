"""End-to-end real HTTP, WebSocket, Web Audio and a synthetic Chromium microphone."""

import base64
import json
from threading import Event
from urllib.parse import urljoin

import browser
import pytest
from browser import button, nav, shot
from playwright.sync_api import expect
from test_voice_gateway import KEY, gateway

app = browser.app


def settings(page, config):
    nav(page, "设置")
    button(page, "实时语音").click()
    form = page.locator("#duplex-settings")
    form.locator("select[name=protocol]").select_option(config["protocol"])
    for k in ("base_url", "model", "api_key"):
        form.locator("[name=" + k + "]").fill(config[k])
    return form


def test_duplex_setup_preserves_chat_and_mic_privacy(app):
    p = app
    with gateway("minicpm") as (cfg, events):
        form = settings(p, cfg)
        shot(p, "duplex-setup")
        button(form, "测试连接").click()
        expect(form.locator(".da-connection-result")).to_contain_text("握手成功")
        expect(form.locator(".da-connection-result")).to_contain_text("16 kHz")
        button(form, "保存配置").click()
        expect(p.locator(".da-duplex-panel .da-tag")).to_have_text("已配置")
        expect(form.locator("[name=api_key]")).to_have_value("")
        assert KEY not in p.content()
        button(p, "模型 API").click()
        expect(p.locator("#model-settings [name=base_url]")).to_have_value("")
        nav(p, "分析工作台")
        button(p, "启动 SkyLive").click()
        button(p, "展开 SkyLive").click()
        button(p, "语音输入").click()
        expect(p.locator(".da-co-permission")).to_contain_text("voice-test")
        expect(button(p, "开始连续对话")).to_be_visible()
        button(p, "暂不开启").click()
        assert len([e for e in events if e["type"] == "session.init"]) == 1
        page_url = p.url.split("#")[0] + "#settings/duplex"
        p.goto(page_url)
        p.reload()
        expect(form).to_be_visible()
        button(form, "清除配置").click()
        button(form, "确认清除").click()
        expect(p.locator(".da-duplex-panel .da-tag")).to_have_text("未配置")


def test_realtime_switch_from_dgx_preserves_credentials_boundary(app):
    from test_voice_o5 import PROFILE

    p = app
    assert p.request.post(urljoin(p.url, "/api/settings/duplex"), data=PROFILE).ok
    p.add_init_script(SYNTHETIC)
    p.reload()
    nav(p, "设置")
    button(p, "实时语音").click()
    f = p.locator("#duplex-settings")
    protocol = f.locator("[name=protocol]")
    key = f.locator("[name=api_key]")
    effort = f.locator("[name=reasoning_effort]")
    url = f.locator("[name=base_url]")
    model = f.locator("[name=model]")
    with gateway("openai") as (cfg, events):
        expect(protocol).to_have_value("agentcpm-o5")
        expect(effort).to_be_hidden()
        protocol.select_option("openai")
        expect(url).to_have_value("")
        expect(effort).to_be_visible(timeout=1800)
        expect(effort.locator("option[value=none],option[value=max]")).to_have_count(0)
        url.fill(cfg["base_url"] + "/v1/realtime?model=voice-test")
        expect(model).to_have_value("voice-test")
        expect(url).to_have_value(cfg["base_url"] + "/v1/realtime")
        effort.select_option("low")
        key.fill(KEY)
        expect(f.locator(".da-endpoint")).to_contain_text(
            cfg["base_url"] + "/v1/realtime?model=voice-test"
        )
        assert not events
        button(f, "测试连接").click()
        expect(f.locator(".da-connection-result")).to_contain_text("握手成功")
        assert (
            p.request.get(urljoin(p.url, "/api/settings/duplex")).json()["protocol"]
            == "agentcpm-o5"
        )
        assert p.evaluate("simMic.captures") == 0 and len(events) == 1
        assert events[0]["session"]["reasoning"] == {"effort": "low"}
        button(f, "保存配置").click()
        expect(f.locator(".da-connection-result")).to_contain_text("已保存")
        p.reload()
        expect(effort).to_have_value("low")
        expect(key).to_have_value("")
        assert KEY not in p.content()
        shot(p, "openai-realtime-settings")
        key.fill("newly-typed-test-key")
        f.locator("summary").click()
        f.locator("[name=share_summary]").check()
        protocol.select_option("o5-realtime")
        expect(key).to_have_value("")
        expect(effort).to_be_hidden()
        expect(f.locator("[name=share_summary]")).not_to_be_checked()
        expect(f.locator("[name=use_model_profile]")).to_be_visible()
        protocol.select_option("agentcpm-o5")
        expect(url).to_have_value(PROFILE["base_url"])
        expect(key).to_be_hidden()
        assert len(events) == 1


SYNTHETIC = """(() => {
  const mic=window.simMic={captures:0,starts:0,stops:0}
  const play=AudioBufferSourceNode.prototype.start, stop=AudioBufferSourceNode.prototype.stop
  AudioBufferSourceNode.prototype.start=function(...a) {
    mic.starts++;mic.rate=this.buffer.sampleRate; mic.frames=this.buffer.length
    return play.apply(this,a)
  }
  AudioBufferSourceNode.prototype.stop=function(...a) {mic.stops++;return stop.apply(this,a)}
  mic.capture=async (constraints)=>{
    if (!constraints.audio || constraints.video) throw Error('audio only')
    mic.captures++
    const ctx=new AudioContext({sampleRate:44100})
    const osc=ctx.createOscillator()
    osc.frequency.value=438
    mic.volume=ctx.createGain()
    mic.volume.gain.value=0
    const dest=ctx.createMediaStreamDestination()
    osc.connect(mic.volume).connect(dest)
    await ctx.resume()
    osc.start()
    mic.track=dest.stream.getAudioTracks()[0]
    return dest.stream
  }
  Object.defineProperty(navigator,'mediaDevices',{configurable:true,value:{getUserMedia:mic.capture}})
})()"""


def start_audio(page, config, *, use_model_echo=False):
    page.add_init_script(SYNTHETIC)
    assert page.request.post(urljoin(page.url, "/api/settings/duplex"), data=config).ok
    page.reload()
    assert page.evaluate(
        "typeof simMic.capture==='function' && navigator.mediaDevices.getUserMedia===simMic.capture"
    )
    button(page, "启动 SkyLive").click()
    button(page, "展开 SkyLive").click()
    button(page, "语音输入").click()
    local = page.locator(".da-co [name=local_dictation]")
    if use_model_echo and local.is_visible():
        local.uncheck()
    assert page.evaluate("simMic.captures") == 0
    button(page, "开始连续对话").click()
    expect(button(page, "静音麦克风")).to_be_visible(timeout=10000)


def send_call(send, index, q):
    send("input_audio_buffer.speech_started", item_id="speech_" + index)
    send("input_audio_buffer.speech_stopped", item_id="speech_" + index)
    send("response.created", response={"id": "turn_" + index})
    call = {
        "type": "function_call",
        "name": "analyze_view",
        "call_id": "invocation_" + index,
        "arguments": json.dumps({"question": q}),
    }
    send("response.done", response={"id": "turn_" + index, "status": "completed", "output": [call]})


@pytest.mark.parametrize("server_first", [False, True])
def test_real_browser_audio_loopback_and_natural_interruption(app, server_first):
    playing = Event()

    def active(ws, read, send):
        def until(kind):
            while True:
                msg = read()
                if msg["type"] == kind:
                    return msg

        assert len(base64.b64decode(until("input_audio_buffer.append")["audio"])) == 960
        send_call(send, "1", "哪个区域营收最高？")
        result = until("conversation.item.create")["item"]
        assert result["call_id"] == "invocation_1"
        assert json.loads(result["output"]) == {"status": "guided"}
        until("response.create")
        send("response.created", response={"id": "reply1"})
        send(
            "response.output_audio.delta",
            response_id="reply1",
            item_id="audio1",
            delta=base64.b64encode(b"\x01\x00" * 96000).decode(),
        )
        if server_first:
            assert playing.wait(4)
            send("input_audio_buffer.speech_started", item_id="speech_2")
        else:
            until("response.cancel")
        cut = until("conversation.item.truncate")
        assert cut["item_id"] == "audio1" and 0 <= cut["audio_end_ms"] < 4000
        send(
            "response.output_audio.delta", response_id="reply1", item_id="audio1", delta="AAAAAA=="
        )
        until("input_audio_buffer.append")
        send_call(send, "2", "只看这个，按渠道分组")
        result = until("conversation.item.create")["item"]
        assert result["call_id"] == "invocation_2"
        assert json.loads(result["output"]) == {"status": "preview"}
        until("response.create")
        while read():
            pass

    p = app
    with gateway("openai", active=active) as (config, events):
        start_audio(p, config)
        expect(p.locator(".da-co-reply")).to_contain_text("华东营收最高")
        expect(p.locator(".da-co-state")).to_have_text("正在回答")
        assert p.evaluate("[simMic.rate,simMic.frames,simMic.captures]") == [24000, 96000, 1]
        shot(p, "voice-speaking")
        playing.set()
        if not server_first:
            p.evaluate("simMic.volume.gain.value=.1")
        expect(p.locator(".da-co-state")).not_to_have_text("正在回答", timeout=2000)
        assert p.evaluate("simMic.stops") == 1
        p.evaluate("simMic.volume.gain.value=0")
        expect(p.locator(".da-primary-number")).to_have_text("2,310,893")
        expect(button(p, "采用结果")).to_be_visible()
        assert p.evaluate("simMic.starts") == 1
        button(p, "静音麦克风").click()
        assert not p.evaluate("simMic.track.enabled")
        button(p, "恢复麦克风").click()
        assert p.evaluate("simMic.track.enabled")
        shot(p, "voice-live")
        button(p, "结束连续对话").click()
        assert p.evaluate("simMic.track.readyState") == "ended"
        button(p, "结束协作").click()
        expect(button(p, "采用结果")).to_be_visible()
        nav(p, "追踪记录")
        expect(p.locator("#view")).to_contain_text("语音打断")
        assert KEY not in p.content()
    assert len([e for e in events if e["type"] == "input_audio_buffer.append"]) > 2


@pytest.mark.parametrize("video", [False, True])
def test_minicpm_omni_steps_use_only_opted_in_chart(app, video):
    def active(ws, read, send):
        for i, q in enumerate(("哪个区域营收最高？", "只看这个，按渠道分组", "谁贡献了最多增长？")):
            chunk = read()
            assert chunk["type"] == "input.append"
            payload = chunk["input"]
            assert len(base64.b64decode(payload["audio"])) == 64000
            if video:
                jpeg = base64.b64decode(payload["video_frames"][0])
                assert jpeg.startswith(b"\xff\xd8") and len(jpeg) < 128000
            else:
                assert "video_frames" not in payload
            key = "session-response-" + str(i)
            send("response.output.delta", kind="text", text="你问的是，" + q, response_id=key)
            send("response.output.delta", kind="audio", audio="AAAAAA==", response_id=key)
            send("response.output.delta", kind="listen")
        while read():
            pass

    p = app
    with gateway("minicpm", active=active, video=video) as (config, events):
        p.add_init_script(SYNTHETIC)
        assert p.request.post(urljoin(p.url, "/api/settings/duplex"), data=config).ok
        p.reload()
        assert p.evaluate(
            "typeof simMic.capture==='function' && navigator.mediaDevices.getUserMedia===simMic.capture"
        )
        button(p, "启动 SkyLive").click()
        button(p, "展开 SkyLive").click()
        button(p, "语音输入").click()
        share = p.locator(".da-co [name=video]")
        expect(share).not_to_be_checked()
        if video:
            share.check()
            shot(p, "share-chart")
        button(p, "开始连续对话").click()
        expect(p.locator(".da-co-reply")).to_contain_text("27.4%")
        expect(p.locator(".da-primary-number")).to_have_text("2,310,893")
        expect(p.locator(".da-co-reply")).to_contain_text("42.79%")
        expect(button(p, "采用结果")).to_be_visible()
        assert p.evaluate("simMic.rate") == 24000
        assert p.evaluate("simMic.track.readyState") == "live"
        button(p, "搜索页面").click()
        assert p.evaluate("simMic.track.readyState") == "ended"
        p.keyboard.press("Escape")
        expect(button(p, "结束连续对话")).not_to_be_visible()
        button(p, "结束协作").click()
        expect(button(p, "采用结果")).to_be_visible()
    assert len([x for x in events if x["type"] == "input.append"]) >= 3


def test_native_can_read_verified_results_and_stop_on_speech(app):
    """Optional browser narration speaks only local numbers. No raw device or internet."""
    from browser_voice import MOCK_SPEECH

    def active(ws, read, send):
        read()
        for kind, args in [
            ("text", {"text": "你问的是，哪个区域营收最高？"}),
            ("audio", {"audio": "AAAAAA=="}),
            ("listen", {}),
        ]:
            send("response.output.delta", kind=kind, response_id="native", **args)
        while read():
            pass

    p = app
    with gateway("minicpm", active=active) as (config, _):
        p.add_init_script(MOCK_SPEECH)
        p.add_init_script(SYNTHETIC)
        assert p.request.post(urljoin(p.url, "/api/settings/duplex"), data=config).ok
        p.reload()
        assert p.evaluate(
            "typeof simMic.capture==='function' && navigator.mediaDevices.getUserMedia===simMic.capture"
        )
        button(p, "启动 SkyLive").click()
        button(p, "展开 SkyLive").click()
        button(p, "协作选项").click()
        p.get_by_label("通过浏览器朗读讲解").check()
        button(p, "开始连续对话").click()
        button(p, "开始连续对话").click()
        expect(p.locator(".da-co-state")).to_have_text("正在朗读")
        assert "2,310,893" in p.evaluate("log.outputs[0].text")
        assert p.evaluate("[simMic.starts,log.inputs.length]") == [0, 0]
        p.evaluate("simMic.volume.gain.value=.1")
        expect(p.locator(".da-co-state")).to_have_text("正在聆听")
        assert p.evaluate("log.canceled") == 1
        button(p, "结束连续对话").click()
        assert p.evaluate("simMic.track.readyState") == "ended"


def test_failed_stream_restores_keyboard_and_stops_the_microphone(app):
    def active(ws, read, send):
        read()
        send("error", error={"code": "rate_limit_exceeded", "message": KEY})

    p = app
    with gateway("openai", active=active) as (cfg, _):
        p.add_init_script(SYNTHETIC)
        assert p.request.post(urljoin(p.url, "/api/settings/duplex"), data=cfg).ok
        p.reload()
        assert p.evaluate(
            "typeof simMic.capture==='function' && navigator.mediaDevices.getUserMedia===simMic.capture"
        )
        button(p, "启动 SkyLive").click()
        button(p, "展开 SkyLive").click()
        button(p, "语音输入").click()
        button(p, "开始连续对话").click()
        expect(p.locator(".da-co-reply")).to_contain_text("额度")
        assert KEY not in p.content()
        assert p.evaluate("simMic.track.readyState") == "ended"
        button(p, "展开 SkyLive").click()
        field = p.get_by_label("协作指令", exact=True)
        field.fill("哪个区域营收最高？")
        field.press("Enter")
        expect(p.locator(".da-co-reply")).to_contain_text("2,310,893")


def test_microphone_refusal_closes_audio_without_uploading(app):
    p = app
    with gateway("openai") as (config, events):
        p.add_init_script("""Object.defineProperty(navigator,'mediaDevices',{configurable:true,
           value:{refused:true,getUserMedia:async()=>{throw new DOMException('Denied','NotAllowedError')}}})""")
        assert p.request.post(urljoin(p.url, "/api/settings/duplex"), data=config).ok
        p.reload()
        assert p.evaluate("navigator.mediaDevices.refused")
        button(p, "启动 SkyLive").click()
        button(p, "展开 SkyLive").click()
        button(p, "语音输入").click()
        button(p, "开始连续对话").click()
        expect(p.locator(".da-co-reply")).to_contain_text("麦克风")
        expect(button(p, "结束连续对话")).not_to_be_visible()
        button(p, "展开 SkyLive").click()
        expect(p.get_by_label("协作指令", exact=True)).to_be_focused()
    assert [e["type"] for e in events] == ["session.update"]


def test_sidecar_only_final_text_is_traced_and_model_echo_is_ignored(app):
    from browser_voice import MOCK_SPEECH

    echo_sent = Event()

    def active(ws, read, send):
        assert read()["type"] == "input.append"
        send("response.output.delta", kind="text", response_id="sidecar1", text="你问的是，华东")
        send("response.output.delta", kind="listen", response_id="sidecar1")
        echo_sent.set()
        while read():
            pass

    p = app
    with gateway("minicpm", active=active) as (config, _):
        p.add_init_script(MOCK_SPEECH)
        p.add_init_script(SYNTHETIC)
        assert p.request.post(urljoin(p.url, "/api/settings/duplex"), data=config).ok
        p.reload()
        assert p.evaluate(
            "typeof simMic.capture==='function' && navigator.mediaDevices.getUserMedia===simMic.capture"
        )
        button(p, "启动 SkyLive").click()
        button(p, "展开 SkyLive").click()
        button(p, "语音输入").click()
        p.locator(".da-co [name=sidecar]").check()
        button(p, "开始连续对话").click()
        expect(button(p, "静音麦克风")).to_be_visible()
        p.evaluate("log.inputs[0].onresult(results(['华东',false]))")
        assert echo_sent.wait(3)
        assert not p.locator(".da-preview-bar").count()
        p.evaluate("log.inputs[0].onresult(results(['只看华南，按渠道拆',true]))")
        expect(p.locator(".da-primary-number")).to_have_text("1,877,020")
        button(p, "结束连续对话").click()
        assert p.evaluate("log.inputs[0].aborted")
        trace = p.request.get(urljoin(p.url, "/api/analysis/traces")).json()["sessions"][0]
        events = p.request.get(urljoin(p.url, "/api/analysis/traces/" + trace["id"])).json()[
            "events"
        ]
        kinds = [e["kind"] for e in events]
        assert kinds.count("voice_question") == 1 and kinds.count("accepted") == 1
        assert "只看华南" not in str(events)


def test_dgx_spark_preset_uses_local_tunnel_without_key_or_video(app):
    from test_voice_o5 import PROFILE, dgx

    p = app
    nav(p, "设置")
    button(p, "实时语音").click()
    form = p.locator("#duplex-settings")
    protocol = form.locator("[name=protocol]")
    form.locator("[name=api_key]").fill(KEY)
    protocol.select_option(PROFILE["protocol"], timeout=1500)
    expect(form.locator("[name=base_url]")).to_have_value(PROFILE["base_url"])
    expect(form.locator("[name=model]")).to_have_value(PROFILE["model"])
    expect(form.locator("[name=api_key]")).to_be_hidden()
    expect(form.locator("[name=api_key]")).to_have_value("")
    expect(form.locator("[name=remember]")).to_be_hidden()
    expect(form).to_contain_text("SSH")
    shot(p, "dgx-setup")
    protocol.select_option("openai")
    expect(form.locator("[name=base_url]")).to_have_value("")
    expect(form.locator("[name=api_key]")).to_be_visible()
    protocol.select_option(PROFILE["protocol"])
    with dgx() as (cfg, events, closed):
        form.locator("[name=base_url]").fill(cfg["base_url"])
        button(form, "测试连接").click()
        expect(form.locator(".da-connection-result")).to_contain_text("握手成功")
        expect(form.locator(".da-connection-result")).to_contain_text("AgentCPM O5")
        assert closed.wait(1)
        button(form, "保存配置").click()
        expect(p.locator(".da-duplex-panel .da-tag")).to_have_text("已配置")
        button(p, "模型 API").click()
        expect(p.locator("#model-settings [name=base_url]")).to_have_value("")
        nav(p, "分析工作台")
        button(p, "启动 SkyLive").click()
        button(p, "展开 SkyLive").click()
        button(p, "语音输入").click()
        expect(p.locator(".da-co-permission")).to_contain_text("10 分钟")
        expect(p.locator(".da-co [name=video]")).to_be_hidden()
        shot(p, "dgx-permit")
        button(p, "暂不开启").click()
        assert events == ["health", "session.init", "session.close"]


def test_dgx_turn_boundary_and_private_live_captions(app):
    from test_voice_o5 import AUDIO, dgx, unit

    def active(read, send):
        unit(read, send, 0)
        send("response.spoken.delta", unit_index=0, steps=[{"text": "你问的是，哪个区域"}])
        send("response.spoken.delta", unit_index=0, audio=AUDIO, sample_rate=24000)
        unit(read, send, 1)
        send("response.spoken.delta", unit_index=1, steps=[{"text": "营收最高？"}])
        send("response.spoken.delta", unit_index=1, audio=AUDIO, sample_rate=24000)
        unit(read, send, 2)
        send("response.spoken.end", unit_index=2, reason="turn_eos")

    p = app
    with dgx(active) as (cfg, _, closed):
        start_audio(p, cfg, use_model_echo=True)
        reply = p.locator(".da-co-reply")
        expect(reply).to_contain_text("你问的是，哪个区域")
        expect(reply).not_to_contain_text("27.4%")
        expect(reply).to_contain_text("请核对模型复述")
        expect(reply).not_to_contain_text("27.4%")
        shot(p, "dgx-review")
        button(p, "确认试算").click()
        expect(reply).to_contain_text("27.4%")
        assert p.evaluate("simMic.rate===24000 && simMic.starts===2")
        button(p, "结束连续对话").click()
        assert closed.wait(3)
        assert p.evaluate("simMic.track.readyState") == "ended"
        expect(reply).not_to_contain_text("你问的是")


def test_answer_filter_separates_real_reconnections_and_playback(app):
    def active(ws, read, send):
        assert read()["type"] == "input_audio_buffer.append"
        send("response.created", response={"id": "repeated-provider-id"})
        send(
            "response.output_audio.delta",
            response_id="repeated-provider-id",
            item_id="test-item",
            delta=base64.b64encode(b"\x01\x00" * 6000).decode(),
        )
        send("response.done", response={"id": "repeated-provider-id", "status": "completed"})
        for _ in ws:
            pass

    p = app
    with gateway("openai", active=active) as (config, _):
        start_audio(p, config)
        for i in (1, 2):
            if i == 2:
                button(p, "展开 SkyLive").click()
                button(p, "语音输入").click()
                button(p, "开始连续对话").click()
            p.wait_for_function("n => simMic.starts === n", arg=i)
            expect(p.locator(".da-co-state")).to_have_text("正在聆听")
            button(p, "结束连续对话").click()
        nav(p, "追踪记录")
        select = p.get_by_label("回答编号")
        expect(select.locator("option")).to_have_count(3)
        for i in (1, 2):
            select.select_option(index=i)
            rows = p.locator("[data-seq]")
            expect(rows).to_have_count(3)
            expect(rows.nth(0)).to_contain_text("收到音频")
            expect(rows.nth(1)).to_contain_text("开始播放")
            expect(rows.nth(2)).to_contain_text("播放完成")
            rows.nth(2).click()
            detail = p.get_by_role("region", name="事件详情")
            expect(detail).to_contain_text(f"连接 M{i}")
            expect(detail).to_contain_text("本机已播 250 ms")
            expect(detail).not_to_contain_text("repeated-provider-id")
        shot(p, "reconnected-playback")


def test_stop_during_first_audio_buffer_reports_real_progress_and_no_completion(app):
    def active(ws, read, send):
        assert read()["type"] == "input_audio_buffer.append"
        send("response.created", response={"id": "private-buffer"})
        send(
            "response.output_audio.delta",
            response_id="private-buffer",
            item_id="a",
            delta=base64.b64encode(b"\x01\x00" * 96000).decode(),
        )
        send("response.done", response={"id": "private-buffer", "status": "completed"})
        for _ in ws:
            pass

    p = app
    with gateway("openai", active=active) as (config, _):
        start_audio(p, config)
        expect(p.locator(".da-co-state")).to_have_text("正在回答")
        # The source is still playing. A receipt only at onended is too late for interruptions.
        api = urljoin(p.url, "/api/analysis/traces")
        key = p.request.get(api).json()["sessions"][0]["id"]

        def reports():
            events = p.request.get(api + "/" + key).json()["events"]
            return [e["meta"] for e in events if e["kind"] == "playback"]

        def observed(kind):
            return p.evaluate(
                """async ([id,kind]) => {
              const until = performance.now() + 2100
              while (performance.now() < until) {
                const data = await (await fetch('/api/analysis/traces/'+id)).json()
                if (data.events.some(e=>e.kind===kind)) return true
                await new Promise(resolve => setTimeout(resolve, 50))
              }
              return false
            }""",
                [key, kind],
            )

        assert observed("playback")
        assert [e["phase"] for e in reports()] == ["started"]
        button(p, "结束连续对话").click()
        assert observed("voice_close")
        results = reports()
        assert [e["phase"] for e in results] == ["started", "stopped"]
        assert 0 < results[-1]["played_ms"] < 4000
        assert p.evaluate("simMic.stops") == 1


def test_lost_model_connection_offers_consent_and_reuses_live_analysis(app):
    drop = Event()
    sockets = []

    def active(ws, read, send):
        sockets.append(ws)
        assert read()["type"] == "input_audio_buffer.append"
        if len(sockets) == 1:
            assert drop.wait(5)
            send("session.closed")
        else:
            send_call(send, "2", "哪个区域营收最高？")
        for _ in ws:
            pass

    p = app
    with gateway("openai", active=active) as (config, _):
        start_audio(p, config)
        api = urljoin(p.url, "/api/analysis/traces")
        sid = p.request.get(api).json()["sessions"][0]["id"]
        drop.set()
        retry = button(p, "重新连接语音")
        expect(retry).to_be_visible()
        assert p.evaluate("simMic.track.readyState") == "ended"
        shot(p, "model-disconnected")
        retry.click()
        expect(p.locator(".da-co-permission")).to_be_visible()
        assert len(sockets) == 1 and p.evaluate("simMic.captures") == 1
        button(p, "开始连续对话").click()
        expect(p.locator(".da-co-reply")).to_contain_text("华东营收最高")
        assert len(sockets) == 2 and p.evaluate("simMic.captures") == 2
        button(p, "结束连续对话").click()
        traces = p.request.get(api + "/" + sid).json()["events"]
        assert [e["meta"]["model_session_id"] for e in traces if e["kind"] == "voice_open"] == [
            "M1",
            "M2",
        ]
        assert (
            next(e for e in traces if e["kind"] == "voice_close")["meta"]["phase"] == "disconnected"
        )
        assert sum(e["kind"] == "accepted" for e in traces) == 1
        assert all("invocation_" not in str(e) for e in traces)


def test_last_playback_receipt_uses_sample_count_across_short_chunks(app):
    # 10 chunks of 240 PCM samples at 24 kHz are exactly 100 ms.
    measured = app.evaluate("""async () => {
      const { Playback } = await import('/web/voice-playback.js')
      const rate = 24000, ctx = new OfflineAudioContext(1, rate, rate)
      const player = new Playback(ctx, () => {}, () => {})
      const data = btoa(String.fromCharCode(...new Uint8Array(480)))
      for (let seq = 1; seq <= 10; ++seq)
        player.append({response: 1, seq, format: 'pcm16', data}, rate)
      await ctx.startRendering()
      await new Promise(resolve => {
        const drain = () => player.playing ? requestAnimationFrame(drain) : resolve()
        drain()
      })
      return player.played
    }""")
    assert measured == 100
