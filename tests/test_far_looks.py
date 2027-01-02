"""Fast-path vs single-cycle equivalence for multi-line mid-line and pre-render lookahead on
MMC3 (Revision A and B) and Acclaim MC-ACC (NES 2.0 submapper 3).

Exercises `rises::mmc3_mid_far`, `clocks::mcacc_far`, `clocks::mcacc_rest`, and `Quick.by_board`:
- MMC3 Rev B (submapper 0), MMC3 Rev A (submapper 4), and MC-ACC (submapper 3).
- Interrupts armed several lines ahead while rendering is switched on, with latch ($C000),
  reload ($C001), enable ($E001), and pattern halves / sprite size ($2000) written across
  every position of a scanline (dots 0..=340).
- 8x8 and 8x16 sprites with all-even, all-odd, and mixed odd/even tile numbers.
- Sprite memory modified via $2003/$2004 writes with rendering off immediately before
  switching rendering back on mid-line (including dots > 320 with oam_addr != 0 and dot 340).
- Mid-line and pre-render lookahead across the pre-render scanline in both odd and even frames
  (including odd NTSC dot-339 skip and deferred line 0).
- NTSC, PAL, and Dendy regions and multiple CPU/PPU clock alignments.

References:
- https://www.nesdev.org/wiki/MMC3#IRQ_Specifics
- https://www.nesdev.org/wiki/PPU_rendering#Line-by-line_timing
- https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames"""
import os
import tempfile
import unittest

from harness import ratnes

BNE, BEQ, BPL, BCC, BCS = 0xD0, 0xF0, 0x10, 0x90, 0xB0


def nes2_mmc3(prg, chr_data, submapper=0):
    """Build a NES 2.0 mapper 4 image with the given submapper (0=Rev B, 3=MC-ACC, 4=Rev A)."""
    prg = bytes(prg)
    chr_data = bytes(chr_data)
    flags6 = (4 & 0x0F) << 4
    flags7 = (4 & 0xF0) | 0x08  # NES 2.0
    byte8 = (submapper & 0x0F) << 4
    header = bytes([
        0x4E, 0x45, 0x53, 0x1A,
        len(prg) // 16384,
        len(chr_data) // 8192,
        flags6,
        flags7,
        byte8,
        0, 0, 0, 0, 0, 0, 0,
    ])
    return header + prg + chr_data


def skip(branch, code):
    """Skip `code` when `branch` is taken."""
    assert len(code) <= 127
    return [branch, len(code)] + code


def again(branch, code):
    """Loop `code` while `branch` is taken."""
    assert len(code) <= 126
    return code + [branch, (0xFE - len(code)) & 0xFF]


def make_chr():
    """Distinct 8 KiB pattern data so every tile half and bank shows distinct pixels."""
    return bytes(((i * 73) ^ ((i >> 4) * 29) ^ ((i >> 9) * 17)) & 0xFF for i in range(8192))


def make_base_prg(start, helpers, main_loop, nmi, irq):
    """Assemble 32 KiB PRG with reset at $C000, helpers at $C100, main at $C200,
    IRQ at $C400, NMI at $C480, and bank table at $C500."""
    banks = bytes([0, 2, 4, 5, 6, 7, 0, 1])
    assert len(start) <= 0x100, f"start too large: {len(start)}"
    assert len(helpers) <= 0x100, f"helpers too large: {len(helpers)}"
    assert len(main_loop) <= 0x200, f"main too large: {len(main_loop)}"
    assert len(irq) <= 0x80, f"irq too large: {len(irq)}"
    assert len(nmi) <= 0x80, f"nmi too large: {len(nmi)}"
    prg = bytearray((i * 37 + (i >> 8) * 11) & 0xFF for i in range(32768))
    parts = {
        0x4000: start,
        0x4100: helpers,
        0x4200: main_loop,
        0x4400: irq,
        0x4480: nmi,
        0x4500: banks,
    }
    for off, data in parts.items():
        prg[off:off + len(data)] = data
    # Vectors at $FFFA-$FFFF (offset $7FFA in 32 KiB PRG): NMI=$C480, RESET=$C000, IRQ=$C400.
    prg[0x7FFA:0x8000] = bytes([0x80, 0xC4, 0x00, 0xC0, 0x00, 0xC4])
    return bytes(prg)


