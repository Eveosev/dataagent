"""Optional Mac dictation for audio-only DGX deployments without input transcripts."""

import asyncio
import os
import subprocess
import sys
from array import array
from collections import deque
from contextlib import suppress
from functools import cache
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_HOME = _ROOT / ".local" if (_ROOT / "pyproject.toml").is_file() else _ROOT
_HELPER = _HOME / "bin/dataagent-dictation"


def _environment():
    return {name: os.environ[name] for name in ("HOME", "TMPDIR", "LANG") if name in os.environ}


@cache
def available():
    if sys.platform != "darwin" or not _HELPER.is_file() or _HELPER.is_symlink():
        return False
    try:
        proc = subprocess.run(
            [_HELPER, "--check"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=4,
            env=_environment(),
            check=False,
        )
        return proc.returncode == 0 and proc.stdout.strip() == b"zh_CN"
    except (OSError, subprocess.TimeoutExpired):
        return False


async def recognize(clip):
    """No temp files, audio in argv, cloud fallback or unbounded subprocess lifetime."""
    proc = await asyncio.create_subprocess_exec(
        _HELPER,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        env=_environment(),
    )
    try:
        async with asyncio.timeout(8):
            text, _ = await proc.communicate(clip)
        if proc.returncode:
            raise OSError("dictation unavailable")
        return text.decode().strip()
    finally:
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()


class SpeechSegments:
    """Segment 20 ms PCM16 frames. None = pending, b'' = too long. Flush on mute."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.lead = deque(maxlen=12)
        self.active = None
        self.loud = self.quiet = 0
        self.overflow = False

    def feed(self, frame):
        samples = array("h", frame)
        # Higher onset threshold than release, with 240 ms of pre-roll for initial consonants.
        threshold = 390 if self.active is None else 245
        voiced = sum(x * x for x in samples) > threshold**2 * len(samples)
        if self.active is None:
            self.lead.append(frame)
            self.loud = self.loud + 1 if voiced else 0
            if self.loud == 3:
                self.active = bytearray(b"".join(self.lead))
                self.lead.clear()
            return None
        if not self.overflow:
            self.active.extend(frame)
            if len(self.active) > 640_000:
                self.active.clear()
                self.overflow = True
        self.quiet = 0 if voiced else self.quiet + 1
        if self.quiet < 32:
            return None
        clip = bytes(self.active)
        self.reset()
        return clip


class Listener:
    """Bound work to the newest utterance and retire earlier results on interruption."""

    def __init__(self):
        self.segments = SpeechSegments()
        self.queue = asyncio.Queue(maxsize=1)
        self.generation = 0

    def reset(self, *, keep_speech=False):
        self.generation += 1
        if not keep_speech:
            self.segments.reset()
        if not self.queue.empty():
            self.queue.get_nowait()

    def feed(self, frame):
        clip = self.segments.feed(frame)
        if clip is not None:
            self.reset()
            self.queue.put_nowait((self.generation, clip))

    async def run(self, stream):
        while True:
            generation, clip = await self.queue.get()
            try:
                text = await recognize(clip) if clip else ""
                notice = "未听清，请重说或输入文字。" if clip else "问题超过 20 秒，请分段说。"
            except (OSError, TimeoutError, UnicodeError):
                text, notice = "", "本机听写不可用，请检查中文听写资源或重新连接时取消本机听写。"
            finally:
                del clip
            if generation != self.generation or stream.muted:
                continue
            stream.check_active()
            if text and len(text) <= 500 and text.isprintable():
                await stream.propose(text)
            else:
                await stream.emit("notice", message=notice)
