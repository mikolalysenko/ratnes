"""MMC2/MMC4 whole-line latch tiles, `reads::plain` multi-line runs, and mapper 141 wired CHR RAM
in blocks against single cycles (`--coverage`).

Each test builds synthetic NES 2.0 ROM images and compares blocks against single cycles on every
frame's picture hash, audio output, and final canonical console savestate.

Situations pinned here:
- MMC2 (mapper 9) and MMC4 (mapper 10):
  - Tiles $FC, $FD, $FE, and $FF at every column 0..31, in both pattern halves ($2000 bit 4 = 0/1),
    at the nametable boundary (including `v & $1F == 0` and non-zero coarse X), and in the two
    prefetch columns fetched at the end of each line (dots 321..336).
  - All eight fine-Y tile rows (0..7), pinning MMC2's lower-half row-0-only trigger ($0FD8/$0FE8)
    against MMC2's upper-half and MMC4's full 8-row triggers ($xFD8-$xFDF / $xFE8-$xFEF).
  - Sprites using tiles $FC, $FD, $FE, and $FF in both 8x8 (lower and upper halves) and 8x16 modes,
    including vertically flipped sprites and sprite 0 hits across latch switches.
  - Both mirroring arrangements (Vertical $F000=0 and Horizontal $F000=1).
  - Mid-picture writes to $B000-$F000 and $2000 between multi-line `reads::plain` stretches.
  - Pattern ROM sizes from 1 bank (4 KiB) up to 32 banks (128 KiB), including non-power-of-two counts.
- Mapper 141 (Sachen 8259A) with CHR ROM and with 8 KiB wired CHR RAM (no CHR ROM).
- NTSC, PAL, and Dendy regions.

References:
- https://www.nesdev.org/wiki/MMC2#CHR_banking
- https://www.nesdev.org/wiki/MMC4#Banks
- https://www.nesdev.org/wiki/Sachen_8259#Errata
- https://www.nesdev.org/wiki/PPU_rendering#Line-by-line_timing
"""
import os
import tempfile
import unittest

from cart_helpers import nes2
from harness import ratnes

# Zero-page variables.
ZP_FRAME = 0x10
ZP_RNG = 0x11
ZP_TMP = 0x12
ZP_PTR_LO = 0x14
ZP_PTR_HI = 0x15
ZP_CNT = 0x16
ZP_ROW = 0x17


def tagged_chr_4k(num_banks, seed=1):
    """Build `num_banks` 4 KiB CHR ROM banks where every bank, tile, and row has distinct bytes,
    while tile $01 is solid $FF in every bank for reliable sprite-0 hits."""
    out = bytearray(num_banks * 4096)
    for bank in range(num_banks):
        base = bank * 4096
        b_lo = ((bank * 53 + 19 + seed * 7) & 0xFF) | 0x01
        b_hi = ((bank * 97 + 31 + seed * 11) & 0xFF) | 0x02
        for tile in range(256):
            t_off = base + tile * 16
            if tile == 0x01:
                for k in range(16):
                    out[t_off + k] = 0xFF
            else:
                for r in range(8):
                    out[t_off + r] = ((tile * 13 + r * 29) ^ b_lo) & 0xFF
                    out[t_off + 8 + r] = ((tile * 41 + r * 17) ^ b_hi) & 0xFF
    return bytes(out)


class Asm:
    """Small 6502 assembler with labels and forward branch/absolute fixups."""

    def __init__(self, base):
        self.base = base
        self.buf = bytearray()
        self.labels = {}
        self.fixups = []

    @property
    def pc(self):
        return self.base + len(self.buf)

    def label(self, name):
        self.labels[name] = self.pc

    def emit(self, *bs):
        self.buf.extend(b & 0xFF for b in bs)

    def data(self, name, bs):
        self.label(name)
        self.buf.extend(b & 0xFF for b in bs)

    def imm(self, op, v):
        self.emit(op, v)

    def abs(self, op, addr):
        self.emit(op, addr & 0xFF, (addr >> 8) & 0xFF)

    def abs_label(self, op, name):
        self.emit(op)
        self.fixups.append(("abs", len(self.buf), name))
        self.emit(0, 0)

    def br(self, op, name):
        self.emit(op)
        self.fixups.append(("rel", len(self.buf), name))
        self.emit(0)

    def finish(self, size, nmi_label, reset_label, irq_label):
        for kind, pos, name in self.fixups:
            target = self.labels[name]
            if kind == "abs":
                self.buf[pos] = target & 0xFF
                self.buf[pos + 1] = (target >> 8) & 0xFF
            else:
                delta = target - (self.base + pos + 1)
                assert -128 <= delta <= 127, f"branch to {name} out of range: {delta}"
                self.buf[pos] = delta & 0xFF
        assert len(self.buf) <= size - 6, f"code too large: {len(self.buf)} > {size - 6}"
        self.buf.extend(b"\xEA" * (size - 6 - len(self.buf)))
        for name in (nmi_label, reset_label, irq_label):
            addr = self.labels[name]
            self.buf.extend((addr & 0xFF, (addr >> 8) & 0xFF))
        return bytes(self.buf)


