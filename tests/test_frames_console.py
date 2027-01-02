"""Fast block execution vs single cycles on non-standard consoles (`--console famicom`, `av-famicom`,
`nes-101`, and `nes-001` baseline): controller wiring, M2-gated /OE during DMA register conflicts,
open-bus bits on `$4016`, delayed strobes, Famicom microphone, and banked MMC3 cartridges.

Every test runs the same image through the block path (`crates/quick`, `quick::run_frame_wired`) and
through single cycles (`--coverage`), checking bit-for-bit equality of the final savestate, the WAV
audio output, and every frame's picture hash.
https://www.nesdev.org/wiki/Controller_reading
https://www.nesdev.org/wiki/Standard_controller#Famicom
https://www.nesdev.org/wiki/DMA#Register_conflicts"""
import hashlib
import os
import random
import subprocess
import tempfile
import unittest

from harness import RATNES, ines, ratnes
from test_dma_registers import image as sample_rom

MODELS = ("nes-001", "nes-101", "av-famicom", "famicom")
PAD_CHARS = "RLDUTSBA"


class Asm:
    """Tiny two-pass 6502 assembler so branch displacements and jump targets cannot drift."""

    def __init__(self, origin):
        self.origin = origin
        self.buf = bytearray()
        self.labels = {}
        self.fixups = []

    def pc(self):
        return self.origin + len(self.buf)

    def label(self, name):
        assert name not in self.labels, name
        self.labels[name] = self.pc()

    def emit(self, *data):
        self.buf.extend(data)

    def branch(self, opcode, target):
        self.buf.append(opcode)
        self.fixups.append(("rel", len(self.buf), target))
        self.buf.append(0)

    def jump(self, opcode, target):
        self.buf.append(opcode)
        self.fixups.append(("abs", len(self.buf), target))
        self.buf.extend((0, 0))

    def finish(self):
        for kind, pos, target in self.fixups:
            addr = self.labels[target]
            if kind == "rel":
                rel = addr - (self.origin + pos + 1)
                assert -128 <= rel <= 127, (target, rel)
                self.buf[pos] = rel & 0xFF
            else:
                self.buf[pos] = addr & 0xFF
                self.buf[pos + 1] = addr >> 8
        return bytes(self.buf)


def emit_mix(a):
    """Mixes A into the 16-bit PRNG state at $10/$11 so every read bit steers pictures and sound."""
    a.emit(0x45, 0x10)                       # EOR $10
    a.emit(0xD0, 0x02, 0xA9, 0x5D)           # BNE +2; LDA #$5D
    a.emit(0x85, 0x10)                       # STA $10
    a.emit(0x46, 0x11, 0x66, 0x10)           # LSR $11; ROR $10
    a.emit(0x90, 0x06)                       # BCC +6
    a.emit(0xA5, 0x11, 0x49, 0xB4, 0x85, 0x11)  # $11 ^= $B4


