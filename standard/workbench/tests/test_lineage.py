"""Relationships must never change the grain or rewrite earlier answers."""

import io

import pytest
from openpyxl import Workbook

from workbench.server import compute, intent, service, sources
from workbench.server.common import Problem

BASE = """航段ID,测量日,机型,里程,载荷
F1,2026-12-01,A,10,5
F2,2026-12-01,B,13,4
F3,2026-12-02,B,7,9
F4,2026-12-02,A,18,
"""
REF = "机型,制造方\nA,一厂\nB,二厂"
QUESTION = "@航段读数 @机型对照 按制造方里程合计"


def linked(p, upload):
    a = upload(p, "航段读数.csv", BASE)
    b = upload(p, "机型对照.csv", REF)
    tid = p.new_task()
    assert service.respond(p, tid, QUESTION)[1]["link"]
    audit = p.relate(a, b, "机型", "机型")
    assert audit["valid"] and audit["matched"] == 4 and audit["cardinality"] == "N:1"
    with pytest.raises(Problem):
        p.relate(a, b, "机型", "机型", True, {a: 5, b: 1})
    p.relate(a, b, "机型", "机型", True, audit["versions"])
    raw, r = service.respond(p, tid, QUESTION)
    assert r["kind"] == "analysis" and r["total"]["n"] == 4
    assert [(v["label"], v["v"]) for v in r["values"]] == [("一厂", 28), ("二厂", 20)]
    return a, b, tid, service.append(p, tid, raw, r)


def proof(p, turn):
    _, r = p.entry(turn)
    fields, rows, orig = compute.evidence(
        p.space(r["ids"], r), intent.validate(r["plan"]), "一厂", True
    )
    assert len(fields) == 9
    return [orig(row) for row in rows]


def test_reopen_recalculate_with_lineage(store, upload):
    with store.connect(write=True) as db:
        p = store.session(db)
        a, b, tid, turn = linked(p, upload)
        report = service.save_report(p, turn, "里程汇总")
        assert service.save_report(p, turn, "另一个名") == report
        assert upload(p, "航段读数.csv", BASE) == a
        assert p.available(a)["version"] == 1
        assert upload(p, "航段读数.csv", BASE.replace(",10,", ",30,"), True) == a
    with store.connect(write=True) as db:
        p = store.session(db)
        assert p.available(a)["version"] == 2 and not p.links[0]["valid"]
        assert p.describe()["turns"][0]["answer"]["stale"]
        assert p.available(report)["stale"]
        assert service.respond(p, tid, "重新计算", replay=turn)[1]["link"]
        assert service.respond(p, tid, "@里程汇总 查看原结果")[1]["total"]["v"] == 48
        assert service.respond(p, tid, "@里程汇总 改成平均")[1]["replay"] == turn
        p.relate(a, b, "机型", "机型", True, {a: 2, b: 1})
        raw, r = service.respond(p, tid, "重新计算", replay=turn)
        assert r["total"]["v"] == 68 and r["values"][0]["v"] == 48
        turn2 = service.append(p, tid, raw, r)
        rows = proof(p, turn)
        assert [row[4] for row in rows] == ["10", "18"]
        assert all(row[-2:] == ["A", "一厂"] for row in rows)
        assert [row[4] for row in proof(p, turn2)] == ["30", "18"]
        assert p.entry(turn)[1]["versions"][a] == 1


@pytest.mark.parametrize(
    "ref,reason",
    [(REF + "\nA,另一厂", "重复"), ("机型,制造方\nA,一厂", "无法匹配"), (REF + "\n,三厂", "空键")],
)
def test_non_unique_or_unmatched_keys_blocked(p, upload, ref, reason):
    a = upload(p, "航段读数.csv", BASE)
    b = upload(p, "机型对照.csv", ref)
    audit = p.relate(a, b, "机型", "机型")
    assert not audit["valid"] and reason in audit["rule"]
    with pytest.raises(Problem):
        p.relate(a, b, "机型", "机型", True, audit["versions"])
    assert not p.links


def test_documents_are_cited_by_line(p, upload):
    doc = upload(p, "作业手册.md", "# 地面作业\n检查机型。\n里程为公里，载荷以千克记录。")
    txt = upload(p, "审阅说明.txt", "平均值不填补未采集的载荷。\n注意航段ID。")
    tid = p.new_task()
    _, r = service.respond(p, tid, "@作业手册 @审阅说明 查找「载荷」")
    assert [(hit["k"], hit["i"]) for hit in r["hits"]] == [(doc, 2), (txt, 0)]
    assert all("载荷" in hit["line"] and hit["locator"] for hit in r["hits"])
    assert service.respond(p, tid, "@作业手册 载荷合计")[1]["kind"] == "clarify"


