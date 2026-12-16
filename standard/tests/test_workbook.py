import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from io import BytesIO
from zipfile import ZipFile

import pytest
import test_api
from fastapi.testclient import TestClient
from openpyxl import Workbook
from test_api import TOKEN, URL, analyze
from workbook_fixture import write_large_book

from dataagent_standard.webapp import create_app

client = test_api.client


def book_bytes(rows, *, second_sheet=False):
    wb = Workbook(write_only=True)
    ws = wb.create_sheet("明细")
    for row in rows:
        ws.append(row)
    if second_sheet:
        wb.create_sheet("其他").append(["名称"])
    out = BytesIO()
    wb.save(out)
    return out.getvalue()


def test_large_excel_complete_snapshot_and_reopen(tmp_path):
    path = write_large_book(tmp_path / "年度.XLSX")
    with ZipFile(path) as book:
        assert book.getinfo("xl/worksheets/sheet1.xml").file_size > 24 * 1024**2
    home = tmp_path / "home"
    with TestClient(create_app(home, TOKEN, demo=False), base_url=URL) as c:
        assert c.post("/api/auth", json={"token": TOKEN}).is_success
        with path.open("rb") as stream:
            reply = c.post("/api/sources", params={"name": path.name}, content=stream)
        assert reply.is_success, reply.text[:200]
        meta = reply.json()
        assert meta["sha256"] == sha256(path.read_bytes()).hexdigest()
        assert meta["rows"] == 12000 and len(meta["columns"]) == 11
        assert meta["columns"][2]["distinct"] == 12000
        assert meta["columns"][4]["kind"] == "text"
        assert meta["columns"][4]["distinct"] == 2
        assert meta["columns"][0]["examples"][0] == {"value": "华南", "count": 6000}
        source = "/api/sources/" + meta["id"]
    with TestClient(create_app(home, TOKEN, demo=False), base_url=URL) as c:
        assert c.post("/api/auth", json={"token": TOKEN}).is_success
        context = c.get(source).json()
        assert len(context["sample"]) == 10 and context["sample"][0][4] == "1"
        path = analyze(c, source, {"op": "sum", "field": "金额", "group": "区域"})
        result = c.get(path).json()
        assert result["current"]["total"] == {"rows": 12000, "used": 12000, "value": 12006}
        assert result["current"]["check"]["ok"]
        assert [g["value"] for g in result["rows"]] == [6006, 6000]
        last = c.get(path + "/evidence?offset=11999").json()["records"][0]
        assert last["values"][4] == "001" and last["values"][1] == 7
        assert last["anchor"]["selector"] == {
            "kind": "excel_cell",
            "sheet": "订单",
            "range": "A12001",
        }
        path = analyze(c, source, {"op": "distinct", "field": "说明"})
        assert c.get(path).json()["current"]["check"]["expected"] == 12000
        path = analyze(c, source, {"op": "count", "group": "序号"})
        assert c.get(path + "/chart?kind=line").json()["omitted"] == 11880


def test_wide_sheet_and_real_excel_row_numbers(client):
    cols = [f"字段{i}" for i in range(300)]
    body = book_bytes([[], [None, *cols], [None, *range(300)], [], [None, *range(300)]])
    reply = client.post("/api/sources?name=wide.xlsx", content=body)
    assert reply.is_success, reply.text[:200]
    source = "/api/sources/" + reply.json()["id"]
    path = analyze(client, source, {"op": "sum", "field": "字段299"})
    assert client.get(path).json()["current"]["total"]["value"] == 598
    assert (
        client.get(path + "/evidence").json()["records"][1]["anchor"]["selector"]["range"] == "B5"
    )


def test_excel_stream_without_declared_size_and_mismatched_lengths(client):
    data = book_bytes([["金额"], [1], [9]])
    path = "/api/sources?name=chunks.xlsx"

    def parts():
        yield data[:117]
        yield data[117:]

    response = client.post(path, content=parts())
    assert response.is_success, response.text[:150]
    assert response.json()["rows"] == 2
    incomplete = client.post(path, content=data, headers={"Content-Length": str(len(data) + 45)})
    assert incomplete.status_code == 400
    assert len(client.get("/api/workspace").json()["sources"]) == 1
    assert client.post("/api/sources?name=chunks.csv", content=parts()).status_code == 413


def test_batch_stats_and_validation_use_entire_sheet(client):
    body = book_bytes(
        [["项目", "费用"], *([["同一项", 4]] * 10000), ["同一项", None], ["其他", 12]]
    )
    reply = client.post("/api/sources?name=metrics.xlsx", content=body)
    assert reply.is_success, reply.text[:200]
    meta = reply.json()
    assert meta["columns"][1]["missing"] == 1 and meta["columns"][1]["max"] == 12
    source = "/api/sources/" + meta["id"]
    for op, name, expected in (
        ("count", None, 10002),
        ("distinct", "项目", 2),
        ("avg", "费用", 40012 / 10001),
        ("sum", "费用", 40012),
        ("min", "费用", 4),
        ("max", "费用", 12),
    ):
        path = analyze(client, source, {"op": op, "field": name})
        current = client.get(path).json()["current"]
        assert current["check"]["ok"] and current["check"]["rows"] == 10002
        assert current["total"]["value"] == pytest.approx(expected)
    path = analyze(
        client,
        source,
        {"op": "sum", "field": "费用", "filters": [{"field": "项目", "value": "其他"}]},
    )
    assert client.get(path).json()["current"]["total"]["value"] == 12


