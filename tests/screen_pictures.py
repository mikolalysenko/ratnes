"""Picture-property checks for nes-test-roms that report visually.

Every rule checked here comes from the ROM's own documentation or assembly
source in nes-test-roms, not from ratnes's output. Results are ratcheted in
`tests/expected/pictures.txt` as `path<TAB>outcome<TAB>rule`.
"""
import hashlib
import os
import re
import struct
import subprocess
import tempfile
import time
import zlib

import ntsc_model

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXPECTED_PATH = os.path.join(ROOT, "tests", "expected", "pictures.txt")
DEFAULT_WALL_TIMEOUT = 300

# Matches 2C02G_wiki.pal entry $00 (0x626262) and $0F/$0D (0x000000) in src/png.rt.
BACKDROP_GRAY = (0x62, 0x62, 0x62)
BLACK = (0x00, 0x00, 0x00)
HASH_RE = re.compile(r"^hash frame=\d+ cycles=\d+ sha256=([0-9a-f]{64})$")


def ratnes_bin():
    return os.environ.get("RATNES", "build/ratnes-dev")


def decode_png(data):
    """Parse an 8-bit RGB non-interlaced filter-0 PNG and return (w, h, rows)."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("bad PNG signature")
    pos = 8
    w = h = 0
    idat = bytearray()
    while pos < len(data):
        length = struct.unpack(">I", data[pos:pos + 4])[0]
        kind = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        crc_got = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])[0]
        crc_want = zlib.crc32(kind + body) & 0xFFFFFFFF
        if crc_got != crc_want:
            raise ValueError(f"bad CRC for {kind!r}")
        pos += 12 + length
        if kind == b"IHDR":
            w, h, depth, ctype, comp, flt, inter = struct.unpack(">IIBBBBB", body)
            if (depth, ctype, comp, flt, inter) != (8, 2, 0, 0, 0):
                raise ValueError("unexpected PNG format")
        elif kind == b"IDAT":
            idat.extend(body)
        elif kind == b"IEND":
            break
    raw = zlib.decompress(bytes(idat))
    stride = 1 + w * 3
    if len(raw) != h * stride:
        raise ValueError("unexpected decoded PNG size")
    rows = []
    for y in range(h):
        row = raw[y * stride:(y + 1) * stride]
        if row[0] != 0:
            raise ValueError("unexpected PNG filter byte")
        rows.append([(row[1 + x * 3], row[2 + x * 3], row[3 + x * 3]) for x in range(w)])
    return w, h, rows


def run_png_and_hash(path, frames, wall_timeout=DEFAULT_WALL_TIMEOUT):
    with tempfile.TemporaryDirectory() as td:
        png_path = os.path.join(td, "frame.png")
        args = [ratnes_bin(), "run", path, "--frames", str(frames), "--png", png_path, "--hash"]
        done = subprocess.run(args, capture_output=True, timeout=wall_timeout)
        if done.returncode < 0:
            return None, "crash"
        if done.returncode != 0:
            return None, f"error rc={done.returncode}"
        m = HASH_RE.match(done.stdout.decode("utf-8", errors="replace").strip())
        if not m:
            return None, "error bad-hash"
        with open(png_path, "rb") as source:
            w, h, rows = decode_png(source.read())
        return (w, h, rows, m.group(1)), None


def check_dpcmletterbox(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    """dpcmletterbox/README.txt: disables rendering for top/bottom letterbox
    bands (allowing a slight artifact in the top overscan region) with stable
    split scanlines across frames."""
    top_edges = set()
    bot_edges = set()
    for fr in (120, 121, 122):
        res, err = run_png_and_hash(path, fr, wall_timeout)
        if err:
            return err
        _w, h, rows, _fhash = res
        for y in range(10, 36):
            if any(c != BACKDROP_GRAY for c in rows[y]):
                return f"fail frame {fr} row {y} not solid backdrop in top letterbox"
        for y in range(205, h):
            if any(c != BACKDROP_GRAY for c in rows[y]):
                return f"fail frame {fr} row {y} not solid backdrop in bottom letterbox"
        top_end = max(y for y in range(0, 80) if all(c == BACKDROP_GRAY for c in rows[y]))
        bot_start = min(y for y in range(160, h) if all(c == BACKDROP_GRAY for c in rows[y]))
        top_edges.add(top_end)
        bot_edges.add(bot_start)
    if len(top_edges) != 1 or len(bot_edges) != 1:
        return f"fail unstable letterbox edges top={sorted(top_edges)} bot={sorted(bot_edges)}"
    return "pass"


def check_mmc5exram(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    """exram/mmc5exram.asm: copies copper-bar code into MMC5 ExRAM ($5C00) and
    executes it every VBlank. Primary nametable displays the test description;
    during active display, scanloop renders animating 5-line color-emphasis
    copper bars (including solid-white secondary-NT centers and R/G/B-tinted
    bands from coltab) across y=24..215."""
    screen = subprocess.run(
        [ratnes_bin(), "run", path, "--frames", "120", "--screen"],
        capture_output=True,
        timeout=wall_timeout,
    )
    if screen.returncode < 0:
        return "crash"
    if screen.returncode != 0:
        return f"error rc={screen.returncode}"
    text = screen.stdout.decode("utf-8", errors="replace")
    if "MMC5 Executable ExRAM Test" not in text or "Written by Quietust" not in text:
        return "fail missing expected nametable text"

    hashes = set()
    bar_row_sets = []
    for fr in (120, 121, 122, 123):
        res, err = run_png_and_hash(path, fr, wall_timeout)
        if err:
            return err
        _w, _h, rows, fhash = res
        hashes.add(fhash)
        tinted_y = [
            y for y in range(24, 216)
            if any(c[0] != c[1] or c[1] != c[2] for c in rows[y])
        ]
        if len(tinted_y) < 6:
            return f"fail frame {fr} too few color-emphasis bar rows ({len(tinted_y)})"
        # Single-bit R, G, and B emphasis entries ($04, $08, $10) in coltab tint
        # one channel brighter than the other two.
        has_r = any(c[0] > c[1] and c[0] > c[2] for y in tinted_y for c in rows[y])
        has_g = any(c[1] > c[0] and c[1] > c[2] for y in tinted_y for c in rows[y])
        has_b = any(c[2] > c[0] and c[2] > c[1] for y in tinted_y for c in rows[y])
        if not (has_r and has_g and has_b):
            return f"fail frame {fr} missing R/G/B copper bar tints (r={has_r} g={has_g} b={has_b})"
        # color3 switches $2000 to the $FF-filled secondary nametable, producing
        # full-width non-black center lines on the bars.
        solid_rows = [y for y in range(24, 216) if all(c != BLACK for c in rows[y])]
        if not solid_rows:
            return f"fail frame {fr} no full-width solid copper-bar center rows"
        bar_row_sets.append(tuple(tinted_y))
    if len(hashes) < 4:
        return f"fail copper bars did not animate across frames 120-123 ({len(hashes)} unique hashes)"
    if len(set(bar_row_sets)) < 2:
        return "fail copper bar scanline positions did not move across frames 120-123"
    return "pass"


def check_full_palette(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    """full_palette/full_palette.s: displays 4 base rows x 14 colors x 8
    emphasis values across 192 scanlines. `src/png.rt` maps multi-bit emphasis
    combinations identically, yielding >=200 distinct RGB colors."""
    res, err = run_png_and_hash(path, 120, wall_timeout)
    if err:
        return err
    _w, h, rows, _fhash = res
    nonblack_rows = sum(1 for y in range(h) if any(c != BLACK for c in rows[y]))
    unique_rgb = len({c for row in rows for c in row})
    if nonblack_rows < 180 or unique_rgb < 200:
        return f"fail nonblack_rows={nonblack_rows} unique_rgb={unique_rgb}"
    return "pass"


def check_nmi_sync_ntsc(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    """nmi_sync/readme.txt & demo_ntsc.s: reference sprite lines at y=119 and
    y=123 start at x=80; the monochrome-mode line at y=121 must align with
    them (left edge x=80 or x=81 due to the 1-px flash)."""
    lefts = []
    for fr in (120, 121, 122, 123):
        res, err = run_png_and_hash(path, fr, wall_timeout)
        if err:
            return err
        w, _h, rows, _fhash = res
        top_xs = [x for x in range(w) if rows[119][x] != BLACK]
        bot_xs = [x for x in range(w) if rows[123][x] != BLACK]
        mid_xs = [x for x in range(w) if rows[121][x] != BLACK]
        if not top_xs or not bot_xs or not mid_xs:
            return f"fail frame {fr} missing expected lines"
        if top_xs[0] != 80 or bot_xs[0] != 80:
            return f"fail frame {fr} reference edge top={top_xs[0]} bot={bot_xs[0]} (expected 80)"
        lefts.append(mid_xs[0])
    lo, hi = min(lefts), max(lefts)
    if lo in (80, 81) and hi in (80, 81):
        return "pass"
    return f"fail y=121 left edge x={lo}..{hi} (expected 80..81; {lo - 80} px right of reference)"


# Where a star shows for a moment in scanline.nes on the two simulated chips, in the clock position
# that ratnes starts in: lines counted from 48 and again from 72, and columns.
STAR_LEAK = {1: [201], 2: [202], 3: [200], 5: [201, 202], 11: [200, 201, 202], 13: [201],
             17: [201, 202], 19: [200, 201], 20: [202]}


def check_scanline(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    """scanline/scanline.asm: 'Stars Below Denote Errors'. The program switches the background off
    a few cycles before the stars, whose three blocks sit at x=200..247 in y=48..95, y=120..167,
    and y=192..223. Its author gives no recording from a console. The netlists of the 2A03 and the
    2C02, run with this very image and the 140 ns that a signal takes from chip to chip and back
    (docs/pinning.md, "The CPU's cycle among the dots"), show the first pixels of the first block in
    one frame of four, 28 or 10 of them by the position of the clocks, and nothing else in
    x=192..255, y=48..239. The picture must be the simulated chips', pixel by pixel."""
    leak = {(48 + 24 * k + y, x) for k in (0, 1) for y, xs in STAR_LEAK.items() for x in xs}
    seen = []
    for fr in (120, 121, 122, 123):
        res, err = run_png_and_hash(path, fr, wall_timeout)
        if err:
            return err
        _w, h, rows, _fhash = res
        seen.append({(y, x) for y in range(48, h) for x in range(192, 256) if rows[y][x] != BACKDROP_GRAY})
    if sorted(map(len, seen)) == [0, 0, 0, len(leak)] and leak in seen:
        return "pass"
    detail = "; ".join(f"frame {fr}: {len(errs)} err px" for fr, errs in zip(range(120, 124), seen))
    return f"fail {detail} in star column"


