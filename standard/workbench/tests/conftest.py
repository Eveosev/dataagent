import re
import secrets

import pytest
from fastapi.testclient import TestClient

from dataagent_standard.plugins import MintTools
from workbench.server import api, sources
from workbench.server.store import Database


@pytest.fixture(scope="session")
def host():
    with MintTools() as tools:
        yield tools


@pytest.fixture
def store(tmp_path, host):
    return Database(tmp_path, host)


@pytest.fixture
def p(store):
    with store.connect(write=True) as db:
        yield store.session(db)


@pytest.fixture
def upload():
    def add(p, filename, text, replace=False):
        parsed = sources.parse(p.host, filename, text if isinstance(text, bytes) else text.encode())
        assert len(parsed) == 1
        a = parsed[0]
        opts = {"mode": "replace", "expected": p.match(a)} if replace else {}
        return p.store_snapshot(a, **opts)[0]

    return add


ORIGIN = "http://127.0.0.1:48100"


@pytest.fixture
def client(store, monkeypatch):
    for key in ("DATAAGENT_MODEL_URL", "DATAAGENT_MODEL", "DATAAGENT_DUPLEX_URL"):
        monkeypatch.delenv(key, raising=False)
    secret = secrets.token_urlsafe(24)
    with TestClient(api.create_app(store, ORIGIN, secret), base_url=ORIGIN) as c:
        assert c.get("/api/state").status_code == 403
        assert c.get("/enter?key=wrong").status_code == 403
        root = c.get("/enter", params={"key": secret})
        assert root.status_code == 200
        assert "frame-ancestors 'none'" in root.headers["content-security-policy"]
        assert c.get("/api/state").status_code == 403
        c.headers.update(
            {
                "x-dataagent": re.search(r'name="dataagent" content="([^"]+)"', root.text)[1],
                "origin": ORIGIN,
            }
        )
        yield c
