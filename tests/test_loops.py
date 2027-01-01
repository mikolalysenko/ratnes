"""Blocks vs single-cycle (`--coverage`) comparison tests for the CPU loop
speed-ups in `crates/cpu/src/{block,stir}.rt`:

1. Both delay loops (`DEY; BNE -3` and `DEX; BNE -3`) from every starting count
   0..255 (including 0) and nested delay loops;
2. Both delay loops placed across every page-border alignment (`$xxFD`, `$xxFE`,
   `$xxFF`), which `stir::delay` must not take;
3. Delay loops cut short by an MMC3 scanline IRQ, by a VBlank NMI across all
   cycle phases, and by a sprite-0 `$2002` poll;
4. The adding loop (`LDA y; ADC x; STA x; JMP back`) across all carry/overflow
   combinations, with the decimal-mode flag (`SED`) set, and with `x == y`;
5. Multi-jump waiting loops of 2 to 9 backward jumps, both without and with
   reads of `$2002` (including reads on every jump, on one jump per cycle, and
   before the loop), plus loops that change a byte only every 5th round.

https://www.nesdev.org/wiki/Instruction_reference
https://www.nesdev.org/wiki/Status_flags
https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS
https://www.nesdev.org/wiki/MMC3#IRQ_Specifics
"""

import os
import tempfile
import unittest

from harness import ines, ratnes


class Asm:
    """Tiny two-pass 6502 assembler for synthetic test ROMs."""

    def __init__(self, origin=0x8000):
        self.origin = origin
        self.buf = bytearray()
        self.labels = {}
        self.fixups = []

    def pc(self):
        return self.origin + len(self.buf)

    def align_page(self, offset=0):
        rem = self.pc() & 0xFF
        pad = (offset - rem) & 0xFF
        if pad != 0:
            self.buf.extend(b"\xEA" * pad)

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

    def lda_abs_lo_hi(self, table_label, reg_x=True):
        self.emit(0xBD if reg_x else 0xB9)
        self.fixups.append(("abs", len(self.buf), table_label))
        self.emit(0, 0)

    def emit_addr_lo(self, target):
        self.fixups.append(("lo", len(self.buf), target))
        self.emit(0)

    def emit_addr_hi(self, target):
        self.fixups.append(("hi", len(self.buf), target))
        self.emit(0)

    def build(self, size=16384, nmi_label=None, irq_label=None):
        for kind, pos, target in self.fixups:
            addr = self.labels[target]
            if kind == "rel":
                delta = addr - (self.origin + pos + 1)
                assert -128 <= delta <= 127, f"branch to {target} out of range: {delta}"
                self.buf[pos] = delta & 0xFF
            elif kind == "abs":
                self.buf[pos] = addr & 0xFF
                self.buf[pos + 1] = (addr >> 8) & 0xFF
            elif kind == "lo":
                self.buf[pos] = addr & 0xFF
            elif kind == "hi":
                self.buf[pos] = (addr >> 8) & 0xFF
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


def solid_chr(size=8192):
    chr_data = bytearray(size)
    for half in range(0, size, 4096):
        chr_data[half + 0x10 : half + 0x20] = b"\xFF" * 16
    return bytes(chr_data)


def emit_common_setup(a, spr0_y=98, ctrl=0x80):
    """PPU warm-up, distinct palettes, solid nametable band at spr0_y, OAM with
    sprite 0, pulse 1 audio enabled, and rendering on."""
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)          # SEI; CLD; LDX #$FF; TXS
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20)          # STA $2000
    a.emit(0x8D, 0x01, 0x20)                      # STA $2001
    a.emit(0xA9, 0x40, 0x8D, 0x17, 0x40)          # disable APU frame IRQ
    a.emit(0xA9, 0x01, 0x8D, 0x15, 0x40)          # enable pulse 1
    a.emit(0xA9, 0xBF, 0x8D, 0x00, 0x40)          # pulse 1 constant volume
    a.emit(0xA9, 0x00)
    for zp in (0x00, 0x01, 0x02, 0x03, 0x04, 0x10, 0x11, 0x12, 0x20, 0x21, 0x22, 0x30, 0x31):
        a.emit(0x85, zp)

    for lbl in ("vbl1", "vbl2"):
        a.label(lbl)
        a.emit(0x2C, 0x02, 0x20)                  # BIT $2002
        a.branch(0x10, lbl)                       # BPL lbl

    # Palettes at $3F00..$3F1F
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    bg_pal = (0x0F, 0x16, 0x26, 0x2A, 0x0F, 0x12, 0x22, 0x32) * 2
    spr_pal = (0x0F, 0x11, 0x21, 0x30, 0x0F, 0x15, 0x25, 0x35) * 2
    for c in bg_pal + spr_pal:
        a.emit(0xA9, c, 0x8D, 0x07, 0x20)

    # Clear nametables $2000..$27FF, then write a repeating non-uniform tile
    # pattern across the top 4 rows so both X and Y scroll shifts change pixels.
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    a.emit(0xA2, 0x08, 0xA0, 0x00, 0xA9, 0x00)
    a.label("clr_nt")
    a.emit(0x8D, 0x07, 0x20, 0xC8)
    a.branch(0xD0, "clr_nt")
    a.emit(0xCA)
    a.branch(0xD0, "clr_nt")

    for base_nt, lbl in ((0x2000, "pat_a"), (0x2400, "pat_b")):
        a.emit(0xA9, (base_nt >> 8) & 0xFF, 0x8D, 0x06, 0x20)
        a.emit(0xA9, 0x40, 0x8D, 0x06, 0x20)
        a.emit(0xA2, 0x80)
        a.label(lbl)
        a.emit(0x8A, 0x29, 0x01, 0x8D, 0x07, 0x20, 0xCA)
        a.branch(0xD0, lbl)

    # Solid tile 1 rows covering spr0_y in both nametables
    row = (spr0_y + 1) // 8
    off = row * 32
    for base_nt, lbl in ((0x2000, "row_a"), (0x2400, "row_b")):
        addr = base_nt + off
        a.emit(0xA9, (addr >> 8) & 0xFF, 0x8D, 0x06, 0x20)
        a.emit(0xA9, addr & 0xFF, 0x8D, 0x06, 0x20)
        a.emit(0xA2, 0x40, 0xA9, 0x01)
        a.label(lbl)
        a.emit(0x8D, 0x07, 0x20, 0xCA)
        a.branch(0xD0, lbl)

    # Clear OAM shadow $0200..$02FF -> $FF
    a.emit(0xA2, 0x00, 0xA9, 0xFF)
    a.label("clr_oam")
    a.emit(0x9D, 0x00, 0x02, 0xE8)
    a.branch(0xD0, "clr_oam")

    # Sprite 0
    a.emit(0xA9, spr0_y, 0x8D, 0x00, 0x02)
    a.emit(0xA9, 1, 0x8D, 0x01, 0x02)
    a.emit(0xA9, 0, 0x8D, 0x02, 0x02)
    a.emit(0xA9, 48, 0x8D, 0x03, 0x02)

    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, ctrl, 0x8D, 0x00, 0x20)
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)


