"""One active OpenAI-compatible connection per private, single-user workspace."""

import json
import os
import re
import secrets
import tempfile
from pathlib import Path
from threading import RLock
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, field_validator

from .analysis import Input

ReasoningEffort = Literal["", "none", "minimal", "low", "medium", "high", "xhigh", "max"]
EFFORT_ERROR = "模型未接受推理强度（Thinking Effort）。请选择「模型默认」或该模型支持的档位。"


def parameter_error(effort):
    # A provider or the runtime may omit the name of the rejected parameter.
    hint = "可先将推理强度切回「模型默认」再测试。" if effort else ""
    return "模型服务未接受请求参数，请核对接口与模型 ID。" + hint


class ModelAddress(Input):
    base_url: str = Field(min_length=1, max_length=2048)

    @staticmethod
    def validate_http(value):
        message = "请使用 HTTPS 或本机 HTTP 地址，地址中不能包含账号、密钥、参数或片段"
        if any(c.isspace() or not c.isprintable() or c in "\\?#@" for c in value):
            raise ValueError(message)
        try:
            url = urlsplit(value)
            host = url.hostname
            port = url.port
        except ValueError:
            raise ValueError(message) from None
        if (
            not host
            or port == 0
            or not re.fullmatch(r"(?:[a-zA-Z0-9._-]+|\[[0-9a-fA-F:.]+\])(?::\d+)?", url.netloc)
            or not (
                url.scheme == "https"
                or (url.scheme == "http" and host in ("localhost", "127.0.0.1", "::1"))
            )
        ):
            raise ValueError(message)
        return url

    @field_validator("base_url")
    @classmethod
    def normalize(cls, value):
        url = cls.validate_http(value)
        if url.path.rstrip("/").endswith("/realtime"):
            raise ValueError("实时语音地址请填在「实时语音」，这里需要文本模型的 Base URL。")
        if not url.path.strip("/") and url.hostname == "api.openai.com":
            return value.rstrip("/") + "/v1"
        # cpmrt appends this route itself, including when the user pasted the full URL.
        return value.rstrip("/").removesuffix("/chat/completions").rstrip("/")

    @property
    def uses_responses(self):
        return urlsplit(self.base_url).path.endswith("/responses")

    def endpoint(self):
        return self.base_url if self.uses_responses else self.base_url + "/chat/completions"


class Connection(ModelAddress):
    model: str = Field(min_length=1, max_length=256)
    api_key: str = Field(default="", max_length=8192, repr=False, exclude=True)
    # Empty omits the provider option. "none" explicitly requests no reasoning.
    reasoning_effort: ReasoningEffort = ""

    @field_validator("model")
    @classmethod
    def name(cls, value):
        if not value.strip() or not value.isprintable():
            raise ValueError("请填写服务商提供的模型名称")
        return value.strip()

    @field_validator("api_key")
    @classmethod
    def key(cls, value):
        if not re.fullmatch(r"[!-~]*", value):
            raise ValueError("API Key 不能包含空格、换行或非 ASCII 字符")
        return value

    @classmethod
    def environment(cls):
        url, model = os.getenv("DATAAGENT_MODEL_URL"), os.getenv("DATAAGENT_MODEL")
        if url and model:
            return cls(
                base_url=url,
                model=model,
                api_key=os.getenv("DATAAGENT_MODEL_KEY", ""),
                reasoning_effort=os.getenv("DATAAGENT_MODEL_REASONING_EFFORT", ""),
            )
        return None


class ModelDraft(Connection):
    reuse_key: bool = False
    remember: bool = False
    revision: str | None = None


class ModelSettings:
    filename = "model.json"
    schema = Connection

    def same_service(self, previous, candidate):
        return previous.base_url == candidate.base_url

    def __init__(self, home: Path):
        self.path = home / self.filename
        self._lock = RLock()
        self._load()

    def _load(self):
        self.revision = secrets.token_hex(12)
        self.current = None
        self.remember = self.needs_key = self.env_key = False
        self.error = ""
        self.source = "none"
        try:
            if self.path.is_symlink() or self.path.exists():
                self.source = "workspace"
                if self.path.is_symlink() or self.path.stat().st_mode & 0o077:
                    raise ValueError("private file required")
                saved = json.loads(self.path.read_bytes())
                if not isinstance(saved, dict):
                    raise ValueError("invalid file")
                self.needs_key = bool(saved.pop("needs_key", False))
                use_env = saved.pop("use_environment_key", False)
                self.current = self.schema.model_validate(saved)
                if use_env:
                    env = self.schema.environment()
                    if env and env.api_key and self.same_service(env, self.current):
                        self.current = self.current.model_copy(update={"api_key": env.api_key})
                        self.env_key = True
                    else:
                        self.needs_key = True
                self.remember = bool(self.current.api_key and not self.env_key)
            else:
                self.current = self.schema.environment()
                if self.current:
                    self.source = "environment"
                    self.env_key = bool(self.current.api_key)
        except (OSError, ValueError):
            # Never expose invalid file contents or block offline analysis.
            self.error = "无法读取模型配置，请检查文件权限或重新填写并保存。"

    def state(self):
        with self._lock:
            c = self.current
            return {
                "source": self.source,
                "env_key": self.env_key,
                "base_url": c.base_url if c else "",
                "model": c.model if c else "",
                "reasoning_effort": c.reasoning_effort if c else "",
                "has_key": bool(c and c.api_key),
                "remember": self.remember,
                "ready": bool(c and not self.needs_key),
                "needs_key": self.needs_key,
                "revision": self.revision,
                "error": self.error,
            }

    def _check(self, revision):
        if revision is not None and revision != self.revision:
            raise ValueError("模型配置已改变，请刷新页面后重试")

    def active(self, revision=None):
        with self._lock:
            self._check(revision)
            if not self.current or self.needs_key:
                raise ValueError("请在左下角的设置中补全模型 API 配置")
            return self.current

    def resolve(self, draft: ModelDraft):
        with self._lock:
            self._check(draft.revision)
            key = draft.api_key
            if draft.reuse_key:
                previous = self.current
                if (
                    key
                    or not previous
                    or not previous.api_key
                    or not self.same_service(previous, draft)
                ):
                    raise ValueError("地址已变更或密钥不可用，请重新输入 API Key 或选择免密")
                if self.env_key and draft.remember:
                    raise ValueError("启动环境中的密钥不能写入工作区，请输入自己的 API Key")
                key = previous.api_key
            return self.schema(
                **draft.model_dump(exclude={"reuse_key", "remember", "revision"}), api_key=key
            )

    def save(self, draft: ModelDraft):
        with self._lock:
            conn = self.resolve(draft)
            remember = bool(draft.remember and conn.api_key)
            saved = conn.model_dump()
            env_key = draft.reuse_key and self.env_key
            if env_key:
                saved["use_environment_key"] = True
            elif remember:
                saved["api_key"] = conn.api_key
            elif conn.api_key:
                saved["needs_key"] = True
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete_on_close=False) as f:
                f.write(json.dumps(saved, ensure_ascii=False).encode())
                f.close()
                os.replace(f.name, self.path)
            self.current, self.source, self.remember = conn, "workspace", remember
            self.env_key = env_key
            self.error, self.needs_key = "", False
            self.revision = secrets.token_hex(12)
            return self.state()

    def clear(self, revision=None):
        with self._lock:
            self._check(revision)
            self.path.unlink(missing_ok=True)
            self._load()
            return self.state()
