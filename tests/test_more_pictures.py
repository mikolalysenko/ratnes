"""Fast-path vs single-cycle equivalence for boards added to `look::covers` and picture line steps
(mappers 141, 77, 48, 64, 158, and 96 as added).

Compares blocks (`quick`) against single cycles (`--coverage`) on every frame's picture hash,
canonical console savestate, audio output, and in-RAM logs.

References:
- https://www.nesdev.org/wiki/Sachen_8259
- https://www.nesdev.org/wiki/Sachen_8259#Errata
- https://www.nesdev.org/wiki/INES_Mapper_141
- https://www.nesdev.org/wiki/INES_Mapper_077
- https://www.nesdev.org/wiki/INES_Mapper_048
- https://www.nesdev.org/wiki/RAMBO-1
- https://www.nesdev.org/wiki/INES_Mapper_158
- https://www.nesdev.org/wiki/INES_Mapper_096
"""
import os
import random
import tempfile
import unittest

from cart_helpers import nes2
from harness import ratnes


def _noise(size, seed):
    return random.Random(seed).getrandbits(8 * size).to_bytes(size, "little")


def _tagged_chr(size, seed):
    """Pattern ROM of `size` bytes where every 1 KiB bank carries distinct non-zero patterns
    (dependent on the bank index) and tile 0 of every 4 KiB bank is solid $FF for reliable
    sprite 0 hits."""
    rng = random.Random(seed)
    banks = size // 1024
    out = bytearray(size)
    base = rng.getrandbits(8 * 1024).to_bytes(1024, "little")
    for bank in range(banks):
        lo = ((bank * 53 + 17) ^ ((bank >> 3) * 29)) & 0xFF
        hi = ((bank * 97 + 11) ^ ((bank >> 5) * 67)) & 0xFF
        off = bank * 1024
        for i in range(1024):
            val = base[(i + bank * 9) & 1023] ^ (lo if (i & 1) == 0 else hi)
            out[off + i] = val | 0x82
        if (bank & 3) == 0:
            for i in range(32):
                out[off + i] = 0xFF
    return bytes(out)


class Asm:
    """Minimal 6502 assembler with labels and data tables."""

    def __init__(self, base=0xE000):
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
        assert len(self.buf) <= size - 6, f"code too large: {len(self.buf)}"
        self.buf.extend(b"\xEA" * (size - 6 - len(self.buf)))
        for name in (nmi_label, reset_label, irq_label):
            addr = self.labels[name]
            self.buf.extend((addr & 0xFF, (addr >> 8) & 0xFF))
        return bytes(self.buf)


# 6502 opcodes.
LDA_IMM, LDX_IMM, LDY_IMM = 0xA9, 0xA2, 0xA0
LDA_ZP, LDX_ZP, LDY_ZP = 0xA5, 0xA6, 0xA4
STA_ZP, STX_ZP, STY_ZP = 0x85, 0x86, 0x84
INC_ZP = 0xE6
LDA_ABS, STA_ABS, BIT_ABS = 0xAD, 0x8D, 0x2C
LDA_ABSX, STA_ABSX = 0xBD, 0x9D
AND_IMM, EOR_IMM, CMP_IMM, ADC_IMM = 0x29, 0x49, 0xC9, 0x69
TAX, TXA, TAY, TYA, TXS = 0xAA, 0x8A, 0xA8, 0x98, 0x9A
INX, DEX, DEY, NOP = 0xE8, 0xCA, 0x88, 0xEA
PHA, PLA, SEI, CLI, CLD, CLC = 0x48, 0x68, 0x78, 0x58, 0xD8, 0x18
JMP_ABS, JSR, RTS, RTI = 0x4C, 0x20, 0x60, 0x40
BPL, BNE, BEQ, BCC = 0x10, 0xD0, 0xF0, 0x90

# PPUCTRL bit helpers (NMI always on = $80).
CTRL_NMI = 0x80
CTRL_SPR_HI = 0x08
CTRL_BG_HI = 0x10
CTRL_TALL = 0x20

# Mixed sprite bands: sprite 0 hit, mixed even/odd tiles (both halves for 8x16), and 9 sprites (overflow).
BAND_SPRITES = [
    (20, 0x00, 0x00, 24),
    (52, 0x02, 0x00, 16), (52, 0x03, 0x01, 32), (52, 0x04, 0x02, 48), (52, 0x05, 0x03, 64),
    (52, 0x06, 0x40, 80), (52, 0x07, 0x81, 96), (52, 0x08, 0xC2, 112),
    (96, 0x10, 0x00, 8), (96, 0x11, 0x01, 24), (96, 0x12, 0x02, 40), (96, 0x13, 0x03, 56),
    (96, 0x14, 0x00, 72), (96, 0x15, 0x01, 88), (96, 0x16, 0x02, 104), (96, 0x17, 0x03, 120),
    (96, 0x18, 0x00, 136),
]


def _extract_ram(state_bytes):
    """Extracts the 2048-byte NES CPU RAM slice from a canonical `RNST` savestate."""
    assert state_bytes[0:4] == b"RNST", f"bad savestate magic: {state_bytes[0:4]!r}"
    assert state_bytes[6:10] == b"CONS", f"expected CONS section, got {state_bytes[6:10]!r}"
    return state_bytes[55 : 55 + 2048]


def _emit_init_ppu(a, fill_chr_ram=False):
    """Emits warm-up, nametable fill (all 4 logical quadrants distinct), palette fill, and OAM setup."""
    for w in ("vbl1", "vbl2"):
        a.label(w)
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, w)

    if fill_chr_ram:
        # Populate 8 KiB CHR RAM ($0000..$1FFF) with varied opaque tile data and solid tile 0.
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2006)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDY_IMM, 0x20)  # 32 pages = 8 KiB
        a.imm(LDX_IMM, 0x00)
        a.label("fill_chrram")
        a.emit(TXA)
        a.imm(EOR_IMM, 0x5A)
        a.emit(CLC)
        a.imm(ADC_IMM, 0x23)
        a.abs(STA_ABS, 0x2007)
        a.emit(INX)
        a.br(BNE, "fill_chrram")
        a.emit(DEY)
        a.br(BNE, "fill_chrram")
        # Solid tile 0 at $0000 and $1000 for sprite 0 hits.
        for hi in (0x00, 0x10):
            a.imm(LDA_IMM, hi)
            a.abs(STA_ABS, 0x2006)
            a.imm(LDA_IMM, 0x00)
            a.abs(STA_ABS, 0x2006)
            a.imm(LDA_IMM, 0xFF)
            a.imm(LDX_IMM, 0x20)
            lbl = f"solid_{hi:02x}"
            a.label(lbl)
            a.abs(STA_ABS, 0x2007)
            a.emit(DEX)
            a.br(BNE, lbl)

    # Fill CIRAM ($2000..$2FFF) with varied tiles and attributes.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x08)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_ciram")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x29)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_ciram")
    a.emit(DEY)
    a.br(BNE, "fill_ciram")

    # Solid tile 0 band at rows 2..4 of NT0 ($2040..$20BF) for sprite 0 hits.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.imm(LDX_IMM, 0x80)
    a.label("fill_hit")
    a.abs(STA_ABS, 0x2007)
    a.emit(DEX)
    a.br(BNE, "fill_hit")

    # Palettes ($3F00..$3F1F).
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    for i in range(32):
        a.imm(LDA_IMM, (i * 5 + 1) & 0x3F)
        a.abs(STA_ABS, 0x2007)

    # OAM shadow buffer at $0200..$02FF.
    a.imm(LDA_IMM, 0xFF)
    a.imm(LDX_IMM, 0x00)
    a.label("clear_oam")
    a.abs(STA_ABSX, 0x0200)
    a.emit(INX)
    a.br(BNE, "clear_oam")
    for idx, (y, tile, attr, x) in enumerate(BAND_SPRITES):
        base = 0x0200 + idx * 4
        for off, val in enumerate((y, tile, attr, x)):
            a.imm(LDA_IMM, val)
            a.abs(STA_ABS, base + off)


