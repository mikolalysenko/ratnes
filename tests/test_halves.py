"""Fast-path vs single-cycle equivalence for taking visible scanline halves (dots 0/1..256
and dots 257..340) separately on plain boards, MMC1 (SNROM), MMC3, and Acclaim MC-ACC.

Exercises:
1. Mid-line writes to $2000, $2001, $2005, $2006 and reads of $2002, $2007 swept across every
   dot of a visible line (+1 CPU cycle per frame) on NTSC, PAL, and Dendy.
2. Right-edge pipeline boundary around dot 257: sprites in columns 248..255, greyscale and
   emphasis switched across dots 250..262 (while pixels 252..255 are still in flight), and
   sprite 0 hit in columns 252..254 (plus non-hit at column 255).
3. MMC1 SNROM with PRG RAM disable controlled by active CHR bank bit 4 (selected by PPU A12
   in 4 KiB CHR mode), reading and writing $6000 across the whole line including right after
   the early half at dot 257.
4. MMC3 (mapper 4, submapper 0) and Acclaim MC-ACC (mapper 4, submapper 3) with scanline IRQs
   enabled, patterns in either half, 8x16 sprites mixing both halves, sprites in columns
   248..255, sprite 0 hit at columns 252..254, and mid-line $2000/$2001/$2005/$2006/$2002/$2007
   accesses (including $2006/$2007 driving A12 high before dot 257).

References:
- https://www.nesdev.org/wiki/PPU_rendering
- https://www.nesdev.org/wiki/PPU_OAM#Byte_0
- https://www.nesdev.org/wiki/MMC1#SNROM
- https://www.nesdev.org/wiki/MMC3#IRQ_Specifics"""
import os
import random
import tempfile
import unittest

from harness import ines, ratnes


def _noise(size, seed):
    return random.Random(seed).getrandbits(8 * size).to_bytes(size, "little")


def _chr_with_edge_tiles(size, seed):
    """Opaque random CHR patterns where in every 4 KiB half:
    - tile $00/$01 are solid $FF (guaranteed opaque BG and sprite pixels),
    - tile $02/$03 have ONLY bit 7 ($80) set on every row (single-pixel left column, so
      placing sprite 0 at X=252/253/254/255 tests exact hit column 252/253/254 and non-hit 255)."""
    buf = bytearray(_noise(size, seed))
    for i in range(len(buf)):
        buf[i] |= 0xAA
    for bank in range(0, len(buf), 4096):
        # Tiles 0 and 1: solid opaque ($FF in both bitplanes).
        for i in range(0, 32):
            buf[bank + i] = 0xFF
        # Tiles 2 and 3: only leftmost pixel (bit 7 = $80) opaque in plane 0, plane 1 = 0.
        for tile in (2, 3):
            base = bank + tile * 16
            for row in range(8):
                buf[base + row] = 0x80
                buf[base + 8 + row] = 0x00
    return bytes(buf)


def nes2_rom(prg, chr_data, mapper, submapper=0, prg_ram_shift=0, chr_ram_shift=0, flags6=0):
    """Builds a NES 2.0 image.
    https://www.nesdev.org/wiki/NES_2.0"""
    prg = bytes(prg)
    chr_data = bytes(chr_data)
    assert len(prg) % 16384 == 0 and len(chr_data) % 8192 == 0
    f6 = ((mapper & 0x0F) << 4) | (flags6 & 0x0F)
    f7 = (mapper & 0xF0) | 0x08
    byte8 = ((submapper & 0x0F) << 4) | ((mapper >> 8) & 0x0F)
    header = bytes([
        0x4E, 0x45, 0x53, 0x1A,
        len(prg) // 16384,
        len(chr_data) // 8192,
        f6,
        f7,
        byte8,
        0,
        prg_ram_shift & 0xFF,
        chr_ram_shift & 0xFF,
        0, 0, 0, 0,
    ])
    return header + prg + chr_data


class Asm:
    """Minimal 6502 assembler with labels and exact cycle-delay helpers."""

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
        self.buf.extend(bs)

    def imm(self, op, v):
        self.emit(op, v & 0xFF)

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


