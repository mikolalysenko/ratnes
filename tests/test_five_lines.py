"""Fast-path vs single-cycle equivalence for multi-line MMC5 rendering
(`five::find`, `five::drawn`, `five::pass`, `lag::several_five`).

Exercises blocks (`quick`) against single cycles (`--coverage`) over synthetic MMC5 ROMs covering:
- Extended attributes (`$5104 = 1`) on and off (`$5104 = 0, 2, 3`) with `chr_hi` (`$5130 = 0..3`).
- Every nametable source (`$5105`: CIRAM A, CIRAM B, ExRAM, Fill) and fill mode (`$5106`, `$5107`)
  with several tiles and colours.
- 8x8 and 8x16 sprites across CHR modes `$5101 = 0..3` with distinct banks for sprites
  (`$5120-$5127`) and background (`$5128-$512B`), written in either order, plus sprite 0 hits and
  0/1/7/8/9 sprites per line.
- Pattern ROM sizes of 128 KiB and 1 MiB.
- Scanline interrupts at every line `0..12`, `100`, `239`, and `240`, disabled and read back
  through `$5204`, asked for while masked by `SEI` (both unanswered and answered later at `CLI`),
  and re-armed inside the IRQ handler.
- Scroll positions with coarse Y 28..31 (mistake #1: attribute-row tile fetches under extended
  attributes with ExRAM/fill nametables) and `v & 0x3FF == 0x3FF` (mistake #2: `nt_addr == at_addr`
  double-triggering scanline detection).
- Mid-picture writes to `$5104`, `$5105`, `$5113-$5117`, `$5120-$512B`, `$5130`, `$5203`, and
  ExRAM (`$5C00-$5FFF`).
- Vertical split (`$5200-$5202`) switched on and off, both per-frame and mid-picture.
- Regions: NTSC, PAL, and Dendy.

Compares every frame's picture hash, the full canonical console state, the audio output, the exact
in-frame IRQ cycle/PC log, and logged `$5204` status readings.

References:
- https://www.nesdev.org/wiki/MMC5
- https://www.nesdev.org/wiki/MMC5#Scanline_Detection_and_Scanline_IRQ
- https://www.nesdev.org/wiki/MMC5#Extended_attribute_mode
- https://www.nesdev.org/wiki/MMC5#Vertical_Split_Mode_.28.245200.29
- https://www.nesdev.org/wiki/PPU_rendering#Line-by-line_timing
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
    """Pattern ROM of `size` bytes where every 1 KiB bank carries distinct opaque tile patterns
    (dependent on the full 10-bit bank index) and tile 0 of every 4 KiB bank is solid $FF for
    reliable sprite 0 hits."""
    rng = random.Random(seed)
    banks = size // 1024
    out = bytearray(size)
    # Generate a base 1 KiB pattern and vary each bank with a bank-dependent mask/rotation so all
    # 1024 banks in a 1 MiB ROM produce visibly distinct tiles while remaining fast to construct.
    base = rng.getrandbits(8 * 1024).to_bytes(1024, "little")
    for bank in range(banks):
        lo = ((bank * 53 + 17) ^ ((bank >> 4) * 31)) & 0xFF
        hi = ((bank * 97 + 7) ^ ((bank >> 6) * 73)) & 0xFF
        off = bank * 1024
        for i in range(1024):
            val = base[(i + bank * 7) & 1023] ^ (lo if (i & 1) == 0 else hi)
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

    def finish(self, size, nmi_label, reset_label, irq_label, tag_byte=0x77):
        for kind, pos, name in self.fixups:
            target = self.labels[name]
            if kind == "abs":
                self.buf[pos] = target & 0xFF
                self.buf[pos + 1] = (target >> 8) & 0xFF
            else:
                delta = target - (self.base + pos + 1)
                assert -128 <= delta <= 127, f"branch to {name} out of range: {delta}"
                self.buf[pos] = delta & 0xFF
        assert len(self.buf) <= size - 7, f"code too large: {len(self.buf)}"
        self.buf.extend(b"\xEA" * (size - 7 - len(self.buf)))
        # $FFF9 holds `tag_byte` so mid-picture $5117 switching between bank 6 and bank 7 is observable.
        self.buf.append(tag_byte & 0xFF)
        for name in (nmi_label, reset_label, irq_label):
            addr = self.labels[name]
            self.buf.extend((addr & 0xFF, (addr >> 8) & 0xFF))
        return bytes(self.buf)


# 6502 opcodes.
LDA_IMM, LDX_IMM, LDY_IMM = 0xA9, 0xA2, 0xA0
LDA_ZP, LDX_ZP, LDY_ZP = 0xA5, 0xA6, 0xA4
STA_ZP, STX_ZP, STY_ZP = 0x85, 0x86, 0x84
INC_ZP, DEC_ZP = 0xE6, 0xC6
LDA_ABS, STA_ABS, BIT_ABS = 0xAD, 0x8D, 0x2C
LDA_ABSX, STA_ABSX, STA_ABSY = 0xBD, 0x9D, 0x99
AND_IMM, ORA_IMM, EOR_IMM, EOR_ABS, CMP_IMM, ADC_IMM = 0x29, 0x09, 0x49, 0x4D, 0xC9, 0x69
TAX, TXA, TAY, TYA, TSX, TXS = 0xAA, 0x8A, 0xA8, 0x98, 0xBA, 0x9A
INX, DEX, INY, DEY, NOP = 0xE8, 0xCA, 0xC8, 0x88, 0xEA
PHA, PLA, SEI, CLI, CLD, CLC = 0x48, 0x68, 0x78, 0x58, 0xD8, 0x18
JMP_ABS, JSR, RTS, RTI = 0x4C, 0x20, 0x60, 0x40
BPL, BMI, BNE, BEQ, BCC = 0x10, 0x30, 0xD0, 0xF0, 0x90

# PPUCTRL bit helpers (NMI always on = $80).
CTRL_NMI = 0x80
CTRL_SPR_HI = 0x08
CTRL_BG_HI = 0x10
CTRL_TALL = 0x20

# Per-frame mode flags.
M_SEI_FRAME = 0x01      # Keep CPU I=1 across entire frame (IRQ pending, unanswered)
M_SEI_MID_CLI = 0x02    # Wait ~45 lines with I=1, then CLI to answer pending IRQ
M_READ_5204 = 0x04      # Wait ~120 lines, read $5204 and log to RAM
M_IRQ_REARM = 0x08      # Inside first IRQ of frame, re-arm $5203 += 20 for a second IRQ
M_MID_REGS = 0x10       # Wait ~50 lines, write $5104/$5105/$5113-$5117/$5120-$512B/$5130/$5203/ExRAM
M_MID_SPLIT_ON = 0x20   # Start frame split off, wait ~45 lines, switch split on ($5200=$88)
M_MID_SPLIT_OFF = 0x40  # Start frame split on, wait ~45 lines, switch split off ($5200=$00)
M_B_FIRST = 0x80        # Write $5128-$512B (Set B) BEFORE $5120-$5127 (Set A)

# OAM sprite bands: 0, 1 (sprite 0 hit), 7, 8, and 9 (overflow) sprites on a line.
BAND_SPRITES = [
    (20, 0x00, 0x00, 24),
    (52, 0x02, 0x00, 16), (52, 0x03, 0x01, 32), (52, 0x04, 0x02, 48), (52, 0x05, 0x03, 64),
    (52, 0x06, 0x40, 80), (52, 0x07, 0x81, 96), (52, 0x08, 0xC2, 112),
    (84, 0x11, 0x00, 12), (84, 0x10, 0x01, 28), (84, 0x13, 0x02, 44), (84, 0x12, 0x03, 60),
    (84, 0x15, 0x00, 76), (84, 0x14, 0x01, 92), (84, 0x17, 0x02, 108), (84, 0x16, 0x03, 124),
    (116, 0x20, 0x00, 8), (116, 0x21, 0x01, 24), (116, 0x22, 0x02, 40), (116, 0x23, 0x03, 56),
    (116, 0x24, 0x00, 72), (116, 0x25, 0x01, 88), (116, 0x26, 0x02, 104), (116, 0x27, 0x03, 120),
    (116, 0x28, 0x00, 136),
]


def frame_cfg(**kw):
    """Creates a per-frame configuration dict with sensible defaults."""
    cfg = {
        "ctrl": CTRL_NMI | CTRL_SPR_HI,
        "exram_mode": 0,
        "nt_map": 0x44,       # vertical mirroring: CIRAM A, B, A, B
        "fill_tile": 0x15,
        "fill_color": 1,
        "chr_mode": 3,        # 1 KiB CHR banks
        "chr_hi": 0,
        "bank_a": 0,
        "bank_b": 16,
        "irq_line": 0,
        "irq_en": 0x00,
        "split_mode": 0x00,
        "split_scroll": 0x00,
        "split_bank": 0x00,
        "scroll_x": 0,
        "scroll_y": 0,
        "vram_hi": 0xFF,      # 0xFF => use $2005 only; otherwise write $2006=(vram_hi, vram_lo)
        "vram_lo": 0x00,
        "mode": 0,
    }
    cfg.update(kw)
    return cfg


def build_mmc5_rom(schedule, chr_size=131072, seed=1):
    """Builds a synthetic 64 KiB PRG + 64 KiB PRG-RAM + `chr_size` CHR MMC5 ROM driven by `schedule`.

    RAM map ($0000..$07FF):
    - $00: NMI frame counter
    - $01: total IRQ count (mod 256)
    - $02: IRQ log cursor (clamped at 255)
    - $03: IRQs answered in current frame
    - $04: $5204 read log cursor (clamped at 63)
    - $05: current schedule index
    - $06: current frame mode flags
    - $07: current $5203 value
    - $08: PRG-RAM / PRG-ROM mid-picture readback checksum
    - $09: NMI flag (set in NMI, cleared by main loop)
    - $10, $11: 16-bit constant-15-cycle idle tick counter (reset at end of NMI)
    - $0200..$02FF: OAM DMA buffer
    - $0300..$03FF: logged frame number for each IRQ
    - $0400..$04FF: logged $10 (idle counter lo) for each IRQ
    - $0500..$05FF: logged $11 (idle counter hi) for each IRQ
    - $0600..$06FF: logged stacked return PCL for each IRQ
    - $0700..$077F: logged stacked return PCH for first 128 IRQs
    - $0780..$07BF: logged $5204 status bytes (first 64 reads: NMI + mid-frame)
    - $07C0..$07FF: PPUSTATUS ($2002) sampled at NMI entry for frames 1..63
    """
    n = len(schedule)
    assert 1 <= n <= 48
    a = Asm(0xE000)

    # Pure-RAM delay: ~5*X + 12 cycles (no PPU or cart access -> enters `several_five`).
    a.label("delay_x")
    a.emit(DEX)
    a.br(BNE, "delay_x")
    a.emit(RTS)

    # Pure-RAM delay of Y * 1,280 cycles (~11.3 NTSC / ~12 PAL lines per Y).
    a.label("delay_y_pages")
    a.imm(LDX_IMM, 0x00)
    a.abs_label(JSR, "delay_x")
    a.emit(DEY)
    a.br(BNE, "delay_y_pages")
    a.emit(RTS)

    # Helper: write Set A ($5120-$5127) with base bank in A.
    a.label("write_set_a")
    for slot in range(8):
        a.abs(STA_ABS, 0x5120 + slot)
        if slot < 7:
            a.emit(CLC)
            a.imm(ADC_IMM, 3)
    a.emit(RTS)

    # Helper: write Set B ($5128-$512B) with base bank in A.
    a.label("write_set_b")
    for slot in range(4):
        a.abs(STA_ABS, 0x5128 + slot)
        if slot < 3:
            a.emit(CLC)
            a.imm(ADC_IMM, 5)
    a.emit(RTS)

    # Helper: log A into $0780,X ($5204 log, capped at 63). Clobbers X.
    a.label("log_5204")
    a.emit(PHA)
    a.imm(LDX_ZP, 0x04)
    a.emit(TXA)
    a.imm(CMP_IMM, 64)
    a.br(BCC, "log_5204_store")
    a.emit(PLA, RTS)
    a.label("log_5204_store")
    a.emit(PLA)
    a.abs(STA_ABSX, 0x0780)
    a.imm(INC_ZP, 0x04)
    a.emit(RTS)

    # ---- Reset ----
    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xDF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.abs(STA_ABS, 0x5204)  # disable MMC5 IRQ
    a.abs(STA_ABS, 0x5200)  # disable split
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)  # inhibit APU frame IRQ

    # Initialize PRG mode 3 (four 8 KiB banks), unlock PRG-RAM, map ROM/RAM banks.
    a.imm(LDA_IMM, 0x03)
    a.abs(STA_ABS, 0x5100)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x5102)
    a.imm(LDA_IMM, 0x01)
    a.abs(STA_ABS, 0x5103)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x5113)  # PRG-RAM bank 0 at $6000
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x5114)  # PRG-ROM bank 0 at $8000
    a.imm(LDA_IMM, 0x81)
    a.abs(STA_ABS, 0x5115)  # PRG-ROM bank 1 at $A000
    a.imm(LDA_IMM, 0x82)
    a.abs(STA_ABS, 0x5116)  # PRG-ROM bank 2 at $C000
    a.imm(LDA_IMM, 0x87)
    a.abs(STA_ABS, 0x5117)  # PRG-ROM bank 7 at $E000

    # Zero zero-page and log pages ($0300..$07FF).
    a.imm(LDA_IMM, 0x00)
    a.imm(LDX_IMM, 0x00)
    a.label("zero_ram")
    a.abs(STA_ABSX, 0x0300)
    a.abs(STA_ABSX, 0x0400)
    a.abs(STA_ABSX, 0x0500)
    a.abs(STA_ABSX, 0x0600)
    a.abs(STA_ABSX, 0x0700)
    a.emit(INX)
    a.br(BNE, "zero_ram")
    for zp in range(0x14):
        a.imm(STA_ZP, zp)

    # Wait 2 VBlanks for PPU warm-up.
    for w in ("vbl1", "vbl2"):
        a.label(w)
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, w)

    # Put ExRAM in mode 2 (CPU R/W anytime) to fill $5C00..$5FFF with distinct tile banks & palettes.
    # Crucially, $5FC0..$5FFF gets non-zero upper-2-bit palettes (1, 2, 3) distinct from tile bytes
    # and fill_tile so mistake #1 (attribute-row own_byte substitution) produces starkly different tiles!
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x5104)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_exram")
    # $5C00..$5CFF: palette 1 ($40) | bank (X & $3F)
    a.emit(TXA)
    a.imm(AND_IMM, 0x3F)
    a.imm(ORA_IMM, 0x40)
    a.abs(STA_ABSX, 0x5C00)
    # $5D00..$5DFF: palette 2 ($80) | ((X ^ $15) & $3F)
    a.emit(TXA)
    a.imm(EOR_IMM, 0x15)
    a.imm(AND_IMM, 0x3F)
    a.imm(ORA_IMM, 0x80)
    a.abs(STA_ABSX, 0x5D00)
    # $5E00..$5EFF: palette 3 ($C0) | ((X ^ $2A) & $3F)
    a.emit(TXA)
    a.imm(EOR_IMM, 0x2A)
    a.imm(AND_IMM, 0x3F)
    a.imm(ORA_IMM, 0xC0)
    a.abs(STA_ABSX, 0x5E00)
    # $5F00..$5FFF: cycling palettes 1..3 in upper 2 bits and distinct low 6 bits (covers $5FC0..$5FFF!)
    a.emit(TXA)
    a.imm(EOR_IMM, 0x37)
    a.imm(ORA_IMM, 0x40)
    a.abs(STA_ABSX, 0x5F00)
    a.emit(INX)
    a.br(BNE, "fill_exram")

    # Seed PRG-RAM banks 0..3 with distinct marker bytes at $6010 so mid-picture $5113-$5116 reads vary.
    for b in range(4):
        a.imm(LDA_IMM, b)
        a.abs(STA_ABS, 0x5113)
        a.imm(LDA_IMM, 0xA0 + b * 0x11)
        a.abs(STA_ABS, 0x6010)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x5113)

    # Map CIRAM A to NT0 ($2000) and CIRAM B to NT1 ($2400) and fill both with varied tiles/attrs.
    a.imm(LDA_IMM, 0x44)
    a.abs(STA_ABS, 0x5105)
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x08)  # 8 pages = 2 KiB ($2000..$27FF)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_ciram")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x13)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_ciram")
    a.emit(DEY)
    a.br(BNE, "fill_ciram")

    # Place solid tile 0 near row 2..4 of CIRAM A ($2040..$20BF) for guaranteed sprite 0 hits.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.imm(LDX_IMM, 0x80)
    a.label("fill_hit_band")
    a.abs(STA_ABS, 0x2007)
    a.emit(DEX)
    a.br(BNE, "fill_hit_band")

    # Fill palettes ($3F00..$3F1F) with distinct visible colours.
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    for i in range(32):
        a.imm(LDA_IMM, ((i * 3 + 1) & 0x3F))
        a.abs(STA_ABS, 0x2007)

    # Populate OAM shadow buffer at $0200..$02FF.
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

    # Start NMI on frame 1 (wait for next VBlank so frame 1 enters cleanly at VBlank).
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_IMM, CTRL_NMI)
    a.abs(STA_ABS, 0x2000)

    # ---- Main loop ----
    a.label("main_wait_nmi")
    a.imm(LDA_ZP, 0x09)
    a.br(BEQ, "main_wait_nmi")
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x09)

    # Dispatch frame mode (`$06`).
    a.imm(LDA_ZP, 0x06)
    a.imm(AND_IMM, M_SEI_FRAME)
    a.br(BEQ, "chk_sei_mid")
    a.emit(SEI)
    a.abs_label(JMP_ABS, "idle_loop")

    a.label("chk_sei_mid")
    a.imm(LDA_ZP, 0x06)
    a.imm(AND_IMM, M_SEI_MID_CLI)
    a.br(BEQ, "chk_read_5204")
    a.emit(SEI)
    a.imm(LDY_IMM, 0x0A)  # ~12,920 cycles (line ~58 PAL / ~70 Dendy / ~100 NTSC) with IRQ masked
    a.abs_label(JSR, "delay_y_pages")
    a.emit(CLI)
    a.abs_label(JMP_ABS, "idle_loop")

    a.label("chk_read_5204")
    a.imm(LDA_ZP, 0x06)
    a.imm(AND_IMM, M_READ_5204)
    a.br(BEQ, "chk_mid_regs")
    a.emit(CLI)
    a.imm(LDY_IMM, 0x0B)  # ~14,212 cycles (line ~70 PAL / ~81 Dendy / ~112 NTSC: past line 40!)
    a.abs_label(JSR, "delay_y_pages")
    a.abs(LDA_ABS, 0x5204)
    a.abs_label(JSR, "log_5204")
    a.abs_label(JMP_ABS, "idle_loop")

    a.label("chk_mid_regs")
    a.imm(LDA_ZP, 0x06)
    a.imm(AND_IMM, M_MID_REGS)
    a.br(BNE, "do_mid_regs")
    a.abs_label(JMP_ABS, "chk_mid_split_on")
    a.label("do_mid_regs")
    a.emit(CLI)
    a.imm(LDY_IMM, 0x0A)  # ~12,920 cycles -> line 58 PAL / 70 Dendy / 100 NTSC (mid-picture!)
    a.abs_label(JSR, "delay_y_pages")
    # Mid-picture writes to $5104, $5105, $5113-$5117, $5130, $5120-$512B, $5203, and ExRAM $5C00-$5FFF!
    a.imm(LDA_ZP, 0x05)   # frame schedule index for variation
    a.imm(AND_IMM, 0x01)
    a.imm(EOR_IMM, 0x01)  # toggle ExRAM mode 0 <-> 1 mid-picture
    a.abs(STA_ABS, 0x5104)
    a.imm(LDA_IMM, 0xE4)  # CIRAM A, B, ExRAM, Fill mid-picture
    a.abs(STA_ABS, 0x5105)
    # PRG-RAM & PRG-ROM banking ($5113..$5117), reading each window into checksum `$08`.
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x5113)  # $6000 -> PRG-RAM bank 2
    a.imm(LDA_IMM, 0x01)
    a.abs(STA_ABS, 0x5114)  # $8000 -> PRG-RAM bank 1
    a.imm(LDA_IMM, 0x83)
    a.abs(STA_ABS, 0x5115)  # $A000 -> PRG-ROM bank 3
    a.imm(LDA_IMM, 0x84)
    a.abs(STA_ABS, 0x5116)  # $C000 -> PRG-ROM bank 4
    a.imm(LDA_IMM, 0x86)
    a.abs(STA_ABS, 0x5117)  # $E000 -> PRG-ROM bank 6 (identical code, tag $66 at $FFF9)
    a.abs(LDA_ABS, 0xFFF9)
    a.imm(STA_ZP, 0x0A)     # deterministic witness: must be $66
    a.imm(LDA_ZP, 0x08)
    a.abs(EOR_ABS, 0x6010)
    a.abs(EOR_ABS, 0x8010)
    a.abs(EOR_ABS, 0xA010)
    a.abs(EOR_ABS, 0xC010)
    a.abs(EOR_ABS, 0xFFF9)
    a.imm(STA_ZP, 0x08)
    a.abs(STA_ABS, 0x6010)  # write PRG-RAM mid-picture
    a.imm(LDA_IMM, 0x87)
    a.abs(STA_ABS, 0x5117)  # switch back to bank 7 (tag $77)
    a.abs(LDA_ABS, 0xFFF9)
    a.imm(STA_ZP, 0x0B)     # deterministic witness: must be $77
    a.imm(LDA_ZP, 0x08)
    a.abs(EOR_ABS, 0xFFF9)
    a.imm(STA_ZP, 0x08)
    # Restore $5114..$5116 to ROM banks 0..2.
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x5114)
    a.imm(LDA_IMM, 0x81)
    a.abs(STA_ABS, 0x5115)
    a.imm(LDA_IMM, 0x82)
    a.abs(STA_ABS, 0x5116)
    # Upper CHR bits ($5130) and CHR banks ($5120-$512B) mid-picture.
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x5130)
    a.imm(LDA_IMM, 0x20)
    a.abs_label(JSR, "write_set_a")
    a.imm(LDA_IMM, 0x35)
    a.abs_label(JSR, "write_set_b")
    # Update ExRAM mid-picture (active in_frame so mode 0/1 accepts writes!).
    a.imm(LDA_IMM, 0x9B)
    a.abs(STA_ABS, 0x5C80)
    a.abs(STA_ABS, 0x5D40)
    a.abs(STA_ABS, 0x5E20)
    a.abs(STA_ABS, 0x5F10)
    # Update IRQ target ($5203) mid-picture (re-targets line 140, ahead on all 3 regions!).
    a.imm(LDA_IMM, 140)
    a.abs(STA_ABS, 0x5203)
    a.abs_label(JMP_ABS, "idle_loop")

    a.label("chk_mid_split_on")
    a.imm(LDA_ZP, 0x06)
    a.imm(AND_IMM, M_MID_SPLIT_ON)
    a.br(BEQ, "chk_mid_split_off")
    a.emit(CLI)
    a.imm(LDY_IMM, 0x0A)  # ~58..100 lines with split OFF (fast path `several_five`)
    a.abs_label(JSR, "delay_y_pages")
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x5201)
    a.imm(LDA_IMM, 0x05)
    a.abs(STA_ABS, 0x5202)
    a.imm(LDA_IMM, 0x8A)  # turn vertical split ON mid-picture (left, threshold 10)
    a.abs(STA_ABS, 0x5200)
    a.abs_label(JMP_ABS, "idle_loop")

    a.label("chk_mid_split_off")
    a.imm(LDA_ZP, 0x06)
    a.imm(AND_IMM, M_MID_SPLIT_OFF)
    a.br(BEQ, "normal_frame")
    a.emit(CLI)
    a.imm(LDY_IMM, 0x0A)  # ~58..100 lines with split ON
    a.abs_label(JSR, "delay_y_pages")
    a.imm(LDA_IMM, 0x00)  # turn vertical split OFF mid-picture -> `several_five` resumes!
    a.abs(STA_ABS, 0x5200)
    a.abs_label(JMP_ABS, "idle_loop")

    a.label("normal_frame")
    a.emit(CLI)

    # Pure-RAM constant-15-cycle idle tick loop (0 PPU/cart touches -> long `several_five` runs).
    a.label("idle_loop")
    a.imm(INC_ZP, 0x10)         # 5 cycles
    a.br(BNE, "idle_no_carry")  # 3 if taken, 2 if not
    a.imm(INC_ZP, 0x11)         # 5
    a.br(BNE, "idle_check")     # 3
    a.label("idle_no_carry")
    a.emit(NOP, NOP)            # 4
    a.label("idle_check")
    a.imm(LDA_ZP, 0x09)         # 3
    a.br(BEQ, "idle_loop")      # 3 (total ~15 cycles per iteration)
    a.abs_label(JMP_ABS, "main_wait_nmi")

    # ---- NMI handler ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)

    # Sample $2002 at NMI entry and store into $07C0,X for frames < 64.
    a.abs(LDA_ABS, 0x2002)
    a.emit(PHA)
    a.imm(LDX_ZP, 0x00)
    a.emit(TXA)
    a.imm(CMP_IMM, 64)
    a.br(BCC, "nmi_save_2002")
    a.emit(PLA)
    a.abs_label(JMP_ABS, "nmi_after_2002")
    a.label("nmi_save_2002")
    a.emit(PLA)
    a.abs(STA_ABSX, 0x07C0)
    a.label("nmi_after_2002")

    # Read $5204 and log it (captures pending flag from previous frame & clears IRQ).
    a.abs(LDA_ABS, 0x5204)
    a.abs_label(JSR, "log_5204")

    # Disable IRQ and rendering during VBlank setup, then OAM DMA.
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x5204)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Increment frame counter ($00) and pick schedule index Y = ($00 - 1) mod n (clamped).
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
    a.imm(STY_ZP, 0x05)

    # Load mode ($06) and configure MMC5 registers for this frame (X = schedule index).
    a.emit(TYA, TAX)
    a.abs_label(LDA_ABSX, "tbl_mode")
    a.imm(STA_ZP, 0x06)

    # Write $2000 first so MMC5 snoops 8x8 vs 8x16 BEFORE CHR bank writes!
    a.abs_label(LDA_ABSX, "tbl_ctrl")
    a.imm(STA_ZP, 0x07)
    a.abs(STA_ABS, 0x2000)

    # CHR mode ($5101) and upper CHR bits ($5130).
    a.abs_label(LDA_ABSX, "tbl_chr_mode")
    a.abs(STA_ABS, 0x5101)
    a.abs_label(LDA_ABSX, "tbl_chr_hi")
    a.abs(STA_ABS, 0x5130)

    # Write CHR Set A ($5120-$5127) and Set B ($5128-$512B) in either order (`M_B_FIRST`).
    a.imm(LDA_ZP, 0x06)
    a.imm(AND_IMM, M_B_FIRST)
    a.br(BNE, "chr_b_first")
    a.abs_label(LDA_ABSX, "tbl_bank_a")
    a.abs_label(JSR, "write_set_a")
    a.abs_label(LDA_ABSX, "tbl_bank_b")
    a.abs_label(JSR, "write_set_b")
    a.abs_label(JMP_ABS, "chr_done")
    a.label("chr_b_first")
    a.abs_label(LDA_ABSX, "tbl_bank_b")
    a.abs_label(JSR, "write_set_b")
    a.abs_label(LDA_ABSX, "tbl_bank_a")
    a.abs_label(JSR, "write_set_a")
    a.label("chr_done")

    # ExRAM mode ($5104), nametable map ($5105), fill tile ($5106), fill color ($5107).
    a.abs_label(LDA_ABSX, "tbl_exram")
    a.abs(STA_ABS, 0x5104)
    a.abs_label(LDA_ABSX, "tbl_nt_map")
    a.abs(STA_ABS, 0x5105)
    a.abs_label(LDA_ABSX, "tbl_fill_tile")
    a.abs(STA_ABS, 0x5106)
    a.abs_label(LDA_ABSX, "tbl_fill_color")
    a.abs(STA_ABS, 0x5107)

    # Vertical split registers ($5200-$5202).
    a.abs_label(LDA_ABSX, "tbl_split_scroll")
    a.abs(STA_ABS, 0x5201)
    a.abs_label(LDA_ABSX, "tbl_split_bank")
    a.abs(STA_ABS, 0x5202)
    a.abs_label(LDA_ABSX, "tbl_split_mode")
    a.abs(STA_ABS, 0x5200)

    # Scanline IRQ compare ($5203) and enable ($5204).
    a.abs_label(LDA_ABSX, "tbl_irq_line")
    a.imm(STA_ZP, 0x07)
    a.abs(STA_ABS, 0x5203)
    a.abs_label(LDA_ABSX, "tbl_irq_en")
    a.abs(STA_ABS, 0x5204)

    # Scroll ($2005) and optional direct VRAM address ($2006) for coarse Y 28..31 / $03FD.
    a.abs(BIT_ABS, 0x2002)
    a.abs_label(LDA_ABSX, "tbl_scroll_x")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_scroll_y")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_vram_hi")
    a.imm(CMP_IMM, 0xFF)
    a.br(BEQ, "no_vram_addr")
    a.abs(STA_ABS, 0x2006)
    a.abs_label(LDA_ABSX, "tbl_vram_lo")
    a.abs(STA_ABS, 0x2006)
    a.label("no_vram_addr")

    # Enable rendering ($2001 = $1E: BG + sprites + left 8px).
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Reset per-frame IRQ count and 16-bit idle counter, signal main loop.
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x03)
    a.imm(STA_ZP, 0x10)
    a.imm(STA_ZP, 0x11)
    a.imm(LDA_IMM, 0x01)
    a.imm(STA_ZP, 0x09)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # ---- IRQ handler ----
    a.label("irq")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    # Read $5204 to acknowledge IRQ (clears bit 7) and log it.
    a.abs(LDA_ABS, 0x5204)
    a.abs_label(JSR, "log_5204")

    # Log (frame, $10, $11, stacked PCL, stacked PCH).
    # Stack right now: [SP+1]=Y, [SP+2]=X, [SP+3]=A, [SP+4]=P, [SP+5]=PCL, [SP+6]=PCH.
    a.imm(INC_ZP, 0x01)
    a.imm(INC_ZP, 0x03)
    a.imm(LDY_ZP, 0x02)
    a.emit(TYA)
    a.imm(CMP_IMM, 0xFF)
    a.br(BEQ, "irq_no_log")
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABSY, 0x0300)
    a.imm(LDA_ZP, 0x10)
    a.abs(STA_ABSY, 0x0400)
    a.imm(LDA_ZP, 0x11)
    a.abs(STA_ABSY, 0x0500)
    a.emit(TSX)
    a.abs(LDA_ABSX, 0x0105)
    a.abs(STA_ABSY, 0x0600)
    a.emit(TYA)
    a.imm(CMP_IMM, 0x80)
    a.br(BCC, "irq_log_pch")
    a.abs_label(JMP_ABS, "irq_bump")
    a.label("irq_log_pch")
    a.abs(LDA_ABSX, 0x0106)
    a.abs(STA_ABSY, 0x0700)
    a.label("irq_bump")
    a.imm(INC_ZP, 0x02)
    a.label("irq_no_log")

    # Make a visible bank change inside the IRQ handler (changes CHR bank + scroll) and optionally re-arm.
    a.imm(LDA_ZP, 0x05)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x40)
    a.abs(STA_ABS, 0x5128)
    a.imm(LDA_ZP, 0x06)
    a.imm(AND_IMM, M_IRQ_REARM)
    a.br(BEQ, "irq_done")
    a.imm(LDA_ZP, 0x03)
    a.imm(CMP_IMM, 0x01)
    a.br(BNE, "irq_done")
    a.imm(LDA_ZP, 0x07)
    a.emit(CLC)
    a.imm(ADC_IMM, 20)
    a.abs(STA_ABS, 0x5203)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x5204)
    a.label("irq_done")
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # ---- Schedule data tables ----
    a.data("tbl_ctrl", [c["ctrl"] for c in schedule])
    a.data("tbl_exram", [c["exram_mode"] for c in schedule])
    a.data("tbl_nt_map", [c["nt_map"] for c in schedule])
    a.data("tbl_fill_tile", [c["fill_tile"] for c in schedule])
    a.data("tbl_fill_color", [c["fill_color"] for c in schedule])
    a.data("tbl_chr_mode", [c["chr_mode"] for c in schedule])
    a.data("tbl_chr_hi", [c["chr_hi"] for c in schedule])
    a.data("tbl_bank_a", [c["bank_a"] for c in schedule])
    a.data("tbl_bank_b", [c["bank_b"] for c in schedule])
    a.data("tbl_irq_line", [c["irq_line"] for c in schedule])
    a.data("tbl_irq_en", [c["irq_en"] for c in schedule])
    a.data("tbl_split_mode", [c["split_mode"] for c in schedule])
    a.data("tbl_split_scroll", [c["split_scroll"] for c in schedule])
    a.data("tbl_split_bank", [c["split_bank"] for c in schedule])
    a.data("tbl_scroll_x", [c["scroll_x"] for c in schedule])
    a.data("tbl_scroll_y", [c["scroll_y"] for c in schedule])
    a.data("tbl_vram_hi", [c["vram_hi"] for c in schedule])
    a.data("tbl_vram_lo", [c["vram_lo"] for c in schedule])
    a.data("tbl_mode", [c["mode"] for c in schedule])

    # Build 64 KiB PRG ROM: banks 0..5 random data, bank 6 code (tag $66), bank 7 code (tag $77).
    code_bank6 = a.finish(8192, "nmi", "reset", "irq", tag_byte=0x66)
    # Re-create bank 7 with tag $77 by swapping the 1 byte at offset 8185 ($FFF9).
    code_bank7 = code_bank6[:-7] + bytes([0x77]) + code_bank6[-6:]
    prg = b"".join(_noise(8192, seed + i) for i in range(6)) + code_bank6 + code_bank7
    chr_data = _tagged_chr(chr_size, seed + 100)
    # NES 2.0 mapper 5, 64 KiB PRG-RAM (shift 10 => 64 << 10 = 65536).
    return nes2(prg, chr_data, mapper=5, submapper=0, prg_ram_shift=10)


def _extract_ram(state_bytes):
    """Extracts the 2048-byte NES CPU RAM slice from a canonical `RNST` savestate."""
    assert state_bytes[0:4] == b"RNST", f"bad savestate magic: {state_bytes[0:4]!r}"
    assert state_bytes[6:10] == b"CONS", f"expected CONS section, got {state_bytes[6:10]!r}"
    return state_bytes[55 : 55 + 2048]


def _extract_irqs(ram):
    total = ram[0x01]
    logged = ram[0x02]
    entries = []
    for i in range(logged):
        entries.append((
            ram[0x300 + i],
            ram[0x400 + i],
            ram[0x500 + i],
            ram[0x600 + i],
            ram[0x700 + i] if i < 128 else None,
        ))
    return total, entries


def _extract_5204(ram):
    count = ram[0x04]
    return list(ram[0x780 : 0x780 + count])


def _extract_2002(ram, frames):
    return list(ram[0x7C1 : 0x7C0 + min(frames, 63)])


class FiveLinesTests(unittest.TestCase):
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

    def _compare(
        self, rom, frames, *options,
        min_irqs=0, min_nmi_frames=1,
        expect_zero_irq_frames=(), expect_sprite0_hit=False, expect_overflow=False,
    ):
        rom_path = self._path("five.nes")
        with open(rom_path, "wb") as f:
            f.write(rom)
        opts = ("--frames", str(frames), *options)
        blocks = self._run_it(rom_path, "blocks", *opts)
        cycles = self._run_it(
            rom_path, "cycles", "--coverage", self._path("coverage.txt"), *opts,
        )
        blocks_ram = _extract_ram(blocks[1])
        cycles_ram = _extract_ram(cycles[1])
        blocks_total, blocks_irqs = _extract_irqs(blocks_ram)
        cycles_total, cycles_irqs = _extract_irqs(cycles_ram)

        self.assertEqual(blocks_irqs, cycles_irqs, "IRQ cycle/PC log differs between blocks and cycles")
        self.assertEqual(blocks_total, cycles_total, "total IRQ count differs")
        self.assertEqual(_extract_5204(blocks_ram), _extract_5204(cycles_ram), "$5204 log differs")
        self.assertEqual(blocks[1], cycles[1], "console state differs")
        self.assertEqual(blocks[2], cycles[2], "audio differs")
        self.assertEqual(blocks[0], cycles[0], "frame picture hashes differ")

        pictures = {part for part in blocks[0].split() if part.startswith(b"sha256=")}
        self.assertGreater(len(pictures), 2, "expected distinct rendered pictures")
        self.assertGreaterEqual(
            blocks_ram[0x00], min_nmi_frames,
            f"too few NMI frames ({blocks_ram[0x00]} < {min_nmi_frames})",
        )
        self.assertGreaterEqual(blocks_total, min_irqs, "expected IRQs to fire")

        irq_frames = {entry[0] for entry in blocks_irqs}
        for quiet_frame in expect_zero_irq_frames:
            self.assertNotIn(quiet_frame, irq_frames, f"expected no IRQ answered in frame {quiet_frame}")

        statuses = _extract_2002(blocks_ram, frames)
        if expect_sprite0_hit:
            self.assertTrue(any(s & 0x40 for s in statuses), "expected sprite 0 hit flag ($2002 bit 6)")
        if expect_overflow:
            self.assertTrue(any(s & 0x20 for s in statuses), "expected sprite overflow flag ($2002 bit 5)")
        return blocks_ram, blocks_total, blocks_irqs

    def test_irqs_and_5204(self):
        """Interrupt at every line 0..12, 100, 239, 240; asked for but unanswered (SEI);
        answered later at CLI; disabled and read back through $5204; and re-armed inside IRQ."""
        schedule = []
        # Frames 1..13: every scanline target 0..12 (0 never fires; 1..12 fire).
        for line in range(13):
            schedule.append(frame_cfg(
                irq_line=line, irq_en=0x80, exram_mode=1, nt_map=0xE4,
                scroll_x=line * 3, scroll_y=line * 2,
            ))
        # Frame 14: line 100.
        schedule.append(frame_cfg(irq_line=100, irq_en=0x80, exram_mode=1, nt_map=0xE4, scroll_x=20))
        # Frame 15: line 239 (fires at the very end of the visible picture).
        schedule.append(frame_cfg(irq_line=239, irq_en=0x80, exram_mode=1, nt_map=0x44, scroll_x=10))
        # Frame 16: line 240 (never fires; counter ends frame at 239).
        schedule.append(frame_cfg(irq_line=240, irq_en=0x80, exram_mode=1, nt_map=0x44, scroll_x=15))
        # Frame 17: IRQ asked for ($5203=8, $5204=$80) while SEI held all frame -> unanswered,
        # read back as pending ($80) at next NMI's $5204 read!
        schedule.append(frame_cfg(irq_line=8, irq_en=0x80, mode=M_SEI_FRAME, scroll_x=25))
        # Frame 18: IRQ asked for ($5203=8, $5204=$80) with SEI into picture, then CLI -> answered!
        schedule.append(frame_cfg(irq_line=8, irq_en=0x80, mode=M_SEI_MID_CLI, scroll_x=30))
        # Frame 19: IRQ disabled ($5204=$00) with $5203=40, read back mid-picture through $5204
        # (bit 7 = irq_pending AND bit 6 = in_frame both set on NTSC, PAL, and Dendy!).
        schedule.append(frame_cfg(irq_line=40, irq_en=0x00, mode=M_READ_5204, scroll_x=35))
        # Frame 20: IRQ disabled ($5204=$00) with $5203=239, read back at next NMI through $5204
        # (sets pending inside `five::pass` at line 239!).
        schedule.append(frame_cfg(irq_line=239, irq_en=0x00, scroll_x=40))
        # Frame 21: IRQ re-arms inside handler for a second split (lines 12 and 32).
        schedule.append(frame_cfg(irq_line=12, irq_en=0x80, mode=M_IRQ_REARM, scroll_x=45))

        rom = build_mmc5_rom(schedule, chr_size=131072, seed=10)
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                ram, _, irqs = self._compare(
                    rom, len(schedule) + 6, "--region", region,
                    min_irqs=16, min_nmi_frames=len(schedule) + 1,
                    # Frames 1 ($5203=0), 16 ($5203=240), 17 (SEI), 19 & 20 (IRQ disabled) -> 0 IRQs.
                    expect_zero_irq_frames=(1, 16, 17, 19, 20),
                    expect_sprite0_hit=True, expect_overflow=True,
                )
                irq_frames = {e[0] for e in irqs}
                for active in (*range(2, 16), 18, 21):
                    self.assertIn(active, irq_frames, f"expected IRQ in frame {active}")
                f21 = [e for e in irqs if e[0] == 21]
                self.assertEqual(len(f21), 2, f"expected 2 IRQs in frame 21, got {f21}")
                # $5204 log must include both pending+in-frame ($C0) and pending-in-vblank ($80).
                s5204 = _extract_5204(ram)
                self.assertTrue(any((v & 0xC0) == 0xC0 for v in s5204), f"expected $5204=$C0 in {s5204}")
                self.assertTrue(any((v & 0xC0) == 0x80 for v in s5204), f"expected $5204=$80 in {s5204}")

    def test_exgrafix_nametables_sprites_and_rom_sizes(self):
        """Extended attributes on/off with chr_hi 0..3, every nametable source & fill tile/color,
        8x8 and 8x16 sprites with distinct BG/sprite banks written in either order, on 128 KiB and
        1 MiB CHR ROMs across NTSC, PAL, and Dendy."""
        schedule = [
            # Extended attributes ON ($5104=1) with chr_hi = 0, 1, 2, 3 and mixed nametable sources.
            frame_cfg(exram_mode=1, chr_hi=0, nt_map=0xE4, fill_tile=0x05, fill_color=0,
                      ctrl=CTRL_NMI | CTRL_TALL, bank_a=0, bank_b=40, scroll_x=12, scroll_y=8),
            frame_cfg(exram_mode=1, chr_hi=1, nt_map=0xE4, fill_tile=0x2A, fill_color=1,
                      ctrl=CTRL_NMI | CTRL_TALL, bank_a=10, bank_b=50, mode=M_B_FIRST, scroll_x=28, scroll_y=16),
            frame_cfg(exram_mode=1, chr_hi=2, nt_map=0x1B, fill_tile=0x7F, fill_color=2,
                      ctrl=CTRL_NMI | CTRL_TALL | CTRL_BG_HI, bank_a=20, bank_b=60, scroll_x=44, scroll_y=24),
            frame_cfg(exram_mode=1, chr_hi=3, nt_map=0x4E, fill_tile=0xC3, fill_color=3,
                      ctrl=CTRL_NMI | CTRL_SPR_HI, bank_a=30, bank_b=70, mode=M_B_FIRST, scroll_x=60, scroll_y=32),
            # Every single nametable source exclusively: CIRAM A ($00), CIRAM B ($55), ExRAM ($AA), Fill ($FF).
            frame_cfg(exram_mode=0, chr_hi=0, nt_map=0x00, ctrl=CTRL_NMI | CTRL_SPR_HI,
                      chr_mode=0, bank_a=2, bank_b=18, scroll_x=4, scroll_y=4),
            frame_cfg(exram_mode=0, chr_hi=1, nt_map=0x55, ctrl=CTRL_NMI | CTRL_BG_HI,
                      chr_mode=1, bank_a=6, bank_b=22, mode=M_B_FIRST, scroll_x=8, scroll_y=8),
            frame_cfg(exram_mode=0, chr_hi=2, nt_map=0xAA, ctrl=CTRL_NMI | CTRL_TALL,
                      chr_mode=2, bank_a=12, bank_b=28, scroll_x=16, scroll_y=12),
            frame_cfg(exram_mode=0, chr_hi=3, nt_map=0xFF, fill_tile=0x39, fill_color=2,
                      ctrl=CTRL_NMI | CTRL_TALL | CTRL_BG_HI, chr_mode=3,
                      bank_a=18, bank_b=34, mode=M_B_FIRST, scroll_x=24, scroll_y=16),
            # Fill mode with different tiles & colours (with extended attributes ON and OFF).
            frame_cfg(exram_mode=0, nt_map=0xFF, fill_tile=0x01, fill_color=0, scroll_x=0, scroll_y=0),
            frame_cfg(exram_mode=0, nt_map=0xFF, fill_tile=0xFE, fill_color=3, scroll_x=32, scroll_y=20),
            frame_cfg(exram_mode=1, nt_map=0xFF, fill_tile=0x44, fill_color=1, chr_hi=1, scroll_x=48, scroll_y=28),
            # 8x8 sprites: Set A then Set B vs Set B then Set A (last-written set selects CHR when 8x8!).
            frame_cfg(exram_mode=0, nt_map=0x44, ctrl=CTRL_NMI | CTRL_SPR_HI,
                      chr_mode=3, bank_a=4, bank_b=64, scroll_x=10, scroll_y=6),
            frame_cfg(exram_mode=0, nt_map=0x44, ctrl=CTRL_NMI | CTRL_SPR_HI,
                      chr_mode=3, bank_a=4, bank_b=64, mode=M_B_FIRST, scroll_x=14, scroll_y=10),
            # 8x16 sprites: Set A then Set B vs Set B then Set A (Set A=sprites, Set B=BG in either order!).
            frame_cfg(exram_mode=0, nt_map=0xE4, ctrl=CTRL_NMI | CTRL_TALL,
                      chr_mode=3, bank_a=8, bank_b=72, irq_line=50, irq_en=0x80, scroll_x=18, scroll_y=14),
            frame_cfg(exram_mode=0, nt_map=0xE4, ctrl=CTRL_NMI | CTRL_TALL,
                      chr_mode=3, bank_a=8, bank_b=72, mode=M_B_FIRST, irq_line=50, irq_en=0x80,
                      scroll_x=22, scroll_y=18),
            # ExRAM modes 2 and 3 (CPU RAM: steady without source 2, AND with source 2 which reads 0).
            frame_cfg(exram_mode=2, nt_map=0x44, chr_hi=2, ctrl=CTRL_NMI | CTRL_TALL, scroll_x=6, scroll_y=12),
            frame_cfg(exram_mode=3, nt_map=0xFF, fill_tile=0x22, fill_color=2, chr_hi=3, scroll_x=12, scroll_y=18),
            frame_cfg(exram_mode=2, nt_map=0xAA, scroll_x=18, scroll_y=24),
        ]
        for label, chr_size, seed in (("128KiB", 131072, 20), ("1MiB", 1048576, 30)):
            rom = build_mmc5_rom(schedule, chr_size=chr_size, seed=seed)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(chr=label, region=region):
                    self._compare(
                        rom, len(schedule) + 6, "--region", region,
                        min_irqs=2, min_nmi_frames=len(schedule) + 1,
                        expect_sprite0_hit=True, expect_overflow=True,
                    )

    def test_scroll_attribute_rows_and_v3ff(self):
        """Scroll positions with coarse Y 28..31 (mistake #1: extended attributes + ExRAM/Fill
        on attribute rows v & 0x3FF >= 0x3C0) and v & 0x3FF == 0x3FF (mistake #2: nt_addr == at_addr
        double-triggering scanline detection) across NTSC, PAL, and Dendy."""
        schedule = [
            # Coarse Y = 28 (scroll_y = 224) and 29 (scroll_y = 232): safe baseline right before 30.
            frame_cfg(exram_mode=1, nt_map=0xAA, chr_hi=1, scroll_x=0, scroll_y=224,
                      irq_line=10, irq_en=0x80),
            frame_cfg(exram_mode=1, nt_map=0xFF, fill_tile=0x33, fill_color=2, chr_hi=2,
                      scroll_x=8, scroll_y=232, irq_line=10, irq_en=0x80),
            # MISTAKE #1: coarse Y = 30 (v & 0x3FF = 0x3C0..0x3DF) with exram_mode=1 and ExRAM/Fill!
            # Direct $2006=$03,$C0 (coarse_y=30, coarse_x=0) and $2005 scroll_y=240/241:
            frame_cfg(exram_mode=1, nt_map=0xAA, chr_hi=1, vram_hi=0x03, vram_lo=0xC0,
                      irq_line=20, irq_en=0x80),
            frame_cfg(exram_mode=1, nt_map=0xFF, fill_tile=0x33, fill_color=2, chr_hi=2,
                      vram_hi=0x03, vram_lo=0xC0, irq_line=20, irq_en=0x80),
            frame_cfg(exram_mode=1, nt_map=0xE4, fill_tile=0x27, fill_color=3, chr_hi=3,
                      scroll_x=0, scroll_y=240, irq_line=20, irq_en=0x80),
            frame_cfg(exram_mode=1, nt_map=0xFF, fill_tile=0x19, fill_color=1,
                      scroll_x=16, scroll_y=241),
            # Coarse Y = 31 (v & 0x3FF = 0x3E0..0x3FF) with exram_mode=1 and ExRAM/Fill:
            frame_cfg(exram_mode=1, nt_map=0xAA, chr_hi=0, vram_hi=0x03, vram_lo=0xE0),
            frame_cfg(exram_mode=1, nt_map=0xFF, fill_tile=0x42, fill_color=0,
                      scroll_x=0, scroll_y=248),
            # MISTAKE #2: v & 0x3FF == 0x3FF at dot 0 of lines 0..7!
            # t = $03FD (coarse_y=31, coarse_x=29) -> after 2 prefetches v = $03FF -> nt_addr == at_addr == $23FF!
            # Lines 0..7 double-count scanline_counter (+2/line), so $5203=30 fires ~8 lines early (line 22
            # vs line 30), while `free = (30 - 1 - 1) / 3 = 9 >= 5` clears `several_five`'s `FEW = 4` threshold!
            frame_cfg(exram_mode=0, nt_map=0x44, scroll_x=232, scroll_y=248,
                      irq_line=30, irq_en=0x80),
            frame_cfg(exram_mode=1, nt_map=0xE4, chr_hi=1, scroll_x=232, scroll_y=248,
                      irq_line=30, irq_en=0x80),
            # Direct $2006 = $03FD, $07FD, $0BFD, $0FFD (all 4 nametable quadrants at $x3FF):
            frame_cfg(exram_mode=0, nt_map=0x44, vram_hi=0x03, vram_lo=0xFD,
                      irq_line=30, irq_en=0x80),
            frame_cfg(exram_mode=1, nt_map=0xE4, vram_hi=0x07, vram_lo=0xFD,
                      irq_line=30, irq_en=0x80),
            frame_cfg(exram_mode=0, nt_map=0xE4, vram_hi=0x0B, vram_lo=0xFD,
                      irq_line=12, irq_en=0x00, mode=M_READ_5204),
            frame_cfg(exram_mode=1, nt_map=0xFF, fill_tile=0x53, fill_color=1,
                      vram_hi=0x0F, vram_lo=0xFD, irq_line=30, irq_en=0x80),
            # Double-counting with $5203=240: counter reaches 240 mid-frame and fires!
            frame_cfg(exram_mode=0, nt_map=0x44, scroll_x=232, scroll_y=248,
                      irq_line=240, irq_en=0x80),
            # Baseline frame with normal scroll (coarse_y=0) and same $5203=30 to contrast IRQ timing!
            frame_cfg(exram_mode=0, nt_map=0x44, scroll_x=0, scroll_y=0,
                      irq_line=30, irq_en=0x80),
        ]
        rom = build_mmc5_rom(schedule, chr_size=131072, seed=40)
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                _, _, irqs = self._compare(
                    rom, len(schedule) + 6, "--region", region,
                    min_irqs=11, min_nmi_frames=len(schedule) + 1,
                )
                # Confirm frame 9 (v & 0x3FF == 0x3FF, $5203=30) fires strictly earlier than
                # frame 16 (coarse_y=0, $5203=30) due to double-counting at $23FF, and frame 15
                # (v & 0x3FF == 0x3FF, $5203=240) fires whereas normal $5203=240 never does!
                irq_frames = {e[0] for e in irqs}
                self.assertIn(15, irq_frames, "expected double-counted $5203=240 IRQ in frame 15")
                f9 = [e for e in irqs if e[0] == 9]
                f16 = [e for e in irqs if e[0] == 16]
                self.assertEqual(len(f9), 1, f"expected 1 IRQ in frame 9, got {f9}")
                self.assertEqual(len(f16), 1, f"expected 1 IRQ in frame 16, got {f16}")
                ticks9 = (f9[0][2] << 8) | f9[0][1]
                ticks16 = (f16[0][2] << 8) | f16[0][1]
                self.assertLess(
                    ticks9, ticks16,
                    f"expected v&0x3FF==0x3FF frame 9 ({ticks9}) to fire earlier than normal frame 16 ({ticks16})",
                )

    def test_mid_picture_writes_and_split(self):
        """Mid-picture writes to $5104, $5105, $5113-$5117, $5120-$512B, $5130, $5203, and
        ExRAM ($5C00-$5FFF), plus vertical split ($5200-$5202) switched on and off across
        NTSC, PAL, and Dendy."""
        schedule = [
            # Mid-picture register + PRG + CHR + ExRAM + $5203 writes (starting in mode 0, 1, 8x8, 8x16).
            frame_cfg(exram_mode=0, nt_map=0x44, ctrl=CTRL_NMI | CTRL_SPR_HI,
                      irq_line=200, irq_en=0x80, mode=M_MID_REGS, scroll_x=8, scroll_y=4),
            frame_cfg(exram_mode=1, nt_map=0xE4, chr_hi=1, ctrl=CTRL_NMI | CTRL_TALL,
                      irq_line=200, irq_en=0x80, mode=M_MID_REGS, scroll_x=16, scroll_y=8),
            frame_cfg(exram_mode=1, nt_map=0xFF, fill_tile=0x2B, fill_color=2, chr_hi=3,
                      ctrl=CTRL_NMI | CTRL_TALL | CTRL_BG_HI,
                      irq_line=200, irq_en=0x80, mode=M_MID_REGS | M_B_FIRST, scroll_x=24, scroll_y=12),
            # Vertical split OFF -> ON (left, right, several thresholds & scrolls/banks) -> OFF.
            frame_cfg(exram_mode=0, nt_map=0x44, split_mode=0x00, scroll_x=4, scroll_y=0),
            frame_cfg(exram_mode=0, nt_map=0x44, split_mode=0x82, split_scroll=0x10, split_bank=0x03,
                      irq_line=40, irq_en=0x80, scroll_x=12, scroll_y=8),
            frame_cfg(exram_mode=1, nt_map=0xE4, split_mode=0x8E, split_scroll=0x30, split_bank=0x07,
                      irq_line=60, irq_en=0x80, scroll_x=20, scroll_y=16),
            frame_cfg(exram_mode=0, nt_map=0x44, split_mode=0xC8, split_scroll=0x50, split_bank=0x0B,
                      ctrl=CTRL_NMI | CTRL_TALL, scroll_x=28, scroll_y=24),
            frame_cfg(exram_mode=1, nt_map=0xE4, split_mode=0xD0, split_scroll=0x70, split_bank=0x0F,
                      ctrl=CTRL_NMI | CTRL_TALL, scroll_x=36, scroll_y=32),
            # Split switched ON mid-picture (fast path runs before, single lines after).
            frame_cfg(exram_mode=1, nt_map=0xE4, split_mode=0x00, mode=M_MID_SPLIT_ON,
                      irq_line=140, irq_en=0x80, scroll_x=10, scroll_y=6),
            # Split switched OFF mid-picture (single lines before, fast path resumes after).
            frame_cfg(exram_mode=0, nt_map=0x44, split_mode=0xC8, split_scroll=0x24, split_bank=0x04,
                      mode=M_MID_SPLIT_OFF, irq_line=140, irq_en=0x80, scroll_x=18, scroll_y=14),
            # Back to steady split OFF with extended attributes.
            frame_cfg(exram_mode=1, nt_map=0xE4, chr_hi=2, split_mode=0x00, scroll_x=26, scroll_y=20),
        ]
        rom = build_mmc5_rom(schedule, chr_size=131072, seed=50)
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                ram, _, irqs = self._compare(
                    rom, len(schedule) + 6, "--region", region,
                    min_irqs=7, min_nmi_frames=len(schedule) + 1,
                )
                # Mid-picture $5117 switching must have observed bank 6 ($66) and bank 7 ($77).
                self.assertEqual(ram[0x0A], 0x66, "expected mid-picture $5117 bank 6 tag $66")
                self.assertEqual(ram[0x0B], 0x77, "expected mid-picture $5117 bank 7 tag $77")
                irq_frames = {e[0] for e in irqs}
                # Frames 1..3 re-targeted $5203=140 mid-picture and must fire!
                for f in (1, 2, 3, 5, 6, 9, 10):
                    self.assertIn(f, irq_frames, f"expected IRQ in frame {f}")


if __name__ == "__main__":
    unittest.main()
