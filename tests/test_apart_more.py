"""Tests for `cart::apart` (PPU staying behind on cartridge accesses outside blocks).

Each test builds a small synthetic image and compares block execution against
single-cycle execution (`--coverage`) on every frame's video hash, WAV audio,
and final console state, exercising:
- page-crossing indexed reads and writes in the middle of the picture,
- bank writes that change patterns, only program banks, only mirroring, or nothing,
- writes to interrupt registers around the interrupt moment,
- sound registers (APU and cartridge expansion sound) with audio compared.

https://www.nesdev.org/wiki/MMC3
https://www.nesdev.org/wiki/INES_Mapper_118
https://www.nesdev.org/wiki/INES_Mapper_119
https://www.nesdev.org/wiki/INES_Mapper_037
https://www.nesdev.org/wiki/INES_Mapper_047
https://www.nesdev.org/wiki/INES_Mapper_114
https://www.nesdev.org/wiki/INES_Mapper_254
https://www.nesdev.org/wiki/VRC2_and_VRC4
https://www.nesdev.org/wiki/VRC_IRQ
"""

import os
import random
import tempfile
import unittest

from harness import ratnes


class Asm:
    """Tiny two-pass 6502 assembler for synthetic test ROMs."""

    def __init__(self, origin=0xE000):
        self.origin = origin
        self.buf = bytearray()
        self.labels = {}
        self.fixups = []

    def pc(self):
        return self.origin + len(self.buf)

    def label(self, name):
        assert name not in self.labels, f"duplicate label {name}"
        self.labels[name] = self.pc()

    def emit(self, *bs):
        for b in bs:
            self.buf.append(b & 0xFF)

    def branch(self, op, target):
        self.emit(op)
        self.fixups.append(("rel", len(self.buf), target))
        self.emit(0)

    def jmp(self, target):
        self.emit(0x4C)
        self.fixups.append(("abs", len(self.buf), target))
        self.emit(0, 0)

    def jsr(self, target):
        self.emit(0x20)
        self.fixups.append(("abs", len(self.buf), target))
        self.emit(0, 0)

    def build(self, size=8192, nmi_label=None, irq_label=None):
        for kind, pos, target in self.fixups:
            addr = self.labels[target]
            if kind == "rel":
                delta = addr - (self.origin + pos + 1)
                assert -128 <= delta <= 127, f"branch to {target} out of range: {delta}"
                self.buf[pos] = delta & 0xFF
            else:
                self.buf[pos] = addr & 0xFF
                self.buf[pos + 1] = (addr >> 8) & 0xFF
        assert len(self.buf) <= size - 6, f"code too large: {len(self.buf)} > {size - 6}"
        prg = bytearray(b"\xEA" * size)
        prg[: len(self.buf)] = self.buf
        nmi_addr = self.labels[nmi_label] if nmi_label else self.origin
        irq_addr = self.labels[irq_label] if irq_label else self.origin
        prg[size - 6] = nmi_addr & 0xFF
        prg[size - 5] = (nmi_addr >> 8) & 0xFF
        prg[size - 4] = self.origin & 0xFF
        prg[size - 3] = (self.origin >> 8) & 0xFF
        prg[size - 2] = irq_addr & 0xFF
        prg[size - 1] = (irq_addr >> 8) & 0xFF
        return bytes(prg)


def ines2(prg, chr_data=b"", mapper=0, submapper=0, flags6=1, prg_ram_shift=7, chr_ram_shift=0):
    """Build a NES 2.0 ROM image."""
    prg = bytes(prg)
    chr_data = bytes(chr_data)
    assert len(prg) % 16384 == 0 and len(prg) > 0
    assert len(chr_data) % 8192 == 0
    header = bytes([
        0x4E, 0x45, 0x53, 0x1A,
        (len(prg) // 16384) & 0xFF,
        (len(chr_data) // 8192) & 0xFF,
        ((mapper & 0x0F) << 4) | (flags6 & 0x0F),
        (mapper & 0xF0) | 0x08,
        ((submapper & 0x0F) << 4) | ((mapper >> 8) & 0x0F),
        (((len(chr_data) // 8192) >> 8) << 4) | (((len(prg) // 16384) >> 8) & 0x0F),
        prg_ram_shift & 0x0F,
        chr_ram_shift & 0x0F,
        0, 0, 0, 0,
    ])
    return header + prg + chr_data


def distinct_chr(size, seed=101):
    """Pattern memory where every 1 KiB bank has distinct tile graphics so any
    CHR bank switch visibly changes the rendered picture."""
    rng = random.Random(seed)
    data = bytearray(rng.getrandbits(8 * size).to_bytes(size, "little"))
    # Keep tile 1 opaque in every 1 KiB bank (different non-zero pattern per bank)
    for bank in range(size // 1024):
        base = bank * 1024 + 0x10
        pat = 0x81 | ((bank * 37 + 0x15) & 0x7E)
        for row in range(8):
            data[base + row] = (pat ^ (row * 19)) | 0x81
            data[base + 8 + row] = ((pat ^ 0x5A) ^ (row * 11)) | 0x01
    return bytes(data)


def emit_ppu_init(a, ctrl=0x88):
    """Standard PPU warmup, palette load, distinct tiles across both nametables,
    sprite 0 at Y=48 for mid-frame sync, and APU pulse 1 setup."""
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)          # SEI; CLD; LDX #$FF; TXS
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20)
    a.emit(0xA9, 0x40, 0x8D, 0x17, 0x40)          # disable APU frame IRQ
    a.emit(0xA9, 0x01, 0x8D, 0x15, 0x40)          # enable pulse 1
    a.emit(0xA9, 0xBF, 0x8D, 0x00, 0x40)          # pulse 1 constant volume
    # Zero ZP state ($00..$15)
    a.emit(0xA9, 0x00, 0xA2, 0x18)
    a.label("clr_zp")
    a.emit(0x95, 0x00, 0xCA)
    a.branch(0xD0, "clr_zp")
    a.emit(0xA9, 0x5D, 0x85, 0x10, 0xA9, 0xC3, 0x85, 0x11)

    for lbl in ("vbl1", "vbl2"):
        a.label(lbl)
        a.emit(0x2C, 0x02, 0x20)
        a.branch(0x10, lbl)

    # Palettes ($3F00..$3F1F)
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    pal = (
        0x0F, 0x16, 0x26, 0x30, 0x0F, 0x12, 0x22, 0x32,
        0x0F, 0x1A, 0x2A, 0x3A, 0x0F, 0x14, 0x24, 0x34,
        0x0F, 0x11, 0x21, 0x31, 0x0F, 0x15, 0x25, 0x35,
        0x0F, 0x18, 0x28, 0x38, 0x0F, 0x1C, 0x2C, 0x3C,
    )
    for c in pal:
        a.emit(0xA9, c, 0x8D, 0x07, 0x20)

    # Fill nametable 0 ($2000) with tiles 1..64 and nametable 1 ($2400) with tiles 65..128
    # so mirroring / nametable switches visibly change the picture.
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    a.emit(0xA2, 0x04, 0xA0, 0x00)
    a.label("fill_nt0")
    a.emit(0x98, 0x29, 0x3F, 0x09, 0x01, 0x8D, 0x07, 0x20, 0xC8)
    a.branch(0xD0, "fill_nt0")
    a.emit(0xCA)
    a.branch(0xD0, "fill_nt0")

    a.emit(0xA2, 0x04, 0xA0, 0x00)
    a.label("fill_nt1")
    a.emit(0x98, 0x29, 0x3F, 0x09, 0x41, 0x8D, 0x07, 0x20, 0xC8)
    a.branch(0xD0, "fill_nt1")
    a.emit(0xCA)
    a.branch(0xD0, "fill_nt1")

    # OAM shadow at $0200
    a.emit(0xA2, 0x00, 0xA9, 0xFF)
    a.label("clr_oam")
    a.emit(0x9D, 0x00, 0x02, 0xE8)
    a.branch(0xD0, "clr_oam")
    # Sprite 0 at (32, 40) using solid tile 1 (in sprite pattern table $1000 via ctrl=$88)
    a.emit(0xA9, 40, 0x8D, 0x00, 0x02)
    a.emit(0xA9, 1, 0x8D, 0x01, 0x02)
    a.emit(0xA9, 0, 0x8D, 0x02, 0x02)
    a.emit(0xA9, 32, 0x8D, 0x03, 0x02)

    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, ctrl, 0x8D, 0x00, 0x20)
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)
    a.emit(0x58)                                  # CLI


def emit_mix_a(a):
    """Mix A into $10 (running hash that drives pulse 1 and scroll)."""
    a.emit(0x45, 0x10, 0x18, 0x69, 0x1D, 0x85, 0x10)


def emit_wait_frame(a, lbl_prefix):
    """Wait for NMI ($00 changes), do OAM DMA, update pulse 1 from $10, reset scroll."""
    a.label(f"{lbl_prefix}_wait")
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, f"{lbl_prefix}_wait")
    a.emit(0x85, 0x01)
    # OAM DMA + move sprite 0 X slightly
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xAD, 0x03, 0x02, 0x18, 0x69, 0x03, 0x29, 0x3F, 0x09, 0x18, 0x8D, 0x03, 0x02)
    # Update pulse 1 frequency from running hash
    a.emit(0xA5, 0x10, 0x09, 0x20, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)
    # Scroll = (frame*2, 0)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA5, 0x00, 0x0A, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)
    # Wait for sprite 0 hit so all following accesses happen mid-picture (around scanline 42)
    a.label(f"{lbl_prefix}_s0clr")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x70, f"{lbl_prefix}_s0clr")
    a.label(f"{lbl_prefix}_s0hit")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x50, f"{lbl_prefix}_s0hit")


def emit_page_cross_accesses(a, write_ram=True):
    """Page-crossing indexed reads and writes to PRG ROM ($80F0,X / $A0F0,X)
    and PRG RAM ($60F0,X / ($20),Y) mid-picture."""
    a.emit(0xA2, 0x27)                            # LDX #$27 (crosses $xxF0 -> $xx17)
    a.emit(0xBD, 0xF0, 0x80)                      # LDA $80F0,X (page-crossing PRG ROM read)
    emit_mix_a(a)
    a.emit(0xBD, 0xF0, 0xA0)                      # LDA $A0F0,X
    emit_mix_a(a)
    a.emit(0xBD, 0xF0, 0x60)                      # LDA $60F0,X (page-crossing PRG RAM read)
    emit_mix_a(a)
    if write_ram:
        a.emit(0xA5, 0x10, 0x9D, 0xF0, 0x60)      # STA $60F0,X (page-crossing PRG RAM write)
        a.emit(0xA9, 0xF8, 0x85, 0x20, 0xA9, 0x61, 0x85, 0x21)
        a.emit(0xA0, 0x19, 0xA5, 0x10, 0x91, 0x20)  # STA ($20),Y (page-crossing indirect RAM write)
        a.emit(0xB1, 0x20)                          # LDA ($20),Y (page-crossing indirect RAM read)
        emit_mix_a(a)
    a.emit(0xA9, 0xF5, 0x85, 0x22, 0xA9, 0x82, 0x85, 0x23)
    a.emit(0xA0, 0x21, 0xB1, 0x22)                # LDA ($22),Y (page-crossing indirect ROM read)
    emit_mix_a(a)


