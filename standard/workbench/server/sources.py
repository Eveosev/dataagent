"""Decode local material into typed, immutable snapshots. No SQL or formulas run."""

import codecs
import csv
import io
import json
import math
import re
import zipfile
from collections import Counter
from contextlib import closing
from datetime import date, datetime
from pathlib import Path
from xml.etree.ElementTree import ParseError
from xml.parsers.expat import ExpatError

import openpyxl
from defusedxml.common import DefusedXmlException

from dataagent_standard.intake import InputError, _header, _shape

from . import readers
from .common import Problem, digest, filename, label, stop

OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
MAX_BYTES = 16 * 1024**2
MAX_ROWS = readers.MAX_LINES
MAX_COLS = 256
MAX_CELLS = 650_000
MAX_CELL = 32_768
MAX_SHEETS = 48
DOCUMENTS = {".txt", ".md", ".markdown"}
SEPARATORS = {".csv": ",", ".tsv": "\t", ".psv": "|"}
NON_TEXT = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f\ud800-\udfff]")
ID_NAME = re.compile(
    r"(?:编码|代码|编号|单号|学号|手机|邮编|工号|(?<![A-Za-z0-9])(?i:id|code|key)|(?<=[a-z])(?:ID|Id|Key|Code))$"
)


def decode(data):
    """Use a BOM when present. Never turn control bytes into a successful document."""
    if data.startswith((codecs.BOM_UTF32_LE, codecs.BOM_UTF32_BE)):
        encodings = ("utf-32",)
    elif data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        encodings = ("utf-16",)
    elif b"\0" in data[:65536] and b"\n" in data[:65536] and len(data) % 2 == 0:
        # Some exports omit a UTF-16 BOM. Require aligned NUL bytes and a
        # newline, rather than attempting arbitrary binary as wide text.
        probe = data[:65536]
        bias = probe[1::2].count(b"\0") - probe[::2].count(b"\0")
        encodings = ("utf-16-le",) if bias >= 2 else ("utf-16-be",) if bias <= -2 else ()
    else:
        encodings = ("utf-8-sig", "gb18030")
    for codec in encodings:
        try:
            value = data.decode(codec)
        except UnicodeError:
            continue
        if NON_TEXT.search(value):
            stop("文件包含二进制数据或控制字符，无法直接按文本读取。")
        return value
    stop("无法识别文本编码或二进制结构，请核对文件来源。")


def cell(value):
    if value is None:
        return ""
    if isinstance(value, datetime) and value.time() == datetime.min.time():
        value = value.date()
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, float) and not math.isfinite(value):
        stop("包含无穷值或无效数值，请核对原文件。")
    text = label(value)
    if len(text) > MAX_CELL:
        stop("单元格超过 32,768 个字符，请拆分内容。", 413)
    if NON_TEXT.search(text):
        stop("单元格包含无法读取的控制字符。")
    return text


def size(rows, cols):
    if rows > MAX_ROWS or cols > MAX_COLS or rows * cols > MAX_CELLS:
        stop("请将每张表控制在 50,000 行、256 列和 65 万个单元格内。", 413)


def headers(values):
    names = [cell(x) for x in values]
    if any(len(name) > 120 for name in names):
        stop("字段名最多 120 个字符，请缩短表头。", 413)
    try:
        _header(names)
    except InputError as exc:
        stop(str(exc))
    return names


def batches(values):
    start = weight = 0
    for i, value in enumerate(values):
        weight += len(value)
        if i - start >= 10_000 or weight > 150_000:
            yield values[start:i]
            start, weight = i, len(value)
    if start < len(values):
        yield values[start:]


def profile(host, field, values):
    kinds = set()
    for batch in batches(values):
        if any(batch):
            kinds.add(host.call("data_profile", values=batch)["kind"])
    kind = next(iter(kinds)) if len(kinds) == 1 else "text"
    if kind == "number" and ID_NAME.search(field):
        kind = "text"
    counts = Counter(v for v in values if v)
    if (
        kind == "text"
        and counts
        and all(re.match(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}.*)?$", v) for v in counts)
    ):
        try:
            for value in counts:
                datetime.fromisoformat(value)
            kind = "date"
        except ValueError:
            pass
    distinct = {float(v) for v in counts} if kind == "number" else counts
    missing = len(values) - counts.total()
    return {
        "name": field,
        "kind": kind,
        "missing": missing,
        "distinct": len(distinct),
        "candidate": bool(values) and not missing and len(distinct) == len(values),
        "examples": [{"value": v[:120], "count": n} for v, n in counts.most_common(5)],
        "min": min(distinct, default=None) if kind != "text" else None,
        "max": max(distinct, default=None) if kind != "text" else None,
    }


