"""Bounded, text-only OpenAI Chat Completions and Responses transport."""

import json
import re
import socket
import ssl
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from threading import Event, Thread
from time import monotonic
from urllib.parse import urlsplit

from .model_settings import EFFORT_ERROR, Connection, parameter_error
from .planner import Clarify

TIMEOUT = 35
MAX_RESPONSE_BYTES = 1 << 20
_MAX_TEXT = 16_384
_INVALID = "模型未返回有效内容，请检查接口兼容性"
_TIMEOUT = "模型请求超时，请检查网络或稍后重试"


def _check(cancel, deadline):
    if cancel is not None and cancel.is_set():
        raise Clarify("已停止接收模型回答") from None
    if monotonic() >= deadline:
        raise Clarify(_TIMEOUT) from None


def _watch(sock, done, cancel, deadline):
    # A quiet provider may block inside getresponse() or readline() indefinitely.
    # Shutdown only this request's socket, even for HTTP/1.0 connection-close bodies.
    while not done.wait(0.05):
        if monotonic() >= deadline or (cancel is not None and cancel.is_set()):
            with suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
            return


@contextmanager
def _connected(conn, cancel, deadline):
    # Use the watchdog thread for DNS and TLS too. A pending connect cannot always be
    # interrupted. If it finishes after cancellation it closes without sending a body.
    ready, done = Event(), Event()
    failure = None

    def connect_and_watch():
        nonlocal failure
        try:
            conn.connect()
            sock = conn.sock
        except Exception as exc:  # noqa: BLE001 - re-raised in the requesting thread.
            failure = exc
        ready.set()
        if done.is_set():
            conn.close()
        elif failure is None:
            _watch(sock, done, cancel, deadline)

    Thread(target=connect_and_watch, daemon=True).start()
    try:
        while not ready.wait(0.05):
            _check(cancel, deadline)
        _check(cancel, deadline)
        if failure is not None:
            raise failure
        yield
    finally:
        done.set()
        if ready.is_set():
            conn.close()


def _stream_rejected(response, effort):
    detail = response.read(8193)
    if len(detail) > 8192:
        return False
    try:
        error = json.loads(detail)
    except ValueError:
        error = detail.decode("utf-8", errors="replace")
    # Look only at the provider error. Validation responses can echo unrelated input.
    if isinstance(error, dict):
        error = error.get("error", error)
    if isinstance(error, dict):
        if effort and error.get("param") in ("reasoning_effort", "reasoning.effort", "reasoning"):
            raise Clarify(EFFORT_ERROR)
        if error.get("param") == "stream" and error.get("code") in (
            "unsupported_parameter",
            "unsupported_value",
        ):
            return True
        error = error.get("message") or error.get("detail")
    if not isinstance(error, str):
        return False
    if effort and re.search(r"reasoning[._]effort", error, re.IGNORECASE):
        raise Clarify(EFFORT_ERROR)
    message = re.sub(r"""['"`]""", "", error.lower())
    return (
        re.search(
            r"\bstream(?:ing)?\b(?:=true)? (?:is )?(?:not supported|unsupported|disabled|must be false)"
            r"|(?:unsupported|does not support) (?:parameter[: ]+)?stream(?:ing)?\b"
            r"|不支持(?:流式|stream)",
            message,
        )
        is not None
    )


def _content(raw, key):
    event = json.loads(raw)
    if not isinstance(event, dict) or event.get("error"):
        raise Clarify(_INVALID)
    choices = event.get("choices")
    if choices == [] and key == "delta":
        return "", False  # A usage-only event.
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise Clarify(_INVALID)
    choice = choices[0]
    message = choice.get(key)
    finish = choice.get("finish_reason")
    if (
        choice.get("index", 0) != 0
        or finish not in (None, "stop")
        or not isinstance(message, dict)
        or message.get("tool_calls")
        or message.get("function_call")
        or message.get("refusal")
    ):
        raise Clarify(_INVALID)
    text = message.get("content")
    if text is not None and not isinstance(text, str):
        raise Clarify(_INVALID)
    return text or "", finish == "stop"