def build_mmc3_family_rom(mapper, submapper=0, prg_kib=128, chr_kib=128, chr_ram_shift=0,
                          remapped_114=False, outer_mode=None, tqrom=False, m254=False, txsrom=False):
    """Build a synthetic MMC3-family ROM (TxSROM 118, TQROM 119, M37, M47, M114, M254)
    that runs mid-picture page-crossing reads/writes, PRG-only / CHR / mirroring /
    no-op bank writes, outer register writes, and IRQ register writes around IRQ firing."""
    a = Asm(0xE000)

    # Helper to emit a logical MMC3 register write (handling M114 remapping)
    def mmc3_reg_addr_data(reg_addr, val=None):
        if not remapped_114:
            return reg_addr, val
        # M114: $8000->$A001, $8001->$A000, $A000->$8000 (scrambled reg!), $A001->$C000, $C000->$8001
        inv_addr = {
            0x8000: 0xA000,
            0x8001: 0xC000,
            0xA000: 0x8001,
            0xA001: 0x8000,
            0xC000: 0xA001,
            0xC001: 0xC001,
            0xE000: 0xE000,
            0xE001: 0xE001,
        }[reg_addr]
        if val is not None and reg_addr == 0x8000:
            # unmixed order = [0, 3, 1, 5, 6, 7, 2, 4] -> inverse is [0, 2, 6, 1, 7, 3, 4, 5]
            inv_order = [0, 2, 6, 1, 7, 3, 4, 5]
            val = (val & 0xC0) | inv_order[val & 0x07]
        return inv_addr, val

    def w_imm(reg_addr, val):
        addr, v = mmc3_reg_addr_data(reg_addr, val)
        a.emit(0xA9, v, 0x8D, addr & 0xFF, addr >> 8)

    def w_a(reg_addr):
        addr, _ = mmc3_reg_addr_data(reg_addr, None)
        a.emit(0x8D, addr & 0xFF, addr >> 8)

    emit_ppu_init(a, ctrl=0x88)

    # Enable PRG RAM via $A001 = $80 (and on M254, leave $8000 unwritten on first pass, then write)
    if not m254:
        w_imm(0xA001, 0x80)
    else:
        w_imm(0xA001, 0x80)
        # Read/write scrambled RAM before $8000 unlocks it
        a.emit(0xA9, 0x33, 0x8D, 0x00, 0x60, 0xAD, 0x00, 0x60)
        emit_mix_a(a)

    # If TQROM, seed all 8 KiB of CHR RAM (banks 64..71, bit 6 set) with distinct opaque patterns
    if tqrom:
        for reg, bank in ((0, 0x40), (1, 0x42), (2, 0x44), (3, 0x45), (4, 0x46), (5, 0x47)):
            w_imm(0x8000, reg)
            w_imm(0x8001, bank)
        a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20)  # NMI & rendering off
        a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
        a.emit(0xA2, 0x20, 0xA0, 0x00)
        a.label("fill_chrram")
        a.emit(0x98, 0x49, 0xA5, 0x09, 0x81, 0x8D, 0x07, 0x20, 0xC8)
        a.branch(0xD0, "fill_chrram")
        a.emit(0xCA)
        a.branch(0xD0, "fill_chrram")
        a.label("tq_vbl")
        a.emit(0x2C, 0x02, 0x20)
        a.branch(0x10, "tq_vbl")
        a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
        a.emit(0xA9, 0x88, 0x8D, 0x00, 0x20, 0xA9, 0x1E, 0x8D, 0x01, 0x20)

    # Initialize MMC3 registers to known state
    w_imm(0x8000, 0x00)
    w_imm(0x8001, 0x00)
    w_imm(0x8000, 0x01)
    w_imm(0x8001, 0x02)
    w_imm(0x8000, 0x02)
    w_imm(0x8001, 0x04)
    w_imm(0x8000, 0x03)
    w_imm(0x8001, 0x05)
    w_imm(0x8000, 0x04)
    w_imm(0x8001, 0x06)
    w_imm(0x8000, 0x05)
    w_imm(0x8001, 0x07)
    w_imm(0xA000, 0x00)

    a.label("frame")
    emit_wait_frame(a, "f")

    # Arm MMC3 scanline IRQ to fire 18 scanlines after sprite 0 hit
    w_imm(0xE000, 0x00)
    w_imm(0xC000, 18)
    w_imm(0xC001, 0x00)
    w_imm(0xE001, 0x00)

    # 1. Page-crossing indexed reads and writes mid-picture while IRQ counter is running
    emit_page_cross_accesses(a, write_ram=(outer_mode is None and not remapped_114))

    # 2. PRG-only bank writes (R6 and R7 — should stay apart!)
    w_imm(0x8000, 0x06)
    a.emit(0xA5, 0x00, 0x29, 0x07)
    w_a(0x8001)                                   # change PRG bank at $8000
    a.emit(0xA2, 0x1B, 0xBD, 0xF0, 0x80)          # page-crossing read of newly mapped PRG bank
    emit_mix_a(a)
    w_imm(0x8000, 0x07)
    a.emit(0xA5, 0x00, 0x18, 0x69, 0x03, 0x29, 0x07)
    w_a(0x8001)                                   # change PRG bank at $A000
    a.emit(0xA2, 0x1D, 0xBD, 0xF0, 0xA0)          # page-crossing read of newly mapped PRG bank
    emit_mix_a(a)

    # 3. Same-value no-op writes (same CHR bank, same mirroring, same IRQ latch, redundant $E001)
    w_imm(0x8000, 0x04)                           # select R4 (currently 6) — bank_select bit 7 unchanged (apart)
    w_imm(0x8001, 0x06)                           # write same CHR value 6 (apart!)
    w_imm(0xC000, 18)                             # write same IRQ latch 18 (apart!)
    w_imm(0xE001, 0x00)                           # IRQ already enabled (apart!)

    # Page-crossing indexed write to $8000-$FFFF (dummy read at +$00, write at +$100)
    sel_addr, sel_val = mmc3_reg_addr_data(0x8000, 0x06)
    a.emit(0xA2, 0x10)
    a.emit(0xA9, sel_val, 0x9D, 0xF0, (sel_addr >> 8) & 0xFF)

    # 4. Mid-picture CHR bank write (changes patterns — must sync PPU!)
    w_imm(0x8000, 0x00)
    if tqrom:
        # Alternate between CHR ROM (bit 6 clear) and CHR RAM (bit 6 set)
        a.emit(0xA5, 0x00, 0x0A, 0x29, 0x0E)
        a.emit(0xA6, 0x00, 0x8A, 0x29, 0x01)
        a.branch(0xF0, "tq_rom")
        a.emit(0xA5, 0x00, 0x0A, 0x29, 0x06, 0x09, 0x40)
        a.label("tq_rom")
        w_a(0x8001)
    elif txsrom:
        # Flip bit 7 of R0 every frame to switch nametable CIRAM A10 + change CHR bank
        a.emit(0xA5, 0x00, 0x29, 0x01)
        a.branch(0xF0, "tx_lo")
        a.emit(0xA5, 0x00, 0x0A, 0x29, 0x1E, 0x09, 0x80)
        a.jmp("tx_put")
        a.label("tx_lo")
        a.emit(0xA5, 0x00, 0x0A, 0x29, 0x1E)
        a.label("tx_put")
        w_a(0x8001)
        # Also write R2 with bit 7 toggled for $2800/$2C00 nametable slots
        w_imm(0x8000, 0x02)
        a.emit(0xA5, 0x00, 0x4A, 0x29, 0x01)
        a.branch(0xF0, "tx2_lo")
        a.emit(0xA9, 0x84)
        a.jmp("tx2_put")
        a.label("tx2_lo")
        a.emit(0xA9, 0x04)
        a.label("tx2_put")
        w_a(0x8001)
    else:
        a.emit(0xA5, 0x00, 0x0A, 0x29, 0x1E)
        w_a(0x8001)

    # 5. Mirroring-only write ($A000 alternates H/V, plus a same-value repeat right after)
    a.emit(0xA5, 0x00, 0x29, 0x01)
    w_a(0xA000)
    a.emit(0xA5, 0x00, 0x29, 0x01)                # same mirroring again (apart!)
    w_a(0xA000)

    # 6. Board-specific outer register writes (M37, M47, M114, M254)
    if outer_mode == "m37":
        # M37 outer reg at $6000-$7FFF when RAM enabled; test changing and same-value writes
        w_imm(0xA001, 0x80)
        a.emit(0xA5, 0x00, 0x29, 0x07, 0x8D, 0x00, 0x60)  # change outer reg (not apart)
        a.emit(0xA5, 0x00, 0x29, 0x07, 0x8D, 0x00, 0x60)  # same outer reg (apart & keeps_pages!)
        a.emit(0xA2, 0x20, 0xBD, 0xF0, 0x80)
        emit_mix_a(a)
        a.emit(0xA9, 0x00, 0x8D, 0x00, 0x60)      # restore outer bank 0
    elif outer_mode == "m47":
        w_imm(0xA001, 0x80)
        a.emit(0xA5, 0x00, 0x29, 0x01, 0x8D, 0x00, 0x60)
        a.emit(0xA5, 0x00, 0x29, 0x01, 0x8D, 0x00, 0x60)  # same outer reg (apart!)
        a.emit(0xA2, 0x20, 0xBD, 0xF0, 0x80)
        emit_mix_a(a)
        a.emit(0xA9, 0x00, 0x8D, 0x00, 0x60)
    elif remapped_114:
        # M114 outer regs at $6000 (PRG override) and $6001 (CHR outer bit)
        a.emit(0xA5, 0x00, 0x29, 0x01, 0x8D, 0x01, 0x60)
        a.emit(0xA5, 0x00, 0x29, 0x01, 0x8D, 0x01, 0x60)  # same $6001 (apart!)
        a.emit(0xA9, 0x87, 0x8D, 0x00, 0x60)              # enable PRG override (bank 7 -> 8K banks 14,15)
        a.emit(0xA2, 0x20, 0xBD, 0xF0, 0x80)
        emit_mix_a(a)
        a.emit(0xA9, 0x00, 0x8D, 0x00, 0x60)              # restore MMC3 PRG mode
    elif m254:
        # M254 $A001 writes outer reg 0 (RAM XOR mask before $8000)
        w_imm(0xA001, 0x80)
        a.emit(0xAD, 0x00, 0x60)
        emit_mix_a(a)

    # 7. Delay across the IRQ window and write IRQ registers near the moment
    a.emit(0xA2, 0x90)
    a.label("delay_irq")
    a.emit(0xBD, 0xF0, 0x80)                      # page-crossing ROM read in delay loop
    emit_mix_a(a)
    a.emit(0xCA)
    a.branch(0xD0, "delay_irq")

    # On odd frames, cancel IRQ with $E000 mid-picture before second IRQ can fire
    a.emit(0xA5, 0x00, 0x29, 0x01)
    a.branch(0xF0, "skip_cancel")
    w_imm(0xE000, 0x00)
    a.label("skip_cancel")
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)

    # IRQ handler: ack, schedule a second IRQ 28 scanlines later, mix return PC+X into $10 + scroll
    a.label("irq")
    a.emit(0x48, 0x8A, 0x48, 0xBA)                # PHA; TXA; PHA; TSX
    a.emit(0xBD, 0x04, 0x01, 0x5D, 0x01, 0x01)    # return PC lo EOR saved X
    emit_mix_a(a)
    w_imm(0xE000, 0x00)                           # ack/disable IRQ
    a.emit(0xE6, 0x04)                            # INC IRQ count
    a.emit(0xA5, 0x04, 0x29, 0x01)
    a.branch(0xF0, "irq_done")
    w_imm(0xC000, 28)
    w_imm(0xC001, 0x00)
    w_imm(0xE001, 0x00)
    a.label("irq_done")
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)
    a.emit(0x68, 0xAA, 0x68, 0x40)

    last_bank = a.build(8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(1000 + mapper)
    prg = bytearray(rng.getrandbits(8 * prg_kib * 1024).to_bytes(prg_kib * 1024, "little"))
    # Put our code in every fixed-last 8 KiB slot of every 128 KiB outer block so M37/M47 stay valid
    for off in range(8192 - 8192, len(prg), 65536):
        prg[off + 65536 - 8192 : off + 65536] = last_bank
    prg[-8192:] = last_bank
    chr_data = distinct_chr(chr_kib * 1024, seed=2000 + mapper) if chr_kib else b""
    return ines2(
        bytes(prg),
        chr_data,
        mapper=mapper,
        submapper=submapper,
        flags6=1,
        prg_ram_shift=7,
        chr_ram_shift=chr_ram_shift,
    )


def build_vrc4f_rom():
    """Synthetic VRC4f (mapper 23 submapper 1: A0=A0, A1=A1) ROM exercising
    page-crossing ROM/RAM accesses mid-picture, PRG bank & swap writes, CHR
    nibble writes (changing and no-op), 4-way mirroring writes, and both
    scanline-prescaler and cycle-mode VRC4 IRQs."""
    a = Asm(0xE000)
    emit_ppu_init(a, ctrl=0x88)

    # Initial VRC4 banks: CHR slots 0..7 -> banks 0..7, PRG RAM enabled, swap off
    a.emit(0xA9, 0x01, 0x8D, 0x02, 0x90)          # $9002: prg_ram_enable=1, swap=0
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x90)          # $9000: Vertical mirroring
    for slot in range(8):
        base = 0xB000 + (slot // 2) * 0x1000 + (slot & 1) * 2
        a.emit(0xA9, slot, 0x8D, base & 0xFF, base >> 8)
        a.emit(0xA9, 0x00, 0x8D, (base + 1) & 0xFF, (base + 1) >> 8)

    a.label("frame")
    emit_wait_frame(a, "v4")

    # Arm VRC4 IRQ: alternate scanline prescaler mode (even frames) and cycle mode (odd frames)
    a.emit(0xA5, 0x00, 0x29, 0x01)
    a.branch(0xD0, "irq_cycle")
    # Scanline mode: count from $EC (20 scanlines)
    a.emit(0xA9, 0x0C, 0x8D, 0x00, 0xF0)          # latch lo = $C
    a.emit(0xA9, 0x0E, 0x8D, 0x01, 0xF0)          # latch hi = $E
    a.emit(0xA9, 0x02, 0x8D, 0x02, 0xF0)          # E=1, M=0 (scanline), A=0
    a.jmp("irq_armed")
    a.label("irq_cycle")
    # Cycle mode: count from $80 (128 cycles) with A=1 (re-enable on ack)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0xF0)
    a.emit(0xA9, 0x08, 0x8D, 0x01, 0xF0)
    a.emit(0xA9, 0x07, 0x8D, 0x02, 0xF0)          # E=1, M=1 (cycle), A=1
    a.label("irq_armed")

    # 1. Page-crossing indexed ROM & RAM reads/writes mid-picture while VRC4 IRQ runs
    emit_page_cross_accesses(a, write_ram=True)

    # 2. PRG-only bank writes ($8000, $A000, $9002 swap mode toggle) — all apart!
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x8D, 0x00, 0x80)  # PRG bank 0
    a.emit(0xA5, 0x00, 0x18, 0x69, 0x03, 0x29, 0x07, 0x8D, 0x00, 0xA0)  # PRG bank 1
    a.emit(0xA2, 0x1F, 0xBD, 0xF0, 0x80)
    emit_mix_a(a)
    # Toggle PRG swap bit in $9002 (keeps $E000 fixed last bank!)
    a.emit(0xA9, 0x03, 0x8D, 0x02, 0x90)
    a.emit(0xA2, 0x23, 0xBD, 0xF0, 0xC0)          # page-crossing read at $C000 (now prg_bank0!)
    emit_mix_a(a)
    a.emit(0xA9, 0x01, 0x8D, 0x02, 0x90)          # restore swap=0

    # Page-crossing indexed write to $8000 (PRG0 register)
    a.emit(0xA2, 0x10, 0xA5, 0x00, 0x29, 0x07, 0x9D, 0xF0, 0x80)

    # 3. Same-value CHR write (slot 3 lo=3, hi=0 -> apart!)
    a.emit(0xA9, 0x03, 0x8D, 0x02, 0xC0)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0xC0)

    # 4. Changing CHR bank mid-picture (slot 0 lo & hi -> must sync PPU!)
    a.emit(0xA5, 0x00, 0x29, 0x0F, 0x8D, 0x00, 0xB0)
    a.emit(0xA5, 0x00, 0x4A, 0x29, 0x03, 0x8D, 0x01, 0xB0)

    # 5. Mirroring-only write (4-way V/H/1L/1U) + immediate same-value repeat (apart!)
    a.emit(0xA5, 0x00, 0x29, 0x03, 0x8D, 0x00, 0x90)
    a.emit(0xA5, 0x00, 0x29, 0x03, 0x8D, 0x00, 0x90)

    # 6. Delay loop across VRC4 IRQ firing with page-crossing ROM reads
    a.emit(0xA2, 0x90)
    a.label("v4_delay")
    a.emit(0xBD, 0xF0, 0x80)
    emit_mix_a(a)
    a.emit(0xCA)
    a.branch(0xD0, "v4_delay")

    # Disable IRQ before end of frame
    a.emit(0xA9, 0x00, 0x8D, 0x02, 0xF0)
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)

    a.label("irq")
    a.emit(0x48, 0x8A, 0x48, 0xBA)
    a.emit(0xBD, 0x04, 0x01, 0x5D, 0x01, 0x01)
    emit_mix_a(a)
    a.emit(0xE6, 0x04)
    # Ack IRQ via $F003; if cycle mode re-enabled it, turn off after 2 hits to avoid storm
    a.emit(0x8D, 0x03, 0xF0)
    a.emit(0xA5, 0x04, 0x29, 0x01)
    a.branch(0xD0, "v4_irq_keep")
    a.emit(0xA9, 0x00, 0x8D, 0x02, 0xF0)
    a.label("v4_irq_keep")
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)
    a.emit(0x68, 0xAA, 0x68, 0x40)

    last_bank = a.build(8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(2301)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))
    prg[-8192:] = last_bank
    return ines2(bytes(prg), distinct_chr(128 * 1024, seed=2302), mapper=23, submapper=1, flags6=1, prg_ram_shift=7)