# Standard 6502 opcodes.
LDA_IMM, LDX_IMM, LDY_IMM = 0xA9, 0xA2, 0xA0
LDA_ZP, LDX_ZP, LDY_ZP = 0xA5, 0xA6, 0xA4
STA_ZP, STX_ZP, STY_ZP = 0x85, 0x86, 0x84
INC_ZP, DEC_ZP, BIT_ZP = 0xE6, 0xC6, 0x24
EOR_ZP, ORA_ZP, ADC_ZP = 0x45, 0x05, 0x65
LDA_ABS, STA_ABS, STX_ABS, STY_ABS, BIT_ABS = 0xAD, 0x8D, 0x8E, 0x8C, 0x2C
LDA_ABSX, STA_ABSX = 0xBD, 0x9D
AND_IMM, ORA_IMM, EOR_IMM, CMP_IMM, ADC_IMM = 0x29, 0x09, 0x49, 0xC9, 0x69
LSR_A, ASL_A, TAX, TXA, TAY, TYA = 0x4A, 0x0A, 0xAA, 0x8A, 0xA8, 0x98
INX, DEX, INY, DEY, NOP = 0xE8, 0xCA, 0xC8, 0x88, 0xEA
PHA, PLA, SEI, CLI, CLD, CLC, TXS = 0x48, 0x68, 0x78, 0x58, 0xD8, 0x18, 0x9A
JMP_ABS, JSR, RTS, RTI = 0x4C, 0x20, 0x60, 0x40
BPL, BMI, BVC, BVS, BCC, BCS, BNE, BEQ = 0x10, 0x30, 0x50, 0x70, 0x90, 0xB0, 0xD0, 0xF0


def emit_delay_helpers(a):
    """Emits `delay_exact` (JSR takes exactly 37 + A cycles for A in 0..255, clobbers A/X)
    and `delay_5x` (LDX #k; JSR delay_5x takes 13 + 5*k cycles for k in 1..255, clobbers X).
    Must be emitted near the start of a page so no branch crosses a page boundary."""
    start_page = a.pc >> 8

    # delay_exact: 22 bytes, all in one page.
    a.label("delay_exact")
    a.emit(LSR_A)                  # 2
    a.br(BCS, "de_b0")             # 2 if C=0, 3 if C=1 (+1)
    a.label("de_b0")
    a.emit(LSR_A)                  # 2
    a.br(BCC, "de_b1")             # 3 if C=0, 2 if C=1
    a.imm(BIT_ZP, 0x00)            # 3 -> +2 when C=1
    a.label("de_b1")
    a.emit(LSR_A)                  # 2
    a.br(BCC, "de_b2")             # 3 if C=0, 2 if C=1
    a.imm(BIT_ZP, 0x00)            # 3
    a.emit(NOP)                    # 2 -> +4 when C=1
    a.label("de_b2")
    a.emit(TAX, INX)               # 4 -> X = (A >> 3) + 1 in 1..32
    a.label("de_loop")
    a.imm(BIT_ZP, 0x00)            # 3
    a.emit(DEX)                    # 2
    a.br(BNE, "de_loop")           # 3 taken, 2 not taken -> 8*X - 1
    a.emit(RTS)                    # 6

    # delay_5x: 4 bytes, same page.
    a.label("delay_5x")
    a.emit(DEX)                    # 2
    a.br(BNE, "delay_5x")          # 3 taken, 2 not taken -> 5*X - 1
    a.emit(RTS)                    # 6
    assert (a.pc - 1) >> 8 == start_page, "delay helpers crossed a page boundary"


def emit_delay_const(a, cycles):
    """Emits an exact `cycles` CPU-cycle delay (clobbers X, preserves A/Y). Requires cycles >= 24."""
    assert cycles >= 24, f"delay too short: {cycles}"
    rem = cycles
    while rem > 1250:
        # LDX #200 (2) + JSR delay_5x (6 + 999 + 6) = 1013 cycles.
        a.imm(LDX_IMM, 200)
        a.abs_label(JSR, "delay_5x")
        rem -= 1013
    r = (rem - 13) % 5
    k = (rem - 13) // 5
    if r == 1:
        k -= 1
        assert 1 <= k <= 255
        a.imm(LDX_IMM, k)
        a.abs_label(JSR, "delay_5x")
        a.imm(BIT_ZP, 0x00)
        a.imm(BIT_ZP, 0x00)
        actual = 13 + 5 * k + 6
    else:
        assert 1 <= k <= 255
        a.imm(LDX_IMM, k)
        a.abs_label(JSR, "delay_5x")
        if r == 2:
            a.emit(NOP)
            actual = 13 + 5 * k + 2
        elif r == 3:
            a.imm(BIT_ZP, 0x00)
            actual = 13 + 5 * k + 3
        elif r == 4:
            a.emit(NOP, NOP)
            actual = 13 + 5 * k + 4
        else:
            actual = 13 + 5 * k
    assert actual == rem, (actual, rem)


def emit_idle_sled(a):
    """64-byte NOP sled so NMI entry jitter is at most 1 CPU cycle (0..1 cycles)."""
    a.label("idle")
    for _ in range(64):
        a.emit(NOP)
    a.abs_label(JMP_ABS, "idle")