LDA_IMM, LDX_IMM, LDY_IMM = 0xA9, 0xA2, 0xA0
LDA_ZP, LDX_ZP, LDY_ZP = 0xA5, 0xA6, 0xA4
STA_ZP, STX_ZP, STY_ZP = 0x85, 0x86, 0x84
INC_ZP, DEC_ZP = 0xE6, 0xC6
LDA_ABS, STA_ABS, BIT_ABS = 0xAD, 0x8D, 0x2C
LDA_ABSX, STA_ABSX = 0xBD, 0x9D
LDA_ABSY = 0xB9
AND_IMM, ORA_IMM, EOR_IMM, CMP_IMM, ADC_IMM = 0x29, 0x09, 0x49, 0xC9, 0x69
CPX_IMM, CPY_IMM = 0xE0, 0xC0
TAX, TXA, TAY, TYA, TXS = 0xAA, 0x8A, 0xA8, 0x98, 0x9A
INX, DEX, INY, DEY, NOP = 0xE8, 0xCA, 0xC8, 0x88, 0xEA
PHA, PLA, SEI, CLD, CLC = 0x48, 0x68, 0x78, 0xD8, 0x18
JMP_ABS, JSR, RTS, RTI = 0x4C, 0x20, 0x60, 0x40
BPL, BNE, BEQ, BCC = 0x10, 0xD0, 0xF0, 0x90


def _emit_wait_vblanks(a, count=2):
    a.abs(BIT_ABS, 0x2002)
    for k in range(count):
        lbl = f"vbl_{k}_{a.pc}"
        a.label(lbl)
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, lbl)


def _emit_palette_init(a):
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDX_IMM, 0x20)
    a.imm(LDA_IMM, 0x0D)
    lbl = f"pal_{a.pc}"
    a.label(lbl)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x07)
    a.imm(AND_IMM, 0x3F)
    a.abs(STA_ABS, 0x2007)
    a.emit(DEX)
    a.br(BNE, lbl)


def _emit_delay_sub(a, name="delay_sub"):
    """Subroutine: wait `X * 80` cycles (+ JSR/RTS) without touching PPU/cartridge registers."""
    a.label(name)
    a.imm(CPX_IMM, 0)
    a.br(BEQ, name + "_done")
    a.label(name + "_loop")
    a.imm(LDY_IMM, 15)          # 2
    a.label(name + "_inner")
    a.emit(DEY)                 # 2
    a.br(BNE, name + "_inner")  # 3 * 14 + 2 = 44 (total inner = 74)
    a.imm(INC_ZP, ZP_TMP)       # 5
    a.emit(DEX)                 # 2
    a.br(BNE, name + "_loop")   # 3 -> 86 cycles/iter
    a.label(name + "_done")
    a.emit(RTS)


