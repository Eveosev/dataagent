"""Extend a cpmos dist using Mint's v1 file inventory and Go Hash1 convention."""

import base64
import json
import subprocess
import tarfile
from hashlib import file_digest, sha256
from pathlib import Path


def inventory(directory: Path) -> dict:
    result = {}
    for path in sorted(directory.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"不收录符号链接 {path}")
        name = path.relative_to(directory).as_posix()
        if name == "manifest.json" or path.is_dir():
            continue
        if not path.is_file() or "\n" in name or "\\" in name or ".." in name.split("/"):
            raise ValueError(f"非法文件路径 {path}")
        with path.open("rb") as stream:
            digest = file_digest(stream, "sha256").hexdigest()
        stat = path.stat()
        result[name] = {"sha256": digest, "size": stat.st_size, "exec": bool(stat.st_mode & 0o111)}
    return dict(sorted(result.items()))


def dirhash(files: dict) -> str:
    digest = sha256()
    for name, item in sorted(files.items()):
        digest.update(f"{item['sha256']}  {name}\n".encode())
    return "h1:" + base64.b64encode(digest.digest()).decode()


def bundle(directory: Path, output: Path) -> Path:
    manifest = directory / "manifest.json"
    spec = json.loads(manifest.read_bytes())
    package = spec["manifest"]["package"]
    if spec["v"] != 1 or package["kind"] != "app" or dirhash(spec["files"]) != spec["dirhash"]:
        raise ValueError("不支持当前 cpmos 归档格式")
    files = inventory(directory)
    spec.update(files=files, dirhash=dirhash(files))
    manifest.write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n")
    output.mkdir(exist_ok=True, parents=True)
    dest = output / (
        package["name"].replace("/", "-")
        + "-"
        + package["version"]
        + "-"
        + spec["target"]
        + ".mint.tar.zst"
    )
    tmp = dest.with_suffix(".partial")
    with (
        tmp.open("wb") as sink,
        subprocess.Popen(["zstd", "-q", "-3", "-c"], stdin=subprocess.PIPE, stdout=sink) as zipper,
    ):
        with (
            zipper.stdin,
            tarfile.open(fileobj=zipper.stdin, mode="w|", format=tarfile.GNU_FORMAT) as tar,
        ):
            for name in ["manifest.json", *files]:
                file = directory / name
                info = tarfile.TarInfo(name)
                info.mtime = 946684800  # 2000-01-01, compatible with secondary ZIP exports.
                info.size = file.stat().st_size
                info.mode = 0o755 if files.get(name, {}).get("exec") else 0o644
                with file.open("rb") as stream:
                    tar.addfile(info, stream)
        if zipper.wait():
            raise RuntimeError("zstd 归档失败")
    tmp.replace(dest)
    with dest.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    dest.with_suffix(".zst.sha256").write_text(f"{digest}  {dest.name}\n")
    return dest
