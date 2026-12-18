"""Package the local data service and a native project picker for installed Orca."""

import argparse
import json
import platform
import plistlib
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from mac_app import APP, build_server, icon


def build(dest: Path, work: Path) -> None:
    if (sys.platform, platform.machine()) != ("darwin", "arm64"):
        raise SystemExit("Apple Silicon macOS required.")
    if dest.exists() or dest.is_symlink():
        raise SystemExit("目标已存在，请选择新的输出位置。")

    bundle = work / "DataAgent.app"
    root = bundle / "Contents"
    executable = root / "MacOS/DataAgent"
    resources = root / "Resources"
    executable.parent.mkdir(parents=True)
    resources.mkdir()
    version = json.loads((APP / "package.json").read_bytes())["version"]
    info = {
        "CFBundleDisplayName": "DataAgent",
        "CFBundleName": "DataAgent",
        "CFBundlePackageType": "APPL",
        "CFBundleIdentifier": "cn.modelbest.dataagent.orca",
        "CFBundleExecutable": executable.name,
        "CFBundleIconFile": "DataAgent.icns",
        "CFBundleShortVersionString": version,
        "CFBundleVersion": version,
        "LSMinimumSystemVersion": "13.0",
        "LSApplicationCategoryType": "public.app-category.productivity",
        "NSDocumentsFolderUsageDescription": "在你选择的项目目录中保存 DataAgent 项目资料。",
    }
    (root / "Info.plist").write_bytes(plistlib.dumps(info))
    subprocess.run(
        [
            "xcrun",
            "swiftc",
            "-O",
            "-target",
            "arm64-apple-macosx13.0",
            APP / "scripts/OrcaLauncher.swift",
            "-o",
            executable,
        ],
        check=True,
    )
    subprocess.run(["npm", "run", "build"], cwd=APP, check=True)
    icon(resources, work)
    service = resources / "service"
    build_server(service, work)
    subprocess.run(
        [
            service / "runtime/python/bin/python3.12",
            "-IB",
            "-c",
            "import sys;sys.path[:0]=['.','runtime/site'];from workbench.server.orca_host import main",
        ],
        cwd=service,
        env={
            "PATH": "/usr/bin:/bin",
            "HOME": str(work),
            "DATAAGENT_MINT_HOST": str(service / "bin/mint-host"),
        },
        check=True,
    )
    subprocess.run(
        ["codesign", "--force", "--deep", "--timestamp=none", "--sign", "-", bundle],
        check=True,
    )
    subprocess.run(["codesign", "--verify", "--strict", "--deep", bundle], check=True)
    bundle.rename(dest)


def main() -> None:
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
