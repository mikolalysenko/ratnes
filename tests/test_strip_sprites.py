"""Blocks vs single-cycle (`--coverage`) comparison tests for `ppu::line::pass_over`
and `strip::judge` (`crates/ppu/src/line.rt`, `crates/quick/src/strip.rt`).

Exercises mid-line pieces (register writes and `$2002` reads across many dots of
visible lines, swept +1 CPU cycle per frame) across NTSC, PAL, and Dendy:
1. Bands with 0, 3 (including sprite 63), 8 (secondary OAM full without overflow),
   and 9 sprites (including late-OAM clustering), for both 8x8 and 8x16 sprites,
   with sprite 0 hit and sprite overflow read back via `$2002`.
2. Sprite 0 toggled on and off the evaluated lines across dot 65/66 and across
   the whole scanline in both 8x8 and 8x16 modes.
3. Rendering turned on during visible lines while `OAMADDR` is non-zero (16 values
   covering aligned non-zero addresses up to `$FC` and misaligned addresses up to
   `$FF`), plus mid-line `$2003` writes.
4. Sprite overflow flag (`$2002` bit 5) read back across many dots on 8-sprite
   lines, 9-sprite lines (with the 9th sprite at index 63), and lines triggering
   the diagonal OAM overflow bug, in both 8x8 and 8x16 modes.

References:
- https://www.nesdev.org/wiki/PPU_sprite_evaluation
- https://www.nesdev.org/wiki/PPU_sprite_evaluation#Sprite_overflow_bug
- https://www.nesdev.org/wiki/PPU_rendering#Cycles_1-256
- https://www.nesdev.org/wiki/PPU_registers#OAMADDR
"""
import os
import tempfile
import unittest

from harness import ines, ratnes
from test_halves import (
    ADC_IMM,
    AND_IMM,
    ASL_A,
    BCC,
    BEQ,
    BIT_ABS,
    BIT_ZP,
    BNE,
    BPL,
    CLC,
    CLD,
    CMP_IMM,
    DEX,
    DEY,
    EOR_IMM,
    EOR_ZP,
    INC_ZP,
    INX,
    JMP_ABS,
    JSR,
    LDA_ABS,
    LDA_ABSX,
    LDA_IMM,
    LDA_ZP,
    LDX_IMM,
    LDY_IMM,
    LSR_A,
    NOP,
    ORA_IMM,
    PHA,
    PLA,
    RTI,
    RTS,
    SEI,
    STA_ABS,
    STA_ABSX,
    STA_ZP,
    TAX,
    TAY,
    TXA,
    TXS,
    TYA,
    Asm,
    _chr_with_edge_tiles,
    _noise,
    _vblank_to_line,
    emit_common_ppu_init,
    emit_delay_const,
    emit_delay_helpers,
    emit_idle_sled,
    emit_oam_sprites,
)


def _lines_cycles(region, lines):
    """Approximate CPU cycles for `lines` scanlines."""
    if region == "pal":
        return (lines * 341 * 5) // 16
    return (lines * 341) // 3


def emit_gap(a, cycles):
    """Emits an exact `cycles` CPU-cycle filler (0 or >= 2). Clobbers X if >= 24."""
    if cycles == 0:
        return
    assert cycles >= 2, f"cannot emit a 1-cycle gap: {cycles}"
    if cycles >= 24:
        emit_delay_const(a, cycles)
        return
    rem = cycles
    if rem & 1:
        a.imm(BIT_ZP, 0x00)  # 3 cycles
        rem -= 3
    for _ in range(rem // 2):
        a.emit(NOP)          # 2 cycles each


def parse_coverage(path):
    counts = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            parts = line.strip().split()
            if len(parts) == 2:
                try:
                    counts[parts[0]] = int(parts[1], 0)
                except ValueError:
                    pass
    return counts


def emit_solid_nametable(a):
    """Fills nametables 0 and 1 ($2000..$27FF) with solid opaque tile $01 on
    columns 0..31 so sprite 0 at any X (0..254) reliably hits the background,
    with varied attributes and tile patterns on row 0 for visible variation."""
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x08)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_solid_nt")
    a.imm(LDA_IMM, 0x01)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_solid_nt")
    a.emit(DEY)
    a.br(BNE, "fill_solid_nt")


