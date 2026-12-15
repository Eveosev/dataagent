import shutil
import subprocess
from io import BytesIO
from zipfile import ZipFile

import pytest

from dataagent_standard.exports import knowledge_zip
from dataagent_standard.plugins import ROOT, MintTools
from tools.catalog import check
from tools.components import verify_ui


def test_local_component_digests_and_tamper_rejection(tmp_path):
    check()
    installed = tmp_path / "ui"
    shutil.copytree(ROOT / "assets/studio-ui", installed)
    assert verify_ui(installed)["studio.js"]
    (installed / "studio.js").write_text("/* changed */")
    with pytest.raises(ValueError, match="摘要"):
        verify_ui(installed)
    shutil.copytree(ROOT / "plugins/profile", tmp_path / "profile")
    (tmp_path / "profile/dist/index.js").write_text("export default {}")
    with pytest.raises(ValueError, match="索引"):
        MintTools(root=tmp_path, names=["profile"])


@pytest.mark.parametrize(
    "name,args,key,value",
    [
        ("profile", {"values": ["001", "002", None]}, "kind", "text"),
        (
            "query",
            {
                "columns": [{"name": "team", "kind": "text"}],
                "plan": {"op": "count", "group": "team"},
            },
            "params",
            [],
        ),
        ("validate", {"op": "sum", "actual": 2, "values": [1, 1, None]}, "missing", 1),
        ("visualize", {"chart": "line", "points": [{"label": "x", "value": 1}]}, "domain", [0, 1]),
    ],
)
def test_install_one_plugin_in_another_mint_project(tmp_path, name, args, key, value):
    # The consumer gets this one package and installs through the official Mint CLI.
    (tmp_path / "mint.toml").write_text("""[package]
name="example/consumer"
version="0.1.0"
kind="agent"
description="offline smoke test"
license="Apache-2.0"
[core]
version="^0.1.84"
flavor="std"
""")
    shutil.copytree(ROOT / "plugins" / name, tmp_path / "local" / name)
    subprocess.run(
        ["mint", "-y", "--offline", "add", "./local/" + name],
        cwd=tmp_path,
        check=True,
        capture_output=True,
        timeout=40,
    )
    installed = tmp_path / ".mint/packages/dataagent"
    assert [p.name for p in installed.iterdir()] == [name + "@0.1.0"]
    with MintTools(root=installed, names=[name]) as tools:
        assert list(tools.catalog) == ["data_" + name]
        assert tools.call("data_" + name, **args)[key] == value


def test_zip_independent_of_mtime(tmp_path, monkeypatch):
    import os

    from dataagent_standard import exports

    md = tmp_path / "skills/analysis-runbook/SKILL.md"
    md.parent.mkdir(parents=True)
    md.write_text("check")
    os.utime(md, (0, 0))
    monkeypatch.setattr(exports, "ROOT", tmp_path)
    source = {
        "name": "example",
        "table": None,
        "kind": "csv",
        "revision": "r",
        "schema": "s",
        "rows": 1,
        "demo": False,
        "fde": None,
        "columns": [
            {
                "name": "amount",
                "kind": "number",
                "distinct": 1,
                "missing": 0,
                "examples": ["private"],
            }
        ],
    }
    with ZipFile(BytesIO(knowledge_zip({"source": source, "metrics": []}))) as z:
        assert z.testzip() is None and z.read("analysis-runbook/SKILL.md") == b"check"
        assert b"private" not in z.read("source-knowledge/references/catalog.json")
