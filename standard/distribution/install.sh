#!/bin/sh
# Verify in place without installing global binaries.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "$HERE/start.sh" --check