def emit_ppu_init(a, ctrl=0x80):
    """Waits two VBlanks (so NES-001/NES-101/AV Famicom finish warmup), fills nametable, palette,
    and sprite page $0200, then turns rendering and NMI on."""
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)     # SEI; CLD; LDX #$FF; TXS
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20)
    a.emit(0xA9, 0x40, 0x8D, 0x17, 0x40)     # disable APU frame IRQ
    a.emit(0xAD, 0x02, 0x20)                 # clear VBlank flag
    for idx in range(2):
        lbl = f"vbl_{idx}"
        a.label(lbl)
        a.emit(0x2C, 0x02, 0x20)
        a.branch(0x10, lbl)                  # BPL
    a.emit(0xA9, 0x5D, 0x85, 0x10, 0xA9, 0xC3, 0x85, 0x11)
    a.emit(0xA9, 0x00, 0x85, 0x14, 0x85, 0x15)
    # Fill nametable $2000 (1 KiB) with varied tiles.
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    a.emit(0xA0, 0x04, 0xA2, 0x00)
    a.label("nt_fill")
    a.emit(0x8A, 0x45, 0x10, 0x8D, 0x07, 0x20, 0xE8)
    a.branch(0xD0, "nt_fill")
    a.emit(0x88)
    a.branch(0xD0, "nt_fill")
    # Palette $3F00-$3F1F.
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    a.emit(0xA2, 0x20)
    a.label("pal_fill")
    a.emit(0x8A, 0x09, 0x11, 0x29, 0x3F, 0x8D, 0x07, 0x20, 0xCA)
    a.branch(0xD0, "pal_fill")
    # Sprite page $0200-$02FF.
    a.emit(0xA2, 0x00)
    a.label("oam_fill")
    a.emit(0x8A, 0x29, 0x7F, 0x9D, 0x00, 0x02, 0xE8)
    a.branch(0xD0, "oam_fill")
    # Enable pulse/triangle/noise channels and PPU rendering.
    a.emit(0xA9, 0x0F, 0x8D, 0x15, 0x40)
    a.emit(0xA9, 0x9F, 0x8D, 0x00, 0x40)     # pulse 1 volume
    a.emit(0xA9, 0x8F, 0x8D, 0x04, 0x40)     # pulse 2 volume
    a.emit(0xA9, 0x00, 0x8D, 0x05, 0x20, 0x8D, 0x05, 0x20)
    a.emit(0xA9, ctrl, 0x8D, 0x00, 0x20)
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)


def pattern_chr(size, seed):
    return random.Random(seed).getrandbits(8 * size).to_bytes(size, "little")


