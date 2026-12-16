#!/usr/bin/env python3
"""Build locally indexed plugins or a verified, offline Mint app. Never publish."""

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory

from bundle import bundle
from catalog import check
from components import ASSETS, LOCK, ROOT, fde_wheel, frozen_builder, prepare_ui

MAC = "aarch64-apple-darwin"
LINUX = "x86_64-unknown-linux-musl"
PYTHON_TARGET = {MAC: "macos-aarch64-none", LINUX: "linux-x86_64-musl"}


def run(*args, cwd=ROOT, **kwargs):
    subprocess.run(args, cwd=cwd, check=True, **kwargs)


def app_base(work, target, builder):
    recipe = work / "recipe"
    recipe.mkdir()
    shutil.copy(ROOT / "mint.toml", recipe)
    shutil.copy(
        ROOT / ("mint.linux-amd64.lock" if target == LINUX else "mint.lock"), recipe / "mint.lock"
    )
    shutil.copytree(ROOT / "skills", recipe / "skills")
    out = work / "frozen"
    if target == LINUX:
        cmd = [
            sys.executable,
            str(frozen_builder()),
            "--recipe",
            recipe,
            "--out",
            out,
            "--platform",
            "linux/amd64",
        ]
        if builder:
            cmd += ["--builder-image", builder]
        run(*cmd)
        stage = out / "agent"
        # Studio's receipt describes the base only. Do not label the extended tree with its hash.
        for file in ("BUILD.json", "DELIVERABLE.sha256"):
            (stage / file).rename(work / file)
    else:
        if (sys.platform, platform.machine()) != ("darwin", "arm64"):
            raise ValueError("macOS 成品需在 Apple Silicon 上构建")
        run("cpmos", "-y", "--locked", "package", "restore", cwd=recipe)
        run("cpmos", "-y", "--frozen", "build", "--check", cwd=recipe)
        run("cpmos", "-y", "--frozen", "build", "--out", out, cwd=recipe)
        (stage,) = out.glob("standard-*-" + MAC)
    if json.loads((stage / "manifest.json").read_bytes())["target"] != target:
        raise ValueError("构建目标不一致")
    return stage


def python_base(target):
    spec = "cpython-" + LOCK["python"] + "-" + PYTHON_TARGET[target]
    root = Path(
        os.getenv("DATAAGENT_PYTHON_DIR")
        or subprocess.check_output(["uv", "python", "dir"], text=True).strip()
    )
    python = root / spec
    if not python.exists():
        run("uv", "python", "install", "--no-bin", "--install-dir", root, spec)
    if not (python / "bin/python3.12").is_file():
        raise FileNotFoundError(f"请安装受 uv 管理的 {spec}")
    return python


def runtime(work, stage, target, wheel):
    source = python_base(target)
    py = stage / "runtime/python"
    (py / "bin").mkdir(parents=True)
    shutil.copy2(source / "bin/python3.12", py / "bin/python3.12")
    ignored = shutil.ignore_patterns(
        "__pycache__", "*.pyc", "*.a", "site-packages", "test", "tests", "idlelib", "tkinter"
    )
    shutil.copytree(source / "lib/python3.12", py / "lib/python3.12", ignore=ignored)
    for lib in (source / "lib").glob("libpython3.12.*"):
        if not lib.is_symlink():
            shutil.copy2(lib, py / "lib")
    requirements = work / "requirements.txt"
    run(
        "uv",
        "export",
        "--locked",
        "--no-dev",
        "--no-editable",
        "--no-header",
        "--no-annotate",
        "--output-file",
        requirements,
        stdout=subprocess.DEVNULL,
    )
    site = work / "site"
    run(
        "uv",
        "pip",
        "install",
        "--python",
        sys.executable,
        "--python-version",
        "3.12",
        "--python-platform",
        target,
        "--target",
        site,
        "--no-deps",
        "-r",
        requirements,
        wheel,
    )
    # Avoid console shebangs, developer paths and local build metadata.
    shutil.copytree(
        site,
        stage / "runtime/site",
        ignore=shutil.ignore_patterns(
            ".lock", "bin", "__pycache__", "*.pyc", "direct_url.json", "uv_cache.json", "REQUESTED"
        ),
    )


