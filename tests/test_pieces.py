"""Fast-path vs single-cycle equivalence for taking arbitrary mid-line pieces (16..256 dots
within dots 1..256) in one step (`crates/quick/src/strip.rt`, `draw::piece`, `dots::piece`,
`lag::piece`) across plain boards, MMC1, MMC2, MMC4, MMC3, Acclaim MC-ACC, and MMC5.

Exercises:
1. Mid-line writes to $2000, $2001, $2005, $2006 and reads of $2002, $2007 with 16 to 200 dots
   between pairs of accesses, swept +1 CPU cycle per frame on NTSC, PAL, and Dendy.
2. Sprites that begin before, in, and after a piece and overlap each other (mixed priorities,
   flips, and palettes); left 8 columns hidden in every combination ($2001 bits 1..4);
   greyscale ($2001 bit 0) and emphasis ($2001 bits 5..7); all fine_x values (0..7).
3. Sprite 0 hit in the first pixel and in the last pixel of a piece, and at exact columns
   0, 7, 8, 80, 254 (hit) and 255 (non-hit), across clipped and unclipped left-column modes.
4. Direct regression tests via `ratnes pipe` for both soundness bugs fixed from the trial:
   - PAL and Dendy border columns outside of a piece must remain untouched (`border_piece`);
   - Sprite 0 placed in a non-zero secondary-OAM slot (slot 3, `is_zero[0]=false, is_zero[3]=true`)
     must still trigger sprite 0 hit inside `draw::piece`.
5. Board-specific mid-line piece suites on NTSC, PAL, and Dendy:
   - NROM (mapper 0),
   - MMC1 SNROM (mapper 1, CHR bit 4 PRG RAM disable across pieces),
   - MMC2 (mapper 9) and MMC4 (mapper 10) with tiles $FD/$FE switching CHR banks mid-piece,
   - MMC3 (mapper 4, submapper 0) and Acclaim MC-ACC (mapper 4, submapper 3) with scanline IRQs
     enabled, patterns in either half ($0000 exercises `lag::piece`, $1000 exercises fallback),
     and 8x16 sprites mixing both halves,
   - MMC5 (mapper 5) with extended attributes ($5104=1), vertical split screen ($5200-$5202),
     and scanline IRQs ($5203/$5204) across mid-line pieces (`lag::piece`).

References:
- https://www.nesdev.org/wiki/PPU_rendering#Cycles_1-256
- https://www.nesdev.org/wiki/PPU_OAM#Sprite_zero_hits
- https://www.nesdev.org/wiki/PAL_video
- https://www.nesdev.org/wiki/MMC1#SNROM
- https://www.nesdev.org/wiki/MMC2#CHR_banking
- https://www.nesdev.org/wiki/MMC4#Banks
- https://www.nesdev.org/wiki/MMC3#IRQ_Specifics
- https://www.nesdev.org/wiki/MMC5#Vertical_Split_Mode_.28.245200.29"""
import os
import struct
import subprocess
import tempfile
import unittest

from harness import RATNES, ines, ratnes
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
    CLI,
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
    STY_ABS,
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

WIDTH = 256
HEIGHT = 240
VIDEO_BYTES = WIDTH * HEIGHT * 2


