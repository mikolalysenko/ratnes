"""PPU register accesses (`$2000-$3FFF`) on deaf boards (`crates/quick/src/ports.rt`), pending
`$2007` wait/finish dots on visible dark lines (`dots::dark_wait`, `dots::finish`), and short
partway dot runs (`dots::few`, `lag::partway`).

Exercises `$2000-$2007` and their mirrors with rendering off, in blanking, and while drawing,
shifted by 1 CPU cycle at a time across every line position; `$2007` corner cases (`INC $2007`,
back-to-back writes/reads, `$2006` twice then immediate `$2007`, `$3FFF -> $0000` wraparound,
palette addresses and background palette hack); the last cycles before and after VBlank start and
end; NMI enabled while the VBlank flag is up; APU frame/DMC IRQs and DMC fetches near port
accesses; and NROM, MMC1, MMC3 (IRQ off and on), MMC5, VRC4 (timer running), FME-7 (timer
running), and Namco 163 across NTSC, PAL, and Dendy.

Every test runs the same synthetic image through blocks (`crates/quick`) and single cycles
(`--coverage`), comparing savestates, WAV audio (`--wav`), and every frame's picture hash.
https://www.nesdev.org/wiki/PPU_registers
https://www.nesdev.org/wiki/PPU_frame_timing
https://www.nesdev.org/wiki/PPU_scrolling#$2007_(PPUDATA)_reads_and_writes
https://www.nesdev.org/wiki/PPU_palettes#The_background_palette_hack"""
import os
import random
import tempfile
import unittest

from harness import ines, ratnes

REGIONS = ("ntsc", "pal", "dendy")


class Asm:
    """Two-pass 6502 assembler with optional same-page branch assertions for exact cycle delays."""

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

    def branch(self, opcode, target, same_page=False):
        self.buf.append(opcode)
        self.fixups.append(("rel", len(self.buf), target, same_page))
        self.buf.append(0)

    def long_branch(self, opcode, target):
        self.emit(opcode ^ 0x20, 0x03)
        self.jump(0x4C, target)

    def jump(self, opcode, target):
        self.buf.append(opcode)
        self.fixups.append(("abs", len(self.buf), target, False))
        self.buf.extend((0, 0))

    def abs_ref(self, opcode, target):
        self.buf.append(opcode)
        self.fixups.append(("abs", len(self.buf), target, False))
        self.buf.extend((0, 0))

    def finish(self):
        for kind, pos, target, same_page in self.fixups:
            addr = self.labels[target]
            if kind == "rel":
                next_pc = self.origin + pos + 1
                rel = addr - next_pc
                assert -128 <= rel <= 127, (target, rel)
                if same_page:
                    assert (addr >> 8) == (next_pc >> 8), (target, hex(next_pc), hex(addr))
                self.buf[pos] = rel & 0xFF
            else:
                self.buf[pos] = addr & 0xFF
                self.buf[pos + 1] = addr >> 8
        return bytes(self.buf)


def emit_mix(a):
    """Mixes A into the 16-bit PRNG at $10/$11 so every read bit affects pictures and audio."""
    a.emit(0x45, 0x10)                             # EOR $10
    a.emit(0xD0, 0x02, 0xA9, 0x5D)                 # BNE +2; LDA #$5D
    a.emit(0x85, 0x10)                             # STA $10
    a.emit(0x46, 0x11, 0x66, 0x10)                 # LSR $11; ROR $10
    a.emit(0x90, 0x06)                             # BCC +6
    a.emit(0xA5, 0x11, 0x49, 0xB4, 0x85, 0x11)     # $11 ^= $B4


def emit_delay_exact(a, zp_count, prefix):
    """Delays by `const + (zp_count & 0x7F)` exact CPU cycles (1-cycle resolution over 0..127).
    Clobbers A and X; keeps same-page alignment on its short branches."""
    # Ensure all 4 short branches fall within one 256-byte page so taken branches never add +1.
    if (a.pc() & 0xFF) > 0xD8:
        a.emit(*([0xEA] * (0x100 - (a.pc() & 0xFF))))
    a.emit(0xA5, zp_count, 0x29, 0x7F)             # LDA zp_count; AND #$7F
    a.emit(0x4A)                                   # LSR A -> bit 0 in C
    a.branch(0xB0, f"{prefix}_b0", same_page=True) # +1 cycle when C=1
    a.label(f"{prefix}_b0")
    a.emit(0x4A)                                   # LSR A -> bit 1 in C
    a.branch(0x90, f"{prefix}_b1", same_page=True) # taken: 3 cycles; not taken + BIT $00: 5 (+2)
    a.emit(0x24, 0x00)
    a.label(f"{prefix}_b1")
    a.emit(0x4A)                                   # LSR A -> bit 2 in C
    a.branch(0x90, f"{prefix}_b2", same_page=True) # taken: 3 cycles; not taken + NOP + BIT $00: 7 (+4)
    a.emit(0xEA, 0x24, 0x00)
    a.label(f"{prefix}_b2")
    a.emit(0xAA, 0xE8)                             # TAX; INX -> X = 1..16 (never 0)
    a.label(f"{prefix}_lp")
    a.emit(0x24, 0x00, 0xCA)                       # BIT $00 (3) + DEX (2) + BNE (3) = 8 cycles
    a.branch(0xD0, f"{prefix}_lp", same_page=True)


def emit_wait_cycles(a, cycles, prefix):
    """Burns approximately `cycles` CPU cycles using a 16-bit busy loop."""
    hi = cycles // 1284
    rem = cycles - hi * 1284
    lo = rem // 5
    if hi:
        a.emit(0xA0, hi, 0xA2, 0x00)
        a.label(f"{prefix}_hi")
        a.emit(0xCA)
        a.branch(0xD0, f"{prefix}_hi")             # 256 * 5 - 1 = 1279 + 5 = 1284 cycles/outer
        a.emit(0x88)
        a.branch(0xD0, f"{prefix}_hi")
    if lo:
        a.emit(0xA2, lo)
        a.label(f"{prefix}_lo")
        a.emit(0xCA)
        a.branch(0xD0, f"{prefix}_lo")


def emit_pulse_step(a):
    """Drives APU pulse 1 & 2 from the PRNG so WAV output reflects CPU/PPU state continuously."""
    a.emit(0xA5, 0x10, 0x8D, 0x02, 0x40)
    a.emit(0xA5, 0x11, 0x29, 0x07, 0x09, 0x08, 0x8D, 0x03, 0x40)
    a.emit(0xA5, 0x11, 0x8D, 0x06, 0x40)
    a.emit(0xA5, 0x10, 0x29, 0x07, 0x09, 0x10, 0x8D, 0x07, 0x40)


