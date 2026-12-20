"""Tests for tools/lift/attack on synthetic NROM-128 images built via tests/harness.py.

All RAM and ROM addresses in this file ($0000..$0210, $C000..$FFFF) belong solely
to the minimal synthetic test programs assembled below (not to any real game).

Constructs a minimal synthetic NROM-128 program whose NMI handler responds to both
controllers and includes deterministic triggers for every detector class:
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

    def test_theorem_r1_safety_detectors(self):
        """The four parts of Theorem R1's safety check, the two events L models, and negative controls."""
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
        emit(0x78, 0xD8)                # SEI; CLD
        emit(0xA2, 0xFF, 0x9A)          # LDX #$FF; TXS
        label("vwait1")
        emit(0x2C, 0x02, 0x20)          # BIT $2002
        branch(0x10, "vwait1")
        label("vwait2")
        emit(0x2C, 0x02, 0x20)
        branch(0x10, "vwait2")
        emit(0xA9, 0x80, 0x8D, 0x00, 0x20)  # enable NMI
        label("idle")
        jmp_abs(0x4C, "idle")

        # --- IRQ/BRK handler (pops 3 bytes and jumps to nmi_done cleanly) ---
        label("irq_handler")
        emit(0x68, 0x68, 0x68)          # PLA; PLA; PLA
        jmp_abs(0x4C, "nmi_done")

        # --- NMI handler ---
        label("nmi")
        # Read P1 before disabling NMI ONLY if needed? Standard: disable NMI first except case $0E
        # Read P1 into $0000 via $4016 (MSB-first so $0000 == bit-reversed or use LSB-first: ROR!)
        # Actually shift LSB-first into $0000 using LSR $4016? No, LDA $4016; LSR A; ROR $00!
        emit(0xA9, 0x01, 0x8D, 0x16, 0x40)
        emit(0xA9, 0x00, 0x8D, 0x16, 0x40)
        emit(0xA2, 0x08)
        label("rdp1")
        emit(0xAD, 0x16, 0x40, 0x4A, 0x66, 0x00)  # LDA $4016; LSR A; ROR $00 -> $00 == exact pad1 byte!
        emit(0xCA)
        branch(0xD0, "rdp1")

        # Case $0E: read $2002 BEFORE disabling NMI, then disable+enable without $2002 between
        emit(0xA5, 0x00, 0xC9, 0x0E)
        branch(0xD0, "std_dis")
        emit(0xAD, 0x02, 0x20)          # LDA $2002 (clears vblank before disable)
        emit(0xA9, 0x00, 0x8D, 0x00, 0x20)  # disable NMI
        emit(0xA9, 0x80, 0x8D, 0x00, 0x20)  # enable NMI (no $2002 between dis & en!)
        emit(0x40)

        label("std_dis")
        emit(0xA9, 0x00, 0x8D, 0x00, 0x20)  # disable NMI

        # Case $0D: enable NMI immediately without reading $2002 (vblank still set -> both no_2002 & nest)
        emit(0xA5, 0x00, 0xC9, 0x0D)
        branch(0xD0, "do_2002")
        emit(0xA9, 0x80, 0x8D, 0x00, 0x20)
        emit(0x40)

        label("do_2002")
        emit(0xAD, 0x02, 0x20)          # LDA $2002 (valid clear between disable and enable)

        # Dispatch on $0000
        def on_val(v, lbl):
            emit(0xA5, 0x00, 0xC9, v)
            emit(0xD0, 0x03)
            jmp_abs(0x4C, lbl)

        on_val(0x01, "c_pc_fffe")
        on_val(0x02, "c_pc_4000")
        on_val(0x03, "c_cli_sei")
        on_val(0x04, "c_plp_clear")
        on_val(0x05, "c_rti_clear")
        on_val(0x06, "c_brk")
        on_val(0x07, "c_rmw_abs")
        on_val(0x08, "c_rmw_abx")
        on_val(0x09, "c_rmw_4017_ok")
        on_val(0x0A, "c_dmc_on")
        on_val(0x0B, "c_dmc_off_ok")
        on_val(0x0C, "c_nmi_nest")
        jmp_abs(0x4C, "nmi_done")

        label("c_pc_fffe")
        emit(0x4C, 0xFE, 0xFF)          # JMP $FFFE (> $FFFD)

        label("c_pc_4000")
        emit(0x4C, 0x00, 0x40)          # JMP $4000 (< $8000)

        label("c_cli_sei")
        emit(0x58, 0x78)                # CLI; SEI (transient I=0!)
        jmp_abs(0x4C, "nmi_done")

        label("c_plp_clear")
        emit(0xA9, 0x00, 0x48, 0x28, 0x78)  # LDA #$00; PHA; PLP; SEI
        jmp_abs(0x4C, "nmi_done")

        label("c_rti_clear")
        # Clear bit 2 (I) of saved P at $0100 + S + 1 (since NMI pushed PCH, PCL, P)
        emit(0xBA, 0xBD, 0x01, 0x01, 0x29, 0xFB, 0x9D, 0x01, 0x01)
        jmp_abs(0x4C, "nmi_done")

        label("c_brk")
        emit(0x00, 0xEA)                # BRK; NOP

        label("c_rmw_abs")
        emit(0xEE, 0x16, 0x40)          # INC $4016
        jmp_abs(0x4C, "nmi_done")

        label("c_rmw_abx")
        emit(0xA2, 0x06, 0x3E, 0x10, 0x40)  # LDX #$06; ROL $4010,X -> $4016
        jmp_abs(0x4C, "nmi_done")

        label("c_rmw_4017_ok")
        emit(0xA2, 0x07, 0x3E, 0x10, 0x40)  # LDX #$07; ROL $4010,X -> $4017 (allowed)
        jmp_abs(0x4C, "nmi_done")

        label("c_dmc_on")
        emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)  # STA $4015 with bit 4 set
        jmp_abs(0x4C, "nmi_done")

        label("c_dmc_off_ok")
        emit(0xA9, 0x0F, 0x8D, 0x15, 0x40)  # STA $4015 with bit 4 clear (allowed)
        jmp_abs(0x4C, "nmi_done")

        label("c_nmi_nest")
        emit(0xA9, 0x80, 0x8D, 0x00, 0x20)  # enable NMI
        emit(0xEA)                          # NOP while NMI enabled inside handler!
        emit(0x40)                          # RTI

        label("nmi_done")
        emit(0xA9, 0x80, 0x8D, 0x00, 0x20)
        emit(0x40)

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
        for vec_off, name in ((0x3FFA, "nmi"), (0x3FFC, "reset"), (0x3FFE, "irq_handler")):
            addr = labels[name]
            prg[vec_off] = addr & 0xFF
            prg[vec_off + 1] = (addr >> 8) & 0xFF

        srom_path = os.path.join(self.tmp, "safety.nes")
        with open(srom_path, "wb") as f:
            f.write(ines(bytes(prg), bytes(8192)))

        def pad_byte_str(v):
            ch = "RLDUTSBA"
            bits = [0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01]
            return "".join(ch[i] if (v & bits[i]) else "." for i in range(8))

        def run_case(val):
            p = os.path.join(self.tmp, f"s_{val:02x}.step.pad")
            with open(p, "w") as f:
                f.write(f"{pad_byte_str(val)}|........\n")
            return self._run("replay", srom_path, p).stdout

        # Check 1: PC outside $8000..$FFFD
        out = run_case(0x01)
        self.assertIn("kind=pc_left_rom", out)
        self.assertIn("pc_outside_8000_fffd=1", out)
        out = run_case(0x02)
        self.assertIn("kind=pc_left_rom", out)
        self.assertIn("pc_outside_8000_fffd=1", out)

        # Check 2: I flag clear (CLI, PLP, and post-RTI)
        for v in (0x03, 0x04, 0x05):
            out = run_case(v)
            self.assertIn("kind=i_flag_clear", out, f"case {v:02x}: {out}")
            self.assertIn("i_flag_clear=1", out, f"case {v:02x}: {out}")

        # Check 3: BRK executed
        out = run_case(0x06)
        self.assertIn("kind=brk_exec", out)
        self.assertIn("brk_exec=1", out)

        # Check 4: RMW $4016 (abs and abs,X) + negative control ($4017)
        for v in (0x07, 0x08):
            out = run_case(v)
            self.assertIn("kind=rmw_4016", out, f"case {v:02x}: {out}")
            self.assertIn("rmw_4016=1", out, f"case {v:02x}: {out}")
        out = run_case(0x09)
        self.assertIn("hits=0", out)
        self.assertIn("rmw_4016=0", out)

        # Check 5: $4015 bit 4 set + negative control (bit 4 clear)
        out = run_case(0x0A)
        self.assertIn("kind=dmc_start", out)
        self.assertIn("dmc_start=1", out)
        out = run_case(0x0B)
        self.assertIn("hits=0", out)
        self.assertIn("dmc_start=0", out)

        # Check 6: NMI nesting & missing $2002 read between disable and enable
        out = run_case(0x0C)
        self.assertIn("kind=nmi_nest", out)
        self.assertIn("nmi_nest=1", out)
        out = run_case(0x0D)
        self.assertIn("nmi_no_2002=1", out)
        self.assertIn("nmi_nest=1", out)
        out = run_case(0x0E)
        self.assertIn("kind=nmi_no_2002", out)
        self.assertIn("nmi_no_2002=1", out)
        self.assertIn("nmi_nest=0", out)

    def test_novelty_and_oracles(self):
        """Coverage-guided novelty detector, damage measures, and memory-safety/R1 oracles.

        Assembles a synthetic NROM-128 image at $C000..$FFFF; all RAM/ROM addresses
        below ($0000..$0210, $C000..$FFFF) are synthetic test-program addresses.
        """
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

        def lda_lo(name):
            emit(0xA9)
            fixups.append(("lo", len(code), name))
            emit(0)

        def lda_hi(name):
            emit(0xA9)
            fixups.append(("hi", len(code), name))
            emit(0)

        # --- RESET ---
        label("reset")
        emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)
        label("vw1")
        emit(0x2C, 0x02, 0x20)
        branch(0x10, "vw1")
        label("vw2")
        emit(0x2C, 0x02, 0x20)
        branch(0x10, "vw2")
        emit(0xA9, 0x80, 0x8D, 0x00, 0x20)
        label("idle")
        jmp_abs(0x4C, "idle")

        # --- IRQ/BRK handler ---
        label("irq_h")
        emit(0x68, 0x68, 0x68)
        jmp_abs(0x4C, "nmi_end")

        # --- Subroutines & dispatch targets ---
        label("sub_ok")
        emit(0x60)  # RTS matching JSR

        label("disp_t0")
        jmp_abs(0x4C, "after_disp")

        label("disp_t1")
        jmp_abs(0x4C, "after_disp")

        label("rogue_ret_target")
        jmp_abs(0x4C, "nmi_end")

        # --- NMI handler ---
        label("nmi")
        emit(0xA9, 0x00, 0x8D, 0x00, 0x20)
        emit(0x2C, 0x02, 0x20)

        # Read P1 into $00
        emit(0xA9, 0x01, 0x8D, 0x16, 0x40)
        emit(0xA9, 0x00, 0x8D, 0x16, 0x40)
        emit(0xA2, 0x08)
        label("rdp")
        emit(0xAD, 0x16, 0x40, 0x4A, 0x66, 0x00)
        emit(0xCA)
        branch(0xD0, "rdp")

        # Baseline normal behavior (always runs on corpus P1=$00)
        emit(0xA9, 0x01)
        label("legit_watch_pc")
        emit(0x85, 0x20)                    # legitimate corpus writer to watched byte $0020
        emit(0xA2, 0x00, 0xA9, 0xAA)
        label("buf_wr_pc")
        emit(0x9D, 0x00, 0x02)              # STA $0200,X (corpus X=0 -> $0200)
        jmp_abs(0x20, "sub_ok")             # JSR sub_ok (matched RTS)
        lda_lo("disp_t0")
        emit(0x85, 0x30)
        lda_hi("disp_t0")
        emit(0x85, 0x31)
        emit(0xA0, 0x00)
        emit(0x6C, 0x30, 0x00)              # JMP ($0030) -> disp_t0 with Y=0
        label("after_disp")

        def on_p1(v, lbl):
            emit(0xA5, 0x00, 0xC9, v)
            emit(0xD0, 0x03)
            jmp_abs(0x4C, lbl)

        on_p1(0x80, "do_novel")
        on_p1(0x40, "do_page1_below_sp")
        on_p1(0x10, "do_bad_ret")
        on_p1(0x08, "do_novel_watch")
        on_p1(0x01, "do_i_clear")
        on_p1(0x02, "do_brk")
        on_p1(0x04, "do_rmw4016")
        on_p1(0x03, "do_pc_oob")
        jmp_abs(0x4C, "nmi_end")

        # 1. Novel write, extended indexed range, new dispatch target/index, measures
        label("do_novel")
        emit(0xA9, 0x05, 0x85, 0x10)        # measure_max $0010 = $05
        emit(0xA9, 0x3A, 0x85, 0x11)        # measure_values $0011 = $3A
        emit(0xA2, 0x10, 0xA9, 0xBB)
        label("buf_wr_ext_pc")
        emit(0x9D, 0x00, 0x02)              # STA $0200,X at X=$10 -> $0210 (write-hi & range ext)
        lda_lo("disp_t1")
        emit(0x85, 0x30)
        lda_hi("disp_t1")
        emit(0x85, 0x31)
        emit(0xA0, 0x02)
        emit(0x6C, 0x30, 0x00)              # JMP ($0030) -> disp_t1 with Y=2
        jmp_abs(0x4C, "nmi_end")

        # 2. Non-push write into page 1 below stack pointer ($0120 while SP=$FC)
        label("do_page1_below_sp")
        emit(0xA9, 0x77)
        label("page1_wr_pc")
        emit(0x8D, 0x20, 0x01)              # STA $0120
        jmp_abs(0x4C, "nmi_end")

        # 3. Bad return address popped by RTS (pushed via PHA;PHA, no JSR)
        label("do_bad_ret")
        lda_hi("rogue_ret_target")
        emit(0x48)                          # PHA (hi)
        lda_lo("rogue_ret_target")
        emit(0x38, 0xE9, 0x01, 0x48)        # SEC; SBC #$01; PHA (lo-1)
        emit(0x60)                          # RTS -> rogue_ret_target (unpushed by JSR!)

        # 4. Watched byte $0020 written by a writer PC outside corpus
        label("do_novel_watch")
        emit(0xA9, 0x99)
        label("rogue_watch_pc")
        emit(0x85, 0x20)                    # STA $0020 from novel PC!
        jmp_abs(0x4C, "nmi_end")

        # 5. Theorem R1's 4 conditions
        label("do_i_clear")
        emit(0x58, 0x78)                    # CLI; SEI
        jmp_abs(0x4C, "nmi_end")

        label("do_brk")
        emit(0x00, 0xEA)

        label("do_rmw4016")
        emit(0xEE, 0x16, 0x40)              # INC $4016
        jmp_abs(0x4C, "nmi_end")

        label("do_pc_oob")
        emit(0x4C, 0xFE, 0xFF)              # JMP $FFFE

        label("nmi_end")
        emit(0xA9, 0x80, 0x8D, 0x00, 0x20)
        emit(0x40)

        for kind, pos, name in fixups:
            target = labels[name]
            if kind == "abs":
                code[pos] = target & 0xFF
                code[pos + 1] = (target >> 8) & 0xFF
            elif kind == "lo":
                code[pos] = target & 0xFF
            elif kind == "hi":
                code[pos] = (target >> 8) & 0xFF
            else:
                rel = target - (0xC000 + pos + 1)
                assert -128 <= rel <= 127, f"branch out of range: {name} ({rel})"
                code[pos] = rel & 0xFF

        prg = bytearray(16384)
        prg[:len(code)] = code
        for vec_off, name in ((0x3FFA, "nmi"), (0x3FFC, "reset"), (0x3FFE, "irq_h")):
            addr = labels[name]
            prg[vec_off] = addr & 0xFF
            prg[vec_off + 1] = (addr >> 8) & 0xFF

        nrom_path = os.path.join(self.tmp, "novel.nes")
        with open(nrom_path, "wb") as f:
            f.write(ines(bytes(prg), bytes(8192)))

        corpus_pad = os.path.join(self.tmp, "novel_corpus.step.pad")
        with open(corpus_pad, "w") as f:
            for _ in range(5):
                f.write("........|........\n")

        watch_file = os.path.join(self.tmp, "watch_bytes.txt")
        with open(watch_file, "w") as f:
            f.write("# Watched byte\n0020\n")

        out_dir = os.path.join(self.tmp, "novel_out")
        res = self._run(
            "novel",
            "--rom", nrom_path,
            "--corpus", corpus_pad,
            "--seed-poweron",
            "--watch-novel-file", watch_file,
            "--measure-max", "0010",
            "--measure-values", "0011",
            "--measure-write-hi", f"buf:{labels['buf_wr_pc']:04X},{labels['buf_wr_ext_pc']:04X}",
            "--target-range", "020E:0212",
            "--threads", "2",
            "--steps", "40000",
            "--horizon", "8",
            "--rng-seed", "7",
            "--out-dir", out_dir,
        )
        out = res.stdout

        # Novelty & measures triggered beyond corpus
        self.assertIn("corpus_done: runs=1 steps=5", out)
        self.assertIn("final measure_max addr=$0010 max=$05", out)
        self.assertIn("3A@", out)
        self.assertIn("final measure_write_hi name=buf max_addr=$0210", out)
        self.assertNotIn("new_pairs=0 ", out)
        self.assertNotIn("range_exts=0 ", out)
        self.assertNotIn("disp_targets=0 ", out)

        # Every required oracle fired and produced witnesses
        for kind in (
            "page1_nonpush",
            "bad_ret_addr",
            "novel_watch_write",
            "r1_i_clear",
            "r1_brk",
            "r1_rmw_4016",
            "r1_pc_range",
        ):
            self.assertIn(f"ORACLE_HIT kind={kind}", out, f"missing oracle {kind} in:\n{out}")

        # Verify the novel_watch_write hit attributes the rogue PC (not the corpus writer)
        self.assertIn(f"ORACLE_HIT kind=novel_watch_write", out)
        self.assertIn(f"pc=${labels['rogue_watch_pc']:04X} addr=$0020", out)
        self.assertIn(f"pc=${labels['page1_wr_pc']:04X} addr=$0120", out)
        self.assertTrue(os.path.exists(os.path.join(out_dir, "novel_summary.txt")))


if __name__ == "__main__":
    unittest.main()