def emit_common_ppu_init(a, fill_chr_ram=False):
    """Waits 2 VBlanks, optionally fills 8 KiB CHR RAM with edge/solid tiles, fills
    nametables $2000..$27FF (solid tiles 0..1 on the right edge so sprite 0 hits reliably,
    varied tiles elsewhere), and initializes palettes $3F00..$3F1F."""
    for w in ("vbl1", "vbl2"):
        a.label(w)
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, w)

    if fill_chr_ram:
        # Fill 8 KiB CHR RAM ($0000..$1FFF) with opaque pattern bytes.
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2006)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDY_IMM, 0x20)
        a.imm(LDX_IMM, 0x00)
        a.label("fill_chr")
        a.emit(TXA)
        a.imm(EOR_IMM, 0x55)
        a.imm(ORA_IMM, 0xAA)
        a.abs(STA_ABS, 0x2007)
        a.emit(INX)
        a.br(BNE, "fill_chr")
        a.emit(DEY)
        a.br(BNE, "fill_chr")
        # In both 4 KiB halves ($0000 and $1000), write solid tiles 0..1 ($FF) and 1-px tiles 2..3 ($80/00).
        for hi in (0x00, 0x10):
            a.imm(LDA_IMM, hi)
            a.abs(STA_ABS, 0x2006)
            a.imm(LDA_IMM, 0x00)
            a.abs(STA_ABS, 0x2006)
            a.imm(LDA_IMM, 0xFF)
            a.imm(LDX_IMM, 32)
            lbl_s = f"solid_{hi:02x}"
            a.label(lbl_s)
            a.abs(STA_ABS, 0x2007)
            a.emit(DEX)
            a.br(BNE, lbl_s)
            for t in range(2):
                for val in (0x80, 0x00):
                    a.imm(LDA_IMM, val)
                    a.imm(LDX_IMM, 8)
                    lbl_e = f"edge_{hi:02x}_{t}_{val:02x}"
                    a.label(lbl_e)
                    a.abs(STA_ABS, 0x2007)
                    a.emit(DEX)
                    a.br(BNE, lbl_e)

    # Fill nametables 0 and 1 ($2000..$27FF). Columns 30..31 of every row get tile $01 (solid)
    # so sprite 0 at X=252..255 always overlaps opaque background regardless of scroll=0.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x08)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_nt")
    a.emit(TXA)
    a.imm(AND_IMM, 0x1F)
    a.imm(CMP_IMM, 30)
    a.br(BCC, "nt_normal")
    a.imm(LDA_IMM, 0x01)
    a.br(BNE, "nt_store")
    a.label("nt_normal")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x3C)
    a.label("nt_store")
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_nt")
    a.emit(DEY)
    a.br(BNE, "fill_nt")

    # Fill palettes ($3F00..$3F1F) with distinct non-zero colors.
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_pal")
    a.emit(TXA, CLC)
    a.imm(ADC_IMM, 0x01)
    a.imm(AND_IMM, 0x3F)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.imm(CMP_IMM, 0x20)
    a.br(BNE, "fill_pal")


def emit_oam_sprites(a, entries):
    """Fills OAM shadow page $0200..$02FF with off-screen Y=$F0, then writes `(y, tile, attr, x)` entries."""
    a.imm(LDA_IMM, 0xF0)
    a.imm(LDX_IMM, 0x00)
    a.label("clear_oam")
    a.abs(STA_ABSX, 0x0200)
    a.emit(INX)
    a.br(BNE, "clear_oam")
    for idx, (y, tile, attr, x) in enumerate(entries):
        for off, val in enumerate((y, tile, attr, x)):
            a.imm(LDA_IMM, val)
            a.abs(STA_ABS, 0x0200 + idx * 4 + off)


def _step_cycles(region):
    """Exact CPU cycles that advance an integer number of scanlines + 1.0 PPU dot:
    - NTSC/Dendy (3 dots/cyc): 455 * 3 = 1365 = 4 * 341 + 1 dot.
    - PAL (16/5 dots/cyc): 320 * 16/5 = 1024 = 3 * 341 + 1 dot."""
    return 320 if region == "pal" else 455


def _vblank_to_line(region, visible_line, extra_dots=0):
    """CPU cycles from VBlank dot 1 (NMI trigger) to `(visible_line, extra_dots)`."""
    if region == "pal":
        total_dots = (71 + visible_line) * 341 + extra_dots
        return (total_dots * 5) // 16
    total_dots = (21 + visible_line) * 341 + extra_dots
    return total_dots // 3


