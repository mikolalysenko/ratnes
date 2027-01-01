"""Blocks vs single-cycle (`--coverage`) comparison tests for widened MMC5 apart
writes and reads (`crates/cart/src/apart.rt`, `crates/cart/specs/ApartChips.antt`).

Each test builds a small synthetic MMC5 (iNES mapper 5, NES 2.0) image and
compares block execution against single-cycle execution (`--coverage`) on every
frame's video hash, WAV audio, and final console state:
1. All four `$5104` ExRAM modes (0, 1, 2, 3) with nametables mapped to ExRAM
   (`$5105` source 2), exercising `$5C00-$5FFF` reads/writes, `$5102-$5103`
   PRG-RAM protection, `$5113-$5116` PRG bank switches, `$8000-$DFFF` PRG-RAM
   and PRG-ROM writes, and `$5205-$5206` multiplier writes/reads across many
   dots of the picture with rendering on.
2. Both 8x8 and 8x16 sprites (`PPUCTRL` bit 5, separate `$5120-$5127` /
   `$5128-$512B` CHR sets) with scanline IRQ (`$5203`/`$5204`) alternating on
   and off, nametable mapped to ExRAM, and all widened apart accesses swept
   across many visible dots and across the IRQ scanline.
3. Executing directly in a switched bank immediately after writing `$5114`,
   `$5115`, `$5116`, and `$5117` (including switching `$5117` from inside
   `$E000-$FFFF`, switching `$5114` between ROM and PRG RAM, writing 6502 code
   into PRG RAM at `$8000` and `$C000`, and jumping straight into it with no
   PPU sync in between).
4. All four PRG modes (`$5100` = 0, 1, 2, 3) with `$8000-$FFFF` writes to RAM
   and ROM slots, PRG-RAM lock/unlock transitions, ExRAM modes 2 and 3, and
   `$5205-$5206` reads/writes across many visible dots.

References:
- https://www.nesdev.org/wiki/MMC5
- https://www.nesdev.org/wiki/MMC5#PRG_Bankswitching_.28.245113-.245117.29
- https://www.nesdev.org/wiki/MMC5#Internal_extended_RAM_mode_.28.245104.29
- https://www.nesdev.org/wiki/MMC5#Nametable_mapping_.28.245105.29
- https://www.nesdev.org/wiki/MMC5#Unsigned_8x8_to_16_Multiplier_.28.245205.2C_.245206.29
- https://www.nesdev.org/wiki/MMC5#Scanline_Detection_and_Scanline_IRQ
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


def emit_mmc5_base_init(a, prg_mode=3, chr_mode=3, exram_mode=2, nt_map=0x28):
    """Initialise MMC5 registers and expansion pulse 1 & 2 audio before PPU init."""
    a.emit(0xA9, prg_mode, 0x8D, 0x00, 0x51)
    a.emit(0xA9, chr_mode, 0x8D, 0x01, 0x51)
    a.emit(0xA9, 0x02, 0x8D, 0x02, 0x51, 0xA9, 0x01, 0x8D, 0x03, 0x51)  # unlock PRG RAM
    a.emit(0xA9, exram_mode, 0x8D, 0x04, 0x51)
    a.emit(0xA9, nt_map, 0x8D, 0x05, 0x51)
    a.emit(0xA9, 0x05, 0x8D, 0x06, 0x51, 0xA9, 0x02, 0x8D, 0x07, 0x51)  # fill tile & color
    a.emit(0xA9, 0x00, 0x8D, 0x13, 0x51)  # $6000 = PRG RAM bank 0
    a.emit(0xA9, 0x80, 0x8D, 0x14, 0x51)  # $8000 = ROM bank 0
    a.emit(0xA9, 0x81, 0x8D, 0x15, 0x51)  # $A000 = ROM bank 1
    a.emit(0xA9, 0x82, 0x8D, 0x16, 0x51)  # $C000 = ROM bank 2
    for i in range(8):
        a.emit(0xA9, i, 0x8D, 0x20 + i, 0x51)
    for i in range(4):
        a.emit(0xA9, 8 + i, 0x8D, 0x28 + i, 0x51)
    a.emit(0xA9, 0x00, 0x8D, 0x30, 0x51)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x52, 0x8D, 0x04, 0x52, 0x8D, 0x10, 0x50)
    # Start MMC5 pulse 1 & 2 audio so expansion sound is verified too
    a.emit(0xA9, 0x03, 0x8D, 0x15, 0x50)
    a.emit(0xA9, 0xBF, 0x8D, 0x00, 0x50, 0xA9, 0x88, 0x8D, 0x02, 0x50, 0xA9, 0x08, 0x8D, 0x03, 0x50)
    a.emit(0xA9, 0x7F, 0x8D, 0x04, 0x50, 0xA9, 0xB4, 0x8D, 0x06, 0x50, 0xA9, 0x08, 0x8D, 0x07, 0x50)


def emit_seed_exram(a, lbl):
    """Switch to ExRAM mode 2 and fill $5C00-$5FFF with varied non-zero bytes."""
    a.emit(0xA9, 0x02, 0x8D, 0x04, 0x51)
    a.emit(0xA2, 0x00)
    a.label(lbl)
    a.emit(0x8A, 0x29, 0x3F, 0x09, 0x01, 0x9D, 0x00, 0x5C)
    a.emit(0x8A, 0x49, 0x55, 0x09, 0x02, 0x9D, 0x00, 0x5D)
    a.emit(0x8A, 0x49, 0xAA, 0x09, 0x03, 0x9D, 0x00, 0x5E)
    a.emit(0x8A, 0x49, 0xC3, 0x9D, 0x00, 0x5F)
    a.emit(0xE8)
    a.branch(0xD0, lbl)


def emit_sweep_wait(a, lbl_prefix, ctrl=0x88, scroll_y=0):
    """Wait for NMI, do OAM DMA, update audio/scroll, wait for sprite 0 hit,
    then delay by (frame & 0x1F) * 5 + (frame & 3) cycles to sweep many dots."""
    a.label(f"{lbl_prefix}_wait")
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, f"{lbl_prefix}_wait")
    a.emit(0x85, 0x01)
    # OAM DMA + update APU/MMC5 audio from running hash $10
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA5, 0x10, 0x09, 0x20, 0x8D, 0x02, 0x40, 0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.emit(0xA5, 0x10, 0x09, 0x40, 0x8D, 0x02, 0x50)
    # Reset scroll so rendering covers both CIRAM and ExRAM nametables
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA5, 0x00, 0x0A, 0x0A, 0x8D, 0x05, 0x20)
    a.emit(0xA9, scroll_y, 0x8D, 0x05, 0x20)
    a.emit(0xA9, ctrl, 0x8D, 0x00, 0x20)
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)
    # Wait for sprite 0 clear then hit (places us reliably mid-picture around line 42)
    a.label(f"{lbl_prefix}_s0c")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x70, f"{lbl_prefix}_s0c")
    a.label(f"{lbl_prefix}_s0h")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x50, f"{lbl_prefix}_s0h")
    # Variable dot sweep: 1..32 iterations of 5 cycles -> ~15..480 PPU dots phase shift!
    a.emit(0xA5, 0x00, 0x29, 0x1F, 0x18, 0x69, 0x01, 0xAA)
    a.label(f"{lbl_prefix}_sw")
    a.emit(0xCA)
    a.branch(0xD0, f"{lbl_prefix}_sw")
    # Fine +0..+3 cycle phase jitter via frame & 3
    a.emit(0xA5, 0x00, 0x29, 0x01)
    a.branch(0xF0, f"{lbl_prefix}_j1")
    a.emit(0xEA)  # +2 cycles (6 dots)
    a.label(f"{lbl_prefix}_j1")
    a.emit(0xA5, 0x00, 0x29, 0x02)
    a.branch(0xF0, f"{lbl_prefix}_j2")
    a.emit(0x24, 0x00)  # +3 cycles (9 dots)
    a.label(f"{lbl_prefix}_j2")


def build_exram_modes_rom():
    """Tests all 4 `$5104` ExRAM modes (0, 1, 2, 3) with nametables mapped to
    ExRAM (`$5105`), exercising `$5C00-$5FFF` reads/writes, `$5102-$5103` locks,
    `$5113-$5116` PRG banks, `$8000-$DFFF` PRG-RAM & ROM writes, and
    `$5205-$5206` multiplier across many dots with rendering on."""
    a = Asm(origin=0xE000)
    # NT0=CIRAM0(0), NT1=ExRAM(2), NT2=ExRAM(2), NT3=CIRAM0(0) -> $28
    emit_mmc5_base_init(a, prg_mode=3, chr_mode=3, exram_mode=2, nt_map=0x28)
    emit_seed_exram(a, "seed_ex")
    emit_ppu_init(a, ctrl=0x88)

    a.label("frame")
    # Select ExRAM mode 0, 1, 2, 3 across frame & 3 (so every mode hits many dots!)
    a.emit(0xA5, 0x00, 0x29, 0x03, 0x8D, 0x04, 0x51)
    # Alternate nametable map between $28 (NT1+NT2=ExRAM) and $A4 (NT2+NT3=ExRAM)
    # and $AA (all four NTs = ExRAM) on every 4th frame
    a.emit(0xA5, 0x00, 0x4A, 0x4A, 0x29, 0x03)
    a.branch(0xF0, "nt_28")
    a.emit(0xC9, 0x01)
    a.branch(0xF0, "nt_a4")
    a.emit(0xA9, 0xAA, 0x8D, 0x05, 0x51)
    a.jmp("nt_set")
    a.label("nt_28")
    a.emit(0xA9, 0x28, 0x8D, 0x05, 0x51)
    a.jmp("nt_set")
    a.label("nt_a4")
    a.emit(0xA9, 0xA4, 0x8D, 0x05, 0x51)
    a.label("nt_set")

    # Wait for NMI, sync via sprite 0, and sweep dot phase
    emit_sweep_wait(a, "em", ctrl=0x88, scroll_y=16)

    # Set up ZP indirect pointer ($20) = $5CF8 for page-crossing ExRAM accesses
    a.emit(0xA9, 0xF8, 0x85, 0x20, 0xA9, 0x5C, 0x85, 0x21)

    # 1. Loop 16 iterations across many scanlines & dots while rendering is ON:
    #    - $5205 / $5206 multiplier writes & reads
    #    - $5C00-$5FFF reads & writes (direct, abs,X page-cross, (zp),Y page-cross)
    #    - $5102 / $5103 protection toggles + $5113-$5116 PRG bank writes
    #    - $8000-$DFFF writes (to RAM bank when bit7=0, ROM bank when bit7=1)
    a.emit(0xA2, 0x10)
    a.label("mid_loop")
    # Multiplier $5205/$5206 write + read (apart!)
    a.emit(0x8A, 0x18, 0x65, 0x00, 0x8D, 0x05, 0x52)  # STA $5205
    a.emit(0xA5, 0x10, 0x09, 0x05, 0x8D, 0x06, 0x52)  # STA $5206
    a.emit(0xAD, 0x05, 0x52)                           # LDA $5205
    emit_mix_a(a)
    a.emit(0xAD, 0x06, 0x52)                           # LDA $5206
    emit_mix_a(a)

    # ExRAM $5C00-$5FFF reads & writes (apart in modes 2/3, synced in modes 0/1)
    a.emit(0xBD, 0xF0, 0x5C)                           # LDA $5CF0,X (page-cross)
    emit_mix_a(a)
    a.emit(0xA5, 0x10, 0x9D, 0xF0, 0x5C)               # STA $5CF0,X (page-cross)
    a.emit(0xA0, 0x15, 0xB1, 0x20)                     # LDA ($20),Y -> $5D0D
    emit_mix_a(a)
    a.emit(0xA5, 0x10, 0x91, 0x20)                     # STA ($20),Y -> $5D0D
    a.emit(0xAD, 0x0D, 0x5D)                           # LDA $5D0D (read back!)
    emit_mix_a(a)

    # $5113-$5116 PRG bank writes + $5102/$5103 protection + writes from $8000 up
    a.emit(0x8A, 0x29, 0x03, 0x8D, 0x13, 0x51)         # $6000 = RAM bank X&3
    a.emit(0x8A, 0x29, 0x03, 0x8D, 0x14, 0x51)         # $8000 = RAM bank X&3 (bit7=0!)
    a.emit(0x8A, 0x29, 0x03, 0x09, 0x80, 0x8D, 0x15, 0x51)  # $A000 = ROM bank (bit7=1!)
    a.emit(0x8A, 0x29, 0x01, 0x8D, 0x16, 0x51)         # $C000 = RAM bank X&1
    # Write to $8000 (RAM), $A000 (ROM -> no-op!), $C000 (RAM) while unlocked
    a.emit(0xA5, 0x10, 0x9D, 0x00, 0x80)               # STA $8000,X (RAM write >= $8000)
    a.emit(0xA5, 0x10, 0x9D, 0x00, 0xA0)               # STA $A000,X (ROM write >= $8000 -> no-op)
    a.emit(0xA5, 0x10, 0x9D, 0x00, 0xC0)               # STA $C000,X (RAM write >= $8000)
    # Lock PRG RAM via $5102/$5103, attempt writes to $6000 and $8000 (ignored), then unlock
    a.emit(0xA9, 0x00, 0x8D, 0x02, 0x51, 0x8D, 0x03, 0x51)
    a.emit(0xA9, 0xEE, 0x9D, 0x00, 0x80, 0x9D, 0x00, 0x60)
    a.emit(0xA9, 0x02, 0x8D, 0x02, 0x51, 0xA9, 0x01, 0x8D, 0x03, 0x51)
    # Read back $8000,X (must NOT be $EE!), $A000,X (ROM), $C000,X (RAM)
    a.emit(0xBD, 0x00, 0x80)
    emit_mix_a(a)
    a.emit(0xBD, 0x00, 0xA0)
    emit_mix_a(a)
    a.emit(0xBD, 0x00, 0xC0)
    emit_mix_a(a)

    a.emit(0xCA)
    a.branch(0xF0, "mid_loop_done")
    a.jmp("mid_loop")
    a.label("mid_loop_done")

    # Also test a PPU $2007 write into the ExRAM-mapped nametable ($2400) during vblank
    # via the NMI handler flag (actually do it right after next NMI in main loop? No, keep it in vblank!)
    a.jmp("frame")

    a.label("nmi")
    a.emit(0x48)
    # During vblank (rendering is still enabled? Wait: turn rendering off briefly? No, during vblank
    # PPU is not rendering, so $2006/$2007 write to $2400 tests mmc5_ppu_write_nt_vram in all 4 modes!)
    a.emit(0xA9, 0x24, 0x8D, 0x06, 0x20, 0xA5, 0x00, 0x8D, 0x06, 0x20)
    a.emit(0xA5, 0x10, 0x8D, 0x07, 0x20)
    a.emit(0xE6, 0x00)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x40)

    last_bank = a.build(size=8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(5104)
    prg = bytearray(rng.getrandbits(8 * 64 * 1024).to_bytes(64 * 1024, "little"))
    prg[-8192:] = last_bank
    return ines2(bytes(prg), distinct_chr(64 * 1024, seed=5105), mapper=5, flags6=1, prg_ram_shift=9)


def build_sprites_and_irq_rom(tall_sprites):
    """Tests 8x8 (`tall_sprites=False`) and 8x16 (`tall_sprites=True`) sprites
    with MMC5 scanline IRQ alternating ON and OFF, ExRAM nametable mapping, all
    four `$5104` modes, and widened apart accesses swept across the IRQ line."""
    ctrl = 0xA8 if tall_sprites else 0x88
    a = Asm(origin=0xE000)
    emit_mmc5_base_init(a, prg_mode=3, chr_mode=3, exram_mode=2, nt_map=0x24)
    emit_seed_exram(a, "seed_sp")
    emit_ppu_init(a, ctrl=ctrl)

    # Populate 12 sprites in OAM shadow ($0200): sprite 0 at (32, 40) + 11 sprites across lines 52..168
    for idx in range(1, 12):
        y = 48 + idx * 10
        tile = (idx * 2 + 1) & 0x3F
        attr = idx & 3
        x = 20 + idx * 19
        base = 0x0200 + idx * 4
        for off, val in enumerate((y, tile, attr, x)):
            a.emit(0xA9, val, 0x8D, (base + off) & 0xFF, base >> 8)

    a.label("frame")
    # Cycle ExRAM mode 0, 1, 2, 3 across frame & 3
    a.emit(0xA5, 0x00, 0x29, 0x03, 0x8D, 0x04, 0x51)
    # Wait for NMI + sprite 0 + dot sweep
    emit_sweep_wait(a, "sp", ctrl=ctrl, scroll_y=0)

    # Toggle scanline IRQ ON on odd frames (bit 0 = 1) and OFF on even frames (bit 0 = 0).
    # Note: arm IRQ BEFORE the mid-picture loop!
    a.emit(0xAD, 0x04, 0x52)  # clear any pending IRQ
    a.emit(0xA5, 0x00, 0x29, 0x01)
    a.branch(0xF0, "irq_off")
    # Sweep target scanline across 60, 76, 92, 108
    a.emit(0xA5, 0x00, 0x29, 0x06, 0x0A, 0x0A, 0x0A, 0x18, 0x69, 60)
    a.emit(0x8D, 0x03, 0x52)
    a.emit(0xA9, 0x80, 0x8D, 0x04, 0x52)  # enable scanline IRQ!
    a.jmp("irq_done")
    a.label("irq_off")
    a.emit(0xA9, 0x00, 0x8D, 0x04, 0x52)  # disable scanline IRQ
    a.label("irq_done")

    # Run 20 iterations of widened apart reads/writes straight through the IRQ scanline!
    a.emit(0xA2, 0x14)
    a.label("sp_loop")
    # Multiplier $5205/$5206
    a.emit(0x8A, 0x09, 0x31, 0x8D, 0x05, 0x52)
    a.emit(0xA5, 0x10, 0x8D, 0x06, 0x52)
    a.emit(0xAD, 0x05, 0x52)
    emit_mix_a(a)
    a.emit(0xAD, 0x06, 0x52)
    emit_mix_a(a)
    # ExRAM $5C00-$5FFF read + write
    a.emit(0xBD, 0x20, 0x5C)
    emit_mix_a(a)
    a.emit(0xA5, 0x10, 0x9D, 0x20, 0x5C)
    # PRG RAM lock/unlock ($5102/$5103) + PRG bank switches ($5113-$5116)
    a.emit(0x8A, 0x29, 0x03, 0x8D, 0x13, 0x51)
    a.emit(0x8A, 0x29, 0x03, 0x8D, 0x14, 0x51)              # $8000 = PRG RAM bank
    a.emit(0x8A, 0x29, 0x03, 0x09, 0x80, 0x8D, 0x15, 0x51)  # $A000 = ROM bank
    a.emit(0xA5, 0x10, 0x9D, 0x40, 0x80)                    # write RAM >= $8000
    a.emit(0xA5, 0x10, 0x9D, 0x40, 0xA0)                    # write ROM >= $8000 (no-op)
    a.emit(0xBD, 0x40, 0x80)
    emit_mix_a(a)
    a.emit(0xBD, 0x40, 0xA0)
    emit_mix_a(a)
    # Briefly lock & unlock $5102/$5103
    a.emit(0xA9, 0x01, 0x8D, 0x02, 0x51, 0xA9, 0x02, 0x8D, 0x02, 0x51)
    a.emit(0xCA)
    a.branch(0xF0, "sp_loop_done")
    a.jmp("sp_loop")
    a.label("sp_loop_done")
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)

    a.label("irq")
    a.emit(0x48, 0x8A, 0x48)
    a.emit(0xAD, 0x04, 0x52)  # acknowledge IRQ
    a.emit(0xA9, 0x00, 0x8D, 0x04, 0x52)  # disable until next frame
    # Exercise apart accesses inside IRQ + mid-frame CHR split (BG set $5128 in 8x16, $5120 in 8x8)
    a.emit(0xA5, 0x00, 0x09, 0x07, 0x8D, 0x05, 0x52, 0xA9, 0x13, 0x8D, 0x06, 0x52)
    a.emit(0xAD, 0x05, 0x52, 0x4D, 0x06, 0x52)
    emit_mix_a(a)
    a.emit(0xAD, 0x20, 0x5C)
    emit_mix_a(a)
    a.emit(0xA5, 0x00, 0x29, 0x1F, 0x8D, 0x28 if tall_sprites else 0x20, 0x51)
    a.emit(0xE6, 0x02)
    a.emit(0x68, 0xAA, 0x68, 0x40)

    last_bank = a.build(size=8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(5204 if tall_sprites else 5203)
    prg = bytearray(rng.getrandbits(8 * 64 * 1024).to_bytes(64 * 1024, "little"))
    prg[-8192:] = last_bank
    return ines2(bytes(prg), distinct_chr(64 * 1024, seed=5208), mapper=5, flags6=1, prg_ram_shift=9)


def build_exec_switched_bank_rom():
    """Tests running directly in a bank right after switching it via `$5114`,
    `$5115`, `$5116`, and `$5117` (no PPU sync in between!):
    - `$5114` switches `$8000` across ROM banks 0..3 and immediately `JSR $8000`.
    - Each bank 0..3 switches `$5115` (`$A000`) to ROM bank 4 or 5 and
      immediately `JSR $A000`.
    - `$5116` switches `$C000` to PRG RAM banks 0 and 1, writes 6502 machine
      code directly to `$C000` (testing `$8000+` RAM write + immediate execute),
      and immediately `JSR $C000`.
    - `$5114` also switches `$8000` to PRG RAM bank 2, tests locked vs unlocked
      writes to `$8000`, writes code there, and executes `JSR $8000`.
    - A shared trampoline at `$F000` in ROM banks 6 and 7 writes `$5117` to
      switch the *currently executing* `$E000-$FFFF` bank between bank 6 and
      bank 7 and runs straight into the next instruction in the new bank!"""
    prg = bytearray(b"\xEA" * (8 * 8192))

    # --- Banks 0..3 at $8000: unique code per bank + immediate $5115 switch + JSR $A000 ---
    for b in range(4):
        s = Asm(origin=0x8000)
        # Multiply (A + b*17 + 3) * (b*29 + 7) via $5205/$5206, touch ExRAM $5C10+b
        s.emit(0x18, 0x69, (b * 17 + 3) & 0xFF, 0x8D, 0x05, 0x52)
        s.emit(0xA9, (b * 29 + 7) & 0xFF, 0x8D, 0x06, 0x52)
        s.emit(0xAD, 0x05, 0x52, 0x4D, 0x06, 0x52)
        s.emit(0x4D, 0x10 + b, 0x5C)       # EOR $5C10+b
        s.emit(0x8D, 0x10 + b, 0x5C)       # STA $5C10+b
        # Switch $5115 ($A000) to ROM bank 4 (for even b) or 5 (for odd b) and call $A000 immediately!
        s.emit(0xA2, 0x84 + (b & 1), 0x8E, 0x15, 0x51)
        s.emit(0x20, 0x00, 0xA0)           # JSR $A000 (immediately after STA/STX $5115!)
        s.emit(0x60)                       # RTS
        code = s.build(size=8192)
        prg[b * 8192 : (b + 1) * 8192] = code

    # --- Banks 4..5 at $A000: unique return formulas ---
    for b in (4, 5):
        s = Asm(origin=0xA000)
        s.emit(0x49, 0x37 if b == 4 else 0xA9)
        s.emit(0x8D, 0x05, 0x52, 0xA9, 0x0B if b == 4 else 0x1D, 0x8D, 0x06, 0x52)
        s.emit(0xAD, 0x05, 0x52, 0x18, 0x6D, 0x06, 0x52)
        s.emit(0x60)
        code = s.build(size=8192)
        prg[b * 8192 : (b + 1) * 8192] = code

    # --- Helper to build identical entry + NMI/IRQ + $F000 self-switch trampoline in banks 6 & 7 ---
    def build_high_bank(bank_id):
        a = Asm(origin=0xE000)
        emit_mmc5_base_init(a, prg_mode=3, chr_mode=3, exram_mode=2, nt_map=0x28)
        emit_seed_exram(a, "seed_sw")
        # Ensure $5117 starts on bank 7 ($87)
        a.emit(0xA9, 0x87, 0x8D, 0x17, 0x51)
        emit_ppu_init(a, ctrl=0x88)

        a.label("frame")
        # Alternate ExRAM mode between 2 (R/W) and 3 (RO) across frames
        a.emit(0xA5, 0x00, 0x29, 0x01, 0x09, 0x02, 0x8D, 0x04, 0x51)
        emit_sweep_wait(a, "sw", ctrl=0x88, scroll_y=0)

        # Toggle scanline IRQ on odd frames at line 96
        a.emit(0xAD, 0x04, 0x52)
        a.emit(0xA5, 0x00, 0x29, 0x01)
        a.branch(0xF0, "sw_irq_off")
        a.emit(0xA9, 96, 0x8D, 0x03, 0x52, 0xA9, 0x80, 0x8D, 0x04, 0x52)
        a.jmp("sw_irq_go")
        a.label("sw_irq_off")
        a.emit(0xA9, 0x00, 0x8D, 0x04, 0x52)
        a.label("sw_irq_go")

        # 1. Switch $5114 through ROM banks 0..3 and IMMEDIATELY JSR $8000!
        a.emit(0xA0, 0x00)
        a.label("bank_loop")
        a.emit(0x98, 0x09, 0x80, 0x8D, 0x14, 0x51)  # STA $5114 (ROM bank 0..3)
        a.emit(0xA5, 0x10)
        a.emit(0x20, 0x00, 0x80)                    # JSR $8000 immediately!
        emit_mix_a(a)
        # Also attempt a ROM write to $8000 (must be a no-op and leave bank 0..3 intact!)
        a.emit(0xA9, 0x00, 0x8D, 0x00, 0x80)
        a.emit(0xC8, 0xC0, 0x04)
        a.branch(0xD0, "bank_loop")

        # 2. Switch $5116 ($C000) to PRG RAM bank (frame & 1), write small 6502 routine:
        #      EOR #(frame*7+5) ; CLC ; ADC #$21 ; RTS
        #    directly into $C000 (RAM write >= $8000!) and IMMEDIATELY JSR $C000!
        a.emit(0xA5, 0x00, 0x29, 0x01, 0x8D, 0x16, 0x51)  # $C000 = PRG RAM bank 0 or 1
        a.emit(0xA9, 0x49, 0x8D, 0x00, 0xC0)              # EOR #imm
        a.emit(0xA5, 0x00, 0x0A, 0x18, 0x69, 0x05, 0x8D, 0x01, 0xC0)
        a.emit(0xA9, 0x18, 0x8D, 0x02, 0xC0)              # CLC
        a.emit(0xA9, 0x69, 0x8D, 0x03, 0xC0)              # ADC #$21
        a.emit(0xA9, 0x21, 0x8D, 0x04, 0xC0)
        a.emit(0xA9, 0x60, 0x8D, 0x05, 0xC0)              # RTS
        a.emit(0xA5, 0x10)
        a.emit(0x20, 0x00, 0xC0)                          # JSR $C000 immediately!
        emit_mix_a(a)

        # 3. Switch $5114 ($8000) to PRG RAM bank 2, write code (`ADC #$11; RTS`), lock PRG RAM,
        #    try to overwrite with BRK ($00) while locked, unlock, and JSR $8000!
        a.emit(0xA9, 0x02, 0x8D, 0x14, 0x51)              # $8000 = PRG RAM bank 2
        a.emit(0xA9, 0x18, 0x8D, 0x00, 0x80)              # CLC
        a.emit(0xA9, 0x69, 0x8D, 0x01, 0x80)              # ADC #$11
        a.emit(0xA9, 0x11, 0x8D, 0x02, 0x80)
        a.emit(0xA9, 0x60, 0x8D, 0x03, 0x80)              # RTS
        a.emit(0xA9, 0x00, 0x8D, 0x02, 0x51)              # lock PRG RAM!
        a.emit(0xA9, 0x00, 0x8D, 0x00, 0x80)              # ignored write (must NOT clobber CLC!)
        a.emit(0xA9, 0x02, 0x8D, 0x02, 0x51)              # unlock PRG RAM
        a.emit(0xA5, 0x10)
        a.emit(0x20, 0x00, 0x80)                          # JSR $8000!
        emit_mix_a(a)

        # 4. Call the self-switching $5117 trampoline at $F000 (switches bank 7 -> bank 6 -> bank 7!)
        a.emit(0xA5, 0x10)
        a.emit(0x20, 0x00, 0xF0)
        emit_mix_a(a)
        a.jmp("frame")

        a.label("nmi")
        a.emit(0xE6, 0x00, 0x40)

        a.label("irq")
        a.emit(0x48)
        a.emit(0xAD, 0x04, 0x52)
        a.emit(0xA9, 0x00, 0x8D, 0x04, 0x52)
        a.emit(0xE6, 0x02)
        a.emit(0x68, 0x40)

        # Pad up to $F000 so the trampoline lives at the EXACT same address in banks 6 and 7!
        assert a.pc() <= 0xF000, f"code overflowed $F000: {hex(a.pc())}"
        while a.pc() < 0xF000:
            a.emit(0xEA)

        # At $F000: bank 7 writes $86 to $5117 -> execution continues at $F005 in bank 6!
        # Bank 6 computes EOR #$5A; ADC #$33; writes $87 to $5117 -> execution continues at $F00F in bank 7 -> RTS!
        if bank_id == 7:
            a.emit(0xA9, 0x86, 0x8D, 0x17, 0x51)          # $F000..$F004: switch $E000 to bank 6!
            # $F005..$F00E: padding (never run in bank 7; bank 6 executes here!)
            for _ in range(10):
                a.emit(0xEA)
            a.emit(0x49, 0x0F, 0x60)                      # $F00F..$F011: EOR #$0F; RTS
        else:
            # Bank 6: $F000..$F004 padding (5 bytes), then $F005..$F00E (10 bytes!) runs right after bank 7's STA $5117!
            for _ in range(5):
                a.emit(0xEA)
            a.emit(0x49, 0x5A)                            # $F005..$F006: EOR #$5A
            a.emit(0x18, 0x69, 0x33)                      # $F007..$F009: CLC; ADC #$33
            a.emit(0xA2, 0x87, 0x8E, 0x17, 0x51)          # $F00A..$F00E: STX $5117 (switch back to bank 7!)
            a.emit(0x60)                                  # safety RTS

        return a.build(size=8192, nmi_label="nmi", irq_label="irq")

    prg[6 * 8192 : 7 * 8192] = build_high_bank(6)
    prg[7 * 8192 : 8 * 8192] = build_high_bank(7)
    return ines2(bytes(prg), distinct_chr(64 * 1024, seed=5117), mapper=5, flags6=1, prg_ram_shift=9)


def build_prg_modes_rom():
    """Tests PRG modes 0, 1, 2, 3 (`$5100`) with `$5113-$5116` writes, `$8000-$DFFF`
    writes to 16 KiB and 8 KiB RAM/ROM slots, non-answering RAM chip banks (bit 2=1
    in 32 KiB PRG RAM), `$5102/$5103` protection, ExRAM modes 2/3, and `$5205/$5206`
    reads/writes across many visible dots."""
    a = Asm(origin=0xE000)
    emit_mmc5_base_init(a, prg_mode=3, chr_mode=3, exram_mode=2, nt_map=0x28)
    emit_seed_exram(a, "seed_pm")
    emit_ppu_init(a, ctrl=0x88)

    a.label("frame")
    # Alternate ExRAM mode between 2 and 3
    a.emit(0xA5, 0x00, 0x29, 0x01, 0x09, 0x02, 0x8D, 0x04, 0x51)
    emit_sweep_wait(a, "pm", ctrl=0x88, scroll_y=0)

    # Mode 1: $8000-$BFFF is 16 KiB switchable (RAM when $5115 bit 7 = 0), $C000-$FFFF is 16 KiB ROM ($5117)
    a.emit(0xA9, 0x01, 0x8D, 0x00, 0x51)                  # PRG mode 1
    a.emit(0xA9, 0x00, 0x8D, 0x15, 0x51)                  # $8000-$BFFF = 16 KiB PRG RAM (banks 0 & 1)
    a.emit(0xA5, 0x10, 0x8D, 0x34, 0x80, 0x8D, 0x34, 0xA0)
    a.emit(0xAD, 0x34, 0x80)
    emit_mix_a(a)
    a.emit(0xAD, 0x34, 0xA0)
    emit_mix_a(a)
    # Test non-answering RAM bank (bit 2 = 1 -> bank 4 on 32 KiB PRG RAM)
    a.emit(0xA9, 0x04, 0x8D, 0x15, 0x51)
    a.emit(0xA9, 0x77, 0x8D, 0x34, 0x80)                  # ignored write (non-answering chip)
    a.emit(0xAD, 0x34, 0x80)                              # open bus read
    emit_mix_a(a)

    # Mode 2: $8000-$BFFF is 16 KiB ($5115), $C000-$DFFF is 8 KiB ($5116)
    a.emit(0xA9, 0x02, 0x8D, 0x00, 0x51)
    a.emit(0xA9, 0x02, 0x8D, 0x15, 0x51)                  # $8000-$BFFF = RAM banks 2 & 3
    a.emit(0xA9, 0x01, 0x8D, 0x16, 0x51)                  # $C000-$DFFF = RAM bank 1
    a.emit(0xA5, 0x10, 0x8D, 0x11, 0x90, 0x8D, 0x11, 0xC0)
    a.emit(0xAD, 0x11, 0x90)
    emit_mix_a(a)
    a.emit(0xAD, 0x11, 0xC0)
    emit_mix_a(a)

    # Mode 0: $8000-$FFFF is 32 KiB ROM ($5117) -> writes from $8000 up are no-ops
    # (Ensure bank 7 is last of 8 banks -> $87 maps banks 4,5,6,7 so $E000 stays in bank 7!)
    a.emit(0xA9, 0x87, 0x8D, 0x17, 0x51)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x51)                  # PRG mode 0!
    a.emit(0xA5, 0x10, 0x8D, 0x22, 0x80, 0x8D, 0x22, 0xC0)  # ROM writes (no-ops!)
    a.emit(0xAD, 0x22, 0x80)
    emit_mix_a(a)
    a.emit(0xAD, 0x22, 0xC0)
    emit_mix_a(a)

    # Restore PRG mode 3 and exercise $5205/$5206 + $5C00-$5FFF reads/writes
    a.emit(0xA9, 0x03, 0x8D, 0x00, 0x51)
    a.emit(0xA5, 0x00, 0x8D, 0x05, 0x52, 0xA5, 0x10, 0x8D, 0x06, 0x52)
    a.emit(0xAD, 0x05, 0x52, 0x4D, 0x06, 0x52)
    emit_mix_a(a)
    a.emit(0xA5, 0x10, 0x8D, 0x77, 0x5C, 0xAD, 0x77, 0x5C)
    emit_mix_a(a)
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)

    a.label("irq")
    a.emit(0x40)

    last_bank = a.build(size=8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(5100)
    prg = bytearray(rng.getrandbits(8 * 64 * 1024).to_bytes(64 * 1024, "little"))
    prg[-8192:] = last_bank
    return ines2(bytes(prg), distinct_chr(64 * 1024, seed=5101), mapper=5, flags6=1, prg_ram_shift=9)


class Mmc5AsideTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ratnes-mmc5-aside-")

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
        self.assertGreater(len(pictures), frames // 3, f"too few distinct frames ({tag})")
        return parse_coverage(cov_path)

    def test_all_exram_modes_and_nt_mapping(self):
        cov = self._compare(build_exram_modes_rom(), "exram_modes", 32)
        self.assertGreater(cov.get("opcode.BD", 0), 100)
        self.assertGreater(cov.get("opcode.9D", 0), 100)
        self.assertGreater(cov.get("opcode.91", 0), 100)
        self.assertGreater(cov.get("opcode.B1", 0), 100)

    def test_sprites_8x8_and_8x16_with_irq_on_and_off(self):
        for tall in (False, True):
            tag = "sprites_8x16" if tall else "sprites_8x8"
            with self.subTest(sprites=tag):
                cov = self._compare(build_sprites_and_irq_rom(tall), tag, 32)
                self.assertGreaterEqual(cov.get("int.irq", 0), 12)
                self.assertLess(cov.get("int.irq", 0), 24)
                if tall:
                    self.assertGreater(cov.get("ppu.sprite_8x16_cycles", 0), 100000)
                else:
                    self.assertEqual(cov.get("ppu.sprite_8x16_cycles", 0), 0)

    def test_execute_in_switched_bank_immediately(self):
        cov = self._compare(build_exec_switched_bank_rom(), "exec_switched", 32)
        self.assertGreaterEqual(cov.get("int.irq", 0), 12)
        self.assertGreater(cov.get("opcode.20", 0), 100)  # JSR into switched ROM & RAM banks
        self.assertGreater(cov.get("opcode.8E", 0), 50)   # STX $5115 / STX $5117

    def test_all_prg_modes_and_ram_writes_above_8000(self):
        cov = self._compare(build_prg_modes_rom(), "prg_modes", 28)
        self.assertGreater(cov.get("opcode.8D", 0), 200)
        self.assertGreater(cov.get("opcode.AD", 0), 200)


if __name__ == "__main__":
    unittest.main()