def common_init(nmi_on=False, ctrl_init=0x00):
    """Standard NES + MMC3 initialization: inhibits APU frame IRQ, fills nametable, palette,
    and three OAM templates at $0200 (all-odd tiles), $0300 (all-even tiles), $0400 (mixed)."""
    ctrl = ctrl_init | (0x80 if nmi_on else 0x00)
    return bytes(
        [0x78, 0xD8, 0xA2, 0xFF, 0x9A]                        # SEI; CLD; LDX #$FF; TXS
        + [0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20]    # PPU off
        + [0x8D, 0x00, 0xE0]                                  # disable MMC3 IRQ
        + [0xA9, 0x40, 0x8D, 0x17, 0x40]                      # disable APU frame IRQ
        + [0xA9, 0x0F, 0x8D, 0x15, 0x40]                      # enable APU channels (no DMC IRQ)
        + [0xA9, 0x5D, 0x85, 0x10, 0xA9, 0xC3, 0x85, 0x11]    # PRNG seed ($10-$11)
        + [0xA9, 0x00, 0x85, 0x12, 0x85, 0x13, 0x85, 0x14, 0x85, 0x15]  # counters
        # Program MMC3 CHR/PRG banks from $C500.
        + [0xA2, 0x07]
        + again(BPL, [0x8E, 0x00, 0x80, 0xBD, 0x00, 0xC5, 0x8D, 0x01, 0x80, 0xCA])
        # Wait 2 vblanks so PPU is warmed up.
        + again(BPL, [0x2C, 0x02, 0x20])
        + again(BPL, [0x2C, 0x02, 0x20])
        # Populate three OAM pages:
        #   $0200: all-odd tiles (bit 0 = 1), Y spread across lines 8..200
        #   $0300: all-even tiles (bit 0 = 0), Y spread across lines 8..200
        #   $0400: mixed odd/even tiles, 8 sprites per band so every 8x16 line mixes halves
        + [0xA2, 0x00]
        + again(BNE,
            [0x20, 0x00, 0xC1]                                # JSR prng ($C100)
            + [0x9D, 0x00, 0x04]                              # $0400,X = raw
            + [0x8A, 0x29, 0x03, 0xC9, 0x01]                  # byte 1 (tile)?
            + skip(BNE, [
                0xAD, 0x00, 0x00,                             # placeholder overwritten? no: use $10
            ])[:0]
            + [0xA5, 0x10, 0x9D, 0x00, 0x02, 0x9D, 0x00, 0x03]
            + [0x8A, 0x29, 0x03, 0xC9, 0x01]
            + skip(BNE, [
                0xBD, 0x00, 0x02, 0x09, 0x01, 0x9D, 0x00, 0x02,  # force odd in $0200
                0xBD, 0x00, 0x03, 0x29, 0xFE, 0x9D, 0x00, 0x03,  # force even in $0300
            ])
            + [0xE8])
        # Make first 16 sprites in $0200/$0300/$0400 cluster on lines 16..18 and 48..50 for dense hits.
        + [0xA2, 0x00]
        + again(BNE, [
            0x8A, 0x29, 0x20, 0x18, 0x69, 0x10,               # Y = 16 or 48
            0x9D, 0x00, 0x02, 0x9D, 0x00, 0x03, 0x9D, 0x00, 0x04,
            0xE8, 0xE8, 0xE8, 0xE8,                           # next sprite
            0xE0, 0x40,                                       # 16 sprites
        ])
        # Fill nametable $2000-$23FF and palette $3F00-$3F1F.
        + [0xA9, 0x20, 0x8D, 0x06, 0x20, 0xA2, 0x00, 0x8E, 0x06, 0x20]
        + again(BNE, [0x20, 0x00, 0xC1, 0x8D, 0x07, 0x20, 0x8D, 0x07, 0x20,
                      0x8D, 0x07, 0x20, 0x8D, 0x07, 0x20, 0xCA])
        + [0xA9, 0x3F, 0x8D, 0x06, 0x20, 0x8E, 0x06, 0x20, 0xA2, 0x20]
        + again(BNE, [0x20, 0x00, 0xC1, 0x29, 0x3F, 0x8D, 0x07, 0x20, 0xCA])
        # Initial OAM DMA from $0400 (mixed sprites), reset scroll, turn rendering on.
        + [0xA9, 0x04, 0x8D, 0x14, 0x40]
        + [0xA9, 0x00, 0x8D, 0x05, 0x20, 0x8D, 0x05, 0x20]
        + [0xA9, ctrl, 0x8D, 0x00, 0x20]
        + [0xA9, 0x1E, 0x8D, 0x01, 0x20]
        + [0x58, 0x4C, 0x00, 0xC2]                            # CLI; JMP $C200
    )


