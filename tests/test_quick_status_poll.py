"""Fast block execution while polling PPUSTATUS ($2002) matches cycle-by-cycle
execution across all key cases:
1. A tight `BIT $2002; BPL` VBlank polling loop,
2. `LDA $2002; AND #$40; BEQ` (sprite 0 hit) with write-toggle `w` clearing and
   open-bus bits 4..0,
3. Sprite overflow (`$20`) with 9 sprites on one scanline (NTSC and PAL),
4. Reads landing on every dot around VBlank start (scanline 240 dot 340 through
   scanline 241 dot 3, including VBlank and NMI suppression),
5. Instructions that perform multiple `$2002` / page-crossing accesses (`LDA $2002,X`
   with page crossing, `LDA $20FA,X` / `LDA $200A,X` with page crossing doing two
   `$2002` mirror reads in one instruction, `INC $2002`, and `INC $20FA,X`),
6. Polling while an MMC3 scanline IRQ fires mid-loop,
7. Polling on wired consoles (`--console famicom`, `av-famicom`, `nes-101`, and
   Famicom microphone),
8. Tight polling loops of 7, 9, and 16 cycles,
9. Sprite 0 with empty (transparent) rows, all-transparent misses, and 8x8 / 8x16
   sprite heights (including V/H-flip),
10. Sprite 0 hits in the first column (col 0, unclipped and left-8 clipped) and
    last hittable column (col 254), plus col 255 non-hits,
11. `LDA abs,X` page-crossing reads touching `$2002` twice while sweeping sprite 0
    hit across every cycle of the instruction,
12. Polling `$2002` while an APU DMC sample plays (both looping and with DMC IRQ).

https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS
https://www.nesdev.org/wiki/PPU_OAM#Sprite_zero_hits
https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing
https://www.nesdev.org/wiki/APU_DMC
https://www.nesdev.org/wiki/MMC3#IRQ_Specifics
https://www.nesdev.org/wiki/Standard_controller#Famicom
"""

import hashlib
import os
import random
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

    def align_page(self):
        rem = self.pc() & 0xFF
        if rem != 0:
            self.buf.extend(b"\xEA" * (256 - rem))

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

    def build(self, size=16384, nmi_label=None, irq_label=None):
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


def emit_common_setup(a, spr0_y=98, ovf_y=140, ctrl=0x80):
    """Warms up the PPU, fills palettes, nametables (solid tile 1 across tile row
    spr0_y//8), OAM shadow page $0200 with sprite 0 at spr0_y and 9 overflow
    sprites at ovf_y, enables pulse 1, and turns rendering on."""
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)          # SEI; CLD; LDX #$FF; TXS
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20)          # LDA #$00; STA $2000
    a.emit(0x8D, 0x01, 0x20)                      # STA $2001
    a.emit(0xA9, 0x40, 0x8D, 0x17, 0x40)          # LDA #$40; STA $4017 (no frame IRQ)
    a.emit(0xA9, 0x01, 0x8D, 0x15, 0x40)          # enable pulse 1 for audio checks
    a.emit(0xA9, 0xBF, 0x8D, 0x00, 0x40)          # pulse 1 constant volume
    a.emit(0xA9, 0x00, 0x85, 0x00, 0x85, 0x01, 0x85, 0x02, 0x85, 0x03, 0x85, 0x04)
    a.emit(0xA9, 0x5A, 0x85, 0x10, 0x85, 0x11, 0x85, 0x12)

    for lbl in ("vbl1", "vbl2"):
        a.label(lbl)
        a.emit(0x2C, 0x02, 0x20)                  # BIT $2002
        a.branch(0x10, lbl)                       # BPL lbl

    # Palettes at $3F00..$3F1F: distinct BG ($3F00..$3F0F) and sprite ($3F10..$3F1F) colors so
    # sprite 0 moving across the solid BG band changes the rendered frame every frame.
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20)
    bg_pal = (0x0F, 0x16, 0x26, 0x2A, 0x0F, 0x12, 0x22, 0x32) * 2
    spr_pal = (0x0F, 0x11, 0x21, 0x30, 0x0F, 0x15, 0x25, 0x35) * 2
    for c in bg_pal + spr_pal:
        a.emit(0xA9, c, 0x8D, 0x07, 0x20)

    # Clear nametables $2000..$27FF to tile 0
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20)
    a.emit(0xA2, 0x08, 0xA0, 0x00, 0xA9, 0x00)
    a.label("clr_nt")
    a.emit(0x8D, 0x07, 0x20, 0xC8)
    a.branch(0xD0, "clr_nt")
    a.emit(0xCA)
    a.branch(0xD0, "clr_nt")

    # Fill the tile row covering sprite 0 (and the next row) in both nametables with solid tile 1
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

    # OAM shadow page $0200..$02FF -> $FF (off-screen)
    a.emit(0xA2, 0x00, 0xA9, 0xFF)
    a.label("clr_oam")
    a.emit(0x9D, 0x00, 0x02, 0xE8)
    a.branch(0xD0, "clr_oam")

    # Sprite 0
    a.emit(0xA9, spr0_y, 0x8D, 0x00, 0x02)
    a.emit(0xA9, 1, 0x8D, 0x01, 0x02)
    a.emit(0xA9, 0, 0x8D, 0x02, 0x02)
    a.emit(0xA9, 40, 0x8D, 0x03, 0x02)

    # Sprites 1..9 (9 sprites on one scanline for overflow)
    if ovf_y is not None:
        for i in range(1, 10):
            base = i * 4
            a.emit(0xA9, ovf_y, 0x8D, base + 0, 0x02)
            a.emit(0xA9, 1, 0x8D, base + 1, 0x02)
            a.emit(0xA9, 0, 0x8D, base + 2, 0x02)
            a.emit(0xA9, 16 + i * 8, 0x8D, base + 3, 0x02)

    # Initial OAM DMA, scroll = 0, enable rendering
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xAD, 0x03, 0x02, 0x18, 0x69, 0x03, 0x29, 0x3F, 0x09, 0x20, 0x8D, 0x03, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, ctrl, 0x8D, 0x00, 0x20)
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)


def solid_chr(size=8192):
    chr_data = bytearray(size)
    # Tile 1 in every 4 KiB pattern table half is solid opaque (color index 3)
    for half in range(0, size, 4096):
        chr_data[half + 0x10 : half + 0x20] = b"\xFF" * 16
    return bytes(chr_data)


def bit_bpl_rom():
    """NROM image that polls for VBlank with a pure `BIT $2002; BPL` loop (NMI off),
    updating scroll, OAM, and pulse 1 every frame so any cycle drift shows up."""
    a = Asm(0x8000)
    emit_common_setup(a, spr0_y=98, ovf_y=140, ctrl=0x00)

    a.align_page()
    a.label("frame")
    # Update OAM and scroll in VBlank, leave w=1 and prime io_latch[4..0]
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xE6, 0x00)                            # INC $00
    a.emit(0xA5, 0x00, 0x0A, 0x8D, 0x05, 0x20)    # X scroll = frame * 2
    a.emit(0xA9, 0x00, 0x8D, 0x05, 0x20)          # Y scroll = 0
    a.emit(0xA5, 0x00, 0x09, 0x25, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)
    # Move sprite 0 X
    a.emit(0xAD, 0x03, 0x02, 0x18, 0x69, 0x05, 0x29, 0x3F, 0x09, 0x20, 0x8D, 0x03, 0x02)

    # Wait for pre-render to clear sprite 0 hit before starting the VBlank poll
    a.label("wait_clr")
    a.emit(0x2C, 0x02, 0x20)                      # BIT $2002
    a.branch(0x70, "wait_clr")                    # BVS wait_clr

    # Pure 2-instruction `BIT $2002; BPL` loop across the entire visible screen into VBlank
    a.label("wait_vbl")
    a.emit(0x2C, 0x02, 0x20)                      # BIT $2002
    a.branch(0x10, "wait_vbl")                    # BPL wait_vbl

    # Immediately read $2002 again and mix into $10
    a.emit(0xAD, 0x02, 0x20, 0x45, 0x10, 0x85, 0x10)
    a.jmp("frame")

    a.label("nmi")
    a.emit(0x40)
    a.label("irq")
    a.emit(0x40)
    return ines(a.build(16384, nmi_label="nmi", irq_label="irq"), solid_chr(), mapper=0, flags6=1)


