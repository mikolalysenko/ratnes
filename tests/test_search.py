"""Tests for `ratnes search` and `crates/search` (`SeenTable`, `SearchTree`).

Uses a tiny hand-assembled NROM game built in memory with constant-cycle NMI
logic so that moves the game treats alike produce byte-identical `Nes::key`s.
"""
import os
import re
import subprocess
import tempfile
import unittest

import harness


def statecheck(*args, timeout=60):
    return subprocess.run(
        [harness.STATECHECK, *map(str, args)],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def build_grid_game():
    """Tiny 5x2 grid game (x in 0..4 at $10, y in 0..1 at $11, dead at $12).

    Start: (x=1, y=0, dead=0).
    Trap:  (x=2, y=0) sets dead=1.
    Goal:  (x=3, y=0).
      - Without --avoid: shortest path is R,R (depth 2).
      - With --avoid eq:0012:01: shortest path is D,R,R,U (depth 4).
      - With only -,L,B: unreachable (none within depth 4).
    Every branch in the NMI handler takes the exact same number of CPU cycles
    and clears $00 before RTI, so moves with no effect (-, B, wall-clamped U)
    yield identical `Nes::key` bytes.
    """
    prg = bytearray([0xEA] * 16384)
    base_reset = 0xC000
    base_nmi = 0xC100

    # Reset handler at $C000
    reset = bytearray()
    reset.extend([0x78, 0xD8])                      # SEI; CLD
    reset.extend([0xA2, 0xFF, 0x9A])                # LDX #$FF; TXS
    reset.extend([0xA9, 0x00, 0x8D, 0x00, 0x20])    # PPUCTRL = 0
    reset.extend([0x8D, 0x01, 0x20])                # PPUMASK = 0
    for _ in range(2):
        reset.extend([0x2C, 0x02, 0x20, 0x10, 0xFB])  # wait vblank
    reset.extend([0xA9, 0x01, 0x85, 0x10])          # x = 1
    reset.extend([0xA9, 0x00, 0x85, 0x11])          # y = 0
    reset.extend([0x85, 0x12])                      # dead = 0
    reset.extend([0x85, 0x00])                      # input scratch = 0
    reset.extend([0xA9, 0x80, 0x8D, 0x00, 0x20])    # enable NMI
    idle_addr = base_reset + len(reset)
    reset.extend([0x4C, idle_addr & 0xFF, idle_addr >> 8])  # JMP idle
    prg[0:len(reset)] = reset

    # NMI handler at $C100
    nmi = bytearray()
    nmi.extend([0x48, 0x98, 0x48])                  # PHA; TYA; PHA

    # Strobe and read 8 bits of controller 1 into $00 (R=7..A=0)
    nmi.extend([0xA9, 0x01, 0x8D, 0x16, 0x40])      # STA $4016 (strobe 1)
    nmi.extend([0xA9, 0x00, 0x8D, 0x16, 0x40])      # STA $4016 (strobe 0)
    nmi.extend([0xA0, 0x08])                        # LDY #8
    # read_loop: LDA $4016 (4); LSR A (2); ROR $00 (5); DEY (2); BNE -10 (3/2)
    nmi.extend([0xAD, 0x16, 0x40, 0x4A, 0x66, 0x00, 0x88, 0xD0, 0xF7])

    # Helper: fixed-cycle 10-cycle conditional 2-byte zp op after flag test
    def emit_fixed_op(op_bytes):
        end_addr = base_nmi + len(nmi) + 11
        nmi.extend([0xF0, 0x05])                    # BEQ +5 -> NOP (2 NT / 3 T)
        nmi.extend(op_bytes)                        # 2 bytes (5 cycles)
        nmi.extend([0x4C, end_addr & 0xFF, end_addr >> 8])  # JMP end (3 cycles)
        nmi.extend([0xEA, 0xEA, 0x24, 0x00])        # NOP; NOP; BIT $00 (7 cycles)

    def emit_fixed_on_eq(op_bytes):
        end_addr = base_nmi + len(nmi) + 11
        nmi.extend([0xD0, 0x05])                    # BNE +5 -> NOP (2 NT / 3 T)
        nmi.extend(op_bytes)                        # 2 bytes (5 cycles)
        nmi.extend([0x4C, end_addr & 0xFF, end_addr >> 8])  # JMP end (3 cycles)
        nmi.extend([0xEA, 0xEA, 0x24, 0x00])        # NOP; NOP; BIT $00 (7 cycles)

    # Apply R, L, D, U bits (masks out T, S, B, A completely)
    for mask, op in (
        (0x80, (0xE6, 0x10)),  # R -> INC $10
        (0x40, (0xC6, 0x10)),  # L -> DEC $10
        (0x20, (0xE6, 0x11)),  # D -> INC $11
        (0x10, (0xC6, 0x11)),  # U -> DEC $11
    ):
        nmi.extend([0xA5, 0x00, 0x29, mask])        # LDA $00; AND #mask
        emit_fixed_op(op)

    # Clamp X ($10) to 0..4 and Y ($11) to 0..1
    for addr, bad, fix in (
        (0x10, 0xFF, (0xE6, 0x10)),
        (0x10, 0x05, (0xC6, 0x10)),
        (0x11, 0xFF, (0xE6, 0x11)),
        (0x11, 0x02, (0xC6, 0x11)),
    ):
        nmi.extend([0xA5, addr, 0xC9, bad])         # LDA addr; CMP #bad
        emit_fixed_on_eq(fix)

    # Trap at (x=2, y=0) sets dead ($12) = 1
    nmi.extend([0xA5, 0x10, 0x49, 0x02, 0x05, 0x11])  # LDA $10; EOR #$02; ORA $11
    emit_fixed_on_eq((0xE6, 0x12))

    # Clear scratch byte so no trace of ignored buttons survives in RAM
    nmi.extend([0xA9, 0x00, 0x85, 0x00])
    nmi.extend([0x68, 0xA8, 0x68, 0x40])            # PLA; TAY; PLA; RTI

    prg[0x0100:0x0100 + len(nmi)] = nmi
    prg[0x3FFA:0x3FFC] = (base_nmi).to_bytes(2, "little")
    prg[0x3FFC:0x3FFE] = (base_reset).to_bytes(2, "little")
    prg[0x3FFE:0x4000] = (base_reset).to_bytes(2, "little")
    return harness.ines(prg, mapper=0)


def write_empty_rnm(path, frames=3):
    lines = [
        "rnm 1",
        "region ntsc",
        "power-on.ram fill:00",
        "power-on.alignment 0",
        "port0 gamepad",
        "port1 none",
        "port2 none",
    ]
    for _ in range(frames):
        lines.append("f . ........ -")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


class SearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.rom = os.path.join(cls.tmp.name, "grid.nes")
        with open(cls.rom, "wb") as f:
            f.write(build_grid_game())
        cls.start_movie = os.path.join(cls.tmp.name, "start.rnm")
        write_empty_rnm(cls.start_movie, frames=3)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_seen_table_and_tree(self):
        proc = statecheck("table")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("ok", proc.stdout)

    def test_shortest_path_direct_and_replay(self):
        out_movie = os.path.join(self.tmp.name, "direct.rnm")
        proc = harness.ratnes(
            "search", self.rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,B,R,L,D,U",
            "--goal", "eq:0010:03",
            "--goal", "eq:0011:00",
            "--max-depth", 6,
            "--write-movie", out_movie,
        )
        stdout = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace") + stdout)
        self.assertIn("found depth 2 moves R,R\n", stdout)
        self.assertIn("Every sequence of the given moves shorter than depth 2 was tried", stdout)

        # Replay the written movie with `ratnes run --peek` and verify the goal.
        replay = harness.ratnes("run", self.rom, "--movie", out_movie, "--peek", "0010,0011,0012")
        self.assertEqual(replay.returncode, 0, replay.stderr.decode(errors="replace"))
        r_out = replay.stdout.decode("utf-8")
        self.assertIn("peek 0010=03\n", r_out)
        self.assertIn("peek 0011=00\n", r_out)

    def test_avoid_trap_finds_longer_path_and_deduplicates(self):
        out_movie = os.path.join(self.tmp.name, "safe.rnm")
        proc = harness.ratnes(
            "search", self.rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,B,R,L,D,U",
            "--goal", "eq:0010:03",
            "--goal", "eq:0011:00",
            "--avoid", "eq:0012:01",
            "--max-depth", 6,
            "--write-movie", out_movie,
        )
        stdout = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace") + stdout)

        # Layer 1 from (1,0): - -> (1,0), B -> dup of -, R -> (2,0) avoided,
        # L -> (0,0), D -> (1,1), U -> (1,0) dup of -.
        # So states=3, expanded=6, duplicates=2, avoided=1.
        self.assertIn("depth 1 states 3 expanded 6 duplicates 2 avoided 1\n", stdout)
        self.assertIn("found depth 4 moves D,R,R,U\n", stdout)

        replay = harness.ratnes("run", self.rom, "--movie", out_movie, "--peek", "0010,0011,0012")
        self.assertEqual(replay.returncode, 0, replay.stderr.decode(errors="replace"))
        r_out = replay.stdout.decode("utf-8")
        self.assertIn("peek 0010=03\n", r_out)
        self.assertIn("peek 0011=00\n", r_out)
        self.assertIn("peek 0012=00\n", r_out)

    def test_unreachable_returns_none(self):
        proc = harness.ratnes(
            "search", self.rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,B,L",
            "--goal", "eq:0010:03",
            "--max-depth", 4,
        )
        stdout = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 1, proc.stderr.decode(errors="replace") + stdout)
        self.assertIn("none within depth 4\n", stdout)
        self.assertIn("Every sequence of the given moves up to depth 4 was tried", stdout)

    def test_max_states_stops_with_exit_2(self):
        proc = harness.ratnes(
            "search", self.rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,B,R,L,D,U",
            "--goal", "eq:0010:04",
            "--goal", "eq:0011:01",
            "--max-depth", 6,
            "--max-states", 2,
        )
        stdout = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 2, proc.stderr.decode(errors="replace") + stdout)
        self.assertRegex(stdout, r"stopped at depth \d+: layer exceeds 2 states\n")
        self.assertNotIn("found depth", stdout)


if __name__ == "__main__":
    unittest.main()
