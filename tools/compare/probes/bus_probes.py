"""Open bus, controller, and NROM PRG-RAM probes (probes 10, 11, 12)."""

from .asm6502 import Asm
from .common import (
    APUSTATUS,
    JOY1,
    JOY2,
    OAMADDR,
    OUT_BASE,
    PPUCTRL,
    PPUSTATUS,
    emit_done,
    emit_reset_preamble,
)


def build_p10_open_bus():
    """Probe 10: Open bus on $2002 low 5 bits, $4015 bit 5, and unmapped addresses.

    https://www.nesdev.org/wiki/Open_bus_behavior

    Output:
      $0300: $2002 read after writing $5A to $2003 (expect low 5 bits = $1A)
      $0301: $2000 (write-only PPU reg) read after writing $5A to $2003 (expect $5A)
      $0302: $2002 read after writing $00 to $2003 (expect low 5 bits = $00)
      $0303: $2002 read after writing $FF to $2003 (expect low 5 bits = $1F)
      $0304: $4015 read via `LDA $4015` (preceded by high byte $40, bit 5 = 0)
      $0305: $4015 read via `LDA $3FF5,X` (X=$20): dummy read of $3F15 (PPU latch=$FF, bit 5 = 1)
      $0306: $4015 read via `LDA $3FF5,X` (X=$20): dummy read of $3F15 (PPU latch=$00, bit 5 = 0)
      $0307: $4015 read via `LDA $3FF5,X` (X=$20): dummy read of $3F15 (PPU latch=$20, bit 5 = 1)
      $0308: unmapped $5000 read via `LDA $5000` (expect $50)
      $0309: unmapped $4020 read via `LDA $4020` (expect $40)
      $030A: unmapped $5000 read via `LDA $4FF5,X` (X=$0B): dummy read of $4F00 (no cross) vs $5000
      $030B: unmapped $5010 read via `LDA $4FF0,X` (X=$20): dummy read of $4F10 (open bus)
      $030C: unmapped $5800 read via `LDA $57F0,X` (X=$10) after `LDX #$10` (high byte $57)
      $030D: $2002 read after `STA $2003` ($FF) then `LDA $2002` twice (tests if 1st read refreshed low 5 bits)
      $030E: $4015 read via `LDA ($00),Y` where ($00)=$3FF5, Y=$20 (dummy $3F15 with PPU latch=$FF)
      $030F: $4015 read via `LDA ($00),Y` where ($00)=$3FF5, Y=$20 (dummy $3F15 with PPU latch=$DF)
    """
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a, skip_warmup=True)
    # Clear VBL and sprite flags cleanly (not in VBL).
    a.bit_abs(PPUSTATUS)

    # 0: $2002 after $2003 = $5A
    a.lda_imm(0x5A)
    a.sta_abs(OAMADDR)
    a.lda_abs(PPUSTATUS)
    a.sta_abs(OUT_BASE + 0x00)

    # 1: $2000 (write-only) after $2003 = $5A
    a.lda_imm(0x5A)
    a.sta_abs(OAMADDR)
    a.lda_abs(PPUCTRL)
    a.sta_abs(OUT_BASE + 0x01)

    # 2: $2002 after $2003 = $00
    a.lda_imm(0x00)
    a.sta_abs(OAMADDR)
    a.lda_abs(PPUSTATUS)
    a.sta_abs(OUT_BASE + 0x02)

    # 3: $2002 after $2003 = $FF
    a.lda_imm(0xFF)
    a.sta_abs(OAMADDR)
    a.lda_abs(PPUSTATUS)
    a.sta_abs(OUT_BASE + 0x03)

    # Clear APU status so only bit 5 (open bus) can be set in $4015 reads.
    a.lda_imm(0x00)
    a.sta_abs(APUSTATUS)
    a.lda_imm(0x40)
    a.sta_abs(JOY2)
    a.lda_abs(APUSTATUS)  # ack any stray IRQ

    # 4: LDA $4015 (high byte $40 -> bit 5 = 0)
    a.lda_abs(APUSTATUS)
    a.sta_abs(OUT_BASE + 0x04)

    # 5: LDA $3FF5,X (X=$20) -> page-cross dummy read of $3F15 (PPU mirror, latch=$FF -> bit 5=1)
    a.lda_imm(0xFF)
    a.sta_abs(OAMADDR)
    a.ldx_imm(0x20)
    a.lda_abx(0x3FF5)
    a.sta_abs(OUT_BASE + 0x05)

    # 6: Same with PPU latch = $00 (bit 5 = 0)
    a.lda_imm(0x00)
    a.sta_abs(OAMADDR)
    a.ldx_imm(0x20)
    a.lda_abx(0x3FF5)
    a.sta_abs(OUT_BASE + 0x06)

    # 7: Same with PPU latch = $20 (only bit 5 = 1)
    a.lda_imm(0x20)
    a.sta_abs(OAMADDR)
    a.ldx_imm(0x20)
    a.lda_abx(0x3FF5)
    a.sta_abs(OUT_BASE + 0x07)

    # 8: unmapped $5000 (high byte $50)
    a.lda_abs(0x5000)
    a.sta_abs(OUT_BASE + 0x08)

    # 9: unmapped $4020 (high byte $40)
    a.lda_abs(0x4020)
    a.sta_abs(OUT_BASE + 0x09)

    # 10: unmapped $5000 via LDA $4FF5,X (X=$0B)
    a.ldx_imm(0x0B)
    a.lda_abx(0x4FF5)
    a.sta_abs(OUT_BASE + 0x0A)

    # 11: unmapped $5010 via LDA $4FF0,X (X=$20)
    a.ldx_imm(0x20)
    a.lda_abx(0x4FF0)
    a.sta_abs(OUT_BASE + 0x0B)

    # 12: unmapped $5800 via LDA $57F0,X (X=$10)
    a.ldx_imm(0x10)
    a.lda_abx(0x57F0)
    a.sta_abs(OUT_BASE + 0x0C)

    # 13: write $FF to $2003, read $2002, then read $2000 (did $2002 refresh low 5 bits?)
    a.lda_imm(0xFF)
    a.sta_abs(OAMADDR)
    a.lda_abs(PPUSTATUS)
    a.lda_abs(PPUCTRL)
    a.sta_abs(OUT_BASE + 0x0D)

    # 14: LDA ($00),Y with ($00)=$3FF5, Y=$20, PPU latch=$FF -> dummy $3F15, then $4015
    a.lda_imm(0xF5)
    a.sta_zp(0x00)
    a.lda_imm(0x3F)
    a.sta_zp(0x01)
    a.lda_imm(0xFF)
    a.sta_abs(OAMADDR)
    a.ldy_imm(0x20)
    a.lda_izy(0x00)
    a.sta_abs(OUT_BASE + 0x0E)

    # 15: same with PPU latch = $DF (bit 5 = 0, all other bits = 1)
    a.lda_imm(0xDF)
    a.sta_abs(OAMADDR)
    a.ldy_imm(0x20)
    a.lda_izy(0x00)
    a.sta_abs(OUT_BASE + 0x0F)

    emit_done(a)
    return a.build_nrom(reset_label="reset")


