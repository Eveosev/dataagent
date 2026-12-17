"""Route one live audio session. Provider text has no write or arbitrary tool authority."""

import asyncio
import json
import re
from dataclasses import dataclass, field

from .duplex import DuplexGate
from .voice_gateway import VoiceError, decode


def question(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value.strip()) <= 500
        or not value.strip().isprintable()
    ):
        return None
    return value.strip()


def repeated_question(text, *, review=False):
    """An assistant caption isn't a user transcript. Accept only the requested echo form."""
    text = text.strip()
    prefix = re.match(r"[你您]想?问的是" if review else "你问的是", text)
    if not prefix:
        return None
    payload = text[prefix.end() :].lstrip("，,:： ").removesuffix("。").strip()
    if (payload[:1], payload[-1:]) in (("“", "”"), ("「", "」"), ('"', '"')):
        payload = payload[1:-1].strip().removesuffix("。")
    if not re.search(r"\w", payload) or re.search(r"[你您]想?问的是|[。！!；;\n]|[？?].", payload):
        return None
    value = question(payload)
    if value and not re.search(
        r"保存|确认|采用|删除|导出|运行|执行|授权|进入|打开|退出|回退|退回|撤销|结束协作", value
    ):
        return value
    return None


@dataclass
class Playback:
    """Small receipt target. Never retain audio, text or tool payloads after a turn."""

    key: str
    epoch: int
    serial: int
    item: str = ""
    samples: int = 0
    ack: int = -1
    last_event: str | None = None
    phase: str = ""
    retired: bool = False
    complete: bool = False
    cancelled: bool = False


@dataclass
class Output:
    key: str
    epoch: int
    serial: int
    text: str = ""
    caption: str = ""
    done: bool = False
    call: dict | None = None
    chunks: int = 0
    seen: set = field(default_factory=set)