def build_vrc2a_rom():
    """Synthetic VRC2a (mapper 22: A0=A1, A1=A0, CHR >> 1, 0 KiB RAM microwire) ROM."""
    a = Asm(0xE000)
    emit_ppu_init(a, ctrl=0x88)

    # Set initial CHR banks (remember VRC2a right-shifts raw by 1, and A0/A1 are swapped!)
    for slot in range(8):
        base = 0xB000 + (slot // 2) * 0x1000 + (slot & 1)
        a.emit(0xA9, (slot * 2) & 0x0F, 0x8D, base & 0xFF, base >> 8)
        a.emit(0xA9, (slot * 2) >> 4, 0x8D, (base + 2) & 0xFF, (base + 2) >> 8)

    a.label("frame")
    emit_wait_frame(a, "v2")

    # Page-crossing ROM reads + microwire $6000-$6FFF reads/writes (prg_ram is empty!)
    emit_page_cross_accesses(a, write_ram=True)
    a.emit(0xA5, 0x00, 0x29, 0x01, 0x8D, 0x00, 0x60)  # write microwire latch
    a.emit(0xAD, 0x00, 0x60)
    emit_mix_a(a)

    # PRG-only writes ($8000, $A000)
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x8D, 0x00, 0x80)
    a.emit(0xA5, 0x00, 0x18, 0x69, 0x02, 0x29, 0x07, 0x8D, 0x00, 0xA0)
    a.emit(0xA2, 0x19, 0xBD, 0xF0, 0x80)
    emit_mix_a(a)

    # VRC2a bit 0 flip on slot 2 lo ($C000) — chr_bank right-shifts by 1, so bank unchanged (apart!)
    a.emit(0xA9, 0x05, 0x8D, 0x00, 0xC0)          # slot 2 was 4 (>>1 = 2); 5 (>>1 = 2) same!
    # Actual CHR change on slot 0 ($B000 lo, $B002 hi)
    a.emit(0xA5, 0x00, 0x0A, 0x29, 0x0E, 0x8D, 0x00, 0xB0)
    # Mirroring change + same-value repeat ($9000 bit 0)
    a.emit(0xA5, 0x00, 0x29, 0x01, 0x8D, 0x00, 0x90)
    a.emit(0xA5, 0x00, 0x29, 0x01, 0x8D, 0x00, 0x90)
    # Extra mid-picture page-crossing reads across the banked PRG windows
    a.emit(0xA2, 0x18)
    a.label("v2_reads")
    a.emit(0xBD, 0xF0, 0x80)
    emit_mix_a(a)
    a.emit(0xCA)
    a.branch(0xD0, "v2_reads")

    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)
    a.label("irq")
    a.emit(0x40)

    last_bank = a.build(8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(2201)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))
    prg[-8192:] = last_bank
    return ines2(bytes(prg), distinct_chr(128 * 1024, seed=2202), mapper=22, submapper=0, flags6=1, prg_ram_shift=0)


def build_n163_rom():
    """Synthetic Namco 163 (mapper 19) ROM: N163 sound writes + $4800 auto-inc reads,
    PRG/CHR/NT writes, $E800 bits 6-7 flip, page-crossing ROM/RAM, and 15-bit up-counter IRQ."""
    a = Asm(0xE000)
    # Map CHR 0..7 and CIRAM nametables ($E0/$E1) + enable WRAM ($F800=$40) BEFORE PPU init
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)
    for slot in range(8):
        addr = 0x8000 + slot * 0x0800
        a.emit(0xA9, slot, 0x8D, addr & 0xFF, addr >> 8)
    for slot, val in enumerate((0xE0, 0xE1, 0xE0, 0xE1)):
        addr = 0xC000 + slot * 0x0800
        a.emit(0xA9, val, 0x8D, addr & 0xFF, addr >> 8)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0xE0)          # PRG0=0, sound enabled (bit 6=0)
    a.emit(0xA9, 0x01, 0x8D, 0x00, 0xE8)          # PRG1=1, CIRAM enabled for CHR (bits 6-7=0)
    a.emit(0xA9, 0x02, 0x8D, 0x00, 0xF0)          # PRG2=2
    a.emit(0xA9, 0x40, 0x8D, 0x00, 0xF8)          # WRAM writable
    emit_ppu_init(a, ctrl=0x88)

    # Program N163 wavetable + channel 7 sound registers via $F800/$4800
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0xF8)          # addr=0, auto-increment
    for b in (0x13, 0x57, 0x9B, 0xDF, 0xFE, 0xDC, 0xBA, 0x98,
              0x76, 0x54, 0x32, 0x10, 0x24, 0x68, 0xAC, 0xE0):
        a.emit(0xA9, b, 0x8D, 0x00, 0x48)
    a.emit(0xA9, 0xF8, 0x8D, 0x00, 0xF8)          # addr=$78 (ch 7), auto-increment
    for b in (0x60, 0x00, 0x0C, 0x00, 0xE0, 0x00, 0x00, 0x0F):
        a.emit(0xA9, b, 0x8D, 0x00, 0x48)
    a.emit(0xA9, 0x40, 0x8D, 0x00, 0xF8)          # re-enable WRAM writes

    a.label("frame")
    emit_wait_frame(a, "n163")

    # Arm 15-bit up-counter IRQ: $7DE0 -> fires in ~543 cycles (mid-picture)
    a.emit(0xA9, 0xE0, 0x8D, 0x00, 0x50)
    a.emit(0xA9, 0xFE, 0x8D, 0x00, 0x58)

    # Page-crossing ROM & RAM reads/writes
    emit_page_cross_accesses(a, write_ram=True)

    # PRG-only writes ($E000, $E800 keeping bits 6-7, $F000) -> apart!
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x8D, 0x00, 0xE0)
    a.emit(0xA5, 0x00, 0x18, 0x69, 0x01, 0x29, 0x07, 0x8D, 0x00, 0xE8)
    a.emit(0xA5, 0x00, 0x18, 0x69, 0x02, 0x29, 0x07, 0x8D, 0x00, 0xF0)

    # Extra page-crossing reads across the IRQ firing moment
    a.emit(0xA2, 0x18)
    a.label("n163_reads")
    a.emit(0xBD, 0xF0, 0x80)
    emit_mix_a(a)
    a.emit(0xCA)
    a.branch(0xD0, "n163_reads")

    # Mid-picture N163 sound write ($F800/$4800) + $4800 auto-inc read (non-apart read!)
    a.emit(0xA9, 0xF8, 0x8D, 0x00, 0xF8)          # addr=$78 auto-inc
    a.emit(0xA5, 0x10, 0x09, 0x20, 0x8D, 0x00, 0x48)  # update freq lo
    a.emit(0xAD, 0x00, 0x48)                      # read $4800 (steps addr!)
    emit_mix_a(a)
    a.emit(0xA9, 0x40, 0x8D, 0x00, 0xF8)          # WRAM writable again

    # Flip $E800 bit 6 (not apart!), then restore
    a.emit(0xA9, 0x41, 0x8D, 0x00, 0xE8)
    a.emit(0xA9, 0x01, 0x8D, 0x00, 0xE8)

    # CHR change ($8000) + same-value repeat ($8800) + NT switch ($C800)
    a.emit(0xA5, 0x00, 0x29, 0x0F, 0x8D, 0x00, 0x80)
    a.emit(0xA9, 0x01, 0x8D, 0x00, 0x88)
    a.emit(0xA5, 0x00, 0x29, 0x01, 0x09, 0xE0, 0x8D, 0x00, 0xC8)

    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)

    a.label("irq")
    a.emit(0x48)
    a.emit(0xE6, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x50, 0x8D, 0x00, 0x58)  # ack + disable IRQ
    a.emit(0xA5, 0x02, 0x45, 0x10, 0x85, 0x10)
    a.emit(0x68, 0x40)

    last_bank = a.build(8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(1901)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))
    prg[-8192:] = last_bank
    return ines2(bytes(prg), distinct_chr(128 * 1024, seed=1902), mapper=19, submapper=0, flags6=1, prg_ram_shift=7)


