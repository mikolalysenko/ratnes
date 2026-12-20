"""Unpinned diagnostic for NTSC PPUCTRL dot 257 across all four alignments.

Run with PYTHONPATH=.:tests from the project root. The design check needs only
Python. The second test requires the normal ratnes builder environment.
https://www.nesdev.org/wiki/PPU_registers#Bit_0_race_condition
"""
import os
from pathlib import Path
import tempfile
import unittest

from harness import RATNES
from tools.compare.probes import PROBES_BY_NAME
from tools.compare.probes.asm6502 import Asm
from tools.compare.probes.common import (
    OUT_BASE, PPUADDR, PPUCTRL, PPUMASK, PPUSTATUS, emit_done,
    emit_fill_palette_and_nt, emit_fill_row, emit_reset_preamble, emit_sync_vbl_sub,
)
from tools.compare.probes.ppu_probes import _make_probe_chr
from tools.compare.probes.runner import run_ratnes_local

PROBE = PROBES_BY_NAME["p17_mid_2000_nt"]
COUNT = 20
BEGIN = 2500
WRITE = 7009  # p17's first write moved three CPU cycles earlier, centering the edge
STEP = 29781  # rendering off at odd-frame skip, one frame plus one dot


def program(port):
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a)

    def background(b):
        # Tile 0 in left table. Opaque tile 1 in row 5 of right table.
        emit_fill_row(b, 32 + 5, 0, 32, 1)

    emit_fill_palette_and_nt(a, bg_tiles_fn=background, sprite0=(40, 8, 0, 16))
    a.jsr("sync_vbl")
    a.ldx_imm(0)
    a.delay_y(BEGIN - 10, "init")
    a.label("loop")
    # Both the current and temporary VRAM address select NT1. PPUCTRL
    # already selects NT1 too. Any plain early or late copy must keep NT1.
    for address, value in [(PPUADDR, 4), (PPUADDR, 0), (0x2100, 1), (PPUMASK, 0x1E)]:
        a.lda_imm(value)
        a.sta_abs(address)
    a.delay_y(WRITE - BEGIN - 24 - 6, "to_edge")
    a.lda_imm(1)
    a.sta_abs(port)
    a.delay_y(60, "after")
    a.lda_abs(PPUSTATUS)
    a.and_imm(0x40)
    a.sta_abx(OUT_BASE)
    a.lda_imm(0)
    a.sta_abs(PPUMASK)
    a.sta_abs(PPUCTRL)
    a.inx()
    a.cpx_imm(COUNT)
    a.beq("done")
    consumed = WRITE - BEGIN + 60 + 4 + 2 + 5 + 2 + 4 + 4 + 2 + 2 + 2
    a.delay_y(STEP - consumed - 3, "step")
    a.jmp("loop")
    a.label("done")
    emit_done(a)
    emit_sync_vbl_sub(a)
    return a


class Dot257(unittest.TestCase):
    def test_design(self):
        left, right = (program(port).resolve() for port in (0x2000, 0x2100))
        self.assertEqual(len(left), len(right))
        differences = [k for k in range(len(left)) if left[k] != right[k]]
        self.assertEqual(len(differences), 1)
        k = differences[0]
        self.assertEqual(left[k-4:k+1], bytes.fromhex("a9 01 8d 00 20"))
        self.assertEqual(right[k-4:k+1], bytes.fromhex("a9 01 8d 00 21"))
        self.assertEqual(3 * STEP - 262 * 341, 1)

    @unittest.skipUnless(os.path.isfile(RATNES), "requires ratnes test builder")
    def test_alignment_sweep(self):
        # Hardware expectation. Determine the affected phase and exact
        # index by capture before locking down any one cell as a fixture.
        absent = []
        with tempfile.TemporaryDirectory() as folder:
            for port in (0x2100, 0x2000):
                path = Path(folder) / f"race_{port:04x}.nes"
                path.write_bytes(program(port).build_nrom(chr_data=_make_probe_chr(), flags6=1))
                for phase in range(4):
                    result = run_ratnes_local(PROBE, str(path), RATNES, alignment=phase)
                    self.assertTrue(result["done"])
                    hits = result["data"]["hit"]
                    self.assertEqual(len(hits), COUNT)
                    self.assertLessEqual(set(hits), {0, 0x40})
                    if port == 0x2100:
                        self.assertEqual(hits, [0x40] * COUNT, phase)
                    else:
                        absent.extend((phase, i) for i, hit in enumerate(hits) if hit == 0)
        self.assertTrue(absent, "no left-table glitch anywhere on $2000")


if __name__ == "__main__":
    unittest.main()
