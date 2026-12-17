"""Local analysis traces. Playback uses only immutable, already redacted snapshots."""

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from time import time_ns
from types import NoneType
from uuid import uuid4

from dataagent_data.adapters.storage.sqlite import SqliteDatabase, SqliteTraceRepository
from dataagent_runtime.errors import CapabilityError

from .plugins import ROOT

_CONTEXT = {
    "version": (int,),
    "turn_seq": (int,),
    "focus": (str, NoneType),
    "group": (str, NoneType),
    "metric": (str, NoneType),
    "total": (int, float, NoneType),
    "view_revision": (int,),
    "model": (bool,),
}
_META = {
    "input_id": (str,),
    "response_id": (str,),
    "model_session_id": (str,),
    "phase": (str,),
    "delivery_stopped": (bool,),
    "backend_stop": (str,),
    "decision": (str,),
    "source_focus": (str,),
    "reason": (str,),
    "force_listen": (bool,),
    "tool": (str,),
    "media_ms": (int,),
    "played_ms": (int,),
    "voice_epoch": (int,),
    "samples": (int,),
    "method": (str,),
    "fields": (int,),
    "filters": (int,),
}
_DEMO_TITLE = "全双工改口示例（模拟）"


def _summary(values: dict, schema: dict[str, tuple[type, ...]]) -> dict:
    # The controller supplies approved labels. Never persist extra fields or nested data.
    return {
        key: value
        for key, value in values.items()
        if type(value) in schema.get(key, ()) and (type(value) is not float or math.isfinite(value))
    }


def _demo() -> list[dict]:
    # Sanitized loopback events from skydive/omni-evidence.json. The demo clock uses
    # media offsets on 2026-12-15, not observed model timings.
    return json.loads((ROOT / "samples/omni-trace.json").read_bytes())


def _title(first_seq: int) -> str:
    return f"分析会话 · #{first_seq}"


def _updated(ms: int) -> str:
    return datetime.fromtimestamp(ms / 1000, UTC).isoformat(timespec="milliseconds")


class TraceStore:
    """One task stream per local analysis session. Only global seq is a resume token."""

    def __init__(self, home: Path):
        self._repo = SqliteTraceRepository(SqliteDatabase(home / "traces.sqlite"))

    def append(
        self,
        session_id: str,
        *,
        kind: str,
        generation: int,
        context: dict,
        meta: dict | None = None,
        parent: str | None = None,
        event_id: str | None = None,
    ) -> str:
        from .workspace import Conflict

        if session_id == "demo":
            raise ValueError("模拟示例只可回放")
        # The task ID is the session ID, so (session_id, parent) always names the
        # source, even when another session uses identical event IDs.
        if parent is not None and not self._repo.get_event(session_id, parent):
            raise ValueError("无法确认来源事件")
        payload = {
            "generation": generation,
            "context": _summary(context, _CONTEXT),
            "meta": _summary(meta or {}, _META),
            "parent": parent,
        }
        try:
            record, _ = self._repo.append(
                session_id,
                kernel_session_id=session_id,
                event_id=event_id or uuid4().hex,
                kind=kind,
                payload=payload,
                ts_ms=time_ns() // 1_000_000,
            )
        except CapabilityError as exc:
            raise Conflict("同一会话内的事件编号重复，内容不一致") from exc
        return record.event_id

    def list_sessions(self) -> list[dict]:
        with self._repo.db.session() as db:
            rows = db.execute("""
                SELECT id, first_seq, n, ts_ms
                FROM (
                    SELECT kernel_session_id AS id, min(seq) AS first_seq,
                           max(seq) AS last_seq, count(*) AS n
                    FROM trace_events GROUP BY kernel_session_id
                ) JOIN trace_events ON seq = last_seq
                ORDER BY last_seq DESC
            """).fetchall()
        sessions = [
            {
                "id": r["id"],
                "title": _title(r["first_seq"]),
                "demo": False,
                "updated": _updated(r["ts_ms"]),
                "count": r["n"],
            }
            for r in rows
        ]
        demo = _demo()
        sessions.append(
            {
                "id": "demo",
                "title": _DEMO_TITLE,
                "demo": True,
                "updated": _updated(demo[-1]["ts_ms"]),
                "count": len(demo),
            }
        )
        return sessions

    def read(self, session_id: str, after: int = 0, limit: int = 500) -> dict:
        from .workspace import Missing

        if not 0 <= after < 2**63 - 1 or not 1 <= limit <= 500:
            raise ValueError("追踪记录分页参数无效")
        if session_id == "demo":
            title = _DEMO_TITLE
            events = [e for e in _demo() if e["seq"] > after]
        else:
            first = self._repo.read_from(session_id, limit=1)
            if not first:
                raise Missing("未找到该分析会话")
            title = _title(first[0].seq)
            records = self._repo.read_by_kernel_session(
                session_id, cursor=after + 1, limit=limit + 1
            )
            events = [
                dict(seq=r.seq, event_id=r.event_id, kind=r.kind, ts_ms=r.ts_ms, **r.payload)
                for r in records
            ]
        return {
            "id": session_id,
            "title": title,
            "demo": session_id == "demo",
            "events": events[:limit],
            "has_more": len(events) > limit,
        }
