"""DMC sample fetches while the picture chip stays behind (`nes::apart::fetching_lines` and
`quick::apart::fetching`): samples at several rates, with and without loop and DMC IRQ, started and
stopped via `$4015` in the middle of the visible picture, `$4015`/`$4016` DMA register conflicts,
concurrent `$4014` OAM DMA, and cartridge boards MMC1, MMC3 (with scanline IRQ enabled), and MMC5,
across NTSC and PAL and on NES (`nes-001`) and Famicom (`famicom`).

Every test runs the same synthetic image through the block path (`crates/quick`) and through single
cycles (`--coverage`), checking bit-for-bit equality of the final savestate, the WAV audio output
(`--wav`), and every frame's picture hash.
https://www.nesdev.org/wiki/APU_DMC
https://www.nesdev.org/wiki/DMA#DMC_DMA
https://www.nesdev.org/wiki/DMA#Register_conflicts"""
import hashlib
import os
import random
import tempfile
import unittest

from harness import ines, ratnes

PAD_CHARS = "RLDUTSBA"
TARGETS = (
    ("nes-001", "ntsc"),
    ("nes-001", "pal"),
    ("famicom", "ntsc"),
)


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

    def abs_ref(self, opcode, target):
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
    a.emit(0x45, 0x10)                             # EOR $10
    a.emit(0xD0, 0x02, 0xA9, 0x5D)                 # BNE +2; LDA #$5D
    a.emit(0x85, 0x10)                             # STA $10
    a.emit(0x46, 0x11, 0x66, 0x10)                 # LSR $11; ROR $10
    a.emit(0x90, 0x06)                             # BCC +6
    a.emit(0xA5, 0x11, 0x49, 0xB4, 0x85, 0x11)     # $11 ^= $B4


def emit_burn(a, outer, prefix):
    """Burns `outer * 2560` CPU cycles of plain RAM work so `quick.owed` grows large."""
    a.emit(0xA0, outer, 0xA2, 0x00)                # LDY #outer; LDX #0
    a.label(f"{prefix}_out")
    a.label(f"{prefix}_in")
    a.emit(0xE6, 0x30, 0xCA)                       # INC $30; DEX (7 cycles)
    a.branch(0xD0, f"{prefix}_in")                 # BNE (3 cycles -> 10 * 256 = 2560)
    a.emit(0x88)                                   # DEY
    a.branch(0xD0, f"{prefix}_out")


def emit_ppu_init(a, ctrl=0x80, apu_mask=0x0F):
    """Waits two VBlanks, initializes PRNG/nametable/palette/OAM page $0200, and enables rendering."""
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)           # SEI; CLD; LDX #$FF; TXS
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20)
    a.emit(0xA9, 0x40, 0x8D, 0x17, 0x40)           # disable APU frame IRQ
    a.emit(0xAD, 0x02, 0x20)                       # clear VBlank flag
    for idx in range(2):
        lbl = f"vbl_{idx}"
        a.label(lbl)
        a.emit(0x2C, 0x02, 0x20)
        a.branch(0x10, lbl)
    a.emit(0xA9, 0x5D, 0x85, 0x10, 0xA9, 0xC3, 0x85, 0x11)
    a.emit(0xA9, 0x00, 0x85, 0x14, 0x85, 0x15, 0x85, 0x16, 0x85, 0x17)
    # Nametable $2000 (1 KiB).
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
    # APU channels and DMC initial DAC level.
    a.emit(0xA9, 0x40, 0x8D, 0x11, 0x40)
    a.emit(0xA9, apu_mask, 0x8D, 0x15, 0x40)
    if apu_mask & 0x01:
        a.emit(0xA9, 0x9F, 0x8D, 0x00, 0x40)       # pulse 1 volume
    if apu_mask & 0x02:
        a.emit(0xA9, 0x8F, 0x8D, 0x04, 0x40)       # pulse 2 volume
    a.emit(0xA9, 0x00, 0x8D, 0x05, 0x20, 0x8D, 0x05, 0x20)
    a.emit(0xA9, ctrl, 0x8D, 0x00, 0x20)
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)


def dmc_wave_bytes(length, seed=1):
    """Triangle-wave DMC bitstream mixed with varied slopes so the 7-bit DMC DAC moves widely."""
    rng = random.Random(seed)
    out = bytearray()
    while len(out) < length:
        out.extend(b"\xFF" * 10)
        out.extend(b"\x00" * 10)
        out.extend(b"\xFE\xFF\xFF\x7F\xFF\x00\x01\x00\x00\x80")
        out.extend(rng.getrandbits(8 * 6).to_bytes(6, "little"))
    return bytes(out[:length])


def pattern_chr(size, seed):
    return random.Random(seed).getrandbits(8 * size).to_bytes(size, "little")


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


def sound_of(wav):
    assert wav[:4] == b"RIFF" and wav[36:40] == b"data"
    return wav[44:]


def emit_mmc1_serial(a, addr):
    """Writes the low 5 bits of A serially to an MMC1 register (`addr`), >= 6 cycles apart."""
    for idx in range(5):
        a.emit(0x8D, addr & 0xFF, addr >> 8)
        if idx < 4:
            a.emit(0x4A)                           # LSR A


