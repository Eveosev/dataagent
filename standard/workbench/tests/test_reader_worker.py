"""Exercise the actual isolated extraction worker, with no network or model credentials."""

import json
import math
import struct
import subprocess
from types import SimpleNamespace

import pytest

from workbench.server import adaptive
from workbench.server.common import Problem

LINES = "records = text.splitlines()\nline = record"
TABLE = "records = text.splitlines()\nheaders = ['id','value']\nrow = "


def test_fixed_width_and_full_record_match_are_repeatable():
    raw = "A101  -7\n\nB928  +9\n".encode("utf-16")
    expected = {
        "headers": ["id", "value"],
        "rows": [["A101", "-7"], ["B928", "+9"]],
        "anchors": ["1", "3"],
    }
    match = r'match(r"(\w+)\s+([+-]\d+)", record)'
    for expr in ("[record[:4], record[4:].strip()]", match):
        assert adaptive.run_code(TABLE + expr, "utf-16", raw) == expected
    invalid = raw + "unmatched".encode("utf-16")[2:]
    assert adaptive.run_code(TABLE + match, "utf-16", invalid) == {"error": "match"}


def test_nested_records_keep_null_zero_false_and_reject_duplicate_keys():
    code = """records = json(text)["events"]
headers = ["id", "value"]
row = [record["device"][0], record["reading"]["x"]]"""
    data = {"events": [{"device": ["001"], "reading": {"x": v}} for v in (0, False, None, "低温")]}
    raw = json.dumps(data).encode()
    result = adaptive.run_code(code, "utf-8", raw)
    assert result["rows"] == [["001", v] for v in (0, False, None, "低温")]
    assert type(result["rows"][0][1]) is int and result["rows"][1][1] is False
    duplicated = raw.replace(b'"x": 0', b'"x": 5, "x": 0')
    assert adaptive.run_code(code, "utf-8", duplicated) == {"error": "shape"}


def test_zero_and_false_alone_are_data_even_when_no_value_is_truthy():
    code = 'records = json(text)\nheaders = ["value"]\nrow = [record]'
    rows = adaptive.run_code(code, "utf-8", b"[0, false]")["rows"]
    assert len(rows) == 2 and type(rows[0][0]) is int and rows[1][0] is False
    assert adaptive.run_code(code, "utf-8", b'[null," "]') == {"error": "empty"}


def test_binary_records_must_be_complete_finite_and_explicitly_ordered():
    code = """records = unpack(">4shf", raw[3:])
headers = ["tag", "count", "value"]
row = [record[0].decode("ascii"), record[1], record[2]]"""
    raw = b"DA\x01" + struct.pack(">4shf4shf", b"S001", -3, 2.5, b"S002", 5, -0.5)
    result = adaptive.run_code(code, "", raw)
    assert result["rows"] == [["S001", -3, 2.5], ["S002", 5, -0.5]]
    assert result["anchors"] == ["1", "2"]
    assert adaptive.run_code(code, "", raw[:-1]) == {"error": "shape"}
    nonfinite = raw[:-4] + struct.pack(">f", math.nan)
    assert adaptive.run_code(code, "", nonfinite) == {"error": "shape"}
    assert "error" in adaptive.run_code(code.replace(">4shf", "@4shf"), "", raw)


def test_quoted_delimiters_and_document_mode():
    code = """records = csv(text, "|")[1:]
headers = csv(text, "|")[0]
row = record"""
    raw = b'id|name\r\n001|"a|b"\r\n002|"x""y"'
    assert adaptive.run_code(code, "utf-8", raw)["rows"] == [["001", "a|b"], ["002", 'x"y']]
    raw = "前缀甲\r\n\n前缀乙".encode("gb18030")
    result = adaptive.run_code(LINES + '.removeprefix("前缀")', "gb18030", raw)
    assert result == {"headers": [], "rows": ["甲", "乙"], "anchors": ["1", "3"]}


