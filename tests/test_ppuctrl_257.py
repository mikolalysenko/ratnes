"""Believed (UNPINNED) alignment sweep for NTSC PPUCTRL dot 257 bit-0 race.

Run with PYTHONPATH=.:tests from the project root. The design check needs only
Python. The remaining tests require the normal ratnes builder environment.

Hardware references:
- https://www.nesdev.org/wiki/PPU_registers#Bit_0_race_condition
- https://www.nesdev.org/wiki/PPU_scrolling#At_dot_257_of_each_scanline

Status: BELIEVED, NOT PINNED BY HARDWARE CAPTURE.
The locked glitch cells `EXPECTED_GLITCH_CELLS = [(2, 8), (3, 8)]` come from
the NESdev mechanism combined with ratnes's sub-cycle clock model
(`crates/nes/src/clock.rt`: NTSC `read_at = 5`, `write_at = 7`, `ppu_div = 4`),
where dots completing in the open-bus early-write window `(read_at, write_at]`
occur on alignments 2 (dot at 6) and 3 (dot at 7), not 0 (dot at 4) or 1 (dot
at 5). No hardware capture ROM yet pins which NTSC alignments glitch or the
exact open-bus window width; see `docs/pinning.md`.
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
# `sync_vbl` exits at (241, 2). With STEP = 29781 (+1 PPU dot per iteration),
# WRITE = 7016 puts iteration 0 at (40, 249) on phases 0-1 and (40, 250) on
# phases 2-3, centering scanline 40 dot 257 cleanly at index 8.
# (The original draft used 7009 from p17's commented 7012, but p17 had a
# 2-cycle loop undercount and stepped +7 dots/iter; at +1 dot/iter, 7009 only
# swept (40, 228)..(40, 248) and stopped 9 dots short of dot 257.)
WRITE = 7016
STEP = 29781  # rendering off at odd-frame skip, one frame plus one dot

# BELIEVED (UNPINNED): no hardware capture ROM pins the exact NTSC alignment
# phases that glitch; derived from NESdev + `crates/nes/src/clock.rt`
# (`read_at = 5`, `write_at = 7`, `ppu_div = 4`).
EXPECTED_GLITCH_CELLS = [(2, 8), (3, 8)]


def _build_sweep(emit_init, emit_write, write_cycles, after_write_restore=None, restore_cycles=0):
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a)

    def background(b):
        # Tile 0 in left table. Opaque tile 1 in row 5 of right table.
        emit_fill_row(b, 32 + 5, 0, 32, 1)

    emit_fill_palette_and_nt(a, bg_tiles_fn=background, sprite0=(40, 8, 0, 16))
    if emit_init is not None:
        emit_init(a)
    a.jsr("sync_vbl")
    a.ldx_imm(0)
    a.delay_y(BEGIN - 10, "init")
    a.label("loop")
    # Both the current and temporary VRAM address select NT1. PPUCTRL
    # already selects NT1 too. Any plain early or late copy must keep NT1.
    for address, value in [(PPUADDR, 4), (PPUADDR, 0), (0x2100, 1), (PPUMASK, 0x1E)]:
        a.lda_imm(value)
        a.sta_abs(address)
    a.delay_y(WRITE - BEGIN - 24 - write_cycles, "to_edge")
    emit_write(a)
    if after_write_restore is not None:
        after_write_restore(a)
    a.delay_y(60 - restore_cycles, "after")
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


def program(port):
    def emit_write(a):
        a.lda_imm(1)
        a.sta_abs(port)

    return _build_sweep(None, emit_write, write_cycles=6)


def program_sta_abx_cross(dummy_byte):
    """`STA $1FF0,X` with `X = $10` -> writes `$2000`, dummy-reads `$1F00` (RAM `$0700`).

    The instruction's operand high byte is `$1F` (odd) and the effective write
    target is `$2000` (even), so only `dummy_byte` placed on `nes.bus` by the
    cycle-4 dummy read can determine whether dot 257 glitches.
    """
    def emit_init(a):
        a.lda_imm(dummy_byte)
        a.sta_abs(0x0700)

    def emit_write(a):
        a.stx_zp(0x02)         # 3 cycles
        a.ldx_imm(0x10)        # 2 cycles
        a.lda_imm(1)           # 2 cycles
        a.sta_abx(0x1FF0)      # 5 cycles (cycle 4 dummy-reads $1F00 -> $0700, cycle 5 writes $2000)

    def restore(a):
        a.ldx_zp(0x02)         # 3 cycles

    return _build_sweep(emit_init, emit_write, write_cycles=12, after_write_restore=restore, restore_cycles=3)


def program_sta_abx_2100_open_bus():
    """`STA $2100,X` with `X = 0` -> writes `$2100`, dummy-reads `$2100` (PPU `io_latch = $1E`).

    Even though the operand and target high byte is `$21` (odd), the cycle-4
    dummy read of write-only `$2100` places `ppu.io_latch` (`$1E`, even, from
    the preceding `STA PPUMASK`) onto `nes.bus`, so dot 257 still glitches.
    """
    def emit_write(a):
        a.stx_zp(0x02)         # 3 cycles
        a.ldx_imm(0x00)        # 2 cycles
        a.lda_imm(1)           # 2 cycles
        a.sta_abx(0x2100)      # 5 cycles (cycle 4 dummy-reads $2100 -> io_latch $1E)

    def restore(a):
        a.ldx_zp(0x02)         # 3 cycles

    return _build_sweep(None, emit_write, write_cycles=12, after_write_restore=restore, restore_cycles=3)


def program_sta_izy_cross(dummy_byte):
    """`STA ($00),Y` with `($00) = $1FF0`, `Y = $10` -> writes `$2000`, dummy-reads `$1F00` (`$0700`)."""
    def emit_init(a):
        a.lda_imm(dummy_byte)
        a.sta_abs(0x0700)
        a.lda_imm(0xF0)
        a.sta_zp(0x00)
        a.lda_imm(0x1F)
        a.sta_zp(0x01)

    def emit_write(a):
        a.ldy_imm(0x10)        # 2 cycles
        a.lda_imm(1)           # 2 cycles
        a.sta_izy(0x00)        # 6 cycles (cycle 5 dummy-reads $1F00 -> $0700, cycle 6 writes $2000)

    return _build_sweep(emit_init, emit_write, write_cycles=10)


class Dot257(unittest.TestCase):
    def _sweep(self, asm_obj, name):
        absent = []
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / f"{name}.nes"
            path.write_bytes(asm_obj.build_nrom(chr_data=_make_probe_chr(), flags6=1))
            for phase in range(4):
                result = run_ratnes_local(PROBE, str(path), RATNES, alignment=phase)
                self.assertTrue(result["done"])
                hits = result["data"]["hit"]
                self.assertEqual(len(hits), COUNT)
                self.assertLessEqual(set(hits), {0, 0x40})
                absent.extend((phase, i) for i, hit in enumerate(hits) if hit == 0)
        return absent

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
        # BELIEVED (UNPINNED): no hardware capture ROM pins these exact cells;
        # locked to the alignments where ratnes's `(read_at, write_at]` window
        # catches dot 257 (see module docstring and `docs/pinning.md`).
        self.assertEqual(self._sweep(program(0x2100), "race_2100"), [])
        self.assertEqual(self._sweep(program(0x2000), "race_2000"), EXPECTED_GLITCH_CELLS)

    @unittest.skipUnless(os.path.isfile(RATNES), "requires ratnes test builder")
    def test_indexed_stores_use_dummy_read_bus(self):
        # STA $1FF0,X (X=$10 -> $2000, dummy read of RAM $1F00/$0700):
        # bit 0 comes from the dummy-read byte on `nes.bus`, not `$1F` or `$20`.
        self.assertEqual(self._sweep(program_sta_abx_cross(0x00), "abx_even"), EXPECTED_GLITCH_CELLS)
        self.assertEqual(self._sweep(program_sta_abx_cross(0x01), "abx_odd"), [])
        # STA $2100,X (X=$00 -> $2100, dummy read of PPU open bus `io_latch = $1E`):
        # glitches even on `$2100` because the dummy read puts `$1E` (even) on `nes.bus`.
        self.assertEqual(self._sweep(program_sta_abx_2100_open_bus(), "abx_2100_latch"), EXPECTED_GLITCH_CELLS)
        # STA ($00),Y (($00)=$1FF0, Y=$10 -> $2000, dummy read of RAM $1F00/$0700):
        self.assertEqual(self._sweep(program_sta_izy_cross(0x00), "izy_even"), EXPECTED_GLITCH_CELLS)
        self.assertEqual(self._sweep(program_sta_izy_cross(0x01), "izy_odd"), [])


if __name__ == "__main__":
    unittest.main()
