#!/bin/bash
# Local Apple Silicon development build. Never patch an installed app or link a global CLI.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
std=$(dirname "$here")
out=${1:?Choose a new absolute output directory}
[[ "$out" == /* && ! -e "$out" && ! -L "$out" ]] || { echo "Choose a new output directory." >&2; exit 1; }
[[ "$(uname -sm)" == 'Darwin arm64' ]] || { echo "Apple Silicon required." >&2; exit 1; }
for bin in node npm pnpm git swift codesign uv; do command -v "$bin" >/dev/null; done
export GIT_OPTIONAL_LOCKS=0 GIT_LFS_SKIP_SMUDGE=1 HUSKY=0 ORCA_PNPM_GLOBAL_VIRTUAL_STORE=0
export ORCA_COMPUTER_MACOS_SIGN_IDENTITY=- CSC_IDENTITY_AUTO_DISCOVERY=false
export ORCA_COMPUTER_MACOS_BUNDLE_ID=co.modelbest.dataagent.desktop.computer-use
export PYTHONDONTWRITEBYTECODE=1
export ORCA_ELECTRON_PACKAGE_CACHE_ROOT="${ORCA_ELECTRON_PACKAGE_CACHE_ROOT:-$HOME/Library/Caches/electron}"
py="$std/.venv/bin/python"
test -x "$py" || { echo "Run uv sync --locked in standard first." >&2; exit 1; }
DATAAGENT_FDE_WHEEL=$("$py" -c 'import sys;sys.path.insert(0,sys.argv[1]);from components import fde_wheel; print(fde_wheel().resolve())' "$std/tools")
export DATAAGENT_FDE_WHEEL
test -f "$DATAAGENT_FDE_WHEEL"
sha=9e391d93703592dabfb638e4a057bd48c2c52d3e
source_url="${ORCA_SOURCE_URL:-https://github.com/stablyai/orca.git}"
build=$(mktemp -d "${TMPDIR:-/tmp}/dataagent-mac.XXXXXXXX")
echo "Build workspace: $build"
src="$build/standard"
mkdir -p "$src/workbench"
# A private input snapshot prevents a simultaneous Workbench build changing this panel's assets.
ln -s "$(dirname "$std")/packages" "$build/packages"
cp -R "$std"/{dataagent_standard,index.json,plugins,web,tools,pyproject.toml,uv.lock,components.lock.json,orca-desktop} "$src/"
cp -R "$std"/workbench/{__init__.py,__main__.py,examples,package.json,package-lock.json,scripts,server,src,vendor} "$src/workbench/"
adapter="$src/orca-desktop"
cd "$src"
git apply --check --no-index --whitespace=error "$adapter/workbench-adapter.patch"
cd "$src/workbench"
ELECTRON_SKIP_BINARY_DOWNLOAD=1 npm ci --no-audit --no-fund --prefer-offline
npm run build
cd "$build"
git clone --depth 1 --single-branch --branch v1.4.312 "$source_url" orca
cd orca
[[ "$(git rev-parse HEAD)" == "$sha" ]] || { echo "Unexpected Orca revision." >&2; exit 1; }
git apply --check --whitespace=error "$adapter/orca-1.4.312.patch"
git apply --whitespace=error "$adapter/orca-1.4.312.patch"
mkdir -p src/main/dataagent src/renderer/src/dataagent
cp "$adapter"/main/*.ts src/main/dataagent/
cp "$adapter"/renderer/*.ts "$adapter"/renderer/*.tsx src/renderer/src/dataagent/
"$py" "$adapter/scripts/stage_service.py" "$PWD/dataagent-service"
"$py" - "$src/workbench/scripts" <<'PY'
import sys, tempfile
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from mac_app import icon
with tempfile.TemporaryDirectory(prefix="da-icon-") as folder:
    icon(Path("resources/build"), Path(folder))
PY
pnpm install --frozen-lockfile
pnpm -C mobile install --frozen-lockfile
pnpm run build:wsl-guest
pnpm run build:native
codesign --verify --deep --strict "native/computer-use-macos/.build/release/Orca Computer Use.app"
if xcrun --find xcodebuild >/dev/null 2>&1 && [[ -d "$(xcode-select -p)/Platforms/MacOSX.platform/Developer/Library/Frameworks/XCTest.framework" ]]; then
  pnpm run verify:computer-native
else
  echo 'Full Xcode not selected. Swift XCTest suite not run.' >&2
fi
pnpm run build:packages
# Omit the developer-only global symlink step in the upstream build:cli task.
node config/scripts/cli-build/build-cli.mjs
node config/scripts/cli-build/verify-cli-bin.mjs --fix-executable --fix-package-json
pnpm run ensure:electron-runtime
pnpm run tc:node
pnpm run tc:web
pnpm exec vitest run --config config/vitest.config.ts --maxWorkers 2 \
  src/renderer/src/components/tab-bar/strip/ \
  src/renderer/src/components/tab-group/drag/ \
  src/renderer/src/lib/workspace/tabs/tab-group-scoped-state.test.ts \
  src/renderer/src/store/slices/right-sidebar/right-sidebar-route.test.ts \
  src/renderer/src/components/native-chat/composer/editor/native-chat-prompt-bot-mention.test.ts \
  src/renderer/src/components/tab-group/panel/tab-group-frame.test.ts \
  src/renderer/src/components/tab-group/landing/SplitPaneLanding.test.tsx
pnpm run build:electron-vite
pnpm run verify:built-skills-cli
pnpm run build:web-from-renderer:manifest
pnpm run build:mobile-web
bash "$adapter/scripts/package_mac.sh" "$out"
