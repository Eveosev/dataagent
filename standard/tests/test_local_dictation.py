"""Microphone data stays in short-lived memory and is never replayed after interruption."""

import asyncio
import base64
import json
import struct
from threading import Event

import test_voice_gateway
from test_voice_gateway import ENDPOINT, connect, frame, session_path
from test_voice_o5 import AUDIO, dgx, unit

from dataagent_standard import local_dictation
from dataagent_standard.local_dictation import SpeechSegments

client = test_voice_gateway.client
SILENT = bytes(640)
LOUD = struct.pack("<h", 3200) * 320


def test_silence_and_short_pops_are_not_commands_and_mute_forgets_preroll():
    mic = SpeechSegments()
    for block in [SILENT] * 40 + [LOUD] * 2 + [SILENT] * 40:
        assert mic.feed(block) is None
    for block in [LOUD] * 15:
        assert mic.feed(block) is None
    mic.reset()
    for block in [SILENT] * 50:
        assert mic.feed(block) is None
    clips = [clip for block in [LOUD] * 18 + [SILENT] * 50 if (clip := mic.feed(block))]
    assert len(clips) == 1 and clips[0].count(LOUD) == 18
    assert len(clips[0]) < 32000 * 2


def test_long_unbroken_speech_cannot_be_executed_as_a_truncated_request():
    mic = SpeechSegments()
    flushes = [
        clip for block in [LOUD] * 1500 + [SILENT] * 50 if (clip := mic.feed(block)) is not None
    ]
    assert flushes == [b""]


def test_interrupt_during_short_pause_keeps_the_beginning_of_the_current_utterance():
    mic = local_dictation.Listener()
    for block in [LOUD] * 20 + [SILENT] * 16 + [LOUD] * 2:
        mic.feed(block)
    mic.reset(keep_speech=True)
    for block in [LOUD] * 18 + [SILENT] * 40:
        mic.feed(block)
    _, clip = mic.queue.get_nowait()
    assert clip.count(LOUD) == 40


def test_unavailable_or_duplicate_dictation_must_fail_before_connecting(client, monkeypatch):
    monkeypatch.setattr(local_dictation, "available", lambda: False)
    path, _ = session_path(client)
    with dgx() as (cfg, events, _):
        saved = client.post(ENDPOINT, json=cfg).json()
        for option in ({"sidecar": True}, {"video": True}, {"local_dictation": "yes"}, {}):
            with connect(client, path) as ws:
                ws.send_json(
                    {
                        "type": "start",
                        "revision": saved["revision"],
                        "local_dictation": True,
                        **option,
                    }
                )
                assert ws.receive_json()["type"] == "error"
        assert not events


def test_local_final_is_the_only_authority_and_trace_is_redacted(client, monkeypatch, tmp_path):
    started = Event()
    release = Event()
    calls = []

    async def recognize(clip):
        assert LOUD in clip
        calls.append(len(clip))
        if len(calls) == 1:
            started.set()
            while not release.is_set():
                await asyncio.sleep(0.02)
            return "过期的请求"
        return "哪个区域营收最高"

    def speak(read, send):
        unit(read, send, 0)
        send("response.spoken.delta", unit_index=0, steps=[{"text": "你问的是，只看华南。"}])
        send("response.spoken.delta", unit_index=0, audio=AUDIO, sample_rate=24000)
        send("response.spoken.end", unit_index=0, reason="turn_eos")

    monkeypatch.setattr(local_dictation, "available", lambda: True)
    monkeypatch.setattr(local_dictation, "recognize", recognize)
    path, _ = session_path(client)
    with dgx(speak) as (cfg, _, closed):
        saved = client.post(ENDPOINT, json=cfg).json()
        assert saved["local_dictation"]
        with connect(client, path) as ws:
            ws.send_json({"type": "start", "revision": saved["revision"], "local_dictation": True})
            assert ws.receive_json()["type"] == "ready"
            seq = 0

            def speak_turn():
                nonlocal seq
                for block in [LOUD] * 20 + [SILENT] * 43:
                    seq += 1
                    ws.send_bytes(frame(seq, 16000)[:8] + block)

            speak_turn()
            assert started.wait(2)
            assert ws.receive_json()["type"] == "audio"
            ws.send_json({"type": "interrupt", "epoch": 1, "reason": "stop", "played_ms": 0})
            speak_turn()
            release.set()
            event = ws.receive_json()
            assert event["type"] == "question" and event["epoch"] == 1
            assert event["text"] == "哪个区域营收最高"
            assert len(calls) == 2
            ws.send_json({"type": "close"})
            assert closed.wait(3)
    assert not client.get(path).json()["preview_ref"]
    details = client.get("/api/analysis/traces/" + path.rsplit("/", 1)[1])
    assert details.is_success
    trace = json.dumps(details.json(), ensure_ascii=False)
    assert "本机离线听写" in trace
    private = base64.b64encode(LOUD).decode()
    for marker in ("哪个区域营收最高", "过期的请求", "你问的是", private):
        assert marker not in trace
        for database in tmp_path.glob("traces.sqlite*"):
            assert marker.encode() not in database.read_bytes()