def _sse_events(response):
    remaining = MAX_RESPONSE_BYTES
    data = []
    while True:
        line = response.readline(remaining + 1)
        remaining -= len(line)
        if remaining < 0:
            raise Clarify(_INVALID)
        field = line.rstrip(b"\r\n")
        if field.startswith(b"data:"):
            data.append(field[5:].lstrip(b" "))
        elif not field and data:
            yield b"\n".join(data)
            data.clear()
        if not line:
            return


def _response_message(result):
    """Only one completed assistant message is usable as a plan or a live action."""
    if not isinstance(result, dict) or result.get("status") != "completed" or result.get("error"):
        raise Clarify(_INVALID)
    output = result.get("output")
    if not isinstance(output, list) or any(not isinstance(i, dict) for i in output):
        raise Clarify(_INVALID)
    messages = [item for item in output if item.get("type") != "reasoning"]
    if len(messages) != 1:
        raise Clarify(_INVALID)
    message = messages[0]
    content = message.get("content")
    if (
        message.get("type") != "message"
        or message.get("role") != "assistant"
        or message.get("status", "completed") != "completed"
        or not isinstance(content, list)
    ):
        raise Clarify(_INVALID)
    parts = []
    for part in content:
        if (
            not isinstance(part, dict)
            or part.get("type") != "output_text"
            or not isinstance(part.get("text"), str)
        ):
            raise Clarify(_INVALID)
        parts.append(part["text"])
    return "".join(parts)


def _response_stream(response, incremental):
    # The UI may preview deltas. Structured callers only use the completed message.
    preview = []
    for raw in _sse_events(response):
        event = json.loads(raw)
        if not isinstance(event, dict) or event.get("error"):
            raise Clarify(_INVALID)
        kind = event.get("type")
        if kind in ("error", "response.failed", "response.incomplete"):
            raise Clarify(_INVALID)
        if incremental and kind == "response.output_text.delta":
            delta = event.get("delta")
            if not isinstance(delta, str):
                raise Clarify(_INVALID)
            preview.append(delta)
            yield delta
        if kind == "response.completed":
            final = _response_message(event.get("response"))
            prefix = "".join(preview)
            if not final.startswith(prefix):
                raise Clarify(_INVALID)
            yield final[len(prefix) :]
            return
    raise Clarify(_INVALID)


def _read(response, *, responses, incremental):
    if response.length is not None and response.length > MAX_RESPONSE_BYTES:
        raise Clarify(_INVALID)
    event_stream = response.headers.get_content_type() == "text/event-stream"
    if event_stream and responses:
        yield from _response_stream(response, incremental)
    elif event_stream:
        stopped = False
        for raw in _sse_events(response):
            if raw.strip() == b"[DONE]":
                break
            delta, finish = _content(raw, "delta")
            if stopped and delta:
                raise Clarify(_INVALID)
            stopped |= finish
            yield delta
        else:
            if not stopped:
                raise Clarify(_INVALID)
    else:
        raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES or response.length:
            raise Clarify(_INVALID)
        yield _response_message(json.loads(raw)) if responses else _content(raw, "message")[0]