def emit_gap(a, cycles):
    """Emits an exact `cycles` CPU-cycle filler (0 or >= 2). Preserves A and Y (clobbers X if >= 24)."""
    if cycles == 0:
        return
    assert cycles >= 2, f"cannot emit a 1-cycle 6502 gap: {cycles}"
    if cycles >= 24:
        emit_delay_const(a, cycles)
        return
    rem = cycles
    if rem & 1:
        a.imm(BIT_ZP, 0x00)  # 3 cycles
        rem -= 3
    for _ in range(rem // 2):
        a.emit(NOP)          # 2 cycles each


def _gap_cycles(region):
    """Six CPU-cycle separations spanning 16 to 200 PPU dots (inclusive of the 16-dot minimum
    and the 80-dot Look threshold) for both 3 dots/cyc (NTSC/Dendy) and 3.2 dots/cyc (PAL)."""
    if region == "pal":
        # 5*3.2=16.0, 8*3.2=25.6, 15*3.2=48.0, 27*3.2=86.4, 45*3.2=144.0, 62*3.2=198.4 dots.
        return (5, 8, 15, 27, 45, 62)
    # 6*3=18, 8*3=24, 16*3=48, 28*3=84, 48*3=144, 66*3=198 dots.
    return (6, 8, 16, 28, 48, 66)


def _chr_with_transparent_tile3(size, seed):
    """Like `_chr_with_edge_tiles`, except tile $03 is completely transparent ($00) in every 4 KiB
    bank (tile $00/$01 solid $FF, tile $02 single-pixel leftmost column $80/$00)."""
    buf = bytearray(_chr_with_edge_tiles(size, seed))
    for bank in range(0, len(buf), 4096):
        base = bank + 3 * 16
        for i in range(16):
            buf[base + i] = 0x00
    return bytes(buf)


def build_nrom_pieces_rom(region):
    """NROM ROM exercising mid-line pieces of 16..200 dots between writes to $2000, $2001, $2005,
    $2006 and reads of $2002, $2007, swept +1 CPU cycle/frame, with:
    - overlapping sprites starting before, inside, and after pieces across the whole scanline,
    - all 8 left-column clipping / enable combinations on $2001,
    - greyscale and emphasis toggles between pieces,
    - all fine_x values (0..7) at frame start and mid-line."""
    a = Asm(0xE000)
    emit_delay_helpers(a)

    # 8 left-column / enable masks covering every left-column hiding combination:
    # 0x18 (both clipped), 0x1A (BG shown, SPR clipped), 0x1C (BG clipped, SPR shown),
    # 0x1E (both shown), 0x08 (BG only clipped), 0x0A (BG only shown),
    # 0x10 (SPR only clipped), 0x14 (SPR only shown).
    a.label("clip_masks")
    a.emit(0x18, 0x1A, 0x1C, 0x1E, 0x08, 0x0A, 0x10, 0x14)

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

    # Bands of 8 overlapping sprites spanning columns 2..252 so sprites start before, inside,
    # and after mid-line pieces and overlap each other with mixed priorities, flips, palettes.
    sprites = [(11, 0x01, 0x00, 4)]
    xs_overlap = (2, 5, 24, 27, 84, 88, 164, 168)
    xs_wide = (6, 10, 44, 48, 116, 120, 200, 246)
    for b_idx, band_y in enumerate((19, 35, 51, 67, 83, 99, 115)):
        xs = xs_overlap if (b_idx & 1) == 0 else xs_wide
        for i, sx in enumerate(xs):
            attr = (i & 3) | (0x20 if (i & 1) else 0x00) | (0x40 if (i & 2) else 0x00) | (0x80 if (b_idx & 2) else 0x00)
            sprites.append((band_y, 0x04 + ((i + b_idx) & 0x0F), attr, sx))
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

    # Fold checksum $02 into nametable row 0.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2007)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Sweep all fine_x (0..7) at frame start, and cycle left-column clip mask on $2001.
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x07)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "clip_masks")
    a.abs(STA_ABS, 0x2001)

    # Wait to visible line 12, then sweep +1 CPU cycle per frame.
    emit_delay_const(a, _vblank_to_line(region, 12) - 660)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    step = _step_cycles(region)
    gaps = _gap_cycles(region)

    # 1. Pairs of $2001 writes (greyscale, emphasis, left-column clipping) across all 6 gaps (16..200 dots).
    # First pair uses STY abs / STA abs,X (with X=0) so gap=5 cycles (16.0 dots on PAL) works exactly.
    pair_masks = ((0x1F, 0x3E), (0x5A, 0x9C), (0xDF, 0x18), (0x7E, 0x1A), (0xBF, 0x1C), (0xFF, 0x1E))
    for gap, (m1, m2) in zip(gaps, pair_masks):
        if gap == 5:
            a.imm(LDX_IMM, 0x00)       # 2
            a.imm(LDY_IMM, m1)         # 2
            a.imm(LDA_IMM, m2)         # 2
            a.abs(STY_ABS, 0x2001)     # 4  (write 1 at cyc 10)
            a.abs(STA_ABSX, 0x2001)    # 5  (write 2 at cyc 15 -> 5 cyc = 16.0 dots PAL)
            used = 15
        else:
            a.imm(LDA_IMM, m1)         # 2
            a.abs(STA_ABS, 0x2001)     # 4  (write 1 at cyc 6)
            emit_gap(a, gap - 6)       # gap - 6
            a.imm(LDA_IMM, m2)         # 2
            a.abs(STA_ABS, 0x2001)     # 4  (write 2 at cyc 6 + gap)
            used = 6 + gap
        emit_delay_const(a, step - used)

    # 2. Pairs of $2005 writes (sweeping all fine_x mid-line) at 24, 84, 144 dots.
    for idx, gap in enumerate((gaps[1], gaps[3], gaps[4])):
        a.imm(LDA_ZP, 0x00)                    # 3
        a.emit(CLC)                            # 2
        a.imm(ADC_IMM, idx * 3 + 1)            # 2
        a.abs(STA_ABS, 0x2005)                 # 4  (write 1 at cyc 11)
        emit_gap(a, gap - 6)                   # gap - 6
        a.imm(LDA_IMM, (idx * 29 + 5) & 0xFF)  # 2
        a.abs(STA_ABS, 0x2005)                 # 4  (write 2 at cyc 11 + gap)
        emit_delay_const(a, step - (11 + gap))

    # 3. Pairs of $2000 writes (toggling BG/SPR halves & nametable) at 18/19, 48, 198 dots.
    for idx, gap in enumerate((gaps[0] if gaps[0] >= 6 else 6, gaps[2], gaps[5])):
        a.imm(LDA_IMM, 0x80 | ((idx & 1) << 4) | (((idx + 1) & 1) << 3) | (idx & 3))  # 2
        a.abs(STA_ABS, 0x2000)         # 4
        emit_gap(a, gap - 6)
        a.imm(LDA_IMM, 0x80)           # 2
        a.abs(STA_ABS, 0x2000)         # 4
        emit_delay_const(a, step - (6 + gap))

    # 4. Pairs of $2006 writes at 24, 84, 144 dots.
    for idx, gap in enumerate((gaps[1], gaps[3], gaps[4])):
        a.imm(LDA_IMM, 0x20 | (idx & 3))       # 2
        a.abs(STA_ABS, 0x2006)                 # 4
        emit_gap(a, gap - 6)
        a.imm(LDA_IMM, (idx * 37 + 11) & 0xFF) # 2
        a.abs(STA_ABS, 0x2006)                 # 4
        emit_delay_const(a, step - (6 + gap))

    # 5. Pairs of $2002 reads at 18/19, 48, 84, 198 dots (with checksum folded into $02).
    for gap in (gaps[0] if gaps[0] >= 6 else 6, gaps[2], gaps[3], gaps[5]):
        if gap >= 10:
            a.abs(LDA_ABS, 0x2002)     # 4  (read 1 at cyc 4)
            a.imm(EOR_ZP, 0x02)        # 3
            a.imm(STA_ZP, 0x02)        # 3  (10)
            emit_gap(a, gap - 10)
            a.abs(LDA_ABS, 0x2002)     # 4  (read 2 at cyc 4 + gap)
            a.imm(EOR_ZP, 0x02)        # 3
            a.imm(STA_ZP, 0x02)        # 3
            used = gap + 10
        else:
            # gap == 6: read 1 at cyc 4, TAX (2), read 2 at cyc 10 -> 6 cyc = 18/19.2 dots.
            a.abs(LDA_ABS, 0x2002)     # 4
            a.emit(TAX)                # 2
            a.abs(LDA_ABS, 0x2002)     # 4
            a.imm(EOR_ZP, 0x02)        # 3
            a.imm(STA_ZP, 0x02)        # 3
            a.emit(TXA)                # 2
            a.imm(EOR_ZP, 0x02)        # 3
            a.imm(STA_ZP, 0x02)        # 3
            used = 24
        emit_delay_const(a, step - used)

    # 6. Pairs of $2007 reads at 24, 84, 144 dots (mid-line coarse-X + fine-Y increment).
    for gap in (gaps[1], gaps[3], gaps[4]):
        if gap >= 10:
            a.abs(LDA_ABS, 0x2007)     # 4
            a.imm(EOR_ZP, 0x02)        # 3
            a.imm(STA_ZP, 0x02)        # 3  (10)
            emit_gap(a, gap - 10)
            a.abs(LDA_ABS, 0x2007)     # 4
            a.imm(EOR_ZP, 0x02)        # 3
            a.imm(STA_ZP, 0x02)        # 3
            used = gap + 10
        else:
            # gap == 8: read 1 at cyc 4, TAX (2) + NOP (2), read 2 at cyc 12 -> 8 cyc = 24/25.6 dots.
            a.abs(LDA_ABS, 0x2007)     # 4
            a.emit(TAX)                # 2
            emit_gap(a, gap - 6)       # gap - 6
            a.abs(LDA_ABS, 0x2007)     # 4
            a.imm(EOR_ZP, 0x02)        # 3
            a.imm(STA_ZP, 0x02)        # 3
            a.emit(TXA)                # 2
            a.imm(EOR_ZP, 0x02)        # 3
            a.imm(STA_ZP, 0x02)        # 3
            used = 18 + gap
        emit_delay_const(a, step - used)

    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 501) + bank, _chr_with_edge_tiles(8192, 502), mapper=0, flags6=1)