def test_large_text_groups_keep_original_labels_and_counts(client):
    labels = [f"{i:03d}-" + "描述" * 3500 for i in range(81)]
    raw = book_bytes([["类别"], *[[label] for label in labels]])
    meta = client.post("/api/sources?name=long.xlsx", content=raw).json()
    path = analyze(
        client, "/api/sources/" + meta["id"], {"op": "count", "group": "类别", "chart": "table"}
    )
    result = client.get(path).json()
    assert result["current"]["total"]["value"] == 81
    assert [item["label"] for item in result["chart"]["points"]] == labels


def test_snapshot_refresh_preserves_original_result_and_legacy_snapshots(client):
    body = book_bytes([["区域", "金额"], ["华北", 2], ["华南", 7]])
    meta = client.post("/api/sources?name=origin.xlsx", content=body).json()
    original = "/api/sources/" + meta["id"]
    plan = {"op": "sum", "field": "金额"}
    before = analyze(client, original, plan)
    changed = book_bytes([["区域", "金额"], ["华北", 20], ["华南", 70]])
    updated = client.post(
        "/api/sources?name=new.xlsx&previous=" + meta["id"], content=changed
    ).json()
    assert updated["compatible"] is True and updated["revision"] != meta["revision"]
    after = analyze(client, "/api/sources/" + updated["id"], plan)
    assert client.get(after).json()["current"]["total"]["value"] == 90
    assert client.get(before).json()["current"]["total"]["value"] == 9
    assert client.get(before + "/evidence").json()["records"][0]["values"] == ["华北", 2]
    old_key = "c" * 32
    old = {
        "records": [["华北", 2], ["华南", 7]],
        "anchors": [
            {"selector": {"kind": "excel_cell", "sheet": "明细", "range": "A2"}},
            {"selector": {"kind": "excel_cell", "sheet": "明细", "range": "A3"}},
        ],
    }
    with closing(sqlite3.connect(client.app.state.library.path)) as db, db:
        db.execute(
            "INSERT INTO sources VALUES(?,?,?)",
            (old_key, json.dumps({**meta, "id": old_key, "fde": None}), json.dumps(old)),
        )
    assert client.get("/api/sources/" + old_key).json()["sample"] == old["records"]


def test_stale_sheet_dimensions_do_not_truncate_records(client):
    original = book_bytes([["金额"], [3], [8]])
    for extent in ("A1:A1", "A1:XFD1048576"):
        buffer = BytesIO()
        with ZipFile(BytesIO(original)) as src, ZipFile(buffer, "w") as dest:
            for name in src.namelist():
                data = src.read(name)
                if name.endswith("sheet1.xml"):
                    data = data.replace(
                        b"<sheetViews>", f'<dimension ref="{extent}"/><sheetViews>'.encode()
                    )
                dest.writestr(name, data)
        meta = client.post("/api/sources?name=stale.xlsx", content=buffer.getvalue()).json()
        assert meta["rows"] == 2 and len(meta["columns"]) == 1
        path = analyze(client, "/api/sources/" + meta["id"], {"op": "sum", "field": "金额"})
        assert client.get(path).json()["current"]["total"]["value"] == 11


def test_excel_shared_strings_are_resolved_by_index_and_invalid_references_fail(client):
    # Desktop Excel stores strings by reference, unlike openpyxl's inline strings.
    template = book_bytes([["地区", "值"], ["x", 3], ["y", 8], ["x", 7]])

    def shared(index):
        buffer = BytesIO()
        with ZipFile(BytesIO(template)) as src, ZipFile(buffer, "w") as dest:
            for name in src.namelist():
                data = src.read(name)
                if name == "[Content_Types].xml":
                    data = data.replace(
                        b"</Types>",
                        b'<Override PartName="/xl/sharedStrings.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"/></Types>',
                    )
                if name.endswith("sheet1.xml"):
                    for value, number in [("x", index), ("y", 1)]:
                        data = data.replace(
                            f't="inlineStr"><is><t>{value}</t></is>'.encode(),
                            f't="s"><v>{number}</v>'.encode(),
                        )
                dest.writestr(name, data)
            dest.writestr(
                "xl/sharedStrings.xml",
                '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="3" uniqueCount="2"><si><t>东区</t></si><si><r><t>西</t></r><r><t>区</t></r></si></sst>',
            )
        return buffer.getvalue()

    valid = client.post("/api/sources?name=shared.xlsx", content=shared(0))
    assert valid.is_success, valid.text[:160]
    assert client.get("/api/sources/" + valid.json()["id"]).json()["sample"] == [
        ["东区", 3],
        ["西区", 8],
        ["东区", 7],
    ]
    assert client.post("/api/sources?name=broken.xlsx", content=shared(-1)).status_code == 422
    assert len(client.get("/api/workspace").json()["sources"]) == 1


def test_invalid_excel_never_publishes_a_partial_snapshot(client):
    good = book_bytes([["值"], [1]])
    for body, hint in (
        (b"", "空"),
        (b"wrong type" * 900000, "工作簿"),
        (good[:-20], "工作簿"),
        (book_bytes([[]]), "工作簿"),
    ):
        reply = client.post("/api/sources?name=invalid.xlsx", content=body)
        assert reply.status_code == 422 and hint in reply.text, reply.text[:200]
        assert not client.get("/api/workspace").json()["sources"]
    assert client.post("/api/sources?name=valid.xlsx", content=good).is_success
    with closing(sqlite3.connect(client.app.state.library.path)) as db:
        assert db.execute("SELECT count(*) FROM xlsx_rows").fetchone() == (1,)


def test_late_missing_formula_and_short_sheet_do_not_reject_the_workbook(client):
    body = book_bytes([["值"], *([[1]] * 10001), ["=1+1"]], second_sheet=True)
    reply = client.post("/api/sources?name=late.xlsx", content=body)
    assert reply.is_success and reply.json()["rows"] == 10002
    assert "缓存" in str(reply.json()["warnings"])
    assert len(client.get("/api/workspace").json()["sources"]) == 1