def pads_rom():
    """Exercises $4016/$4017 reading in varied ways across frames:
    - normal strobe + 10 reads of both ports interleaved with block-executable RAM work
    - delayed strobes across odd and even block delays (GET and PUT alignments)
    - open-bus reads via STA $2002 + LDA $3F17,X (X=$FF) with rotating bytes ($00,$04,$18,$3F,$54,$FF)
    - indirect-indexed reads LDA ($00),Y and RMW INC $4016 / DEC $4017
    - pad reads immediately after APU writes ($4000-$400F)
    - OAM DMA ($4014) in VBlank (both with strobe low and strobe high)."""
    a = Asm(0xC000)
    a.label("reset")
    emit_ppu_init(a, ctrl=0x80)
    a.emit(0xA9, 0x16, 0x85, 0x00, 0xA9, 0x40, 0x85, 0x01)  # ($00) = $4016
    a.emit(0xA9, 0x00, 0x85, 0x16)           # index into open-bus byte table

    a.label("main")
    # 1. Standard strobe + 10 reads of $4016 and $4017 with plain RAM work between reads.
    a.emit(0xA9, 0x01, 0x8D, 0x16, 0x40)
    a.emit(0xA9, 0x00, 0x8D, 0x16, 0x40)
    a.emit(0xA2, 0x0A)
    a.label("read10")
    a.emit(0xAD, 0x16, 0x40)                 # LDA $4016
    emit_mix(a)
    a.emit(0xE6, 0x20, 0xE6, 0x21, 0xA5, 0x20, 0x18, 0x65, 0x21, 0x85, 0x22)
    a.emit(0xAD, 0x17, 0x40)                 # LDA $4017
    emit_mix(a)
    a.emit(0xCA)
    a.branch(0xD0, "read10")

    # 2. Delayed strobe with even and odd block delays (exercises gated ports during blocks).
    a.emit(0xA9, 0x01, 0x8D, 0x16, 0x40)
    a.emit(0xA5, 0x14, 0x29, 0x01)           # vary alignment by frame parity
    a.branch(0xF0, "even_delay")
    a.emit(0xEA)                             # +2 cycles (Wait: 1-byte NOP = 2 cycles; BIT $00 = 3 cycles!)
    a.emit(0x24, 0x00)                       # BIT $00 (3 cycles -> flips GET/PUT parity)
    a.label("even_delay")
    a.emit(0xA2, 0x08)
    a.label("strobe_wait")
    a.emit(0xE6, 0x23, 0xCA)                 # plain RAM block while strobe is high
    a.branch(0xD0, "strobe_wait")
    a.emit(0xAD, 0x16, 0x40)
    emit_mix(a)
    a.emit(0xAD, 0x17, 0x40)
    emit_mix(a)
    a.emit(0xA9, 0x00, 0x8D, 0x16, 0x40)
    a.emit(0xA2, 0x06)
    a.label("after_delay")
    a.emit(0xAD, 0x16, 0x40)
    emit_mix(a)
    a.emit(0xAD, 0x17, 0x40)
    emit_mix(a)
    a.emit(0xCA)
    a.branch(0xD0, "after_delay")

    # 3. Open-bus reads of $4016 via PPU latch + page-crossing LDA $3F17,X (X=$FF -> dummy $3F16, read $4016).
    a.emit(0xA6, 0x16)
    a.emit(0xBD)                             # LDA open_table,X
    a.fixups.append(("abs", len(a.buf), "open_table"))
    a.emit(0x00, 0x00)
    a.emit(0x8D, 0x02, 0x20)                 # write byte to PPU io_latch
    a.emit(0xA2, 0xFF, 0xBD, 0x17, 0x3F)     # dummy read $3F16 puts latch on bus; real read $4016
    emit_mix(a)
    a.emit(0xE6, 0x16, 0xA5, 0x16, 0x29, 0x07, 0x85, 0x16)

    # 4. Indirect-indexed read LDA ($00),Y and RMW INC $4016 / DEC $4017 + APU write before read.
    a.emit(0xA5, 0x10, 0x8D, 0x02, 0x40)     # pulse 1 timer low (APU sounding access)
    a.emit(0xA5, 0x11, 0x29, 0x07, 0x09, 0x08, 0x8D, 0x03, 0x40)  # pulse 1 timer high
    a.emit(0xA0, 0x00, 0xB1, 0x00)           # LDA ($00),Y -> $4016
    emit_mix(a)
    a.emit(0xA0, 0x01, 0xB1, 0x00)           # LDA ($00),Y -> $4017
    emit_mix(a)
    a.emit(0xEE, 0x16, 0x40)                 # INC $4016 (read + dummy write + write)
    a.emit(0xCE, 0x17, 0x40)                 # DEC $4017
    a.emit(0xAD, 0x16, 0x40)
    emit_mix(a)
    a.emit(0xAD, 0x17, 0x40)
    emit_mix(a)

    # 5. Update sprites and wait for NMI; leave strobe high every 4th frame to test copy fallback too.
    a.emit(0xA6, 0x14, 0xA5, 0x10, 0x9D, 0x00, 0x02)
    a.emit(0xA5, 0x11, 0x9D, 0x03, 0x02)
    a.emit(0xA5, 0x14, 0x29, 0x03)
    a.branch(0xD0, "strobe_low")
    a.emit(0xA9, 0x01, 0x8D, 0x16, 0x40)
    a.label("strobe_low")
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")
    a.emit(0xA9, 0x00, 0x8D, 0x16, 0x40)     # clear strobe after NMI OAM DMA
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48, 0x8A, 0x48)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)     # OAMADDR = 0
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)     # OAM DMA in VBlank (uses quick::copy when strobe=0)
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x20)     # scroll X from mixed pad state
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)     # scroll Y from mixed pad state
    a.emit(0xA5, 0x11, 0x8D, 0x06, 0x40)     # pulse 2 timer low
    a.emit(0xA5, 0x10, 0x29, 0x07, 0x09, 0x10, 0x8D, 0x07, 0x40)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0xAA, 0x68, 0x40)

    a.label("irq")
    a.emit(0x40)

    a.label("open_table")
    a.emit(0x00, 0x04, 0x18, 0x3F, 0x54, 0xFF, 0x1C, 0xA5)

    code = a.finish()
    prg = bytearray(b"\xEA" * 16384)
    prg[:len(code)] = code
    for off, name in ((0x3FFA, "nmi"), (0x3FFC, "reset"), (0x3FFE, "irq")):
        addr = a.labels[name]
        prg[off:off + 2] = bytes((addr & 0xFF, addr >> 8))
    return ines(prg, pattern_chr(8192, 101))