# $C100: 16-bit LFSR PRNG (returns byte in A).
# $C120: variable delay subroutine: waits (5 * A + 12) cycles (approx), fine delay in Y (0..3).
HELPERS = bytes(
    # $C100: prng
    [0xA0, 0x05,
     0x46, 0x11, 0x66, 0x10,
     0x90, 0x06,
     0xA5, 0x11, 0x49, 0xB4, 0x85, 0x11,
     0x88, 0xD0, 0xF1,
     0xA5, 0x10, 0x60]
    + [0xEA] * (0x20 - 20)
    # $C120: wait_x_lines-ish loop: X outer (inner 256*5), or wait_a_fine: waits A*5 + (Y&1)*2 + (Y&2)*3
    + [0xAA,                                  # TAX
       0xCA, 0xD0, 0xFD,                      # loop: DEX; BNE loop
       0x98, 0x4A, 0x90, 0x01, 0xEA,          # TYA; LSR; BCC +1; NOP (adds 0 or 1 cycle -> fine phase)
       0x4A, 0x90, 0x02, 0xEA, 0xEA,          # LSR; BCC +2; NOP; NOP (adds 0 or 3 cycles)
       0x60]
)


# $C400: IRQ handler that hashes interrupted PC & X into $10, increments IRQ count ($13),
# tweaks scroll/APU pulse register so pictures/sound/state all depend on exact IRQ timing,
# acknowledges ($E000), and re-enables ($E001) most of the time.
IRQ_HANDLER = bytes(
    [0x48, 0x8A, 0x48, 0x98, 0x48, 0xBA]      # PHA; TXA; PHA; TYA; PHA; TSX
    + [0xBD, 0x05, 0x01]                      # LDA $0105,X (return PC lo)
    + [0x5D, 0x02, 0x01, 0x45, 0x10]          # EOR saved X; EOR $10
    + skip(BNE, [0xA9, 0x5D]) + [0x85, 0x10]  # keep LFSR non-zero
    + [0xE6, 0x13]                            # INC $13 (IRQ counter)
    + [0x8D, 0x00, 0xE0]                      # ACK & disable MMC3 IRQ
    + [0xA5, 0x13, 0x0A, 0x0A, 0x8D, 0x05, 0x20]  # mid-screen scroll X change!
    + [0xA5, 0x10, 0x29, 0x0F, 0x09, 0x90, 0x8D, 0x00, 0x40]  # pulse 1 volume/duty
    + [0xA5, 0x13, 0x8D, 0x02, 0x40]          # pulse 1 period lo
    + [0xA9, 0x08, 0x8D, 0x03, 0x40]          # pulse 1 length
    + [0xA5, 0x10, 0x29, 0x07]
    + skip(BEQ, [0x8D, 0x01, 0xE0])           # re-enable 7/8 times
    + [0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40]    # PLA; TAY; PLA; TAX; PLA; RTI
)