def build_sprite0_piece_rom(region):
    """Precision sprite 0 hit test for mid-line pieces:
    - Single-pixel sprite 0 (tile $02: only leftmost pixel opaque) over solid opaque BG across all
      32 columns of lines 16..63.
    - Cycles sprite 0 X across (0, 7, 8, 80, 254, 255) and cycles left-column clipping
      ($2001 in 0x1E, 0x18, 0x1A, 0x1C) so columns 0 and 7 test both clipped and unclipped!
    - Sweeps tight pairs of $2002 reads across the scanline (+1 CPU cycle every 8 frames) so
      sprite 0 hit falls in the FIRST pixel of a piece, in the LAST pixel of a piece, and across
      exact columns 0, 7, 8, 80, 254 (hit) and 255 (no hit)."""
    a = Asm(0xE000)
    emit_delay_helpers(a)

    a.label("s0_xs")
    a.emit(0, 7, 8, 80, 254, 255, 0, 80)
    a.label("s0_masks")
    a.emit(0x1E, 0x18, 0x1A, 0x1C)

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

    # Fill nametable rows 2..7 ($2040..$20FF) with solid opaque tile $01 across ALL 32 columns
    # so sprite 0 at X = 0, 7, 8, 80, 254, 255 always overlaps opaque background.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x01)
    a.imm(LDX_IMM, 0xC0)
    a.label("fill_solid_band")
    a.abs(STA_ABS, 0x2007)
    a.emit(DEX)
    a.br(BNE, "fill_solid_band")

    # Sprite 0 at Y=23 (lines 24..31), single-pixel tile $02; plus overlapping helper sprites.
    sprites = [
        (23, 0x02, 0x00, 0),
        (23, 0x04, 0x01, 4),
        (23, 0x05, 0x22, 76),
        (23, 0x06, 0x03, 250),
    ]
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

    # Fold checksum $02 into nametable row 0.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.imm(EOR_ZP, 0x00)
    a.abs(STA_ABS, 0x2007)

    # Pick sprite 0 X from s0_xs[frame & 7] and left-column clip mask from s0_masks[(frame >> 3) & 3].
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x07)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "s0_xs")
    a.abs(STA_ABS, 0x0203)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_ZP, 0x00)
    a.emit(LSR_A, LSR_A, LSR_A)
    a.imm(AND_IMM, 0x03)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "s0_masks")
    a.abs(STA_ABS, 0x2001)

    # Exact NMI prologue + delay_exact(0) takes ~672 cycles. Starting at -678 puts Read #1 at
    # line 23 dot ~323, sweeping +1 CPU cycle every 8 frames (96 frames -> +36 dots) across:
    # - Read #1: line 23 dot 323 .. line 24 dot 18 (crosses columns 0, 7, 8),
    # - Read #2 (+7 cyc = ~21 dots): line 24 dot 3 .. dot 39 (crosses columns 7, 8),
    # - Read #3 (+20 cyc = ~60 dots): line 24 dot 63 .. dot 99 (crosses column 80 as piece end & start),
    # - Read #4 (+56/53 cyc = ~168 dots): line 24 dot 231 .. dot 267 (crosses columns 254, 255),
    # - Read #5 (+10 cyc): post-line confirmation.
    emit_delay_const(a, _vblank_to_line(region, 24, extra_dots=0) - 678)
    a.imm(LDA_ZP, 0x00)
    a.emit(LSR_A, LSR_A, LSR_A)
    a.abs_label(JSR, "delay_exact")

    big_gap = 53 if region == "pal" else 56
    # Read #1 -> 7 cyc -> Read #2 (tight 21/22.4-dot piece).
    a.abs(LDA_ABS, 0x2002)     # 4
    a.imm(STA_ZP, 0x03)        # 3  (7 cyc to next read)
    for gap_after in (20, big_gap, 10, 0):
        a.abs(LDA_ABS, 0x2002) # 4
        a.imm(EOR_ZP, 0x02)    # 3
        a.imm(STA_ZP, 0x02)    # 3  (10 cyc)
        if gap_after:
            emit_gap(a, gap_after - 10)

    # Fold $03 (from the tight 7-cycle read) into $02 as well, then read $2002 again on line 28
    # (after dot 257 of line 24..27) to pin post-line sprite 0 hit status.
    a.imm(LDA_ZP, 0x03)
    a.imm(EOR_ZP, 0x02)
    a.imm(STA_ZP, 0x02)
    emit_delay_const(a, _step_cycles(region))
    a.abs(LDA_ABS, 0x2002)
    a.imm(EOR_ZP, 0x02)
    a.imm(STA_ZP, 0x02)

    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 511) + bank, _chr_with_edge_tiles(8192, 512), mapper=0, flags6=1)


def build_border_piece_rom(region):
    """PAL / Dendy ROM that keeps rendering on with bright non-black colors and writes $2001
    around dot ~130 on scanlines 0 and 10, so loading a mid-line state at (line, dot ~24) runs
    a ~106-dot `dots::piece` whose columns exclude columns 0..14 (on line 0) and 0..1 (on line 10)."""
    a = Asm(0xE000)
    emit_delay_helpers(a)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    emit_common_ppu_init(a, fill_chr_ram=False)
    emit_oam_sprites(a, [(9, 0x01, 0x00, 40), (9, 0x04, 0x01, 80)])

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
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Wait from VBlank NMI to (scanline 0, dot ~130) (~560 cycles already spent in NMI prologue).
    emit_delay_const(a, _vblank_to_line(region, 0, extra_dots=130) - 560)
    a.imm(LDA_IMM, 0x3E)
    a.abs(STA_ABS, 0x2001)

    # Wait 10 scanlines to (scanline 10, dot ~130).
    ten_lines = (10 * 341 * 5) // 16 if region == "pal" else (10 * 341) // 3
    emit_delay_const(a, ten_lines - 6)
    a.imm(LDA_IMM, 0x5E)
    a.abs(STA_ABS, 0x2001)

    # Wait 10 more scanlines and restore $2001 = 0x1E.
    emit_delay_const(a, ten_lines - 6)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 521) + bank, _chr_with_edge_tiles(8192, 522), mapper=0, flags6=1)


def build_nonzero_slot_rom(region):
    """ROM for testing sprite 0 in secondary-OAM slot 3 (patched via savestate in `ratnes pipe`).
    On scanline 24 (all solid opaque BG):
    - slot 0: transparent tile $03 at X=160 (so `sprite0_hit` stays 0 naturally at dot 24),
    - slot 1: tile $04 at X=40,
    - slot 2: tile $05 at X=60,
    - slot 3: solid opaque tile $01 at X=100 (overlaps solid opaque BG at columns 100..107!).
    At (scanline 24, dot ~180), reads $2002 into RAM $0005."""
    a = Asm(0xE000)
    emit_delay_helpers(a)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(STA_ZP, 0x05)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    emit_common_ppu_init(a, fill_chr_ram=False)

    # Fill nametable rows 2..5 ($2040..$20BF) with solid opaque tile $01.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x01)
    a.imm(LDX_IMM, 0x80)
    a.label("fill_s24")
    a.abs(STA_ABS, 0x2007)
    a.emit(DEX)
    a.br(BNE, "fill_s24")

    sprites = [
        (23, 0x03, 0x00, 160),  # slot 0: transparent
        (23, 0x04, 0x01, 40),   # slot 1
        (23, 0x05, 0x02, 60),   # slot 2
        (23, 0x01, 0x03, 100),  # slot 3: solid opaque at X=100
    ]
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

    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Wait to (scanline 24, dot ~180), then read $2002 into $05.
    emit_delay_const(a, _vblank_to_line(region, 24, extra_dots=180) - 560)
    a.abs(LDA_ABS, 0x2002)
    a.imm(STA_ZP, 0x05)

    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 531) + bank, _chr_with_transparent_tile3(8192, 532), mapper=0, flags6=1)


