"""Run AccuracyCoin through `ratnes run --movie --peek --png` and check results.

Usage:
    python3 tests/accuracycoin_matrix.py --write [--expected PATH] [--frames N]
    python3 tests/accuracycoin_matrix.py --markdown [--expected PATH]

The list of suites, test names, and result RAM addresses is parsed directly
from `$RATNES_ROMS/AccuracyCoin/AccuracyCoin.asm` at runtime (never copied into
the repository), and verified against the test count stated in `README.md`.

Results are read from console RAM with `--peek` and independently cross-checked
against the results table PNG drawn by the ROM (`--png`). `--write` refuses to
write and exits 1 if the run did not finish, any result byte cannot be decoded,
the ROM's tallies disagree, or the screen disagrees with RAM.

`--markdown` prints a summary table by suite: tests, passed, failed, other.
"""
import argparse
import os
import re
import struct
import subprocess
import sys
import tempfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPECTED_PATH = os.path.join(ROOT, "tests", "expected", "accuracycoin.txt")

# Boot takes ~20 frames to reach the main menu NMI; running all 147 tests
# completes around frame 3720. 4500 leaves ~780 frames (~13s) of margin.
DEFAULT_BOOT_FRAMES = 30
DEFAULT_FRAMES = 4500
DEFAULT_WALL_TIMEOUT = 300

# RAM addresses from AccuracyCoin.asm.
ADDR_RUNNING_ALL = 0x0035   # RunningAllTests
ADDR_TEST_TALLY = 0x0037    # PostAllTestTally
ADDR_PASS_TALLY = 0x0038    # PostAllPassTally
ADDR_SKIP_TALLY = 0x003F    # AllTestMenuTotalSkipped
ADDR_NMI_JMP = 0x0700       # $4C LO HI -> PressStartToContinue when finished
ADDR_NMI_LO = 0x0701
ADDR_NMI_HI = 0x0702
STATUS_ADDRS = (
    ADDR_RUNNING_ALL,
    ADDR_TEST_TALLY,
    ADDR_PASS_TALLY,
    ADDR_SKIP_TALLY,
    ADDR_NMI_JMP,
    ADDR_NMI_LO,
    ADDR_NMI_HI,
)

# Error/success code alphabet matching AccuracyCoin.asm's AsciiToCHR table:
# tiles $00-$09 are '0'-'9', $0A-$23 are 'A'-'Z'.
CODE_ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
# Tiles used on the post-all-tests results screen (AccuracyCoin.asm).
TILE_SPACE = 0x24
TILE_SLASH = 0x33
TILE_FAIL_BASE = 0x40
TILE_SKIPPED = 0xC9
GRID_COLS = 22
GRID_ROWS = 10
# Table cells start at nametable $2106 (col 6, row 8) with X scroll = 8.
GRID_X0 = 40
GRID_Y0 = 64
# "Tests passed: X / Y" sits at nametable row 20 ($2285..).
PASS_TEXT_Y = 160

CONST_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(\$[0-9A-Fa-f]+|\d+)", re.M)
TOKEN_RE = re.compile(r'"[^"]*"|[^,]+')
README_COUNT_RE = re.compile(r"This ROM currently has\s+(\d+)\s+tests\b")
OUTCOME_RE = re.compile(r"^(pass|fail (?:[0-9A-Z]|hang)|skipped|not-run)$")


def ratnes_bin():
    return os.environ.get("RATNES", "build/ratnes-dev")


def roms_root():
    return os.environ.get("RATNES_ROMS", "roms")


def ac_dir():
    return os.path.join(roms_root(), "AccuracyCoin")


def _strip_comment(line):
    in_quote = False
    for idx, ch in enumerate(line):
        if ch == '"':
            in_quote = not in_quote
        elif ch == ";" and not in_quote:
            return line[:idx]
    return line


