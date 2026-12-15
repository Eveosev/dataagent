"""Resolve content-addressed private components. Never run code from an unpinned checkout."""

import argparse
import json
import os
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = json.loads((ROOT / "components.lock.json").read_bytes())
ASSETS = ROOT / "assets" / "studio-ui"


def verify(payload, expected, name):
    if sha256(payload).hexdigest() != expected:
        raise ValueError(f"{name} 摘要不一致，请核对版本和来源")
    return payload


def read_ui(read):
    pin = LOCK["studio"]
    raw = verify(read("index.json"), pin["indexSha256"], "Studio UI index.json")
    index = json.loads(raw)
    if (
        index["schema"] != 1
        or any(index[k] != pin[k] for k in ("name", "version"))
        or index["webRoot"] != "web"
        or index["entries"] != {"script": "studio.js", "style": "studio.css"}
    ):
        raise ValueError("Studio UI 索引或入口不兼容")
    result = {"index.json": raw}
    for file, digest in index["files"].items():
        if Path(file).name != file or Path(file).suffix not in (".css", ".js", ".svg"):
            raise ValueError("不接受非静态 UI 文件")
        result[file] = verify(read("web/" + file), digest, file)
    return result


def verify_ui(out=ASSETS):
    content = read_ui(lambda name: (out / name.removeprefix("web/")).read_bytes())
    if {p.name for p in out.iterdir()} != set(content) or any(
        p.is_symlink() for p in out.iterdir()
    ):
        raise ValueError("Studio 资源目录出现未登记的文件")
    return content


@contextmanager
def studio_files():
    pin = LOCK["studio"]
    with tempfile.TemporaryDirectory() as temp:
        repo = os.getenv("STUDIO_REPO") or temp

        def git(*args):
            return subprocess.check_output(
                ["git", "-C", repo, *args],
                env={**os.environ, "GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0"},
            )

        if repo == temp:
            git("init", "--bare", "-q")
            git(
                "fetch",
                "-q",
                "--no-tags",
                "--depth=1",
                os.getenv("STUDIO_REPOSITORY", pin["repository"]),
                pin["commit"],
            )
        yield lambda name: git("show", pin["commit"] + ":" + name)


def frozen_builder():
    pin = LOCK["studio"]
    path = ROOT / ".local" / pin["commit"] / "frozen_build.py"
    if not path.exists():
        with studio_files() as read:
            data = verify(read(pin["builderPath"]), pin["builderSha256"], pin["builderPath"])
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    verify(path.read_bytes(), pin["builderSha256"], pin["builderPath"])
    return path


def prepare_ui():
    pin = LOCK["studio"]
    if ASSETS.is_dir() and not os.getenv("STUDIO_UI_DIR") and not os.getenv("STUDIO_REPO"):
        return verify_ui()
    if package := os.getenv("STUDIO_UI_DIR"):
        content = read_ui(lambda name: (Path(package) / name).read_bytes())
    else:
        with studio_files() as read:
            content = read_ui(lambda name: read(pin["package"] + "/" + name))
    ASSETS.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ASSETS.parent) as temp:
        new = Path(temp) / "bundle"
        new.mkdir()
        for path, data in content.items():
            (new / path).write_bytes(data)
        verify_ui(new)
        if ASSETS.exists():
            ASSETS.rename(Path(temp) / "previous")
        new.rename(ASSETS)
    return content


def fde_wheel(required=True):
    pin = LOCK["fde"]
    filename = pin["filename"]
    candidates = [
        ROOT / ".local" / filename,
        Path.home() / "Vibe/AgentCPM-OS/work/fde-environment-explorer/dist" / filename,
    ]
    if location := os.getenv("DATAAGENT_FDE_WHEEL"):
        candidates = [Path(location).resolve()]
        required = True
    for path in candidates:
        if path.is_file():
            verify(path.read_bytes(), pin["sha256"], pin["name"])
            return path
    if required:
        raise FileNotFoundError(f"请将 DATAAGENT_FDE_WHEEL 指向 {filename}")
    return None


def install_wheel(python, wheel):
    subprocess.run(
        [
            "uv",
            "pip",
            "install",
            "--offline",
            "--python",
            str(python),
            "--no-deps",
            "--reinstall",
            str(wheel),
        ],
        check=True,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-fde", action="store_true")
    parser.add_argument("--ui-only", action="store_true")
    args = parser.parse_args()
    prepare_ui()
    print("Studio UI 已核验", LOCK["studio"]["commit"])
    if not args.ui_only:
        if wheel := fde_wheel(args.require_fde):
            install_wheel(sys.executable, wheel)
        else:
            print("未找到 FDE wheel，本次仅提供本地分析，详见 README。", file=sys.stderr)