def build_nrom_sweep_rom(region):
    """NROM ROM sweeping writes to $2000, $2001, $2005, $2006 and reads of $2002, $2007
    across every dot of a visible scanline (+1 CPU cycle per frame, 4..6 spaced dots/frame),
    with sprites placed in columns 248..255."""
    a = Asm(0xE000)
    emit_delay_helpers(a)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(STA_ZP, 0x00)  # frame counter
    a.imm(STA_ZP, 0x02)  # checksum of $2002/$2007 reads
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    emit_common_ppu_init(a, fill_chr_ram=False)

    # Sprites across columns 248..255 on swept lines (lines 12..130) plus sprite 0 at X=252.
    sprites = [(23, 0x02, 0x00, 252)]
    for band_y in (11, 31, 51, 71, 91, 111):
        for i in range(8):
            attr = (i & 3) | (0x20 if (i & 1) else 0x00) | (0x40 if (i & 2) else 0x00)
            sprites.append((band_y, 0x04 + i, attr, 248 + i))
    emit_oam_sprites(a, sprites)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    emit_idle_sled(a)

    # ---- NMI ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.imm(INC_ZP, 0x00)

    # Fold checksum $02 into nametable row 0 so any $2002/$2007 mismatch changes the picture.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2007)

    # Cycle sprite 0 X across 252, 253, 254, 255.
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x03)
    a.imm(ORA_IMM, 0xFC)
    a.abs(STA_ABS, 0x0203)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Reset scroll, PPUCTRL, PPUMASK.
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Wait to visible line 8, then add exact `frame` cycles (+1 CPU cycle per frame).
    emit_delay_const(a, _vblank_to_line(region, 8) - 660)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    step = _step_cycles(region)

    # 1. Writes to $2000 (4 spaced dots: d..d+3). Keeps bit 7 (NMI) enabled.
    for k in range(4):
        a.imm(LDA_ZP, 0x00)        # 3
        a.imm(EOR_IMM, 0x18 ^ k)   # 2
        a.imm(AND_IMM, 0x1B)       # 2
        a.imm(ORA_IMM, 0x80)       # 2
        a.abs(STA_ABS, 0x2000)     # 4  (total 13)
        emit_delay_const(a, step - 13)

    # 2. Writes to $2001 (4 spaced dots: d+4..d+7), toggling greyscale/emphasis/clip.
    masks = (0x1F, 0x3E, 0x9F, 0xDF)
    for m in masks:
        a.imm(LDA_IMM, m)          # 2
        a.imm(EOR_ZP, 0x00)        # 3
        a.imm(ORA_IMM, 0x18)       # 2  (keep BG+SPR enabled)
        a.abs(STA_ABS, 0x2001)     # 4  (total 11)
        emit_delay_const(a, step - 11)
    a.imm(LDA_IMM, 0x1E)           # 2
    a.abs(STA_ABS, 0x2001)         # 4

    # 3. Writes to $2005 (6 spaced dots -> 3 pairs covering all 3 mod-3 residues for both writes).
    for k in range(6):
        a.imm(LDA_ZP, 0x00)        # 3
        a.emit(CLC)                # 2
        a.imm(ADC_IMM, k * 17 + 3) # 2
        a.abs(STA_ABS, 0x2005)     # 4  (total 11)
        emit_delay_const(a, step - 11)

    # 4. Writes to $2006 (6 spaced dots -> 3 pairs: even k = 1st write $20..$23, odd k = 2nd write).
    for k in range(6):
        if (k & 1) == 0:
            a.imm(LDA_ZP, 0x00)    # 3
            a.imm(EOR_IMM, k)      # 2
            a.imm(AND_IMM, 0x03)   # 2
            a.imm(ORA_IMM, 0x20)   # 2
            a.abs(STA_ABS, 0x2006) # 4  (total 13)
            emit_delay_const(a, step - 13)
        else:
            a.imm(LDA_ZP, 0x00)    # 3
            a.emit(ASL_A)          # 2
            a.imm(EOR_IMM, k * 19) # 2
            a.abs(STA_ABS, 0x2006) # 4  (total 11)
            emit_delay_const(a, step - 11)

    # 5. Reads of $2002 (4 spaced dots; also resets w latch).
    for _ in range(4):
        a.abs(LDA_ABS, 0x2002)     # 4
        a.imm(EOR_ZP, 0x02)        # 3
        a.imm(STA_ZP, 0x02)        # 3  (total 10)
        emit_delay_const(a, step - 10)

    # 6. Reads of $2007 (4 spaced dots; exercises mid-line coarse-X + fine-Y increment).
    for _ in range(4):
        a.abs(LDA_ABS, 0x2007)     # 4
        a.imm(EOR_ZP, 0x02)        # 3
        a.imm(STA_ZP, 0x02)        # 3  (total 10)
        emit_delay_const(a, step - 10)

    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 401) + bank, _chr_with_edge_tiles(8192, 402), mapper=0, flags6=1)