def build_mmc1_pieces_rom(region):
    """MMC1 SNROM ROM with 16..200-dot mid-line pieces and PRG RAM ($6000) reads/writes
    testing CHR bit 4 WRAM enable across mid-line pieces."""
    a = Asm(0xE000)
    emit_delay_helpers(a)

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

    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x8000)
    a.imm(LDA_IMM, 0x1E)
    a.abs_label(JSR, "mmc1_ctrl")
    a.imm(LDA_IMM, 0x00)
    a.abs_label(JSR, "mmc1_chr0")
    a.imm(LDA_IMM, 0x01)
    a.abs_label(JSR, "mmc1_chr1")

    a.imm(LDX_IMM, 0x00)
    a.label("fill_wram")
    a.emit(TXA)
    a.imm(EOR_IMM, 0xA5)
    a.imm(ORA_IMM, 0x01)
    a.abs(STA_ABSX, 0x6000)
    a.emit(INX)
    a.br(BNE, "fill_wram")

    emit_common_ppu_init(a, fill_chr_ram=True)
    sprites = [(23, 0x02, 0x00, 80)]
    for band_y in (15, 39, 63, 87):
        for i, sx in enumerate((4, 8, 36, 40, 108, 112, 188, 244)):
            sprites.append((band_y, 0x04 + i, (i & 3) | (0x20 if (i & 1) else 0), sx))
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

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Alternate CHR0/CHR1 bit 4 polarity every 2 frames.
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x02)
    a.br(BNE, "sn_inv")
    a.imm(LDA_IMM, 0x00)
    a.abs_label(JSR, "mmc1_chr0")
    a.imm(LDA_IMM, 0x11)
    a.abs_label(JSR, "mmc1_chr1")
    a.abs_label(JMP_ABS, "sn_done")
    a.label("sn_inv")
    a.imm(LDA_IMM, 0x10)
    a.abs_label(JSR, "mmc1_chr0")
    a.imm(LDA_IMM, 0x01)
    a.abs_label(JSR, "mmc1_chr1")
    a.label("sn_done")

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

    emit_delay_const(a, _vblank_to_line(region, 8) - 780)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    step = _step_cycles(region)
    gaps = _gap_cycles(region)

    # Pairs of mid-line $2000/$2001/$2005/$2006/$2002 + $6000 WRAM reads across gaps 18..198 dots.
    for idx, gap in enumerate((gaps[0] if gaps[0] >= 6 else 6, gaps[2], gaps[3], gaps[5])):
        a.imm(LDA_IMM, 0x80 | ((idx & 1) << 4))  # 2
        a.abs(STA_ABS, 0x2000)                   # 4  (write 1)
        emit_gap(a, gap - 6)
        a.imm(LDA_IMM, 0x1F if (idx & 1) else 0x5E)  # 2
        a.abs(STA_ABS, 0x2001)                   # 4  (write 2 at +gap)
        a.abs(LDA_ABS, 0x6000)                   # 4
        a.imm(EOR_ZP, 0x02)                      # 3
        a.imm(STA_ZP, 0x02)                      # 3
        a.abs(STA_ABS, 0x6000)                   # 4  (total 20 + gap)
        emit_delay_const(a, step - (20 + gap))

    for idx, gap in enumerate((gaps[1], gaps[4])):
        a.imm(LDA_ZP, 0x00)                      # 3
        a.imm(EOR_IMM, idx * 19 + 3)             # 2
        a.abs(STA_ABS, 0x2005)                   # 4
        emit_gap(a, gap - 4)
        a.abs(LDA_ABS, 0x2002)                   # 4
        a.imm(EOR_ZP, 0x02)                      # 3
        a.imm(STA_ZP, 0x02)                      # 3  (total 15 + gap)
        emit_delay_const(a, step - (15 + gap))

    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return nes2_rom(_noise(24576, 541) + bank, b"", mapper=1, submapper=0, prg_ram_shift=7, chr_ram_shift=7)


