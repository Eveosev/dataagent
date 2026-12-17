"""Replay the DGX Spark O5 v4 wire format on loopback. No actual model is required."""

import base64
import json
import struct
from contextlib import contextmanager
from http import HTTPStatus
from threading import Event, Thread

import pytest
import test_voice_gateway
from test_voice_gateway import ENDPOINT, connect, frame, session_path, startup
from websockets.exceptions import ConnectionClosed
from websockets.sync.server import serve

from dataagent_standard.duplex_settings import DuplexConnection

client = test_voice_gateway.client
MODEL = "MiniCPM-o-4_5-Q4_K_M"
PROFILE = {"protocol": "agentcpm-o5", "model": MODEL, "base_url": "ws://127.0.0.1:8045/agentcpm"}
HEALTH = {
    "model": MODEL,
    "mode": "full_duplex",
    "ready": True,
    "busy": False,
    "max_sessions": 1,
    "input": "mono f32le 16000 Hz",
    "output": "mono f32le 24000 Hz",
}
AUDIO = base64.b64encode(struct.pack("<ff", 0.25, -0.25)).decode()


@contextmanager
def dgx(active=None, *, custom=False, profile=False, prelude=None, **health):
    events, errors = [], []
    closed = Event()

    def health_check(connection, request):
        if request.path == "/health":
            events.append("health")
            status = HTTPStatus.OK if health.get("ready", True) else HTTPStatus.SERVICE_UNAVAILABLE
            return connection.respond(status, json.dumps(dict(HEALTH, **health)))

    def handler(ws):
        def send(t, **obj):
            ws.send(json.dumps(dict(type=t, **obj)))

        def read():
            e = json.loads(ws.recv(timeout=7))
            events.append(e["type"])
            return e

        try:
            if custom:
                assert ws.request.path == "/gateway/agentcpm?mode=audio"
                assert ws.request.headers["Authorization"] == f"Bearer {test_voice_gateway.KEY}"
            else:
                assert ws.request.path == "/agentcpm"
                assert "Authorization" not in ws.request.headers
            if prelude:
                prelude(ws, send)
            else:
                send("session.queue_done")
            init = read()
            assert init["type"] == "session.init"
            payload = init["payload"]
            if custom:
                assert payload.pop("fc_duplex") is True
                system = payload.pop("system")
                prompt = system["segments"][0]["text"]
                assert not system["tools"]
                assert payload.pop("config") == {"decoding_policy": "constrained_decoding"}
                assert payload.pop("checkpoint_profile_id", None) == (
                    "test-profile" if profile else None
                )
            else:
                prompt = payload.pop("system_prompt")
            assert 0 < len(prompt) <= 1200 and "<|" not in prompt
            assert payload == {
                "protocol_version": "4",
                "mode": "full_duplex",
                "generate_audio": True,
            }
            send("session.created", mode="full_duplex", session_id="test-dgx")
            if active:
                active(read, send)
            while True:
                e = read()
                if e["type"] == "session.close":
                    assert e == {"type": "session.close"}
                    send("session.closed", session_id="test-dgx")
                    closed.set()
                    break
                assert e["type"] == "input.append"
        except ConnectionClosed:
            pass
        except (AssertionError, ValueError, TypeError, KeyError, TimeoutError, IndexError) as exc:
            errors.append(exc)
            ws.close()

    with serve(
        handler, "127.0.0.1", 0, compression=None, process_request=health_check, close_timeout=1
    ) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            host = "ws://127.0.0.1:" + str(server.socket.getsockname()[1])
            cfg = dict(PROFILE, base_url=host)
            if custom:
                cfg = {
                    "protocol": "o5-realtime",
                    "base_url": host + "/gateway/agentcpm",
                    "model": "test-profile",
                    "api_key": test_voice_gateway.KEY,
                    "use_model_profile": profile,
                }
            yield cfg, events, closed
        finally:
            server.shutdown()
            thread.join(3)
        assert not errors, errors


