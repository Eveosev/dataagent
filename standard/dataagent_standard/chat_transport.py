"""Bounded, text-only OpenAI Chat Completions transport for live analysis."""

import json
import re
import socket
from contextlib import suppress
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from threading import Event, Thread
from time import monotonic
from urllib.parse import urlsplit

from .model_settings import Connection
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


def _stream_rejected(response):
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
        if error.get("param") == "stream" and error.get("code") in (
            "unsupported_parameter",
            "unsupported_value",
        ):
            return True
        error = error.get("message") or error.get("detail")
    if not isinstance(error, str):
        return False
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


def _read(response):
    if response.length is not None and response.length > MAX_RESPONSE_BYTES:
        raise Clarify(_INVALID)
    if response.headers.get_content_type() == "text/event-stream":
        parts = []
        stopped = False
        for raw in _sse_events(response):
            if raw.strip() == b"[DONE]":
                break
            delta, finish = _content(raw, "delta")
            if stopped and delta:
                raise Clarify(_INVALID)
            stopped |= finish
            parts.append(delta)
        else:
            if not stopped:
                raise Clarify(_INVALID)
        text = "".join(parts)
    else:
        raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES or response.length:
            raise Clarify(_INVALID)
        text, _ = _content(raw, "message")
    if not text.strip() or len(text) > _MAX_TEXT:
        raise Clarify(_INVALID)
    text.encode("utf-8")  # Reject unpaired JSON surrogates before returning to the UI.
    return text.strip()


def _request(connection, messages, stream, cancel, deadline):
    url = urlsplit(connection.base_url)
    headers = {"Content-Type": "application/json"}
    if connection.api_key:
        headers["Authorization"] = f"Bearer {connection.api_key}"
    body = json.dumps(
        {"model": connection.model, "messages": messages, "stream": stream},
        ensure_ascii=False,
        allow_nan=False,
    ).encode()
    # Connection validates the scheme and restricts plaintext to loopback addresses.
    # http.client never forwards credentials or the body to a redirect target.
    transport = HTTPSConnection if url.scheme == "https" else HTTPConnection
    conn = transport(url.hostname, url.port, timeout=max(0.05, deadline - monotonic()))
    done = Event()
    try:
        conn.connect()
        _check(cancel, deadline)
        Thread(target=_watch, args=(conn.sock, done, cancel, deadline), daemon=True).start()
        conn.request("POST", url.path + "/chat/completions", body=body, headers=headers)
        with conn.getresponse() as response:
            if response.status == 200:
                return _read(response)
            if stream and response.status in (400, 422) and _stream_rejected(response):
                return None
            if response.status in (401, 403):
                raise Clarify("模型服务拒绝访问，请检查 API Key 和模型权限")
            if response.status == 404:
                raise Clarify("未找到模型接口，请检查 API 地址与模型名称")
            if response.status == 429:
                raise Clarify("模型服务限流或额度不足，请稍后重试")
            raise Clarify("模型服务未接受请求，请检查 API 地址与模型配置")
    finally:
        done.set()
        conn.close()


def chat(
    connection: Connection,
    messages: list[dict],
    *,
    cancel: Event | None = None,
    stream: bool = True,
) -> str:
    """Return only completed assistant text. The caller validates its meaning."""
    deadline = monotonic() + TIMEOUT
    try:
        _check(cancel, deadline)
        answer = _request(connection, messages, stream, cancel, deadline)
        _check(cancel, deadline)
        if answer is None:  # Explicit stream rejection before generation only.
            answer = _request(connection, messages, False, cancel, deadline)
            _check(cancel, deadline)
        return answer
    except TimeoutError:
        raise Clarify(_TIMEOUT) from None
    except Clarify:
        _check(cancel, deadline)
        raise
    except (OSError, HTTPException, ValueError, TypeError, RecursionError):
        _check(cancel, deadline)
        raise Clarify("无法读取模型回答，请检查网络或接口兼容性") from None


def chat_probe(connection: Connection) -> str:
    return chat(connection, [{"role": "user", "content": "连接测试。请只回复 OK。"}])
