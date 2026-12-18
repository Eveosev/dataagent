"""Run a single loopback instance with an unguessable, process-scoped entry URL."""

import argparse
import os
import secrets
import socket
import sys
import threading
from pathlib import Path

import uvicorn

from dataagent_standard.plugins import MintTools

from .server.api import create_app
from .server.store import Database


def main():
    default = (
        Path.home() / "Library/Application Support/DataAgent Workbench"
        if sys.platform == "darwin"
        else Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share"))
        / "dataagent-workbench"
    )
    parser = argparse.ArgumentParser(description="DataAgent 工作区")
    parser.add_argument("--home", type=Path, default=os.getenv("DATAAGENT_WORKBENCH_HOME", default))
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--fde-root", type=Path, default=os.getenv("DATAAGENT_FDE_ROOT"))
    parser.add_argument("--desktop", action="store_true")
    args = parser.parse_args()
    os.umask(0o077)
    if args.fde_root and not (args.fde_root / ".fde").is_dir():
        parser.error("请选择已有授权的 FDE 项目目录。")
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock, MintTools() as host:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("127.0.0.1", args.port))
        sock.listen()
        origin = f"http://127.0.0.1:{sock.getsockname()[1]}"
        secret = secrets.token_urlsafe(32)
        store = Database(args.home, host, args.fde_root, desktop=args.desktop)
        app = create_app(store, origin, secret)
        server = uvicorn.Server(
            uvicorn.Config(
                app,
                access_log=False,
                log_level="warning",
                ws_max_size=256_000,
                proxy_headers=False,
                timeout_graceful_shutdown=5,
            )
        )
        if args.desktop:
            # The desktop owns this server. Close on a clean quit and if the parent dies.
            def monitor():
                sys.stdin.buffer.read(1)
                server.should_exit = True

            threading.Thread(target=monitor, daemon=True).start()
        print(f"{origin}/enter?key={secret}", flush=True)
        server.run(sockets=[sock])


if __name__ == "__main__":
    main()