def table(host, name, fields, records, anchors=None, *, warnings=None, unresolved=None):
    fields = headers(fields)
    if not fields or not records:
        stop("需要表头和至少一行记录。")
    size(len(records), len(fields))
    rows = []
    for i, record in enumerate(records):
        if len(record) != len(fields):
            stop(f"第 {i + 1} 条记录的列数与表头不同，请检查分隔符或引号。")
        rows.append([cell(v) for v in record])
    profiles = [profile(host, key, [r[j] for r in rows]) for j, key in enumerate(fields)]
    return {
        "type": "table",
        "name": name,
        "headers": fields,
        "columns": profiles,
        "rows": rows,
        "anchors": anchors or [str(n + 1) for n in range(len(rows))],
        "count": len(rows),
        "warnings": warnings or [],
        "unresolved": unresolved or [],
    }


def delimited(host, name, text, sep):
    reader = csv.reader(io.StringIO(text, newline=""), delimiter=sep, strict=True)
    fields = next(reader, [])
    size(1, len(fields))
    records, anchors = [], []
    start = reader.line_num + 1
    for r in reader:
        if r:
            size(len(records) + 1, len(fields))
            anchors.append(str(start) if start == reader.line_num else f"{start}–{reader.line_num}")
            records.append(r)
        start = reader.line_num + 1
    return table(host, name, fields, records, anchors)


def workbook(host, data, skipped=None):
    if skipped is None:
        skipped = []

    def open_book(values):
        return closing(
            openpyxl.load_workbook(
                io.BytesIO(data), read_only=True, data_only=values, keep_links=False
            )
        )

    with open_book(True) as book, open_book(False) as expressions:
        if len(book.worksheets) > MAX_SHEETS:
            stop("一个工作簿最多支持 48 张工作表。", 413)
        results, total = [], 0
        for sheet in book.worksheets:
            if sheet.sheet_state != "visible":
                continue
            size(max(0, (sheet.max_row or 0) - 1), sheet.max_column or 0)
            raw, anchors, bad, formulas = [], [], set(), 0
            source = expressions[sheet.title]
            for n, (row, literal) in enumerate(zip(sheet.rows, source.rows, strict=True), 1):
                total += len(row)
                if total > MAX_CELLS * 3:
                    stop("工作簿总单元格过多，请拆分后导入。", 413)
                if not any(v.value is not None for v in literal):
                    continue
                values = []
                for j, (v, expression) in enumerate(zip(row, literal, strict=True)):
                    formula = expression.data_type == "f"
                    formulas += int(formula)
                    if (formula and v.value is None) or v.data_type == "e":
                        bad.add(j)
                    values.append(cell(v.value))
                raw.append(values)
                anchors.append(f"{sheet.title} · {n}")
            notes = []
            if formulas:
                notes.append(f"含 {formulas} 个公式，使用工作簿中的缓存值，未重新计算公式。")
            _append_sheet(host, results, skipped, sheet.title, raw, anchors, bad, notes)
        return _visible(results, skipped)