def build_vrc6a_rom():
    """Synthetic Konami VRC6a (mapper 24) ROM: VRC6 pulse/saw sound writes, PRG/CHR/$B003 mode
    writes, scanline & cycle IRQ writes around firing, and page-crossing ROM/RAM accesses."""
    a = Asm(0xE000)
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)
    a.emit(0xA9, 0x80, 0x8D, 0x03, 0xB0)          # RAM enable, 1K CHR, vertical CIRAM
    for slot in range(4):
        a.emit(0xA9, slot, 0x8D, slot, 0xD0)
        a.emit(0xA9, 4 + slot, 0x8D, slot, 0xE0)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x80)
    a.emit(0xA9, 0x02, 0x8D, 0x00, 0xC0)
    emit_ppu_init(a, ctrl=0x88)

    # Start VRC6 pulse 1 + sawtooth
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x90)
    a.emit(0xA9, 0x3F, 0x8D, 0x00, 0x90)
    a.emit(0xA9, 0x80, 0x8D, 0x01, 0x90, 0x8D, 0x02, 0x90)
    a.emit(0xA9, 0x24, 0x8D, 0x00, 0xB0)
    a.emit(0xA9, 0x70, 0x8D, 0x01, 0xB0)
    a.emit(0xA9, 0x80, 0x8D, 0x02, 0xB0)

    a.label("frame")
    emit_wait_frame(a, "v6")

    # Alternate scanline IRQ and cycle IRQ
    a.emit(0xA5, 0x00, 0x29, 0x01)
    a.branch(0xD0, "v6_cyc")
    a.emit(0xA9, 0xFC, 0x8D, 0x00, 0xF0)          # 4 scanlines
    a.emit(0xA9, 0x02, 0x8D, 0x01, 0xF0)
    a.jmp("v6_work")
    a.label("v6_cyc")
    a.emit(0xA9, 0x40, 0x8D, 0x00, 0xF0)          # 192 cycles
    a.emit(0xA9, 0x06, 0x8D, 0x01, 0xF0)

    a.label("v6_work")
    emit_page_cross_accesses(a, write_ram=True)
    # PRG-only writes ($8000, $C000) -> apart!
    a.emit(0xA5, 0x00, 0x29, 0x03, 0x8D, 0x00, 0x80)
    a.emit(0xA5, 0x00, 0x18, 0x69, 0x01, 0x29, 0x07, 0x8D, 0x00, 0xC0)
    # Mid-picture VRC6 sound writes -> apart!
    a.emit(0xA5, 0x10, 0x09, 0x30, 0x8D, 0x01, 0x90)
    a.emit(0xA5, 0x10, 0x29, 0x3F, 0x8D, 0x00, 0xA0)
    a.emit(0xA5, 0x10, 0x09, 0x50, 0x8D, 0x01, 0xA0)
    a.emit(0xA9, 0x80, 0x8D, 0x02, 0xA0)
    a.emit(0xA5, 0x10, 0x09, 0x40, 0x8D, 0x01, 0xB0)

    # Page-crossing reads across IRQ moment
    a.emit(0xA2, 0x18)
    a.label("v6_reads")
    a.emit(0xBD, 0xF0, 0x80)
    emit_mix_a(a)
    a.emit(0xCA)
    a.branch(0xD0, "v6_reads")

    # CHR change + no-op repeat + $B003 mirroring change + same-value repeat
    a.emit(0xA5, 0x00, 0x29, 0x0F, 0x8D, 0x00, 0xD0)
    a.emit(0xA9, 0x01, 0x8D, 0x01, 0xD0)
    a.emit(0xA5, 0x00, 0x0A, 0x0A, 0x29, 0x0C, 0x09, 0x80)
    a.emit(0x8D, 0x03, 0xB0, 0x8D, 0x03, 0xB0)

    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)

    a.label("irq")
    a.emit(0x48)
    a.emit(0xE6, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x02, 0xF0, 0x8D, 0x01, 0xF0)  # ack + disable
    a.emit(0xA5, 0x02, 0x45, 0x10, 0x85, 0x10)
    a.emit(0x68, 0x40)

    last_bank = a.build(8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(2401)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))
    prg[-8192:] = last_bank
    return ines2(bytes(prg), distinct_chr(128 * 1024, seed=2402), mapper=24, submapper=0, flags6=1, prg_ram_shift=7)


def build_vrc7_rom():
    """Synthetic Konami VRC7a (mapper 85 submapper 2) ROM: OPLL FM sound writes ($9010/$9030),
    PRG/CHR/mirroring writes, scanline & cycle IRQ writes, and page-crossing ROM/RAM accesses."""
    a = Asm(0xE000)
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0xE0)          # RAM enable, vertical
    for slot in range(8):
        addr = 0xA000 + (slot // 2) * 0x1000 + (slot & 1) * 0x10
        a.emit(0xA9, slot, 0x8D, addr & 0xFF, addr >> 8)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x80)
    a.emit(0xA9, 0x01, 0x8D, 0x10, 0x80)
    a.emit(0xA9, 0x02, 0x8D, 0x00, 0x90)
    emit_ppu_init(a, ctrl=0x88)

    # Start VRC7 OPLL channel 0 note
    a.emit(0xA9, 0x30, 0x8D, 0x10, 0x90, 0xA9, 0x10, 0x8D, 0x30, 0x90)
    a.emit(0xA9, 0x10, 0x8D, 0x10, 0x90, 0xA9, 0x90, 0x8D, 0x30, 0x90)
    a.emit(0xA9, 0x20, 0x8D, 0x10, 0x90, 0xA9, 0x15, 0x8D, 0x30, 0x90)

    a.label("frame")
    emit_wait_frame(a, "v7")

    a.emit(0xA5, 0x00, 0x29, 0x01)
    a.branch(0xD0, "v7_cyc")
    a.emit(0xA9, 0xFC, 0x8D, 0x10, 0xE0)          # latch=$FC (4 scanlines)
    a.emit(0xA9, 0x02, 0x8D, 0x00, 0xF0)          # ctrl=enable scanline
    a.jmp("v7_work")
    a.label("v7_cyc")
    a.emit(0xA9, 0x40, 0x8D, 0x10, 0xE0)          # latch=$40 (192 cycles)
    a.emit(0xA9, 0x06, 0x8D, 0x00, 0xF0)          # ctrl=enable cycle

    a.label("v7_work")
    emit_page_cross_accesses(a, write_ram=True)
    # PRG-only writes ($8000, $8010, $9000) -> apart!
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x8D, 0x00, 0x80)
    a.emit(0xA5, 0x00, 0x18, 0x69, 0x01, 0x29, 0x07, 0x8D, 0x10, 0x80)
    a.emit(0xA5, 0x00, 0x18, 0x69, 0x02, 0x29, 0x07, 0x8D, 0x00, 0x90)
    # Mid-picture VRC7 OPLL sound writes ($9010/$9030) -> apart!
    a.emit(0xA9, 0x10, 0x8D, 0x10, 0x90)
    a.emit(0xA5, 0x10, 0x09, 0x40, 0x8D, 0x30, 0x90)
    a.emit(0xA9, 0x20, 0x8D, 0x10, 0x90)
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x09, 0x10, 0x8D, 0x30, 0x90)

    a.emit(0xA2, 0x18)
    a.label("v7_reads")
    a.emit(0xBD, 0xF0, 0x80)
    emit_mix_a(a)
    a.emit(0xCA)
    a.branch(0xD0, "v7_reads")

    # CHR change + no-op repeat + mirroring change + repeat
    a.emit(0xA5, 0x00, 0x29, 0x0F, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x01, 0x8D, 0x10, 0xA0)
    a.emit(0xA5, 0x00, 0x29, 0x03, 0x09, 0x80, 0x8D, 0x00, 0xE0, 0x8D, 0x00, 0xE0)

    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)

    a.label("irq")
    a.emit(0x48)
    a.emit(0xE6, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x10, 0xF0, 0x8D, 0x00, 0xF0)  # ack + disable
    a.emit(0xA5, 0x02, 0x45, 0x10, 0x85, 0x10)
    a.emit(0x68, 0x40)

    last_bank = a.build(8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(8501)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))
    prg[-8192:] = last_bank
    return ines2(bytes(prg), distinct_chr(128 * 1024, seed=8502), mapper=85, submapper=2, flags6=1, prg_ram_shift=7)