def emit_oam_indexed(a, indexed_entries):
    """Clears OAM shadow $0200..$02FF to $F0, then writes `(slot, y, tile, attr, x)` entries."""
    a.imm(LDA_IMM, 0xF0)
    a.imm(LDX_IMM, 0x00)
    a.label("clear_oam_idx")
    a.abs(STA_ABSX, 0x0200)
    a.emit(INX)
    a.br(BNE, "clear_oam_idx")
    for slot, y, tile, attr, x in indexed_entries:
        assert 0 <= slot < 64
        for off, val in enumerate((y, tile, attr, x)):
            a.imm(LDA_IMM, val)
            a.abs(STA_ABS, 0x0200 + slot * 4 + off)


def emit_midline_writes_band(a, region, ctrl_base, band_id):
    """Performs multiple mid-line register writes ($2001, $2005, $2000) and a
    $2002 readback over ~16 scanlines, with piece gaps of 18..96 PPU dots.
    Returns total CPU cycles consumed."""
    # Gaps in CPU cycles (6..30 cycles -> 18..96 dots) across several lines.
    gaps = (6, 9, 14, 22, 30) if region != "pal" else (6, 8, 13, 20, 28)
    two_lines = _lines_cycles(region, 2)
    three_lines = _lines_cycles(region, 3)
    total = 0

    # Write pair 1: $2001 emphasis/greyscale + $2005 fine_x across gap[0] & gap[1].
    a.imm(LDA_IMM, 0x1E | ((band_id & 3) << 5) | (band_id & 1))  # 2
    a.abs(STA_ABS, 0x2001)                                       # 4
    emit_gap(a, gaps[0] - 6)
    a.imm(LDA_ZP, 0x00)                                          # 3
    a.imm(EOR_IMM, (band_id * 17 + 3) & 0xFF)                    # 2
    a.abs(STA_ABS, 0x2005)                                       # 4
    emit_gap(a, gaps[1] - 6)
    a.imm(LDA_IMM, 0x1E)                                         # 2
    a.abs(STA_ABS, 0x2001)                                       # 4
    used = 6 + (gaps[0] - 6) + 9 + (gaps[1] - 6) + 6
    emit_delay_const(a, two_lines - used)
    total += two_lines

    # Write pair 2: $2005 + $2000 + $2002 readback across gap[2] & gap[3].
    a.imm(LDA_ZP, 0x00)                                          # 3
    a.imm(ADC_IMM, band_id * 5 + 1)                              # 2
    a.abs(STA_ABS, 0x2005)                                       # 4
    emit_gap(a, gaps[2] - 6)
    a.imm(LDA_IMM, ctrl_base | (band_id & 3))                    # 2
    a.abs(STA_ABS, 0x2000)                                       # 4
    emit_gap(a, gaps[3] - 4)
    a.abs(LDA_ABS, 0x2002)                                       # 4
    a.imm(EOR_ZP, 0x02)                                          # 3
    a.imm(STA_ZP, 0x02)                                          # 3
    used = 9 + (gaps[2] - 6) + 6 + (gaps[3] - 4) + 10
    emit_delay_const(a, three_lines - used)
    total += three_lines

    # Write pair 3: $2001 + $2005 across gap[4], then restore $2000/$2001 + read $2002.
    a.imm(LDA_IMM, 0x5E)                                         # 2
    a.abs(STA_ABS, 0x2001)                                       # 4
    emit_gap(a, gaps[4] - 6)
    a.imm(LDA_IMM, 0x1E)                                         # 2
    a.abs(STA_ABS, 0x2001)                                       # 4
    a.imm(LDA_IMM, ctrl_base)                                    # 2
    a.abs(STA_ABS, 0x2000)                                       # 4
    a.abs(LDA_ABS, 0x2002)                                       # 4
    a.imm(EOR_ZP, 0x02)                                          # 3
    a.imm(STA_ZP, 0x02)                                          # 3
    used = 6 + (gaps[4] - 6) + 22
    emit_delay_const(a, three_lines - used)
    total += three_lines

    return total