def rates_rom():
    """Pure-DMC NROM image (no pulse/triangle/noise) cycling through rates ($0F, $0C, $08, $04),
    looping and non-looping modes, DMC IRQ on and off, and `$FFFF -> $8000` sample wraparound."""
    a = Asm(0xC000)
    a.label("reset")
    emit_ppu_init(a, ctrl=0x80, apu_mask=0x00)
    a.emit(0x58)                                   # CLI

    a.label("main")
    # Every 4 frames select the next (flags_rate, addr_reg, len_reg) entry from the 8-entry table.
    a.emit(0xA5, 0x15, 0x29, 0x07, 0xAA)           # LDX ($15 & 7)
    a.emit(0xA9, 0x00, 0x8D, 0x15, 0x40)           # stop previous sample & clear DMC IRQ
    a.abs_ref(0xBD, "tbl_flags")                   # LDA tbl_flags,X
    a.emit(0x8D, 0x10, 0x40)
    a.abs_ref(0xBD, "tbl_addr")                    # LDA tbl_addr,X
    a.emit(0x8D, 0x12, 0x40)
    a.abs_ref(0xBD, "tbl_len")                     # LDA tbl_len,X
    a.emit(0x8D, 0x13, 0x40)
    a.emit(0xA9, 0x10, 0x8D, 0x15, 0x40)           # enable DMC alone
    a.emit(0xE6, 0x15)

    # Stay on this configuration for 4 frames of plain RAM work + $4015 status checks.
    a.emit(0xA9, 0x04, 0x85, 0x17)
    a.label("frame_span")
    emit_burn(a, 5, "rates_burn")
    a.emit(0xAD, 0x15, 0x40)                       # read DMC active & IRQ bits
    emit_mix(a)
    a.emit(0xA6, 0x14, 0xA5, 0x10, 0x9D, 0x00, 0x02)
    a.emit(0xA5, 0x11, 0x9D, 0x03, 0x02)
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")
    a.emit(0xC6, 0x17)
    a.branch(0xD0, "frame_span")
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48)
    a.emit(0xA5, 0x10, 0x18, 0x65, 0x14, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x48, 0x8A, 0x48, 0x98, 0x48, 0xBA)     # PHA; TXA; PHA; TYA; PHA; TSX
    a.emit(0xBD, 0x05, 0x01, 0x5D, 0x02, 0x01)     # PC lo ^ saved X
    a.emit(0x4D, 0x15, 0x40)                       # EOR $4015 (captures DMC IRQ flag)
    emit_mix(a)
    a.emit(0xE6, 0x16)                             # count DMC IRQs
    a.emit(0xA9, 0x00, 0x8D, 0x15, 0x40)           # acknowledge DMC IRQ
    a.emit(0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40)

    # 8 modes: (no-loop/no-irq, loop, irq@$0F, irq@$0C, loop@$0C, irq@$08, slow@$04, wrap@$FFC0)
    a.label("tbl_flags")
    a.emit(0x0F, 0x4F, 0x8F, 0x8C, 0x4C, 0x88, 0x04, 0xCF)
    a.label("tbl_addr")
    a.emit(0x40, 0x40, 0x40, 0x44, 0x48, 0x40, 0x40, 0xFF)
    a.label("tbl_len")
    a.emit(0x06, 0x08, 0x03, 0x03, 0x06, 0x02, 0x02, 0x05)

    code = a.finish()
    assert len(code) <= 0x1000, len(code)
    prg = bytearray(dmc_wave_bytes(16384, seed=11))
    prg[:len(code)] = code
    for off, name in ((0x3FFA, "nmi"), (0x3FFC, "reset"), (0x3FFE, "irq")):
        addr = a.labels[name]
        prg[off:off + 2] = bytes((addr & 0xFF, addr >> 8))
    return ines(prg, pattern_chr(8192, 101))