def emit_ppu_init(a, ctrl=0x80, mask=0x1E, apu_mask=0x03):
    """Waits two VBlanks, initializes PRNG, nametable, palette, OAM $0200, APU, and PPU."""
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)           # SEI; CLD; LDX #$FF; TXS
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20)
    a.emit(0xA9, 0x40, 0x8D, 0x17, 0x40)           # disable APU frame IRQ
    a.emit(0xAD, 0x02, 0x20)
    for idx in range(2):
        lbl = f"init_vbl_{idx}"
        a.label(lbl)
        a.emit(0x2C, 0x02, 0x20)
        a.branch(0x10, lbl)
    a.emit(0xA9, 0x5D, 0x85, 0x10, 0xA9, 0xC3, 0x85, 0x11)
    for zp in range(0x14, 0x1E):
        a.emit(0xA9, 0x00, 0x85, zp)
    # Fill nametable $2000 (1 KiB).
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    a.emit(0xA0, 0x04, 0xA2, 0x00)
    a.label("init_nt")
    a.emit(0x8A, 0x45, 0x10, 0x8D, 0x07, 0x20, 0xE8)
    a.branch(0xD0, "init_nt")
    a.emit(0x88)
    a.branch(0xD0, "init_nt")
    # Fill palette $3F00-$3F1F.
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20)
    a.emit(0xA2, 0x20)
    a.label("init_pal")
    a.emit(0x8A, 0x09, 0x11, 0x29, 0x3F, 0x8D, 0x07, 0x20, 0xCA)
    a.branch(0xD0, "init_pal")
    # Fill OAM page $0200-$02FF.
    a.emit(0xA2, 0x00)
    a.label("init_oam")
    a.emit(0x8A, 0x29, 0x7F, 0x9D, 0x00, 0x02, 0xE8)
    a.branch(0xD0, "init_oam")
    # APU channels.
    a.emit(0xA9, 0x40, 0x8D, 0x11, 0x40)
    a.emit(0xA9, apu_mask, 0x8D, 0x15, 0x40)
    if apu_mask & 0x01:
        a.emit(0xA9, 0x9F, 0x8D, 0x00, 0x40)
    if apu_mask & 0x02:
        a.emit(0xA9, 0x8F, 0x8D, 0x04, 0x40)
    a.emit(0xA9, 0x00, 0x8D, 0x05, 0x20, 0x8D, 0x05, 0x20)
    a.emit(0xA9, ctrl, 0x8D, 0x00, 0x20)
    a.emit(0xA9, mask, 0x8D, 0x01, 0x20)


def pattern_chr(size, seed):
    return random.Random(seed).getrandbits(8 * size).to_bytes(size, "little")


def dmc_wave_bytes(length, seed=1):
    rng = random.Random(seed)
    out = bytearray()
    while len(out) < length:
        out.extend(b"\xFF" * 8)
        out.extend(b"\x00" * 8)
        out.extend(rng.getrandbits(8 * 8).to_bytes(8, "little"))
    return bytes(out[:length])


def sound_of(wav):
    assert wav[:4] == b"RIFF" and wav[36:40] == b"data"
    return wav[44:]


def finish_nrom(a, prg_seed=1, chr_seed=101):
    code = a.finish()
    assert len(code) <= 0x3F00, len(code)
    prg = bytearray(dmc_wave_bytes(16384, seed=prg_seed))
    prg[:len(code)] = code
    for off, name in ((0x3FFA, "nmi"), (0x3FFC, "reset"), (0x3FFE, "irq")):
        addr = a.labels[name]
        prg[off:off + 2] = bytes((addr & 0xFF, addr >> 8))
    return ines(prg, pattern_chr(8192, chr_seed))


def finish_64k_last8k(a, mapper, prg_seed, chr_seed):
    code = a.finish()
    assert len(code) <= 0x1F80, len(code)
    prg = bytearray(dmc_wave_bytes(64 * 1024, seed=prg_seed))
    last = len(prg) - 0x2000
    prg[last:last + len(code)] = code
    for off, name in ((0x1FFA, "nmi"), (0x1FFC, "reset"), (0x1FFE, "irq")):
        addr = a.labels[name]
        prg[last + off:last + off + 2] = bytes((addr & 0xFF, addr >> 8))
    return ines(prg, pattern_chr(32 * 1024, chr_seed), mapper=mapper)


def emit_mmc1_serial(a, addr):
    for idx in range(5):
        a.emit(0x8D, addr & 0xFF, addr >> 8)
        if idx < 4:
            a.emit(0x4A)


def emit_all_port_ops(a, base_addrs, ctrl_val, mask_val):
    """Writes and reads all eight PPU registers ($2000..$2007) at the given mirror addresses,
    mixing every read byte (including open-bus reads of write-only registers) into the PRNG."""
    # Write $2003, $2004, $2005 x2, $2006 x2, $2007, $2000, $2001.
    a0, a1, a2, a3, a4, a5, a6, a7 = base_addrs
    a.emit(0xA5, 0x10, 0x8D, a3 & 0xFF, a3 >> 8)   # $2003 OAMADDR
    a.emit(0xA5, 0x11, 0x8D, a4 & 0xFF, a4 >> 8)   # $2004 OAMDATA write
    a.emit(0xAD, a4 & 0xFF, a4 >> 8)               # $2004 OAMDATA read
    emit_mix(a)
    a.emit(0xA5, 0x10, 0x8D, a5 & 0xFF, a5 >> 8)   # $2005 PPUSCROLL x2
    a.emit(0xA5, 0x11, 0x8D, a5 & 0xFF, a5 >> 8)
    a.emit(0xA5, 0x10, 0x29, 0x03, 0x09, 0x20, 0x8D, a6 & 0xFF, a6 >> 8)  # $2006 high ($20-$23)
    a.emit(0xA5, 0x11, 0x8D, a6 & 0xFF, a6 >> 8)   # $2006 low
    a.emit(0xA5, 0x10, 0x8D, a7 & 0xFF, a7 >> 8)   # $2007 PPUDATA write
    a.emit(0xAD, a7 & 0xFF, a7 >> 8)               # $2007 PPUDATA read
    emit_mix(a)
    # Read write-only registers ($2000, $2001, $2003, $2005, $2006) -> PPU open-bus latch!
    for addr in (a0, a1, a3, a5, a6):
        a.emit(0xAD, addr & 0xFF, addr >> 8)
        emit_mix(a)
    # Read $2002 status, write $2002 (updates io_latch only), write $2000 and $2001.
    a.emit(0xAD, a2 & 0xFF, a2 >> 8)
    emit_mix(a)
    a.emit(0xA5, 0x10, 0x8D, a2 & 0xFF, a2 >> 8)
    a.emit(0xA9, ctrl_val, 0x8D, a0 & 0xFF, a0 >> 8)
    a.emit(0xA9, mask_val, 0x8D, a1 & 0xFF, a1 >> 8)


