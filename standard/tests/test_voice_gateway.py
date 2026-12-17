"""Real loopback WebSockets, no remote services, authentic wire shapes."""

import base64
import json
import struct
from contextlib import contextmanager
from threading import Thread

import pytest
from fastapi.testclient import TestClient
from websockets.exceptions import ConnectionClosed
from websockets.sync.server import serve

from dataagent_standard.webapp import create_app

URL = "http://127.0.0.1:8765"
TOKEN = "local-test-token-" + "3" * 35
KEY = "test-only-secret"
ENDPOINT = "/api/settings/duplex"
PROTOCOLS = ("openai", "minicpm", "minicpm-legacy", "vllm")


@contextmanager
def gateway(protocol, *, invalid=False, active=None, video=False):
    events, errors = [], []

    def handler(ws):
        def send(t, **payload):
            ws.send(json.dumps({"type": t, **payload}))

        def read():
            item = json.loads(ws.recv(timeout=8))
            events.append(item)
            return item

        try:
            assert ws.request.headers["Authorization"] == "Bearer " + KEY
            path = ws.request.path
            if protocol == "openai":
                assert path == "/v1/realtime?model=voice-test"
                send("session.created", session={"id": "mock"})
                item = read()
                assert item["type"] == "session.update"
                session = item["session"]
                assert session["type"] == "realtime"
                assert session["audio"]["input"]["format"]["rate"] == 24000
                assert session["audio"]["input"]["turn_detection"]["type"] == "server_vad"
                if invalid == "effort":
                    send("error", error={"message": KEY, "param": "session.reasoning.effort"})
                    return
                if invalid == "different_effort":
                    session["reasoning"] = {"effort": "low"}
                    send("session.updated", session=session)
                    return
                if invalid:
                    send("error", error={"message": KEY, "code": "invalid_api_key"})
                    return
                send("session.updated", session=session)
            elif protocol == "minicpm":
                assert path == "/v1/realtime?mode=" + ("video" if video else "audio")
                send("session.queued", position=1)
                send("session.queue_done")
                item = read()
                assert item["type"] == "session.init" and item["payload"]["system_prompt"]
                send(
                    "session.created",
                    session_id="upstream-session",
                    mode="turn_based" if invalid else "full_duplex",
                )
            elif protocol == "minicpm-legacy":
                assert path.startswith("/ws/duplex/audio_duplex_")
                send("queue_done")
                item = read()
                assert item["type"] == "prepare" and item["config"]["chunk_ms"] == 1000
                send("error" if invalid else "prepared", message=KEY)
            else:
                assert path == "/v1/realtime?duplex=1"
                item = read()
                assert item["type"] == "session.update" and item["session"]["model"] == "voice-test"
                caps = {
                    "supports_input_append": True,
                    "supports_barge_in": True,
                    "chunk_period_ms": 1000,
                }
                session = {
                    "capabilities": {} if invalid else caps,
                    "audio": {
                        "input": {"format": {"type": "audio/pcm", "rate": 16000}},
                        "output": {"format": {"type": "audio/pcm", "rate": 24000}},
                    },
                }
                send("session.created", session=session)
                send("session.updated", session=session)
            if active and not invalid:
                active(ws, read, send)
            else:
                for event in ws:
                    events.append(json.loads(event))
        except ConnectionClosed:
            pass
        except (AssertionError, ValueError, TypeError, KeyError, TimeoutError, IndexError) as e:
            errors.append(e)

    with serve(handler, "127.0.0.1", 0, compression=None, close_timeout=1) as service:
        thread = Thread(target=service.serve_forever, daemon=True)
        thread.start()
        try:
            host = "ws://127.0.0.1:" + str(service.socket.getsockname()[1])
            yield (
                {"base_url": host, "protocol": protocol, "api_key": KEY, "model": "voice-test"},
                events,
            )
        finally:
            service.shutdown()
            thread.join(3)
        assert not errors, errors


@pytest.fixture
def client(tmp_path):
    with TestClient(create_app(tmp_path, TOKEN), base_url=URL) as c:
        assert c.post("/api/auth", json={"token": TOKEN}).is_success
        yield c