def mid_picture_4015_rom():
    """Starts and stops DMC via `$4015` in the middle of visible scanlines (after ~10,250 cycles
    from NMI, so solidly inside visible rendering on both NTSC and PAL while `quick.owed > 0`),
    sweeping odd/even delays across enable delay, load, reload, explicit abort, and DMC IRQ."""
    a = Asm(0xC000)
    a.label("reset")
    emit_ppu_init(a, ctrl=0x80, apu_mask=0x0F)
    a.emit(0x58)                                   # CLI

    a.label("main")
    # Wait for NMI, then burn ~10,250 cycles into visible rendering with PPU lagging behind.
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")
    emit_burn(a, 4, "vis_enter")

    # Configure DMC (rotating modes: loop, IRQ, one-shot, medium loop) and start mid-picture.
    a.emit(0xA5, 0x15, 0x29, 0x03, 0xAA)
    a.abs_ref(0xBD, "mid_flags")
    a.emit(0x8D, 0x10, 0x40)
    a.emit(0xA9, 0x40, 0x8D, 0x12, 0x40)           # $D000
    a.emit(0xA9, 0x06, 0x8D, 0x13, 0x40)           # 97 bytes
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)           # START DMC in middle of picture

    # Sweep 1..32 * 11 cycles (odd stride coprime to 2/3/54 hits GET/PUT, enable delay, load, reload).
    a.emit(0xA5, 0x15, 0x29, 0x1F, 0xAA, 0xE8)
    a.label("sweep_stop")
    a.emit(0x24, 0x00, 0x24, 0x00, 0xCA)           # 2*BIT $00 (6) + DEX (2) + BNE (3) = 11 cycles
    a.branch(0xD0, "sweep_stop")
    a.emit(0xA9, 0x0F, 0x8D, 0x15, 0x40)           # STOP / ABORT DMC in middle of picture

    # Sweep short delay, read $4015, then restart DMC mid-picture!
    a.emit(0xA5, 0x15, 0x29, 0x0F, 0xAA, 0xE8)
    a.label("sweep_restart")
    a.emit(0x24, 0x00, 0x24, 0x00, 0xCA)
    a.branch(0xD0, "sweep_restart")
    a.emit(0xAD, 0x15, 0x40)
    emit_mix(a)
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)           # RESTART DMC in middle of picture

    # Burn ~5,120 cycles while DMC fetches happen behind the PPU, then stop on alternating frames.
    emit_burn(a, 2, "vis_play")
    a.emit(0xAD, 0x15, 0x40)
    emit_mix(a)
    a.emit(0xA5, 0x15, 0x29, 0x01)
    a.branch(0xF0, "keep_running")
    a.emit(0xA9, 0x0F, 0x8D, 0x15, 0x40)
    a.label("keep_running")
    a.emit(0xE6, 0x15)
    a.emit(0xA5, 0x10, 0x8D, 0x02, 0x40)           # pulse 1 timer
    a.emit(0xA5, 0x11, 0x29, 0x07, 0x09, 0x08, 0x8D, 0x03, 0x40)
    a.emit(0xA6, 0x14, 0xA5, 0x10, 0x9D, 0x00, 0x02)
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48)
    a.emit(0xA5, 0x10, 0x18, 0x65, 0x14, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x48, 0x8A, 0x48, 0x98, 0x48, 0xBA)
    a.emit(0xBD, 0x05, 0x01, 0x5D, 0x02, 0x01)
    a.emit(0x4D, 0x15, 0x40)
    emit_mix(a)
    a.emit(0xA9, 0x0F, 0x8D, 0x15, 0x40)           # clear DMC IRQ
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)           # restart DMC
    a.emit(0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40)

    a.label("mid_flags")
    a.emit(0x4F, 0x8F, 0x0F, 0x4D)

    code = a.finish()
    assert len(code) <= 0x1000, len(code)
    prg = bytearray(dmc_wave_bytes(16384, seed=22))
    prg[:len(code)] = code
    for off, name in ((0x3FFA, "nmi"), (0x3FFC, "reset"), (0x3FFE, "irq")):
        addr = a.labels[name]
        prg[off:off + 2] = bytes((addr & 0xFF, addr >> 8))
    return ines(prg, pattern_chr(8192, 102))


def dma_conflicts_rom():
    """Fast looping DMC reading across `$D000-$D100` (sweeping low 5 bits through `$15/$16/$17`)
    while sweeping reads of `$4015` (with APU frame IRQ toggled on/off), `$4016`, `$4017`,
    open-bus `$3F17,X` (`X=$FF`), and occasional `$2002` reads (testing fallback when a DMC halt
    lands on a PPU register)."""
    a = Asm(0xC000)
    a.label("reset")
    emit_ppu_init(a, ctrl=0x80, apu_mask=0x0F)
    a.emit(0xA9, 0x4F, 0x8D, 0x10, 0x40)           # loop=1, rate=$0F
    a.emit(0xA9, 0x40, 0x8D, 0x12, 0x40)           # $D000 -> hits $D015, $D016, $D017, ...
    a.emit(0xA9, 0x10, 0x8D, 0x13, 0x40)           # 257 bytes
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)
    a.emit(0x58)                                   # CLI

    a.label("main")
    # Toggle APU frame IRQ every 8 iterations so $4015 halt conflicts clear a live frame IRQ.
    a.emit(0xE6, 0x15, 0xA5, 0x15, 0x29, 0x07)
    a.branch(0xD0, "keep_fiq")
    a.emit(0xA5, 0x15, 0x29, 0x08)
    a.branch(0xF0, "fiq_on")
    a.emit(0xA9, 0x40, 0x8D, 0x17, 0x40)
    a.branch(0x10, "keep_fiq")                     # A=$40 -> BPL always taken
    a.label("fiq_on")
    a.emit(0xA9, 0x00, 0x8D, 0x17, 0x40)
    a.label("keep_fiq")

    # Odd/even delay sweep across every DMC phase (1..16 * 11 cycles, coprime to 2/3/54).
    a.emit(0xA5, 0x15, 0x29, 0x0F, 0xAA, 0xE8)
    a.label("sweep")
    a.emit(0x24, 0x00, 0x24, 0x00, 0xCA)
    a.branch(0xD0, "sweep")

    # Strobe and sweep reads of $4015, $4016, $4017 interleaved with short RAM blocks.
    a.emit(0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40)
    a.emit(0xA2, 0x08)
    a.label("poll")
    a.emit(0xAD, 0x15, 0x40)                       # $4015 conflict target
    emit_mix(a)
    a.emit(0xAD, 0x16, 0x40)                       # $4016 conflict target (M2-gated /OE on Famicom)
    emit_mix(a)
    a.emit(0xE6, 0x20, 0xE6, 0x21, 0xA5, 0x20, 0x65, 0x21, 0x85, 0x22)
    a.emit(0xAD, 0x17, 0x40)                       # $4017 conflict target
    emit_mix(a)
    a.emit(0xCA)
    a.branch(0xD0, "poll")

    # Open-bus read of $4016 via PPU latch + page-crossing LDA $3F17,X (X=$FF).
    a.emit(0xA5, 0x10, 0x8D, 0x02, 0x20)
    a.emit(0xA2, 0xFF, 0xBD, 0x17, 0x3F)
    emit_mix(a)

    # Every 4th iteration read $2002 while DMC is active (tests `waits == false` fallback).
    a.emit(0xA5, 0x15, 0x29, 0x03)
    a.branch(0xD0, "skip_2002")
    a.emit(0xAD, 0x02, 0x20)
    emit_mix(a)
    a.label("skip_2002")

    a.emit(0xA6, 0x15, 0xA5, 0x10, 0x9D, 0x00, 0x02)
    a.emit(0xA5, 0x10, 0x8D, 0x02, 0x40)
    a.emit(0xA5, 0x11, 0x29, 0x07, 0x09, 0x08, 0x8D, 0x03, 0x40)
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48)
    a.emit(0xA5, 0x10, 0x18, 0x65, 0x14, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x48, 0x8A, 0x48, 0xBA)
    a.emit(0xBD, 0x04, 0x01, 0x5D, 0x01, 0x01)
    a.emit(0x4D, 0x15, 0x40)                       # clears APU frame IRQ
    emit_mix(a)
    a.emit(0x68, 0xAA, 0x68, 0x40)

    code = a.finish()
    assert len(code) <= 0x1000, len(code)
    prg = bytearray(dmc_wave_bytes(16384, seed=33))
    prg[:len(code)] = code
    for off, name in ((0x3FFA, "nmi"), (0x3FFC, "reset"), (0x3FFE, "irq")):
        addr = a.labels[name]
        prg[off:off + 2] = bytes((addr & 0xFF, addr >> 8))
    return ines(prg, pattern_chr(8192, 103))


