"""Blocks vs single-cycle (`--coverage`) comparison tests for RAMBO-1 apart
writes (`crates/cart/src/apart.rt`, `crates/cart/specs/ApartChips.antt`).

Each test builds a small synthetic RAMBO-1 (iNES mapper 64) or mapper 158
image (NES 2.0) and compares block execution against single-cycle execution
(`--coverage`) on every frame's video hash, WAV audio, and final console state:
1. All RAMBO-1 apart writes (and adjacent non-apart writes) swept across many
   dots of the visible picture AND of vblank/pre-render blank on both mapper 64
   and mapper 158:
   - writes below `$8000` (`$6000`, `$7FFF`),
   - `$8000` keeping bits 5 and 7 (CHR mode K and half swap C) with every
     register index and PRG mode bit 6 toggled, plus occasional K/C flips,
   - `$8001` for PRG banks `6, 7, 15`, unused registers `10..14`, and CHR
     registers `0..5, 8, 9` with the same value (including bit 7 set/clear for
     mapper 158 CIRAM A10) plus occasional changed CHR values,
   - `$A000` with the same mirroring bit 0 (and occasional flip) and `$A001`,
   - `$C000` with the same latch value (across latches `0, 1, 7, 255`),
   - `$C001` selecting both PPU-A12 and CPU-cycle clock modes,
   - `$E000` IRQ disable/ack (while off, counting, and after firing),
   - `$E001` while IRQ is already enabled (and when enabling from off).
2. Dedicated clock-mode and latch matrix covering both PPU-A12 (`$C001 = $00`)
   and CPU-cycle (`$C001 = $01`) modes, all four latches `0, 1, 7, 255`, and
   IRQ on/off/ack transitions in both picture and blank on mappers 64 and 158.
3. Executing directly from PRG banks switched immediately before via `$8000`
   (including PRG layout bit 6 swap between `$8000` and `$C000`) and `$8001`
   (regs `6, 7, 15`) with no PPU sync in between, on both mapper 64 and 158.
4. Regional timing coverage across NTSC, PAL, and Dendy on both mappers 64
   and 158.

References:
- https://www.nesdev.org/wiki/RAMBO-1
- https://www.nesdev.org/wiki/INES_Mapper_158
"""

import os
import random
import tempfile
import unittest

from harness import ratnes
from test_apart_more import Asm, distinct_chr, emit_mix_a, emit_ppu_init, ines2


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


# Initial CHR bank table (R0..R5, R8, R9): uses both bit-7 clear and bit-7 set
# values so mapper 158 maps nametables to both CIRAM halves.
INIT_CHR_REGS = (
    (0, 0x00),
    (1, 0x82),
    (2, 0x04),
    (3, 0x85),
    (4, 0x06),
    (5, 0x87),
    (8, 0x01),
    (9, 0x83),
)


def emit_rambo_init(a, sel_kc=0x00, mir=0x00):
    """Initialise RAMBO-1 registers and disable/ack any power-on IRQ."""
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0xE0)  # STA $E000: disable & ack IRQ
    a.emit(0xA9, mir & 0x01, 0x8D, 0x00, 0xA0)  # STA $A000: mirroring
    for reg, val in ((6, 0), (7, 1), (15, 2)) + INIT_CHR_REGS:
        a.emit(0xA9, sel_kc | reg, 0x8D, 0x00, 0x80)
        a.emit(0xA9, val, 0x8D, 0x01, 0x80)


def emit_delay_x_plus_jitter(a, lbl_prefix, zp_counter=0x00, mask=0x1F):
    """Delay by ((zp_counter & mask) + 1) * 5 + fine jitter cycles to sweep dots."""
    a.emit(0xA5, zp_counter, 0x29, mask, 0x18, 0x69, 0x01, 0xAA)
    a.label(f"{lbl_prefix}_sw")
    a.emit(0xCA)
    a.branch(0xD0, f"{lbl_prefix}_sw")
    a.emit(0xA5, zp_counter, 0x29, 0x01)
    a.branch(0xF0, f"{lbl_prefix}_j1")
    a.emit(0xEA)  # +2 cycles
    a.label(f"{lbl_prefix}_j1")
    a.emit(0xA5, zp_counter, 0x29, 0x02)
    a.branch(0xF0, f"{lbl_prefix}_j2")
    a.emit(0x24, 0x00)  # +3 cycles
    a.label(f"{lbl_prefix}_j2")


