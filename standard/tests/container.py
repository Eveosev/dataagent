"""Opt-in smoke test for a locally built image, without printing credentials."""

import os
import secrets
import subprocess
from io import BytesIO
from time import monotonic, sleep
from zipfile import ZipFile

import httpx


def test_readonly_container():
    tag = os.environ["DATAAGENT_TEST_IMAGE"]
    token = secrets.token_urlsafe(40)

    def docker(*args):
        return subprocess.check_output(
            ["docker", *args],
            text=True,
            timeout=25,
            env={**os.environ, "DATAAGENT_ACCESS_TOKEN": token},
        ).strip()

    cid = docker(
        "run",
        "--rm",
        "--pull=never",
        "--detach",
        "--read-only",
        "--platform",
        "linux/amd64",
        "--tmpfs",
        "/tmp:rw,nosuid,nodev",
        "--tmpfs",
        "/data:rw,uid=10001,gid=10001,mode=700",
        "-e",
        "DATAAGENT_ACCESS_TOKEN",
        "-p",
        "127.0.0.1::8765",
        tag,
    )
    try:
        addr = docker("port", cid, "8765/tcp")
        with httpx.Client(base_url="http://" + addr, timeout=15, trust_env=False) as client:
            until = monotonic() + 45
            while monotonic() < until:
                try:
                    if client.get("/").status_code == 200:
                        break
                except httpx.TransportError:
                    pass
                sleep(0.2)
            else:
                raise AssertionError("DataAgent image did not become ready")
            assert client.get("/api/workspace").status_code == 401
            assert client.post("/api/auth", json={"token": token}).is_success
            sample = client.get("/api/workspace").json()["sources"][0]
            key = "/api/sources/" + sample["id"]
            context = client.get(key).json()
            assert context["source"]["fde"]["handoff"]["outcome"] == "ready"
            case = client.post(key + "/evaluate", json={}).json()[0]
            assert case["ok"] and case["actual"] == 8436758
            with ZipFile(BytesIO(client.get(key + "/skills").content)) as z:
                assert z.testzip() is None
                assert z.read("analysis-runbook/SKILL.md")
            added = client.post("/api/sources?name=test.csv", content=b"city,amount\nX,28\nY,60\n")
            assert added.is_success
            answer = client.post(
                "/api/sources/" + added.json()["id"] + "/run",
                json={"question": "Sum", "plan": {"op": "sum", "field": "amount"}},
            ).json()
            assert answer["current"]["check"]["ok"] and answer["current"]["total"]["value"] == 88
    finally:
        docker("stop", "--time", "3", cid)
