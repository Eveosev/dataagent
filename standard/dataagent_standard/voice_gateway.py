"""Wire protocols for SkyLive. Only a trusted local host sees the upstream key."""

import asyncio
import base64
import binascii
import json
import sys
from array import array
from contextlib import asynccontextmanager, suppress

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus, WebSocketException

from . import voice_o5
from .duplex_settings import DuplexConnection, VoiceError
from .model_settings import EFFORT_ERROR

TOOL = {
    "type": "function",
    "name": "analyze_view",
    "description": "复述刚刚听到的一个完整数据分析问题，交给工作台校验和预览。保留原始指代、数值与限定词。",
    "parameters": {
        "type": "object",
        "properties": {"question": {"type": "string", "description": "用户刚说的完整问题"}},
        "required": ["question"],
        "additionalProperties": False,
    },
}
_INSTRUCTIONS = (
    "你是数据分析工作台的中文语音助手。对用户刚说的分析问题只调用一次 analyze_view，"
    "保留原话，不补数值、地名或字段。不能写入、采用、导出或执行代码。"
    "没有工具结果时不要讲解数据。收到工具结果后仅按结果简短回应，切勿编造结论。"
)
_NATIVE = (
    "你是中文语音助手。用户会问数据分析问题。请只说一句“你问的是，…”复述用户刚说的完整问题，"
    "保留原话中的指代、限定词、数字和专有名词。不要回答问题、输出数据、编造结论或执行操作。"
)
_PCM = {"type": "audio/pcm", "rate": 24000}


class DirectConnection(connect):
    # A service redirect must never receive a copied Authorization header.
    def process_redirect(self, exc):
        return exc


def failure(code):
    if code in (401, 403, "invalid_api_key", "authentication_error", "unauthorized"):
        return VoiceError("实时服务拒绝鉴权，请检查 API Key 和模型权限。")
    if code in (404, 405, 426, "model_not_found", "invalid_model"):
        return VoiceError("未找到实时接口或模型，请确认地址支持 WebSocket 及所选协议。")
    if code in (429, "rate_limit_exceeded", "insufficient_quota"):
        return VoiceError("实时服务繁忙或额度不足，请稍后重试。")
    if code in (301, 302, 303, 307, 308):
        return VoiceError("实时接口要求跳转，请直接填写最终服务地址。")
    return VoiceError("实时服务返回错误，请核对协议、模型和语音参数。")


def encode(data):
    return base64.b64encode(data).decode("ascii")


def decode(data, *, multiple=2, limit=480_000):
    if not isinstance(data, str) or not 1 <= len(data) <= limit * 4 // 3 + 4:
        raise VoiceError("音频片段长度异常。")
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise VoiceError("实时音频编码错误。") from None
    if len(raw) % multiple or not 0 < len(raw) <= limit:
        raise VoiceError("音频片段长度异常。")
    return raw


def float_pcm(raw):
    """Mono signed 16-bit LE -> float32 LE for the OpenBMB gateways."""
    pcm = array("h", raw)
    if sys.byteorder != "little":
        pcm.byteswap()
    floats = array("f", (v / 32768.0 for v in pcm))
    if sys.byteorder != "little":
        floats.byteswap()
    return floats.tobytes()


def openai_session(config):
    incoming = {
        "format": _PCM,
        "turn_detection": {
            "type": "server_vad",
            "prefix_padding_ms": 300,
            "silence_duration_ms": 480,
            "create_response": not bool(config.transcription),
            "interrupt_response": True,
        },
    }
    outgoing = {"format": _PCM}
    if config.voice:
        outgoing["voice"] = config.voice
    session = {
        "type": "realtime",
        "output_modalities": ["audio"],
        "instructions": _INSTRUCTIONS,
        "audio": {"input": incoming, "output": outgoing},
    }
    if config.reasoning_effort:
        session["reasoning"] = {"effort": config.reasoning_effort}
    if config.transcription:
        incoming["transcription"] = {"model": config.transcription, "language": "zh"}
    else:
        session.update(tools=[TOOL], tool_choice="required")
    return session