def polling_rom(read_pads=False):
    """NROM image that polls $2002 across:
    - clearing of sprite 0 hit on the pre-render line (`BIT $2002; BVS`),
    - sprite 0 hit on scanline 99 (`LDA $2002; AND #$40; BEQ`, with w=1 before
      and $2005 split writes immediately after),
    - 9-sprite overflow on scanline 140/141 (`LDA $2002; AND #$20; BEQ`),
    - continued polling into VBlank, optionally reading $4016/$4017 each frame."""
    a = Asm(0x8000)
    emit_common_setup(a, spr0_y=98, ovf_y=140, ctrl=0x80)

    a.label("frame")
    a.emit(0xA5, 0x00, 0xC5, 0x01)                # LDA $00; CMP $01
    a.branch(0xF0, "frame")                       # BEQ frame
    a.emit(0x85, 0x01)                            # STA $01

    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xAD, 0x03, 0x02, 0x18, 0x69, 0x03)
    a.emit(0x29, 0x3F, 0x09, 0x20, 0x8D, 0x03, 0x02)

    if read_pads:
        # Strobe and read both controller ports (exercises wired console open bus, gating, and mic)
        a.emit(0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40)
        a.emit(0xA2, 0x08)
        a.label("rd_pads")
        a.emit(0xAD, 0x16, 0x40, 0x45, 0x10, 0x85, 0x10)
        a.emit(0xAD, 0x17, 0x40, 0x45, 0x11, 0x85, 0x11)
        a.emit(0xCA)
        a.branch(0xD0, "rd_pads")

    # Reset scroll, prime io_latch[4..0], leave write toggle w = 1
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x1D, 0x8D, 0x05, 0x20)

    a.label("wait_clr")
    a.emit(0x2C, 0x02, 0x20)                      # BIT $2002 (clears w)
    a.branch(0x70, "wait_clr")                    # BVS wait_clr

    # Leave w = 1 again right before the sprite 0 hit poll
    a.emit(0xA9, 0x17, 0x8D, 0x05, 0x20)

    # Exact `LDA $2002; AND #$40; BEQ` sprite 0 poll, folding all 8 bits into $10
    a.label("poll_hit")
    a.emit(0xAD, 0x02, 0x20)                      # LDA $2002
    a.emit(0xAA, 0x45, 0x10, 0x85, 0x10)          # TAX; EOR $10; STA $10
    a.emit(0x8A, 0x29, 0x40)                      # TXA; AND #$40
    a.branch(0xF0, "poll_hit")                    # BEQ poll_hit

    # Split scroll write: depends on $2002 poll having cleared w
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x20)
    a.emit(0xA9, 0x00, 0x8D, 0x05, 0x20)

    # Poll $2002 (with sprite 0 hit already set) until 9-sprite overflow sets
    a.label("poll_ovf")
    a.emit(0xAD, 0x02, 0x20)                      # LDA $2002
    a.emit(0xAA, 0x45, 0x11, 0x85, 0x11)
    a.emit(0x8A, 0x29, 0x20)                      # TXA; AND #$20
    a.branch(0xF0, "poll_ovf")                    # BEQ poll_ovf

    # Continue polling $2002 for 160 iterations
    a.emit(0xA0, 160)
    a.label("poll_tail")
    a.emit(0xAD, 0x02, 0x20)
    a.emit(0x45, 0x12, 0x85, 0x12)
    a.emit(0x88)
    a.branch(0xD0, "poll_tail")

    # Drive APU pulse 1 timer from accumulated status hashes
    a.emit(0xA5, 0x10, 0x45, 0x11, 0x45, 0x12)
    a.emit(0x09, 0x20, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)                      # INC $00; RTI
    a.label("irq")
    a.emit(0x40)
    return ines(a.build(16384, nmi_label="nmi", irq_label="irq"), solid_chr(), mapper=0, flags6=1)


