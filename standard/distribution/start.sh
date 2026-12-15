#!/bin/sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
export DATAAGENT_MINT_HOST="$HERE/bin/mint-host"
exec "$HERE/runtime/python/bin/python3.12" -IBS "$HERE/launch.py" "$@"
