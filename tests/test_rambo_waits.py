"""Blocks vs single-cycle equivalence (`--coverage`) for RAMBO-1 (`M64`, `M158`) interrupt
lookahead (`rambo_cycles`, `rambo_from_start`, `rambo_mid_line`, `rambo_blank`, `rambo_off`,
`rambo_near`, and `expects` in `crates/quick/src/rises.rt`).

Covers:
- Latch values 0, 1, 2, 7, and 255 (with and without `$C001` reload).
- `$C001` and `$E001` written at many dots across vertical blank and visible lines.
- Background and sprites in the same half and in different halves.
- 8x8 sprites and 8x16 sprites (all-even monotone, all-odd upper, and mixed both halves).
- Rendering switched off and on in the middle of the picture, plus near-full filter (`14..=16`)
  with `a12_last` both low and high (via `$2006 = $1000`).
- Both PPU-A12 (`$C001 = 0`) and CPU-cycle (`$C001 = 1`) IRQ clock modes, including mid-frame
  and in-IRQ mode flips.
- Both Mapper 64 and Mapper 158 across NTSC, PAL, and Dendy.

References:
- https://www.nesdev.org/wiki/RAMBO-1
- https://www.nesdev.org/wiki/INES_Mapper_158
- https://www.nesdev.org/wiki/PPU_rendering#Line-by-line_timing
- https://www.nesdev.org/wiki/PPU_OAM#Byte_1
"""
import os
import random
import tempfile
import unittest

from harness import ines, ratnes


# PPUCTRL ($2000) flags
CTRL_NMI = 0x80
CTRL_TALL = 0x20    # 8x16 sprites
CTRL_BG_HI = 0x10   # background patterns at $1000
CTRL_SPR_HI = 0x08  # 8x8 sprite patterns at $1000

# OAM sprite pattern modes for each scheduled frame:
OAM_ALL_EVEN = 0    # all visible sprites use even tile numbers ($0000 in 8x16 -> Monotone)
OAM_ALL_ODD = 1     # all visible sprites use odd tile numbers ($1000 in 8x16 -> Halved true)
OAM_MIXED = 2       # alternating even/odd tiles on same scanlines (8x16 mixed -> up to 4/line)

# Action flags in each schedule row:
ACT_RELOAD = 0x01      # write $C001 in VBlank (mode bit from ACT_CYCLE_MODE)
ACT_ENABLE = 0x02      # write $E001 in VBlank (otherwise $E000)
ACT_CYCLE_MODE = 0x04  # use CPU-cycle mode ($C001 = 1) instead of A12 mode ($C001 = 0)
ACT_MID_C001 = 0x08    # write $C001 mid-picture (flips mode if ACT_MID_FLIP)
ACT_MID_E001 = 0x10    # write $E001 mid-picture (after optional delay)
ACT_MID_OFF = 0x20     # turn rendering off mid-picture, delay, then turn back on
ACT_MID_A12HI = 0x40   # while rendering off, write $2006 = $1000 (sets a12_last = true!)
ACT_IRQ_REARM = 0x80   # inside IRQ handler, reload $C000/$C001/$E001 (alternating modes)


class Asm:
    """Minimal 6502 assembler for synthetic test ROMs."""

    def __init__(self, org):
        self.org = org
        self.code = bytearray()
        self.labels = {}
        self.fixups = []

    def pc(self):
        return self.org + len(self.code)

    def label(self, name):
        self.labels[name] = self.pc()

    def emit(self, *bs):
        self.code.extend(bs)

    def imm(self, op, val):
        self.emit(op, val & 0xFF)

    def abs(self, op, addr):
        self.emit(op, addr & 0xFF, (addr >> 8) & 0xFF)

    def abs_label(self, op, name):
        self.emit(op)
        self.fixups.append(("abs", len(self.code), name))
        self.emit(0, 0)

    def br(self, op, name):
        self.emit(op)
        self.fixups.append(("rel", len(self.code), name))
        self.emit(0)

    def link(self):
        for kind, pos, name in self.fixups:
            target = self.labels[name]
            if kind == "abs":
                self.code[pos] = target & 0xFF
                self.code[pos + 1] = (target >> 8) & 0xFF
            else:
                rel = target - (self.org + pos + 1)
                assert -128 <= rel <= 127, f"branch out of range to {name}: {rel}"
                self.code[pos] = rel & 0xFF
        return bytes(self.code)