def dmc_pads_rom():
    """Runs DMC at maximum rate ($4010=$0F, looping) while continuously strobing and reading
    $4016/$4017 at shifting cycle offsets alongside OAM DMA and rendering. On the Famicom, M2-gated
    /OE clocks the pad on every repeated read cycle during DMC halts, unlike AV Famicom / NES."""
    a = Asm(0xC000)
    a.label("reset")
    emit_ppu_init(a, ctrl=0x80)
    # Start looping DMC sample at rate $0F (54 cycles) with IRQ disabled.
    a.emit(0xA9, 0x4F, 0x8D, 0x10, 0x40)     # loop=1, rate=$0F
    a.emit(0xA9, 0x00, 0x8D, 0x12, 0x40)     # sample addr $C000
    a.emit(0xA9, 0x0F, 0x8D, 0x13, 0x40)     # length 241 bytes
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)     # enable DMC + channels

    a.label("main")
    # Shift delay by 1..16 cycles each iteration to sweep across every DMC/APU phase.
    a.emit(0xE6, 0x15, 0xA5, 0x15, 0x29, 0x0F, 0xAA, 0xE8)
    a.label("sweep")
    a.emit(0x24, 0x00, 0xCA)                 # 5-cycle steps (odd -> hits both GET & PUT!)
    a.branch(0xD0, "sweep")
    a.emit(0xA9, 0x01, 0x8D, 0x16, 0x40)
    a.emit(0xA9, 0x00, 0x8D, 0x16, 0x40)
    a.emit(0xA2, 0x08)
    a.label("poll")
    a.emit(0xAD, 0x16, 0x40)                 # collides with DMC DMA fetches
    a.emit(0x29, 0x01)                       # mask to bit 0 so difference between famicom & av-famicom is pure /OE gating!
    emit_mix(a)
    a.emit(0xAD, 0x17, 0x40)
    a.emit(0x29, 0x01)
    emit_mix(a)
    a.emit(0xCA)
    a.branch(0xD0, "poll")
    # Write mixed state into sprite page and pulse 1.
    a.emit(0xA6, 0x15, 0xA5, 0x10, 0x9D, 0x00, 0x02)
    a.emit(0xA5, 0x10, 0x8D, 0x02, 0x40)
    a.emit(0xA5, 0x11, 0x29, 0x07, 0x09, 0x08, 0x8D, 0x03, 0x40)
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)     # OAM DMA while DMC is active
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x40)

    code = a.finish()
    prg = bytearray((i * 41 ^ 0x5A) & 0xFF for i in range(16384))
    prg[:len(code)] = code
    for off, name in ((0x3FFA, "nmi"), (0x3FFC, "reset"), (0x3FFE, "irq")):
        addr = a.labels[name]
        prg[off:off + 2] = bytes((addr & 0xFF, addr >> 8))
    return ines(prg, pattern_chr(8192, 202))