def oam_with_dmc_rom():
    """Triggers `$4014` OAM DMA both in VBlank (inside NMI) and mid-picture right beside active DMC
    fetches and fresh `$4015 = $1F` loads, testing transitions between `fetching` (`!oam_active`),
    single-cycle OAM+DMC overlap, and resumed blocks."""
    a = Asm(0xC000)
    a.label("reset")
    emit_ppu_init(a, ctrl=0x80, apu_mask=0x0F)
    a.emit(0xA9, 0x4F, 0x8D, 0x10, 0x40)
    a.emit(0xA9, 0x40, 0x8D, 0x12, 0x40)
    a.emit(0xA9, 0x0F, 0x8D, 0x13, 0x40)
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)

    a.label("main")
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")
    # Burn into visible rendering while DMC fetches keep running via `fetching`.
    emit_burn(a, 4, "oam_vis1")

    # On odd frames restart DMC right before mid-picture $4014 (overlaps enable delay & load).
    a.emit(0xA5, 0x15, 0x29, 0x01)
    a.branch(0xF0, "ongoing_dmc")
    a.emit(0xA9, 0x0F, 0x8D, 0x15, 0x40)
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)
    a.label("ongoing_dmc")
    a.emit(0xA5, 0x15, 0x29, 0x0F, 0xAA, 0xE8)
    a.label("oam_sweep")
    a.emit(0x24, 0x00, 0x24, 0x00, 0xCA)
    a.branch(0xD0, "oam_sweep")
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)           # mid-picture OAM DMA during DMC

    # Plain RAM work after OAM DMA so `fetching` and blocks resume cleanly.
    emit_burn(a, 2, "oam_vis2")
    a.emit(0xAD, 0x15, 0x40)
    emit_mix(a)
    a.emit(0xAD, 0x16, 0x40)
    emit_mix(a)
    a.emit(0xA6, 0x15, 0xA5, 0x10, 0x9D, 0x00, 0x02)
    a.emit(0xA5, 0x11, 0x9D, 0x03, 0x02)
    a.emit(0xA5, 0x10, 0x8D, 0x02, 0x40)
    a.emit(0xA5, 0x11, 0x29, 0x07, 0x09, 0x08, 0x8D, 0x03, 0x40)
    a.emit(0xE6, 0x15)
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)           # VBlank OAM DMA during active DMC
    a.emit(0xA5, 0x10, 0x18, 0x65, 0x14, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x40)

    code = a.finish()
    assert len(code) <= 0x1000, len(code)
    prg = bytearray(dmc_wave_bytes(16384, seed=44))
    prg[:len(code)] = code
    for off, name in ((0x3FFA, "nmi"), (0x3FFC, "reset"), (0x3FFE, "irq")):
        addr = a.labels[name]
        prg[off:off + 2] = bytes((addr & 0xFF, addr >> 8))
    return ines(prg, pattern_chr(8192, 104))