@pytest.mark.parametrize("protocol", PROTOCOLS)
def test_connect_probe_requires_verified_handshake_and_sends_no_media(client, protocol):
    with gateway(protocol) as (config, events):
        reply = client.post(ENDPOINT + "/test", json=config)
        assert reply.is_success, reply.text
        caps = reply.json()
        assert caps["input_rate"] == (24000 if protocol == "openai" else 16000)
        assert caps["output_rate"] == 24000 and caps["protocol"] == protocol
        assert not client.get(ENDPOINT).json()["ready"]
        assert KEY not in reply.text
    assert events and all(
        e["type"] in ("prepare", "session.init", "session.update", "stop", "session.close")
        for e in events
    )
    for secret in (KEY, "华东", "2310893", "订单号"):
        assert secret not in json.dumps(events, ensure_ascii=False)
    with gateway(protocol, invalid=True) as (config, events):
        reply = client.post(ENDPOINT + "/test", json=config)
        assert reply.status_code == 422
        assert KEY not in reply.text
        assert not client.get(ENDPOINT).json()["ready"]


def session_path(client):
    source = client.get("/api/workspace").json()["sources"][0]["id"]
    run = client.get("/api/sources/" + source).json()["history"][0]["id"]
    state = client.post("/api/analysis/sessions", json={"run": run}).json()
    return "/api/analysis/sessions/" + state["session"], state


@pytest.mark.parametrize("effort", ["", "minimal", "low", "medium", "high", "xhigh"])
def test_realtime_effort_reaches_probe_and_live_session(client, effort):
    path, _ = session_path(client)
    with gateway("openai") as (cfg, events):
        draft = dict(cfg, reasoning_effort=effort)
        assert client.post(ENDPOINT + "/test", json=draft).is_success
        assert not client.get(ENDPOINT).json()["ready"]
        saved = client.post(ENDPOINT, json=draft).json()
        assert saved["reasoning_effort"] == effort
        with connect(client, path) as ws:
            startup(ws, saved)
            ws.send_json({"type": "close"})
    assert len(events) == 2
    for event in events:
        session = event["session"]
        assert session.get("reasoning") == ({"effort": effort} if effort else None)
        assert "reasoning_effort" not in session and KEY not in json.dumps(session)


@pytest.mark.parametrize("reason", ["effort", "different_effort"])
def test_realtime_rejected_effort_does_not_save_or_return_provider_content(client, reason):
    with gateway("openai", invalid=reason) as (cfg, events):
        result = client.post(ENDPOINT + "/test", json=dict(cfg, reasoning_effort="high"))
        assert result.status_code == 422 and "模型默认" in result.text and KEY not in result.text
        assert not client.get(ENDPOINT).json()["ready"]
        assert len(events) == 1


def test_realtime_effort_never_leaks_to_other_protocols(client):
    for protocol, effort in (
        ("openai", "none"),
        ("openai", "max"),
        ("minicpm", "high"),
        ("vllm", "minimal"),
    ):
        result = client.post(
            ENDPOINT,
            json={
                "base_url": "https://voice.test",
                "protocol": protocol,
                "model": "test",
                "reasoning_effort": effort,
            },
        )
        assert result.status_code == 422 and "推理强度" in result.text


def connect(client, path, origin=URL):
    return client.websocket_connect(
        path.replace("/api", "ws://127.0.0.1:8765/api") + "/voice", headers={"origin": origin}
    )


def startup(socket, saved):
    socket.send_json({"type": "start", "revision": saved["revision"], "video": False})
    event = socket.receive_json()
    assert event["type"] == "ready", event
    return event