def _run_png_with_args(path, frames, extra_args=(), movie_lines=None, wall_timeout=DEFAULT_WALL_TIMEOUT, screen=False):
    """Run ratnes with optional extra CLI flags, movie lines, and --screen output."""
    with tempfile.TemporaryDirectory() as td:
        png_path = os.path.join(td, "frame.png")
        args = [ratnes_bin(), "run", path]
        if movie_lines is not None:
            with open(path, "rb") as source:
                sha = hashlib.sha256(source.read()).hexdigest()
            mov_path = os.path.join(td, "input.rnm")
            header = [
                "rnm 1",
                f"rom-sha256 {sha}",
                "region ntsc",
                "power-on.ram fill:00",
                "power-on.alignment 0",
                "port0 gamepad",
                "port1 none",
                "port2 none",
            ]
            with open(mov_path, "w", encoding="utf-8", newline="\n") as out:
                out.write("\n".join(header + movie_lines) + "\n")
            args += ["--movie", mov_path]
        else:
            args += ["--frames", str(frames)]
        args += ["--png", png_path]
        if screen:
            args.append("--screen")
        args += list(extra_args)
        done = subprocess.run(args, capture_output=True, timeout=wall_timeout)
        if done.returncode < 0:
            return None, "crash"
        if done.returncode != 0:
            return None, f"error rc={done.returncode}"
        with open(png_path, "rb") as source:
            w, h, rows = decode_png(source.read())
        text = done.stdout.decode("utf-8", errors="replace") if screen else ""
        return (w, h, rows, text), None


