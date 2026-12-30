"""The test ROM that tools/hwtests builds, run on ratnes.

Its expected values come from a simulation of the 2A03's transistors (tools/hwtests/README.md says how, and for
which tests from something else). The ROM is built here, so the repository holds none."""
import os
import sys
import tempfile
import unittest

import harness

TOOLS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools", "hwtests")
sys.path.insert(0, TOOLS)
import build
import score

FRAMES = 6000


def run(rom, *options):
    state, found = score.verdicts(score.run_ratnes(harness.RATNES, rom, FRAMES, *options))
    names = [c.key for bank, _ in build.Rom(build.all_cases(), None).banks() for c in bank]
    return state, names, found


class HardwareTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.rom = os.path.join(cls.folder.name, "tests.nes")
        table = build.read_expected()
        with open(cls.rom, "wb") as f:
            f.write(build.Rom(build.all_cases(), build.look_up(table)).image())

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def check(self, *options):
        state, names, found = run(self.rom, *options)
        self.assertEqual(state, 2, "the ROM has not finished: %d of %d tests" % (sum(map(bool, found)), len(names)))
        self.assertEqual(len(found), len(names))
        kinds = {0: "not run", 2: "wrong", 3: "wrong in time"}
        wrong = ["%s: %s" % (n, kinds[v]) for n, v in zip(names, found) if v != 1]
        self.assertEqual(wrong, [], "%d of %d" % (len(wrong), len(names)))

    def test_early_chips(self):
        for first in "01":
            with self.subTest(get_first=first):
                self.check("--power-on-unexpected-dmc-reload", "0", "--power-on-get-first", first)

    def test_later_chips(self):
        for first in "01":
            with self.subTest(get_first=first):
                self.check("--power-on-unexpected-dmc-reload", "1", "--power-on-get-first", first)


if __name__ == "__main__":
    unittest.main()