def build_m141_rom(schedule, chr_rom_size=262144, seed=141):
    """Builds a synthetic mapper 141 (Sachen 8259A) ROM.
    https://www.nesdev.org/wiki/Sachen_8259

    When `chr_rom_size == 0`, uses 8 KiB CHR RAM (erratum variant with no CHR banks).
    Schedule rows: `(ctrl, r0, r1, r2, r3, r4, r7, mid_r0, mid_r4, mid_r7, sx, sy)`.
    """
    n = len(schedule)
    a = Asm(0x8000)

    def sachen(reg, load_val):
        a.imm(LDA_IMM, reg)
        a.abs(STA_ABS, 0x4100)
        load_val()
        a.abs(STA_ABS, 0x4101)

    a.label("delay_x")
    a.emit(DEX)
    a.br(BNE, "delay_x")
    a.emit(RTS)

    a.label("delay_y_pages")
    a.imm(LDX_IMM, 0x00)
    a.abs_label(JSR, "delay_x")
    a.emit(DEY)
    a.br(BNE, "delay_y_pages")
    a.emit(RTS)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xDF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)
    a.imm(LDA_IMM, 0x00)
    for zp in range(0x10):
        a.imm(STA_ZP, zp)
    # Initialize Sachen regs 0..7 to 0 (vertical mirroring, PRG bank 0).
    for r in range(8):
        sachen(r, lambda: a.imm(LDA_IMM, 0x00))

    _emit_init_ppu(a, fill_chr_ram=(chr_rom_size == 0))

    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_IMM, CTRL_NMI)
    a.abs(STA_ABS, 0x2000)
    a.emit(CLI)

    # Main loop: wait for NMI, optionally perform mid-picture bank & mirroring writes.
    a.label("main_wait")
    a.imm(LDA_ZP, 0x02)
    a.br(BEQ, "main_wait")
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x02)

    a.imm(LDX_ZP, 0x01)
    a.abs_label(LDA_ABSX, "tbl_mid_r7")
    a.imm(CMP_IMM, 0xFF)
    a.br(BEQ, "main_idle")
    # Wait ~10 pages (~59 PAL / ~71 Dendy / ~100 NTSC lines) into the active picture.
    a.imm(LDY_IMM, 0x0A)
    a.abs_label(JSR, "delay_y_pages")
    a.imm(LDX_ZP, 0x01)
    sachen(0, lambda: a.abs_label(LDA_ABSX, "tbl_mid_r0"))
    sachen(1, lambda: (a.abs_label(LDA_ABSX, "tbl_mid_r0"), a.imm(EOR_IMM, 0x03)))
    sachen(2, lambda: (a.abs_label(LDA_ABSX, "tbl_mid_r0"), a.imm(EOR_IMM, 0x05)))
    sachen(3, lambda: (a.abs_label(LDA_ABSX, "tbl_mid_r0"), a.imm(EOR_IMM, 0x06)))
    sachen(4, lambda: a.abs_label(LDA_ABSX, "tbl_mid_r4"))
    sachen(7, lambda: a.abs_label(LDA_ABSX, "tbl_mid_r7"))

    a.label("main_idle")
    a.imm(LDA_ZP, 0x02)
    a.br(BEQ, "main_idle")
    a.abs_label(JMP_ABS, "main_wait")

    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(LDA_ABS, 0x2002)
    a.emit(PHA)
    a.imm(LDX_ZP, 0x00)
    a.emit(TXA)
    a.imm(CMP_IMM, 64)
    a.br(BCC, "save_2002")
    a.emit(PLA)
    a.abs_label(JMP_ABS, "after_2002")
    a.label("save_2002")
    a.emit(PLA)
    a.abs(STA_ABSX, 0x07C0)
    a.label("after_2002")

    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    a.imm(LDY_ZP, 0x00)
    a.imm(INC_ZP, 0x00)
    a.emit(TYA)
    a.label("mod_n")
    a.imm(CMP_IMM, n)
    a.br(BCC, "idx_ok")
    a.emit(CLC)
    a.imm(ADC_IMM, (-n) & 0xFF)
    a.abs_label(JMP_ABS, "mod_n")
    a.label("idx_ok")
    a.emit(TAX)
    a.imm(STX_ZP, 0x01)

    # Program Sachen 8259A CHR banks (regs 0..4) and mirroring/simple mode (reg 7).
    sachen(0, lambda: a.abs_label(LDA_ABSX, "tbl_r0"))
    sachen(1, lambda: a.abs_label(LDA_ABSX, "tbl_r1"))
    sachen(2, lambda: a.abs_label(LDA_ABSX, "tbl_r2"))
    sachen(3, lambda: a.abs_label(LDA_ABSX, "tbl_r3"))
    sachen(4, lambda: a.abs_label(LDA_ABSX, "tbl_r4"))
    sachen(7, lambda: a.abs_label(LDA_ABSX, "tbl_r7"))

    a.abs_label(LDA_ABSX, "tbl_ctrl")
    a.abs(STA_ABS, 0x2000)
    a.abs(BIT_ABS, 0x2002)
    a.abs_label(LDA_ABSX, "tbl_sx")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_sy")
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.imm(LDA_IMM, 0x01)
    a.imm(STA_ZP, 0x02)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    names = ("ctrl", "r0", "r1", "r2", "r3", "r4", "r7", "mid_r0", "mid_r4", "mid_r7", "sx", "sy")
    for idx, name in enumerate(names):
        a.data(f"tbl_{name}", [row[idx] for row in schedule])

    # 32 KiB PRG ROM (single bank, mapped at $8000-$FFFF).
    prg = a.finish(32768, "nmi", "reset", "irq")
    if chr_rom_size > 0:
        chr_data = _tagged_chr(chr_rom_size, seed + 10)
        return nes2(prg, chr_data, mapper=141, submapper=0)
    # CHR RAM variant (8 KiB CHR RAM, shift 7 => 64 << 7 = 8192).
    return nes2(prg, b"", mapper=141, submapper=0, chr_ram_shift=7)


def build_m77_rom(schedule, four_screen=True, seed=77):
    """Builds a synthetic mapper 77 (Irem LROG017) ROM.
    https://www.nesdev.org/wiki/INES_Mapper_077

    - 64 KiB PRG ROM (2 x 32 KiB banks with bus-conflict identity table).
    - 32 KiB CHR ROM (16 x 2 KiB banks at $0000-$07FF via bits 7..4 of latch).
    - 8 KiB CHR RAM beside ROM (mapped at $0800-$1FFF).
    - Four-screen nametables (`cart.vram`, 4 KiB) when `four_screen=True`.
    Schedule rows: `(ctrl, latch, mid_latch, sx, sy)` (`mid_latch = 0xFF` skips mid-picture write).
    """
    n = len(schedule)
    a = Asm(0x8000)

    a.label("delay_x")
    a.emit(DEX)
    a.br(BNE, "delay_x")
    a.emit(RTS)

    a.label("delay_y_pages")
    a.imm(LDX_IMM, 0x00)
    a.abs_label(JSR, "delay_x")
    a.emit(DEY)
    a.br(BNE, "delay_y_pages")
    a.emit(RTS)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xDF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)
    a.imm(LDA_IMM, 0x00)
    for zp in range(0x10):
        a.imm(STA_ZP, zp)
    # Latch bank 0 (bus-conflict safe via tbl_bus[0] == 0).
    a.imm(LDX_IMM, 0x00)
    a.emit(TXA)
    a.abs_label(STA_ABSX, "tbl_bus")

    for w in ("vbl1", "vbl2"):
        a.label(w)
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, w)

    # Populate 6 KiB CHR RAM at $0800-$1FFF (24 pages) with varied opaque tiles.
    a.imm(LDA_IMM, 0x08)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x18)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_m77_chrram")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x6B)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x19)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_m77_chrram")
    a.emit(DEY)
    a.br(BNE, "fill_m77_chrram")
    # Solid tile at $1000..$101F (tile 0 of upper pattern table) for sprite 0 hits.
    a.imm(LDA_IMM, 0x10)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0xFF)
    a.imm(LDX_IMM, 0x20)
    a.label("solid_m77_hi")
    a.abs(STA_ABS, 0x2007)
    a.emit(DEX)
    a.br(BNE, "solid_m77_hi")

    # Fill all 4 nametables ($2000..$2FFF, 16 pages) with distinct tiles spanning BOTH
    # CHR ROM ($00..$7F) and CHR RAM ($80..$FF) when BG is in $0000!
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x10)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_m77_nt")
    a.emit(TYA)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x31)
    a.imm(EOR_IMM, 0xA5)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x07)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_m77_nt")
    a.emit(DEY)
    a.br(BNE, "fill_m77_nt")

    # Put alternating CHR-ROM ($00..$7F) and CHR-RAM ($80..$FF) tiles in NT0..NT3 top rows,
    # with solid tile 0 at $2040..$20BF for sprite 0 hits.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.imm(LDX_IMM, 0x80)
    a.label("fill_m77_hit")
    a.abs(STA_ABS, 0x2007)
    a.emit(DEX)
    a.br(BNE, "fill_m77_hit")

    # Fill NT0 rows 8..11 with sequential tile IDs 0x00..0xFF (hits both $0000-$07FF ROM and $0800-$0FFF RAM).
    a.imm(LDA_IMM, 0x21)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_m77_mix")
    a.emit(TXA)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_m77_mix")

    # Palettes ($3F00..$3F1F).
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    for i in range(32):
        a.imm(LDA_IMM, (i * 5 + 2) & 0x3F)
        a.abs(STA_ABS, 0x2007)

    # OAM shadow buffer: mix low tiles ($00..$7F -> CHR ROM in $0000) and high tiles ($80..$FF -> CHR RAM!).
    a.imm(LDA_IMM, 0xFF)
    a.imm(LDX_IMM, 0x00)
    a.label("clear_m77_oam")
    a.abs(STA_ABSX, 0x0200)
    a.emit(INX)
    a.br(BNE, "clear_m77_oam")
    m77_sprites = [
        (20, 0x00, 0x00, 24),
        (48, 0x02, 0x00, 16), (48, 0x03, 0x01, 32), (48, 0x82, 0x02, 48), (48, 0x83, 0x03, 64),
        (48, 0x90, 0x40, 80), (48, 0x91, 0x81, 96), (48, 0xA4, 0xC2, 112),
        (96, 0x10, 0x00, 8), (96, 0x11, 0x01, 24), (96, 0x80, 0x02, 40), (96, 0x81, 0x03, 56),
        (96, 0xB0, 0x00, 72), (96, 0xB1, 0x01, 88), (96, 0xC0, 0x02, 104), (96, 0xC1, 0x03, 120),
        (96, 0xD0, 0x00, 136),
    ]
    for idx, (y, tile, attr, x) in enumerate(m77_sprites):
        base = 0x0200 + idx * 4
        for off, val in enumerate((y, tile, attr, x)):
            a.imm(LDA_IMM, val)
            a.abs(STA_ABS, base + off)

    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_IMM, CTRL_NMI)
    a.abs(STA_ABS, 0x2000)
    a.emit(CLI)

    # Main loop: optional mid-picture latch write (bus-conflict safe).
    a.label("main_wait")
    a.imm(LDA_ZP, 0x02)
    a.br(BEQ, "main_wait")
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x02)

    a.imm(LDX_ZP, 0x01)
    a.abs_label(LDA_ABSX, "tbl_mid_latch")
    a.imm(CMP_IMM, 0xFF)
    a.br(BEQ, "main_idle")
    a.imm(LDY_IMM, 0x0A)
    a.abs_label(JSR, "delay_y_pages")
    a.imm(LDX_ZP, 0x01)
    a.abs_label(LDA_ABSX, "tbl_mid_latch")
    a.emit(TAX)
    a.abs_label(STA_ABSX, "tbl_bus")

    a.label("main_idle")
    a.imm(LDA_ZP, 0x02)
    a.br(BEQ, "main_idle")
    a.abs_label(JMP_ABS, "main_wait")

    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(LDA_ABS, 0x2002)
    a.emit(PHA)
    a.imm(LDX_ZP, 0x00)
    a.emit(TXA)
    a.imm(CMP_IMM, 64)
    a.br(BCC, "save_2002")
    a.emit(PLA)
    a.abs_label(JMP_ABS, "after_2002")
    a.label("save_2002")
    a.emit(PLA)
    a.abs(STA_ABSX, 0x07C0)
    a.label("after_2002")

    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    a.imm(LDY_ZP, 0x00)
    a.imm(INC_ZP, 0x00)
    a.emit(TYA)
    a.label("mod_n")
    a.imm(CMP_IMM, n)
    a.br(BCC, "idx_ok")
    a.emit(CLC)
    a.imm(ADC_IMM, (-n) & 0xFF)
    a.abs_label(JMP_ABS, "mod_n")
    a.label("idx_ok")
    a.emit(TAY)
    a.imm(STY_ZP, 0x01)

    # Also tweak one byte in CHR RAM ($0800 + frame) during VBlank to exercise live CHR RAM updates.
    a.imm(LDA_IMM, 0x08)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(EOR_IMM, 0xC3)
    a.abs(STA_ABS, 0x2007)

    # Write M77 latch (bus-conflict safe via tbl_bus[val] == val).
    a.emit(TYA, TAX)
    a.abs_label(LDA_ABSX, "tbl_latch")
    a.emit(TAX)
    a.abs_label(STA_ABSX, "tbl_bus")

    a.emit(TYA, TAX)
    a.abs_label(LDA_ABSX, "tbl_ctrl")
    a.abs(STA_ABS, 0x2000)
    a.abs(BIT_ABS, 0x2002)
    a.abs_label(LDA_ABSX, "tbl_sx")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_sy")
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.imm(LDA_IMM, 0x01)
    a.imm(STA_ZP, 0x02)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    for idx, name in enumerate(("ctrl", "latch", "mid_latch", "sx", "sy")):
        a.data(f"tbl_{name}", [row[idx] for row in schedule])
    a.data("tbl_bus", list(range(256)))

    bank = a.finish(32768, "nmi", "reset", "irq")
    # 64 KiB PRG (two identical 32 KiB code banks so latch bit 0 PRG switches stay safe).
    prg = bank + bank
    # 32 KiB CHR ROM = 16 x 2 KiB banks with distinct patterns; solid tile 0 in every 2 KiB bank.
    chr_buf = bytearray(_tagged_chr(32768, seed + 20))
    for bk in range(16):
        for i in range(32):
            chr_buf[bk * 2048 + i] = 0xFF
    return nes2(prg, bytes(chr_buf), mapper=77, submapper=0, four_screen=four_screen)