def build_dictation(stage, *, required=False):
    """Bundle optional on-device Mandarin dictation without a dependency on Xcode at runtime."""
    sdk = 0
    if sys.platform == "darwin":
        try:
            version = subprocess.check_output(
                ["xcrun", "--sdk", "macosx", "--show-sdk-version"], text=True
            )
            sdk = int(version.split(".")[0])
        except (OSError, subprocess.CalledProcessError, ValueError):
            pass
    if sdk < 26:
        if required:
            raise SystemExit("编译本机中文听写需要 macOS 和 macOS 26 或以上 SDK")
        print("当前 SDK 无法编译本机中文听写，保留 DGX 模型复述与浏览器听写。")
        return
    dest = stage / "bin/dataagent-dictation"
    dest.parent.mkdir(parents=True, exist_ok=True)
    run(
        "xcrun",
        "swiftc",
        "-O",
        "-target",
        "arm64-apple-macosx13.0",
        "native/Dictation.swift",
        "-o",
        dest,
    )


def assemble(stage, target):
    for name in ("launch.py", "install.sh", "start.sh", "USAGE.md"):
        shutil.copy2(ROOT / "distribution" / name, stage / name)
    if target == LINUX:
        shutil.copy2(ROOT / "distribution/Dockerfile", stage)
    else:
        shutil.copy2(ROOT / "distribution/DataAgent.command", stage)
        build_dictation(stage)
    for file in ("index.json", "components.lock.json", "package.json"):
        shutil.copy2(ROOT / file, stage)
    for name in ("dataagent_standard", "web", "plugins", "samples", "examples"):
        root = ROOT / name
        for item in root.rglob("*"):
            if item.is_symlink():
                raise ValueError(f"不接受符号链接 {item}")
            if item.is_file() and item.suffix in {
                ".py",
                ".js",
                ".mjs",
                ".css",
                ".svg",
                ".html",
                ".toml",
                ".csv",
                ".json",
            }:
                dest = stage / item.relative_to(ROOT)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, dest)
    shutil.copytree(ASSETS, stage / "assets/studio-ui")


def package_plugins(out):
    check()
    out.mkdir(parents=True, exist_ok=True)
    index = json.loads((ROOT / "index.json").read_bytes())
    with TemporaryDirectory(dir=out) as tmp:
        for plugin in index["plugins"]:
            run("mint", "--offline", "pack", ROOT / plugin["path"], "--out", tmp)
        files = list(Path(tmp).glob("*.mint.tar.zst"))
        if len(files) != len(index["plugins"]):
            raise ValueError("插件归档不完整")
        for plugin in index["plugins"]:
            filename = plugin["name"].replace("/", "-") + "-" + plugin["version"] + ".mint.tar.zst"
            file = Path(tmp) / filename
            with file.open("rb") as stream:
                plugin["artifact"] = {
                    "filename": filename,
                    "sha256": file_digest(stream, "sha256").hexdigest(),
                }
            file.replace(out / file.name)
    (out / "index.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n")
    (out / "SHA256SUMS").write_text(
        "".join(
            f"{p['artifact']['sha256']}  {p['artifact']['filename']}\n" for p in index["plugins"]
        )
    )


def package_app(out, target, builder):
    check()
    wheel = fde_wheel()
    prepare_ui()
    out.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="dataagent-build-") as tmp:
        work = Path(tmp).resolve()
        stage = app_base(work, target, builder)
        runtime(work, stage, target, wheel)
        assemble(stage, target)
        archive = bundle(stage, work / "release")
        run("mint", "release", "--dry-run", "--artifact", archive)
        if target == MAC:
            run(stage / "install.sh", cwd=work)
        else:
            run(
                "docker",
                "run",
                "--rm",
                "--network",
                "none",
                "--platform",
                "linux/amd64",
                "-v",
                f"{stage}:/app:ro",
                "--user",
                "10001:10001",
                "alpine:3.22",
                "/app/install.sh",
            )
        for file in archive.parent.iterdir():
            shutil.copy2(file, out / file.name)
        print("已验证", out / archive.name)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=["plugins", "app", "dictation"])
    p.add_argument(
        "--target", choices=[MAC, LINUX], default=MAC if sys.platform == "darwin" else LINUX
    )
    p.add_argument("--builder-image", default=os.getenv("DATAAGENT_BUILDER"))
    p.add_argument("--out", type=Path, default=ROOT / "out")
    args = p.parse_args()
    destination = args.out.resolve()
    if args.mode == "dictation":
        build_dictation(ROOT / ".local", required=True)
    elif args.mode == "plugins":
        package_plugins(destination / "plugins")
    else:
        package_app(destination, args.target, args.builder_image)
