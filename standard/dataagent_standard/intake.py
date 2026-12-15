"""Bounded file observations via dataagent-data. Persist only the selected snapshot."""

import csv
import json
import math
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime
from hashlib import sha256
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from dataagent_contracts.intake import SourceSelection
from dataagent_data.adapters.parsers.delimited import detect_delimiter, detect_text
from dataagent_data.observation.database import probe_database
from dataagent_data.observation.files import probe_file
from defusedxml.ElementTree import iterparse

MAX_BYTES = 8 * 1024**2
MAX_ROWS, MAX_COLUMNS, MAX_CELLS = 10_000, 64, 120_000
SQLITE = {".db", ".sqlite", ".sqlite3"}
EXTENSIONS = SQLITE | {".csv", ".tsv", ".json", ".jsonl", ".xlsx"}


class InputError(ValueError):
    """An actionable, safe-to-display intake error."""


class SelectTable(InputError):
    def __init__(self, tables):
        super().__init__("请选择一张业务表")
        self.tables = tables


def _shape(rows, columns):
    if rows > MAX_ROWS or columns > MAX_COLUMNS or rows * columns > MAX_CELLS:
        raise InputError("请将数据缩小到 10,000 行、64 列和 120,000 个单元格以内")


def _header(fields):
    names = [f.strip().casefold() for f in fields]
    if not names or not all(names) or len(names) != len(set(names)):
        raise InputError("表头有空名称或重名列，请修正后再导入")
    if any(len(f) > 120 or any(ord(c) < 32 for c in f) for f in fields):
        raise InputError("表头不能含控制字符，字段名最多 120 个字符")
    if {"rowid", "oid", "_rowid_"} & set(names):
        raise InputError("请先重命名 rowid、_rowid_ 或 oid 保留列")


def _xlsx(data):
    # Reject sparse coordinate / zip expansion before the workbook reader materializes a grid.
    with ZipFile(BytesIO(data)) as archive:
        if (
            len(archive.infolist()) > 512
            or sum(i.file_size for i in archive.infolist()) > 24 * 1024**2
        ):
            raise InputError("工作簿解压后过大，请导出一张 CSV")
        sheets = [p for p in archive.namelist() if re.fullmatch(r"xl/worksheets/[^/]+\.xml", p)]
        if len(sheets) != 1:
            raise InputError("请仅保留一个包含业务数据的工作表，避免合并不同口径")
        rows = columns = 0
        with archive.open(sheets[0]) as source:
            for _, node in iterparse(source, events=("end",)):
                tag = node.tag.split("}")[-1]
                if tag in {"c", "dimension", "mergeCell"}:
                    ref = node.get("r", node.get("ref", "")).split(":")[-1]
                    if match := re.fullmatch(r"([A-Z]{1,3})(\d+)", ref):
                        col = 0
                        for c in match[1]:
                            col = col * 26 + ord(c) - 64
                        rows, columns = max(rows, int(match[2]) - 1), max(columns, col)
                        _shape(rows, columns)
                if tag == "f":
                    raise InputError("工作表含公式，请粘贴成值后重新导入，避免缓存值过期")
                node.clear()


def _json_records(data, ext):
    def unique(pairs):
        row = dict(pairs)
        if len(row) != len(pairs):
            raise InputError("JSON 记录包含重名字段")
        return row

    text = data.decode("utf-8-sig")
    records = (
        json.loads(text, object_pairs_hook=unique)
        if ext == ".json"
        else [
            json.loads(line, object_pairs_hook=unique) for line in text.splitlines() if line.strip()
        ]
    )
    if not isinstance(records, list):
        raise InputError("请上传 JSON 对象数组或每行一个对象的 JSONL")
    fields = set()
    for record in records:
        if (
            not isinstance(record, dict)
            or not record
            or any(isinstance(v, (list, dict)) for v in record.values())
        ):
            raise InputError("请提供字段值为标量的扁平 JSON 记录")
        fields.update(record)
        _shape(len(records), len(fields))
    _header(fields)


