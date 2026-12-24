#!/usr/bin/env bash
# Fetch the test programs that the suite runs, at pinned commits, into DEST
# (default ./roms, which git ignores). Nothing here is vendored: each project
# keeps its own license. Needs git and network access; about 1.1 GB.
#
#   nes-test-roms/      test ROMs written against real consoles (blargg and others)
#   65x02/nes6502/v1/   SingleStepTests: every bus cycle of every 6502 opcode (MIT)
#   AccuracyCoin/       one ROM of over a hundred tests of CPU, PPU and APU details (MIT)
#   holy-mapperel/      cartridge PCB/mapper tests for NROM, MMC1, UxROM, CNROM, MMC3, AxROM, etc. (Zlib)
#   Famicom-Tests/      Heemin's tests of SAX and of the Namco 163 (DBPL v1.1)
#   rambo1/             tests of Tengen's RAMBO-1 mapper, run on a console with the chip (MIT)
#   full_nes_palette/   blargg's demo of every colour, which nes-test-roms lacks; his site is gone,
#                       so it comes from the Internet Archive's copy
#   nes-audio-tests/    Brad Smith's sound tests, expansion chips included ("may be freely redistributed
#                       and modified for any purpose")
#   little-things-nes/  Damian Yerrick's small programs, some of them mapper tests (zlib, all-permissive or CC0)
#   nestests/           Richard Calvi's test of the MMC5's multiplier (MIT)
#   MesenTests/         tests that their authors posted on forums.nesdev.org for people to run, with no
#                       license; MesenCE keeps copies in its recordings, which equal the authors' files
#                       (vrc6test's original is on a file host and was not compared)
#   INC2007Alignment/   100thCoin's test of the extra writes of INC $2007, offered in its readme for
#                       people to run on their consoles; no license
#   2nd2006/            fred's test of the second write to $2006, put up for people to run; no license
#   nesdev-forum/       more tests of the same kind, straight from the posts; these may be missing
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

unpack() { # ARCHIVE DIR: a zip or a tar.gz
    python3 -I -c 'import shutil, sys, zipfile
shutil.unpack_archive(sys.argv[1], sys.argv[2], "zip" if zipfile.is_zipfile(sys.argv[1]) else "gztar")' "$1" "$2"
}