def _make_latch_nt_row(row_idx, table_idx):
    """Build a 32-byte nametable row that puts $FC, $FD, $FE, and $FF at every column 0..31 across
    the 30 rows, including pairs at the nametable edge (columns 0, 1, 30, 31) and in adjacent runs."""
    row = bytearray(32)
    if row_idx == 0:
        # Solid tile $01 across top row for sprite-0 hit, interrupted by $FD/$FE triggers.
        for c in range(32):
            row[c] = 0xFD if c in (1, 15, 31) else (0xFE if c in (0, 8, 24) else 0x01)
    else:
        # Rotate a pattern containing $FC, $FD, $FE, $FF plus ordinary tiles by row_idx so every
        # column 0..31 gets all four special tiles across the picture.
        base_tiles = [
            0xFC, 0x10, 0xFD, 0x22, 0x33, 0xFE, 0x44, 0xFF,
            0xFD, 0xFE, 0x55, 0xFC, 0xFF, 0x66, 0xFD, 0x77,
            0xFE, 0x01, 0x88, 0xFC, 0xFD, 0x99, 0xFE, 0xFF,
            0xAA, 0xFD, 0xBB, 0xFE, 0xCC, 0xFC, 0xFD, 0xFE,
        ]
        shift = (row_idx + table_idx * 7) & 31
        for c in range(32):
            val = base_tiles[(c + shift) & 31]
            # Guarantee $FD and $FE right on the nametable seam (columns 0, 1, 30, 31) on many rows.
            if (row_idx & 3) == 1 and c == 31:
                val = 0xFD if (table_idx & 1) == 0 else 0xFE
            elif (row_idx & 3) == 2 and c == 0:
                val = 0xFE if (table_idx & 1) == 0 else 0xFD
            elif (row_idx & 3) == 3 and c in (1, 30):
                val = 0xFE if c == 1 else 0xFD
            row[c] = val
    return bytes(row)


def _make_latch_oam(frame_variant=0):
    """Build 256 bytes of OAM with sprites carrying tiles $FC, $FD, $FE, $FF (plus ordinary tiles),
    including vertically flipped ($80) and horizontally flipped ($40) sprites across scanlines 4..220."""
    out = bytearray(256)
    # Sprite 0: solid tile $01 near top-left for sprite 0 hit.
    out[0:4] = bytes([6, 0x01, 0x00, 24])
    special = [0xFC, 0xFD, 0xFE, 0xFF]
    for i in range(1, 64):
        # Spread sprites so every scanline band sees multiple sprites with $FC/$FD/$FE/$FF,
        # including slots 0..7 on the same scanline (rows 16, 48, 80, 112, 144, 176, 208).
        group = (i - 1) // 7
        slot = (i - 1) % 7
        y = (16 + group * 24 + (slot & 1) * (frame_variant & 7)) % 224
        if slot < 4:
            tile = special[(slot + group + frame_variant) & 3]
        else:
            tile = (0x10 + i * 7 + frame_variant * 3) & 0xFF
        attr = ((i * 3 + frame_variant) & 0x03) | (0x80 if (i & 1) else 0x00) | (0x40 if (i & 2) else 0x00)
        x = (12 + slot * 32 + (group * 5)) & 0xF8
        out[4 * i:4 * i + 4] = bytes([y, tile, attr, x])
    return bytes(out)


