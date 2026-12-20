#!/usr/bin/env bash
# Clone pinned libretro NES cores, build them, and build the headless host.
#
# Usage:
#   tools/compare/libretro/build.sh [CORE ...]
#
# Writes everything under RATNES_LIBRETRO_DIR (default: ~/.cache/ratnes/work/mame/libretro).
# Requires cc/clang, make, and git. Does not use Homebrew or install anything.
set -euo pipefail

script_dir=$(cd -- "$(dirname -- "$0")" && pwd -P)
out_dir=${RATNES_LIBRETRO_DIR:-$HOME/.cache/ratnes/work/mame/libretro}
pins="$script_dir/pins.json"

mkdir -p "$out_dir/src" "$out_dir/cores" "$out_dir/sys"

case "$(uname -s)" in
    Darwin)
        platform=osx
        ext=dylib
        jobs=$(sysctl -n hw.ncpu)
        ;;
    Linux)
        platform=unix
        ext=so
        jobs=$(nproc)
        ;;
    *)
        echo "build.sh: unsupported OS $(uname -s)" >&2
        exit 1
        ;;
esac

echo "Building headless host -> $out_dir/host"
cc -O2 -Wall -Wextra -o "$out_dir/host" "$script_dir/host.c" -ldl

if (( $# > 0 )); then
    cores=("$@")
else
    cores=(nestopia fceumm quicknes mesen)
fi

for name in "${cores[@]}"; do
    read -r repo commit subdir core_base < <(python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))[sys.argv[2]]
print(d["repo"], d["commit"], d["subdir"], d["core"])
' "$pins" "$name")

    if [[ -f "$out_dir/cores/${core_base}.${ext}" && "$(cat "$out_dir/cores/${core_base}.commit" 2>/dev/null || true)" == "$commit" ]]; then
        echo "Cached $out_dir/cores/${core_base}.${ext} at $commit"
        continue
    fi

    src_dir="$out_dir/src/$name"
    if [[ ! -d "$src_dir/.git" ]]; then
        git clone --depth 1 "$repo" "$src_dir"
    fi
    cur=$(git -C "$src_dir" rev-parse HEAD)
    if [[ "$cur" != "$commit" ]]; then
        git -C "$src_dir" fetch --depth 1 origin "$commit"
        git -C "$src_dir" checkout --detach "$commit"
    fi

    build_dir="$src_dir/$subdir"

    # Allow simultaneous opposing D-pad directions (e.g. L+R in TAS runs).
    # FCEUmm and QuickNES expose this via *_up_down_allowed core options;
    # Nestopia and Mesen 0.9.9 libretro do not expose an option, so apply
    # an idempotent 1-line patch (no emulation logic is changed).
    if [[ "$name" == "nestopia" ]]; then
        patched=$(python3 - "$src_dir/source/core/api/NstApiInput.hpp" <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1])
s = p.read_text(encoding="utf-8")
if "allowSimulAxes(false)" in s:
    p.write_text(s.replace("allowSimulAxes(false)", "allowSimulAxes(true)", 1), encoding="utf-8")
    print("PATCHED")
PY
)
        if [[ "$patched" == "PATCHED" ]]; then
            echo "Patched Nestopia allowSimulAxes -> true (cleaning stale objects)"
            find "$src_dir/source/core" "$src_dir/libretro" -name "*.o" -delete 2>/dev/null || true
        fi
    elif [[ "$name" == "mesen" ]]; then
        python3 - "$src_dir/Libretro/libretro.cpp" <<'PY'
import sys
from pathlib import Path
p = Path(sys.argv[1])
s = p.read_text(encoding="utf-8")
needle = "\t\t_console->GetSettings()->SetFlags(EmulationFlags::AutoConfigureInput);"
if "EmulationFlags::AllowInvalidInput" not in s:
    assert needle in s, "unexpected Mesen libretro.cpp layout"
    p.write_text(s.replace(needle, needle + "\n\t\t_console->GetSettings()->SetFlags(EmulationFlags::AllowInvalidInput);", 1), encoding="utf-8")
    print("Patched Mesen 0.9.9 AllowInvalidInput")
PY
    fi

    echo "Building $name ($commit) in $build_dir"
    make -C "$build_dir" -j"$jobs" platform="$platform"
    cp "$build_dir/${core_base}.${ext}" "$out_dir/cores/${core_base}.${ext}"
    echo "$commit" > "$out_dir/cores/${core_base}.commit"
    echo "Installed $out_dir/cores/${core_base}.${ext}"
done