fetch() { # NAME URL COMMIT [SPARSE-PATH ...]
    local name=$1 url=$2 commit=$3
    shift 3
    local dir=$dest/$name
    if [[ -d $dir/.git && $(git -C "$dir" rev-parse HEAD 2>/dev/null) == "$commit" ]]; then
        # The paths wanted of that commit may have changed since.
        if (( $# )); then
            git -C "$dir" sparse-checkout set --no-cone "$@"
        fi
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

unpack_7z() { # ARCHIVE DIR
    if command -v 7z >/dev/null 2>&1; then
        7z x -y -o"$2" "$1" >/dev/null
    elif command -v 7za >/dev/null 2>&1; then
        7za x -y -o"$2" "$1" >/dev/null
    elif command -v bsdtar >/dev/null 2>&1; then
        bsdtar -xf "$1" -C "$2"
    else
        echo "need 7z, 7za, or bsdtar to extract $1" >&2
        exit 1
    fi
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
    curl -fsSL --retry 8 --retry-delay 15 --retry-all-errors "$url" -o "$arc"
    local got
    got=$(sha256_file "$arc")
    if [[ $got != "$want" ]]; then
        echo "$name: SHA-256 mismatch: got $got, want $want" >&2
        exit 1
    fi
    rm -rf "$dir"
    mkdir -p "$dir"
    unpack_7z "$arc" "$dir"
    printf '%s\n' "$want" > "$stamp"
    echo "$name: fetched $want"
}

fetch_zip() { # NAME URL SHA256
    local name=$1 url=$2 want=$3
    local dir=$dest/$name
    if [[ -f $dir/.sha256 && $(cat "$dir/.sha256") == "$want" ]]; then
        echo "$name: already at $want"
        return
    fi
    rm -rf "$dir"
    mkdir -p "$dir"
    local arc=$dir/.part
    curl -fsSL --retry 8 --retry-delay 15 --retry-all-errors "$url" -o "$arc"
    local got
    got=$(sha256_file "$arc")
    if [[ $got != "$want" ]]; then
        rm -rf "$dir"
        echo "$name: SHA-256 mismatch: got $got, want $want" >&2
        exit 1
    fi
    unpack "$arc" "$dir"
    rm -f "$arc"
    printf '%s\n' "$want" > "$dir/.sha256"
    echo "$name: fetched $want"
}

fetch_file() { # NAME FILE URL SHA256
    local name=$1 file=$dest/$1/$2 url=$3 want=$4
    if [[ -f $file && $(sha256_file "$file") == "$want" ]]; then
        echo "$name: already at $want"
        return
    fi
    mkdir -p "$dest/$name"
    curl -fsSL --retry 8 --retry-delay 15 --retry-all-errors "$url" -o "$file.part"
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

# MesenCE's recordings are zip files with the ROM in them. Only the ROM is taken: what the
# recording expects is what Mesen showed, not what the test's author says.
unpack_recordings() { # DIR
    find "$1" -name '*.mtp' -print0 | while IFS= read -r -d '' file; do
        [[ -f ${file%.mtp}.nes ]] || python3 -I -c 'import sys, zipfile
rom = zipfile.ZipFile(sys.argv[1]).read("TestRom.nes")
open(sys.argv[2], "wb").write(rom)' "$file" "${file%.mtp}.nes"
    done
}

# An attachment of a post on forums.nesdev.org, unpacked into nesdev-forum/NAME. The forum is not
# a mirror and may be down, so a failed download leaves the test out (tests/test_suites.py skips
# it) instead of stopping everything. A file with other contents is still an error.
forum_wait=0
fetch_forum() { # NAME ATTACHMENT-ID SHA256 [FILE]: FILE names an attachment that is a bare ROM
    local name=nesdev-forum/$1 id=$2 want=$3 file=${4:-}
    local dir=$dest/$name
    if [[ -f $dir/.sha256 && $(cat "$dir/.sha256") == "$want" ]]; then
        echo "$name: already at $want"
        return
    fi
    rm -rf "$dir"
    mkdir -p "$dir"
    local arc=$dir/.part
    sleep "$forum_wait"
    forum_wait=3
    if ! curl -fsSL --retry 2 --retry-delay 10 --max-time 120 -A docs-reader \
        "https://forums.nesdev.org/download/file.php?id=$id" -o "$arc"; then
        rm -rf "$dir"
        echo "$name: NOT FETCHED (attachment $id); its tests will be skipped" >&2
        return
    fi
    local got
    got=$(sha256_file "$arc")
    if [[ $got != "$want" ]]; then
        rm -rf "$dir"
        echo "$name: SHA-256 mismatch: got $got, want $want" >&2
        exit 1
    fi
    if [[ -n $file ]]; then
        mv "$arc" "$dir/$file"
    elif [[ $(head -c 2 "$arc") == 7z ]]; then
        unpack_7z "$arc" "$dir"
        rm -f "$arc"
    else
        unpack "$arc" "$dir"
        rm -f "$arc"
    fi
    printf '%s\n' "$want" > "$dir/.sha256"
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
    '/saxtest/*' '/n163_rammirroringtest/*' '/n163_addresswrappingtest/*' /LICENSE.md
fetch rambo1 https://github.com/teaguecl/nes_tengen_rambo1_research 19f06123a05d8d8e183a13dec31d9b6ef19f3554 \
    '/rom/build/*.nes' /LICENSE
fetch_file full_nes_palette full_nes_palette.nes \
    http://web.archive.org/web/20230826074735id_/http://www.slack.net/~ant/nes-hacks/full_nes_palette.nes \
    715494583c17c3884923e47032374da12f0a8aac3b5e68dc59a29fd02f005033
fetch_file allpads allpads.nes https://github.com/pinobatch/allpads-nes/releases/download/v0.09/allpads.nes \
    9ce022805eb472e4ad9a9a7b101a685a86267c6448cc47176b14ee95d0c4afb9
fetch nes-audio-tests https://github.com/bbbradsmith/nes-audio-tests 99ef107f3f3ffe19f72937507ca0820a4f5c34cd \
    '/build/*.nes' '/*.s' /readme.md
fetch_zip little-things-nes \
    https://github.com/pinobatch/little-things-nes/releases/download/v20.10/little-things-nes-20.10.zip \
    5742a8f220ef0bafd2cd9ed436c4a5faa9f17bb25b08a6fc26001a3cd31679be
fetch_zip nestests https://github.com/calcwatch/nestests/releases/download/v0.1.2/nestests.zip \
    765f060d2fe42d77612ba48260e54f1d4632594dd803fb6a06cfd0201d5bb127
fetch MesenTests https://github.com/nesdev-org/MesenTests 30d3fef97a1014b0f6b5c7e760e33d4481bb68a1 \
    '/NES/APU/test_apu_2/*' '/NES/CPU/dma_sync_test/*' '/NES/Mappers/Homebrew Mappers/31_test_*' \
    '/NES/Mappers/Submappers/*' '/NES/Mappers/VRC2-4/vrctest*' '/NES/Mappers/VRC6/*'
unpack_recordings "$dest/MesenTests/NES"
fetch INC2007Alignment https://github.com/100thCoin/NES-INC2007Alignment 52d6c686512eb67c96866df729e18351d7615cdc \
    /INC2007Alignment.nes /readme.txt
fetch 2nd2006 https://github.com/FredYeye/2nd2006 9a79ef4dd0ec4ed27cac2b3c44a55a2438f5d1bf \
    /roms/2nd2006_next_level.nes /README.md
fetch_forum mmc1atest 21640 ee5769f620dca1d83c3e8a10bcdb7b8eeb277faafb9d44b2ee023a824e177d27
fetch_forum mmc5ramsize 16392 b79200c15e3f075f6bd8de79f6fb1a5c5acead37434cc071f675969360da7496
fetch_forum mmc3irqtest 19311 28bcbe1c0fa85d12be952f0f63f670a2aa4dea93ef66c056b81f885ca1b80c78 mmc3irqtest.nes
fetch_forum n163_soundram 23590 2aa7f3c7ee28e6a8bf82d018f86cd6c968e96da80dc5e92c76c78afdd1e1a3a4
fetch_forum n163wraptest 30469 f448c8cee0ea63e78225bde772358df81d8d140bf353481dfba0a920b456ee86 n163wraptest.nes
fetch_forum apu_phase_reset 7496 ed071932973f4d41cdc94b079cba1208ac788ca09e72bdea69fdf7ea0a3e44e7
fetch_forum dma_sync_test 5896 395d7ca703d9244df5585d36b1155611753241315ed5212b3c23ee27df9ce578
fetch_forum oamtest3 1537 bf93375d24a82d30e80e1f822e9c1f507ba3a950ca552e6d57bb1bd7353cf7c2
fetch_forum bxrom_512k_test 2247 f533808987faf4ec81389eacbf6365db27f586ce3467d17ee364dd84023b0b32 bxrom_512k_test.nes
fetch_forum ppu_2000_glitch 617 9c0ce9220962bd5cfff6268d8d4041cc44a1084d4fdbcd131e415bae6a1ea8d4
fetch_forum ppu_2100_glitch 14219 6082e49efc785662433758af8301c4718f6ed2c1d80fd3db722641cc9dd966d1 ppu_2100_glitch.nes
fetch_forum ppu_2005_glitch 14229 d81e5f890a219f4f3b3df5ea59a1e4f6f3082ca1dae4fef6821e923b6cea3b46 ppu_2005_glitch.nes
fetch_forum ppu_2406_glitch 14228 bf52f744fca28e8a9f48e73760b638ce08355abb4b6e2b43565bae5b9898af1e ppu_2406_glitch.nes
fetch_forum 2nd2006-256 8004 45c9a5dc28ecbd0ad7a45dfecb3a0b44c0d9bafe37d9307bf82979be0e51c131
fetch_forum split_scroll_test 14105 31b99e6fe6dabc83ab7f5ba8510cc071955bbceec4eacb855a8654ba1666ebf8
fetch_forum split_scroll_test_v2 14205 9b71d3195f1bd34db5f41d4f3ac881737b38072ebf4cd37994c9e23106046bc1
fetch_forum catcmono 18788 671d8e8af8c7545d2fd01dcd893bb4d0f065de1219b42374ef9b5a88b02b5972
fetch_forum emph2_sparkle_test 18796 883af91614b6dd4e30287ca8489a21ab0a936c3d2d2048c2a3ac0c326721657d emph2_sparkle_test.nes
fetch_forum dmc_dma_start_test_v2 17640 e724dd16fe66c95e5b1aa09bc0f15d22af1bdab99f00e073bea048fad0678e63
fetch_forum apu_register_activation_test 21447 05d002e20875f1167c070d2cc3e2207fc5f213469ccec7e2433d2a693c449d52
fetch_forum dmc_dma_implicit_stop_test 21622 46d0187dc6bb48d368f0e5432d6f882d7f8fd0f3fd885901b6b2bdf347737fc1 dmc_dma_implicit_stop_test.nes
fetch_forum dmc_dma_explicit_stop_test 21621 f9e8add18ec6a127176262e3d5693cd469e065e7568da53a02e53ad680c6cc02 dmc_dma_explicit_stop_test.nes
fetch_forum dmc_dma_status_test 23659 27fd9f4c14e908d73f3debec084558c42d85c161c4bbc7243e3e82ecab6595ea dmc_dma_status_test.nes
fetch_forum dmc_dma_implicit_stop_level_test 27379 a8f0c71773925a2d7c1649769d06bc01069dd70f10ab00ee99b2d5c86d79a14c dmc_dma_implicit_stop_level_test.nes
fetch_forum dmc_irq 21615 693bc65510e663de62532b88cd4bee84ce6230f38084ab5f27d6aa8160ccb9df dmc_irq.nes