def midline_sweep_rom(submapper, ctrl_mask=0x38, ctrl_fixed=0x00):
    """ROM 1: Sweeps mid-line rendering enable, $C000/$C001/$E001, $2000 pattern halves &
    8x16 sprites, and OAM page swaps (odd/even/mixed) across every dot of the line."""
    # Main loop:
    # - Picks a fine phase (1..7 cycles) from $14 so writes walk across every single dot 0..=340.
    # - Cycles $2000 across BG half, SPR half, and 8x8/8x16 sprites.
    # - Arms $C000 (latch 0..31), $C001 (reload), $E001 while rendering is ON.
    # - Switches rendering off briefly and back on at varying dots while IRQ is armed ahead.
    # - Spins in a multi-cycle loop long enough to span several scanlines (forcing multi-line
    #   mid-line lookahead in `mmc3_mid_far` and `mcacc_far`).
    main = bytes(
        [0xE6, 0x14]                                          # INC $14 (step counter)
        # Fine phase shift (0..3 cycles via $14) + medium delay (1..63 * 5 cycles) to hit every dot.
        + [0xA5, 0x14, 0x29, 0x03, 0xA8]                      # TAY = $14 & 3
        + [0xA5, 0x14, 0x29, 0x3F, 0x18, 0x69, 0x01]          # A = ($14 & 63) + 1
        + [0x20, 0x20, 0xC1]                                  # JSR delay
        # Occasionally swap OAM page ($0200 odd / $0300 even / $0400 mixed) while rendering is off.
        + [0xA5, 0x14, 0x29, 0x0F]
        + skip(BNE, [
            0xA9, 0x00, 0x8D, 0x01, 0x20,                     # rendering off
            0xA5, 0x14, 0x4A, 0x4A, 0x4A, 0x4A, 0x29, 0x03,   # 0..3
            0xC9, 0x03, 0xD0, 0x02, 0xA9, 0x02,               # clamp 3 -> 2
            0x18, 0x69, 0x02,                                 # page 2, 3, or 4
            0x8D, 0x14, 0x40,                                 # OAM DMA
            0xA9, 0x1E, 0x8D, 0x01, 0x20,                     # rendering back on mid-line!
        ])
        # Change $2000 pattern halves / sprite size mid-line.
        + [0x20, 0x00, 0xC1, 0x29, ctrl_mask, 0x09, ctrl_fixed, 0x8D, 0x00, 0x20]
        # Arm IRQ several lines ahead (latch in 0..31), with reload and enable while rendering is on.
        + [0x20, 0x00, 0xC1, 0x29, 0x1F, 0x8D, 0x00, 0xC0]    # $C000 = 0..31
        + [0xA5, 0x14, 0x29, 0x01]
        + skip(BNE, [0x8D, 0x01, 0xC0])                       # $C001 reload half the time
        + [0x8D, 0x00, 0xE0, 0x8D, 0x01, 0xE0]                # ack + enable
        # Half the time, briefly turn rendering off and back on right after arming IRQ.
        + [0xA5, 0x14, 0x29, 0x02]
        + skip(BNE, [
            0xA9, 0x00, 0x8D, 0x01, 0x20,                     # off
            0xEA, 0xEA,                                       # 4 cycles
            0xA9, 0x1E, 0x8D, 0x01, 0x20,                     # on mid-line!
        ])
        # Wait ~12..60 scanlines in plain RAM/ROM block code (lets fast path take multi-line blocks!).
        + [0x20, 0x00, 0xC1, 0x29, 0x03, 0x18, 0x69, 0x01, 0x85, 0x15]  # 1..4 outer loops
        + again(BNE,
            [0xA2, 0x60]
            + again(BNE, [0xE6, 0x12, 0xBD, 0x80, 0x03, 0xEA, 0xCA])
            + [0xC6, 0x15])
        + [0x4C, 0x00, 0xC2]
    )
    nmi = bytes([0xE6, 0x15, 0x40])
    prg = make_base_prg(common_init(nmi_on=False, ctrl_init=ctrl_fixed), HELPERS, main, nmi, IRQ_HANDLER)
    return nes2_mmc3(prg, make_chr(), submapper=submapper)


