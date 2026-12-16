"""Observe an XLSX once, then explore and materialize independently verifiable ranges."""

import json
import math
import re
import sqlite3
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, time, timedelta
from decimal import Decimal
from hashlib import file_digest, sha256
from io import BytesIO
from itertools import islice
from typing import Literal

from dataagent_data.adapters.parsers.excel import infer_scalar_type
from dataagent_data.preparation.structure import recover_header_block
from openpyxl.utils import get_column_letter, range_boundaries
from pydantic import Field

from .analysis import Input
from .sheet_store import open_sheet_book, sheet_cells, write_sheet


class Region(Input):
    sheet: int = Field(ge=1)
    range: str = Field(pattern=r"^[A-Za-z]{1,3}[1-9]\d{0,6}:[A-Za-z]{1,3}[1-9]\d{0,6}$")
    header_rows: int = Field(default=1, ge=0)
    role: Literal["detail", "summary", "lookup", "notes", "unknown"] = "unknown"
    reason: str = Field(default="", max_length=300)
    include: bool = True


@dataclass(frozen=True)
class Box:
    left: int
    top: int
    right: int
    bottom: int

    @classmethod
    def parse(cls, value):
        box = cls(*range_boundaries(value))
        if not (1 <= box.left <= box.right <= 16384 and 1 <= box.top <= box.bottom <= 1048576):
            raise ValueError("请按左上角到右下角填写 Excel 区域")
        return box

    def __str__(self):
        return (
            f"{get_column_letter(self.left)}{self.top}:{get_column_letter(self.right)}{self.bottom}"
        )

    def contains(self, other):
        return (
            self.left <= other.left <= other.right <= self.right
            and self.top <= other.top <= other.bottom <= self.bottom
        )

    def overlaps(self, other):
        return (
            self.left <= other.right
            and other.left <= self.right
            and self.top <= other.bottom
            and other.top <= self.bottom
        )


@dataclass
class Sheet:
    sheet: int
    title: str
    state: str
    rows: int = 0
    bounds: Box | None = None
    merged: list[str] = field(default_factory=list)
    cached: int = 0
    missing: int = 0

    def describe(self):
        return {
            "sheet": self.sheet,
            "title": self.title,
            "state": self.state,
            "rows": self.rows,
            "range": str(self.bounds) if self.bounds else None,
            "cached": self.cached,
            "missing": self.missing,
        }


def _value(value):
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, timedelta):
        return value.total_seconds()
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return value if value.strip() else None
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            raise ValueError("无效的数值")
        # Preserve what Excel actually saved, without a round trip through JS Number.
        if abs(value) > 2**53 - 1:
            return str(value)
    return value


def _field_names(fields):
    """Retain the column order even for blank, duplicate, long or reserved labels."""
    seen = {"rowid", "oid", "_rowid_"}
    for index, label in enumerate(fields, 1):
        root = re.sub(r"[\x00-\x1f]+", " ", label).strip()[:120] or f"列{index}"
        name = root
        number = 1
        while name.casefold() in seen:
            number += 1
            suffix = f"_{number}"
            name = root[: 120 - len(suffix)] + suffix
        seen.add(name.casefold())
        yield name