class Gateway:
    """The browser always sends 20 ms PCM16 frames. Adapt once at the service boundary."""

    def __init__(self, socket, config, video=False):
        self.socket, self.config, self.video = socket, config, video
        self.protocol = config.protocol
        self.o5 = voice_o5.O5Units() if config.is_o5 else None
        self.native = config.is_o5 or self.protocol in ("minicpm", "minicpm-legacy")
        self.input_rate = 24000 if self.protocol == "openai" else 16000
        self.output_rate = 24000
        self.chunk_ms = 1000 if self.native else 20
        self.buffer = bytearray()
        self.force_listen = False
        self.image = None
        self.sent_ms = 0
        self.input_state = {}
        self.session_id = None

    async def send(self, kind, **values):
        async with asyncio.timeout(5):
            await self.socket.send(
                json.dumps({"type": kind, **values}, ensure_ascii=False, allow_nan=False)
            )

    async def receive(self, *, closing=False):
        raw = await self.socket.recv()
        if not isinstance(raw, str):
            raise VoiceError("实时服务返回了不兼容的帧格式。")
        try:
            event = json.loads(raw)
        except (ValueError, RecursionError):
            raise VoiceError("实时服务返回的事件格式错误。") from None
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            raise VoiceError("实时服务返回的事件格式错误。")
        if event["type"] == "error":
            detail = event.get("error")
            if (
                self.config.reasoning_effort
                and isinstance(detail, dict)
                and detail.get("param")
                in (
                    "session.reasoning",
                    "session.reasoning.effort",
                    "reasoning",
                    "reasoning.effort",
                )
            ):
                raise VoiceError(EFFORT_ERROR)
            code = detail.get("code") if isinstance(detail, dict) else event.get("code")
            if code in ("response_cancel_not_active", "response_already_done"):
                return {"type": "cancel.skipped"}
            raise failure(code)
        if closing and event["type"] == "session.closed":
            return event
        if event["type"] in ("timeout", "session.closed", "stopped"):
            if self.protocol == "agentcpm-o5":
                raise VoiceError("DGX Spark 通话已结束，单次最长 10 分钟。可重新开启连续对话。")
            raise VoiceError("实时会话已结束，可重新开启连续对话。")
        return event

    async def expect(self, kind):
        for _ in range(64):
            event = await self.receive()
            if event["type"] == kind:
                return event
            if (
                self.protocol == "o5-realtime"
                and kind == "session.created"
                and event["type"] == "session.queue_done"
            ):
                continue  # Queue completion may arrive after the optional prelude timeout.
            if event["type"] not in (
                "session.queued",
                "queued",
                "queue_update",
                "session.queue_update",
                "rate_limits.updated",
            ):
                break
        raise VoiceError("握手事件与所选实时协议不匹配，请检查服务地址和协议。")

    async def wait_o5_queue(self):
        # Direct endpoints can wait silently for init. Once the gateway signals a
        # queue, only queue_done grants the slot. open_gateway bounds the whole handshake.
        silence = asyncio.timeout(3)
        try:
            async with silence:
                while True:
                    kind = (await self.receive())["type"]
                    if kind == "session.queue_done":
                        return
                    if kind in ("session.queued", "queued", "session.queue_update", "queue_update"):
                        silence.reschedule(None)
                    elif kind != "rate_limits.updated":
                        raise VoiceError("握手事件与所选实时协议不匹配，请检查服务地址和协议。")
        except TimeoutError:
            if not silence.expired():
                raise

    async def handshake(self, *, dictation=False):
        if self.protocol == "openai":
            await self.expect("session.created")
            await self.send("session.update", session=openai_session(self.config))
            event = await self.expect("session.updated")
            settings = event.get("session") or {}
            if not isinstance(settings, dict):
                raise VoiceError("实时服务返回的会话配置格式错误。")
            effort = self.config.reasoning_effort
            reasoning = settings.get("reasoning") or {}
            if effort and (
                not isinstance(reasoning, dict) or reasoning.get("effort", effort) != effort
            ):
                raise VoiceError(EFFORT_ERROR)
            if settings.get("type", "realtime") != "realtime":
                raise VoiceError("当前服务仅支持转写，请选择实时语音模型。")
            if (
                not self.config.transcription
                and "tools" in settings
                and not any(
                    isinstance(tool, dict) and tool.get("name") == "analyze_view"
                    for tool in settings.get("tools") or []
                )
            ):
                raise VoiceError(
                    "服务未接受分析工具。在声音与转写选项中填写可用的输入转写模型后再试。"
                )
            self.verify_pcm(settings)
        elif self.protocol == "minicpm" or self.o5:
            if self.protocol == "o5-realtime":
                await self.wait_o5_queue()
            else:
                async with asyncio.timeout(10 if self.o5 else 20):
                    await self.expect("session.queue_done")
            payload = {"system_prompt": _NATIVE}
            if self.o5:
                payload = voice_o5.init_payload(self.config, dictation)
            await self.send("session.init", payload=payload)
            async with asyncio.timeout(130 if self.o5 else 20):
                event = await self.expect("session.created")
            self.session_id = event.get("session_id")
            default_mode = "full_duplex" if self.protocol == "o5-realtime" else None
            if event.get("mode", default_mode) != "full_duplex":
                raise VoiceError("当前服务没有启用 full_duplex，无法开始连续对话。")
            if (
                self.config.use_model_profile
                and event.get("checkpoint_profile_id", self.config.model) != self.config.model
            ):
                raise VoiceError("O5 网关返回的模型配置 ID 与所选模型不一致。")
        elif self.protocol == "minicpm-legacy":
            await self.expect("queue_done")
            await self.send(
                "prepare",
                prefix_system_prompt=_NATIVE,
                config={"generate_audio": True, "chunk_ms": 1000, "sample_rate": 16000},
            )
            await self.expect("prepared")
        else:
            await self.send(
                "session.update",
                session={
                    "model": self.config.model,
                    "modalities": ["audio", "text"],
                    "instructions": _NATIVE,
                    "input_audio_format": "pcm16",
                    "output_audio_format": "pcm16",
                    "turn_detection": None,
                    "playback_commit_policy": "ack_only",
                    "extra_body": {"auto_response": True},
                },
            )
            event = await self.expect("session.created")
            settings = event.get("session") or {}
            caps = settings.get("capabilities") or {}
            if not (
                caps.get("supports_input_append") is True and caps.get("supports_barge_in") is True
            ):
                raise VoiceError("服务未声明持续音频输入和打断能力，请检查 vLLM-Omni 双工部署。")
            self.verify_pcm(settings)
        return self.capabilities()

    def verify_pcm(self, session):
        modalities = session.get("output_modalities", session.get("modalities"))
        if modalities is not None and "audio" not in modalities:
            raise VoiceError("该模型没有启用音频输出，请更换可收发语音的模型。")
        for name, expected in (("input", self.input_rate), ("output", self.output_rate)):
            desc = (session.get("audio") or {}).get(name) or {}
            fmt = desc.get("format") or {}
            if (
                session.get(name + "_audio_format", "pcm16") not in ("pcm16", "audio/pcm")
                or fmt.get("type", "audio/pcm") != "audio/pcm"
                or fmt.get("rate", desc.get("sample_rate_hz", expected)) != expected
            ):
                raise VoiceError("服务协商的音频格式或采样率不兼容。")

    def capabilities(self):
        route = "repeat"
        if self.protocol == "openai":
            route = "transcription" if self.config.transcription else "tool"
        return {
            "protocol": self.protocol,
            "input_rate": self.input_rate,
            "output_rate": self.output_rate,
            "chunk_ms": self.chunk_ms,
            "format": "f32" if self.native else "pcm16",
            "route": route,
        }

    async def append(self, frame, epoch):
        if len(frame) != self.input_rate * 2 // 50:
            raise VoiceError("麦克风数据与协商的帧长不一致。")
        self.buffer.extend(frame)
        if self.o5:
            # The O5 clock drains the buffer at wall-clock speed, including on mute.
            if len(self.buffer) > self.input_rate * 4:
                raise VoiceError("实时音频积压超过两秒，请检查网络后重试。")
            return
        if len(self.buffer) < self.input_rate * self.chunk_ms // 500:
            return
        chunk = bytes(self.buffer)
        self.buffer.clear()
        await self.send_chunk(chunk, epoch)

    async def send_chunk(self, chunk, epoch, *, muted=False):
        data = encode(float_pcm(chunk) if self.native else chunk)
        force_listen, self.force_listen = self.force_listen or muted, False
        self.sent_ms += self.chunk_ms
        if self.protocol == "minicpm" or self.o5:
            uid = "i" + str(self.sent_ms // self.chunk_ms)
            self.input_state[uid] = (epoch, muted)
            if len(self.input_state) > 120:
                del self.input_state[next(iter(self.input_state))]
            if self.o5:
                audio = {"input_id": uid, "audio_base64": data, "sample_rate": self.input_rate}
                if force_listen:
                    audio["force_listen"] = True
            else:
                audio = {"input_id": uid, "audio": data, "force_listen": force_listen}
            if self.video and self.image:
                audio["video_frames"] = [self.image]
                audio["max_slice_nums"] = 1
            await self.send("input.append", input=audio)
        elif self.protocol == "minicpm-legacy":
            if self.video and self.image:
                await self.send("video_frame", frame=self.image)
            await self.send("audio_chunk", audio=data)
        elif self.protocol == "vllm":
            await self.send(
                "input_audio_buffer.append",
                audio=data,
                input_audio_format="pcm16",
                sample_rate_hz=self.input_rate,
                duration_ms=self.chunk_ms,
                audio_end_ms=self.sent_ms,
                force_listen=force_listen,
            )
        else:
            await self.send("input_audio_buffer.append", audio=data)

    async def end(self):
        if self.o5:
            await self.send("session.close")
            async with asyncio.timeout(8):
                while (await self.receive(closing=True))["type"] != "session.closed":
                    pass
        elif self.protocol == "minicpm":
            await self.send("session.close", reason="user_stop")
        elif self.protocol != "openai":
            await self.send("stop" if self.protocol == "minicpm-legacy" else "session.close")


@asynccontextmanager
async def open_gateway(config: DuplexConnection, *, video=False, dictation=False):
    headers = {"Authorization": "Bearer " + config.api_key} if config.api_key else {}
    dgx = config.protocol == "agentcpm-o5"
    try:
        if dgx:
            await asyncio.to_thread(voice_o5.check_health, config)
        async with DirectConnection(
            config.endpoint(video=video),
            additional_headers=headers,
            proxy=None,
            compression=None,
            open_timeout=8,
            close_timeout=1,
            max_size=4_194_304 if config.is_o5 else 1_048_576,
            max_queue=16,
        ) as socket:
            provider = Gateway(socket, config, video)
            async with asyncio.timeout(145 if config.is_o5 else 20):
                await provider.handshake(dictation=dictation)
            try:
                yield provider
            finally:
                with suppress(ConnectionClosed, TimeoutError, OSError, VoiceError):
                    await provider.end()
    except VoiceError:
        raise
    except InvalidStatus as exc:
        if dgx and exc.response.status_code in (409, 429, 503):
            raise VoiceError("DGX Spark 已被占用，请结束已有通话后再试。") from None
        raise failure(exc.response.status_code) from None
    except TimeoutError:
        raise VoiceError("实时连接超时，请检查网络、排队状态和服务地址。") from None
    except (WebSocketException, OSError, ValueError, TypeError, AttributeError):
        if dgx:
            raise VoiceError("DGX Spark 连接中断，请检查 SSH 隧道和 /agentcpm 服务。") from None
        raise VoiceError("实时连接已断开，请检查服务地址、协议、证书及网络。") from None