# 6502 opcodes
LDA_IMM, LDA_ZP, LDA_ABS, LDA_ABSX = 0xA9, 0xA5, 0xAD, 0xBD
LDX_IMM, LDX_ZP, LDY_IMM, LDY_ZP = 0xA2, 0xA6, 0xA0, 0xA4
STA_ZP, STA_ABS, STA_ABSX = 0x85, 0x8D, 0x9D
STX_ZP, STY_ZP = 0x86, 0x84
INC_ZP, DEC_ZP = 0xE6, 0xC6
AND_IMM, ORA_IMM, EOR_IMM, EOR_ZP = 0x29, 0x09, 0x49, 0x45
CMP_IMM, CPX_IMM, ADC_IMM = 0xC9, 0xE0, 0x69
BIT_ABS = 0x2C
JMP_ABS, JSR, RTS, RTI = 0x4C, 0x20, 0x60, 0x40
BPL, BEQ, BNE, BCS, BCC = 0x10, 0xF0, 0xD0, 0xB0, 0x90
PHA, PLA, TXA, TYA, TAX, TAY, TXS = 0x48, 0x68, 0x8A, 0x98, 0xAA, 0xA8, 0x9A
INX, DEX, INY, DEY = 0xE8, 0xCA, 0xC8, 0x88
SEI, CLI, CLD, CLC, NOP = 0x78, 0x58, 0xD8, 0x18, 0xEA


def _build_oam_page(kind):
    """Build 256-byte OAM page for `OAM_ALL_EVEN`, `OAM_ALL_ODD`, or `OAM_MIXED`."""
    oam = bytearray([0xFF] * 256)
    # Place 24 sprites spread across scanlines 16..208 (at most 6 per line so evaluation is active).
    for i in range(24):
        row = i // 4
        col = i % 4
        y = 16 + row * 28 + (col % 2) * 2
        if kind == OAM_ALL_EVEN:
            tile = (i * 2) & 0xFE
        elif kind == OAM_ALL_ODD:
            tile = ((i * 2) | 1) & 0xFF
        else:
            # Mix even and odd tiles on the SAME scanline so 8x16 sprites bounce A12 up to 4x/line!
            tile = ((i * 2) | (col & 1)) & 0xFF
        attr = i & 0x03
        x = 20 + col * 48 + (row % 3) * 8
        oam[4 * i : 4 * i + 4] = bytes([y, tile, attr, x])
    return bytes(oam)