def vblank_dots_rom():
    """Sweeps a polling `$2002` read by 1 CPU cycle per probe frame across the VBlank
    boundary (scanline 240 dot 340 through scanline 241 dot 4) while polling is active,
    alternating a clean NMI-sync frame with a 1-cycle-stepped probe frame."""
    a = Asm(0x8000)
    emit_common_setup(a, spr0_y=98, ovf_y=None, ctrl=0x80)

    a.align_page()
    a.label("sync")
    # Clean frame with no $2002 reads near VBlank so NMI fires cleanly at (241, 1)
    a.emit(0xA9, 0x00, 0x85, 0x02)                # $02 = 0 (NMI flag)
    a.label("wait_sync")
    a.emit(0x24, 0x02)                            # BIT $02
    a.branch(0x10, "wait_sync")                   # BPL wait_sync

    # Probe frame starts deterministically right after clean NMI at (241, 1)
    a.emit(0xA9, 0x00, 0x85, 0x02)                # clear NMI flag

    # Delay ~29,071 cycles (~255.7 scanlines) to reach scanline ~235 in visible rendering
    a.emit(0xA2, 45)                              # LDX #45
    a.label("delay_outer")
    a.emit(0xA0, 128)                             # LDY #128
    a.label("delay_inner")
    a.emit(0x88)                                  # DEY (2)
    a.branch(0xD0, "delay_inner")                 # BNE (3 taken) -> 639 cycles
    a.emit(0xCA)                                  # DEX (2)
    a.branch(0xD0, "delay_outer")                 # BNE (3 taken) -> 45 * 646 + 1 = 29,071 cycles

    # Exact 0..31 CPU-cycle binary delay from low 5 bits of $03 (all in one page, zero crossings)
    a.align_page()
    a.emit(0xA5, 0x03)                            # LDA $03
    a.emit(0x4A, 0xB0, 0x00)                      # LSR A; BCS +0                    (+1)
    a.emit(0x4A, 0x90, 0x02, 0x24, 0x00)          # LSR A; BCC +2; BIT $00           (+2)
    a.emit(0x4A, 0x90, 0x03, 0x24, 0x00, 0xEA)    # LSR A; BCC +3; BIT $00; NOP      (+4)
    a.emit(0x4A, 0x90, 0x06, 0x24, 0x00, 0x24, 0x00, 0x24, 0x00)  # +8
    a.emit(0x4A, 0x90, 0x0B, 0x24, 0x00, 0x24, 0x00, 0x24, 0x00, 0x24, 0x00, 0x24, 0x00, 0xEA)  # +16

    # Tight 12-cycle polling loop crossing visible lines 236..239 (activates asks=60!) into line 241.
    # Exits via BMI when $2002 sees VBlank=1 (incl. dots 241:1..2 NMI suppression), via BIT $02 when
    # NMI fired, or continues cleanly into the next VBlank if (241, 0) suppressed VBlank+NMI.
    a.label("poll_vbl")
    a.emit(0x2C, 0x02, 0x20)                      # BIT $2002 (4)
    a.branch(0x30, "got_vbl")                     # BMI got_vbl (2 not taken / 3 taken)
    a.emit(0x24, 0x02)                            # BIT $02 (3)
    a.branch(0x10, "poll_vbl")                    # BPL poll_vbl (3 taken) -> 12 cycles/iter

    a.label("got_vbl")
    # Mix NMI-observed flag ($02) and step counter ($03) into X/Y scroll and pulse 1
    a.emit(0x2C, 0x02, 0x20)                      # BIT $2002 (ensure w = 0 before scroll writes)
    a.emit(0xA5, 0x02, 0x45, 0x03, 0x18, 0x69, 0x07, 0x45, 0x10, 0x85, 0x10)
    a.emit(0x8D, 0x05, 0x20)                      # X scroll = $10
    a.emit(0x29, 0x7F, 0x8D, 0x05, 0x20)          # Y scroll = $10 & 0x7F (moves horizontal band vertically)
    a.emit(0xA5, 0x10, 0x09, 0x20, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.emit(0xE6, 0x03)                            # INC $03 (next 1-cycle delay)
    a.jmp("sync")

    a.label("nmi")
    a.emit(0x48, 0xA9, 0x80, 0x85, 0x02, 0xE6, 0x00, 0x68, 0x40)
    a.label("irq")
    a.emit(0x40)
    return ines(a.build(16384, nmi_label="nmi", irq_label="irq"), solid_chr(), mapper=0, flags6=1)


def two_reads_rom():
    """Exercises multi-access and page-crossing instructions on $2002 while polling is
    active (`asks > 0` and `status_until > 0`):
    - `LDX #$08; LDA $20FA,X` (page crossing: dummy read $2002 + real read $2102),
    - `LDX #$F8; LDA $200A,X` (page crossing: dummy read $2002 + real read $2102),
    - `LDX #$FE; LDA $2002,X` and `LDX #$FF; LDA $2002,X` (literal `LDA $2002,X` crossing),
    - `LDX #$08; LDA $1FFA,X` (page crossing from RAM mirror $1F02 into $2002),
    - `INC $2002` (RMW read + write on $2002),
    - `LDX #$08; INC $20FA,X` (indexed RMW doing dummy read $2002, real read $2102, writes $2102)."""
    a = Asm(0x8000)
    emit_common_setup(a, spr0_y=98, ovf_y=140, ctrl=0x80)

    a.label("frame")
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, "frame")
    a.emit(0x85, 0x01)

    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xAD, 0x03, 0x02, 0x18, 0x69, 0x03, 0x29, 0x3F, 0x09, 0x20, 0x8D, 0x03, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x1B, 0x8D, 0x05, 0x20)          # prime io_latch[4..0] and set w = 1

    # Wait for sprite 0 hit flag clear on pre-render line
    a.label("wait_clr")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x70, "wait_clr")

    # Prime polling (asks = 60) with quick visible $2002 reads, then poll until sprite 0 hit
    # using `LDX #$08; LDA $20FA,X` (two $2002 mirror reads in one page-crossing instruction!)
    a.emit(0xA9, 0x15, 0x8D, 0x05, 0x20)          # w = 1
    a.emit(0xA2, 0x08)                            # LDX #$08
    a.label("poll_cross")
    a.emit(0xBD, 0xFA, 0x20)                      # LDA $20FA,X (dummy $2002, real $2102)
    a.emit(0xA8, 0x45, 0x10, 0x85, 0x10)          # TAY; EOR $10; STA $10
    a.emit(0x98, 0x29, 0x40)                      # TYA; AND #$40
    a.branch(0xF0, "poll_cross")

    # Split scroll write verifying w was cleared
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x20)
    a.emit(0xA9, 0x00, 0x8D, 0x05, 0x20)

    # While polling is active, run repeated blocks mixing all target multi-access forms:
    a.emit(0xA0, 12)
    a.label("multi_loop")
    a.emit(0xAD, 0x02, 0x20, 0x45, 0x10, 0x85, 0x10)          # plain LDA $2002
    a.emit(0xA2, 0x08, 0xBD, 0xFA, 0x20, 0x45, 0x10, 0x85, 0x10)  # LDA $20FA,X (2x $2002)
    a.emit(0xA2, 0xF8, 0xBD, 0x0A, 0x20, 0x45, 0x10, 0x85, 0x10)  # LDA $200A,X (2x $2002)
    a.emit(0xA2, 0x08, 0xBD, 0xFA, 0x1F, 0x45, 0x11, 0x85, 0x11)  # LDA $1FFA,X (RAM->PPU $2002)
    a.emit(0xA2, 0xFE, 0xBD, 0x02, 0x20, 0x45, 0x11, 0x85, 0x11)  # LDA $2002,X crossing ($2000/$2100)
    a.emit(0xA2, 0xFF, 0xBD, 0x02, 0x20, 0x45, 0x11, 0x85, 0x11)  # LDA $2002,X crossing ($2001/$2101)
    a.emit(0xEE, 0x02, 0x20)                                  # INC $2002 (RMW read + 2 writes)
    a.emit(0xA2, 0x08, 0xFE, 0xFA, 0x20)                      # INC $20FA,X (2 reads + 2 writes)
    a.emit(0xAD, 0x02, 0x20, 0x45, 0x12, 0x85, 0x12)          # observe io_latch after INC writes
    a.emit(0x88)
    a.branch(0xD0, "multi_loop")

    # Drive APU pulse 1 from accumulated hashes
    a.emit(0xA5, 0x10, 0x45, 0x11, 0x45, 0x12)
    a.emit(0x09, 0x20, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)
    a.label("irq")
    a.emit(0x40)
    return ines(a.build(16384, nmi_label="nmi", irq_label="irq"), solid_chr(), mapper=0, flags6=1)