def mic_rom():
    """Samples $4016 (microphone D2 + open-bus D3-D4 + pad 1 D0) both during long instruction blocks
    (when PPU/APU lag behind) and around NMI/OAM DMA, plus reads pad 2 ($4017) to verify Select/Start
    stay masked on the Famicom."""
    a = Asm(0xC000)
    a.label("reset")
    emit_ppu_init(a, ctrl=0x80)
    a.label("main")
    # Sample $4016 eight times separated by ~300-cycle plain-RAM blocks so Wiring::at reads cycles
    # across microphone half-period boundaries while chips lag behind.
    a.emit(0xA0, 0x08)
    a.label("mic_loop")
    a.emit(0xA2, 0x3C)
    a.label("burn")
    a.emit(0xE6, 0x30, 0xCA)                 # 8 cycles * 60 = 480 cycles of pure block execution
    a.branch(0xD0, "burn")
    a.emit(0xAD, 0x16, 0x40)                 # reads mic bit D2 + open-bus bits
    emit_mix(a)
    a.emit(0x88)
    a.branch(0xD0, "mic_loop")
    # Strobe and shift out pad 2 into $18 (to verify Select/Start stay 0 while blowing).
    a.emit(0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40)
    a.emit(0xA9, 0x00, 0x85, 0x18, 0xA2, 0x08)
    a.label("pad2")
    a.emit(0xAD, 0x17, 0x40, 0x4A, 0x26, 0x18)  # LSR A; ROL $18
    a.emit(0xAD, 0x16, 0x40)
    emit_mix(a)
    a.emit(0xCA)
    a.branch(0xD0, "pad2")
    a.emit(0xA5, 0x18)
    emit_mix(a)
    # Drive sprites and audio from mixed state, wait for next NMI.
    a.emit(0xA6, 0x14, 0xA5, 0x10, 0x9D, 0x00, 0x02)
    a.emit(0xA5, 0x10, 0x8D, 0x02, 0x40)
    a.emit(0xA5, 0x11, 0x29, 0x07, 0x09, 0x08, 0x8D, 0x03, 0x40)
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x40)

    code = a.finish()
    prg = bytearray(b"\xEA" * 16384)
    prg[:len(code)] = code
    for off, name in ((0x3FFA, "nmi"), (0x3FFC, "reset"), (0x3FFE, "irq")):
        addr = a.labels[name]
        prg[off:off + 2] = bytes((addr & 0xFF, addr >> 8))
    return ines(prg, pattern_chr(8192, 303))


def mmc3_pads_rom():
    """Mapper 4 (MMC3, 128 KiB PRG, 64 KiB CHR) with scanline IRQs, PRG/CHR bank switches, OAM DMA,
    open-bus reads, pad reads, and microphone sampling — exercises `go_on`, `alone_wired`, `run_block`,
    and `try_copy` together under `Wiring`."""
    a = Asm(0xE000)
    a.label("reset")
    # $2000 = $88: NMI on, BG at $0000, sprites at $1000 so A12 rises every scanline for MMC3 IRQ.
    emit_ppu_init(a, ctrl=0x88)
    a.emit(0xA9, 0x20, 0x8D, 0x00, 0xC0)     # IRQ latch = 32 scanlines
    a.emit(0x8D, 0x01, 0xC0)                 # IRQ reload
    a.emit(0x8D, 0x01, 0xE0)                 # IRQ enable
    a.emit(0x58)                             # CLI

    a.label("main")
    # Switch PRG bank at $8000 and CHR bank 0 from mixed PRNG state, read from banked PRG.
    a.emit(0xA9, 0x06, 0x8D, 0x00, 0x80)     # select R6 ($8000 PRG bank)
    a.emit(0xA5, 0x10, 0x29, 0x0D, 0x8D, 0x01, 0x80)
    a.emit(0xA6, 0x11, 0xBD, 0x00, 0x80)     # read byte from banked PRG
    emit_mix(a)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x80)     # select R0 (2 KiB CHR bank)
    a.emit(0xA5, 0x11, 0x29, 0x3E, 0x8D, 0x01, 0x80)
    # Read pads + open bus ($3F17,X with X=$FF).
    a.emit(0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40)
    a.emit(0xA2, 0x08)
    a.label("mmc3_pads")
    a.emit(0xAD, 0x16, 0x40)
    emit_mix(a)
    a.emit(0xAD, 0x17, 0x40)
    emit_mix(a)
    a.emit(0xCA)
    a.branch(0xD0, "mmc3_pads")
    a.emit(0xA5, 0x10, 0x8D, 0x02, 0x20)
    a.emit(0xA2, 0xFF, 0xBD, 0x17, 0x3F)
    emit_mix(a)
    # Plain RAM block + wait for NMI.
    a.emit(0xA2, 0x20)
    a.label("mmc3_work")
    a.emit(0xE6, 0x28, 0xCA)
    a.branch(0xD0, "mmc3_work")
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48, 0x8A, 0x48)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x10, 0x8D, 0x02, 0x40)
    a.emit(0xA5, 0x11, 0x29, 0x07, 0x09, 0x08, 0x8D, 0x03, 0x40)
    a.emit(0xA9, 0x28, 0x8D, 0x00, 0xC0)
    a.emit(0x8D, 0x01, 0xC0, 0x8D, 0x01, 0xE0)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0xAA, 0x68, 0x40)

    a.label("irq")
    a.emit(0x48)
    a.emit(0x8D, 0x00, 0xE0)                 # acknowledge MMC3 IRQ
    a.emit(0xA9, 0x30, 0x8D, 0x00, 0xC0)
    a.emit(0x8D, 0x01, 0xC0, 0x8D, 0x01, 0xE0)
    a.emit(0xAD, 0x16, 0x40)                 # read $4016 inside scanline IRQ
    emit_mix(a)
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0x68, 0x40)

    code = a.finish()
    prg = bytearray(pattern_chr(128 * 1024, 404))
    last = len(prg) - 0x2000
    prg[last:last + len(code)] = code
    for off, name in ((0x1FFA, "nmi"), (0x1FFC, "reset"), (0x1FFE, "irq")):
        addr = a.labels[name]
        prg[last + off:last + off + 2] = bytes((addr & 0xFF, addr >> 8))
    return ines(prg, pattern_chr(64 * 1024, 405), mapper=4)


