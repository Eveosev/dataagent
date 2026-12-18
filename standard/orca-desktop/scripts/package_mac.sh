#!/bin/bash
# Run in the pinned, built Orca checkout. Never modify an installed application.
set -euo pipefail
export GIT_OPTIONAL_LOCKS=0 CSC_IDENTITY_AUTO_DISCOVERY=false
export ORCA_COMPUTER_MACOS_SIGN_IDENTITY=- ORCA_COMPUTER_MACOS_BUNDLE_ID=co.modelbest.dataagent.desktop.computer-use
output=${1:?Provide a new absolute output path}
[[ "$output" = /* && ! -e "$output" && ! -L "$output" ]] || { echo "Choose a new output directory." >&2; exit 1; }
test -f out/renderer/.orca-web-client-files.json
test -f out/mobile-web/index.html
test -f dataagent-service/orca_panel.py
test -f dataagent-service/orca_report.py
test -f resources/build/DataAgent.icns
cp LICENSE dataagent-service/LICENSE.orca
pnpm exec electron-builder --config config/electron-builder.config.cjs --mac dir --arm64 --publish never --config.directories.output="$output"
app="$output/mac-arm64/DataAgent.app"
entitlements="$PWD/resources/build/entitlements.mac.plist"
# Local ad hoc seal. Leave Orca's independently entitled tools untouched.
for framework in "$app/Contents/Frameworks/"*.framework; do
  codesign --force --deep --sign - --timestamp=none "$framework"
done
for helper in "$app/Contents/Frameworks"/DataAgent\ Helper*.app; do
  codesign --force --sign - --timestamp=none --entitlements "$entitlements" "$helper"
done
codesign --force --sign - --timestamp=none --entitlements "$entitlements" "$app"
codesign --verify --deep --strict --verbose "$app"
test "$(/usr/libexec/PlistBuddy -c 'Print :CFBundleIdentifier' "$app/Contents/Info.plist")" = co.modelbest.dataagent.desktop
test -x "$app/Contents/MacOS/DataAgent"
test -x "$app/Contents/Resources/dataagent-service/bin/mint-host"
printf '%s\n' "$app"