def _parse_special_strings(asm, consts):
    m = re.search(
        r"^PrintTextSpecialStrings:\s*\n(.*?)"
        r"^PrintTextSpecOffsets:\s*\n\s*\.byte\s+([^\n]+)\n"
        r"^PrintTextSpecLengths:\s*\n\s*\.byte\s+([^\n]+)",
        asm,
        re.M | re.S,
    )
    if not m:
        raise ValueError("AccuracyCoin.asm: missing PrintTextSpecialStrings table")
    blob = "".join(re.findall(r'"([^"]*)"', m.group(1)))
    offsets = [int(x.strip()) for x in m.group(2).split(",")]
    lengths = [int(x.strip()) for x in m.group(3).split(",")]
    if len(offsets) != len(lengths):
        raise ValueError("AccuracyCoin.asm: PrintTextSpecOffsets/Lengths length mismatch")
    by_byte = {0xF0 + i: blob[o:o + l] for i, (o, l) in enumerate(zip(offsets, lengths))}
    return {
        name: by_byte[val]
        for name, val in consts.items()
        if name.startswith("str_") and val in by_byte
    }


def _expand_text(expr, str_tokens):
    out = []
    for raw in TOKEN_RE.findall(expr):
        tok = raw.strip()
        if not tok:
            continue
        if tok.startswith('"') and tok.endswith('"'):
            out.append(tok[1:-1])
        elif tok in str_tokens:
            out.append(str_tokens[tok])
        elif tok.startswith("$"):
            if int(tok[1:], 16) != 0xFF:
                raise ValueError(f"AccuracyCoin.asm: unexpected byte {tok!r} in text {expr!r}")
        else:
            raise ValueError(f"AccuracyCoin.asm: unknown text token {tok!r} in {expr!r}")
    return "".join(out)


def _norm_space(text):
    return re.sub(r"\s+", " ", text).strip()


def parse_readme_test_count(readme_path):
    with open(readme_path, encoding="utf-8", errors="replace") as src:
        text = src.read()
    m = README_COUNT_RE.search(text)
    if not m:
        raise ValueError(f"{readme_path}: could not find test count line")
    return int(m.group(1))