def frame(seq, rate=24000):
    return struct.pack("<II", seq, seq * 20) + struct.pack("<h", 8192) * (rate // 50)


def test_websocket_origin_cookie_and_config_revision(client):
    from starlette.websockets import WebSocketDisconnect

    path, _ = session_path(client)
    for origin in ("null", "http://untrusted.example", "http://localhost:8765"):
        with pytest.raises(WebSocketDisconnect), connect(client, path, origin):
            pass
    with connect(client, path) as ws:
        ws.send_json({"type": "start", "revision": "a" * 24, "video": False})
        assert ws.receive_json()["type"] == "error"
    client.cookies.clear()
    with pytest.raises(WebSocketDisconnect), connect(client, path):
        pass


def test_calls_bind_to_turn_and_only_checked_results_return_to_original_invocation(client):
    def active(ws, read, send):
        audio = read()
        assert audio["type"] == "input_audio_buffer.append"
        assert base64.b64decode(audio["audio"]) == frame(1)[8:]
        send("input_audio_buffer.speech_started", item_id="speech_1")
        send("input_audio_buffer.speech_stopped", item_id="speech_1")
        send("response.created", response={"id": "remote-response-1"})
        call = {
            "type": "function_call",
            "name": "analyze_view",
            "call_id": "original-call-A",
            "arguments": json.dumps({"question": "哪个区域营收最高？"}),
        }
        send(
            "response.function_call_arguments.done",
            response_id="remote-response-1",
            name=call["name"],
            call_id=call["call_id"],
            arguments=call["arguments"],
        )
        send(
            "response.done",
            response={"status": "completed", "id": "remote-response-1", "output": [call]},
        )
        result = read()
        assert result["item"]["type"] == "function_call_output"
        assert result["item"]["call_id"] == "original-call-A"
        assert "2,310,893" in result["item"]["output"]
        assert "订单号" not in result["item"]["output"]
        assert read()["type"] == "response.create"
        send("response.created", response={"id": "remote-response-2"})
        send(
            "response.output_audio.delta",
            delta="AQABAA==",
            response_id="remote-response-2",
            item_id="item_2",
        )
        cancel = read()
        assert cancel["type"] == "response.cancel"
        assert read()["type"] == "conversation.item.truncate"
        send(
            "response.output_audio.delta",
            delta="AQA=",
            response_id="remote-response-2",
            item_id="item_2",
        )
        send(
            "response.done",
            response={"status": "completed", "id": "remote-response-1", "output": [call]},
        )
        send("input_audio_buffer.speech_started", item_id="speech_2")
        send("input_audio_buffer.speech_stopped", item_id="speech_2")
        send("response.created", response={"id": "remote-response-3"})
        call.update(call_id="original-call-B", arguments=json.dumps({"question": "等等，换华南"}))
        send(
            "response.done",
            response={"status": "completed", "id": "remote-response-3", "output": [call]},
        )
        while read():
            pass

    path, state = session_path(client)
    with gateway("openai", active=active) as (config, _):
        saved = client.post(ENDPOINT, json=dict(config, share_summary=True)).json()
        with connect(client, path) as ws:
            startup(ws, saved)
            ws.send_bytes(frame(1))
            assert ws.receive_json()["type"] == "speech"
            q = ws.receive_json()
            assert q["type"] == "question" and q["text"] == "哪个区域营收最高？"
            body = {
                "voice_ref": q["id"],
                "op_id": "voice1",
                "turn_seq": 1,
                "question": q["text"],
                "collaboration": {},
                "base": state["base"],
            }
            assert client.post(path + "/turns", json=body).is_success
            ws.send_json({"type": "resolved", "id": q["id"], "op_id": "voice1"})
            audio = ws.receive_json()
            assert audio["type"] == "audio" and audio["data"] == "AQABAA=="
            ws.send_json({"type": "interrupt", "played_ms": 0, "epoch": 1, "reason": "speech"})
            assert ws.receive_json()["type"] == "speech"
            q2 = ws.receive_json()
            assert q2["type"] == "question" and q2["text"] == "等等，换华南" and q2["epoch"] == 1
            assert not client.get(path).json()["preview_ref"]
            ws.send_json({"type": "close"})
    trace = client.get("/api/analysis/traces/" + state["session"])
    seen = {
        e["kind"]: e
        for e in trace.json()["events"]
        if e["generation"] == 0 or e["kind"] != "voice_question"
    }
    assert seen["voice_open"]["context"]["model"] is True
    assert seen["accepted"]["parent"] == seen["voice_question"]["event_id"]
    assert seen["voice_result"]["parent"] == seen["guided"]["event_id"]
    assert seen["voice_result"]["meta"].get("response_id") == "V1"
    assert (
        seen["voice_result"]["meta"]["model_session_id"]
        == seen["voice_open"]["meta"]["model_session_id"]
    )
    assert "voice_open" in trace.text and "voice_interrupt" in trace.text and "stale" in trace.text
    for private in (
        KEY,
        "哪个区域营收最高",
        "等等",
        "original-call",
        "AQABAA==",
        "remote-response",
    ):
        assert private not in trace.text


@pytest.mark.parametrize("protocol", ["minicpm", "minicpm-legacy", "vllm"])
def test_native_continuous_audio_frame_conversion_and_output_separation(client, protocol):
    def active(ws, read, send):
        chunk = read()
        encoded = chunk.get("input", chunk)["audio"]
        if protocol == "vllm":
            assert base64.b64decode(encoded) == frame(1, 16000)[8:]
            send("response.created", response={"id": "native_1"})
            send(
                "response.output_audio.delta",
                response_id="native_1",
                delta="AQABAA==",
                item_id="content1",
            )
            send(
                "response.output_audio_transcript.delta",
                response_id="native_1",
                delta="你问的是，哪个区域营收最高？",
            )
            send("response.done", response={"status": "completed", "id": "native_1"})
        else:
            raw = base64.b64decode(encoded)
            assert len(raw) == 64000 and struct.unpack("<f", raw[:4])[0] == 0.25
            if protocol == "minicpm":
                send(
                    "response.output.delta", kind="audio", audio="AAAAAA==", response_id="native_1"
                )
                send(
                    "response.output.delta",
                    kind="text",
                    text="你问的是，哪个区域",
                    response_id="native_1",
                )
                send(
                    "response.output.delta", kind="text", text="营收最高？", response_id="native_1"
                )
                send("response.output.delta", kind="listen")
            else:
                send(
                    "result",
                    text="你问的是，哪个区域营收最高？",
                    audio_data="AAAAAA==",
                    is_listen=False,
                    end_of_turn=True,
                )
        while read():
            pass

    path, _ = session_path(client)
    with gateway(protocol, active=active) as (config, _):
        saved = client.post(ENDPOINT, json=config).json()
        with connect(client, path) as ws:
            startup(ws, saved)
            for i in range(1, 2 if protocol == "vllm" else 51):
                ws.send_bytes(frame(i, 16000))
            audio = ws.receive_json()
            assert audio["type"] == "audio"
            assert audio["format"] == ("pcm16" if protocol == "vllm" else "f32")
            q = ws.receive_json()
            assert q["type"] == "question" and q["text"] == "哪个区域营收最高？"
            assert not client.get(path).json()["preview_ref"]
            ws.send_json({"type": "close"})


def test_late_transcripts_and_unsolicited_tool_calls_are_not_new_user_turns(client):
    def active(ws, read, send):
        read()
        send("input_audio_buffer.speech_started", item_id="older")
        send("input_audio_buffer.speech_started", item_id="newer")
        kind = "conversation.item.input_audio_transcription.completed"
        send(kind, item_id="older", transcript="华东")
        send(kind, item_id="newer", transcript="华南")
        send(kind, item_id="newer", transcript="华南")
        send("input_audio_buffer.speech_started", item_id="next")
        while read():
            pass

    path, _ = session_path(client)
    with gateway("openai", active=active) as (config, _), connect(client, path) as ws:
        startup(ws, client.post(ENDPOINT, json=dict(config, transcription="synthetic")).json())
        ws.send_bytes(frame(1))
        assert ws.receive_json()["type"] == "speech"
        assert ws.receive_json()["type"] == "speech"
        assert ws.receive_json()["text"] == "华南"
        assert ws.receive_json()["type"] == "speech"


def test_openbmb_drops_old_input_after_listening_boundary(client):
    def active(ws, read, send):
        first = read()["input"]
        delta = "response.output.delta"
        send(
            delta,
            kind="audio",
            input_id=first.get("input_id"),
            response_id="audio-original",
            audio="AAAAAA==",
        )
        second = read()["input"]
        assert second["force_listen"]
        send(delta, kind="listen", input_id=second.get("input_id"), response_id="audio-original")
        send(
            delta,
            kind="audio",
            input_id=first.get("input_id"),
            response_id="unknown-old",
            audio="AAAAAA==",
        )
        send(
            delta,
            kind="text",
            session_id="wrong-session",
            input_id=second.get("input_id"),
            response_id="wrong",
            text="你问的是，请换成华东",
        )
        send(
            delta,
            kind="listen",
            session_id="wrong-session",
            input_id=second.get("input_id"),
            response_id="wrong",
        )
        send(
            delta,
            kind="text",
            input_id=second.get("input_id"),
            response_id="current",
            text="你问的是，等等，换华南",
        )
        send(delta, kind="listen", input_id=second.get("input_id"), response_id="current")
        while read():
            pass

    path, _ = session_path(client)
    with gateway("minicpm", active=active) as (config, _), connect(client, path) as ws:
        startup(ws, client.post(ENDPOINT, json=config).json())
        for i in range(1, 51):
            ws.send_bytes(frame(i, 16000))
        assert ws.receive_json()["type"] == "audio"
        ws.send_json({"type": "interrupt", "epoch": 1, "reason": "speech", "played_ms": 0})
        for i in range(51, 101):
            ws.send_bytes(frame(i, 16000))
        event = ws.receive_json()
        assert event["type"] == "question" and event["text"] == "等等，换华南"


def test_only_current_voice_input_may_open_a_local_turn(client):
    def active(ws, read, send):
        read()
        for key in ("first", "next"):
            send("input_audio_buffer.speech_started", item_id=key)
            send(
                "conversation.item.input_audio_transcription.completed",
                item_id=key,
                transcript="哪个区域营收最高？",
            )
        while read():
            pass

    path, state = session_path(client)
    with gateway("openai", active=active) as (config, _), connect(client, path) as ws:
        startup(ws, client.post(ENDPOINT, json=dict(config, transcription="asr")).json())
        ws.send_bytes(frame(1))
        assert ws.receive_json()["type"] == "speech"
        first = ws.receive_json()
        assert ws.receive_json()["type"] == "speech"
        current = ws.receive_json()
        body = {
            "op_id": "voice1",
            "turn_seq": 1,
            "question": current["text"],
            "collaboration": {},
            "base": state["base"],
        }

        def ask(ref, **updates):
            return client.post(
                path + "/turns", json=dict(body, voice_ref=ref, **updates)
            ).status_code

        assert ask(first["id"]) == 409
        assert ask(current["id"], question="换成华南") == 409
        assert ask(current["id"]) == 202
        assert ask(current["id"], turn_seq=2, op_id="replayed") == 409
        ws.send_json({"type": "close"})


def test_switching_upstream_releases_connected_socket(client):
    path, _ = session_path(client)
    with gateway("openai") as (config, _), connect(client, path) as ws:
        startup(ws, client.post(ENDPOINT, json=config).json())
        assert client.post(ENDPOINT, json=dict(config, model="changed")).is_success
        event = ws.receive_json()
        assert event["type"] == "error" and KEY not in str(event)


def test_closing_while_in_queue_releases_provider(client):
    from threading import Event

    queued = Event()
    released = Event()

    def hold(ws):
        ws.send(json.dumps({"type": "session.queued", "position": 4}))
        queued.set()
        if ws.recv(timeout=3) is not None:
            raise AssertionError("must not send a request while queued")

    def handler(ws):
        try:
            hold(ws)
        except ConnectionClosed:
            released.set()
        except TimeoutError:
            pass

    path, _ = session_path(client)
    with serve(handler, "127.0.0.1", 0, close_timeout=1) as service:
        thread = Thread(target=service.serve_forever, daemon=True)
        thread.start()
        try:
            config = {
                "base_url": f"ws://127.0.0.1:{service.socket.getsockname()[1]}",
                "protocol": "minicpm",
                "model": "queued",
            }
            saved = client.post(ENDPOINT, json=config).json()
            with connect(client, path) as ws:
                ws.send_json({"type": "start", "revision": saved["revision"]})
                assert queued.wait(2)
                ws.send_json({"type": "close"})
                assert released.wait(1.5)
        finally:
            service.shutdown()
            thread.join(3)


def test_redirect_never_receives_voice_credentials(client):
    reached = []
    with serve(lambda ws: reached.append(True), "127.0.0.1", 0) as other:
        redirect = Thread(target=other.serve_forever, daemon=True)
        redirect.start()

        def redirect_to_other(socket, request):
            response = socket.respond(302, "Temporary")
            response.headers["Location"] = (
                f"ws://127.0.0.1:{other.socket.getsockname()[1]}/realtime"
            )
            return response

        with serve(lambda ws: None, "127.0.0.1", 0, process_request=redirect_to_other) as target:
            thread = Thread(target=target.serve_forever, daemon=True)
            thread.start()
            try:
                cfg = {
                    "base_url": f"ws://127.0.0.1:{target.socket.getsockname()[1]}",
                    "model": "test",
                    "api_key": KEY,
                }
                result = client.post(ENDPOINT + "/test", json=cfg)
                assert (
                    result.status_code == 422 and "跳转" in result.text and KEY not in result.text
                )
                assert not reached
            finally:
                target.shutdown()
                thread.join(3)
                other.shutdown()
                redirect.join(3)


def test_vllm_canceled_response_and_duplicate_caption_tracks_are_not_questions(client):
    def active(ws, read, send):
        read()
        for seq, status, text in [
            ("first", "cancelled", "你问的是，华东"),
            ("second", "completed", "你问的是，华南"),
        ]:
            send("response.created", response={"id": seq})
            for track in ("response.output_text.delta", "response.output_audio_transcript.delta"):
                send(track, response_id=seq, delta=text)
            send("response.done", response={"id": seq, "status": status})
        while read():
            pass

    path, _ = session_path(client)
    with gateway("vllm", active=active) as (config, _), connect(client, path) as ws:
        startup(ws, client.post(ENDPOINT, json=config).json())
        ws.send_bytes(frame(1, 16000))
        q = ws.receive_json()
        assert q["type"] == "question" and q["text"] == "华南"
        ws.send_json({"type": "close"})


def test_openai_final_transcript_roundtrip_excludes_provisional_audio_and_question(client):
    def active(ws, read, send):
        read()
        send("input_audio_buffer.speech_started", item_id="one")
        send("conversation.item.input_audio_transcription.delta", item_id="one", delta="只看华东")
        send(
            "conversation.item.input_audio_transcription.completed",
            item_id="one",
            transcript="只看华南，按渠道拆",
        )
        item = read()
        assert item["type"] == "response.create"
        assert "1877020" in item["response"]["instructions"] and "只看华南" not in str(item)
        send("response.created", response={"id": "readback"})
        send("response.output_audio.delta", response_id="readback", item_id="r", delta="AQA=")
        while read():
            pass

    path, state = session_path(client)
    with gateway("openai", active=active) as (config, events), connect(client, path) as ws:
        saved = client.post(
            ENDPOINT, json=dict(config, transcription="asr", share_summary=True)
        ).json()
        startup(ws, saved)
        ws.send_bytes(frame(1))
        assert ws.receive_json()["type"] == "speech"
        q = ws.receive_json()
        assert q["text"] == "只看华南，按渠道拆"
        assert client.post(
            path + "/turns",
            json={
                "op_id": "south",
                "voice_ref": q["id"],
                "turn_seq": 1,
                "base": state["base"],
                "question": q["text"],
                "collaboration": {},
            },
        ).is_success
        ws.send_json({"type": "resolved", "id": q["id"], "op_id": "south"})
        assert ws.receive_json()["type"] == "audio"
        assert "tools" not in events[0]["session"]
        assert not events[0]["session"]["audio"]["input"]["turn_detection"]["create_response"]
        ws.send_json({"type": "close"})


@pytest.mark.parametrize(
    ("utterance", "expected"),
    [
        ("你问的是：“哪个区域最高？”", "哪个区域最高？"),
        ("你问的是， 只看华东。", "只看华东"),
        ("你问的是看华南吗？", "看华南吗？"),
        ("你问的是，哪个区域最高？华南", ""),
        ("你问的是，华东。正确答案是华北。", ""),
        ("你问的是，采用结果。", ""),
        ("你问的是，只看华东，你问的是，只看华南", ""),
        ("你问的是，华南；保存", ""),
        ("我觉得应该看华东", ""),
    ],
)
def test_single_quoted_utterance_only(utterance, expected):
    from dataagent_standard.voice_stream import repeated_question

    assert (repeated_question(utterance) or "") == expected


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"tools": []}, "分析工具"),
        ({"output_modalities": ["text"]}, "音频输出"),
        ({"input_audio_format": "g711_ulaw"}, "音频格式"),
        ({"audio": {"output": {"format": {"type": "audio/pcm", "rate": 8000}}}}, "采样率"),
    ],
)
def test_incompatible_handshake_explains_what_to_change(fields, message):
    import asyncio

    from dataagent_standard.duplex_settings import DuplexConnection
    from dataagent_standard.voice_gateway import Gateway, VoiceError

    class Fake:
        def __init__(self):
            self.steps = iter(
                [{"type": "session.created"}, {"type": "session.updated", "session": fields}]
            )

        async def recv(self):
            return json.dumps(next(self.steps))

        async def send(self, data):
            assert json.loads(data)["type"] == "session.update"

    config = DuplexConnection(base_url="https://realtime.invalid", model="demo")
    provider = Gateway(Fake(), config)
    with pytest.raises(VoiceError, match=message):
        asyncio.run(provider.handshake())