def parse_coverage(path):
    counts = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            if len(parts) == 2 and parts[1].isdigit():
                counts[parts[0]] = int(parts[1])
    return counts


def delay_all_counts_and_nested_rom():
    """Exercises `DEY; BNE -3` and `DEX; BNE -3` from every starting count
    0..255 (with alternating incoming carry/registers), followed by nested
    delay loops (`DEY` inside `DEX`, `DEX` inside `DEY`, and 3-deep)."""
    a = Asm(0x8000)
    emit_common_setup(a, spr0_y=98, ctrl=0x00)

    a.label("sweep")
    # --- Phase 1: DEY; BNE -3 for every count 0, 1, ..., 255 ---
    a.emit(0xA9, 0x00, 0x85, 0x02)                # $02 = 0
    a.align_page()
    a.label("all_dey")
    a.emit(0xA5, 0x02, 0x4A)                      # LDA $02; LSR A (sets C from bit 0)
    a.emit(0xA5, 0x02, 0x49, 0x5A, 0xAA)          # LDA $02; EOR #$5A; TAX
    a.emit(0xA4, 0x02)                            # LDY $02
    a.label("dey_inner")
    a.emit(0x88)                                  # DEY
    a.branch(0xD0, "dey_inner")                   # BNE dey_inner ($FD)
    assert (a.labels["dey_inner"] + 3) // 256 == a.labels["dey_inner"] // 256
    # Fold resulting P, Y, X, A into $10..$12
    a.emit(0x08, 0x68, 0x45, 0x10, 0x85, 0x10)    # PHP; PLA; EOR $10; STA $10
    a.emit(0x98, 0x45, 0x11, 0x85, 0x11)          # TYA; EOR $11; STA $11
    a.emit(0x8A, 0x45, 0x12, 0x85, 0x12)          # TXA; EOR $12; STA $12
    a.emit(0xA5, 0x02, 0x29, 0x07)                # every 8 counts update scroll & pulse 1
    a.branch(0xD0, "dey_next")
    a.emit(0xE6, 0x04)                            # step X scroll by 1 px (breaks 16-px tile period)
    a.emit(0xA5, 0x10, 0x09, 0x25, 0x8D, 0x02, 0x40, 0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.emit(0x2C, 0x02, 0x20, 0xA5, 0x04, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)
    a.label("dey_next")
    a.emit(0xE6, 0x02)                            # INC $02
    a.branch(0xD0, "all_dey")

    # --- Phase 2: DEX; BNE -3 for every count 0, 1, ..., 255 ---
    a.emit(0xA9, 0x00, 0x85, 0x02)                # $02 = 0
    a.align_page()
    a.label("all_dex")
    a.emit(0xA5, 0x02, 0x4A)                      # LSR A (sets C from bit 0)
    a.emit(0xA5, 0x02, 0x49, 0xA5, 0xA8)          # LDA $02; EOR #$A5; TAY
    a.emit(0xA6, 0x02)                            # LDX $02
    a.label("dex_inner")
    a.emit(0xCA)                                  # DEX
    a.branch(0xD0, "dex_inner")                   # BNE dex_inner ($FD)
    assert (a.labels["dex_inner"] + 3) // 256 == a.labels["dex_inner"] // 256
    a.emit(0x08, 0x68, 0x45, 0x10, 0x85, 0x10)
    a.emit(0x8A, 0x45, 0x11, 0x85, 0x11)
    a.emit(0x98, 0x45, 0x12, 0x85, 0x12)
    a.emit(0xA5, 0x02, 0x29, 0x07)
    a.branch(0xD0, "dex_next")
    a.emit(0xE6, 0x04)
    a.emit(0xA5, 0x10, 0x09, 0x25, 0x8D, 0x02, 0x40, 0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.emit(0x2C, 0x02, 0x20, 0xA5, 0x04, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)
    a.label("dex_next")
    a.emit(0xE6, 0x02)
    a.branch(0xD0, "all_dex")

    # --- Phase 3: Nested delay loops ---
    a.align_page()
    # 3a. Outer DEX around inner DEY (from 0)
    a.emit(0xA2, 0x0A)
    a.label("nest1_out")
    a.emit(0xA0, 0x00)
    a.label("nest1_in")
    a.emit(0x88)
    a.branch(0xD0, "nest1_in")
    a.emit(0xCA)
    a.branch(0xD0, "nest1_out")
    a.emit(0x08, 0x68, 0x45, 0x10, 0x85, 0x10)

    # 3b. Outer DEY around inner DEX (from 0)
    a.emit(0xA0, 0x0A)
    a.label("nest2_out")
    a.emit(0xA2, 0x00)
    a.label("nest2_in")
    a.emit(0xCA)
    a.branch(0xD0, "nest2_in")
    a.emit(0x88)
    a.branch(0xD0, "nest2_out")
    a.emit(0x08, 0x68, 0x45, 0x11, 0x85, 0x11)

    # 3c. 3-deep nested delay loop
    a.emit(0xA9, 0x03, 0x85, 0x03)
    a.label("nest3_a")
    a.emit(0xA2, 0x08)
    a.label("nest3_b")
    a.emit(0xA0, 0x30)
    a.label("nest3_c")
    a.emit(0x88)
    a.branch(0xD0, "nest3_c")
    a.emit(0xCA)
    a.branch(0xD0, "nest3_b")
    a.emit(0xC6, 0x03)
    a.branch(0xD0, "nest3_a")
    a.emit(0x08, 0x68, 0x45, 0x12, 0x85, 0x12)

    # Mark a completed full sweep, move sprite 0, update scroll/audio
    a.emit(0xE6, 0x00)
    a.emit(0xA5, 0x00, 0x0A, 0x0A, 0x18, 0x69, 0x20, 0x8D, 0x03, 0x02)
    a.label("wait_vbl")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x10, "wait_vbl")
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA5, 0x10, 0x45, 0x00, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x09, 0x22, 0x8D, 0x02, 0x40, 0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.jmp("sweep")

    a.label("nmi")
    a.emit(0x40)
    a.label("irq")
    a.emit(0x40)
    return ines(a.build(16384, nmi_label="nmi", irq_label="irq"), solid_chr(), mapper=0, flags6=1)


def delay_page_border_rom():
    """Places both `DEY; BNE -3` and `DEX; BNE -3` at all three page-border
    alignments (`$xxFD`, `$xxFE`, `$xxFF`) where `(pc + 3) / 256 != pc / 256`.
    Writes a mid-frame scroll split immediately afterwards so any 1-cycle timing
    mismatch shifts the scanline split and frame hash."""
    a = Asm(0x8000)
    emit_common_setup(a, spr0_y=98, ctrl=0x80)

    a.label("frame")
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, "frame")
    a.emit(0x85, 0x01)

    # Move sprite 0 X and update scroll from accumulated hashes
    a.emit(0xAD, 0x03, 0x02, 0x18, 0x69, 0x09, 0x8D, 0x03, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0x2C, 0x02, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20, 0x8D, 0x05, 0x20)

    # Pick count from table indexed by frame counter mod 8 (covers 0, 1, 2, 5, 17, 64, 150, 255)
    a.emit(0xA5, 0x00, 0x29, 0x07, 0xAA)
    a.lda_abs_lo_hi("counts")
    a.emit(0x85, 0x02)                            # $02 = count

    # Call all 6 page-crossing delay subroutines
    for name in ("dey_fd", "dey_fe", "dey_ff", "dex_fd", "dex_fe", "dex_ff"):
        a.jsr(name)
        a.emit(0x08, 0x68, 0x45, 0x10, 0x85, 0x10)

    # Mid-frame scroll split (sensitive to exact cycle count!) and pulse 1
    a.emit(0x2C, 0x02, 0x20)
    a.emit(0xA5, 0x00, 0x0A, 0x0A, 0x45, 0x10, 0x8D, 0x05, 0x20)
    a.emit(0xA9, 0x00, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x10, 0x09, 0x20, 0x8D, 0x02, 0x40, 0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.jmp("frame")

    a.label("counts")
    a.emit(0, 1, 2, 5, 17, 64, 150, 255)

    for op_name, op_byte, ld_op in (("dey", 0x88, 0xA4), ("dex", 0xCA, 0xA6)):
        for off_name, off in (("fd", 0xFD), ("fe", 0xFE), ("ff", 0xFF)):
            sub = f"{op_name}_{off_name}"
            loop = f"{sub}_loop"
            # Place LDY/LDX $02 right before the target page offset so the 3-byte loop lands at `off`
            a.align_page((off - 2) & 0xFF)
            a.label(sub)
            a.emit(ld_op, 0x02)                   # 2 bytes: ends right at `off`
            a.label(loop)
            assert (a.pc() & 0xFF) == off, f"{loop} at {a.pc():04X}, expected low {off:02X}"
            assert (a.pc() + 3) // 256 != a.pc() // 256
            a.emit(op_byte)
            a.branch(0xD0, loop)
            a.emit(0x60)                          # RTS

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)
    a.label("irq")
    a.emit(0x40)
    return ines(a.build(16384, nmi_label="nmi", irq_label="irq"), solid_chr(), mapper=0, flags6=1)


