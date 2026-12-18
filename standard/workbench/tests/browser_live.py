"""End-to-end SkyLive with a local provider double, synthetic PCM, and Chromium test media."""

import base64
import json
import math
import threading
import wave
from array import array
from contextlib import contextmanager
from hashlib import sha256

from browser_support import btn, example, field, page_for, pick, serve, snap, submit, tap
from playwright.sync_api import expect
from websockets.sync.server import serve as ws_server


def sample(i, rate):
    t = i / rate
    return (
        0.23
        * math.sin(t * math.tau * 270)
        * (0.53 + 0.32 * math.sin(17 * t) + 0.15 * math.sin(32 * t))
    )


def media_flags(tmp):
    wav = tmp / "test.wav"
    with wave.open(str(wav), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(48000)
        samples = array(
            "h",
            (
                round(32767 * sample(i, 48000))
                if 0.25 < i / 48000 < 0.88 or 3.1 < i / 48000 < 3.65
                else 0
                for i in range(5 * 48000)
            ),
        )
        out.writeframes(samples.tobytes())
    return [
        "--use-fake-device-for-media-stream",
        "--use-fake-ui-for-media-stream",
        "--use-file-for-fake-audio-capture=" + str(wav),
    ]


@contextmanager
def provider(messages):
    audio = base64.b64encode(
        array("f", (sample(i, 24000) for i in range(18000))).tobytes()
    ).decode()

    def connection(ws):
        def send(packet_type, **kwargs):
            ws.send(json.dumps({"type": packet_type, **kwargs}))

        messages.append(ws.request.path)
        send("session.queue_done")
        assert json.loads(ws.recv())["type"] == "session.init"
        send("session.created", mode="full_duplex", session_id="sample")
        first = True
        for packet in ws:
            data = json.loads(packet)
            if data["type"] == "session.close":
                messages.append("closed")
                return
            if data["type"] != "input.append":
                continue
            chunk = data["input"]
            assert len(base64.b64decode(chunk["audio"])) == 64000
            if chunk.get("video_frames"):
                buf = base64.b64decode(chunk["video_frames"][0])
                assert (
                    buf.startswith(b"\xff\xd8") and buf.endswith(b"\xff\xd9") and len(buf) <= 128000
                )
                messages.append(("video", sha256(buf).hexdigest()))
            else:
                messages.append(("audio",))
            if first:
                first = False
                for i in range(4):
                    send(
                        "response.output.delta",
                        kind="audio",
                        response_id="r1",
                        chunk_seq=i + 1,
                        audio=audio,
                    )
                send(
                    "response.output.delta",
                    kind="text",
                    response_id="r1",
                    text="你问的是，@借阅记录 按类别读者编号去重计数。",
                )
                send("response.output.delta", kind="listen", response_id="r1")
            else:
                send("response.output.delta", kind="listen")

    with ws_server(connection, "127.0.0.1", 0, close_timeout=1) as server:
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            yield {
                "DATAAGENT_DUPLEX_URL": "ws://127.0.0.1:" + str(server.socket.getsockname()[1]),
                "DATAAGENT_DUPLEX_PROTOCOL": "minicpm",
                "DATAAGENT_DUPLEX_MODEL": "test-duplex",
            }
        finally:
            server.shutdown()
            t.join(2)


def test_text_preview_end_and_adopt(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        example(p)
        btn(p, "SkyLive 视频对话").click()
        tap(p, "当前内容")
        expect(btn(p, "开始对话")).to_be_disabled()
        btn(p, "开启文字预览").click()
        submit(p, "@借阅记录 按类别读者编号去重计数")
        expect(p.locator(".sky-preview")).to_contain_text("119")
        snap(p, "预览")
        btn(p, "结束").click()
        btn(p, "结束会话").click()
        p.reload()
        expect(p.locator(".exchange")).to_have_count(1)
        btn(p, "采用").click()
        expect(p.locator(".exchange")).to_have_count(2)
        expect(p.locator(".response").last).to_contain_text("SkyLive · 已采用")
        expect(p.locator(".job-adopt")).to_have_count(0)


def test_actual_duplex_adapter_uses_project_scope_and_real_playback(tmp_path):
    logs = []
    with (
        provider(logs) as conf,
        serve(tmp_path, conf) as url,
        page_for(url, media_flags(tmp_path)) as p,
    ):
        example(p)
        btn(p, "SkyLive 视频对话").click()
        tap(p, "当前内容")
        p.get_by_role("checkbox").check()
        snap(p, "共享选择")
        btn(p, "开始对话").click()
        expect(p.locator(".sky-preview")).to_contain_text("119", timeout=8000)
        expect(p.locator(".duet-copy")).to_contain_text("按类别")
        assert logs[0].endswith("mode=video")
        expect(p.locator("[data-wave] > svg")).to_be_visible()
        expect(p.locator("[data-wave] svg g").first.locator("line").first).to_be_attached()
        expect(p.locator("[data-wave] svg g").last.locator("line").first).to_be_attached()
        expect(btn(p, "回听插话")).to_be_visible(timeout=5500)
        p.wait_for_timeout(580)
        snap(p, "实时讨论")
        assert len({v[1] for v in logs if isinstance(v, tuple) and v[0] == "video"}) >= 2
        btn(p, "回听插话").click()
        expect(btn(p, "停止回听")).to_be_visible()
        expect(btn(p, "打开麦克风")).to_be_disabled()
        btn(p, "停止回听").click()
        btn(p, "选择回听范围").click()
        p.get_by_label("选择回听位置").press("End")
        btn(p, "回听 0 秒前").click()
        expect(btn(p, "停止回听")).to_be_visible()
        btn(p, "停止回听").click()
        btn(p, "收起回听范围").click()
        btn(p, "麦克风静音").click()
        expect(btn(p, "打开麦克风")).to_be_enabled()
        btn(p, "打开麦克风").click()
        btn(p, "关闭扬声器").click()
        btn(p, "打开扬声器").click()
        pick(p, "数据关系画布")
        btn(p, "SkyLive · 返回对话").click()
        btn(p, "文字输入").click()
        submit(p, "@借阅记录 记录数")
        expect(p.locator(".sky-preview h3")).to_contain_text("记录数")
        btn(p, "结束").click()
        btn(p, "结束会话").click()
        btn(p, "采用").click()
        expect(p.locator(".response").last.locator(".single-number")).to_contain_text("258")
        assert "closed" in logs


def test_audio_only_and_combined_video(tmp_path):
    logs = []
    with (
        provider(logs) as conf,
        serve(tmp_path, conf) as url,
        page_for(url, media_flags(tmp_path)) as p,
    ):
        example(p)
        for mode in ("仅语音", "组合画面", "摄像头"):
            btn(p, "SkyLive 视频对话").click()
            tap(p, mode)
            btn(p, "开始对话").click()
            expect(btn(p, "打断讲解")).to_be_enabled(timeout=8200)
            btn(p, "打断讲解").click()
            expect(p.locator(".latest-marker")).to_contain_text("打断")
            expect(p.locator(".sky-preview")).to_contain_text("119")
            btn(p, "结束").click()
            btn(p, "结束会话").click()
            expect(field(p)).to_be_visible()
            btn(p, "丢弃预览").click()
            expect(p.locator(".job-line")).to_have_count(0)
        assert any(v == ("audio",) for v in logs)
        assert any(isinstance(v, tuple) and v[0] == "video" for v in logs)


def test_window_device_boundary_and_denied_capture_return_to_text(tmp_path):
    logs = []
    with (
        provider(logs) as conf,
        serve(tmp_path, conf) as url,
        page_for(url, media_flags(tmp_path)) as p,
    ):
        example(p)
        # An isolated browser test double exposes Chromium's synthetic video, never the desktop.
        p.evaluate("""()=>{
            let device=navigator.mediaDevices
            window.videoTracks=[]
            device.getDisplayMedia=async (options)=>{
              if(options.video.displaySurface!=='window'||options.audio!==false||options.monitorTypeSurfaces!=='exclude')throw Error('wrong source')
              if(window.capture==='denied')throw new DOMException('denied','NotAllowedError')
              const stream=await device.getUserMedia({video:true,audio:false})
              const track=stream.getVideoTracks()[0]
              const get=track.getSettings.bind(track)
              const surface=window.capture
              track.getSettings=()=>({...get(),displaySurface:surface})
              window.videoTracks.push(track)
              return stream
            }
        }""")
        for source in ("denied", "monitor", "window"):
            p.evaluate("surface=>window.capture=surface", source)
            btn(p, "SkyLive 视频对话").click()
            tap(p, "窗口")
            btn(p, "开始对话").click()
            if source == "window":
                expect(p.locator(".sky-preview")).to_contain_text("119", timeout=8000)
                assert any(isinstance(m, tuple) and m[0] == "video" for m in logs)
            else:
                expect(p.locator("[data-live=text]")).to_be_visible()
                expect(p.locator(".sky-notice")).to_contain_text(
                    "权限" if source == "denied" else "一个窗口"
                )
                assert not logs
            btn(p, "结束").click()
            btn(p, "结束会话").click()
            expect(p.locator(".live-dock")).to_have_count(0)
            assert p.evaluate("window.videoTracks.every(t=>t.readyState==='ended')")


def test_live_end_choices_while_request_is_in_flight(tmp_path):
    with serve(tmp_path) as url, page_for(url) as p:
        example(p)
        paused = []
        p.route("**/api/*/preview", lambda route: paused.append(route))
        for stop in (True, False):
            btn(p, "SkyLive 视频对话").click()
            btn(p, "开启文字预览").click()
            with p.expect_request("**/api/*/preview"):
                submit(p, "@借阅记录 记录数")
            btn(p, "结束").click()
            expect(btn(p, "让后台做完")).to_be_visible()
            if not stop:
                snap(p, "结束选择")
            btn(p, "停止后台分析" if stop else "让后台做完").click()
            expect(p.locator(".live-dock")).to_have_count(0)
            if stop:
                with p.expect_response("**/api/*/cancel/*"):
                    paused.pop().continue_()
            else:
                paused.pop().continue_()
                expect(btn(p, "采用")).to_be_visible()
            p.reload()
            expect(p.locator(".exchange")).to_have_count(1)
            if stop:
                expect(p.locator(".job-line")).to_have_count(0)
            else:
                btn(p, "采用").click()
                expect(p.locator(".response").last.locator(".single-number")).to_have_text("258")
                expect(p.locator(".exchange")).to_have_count(2)
