"""Start an unpacked distribution, independent of cwd and PYTHONPATH."""

import json
import sys
from hashlib import file_digest
from pathlib import Path
from tempfile import TemporaryDirectory

root = Path(__file__).resolve().parent
sys.path[:0] = [str(root), str(root / "runtime/site")]


def check():
    manifest = json.loads((root / "manifest.json").read_bytes())
    if manifest["manifest"]["package"]["kind"] != "app":
        raise SystemExit("需要 kind=app 制品")
    for key, meta in manifest["files"].items():
        path = root / key
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root):
            raise SystemExit(f"交付文件路径无效 {key}")
        with path.open("rb") as stream:
            if file_digest(stream, "sha256").hexdigest() != meta["sha256"]:
                raise SystemExit(f"交付文件校验失败 {key}")
    from io import BytesIO
    from zipfile import ZipFile

    from dataagent_standard.exports import knowledge_zip
    from dataagent_standard.plugins import MintTools
    from dataagent_standard.webapp import create_app
    from dataagent_standard.workspace import Workspace, public_preview

    with TemporaryDirectory() as home, MintTools() as host:
        app = create_app(Path(home), "offline-self-check-only".ljust(48, "0"))
        if not any(
            getattr(r, "path", None) == "/api/analysis/sessions/{sid}/voice" for r in app.routes
        ):
            raise SystemExit("实时语音接口自检失败")
        for asset in [
            "skylive/orb.svg",
            "voice-capture.js",
            "duplex.js",
            "voice-playback.js",
            "collaborate.js",
            "traces.js",
        ]:
            if not (root / "web" / asset).is_file():
                raise SystemExit(f"工作台缺少资源 {asset}")
        w = Workspace(home, host)
        source = w.index()["sources"][0]["id"]
        sample = w.context(source)
        result = w.result(sample["history"][0]["id"])
        if public_preview(result)["insights"]["top"]["label"] != "华东":
            raise SystemExit("SkyLive 分析示例自检失败")
        with ZipFile(BytesIO(knowledge_zip(sample))) as skills:
            if skills.testzip() or not skills.read("analysis-runbook/SKILL.md"):
                raise SystemExit("知识包自检失败")
        checks = w.evaluate(source)
        if (
            not result["evidence"]
            or len(host.catalog) != 4
            or not checks
            or not all(c["ok"] for c in checks)
        ):
            raise SystemExit("插件、FDE 或离线样例未通过")
        print(
            json.dumps(
                {
                    "kind": "app",
                    "target": manifest["target"],
                    "files": len(manifest["files"]),
                    "fde": sample["source"]["fde"]["version"],
                    "tools": sorted(host.catalog),
                    "amount": checks[0]["actual"],
                    "status": "ok",
                },
                ensure_ascii=False,
            )
        )


if __name__ == "__main__":
    if sys.argv[1:] == ["--check"]:
        check()
    else:
        from dataagent_standard.__main__ import main

        main()
