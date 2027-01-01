#!/usr/bin/env bash
# Build and test this checkout on a remote x86-64 Linux builder, for hosts
# that can't run the Rattle compiler (it is Linux-only).
#
#   tools/builder.sh dev            # make dev   (unproved build, seconds)
#   tools/builder.sh test           # make test  (unproved build + test suite)
#   tools/builder.sh trial CRATE    # try one crate's proofs, with caches; no verdict
#   tools/builder.sh run CMD ARG..  # any command inside the sandbox, at /ratnes
#   tools/builder.sh files          # only list the files that would be sent
#
# tools/matrix.sh uses it to rerun every test ROM and update tests/expected.
#
# It copies the files that git tracks, as they are in the working tree, to the
# builder. A new file goes along after `git add` (or `git add -N`), or with
# RATNES_SEND_NEW=1, which takes every new file that git doesn't ignore. Others
# are named and stay here. ROM images are never sent. Then it runs make inside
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
#   RATNES_MEMORY        the memory limit of the run, such as 3G (default 1500M);
#                        others use the builder too, so only as much as it takes
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")/.." && pwd -P)

# The names of the files to send, each with a NUL behind it. The comparison
# tools put their job lists into .compare_batch_tmp, which git ignores.
to_send() {
    local name
    {
        git ls-files -z --cached
        [[ -z ${RATNES_SEND_NEW:-} ]] || git ls-files -z --others --exclude-standard
        [[ ! -d .compare_batch_tmp ]] || find .compare_batch_tmp -type f -print0
    } | while IFS= read -r -d '' name; do
        case $name in
            *.[nN][eE][sS] | *.[fF][dD][sS] | *.[uU][nN][fF] | *.[uU][nN][iI][fF]) continue ;;
        esac
        # A file that is deleted here but not yet in git has no contents to send.
        if [[ -f $name || -L $name ]]; then
            printf '%s\0' "$name"
        fi
    done
}

cd -- "$root"
if [[ $(git rev-parse --show-toplevel 2>/dev/null) != "$root" ]]; then
    echo "builder.sh: $root is not a git checkout, so it can't tell which files belong to it" >&2
    exit 2
fi
if [[ ${1:-} == files ]]; then
    to_send | tr '\0' '\n'
    exit 0
fi
if [[ -z ${RATNES_SEND_NEW:-} ]]; then
    new=$(git ls-files --others --exclude-standard)
    if [[ -n $new ]]; then
        echo "builder.sh: not sent, since git doesn't track them (git add -N, or RATNES_SEND_NEW=1):" >&2
        head -n 10 <<< "$new" | sed 's/^/    /' >&2
        count=$(wc -l <<< "$new")
        (( count <= 10 )) || echo "    and $(( count - 10 )) more" >&2
    fi
fi
env_file=${RATNES_BUILDER_ENV:-$HOME/.config/ratnes/builder.env}
# shellcheck disable=SC1090
[[ -f $env_file ]] && source "$env_file"
host=${RATNES_BUILDER_SSH:?set RATNES_BUILDER_SSH (see tools/builder.sh)}
dir=${RATNES_BUILDER_DIR:?set RATNES_BUILDER_DIR (see tools/builder.sh)}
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
memory=${RATNES_MEMORY:-1500M}
if [[ ! $memory =~ ^[0-9]+[MG]$ ]]; then
    echo "builder.sh: RATNES_MEMORY must be a size such as 1500M or 3G" >&2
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
to_send | COPYFILE_DISABLE=1 tar -C "$root" --no-xattrs --no-mac-metadata --null -T - -cf - |
    ssh "${ssh_opts[@]}" "$host" "set -e; s=$dir/trees/$tree.in.$stamp; rm -rf \"\$s\"; mkdir -p \"\$s\"; \
        tar -C \"\$s\" -xf -; touch \"\$s\""

exec ssh "${ssh_opts[@]}" "$host" "set -e; cd $dir; exec 9<$dir/lock; flock 9; d=$dir/trees/$tree; \
    rm -rf \"\$d\"; mv \"\$d.in.$stamp\" \"\$d\"; \
    find $dir/trees -maxdepth 1 -name '*.in.*' -mmin +240 -exec rm -rf {} +; \
    exec env RATNES_BUILDER=$dir RATNES_PROJECT=\$d RATNES_WORK=$dir/work/$tree \
    RATNES_MEMORY=$memory \
    timeout --kill-after=10 $limit $dir/bin/sandbox.sh$quoted"