def build_right_edge_rom(region):
    """Precision test aimed directly at dots 250..262:
    - Sprite 0 (single-pixel tile $02) on line 24 at X = 252, 253, 254, 255 (cycled every frame),
      read via $2002 swept across dots ~228..278 (1 CPU cycle every 4 frames).
    - 3 bands of 8 sprites at columns 248..255 with mixed priorities/flips/palettes covering
      lines 27..50.
    - Greyscale ($2001 bit 0) and emphasis ($2001 bits 5..7) switched on 6 spaced scanlines
      hitting 6 consecutive dots d..d+5 across dots ~229..284 (densely hitting every dot 250..262)."""
    a = Asm(0xE000)
    emit_delay_helpers(a)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(STA_ZP, 0x00)
    a.imm(STA_ZP, 0x02)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    emit_common_ppu_init(a, fill_chr_ram=False)

    # Sprite 0 at Y=23 (renders on lines 24..31), tile $02 (leftmost pixel only), X=252..255.
    # Sprites 1..24: 3 bands of 8 sprites at X=248..255 covering lines 27..50 (Y=26, 34, 42).
    sprites = [(23, 0x02, 0x00, 252)]
    for band_idx, band_y in enumerate((26, 34, 42)):
        for i in range(8):
            attr = (i & 3) | (0x20 if ((i + band_idx) & 1) else 0x00) | (0x40 if (i & 2) else 0x00)
            sprites.append((band_y, 0x05 + i + band_idx * 4, attr, 248 + i))
    emit_oam_sprites(a, sprites)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    emit_idle_sled(a)

    # ---- NMI ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.imm(INC_ZP, 0x00)

    # Write checksum $02 and frame number into nametable row 0 so picture changes every frame.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.imm(EOR_ZP, 0x00)
    a.abs(STA_ABS, 0x2007)

    # Cycle sprite 0 X across 252, 253, 254, 255 (every 4 frames shares one delay offset).
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x03)
    a.imm(ORA_IMM, 0xFC)
    a.abs(STA_ABS, 0x0203)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Aim directly at line 24, dot ~228, then step +1 CPU cycle every 4 frames (64 frames -> +48 dots).
    emit_delay_const(a, _vblank_to_line(region, 24, extra_dots=228) - 650)
    a.imm(LDA_ZP, 0x00)
    a.emit(LSR_A, LSR_A)
    a.abs_label(JSR, "delay_exact")

    step = _step_cycles(region)

    # Line 24: read $2002 right across dots ~228..276 to sample sprite 0 hit at X=252/253/254/255!
    a.abs(LDA_ABS, 0x2002)     # 4
    a.imm(EOR_ZP, 0x02)        # 3
    a.imm(STA_ZP, 0x02)        # 3  (total 10)
    emit_delay_const(a, step - 10)

    # 6 spaced lines (lines 28..48 NTSC/Dendy, 27..42 PAL), hitting 6 consecutive dots d+1..d+6:
    # switch greyscale (bit 0) and emphasis (bits 5..7) across dots 250..262 while sprites 248..255 draw!
    for mask in (0x1F, 0x3E, 0x5F, 0x9E, 0xFF, 0x1E):
        a.imm(LDA_IMM, mask)       # 2
        a.abs(STA_ABS, 0x2001)     # 4  (total 6)
        emit_delay_const(a, step - 6)

    # Also read $2002 once more after the lines so post-hit status is folded into $02.
    a.abs(LDA_ABS, 0x2002)
    a.imm(EOR_ZP, 0x02)
    a.imm(STA_ZP, 0x02)

    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 411) + bank, _chr_with_edge_tiles(8192, 412), mapper=0, flags6=1)