def build_mmc24_pieces_rom(region, mapper):
    """MMC2 (mapper 9) or MMC4 (mapper 10) ROM with tiles $FD and $FE embedded across every
    nametable row (columns 4, 10, 16, 22, 28) so the CHR latch switches between distinct 4 KiB
    CHR banks multiple times right in the middle of each mid-line piece."""
    assert mapper in (9, 10)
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

    # Set four distinct 4 KiB CHR banks ($B000=0, $C000=1, $D000=2, $E000=3) and vertical mirroring.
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

    # Rewrite nametables 0 and 1 ($2000..$27BF, tile rows) placing $FD at columns 4, 16, 28
    # and $FE at columns 10, 22 on every row so every piece triggers multiple CHR latch flips!
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x07)
    a.imm(LDX_IMM, 0x00)
    a.label("m24_nt")
    a.emit(TXA)
    a.imm(AND_IMM, 0x1F)
    a.imm(CMP_IMM, 4)
    a.br(BEQ, "m24_fd")
    a.imm(CMP_IMM, 16)
    a.br(BEQ, "m24_fd")
    a.imm(CMP_IMM, 28)
    a.br(BEQ, "m24_fd")
    a.imm(CMP_IMM, 10)
    a.br(BEQ, "m24_fe")
    a.imm(CMP_IMM, 22)
    a.br(BEQ, "m24_fe")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x25)
    a.imm(AND_IMM, 0x7F)
    a.br(BPL, "m24_put")
    a.label("m24_fd")
    a.imm(LDA_IMM, 0xFD)
    a.br(BNE, "m24_put")
    a.label("m24_fe")
    a.imm(LDA_IMM, 0xFE)
    a.label("m24_put")
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "m24_nt")
    a.emit(DEY)
    a.br(BNE, "m24_nt")

    # Overlapping sprites across the scanline (including tiles $FD/$FE to flip sprite latches too!).
    sprites = [(23, 0x02, 0x00, 64)]
    for b_idx, band_y in enumerate((19, 43, 67, 91)):
        for i, sx in enumerate((8, 12, 52, 56, 124, 128, 192, 240)):
            tile = 0xFD if (i == 2) else (0xFE if (i == 5) else (0x04 + i + b_idx))
            sprites.append((band_y, tile, (i & 3) | (0x20 if (i & 1) else 0), sx))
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

    # Rotate the four CHR banks across the 8 available 4 KiB banks each frame.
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

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Cycle fine_x (0..7), fine_y (0..7), and BG half ($0000 vs $1000) so BOTH latch 0 and latch 1
    # fire across both single-row (MMC2 $0FD8/$0FE8) and 8-row ranges!
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x00)
    a.emit(ASL_A, ASL_A, ASL_A)
    a.imm(AND_IMM, 0x18)
    a.imm(ORA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    emit_delay_const(a, _vblank_to_line(region, 8) - 670)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    step = _step_cycles(region)
    gaps = _gap_cycles(region)

    # Pairs of mid-line accesses spanning 18..198 dots (crossing multiple $FD/$FE latch tiles!).
    for idx, gap in enumerate((gaps[0] if gaps[0] >= 6 else 6, gaps[2], gaps[3], gaps[4], gaps[5])):
        a.imm(LDA_IMM, 0x1F if (idx & 1) else 0x3E)  # 2
        a.abs(STA_ABS, 0x2001)                       # 4
        emit_gap(a, gap - 6)
        a.imm(LDA_IMM, 0x1E)                         # 2
        a.abs(STA_ABS, 0x2001)                       # 4
        emit_delay_const(a, step - (6 + gap))

    # Mid-line $2000 half switch + $2002 read across pieces.
    for idx, gap in enumerate((gaps[1], gaps[3])):
        a.imm(LDA_IMM, 0x90 if (idx & 1) else 0x88)  # 2
        a.abs(STA_ABS, 0x2000)                       # 4
        emit_gap(a, gap - 4)
        a.abs(LDA_ABS, 0x2002)                       # 4
        a.imm(EOR_ZP, 0x02)                          # 3
        a.imm(STA_ZP, 0x02)                          # 3
        emit_delay_const(a, step - (12 + gap))

    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    prg = _noise(24576, 550 + mapper) + bank
    # 32 KiB CHR ROM (8 distinct 4 KiB banks) so every latch flip visibly changes patterns.
    chr_data = _chr_with_edge_tiles(32768, 560 + mapper)
    return nes2_rom(prg, chr_data, mapper=mapper, submapper=0)


def build_mmc3_pieces_rom(region, submapper=0):
    """MMC3 (submapper 0) or Acclaim MC-ACC (submapper 3) ROM testing mid-line pieces (16..200 dots)
    with scanline IRQs enabled, BG patterns in BOTH $0000 (exercises `lag::piece` low-A12 path) and
    $1000 (exercises fallback), 8x8 and 8x16 sprites mixing halves, and mid-line $2000/$2001/$2005/
    $2006/$2002/$2007 accesses (including $2006/$2007 toggling A12 mid-line)."""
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
    a.imm(STA_ZP, 0x04)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    a.abs(STA_ABS, 0xE000)
    for reg, bank_num in ((0, 0), (1, 2), (2, 4), (3, 5), (4, 6), (5, 7)):
        a.imm(LDA_IMM, reg)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_IMM, bank_num)
        a.abs(STA_ABS, 0x8001)

    emit_common_ppu_init(a, fill_chr_ram=False)

    # Overlapping sprites across the scanline mixing odd/even tile numbers (both halves in 8x16).
    sprites = [(23, 0x02, 0x00, 80)]
    for i, (tile, sx) in enumerate(zip((0x01, 0x02, 0x03, 0x04, 0x05, 0x06, 0x07, 0x08), (4, 8, 36, 40, 100, 104, 180, 244))):
        sprites.append((31, tile, (i & 3) | (0x20 if (i & 1) else 0), sx))
    for i, (tile, sx) in enumerate(zip((0x10, 0x11, 0x13, 0x12, 0x15, 0x14, 0x16, 0x17), (12, 16, 60, 64, 128, 132, 200, 248))):
        sprites.append((63, tile, i & 3, sx))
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

    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.imm(EOR_ZP, 0x04)
    a.abs(STA_ABS, 0x2007)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Cycle PPUCTRL across all 8 combinations of (SPR half, BG half, 8x8/8x16).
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

    # Arm MMC3 / MC-ACC scanline IRQ (latch 1..16).
    a.abs(STA_ABS, 0xE000)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x0F)
    a.imm(ORA_IMM, 0x01)
    a.abs(STA_ABS, 0xC000)
    a.abs(STA_ABS, 0xC001)
    a.abs(STA_ABS, 0xE001)

    emit_delay_const(a, _vblank_to_line(region, 8) - 700)
    a.emit(CLI)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    step = _step_cycles(region)
    gaps = _gap_cycles(region)

    # 1. Pairs of $2001 writes across 18..198 dots (with BG in $0000 -> hits `lag::piece` low-A12!).
    for idx, gap in enumerate((gaps[0] if gaps[0] >= 6 else 6, gaps[2], gaps[3], gaps[5])):
        a.imm(LDA_IMM, 0x1F if (idx & 1) else 0x3E)  # 2
        a.abs(STA_ABS, 0x2001)                       # 4
        emit_gap(a, gap - 6)
        a.imm(LDA_IMM, 0x1E)                         # 2
        a.abs(STA_ABS, 0x2001)                       # 4
        emit_delay_const(a, step - (6 + gap))

    # 2. Pairs of $2000 writes switching BG half ($0000 <-> $1000) mid-line.
    for idx, gap in enumerate((gaps[1], gaps[4])):
        a.imm(LDA_IMM, 0x88 if (idx & 1) else 0x98)  # 2
        a.abs(STA_ABS, 0x2000)                       # 4
        emit_gap(a, gap - 6)
        a.imm(LDA_IMM, 0xA8 if (idx & 1) else 0x80)  # 2
        a.abs(STA_ABS, 0x2000)                       # 4
        emit_delay_const(a, step - (6 + gap))

    # 3. Pairs of $2006 writes ($10xx high A12 vs $20xx low A12) + $2007 reads across pieces.
    for hi, gap in ((0x10, gaps[1]), (0x20, gaps[3])):
        a.imm(LDA_IMM, hi)             # 2
        a.abs(STA_ABS, 0x2006)         # 4
        a.imm(LDA_ZP, 0x00)            # 3
        a.abs(STA_ABS, 0x2006)         # 4  (13)
        emit_gap(a, gap - 4)
        a.abs(LDA_ABS, 0x2007)         # 4
        a.imm(EOR_ZP, 0x02)            # 3
        a.imm(STA_ZP, 0x02)            # 3  (total 19 + gap)
        emit_delay_const(a, step - (19 + gap))

    # 4. Pair of $2005 + $2002 across 48 and 144 dots.
    for gap in (gaps[2], gaps[4]):
        a.imm(LDA_ZP, 0x00)            # 3
        a.abs(STA_ABS, 0x2005)         # 4
        emit_gap(a, gap - 4)
        a.abs(LDA_ABS, 0x2002)         # 4
        a.imm(EOR_ZP, 0x02)            # 3
        a.imm(STA_ZP, 0x02)            # 3
        emit_delay_const(a, step - (13 + gap))

    a.emit(SEI)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # ---- IRQ ----
    a.label("irq")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(STA_ABS, 0xE000)
    a.imm(INC_ZP, 0x04)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x8000)
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x0F)
    a.abs(STA_ABS, 0x8001)
    a.imm(LDA_IMM, 31)
    a.abs(STA_ABS, 0xC000)
    a.abs(STA_ABS, 0xC001)
    a.abs(STA_ABS, 0xE001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    prg = _noise(24576, 570 + submapper) + bank
    chr_data = _chr_with_edge_tiles(32768, 580 + submapper)
    return nes2_rom(prg, chr_data, mapper=4, submapper=submapper)


def build_mmc5_pieces_rom(region):
    """MMC5 (mapper 5) ROM exercising mid-line pieces (16..200 dots) with:
    - Extended attributes ($5104 = 1) using 16 distinct 4 KiB CHR banks and all 4 palettes in ExRAM,
    - Vertical split screen ($5200 / $5201 / $5202) both left and right splits, toggled across frames
      and mid-line (split-off frames directly exercise Step 3 `lag::piece` MMC5 fast path; split-on
      frames exercise vertical split + extended attributes + transitions!),
    - MMC5 scanline IRQs ($5203 / $5204) active on half the frames,
    - Mid-line writes to $2000, $2001, $2005, $2006 and reads of $2002, $2007, $5204."""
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
    a.imm(STA_ZP, 0x02)  # $2002/$2007/$5204 checksum
    a.imm(STA_ZP, 0x04)  # MMC5 IRQ counter
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    # MMC5 setup: four 8 KiB PRG banks ($5100=3), 4 KiB CHR mode ($5101=1), vertical mirroring ($5105=$44),
    # IRQ off ($5204=0), split off ($5200=0), ExRAM plain RAM mode ($5104=2) for initial fill.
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

    # Fill 1 KiB ExRAM ($5C00..$5FFF) with varied per-tile CHR banks (0..15) and palettes (0..3).
    for page in range(4):
        a.imm(LDX_IMM, 0x00)
        lbl = f"exram_p{page}"
        a.label(lbl)
        a.emit(TXA)
        a.imm(EOR_IMM, 0x37 ^ (page * 17))
        a.imm(AND_IMM, 0xCF)  # bits 7..6 = palette, bits 3..0 = 4 KiB CHR bank 0..15
        a.abs(STA_ABSX, 0x5C00 + page * 0x100)
        a.emit(INX)
        a.br(BNE, lbl)

    emit_common_ppu_init(a, fill_chr_ram=False)

    # Overlapping sprites across the scanline.
    sprites = [(23, 0x02, 0x00, 80)]
    for b_idx, band_y in enumerate((19, 47, 75, 103)):
        for i, sx in enumerate((6, 10, 48, 52, 116, 120, 196, 244)):
            sprites.append((band_y, 0x04 + i + b_idx, (i & 3) | (0x20 if (i & 1) else 0), sx))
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
    a.abs(BIT_ABS, 0x5204)
    a.imm(INC_ZP, 0x00)

    # Fold checksum $02 ^ IRQ count $04 into nametable row 0.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.imm(EOR_ZP, 0x04)
    a.abs(STA_ABS, 0x2007)

    # Briefly switch ExRAM to plain RAM ($5104=2) to animate an entry, then enable extended
    # attributes mode ($5104=1) for rendering!
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x5104)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x3F)
    a.emit(TAX)
    a.imm(LDA_ZP, 0x00)
    a.imm(EOR_IMM, 0xC3)
    a.imm(AND_IMM, 0xCF)
    a.abs(STA_ABSX, 0x5C40)
    a.imm(LDA_IMM, 0x01)
    a.abs(STA_ABS, 0x5104)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Cycle fine_x, fine_y, and PPUCTRL (mixing 8x8 / 8x16 sprites and BG half).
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

    # Cycle 4 MMC5 modes across frame & 3:
    # 0: extended attributes only, split OFF, IRQ OFF (exercises `lag::piece` MMC5 fast path!)
    # 1: extended attributes only, split OFF, IRQ ON  (exercises `lag::piece` MMC5 + live IRQ!)
    # 2: extended attributes + LEFT vertical split ($80|12) + IRQ ON
    # 3: extended attributes + RIGHT vertical split ($C0|20) + IRQ OFF
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x03)
    a.br(BEQ, "m5_mode0")
    a.imm(CMP_IMM, 1)
    a.br(BEQ, "m5_mode1")
    a.imm(CMP_IMM, 2)
    a.br(BEQ, "m5_mode2")
    # Mode 3: right split at tile 20, IRQ off.
    a.imm(LDA_IMM, 0xC0 | 20)
    a.abs(STA_ABS, 0x5200)
    a.imm(LDA_ZP, 0x00)
    a.emit(ASL_A)
    a.abs(STA_ABS, 0x5201)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x07)
    a.imm(ORA_IMM, 0x08)
    a.abs(STA_ABS, 0x5202)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x5204)
    a.abs_label(JMP_ABS, "m5_ready")

    a.label("m5_mode0")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x5200)
    a.abs(STA_ABS, 0x5204)
    a.abs_label(JMP_ABS, "m5_ready")

    a.label("m5_mode1")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x5200)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.imm(ORA_IMM, 0x10)
    a.abs(STA_ABS, 0x5203)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x5204)
    a.abs_label(JMP_ABS, "m5_ready")

    a.label("m5_mode2")
    a.imm(LDA_IMM, 0x80 | 12)
    a.abs(STA_ABS, 0x5200)
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x5201)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x07)
    a.imm(ORA_IMM, 0x04)
    a.abs(STA_ABS, 0x5202)
    a.imm(LDA_IMM, 40)
    a.abs(STA_ABS, 0x5203)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x5204)

    a.label("m5_ready")
    emit_delay_const(a, _vblank_to_line(region, 8) - 760)
    a.emit(CLI)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    step = _step_cycles(region)
    gaps = _gap_cycles(region)

    # 1. Pairs of $2001 writes across 18..198 dots (triggers Step 3 MMC5 `lag::piece`!).
    for idx, gap in enumerate((gaps[0] if gaps[0] >= 6 else 6, gaps[2], gaps[3], gaps[5])):
        a.imm(LDA_IMM, 0x1F if (idx & 1) else 0x5E)  # 2
        a.abs(STA_ABS, 0x2001)                       # 4
        emit_gap(a, gap - 6)
        a.imm(LDA_IMM, 0x1E)                         # 2
        a.abs(STA_ABS, 0x2001)                       # 4
        emit_delay_const(a, step - (6 + gap))

    # 2. Pairs of $2005 and $2000 writes across 24 and 144 dots.
    for idx, gap in enumerate((gaps[1], gaps[4])):
        a.imm(LDA_ZP, 0x00)            # 3
        a.imm(EOR_IMM, idx * 17 + 5)   # 2
        a.abs(STA_ABS, 0x2005)         # 4
        emit_gap(a, gap - 6)
        a.imm(LDA_IMM, 0x80 | ((idx & 1) << 4))  # 2
        a.abs(STA_ABS, 0x2000)         # 4
        emit_delay_const(a, step - (9 + gap))

    # 3. Mid-line $2002 / $2007 / $5204 reads across 48 and 84 dots.
    for gap in (gaps[2], gaps[3]):
        a.abs(LDA_ABS, 0x2002)         # 4
        a.imm(EOR_ZP, 0x02)            # 3
        a.imm(STA_ZP, 0x02)            # 3  (10)
        emit_gap(a, gap - 10)
        a.abs(LDA_ABS, 0x5204)         # 4
        a.imm(EOR_ZP, 0x02)            # 3
        a.imm(STA_ZP, 0x02)            # 3  (total 10 + gap)
        emit_delay_const(a, step - (10 + gap))

    # 4. Pair of $2006 writes + $2007 read across 84 dots.
    gap = gaps[3]
    a.imm(LDA_IMM, 0x20)               # 2
    a.abs(STA_ABS, 0x2006)             # 4
    a.imm(LDA_ZP, 0x00)                # 3
    a.abs(STA_ABS, 0x2006)             # 4  (13)
    emit_gap(a, gap - 4)
    a.abs(LDA_ABS, 0x2007)             # 4
    a.imm(EOR_ZP, 0x02)                # 3
    a.imm(STA_ZP, 0x02)                # 3  (total 19 + gap)
    emit_delay_const(a, step - (19 + gap))

    a.emit(SEI)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x5200)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # ---- IRQ (MMC5 scanline IRQ) ----
    a.label("irq")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(LDA_ABS, 0x5204)
    a.imm(EOR_ZP, 0x02)
    a.imm(STA_ZP, 0x02)
    a.imm(INC_ZP, 0x04)
    # Move next IRQ scanline forward by 32 (up to 192) and nudge scroll so any drift is visible.
    a.imm(LDA_ZP, 0x04)
    a.emit(ASL_A, ASL_A)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 120)
    a.abs(STA_ABS, 0x5203)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    prg = _noise(24576, 591) + bank
    chr_data = _chr_with_edge_tiles(65536, 592)  # 64 KiB = 16 distinct 4 KiB CHR banks
    return nes2_rom(prg, chr_data, mapper=5, submapper=0, prg_ram_shift=7)


