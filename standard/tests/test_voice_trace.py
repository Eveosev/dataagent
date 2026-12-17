"""Exercise real same-origin relays. Only the upstream voice provider is synthetic."""

import base64

import pytest
import test_voice_gateway as wire
from test_voice_gateway import ENDPOINT, connect, frame, gateway, session_path, startup

client = wire.client
PCM = base64.b64encode(b"\x01\x00" * 2400).decode()  # 100 ms at 24 kHz


def answer(send, key):
    send("response.created", response={"id": key})
    send("response.output_audio.delta", response_id=key, item_id=key + "-item", delta=PCM)


def finish(send, key):
    send("response.done", response={"id": key, "status": "completed"})
    # Barrier after provider events, without changing the current input.
    send("conversation.item.input_audio_transcription.failed")


def close(ws):
    ws.send_json({"type": "close"})
    assert ws.receive()["type"] == "websocket.close"


def history(client, state):
    r = client.get("/api/analysis/traces/" + state["session"]).raise_for_status()
    assert all(private not in r.text for private in (wire.KEY, "private-", PCM[:24]))
    return r.json()["events"]


def test_reopening_same_analysis_keeps_same_named_answers_separate(client):
    def active(ws, read, send):
        assert read()["type"] == "input_audio_buffer.append"
        answer(send, "private-same-name")
        finish(send, "private-same-name")
        for _ in ws:
            pass

    path, state = session_path(client)
    with gateway("openai", active=active) as (cfg, _):
        saved = client.post(ENDPOINT, json=cfg).raise_for_status().json()
        for _ in range(2):
            with connect(client, path) as ws:
                startup(ws, saved)
                ws.send_bytes(frame(1))
                assert ws.receive_json()["response"] == 1
                assert ws.receive_json()["type"] == "notice"
                close(ws)
    events = history(client, state)
    opened = [e["meta"].get("model_session_id") for e in events if e["kind"] == "voice_open"]
    assert len(set(opened)) == 2 and all(opened)
    for connection in opened:
        rows = [e for e in events if e["meta"].get("model_session_id") == connection]
        assert [e["kind"] for e in rows] == ["voice_open", "audio", "voice_close"]
        assert [e["meta"].get("response_id") for e in rows] == [None, "V1", None]


@pytest.mark.parametrize("reason", ["cut", "speech", "stop"])
def test_late_barge_in_targets_old_output_only(client, reason):
    def active(ws, read, send):
        assert read()["type"] == "input_audio_buffer.append"
        answer(send, "private-one")
        send("input_audio_buffer.speech_started", item_id="private-speech")
        answer(send, "private-two")
        assert read()["type"] == "conversation.item.truncate"
        finish(send, "private-two")
        for _ in ws:
            pass

    path, state = session_path(client)
    with gateway("openai", active=active) as (cfg, upstream):
        saved = client.post(ENDPOINT, json=cfg).raise_for_status().json()
        with connect(client, path) as ws:
            startup(ws, saved)
            ws.send_bytes(frame(1))
            a, speech, b = ws.receive_json(), ws.receive_json(), ws.receive_json()
            assert a["response"] == speech["cut"] == 1 and b["response"] == 2
            event = {"type": "cut", "response": 1, "played_ms": 40}
            if reason != "cut":
                event.update(type="interrupt", epoch=1, reason=reason)
            ws.send_json(event)
            assert ws.receive_json()["type"] == "notice"
            ws.send_json({"type": "cut", "response": 1, "played_ms": 40})
            ws.send_json({"type": "ack", "response": 2, "played_ms": 100})
            close(ws)
    cuts = [m for m in upstream if m["type"] == "conversation.item.truncate"]
    assert [(m["item_id"], m["audio_end_ms"]) for m in cuts] == [("private-one-item", 40)]
    assert not any(m["type"] == "response.cancel" for m in upstream)
    events = history(client, state)
    interrupts = [e for e in events if e["kind"] == "voice_interrupt"]
    assert [e["meta"].get("response_id") for e in interrupts] == ["V1"]
    assert interrupts[0]["parent"] == next(e["event_id"] for e in events if e["kind"] == "audio")
    stops = [
        e["meta"] for e in events if e["kind"] == "playback" and e["meta"]["phase"] == "stopped"
    ]
    assert [(e["response_id"], e["played_ms"]) for e in stops] == [("V1", 40)]
    assert not any(e["kind"] == "stale" and e["meta"].get("response_id") == "V2" for e in events)