def build_sunsoft4_rom(dual=False):
    """Synthetic Sunsoft 4 (mapper 68 sub 0) or Sunsoft 4 Dual (mapper 68 sub 1) ROM:
    PRG/CHR/CHR-nametable/mirroring writes, page-crossing ROM/RAM, and dual licence writes."""
    a = Asm(0xE000)
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0xE0)          # vertical CIRAM
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x80)
    a.emit(0xA9, 0x01, 0x8D, 0x00, 0x90)
    a.emit(0xA9, 0x02, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x03, 0x8D, 0x00, 0xB0)
    a.emit(0xA9, 0x04, 0x8D, 0x00, 0xC0)
    a.emit(0xA9, 0x05, 0x8D, 0x00, 0xD0)
    a.emit(0xA9, 0x18, 0x8D, 0x00, 0xF0)          # RAM enable + internal ROM
    emit_ppu_init(a, ctrl=0x88)

    a.label("frame")
    emit_wait_frame(a, "s4")

    emit_page_cross_accesses(a, write_ram=True)
    # PRG-only writes ($F000 keeping RAM enabled + internal ROM) -> apart!
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x09, 0x18, 0x8D, 0x00, 0xF0)

    if dual:
        # Disable RAM & select expansion cartridge ($F000 = $00), start licence via $6000 write
        a.emit(0xA9, 0x00, 0x8D, 0x00, 0xF0)
        a.emit(0x8D, 0x00, 0x60)                  # starts licence (105 units -> NOT apart!)
        a.emit(0xA2, 0x25, 0xBD, 0xF0, 0x80)      # read expansion ROM!
        emit_mix_a(a)
        a.emit(0xA9, 0x18, 0x8D, 0x00, 0xF0)      # back to internal ROM + RAM

    a.emit(0xA2, 0x18)
    a.label("s4_reads")
    a.emit(0xBD, 0xF0, 0x80)
    emit_mix_a(a)
    a.emit(0xCA)
    a.branch(0xD0, "s4_reads")

    # CHR change + same-value repeat + CHR nametable toggle & mirroring
    a.emit(0xA5, 0x00, 0x29, 0x0F, 0x8D, 0x00, 0x80)
    a.emit(0xA9, 0x01, 0x8D, 0x00, 0x90)
    a.emit(0xA5, 0x00, 0x29, 0x03, 0x09, 0x10, 0x8D, 0x00, 0xE0)  # CHR nametables on
    a.emit(0xA5, 0x00, 0x29, 0x03, 0x8D, 0x00, 0xE0, 0x8D, 0x00, 0xE0)  # back to CIRAM + repeat

    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)
    a.label("irq")
    a.emit(0x40)

    last_bank = a.build(8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(6802 if dual else 6801)
    prg_size = 144 * 1024 if dual else 128 * 1024
    prg = bytearray(rng.getrandbits(8 * prg_size).to_bytes(prg_size, "little"))
    # Fixed $E000-$FFFF bank is bank 15 (0x1E000..0x20000) in both 128K and 144K dual layouts
    prg[0x1E000:0x20000] = last_bank
    chr_data = distinct_chr(256 * 1024, seed=6803)
    return ines2(bytes(prg), chr_data, mapper=68, submapper=(1 if dual else 0), flags6=1, prg_ram_shift=7)


def build_fme7_rom(four_screen=False):
    """Synthetic Sunsoft FME-7 / 5B (mapper 69) ROM: SSG audio ($C000/$E000), banked $6000-$7FFF
    PRG RAM/ROM switching, PRG/CHR/mirroring writes (including no-ops), 16-bit down-counter IRQ,
    and page-crossing ROM/RAM accesses."""
    a = Asm(0xE000)
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)
    for slot in range(8):
        a.emit(0xA9, slot, 0x8D, 0x00, 0x80, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x08, 0x8D, 0x00, 0x80, 0xA9, 0xC0, 0x8D, 0x00, 0xA0)  # $6000 = RAM bank 0
    a.emit(0xA9, 0x09, 0x8D, 0x00, 0x80, 0xA9, 0x00, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x0A, 0x8D, 0x00, 0x80, 0xA9, 0x01, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x0B, 0x8D, 0x00, 0x80, 0xA9, 0x02, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x0C, 0x8D, 0x00, 0x80, 0xA9, 0x00, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x0D, 0x8D, 0x00, 0x80, 0xA9, 0x00, 0x8D, 0x00, 0xA0)
    emit_ppu_init(a, ctrl=0x88)

    # Start Sunsoft 5B SSG tones A & B + envelope
    for reg, val in ((0, 0x80), (1, 0x01), (2, 0x40), (3, 0x02), (7, 0x3C),
                     (8, 0x0E), (9, 0x10), (11, 0x60), (12, 0x00), (13, 0x0E)):
        a.emit(0xA9, reg, 0x8D, 0x00, 0xC0, 0xA9, val, 0x8D, 0x00, 0xE0)

    a.label("frame")
    emit_wait_frame(a, "fme")

    # Arm 16-bit down-counter IRQ: $01B0 (432 cycles)
    a.emit(0xA9, 0x0D, 0x8D, 0x00, 0x80, 0xA9, 0x00, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x0E, 0x8D, 0x00, 0x80, 0xA9, 0xB0, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x0F, 0x8D, 0x00, 0x80, 0xA9, 0x01, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x0D, 0x8D, 0x00, 0x80, 0xA9, 0x81, 0x8D, 0x00, 0xA0)

    # Page-crossing accesses in banked PRG RAM and ROM
    emit_page_cross_accesses(a, write_ram=True)

    # Switch $6000-$7FFF to PRG ROM bank, read via page-cross, then switch back to banked RAM
    a.emit(0xA9, 0x08, 0x8D, 0x00, 0x80)
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x8D, 0x00, 0xA0)  # ROM at $6000
    a.emit(0xA2, 0x21, 0xBD, 0xF0, 0x60)
    emit_mix_a(a)
    a.emit(0xA5, 0x00, 0x29, 0x03, 0x09, 0xC0, 0x8D, 0x00, 0xA0)  # RAM bank 0..3 at $6000

    # PRG-only writes (commands 9, 10, 11) -> apart!
    a.emit(0xA9, 0x09, 0x8D, 0x00, 0x80, 0xA5, 0x00, 0x29, 0x07, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x0A, 0x8D, 0x00, 0x80, 0xA5, 0x00, 0x18, 0x69, 0x01, 0x29, 0x07, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x0B, 0x8D, 0x00, 0x80, 0xA5, 0x00, 0x18, 0x69, 0x02, 0x29, 0x07, 0x8D, 0x00, 0xA0)

    # Mid-picture Sunsoft 5B SSG sound writes ($C000/$E000) -> apart + keeps_pages!
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0xC0, 0xA5, 0x10, 0x09, 0x40, 0x8D, 0x00, 0xE0)
    a.emit(0xA9, 0x0D, 0x8D, 0x00, 0xC0, 0xA9, 0x0E, 0x8D, 0x00, 0xE0)

    # Page-crossing reads across IRQ moment
    a.emit(0xA2, 0x18)
    a.label("fme_reads")
    a.emit(0xBD, 0xF0, 0x80)
    emit_mix_a(a)
    a.emit(0xCA)
    a.branch(0xD0, "fme_reads")

    # CHR change (cmd 0) + same-value repeat (cmd 1 = 1 -> apart!) + mirroring change & repeat (cmd 12)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x80, 0xA5, 0x00, 0x29, 0x0F, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x01, 0x8D, 0x00, 0x80, 0xA9, 0x01, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x0C, 0x8D, 0x00, 0x80, 0xA5, 0x00, 0x29, 0x03, 0x8D, 0x00, 0xA0, 0x8D, 0x00, 0xA0)

    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)

    a.label("irq")
    a.emit(0x48)
    a.emit(0xE6, 0x02)
    # Ack + disable IRQ, then repeat $00 to test no-op command 13 write (apart!)
    a.emit(0xA9, 0x0D, 0x8D, 0x00, 0x80, 0xA9, 0x00, 0x8D, 0x00, 0xA0, 0x8D, 0x00, 0xA0)
    a.emit(0xA5, 0x02, 0x45, 0x10, 0x85, 0x10)
    a.emit(0x68, 0x40)

    last_bank = a.build(8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(6902 if four_screen else 6901)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))
    prg[-8192:] = last_bank
    return ines2(
        bytes(prg),
        distinct_chr(128 * 1024, seed=6903),
        mapper=69,
        submapper=0,
        flags6=(9 if four_screen else 1),
        prg_ram_shift=9,
    )


def build_fcg_lz_rom(battery=False):
    """Bandai LZ93D50 (mapper 16, submapper 5) ROM exercising PRG/CHR/mirroring
    writes (changing and no-op), 16-bit down-counter IRQ with latch reload,
    page-crossing ROM reads and register writes, optional EEPROM ($800D/$6000),
    and APU sound."""
    a = Asm(origin=0xC000)
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)  # SEI; CLD; LDX #$FF; TXS
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20)  # PPU off
    a.emit(0xA9, 0x40, 0x8D, 0x17, 0x40)  # disable APU frame IRQ
    a.emit(0xA9, 0x00, 0x8D, 0x0A, 0x80)  # $800A = 0 (IRQ off)
    a.emit(0x85, 0x00, 0x85, 0x01, 0x85, 0x02, 0x85, 0x03, 0x85, 0x04)

    # Wait 2 vblanks
    a.emit(0x2C, 0x02, 0x20)
    a.label("vb1")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x10, "vb1")
    a.label("vb2")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x10, "vb2")

    # Palette
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    for c in (0x0F, 0x16, 0x27, 0x30, 0x0F, 0x12, 0x22, 0x32, 0x0F, 0x1A, 0x2A, 0x3A, 0x0F, 0x15, 0x25, 0x35):
        a.emit(0xA9, c, 0x8D, 0x07, 0x20)

    # Fill nametable 0 ($2000) with tile 1 and nametable 1 ($2400) with tile 2
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    a.emit(0xA0, 0x04, 0xA2, 0x00, 0xA9, 0x01)
    a.label("nt0")
    a.emit(0x8D, 0x07, 0x20, 0xCA)
    a.branch(0xD0, "nt0")
    a.emit(0x88)
    a.branch(0xD0, "nt0")

    a.emit(0xA9, 0x24, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    a.emit(0xA0, 0x04, 0xA2, 0x00, 0xA9, 0x02)
    a.label("nt1")
    a.emit(0x8D, 0x07, 0x20, 0xCA)
    a.branch(0xD0, "nt1")
    a.emit(0x88)
    a.branch(0xD0, "nt1")

    # Initial CHR banks 0..7
    for r in range(8):
        a.emit(0xA9, r, 0x8D, r, 0x80)
    a.emit(0xA9, 0x00, 0x8D, 0x08, 0x80, 0x8D, 0x09, 0x80)

    # APU pulse 1 + triangle
    a.emit(0xA9, 0x05, 0x8D, 0x15, 0x40)
    a.emit(0xA9, 0xBF, 0x8D, 0x00, 0x40)
    a.emit(0xA9, 0x90, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.emit(0xA9, 0xFF, 0x8D, 0x08, 0x40)
    a.emit(0xA9, 0x70, 0x8D, 0x0A, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x0B, 0x40)

    # Enable PPU + NMI + IRQ
    a.emit(0xA9, 0x00, 0x8D, 0x05, 0x20, 0x8D, 0x05, 0x20)
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x20)
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)
    a.emit(0x58)  # CLI

    # Main loop
    a.label("main")
    a.emit(0xA5, 0x01)
    a.branch(0xF0, "main")
    a.emit(0xA9, 0x00, 0x85, 0x01)

    # Delay ~5000 cycles from NMI so subsequent accesses happen mid-picture across IRQ
    a.emit(0xA0, 0x10)
    a.label("dly_o")
    a.emit(0xA2, 0x3E)
    a.label("dly_i")
    a.emit(0xCA)
    a.branch(0xD0, "dly_i")
    a.emit(0x88)
    a.branch(0xD0, "dly_o")

    # Switch PRG bank $8008 (apart)
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x8D, 0x08, 0x80)
    # No-op mirroring write $8009 (same as NMI set) and no-op CHR write $8001 (apart)
    a.emit(0xA5, 0x00, 0x29, 0x03, 0x8D, 0x09, 0x80)
    a.emit(0xA5, 0x00, 0x18, 0x69, 0x01, 0x29, 0x7F, 0x8D, 0x01, 0x80)
    # No-op latch low write $800B (apart)
    a.emit(0xA5, 0x04, 0x8D, 0x0B, 0x80)

    # Page-crossing indexed ROM reads ($80F0 + X crosses $80FF -> $8100) across IRQ moment
    a.emit(0xA2, 0x20)
    a.label("rom_loop")
    a.emit(0xBD, 0xF0, 0x80)  # LDA $80F0,X (opcode.BD)
    a.emit(0x45, 0x03, 0x85, 0x03)
    a.emit(0xCA)
    a.branch(0xD0, "rom_loop")

    # Page-crossing indexed writes (STA $80F0,X with X=$18 -> $8108 PRG bank, apart!)
    a.emit(0xA2, 0x18)
    a.emit(0xA5, 0x03, 0x29, 0x07)
    a.emit(0x9D, 0xF0, 0x80)  # STA $80F0,X (opcode.9D -> $8108)
    a.emit(0x9D, 0xF0, 0x80)
    a.emit(0x9D, 0xF0, 0x80)
    a.emit(0x9D, 0xF0, 0x80)

    if battery:
        # Drive EEPROM lines ($800D -> vram write, apart on non-4-screen)
        a.emit(0xA2, 0x1D)
        a.emit(0xA9, 0x40, 0x9D, 0xF0, 0x80)  # $810D = 0x40
        a.emit(0xA9, 0x60, 0x8D, 0x0D, 0x80)  # SCL high, SDA high
        a.emit(0xA9, 0x20, 0x8D, 0x0D, 0x80)  # START condition (SDA fall while SCL high)
        a.emit(0xA9, 0xE0, 0x8D, 0x0D, 0x80)  # release SDA
        # Read $6000 (EEPROM status, NOT apart -> syncs and must match single cycles!)
        a.emit(0xAD, 0x00, 0x60, 0x45, 0x03, 0x85, 0x03)

    # Update APU pulse pitch from frame ^ checksum
    a.emit(0xA5, 0x03, 0x09, 0x40, 0x8D, 0x02, 0x40)
    a.jmp("main")

    # NMI: bump frame, set CHR/mirroring, arm LZ93D50 IRQ (~4352 cycles -> mid-frame)
    a.label("nmi")
    a.emit(0x48, 0xE6, 0x00, 0xA9, 0x01, 0x85, 0x01)
    a.emit(0xA5, 0x00, 0x0A, 0x0A, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x20)
    # CHR banks 0..3 vary by frame
    a.emit(0xA5, 0x00, 0x29, 0x7F, 0x8D, 0x00, 0x80)
    a.emit(0xA5, 0x00, 0x18, 0x69, 0x01, 0x29, 0x7F, 0x8D, 0x01, 0x80)
    a.emit(0xA5, 0x00, 0x29, 0x03, 0x8D, 0x09, 0x80)
    # Arm IRQ: disable, set latch = $1500 + ((frame & 7) << 4) (~5400 cycles -> mid-frame), enable
    a.emit(0xA9, 0x00, 0x8D, 0x0A, 0x80)
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x0A, 0x0A, 0x0A, 0x0A, 0x85, 0x04, 0x8D, 0x0B, 0x80)
    a.emit(0xA9, 0x15, 0x8D, 0x0C, 0x80)
    a.emit(0xA9, 0x01, 0x8D, 0x0A, 0x80)
    a.emit(0x68, 0x40)

    # IRQ: ack & disable, switch CHR bank 0 mid-frame (visible split), then no-op CHR write
    a.label("irq")
    a.emit(0x48)
    a.emit(0xA9, 0x00, 0x8D, 0x0A, 0x80)
    a.emit(0xA5, 0x00, 0x18, 0x69, 0x05, 0x29, 0x7F, 0x8D, 0x00, 0x80)
    a.emit(0x8D, 0x00, 0x80)  # no-op CHR write (apart!)
    a.emit(0xE6, 0x02)
    a.emit(0x68, 0x40)

    last_bank = a.build(size=16384, nmi_label="nmi", irq_label="irq")
    rng = random.Random(1602 if battery else 1601)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))
    prg[-16384:] = last_bank
    return ines2(
        bytes(prg),
        distinct_chr(128 * 1024, seed=1603),
        mapper=16,
        submapper=5,
        flags6=(3 if battery else 1),
        prg_ram_shift=0,
    )


