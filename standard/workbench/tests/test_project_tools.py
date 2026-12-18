"""Native project commands are read-only, version bound and scoped to one project."""

import json
import sqlite3

import pytest

from workbench.server import discovery, project_tools, service
from workbench.server.common import Problem
from workbench.server.project_tools import main, run


@pytest.fixture
def book(store, upload):
    with store.connect(write=True) as db:
        p = store.session(db)
        a = upload(p, "日志.csv", "设备编号,数量,备注\nD1,2,private-value\nD2,3,private-value")
        b = upload(p, "设备.csv", "设备编号,地区\nD1,华北\nD2,华东")
        other = store.create_project(db, "隔离项目")
        other_key = upload(store.session(db, other), "其他.csv", "别处,人数\nA,16")
        return p.pid, a, b, other_key


def test_catalog_and_bound_analysis(store, book):
    pid, a, b, other = book
    listing = run(store, pid, ["catalog"])
    assert {x["id"] for x in listing["assets"]} == {a, b}
    assert other not in str(listing) and "隔离项目" not in str(listing)
    assert listing["candidates"] and not listing["relations"]
    schema = run(store, pid, ["schema", a, "1"])
    assert [x["name"] for x in schema["columns"]] == ["设备编号", "数量", "备注"]
    assert "private-value" not in str(schema) + str(listing)
    r = run(store, pid, ["analyze", a, "1", "数量合计"])["answer"]
    assert r["total"]["v"] == 5 and r["versions"] == {a: 1} and "private-value" not in str(r)
    assert "proof" not in r and "edge" not in r
    with store.connect() as db:
        assert db.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM turns").fetchone()[0] == 0


def test_join_only_after_confirmation(store, book, upload):
    pid, a, b, _ = book
    command = ["analyze", a, "1", "按地区数量合计", "--join", b, "1"]
    with pytest.raises(Problem):
        run(store, pid, command)
    with store.connect(write=True) as db:
        p = store.session(db, pid)
        p.relate(a, b, "设备编号", "设备编号", True, {a: 1, b: 1})
    r = run(store, pid, command)["answer"]
    assert sorted(x["v"] for x in r["values"]) == [2, 3]
    assert r["versions"] == {a: 1, b: 1}
    with store.connect(write=True) as db:
        upload(store.session(db, pid), "设备.csv", "设备编号,地区\nD1,华东\nD2,华南", replace=True)
    with pytest.raises(Problem) as err:
        run(store, pid, command)
    assert err.value.status == 409
    command[-1] = "2"
    with pytest.raises(Problem):
        run(store, pid, command)


def test_no_mutations_no_arbitrary_inputs(store, book):
    pid, a, _, other = book
    for args in (
        ["sql", "SELECT 1"],
        ["catalog", "--project", pid],
        ["import", "/tmp/file"],
        ["schema", other, "1"],
        ["analyze", other, "1", "人数合计"],
        ["schema", a, "2"],
        ["analyze", a, "1", "SELECT * FROM files"],
        ["analyze", a, "1", "数量合计", "--model"],
        ["analyze", a, "1", "查看前 2 行原始记录"],
        ["analyze", a, "1", "@其他 数量合计"],
    ):
        with pytest.raises(Problem):
            run(store, pid, args)
    with pytest.raises(Problem):
        run(store, "", ["catalog"])


@pytest.mark.skipif(not discovery.VERSION, reason="FDE Harness unavailable")
def test_scoped_fields_and_revocation(store, book):
    pid, _, _, _ = book
    with store.connect(write=True) as db:
        p = store.session(db, pid)
        (asset,) = discovery.local(
            p.host, "监测.csv", "金额,机密\n8,hidden".encode(), ["金额"], "测试"
        )
        key, _ = p.store_snapshot(asset)
    schema = run(store, pid, ["schema", key, "1"])
    assert [f["name"] for f in schema["columns"]] == ["金额"]
    assert "hidden" not in str(schema) and "机密" not in str(schema)
    assert run(store, pid, ["analyze", key, "1", "金额合计"])["answer"]["total"]["v"] == 8
    with store.connect(write=True) as db:
        db.execute("UPDATE assets SET revoked=1 WHERE id=?", (key,))
    assert key not in str(run(store, pid, ["catalog"]))
    with pytest.raises(Problem) as err:
        run(store, pid, ["analyze", key, "1", "金额合计"])
    assert err.value.status == 403


def test_main_preserves_running_previews_and_reports_errors(store, book, capsys):
    pid, a, _, _ = book
    with store.connect(write=True) as db:
        p = store.session(db, pid)
        tid = p.new_task()
        job = service.start_preview(p, tid, "测试")
    assert main(store.home, pid, ["analyze", a, "1", "数量合计"]) == 0
    assert json.loads(capsys.readouterr().out)["answer"]["total"]["v"] == 5
    with store.connect() as db:
        assert (
            db.execute("SELECT status FROM previews WHERE id=?", (job,)).fetchone()[0] == "running"
        )
    assert main(store.home, pid, ["--project", "private-value"]) == 1
    error = json.loads(capsys.readouterr().out)
    assert not error["ok"] and "private-value" not in str(error)


def test_read_only_connection_even_during_analysis(store, book, monkeypatch):
    def attempt_write(p, *args, **kwargs):
        p.db.execute("UPDATE assets SET revoked=1")

    monkeypatch.setattr(project_tools.service, "respond", attempt_write)
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        run(store, book[0], ["analyze", book[1], "1", "数量合计"])


def test_concurrent_revocation_discards_output(store, book, monkeypatch):
    pid, key, _, _ = book
    respond = service.respond

    def revoke_while_computing(*args, **kwargs):
        response = respond(*args, **kwargs)
        with store.connect(write=True) as writer:
            writer.execute("UPDATE assets SET revoked=1 WHERE id=?", (key,))
        return response

    monkeypatch.setattr(project_tools.service, "respond", revoke_while_computing)
    with pytest.raises(Problem) as err:
        run(store, pid, ["analyze", key, "1", "数量合计"])
    assert err.value.status == 403


def test_registry_revoked_before_command(store, book, monkeypatch, tmp_path):
    from workbench.server.common import digest, encode

    pid, key, _, _ = book
    root = tmp_path / "fde"
    (root / ".fde").mkdir(parents=True)
    store.registry = root
    with store.connect(write=True) as writer:
        p = store.session(writer, pid)
        a = p.available(key)
        a.update(
            origin="fde",
            receipt={
                "mode": "registry",
                "source_id": "example",
                "registry": digest(str(root)),
                "policy_digest": "original",
            },
        )
        writer.execute("UPDATE projects SET registry=? WHERE id=?", (str(root), pid))
        writer.execute("UPDATE snapshots SET metadata=? WHERE asset=?", (encode(a), key))
    monkeypatch.setattr(
        discovery, "discover", lambda _root: [{"source_id": "example", "policy_digest": "changed"}]
    )
    assert key not in str(run(store, pid, ["catalog"]))
    with pytest.raises(Problem) as err:
        run(store, pid, ["schema", key, "1"])
    assert err.value.status == 403
