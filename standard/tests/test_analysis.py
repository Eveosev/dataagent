import json
import sqlite3
from io import BytesIO

import pytest
from openpyxl import Workbook

from dataagent_standard.analysis import Plan, execute
from dataagent_standard.harness import VERSION, EvidenceError, Harness
from dataagent_standard.intake import InputError, SelectTable, ingest
from dataagent_standard.plugins import ROOT, MintTools


@pytest.fixture(scope="module")
def host():
    with MintTools() as tools:
        yield tools


@pytest.fixture(scope="module")
def orders(host):
    return ingest(host, "orders.csv", (ROOT / "samples/orders.csv").read_bytes(), "a" * 32)


def test_quarterly_ground_truth(host, orders):
    case = json.loads((ROOT / "samples/quarterly.json").read_bytes())
    output = execute(host, orders, Plan(**case["plan"], **case["measure"]))
    expected = case["expect"]
    assert output["current"]["span"] == {k: expected[k] for k in ("start", "end")}
    assert output["current"]["total"] == {
        "value": expected["value"],
        "rows": expected["rows"],
        "used": expected["rows"],
    }
    assert output["prior"]["total"]["value"] == expected["previous"]
    assert {row["label"]: row["value"] for row in output["rows"]} == expected["groups"]
    assert output["change"] == pytest.approx(0.22446456621260374)
    index = output["current"]["indices"][0]
    assert orders["anchors"][index]["selector"]["keys"]["row"] == index + 2


def test_partial_window_and_empty_group(host):
    data = b"day,team,amount\n2026-03-01,x,2\n2026-03-05,y,20\n2026-03-30,z,100\n2026-04-05,x,0\n2026-04-07,a,\n"
    src = ingest(host, "demo.csv", data, "b" * 32)
    result = execute(
        host,
        src,
        Plan(
            op="sum", field="amount", date="day", group="team", period="month", compare="previous"
        ),
    )
    assert result["prior"]["span"] == {"start": "2026-03-01", "end": "2026-03-07"}
    assert result["current"]["check"]["missing"] == 1
    assert result["current"]["total"]["value"] == 0 and result["change"] == -1
    rows = {r["label"]: r for r in result["rows"]}
    assert rows["y"]["value"] is None and rows["y"]["base"] == 20 and "z" not in rows
    assert rows["a"]["value"] is None
    empty = execute(
        host, src, Plan(op="sum", field="amount", filters=[{"field": "team", "value": "absent"}])
    )
    assert empty["current"]["check"]["empty"] and empty["rows"] == []


def test_fde_observation_and_integrity(orders, tmp_path):
    if not VERSION:
        pytest.skip("本地未安装 FDE Harness")
    h = Harness(tmp_path)
    src = dict(orders, fde=h.observe(orders))
    ref = h.adopt(src, "营收", "q1")
    assert ref["found"] and ref["evidence"] == src["fde"]["evidence"]
    path = tmp_path / "field" / src["id"] / "inventory.json"
    assert "SO-" not in path.read_text() and "华东" not in path.read_text()
    path.write_text("[]")
    with pytest.raises(EvidenceError):
        h.adopt(src, "营收", "q2")


def test_sqlite_select_and_restrict(host, tmp_path):
    path = tmp_path / "business.db"
    db = sqlite3.connect(path)
    db.executescript("""CREATE TABLE t(id integer primary key,label text,score real);
    insert into t values(1,'west',2.5),(2,'east',null);
    create table other(z int); create view secret as select * from t;""")
    db.close()
    with pytest.raises(SelectTable) as e:
        ingest(host, path.name, path.read_bytes(), "a" * 32)
    assert set(e.value.tables) == {"t", "other"}
    with pytest.raises(InputError):
        ingest(host, path.name, path.read_bytes(), "a" * 32, "secret")
    s = ingest(host, path.name, path.read_bytes(), "a" * 32, "t")
    assert execute(host, s, Plan(op="avg", field="score"))["current"]["total"]["value"] == 2.5


def test_xlsx_tsv_json_and_boundaries(host):
    wb = Workbook()
    wb.active.append(["Name", "Number"])
    wb.active.append(["X", 7])
    blob = BytesIO()
    wb.save(blob)
    source = ingest(host, "test.xlsx", blob.getvalue(), "a" * 32)
    assert source["anchors"][0]["selector"]["range"] == "A2"
    for name, body in [
        ("file.json", b'[{"x":1}]'),
        ("file.jsonl", b'{"x":1}\n'),
        ("file.tsv", b"x\n1\n"),
    ]:
        assert ingest(host, name, body, "a" * 32)["records"] == [[1]]
    for name, body in [
        ("../x.csv", b"x\n1\n"),
        ("t.csv", b"id,ID\n1,2\n"),
        ("t.csv", b"x,y\n1\n"),
        ("t.json", b'[{"x":1,"x":1}]'),
        ("rows.csv", b"rowid\nx\n"),
        ("large.csv", b"id\n" + b"1\n" * 10001),
    ]:
        with pytest.raises(InputError):
            ingest(host, name, body, "a" * 32)


def test_large_pipe(host):
    p = host.call("data_profile", values=["2026-11-01"] * 10000)
    assert p["kind"] == "date" and p["rows"] == 10000
