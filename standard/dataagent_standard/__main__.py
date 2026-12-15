"""Desktop and headless entry point for DataAgent."""

import argparse
import os
import secrets
import socket
import webbrowser
from pathlib import Path

import uvicorn

from .webapp import create_app


def main():
    parser = argparse.ArgumentParser(description="DataAgent 本地数据工作台")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.getenv("DATAAGENT_PORT", "8765")),
        help="设为 0 自动选择端口",
    )
    parser.add_argument(
        "--home",
        type=Path,
        default=Path(os.getenv("DATAAGENT_HOME", Path.home() / ".dataagent-standard")),
    )
    parser.add_argument("--no-demo", action="store_true", help="不为新工作区生成合成示例")
    parser.add_argument("--open", action="store_true", help="启动后打开系统浏览器")
    parser.add_argument(
        "--container", action="store_true", help="容器内监听 0.0.0.0，仅将端口映射到宿主机回环地址"
    )
    options = parser.parse_args()
    os.umask(0o077)
    configured = os.getenv("DATAAGENT_ACCESS_TOKEN")
    if options.container and not configured:
        parser.error("容器运行时需配置 DATAAGENT_ACCESS_TOKEN，仅允许在受信网络内访问")
    token = configured or secrets.token_urlsafe(36)
    host = "0.0.0.0" if options.container else "127.0.0.1"
    app = create_app(
        options.home.expanduser(),
        token,
        demo=not options.no_demo,
        allowed_host=os.environ.get("DATAAGENT_HOSTNAME"),
    )
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((host, options.port))
        except OSError as exc:
            parser.error(f"无法绑定端口，请用 --port 0 自动选择。{exc}")
        url = f"http://127.0.0.1:{sock.getsockname()[1]}/"
        if not configured:
            url += "#access=" + token
        print("DataAgent", url, flush=True)
        if options.open and not options.container:
            app.state.when_ready = lambda: webbrowser.open(url)
        uvicorn.run(
            app,
            fd=sock.fileno(),
            host=host,
            port=sock.getsockname()[1],
            access_log=False,
            log_level="warning",
            ws_max_size=196608,
            ws_max_queue=32,
            ws_per_message_deflate=False,
            proxy_headers=False,
        )


if __name__ == "__main__":
    main()