def build_fcg_jump2_rom():
    """Bandai Jump2 (mapper 153) ROM with 512 KiB PRG ROM, 8 KiB CHR RAM and
    8 KiB PRG RAM: exercises outer PRG bank ($8000, apart since plain_chr),
    $6000-$7FFF PRG RAM reads/writes (keeps_pages), mirroring, IRQ and APU."""
    a = Asm(origin=0xC000)
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20)
    a.emit(0xA9, 0x40, 0x8D, 0x17, 0x40)  # disable APU frame IRQ
    a.emit(0xA9, 0x00, 0x8D, 0x0A, 0x80)  # IRQ off
    a.emit(0xA9, 0x20, 0x8D, 0x0D, 0x80)  # enable PRG RAM at $6000-$7FFF
    a.emit(0xA9, 0x00, 0x85, 0x00, 0x85, 0x01, 0x85, 0x02, 0x85, 0x03)

    # Wait 2 vblanks
    a.emit(0x2C, 0x02, 0x20)
    a.label("vb1")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x10, "vb1")
    a.label("vb2")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x10, "vb2")

    # Initialize first 1 KiB of CHR RAM with distinct tile patterns
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA0, 0x04, 0xA2, 0x00)
    a.label("chr_init")
    a.emit(0x8A, 0x49, 0xA5, 0x09, 0x81, 0x8D, 0x07, 0x20, 0xCA)
    a.branch(0xD0, "chr_init")
    a.emit(0x88)
    a.branch(0xD0, "chr_init")

    # Palette
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    for c in (0x0F, 0x11, 0x21, 0x31, 0x0F, 0x16, 0x26, 0x36):
        a.emit(0xA9, c, 0x8D, 0x07, 0x20)

    # Nametables 0 and 1 with distinct tiles
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    a.emit(0xA0, 0x04, 0xA2, 0x00, 0xA9, 0x01)
    a.label("nt0")
    a.emit(0x8D, 0x07, 0x20, 0xCA)
    a.branch(0xD0, "nt0")
    a.emit(0x88)
    a.branch(0xD0, "nt0")

    a.emit(0xA9, 0x24, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    a.emit(0xA0, 0x04, 0xA2, 0x00, 0xA9, 0x03)
    a.label("nt1")
    a.emit(0x8D, 0x07, 0x20, 0xCA)
    a.branch(0xD0, "nt1")
    a.emit(0x88)
    a.branch(0xD0, "nt1")

    # APU pulse 1
    a.emit(0xA9, 0x01, 0x8D, 0x15, 0x40)
    a.emit(0xA9, 0xBF, 0x8D, 0x00, 0x40)
    a.emit(0xA9, 0xA0, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)

    a.emit(0xA9, 0x00, 0x8D, 0x05, 0x20, 0x8D, 0x05, 0x20)
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x20)
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)
    a.emit(0x58)

    a.label("main")
    a.emit(0xA5, 0x01)
    a.branch(0xF0, "main")
    a.emit(0xA9, 0x00, 0x85, 0x01)

    # Delay ~5000 cycles from NMI so subsequent accesses happen mid-picture across IRQ
    a.emit(0xA0, 0x10)
    a.label("dly_o")
    a.emit(0xA2, 0x3E)
    a.label("dly_i")
    a.emit(0xCA)
    a.branch(0xD0, "dly_i")
    a.emit(0x88)
    a.branch(0xD0, "dly_o")

    # Switch outer PRG bank ($8000, bit 0; apart because plain_chr) and inner ($8008)
    a.emit(0xA5, 0x00, 0x29, 0x01, 0x8D, 0x00, 0x80)
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x8D, 0x08, 0x80)
    # No-op mirroring write $8009 (apart)
    a.emit(0xA5, 0x00, 0x29, 0x03, 0x8D, 0x09, 0x80)

    # Page-crossing PRG ROM reads + PRG RAM writes ($60F0,X, keeps_pages) + PRG RAM reads
    a.emit(0xA2, 0x20)
    a.label("rw_loop")
    a.emit(0xBD, 0xF0, 0x80)  # LDA $80F0,X (opcode.BD, ROM)
    a.emit(0x9D, 0xF0, 0x60)  # STA $60F0,X (opcode.9D, PRG RAM, keeps_pages)
    a.emit(0xBD, 0xF0, 0x60)  # LDA $60F0,X (opcode.BD, PRG RAM, apart read)
    a.emit(0x45, 0x03, 0x85, 0x03)
    a.emit(0xCA)
    a.branch(0xD0, "rw_loop")

    a.emit(0xA5, 0x03, 0x09, 0x40, 0x8D, 0x02, 0x40)
    a.jmp("main")

    a.label("nmi")
    a.emit(0x48, 0xE6, 0x00, 0xA9, 0x01, 0x85, 0x01)
    a.emit(0xA5, 0x00, 0x0A, 0x0A, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x20)
    a.emit(0xA5, 0x00, 0x29, 0x03, 0x8D, 0x09, 0x80)
    a.emit(0xA9, 0x00, 0x8D, 0x0A, 0x80)
    a.emit(0xA9, 0x80, 0x8D, 0x0B, 0x80)
    a.emit(0xA9, 0x15, 0x8D, 0x0C, 0x80)
    a.emit(0xA9, 0x01, 0x8D, 0x0A, 0x80)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x48)
    a.emit(0xA9, 0x00, 0x8D, 0x0A, 0x80)
    # Flip mirroring mid-frame so split is visible
    a.emit(0xA5, 0x00, 0x49, 0x03, 0x29, 0x03, 0x8D, 0x09, 0x80)
    a.emit(0xE6, 0x02)
    a.emit(0x68, 0x40)

    fixed_bank = a.build(size=16384, nmi_label="nmi", irq_label="irq")
    rng = random.Random(15301)
    prg = bytearray(rng.getrandbits(8 * 512 * 1024).to_bytes(512 * 1024, "little"))
    # Place fixed code bank at both bank 15 (outer 0) and bank 31 (outer 1)
    prg[15 * 16384 : 16 * 16384] = fixed_bank
    prg[31 * 16384 : 32 * 16384] = fixed_bank
    return ines2(
        bytes(prg),
        b"",
        mapper=153,
        submapper=0,
        flags6=1,
        prg_ram_shift=7,
        chr_ram_shift=7,
    )


def build_latch_m152_rom():
    """Mapper 152 (Latch): 16 KiB PRG switch + 8 KiB CHR + 1-screen mirroring bit 7
    with bus conflicts at $8000-$FFFF, plus $6000-$7FFF PRG RAM (keeps_pages)."""
    a = Asm(origin=0xC000)
    emit_ppu_init(a, ctrl=0x88)

    a.label("frame")
    emit_wait_frame(a, "l152")
    emit_page_cross_accesses(a, write_ram=True)

    # Mirroring (bit 7) + CHR (bits 3..0) from frame; PRG (bits 6..4) cycles with CHR & mirror kept same!
    # Identity table at $FE00..$FEFF avoids bus conflicts for STA $FE00,X.
    # Step 1: set CHR = frame & 7, mirror = (frame & 1) << 7, PRG = 0
    a.emit(0xA5, 0x00, 0x29, 0x01, 0x4A, 0x6A, 0x85, 0x12)  # $12 = (frame & 1) << 7 (via LSR; ROR)
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x05, 0x12, 0x85, 0x13)  # $13 = mirror | chr
    a.emit(0xA6, 0x13, 0x9D, 0x00, 0xFE)  # change CHR/mirror (not apart)
    a.emit(0x9D, 0x00, 0xFE)              # repeat same (apart!)

    # Step 2: PRG-only bank switches (bits 6..4 = 1..7, keeping CHR + mirror unchanged -> apart!)
    a.emit(0xA0, 0x10)
    a.label("prg_loop")
    a.emit(0x98, 0x05, 0x13, 0xAA, 0x9D, 0x00, 0xFE)  # PRG-only switch (apart!)
    a.emit(0xA2, 0x27, 0xBD, 0xF0, 0x80)              # page-crossing ROM read from switched bank
    emit_mix_a(a)
    a.emit(0x98, 0x18, 0x69, 0x10, 0xA8, 0xC0, 0x80)
    a.branch(0xD0, "prg_loop")

    # More mid-picture page-crossing reads
    a.emit(0xA2, 0x18)
    a.label("rd_loop")
    a.emit(0xBD, 0xF0, 0x80)
    emit_mix_a(a)
    a.emit(0xCA)
    a.branch(0xD0, "rd_loop")

    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)
    a.label("irq")
    a.emit(0x40)

    last_bank = bytearray(a.build(size=16384, nmi_label="nmi", irq_label="irq"))
    last_bank[0x3E00:0x3F00] = bytes(range(256))
    rng = random.Random(15201)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))
    prg[-16384:] = last_bank
    return ines2(bytes(prg), distinct_chr(128 * 1024, seed=15202), mapper=152, flags6=1, prg_ram_shift=7)


def build_latch_m113_rom():
    """Mapper 113 (Latch at $4100): 32 KiB PRG switch, 8 KiB CHR, H/V mirroring bit 7,
    and $6000-$7FFF PRG RAM (keeps_pages)."""
    a = Asm(origin=0xE000)
    emit_ppu_init(a, ctrl=0x88)

    a.label("frame")
    emit_wait_frame(a, "l113")
    emit_page_cross_accesses(a, write_ram=True)

    # Set mirroring (bit 7) + CHR (bits 2..0)
    a.emit(0xA5, 0x00, 0x29, 0x01, 0x4A, 0x6A, 0x85, 0x12)
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x05, 0x12, 0x85, 0x13)
    a.emit(0x8D, 0x00, 0x41)  # change CHR/mirror
    a.emit(0x8D, 0x00, 0x41)  # no-op repeat (apart!)

    # PRG-only 32 KiB switches (bits 5..3 = 0..3 -> $00, $08, $10, $18; apart!)
    for prg_bits in (0x08, 0x10, 0x18, 0x00):
        a.emit(0xA5, 0x13, 0x09, prg_bits, 0x8D, 0x00, 0x41)
        a.emit(0xA2, 0x27, 0xBD, 0xF0, 0x80)
        emit_mix_a(a)

    a.emit(0xA2, 0x18)
    a.label("rd113")
    a.emit(0xBD, 0xF0, 0x80)
    emit_mix_a(a)
    a.emit(0xCA)
    a.branch(0xD0, "rd113")
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)
    a.label("irq")
    a.emit(0x40)

    code_bank = a.build(size=8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(11301)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))
    # Place identical code at $E000-$FFFF of every 32 KiB PRG bank (4 banks)
    for b in range(4):
        prg[b * 32768 + 24576 : (b + 1) * 32768] = code_bank
    return ines2(bytes(prg), distinct_chr(128 * 1024, seed=11302), mapper=113, flags6=1, prg_ram_shift=7)