def _append_sheet(host, results, skipped, title, raw, anchors, bad, warnings):
    if len(raw) < 2:
        if raw:
            skipped.append(f"「{title}」没有表头和记录。")
        return
    width = max((j + 1 for r in raw for j, value in enumerate(r) if value), default=0)
    if not width:
        return
    # A single title above a full row of text labels is common in report exports.
    if (
        len(raw) >= 3
        and width > 1
        and sum(map(bool, raw[0])) == 1
        and len(raw[1]) >= width
        and all(raw[1][:width])
        and all(not v.replace(".", "", 1).isdigit() for v in raw[1][:width])
    ):
        raw, anchors = raw[1:], anchors[1:]
        warnings.append(f"已跳过标题，使用「{anchors[0]}」作为表头。")
    fields = raw[0][:width]
    # Keep both columns, including the original position of every repeated name.
    # Reserve all original labels before assigning suffixes.
    reserved = {v.casefold() for v in fields}
    if 1 < len(reserved) < len(fields) and all(fields):
        seen = set()
        renamed = []
        for j, name in enumerate(fields):
            if name.casefold() in seen:
                n = 2
                while True:
                    suffix = f" ({n})"
                    candidate = name[: 120 - len(suffix)] + suffix
                    if candidate.casefold() not in reserved:
                        break
                    n += 1
                fields[j] = candidate
                reserved.add(candidate.casefold())
                renamed.append(f"第 {j + 1} 列「{candidate}」")
            seen.add(name.casefold())
        warnings.append("重名字段已按原列顺序区分：" + "、".join(renamed))
    try:
        headers(fields)
    except Problem as exc:
        if exc.status == 413:
            raise
        skipped.append(f"「{title}」{exc}。")
        return
    unresolved = [fields[j] for j in sorted(bad) if j < len(fields)]
    if unresolved:
        warnings.append("公式缺少缓存或单元格有错误，已限制计算字段：" + "、".join(unresolved))
    item = table(
        host,
        title,
        fields,
        [r[:width] for r in raw[1:]],
        anchors[1:],
        warnings=warnings,
        unresolved=unresolved,
    )
    item["sheet"] = title
    results.append(item)


def _visible(results, skipped):
    if not results:
        stop("未找到带表头和数据的可见工作表。" + " ".join(skipped[:3]))
    return results


def binary_workbook(host, data, skipped):
    skipped = [] if skipped is None else skipped
    results = []
    for title, width, raw, anchors, bad in readers.xls(data):
        size(max(0, len(raw) - 1), width)
        raw = [[cell(v) for v in row] for row in raw]
        _append_sheet(
            host,
            results,
            skipped,
            title,
            raw,
            anchors,
            bad,
            ["旧版 Excel 只读取已保存的值，不执行宏或重新计算公式。"],
        )
    return _visible(results, skipped)


def document(name, text, anchors=None):
    lines = text.splitlines()
    if not text.strip():
        stop("文档中没有可读取的文字。")
    if len(lines) > MAX_ROWS or any(len(x) > MAX_CELL for x in lines):
        stop("文档行数或单行文字过长，请拆分文件。", 413)
    return {
        "type": "doc",
        "name": name,
        "lines": lines,
        "count": len(lines),
        "anchors": anchors or [str(n + 1) for n in range(len(lines))],
    }


def schemas(text):
    # Parse declarations only. Ignore defaults, comments and statements outside CREATE TABLE.
    clean = re.sub(r"/\*.*?\*/|--[^\n]*", " ", text, flags=re.DOTALL)
    start = re.compile(r"(?i)\bcreate\s+table\s+(?:if\s+not\s+exists\s+)?([^\s(]+)\s*\(")
    result = []
    for match in start.finditer(clean):
        name = match[1].strip('`"[]')
        parts, level, quote, at = [], 0, None, match.end()
        for i in range(at, len(clean)):
            c = clean[i]
            if quote:
                if c == quote:
                    quote = None
            elif c in "'\"`":
                quote = c
            elif c == "(":
                level += 1
            elif level == 0 and c in ",)":
                parts.append(clean[at:i].strip())
                at = i + 1
                if c == ")":
                    break
            elif c == ")":
                level -= 1
        else:
            stop("建表声明缺少结束括号。", 403)
        cols = []
        for part in parts:
            if re.match(r"(?i)^(?:constraint|primary|unique|index|key|check|foreign)\b", part):
                continue
            hit = re.match(r'(?s)^\s*(?:"([^"]+)"|`([^`]+)`|\[([^\]]+)\]|(\S+))\s+(.+)$', part)
            if hit:
                field = next(v for v in hit.groups()[:4] if v)
                spec = re.split(r"(?i)\s+(?:default|comment|generated|as)\b", hit[5])[0]
                cols.append([field, spec.strip()[:160]])
        if cols:
            size(1, len(cols))
            result.append(
                {
                    "type": "schema",
                    "name": name,
                    "sheet": name,
                    "cols": cols,
                    "headers": headers([c[0] for c in cols]),
                    "count": len(cols),
                }
            )
        if len(result) > 48:
            stop("请一次导入不超过 48 个建表声明。", 413)
    if not result:
        stop("请提供 CREATE TABLE 字段声明。这里只读取结构，不执行 SQL。", 403)
    return result


