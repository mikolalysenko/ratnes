"""Adversarial attack tests for `ratnes search` (`exact::from_image` and `--hint`).

Uses only synthetic ROMs built in memory via `harness.ines` and
`cart_helpers.nes2`. Never reads external files or game images.
"""
import os
import re
import tempfile
import unittest
from pathlib import Path

import harness
from cart_helpers import nes2


def write_rnm(
    path,
    frames=(),
    region="ntsc",
    ram="fill:00",
    alignment=0,
    port0="gamepad",
    port1="none",
    port2="none",
    extras=(),
    events=(),
    raw_ports=(),
    savestate=None,
    fourscore=False,
    microphone=False,
    fds=False,
    expansion=None,
    rom_sha256=None,
    rom_md5=None,
    ane_magic=None,
    lxa_magic=None,
    unexpected_dmc_reload=None,
):
    lines = [
        "rnm 1",
        f"region {region}",
        f"power-on.ram {ram}",
        f"power-on.alignment {alignment}",
    ]
    if ane_magic is not None:
        lines.append(f"power-on.ane-magic {ane_magic:02x}")
    if lxa_magic is not None:
        lines.append(f"power-on.lxa-magic {lxa_magic:02x}")
    if unexpected_dmc_reload is not None:
        lines.append(
            f"power-on.unexpected-dmc-reload {'1' if unexpected_dmc_reload else '0'}"
        )
    lines.extend([
        f"port0 {port0}",
        f"port1 {port1}",
        f"port2 {port2}",
    ])
    if fourscore:
        lines.append("fourscore 1")
    if microphone:
        lines.append("microphone 1")
    if fds:
        lines.append("fds 1")
    if expansion is not None:
        lines.append(f"expansion {expansion}")
    if savestate is not None:
        lines.append(f"savestate {savestate}")
    if rom_sha256 is not None:
        lines.append(f"rom.sha256 {rom_sha256}")
    if rom_md5 is not None:
        lines.append(f"rom.md5 {rom_md5}")
    for key, val in extras:
        lines.append(f"extra {key} {val}")
    for line in frames:
        lines.append(line)
    for line in raw_ports:
        lines.append(line)
    for line in events:
        lines.append(line)
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_fm2(path, frames=(), pal_flag=0, extras=()):
    lines = [
        "version 3",
        f"palFlag {pal_flag}",
        "port0 1",
        "port1 0",
        "port2 0",
    ]
    for key, val in extras:
        lines.append(f"{key} {val}")
    for line in frames:
        lines.append(line)
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def make_ines1_with_trainer(prg, trainer, chr_data=b"", mapper=0, mirroring=0, battery=False, timing=0):
    """Build an iNES 1.0 image with a 512-byte trainer (flags6 bit 2)."""
    prg = bytes(prg)
    chr_data = bytes(chr_data)
    trainer = bytes(trainer)
    assert len(trainer) == 512
    assert len(prg) % 16384 == 0
    assert len(chr_data) % 8192 == 0
    flags6 = ((mapper & 0x0F) << 4) | (mirroring & 0x01) | 0x04
    if battery:
        flags6 |= 0x02
    flags7 = mapper & 0xF0
    header = bytes([
        0x4E, 0x45, 0x53, 0x1A,
        len(prg) // 16384,
        len(chr_data) // 8192,
        flags6,
        flags7,
        0,
        timing & 0x01,
        0, 0, 0, 0, 0, 0,
    ])
    return header + trainer + prg + chr_data


def make_nrom_rom(reset_code, nmi_code=b"\x40", irq_code=b"\x40", **ines_kwargs):
    """Build a 16 KiB NROM image with reset at $C000, NMI at $C100, IRQ at $C300."""
    prg = bytearray([0xEA] * 16384)
    prg[0x0000:len(reset_code)] = reset_code
    prg[0x0100:0x0100 + len(nmi_code)] = nmi_code
    prg[0x0300:0x0300 + len(irq_code)] = irq_code
    prg[0x3FFA:0x3FFC] = (0xC100).to_bytes(2, "little")
    prg[0x3FFC:0x3FFE] = (0xC000).to_bytes(2, "little")
    prg[0x3FFE:0x4000] = (0xC300).to_bytes(2, "little")
    return harness.ines(prg, mapper=0, **ines_kwargs), prg


def pad_read_loop(port=0):
    """Read controller `port` (0 or 1) into ZP $00 (R=bit7 .. A=bit0)."""
    return bytes([
        0xA9, 0x01, 0x8D, 0x16, 0x40,       # STA $4016 (strobe 1)
        0xA9, 0x00, 0x8D, 0x16, 0x40,       # STA $4016 (strobe 0)
        0xA0, 0x08,                         # LDY #8
        0xAD, 0x16 + port, 0x40,            # LDA $4016/$4017
        0x4A,                               # LSR A
        0x66, 0x00,                         # ROR $00
        0x88,                               # DEY
        0xD0, 0xF7,                         # BNE -9
    ])


def reset_stub(init_code=b"", enable_nmi=True, base=0xC000, survives_reset=False):
    code = bytearray([
        0x78, 0xD8,                         # SEI; CLD
        0xA2, 0xFF, 0x9A,                   # LDX #$FF; TXS
        0xA9, 0x00, 0x8D, 0x00, 0x20,       # PPUCTRL = 0
        0x8D, 0x01, 0x20,                   # PPUMASK = 0
    ])
    if survives_reset:
        # A reset leaves the vblank flag set, and then the first wait would not wait.
        # https://www.nesdev.org/wiki/PPU_power_up_state
        code.extend([0x2C, 0x02, 0x20])
    code.extend([
        0x2C, 0x02, 0x20, 0x10, 0xFB,       # wait vblank 1
        0x2C, 0x02, 0x20, 0x10, 0xFB,       # wait vblank 2
    ])
    code.extend(init_code)
    if enable_nmi:
        code.extend([0xA9, 0x80, 0x8D, 0x00, 0x20])
    idle = base + len(code)
    code.extend([0x4C, idle & 0xFF, idle >> 8])
    return bytes(code)


def build_grid_game(survives_reset=False):
    """Minimal 5x2 grid (x at $10, y at $11, dead at $12) with balanced cycles."""
    base_reset = 0xC000
    base_nmi = 0xC100
    init = bytes([
        0xA9, 0x01, 0x85, 0x10,  # x = 1
        0xA9, 0x00, 0x85, 0x11,  # y = 0
        0x85, 0x12,              # dead = 0
        0x85, 0x00,              # scratch = 0
    ])
    reset = reset_stub(init, enable_nmi=True, base=base_reset, survives_reset=survives_reset)

    nmi = bytearray([0x48, 0x98, 0x48])
    nmi.extend(pad_read_loop(0))

    def emit_fixed(branch_op, op_bytes):
        end_addr = base_nmi + len(nmi) + 11
        nmi.extend([branch_op, 0x05])
        nmi.extend(op_bytes)
        nmi.extend([0x4C, end_addr & 0xFF, end_addr >> 8])
        nmi.extend([0xEA, 0xEA, 0x24, 0x00])

    for mask, op in (
        (0x80, (0xE6, 0x10)),
        (0x40, (0xC6, 0x10)),
        (0x20, (0xE6, 0x11)),
        (0x10, (0xC6, 0x11)),
    ):
        nmi.extend([0xA5, 0x00, 0x29, mask])
        emit_fixed(0xF0, op)

    for addr, bad, fix in (
        (0x10, 0xFF, (0xE6, 0x10)),
        (0x10, 0x05, (0xC6, 0x10)),
        (0x11, 0xFF, (0xE6, 0x11)),
        (0x11, 0x02, (0xC6, 0x11)),
    ):
        nmi.extend([0xA5, addr, 0xC9, bad])
        emit_fixed(0xD0, fix)

    nmi.extend([0xA5, 0x10, 0x49, 0x02, 0x05, 0x11])
    emit_fixed(0xD0, (0xE6, 0x12))
    nmi.extend([0xA9, 0x00, 0x85, 0x00])
    nmi.extend([0x68, 0xA8, 0x68, 0x40])
    rom, _ = make_nrom_rom(reset, bytes(nmi))
    return rom


def build_clear_ram_counter():
    """Clears $0000-$07FF on reset, then increments $10 on R and $11 on D."""
    init = bytes([
        0xA9, 0x00, 0xAA,        # LDA #0; TAX
        0x95, 0x00,              # STA $00,X
        0x9D, 0x00, 0x01,        # STA $0100,X
        0x9D, 0x00, 0x02,
        0x9D, 0x00, 0x03,
        0x9D, 0x00, 0x04,
        0x9D, 0x00, 0x05,
        0x9D, 0x00, 0x06,
        0x9D, 0x00, 0x07,
        0xE8, 0xD0, 0xE6,        # INX; BNE -26
    ])
    reset = reset_stub(init, enable_nmi=True)
    nmi = bytearray([0x48, 0x98, 0x48])
    nmi.extend(pad_read_loop(0))
    nmi.extend([
        0xA5, 0x00, 0x29, 0x80, 0xF0, 0x02, 0xE6, 0x10,  # R -> INC $10
        0xA5, 0x00, 0x29, 0x20, 0xF0, 0x02, 0xE6, 0x11,  # D -> INC $11
        0xA9, 0x00, 0x85, 0x00,
        0x68, 0xA8, 0x68, 0x40,
    ])
    rom, _ = make_nrom_rom(reset, bytes(nmi))
    return rom