def parse_tests(asm_path, readme_path=None):
    """Parse (suite_idx, row_idx, suite_name, test_name, result_addr) tuples.

    Excludes DRAW tests (whose result address is on page 3, $03FF).
    When `readme_path` is given (or README.md exists beside `asm_path`), fails
    loudly if the parsed test count is smaller than the count in README.md.
    """
    with open(asm_path, encoding="utf-8", errors="replace") as src:
        asm = src.read()

    consts = {}
    for name, val in CONST_RE.findall(asm):
        consts[name] = int(val[1:], 16) if val.startswith("$") else int(val)

    str_tokens = _parse_special_strings(asm, consts)

    tt = re.search(r"^TableTable:\s*\n(.*?)^EndTableTable:", asm, re.M | re.S)
    if not tt:
        raise ValueError(f"{asm_path}: missing TableTable..EndTableTable")
    suite_labels = re.findall(r"\.word\s+([A-Za-z_][A-Za-z0-9_]*)", tt.group(1))
    if not suite_labels:
        raise ValueError(f"{asm_path}: empty TableTable")

    tests = []
    seen_addrs = set()
    seen_names = set()
    for suite_idx, label in enumerate(suite_labels):
        sm = re.search(
            rf"^{re.escape(label)}:\s*\n(.*?)^\s*\.byte\s+\$FF\b",
            asm,
            re.M | re.S,
        )
        if not sm:
            raise ValueError(f"{asm_path}: missing suite block {label}")
        suite_raw = []
        row_idx = 0
        for raw_line in sm.group(1).splitlines():
            line = _strip_comment(raw_line).strip()
            if not line:
                continue
            if line.startswith(".byte "):
                suite_raw.append(_expand_text(line[6:].strip(), str_tokens))
            elif line.startswith(("table ", "tblf1 ", "tblf2 ")):
                macro = line.split(None, 1)[0]
                parts = [p.strip() for p in TOKEN_RE.findall(line[len(macro):].strip())]
                if len(parts) < 4:
                    raise ValueError(f"{asm_path}: bad {macro} row: {line!r}")
                res_sym = parts[-2]
                if res_sym not in consts:
                    raise ValueError(f"{asm_path}: unknown result symbol {res_sym!r}")
                addr = consts[res_sym]
                if (addr >> 8) == 3:
                    continue
                if not (0x0400 <= addr <= 0x04FF):
                    raise ValueError(f"{asm_path}: result {res_sym}=${addr:04X} outside $0400-$04FF")
                name_parts = parts[:-2]
                if name_parts and name_parts[-1] == "$FF":
                    name_parts = name_parts[:-1]
                suite_name = _norm_space("".join(suite_raw))
                test_name = _norm_space(_expand_text(",".join(name_parts), str_tokens))
                full_name = f"{suite_name} / {test_name}"
                if addr in seen_addrs:
                    raise ValueError(f"{asm_path}: duplicate result address ${addr:04X}")
                if full_name in seen_names:
                    raise ValueError(f"{asm_path}: duplicate test name {full_name!r}")
                seen_addrs.add(addr)
                seen_names.add(full_name)
                tests.append({
                    "suite_idx": suite_idx,
                    "row_idx": row_idx,
                    "suite": suite_name,
                    "name": test_name,
                    "key": full_name,
                    "addr": addr,
                })
                row_idx += 1

    if readme_path is None:
        candidate = os.path.join(os.path.dirname(asm_path), "README.md")
        if os.path.exists(candidate):
            readme_path = candidate
    if readme_path is not None:
        expected_count = parse_readme_test_count(readme_path)
        if len(tests) < expected_count:
            raise ValueError(
                f"{asm_path}: parsed {len(tests)} tests, fewer than README count {expected_count}"
            )
    return tests


def decode_result(val):
    """Decode one AccuracyCoin RAM result byte into its ratchet outcome string."""
    if not (0 <= val <= 0xFF):
        raise ValueError(f"result byte out of range: {val!r}")
    if val == 0xFF:
        return "skipped"
    kind = val & 0x03
    if kind == 0:
        if val != 0:
            raise ValueError(f"unexpected not-run result byte: ${val:02X}")
        return "not-run"
    if kind == 1:
        return "pass"
    if kind == 2:
        code = val >> 2
        if code >= len(CODE_ALPHABET):
            raise ValueError(f"fail code out of range in byte ${val:02X} (code={code})")
        return f"fail {CODE_ALPHABET[code]}"
    raise ValueError(f"test still in progress: ${val:02X}")


def parse_peek_output(stdout):
    """Extract `{addr: val}` from `ratnes run --peek` stdout lines."""
    ram = {}
    for line in stdout.decode("utf-8", errors="replace").splitlines():
        if not line.startswith("peek "):
            continue
        item = line[5:].strip()
        addr_s, sep, val_s = item.partition("=")
        if not sep:
            raise ValueError(f"malformed peek line: {line!r}")
        ram[int(addr_s, 16)] = int(val_s, 16)
    return ram


def check_finished(ram, expected_total):
    """Return an error message if RAM shows the all-tests run did not finish."""
    missing = [a for a in STATUS_ADDRS if a not in ram]
    if missing:
        return f"missing status peek addresses: {[f'${a:04X}' for a in missing]}"
    if ram[ADDR_RUNNING_ALL] != 0:
        return f"RunningAllTests ($0035) is ${ram[ADDR_RUNNING_ALL]:02X}, expected $00"
    if ram[ADDR_TEST_TALLY] != expected_total:
        return (
            f"PostAllTestTally ($0037) is {ram[ADDR_TEST_TALLY]}, "
            f"expected {expected_total}"
        )
    if ram[ADDR_NMI_JMP] != 0x4C:
        return f"NMI trampoline ($0700) is ${ram[ADDR_NMI_JMP]:02X}, expected $4C (JMP)"
    if (ram[ADDR_NMI_LO] | (ram[ADDR_NMI_HI] << 8)) == 0:
        return "NMI trampoline target ($0701-$0702) is $0000"
    return None


