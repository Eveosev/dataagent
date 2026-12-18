"""Build an offline Apple Silicon preview using the standard runtime and the locked Electron."""

import argparse
import json
import os
import platform
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile

from playwright.sync_api import sync_playwright

APP = Path(__file__).resolve().parents[1]
STD = APP.parent
ELECTRON = APP / "node_modules/electron/dist"


def copy(src, dest):
    if src.is_symlink() or not src.is_file():
        raise ValueError(f"Expected a regular file: {src}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)


def ignore_electron(_directory, names):
    # Keep the native menus, Chinese locale variants and English as Chromium's fallback.
    # This filters .lproj resources only, never ICU data or text input support.
    return {
        name
        for name in names
        if name in {"default_app.asar", "electron.icns", "_CodeSignature"}
        or (
            name.endswith(".lproj")
            and name.removesuffix(".lproj").split("_", 1)[0] not in {"Base", "zh", "en"}
        )
    }


def electron_notices(resources):
    notices = resources / "electron"
    copy(ELECTRON / "LICENSE", notices / "LICENSE")
    # Preserve Chromium's complete original HTML in a Finder-readable archive.
    name = "LICENSES.chromium.html"
    with ZipFile(notices / "LICENSES.chromium.zip", "x", ZIP_DEFLATED, compresslevel=9) as archive:
        archive.writestr(name, (ELECTRON / name).read_bytes())


def thin_extensions(site):
    # Only touch staged files. Never modify uv's wheel cache or a developer's environment.
    for binary in site.rglob("*"):
        if binary.suffix not in {".so", ".dylib"} or binary.is_symlink():
            continue
        archs = subprocess.check_output(["lipo", "-archs", binary], text=True).split()
        if "arm64" not in archs:
            raise ValueError(f"Expected an arm64 extension: {binary}")
        if len(archs) > 1:
            temp = binary.with_name(binary.name + ".arm64")
            subprocess.run(["lipo", binary, "-thin", "arm64", "-output", temp], check=True)
            temp.replace(binary)


def build_server(service, scratch, *, standalone=False):
    # The same checked FDE wheel, Python version, lockfile and plugin tree as standard.
    sys.path[:0] = [str(STD / "tools"), str(STD)]
    from build import MAC, runtime
    from components import fde_wheel

    from dataagent_standard.plugins import MintTools, host_path

    with MintTools():
        pass
    runtime(scratch, service, MAC, fde_wheel())
    copy(host_path(), service / "bin/mint-host")
    if standalone:
        # The desktop uses its own text transport and Mint Host for the four local tools.
        # Other consumers of build_server still have the standard cpmrt planner.
        thin_extensions(service / "runtime/site")
    else:
        copy(host_path().with_name("cpmrt"), service / "bin/cpmrt")
    for file in ("index.json", "components.lock.json"):
        copy(STD / file, service / file)
    for root, extensions in {
        STD / "dataagent_standard": {".py"},
        STD / "plugins": {".js", ".mjs", ".toml", ".json"},
        APP / "server": {".py"},
        APP / "examples": {".md", ".txt", ".csv", ".sql", ".json", ".tsv"},
    }.items():
        for source in sorted(root.rglob("*")):
            if standalone and source == APP / "server/orca_host.py":
                continue
            if source.suffix in extensions:
                copy(source, service / source.relative_to(STD))
    for name in (
        "__main__.py",
        "__init__.py",
        "dist/workbench.js",
        "dist/workbench.css",
        "dist/notices.txt",
        "dist/icon.svg",
        "dist/voice-capture.js",
        "dist/index.html",
    ):
        copy(APP / name, service / "workbench" / name)
    copy(APP / "vendor/orca.lock.json", service / "workbench/orca.lock.json")
    copy(APP / "vendor/orca/LICENSE", service / "workbench/LICENSE.orca")
    subprocess.run(
        [
            service / "runtime/python/bin/python3.12",
            "-IB",
            "-c",
            (
                "import sys;sys.path[:0]=['.','runtime/site'];"
                "from workbench.server.api import create_app;"
                "from workbench.server.discovery import require;require();"
                "from dataagent_standard.plugins import MintTools;MintTools().close()"
            ),
        ],
        cwd=service,
        env={"HOME": str(scratch), "PATH": "/usr/bin:/bin"},
        check=True,
    )


def icon(resources, work):
    icons = work / "DataAgent.iconset"
    icons.mkdir()
    with sync_playwright() as playwright:
        options = {"headless": True}
        if shell := os.getenv("PLAYWRIGHT_CHROMIUM_EXECUTABLE"):
            options["executable_path"] = shell
        browser = playwright.chromium.launch(**options)
        page = browser.new_page(viewport={"width": 1024, "height": 1024})
        page.set_content(
            "<style>body{margin:0;display:grid;place-content:center;height:100vh}svg{width:90vw}</style>"
            + (APP / "src/icon.svg").read_text()
        )
        for size in [16, 32, 128, 256, 512]:
            for factor in [1, 2]:
                edge = size * factor
                page.set_viewport_size({"width": edge, "height": edge})
                suffix = "@2x" if factor == 2 else ""
                page.screenshot(
                    path=icons / f"icon_{size}x{size}{suffix}.png", omit_background=True
                )
        browser.close()
    subprocess.run(
        ["iconutil", "-c", "icns", "-o", str(resources / "DataAgent.icns"), str(icons)], check=True
    )


def build(dest, work):
    if (sys.platform, platform.machine()) != ("darwin", "arm64"):
        raise SystemExit("Apple Silicon macOS required.")
    if dest.exists() or dest.is_symlink():
        raise SystemExit("目标已存在，请选择新的输出位置。")
    subprocess.run(["npm", "run", "build"], cwd=APP, check=True)
    if not (ELECTRON / "Electron.app/Contents/MacOS/Electron").is_file():
        # Electron 42 hydrates its platform binary on its first require().
        subprocess.run(["node", "-e", 'require("electron")'], cwd=APP, check=True)
    bundle = work / "DataAgent.app"
    shutil.copytree(
        ELECTRON / "Electron.app",
        bundle,
        symlinks=True,
        ignore=ignore_electron,
    )
    root = bundle / "Contents"
    resources = root / "Resources"
    package = json.loads((APP / "package.json").read_bytes())
    info = plistlib.loads((root / "Info.plist").read_bytes())
    info.pop("ElectronAsarIntegrity", None)
    info.update(
        CFBundleDisplayName="DataAgent",
        CFBundleDevelopmentRegion="en",
        CFBundleName="DataAgent",
        CFBundleIdentifier="cn.modelbest.dataagent.workbench",
        CFBundleExecutable="DataAgent",
        CFBundleIconFile="DataAgent.icns",
        CFBundleShortVersionString=package["version"],
        CFBundleVersion=package["version"],
        LSApplicationCategoryType="public.app-category.productivity",
        NSCameraUsageDescription="在你选择摄像头后，SkyLive 使用摄像头共享画面。",
        NSMicrophoneUsageDescription="在你发起语音或视频对话后，SkyLive 使用麦克风听取问题。",
        NSScreenCaptureUsageDescription="仅在你选择窗口共享后，将所选画面发送给配置的 SkyLive 服务。",
    )
    (root / "Info.plist").write_bytes(plistlib.dumps(info))
    (root / "MacOS/Electron").rename(root / "MacOS/DataAgent")
    for name in ("main.cjs", "preload.cjs"):
        copy(APP / "desktop" / name, resources / "app" / name)
    meta = {k: package[k] for k in ("name", "version", "productName", "description")}
    meta["main"] = "main.cjs"
    (resources / "app/package.json").write_text(json.dumps(meta, indent=2))
    electron_notices(resources)
    icon(resources, work)
    build_server(resources / "service", work, standalone=True)
    subprocess.run(
        ["codesign", "--force", "--deep", "--timestamp=none", "--sign", "-", str(bundle)],
        check=True,
    )
    subprocess.run(["codesign", "--verify", "--strict", "--deep", str(bundle)], check=True)
    bundle.rename(dest)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dest", type=Path, help="Choose a new output path ending in DataAgent.app")
    dest = parser.parse_args().dest.expanduser().absolute()
    if dest.suffix != ".app":
        parser.error("输出路径需以 .app 结尾")
    dest.parent.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=dest.parent, prefix=".build-") as tmp:
        build(dest, Path(tmp))
    print(dest)


if __name__ == "__main__":
    main()