def build_mmc24_rom(mapper, num_chr_banks, schedule, mid_writes=True, seed=1):
    """Build a synthetic MMC2 (mapper 9) or MMC4 (mapper 10) NES 2.0 image.

    `schedule` is a list of tuples:
      (ctrl, b0_fd, b0_fe, b1_fd, b1_fe, mirror, sx, sy, mid_delay, mid_ctrl, mid_b0, mid_b1, mid_mir)
    where `mid_delay` (in 20-cycle units from NMI end; 0 disables mid-picture writes) triggers
    mid-picture writes to $B000/$C000/$D000/$E000/$F000/$2000 between `reads::plain` stretches.
    """
    assert mapper in (9, 10)
    # 32 KiB PRG: on MMC2, $A000-$FFFF are fixed to last three 8 KiB banks (1, 2, 3);
    # on MMC4, $C000-$FFFF is fixed to last 16 KiB bank (bank 1 = 8 KiB banks 2, 3).
    # Put all code and tables in $C000-$FFFF (16 KiB) so both MMC2 and MMC4 map it identically.
    a = Asm(0xC000)

    n = len(schedule)
    a.data("tbl_ctrl", [r[0] for r in schedule])
    a.data("tbl_b0fd", [r[1] for r in schedule])
    a.data("tbl_b0fe", [r[2] for r in schedule])
    a.data("tbl_b1fd", [r[3] for r in schedule])
    a.data("tbl_b1fe", [r[4] for r in schedule])
    a.data("tbl_mir", [r[5] for r in schedule])
    a.data("tbl_sx", [r[6] for r in schedule])
    a.data("tbl_sy", [r[7] for r in schedule])
    a.data("tbl_mdel", [r[8] for r in schedule])
    a.data("tbl_mctrl", [r[9] for r in schedule])
    a.data("tbl_mb0", [r[10] for r in schedule])
    a.data("tbl_mb1", [r[11] for r in schedule])
    a.data("tbl_mmir", [r[12] for r in schedule])

    # Two OAM pages toggled by frame parity to vary sprite rows/tiles.
    a.data("oam_even", _make_latch_oam(0))
    a.data("oam_odd", _make_latch_oam(3))

    # Precomputed nametable row data for two nametables (30 rows * 32 bytes * 2 = 1920 bytes).
    nt0_rows = b"".join(_make_latch_nt_row(r, 0) for r in range(30))
    nt1_rows = b"".join(_make_latch_nt_row(r, 1) for r in range(30))
    nt0_attrs = bytes(((i * 53 + 17) & 0xFF) for i in range(64))
    nt1_attrs = bytes(((i * 89 + 43) & 0xFF) for i in range(64))
    a.data("nt0_data", nt0_rows + nt0_attrs)
    a.data("nt1_data", nt1_rows + nt1_attrs)

    _emit_delay_sub(a, "delay_sub")

    # Helper to copy 1024 bytes from (ZP_PTR_LO/HI) to $2007.
    a.label("copy_1k")
    a.imm(LDX_IMM, 4)
    a.imm(LDY_IMM, 0)
    a.label("copy_1k_loop")
    a.emit(0xB1, ZP_PTR_LO)   # LDA ($14),Y
    a.abs(STA_ABS, 0x2007)
    a.emit(INY)
    a.br(BNE, "copy_1k_loop")
    a.imm(INC_ZP, ZP_PTR_HI)
    a.emit(DEX)
    a.br(BNE, "copy_1k_loop")
    a.emit(RTS)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(STA_ZP, ZP_FRAME)
    a.imm(STA_ZP, ZP_TMP)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)
    a.imm(LDA_IMM, 0x0F)
    a.abs(STA_ABS, 0x4015)

    # Set initial MMC2/MMC4 banks and vertical mirroring.
    a.imm(LDA_IMM, 0)
    a.abs(STA_ABS, 0xA000)
    a.abs(STA_ABS, 0xF000)
    a.imm(LDA_IMM, schedule[0][1])
    a.abs(STA_ABS, 0xB000)
    a.imm(LDA_IMM, schedule[0][2])
    a.abs(STA_ABS, 0xC000)
    a.imm(LDA_IMM, schedule[0][3])
    a.abs(STA_ABS, 0xD000)
    a.imm(LDA_IMM, schedule[0][4])
    a.abs(STA_ABS, 0xE000)

    _emit_wait_vblanks(a, 2)

    # Fill $2000-$23FF (nt0) and $2400-$27FF (nt1) under vertical mirroring (two distinct CIRAM pages).
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    nt0_addr = a.labels["nt0_data"]
    a.imm(LDA_IMM, nt0_addr & 0xFF)
    a.imm(STA_ZP, ZP_PTR_LO)
    a.imm(LDA_IMM, nt0_addr >> 8)
    a.imm(STA_ZP, ZP_PTR_HI)
    a.abs_label(JSR, "copy_1k")
    nt1_addr = a.labels["nt1_data"]
    a.imm(LDA_IMM, nt1_addr & 0xFF)
    a.imm(STA_ZP, ZP_PTR_LO)
    a.imm(LDA_IMM, nt1_addr >> 8)
    a.imm(STA_ZP, ZP_PTR_HI)
    a.abs_label(JSR, "copy_1k")

    _emit_palette_init(a)

    # Copy initial OAM to $0200 and DMA it.
    a.imm(LDX_IMM, 0)
    a.label("init_oam")
    a.abs_label(LDA_ABSX, "oam_even")
    a.abs(STA_ABSX, 0x0200)
    a.emit(INX)
    a.br(BNE, "init_oam")
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    a.imm(LDA_IMM, schedule[0][0])
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.label("main_loop")
    a.imm(LDX_IMM, 12)
    a.abs_label(JSR, "delay_sub")
    a.abs_label(JMP_ABS, "main_loop")

    # NMI drives each frame's schedule entry, optional mid-picture writes, and returns to main_loop.
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.imm(LDX_ZP, ZP_FRAME)
    # Toggle OAM table by frame parity and DMA.
    a.emit(TXA)
    a.imm(AND_IMM, 1)
    a.br(BNE, "nmi_oam_odd")
    a.imm(LDY_IMM, 0)
    a.label("nmi_oe")
    a.abs_label(LDA_ABSY, "oam_even")
    a.emit(0x99, 0x00, 0x02)   # STA $0200,Y
    a.emit(INY)
    a.br(BNE, "nmi_oe")
    a.abs_label(JMP_ABS, "nmi_dma")
    a.label("nmi_oam_odd")
    a.imm(LDY_IMM, 0)
    a.label("nmi_oo")
    a.abs_label(LDA_ABSY, "oam_odd")
    a.emit(0x99, 0x00, 0x02)
    a.emit(INY)
    a.br(BNE, "nmi_oo")
    a.label("nmi_dma")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2003)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Program MMC2/MMC4 CHR banks and mirroring for this frame.
    a.abs_label(LDA_ABSX, "tbl_b0fd")
    a.abs(STA_ABS, 0xB000)
    a.abs_label(LDA_ABSX, "tbl_b0fe")
    a.abs(STA_ABS, 0xC000)
    a.abs_label(LDA_ABSX, "tbl_b1fd")
    a.abs(STA_ABS, 0xD000)
    a.abs_label(LDA_ABSX, "tbl_b1fe")
    a.abs(STA_ABS, 0xE000)
    a.abs_label(LDA_ABSX, "tbl_mir")
    a.abs(STA_ABS, 0xF000)

    # Scroll & PPUCTRL/PPUMASK.
    a.abs(BIT_ABS, 0x2002)
    a.abs_label(LDA_ABSX, "tbl_sx")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_sy")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_ctrl")
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Advance schedule index (mod n) and store in $10.
    a.emit(TXA)
    a.imm(STA_ZP, ZP_ROW)
    a.emit(INX)
    a.imm(CPX_IMM, n)
    a.br(BCC, "nmi_keep_idx")
    a.imm(LDX_IMM, 0)
    a.label("nmi_keep_idx")
    a.imm(STX_ZP, ZP_FRAME)

    if mid_writes:
        # Optionally wait into the middle of the picture, letting `reads::plain` run many lines,
        # then change banks, mirroring, and PPUCTRL mid-picture and let `reads::plain` continue.
        a.imm(LDY_ZP, ZP_ROW)
        a.abs_label(LDA_ABSY, "tbl_mdel")
        a.br(BEQ, "nmi_done")
        a.emit(TAX)
        a.abs_label(JSR, "delay_sub")
        a.imm(LDY_ZP, ZP_ROW)
        a.abs_label(LDA_ABSY, "tbl_mb0")
        a.abs(STA_ABS, 0xB000)
        a.emit(EOR_IMM, 0x01)
        a.abs(STA_ABS, 0xC000)
        a.abs_label(LDA_ABSY, "tbl_mb1")
        a.abs(STA_ABS, 0xD000)
        a.emit(EOR_IMM, 0x02)
        a.abs(STA_ABS, 0xE000)
        a.abs_label(LDA_ABSY, "tbl_mmir")
        a.abs(STA_ABS, 0xF000)
        a.abs_label(LDA_ABSY, "tbl_mctrl")
        a.abs(STA_ABS, 0x2000)
        # Wait a few lines, then toggle banks one more time mid-picture.
        a.imm(LDX_IMM, 25)
        a.abs_label(JSR, "delay_sub")
        a.imm(LDY_ZP, ZP_ROW)
        a.abs_label(LDA_ABSY, "tbl_b0fe")
        a.abs(STA_ABS, 0xB000)
        a.abs_label(LDA_ABSY, "tbl_b1fe")
        a.abs(STA_ABS, 0xD000)

    a.label("nmi_done")
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    upper_16k = a.finish(16384, "nmi", "reset", "irq")
    prg = bytes(16384) + upper_16k

    chr_data = tagged_chr_4k(num_chr_banks, seed=seed)
    if len(chr_data) % 8192 == 0:
        return nes2(prg, chr_data=chr_data, mapper=mapper, prg_ram_shift=7)
    # Odd number of 4 KiB CHR ROM banks via NES 2.0 exponent-multiplier encoding: 2^12 * (2*m + 1).
    mult_map = {1: 0, 3: 1, 5: 2, 7: 3}
    assert num_chr_banks in mult_map, num_chr_banks
    return nes2(prg, chr_data=chr_data, mapper=mapper, prg_ram_shift=7, chr_exp=(12, mult_map[num_chr_banks]))