def build_cap_game(mode):
    """Two-layer game exposing --hint + --max-states interaction.

    After 2 empty prefix frames, NMI reads pad 1:
      Depth 1 ($10 == 0 -> 1):
        R ($80) -> $11 = 1 (state A)
        D ($20) -> $11 = 2 (state B)
        other   -> $14 = 1 (avoided with --avoid eq:0014:01)
      Depth 2 ($10 == 1 -> 2):
        mode == 'hint_bypasses_cap' (buttons R,D,L, max-states 2):
          A: R -> $13=1, D -> $13=2, L -> $13=3 (hits cap on L)
          B: R -> $12=1 (WIN)
        mode == 'hint_triggers_cap' (buttons R,D,L,U, max-states 2):
          A: R -> $12=1 (WIN)
          B: R -> $13=1, D -> $13=2, L -> $13=3 (hits cap on L), U -> $12=1 (WIN)
    """
    init = bytes([
        0xA9, 0x00, 0x85, 0x10, 0x85, 0x11, 0x85, 0x12,
        0x85, 0x13, 0x85, 0x14, 0x85, 0x00,
    ])
    reset = reset_stub(init, enable_nmi=True)

    # Assemble NMI with symbolic labels
    nmi = bytearray()
    labels = {}
    fixups = []

    def mark(name):
        labels[name] = len(nmi)

    def branch(op, target):
        nmi.append(op)
        fixups.append((len(nmi), target))
        nmi.append(0)

    def jmp(target):
        nmi.append(0x4C)
        fixups.append(("abs", len(nmi), target))
        nmi.extend([0, 0])

    nmi.extend([0x48, 0x98, 0x48])
    nmi.extend(pad_read_loop(0))

    # if $10 == 0 goto depth1; else if $10 == 1 goto depth2; else done
    nmi.extend([0xA5, 0x10])
    branch(0xF0, "depth1")
    nmi.extend([0xC9, 0x01])
    branch(0xF0, "depth2")
    jmp("done")

    mark("depth1")
    nmi.extend([0xE6, 0x10])  # $10 = 1
    nmi.extend([0xA5, 0x00, 0x29, 0x80])
    branch(0xF0, "d1_not_r")
    nmi.extend([0xA9, 0x01, 0x85, 0x11])
    jmp("done")
    mark("d1_not_r")
    nmi.extend([0xA5, 0x00, 0x29, 0x20])
    branch(0xF0, "d1_avoid")
    nmi.extend([0xA9, 0x02, 0x85, 0x11])
    jmp("done")
    mark("d1_avoid")
    nmi.extend([0xA9, 0x01, 0x85, 0x14])
    jmp("done")

    mark("depth2")
    nmi.extend([0xE6, 0x10])  # $10 = 2
    nmi.extend([0xA5, 0x11, 0xC9, 0x01])
    branch(0xF0, "d2_a")
    nmi.extend([0xC9, 0x02])
    branch(0xF0, "d2_b")
    jmp("done")

    mark("d2_a")
    if mode == "hint_bypasses_cap":
        # A: R -> $13=1, D -> $13=2, L -> $13=3
        nmi.extend([0xA5, 0x00, 0x29, 0x80])
        branch(0xF0, "a_not_r")
        nmi.extend([0xA9, 0x01, 0x85, 0x13])
        jmp("done")
        mark("a_not_r")
        nmi.extend([0xA5, 0x00, 0x29, 0x20])
        branch(0xF0, "a_not_d")
        nmi.extend([0xA9, 0x02, 0x85, 0x13])
        jmp("done")
        mark("a_not_d")
        nmi.extend([0xA9, 0x03, 0x85, 0x13])
        jmp("done")
    else:
        # A: R -> win ($12=1), else -> $13=9
        nmi.extend([0xA5, 0x00, 0x29, 0x80])
        branch(0xF0, "a_lose")
        nmi.extend([0xA9, 0x01, 0x85, 0x12])
        jmp("done")
        mark("a_lose")
        nmi.extend([0xA9, 0x09, 0x85, 0x13])
        jmp("done")

    mark("d2_b")
    if mode == "hint_bypasses_cap":
        # B: R -> win ($12=1), else -> $13=4
        nmi.extend([0xA5, 0x00, 0x29, 0x80])
        branch(0xF0, "b_lose")
        nmi.extend([0xA9, 0x01, 0x85, 0x12])
        jmp("done")
        mark("b_lose")
        nmi.extend([0xA9, 0x04, 0x85, 0x13])
        jmp("done")
    else:
        # B: R -> $13=1, D -> $13=2, L -> $13=3, U -> win ($12=1)
        nmi.extend([0xA5, 0x00, 0x29, 0x80])
        branch(0xF0, "b_not_r")
        nmi.extend([0xA9, 0x01, 0x85, 0x13])
        jmp("done")
        mark("b_not_r")
        nmi.extend([0xA5, 0x00, 0x29, 0x20])
        branch(0xF0, "b_not_d")
        nmi.extend([0xA9, 0x02, 0x85, 0x13])
        jmp("done")
        mark("b_not_d")
        nmi.extend([0xA5, 0x00, 0x29, 0x40])
        branch(0xF0, "b_not_l")
        nmi.extend([0xA9, 0x03, 0x85, 0x13])
        jmp("done")
        mark("b_not_l")
        nmi.extend([0xA9, 0x01, 0x85, 0x12])
        jmp("done")

    mark("done")
    nmi.extend([0xA9, 0x00, 0x85, 0x00, 0x68, 0xA8, 0x68, 0x40])

    for fx in fixups:
        if fx[0] == "abs":
            _, pos, target = fx
            addr = 0xC100 + labels[target]
            nmi[pos] = addr & 0xFF
            nmi[pos + 1] = addr >> 8
        else:
            pos, target = fx
            rel = labels[target] - (pos + 1)
            assert -128 <= rel <= 127, f"branch out of range to {target}: {rel}"
            nmi[pos] = rel & 0xFF

    rom, _ = make_nrom_rom(reset, bytes(nmi))
    return rom


def build_skip_unofficial_game():
    """Depth-2 game where cur[0] (R) runs unofficial $80 on its losing edge,
    while cur[1] (D) wins cleanly on R.

    Blind search records $80 -> conditional clock.
    Hinted search (--hint D,R) skips cur[0] -> reports CPU clock checked.
    """
    init = bytes([0xA9, 0x00, 0x85, 0x10, 0x85, 0x11, 0x85, 0x12, 0x85, 0x00])
    reset = reset_stub(init, enable_nmi=True)

    nmi = bytearray()
    labels = {}
    fixups = []

    def mark(name):
        labels[name] = len(nmi)

    def branch(op, target):
        nmi.append(op)
        fixups.append((len(nmi), target))
        nmi.append(0)

    def jmp(target):
        nmi.append(0x4C)
        fixups.append(("abs", len(nmi), target))
        nmi.extend([0, 0])

    nmi.extend([0x48, 0x98, 0x48])
    nmi.extend(pad_read_loop(0))
    nmi.extend([0xA5, 0x10])
    branch(0xF0, "d1")
    nmi.extend([0xC9, 0x01])
    branch(0xF0, "d2")
    jmp("done")

    mark("d1")
    nmi.extend([0xE6, 0x10])
    nmi.extend([0xA5, 0x00, 0x29, 0x80])
    branch(0xF0, "d1_b")
    nmi.extend([0xA9, 0x01, 0x85, 0x11])
    jmp("done")
    mark("d1_b")
    nmi.extend([0xA9, 0x02, 0x85, 0x11])
    jmp("done")

    mark("d2")
    nmi.extend([0xE6, 0x10])
    nmi.extend([0xA5, 0x11, 0xC9, 0x01])
    branch(0xF0, "d2_unofficial")
    nmi.extend([0xA9, 0x01, 0x85, 0x12])
    jmp("done")
    mark("d2_unofficial")
    nmi.extend([0x80, 0x00])  # unofficial 2-byte NOP
    jmp("done")

    mark("done")
    nmi.extend([0xA9, 0x00, 0x85, 0x00, 0x68, 0xA8, 0x68, 0x40])

    for fx in fixups:
        if fx[0] == "abs":
            _, pos, target = fx
            addr = 0xC100 + labels[target]
            nmi[pos] = addr & 0xFF
            nmi[pos + 1] = addr >> 8
        else:
            pos, target = fx
            rel = labels[target] - (pos + 1)
            nmi[pos] = rel & 0xFF

    rom, _ = make_nrom_rom(reset, bytes(nmi))
    return rom


def build_trainer_rom():
    """Copies trainer bytes at $7000 and $71FF into $10 and $11, then
    overwrites $7000 with $AA so a failed power-on restore is visible."""
    trainer = bytearray(512)
    trainer[0] = 0x5A
    trainer[511] = 0xC3
    init = bytes([
        0xAD, 0x00, 0x70, 0x85, 0x10,  # $10 = [$7000] (expect 5A)
        0xAD, 0xFF, 0x71, 0x85, 0x11,  # $11 = [$71FF] (expect C3)
        0xA9, 0xAA, 0x8D, 0x00, 0x70,  # clobber $7000 = $AA
    ])
    reset = reset_stub(init, enable_nmi=False)
    prg = bytearray([0xEA] * 16384)
    prg[0:len(reset)] = reset
    prg[0x3FFA:0x3FFC] = (0xC000).to_bytes(2, "little")
    prg[0x3FFC:0x3FFE] = (0xC000).to_bytes(2, "little")
    prg[0x3FFE:0x4000] = (0xC000).to_bytes(2, "little")
    return prg, bytes(trainer)


def build_mmc3_rom(submapper=0, timing=0, use_nes2=False):
    """Mapper 4 test ROM that enables MMC6 lower RAM ($7000) and stores $7000 -> $10."""
    prg = bytearray(32768)
    code = bytes.fromhex(
        "78 a920 8d0080 a930 8d01a0 a95a 8d0070 ad0070 8510 4c15e0"
    )
    prg[-8192:-8192 + len(code)] = code
    prg[-6:] = bytes.fromhex("00e0 00e0 00e0")
    if use_nes2:
        return nes2(prg, mapper=4, submapper=submapper, prg_ram_shift=5, timing=timing)
    return harness.ines(prg, mapper=4)


def build_uninit_ram_rom():
    """Copies uninitialized $0000 and $0004 to $10 and $11 immediately after reset."""
    code = bytes([
        0x78, 0xD8,
        0xA5, 0x00, 0x85, 0x10,
        0xA5, 0x04, 0x85, 0x11,
        0x4C, 0x0A, 0xC0,
    ])
    rom, _ = make_nrom_rom(code)
    return rom


def layers_of(stdout):
    return [line for line in stdout.splitlines() if line.startswith(b"depth ")]


class SearchAttackTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.d = Path(cls.tmp.name)
        cls.grid = cls.d / "grid.nes"
        cls.grid.write_bytes(build_grid_game())
        cls.clear = cls.d / "clear.nes"
        cls.clear.write_bytes(build_clear_ram_counter())
        cls.cap_bypass = cls.d / "cap_bypass.nes"
        cls.cap_bypass.write_bytes(build_cap_game("hint_bypasses_cap"))
        cls.cap_trigger = cls.d / "cap_trigger.nes"
        cls.cap_trigger.write_bytes(build_cap_game("hint_triggers_cap"))
        cls.skip_unofficial = cls.d / "skip_unofficial.nes"
        cls.skip_unofficial.write_bytes(build_skip_unofficial_game())
        cls.uninit = cls.d / "uninit.nes"
        cls.uninit.write_bytes(build_uninit_ram_rom())
        cls.start3 = cls.d / "start3.rnm"
        write_rnm(cls.start3, frames=["f . ........ -"] * 3)
        cls.start2 = cls.d / "start2.rnm"
        write_rnm(cls.start2, frames=["f . ........ -"] * 2)
        cls.start0 = cls.d / "start0.rnm"
        write_rnm(cls.start0, frames=[])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def search(self, *args):
        return harness.ratnes("search", *args)

    # ------------------------------------------------------------------
    # 1. --hint edge cases and malformed hints
    # ------------------------------------------------------------------

    # FINDING S1: At a tight --max-states cap on the final layer, --hint skips
    # earlier siblings cur[0..i] and can turn StateLimit(2) (exit 2) into
    # Found(D,R) (exit 0). The Found result itself is sound (layers < 2 are
    # complete), but the cap refusal depends on the hint.
    @unittest.expectedFailure
    def test_hint_bypasses_max_states_cap_at_final_layer(self):
        # Blind search hits StateLimit(2) while expanding cur[0] (R);
        # --hint D,R skips cur[0] and returns Found(D,R) at the SAME limit.
        base = [
            self.cap_bypass, "--start-movie", self.start3,
            "--buttons", "R,D,L",
            "--goal", "eq:0012:01", "--avoid", "eq:0014:01",
            "--max-depth", 2, "--max-states", 2,
        ]
        blind = self.search(*base)
        hinted = self.search(*base, "--hint", "D,R")
        self.assertEqual(blind.returncode, 2, blind.stdout + blind.stderr)
        self.assertIn(b"stopped at depth 2: layer exceeds 2 states", blind.stdout)
        # Promise: budgets with and without a hint give the same refusal at the same limit.
        self.assertEqual(hinted.returncode, blind.returncode, hinted.stdout + hinted.stderr)

    # FINDING S2: Conversely, --hint can turn Found(R,R) (exit 0) into
    # StateLimit(2) (exit 2) at the exact same --max-states limit: preferred()
    # confirms (cur[1], U) wins, then expand() pushes earlier live columns R,D,L
    # and trips the cap before reaching U.
    @unittest.expectedFailure
    def test_hint_triggers_max_states_cap_when_blind_wins(self):
        # Blind search finds R,R on cur[0] immediately;
        # --hint D,U jumps to cur[1] (D), expands R,D,L before U, and hits StateLimit(2).
        base = [
            self.cap_trigger, "--start-movie", self.start3,
            "--buttons", "R,D,L,U",
            "--goal", "eq:0012:01", "--avoid", "eq:0014:01",
            "--max-depth", 2, "--max-states", 2,
        ]
        blind = self.search(*base)
        hinted = self.search(*base, "--hint", "D,U")
        self.assertEqual(blind.returncode, 0, blind.stdout + blind.stderr)
        self.assertIn(b"found depth 2 moves R,R", blind.stdout)
        # Promise: budgets with and without a hint give the same refusal at the same limit.
        self.assertEqual(hinted.returncode, blind.returncode, hinted.stdout + hinted.stderr)

    def test_hint_cannot_bypass_max_states_cap_at_earlier_layer(self):
        # A cap on an earlier depth (< hint length) is always enforced.
        p = self.search(
            self.grid, "--start-movie", self.start3,
            "--buttons", "-,R,D,U",
            "--goal", "eq:0010:03", "--max-depth", 2, "--max-states", 1,
            "--hint", "R,R",
        )
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn(b"stopped at depth 1: layer exceeds 1 states", p.stdout)
        self.assertNotIn(b"found depth", p.stdout)

    def test_hint_cap_bypass_movie_still_replays(self):
        # Even when S1 bypasses --max-states at depth 2, the returned movie is valid.
        out = self.d / "s1_replay.rnm"
        p = self.search(
            self.cap_bypass, "--start-movie", self.start3,
            "--buttons", "R,D,L",
            "--goal", "eq:0012:01", "--avoid", "eq:0014:01",
            "--max-depth", 2, "--max-states", 2,
            "--hint", "D,R", "--write-movie", out,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn(b"found depth 2 moves D,R", p.stdout)
        rep = harness.ratnes("run", self.cap_bypass, "--movie", out, "--peek", "0012,0014")
        self.assertEqual(rep.returncode, 0, rep.stderr)
        self.assertIn(b"peek 0012=01", rep.stdout)
        self.assertIn(b"peek 0014=00", rep.stdout)

    def test_hint_skips_unofficial_opcode_on_earlier_sibling_at_final_layer(self):
        # Soundness check: cur[0] runs $80 on its losing depth-2 edge; cur[1] wins cleanly.
        # Skipping cur[0] means the checker never executes $80, so the flag differs,
        # which is sound because layers < 2 are still complete and the winner is clean.
        base = [
            self.skip_unofficial, "--start-movie", self.start3,
            "--buttons", "R,D", "--goal", "eq:0012:01", "--max-depth", 2,
        ]
        blind = self.search(*base)
        hinted = self.search(*base, "--hint", "D,R")
        self.assertEqual(blind.returncode, 0, blind.stdout + blind.stderr)
        self.assertEqual(hinted.returncode, 0, hinted.stdout + hinted.stderr)
        self.assertIn(b"CPU clock agreement remains conditional for the edges.", blind.stdout)
        self.assertIn(b"CPU clock checked on the prefix and every replayed edge.", hinted.stdout)
        self.assertIn(b"found depth 2 moves D,R", blind.stdout)
        self.assertIn(b"found depth 2 moves D,R", hinted.stdout)

    def test_hint_bad_routes_match_blind(self):
        base = [
            self.grid, "--start-movie", self.start3,
            "--buttons", "-,R,L,D,U",
            "--goal", "eq:0010:03", "--goal", "eq:0011:00",
            "--avoid", "eq:0012:01", "--max-depth", 5,
        ]
        blind = self.search(*base)
        self.assertEqual(blind.returncode, 0, blind.stdout + blind.stderr)
        self.assertIn(b"found depth 4 moves D,R,R,U", blind.stdout)

        for hint in (
            "R",              # too short
            "R,R",            # avoided mid-way (trap)
            "R,R,R,R,R,R",    # longer than --max-depth
            "D,R,R,U,R",      # too long (after win)
            "D,R,R,D",        # wrong last step
            "-,-,-,-",        # wrong route same length
            "D,L,L,U",        # wall-clamped wrong route
        ):
            with self.subTest(hint=hint):
                p = self.search(*base, "--hint", hint)
                self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertEqual(p.stdout, blind.stdout)

    def test_hint_with_duplicate_buttons_and_aliases(self):
        out_blind = self.d / "dup_blind.rnm"
        out_hint = self.d / "dup_hint.rnm"
        base = [
            self.grid, "--start-movie", self.start3,
            "--buttons", "R,RR,R,D,U",
            "--goal", "eq:0010:03", "--goal", "eq:0011:00",
            "--avoid", "eq:0012:01", "--max-depth", 4,
        ]
        blind = self.search(*base, "--write-movie", out_blind)
        hinted = self.search(*base, "--hint", "D,RR,R,U", "--write-movie", out_hint)
        self.assertEqual(blind.returncode, 0, blind.stdout + blind.stderr)
        self.assertEqual(hinted.returncode, 0, hinted.stdout + hinted.stderr)
        self.assertIn(b"found depth 4 moves D,R,R,U", blind.stdout)
        self.assertIn(b"found depth 4 moves D,R,R,U", hinted.stdout)
        self.assertEqual(out_blind.read_bytes(), out_hint.read_bytes())

    def test_hint_with_max_depth_zero_and_root_outcomes(self):
        # Root live, max-depth 0, hint length 1 -> still none within depth 0.
        base = [
            self.grid, "--start-movie", self.start3,
            "--buttons", "-,R", "--max-depth", 0,
        ]
        live_b = self.search(*base, "--goal", "eq:0010:03")
        live_h = self.search(*base, "--goal", "eq:0010:03", "--hint", "R")
        self.assertEqual(live_b.returncode, 1)
        self.assertEqual(live_h.stdout, live_b.stdout)

        # Root wins at depth 0 even with a hint.
        win_b = self.search(*base, "--goal", "eq:0010:01")
        win_h = self.search(*base, "--goal", "eq:0010:01", "--hint", "R")
        self.assertEqual(win_b.returncode, 0)
        self.assertEqual(win_h.stdout, win_b.stdout)

        # Root avoided wins over goal even with a hint.
        av_b = self.search(*base, "--goal", "eq:0010:01", "--avoid", "eq:0010:01")
        av_h = self.search(*base, "--goal", "eq:0010:01", "--avoid", "eq:0010:01", "--hint", "R")
        self.assertEqual(av_b.returncode, 1)
        self.assertIn(b"Root avoided", av_h.stdout)
        self.assertEqual(av_h.stdout, av_b.stdout)

    def test_hint_longer_than_max_depth_matches_blind(self):
        base = [
            self.grid, "--start-movie", self.start3,
            "--buttons", "-,R,D,U", "--goal", "eq:0010:03", "--max-depth", 1,
        ]
        b = self.search(*base)
        h = self.search(*base, "--hint", "R,R,R,R")
        self.assertEqual(b.returncode, 1)
        self.assertEqual(h.returncode, 1)
        self.assertEqual(h.stdout, b.stdout)

    # FINDING S3: Malformed or repeated --hint is refused with exit 1, but
    # stderr prints only the generic "ratnes: invalid search arguments" without
    # naming --hint or explaining what was wrong.
    @unittest.expectedFailure
    def test_malformed_hint_gives_clear_error_naming_hint(self):
        base = [
            self.grid, "--start-movie", self.start3,
            "--buttons", "-,R", "--goal", "eq:0010:03", "--max-depth", 3,
        ]
        for flags in (
            ("--hint", "R", "--hint", "R"),   # repeated --hint
            ("--hint", ""),                    # empty hint
            ("--hint", "R,"),                  # trailing comma
            ("--hint", ",R"),                  # leading comma
            ("--hint", "X"),                   # invalid button
            ("--hint", " R"),                  # whitespace
            ("--hint", "--"),                  # double dash
        ):
            with self.subTest(flags=flags):
                p = self.search(*base, *flags)
                self.assertNotEqual(p.returncode, 0)
                self.assertIn(b"--hint", p.stderr, f"stderr did not name --hint: {p.stderr!r}")

    def test_hint_rejected_with_missing_value_and_wrong_modes(self):
        base = [
            self.grid, "--start-movie", self.start3,
            "--buttons", "-,R", "--goal", "eq:0010:03", "--max-depth", 3,
        ]
        for flags in (
            ("--hint",),
            ("--hint", "D"),
            ("--hint", "RB"),
            ("--hint", "R", "--hold", 2),
            ("--hint", "R", "--beam", 1, "--score", "0010"),
        ):
            with self.subTest(flags=flags):
                p = self.search(*base, *flags)
                self.assertNotEqual(p.returncode, 0)
                self.assertNotIn(b"found depth", p.stdout)
                self.assertNotIn(b"none within", p.stdout)

    def test_hint_with_different_tied_win_and_replay(self):
        # At depth 2 with max-states large enough, blind finds R,R (cur[0])
        # while --hint D,U finds D,U (cur[1]). Both are shortest and replay cleanly.
        out_b = self.d / "tie_b.rnm"
        out_h = self.d / "tie_h.rnm"
        base = [
            self.cap_trigger, "--start-movie", self.start3,
            "--buttons", "R,D,L,U",
            "--goal", "eq:0012:01", "--avoid", "eq:0014:01",
            "--max-depth", 2,
        ]
        b = self.search(*base, "--write-movie", out_b)
        h = self.search(*base, "--hint", "D,U", "--write-movie", out_h)
        self.assertEqual(b.returncode, 0, b.stdout + b.stderr)
        self.assertEqual(h.returncode, 0, h.stdout + h.stderr)
        self.assertIn(b"found depth 2 moves R,R", b.stdout)
        self.assertIn(b"found depth 2 moves D,U", h.stdout)
        for mv in (out_b, out_h):
            rep = harness.ratnes("run", self.cap_trigger, "--movie", mv, "--peek", "0012,0014")
            self.assertEqual(rep.returncode, 0, rep.stderr)
            self.assertIn(b"peek 0012=01", rep.stdout)
            self.assertIn(b"peek 0014=00", rep.stdout)

    def test_hint_on_avoided_goal_boundary(self):
        # Reaching (3,0) via R,R when (3,0) itself is avoided must still return none.
        base = [
            self.grid, "--start-movie", self.start3,
            "--buttons", "-,R,D,U",
            "--goal", "eq:0010:03", "--goal", "eq:0011:00",
            "--avoid", "eq:0010:03", "--max-depth", 2,
        ]
        b = self.search(*base)
        h = self.search(*base, "--hint", "R,R")
        self.assertEqual(b.returncode, 1)
        self.assertEqual(h.returncode, 1)
        self.assertEqual(h.stdout, b.stdout)

    # ------------------------------------------------------------------
    # 2. Repeated CLI flags
    # ------------------------------------------------------------------

    # FINDING S4: Unlike --hint, repeated single-value flags (--max-depth,
    # --max-states, --region, --start-frames, --board-revision) silently
    # overwrite the earlier value (last-wins) instead of being refused.
    @unittest.expectedFailure
    def test_repeated_single_value_flags_refused(self):
        base = [
            self.grid, "--start-movie", self.start3,
            "--buttons", "-,R", "--goal", "eq:0010:03", "--max-depth", 3,
        ]
        for extra in (
            ("--max-depth", 1),
            ("--max-states", 1, "--max-states", 100),
            ("--region", "pal", "--region", "ntsc"),
            ("--start-frames", 1, "--start-frames", 3),
            ("--board-revision", "mmc6", "--board-revision", "sharp-b"),
        ):
            with self.subTest(extra=extra):
                p = self.search(*base, *extra)
                self.assertIn(
                    b"invalid", p.stderr,
                    f"repeated flag accepted silently: {extra}\n"
                    f"rc={p.returncode} stdout={p.stdout!r} stderr={p.stderr!r}",
                )

    # ------------------------------------------------------------------
    # 3. Dual boot paths (exact::image::guided vs prefix::inspect)
    # ------------------------------------------------------------------

    def _compare_boot_paths(self, rom, movie, extra_args, expect_rc=0, label="",
                            force_host=None, replay_args=()):
        """Run on image path and forced host-boot path, asserting identical verdict."""
        if force_host is None:
            force_host = ("--board-revision", "sharp-b")
        out_img = self.d / f"img_{label}.rnm"
        out_host = self.d / f"host_{label}.rnm"
        wm_img = ("--write-movie", out_img) if expect_rc == 0 else ()
        wm_host = ("--write-movie", out_host) if expect_rc == 0 else ()
        p_img = self.search(rom, "--start-movie", movie, *extra_args, *wm_img)
        p_host = self.search(rom, "--start-movie", movie, *extra_args, *force_host, *wm_host)
        self.assertEqual(p_img.returncode, expect_rc, p_img.stdout + p_img.stderr)
        self.assertEqual(p_host.returncode, expect_rc, p_host.stdout + p_host.stderr)
        self.assertIn(b"Boot checked from image bytes", p_img.stdout)
        self.assertIn(b"The host supplies the boot state", p_host.stdout)
        self.assertEqual(layers_of(p_img.stdout), layers_of(p_host.stdout))
        verdict_img = [l for l in p_img.stdout.splitlines() if l.startswith((b"found ", b"none ", b"stopped "))]
        verdict_host = [l for l in p_host.stdout.splitlines() if l.startswith((b"found ", b"none ", b"stopped "))]
        self.assertEqual(verdict_img, verdict_host)
        if expect_rc == 0:
            self.assertEqual(out_img.read_bytes(), out_host.read_bytes())
            replay = harness.ratnes("run", rom, *replay_args, "--movie", out_img, "--peek", "0010,0011,0012")
            self.assertEqual(replay.returncode, 0, replay.stderr)
        return p_img, p_host

    def test_dual_boot_paths_agree_across_prefixes(self):
        # Plain prefix, power command, reset command, neutral padding past EOF,
        # non-default alignment, PAL, Dendy.
        cases = [
            ("plain", "ntsc", 0, ["f . ........ -"] * 3, 3, "R,R"),
            ("power", "ntsc", 0, ["f . ........ -", "f p ........ -", "f . ........ -"] * 2, 6, None),
            ("reset", "ntsc", 0, ["f . ........ -", "f r ........ -", "f . ........ -", "f . ........ -"], 4, None),
            ("pad_eof", "ntsc", 0, ["f . ........ -"], 3, None),
            ("align1", "ntsc", 1, ["f . ........ -"] * 3, 3, None),
            ("pal", "pal", 0, ["f . ........ -"] * 3, 3, None),
            ("dendy", "dendy", 0, ["f . ........ -"] * 3, 3, None),
        ]
        for label, region, align, frames, count, hint in cases:
            with self.subTest(label=label):
                mv = self.d / f"dual_{label}.rnm"
                write_rnm(mv, frames=frames, region=region, alignment=align)
                args = [
                    "--start-frames", count,
                    "--buttons", "-,R,D,U",
                    "--goal", "eq:0010:03",
                    "--max-depth", 3,
                ]
                if hint:
                    args += ["--hint", hint]
                game = self.grid
                if label == "reset":
                    game = self.d / "grid_reset.nes"
                    game.write_bytes(build_grid_game(survives_reset=True))
                self._compare_boot_paths(game, mv, args, expect_rc=0, label=label)

    def test_dual_boot_paths_agree_via_trailing_cycle_event(self):
        # Adding a harmless cycle event well past the prefix forces host boot without --board-revision.
        mv_img = self.d / "ev_none.rnm"
        mv_host = self.d / "ev_far.rnm"
        write_rnm(mv_img, frames=["f . ........ -"] * 3)
        write_rnm(mv_host, frames=["f . ........ -"] * 3, events=["e 999999999 . ........ ........"])
        args = ["--start-frames", 3, "--buttons", "-,R,D,U", "--goal", "eq:0010:03", "--max-depth", 3]
        p_img = self.search(self.grid, "--start-movie", mv_img, *args)
        p_host = self.search(self.grid, "--start-movie", mv_host, *args)
        self.assertEqual(p_img.returncode, 0, p_img.stdout + p_img.stderr)
        self.assertEqual(p_host.returncode, 0, p_host.stdout + p_host.stderr)
        self.assertIn(b"Boot checked from image bytes", p_img.stdout)
        self.assertIn(b"The host supplies the boot state", p_host.stdout)
        self.assertEqual(layers_of(p_img.stdout), layers_of(p_host.stdout))
        self.assertIn(b"found depth 2 moves R,R", p_img.stdout)
        self.assertIn(b"found depth 2 moves R,R", p_host.stdout)

    def test_dual_boot_paths_agree_when_ram_cleared_at_reset(self):
        # Same search with fill:00 (image path) vs fill:01 (host boot path).
        mv0 = self.d / "clr0.rnm"
        mv1 = self.d / "clr1.rnm"
        write_rnm(mv0, frames=["f . ........ -"] * 3, ram="fill:00")
        write_rnm(mv1, frames=["f . ........ -"] * 3, ram="fill:01")
        args = ["--buttons", "-,R,D", "--goal", "eq:0010:02", "--max-depth", 3]
        p0 = self.search(self.clear, "--start-movie", mv0, *args)
        p1 = self.search(self.clear, "--start-movie", mv1, *args)
        self.assertEqual(p0.returncode, 0, p0.stdout + p0.stderr)
        self.assertEqual(p1.returncode, 0, p1.stdout + p1.stderr)
        self.assertIn(b"Boot checked from image bytes", p0.stdout)
        self.assertIn(b"The host supplies the boot state", p1.stdout)
        self.assertEqual(layers_of(p0.stdout), layers_of(p1.stdout))
        self.assertIn(b"found depth 2 moves R,R", p0.stdout)
        self.assertIn(b"found depth 2 moves R,R", p1.stdout)

    def test_dual_boot_paths_agree_on_nes2_mmc3_submappers(self):
        for sub, expect_rc in ((0, 1), (1, 0), (4, 1)):
            with self.subTest(submapper=sub):
                rom = self.d / f"mmc3_sub{sub}.nes"
                rom.write_bytes(build_mmc3_rom(submapper=sub, use_nes2=True))
                mv = self.d / f"mmc3_pow{sub}.rnm"
                write_rnm(mv, frames=["f . ........ -", "f p ........ -", "f . ........ -"])
                args = ["--buttons", "-", "--goal", "eq:0010:5A", "--max-depth", 0]
                self._compare_boot_paths(
                    rom, mv, args, expect_rc=expect_rc, label=f"mmc3_{sub}",
                    force_host=("--board-revision", "alt"),
                    replay_args=("--board-revision", "alt"),
                )

    def test_start_frames_zero_with_cycle_event_at_zero(self):
        # Movie with `e 0` and explicit `--start-frames 0`:
        # replayable() returns true when !whole && count == 0, and `0 < 0` is false.
        mv = self.d / "ev0.rnm"
        write_rnm(
            mv,
            frames=["f . ........ ........"],
            events=["e 0 . R....... ........"],
            extras=[("custom", "1")],
            savestate="abc",
            fourscore=True,
            microphone=True,
            fds=True,
        )
        out = self.d / "ev0_out.rnm"
        p = self.search(
            self.grid, "--start-movie", mv, "--start-frames", 0,
            "--buttons", "-", "--goal", "eq:0010:00", "--max-depth", 0,
            "--write-movie", out,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        # Because start_movie.events is non-empty, it takes the host-boot path.
        self.assertIn(b"The host supplies the boot state", p.stdout)
        text = out.read_text(encoding="utf-8")
        for forbidden in ("savestate", "extra custom", "fourscore", "microphone", "fds", "e 0"):
            self.assertNotIn(forbidden, text)
        replay = harness.ratnes("run", self.grid, "--movie", out, "--frames", 0)
        self.assertEqual(replay.returncode, 0, replay.stderr)

    def test_empty_movie_with_event_at_cycle_zero_default_vs_explicit_zero(self):
        mv = self.d / "ev_only.rnm"
        write_rnm(mv, frames=[], events=["e 0 . R....... ........"])
        whole = self.search(
            self.grid, "--start-movie", mv,
            "--buttons", "-", "--goal", "eq:0010:00", "--max-depth", 0,
        )
        self.assertEqual(whole.returncode, 3, whole.stdout + whole.stderr)
        self.assertIn(b"no verdict", whole.stderr)
        zero = self.search(
            self.grid, "--start-movie", mv, "--start-frames", 0,
            "--buttons", "-", "--goal", "eq:0010:00", "--max-depth", 0,
        )
        self.assertEqual(zero.returncode, 0, zero.stdout + zero.stderr)
        self.assertIn(b"The host supplies the boot state", zero.stdout)

    def test_power_on_non_default_chip_params_agree_across_boot_paths(self):
        mv = self.d / "chip_params.rnm"
        write_rnm(
            mv,
            frames=["f . ........ -"] * 3,
            ane_magic=0x00,
            lxa_magic=0xEE,
            unexpected_dmc_reload=False,
        )
        args = ["--buttons", "-,R,D,U", "--goal", "eq:0010:03", "--max-depth", 3]
        self._compare_boot_paths(self.grid, mv, args, expect_rc=0, label="chip_params")

    # ------------------------------------------------------------------
    # 4. iNES / NES 2.0 edge cases on the image path
    # ------------------------------------------------------------------

    def test_trainer_both_boot_paths_and_power_restore(self):
        prg, trainer = build_trainer_rom()
        for fmt, data in (
            ("ines1", make_ines1_with_trainer(prg, trainer)),
            ("nes2", nes2(prg, mapper=0, trainer=trainer, prg_ram_shift=7)),
        ):
            with self.subTest(fmt=fmt):
                rom = self.d / f"trainer_{fmt}.nes"
                rom.write_bytes(data)
                mv = self.d / f"trainer_{fmt}.rnm"
                write_rnm(mv, frames=["f . ........ -", "f p ........ -", "f . ........ -", "f . ........ -", "f . ........ -"])
                args = [
                    "--buttons", "-",
                    "--goal", "eq:0010:5A", "--goal", "eq:0011:C3",
                    "--max-depth", 0,
                ]
                self._compare_boot_paths(rom, mv, args, expect_rc=0, label=f"trainer_{fmt}")

    def test_nes2_regions_and_conflict_rules(self):
        reset = reset_stub(bytes([0xA9, 0x01, 0x85, 0x10]))
        prg = bytearray([0xEA] * 16384)
        prg[0:len(reset)] = reset
        prg[0x3FFA:0x3FFC] = (0xC000).to_bytes(2, "little")
        prg[0x3FFC:0x3FFE] = (0xC000).to_bytes(2, "little")
        prg[0x3FFE:0x4000] = (0xC000).to_bytes(2, "little")

        for timing, mv_reg, expect_rc, label in (
            (0, "ntsc", 0, "ntsc_ok"),
            (0, "pal", 1, "ntsc_conflict"),
            (1, "pal", 0, "pal_ok"),
            (1, "ntsc", 1, "pal_conflict"),
            (2, "ntsc", 0, "multi_ntsc"),
            (2, "pal", 0, "multi_pal"),
            (2, "dendy", 0, "multi_dendy"),
            (3, "dendy", 0, "dendy_ok"),
            (3, "ntsc", 1, "dendy_conflict"),
        ):
            with self.subTest(label=label):
                rom = self.d / f"nes2_{label}.nes"
                rom.write_bytes(nes2(prg, mapper=0, timing=timing))
                mv = self.d / f"nes2_{label}.rnm"
                write_rnm(mv, frames=["f . ........ -"] * 4, region=mv_reg)
                p = self.search(
                    rom, "--start-movie", mv,
                    "--buttons", "-", "--goal", "eq:0010:01", "--max-depth", 0,
                )
                self.assertEqual(p.returncode, expect_rc, p.stdout + p.stderr)
                if expect_rc == 0:
                    self.assertIn(b"Boot checked from image bytes", p.stdout)
                else:
                    self.assertIn(b"does not match ROM header region", p.stderr)

        # Clean iNES 1.0 byte 9 = 0 (NTSC) vs PAL movie: note declared_rom_region
        # treats clean iNES 1.0 NTSC as untagged, so PAL movie silently overrides.
        rom_ines_ntsc = self.d / "ines_ntsc.nes"
        rom_ines_ntsc.write_bytes(harness.ines(prg, mapper=0))
        mv_pal = self.d / "mv_pal.rnm"
        write_rnm(mv_pal, frames=["f . ........ -"] * 3, region="pal")
        p = self.search(
            rom_ines_ntsc, "--start-movie", mv_pal,
            "--buttons", "-", "--goal", "eq:0010:01", "--max-depth", 0,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn(b"Boot checked from image bytes", p.stdout)

    def test_power_command_restores_overridden_region_on_image_path(self):
        # ROM header says NTSC (NES 2.0 timing=0); CLI forces --region pal.
        # On `f p` (power cycle), the image path must restore PAL, not NTSC.
        mv = self.d / "pow_pal.rnm"
        write_rnm(mv, frames=["f . ........ -", "f p ........ -", "f . ........ -", "f . ........ -", "f . ........ -"], region="ntsc")
        raw = bytearray(self.grid.read_bytes())
        raw[7] |= 0x08  # NES 2.0 marker
        raw[12] = 0x00  # explicit NTSC
        rom = self.d / "pow_pal.nes"
        rom.write_bytes(bytes(raw))
        out_mv = self.d / "pow_pal_out.rnm"
        args = [
            "--region", "pal", "--buttons", "-,R,D,U",
            "--goal", "eq:0010:03", "--max-depth", 3,
        ]
        p_img, _ = self._compare_boot_paths(
            rom, mv, args, expect_rc=0, label="pow_pal", replay_args=("--region", "pal"),
        )
        self.assertIn(b"found depth 2 moves R,R", p_img.stdout)
        # Re-run saving movie and confirm written movie carries region pal.
        p = self.search(rom, "--start-movie", mv, *args, "--write-movie", out_mv)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn("region pal\n", out_mv.read_text(encoding="utf-8"))
        # Without --region pal, replay must refuse the mismatch against NES 2.0 NTSC.
        bad = harness.ratnes("run", rom, "--movie", out_mv, "--peek", "0010")
        self.assertNotEqual(bad.returncode, 0)
        good = harness.ratnes("run", rom, "--region", "pal", "--movie", out_mv, "--peek", "0010")
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertIn(b"peek 0010=03", good.stdout)

    def test_ines_trailing_bytes_and_dirty_header_on_image_path(self):
        base = self.grid.read_bytes()
        # Trailing garbage after CHR: cart::parse accepts it; both paths must match.
        trailing = self.d / "trailing.nes"
        trailing.write_bytes(base + b"TRAILING_GARBAGE" * 4)
        args = ["--buttons", "-,R,D,U", "--goal", "eq:0010:03", "--max-depth", 3]
        self._compare_boot_paths(trailing, self.start3, args, expect_rc=0, label="trailing")

        # Archaic/dirty iNES 1.0 header ("DiskDude!" in bytes 7..16).
        dirty = bytearray(base)
        dirty[7:16] = b"DiskDude!"
        dirty_rom = self.d / "dirty.nes"
        dirty_rom.write_bytes(bytes(dirty))
        self._compare_boot_paths(dirty_rom, self.start3, args, expect_rc=0, label="dirty")

    def test_ines_invalid_images_refused(self):
        base = self.grid.read_bytes()
        zero_prg = bytearray(base[:16])
        zero_prg[4] = 0
        nes2_bad_ram = bytearray(nes2(base[16:], mapper=0))
        nes2_bad_ram[10] = 0x0F  # reserved PRG RAM shift 15
        bad_mapper = bytearray(base)
        bad_mapper[6] = (bad_mapper[6] & 0x0F) | (98 & 0x0F) << 4
        bad_mapper[7] = (bad_mapper[7] & 0x0F) | (98 & 0xF0)
        trunc_chr = bytearray(base[:16])
        trunc_chr[5] = 1  # claims 8 KiB CHR ROM, but none present
        trunc_chr_bytes = bytes(trunc_chr) + base[16:] + b"\x00" * 100
        trunc_exp = nes2(base[16:16 + 16384], mapper=0, prg_exp=(15, 0))  # claims 32 KiB, has 16 KiB

        for label, data in (
            ("short", base[:10]),
            ("bad_magic", b"NOPE" + base[4:]),
            ("truncated_prg", base[:-1]),
            ("truncated_chr", trunc_chr_bytes),
            ("truncated_nes2_exp", trunc_exp),
            ("zero_prg", bytes(zero_prg)),
            ("nes2_bad_ram_shift", bytes(nes2_bad_ram)),
            ("unsupported_mapper", bytes(bad_mapper)),
        ):
            with self.subTest(label=label):
                rom = self.d / f"bad_{label}.nes"
                rom.write_bytes(data)
                p = self.search(
                    rom, "--start-movie", self.start3,
                    "--buttons", "-", "--goal", "eq:0010:00", "--max-depth", 0,
                )
                self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)
                self.assertNotIn(b"found depth", p.stdout)
                self.assertNotIn(b"none within", p.stdout)

    # FINDING S5: exact::from_image delegates to cart::parse, which ignores
    # trailing bytes beyond header + trainer + PRG + CHR rather than refusing a
    # file whose length disagrees with its header (unlike liftcheck's strict
    # wrapper). Not a soundness bug relative to cart::parse, since both search
    # and run drop trailing bytes identically.
    @unittest.expectedFailure
    def test_ines_header_size_mismatch_with_trailing_bytes(self):
        # A ROM with extra trailing bytes (e.g. appended junk or wrong PRG count)
        # is accepted by exact::from_image via cart::parse.
        base = self.grid.read_bytes()
        extra = self.d / "mismatch_size.nes"
        extra.write_bytes(base + b"\x00" * 8192)
        p = self.search(
            extra, "--start-movie", self.start3,
            "--buttons", "-", "--goal", "eq:0010:01", "--max-depth", 0,
        )
        self.assertNotEqual(p.returncode, 0, f"accepted image with trailing 8 KiB:\n{p.stdout}")

    def test_nes2_exponent_prg_and_chr_ram(self):
        # Exponent PRG: 2^14 * 1 = 16384 bytes (exp=14, mult=0), plus 8 KiB CHR RAM.
        base = self.grid.read_bytes()
        prg = base[16:16 + 16384]
        rom = self.d / "nes2_exp.nes"
        rom.write_bytes(nes2(prg, mapper=0, prg_exp=(14, 0), chr_ram_shift=7))
        args = ["--buttons", "-,R,D,U", "--goal", "eq:0010:03", "--max-depth", 3]
        self._compare_boot_paths(rom, self.start3, args, expect_rc=0, label="nes2_exp")

    def test_power_plus_future_event_refused(self):
        mv = self.d / "pow_ev.rnm"
        write_rnm(
            mv,
            frames=["f . ........ -", "f p ........ -", "f . ........ -"],
            events=["e 10000000 . ........ ........"],
        )
        p = self.search(
            self.grid, "--start-movie", mv, "--start-frames", 3,
            "--buttons", "-", "--goal", "eq:0010:01", "--max-depth", 0,
        )
        self.assertEqual(p.returncode, 3, p.stdout + p.stderr)
        self.assertIn(b"no verdict", p.stderr)

    def test_power_at_unplayed_frame_with_future_event_allowed(self):
        # Frame 3 has `p`, but `--start-frames 3` only plays frames 0..2.
        mv = self.d / "pow_later.rnm"
        write_rnm(
            mv,
            frames=["f . ........ -", "f . ........ -", "f . ........ -", "f p ........ -"],
            events=["e 10000000 . ........ ........"],
        )
        p = self.search(
            self.grid, "--start-movie", mv, "--start-frames", 3,
            "--buttons", "-", "--goal", "eq:0010:01", "--max-depth", 0,
        )
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertIn(b"The host supplies the boot state", p.stdout)

    # ------------------------------------------------------------------
    # 5. Additional semantics-search.md checks
    # ------------------------------------------------------------------

    def test_power_on_ram_stripes_and_fill_on_uninit_rom(self):
        mv0 = self.d / "u0.rnm"
        mvff = self.d / "uff.rnm"
        mvst = self.d / "ust.rnm"
        write_rnm(mv0, frames=["f . ........ -"], ram="fill:00")
        write_rnm(mvff, frames=["f . ........ -"], ram="fill:FF")
        write_rnm(mvst, frames=["f . ........ -"], ram="stripes")

        p0 = self.search(self.uninit, "--start-movie", mv0, "--buttons", "-",
                         "--goal", "eq:0010:00", "--goal", "eq:0011:00", "--max-depth", 0)
        pff = self.search(self.uninit, "--start-movie", mvff, "--buttons", "-",
                          "--goal", "eq:0010:FF", "--goal", "eq:0011:FF", "--max-depth", 0)
        pst = self.search(self.uninit, "--start-movie", mvst, "--buttons", "-",
                          "--goal", "eq:0010:00", "--goal", "eq:0011:FF", "--max-depth", 0)
        self.assertEqual(p0.returncode, 0, p0.stdout + p0.stderr)
        self.assertIn(b"Boot checked from image bytes", p0.stdout)
        self.assertEqual(pff.returncode, 0, pff.stdout + pff.stderr)
        self.assertIn(b"The host supplies the boot state", pff.stdout)
        self.assertEqual(pst.returncode, 0, pst.stdout + pst.stderr)
        self.assertIn(b"The host supplies the boot state", pst.stdout)

    def test_condition_address_bounds_and_8_byte_word(self):
        base = [self.grid, "--start-movie", self.start3, "--buttons", "-", "--max-depth", 0]
        # Valid 8-byte word
        ok = self.search(*base, "--goal", "eq:0010+0011+0012+0013+0014+0015+0016+0017:0100000000000000")
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        # Invalid: 9 addresses, addr 0800, bad op, value overflow
        for cond in (
            "eq:0010+0011+0012+0013+0014+0015+0016+0017+0018:0",
            "eq:0800:00",
            "gt:0010:00",
            "eq:0010:10000000000000000",
            "eq::00",
        ):
            with self.subTest(cond=cond):
                p = self.search(*base, "--goal", cond)
                self.assertNotEqual(p.returncode, 0, p.stdout + p.stderr)

    def test_fm2_pal_flag_vs_nes2_ntsc_refused(self):
        raw = bytearray(self.grid.read_bytes())
        raw[7] |= 0x08
        raw[12] = 0x00  # NES 2.0 NTSC
        rom = self.d / "nes2_ntsc_fm2.nes"
        rom.write_bytes(bytes(raw))
        fm2 = self.d / "pal.fm2"
        write_fm2(fm2, frames=["|0|........|||"] * 3, pal_flag=1)
        p = self.search(
            rom, "--start-movie", fm2,
            "--buttons", "-", "--goal", "eq:0010:01", "--max-depth", 0,
        )
        self.assertEqual(p.returncode, 1, p.stdout + p.stderr)
        self.assertIn(b"does not match ROM header region", p.stderr)


# ----------------------------------------------------------------------
# Round 7 helpers: R119 (online exact checker) and R110 (liftcheck --blocks)
# ----------------------------------------------------------------------


def _assemble_nmi(build_body):
    """Tiny symbolic 6502 assembler rooted at $C100 for NMI handlers."""
    nmi = bytearray()
    labels = {}
    fixups = []

    def mark(name):
        labels[name] = len(nmi)

    def branch(op, target):
        nmi.append(op)
        fixups.append(("rel", len(nmi), target))
        nmi.append(0)

    def jmp(target):
        nmi.append(0x4C)
        fixups.append(("abs", len(nmi), target))
        nmi.extend([0, 0])

    build_body(nmi, mark, branch, jmp)

    for kind, pos, target in fixups:
        if kind == "abs":
            addr = 0xC100 + labels[target]
            nmi[pos] = addr & 0xFF
            nmi[pos + 1] = addr >> 8
        else:
            rel = labels[target] - (pos + 1)
            assert -128 <= rel <= 127, f"branch out of range to {target}: {rel}"
            nmi[pos] = rel & 0xFF
    return bytes(nmi)


def build_edge_class_unofficial_game():
    """Layer-1 test ROM exercising unofficial opcode $80 on Cut/Next/Hit edges.

    On first NMI after prefix:
      R ($80): $80 $00; $14 = 1  (Cut when --avoid eq:0014:01)
      D ($20): $80 $00; $11 = 1  (Next)
      L ($40): $80 $00; $12 = 1  (Hit when --goal eq:0012:01)
      U ($10): clean;   $12 = 1  (Hit)
      other  : clean;   $11 = 2  (Next)
    """
    init = bytes([0xA9, 0x00, 0x85, 0x11, 0x85, 0x12, 0x85, 0x14, 0x85, 0x00])
    reset = reset_stub(init, enable_nmi=True)

    def body(nmi, mark, branch, jmp):
        nmi.extend([0x48, 0x98, 0x48])
        nmi.extend(pad_read_loop(0))

        nmi.extend([0xA5, 0x00, 0x29, 0x80])
        branch(0xF0, "not_r")
        nmi.extend([0x80, 0x00, 0xA9, 0x01, 0x85, 0x14])
        jmp("done")

        mark("not_r")
        nmi.extend([0xA5, 0x00, 0x29, 0x20])
        branch(0xF0, "not_d")
        nmi.extend([0x80, 0x00, 0xA9, 0x01, 0x85, 0x11])
        jmp("done")

        mark("not_d")
        nmi.extend([0xA5, 0x00, 0x29, 0x40])
        branch(0xF0, "not_l")
        nmi.extend([0x80, 0x00, 0xA9, 0x01, 0x85, 0x12])
        jmp("done")

        mark("not_l")
        nmi.extend([0xA5, 0x00, 0x29, 0x10])
        branch(0xF0, "other")
        nmi.extend([0xA9, 0x01, 0x85, 0x12])
        jmp("done")

        mark("other")
        nmi.extend([0xA9, 0x02, 0x85, 0x11])

        mark("done")
        nmi.extend([0xA9, 0x00, 0x85, 0x00, 0x68, 0xA8, 0x68, 0x40])

    rom, _ = make_nrom_rom(reset, _assemble_nmi(body))
    return rom


def build_dmc_edge_game(timing=0):
    """Triggers real DMC DMA sample loads mid-edge on move R (not on D or -).

    Uses NES 2.0 header so `timing` (0=NTSC, 1=PAL, 3=Dendy) is explicit.
    RAM: $10 = step count (incremented on R or D), $11 = $4015 & $10 after busy wait.
    """
    init = bytes([
        0xA9, 0x00,
        0x8D, 0x15, 0x40,  # disable all APU channels
        0x85, 0x10, 0x85, 0x11, 0x85, 0x00,
    ])
    reset = reset_stub(init, enable_nmi=True)

    def body(nmi, mark, branch, jmp):
        nmi.extend([0x48, 0x8A, 0x48, 0x98, 0x48])
        nmi.extend(pad_read_loop(0))

        nmi.extend([0xA5, 0x00, 0x29, 0x80])
        branch(0xF0, "not_r")
        nmi.extend([0xE6, 0x10])
        nmi.extend([0xA9, 0x0F, 0x8D, 0x10, 0x40])  # max DMC rate, no loop, no IRQ
        nmi.extend([0xA9, 0x00, 0x8D, 0x12, 0x40])  # sample addr $C000
        nmi.extend([0xA9, 0x01, 0x8D, 0x13, 0x40])  # 17-byte sample
        nmi.extend([0xA9, 0x10, 0x8D, 0x15, 0x40])  # enable DMC -> load DMA mid-edge
        jmp("wait")

        mark("not_r")
        nmi.extend([0xA5, 0x00, 0x29, 0x20])
        branch(0xF0, "wait")
        nmi.extend([0xE6, 0x10])

        mark("wait")
        nmi.extend([0xA2, 0x5A])                     # LDX #90 (~450 cycles)
        mark("spin")
        nmi.extend([0xCA])                           # DEX
        branch(0xD0, "spin")
        nmi.extend([0xAD, 0x15, 0x40, 0x29, 0x10, 0x85, 0x11])  # record DMC active bit
        nmi.extend([0xA9, 0x00, 0x85, 0x00])
        nmi.extend([0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40])

    prg = bytearray([0xEA] * 16384)
    nmi_bytes = _assemble_nmi(body)
    prg[0x0000:len(reset)] = reset
    prg[0x0100:0x0100 + len(nmi_bytes)] = nmi_bytes
    prg[0x3FFA:0x3FFC] = (0xC100).to_bytes(2, "little")
    prg[0x3FFC:0x3FFE] = (0xC000).to_bytes(2, "little")
    prg[0x3FFE:0x4000] = (0xC300).to_bytes(2, "little")
    return nes2(prg, mapper=0, timing=timing)


def _run_online_vs_replay_driver(tmp_dir, edge_rom, dmc_ntsc_rom, dmc_pal_rom, grid_rom):
    """Compile and run an in-process Rattle driver comparing online exact::solve/guided
    against independent exact::audit::review replay."""
    import subprocess
    import sys
    repo_root = str(Path(__file__).resolve().parents[1])
    tests_dir = str(Path(__file__).resolve().parent)
    for p in (repo_root, tests_dir):
        if p not in sys.path:
            sys.path.insert(0, p)
    import test_search as ts

    exe, libs = ts.find_rattle_toolchain()
    if exe is None:
        return None
    src = os.path.join(tmp_dir, "online_cmp.rt")
    out = os.path.join(tmp_dir, "online_cmp")
    Path(src).write_text(r'''#![dialect(Rust)]
#![targets("x86_64-linux")]

use std::process::ExitCode;
use exact::{End, Query, Report, Verdict};
use exact::rules::{CmpOp, Cond};
use exact::check::certify;
use exact::audit::review;
use cart::Region;
use nes::{Input, Nes, Output, PowerOn};

fn boot(path: &str, region: Option<Region>, prefix_frames: usize) -> Nes {
    let mut rom = cart::parse(&std::fs::read(path).unwrap()).unwrap();
    if let Some(r) = region {
        rom.header.region = r;
    }
    let mut n = Nes::power_on(rom, PowerOn::default()).unwrap();
    let mut out = Output::new();
    let mut i = 0;
    while i < prefix_frames {
        n.run_frame(Input::none(), &mut out);
        n.ports.polled = false;
        i += 1;
    }
    n
}

fn verdict_eq(a: &Verdict, b: &Verdict) -> bool {
    match (a, b) {
        (Verdict::Exhausted, Verdict::Exhausted) => true,
        (Verdict::Found(x), Verdict::Found(y)) => x == y,
        (Verdict::StateLimit(x), Verdict::StateLimit(y)) => x == y,
        (Verdict::RestoreFailed(x), Verdict::RestoreFailed(y)) => x == y,
        (Verdict::InvalidEvidence, Verdict::InvalidEvidence) => true,
        _ => false,
    }
}

fn check_pair(label: &str, n: &Nes, q: &Query, hint: &[u8], expect_official: Option<bool>, ok: &mut bool) -> Report {
    let r = exact::guided(n.clone(), q, hint);
    let cand = certify(&n.ram, q, &r.rows, clone_verdict(&r.verdict));
    let full = review(n, q, &r.rows, cand);
    if !verdict_eq(&r.verdict, &full.verdict) {
        eprintln!("FAIL {}: online vs review verdict mismatch", label);
        *ok = false;
    }
    match &r.verdict {
        Verdict::Found(_) | Verdict::Exhausted => {
            if r.official != full.official {
                eprintln!("FAIL {}: official mismatch online={} review={}", label, r.official, full.official);
                *ok = false;
            }
            if let Some(want) = expect_official {
                if r.official != want {
                    eprintln!("FAIL {}: expected official={} got={}", label, want, r.official);
                    *ok = false;
                }
            }
        }
        _ => {}
    }
    r
}

fn clone_verdict(v: &Verdict) -> Verdict {
    match v {
        Verdict::Found(p) => Verdict::Found(p.clone()),
        Verdict::Exhausted => Verdict::Exhausted,
        Verdict::StateLimit(d) => Verdict::StateLimit(*d),
        Verdict::RestoreFailed(d) => Verdict::RestoreFailed(*d),
        Verdict::InvalidEvidence => Verdict::InvalidEvidence,
    }
}

fn must_reject(label: &str, n: &Nes, q: &Query, rows: &[exact::Row], v: Verdict, ok: &mut bool) {
    let cand = certify(&n.ram, q, rows, v);
    match cand {
        Verdict::InvalidEvidence => {
            eprintln!("FAIL {}: forgery should have passed certify to test review", label);
            *ok = false;
            return;
        }
        _ => {}
    }
    let checked = review(n, q, rows, cand);
    match checked.verdict {
        Verdict::InvalidEvidence => {}
        _ => {
            eprintln!("FAIL {}: review failed to reject forgery", label);
            *ok = false;
        }
    }
}

fn main() -> ExitCode {
    let args: Vec<String> = std::env::args().collect();
    let edge = boot(&args[1], None, 3);
    let dmc_ntsc = boot(&args[2], None, 3);
    let dmc_pal = boot(&args[3], Some(Region::Pal), 3);
    let grid = boot(&args[4], None, 3);
    let mut ok = true;

    // 1. Unofficial opcode on Cut, Next, Hit edges (R=$80 Cut, D=$80 Next, L=$80 Hit, U=clean Hit).
    let q_cut = Query {
        moves: vec![0x80, 0x10],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![0x12], value: 1 }],
        avoids: vec![Cond { op: CmpOp::Eq, addrs: vec![0x14], value: 1 }],
        depth: 1, max_states: 10,
    };
    let r_cut = check_pair("unofficial_cut", &edge, &q_cut, &[], Some(false), &mut ok);
    if !matches_found(&r_cut.verdict, &[0x10]) { return ExitCode::from(1); }

    let q_next = Query {
        moves: vec![0x20, 0x10],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![0x12], value: 1 }],
        avoids: vec![], depth: 1, max_states: 10,
    };
    let r_next = check_pair("unofficial_next", &edge, &q_next, &[], Some(false), &mut ok);
    if !matches_found(&r_next.verdict, &[0x10]) { return ExitCode::from(1); }

    let q_hit = Query {
        moves: vec![0x40],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![0x12], value: 1 }],
        avoids: vec![], depth: 1, max_states: 10,
    };
    let r_hit = check_pair("unofficial_hit", &edge, &q_hit, &[], Some(false), &mut ok);
    if !matches_found(&r_hit.verdict, &[0x40]) { return ExitCode::from(1); }

    let q_clean = Query {
        moves: vec![0x10, 0x80],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![0x12], value: 1 }],
        avoids: vec![Cond { op: CmpOp::Eq, addrs: vec![0x14], value: 1 }],
        depth: 1, max_states: 10,
    };
    let r_clean = check_pair("clean_before_unofficial", &edge, &q_clean, &[], Some(true), &mut ok);
    if !matches_found(&r_clean.verdict, &[0x10]) { return ExitCode::from(1); }

    // 2. Corrupt a Cut edge and verify review catches it.
    let q_exh_cut = Query {
        moves: vec![0x80],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![0x12], value: 1 }],
        avoids: vec![Cond { op: CmpOp::Eq, addrs: vec![0x14], value: 1 }],
        depth: 1, max_states: 10,
    };
    let r_exh_cut = check_pair("unofficial_cut_exhausted", &edge, &q_exh_cut, &[], Some(false), &mut ok);
    if !matches_exhausted(&r_exh_cut.verdict) { return ExitCode::from(1); }
    let mut forged_cut = clone_rows(&r_exh_cut.rows);
    forged_cut[0].edges[0].to = End::Hit;
    must_reject("cut_as_hit", &edge, &q_exh_cut, &forged_cut, Verdict::Found(vec![0x80]), &mut ok);

    // 3. DMC DMA mid-edge (NTSC & PAL): Exhausted and Found.
    let q_dmc_exh = Query {
        moves: vec![0x80, 0x20, 0x00],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![0x10], value: 99 }],
        avoids: vec![], depth: 2, max_states: 50,
    };
    let rn = check_pair("dmc_ntsc_exh", &dmc_ntsc, &q_dmc_exh, &[], None, &mut ok);
    let rp = check_pair("dmc_pal_exh", &dmc_pal, &q_dmc_exh, &[], None, &mut ok);
    if !matches_exhausted(&rn.verdict) || !matches_exhausted(&rp.verdict) {
        return ExitCode::from(1);
    }
    if rn.layers[0].states != 3 || rp.layers[0].states != 3 {
        eprintln!("FAIL dmc layer0 states ntsc={} pal={}", rn.layers[0].states, rp.layers[0].states);
        return ExitCode::from(1);
    }
    // Corrupt duplicate/next target on DMC graph.
    let mut forged_dmc = clone_rows(&rn.rows);
    forged_dmc[0].edges[1].to = End::Next(1);
    must_reject("dmc_wrong_next", &dmc_ntsc, &q_dmc_exh, &forged_dmc, Verdict::Exhausted, &mut ok);

    let q_dmc_hit = Query {
        moves: vec![0x20, 0x80],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![0x11], value: 0x10 }],
        avoids: vec![], depth: 2, max_states: 50,
    };
    let rnh = check_pair("dmc_ntsc_hit", &dmc_ntsc, &q_dmc_hit, &[], None, &mut ok);
    let rph = check_pair("dmc_pal_hit", &dmc_pal, &q_dmc_hit, &[], None, &mut ok);
    if !matches_found(&rnh.verdict, &[0x80]) || !matches_found(&rph.verdict, &[0x80]) {
        return ExitCode::from(1);
    }
    if rnh.replay_ram[0x11] != 0x10 || rph.replay_ram[0x11] != 0x10 {
        eprintln!("FAIL dmc replay_ram ntsc={:02X} pal={:02X}", rnh.replay_ram[0x11], rph.replay_ram[0x11]);
        return ExitCode::from(1);
    }

    // 4. Ties, duplicates, guided hint, and state cap on grid.nes.
    let q_grid = Query {
        moves: vec![0x20, 0x80, 0x10, 0x20],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![0x10], value: 3 },
                    Cond { op: CmpOp::Eq, addrs: vec![0x11], value: 0 }],
        avoids: vec![Cond { op: CmpOp::Eq, addrs: vec![0x12], value: 1 }],
        depth: 4, max_states: 100,
    };
    let gb = check_pair("grid_blind", &grid, &q_grid, &[], Some(true), &mut ok);
    let gh = check_pair("grid_hint", &grid, &q_grid, &[0x20, 0x80, 0x80, 0x10], Some(true), &mut ok);
    if !matches_found(&gb.verdict, &[0x20, 0x80, 0x80, 0x10])
        || !matches_found(&gh.verdict, &[0x20, 0x80, 0x80, 0x10]) {
        return ExitCode::from(1);
    }
    if gb.layers[0].duplicates == 0 || gh.layers[0].duplicates == 0 {
        eprintln!("FAIL expected duplicates on duplicate move list");
        return ExitCode::from(1);
    }
    // Corrupt the live duplicate edge (index 3, D -> Next(1)) to point to U's state (Next(2)).
    let mut forged_grid = clone_rows(&gb.rows);
    forged_grid[0].edges[3].to = End::Next(2);
    must_reject("grid_wrong_dup_target", &grid, &q_grid, &forged_grid, Verdict::Found(vec![0x20, 0x80, 0x80, 0x10]), &mut ok);

    // Hint pointing at winning L ($80) still expands column 0 (U, clean win) first!
    let q_probe = Query {
        moves: vec![0x10, 0x40],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![0x12], value: 1 }],
        avoids: vec![], depth: 1, max_states: 10,
    };
    let r_probe = check_pair("hint_unofficial_probe_clean_col0", &edge, &q_probe, &[0x40], Some(true), &mut ok);
    if !matches_found(&r_probe.verdict, &[0x10]) { return ExitCode::from(1); }
    // Hint miss whose speculative probe hits an unofficial opcode ($80 on D, live) must not taint clean win (U).
    let q_probe_clean = Query {
        moves: vec![0x10, 0x20],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![0x12], value: 1 }],
        avoids: vec![], depth: 1, max_states: 10,
    };
    let r_pc = check_pair("hint_miss_unofficial_probe", &edge, &q_probe_clean, &[0x20], Some(true), &mut ok);
    if !matches_found(&r_pc.verdict, &[0x10]) { return ExitCode::from(1); }

    // Root win and root avoid.
    let q_root_win = Query {
        moves: vec![0x80],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![0x10], value: 1 }],
        avoids: vec![], depth: 1, max_states: 10,
    };
    let rrw = check_pair("root_win", &grid, &q_root_win, &[], Some(true), &mut ok);
    if !matches_found(&rrw.verdict, &[]) { return ExitCode::from(1); }

    let q_root_av = Query {
        moves: vec![0x80],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![0x10], value: 1 }],
        avoids: vec![Cond { op: CmpOp::Eq, addrs: vec![0x10], value: 1 }],
        depth: 1, max_states: 10,
    };
    let rra = check_pair("root_avoid", &grid, &q_root_av, &[], Some(true), &mut ok);
    if !matches_exhausted(&rra.verdict) { return ExitCode::from(1); }

    // State cap mid-layer.
    let q_cap = Query {
        moves: vec![0x80, 0x20, 0x40, 0x00],
        goals: vec![Cond { op: CmpOp::Eq, addrs: vec![0x10], value: 9 }],
        avoids: vec![], depth: 2, max_states: 2,
    };
    let rcap = check_pair("state_cap", &grid, &q_cap, &[], None, &mut ok);
    match rcap.verdict {
        Verdict::StateLimit(1) => {}
        _ => {
            eprintln!("FAIL expected StateLimit(1)");
            return ExitCode::from(1);
        }
    }

    if !ok {
        return ExitCode::from(1);
    }
    println!("ok");
    ExitCode::SUCCESS
}

fn matches_found(v: &Verdict, want: &[u8]) -> bool {
    match v {
        Verdict::Found(p) => p == want,
        _ => false,
    }
}

fn matches_exhausted(v: &Verdict) -> bool {
    match v {
        Verdict::Exhausted => true,
        _ => false,
    }
}

fn clone_rows(rows: &[exact::Row]) -> Vec<exact::Row> {
    let mut out = Vec::new();
    let mut i = 0;
    while i < rows.len() {
        out.push(exact::Row { depth: rows[i].depth, edges: rows[i].edges.clone() });
        i += 1;
    }
    out
}
''', encoding="utf-8")
    ts.compile_driver(exe, libs, "onlinecmp", src, out)
    return subprocess.run(
        [out, str(edge_rom), str(dmc_ntsc_rom), str(dmc_pal_rom), str(grid_rom)],
        capture_output=True, text=True, timeout=60,
    )


class OnlineSearchAttackTests(unittest.TestCase):
    """R119: online exact checker vs replaying audit and edge cases."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.d = Path(cls.tmp.name)
        cls.grid = cls.d / "grid.nes"
        cls.grid.write_bytes(build_grid_game())
        cls.edge = cls.d / "edge_class.nes"
        cls.edge.write_bytes(build_edge_class_unofficial_game())
        cls.dmc_ntsc = cls.d / "dmc_ntsc.nes"
        cls.dmc_ntsc.write_bytes(build_dmc_edge_game(timing=0))
        cls.dmc_pal = cls.d / "dmc_pal.nes"
        cls.dmc_pal.write_bytes(build_dmc_edge_game(timing=1))
        cls.dmc_dendy = cls.d / "dmc_dendy.nes"
        cls.dmc_dendy.write_bytes(build_dmc_edge_game(timing=3))
        cls.start3 = cls.d / "start3.rnm"
        write_rnm(cls.start3, frames=["f . ........ -"] * 3)
        cls.start3_pal = cls.d / "start3_pal.rnm"
        write_rnm(cls.start3_pal, frames=["f . ........ -"] * 3, region="pal")
        cls.start3_dendy = cls.d / "start3_dendy.rnm"
        # One frame more than the others: a poll for vblank that reads on the flag's own dot loses one.
        write_rnm(cls.start3_dendy, frames=["f . ........ -"] * 4, region="dendy")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def search(self, *args):
        return harness.ratnes("search", *args)

    def test_unofficial_opcode_on_cut_hit_and_live_edges(self):
        checked = b"CPU clock checked on the prefix and every replayed edge."
        cond = b"CPU clock agreement remains conditional for the edges."
        cases = [
            ("cut_then_clean_win", "R,U", 1, 0, b"found depth 1 moves U", cond, ()),
            ("live_then_clean_win", "D,U", 1, 0, b"found depth 1 moves U", cond, ()),
            ("clean_win_before_cut", "U,R", 1, 0, b"found depth 1 moves U", checked, ()),
            ("unofficial_hit_only", "L", 1, 0, b"found depth 1 moves L", cond, ()),
            ("clean_hit_only", "U", 1, 0, b"found depth 1 moves U", checked, ()),
            ("cut_and_unofficial_hit", "R,L", 1, 0, b"found depth 1 moves L", cond, ()),
            ("cut_exhausted", "R", 1, 1, b"none within depth 1", cond, ()),
            ("cut_then_clean_win_cap1", "R,U", 1, 0, b"found depth 1 moves U", cond, ("--max-states", 1)),
            ("cut_then_clean_win_hint", "R,U", 1, 0, b"found depth 1 moves U", cond, ("--hint", "U")),
            ("clean_before_cut_hint", "U,R", 1, 0, b"found depth 1 moves U", checked, ("--hint", "U")),
        ]
        for label, moves, depth, rc, verdict, clock_line, extra in cases:
            with self.subTest(label=label):
                p = self.search(
                    self.edge, "--start-movie", self.start3,
                    "--buttons", moves,
                    "--goal", "eq:0012:01",
                    "--avoid", "eq:0014:01",
                    "--max-depth", depth,
                    *extra,
                )
                self.assertEqual(p.returncode, rc, p.stdout + p.stderr)
                self.assertIn(verdict, p.stdout)
                self.assertIn(clock_line, p.stdout)

    def test_goal_on_first_layer_cap_avoid_dups_and_hint(self):
        # First move wins immediately with --max-states 1.
        p1 = self.search(
            self.edge, "--start-movie", self.start3,
            "--buttons", "U,D", "--goal", "eq:0012:01", "--max-depth", 1, "--max-states", 1,
        )
        self.assertEqual(p1.returncode, 0, p1.stdout + p1.stderr)
        self.assertIn(b"found depth 1 moves U", p1.stdout)
        self.assertIn(b"depth 1 states 0 expanded 1 duplicates 0 avoided 0", p1.stdout)

        # Duplicate winning move R/U spelling and avoided goal tie-break.
        p2 = self.search(
            self.edge, "--start-movie", self.start3,
            "--buttons", "U,UU,R", "--goal", "eq:0012:01", "--avoid", "eq:0014:01",
            "--max-depth", 1, "--hint", "UU",
        )
        self.assertEqual(p2.returncode, 0, p2.stdout + p2.stderr)
        self.assertIn(b"found depth 1 moves U", p2.stdout)

        # Avoid takes precedence over goal on layer 1 even when hinted directly.
        p3 = self.search(
            self.edge, "--start-movie", self.start3,
            "--buttons", "R,U", "--goal", "eq:0014:01", "--avoid", "eq:0014:01",
            "--max-depth", 1, "--hint", "R",
        )
        self.assertEqual(p3.returncode, 1, p3.stdout + p3.stderr)
        self.assertIn(b"none within depth 1", p3.stdout)

    def test_state_cap_mid_layer_with_unofficial_opcode_prints_no_claim(self):
        p = self.search(
            self.edge, "--start-movie", self.start3,
            "--buttons", "D,-,R", "--goal", "eq:0012:01", "--max-depth", 1, "--max-states", 1,
        )
        self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
        self.assertIn(b"stopped at depth 1: layer exceeds 1 states", p.stdout)
        self.assertNotIn(b"found depth", p.stdout)
        self.assertNotIn(b"none within", p.stdout)
        self.assertNotIn(b"CPU clock", p.stdout)

    def test_dmc_dma_mid_edge_ntsc_pal_and_dendy(self):
        for label, rom, mv in (
            ("ntsc", self.dmc_ntsc, self.start3),
            ("pal", self.dmc_pal, self.start3_pal),
            ("dendy", self.dmc_dendy, self.start3_dendy),
        ):
            with self.subTest(region=label):
                out = self.d / f"dmc_{label}.rnm"
                # R starts DMC ($10=1, $11=10); D keeps DMC off ($10=1, $11=00).
                # Both reach $10=1, yet DMC state differs so states MUST be 3, not 2.
                exh = self.search(
                    rom, "--start-movie", mv,
                    "--buttons", "R,D,-", "--goal", "eq:0010:99", "--max-depth", 1,
                )
                self.assertEqual(exh.returncode, 1, exh.stdout + exh.stderr)
                self.assertIn(b"depth 1 states 3 expanded 3 duplicates 0 avoided 0", exh.stdout)
                self.assertIn(b"none within depth 1", exh.stdout)

                # Blind and hinted search must agree and match ratnes run.
                win = self.search(
                    rom, "--start-movie", mv,
                    "--buttons", "-,D,R", "--goal", "eq:0011:10", "--max-depth", 2,
                    "--write-movie", out,
                )
                win_h = self.search(
                    rom, "--start-movie", mv,
                    "--buttons", "-,D,R", "--goal", "eq:0011:10", "--max-depth", 2,
                    "--hint", "R",
                )
                self.assertEqual(win.returncode, 0, win.stdout + win.stderr)
                self.assertEqual(win_h.returncode, 0, win_h.stdout + win_h.stderr)
                self.assertIn(b"found depth 1 moves R", win.stdout)
                self.assertIn(b"found depth 1 moves R", win_h.stdout)
                rep = harness.ratnes("run", rom, "--movie", out, "--peek", "0010,0011")
                self.assertEqual(rep.returncode, 0, rep.stderr)
                self.assertIn(b"peek 0010=01", rep.stdout)
                self.assertIn(b"peek 0011=10", rep.stdout)

                # Clock agreement line must match between blind and hinted.
                clock_blind = [l for l in win.stdout.splitlines() if l.startswith(b"CPU clock ")]
                clock_hint = [l for l in win_h.stdout.splitlines() if l.startswith(b"CPU clock ")]
                self.assertEqual(clock_blind, clock_hint)
                self.assertEqual(len(clock_blind), 1)

    def test_online_vs_independent_replay_driver(self):
        proc = _run_online_vs_replay_driver(
            self.tmp.name, self.edge, self.dmc_ntsc, self.dmc_pal, self.grid,
        )
        if proc is None:
            self.skipTest("rattle compiler not available")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("ok", proc.stdout)

    def test_ratnes_search_rejects_blocks_flag(self):
        # --blocks belongs to liftcheck (R110), not ratnes search.
        p = self.search(
            self.grid, "--start-movie", self.start3,
            "--buttons", "-", "--goal", "eq:0010:01", "--max-depth", 0,
            "--blocks", str(self.d / "unused.rblk"),
        )
        self.assertNotEqual(p.returncode, 0)
        self.assertNotIn(b"found depth", p.stdout)
        self.assertNotIn(b"none within", p.stdout)


def _import_lift_helpers():
    import sys
    repo_root = str(Path(__file__).resolve().parents[1])
    tests_dir = str(Path(__file__).resolve().parent)
    for p in (repo_root, tests_dir):
        if p not in sys.path:
            sys.path.insert(0, p)
    from tools.liftcheck.pack import pack
    import test_liftcheck as lift
    from test_witness import expected_lower, gated_cert, gated_game
    return pack, lift, expected_lower, gated_cert, gated_game


class LiftcheckBlocksAttackTests(unittest.TestCase):
    """R110: liftcheck --blocks packed RAM records and wrapper invariants."""

    def _invoke(self, lift, rom, meta, pages, *opts, blocks_first=True):
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "pages.rblk"
            path.write_bytes(pages)
            extra = ["--blocks", str(path), *opts] if blocks_first else [*opts, "--blocks", str(path)]
            return lift.run_liftcheck(rom, meta, extra)

    def _refuse(self, lift, rom, meta, pages, *opts, expect_text="rejected:"):
        r = self._invoke(lift, rom, meta, pages, *opts)
        self.assertNotEqual(r.returncode, 0, r.stdout)
        self.assertNotIn("accepted ", r.stdout)
        self.assertIn(expect_text, r.stderr)
        return r

    def test_blocks_parity_with_unpacked_across_flag_orders(self):
        pack, lift, expected_lower, gated_cert, gated_game = _import_lift_helpers()
        rom, raw = gated_game(), gated_cert()
        meta, pages = pack(raw)
        opts = [
            "--expect-bound", "2", "--expect-flags", "3",
            "--expect-clock", "from-start", "--expect-dmc-silent", "1",
            "--expect-prg-len", "16384", "--expect-goals", "0001&FF=01",
        ]
        base = lift.run_liftcheck(rom, raw, opts)
        b_first = self._invoke(lift, rom, meta, pages, *opts, blocks_first=True)
        b_last = self._invoke(lift, rom, meta, pages, *opts, blocks_first=False)
        self.assertEqual(base.returncode, 0, base.stderr)
        self.assertEqual(b_first.returncode, 0, b_first.stderr)
        self.assertEqual(b_last.returncode, 0, b_last.stderr)
        self.assertEqual(base.stdout, b_first.stdout)
        self.assertEqual(base.stdout, b_last.stdout)
        self.assertEqual(b_first.stdout.strip(), expected_lower())

    def test_blocks_zero_ram_records_vacuous_and_expect_bound_zero(self):
        import struct
        pack, lift, _, _, _ = _import_lift_helpers()
        prg_jam = bytearray(b"\x02" * 16384)
        struct.pack_into("<HHH", prg_jam, 0x3FFA, 0x8000, 0x8000, 0x8000)
        rom_jam = harness.ines(bytes(prg_jam))
        cert_zero = lift.pack_cert(
            0, [(0x0000, 0x00, 0xFF)], [lift.all_states_member()],
            init_member=0, all_states_idx=0, wait_for_start=True, require_dmc_silent=True,
        )
        # Zero total RAM records: pack.py produces n=1, k=1 zero block.
        meta, pages = pack(cert_zero)
        n, k = struct.unpack_from("<II", pages, 8)
        self.assertEqual((n, k), (1, 1))
        unpacked = lift.run_liftcheck(rom_jam, cert_zero)
        packed = self._invoke(lift, rom_jam, meta, pages)
        self.assertEqual(unpacked.returncode, 0, unpacked.stderr)
        self.assertEqual(packed.returncode, 0, packed.stderr)
        self.assertEqual(packed.stdout, unpacked.stdout)
        self.assertTrue(packed.stdout.startswith("vacuous 0 "), packed.stdout)
        # A1: --expect-bound 0 must still be refused with --blocks.
        r = self._refuse(lift, rom_jam, meta, pages, "--expect-bound", "0")
        self.assertIn("vacuous", r.stderr.lower())

    def test_blocks_overlapping_slices_and_end_of_virtual_table(self):
        import struct
        pack, lift, _, _, _ = _import_lift_helpers()
        rom = lift.counter_rom(n=3)
        raw = lift.pack_cert(
            3, [(1, 1, 255)],
            [
                lift.power_on_member(h=3, targets=[1]),
                lift.nmi_entry_member(h=2, count_val=0, targets=[2]),
                lift.nmi_entry_member(h=1, count_val=1, targets=[3]),
                lift.all_states_member(),
            ],
        )
        meta, pages = pack(raw)
        n, _ = struct.unpack_from("<II", pages, 8)
        base = lift.run_liftcheck(rom, raw)
        packed = self._invoke(lift, rom, meta, pages)
        self.assertEqual(base.returncode, 0, base.stderr)
        self.assertEqual((packed.returncode, packed.stdout), (0, base.stdout), packed.stderr)
        # Empty slice (member 3, all_states) at exact end of virtual table (n*32) passes;
        # n*32 + 1 must be refused.
        m3_ram = 64 + 4 + 3 * 56 + 36
        at_end = bytearray(meta)
        struct.pack_into("<IH", at_end, m3_ram, n * 32, 0)
        ok_end = self._invoke(lift, rom, bytes(at_end), pages)
        self.assertEqual(ok_end.returncode, 0, ok_end.stderr)
        past_end = bytearray(meta)
        struct.pack_into("<IH", past_end, m3_ram, n * 32 + 1, 0)
        self._refuse(lift, rom, bytes(past_end), pages)

    def test_blocks_wrapper_hardening_w1_w4_and_a2(self):
        import struct
        pack, lift, _, gated_cert, gated_game = _import_lift_helpers()
        rom, raw = gated_game(), gated_cert()
        meta, pages = pack(raw)
        # W1: duplicate --blocks refused naming --blocks.
        r = self._refuse(lift, rom, meta, pages, "--blocks", "other.rblk", expect_text="duplicate option: --blocks")
        self.assertIn("--blocks", r.stderr)
        # W2-W4: trailing byte on ROM and PAL ROM refused with --blocks.
        self._refuse(lift, rom + b"\x00", meta, pages)
        pal_rom = bytearray(rom)
        pal_rom[9] = 0x01
        self._refuse(lift, bytes(pal_rom), meta, pages)
        # A2: goal in $0100-$01FF refused with JSR message under --blocks.
        # Use bound_t=0 so verify_packed_claim succeeds and the wrapper A2 check fires.
        prg_jam = bytearray(b"\x02" * 16384)
        struct.pack_into("<HHH", prg_jam, 0x3FFA, 0x8000, 0x8000, 0x8000)
        rom_jam = harness.ines(bytes(prg_jam))
        stack_cert = lift.pack_cert(
            0, [(0x01FF, 0x00, 0xFF)], [lift.all_states_member()],
            init_member=0, all_states_idx=0, wait_for_start=True,
        )
        s_meta, s_pages = pack(stack_cert)
        r_a2 = self._refuse(lift, rom_jam, s_meta, s_pages)
        self.assertIn("JSR", r_a2.stderr)
        # Missing --blocks argument and nonexistent file refused cleanly.
        with tempfile.TemporaryDirectory() as td:
            rp, mp = Path(td) / "r.nes", Path(td) / "m.rlft"
            rp.write_bytes(rom)
            mp.write_bytes(meta)
            import subprocess
            miss = subprocess.run([lift.LIFTCHECK, str(rp), str(mp), "--blocks"], capture_output=True, text=True, timeout=15)
            self.assertNotEqual(miss.returncode, 0)
            nofile = subprocess.run([lift.LIFTCHECK, str(rp), str(mp), "--blocks", str(Path(td) / "missing.rblk")], capture_output=True, text=True, timeout=15)
            self.assertNotEqual(nofile.returncode, 0)

    def test_blocks_rejects_v2_physical_ram_and_forged_sidecar(self):
        import struct
        pack, lift, _, gated_cert, gated_game = _import_lift_helpers()
        rom, raw = gated_game(), gated_cert()
        meta, pages = pack(raw)
        # Non-zero physical RAM count (unpacked RLFT v1) refused with --blocks.
        self._refuse(lift, rom, raw, pages)
        # Version 2 header refused with --blocks (no panic).
        v2 = bytearray(meta)
        struct.pack_into("<H", v2, 4, 2)
        self._refuse(lift, rom, bytes(v2), pages)
        # Forged RBLK headers / directory / dictionary.
        n, k = struct.unpack_from("<II", pages, 8)
        for p, fmt, val in (
            (0, "<I", 0),                  # bad magic
            (4, "<H", 2),                  # bad version
            (6, "B", 6),                   # bad shift
            (7, "B", 1),                   # non-zero reserved
            (8, "<I", 0),                  # n == 0
            (8, "<I", 134_217_729),        # n == 2^27 + 1
            (12, "<I", 0),                 # k == 0
            (12, "<I", n + 1),             # k > n
            (16, "<I", k),                 # dir entry == k
        ):
            bad = bytearray(pages)
            struct.pack_into(fmt, bad, p, val)
            self._refuse(lift, rom, meta, bytes(bad))
        # Unreferenced padding byte changed to non-zero val with mask 0, or non-canonical.
        data_start = 16 + 4 * n
        first_blk = data_start + 128 * struct.unpack_from("<I", pages, 16)[0]
        for off, fmt, val in (
            (124, "<I", 0x00010000),       # mask=0, val=1
            (124, "<H", 2048),             # addr >= 2048
            (124, "<I", 0x0F010000),       # non-canonical val=1, mask=0x0F? wait 0x01 & ~0x0F == 0
            (124, "<I", 0x02010000),       # non-canonical val=1, mask=0x02
        ):
            if val == 0x0F010000:
                continue
            bad = bytearray(pages)
            struct.pack_into(fmt, bad, first_blk + off, val)
            self._refuse(lift, rom, meta, bytes(bad))


if __name__ == "__main__":
    unittest.main()
