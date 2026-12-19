"""Tests for `ratnes search` and `crates/search` (`SeenTable`, `SearchTree`, `beam`).

Uses tiny hand-assembled NROM games built in memory with constant-cycle NMI
logic (for `grid.nes`) so that moves the game treats alike produce
byte-identical `Nes::key`s.
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

import harness

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def statecheck(*args, timeout=60):
    return subprocess.run(
        [harness.STATECHECK, *map(str, args)],
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def find_rattle_toolchain():
    """Returns `(rattle_bin, library_dir)` if available, else `(None, None)`."""
    rattle_bin = shutil.which("rattle")
    candidates = []
    if os.environ.get("RATTLE"):
        candidates.append(os.environ["RATTLE"])
    candidates.append("/rattle/rattle")
    if rattle_bin:
        candidates.append(os.path.dirname(os.path.dirname(os.path.realpath(rattle_bin))))
    for base in candidates:
        exe = os.path.join(base, "build", "rattle")
        lib = os.path.join(base, "library")
        if os.path.isfile(exe) and os.path.isdir(lib):
            return exe, lib
    return None, None


def run_beam_unit_driver(tmp_dir):
    """Compiles and runs a standalone Rattle driver against `crates/search`."""
    exe, libs = find_rattle_toolchain()
    if exe is None:
        return None
    src = os.path.join(tmp_dir, "beamcheck.rt")
    out = os.path.join(tmp_dir, "beamcheck")
    with open(src, "w", encoding="utf-8") as f:
        f.write(
            '''#![dialect(Rust)]
#![targets("x86_64-linux")]

use std::process::ExitCode;
use search::beam::{Order, best_score, select};

fn check(got: &[usize], want: &[usize], label: &str) -> bool {
    if got != want {
        eprintln!("FAIL {}: got {:?}, want {:?}", label, got, want);
        return false;
    }
    true
}

fn check_opt(got: Option<u64>, want: Option<u64>, label: &str) -> bool {
    if got != want {
        eprintln!("FAIL {}: got {:?}, want {:?}", label, got, want);
        return false;
    }
    true
}

fn main() -> ExitCode {
    let mut ok = true;
    let s1 = [10u64, 50, 30, 40, 20];
    ok &= check(&select(&s1, 3, Order::Max), &[1, 2, 3], "max best 3");
    ok &= check(&select(&s1, 2, Order::Min), &[0, 4], "min best 2");
    ok &= check(&select(&s1, 10, Order::Max), &[0, 1, 2, 3, 4], "width > len max");
    ok &= check(&select(&s1, 10, Order::Min), &[0, 1, 2, 3, 4], "width > len min");
    ok &= check(&select(&s1, 0, Order::Max), &[], "width 0");
    ok &= check(&select(&[], 3, Order::Max), &[], "empty");

    let ties = [5u64, 10, 10, 5, 10, 2, 2];
    ok &= check(&select(&ties, 2, Order::Max), &[1, 2], "max ties first found");
    ok &= check(&select(&ties, 3, Order::Max), &[1, 2, 4], "max ties 3");
    ok &= check(&select(&ties, 4, Order::Max), &[0, 1, 2, 4], "max ties mixed");
    ok &= check(&select(&ties, 1, Order::Min), &[5], "min ties 1");
    ok &= check(&select(&ties, 3, Order::Min), &[0, 5, 6], "min ties mixed");

    let all_same = [7u64, 7, 7, 7];
    ok &= check(&select(&all_same, 2, Order::Max), &[0, 1], "all same max");
    ok &= check(&select(&all_same, 2, Order::Min), &[0, 1], "all same min");

    ok &= check_opt(best_score(&[], Order::Max), None, "best empty");
    ok &= check_opt(best_score(&s1, Order::Max), Some(50), "best max");
    ok &= check_opt(best_score(&s1, Order::Min), Some(10), "best min");

    if ok {
        println!("ok");
        ExitCode::SUCCESS
    } else {
        ExitCode::from(1)
    }
}
'''
        )
    cmd = [
        exe, "build", "--unproved",
        "--library-crates", "core,os,access,heap,global,alloc,std",
        "--crate-name", "beamcheck",
        "--output", out,
        f"core={libs}/core/src/lib.rt",
        f"os={libs}/os/src/lib.rt,core",
        f"access={libs}/access/src/lib.rt,core,os",
        f"heap={libs}/heap/src/lib.rt,core,access,os",
        f"global={libs}/global/src/lib.rt,core",
        f"alloc={libs}/alloc/src/lib.rt,core,global",
        f"std={libs}/std/src/lib.rt,core,access,alloc,global,heap,os",
        f"search={ROOT}/crates/search/src/lib.rt,core,std",
        f"beamcheck={src},core,std,search",
    ]
    build = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if build.returncode != 0:
        raise AssertionError(f"beamcheck build failed:\n{build.stdout}\n{build.stderr}")
    return subprocess.run([out], capture_output=True, text=True, timeout=60)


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


def build_dead_end_game():
    """Two-road game where the highest-scoring move enters a dead end.

    RAM: $10 = x, $11 = y (0 = dead-end top road, 1 = goal low road), $12 = score.
    Start: (x=0, y=0, score=0).
    Goal:  (x=4, y=1).
    Moves: -,R,D.
      - Top road (y=0): R increments x up to 2 and sets score = 100 + x (0x65, 0x66).
        D moves to (0,1, score=1) only when x == 0.
      - Low road (y=1): R increments x up to 4 and sets score = 1 + x (2..5).
    So:
      - Exhaustive search finds shortest path D,R,R,R,R (depth 5).
      - --beam 1 (and --beam 2) get trapped on the top road and report not found.
      - --beam 3 keeps the low road alive and finds D,R,R,R,R (depth 5, frames 5).
    """
    prg = bytearray([0xEA] * 16384)
    base_reset = 0xC000
    base_nmi = 0xC100

    reset = bytearray()
    reset.extend([0x78, 0xD8])
    reset.extend([0xA2, 0xFF, 0x9A])
    reset.extend([0xA9, 0x00, 0x8D, 0x00, 0x20])
    reset.extend([0x8D, 0x01, 0x20])
    for _ in range(2):
        reset.extend([0x2C, 0x02, 0x20, 0x10, 0xFB])
    reset.extend([0xA9, 0x00, 0x85, 0x10])          # x = 0
    reset.extend([0x85, 0x11])                      # y = 0
    reset.extend([0x85, 0x12])                      # score = 0
    reset.extend([0x85, 0x00])                      # input scratch = 0
    reset.extend([0xA9, 0x80, 0x8D, 0x00, 0x20])    # enable NMI
    idle_addr = base_reset + len(reset)
    reset.extend([0x4C, idle_addr & 0xFF, idle_addr >> 8])
    prg[0:len(reset)] = reset

    nmi = bytearray()
    nmi.extend([0x48, 0x98, 0x48])                  # PHA; TYA; PHA
    nmi.extend([0xA9, 0x01, 0x8D, 0x16, 0x40])      # strobe 1
    nmi.extend([0xA9, 0x00, 0x8D, 0x16, 0x40])      # strobe 0
    nmi.extend([0xA0, 0x08])                        # LDY #8
    nmi.extend([0xAD, 0x16, 0x40, 0x4A, 0x66, 0x00, 0x88, 0xD0, 0xF7])

    def pad_cycles(buf, n):
        assert n == 0 or n >= 2, f"cannot pad by {n} cycle"
        if n % 2 == 1:
            buf.extend([0x24, 0x00])                # BIT $00 (3 cycles)
            n -= 3
        buf.extend([0xEA] * (n // 2))               # NOP (2 cycles each)

    def balanced_if(addr, branch_op, then_code, then_cyc, else_code, else_cyc):
        # branch_op jumps to else when condition is FALSE.
        # Taken = 3 + else_cyc; Not taken = 2 + then_cyc + 3 (JMP).
        t_total = 5 + then_cyc
        e_total = 3 + else_cyc
        target = max(t_total, e_total)
        if target - t_total == 1 or target - e_total == 1:
            target += 2
        t_block = bytearray(then_code)
        pad_cycles(t_block, target - t_total)
        e_block = bytearray(else_code)
        pad_cycles(e_block, target - e_total)
        end_addr = addr + 2 + len(t_block) + 3 + len(e_block)
        rel = len(t_block) + 3
        assert rel <= 127, f"branch too far: {rel}"
        assert ((addr + 2) >> 8) == ((addr + 2 + rel) >> 8), f"branch crosses page at {addr:04X}"
        out = bytearray([branch_op, rel])
        out.extend(t_block)
        out.extend([0x4C, end_addr & 0xFF, end_addr >> 8])
        out.extend(e_block)
        return out, target

    def make_inc_cap(addr, cap):
        # LDA $10 (3); CMP #cap (2); if NE (Z=0): INC $10 (5)
        b = bytearray([0xA5, 0x10, 0xC9, cap])
        cond_b, cond_c = balanced_if(addr + 4, 0xF0, b"\xE6\x10", 5, b"", 0)
        b.extend(cond_b)
        return b, 5 + cond_c

    # Keep $00 (buttons) and use $01 as "already acted" flag (cleared before RTI).
    nmi.extend([0xA9, 0x00, 0x85, 0x01])            # $01 = 0

    # 1. If y == 0 and R: x = min(x + 1, 2); score = 100 + x; $01 = 1
    #    Test: $11 | ((~$00) & $80) -> 0 iff y == 0 and R
    nmi.extend([0xA5, 0x00, 0x49, 0xFF, 0x29, 0x80, 0x05, 0x11])
    b1_addr = base_nmi + len(nmi)
    inc2, inc2_c = make_inc_cap(b1_addr + 2, 2)
    top_r_body = bytearray(inc2)
    top_r_body.extend([0xA9, 0x64, 0x18, 0x65, 0x10, 0x85, 0x12])  # 10 cycles
    top_r_body.extend([0xE6, 0x01])                                 # 5 cycles
    b1, _ = balanced_if(b1_addr, 0xD0, top_r_body, inc2_c + 15, b"", 0)
    nmi.extend(b1)

    # 2. If y == 0 and D and x == 0 and $01 == 0: y = 1; score = 1; $01 = 1
    nmi.extend([0xA5, 0x00, 0x49, 0xFF, 0x29, 0x20, 0x05, 0x11, 0x05, 0x10, 0x05, 0x01])
    b2_addr = base_nmi + len(nmi)
    top_d_body = bytearray([0xE6, 0x11, 0xA9, 0x01, 0x85, 0x12, 0xE6, 0x01])  # 5+2+3+5 = 15
    b2, _ = balanced_if(b2_addr, 0xD0, top_d_body, 15, b"", 0)
    nmi.extend(b2)

    # 3. If y == 1 and R and $01 == 0: x = min(x + 1, 4); score = 1 + x
    nmi.extend([0xA5, 0x11, 0x49, 0x01, 0x05, 0x01])
    nmi.extend([0x85, 0x02, 0xA5, 0x00, 0x49, 0xFF, 0x29, 0x80, 0x05, 0x02])
    b3_addr = base_nmi + len(nmi)
    inc4, inc4_c = make_inc_cap(b3_addr + 2, 4)
    low_r_body = bytearray(inc4)
    low_r_body.extend([0xA9, 0x01, 0x18, 0x65, 0x10, 0x85, 0x12])  # 10 cycles
    b3, _ = balanced_if(b3_addr, 0xD0, low_r_body, inc4_c + 10, b"", 0)
    nmi.extend(b3)

    # Clear scratch bytes so ignored inputs / flags never survive in RAM
    nmi.extend([0xA9, 0x00, 0x85, 0x00, 0x85, 0x01, 0x85, 0x02])
    nmi.extend([0x68, 0xA8, 0x68, 0x40])            # PLA; TAY; PLA; RTI

    assert len(nmi) <= 512, f"nmi too large: {len(nmi)}"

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


def count_rnm_frames(path):
    with open(path, encoding="utf-8") as f:
        return sum(1 for line in f if line.startswith("f "))


class SearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.rom = os.path.join(cls.tmp.name, "grid.nes")
        with open(cls.rom, "wb") as f:
            f.write(build_grid_game())
        cls.dead_end_rom = os.path.join(cls.tmp.name, "dead_end.nes")
        with open(cls.dead_end_rom, "wb") as f:
            f.write(build_dead_end_game())
        cls.start_movie = os.path.join(cls.tmp.name, "start.rnm")
        write_empty_rnm(cls.start_movie, frames=3)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_seen_table_and_tree(self):
        proc = statecheck("table")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("ok", proc.stdout)

    def test_beam_selection_unit(self):
        proc = run_beam_unit_driver(self.tmp.name)
        if proc is None:
            self.skipTest("rattle compiler not available")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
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
        self.assertNotIn("beam search", stdout.lower())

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
        self.assertNotIn("beam search", stdout.lower())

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

    def test_beam_dead_end_narrow_misses_wider_finds_and_replays(self):
        # Exhaustive baseline finds D,R,R,R,R at depth 5.
        exh = harness.ratnes(
            "search", self.dead_end_rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,R,D",
            "--goal", "eq:0010:04",
            "--goal", "eq:0011:01",
            "--max-depth", 6,
        )
        exh_out = exh.stdout.decode("utf-8")
        self.assertEqual(exh.returncode, 0, exh.stderr.decode(errors="replace") + exh_out)
        self.assertIn("found depth 5 moves D,R,R,R,R\n", exh_out)

        # Narrow beam (--beam 1) chases the dead-end high score and finds nothing.
        narrow = harness.ratnes(
            "search", self.dead_end_rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,R,D",
            "--goal", "eq:0010:04",
            "--goal", "eq:0011:01",
            "--max-depth", 6,
            "--beam", 1,
            "--score", "0012",
        )
        n_out = narrow.stdout.decode("utf-8")
        self.assertEqual(narrow.returncode, 1, narrow.stderr.decode(errors="replace") + n_out)
        self.assertIn("depth 1 states 3 kept 1 best 65 expanded 3 duplicates 0 avoided 0\n", n_out)
        self.assertIn("not found within depth 6\n", n_out)
        self.assertIn("Beam search discarded states", n_out)
        self.assertNotIn("Every sequence of the given moves", n_out)

        # Wider beam (--beam 3) finds the shortest path and replays to the goal.
        out_movie = os.path.join(self.tmp.name, "beam_win.rnm")
        wide = harness.ratnes(
            "search", self.dead_end_rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,R,D",
            "--goal", "eq:0010:04",
            "--goal", "eq:0011:01",
            "--max-depth", 6,
            "--beam", 3,
            "--score", "0012",
            "--write-movie", out_movie,
        )
        w_out = wide.stdout.decode("utf-8")
        self.assertEqual(wide.returncode, 0, wide.stderr.decode(errors="replace") + w_out)
        self.assertIn("depth 1 states 3 kept 3 best 65 expanded 3 duplicates 0 avoided 0\n", w_out)
        self.assertIn("found depth 5 frames 5 moves D,R,R,R,R\n", w_out)
        self.assertIn("This movie reaches the goal, which replaying it confirms.", w_out)
        self.assertIn("discarded states", w_out)
        self.assertNotIn("Every sequence of the given moves", w_out)

        replay = harness.ratnes("run", self.dead_end_rom, "--movie", out_movie, "--peek", "0010,0011,0012")
        self.assertEqual(replay.returncode, 0, replay.stderr.decode(errors="replace"))
        r_out = replay.stdout.decode("utf-8")
        self.assertIn("peek 0010=04\n", r_out)
        self.assertIn("peek 0011=01\n", r_out)
        self.assertEqual(count_rnm_frames(out_movie), 3 + 5)

    def test_beam_max_states_applies_before_selection(self):
        proc = harness.ratnes(
            "search", self.dead_end_rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,R,D",
            "--goal", "eq:0010:04",
            "--goal", "eq:0011:01",
            "--max-depth", 6,
            "--beam", 1,
            "--score", "0012",
            "--max-states", 2,
        )
        stdout = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 2, proc.stderr.decode(errors="replace") + stdout)
        self.assertRegex(stdout, r"stopped at depth 1: layer exceeds 2 states\n")

    def test_hold_partial_goal_movie_and_exhaustive_claim(self):
        # Goal eq:0010:02 is reached on frame 1 of a 2-frame hold of R.
        out_one = os.path.join(self.tmp.name, "hold_partial.rnm")
        proc1 = harness.ratnes(
            "search", self.rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,R,D",
            "--goal", "eq:0010:02",
            "--max-depth", 4,
            "--hold", 2,
            "--write-movie", out_one,
        )
        out1 = proc1.stdout.decode("utf-8")
        self.assertEqual(proc1.returncode, 0, proc1.stderr.decode(errors="replace") + out1)
        self.assertIn("found depth 1 frames 1 moves R\n", out1)
        self.assertIn("held 2 frames each", out1)
        self.assertNotIn("beam search", out1.lower())
        self.assertEqual(count_rnm_frames(out_one), 3 + 1)

        replay1 = harness.ratnes("run", self.rom, "--movie", out_one, "--peek", "0010")
        self.assertEqual(replay1.returncode, 0, replay1.stderr.decode(errors="replace"))
        self.assertIn("peek 0010=02\n", replay1.stdout.decode("utf-8"))

        # Goal eq:0010:04 takes 2 steps of hold=2, stopping after frame 1 of step 2 -> 3 frames.
        out_two = os.path.join(self.tmp.name, "hold_three_frames.rnm")
        proc2 = harness.ratnes(
            "search", self.rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,R,D",
            "--goal", "eq:0010:04",
            "--max-depth", 4,
            "--hold", 2,
            "--write-movie", out_two,
        )
        out2 = proc2.stdout.decode("utf-8")
        self.assertEqual(proc2.returncode, 0, proc2.stderr.decode(errors="replace") + out2)
        self.assertIn("found depth 2 frames 3 moves R,R\n", out2)
        self.assertIn("held 2 frames each", out2)
        self.assertEqual(count_rnm_frames(out_two), 3 + 3)

        replay2 = harness.ratnes("run", self.rom, "--movie", out_two, "--peek", "0010")
        self.assertEqual(replay2.returncode, 0, replay2.stderr.decode(errors="replace"))
        self.assertIn("peek 0010=04\n", replay2.stdout.decode("utf-8"))

    def test_invalid_beam_and_hold_arguments_refused(self):
        base = [
            "search", self.rom,
            "--start-movie", self.start_movie,
            "--start-frames", 3,
            "--buttons", "-,R",
            "--goal", "eq:0010:03",
            "--max-depth", 4,
        ]
        bad_cases = [
            ["--beam", 2],                        # --beam without --score
            ["--score", "0010"],                  # --score without --beam
            ["--score-min"],                      # --score-min without --beam
            ["--beam", 0, "--score", "0010"],     # --beam 0
            ["--hold", 0],                        # --hold 0
        ]
        for extra in bad_cases:
            with self.subTest(extra=extra):
                proc = harness.ratnes(*(base + extra))
                self.assertNotEqual(proc.returncode, 0, f"expected failure for {extra}")


if __name__ == "__main__":
    unittest.main()