def build_sprite_counts_rom(region, tall):
    """NROM ROM exercising 0, 3 (including sprite 63), 8, 9, and late-OAM 9-sprite
    bands in either 8x8 (`tall=False`) or 8x16 (`tall=True`) mode, with mid-line
    register writes and `$2002` readbacks swept +1 CPU cycle/frame."""
    ctrl_base = 0xA0 if tall else 0x80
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
    a.imm(STA_ZP, 0x02)  # $2002 readback checksum
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    emit_common_ppu_init(a, fill_chr_ram=False)
    emit_solid_nametable(a)

    # Disjoint OAM slots across bands (1..63, plus slot 0 in Band 2):
    # - Band 0 (lines 16..31): 0 sprites
    # - Band 1 (lines 48..63): 3 sprites at slots 5, 29, 63 (Y=47 -> visible 48..55/63)
    # - Band 2 (lines 84..99): 8 sprites at slots 0, 7, 14, 21, 28, 35, 42, 49 (Y=83)
    # - Band 3 (lines 120..135): 9 sprites at slots 1, 8, 15, 22, 29->30, 36, 43, 50, 58 (Y=119)
    # - Band 4 (lines 160..175): 9 sprites clustered at slots 51..57, 59, 60 (Y=159)
    entries = []
    # Band 1: 3 sprites (including sprite 63!)
    for idx, (slot, sx) in enumerate(((5, 20), (29, 100), (63, 210))):
        entries.append((slot, 47, 0x04 + idx * 2, idx & 3, sx))
    # Band 2: 8 sprites (slot 0 triggers sprite 0 hit at X=120 over solid BG)
    for idx, slot in enumerate((0, 7, 14, 21, 28, 35, 42, 49)):
        tile = 0x01 if slot == 0 else (0x04 + ((idx * 2) & 0x0E))
        sx = 120 if slot == 0 else (12 + idx * 28)
        entries.append((slot, 83, tile, (idx & 3) | (0x40 if idx & 1 else 0), sx))
    # Band 3: 9 sprites (triggers sprite overflow!)
    for idx, slot in enumerate((1, 8, 15, 22, 30, 36, 43, 50, 58)):
        entries.append((slot, 119, 0x06 + ((idx * 2) & 0x0E), idx & 3, 8 + idx * 26))
    # Band 4: 9 sprites clustered late in OAM (long next_inside skip then 8 copies + overflow)
    for idx, slot in enumerate((51, 52, 53, 54, 55, 56, 57, 59, 60)):
        entries.append((slot, 159, 0x02 + ((idx * 2) & 0x0E), (idx & 3) | 0x20, 16 + idx * 24))
    emit_oam_indexed(a, entries)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, ctrl_base)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    emit_idle_sled(a)

    # ---- NMI ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.imm(INC_ZP, 0x00)

    # Fold $02 checksum into nametable row 0 so any $2002 divergence alters video too.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2007)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, ctrl_base)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Wait to line 16 (~630 cycles already spent in NMI), then sweep +1 CPU cycle/frame.
    emit_delay_const(a, _vblank_to_line(region, 16) - 630)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    # Band 0 (0 sprites), Band 1 (3 sprites), Band 2 (8 sprites + spr0),
    # Band 3 (9 sprites -> overflow), Band 4 (late-OAM 9 sprites).
    band_starts = (16, 48, 84, 120, 160)
    for idx, start_line in enumerate(band_starts):
        used = emit_midline_writes_band(a, region, ctrl_base, idx)
        if idx + 1 < len(band_starts):
            delta = _lines_cycles(region, band_starts[idx + 1] - start_line) - used
            emit_delay_const(a, delta)

    a.imm(LDA_IMM, ctrl_base)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 601 + int(tall)) + bank, _chr_with_edge_tiles(8192, 602 + int(tall)), mapper=0, flags6=1)


