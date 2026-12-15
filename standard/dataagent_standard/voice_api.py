"""Same-origin authenticated audio socket, scoped to one local analysis and setting revision."""

import asyncio
import json
import secrets
import struct
import time
from contextlib import AsyncExitStack, suppress

from fastapi import WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from .voice_gateway import VoiceError, decode, open_gateway
from .voice_stream import VoiceStream
from .workspace import Conflict, Missing


def check(session, token):
    with session.lock:
        if session.status in ("closed", "adopted") or session.voice_token != token:
            raise VoiceError("分析会话已变化，请重新开启连续对话。")
        session.touched = time.monotonic()
        session.validate_preview()


async def watch(stream, token, revision):
    while True:
        await asyncio.sleep(0.5)
        stream.session.ws.duplex.active(revision)
        await asyncio.to_thread(check, stream.session, token)


async def listen(stream):
    last = 0
    last_time = -1
    while True:
        packet = await stream.peer.receive()
        if packet["type"] == "websocket.disconnect":
            return
        # Check even between periodic snapshot checks. Never forward to replaced settings.
        stream.check_active()
        if packet.get("bytes") is not None:
            data = packet["bytes"]
            if len(data) != 8 + stream.up.input_rate * 2 // 50:
                raise VoiceError("麦克风帧长度异常。")
            seq, timestamp = struct.unpack_from("<II", data)
            if seq <= last:
                stream.stale()
                continue
            if seq != last + 1 or timestamp < last_time:
                raise VoiceError("音频流不连续，请重新开启。")
            last, last_time = seq, timestamp
            if not stream.muted:
                await stream.up.append(data[8:], stream.epoch)
            continue
        text = packet.get("text", "")
        if len(text) > 180_000:
            raise VoiceError("实时消息过大。")
        event = json.loads(text)
        kind = event["type"]
        if kind == "close":
            return
        if kind == "interrupt":
            await stream.interrupt(
                event["epoch"], event.get("played_ms", 0), event["reason"], event.get("response")
            )
        elif kind == "cut":
            await stream.cut(event.get("response"), event["played_ms"])
        elif kind == "ack":
            if stream.output and stream.output.serial == event.get("response"):
                await stream.acknowledge(event["played_ms"])
        elif kind == "dictation" and stream.sidecar:
            if stream.muted or event.get("epoch") != stream.epoch:
                stream.stale()
                continue
            await stream.propose(event.get("text"))
        elif kind == "resolved":
            await stream.resolved(event["id"], event["op_id"])
        elif kind == "mute" and type(event["muted"]) is bool:
            stream.muted = event["muted"]
            if stream.muted:
                stream.up.buffer.clear()
            stream.trace("voice_mute", decision="暂停采音" if stream.muted else "恢复采音")
        elif kind == "image" and stream.up.video:
            raw = decode(event["data"], multiple=1, limit=128_000)
            if not raw.startswith(b"\xff\xd8") or not raw.endswith(b"\xff\xd9"):
                raise VoiceError("图表快照格式错误。")
            stream.up.image = event["data"]
            stream.trace("voice_chart", decision="已授权图表快照")
        else:
            raise VoiceError("实时控制事件无效。")


async def negotiate(stack, peer, config, video):
    # No client media is valid before ready. A close or disconnect should also
    # release a queued provider session, without waiting for its handshake timer.
    opening = asyncio.create_task(stack.enter_async_context(open_gateway(config, video=video)))
    incoming = asyncio.create_task(peer.receive())
    try:
        done, _ = await asyncio.wait((opening, incoming), return_when=asyncio.FIRST_COMPLETED)
        if incoming in done:
            raise WebSocketDisconnect
        return opening.result()
    finally:
        for job in (opening, incoming):
            job.cancel()
        await asyncio.gather(opening, incoming, return_exceptions=True)


async def relay(peer, session, options):
    revision = options["revision"]
    video = options.get("video", False)
    sidecar = options.get("sidecar", False)
    if (
        options.get("type") != "start"
        or not isinstance(revision, str)
        or type(video) is not bool
        or type(sidecar) is not bool
    ):
        raise VoiceError("实时连接请求无效。")
    config = session.ws.duplex.active(revision)
    if sidecar and config.protocol == "openai":
        raise VoiceError("该实时协议已接管听写，不能同时开启浏览器同步听写。")
    if video and config.protocol not in ("minicpm", "minicpm-legacy"):
        raise VoiceError("当前协议未开启图表图像能力。")
    token = secrets.token_hex(16)
    with session.lock:
        session.voice_token = token
        session.voice_input = None
    await asyncio.to_thread(check, session, token)
    async with AsyncExitStack() as stack:
        provider = await negotiate(stack, peer, config, video)
        await asyncio.to_thread(check, session, token)
        session.ws.duplex.active(revision)
        stream = VoiceStream(
            session, provider, peer, token=token, revision=revision, sidecar=sidecar
        )
        stream.trace("voice_open", decision="已连接语音和图表" if video else "已连接语音")
        await stream.emit("ready", **provider.capabilities())
        jobs = [
            asyncio.create_task(task)
            for task in (listen(stream), stream.provider(), watch(stream, token, revision))
        ]
        try:
            done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            for job in done:
                job.result()
        finally:
            for task in jobs:
                task.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            with session.lock:
                if session.voice_token == token:
                    session.voice_input = session.voice_token = None
            stream.trace("voice_close", decision="已释放语音连接")


async def voice_socket(peer: WebSocket, sid, cookie, secret):
    protocol = "https" if peer.url.scheme == "wss" else "http"
    if (
        peer.headers.get("origin") != f"{protocol}://{peer.url.netloc}"
        or peer.headers.get("sec-fetch-site") == "cross-site"
        or not secrets.compare_digest(peer.cookies.get(cookie, "").encode(), secret.encode())
    ):
        await peer.close(code=1008)
        return
    await peer.accept()
    error = None
    try:
        session = peer.app.state.analysis.get(sid)
        async with asyncio.timeout(6):
            raw = await peer.receive_text()
            if len(raw) > 1024:
                raise VoiceError("实时请求过大。")
            options = json.loads(raw)
        await relay(peer, session, options)
    except (VoiceError, Conflict, Missing) as exc:
        error = str(exc)
    except WebSocketDisconnect:
        return
    except (
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        TimeoutError,
        RecursionError,
        RuntimeError,
        OSError,
    ):
        error = "语音配置或连接发生变化，请检查实时服务并重新连接。"
    finally:
        if peer.client_state == WebSocketState.CONNECTED:
            with suppress(WebSocketDisconnect, RuntimeError, OSError):
                if error:
                    await peer.send_json({"type": "error", "message": error})
                await peer.close(code=1008 if error else 1000)