def build_latch_m184_rom():
    """Mapper 184 (Latch at $6000-$7FFF): 4 KiB lower + 4 KiB upper CHR banks, fixed 32 KiB PRG."""
    a = Asm(origin=0x8000)
    emit_ppu_init(a, ctrl=0x88)

    a.label("frame")
    emit_wait_frame(a, "l184")
    emit_page_cross_accesses(a, write_ram=False)

    # Lower 4K = frame & 7, upper 4K = 4 + ((frame >> 1) & 3)
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x85, 0x12)
    a.emit(0xA5, 0x00, 0x4A, 0x29, 0x03, 0x0A, 0x0A, 0x0A, 0x0A, 0x05, 0x12)
    a.emit(0xA2, 0x20, 0x9D, 0xF0, 0x60)  # page-crossing latch write to $6110 (changes CHR)
    a.emit(0x9D, 0xF0, 0x60)              # page-crossing no-op latch write (apart!)

    a.emit(0xA2, 0x18)
    a.label("rd184")
    a.emit(0xBD, 0xF0, 0x80)
    emit_mix_a(a)
    a.emit(0xCA)
    a.branch(0xD0, "rd184")
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)
    a.label("irq")
    a.emit(0x40)

    prg = a.build(size=32768, nmi_label="nmi", irq_label="irq")
    return ines2(prg, distinct_chr(32 * 1024, seed=18401), mapper=184, flags6=1, prg_ram_shift=0)


def build_latch_m96_rom():
    """Mapper 96 (Oeka Kids): PPU-address-driven 4 KiB CHR RAM banking (`latch_ppu_addr` / `aux`),
    bus-conflict latch at $8000-$FFFF for 32 KiB PRG + outer CHR bit 2, and $6000-$7FFF PRG RAM."""
    a = Asm(origin=0xE000)
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20)
    a.emit(0xA9, 0x40, 0x8D, 0x17, 0x40)
    a.emit(0xA9, 0x01, 0x8D, 0x15, 0x40, 0xA9, 0xBF, 0x8D, 0x00, 0x40)
    a.emit(0xA9, 0x00, 0xA2, 0x18)
    a.label("z96")
    a.emit(0x95, 0x00, 0xCA)
    a.branch(0xD0, "z96")
    a.emit(0xA9, 0x5D, 0x85, 0x10)
    for lbl in ("v1", "v2"):
        a.label(lbl)
        a.emit(0x2C, 0x02, 0x20)
        a.branch(0x10, lbl)

    # Init distinct opaque tiles in all 4 quadrant banks of outer=0 (plus bank 3 sprite tile 1)
    # and bank 4 + bank 7 of outer=1 so both outer CHR halves render visibly and hit sprite 0.
    for outer, tag in ((0x00, "o0"), (0x04, "o1")):
        a.emit(0xA2, outer, 0x8A, 0x9D, 0x00, 0xFE)
        for q in range(4):
            a.emit(0xA9, 0x20 + q, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)  # latch aux = q
            a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
            a.emit(0xA0, 0x04, 0xA2, 0x00)
            lbl = f"c96_{tag}_{q}"
            a.label(lbl)
            a.emit(0x8A, 0x49, (q * 53 + outer * 7 + 0x35) & 0xFF, 0x09, 0x81, 0x8D, 0x07, 0x20, 0xCA)
            a.branch(0xD0, lbl)
            a.emit(0x88)
            a.branch(0xD0, lbl)
        # Solid tile 1 at $1010-$101F (bank outer | 3) for sprite 0 hit
        a.emit(0xA9, 0x10, 0x8D, 0x06, 0x20, 0xA9, 0x10, 0x8D, 0x06, 0x20)
        a.emit(0xA2, 0x10, 0xA9, 0xFF)
        s_lbl = f"s96_{tag}"
        a.label(s_lbl)
        a.emit(0x8D, 0x07, 0x20, 0xCA)
        a.branch(0xD0, s_lbl)

    a.emit(0xA2, 0x00, 0x8A, 0x9D, 0x00, 0xFE)
    # Palette + nametable 0 + OAM sprite 0
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    for c in (0x0F, 0x16, 0x26, 0x30, 0x0F, 0x12, 0x22, 0x32,
              0x0F, 0x1A, 0x2A, 0x3A, 0x0F, 0x14, 0x24, 0x34,
              0x0F, 0x11, 0x21, 0x31):
        a.emit(0xA9, c, 0x8D, 0x07, 0x20)
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    a.emit(0xA2, 0x04, 0xA0, 0x00)
    a.label("nt96")
    a.emit(0x98, 0x29, 0x3F, 0x09, 0x01, 0x8D, 0x07, 0x20, 0xC8)
    a.branch(0xD0, "nt96")
    a.emit(0xCA)
    a.branch(0xD0, "nt96")
    a.emit(0xA2, 0x00, 0xA9, 0xFF)
    a.label("oam96")
    a.emit(0x9D, 0x00, 0x02, 0xE8)
    a.branch(0xD0, "oam96")
    a.emit(0xA9, 40, 0x8D, 0x00, 0x02, 0xA9, 1, 0x8D, 0x01, 0x02)
    a.emit(0xA9, 0, 0x8D, 0x02, 0x02, 0xA9, 32, 0x8D, 0x03, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x88, 0x8D, 0x00, 0x20, 0xA9, 0x1E, 0x8D, 0x01, 0x20, 0x58)

    a.label("frame")
    emit_wait_frame(a, "l96")
    emit_page_cross_accesses(a, write_ram=True)

    # Outer CHR bit 2 toggles every other frame (not apart), then PRG-only bits 1..0 switch mid-picture (apart!)
    a.emit(0xA5, 0x00, 0x29, 0x01, 0x0A, 0x0A, 0x85, 0x12)  # outer = (frame & 1) << 2
    a.emit(0xA6, 0x12, 0x8A, 0x9D, 0x00, 0xFE)              # outer switch (may change bit 2)
    for prg_b in (1, 2, 3, 0):
        a.emit(0xA5, 0x12, 0x09, prg_b, 0xAA, 0x9D, 0x00, 0xFE)  # PRG-only switch (apart, commutes with aux!)
        a.emit(0xA2, 0x27, 0xBD, 0xF0, 0x80)
        emit_mix_a(a)

    a.emit(0xA2, 0x18)
    a.label("rd96")
    a.emit(0xBD, 0xF0, 0x80)
    emit_mix_a(a)
    a.emit(0xCA)
    a.branch(0xD0, "rd96")
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)
    a.label("irq")
    a.emit(0x40)

    code_bank = bytearray(a.build(size=8192, nmi_label="nmi", irq_label="irq"))
    code_bank[0x1E00:0x1F00] = bytes(range(256))
    rng = random.Random(9601)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))
    for b in range(4):
        prg[b * 32768 + 24576 : (b + 1) * 32768] = code_bank
    return ines2(bytes(prg), b"", mapper=96, flags6=1, prg_ram_shift=7, chr_ram_shift=9)


def build_mmc5_rom():
    """Synthetic MMC5 (mapper 5) ROM: $6000-$7FFF PRG RAM writes/reads (with locks $5102/$5103
    and bank switching $5113), $8000-$FFF9 page-crossing ROM reads, $FFFA NMI vector boundary,
    $5204 scanline IRQ mid-picture, $5205/$5206 multiplier, nametable/fill-mode/CHR switching,
    and MMC5 expansion pulse 1 & 2 audio ($5000-$5015) compared."""
    a = Asm(origin=0xE000)
    # Configure MMC5 before PPU init: PRG mode 3 (8K), CHR mode 3 (1K), unlock PRG RAM, vertical NT
    a.emit(0xA9, 0x03, 0x8D, 0x00, 0x51, 0x8D, 0x01, 0x51)  # $5100=3, $5101=3
    a.emit(0xA9, 0x02, 0x8D, 0x02, 0x51, 0xA9, 0x01, 0x8D, 0x03, 0x51)  # PRG RAM unlock
    a.emit(0xA9, 0x02, 0x8D, 0x04, 0x51)  # ExRAM mode 2 (ordinary RAM)
    a.emit(0xA9, 0x44, 0x8D, 0x05, 0x51)  # vertical mirroring
    a.emit(0xA9, 0x00, 0x8D, 0x13, 0x51)  # $6000 = PRG RAM bank 0
    a.emit(0xA9, 0x80, 0x8D, 0x14, 0x51)  # $8000 = ROM bank 0
    a.emit(0xA9, 0x81, 0x8D, 0x15, 0x51)  # $A000 = ROM bank 1
    a.emit(0xA9, 0x82, 0x8D, 0x16, 0x51)  # $C000 = ROM bank 2
    for i in range(8):
        a.emit(0xA9, i, 0x8D, 0x20 + i, 0x51)
    for i in range(4):
        a.emit(0xA9, i, 0x8D, 0x28 + i, 0x51)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x52, 0x8D, 0x04, 0x52, 0x8D, 0x10, 0x50)  # split off, IRQ off, PCM off
    # Start MMC5 pulse 1 & 2 audio
    a.emit(0xA9, 0x03, 0x8D, 0x15, 0x50)
    a.emit(0xA9, 0xBF, 0x8D, 0x00, 0x50, 0xA9, 0x90, 0x8D, 0x02, 0x50, 0xA9, 0x08, 0x8D, 0x03, 0x50)
    a.emit(0xA9, 0x7F, 0x8D, 0x04, 0x50, 0xA9, 0xC0, 0x8D, 0x06, 0x50, 0xA9, 0x08, 0x8D, 0x07, 0x50)

    emit_ppu_init(a, ctrl=0x88)

    a.label("frame")
    emit_wait_frame(a, "m5")

    # Arm MMC5 scanline IRQ at scanline 48 (fires mid-picture during apart reads/writes!)
    a.emit(0xAD, 0x04, 0x52)  # clear any pending flag first
    a.emit(0xA9, 48, 0x8D, 0x03, 0x52)
    a.emit(0xA9, 0x80, 0x8D, 0x04, 0x52)

    # Page-crossing ROM reads ($80F0/$A0F0, apart) + PRG RAM writes/reads ($60F0, apart + keeps_pages)
    emit_page_cross_accesses(a, write_ram=True)

    # Switch PRG ROM bank ($5114) and PRG RAM chip ($5113 bit 2 -> 0 or 4 in 16 KiB PRG RAM)
    a.emit(0xA5, 0x00, 0x29, 0x07, 0x09, 0x80, 0x8D, 0x14, 0x51)
    a.emit(0xA5, 0x00, 0x29, 0x01, 0x0A, 0x0A, 0x8D, 0x13, 0x51)

    # Loop 24 page-crossing ROM reads + PRG RAM writes right across scanline 48 IRQ
    a.emit(0xA2, 0x18)
    a.label("m5_loop")
    a.emit(0xBD, 0xF0, 0x80)  # LDA $80F0,X (apart ROM read)
    a.emit(0x9D, 0xF0, 0x60)  # STA $60F0,X (apart + keeps_pages RAM write)
    a.emit(0xBD, 0xF0, 0x60)  # LDA $60F0,X (apart RAM read)
    emit_mix_a(a)
    a.emit(0xCA)
    a.branch(0xD0, "m5_loop")

    # Exercise PRG RAM write-protect lock + apart write while locked, then re-unlock
    a.emit(0xA9, 0x00, 0x8D, 0x02, 0x51)
    a.emit(0xA2, 0x15, 0xA9, 0xAA, 0x9D, 0xF0, 0x60)  # locked RAM write (still apart!)
    a.emit(0xA9, 0x02, 0x8D, 0x02, 0x51)

    # Exercise hardware multiplier ($5205/$5206, below $6000 -> syncs) & MMC5 pulse pitch ($5002)
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x52, 0xA5, 0x00, 0x09, 0x13, 0x8D, 0x06, 0x52)
    a.emit(0xAD, 0x05, 0x52)
    emit_mix_a(a)
    a.emit(0xAD, 0x06, 0x52)
    emit_mix_a(a)
    a.emit(0xA5, 0x10, 0x09, 0x40, 0x8D, 0x02, 0x50)

    # Vary CHR bank 0 ($5120) and nametable mapping ($5105: vertical $44 vs horizontal $50)
    a.emit(0xA5, 0x00, 0x29, 0x0F, 0x8D, 0x20, 0x51)
    a.emit(0xA5, 0x00, 0x29, 0x01)
    a.branch(0xF0, "m5_nt_v")
    a.emit(0xA9, 0x50, 0x8D, 0x05, 0x51)
    a.jmp("m5_nt_done")
    a.label("m5_nt_v")
    a.emit(0xA9, 0x44, 0x8D, 0x05, 0x51)
    a.label("m5_nt_done")
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)

    a.label("irq")
    a.emit(0x48)
    a.emit(0xAD, 0x04, 0x52)  # read $5204 to acknowledge scanline IRQ
    a.emit(0xA9, 0x00, 0x8D, 0x04, 0x52)  # disable scanline IRQ until next frame
    a.emit(0xA5, 0x00, 0x18, 0x69, 0x05, 0x29, 0x7F, 0x8D, 0x20, 0x51)  # mid-frame CHR split
    a.emit(0xE6, 0x02)
    a.emit(0x68, 0x40)

    last_bank = a.build(size=8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(5001)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))
    prg[-8192:] = last_bank
    return ines2(bytes(prg), distinct_chr(128 * 1024, seed=5002), mapper=5, flags6=1, prg_ram_shift=8)


