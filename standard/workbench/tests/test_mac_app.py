"""Check distribution choices at the bundle boundary, never against user data."""

import os
import plistlib
import subprocess
from pathlib import Path
from zipfile import ZipFile

import pytest

from workbench.scripts import mac_app


def test_locales_keep_chinese_and_english_fallback():
    entries = {
        "zh_CN.lproj",
        "zh_TW.lproj",
        "en.lproj",
        "en_GB.lproj",
        "en_FEMININE.lproj",
        "Base.lproj",
        "MainMenu.nib",
        "icudtl.dat",
        "de.lproj",
        "_CodeSignature",
        "default_app.asar",
        "electron.icns",
    }
    assert mac_app.ignore_electron("", entries) == {
        "de.lproj",
        "_CodeSignature",
        "default_app.asar",
        "electron.icns",
    }


def test_notices_roundtrip_without_changes(tmp_path, monkeypatch):
    dist = tmp_path / "electron-dist"
    dist.mkdir()
    files = {"LICENSE": b"Electron\r\n", "LICENSES.chromium.html": b"<html>Chromium</html>"}
    for name, content in files.items():
        (dist / name).write_bytes(content)
    monkeypatch.setattr(mac_app, "ELECTRON", dist)
    mac_app.electron_notices(tmp_path / "Resources")
    assert (tmp_path / "Resources/electron/LICENSE").read_bytes() == files["LICENSE"]
    with ZipFile(tmp_path / "Resources/electron/LICENSES.chromium.zip") as archive:
        assert archive.read("LICENSES.chromium.html") == files["LICENSES.chromium.html"]


@pytest.mark.skipif(not os.getenv("DATAAGENT_TEST_BUNDLE"), reason="requires built app")
def test_standalone_bundle(tmp_path):
    root = Path(os.environ["DATAAGENT_TEST_BUNDLE"]) / "Contents"
    info = plistlib.loads((root / "Info.plist").read_bytes())
    assert info["CFBundleIdentifier"] == "cn.modelbest.dataagent.workbench"
    resources = root / "Resources"
    service = resources / "service"
    assert {f.name for f in (service / "bin").iterdir()} == {"mint-host"}
    assert not (service / "workbench/server/orca_host.py").exists()
    assert (service / "workbench/LICENSE.orca").is_file()
    assert (service / "workbench/dist/notices.txt").is_file()
    with ZipFile(resources / "electron/LICENSES.chromium.zip") as archive:
        assert (
            archive.read("LICENSES.chromium.html")
            == (mac_app.ELECTRON / "LICENSES.chromium.html").read_bytes()
        )
    # Exercise the thinned extensions from the shipped interpreter, with no development paths.
    subprocess.run(
        [
            service / "runtime/python/bin/python3.12",
            "-IB",
            "-c",
            """
import io, sys
sys.path[:0] = ['.', 'runtime/site']
from charset_normalizer import from_bytes
from docx import Document
from lxml import etree
stream = io.BytesIO()
doc = Document()
doc.add_paragraph('工时')
doc.save(stream)
assert Document(stream).paragraphs[0].text == '工时'
assert str(from_bytes('中文'.encode()).best()) == '中文'
assert etree.XML(b'<record/>').tag == 'record'
""",
        ],
        cwd=service,
        env={"HOME": str(tmp_path), "PATH": "/usr/bin:/bin"},
        check=True,
        timeout=20,
    )