def build_m141_rom(with_chr_rom, seed=141):
    """Build a synthetic mapper 141 (Sachen 8259A) image with either CHR ROM (64 KiB) or
    8 KiB wired CHR RAM (no CHR ROM). Exercises bank & mirroring registers ($4100/$4101)
    across frames and mid-picture.
    https://www.nesdev.org/wiki/Sachen_8259#Errata
    """
    a = Asm(0x8000)

    # Frame schedule: (ctrl, r0, r1, r2, r3, r4, r7, sx, sy, mid_delay)
    schedule = [
        (0x80, 0, 1, 2, 3, 0, 0, 0, 0, 0),
        (0x90, 4, 5, 6, 7, 1, 2, 24, 13, 180),
        (0xA0, 7, 2, 5, 0, 2, 4, 128, 37, 220),
        (0xB0, 3, 6, 1, 4, 3, 6, 248, 71, 0),
        (0x88, 2, 7, 0, 5, 1, 1, 11, 105, 160),
        (0xA8, 5, 0, 7, 2, 0, 3, 200, 141, 0),
    ]
    n = len(schedule)
    a.data("m_ctrl", [r[0] for r in schedule])
    a.data("m_r0", [r[1] for r in schedule])
    a.data("m_r1", [r[2] for r in schedule])
    a.data("m_r2", [r[3] for r in schedule])
    a.data("m_r3", [r[4] for r in schedule])
    a.data("m_r4", [r[5] for r in schedule])
    a.data("m_r7", [r[6] for r in schedule])
    a.data("m_sx", [r[7] for r in schedule])
    a.data("m_sy", [r[8] for r in schedule])
    a.data("m_mdel", [r[9] for r in schedule])
    a.data("m_oam", _make_latch_oam(1))

    _emit_delay_sub(a, "delay_sub")

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(STA_ZP, ZP_FRAME)
    a.imm(STA_ZP, ZP_TMP)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)
    a.imm(LDA_IMM, 0x0F)
    a.abs(STA_ABS, 0x4015)

    _emit_wait_vblanks(a, 2)

    if not with_chr_rom:
        # Fill 8 KiB wired CHR RAM ($0000-$1FFF) with varied non-zero patterns across all 8 1 KiB pages
        # (unrolled 4x so init completes in ~2 frames).
        a.abs(BIT_ABS, 0x2002)
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2006)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDY_IMM, 8)    # 8 * 256 * 4 = 8192 bytes
        a.imm(LDX_IMM, 0)
        a.imm(LDA_IMM, 0x29)
        a.label("fill_chr")
        for step in (0x3D, 0x17, 0x5B, 0x23):
            a.emit(CLC)
            a.imm(ADC_IMM, step)
            a.abs(STA_ABS, 0x2007)
        a.emit(INX)
        a.br(BNE, "fill_chr")
        a.emit(DEY)
        a.br(BNE, "fill_chr")

    # Fill 2 KiB nametables ($2000-$27FF), unrolled 4x.
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 2)    # 2 * 256 * 4 = 2048 bytes
    a.imm(LDX_IMM, 0)
    a.imm(LDA_IMM, 0x17)
    a.label("fill_nt")
    for step in (0x1D, 0x09, 0x25, 0x13):
        a.emit(CLC)
        a.imm(ADC_IMM, step)
        a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_nt")
    a.emit(DEY)
    a.br(BNE, "fill_nt")

    _emit_palette_init(a)

    # Copy OAM and DMA.
    a.imm(LDX_IMM, 0)
    a.label("m_init_oam")
    a.abs_label(LDA_ABSX, "m_oam")
    a.abs(STA_ABSX, 0x0200)
    a.emit(INX)
    a.br(BNE, "m_init_oam")
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.label("main_loop")
    a.imm(LDX_IMM, 10)
    a.abs_label(JSR, "delay_sub")
    a.abs_label(JMP_ABS, "main_loop")

    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.imm(LDX_ZP, ZP_FRAME)

    # Write Sachen 8259 registers 0..4 and 7 via $4100 (select) / $4101 (data).
    for reg, lbl in ((0, "m_r0"), (1, "m_r1"), (2, "m_r2"), (3, "m_r3"), (4, "m_r4"), (7, "m_r7")):
        a.imm(LDA_IMM, reg)
        a.abs(STA_ABS, 0x4100)
        a.abs_label(LDA_ABSX, lbl)
        a.abs(STA_ABS, 0x4101)

    a.abs(BIT_ABS, 0x2002)
    a.abs_label(LDA_ABSX, "m_sx")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "m_sy")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "m_ctrl")
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.emit(TXA)
    a.imm(STA_ZP, ZP_ROW)
    a.emit(INX)
    a.imm(CPX_IMM, n)
    a.br(BCC, "m_keep")
    a.imm(LDX_IMM, 0)
    a.label("m_keep")
    a.imm(STX_ZP, ZP_FRAME)

    a.imm(LDY_ZP, ZP_ROW)
    a.abs_label(LDA_ABSY, "m_mdel")
    a.br(BEQ, "m_done")
    a.emit(TAX)
    a.abs_label(JSR, "delay_sub")
    # Mid-picture register writes (bank and mirroring changes).
    a.imm(LDY_ZP, ZP_ROW)
    a.imm(LDA_IMM, 0)
    a.abs(STA_ABS, 0x4100)
    a.abs_label(LDA_ABSY, "m_r3")
    a.abs(STA_ABS, 0x4101)
    a.imm(LDA_IMM, 4)
    a.abs(STA_ABS, 0x4100)
    a.abs_label(LDA_ABSY, "m_r1")
    a.abs(STA_ABS, 0x4101)
    a.imm(LDA_IMM, 7)
    a.abs(STA_ABS, 0x4100)
    a.abs_label(LDA_ABSY, "m_r7")
    a.imm(EOR_IMM, 0x02)
    a.abs(STA_ABS, 0x4101)

    a.label("m_done")
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    prg = a.finish(32768, "nmi", "reset", "irq")
    if with_chr_rom:
        chr_data = tagged_chr_4k(16, seed=seed)
        return nes2(prg, chr_data=chr_data, mapper=141)
    return nes2(prg, chr_data=b"", mapper=141, chr_ram_shift=7)