def oam_midline_rom(submapper):
    """ROM 2: Writes OAM via $2003/$2004 with rendering off immediately before switching
    rendering back on mid-line across every dot of the line (including dot > 320 with
    oam_addr != 0, dot > 320 with oam_addr == 0, and dot == 340), with 8x16 sprites."""
    # Main loop synchronized loosely with frame progress:
    # 1. Start with 8x16 sprites (mixed odd/even) and rendering ON across active scanlines.
    # 2. Walk delay by 1..119 cycles + fine 0..3 cycles so switch-off/on hits EVERY dot 0..=340!
    # 3. Turn rendering OFF, write $2003 (alternating non-zero and 0xFC -> wraps to 0 after 4 writes!)
    #    and write 4..8 bytes via $2004 (flipping sprite tile parity between even and odd),
    #    arm MMC3/MC-ACC IRQ for 1..15 lines ahead, then immediately turn rendering ON!
    # 4. Spin in block code for ~25 scanlines so `mmc3_mid_far` / `mcacc_far` runs from that exact dot!
    main = bytes(
        [0xE6, 0x14]                                          # INC $14
        # Sync to vblank start on even steps so we know where we are in the frame, then delay into
        # active lines 18..70 (where secondary OAM holds evaluated sprites!).
        + again(BPL, [0x2C, 0x02, 0x20])                      # wait vblank
        # Wait past vblank + ~20 scanlines (~2000 cycles NTSC, ~9000 PAL/Dendy? Use variable wait!)
        # Actually, don't wait vblank every time — just sweep freely across all lines & dots!
        + [0xA5, 0x14, 0x29, 0x03, 0xA8]                      # Y = 0..3 fine cycles
        + [0xA5, 0x14, 0x29, 0x7F, 0x18, 0x69, 0x01]          # A = 1..128
        + [0x20, 0x20, 0xC1]                                  # delay
        # Set $2000: always 8x16 ($20), cycling BG half ($00/$10) and sprite half ($00/$08).
        + [0xA5, 0x14, 0x29, 0x18, 0x09, 0x20, 0x8D, 0x00, 0x20]
        # Turn rendering OFF right in the middle of the scanline.
        + [0xA9, 0x00, 0x8D, 0x01, 0x20]
        # Pick $2003: half the time non-zero ending (e.g. $05 + 4 writes -> $09 != 0!),
        # half the time $FC + 4 writes -> wraps oam_addr to $00!
        + [0xA5, 0x14, 0x29, 0x04]
        + skip(BNE, [0xA9, 0x05, 0x8D, 0x03, 0x20])
        + [0xA5, 0x14, 0x29, 0x04]
        + skip(BEQ, [0xA9, 0xFC, 0x8D, 0x03, 0x20])
        # Write 4 bytes via $2004 (Y=20, tile toggling even/odd, attr=0, X=32).
        + [0xA9, 0x14, 0x8D, 0x04, 0x20]
        + [0xA5, 0x14, 0x29, 0x01, 0x09, 0x12, 0x8D, 0x04, 0x20]  # tile $12 or $13
        + [0xA9, 0x00, 0x8D, 0x04, 0x20]
        + [0xA9, 0x20, 0x8D, 0x04, 0x20]
        # Arm IRQ for 1..12 lines ahead.
        + [0xA5, 0x14, 0x29, 0x07, 0x18, 0x69, 0x01, 0x8D, 0x00, 0xC0]  # latch 1..8
        + [0x8D, 0x01, 0xC0, 0x8D, 0x00, 0xE0, 0x8D, 0x01, 0xE0]        # reload + ack + enable
        # Turn rendering ON right here! (Hits dots 0..=340 including > 320 and == 340!)
        + [0xA9, 0x1E, 0x8D, 0x01, 0x20]
        # Spin in block code for ~20 scanlines so fast path runs multi-line lookahead!
        + [0xA2, 0xFF]
        + again(BNE, [0xE6, 0x12, 0xEA, 0xEA, 0xCA])
        # Also do a second mid-line $2004 edit WITHOUT vblank sync to cover arbitrary lines & dots!
        + [0xA9, 0x00, 0x8D, 0x01, 0x20]
        + [0xA5, 0x14, 0x09, 0x01, 0x8D, 0x03, 0x20]          # non-zero $2003
        + [0xA9, 0x15, 0x8D, 0x04, 0x20]                      # 1 write -> oam_addr != 0
        + [0xA9, 0x03, 0x8D, 0x00, 0xC0, 0x8D, 0x01, 0xC0, 0x8D, 0x01, 0xE0]
        + [0xA9, 0x1E, 0x8D, 0x01, 0x20]                      # back on mid-line!
        + [0xA2, 0xC0]
        + again(BNE, [0xE6, 0x12, 0xEA, 0xCA])
        + [0x4C, 0x00, 0xC2]
    )
    nmi = bytes([0xE6, 0x15, 0x40])
    prg = make_base_prg(common_init(nmi_on=False, ctrl_init=0x20), HELPERS, main, nmi, IRQ_HANDLER)
    return nes2_mmc3(prg, make_chr(), submapper=submapper)


