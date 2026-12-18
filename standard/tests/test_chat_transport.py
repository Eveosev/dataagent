"""Exercise the HTTP wire against a local provider. No live model or credentials."""

import json
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread

import pytest

from dataagent_standard import chat_transport
from dataagent_standard.chat_transport import chat, chat_probe, stream_chat
from dataagent_standard.model_settings import Connection
from dataagent_standard.planner import Clarify

KEY = "test-only-never-log"
MESSAGES = [{"role": "system", "content": "系统"}, {"role": "user", "content": "测试问题"}]
ANSWER = '{"choices":[{"message":{"content":"回答"},"finish_reason":"stop"}]}'
SSE = "text/event-stream; charset=utf-8"


@pytest.fixture
def provider():
    replies = []
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((self.path, self.headers, request))
            reply = replies.pop(0)
            if callable(reply):
                reply(self)
                return
            status, body, *types = reply
            self.send_response(status)
            self.send_header("Content-Type", types[0] if types else "application/json")
            self.send_header("Content-Length", str(len(body.encode())))
            if status == 307:
                self.send_header("Location", "/untrusted")
            self.end_headers()
            self.wfile.write(body.encode())

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        connection = Connection(
            base_url=f"http://127.0.0.1:{server.server_port}/v1/chat/completions/",
            model="fixture",
            api_key=KEY,
        )
        try:
            yield connection, replies, calls
        finally:
            server.shutdown()
            thread.join()


def test_openai_sse_content_only_and_minimal_request(provider):
    connection, replies, calls = provider
    body = (
        ": heartbeat\r\n\r\n"
        'data: {"choices":[{"delta":{"role":"assistant","content":null}}]}\r\n\r\n'
        'data: {"choices":[{"delta":{"reasoning_content":"ignore"}}]}\n\n'
        'data: {"choices":[{"index":0,"delta":{"content":"答"}}]}\n\n'
        'data: {"choices":[{"delta":{"content":" 复"}}]}\n\n'
        'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
        'data: {"choices":[],"usage":{}}\n\n'
        "data: [DONE]\n\n"
    )
    replies.append((200, body, SSE))
    assert chat(connection, MESSAGES) == "答 复"
    ((path, headers, sent),) = calls
    assert path == "/v1/chat/completions"
    assert headers["Authorization"] == "Bearer " + KEY
    assert headers.get_content_type() == "application/json"
    assert sent == {"messages": MESSAGES, "model": "fixture", "stream": True}


@pytest.mark.parametrize("stream", [False, True])
def test_responses_endpoint_only_accepts_completed_text_and_does_not_store(provider, stream):
    from dataagent_standard.planner import complete

    connection, replies, calls = provider
    target = Connection(
        base_url=connection.base_url + "/responses/",
        api_key=KEY,
        model="fixture",
        reasoning_effort="high",
    )
    result = {
        "status": "completed",
        "output": [
            {"type": "reasoning", "summary": [{"text": "internal"}]},
            {
                "type": "message",
                "role": "assistant",
                "status": "completed",
                "content": [{"type": "output_text", "text": "完成"}],
            },
        ],
    }
    if stream:
        event = json.dumps({"type": "response.completed", "response": result})
        reply = (
            200,
            'data: {"type":"response.output_text.delta","delta":"片段"}\n\n'
            + "data: "
            + event
            + "\n\n",
            SSE,
        )
    else:
        reply = (200, json.dumps(result))
    replies.extend([reply, reply, reply])
    assert chat(target, MESSAGES, stream=stream) == "完成"
    assert complete(target, "计划") == "完成"
    assert chat_probe(target.model_copy(update={"reasoning_effort": ""})) == "完成"
    for path, headers, body in calls:
        assert path == "/v1/responses" and headers["Authorization"] == "Bearer " + KEY
        assert (
            body["store"] is False and body["model"] == "fixture" and "reasoning_effort" not in body
        )
        assert "messages" not in body
    assert calls[0][2]["input"] == MESSAGES and calls[0][2]["stream"] is stream
    assert calls[1][2]["input"] == [{"role": "user", "content": "计划"}]
    assert calls[0][2]["reasoning"] == calls[1][2]["reasoning"] == {"effort": "high"}
    assert "reasoning" not in calls[2][2]