def delay_cut_short_rom():
    """MMC3 (mapper 4, 128 KiB PRG, 64 KiB CHR) exercising `DEY; BNE -3` and
    `DEX; BNE -3` cut short by:
    1. MMC3 scanline IRQs firing mid-delay,
    2. Sprite-0 `$2002` polling (status_until budget stops mid-delay),
    3. VBlank NMI cutting short an active delay loop across every cycle phase."""
    a = Asm(0xE000)
    emit_common_setup(a, spr0_y=120, ctrl=0x88)
    for reg, val in ((0, 0), (1, 2), (2, 4), (3, 5), (4, 6), (5, 7)):
        a.emit(0xA9, reg, 0x8D, 0x00, 0x80)
        a.emit(0xA9, val, 0x8D, 0x01, 0x80)
    a.emit(0xA9, 32, 0x8D, 0x00, 0xC0)            # MMC3 IRQ latch = 32 scanlines
    a.emit(0x8D, 0x01, 0xC0)
    a.emit(0x8D, 0x01, 0xE0)                      # IRQ enable
    a.emit(0x58)                                  # CLI

    a.label("frame_top")
    a.emit(0xA9, 0x00, 0x85, 0x04)                # $04 = 0 (not in VBlank-cut delay)
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, "frame_top")
    a.emit(0x85, 0x01)

    # VBlank setup: OAM DMA, reset scroll, re-arm MMC3 IRQ for scanline 32
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xAD, 0x03, 0x02, 0x18, 0x69, 0x03, 0x29, 0x3F, 0x09, 0x20, 0x8D, 0x03, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x00, 0x8D, 0x05, 0x20, 0x8D, 0x05, 0x20)
    a.emit(0xA9, 32, 0x8D, 0x00, 0xC0, 0x8D, 0x01, 0xC0, 0x8D, 0x01, 0xE0)
    a.emit(0x58)

    # Wait for pre-render to clear sprite 0 hit
    a.label("wait_clr")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x70, "wait_clr")

    # Part 1: Run long DEY; BNE and DEX; BNE right across scanlines ~0..80 so MMC3 IRQs cut them short
    a.align_page()
    a.emit(0xA2, 0x03)
    a.label("irq_dey_out")
    a.emit(0xA0, 0x00)
    a.label("irq_dey_in")
    a.emit(0x88)
    a.branch(0xD0, "irq_dey_in")                  # cut short by MMC3 IRQ!
    a.emit(0xCA)
    a.branch(0xD0, "irq_dey_out")

    a.emit(0xA0, 0x03)
    a.label("irq_dex_out")
    a.emit(0xA2, 0x00)
    a.label("irq_dex_in")
    a.emit(0xCA)
    a.branch(0xD0, "irq_dex_in")                  # cut short by MMC3 IRQ!
    a.emit(0x88)
    a.branch(0xD0, "irq_dex_out")

    # Disable MMC3 IRQ before sprite-0 poll so Part 2 & 3 isolate sprite-0 & VBlank cutoffs
    a.emit(0x8D, 0x00, 0xE0)                      # MMC3 IRQ disable

    # Part 2: Sprite-0 $2002 poll containing an inner delay loop (cut short by status_until at spr0!)
    # Prime polling quickly (3+ reads within 64 cycles) then poll with inner DEY/DEX delay
    a.emit(0x2C, 0x02, 0x20, 0x2C, 0x02, 0x20, 0x2C, 0x02, 0x20)
    a.emit(0xA5, 0x00, 0x29, 0x01)
    a.branch(0xF0, "go_spr0_dey")
    a.jmp("spr0_dex_poll")
    a.label("go_spr0_dey")

    a.align_page()
    a.label("spr0_dey_poll")
    a.emit(0x2C, 0x02, 0x20)                      # BIT $2002
    a.branch(0x50, "spr0_dey_wait")               # BVC spr0_dey_wait
    a.jmp("spr0_hit")
    a.label("spr0_dey_wait")
    a.emit(0xA0, 0x28)                            # 40 * 5 = 200 cycles (~1.75 lines)
    a.label("spr0_dey_in")
    a.emit(0x88)
    a.branch(0xD0, "spr0_dey_in")
    a.jmp("spr0_dey_poll")

    a.align_page()
    a.label("spr0_dex_poll")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x50, "spr0_dex_wait")
    a.jmp("spr0_hit")
    a.label("spr0_dex_wait")
    a.emit(0xA2, 0x28)
    a.label("spr0_dex_in")
    a.emit(0xCA)
    a.branch(0xD0, "spr0_dex_in")
    a.jmp("spr0_dex_poll")

    a.label("spr0_hit")
    # Mid-screen scroll split and audio update from IRQ + sprite-0 hashes
    a.emit(0xA5, 0x10, 0x45, 0x12, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x10, 0x45, 0x11, 0x09, 0x20, 0x8D, 0x02, 0x40, 0xA9, 0x08, 0x8D, 0x03, 0x40)

    # Part 3: 0..15-cycle phase sweep, then run DEY; BNE or DEX; BNE straight across VBlank NMI!
    a.align_page()
    a.emit(0xA5, 0x03)                            # phase counter
    a.emit(0x4A, 0xB0, 0x00)                      # +1
    a.emit(0x4A, 0x90, 0x02, 0x24, 0x00)          # +2
    a.emit(0x4A, 0x90, 0x03, 0x24, 0x00, 0xEA)    # +4
    a.emit(0x4A, 0x90, 0x06, 0x24, 0x00, 0x24, 0x00, 0x24, 0x00)  # +8
    a.emit(0xE6, 0x03)
    a.emit(0xA9, 0x01, 0x85, 0x04)                # $04 = 1: NMI will capture & abort delay loop!
    a.emit(0xA5, 0x00, 0x29, 0x01)
    a.branch(0xF0, "go_vbl_dey")
    a.jmp("vbl_cut_dex")
    a.label("go_vbl_dey")

    a.align_page()
    a.label("vbl_cut_dey")
    a.emit(0xA0, 0x00)
    a.label("vbl_cut_dey_in")
    a.emit(0x88)
    a.branch(0xD0, "vbl_cut_dey_in")              # runs until VBlank NMI aborts it!
    a.jmp("vbl_cut_dey")

    a.align_page()
    a.label("vbl_cut_dex")
    a.emit(0xA2, 0x00)
    a.label("vbl_cut_dex_in")
    a.emit(0xCA)
    a.branch(0xD0, "vbl_cut_dex_in")              # runs until VBlank NMI aborts it!
    a.jmp("vbl_cut_dex")

    # NMI handler: if $04 != 0, fold interrupted X, Y, P, PC into $12 and abort to frame_top
    a.label("nmi")
    a.emit(0x48)                                  # PHA
    a.emit(0xE6, 0x00)                            # INC $00
    a.emit(0xA5, 0x04)
    a.branch(0xF0, "nmi_plain")
    a.emit(0x8A, 0x45, 0x12, 0x85, 0x12)          # TXA; EOR $12; STA $12
    a.emit(0x98, 0x45, 0x12, 0x85, 0x12)          # TYA; EOR $12; STA $12
    a.emit(0xBA)                                  # TSX (stack: +1=A, +2=P, +3=PClo, +4=PChi)
    a.emit(0xBD, 0x02, 0x01, 0x45, 0x12, 0x85, 0x12)
    a.emit(0xBD, 0x03, 0x01, 0x45, 0x12, 0x85, 0x12)
    a.emit(0xBD, 0x04, 0x01, 0x45, 0x12, 0x85, 0x12)
    a.emit(0xA9, 0x00, 0x85, 0x04)
    a.emit(0xA2, 0xFF, 0x9A)                      # LDX #$FF; TXS (discard aborted frame)
    a.emit(0x58)                                  # CLI
    a.jmp("frame_top")
    a.label("nmi_plain")
    a.emit(0x68, 0x40)                            # PLA; RTI

    # MMC3 IRQ handler: fold interrupted X, Y, P, PC into $10/$11, ack+reload IRQ, resume delay
    a.label("irq")
    a.emit(0x48, 0x8A, 0x48)                      # PHA; TXA; PHA
    a.emit(0x8A, 0x45, 0x10, 0x85, 0x10)
    a.emit(0x98, 0x45, 0x10, 0x85, 0x10)
    a.emit(0xBA)                                  # stack: +1=X, +2=A, +3=P, +4=PClo, +5=PChi
    a.emit(0xBD, 0x03, 0x01, 0x45, 0x11, 0x85, 0x11)
    a.emit(0xBD, 0x04, 0x01, 0x45, 0x11, 0x85, 0x11)
    a.emit(0xBD, 0x05, 0x01, 0x45, 0x11, 0x85, 0x11)
    a.emit(0x8D, 0x00, 0xE0)                      # ack MMC3 IRQ
    a.emit(0x8D, 0x01, 0xE0)                      # re-enable for next 32 lines
    a.emit(0x68, 0xAA, 0x68, 0x40)                # PLA; TAX; PLA; RTI

    last_bank = a.build(8192, nmi_label="nmi", irq_label="irq")
    prg = b"\xEA" * (128 * 1024 - 8192) + last_bank
    return ines(prg, solid_chr(64 * 1024), mapper=4, flags6=1)


