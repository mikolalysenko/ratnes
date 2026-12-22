"""The composite picture of `--ntsc`, against the wiki's formulas worked out again here.

https://www.nesdev.org/wiki/NTSC_video: the levels, the twelve phases, the emphasis bits and the
matrix. The model below is written in floating point from that page's text and shares nothing
with src/ntsc.rt.
"""
import math
import os
import tempfile
import unittest

from harness import ines, ratnes
from screen_pictures import decode_png

LOW = (0.228, 0.312, 0.552, 0.880)
HIGH = (0.616, 0.840, 1.100, 1.100)
LOW_DIM = (0.192, 0.256, 0.448, 0.712)
HIGH_DIM = (0.500, 0.676, 0.896, 0.896)


def level(color, emphasis, phase):
    """The signal, 0 at $0F and 1 at $20, for one sample."""
    hue, row = color & 15, color >> 4
    if hue > 13:
        row = 1
    wave = lambda n: (n + phase) % 12 < 6
    dim = hue < 14 and any(emphasis >> bit & 1 and wave(n) for bit, n in enumerate((12, 4, 8)))
    up = hue == 0 or (hue < 13 and wave(hue))
    volts = ((HIGH_DIM if up else LOW_DIM) if dim else (HIGH if up else LOW))[row]
    return (volts - 0.312) / (1.100 - 0.312)


def decoded(samples):
    """RGB of twelve (phase, level) pairs: burst on -U, V a quarter of a cycle after U."""
    y = sum(v for _, v in samples) / 12
    u = sum(v * math.sin(math.pi * (p + 2.5) / 6) for p, v in samples) / 6
    v = sum(v * math.cos(math.pi * (p + 2.5) / 6) for p, v in samples) / 6
    rgb = (y + 1.139883 * v, y - 0.394642 * u - 0.580622 * v, y + 2.032062 * u)
    return [255 * min(1.0, max(0.0, c)) for c in rgb]