def test_responses_rejects_incomplete_tool_and_refusal_output(provider):
    connection, replies, calls = provider
    target = Connection(base_url=connection.base_url + "/responses", model="fixture")
    replies.append(
        (200, 'data: {"type":"response.output_text.delta","delta":"not final"}\n\n', SSE)
    )
    msg = {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "output_text", "text": "partial"}],
    }
    for status, output in (
        ("incomplete", [msg]),
        ("completed", [msg, {"type": "function_call"}]),
        ("completed", [dict(msg, content=[{"type": "refusal", "text": "no"}])]),
        ("completed", [dict(msg, status="incomplete")]),
        ("completed", [msg, msg]),
    ):
        replies.append((200, json.dumps({"status": status, "output": output})))
    for _ in range(len(replies)):
        with pytest.raises(Clarify):
            chat(target, MESSAGES)
    assert len(calls) == 6


def test_keyless_json_for_streaming_request_nonstreaming_and_probe(provider):
    connection, replies, calls = provider
    keyless = connection.model_copy(update={"api_key": ""})
    replies.extend([(200, ANSWER)] * 3)
    assert chat(keyless, MESSAGES) == "回答"
    assert chat(keyless, MESSAGES, stream=False) == "回答"
    assert chat_probe(keyless) == "回答"
    assert all("Authorization" not in headers for _, headers, _ in calls)
    assert calls[1][2]["stream"] is False
    assert calls[2][2]["messages"] == [{"role": "user", "content": "连接测试。请只回复 OK。"}]


def test_reasoning_effort_preserved_on_stream_retry_and_unsupported_error_is_explicit(provider):
    connection, replies, calls = provider
    connection = connection.model_copy(update={"reasoning_effort": "high"})
    replies.extend(
        [(400, '{"error":{"param":"stream","code":"unsupported_parameter"}}'), (200, ANSWER)]
    )
    assert chat_probe(connection) == "回答"
    assert [req["reasoning_effort"] for _, _, req in calls] == ["high", "high"]
    assert [req["stream"] for _, _, req in calls] == [True, False]
    replies.append((400, json.dumps({"error": {"param": "reasoning_effort", "message": KEY}})))
    with pytest.raises(Clarify, match="推理强度") as exc:
        chat(connection, MESSAGES)
    assert KEY not in str(exc.value) and len(calls) == 3


@pytest.mark.parametrize("effort", ["minimal", "xhigh", "max"])
def test_keyless_extended_efforts_use_the_configured_openai_endpoint(provider, effort):
    from dataagent_standard.planner import complete

    connection, replies, calls = provider
    connection = connection.model_copy(update={"api_key": "", "reasoning_effort": effort})
    replies.append((200, ANSWER))
    assert complete(connection, "固定测试") == "回答"
    ((path, headers, body),) = calls
    assert path == "/v1/chat/completions" and "Authorization" not in headers
    assert body["reasoning_effort"] == effort


@pytest.mark.parametrize(
    "status,rejection",
    [
        (400, '{"error":{"message":"streaming is not supported"}}'),
        (422, '{"error":{"param":"stream","code":"unsupported_parameter"}}'),
        (400, '{"detail":"当前模型不支持流式输出"}'),
        (400, '{"message":"stream=true is not supported"}'),
    ],
)
def test_retry_only_once_after_explicit_stream_rejection(provider, status, rejection):
    connection, replies, calls = provider
    replies.extend([(status, rejection), (200, ANSWER)])
    assert chat(connection, MESSAGES) == "回答"
    assert [req for _, _, req in calls] == [
        {"messages": MESSAGES, "model": "fixture", "stream": stream} for stream in (True, False)
    ]


@pytest.mark.parametrize(
    "status,body,content_type",
    [
        (307, KEY, "text/plain"),
        (401, KEY, "text/plain"),
        (429, "streaming unsupported", "text/plain"),
        (400, "unsupported model for upstream", "text/plain"),
        (422, "stream enabled but invalid model", "text/plain"),
        (422, '{"message":"invalid input","input":"streaming unsupported"}', "application/json"),
        (200, r'{"choices":[{"message":{"content":"\ud800"}}]}', "application/json"),
        (200, '{"choices":[{"message":{"content":"ok","tool_calls":[{}]}}]}', "application/json"),
        (
            200,
            '{"choices":[{"message":{"content":"partial"},"finish_reason":"length"}]}',
            "application/json",
        ),
        (200, "broken-json", "application/json"),
        (200, 'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n', SSE),
        (200, 'data: {"error":{"message":"private"}}\n\ndata: [DONE]\n\n', SSE),
        (200, 'data: {"choices":[{"delta":{"tool_calls":[{}]}}]}\n\ndata: [DONE]\n\n', SSE),
    ],
)
def test_no_redirect_unsafe_retry_partial_action_or_error_echo(
    provider, status, body, content_type
):
    connection, replies, calls = provider
    replies.extend([(status, body, content_type), (200, ANSWER)])
    with pytest.raises(Clarify) as caught:
        chat(connection, MESSAGES)
    assert len(calls) == 1
    for private in (KEY, "private", "partial", connection.base_url, "测试问题"):
        assert private not in str(caught.value)