class VoiceStream:
    def __init__(
        self, session, gateway, peer, *, token, revision, connection, sidecar=False, listener=None
    ):
        self.token, self.revision = token, revision
        self.connection = connection
        self.session, self.up, self.peer = session, gateway, peer
        self.sidecar = sidecar
        self.listener = listener
        self.epoch = self.serial = self.counter = 0
        self.playbacks: dict[int, Playback] = {}
        self.output = None
        self.gate = DuplexGate()
        self.responses = set()
        self.calls = set()
        self.items = {}
        self.pending = None
        self.input = None
        self.awaiting_call = False
        self.blocked = self.stale_logged = self.muted = False
        self.last_voice = None
        self.server_seq = -1

    def check_active(self):
        with self.session.lock:
            if self.session.voice_token != self.token or self.session.status in (
                "closed",
                "adopted",
            ):
                raise VoiceError("分析会话已变化，请重新开启连续对话。")
        self.session.ws.duplex.active(self.revision)

    def trace(self, kind, *, media=None, serial=None, **meta):
        # Only synthetic local identifiers and measurements, never model or microphone data.
        with self.session.lock:
            if self.session.status in ("closed", "adopted"):
                return
            if media:
                serial = media.serial
            if serial is not None:
                meta["response_id"] = f"V{serial}"
            # A late player callback belongs to the original audio chain. Do not
            # make it the parent of the next answer if that chain has moved on.
            origin = media.last_event if media and media.last_event else self.last_voice
            event = self.session.record(
                kind,
                origin=origin,
                method=self.up.protocol,
                media_ms=self.up.sent_ms,
                voice_epoch=media.epoch if media else self.epoch,
                model_session_id=self.connection,
                **meta,
            )
            if media:
                media.last_event = event
            if origin == self.last_voice:
                self.last_voice = event

    async def emit(self, kind, **values):
        async with asyncio.timeout(3):
            await self.peer.send_json({"type": kind, "epoch": self.epoch, **values})

    def stale(self):
        if not self.stale_logged:
            self.stale_logged = True
            self.trace("stale", decision="stale", reason="已打断、重复或过期的语音事件")

    def playback(self, serial):
        return self.playbacks.get(serial) if type(serial) is int else None

    def playback_phase(self, media, phase, played):
        if media.phase == phase or media.phase in ("completed", "stopped"):
            return
        media.phase = phase
        self.trace("playback", media=media, phase=phase, played_ms=played)

    def check_played(self, media):
        # The model can finish before or after Web Audio drains the last buffer.
        if media.complete and media.ack >= media.samples * 1000 // self.up.output_rate:
            self.playback_phase(media, "completed", media.ack)

    async def acknowledge(self, serial, played, phase="progress", *, truncate=False):
        if type(played) is not int or played < 0 or phase not in ("progress", "started", "stopped"):
            raise VoiceError("播放进度错误。")
        out = self.playback(serial)
        if not out or out.phase in ("completed", "stopped"):
            return
        played = min(played, out.samples * 1000 // self.up.output_rate)
        if phase == "started":
            self.playback_phase(out, "started", played)
            return
        if phase == "stopped":
            played = max(out.ack, played)
            self.playback_phase(out, "stopped", played)
        elif played <= out.ack:
            return
        else:
            # Older clients only send progress after AudioBufferSourceNode.onended.
            self.playback_phase(out, "started", played)
            out.ack = played
            self.check_played(out)
        if self.up.protocol == "vllm":
            await self.up.send(
                "playback.ack",
                response_id=out.key,
                played_ms=played,
                committed_ms=played,
                truncate=truncate,
            )
        elif truncate and out.item and self.up.protocol == "openai":
            await self.up.send(
                "conversation.item.truncate", item_id=out.item, content_index=0, audio_end_ms=played
            )

    def invalidate_input(self):
        with self.session.lock:
            if self.pending and self.session.voice_input == (self.pending[0], self.pending[2]):
                self.session.voice_input = None
        self.pending = None

    async def cut(self, serial, played):
        # The provider VAD may beat the client. Bind the playback offset to the
        # retired item only, even when a new response has already arrived.
        out = self.playback(serial)
        if not out or not out.retired:
            return self.stale()
        if out.phase in ("stopped", "completed"):
            return
        self.trace(
            "voice_interrupt",
            media=out,
            played_ms=played,
            reason="服务端检测到插话",
            delivery_stopped=True,
            backend_stop="cancelled" if out.cancelled else "unknown",
        )
        await self.acknowledge(serial, played, "stopped", truncate=True)

    async def interrupt(self, epoch, played, reason, serial=None):
        if (
            type(epoch) is not int
            or epoch != self.epoch + 1
            or reason not in ("speech", "stop", "mute", "input")
        ):
            raise VoiceError("打断序号无效。")
        self.epoch = epoch
        if self.listener:
            self.listener.reset(keep_speech=reason == "speech")
        self.stale_logged = False
        target = self.playback(serial)
        if reason in ("speech", "stop") and target and target.retired:
            # The provider already retired this answer. Even a manual stop for
            # the old audio must not cancel the new input or its answer.
            if self.input:
                self.items[self.input] = epoch
            if self.output:
                self.output.epoch = epoch
            await self.cut(serial, played)
            return
        self.invalidate_input()
        self.awaiting_call = False
        self.input = None
        out = self.output
        if serial is None and out:
            target = self.playback(out.serial)
        if target and target.phase in ("completed", "stopped"):
            # Muting still invalidates the microphone input. A drained player,
            # however, has no outstanding audio to interrupt or truncate again.
            target = None
        if out:
            self.gate.stop(out.serial)
        self.blocked = True
        self.up.force_listen = True
        # Barge-in stops the old speaker, but O5 still needs the whole microphone
        # second, including words captured before the browser detected speech.
        if not (self.up.o5 and reason == "speech"):
            self.up.buffer.clear()
        if target or (out and not out.done):
            self.trace(
                "voice_interrupt",
                media=target,
                serial=out.serial if out else None,
                delivery_stopped=True,
                backend_stop="cancelled" if target and target.cancelled else "unknown",
                played_ms=played if target and type(played) is int else None,
                reason="用户插话" if reason == "speech" else "本机停止播放",
            )
        self.output = None
        if out and not self.up.native and not out.done:
            await self.up.send("response.cancel", response_id=out.key)
        if target:
            await self.acknowledge(target.serial, played, "stopped", truncate=True)
        if self.up.protocol == "openai" and reason != "speech":
            await self.up.send("input_audio_buffer.clear")

    def start(self, key):
        if (
            not isinstance(key, str)
            or not key
            or len(key) > 256
            or key in self.responses
            or self.blocked
        ):
            self.stale()
            return
        if len(self.responses) > 4096:
            raise VoiceError("连续对话达到上限，请重新开始。")
        self.responses.add(key)
        self.serial += 1
        self.output = Output(key, self.epoch, self.serial)
        self.gate.begin(self.serial, key)

    async def audio(self, data, item, event):
        out = self.output
        if not out or self.blocked or out.done:
            return self.stale()
        identifier = event.get("event_id")
        if identifier and identifier in out.seen:
            return self.stale()
        if identifier:
            out.seen.add(identifier)
        out.chunks += 1
        if out.chunks > 6000:
            raise VoiceError("语音回复过长，请重新开始。")
        seq = event.get("chunk_seq", out.chunks)
        if not self.gate.accept(out.serial, out.key, "audio", seq):
            return self.stale()
        width = 4 if self.up.native else 2
        if event.get("sample_rate_hz", self.up.output_rate) != self.up.output_rate:
            raise VoiceError("语音服务返回了不同的采样率。")
        raw = decode(data, multiple=width)
        count = len(raw) // width
        media = self.playback(out.serial)
        if not media:
            if len(self.playbacks) >= 64:
                del self.playbacks[next(iter(self.playbacks))]
            media = self.playbacks[out.serial] = Playback(out.key, out.epoch, out.serial)
            self.trace("audio", media=media, samples=count, decision="收到首段音频")
        media.samples += count
        if isinstance(item, str):
            media.item = item
        await self.emit(
            "audio",
            seq=seq,
            response=out.serial,
            data=data,
            format="f32" if self.up.native else "pcm16",
        )

    async def propose(self, text, *, call=None, review=False, serial=None):
        text = question(text)
        if not text or self.muted:
            return
        decision = "交给工作台校验"
        if self.listener:
            decision = "本机离线听写"
        elif self.sidecar:
            decision = "浏览器最终听写"
        elif review:
            decision = "模型复述待核对"
        self.counter += 1
        with self.session.lock:
            if self.session.status in ("closed", "adopted"):
                return
            self.trace(
                "voice_question",
                serial=serial,
                input_id="Q" + str(self.counter),
                decision=decision,
                tool="analyze_view" if call else "",
            )
            self.pending = (self.last_voice, self.epoch, text, call, serial)
            self.session.voice_input = (self.last_voice, text)
        await self.emit("echo" if review else "question", id=self.last_voice, text=text)

    async def resolved(self, identifier, op):
        if not self.pending or self.pending[:2] != (identifier, self.epoch):
            return self.stale()
        _, _, q, call, serial = self.pending
        self.pending = None
        if self.up.protocol != "openai":
            return
        # Resolve against the accepted operation, not a browser-supplied summary.
        with self.session.lock:
            active = self.session.active
            if (
                not active
                or active.op_id != op
                or active.question != q
                or active.voice_ref != identifier
            ):
                return self.stale()
            self.last_voice = self.session.last
            state = self.session.status
            result = {"status": state}
            if self.up.config.share_summary:
                if state == "guided" and self.session.guidance:
                    result["summary"] = self.session.guidance["text"][:600]
                if state == "preview":
                    view = self.session.view
                    if view["current"]["check"]["ok"]:
                        result.update(
                            metric=view["title"],
                            total=view["current"]["total"]["value"],
                            unit=view.get("unit", ""),
                            saved=False,
                        )
        output = json.dumps(result, ensure_ascii=False)
        self.trace(
            "voice_result",
            serial=serial,
            decision="仅回填状态" if len(result) == 1 else "回填核验摘要",
        )
        instruction = "简短说明工作台已处理，请用户查看屏幕。不要编造数据。"
        if call:
            await self.up.send(
                "conversation.item.create",
                item={"type": "function_call_output", "call_id": call, "output": output},
            )
            instruction = "仅用中文简短转述刚收到的工具结果，不得补充数值。预览尚未保存。"
        else:
            instruction += "以下是核验结果，仅按它简短回复。" + output
        await self.up.send(
            "response.create", response={"tool_choice": "none", "instructions": instruction}
        )

    async def complete(self, response=None):
        out = self.output
        if not out or out.done or self.blocked:
            return
        out.done = True
        self.gate.stop(out.serial)
        if response is not None and response.get("status") != "completed":
            return self.stale()
        if media := self.playback(out.serial):
            media.complete = True
            self.check_played(media)
        if self.up.protocol != "openai":
            if out.text and not (self.sidecar or self.listener):
                review = bool(self.up.o5)
                if text := repeated_question(out.text, review=review):
                    await self.propose(text, review=review, serial=out.serial)
                else:
                    await self.emit(
                        "notice", message="没有识别到明确的问题，可用文字追问或启用同步听写。"
                    )
            return
        if not response or self.up.config.transcription:
            return
        calls = [x for x in response.get("output", []) if x.get("type") == "function_call"]
        if not calls and out.call:
            calls = [out.call]
        if not self.awaiting_call or len(calls) != 1:
            return
        action = calls[0]
        key = action.get("call_id")
        if (
            action.get("name") != "analyze_view"
            or not isinstance(key, str)
            or not 0 < len(key) <= 256
            or key in self.calls
        ):
            return self.stale()
        self.awaiting_call = False
        self.calls.add(key)
        try:
            args = json.loads(action["arguments"])
        except (TypeError, KeyError, ValueError, RecursionError):
            return
        if isinstance(args, dict) and set(args) == {"question"}:
            await self.propose(args["question"], call=key, serial=out.serial)

    async def native_event(self, event):
        legacy = event["type"] == "result"
        if self.up.session_id and event.get("session_id", self.up.session_id) != self.up.session_id:
            return self.stale()
        source = event.get("input_id")
        kind = event.get("kind")
        if source is not None:
            epoch, muted = self.up.input_state.get(source, (None, False))
            if epoch != self.epoch:
                return self.stale()
            if muted:
                # A forced listen is the barge-in boundary. Discard any delayed
                # media from silence, even if the microphone has since resumed.
                if kind == "listen":
                    self.blocked = False
                return
        if event.get("is_listen") or kind == "listen":
            if self.output and event.get("response_id") and self.output.key != event["response_id"]:
                return self.stale()
            if (
                self.up.o5
                and self.output
                and self.output.text
                and not (self.listener or self.sidecar)
            ):
                await self.emit("caption", text="")
            if event.get("completed", True):
                await self.complete()
            self.blocked = False
            self.output = None
            return
        if self.blocked or self.muted:
            return self.stale()
        key = event.get("response_id") or (
            "legacy_" + str(self.serial + 1)
            if not self.output or self.output.done
            else self.output.key
        )
        if not self.output or self.output.key != key:
            self.start(key)
        out = self.output
        if not out or key != out.key or out.done:
            return self.stale()
        if kind == "text" or legacy:
            out.text = (out.text + event.get("text", ""))[:1100]
            if self.up.o5 and event.get("text") and not (self.listener or self.sidecar):
                await self.emit("caption", text=out.text[:500])
        data = event.get("audio_data") if legacy else event.get("audio")
        if data:
            await self.audio(data, None, event)
        if event.get("end_of_turn"):
            await self.complete()

    async def provider(self):
        while True:
            event = await self.up.receive()
            self.check_active()
            kind = event["type"]
            if self.muted and not self.up.o5:
                continue
            if (seq := event.get("server_event_seq")) is not None:
                if type(seq) is not int or seq <= self.server_seq:
                    self.stale()
                    continue
                self.server_seq = seq
            if self.up.native:
                if self.up.o5:
                    event = self.up.o5.translate(event)
                    if event:
                        await self.native_event(event)
                    continue
                if kind in ("result", "response.output.delta"):
                    await self.native_event(event)
                continue
            if kind in ("input_audio_buffer.speech_started", "input_audio_buffer.committed"):
                key = event.get("item_id")
                if key and key not in self.items:
                    self.items[key] = self.epoch
                    self.input = key
                    self.invalidate_input()
                    self.awaiting_call = True
                    cut = None
                    if self.output and self.up.protocol == "openai":
                        self.gate.stop(self.output.serial)
                        if media := self.playback(self.output.serial):
                            media.retired = True
                            cut = self.output.serial
                        self.output = None
                    if len(self.items) > 4096:
                        raise VoiceError("连续对话达到上限，请重新开始。")
                    self.blocked = False
                    if kind.endswith("speech_started") or cut:
                        await self.emit("speech", cut=cut)
                continue
            if (
                kind == "conversation.item.input_audio_transcription.completed"
                and self.up.config.transcription
            ):
                key = event.get("item_id")
                if self.items.get(key) != self.epoch or self.input != key:
                    self.stale()
                    continue
                self.items[key] = -1
                await self.propose(event.get("transcript"))
                continue
            if kind == "conversation.item.input_audio_transcription.failed":
                await self.emit("notice", message="本次转写未成功，请重说或输入文字。")
                continue
            if kind == "response.listen":
                self.blocked = False
                continue
            response = event.get("response") or {}
            key = event.get("response_id") or response.get("id")
            if kind == "response.created":
                self.start(key)
                continue
            out = self.output
            if not kind.startswith("response."):
                continue
            # A confirmation is often delivered after the next answer has started.
            # Keep it separate from our local decision to stop forwarding media.
            if kind == "response.done" and response.get("status") == "cancelled":
                media = next((m for m in self.playbacks.values() if m.key == key), None)
                if media and not media.cancelled and not media.complete:
                    media.cancelled = True
                    self.trace("voice_cancelled", media=media, backend_stop="cancelled")
                if out and out.key == key:
                    out.done = True
                    self.gate.stop(out.serial)
                continue
            if not out or out.done or key != out.key or out.epoch != self.epoch:
                self.stale()
                continue
            if kind in ("response.audio.delta", "response.output_audio.delta"):
                await self.audio(event.get("delta"), event.get("item_id"), event)
            elif kind in (
                "response.output_audio_transcript.delta",
                "response.output_text.delta",
                "response.text.delta",
            ):
                # Some servers stream both a transcript and a separate text
                # channel for one answer. Do not concatenate the two tracks.
                if not out.caption or out.caption == kind:
                    out.caption = kind
                    out.text = (out.text + event.get("delta", ""))[:1100]
            elif kind == "response.function_call_arguments.done":
                out.call = event
            elif kind == "response.done":
                if response.get("status") == "failed":
                    raise VoiceError("语音回复未完成，请检查模型配置或额度。")
                await self.complete(response)