def model_line(colors, phase):
    """A line of 256 colours whose first sample has `phase`, away from the two edges."""
    signal = [level(colors[i // 8], 0, phase + i) for i in range(2048)]
    line = []
    for x in range(1, 255):
        first = 8 * x + 4 - 6
        line.append(decoded([(phase + i, signal[i]) for i in range(first, first + 12)]))
    return line


def program(palette, mask):
    """Writes four palette entries, then PPUMASK, with tile 0 everywhere: columns of colours 0, 1."""
    code = bytes([0x78, 0xD8, 0xA2, 0xFF, 0x9A])
    code += bytes([0x2C, 0x02, 0x20, 0x10, 0xFB]) * 2
    code += bytes([0xA9, 0x3F, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20])
    for value in palette:
        code += bytes([0xA9, value, 0x8D, 0x07, 0x20])
    code += bytes([0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20, 0x8D, 0x05, 0x20, 0x8D, 0x05, 0x20])
    code += bytes([0xA9, mask, 0x8D, 0x01, 0x20])
    code += bytes([0x4C, len(code) & 0xFF, 0x80])
    prg = bytearray(code + b"\xEA" * (32768 - len(code)))
    prg[0x7FFA:0x8000] = bytes([0x00, 0x80] * 3)
    return ines(bytes(prg), b"\x55" * 8 + b"\x00" * 8184)


class Composite(unittest.TestCase):
    def pictures(self, palette, mask, frames, *args):
        with tempfile.TemporaryDirectory() as folder:
            rom = os.path.join(folder, "t.nes")
            with open(rom, "wb") as f:
                f.write(program(palette, mask))
            png = os.path.join(folder, "%d.png")
            res = ratnes("run", rom, "--frames", max(frames), "--png", png, "--png-every", 1, *args)
            self.assertEqual(res.returncode, 0, res.stderr)
            got = []
            for frame in frames:
                with open(os.path.join(folder, "%d.png" % frame), "rb") as f:
                    got.append(decode_png(f.read())[2])
        return got

    def assertNear(self, got, want, note):
        for g, w in zip(got, want):
            self.assertLessEqual(abs(g - w), 1.5, (note, got, want))

    def test_a_flat_colour_does_not_depend_on_the_phase(self):
        # Rendering off shows the backdrop, https://www.nesdev.org/wiki/PPU_palettes#Backdrop_color
        for color, emphasis in ((0x0F, 0), (0x20, 0), (0x16, 0), (0x2A, 0), (0x02, 0), (0x38, 0),
                                (0x2D, 0), (0x20, 1), (0x20, 2), (0x20, 4), (0x16, 6), (0x21, 7), (0x0F, 7)):
            want = decoded([(p, level(color, emphasis, p)) for p in range(12)])
            for phase in (0, 1, 2):
                rows, = self.pictures([color], emphasis << 5, [6], "--ntsc", phase)
                for x, y in ((1, 0), (100, 100), (254, 239)):
                    self.assertNear(rows[y][x], want, ("$%02X" % color, emphasis, phase))

    def test_black_white_and_the_burst(self):
        self.assertEqual([round(c) for c in decoded([(p, level(0x0F, 0, p)) for p in range(12)])], [0, 0, 0])
        self.assertEqual([round(c) for c in decoded([(p, level(0x30, 0, p)) for p in range(12)])], [255] * 3)
        # Colour 8 has the burst's phase, -U: yellow, with no red-green lean beyond U's own.
        u = sum(level(0x18, 0, p) * math.sin(math.pi * (p + 2.5) / 6) for p in range(12))
        v = sum(level(0x18, 0, p) * math.cos(math.pi * (p + 2.5) / 6) for p in range(12))
        self.assertLess(u, -1)
        self.assertAlmostEqual(v, 0)

    def test_columns_of_two_greys_make_colours(self):
        """One-pixel columns, whose period is 4/3 of a colour cycle, on lines a third apart."""
        greys = [0x0F, 0x30]
        frames = [8, 9, 10, 11]
        starts = []
        for phase in (0, 1, 2):
            got = self.pictures(greys, 0x0A, frames, "--ntsc", phase)
            found = []
            for rows in got:
                fits = [s for s in (0, 4, 8) if self.fits(rows, greys, s)]
                self.assertEqual(len(fits), 1, "a picture has one phase")
                found.append(fits[0])
            # Two frames of 89,342 and 89,341 dots bring the phase round.
            self.assertEqual(found[0:2], found[2:4])
            self.assertNotEqual(found[0], found[1])
            starts.append(found[0])
        self.assertEqual(sorted(starts), [0, 4, 8])

    def fits(self, rows, greys, start):
        for y in (0, 1, 2, 120, 239):
            want = model_line([greys[x & 1] for x in range(256)], (start + y * 341 * 8) % 12)
            for x in range(1, 255):
                if any(abs(g - w) > 1.5 for g, w in zip(rows[y][x], want[x - 1])):
                    return False
        return True

    def test_the_palette_picture_stays_as_it_was(self):
        plain, = self.pictures([0x0F, 0x30], 0x0A, [8])
        self.assertEqual({tuple(p) for row in plain for p in row}, {(0, 0, 0), (255, 255, 255)})

    def test_refusals(self):
        with tempfile.TemporaryDirectory() as folder:
            rom = os.path.join(folder, "t.nes")
            with open(rom, "wb") as f:
                f.write(program([0x0F], 0))
            png = os.path.join(folder, "p.png")
            for args in (("--ntsc", "3", "--png", png), ("--ntsc", "x", "--png", png), ("--ntsc", "0"),
                         ("--ntsc", "0", "--png", png, "--region", "pal"),
                         ("--ntsc", "0", "--png", png, "--region", "dendy")):
                res = ratnes("run", rom, "--frames", 2, *args)
                self.assertNotEqual(res.returncode, 0, args)
                self.assertIn(b"--ntsc", res.stderr)


if __name__ == "__main__":
    unittest.main()
