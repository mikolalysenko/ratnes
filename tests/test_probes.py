"""Regression tests locking in what ratnes currently produces on every probe ROM.

These assertions record ratnes's current output, NOT hardware truth. See
docs/compare-probes.md for the comparison against Mesen 2.1.1 and the
hardware documentation for each probe.

When a deliberate accuracy change moves an output, record the new one here and
say in the commit which probes moved and why. Last moved by the AccuracyCoin
work of issue #18: p02_vbl_clear (the sprite flags now clear one dot before
the vertical blank flag, as Mesen has it) and p04_ppumask_off.
"""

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

EXPECTED = {
    "p01_vbl_set": {
        "2002": [0, 0, 0, 0, 0, 128, 128, 128, 128, 128, 128, 128, 128, 128],
        "nmi": [1, 1, 1, 1, 0, 0, 0, 1, 1, 1, 1, 1, 1, 1],
    },
    "p02_vbl_clear": {
        "2002": [224, 224, 224, 224, 224, 128, 0, 0, 0, 0, 0, 0, 0, 0],
    },
    "p03_sprite0_hit": {
        "2002": [30, 30, 30, 30, 30, 30, 30, 30, 94, 94, 94, 94, 94, 94, 94, 94, 94, 94, 94, 94, 94, 94, 94, 94],
    },
    "p04_ppumask_on": {
        "2002": [94] * 24,
    },
    "p04_ppumask_off": {
        "2002": [0, 64, 64, 64, 64, 64, 64, 64, 64, 64, 64, 64, 64, 64, 64, 0, 64, 64, 64, 64, 64, 64, 64, 64],
    },
    "p05_nmi_enable_delay": {
        "delay": [1, 1, 1, 1, 1, 2],
        "on_pre": [1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 1, 0, 0, 0],
        "off_vbl": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1],
    },
    "p06_odd_frame": {
        "off_12f": [0, 0, 0, 0, 128, 128, 128, 128],
        "on_12f": [0, 0, 128, 128, 128, 128, 128, 128],
        "d338_on": [128, 128, 128, 128, 128, 0, 0, 0, 0, 0, 0, 0],
        "d338_off": [0, 0, 0, 0, 0, 128, 128, 128, 128, 128, 128, 128],
    },
    "p07_frame_irq_inhibit": {
        "inh_A": [0, 0, 0, 0, 64, 64, 0, 0, 0, 0, 0, 0],
        "inh_B": [0, 0, 0, 64, 64, 0, 0, 0, 0, 0, 0, 0],
        "en_A": [0, 0, 0, 0, 64, 64, 64, 64, 64, 64, 64, 64],
        "irq": [0, 0, 1],
    },
    "p08_4017_parity": {
        "imm_A": [0, 0, 0, 0],
        "imm_B": [0, 0, 0, 0],
        "hf_A": [1, 1, 1, 0, 0, 0, 0, 0],
        "hf_B": [1, 1, 0, 0, 0, 0, 0, 0],
    },
    "p09_scroll_write_at": {
        "hit": [64] * 10 + [0] * 10,
    },
    "p09b_scroll_write_off": {
        "hit": [0] * 10 + [64] * 10,
    },
    "p10_open_bus": {
        "res": [26, 90, 0, 31, 0, 32, 0, 32, 80, 64, 79, 79, 87, 31, 32, 0],
    },
    "p11_controllers": {
        "bus": [64, 64, 224, 224, 160, 64, 0, 0],
        "p1": [64, 64, 64, 64, 64, 64, 64, 64, 65, 65],
        "p2": [64, 64, 64, 64, 64, 64, 64, 64, 65, 65],
        "strb1": [64, 64, 64, 64],
    },
    "p12_nrom_prgram": {
        "res": [0, 165, 90, 0, 60, 165],
    },
    "p13_len_halt_reload": {
        "ld0": [1, 1, 1, 3, 3, 3, 3, 3],
        "ld1": [1, 1, 1, 1, 1, 1, 1, 1],
        "h1": [1, 1, 1, 0, 0, 0, 0, 0],
        "h0": [0, 0, 0, 1, 1, 1, 1, 1],
    },
    "p14_v_copy_delay": {
        "hit": [64] * 13 + [0] * 11,
    },
    "p15_irq_clear_parity": {
        "rd_A": [64, 0, 0, 0],
        "rd_B": [64, 0, 0, 0],
        "cli_A": [1, 1, 1, 1],
        "cli_B": [1, 1, 1, 1],
    },
}


class ProbeTests(unittest.TestCase):
    def test_all_probes_registered(self):
        self.assertEqual([p["name"] for p in PROBES], list(EXPECTED.keys()))

    def test_probes_match_current_ratnes(self):
        if not os.path.isfile(RATNES):
            self.skipTest(f"missing ratnes binary at {RATNES}")
        with tempfile.TemporaryDirectory() as td:
            for probe in PROBES:
                with self.subTest(probe=probe["name"]):
                    rom_path = os.path.join(td, f"{probe['name']}.nes")
                    with open(rom_path, "wb") as f:
                        f.write(probe["builder"]())
                    res = run_ratnes_local(probe, rom_path, RATNES, timeout=180)
                    self.assertTrue(res["done"], f"{probe['name']} did not write done marker")
                    self.assertEqual(res["data"], EXPECTED[probe["name"]])


if __name__ == "__main__":
    unittest.main()