def build_movie(boot_frames=DEFAULT_BOOT_FRAMES, start=(0, 0, 0)):
    """Build an `.rnm` movie that waits for the menu and presses Start. `start` is the position of
    the clocks at power-on: alignment, dot offset and whether the first cycle is a get cycle."""
    alignment, dot_offset, get_first = start
    lines = [
        "rnm 1",
        "region ntsc",
        "power-on.ram fill:00",
        f"power-on.alignment {alignment}",
        "port0 gamepad",
        "port1 none",
        "port2 none",
        f"power-on.get-first {get_first}",
        f"power-on.dot-offset {dot_offset}",
    ]
    for _ in range(boot_frames):
        lines.append("f . ........ -")
    # Press Start for two frames (cursor starts at the top of page 1,
    # triggering AutomaticallyRunEveryTestInROM), then release.
    lines.append("f . ....T... -")
    lines.append("f . ....T... -")
    lines.append("f . ........ -")
    return "\n".join(lines) + "\n"


def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    if pb <= pc:
        return b
    return c


def read_png_rgb(path):
    """Minimal pure-stdlib reader for 8-bit non-interlaced RGB/RGBA PNGs."""
    with open(path, "rb") as src:
        if src.read(8) != b"\x89PNG\r\n\x1a\n":
            raise ValueError(f"{path}: not a PNG file")
        width = height = bit_depth = color_type = interlace = None
        idat = bytearray()
        while True:
            header = src.read(8)
            if len(header) < 8:
                raise ValueError(f"{path}: truncated PNG chunk")
            length, ctype = struct.unpack(">I4s", header)
            data = src.read(length)
            src.read(4)  # CRC
            if ctype == b"IHDR":
                width, height, bit_depth, color_type, _comp, _filt, interlace = (
                    struct.unpack(">IIBBBBB", data)
                )
            elif ctype == b"IDAT":
                idat.extend(data)
            elif ctype == b"IEND":
                break
    if bit_depth != 8 or color_type not in (2, 6) or interlace != 0:
        raise ValueError(
            f"{path}: unsupported PNG format depth={bit_depth} type={color_type} interlace={interlace}"
        )
    bpp = 4 if color_type == 6 else 3
    stride = width * bpp
    raw = zlib.decompress(idat)
    rows = []
    pos = 0
    prev = bytearray(stride)
    for _ in range(height):
        filt = raw[pos]
        pos += 1
        cur = bytearray(raw[pos:pos + stride])
        pos += stride
        if filt == 1:
            for i in range(bpp, stride):
                cur[i] = (cur[i] + cur[i - bpp]) & 0xFF
        elif filt == 2:
            for i in range(stride):
                cur[i] = (cur[i] + prev[i]) & 0xFF
        elif filt == 3:
            for i in range(stride):
                a = cur[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + ((a + prev[i]) >> 1)) & 0xFF
        elif filt == 4:
            for i in range(stride):
                a = cur[i - bpp] if i >= bpp else 0
                b = prev[i]
                c = prev[i - bpp] if i >= bpp else 0
                cur[i] = (cur[i] + _paeth(a, b, c)) & 0xFF
        elif filt != 0:
            raise ValueError(f"{path}: unknown PNG filter {filt}")
        rows.append(cur)
        prev = cur
    return width, height, bpp, rows


def _extract_chr(rom_path):
    with open(rom_path, "rb") as src:
        rom = src.read()
    if rom[:4] != b"NES\x1a":
        raise ValueError(f"{rom_path}: not an iNES image")
    prg_size = rom[4] * 16384
    chr_size = rom[5] * 8192
    trainer = 512 if (rom[6] & 0x04) else 0
    start = 16 + trainer + prg_size
    if chr_size < 4096 or start + chr_size > len(rom):
        raise ValueError(f"{rom_path}: invalid CHR ROM size")
    return rom[start:start + chr_size]