def decorate(items, name, origin, receipt=None):
    for a in items:
        a.update(file=name, origin=origin)
        if len(items) == 1 and a["type"] == "schema":
            # A single SQL definition keeps its human file name; sheet retains its SQL identifier.
            a["name"] = Path(name).stem
        if receipt:
            a["receipt"] = receipt
        a["fingerprint"] = digest(
            [
                a["type"],
                a.get("headers"),
                a.get("rows"),
                a.get("lines"),
                a.get("cols"),
                a.get("anchors"),
                a.get("unresolved"),
            ]
        )
    return items


def _separator(text, ext):
    """Inspect complete quoted records. Validate the full table in delimited()."""
    sample = text[:65536]
    preferred = SEPARATORS.get(ext)
    possible = []
    for sep in dict.fromkeys((preferred, "\t", "|", ";", ",")):
        if not sep or sep not in sample:
            continue
        reader = csv.reader(io.StringIO(sample, newline=""), delimiter=sep, strict=True)
        try:
            first = next(reader, [])
            if len(first) < 2:
                continue
            possible.append(sep)
            second = next((row for row in reader if row), [])
            if len(second) == len(first):
                return sep
        except csv.Error:
            continue
    if preferred:
        # A malformed delimited file should report its first invalid row. Do
        # not silently downgrade a malformed table to a single text column.
        return possible[0] if possible else preferred
    return None


def _json_table(host, base, text):
    """Flat JSON records with the standard intake budget, plus original source positions."""

    def unique(pairs):
        row = dict(pairs)
        if len(row) != len(pairs):
            stop("JSON 记录包含重名字段，请核对原文件。")
        return row

    try:
        records = json.loads(text, object_pairs_hook=unique)
    except json.JSONDecodeError:
        records, anchors = [], []
        for n, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                records.append(json.loads(line, object_pairs_hook=unique))
            except json.JSONDecodeError:
                stop(f"JSON 结构不完整，请核对第 {n} 行附近的内容。")
            anchors.append(str(n))
            size(len(records), 1)
    else:
        if isinstance(records, dict):
            records, anchors = [records], ["1"]
        elif isinstance(records, list):
            size(len(records), 1)
            anchors = [f"/{i}" for i in range(len(records))]
        else:
            stop("未找到可用于分析的 JSON 记录。")
    fields = {}
    for record in records:
        if (
            not isinstance(record, dict)
            or not record
            or any(isinstance(v, (list, dict)) for v in record.values())
        ):
            stop("JSON 不是扁平的对象记录，请指定希望提取的字段。")
        fields.update(record)
        try:
            _shape(len(records), len(fields))
        except InputError as exc:
            stop(str(exc), 413)
    fields = list(fields)
    rows = [[row.get(k) for k in fields] for row in records]
    return table(host, base, fields, rows, anchors)


def _is_sql(text, ext):
    # Skip leading SQL comments. A filename by itself does not imply a script,
    # nor does a header like "Update Time" or a sentence like "Use this file".
    leading = re.compile(r"\s+|;|--[^\n]*|/\*.*?\*/", re.DOTALL)
    at = 0
    while token := leading.match(text, at):
        at = token.end()
    prefix = text[at : at + 2048]
    if ext == ".sql" and re.match(
        r"(?i)(?:create|drop|alter|select|update|insert|delete|with|replace|use|set|copy|"
        r"truncate|grant|revoke|pragma|begin|start|attach|merge|execute|declare|call)"
        r"(?=\s|/\*|\(|\*|;)",
        prefix,
    ):
        return True
    return bool(
        re.match(
            r"(?is)(?:(?:create|drop|alter)\s+(?:(?:temporary|temp|unique)\s+)?"
            r"(?:table|view|schema|index|database|function|procedure|trigger)\b"
            r"|select\b(?:\s*[*:('\"\d]|[^;]*\bfrom\b|[^\n;]*;)"
            r"|(?:insert|replace|merge)\s+into\b|delete\s+from\b|update\s+\S+\s+set\b"
            r"|with\s+\S+\s+as\s*\(|truncate\s+table\b|begin\s*(?:transaction\b|;))",
            prefix,
        )
    )


