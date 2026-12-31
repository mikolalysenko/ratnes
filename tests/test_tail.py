"""Fast-path vs single-cycle equivalence for taking four-dot steps after the picture
(dots 257..340 of a visible scanline) in `ppu::tail::run`, `dots::one_by_one`, and
`lag::one_by_one` across NROM, MMC3 (and Acclaim MC-ACC), MMC2, and MMC5.

Exercises:
1. Sweeps accesses across EVERY dot from 250 to 345 (covering pre-257 edge, dot 257
   last-pixels + horizontal copy, dots 257..320 sprite name/pattern fetches, dots 321..336
   next-line BG prefetch, dots 337..340 unused nametables + line-end counting reset, and
   dots 0..4 of the following scanline) by sweeping +1 CPU cycle per frame over 44 frames
   with three copies spaced by `_step_cycles` (+1.0 dot each) on NTSC, PAL, and Dendy.
2. All required access types: reads of $2002, writes to $2000, $2001, $2005, $2006,
   writes to $2003, and writes/reads of $2004 (testing OAMADDR, secondary OAM `oam2_addr` /
   `oam2_overflow` / `oam_read_latch`, and `tail::in_turn`), including paired accesses
   separated by 8..12 CPU cycles inside dots 257..340 so `tail::run` runs both between
   mid-tail accesses and to the end of the line.
3. Sprites of BOTH sizes (8x8 and 8x16) in BOTH pattern table halves ($0000 and $1000,
   including mixed odd/even 8x16 tile indices, partial secondary OAM, full 8-sprite lines,
   and 9-sprite overflow lines).
4. Four board families on NTSC, PAL, and Dendy:
   - NROM (mapper 0, `dots::one_by_one` -> `ppu::tail::run`),
   - MMC3 (mapper 4, submapper 0) and Acclaim MC-ACC (mapper 4, submapper 3) with scanline
     IRQs enabled (`lag::one_by_one` -> `step_tail`, `tail_mmc3_four`),
   - MMC2 (mapper 9) with $FD/$FE tiles in both sprites (dots 261..320) and next-line BG
     prefetch (dots 321..336),
   - MMC5 (mapper 5) with scanline IRQs ($5203/$5204), extended attributes ($5104=1),
     vertical split screen ($5200..$5202), and 8x8/8x16 sprite vs BG CHR bank switching
     (`lag::one_by_one` -> `step_tail`, `tail_mmc5_four`).

References:
- https://www.nesdev.org/wiki/PPU_rendering#Cycles_257-320
- https://www.nesdev.org/wiki/PPU_rendering#Cycles_321-336
- https://www.nesdev.org/wiki/PPU_rendering#Cycles_337-340
- https://www.nesdev.org/wiki/PPU_sprite_evaluation
- https://www.nesdev.org/wiki/MMC2#CHR_banking
- https://www.nesdev.org/wiki/MMC3#IRQ_Specifics
- https://www.nesdev.org/wiki/MMC5#Scanline_Detection_and_Scanline_IRQ"""
import os
import tempfile
import unittest

from harness import ines, ratnes
from test_halves import (
    ADC_IMM,
    AND_IMM,
    ASL_A,
    BEQ,
    BIT_ABS,
    BNE,
    BPL,
    CLC,
    CLD,
    CLI,
    CMP_IMM,
    DEY,
    EOR_IMM,
    EOR_ZP,
    INC_ZP,
    INX,
    JMP_ABS,
    JSR,
    LDA_ABS,
    LDA_IMM,
    LDA_ZP,
    LDX_IMM,
    LDY_IMM,
    ORA_IMM,
    PHA,
    PLA,
    RTI,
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
    _step_cycles,
    _vblank_to_line,
    emit_common_ppu_init,
    emit_delay_const,
    emit_delay_helpers,
    emit_idle_sled,
    emit_oam_sprites,
    nes2_rom,
)
from test_pieces import emit_gap