def build_mmc1_snrom_rom(region):
    """MMC1 SNROM (NES 2.0 mapper 1, 32 KiB PRG, 8 KiB PRG RAM, 8 KiB CHR RAM, no CHR ROM)
    exercising CHR bit 4 PRG RAM disable (controlled by PPU A12 in 4 KiB CHR mode) across
    mid-line splits, including right after line::early at dot 257."""
    a = Asm(0xE000)
    emit_delay_helpers(a)

    # MMC1 serial write helpers (A = 5-bit value, clobbers A).
    for label, reg in (("mmc1_ctrl", 0x8000), ("mmc1_chr0", 0xA000), ("mmc1_chr1", 0xC000)):
        a.label(label)
        for _ in range(4):
            a.abs(STA_ABS, reg)
            a.emit(LSR_A)
        a.abs(STA_ABS, reg)
        a.emit(RTS)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(STA_ZP, 0x00)
    a.imm(STA_ZP, 0x02)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    # Configure MMC1: reset shift reg, 4 KiB CHR mode + fix last PRG bank ($1E),
    # CHR0 = 0x00, CHR1 = 0x01 (both bit 4 = 0 so PRG RAM is enabled for init).
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x8000)
    a.imm(LDA_IMM, 0x1E)
    a.abs_label(JSR, "mmc1_ctrl")
    a.imm(LDA_IMM, 0x00)
    a.abs_label(JSR, "mmc1_chr0")
    a.imm(LDA_IMM, 0x01)
    a.abs_label(JSR, "mmc1_chr1")

    # Initialize PRG RAM $6000..$60FF with distinct non-zero bytes.
    a.imm(LDX_IMM, 0x00)
    a.label("fill_wram")
    a.emit(TXA)
    a.imm(EOR_IMM, 0xA5)
    a.imm(ORA_IMM, 0x01)
    a.abs(STA_ABSX, 0x6000)
    a.emit(INX)
    a.br(BNE, "fill_wram")

    emit_common_ppu_init(a, fill_chr_ram=True)

    # Sprite 0 at Y=23, X=252 + right-edge sprites at X=248..255 across swept lines.
    sprites = [(23, 0x02, 0x00, 252)]
    for band_y in (11, 35, 59, 83):
        for i in range(8):
            sprites.append((band_y, 0x04 + i, (i & 3) | (0x20 if (i & 1) else 0), 248 + i))
    emit_oam_sprites(a, sprites)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    emit_idle_sled(a)

    # ---- NMI ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.imm(INC_ZP, 0x00)

    # Write checksum $02 into nametable row 0 so any PRG-RAM / open-bus divergence changes the frame.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2007)

    # Cycle sprite 0 X across 252..255 and OAM DMA.
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x03)
    a.imm(ORA_IMM, 0xFC)
    a.abs(STA_ABS, 0x0203)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Flip CHR0/CHR1 bit 4 polarity every 2 frames so PPU A12 toggles PRG RAM enable both ways!
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x02)
    a.br(BNE, "snrom_inv")
    a.imm(LDA_IMM, 0x00)  # A12=0 -> WRAM enabled
    a.abs_label(JSR, "mmc1_chr0")
    a.imm(LDA_IMM, 0x11)  # A12=1 -> WRAM disabled (open bus!)
    a.abs_label(JSR, "mmc1_chr1")
    a.abs_label(JMP_ABS, "snrom_done")
    a.label("snrom_inv")
    a.imm(LDA_IMM, 0x10)  # A12=0 -> WRAM disabled
    a.abs_label(JSR, "mmc1_chr0")
    a.imm(LDA_IMM, 0x01)  # A12=1 -> WRAM enabled
    a.abs_label(JSR, "mmc1_chr1")
    a.label("snrom_done")

    # Cycle PPUCTRL across BG half ($0000/$1000), SPR half ($0000/$1000), 8x8/8x16 sprites.
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x00)
    a.emit(ASL_A, ASL_A, ASL_A)
    a.imm(AND_IMM, 0x38)
    a.imm(ORA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Wait to visible line 8, then +1 CPU cycle per frame via delay_exact.
    emit_delay_const(a, _vblank_to_line(region, 8) - 780)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    step = _step_cycles(region)

    # 1. PRG RAM $6000 read + write across 6 spaced dots (directly tests MMC1 ppu_a12 after early/late!).
    for k in range(6):
        a.imm(LDA_ZP, 0x00)            # 3
        a.imm(AND_IMM, 0x3F)           # 2
        a.emit(TAX)                    # 2
        a.abs(LDA_ABSX, 0x6000)        # 4  (PRG RAM byte OR open bus depending on ppu_a12!)
        a.imm(EOR_ZP, 0x02)            # 3
        a.imm(STA_ZP, 0x02)            # 3
        a.imm(EOR_IMM, 0x37 ^ k)       # 2
        a.abs(STA_ABSX, 0x6000)        # 5  (writes only if PRG RAM enabled!) (total 24)
        emit_delay_const(a, step - 24)

    # 2. Mid-line $2000 write (flips BG pattern half -> changes ppu_a12!) followed by $6000 read.
    for k in range(4):
        a.imm(LDA_ZP, 0x00)            # 3
        a.imm(EOR_IMM, 0x10 if (k & 1) else 0x08)  # 2
        a.imm(AND_IMM, 0x1B)           # 2
        a.imm(ORA_IMM, 0x80)           # 2
        a.abs(STA_ABS, 0x2000)         # 4
        a.abs(LDA_ABS, 0x6000)         # 4
        a.imm(EOR_ZP, 0x02)            # 3
        a.imm(STA_ZP, 0x02)            # 3  (total 23)
        emit_delay_const(a, step - 23)

    # 3. Mid-line $2001 (greyscale/emphasis), $2005, $2006, $2002, $2007 accesses.
    for mask in (0x1F, 0x5E, 0x9F, 0x1E):
        a.imm(LDA_IMM, mask)           # 2
        a.abs(STA_ABS, 0x2001)         # 4  (total 6)
        emit_delay_const(a, step - 6)

    for k in range(4):
        a.imm(LDA_ZP, 0x00)            # 3
        a.imm(EOR_IMM, k * 23)         # 2
        a.abs(STA_ABS, 0x2005)         # 4  (total 9)
        emit_delay_const(a, step - 9)

    for k in range(4):
        val_op = (0x20 | (k & 3)) if (k & 1) == 0 else (k * 17)
        a.imm(LDA_IMM, val_op)         # 2
        a.abs(STA_ABS, 0x2006)         # 4  (total 6)
        emit_delay_const(a, step - 6)

    for _ in range(3):
        a.abs(LDA_ABS, 0x2002)         # 4
        a.imm(EOR_ZP, 0x02)            # 3
        a.imm(STA_ZP, 0x02)            # 3  (total 10)
        emit_delay_const(a, step - 10)

    for _ in range(3):
        a.abs(LDA_ABS, 0x2007)         # 4
        a.imm(EOR_ZP, 0x02)            # 3
        a.imm(STA_ZP, 0x02)            # 3  (total 10)
        emit_delay_const(a, step - 10)

    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    prg = _noise(24576, 421) + bank  # 32 KiB PRG
    # NES 2.0 SNROM: mapper 1, 32 KiB PRG, 0 CHR ROM, 8 KiB PRG RAM (shift 7), 8 KiB CHR RAM (shift 7).
    return nes2_rom(prg, b"", mapper=1, submapper=0, prg_ram_shift=7, chr_ram_shift=7)


def build_mmc3_rom(region, submapper=0):
    """MMC3 (submapper 0) or Acclaim MC-ACC (submapper 3) ROM exercising:
    - Scanline IRQs enabled across the frame (firing live via CLI inside NMI).
    - Patterns in either half (PPUCTRL bits 3 and 4 cycled across all combinations).
    - Both 8x8 and 8x16 sprites mixing both pattern halves (odd/even tile indices) on the same
      lines, plus sprites in columns 248..255 and sprite 0 hit in columns 252..254.
    - Mid-line writes to $2000, $2001, $2005, $2006 (deliberately driving A12 high via $10xx
      and low via $20xx before dot 257!) and reads of $2002, $2007 swept +1 CPU cycle/frame."""
    a = Asm(0xE000)
    emit_delay_helpers(a)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(STA_ZP, 0x00)  # frame counter
    a.imm(STA_ZP, 0x02)  # $2002/$2007 checksum
    a.imm(STA_ZP, 0x04)  # IRQ counter
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    # Disable IRQ and set distinct CHR banks.
    a.abs(STA_ABS, 0xE000)
    for reg, bank_num in ((0, 0), (1, 2), (2, 4), (3, 5), (4, 6), (5, 7)):
        a.imm(LDA_IMM, reg)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_IMM, bank_num)
        a.abs(STA_ABS, 0x8001)

    emit_common_ppu_init(a, fill_chr_ram=False)

    # OAM:
    # - Sprite 0 at Y=23, tile=$02 (1-px left column), X=252..255 (in 8x16, tile $02 -> $0000).
    # - Band 1 (Y=31, lines 32..47): 8 sprites at X=248..255 with alternating odd/even tiles!
    # - Band 2 (Y=63, lines 64..79): 8 sprites mixing both halves (0,1,1,0,1,0,0,1 in 8x16).
    # - Band 3 (Y=111, lines 112..127): 8 sprites all odd tiles ($1000 half in 8x16).
    sprites = [(23, 0x02, 0x00, 252)]
    for i, tile in enumerate((0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08)):
        sprites.append((31, tile, (i & 3) | (0x20 if (i & 1) else 0), 248 + i))
    for i, tile in enumerate((0x10, 0x11, 0x13, 0x12, 0x15, 0x14, 0x16, 0x17)):
        sprites.append((63, tile, i & 3, 16 + i * 24))
    for i, tile in enumerate((0x21, 0x23, 0x25, 0x27, 0x29, 0x2B, 0x2D, 0x2F)):
        sprites.append((111, tile, (i & 3) | 0x40, 248 + i))
    emit_oam_sprites(a, sprites)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(CLI)
    emit_idle_sled(a)

    # ---- NMI ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.imm(INC_ZP, 0x00)

    # Write checksum $02 ^ IRQ count $04 into nametable row 0.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.imm(EOR_ZP, 0x04)
    a.abs(STA_ABS, 0x2007)

    # Cycle sprite 0 X across 252..255 and OAM DMA.
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x03)
    a.imm(ORA_IMM, 0xFC)
    a.abs(STA_ABS, 0x0203)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Cycle PPUCTRL across ALL 8 combinations of (SPR half, BG half, 8x8/8x16 sprites).
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x04)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x00)
    a.emit(ASL_A, ASL_A, ASL_A)
    a.imm(AND_IMM, 0x38)
    a.imm(ORA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Arm MMC3 / MC-ACC scanline IRQ with varying initial latch (1..16).
    a.abs(STA_ABS, 0xE000)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x0F)
    a.imm(ORA_IMM, 0x01)
    a.abs(STA_ABS, 0xC000)
    a.abs(STA_ABS, 0xC001)
    a.abs(STA_ABS, 0xE001)

    # Wait to visible line 8, enable IRQs live (CLI), then add exact `frame` cycles.
    emit_delay_const(a, _vblank_to_line(region, 8) - 700)
    a.emit(CLI)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    step = _step_cycles(region)

    # 1. Mid-line $2000 writes (toggles BG/SPR halves & 8x8/8x16 mid-line).
    for k in range(4):
        a.imm(LDA_ZP, 0x00)            # 3
        a.imm(EOR_IMM, 0x38 ^ (k * 8)) # 2
        a.imm(AND_IMM, 0x3B)           # 2
        a.imm(ORA_IMM, 0x80)           # 2
        a.abs(STA_ABS, 0x2000)         # 4  (total 13)
        emit_delay_const(a, step - 13)

    # 2. Mid-line $2001 writes (greyscale + emphasis).
    for mask in (0x1F, 0x3E, 0x9F, 0x1E):
        a.imm(LDA_IMM, mask)           # 2
        a.abs(STA_ABS, 0x2001)         # 4  (total 6)
        emit_delay_const(a, step - 6)

    # 3. Mid-line $2005 writes.
    for k in range(4):
        a.imm(LDA_ZP, 0x00)            # 3
        a.imm(EOR_IMM, k * 13)         # 2
        a.abs(STA_ABS, 0x2005)         # 4  (total 9)
        emit_delay_const(a, step - 9)

    # 4. Mid-line $2006 writes alternating A12=1 ($10xx) and A12=0 ($20xx) to test arbitrary
    #    (a12_last, a12_low_cycles) on entry to line::counted_late at dot 257!
    for k, hi in enumerate((0x10, 0x20, 0x10)):
        a.imm(LDA_IMM, hi)             # 2
        a.abs(STA_ABS, 0x2006)         # 4  (total 6)
        emit_delay_const(a, step - 6)
        a.imm(LDA_ZP, 0x00)            # 3
        a.imm(EOR_IMM, k * 29)         # 2
        a.abs(STA_ABS, 0x2006)         # 4  (total 9)
        emit_delay_const(a, step - 9)

    # 5. Mid-line $2002 reads.
    for _ in range(4):
        a.abs(LDA_ABS, 0x2002)         # 4
        a.imm(EOR_ZP, 0x02)            # 3
        a.imm(STA_ZP, 0x02)            # 3  (total 10)
        emit_delay_const(a, step - 10)

    # 6. Mid-line $2007 reads (drives v onto PPU bus, toggling A12 when v is in $1xxx!).
    for _ in range(4):
        a.abs(LDA_ABS, 0x2007)         # 4
        a.imm(EOR_ZP, 0x02)            # 3
        a.imm(STA_ZP, 0x02)            # 3  (total 10)
        emit_delay_const(a, step - 10)

    a.emit(SEI)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # ---- IRQ handler (MMC3 / MC-ACC) ----
    a.label("irq")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(STA_ABS, 0xE000)         # ack & disable
    a.imm(INC_ZP, 0x04)
    # Switch a CHR bank and scroll so any 1-dot IRQ drift changes the visible picture.
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x8000)
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x0F)
    a.abs(STA_ABS, 0x8001)
    a.imm(LDA_ZP, 0x04)
    a.emit(ASL_A, ASL_A)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    # Re-arm with latch 29 so several IRQs fire across the frame without storming.
    a.imm(LDA_IMM, 29)
    a.abs(STA_ABS, 0xC000)
    a.abs(STA_ABS, 0xC001)
    a.abs(STA_ABS, 0xE001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    prg = _noise(24576, 430 + submapper) + bank
    chr_data = _chr_with_edge_tiles(32768, 440 + submapper)
    return nes2_rom(prg, chr_data, mapper=4, submapper=submapper)


class Halves(unittest.TestCase):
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

    def _compare(self, rom, frames, *options):
        rom_path = self._path("halves.nes")
        with open(rom_path, "wb") as f:
            f.write(rom)
        opts = ("--frames", str(frames), *options)
        blocks = self._run_it(rom_path, "blocks", *opts)
        cycles = self._run_it(
            rom_path, "cycles", "--coverage", self._path("coverage.txt"), *opts,
        )
        self.assertEqual(blocks[1], cycles[1], "console state differs")
        self.assertEqual(blocks[2], cycles[2], "audio differs")
        self.assertEqual(blocks[0], cycles[0], "frame hashes differ")
        pictures = {part for part in blocks[0].split() if part.startswith(b"sha256=")}
        self.assertGreater(len(pictures), frames // 3)

    def test_nrom_full_line_sweep(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self._compare(build_nrom_sweep_rom(region), 120, "--region", region)

    def test_right_edge_pixels_and_sprite0_hit(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self._compare(build_right_edge_rom(region), 64, "--region", region)

    def test_mmc1_snrom_halves(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self._compare(build_mmc1_snrom_rom(region), 120, "--region", region)

    def test_mmc3_and_mcacc_halves(self):
        for submapper, name in ((0, "MMC3"), (3, "MC-ACC")):
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(board=name, region=region):
                    self._compare(build_mmc3_rom(region, submapper=submapper), 120, "--region", region)


if __name__ == "__main__":
    unittest.main()