def mmc1_samples_rom():
    """Mapper 1 (MMC1, 64 KiB PRG, 32 KiB CHR, 8 KiB PRG RAM) with DMC samples from fixed `$C000+`
    and wrapping `$FFC0 -> $8000` across switched PRG banks, mid-picture `$4015` start/stop, DMC
    IRQ, CHR bank switches including SNROM bit-4 differences alongside `$6000` WRAM accesses, and
    VBlank OAM DMA."""
    a = Asm(0xE000)
    a.label("reset")
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x80)           # reset MMC1 shift register -> PRG mode 3
    a.emit(0xA9, 0x1E)                             # 4 KiB CHR mode, PRG mode 3, vertical mirroring
    emit_mmc1_serial(a, 0x8000)
    a.emit(0xA9, 0x00)
    emit_mmc1_serial(a, 0xA000)
    a.emit(0xA9, 0x01)
    emit_mmc1_serial(a, 0xC000)
    a.emit(0xA9, 0x00)
    emit_mmc1_serial(a, 0xE000)
    emit_ppu_init(a, ctrl=0x80, apu_mask=0x0F)
    a.emit(0x58)                                   # CLI

    a.label("main")
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")
    emit_burn(a, 3, "mmc1_vis1")

    # Configure DMC (loop, IRQ, wrap $FFC0 -> switched $8000 bank, medium loop) mid-picture.
    a.emit(0xA5, 0x15, 0x29, 0x03, 0xAA)
    a.abs_ref(0xBD, "m1_flags")
    a.emit(0x8D, 0x10, 0x40)
    a.abs_ref(0xBD, "m1_addr")
    a.emit(0x8D, 0x12, 0x40)
    a.emit(0xA9, 0x06, 0x8D, 0x13, 0x40)
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)

    # Switch $8000-$BFFF PRG bank (0..2) and read from it while DMC plays.
    a.emit(0xA5, 0x15, 0x29, 0x03)
    emit_mmc1_serial(a, 0xE000)
    a.emit(0xA6, 0x10, 0xBD, 0x00, 0x80)
    emit_mix(a)

    # Switch CHR banks (periodically differing in bit 4 for SNROM WRAM gating) and access $6000.
    a.emit(0xA5, 0x15, 0x29, 0x07)
    emit_mmc1_serial(a, 0xA000)
    a.emit(0xA5, 0x15, 0x29, 0x01)
    a.branch(0xF0, "chr1_same")
    a.emit(0xA9, 0x12)                             # bit 4 = 1 != chr_bank0 bit 4 -> mmc1_deaf($6000)=false
    a.branch(0x10, "chr1_write")
    a.label("chr1_same")
    a.emit(0xA9, 0x03)
    a.label("chr1_write")
    emit_mmc1_serial(a, 0xC000)
    a.emit(0xA5, 0x10, 0x8D, 0x00, 0x60, 0xAD, 0x00, 0x60)
    emit_mix(a)

    emit_burn(a, 2, "mmc1_vis2")
    # Mid-picture $4015 stop/restart on alternating frames + $4016 read.
    a.emit(0xA5, 0x15, 0x29, 0x01)
    a.branch(0xF0, "m1_keep")
    a.emit(0xA9, 0x0F, 0x8D, 0x15, 0x40)
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)
    a.label("m1_keep")
    a.emit(0xAD, 0x16, 0x40)
    emit_mix(a)
    a.emit(0xA5, 0x10, 0x8D, 0x02, 0x40)
    a.emit(0xA5, 0x11, 0x29, 0x07, 0x09, 0x08, 0x8D, 0x03, 0x40)
    a.emit(0xA6, 0x15, 0xA5, 0x10, 0x9D, 0x00, 0x02)
    a.emit(0xE6, 0x15)
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA5, 0x10, 0x18, 0x65, 0x14, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x48, 0x8A, 0x48, 0xBA)
    a.emit(0xBD, 0x04, 0x01, 0x5D, 0x01, 0x01)
    a.emit(0x4D, 0x15, 0x40)
    emit_mix(a)
    a.emit(0xA9, 0x0F, 0x8D, 0x15, 0x40)
    a.emit(0x68, 0xAA, 0x68, 0x40)

    a.label("m1_flags")
    a.emit(0x4F, 0x8F, 0x4F, 0x4C)
    a.label("m1_addr")
    a.emit(0x00, 0x10, 0xFF, 0x20)

    code = a.finish()
    assert len(code) <= 0x1FC0, len(code)
    prg = bytearray(dmc_wave_bytes(64 * 1024, seed=55))
    # Bank 3 ($C000-$FFFF): $C000-$DFFF holds DMC waves, $E000-$FFBF holds code, $FFC0-$FFF9 holds wrap wave.
    bank3 = 3 * 16384
    prg[bank3 + 0x2000:bank3 + 0x2000 + len(code)] = code
    for off, name in ((0x3FFA, "nmi"), (0x3FFC, "reset"), (0x3FFE, "irq")):
        addr = a.labels[name]
        prg[bank3 + off:bank3 + off + 2] = bytes((addr & 0xFF, addr >> 8))
    return ines(prg, pattern_chr(32 * 1024, 105), mapper=1)


