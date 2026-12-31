"""Fast-path vs single-cycle equivalence for multi-line counting on MMC3-class boards
(`jump::drawn`, `jump::halves`, `lag::count`, `lag::several`).

Exercises blocks (`quick`) against single cycles (`--coverage`) over synthetic ROMs covering:
- Every IRQ latch value 0..12 and 100, IRQ switched off, and IRQ asked for (`$E001`) while masked
  by `SEI` (both left unanswered across a frame and answered later at `CLI`).
- Mid-picture `$C001` reload (both from active-picture CPU writes and inside an IRQ handler,
  including back-to-back latch-0 reload for `irq_reload_held` / SharpB vs Alt behaviour).
- All four background/sprite pattern-table half combinations (`$0000`/`$1000` x `$0000`/`$1000`).
- 8x16 sprites with 0, 1, 7, 8, and 9 sprites on a line with mixed pattern halves (up to 4 A12
  turns per line and sprite overflow), 8x8 sprites, and sprite 0 hits.
- Bank and scroll changes made inside the IRQ handler (CHR banks, scroll/VRAM address split,
  TxSROM bit-7 CIRAM A10 nametable switching, mapper 119 CHR-ROM/CHR-RAM switching, mapper 37
  `$6000` outer-bank switching).
- Boards: MMC3 new IRQ (SharpB, mapper 4 submapper 0), MMC3 old IRQ (Alt, mapper 4 submapper 4),
  TxSROM (mapper 118), MC-ACC (mapper 4 submapper 3), TQROM (mapper 119), mapper 37.
- Regions: NTSC, PAL, and Dendy.

Compares every frame's picture hash, the full canonical console state, the audio output, and the
exact in-frame cycle/PC log recorded in RAM for every answered interrupt.

References:
- https://www.nesdev.org/wiki/MMC3#IRQ_Specifics
- https://www.nesdev.org/wiki/INES_Mapper_118
- https://www.nesdev.org/wiki/INES_Mapper_119
- https://www.nesdev.org/wiki/INES_Mapper_037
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


def _opaque_chr(size, seed):
    """Pattern data where every tile has opaque pixels and tiles 0..1 of every 4 KiB half are
    solid $FF so sprite 0 at (24, 20) reliably hits regardless of scroll or bank."""
    buf = bytearray(_noise(size, seed))
    for i in range(len(buf)):
        buf[i] |= 0xAA
    for bank in range(0, len(buf), 1024):
        for i in range(32):
            buf[bank + i] = 0xFF
    return bytes(buf)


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
INC_ZP, DEC_ZP = 0xE6, 0xC6
LDA_ABS, STA_ABS, BIT_ABS = 0xAD, 0x8D, 0x2C
LDA_ABSX, STA_ABSX, STA_ABSY = 0xBD, 0x9D, 0x99
AND_IMM, ORA_IMM, EOR_IMM, CMP_IMM, CPY_IMM, ADC_IMM = 0x29, 0x09, 0x49, 0xC9, 0xC0, 0x69
ASL_A, LSR_A = 0x0A, 0x4A
TAX, TXA, TAY, TYA, TSX, TXS = 0xAA, 0x8A, 0xA8, 0x98, 0xBA, 0x9A
INX, DEX, INY, DEY, NOP = 0xE8, 0xCA, 0xC8, 0x88, 0xEA
PHA, PLA, SEI, CLI, CLD, CLC = 0x48, 0x68, 0x78, 0x58, 0xD8, 0x18
JMP_ABS, JSR, RTS, RTI = 0x4C, 0x20, 0x60, 0x40
BPL, BMI, BNE, BEQ, BCC = 0x10, 0x30, 0xD0, 0xF0, 0x90

# Per-frame mode flags in `tbl_mode`.
M_IRQ_ON = 0x01         # Arm MMC3 IRQ ($C000, $C001, $E001)
M_SEI_FRAME = 0x02      # Keep CPU I=1 across the whole frame (IRQ pending, unanswered)
M_SEI_MID_CLI = 0x04    # Wait into visible picture with I=1, then CLI to answer pending IRQ
M_MID_RELOAD = 0x08     # Wait into active picture, then reload $C000=4/$C001/$E001
M_IRQ_REARM = 0x10      # First IRQ in frame re-arms with latch=4 for a second split
M_IRQ_REARM0 = 0x20     # First IRQ in frame re-arms with latch=0 (tests reload_held / Alt)
M_IRQ_NO_RELOAD = 0x40  # Arm $C000 and $E001 WITHOUT $C001 (tests SharpB vs Alt at latch=0)

# PPUCTRL bit helpers (NMI always on = $80).
CTRL_NMI = 0x80
CTRL_SPR_HI = 0x08   # 8x8 sprite pattern table $1000
CTRL_BG_HI = 0x10    # BG pattern table $1000
CTRL_TALL = 0x20     # 8x16 sprites


# Non-overlapping OAM bands exercising 0, 1, 7, 8, and 9 sprites on a line with mixed halves:
# - Lines   0..19: 0 sprites
# - Lines  20..35: 1 sprite  (sprite 0, even tile $00 -> lower half + 7 empty upper slots + sprite 0 hit)
# - Lines  52..67: 7 sprites (alternating even/odd tiles + 1 empty upper slot -> 4 A12 turns/line)
# - Lines  84..99: 8 sprites (alternating odd/even tiles -> 4 A12 turns/line)
# - Lines 116..131: 9 sprites (alternating even/odd tiles + 9th sprite -> 4 A12 turns/line + sprite overflow)
# - Lines 132..239: 0 sprites
BAND_SPRITES = [
    # Band 1: 1 sprite (sprite 0, solid tile 0 for reliable sprite-0 hit)
    (20, 0x00, 0x00, 24),
    # Band 2: 7 sprites, [L, H, L, H, L, H, L] + empty slot 7 (H) -> 4 A12 rises/line
    (52, 0x02, 0x00, 16),
    (52, 0x03, 0x01, 32),
    (52, 0x04, 0x02, 48),
    (52, 0x05, 0x03, 64),
    (52, 0x06, 0x40, 80),
    (52, 0x07, 0x81, 96),
    (52, 0x08, 0xC2, 112),
    # Band 3: 8 sprites, [H, L, H, L, H, L, H, L] -> 4 transitions/line
    (84, 0x11, 0x00, 12),
    (84, 0x10, 0x01, 28),
    (84, 0x13, 0x02, 44),
    (84, 0x12, 0x03, 60),
    (84, 0x15, 0x00, 76),
    (84, 0x14, 0x01, 92),
    (84, 0x17, 0x02, 108),
    (84, 0x16, 0x03, 124),
    # Band 4: 9 sprites, [L, H, L, H, L, H, L, H] + 9th sprite (overflow!)
    (116, 0x20, 0x00, 8),
    (116, 0x21, 0x01, 24),
    (116, 0x22, 0x02, 40),
    (116, 0x23, 0x03, 56),
    (116, 0x24, 0x00, 72),
    (116, 0x25, 0x01, 88),
    (116, 0x26, 0x02, 104),
    (116, 0x27, 0x03, 120),
    (116, 0x28, 0x00, 136),
]


def build_counted_rom(schedule, mapper=4, submapper=0, seed=1):
    """Builds a synthetic MMC3-family ROM driven by `schedule`: a list of
    `(ctrl, latch, mode, scroll_x, scroll_y)` tuples, one per frame.

    RAM map (zero-overlapping across $0000..$07FF):
    - $00: frame counter (incremented each NMI)
    - $01: total IRQ count (mod 256)
    - $02: IRQ log cursor (clamped at 255)
    - $03: IRQs answered in the current frame
    - $05: current PPUCTRL, $07: current mode flags
    - $10, $11: 16-bit constant-15-cycle idle tick counter (reset at end of NMI)
    - $0200..$02FF: OAM DMA buffer
    - $0300..$03FF: logged frame number for each IRQ
    - $0400..$04FF: logged $10 (idle counter lo) for each IRQ
    - $0500..$05FF: logged $11 (idle counter hi) for each IRQ
    - $0600..$06FF: logged stacked return PCL for each IRQ
    - $0700..$077F: logged stacked return PCH for first 128 IRQs
    - $0780..$07FF: PPUSTATUS ($2002) sampled at entry of NMI for frames 0..127
    """
    assert 1 <= len(schedule) <= 64
    a = Asm(0xE000)

    # Pure-RAM delay: ~5*X + 12 cycles (no PPU or cart touches -> fast-path multi-line blocks).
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

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xDF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)  # inhibit APU frame IRQ

    # Zero zero-page ($00..$1F) and log pages ($0300..$07FF).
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

    # Initialize MMC3 / board registers.
    a.abs(STA_ABS, 0xE000)  # disable & ack IRQ
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0xA001)  # enable PRG-RAM (and $6000 outer reg on mapper 37)
    if mapper == 37:
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x6000)
    init_banks = (
        (0, 0x00), (1, 0x82), (2, 0x04), (3, 0x85), (4, 0x06), (5, 0x87)
    ) if mapper == 118 else (
        (0, 0x00), (1, 0x02), (2, 0x04), (3, 0x05), (4, 0x06), (5, 0x07)
    )
    for reg, bank in init_banks:
        a.imm(LDA_IMM, reg)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_IMM, bank)
        a.abs(STA_ABS, 0x8001)

    for w in ("vbl1", "vbl2"):
        a.label(w)
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, w)

    # On TQROM (mapper 119), populate all 8 KiB of CHR-RAM (bit 6 = $40 selects CHR-RAM).
    if mapper == 119:
        for reg, bank in ((0, 0x40), (1, 0x42), (2, 0x44), (3, 0x45), (4, 0x46), (5, 0x47)):
            a.imm(LDA_IMM, reg)
            a.abs(STA_ABS, 0x8000)
            a.imm(LDA_IMM, bank)
            a.abs(STA_ABS, 0x8001)
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2006)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDY_IMM, 0x20)  # 32 pages = 8 KiB
        a.imm(LDX_IMM, 0x00)
        a.label("fill_chrram")
        a.emit(TXA)
        a.imm(ORA_IMM, 0xAA)  # keep all tiles opaque
        a.abs(STA_ABS, 0x2007)
        a.emit(INX)
        a.br(BNE, "fill_chrram")
        a.emit(DEY)
        a.br(BNE, "fill_chrram")
        # Leave mixed CHR-ROM ($00, $02) and CHR-RAM ($44, $45, $46, $47).
        for reg, bank in ((0, 0x00), (1, 0x02), (2, 0x44), (3, 0x45), (4, 0x46), (5, 0x47)):
            a.imm(LDA_IMM, reg)
            a.abs(STA_ABS, 0x8000)
            a.imm(LDA_IMM, bank)
            a.abs(STA_ABS, 0x8001)

    # Fill nametables ($2000..$2FFF) with varied tile indices (and solid tile 0 near top-left).
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x10)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_nt")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x5A)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_nt")
    a.emit(DEY)
    a.br(BNE, "fill_nt")

    # Fill palettes ($3F00..$3F1F) with distinct visible colours.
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

    # Populate OAM buffer at $0200..$02FF: default all 64 sprites off-screen (Y=$F8), then place bands.
    a.imm(LDA_IMM, 0xF8)
    a.imm(LDX_IMM, 0x00)
    a.label("clear_oam")
    a.abs(STA_ABSX, 0x0200)
    a.emit(INX)
    a.br(BNE, "clear_oam")
    for idx, (y, tile, attr, x) in enumerate(BAND_SPRITES):
        for off, val in enumerate((y, tile, attr, x)):
            a.imm(LDA_IMM, val)
            a.abs(STA_ABS, 0x0200 + idx * 4 + off)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, CTRL_NMI | CTRL_SPR_HI)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(CLI)

    # Constant-15-cycle idle loop in pure RAM/ROM (no PPU or cart accesses -> big multi-line blocks).
    # Non-wrap: INC zp (5) + BNE taken (3) + NOP (2) + NOP (2) + JMP (3) = 15 cycles.
    # Wrap:     INC zp (5) + BNE not   (2) + INC zp (5) + JMP (3)        = 15 cycles.
    a.label("idle")
    a.imm(INC_ZP, 0x10)
    a.br(BNE, "idle_hi")
    a.imm(INC_ZP, 0x11)
    a.abs_label(JMP_ABS, "idle")
    a.label("idle_hi")
    a.emit(NOP, NOP)
    a.abs_label(JMP_ABS, "idle")

    # ---- NMI handler ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)

    # Sample PPUSTATUS ($2002) at NMI start (captures sprite 0 hit & overflow of finished frame).
    a.abs(LDA_ABS, 0x2002)
    a.imm(LDX_ZP, 0x00)
    a.abs(STA_ABSX, 0x0780)

    a.imm(INC_ZP, 0x00)
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x03)  # per-frame IRQ count = 0
    a.abs(STA_ABS, 0xE000)  # disable & ack IRQ from previous frame

    # Index into schedule: idx = min(frame - 1, len(schedule) - 1).
    a.imm(LDX_ZP, 0x00)
    a.emit(DEX, TXA)
    a.imm(CMP_IMM, len(schedule))
    a.br(BCC, "idx_ok")
    a.imm(LDX_IMM, len(schedule) - 1)
    a.label("idx_ok")
    a.imm(STX_ZP, 0x06)

    # Load mode and PPUCTRL for this frame.
    a.abs_label(LDA_ABSX, "tbl_mode")
    a.imm(STA_ZP, 0x07)
    a.abs_label(LDA_ABSX, "tbl_ctrl")
    a.imm(STA_ZP, 0x05)

    # OAM DMA.
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Board-specific per-frame CHR / outer bank setup.
    if mapper == 37:
        # Cycle outer bank ($6000) between 0, 3, 4, 7 so outer PRG & CHR both switch!
        a.abs_label(LDA_ABSX, "tbl_m37")
        a.abs(STA_ABS, 0x6000)
    elif mapper == 118:
        # Toggle bit 7 of CHR banks R0..R3 to vary TxSROM CIRAM A10 nametable routing.
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_ZP, 0x06)
        a.emit(LSR_A)
        a.imm(LDA_IMM, 0x00)
        a.br(BCC, "txs_r0")
        a.imm(LDA_IMM, 0x80)
        a.label("txs_r0")
        a.abs(STA_ABS, 0x8001)
    elif mapper == 119:
        # Mix CHR-ROM (bit 6 = 0) and CHR-RAM (bit 6 = 1) banks across frames.
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_ZP, 0x06)
        a.imm(AND_IMM, 0x01)
        a.br(BEQ, "m119_rom")
        a.imm(LDA_IMM, 0x40)
        a.br(BNE, "m119_set")
        a.label("m119_rom")
        a.imm(LDA_IMM, 0x00)
        a.label("m119_set")
        a.abs(STA_ABS, 0x8001)
    else:
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_ZP, 0x06)
        a.emit(ASL_A)
        a.imm(AND_IMM, 0x0E)
        a.abs(STA_ABS, 0x8001)

    # Set scroll X/Y, PPUCTRL, PPUMASK.
    a.imm(LDX_ZP, 0x06)
    a.abs_label(LDA_ABSX, "tbl_scrollx")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_scrolly")
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x05)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Arm IRQ if M_IRQ_ON is set in tbl_mode (skip $C001 when M_IRQ_NO_RELOAD is set).
    a.imm(LDA_ZP, 0x07)
    a.imm(AND_IMM, M_IRQ_ON)
    a.br(BEQ, "nmi_after_arm")
    a.abs_label(LDA_ABSX, "tbl_latch")
    a.abs(STA_ABS, 0xC000)
    a.imm(LDA_ZP, 0x07)
    a.imm(AND_IMM, M_IRQ_NO_RELOAD)
    a.br(BNE, "nmi_arm_enable")
    a.abs(STA_ABS, 0xC001)
    a.label("nmi_arm_enable")
    a.abs(STA_ABS, 0xE001)
    a.label("nmi_after_arm")

    # Handle M_SEI_FRAME: set/clear stacked I flag so RTI returns with SEI or CLI.
    a.emit(TSX)
    a.imm(LDA_ZP, 0x07)
    a.imm(AND_IMM, M_SEI_FRAME)
    a.br(BEQ, "nmi_clear_i")
    a.abs(LDA_ABSX, 0x0104)
    a.imm(ORA_IMM, 0x04)  # set I=1 on return
    a.abs(STA_ABSX, 0x0104)
    a.abs_label(JMP_ABS, "nmi_done")
    a.label("nmi_clear_i")
    a.abs(LDA_ABSX, 0x0104)
    a.imm(AND_IMM, 0xFB)  # clear I=0 on return
    a.abs(STA_ABSX, 0x0104)

    # Handle M_SEI_MID_CLI: wait ~15,360 cycles (lands mid-picture on NTSC, PAL, and Dendy)
    # with I=1 so IRQ becomes pending while masked, then CLI to answer it mid-picture!
    a.imm(LDA_ZP, 0x07)
    a.imm(AND_IMM, M_SEI_MID_CLI)
    a.br(BEQ, "nmi_check_reload")
    a.imm(LDY_IMM, 0x0C)  # ~15,360 cycles (NTSC ~line 114, PAL ~line 73, Dendy ~line 64)
    a.abs_label(JSR, "delay_y_pages")
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x10)
    a.imm(STA_ZP, 0x11)
    a.emit(CLI, NOP, NOP, NOP, SEI)
    a.abs_label(JMP_ABS, "nmi_done")

    # Handle M_MID_RELOAD: wait ~15,360 cycles into active picture, then reload $C000=4/$C001/$E001!
    a.label("nmi_check_reload")
    a.imm(LDA_ZP, 0x07)
    a.imm(AND_IMM, M_MID_RELOAD)
    a.br(BEQ, "nmi_done")
    a.imm(LDY_IMM, 0x0C)  # ~15,360 cycles (mid-picture on NTSC, PAL, and Dendy)
    a.abs_label(JSR, "delay_y_pages")
    a.imm(LDA_IMM, 0x04)
    a.abs(STA_ABS, 0xC000)
    a.abs(STA_ABS, 0xC001)
    a.abs(STA_ABS, 0xE001)

    a.label("nmi_done")
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x10)
    a.imm(STA_ZP, 0x11)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # ---- IRQ handler ----
    a.label("irq")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.emit(TSX)
    a.imm(INC_ZP, 0x01)
    a.imm(INC_ZP, 0x03)

    # Record (frame, $10, $11, stacked PCL, stacked PCH) into RAM log.
    a.imm(LDY_ZP, 0x02)
    a.imm(CPY_IMM, 0xFF)
    a.br(BEQ, "irq_skip_log")
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABSY, 0x0300)
    a.imm(LDA_ZP, 0x10)
    a.abs(STA_ABSY, 0x0400)
    a.imm(LDA_ZP, 0x11)
    a.abs(STA_ABSY, 0x0500)
    a.abs(LDA_ABSX, 0x0105)  # stacked PCL
    a.abs(STA_ABSY, 0x0600)
    a.emit(TYA)
    a.br(BMI, "irq_no_pch")
    a.abs(LDA_ABSX, 0x0106)  # stacked PCH
    a.abs(STA_ABSY, 0x0700)
    a.label("irq_no_pch")
    a.imm(INC_ZP, 0x02)
    a.label("irq_skip_log")

    # Acknowledge & disable IRQ.
    a.abs(STA_ABS, 0xE000)

    # Bank switch inside IRQ handler (exercises immediate visual bank change at the exact split).
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x8000)
    a.imm(LDA_ZP, 0x01)
    if mapper == 118:
        a.imm(EOR_IMM, 0x80)  # flip CIRAM A10 nametable bit mid-screen
    elif mapper == 119:
        a.imm(EOR_IMM, 0x40)  # switch between CHR-ROM and CHR-RAM mid-screen
    else:
        a.imm(AND_IMM, 0x0F)
    a.abs(STA_ABS, 0x8001)
    if mapper == 37:
        # Switch outer CHR half (bit 2 -> +128 KiB CHR) mid-screen!
        a.imm(LDA_ZP, 0x01)
        a.emit(ASL_A, ASL_A)
        a.imm(AND_IMM, 0x04)
        a.abs(STA_ABS, 0x6000)

    # Scroll & VRAM address change inside IRQ handler (makes any 1-dot shift change the picture!).
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_ZP, 0x01)
    a.emit(ASL_A, ASL_A, ASL_A)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x01)
    a.emit(ASL_A, ASL_A)
    a.abs(STA_ABS, 0x2005)

    # Optional mid-picture reload inside the first IRQ of a frame.
    a.imm(LDA_ZP, 0x03)
    a.imm(CMP_IMM, 0x01)
    a.br(BNE, "irq_done")
    a.imm(LDA_ZP, 0x07)
    a.imm(AND_IMM, M_IRQ_REARM)
    a.br(BEQ, "irq_check_rearm0")
    a.imm(LDA_IMM, 0x04)
    a.abs(STA_ABS, 0xC000)
    a.abs(STA_ABS, 0xC001)
    a.abs(STA_ABS, 0xE001)
    a.abs_label(JMP_ABS, "irq_done")
    a.label("irq_check_rearm0")
    a.imm(LDA_ZP, 0x07)
    a.imm(AND_IMM, M_IRQ_REARM0)
    a.br(BEQ, "irq_done")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0xC000)
    a.abs(STA_ABS, 0xC001)
    a.abs(STA_ABS, 0xE001)

    a.label("irq_done")
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # Per-frame schedule tables.
    a.data("tbl_ctrl", [row[0] for row in schedule])
    a.data("tbl_latch", [row[1] for row in schedule])
    a.data("tbl_mode", [row[2] for row in schedule])
    a.data("tbl_scrollx", [row[3] for row in schedule])
    a.data("tbl_scrolly", [row[4] for row in schedule])
    if mapper == 37:
        # Outer-bank values cycling 0, 3, 4, 7 across schedule indices.
        m37_vals = [0, 3, 4, 7]
        a.data("tbl_m37", [m37_vals[i % 4] for i in range(len(schedule))])

    code_bank = a.finish(8192, "nmi", "reset", "irq")

    if mapper == 37:
        # 256 KiB PRG (32 x 8 KiB banks): fixed-last slot maps to bank 7 (outer 0..2),
        # bank 15 (outer 3), and bank 31 (outer 4..7). Place `code_bank` in all three.
        prg_banks = []
        for idx in range(32):
            if idx in (7, 15, 31):
                prg_banks.append(code_bank)
            else:
                prg_banks.append(_noise(8192, seed + idx))
        prg = b"".join(prg_banks)
        chr_data = _opaque_chr(262144, seed + 100)
        return nes2(prg, chr_data, mapper=37, submapper=0)

    if mapper == 119:
        # 32 KiB PRG + 64 KiB CHR-ROM + 8 KiB CHR-RAM (chr_ram_shift=7 => 64 << 7 = 8192).
        prg = _noise(24576, seed) + code_bank
        chr_data = _opaque_chr(65536, seed + 1)
        return nes2(prg, chr_data, mapper=119, submapper=0, chr_ram_shift=7)

    prg = _noise(24576, seed) + code_bank
    chr_data = _opaque_chr(32768, seed + 1)
    return nes2(prg, chr_data, mapper=mapper, submapper=submapper)


def _extract_ram(state_bytes):
    """Extracts the 2048-byte NES CPU RAM slice from a canonical `RNST` savestate."""
    assert state_bytes[0:4] == b"RNST", f"bad savestate magic: {state_bytes[0:4]!r}"
    assert state_bytes[6:10] == b"CONS", f"expected CONS section, got {state_bytes[6:10]!r}"
    # Header (6) + CONS tag/len (8) + region (1) + ppu_wait (8) + 4*u64 counters (32) = 55.
    return state_bytes[55 : 55 + 2048]


def _extract_irqs(ram):
    """Returns `(total_count, [(frame, lo, hi, pcl, pch_or_none), ...])` from RAM."""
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


def _status_by_frame(ram, frames):
    return [ram[0x780 + f] for f in range(1, min(frames, 127))]


class CountedLinesTests(unittest.TestCase):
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

    def _compare(self, rom, frames, *options, min_irqs=1, min_nmi_frames=1,
                 expect_zero_irq_frames=(), expect_sprite0_hit=False, expect_overflow=False):
        rom_path = self._path("counted.nes")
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
        self.assertEqual(blocks[1], cycles[1], "console state differs")
        self.assertEqual(blocks[2], cycles[2], "audio differs")
        self.assertEqual(blocks[0], cycles[0], "frame picture hashes differ")

        pictures = {part for part in blocks[0].split() if part.startswith(b"sha256=")}
        self.assertGreater(len(pictures), 2, "expected distinct rendered pictures")
        self.assertGreaterEqual(
            blocks_ram[0x00], min_nmi_frames,
            f"reset warm-up left too few NMI frames ({blocks_ram[0x00]} < {min_nmi_frames})",
        )
        self.assertGreaterEqual(blocks_total, min_irqs, "expected IRQs to fire")

        irq_frames = {entry[0] for entry in blocks_irqs}
        for quiet_frame in expect_zero_irq_frames:
            self.assertNotIn(quiet_frame, irq_frames, f"expected no IRQ answered in frame {quiet_frame}")

        statuses = _status_by_frame(blocks_ram, frames)
        if expect_sprite0_hit:
            self.assertTrue(any(s & 0x40 for s in statuses), "expected sprite 0 hit flag ($2002 bit 6)")
        if expect_overflow:
            self.assertTrue(any(s & 0x20 for s in statuses), "expected sprite overflow flag ($2002 bit 5)")
        return blocks_total, blocks_irqs

    def test_latches_and_irq_states(self):
        """Every latch 0..12 and 100, IRQ switched off, IRQ pending under SEI (unanswered and
        answered later at CLI), and mid-picture $C001 reload across NTSC, PAL, and Dendy."""
        ctrl_std = CTRL_NMI | CTRL_SPR_HI  # BG $0000, SPR $1000 (1 A12 rise/line)
        schedule = []
        # Indices 0..12 (frames 1..13): every latch value from 0 to 12.
        for latch in range(13):
            schedule.append((ctrl_std, latch, M_IRQ_ON, latch * 5, latch * 3))
        # Index 13 (frame 14): latch 100.
        schedule.append((ctrl_std, 100, M_IRQ_ON, 20, 12))
        # Indices 14..15 (frames 15..16): IRQ switched off (long multi-line stretch, 0 IRQs).
        schedule.append((ctrl_std, 5, 0, 8, 4))
        schedule.append((ctrl_std, 1, 0, 16, 8))
        # Index 16 (frame 17): IRQ asked for ($E001, latch 4) while SEI held all frame -> unanswered!
        schedule.append((ctrl_std, 4, M_IRQ_ON | M_SEI_FRAME, 24, 16))
        # Index 17 (frame 18): IRQ asked for ($E001, latch 4) with SEI into picture then CLI -> answered!
        schedule.append((ctrl_std, 4, M_IRQ_ON | M_SEI_MID_CLI, 32, 20))
        # Index 18 (frame 19): mid-picture $C001 reload during active rendering (interrupting countdown).
        schedule.append((ctrl_std, 200, M_IRQ_ON | M_MID_RELOAD, 40, 24))
        # Index 19 (frame 20): mid-picture reload inside IRQ handler for a second split.
        schedule.append((ctrl_std, 10, M_IRQ_ON | M_IRQ_REARM, 48, 28))
        # Index 20 (frame 21): back-to-back latch-0 reload inside IRQ handler (`irq_reload_held`).
        schedule.append((ctrl_std, 0, M_IRQ_ON | M_IRQ_REARM0, 56, 32))

        rom = build_counted_rom(schedule, mapper=4, submapper=0, seed=10)
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                _, irqs = self._compare(
                    rom,
                    len(schedule) + 10,
                    "--region", region,
                    min_irqs=20,
                    min_nmi_frames=len(schedule) + 1,
                    # Frames 15, 16 (IRQ off) and 17 (SEI all frame) must log zero answered IRQs.
                    expect_zero_irq_frames=(15, 16, 17),
                    expect_sprite0_hit=True,
                    expect_overflow=True,
                )
                irq_frames = {entry[0] for entry in irqs}
                # Every latch 0..12, 100 (frames 1..14), mid-frame CLI (18), mid-picture reload (19),
                # and IRQ-handler re-arms (20, 21) must fire.
                for active_frame in (*range(1, 15), 18, 19, 20, 21):
                    self.assertIn(active_frame, irq_frames, f"expected IRQ in frame {active_frame}")
                # Frame 20 re-arms inside IRQ handler -> must log 2 IRQs at distinct cycles.
                f20 = [e for e in irqs if e[0] == 20]
                self.assertEqual(len(f20), 2, f"expected 2 IRQs in frame 20, got {f20}")
                self.assertNotEqual(f20[0], f20[1])

    def test_pattern_halves_and_sprites(self):
        """All four BG/SPR pattern-table half combinations, 8x16 sprites with 0/1/7/8/9 on a line
        and mixed halves (up to 4 A12 turns/line), 8x8 sprites, and sprite 0 hits."""
        schedule = [
            # 8x8 sprites: all four BG/SPR half combinations.
            (CTRL_NMI | CTRL_SPR_HI, 6, M_IRQ_ON | M_IRQ_REARM, 0, 0),            # BG lo, SPR hi
            (CTRL_NMI | CTRL_BG_HI, 6, M_IRQ_ON | M_IRQ_REARM, 8, 4),             # BG hi, SPR lo
            (CTRL_NMI, 2, M_IRQ_ON, 16, 8),                                       # both lo (0 clocks)
            (CTRL_NMI | CTRL_BG_HI | CTRL_SPR_HI, 2, M_IRQ_ON, 24, 12),           # both hi (0 clocks)
            # 8x16 sprites with BG lower ($0000): exercises 0, 1, 7, 8, 9 sprites/line & 4 turns/line.
            (CTRL_NMI | CTRL_TALL, 0, M_IRQ_ON | M_IRQ_REARM0, 4, 0),
            (CTRL_NMI | CTRL_TALL, 1, M_IRQ_ON | M_IRQ_REARM, 12, 2),
            (CTRL_NMI | CTRL_TALL, 3, M_IRQ_ON | M_IRQ_REARM, 20, 4),
            (CTRL_NMI | CTRL_TALL, 7, M_IRQ_ON | M_IRQ_REARM, 28, 6),
            (CTRL_NMI | CTRL_TALL, 12, M_IRQ_ON | M_IRQ_REARM, 36, 8),
            (CTRL_NMI | CTRL_TALL, 40, M_IRQ_ON, 44, 10),
            (CTRL_NMI | CTRL_TALL, 100, M_IRQ_ON, 52, 12),
            # 8x16 sprites with BG upper ($1000): inverted polarity + 4 turns/line in sprite bands!
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 0, M_IRQ_ON | M_IRQ_REARM0, 6, 0),
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 1, M_IRQ_ON | M_IRQ_REARM, 14, 2),
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 4, M_IRQ_ON | M_IRQ_REARM, 22, 4),
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 9, M_IRQ_ON | M_IRQ_REARM, 30, 6),
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 25, M_IRQ_ON, 38, 8),
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 100, M_IRQ_ON, 46, 10),
            # 8x16 with IRQ off and SEI-held pending (full 240-line multi-line stretch over all bands).
            (CTRL_NMI | CTRL_TALL, 5, 0, 10, 0),
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 3, M_IRQ_ON | M_SEI_FRAME, 18, 4),
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 3, M_IRQ_ON | M_SEI_MID_CLI, 26, 8),
        ]
        rom = build_counted_rom(schedule, mapper=4, submapper=0, seed=20)
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                _, irqs = self._compare(
                    rom,
                    len(schedule) + 10,
                    "--region", region,
                    min_irqs=16,
                    min_nmi_frames=len(schedule) + 1,
                    # Frames 3, 4 (same half 8x8 -> 0 clocks), 18 (IRQ off), 19 (SEI all frame) -> 0 IRQs.
                    expect_zero_irq_frames=(3, 4, 18, 19),
                    expect_sprite0_hit=True,
                    expect_overflow=True,
                )
                irq_frames = {entry[0] for entry in irqs}
                for active_frame in (1, 2, *range(5, 18), 20):
                    self.assertIn(active_frame, irq_frames, f"expected IRQ in frame {active_frame}")

    def test_boards_and_regions(self):
        """MMC3 (new & old IRQ revisions), TxSROM (118), MC-ACC (4/3), TQROM (119), and mapper 37
        across NTSC, PAL, and Dendy."""
        schedule = [
            # Latch 0 with reload, then latch 0 WITHOUT $C001 (SharpB fires, Alt does not!).
            (CTRL_NMI | CTRL_SPR_HI, 0, M_IRQ_ON | M_IRQ_REARM0, 0, 0),
            (CTRL_NMI | CTRL_SPR_HI, 0, M_IRQ_ON | M_IRQ_NO_RELOAD, 4, 1),
            # Small latches with 8x8 BG-lo/SPR-hi and BG-hi/SPR-lo.
            (CTRL_NMI | CTRL_SPR_HI, 1, M_IRQ_ON | M_IRQ_REARM, 8, 2),
            (CTRL_NMI | CTRL_BG_HI, 4, M_IRQ_ON | M_IRQ_REARM, 16, 4),
            # Same-half 8x8 (0 clocks/line on MMC3; steady pulses on MC-ACC).
            (CTRL_NMI, 2, M_IRQ_ON, 24, 6),
            (CTRL_NMI | CTRL_BG_HI | CTRL_SPR_HI, 2, M_IRQ_ON, 32, 8),
            # Mixed 8x16 sprites (0/1/7/8/9 on a line, up to 4 turns/line) with BG lower & upper.
            (CTRL_NMI | CTRL_TALL, 0, M_IRQ_ON | M_IRQ_REARM0, 4, 1),
            (CTRL_NMI | CTRL_TALL, 5, M_IRQ_ON | M_IRQ_REARM, 12, 3),
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 3, M_IRQ_ON | M_IRQ_REARM, 20, 5),
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 11, M_IRQ_ON, 28, 7),
            # Large latch (100), IRQ off, SEI unanswered, SEI -> mid-frame CLI, mid-picture reload.
            (CTRL_NMI | CTRL_SPR_HI, 100, M_IRQ_ON, 36, 9),
            (CTRL_NMI | CTRL_TALL, 6, 0, 44, 11),
            (CTRL_NMI | CTRL_SPR_HI, 4, M_IRQ_ON | M_SEI_FRAME, 52, 13),
            (CTRL_NMI | CTRL_SPR_HI, 4, M_IRQ_ON | M_SEI_MID_CLI, 60, 15),
            (CTRL_NMI | CTRL_TALL, 200, M_IRQ_ON | M_MID_RELOAD, 68, 17),
        ]
        boards = (
            ("MMC3 new (SharpB)", 4, 0, 30),
            ("MMC3 old (Alt)", 4, 4, 40),
            ("TxSROM (118)", 118, 0, 50),
            ("MC-ACC (4/3)", 4, 3, 60),
            ("TQROM (119)", 119, 0, 70),
            ("Mapper 37", 37, 0, 80),
        )
        for name, mapper, submapper, seed in boards:
            rom = build_counted_rom(schedule, mapper=mapper, submapper=submapper, seed=seed)
            extra = 12 if mapper == 119 else 8
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(board=name, region=region):
                    _, irqs = self._compare(
                        rom,
                        len(schedule) + extra,
                        "--region", region,
                        min_irqs=10,
                        min_nmi_frames=len(schedule) + 1,
                        # Frame 12 (IRQ off) and Frame 13 (SEI all frame) must log 0 answered IRQs.
                        expect_zero_irq_frames=(12, 13),
                        expect_sprite0_hit=True,
                        expect_overflow=True,
                    )
                    irq_frames = {entry[0] for entry in irqs}
                    # Frame 2 arms latch=0 without $C001: SharpB (new) fires, Alt (old) does not.
                    if mapper == 4 and submapper == 0:
                        self.assertIn(2, irq_frames, "MMC3 SharpB should fire at latch=0 without $C001")
                    elif mapper == 4 and submapper == 4:
                        self.assertNotIn(2, irq_frames, "MMC3 Alt should not fire at latch=0 without $C001")


if __name__ == "__main__":
    unittest.main()