def add_loop_rom():
    """Exercises `LDA y; ADC x; STA x; JMP back` (12 cycles/round) across 16
    cases (one per frame, ~2,400 rounds each, interrupted by VBlank NMI):
    - all carry / overflow behaviors (C=0/1, zero step, wrap, signed overflow,
      alternating carry, always-carry fixed point, coprime steps),
    - decimal mode flag set (`SED`, `P & $08 != 0`),
    - `x == y` (must not be taken by `stir::add`)."""
    cases = [
        # (by, init_x, flags: bit0=C, bit3=D, same_addr)
        (0x00, 0x00, 0x00, 0),
        (0x00, 0xFF, 0x01, 0),
        (0x01, 0x00, 0x00, 0),
        (0x01, 0x7F, 0x00, 0),
        (0x7F, 0x01, 0x01, 0),
        (0x80, 0x00, 0x00, 0),
        (0x80, 0x80, 0x01, 0),
        (0xFF, 0x00, 0x00, 0),
        (0xFF, 0xFF, 0x01, 0),
        (0x55, 0xAA, 0x00, 0),
        (0x55, 0xAA, 0x01, 0),
        (0x37, 0x9C, 0x01, 0),
        (0x09, 0x09, 0x08, 0),                    # SED, C=0
        (0x99, 0x99, 0x09, 0),                    # SED, C=1
        (0x55, 0x7F, 0x08, 0),                    # SED, signed overflow + carry
        (0x13, 0x42, 0x01, 1),                    # x == y (must not be taken by stir::add)
    ]
    assert len(cases) == 16

    a = Asm(0x8000)
    emit_common_setup(a, spr0_y=98, ctrl=0x80)

    a.label("next_case")
    a.emit(0xD8)                                  # CLD
    a.emit(0xA9, 0x00, 0x85, 0x04)                # disarm NMI abort
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, "next_case")
    a.emit(0x85, 0x01)

    # Update OAM, scroll, and pulse 1 from previous case's captured state
    a.emit(0xAD, 0x03, 0x02, 0x18, 0x69, 0x07, 0x45, 0x12, 0x8D, 0x03, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA5, 0x10, 0x45, 0x03, 0x8D, 0x05, 0x20, 0xA5, 0x12, 0x29, 0x3F, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x12, 0x09, 0x20, 0x8D, 0x02, 0x40, 0xA9, 0x08, 0x8D, 0x03, 0x40)

    # Load case k = $03 & 15
    a.emit(0xA5, 0x03, 0x29, 0x0F, 0xAA)
    a.lda_abs_lo_hi("tbl_by")
    a.emit(0x85, 0x20)                            # y = $20
    a.lda_abs_lo_hi("tbl_x")
    a.emit(0x85, 0x21, 0x85, 0x22)                # x = $21 (and $22 for x==y)
    a.lda_abs_lo_hi("tbl_same")
    a.emit(0x85, 0x02)                            # same_addr flag
    a.lda_abs_lo_hi("tbl_fl")
    a.emit(0x48)                                  # save initial flags on stack

    # Small 0..15-cycle phase sweep so NMI cuts the 12-cycle loop at every phase
    a.align_page()
    a.emit(0xA5, 0x03)
    a.emit(0x4A, 0xB0, 0x00)
    a.emit(0x4A, 0x90, 0x02, 0x24, 0x00)
    a.emit(0x4A, 0x90, 0x03, 0x24, 0x00, 0xEA)
    a.emit(0x4A, 0x90, 0x06, 0x24, 0x00, 0x24, 0x00, 0x24, 0x00)

    a.emit(0xA9, 0x01, 0x85, 0x04)                # arm NMI capture/abort
    a.emit(0x68, 0xAA)                            # X = flags (bit0=C, bit3=D)
    a.emit(0xD8, 0x18)                            # CLD; CLC
    a.emit(0x8A, 0x29, 0x08)
    a.branch(0xF0, "no_sed")
    a.emit(0xF8)                                  # SED
    a.label("no_sed")
    a.emit(0x8A, 0x29, 0x01)
    a.branch(0xF0, "no_sec")
    a.emit(0x38)                                  # SEC
    a.label("no_sec")
    a.emit(0xA5, 0x02)
    a.branch(0xF0, "go_add_loop")
    a.jmp("add_same_loop")
    a.label("go_add_loop")

    # Exact `stir::add` pattern: `A5 20 65 21 85 21 4C lo hi` (12 cycles/round)
    a.align_page()
    a.label("add_loop")
    a.emit(0xA5, 0x20)                            # LDA $20 (y)
    a.emit(0x65, 0x21)                            # ADC $21 (x)
    a.emit(0x85, 0x21)                            # STA $21 (x)
    a.jmp("add_loop")

    # Same-address variant (`x == y = $22`): `stir::add` must not take it
    a.align_page()
    a.label("add_same_loop")
    a.emit(0xA5, 0x22)
    a.emit(0x65, 0x22)
    a.emit(0x85, 0x22)
    a.jmp("add_same_loop")

    a.label("tbl_by")
    a.emit(*(c[0] for c in cases))
    a.label("tbl_x")
    a.emit(*(c[1] for c in cases))
    a.label("tbl_fl")
    a.emit(*(c[2] for c in cases))
    a.label("tbl_same")
    a.emit(*(c[3] for c in cases))

    # NMI captures A, P (incl. C/V/Z/N/D), PC, $21, $22 and advances to next case
    a.label("nmi")
    a.emit(0xD8, 0x48)                            # CLD; PHA (A is interrupted A)
    a.emit(0xE6, 0x00)
    a.emit(0xA5, 0x04)
    a.branch(0xF0, "nmi_done")
    a.emit(0x68, 0x45, 0x10, 0x85, 0x10)          # fold interrupted A into $10
    a.emit(0xBA)                                  # stack: +1=P, +2=PClo, +3=PChi
    a.emit(0xBD, 0x01, 0x01, 0x45, 0x10, 0x85, 0x10)  # interrupted P (C,V,Z,N,D!)
    a.emit(0xBD, 0x02, 0x01, 0x45, 0x11, 0x85, 0x11)  # interrupted PClo
    a.emit(0xBD, 0x03, 0x01, 0x45, 0x11, 0x85, 0x11)  # interrupted PChi
    a.emit(0xA5, 0x21, 0x45, 0x12, 0x85, 0x12)    # ram[x]
    a.emit(0xA5, 0x22, 0x45, 0x12, 0x85, 0x12)    # ram[same]
    a.emit(0xE6, 0x03)                            # next case
    a.emit(0xA9, 0x00, 0x85, 0x04)
    a.emit(0xA2, 0xFF, 0x9A)
    a.jmp("next_case")
    a.label("nmi_done")
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x40)
    return ines(a.build(16384, nmi_label="nmi", irq_label="irq"), solid_chr(), mapper=0, flags6=1)