def emit_apart_burst(a, lbl_prefix, zp_kc=0x14, zp_mir=0x15, zp_latch=0x16, zp_irq_on=0x17):
    """Emit a burst of all RAMBO-1 apart writes using the current shadowed
    CHR mode bits (`zp_kc`), mirroring (`zp_mir`), latch (`zp_latch`), and
    IRQ-enable flag (`zp_irq_on`)."""
    # 1. Writes below $8000 (apart no-ops) and $A001/$BFFF (apart no-ops).
    a.emit(0xA5, 0x10, 0x8D, 0x00, 0x60, 0x8D, 0xFF, 0x7F)
    a.emit(0x8D, 0x01, 0xA0, 0x8D, 0xFF, 0xBF)

    # 2. $8000 keeping bits 5 & 7, changing index & toggling PRG mode bit 6,
    #    plus $8001 for PRG banks 6, 7, 15 and unused indices 10..14.
    a.emit(0xA5, zp_kc, 0x09, 0x06, 0x8D, 0x00, 0x80)           # sel = kc | 6 (P=0)
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x8D, 0x01, 0x80)            # R6 = frame & 7
    a.emit(0xA5, zp_kc, 0x09, 0x47, 0x8D, 0x00, 0x80)           # sel = kc | $40 | 7 (P=1)
    a.emit(0xA5, 0x10, 0x29, 0x07, 0x09, 0x08, 0x8D, 0x01, 0x80)  # R7 = 8..15 (except 15? &7|8 -> 8..15)
    a.emit(0xA5, zp_kc, 0x09, 0x0F, 0x8D, 0x00, 0x80)           # sel = kc | 15 (P=0)
    a.emit(0xA5, 0x00, 0x18, 0x69, 0x03, 0x29, 0x0E, 0x8D, 0x01, 0x80)  # R15 = 0..14
    # Unused indices 10..14 (must not disturb filter reg 10 or prescaler reg 11!)
    for unused in (10, 11, 12, 13, 14):
        a.emit(0xA5, zp_kc, 0x09, unused | ((unused & 1) << 6), 0x8D, 0x00, 0x80)
        a.emit(0xA5, 0x10, 0x49, unused * 17, 0x8D, 0x01, 0x80)

    # 3. $8001 for CHR banks 0..5, 8, 9 with their exact CURRENT value (apart!).
    #    Shadow table lives in ZP $30..$39 (indexed by register number).
    for reg in (0, 1, 2, 3, 4, 5, 8, 9):
        a.emit(0xA5, zp_kc, 0x09, reg, 0x8D, 0x00, 0x80)
        a.emit(0xA5, 0x30 + reg, 0x8D, 0x01, 0x80)

    # 4. $A000 with the SAME bit 0 (apart!) and $C000 with the SAME latch (apart!).
    a.emit(0xA5, zp_mir, 0x8D, 0x00, 0xA0)
    a.emit(0xA5, zp_latch, 0x8D, 0x00, 0xC0)

    # 5. If IRQ is currently enabled (`zp_irq_on != 0`), write $E001 again (apart!).
    a.emit(0xA5, zp_irq_on)
    a.branch(0xF0, f"{lbl_prefix}_no_e001")
    a.emit(0x8D, 0x01, 0xE0)  # $E001 while already enabled!
    a.label(f"{lbl_prefix}_no_e001")

    # 6. Read from switched PRG windows ($8000, $A000, $C000) and mix into $10.
    a.emit(0xAD, 0x10, 0x80)
    emit_mix_a(a)
    a.emit(0xAD, 0x20, 0xA0)
    emit_mix_a(a)
    a.emit(0xAD, 0x30, 0xC0)
    emit_mix_a(a)


