#!/usr/bin/env bash
# Build and test this checkout on a remote x86-64 Linux builder, for hosts
# that can't run the Rattle compiler (it is Linux-only).
#
#   tools/builder.sh dev            # make dev   (unproved build, seconds)
#   tools/builder.sh test           # make test  (unproved build + test suite)
#   tools/builder.sh trial CRATE    # try one crate's proofs, with caches; no verdict
#   tools/builder.sh run CMD ARG..  # any command inside the sandbox, at /ratnes
#
# tools/matrix.sh uses it to rerun every test ROM and update tests/expected.
#
# It copies the working tree (not .git) to the builder, then runs make inside
# tools/sandbox.sh there: no network, read-only sources, output under /work.
# Runs are serialized with a lock, since builders are small and shared.
#
# Configuration comes from the environment, or from the file named by
# RATNES_BUILDER_ENV (default ~/.config/ratnes/builder.env), which is sourced:
#
#   RATNES_BUILDER_SSH   ssh destination of the builder
#   RATNES_BUILDER_DIR   builder directory there: upstream/ bin/ roms/ trees/ work/
#   RATNES_TREE          name of this tree on the builder (default: folder name)
#   RATNES_TIMEOUT       seconds before a run is killed (default 900; 1800 for
#                        `games`, whose eight whole-game checks take about 1000)
set -euo pipefail
env_file=${RATNES_BUILDER_ENV:-$HOME/.config/ratnes/builder.env}
# shellcheck disable=SC1090
[[ -f $env_file ]] && source "$env_file"
host=${RATNES_BUILDER_SSH:?set RATNES_BUILDER_SSH (see tools/builder.sh)}
dir=${RATNES_BUILDER_DIR:?set RATNES_BUILDER_DIR (see tools/builder.sh)}
root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)
tree=${RATNES_TREE:-$(basename -- "$root")}
if [[ ! $tree =~ ^[A-Za-z0-9._-]+$ || ! $dir =~ ^/[A-Za-z0-9._/-]+$ ]]; then
    echo "builder.sh: unsafe tree or directory name" >&2
    exit 2
fi
if (( $# == 0 )); then
    echo "usage: builder.sh (dev|fast|test|TARGET.. | trial CRATE [ARG ..] | run COMMAND [ARG ..])" >&2
    exit 2
fi
limit=${RATNES_TIMEOUT:-900}
if [[ $1 == games && -z ${RATNES_TIMEOUT:-} ]]; then
    limit=1800
fi
if [[ ! $limit =~ ^[0-9]+$ ]]; then
    echo "builder.sh: RATNES_TIMEOUT must be a number of seconds" >&2
    exit 2
fi
if [[ $1 == run ]]; then
    shift
    command=("$@")
elif [[ $1 == trial ]]; then
    shift
    command=(python3 -B /ratnes/tools/trial.py "$@")
else
    command=(make OUT=/work/build RATTLE=/rattle/rattle "$@")
fi
quoted=$(printf ' %q' "${command[@]}")
ssh_opts=(-o BatchMode=yes -o ConnectTimeout=15 -o ClearAllForwardings=yes)

# The tree is unpacked beside the last one and swapped in only once this run
# holds the lock, so a run that is still going keeps the tree it started with.
# It is touched after unpacking: tar restores the directory's old date, and the
# sweep of abandoned copies below goes by date, so a waiting copy would be swept.
stamp=$$-$RANDOM
# COPYFILE_DISABLE keeps macOS tar from adding ._ files.
COPYFILE_DISABLE=1 tar -C "$root" --no-xattrs --no-mac-metadata --exclude .git --exclude './build' --exclude './bazel-*' \
    --exclude '__pycache__' --exclude '*.nes' -cf - . |
    ssh "${ssh_opts[@]}" "$host" "set -e; s=$dir/trees/$tree.in.$stamp; rm -rf \"\$s\"; mkdir -p \"\$s\"; \
        tar -C \"\$s\" -xf -; touch \"\$s\""

exec ssh "${ssh_opts[@]}" "$host" "set -e; cd $dir; exec 9<$dir/lock; flock 9; d=$dir/trees/$tree; \
    rm -rf \"\$d\"; mv \"\$d.in.$stamp\" \"\$d\"; \
    find $dir/trees -maxdepth 1 -name '*.in.*' -mmin +240 -exec rm -rf {} +; \
    exec env RATNES_BUILDER=$dir RATNES_PROJECT=\$d RATNES_WORK=$dir/work/$tree \
    timeout --kill-after=10 $limit $dir/bin/sandbox.sh$quoted"