def build_sprite0_toggle_rom(region):
    """Toggles sprite 0 on and off the evaluated lines on alternating frames, cycling
    8x8 and 8x16 modes and sweeping mid-line writes across dot 65/66 and the whole line."""
    a = Asm(0xE000)
    emit_delay_helpers(a)

    a.label("s0_xs")
    a.emit(0, 8, 80, 180, 248, 254, 4, 120)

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
    emit_solid_nametable(a)

    entries = [
        (0, 23, 0x01, 0x00, 80),
        (2, 23, 0x04, 0x01, 20),
        (11, 23, 0x06, 0x02, 100),
        (25, 23, 0x08, 0x03, 160),
        (44, 23, 0x0A, 0x21, 200),
        (62, 23, 0x0C, 0x42, 236),
    ]
    emit_oam_indexed(a, entries)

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

    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.imm(INC_ZP, 0x00)

    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2007)

    # Even frames: sprite 0 ON (Y=23); odd frames: sprite 0 OFF (Y=$F0).
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x01)
    a.br(BNE, "s0_off")
    a.imm(LDA_IMM, 23)
    a.abs_label(JMP_ABS, "s0_y_done")
    a.label("s0_off")
    a.imm(LDA_IMM, 0xF0)
    a.label("s0_y_done")
    a.abs(STA_ABS, 0x0200)

    # Vary sprite 0 X across 8 columns.
    a.imm(LDA_ZP, 0x00)
    a.emit(LSR_A)
    a.imm(AND_IMM, 0x07)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "s0_xs")
    a.abs(STA_ABS, 0x0203)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Alternate 8x8 and 8x16 every 2 frames.
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x02)
    a.emit(ASL_A, ASL_A, ASL_A, ASL_A)  # bit 1 -> bit 5 ($20)
    a.imm(ORA_IMM, 0x80)
    a.imm(STA_ZP, 0x04)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Start on line 23 (evaluation of line 24, where sprite 0 starts) and sweep +1 CPU cyc/frame.
    emit_delay_const(a, _vblank_to_line(region, 23) - 700)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    # Series of mid-line writes and $2002 reads across lines 23..40 (18..75 dot pieces).
    for idx, gap in enumerate((6, 7, 10, 15, 22, 12, 8, 18)):
        a.imm(LDA_ZP, 0x00)           # 3
        a.imm(EOR_IMM, idx * 13 + 1)  # 2
        a.abs(STA_ABS, 0x2005)        # 4
        emit_gap(a, gap - 4)
        a.abs(LDA_ABS, 0x2002)        # 4
        a.imm(EOR_ZP, 0x02)           # 3
        a.imm(STA_ZP, 0x02)           # 3
        a.imm(LDA_IMM, 0x1E | ((idx & 1) << 5))  # 2
        a.abs(STA_ABS, 0x2001)        # 4
        emit_delay_const(a, _lines_cycles(region, 2) - (25 + gap - 4))

    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 611) + bank, _chr_with_edge_tiles(8192, 612), mapper=0, flags6=1)