def build_writes_picture_and_blank_rom(mapper):
    """Comprehensive RAMBO-1 (mapper 64 or 158) ROM exercising all apart writes
    and adjacent non-apart transitions in both visible picture and vblank,
    both clock modes (PPU-A12 and CPU-cycle), all four latches (0, 1, 7, 255),
    and IRQ on/off/ack."""
    a = Asm(origin=0xE000)
    emit_rambo_init(a, sel_kc=0x00, mir=0x00)
    emit_ppu_init(a, ctrl=0x88)

    # ZP layout:
    #   $00: frame counter (incremented in NMI)
    #   $01: last handled frame
    #   $02: IRQ count
    #   $10: running hash (drives APU pulse 1 and scroll)
    #   $14: current CHR mode/swap bits (K=bit5, C=bit7)
    #   $15: current $A000 mirroring bit 0
    #   $16: current $C000 IRQ latch
    #   $17: current IRQ enabled flag (0 or 1)
    #   $30..$39: current CHR bank shadow for R0..R5, R8, R9
    a.emit(0xA9, 0x00, 0x85, 0x14, 0x85, 0x15, 0x85, 0x16, 0x85, 0x17)
    for reg, val in INIT_CHR_REGS:
        a.emit(0xA9, val, 0x85, 0x30 + reg)
    # Re-apply RAMBO-1 init after emit_ppu_init (which cleared ZP $00..$18)
    emit_rambo_init(a, sel_kc=0x00, mir=0x00)

    # Add 8 sprites across lines 56..180 so A12 rises actively on visible lines
    for idx in range(1, 9):
        base = 0x0200 + idx * 4
        for off, val in enumerate((48 + idx * 14, (idx * 3 + 1) & 0x3F, idx & 3, 24 + idx * 24)):
            a.emit(0xA9, val, 0x8D, (base + off) & 0xFF, base >> 8)

    a.label("frame")
    # Wait for NMI (NMI runs apart writes during vblank at swept dots!)
    a.label("wait_nmi")
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, "wait_nmi")
    a.emit(0x85, 0x01)

    # Update APU pulse 1 from hash $10 + IRQ count $02 so audio reflects every event
    a.emit(0xA5, 0x10, 0x45, 0x02, 0x09, 0x20, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)

    # Wait for sprite 0 clear then hit -> places us cleanly inside the visible picture
    a.label("s0_clr")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x70, "s0_clr")
    a.label("s0_hit")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x50, "s0_hit")

    # Sweep visible picture dots
    emit_delay_x_plus_jitter(a, "vis", zp_counter=0x00, mask=0x1F)

    # Choose clock mode (frame & 1: 0=A12, 1=CPU cycles) and latch from {0, 1, 7, 255} via (frame >> 1) & 3
    a.emit(0xA5, 0x00, 0x4A, 0x29, 0x03, 0xAA)
    a.emit(0xBD, 0x00, 0x00)  # patched below? No, use a tiny inline lookup!
    # Replace the dummy LDA above cleanly: let's pop those 3 bytes and branch on X.
    del a.buf[-3:]
    a.emit(0xE0, 0x00)
    a.branch(0xF0, "l_0")
    a.emit(0xE0, 0x01)
    a.branch(0xF0, "l_1")
    a.emit(0xE0, 0x02)
    a.branch(0xF0, "l_7")
    a.emit(0xA9, 0xFF)
    a.jmp("l_store")
    a.label("l_0")
    a.emit(0xA9, 0x00)
    a.jmp("l_store")
    a.label("l_1")
    a.emit(0xA9, 0x01)
    a.jmp("l_store")
    a.label("l_7")
    a.emit(0xA9, 0x07)
    a.label("l_store")
    a.emit(0x85, 0x16, 0x8D, 0x00, 0xC0)  # STA $C000 (latch)
    a.emit(0xA5, 0x00, 0x29, 0x01, 0x8D, 0x01, 0xC0)  # STA $C001 (mode 0=A12 / 1=CPU)

    # Enable IRQ on 3 of every 4 frames ((frame & 3) != 0); leave OFF on (frame & 3) == 0
    a.emit(0xA5, 0x00, 0x29, 0x03)
    a.branch(0xF0, "leave_irq_off")
    a.emit(0xA9, 0x01, 0x85, 0x17, 0x8D, 0x01, 0xE0)  # enable IRQ
    a.jmp("irq_setup_done")
    a.label("leave_irq_off")
    a.emit(0xA9, 0x00, 0x85, 0x17, 0x8D, 0x00, 0xE0)  # disable/ack IRQ
    a.label("irq_setup_done")

    # Run 4 apart bursts across subsequent visible scanlines (with $E001 repeated while on,
    # $C000 with same latch, $8000/$8001 PRG/unused/same-CHR, $A000 same, $A001, <$8000).
    a.emit(0xA0, 0x04)
    a.label("vis_burst")
    a.emit(0x98, 0x48)  # TYA; PHA (preserve Y across bursts)
    a.jsr("apart_burst_sub")
    a.emit(0x68, 0xA8, 0x88)  # PLA; TAY; DEY
    a.branch(0xD0, "vis_burst")

    # On half of frames ((frame & 2) != 0), shut IRQ off mid-picture via $E000 (apart!).
    a.emit(0xA5, 0x00, 0x29, 0x02)
    a.branch(0xF0, "keep_irq_on")
    a.emit(0xA9, 0x00, 0x85, 0x17, 0x8D, 0x00, 0xE0)  # $E000 shut (apart!)
    # Follow immediately with another apart burst while IRQ is shut!
    a.jsr("apart_burst_sub")
    a.label("keep_irq_on")

    # Every 4th frame, exercise non-apart boundary transitions: flip K/C bits in $8000,
    # change a CHR bank (including bit 7 for mapper 158 nametables), and flip $A000 mirroring.
    a.emit(0xA5, 0x00, 0x29, 0x03)
    a.branch(0xD0, "skip_non_apart")
    a.emit(0xA5, 0x14, 0x49, 0xA0, 0x85, 0x14)  # toggle K (bit 5) and C (bit 7)
    a.emit(0x09, 0x02, 0x8D, 0x00, 0x80)        # write $8000 with changed K/C (non-apart)
    a.emit(0xA5, 0x32, 0x49, 0x81, 0x85, 0x32, 0x8D, 0x01, 0x80)  # change R2 (flips bit 7 too!)
    a.emit(0xA5, 0x15, 0x49, 0x01, 0x85, 0x15, 0x8D, 0x00, 0xA0)  # flip $A000 (non-apart)
    a.label("skip_non_apart")

    a.jmp("frame")

    a.label("apart_burst_sub")
    emit_apart_burst(a, "ab")
    a.emit(0x60)  # RTS

    # NMI handler: runs inside vblank! Performs OAM DMA, scroll setup, then sweeps
    # vblank dots and fires an apart burst (including $E000 and $E001 when enabled)
    # right inside vblank!
    a.label("nmi")
    a.emit(0x48, 0x8A, 0x48, 0x98, 0x48)  # PHA; TXA; PHA; TYA; PHA
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40)  # OAM DMA
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA5, 0x00, 0x0A, 0x0A, 0x8D, 0x05, 0x20)  # scroll X
    a.emit(0xA9, 0x00, 0x8D, 0x05, 0x20)              # scroll Y
    a.emit(0xA9, 0x88, 0x8D, 0x00, 0x20)
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)
    # Sweep dots inside vblank (1..16 * 5 + jitter = ~15..250 dots)
    emit_delay_x_plus_jitter(a, "vbl", zp_counter=0x00, mask=0x0F)
    a.jsr("apart_burst_sub")
    # Also test $E000 inside vblank on every 4th frame!
    a.emit(0xA5, 0x00, 0x29, 0x03, 0xC9, 0x02)
    a.branch(0xD0, "nmi_keep_irq")
    a.emit(0xA9, 0x00, 0x85, 0x17, 0x8D, 0x00, 0xE0)
    a.label("nmi_keep_irq")
    a.emit(0xE6, 0x00)
    a.emit(0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40)

    # IRQ handler: acknowledge via $E000 (apart!), record IRQ in $02 and hash $10,
    # and optionally re-enable on odd IRQ counts to test back-to-back IRQs.
    a.label("irq")
    a.emit(0x48)
    a.emit(0x8D, 0x00, 0xE0)  # $E000 ack & disable (apart!)
    a.emit(0xA9, 0x00, 0x85, 0x17)
    a.emit(0xE6, 0x02)
    a.emit(0xA5, 0x02)
    emit_mix_a(a)
    a.emit(0x68, 0x40)

    last_bank = a.build(size=8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(6400 + mapper)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))
    prg[-8192:] = last_bank
    return ines2(bytes(prg), distinct_chr(64 * 1024, seed=6401 + mapper), mapper=mapper, flags6=1, prg_ram_shift=0)