def regs_sweep_rom():
    """Sweeps every PPU register `$2000-$2007` and its mirrors (`$2008-$3FFF`) with rendering off
    (visible dark lines and blanking), and with rendering on (in blanking and while drawing),
    shifting by 1 CPU cycle per iteration (`$18` = 0..127) so every dot position in a scanline
    comes up."""
    a = Asm(0xC000)
    a.label("reset")
    emit_ppu_init(a, ctrl=0x80, mask=0x1E, apu_mask=0x03)

    a.label("main")
    # Wait for NMI (blanking start).
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")

    # Alternate frames: even frames rendering OFF (visible + blank), odd frames rendering ON.
    a.emit(0xA5, 0x14, 0x29, 0x01)
    a.long_branch(0xD0, "mode_on")

    # --- Rendering OFF mode: 8 iterations/frame shifting by +1 cycle each ---
    # First 2 iterations land in blanking; remaining 6 run across visible dark lines with
    # `v` left at palette addresses on every other iteration (background palette hack).
    a.emit(0xA9, 0x00, 0x8D, 0x01, 0x20)           # rendering OFF
    a.emit(0xA9, 0x08, 0x85, 0x19)
    a.label("off_loop")
    emit_delay_exact(a, 0x18, "off_dly")
    a.emit(0xA5, 0x18, 0x29, 0x01)
    a.long_branch(0xD0, "off_mir")
    emit_all_port_ops(a, (0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007), 0x80, 0x00)
    a.jump(0x4C, "off_after")
    a.label("off_mir")
    emit_all_port_ops(a, (0x2008, 0x2101, 0x2202, 0x2403, 0x2804, 0x3005, 0x3FF6, 0x3FF7), 0x80, 0x00)
    a.label("off_after")
    # Also exercise high mirrors $3FF8-$3FFF and set `v` into palette $3F00-$3F1F on alternating steps.
    a.emit(0xA5, 0x10, 0x8D, 0xFB, 0x3F, 0xAD, 0xFC, 0x3F)
    emit_mix(a)
    a.emit(0xA9, 0x3F, 0x8D, 0xFE, 0x3F, 0xA5, 0x18, 0x29, 0x1F, 0x8D, 0xFE, 0x3F)
    a.emit(0xA5, 0x10, 0x29, 0x3F, 0x8D, 0xFF, 0x3F)
    emit_wait_cycles(a, 1750, "off_gap")           # ~1750 cycles (~15 lines) between sweeps
    a.emit(0xE6, 0x18)                             # shift by +1 cycle!
    a.emit(0xC6, 0x19)
    a.long_branch(0xD0, "off_loop")
    emit_pulse_step(a)
    a.jump(0x4C, "main")

    # --- Rendering ON mode: sweeps both in blanking and while drawing ---
    a.label("mode_on")
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)
    a.emit(0xA9, 0x08, 0x85, 0x19)
    a.label("on_loop")
    emit_delay_exact(a, 0x1A, "on_dly")
    a.emit(0xA5, 0x1A, 0x29, 0x01)
    a.long_branch(0xD0, "on_mir")
    emit_all_port_ops(a, (0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007), 0x80, 0x1E)
    a.jump(0x4C, "on_after")
    a.label("on_mir")
    emit_all_port_ops(a, (0x2008, 0x2101, 0x2202, 0x2403, 0x2804, 0x3005, 0x3FF6, 0x3FF7), 0x80, 0x1E)
    a.label("on_after")
    emit_wait_cycles(a, 1750, "on_gap")
    a.emit(0xE6, 0x1A)                             # shift by +1 cycle!
    a.emit(0xC6, 0x19)
    a.long_branch(0xD0, "on_loop")
    emit_pulse_step(a)
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48)
    a.emit(0xA5, 0x10, 0x18, 0x65, 0x14, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x40)

    return finish_nrom(a, prg_seed=11, chr_seed=111)


def ppudata_corners_rom():
    """Tests `$2007` corner cases both with rendering OFF (visible dark lines and blanking,
    exercising `dark_wait`, `finish`, `blank_wait`, `blank_finish` across dots 0, 1, 256-261,
    339, 340) and with rendering ON, shifted by 1 cycle each iteration:
    - `INC $2007`, `DEC $2007`, `ASL $3FF7` (RMW double-write)
    - `STA $2007` twice in a row, `LDA $2007` twice in a row
    - `$2006` twice and immediate `STA $2007` / `LDA $2007`
    - `$2007` wrapping over `$3FFF -> $0000` (both +1 and +32 increment modes)
    - palette addresses `$3F00-$3FFF` (reads, writes, backdrop mirrors, palette hack display)."""
    a = Asm(0xC000)
    a.label("reset")
    emit_ppu_init(a, ctrl=0x80, mask=0x00, apu_mask=0x03)

    a.label("main")
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")

    # 2/3 of frames rendering OFF (visible dark lines & blanking), 1/3 rendering ON.
    a.emit(0xA5, 0x14, 0x29, 0x03)
    a.branch(0xD0, "set_off")
    a.emit(0xA9, 0x1E, 0x85, 0x1B)
    a.jump(0x4C, "apply_mask")
    a.label("set_off")
    a.emit(0xA9, 0x00, 0x85, 0x1B)
    a.label("apply_mask")
    a.emit(0xA5, 0x1B, 0x8D, 0x01, 0x20)

    # Run 8 shifted bursts per frame, advancing exact delay by +1 cycle every burst.
    a.emit(0xA9, 0x08, 0x85, 0x19)
    a.label("burst")
    emit_delay_exact(a, 0x18, "pd_dly")

    # 1. `$2006` twice and then immediate `STA $2007` twice in a row (back-to-back).
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x20)           # +1 increment
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20, 0xA5, 0x18, 0x8D, 0x06, 0x20)
    a.emit(0xA5, 0x10, 0x8D, 0x07, 0x20, 0x8D, 0x07, 0x20)  # STA $2007 twice in a row!

    # 2. `$2006` twice and then immediate `LDA $2007` twice in a row.
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20, 0xA5, 0x18, 0x8D, 0x06, 0x20)
    a.emit(0xAD, 0x07, 0x20)
    a.emit(0xAD, 0x07, 0x20)
    emit_mix(a)

    # 3. `INC $2007`, `DEC $2007`, and mirrored `ASL $3FF7` (RMW double-write on PPUDATA).
    a.emit(0xA9, 0x21, 0x8D, 0x06, 0x20, 0xA5, 0x10, 0x8D, 0x06, 0x20)
    a.emit(0xEE, 0x07, 0x20)                       # INC $2007
    a.emit(0xCE, 0x07, 0x20)                       # DEC $2007
    a.emit(0x0E, 0xF7, 0x3F)                       # ASL $3FF7 (mirror of $2007)
    a.emit(0xAD, 0x07, 0x20)
    emit_mix(a)

    # 4. `$2007` wrapping over `$3FFF -> $0000` (+1 mode, then +32 mode).
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20, 0xA9, 0xFE, 0x8D, 0x06, 0x20)
    a.emit(0xA5, 0x10, 0x8D, 0x07, 0x20)           # $3FFE -> $3FFF
    a.emit(0xA5, 0x11, 0x8D, 0x07, 0x20)           # $3FFF -> $0000 (wraps!)
    a.emit(0xAD, 0x07, 0x20)                       # read $0000
    emit_mix(a)
    a.emit(0xA9, 0x84, 0x8D, 0x00, 0x20)           # +32 increment!
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20, 0xA9, 0xF0, 0x8D, 0x06, 0x20)
    a.emit(0xAD, 0x07, 0x20)                       # $3FF0 -> $0010 (wraps +32!)
    emit_mix(a)
    a.emit(0xA5, 0x10, 0x8D, 0x07, 0x20)           # write $0010 -> $0030
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x20)           # restore +1 increment

    # 5. Palette addresses `$3F00-$3F1F` (and backdrop mirror `$3F10/$3F14`), then leave `v`
    #    inside `$3F00-$3F1F` while rendering is off so dark_wait/finish show palette-hack color!
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20, 0xA5, 0x18, 0x29, 0x1F, 0x8D, 0x06, 0x20)
    a.emit(0xAD, 0x07, 0x20)                       # palette read (returns palette, buffers $2Fxx)
    emit_mix(a)
    a.emit(0xA5, 0x10, 0x29, 0x3F, 0x8D, 0x07, 0x20)  # palette write
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20, 0xA9, 0x10, 0x8D, 0x06, 0x20)
    a.emit(0xA5, 0x11, 0x29, 0x3F, 0x8D, 0x07, 0x20)  # backdrop mirror $3F10 -> $3F00
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20, 0xA5, 0x18, 0x29, 0x1F, 0x8D, 0x06, 0x20)

    # Space out bursts across visible lines (and hit single-cycle spacing around dots 257/339/0/1).
    emit_wait_cycles(a, 1500, "pd_gap")
    a.emit(0xE6, 0x18)
    a.emit(0xC6, 0x19)
    a.long_branch(0xD0, "burst")

    emit_pulse_step(a)
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48)
    a.emit(0xA5, 0x10, 0x18, 0x65, 0x14, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x40)

    return finish_nrom(a, prg_seed=22, chr_seed=112)