def _table(path, requested):
    with closing(sqlite3.connect(path.as_uri() + "?immutable=1&mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        names = [
            r[0]
            for r in db.execute(
                "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                "AND sql NOT LIKE 'CREATE VIRTUAL TABLE%' ORDER BY name LIMIT 101"
            )
        ]
        if not names or len(names) > 100:
            raise InputError("数据库需包含 1 至 100 张普通表，请导出需要的表再试")
        if not requested and len(names) > 1:
            raise SelectTable(names)
        table = requested or names[0]
        if table not in names:
            raise InputError("找不到指定的普通表")
        if any(row[6] != 0 for row in db.execute("SELECT * FROM pragma_table_xinfo(?)", (table,))):
            raise InputError("含生成列或隐藏列的表请先导出为 CSV")
        fields = [r[1] for r in db.execute("SELECT * FROM pragma_table_info(?)", (table,))]
        _header(fields)
        quoted = '"' + table.replace('"', '""') + '"'
        count = db.execute(f"SELECT count(*) FROM (SELECT 1 FROM {quoted} LIMIT 10001)").fetchone()[
            0
        ]
        _shape(count, len(fields))
        return table


def _preflight(data, name, ext):
    if ext in {".csv", ".tsv"}:
        text, _, _ = detect_text(data, None)
        rows = csv.reader(StringIO(text), delimiter=detect_delimiter(text, None, name), strict=True)
        fields = next(rows, [])
        _header(fields)
        for i, row in enumerate(rows, 1):
            _shape(i, len(fields))
            if len(row) != len(fields):
                raise InputError(f"第 {i + 1} 条记录与表头列数不一致，请修正后再试")
    if ext == ".xlsx":
        _xlsx(data)
    if ext in {".json", ".jsonl"}:
        _json_records(data, ext)


def _scalar(value):
    if value is None or isinstance(value, str) and not value.strip():
        return None
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        if not math.isfinite(value) or abs(value) > 2**53 - 1:
            raise InputError("数字超出安全精度，请把大整数 ID 转成字符串")
        return value
    if not isinstance(value, str) or "\0" in value or len(value) > 4096:
        raise InputError("存在二进制、嵌套或超出 4096 字符的单元格，请清洗后重试")
    return value


def _locator(observation, index, record):
    for field in record:
        anchors = observation.anchors.get(f"{index}.{field}", [])
        if anchors:
            obj = anchors[0].selector.model_dump(mode="json", exclude_none=True)
            return {"field": field, "selector": obj}
    return {"selector": {"kind": "snapshot", "index": index}}


def _read(name, data, table, source_id):
    ext = Path(name).suffix.lower()
    if ext not in EXTENSIONS or not data or len(data) > MAX_BYTES:
        raise InputError("请导入不超过 8 MiB 的 CSV、TSV、JSON、JSONL、XLSX 或 SQLite 文件")
    with TemporaryDirectory(prefix="dataagent-probe-") as temp:
        workspace = Path(temp).resolve()
        path = workspace / ("source" + ext)
        path.write_bytes(data)
        _preflight(data, name, ext)
        params = {"source_id": source_id, "locator_ref": path.name}
        if ext in SQLITE:
            table = _table(path, table)
            selection = SourceSelection(
                **params, kind="sqlite", requested_scope={"tables": [table]}
            )
            profile = probe_database(selection, None, workspace=workspace, budget_rows=MAX_ROWS)
        else:
            if table:
                raise InputError("只有 SQLite 数据源可以指定表")
            selection = SourceSelection(**params, kind="file")
            profile = probe_file(
                selection,
                None,
                workspace=workspace,
                budget_rows=MAX_ROWS,
                segment_rows=MAX_ROWS,
                segment_blocks=MAX_ROWS,
            )
        if (
            profile.coverage != "full"
            or profile.sampled
            or profile.metadata.get("quarantined_rows")
            or profile.gaps
        ):
            raise InputError("来源有未覆盖的行或解析异常，无法进行全量汇总，请检查格式和规模")
        if not profile.records:
            raise InputError("未读到数据行，请检查表头和内容")
        _shape(len(profile.records), len(profile.fields))
        _header(profile.fields)
        return profile, table


def ingest(host, name, data, source_id, table=None):
    if not name.strip() or len(name) > 180 or any(ord(c) < 32 or c in r"\/" for c in name):
        raise InputError("请使用不含路径的文件名")
    try:
        observation, table = _read(name, data, table, source_id)
    except InputError:
        raise
    except Exception as exc:
        raise InputError("无法读取此文件，请检查编码、表头、加密状态和文件格式") from exc
    rows = [[_scalar(r.get(f)) for f in observation.fields] for r in observation.records]
    columns = []
    for j, field in enumerate(observation.fields):
        values = [r[j] for r in rows]
        info = host.call("data_profile", values=values)
        label = field
        if observation.kind in {"json", "jsonl"}:
            label = field.removeprefix("/").replace("~1", "/").replace("~0", "~")
        columns.append(dict(name=label, **info))
        for r, v in zip(rows, values):
            if v is not None:
                if info["kind"] == "number":
                    r[j] = float(v)
                elif info["kind"] == "date":
                    r[j] = str(v).strip()
                else:
                    r[j] = str(v)
    _header([c["name"] for c in columns])
    shape = [(c["name"], c["kind"]) for c in columns]
    return {
        "id": source_id,
        "name": name,
        "table": table,
        "kind": observation.kind,
        "rows": len(rows),
        "revision": observation.source_revision,
        "sha256": sha256(data).hexdigest(),
        "schema": sha256(json.dumps([table, shape], sort_keys=True).encode()).hexdigest(),
        "columns": columns,
        "warnings": [i.get("code", "") for i in observation.issues],
        "records": rows,
        "anchors": [_locator(observation, i, r) for i, r in enumerate(observation.records)],
    }
