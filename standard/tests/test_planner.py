import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread

import pytest

from dataagent_standard.analysis import Plan
from dataagent_standard.planner import Clarify, local_plan, model_plan

SOURCE = {
    "columns": [
        {"name": "金额", "kind": "number"},
        {"name": "日期", "kind": "date"},
        {"name": "区域", "kind": "text", "distinct": 2},
        {"name": "渠道", "kind": "text", "distinct": 2},
    ],
    "records": [[10, "2026-01-01", "机密字段样本", "线上"], [30, "2026-01-02", "华北", "线下"]],
}
METRICS = [{"name": "营收", "active": True, "measure": {"op": "sum", "field": "金额"}}]


def test_local_followup_and_clarification():
    first = local_plan("各区域本季度营收及环比", SOURCE, METRICS)
    assert first == Plan(
        op="sum", field="金额", group="区域", date="日期", period="quarter", compare="previous"
    )
    second = local_plan("改为按渠道", SOURCE, METRICS, first.model_dump(exclude_none=True))
    assert second == first.model_copy(update={"group": "渠道"})
    for unknown in (
        "按城市看营收",
        "营收同比",
        "预测未来营收",
        "营收大于500的客户",
        "去年的总利润",
    ):
        with pytest.raises(Clarify):
            local_plan(unknown, SOURCE, METRICS)


@pytest.mark.parametrize("effort", ["", "none", "low", "medium", "high", "minimal", "xhigh", "max"])
def test_cpmrt_contract_with_loopback_provider(monkeypatch, effort):
    # Exercise the real bundled runtime against a local HTTP fixture. No live provider credentials.
    exchanges = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["content-length"])))
            exchanges.append(body)
            result = '{"op":"sum","field":"金额","group":"区域"}'
            msg = {"role": "assistant", "content": result}
            base = {"id": "local", "model": "fixture", "created": 12345678}
            if body.get("stream"):

                def event(delta, finish=None):
                    obj = dict(
                        **base,
                        object="chat.completion.chunk",
                        choices=[{"index": 0, "delta": delta, "finish_reason": finish}],
                    )
                    return "data: " + json.dumps(obj) + "\n\n"

                data = (event(msg) + event({}, "stop") + "data: [DONE]\n\n").encode()
            else:
                data = json.dumps(
                    dict(
                        **base,
                        object="chat.completion",
                        choices=[{"index": 0, "message": msg, "finish_reason": "stop"}],
                    )
                ).encode()
            self.send_response(200)
            self.send_header(
                "content-type", "text/event-stream" if body.get("stream") else "application/json"
            )
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        t = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
        t.start()
        try:
            monkeypatch.setenv("DATAAGENT_MODEL_URL", f"http://127.0.0.1:{server.server_port}/v1")
            monkeypatch.setenv("DATAAGENT_MODEL", "fixture")
            monkeypatch.setenv("DATAAGENT_MODEL_KEY", "loopback-only")
            monkeypatch.setenv("DATAAGENT_MODEL_REASONING_EFFORT", effort)
            assert model_plan("按区域看金额", SOURCE) == Plan(op="sum", field="金额", group="区域")
        finally:
            server.shutdown()
            t.join()
    assert len(exchanges) == 1
    assert exchanges[0].get("reasoning_effort") == (effort or None)
    assert ("reasoning_effort" in exchanges[0]) == bool(effort)
    prompt = json.dumps(exchanges[0]["messages"], ensure_ascii=False)
    assert "机密字段样本" not in prompt and "按区域看金额" in prompt
