"""Adapt the installed SkyLive gateway to an individual DataAgent project task."""

import asyncio
import json
import threading
from contextlib import suppress
from types import SimpleNamespace

from fastapi import WebSocketDisconnect

from dataagent_standard.duplex_settings import VoiceError

from .common import Problem, uid


class LiveTask:
    def __init__(self, store, pid, tid):
        self.store, self.pid, self.tid = store, pid, tid
        self.ws = store
        self.lock = threading.RLock()
        self.status = "listening"
        self.voice_connections = 0
        self.voice_token = self.voice_input = None
        self.last = self.active = self.view = self.guidance = None

    def validate_preview(self):
        with self.store.connect() as db:
            p = self.store.session(db, self.pid)
            if p.task(self.tid)["archived"]:
                raise VoiceError("任务已归档，实时会话结束。")
            if any(a.get("blocked") for a in p.assets.values() if a["origin"] == "fde"):
                # Never share a view after its source has been withdrawn during the session.
                blocked = {a["id"] for a in p.assets.values() if a.get("blocked")}
                if hasattr(self, "initial_blocked") and not blocked <= self.initial_blocked:
                    raise VoiceError("资料权限发生变化，请重新确认共享范围。")
                self.initial_blocked = blocked
            elif not hasattr(self, "initial_blocked"):
                self.initial_blocked = set()

    def record(self, kind, **meta):
        # A volatile correlation id is sufficient. Raw voice, video and transcripts stay out of logs.
        self.last = uid("event")
        return self.last

    def result(self, job, question, answer, ref):
        with self.lock:
            if not ref or self.voice_input != (ref, question) or not answer:
                return
            self.active = SimpleNamespace(op_id=job, question=question, voice_ref=ref)
            self.status = "preview" if answer["kind"] == "analysis" else "guided"
            self.guidance = (
                {"text": answer.get("summary", "")} if answer["kind"] == "clarify" else None
            )
            self.view = {
                "title": answer["title"],
                "current": {
                    "check": {"ok": answer.get("proof", {}).get("verified", False)},
                    "total": {"value": answer.get("total", {}).get("v")},
                },
            }


async def connect(peer, store, pid, tid):
    await peer.accept()
    session = LiveTask(store, pid, tid)
    sid = (pid, tid)
    message = None
    try:
        await asyncio.to_thread(session.validate_preview)
        async with asyncio.timeout(8):
            raw = await peer.receive_text()
            if len(raw) > 1024:
                raise VoiceError("实时连接参数过长。")
            options = json.loads(raw)
        if sid in store.sessions:
            raise VoiceError("该任务已开启实时连接。")
        store.sessions[sid] = session
        await store.runtime.realtime(peer, session, options)
    except WebSocketDisconnect:
        return
    except (VoiceError, Problem) as exc:
        message = str(exc)
    except (ValueError, KeyError, TypeError, RuntimeError, AttributeError, TimeoutError, OSError):
        message = "实时连接失败，请检查协议、地址和模型配置。"
    finally:
        if store.sessions.get(sid) is session:
            del store.sessions[sid]
        with session.lock:
            session.status = "closed"
        with suppress(RuntimeError, WebSocketDisconnect, OSError):
            if message:
                await peer.send_json({"type": "error", "message": message})
            await peer.close(code=1008 if message else 1000)