def test_o5_profile_only_accepts_local_tunnel_and_no_secrets():
    conn = DuplexConnection(**PROFILE)
    assert conn.endpoint() == PROFILE["base_url"]
    assert (
        DuplexConnection(**dict(PROFILE, base_url="http://localhost:1234")).endpoint()
        == "ws://localhost:1234/agentcpm"
    )
    for changes in (
        {"api_key": "other-service-key"},
        {"voice": "voice"},
        {"share_summary": True},
        {"base_url": "ws://localhost:8045/v1/realtime"},
        {"base_url": "wss://other.test/agentcpm"},
        {"base_url": "ws://127.0.0.1:8045/agentcpm?mode=audio"},
    ):
        with pytest.raises(ValueError):
            DuplexConnection(**dict(PROFILE, **changes))
    with pytest.raises(ValueError):
        conn.endpoint(video=True)


def test_test_connection_does_not_capture_or_leave_the_only_slot_occupied(client):
    with dgx() as (cfg, events, closed):
        reply = client.post(ENDPOINT + "/test", json=cfg)
        assert reply.is_success, reply.text
        assert closed.wait(1)
        assert events == ["health", "session.init", "session.close"]
        assert reply.json() == {
            "protocol": "agentcpm-o5",
            "input_rate": 16000,
            "output_rate": 24000,
            "chunk_ms": 1000,
            "format": "f32",
            "route": "repeat",
        }
        assert not client.get(ENDPOINT).json()["ready"]


@pytest.mark.parametrize(
    ("changes", "detail"),
    [
        ({"busy": True}, "占用"),
        ({"ready": False}, "就绪"),
        ({"model": "another"}, "模型名称"),
        ({"mode": "turn"}, "全双工"),
        ({"output": "mono f32le 16000 Hz"}, "采样率"),
    ],
)
def test_health_gate_prevents_connecting_to_wrong_or_busy_service(client, changes, detail):
    with dgx(**changes) as (cfg, events, _):
        reply = client.post(ENDPOINT + "/test", json=cfg)
        assert reply.status_code == 422 and detail in reply.text
        assert events == ["health"]


def unit(read, send, index, *, forced=False):
    e = read()
    assert e["type"] == "input.append"
    inp = e["input"]
    assert inp.pop("force_listen", False) is forced
    assert set(inp) == {"audio_base64", "sample_rate", "input_id"}
    assert inp["sample_rate"] == 16000
    raw = base64.b64decode(inp["audio_base64"], validate=True)
    assert len(raw) == 64000
    send("response.unit.started", unit_index=index, input_id=inp["input_id"])
    send("response.unit.committed", unit_index=index)
    return raw, inp["input_id"]


def send_second(ws, index):
    for n in range(1, 51):
        ws.send_bytes(frame(index * 50 + n, 16000))


def next_event(ws):
    while (event := ws.receive_json())["type"] == "caption":
        assert "过期" not in event["text"]
    return event


@pytest.mark.parametrize("signal", ["session.queued", "session.queue_update", None])
def test_custom_o5_only_silent_gateways_can_skip_queue_done(client, signal):
    def prelude(ws, send):
        if signal:
            send(signal, position=1)
            try:
                ws.recv(timeout=3.4)
            except TimeoutError:
                pass
            else:
                raise AssertionError("client sent init before queue_done")
            send("session.queue_done")

    with dgx(custom=True, prelude=prelude) as (cfg, events, closed):
        result = client.post(ENDPOINT + "/test", json=cfg)
        assert result.is_success, result.text
        assert closed.wait(1) and events == ["session.init", "session.close"]


