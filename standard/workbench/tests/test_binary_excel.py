"""A real OLE/BIFF workbook follows the same local paths and grants as OOXML."""

import base64
import io
from datetime import datetime

import pytest
import xlwt
from test_api import accept, post, state

from workbench.server import adaptive, discovery, sources
from workbench.server.common import Problem


def legacy(*, heading=False):
    stream = io.BytesIO()
    book = xlwt.Workbook()
    sheet = book.add_sheet("库存")
    if heading:
        sheet.write_merge(0, 0, 0, 4, "导出日志")
    for col, name in enumerate(("编号", "数量", "入库时间", "核对", "公式")):
        sheet.write(1, col, name)
    sheet.write(2, 0, "007")
    sheet.write(2, 1, 3)
    sheet.write(2, 2, datetime(2026, 2, 1, 10, 30), xlwt.easyxf(num_format_str="YYYY-MM-DD HH:MM"))
    sheet.write(2, 3, True)
    sheet.write(2, 4, xlwt.Formula("B3+1"))
    sheet.write(4, 0, "009")
    sheet.write(4, 1, 4)
    hidden = book.add_sheet("内部")
    hidden.visibility = 1
    hidden.write(0, 0, "保密")
    hidden.write(1, 0, "不公开")
    book.add_sheet("空白")
    book.save(stream)
    return stream.getvalue()


@pytest.mark.parametrize("name", ["导出.xls", "记录", "fake.xlsx"])
def test_binary_workbook_is_local_without_any_model_sample(store, monkeypatch, name):
    monkeypatch.setattr(adaptive, "sample", lambda _: pytest.fail("should be read locally"))
    (item,), skipped, reader = adaptive.prepare(store, name, legacy())
    assert reader is None and not skipped
    assert item["file"] == name and item["sheet"] == "库存"
    assert item["rows"] == [
        ["007", "3", "2026-02-01T10:30:00", "True", ""],
        ["009", "4", "", "", ""],
    ]
    assert item["anchors"] == ["库存 · 3", "库存 · 5"]
    assert item["unresolved"] == ["公式"]
    assert "不公开" not in str(item)


def test_binary_sheet_title_skipped_without_losing_row_anchors(host):
    (item,) = sources.parse(host, "导出.xls", legacy(heading=True))
    assert item["headers"][0] == "编号" and item["anchors"][0] == "库存 · 3"


@pytest.mark.skipif(not discovery.VERSION, reason="FDE Harness unavailable")
def test_binary_sheet_only_granted_columns_persist(client):
    base = f"/api/{state(client)['id']}/"
    data = {"origin": "fde", "name": "库存.xls", "data": base64.b64encode(legacy()).decode()}
    result = post(client, base + "prepare", data)
    assert "007" not in str(result) and "不公开" not in str(result)
    ticket = result["items"][0]["ticket"]
    (preview,) = post(
        client, base + "grant-local", {"ticket": ticket, "fields": ["数量"], "purpose": "分析"}
    )
    assert preview["sample"] == [["3"], ["4"]]
    accept(client, base, preview)
    saved = state(client)
    assert "入库时间" not in str(saved) and "不公开" not in str(saved)


def test_binary_workbook_respects_limits_and_misnamed_text(host, monkeypatch):
    (table,) = sources.parse(host, "导出.xls", "产品,价格\nA,3".encode())
    assert table["rows"] == [["A", "3"]]
    monkeypatch.setattr(sources, "MAX_COLS", 3)
    with pytest.raises(Problem) as exc:
        sources.parse(host, "导出.xls", legacy())
    assert exc.value.status == 413


def test_legacy_duplicate_labels_preserve_all_columns_and_avoid_suffix_collisions(host):
    buffer = io.BytesIO()
    book = xlwt.Workbook()
    sheet = book.add_sheet("明细")
    sheet.write(0, 0, "本月汇总")
    for j, name in enumerate(("数量", "价格", "数量", "数量 (2)")):
        sheet.write(1, j, name)
        sheet.write(2, j, j + 1)
    book.save(buffer)
    (item,) = sources.parse(host, "表", buffer.getvalue())
    assert item["headers"] == ["数量", "价格", "数量 (3)", "数量 (2)"]
    assert item["rows"] == [["1", "2", "3", "4"]]
    assert any("重名" in note for note in item["warnings"])