def _chr_mask(chr_data, tile_idx, target_bits):
    tile = chr_data[tile_idx * 16:(tile_idx + 1) * 16]
    return tuple(
        (((tile[y] >> (7 - x)) & 1) | (((tile[y + 8] >> (7 - x)) & 1) << 1)) in target_bits
        for y in range(8)
        for x in range(8)
    )


def _cell_pixels(rows, bpp, x0, y0):
    return [
        tuple(rows[y0 + dy][(x0 + dx) * bpp:(x0 + dx) * bpp + 3])
        for dy in range(8)
        for dx in range(8)
    ]


def _is_blue_dominant(rgb):
    return rgb[2] > rgb[0] and rgb[2] > rgb[1]


def _is_red_dominant(rgb):
    return rgb[0] > rgb[1] and rgb[0] > rgb[2]


def read_screen_results(png_path, rom_path):
    """Independently decode the AccuracyCoin results grid and summary line from PNG."""
    width, height, bpp, rows = read_png_rgb(png_path)
    if width != 256 or height != 240:
        raise ValueError(f"{png_path}: expected 256x240 image, got {width}x{height}")

    chr_data = _extract_chr(rom_path)
    fail_masks = {
        _chr_mask(chr_data, TILE_FAIL_BASE + i, {1}): CODE_ALPHABET[i]
        for i in range(len(CODE_ALPHABET))
    }
    digit_masks = {_chr_mask(chr_data, i, {3}): str(i) for i in range(10)}
    slash_mask = _chr_mask(chr_data, TILE_SLASH, {3})
    space_mask = _chr_mask(chr_data, TILE_SPACE, {3})
    skipped_mask = _chr_mask(chr_data, TILE_SKIPPED, {1})

    bg = _cell_pixels(rows, bpp, 0, 0)[0]
    cells = {}
    passed = failed = skipped = 0
    for col in range(GRID_COLS):
        for row in range(GRID_ROWS):
            px = _cell_pixels(rows, bpp, GRID_X0 + col * 8, GRID_Y0 + row * 8)
            colors = set(px)
            if colors == {bg}:
                continue
            if len(colors) == 1:
                c = next(iter(colors))
                if _is_blue_dominant(c):
                    cells[(col, row)] = "pass"
                    passed += 1
                    continue
                raise ValueError(f"unrecognized solid cell at ({col}, {row}): {c}")
            # Two-color cell: skipped tile, fail tile, or pass tile with sprite overlay.
            corners = (px[0], px[7], px[56], px[63])
            bg_c = max(set(corners), key=corners.count)
            mask = tuple(p != bg_c for p in px)
            if _is_red_dominant(bg_c):
                if mask not in fail_masks:
                    raise ValueError(f"unrecognized fail glyph at ({col}, {row})")
                cells[(col, row)] = f"fail {fail_masks[mask]}"
                failed += 1
            elif _is_blue_dominant(bg_c):
                cells[(col, row)] = "pass"
                passed += 1
            elif mask == skipped_mask:
                cells[(col, row)] = "skipped"
                skipped += 1
            else:
                raise ValueError(f"unrecognized cell at ({col}, {row}): colors={sorted(colors)}")

    # Decode "X / Y" from the "TESTS PASSED: X / Y" row (nametable row 20, scroll X=8).
    decoded = []
    for col in range(1, 32):
        px = _cell_pixels(rows, bpp, col * 8 - 8, PASS_TEXT_Y)
        mask = tuple(p != bg for p in px)
        if mask == space_mask:
            decoded.append(" ")
        elif mask == slash_mask:
            decoded.append("/")
        elif mask in digit_masks:
            decoded.append(digit_masks[mask])
        else:
            decoded.append("?")
    summary_line = "".join(decoded)
    m = re.search(r"(\d+)\s*/\s*(\d+)", summary_line)
    if not m:
        raise ValueError(f"could not decode 'X / Y' from bottom row: {summary_line!r}")

    return {
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
        "text_passed": int(m.group(1)),
        "text_total": int(m.group(2)),
        "cells": cells,
    }