def build_m48_rom(schedule, seed=48):
    """Builds a synthetic mapper 48 (Taito TC0690) ROM exercising CHR banks ($8002/$8003 2 KiB,
    $A000-$A003 1 KiB), mirroring ($E000 bit 6), and the A12-falling IRQ counter ($C000-$C003)
    with interrupts on, off, and unanswered, mid-picture bank/mirroring writes, 8x8 and 8x16
    sprites from both halves, and sprite 0 hit polling.
    https://www.nesdev.org/wiki/INES_Mapper_048

    Schedule rows:
    `(ctrl, b0, b1, b2, b3, b4, b5, mir, latch, irq_cfg, mid_b0, mid_b2, mid_mir, sx, sy)`.
    """
    n = len(schedule)
    a = Asm(0xC000)

    a.label("delay_x")
    a.emit(DEX)
    a.br(BNE, "delay_x")
    a.emit(RTS)

    a.label("delay_y_pages")
    a.imm(LDX_IMM, 0x00)
    a.abs_label(JSR, "delay_x")
    a.emit(DEY)
    a.br(BNE, "delay_y_pages")
    a.emit(RTS)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.abs(STA_ABS, 0x4010)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    # Clear ZP $00..$0F and disable/ack TC0690 IRQ.
    a.imm(LDA_IMM, 0x00)
    for zp in range(0x10):
        a.imm(STA_ZP, zp)
    a.abs(STA_ABS, 0xC003)
    a.abs(STA_ABS, 0xC000)
    a.abs(STA_ABS, 0xC001)
    a.abs(STA_ABS, 0xE000)
    a.abs(STA_ABS, 0x8000)
    a.imm(LDA_IMM, 0x01)
    a.abs(STA_ABS, 0x8001)

    _emit_init_ppu(a, fill_chr_ram=False)

    # Enable rendering + NMI.
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, CTRL_NMI | CTRL_SPR_HI)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.label("main_loop")
    a.imm(LDA_ZP, 0x01)
    a.br(BEQ, "main_loop")
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x01)

    # Poll $2002 briefly for sprite 0 hit (wait for hit or timeout) so status caching runs too.
    a.imm(LDY_IMM, 0x06)
    a.label("poll_outer")
    a.imm(LDX_IMM, 0x40)
    a.label("poll_inner")
    a.abs(LDA_ABS, 0x2002)
    a.imm(AND_IMM, 0x40)
    a.br(BNE, "poll_done")
    a.emit(DEX)
    a.br(BNE, "poll_inner")
    a.emit(DEY)
    a.br(BNE, "poll_outer")
    a.label("poll_done")
    a.imm(LDX_ZP, 0x00)
    a.imm(CMP_IMM, 0x00)  # keep A = status & $40
    a.abs(STA_ABSX, 0x07C0)

    # Mid-picture delay into visible lines, then perform optional mid-picture actions.
    a.imm(LDY_IMM, 0x04)
    a.abs_label(JSR, "delay_y_pages")

    # Bit 4 of irq_cfg ($04): answer any unanswered IRQ (CLI) and switch CHR/mirroring mid-frame.
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x10)
    a.br(BEQ, "no_mid_cli")
    a.emit(CLI)
    a.imm(LDA_ZP, 0x06)
    a.abs(STA_ABS, 0x8002)
    a.imm(LDA_ZP, 0x07)
    a.abs(STA_ABS, 0xA000)
    a.imm(LDA_ZP, 0x08)
    a.abs(STA_ABS, 0xE000)
    a.label("no_mid_cli")

    # Bit 5 of irq_cfg ($04): enable IRQ ($C002) + CLI mid-frame to catch pending IRQ raised while off.
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x20)
    a.br(BEQ, "no_mid_en")
    a.abs(STA_ABS, 0xC002)
    a.emit(CLI)
    a.label("no_mid_en")

    # Bit 6 of irq_cfg ($04): brief PPUMASK off -> on mid-picture.
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x40)
    a.br(BEQ, "no_mid_off")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDX_IMM, 0x30)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.label("no_mid_off")

    a.abs_label(JMP_ABS, "main_loop")

    # NMI handler: OAM DMA, program next schedule entry's CHR banks, mirroring, IRQ counter, scroll.
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2003)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    a.imm(INC_ZP, 0x00)
    a.imm(LDX_ZP, 0x00)
    a.imm(LDA_ZP, 0x05)
    a.abs(STA_ABSX, 0x0780)
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x05)

    a.imm(LDX_ZP, 0x02)
    # CHR banks: $8002/$8003 (2 KiB) and $A000-$A003 (1 KiB).
    for tbl, reg in (
        ("tbl_b0", 0x8002), ("tbl_b1", 0x8003),
        ("tbl_b2", 0xA000), ("tbl_b3", 0xA001),
        ("tbl_b4", 0xA002), ("tbl_b5", 0xA003),
        ("tbl_mir", 0xE000),
    ):
        a.abs_label(LDA_ABSX, tbl)
        a.abs(STA_ABS, reg)

    # Save mid-picture parameters in ZP.
    a.abs_label(LDA_ABSX, "tbl_mid_b0")
    a.imm(STA_ZP, 0x06)
    a.abs_label(LDA_ABSX, "tbl_mid_b2")
    a.imm(STA_ZP, 0x07)
    a.abs_label(LDA_ABSX, "tbl_mid_mir")
    a.imm(STA_ZP, 0x08)
    a.abs_label(LDA_ABSX, "tbl_cfg")
    a.imm(STA_ZP, 0x04)

    # Program IRQ latch ($C000), optional reload ($C001), and enable/disable ($C002/$C003).
    a.abs_label(LDA_ABSX, "tbl_latch")
    a.abs(STA_ABS, 0xC000)
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x04)
    a.br(BEQ, "skip_reload")
    a.abs(STA_ABS, 0xC001)
    a.label("skip_reload")

    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x01)
    a.br(BEQ, "irq_off")
    a.abs(STA_ABS, 0xC002)
    a.br(BNE, "irq_en_done")
    a.label("irq_off")
    a.abs(STA_ABS, 0xC003)
    a.label("irq_en_done")

    # Scroll, PPUCTRL, PPUMASK.
    a.abs(BIT_ABS, 0x2002)
    a.abs_label(LDA_ABSX, "tbl_sx")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_sy")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_ctrl")
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Advance schedule index modulo n.
    a.emit(INX)
    a.emit(TXA)
    a.imm(CMP_IMM, n)
    a.br(BCC, "idx_ok")
    a.imm(LDA_IMM, 0x00)
    a.label("idx_ok")
    a.imm(STA_ZP, 0x02)

    # Set I flag on the saved status byte on stack according to irq_cfg bit 1 (CLI vs SEI on RTI).
    # Stack: [SP+1]=Y, [SP+2]=X, [SP+3]=A, [SP+4]=P. Use PLA/PHA? Simpler: main_loop uses RTI's P,
    # so adjust P via TSX; LDA $0104,X; AND #$FB / ORA #$04; STA $0104,X.
    a.emit(0xBA)  # TSX
    a.abs(LDA_ABSX, 0x0104)
    a.imm(AND_IMM, 0xFB)  # clear I
    a.imm(LDY_ZP, 0x04)
    a.emit(TYA)
    a.imm(AND_IMM, 0x02)
    a.br(BNE, "want_cli")
    a.abs(LDA_ABSX, 0x0104)
    a.imm(0x09, 0x04)  # ORA #$04 (set I -> SEI)
    a.br(BNE, "store_p")
    a.label("want_cli")
    a.abs(LDA_ABSX, 0x0104)
    a.imm(AND_IMM, 0xFB)  # clear I -> CLI
    a.label("store_p")
    a.abs(STA_ABSX, 0x0104)

    a.imm(LDA_IMM, 0x01)
    a.imm(STA_ZP, 0x01)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # IRQ handler: log count, switch CHR/mirroring/scroll mid-picture, re-arm once or disable.
    a.label("irq")
    a.emit(PHA, TXA, PHA)
    a.imm(INC_ZP, 0x03)
    a.imm(INC_ZP, 0x05)
    # Switch CHR banks & mirroring mid-picture inside the IRQ!
    a.imm(LDA_ZP, 0x06)
    a.abs(STA_ABS, 0x8002)
    a.imm(LDA_ZP, 0x07)
    a.abs(STA_ABS, 0xA000)
    a.imm(LDA_ZP, 0x08)
    a.abs(STA_ABS, 0xE000)
    # Re-arm once on first IRQ if irq_cfg bit 3 is set; otherwise ack & disable.
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x08)
    a.br(BEQ, "irq_stop")
    a.imm(LDA_ZP, 0x05)
    a.imm(CMP_IMM, 0x02)
    a.br(BCC, "irq_rearm")
    a.label("irq_stop")
    a.abs(STA_ABS, 0xC003)
    a.abs(STA_ABS, 0xC001)
    a.abs_label(JMP_ABS, "irq_done")
    a.label("irq_rearm")
    a.imm(LDA_IMM, 0xF8)  # 8 more falls
    a.abs(STA_ABS, 0xC000)
    a.abs(STA_ABS, 0xC001)
    a.abs(STA_ABS, 0xC002)
    a.label("irq_done")
    a.emit(PLA, TAX, PLA, RTI)

    cols = [
        "tbl_ctrl", "tbl_b0", "tbl_b1", "tbl_b2", "tbl_b3", "tbl_b4", "tbl_b5",
        "tbl_mir", "tbl_latch", "tbl_cfg", "tbl_mid_b0", "tbl_mid_b2", "tbl_mid_mir",
        "tbl_sx", "tbl_sy",
    ]
    for ci, name in enumerate(cols):
        a.data(name, [row[ci] for row in schedule])

    code = a.finish(16384, "nmi", "reset", "irq")
    # 32 KiB PRG: first 16 KiB data banks, last 16 KiB fixed at $C000-$FFFF.
    prg = _noise(16384, seed) + code
    # 128 KiB CHR ROM = 128 distinct 1 KiB banks; solid tile 0 in every 1 KiB bank for sprite 0 hits.
    chr_buf = bytearray(_tagged_chr(131072, seed + 40))
    for bk in range(128):
        for i in range(32):
            chr_buf[bk * 1024 + i] = 0xFF
    return nes2(prg, bytes(chr_buf), mapper=48, submapper=0)