def build_clock_modes_and_latches_rom(mapper):
    """Focused stress test for RAMBO-1 IRQ clock modes (A12 vs CPU cycles),
    latches {0, 1, 7, 255}, and repeated $C000 (same latch), $E001 (while
    already enabled), and $E000 (ack/disable) right around expiry boundaries,
    in both blank and visible picture."""
    a = Asm(origin=0xE000)
    emit_rambo_init(a, sel_kc=0x20, mir=0x01)
    emit_ppu_init(a, ctrl=0x88)
    emit_rambo_init(a, sel_kc=0x20, mir=0x01)
    for reg, val in INIT_CHR_REGS:
        a.emit(0xA9, val, 0x85, 0x30 + reg)
    a.emit(0xA9, 0x20, 0x85, 0x14, 0xA9, 0x01, 0x85, 0x15)

    # Sprites across visible scanlines so A12 rises cleanly every scanline
    for idx in range(1, 9):
        base = 0x0200 + idx * 4
        for off, val in enumerate((32 + idx * 20, idx + 1, idx & 3, 40 + idx * 22)):
            a.emit(0xA9, val, 0x8D, (base + off) & 0xFF, base >> 8)

    # Schedule of 16 scenarios: (mode_bit, latch, enable_irq, shut_mid)
    # Covers ALL 4 latches {0, 1, 7, 255} x BOTH modes {0, 1} x IRQ on/off/shut!
    scenarios = [
        (0, 0, 1, 0),
        (0, 1, 1, 0),
        (0, 7, 1, 0),
        (0, 255, 1, 0),
        (1, 0, 1, 0),
        (1, 1, 1, 0),
        (1, 7, 1, 0),
        (1, 255, 1, 0),
        (0, 0, 0, 0),
        (0, 7, 1, 1),
        (1, 1, 0, 0),
        (1, 7, 1, 1),
        (0, 1, 1, 1),
        (0, 255, 0, 0),
        (1, 0, 1, 1),
        (1, 255, 1, 1),
    ]
    # Place the 4-byte-per-scenario table at fixed offset $F800 inside last bank
    # (we'll patch it into the built 8 KiB bank below).
    tbl_mode = 0xF800
    tbl_latch = 0xF810
    tbl_en = 0xF820
    tbl_shut = 0xF830

    a.label("frame")
    a.label("wait_nmi")
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, "wait_nmi")
    a.emit(0x85, 0x01)

    a.emit(0xA5, 0x10, 0x45, 0x02, 0x09, 0x20, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)

    # Select scenario = frame & 15
    a.emit(0xA5, 0x00, 0x29, 0x0F, 0xAA)
    a.emit(0xBD, tbl_latch & 0xFF, tbl_latch >> 8, 0x85, 0x16)
    a.emit(0xBD, tbl_mode & 0xFF, tbl_mode >> 8, 0x85, 0x18)
    a.emit(0xBD, tbl_en & 0xFF, tbl_en >> 8, 0x85, 0x17)
    a.emit(0xBD, tbl_shut & 0xFF, tbl_shut >> 8, 0x85, 0x19)

    # Wait for sprite 0 hit, sweep dots into picture
    a.label("s0c")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x70, "s0c")
    a.label("s0h")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x50, "s0h")
    emit_delay_x_plus_jitter(a, "cm", zp_counter=0x00, mask=0x0F)

    # Program latch ($C000) and mode/reload ($C001), then enable ($E001) or disable ($E000)
    a.emit(0xA5, 0x16, 0x8D, 0x00, 0xC0)
    a.emit(0xA5, 0x18, 0x8D, 0x01, 0xC0)
    a.emit(0xA5, 0x17)
    a.branch(0xF0, "cm_off")
    a.emit(0x8D, 0x01, 0xE0)
    a.jmp("cm_go")
    a.label("cm_off")
    a.emit(0x8D, 0x00, 0xE0)
    a.label("cm_go")

    # Tight loop of 12 rounds hammering $C000 (same latch), $E001 (if enabled),
    # $8000/$8001 PRG/unused/same-CHR, and $A000 (same), while the counter ticks!
    a.emit(0xA0, 0x0C)
    a.label("cm_loop")
    a.emit(0xA5, 0x16, 0x8D, 0x00, 0xC0)  # same latch (apart!)
    a.emit(0xA5, 0x17)
    a.branch(0xF0, "cm_skip_e001")
    a.emit(0x8D, 0x01, 0xE0)              # $E001 while enabled (apart!)
    a.label("cm_skip_e001")
    # PRG bank switch & unused reg 10/11 write (must not disturb filter/prescaler!)
    a.emit(0xA9, 0x26, 0x8D, 0x00, 0x80)
    a.emit(0x98, 0x29, 0x07, 0x8D, 0x01, 0x80)
    a.emit(0xA9, 0x2A, 0x8D, 0x00, 0x80, 0x8D, 0x01, 0x80)  # reg 10 unused
    a.emit(0xA9, 0x2B, 0x8D, 0x00, 0x80, 0x8D, 0x01, 0x80)  # reg 11 unused
    a.emit(0xA5, 0x15, 0x8D, 0x00, 0xA0)  # same mirroring (apart!)
    a.emit(0xAD, 0x00, 0x80)
    emit_mix_a(a)
    # Halfway through (Y == 6), optionally shut IRQ via $E000!
    a.emit(0xC0, 0x06)
    a.branch(0xD0, "cm_no_shut")
    a.emit(0xA5, 0x19)
    a.branch(0xF0, "cm_no_shut")
    a.emit(0xA9, 0x00, 0x85, 0x17, 0x8D, 0x00, 0xE0)  # $E000 shut (apart!)
    a.label("cm_no_shut")
    a.emit(0x88)
    a.branch(0xD0, "cm_loop")

    a.jmp("frame")

    # NMI also runs $C000 (same latch), $E001 (if enabled), and $8000/$8001 during vblank!
    a.label("nmi")
    a.emit(0x48, 0x8A, 0x48, 0x98, 0x48)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA5, 0x00, 0x0A, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)
    a.emit(0xA9, 0x88, 0x8D, 0x00, 0x20, 0xA9, 0x1E, 0x8D, 0x01, 0x20)
    # In vblank: hammer same latch, $E001 if enabled, and PRG bank writes
    a.emit(0xA5, 0x16, 0x8D, 0x00, 0xC0)
    a.emit(0xA5, 0x17)
    a.branch(0xF0, "nmi_skip_e001")
    a.emit(0x8D, 0x01, 0xE0)
    a.label("nmi_skip_e001")
    a.emit(0xA9, 0x27, 0x8D, 0x00, 0x80, 0xA5, 0x00, 0x29, 0x07, 0x8D, 0x01, 0x80)
    a.emit(0xE6, 0x00)
    a.emit(0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40)

    a.label("irq")
    a.emit(0x48)
    a.emit(0x8D, 0x00, 0xE0)  # ack & disable
    a.emit(0xA9, 0x00, 0x85, 0x17)
    a.emit(0xE6, 0x02)
    a.emit(0xA5, 0x02)
    emit_mix_a(a)
    a.emit(0x68, 0x40)

    last_bank = bytearray(a.build(size=8192, nmi_label="nmi", irq_label="irq"))
    assert len(a.buf) < 0x1800, f"code collided with $F800 table: {len(a.buf)}"
    for i, (m, l, e, s) in enumerate(scenarios):
        last_bank[0x1800 + i] = m
        last_bank[0x1810 + i] = l
        last_bank[0x1820 + i] = e
        last_bank[0x1830 + i] = s

    rng = random.Random(6450 + mapper)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))
    prg[-8192:] = bytes(last_bank)
    return ines2(bytes(prg), distinct_chr(64 * 1024, seed=6451 + mapper), mapper=mapper, flags6=1, prg_ram_shift=0)