def mmc3_samples_rom():
    """Mapper 4 (MMC3, 64 KiB PRG, 32 KiB CHR) with scanline IRQ enabled (`$2000=$88`, `$C000`,
    `$C001`, `$E001`) simultaneously with DMC samples (looping, non-looping with DMC IRQ, mid-picture
    `$4015` start/stop, PRG/CHR banking, `$4016` reads, and VBlank OAM DMA)."""
    a = Asm(0xE000)
    a.label("reset")
    emit_ppu_init(a, ctrl=0x88, apu_mask=0x0F)     # BG=$0000, sprites=$1000 -> A12 rises each scanline
    a.emit(0xA9, 0x80, 0x8D, 0x01, 0xA0)           # enable PRG RAM
    a.emit(0xA9, 0x18, 0x8D, 0x00, 0xC0)           # IRQ latch = 24 scanlines
    a.emit(0x8D, 0x01, 0xC0, 0x8D, 0x01, 0xE0)     # reload & enable MMC3 IRQ
    a.emit(0x58)                                   # CLI

    a.label("main")
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")
    emit_burn(a, 2, "m3_vis1")

    # Configure DMC (rates $0F/$0C/$08, loop & DMC IRQ & $FFC0 wrap) and start mid-picture.
    a.emit(0xA5, 0x15, 0x29, 0x03, 0xAA)
    a.abs_ref(0xBD, "m3_flags")
    a.emit(0x8D, 0x10, 0x40)
    a.abs_ref(0xBD, "m3_addr")
    a.emit(0x8D, 0x12, 0x40)
    a.emit(0xA9, 0x05, 0x8D, 0x13, 0x40)
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)

    # Switch MMC3 PRG bank R6 ($8000-$9FFF) and CHR bank R0 while MMC3 IRQ & DMC are both active.
    a.emit(0xA9, 0x06, 0x8D, 0x00, 0x80)
    a.emit(0xA5, 0x10, 0x29, 0x05, 0x8D, 0x01, 0x80)
    a.emit(0xA6, 0x11, 0xBD, 0x00, 0x80)
    emit_mix(a)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x80)
    a.emit(0xA5, 0x11, 0x29, 0x1E, 0x8D, 0x01, 0x80)

    emit_burn(a, 3, "m3_vis2")                     # crosses multiple MMC3 scanline IRQs & DMC fetches
    a.emit(0xA5, 0x15, 0x29, 0x01)
    a.branch(0xF0, "m3_keep")
    a.emit(0xA9, 0x0F, 0x8D, 0x15, 0x40)           # mid-picture DMC stop/restart
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)
    a.label("m3_keep")
    a.emit(0xAD, 0x16, 0x40)
    emit_mix(a)
    a.emit(0xA5, 0x10, 0x8D, 0x02, 0x40)
    a.emit(0xA5, 0x11, 0x29, 0x07, 0x09, 0x08, 0x8D, 0x03, 0x40)
    a.emit(0xA6, 0x15, 0xA5, 0x10, 0x9D, 0x00, 0x02)
    a.emit(0xE6, 0x15)
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA5, 0x10, 0x18, 0x65, 0x14, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x10, 0x29, 0x1F, 0x18, 0x69, 0x08, 0x8D, 0x00, 0xC0)
    a.emit(0x8D, 0x01, 0xC0, 0x8D, 0x01, 0xE0)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x48, 0x8A, 0x48, 0x98, 0x48, 0xBA)
    a.emit(0xBD, 0x05, 0x01, 0x5D, 0x02, 0x01)
    emit_mix(a)
    a.emit(0xAD, 0x15, 0x40)                       # check DMC IRQ (bit 7)
    a.branch(0x10, "m3_ack")
    a.emit(0xA9, 0x0F, 0x8D, 0x15, 0x40)           # clear DMC IRQ
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)           # restart DMC
    a.label("m3_ack")
    emit_mix(a)
    a.emit(0x8D, 0x00, 0xE0)                       # acknowledge MMC3 IRQ
    a.emit(0xA9, 0x1C, 0x8D, 0x00, 0xC0)           # re-arm MMC3 IRQ for next split
    a.emit(0x8D, 0x01, 0xC0, 0x8D, 0x01, 0xE0)
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40)

    a.label("m3_flags")
    a.emit(0x4F, 0x8F, 0x8C, 0x48)
    a.label("m3_addr")
    a.emit(0x00, 0x10, 0xFF, 0x20)

    code = a.finish()
    assert len(code) <= 0x1FC0, len(code)
    prg = bytearray(dmc_wave_bytes(64 * 1024, seed=66))
    last = len(prg) - 0x2000
    prg[last:last + len(code)] = code
    for off, name in ((0x1FFA, "nmi"), (0x1FFC, "reset"), (0x1FFE, "irq")):
        addr = a.labels[name]
        prg[last + off:last + off + 2] = bytes((addr & 0xFF, addr >> 8))
    return ines(prg, pattern_chr(32 * 1024, 106), mapper=4)