def check_fail368(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    """nrom368/fail368.nes (32 KiB NROM-256, NES 2.0 multi-region; disassembled
    $FE01..$FF63): verifies 2 KiB RAM, then checks (*(hi<<8) + hi) & $FF == 0
    for pages $40..$FE (191 pages) starting at nametable $2180 (row 12, col 0):
    - $40..$47 (8 tiles, row 12 cols 0..7): $3F ('HZ', white) for open bus/APU;
    - $48..$7F (56 tiles, row 12 cols 8..31 + row 13): $3D ('X', red) unmapped;
    - $80..$FE (127 tiles, rows 14..16 + row 17 cols 0..30): $3C (check, white).
    All other tiles (including row 17 col 31) remain blank ($00, black)."""
    res, err = _run_png_with_args(path, 120, wall_timeout=wall_timeout, screen=True)
    if err:
        return err
    w, h, rows, text = res
    screen_lines = text.splitlines()
    if len(screen_lines) < 30:
        return f"fail short --screen output ({len(screen_lines)} rows)"
    want_screen = (
        ["." * 32] * 12
        + ["?" * 8 + "=" * 24]
        + ["=" * 32]
        + ["<" * 32] * 3
        + ["<" * 31 + "."]
        + ["." * 32] * 12
    )
    for r in range(30):
        if screen_lines[r] != want_screen[r]:
            return f"fail nametable row {r}: got {screen_lines[r]!r}, expected {want_screen[r]!r}"
    # Confirm rendered PNG colors match palette 0 ($0E black, $26 red/salmon, $30 white).
    white = (0xFF, 0xFF, 0xFF)
    red = (0xFF, 0x73, 0x5A)
    for ty in range(h // 8):
        for tx in range(w // 8):
            cell = {
                rows[ty * 8 + dy][tx * 8 + dx]
                for dy in range(8)
                for dx in range(8)
            }
            ch = want_screen[ty][tx]
            if ch == ".":
                if cell != {BLACK}:
                    return f"fail blank tile ({tx},{ty}) has colors {sorted(cell)}"
            elif ch in ("?", "<"):
                if cell != {BLACK, white}:
                    return f"fail white tile ({tx},{ty})={ch!r} has colors {sorted(cell)}"
            elif ch == "=":
                if cell != {BLACK, red}:
                    return f"fail red tile ({tx},{ty})='=' has colors {sorted(cell)}"
    return "pass"


def _is_gray_row(row):
    return all(r == g == b for r, g, b in row)


def _has_chromatic(row):
    return any(not (r == g == b) for r, g, b in row)


def check_mmc1_a12(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    """MMC1_A12/mmc1_a12.asm:
    - Sprite 0 at Y=$85 (screen y=134), X=$DE triggers sprite-0 hit (lines 356-363).
    - PalData has zero grayscale entries; backdrop $01 is blue (lines 425-434).
    - DisplayTestBar (lines 506-539) writes TestConst ($9F) to $6000, sets MMC1
      reg 2 = $10 (SNROM CHR bank 1 bit 4 disables PRG-RAM when PPU A12=1),
      turns on grayscale ($2001=$1F), counts Delay (initial $10=16, line 351)
      scanlines where $6000 != $9F, then disables grayscale ($2001=$1E).
    - Pressing Up adds +$0A (+10) to Delay (line 403).
    Because the 27-dot poll loop can occasionally miss a scanline on garbage NT
    reads during dots 257-320, Delay=16 gives 15..18 full grayscale rows
    (y=135..149 up to y=135..152) and +10 delay adds 10..13 grayscale rows."""
    res, err = _run_png_with_args(path, 120, wall_timeout=wall_timeout)
    if err:
        return err
    _w, h, rows, _text = res
    # Lines 356, 425-434: every row above sprite-0 hit (y=0..133) must be chromatic.
    top_gray = [y for y in range(0, 134) if not _has_chromatic(rows[y])]
    if top_gray:
        return f"fail grayscale above sprite-0 hit at y={top_gray[0]} (expected y=0..133 chromatic)"
    # Lines 351, 519-536: Delay=16 must make y=135..149 all grayscale.
    bar_gray = [y for y in range(135, 150) if _is_gray_row(rows[y])]
    if len(bar_gray) != 15:
        return f"fail {len(bar_gray)} grayscale rows in y=135..149 (expected 15; DisplayTestBar frozen waiting for SNROM A12 WRAM disable)"
    # Lines 351, 425-434: Delay=16 ends by y=153, so y=154..239 must be chromatic.
    bot_gray = [y for y in range(154, h) if not _has_chromatic(rows[y])]
    if bot_gray:
        return f"fail grayscale below Delay=16 bar at y={bot_gray[0]} (expected y=154..239 chromatic)"
    base_gray_total = sum(1 for y in range(135, 154) if _is_gray_row(rows[y]))
    if not (15 <= base_gray_total <= 18):
        return f"fail Delay=16 grayscale height={base_gray_total} (expected 15..18)"
    # Line 403: one Up press adds +10 to Delay (26 -> +10..13 rows, ending by y=165).
    mov = ["f . ........ -"] * 40 + ["f . ...U.... -"] * 10 + ["f . ........ -"] * 70
    res_up, err = _run_png_with_args(path, 120, movie_lines=mov, wall_timeout=wall_timeout)
    if err:
        return err
    _w, _h, rows_up, _text = res_up
    up_top_gray = [y for y in range(0, 134) if not _has_chromatic(rows_up[y])]
    if up_top_gray:
        return f"fail Up frame grayscale above sprite-0 hit at y={up_top_gray[0]}"
    up_bot_gray = [y for y in range(166, h) if not _has_chromatic(rows_up[y])]
    if up_bot_gray:
        return f"fail Up frame grayscale below Delay=26 bar at y={up_bot_gray[0]} (expected y=166..239 chromatic)"
    up_gray_total = sum(1 for y in range(135, 166) if _is_gray_row(rows_up[y]))
    delta = up_gray_total - base_gray_total
    if not (10 <= delta <= 13):
        return f"fail Up delay grew grayscale bar by {delta} rows (base={base_gray_total}, up={up_gray_total}, expected +10..13)"
    return "pass"


def check_nmi_sync_pal(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    """nmi_sync/readme.txt & demo_pal.s: PAL ROM (untagged iNES 1.0 header; run
    with --region pal).
    - demo_pal.s:95-100: reference sprite lines sit at y=119 (x=82..105) and
      y=123 (x=84..105).
    - demo_pal.s:82-86: monochrome mode ($2001=$11) turns off ($2001=$10) 6 CPU
      cycles later, ending inside/at the right reference bar (x=105).
    - readme.txt:33-57, 199-215: upper line (x=82) bounds the leftmost odd-frame
      edge lo; lower line (x=84, Diagram 3) bounds the rightmost lo. Reset
      offset (0..7) adds 0..2 px and even/odd parity adds 1..2 px, so lo is in
      82..84 while hi may legally reach 85..86 (e.g. reset_off=6 -> [83,85] and
      Diagram 3 -> [84,85]).
    - readme.txt:208-211, 252-253: consecutive frames strictly alternate with
      2-frame period (lefts[0]==lefts[2], lefts[1]==lefts[3]) and hi-lo in (1, 2)."""
    lefts = []
    for fr in (120, 121, 122, 123):
        res, err = _run_png_with_args(path, fr, extra_args=("--region", "pal"), wall_timeout=wall_timeout)
        if err:
            return err
        w, _h, rows, _text = res
        top_xs = [x for x in range(w) if rows[119][x] != BLACK]
        bot_xs = [x for x in range(w) if rows[123][x] != BLACK]
        mid_xs = [x for x in range(w) if rows[121][x] != BLACK]
        if not top_xs or not bot_xs or not mid_xs:
            return f"fail frame {fr} missing expected lines"
        if top_xs[0] != 82 or bot_xs[0] != 84:
            return f"fail frame {fr} reference edge top={top_xs[0]} bot={bot_xs[0]} (expected 82, 84)"
        # demo_pal.s:82-86, 95-100: monochrome pulse must end at right sprite edge (x=105).
        if mid_xs[-1] != 105:
            return f"fail frame {fr} y=121 right edge x={mid_xs[-1]} (expected 105)"
        lefts.append(mid_xs[0])
    # readme.txt:208-211: strict 2-frame odd/even alternation.
    if lefts[0] != lefts[2] or lefts[1] != lefts[3]:
        return f"fail y=121 does not alternate with 2-frame period (lefts={lefts})"
    lo, hi = min(lefts), max(lefts)
    # readme.txt:208-211, 252-253: PAL parity shifts write by 1 or 2 pixels.
    if hi - lo not in (1, 2):
        return f"fail y=121 odd/even shift={hi - lo} px (lefts={lefts}, expected 1 or 2)"
    # readme.txt:33-57, 199-215: reference sprites bound lo to 82..84 (hi may reach 85..86).
    if not (82 <= lo <= 84):
        side = f"{82 - lo} px left" if lo < 82 else f"{lo - 84} px right"
        return f"fail y=121 lo={lo} (lefts={lefts}, expected 82 <= lo <= 84; {side} of reference)"
    return "pass"


def _has_horizontal_scroll(rows0, rows1, w, top_diff):
    """Verify top region (y=0..191) actually shifted left when Right is held
    (scroll.s:158-161, 281-285), not just a stray glitched pixel or noise."""
    if top_diff < 4096:
        return False, f"holding Right changed only {top_diff} px in top region (expected >=4096)"
    base_diff = sum(
        1 for y in range(8, 184) for x in range(8, w) if rows0[y][x] != rows1[y][x]
    )
    for dx in range(1, 128):
        span_w = w - dx - 8
        if span_w < 32:
            break
        shifted_diff = sum(
            1 for y in range(8, 184, 2) for x in range(8, w - dx, 2)
            if rows1[y][x] != rows0[y][x + dx]
        )
        # Scale base_diff for the 2x2 subsampled window over the same x span.
        ref_diff = sum(
            1 for y in range(8, 184, 2) for x in range(8, w - dx, 2)
            if rows1[y][x] != rows0[y][x]
        )
        if ref_diff > 0 and shifted_diff * 2 <= ref_diff:
            return True, ""
    return False, f"holding Right changed {base_diff} px without coherent leftward scroll"


def check_scrolltest(path, wall_timeout=DEFAULT_WALL_TIMEOUT, extra_args=("--ppu-warmup", "off")):
    """scrolltest/scroll.s & scrtest.pal: NTSC split-screen MMC1 scrolling demo.
    - scrtest.pal byte 0 ($3F00, loaded at scroll.s:1087-1097) is $0D = BLACK,
      NOT BACKDROP_GRAY ($00).
    - Top area (y=0..191, SPLITPOINT=$C0, scroll.s:28, 983-1003) uses single-screen
      mirroring ($1C) with left-8px clip ON ($2001=$18 -> x=0..7 is BLACK).
    - Sprite 0 (Y=$BF=191, X=$F8=248, scroll.s:201-208) triggers setpanel
      (scroll.s:1005-1025) on y=192: vertical mirroring ($1E), v=$0400 ($2400),
      BG only with left-8px clip OFF ($2001=$0A).
    - paneltext2 (scroll.s:1184-1192): row 0 is 32 spaces (y=193..200 BLACK);
      row 1 ($1D + 'MULTIDIRECTIONAL SCROLLING TEST') spans y=201..208.
      Because scrtest.pal sets BG palette 0 = ($0D, $1D, $00, $20) where both
      color 0 ($0D) and color 1 ($1D) are RGB black, and scrtest.chr row 0 of
      tile $1D only uses color 1 while letter tiles ($0D 'M', etc.) have blank
      row 0, y=201 is RGB black and the first non-black row in y=193..239 is
      y=202 (fine Y = 1 of row 1), with border tiles $1D/$1E/$1F visible in
      x=5..7.
    Note: scroll.s:75-78, 1140-1144 (written 2000/2004, before the 2008 warm-up
    lockout discovery) enables NMI ($2000=$80) ~18 cycles after reset with no
    warm-up wait, relying on that first write landing. Per
    https://www.nesdev.org/wiki/PPU_power_up_state, a cold-booted NES-001
    (2C02G with `warmup_enabled = true`, ratnes default) ignores $2000 until
    pre-render dot 1 and hangs on a solid screen; a Famicom (RC-delayed CPU
    /RST) and the menus of flash cartridges start with a PPU that is past it (`--ppu-warmup off`).
    Both parameter verdicts are tested in `tests/test_host.py`."""
    res0, err = _run_png_with_args(path, 120, extra_args=extra_args, wall_timeout=wall_timeout)
    if err:
        return err
    w, h, rows0, _text = res0
    # Detect any hung solid-color screen (either power-on #626262 or $0D BLACK).
    if len({c for row in rows0 for c in row}) <= 1:
        return "fail solid blank screen (hung; NMI disabled by warm-up lock)"
    # Short Right hold (~10 frames) + coast keeps horizontal displacement inside 1..127 px.
    mov = ["f . ........ -"] * 95 + ["f . R....... -"] * 10 + ["f . ........ -"] * 15
    res1, err = _run_png_with_args(
        path, 120, movie_lines=mov, extra_args=extra_args, wall_timeout=wall_timeout,
    )
    if err:
        return err
    _w, _h, rows1, _text = res1
    top_nonbg = sum(1 for y in range(0, 192) for x in range(w) if rows0[y][x] != BLACK)
    if top_nonbg == 0:
        return "fail top region (y=0..191) is blank"
    # scroll.s:999 ($2001=$18) + scrtest.pal ($0D=BLACK): left 8 px clipped to BLACK.
    left8_bad = sum(1 for y in range(0, 192) for x in range(8) if rows1[y][x] != BLACK)
    if left8_bad != 0:
        return f"fail top left-8px clip leaked {left8_bad} px (expected $0D BLACK)"
    # scroll.s:28, 201, 1005-1025, 1184-1192 + scrtest.pal/scrtest.chr:
    # row 0 (spaces) is y=193..200; row 1 is y=201..208 with row 0 of tile $1D
    # using $1D (black) and letter tiles blank on row 0, so the first non-black
    # row in y=193..239 must be y=202 (fine Y = 1 of paneltext2 row 1).
    first_bot = next(
        (y for y in range(193, h) if any(c != BLACK for c in rows0[y])),
        None,
    )
    if first_bot is None:
        return "fail bottom panel (y=193..239) is blank"
    if first_bot != 202:
        return f"fail bottom panel starts at y={first_bot} (expected y=202; split offset by {first_bot - 202} lines)"
    # scroll.s:1023 ($2001=$0A) & scrtest.chr ($1D/$1E/$1F): left-8px clip OFF in bottom panel.
    bot_left = sum(1 for y in range(202, min(h, 220)) for x in range(5, 8) if rows0[y][x] != BLACK)
    if bot_left == 0:
        return "fail bottom panel missing unclipped border pixels in x=5..7, y=201..219"
    # Bottom panel (y=193..239) must remain pixel-identical while top scrolls.
    bot_diff = sum(1 for y in range(193, h) for x in range(w) if rows0[y][x] != rows1[y][x])
    if bot_diff != 0:
        return f"fail bottom panel moved {bot_diff} px during scroll (y=193..239)"
    # Top region must exhibit coherent leftward horizontal scroll, not a 1-px glitch.
    top_diff = sum(1 for y in range(0, 192) for x in range(w) if rows0[y][x] != rows1[y][x])
    ok, msg = _has_horizontal_scroll(rows0, rows1, w, top_diff)
    if not ok:
        return f"fail {msg}"
    return "pass"


# PaddleTest.nes, by the source beside it (PaddleTest.asm): where ReadPaddle starts, and where the
# NMI handler reads the port once more for the button.
PADDLE_POLL = "C0BE"
PADDLE_BUTTON = "C15A"


def paddletest_value(trace, position):
    """The value that PaddleTest has on its screen, by the controller's shift register.

    ReadPaddle strobes, which starts a conversion, and reads the eight bits that the last one left:
    https://www.nesdev.org/wiki/Arkanoid_controller. The handler's button read shifts them once a
    frame. The main loop (`LDA Frame`, `CMP Frame`, `BEQ`) sees a new frame only if the NMI comes
    between those two instructions, so one, two or more button reads can come before a poll.
    """
    latched, shifts, polled, shown = None, 0, None, None
    for line in trace.splitlines():
        at = line[:4]
        if at == PADDLE_POLL:
            if latched is not None:
                behind = (1 << shifts) - 1 if position & 1 else 0
                polled = ((latched << shifts) | behind) & 0xFF
            latched, shifts = position >> 1, 0
        elif at == PADDLE_BUTTON:
            shifts += 1
            shown = polled
    return shown


def _paddletest_block(rows, y):
    """The first x and the colour of the coloured block that covers the line `y`."""
    for x, colour in enumerate(rows[y]):
        if max(colour) - min(colour) > 0x40:
            return x, "green" if colour[1] > colour[0] else "red"
    return None


def check_paddletest(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    """The block follows the knob and turns green with the button; "ND" has its own place."""
    seen = set()
    for position, fire in ((0x62, False), (0x98, True), (0xB3, False), (0xE9, True), (0x170, False)):
        spec = "1:%d%s" % (position, "+" if fire else "")
        args = ("--vaus", spec, "--trace")
        got, err = _run_png_with_args(path, 40, extra_args=args, wall_timeout=wall_timeout, screen=True)
        if err:
            return err
        value = paddletest_value(got[3], position)
        if value is None or value == 0xFF:
            return f"fail no value for position {position}"
        # A sprite shows one line below its Y ($47); X is the value less $30, no lower than 0.
        want = (max(0, value - 0x30), "green" if fire else "red")
        if _paddletest_block(got[2], 0x47 + 4) != want:
            return f"fail position {position}: block {_paddletest_block(got[2], 0x47 + 4)}, expected {want}"
        seen.add(want[0])
    if len(seen) < 4:
        return f"fail the block stood in only {len(seen)} places"
    got, err = _run_png_with_args(path, 40, wall_timeout=wall_timeout)
    if err:
        return err
    if _paddletest_block(got[2], 0x47 + 4) is not None:
        return "fail a block on the scale with nothing plugged in"
    if not any(_paddletest_block(got[2], y) == (0x7D, "red") for y in range(0x47)):
        return "fail no block above the scale with nothing plugged in"
    return "pass"


def _columns(rows, top, bottom):
    """Where the groups of columns start that differ from the sky, between two lines."""
    sky = rows[100][100]
    busy = [any(rows[y][x] != sky for y in range(top, bottom)) for x in range(len(rows[0]))]
    return [x for x in range(len(busy)) if busy[x] and (x == 0 or not busy[x - 1])]


def check_vaustest(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    """Two brackets at the lowest and highest positions seen, and a ball at the present one.

    main.s takes the paddle once its button has been held, on D3 and D4 of $4017 (NES) or D1 of
    both ports (Famicom), and puts sprites at Y=127 with X = paddle_min, paddle_max and the
    eight-bit position. A sprite's picture can begin some pixels into its tile.
    """
    inset = None
    for socket in ("2", "expansion"):
        for low, high, now in ((180, 420, 300), (200, 440, 260), (120, 500, 380)):
            spec = f"{socket}:{low},20={low}+,24={low},30={high},36={now}"
            got, err = _run_png_with_args(path, 44, extra_args=("--vaus", spec), wall_timeout=wall_timeout)
            if err:
                return err
            starts = _columns(got[2], 128, 136)
            if len(starts) != 3:
                return f"fail {spec}: {len(starts)} sprites on the position's line, expected 3"
            found = [x - (place >> 1) for x, place in zip(starts, (low, now, high))]
            if inset is None:
                inset = found
            if found != inset or min(found) < 0 or max(found) > 7:
                return f"fail {spec}: sprites at {starts}"
    got, err = _run_png_with_args(path, 44, wall_timeout=wall_timeout)
    if err:
        return err
    if _columns(got[2], 128, 136):
        return "fail a position is shown with no paddle"
    return "pass"


TV_LETTERS = (
    "##...#...##..##.#",
    "#.#.#.#.#...#...#",
    "##..###..#...#..#",
    "#...#.#...#...#..",
    "#...#.#.##..##..#",
)


def _tv_cells(rows):
    """Brightness (0-255) of the 5x17 tiles in which README.txt's "PASS!" stands."""
    return [
        [
            sum(299 * r + 587 * g + 114 * b
                for y in range(row * 8, row * 8 + 8)
                for r, g, b in rows[y][col * 8:col * 8 + 8]) / 64000
            for col in range(3, 20)
        ]
        for row in range(10, 15)
    ]


def _tv_contrast(pictures):
    """The least step from a letter's tile to a tile outside, on the mean of the pictures.

    Zero when the two sets of tiles overlap, so a positive value means that the letters are read.
    """
    cells = [_tv_cells(rows) for rows in pictures]
    ink, paper = [], []
    for row, line in enumerate(TV_LETTERS):
        for col, mark in enumerate(line):
            value = sum(c[row][col] for c in cells) / len(cells)
            (ink if mark == "#" else paper).append(value)
    return max(0, min(paper) - max(ink), min(ink) - max(paper))


def _tv_steps(path, extra_args, wall_timeout):
    """The contrast at each of the twelve palettes tv.s goes through, 16 frames each."""
    with open(path, "rb") as source:
        sha = hashlib.sha256(source.read()).hexdigest()
    lines = [
        "rnm 1", f"rom-sha256 {sha}", "region ntsc", "power-on.ram fill:00", "power-on.alignment 0",
        "port0 gamepad", "port1 none", "port2 none",
    ]
    lines += ["f . ........ -"] * 60 + ["f . .......A -"] * 4 + ["f . ........ -"] * 200
    with tempfile.TemporaryDirectory() as td:
        movie = os.path.join(td, "a.rnm")
        with open(movie, "w", encoding="utf-8", newline="\n") as out:
            out.write("\n".join(lines) + "\n")
        args = [ratnes_bin(), "run", path, "--movie", movie, "--png", os.path.join(td, "%d.png"), "--png-every", "1"]
        done = subprocess.run(args + list(extra_args), capture_output=True, timeout=wall_timeout)
        if done.returncode != 0:
            return None, f"error rc={done.returncode}"
        steps = []
        for frame in range(72, 72 + 16 * 12, 16):
            # The colour phase of a picture alternates between two values, and the eye sees both.
            pair = []
            for number in (frame, frame + 1):
                with open(os.path.join(td, f"{number}.png"), "rb") as source:
                    pair.append(decode_png(source.read())[2])
            steps.append(_tv_contrast(pair))
        return steps, None


def check_tvpassfail(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    """"PASS!" is read in the composite picture and nowhere in the palette's colours.

    README.txt: "Display on RGB system: %%%%%%%%% ... Display on NTSC system: PASS!". The letters
    and the ground are the same three hues of one brightness in two orders, so only a decoded
    colour signal tells them apart. tv.s turns the hues through twelve steps; which of them read
    best depends on the colour phase at power-on, so each of the three has to show the letters.
    The ROM's second screen (pixel aspect ratio) is for the eye and is not judged.
    """
    flat, err = _tv_steps(path, (), wall_timeout)
    if err:
        return err
    if max(flat) > 0:
        return f"fail letters visible in the palette's colours: {flat}"
    for phase in ("0", "1", "2"):
        steps, err = _tv_steps(path, ("--ntsc", phase), wall_timeout)
        if err:
            return err
        if max(steps) < 25:
            return f"fail --ntsc {phase}: contrast at most {max(steps):.0f} of 255"
    return "pass"


def check_full_nes_palette(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    """All 14 x 4 x 8 colours, each where the program puts it, in the composite picture.

    blargg on his ROM: "(2 grays + 12 colors) * 4 brightness levels * 8 emphasis bit settings"
    (https://forums.nesdev.org/viewtopic.php?t=1209). With rendering off, the backdrop shows the
    palette entry being written. The code at $E066 makes 64 steps of three scanlines, each line 14
    writes to $2007 six cycles (18 dots) apart; the brightness falls every 16 steps, from $3x to
    $0x, and the emphasis bits count up every second step. A step takes the
    341 cycles of three lines as 114, 114 and 113, so its second and third line lie one and two
    dots further right. How many of the 448 patches look different (blargg counted 410) depends on
    how a decoder clips and rounds, so each is compared by value instead.
    """
    for phase in ("0", "1", "2"):
        got, err = _run_png_with_args(path, 60, extra_args=("--ntsc", phase), wall_timeout=wall_timeout)
        if err:
            return err
        _w, height, rows, _text = got
        lines = [y for y in range(height) if any(max(p) > 8 for p in rows[y])]
        if len(lines) != 192 or lines[-1] - lines[0] != 191:
            return f"fail --ntsc {phase}: {len(lines)} lines of colours, expected 192"
        for n, y in enumerate(lines):
            step = n // 3
            base, emphasis = 0x30 - 0x10 * (step // 16), step // 2 % 8
            for column in range(14):
                found = rows[y][18 * column + 9 + n % 3]
                want = ntsc_model.flat(base + column, emphasis)
                if any(abs(f - w) > 1.5 for f, w in zip(found, want)):
                    return f"fail --ntsc {phase}: ${base + column:02X} with emphasis {emphasis} at y={y} is {found}"
    return "pass"


# Judged in tests/expected/demos.txt: ROMs that nes-test-roms does not have.
DEMO_CHECKS = {
    "full_nes_palette/full_nes_palette.nes": check_full_nes_palette,
}

CHECKS = {
    "tvpassfail/tv.nes": check_tvpassfail,
    "PaddleTest3/PaddleTest.nes": check_paddletest,
    "vaus-test/vaus-test.nes": check_vaustest,
    "MMC1_A12/mmc1_a12.nes": check_mmc1_a12,
    "dpcmletterbox/dpcmletterbox.nes": check_dpcmletterbox,
    "exram/mmc5exram.nes": check_mmc5exram,
    "full_palette/flowing_palette.nes": check_full_palette,
    "full_palette/full_palette.nes": check_full_palette,
    "full_palette/full_palette_smooth.nes": check_full_palette,
    "nmi_sync/demo_ntsc.nes": check_nmi_sync_ntsc,
    "nmi_sync/demo_pal.nes": check_nmi_sync_pal,
    "nrom368/fail368.nes": check_fail368,
    "scanline-a1/scanline.nes": check_scanline,
    "scanline/scanline.nes": check_scanline,
    "scrolltest/scroll.nes": check_scrolltest,
}


def run_check(rel, path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    fn = CHECKS.get(rel)
    if fn is None:
        return {"outcome": f"error no-check-for {rel}", "elapsed": 0.0}
    t0 = time.monotonic()
    try:
        outcome = fn(path, wall_timeout=wall_timeout)
    except subprocess.TimeoutExpired:
        outcome = "error wall-timeout"
    return {"outcome": outcome, "elapsed": time.monotonic() - t0}


def load_expected(path=EXPECTED_PATH):
    entries = []
    if not os.path.exists(path):
        return entries
    with open(path, encoding="utf-8") as source:
        for lineno, raw in enumerate(source, 1):
            line = raw.rstrip("\n")
            if not line:
                continue
            parts = line.split("\t")
            if len(parts) != 3:
                raise ValueError(f"{path}:{lineno}: expected 3 tab-separated columns")
            entries.append((parts[0], parts[1], parts[2]))
    return entries
