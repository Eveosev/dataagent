"""Smoke-test real JS tools through Mint Host, including a non-DataAgent workspace."""

import sqlite3

import pytest

from dataagent_standard.plugins import MintTools


@pytest.fixture(scope="module")
def host():
    with MintTools() as tools:
        yield tools


def test_activates_in_standalone_host(host):
    assert set(host.catalog) == {"data_profile", "data_query", "data_validate", "data_visualize"}
    assert "v8" in host.engine.lower()
    p = host.call("data_profile", values=["-1.25", "2", "2", None, " "])
    assert p["kind"] == "number" and p["missing"] == 2 and p["distinct"] == 2
    assert host.call("data_profile", values=["0001", "0022"])["kind"] == "text"
    assert host.call("data_profile", values=["2026-11-25", "2026-11-26"])["kind"] == "date"


def test_bound_values_sql_and_verification(host):
    name = '品"类'
    token = "西' OR 1=1 --"
    result = host.call(
        "data_query",
        columns=[{"name": name, "kind": "text"}, {"name": "金额", "kind": "number"}],
        plan={
            "op": "sum",
            "field": "金额",
            "group": name,
            "filters": [{"field": name, "value": token}],
        },
    )
    assert token not in result["sql"] and result["params"] == [token]
    db = sqlite3.connect(":memory:")
    db.execute('CREATE TABLE data ("品""类", "金额")')
    db.executemany("INSERT INTO data VALUES (?,?)", [(token, 1), ("东", 5), (token, 2)])
    assert db.execute(result["sql"], result["params"]).fetchall() == [(token, 3, 2, 2)]
    assert host.call("data_validate", op="sum", values=[1, 2], actual=3)["ok"]
    assert not host.call("data_validate", op="avg", values=[1, 2], actual=3)["ok"]
    assert host.call(
        "data_visualize",
        points=[{"label": "A", "value": -3}, {"label": "B", "value": 5}],
        chart="bar",
    )["domain"] == [-3, 5]


def test_no_raw_sql_or_extra_permissions(host):
    with pytest.raises(ValueError):
        host.call(
            "data_query",
            columns=[{"name": "amount", "kind": "number"}],
            plan={"op": "sum", "field": "amount; drop table data"},
        )
    with pytest.raises(ValueError):
        host.call("data_profile", values=["a"], path="/etc/passwd")
    with pytest.raises(ValueError):
        host.call(
            "data_query",
            columns=[{"name": "amount", "kind": "number"}],
            plan={"op": "sum", "field": "amount", "sql": "drop table data"},
        )
    with pytest.raises(ValueError):
        host.call("untrusted")