def build_p11_controllers():
    """Probe 11: Controller ports $4016 / $4017 open bus (bits 5-7) and strobe.

    https://www.nesdev.org/wiki/Standard_controller
    https://www.nesdev.org/wiki/Open_bus_behavior

    With no buttons pressed (default pad = 0x00), tests:
    Output:
      $0300: $4016 via `LDA $4016` (high byte $40 -> expect $40)
      $0301: $4017 via `LDA $4017` (high byte $40 -> expect $40)
      $0302: $4016 via `LDA $3FF6,X` (X=$20): dummy $3F16 (PPU latch=$E0 -> expect $E0)
      $0303: $4017 via `LDA $3FF7,X` (X=$20): dummy $3F17 (PPU latch=$E0 -> expect $E0)
      $0304: $4016 via `LDA $3FF6,X` (X=$20): dummy $3F16 (PPU latch=$A5 -> expect $A0)
      $0305: $4017 via `LDA $3FF7,X` (X=$20): dummy $3F17 (PPU latch=$5A -> expect $40)
      $0306: $4016 via `LDA $3FF6,X` (X=$20): dummy $3F16 (PPU latch=$1F -> expect $00)
      $0307: $4017 via `LDA $3FF7,X` (X=$20): dummy $3F17 (PPU latch=$1F -> expect $00)
      $0310..$0319 (10 bytes): $4016 read 10 times after strobe 1->0 (expect 8x $40, then 2x $41!)
      $0320..$0329 (10 bytes): $4017 read 10 times after strobe 1->0 (expect 8x $40, then 2x $41!)
      $0330..$0333 (4 bytes): $4016 read 4 times while strobe=1 (expect 4x $40)
    """
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a, skip_warmup=True)

    # Strobe once to start clean.
    a.lda_imm(0x01)
    a.sta_abs(JOY1)
    a.lda_imm(0x00)
    a.sta_abs(JOY1)

    # 0, 1: direct LDA $4016 / $4017
    a.lda_abs(JOY1)
    a.sta_abs(OUT_BASE + 0x00)
    a.lda_abs(JOY2)
    a.sta_abs(OUT_BASE + 0x01)

    # 2, 4, 6: $4016 via indexed page-cross dummy read of $3F16 (PPU $2006 write-only -> io_latch)
    for latch_val, off in [(0xE0, 0x02), (0xA5, 0x04), (0x1F, 0x06)]:
        a.lda_imm(latch_val)
        a.sta_abs(OAMADDR)
        a.ldx_imm(0x20)
        a.lda_abx(0x3FF6)
        a.sta_abs(OUT_BASE + off)

    # 3, 5, 7: $4017 via indexed page-cross dummy read of $3F17 (PPU $2007 read buffer!)
    # Load known bytes into VRAM $2000..$2002, then prime $2007 read buffer before each read.
    a.bit_abs(PPUSTATUS)
    a.lda_imm(0x20)
    a.sta_abs(0x2006)
    a.lda_imm(0x00)
    a.sta_abs(0x2006)
    for val in (0xE0, 0x5A, 0x1F):
        a.lda_imm(val)
        a.sta_abs(0x2007)
    a.lda_imm(0x20)
    a.sta_abs(0x2006)
    a.lda_imm(0x00)
    a.sta_abs(0x2006)
    a.lda_abs(0x2007)  # discard stale, buffer now holds $E0
    for off in (0x03, 0x05, 0x07):
        a.ldx_imm(0x20)
        a.lda_abx(0x3FF7)  # dummy read of $3F17 returns buffer ($E0, $5A, $1F), refills next!
        a.sta_abs(OUT_BASE + off)

    # 10 reads of $4016 after strobe 1 -> 0
    a.lda_imm(0x01)
    a.sta_abs(JOY1)
    a.lda_imm(0x00)
    a.sta_abs(JOY1)
    a.delay_small(4)
    for i in range(10):
        a.lda_abs(JOY1)
        a.sta_abs(OUT_BASE + 0x10 + i)

    # 10 reads of $4017 after strobe 1 -> 0
    a.lda_imm(0x01)
    a.sta_abs(JOY1)
    a.lda_imm(0x00)
    a.sta_abs(JOY1)
    a.delay_small(4)
    for i in range(10):
        a.lda_abs(JOY2)
        a.sta_abs(OUT_BASE + 0x20 + i)

    # 4 reads of $4016 while strobe=1
    a.lda_imm(0x01)
    a.sta_abs(JOY1)
    a.delay_small(4)
    for i in range(4):
        a.lda_abs(JOY1)
        a.sta_abs(OUT_BASE + 0x30 + i)
    a.lda_imm(0x00)
    a.sta_abs(JOY1)

    emit_done(a)
    return a.build_nrom(reset_label="reset")


