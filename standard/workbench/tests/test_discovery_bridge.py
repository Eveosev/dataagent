"""Local FDE grants only include the chosen, normalized selection."""

import hashlib
import io
import json

import pytest
from openpyxl import Workbook

from workbench.server import discovery, sources
from workbench.server.common import Problem

pytestmark = pytest.mark.skipif(not discovery.VERSION, reason="FDE Harness unavailable")


def test_arbitrary_table_grant_only_writes_selected_data(host, monkeypatch):
    original = sources.table(
        host,
        "重构表",
        ["公开", "拒绝", "/字段~名"],
        [["A", "HIDDEN", '1,"x"'], ["B", "HIDDEN", "x\ny"]],
        ["42", "44"],
        warnings=["拒绝字段 HIDDEN"],
    )
    original["reader"] = {
        "kind": "ai",
        "model": "sandbox",
        "attempts": 2,
        "codeHash": "a" * 64,
        "sample": "HIDDEN",
    }
    sources.decorate([original], "遥测流.unknown", "upload")
    grants = []
    real_change = discovery.change

    def grant(root, action, rule):
        grants.append((root, (root / rule["path"]).read_bytes()))
        return real_change(root, action, rule)

    monkeypatch.setattr(discovery, "change", grant)
    projected = discovery.project_local(host, original, ["/字段~名", "公开"], "测试本地授权")
    assert projected["type"] == "table" and projected["origin"] == "fde"
    assert projected["file"] == "遥测流.unknown" and projected["name"] == "重构表"
    assert projected["headers"] == ["/字段~名", "公开"]
    assert projected["anchors"] == ["42", "44"]
    assert projected["rows"] == [['1,"x"', "A"], ["x\ny", "B"]]
    assert projected["reader"]["codeHash"] == "a" * 64
    assert projected["reader"]["kind"] == "ai"
    assert "核对" in projected["warnings"][0]
    assert projected["fingerprint"] != original["fingerprint"]
    assert projected["receipt"]["fields"] == ["/字段~名", "公开"]
    assert projected["receipt"]["normalized"]
    assert projected["receipt"]["selectedPath"] == "input/遥测流.unknown"
    assert projected["receipt"]["digest"] == hashlib.sha256(grants[0][1]).hexdigest()
    assert not grants[0][0].exists()
    for text in (grants[0][1].decode(), json.dumps(projected, ensure_ascii=False)):
        assert "HIDDEN" not in text and "拒绝" not in text


def test_xlsx_sheet_and_unresolved_columns_survive_scoped_projection(host):
    book = Workbook()
    for i, sheet in enumerate([book.active, book.create_sheet("乙")]):
        sheet.append(["分组", "数", "保密"])
        sheet.append([f"组{i}", "=1+2", "=HIDDEN()"])
    target = io.BytesIO()
    book.save(target)
    assets = sources.parse(host, "样本.xlsx", target.getvalue())
    result = discovery.project_local(host, assets[1], ["分组", "数"], "授权一张表")
    assert result["file"] == "样本.xlsx" and result["sheet"] == result["name"] == "乙"
    assert result["rows"] == [["组1", ""]] and result["anchors"] == ["乙 · 2"]
    assert result["unresolved"] == ["数"] and result["warnings"]
    assert "保密" not in str(result) and "HIDDEN" not in str(result)
    assert "组0" not in str(result)


def test_document_and_schema_receipts_only_cover_normalized_material(host, monkeypatch):
    lines = ["导读", "", "A" * 2300, "", "结尾", ""]
    original = sources.document(
        "说明", "\n".join(lines) + "\n", [f"p{i}" for i in range(len(lines))]
    )
    original["warnings"] = ["第 2 页没有可提取文字。"]
    sources.decorate([original], "说明.pdf", "upload")
    result = discovery.project_local(host, original, [], "阅读正文")
    assert result["lines"] == lines and result["anchors"] == original["anchors"]
    assert result["warnings"] == original["warnings"]
    assert result["receipt"]["format"] == "text"
    registered = []
    real_change = discovery.change

    def grant(root, action, rule):
        registered.append((root / rule["path"]).read_text())
        return real_change(root, action, rule)

    monkeypatch.setattr(discovery, "change", grant)
    sql = "CREATE TABLE T (id INT, score NUMERIC(4,2)); INSERT INTO T VALUES(12345, 12.34);"
    (result,) = discovery.local(host, "定义.sql", sql.encode(), [], "仅结构")
    assert result["type"] == "schema" and result["file"] == "定义.sql"
    assert result["headers"] == ["id", "score"]
    assert result["receipt"]["format"] == "ddl"
    assert "12345" not in str(result) and "INSERT" not in registered[0]


@pytest.mark.parametrize("scope", [[], ["缺失"], ["姓名", "姓名"], ["password"]])
def test_scope_is_not_widened_or_auto_granted(host, scope):
    with pytest.raises(Problem) as exc:
        discovery.local(host, "人事.tsv", "姓名\tpassword\n张三\thidden".encode(), scope, "分析")
    assert exc.value.status == 403


def test_partial_or_changed_fde_read_cannot_be_committed(host, monkeypatch):
    original = discovery.invoke

    def changed(command, root, payload):
        result = original(command, root, payload)
        if command == "source_query":
            result["items"][0]["row"]["姓名"] = "不匹配"
        return result

    monkeypatch.setattr(discovery, "invoke", changed)
    with pytest.raises(Problem, match="不一致"):
        discovery.local(host, "名称.tsv", "姓名\t部门\n李四\t后勤".encode(), ["姓名"], "分析")


def test_missing_document_passages_are_not_silently_restored(host, monkeypatch):
    original = discovery.invoke

    def truncated(command, root, payload):
        result = original(command, root, payload)
        if command == "source_open":
            result["items"].pop()
        return result

    monkeypatch.setattr(discovery, "invoke", truncated)
    with pytest.raises(Problem, match="不一致"):
        discovery.local(host, "手册.log", "导读\n\n末尾段落".encode(), [], "核对")


def test_extensionless_table_can_update_without_widening_permissions(p):
    def read(value, fields):
        raw = json.dumps([{"名": "A", "值": value, "未知": "敏感"}], ensure_ascii=False)
        (asset,) = discovery.local(p.host, "设备", raw.encode(), fields, "测试")
        return asset

    first = read(1, ["名", "值"])
    key, status = p.store_snapshot(first)
    assert status == "added"
    assert first["anchors"] == ["/0"]
    second = read(2, ["名", "值"])
    assert p.store_snapshot(second, "replace", p.match(second)) == (key, "updated")
    assert "敏感" not in str(p.load(key))
    reduced = read(3, ["名"])
    with pytest.raises(Problem, match="字段授权缩小"):
        p.store_snapshot(reduced, "replace", p.match(reduced))