def multi_jump_plain_rom():
    """Exercises `block::turn` exponential-backoff marking on waiting loops of
    2, 3, 4, 5, 6, 7, 8, and 9 backward jumps (no `$2002` reads), plus a loop
    that changes a RAM byte only every 5th round, plus a loop with a `$2002`
    read just before entering a 5-jump non-polling loop."""
    a = Asm(0x8000)
    emit_common_setup(a, spr0_y=98, ctrl=0x80)

    targets = [f"wait_{k}" for k in range(2, 10)] + ["change_every_5", "pre_poll_wait_5"]

    a.label("next_case")
    a.emit(0xA9, 0x00, 0x85, 0x04)
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, "next_case")
    a.emit(0x85, 0x01)

    a.emit(0xAD, 0x03, 0x02, 0x18, 0x69, 0x0B, 0x45, 0x30, 0x8D, 0x03, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA5, 0x10, 0x45, 0x00, 0x8D, 0x05, 0x20, 0xA5, 0x30, 0x29, 0x3F, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x45, 0x30, 0x09, 0x20, 0x8D, 0x02, 0x40, 0xA9, 0x08, 0x8D, 0x03, 0x40)

    # Dispatch via indirect JMP ($0006) to case $03 (0..9, wrapping)
    a.emit(0xA6, 0x03)
    a.lda_abs_lo_hi("tgt_lo")
    a.emit(0x85, 0x06)
    a.lda_abs_lo_hi("tgt_hi")
    a.emit(0x85, 0x07)
    a.emit(0xA2, 0x00, 0xA0, 0x00)                # X = 0, Y = 0
    a.emit(0xA9, 0x01, 0x85, 0x04)                # arm NMI capture/abort
    a.emit(0x6C, 0x06, 0x00)                      # JMP ($0006)

    # Waiting loops of K = 2..9 backward jumps (no RAM writes, no $2002 reads)
    for k in range(2, 10):
        a.align_page()
        lbl = f"wait_{k}"
        a.label(lbl)
        a.emit(0xE8)                              # INX
        a.emit(0xE0, k)                           # CPX #k
        a.branch(0x90, lbl)                       # BCC lbl  (k-1 backward jumps)
        a.emit(0xA2, 0x00)                        # LDX #0
        a.jmp(lbl)                                # k-th backward jump -> returns to exact state!

    # Changes a byte ($30) ONLY every 5th round (4 clean backward jumps, then INC $30 + JMP)
    a.align_page()
    a.label("change_every_5")
    a.emit(0xE8)                                  # INX
    a.emit(0xE0, 5)                               # CPX #5
    a.branch(0x90, "change_every_5")              # 4 backward jumps without touching RAM
    a.emit(0xA2, 0x00)                            # LDX #0
    a.emit(0xE6, 0x30)                            # INC $30 (modifies RAM on 5th round!)
    a.jmp("change_every_5")

    # Reads $2002 once BEFORE entering a 5-jump non-polling loop (`polled <= mark.t`)
    a.align_page()
    a.label("pre_poll_wait_5")
    a.emit(0x2C, 0x02, 0x20, 0x2C, 0x02, 0x20, 0x2C, 0x02, 0x20)
    a.label("pre_poll_loop")
    a.emit(0xE8, 0xE0, 5)
    a.branch(0x90, "pre_poll_loop")
    a.emit(0xA2, 0x00)
    a.jmp("pre_poll_loop")

    a.label("tgt_lo")
    for t in targets:
        a.emit_addr_lo(t)
    a.label("tgt_hi")
    for t in targets:
        a.emit_addr_hi(t)

    a.label("nmi")
    a.emit(0x48, 0xE6, 0x00)
    a.emit(0xA5, 0x04)
    a.branch(0xF0, "nmi_done")
    a.emit(0x68, 0x45, 0x10, 0x85, 0x10)
    a.emit(0x8A, 0x45, 0x10, 0x85, 0x10)          # interrupted X
    a.emit(0xBA)
    a.emit(0xBD, 0x01, 0x01, 0x45, 0x11, 0x85, 0x11)  # interrupted P
    a.emit(0xBD, 0x02, 0x01, 0x45, 0x11, 0x85, 0x11)  # interrupted PClo
    a.emit(0xA5, 0x30, 0x45, 0x12, 0x85, 0x12)    # $30 from change_every_5
    a.emit(0xE6, 0x03)
    a.emit(0xA5, 0x03, 0xC9, len(targets))
    a.branch(0x90, "nmi_ok")
    a.emit(0xA9, 0x00, 0x85, 0x03)
    a.label("nmi_ok")
    a.emit(0xA9, 0x00, 0x85, 0x04)
    a.emit(0xA2, 0xFF, 0x9A)
    a.jmp("next_case")
    a.label("nmi_done")
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x40)
    return ines(a.build(16384, nmi_label="nmi", irq_label="irq"), solid_chr(), mapper=0, flags6=1)