def test_completion_needs_both_playback_and_model_end_and_is_not_per_chunk(client):
    def active(ws, read, send):
        assert read()["type"] == "input_audio_buffer.append"
        answer(send, "private-a")
        assert read()["type"] == "input_audio_buffer.append"
        send(
            "response.output_audio.delta",
            response_id="private-a",
            item_id="private-a-item",
            delta=PCM,
        )
        finish(send, "private-a")
        for _ in ws:
            pass

    path, state = session_path(client)
    with gateway("openai", active=active) as (cfg, _):
        saved = client.post(ENDPOINT, json=cfg).json()
        with connect(client, path) as ws:
            startup(ws, saved)
            ws.send_bytes(frame(1))
            assert ws.receive_json()["type"] == "audio"
            for _ in range(2):
                ws.send_json({"type": "ack", "phase": "started", "response": 1, "played_ms": 0})
            for ms in (100, 100, 35):
                ws.send_json({"type": "ack", "response": 1, "played_ms": ms})
            ws.send_bytes(frame(2))
            assert ws.receive_json()["type"] == "audio"
            assert ws.receive_json()["type"] == "notice"
            prior = [e["meta"] for e in history(client, state) if e["kind"] == "playback"]
            assert [m["phase"] for m in prior] == ["started"]
            for ms in (200, 200, 20):
                ws.send_json({"type": "ack", "response": 1, "played_ms": ms})
            ws.send_json(
                {"type": "interrupt", "reason": "mute", "epoch": 1, "response": 1, "played_ms": 200}
            )
            ws.send_json({"type": "mute", "muted": True})
            close(ws)
    facts = [e["meta"] for e in history(client, state) if e["kind"] == "playback"]
    assert [(m["phase"], m["played_ms"]) for m in facts] == [("started", 0), ("completed", 200)]
    assert all(m["response_id"] == "V1" and m["model_session_id"] for m in facts)
    assert not any(e["kind"] == "voice_interrupt" for e in history(client, state))


def test_cancel_is_only_reported_for_the_response_confirmed_by_provider(client):
    def active(ws, read, send):
        assert read()["type"] == "input_audio_buffer.append"
        answer(send, "private-first")
        assert read()["type"] == "response.cancel"
        assert read()["type"] == "conversation.item.truncate"
        send("input_audio_buffer.speech_started", item_id="private-change")
        answer(send, "private-second")
        for key in ["private-unrelated", "private-first", "private-first"]:
            send("response.done", response={"id": key, "status": "cancelled"})
        finish(send, "private-second")
        for _ in ws:
            pass

    path, state = session_path(client)
    with gateway("openai", active=active) as (cfg, _):
        saved = client.post(ENDPOINT, json=cfg).json()
        with connect(client, path) as ws:
            startup(ws, saved)
            ws.send_bytes(frame(1))
            assert ws.receive_json()["type"] == "audio"
            ws.send_json(
                {
                    "type": "interrupt",
                    "epoch": 1,
                    "reason": "speech",
                    "response": 1,
                    "played_ms": 17,
                }
            )
            assert ws.receive_json()["type"] == "speech"
            assert ws.receive_json()["response"] == 2
            assert ws.receive_json()["type"] == "notice"
            ws.send_json({"type": "ack", "response": 2, "played_ms": 100})
            close(ws)
    events = history(client, state)
    stop = next(e["meta"] for e in events if e["kind"] == "voice_interrupt")
    assert stop.get("delivery_stopped") is True and stop.get("backend_stop") == "unknown"
    confirmations = [e["meta"] for e in events if e["kind"] == "voice_cancelled"]
    assert [(m["response_id"], m["backend_stop"]) for m in confirmations] == [("V1", "cancelled")]
    assert [
        e["meta"]["response_id"]
        for e in events
        if e["kind"] == "playback" and e["meta"]["phase"] == "completed"
    ] == ["V2"]


def test_denied_connection_has_redacted_failure_record_and_no_active_voice(client):
    path, state = session_path(client)
    with gateway("openai", invalid=True) as (config, _):
        saved = client.post(ENDPOINT, json=config).json()
        with connect(client, path) as ws:
            ws.send_json({"type": "start", "revision": saved["revision"]})
            assert ws.receive_json()["type"] == "error"
    assert client.app.state.analysis.get(state["session"]).voice_token is None
    events = history(client, state)
    assert [e["kind"] for e in events] == ["voice_failed"]
    assert events[0]["meta"]["model_session_id"] == "M1"
    assert config["base_url"] not in str(events)