def vblank_nmi_edges_rom(region):
    """Tests the exact last cycles before and after VBlank begins and ends, plus switching NMI
    enable (`$2000` bit 7) on while the VBlank flag is already up (triggering immediate/double NMIs).
    Calibrated per region (`ntsc`, `pal`, `dendy`)."""
    # Calibrate waits so `$17 = 0..44` sweeps 1 cycle at a time from ~20 cycles before through ~24
    # cycles after BOTH VBlank end (pre-render dot 1) and VBlank start (vblank_start_line dot 1).
    # NTSC: VBlank = 2273 cyc, visible+post = 27507 cyc.
    # PAL:  VBlank = 7459 cyc, visible+post = 25788 cyc.
    # Dendy: VBlank = 2273 cyc, visible+post = 33191 cyc.
    if region == "pal":
        to_vbl_end = 7459 - 135
        to_vbl_start = 25788 - 70
        nmi_wait_vbl = 33248 + 120
    elif region == "dendy":
        to_vbl_end = 2273 - 135
        to_vbl_start = 33191 - 70
        nmi_wait_vbl = 35464 + 120
    else:
        to_vbl_end = 2273 - 135
        to_vbl_start = 27507 - 70
        nmi_wait_vbl = 29781 + 120

    a = Asm(0xC000)
    a.label("reset")
    emit_ppu_init(a, ctrl=0x80, mask=0x1E, apu_mask=0x03)

    a.label("main")
    # Wait for NMI to synchronize to VBlank start.
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")

    # Every 4th frame: test switching NMI on while the VBlank flag is already up!
    a.emit(0xA5, 0x15, 0x29, 0x03)
    a.long_branch(0xD0, "boundary_frame")

    # --- NMI-on-while-flag-up frame ---
    # Disable NMI (`$2000 = $00`), let VBlank finish and the next VBlank begin with NMI OFF!
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20)           # NMI OFF
    emit_wait_cycles(a, nmi_wait_vbl, "nmi_wait_vbl")
    # Now we are inside VBlank with VBL flag = 1 and NMI = 0. Sweep exact delay, then turn NMI ON!
    emit_delay_exact(a, 0x16, "nmi_on_dly")
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x20)           # NMI ON while VBL flag is UP -> immediate NMI!
    a.emit(0xEA, 0xEA)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20)           # NMI OFF
    a.emit(0xEA)
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x20)           # NMI ON again while VBL flag STILL UP -> 2nd NMI!
    a.emit(0xAD, 0x02, 0x20)                       # clear VBL flag
    emit_mix(a)
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20)           # toggle NMI OFF -> ON after clear (no NMI!)
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x20)
    a.emit(0xE6, 0x15)
    a.emit(0xE6, 0x16)
    emit_pulse_step(a)
    a.jump(0x4C, "main")

    # --- VBlank end & VBlank start boundary sweep frame ---
    a.label("boundary_frame")
    # Wait right up to ~20 cycles before VBlank ends, then sweep exact 1-cycle delay across VBlank end!
    emit_wait_cycles(a, to_vbl_end, "to_end")
    emit_delay_exact(a, 0x17, "end_dly")
    # Perform $2003-$2007 writes, $2002 read, and $2000/$2001 writes right across VBlank end.
    a.emit(0xA5, 0x10, 0x8D, 0x03, 0x20, 0x8D, 0x05, 0x20, 0x8D, 0x05, 0x20)
    a.emit(0xAD, 0x02, 0x20)
    emit_mix(a)
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20, 0xA5, 0x17, 0x8D, 0x06, 0x20)
    a.emit(0xA5, 0x10, 0x8D, 0x07, 0x20)
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x20)

    # Fixed visible+post wait preserves the exact `$17` 1-cycle phase shift across VBlank start!
    emit_wait_cycles(a, to_vbl_start, "to_start")
    # Rotate between: $2002 read (VBL suppression), $2003-$2007 writes (silent_lines NMI timing),
    # and $2000 write right at the VBlank start edge!
    a.emit(0xA5, 0x15, 0x29, 0x03)
    a.emit(0xC9, 0x01)
    a.branch(0xF0, "edge_2002")
    a.emit(0xC9, 0x02)
    a.branch(0xF0, "edge_writes")
    # Case 3: $2000 toggle right across VBlank start.
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20)
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x20)
    a.emit(0xA5, 0x10, 0x8D, 0x07, 0x20)
    a.jump(0x4C, "edge_done")

    a.label("edge_2002")
    # Reading $2002 right at/around VBlank start tests VBL flag suppression & NMI cancellation.
    a.emit(0xAD, 0x02, 0x20)
    emit_mix(a)
    a.emit(0xAD, 0x02, 0x20)
    emit_mix(a)
    a.jump(0x4C, "edge_done")

    a.label("edge_writes")
    # Tight sequence of $2003-$2007 writes crossing VBlank start (tests silent_lines NMI timing).
    a.emit(0xA5, 0x10, 0x8D, 0x03, 0x20, 0x8D, 0x04, 0x20, 0x8D, 0x05, 0x20)
    a.emit(0x8D, 0x05, 0x20, 0x8D, 0x07, 0x20, 0x8D, 0x07, 0x20)

    a.label("edge_done")
    a.emit(0xE6, 0x15)
    a.emit(0xE6, 0x17)                             # shift window by +1 cycle!
    a.emit(0xA5, 0x17, 0x29, 0x3F, 0x85, 0x17)     # wrap 0..63 cycles across boundary
    emit_pulse_step(a)
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48, 0x8A, 0x48)
    # Record exact NMI firing parity & scroll so any 1-cycle NMI shift changes state & picture.
    a.emit(0xE6, 0x14)
    a.emit(0xA5, 0x14, 0x45, 0x15)
    emit_mix(a)
    a.emit(0xA5, 0x10, 0x18, 0x65, 0x14, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0x68, 0xAA, 0x68, 0x40)

    a.label("irq")
    a.emit(0x40)

    return finish_nrom(a, prg_seed=33, chr_seed=113)


