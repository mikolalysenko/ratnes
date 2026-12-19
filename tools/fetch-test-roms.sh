#!/usr/bin/env bash
# Fetch the test programs that the suite runs, at pinned commits, into DEST
# (default ./roms, which git ignores). Nothing here is vendored: each project
# keeps its own license. Needs git and network access; about 1.1 GB.
#
#   nes-test-roms/      test ROMs written against real consoles (blargg and others)
#   65x02/nes6502/v1/   SingleStepTests: every bus cycle of every 6502 opcode (MIT)
#   AccuracyCoin/       one ROM of over a hundred tests of CPU, PPU and APU details (MIT)
set -euo pipefail
dest=${1:-roms}
mkdir -p "$dest"

fetch() { # NAME URL COMMIT [SPARSE-PATH ...]
    local name=$1 url=$2 commit=$3
    shift 3
    local dir=$dest/$name
    if [[ -d $dir/.git && $(git -C "$dir" rev-parse HEAD 2>/dev/null) == "$commit" ]]; then
        echo "$name: already at $commit"
        return
    fi
    rm -rf "$dir"
    git init -q "$dir"
    git -C "$dir" remote add origin "$url"
    if (( $# )); then
        git -C "$dir" sparse-checkout set --no-cone "$@"
    fi
    git -C "$dir" fetch -q --depth 1 --filter=blob:none origin "$commit"
    git -C "$dir" -c advice.detachedHead=false checkout -q FETCH_HEAD
    [[ $(git -C "$dir" rev-parse HEAD) == "$commit" ]]
    echo "$name: fetched $commit"
}

fetch nes-test-roms https://github.com/christopherpow/nes-test-roms 95d8f621ae55cee0d09b91519a8989ae0e64753b
fetch 65x02 https://github.com/SingleStepTests/65x02 2f6980a2d95757486c7bee24355c360e40e2a224 '/nes6502/v1/*' /LICENSE
fetch AccuracyCoin https://github.com/100thCoin/AccuracyCoin df7b38b3cdd68c6af34c898960e18c58094d6a39 \
    /AccuracyCoin.nes /AccuracyCoin.asm /README.md /LICENSE
