"""Blocks vs single-cycle (`--coverage`) comparison tests for mid-line `$2002`
status polling (`crates/quick/src/status.rt::amid` and `flag_dots`).

Exercises mid-line `$2002` polling across NTSC, PAL, and Dendy:
1. Loops polling `$2002` for bit 6 (sprite 0 hit), bit 5 (sprite overflow), and
   both, beginning at every dot `0..=340` of a visible scanline (shifted by a
   1-cycle delay per frame, across multiple scanlines, and with +1-dot bursts).
2. Sprite 0 at Y = 0, 1, 30, 200, 238, 239, and 255, with 8x8 and 8x16 heights,
   opaque and transparent tiles, and left-column clipping on (`$1E`) and off (`$18`).
3. Seven, eight (including the diagonal overflow bug), and nine sprites on lines
   both during and after the line where mid-line polling begins, in 8x8 and 8x16.
4. Mid-line writes to `$2003` (aligned and misaligned) and `$2004` immediately
   before entering a `$2002` polling loop.
5. `OAMADDR != 0` (aligned and misaligned) when rendering begins at a line's start,
   immediately followed by `$2002` polling.
6. Rendering switched off (`$00`) and back on (`$1E`, `$08`, `$10`) mid-frame
   around and during `$2002` polling loops.

References:
- https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS
- https://www.nesdev.org/wiki/PPU_OAM#Sprite_zero_hits
- https://www.nesdev.org/wiki/PPU_sprite_evaluation
- https://www.nesdev.org/wiki/PPU_rendering#Line-by-line_timing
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
    _noise,
    _step_cycles,
    _vblank_to_line,
    emit_common_ppu_init,
    emit_delay_const,
    emit_delay_helpers,
    emit_idle_sled,
)


def _lines_cycles(region, lines):
    """Approximate CPU cycles for `lines` scanlines."""
    if region == "pal":
        return (lines * 341 * 5) // 16
    return (lines * 341) // 3


def _midline_chr(size=8192):
    """Deterministic CHR ROM with identical tiles in each 4 KiB half:
    - Tile $00: empty
    - Tile $01: solid opaque ($FF)
    - Tile $02, $03: solid opaque ($FF) — 8x16 solid pair
    - Tile $04, $05: empty ($00) — 8x8 and 8x16 transparent pair
    - Tile $06, $07: top 4 rows empty, bottom 4 rows solid ($06) + solid ($07)
    - Tile $08: leftmost pixel only ($80)
    - Tile $09: checkered pattern for visible BG variation
    """
    buf = bytearray(size)
    for bank in range(0, size, 4096):
        # Tiles $01, $02, $03: solid opaque.
        for tile in (1, 2, 3):
            base = bank + tile * 16
            buf[base : base + 16] = b"\xFF" * 16
        # Tiles $04, $05: transparent (already zero).
        # Tile $06: 4 empty rows then 4 solid rows; Tile $07: solid.
        buf[bank + 0x64 : bank + 0x68] = b"\xFF" * 4
        buf[bank + 0x6C : bank + 0x70] = b"\xFF" * 4
        buf[bank + 0x70 : bank + 0x80] = b"\xFF" * 16
        # Tile $08: leftmost pixel only.
        buf[bank + 0x80 : bank + 0x88] = b"\x80" * 8
        # Tile $09: checkered pattern.
        buf[bank + 0x90 : bank + 0x98] = b"\xAA\x55\xAA\x55\xAA\x55\xAA\x55"
        buf[bank + 0x98 : bank + 0xA0] = b"\x55\xAA\x55\xAA\x55\xAA\x55\xAA"
    return bytes(buf)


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


def align_page(a):
    rem = a.pc & 0xFF
    if rem != 0:
        a.buf.extend(b"\xEA" * (256 - rem))


def emit_solid_nametable(a):
    """Fills nametables 0 and 1 ($2000..$27FF) with solid opaque tile $01 so
    sprite 0 hits reliably at any visible scanline and X column."""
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


def emit_enable_pulse1(a):
    """Enables APU pulse 1 at constant volume so audio catches any cycle drift."""
    a.imm(LDA_IMM, 0x01)
    a.abs(STA_ABS, 0x4015)
    a.imm(LDA_IMM, 0xBF)
    a.abs(STA_ABS, 0x4000)


def emit_drive_pulse1(a):
    """Updates pulse 1 timer from the accumulated `$02` status checksum."""
    a.imm(LDA_ZP, 0x02)
    a.imm(ORA_IMM, 0x20)
    a.abs(STA_ABS, 0x4002)
    a.imm(LDA_IMM, 0x08)
    a.abs(STA_ABS, 0x4003)


def emit_nmi_visual_hash(a):
    """Writes the `$02` checksum into nametable row 0 so any `$2002` change also
    changes the frame hash."""
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.imm(AND_IMM, 0x01)
    a.imm(ORA_IMM, 0x08)
    a.abs(STA_ABS, 0x2007)


def emit_line_shift_helper(a, region):
    """Emits `delay_line_shift` which delays by `(A & 7)` chunks of scanlines:
    - NTSC/Dendy: 341 cycles/chunk (= 3 whole scanlines + 0 dots, keeping dot phase exact)
    - PAL: 107 cycles/chunk (~1 scanline)
    Clobbers A/X/Y."""
    chunk = 107 if region == "pal" else 341
    a.label("delay_line_shift")
    a.imm(AND_IMM, 0x07)
    a.emit(TAY)
    a.br(BEQ, "dls_done")
    a.label("dls_loop")
    emit_delay_const(a, chunk - 5)  # DEY (2) + BNE (3 taken) = 5 cycles
    a.emit(DEY)
    a.br(BNE, "dls_loop")
    a.label("dls_done")
    a.emit(RTS)


def build_every_dot_poll_rom(region, mode):
    """Sweeps mid-line `$2002` polling across every dot `0..=340` of a visible line
    (shifted by +1 CPU cycle/frame, across 8 scanline offsets, and with +1-dot bursts)
    for:
    - `mode == "bit6"`: `LDA $2002; AND #$40; BEQ` (sprite 0 hit),
    - `mode == "bit5"`: `LDA $2002; AND #$20; BEQ` (sprite overflow),
    - `mode == "both"`: `LDA $2002; AND #$60; BEQ` (either) followed by
      `LDA $2002; AND #$60; CMP #$60; BNE` (both bit 6 and bit 5)."""
    assert mode in ("bit6", "bit5", "both")
    bursts = 4 if region == "pal" else 3
    a = Asm(0xE000)
    emit_delay_helpers(a)
    emit_line_shift_helper(a, region)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(STA_ZP, 0x00)  # frame counter
    a.imm(STA_ZP, 0x02)  # $2002 checksum
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    emit_common_ppu_init(a, fill_chr_ram=False)
    emit_solid_nametable(a)
    emit_enable_pulse1(a)

    entries = []
    if mode == "bit6":
        entries.append((0, 105, 0x01, 0x00, 64))
    elif mode == "bit5":
        # Sprite 0 off-screen; 9 sprites on line 106 (evaluated on line 105).
        entries.append((0, 255, 0x01, 0x00, 64))
        for i in range(9):
            entries.append((2 + i, 105, 0x02, i & 3, 16 + i * 24))
    else:
        # Sprite 0 hits on line 76 (Y=75), 9 sprites overflow on line 145 (Y=145).
        entries.append((0, 75, 0x01, 0x00, 64))
        for i in range(9):
            entries.append((2 + i, 145, 0x02, i & 3, 16 + i * 24))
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

    # ---- NMI ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.imm(INC_ZP, 0x00)

    emit_nmi_visual_hash(a)

    # Move sprite 0 X slightly each frame (for bit6/both) or a marker sprite (for bit5)
    if mode != "bit5":
        a.abs(LDA_ABS, 0x0203)
        a.emit(CLC)
        a.imm(ADC_IMM, 0x03)
        a.imm(AND_IMM, 0x3F)
        a.imm(ORA_IMM, 0x20)
        a.abs(STA_ABS, 0x0203)
    else:
        a.abs(LDA_ABS, 0x020B)
        a.emit(CLC)
        a.imm(ADC_IMM, 0x03)
        a.abs(STA_ABS, 0x020B)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Prime polling (`note_poll` notices polling during VBlank) with 3 tight $2002 reads.
    a.abs(BIT_ABS, 0x2002)
    a.abs(BIT_ABS, 0x2002)
    a.abs(BIT_ABS, 0x2002)

    # Wait to visible line 8, then shift by +1 CPU cycle per frame AND by (frame >> 4) scanlines.
    emit_delay_const(a, _vblank_to_line(region, 8) - 700)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")
    a.imm(LDA_ZP, 0x00)
    a.emit(LSR_A, LSR_A, LSR_A, LSR_A)
    a.abs_label(JSR, "delay_line_shift")

    # Emit `bursts - 1` fixed-cycle mid-line poll bursts spaced by exact `_step_cycles(region)`
    # (+1.0 PPU dot each!), followed by the real flag-waiting poll loop at the final +1 dot.
    align_page(a)
    for b in range(bursts - 1):
        # Pin exact dot with $2005 write (7 cycles), then 10-iteration $2002 poll (2 + 10*15 - 1 = 151 cycles)
        a.imm(LDA_ZP, 0x00)           # 3
        a.abs(STA_ABS, 0x2005)        # 4
        a.imm(LDX_IMM, 10)            # 2
        lbl = f"burst_{b}"
        a.label(lbl)
        a.abs(LDA_ABS, 0x2002)        # 4
        a.imm(EOR_ZP, 0x02)           # 3
        a.imm(STA_ZP, 0x02)           # 3
        a.emit(DEX)                   # 2
        a.br(BNE, lbl)                # 3 taken, 2 last -> 149 + 2 = 151
        emit_delay_const(a, _step_cycles(region) - 158)

    # Final +1-dot starting position: pin dot with $2005 write, then poll for target flag(s).
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2005)
    align_page(a)
    if mode == "bit6":
        a.label("wait_bit6")
        a.abs(LDA_ABS, 0x2002)
        a.emit(TAX)
        a.imm(EOR_ZP, 0x02)
        a.imm(STA_ZP, 0x02)
        a.emit(TXA)
        a.imm(AND_IMM, 0x40)
        a.br(BEQ, "wait_bit6")
    elif mode == "bit5":
        a.label("wait_bit5")
        a.abs(LDA_ABS, 0x2002)
        a.emit(TAX)
        a.imm(EOR_ZP, 0x02)
        a.imm(STA_ZP, 0x02)
        a.emit(TXA)
        a.imm(AND_IMM, 0x20)
        a.br(BEQ, "wait_bit5")
    else:
        # First poll for either bit 6 or bit 5 (exits on sprite 0 hit at line 76).
        a.label("wait_either")
        a.abs(LDA_ABS, 0x2002)
        a.emit(TAX)
        a.imm(EOR_ZP, 0x02)
        a.imm(STA_ZP, 0x02)
        a.emit(TXA)
        a.imm(AND_IMM, 0x60)
        a.br(BEQ, "wait_either")
        # Mid-line scroll split, then poll until BOTH bit 6 and bit 5 are set (line 145).
        a.imm(LDA_ZP, 0x02)
        a.abs(STA_ABS, 0x2005)
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2005)
        a.label("wait_both")
        a.abs(LDA_ABS, 0x2002)
        a.emit(TAX)
        a.imm(EOR_ZP, 0x02)
        a.imm(STA_ZP, 0x02)
        a.emit(TXA)
        a.imm(AND_IMM, 0x60)
        a.imm(CMP_IMM, 0x60)
        a.br(BNE, "wait_both")

    emit_drive_pulse1(a)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 701) + bank, _midline_chr(), mapper=0, flags6=1)


def build_sprite0_positions_rom(region, tall, transparent, clip_left):
    """Cycles sprite 0 Y through `(0, 1, 30, 200, 238, 239, 255)` across frames,
    with configurable height (`8x8`/`8x16`), opacity (`opaque`/`transparent`),
    and left-column clipping (`$1E` vs `$18`), polling `$2002` across the entire
    visible screen from swept mid-line start dots."""
    ctrl = 0xA0 if tall else 0x80
    mask = 0x18 if clip_left else 0x1E
    tile = 0x04 if transparent else (0x02 if tall else 0x01)
    # 7 exact Y positions requested.
    y_table = (0, 1, 30, 200, 238, 239, 255)
    # X positions cycling across clipped (0), partially clipped (2, 7), and unclipped (8, 40, 254).
    x_table = (0, 2, 7, 8, 40, 254, 4, 120) if clip_left else (0, 8, 40, 120, 200, 248, 254, 16)

    a = Asm(0xE000)
    emit_delay_helpers(a)

    a.label("s0_ys")
    a.emit(*y_table)
    a.label("s0_xs")
    a.emit(*x_table)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(STA_ZP, 0x00)  # NMI frame counter
    a.imm(STA_ZP, 0x01)  # last processed frame
    a.imm(STA_ZP, 0x02)  # $2002 checksum
    a.imm(STA_ZP, 0x03)  # Y index 0..6
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    emit_common_ppu_init(a, fill_chr_ram=False)
    emit_solid_nametable(a)
    emit_enable_pulse1(a)

    entries = [
        (0, 0, tile, 0x00, x_table[0]),
        # Visible moving marker sprite 1 at Y=100 so frames always vary even when sprite 0 is off-screen.
        (1, 100, 0x02, 0x01, 40),
    ]
    emit_oam_indexed(a, entries)

    # Clear any in-progress VBlank flag first, then wait for a fresh VBlank start (line 241)
    # before initial OAM DMA so PAL's forced OAM refresh (lines 265..310) never collides with it.
    a.abs(BIT_ABS, 0x2002)
    a.label("vbl3")
    a.abs(BIT_ABS, 0x2002)
    a.br(BPL, "vbl3")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2003)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, ctrl)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, mask)
    a.abs(STA_ABS, 0x2001)

    # ---- Main frame loop (polls all the way across lines 0..239 into VBlank without NMI nesting) ----
    a.label("frame")
    a.imm(LDA_ZP, 0x00)
    a.imm(EOR_ZP, 0x01)
    a.br(BEQ, "frame")
    a.imm(LDA_ZP, 0x00)
    a.imm(STA_ZP, 0x01)

    a.abs(BIT_ABS, 0x2002)
    emit_nmi_visual_hash(a)

    # Select sprite 0 Y from y_table[0..6] and advance Y index mod 7.
    a.imm(LDA_ZP, 0x03)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "s0_ys")
    a.abs(STA_ABS, 0x0200)
    a.imm(INC_ZP, 0x03)
    a.imm(LDA_ZP, 0x03)
    a.imm(CMP_IMM, 7)
    a.br(BCC, "y_ok")
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x03)
    a.label("y_ok")

    # Select sprite 0 X from x_table[frame & 7] and move marker sprite 1.
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x07)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "s0_xs")
    a.abs(STA_ABS, 0x0203)
    a.abs(LDA_ABS, 0x0207)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x07)
    a.abs(STA_ABS, 0x0207)

    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2003)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, ctrl)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, mask)
    a.abs(STA_ABS, 0x2001)

    # Prime polling and wait to visible line 0 (swept +1 CPU cycle/frame).
    a.abs(BIT_ABS, 0x2002)
    a.abs(BIT_ABS, 0x2002)
    a.abs(BIT_ABS, 0x2002)
    emit_delay_const(a, _vblank_to_line(region, 0) - 700)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x7F)
    a.abs_label(JSR, "delay_exact")

    # Continuously poll $2002 in mid-line bursts across ALL 240 visible scanlines (crossing
    # Y = 0, 1, 30, 200, 238, 239, 255) until the next VBlank NMI fires!
    a.label("poll_chunk")
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDX_IMM, 150)
    a.label("poll_loop")
    a.abs(LDA_ABS, 0x2002)
    a.imm(EOR_ZP, 0x02)
    a.imm(STA_ZP, 0x02)
    a.imm(LDA_ZP, 0x00)
    a.imm(EOR_ZP, 0x01)
    a.br(BNE, "frame_done")
    a.emit(DEX)
    a.br(BNE, "poll_loop")
    a.abs_label(JMP_ABS, "poll_chunk")

    a.label("frame_done")
    emit_drive_pulse1(a)
    a.abs_label(JMP_ABS, "frame")

    a.label("nmi")
    a.imm(INC_ZP, 0x00)
    a.emit(RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 711 + int(tall) * 4 + int(transparent) * 2 + int(clip_left)) + bank, _midline_chr(), mapper=0, flags6=1)


def build_sprite_counts_after_poll_rom(region):
    """Tests 7, 8 (no overflow + diagonal overflow bug), and 9 sprites both on the
    scanline where mid-line polling starts (line 29) and on lines after polling begins
    (line 99), cycling 8x8 and 8x16 and sweeping +1 CPU cycle/frame."""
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
    a.imm(STA_ZP, 0x02)  # $2002 checksum
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    emit_common_ppu_init(a, fill_chr_ram=False)
    emit_solid_nametable(a)
    emit_enable_pulse1(a)

    # Base OAM:
    # - Slots 1..7 at Y=29 (7 sprites evaluated on line 29)
    # - Slots 20..26 at Y=99 (7 sprites evaluated on line 99)
    # - All X coordinates in 128..192 and tile=$02 / attr=0..3 stay disjoint from
    #   both [14..44] and [84..114] so Layout 1 (8 sprites) never triggers an accidental
    #   diagonal overflow in either 8x8 or 8x16 mode.
    entries = [(0, 0xF0, 0x01, 0x00, 192)]
    for i in range(7):
        entries.append((1 + i, 29, 0x02, i & 3, 128 + i * 8))
        entries.append((20 + i, 99, 0x02, i & 3, 132 + i * 8))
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

    # ---- NMI ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.imm(INC_ZP, 0x00)

    emit_nmi_visual_hash(a)

    # Reset dynamic slots 8, 9 (band 29) and 27, 28, 29 (band 99) to off-screen $F0 / tile $02.
    a.imm(LDA_IMM, 0xF0)
    for slot in (8, 9, 27, 28, 29):
        a.abs(STA_ABS, 0x0200 + slot * 4)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x0200 + 29 * 4 + 1)

    # Layout = frame & 3:
    # 0 -> 7 sprites on lines 29 and 99 (no overflow)
    # 1 -> 8 sprites on lines 29 and 99 (oam2 full, no overflow)
    # 2 -> 8 sprites on line 99 + diagonal overflow bug (slot 29 tile byte = 99)
    # 3 -> 9 sprites on lines 29 and 99 (direct 9-sprite overflow)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x03)
    a.br(BEQ, "lay_done")
    # Layouts 1, 2, 3 all enable the 8th sprite on both bands (slots 8 and 27).
    a.imm(LDA_IMM, 29)
    a.abs(STA_ABS, 0x0200 + 8 * 4)
    a.imm(LDA_IMM, 99)
    a.abs(STA_ABS, 0x0200 + 27 * 4)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x03)
    a.imm(CMP_IMM, 0x01)
    a.br(BEQ, "lay_done")
    a.imm(CMP_IMM, 0x02)
    a.br(BNE, "lay_9")
    # Layout 2: diagonal overflow bug on line 99 (slot 28 Y=$F0, slot 29 tile byte = 99).
    a.imm(LDA_IMM, 99)
    a.abs(STA_ABS, 0x0200 + 29 * 4 + 1)
    a.abs_label(JMP_ABS, "lay_done")
    a.label("lay_9")
    # Layout 3: 9th sprite on both bands (slots 9 and 28).
    a.imm(LDA_IMM, 29)
    a.abs(STA_ABS, 0x0200 + 9 * 4)
    a.imm(LDA_IMM, 99)
    a.abs(STA_ABS, 0x0200 + 28 * 4)

    a.label("lay_done")
    # Toggle sprite 0 between Y=60 and Y=$F0 every 4 frames so hit+overflow combinations vary.
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x04)
    a.br(BEQ, "s0_off")
    a.imm(LDA_IMM, 60)
    a.abs_label(JMP_ABS, "s0_set")
    a.label("s0_off")
    a.imm(LDA_IMM, 0xF0)
    a.label("s0_set")
    a.abs(STA_ABS, 0x0200)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Toggle 8x8 / 8x16 every 8 frames (bit 3 -> bit 5).
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x08)
    a.emit(ASL_A, ASL_A)
    a.imm(ORA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Prime polling and enter line 29 at a swept dot (+1 CPU cycle/frame).
    a.abs(BIT_ABS, 0x2002)
    a.abs(BIT_ABS, 0x2002)
    a.abs(BIT_ABS, 0x2002)
    emit_delay_const(a, _vblank_to_line(region, 29) - 700)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    # Mid-line $2005 write on line 29 (in the middle of 7/8/9 sprite evaluation!),
    # then poll $2002 continuously from line 29 through line 125 (crossing line 99's 7/8/9 sprites!).
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDY_IMM, 4)
    a.label("poll_outer")
    a.imm(LDX_IMM, 180)
    a.label("poll_inner")
    a.abs(LDA_ABS, 0x2002)
    a.imm(EOR_ZP, 0x02)
    a.imm(STA_ZP, 0x02)
    a.emit(DEX)
    a.br(BNE, "poll_inner")
    a.emit(DEY)
    a.br(BNE, "poll_outer")

    emit_drive_pulse1(a)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 721) + bank, _midline_chr(), mapper=0, flags6=1)


def build_midline_2003_2004_poll_rom(region):
    """Performs mid-line writes to `$2003` (aligned and misaligned) and `$2004`
    immediately before entering `$2002` polling loops, swept +1 CPU cycle/frame."""
    a = Asm(0xE000)
    emit_delay_helpers(a)

    # 16 OAMADDR values covering aligned (0, 4, 8, $1C, $40, $80, $F8, $FC) and misaligned.
    a.label("oam_addrs")
    a.emit(0x00, 0x01, 0x02, 0x03, 0x04, 0x08, 0x10, 0x11, 0x1C, 0x40, 0x80, 0xF8, 0xFC, 0xFD, 0xFE, 0xFF)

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
    emit_enable_pulse1(a)

    # Sprite 0 at Y=60 + 8 sprites at Y=29 + 9 sprites at Y=95.
    entries = [(0, 60, 0x01, 0x00, 56)]
    for i in range(8):
        entries.append((1 + i, 29, 0x02, i & 3, 12 + i * 28))
    for i in range(9):
        entries.append((20 + i, 95, 0x02, i & 3, 8 + i * 26))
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

    # ---- NMI ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.imm(INC_ZP, 0x00)

    emit_nmi_visual_hash(a)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Prime polling and sweep into line 29 (+1 CPU cycle/frame).
    a.abs(BIT_ABS, 0x2002)
    a.abs(BIT_ABS, 0x2002)
    a.abs(BIT_ABS, 0x2002)
    emit_delay_const(a, _vblank_to_line(region, 29) - 700)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    # Mid-line $2003 and $2004 writes right before polling $2002!
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x0F)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "oam_addrs")
    a.abs(STA_ABS, 0x2003)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x01)
    a.br(BNE, "w4_off")
    a.imm(LDA_IMM, 29)
    a.abs_label(JMP_ABS, "w4_do")
    a.label("w4_off")
    a.imm(LDA_IMM, 0xF0)
    a.label("w4_do")
    a.abs(STA_ABS, 0x2004)

    # Immediately poll $2002 across ~45 scanlines (lines 29..74, crossing sprite 0 at Y=60!).
    a.imm(LDY_IMM, 2)
    a.label("p1_outer")
    a.imm(LDX_IMM, 170)
    a.label("p1_inner")
    a.abs(LDA_ABS, 0x2002)
    a.imm(EOR_ZP, 0x02)
    a.imm(STA_ZP, 0x02)
    a.emit(DEX)
    a.br(BNE, "p1_inner")
    a.emit(DEY)
    a.br(BNE, "p1_outer")

    # Second mid-line $2003 + $2004 write around line 80..95 followed immediately by polling!
    a.imm(LDA_ZP, 0x00)
    a.imm(EOR_IMM, 0x05)
    a.imm(AND_IMM, 0x0F)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "oam_addrs")
    a.abs(STA_ABS, 0x2003)
    a.imm(LDA_IMM, 95)
    a.abs(STA_ABS, 0x2004)

    a.imm(LDY_IMM, 2)
    a.label("p2_outer")
    a.imm(LDX_IMM, 170)
    a.label("p2_inner")
    a.abs(LDA_ABS, 0x2002)
    a.imm(EOR_ZP, 0x02)
    a.imm(STA_ZP, 0x02)
    a.emit(DEX)
    a.br(BNE, "p2_inner")
    a.emit(DEY)
    a.br(BNE, "p2_outer")

    emit_drive_pulse1(a)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 731) + bank, _midline_chr(), mapper=0, flags6=1)


def build_nonzero_oamaddr_poll_rom(region):
    """Keeps rendering OFF across VBlank and pre-render so `OAMADDR` stays non-zero
    at the start of visible line 2 (16 aligned and misaligned values including `$FC..$FF`),
    turns rendering ON, and immediately enters a `$2002` polling loop."""
    a = Asm(0xE000)
    emit_delay_helpers(a)

    a.label("oam_starts")
    a.emit(0x04, 0x08, 0x1C, 0x40, 0x80, 0xFC, 0x01, 0x02, 0x03, 0x05, 0x1F, 0x7E, 0xFB, 0xFD, 0xFE, 0xFF)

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
    emit_enable_pulse1(a)

    # Populate OAM with sprites on lines 2, 3, 40 (sprite 0), and 90 (9 sprites),
    # plus tile bytes equal to 2/3 so misaligned OAMADDR affects evaluation!
    entries = [(0, 40, 0x01, 0x00, 48)]
    for i in range(1, 10):
        entries.append((i, 2 if i < 6 else 3, 0x02, i & 3, 16 + i * 22))
    for i in range(9):
        entries.append((20 + i, 90, 0x03, i & 3, 12 + i * 26))
    for i in range(56, 64):
        entries.append((i, 2, 0x02, 0x00, (i - 56) * 24 + 8))
    emit_oam_indexed(a, entries)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x00)  # keep rendering OFF across VBlank/pre-render
    a.abs(STA_ABS, 0x2001)
    emit_idle_sled(a)

    # ---- NMI ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.imm(INC_ZP, 0x00)

    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)

    emit_nmi_visual_hash(a)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x0F)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "oam_starts")
    a.abs(STA_ABS, 0x2003)

    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)

    # Prime polling during VBlank, wait to visible line 2 (+1 CPU cycle/frame),
    # turn rendering ON while OAMADDR != 0, and immediately poll $2002 across lines 2..130!
    a.abs(BIT_ABS, 0x2002)
    a.abs(BIT_ABS, 0x2002)
    a.abs(BIT_ABS, 0x2002)
    emit_delay_const(a, _vblank_to_line(region, 2) - 670)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.imm(LDY_IMM, 4)
    a.label("poll_outer")
    a.imm(LDX_IMM, 200)
    a.label("poll_inner")
    a.abs(LDA_ABS, 0x2002)
    a.imm(EOR_ZP, 0x02)
    a.imm(STA_ZP, 0x02)
    a.emit(DEX)
    a.br(BNE, "poll_inner")
    a.emit(DEY)
    a.br(BNE, "poll_outer")

    emit_drive_pulse1(a)
    # Turn rendering off before VBlank so OAMADDR is preserved into the next frame's line 2.
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 741) + bank, _midline_chr(), mapper=0, flags6=1)


def build_render_toggle_poll_rom(region):
    """Switches rendering OFF (`$00`) and back ON (`$1E`, `$08`, `$10`, `$1E`) mid-frame
    around and during `$2002` polling loops, sweeping +1 CPU cycle/frame."""
    a = Asm(0xE000)
    emit_delay_helpers(a)

    a.label("masks")
    a.emit(0x1E, 0x08, 0x10, 0x1E)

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
    emit_enable_pulse1(a)

    # Sprite 0 at Y=55 (covered while rendering is OFF) or Y=105 (covered after rendering returns ON),
    # plus 9 overflow sprites at Y=60 and Y=135.
    entries = [(0, 105, 0x01, 0x00, 48)]
    for i in range(9):
        entries.append((1 + i, 60, 0x02, i & 3, 12 + i * 24))
        entries.append((20 + i, 135, 0x02, i & 3, 16 + i * 24))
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

    # ---- NMI ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.abs(BIT_ABS, 0x2002)
    a.imm(INC_ZP, 0x00)

    emit_nmi_visual_hash(a)

    # Alternate sprite 0 Y between 55 (during OFF window) and 105 (during ON window).
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x01)
    a.br(BEQ, "y_on")
    a.imm(LDA_IMM, 55)
    a.abs_label(JMP_ABS, "y_done")
    a.label("y_on")
    a.imm(LDA_IMM, 105)
    a.label("y_done")
    a.abs(STA_ABS, 0x0200)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Prime polling and wait to line 12 (+1 CPU cycle/frame).
    a.abs(BIT_ABS, 0x2002)
    a.abs(BIT_ABS, 0x2002)
    a.abs(BIT_ABS, 0x2002)
    emit_delay_const(a, _vblank_to_line(region, 12) - 700)
    a.imm(LDA_ZP, 0x00)
    a.abs_label(JSR, "delay_exact")

    # Phase 1: poll $2002 with rendering ON (~28 lines: lines 12..40).
    a.imm(LDX_IMM, 210)
    a.label("on1")
    a.abs(LDA_ABS, 0x2002)
    a.imm(EOR_ZP, 0x02)
    a.imm(STA_ZP, 0x02)
    a.emit(DEX)
    a.br(BNE, "on1")

    # Phase 2: switch rendering OFF mid-line and poll $2002 while OFF (~35 lines: lines 40..75).
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDX_IMM, 250)
    a.label("off1")
    a.abs(LDA_ABS, 0x2002)
    a.imm(EOR_ZP, 0x02)
    a.imm(STA_ZP, 0x02)
    a.emit(DEX)
    a.br(BNE, "off1")

    # Phase 3: switch rendering ON mid-line (cycling $1E / $08 / $10 / $1E) and immediately poll
    # $2002 (crossing both the settling dots and lines 75..165!).
    a.imm(LDA_ZP, 0x00)
    a.emit(LSR_A)
    a.imm(AND_IMM, 0x03)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "masks")
    a.abs(STA_ABS, 0x2001)
    a.imm(LDY_IMM, 3)
    a.label("on2_outer")
    a.imm(LDX_IMM, 200)
    a.label("on2_inner")
    a.abs(LDA_ABS, 0x2002)
    a.imm(EOR_ZP, 0x02)
    a.imm(STA_ZP, 0x02)
    a.emit(DEX)
    a.br(BNE, "on2_inner")
    a.emit(DEY)
    a.br(BNE, "on2_outer")

    emit_drive_pulse1(a)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    a.label("irq")
    a.emit(RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    return ines(_noise(8192, 751) + bank, _midline_chr(), mapper=0, flags6=1)


class StatusMidlineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ratnes_status_midline_")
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

    def _compare(self, rom, tag, frames, *options, min_pictures=None):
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
        need = min_pictures if min_pictures is not None else max(4, frames // 4)
        self.assertGreater(len(pictures), need, f"too few distinct frames ({tag})")
        return parse_coverage(cov_path)

    def test_poll_every_dot_bit6_bit5_and_both(self):
        for mode in ("bit6", "bit5", "both"):
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(mode=mode, region=region):
                    cov = self._compare(
                        build_every_dot_poll_rom(region, mode),
                        f"everydot_{mode}_{region}",
                        115,
                        "--region",
                        region,
                        min_pictures=20,
                    )
                    self.assertGreater(cov.get("ppu.r2002.total", 0), 10000)
                    self.assertGreater(cov.get("ppu.w2005_rendering.visible", 0), 200)
                    if mode in ("bit6", "both"):
                        self.assertGreaterEqual(cov.get("ppu.spr0_hit.sets", 0), 80)
                    if mode in ("bit5", "both"):
                        self.assertGreaterEqual(cov.get("ppu.sprite_overflow.sets", 0), 80)

    def test_sprite0_y_positions_sizes_transparency_and_left_clip(self):
        cases = (
            ("8x8_opaque_full", False, False, False),
            ("8x16_opaque_full", True, False, False),
            ("8x8_transparent", False, True, False),
            ("8x16_transparent", True, True, False),
            ("8x8_opaque_clip", False, False, True),
            ("8x16_opaque_clip", True, False, True),
        )
        for name, tall, transparent, clip_left in cases:
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(case=name, region=region):
                    cov = self._compare(
                        build_sprite0_positions_rom(region, tall, transparent, clip_left),
                        f"spr0pos_{name}_{region}",
                        28,
                        "--region",
                        region,
                        min_pictures=8,
                    )
                    self.assertGreater(cov.get("ppu.r2002.total", 0), 10000)
                    if transparent:
                        self.assertEqual(cov.get("ppu.spr0_hit.sets", 0), 0)
                    else:
                        self.assertGreater(cov.get("ppu.spr0_hit.sets", 0), 8)
                    if tall:
                        self.assertGreater(cov.get("ppu.sprite_8x16_cycles", 0), 10000)
                    else:
                        self.assertEqual(cov.get("ppu.sprite_8x16_cycles", 0), 0)

    def test_seven_eight_nine_sprites_after_poll(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                cov = self._compare(
                    build_sprite_counts_after_poll_rom(region),
                    f"counts_{region}",
                    48,
                    "--region",
                    region,
                    min_pictures=10,
                )
                self.assertGreater(cov.get("ppu.r2002.total", 0), 10000)
                # Layouts 2 and 3 (half the frames) trigger overflow; 0 and 1 do not.
                self.assertGreaterEqual(cov.get("ppu.sprite_overflow.sets", 0), 16)
                self.assertLess(cov.get("ppu.sprite_overflow.sets", 0), 36)
                self.assertGreater(cov.get("ppu.spr0_hit.sets", 0), 12)
                self.assertGreater(cov.get("ppu.sprite_8x16_cycles", 0), 10000)

    def test_midline_2003_2004_writes_before_poll(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                cov = self._compare(
                    build_midline_2003_2004_poll_rom(region),
                    f"oam2003_2004_{region}",
                    48,
                    "--region",
                    region,
                    min_pictures=10,
                )
                self.assertGreater(cov.get("reg.2003.write", 0), 70)
                self.assertGreater(cov.get("reg.2004.write", 0), 70)
                self.assertGreater(cov.get("ppu.r2002.total", 0), 10000)
                self.assertGreater(cov.get("ppu.sprite_overflow.sets", 0), 10)

    def test_nonzero_oamaddr_at_line_start_poll(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                cov = self._compare(
                    build_nonzero_oamaddr_poll_rom(region),
                    f"nonzero_oamaddr_{region}",
                    48,
                    "--region",
                    region,
                    min_pictures=10,
                )
                self.assertGreaterEqual(cov.get("ppu.render_on.visible", 0), 36)
                self.assertGreater(cov.get("ppu.r2002.total", 0), 10000)

    def test_rendering_off_and_on_midline_poll(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                cov = self._compare(
                    build_render_toggle_poll_rom(region),
                    f"render_toggle_{region}",
                    48,
                    "--region",
                    region,
                    min_pictures=10,
                )
                self.assertGreaterEqual(cov.get("ppu.render_off.visible", 0), 36)
                self.assertGreaterEqual(cov.get("ppu.render_on.visible", 0), 36)
                self.assertGreater(cov.get("ppu.r2002.total", 0), 10000)
                self.assertGreater(cov.get("ppu.spr0_hit.sets", 0), 8)
                self.assertGreater(cov.get("ppu.sprite_overflow.sets", 0), 10)


if __name__ == "__main__":
    unittest.main()
