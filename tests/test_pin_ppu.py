"""Synthetic tests pinning exact NESdev-specified PPU scroll-copy dot windows.

Complements tests/test_ppu.py and docs/pinning.md for boundaries that no
hardware test ROM in the suite pins on both sides:
- copy_horizontal at dot 257 (visible and pre-render):
  https://www.nesdev.org/wiki/PPU_scrolling#At_dot_257_of_each_scanline
- copy_vertical during dots 280..=304 (pre-render):
  https://www.nesdev.org/wiki/PPU_scrolling#During_dots_280_to_304_of_the_pre-render_scanline

The chip holds the copy open to the end of its dot, so a write to `t` that arrives between the tick
of dot 257 or 304 and the next one is copied too: the Visual 2C02's netlist, whose results the rows
17 and 14 of tests/expected/clock_edges.txt are (docs/semantics-ppu.md).
"""
import os
import subprocess
import tempfile
import unittest

from harness import PPUCHECK, ines

MASK_H = 0x041F  # coarse X + horizontal nametable
MASK_V = 0x7BE0  # fine Y + coarse Y + vertical nametable


def _run_ppucheck(*cmds):
    rom_bytes = ines(b"\xEA")
    with tempfile.TemporaryDirectory() as tmp:
        rom_path = os.path.join(tmp, "test.nes")
        with open(rom_path, "wb") as f:
            f.write(rom_bytes)
        res = subprocess.run(
            [PPUCHECK, rom_path],
            input=("\n".join(cmds) + "\n").encode(),
            capture_output=True,
            timeout=30,
        )
        if res.returncode != 0:
            raise AssertionError(
                f"ppucheck failed rc={res.returncode}: "
                f"{res.stderr.decode(errors='replace')}"
            )
        return res.stdout.decode().strip().splitlines()


def _parse_v(line):
    for tok in line.split():
        if tok.startswith("v="):
            return int(tok[2:], 16)
    raise AssertionError(f"no v= field in {line!r}")


class ScrollCopyPinTests(unittest.TestCase):
    def _check_copy_horizontal(self, scanline):
        base = scanline * 341
        # Set v=0 with rendering off, enable rendering before dot 257, and set
        # t horizontal bits to 0x0015 (nt_x=0, coarse_x=21) via $2000/$2005 so
        # v_copy_delay from $2006 never interferes.
        out = _run_ppucheck(
            "warmup 0",
            "w 6 0x00",
            "w 6 0x00",
            "w 1 0x08",        # enable BG rendering
            f"t {base + 257}", # now at (scanline, 257), before dot 257 runs
            "w 0 0x00",        # nt_x = 0
            "w 5 0xA8",        # coarse_x = 21 (0x15)
            "w 5 0x00",        # reset w latch
            "state",           # before dot 257: horizontal bits not copied yet
            "t 1",             # run dot 257 -> copies horizontal bits from t to v
            "state",
            "w 5 0x38",        # change t coarse_x to 7 (0x07): the copy is still open
            "w 5 0x00",
            "state",
            "t 1",             # run dot 258 -> the copy is over
            "w 5 0x50",        # change t coarse_x to 10 (0x0A)
            "w 5 0x00",
            "state",
            "t 1",             # run dot 259 -> must NOT copy again
            "state",
        )
        v_before = _parse_v(out[0])
        v_after_257 = _parse_v(out[1])
        v_open, v_after_258, v_after_259 = (_parse_v(line) for line in out[2:5])
        self.assertNotEqual(v_before & MASK_H, 0x0015)
        self.assertEqual(v_after_257 & MASK_H, 0x0015)
        self.assertEqual(v_open & MASK_H, 0x0007)
        self.assertEqual(v_after_258 & MASK_H, 0x0007)
        self.assertEqual(v_after_259 & MASK_H, 0x0007)

    def test_copy_horizontal_visible_at_dot_257(self):
        self._check_copy_horizontal(0)

    def test_copy_horizontal_prerender_at_dot_257(self):
        self._check_copy_horizontal(261)

    def test_copy_vertical_prerender_dots_280_to_304(self):
        base = 261 * 341
        # A: w0=0x02 (nt_y=1), w5_y=0x9A (fine_y=2, coarse_y=19) -> 0x2A60
        # B: w0=0x00 (nt_y=0), w5_y=0x55 (fine_y=5, coarse_y=10) -> 0x5140
        # C: w0=0x00 (nt_y=0), w5_y=0x39 (fine_y=1, coarse_y=7)  -> 0x10E0
        out = _run_ppucheck(
            "warmup 0",
            "w 6 0x00",
            "w 6 0x00",
            "w 1 0x08",        # enable BG rendering
            f"t {base + 279}", # at (261, 279), before dot 279 runs
            "w 0 0x02",
            "w 5 0x00",
            "w 5 0x9A",        # t vertical bits = 0x2A60
            "t 1",             # run dot 279 -> must NOT copy vertical bits
            "state",
            "t 1",             # run dot 280 -> MUST copy 0x2A60
            "state",
            "t 23",            # advance to (261, 304), before dot 304 runs
            "w 0 0x00",
            "w 5 0x00",
            "w 5 0x55",        # t vertical bits = 0x5140
            "t 1",             # run dot 304 -> MUST copy 0x5140
            "state",
            "w 0 0x00",
            "w 5 0x00",
            "w 5 0x39",        # t vertical bits = 0x10E0: the copy is still open
            "state",
            "t 1",             # run dot 305 -> the copy is over
            "w 5 0x00",
            "w 5 0x9A",        # t vertical bits = 0x2260
            "state",
            "t 1",             # run dot 306 -> must NOT copy 0x2260
            "state",
        )
        v_279 = _parse_v(out[0])
        v_280 = _parse_v(out[1])
        v_304 = _parse_v(out[2])
        v_open, v_305, v_306 = (_parse_v(line) for line in out[3:6])
        self.assertNotEqual(v_279 & MASK_V, 0x2A60)
        self.assertEqual(v_280 & MASK_V, 0x2A60)
        self.assertEqual(v_304 & MASK_V, 0x5140)
        self.assertEqual(v_open & MASK_V, 0x10E0)
        self.assertEqual(v_305 & MASK_V, 0x10E0)
        self.assertEqual(v_306 & MASK_V, 0x10E0)

    def test_inc_y_prerender_at_dot_256(self):
        # https://www.nesdev.org/wiki/PPU_scrolling#At_dot_256_of_each_scanline
        # Vertical scroll (fine Y) increments at dot 256 of the pre-render line,
        # not dot 254, 255, 257, or 258.
        base = 261 * 341
        out = _run_ppucheck(
            "warmup 0",
            "w 6 0x00",
            "w 6 0x00",
            "w 1 0x08",        # enable BG rendering
            f"t {base + 255}", # at (261, 255), before dot 255 runs
            "t 1",             # run dot 255 -> must NOT increment fine Y
            "state",
            "t 1",             # run dot 256 -> MUST increment fine Y (0 -> 1)
            "state",
            "t 1",             # run dot 257 -> must NOT increment again
            "state",
        )
        v_255 = _parse_v(out[0])
        v_256 = _parse_v(out[1])
        v_257 = _parse_v(out[2])
        self.assertEqual(v_255 & 0x7000, 0x0000)
        self.assertEqual(v_256 & 0x7000, 0x1000)
        self.assertEqual(v_257 & 0x7000, 0x1000)


if __name__ == "__main__":
    unittest.main()