def pad_str(bits):
    return "".join(ch if bits & (1 << (7 - i)) else "." for i, ch in enumerate(PAD_CHARS))


def rnm_movie(rom_bytes, frames, microphone=False, region="ntsc"):
    lines = [
        "rnm 1",
        "rom-sha256 " + hashlib.sha256(rom_bytes).hexdigest(),
        "region " + region,
        "power-on.ram fill:00",
        "power-on.alignment 0",
        "port0 gamepad",
        "port1 gamepad",
        "port2 none",
    ]
    if microphone:
        lines.append("microphone 1")
    for reset, p0, p1 in frames:
        lines.append(f"f {'r' if reset else '.'} {pad_str(p0)} {pad_str(p1)}")
    return "\n".join(lines) + "\n"


class ConsoleFastFrames(unittest.TestCase):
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

    def run_it(self, rom_path, name, *options):
        wav = self.path(name + ".wav")
        state = self.path(name + ".state")
        done = ratnes("run", rom_path, "--hash-every", "1", "--wav", wav, "--save-state", state, *options)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(wav, "rb") as f:
            sound = f.read()
        with open(state, "rb") as f:
            saved = f.read()
        return done.stdout, sound, saved

    def both(self, rom_path, frames, *options):
        blocks = self.run_it(rom_path, "blocks", *options)
        cycles = self.run_it(rom_path, "cycles", "--coverage", self.path("coverage.txt"), *options)
        self.assertEqual(blocks[2], cycles[2], ("console state mismatch", options))
        self.assertEqual(blocks[1], cycles[1], ("WAV sound mismatch", options))
        self.assertEqual(blocks[0], cycles[0], ("frame hashes mismatch", options))
        pictures = {part for part in blocks[0].split() if part.startswith(b"sha256=")}
        self.assertGreater(len(pictures), frames // 3, ("pictures did not vary", options))
        return blocks

    def test_pad_reading_modes_across_consoles(self):
        rom = pads_rom()
        rom_path = self.write("pads.nes", rom)
        frames = [
            (i == 22, (i * 37 + 5) & 0xFF, (i * 53 + 0x0C) & 0xFF)
            for i in range(45)
        ]
        movie = self.write("pads.rnm", rnm_movie(rom, frames))
        states = {}
        hashes = {}
        for console in MODELS:
            with self.subTest(console=console):
                res = self.both(rom_path, len(frames), "--console", console, "--movie", movie)
                hashes[console] = res[0]
                states[console] = res[2]
        # Every console model must affect execution (open bus 0 / 0x04 / 0x18, pad 2 S/T masking, reset).
        self.assertEqual(len(set(states.values())), len(MODELS), "all four console models should differ")
        self.assertEqual(len(set(hashes.values())), len(MODELS), "all four console models should differ in pictures")

    def test_dmc_dma_conflicts_on_pads(self):
        rom = dmc_pads_rom()
        rom_path = self.write("dmc_pads.nes", rom)
        states = {}
        hashes = {}
        for console in MODELS:
            with self.subTest(console=console):
                res = self.both(rom_path, 45, "--console", console, "--frames", "45")
                hashes[console] = res[0]
                states[console] = res[2]
        # With zero buttons pressed and only bit 0 mixed, Famicom still differs from AV Famicom solely
        # because M2-gated /OE clocks the pad on every repeated DMC-halted read cycle.
        self.assertNotEqual(states["famicom"], states["av-famicom"])
        self.assertNotEqual(hashes["famicom"], hashes["av-famicom"])

    def test_one_sample_across_controller_wirings(self):
        # One fetch of $C016 while the CPU is held at $4000. The three
        # console layouts put different data in the sample buffer. They
        # must remain different when a full frame runs in blocks.
        rom = bytearray(sample_rom(1, 0xFF))
        self.assertEqual(rom[16 + 11], 0x4F)  # LDA #$4F, STA $4010
        rom[16 + 11] = 0x0F  # don't loop
        path = self.write("one-sample.nes", rom)
        waves = {}
        for console in MODELS:
            options = ("--power-on-get-first", 0, "--console", console, "--frames", 2)
            blocks = self.run_it(path, "blocks", *options)
            cycles = self.run_it(path, "cycles", "--coverage", self.path("trace.txt"), *options)
            self.assertEqual(blocks[2], cycles[2], console)
            self.assertEqual(blocks[1], cycles[1], console)
            self.assertEqual(blocks[0], cycles[0], console)
            waves[console] = blocks[1]
        # AV Famicom and NES use different output circuits. NES-001 and
        # NES-101 use the same one, so only the extra D2 can differ here.
        self.assertNotEqual(waves["nes-001"], waves["nes-101"])
        self.assertEqual(waves["famicom"], waves["av-famicom"])

    def test_famicom_microphone(self):
        rom = mic_rom()
        rom_path = self.write("mic.nes", rom)
        blowing = [
            (i == 25, (i * 29 + 1) & 0xFF, ((i * 17) & 0xF3) | (0x08 if (i // 5) % 2 == 1 else 0x00))
            for i in range(50)
        ]
        silent = [(r, p0, p1 & ~0x08) for r, p0, p1 in blowing]
        blow_movie = self.write("blow.rnm", rnm_movie(rom, blowing, microphone=True))
        quiet_movie = self.write("quiet.rnm", rnm_movie(rom, silent, microphone=True))
        # Movie with `microphone 1` selects Famicom implicitly; verify both implicit and explicit flags.
        res_blow = self.both(rom_path, len(blowing), "--movie", blow_movie)
        res_blow_explicit = self.both(rom_path, len(blowing), "--console", "famicom", "--movie", blow_movie)
        self.assertEqual(res_blow, res_blow_explicit)
        res_quiet = self.both(rom_path, len(silent), "--movie", quiet_movie)
        self.assertNotEqual(res_blow[2], res_quiet[2], "blowing into the microphone must change the console state")
        self.assertNotEqual(res_blow[0], res_quiet[0], "blowing into the microphone must change the pictures")
        # Pad 2's Select and Start bits must stay masked on Famicom even while blowing.
        done = ratnes("run", rom_path, "--movie", blow_movie, "--peek", "0018")
        self.assertEqual(done.returncode, 0, done.stderr)
        pad2_seen = int(done.stdout.split(b"0018=")[1].split()[0], 16)
        # Bits arrive A, B, Select, Start, Up, Down, Left, Right shifted into $18 via LSR+ROL ->
        # Select (bit 2 -> shifted 5 times -> bit 5 = 0x20) and Start (bit 3 -> bit 4 = 0x10) are 0.
        self.assertEqual(pad2_seen & 0x30, 0, f"Famicom pad 2 leaked Select/Start: {pad2_seen:#04x}")

    def test_banked_mmc3_on_consoles(self):
        rom = mmc3_pads_rom()
        rom_path = self.write("mmc3.nes", rom)
        frames = [
            (False, (i * 19 + 3) & 0xFF, (i * 43 + 0x08) & 0xFF)
            for i in range(40)
        ]
        plain_movie = self.write("mmc3.rnm", rnm_movie(rom, frames, microphone=False))
        mic_movie = self.write("mmc3_mic.rnm", rnm_movie(rom, frames, microphone=True))
        for console in ("nes-101", "av-famicom", "famicom"):
            with self.subTest(console=console):
                self.both(rom_path, len(frames), "--console", console, "--movie", plain_movie)
        with self.subTest(console="famicom-mic"):
            self.both(rom_path, len(frames), "--movie", mic_movie)

    def test_pipe_matches_single_cycles_on_famicom(self):
        rom = pads_rom()
        rom_path = self.write("pipe_pads.nes", rom)
        frames = [(False, 0xA5, 0x5F)] * 15
        movie = self.write("pipe_pads.rnm", rnm_movie(rom, frames))
        cycles = self.run_it(rom_path, "pipe_cycles", "--coverage", self.path("cov.txt"),
                             "--console", "famicom", "--movie", movie)
        fast_state = self.path("pipe_fast.state")
        slow_state = self.path("pipe_slow.state")
        fast_cmds = ["step_n 10 a5 5f"] + ["step a5 5f"] * 5 + ["hash", f"save {fast_state}", "quit"]
        fast = subprocess.run([RATNES, "pipe", rom_path, "--console", "famicom"],
                              input=("\n".join(fast_cmds) + "\n").encode(), capture_output=True, timeout=120)
        self.assertEqual(fast.returncode, 0, fast.stderr)
        hash_line = [ln for ln in fast.stdout.split(b"\n") if ln.startswith(b"ok hash ")][-1].split()
        total_cycles = int(hash_line[3])
        fast_hash = hash_line[4]
        slow_cmds = [f"step_cycles {total_cycles} a5 5f", "hash", f"save {slow_state}", "quit"]
        slow = subprocess.run([RATNES, "pipe", rom_path, "--console", "famicom"],
                              input=("\n".join(slow_cmds) + "\n").encode(), capture_output=True, timeout=120)
        self.assertEqual(slow.returncode, 0, slow.stderr)
        slow_hash = [ln for ln in slow.stdout.split(b"\n") if ln.startswith(b"ok hash ")][-1].split()[4]
        self.assertEqual(fast_hash, slow_hash, "pipe fast vs single-cycle picture hash mismatch")
        run_hashes = [part.split(b"=")[1] for part in cycles[0].split() if part.startswith(b"sha256=")]
        self.assertEqual(fast_hash, run_hashes[-1], "pipe fast hash must match run --coverage")
        with open(fast_state, "rb") as f1, open(slow_state, "rb") as f2:
            self.assertEqual(f1.read(), f2.read(), "pipe step_n/step state must match step_cycles")


if __name__ == "__main__":
    unittest.main()