def test_rejected_stream_fallback_is_not_retried(provider):
    connection, replies, calls = provider
    replies.extend([(400, "streaming unsupported")] * 2)
    with pytest.raises(Clarify):
        chat(connection, MESSAGES)
    assert len(calls) == 2


@pytest.mark.parametrize("content_type", [SSE, "application/json"])
def test_response_byte_limit(provider, monkeypatch, content_type):
    connection, replies, _ = provider
    monkeypatch.setattr(chat_transport, "MAX_RESPONSE_BYTES", 32)
    replies.append((200, ANSWER, content_type))
    with pytest.raises(Clarify):
        chat(connection, MESSAGES)


def test_cancel_before_send_and_during_stalled_stream(provider):
    connection, replies, calls = provider
    cancel, started, release = Event(), Event(), Event()

    def stall(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", SSE)
        handler.end_headers()
        handler.wfile.write(b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n')
        started.set()
        release.wait(4)

    cancel.set()
    with pytest.raises(Clarify, match="停止"):
        chat(connection, MESSAGES, cancel=cancel)
    assert not calls
    cancel.clear()
    replies.append(stall)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(chat, connection, MESSAGES, cancel=cancel)
        try:
            assert started.wait(1)
            cancel.set()
            with pytest.raises(Clarify, match="停止"):
                future.result(timeout=1)
        finally:
            release.set()
    assert len(calls) == 1


def test_timeout_before_headers_is_sanitized(provider, monkeypatch):
    connection, replies, calls = provider
    release = Event()
    replies.append(lambda handler: release.wait(3))
    monkeypatch.setattr(chat_transport, "TIMEOUT", 0.2)
    try:
        with pytest.raises(Clarify, match="超时"):
            chat(connection, MESSAGES)
    finally:
        release.set()
    assert len(calls) == 1


def test_chunked_sse_multibyte_boundaries_and_multiline_data(provider):
    connection, replies, _ = provider

    def send_chunks(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", SSE)
        handler.send_header("Transfer-Encoding", "chunked")
        handler.end_headers()
        body = (
            'data: {"choices":\ndata: [{"delta":{"content":"营业额"}}]}\n\ndata: [DONE]\n\n'
        ).encode()
        cut = body.index("业".encode()) + 1
        for chunk in (body[:cut], body[cut:]):
            handler.wfile.write(f"{len(chunk):x}\r\n".encode() + chunk + b"\r\n")
        handler.wfile.write(b"0\r\n\r\n")

    replies.append(send_chunks)
    assert chat(connection, MESSAGES) == "营业额"


def response_completed(text):
    message = {
        "type": "message",
        "role": "assistant",
        "content": [{"type": "output_text", "text": text}],
    }
    return {"status": "completed", "output": [message]}


def data(event):
    return "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"


@pytest.mark.parametrize("responses", [False, True])
def test_stream_chat_yields_before_completion_and_preserves_spacing(provider, responses):
    connection, replies, calls = provider
    release = Event()
    if responses:
        connection = connection.model_copy(update={"base_url": connection.base_url + "/responses"})
        first = data({"type": "response.reasoning_text.delta", "delta": "internal"})
        first += data({"type": "response.output_text.delta", "delta": " 早"})
        last = data({"type": "response.output_text.delta", "delta": "\n安"})
        last += data({"type": "response.completed", "response": response_completed(" 早\n安!")})
    else:
        first = data({"choices": [{"delta": {"reasoning_content": "internal"}}]})
        first += data({"choices": [{"delta": {"content": " 早"}}]})
        last = data({"choices": [{"delta": {"content": "\n安"}}]})
        last += data({"choices": [{"delta": {"content": "!"}, "finish_reason": "stop"}]})
        last += "data: [DONE]\n\n"

    def delayed(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", SSE)
        handler.end_headers()
        handler.wfile.write(first.encode())
        assert release.wait(3)
        handler.wfile.write(last.encode())

    replies.append(delayed)
    answer = stream_chat(connection, MESSAGES)
    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            assert pool.submit(next, answer).result(timeout=1) == " 早"
        finally:
            release.set()
    assert list(answer) == ["\n安", "!"]
    assert len(calls) == 1 and calls[0][2]["stream"] is True
    if responses:
        assert calls[0][2]["store"] is False


@pytest.mark.parametrize("responses", [False, True])
def test_stream_chat_explicit_rejection_retries_as_json_once(provider, responses):
    connection, replies, calls = provider
    body = ANSWER
    if responses:
        connection = connection.model_copy(update={"base_url": connection.base_url + "/responses"})
        body = json.dumps(response_completed("回答"))
    replies.extend([(422, "streaming unsupported"), (200, body)])
    assert list(stream_chat(connection, MESSAGES)) == ["回答"]
    assert [payload["stream"] for _, _, payload in calls] == [True, False]


def test_stream_chat_cancel_interrupts_stalled_body_and_closes_socket(provider):
    connection, replies, calls = provider
    cancel, closed = Event(), Event()

    def stall(handler):
        handler.send_response(200)
        handler.send_header("Content-Type", SSE)
        handler.end_headers()
        handler.wfile.write(data({"choices": [{"delta": {"content": "正在输出"}}]}).encode())
        handler.connection.settimeout(3)
        if not handler.connection.recv(1):
            closed.set()

    replies.append(stall)
    answer = stream_chat(connection, MESSAGES, cancel=cancel)
    assert next(answer) == "正在输出"
    with ThreadPoolExecutor(max_workers=1) as pool:
        blocked = pool.submit(next, answer)
        cancel.set()
        with pytest.raises(Clarify, match="停止"):
            blocked.result(timeout=1)
    assert closed.wait(1)
    assert len(calls) == 1


def test_stream_chat_cancel_during_connect_does_not_send_when_socket_becomes_ready(
    provider, monkeypatch
):
    connection, _, calls = provider
    started, cancel, release, closed = Event(), Event(), Event(), Event()

    class DelayedConnection(chat_transport.HTTPConnection):
        def connect(self):
            started.set()
            assert release.wait(3)
            super().connect()

        def close(self):
            if self.sock:
                closed.set()
            super().close()

    monkeypatch.setattr(chat_transport, "HTTPConnection", DelayedConnection)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(next, stream_chat(connection, MESSAGES, cancel=cancel))
        try:
            assert started.wait(1)
            cancel.set()
            with pytest.raises(Clarify, match="停止"):
                future.result(timeout=1)
        finally:
            release.set()
    assert closed.wait(1) and not calls


@pytest.mark.parametrize("responses", [False, True])
def test_stream_chat_partial_failure_is_not_final_or_replayed(provider, responses):
    connection, replies, calls = provider
    if responses:
        connection = connection.model_copy(update={"base_url": connection.base_url + "/responses"})
        body = data({"type": "response.output_text.delta", "delta": "片段"})
        body += data({"type": "response.completed", "response": response_completed("冲突")})
    else:
        body = data({"choices": [{"delta": {"content": "片段"}}]})
        body += data({"error": {"message": KEY}})
    replies.append((200, body, SSE))
    answer = stream_chat(connection, MESSAGES)
    assert next(answer) == "片段"
    with pytest.raises(Clarify) as error:
        next(answer)
    assert KEY not in str(error.value)
    assert len(calls) == 1


def test_stream_chat_bounds_before_publishing_and_sanitizes_http_errors(provider, monkeypatch):
    connection, replies, calls = provider
    monkeypatch.setattr(chat_transport, "_MAX_TEXT", 2)
    body = data({"choices": [{"delta": {"content": "回答"}}]})
    body += data({"choices": [{"delta": {"content": "超限"}, "finish_reason": "stop"}]})
    replies.extend([(200, body, SSE), (401, KEY)])
    answer = stream_chat(connection, MESSAGES)
    assert next(answer) == "回答"
    with pytest.raises(Clarify):
        next(answer)
    with pytest.raises(Clarify, match="401") as error:
        list(stream_chat(connection, MESSAGES))
    assert KEY not in str(error.value) and len(calls) == 2