def build_exec_switched_bank_rom(mapper):
    """Tests executing 6502 code directly from a PRG bank switched a moment
    before via `$8000` (including toggling PRG mode bit 6 to swap `$8000` and
    `$C000`) and `$8001` (registers 6, 7, 15), with zero PPU sync in between,
    while rendering is on and RAMBO-1 IRQs run in both clock modes."""
    a = Asm(origin=0xE000)
    emit_rambo_init(a, sel_kc=0x80, mir=0x00)
    emit_ppu_init(a, ctrl=0x88)
    emit_rambo_init(a, sel_kc=0x80, mir=0x00)
    a.emit(0xA9, 0x80, 0x85, 0x14, 0xA9, 0x00, 0x85, 0x15, 0xA9, 0x07, 0x85, 0x16, 0xA9, 0x00, 0x85, 0x17)

    a.label("frame")
    a.label("wait_nmi")
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, "wait_nmi")
    a.emit(0x85, 0x01)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA5, 0x10, 0x45, 0x02, 0x09, 0x20, 0x8D, 0x02, 0x40, 0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA5, 0x00, 0x0A, 0x0A, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)
    a.emit(0xA9, 0x88, 0x8D, 0x00, 0x20, 0xA9, 0x1E, 0x8D, 0x01, 0x20)

    # Wait for sprite 0 hit + dot sweep
    a.label("s0c")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x70, "s0c")
    a.label("s0h")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x50, "s0h")
    emit_delay_x_plus_jitter(a, "ex", zp_counter=0x00, mask=0x1F)

    # Arm IRQ alternating A12 vs CPU-cycle mode and latches 7 / 255 / 1 / 0
    a.emit(0xA5, 0x00, 0x29, 0x01)
    a.branch(0xF0, "ex_a12")
    a.emit(0xA9, 0x07, 0x85, 0x16, 0x8D, 0x00, 0xC0)
    a.emit(0xA9, 0x01, 0x8D, 0x01, 0xC0)
    a.jmp("ex_en")
    a.label("ex_a12")
    a.emit(0xA9, 0x01, 0x85, 0x16, 0x8D, 0x00, 0xC0)
    a.emit(0xA9, 0x00, 0x8D, 0x01, 0xC0)
    a.label("ex_en")
    a.emit(0xA9, 0x01, 0x85, 0x17, 0x8D, 0x01, 0xE0)

    # Call through banks 0..7 in $8000, $A000, and $C000 right after switching them!
    a.emit(0xA2, 0x00)
    a.label("bank_loop")
    # 1. Switch R6 ($8000, P=0) to bank X and IMMEDIATELY JSR $8000!
    a.emit(0xA9, 0x86, 0x8D, 0x00, 0x80)  # sel = $80 | 6 (P=0, C=1)
    a.emit(0x8E, 0x01, 0x80)              # R6 = X
    a.emit(0x20, 0x00, 0x80)              # JSR $8000 (immediately into switched bank!)

    # 2. Switch R7 ($A000) to bank (X + 4) & 7 and IMMEDIATELY JSR $A000!
    a.emit(0xA9, 0x87, 0x8D, 0x00, 0x80)  # sel = $80 | 7 (P=0)
    a.emit(0x8A, 0x18, 0x69, 0x04, 0x29, 0x07, 0x8D, 0x01, 0x80)  # R7 = (X+4)&7
    a.emit(0x20, 0x00, 0xA0)              # JSR $A000 (immediately into switched bank!)

    # 3. Switch R15 ($C000, P=0) to bank (X + 8) & 14 and IMMEDIATELY JSR $C000!
    #    The subroutine in $C000 switches R7 ($A000) and immediately calls $A020!
    a.emit(0xA9, 0x8F, 0x8D, 0x00, 0x80)  # sel = $80 | 15 (P=0)
    a.emit(0x8A, 0x18, 0x69, 0x08, 0x29, 0x0E, 0x8D, 0x01, 0x80)
    a.emit(0x20, 0x00, 0xC0)              # JSR $C000 (switches R7 inside and calls $A020!)

    # 4. Also test P=1 -> immediately calling $C040 (now R6!) then restoring P=0!
    a.emit(0xA9, 0xC6, 0x8D, 0x00, 0x80)  # sel = $80 | $40 | 6 (P=1 -> R6 is at $C000!)
    a.emit(0x20, 0x40, 0xC0)              # JSR $C040 (entry point in R6 mapped at $C000!)
    a.emit(0xA9, 0x86, 0x8D, 0x00, 0x80)  # restore P=0

    a.emit(0xE8, 0xE0, 0x08)
    a.branch(0xD0, "bank_loop")

    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)

    a.label("irq")
    a.emit(0x48)
    a.emit(0x8D, 0x00, 0xE0)
    a.emit(0xA9, 0x00, 0x85, 0x17)
    a.emit(0xE6, 0x02)
    a.emit(0xA5, 0x02)
    emit_mix_a(a)
    a.emit(0x68, 0x40)

    last_bank = a.build(size=8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(6490 + mapper)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))

    # Populate executable routines in every switchable 8 KiB bank (0..14):
    # - offset $0000: called at $8000 (R6), $A000 (R7), or $C000 (R15).
    #   Banks 0..7: mix bank id, touch $C000 same latch & $A001, RTS.
    #   Banks 8..14: mix bank id, switch R7 ($A000) to (bank & 7), JSR $A020, RTS.
    # - offset $0020: called at $A020 right after switching R7 -> mixes (bank ^ $5A), RTS.
    # - offset $0040: called at $C040 when P=1 swaps R6 to $C000 -> mixes (bank ^ $A5), RTS.
    for bank in range(15):
        base = bank * 8192
        sig = (bank * 29 + 0x13) & 0xFF
        if bank < 8:
            sub0 = bytes([
                0xA9, sig,                     # LDA #sig
                0x45, 0x10, 0x18, 0x69, 0x1D, 0x85, 0x10,  # mix into $10
                0xA5, 0x16, 0x8D, 0x00, 0xC0,  # STA $C000 (same latch, apart!)
                0x8D, 0x01, 0xA0,              # STA $A001 (apart!)
                0x60,                          # RTS
            ])
        else:
            sub0 = bytes([
                0xA9, sig,                     # LDA #sig
                0x45, 0x10, 0x18, 0x69, 0x1D, 0x85, 0x10,
                0xA9, 0x87, 0x8D, 0x00, 0x80,  # sel = $87 (R7, P=0)
                0xA9, bank & 0x07, 0x8D, 0x01, 0x80,  # R7 = bank & 7 (apart!)
                0x20, 0x20, 0xA0,              # JSR $A020 (immediately into new R7!)
                0x60,                          # RTS
            ])
        sub20 = bytes([
            0xA9, (sig ^ 0x5A) & 0xFF,
            0x45, 0x10, 0x18, 0x69, 0x1D, 0x85, 0x10,
            0x60,
        ])
        sub40 = bytes([
            0xA9, (sig ^ 0xA5) & 0xFF,
            0x45, 0x10, 0x18, 0x69, 0x1D, 0x85, 0x10,
            0x60,
        ])
        assert len(sub0) <= 0x20 and len(sub20) <= 0x20 and len(sub40) <= 0x20
        prg[base : base + len(sub0)] = sub0
        prg[base + 0x20 : base + 0x20 + len(sub20)] = sub20
        prg[base + 0x40 : base + 0x40 + len(sub40)] = sub40

    prg[-8192:] = last_bank
    return ines2(bytes(prg), distinct_chr(64 * 1024, seed=6491 + mapper), mapper=mapper, flags6=1, prg_ram_shift=0)


class RamboAsideTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ratnes-rambo-aside-")

    def tearDown(self):
        self.tmp.cleanup()

    def _path(self, name):
        return os.path.join(self.tmp.name, name)

    def _run(self, rom_path, tag, *options):
        state = self._path(tag + ".state")
        wav = self._path(tag + ".wav")
        done = ratnes(
            "run",
            rom_path,
            "--hash-every",
            "1",
            "--save-state",
            state,
            "--wav",
            wav,
            *options,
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
        self.assertGreater(len(pictures), frames // 4, f"too few distinct frames ({tag})")
        return parse_coverage(cov_path)

    def test_writes_in_picture_and_blank_both_mappers(self):
        for mapper in (64, 158):
            with self.subTest(mapper=mapper):
                cov = self._compare(
                    build_writes_picture_and_blank_rom(mapper),
                    f"writes_m{mapper}",
                    32,
                )
                self.assertGreaterEqual(cov.get("int.irq", 0), 8)
                self.assertGreater(cov.get("opcode.8D", 0), 500)

    def test_latches_and_clock_modes_irq_on_off(self):
        for mapper in (64, 158):
            with self.subTest(mapper=mapper):
                cov = self._compare(
                    build_clock_modes_and_latches_rom(mapper),
                    f"modes_m{mapper}",
                    32,
                )
                self.assertGreaterEqual(cov.get("int.irq", 0), 8)
                self.assertGreater(cov.get("opcode.8D", 0), 400)

    def test_execute_in_switched_bank_immediately(self):
        for mapper in (64, 158):
            with self.subTest(mapper=mapper):
                cov = self._compare(
                    build_exec_switched_bank_rom(mapper),
                    f"exec_m{mapper}",
                    24,
                )
                self.assertGreaterEqual(cov.get("int.irq", 0), 8)
                self.assertGreater(cov.get("opcode.20", 0), 200)  # JSR into switched banks
                self.assertGreater(cov.get("opcode.8E", 0), 100)  # STX $8001

    def test_regions_ntsc_pal_dendy(self):
        for mapper in (64, 158):
            rom = build_writes_picture_and_blank_rom(mapper)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(mapper=mapper, region=region):
                    cov = self._compare(
                        rom,
                        f"region_m{mapper}_{region}",
                        16,
                        "--region",
                        region,
                    )
                    self.assertGreaterEqual(cov.get("int.irq", 0), 4)


if __name__ == "__main__":
    unittest.main()
