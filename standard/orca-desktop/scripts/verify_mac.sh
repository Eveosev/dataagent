#!/bin/bash
# Run the application in disposable profiles. No original Orca or DataAgent workspace is opened.
set -euo pipefail
here=$(cd "$(dirname "$0")/.." && pwd)
app=${1:?Supply the absolute path of the local DataAgent.app}
evidence=${2:-}
[[ "$app" == /* && -x "$app/Contents/MacOS/DataAgent" ]] || exit 1
[[ -z "$evidence" || ( "$evidence" == /* && ! -e "$evidence" && ! -L "$evidence" ) ]] || exit 1
cd "$here/.."
py="$PWD/.venv/bin/python"
export GIT_OPTIONAL_LOCKS=0 PYTHONDONTWRITEBYTECODE=1
export DATAAGENT_SERVICE="$app/Contents/Resources/dataagent-service"
test "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$app/Contents/Info.plist")" = co.modelbest.dataagent.desktop
codesign --verify --deep --strict --verbose "$app"
git apply --no-index --check --whitespace=error "$here/workbench-adapter.patch"
node --test --test-reporter=spec "$here/tests/identity.test.mjs"
"$py" -m pytest -o addopts= -q -p no:cacheprovider "$here/tests/test_panel.py" "$here/tests/test_live_embed.py" --tb=short
if [[ -n "$evidence" ]]; then
  mkdir -p "$evidence"
  "$py" "$here/tests/smoke_desktop.py" "$app" --captures "$evidence/desktop"
  "$py" "$here/tests/smoke_live_desktop.py" "$app" --captures "$evidence/live"
else
  "$py" "$here/tests/smoke_desktop.py" "$app"
  "$py" "$here/tests/smoke_live_desktop.py" "$app"
fi
