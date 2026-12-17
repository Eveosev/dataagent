"""Same-origin authenticated audio socket, scoped to one local analysis and setting revision."""

import asyncio
import json
import secrets
import struct
import time
from contextlib import AsyncExitStack, suppress

from fastapi import WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from . import local_dictation
from .voice_gateway import VoiceError, decode, open_gateway
from .voice_stream import VoiceStream
from .workspace import Conflict, Missing


def check(session, token):
    with session.lock:
        if session.status in ("closed", "adopted") or session.voice_token != token:
            raise VoiceError("分析会话已变化，请重新开启连续对话。")
        session.touched = time.monotonic()
        session.validate_preview()


async def watch(session, token, revision):
    while True:
        await asyncio.sleep(0.5)
        session.ws.duplex.active(revision)
        await asyncio.to_thread(check, session, token)


async def o5_clock(stream):
    """Keep the model listening even during playback, permission prompts and local mute."""
    up = stream.up
    size = up.input_rate * 2
    deadline = time.monotonic() + 1
    while True:
        await asyncio.sleep(max(0, deadline - time.monotonic()))
        stream.check_active()
        # A disabled mic sends only padding. Its listen acknowledgement still matters.
        chunk = b"" if stream.muted else bytes(up.buffer[:size])
        del up.buffer[:size]
        await up.send_chunk(chunk.ljust(size, b"\0"), stream.epoch, muted=stream.muted)
        deadline = max(deadline + 1, time.monotonic() + 0.95)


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
                if stream.listener:
                    stream.listener.feed(data[8:])
                await stream.up.append(data[8:], stream.epoch)
            continue
        text = packet.get("text", "")
        if len(text) > 180_000:
            raise VoiceError("实时消息过大。")
        event = json.loads(text)
        kind = event["type"]
        if kind == "close":
            return "closed"
        if kind == "interrupt":
            await stream.interrupt(
                event["epoch"], event.get("played_ms", 0), event["reason"], event.get("response")
            )
        elif kind == "cut":
            await stream.cut(event.get("response"), event["played_ms"])
        elif kind == "ack":
            await stream.acknowledge(
                event.get("response"), event["played_ms"], event.get("phase", "progress")
            )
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
                if stream.listener:
                    stream.listener.reset()
            stream.trace("voice_mute", decision="暂停采音" if stream.muted else "恢复采音")
        elif kind == "image" and stream.up.video:
            raw = decode(event["data"], multiple=1, limit=128_000)
            if not raw.startswith(b"\xff\xd8") or not raw.endswith(b"\xff\xd9"):
                raise VoiceError("图表快照格式错误。")
            stream.up.image = event["data"]
            stream.trace("voice_chart", decision="已授权图表快照")
        else:
            raise VoiceError("实时控制事件无效。")


async def negotiate(stack, peer, config, video, dictation, guard):
    # No client media is valid before ready. A close or disconnect should also
    # release a queued provider session, without waiting for its handshake timer.
    opening = asyncio.create_task(
        stack.enter_async_context(open_gateway(config, video=video, dictation=dictation))
    )
    incoming = asyncio.create_task(peer.receive())
    watcher = asyncio.create_task(guard)
    jobs = (opening, incoming, watcher)
    try:
        done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
        if incoming in done:
            raise WebSocketDisconnect
        if watcher in done:
            watcher.result()
        return opening.result()
    finally:
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)


async def relay(peer, session, options):
    revision = options["revision"]
    video = options.get("video", False)
    sidecar = options.get("sidecar", False)
    local = options.get("local_dictation", False)
    if (
        options.get("type") != "start"
        or not isinstance(revision, str)
        or type(video) is not bool
        or type(sidecar) is not bool
        or type(local) is not bool
    ):
        raise VoiceError("实时连接请求无效。")
    config = session.ws.duplex.active(revision)
    if sidecar and config.protocol == "openai":
        raise VoiceError("该实时协议已接管听写，不能同时开启浏览器同步听写。")
    if video and config.protocol not in ("minicpm", "minicpm-legacy"):
        raise VoiceError("当前协议未开启图表图像能力。")
    if local and (
        sidecar or not config.is_o5 or not await asyncio.to_thread(local_dictation.available)
    ):
        raise VoiceError("本机中文听写不可用，请取消勾选后重试。")
    token = secrets.token_hex(16)

    def release():
        with session.lock:
            if session.voice_token == token:
                session.voice_input = session.voice_token = None

    async with AsyncExitStack() as stack:
        with session.lock:
            session.voice_token = token
            session.voice_input = None
            session.voice_connections += 1
            connection = f"M{session.voice_connections}"
        stack.callback(release)
        await asyncio.to_thread(check, session, token)
        try:
            provider = await negotiate(
                stack, peer, config, video, local or sidecar, watch(session, token, revision)
            )
        except VoiceError as exc:
            # VoiceError only carries a locally chosen message. Never log a provider frame.
            with session.lock:
                if session.voice_token == token and session.status not in ("closed", "adopted"):
                    session.record(
                        "voice_failed",
                        model_session_id=connection,
                        method=config.protocol,
                        voice_epoch=0,
                        reason=str(exc),
                    )
            raise
        await asyncio.to_thread(check, session, token)
        session.ws.duplex.active(revision)
        stream = VoiceStream(
            session,
            provider,
            peer,
            connection=connection,
            token=token,
            revision=revision,
            sidecar=sidecar,
            listener=local_dictation.Listener() if local else None,
        )
        stream.trace("voice_open", decision="已连接语音和图表" if video else "已连接语音")
        caps = provider.capabilities()
        if local:
            caps["route"] = "local_dictation"
        await stream.emit("ready", model_session_id=connection, **caps)
        jobs = [
            asyncio.create_task(task)
            for task in (listen(stream), stream.provider(), watch(session, token, revision))
        ]
        if provider.o5:
            jobs.append(asyncio.create_task(o5_clock(stream)))
        if stream.listener:
            jobs.append(asyncio.create_task(stream.listener.run(stream)))
        phase = "disconnected"
        try:
            done, _ = await asyncio.wait(jobs, return_when=asyncio.FIRST_COMPLETED)
            for job in done:
                if job.result() == "closed":
                    phase = "closed"
        finally:
            for task in jobs:
                task.cancel()
            await asyncio.gather(*jobs, return_exceptions=True)
            release()
            stream.trace("voice_close", phase=phase, decision="已结束本机语音通道")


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