def apu_dmc_near_ports_rom():
    """Runs APU frame IRQ (`$4017 = $00`) and active DMC samples (looping and DMC IRQ) right next
    to PPU port accesses (`$2000-$2007` and mirrors, rendering off and on) and `$4014` OAM DMA,
    shifted by 1 cycle each iteration."""
    a = Asm(0xC000)
    a.label("reset")
    emit_ppu_init(a, ctrl=0x80, mask=0x1E, apu_mask=0x0F)
    a.emit(0xA9, 0x00, 0x8D, 0x17, 0x40)           # enable APU 4-step frame IRQ!
    a.emit(0xA9, 0x8F, 0x8D, 0x10, 0x40)           # DMC rate $0F + IRQ
    a.emit(0xA9, 0x40, 0x8D, 0x12, 0x40)           # $D000
    a.emit(0xA9, 0x02, 0x8D, 0x13, 0x40)           # short 33-byte sample -> frequent DMC IRQs
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)           # start DMC
    a.emit(0x58)                                   # CLI

    a.label("main")
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")

    # Alternate rendering off/on and looping/IRQ DMC modes.
    a.emit(0xA5, 0x14, 0x29, 0x01)
    a.branch(0xF0, "dmc_on")
    a.emit(0xA9, 0x00, 0x8D, 0x01, 0x20)           # rendering OFF
    a.emit(0xA9, 0x4F, 0x8D, 0x10, 0x40)           # looping fast DMC
    a.jump(0x4C, "dmc_go")
    a.label("dmc_on")
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)           # rendering ON
    a.emit(0xA9, 0x8F, 0x8D, 0x10, 0x40)           # IRQ-enabled fast DMC
    a.label("dmc_go")
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)

    a.emit(0xA9, 0x0A, 0x85, 0x19)
    a.label("port_loop")
    emit_delay_exact(a, 0x18, "dmc_dly")
    # Hit $2002, $2003, $2004, $2005, $2006, $2007 and mirrors right beside DMC fetches & IRQs!
    a.emit(0xAD, 0x02, 0x20)
    emit_mix(a)
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20, 0xA5, 0x18, 0x8D, 0x06, 0x20)
    a.emit(0xA5, 0x10, 0x8D, 0x07, 0x20, 0xAD, 0x07, 0x20)
    emit_mix(a)
    a.emit(0xA5, 0x11, 0x8D, 0x03, 0x20, 0x8D, 0x04, 0x20, 0xAD, 0x04, 0x20)
    emit_mix(a)
    a.emit(0xAD, 0xF7, 0x3F)                       # mirrored $2007 read during DMC
    emit_mix(a)
    a.emit(0xE6, 0x18)
    a.emit(0xC6, 0x19)
    a.long_branch(0xD0, "port_loop")

    # OAM DMA immediately followed by $2003/$2004/$2007 while DMC is active.
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    a.emit(0xA5, 0x10, 0x8D, 0x03, 0x20, 0xAD, 0x04, 0x20)
    emit_mix(a)
    emit_pulse_step(a)
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48)
    a.emit(0xA5, 0x10, 0x18, 0x65, 0x14, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x48, 0x8A, 0x48, 0xBA)
    a.emit(0xBD, 0x04, 0x01, 0x5D, 0x01, 0x01)     # PC lo ^ saved X
    a.emit(0x4D, 0x15, 0x40)                       # acknowledge APU frame IRQ & observe DMC IRQ
    emit_mix(a)
    a.emit(0xA9, 0x0F, 0x8D, 0x15, 0x40)           # clear DMC IRQ
    a.emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)           # restart DMC
    a.emit(0x68, 0xAA, 0x68, 0x40)

    return finish_nrom(a, prg_seed=44, chr_seed=114)


def mmc1_ports_rom():
    """Mapper 1 (MMC1) with serial PRG/CHR banking interleaved with shifted `$2000-$2007` and
    mirror reads/writes in blanking, rendering off, and rendering on."""
    a = Asm(0xE000)
    a.label("reset")
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x80)
    a.emit(0xA9, 0x1E)                             # 4 KiB CHR, PRG mode 3, vertical mirroring
    emit_mmc1_serial(a, 0x8000)
    a.emit(0xA9, 0x00)
    emit_mmc1_serial(a, 0xA000)
    a.emit(0xA9, 0x01)
    emit_mmc1_serial(a, 0xC000)
    a.emit(0xA9, 0x00)
    emit_mmc1_serial(a, 0xE000)
    emit_ppu_init(a, ctrl=0x80, mask=0x1E, apu_mask=0x03)

    a.label("main")
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")

    a.emit(0xA5, 0x14, 0x29, 0x01)
    a.branch(0xF0, "m1_on")
    a.emit(0xA9, 0x00, 0x85, 0x1B)
    a.jump(0x4C, "m1_go")
    a.label("m1_on")
    a.emit(0xA9, 0x1E, 0x85, 0x1B)
    a.label("m1_go")
    a.emit(0xA5, 0x1B, 0x8D, 0x01, 0x20)

    a.emit(0xA9, 0x06, 0x85, 0x19)
    a.label("m1_lp")
    emit_delay_exact(a, 0x18, "m1_dly")
    a.emit(0xA5, 0x18, 0x29, 0x07)
    emit_mmc1_serial(a, 0xA000)
    a.emit(0xA5, 0x10, 0x29, 0x03)
    emit_mmc1_serial(a, 0xE000)
    a.emit(0xA6, 0x10, 0xBD, 0x00, 0x80)
    emit_mix(a)
    emit_all_port_ops(a, (0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007), 0x80, 0x1E)
    a.emit(0xA5, 0x1B, 0x8D, 0x01, 0x20)
    a.emit(0xE6, 0x18)
    a.emit(0xC6, 0x19)
    a.long_branch(0xD0, "m1_lp")
    emit_pulse_step(a)
    a.jump(0x4C, "main")

    a.label("nmi")
    a.emit(0x48)
    a.emit(0xA5, 0x10, 0x18, 0x65, 0x14, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xE6, 0x14)
    a.emit(0x68, 0x40)

    a.label("irq")
    a.emit(0x40)

    code = a.finish()
    assert len(code) <= 0x1FC0, len(code)
    prg = bytearray(dmc_wave_bytes(64 * 1024, seed=51))
    bank3 = 3 * 16384
    prg[bank3 + 0x2000:bank3 + 0x2000 + len(code)] = code
    for off, name in ((0x3FFA, "nmi"), (0x3FFC, "reset"), (0x3FFE, "irq")):
        addr = a.labels[name]
        prg[bank3 + off:bank3 + off + 2] = bytes((addr & 0xFF, addr >> 8))
    return ines(prg, pattern_chr(32 * 1024, 151), mapper=1)