def mmc3_polling_rom():
    """Mapper 4 (MMC3, 128 KiB PRG, 64 KiB CHR) with scanline IRQs enabled and firing
    repeatedly RIGHT IN THE MIDDLE of `$2002` polling loops (`LDA $2002; AND #$40; BEQ`,
    `LDA $2002; AND #$20; BEQ`, and a tail poll), plus bank switching and pad reads."""
    a = Asm(0xE000)
    # $2000 = $88: NMI on, BG at $0000, sprites at $1000 so A12 rises every visible scanline
    emit_common_setup(a, spr0_y=98, ovf_y=140, ctrl=0x88)
    # Map CHR banks 0..7 cleanly so tile 1 is solid in both BG ($0000) and sprites ($1000)
    for reg, val in ((0, 0), (1, 2), (2, 4), (3, 5), (4, 6), (5, 7)):
        a.emit(0xA9, reg, 0x8D, 0x00, 0x80)
        a.emit(0xA9, val, 0x8D, 0x01, 0x80)
    # Arm MMC3 scanline IRQ and enable interrupts
    a.emit(0xA9, 24, 0x8D, 0x00, 0xC0)            # IRQ latch = 24 scanlines
    a.emit(0x8D, 0x01, 0xC0)                      # IRQ reload
    a.emit(0x8D, 0x01, 0xE0)                      # IRQ enable
    a.emit(0x58)                                  # CLI

    a.label("frame")
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, "frame")
    a.emit(0x85, 0x01)

    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xAD, 0x03, 0x02, 0x18, 0x69, 0x03, 0x29, 0x3F, 0x09, 0x20, 0x8D, 0x03, 0x02)

    # Read pads once per frame so Famicom wiring also interacts with MMC3 polling
    a.emit(0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40)
    a.emit(0xAD, 0x16, 0x40, 0x45, 0x10, 0x85, 0x10)
    a.emit(0xAD, 0x17, 0x40, 0x45, 0x11, 0x85, 0x11)

    # Rearm MMC3 scanline IRQ at start of frame
    a.emit(0x8D, 0x00, 0xE0)                      # ack/disable
    a.emit(0xA9, 20, 0x8D, 0x00, 0xC0)            # latch = 20 scanlines
    a.emit(0x8D, 0x01, 0xC0)                      # reload
    a.emit(0x8D, 0x01, 0xE0)                      # enable

    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x1D, 0x8D, 0x05, 0x20)          # w = 1

    # Wait for sprite 0 clear
    a.label("wait_clr")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x70, "wait_clr")

    # Poll sprite 0 hit while MMC3 scanline IRQs fire at lines ~20, ~55, ~90!
    a.label("poll_hit")
    a.emit(0xAD, 0x02, 0x20)                      # LDA $2002
    a.emit(0xAA, 0x45, 0x10, 0x85, 0x10)
    a.emit(0x8A, 0x29, 0x40)                      # AND #$40
    a.branch(0xF0, "poll_hit")                    # BEQ poll_hit

    # Poll sprite overflow while more MMC3 IRQs fire!
    a.label("poll_ovf")
    a.emit(0xAD, 0x02, 0x20)
    a.emit(0xAA, 0x45, 0x11, 0x85, 0x11)
    a.emit(0x8A, 0x29, 0x20)                      # AND #$20
    a.branch(0xF0, "poll_ovf")

    # Tail poll while MMC3 IRQs continue firing
    a.emit(0xA0, 120)
    a.label("poll_tail")
    a.emit(0xAD, 0x02, 0x20)
    a.emit(0x45, 0x12, 0x85, 0x12)
    a.emit(0x88)
    a.branch(0xD0, "poll_tail")

    a.emit(0xA5, 0x10, 0x45, 0x11, 0x45, 0x12, 0x45, 0x04)
    a.emit(0x09, 0x20, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)

    # MMC3 IRQ handler: ack, reload, switch PRG bank at $8000, read banked byte + $2002, split scroll
    a.label("irq")
    a.emit(0x48, 0x8A, 0x48)                      # PHA; TXA; PHA
    a.emit(0x8D, 0x00, 0xE0)                      # ack/disable IRQ
    a.emit(0xA9, 34, 0x8D, 0x00, 0xC0)            # next IRQ in 34 scanlines
    a.emit(0x8D, 0x01, 0xC0, 0x8D, 0x01, 0xE0)    # reload & re-enable
    a.emit(0xE6, 0x04)                            # INC $04 (IRQ count)
    a.emit(0xA9, 0x06, 0x8D, 0x00, 0x80)          # select R6 ($8000 PRG bank)
    a.emit(0xA5, 0x04, 0x29, 0x0D, 0x8D, 0x01, 0x80)
    a.emit(0xA6, 0x04, 0xBD, 0x00, 0x80)          # read banked PRG
    a.emit(0x45, 0x12, 0x85, 0x12)
    a.emit(0xAD, 0x02, 0x20, 0x45, 0x12, 0x85, 0x12)  # read $2002 inside IRQ
    a.emit(0xA5, 0x12, 0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)
    a.emit(0x68, 0xAA, 0x68, 0x40)                # PLA; TAX; PLA; RTI

    last_bank = a.build(8192, nmi_label="nmi", irq_label="irq")
    rng = random.Random(2002)
    prg = bytearray(rng.getrandbits(8 * 128 * 1024).to_bytes(128 * 1024, "little"))
    prg[-8192:] = last_bank
    return ines(bytes(prg), solid_chr(64 * 1024), mapper=4, flags6=1)


def patterned_chr(size=8192):
    """CHR ROM with identical tiles in every 4 KiB pattern table half:
    - Tile 0: empty
    - Tile 1: solid opaque (color 3)
    - Tile 2: top 5 rows empty, bottom 3 rows solid (8x8 empty rows)
    - Tile 3: leftmost pixel only (0x80) in every row (col +0)
    - Tile 4: rightmost pixel only (0x01) in every row (col +7)
    - Tile 5: empty (all-transparent 8x8 sprite)
    - Tile 6 / Tile 7: 8x16 pair — top tile empty, bottom tile has 4 empty rows then 4 solid rows
    - Tile 8 / Tile 9: 8x16 pair — both completely empty
    - Tile 10 / Tile 11: 8x16 pair — top tile has 3 empty rows then 5 solid rows, bottom tile empty
    """
    chr_data = bytearray(size)
    for half in range(0, size, 4096):
        # Tile 1: solid
        chr_data[half + 0x10 : half + 0x20] = b"\xFF" * 16
        # Tile 2: 5 empty rows, 3 opaque rows
        chr_data[half + 0x20 : half + 0x28] = b"\x00\x00\x00\x00\x00\xFF\xFF\xFF"
        # Tile 3: bit 7 only (column +0)
        chr_data[half + 0x30 : half + 0x38] = b"\x80" * 8
        # Tile 4: bit 0 only (column +7)
        chr_data[half + 0x40 : half + 0x48] = b"\x01" * 8
        # Tile 5: all zero
        # Tile 6: all zero; Tile 7: 4 empty rows, 4 opaque rows
        chr_data[half + 0x70 : half + 0x78] = b"\x00\x00\x00\x00\xFF\xFF\xFF\xFF"
        # Tile 8 / 9: all zero
        # Tile 10: 3 empty rows, 5 opaque rows; Tile 11: all zero
        chr_data[half + 0xA0 : half + 0xA8] = b"\x00\x00\x00\xFF\xFF\xFF\xFF\xFF"
    return bytes(chr_data)