def _pack(row):
    return json.dumps(row, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


class Workbook:
    """The scratch database is anonymous and closed on cancel, import, expiry or shutdown."""

    def __init__(self, name, data):
        self.name = name
        self.sheets = {}
        self.db = sqlite3.connect("", check_same_thread=False)
        try:
            self._read(data)
        except Exception:
            self.close()
            raise

    def close(self):
        self.db.close()

    def _read(self, data):
        stream = BytesIO(data) if isinstance(data, (bytes, bytearray)) else data
        if not stream.seek(0, 2):
            raise ValueError("工作簿为空，请选择包含数据的 Excel 文件")
        stream.seek(0)
        self.digest = file_digest(stream, "sha256").hexdigest()
        stream.seek(0)
        self.db.execute("""CREATE TABLE cells(
          tab INTEGER, n INTEGER, first INTEGER, last INTEGER, vals TEXT,
          cached TEXT, missing TEXT, PRIMARY KEY(tab,n)) WITHOUT ROWID""")
        try:
            with open_sheet_book(stream) as book:
                for i, ws in enumerate(book.worksheets, 1):
                    info = self.sheets[i] = Sheet(i, ws.title, "hidden")
                    if ws.sheet_state == "visible":
                        self._stage(ws, info)
            self.db.commit()
        except sqlite3.Error as exc:
            raise ValueError("无法暂存 Excel 数据，请检查本机可用磁盘空间") from exc
        except Exception as exc:
            raise ValueError("无法读取 Excel 工作簿，请检查文件格式、加密状态和完整性") from exc
        if not any(s.rows for s in self.sheets.values()):
            raise ValueError("工作簿的可见工作表中没有可读取的内容")

    def _stage(self, ws, info):
        left, top, right, bottom = 16384, 1048576, 0, 0
        with sheet_cells(ws) as reader:
            for n, cells in reader.parse():
                if not 1 <= n <= 1048576:
                    raise ValueError("无效的 Excel 行号")
                values, cached, missing = {}, [], []
                for cell in cells:
                    col = cell["column"]
                    if not 1 <= col <= 16384 or cell["row"] != n or col in values:
                        raise ValueError("无效的 Excel 坐标")
                    error = cell["data_type"] == "e"
                    value = None if error else _value(cell["value"])
                    if error or cell["formula"]:
                        (missing if value is None else cached).append(col)
                    elif value is None:
                        continue
                    values[col] = value
                if not values:
                    continue
                a, b = min(values), max(values)
                left, top, right, bottom = min(left, a), min(top, n), max(right, b), max(bottom, n)
                info.rows += 1
                info.cached += len(cached)
                info.missing += len(missing)
                row = [values.get(col) for col in range(a, b + 1)]
                self.db.execute(
                    "INSERT INTO cells VALUES(?,?,?,?,?,?,?)",
                    (
                        info.sheet,
                        n,
                        a,
                        b,
                        _pack(row),
                        _pack(cached) if cached else None,
                        _pack(missing) if missing else None,
                    ),
                )
            if reader.merged_cells:
                info.merged = [str(area.ref) for area in reader.merged_cells.mergeCell]
        info.state = "ready" if info.rows > 1 else ("short" if info.rows else "empty")
        if info.rows:
            info.bounds = Box(left, top, right, bottom)

    def check(self, region):
        sheet = self.sheets.get(region.sheet)
        box = Box.parse(region.range)
        if not sheet or not sheet.bounds or not sheet.bounds.contains(box):
            raise ValueError("区域超出了可见数据范围，请检查工作表和单元格坐标")
        if box.top + region.header_rows > box.bottom:
            raise ValueError("表头之后需要有数据行。没有表头时可填 0")
        return box

    def rows(self, tab, box, *, start=None, reverse=False):
        order = "DESC" if reverse else "ASC"
        cursor = self.db.execute(
            f"""SELECT n,first,last,vals,cached,missing FROM cells
            WHERE tab=? AND n BETWEEN ? AND ? AND first<=? AND last>=? ORDER BY n {order}""",
            (tab, start or box.top, box.bottom, box.right, box.left),
        )
        for n, first, last, vals, cached, missing in cursor:
            values = json.loads(vals)
            if first != box.left or last != box.right:
                values = (
                    [None] * max(0, first - box.left)
                    + values[max(0, box.left - first) : box.right - first + 1]
                    + [None] * max(0, box.right - last)
                )
            missing_cols = (
                [i for i in json.loads(missing) if box.left <= i <= box.right] if missing else []
            )
            if not missing_cols and not any(v is not None for v in values):
                continue
            cache_count = (
                sum(box.left <= i <= box.right for i in json.loads(cached)) if cached else 0
            )
            yield n, values, cache_count, missing_cols

    def local_regions(self):
        candidates = [self._infer(s) for s in self.sheets.values() if s.bounds]

        def rank(region):
            sheet = self.sheets[region.sheet]
            box = self.check(region)
            return (not region.include, box.left == box.right, -sheet.rows)

        candidates.sort(key=rank)
        if not candidates[0].include:
            candidates[0].include = True
        return candidates

    def _infer(self, sheet):
        box = sheet.bounds
        if sheet.rows == 1:
            return Region(
                sheet=sheet.sheet,
                range=str(box),
                header_rows=0,
                include=False,
                reason="只有一行内容，默认留作说明。可按无表头数据导入。",
            )
        # A conservative starting proposal. The user or the model can inspect
        # any other part of the real extent, including the skipped title rows.
        # Keep at most the candidate and a small suffix, even on very wide sheets.
        first = islice(self.rows(sheet.sheet, box), min(32, sheet.rows - 1))
        index = 0
        for j, (n, values, _, _) in enumerate(first):
            if sum(v is not None for v in values) > 1:
                index = j
                break
            if any(isinstance(v, (int, float)) for v in values):
                break
        if index:
            left, right = self.db.execute(
                "SELECT min(first),max(last) FROM cells WHERE tab=? AND n>=?", (sheet.sheet, n)
            ).fetchone()
            box = Box(left, n, right, box.bottom)
        data = list(islice(self.rows(sheet.sheet, box), 4))
        grid = [r[1] for r in data]
        if all(
            infer_scalar_type(v) in ("number", "date", "boolean") for v in grid[0] if v is not None
        ):
            headers = 0
        else:
            headers = recover_header_block(grid).header_rows
            if data[headers][0] != box.top + headers:
                headers = 1
        return Region(
            sheet=sheet.sheet,
            range=str(box),
            header_rows=headers,
            reason="按首行数据保留，自动生成列名。"
            if not headers
            else f"从第 {box.top} 行读取表头，保留后续非空行。",
        )

    def fields(self, region):
        box = self.check(region)
        if not region.header_rows:
            return ["列" + get_column_letter(i) for i in range(box.left, box.right + 1)]
        blank = [None] * (box.right - box.left + 1)
        head = Box(box.left, box.top, box.right, box.top + region.header_rows - 1)
        # Very deep headers can span nearly the whole sheet. Fold those labels
        # incrementally, keeping the same field-name budget as the query planner.
        if region.header_rows * len(blank) > 120_000:
            names = [""] * len(blank)
            for _, values, _, _ in self.rows(region.sheet, head):
                for i, value in enumerate(values):
                    if value is None or len(names[i]) >= 120:
                        continue
                    part = str(value).strip()
                    if part and names[i].rsplit(" / ", 1)[-1] != part:
                        names[i] = (names[i] + " / " + part if names[i] else part)[:120]
            if not any(names):
                raise ValueError("所选表头为空，请调整数据区域或改为无表头")
            return list(_field_names(names))
        header = {n: values for n, values, _, _ in self.rows(region.sheet, head)}
        if not header:
            raise ValueError("所选表头为空，请调整数据区域或改为无表头")
        grid = [header.get(n, blank) for n in range(head.top, head.bottom + 1)]
        layout = recover_header_block(
            [*grid, blank],
            header_rows=region.header_rows,
            merged_ranges=self.sheets[region.sheet].merged,
            origin_row=box.top,
            origin_col=box.left,
        )
        return list(_field_names(layout.columns))

    def preview(self, region):
        box = self.check(region)
        fields = self.fields(region)
        start = box.top + region.header_rows
        sheet = self.sheets[region.sheet]

        def example(n, values):
            return {
                "row": n,
                "values": [str(v)[:100] if v is not None else None for v in values[:12]],
            }

        sample = []
        rows = 0
        tail = next(self.rows(region.sheet, box, start=start, reverse=True), None)
        if not tail:
            raise ValueError("所选区域没有可用的数据行，请调整表头或区域")
        last, final, _, _ = tail
        # Find a possible repeated total from the actual numbers, independent
        # of the language of the sheet. A match is evidence, never a deletion.
        sums = {i: 0 for i, v in enumerate(final) if isinstance(v, (int, float)) and v != 0}
        counts = Counter()
        previous = None
        for n, values, _, errors in self.rows(region.sheet, box, start=start):
            rows += 1
            if len(sample) < 4:
                sample.append(example(n, values))
            if n == last:
                break
            previous = n
            for col in errors:
                sums.pop(col - box.left, None)
            for i in tuple(sums):
                value = values[i]
                if value is None:
                    continue
                if not isinstance(value, (int, float)):
                    del sums[i]
                    continue
                sums[i] += value if isinstance(value, int) else Decimal(str(value))
                counts[i] += 1
        matching = [
            fields[i]
            for i, total in sums.items()
            if counts[i] >= 2 and total == Decimal(str(final[i]))
        ]
        possible_total = None
        if matching:
            possible_total = {
                "row": last,
                "fields": matching,
                "without": str(Box(box.left, box.top, box.right, previous)),
            }
        if rows > len(sample):
            sample.append(example(last, final))
        after = []
        if box.bottom < sheet.bounds.bottom:
            outside = Box(box.left, box.bottom + 1, box.right, sheet.bounds.bottom)
            for n, values, _, _ in islice(self.rows(region.sheet, outside), 2):
                after.append(example(n, values))
        return {
            **region.model_dump(),
            "fields": fields,
            "rows": rows,
            "sample": sample,
            "after": after,
            "possible_total": possible_total,
        }

    def snapshot(self, db, host, key, region, *, label=None):
        box = self.check(region)
        sheet = self.sheets[region.sheet]
        fields = self.fields(region)
        cached = 0
        missing = Counter()

        def records():
            nonlocal cached
            for n, values, count, bad in self.rows(
                region.sheet, box, start=box.top + region.header_rows
            ):
                cached += count
                missing.update(fields[col - box.left] for col in bad)
                yield n, [str(v) if v is not None else None for v in values]

        columns = write_sheet(db, host, key, fields, records())
        if not columns[0]["rows"]:
            raise ValueError("区域没有可导入的记录")
        shape = [(c["name"], c["kind"]) for c in columns]
        warnings = []
        if cached:
            warnings.append(f"{cached} 个公式使用文件中保存的结果，未重新计算，可能已过期。")
        if missing:
            warnings.append(
                f"{missing.total()} 个公式缺少有效缓存或单元格报错，已标为空。涉及这些列的计算暂停。"
            )
        return {
            "id": key,
            "name": self.name,
            "kind": "xlsx",
            "table": label or sheet.title,
            "rows": columns[0]["rows"],
            "sha256": self.digest,
            "revision": "sha256:" + self.digest,
            "schema": sha256(json.dumps([None, shape], sort_keys=True).encode()).hexdigest(),
            "columns": columns,
            "warnings": warnings,
            "unresolved": dict(missing),
            "worksheet": sheet.title,
            "sheet_extent": str(sheet.bounds),
            "region": region.model_dump(),
            "_sheet": {"sheet": sheet.title, "column": get_column_letter(box.left)},
        }
