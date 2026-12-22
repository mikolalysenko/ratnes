#!/usr/bin/env bash
# Fetch the test programs that the suite runs, at pinned commits, into DEST
# (default ./roms, which git ignores). Nothing here is vendored: each project
# keeps its own license. Needs git and network access; about 1.1 GB.
#
#   nes-test-roms/      test ROMs written against real consoles (blargg and others)
#   65x02/nes6502/v1/   SingleStepTests: every bus cycle of every 6502 opcode (MIT)
#   AccuracyCoin/       one ROM of over a hundred tests of CPU, PPU and APU details (MIT)
#   holy-mapperel/      cartridge PCB/mapper tests for NROM, MMC1, UxROM, CNROM, MMC3, AxROM, etc. (Zlib)
#   Famicom-Tests/      Heemin's SAX addressing-mode test (DBPL v1.1)
#   rambo1/             tests of Tengen's RAMBO-1 mapper, run on a console with the chip (MIT)
#   full_nes_palette/   blargg's demo of every colour, which nes-test-roms lacks; his site is gone,
#                       so it comes from the Internet Archive's copy
set -euo pipefail
dest=${1:-roms}
mkdir -p "$dest"

sha256_file() {
    if command -v sha256sum >/dev/null 2>&1; then
        sha256sum "$1" | awk '{print $1}'
    else
        shasum -a 256 "$1" | awk '{print $1}'
    fi
}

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

fetch_7z() { # NAME URL SHA256
    local name=$1 url=$2 want=$3
    local dir=$dest/$name
    local stamp=$dir/.sha256
    if [[ -f $stamp && $(cat "$stamp") == "$want" ]]; then
        echo "$name: already at $want"
        return
    fi
    local tmp
    tmp=$(mktemp -d)
    trap 'rm -rf "$tmp"' RETURN
    local arc=$tmp/archive.7z
    curl -fsSL "$url" -o "$arc"
    local got
    got=$(sha256_file "$arc")
    if [[ $got != "$want" ]]; then
        echo "$name: SHA-256 mismatch: got $got, want $want" >&2
        exit 1
    fi
    rm -rf "$dir"
    mkdir -p "$dir"
    if command -v 7z >/dev/null 2>&1; then
        7z x -y -o"$dir" "$arc" >/dev/null
    elif command -v 7za >/dev/null 2>&1; then
        7za x -y -o"$dir" "$arc" >/dev/null
    elif command -v bsdtar >/dev/null 2>&1; then
        bsdtar -xf "$arc" -C "$dir"
    else
        echo "$name: need 7z, 7za, or bsdtar to extract $arc" >&2
        exit 1
    fi
    printf '%s\n' "$want" > "$stamp"
    echo "$name: fetched $want"
}

fetch_file() { # NAME FILE URL SHA256
    local name=$1 file=$dest/$1/$2 url=$3 want=$4
    if [[ -f $file && $(sha256_file "$file") == "$want" ]]; then
        echo "$name: already at $want"
        return
    fi
    mkdir -p "$dest/$name"
    curl -fsSL --retry 5 --retry-delay 10 "$url" -o "$file.part"
    local got
    got=$(sha256_file "$file.part")
    if [[ $got != "$want" ]]; then
        rm -f "$file.part"
        echo "$name: SHA-256 mismatch: got $got, want $want" >&2
        exit 1
    fi
    mv "$file.part" "$file"
    echo "$name: fetched $want"
}

fetch nes-test-roms https://github.com/christopherpow/nes-test-roms 95d8f621ae55cee0d09b91519a8989ae0e64753b
fetch 65x02 https://github.com/SingleStepTests/65x02 2f6980a2d95757486c7bee24355c360e40e2a224 '/nes6502/v1/*' /LICENSE
fetch AccuracyCoin https://github.com/100thCoin/AccuracyCoin df7b38b3cdd68c6af34c898960e18c58094d6a39 \
    /AccuracyCoin.nes /AccuracyCoin.asm /README.md /LICENSE
fetch_7z holy-mapperel \
    https://github.com/pinobatch/holy-mapperel/releases/download/v0.02/holy-mapperel-bin-0.02.7z \
    70f85671e21f293599baebb662faeb06a4c04e9c9ceb283d96d4197f09e4ce7a
fetch Famicom-Tests https://github.com/HeeminTV/Famicom-Tests e4c11fdd102f765320daef2a7ec412d39b81bac3 \
    '/saxtest/*' /LICENSE.md
fetch rambo1 https://github.com/teaguecl/nes_tengen_rambo1_research 19f06123a05d8d8e183a13dec31d9b6ef19f3554 \
    '/rom/build/*.nes' /LICENSE
fetch_file full_nes_palette full_nes_palette.nes \
    http://web.archive.org/web/20230826074735id_/http://www.slack.net/~ant/nes-hacks/full_nes_palette.nes \
    715494583c17c3884923e47032374da12f0a8aac3b5e68dc59a29fd02f005033