def build_rambo_picture_rom(mapper, schedule, seed=64):
    """Builds a synthetic Tengen RAMBO-1 (mapper 64) or mapper 158 ROM exercising all four
    (K, C) CHR layouts ($8000 bits 5 & 7), 1 KiB / 2 KiB CHR banks ($8001 regs 0..5, 8, 9),
    mirroring ($A000 on 64; CHR A17 -> CIRAM A10 on 158), both IRQ clock modes (PPU-A12 and
    CPU-cycle via $C001 bit 0), latch 0 / small / large, IRQ on/off/unanswered/rearm/mode-flip,
    mid-picture bank & mirroring & PPUMASK writes, 8x8 & 8x16 sprites, and sprite 0 hits.
    https://www.nesdev.org/wiki/RAMBO-1
    https://www.nesdev.org/wiki/INES_Mapper_158

    Schedule rows:
    `(ctrl, sel_flags, b0, b1, b2, b3, b4, b5, b8, b9, mir, latch, irq_cfg, mid_b0, mid_b2, mid_mir, sx, sy)`.
    """
    n = len(schedule)
    a = Asm(0xE000)

    a.label("delay_x")
    a.emit(DEX)
    a.br(BNE, "delay_x")
    a.emit(RTS)

    a.label("delay_y_pages")
    a.imm(LDX_IMM, 0x00)
    a.abs_label(JSR, "delay_x")
    a.emit(DEY)
    a.br(BNE, "delay_y_pages")
    a.emit(RTS)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.abs(STA_ABS, 0x4010)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    # Clear ZP $00..$0F, disable/ack power-on RAMBO-1 IRQ, and initialize PRG/CHR banks.
    a.imm(LDA_IMM, 0x00)
    for zp in range(0x10):
        a.imm(STA_ZP, zp)
    a.abs(STA_ABS, 0xE000)
    a.abs(STA_ABS, 0xA000)
    for reg, val in (
        (6, 0), (7, 1), (15, 2),
        (0, 0x00), (1, 0x82), (2, 0x04), (3, 0x85), (4, 0x06), (5, 0x87), (8, 0x01), (9, 0x83),
    ):
        a.imm(LDA_IMM, reg)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_IMM, val)
        a.abs(STA_ABS, 0x8001)

    _emit_init_ppu(a, fill_chr_ram=False)

    # Enable rendering + NMI.
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, CTRL_NMI | CTRL_SPR_HI)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.label("main_loop")
    a.imm(LDA_ZP, 0x01)
    a.br(BEQ, "main_loop")
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x01)

    # Poll $2002 briefly for sprite 0 hit (exercises status unhit cache on RAMBO-1 too).
    a.imm(LDY_IMM, 0x06)
    a.label("poll_outer")
    a.imm(LDX_IMM, 0x40)
    a.label("poll_inner")
    a.abs(LDA_ABS, 0x2002)
    a.imm(AND_IMM, 0x40)
    a.br(BNE, "poll_done")
    a.emit(DEX)
    a.br(BNE, "poll_inner")
    a.emit(DEY)
    a.br(BNE, "poll_outer")
    a.label("poll_done")
    a.imm(LDX_ZP, 0x00)
    a.abs(STA_ABSX, 0x07C0)

    # Delay into the visible picture, then perform optional mid-picture actions.
    a.imm(LDY_IMM, 0x04)
    a.abs_label(JSR, "delay_y_pages")

    # Bit 4 of irq_cfg ($04): answer any unanswered IRQ (CLI) and switch CHR/mirroring mid-frame.
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x10)
    a.br(BEQ, "no_mid_cli")
    a.emit(CLI)
    a.imm(LDA_ZP, 0x09)
    a.abs(STA_ABS, 0x8000)  # sel_flags | 0 -> R0
    a.imm(LDA_ZP, 0x06)
    a.abs(STA_ABS, 0x8001)
    a.imm(LDA_ZP, 0x09)
    a.imm(0x09, 0x02)       # ORA #2 -> R2
    a.abs(STA_ABS, 0x8000)
    a.imm(LDA_ZP, 0x07)
    a.abs(STA_ABS, 0x8001)
    a.imm(LDA_ZP, 0x08)
    a.abs(STA_ABS, 0xA000)
    a.label("no_mid_cli")

    # Bit 5 of irq_cfg ($04): enable IRQ ($E001) + CLI mid-frame.
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x20)
    a.br(BEQ, "no_mid_en")
    a.abs(STA_ABS, 0xE001)
    a.emit(CLI)
    a.label("no_mid_en")

    # Bit 6 of irq_cfg ($04): brief PPUMASK off -> on mid-picture.
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x40)
    a.br(BEQ, "no_mid_off")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDX_IMM, 0x30)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.label("no_mid_off")

    a.abs_label(JMP_ABS, "main_loop")

    # NMI handler: OAM DMA, program next schedule entry's CHR banks, mirroring, IRQ counter, scroll.
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2003)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    a.imm(INC_ZP, 0x00)
    a.imm(LDX_ZP, 0x00)
    a.imm(LDA_ZP, 0x05)
    a.abs(STA_ABSX, 0x0780)
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x05)

    a.imm(LDX_ZP, 0x02)
    a.abs_label(LDA_ABSX, "tbl_sel")
    a.imm(STA_ZP, 0x09)
    for tbl, reg in (
        ("tbl_b0", 0), ("tbl_b1", 1), ("tbl_b2", 2), ("tbl_b3", 3),
        ("tbl_b4", 4), ("tbl_b5", 5), ("tbl_b8", 8), ("tbl_b9", 9),
    ):
        a.imm(LDA_ZP, 0x09)
        if reg != 0:
            a.imm(0x09, reg)  # ORA #reg
        a.abs(STA_ABS, 0x8000)
        a.abs_label(LDA_ABSX, tbl)
        a.abs(STA_ABS, 0x8001)
    a.abs_label(LDA_ABSX, "tbl_mir")
    a.abs(STA_ABS, 0xA000)

    # Save mid-picture parameters in ZP.
    a.abs_label(LDA_ABSX, "tbl_mid_b0")
    a.imm(STA_ZP, 0x06)
    a.abs_label(LDA_ABSX, "tbl_mid_b2")
    a.imm(STA_ZP, 0x07)
    a.abs_label(LDA_ABSX, "tbl_mid_mir")
    a.imm(STA_ZP, 0x08)
    a.abs_label(LDA_ABSX, "tbl_cfg")
    a.imm(STA_ZP, 0x04)

    # Program IRQ latch ($C000), optional reload/mode ($C001), and enable/disable ($E001/$E000).
    a.abs_label(LDA_ABSX, "tbl_latch")
    a.abs(STA_ABS, 0xC000)
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x04)
    a.br(BEQ, "skip_reload")
    a.imm(LDA_ZP, 0x04)
    a.emit(0x0A)       # ASL A (bit 7 -> carry)
    a.imm(LDA_IMM, 0x00)
    a.imm(ADC_IMM, 0x00)
    a.abs(STA_ABS, 0xC001)
    a.label("skip_reload")

    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x01)
    a.br(BEQ, "irq_off")
    a.abs(STA_ABS, 0xE001)
    a.br(BNE, "irq_en_done")
    a.label("irq_off")
    a.abs(STA_ABS, 0xE000)
    a.label("irq_en_done")

    # Scroll, PPUCTRL, PPUMASK.
    a.abs(BIT_ABS, 0x2002)
    a.abs_label(LDA_ABSX, "tbl_sx")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_sy")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_ctrl")
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Advance schedule index modulo n.
    a.emit(INX)
    a.emit(TXA)
    a.imm(CMP_IMM, n)
    a.br(BCC, "idx_ok")
    a.imm(LDA_IMM, 0x00)
    a.label("idx_ok")
    a.imm(STA_ZP, 0x02)

    # Set I flag on saved status byte on stack according to irq_cfg bit 1 (CLI vs SEI on RTI).
    a.emit(0xBA)  # TSX
    a.imm(LDY_ZP, 0x04)
    a.emit(TYA)
    a.imm(AND_IMM, 0x02)
    a.br(BNE, "want_cli")
    a.abs(LDA_ABSX, 0x0104)
    a.imm(0x09, 0x04)  # ORA #$04 (SEI)
    a.br(BNE, "store_p")
    a.label("want_cli")
    a.abs(LDA_ABSX, 0x0104)
    a.imm(AND_IMM, 0xFB)  # clear I (CLI)
    a.label("store_p")
    a.abs(STA_ABSX, 0x0104)

    a.imm(LDA_IMM, 0x01)
    a.imm(STA_ZP, 0x01)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # IRQ handler: ack, log count, switch CHR/mirroring mid-picture, optionally re-arm with mode flip.
    a.label("irq")
    a.emit(PHA, TXA, PHA)
    a.abs(STA_ABS, 0xE000)  # acknowledge & disable
    a.imm(INC_ZP, 0x03)
    a.imm(INC_ZP, 0x05)
    # Switch CHR banks & mirroring mid-picture inside IRQ.
    a.imm(LDA_ZP, 0x09)
    a.abs(STA_ABS, 0x8000)
    a.imm(LDA_ZP, 0x06)
    a.abs(STA_ABS, 0x8001)
    a.imm(LDA_ZP, 0x09)
    a.imm(0x09, 0x02)
    a.abs(STA_ABS, 0x8000)
    a.imm(LDA_ZP, 0x07)
    a.abs(STA_ABS, 0x8001)
    a.imm(LDA_ZP, 0x08)
    a.abs(STA_ABS, 0xA000)
    # Re-arm once if irq_cfg bit 3 is set and per-frame IRQ count < 2.
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x08)
    a.br(BEQ, "irq_done")
    a.imm(LDA_ZP, 0x05)
    a.imm(CMP_IMM, 0x02)
    a.br(BCC, "irq_rearm")
    a.abs_label(JMP_ABS, "irq_done")
    a.label("irq_rearm")
    a.imm(LDA_IMM, 0x08)
    a.abs(STA_ABS, 0xC000)
    # Flip clock mode bit on rearm (exercises A12 -> cycle and cycle -> A12 mid-frame transitions!).
    a.imm(LDA_ZP, 0x04)
    a.emit(0x0A)
    a.imm(LDA_IMM, 0x00)
    a.imm(ADC_IMM, 0x00)
    a.imm(EOR_IMM, 0x01)
    a.abs(STA_ABS, 0xC001)
    a.abs(STA_ABS, 0xE001)
    a.label("irq_done")
    a.emit(PLA, TAX, PLA, RTI)

    cols = [
        "tbl_ctrl", "tbl_sel", "tbl_b0", "tbl_b1", "tbl_b2", "tbl_b3", "tbl_b4", "tbl_b5",
        "tbl_b8", "tbl_b9", "tbl_mir", "tbl_latch", "tbl_cfg",
        "tbl_mid_b0", "tbl_mid_b2", "tbl_mid_mir", "tbl_sx", "tbl_sy",
    ]
    for ci, name in enumerate(cols):
        a.data(name, [row[ci] for row in schedule])

    code = a.finish(8192, "nmi", "reset", "irq")
    # 32 KiB PRG: 3 data banks (0..2) + fixed last 8 KiB bank ($1F mod 4 = 3) at $E000-$FFFF.
    prg = _noise(24576, seed) + code
    # 128 KiB CHR ROM = 128 distinct 1 KiB banks; solid tile 0 in every 1 KiB bank for sprite 0 hits.
    chr_buf = bytearray(_tagged_chr(131072, seed + 60))
    for bk in range(128):
        for i in range(32):
            chr_buf[bk * 1024 + i] = 0xFF
    return nes2(prg, bytes(chr_buf), mapper=mapper, submapper=0)


