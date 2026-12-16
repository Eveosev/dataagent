"""Disk-backed XLSX snapshots. Only one batch and the requested columns need to be in memory."""

import json
import sqlite3
from contextlib import closing, contextmanager
from functools import lru_cache

from defusedxml.ElementTree import iterparse
from openpyxl.cell.text import Text
from openpyxl.reader.excel import ExcelReader
from openpyxl.worksheet._reader import FORMULA_TAG, WorkSheetParser
from openpyxl.xml.constants import SHARED_STRINGS, SHEET_MAIN_NS


class _SharedStrings:
    """openpyxl's read-only worksheets still index the entire string table by ID."""

    def __init__(self, db, stream):
        def entries():
            events = iterparse(stream, events=("start", "end"))
            _, root = next(events)
            for event, element in events:
                if event == "end" and element.tag == f"{{{SHEET_MAIN_NS}}}si":
                    # Preserve rich text runs and Excel's underscore escape.
                    yield Text.from_tree(element).content.replace("x005F_", "")
                    root.clear()

        db.execute("CREATE TABLE strings (id INTEGER PRIMARY KEY, value TEXT)")
        db.executemany("INSERT INTO strings VALUES(?,?)", enumerate(entries()))

        @lru_cache(maxsize=128)
        def lookup(index):
            row = db.execute("SELECT value FROM strings WHERE id=?", (index,)).fetchone()
            if not row:
                raise ValueError("Invalid shared string index")
            return row[0]

        self.lookup = lookup

    def __getitem__(self, index):
        return self.lookup(index)


class _WorkbookReader(ExcelReader):
    def read_strings(self):
        part = self.package.find(SHARED_STRINGS)
        if part is not None:
            with self.archive.open(part.PartName.lstrip("/")) as stream:
                self.shared_strings = _SharedStrings(self.string_db, stream)


@contextmanager
def open_sheet_book(stream):
    reader = _WorkbookReader(stream, read_only=True, keep_links=False, data_only=True)
    with closing(reader.archive), closing(sqlite3.connect("")) as db:
        reader.string_db = db
        reader.read()
        yield reader.wb


class _CellReader(WorkSheetParser):
    """Distinguish a missing cached result from a blank without reading formula text."""

    def parse_cell(self, element):
        cell = super().parse_cell(element)
        cell["formula"] = element.find(FORMULA_TAG) is not None
        return cell


@contextmanager
def sheet_cells(sheet):
    # Use the same sparse iterator as openpyxl's ReadOnlyWorksheet. Ignore stale
    # dimension metadata and avoid constructing the empty space between cells.
    with sheet._get_source() as stream:
        yield _CellReader(
            stream,
            sheet._shared_strings,
            data_only=True,
            epoch=sheet.parent.epoch,
            date_formats=sheet.parent._date_formats,
            timedelta_formats=sheet.parent._timedelta_formats,
        )


def value_batches(values):
    """Stay below the profile/validate plugin's item and encoded RPC limits."""
    batch = []
    size = 0
    for value in values:
        # Six bytes per character also covers JSON control escapes. Non-strings
        # here are scalars (finite floats or null).
        cost = 6 * len(value) + 3 if isinstance(value, str) else 32
        if batch and (len(batch) >= 10_000 or size + cost > 980_000):
            yield batch
            batch = []
            size = 0
        batch.append(value)
        size += cost
    if batch:
        yield batch


def _frequencies(db, key, columns):
    """Recount by final type across batches, including values common to several batches."""
    numeric = [str(i) for i, c in enumerate(columns) if c["kind"] == "number"]
    dates = [str(i) for i, c in enumerate(columns) if c["kind"] == "date"]
    # Only locally generated integer ordinals enter SQL. Cell contents stay bound.
    sql = f"""
        SELECT j.key AS col,
               CASE WHEN j.key IN ({",".join(numeric) or "-1"}) THEN CAST(j.value AS REAL)
                    WHEN j.key IN ({",".join(dates) or "-1"}) THEN trim(j.value)
                    ELSE j.value END AS val,
               count(*) AS n, min(r.idx) AS first_idx
        FROM xlsx_rows r, json_each(r.cells) j
        WHERE r.source=? AND j.value IS NOT NULL
        GROUP BY col,val ORDER BY col,n DESC,first_idx
    """
    for i, value, count, _ in db.execute(sql, (key,)):
        column = columns[i]
        column["distinct"] += 1
        if len(column["examples"]) < 5:
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            column["examples"].append({"value": str(value)[:100], "count": count})