def mmc3_ports_rom():
    """Mapper 4 (MMC3) alternating frames with scanline IRQ OFF (`$E000`, `deaf == true`) and
    scanline IRQ ON (`$C000/$C001/$E001`, `deaf == false` until pending), including manual A12
    toggling via `$2006` (`$0000 <-> $1000`) while rendering is off and shifted `$2000-$2007`
    reads/writes while rendering is off and on."""
    a = Asm(0xE000)
    a.label("reset")
    emit_ppu_init(a, ctrl=0x88, mask=0x1E, apu_mask=0x03)
    a.emit(0xA9, 0x80, 0x8D, 0x01, 0xA0)           # PRG RAM enable
    a.emit(0x58)                                   # CLI

    a.label("main")
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")

    # Even frames: MMC3 IRQ OFF (`deaf == true`), test manual A12 clocking via $2006 + dark/lit ports.
    # Odd frames:  MMC3 IRQ ON (`deaf == false` -> fires -> `irq_pending == true`), test split & ports.
    a.emit(0xA5, 0x14, 0x29, 0x01)
    a.long_branch(0xD0, "m3_irq_on")

    # --- IRQ OFF ---
    a.emit(0x8D, 0x00, 0xE0)                       # disable & ack MMC3 IRQ
    a.emit(0xA9, 0x00, 0x8D, 0x01, 0x20)           # rendering OFF
    a.emit(0xA9, 0x06, 0x85, 0x19)
    a.label("m3_off_lp")
    emit_delay_exact(a, 0x18, "m3o_dly")
    # Toggle PPU A12 via $2006 ($0000 -> $1000 -> $0000) and access $2007 while IRQ is OFF.
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x10, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xAD, 0x07, 0x20)
    emit_mix(a)
    emit_all_port_ops(a, (0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007), 0x88, 0x00)
    a.emit(0xE6, 0x18)
    a.emit(0xC6, 0x19)
    a.long_branch(0xD0, "m3_off_lp")
    emit_pulse_step(a)
    a.jump(0x4C, "main")

    # --- IRQ ON ---
    a.label("m3_irq_on")
    a.emit(0xA9, 0x14, 0x8D, 0x00, 0xC0)           # latch = 20 scanlines
    a.emit(0x8D, 0x01, 0xC0, 0x8D, 0x01, 0xE0)     # reload & enable MMC3 IRQ
    a.emit(0xA9, 0x88, 0x8D, 0x00, 0x20)           # BG $0000, sprites $1000
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)           # rendering ON
    a.emit(0xA9, 0x06, 0x85, 0x19)
    a.label("m3_on_lp")
    emit_delay_exact(a, 0x1A, "m3n_dly")
    a.emit(0xA9, 0x06, 0x8D, 0x00, 0x80)
    a.emit(0xA5, 0x10, 0x29, 0x05, 0x8D, 0x01, 0x80)
    a.emit(0xA6, 0x11, 0xBD, 0x00, 0x80)
    emit_mix(a)
    # Mix manual $2006 A12 writes and $2000-$2007 accesses while MMC3 IRQ is armed!
    a.emit(0xAD, 0x02, 0x20)
    emit_mix(a)
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0xA5, 0x10, 0x8D, 0x03, 0x20, 0xAD, 0x04, 0x20)
    emit_mix(a)
    emit_wait_cycles(a, 1400, "m3_gap")
    a.emit(0xE6, 0x1A)
    a.emit(0xC6, 0x19)
    a.long_branch(0xD0, "m3_on_lp")
    emit_pulse_step(a)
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
    emit_mix(a)
    a.emit(0x8D, 0x00, 0xE0)                       # ack MMC3 IRQ
    a.emit(0xA9, 0x20, 0x8D, 0x00, 0xC0, 0x8D, 0x01, 0xC0, 0x8D, 0x01, 0xE0)
    a.emit(0xA5, 0x10, 0x8D, 0x05, 0x20, 0xA5, 0x11, 0x8D, 0x05, 0x20)
    a.emit(0x68, 0xAA, 0x68, 0x40)

    return finish_64k_last8k(a, mapper=4, prg_seed=61, chr_seed=161)


def mmc5_ports_rom():
    """Mapper 5 (MMC5) alternating scanline IRQ OFF (`$5204 = $00`, `deaf == true`, where MMC5
    still snoops `$2000`, `$2001`, and PPU bus reads!) and scanline IRQ ON (`$5204 = $80`,
    `deaf == false`), toggling 8x16 sprites (`$2000` bit 5), rendering (`$2001`), `$2006`/`$2007`,
    and driving MMC5 pulse audio (`$5000-$5015`)."""
    a = Asm(0xE000)
    a.label("reset")
    a.emit(0xA9, 0x03, 0x8D, 0x00, 0x51)           # 8 KiB PRG mode
    a.emit(0xA9, 0x00, 0x8D, 0x01, 0x51)           # 8 KiB CHR mode
    a.emit(0xA9, 0x02, 0x8D, 0x02, 0x51, 0xA9, 0x01, 0x8D, 0x03, 0x51)  # unlock PRG RAM
    a.emit(0xA9, 0x01, 0x8D, 0x04, 0x51)           # ExRAM extended-attribute mode
    a.emit(0xA9, 0x44, 0x8D, 0x05, 0x51)           # vertical mirroring
    a.emit(0xA9, 0x80, 0x8D, 0x14, 0x51, 0xA9, 0x81, 0x8D, 0x15, 0x51)
    a.emit(0xA9, 0x86, 0x8D, 0x16, 0x51, 0xA9, 0x87, 0x8D, 0x17, 0x51)
    a.emit(0xA9, 0x00, 0x8D, 0x27, 0x51, 0x8D, 0x2B, 0x51)
    a.emit(0xA9, 0x03, 0x8D, 0x15, 0x50)           # enable MMC5 pulses
    a.emit(0xA9, 0x9F, 0x8D, 0x00, 0x50, 0xA9, 0x8F, 0x8D, 0x04, 0x50)
    emit_ppu_init(a, ctrl=0x80, mask=0x1E, apu_mask=0x03)
    a.emit(0x58)                                   # CLI

    a.label("main")
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")

    # Even frames: MMC5 IRQ OFF (`deaf == true`) — snoop $2000 (8x16 toggle), $2001, $2006/$2007!
    # Odd frames:  MMC5 IRQ ON (`deaf == false`) — scanline IRQ fires mid-frame.
    a.emit(0xA5, 0x14, 0x29, 0x01)
    a.branch(0xD0, "m5_irq_on")
    a.emit(0xA9, 0x00, 0x8D, 0x04, 0x52)           # IRQ OFF
    a.jump(0x4C, "m5_body")
    a.label("m5_irq_on")
    a.emit(0xA9, 0x30, 0x8D, 0x03, 0x52)           # scanline 48
    a.emit(0xA9, 0x80, 0x8D, 0x04, 0x52)           # IRQ ON

    a.label("m5_body")
    a.emit(0xA9, 0x06, 0x85, 0x19)
    a.label("m5_lp")
    emit_delay_exact(a, 0x18, "m5_dly")
    # Toggle $2000 bit 5 (8x16 sprites -> MMC5 snoops $2000!) and $2001 (MMC5 snoops $2001!).
    a.emit(0xA5, 0x18, 0x29, 0x01)
    a.branch(0xF0, "m5_8x8")
    a.emit(0xA9, 0xA0, 0x8D, 0x00, 0x20)           # 8x16 sprites
    a.emit(0xA9, 0x00, 0x8D, 0x01, 0x20)           # rendering OFF (clears MMC5 in-frame!)
    a.jump(0x4C, "m5_acc")
    a.label("m5_8x8")
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x20)           # 8x8 sprites
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)           # rendering ON
    a.label("m5_acc")
    # $2006/$2007 reads/writes + $5204 status check!
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20, 0xA5, 0x18, 0x8D, 0x06, 0x20)
    a.emit(0xA5, 0x10, 0x8D, 0x07, 0x20, 0xAD, 0x07, 0x20)
    emit_mix(a)
    a.emit(0xAD, 0x04, 0x52)                       # read MMC5 $5204 (in-frame & IRQ pending!)
    emit_mix(a)
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)
    emit_wait_cycles(a, 1200, "m5_gap")
    a.emit(0xE6, 0x18)
    a.emit(0xC6, 0x19)
    a.long_branch(0xD0, "m5_lp")

    # Drive both APU and MMC5 pulse audio.
    emit_pulse_step(a)
    a.emit(0xA5, 0x10, 0x8D, 0x02, 0x50)
    a.emit(0xA5, 0x11, 0x29, 0x07, 0x09, 0x08, 0x8D, 0x03, 0x50)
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
    a.emit(0x4D, 0x04, 0x52)                       # ack MMC5 scanline IRQ
    emit_mix(a)
    a.emit(0x68, 0xAA, 0x68, 0x40)

    return finish_64k_last8k(a, mapper=5, prg_seed=71, chr_seed=171)