def multi_jump_poll_2002_rom():
    """Exercises `block::turn` multi-jump loops (2 to 9 jumps) WITH reads of
    `$2002` (both reading on every jump and reading once per multi-jump cycle),
    plus a `$2002`-polling loop that changes a byte only every 5th round."""
    a = Asm(0x8000)
    emit_common_setup(a, spr0_y=98, ctrl=0x00)     # NMI off: exit loops via BIT $2002; BMI

    targets = (
        [f"poll_{k}" for k in range(2, 10)]
        + ["poll_once_6", "poll_change_5"]
    )

    a.label("frame")
    # Inside VBlank: OAM DMA, update scroll & pulse 1, then delay ~2,560 cycles past pre-render
    a.emit(0xAD, 0x03, 0x02, 0x18, 0x69, 0x0D, 0x45, 0x30, 0x8D, 0x03, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xE6, 0x00)
    a.emit(0xA5, 0x00, 0x0A, 0x45, 0x10, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x30, 0x29, 0x3F, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x45, 0x30, 0x09, 0x20, 0x8D, 0x02, 0x40, 0xA9, 0x08, 0x8D, 0x03, 0x40)

    # Clear VBlank & delay past pre-render (~2,560 cycles > 2,273 cycles) into visible frame
    a.align_page()
    a.emit(0xA2, 0x02)
    a.label("past_vbl_out")
    a.emit(0xA0, 0x00)
    a.label("past_vbl_in")
    a.emit(0x88)
    a.branch(0xD0, "past_vbl_in")
    a.emit(0xCA)
    a.branch(0xD0, "past_vbl_out")

    # Dispatch to case $03 (0..9, wrapping)
    a.emit(0xA6, 0x03)
    a.lda_abs_lo_hi("tgt_lo")
    a.emit(0x85, 0x06)
    a.lda_abs_lo_hi("tgt_hi")
    a.emit(0x85, 0x07)
    a.emit(0xA2, 0x00)
    a.emit(0x6C, 0x06, 0x00)                      # JMP ($0006)

    # 2..9 jump loops polling $2002 on every jump until VBlank
    for k in range(2, 10):
        a.align_page()
        lbl = f"poll_{k}"
        cont = f"poll_{k}_c"
        a.label(lbl)
        a.emit(0x2C, 0x02, 0x20)                  # BIT $2002
        a.branch(0x10, cont)                      # BPL cont
        a.jmp("got_vbl")
        a.label(cont)
        a.emit(0xE8)                              # INX
        a.emit(0xE0, k)                           # CPX #k
        a.branch(0x90, lbl)                       # BCC lbl
        a.emit(0xA2, 0x00)                        # LDX #0
        a.jmp(lbl)

    # 6-jump loop reading $2002 ONLY when X == 0 (tests polled within a multi-jump mark!)
    a.align_page()
    a.label("poll_once_6")
    a.emit(0x8A)                                  # TXA
    a.branch(0xD0, "poll_once_skip")              # BNE skip
    a.emit(0x2C, 0x02, 0x20)                      # BIT $2002 (only on jump 0 of 6!)
    a.branch(0x10, "poll_once_skip")
    a.jmp("got_vbl")
    a.label("poll_once_skip")
    a.emit(0xE8, 0xE0, 6)
    a.branch(0x90, "poll_once_6")
    a.emit(0xA2, 0x00)
    a.jmp("poll_once_6")

    # 5-jump $2002 polling loop that changes a byte ($30) ONLY every 5th round
    a.align_page()
    a.label("poll_change_5")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x10, "poll_change_5_c")
    a.jmp("got_vbl")
    a.label("poll_change_5_c")
    a.emit(0xE8, 0xE0, 5)
    a.branch(0x90, "poll_change_5")
    a.emit(0xA2, 0x00)
    a.emit(0xE6, 0x30)                            # INC $30 every 5th round!
    a.jmp("poll_change_5")

    a.label("got_vbl")
    # Fold exit X, P, $2002 open-bus, and $30 into $10/$11 and advance case
    a.emit(0x08, 0x68, 0x45, 0x10, 0x85, 0x10)
    a.emit(0x8A, 0x45, 0x11, 0x85, 0x11)
    a.emit(0xAD, 0x02, 0x20, 0x45, 0x11, 0x85, 0x11)
    a.emit(0xE6, 0x03)
    a.emit(0xA5, 0x03, 0xC9, len(targets))
    a.branch(0x90, "case_ok")
    a.emit(0xA9, 0x00, 0x85, 0x03)
    a.label("case_ok")
    a.jmp("frame")

    a.label("tgt_lo")
    for t in targets:
        a.emit_addr_lo(t)
    a.label("tgt_hi")
    for t in targets:
        a.emit_addr_hi(t)

    a.label("nmi")
    a.emit(0x40)
    a.label("irq")
    a.emit(0x40)
    return ines(a.build(16384, nmi_label="nmi", irq_label="irq"), solid_chr(), mapper=0, flags6=1)


class LoopsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ratnes_loops_")

    def tearDown(self):
        self.tmp.cleanup()

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def write(self, name, data):
        p = self.path(name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def run_mode(self, rom_path, tag, *options):
        state = self.path(tag + ".state")
        wav = self.path(tag + ".wav")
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

    def check_both(self, rom_bytes, tag, frames, *extra, min_pictures=None):
        rom_path = self.write(tag + ".nes", rom_bytes)
        cov_path = self.path(tag + ".cov")
        fast = self.run_mode(rom_path, tag + "_fast", "--frames", str(frames), *extra)
        slow = self.run_mode(
            rom_path, tag + "_slow", "--coverage", cov_path, "--frames", str(frames), *extra
        )
        self.assertEqual(fast[1], slow[1], f"console state diverged ({tag})")
        self.assertEqual(fast[2], slow[2], f"audio diverged ({tag})")
        self.assertEqual(fast[0], slow[0], f"video hashes diverged ({tag})")
        if min_pictures is not None:
            pictures = {part for part in fast[0].split() if part.startswith(b"sha256=")}
            self.assertGreater(len(pictures), min_pictures, f"pictures did not vary ({tag})")
        return parse_coverage(cov_path)

    def test_delay_all_counts_and_nested(self):
        cov = self.check_both(
            delay_all_counts_and_nested_rom(), "delay_all", 18, min_pictures=6
        )
        self.assertGreater(cov.get("opcode.88", 0), 30000)
        self.assertGreater(cov.get("opcode.CA", 0), 30000)

    def test_delay_across_page_border(self):
        cov = self.check_both(delay_page_border_rom(), "delay_page", 12, min_pictures=5)
        self.assertGreater(cov.get("opcode.88", 0), 500)
        self.assertGreater(cov.get("opcode.CA", 0), 500)

    def test_delay_cut_short_by_irq_vbl_and_spr0(self):
        cov = self.check_both(delay_cut_short_rom(), "delay_cut", 18, min_pictures=8)
        self.assertGreater(cov.get("int.irq", 0), 10)
        self.assertGreater(cov.get("int.nmi", 0), 10)
        self.assertGreater(cov.get("ppu.spr0_hit.sets", 0), 8)

    def test_add_loop_all_carries_and_decimal(self):
        cov = self.check_both(add_loop_rom(), "add_loop", 22, min_pictures=12)
        self.assertGreater(cov.get("opcode.65", 0), 20000)
        self.assertGreater(cov.get("opcode.F8", 0), 2)

    def test_multi_jump_waiting_loops_plain_and_fifth_change(self):
        cov = self.check_both(multi_jump_plain_rom(), "turn_plain", 16, min_pictures=8)
        self.assertGreater(cov.get("opcode.E8", 0), 10000)
        self.assertGreater(cov.get("opcode.E6", 0), 200)

    def test_multi_jump_waiting_loops_with_2002_polls(self):
        cov = self.check_both(multi_jump_poll_2002_rom(), "turn_poll", 16, min_pictures=8)
        self.assertGreater(cov.get("ppu.r2002.total", 0), 5000)
        self.assertGreater(cov.get("opcode.E6", 0), 200)


if __name__ == "__main__":
    unittest.main()