def build_mmc1multi_rom():
    """Synthetic Mmc1Multi (mapper 1, submapper 5: SEROM/SHROM fixed 32 KiB PRG) ROM
    exercising apart reads across $8000-$FFFF PRG ROM and $6000-$7FFF PRG RAM, alongside
    MMC1 5-bit serial writes (CHR 4K banks, mirroring, PRG register) and APU sound."""
    a = Asm(origin=0x8000)
    # Initialize MMC1 control = $1E (4 KiB CHR, vertical mirroring) so NT0 & NT1 fill distinctly
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x80)
    a.emit(0xA9, 0x1E)
    for _ in range(5):
        a.emit(0x8D, 0x00, 0x80, 0x4A)
    emit_ppu_init(a, ctrl=0x88)

    a.label("frame")
    emit_wait_frame(a, "m1m")
    emit_page_cross_accesses(a, write_ram=True)

    # Serial write to $8000: control = 0x1C | (frame & 3) (4 KiB CHR mode + cycling mirroring)
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x80)  # reset shift register
    a.emit(0xA5, 0x00, 0x29, 0x03, 0x09, 0x1C)
    for _ in range(5):
        a.emit(0x8D, 0x00, 0x80, 0x4A)
    # Serial write to $A000: CHR bank 0 = frame & 7
    a.emit(0xA5, 0x00, 0x29, 0x07)
    for _ in range(5):
        a.emit(0x8D, 0x00, 0xA0, 0x4A)
    # Serial write to $C000: CHR bank 1 = (frame + 1) & 7
    a.emit(0xA5, 0x00, 0x18, 0x69, 0x01, 0x29, 0x07)
    for _ in range(5):
        a.emit(0x8D, 0x00, 0xC0, 0x4A)
    # Serial write to $E000: PRG bank register = frame & 0x0F (PRG RAM stays enabled; PRG fixed on M1Fixed)
    a.emit(0xA5, 0x00, 0x29, 0x0F)
    for _ in range(5):
        a.emit(0x8D, 0x00, 0xE0, 0x4A)

    # Page-crossing ROM and PRG RAM reads mid-picture (all apart!) + PRG RAM writes
    a.emit(0xA2, 0x18)
    a.label("m1m_loop")
    a.emit(0xBD, 0xF0, 0x80)  # LDA $80F0,X (apart ROM read)
    a.emit(0x9D, 0xF0, 0x60)  # STA $60F0,X (PRG RAM write)
    a.emit(0xBD, 0xF0, 0x60)  # LDA $60F0,X (apart PRG RAM read)
    emit_mix_a(a)
    a.emit(0xCA)
    a.branch(0xD0, "m1m_loop")
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)
    a.label("irq")
    a.emit(0x40)

    prg = a.build(size=32768, nmi_label="nmi", irq_label="irq")
    return ines2(prg, distinct_chr(32 * 1024, seed=10501), mapper=1, submapper=5, flags6=1, prg_ram_shift=7)


def parse_coverage(path):
    cov = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(None, 1)
            if len(parts) == 2 and parts[1].isdigit():
                cov[parts[0]] = int(parts[1])
    return cov


class ApartMoreTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def path(self, name):
        return os.path.join(self.folder, name)

    def write(self, name, content):
        p = self.path(name)
        mode = "wb" if isinstance(content, (bytes, bytearray)) else "w"
        with open(p, mode) as f:
            f.write(content)
        return p

    def run_mode(self, rom_path, name, *options):
        state = self.path(name + ".state")
        wav = self.path(name + ".wav")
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

    def check_both(self, rom_bytes, tag, frames=16, *extra, min_pictures=4):
        rom_path = self.write(tag + ".nes", rom_bytes)
        cov_path = self.path(tag + ".cov")
        fast = self.run_mode(rom_path, tag + "_fast", "--frames", str(frames), *extra)
        slow = self.run_mode(rom_path, tag + "_slow", "--coverage", cov_path, "--frames", str(frames), *extra)
        self.assertEqual(fast[1], slow[1], f"console state diverged ({tag}, {extra})")
        self.assertEqual(fast[2], slow[2], f"audio diverged ({tag}, {extra})")
        self.assertEqual(fast[0], slow[0], f"video hashes diverged ({tag}, {extra})")
        if min_pictures is not None:
            pictures = {part for part in fast[0].split() if part.startswith(b"sha256=")}
            self.assertGreater(len(pictures), min_pictures, f"pictures did not vary ({tag})")
        return parse_coverage(cov_path)

    def test_txsrom_apart(self):
        rom = build_mmc3_family_rom(118, prg_kib=128, chr_kib=128, txsrom=True)
        cov = self.check_both(rom, "txsrom", frames=16)
        self.assertGreater(cov.get("int.irq", 0), 10)
        self.assertGreater(cov.get("opcode.BD", 0), 100)
        self.assertGreater(cov.get("opcode.9D", 0), 10)

    def test_mmc3x_tqrom_apart(self):
        rom = build_mmc3_family_rom(119, prg_kib=128, chr_kib=64, chr_ram_shift=7, tqrom=True)
        cov = self.check_both(rom, "mmc3x_tqrom", frames=24)
        self.assertGreater(cov.get("int.irq", 0), 10)
        self.assertGreater(cov.get("opcode.BD", 0), 100)

    def test_mmc3x_outer_and_remapped_apart(self):
        cases = [
            ("mmc3x_m37", dict(mapper=37, prg_kib=256, chr_kib=256, outer_mode="m37")),
            ("mmc3x_m47", dict(mapper=47, prg_kib=256, chr_kib=256, outer_mode="m47")),
            ("mmc3x_m114", dict(mapper=114, prg_kib=128, chr_kib=128, remapped_114=True)),
            ("mmc3x_m254", dict(mapper=254, prg_kib=128, chr_kib=128, m254=True)),
        ]
        for tag, kwargs in cases:
            with self.subTest(tag=tag):
                rom = build_mmc3_family_rom(**kwargs)
                cov = self.check_both(rom, tag, frames=14)
                self.assertGreater(cov.get("int.irq", 0), 5, f"expected IRQs in {tag}")
                self.assertGreater(cov.get("opcode.BD", 0), 50, f"expected page-crossing reads in {tag}")

    def test_vrc24_apart(self):
        cov4 = self.check_both(build_vrc4f_rom(), "vrc4f", frames=16)
        self.assertGreater(cov4.get("int.irq", 0), 10)
        self.assertGreater(cov4.get("opcode.BD", 0), 100)
        self.assertGreater(cov4.get("opcode.9D", 0), 10)
        cov2 = self.check_both(build_vrc2a_rom(), "vrc2a", frames=14)
        self.assertGreater(cov2.get("opcode.BD", 0), 50)
        self.assertGreater(cov2.get("opcode.9D", 0), 10)

    def test_ntbank_apart(self):
        cases = [
            ("n163", build_n163_rom(), True),
            ("vrc6a", build_vrc6a_rom(), True),
            ("vrc7a", build_vrc7_rom(), True),
            ("sunsoft4", build_sunsoft4_rom(dual=False), False),
            ("sunsoft4_dual", build_sunsoft4_rom(dual=True), False),
        ]
        for tag, rom, has_irq in cases:
            with self.subTest(tag=tag):
                cov = self.check_both(rom, tag, frames=14)
                if has_irq:
                    self.assertGreater(cov.get("int.irq", 0), 8, f"expected IRQs in {tag}")
                self.assertGreater(cov.get("opcode.BD", 0), 100, f"expected page-crossing reads in {tag}")
                self.assertGreater(cov.get("opcode.9D", 0), 10, f"expected page-crossing writes in {tag}")

    def test_fme7_apart(self):
        for tag, fs in (("fme7", False), ("fme7_fourscreen", True)):
            with self.subTest(tag=tag):
                cov = self.check_both(build_fme7_rom(four_screen=fs), tag, frames=14)
                self.assertGreater(cov.get("int.irq", 0), 8, f"expected IRQs in {tag}")
                self.assertGreater(cov.get("opcode.BD", 0), 100, f"expected page-crossing reads in {tag}")
                self.assertGreater(cov.get("opcode.9D", 0), 10, f"expected page-crossing writes in {tag}")

    def test_fcg_apart(self):
        cases = [
            ("fcg_lz", build_fcg_lz_rom(battery=False)),
            ("fcg_lz_eeprom", build_fcg_lz_rom(battery=True)),
            ("fcg_jump2", build_fcg_jump2_rom()),
        ]
        for tag, rom in cases:
            with self.subTest(tag=tag):
                cov = self.check_both(rom, tag, frames=16)
                self.assertGreater(cov.get("int.irq", 0), 8, f"expected IRQs in {tag}")
                self.assertGreater(cov.get("opcode.BD", 0), 100, f"expected page-crossing reads in {tag}")
                self.assertGreater(cov.get("opcode.9D", 0), 10, f"expected page-crossing writes in {tag}")

    def test_latch_apart(self):
        cases = [
            ("latch_m152", build_latch_m152_rom(), 14),
            ("latch_m113", build_latch_m113_rom(), 14),
            ("latch_m184", build_latch_m184_rom(), 14),
            ("latch_m96", build_latch_m96_rom(), 20),
        ]
        for tag, rom, frames in cases:
            with self.subTest(tag=tag):
                cov = self.check_both(rom, tag, frames=frames)
                self.assertGreater(cov.get("opcode.BD", 0), 100, f"expected page-crossing reads in {tag}")
                self.assertGreater(cov.get("opcode.9D", 0), 10, f"expected page-crossing writes in {tag}")

    def test_mmc5_apart(self):
        cov = self.check_both(build_mmc5_rom(), "mmc5", frames=16)
        self.assertGreater(cov.get("int.irq", 0), 8)
        self.assertGreater(cov.get("opcode.BD", 0), 100)
        self.assertGreater(cov.get("opcode.9D", 0), 10)

    def test_mmc1multi_apart(self):
        cov = self.check_both(build_mmc1multi_rom(), "mmc1multi", frames=14)
        self.assertGreater(cov.get("opcode.BD", 0), 100)
        self.assertGreater(cov.get("opcode.9D", 0), 10)


if __name__ == "__main__":
    unittest.main()
