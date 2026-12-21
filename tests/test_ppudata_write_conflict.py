"""Probe a PPUDATA *write* against a simultaneous scroll reload.

See tests/test_ppu.py's matching read-only conflict test and
https://www.nesdev.org/wiki/PPU_glitches#PPU-internal_bus_conflicts .
The exact write-to-increment delay is UNPINNED. Sweep the final 18 dots
through the horizontal copy instead of hard-coding the read delay.
"""
import os
import tempfile
import unittest
from harness import PPUCHECK
from ppu_ref import PpuSession

H = 0x041F


def horizontal(line):
    fields = dict(tok.split("=", 1) for tok in line.split() if "=" in tok)
    return tuple(int(fields[tag], 16) & H for tag in ("v", "t"))


def issue(ppu, dot, command):
    # Set t._horizontal to $040A well before the race so that the $2005
    # and $2000 setup writes cannot cause it. Leave v alone until dot 257.
    out = ppu.run(
        "warmup 0", "w 6 0x20", "w 6 0", "w 1 0x08",
        f"t {341 + 180}", "w 0 1", "w 5 0x50", "w 5 0",
        f"t {dot - 180}", "state", command, f"t {258 - dot}", "state",
    )
    return horizontal(out[0]), horizontal(out[-1])


class Conflict(unittest.TestCase):
    def test_horizontal_arithmetic(self):
        # Copy x=0 on line 0, two tile advances during prefetch, then
        # 32 more on line 1. The next increment coincides with dot 257.
        def inc(h):
            return ((h ^ 0x400) & 0x400) if h & 31 == 31 else h + 1
        addr = 0
        for _ in range(34):
            addr = inc(addr)
        self.assertEqual(addr, 0x402)
        self.assertEqual(inc(addr) & 0x40A & H, 0x402)
        self.assertNotEqual(inc(addr) & 0x40A & H, 0x40A)

    @unittest.skipUnless(os.path.isfile(PPUCHECK), "requires ppucheck builder")
    def test_write_race(self):
        with tempfile.TemporaryDirectory() as tmp:
            ppu = PpuSession(tmp)
            # Read completing on dot 257 is already known to corrupt t.
            _, control = issue(ppu, 252, "r 7")
            self.assertEqual(control, (0x402, 0x402))
            found = []
            for dot in range(240, 258):
                before, after = issue(ppu, dot, "w 7 0x55")
                self.assertEqual(before[1], 0x40A)
                if after[1] != 0x40A:
                    self.assertEqual(after, control)
                    found.append(dot)
            self.assertTrue(found, "all writes left t unchanged")


if __name__ == "__main__":
    unittest.main()
