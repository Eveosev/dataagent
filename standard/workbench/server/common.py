"""Small, shared value objects and limits for the loopback API."""

import hashlib
import json
import secrets
import time
from pathlib import Path
from typing import NoReturn


class Problem(ValueError):
    def __init__(self, reason: str, status=400, **info):
        self.status = status
        self.info = info
        super().__init__(reason)


def stop(reason, status=400, **info) -> NoReturn:
    raise Problem(reason, status, **info)


def uid(prefix=""):
    return prefix + secrets.token_hex(12)


def now():
    return time.time_ns() // 1_000_000


def encode(obj):
    return json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def digest(obj):
    return hashlib.sha256(encode(obj).encode()).hexdigest()


def title(value, length=100):
    if (
        not isinstance(value, str)
        or not 0 < len(value.strip()) <= length
        or any(ord(c) < 32 for c in value)
    ):
        stop(f"请输入 1 到 {length} 个字符的名称。")
    return value.strip()


def filename(name):
    name = title(name, 178)
    if name.startswith(".") or any(c in name for c in "/\\:") or Path(name).name != name:
        stop("请选择常规文件，不支持隐藏文件和路径。")
    return name


def label(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def unique_name(name, existing):
    name = name[:120]
    if name not in existing:
        return name
    n = 2
    while f"{name} ({n})" in existing:
        n += 1
    return f"{name} ({n})"