def test_playback_after_dgx_has_resumed_listening_is_linked_to_finished_answer(client):
    def active(read, send):
        unit(read, send, 0)
        send(
            "response.spoken.delta",
            unit_index=0,
            steps=[{"text": "你问的是，哪个区域最高？"}],
            audio=base64.b64encode(bytes(2400 * 4)).decode(),
            sample_rate=24000,
        )
        send("response.spoken.end", unit_index=0, reason="turn_eos")

    path, state = session_path(client)
    with dgx(active) as (cfg, _, closed):
        saved = client.post(ENDPOINT, json=cfg).json()
        with connect(client, path) as ws:
            startup(ws, saved)
            send_second(ws, 0)
            assert next_event(ws)["type"] == "audio"
            assert next_event(ws)["type"] == "echo"
            ws.send_json({"type": "ack", "response": 1, "played_ms": 100})
            # A drained Web Audio queue still carries its last response number.
            ws.send_json(
                {"type": "interrupt", "reason": "mute", "response": 1, "epoch": 1, "played_ms": 100}
            )
            ws.send_json({"type": "mute", "muted": True})
            ws.send_json({"type": "close"})
            assert closed.wait(3)
    events = client.get("/api/analysis/traces/" + state["session"]).json()["events"]
    played = [e["meta"] for e in events if e["kind"] == "playback"]
    assert [m["phase"] for m in played] == ["started", "completed"]
    assert played[-1]["response_id"] == "V1" and played[-1]["played_ms"] == 100
    assert any(e["kind"] == "voice_mute" for e in events)
    assert not any(e["kind"] == "voice_interrupt" for e in events)


@pytest.mark.parametrize("profile", [False, True])
def test_custom_o5_uses_selected_endpoint_and_optional_profile(client, profile):
    def active(read, send):
        unit(read, send, 0)
        send("response.spoken.delta", unit_index=0, audio=AUDIO, sample_rate=24000)

    path, _ = session_path(client)
    with dgx(active, custom=True, profile=profile) as (cfg, events, closed):
        saved = client.post(ENDPOINT, json=cfg).json()
        with connect(client, path) as ws:
            startup(ws, saved)
            send_second(ws, 0)
            audio = next_event(ws)
            assert audio["type"] == "audio" and audio["data"] == AUDIO
            ws.send_json({"type": "close"})
            assert closed.wait(3)
        assert events == ["session.init", "input.append", "session.close"]


def test_o5_one_question_across_units_and_no_action_on_unsolicited_caption(client):
    def active(read, send):
        raw, first = unit(read, send, 0)
        assert raw == struct.pack("<f", 0.25) * 16000
        send("response.spoken.delta", unit_index=0, steps=[{"text": "你问"}, {"text": "的是，哪"}])
        send("response.spoken.delta", unit_index=0, audio=AUDIO, sample_rate=24000)
        _, second = unit(read, send, 1)
        assert second != first
        send("response.spoken.delta", unit_index=0, steps=[{"text": "过期"}])
        send("response.spoken.delta", unit_index=1, steps=[{"text": "个区域营收最高？"}])
        send("response.spoken.delta", unit_index=1, audio=AUDIO, sample_rate=24000)
        unit(read, send, 2)
        send("response.spoken.end", unit_index=2, reason="turn_eos")
        send("response.spoken.end", unit_index=2, reason="turn_eos")
        unit(read, send, 3)
        send("response.spoken.delta", unit_index=3, steps=[{"text": "我觉得最好保存结果。"}])
        send("response.spoken.end", unit_index=3, reason="turn_eos")

    path, _ = session_path(client)
    with dgx(active) as (cfg, _, closed):
        saved = client.post(ENDPOINT, json=cfg).json()
        with connect(client, path) as ws:
            startup(ws, saved)
            for i in range(4):
                send_second(ws, i)
                if i < 2:
                    audio = next_event(ws)
                    assert audio == {
                        "type": "audio",
                        "epoch": 0,
                        "seq": i + 1,
                        "response": 1,
                        "data": AUDIO,
                        "format": "f32",
                    }
                elif i == 2:
                    q = next_event(ws)
                    assert q["type"] == "echo" and q["text"] == "哪个区域营收最高？"
                else:
                    assert next_event(ws)["type"] == "notice"
            assert not client.get(path).json()["preview_ref"]
            ws.send_json({"type": "close"})
            assert closed.wait(3)