def build_nonzero_oamaddr_rom(region):
    """Keeps rendering OFF across VBlank and the pre-render line, writes a non-zero
    `OAMADDR` (covering 16 aligned and misaligned values including `$FC..$FF`),
    then turns rendering ON during visible line 2 so sprite evaluation begins with
    `OAMADDR != 0`. Also performs mid-line `$2003` writes followed by mid-line pieces."""
    a = Asm(0xE000)
    emit_delay_helpers(a)

    # 16 non-zero OAMADDR start values: 6 aligned (including $FC) + 10 misaligned (including $FD..$FF).
    a.label("oam_starts")
    a.emit(0x04, 0x08, 0x20, 0x80, 0xF8, 0xFC, 0x01, 0x02, 0x03, 0x05, 0x1E, 0x7F, 0xFB, 0xFD, 0xFE, 0xFF)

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
    emit_solid_nametable(a)

    # Populate OAM with sprites across lines 2..40 and varied tile/attr/X bytes
    # (some equal to line numbers 2..20 so misaligned OAMADDR finds hits too!).
    sprites = []
    for i in range(64):
        if i % 7 == 0:
            y = 2 + (i // 7) * 2
        elif i >= 56:
            y = 3
        else:
            y = 0xF0
        tile = 3 if (i % 5 == 0) else (0x04 + (i & 0x0F))
        attr = (i & 3) | (0x02 if (i & 1) else 0x00)
        x = (i * 19 + 4) & 0xFF
        sprites.append((y, tile, attr, x))
    emit_oam_sprites(a, sprites)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x00)  # rendering OFF during VBlank / pre-render
    a.abs(STA_ABS, 0x2001)
    emit_idle_sled(a)

    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.imm(INC_ZP, 0x00)

    # Keep rendering OFF throughout VBlank and pre-render so OAMADDR is preserved!
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)

    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2007)

    # Refresh OAM via DMA (resets OAMADDR to 0), then set non-zero OAMADDR via $2003.
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x0F)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "oam_starts")
    a.abs(STA_ABS, 0x2003)

    # Alternate 8x8 and 8x16 every 16 frames (bit 4 -> bit 5).
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x10)
    a.emit(ASL_A)
    a.imm(ORA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)

    # Wait past pre-render into visible line 2 (sweeping +1 CPU cycle/frame),
    # then turn rendering ON while OAMADDR != 0!
    emit_delay_const(a, _vblank_to_line(region, 2) - 670)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)  # rendering begins here with OAMADDR != 0!

    # Mid-line pieces right on lines 2..14 (first line has non-zero OAMADDR!).
    for idx, gap in enumerate((7, 11, 16, 24, 9, 19)):
        emit_gap(a, gap)
        a.imm(LDA_ZP, 0x00)           # 3
        a.imm(EOR_IMM, idx * 11 + 5)  # 2
        a.abs(STA_ABS, 0x2005)        # 4
        emit_gap(a, 10)
        a.abs(LDA_ABS, 0x2002)        # 4
        a.imm(EOR_ZP, 0x02)           # 3
        a.imm(STA_ZP, 0x02)           # 3
        emit_delay_const(a, _lines_cycles(region, 2) - (gap + 29))

    # Also test a mid-line $2003 write while rendering is ON, followed by mid-line pieces.
    a.imm(LDA_ZP, 0x00)
    a.imm(EOR_IMM, 0x03)
    a.imm(AND_IMM, 0x0F)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "oam_starts")
    a.abs(STA_ABS, 0x2003)
    for gap in (8, 15, 25):
        emit_gap(a, gap)
        a.imm(LDA_IMM, 0x3E if gap == 15 else 0x1E)
        a.abs(STA_ABS, 0x2001)
        emit_gap(a, 12)
        a.abs(LDA_ABS, 0x2002)
        a.imm(EOR_ZP, 0x02)
        a.imm(STA_ZP, 0x02)
        emit_delay_const(a, _lines_cycles(region, 2) - (gap + 28))

    # Turn rendering off before VBlank so the next frame starts clean with OAMADDR != 0.
    emit_delay_const(a, _lines_cycles(region, 12))
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 621) + bank, _chr_with_edge_tiles(8192, 622), mapper=0, flags6=1)