def build_rambo_waits_rom(mapper, schedule, *, seed=64):
    """Build a synthetic Mapper 64 or Mapper 158 ROM running a per-frame schedule.

    Each schedule tuple is:
      `(ctrl, oam_kind, latch, vbl_delay, mid_delay, off_delay, actions, mid_latch)`
    - `ctrl`: `$2000` value (includes NMI, 8x8/8x16, BG half, sprite half).
    - `oam_kind`: `OAM_ALL_EVEN`, `OAM_ALL_ODD`, or `OAM_MIXED`.
    - `latch`: `$C000` reload value (`0, 1, 2, 7, 255`, etc.).
    - `vbl_delay`: loop count inside NMI before `$C001`/`$E001` writes (sweeps VBlank dots).
    - `mid_delay`: outer delay count in main loop before mid-picture writes (sweeps picture dots).
    - `off_delay`: inner delay while rendering is off (controls how far `regs[10]` fills: 0..20+).
    - `actions`: bitmask of `ACT_*` flags.
    - `mid_latch`: `$C000` written before mid-picture `$C001` (or inside IRQ rearm).
    """
    n = len(schedule)
    assert 1 <= n <= 32
    a = Asm(0xE000)

    # Zero-page layout:
    # $00 = total NMI frames run
    # $01 = NMI pending flag
    # $02 = schedule index (0..n-1)
    # $03 = total IRQ count
    # $04 = current frame actions
    # $05 = current frame mid_delay
    # $06 = current frame off_delay
    # $07 = current frame mid_latch
    # $08 = current frame ctrl
    # $09 = IRQ rearm counter within current frame (capped at 3)
    # $0A = running scroll/checksum byte (affects pixels and audio!)

    # Delay helpers:
    # `delay_a`: waits ~5 * A + 12 cycles (fine-grained dot sweep!)
    a.label("delay_a")
    a.br(BEQ, "delay_a_done")
    a.emit(TAX)
    a.label("delay_a_loop")
    a.emit(DEX)
    a.br(BNE, "delay_a_loop")
    a.label("delay_a_done")
    a.emit(RTS)

    # `delay_pages`: waits ~1300 * A cycles (sweeps scanlines across the picture!)
    a.label("delay_pages")
    a.br(BEQ, "delay_pages_done")
    a.emit(TAY)
    a.label("delay_pages_outer")
    a.imm(LDX_IMM, 0x00)
    a.label("delay_pages_inner")
    a.emit(DEX)
    a.br(BNE, "delay_pages_inner")
    a.emit(DEY)
    a.br(BNE, "delay_pages_outer")
    a.label("delay_pages_done")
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

    # Clear ZP $00..$1F and acknowledge RAMBO-1 power-on IRQ.
    a.imm(LDA_IMM, 0x00)
    for zp in range(0x20):
        a.imm(STA_ZP, zp)
    a.abs(STA_ABS, 0xE000)
    a.abs(STA_ABS, 0xA000)

    # Enable APU pulse 1 so audio output also tracks exact CPU cycle timing!
    a.imm(LDA_IMM, 0x01)
    a.abs(STA_ABS, 0x4015)
    a.imm(LDA_IMM, 0xBF)
    a.abs(STA_ABS, 0x4000)
    a.imm(LDA_IMM, 0x55)
    a.abs(STA_ABS, 0x4002)
    a.imm(LDA_IMM, 0x08)
    a.abs(STA_ABS, 0x4003)

    # Initialize RAMBO-1 PRG and CHR banks (mix bit 7 on CHR banks for Mapper 158 nametable bit).
    for reg, val in (
        (6, 0), (7, 1), (15, 2),
        (0, 0x00), (1, 0x82), (2, 0x04), (3, 0x85), (4, 0x06), (5, 0x87), (8, 0x01), (9, 0x83),
    ):
        a.imm(LDA_IMM, reg)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_IMM, val)
        a.abs(STA_ABS, 0x8001)

    # Wait 2 VBlanks for PPU warmup.
    a.abs(BIT_ABS, 0x2002)
    a.label("vbl1")
    a.abs(BIT_ABS, 0x2002)
    a.br(BPL, "vbl1")
    a.label("vbl2")
    a.abs(BIT_ABS, 0x2002)
    a.br(BPL, "vbl2")

    # Fill nametables ($2000-$2FFF) with varied tiles.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x10)
    a.imm(LDX_IMM, 0x00)
    a.label("nt_loop")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x3A)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "nt_loop")
    a.emit(DEY)
    a.br(BNE, "nt_loop")

    # Load palettes ($3F00-$3F1F).
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDX_IMM, 0x00)
    a.label("pal_loop")
    a.emit(TXA)
    a.imm(ORA_IMM, 0x01)
    a.imm(AND_IMM, 0x3F)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.imm(CPX_IMM, 0x20)
    a.br(BNE, "pal_loop")

    # Copy the three OAM pages from ROM into RAM $0200, $0300, $0400 so NMI picks one via $4014!
    for idx, page in enumerate((0x0200, 0x0300, 0x0400)):
        a.imm(LDX_IMM, 0x00)
        a.label(f"oam_cp_{idx}")
        a.abs_label(LDA_ABSX, f"oam_data_{idx}")
        a.abs(STA_ABSX, page)
        a.emit(INX)
        a.br(BNE, f"oam_cp_{idx}")

    # Initial scroll, PPUCTRL, PPUMASK, and enable CPU interrupts.
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, CTRL_NMI | CTRL_SPR_HI)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(CLI)

    # ---- Main per-frame loop ----
    a.label("main_loop")
    a.imm(LDA_ZP, 0x01)
    a.br(BEQ, "main_loop")
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x01)

    # Delay into the visible picture (coarse + fine).
    a.imm(LDA_ZP, 0x05)
    a.imm(AND_IMM, 0x0F)
    a.abs_label(JSR, "delay_pages")
    a.imm(LDA_ZP, 0x05)
    a.abs_label(JSR, "delay_a")

    # Optional mid-picture rendering off -> delay -> optional $2006=$1000 -> optional $C001/$E001 -> rendering on!
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, ACT_MID_OFF)
    a.br(BEQ, "no_mid_off")

    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)          # rendering OFF
    a.imm(LDA_ZP, 0x06)
    a.abs_label(JSR, "delay_a")     # let filter accumulate (~off_delay * 5 + 12 cycles -> 14..16+)

    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, ACT_MID_A12HI)
    a.br(BEQ, "no_a12hi")
    a.imm(LDA_IMM, 0x10)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)          # drives PPU A12 HIGH while rendering is off!
    a.label("no_a12hi")

    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, ACT_MID_C001)
    a.br(BEQ, "off_no_c001")
    a.imm(LDA_ZP, 0x07)
    a.abs(STA_ABS, 0xC000)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0xC001)
    a.label("off_no_c001")

    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, ACT_MID_E001)
    a.br(BEQ, "off_no_e001")
    a.abs(STA_ABS, 0xE001)
    a.label("off_no_e001")

    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)          # rendering back ON immediately!
    a.abs_label(JMP_ABS, "after_mid")

    # Rendering stayed on: optional mid-picture $C001 and/or $E001 writes right during active rendering!
    a.label("no_mid_off")
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, ACT_MID_C001)
    a.br(BEQ, "no_mid_c001")
    a.imm(LDA_ZP, 0x07)
    a.abs(STA_ABS, 0xC000)
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, ACT_CYCLE_MODE)
    a.br(BEQ, "mid_c001_cyc")
    a.imm(LDA_IMM, 0x00)            # flip from cycle mode -> A12 mode mid-picture!
    a.abs(STA_ABS, 0xC001)
    a.abs_label(JMP_ABS, "no_mid_c001")
    a.label("mid_c001_cyc")
    a.imm(LDA_IMM, 0x01)            # flip from A12 mode -> cycle mode mid-picture!
    a.abs(STA_ABS, 0xC001)
    a.label("no_mid_c001")

    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, ACT_MID_E001)
    a.br(BEQ, "after_mid")
    a.abs(STA_ABS, 0xE001)

    a.label("after_mid")
    # Update scroll + APU timer from running checksum so any timing difference is visible & audible.
    a.imm(LDA_ZP, 0x0A)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x0A)
    a.imm(ORA_IMM, 0x30)
    a.abs(STA_ABS, 0x4002)
    a.abs_label(JMP_ABS, "main_loop")

    # ---- NMI handler: select OAM page, sweep VBlank dot, write $C000/$C001/$E000/$E001 ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)

    a.imm(INC_ZP, 0x00)
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x09)             # reset per-frame IRQ rearm counter

    # Load current schedule row index into X.
    a.imm(LDX_ZP, 0x02)

    # OAM DMA from page (2 + oam_kind) -> $0200, $0300, or $0400.
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2003)
    a.abs_label(LDA_ABSX, "tbl_oam")
    a.emit(CLC)
    a.imm(ADC_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Save row fields to ZP for main loop and IRQ handler.
    a.abs_label(LDA_ABSX, "tbl_ctrl")
    a.imm(STA_ZP, 0x08)
    a.abs_label(LDA_ABSX, "tbl_act")
    a.imm(STA_ZP, 0x04)
    a.abs_label(LDA_ABSX, "tbl_mid")
    a.imm(STA_ZP, 0x05)
    a.abs_label(LDA_ABSX, "tbl_off")
    a.imm(STA_ZP, 0x06)
    a.abs_label(LDA_ABSX, "tbl_mlatch")
    a.imm(STA_ZP, 0x07)

    # Switch mirroring ($A000) and one CHR bank each frame so pictures visibly vary.
    a.emit(TXA)
    a.imm(AND_IMM, 0x01)
    a.abs(STA_ABS, 0xA000)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x8000)
    a.emit(TXA)
    a.emit(0x0A)                    # ASL A
    a.abs(STA_ABS, 0x8001)

    # Fine VBlank dot delay BEFORE writing $C000/$C001/$E001!
    a.abs_label(LDA_ABSX, "tbl_vbl")
    a.abs_label(JSR, "delay_a")

    # Program RAMBO-1 IRQ registers at the swept VBlank dot.
    a.imm(LDX_ZP, 0x02)
    a.abs_label(LDA_ABSX, "tbl_latch")
    a.abs(STA_ABS, 0xC000)

    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, ACT_RELOAD)
    a.br(BEQ, "nmi_no_reload")
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, ACT_CYCLE_MODE)
    a.br(BEQ, "nmi_c001_a12")
    a.imm(LDA_IMM, 0x01)
    a.abs(STA_ABS, 0xC001)
    a.abs_label(JMP_ABS, "nmi_no_reload")
    a.label("nmi_c001_a12")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0xC001)
    a.label("nmi_no_reload")

    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, ACT_ENABLE)
    a.br(BEQ, "nmi_irq_off")
    a.abs(STA_ABS, 0xE001)
    a.abs_label(JMP_ABS, "nmi_irq_done")
    a.label("nmi_irq_off")
    a.abs(STA_ABS, 0xE000)
    a.label("nmi_irq_done")

    # Advance schedule index (wrap at n).
    a.imm(LDX_ZP, 0x02)
    a.emit(INX)
    a.imm(CPX_IMM, n)
    a.br(BNE, "nmi_keep_idx")
    a.imm(LDX_IMM, 0x00)
    a.label("nmi_keep_idx")
    a.imm(STX_ZP, 0x02)

    # Restore scroll, PPUCTRL, and PPUMASK (keep rendering on unless off_delay == 0xFF for full-dark frame).
    a.imm(LDA_ZP, 0x0A)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x08)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_ZP, 0x06)
    a.imm(CMP_IMM, 0xFF)
    a.br(BNE, "nmi_render_on")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)          # full rendering-off frame (exercises rambo_off!)
    a.abs_label(JMP_ABS, "nmi_done")
    a.label("nmi_render_on")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.label("nmi_done")
    a.imm(LDA_IMM, 0x01)
    a.imm(STA_ZP, 0x01)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # ---- IRQ handler: ack ($E000), update checksum & mid-frame CHR/scroll, optional rearm ----
    a.label("irq")
    a.emit(PHA, TXA, PHA)
    a.abs(STA_ABS, 0xE000)          # ack & disable
    a.imm(INC_ZP, 0x03)

    # Mix frame + IRQ count into $0A and tweak scroll & CHR bank 2 (visible split!).
    a.imm(LDA_ZP, 0x03)
    a.imm(EOR_ZP, 0x00)
    a.imm(EOR_ZP, 0x0A)
    a.imm(STA_ZP, 0x0A)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x8000)
    a.imm(LDA_ZP, 0x0A)
    a.abs(STA_ABS, 0x8001)

    # Optional rearm (up to 3 times per frame) using mid_latch and toggling A12/cycle mode!
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, ACT_IRQ_REARM)
    a.br(BEQ, "irq_done")
    a.imm(LDX_ZP, 0x09)
    a.imm(CPX_IMM, 0x03)
    a.br(BCS, "irq_done")
    a.imm(INC_ZP, 0x09)
    a.imm(LDA_ZP, 0x07)
    a.abs(STA_ABS, 0xC000)
    a.emit(TXA)
    a.imm(AND_IMM, 0x01)
    a.abs(STA_ABS, 0xC001)          # alternates A12 (0) and CPU-cycle (1) mid-frame!
    a.abs(STA_ABS, 0xE001)

    a.label("irq_done")
    a.emit(PLA, TAX, PLA, RTI)

    # ---- Schedule tables ----
    for name, idx in (
        ("tbl_ctrl", 0), ("tbl_oam", 1), ("tbl_latch", 2), ("tbl_vbl", 3),
        ("tbl_mid", 4), ("tbl_off", 5), ("tbl_act", 6), ("tbl_mlatch", 7),
    ):
        a.label(name)
        for row in schedule:
            a.emit(row[idx] & 0xFF)

    # Three OAM pages (all-even, all-odd, mixed).
    for idx, kind in enumerate((OAM_ALL_EVEN, OAM_ALL_ODD, OAM_MIXED)):
        a.label(f"oam_data_{idx}")
        a.emit(*_build_oam_page(kind))

    linked = a.link()
    assert len(linked) <= 0x1FFA, f"code too large: {len(linked)}"

    # Build 32 KiB PRG ROM (4 x 8 KiB banks, with fixed code in last 8 KiB bank $E000-$FFFF)
    # and 64 KiB CHR ROM (distinct random patterns across all 64 1 KiB banks).
    rng = random.Random(seed)
    prg = bytearray(rng.getrandbits(8) for _ in range(32768))
    prg[0x6000 : 0x6000 + len(linked)] = linked
    nmi_addr = a.labels["nmi"]
    reset_addr = a.labels["reset"]
    irq_addr = a.labels["irq"]
    prg[0x7FFA:0x8000] = bytes([
        nmi_addr & 0xFF, nmi_addr >> 8,
        reset_addr & 0xFF, reset_addr >> 8,
        irq_addr & 0xFF, irq_addr >> 8,
    ])
    chr_rom = bytes(rng.getrandbits(8) for _ in range(65536))
    return ines(bytes(prg), chr_rom, mapper=mapper)