def emit_sprite_setup(
    a,
    spr0_y=95,
    spr0_tile=1,
    spr0_attr=0,
    spr0_x=40,
    ovf_y=None,
    ctrl=0x80,
    mask=0x1E,
):
    """Warms up the PPU, sets distinct BG/sprite palettes, fills 4 full nametable rows
    (32 scanlines) with solid tile 1 starting at `(spr0_y + 1) // 8`, places sprite 0
    with the given tile/attr/position, places a visible moving sprite 1 at Y=40 so
    frames always vary, optionally places 9 overflow sprites at `ovf_y`, and turns
    rendering on."""
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)          # SEI; CLD; LDX #$FF; TXS
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20)          # LDA #$00; STA $2000
    a.emit(0x8D, 0x01, 0x20)                      # STA $2001
    a.emit(0xA9, 0x40, 0x8D, 0x17, 0x40)          # disable APU frame IRQ
    a.emit(0xA9, 0x01, 0x8D, 0x15, 0x40)          # enable pulse 1
    a.emit(0xA9, 0xBF, 0x8D, 0x00, 0x40)          # pulse 1 constant volume
    a.emit(0xA9, 0x00, 0x85, 0x00, 0x85, 0x01, 0x85, 0x02, 0x85, 0x03, 0x85, 0x04)
    a.emit(0xA9, 0x5A, 0x85, 0x10, 0x85, 0x11, 0x85, 0x12)

    for lbl in ("vbl1", "vbl2"):
        a.label(lbl)
        a.emit(0x2C, 0x02, 0x20)
        a.branch(0x10, lbl)

    # Distinct BG and sprite palettes
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20)
    bg_pal = (0x0F, 0x16, 0x26, 0x2A, 0x0F, 0x12, 0x22, 0x32) * 2
    spr_pal = (0x0F, 0x11, 0x21, 0x30, 0x0F, 0x15, 0x25, 0x35) * 2
    for c in bg_pal + spr_pal:
        a.emit(0xA9, c, 0x8D, 0x07, 0x20)

    # Clear nametables $2000..$27FF to tile 0
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20)
    a.emit(0xA2, 0x08, 0xA0, 0x00, 0xA9, 0x00)
    a.label("clr_nt")
    a.emit(0x8D, 0x07, 0x20, 0xC8)
    a.branch(0xD0, "clr_nt")
    a.emit(0xCA)
    a.branch(0xD0, "clr_nt")

    # Fill 4 full tile rows (128 tiles = 32 scanlines) covering 8x8 and 8x16 sprite 0
    row = (spr0_y + 1) // 8
    off = row * 32
    for base_nt, lbl in ((0x2000, "row_a"), (0x2400, "row_b")):
        addr = base_nt + off
        a.emit(0xA9, (addr >> 8) & 0xFF, 0x8D, 0x06, 0x20)
        a.emit(0xA9, addr & 0xFF, 0x8D, 0x06, 0x20)
        a.emit(0xA2, 0x80, 0xA9, 0x01)
        a.label(lbl)
        a.emit(0x8D, 0x07, 0x20, 0xCA)
        a.branch(0xD0, lbl)

    # OAM shadow page $0200..$02FF -> $FF (off-screen)
    a.emit(0xA2, 0x00, 0xA9, 0xFF)
    a.label("clr_oam")
    a.emit(0x9D, 0x00, 0x02, 0xE8)
    a.branch(0xD0, "clr_oam")

    # Sprite 0
    a.emit(0xA9, spr0_y, 0x8D, 0x00, 0x02)
    a.emit(0xA9, spr0_tile, 0x8D, 0x01, 0x02)
    a.emit(0xA9, spr0_attr, 0x8D, 0x02, 0x02)
    a.emit(0xA9, spr0_x, 0x8D, 0x03, 0x02)

    # Sprite 1: visible moving marker well above sprite 0 (row Y=40, solid tile 1)
    a.emit(0xA9, 40, 0x8D, 0x04, 0x02)
    a.emit(0xA9, 1, 0x8D, 0x05, 0x02)
    a.emit(0xA9, 0, 0x8D, 0x06, 0x02)
    a.emit(0xA9, 24, 0x8D, 0x07, 0x02)

    # Optional sprites 2..10 (9 sprites on one scanline for sprite overflow)
    if ovf_y is not None:
        for i in range(2, 11):
            base = i * 4
            a.emit(0xA9, ovf_y, 0x8D, base + 0, 0x02)
            a.emit(0xA9, 1, 0x8D, base + 1, 0x02)
            a.emit(0xA9, 0, 0x8D, base + 2, 0x02)
            a.emit(0xA9, 16 + i * 8, 0x8D, base + 3, 0x02)

    # Initial OAM DMA, scroll = 0, enable rendering
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, ctrl, 0x8D, 0x00, 0x20)
    a.emit(0xA9, mask, 0x8D, 0x01, 0x20)


def poll_loop_rom(cycle_len):
    """NROM image that polls `$2002` for sprite 0 hit in a page-aligned loop of
    exactly `cycle_len` CPU cycles (7, 9, or 16), starting over empty top rows of
    sprite 0 so multi-line `unhit` and early polling start are exercised."""
    assert cycle_len in (7, 9, 16)
    a = Asm(0x8000)
    emit_sprite_setup(a, spr0_y=95, spr0_tile=2, spr0_attr=0, spr0_x=40, ovf_y=150, ctrl=0x80, mask=0x1E)

    a.label("frame")
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, "frame")
    a.emit(0x85, 0x01)

    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    # Move sprite 1 marker and sprite 0 X
    a.emit(0xAD, 0x07, 0x02, 0x18, 0x69, 0x05, 0x29, 0x7F, 0x09, 0x10, 0x8D, 0x07, 0x02)
    a.emit(0xAD, 0x03, 0x02, 0x18, 0x69, 0x03, 0x29, 0x3F, 0x09, 0x20, 0x8D, 0x03, 0x02)

    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x15, 0x8D, 0x05, 0x20)          # prime io_latch[4..0], w = 1

    # Wait for pre-render to clear sprite 0 hit
    a.label("wait_clr")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x70, "wait_clr")

    a.emit(0xA9, 0x1B, 0x8D, 0x05, 0x20)          # w = 1 right before poll
    a.align_page()
    a.label("poll_hit")
    if cycle_len == 7:
        a.emit(0x2C, 0x02, 0x20)                  # BIT $2002 (4)
        a.branch(0x50, "poll_hit")                # BVC poll_hit (3 taken) = 7 cycles
    elif cycle_len == 9:
        a.emit(0xAD, 0x02, 0x20)                  # LDA $2002 (4)
        a.emit(0x29, 0x40)                        # AND #$40 (2)
        a.branch(0xF0, "poll_hit")                # BEQ poll_hit (3 taken) = 9 cycles
    else:
        a.emit(0xAD, 0x02, 0x20)                  # LDA $2002 (4)
        a.emit(0x85, 0x10)                        # STA $10 (3)
        a.emit(0xEA, 0xEA)                        # NOP; NOP (4)
        a.emit(0x29, 0x40)                        # AND #$40 (2)
        a.branch(0xF0, "poll_hit")                # BEQ poll_hit (3 taken) = 16 cycles

    # Read $2002 after hit, split scroll (verifies w=0), and drive pulse 1
    a.emit(0xAD, 0x02, 0x20, 0x45, 0x10, 0x85, 0x10)
    a.emit(0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x10, 0x09, 0x20, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)
    a.label("irq")
    a.emit(0x40)
    return ines(a.build(16384, nmi_label="nmi", irq_label="irq"), patterned_chr(), mapper=0, flags6=1)


def sprite0_shape_rom(spr0_tile, spr0_attr, spr0_x, ctrl, mask, expect_hit):
    """NROM image testing specific sprite 0 shapes, heights (8x8 / 8x16), empty rows,
    V/H flip, and exact boundary columns (0, 8, 254, 255) under continuous `$2002` polling."""
    a = Asm(0x8000)
    emit_sprite_setup(
        a,
        spr0_y=95,
        spr0_tile=spr0_tile,
        spr0_attr=spr0_attr,
        spr0_x=spr0_x,
        ovf_y=None,
        ctrl=ctrl,
        mask=mask,
    )

    a.label("frame")
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, "frame")
    a.emit(0x85, 0x01)

    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    # Move sprite 1 marker every frame (keep sprite 0 pinned at its exact test column!)
    a.emit(0xAD, 0x07, 0x02, 0x18, 0x69, 0x05, 0x29, 0x7F, 0x09, 0x10, 0x8D, 0x07, 0x02)

    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, mask, 0x8D, 0x01, 0x20)
    a.emit(0xA9, 0x15, 0x8D, 0x05, 0x20)          # w = 1

    if expect_hit:
        a.label("wait_clr")
        a.emit(0x2C, 0x02, 0x20)
        a.branch(0x70, "wait_clr")

        a.emit(0xA9, 0x17, 0x8D, 0x05, 0x20)      # w = 1
        a.align_page()
        a.label("poll_hit")
        a.emit(0xAD, 0x02, 0x20)                  # LDA $2002 (4)
        a.emit(0x29, 0x40)                        # AND #$40 (2)
        a.branch(0xF0, "poll_hit")                # BEQ poll_hit (3) = 9 cycles

        a.emit(0xAD, 0x02, 0x20, 0x45, 0x10, 0x85, 0x10)
        a.emit(0xA9, 0x00, 0x8D, 0x05, 0x20, 0x8D, 0x05, 0x20)
        # Keep polling for 60 iterations after hit
        a.emit(0xA0, 60)
        a.label("poll_tail")
        a.emit(0xAD, 0x02, 0x20, 0x45, 0x10, 0x85, 0x10, 0x88)
        a.branch(0xD0, "poll_tail")
    else:
        # Poll continuously across ~203 scanlines (all visible rows of sprite 0!) without hanging
        a.emit(0xA0, 12)
        a.label("miss_outer")
        a.emit(0xA2, 128)
        a.label("miss_inner")
        a.emit(0xAD, 0x02, 0x20, 0x45, 0x10, 0x85, 0x10, 0xCA)
        a.branch(0xD0, "miss_inner")
        a.emit(0x88)
        a.branch(0xD0, "miss_outer")

    a.emit(0xA5, 0x10, 0x09, 0x20, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)
    a.label("irq")
    a.emit(0x40)
    return ines(a.build(16384, nmi_label="nmi", irq_label="irq"), patterned_chr(), mapper=0, flags6=1)