def verify_screen_matches_ram(screen, tests, results, ram):
    """Return a list of discrepancies between RAM results and the rendered screen."""
    errors = []
    ram_pass = sum(1 for v in results.values() if v == "pass")
    ram_fail = sum(1 for v in results.values() if v.startswith("fail "))
    ram_skip = sum(1 for v in results.values() if v == "skipped")

    if ram[ADDR_PASS_TALLY] != ram_pass:
        errors.append(f"RAM $0038 pass tally {ram[ADDR_PASS_TALLY]} != decoded {ram_pass}")
    if ram[ADDR_SKIP_TALLY] != ram_skip:
        errors.append(f"RAM $003F skip tally {ram[ADDR_SKIP_TALLY]} != decoded {ram_skip}")
    if screen["passed"] != ram_pass:
        errors.append(f"screen grid passed {screen['passed']} != RAM {ram_pass}")
    if screen["failed"] != ram_fail:
        errors.append(f"screen grid failed {screen['failed']} != RAM {ram_fail}")
    if screen["skipped"] != ram_skip:
        errors.append(f"screen grid skipped {screen['skipped']} != RAM {ram_skip}")
    if screen["text_passed"] != ram_pass:
        errors.append(f"screen text passed {screen['text_passed']} != RAM {ram_pass}")
    if screen["text_total"] != len(tests):
        errors.append(f"screen text total {screen['text_total']} != {len(tests)}")

    expected_cells = {}
    for test in tests:
        outcome = results[test["key"]]
        coord = (test["suite_idx"], test["row_idx"])
        expected_cells[coord] = outcome
        got = screen["cells"].get(coord)
        if outcome == "not-run":
            # AREROM_PageEvaluate renders any even non-FF byte as fail (code 0).
            if got != "fail 0":
                errors.append(f"cell {coord} ({test['key']}): RAM {outcome!r}, screen {got!r}")
        elif got != outcome:
            errors.append(f"cell {coord} ({test['key']}): RAM {outcome!r}, screen {got!r}")

    extra = sorted(set(screen["cells"]) - set(expected_cells))
    if extra:
        errors.append(f"unexpected non-empty screen cells: {extra}")
    return errors


def run_accuracycoin(rom_path, asm_path, frames=DEFAULT_FRAMES, wall_timeout=DEFAULT_WALL_TIMEOUT,
                     start=(0, 0, 0)):
    """Run AccuracyCoin once and return `(tests, results, ram, screen, errors)`."""
    tests = parse_tests(asm_path)
    addrs = list(STATUS_ADDRS) + sorted(t["addr"] for t in tests)
    peek_arg = ",".join(f"{a:04X}" for a in addrs)

    with tempfile.TemporaryDirectory() as tmp:
        movie_path = os.path.join(tmp, "accuracycoin.rnm")
        png_path = os.path.join(tmp, "results.png")
        with open(movie_path, "w", encoding="utf-8", newline="\n") as out:
            out.write(build_movie(start=start))

        args = [
            ratnes_bin(), "run", rom_path,
            "--movie", movie_path,
            "--frames", str(frames),
            "--peek", peek_arg,
            "--png", png_path,
        ]
        done = subprocess.run(args, capture_output=True, timeout=wall_timeout)
        if done.returncode != 0:
            stderr = done.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError(f"ratnes exited {done.returncode}: {stderr}")

        ram = parse_peek_output(done.stdout)
        finish_err = check_finished(ram, len(tests))
        if finish_err:
            raise RuntimeError(f"AccuracyCoin did not finish within {frames} frames: {finish_err}")

        results = {}
        decode_errors = []
        for test in tests:
            addr = test["addr"]
            if addr not in ram:
                decode_errors.append(f"{test['key']}: missing peek for ${addr:04X}")
                continue
            try:
                results[test["key"]] = decode_result(ram[addr])
            except ValueError as exc:
                decode_errors.append(f"{test['key']} (${addr:04X}): {exc}")

        if decode_errors:
            raise RuntimeError("could not decode result bytes:\n  " + "\n  ".join(decode_errors))

        screen = read_screen_results(png_path, rom_path)
        errors = verify_screen_matches_ram(screen, tests, results, ram)
        return tests, results, ram, screen, errors