def _text_items(host, base, ext, text):
    stripped = text.lstrip()
    if _is_sql(stripped, ext):
        try:
            return schemas(text)
        except Problem as exc:
            if exc.status == 413:
                raise
            stop(str(exc), 403)
    if (stripped.startswith(("{", "[")) and ext in {".json", ".jsonl", ".ndjson"}) or re.match(
        r'^(?:\{\s*["}]|\[\s*[\[{"\]])', stripped
    ):
        return [_json_table(host, base, text)]
    sep = _separator(text, ext)
    if ext in {".markdown", ".md"} and sep == "|":
        sep = None
    if sep:
        return [delimited(host, base, text, sep)]
    if ext in {".json", ".jsonl", ".ndjson"}:
        stop("未找到 JSON 对象、对象数组或每行一个对象的记录。")
    if ext in {".xlsx", ".xlsm", ".docx", ".pdf"}:
        stop("文件内容与标称格式不符，无法确认文档结构。请检查是否下载完整。")
    item = document(base, text)
    if ext not in DOCUMENTS:
        item["plainFallback"] = True
        item["warnings"] = ["已按纯文本读取，未识别出表格结构。"]
    return [item]


def _extracted(base, result):
    lines, anchors, warnings = result
    text = "\n".join(lines)
    if NON_TEXT.search(text):
        stop("文档中存在无法识别的文字编码。")
    item = document(base, text, anchors)
    item["warnings"] = warnings
    return [item]


def parse(host, name, data, *, skipped=None, password=""):
    """Use the content first. A filename can hint at a format, never grant permission."""
    name = filename(name)
    if not data:
        stop("文件为空，请检查原文件。")
    if len(data) > MAX_BYTES:
        stop("文件超过 16 MB，请拆分后再试。", 413)
    base = Path(name).stem
    ext = Path(name).suffix.lower()
    try:
        if data.startswith(OLE_SIGNATURE) and ("EncryptedPackage".encode("utf-16-le") in data):
            data = readers.unlock_office(data, password)
            if not data.startswith(b"PK\x03\x04") or len(data) > MAX_BYTES:
                stop("解锁后未找到可读取的 Office 文档。", 403)
        if data.startswith((b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08")):
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                readers.check_office(archive)
                entries = set(archive.namelist())
                if "xl/workbook.xml" in entries:
                    items = workbook(host, data, skipped)
                elif "word/document.xml" in entries:
                    items = _extracted(base, readers.word(archive))
                else:
                    stop("已识别压缩包，未发现可直接读取的文档。可先解压并选取需要的文件。")
        elif data.startswith(OLE_SIGNATURE):
            items = binary_workbook(host, data, skipped)
        elif data[:64].removeprefix(codecs.BOM_UTF8).lstrip().startswith(b"%PDF-"):
            items = _extracted(base, readers.pdf(data, password))
        else:
            items = _text_items(host, base, ext, decode(data))
        return decorate(items, name, "upload")
    except Problem:
        raise
    except (DefusedXmlException, RecursionError):
        stop("文档含受限 XML 声明或嵌套过深，无法安全展开。", 403)
    except csv.Error as exc:
        if "field larger" in str(exc):
            stop("单元格超过 32,768 个字符，请拆分内容。", 413)
        stop("无法解析分隔文件，请核对引号和列数。")
    except (zipfile.BadZipFile, ParseError, ExpatError):
        stop("压缩包或文档结构损坏，请检查文件是否完整。")
    except (
        ValueError,
        OSError,
        RuntimeError,
        KeyError,
        TypeError,
        SyntaxError,
        OverflowError,
        IndexError,
        openpyxl.utils.exceptions.InvalidFileException,
    ):
        stop("无法读取该文件，请核对编码、格式和工作表内容。")