def vrc4_ports_rom():
    """Mapper 23 (VRC4) with its timer running in both scanline-prescaler mode (`$F002 = $03`)
    and CPU-cycle mode (`$F002 = $07`), alongside shifted `$2000-$2007` reads/writes with
    rendering off and on (`deaf == true` with board's own CPU clock)."""
    a = Asm(0xE000)
    a.label("reset")
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x80, 0xA9, 0x01, 0x8D, 0x00, 0xA0)  # PRG banks 0, 1
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x90)           # vertical mirroring
    emit_ppu_init(a, ctrl=0x80, mask=0x1E, apu_mask=0x03)
    a.emit(0x58)                                   # CLI

    a.label("main")
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")

    # Arm VRC4 IRQ: even frames scanline prescaler mode ($03), odd frames CPU cycle mode ($07).
    a.emit(0xA5, 0x14, 0x29, 0x01)
    a.branch(0xD0, "v4_cyc")
    a.emit(0xA9, 0x08, 0x8D, 0x00, 0xF0)           # latch lo = 8
    a.emit(0xA9, 0x0E, 0x8D, 0x01, 0xF0)           # latch hi = E -> $E8 (24 scanlines)
    a.emit(0xA9, 0x03, 0x8D, 0x02, 0xF0)           # scanline mode, enable, enable-after-ack
    a.emit(0xA9, 0x00, 0x85, 0x1B)                 # rendering OFF
    a.jump(0x4C, "v4_run")
    a.label("v4_cyc")
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0xF0)
    a.emit(0xA9, 0x00, 0x8D, 0x01, 0xF0)           # latch = $00 -> fires every 256 CPU cycles!
    a.emit(0xA9, 0x07, 0x8D, 0x02, 0xF0)           # cycle mode, enable, enable-after-ack
    a.emit(0xA9, 0x1E, 0x85, 0x1B)                 # rendering ON

    a.label("v4_run")
    a.emit(0xA5, 0x1B, 0x8D, 0x01, 0x20)
    a.emit(0xA9, 0x06, 0x85, 0x19)
    a.label("v4_lp")
    emit_delay_exact(a, 0x18, "v4_dly")
    emit_all_port_ops(a, (0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007), 0x80, 0x1E)
    a.emit(0xA5, 0x1B, 0x8D, 0x01, 0x20)
    a.emit(0xE6, 0x18)
    a.emit(0xC6, 0x19)
    a.long_branch(0xD0, "v4_lp")
    emit_pulse_step(a)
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
    emit_mix(a)
    a.emit(0x8D, 0x03, 0xF0)                       # acknowledge VRC4 IRQ (keeps running!)
    a.emit(0x68, 0xAA, 0x68, 0x40)

    return finish_64k_last8k(a, mapper=23, prg_seed=81, chr_seed=181)


def fme7_ports_rom():
    """Mapper 69 (Sunsoft FME-7) with its 16-bit CPU-cycle down-counter IRQ running alongside
    shifted `$2000-$2007` reads/writes with rendering off and on (`deaf == true` with board's
    own CPU clock)."""
    a = Asm(0xE000)
    a.label("reset")
    # Set PRG banks $8000/$A000/$C000 and mirroring = vertical.
    for cmd, val in ((0x09, 0x00), (0x0A, 0x01), (0x0B, 0x02), (0x0C, 0x00)):
        a.emit(0xA9, cmd, 0x8D, 0x00, 0x80, 0xA9, val, 0x8D, 0x00, 0xA0)
    emit_ppu_init(a, ctrl=0x80, mask=0x1E, apu_mask=0x03)
    a.emit(0x58)                                   # CLI

    a.label("main")
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")

    # Arm FME-7 16-bit down-counter to ~600 cycles ($0258) and enable counter + IRQ ($81).
    a.emit(0xA9, 0x0E, 0x8D, 0x00, 0x80, 0xA9, 0x58, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x0F, 0x8D, 0x00, 0x80, 0xA9, 0x02, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x0D, 0x8D, 0x00, 0x80, 0xA9, 0x81, 0x8D, 0x00, 0xA0)

    a.emit(0xA5, 0x14, 0x29, 0x01)
    a.branch(0xF0, "f7_on")
    a.emit(0xA9, 0x00, 0x85, 0x1B)
    a.jump(0x4C, "f7_run")
    a.label("f7_on")
    a.emit(0xA9, 0x1E, 0x85, 0x1B)
    a.label("f7_run")
    a.emit(0xA5, 0x1B, 0x8D, 0x01, 0x20)

    a.emit(0xA9, 0x06, 0x85, 0x19)
    a.label("f7_lp")
    emit_delay_exact(a, 0x18, "f7_dly")
    emit_all_port_ops(a, (0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007), 0x80, 0x1E)
    a.emit(0xA5, 0x1B, 0x8D, 0x01, 0x20)
    a.emit(0xE6, 0x18)
    a.emit(0xC6, 0x19)
    a.long_branch(0xD0, "f7_lp")
    emit_pulse_step(a)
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
    emit_mix(a)
    # Reload FME-7 counter to $0300 and re-enable (command $D clears irq_pending).
    a.emit(0xA9, 0x0E, 0x8D, 0x00, 0x80, 0xA9, 0x00, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x0F, 0x8D, 0x00, 0x80, 0xA9, 0x03, 0x8D, 0x00, 0xA0)
    a.emit(0xA9, 0x0D, 0x8D, 0x00, 0x80, 0xA9, 0x81, 0x8D, 0x00, 0xA0)
    a.emit(0x68, 0xAA, 0x68, 0x40)

    return finish_64k_last8k(a, mapper=69, prg_seed=91, chr_seed=191)


