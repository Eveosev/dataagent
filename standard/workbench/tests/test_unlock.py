"""A file password only unlocks this local read, never extra permissions."""

import base64
import io
from zipfile import ZipFile

import pytest
from msoffcrypto.format.ooxml import OOXMLFile
from openpyxl import Workbook
from pypdf import PdfReader, PdfWriter
from pypdf.constants import UserAccessPermissions
from test_api import accept, post, state
from test_readers import _pdf

from workbench.server import adaptive
from workbench.server.common import Problem

PASSWORD = "fixture Pass-321"


def protected_pdf(allow=True):
    writer = PdfWriter()
    writer.add_page(PdfReader(io.BytesIO(_pdf(b"Strictly local"))).pages[0])
    permissions = UserAccessPermissions.all()
    if not allow:
        permissions &= ~UserAccessPermissions.EXTRACT
    writer.encrypt(PASSWORD, "owner secret", permissions_flag=permissions, algorithm="AES-128")
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def protected_office(word=False):
    stream, out = io.BytesIO(), io.BytesIO()
    if word:
        with ZipFile(stream, "w") as file:
            file.writestr(
                "[Content_Types].xml",
                '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
            )
            file.writestr(
                "word/document.xml",
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                "<w:body><w:p><w:r><w:t>Strictly local</w:t></w:r></w:p></w:body></w:document>",
            )
            file.writestr("word/comments.xml", b"hidden " * 700)
    else:
        workbook = Workbook()
        workbook.active.append(["device", "value", "notes"])
        workbook.active.append(["E1", 23, "private"])
        other = workbook.create_sheet("hidden")
        other.append(["excluded"])
        other.sheet_state = "hidden"
        workbook.save(stream)
    OOXMLFile(stream).encrypt(PASSWORD, out)
    return out.getvalue()


@pytest.mark.parametrize("factory", [protected_pdf, protected_office])
def test_unlock_remains_local_and_password_never_enters_project(store, factory, monkeypatch):
    raw = factory()
    monkeypatch.setattr(adaptive, "sample", lambda _: pytest.fail("No external preview"))
    for password in ("", "wrong password", "错误密码"):
        with pytest.raises(Problem) as raised:
            adaptive.prepare(store, "renamed.bin", raw, password=password)
        assert raised.value.status == 403
        assert raised.value.info == {"passwordRequired": True}
        if password:
            assert password not in str(raised.value)
    items, _, review = adaptive.prepare(store, "renamed.bin", raw, password=PASSWORD)
    assert review is None and PASSWORD not in str(items)
    if factory is protected_pdf:
        assert items[0]["lines"] == ["Strictly local"]
    else:
        assert items[0]["rows"] == [["E1", "23", "private"]]
        assert "excluded" not in str(items)


def test_word_password_preserves_body_scope(store):
    items, _, review = adaptive.prepare(
        store, "renamed", protected_office(word=True), password=PASSWORD
    )
    assert review is None
    assert items[0]["lines"] == ["Strictly local"]


def test_correct_password_does_not_override_pdf_extraction_rights(store):
    with pytest.raises(Problem, match="提取") as raised:
        adaptive.prepare(store, "locked.pdf", protected_pdf(False), password=PASSWORD)
    assert raised.value.status == 403 and not raised.value.info


def test_password_never_forwarded_or_echoed(client, monkeypatch):
    endpoint = f"/api/{state(client)['id']}/prepare"
    raw = base64.b64encode(b"\0\1\2").decode()
    monkeypatch.setattr(adaptive, "sample", lambda _: pytest.fail("No external preview"))
    data = {"name": "unknown", "password": PASSWORD, "data": raw}
    response = client.post(endpoint, json=data)
    assert response.status_code == 400 and PASSWORD not in response.text
    invalid = client.post(endpoint, json={**data, "password": PASSWORD * 100})
    assert invalid.status_code == 422 and PASSWORD not in invalid.text


def test_unlock_does_not_grant_fields_or_store_credentials(client):
    base = f"/api/{state(client)['id']}/"
    data = {
        "origin": "fde",
        "name": "sheet.xlsx",
        "data": base64.b64encode(protected_office()).decode(),
    }
    prompt = client.post(base + "prepare", json=data)
    assert prompt.status_code == 200 and prompt.json()["passwordRequired"]
    result = post(client, base + "prepare", {**data, "password": PASSWORD})
    assert "private" not in str(result) and PASSWORD not in str(result)
    ticket = result["items"][0]["ticket"]
    (preview,) = post(
        client, base + "grant-local", {"ticket": ticket, "fields": ["value"], "purpose": "分析"}
    )
    assert preview["sample"] == [["23"]]
    accept(client, base, preview)
    saved = state(client)
    assert "private" not in str(saved) and PASSWORD not in str(saved)