@pytest.mark.parametrize("silent_units", [1, 2])
def test_o5_mute_sends_only_zeroes_and_drops_late_audio(client, silent_units):
    def active(read, send):
        unit(read, send, 0)
        send("response.spoken.delta", unit_index=0, audio=AUDIO, sample_rate=24000)
        for index in range(1, silent_units + 1):
            raw, _ = unit(read, send, index, forced=True)
            assert not any(raw)
            send(
                "response.spoken.end",
                unit_index=index,
                reason="turn_eos" if index == 1 else "listen",
            )
        muted.set()
        # The first live unit after resume may already contain the next reply.
        # No further listen event should be required to unblock the stream.
        live = silent_units + 1
        unit(read, send, live)
        send("response.spoken.delta", unit_index=0, audio=AUDIO, sample_rate=24000)
        send("response.spoken.delta", unit_index=live, steps=[{"text": "你问的是，只看华南。"}])
        send("response.spoken.end", unit_index=live, reason="turn_eos")
        unit(read, send, live + 1)
        send("response.spoken.delta", unit_index=live + 1, steps=[{"text": "没有复述"}])
        send("response.spoken.end", unit_index=live + 1, reason="turn_eos")

    muted = Event()
    path, _ = session_path(client)
    with dgx(active) as (cfg, _, closed):
        saved = client.post(ENDPOINT, json=cfg).json()
        with connect(client, path) as ws:
            startup(ws, saved)
            send_second(ws, 0)
            assert ws.receive_json()["type"] == "audio"
            ws.send_json({"type": "interrupt", "reason": "mute", "epoch": 1, "played_ms": 0})
            ws.send_json({"type": "mute", "muted": True})
            send_second(ws, 1)
            assert muted.wait(4)
            ws.send_json({"type": "mute", "muted": False})
            send_second(ws, 2)
            send_second(ws, 3)
            q = next_event(ws)
            assert q["type"] == "echo" and q["epoch"] == 1 and q["text"] == "只看华南"
            assert next_event(ws)["type"] == "notice"
            ws.send_json({"type": "close"})
            assert closed.wait(3)


def test_incomplete_echo_requires_explicit_review_and_empty_echo_is_never_actionable():
    from dataagent_standard.voice_stream import repeated_question

    assert repeated_question("你问的是，") is None
    assert repeated_question("您问的是，") is None
    assert repeated_question("您问的是，按渠道分组。") is None
    assert repeated_question("您问的是，按渠道分组。", review=True) == "按渠道分组"
    assert repeated_question("你想问的是，哪个区域营收最高？", review=True) == "哪个区域营收最高？"
    assert repeated_question("你问的是，按渠道分组，您问的是，华东") is None


def test_replacing_settings_releases_queued_gateway_without_initializing_it(client):
    queued, released = Event(), Event()

    def prelude(ws, send):
        send("session.queued", position=2)
        queued.set()
        try:
            ws.recv(timeout=4)
        except ConnectionClosed:
            released.set()
            raise
        raise AssertionError("superseded voice settings cannot initialize a queued session")

    path, _ = session_path(client)
    with dgx(custom=True, prelude=prelude) as (cfg, events, _):
        saved = client.post(ENDPOINT, json=cfg).json()
        with connect(client, path) as ws:
            ws.send_json({"type": "start", "revision": saved["revision"]})
            assert queued.wait(2)
            client.post(ENDPOINT, json=dict(cfg, model="another-model")).raise_for_status()
            assert released.wait(2)
            assert ws.receive_json()["type"] == "error"
        assert not events