def _tail_sprites(mmc2=False):
    """Up to 64 OAM sprites placed across lines 12..120 so swept tail scanlines cover:
    - 8 full sprites mixing even and odd tile numbers (both halves in 8x16 mode),
    - partial secondary OAM (5 sprites, leaving slots 5..7 empty $FF),
    - 9 sprites on one band (triggering `oam2_overflow` / `sprite_overflow_pending`),
    - and for MMC2, tiles $FD/$FE in sprite slots so dots 261..320 flip the CHR latches."""
    sprites = []
    # Band 0 (Y=11 -> lines 12..19 in 8x8, 12..27 in 8x16): 8 sprites mixing odd & even tiles.
    tiles0 = (0x01, 0xFD, 0x02, 0xFE, 0x03, 0xFC, 0x05, 0xFF) if mmc2 else (0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08)
    for i, (t, x) in enumerate(zip(tiles0, (4, 24, 52, 84, 120, 156, 196, 244))):
        sprites.append((11, t, (i & 3) | (0x20 if (i & 1) else 0) | (0x40 if (i & 2) else 0), x))
    # Band 1 (Y=27 -> lines 28..35 / 28..43): 9 sprites -> triggers sprite overflow!
    tiles1 = (0xFD, 0x02, 0xFE, 0x04, 0x05, 0xFD, 0x07, 0xFE, 0x09) if mmc2 else (0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18)
    for i, (t, x) in enumerate(zip(tiles1, (8, 32, 56, 80, 104, 128, 160, 200, 240))):
        sprites.append((27, t, (i & 3) | (0x80 if (i & 1) else 0), x))
    # Band 2 (Y=43 -> lines 44..51 / 44..59): 5 sprites -> partial secondary OAM (slots 5..7 empty).
    tiles2 = (0xFE, 0x01, 0xFD, 0x06, 0x07) if mmc2 else (0x21, 0x22, 0x23, 0x24, 0x25)
    for i, (t, x) in enumerate(zip(tiles2, (12, 64, 116, 172, 228))):
        sprites.append((43, t, i & 3, x))
    # Band 3 (Y=59 -> lines 60..67 / 60..75): 8 sprites, alternating odd/even tiles, right-edge X=248..255.
    tiles3 = (0x01, 0xFD, 0x03, 0xFE, 0x05, 0xFD, 0x07, 0xFE) if mmc2 else (0x31, 0x30, 0x33, 0x32, 0x35, 0x34, 0x37, 0x36)
    for i, (t, x) in enumerate(zip(tiles3, (0, 7, 8, 72, 136, 200, 248, 253))):
        sprites.append((59, t, (i & 3) | (0xC0 if (i & 2) else 0), x))
    # Band 4 (Y=75 -> lines 76..83 / 76..91): 8 sprites, all high-half odd tiles in 8x16.
    tiles4 = (0xFD, 0xFF, 0x01, 0x03, 0xFD, 0x07, 0x09, 0x0B) if mmc2 else (0x41, 0x43, 0x45, 0x47, 0x49, 0x4B, 0x4D, 0x4F)
    for i, (t, x) in enumerate(zip(tiles4, (16, 44, 76, 108, 140, 176, 212, 246))):
        sprites.append((75, t, i & 3, x))
    # Band 5 (Y=91 -> lines 92..99 / 92..107): 8 sprites, all low-half even tiles in 8x16.
    tiles5 = (0xFE, 0xFC, 0x02, 0x04, 0xFE, 0x06, 0x08, 0x0A) if mmc2 else (0x50, 0x52, 0x54, 0x56, 0x58, 0x5A, 0x5C, 0x5E)
    for i, (t, x) in enumerate(zip(tiles5, (20, 48, 88, 124, 152, 184, 220, 250))):
        sprites.append((91, t, (i & 3) | 0x20, x))
    assert len(sprites) <= 64
    return sprites