def build_p12_nrom_prgram():
    """Probe 12: PRG RAM at $6000-$7FFF on iNES 1.0 NROM with no RAM declared.

    Finding 3 of issue #23 (https://www.nesdev.org/wiki/NROM,
    https://www.nesdev.org/wiki/INES).
    Header byte 8 = 0, mapper = 0, PRG = 16 KiB, CHR = 8 KiB, flags6 = 0.

    Output:
      $0300: $6000 read before any write ($60 = open bus, $00 = RAM)
      $0301: $6000 read after writing $A5 ($A5 = RAM, $60 = open bus)
      $0302: $6000 read after writing $5A ($5A = RAM, $60 = open bus)
      $0303: $7FFF read before any write ($7F = open bus, $00 = RAM)
      $0304: $7FFF read after writing $3C ($3C = RAM, $7F = open bus)
      $0305: $6000 read via LDA $5FF0,X (X=$10) after writing $A5 (tests open bus = $5F vs RAM = $A5)
    """
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a, skip_warmup=False)

    # 0: initial read $6000
    a.lda_abs(0x6000)
    a.sta_abs(OUT_BASE + 0x00)

    # 1: write $A5, read $6000
    a.lda_imm(0xA5)
    a.sta_abs(0x6000)
    a.lda_abs(0x6000)
    a.sta_abs(OUT_BASE + 0x01)

    # 2: write $5A, read $6000
    a.lda_imm(0x5A)
    a.sta_abs(0x6000)
    a.lda_abs(0x6000)
    a.sta_abs(OUT_BASE + 0x02)

    # 3: initial read $7FFF
    a.lda_abs(0x7FFF)
    a.sta_abs(OUT_BASE + 0x03)

    # 4: write $3C, read $7FFF
    a.lda_imm(0x3C)
    a.sta_abs(0x7FFF)
    a.lda_abs(0x7FFF)
    a.sta_abs(OUT_BASE + 0x04)

    # 5: write $A5 to $6000, read via LDA $5FF0,X (X=$10)
    a.lda_imm(0xA5)
    a.sta_abs(0x6000)
    a.ldx_imm(0x10)
    a.lda_abx(0x5FF0)
    a.sta_abs(OUT_BASE + 0x05)

    emit_done(a)
    return a.build_nrom(reset_label="reset")