def prerender_rom(submapper, region):
    """ROM 3: Synchronizes to NMI and lands writes ($C000/$C001/$E001/$2000/$2001) right on
    the pre-render scanline across BOTH odd and even frames, sweeping dots 0..=340."""
    # Vblank duration from NMI to pre-render line:
    # - NTSC: 20 lines * 113.67 cycles = ~2273 cycles (pre-render is line 261, ~2273..2387 cycles after NMI)
    # - PAL:  70 lines * 106.56 cycles = ~7459 cycles (pre-render is line 311, ~7459..7566 cycles after NMI)
    # - Dendy: 51 lines * 113.67 cycles = ~5797 cycles (pre-render is line 311, ~5797..5910 cycles after NMI)
    # Note: NMI entry + prologue takes ~35 cycles; we delay right up to ~10 cycles before pre-render,
    # then add ($14 & 63) * 2 + fine(0..1) cycles so consecutive frames sweep EVERY dot of pre-render
    # in BOTH even and odd frames!
    if region == "ntsc":
        vbl_outer, vbl_inner = 2, 208    # ~2 * (208*5 + 8) = 2096 cycles (+ ~150 overhead -> right at pre-render!)
    elif region == "pal":
        vbl_outer, vbl_inner = 7, 208    # ~7 * (208*5 + 8) = 7336 cycles
    else:  # dendy
        vbl_outer, vbl_inner = 5, 226    # ~5 * (226*5 + 8) = 5690 cycles

    # NMI sets flag $16 = 1 and increments frame counter $14.
    nmi = bytes([0xE6, 0x14, 0xA9, 0x01, 0x85, 0x16, 0x40])

    # Main loop waits for NMI ($16 != 0), clears $16, does OAM DMA (cycling odd/even/mixed pages
    # so OAM has all 4 modes), waits until the start of the pre-render line, adds a frame-swept
    # offset covering all 341 dots of pre-render (and into line 0), writes $2000/$C000/$C001/$E001
    # (and on every 4th frame toggles rendering off/on on pre-render), then spins until next NMI!
    main = bytes(
        # Wait for NMI flag $16.
        [0xA5, 0x16, 0xF0, 0xFC]                              # wait_nmi: LDA $16; BEQ wait_nmi
        + [0xA9, 0x00, 0x85, 0x16]                            # clear $16
        # Set $2000 (keep NMI on = $80, cycle bits 3,4,5 across frames for all pattern halves & 8x16).
        + [0xA5, 0x14, 0x4A, 0x0A, 0x0A, 0x0A, 0x29, 0x38, 0x09, 0x80, 0x8D, 0x00, 0x20]
        # Reset scroll & ensure rendering ON during pre-render (so odd NTSC skips dot 339!).
        + [0xA9, 0x00, 0x8D, 0x05, 0x20, 0x8D, 0x05, 0x20]
        + [0xA9, 0x1E, 0x8D, 0x01, 0x20]
        # Wait through vblank to just before the pre-render scanline.
        + [0xA0, vbl_outer]
        + again(BNE, [0xA2, vbl_inner] + again(BNE, [0xCA]) + [0x88])
        # Frame-swept fine delay across pre-render dots (step ~1..3 cycles per frame, covering both
        # odd ($14 odd) and even ($14 even) frames at every position of the pre-render line!):
        # coarse = ($14 >> 1) & 31 (0..31 -> 0..155 cycles, spanning full 113-cycle pre-render + line 0!),
        # fine = ($14 >> 6) & 3 (0..3 cycles, shifts phase on later passes!).
        + [0xA5, 0x14, 0x4A, 0x4A, 0x4A, 0x4A, 0x4A, 0x4A, 0x29, 0x03, 0xA8]  # Y = ($14 >> 6) & 3
        + [0xA5, 0x14, 0x4A, 0x29, 0x1F, 0x18, 0x69, 0x01]    # A = (($14 >> 1) & 31) + 1
        + [0x20, 0x20, 0xC1]                                  # JSR delay
        # Right on the pre-render scanline! Arm IRQ for 0..31 lines ahead (incl. 0, 1, 2, 5, 10, 20).
        + [0xA5, 0x14, 0x29, 0x1F, 0x8D, 0x00, 0xC0]          # $C000 = latch
        + [0x8D, 0x01, 0xC0]                                  # $C001 = reload
        + [0x8D, 0x00, 0xE0, 0x8D, 0x01, 0xE0]                # ack + enable
        # Every 4th frame, briefly switch $2000 pattern half right on pre-render.
        + [0xA5, 0x14, 0x29, 0x03]
        + skip(BNE, [
            0xA5, 0x14, 0x0A, 0x29, 0x38, 0x09, 0x80, 0x8D, 0x00, 0x20,
        ])
        # Now wait in plain block code across the rest of pre-render, deferred/normal line 0, and
        # the whole visible picture until next NMI!
        + [0xA2, 0x00]
        + again(BNE, [0xE6, 0x12, 0xEA, 0xCA])                # ~10 scanlines of block code
        + [0x4C, 0x00, 0xC2]
    )
    prg = make_base_prg(common_init(nmi_on=True, ctrl_init=0x00), HELPERS, main, nmi, IRQ_HANDLER)
    return nes2_mmc3(prg, make_chr(), submapper=submapper)


class FarLooksTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def path(self, name):
        return os.path.join(self.folder, name)

    def run_one(self, rom_path, name, *options):
        wav = self.path(name + ".wav")
        state = self.path(name + ".state")
        res = ratnes(
            "run", rom_path, "--hash-every", "1",
            "--wav", wav, "--save-state", state, *options,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(wav, "rb") as f:
            audio = f.read()
        with open(state, "rb") as f:
            snap = f.read()
        return res.stdout, audio, snap

    def check_both(self, rom_bytes, frames, *options, min_unique=None):
        rom_path = self.path("test.nes")
        with open(rom_path, "wb") as f:
            f.write(rom_bytes)
        opts = ("--frames", str(frames), *options)
        blocks = self.run_one(rom_path, "blocks", *opts)
        cycles = self.run_one(rom_path, "cycles", "--coverage", self.path("cov.txt"), *opts)
        self.assertEqual(blocks[2], cycles[2], "console state mismatch")
        self.assertEqual(blocks[1], cycles[1], "sound mismatch")
        self.assertEqual(blocks[0], cycles[0], "picture hash mismatch")
        hashes = {tok for tok in blocks[0].split() if tok.startswith(b"sha256=")}
        want = min_unique if min_unique is not None else max(4, frames // 4)
        self.assertGreaterEqual(len(hashes), want, f"too few distinct frames: {len(hashes)}")

    def test_midline_sweep_boards_and_regions(self):
        """Mid-line IRQ arming, $2000 half/size changes, and rendering toggles across every dot
        on MMC3 Rev B, MMC3 Rev A, and Acclaim MC-ACC in NTSC, PAL, and Dendy."""
        for sub, label in ((0, "mmc3-revB"), (4, "mmc3-revA"), (3, "mc-acc")):
            rom = midline_sweep_rom(sub)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(board=label, region=region):
                    self.check_both(rom, 70, "--region", region)

    def test_midline_fixed_modes(self):
        """Each fixed $2000 combination (same half, BG high/SPR low, BG low/SPR high, 8x16) on
        both MMC3 Rev B and MC-ACC."""
        for sub, label in ((0, "mmc3-revB"), (3, "mc-acc")):
            for fixed in (0x00, 0x08, 0x10, 0x18, 0x20, 0x30):
                with self.subTest(board=label, ctrl=f"${fixed:02X}"):
                    rom = midline_sweep_rom(sub, ctrl_mask=0x00, ctrl_fixed=fixed)
                    self.check_both(rom, 50)

    def test_oam_writes_before_midline_on(self):
        """$2003/$2004 OAM writes with rendering off just before mid-line switch-on across dots
        0..=340 (covering oam_addr != 0 at dots > 320 and dot == 340) on Rev B, Rev A, MC-ACC."""
        for sub, label in ((0, "mmc3-revB"), (4, "mmc3-revA"), (3, "mc-acc")):
            rom = oam_midline_rom(sub)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(board=label, region=region):
                    self.check_both(rom, 65, "--region", region)

    def test_prerender_odd_and_even_frames(self):
        """Pre-render line mid-line lookahead across odd and even frames (including odd NTSC
        dot-339 skip and deferred line 0) on Rev B, Rev A, and MC-ACC in NTSC, PAL, Dendy."""
        for region in ("ntsc", "pal", "dendy"):
            for sub, label in ((0, "mmc3-revB"), (4, "mmc3-revA"), (3, "mc-acc")):
                with self.subTest(board=label, region=region):
                    rom = prerender_rom(sub, region)
                    self.check_both(rom, 80, "--region", region)

    def test_prerender_clock_alignments(self):
        """NTSC CPU/PPU alignments (0, 1, 2) across odd and even pre-render frames for both
        MMC3 Rev B and Acclaim MC-ACC."""
        for sub, label in ((0, "mmc3-revB"), (3, "mc-acc")):
            rom = prerender_rom(sub, "ntsc")
            for align in (0, 1, 2):
                with self.subTest(board=label, alignment=align):
                    lines = [
                        "rnm 1", "region ntsc", "power-on.ram fill:00",
                        f"power-on.alignment {align}",
                        "port0 none", "port1 none", "port2 none",
                    ] + ["f . - -"] * 80
                    movie = self.path(f"pre_{sub}_{align}.rnm")
                    with open(movie, "w") as f:
                        f.write("\n".join(lines) + "\n")
                    self.check_both(rom, 80, "--movie", movie)


if __name__ == "__main__":
    unittest.main()
