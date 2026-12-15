"""JSON-RPC client for a read-only Mint JS host. One bounded, serialized child per app."""

import json
import os
import select
import subprocess
import threading
import time
import tomllib
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAMES = ("profile", "query", "validate", "visualize")
MAX_FRAME = 2 * 1024 * 1024


def host_path():
    configured = os.environ.get("DATAAGENT_MINT_HOST")
    home = Path(os.environ.get("MINT_HOME", Path.home() / ".mint"))
    bundled = ROOT / "bin" / "mint-host"
    return (
        Path(configured)
        if configured
        else (bundled if bundled.is_file() else home / "cores" / "0.1.84-std" / "bin" / "mint-host")
    )


class MintTools:
    def __init__(self, root=ROOT / "plugins", names=NAMES):
        self._lock = threading.RLock()
        self._id = 0
        self.catalog = {}
        self._root = Path(root)
        self._names = tuple(names)
        self._child = None
        self._open()

    def _open(self):
        host = host_path()
        if not host.is_absolute() or not host.is_file():
            raise RuntimeError("找不到 Mint Host，请运行 standard/start 或指定 DATAAGENT_MINT_HOST")
        self._child = subprocess.Popen(
            [str(host)],
            cwd=host.parent,
            env={},
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            bufsize=0,
        )
        self.catalog.clear()
        try:
            info = self._rpc(
                "host/init",
                abi_version=1,
                api_version="0.1.0",
                flavor="std",
                features=["host.call.binding"],
                limits={
                    "heap_bytes": 48 * 1024**2,
                    "rss_bytes": 256 * 1024**2,
                    "call_timeout_ms": 5000,
                },
            )
            self.engine = info["engine"]
            for name in self._names:
                self._load(name)
        except BaseException:
            self.close()
            raise

    def _load(self, name):
        if name not in NAMES:
            raise ValueError("未登记的插件")
        index = json.loads((ROOT / "index.json").read_bytes())
        pin = next(p for p in index["plugins"] if p["name"] == "dataagent/" + name)
        path = self._root / name
        if not path.is_dir():
            path = self._root / (name + "@" + pin["version"])
        for relative, digest in pin["sha256"].items():
            item = path / relative
            if (
                not item.resolve().is_relative_to(path.resolve())
                or sha256(item.read_bytes()).hexdigest() != digest
            ):
                raise ValueError(f"{name} 插件与索引不一致")
        spec = tomllib.loads((path / "mint.toml").read_text())
        meta = spec["package"]
        plugin_id = meta["name"]
        if (
            plugin_id != f"dataagent/{name}"
            or meta["subkind"] != "js"
            or meta["kind"] != "plugin"
            or spec["capabilities"]
            or spec["provides"] != {"tools": ["data_" + name]}
        ):
            raise ValueError(f"{name} 插件声明与只读权限不符")
        version = meta["version"]
        result = self._rpc(
            "plugin/load",
            id=plugin_id,
            path=str(path.resolve()),
            capabilities={},
            config=None,
            version_tag=version,
            binding="read-only",
            manifest={
                "name": plugin_id,
                "version": version,
                "kind": "plugin",
                "subkind": "js",
                "api": spec["requires"]["api"],
                "capabilities": {},
                "provides": {**spec["provides"], "hooks": [], "overlays": []},
            },
        )
        if not result["declarations_verified"]:
            raise RuntimeError(f"{plugin_id} 工具声明校验失败")
        for tool in result["provides"]["tools"]:
            self.catalog[tool["name"]] = tool

    def _rpc(self, method, **params):
        self._id += 1
        msg = (
            json.dumps(
                {"jsonrpc": "2.0", "id": self._id, "method": method, "params": params},
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            ).encode()
            + b"\n"
        )
        if len(msg) > 1024**2:
            raise ValueError("单次插件输入超过 1 MiB，请缩小数据范围")
        child = self._child
        # Write all bytes, even when a pipe write is partial. The host has no callbacks.
        data = memoryview(msg)
        deadline = time.monotonic() + 10
        while data:
            if not select.select([], [child.stdin], [], max(0, deadline - time.monotonic()))[1]:
                raise TimeoutError("Mint Host 读取请求超时")
            data = data[os.write(child.stdin.fileno(), data[:4096]) :]
        buf = bytearray()
        while not buf.endswith(b"\n"):
            if not select.select([child.stdout], [], [], max(0, deadline - time.monotonic()))[0]:
                raise TimeoutError("Mint Host 响应超时")
            chunk = os.read(child.stdout.fileno(), 65536)
            if not chunk or len(buf) + len(chunk) > MAX_FRAME:
                raise RuntimeError("Mint Host 已退出或响应过长")
            buf.extend(chunk)
        reply = json.loads(buf)
        if reply.get("id") != self._id or "method" in reply or reply.get("jsonrpc") != "2.0":
            raise RuntimeError("Mint Host 返回了意外消息")
        if "error" in reply:
            raise ValueError(reply["error"]["message"][:240])
        return reply["result"]

    def call(self, name, **args):
        with self._lock:
            if self._child is None or self._child.poll() is not None:
                self.close()
                self._open()
            if name not in self.catalog:
                raise ValueError("未安装该数据工具")
            try:
                result = self._rpc(
                    "tool/invoke",
                    plugin=self.catalog[name]["source"],
                    tool=name,
                    args=args,
                    call_id=f"data-{self._id + 1}",
                    binding="read-only",
                    deadline_ms=5000,
                )
            except (RuntimeError, OSError, json.JSONDecodeError):
                self.close()
                raise
            if result.get("is_error"):
                raise ValueError(result["blocks"][0].get("text", "插件参数错误")[:240])
            return result["blocks"][0]["value"]

    def close(self):
        with self._lock:
            child, self._child = self._child, None
            if child is None:
                return
            child.stdin.close()
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
            child.stdout.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()