def emit_tail_access_sweep(a, region, include_mmc5_status=False):
    """Emits 7 access families ($2002 read, $2000 write, $2001 write, $2005 write, $2006 write,
    $2003 write, $2004 write+read), each repeated 3 times (NTSC/Dendy, 3 dots/cyc) or 4 times
    (PAL, 3.2 dots/cyc) separated by `_step_cycles(region)` (+1.0 PPU dot per copy). Sweeping
    +1 CPU cycle/frame across 48 frames therefore hits EVERY integer dot from 250 to 345 for
    every access family on NTSC, PAL, and Dendy.

    On copy 1 of each family, a second access follows 8..12 CPU cycles (~24..38 dots) later so
    `ppu::tail::run` is exercised both between two mid-tail accesses and from a mid-tail access
    to the end of the scanline."""
    step = _step_cycles(region)
    n_phases = 4 if region == "pal" else 3

    def after_phase(phase, used):
        # Earlier phases advance +1.0 dot (`step`); the last phase steps back (`step - 1`:
        # -2.0 dots on NTSC/Dendy so net 0.0 per family, -2.2 dots on PAL so net +0.8 per family).
        emit_delay_const(a, (step - 1 if phase == n_phases - 1 else step) - used)

    # 1. Reads of $2002 (3/4 dot phases; copy 1 adds a second read 10 cyc later, or $5204 on MMC5).
    for phase in range(n_phases):
        a.abs(LDA_ABS, 0x2002)     # 4  (primary read at +4 cyc)
        a.imm(EOR_ZP, 0x02)        # 3
        a.imm(STA_ZP, 0x02)        # 3  (10)
        if phase == 1:
            a.abs(LDA_ABS, 0x5204 if include_mmc5_status else 0x2002)  # 4 (+10 cyc = ~30 dots later)
            a.imm(EOR_ZP, 0x02)    # 3
            a.imm(STA_ZP, 0x02)    # 3  (20)
            used = 20
        else:
            used = 10
        after_phase(phase, used)

    # 2. Writes to $2000 (switching BG half, SPR half, 8x8/8x16, nametable bits).
    ctrl_vals = (0x88, 0xB9, 0x92, 0xA0)[:n_phases]
    for phase, val in enumerate(ctrl_vals):
        a.imm(LDA_IMM, val)        # 2
        a.abs(STA_ABS, 0x2000)     # 4  (primary write at +6 cyc)
        if phase == 1:
            emit_gap(a, 6)         # 6
            a.imm(LDA_IMM, 0xA8)   # 2
            a.abs(STA_ABS, 0x2000) # 4  (+12 cyc = ~36 dots later)
            used = 18
        else:
            used = 6
        after_phase(phase, used)

    # 3. Writes to $2001 (greyscale, emphasis, clipping; copy 1 pairs a second write 10 cyc later).
    mask_vals = (0x1F, 0x5E, 0x9A, 0x3C)[:n_phases]
    for phase, val in enumerate(mask_vals):
        a.imm(LDA_IMM, val)        # 2
        a.abs(STA_ABS, 0x2001)     # 4  (primary write at +6 cyc)
        if phase == 1:
            emit_gap(a, 4)         # 4
            a.imm(LDA_IMM, 0x1E)   # 2
            a.abs(STA_ABS, 0x2001) # 4  (+10 cyc = ~30 dots later)
            used = 16
        else:
            used = 6
        after_phase(phase, used)

    # 4. Writes to $2005 (fine_x / coarse scroll; copy 1 pairs a second write 10 cyc later).
    for phase in range(n_phases):
        a.imm(LDA_ZP, 0x00)        # 3
        a.imm(EOR_IMM, 0x15 + phase * 11)  # 2
        a.abs(STA_ABS, 0x2005)     # 4  (primary write at +9 cyc)
        if phase == 1:
            emit_gap(a, 4)         # 4
            a.imm(LDA_IMM, 0x23)   # 2
            a.abs(STA_ABS, 0x2005) # 4  (+10 cyc = ~30 dots later)
            used = 19
        else:
            used = 9
        after_phase(phase, used)

    # 5. Writes to $2006 (first & second writes; copy 1 separates the pair by 10 cyc,
    #    other copies place the second write right at the swept dot to stress t->v vs dot 257).
    addr_pairs = ((0x21, 0x45), (0x22, 0x8A), (0x20, 0xC3), (0x23, 0x17))[:n_phases]
    for phase, (hi, lo) in enumerate(addr_pairs):
        if phase == 1:
            a.imm(LDA_IMM, hi)     # 2
            a.abs(STA_ABS, 0x2006) # 4  (write 1 at +6 cyc)
            emit_gap(a, 4)         # 4
            a.imm(LDA_IMM, lo)     # 2
            a.abs(STA_ABS, 0x2006) # 4  (write 2 at +16 cyc = ~30 dots later)
            used = 16
        else:
            a.imm(LDA_IMM, hi)     # 2
            a.abs(STA_ABS, 0x2006) # 4  (write 1 at +6 cyc)
            a.imm(LDA_IMM, lo)     # 2
            a.abs(STA_ABS, 0x2006) # 4  (write 2 at +12 cyc)
            used = 12
        after_phase(phase, used)

    # 6. Writes to $2003 (OAMADDR; copy 1 reads $2004 10 cyc later to observe `oam_read_latch`).
    oam_addrs = (0x08, 0x24, 0x5C, 0x80)[:n_phases]
    for phase, addr in enumerate(oam_addrs):
        a.imm(LDA_IMM, addr)       # 2
        a.abs(STA_ABS, 0x2003)     # 4  (primary write at +6 cyc)
        if phase == 1:
            emit_gap(a, 6)         # 6
            a.abs(LDA_ABS, 0x2004) # 4  (+10 cyc = ~30 dots later)
            a.imm(EOR_ZP, 0x02)    # 3
            a.imm(STA_ZP, 0x02)    # 3
            used = 22
        else:
            used = 6
        after_phase(phase, used)

    # 7. Writes and reads of $2004 (OAMDATA during rendering; copy 1 pairs write then read 10 cyc later).
    oam_vals = (0x33, 0x67, 0x9B, 0xC5)[:n_phases]
    for phase, val in enumerate(oam_vals):
        a.imm(LDA_IMM, val)        # 2
        a.abs(STA_ABS, 0x2004)     # 4  (primary write at +6 cyc)
        if phase == 1:
            emit_gap(a, 6)         # 6
            a.abs(LDA_ABS, 0x2004) # 4  (+10 cyc = ~30 dots later)
            a.imm(EOR_ZP, 0x02)    # 3
            a.imm(STA_ZP, 0x02)    # 3
            used = 22
        else:
            a.abs(LDA_ABS, 0x2004) # 4  (immediate read after write)
            a.imm(EOR_ZP, 0x02)    # 3
            a.imm(STA_ZP, 0x02)    # 3
            used = 16
        after_phase(phase, used)


