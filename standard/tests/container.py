"""Opt-in smoke test for a locally built image, without printing credentials."""

import json
import os
import secrets
import subprocess
from io import BytesIO
from time import monotonic, sleep
from zipfile import ZipFile

import httpx
from openpyxl import Workbook
from websockets.sync.client import connect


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
            assert not client.get("/api/settings/duplex").json()["ready"]
            assert client.get("/web/voice-capture.js").is_success
            assert (
                client.get("/web/skylive/orb.svg")
                .headers["content-type"]
                .startswith("image/svg+xml")
            )
            base = "/api/analysis/sessions"
            state = client.post(base, json={"run": context["history"][0]["id"]}).json()
            path = base + "/" + state["session"]
            cookie = "; ".join(f"{k}={v}" for k, v in client.cookies.items())
            with connect(
                "ws://" + addr + path + "/voice",
                origin="http://" + addr,
                proxy=None,
                additional_headers={"Cookie": cookie},
            ) as ws:
                ws.send(json.dumps({"type": "start", "revision": "unknown"}))
                assert json.loads(ws.recv(timeout=5))["type"] == "error"
            turn = {
                "base": state["base"],
                "turn_seq": 1,
                "op_id": "test",
                "question": "哪个区域营收最高？",
                "collaboration": {},
            }
            assert client.post(path + "/turns", json=turn).status_code == 202
            for _ in range(60):
                next_state = client.get(path).json()
                if next_state["status"] != "pending":
                    break
                sleep(0.05)
            assert next_state["guidance"]["label"] == "华东"
            assert client.delete(path).is_success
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
            # The container filesystem is read-only except for the workspace and scratch area.
            book = Workbook()
            book.active.title = "销售"
            for row in (["渠道", "金额"], ["线下", 50], ["线上", 25], ["汇总", 75]):
                book.active.append(row)
            summary = book.create_sheet("总览")
            summary.append(["合计"])
            summary.append([75])
            raw = BytesIO()
            book.save(raw)
            draft = (
                client.post("/api/sources?name=test.xlsx&explore=true", content=raw.getvalue())
                .raise_for_status()
                .json()
            )
            prefix = "/api/workbooks/" + draft["key"]
            region = draft["regions"][0]["possible_total"]["without"]
            assert region == "A1:B3"
            changed = (
                client.post(
                    prefix + "/adjust",
                    json={
                        "version": draft["version"],
                        "index": 0,
                        "range": region,
                        "header_rows": 1,
                    },
                )
                .raise_for_status()
                .json()
            )
            saved = (
                client.post(prefix + "/import", json={"version": changed["version"]})
                .raise_for_status()
                .json()
            )
            assert saved["rows"] == 2 and len(saved["workbook"]["sources"]) == 2
            assert saved["fde"]["handoff"]["outcome"] == "ready"
            answer = client.post(
                "/api/sources/" + saved["id"] + "/run",
                json={"question": "合计", "plan": {"op": "sum", "field": "金额"}},
            ).json()
            assert answer["current"]["check"]["ok"] and answer["current"]["total"]["value"] == 75
    finally:
        docker("stop", "--time", "3", cid)