def write_sheet(db, host, key, fields, rows):
    """Keep raw scalar strings until the entire column's type is known."""
    db.execute("""
        CREATE TABLE IF NOT EXISTS xlsx_rows(
          source TEXT NOT NULL, idx INTEGER NOT NULL, sheet_row INTEGER NOT NULL,
          cells TEXT NOT NULL, PRIMARY KEY(source,idx),
          FOREIGN KEY(source) REFERENCES sources(id) DEFERRABLE INITIALLY DEFERRED
        ) WITHOUT ROWID
    """)
    columns = [
        {
            "name": name,
            "kind": None,
            "rows": 0,
            "missing": 0,
            "min": None,
            "max": None,
            "distinct": 0,
            "examples": [],
        }
        for name in fields
    ]
    buffer = []
    size = 0
    single = True

    def flush():
        nonlocal single
        for column, values in zip(columns, zip(*buffer)):
            for part in value_batches(values):
                stats = host.call("data_profile", values=part)
                if column["rows"]:
                    single = False
                else:
                    column.update(distinct=stats["distinct"], examples=stats["examples"])
                column["rows"] += stats["rows"]
                column["missing"] += stats["missing"]
                if stats["missing"] == stats["rows"]:
                    continue
                if column["kind"] is None:
                    column.update(kind=stats["kind"], min=stats["min"], max=stats["max"])
                elif column["kind"] != stats["kind"]:
                    column.update(kind="text", min=None, max=None)
                elif stats["kind"] != "text":
                    column["min"] = min(column["min"], stats["min"])
                    column["max"] = max(column["max"], stats["max"])
        buffer.clear()

    for idx, (row_number, values) in enumerate(rows):
        text = json.dumps(values, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        db.execute("INSERT INTO xlsx_rows VALUES(?,?,?,?)", (key, idx, row_number, text))
        buffer.append(values)
        size += len(text)
        # These are flush thresholds, never import limits.
        if len(buffer) >= 10_000 or len(buffer) * len(fields) >= 120_000 or size >= 4_000_000:
            flush()
            size = 0
    if buffer:
        flush()
    for column in columns:
        if not column["kind"]:
            column["kind"] = "text"
        if not single:
            column.update(distinct=0, examples=[])
    if not single:
        _frequencies(db, key, columns)
    return columns


class SheetRows:
    """Reopen a committed sheet on demand, without deserializing the whole workbook."""

    def __init__(self, path, key, columns, location):
        self.path = path
        self.key = key
        self.columns = columns
        self.location = location

    def connect(self):
        return sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)

    def _values(self, text):
        values = json.loads(text)
        for i, col in enumerate(self.columns):
            if values[i] is not None:
                if col["kind"] == "number":
                    values[i] = float(values[i])
                elif col["kind"] == "date":
                    values[i] = values[i].strip()
        return values

    def _anchor(self, row):
        return {
            "field": self.columns[0]["name"],
            "selector": {
                "kind": "excel_cell",
                "sheet": self.location["sheet"],
                "range": f"{self.location['column']}{row}",
            },
        }

    def __iter__(self):
        with closing(self.connect()) as db:
            for (text,) in db.execute(
                "SELECT cells FROM xlsx_rows WHERE source=? ORDER BY idx", (self.key,)
            ):
                yield self._values(text)

    def evidence(self, db, indices):
        result = []
        for idx in indices:
            row, text = db.execute(
                "SELECT sheet_row,cells FROM xlsx_rows WHERE source=? AND idx=?", (self.key, idx)
            ).fetchone()
            result.append({"index": idx, "values": self._values(text), "anchor": self._anchor(row)})
        return result

    def materialize(self, db):
        # Standalone ingest() also supports callers without a persistent workspace.
        records, anchors = [], []
        for row, text in db.execute(
            "SELECT sheet_row,cells FROM xlsx_rows WHERE source=? ORDER BY idx", (self.key,)
        ):
            records.append(self._values(text))
            anchors.append(self._anchor(row))
        return {"records": records, "anchors": anchors}

    def prepare(self, db, names):
        """Expose a read-only projection to the existing typed plan compiler."""
        fields = ["idx + 1 AS rowid"]
        for i, column in enumerate(self.columns):
            if column["name"] not in names:
                continue
            value = f"json_extract(cells, '$[{i}]')"
            if column["kind"] == "number":
                value = f"CAST({value} AS REAL)"
            elif column["kind"] == "date":
                value = f"trim({value})"
            name = column["name"].replace('"', '""')
            fields.append(f'{value} AS "{name}"')
        # SQLite views cannot bind parameters. Quote the generated snapshot ID via SQLite.
        ref = db.execute("SELECT quote(?)", (self.key,)).fetchone()[0]
        db.execute(
            f"CREATE TEMP VIEW data AS SELECT {','.join(fields)} FROM main.xlsx_rows WHERE source={ref}"
        )
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA query_only=ON")