@pytest.mark.parametrize(
    "code",
    [
        "import math\n" + LINES,
        "records = ['fake']\nline = record",
        "records = [text, text]\nline = record",
        "records = text.splitlines()\nline = 'fabricated'",
        "records = text.splitlines()\nrecords = text.splitlines()\nline = record",
        TABLE + "[record, 7]",
        TABLE + "[record, text]",
        TABLE + "[record, raw[0]]",
        TABLE + "[record, headers[0]]",
        TABLE + "[record, open()]",
        TABLE + "[record, __import__('math')]",
        TABLE + "[record, record.__class__]",
        TABLE + "[record, getattr(record, 'strip')()]",
        TABLE + "[record, record.format()]",
        TABLE + "[record, record + record]",
        TABLE + "[item for item in record]",
        TABLE + "[record, (lambda: 9)()]",
        TABLE + "[record, record.split(sep='|')[0]]",
        TABLE + "[record, record[::2]]",
        "records = raw.decode('unicode_escape').splitlines()\nline = record",
    ],
)
def test_only_input_derived_values_and_parser_operations_are_allowed(code):
    result = adaptive.run_code(code, "utf-8", b"secret|42")
    assert set(result) == {"error"} and result["error"] in adaptive.REASONS


@pytest.mark.parametrize(
    ("code", "data"),
    [
        (TABLE + "record.split('|')", b"a|1\nb|2|extra"),
        (TABLE + "[record, record.split('|')]", b"a|1"),
        (TABLE + "[record[:0], record[:0]]", b"input"),
        (TABLE + "[record, record[-1]]", b"ok\n\x00"),
        (TABLE + "[record, record[-1]]", b"ok\n\xff"),
        (LINES, b"\n\t\r"),
        (LINES, b"\x00\x04"),
        (LINES, b"X" * 32_769),
        (TABLE.replace("'value'", "' ID '") + "record.split('|')", b"id|xx"),
        (LINES, "\u0080\u009d".encode()),
        ("records = json(text)\nline = record", b'["a\\nb","c"]'),
        ("records = json(text)\nline = record", b'["a\\n"]'),
        ("records = json(text)\nline = record", b'["\\ud800"]'),
        ("records = json(text)\nline = record", b'{"key":"abc"}'),
        ("records = json(text)\nline = record", b'["abc",null]'),
        ("records = json(text)\nline = record", b'["abc"'),
        ("records = csv(text, '|')\nline = record[1]", b'abc|"unclosed'),
        ("records = csv(text, '|')\nline = record[0]", b"x|" * 256 + b"x"),
    ],
)
def test_malformed_data_never_returns_partial_or_fabricated_success(code, data):
    result = adaptive.run_code(code, "utf-8", data)
    assert set(result) == {"error"} and result["error"] in adaptive.REASONS


def test_no_host_environment_or_partial_output_after_timeout(monkeypatch):
    calls = []

    def timed_out(argv, **kwargs):
        calls.append(kwargs)
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"], output=b'{"rows":[["unsafe"]]}')

    monkeypatch.setattr(adaptive.subprocess, "run", timed_out)
    assert adaptive.run_code("UNREADABLE", "", b"x") == {"error": "unknown"}
    assert adaptive.run_code(LINES + " " * 6001, "", b"x") == {"error": "limits"}
    assert not calls
    assert adaptive.run_code(LINES, "utf-8", b"x") == {"error": "limits"}
    assert len(calls) == 1
    assert calls[0]["env"] == {} and 0 < calls[0]["timeout"] <= 10


def test_duplicate_headings_are_rejected_without_leaking_values_on_retry(monkeypatch):
    calls = []

    def answer(_connection, messages, **_kwargs):
        calls.append(messages)
        return TABLE.replace("'value'", "' ID '") + "record.split('|')"

    monkeypatch.setattr(adaptive, "chat", answer)
    raw = b"a|1\n" * 12 + b"private-end|3"
    conn = SimpleNamespace(model="fixture")
    with pytest.raises(Problem) as error:
        adaptive.extract(None, "private-name.data", raw, conn, adaptive.sample(raw), "")
    assert error.value.status == 422 and len(calls) == 2
    assert "private" not in repr(calls) and "private" not in str(error.value)
