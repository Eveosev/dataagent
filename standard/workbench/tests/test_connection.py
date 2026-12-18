"""Text settings, import and analysis must see the same service and safe errors."""

import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from test_adaptive_api import consent, payload
from test_api import accept, post, stage, state

PROBE = "/api/settings/model/test"
SAVE = "/api/settings/model"
KEY = "demo-private-key-123"


@contextmanager
def server(*responses):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            status, msg = responses[len(requests)]
            requests.append((self.path, self.headers.get("Authorization"), body))
            reply = json.dumps(
                {"choices": [{"message": {"content": msg}, "finish_reason": "stop"}]}
                if status == 200
                else {"error": {"message": msg}}
            ).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            self.wfile.write(reply)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as srv:
        t = Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.03})
        t.start()
        try:
            yield (
                {
                    "model": "test-model",
                    "base_url": f"http://127.0.0.1:{srv.server_port}/v1/chat/completions/",
                    "api_key": KEY,
                },
                requests,
            )
        finally:
            srv.shutdown()
            t.join()


def test_probe_draft_always_private_and_never_saves(client):
    c = client
    before = state(c)["model"]
    with server((200, KEY), (200, "OK")) as (draft, requests):
        result = post(c, PROBE, draft)
        assert result["ok"] and result["elapsedMs"] >= 0 and KEY not in str(result)
        assert state(c)["model"] == before
        saved = post(c, SAVE, {**draft, "remember": True})
        reuse = {
            "model": draft["model"],
            "base_url": draft["base_url"],
            "reuse_key": True,
            "revision": saved["revision"],
        }
        assert post(c, PROBE, reuse)["ok"]
        assert state(c)["model"] == saved
        moved = post(
            c, PROBE, {**reuse, "base_url": draft["base_url"].split("/v1")[0] + "/elsewhere"}
        )
        assert not moved["ok"] and KEY not in str(moved)
    assert len(requests) == 2
    for path, auth, body in requests:
        assert path == "/v1/chat/completions" and auth == "Bearer " + KEY
        assert len(body["messages"]) == 1 and "OK" in body["messages"][0]["content"]
        assert body["model"] == draft["model"] and KEY not in str(body)


@pytest.mark.parametrize(
    ("status", "note"), [(401, "密钥"), (403, "权限"), (404, "地址"), (429, "限流"), (503, "服务")]
)
def test_errors_are_specific_and_never_echo_the_provider(client, status, note):
    c = client
    base = "/api/" + state(c)["id"] + "/"
    fault = (status, "customer details " + KEY)
    with server(fault, fault, fault) as (draft, reqs):
        result = post(c, PROBE, draft)
        assert not result["ok"] and note in result["error"] and str(status) in result["error"]
        post(c, SAVE, draft)
        source = payload(b'{"events":[{"temperature":123}]}')
        pre = post(c, base + "prepare", source)
        error = post(c, base + "prepare", {**source, "reader": consent(c, pre)})
        assert error["modelIssue"] and error["error"] == result["error"]
        accept(c, base, stage(c, base, "sample.csv", "id,price\nA,2"))
        tid = post(c, base + "tasks")["id"]
        post(c, base + "ask", {"task": tid, "question": "@sample price 合计", "model": True})
        answer = state(c)["turns"][-1]["answer"]
        assert answer["modelIssue"] and answer["summary"] == result["error"]
        assert (
            len(reqs) == 3
            and len({(path, auth, body["model"], body["stream"]) for path, auth, body in reqs}) == 1
        )
        assert all(
            secret not in str([answer, result, error]) for secret in ["customer details", KEY]
        )
