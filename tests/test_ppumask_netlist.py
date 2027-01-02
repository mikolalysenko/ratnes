"""The two $2001 sweeps with the OAM row copies of the simulated 2C02G.

These status bytes come from the coupled Visual 2A03 / Visual 2C02 netlists.
See docs/compare-probes.md for the delay assumptions and node observations.
The sweeps retain OAM across all 24 iterations. Running 24 cold boots misses
both the stale pixel and the loss of sprite identity.
https://www.nesdev.org/wiki/Visual_2C02
https://www.nesdev.org/wiki/Errata#Video
"""
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

from harness import ratnes
from test_clock_edges import POSITIONS, movie

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from tools.compare.probes.common import DONE_HI, DONE_LO, DONE_MAGIC, OUT_BASE
from tools.compare.probes.ppu_probes import build_p04_ppumask_off, build_p04_ppumask_on


class MaskSweeps(unittest.TestCase):
    def statuses(self, build, position):
        with tempfile.TemporaryDirectory() as tmp:
            rom = Path(tmp) / "mask.nes"
            mov = Path(tmp) / "clock.rnm"
            rom.write_bytes(build())
            mov.write_text(movie(POSITIONS[position], 100), encoding="ascii")
            addresses = list(range(OUT_BASE, OUT_BASE + 24)) + [DONE_LO, DONE_HI]
            wanted = ",".join("%04X" % i for i in addresses)
            r = ratnes("run", rom, "--movie", mov, "--oam-addr-copies", "on", "--peek", wanted)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = {int(a, 16): int(v, 16) for a, v in re.findall(rb"peek ([0-9A-F]{4})=([0-9A-F]{2})", r.stdout)}
        self.assertEqual((got[DONE_LO], got[DONE_HI]), DONE_MAGIC)
        return [got[a] for a in addresses[:-2]]

    def test_switched_off(self):
        # A sprite left unshifted on scanline 41 can hit on scanline 1
        # of the following frame, before its new sprite evaluation.
        for position in range(4):
            with self.subTest(position=position):
                want = [0] + [0x40] * 23
                if position >= 2:
                    want[15] = 0
                self.assertEqual(self.statuses(build_p04_ppumask_off, position), want)

    def test_switched_back_on(self):
        # The first overlap is real. In the first two positions an OAM
        # copy then removes the original sprite from slot zero.
        for position in range(4):
            with self.subTest(position=position):
                later = 0x1E if position < 2 else 0x5E
                self.assertEqual(self.statuses(build_p04_ppumask_on, position), [0x5E] + [later] * 23)