def namco163_ports_rom():
    """Mapper 19 (Namco 163) with its 15-bit CPU-cycle IRQ counter (`$5000/$5800`), nametable/CHR
    window mapping (`$8000-$D800` mixing CIRAM `$E0/$E1` and CHR ROM), N163 internal sound RAM
    (`$F800/$4800`), and shifted `$2000-$2007` reads/writes with rendering off and on."""
    a = Asm(0xE000)
    a.label("reset")
    # PRG banks $8000/$A000/$C000 (bit 6 of $E000 = 0 enables N163 sound).
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0xE0)
    a.emit(0xA9, 0x01, 0x8D, 0x00, 0xE8)
    a.emit(0xA9, 0x02, 0x8D, 0x00, 0xF0)
    # Pattern windows 0..7 -> CHR banks 0..7; nametables 8..11 -> CIRAM pages $E0/$E1/$E0/$E1.
    for idx in range(8):
        addr = 0x8000 + idx * 0x800
        a.emit(0xA9, idx, 0x8D, addr & 0xFF, addr >> 8)
    for idx, page in enumerate((0xE0, 0xE1, 0xE0, 0xE1)):
        addr = 0xC000 + idx * 0x800
        a.emit(0xA9, page, 0x8D, addr & 0xFF, addr >> 8)
    # Initialize N163 sound RAM channel 8 ($78-$7F) + wave at $00-$07.
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0xF8)           # auto-increment from $00
    for val in (0x13, 0x57, 0x9B, 0xDF, 0xFD, 0xB9, 0x75, 0x31):
        a.emit(0xA9, val, 0x8D, 0x00, 0x48)
    a.emit(0xA9, 0xF8, 0x8D, 0x00, 0xF8)           # auto-increment from $78 (channel 8)
    for val in (0x40, 0x00, 0x08, 0x00, 0xF0, 0x00, 0x00, 0x0C):
        a.emit(0xA9, val, 0x8D, 0x00, 0x48)
    emit_ppu_init(a, ctrl=0x80, mask=0x1E, apu_mask=0x03)
    a.emit(0x58)                                   # CLI

    a.label("main")
    a.emit(0xA5, 0x14)
    a.label("wait_nmi")
    a.emit(0xC5, 0x14)
    a.branch(0xF0, "wait_nmi")

    # Arm N163 15-bit up-counter to $7D00 (~768 cycles until $7FFF -> IRQ).
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x50)
    a.emit(0xA9, 0xFD, 0x8D, 0x00, 0x58)           # bit 7 = enable, high = $7D

    a.emit(0xA5, 0x14, 0x29, 0x01)
    a.branch(0xF0, "n163_on")
    a.emit(0xA9, 0x00, 0x85, 0x1B)
    a.jump(0x4C, "n163_run")
    a.label("n163_on")
    a.emit(0xA9, 0x1E, 0x85, 0x1B)
    a.label("n163_run")
    a.emit(0xA5, 0x1B, 0x8D, 0x01, 0x20)

    a.emit(0xA9, 0x06, 0x85, 0x19)
    a.label("n163_lp")
    emit_delay_exact(a, 0x18, "n163_dly")
    # Switch nametable window $C800 between CIRAM ($E1) and CHR ROM bank ($02), then access ports!
    a.emit(0xA5, 0x18, 0x29, 0x01)
    a.branch(0xF0, "n163_ciram")
    a.emit(0xA9, 0x02, 0x8D, 0x00, 0xC8)
    a.jump(0x4C, "n163_ports")
    a.label("n163_ciram")
    a.emit(0xA9, 0xE1, 0x8D, 0x00, 0xC8)
    a.label("n163_ports")
    # Read back N163 internal RAM phase byte via $F800/$4800 and mix into PRNG.
    a.emit(0xA9, 0x79, 0x8D, 0x00, 0xF8, 0xAD, 0x00, 0x48)
    emit_mix(a)
    emit_all_port_ops(a, (0x2000, 0x2001, 0x2002, 0x2003, 0x2004, 0x2005, 0x2006, 0x2007), 0x80, 0x1E)
    a.emit(0xA5, 0x1B, 0x8D, 0x01, 0x20)
    a.emit(0xE6, 0x18)
    a.emit(0xC6, 0x19)
    a.long_branch(0xD0, "n163_lp")
    emit_pulse_step(a)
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
    emit_mix(a)
    # Re-arm N163 IRQ counter (~1024 cycles) & acknowledge.
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x50, 0xA9, 0xFC, 0x8D, 0x00, 0x58)
    a.emit(0x68, 0xAA, 0x68, 0x40)

    return finish_64k_last8k(a, mapper=19, prg_seed=99, chr_seed=199)


class PortFastFrames(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def path(self, name):
        return os.path.join(self.folder, name)

    def write(self, name, content):
        p = self.path(name)
        with open(p, "wb") as f:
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
        self.assertGreater(len(pictures), frames // 4, ("pictures did not vary", options))
        if listens:
            self.assertGreater(len(set(sound_of(blocks[1]))), 50, ("WAV audio was silent", options))
        return blocks

    def test_regs_and_mirrors_shifted(self):
        rom_path = self.write("regs_sweep.nes", regs_sweep_rom())
        states = {}
        for region in REGIONS:
            with self.subTest(region=region):
                res = self.both(rom_path, 36, "--region", region, "--frames", "36")
                states[region] = res[2]
        self.assertNotEqual(states["ntsc"], states["pal"])
        self.assertNotEqual(states["ntsc"], states["dendy"])
        with self.subTest(console="famicom", region="ntsc"):
            self.both(rom_path, 24, "--console", "famicom", "--region", "ntsc", "--frames", "24")

    def test_ppudata_corners(self):
        rom_path = self.write("ppudata_corners.nes", ppudata_corners_rom())
        for region in REGIONS:
            with self.subTest(region=region):
                self.both(rom_path, 36, "--region", region, "--frames", "36")

    def test_vblank_boundaries_and_nmi(self):
        for region in REGIONS:
            rom_path = self.write(f"vblank_nmi_{region}.nes", vblank_nmi_edges_rom(region))
            with self.subTest(region=region):
                self.both(rom_path, 60, "--region", region, "--frames", "60")

    def test_sound_irq_and_dmc_near_ports(self):
        rom_path = self.write("apu_dmc_ports.nes", apu_dmc_near_ports_rom())
        for region in REGIONS:
            with self.subTest(region=region):
                self.both(rom_path, 30, "--region", region, "--frames", "30")
        with self.subTest(console="famicom", region="ntsc"):
            self.both(rom_path, 24, "--console", "famicom", "--region", "ntsc", "--frames", "24")

    def test_mmc1_ports(self):
        rom_path = self.write("mmc1_ports.nes", mmc1_ports_rom())
        for region in REGIONS:
            with self.subTest(region=region):
                self.both(rom_path, 24, "--region", region, "--frames", "24")

    def test_mmc3_ports_irq_off_and_on(self):
        rom_path = self.write("mmc3_ports.nes", mmc3_ports_rom())
        for region in REGIONS:
            with self.subTest(region=region):
                self.both(rom_path, 24, "--region", region, "--frames", "24")

    def test_mmc5_ports(self):
        rom_path = self.write("mmc5_ports.nes", mmc5_ports_rom())
        for region in REGIONS:
            for listens in (True, False):
                with self.subTest(region=region, wav=listens):
                    self.both(rom_path, 24, "--region", region, "--frames", "24", listens=listens)

    def test_vrc4_ports_with_timer(self):
        rom_path = self.write("vrc4_ports.nes", vrc4_ports_rom())
        for region in REGIONS:
            with self.subTest(region=region):
                self.both(rom_path, 24, "--region", region, "--frames", "24")

    def test_fme7_ports_with_timer(self):
        rom_path = self.write("fme7_ports.nes", fme7_ports_rom())
        for region in REGIONS:
            with self.subTest(region=region):
                self.both(rom_path, 24, "--region", region, "--frames", "24")

    def test_namco163_ports(self):
        rom_path = self.write("n163_ports.nes", namco163_ports_rom())
        for region in REGIONS:
            with self.subTest(region=region):
                self.both(rom_path, 24, "--region", region, "--frames", "24")


if __name__ == "__main__":
    unittest.main()