def build_m96_rom(schedule, use_chr_rom=False, four_screen=False, mirroring=0, seed=96):
    """Builds a synthetic Oeka Kids (mapper 96) ROM with distinct patterns across all 8 4 KiB
    CHR banks (outer 0/1 x quarters 0..3), distinct tiles in all four nametable quarters,
    arbitrary vertical/horizontal scroll including quarter boundaries and attribute rows
    (coarse_y = 30..31 via $2006), mid-picture outer-bank switches ($8000 bit 2, with bus
    conflicts), mid-picture PPUMASK toggles, 8x8 and 8x16 sprites from both halves, and sprite 0
    hits.
    https://www.nesdev.org/wiki/INES_Mapper_096

    Schedule rows: `(ctrl, outer, mid_outer, flags, sx, sy, vhi, vlo)`.
    `flags` bits: 0x01=mid-frame outer write, 0x02=mid-frame PPUMASK off->on,
                  0x04=use $2006/$2005/$2005/$2006 (vhi/vlo) to set coarse_y >= 30,
                  0x08=brief $2002 poll (exercises short blocks / single-line m96).
    """
    n = len(schedule)
    a = Asm(0x8000)

    a.label("delay_x")
    a.emit(DEX)
    a.br(BNE, "delay_x")
    a.emit(RTS)

    a.label("delay_y_pages")
    a.imm(LDX_IMM, 0x00)
    a.abs_label(JSR, "delay_x")
    a.emit(DEY)
    a.br(BNE, "delay_y_pages")
    a.emit(RTS)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.abs(STA_ABS, 0x4010)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    for zp in range(0x10):
        a.imm(LDA_IMM, 0x00)
        a.imm(STA_ZP, zp)

    for w in ("vbl1", "vbl2"):
        a.label(w)
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, w)

    if not use_chr_rom:
        # Fill all 8 4 KiB banks of 32 KiB CHR RAM with distinct per-bank tile patterns.
        # For each outer (0, 4) and inner quarter q (0..3):
        #   - write outer to identity table ($8000 bus conflict -> outer)
        #   - set PPUADDR to $2000 + q*0x100 to latch aux = 4 + q
        #   - set PPUADDR to $0000 so aux = q maps 4 KiB bank (outer | q) at $0000..$0FFF
        #   - write 4 KiB tagged by (outer | q), with solid tile 0 ($FF) for sprite 0 hits.
        for bank in range(8):
            outer = bank & 4
            q = bank & 3
            a.imm(LDX_IMM, outer)
            a.imm(LDA_IMM, outer)
            a.abs_label(STA_ABSX, "bus_id")
            a.abs(BIT_ABS, 0x2002)
            a.imm(LDA_IMM, 0x20 + q)
            a.abs(STA_ABS, 0x2006)
            a.imm(LDA_IMM, 0x00)
            a.abs(STA_ABS, 0x2006)
            a.imm(LDA_IMM, 0x00)
            a.abs(STA_ABS, 0x2006)
            a.abs(STA_ABS, 0x2006)
            # Fill 4096 bytes for this 4 KiB bank (8x unrolled: ~5.5 NTSC frames for all 32 KiB).
            a.imm(LDY_IMM, 0x02)
            a.imm(LDX_IMM, 0x00)
            lbl = f"fill_b{bank}"
            a.label(lbl)
            a.emit(TXA)
            a.imm(EOR_IMM, (bank * 37 + 0x5A) & 0xFF)
            for k in range(8):
                a.imm(EOR_IMM, ((bank * 13 + k * 29 + 0x17) & 0xFF) if k else 0)
                a.imm(0x09, 0x82)  # ORA #$82 so tiles stay visibly non-blank
                a.abs(STA_ABS, 0x2007)
            a.emit(INX)
            a.br(BNE, lbl)
            a.emit(DEY)
            a.br(BNE, lbl)
            # Solid tile 0 ($FF) at $0000..$001F of this bank for reliable sprite 0 hits.
            a.imm(LDA_IMM, 0x00)
            a.abs(STA_ABS, 0x2006)
            a.abs(STA_ABS, 0x2006)
            a.imm(LDA_IMM, 0xFF)
            a.imm(LDX_IMM, 0x20)
            slbl = f"solid_b{bank}"
            a.label(slbl)
            a.abs(STA_ABS, 0x2007)
            a.emit(DEX)
            a.br(BNE, slbl)

    # Restore outer bank 0 before nametable/OAM init.
    a.imm(LDX_IMM, 0x00)
    a.imm(LDA_IMM, 0x00)
    a.abs_label(STA_ABSX, "bus_id")

    # Fill all 4 KiB of nametables ($2000..$2FFF) with distinct bytes per page/quarter.
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x10)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_nt")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x35)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x07)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_nt")
    a.emit(DEY)
    a.br(BNE, "fill_nt")

    # Solid tile 0 band at rows 2..4 of NT0 ($2040..$20BF) for sprite 0 hits.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.imm(LDX_IMM, 0x80)
    a.label("fill_hit")
    a.abs(STA_ABS, 0x2007)
    a.emit(DEX)
    a.br(BNE, "fill_hit")

    # Palettes ($3F00..$3F1F).
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    for i in range(32):
        a.imm(LDA_IMM, (i * 5 + 1) & 0x3F)
        a.abs(STA_ABS, 0x2007)

    # OAM shadow at $0200..$02FF with sprites across all 4 quarters (Y=20, 52, 96, 148, 204).
    m96_sprites = list(BAND_SPRITES) + [
        (148, 0x20, 0x00, 32), (148, 0x21, 0x01, 64), (148, 0x22, 0x42, 96),
        (204, 0x30, 0x03, 40), (204, 0x31, 0x80, 88), (204, 0x32, 0xC1, 136),
    ]
    a.imm(LDA_IMM, 0xFF)
    a.imm(LDX_IMM, 0x00)
    a.label("clear_oam")
    a.abs(STA_ABSX, 0x0200)
    a.emit(INX)
    a.br(BNE, "clear_oam")
    for idx, (y, tile, attr, x) in enumerate(m96_sprites):
        base = 0x0200 + idx * 4
        for off, val in enumerate((y, tile, attr, x)):
            a.imm(LDA_IMM, val)
            a.abs(STA_ABS, base + off)

    # Enable rendering + NMI.
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, CTRL_NMI | CTRL_SPR_HI)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.label("main_loop")
    a.imm(LDA_ZP, 0x01)
    a.br(BEQ, "main_loop")
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x01)

    # Optional $2002 poll for sprite 0 hit (flags bit 3).
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x08)
    a.br(BEQ, "skip_poll")
    a.imm(LDY_IMM, 0x06)
    a.label("poll_outer")
    a.imm(LDX_IMM, 0x40)
    a.label("poll_inner")
    a.abs(LDA_ABS, 0x2002)
    a.imm(AND_IMM, 0x40)
    a.br(BNE, "poll_done")
    a.emit(DEX)
    a.br(BNE, "poll_inner")
    a.emit(DEY)
    a.br(BNE, "poll_outer")
    a.label("poll_done")
    a.imm(LDX_ZP, 0x00)
    a.abs(STA_ABSX, 0x07C0)
    a.label("skip_poll")

    # Optional mid-picture outer-bank switch (flags bit 0) after ~70 scanlines.
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x01)
    a.br(BEQ, "skip_mid_outer")
    a.imm(LDY_IMM, 0x06)
    a.abs_label(JSR, "delay_y_pages")
    a.imm(LDX_ZP, 0x06)
    a.imm(LDA_ZP, 0x06)
    a.abs_label(STA_ABSX, "bus_id")
    a.label("skip_mid_outer")

    # Optional brief PPUMASK off->on mid-picture (flags bit 1).
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x02)
    a.br(BEQ, "skip_mid_mask")
    a.imm(LDY_IMM, 0x03)
    a.abs_label(JSR, "delay_y_pages")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDX_IMM, 0x40)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.label("skip_mid_mask")

    a.abs_label(JMP_ABS, "main_loop")

    # NMI handler: OAM DMA, set outer bank, scroll/v, PPUCTRL, PPUMASK.
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2003)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    a.imm(INC_ZP, 0x00)
    a.imm(LDX_ZP, 0x02)

    a.abs_label(LDA_ABSX, "tbl_flags")
    a.imm(STA_ZP, 0x04)
    a.abs_label(LDA_ABSX, "tbl_mid_outer")
    a.imm(STA_ZP, 0x06)

    # Set outer CHR bank ($8000 bit 2, PRG bank 0 via bus_id[outer]).
    a.abs_label(LDA_ABSX, "tbl_outer")
    a.imm(STA_ZP, 0x07)
    a.imm(STX_ZP, 0x08)
    a.imm(LDX_ZP, 0x07)
    a.abs_label(STA_ABSX, "bus_id")
    a.imm(LDX_ZP, 0x08)

    # Set scroll (either normal $2005/$2005, or $2006/$2005/$2005/$2006 for coarse_y >= 30 with arbitrary fine_y).
    a.abs(BIT_ABS, 0x2002)
    a.abs_label(LDA_ABSX, "tbl_ctrl")
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x04)
    a.br(BNE, "set_v_2006")
    a.abs_label(LDA_ABSX, "tbl_sx")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_sy")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(JMP_ABS, "scroll_done")
    a.label("set_v_2006")
    # $2006(nt<<2), $2005(sy -> sets fine_y), $2005(sx), $2006(vlo -> loads v = t!).
    a.abs_label(LDA_ABSX, "tbl_vhi")
    a.abs(STA_ABS, 0x2006)
    a.abs_label(LDA_ABSX, "tbl_sy")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_sx")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_vlo")
    a.abs(STA_ABS, 0x2006)
    a.label("scroll_done")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.emit(INX)
    a.emit(TXA)
    a.imm(CMP_IMM, n)
    a.br(BCC, "idx_ok")
    a.imm(LDA_IMM, 0x00)
    a.label("idx_ok")
    a.imm(STA_ZP, 0x02)

    a.imm(LDA_IMM, 0x01)
    a.imm(STA_ZP, 0x01)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # Bus-conflict identity table for values 0..7 (PRG bank 0 always, bit 2 = outer CHR).
    a.data("bus_id", [0, 1, 2, 3, 4, 5, 6, 7])

    cols = [
        "tbl_ctrl", "tbl_outer", "tbl_mid_outer", "tbl_flags",
        "tbl_sx", "tbl_sy", "tbl_vhi", "tbl_vlo",
    ]
    for ci, name in enumerate(cols):
        a.data(name, [row[ci] for row in schedule])

    code = a.finish(32768, "nmi", "reset", "nmi")
    if use_chr_rom:
        chr_buf = bytearray(_tagged_chr(32768, seed + 96))
        for bk in range(8):
            for i in range(32):
                chr_buf[bk * 4096 + i] = 0xFF
        return nes2(
            code, bytes(chr_buf), mapper=96, submapper=0,
            mirroring=mirroring, four_screen=four_screen,
        )
    return nes2(
        code, b"", mapper=96, submapper=0,
        mirroring=mirroring, four_screen=four_screen, chr_ram_shift=9,
    )


class MorePicturesTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def _path(self, name):
        return os.path.join(self.folder, name)

    def _run_it(self, rom_path, name, *options):
        state = self._path(name + ".state")
        wav = self._path(name + ".wav")
        done = ratnes(
            "run", rom_path, "--hash-every", "1",
            "--save-state", state, "--wav", wav, *options,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(state, "rb") as f:
            state_bytes = f.read()
        with open(wav, "rb") as f:
            wav_bytes = f.read()
        return done.stdout, state_bytes, wav_bytes

    def _compare(self, rom, frames, *options, min_nmi_frames=1, expect_sprite0_hit=False):
        rom_path = self._path("board.nes")
        with open(rom_path, "wb") as f:
            f.write(rom)
        opts = ("--frames", str(frames), *options)
        blocks = self._run_it(rom_path, "blocks", *opts)
        cycles = self._run_it(
            rom_path, "cycles", "--coverage", self._path("coverage.txt"), *opts,
        )
        self.assertEqual(blocks[1], cycles[1], "console state differs")
        self.assertEqual(blocks[2], cycles[2], "audio differs")
        self.assertEqual(blocks[0], cycles[0], "frame picture hashes differ")

        pictures = {part for part in blocks[0].split() if part.startswith(b"sha256=")}
        self.assertGreater(len(pictures), 2, "expected distinct rendered pictures")
        ram = _extract_ram(blocks[1])
        self.assertGreaterEqual(ram[0x00], min_nmi_frames, f"too few NMI frames ({ram[0x00]})")
        if expect_sprite0_hit:
            statuses = list(ram[0x7C1 : 0x7C0 + min(frames, 63)])
            self.assertTrue(any(s & 0x40 for s in statuses), "expected sprite 0 hit ($2002 bit 6)")
        return ram

    def test_mapper_141_chr_rom_and_chr_ram(self):
        """Mapper 141 (Sachen 8259A): all CHR bank windows + outer bits, all mirroring/simple modes,
        mid-picture bank & mirroring writes, 8x8 and 8x16 sprites from both halves, on both CHR ROM
        (fast path) and CHR RAM (no-banks fallback), across NTSC, PAL, and Dendy."""
        # (ctrl, r0, r1, r2, r3, r4, r7, mid_r0, mid_r4, mid_r7, sx, sy)
        schedule = [
            # 8x8 BG low / spr high, vertical mirroring (r7=0), distinct CHR windows, no mid-write.
            (CTRL_NMI | CTRL_SPR_HI, 0, 1, 2, 3, 0, 0, 0, 0, 0xFF, 0, 0),
            # 8x8 BG high / spr low, horizontal mirroring (r7=2), outer CHR r4=3, mid-picture switch!
            (CTRL_NMI | CTRL_BG_HI, 4, 5, 6, 7, 3, 2, 2, 6, 4, 12, 8),
            # 8x8 both high, L-shaped mirroring (r7=4: slot != 0), outer CHR r4=5, mid-picture switch!
            (CTRL_NMI | CTRL_BG_HI | CTRL_SPR_HI, 1, 3, 5, 7, 5, 4, 7, 1, 6, 24, 16),
            # 8x8 both low, single-screen lower (r7=6), simple mode off -> on mid-picture (r7=1).
            (CTRL_NMI, 2, 4, 6, 0, 7, 6, 5, 2, 1, 36, 24),
            # 8x16 sprites (both halves), simple mode on (r7=1: all 4 CHR slots mirror r0, vertical).
            (CTRL_NMI | CTRL_TALL, 3, 0, 1, 2, 4, 1, 6, 5, 0, 48, 32),
            # 8x16 sprites + BG high, simple mode off, mid-picture switch to L-shaped mirroring.
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 7, 6, 5, 4, 2, 0, 1, 7, 4, 60, 40),
            # 8x16 sprites, all 64 4 KiB banks exercised across r4=6, no mid-write (long multi-line jump).
            (CTRL_NMI | CTRL_TALL, 0, 2, 4, 6, 6, 2, 0, 0, 0xFF, 8, 4),
        ]
        for label, chr_size in (("chr_rom_256k", 262144), ("chr_ram_8k", 0)):
            rom = build_m141_rom(schedule, chr_rom_size=chr_size, seed=141)
            extra = 10 if chr_size == 0 else 5
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(variant=label, region=region):
                    self._compare(
                        rom, len(schedule) + extra, "--region", region,
                        min_nmi_frames=len(schedule) + 1,
                        expect_sprite0_hit=True,
                    )

    def test_mapper_77_mixed_chr_and_four_screen(self):
        """Mapper 77 (Irem LROG017): 2 KiB CHR ROM banks ($0000-$07FF) beside 6 KiB CHR RAM
        ($0800-$1FFF), four-screen nametables (`cart.vram`) and standard CIRAM, mid-picture bank
        writes with bus conflicts, 8x8 and 8x16 sprites from both halves, across NTSC, PAL, and Dendy."""
        # (ctrl, latch, mid_latch, sx, sy); high nibble = 2 KiB CHR ROM bank 0..15, low bit = PRG bank 0..1
        schedule = [
            # 8x8 BG low (mixes CHR ROM + CHR RAM!) / spr high (CHR RAM), NT0, no mid-write.
            (CTRL_NMI | CTRL_SPR_HI, 0x00, 0xFF, 0, 0),
            # 8x8 BG low / spr low (both mix CHR ROM + CHR RAM!), NT1, mid-picture bank switch 0x30 -> 0xB1.
            (CTRL_NMI | 0x01, 0x30, 0xB1, 12, 8),
            # 8x8 BG high (CHR RAM) / spr low (CHR ROM + CHR RAM), NT2, mid-picture switch 0x71 -> 0xE0.
            (CTRL_NMI | CTRL_BG_HI | 0x02, 0x71, 0xE0, 24, 16),
            # 8x8 both high (CHR RAM), NT3, scroll across four-screen boundaries.
            (CTRL_NMI | CTRL_BG_HI | CTRL_SPR_HI | 0x03, 0xA0, 0xFF, 40, 24),
            # 8x16 sprites (both halves, ROM & RAM) + BG low, mid-picture switch 0x50 -> 0xF1.
            (CTRL_NMI | CTRL_TALL | 0x01, 0x50, 0xF1, 16, 32),
            # 8x16 sprites + BG high, NT2, bank 0xC1 -> 0x20 mid-picture.
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI | 0x02, 0xC1, 0x20, 32, 48),
            # 8x16 sprites + BG low, NT3, long multi-line jump on bank 0x90.
            (CTRL_NMI | CTRL_TALL | 0x03, 0x90, 0xFF, 8, 12),
        ]
        for label, four_screen in (("four_screen", True), ("ciram", False)):
            rom = build_m77_rom(schedule, four_screen=four_screen, seed=77)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(nametables=label, region=region):
                    self._compare(
                        rom, len(schedule) + 10, "--region", region,
                        min_nmi_frames=len(schedule) + 1,
                        expect_sprite0_hit=True,
                    )

    def test_mapper_48_banks_mirroring_and_irq(self):
        """Mapper 48 (Taito TC0690): 2 KiB + 1 KiB CHR banks, $E000 mirroring, A12-falling IRQ
        counter at many lines with IRQ on, off, and unanswered, mid-picture bank & mirroring writes,
        8x8 and 8x16 sprites from both halves (including mixed halves), across NTSC, PAL, and Dendy."""
        # irq_cfg bits: 0x01=enable($C002), 0x02=CLI, 0x04=reload($C001), 0x08=rearm in IRQ,
        #               0x10=mid-frame CLI+bank/mir write, 0x20=mid-frame $C002+CLI, 0x40=mid PPUMASK toggle
        # (ctrl, b0, b1, b2, b3, b4, b5, mir, latch, irq_cfg, mid_b0, mid_b2, mid_mir, sx, sy)
        schedule = [
            # 1. 8x8 BG low / spr high, IRQ on + reload + rearm, latch $FC (4 falls -> early split + 2nd IRQ).
            (CTRL_NMI | CTRL_SPR_HI, 0, 2, 10, 11, 12, 13, 0x00, 0xFC, 0x0F, 5, 20, 0x40, 0, 0),
            # 2. 8x8 BG high / spr low, IRQ on + reload, latch $F0 (16 falls -> mid-screen IRQ).
            (CTRL_NMI | CTRL_BG_HI, 4, 6, 14, 15, 16, 17, 0x40, 0xF0, 0x07, 9, 30, 0x00, 12, 8),
            # 3. 8x8 BG low / spr high, IRQ on + reload, latch $FF (1 fall -> very first line!).
            (CTRL_NMI | CTRL_SPR_HI, 8, 10, 18, 19, 20, 21, 0x00, 0xFF, 0x07, 13, 40, 0x40, 24, 16),
            # 4. 8x8 BG low / spr high, IRQ OFF ($C003) + reload, latch $E0 (32 falls -> sets pending while masked),
            #    then mid-frame $C002 + CLI catches the pending IRQ!
            (CTRL_NMI | CTRL_SPR_HI, 12, 14, 22, 23, 24, 25, 0x40, 0xE0, 0x24, 17, 50, 0x00, 36, 24),
            # 5. 8x8 BG low / spr high, IRQ ON ($C002) + UNANSWERED (SEI!), latch $F8 (8 falls),
            #    then mid-frame CLI answers it + switches banks/mirroring!
            (CTRL_NMI | CTRL_SPR_HI, 16, 18, 26, 27, 28, 29, 0x00, 0xF8, 0x15, 21, 60, 0x40, 48, 32),
            # 6. 8x8 both low (0 falls/line!), IRQ OFF, no mid-writes -> long multi-line jump + deferred line 0.
            (CTRL_NMI, 20, 22, 30, 31, 32, 33, 0x40, 0xC0, 0x04, 25, 70, 0x00, 8, 4),
            # 7. 8x8 both high (0 falls/line!), IRQ ON, latch $FE -> no falls, multi-line jump across whole screen!
            (CTRL_NMI | CTRL_BG_HI | CTRL_SPR_HI, 24, 26, 34, 35, 36, 37, 0x00, 0xFE, 0x07, 29, 80, 0x40, 16, 12),
            # 8. 8x16 sprites (mixed even & odd tiles in BAND_SPRITES = multiple falls per line!),
            #    IRQ ON + reload + rearm, latch $D0 (48 falls).
            (CTRL_NMI | CTRL_TALL, 28, 30, 38, 39, 40, 41, 0x40, 0xD0, 0x0F, 33, 90, 0x00, 20, 20),
            # 9. 8x16 sprites + BG high, IRQ OFF + reload, latch $80 (128 falls) + mid PPUMASK off->on toggle.
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 32, 34, 42, 43, 44, 45, 0x00, 0x80, 0x44, 37, 100, 0x40, 28, 28),
            # 10. 8x16 sprites + BG low, IRQ ON without reload (continues counter across frames!), mid-frame write.
            (CTRL_NMI | CTRL_TALL, 36, 38, 46, 47, 48, 49, 0x40, 0xA0, 0x13, 41, 110, 0x00, 4, 8),
        ]
        rom = build_m48_rom(schedule, seed=48)
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                ram = self._compare(
                    rom, len(schedule) + 6, "--region", region,
                    min_nmi_frames=len(schedule) + 1,
                    expect_sprite0_hit=True,
                )
                self.assertGreaterEqual(ram[0x03], 6, f"expected >= 6 mapper 48 IRQs, got {ram[0x03]}")

    def test_mapper_64_and_158_rambo1(self):
        """Mappers 64 and 158 (Tengen RAMBO-1): all four (K, C) CHR modes, $A000 mirroring (64)
        and CHR-A17 nametable wiring (158), both PPU-A12 and CPU-cycle IRQ modes with latch 0 /
        small / large, IRQ on/off/unanswered/rearm/mode-flip/carry-over, mid-picture CHR/mirroring/
        PPUMASK writes, 8x8 and 8x16 sprites from both halves, across NTSC, PAL, and Dendy."""
        # irq_cfg bits: 0x01=enable($E001), 0x02=CLI, 0x04=reload($C001), 0x08=rearm+flip mode in IRQ,
        #   0x10=mid CLI+CHR/mir, 0x20=mid $E001+CLI, 0x40=mid PPUMASK off->on, 0x80=CPU-cycle mode
        # (ctrl, sel, b0, b1, b2, b3, b4, b5, b8, b9, mir, latch, cfg, mid_b0, mid_b2, mid_mir, sx, sy)
        schedule = [
            # 1. A12 mode, K=0 C=0, 8x8 BG low / spr high, latch=4, IRQ ON + rearm (flips to cycle mode!).
            (CTRL_NMI | CTRL_SPR_HI, 0x00, 0x00, 0x82, 0x04, 0x85, 0x06, 0x87, 0x01, 0x83,
             0x00, 4, 0x0F, 0x90, 0x20, 0x01, 0, 0),
            # 2. A12 mode, K=1 C=0, 8x8 BG high / spr low, latch=0 (RAMBO-1 single-shot 0-latch), IRQ ON.
            (CTRL_NMI | CTRL_BG_HI | 0x01, 0x20, 0x88, 0x0A, 0x8C, 0x0D, 0x8E, 0x0F, 0x89, 0x0B,
             0x01, 0, 0x07, 0x12, 0xA2, 0x00, 12, 8),
            # 3. CPU-cycle mode, K=0 C=1, 8x8 BG low / spr high, latch=40, IRQ ON + rearm (flips to A12!).
            (CTRL_NMI | CTRL_SPR_HI | 0x02, 0x80, 0x10, 0x92, 0x14, 0x95, 0x16, 0x97, 0x11, 0x93,
             0x00, 40, 0x8F, 0x98, 0x24, 0x01, 24, 16),
            # 4. CPU-cycle mode, K=1 C=1, 8x16 mixed sprites, latch=180, IRQ OFF -> long multi-line jump!
            (CTRL_NMI | CTRL_TALL | 0x03, 0xA0, 0x98, 0x1A, 0x9C, 0x1D, 0x9E, 0x1F, 0x99, 0x1B,
             0x01, 180, 0x84, 0x20, 0xA6, 0x00, 36, 24),
            # 5. A12 mode, K=0 C=0, 8x16 mixed sprites (multiple A12 rises/line!), latch=12, IRQ ON + rearm.
            (CTRL_NMI | CTRL_TALL, 0x00, 0x20, 0xA2, 0x24, 0xA5, 0x26, 0xA7, 0x21, 0xA3,
             0x00, 12, 0x0F, 0xAA, 0x28, 0x01, 48, 32),
            # 6. A12 mode, K=1 C=0, 8x8 BG low / spr high, latch=8, IRQ ON + UNANSWERED (SEI) -> mid CLI!
            (CTRL_NMI | CTRL_SPR_HI | 0x01, 0x20, 0xA8, 0x2A, 0xAC, 0x2D, 0xAE, 0x2F, 0xA9, 0x2B,
             0x01, 8, 0x15, 0x30, 0xB0, 0x00, 8, 4),
            # 7. CPU-cycle mode, K=0 C=1, 8x8 both low, latch=24, IRQ ON + UNANSWERED (SEI) -> mid CLI!
            (CTRL_NMI | 0x02, 0x80, 0x30, 0xB2, 0x34, 0xB5, 0x36, 0xB7, 0x31, 0xB3,
             0x00, 24, 0x95, 0xB4, 0x38, 0x01, 16, 12),
            # 8. A12 mode, K=1 C=1, 8x8 both high (solid high!), IRQ OFF + mid $E001 + CLI!
            (CTRL_NMI | CTRL_BG_HI | CTRL_SPR_HI | 0x03, 0xA0, 0xB8, 0x3A, 0xBC, 0x3D, 0xBE, 0x3F, 0xB9, 0x3B,
             0x01, 2, 0x24, 0x40, 0xC0, 0x00, 20, 20),
            # 9. A12 mode, K=0 C=0, 8x16 sprites + BG high, IRQ OFF + mid PPUMASK off->on toggle!
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 0x00, 0x40, 0xC2, 0x44, 0xC5, 0x46, 0xC7, 0x41, 0xC3,
             0x00, 30, 0x44, 0xC8, 0x48, 0x01, 28, 28),
            # 10. Carry-over (no $C001 reload!), K=1 C=0, 8x16 sprites + BG low, IRQ ON + mid write!
            (CTRL_NMI | CTRL_TALL | 0x01, 0x20, 0xC8, 0x4A, 0xCC, 0x4D, 0xCE, 0x4F, 0xC9, 0x4B,
             0x01, 6, 0x13, 0x50, 0xD0, 0x00, 4, 8),
        ]
        for mapper in (64, 158):
            rom = build_rambo_picture_rom(mapper, schedule, seed=mapper)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(mapper=mapper, region=region):
                    ram = self._compare(
                        rom, len(schedule) + 6, "--region", region,
                        min_nmi_frames=len(schedule) + 1,
                        expect_sprite0_hit=True,
                    )
                    self.assertGreaterEqual(
                        ram[0x03], 8, f"expected >= 8 RAMBO-1 (mapper {mapper}) IRQs, got {ram[0x03]}"
                    )

    def test_mapper_96_oeka_kids(self):
        """Mapper 96 (Oeka Kids): 4 KiB lower CHR bank auto-switched by nametable quarter
        (A9:A8) and fixed upper bank 3 within each 16 KiB outer block ($8000 bit 2). Exercises
        all 8 4 KiB banks, all 4 nametable quarters, quarter-boundary and attribute-row scrolling
        (coarse_y = 30..31), mid-picture outer-bank switches & PPUMASK toggles, 8x8 and 8x16
        sprites from both halves, sprite 0 hits, CHR RAM (32 KiB) & CHR ROM, and mirroring /
        four-screen modes across NTSC, PAL, and Dendy."""
        # (ctrl, outer, mid_outer, flags, sx, sy, vhi, vlo)
        # flags: 0x01=mid outer switch, 0x02=mid PPUMASK toggle, 0x04=set v via $2006, 0x08=poll $2002
        schedule = [
            # 1. Outer 0, 8x8 BG low / spr high, scroll (0, 0), full 4-quarter multi-line jump + poll.
            (CTRL_NMI | CTRL_SPR_HI, 0, 0, 0x08, 0, 0, 0, 0),
            # 2. Outer 4, 8x8 BG low / spr low (sprites in quarter-switched $0000!), scroll (7, 5), no mid writes.
            (CTRL_NMI, 4, 4, 0x00, 7, 5, 0, 0),
            # 3. Outer 0 -> 4 mid-picture, 8x8 BG high / spr low, scroll (13, 59) crossing Q0->Q1 early.
            (CTRL_NMI | CTRL_BG_HI | 0x01, 0, 4, 0x01, 13, 59, 0, 0),
            # 4. Outer 4 -> 0 mid-picture, 8x8 both high, scroll (29, 63) starting right on Q0 boundary!
            (CTRL_NMI | CTRL_BG_HI | CTRL_SPR_HI | 0x02, 4, 0, 0x09, 29, 63, 0, 0),
            # 5. 8x16 sprites (mixed $0000 & $1000!), scroll (16, 127) starting right on Q1 boundary!
            (CTRL_NMI | CTRL_TALL | 0x03, 0, 4, 0x03, 16, 127, 0, 0),
            # 6. 8x16 sprites + BG high, scroll (40, 191) starting right on Q2 boundary, mid outer switch!
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 4, 0, 0x01, 40, 191, 0, 0),
            # 7. Attribute-row scroll via $2006/$2005/$2005/$2006: fine_y=3, nt=1, coarse_y=30, coarse_x=5 -> v=$37C5.
            (CTRL_NMI | CTRL_SPR_HI, 0, 4, 0x0C, 0, 0xF3, 0x04, 0xC5),
            # 8. Attribute-row boundary via $2006/$2005/$2005/$2006: fine_y=7, nt=2, coarse_y=31, coarse_x=2 -> v=$7BE2 (qroom=0!).
            (CTRL_NMI | CTRL_TALL, 4, 0, 0x05, 0, 0xFF, 0x08, 0xE2),
            # 9. Scroll (8, 238) starting 1 line before Q3->Q0 wrap (qroom=1 -> single-line m96!).
            (CTRL_NMI | CTRL_SPR_HI, 0, 0, 0x08, 8, 238, 0, 0),
        ]
        # 1. Standard 32 KiB CHR RAM (horizontal mirroring), across NTSC, PAL, and Dendy.
        rom_ram = build_m96_rom(schedule, use_chr_rom=False, four_screen=False, mirroring=0, seed=96)
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(variant="chr_ram_32k", region=region):
                self._compare(
                    rom_ram, len(schedule) + 18, "--region", region,
                    min_nmi_frames=len(schedule) + 1,
                    expect_sprite0_hit=True,
                )
        # 2. Four-screen VRAM + vertical mirroring + 32 KiB CHR ROM variants on NTSC.
        for label, use_rom, fs, mir in (
            ("chr_ram_four_screen", False, True, 0),
            ("chr_rom_32k_vertical", True, False, 1),
        ):
            rom = build_m96_rom(schedule, use_chr_rom=use_rom, four_screen=fs, mirroring=mir, seed=97)
            extra = 6 if use_rom else 18
            with self.subTest(variant=label, region="ntsc"):
                self._compare(
                    rom, len(schedule) + extra, "--region", "ntsc",
                    min_nmi_frames=len(schedule) + 1,
                    expect_sprite0_hit=True,
                )


if __name__ == "__main__":
    unittest.main()