def mmc5_samples_rom():
    """Mapper 5 (MMC5, 64 KiB PRG, 32 KiB CHR, 8 KiB PRG RAM) with DMC samples (including reads
    across `$FFFA`/`$FFFB`, which clear MMC5's `in_frame` flag and require `cart::apart::read`
    to reject MMC5), scanline IRQ (`$5203`/`$5204`), MMC5 pulse audio, mid-picture `$4015` toggles,
    PRG banking, `$4016` reads, and VBlank OAM DMA."""
    a = Asm(0xE000)
    a.label("reset")
    # Configure MMC5: 8 KiB PRG mode, 8 KiB CHR mode, unlock PRG-RAM, vertical mirroring.
    a.emit(0xA9, 0x03, 0x8D, 0x00, 0x51)           # $5100 = 3 (8K PRG)
    a.emit(0xA9, 0x00, 0x8D, 0x01, 0x51)           # $5101 = 0 (8K CHR)
    a.emit(0xA9, 0x02, 0x8D, 0x02, 0x51)           # PRG-RAM protect 1
    a.emit(0xA9, 0x01, 0x8D, 0x03, 0x51)           # PRG-RAM protect 2
    a.emit(0xA9, 0x44, 0x8D, 0x05, 0x51)           # vertical mirroring
    a.emit(0xA9, 0x80, 0x8D, 0x14, 0x51)           # $8000 = ROM bank 0
    a.emit(0xA9, 0x81, 0x8D, 0x15, 0x51)           # $A000 = ROM bank 1
    a.emit(0xA9, 0x86, 0x8D, 0x16, 0x51)           # $C000 = ROM bank 6 (DMC samples)
    a.emit(0xA9, 0x87, 0x8D, 0x17, 0x51)           # $E000 = ROM bank 7 (code)
    a.emit(0xA9, 0x00, 0x8D, 0x27, 0x51, 0x8D, 0x2B, 0x51)
    # MMC5 expansion pulse channels.
    a.emit(0xA9, 0x03, 0x8D, 0x15, 0x50)
    a.emit(0xA9, 0x9F, 0x8D, 0x00, 0x50, 0xA9, 0x8F, 0x8D, 0x04, 0x50)
    emit_ppu_init(a, ctrl=0x80, apu_mask=0x0F)
    a.emit(0xA9, 0x30, 0x8D, 0x03, 0x52)           # scanline IRQ target = 48
    a.emit(0xA9, 0x80, 0x8D, 0x04, 0x52)           # enable MMC5 scanline IRQ
    a.emit(0x58)                                   # CLI

    a.label("main")
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")
    emit_burn(a, 2, "m5_vis1")

    # Configure DMC: alternates $C000/$D000 and $FF80 (reads across $FFFA/$FFFB!).
    a.emit(0xA5, 0x15, 0x29, 0x03, 0xAA)
    a.abs_ref(0xBD, "m5_flags")
    a.emit(0x8D, 0x10, 0x40)
    a.abs_ref(0xBD, "m5_addr")
    a.emit(0x8D, 0x12, 0x40)
    a.emit(0xA9, 0x08, 0x8D, 0x13, 0x40)           # 129 bytes ($FF80 + 129 crosses $FFFA/$FFFB)
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)

    # Switch $8000 PRG bank, read PRG/WRAM, exercise MMC5 multiplier and $5204 status.
    a.emit(0xA5, 0x10, 0x29, 0x05, 0x09, 0x80, 0x8D, 0x14, 0x51)
    a.emit(0xA6, 0x11, 0xBD, 0x00, 0x80)
    emit_mix(a)
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x52, 0xA5, 0x11, 0x8D, 0x06, 0x52)
    a.emit(0xAD, 0x05, 0x52)
    emit_mix(a)
    a.emit(0xA5, 0x10, 0x8D, 0x00, 0x60, 0xAD, 0x00, 0x60)
    emit_mix(a)

    emit_burn(a, 3, "m5_vis2")
    a.emit(0xA5, 0x15, 0x29, 0x01)
    a.branch(0xF0, "m5_keep")
    a.emit(0xA9, 0x0F, 0x8D, 0x15, 0x40)
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)
    a.label("m5_keep")
    a.emit(0xAD, 0x16, 0x40)
    emit_mix(a)
    # Drive both APU pulse 1 and MMC5 pulse 1.
    a.emit(0xA5, 0x10, 0x8D, 0x02, 0x40, 0x8D, 0x02, 0x50)
    a.emit(0xA5, 0x11, 0x29, 0x07, 0x09, 0x08, 0x8D, 0x03, 0x40, 0x8D, 0x03, 0x50)
    a.emit(0xA6, 0x15, 0xA5, 0x10, 0x9D, 0x00, 0x02)
    a.emit(0xE6, 0x15)
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA5, 0x10, 0x18, 0x65, 0x14, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x10, 0x29, 0x3F, 0x18, 0x69, 0x18, 0x8D, 0x03, 0x52)
    a.emit(0xA9, 0x80, 0x8D, 0x04, 0x52)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x48, 0x8A, 0x48, 0x98, 0x48, 0xBA)
    a.emit(0xBD, 0x05, 0x01, 0x5D, 0x02, 0x01)
    a.emit(0x4D, 0x04, 0x52)                       # read $5204 -> clears MMC5 scanline IRQ
    emit_mix(a)
    a.emit(0xAD, 0x15, 0x40)
    a.branch(0x10, "m5_irq_done")
    a.emit(0xA9, 0x0F, 0x8D, 0x15, 0x40)
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)
    a.label("m5_irq_done")
    emit_mix(a)
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40)

    a.label("m5_flags")
    a.emit(0x4F, 0x8F, 0x4F, 0x4C)
    a.label("m5_addr")
    a.emit(0x00, 0xFE, 0x40, 0xFE)                 # $FE -> $FF80 crosses $FFFA/$FFFB

    code = a.finish()
    assert len(code) <= 0x1F80, len(code)
    prg = bytearray(dmc_wave_bytes(64 * 1024, seed=77))
    last = len(prg) - 0x2000
    prg[last:last + len(code)] = code
    for off, name in ((0x1FFA, "nmi"), (0x1FFC, "reset"), (0x1FFE, "irq")):
        addr = a.labels[name]
        prg[last + off:last + off + 2] = bytes((addr & 0xFF, addr >> 8))
    return ines(prg, pattern_chr(32 * 1024, 107), mapper=5)


