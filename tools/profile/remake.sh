#!/usr/bin/env bash
# Measures what racecheck runs and writes OUT/profile/ratnes.txt, which guides O3 when it builds the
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

# measure LINES PROFILE: builds racecheck with counters, guided by that profile, and plays the games.
measure() {
    make OUT="$work" RATTLE="$rattle" compiler="$work/counting" profile="$2" racecheck > "$work/make.log" 2>&1 ||
        { cat "$work/make.log" >&2; exit 1; }
    python3 -B tools/profile/train.py "$1" "$work/racecheck" "$work/$1.txt"
}

# The hot calls come first: once they are inlined, the functions have other blocks to count.
measure calls ""
measure functions "$work/calls.txt"
cat "$work/calls.txt" "$work/functions.txt" > "$work/ratnes.txt"
wc "$work/ratnes.txt"
