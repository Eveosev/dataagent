"""A separate, revisioned microphone destination. Never copy the chat key implicitly."""

import os
import re
import secrets
from typing import Literal
from urllib.parse import parse_qs, urlencode, urlsplit

from pydantic import Field, field_validator, model_validator

from .model_settings import Connection, ModelSettings

Protocol = Literal["openai", "minicpm", "minicpm-legacy", "vllm"]


class DuplexConnection(Connection):
    protocol: Protocol = "openai"
    voice: str = Field(default="", max_length=128, pattern=r"^[\w.\-]*$")
    transcription: str = Field(default="", max_length=128, pattern=r"^[\w./\-]*$")
    share_summary: bool = False

    @field_validator("base_url")
    @classmethod
    def normalize(cls, value):
        problem = "请填写 WSS 或 HTTPS 实时服务地址。本机可用 WS 或 HTTP，请勿包含密钥或账号。"
        if any(ch.isspace() or not ch.isprintable() or ch in "\\#@" for ch in value):
            raise ValueError(problem)
        base, sep, params = value.partition("?")
        if base.rstrip("/").endswith("/chat/completions"):
            raise ValueError("Chat Completions 不能传输双工音频，请填写实时服务地址")
        check = re.sub("^wss?:", lambda m: "https:" if m[0] == "wss:" else "http:", base)
        try:
            super().normalize(check)
        except ValueError:
            raise ValueError(problem) from None
        # A pasted Omni URL does not confer permission to send chart frames.
        if params == "mode=video":
            params = "mode=audio"
        if sep and not re.fullmatch(r"(mode=audio|duplex=1|model=[a-zA-Z0-9_./%+-]+)", params):
            raise ValueError(problem)
        return base.rstrip("/") + sep + params

    @model_validator(mode="after")
    def validate_options(self):
        query = parse_qs(urlsplit(self.base_url).query)
        expected = {
            "minicpm": {"mode": ["audio"]},
            "vllm": {"duplex": ["1"]},
            "openai": {"model": [self.model]},
        }
        if query and query != expected.get(self.protocol):
            raise ValueError("实时服务地址参数与所选协议或模型不一致，请核对后重试")
        if self.protocol != "openai" and (self.voice or self.transcription or self.share_summary):
            raise ValueError("该协议不接受 OpenAI 专用语音参数")
        return self

    def endpoint(self, *, video=False):
        """Preserve gateway prefixes. Chat and Realtime are different transports."""
        url = urlsplit(self.base_url)
        base = f"{'wss' if url.scheme in ('https', 'wss') else 'ws'}://{url.netloc}"
        path = url.path.rstrip("/")
        if self.protocol == "minicpm-legacy":
            path = path.removesuffix("/{session_id}").removesuffix("/ws/duplex")
            sid = ("omni_" if video else "audio_duplex_") + secrets.token_hex(12)
            return base + path + "/ws/duplex/" + sid
        if not path:
            path = "/v1/realtime"
        elif path.endswith("/v1"):
            path += "/realtime"
        params = {
            "openai": {"model": self.model},
            "minicpm": {"mode": "video" if video else "audio"},
            "vllm": {} if path.endswith("/duplex") else {"duplex": "1"},
        }[self.protocol]
        return base + path + ("?" + urlencode(params) if params else "")

    @classmethod
    def environment(cls):
        url, model = os.getenv("DATAAGENT_DUPLEX_URL"), os.getenv("DATAAGENT_DUPLEX_MODEL")
        if url and model:
            return cls(
                base_url=url,
                model=model,
                api_key=os.getenv("DATAAGENT_DUPLEX_KEY", ""),
                protocol=os.getenv("DATAAGENT_DUPLEX_PROTOCOL", "openai"),
                voice=os.getenv("DATAAGENT_DUPLEX_VOICE", ""),
                transcription=os.getenv("DATAAGENT_DUPLEX_TRANSCRIPTION", ""),
            )
        return None


class DuplexDraft(DuplexConnection):
    reuse_key: bool = False
    remember: bool = False
    revision: str | None = None


class DuplexSettings(ModelSettings):
    schema = DuplexConnection
    filename = "duplex.json"

    def same_service(self, previous, candidate):
        return super().same_service(previous, candidate) and previous.protocol == candidate.protocol

    def state(self):
        with self._lock:
            c = self.current
            return dict(
                super().state(),
                protocol=c.protocol if c else "openai",
                voice=c.voice if c else "",
                transcription=c.transcription if c else "",
                share_summary=bool(c and c.share_summary),
            )

    def public(self):
        state = self.state()
        return {k: state[k] for k in ("protocol", "model", "revision", "ready", "share_summary")}