def load_expected(path=EXPECTED_PATH):
    """Read sorted `Suite / Test name<TAB>outcome` lines from accuracycoin.txt."""
    entries = []
    if not os.path.exists(path):
        return entries
    with open(path, encoding="utf-8") as src:
        for lineno, raw in enumerate(src, 1):
            line = raw.rstrip("\n")
            if not line:
                continue
            key, sep, outcome = line.partition("\t")
            if not sep:
                raise ValueError(f"{path}:{lineno}: missing tab separator")
            entries.append((key, outcome))
    return entries


def write_expected(results, path=EXPECTED_PATH):
    lines = [f"{key}\t{results[key]}" for key in sorted(results)]
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as out:
        out.write("\n".join(lines) + ("\n" if lines else ""))


def format_markdown(entries):
    counts = {}
    for key, outcome in entries:
        suite = key.split(" / ", 1)[0]
        if suite not in counts:
            counts[suite] = {"tests": 0, "pass": 0, "fail": 0, "other": 0}
        row = counts[suite]
        row["tests"] += 1
        if outcome == "pass":
            row["pass"] += 1
        elif outcome.startswith("fail "):
            row["fail"] += 1
        else:
            row["other"] += 1

    total = {"tests": 0, "pass": 0, "fail": 0, "other": 0}
    lines = [
        "| Suite | Tests | Passed | Failed | Other |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for suite in sorted(counts):
        row = counts[suite]
        for k in total:
            total[k] += row[k]
        lines.append(
            f"| {suite} | {row['tests']} | {row['pass']} | {row['fail']} | {row['other']} |"
        )
    lines.append(
        f"| **Total** | **{total['tests']}** | **{total['pass']}** | **{total['fail']}** | **{total['other']}** |"
    )
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--write", action="store_true", help="Run AccuracyCoin and write expected file")
    parser.add_argument("--markdown", action="store_true", help="Print Markdown summary table by suite")
    parser.add_argument("--expected", default=EXPECTED_PATH, help="Path to accuracycoin.txt")
    parser.add_argument("--frames", type=int, default=DEFAULT_FRAMES, help="Frame limit for the run")
    args = parser.parse_args(argv)

    if not args.write and not args.markdown:
        parser.error("specify --write and/or --markdown")

    if args.write:
        base = ac_dir()
        rom_path = os.path.join(base, "AccuracyCoin.nes")
        asm_path = os.path.join(base, "AccuracyCoin.asm")
        if not os.path.exists(rom_path) or not os.path.exists(asm_path):
            print(f"accuracycoin_matrix: missing {base}", file=sys.stderr)
            return 2
        try:
            _tests, results, _ram, _screen, screen_errors = run_accuracycoin(
                rom_path, asm_path, frames=args.frames
            )
        except Exception as exc:
            print(f"accuracycoin_matrix: refusing to write: {exc}", file=sys.stderr)
            return 1
        if screen_errors:
            print("accuracycoin_matrix: refusing to write: screen/RAM mismatch:", file=sys.stderr)
            for err in screen_errors:
                print(f"  {err}", file=sys.stderr)
            return 1
        write_expected(results, path=args.expected)

    if args.markdown:
        entries = load_expected(args.expected)
        sys.stdout.write(format_markdown(entries))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
