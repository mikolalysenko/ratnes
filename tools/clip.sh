#!/usr/bin/env sh
# Convenience launcher for tools/video (same as `python3 tools/video ...`).
set -eu
DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec python3 "$DIR/video" "$@"
