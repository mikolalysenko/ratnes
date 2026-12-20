"""Tests for NROM-368 (mapper 0, 48 KiB PRG mapped at $4800-$FFFF).

Hardware reference:
- https://www.nesdev.org/wiki/NROM-368
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import nes2, run_cartcheck
from harness import STATECHECK, ines, need, ratnes


def _make_nrom368_prg():
    """Build a 49152-byte (3 x 16 KiB) NROM-368 PRG image:
    - 0x0000..0x0800: ignored padding (0xEE)
    - 0x0800..0xC000: unique bytes mapped linearly to CPU $4800-$FFFF."""
    buf = bytearray([0xEE] * 2048)
    for addr in range(0x4800, 0x10000):
        buf.append(((addr >> 8) ^ (addr & 0xFF)) & 0xFF)
    buf[0x4000:0x4003] = bytes([0x4C, 0x00, 0x80])
    buf[0xBFFC] = 0x00
    buf[0xBFFD] = 0x80
    return bytes(buf)


class Nrom368Tests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write_rom(self, image, name="test.nes"):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as out:
            out.write(image)
        return path

    def check_cmds(self, image, cmds, name="test.nes"):
        path = self.write_rom(image, name)
        done = run_cartcheck(path, "\n".join(cmds) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").splitlines()

    def test_nrom368_linear_mapping_and_open_bus(self):
        prg = _make_nrom368_prg()
        for label, img in (
            ("nes2", nes2(prg, mapper=0, prg_ram_shift=0)),
            ("ines", ines(prg, mapper=0)),
        ):
            with self.subTest(fmt=label):
                out = self.check_cmds(img, [
                    "r 47FF", "r 4800", "r 5FFF", "r 6000", "r 7FFF",
                    "r 8000", "r BFFF", "r FFFB", "r FFFC", "r FFFD", "r FFFF",
                ], name=f"nrom368_{label}.nes")
                self.assertEqual(out, [
                    "--", "48", "A0", "60", "80",
                    "4C", "40", "04", "00", "80", "00",
                ])

    def test_nrom368_savestate_roundtrip(self):
        img = nes2(_make_nrom368_prg(), mapper=0, prg_ram_shift=0)
        path = self.write_rom(img, "nrom368_state.nes")
        done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_nrom368_test1_rom_runs(self):
        rom_path = need(self, "nes-test-roms", "nrom368", "test1.nes")
        done = ratnes("run", rom_path, "--screen", "--cycles", 2000000)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
