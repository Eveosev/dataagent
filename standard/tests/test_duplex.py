"""Offline input from simulated model callbacks. No model, media or tool I/O."""

from concurrent.futures import ThreadPoolExecutor

from dataagent_standard.duplex import DuplexGate


def test_t38_late_stop_ack_media_and_tools_never_touch_response_two():
    gate = DuplexGate()
    assert gate.begin(1, "r1")
    assert gate.accept(1, "r1", "audio", 0)
    assert gate.stop(1)
    assert not gate.accept(1, "r1", "text", 1)
    assert not gate.begin(1, "r1")
    assert gate.begin(2, "r2")
    assert not gate.stop(1)
    assert not gate.begin(1, "r1")

    delivered = []
    for kind in ("ack", "text", "audio", "tool"):
        for generation, response in ((1, "r1"), (1, "r2"), (2, "r1"), (2, "r2")):
            if gate.accept(generation, response, kind, 1):
                delivered.append((response, kind))
    assert delivered == [("r2", kind) for kind in ("ack", "text", "audio", "tool")]
    assert gate.accept(2, "r2", "audio", 2)
    assert gate.stop(2)
    assert not gate.stop(2)
    assert not gate.accept(2, "r2", "audio", 3)


def test_duplicate_begin_does_not_reset_per_stream_high_water_marks():
    gate = DuplexGate()
    assert not gate.accept(0, "r", "audio", 0)
    assert gate.begin(0, "r")
    assert gate.accept(0, "r", "text", 0)
    assert gate.accept(0, "r", "audio", 0)
    assert gate.accept(0, "r", "audio", 3)
    assert not gate.begin(0, "other")
    assert not gate.begin(0, "r")
    assert not gate.accept(0, "r", "audio", 3)
    assert not gate.accept(0, "r", "audio", 2)
    assert gate.accept(0, "r", "text", 1)
    assert gate.begin(1, "r")
    assert not gate.accept(0, "r", "tool", 2)
    assert gate.accept(1, "r", "text", 0)


def test_duplicate_concurrent_tool_callbacks_pass_once():
    gate = DuplexGate()
    assert gate.begin(1, "r1")
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = pool.map(lambda _: gate.accept(1, "r1", "tool", 1), range(32))
        assert sum(results) == 1


def test_invalid_identifiers_or_chunk_numbers_fail_closed():
    gate = DuplexGate()
    assert not gate.begin(1, "")
    assert gate.begin(1, "r1")
    assert not gate.stop(True)
    assert not gate.accept(True, "r1", "tool", 1)
    assert not gate.accept(1, "r1", "", 1)
    assert not gate.accept(1, "r1", "tool", -1)
    assert not gate.accept(1, "r1", "tool", 0.5)
    assert gate.accept(1, "r1", "tool", 0)