def _extract_ram(state_bytes):
    """Extract the 2048-byte NES CPU RAM slice from a canonical `RNST` savestate."""
    assert state_bytes[0:4] == b"RNST", f"bad savestate magic: {state_bytes[0:4]!r}"
    assert state_bytes[6:10] == b"CONS", f"expected CONS section, got {state_bytes[6:10]!r}"
    return state_bytes[55 : 55 + 2048]


class TestRamboWaits(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.dir.cleanup()

    def _path(self, name):
        return os.path.join(self.dir.name, name)

    def _check_both(self, rom, name, frames, region, *, min_nmis=1, min_irqs=6):
        rom_path = self._path(f"{name}.nes")
        with open(rom_path, "wb") as f:
            f.write(rom)
        blk_state = self._path(f"{name}.blk.state")
        cyc_state = self._path(f"{name}.cyc.state")
        blk_wav = self._path(f"{name}.blk.wav")
        cyc_wav = self._path(f"{name}.cyc.wav")
        cov_path = self._path(f"{name}.cov")
        common = ["--region", region, "--frames", str(frames), "--hash-every", "1"]
        blk = ratnes("run", rom_path, "--save-state", blk_state, "--wav", blk_wav, *common)
        self.assertEqual(blk.returncode, 0, blk.stderr)
        cyc = ratnes("run", rom_path, "--save-state", cyc_state, "--wav", cyc_wav,
                     "--coverage", cov_path, *common)
        self.assertEqual(cyc.returncode, 0, cyc.stderr)
        self.assertEqual(blk.stdout, cyc.stdout, f"{name} ({region}): frame hashes differ")
        pictures = {part for part in blk.stdout.split() if part.startswith(b"sha256=")}
        self.assertGreater(len(pictures), 2, f"{name} ({region}): picture did not vary")
        with open(blk_state, "rb") as f1, open(cyc_state, "rb") as f2:
            s1 = f1.read()
            s2 = f2.read()
            self.assertEqual(s1, s2, f"{name} ({region}): savestate differs")
        with open(blk_wav, "rb") as f1, open(cyc_wav, "rb") as f2:
            self.assertEqual(f1.read(), f2.read(), f"{name} ({region}): audio differs")
        ram = _extract_ram(s1)
        self.assertGreaterEqual(ram[0x00], min_nmis, f"{name} ({region}): too few NMIs ({ram[0x00]})")
        self.assertGreaterEqual(ram[0x03], min_irqs, f"{name} ({region}): too few IRQs ({ram[0x03]})")

    def test_latches_modes_and_sprite_layouts(self):
        """Latch values 0, 1, 2, 7, 255; all four BG/sprite half layouts; 8x8 and 8x16 sprites
        (all-even monotone, all-odd, mixed); VBlank and mid-picture $C001/$E001 dot sweeps;
        mid-picture rendering off/on & A12-high near-full filter; A12 and CPU-cycle modes;
        mappers 64 and 158 across NTSC, PAL, and Dendy."""
        # (ctrl, oam_kind, latch, vbl_delay, mid_delay, off_delay, actions, mid_latch)
        schedule = [
            # 1. Latch 0, A12 mode, 8x8 BG low / spr high (mode 2), VBlank delay 1, IRQ rearm.
            (CTRL_NMI | CTRL_SPR_HI, OAM_MIXED, 0, 1, 0x22, 0,
             ACT_RELOAD | ACT_ENABLE | ACT_IRQ_REARM, 7),
            # 2. Latch 1, A12 mode, 8x8 BG high / spr low (mode 1), VBlank delay 17, mid-pic $C001.
            (CTRL_NMI | CTRL_BG_HI, OAM_ALL_EVEN, 1, 17, 0x35, 0,
             ACT_RELOAD | ACT_ENABLE | ACT_MID_C001 | ACT_MID_E001, 2),
            # 3. Latch 2, A12 mode, 8x8 both low (mode 0, 0/line), VBlank delay 43, mid-pic $E001.
            (CTRL_NMI, OAM_ALL_EVEN, 2, 43, 0x41, 0,
             ACT_RELOAD | ACT_MID_E001, 2),
            # 4. Latch 7, A12 mode, 8x8 both high (mode 0, 0/line!), VBlank delay 79, mid-pic off+A12hi!
            #    off_delay=1 -> ~17 cycles off + $2006=$1000 -> exercises near-full filter with a12_last=true!
            (CTRL_NMI | CTRL_BG_HI | CTRL_SPR_HI, OAM_ALL_ODD, 7, 79, 0x13, 1,
             ACT_RELOAD | ACT_ENABLE | ACT_MID_OFF | ACT_MID_A12HI | ACT_MID_E001, 0),
            # 5. Latch 0 + near-full filter with a12_last=true (exact rambo_near bug regression test!):
            #    mid-picture rendering off ~14-15 cycles, $2006=$1000 (a12_last=true), $C000=0, $C001=0, $E001, on!
            (CTRL_NMI | CTRL_BG_HI, OAM_ALL_EVEN, 0, 5, 0x24, 1,
             ACT_MID_OFF | ACT_MID_A12HI | ACT_MID_C001 | ACT_MID_E001, 0),
            # 6. Latch 255, A12 mode, 8x8 BG low / spr high (long multi-line jump across whole frame!).
            (CTRL_NMI | CTRL_SPR_HI, OAM_ALL_ODD, 255, 113, 0x52, 0,
             ACT_RELOAD | ACT_ENABLE, 255),
            # 7. Latch 7, A12 mode, 8x16 all-even sprites (mode 2 Monotone) + BG low, VBlank delay 151.
            (CTRL_NMI | CTRL_TALL, OAM_ALL_EVEN, 7, 151, 0x33, 0,
             ACT_RELOAD | ACT_ENABLE | ACT_IRQ_REARM, 1),
            # 8. Latch 7, A12 mode, 8x16 all-even sprites + BG high, VBlank delay 23, mid off->on (long off=40).
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, OAM_ALL_EVEN, 7, 23, 0x44, 40,
             ACT_RELOAD | ACT_ENABLE | ACT_MID_OFF, 7),
            # 9. Latch 7, A12 mode, 8x16 all-odd sprites + BG high (mode 0, 0/line), VBlank delay 97.
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, OAM_ALL_ODD, 7, 97, 0x26, 0,
             ACT_RELOAD | ACT_ENABLE, 7),
            # 10. Latch 7, A12 mode, 8x16 mixed sprites (mode 3, up to 4/line!) + BG low, VBlank delay 31.
            (CTRL_NMI | CTRL_TALL, OAM_MIXED, 7, 31, 0x37, 0,
             ACT_RELOAD | ACT_ENABLE | ACT_IRQ_REARM, 2),
            # 11. Latch 2, A12 mode, 8x16 mixed sprites + BG high, VBlank delay 61, mid-pic $C001->cycle mode!
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, OAM_MIXED, 2, 61, 0x25, 0,
             ACT_RELOAD | ACT_ENABLE | ACT_MID_C001, 1),
            # 12. Latch 255, CPU-cycle mode, 8x8 BG low / spr high, mid-pic flip back to A12 mode!
            (CTRL_NMI | CTRL_SPR_HI, OAM_MIXED, 255, 11, 0x14, 0,
             ACT_RELOAD | ACT_ENABLE | ACT_CYCLE_MODE | ACT_MID_C001 | ACT_MID_E001, 1),
            # 13. Latch 1, CPU-cycle mode, 8x16 mixed sprites, IRQ rearm alternating cycle/A12!
            (CTRL_NMI | CTRL_TALL, OAM_MIXED, 1, 37, 0x12, 0,
             ACT_RELOAD | ACT_ENABLE | ACT_CYCLE_MODE | ACT_IRQ_REARM, 0),
            # 14. Full rendering-off frame (`off_delay=0xFF`) with A12 IRQ enabled & latch=0 (rambo_off!).
            (CTRL_NMI | CTRL_BG_HI, OAM_ALL_EVEN, 0, 19, 0x11, 0xFF,
             ACT_RELOAD | ACT_ENABLE, 0),
            # 15. Carry-over frame (NO $C001 reload!) after latch 0 / off frame, 8x16 mixed + BG high,
            #     mid-pic off (~2 cycles, filter ~14-16) without A12 high -> tests !a12_last near-full!
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, OAM_MIXED, 2, 83, 0x42, 2,
             ACT_ENABLE | ACT_MID_OFF | ACT_MID_E001, 0),
            # 16. Latch 255, carry-over (NO reload) with $E001 mid-picture during sprite/late dots.
            (CTRL_NMI | CTRL_SPR_HI, OAM_MIXED, 255, 131, 0x68, 0,
             ACT_MID_E001, 7),
        ]
        for mapper in (64, 158):
            rom = build_rambo_waits_rom(mapper, schedule, seed=mapper + 100)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(mapper=mapper, region=region):
                    self._check_both(
                        rom, f"rambo_waits_m{mapper}_{region}", len(schedule) + 6, region,
                        min_nmis=len(schedule),
                    )

    def test_vblank_and_midline_dot_sweep(self):
        """Dense sweep of VBlank and mid-picture dots for `$C001` / `$E001` with small latches
        (0, 1, 2) and filter transitions around 13..17 (including F-052 filter=17 from `$C001`)."""
        schedule = []
        latches = (0, 1, 2, 7, 255)
        ctrls = (
            CTRL_NMI | CTRL_BG_HI,
            CTRL_NMI | CTRL_SPR_HI,
            CTRL_NMI | CTRL_BG_HI | CTRL_SPR_HI,
            CTRL_NMI | CTRL_TALL | CTRL_BG_HI,
            CTRL_NMI | CTRL_TALL,
        )
        oams = (OAM_ALL_EVEN, OAM_ALL_ODD, OAM_MIXED)
        for i in range(18):
            ctrl = ctrls[i % len(ctrls)]
            oam = oams[i % len(oams)]
            latch = latches[i % len(latches)]
            vbl_d = (i * 13) & 0x7F
            mid_d = 0x10 + ((i * 19) & 0x5F)
            off_d = (i % 5)  # 0, 1, 2, 3, 4 -> sweeps filter ~10..20 while off!
            acts = ACT_RELOAD | ACT_ENABLE
            if i % 3 == 0:
                acts |= ACT_MID_OFF | ACT_MID_E001
                if i % 2 == 0:
                    acts |= ACT_MID_A12HI
            elif i % 3 == 1:
                acts |= ACT_MID_C001 | ACT_MID_E001
            else:
                acts |= ACT_IRQ_REARM
            schedule.append((ctrl, oam, latch, vbl_d, mid_d, off_d, acts, latches[(i + 1) % len(latches)]))

        for mapper in (64, 158):
            rom = build_rambo_waits_rom(mapper, schedule, seed=mapper + 200)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(mapper=mapper, region=region):
                    self._check_both(
                        rom, f"rambo_sweep_m{mapper}_{region}", len(schedule) + 6, region,
                        min_nmis=len(schedule),
                    )


if __name__ == "__main__":
    unittest.main()
