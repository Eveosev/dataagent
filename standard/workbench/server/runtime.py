"""Replaceable execution ports. Product identity, permissions and durable turns stay local."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from threading import Event
from typing import Protocol

from dataagent_standard.chat_transport import chat, stream_chat
from dataagent_standard.model_settings import Connection
from dataagent_standard.planner import Clarify
from dataagent_standard.voice_api import relay

from .common import stop


@dataclass(frozen=True)
class Run:
    project: str
    task: str
    request: str
    cancel: Event


@dataclass(frozen=True)
class Tool:
    """One scoped, read-only operation. Only the application can commit its result."""

    name: str
    execute: Callable[[], None]


class Runtime(Protocol):
    name: str

    def stream(
        self, run: Run, messages: list[dict], connection: Connection | None
    ) -> Iterator[str]:
        """Yield ordered plain-text increments or raise a sanitized Clarify error."""
        ...

    def plan(self, run: Run, connection: Connection, prompt: str) -> str: ...

    def dispatch(self, run: Run, tool: Tool) -> None: ...

    async def realtime(self, peer, session, options: dict) -> None: ...


class LocalRuntime:
    name = "local"

    def stream(self, run, messages, connection):
        if not connection:
            raise Clarify("请在设置中配置文本模型，然后重试。")
        yield from stream_chat(connection, messages, cancel=run.cancel)

    def plan(self, run, connection, prompt):
        return chat(
            connection,
            [{"role": "user", "content": prompt}],
            stream=False,
            cancel=run.cancel,
            timeout=90,
        )

    def dispatch(self, run, tool):
        if run.cancel.is_set():
            stop("已停止。", 409)
        tool.execute()

    async def realtime(self, peer, session, options):
        await relay(peer, session, options)