def test_file_types_and_excel_safety(p, upload):
    book = Workbook()
    s = book.active
    s.title = "样本"
    s.append(["通道", "偏差", "修正"])
    s.append(["X", -2.2, "=B2+1"])
    s.append(["Y", 4.5, "=B3+1"])
    s.append(["Z", 0.4, "=B4+1"])
    s2 = book.create_sheet("说明")
    s2.append(["键", "描述"])
    s2.append(["X", "温度"])
    book.create_sheet("私有").sheet_state = "hidden"
    content = io.BytesIO()
    book.save(content)
    data = sources.parse(p.host, "新样本.xlsx", content.getvalue())
    assert [x["sheet"] for x in data] == ["样本", "说明"]
    assert [x["name"] for x in data] == ["样本", "说明"]
    p.store_snapshot(data[0])
    tid = p.new_task()
    r = service.respond(p, tid, "@样本 偏差合计")[1]
    assert r["total"]["v"] == pytest.approx(2.7)
    assert service.respond(p, tid, "@样本 修正平均")[1]["kind"] == "clarify"
    upload(
        p, "锚点.json", '[{"体积":100,"批次":"H"},{"体积":250,"批次":"H"},{"体积":30,"批次":"R"}]'
    )
    assert service.respond(p, tid, "@锚点 按批次体积合计")[1]["values"][0]["v"] == 350
    tsv = upload(p, "制造信息.tsv", "型号\t车间\nA\t甲组\nB\t乙组")
    assert p.load(tsv)["rows"][1] == ["B", "乙组"]
    ddl = upload(
        p, "维修档案.sql", "CREATE TABLE tests (部门号 integer, 机型 varchar(14), 进度 FLOAT);"
    )
    assert p.available(ddl)["type"] == "schema"
    assert service.respond(p, tid, "@维修档案 按机型进度平均")[1]["kind"] == "clarify"


@pytest.mark.parametrize(
    "name,content",
    [
        ("../跳出.csv", b"a,b\n1,2"),
        (".hidden.csv", b"a,b\n1,2"),
        ("broken.xlsx", b"not a workbook"),
        ("empty.csv", b""),
        ("dup.csv", b"a,a\n1,2"),
        ("short.csv", b"a,b\n1"),
        ("bad.json", b"{"),
        ("flat.json", b"[1,2,3]"),
        ("unsafe.sql", b"SELECT 1;"),
        ("x.exe", b"MZ\x00\x01..."),
    ],
)
def test_reject_invalid_input(p, name, content):
    with pytest.raises(Problem):
        sources.parse(p.host, name, content)


def test_previews_keep_only_latest_adopt_once_and_respect_cancellation(p, upload):
    upload(p, "航段读数.csv", BASE)
    tid = p.new_task()
    first = service.start_preview(p, tid, "@航段读数 里程合计")
    second = service.start_preview(p, tid, "@航段读数 平均里程")
    first_answer = service.respond(p, tid, "@航段读数 里程合计")
    service.finish_preview(p, second, *service.respond(p, tid, "@航段读数 平均里程"))
    service.finish_preview(p, first, *first_answer)
    assert [x["id"] for x in p.describe()["previews"]] == [second]
    with pytest.raises(Problem):
        service.adopt_preview(p, first)
    turn = service.adopt_preview(p, second)
    assert service.adopt_preview(p, second) == turn
    assert len(p.describe()["turns"]) == 1
    assert p.entry(turn)[1]["total"]["v"] == 12
    assert not p.describe()["previews"]
    third = service.start_preview(p, tid, "@航段读数 里程合计")
    p.db.execute("UPDATE previews SET status='cancelled' WHERE id=?", (third,))
    service.finish_preview(p, third, *first_answer)
    with pytest.raises(Problem):
        service.adopt_preview(p, third)


def test_duplicate_content_of_named_copy_is_not_reimported(p, upload):
    from workbench.server import sources

    k = upload(p, "实验.csv", "样本,读数\nX,2\nY,7")

    def parsed(value):
        return sources.parse(p.host, "实验.csv", f"样本,读数\nX,{value}\nY,7".encode())[0]

    copy, _ = p.store_snapshot(parsed(5), mode="copy")
    assert k != copy
    assert p.store_snapshot(parsed(5)) == (copy, "duplicate")
    assert p.store_snapshot(parsed(2)) == (k, "duplicate")
    assert len(p.assets) == 2
    assert p.match(parsed(8))["id"] == k


def test_excel_invalid_visible_sheet_does_not_discard_valid_siblings(p):
    book = Workbook()
    bad = book.active
    bad.title = "说明页"
    bad.append(["标题", "标题"])
    bad.append(["工作簿", "注释"])
    s = book.create_sheet("测量")
    s.append(["siteID", "grid", "paid"])
    s.append(["001", 8, 500])
    s.append(["002", 9, 150])
    book.create_sheet("内部").sheet_state = "hidden"
    content = io.BytesIO()
    book.save(content)
    skipped = []
    data = sources.parse(p.host, "采集.xlsx", content.getvalue(), skipped=skipped)
    assert [x["name"] for x in data] == ["测量"]
    assert len(skipped) == 1 and "说明页" in skipped[0]
    assert [x["kind"] for x in data[0]["columns"]] == ["text", "number", "number"]
    key = p.store_snapshot(data[0])[0]
    assert "说明页" not in str(p.load(key)) and "内部" not in str(p.load(key))
