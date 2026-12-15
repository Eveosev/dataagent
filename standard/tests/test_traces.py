"""Trace and Context Manager regression cases from chapter 24, §10.3."""

from datetime import datetime

import pytest
from dataagent_data.adapters.storage.sqlite import SqliteDatabase

from dataagent_standard.traces import TraceStore
from dataagent_standard.workspace import Conflict, Missing


def test_t32_t33_resume_by_global_seq_resolve_by_session_and_event_id(tmp_path, monkeypatch):
    store = TraceStore(tmp_path)
    times = iter(range(54, 0, -1))
    monkeypatch.setattr("dataagent_standard.traces.time_ns", lambda: next(times) * 1_000_000)
    for event in store.read("demo")["events"]:
        for session in ("S1", "S2"):
            store.append(
                session,
                event_id=event["event_id"],
                kind=event["kind"],
                generation=event["generation"],
                context={**event["context"], "focus": session},
                meta=event["meta"],
                parent=event["parent"],
            )
    sessions = store.list_sessions()
    assert [s["id"] for s in sessions] == ["S2", "S1", "demo"]
    assert all(s["count"] == 27 for s in sessions)
    assert all(datetime.fromisoformat(s["updated"]) for s in sessions)
    assert not sessions[0]["demo"] and sessions[0]["title"].startswith("分析会话")

    for offset, name in enumerate(("S1", "S2"), 1):
        page = store.read(name, limit=2)
        events = list(page["events"])
        reopened = TraceStore(tmp_path)
        while page["has_more"]:
            page = reopened.read(name, after=events[-1]["seq"], limit=2)
            assert 1 <= len(page["events"]) <= 2
            events.extend(page["events"])
        assert [e["seq"] for e in events] == list(range(offset, 55, 2))
        assert [e["ts_ms"] for e in events] == list(range(55 - offset, 0, -2))
        assert {e["context"]["focus"] for e in events} == {name}
        assert [e["seq"] for e in events if e["event_id"] == events[-1]["parent"]] == [48 + offset]
        assert reopened.read(name, after=events[-1]["seq"])["events"] == []


def test_t33_refuse_dangling_or_conflicting_event_and_keep_retry_idempotent(tmp_path):
    store = TraceStore(tmp_path)
    data = {"event_id": "same", "generation": 1, "kind": "query", "context": {}}
    assert store.append("S1", **data) == store.append("S1", **data) == "same"
    with pytest.raises(Conflict):
        store.append("S1", **{**data, "kind": "preview"})
    for name, parent in (("S1", "missing"), ("S2", "same")):
        with pytest.raises(ValueError, match="来源"):
            store.append(name, kind="preview", generation=1, context={}, parent=parent)
    assert len(store.read("S1")["events"]) == 1
    with pytest.raises(Missing):
        store.read("S2")


def test_t34_demo_tracks_active_and_source_focus_without_future_results(tmp_path):
    store = TraceStore(tmp_path)
    (example,) = store.list_sessions()
    assert example["demo"] and "模拟" in example["title"]
    with pytest.raises(ValueError):
        store.append("demo", kind="preview", generation=1, context={})
    events = store.read("demo")["events"]
    assert [e["seq"] for e in events] == list(range(1, 28))
    assert events[10]["context"]["focus"] == "华东"
    assert events[11]["context"]["focus"] == "华南"
    assert events[10]["context"]["group"] == events[11]["context"]["group"] == "渠道"
    for event in events[12:14]:
        assert event["meta"]["decision"] == "stale"
        assert event["meta"]["reason"]
        assert event["meta"]["source_focus"] == "华东"
        assert event["context"]["focus"] == "华南"
        assert event["generation"] == events[10]["generation"] < events[11]["generation"]
    assert all(e["context"]["total"] is None for e in events[:26])
    assert events[26]["context"]["total"] == 1877020
    assert events[26]["parent"] == events[24]["event_id"]
    assert events[24]["meta"]["input_id"] == "i9"
    events[10]["context"]["total"] = 123
    previous = store.read("demo", after=10, limit=1)
    assert previous["has_more"]
    assert previous["events"][0]["context"]["total"] is None


def test_t39_read_only_replay_keeps_snapshots_and_only_stores_safe_fields(tmp_path, monkeypatch):
    store = TraceStore(tmp_path)
    context = {"version": 1, "total": None, "rows": ["PRIVATE"], "model": "PRIVATE"}
    parent = store.append(
        "S",
        kind="query",
        generation=1,
        context=context,
        meta={
            "tool": "query",
            "sql": "PRIVATE",
            "fields": {"name": "PRIVATE"},
            "filters": "PRIVATE",
        },
    )
    context.update(version=2, total=3)
    store.append("S", kind="adopted", generation=1, context=context, parent=parent)
    statements = []
    connect = SqliteDatabase.connect

    def watch(db):
        conn = connect(db)
        conn.set_trace_callback(statements.append)
        return conn

    monkeypatch.setattr(SqliteDatabase, "connect", watch)
    for _ in range(3):
        assert store.list_sessions()[0]["count"] == 2
        before, after = store.read("S")["events"]
        assert before["context"] == {"version": 1, "total": None}
        assert before["meta"] == {"tool": "query"}
        assert after["context"]["total"] == 3
        assert after["parent"] == before["event_id"] == parent

    assert statements and all(s.lstrip().upper().startswith("SELECT") for s in statements)
    assert all(b"PRIVATE" not in f.read_bytes() for f in tmp_path.iterdir())