def lda_abs_x_double_2002_rom():
    """Sweeps a 0..15 CPU cycle phase offset per frame into tight page-crossing
    `LDA $20FA,X` (X=$08) and `LDA $200A,X` (X=$F8) polling loops — each touching
    `$2002` twice per instruction (dummy `$2002` + real `$2102`) across sprite 0
    hit and sprite overflow."""
    a = Asm(0x8000)
    emit_sprite_setup(a, spr0_y=95, spr0_tile=2, spr0_attr=0, spr0_x=40, ovf_y=150, ctrl=0x80, mask=0x1E)

    a.label("frame")
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, "frame")
    a.emit(0x85, 0x01)

    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xAD, 0x07, 0x02, 0x18, 0x69, 0x05, 0x29, 0x7F, 0x09, 0x10, 0x8D, 0x07, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x19, 0x8D, 0x05, 0x20)          # w = 1

    a.label("wait_clr")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x70, "wait_clr")

    # 0..15 cycle phase sweep so sprite 0 hit sweeps across dummy vs real read of LDA abs,X
    a.align_page()
    a.emit(0xE6, 0x03)                            # INC $03
    a.emit(0xA5, 0x03)
    a.emit(0x4A, 0xB0, 0x00)                      # +1
    a.emit(0x4A, 0x90, 0x02, 0x24, 0x00)          # +2
    a.emit(0x4A, 0x90, 0x03, 0x24, 0x00, 0xEA)    # +4
    a.emit(0x4A, 0x90, 0x06, 0x24, 0x00, 0x24, 0x00, 0x24, 0x00)  # +8

    a.emit(0xA9, 0x13, 0x8D, 0x05, 0x20)          # w = 1
    a.emit(0xA5, 0x03, 0x29, 0x01)
    a.branch(0xD0, "odd_poll")

    a.emit(0xA2, 0x08)                            # X = $08 -> $20FA + $08: dummy $2002, real $2102
    a.label("poll_even")
    a.emit(0xBD, 0xFA, 0x20)                      # LDA $20FA,X (5)
    a.emit(0x29, 0x40)                            # AND #$40 (2)
    a.branch(0xF0, "poll_even")                   # BEQ (3) = 10 cycles
    a.jmp("after_hit")

    a.label("odd_poll")
    a.emit(0xA2, 0xF8)                            # X = $F8 -> $200A + $F8: dummy $2002, real $2102
    a.label("poll_odd")
    a.emit(0xBD, 0x0A, 0x20)                      # LDA $200A,X (5)
    a.emit(0x29, 0x40)                            # AND #$40 (2)
    a.branch(0xF0, "poll_odd")                    # BEQ (3) = 10 cycles

    a.label("after_hit")
    a.emit(0xA2, 0x08, 0xBD, 0xFA, 0x20, 0x45, 0x10, 0x85, 0x10)
    a.emit(0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)

    # Also poll sprite overflow using LDA $20FA,X
    a.emit(0xA2, 0x08)
    a.label("poll_ovf")
    a.emit(0xBD, 0xFA, 0x20)
    a.emit(0x29, 0x20)
    a.branch(0xF0, "poll_ovf")

    a.emit(0xA5, 0x10, 0x09, 0x20, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)
    a.label("irq")
    a.emit(0x40)
    return ines(a.build(16384, nmi_label="nmi", irq_label="irq"), patterned_chr(), mapper=0, flags6=1)


def dmc_polling_rom(dmc_irq=False):
    """32 KiB NROM image that plays a fast APU DMC sample from `$C000` continuously
    (either looping or firing DMC IRQs mid-poll) while running 7-cycle and 9-cycle
    `$2002` polling loops across sprite 0 hit and sprite overflow."""
    a = Asm(0x8000)
    emit_sprite_setup(a, spr0_y=95, spr0_tile=2, spr0_attr=0, spr0_x=40, ovf_y=150, ctrl=0x80, mask=0x1E)

    # Start DMC playback at fastest rate ($0F): 54 cycles/bit = 432 cycles/byte fetch
    if dmc_irq:
        a.emit(0xA9, 0x8F, 0x8D, 0x10, 0x40)      # IRQ enabled, no loop, rate $F
        a.emit(0xA9, 0x20, 0x8D, 0x11, 0x40)      # direct load = $20
        a.emit(0xA9, 0x00, 0x8D, 0x12, 0x40)      # sample addr = $C000
        a.emit(0xA9, 0x02, 0x8D, 0x13, 0x40)      # length = 33 bytes (~2 IRQs/frame)
        a.emit(0xA9, 0x11, 0x8D, 0x15, 0x40)      # enable DMC + pulse 1
        a.emit(0x58)                              # CLI
    else:
        a.emit(0xA9, 0x4F, 0x8D, 0x10, 0x40)      # loop enabled, no IRQ, rate $F
        a.emit(0xA9, 0x20, 0x8D, 0x11, 0x40)      # direct load = $20
        a.emit(0xA9, 0x00, 0x8D, 0x12, 0x40)      # sample addr = $C000
        a.emit(0xA9, 0x10, 0x8D, 0x13, 0x40)      # length = 257 bytes
        a.emit(0xA9, 0x11, 0x8D, 0x15, 0x40)      # enable DMC + pulse 1

    a.label("frame")
    a.emit(0xA5, 0x00, 0xC5, 0x01)
    a.branch(0xF0, "frame")
    a.emit(0x85, 0x01)

    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xAD, 0x07, 0x02, 0x18, 0x69, 0x05, 0x29, 0x7F, 0x09, 0x10, 0x8D, 0x07, 0x02)
    a.emit(0xAD, 0x03, 0x02, 0x18, 0x69, 0x03, 0x29, 0x3F, 0x09, 0x20, 0x8D, 0x03, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x15, 0x8D, 0x05, 0x20)

    a.label("wait_clr")
    a.emit(0x2C, 0x02, 0x20)
    a.branch(0x70, "wait_clr")

    a.align_page()
    a.emit(0xA5, 0x01, 0x29, 0x01)
    a.branch(0xD0, "poll_hit9")

    a.label("poll_hit7")
    a.emit(0x2C, 0x02, 0x20)                      # 7-cycle loop while DMC fetches run
    a.branch(0x50, "poll_hit7")
    a.jmp("after_hit")

    a.label("poll_hit9")
    a.emit(0xAD, 0x02, 0x20, 0x29, 0x40)          # 9-cycle loop while DMC fetches run
    a.branch(0xF0, "poll_hit9")

    a.label("after_hit")
    a.emit(0xAD, 0x02, 0x20, 0x45, 0x10, 0x85, 0x10)
    a.emit(0x8D, 0x05, 0x20, 0xA9, 0x00, 0x8D, 0x05, 0x20)

    a.label("poll_ovf")
    a.emit(0xAD, 0x02, 0x20, 0x29, 0x20)
    a.branch(0xF0, "poll_ovf")

    a.emit(0xA0, 120)
    a.label("poll_tail")
    a.emit(0xAD, 0x02, 0x20, 0x45, 0x11, 0x85, 0x11, 0x88)
    a.branch(0xD0, "poll_tail")

    a.emit(0xA5, 0x10, 0x45, 0x11, 0x45, 0x04)
    a.emit(0x09, 0x20, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.jmp("frame")

    a.label("nmi")
    a.emit(0xE6, 0x00, 0x40)

    a.label("irq")
    a.emit(0x48)                                  # PHA
    a.emit(0xA9, 0x01, 0x8D, 0x15, 0x40)          # ack DMC IRQ & stop DMC
    a.emit(0xA9, 0x11, 0x8D, 0x15, 0x40)          # restart DMC sample
    a.emit(0xE6, 0x04)                            # INC $04
    a.emit(0x68, 0x40)                            # PLA; RTI

    prg = bytearray(a.build(32768, nmi_label="nmi", irq_label="irq"))
    # Non-trivial DMC sample waveform at $C000..$C1FF (offset 0x4000..0x41FF)
    for i in range(512):
        prg[0x4000 + i] = (i * 53 + 0x55) & 0xFF
    return ines(bytes(prg), patterned_chr(), mapper=0, flags6=1)


def dmc_whole_picture_poll_rom():
    """32 KiB NROM image that plays a fast looping APU DMC sample from `$C000`
    while polling `$2002` continuously (`BIT $2002; BPL`) across the entire
    visible picture (scanlines 0..240) into vblank, with no sprite 0 hit or
    overflow breaking the polling loop."""
    a = Asm(0x8000)
    emit_sprite_setup(a, spr0_y=120, spr0_tile=1, spr0_attr=0, spr0_x=40, ovf_y=None, ctrl=0x00, mask=0x1E)
    # Move sprite 0 off-screen so `$2002` stays steady across all 240 visible scanlines
    a.emit(0xA9, 0xFF, 0x8D, 0x00, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40)

    # Start continuous looping DMC playback at fastest rate ($0F = 432 cycles/byte)
    a.emit(0xA9, 0x4F, 0x8D, 0x10, 0x40)
    a.emit(0xA9, 0x20, 0x8D, 0x11, 0x40)
    a.emit(0xA9, 0x00, 0x8D, 0x12, 0x40)
    a.emit(0xA9, 0x10, 0x8D, 0x13, 0x40)
    a.emit(0xA9, 0x11, 0x8D, 0x15, 0x40)
    a.emit(0x2C, 0x02, 0x20)                      # clear any pending VBL before first wait

    a.align_page()
    a.label("wait_vbl")
    a.emit(0x2C, 0x02, 0x20)                      # BIT $2002 (4)
    a.branch(0x10, "wait_vbl")                    # BPL wait_vbl (3) -> 7-cycle whole-picture poll

    # Vblank reached: update OAM (move sprite 1), reset scroll, nudge pulse 1, resume polling
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xAD, 0x07, 0x02, 0x18, 0x69, 0x07, 0x8D, 0x07, 0x02)
    a.emit(0xAD, 0x04, 0x02, 0x18, 0x69, 0x05, 0x29, 0x7F, 0x09, 0x20, 0x8D, 0x04, 0x02)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0x8D, 0x05, 0x20, 0x8D, 0x05, 0x20)
    a.emit(0xAD, 0x07, 0x02, 0x09, 0x20, 0x8D, 0x02, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x03, 0x40)
    a.jmp("wait_vbl")

    a.label("nmi")
    a.emit(0x40)
    a.label("irq")
    a.emit(0x40)

    prg = bytearray(a.build(32768, nmi_label="nmi", irq_label="irq"))
    for i in range(512):
        prg[0x4000 + i] = (i * 71 + 0x33) & 0xFF
    return ines(bytes(prg), patterned_chr(), mapper=0, flags6=1)


