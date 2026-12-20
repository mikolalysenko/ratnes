"""Tests for tools/lift/attack on a synthetic NROM image from tests/harness.py.

Constructs a minimal NROM-128 game whose NMI handler responds to both controllers
and includes deterministic triggers for every detector class:
  - Normal play: mode ($0010: 0=title, 1=play, 2=win), 16-bit pos ($0012:$0013)
    advancing +2 on Right, -1 on Left;
  - Position-limit violation: P1 Left+Right ($C0) jumps pos by +10 in 1 step;
  - Counter bound violation: P1 Up+Down ($30) increments $0015 (normal <= 2);
  - Unseen mode value: P1 Select+B ($06) sets $0010 = $09;
  - All-nonzero slots: P2 A ($01) sets $0020..$0022 = 1;
  - Unofficial opcode: P2 $FF executes $02;
  - PC left cartridge: P2 $FE executes JMP $4000;
  - Stack pointer out of range: P2 $FD executes nested pushes dropping SP < $F0.

Verifies `lift-attack` subcommands: baseline, replay, beam, and multi-threaded
fuzzing with write-PC attribution and power-on witness replay.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from harness import ines, need_c

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ATTACK_DIR = os.path.join(ROOT, "tools", "lift", "attack")


def _build_synthetic_rom():
    """Assemble a synthetic NROM-128 image at $C000-$FFFF with known trigger PCs."""
    code = bytearray()
    labels = {}
    fixups = []

    def emit(*bs):
        code.extend(bs)

    def pc():
        return 0xC000 + len(code)

    def label(name):
        labels[name] = pc()

    def jmp_abs(op, name):
        emit(op)
        fixups.append(("abs", len(code), name))
        emit(0, 0)

    def branch(op, name):
        emit(op)
        fixups.append(("rel", len(code), name))
        emit(0)

    # --- RESET ---
    label("reset")
    emit(0x78, 0xD8)              # SEI; CLD
    emit(0xA2, 0xFF, 0x9A)        # LDX #$FF; TXS
    emit(0xA9, 0x00)              # LDA #$00
    for z in (0x10, 0x12, 0x13, 0x15, 0x20, 0x21, 0x22):
        emit(0x85, z)             # STA zp

    label("vwait1")
    emit(0x2C, 0x02, 0x20)        # BIT $2002
    branch(0x10, "vwait1")        # BPL vwait1
    label("vwait2")
    emit(0x2C, 0x02, 0x20)        # BIT $2002
    branch(0x10, "vwait2")        # BPL vwait2

    emit(0xA9, 0x80, 0x8D, 0x00, 0x20)  # enable NMI
    label("idle")
    jmp_abs(0x4C, "idle")

    # --- NMI HANDLER ---
    label("nmi")
    emit(0xA9, 0x00, 0x8D, 0x00, 0x20)  # disable NMI
    emit(0x2C, 0x02, 0x20)              # read $2002

    # Strobe controllers, read P1 into $00 and P2 into $01 (bit0=A .. bit7=Right)
    emit(0xA9, 0x01, 0x8D, 0x16, 0x40)
    emit(0xA9, 0x00, 0x8D, 0x16, 0x40)
    emit(0x85, 0x00, 0x85, 0x01)
    emit(0xA2, 0x08)
    label("joy_loop")
    emit(0xAD, 0x16, 0x40, 0x4A, 0x66, 0x00)  # LDA $4016; LSR; ROR $00
    emit(0xAD, 0x17, 0x40, 0x4A, 0x66, 0x01)  # LDA $4017; LSR; ROR $01
    emit(0xCA)
    branch(0xD0, "joy_loop")

    # Mode 0 (title): Start ($08) enters mode 1
    emit(0xA5, 0x10)
    branch(0xD0, "in_play")
    emit(0xA5, 0x00, 0x29, 0x08)
    emit(0xD0, 0x03)
    jmp_abs(0x4C, "nmi_done")
    emit(0xA9, 0x01, 0x85, 0x10)
    jmp_abs(0x4C, "nmi_done")

    label("in_play")
    # P2 triggers: $FF -> unofficial opcode, $FE -> JMP $4000, $FD -> deep SP, $01 -> fill $20..$22
    emit(0xA5, 0x01, 0xC9, 0xFF)
    branch(0xD0, "chk_p2_fe")
    label("unoff_pc")
    emit(0x02)                    # Unofficial KIL opcode

    label("chk_p2_fe")
    emit(0xC9, 0xFE)
    branch(0xD0, "chk_p2_fd")
    label("oob_jmp_pc")
    emit(0x4C, 0x00, 0x40)        # JMP $4000 (outside cartridge)

    label("chk_p2_fd")
    emit(0xC9, 0xFD)
    branch(0xD0, "chk_p2_01")
    # Push 16 bytes (SP drops from ~$FC to ~$EC < $F0), then pull them back
    emit(0xA2, 0x10)
    label("push_loop")
    emit(0x48, 0xCA)              # PHA; DEX
    branch(0xD0, "push_loop")
    emit(0xA2, 0x10)
    label("pull_loop")
    emit(0x68, 0xCA)              # PLA; DEX
    branch(0xD0, "pull_loop")
    jmp_abs(0x4C, "nmi_done")

    label("chk_p2_01")
    emit(0xC9, 0x01)
    branch(0xD0, "chk_p1")
    emit(0xA9, 0x01)
    label("fill_nz_pc")
    emit(0x85, 0x20, 0x85, 0x21, 0x85, 0x22)
    jmp_abs(0x4C, "nmi_done")

    label("chk_p1")
    # Select+B ($06) -> unseen mode value $09
    emit(0xA5, 0x00, 0xC9, 0x06)
    branch(0xD0, "chk_ud")
    emit(0xA9, 0x09)
    label("unseen_mode_pc")
    emit(0x85, 0x10)
    jmp_abs(0x4C, "nmi_done")

    # Up+Down ($30) -> increment counter $15
    label("chk_ud")
    emit(0xA5, 0x00, 0x29, 0x30, 0xC9, 0x30)
    branch(0xD0, "chk_lr")
    label("inc_cnt_pc")
    emit(0xE6, 0x15)
    jmp_abs(0x4C, "nmi_done")

    # Left+Right ($C0) -> +10 jump in 16-bit pos ($12:$13)
    label("chk_lr")
    emit(0xA5, 0x00, 0x29, 0xC0, 0xC9, 0xC0)
    branch(0xD0, "chk_right")
    emit(0x18, 0xA5, 0x13, 0x69, 0x0A)
    label("jump_pos_pc")
    emit(0x85, 0x13)
    branch(0x90, "chk_win")
    emit(0xE6, 0x12)
    jmp_abs(0x4C, "chk_win")

    # Right ($80) -> +2 in pos ($12:$13)
    label("chk_right")
    emit(0xA5, 0x00, 0x29, 0x80)
    branch(0xF0, "nmi_done")
    emit(0x18, 0xA5, 0x13, 0x69, 0x02, 0x85, 0x13)
    branch(0x90, "chk_win")
    emit(0xE6, 0x12)

    label("chk_win")
    emit(0xA5, 0x13, 0xC9, 0x14)  # win when pos_lo >= 20
    branch(0x90, "nmi_done")
    emit(0xA9, 0x02, 0x85, 0x10)

    label("nmi_done")
    emit(0xA9, 0x80, 0x8D, 0x00, 0x20)  # re-enable NMI
    emit(0x40)                          # RTI

    for kind, pos, name in fixups:
        target = labels[name]
        if kind == "abs":
            code[pos] = target & 0xFF
            code[pos + 1] = (target >> 8) & 0xFF
        else:
            rel = target - (0xC000 + pos + 1)
            assert -128 <= rel <= 127, f"branch out of range: {name} ({rel})"
            code[pos] = rel & 0xFF

    prg = bytearray(16384)
    prg[:len(code)] = code
    for vec_off, name in ((0x3FFA, "nmi"), (0x3FFC, "reset"), (0x3FFE, "reset")):
        addr = labels[name]
        prg[vec_off] = addr & 0xFF
        prg[vec_off + 1] = (addr >> 8) & 0xFF

    return ines(bytes(prg), bytes(8192)), labels


class TestLiftAttack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        need_c("zlib.h")
        cls.tmp = tempfile.mkdtemp(prefix="test_lift_attack_")
        cls.bin = os.path.join(cls.tmp, "lift-attack")
        subprocess.run(
            ["make", "-C", ATTACK_DIR, f"OUT={cls.tmp}"],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        rom_bytes, cls.labels = _build_synthetic_rom()
        cls.rom_path = os.path.join(cls.tmp, "syn.nes")
        with open(cls.rom_path, "wb") as f:
            f.write(rom_bytes)

        # Normal baseline movie: Start, then 10 Right steps (reaches win mode 2)
        cls.base_pad = os.path.join(cls.tmp, "base.step.pad")
        with open(cls.base_pad, "w") as f:
            f.write("........|........\n")
            f.write("....T...|........\n")
            for _ in range(12):
                f.write("R.......|........\n")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _run(self, *args):
        return subprocess.run(
            [self.bin, *args],
            check=True,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )

    def test_baseline_and_seen_collection(self):
        seen_file = os.path.join(self.tmp, "seen.txt")
        res = self._run(
            "baseline", self.rom_path,
            "--collect", "0010,0015",
            "--write-seen", seen_file,
            "--max-of", "0013,0015",
            self.base_pad,
        )
        self.assertIn("runs=1 total_steps=14", res.stdout)
        self.assertIn("global_sp=[$FC,$FF]", res.stdout)
        self.assertIn("seen $0010: 00,01,02", res.stdout)
        self.assertIn("seen $0015: 00", res.stdout)
        with open(seen_file) as f:
            txt = f.read()
        self.assertIn("0010:00,01,02", txt)

    def test_replay_detectors_and_write_pc_attribution(self):
        # Craft a pad that hits unseen mode ($09), pos limit (+10), counter bound ($15 > 2),
        # and all-nonzero ($20..$22), plus separate pads for unofficial op, PC OOB, SP range.
        seen_file = os.path.join(self.tmp, "seen2.txt")
        with open(seen_file, "w") as f:
            f.write("0010:00,01,02\n")

        # 1. Pos limit (+10 via L+R) + counter bound ($15 > 2 via U+D) + unseen mode ($09 via S+B)
        pad1 = os.path.join(self.tmp, "trig1.step.pad")
        with open(pad1, "w") as f:
            f.write("....T...|........\n")  # step 0: mode 0->1
            f.write("RL......|........\n")  # step 1: pos +10
            f.write("........|.......A\n")  # step 2: $20..$22 all non-zero
            f.write("..DU....|........\n")  # step 3: $15=1
            f.write("..DU....|........\n")  # step 4: $15=2
            f.write("..DU....|........\n")  # step 5: $15=3 (>2)
            f.write(".....SB.|........\n")  # step 6: mode -> $09 (unseen)
        res = self._run(
            "replay", self.rom_path, pad1,
            "--seen-file", seen_file,
            "--watch-pos", "0012:0013:3:3@BOTH:0010=01",
            "--watch-max", "0015:02",
            "--watch-all-nz", "0020:3",
        )
        self.assertIn("step=1 kind=pos_limit", res.stdout)
        self.assertIn(f"${self.labels['jump_pos_pc']:04X}:$0013", res.stdout)
        self.assertIn("step=2 kind=all_nonzero", res.stdout)
        self.assertIn(f"${self.labels['fill_nz_pc']:04X}:$0020", res.stdout)
        self.assertIn("step=5 kind=bound_max", res.stdout)
        self.assertIn(f"${self.labels['inc_cnt_pc']:04X}:$0015", res.stdout)
        self.assertIn("step=6 kind=unseen_val", res.stdout)
        self.assertIn(f"${self.labels['unseen_mode_pc']:04X}:$0010", res.stdout)

        # 2. Unofficial opcode (P2=$FF)
        pad_unoff = os.path.join(self.tmp, "unoff.step.pad")
        with open(pad_unoff, "w") as f:
            f.write("....T...|........\n")
            f.write("........|RLDUTSBA\n")
        res_u = self._run("replay", self.rom_path, pad_unoff)
        self.assertIn("kind=unofficial_op", res_u.stdout)
        self.assertIn(f"err_pc=${self.labels['unoff_pc']:04X}", res_u.stdout)

        # 3. PC left cartridge (P2=$FE)
        pad_oob = os.path.join(self.tmp, "oob.step.pad")
        with open(pad_oob, "w") as f:
            f.write("....T...|........\n")
            f.write("........|RLDUTSB.\n")
        res_o = self._run("replay", self.rom_path, pad_oob)
        self.assertIn("kind=pc_left_rom", res_o.stdout)

        # 4. SP out of range (P2=$FD drops SP to $EA < $F0)
        pad_sp = os.path.join(self.tmp, "sp.step.pad")
        with open(pad_sp, "w") as f:
            f.write("....T...|........\n")
            f.write("........|RLDUTS.A\n")
        res_sp = self._run("replay", self.rom_path, pad_sp, "--sp-min", "F0", "--sp-max", "FF")
        self.assertIn("kind=sp_range", res_sp.stdout)

    def test_beam_finds_fast_win_and_counter_overflow(self):
        out_dir = os.path.join(self.tmp, "beam_out")
        best_pad = os.path.join(self.tmp, "beam_best.step.pad")
        res = self._run(
            "beam", self.rom_path,
            "--base-pad", self.base_pad,
            "--start-step", "2",
            "--horizon", "5",
            "--width", "32",
            "--threads", "2",
            "--inputs", "lr_focus",
            "--obj", "max:0015:1000",
            "--watch-max", "0015:02",
            "--out-dir", out_dir,
            "--save-best", best_pad,
        )
        self.assertIn("BEAM_HIT #1", res.stdout)
        self.assertIn("kind=bound_max addr=$0015", res.stdout)
        self.assertTrue(os.path.exists(best_pad))
        # Replay saved witness from power-on and verify $0015 > 2 triggers!
        rep = self._run("replay", self.rom_path, best_pad, "--watch-max", "0015:02")
        self.assertIn("REPLAY_HIT", rep.stdout)

    def test_fuzz_discovers_all_detector_classes(self):
        seen_file = os.path.join(self.tmp, "seen_fuzz.txt")
        with open(seen_file, "w") as f:
            f.write("0010:00,01,02\n")
        out_dir = os.path.join(self.tmp, "fuzz_out")
        res = self._run(
            "fuzz", self.rom_path,
            "--threads", "2",
            "--steps", "120000",
            "--horizon", "12",
            "--stride", "1",
            "--mode", "uniform",
            "--p2-prob", "1.0",
            "--rng-seed", "42",
            "--sp-min", "F0", "--sp-max", "FF",
            "--seen-file", seen_file,
            "--watch-pos", "0012:0013:3:3@BOTH:0010=01",
            "--watch-max", "0015:02",
            "--watch-all-nz", "0020:3",
            "--out-dir", out_dir,
            self.base_pad,
        )
        self.assertIn("fuzz_done:", res.stdout)
        hits_path = os.path.join(out_dir, "hits.jsonl")
        self.assertTrue(os.path.exists(hits_path))
        with open(hits_path) as f:
            hits = [json.loads(line) for line in f if line.strip()]
        kinds = {h["kind"] for h in hits}
        for expected in ("unofficial_op", "pc_left_rom", "sp_range", "unseen_val", "pos_limit", "all_nonzero"):
            self.assertIn(expected, kinds, f"missing detector kind {expected}, got {kinds}")

        # Verify at least one saved witness replays cleanly from power-on
        witnesses = [h for h in hits if h["kind"] == "unseen_val" and h["file"]]
        self.assertTrue(witnesses)
        wfile = os.path.join(out_dir, witnesses[0]["file"])
        rep = self._run("replay", self.rom_path, wfile, "--seen-file", seen_file)
        self.assertIn("REPLAY_HIT", rep.stdout)


if __name__ == "__main__":
    unittest.main()
