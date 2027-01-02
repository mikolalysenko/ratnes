"""Famicom 3D System. OUT1 selects the open eye, independent of frame parity.
https://www.nesdev.org/wiki/Famicom_3D_System
"""
import tempfile
import unittest
from pathlib import Path

from harness import ines, ratnes
from screen_pictures import BLACK, decode_png

WAIT = bytes.fromhex("2C 02 20 10 FB")  # BIT PPUSTATUS / BPL
ROW = 113


def stop(code):
    pc = 0x8000 + len(code)
    code += bytes((0x4C, pc & 255, pc >> 8))
    return ines(code.ljust(32762, b"\xEA") + b"\x00\x80" * 3)


def select(value):
    return bytes((0xA9, value, 0x8D, 0x16, 0x40))


def paint(color):
    # Change only the universal background. Then point v away from the palette.
    return (bytes.fromhex("A93F 8D0620 A900 8D0620")
            + bytes((0xA9, color, 0x8D, 7, 0x20))
            + bytes.fromhex("A900 8D0620 8D0620"))


def fields():
    return stop(b"\x78" + WAIT * 2 + select(0xFD) + paint(0x16)
                + WAIT + select(2) + paint(0x12)
                + WAIT + select(7) + paint(0x21)
                + WAIT + select(4) + paint(0x28))


class Glasses(unittest.TestCase):
    def run_png(self, code, *args, fields=None):
        with tempfile.TemporaryDirectory() as tmp:
            rom = Path(tmp) / "test.nes"
            rom.write_bytes(code)
            path = Path(tmp) / "pair%d.png"
            opts = ("--png-every", 1) if fields else ()
            proc = ratnes("run", rom, "--png", path, "--hash", *opts, *args)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            if fields:
                return [decode_png((Path(tmp) / f"pair{i}.png").read_bytes())[2] for i in fields]
            return decode_png(path.read_bytes()), proc.stdout

    def test_pair_and_repeated_eye(self):
        # Both values 2 and 7 select the right eye. D0, D2, and high bits
        # change in both directions. The HVC-032 passes other devices through.
        for opts in ((), ("--ntsc", "1")):
            with self.subTest(options=opts):
                args = ("--frames", 6, *opts)
                raw = self.run_png(fields(), *args, fields=range(3, 7))
                views = self.run_png(fields(), *args, "--glasses", "pair", "--device",
                                     "family-trainer", fields=range(3, 7))
                self.assertEqual(len({x[ROW][100] for x in raw}), 4)
                for pair, (a, b) in zip(views, [(0, None), (0, 1), (0, 2), (3, 2)]):
                    self.assertEqual(len(pair), 240)
                    for y, line in enumerate(pair):
                        self.assertEqual(line[:256], raw[a][y])
                        self.assertEqual(line[256:], [BLACK] * 256 if b is None else raw[b][y])

    def test_single_eyes_and_anaglyph_leave_hash_unchanged(self):
        code = fields()
        (w, h, full), original = self.run_png(code, "--frames", 5)
        self.assertEqual((w, h), (256, 240))
        views = {}
        for mode in ("left", "right", "red-cyan"):
            (w, h, rgb), hashes = self.run_png(code, "--frames", 5, "--glasses", mode)
            self.assertEqual(hashes, original)
            self.assertEqual((w, h), (256, 240))
            views[mode] = rgb
        left, right = views["left"], views["right"]
        self.assertNotEqual(left[ROW][100], right[ROW][100])
        self.assertEqual(right, full)
        for y in range(240):
            want = [(a[0], b[1], b[2]) for a, b in zip(left[y], right[y])]
            self.assertEqual(views["red-cyan"][y], want)

    def test_midfield_change_on_get_only(self):
        # Change OUT1 once after vblank. On NTSC two CPU cycles are six
        # pixels. Shifting STA by one cycle can move the edge by zero or
        # six pixels because OUT1 only changes at the end of GET.
        cut = []
        for suffix in (b"", b"\xea", b"\x24\x00", b"\xea\xea"):
            code = stop(b"\x78" + WAIT * 2 + paint(0x31) + b"\xea" * 2550
                        + suffix + select(2))
            (w, h, pair), _ = self.run_png(code, "--frames", 3, "--glasses", "pair")
            self.assertEqual((w, h), (512, 240))
            right = [p for row in pair for p in row[256:]]
            boundary = right.count(BLACK)
            self.assertGreater(boundary, 256)
            self.assertLess(boundary, len(right) - 256)
            self.assertEqual(right[:boundary], [BLACK] * boundary)
            self.assertEqual(len(set(right[boundary:])), 1)
            cut.append(boundary)
        self.assertEqual(cut[1] - cut[0], 6)
        self.assertEqual(cut[3] - cut[1], 6)
        self.assertIn(cut[2], (cut[1], cut[3]))

    def test_partial_field(self):
        code = stop(b"\x78" + WAIT * 2 + select(2) + paint(0x31))
        (_, _, right), _ = self.run_png(code, "--cycles", 70000, "--glasses", "right")
        self.assertNotEqual(right[0][0], BLACK)
        self.assertEqual(right[-1][-1], BLACK)

    def test_reject_missing_png_or_unknown_view(self):
        with tempfile.TemporaryDirectory() as tmp:
            rom = Path(tmp) / "test.nes"
            rom.write_bytes(fields())
            for args in [("left",), ("crossed", "--png", Path(tmp) / "x.png")]:
                proc = ratnes("run", rom, "--frames", 1, "--glasses", *args)
                self.assertNotEqual(proc.returncode, 0)
                self.assertIn(b"--glasses", proc.stderr)