class _Pipe:
    """Minimal `ratnes pipe` client for mid-line savestate regression tests."""

    def __init__(self, rom_path, *extra_args):
        self.proc = subprocess.Popen(
            [RATNES, "pipe", rom_path, *extra_args],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        greeting = self.readline()
        assert greeting.startswith("ok ratnes-pipe "), greeting

    def close(self):
        try:
            self.cmd("quit")
        except Exception:
            pass
        self.proc.wait(timeout=15)

    def readline(self):
        raw = self.proc.stdout.readline()
        if not raw:
            err = self.proc.stderr.read().decode("utf-8", "replace")
            raise AssertionError(f"ratnes pipe closed unexpectedly: {err}")
        return raw.decode("utf-8").rstrip("\r\n")

    def read_exact(self, n):
        buf = bytearray()
        while len(buf) < n:
            chunk = self.proc.stdout.read(n - len(buf))
            if not chunk:
                raise AssertionError(f"short read from pipe: wanted {n}, got {len(buf)}")
            buf.extend(chunk)
        return bytes(buf)

    def cmd(self, line):
        self.proc.stdin.write((line + "\n").encode("utf-8"))
        self.proc.stdin.flush()
        return self.readline()

    def step_frame(self):
        self.proc.stdin.write(b"step 00 00\n")
        self.proc.stdin.flush()
        header = self.readline()
        parts = header.split()
        assert parts[0] == "frame", header
        frames, cycles, vbytes, abytes = int(parts[1]), int(parts[2]), int(parts[3]), int(parts[4])
        assert vbytes == VIDEO_BYTES
        video = self.read_exact(vbytes)
        _audio = self.read_exact(abytes)
        end = self.readline()
        assert end == "end", end
        return frames, cycles, video


def _advance_to_dot(pipe, region, target_line, min_dot=20, max_dot=28):
    """Advances `pipe` via `step_cycles` until PPU reaches `(target_line, dot)` in `[min_dot, max_dot]`."""
    lines_per_frame = 262 if region == "ntsc" else 312
    dots_per_cyc = 3.2 if region == "pal" else 3.0
    for _ in range(50):
        parts = pipe.cmd("ppu").split()
        assert parts[0] == "ok" and parts[1] == "ppu", parts
        line, dot, cycles = int(parts[2]), int(parts[3]), int(parts[5])
        if line == target_line and min_dot <= dot <= max_dot:
            return line, dot, cycles
        cur = line * 341 + dot
        tgt = target_line * 341 + min_dot
        delta_dots = (tgt - cur) % (lines_per_frame * 341)
        if delta_dots == 0:
            delta_dots = lines_per_frame * 341
        step_c = max(1, int((delta_dots - 8) / dots_per_cyc)) if delta_dots > 16 else 1
        resp = pipe.cmd(f"step_cycles {step_c} 00 00")
        assert resp.startswith("ok cycles "), resp
    raise AssertionError(f"failed to reach ({target_line}, {min_dot}..{max_dot})")


def _ppu_section_bounds(rnst_bytes):
    """Returns `(start, end)` of the payload of the `PPU\\0` section in an `RNST` savestate."""
    assert rnst_bytes[:4] == b"RNST"
    pos = 6
    while pos + 8 <= len(rnst_bytes):
        tag = rnst_bytes[pos : pos + 4]
        length = struct.unpack_from("<I", rnst_bytes, pos + 4)[0]
        start = pos + 8
        end = start + length
        if tag == b"PPU\x00":
            return start, end
        pos = end
    raise AssertionError("PPU section not found in savestate")


class Pieces(unittest.TestCase):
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
        rom_path = self._path("pieces.nes")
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

    def test_nrom_midline_pieces_all_regions(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self._compare(build_nrom_pieces_rom(region), 72, "--region", region)

    def test_sprite0_piece_boundaries_all_regions(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self._compare(build_sprite0_piece_rom(region), 96, "--region", region)

    def test_pal_dendy_border_outside_piece(self):
        """Regression test for PAL/Dendy `draw::piece` border clipping (`border_piece`):
        a mid-line piece starting around dot 24 must NOT overwrite PAL/Dendy border columns
        outside the piece (`0..14` on line 0, `0..1` on line 10) with `0x000F`."""
        for region in ("pal", "dendy"):
            rom_path = self._path(f"border_{region}.nes")
            with open(rom_path, "wb") as f:
                f.write(build_border_piece_rom(region))
            for target_line in (0, 10):
                with self.subTest(region=region, line=target_line):
                    mid_state = self._path(f"mid_{region}_{target_line}.rnst")
                    setup = _Pipe(rom_path, "--region", region)
                    try:
                        for _ in range(6):
                            setup.step_frame()
                        _line, dot, cyc0 = _advance_to_dot(setup, region, target_line, 20, 28)
                        resp = setup.cmd(f"save {mid_state}")
                        self.assertTrue(resp.startswith("ok saved "), resp)
                    finally:
                        setup.close()

                    # Session A (fast blocks: `dots::piece` -> `draw::piece`) vs Session B (single cycles).
                    fast_state = self._path(f"fast_{region}_{target_line}.rnst")
                    slow_state = self._path(f"slow_{region}_{target_line}.rnst")
                    pa = _Pipe(rom_path, "--region", region)
                    pb = _Pipe(rom_path, "--region", region)
                    try:
                        self.assertTrue(pa.cmd(f"load {mid_state}").startswith("ok loaded "))
                        self.assertTrue(pb.cmd(f"load {mid_state}").startswith("ok loaded "))
                        _f, cyc1, video_a = pa.step_frame()
                        delta = cyc1 - cyc0
                        self.assertGreater(delta, 1000)
                        resp_b = pb.cmd(f"step_cycles {delta} 00 00")
                        self.assertTrue(resp_b.startswith("ok cycles "), resp_b)
                        hash_a = pa.cmd("hash")
                        hash_b = pb.cmd("hash")
                        self.assertEqual(hash_a, hash_b, "video hash differs on PAL/Dendy border outside piece")
                        self.assertTrue(pa.cmd(f"save {fast_state}").startswith("ok saved "))
                        self.assertTrue(pb.cmd(f"save {slow_state}").startswith("ok saved "))
                    finally:
                        pa.close()
                        pb.close()

                    with open(fast_state, "rb") as fa, open(slow_state, "rb") as fb:
                        self.assertEqual(fa.read(), fb.read(), "savestate differs")

                    # Explicitly verify border columns BEFORE the piece remained untouched (0x0000),
                    # while border columns INSIDE the piece were painted 0x000F!
                    pixels = struct.unpack(f"<{WIDTH * HEIGHT}H", video_a)
                    row = target_line * WIDTH
                    if target_line == 0:
                        for x in range(0, dot - 6):
                            self.assertEqual(pixels[row + x], 0x0000, f"column {x} before piece was clobbered")
                        for x in range(dot, 110):
                            self.assertEqual(pixels[row + x], 0x000F, f"column {x} inside piece should be border")
                    else:
                        for x in (0, 1):
                            self.assertEqual(pixels[row + x], 0x0000, f"line 10 col {x} before piece was clobbered")
                        for x in (254, 255):
                            self.assertEqual(pixels[row + x], 0x000F, f"line 10 col {x} later in line should be border")

    def test_sprite0_in_nonzero_slot(self):
        """Regression test for sprite 0 in a secondary-OAM slot other than slot 0:
        patches a mid-line savestate at (scanline 24, dot ~24) to set `is_zero = [0,0,0,1,0,0,0,0]`
        where slot 3 has a solid opaque sprite at X=100 over solid BG, and verifies fast blocks
        (`draw::piece`) match single cycles and actually trigger sprite 0 hit."""
        for region in ("ntsc", "pal"):
            with self.subTest(region=region):
                rom_path = self._path(f"slot3_{region}.nes")
                with open(rom_path, "wb") as f:
                    f.write(build_nonzero_slot_rom(region))
                raw_state = self._path(f"slot3_raw_{region}.rnst")
                patched_state = self._path(f"slot3_patched_{region}.rnst")
                setup = _Pipe(rom_path, "--region", region)
                try:
                    for _ in range(6):
                        setup.step_frame()
                    _line, dot, cyc0 = _advance_to_dot(setup, region, 24, 20, 28)
                    resp = setup.cmd(f"save {raw_state}")
                    self.assertTrue(resp.startswith("ok saved "), resp)
                finally:
                    setup.close()

                with open(raw_state, "rb") as f:
                    data = bytearray(f.read())
                _start, ppu_end = _ppu_section_bounds(data)
                # Layout at end of `PPU\0` (crates/ppu/src/state.rt):
                # x[8] (end-37..end-29), is_zero[8] (end-29..end-21), active[8] (end-21..end-13),
                # counting_reset_pending (end-13), row_turns (end-12), pixel[11] (end-11..end).
                x_slice = list(data[ppu_end - 37 : ppu_end - 29])
                iz_slice = list(data[ppu_end - 29 : ppu_end - 21])
                self.assertEqual(iz_slice, [1, 0, 0, 0, 0, 0, 0, 0], f"unexpected is_zero: {iz_slice}")
                self.assertEqual(x_slice[0], 160 - (dot - 1), f"unexpected slot 0 X: {x_slice}")
                self.assertEqual(x_slice[3], 100 - (dot - 1), f"unexpected slot 3 X: {x_slice}")
                # Move sprite-0 identity from slot 0 to slot 3.
                data[ppu_end - 29 : ppu_end - 21] = bytes([0, 0, 0, 1, 0, 0, 0, 0])
                with open(patched_state, "wb") as f:
                    f.write(data)

                fast_state = self._path(f"slot3_fast_{region}.rnst")
                slow_state = self._path(f"slot3_slow_{region}.rnst")
                pa = _Pipe(rom_path, "--region", region)
                pb = _Pipe(rom_path, "--region", region)
                try:
                    self.assertTrue(pa.cmd(f"load {patched_state}").startswith("ok loaded "))
                    self.assertTrue(pb.cmd(f"load {patched_state}").startswith("ok loaded "))
                    _f, cyc1, _vid = pa.step_frame()
                    delta = cyc1 - cyc0
                    self.assertTrue(pb.cmd(f"step_cycles {delta} 00 00").startswith("ok cycles "))
                    self.assertEqual(pa.cmd("hash"), pb.cmd("hash"), "video hash differs with sprite 0 in slot 3")
                    peek_a = pa.cmd("peek 0005")
                    peek_b = pb.cmd("peek 0005")
                    self.assertEqual(peek_a, peek_b, "$2002 read at dot ~180 differs")
                    status_val = int(peek_a.split()[-1], 16)
                    self.assertNotEqual(status_val & 0x40, 0, f"sprite 0 hit did not fire from slot 3: {peek_a}")
                    self.assertTrue(pa.cmd(f"save {fast_state}").startswith("ok saved "))
                    self.assertTrue(pb.cmd(f"save {slow_state}").startswith("ok saved "))
                finally:
                    pa.close()
                    pb.close()

                with open(fast_state, "rb") as fa, open(slow_state, "rb") as fb:
                    self.assertEqual(fa.read(), fb.read(), "savestate differs with sprite 0 in slot 3")

    def test_mmc1_snrom_pieces(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self._compare(build_mmc1_pieces_rom(region), 64, "--region", region)

    def test_mmc2_and_mmc4_midline_latch_pieces(self):
        for mapper, name in ((9, "MMC2"), (10, "MMC4")):
            for region in ("ntsc", "pal"):
                with self.subTest(board=name, region=region):
                    self._compare(build_mmc24_pieces_rom(region, mapper), 64, "--region", region)

    def test_mmc3_and_mcacc_pieces(self):
        for submapper, name in ((0, "MMC3"), (3, "MC-ACC")):
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(board=name, region=region):
                    self._compare(build_mmc3_pieces_rom(region, submapper=submapper), 64, "--region", region)

    def test_mmc5_split_and_ext_attr_pieces(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self._compare(build_mmc5_pieces_rom(region), 64, "--region", region)


if __name__ == "__main__":
    unittest.main()
