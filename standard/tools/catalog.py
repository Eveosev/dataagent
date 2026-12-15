"""Generate and check the local app + reusable plugin index."""

import argparse
import json
import tomllib
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "index.json"


def catalogue():
    recipe = tomllib.loads((ROOT / "mint.toml").read_text())
    lock = tomllib.loads((ROOT / "mint.lock").read_text())
    components = json.loads((ROOT / "components.lock.json").read_bytes())
    product = recipe["package"]
    plugins = []
    for path in sorted((ROOT / "plugins").glob("*/mint.toml")):
        spec = tomllib.loads(path.read_text())
        meta = spec["package"]
        if meta["kind"] != "plugin" or meta["subkind"] != "js" or spec["capabilities"]:
            raise ValueError(f"非只读 JS 插件 {path}")
        files = {"mint.toml": path, "dist/index.js": path.parent / "dist/index.js"}
        if {
            p.relative_to(path.parent).as_posix() for p in path.parent.rglob("*") if p.is_file()
        } != set(files):
            raise ValueError(f"插件有未登记的文件 {path.parent}")
        plugins.append(
            {
                **meta,
                "path": str(path.parent.relative_to(ROOT)),
                "tools": spec["provides"]["tools"],
                "sha256": {name: sha256(f.read_bytes()).hexdigest() for name, f in files.items()},
            }
        )
    return {
        "schema": 1,
        "app": {
            "name": product["name"],
            "version": product["version"],
            "kind": "app",
            "recipe": "mint.toml",
            "sourceKind": product["kind"],
            "start": "./start.sh",
            "runtime": lock["core"]["version"] + "-" + lock["core"]["flavor"],
            "components": "components.lock.json",
            "ui": components["studio"]["name"],
            "plugins": [p["name"] for p in plugins],
        },
        "plugins": plugins,
    }


def check():
    if json.loads(INDEX.read_bytes()) != catalogue():
        raise ValueError("本地索引过期，请运行 python tools/catalog.py --write")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--write", action="store_true")
    if p.parse_args().write:
        INDEX.write_text(json.dumps(catalogue(), ensure_ascii=False, indent=2) + "\n")
    check()
    print("DataAgent App 与插件索引一致")