def build_nrom_tail_rom(region):
    """NROM ROM sweeping $2002/$2000/$2001/$2005/$2006/$2003/$2004 across every dot 250..345
    with both 8x8 and 8x16 sprites in both pattern halves."""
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
    a.imm(STA_ZP, 0x02)  # $2002/$2004 checksum
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    emit_common_ppu_init(a, fill_chr_ram=False)
    emit_oam_sprites(a, _tail_sprites(mmc2=False))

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

    # Fold $2002/$2004 checksum into nametable row 0 so any difference changes video hashes.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2007)

    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2003)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Cycle fine_x (0..7) and all 8 combinations of PPUCTRL bits 3..5 (SPR half, BG half, 8x8/8x16).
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

    # Prologue is ~654 cycles; targeting (line 12, dot 204) at frame 0 puts frame 1..49 across
    # dots ~219..380 (strictly covering 250..345 on all 7 families and all 3 regions).
    emit_delay_const(a, _vblank_to_line(region, 12, extra_dots=204) - 654)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    emit_tail_access_sweep(a, region, include_mmc5_status=False)

    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 601) + bank, _chr_with_edge_tiles(8192, 602), mapper=0, flags6=1)


def build_mmc3_tail_rom(region, submapper=0):
    """MMC3 (submapper 0) or Acclaim MC-ACC (submapper 3) ROM with scanline IRQs enabled,
    sweeping $2002/$2000/$2001/$2005/$2006/$2003/$2004 across every dot 250..345 with both
    8x8 and 8x16 sprites in both pattern halves."""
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
    a.imm(STA_ZP, 0x02)  # $2002/$2004 checksum
    a.imm(STA_ZP, 0x04)  # IRQ count
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    a.abs(STA_ABS, 0xE000)
    for reg, bank_num in ((0, 0), (1, 2), (2, 4), (3, 5), (4, 6), (5, 7)):
        a.imm(LDA_IMM, reg)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_IMM, bank_num)
        a.abs(STA_ABS, 0x8001)

    emit_common_ppu_init(a, fill_chr_ram=False)
    emit_oam_sprites(a, _tail_sprites(mmc2=False))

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
    a.imm(EOR_ZP, 0x04)
    a.abs(STA_ABS, 0x2007)

    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2003)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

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

    # Arm MMC3 / MC-ACC scanline IRQ with varying latch (1..16) so IRQs fire right inside and
    # around the swept tail lines!
    a.abs(STA_ABS, 0xE000)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x0F)
    a.imm(ORA_IMM, 0x01)
    a.abs(STA_ABS, 0xC000)
    a.abs(STA_ABS, 0xC001)
    a.abs(STA_ABS, 0xE001)

    # Prologue ~684 cycles.
    emit_delay_const(a, _vblank_to_line(region, 12, extra_dots=204) - 684)
    a.emit(CLI)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    emit_tail_access_sweep(a, region, include_mmc5_status=False)

    a.emit(SEI)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(STA_ABS, 0xE000)
    a.imm(INC_ZP, 0x04)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x8000)
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x0F)
    a.abs(STA_ABS, 0x8001)
    a.imm(LDA_IMM, 19)
    a.abs(STA_ABS, 0xC000)
    a.abs(STA_ABS, 0xC001)
    a.abs(STA_ABS, 0xE001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    prg = _noise(24576, 610 + submapper) + bank
    chr_data = _chr_with_edge_tiles(32768, 620 + submapper)
    return nes2_rom(prg, chr_data, mapper=4, submapper=submapper)


def build_mmc2_tail_rom(region):
    """MMC2 (mapper 9) ROM with $FD/$FE latch-triggering tiles in BOTH OAM sprites (fetched in
    dots 261..320) AND nametable columns 0, 1, 2, 3, 16, 30, 31 (fetched in BG prefetch dots
    321..336), sweeping $2002/$2000/$2001/$2005/$2006/$2003/$2004 across every dot 250..345
    with both 8x8 and 8x16 sprites in both pattern halves."""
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

    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0xB000)
    a.abs(STA_ABS, 0xF000)
    a.imm(LDA_IMM, 0x01)
    a.abs(STA_ABS, 0xC000)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0xD000)
    a.imm(LDA_IMM, 0x03)
    a.abs(STA_ABS, 0xE000)

    emit_common_ppu_init(a, fill_chr_ram=False)

    # Place $FD at columns 0, 2, 16, 30 and $FE at columns 1, 3, 31 on every row so dots
    # 321..336 (first two tiles of next scanline) constantly trigger MMC2 CHR latch flips!
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x07)
    a.imm(LDX_IMM, 0x00)
    a.label("m2_nt")
    a.emit(TXA)
    a.imm(AND_IMM, 0x1F)
    a.imm(CMP_IMM, 0)
    a.br(BEQ, "m2_fd")
    a.imm(CMP_IMM, 2)
    a.br(BEQ, "m2_fd")
    a.imm(CMP_IMM, 16)
    a.br(BEQ, "m2_fd")
    a.imm(CMP_IMM, 30)
    a.br(BEQ, "m2_fd")
    a.imm(CMP_IMM, 1)
    a.br(BEQ, "m2_fe")
    a.imm(CMP_IMM, 3)
    a.br(BEQ, "m2_fe")
    a.imm(CMP_IMM, 31)
    a.br(BEQ, "m2_fe")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x29)
    a.imm(AND_IMM, 0x7F)
    a.br(BPL, "m2_put")
    a.label("m2_fd")
    a.imm(LDA_IMM, 0xFD)
    a.br(BNE, "m2_put")
    a.label("m2_fe")
    a.imm(LDA_IMM, 0xFE)
    a.label("m2_put")
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "m2_nt")
    a.emit(DEY)
    a.br(BNE, "m2_nt")

    emit_oam_sprites(a, _tail_sprites(mmc2=True))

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

    # Fold $2002/$2004 checksum into nametable row 0 so any drift changes frame hashes too.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2007)

    # Rotate the 4 CHR banks across all 8 available 4 KiB banks each frame.
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x07)
    a.abs(STA_ABS, 0xB000)
    a.emit(CLC)
    a.imm(ADC_IMM, 2)
    a.imm(AND_IMM, 0x07)
    a.abs(STA_ABS, 0xC000)
    a.emit(CLC)
    a.imm(ADC_IMM, 2)
    a.imm(AND_IMM, 0x07)
    a.abs(STA_ABS, 0xD000)
    a.emit(CLC)
    a.imm(ADC_IMM, 2)
    a.imm(AND_IMM, 0x07)
    a.abs(STA_ABS, 0xE000)

    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2003)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Cycle fine_x, fine_y, and all 8 PPUCTRL combos (8x8/8x16, BG/SPR halves).
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x00)
    a.emit(ASL_A, ASL_A, ASL_A)
    a.imm(AND_IMM, 0x38)
    a.imm(ORA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Prologue ~690 cycles.
    emit_delay_const(a, _vblank_to_line(region, 12, extra_dots=204) - 690)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    emit_tail_access_sweep(a, region, include_mmc5_status=False)

    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    prg = _noise(24576, 631) + bank
    chr_data = _chr_with_edge_tiles(32768, 632)
    return nes2_rom(prg, chr_data, mapper=9, submapper=0)


def build_mmc5_tail_rom(region):
    """MMC5 (mapper 5) ROM with extended attributes ($5104=1), vertical split screen ($5200..$5202),
    scanline IRQs ($5203/$5204), distinct sprite vs BG CHR banks ($5120..$512B), and both 8x8 and
    8x16 sprites in both pattern halves, sweeping $2002/$2000/$2001/$2005/$2006/$2003/$2004 (and
    $5204) across every dot 250..345."""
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
    a.imm(STA_ZP, 0x02)  # $2002/$2004/$5204 checksum
    a.imm(STA_ZP, 0x04)  # MMC5 IRQ counter
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    a.imm(LDA_IMM, 0x03)
    a.abs(STA_ABS, 0x5100)
    a.imm(LDA_IMM, 0x01)
    a.abs(STA_ABS, 0x5101)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x5104)
    a.imm(LDA_IMM, 0x44)
    a.abs(STA_ABS, 0x5105)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x5200)
    a.abs(STA_ABS, 0x5204)
    a.abs(STA_ABS, 0x5130)
    for reg, val in ((0x5123, 0), (0x5127, 1), (0x512B, 2)):
        a.imm(LDA_IMM, val)
        a.abs(STA_ABS, reg)

    for page in range(4):
        a.imm(LDX_IMM, 0x00)
        lbl = f"exram_t{page}"
        a.label(lbl)
        a.emit(TXA)
        a.imm(EOR_IMM, 0x5A ^ (page * 23))
        a.imm(AND_IMM, 0xCF)
        a.abs(STA_ABSX, 0x5C00 + page * 0x100)
        a.emit(INX)
        a.br(BNE, lbl)

    emit_common_ppu_init(a, fill_chr_ram=False)
    emit_oam_sprites(a, _tail_sprites(mmc2=False))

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

    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.abs(BIT_ABS, 0x5204)
    a.imm(INC_ZP, 0x00)

    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.imm(EOR_ZP, 0x04)
    a.abs(STA_ABS, 0x2007)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x5104)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x3F)
    a.emit(TAX)
    a.imm(LDA_ZP, 0x00)
    a.imm(EOR_IMM, 0xA5)
    a.imm(AND_IMM, 0xCF)
    a.abs(STA_ABSX, 0x5C40)
    a.imm(LDA_IMM, 0x01)
    a.abs(STA_ABS, 0x5104)

    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2003)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x0F)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x00)
    a.emit(ASL_A, ASL_A, ASL_A)
    a.imm(AND_IMM, 0x38)
    a.imm(ORA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Cycle 4 MMC5 configurations: split off/left/right x IRQ off/on.
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x03)
    a.br(BEQ, "m5t_0")
    a.imm(CMP_IMM, 1)
    a.br(BEQ, "m5t_1")
    a.imm(CMP_IMM, 2)
    a.br(BEQ, "m5t_2")
    a.imm(LDA_IMM, 0xC0 | 20)
    a.abs(STA_ABS, 0x5200)
    a.imm(LDA_ZP, 0x00)
    a.emit(ASL_A)
    a.abs(STA_ABS, 0x5201)
    a.imm(LDA_IMM, 0x0A)
    a.abs(STA_ABS, 0x5202)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x5204)
    a.abs_label(JMP_ABS, "m5t_go")

    a.label("m5t_0")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x5200)
    a.abs(STA_ABS, 0x5204)
    a.abs_label(JMP_ABS, "m5t_go")

    a.label("m5t_1")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x5200)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.imm(ORA_IMM, 0x10)
    a.abs(STA_ABS, 0x5203)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x5204)
    a.abs_label(JMP_ABS, "m5t_go")

    a.label("m5t_2")
    a.imm(LDA_IMM, 0x80 | 12)
    a.abs(STA_ABS, 0x5200)
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x5201)
    a.imm(LDA_IMM, 0x05)
    a.abs(STA_ABS, 0x5202)
    a.imm(LDA_IMM, 36)
    a.abs(STA_ABS, 0x5203)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x5204)

    a.label("m5t_go")
    # Prologue ~740 cycles.
    emit_delay_const(a, _vblank_to_line(region, 12, extra_dots=204) - 740)
    a.emit(CLI)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    emit_tail_access_sweep(a, region, include_mmc5_status=True)

    a.emit(SEI)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x5200)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(LDA_ABS, 0x5204)
    a.imm(EOR_ZP, 0x02)
    a.imm(STA_ZP, 0x02)
    a.imm(INC_ZP, 0x04)
    a.imm(LDA_ZP, 0x04)
    a.emit(ASL_A, ASL_A)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 110)
    a.abs(STA_ABS, 0x5203)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    prg = _noise(24576, 641) + bank
    chr_data = _chr_with_edge_tiles(65536, 642)
    return nes2_rom(prg, chr_data, mapper=5, submapper=0, prg_ram_shift=7)


class Tail(unittest.TestCase):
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
        rom_path = self._path("tail.nes")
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

    def test_nrom_tail_all_regions(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self._compare(build_nrom_tail_rom(region), 52, "--region", region)

    def test_mmc3_tail_all_regions(self):
        for submapper in (0, 3):
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(submapper=submapper, region=region):
                    self._compare(build_mmc3_tail_rom(region, submapper=submapper), 52, "--region", region)

    def test_mmc2_tail_all_regions(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self._compare(build_mmc2_tail_rom(region), 52, "--region", region)

    def test_mmc5_tail_all_regions(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self._compare(build_mmc5_tail_rom(region), 52, "--region", region)


if __name__ == "__main__":
    unittest.main()