def build_overflow_readback_rom(region):
    """Tests `$2002` overflow flag readback across many dots on:
    - Layout 0: 8 sprites on line 32 (no overflow) + 9th sprite on line 72 (overflow);
    - Layout 1: 8 sprites at slots 0..7 + 9th sprite at slot 63 on line 32;
    - Layout 2: 8 sprites at slots 0..7 on line 32 + slots 8..9 off-screen Y=$F0 with
      slot 9 byte 1 (tile) = 31 triggering the diagonal OAM overflow bug on line 32!
    Toggles 8x8 and 8x16 every 6 frames and sweeps +1 CPU cycle/frame."""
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
    a.imm(STA_ZP, 0x03)  # layout index 0..2
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    emit_common_ppu_init(a, fill_chr_ram=False)
    emit_solid_nametable(a)

    # Base OAM: slots 0..7 at Y=31 (line 32), slots 20..28 at Y=71 (line 72, 9 sprites).
    entries = []
    for i in range(8):
        entries.append((i, 31, 0x04 + i * 2, i & 3, 12 + i * 28))
    for i in range(9):
        entries.append((20 + i, 71, 0x06 + (i & 7) * 2, i & 3, 8 + i * 26))
    emit_oam_indexed(a, entries)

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

    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.imm(INC_ZP, 0x00)

    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2007)

    # Reset slots 8, 9, and 63 to off-screen first, then configure layout 0/1/2.
    a.imm(LDA_IMM, 0xF0)
    a.abs(STA_ABS, 0x0200 + 8 * 4)
    a.abs(STA_ABS, 0x0200 + 9 * 4)
    a.abs(STA_ABS, 0x0200 + 9 * 4 + 1)
    a.abs(STA_ABS, 0x0200 + 63 * 4)

    a.imm(LDA_ZP, 0x03)
    a.br(BEQ, "lay_done")          # Layout 0: 8 on line 32, 9 on line 72
    a.imm(CMP_IMM, 0x01)
    a.br(BNE, "lay_2")
    # Layout 1: 9th sprite at slot 63 on line 32!
    a.imm(LDA_IMM, 31)
    a.abs(STA_ABS, 0x0200 + 63 * 4)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x0200 + 63 * 4 + 1)
    a.abs_label(JMP_ABS, "lay_done")
    a.label("lay_2")
    # Layout 2: slots 8 & 9 have Y=$F0 (off-screen), and slot 9 byte 1 = 31 (diagonal overflow bug!).
    a.imm(LDA_IMM, 31)
    a.abs(STA_ABS, 0x0200 + 9 * 4 + 1)

    a.label("lay_done")
    # Advance layout index 0 -> 1 -> 2 -> 0.
    a.imm(INC_ZP, 0x03)
    a.imm(LDA_ZP, 0x03)
    a.imm(CMP_IMM, 0x03)
    a.br(BCC, "lay_ok")
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x03)
    a.label("lay_ok")

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Toggle 8x8 / 8x16 via frame bit 2 ($04 -> $20).
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x04)
    a.emit(ASL_A, ASL_A, ASL_A)
    a.imm(ORA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Wait to line 31 (evaluation of line 32!) and sweep +1 CPU cycle/frame.
    emit_delay_const(a, _vblank_to_line(region, 31) - 700)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    # Dense mid-line $2002 readbacks + $2005/$2001 writes across lines 31..41.
    for idx, gap in enumerate((6, 8, 12, 18, 10, 14)):
        a.abs(LDA_ABS, 0x2002)        # 4
        a.imm(EOR_ZP, 0x02)           # 3
        a.imm(STA_ZP, 0x02)           # 3
        emit_gap(a, gap - 4)
        a.imm(LDA_ZP, 0x00)           # 3
        a.imm(ADC_IMM, idx * 7 + 1)   # 2
        a.abs(STA_ABS, 0x2005)        # 4
        emit_gap(a, 8)
        a.abs(LDA_ABS, 0x2002)        # 4
        a.imm(EOR_ZP, 0x02)           # 3
        a.imm(STA_ZP, 0x02)           # 3
        emit_delay_const(a, _lines_cycles(region, 2) - (37 + gap - 4))

    # Jump to line 71 (evaluation of line 72, 9 sprites) and read $2002 across lines 71..79.
    emit_delay_const(a, _lines_cycles(region, 28))
    for idx, gap in enumerate((7, 11, 16, 20)):
        a.imm(LDA_IMM, 0x1E | ((idx & 1) << 6))  # 2
        a.abs(STA_ABS, 0x2001)                   # 4
        emit_gap(a, gap - 4)
        a.abs(LDA_ABS, 0x2002)                   # 4
        a.imm(EOR_ZP, 0x02)                      # 3
        a.imm(STA_ZP, 0x02)                      # 3
        emit_delay_const(a, _lines_cycles(region, 2) - (16 + gap - 4))

    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 631) + bank, _chr_with_edge_tiles(8192, 632), mapper=0, flags6=1)


class StripSpritesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ratnes_strip_sprites_")
        self.addCleanup(self.tmp.cleanup)

    def _path(self, name):
        return os.path.join(self.tmp.name, name)

    def _run(self, rom_path, tag, *options):
        state = self._path(tag + ".state")
        wav = self._path(tag + ".wav")
        done = ratnes(
            "run", rom_path, "--hash-every", "1",
            "--save-state", state, "--wav", wav, *options,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(state, "rb") as f:
            st = f.read()
        with open(wav, "rb") as f:
            au = f.read()
        return done.stdout, st, au

    def _compare(self, rom, tag, frames, *options):
        rom_path = self._path(tag + ".nes")
        with open(rom_path, "wb") as f:
            f.write(rom)
        cov_path = self._path(tag + ".cov")
        opts = ("--frames", str(frames), *options)
        blocks = self._run(rom_path, tag + "_blocks", *opts)
        cycles = self._run(rom_path, tag + "_cycles", "--coverage", cov_path, *opts)
        self.assertEqual(blocks[1], cycles[1], f"console state differs ({tag})")
        self.assertEqual(blocks[2], cycles[2], f"audio differs ({tag})")
        self.assertEqual(blocks[0], cycles[0], f"frame hashes differ ({tag})")
        pictures = {part for part in blocks[0].split() if part.startswith(b"sha256=")}
        self.assertGreater(len(pictures), frames // 3, f"too few distinct frames ({tag})")
        return parse_coverage(cov_path)

    def test_sprite_counts_and_sizes_midline(self):
        for tall in (False, True):
            size_tag = "8x16" if tall else "8x8"
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(size=size_tag, region=region):
                    cov = self._compare(
                        build_sprite_counts_rom(region, tall),
                        f"counts_{size_tag}_{region}",
                        40,
                        "--region",
                        region,
                    )
                    self.assertGreater(cov.get("ppu.w2005_rendering.visible", 0), 100)
                    self.assertGreater(cov.get("ppu.r2002.total", 0), 100)
                    self.assertGreaterEqual(cov.get("ppu.spr0_hit.sets", 0), 30)
                    self.assertGreaterEqual(cov.get("ppu.sprite_overflow.sets", 0), 30)
                    if tall:
                        self.assertGreater(cov.get("ppu.sprite_8x16_cycles", 0), 100000)
                    else:
                        self.assertEqual(cov.get("ppu.sprite_8x16_cycles", 0), 0)

    def test_sprite0_on_and_off_midline(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                cov = self._compare(
                    build_sprite0_toggle_rom(region),
                    f"spr0_toggle_{region}",
                    48,
                    "--region",
                    region,
                )
                self.assertGreater(cov.get("ppu.w2005_rendering.visible", 0), 50)
                self.assertGreater(cov.get("ppu.r2002.total", 0), 100)
                # Sprite 0 hits on even frames and misses on odd frames.
                self.assertGreaterEqual(cov.get("ppu.spr0_hit.sets", 0), 16)
                self.assertLess(cov.get("ppu.spr0_hit.sets", 0), 36)
                self.assertGreater(cov.get("ppu.sprite_8x16_cycles", 0), 10000)

    def test_nonzero_oamaddr_when_rendering_begins(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                cov = self._compare(
                    build_nonzero_oamaddr_rom(region),
                    f"oamaddr_{region}",
                    48,
                    "--region",
                    region,
                )
                self.assertGreaterEqual(cov.get("ppu.render_on.visible", 0), 36)
                self.assertGreater(cov.get("ppu.w2005_rendering.visible", 0), 100)
                self.assertGreater(cov.get("ppu.r2002.total", 0), 80)
                self.assertGreater(cov.get("ppu.sprite_8x16_cycles", 0), 10000)

    def test_overflow_flag_readback_all_phases(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                cov = self._compare(
                    build_overflow_readback_rom(region),
                    f"overflow_{region}",
                    48,
                    "--region",
                    region,
                )
                self.assertGreaterEqual(cov.get("ppu.sprite_overflow.sets", 0), 36)
                self.assertGreater(cov.get("ppu.r2002.total", 0), 200)
                self.assertGreater(cov.get("ppu.w2005_rendering.visible", 0), 100)
                self.assertGreater(cov.get("ppu.sprite_8x16_cycles", 0), 10000)


if __name__ == "__main__":
    unittest.main()
