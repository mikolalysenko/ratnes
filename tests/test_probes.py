"""Regression tests comparing ratnes against recorded probe outputs.

These expected values (in tests/expected/probes.json) are NOT hardware truth.
They record what ratnes currently produces alongside what Mesen 2.1.1
produced, so that any unintended change shows up immediately. When a
deliberate accuracy change moves an output, re-record with:

    python3 -m tools.compare.probes.runner record --bin /work/build/ratnes-dev

and say in the commit which probes moved and why. See docs/compare-probes.md
for the comparison against Mesen 2.1.1 and the hardware evidence for each
probe.
"""

import json
import os
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from harness import RATNES
from tools.compare.probes import PROBES
from tools.compare.probes.runner import run_ratnes_local

EXPECTED_PATH = os.path.join(ROOT, "tests", "expected", "probes.json")


def _load_expected():
    with open(EXPECTED_PATH, "r", encoding="utf-8") as f:
        return json.load(f)["probes"]


class ProbeTests(unittest.TestCase):
    def test_all_probes_registered(self):
        expected = _load_expected()
        self.assertEqual([p["name"] for p in PROBES], list(expected.keys()))

    def test_probes_match_current_ratnes(self):
        if not os.path.exists(RATNES):
            self.skipTest(f"missing ratnes binary at {RATNES}")
        expected = _load_expected()
        with tempfile.TemporaryDirectory() as td:
            for probe in PROBES:
                with self.subTest(probe=probe["name"]):
                    rom_path = os.path.join(td, f"{probe['name']}.nes")
                    with open(rom_path, "wb") as f:
                        f.write(probe["builder"]())
                    res = run_ratnes_local(probe, rom_path, RATNES, timeout=180)
                    self.assertTrue(res["done"], f"{probe['name']} did not write done marker")
                    self.assertEqual(res["data"], expected[probe["name"]]["ratnes"])


if __name__ == "__main__":
    unittest.main()
