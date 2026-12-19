"""Picture-property checks for nes-test-roms that report visually.

Every rule checked here comes from the ROM's own documentation or assembly
source in nes-test-roms, not from ratnes's output. Results are ratcheted in
`tests/expected/pictures.txt` as `path<TAB>outcome<TAB>rule`.
"""
import os
import re
import struct
import subprocess
import tempfile
import time
import zlib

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


def check_scanline(path, wall_timeout=DEFAULT_WALL_TIMEOUT):
    """scanline/scanline.asm: 'Stars Below Denote Errors'. The three star
    blocks sit at x=200..247 in y=48..95, y=120..167, and y=192..223.
    Every pixel in x=192..255, y=48..239 must stay backdrop gray (#626262)."""
    counts = []
    for fr in (120, 121):
        res, err = run_png_and_hash(path, fr, wall_timeout)
        if err:
            return err
        w, h, rows, _fhash = res
        errs = sum(
            1 for y in range(48, h) for x in range(192, w) if rows[y][x] != BACKDROP_GRAY
        )
        counts.append((fr, errs))
    if all(errs == 0 for _fr, errs in counts):
        return "pass"
    detail = "; ".join(f"frame {fr}: {errs} err px" for fr, errs in counts)
    return f"fail {detail} in star column"


CHECKS = {
    "dpcmletterbox/dpcmletterbox.nes": check_dpcmletterbox,
    "full_palette/flowing_palette.nes": check_full_palette,
    "full_palette/full_palette.nes": check_full_palette,
    "full_palette/full_palette_smooth.nes": check_full_palette,
    "nmi_sync/demo_ntsc.nes": check_nmi_sync_ntsc,
    "scanline-a1/scanline.nes": check_scanline,
    "scanline/scanline.nes": check_scanline,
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
