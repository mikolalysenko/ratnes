#!/usr/bin/env bash
# Measures what the emulator runs and writes OUT/profile/ratnes.txt, which guides O3 when it builds the
# emulator. README.md, beside this, says how to start it. It runs where the compiler and the games are:
#
#   tools/profile/remake.sh [OUT] [RATTLE]
#
# OUT is the build folder and RATTLE the pinned compiler's tree; the defaults are those of
# tools/sandbox.sh. The counting compiler is built once and then kept in OUT/profile.
set -euo pipefail
cd "$(dirname "$0")/../.."
out=${1:-/work/build}
rattle=${2:-/rattle/rattle}
work=$out/profile
mkdir -p "$work"

if [[ ! -x $work/counting ]] || find tools/profile/{build.py,routines.py,counting.patch,compiler} -newer "$work/counting" | grep -q .; then
    python3 -B tools/profile/build.py --rattle "$rattle" --work "$work"
fi

# measure LINES PROFILE: builds the emulator with counters, guided by that profile, and plays the games.
measure() {
    make OUT="$work" RATTLE="$rattle" COMPILER="$work/counting" PROFILE="$2" fast > "$work/make.log" 2>&1 ||
        { cat "$work/make.log" >&2; exit 1; }
    python3 -B tools/profile/train.py "$1" "$work/ratnes-fast" "$work/$1.txt"
}

# The hot calls come first: once they are inlined, the functions have other blocks to count. That also
# brings out calls that had hidden among the rest, so this goes on until a round finds none.
: > "$work/hot.txt"
for round in 1 2 3 4 5; do
    measure calls "$work/hot.txt"
    grep -vxF -f "$work/hot.txt" "$work/calls.txt" > "$work/new.txt" || break
    cat "$work/new.txt" >> "$work/hot.txt"
done
measure functions "$work/hot.txt"
cat "$work/hot.txt" "$work/functions.txt" > "$work/ratnes.txt"
wc "$work/ratnes.txt"
