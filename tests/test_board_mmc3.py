"""Tests for MMC3 (mapper 4) NES 2.0 submapper 2 (hard-wired mirroring).

https://www.nesdev.org/wiki/NES_2.0_submappers
"""
import os
import tempfile
import unittest

from cart_helpers import nes2, run_cartcheck, tagged_banks


class Mmc3Submapper2Tests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write_rom(self, image, name="mmc3.nes"):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as out:
            out.write(image)
        return path

    def check_cmds(self, image, cmds, name="mmc3.nes"):
        path = self.write_rom(image, name)
        if isinstance(cmds, list):
            cmds = "\n".join(cmds) + "\n"
        done = run_cartcheck(path, cmds)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").splitlines()

    def test_submapper2_hardwired_horizontal_ignores_a000(self):
        prg = tagged_banks(4, 8192)
        img = nes2(prg, mapper=4, submapper=2, mirroring=0)
        out = self.check_cmds(img, [
            "w A000 00",  # would select vertical on standard MMC3
            "pw 2000 11",
            "pw 2800 22",
            "pr 2400",    # horizontal mirrors $2000 -> $2400
            "pr 2C00",    # horizontal mirrors $2800 -> $2C00
            "w A000 01",
            "pr 2400",
            "pr 2C00",
        ])
        self.assertEqual(out, ["11", "22", "11", "22"])

    def test_submapper2_hardwired_vertical_ignores_a000(self):
        prg = tagged_banks(4, 8192)
        img = nes2(prg, mapper=4, submapper=2, mirroring=1)
        out = self.check_cmds(img, [
            "w A000 01",  # would select horizontal on standard MMC3
            "pw 2000 33",
            "pw 2400 44",
            "pr 2800",    # vertical mirrors $2000 -> $2800
            "pr 2C00",    # vertical mirrors $2400 -> $2C00
            "w A000 00",
            "pr 2800",
            "pr 2C00",
        ])
        self.assertEqual(out, ["33", "44", "33", "44"])


if __name__ == "__main__":
    unittest.main()
