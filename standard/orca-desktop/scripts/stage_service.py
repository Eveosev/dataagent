"""Bundle the existing Python + Mint analysis stack and only the data tool surfaces."""

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from panel_theme import adapt_styles

HERE = Path(__file__).resolve().parents[1]
STD = HERE.parent
WB = STD / "workbench"
sys.path[:0] = [str(WB / "scripts"), str(STD)]
from mac_app import build_server


def edit(file, before, after):
    text = file.read_text()
    if text.count(before) != 1:
        raise ValueError(f"Workbench interface changed in {file.name}, expected {before!r}")
    file.write_text(text.replace(before, after))


def build_panel(scratch, dest):
    # Stage only the shared business components. Keep other Workbench launches intact.
    work = scratch / "workbench"
    work.mkdir()
    for name in ["src", "scripts", "vendor"]:
        shutil.copytree(WB / name, work / name)
    shutil.copyfile(WB / "package.json", work / "package.json")
    (work / "node_modules").symlink_to(WB / "node_modules", target_is_directory=True)
    shutil.copytree(STD / "web", scratch / "web")
    shutil.copyfile(HERE / "panel/entry.jsx", work / "src/main.jsx")
    shutil.copyfile(HERE / "panel/context.js", work / "src/desktop-context.js")
    for sheet in (work / "src/styles").glob("*.css"):
        adapt_styles(sheet)
    shutil.copyfile(HERE / "panel/host.css", work / "src/styles/99-desktop.css")
    # One auditable overlay for the data panel. Fail if a shared component has
    # drifted instead of mutating the standalone frontend or silently dropping a hook.
    subprocess.run(
        ["git", "apply", "--no-index", "--whitespace=error", str(HERE / "workbench-adapter.patch")],
        cwd=scratch,
        check=True,
    )
    subprocess.run(["node", "scripts/build.mjs"], cwd=work, check=True)
    for filename in (
        "index.html",
        "workbench.css",
        "workbench.js",
        "notices.txt",
        "icon.svg",
        "voice-capture.js",
    ):
        shutil.copyfile(work / "dist" / filename, dest / "workbench/dist" / filename)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("dest", type=Path)
    parser.add_argument("--panel-only", action="store_true")
    parser.add_argument("--runtime-only", action="store_true")
    args = parser.parse_args()
    dest = args.dest.resolve()
    with tempfile.TemporaryDirectory(prefix="da-panel-") as tmp:
        scratch = Path(tmp)
        if not args.panel_only:
            if dest.exists():
                raise FileExistsError("Use a fresh staging directory for the bundled runtime")
            build_server(dest, scratch)
        if not args.runtime_only:
            build_panel(scratch, dest)
        for file in ("orca_panel.py", "orca_report.py"):
            shutil.copyfile(HERE / "service" / file, dest / file)
        # Apply the report command only in the staged copy of the read-only CLI.
        cli = dest / "workbench/server/project_tools.py"
        if "from orca_report import summary" not in cli.read_text():
            marker = '        if len(args) == 3 and args[0] == "schema":'
            edit(
                cli,
                marker,
                """        if len(args) == 3 and args[0] == "report":
            from orca_report import summary
            return summary(project, *args[1:])
"""
                + marker,
            )


if __name__ == "__main__":
    main()
