"""Local file recognition is based on the payload, independent of the file chooser."""

import io
import zipfile

import pytest
from openpyxl import Workbook

from workbench.server import sources
from workbench.server.common import Problem


@pytest.mark.parametrize(
    "name,delimiter,encoding",
    [
        ("样本", "\t", "utf-16"),
        ("报价", "|", "utf-16-le"),
        ("报价", ",", "utf-16-be"),
        ("读数.bin", ";", "gb18030"),
        ("测量.CSV", "|", "utf-8-sig"),
        ("样本.tsv", ",", "utf-8"),
        ("下载.xlsx", ",", "utf-8"),
        ("名称.exe", ",", "utf-8"),
        ("原始读数.sql", ";", "utf-16"),
    ],
)
def test_delimited_content_overrides_extension(host, name, delimiter, encoding):
    text = f'编号{delimiter}记录\r\nA{delimiter}"左{delimiter}右"\r\nB{delimiter}"第1行\r\n第2行"'
    (item,) = sources.parse(host, name, text.encode(encoding))
    assert item["type"] == "table" and item["headers"] == ["编号", "记录"]
    assert item["rows"] == [["A", f"左{delimiter}右"], ["B", "第1行\r\n第2行"]]
    assert item["anchors"] == ["2", "3–4"]
    assert item["file"] == name


@pytest.mark.parametrize(
    "data,anchors",
    [
        (b'[{"id":"a","n":7},{"id":"b","n":9}]', ["/0", "/1"]),
        (b'{"id":"a","n":7}\n\n{"id":"b","n":9}', ["1", "3"]),
        (b'{\n"id":"a",\n"n":7}', ["1"]),
    ],
)
def test_json_no_suffix_and_preserved_locators(host, data, anchors):
    (item,) = sources.parse(host, "events", data)
    assert item["headers"] == ["id", "n"]
    assert item["anchors"] == anchors
    assert item["rows"][0] == ["a", "7"]


def test_native_text_fallback_exposes_its_limit(host):
    (item,) = sources.parse(host, "settings.cfg", b"[display]\nmode=dark")
    assert item["type"] == "doc" and item["plainFallback"]
    assert item["lines"] == ["[display]", "mode=dark"]
    assert item["warnings"]
    (item,) = sources.parse(host, "guide.md", b"# Chapter 1\nHello")
    assert "plainFallback" not in item
    for text in (b"[2026-12-01] event", b"Use the selected lines.", b"With a new team"):
        (item,) = sources.parse(host, "notes", text)
        assert item["type"] == "doc" and item["plainFallback"]


def test_renamed_excel_keeps_visibility_and_formula_protection(host):
    book = Workbook()
    book.active.append(["id", "qty", "calc"])
    book.active.append(["X1", 5, "=B2*3"])
    secret = book.create_sheet("Hidden")
    secret.append(["forbidden"])
    secret.sheet_state = "hidden"
    content = io.BytesIO()
    book.save(content)
    (item,) = sources.parse(host, "renamed", content.getvalue())
    assert item["sheet"] == book.active.title
    assert item["rows"] == [["X1", "5", ""]]
    assert item["unresolved"] == ["calc"] and "forbidden" not in str(item)


def _zip(content):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path, payload in content.items():
            archive.writestr(path, payload)
    return output.getvalue()


def test_docx_body_anchors_omit_nonbody_members(host):
    xml = """<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <w:body>
        <w:p><w:r><w:t>第</w:t></w:r><w:r><w:t>一段</w:t></w:r></w:p>
        <w:tbl><w:tr><w:tc><w:p><w:r><w:t>表格</w:t></w:r></w:p></w:tc></w:tr></w:tbl>
      </w:body></w:document>"""
    zipped = _zip({"word/document.xml": xml, "word/comments.xml": "private"})
    (item,) = sources.parse(host, "文稿.unknown", zipped)
    assert item["type"] == "doc"
    assert item["lines"] == ["第一段", "表格"]
    assert item["anchors"] == ["段落 1", "段落 2"]
    assert "private" not in str(item)


def _pdf(text):
    stream = b"BT /F1 11 Tf 15 50 Td (" + text + b") Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Count 1 /Kids [3 0 R] >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 160 80] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>"
        ),
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    raw = b"%PDF-1.4\n"
    rows = b"0000000000 65535 f \n"
    for n, obj in enumerate(objects, 1):
        rows += b"%010d 00000 n \n" % len(raw)
        raw += b"%d 0 obj\n%s\nendobj\n" % (n, obj)
    return raw + (
        b"xref\n0 6\n%strailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
        % (rows, len(raw))
    )


def test_pdf_requires_text_and_preserves_page_anchor(host):
    (item,) = sources.parse(host, "packet", _pdf(b"Sample 123"))
    assert item["lines"] == ["Sample 123"]
    assert item["anchors"] == ["第 1 页 · 1"]
    with pytest.raises(Problem, match="文字层"):
        sources.parse(host, "scan.pdf", _pdf(b""))


@pytest.mark.parametrize(
    "data",
    [
        b"\x89PNG\r\n\x1a\n",
        b"%PDF-1.4\ncorrupt",
        b"\x00\x01ABC\x03",
        b'{"id":1,"id":2}',
        b'[{"id":[1,2]}]',
        b'{ "a": ',
        b'{"x":"\\ud800"}',
    ],
)
def test_invalid_or_binary_never_disguised_as_text(host, data):
    with pytest.raises(Problem):
        sources.parse(host, "packet", data)


def test_unsafe_word_markup_and_hard_limits_are_not_ai_candidates(host):
    forbidden = _zip({"word/document.xml": b"<!DOCTYPE doc><doc/>"})
    with pytest.raises(Problem) as exc:
        sources.parse(host, "file", forbidden)
    assert exc.value.status == 403
    with pytest.raises(Problem) as exc:
        sources.parse(host, "file", b"x" * (sources.MAX_BYTES + 1))
    assert exc.value.status == 413


@pytest.mark.parametrize(
    "data",
    [
        b"SELECT * FROM events;",
        b"SELECT id FROM events",
        b"-- staging\nINSERT INTO logs VALUES (1, 2), (3, 4);",
        b"/* dump */\nCREATE TABLE t(b integer",
    ],
)
def test_sql_statements_are_not_external_ai_candidates(host, data):
    with pytest.raises(Problem) as exc:
        sources.parse(host, "old", data)
    assert exc.value.status == 403


def test_hidden_sql_payload_remains_schema_only(host):
    (item,) = sources.parse(
        host,
        "record",
        b"-- dump\nCREATE TABLE events(id INTEGER,name TEXT);INSERT INTO events VALUES (1,'secret');",
    )
    assert item["type"] == "schema" and item["headers"] == ["id", "name"]
    assert "secret" not in str(item)


def test_column_limits_do_not_offer_ai_bypass(host):
    data = ",".join(f"c{i}" for i in range(sources.MAX_COLS + 1))
    raw = f"{data}\n{data}".encode()
    with pytest.raises(Problem) as exc:
        sources.parse(host, "table", raw)
    assert exc.value.status == 413
    raw = b"[{" + b",".join(f'"c{i}":1'.encode() for i in range(300)) + b"}]"
    with pytest.raises(Problem) as exc:
        sources.parse(host, "sample", raw)
    assert exc.value.status == 413
