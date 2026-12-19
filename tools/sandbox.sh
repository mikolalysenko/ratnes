#!/usr/bin/env bash
# Run a command next to the pinned compiler with no network, no capabilities,
# a memory limit, and a read-only view of the toolchain and of this project.
#
#   RATNES_BUILDER  a directory holding upstream/ (from preview-toolchain.sh)
#                   and, optionally, roms/ (from tools/fetch-test-roms.sh) and
#                   games/ (your own cartridge dumps, for tests that are
#                   skipped without them; never part of this repository)
#   RATNES_PROJECT  the source tree to show at /ratnes (default: this checkout)
#   RATNES_WORK     the only writable directory, shown at /work
#                   (default: $RATNES_BUILDER/work)
#   RATNES_MEMORY   the memory limit, 1500M by default
set -euo pipefail
if (( $# == 0 )) || [[ -z $1 || $1 == -* ]]; then
    echo "usage: sandbox.sh COMMAND [ARG ...]" >&2
    exit 2
fi
unset CDPATH
builder=$(cd -- "${RATNES_BUILDER:?set RATNES_BUILDER to the builder directory}" && pwd -P)
project=$(cd -- "${RATNES_PROJECT:-$(dirname -- "$0")/..}" && pwd -P)
work=${RATNES_WORK:-$builder/work}
if [[ -L $work ]]; then
    echo "sandbox work directory must be a private directory" >&2
    exit 2
fi
mkdir -p -- "$work" "$builder/roms" "$builder/games"
work=$(cd -- "$work" && pwd -P)
ulimit -c 0
exec systemd-run --user --scope --quiet \
    -p MemoryMax="${RATNES_MEMORY:-1500M}" -p MemorySwapMax=128M -p TasksMax=512 -- \
    nice -n 10 bwrap --unshare-all --die-with-parent --new-session --cap-drop ALL \
    --ro-bind /usr /usr --symlink usr/bin /bin --symlink usr/lib /lib --symlink usr/lib64 /lib64 \
    --ro-bind /etc/alternatives /etc/alternatives \
    --tmpfs /tmp --dev /dev --proc /proc \
    --ro-bind "$builder/upstream" /upstream --symlink /upstream /rattle \
    --ro-bind "$builder/roms" /roms \
    --ro-bind "$builder/games" /games \
    --ro-bind "$project" /ratnes \
    --bind "$work" /work --chdir /ratnes \
    --clearenv --setenv HOME /work --setenv LANG C.UTF-8 \
    --setenv PATH /usr/bin:/upstream/rattle/build \
    --setenv ANTT_CACHE_DIR /work/cache \
    --setenv RATNES_ROMS /roms \
    --setenv RATNES_GAMES /games \
    -- "$@"