def _sweep_schedule(num_chr_banks, mid_delay_base=90):
    """Build a 16-frame schedule sweeping:
    - BG lower ($0000) and upper ($1000) halves
    - 8x8 lower/upper sprites and 8x16 sprites
    - Vertical ($F000=0) and Horizontal ($F000=1) mirroring
    - Fine-Y rows 0..7 and coarse-X values 0..31 (including sx=0 where here=32,
      sx=8/248 at the nametable seam, and prefetch columns 0..1)
    - Mid-picture bank/mirroring/ctrl writes on alternating frames
    """
    m = max(num_chr_banks, 1)
    ctrls = [
        0x80,  # 8x8: BG $0000, spr $0000
        0x88,  # 8x8: BG $0000, spr $1000
        0x90,  # 8x8: BG $1000, spr $0000
        0x98,  # 8x8: BG $1000, spr $1000
        0xA0,  # 8x16: BG $0000
        0xB0,  # 8x16: BG $1000
        0x81,  # 8x8: BG $0000, NT $2400
        0x92,  # 8x8: BG $1000, NT $2800
    ]
    # Include sx=0 (here=32, second run count=0), sx=8 (here=31), sx=248 (here=1), and varied fine X.
    sxs = [0, 8, 248, 3, 15, 67, 128, 189, 255, 24, 96, 160, 217, 45, 113, 240]
    # Cover every fine-Y row 0..7 explicitly in sy.
    sys_ = [0, 1, 2, 3, 4, 5, 6, 7, 16, 25, 34, 51, 76, 109, 150, 215]
    rows = []
    for k in range(16):
        ctrl = ctrls[k % len(ctrls)]
        b0_fd = (k * 3) % m
        b0_fe = (k * 3 + 1) % m
        b1_fd = (k * 5 + 2) % m
        b1_fe = (k * 5 + 3) % m
        mir = k & 1
        mdel = (mid_delay_base + (k & 3) * 25) if (k & 1) == 1 else 0
        mctrl = ctrls[(k + 2) % len(ctrls)]
        mb0 = (b0_fe + 2) % m
        mb1 = (b1_fe + 3) % m
        mmir = mir ^ 1
        rows.append((ctrl, b0_fd, b0_fe, b1_fd, b1_fe, mir, sxs[k], sys_[k], mdel, mctrl, mb0, mb1, mmir))
    return rows