class SampleFastFrames(unittest.TestCase):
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

    def run_it(self, rom_path, name, listens, *options):
        state = self.path(name + ".state")
        args = ("--hash-every", "1", "--save-state", state, *options)
        wav = None
        if listens:
            wav = self.path(name + ".wav")
            args = ("--wav", wav, *args)
        done = ratnes("run", rom_path, *args)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(state, "rb") as f:
            saved = f.read()
        sound = b""
        if wav is not None:
            with open(wav, "rb") as f:
                sound = f.read()
        return done.stdout, sound, saved

    def both(self, rom_path, frames, *options, listens=True):
        blocks = self.run_it(rom_path, "blocks", listens, *options)
        cycles = self.run_it(rom_path, "cycles", listens, "--coverage", self.path("coverage.txt"), *options)
        self.assertEqual(blocks[2], cycles[2], ("console state mismatch", options))
        self.assertEqual(blocks[1], cycles[1], ("WAV sound mismatch", options))
        self.assertEqual(blocks[0], cycles[0], ("frame hashes mismatch", options))
        pictures = {part for part in blocks[0].split() if part.startswith(b"sha256=")}
        self.assertGreater(len(pictures), frames // 3, ("pictures did not vary", options))
        if listens:
            self.assertGreater(len(set(sound_of(blocks[1]))), 100, ("WAV audio was silent", options))
        return blocks

    def test_rates_loop_and_irq(self):
        rom_path = self.write("rates.nes", rates_rom())
        states = {}
        for console, region in TARGETS:
            with self.subTest(console=console, region=region):
                res = self.both(rom_path, 40, "--console", console, "--region", region, "--frames", "40")
                states[(console, region)] = res[2]
        self.assertNotEqual(states[("nes-001", "ntsc")], states[("nes-001", "pal")])

    def test_mid_picture_4015_start_stop(self):
        rom_path = self.write("mid4015.nes", mid_picture_4015_rom())
        for console, region in TARGETS:
            with self.subTest(console=console, region=region):
                self.both(rom_path, 36, "--console", console, "--region", region, "--frames", "36")

    def test_dma_conflicts_4015_4016(self):
        rom = dma_conflicts_rom()
        rom_path = self.write("conflicts.nes", rom)
        frames = [
            (False, (i * 37 + 5) & 0xFF, (i * 53 + 0x0C) & 0xFF)
            for i in range(36)
        ]
        results = {}
        for console, region in TARGETS:
            with self.subTest(console=console, region=region):
                movie = self.write(f"conflicts_{console}_{region}.rnm", rnm_movie(rom, frames, region=region))
                results[(console, region)] = self.both(
                    rom_path, len(frames), "--console", console, "--region", region, "--movie", movie
                )
        # On NTSC, M2-gated /OE during $4016 DMA conflicts makes Famicom diverge from NES-001.
        self.assertNotEqual(results[("famicom", "ntsc")][2], results[("nes-001", "ntsc")][2])
        with self.subTest(console="famicom-mic", region="ntsc"):
            mic_movie = self.write("conflicts_mic.rnm", rnm_movie(rom, frames, microphone=True, region="ntsc"))
            self.both(rom_path, len(frames), "--console", "famicom", "--region", "ntsc", "--movie", mic_movie)

    def test_oam_dma_with_dmc(self):
        rom_path = self.write("oam_dmc.nes", oam_with_dmc_rom())
        for console, region in TARGETS:
            with self.subTest(console=console, region=region):
                self.both(rom_path, 36, "--console", console, "--region", region, "--frames", "36")

    def test_mmc1_samples(self):
        rom_path = self.write("mmc1_samples.nes", mmc1_samples_rom())
        for console, region in TARGETS:
            with self.subTest(console=console, region=region):
                self.both(rom_path, 36, "--console", console, "--region", region, "--frames", "36")

    def test_mmc3_irq_with_samples(self):
        rom_path = self.write("mmc3_samples.nes", mmc3_samples_rom())
        for console, region in TARGETS:
            with self.subTest(console=console, region=region):
                self.both(rom_path, 36, "--console", console, "--region", region, "--frames", "36")

    def test_mmc5_samples(self):
        rom_path = self.write("mmc5_samples.nes", mmc5_samples_rom())
        for console, region in TARGETS:
            for listens in (True, False):
                with self.subTest(console=console, region=region, wav=listens):
                    self.both(
                        rom_path, 36, "--console", console, "--region", region, "--frames", "36",
                        listens=listens,
                    )


if __name__ == "__main__":
    unittest.main()