def _request(connection, messages, stream, cancel, deadline, incremental):
    url = urlsplit(connection.endpoint())
    headers = {"Content-Type": "application/json"}
    if connection.api_key:
        headers["Authorization"] = f"Bearer {connection.api_key}"
    payload = {"model": connection.model, "stream": stream}
    if connection.uses_responses:
        payload.update(input=messages, store=False)
        if connection.reasoning_effort:
            payload["reasoning"] = {"effort": connection.reasoning_effort}
    else:
        payload["messages"] = messages
        if connection.reasoning_effort:
            payload["reasoning_effort"] = connection.reasoning_effort
    body = json.dumps(
        payload,
        ensure_ascii=False,
        allow_nan=False,
    ).encode()
    # Connection validates the scheme and restricts plaintext to loopback addresses.
    # http.client never forwards credentials or the body to a redirect target.
    transport = HTTPSConnection if url.scheme == "https" else HTTPConnection
    conn = transport(url.hostname, url.port, timeout=max(0.05, deadline - monotonic()))
    with _connected(conn, cancel, deadline):
        conn.request("POST", url.path, body=body, headers=headers)
        with conn.getresponse() as response:
            if response.status == 200:
                length = 0
                nonblank = False
                for delta in _read(
                    response, responses=connection.uses_responses, incremental=incremental
                ):
                    _check(cancel, deadline)
                    if not delta:
                        continue
                    length += len(delta)
                    if length > _MAX_TEXT:
                        raise Clarify(_INVALID)
                    delta.encode("utf-8")  # Reject unpaired JSON surrogates before display.
                    nonblank |= bool(delta.strip())
                    yield delta
                    _check(cancel, deadline)
                if not nonblank:
                    raise Clarify(_INVALID)
                return False
            if response.status in (400, 422):
                if _stream_rejected(response, connection.reasoning_effort) and stream:
                    return True
                raise Clarify(
                    f"{parameter_error(connection.reasoning_effort)}（HTTP {response.status}）"
                )
            # Never echo provider bodies, URLs, headers, or model input in user-visible errors.
            message = {
                401: "模型服务未通过身份验证，请检查 API 密钥。",
                403: "没有使用该模型的权限，请核对账号和模型名称。",
                404: "未找到模型或接口，请核对服务地址和模型名称。",
                405: "接口不接受此请求，请核对服务地址。",
                408: "模型服务等待超时，请稍后重试。",
                413: "模型服务拒绝了过大的请求，请缩短输入。",
                429: "模型服务限流或额度不足，请稍后重试。",
                504: "模型服务响应超时，请稍后重试。",
            }.get(response.status)
            if not message:
                message = (
                    "模型服务暂时不可用，请稍后重试。"
                    if response.status >= 500
                    else "模型服务未接受请求，请核对服务地址。"
                )
            raise Clarify(f"{message}（HTTP {response.status}）")


def _exchange(connection, messages, cancel, stream, timeout, *, incremental):
    deadline = monotonic() + (
        timeout if timeout is not None else (90 if connection.reasoning_effort else TIMEOUT)
    )
    try:
        _check(cancel, deadline)
        retry = yield from _request(connection, messages, stream, cancel, deadline, incremental)
        _check(cancel, deadline)
        if retry:  # Explicit stream rejection before generation only.
            yield from _request(connection, messages, False, cancel, deadline, incremental)
            _check(cancel, deadline)
    except TimeoutError:
        raise Clarify(_TIMEOUT) from None
    except Clarify:
        _check(cancel, deadline)
        raise
    except ssl.SSLCertVerificationError:
        raise Clarify("模型服务的 HTTPS 证书无法验证，请检查证书和服务地址。") from None
    except socket.gaierror:
        raise Clarify("无法解析模型服务域名，请检查地址和网络。") from None
    except ConnectionRefusedError:
        raise Clarify("模型服务拒绝连接，请检查服务是否启动以及端口是否正确。") from None
    except (OSError, HTTPException, ValueError, TypeError, RecursionError):
        _check(cancel, deadline)
        raise Clarify("无法读取模型回答，请检查网络或接口兼容性") from None


def stream_chat(
    connection: Connection,
    messages: list[dict],
    *,
    cancel: Event | None = None,
    timeout: float = 90,
) -> Iterator[str]:
    """Yield display text. Only normal exhaustion confirms a complete reply."""
    yield from _exchange(connection, messages, cancel, True, timeout, incremental=True)


def chat(
    connection: Connection,
    messages: list[dict],
    *,
    cancel: Event | None = None,
    stream: bool = True,
    timeout: float | None = None,
) -> str:
    """Return only completed assistant text. The caller validates its meaning."""
    chunks = _exchange(connection, messages, cancel, stream, timeout, incremental=False)
    return "".join(chunks).strip()


def chat_probe(connection: Connection) -> str:
    return chat(connection, [{"role": "user", "content": "连接测试。请只回复 OK。"}])