class LatchTiles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def path(self, name):
        return os.path.join(self.folder, name)

    def run_it(self, name, *options):
        files = [self.path(name + end) for end in (".wav", ".state")]
        done = ratnes("run", self.path("latch.nes"), "--hash-every", "1",
                      "--wav", files[0], "--save-state", files[1], *options)
        self.assertEqual(done.returncode, 0, done.stderr)
        read = []
        for p in files:
            with open(p, "rb") as f:
                read.append(f.read())
        return done.stdout, read[0], read[1]

    def both(self, rom, frames, *options, min_pictures=None):
        with open(self.path("latch.nes"), "wb") as f:
            f.write(rom)
        opts = ("--frames", str(frames), *options)
        blocks = self.run_it("blocks", *opts)
        cycles = self.run_it("cycles", "--coverage", self.path("coverage.txt"), *opts)
        self.assertEqual(blocks[2], cycles[2], "the console")
        self.assertEqual(blocks[1], cycles[1], "the sound")
        self.assertEqual(blocks[0], cycles[0], "the pictures")
        pictures = {part for part in blocks[0].split() if part.startswith(b"sha256=")}
        need = frames // 2 if min_pictures is None else min_pictures
        self.assertGreater(len(pictures), need)

    def test_mmc2_and_mmc4_columns_rows_sprites_and_mid_writes(self):
        for mapper, name in ((9, "mmc2"), (10, "mmc4")):
            with self.subTest(board=name, banks=32, region="ntsc"):
                sched = _sweep_schedule(32, mid_delay_base=80)
                self.both(build_mmc24_rom(mapper, 32, sched, mid_writes=True, seed=mapper), 20)

    def test_mmc2_and_mmc4_chr_bank_sizes(self):
        # Pattern ROM from 1 bank (4 KiB) up to 32 banks (128 KiB), including odd bank counts.
        for mapper, banks in ((9, 1), (9, 2), (9, 3), (9, 8), (10, 1), (10, 5), (10, 16), (10, 32)):
            with self.subTest(mapper=mapper, banks=banks):
                sched = _sweep_schedule(banks, mid_delay_base=85)[:8]
                # High bank indices (> banks) also exercise modulo wrapping in `bank_offset`.
                wrapped = [
                    (r[0], (r[1] + 19) & 31, (r[2] + 27) & 31, (r[3] + 13) & 31, (r[4] + 31) & 31, *r[5:])
                    for r in sched
                ]
                self.both(build_mmc24_rom(mapper, banks, wrapped, mid_writes=True, seed=mapper + banks), 12)

    def test_mmc2_and_mmc4_pal_and_dendy(self):
        for region in ("pal", "dendy"):
            delay_base = 130 if region == "pal" else 80
            for mapper in (9, 10):
                with self.subTest(region=region, mapper=mapper):
                    sched = _sweep_schedule(16, mid_delay_base=delay_base)[:8]
                    self.both(
                        build_mmc24_rom(mapper, 16, sched, mid_writes=True, seed=mapper + 40),
                        12, "--region", region,
                    )

    def test_mapper_141_chr_rom_and_wired_chr_ram(self):
        for region in ("ntsc", "pal", "dendy"):
            for with_rom in (False, True):
                with self.subTest(region=region, chr_rom=with_rom):
                    self.both(build_m141_rom(with_chr_rom=with_rom, seed=141), 12, "--region", region)


if __name__ == "__main__":
    unittest.main()