def rnm_movie(rom_bytes, frames, dot_offset=0, microphone=False, pad_frames=None):
    lines = [
        "rnm 1",
        "rom-sha256 " + hashlib.sha256(rom_bytes).hexdigest(),
        "region ntsc",
        "power-on.ram fill:00",
        "power-on.alignment 0",
        f"power-on.dot-offset {dot_offset}",
        "port0 gamepad",
        "port1 gamepad",
        "port2 none",
    ]
    if microphone:
        lines.append("microphone 1")
    if pad_frames is not None:
        pad_chars = "RLDUTSBA"
        for p0, p1 in pad_frames:
            s0 = "".join(ch if p0 & (1 << (7 - i)) else "." for i, ch in enumerate(pad_chars))
            s1 = "".join(ch if p1 & (1 << (7 - i)) else "." for i, ch in enumerate(pad_chars))
            lines.append(f"f . {s0} {s1}")
    else:
        for _ in range(frames):
            lines.append("f . ........ ........")
    return "\n".join(lines) + "\n"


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


class QuickStatusPollTest(unittest.TestCase):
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

    def check_both(self, rom_bytes, tag, frames, *extra, min_pictures=None):
        rom_path = self.write(tag + ".nes", rom_bytes)
        cov_path = self.path(tag + ".cov")
        fast = self.run_mode(rom_path, tag + "_fast", *extra)
        slow = self.run_mode(rom_path, tag + "_slow", "--coverage", cov_path, *extra)
        self.assertEqual(fast[1], slow[1], f"console state diverged ({tag}, {extra})")
        self.assertEqual(fast[2], slow[2], f"audio diverged ({tag}, {extra})")
        self.assertEqual(fast[0], slow[0], f"video hashes diverged ({tag}, {extra})")
        if min_pictures is not None:
            pictures = {part for part in fast[0].split() if part.startswith(b"sha256=")}
            self.assertGreater(len(pictures), min_pictures, f"pictures did not vary ({tag})")
        return parse_coverage(cov_path)

    def test_bit_2002_bpl_loop(self):
        cov = self.check_both(bit_bpl_rom(), "bit_bpl", 20, "--frames", "20", min_pictures=8)
        self.assertGreater(cov.get("ppu.r2002.total", 0), 5000)

    def test_sprite0_and_overflow_ntsc(self):
        cov = self.check_both(polling_rom(), "ntsc_poll", 25, "--frames", "25", min_pictures=12)
        self.assertGreater(cov.get("ppu.spr0_hit.sets", 0), 10)
        self.assertGreater(cov.get("ppu.sprite_overflow.sets", 0), 10)

    def test_sprite0_and_overflow_pal(self):
        cov = self.check_both(polling_rom(), "pal_poll", 25, "--frames", "25", "--region", "pal", min_pictures=12)
        self.assertGreater(cov.get("ppu.spr0_hit.sets", 0), 10)
        self.assertGreater(cov.get("ppu.sprite_overflow.sets", 0), 10)

    def test_vblank_start_every_dot(self):
        rom = vblank_dots_rom()
        seen_dots = {}
        vbl_sup = 0
        nmi_sup = 0
        for dot_offset in (0, 1, 2):
            with self.subTest(dot_offset=dot_offset):
                movie = self.write(f"vbl_{dot_offset}.rnm", rnm_movie(rom, 72, dot_offset=dot_offset))
                cov = self.check_both(rom, f"vbl_{dot_offset}", 72, "--movie", movie, min_pictures=6)
                for key, val in cov.items():
                    if key.startswith("ppu.r2002.s"):
                        seen_dots[key] = seen_dots.get(key, 0) + val
                vbl_sup += cov.get("ppu.vbl_suppressed", 0)
                nmi_sup += cov.get("ppu.nmi_suppressed", 0)
        for required in (
            "ppu.r2002.s240.d340",
            "ppu.r2002.s241.d000",
            "ppu.r2002.s241.d001",
            "ppu.r2002.s241.d002",
            "ppu.r2002.s241.d003",
        ):
            self.assertGreater(seen_dots.get(required, 0), 0, f"missed VBlank boundary dot {required}")
        self.assertGreater(vbl_sup, 0, "expected at least one VBlank suppression hit")
        self.assertGreater(nmi_sup, 0, "expected at least one NMI suppression hit")

    def test_two_reads_in_one_instruction(self):
        cov = self.check_both(two_reads_rom(), "two_reads", 25, "--frames", "25", min_pictures=8)
        self.assertGreater(cov.get("opcode.BD", 0), 0, "expected LDA abs,X executions")
        self.assertGreater(cov.get("opcode.EE", 0), 0, "expected INC abs executions")
        self.assertGreater(cov.get("opcode.FE", 0), 0, "expected INC abs,X executions")
        self.assertGreater(cov.get("reg.2002.mirror_read", 0), 0, "expected $2002 mirror reads")
        self.assertGreater(cov.get("reg.2002.write", 0), 0, "expected $2002 RMW writes")

    def test_mmc3_irq_while_polling(self):
        cov = self.check_both(mmc3_polling_rom(), "mmc3_poll", 25, "--frames", "25", min_pictures=12)
        self.assertGreater(cov.get("int.irq", 0), 50, "expected MMC3 scanline IRQs during polling")
        self.assertGreater(cov.get("ppu.r2002.total", 0), 2000)

    def test_famicom_polling(self):
        nrom = polling_rom(read_pads=True)
        mmc3 = mmc3_polling_rom()
        pad_frames = [((i * 29 + 3) & 0xFF, ((i * 17) & 0xF3) | (0x08 if (i // 4) % 2 == 1 else 0x00)) for i in range(25)]
        for console in ("famicom", "av-famicom", "nes-101"):
            with self.subTest(rom="nrom", console=console):
                self.check_both(nrom, f"fc_nrom_{console}", 25, "--frames", "25", "--console", console, min_pictures=12)
        with self.subTest(rom="nrom", console="famicom-mic"):
            movie = self.write("fc_mic.rnm", rnm_movie(nrom, 25, microphone=True, pad_frames=pad_frames))
            self.check_both(nrom, "fc_nrom_mic", 25, "--console", "famicom", "--movie", movie, min_pictures=12)
        with self.subTest(rom="mmc3", console="famicom"):
            movie = self.write("fc_mmc3.rnm", rnm_movie(mmc3, 25, microphone=True, pad_frames=pad_frames))
            self.check_both(mmc3, "fc_mmc3_mic", 25, "--console", "famicom", "--movie", movie, min_pictures=12)

    def test_poll_loop_lengths_7_9_16(self):
        for cycles in (7, 9, 16):
            with self.subTest(cycles=cycles):
                cov = self.check_both(
                    poll_loop_rom(cycles), f"loop_{cycles}", 20, "--frames", "20", min_pictures=8
                )
                self.assertGreater(cov.get("ppu.spr0_hit.sets", 0), 10)
                self.assertGreater(cov.get("ppu.r2002.total", 0), 2000)

    def test_sprite0_empty_rows_and_heights_8_16(self):
        cases = [
            ("8x8_empty_rows", 2, 0x00, 40, 0x80, True),
            ("8x8_all_empty", 5, 0x00, 40, 0x80, False),
            ("8x16_empty_top_tile", 6, 0x00, 40, 0xA0, True),
            ("8x16_top_hit", 10, 0x00, 40, 0xA0, True),
            ("8x16_vflip_hflip", 6, 0xC0, 40, 0xA0, True),
            ("8x16_all_empty", 8, 0x00, 40, 0xA0, False),
        ]
        for name, tile, attr, x, ctrl, expect_hit in cases:
            with self.subTest(case=name):
                rom = sprite0_shape_rom(tile, attr, x, ctrl, 0x1E, expect_hit)
                cov = self.check_both(rom, f"shape_{name}", 20, "--frames", "20", min_pictures=8)
                self.assertGreater(cov.get("ppu.r2002.total", 0), 2000)
                if expect_hit:
                    self.assertGreater(cov.get("ppu.spr0_hit.sets", 0), 10)
                else:
                    self.assertEqual(cov.get("ppu.spr0_hit.sets", 0), 0)

    def test_sprite0_first_and_last_column(self):
        cases = [
            ("col0_unclipped", 3, 0, 0x1E, True),
            ("col0_left8_clipped_miss", 1, 0, 0x18, False),
            ("col8_left8_clipped_hit", 1, 1, 0x18, True),
            ("col254_bit0_hit", 4, 247, 0x1E, True),
            ("col254_bit7_hit", 3, 254, 0x1E, True),
            ("col255_no_hit", 1, 255, 0x1E, False),
            ("col255_bit0_no_hit", 4, 248, 0x1E, False),
        ]
        for name, tile, x, mask, expect_hit in cases:
            with self.subTest(case=name):
                rom = sprite0_shape_rom(tile, 0x00, x, 0x80, mask, expect_hit)
                cov = self.check_both(rom, f"col_{name}", 20, "--frames", "20", min_pictures=8)
                self.assertGreater(cov.get("ppu.r2002.total", 0), 2000)
                if expect_hit:
                    self.assertGreater(cov.get("ppu.spr0_hit.sets", 0), 10)
                else:
                    self.assertEqual(cov.get("ppu.spr0_hit.sets", 0), 0)

    def test_lda_abs_x_double_2002_early_poll(self):
        cov = self.check_both(
            lda_abs_x_double_2002_rom(), "lda_abs_x_double", 25, "--frames", "25", min_pictures=8
        )
        self.assertGreater(cov.get("opcode.BD", 0), 500)
        self.assertGreater(cov.get("reg.2002.mirror_read", 0), 500)
        self.assertGreater(cov.get("ppu.spr0_hit.sets", 0), 15)
        self.assertGreater(cov.get("ppu.sprite_overflow.sets", 0), 15)

    def test_polling_while_dmc_sample_plays(self):
        with self.subTest(mode="looping"):
            cov = self.check_both(
                dmc_polling_rom(dmc_irq=False), "dmc_loop_poll", 25, "--frames", "25", min_pictures=8
            )
            self.assertGreater(cov.get("apu.enable.dmc", 0), 0)
            self.assertGreater(cov.get("dma.dmc.read_cycles", 0), 100)
            self.assertGreater(cov.get("ppu.r2002.total", 0), 2000)
            self.assertGreater(cov.get("ppu.spr0_hit.sets", 0), 10)
        with self.subTest(mode="dmc_irq"):
            cov = self.check_both(
                dmc_polling_rom(dmc_irq=True), "dmc_irq_poll", 25, "--frames", "25", min_pictures=8
            )
            self.assertGreater(cov.get("apu.enable.dmc", 0), 0)
            self.assertGreater(cov.get("dma.dmc.read_cycles", 0), 100)
            self.assertGreater(cov.get("apu.dmc_irq_asserted", 0), 5)
            self.assertGreater(cov.get("int.irq", 0), 5)
            self.assertGreater(cov.get("ppu.r2002.total", 0), 2000)
            self.assertGreater(cov.get("ppu.spr0_hit.sets", 0), 10)

    def test_dmc_sample_poll_whole_picture(self):
        rom = dmc_whole_picture_poll_rom()
        for console in ("nes-001", "famicom"):
            with self.subTest(console=console):
                cov = self.check_both(
                    rom, f"dmc_whole_{console}", 20, "--frames", "20", "--console", console, min_pictures=10
                )
                self.assertGreater(cov.get("apu.enable.dmc", 0), 0)
                self.assertGreater(cov.get("dma.dmc.read_cycles", 0), 500)
                self.assertGreater(cov.get("ppu.r2002.total", 0), 40000)
                self.assertEqual(cov.get("ppu.spr0_hit.sets", 0), 0)


if __name__ == "__main__":
    unittest.main()
