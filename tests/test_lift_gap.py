"""Tests for tools/lift/gap on a synthetic NROM image from tests/harness.py.

Constructs a minimal NROM game whose NMI handler has:
  - a 5-step grid counter ($0011: 4,3,2,1,0,4,...) that gates a countdown
    timer ($0014) controlling a mode transition (mode 1 loading -> mode 2 play),
  - a mode byte ($0010: 0=title, 1=loading, 2=play, 3=victory),
  - a 16-bit position ($0012:$0013) that advances by at most +3 per step
    (+3 with Right+B, +2 with Right, -1 with Left, 0 otherwise) during mode 2.

Verifies that `lift-gap` recovers the exact constructed decision-step counts,
dead-step counts, window maxima, write-site PCs, beam-search attack maximum,
and title-screen pre-Start counter phase dependence.
"""
import csv
import gzip
import os
import shutil
import subprocess
import tempfile
import unittest

from harness import ines, need_c

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GAP_DIR = os.path.join(ROOT, "tools", "lift", "gap")


def _build_synthetic_rom():
    """Assemble a small NROM-128 image at $C000-$FFFF (mirrored at $8000).

    RAM layout:
      $0000: temp joypad accumulator (dead store each NMI)
      $0010: mode (0=title, 1=loading, 2=play, 3=victory)
      $0011: 5-step grid counter (counts 4,3,2,1,0,4,...)
      $0012: position high byte
      $0013: position low byte
      $0014: loading timer (decremented only when $0011 wraps 0->4)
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

    # --- RESET ($C000) ---
    label("reset")
    emit(0x78, 0xD8)              # SEI; CLD
    emit(0xA2, 0xFF, 0x9A)        # LDX #$FF; TXS
    emit(0xA9, 0x00)              # LDA #$00
    emit(0x85, 0x10)              # STA $10 (mode = 0)
    emit(0x85, 0x12)              # STA $12 (pos_hi = 0)
    emit(0x85, 0x13)              # STA $13 (pos_lo = 0)
    emit(0x85, 0x14)              # STA $14 (load_timer = 0)
    emit(0xA9, 0x04, 0x85, 0x11)  # LDA #$04; STA $11 (5-step counter = 4)

    # Wait two $2002 vblank polls
    label("vwait1")
    emit(0x2C, 0x02, 0x20)        # BIT $2002
    branch(0x10, "vwait1")        # BPL vwait1
    label("vwait2")
    emit(0x2C, 0x02, 0x20)        # BIT $2002
    branch(0x10, "vwait2")        # BPL vwait2

    # Enable NMI and enter idle loop
    emit(0xA9, 0x80, 0x8D, 0x00, 0x20)  # LDA #$80; STA $2000
    label("idle")
    jmp_abs(0x4C, "idle")               # JMP idle

    # --- NMI HANDLER ---
    label("nmi")
    # Disable NMI, read $2002
    emit(0xA9, 0x00, 0x8D, 0x00, 0x20)  # LDA #$00; STA $2000
    emit(0x2C, 0x02, 0x20)              # BIT $2002

    # Read controller 1 into $00 (bit order after 8 LSR/ROR: bit0=A..bit3=Start..bit7=Right)
    # Standard shift order: read 0=A, 1=B, 2=Sel, 3=Start, 4=U, 5=D, 6=L, 7=R.
    # ROR into $00 puts read 0 into bit 0 and read 7 into bit 7!
    emit(0xA9, 0x01, 0x8D, 0x16, 0x40)  # LDA #$01; STA $4016
    emit(0xA9, 0x00, 0x8D, 0x16, 0x40)  # LDA #$00; STA $4016
    emit(0x85, 0x00)                    # STA $00 (overwrite before read -> dead store!)
    emit(0xA2, 0x08)                    # LDX #$08
    label("joy_loop")
    emit(0xAD, 0x16, 0x40)              # LDA $4016
    emit(0x4A)                          # LSR A (bit 0 -> C)
    emit(0x66, 0x00)                    # ROR $00
    emit(0xCA)                          # DEX
    branch(0xD0, "joy_loop")            # BNE joy_loop

    # Step 5-step grid counter ($11: 4->3->2->1->0->4)
    emit(0xC6, 0x11)                    # DEC $11
    branch(0x10, "no_wrap")             # BPL no_wrap
    emit(0xA9, 0x04, 0x85, 0x11)        # LDA #$04; STA $11
    emit(0xA5, 0x14)                    # LDA $14
    branch(0xF0, "no_wrap")             # BEQ no_wrap
    emit(0xC6, 0x14)                    # DEC $14
    label("no_wrap")

    # Dispatch on mode ($10)
    emit(0xA5, 0x10)                    # LDA $10
    branch(0xF0, "mode0")               # BEQ mode0
    emit(0xC9, 0x01)                    # CMP #$01
    branch(0xF0, "mode1")               # BEQ mode1
    emit(0xC9, 0x02)                    # CMP #$02
    branch(0xF0, "mode2")               # BEQ mode2
    jmp_abs(0x4C, "nmi_done")           # mode 3 (victory): dead!

    # Mode 0 (title): Start (bit 3 = $08) enters loading mode ($10=1, $14=2)
    label("mode0")
    emit(0xA5, 0x00, 0x29, 0x08)        # LDA $00; AND #$08
    branch(0xF0, "nmi_done_j")          # BEQ nmi_done
    emit(0xA9, 0x01, 0x85, 0x10)        # LDA #$01; STA $10
    emit(0xA9, 0x02, 0x85, 0x14)        # LDA #$02; STA $14
    label("nmi_done_j")
    jmp_abs(0x4C, "nmi_done")

    # Mode 1 (loading): wait for $14 == 0, ignore controller
    label("mode1")
    emit(0xA5, 0x14)                    # LDA $14
    branch(0xD0, "nmi_done_j")          # BNE nmi_done
    emit(0xA9, 0x02, 0x85, 0x10)        # LDA #$02; STA $10
    jmp_abs(0x4C, "nmi_done")

    # Mode 2 (play): Right ($80) -> +2 (or +3 if B=$02 held); else Left ($40) -> -1 (clamped at 0)
    label("mode2")
    emit(0xA5, 0x00, 0x29, 0x80)        # LDA $00; AND #$80 (Right)
    branch(0xF0, "chk_left")            # BEQ chk_left
    emit(0xA5, 0x00, 0x29, 0x02)        # LDA $00; AND #$02 (B)
    branch(0xF0, "add2")                # BEQ add2
    emit(0xA9, 0x03)                    # LDA #$03
    branch(0xD0, "do_add")              # BNE do_add
    label("add2")
    emit(0xA9, 0x02)                    # LDA #$02
    label("do_add")
    emit(0x18, 0x65, 0x13)              # CLC; ADC $13
    label("write_pos_lo_inc")
    emit(0x85, 0x13)                    # STA $13
    branch(0x90, "chk_win")             # BCC chk_win
    emit(0xE6, 0x12)                    # INC $12
    jmp_abs(0x4C, "chk_win")

    label("chk_left")
    emit(0xA5, 0x00, 0x29, 0x40)        # LDA $00; AND #$40 (Left)
    branch(0xF0, "nmi_done")            # BEQ nmi_done
    emit(0xA5, 0x13, 0x05, 0x12)        # LDA $13; ORA $12
    branch(0xF0, "nmi_done")            # BEQ nmi_done (already 0)
    emit(0xA5, 0x13)                    # LDA $13
    branch(0xD0, "dec_lo")              # BNE dec_lo
    emit(0xC6, 0x12)                    # DEC $12
    label("dec_lo")
    emit(0xC6, 0x13)                    # DEC $13
    jmp_abs(0x4C, "nmi_done")

    label("chk_win")
    emit(0xA5, 0x12)                    # LDA $12
    branch(0xD0, "set_win")             # BNE set_win
    emit(0xA5, 0x13, 0xC9, 0x1E)        # LDA $13; CMP #30
    branch(0x90, "nmi_done")            # BCC nmi_done
    label("set_win")
    emit(0xA9, 0x03, 0x85, 0x10)        # LDA #$03; STA $10

    label("nmi_done")
    emit(0xA9, 0x80, 0x8D, 0x00, 0x20)  # LDA #$80; STA $2000
    emit(0x40)                          # RTI

    # Resolve fixups
    for kind, pos, name in fixups:
        target = labels[name]
        if kind == "abs":
            code[pos] = target & 0xFF
            code[pos + 1] = (target >> 8) & 0xFF
        else:
            delta = target - (0xC000 + pos + 1)
            assert -128 <= delta <= 127, f"branch out of range to {name}: {delta}"
            code[pos] = delta & 0xFF

    # Build 16 KiB PRG bank with vectors at $FFFA-$FFFF
    prg = bytearray([0xEA] * 16384)
    prg[: len(code)] = code
    nmi_pc = labels["nmi"]
    rst_pc = labels["reset"]
    prg[0x3FFA] = nmi_pc & 0xFF
    prg[0x3FFB] = (nmi_pc >> 8) & 0xFF
    prg[0x3FFC] = rst_pc & 0xFF
    prg[0x3FFD] = (rst_pc >> 8) & 0xFF
    prg[0x3FFE] = rst_pc & 0xFF
    prg[0x3FFF] = (rst_pc >> 8) & 0xFF

    return ines(prg), labels


class LiftGapSyntheticTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        need_c()
        cls.tmpdir = tempfile.mkdtemp(prefix="ratnes_gap_test_")
        cls.bin_path = os.path.join(cls.tmpdir, "lift-gap")
        probe = os.path.join(cls.tmpdir, "probe_z.c")
        with open(probe, "w") as f:
            f.write("#include <zlib.h>\nint main(void) { return 0; }\n")
        has_zlib = subprocess.run(
            ["cc", "-fsyntax-only", probe], capture_output=True
        ).returncode == 0
        cflags = ["-O2", "-Wall", "-Wextra", "-Werror=implicit-function-declaration", "-std=c11"]
        libs = ["-lm", "-pthread"]
        if has_zlib:
            libs.insert(0, "-lz")
        else:
            cflags.append("-DGAP_NO_ZLIB")
        subprocess.check_call(
            [
                "cc", *cflags,
                "-I", os.path.join(ROOT, "tools", "lift", "abs"),
                os.path.join(GAP_DIR, "lifted.c"),
                os.path.join(GAP_DIR, "io.c"),
                os.path.join(GAP_DIR, "phi.c"),
                os.path.join(GAP_DIR, "phi_check.c"),
                os.path.join(GAP_DIR, "members.c"),
                os.path.join(ROOT, "tools", "lift", "abs", "rom.c"),
                os.path.join(ROOT, "tools", "lift", "abs", "step.c"),
                os.path.join(GAP_DIR, "main.c"),
                *libs,
                "-o", cls.bin_path,
            ]
        )
        cls.checker_path = os.path.join(cls.tmpdir, "lift_abs_check")
        subprocess.check_call(
            [
                "cc", "-O2", "-Wall", "-Wextra", "-Werror=implicit-function-declaration", "-std=c11",
                "-I", os.path.join(ROOT, "tools", "lift", "abs"),
                os.path.join(ROOT, "tools", "lift", "abs", "cert_check.c"),
                os.path.join(ROOT, "tools", "lift", "abs", "rom.c"),
                os.path.join(ROOT, "tools", "lift", "abs", "step.c"),
                "-pthread",
                "-o", cls.checker_path,
            ]
        )
        rom_bytes, cls.labels = _build_synthetic_rom()
        cls.rom_path = os.path.join(cls.tmpdir, "synth.nes")
        with open(cls.rom_path, "wb") as f:
            f.write(rom_bytes)

        # Build a 30-step movie:
        #   steps 0..1: idle on title (mode 0)
        #   step 2: press Start (enters mode 1 with $14=2; $11 goes 4->3->2->1 on step 2)
        #   steps 3..10: loading (mode 1):
        #     step 3: $11=0; step 4: wrap -> $11=4, $14=1;
        #     steps 5..8: $11=3,2,1,0; step 9: wrap -> $11=4, $14=0 -> sets mode=2!
        #     Wait: mode 1 checks $14==0 on step 9 (sets mode=2 at end of step 9)!
        #     So steps 3..9 (7 steps!) are loading (dead!).
        #   steps 10..19: play (mode 2) holding Right+B (+3/step -> reaches 30 at step 19, sets mode=3!)
        #   steps 20..24: victory (mode 3, dead!)
        cls.pad_path = os.path.join(cls.tmpdir, "run.step.pad")
        lines = []
        for s in range(25):
            if s == 2:
                lines.append("....T...|........\n")
            elif 10 <= s <= 19:
                lines.append("R.....B.|........\n")
            else:
                lines.append("........|........\n")
        with open(cls.pad_path, "w") as f:
            f.writelines(lines)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def test_decisions_counts_and_dead_steps(self):
        out = subprocess.check_output(
            [self.bin_path, "decisions", self.rom_path, "--step-pad", self.pad_path, "--live", "--both", "--threads", "2"],
            text=True,
        )
        rows = list(csv.DictReader(out.splitlines()))
        self.assertEqual(len(rows), 25)

        # Steps 0..2 (title): exactly 2 distinct successors (Start vs non-Start), P2 ignored
        for s in range(0, 3):
            self.assertEqual(int(rows[s]["p1_distinct"]), 2, f"step {s}")
            self.assertEqual(int(rows[s]["p2_distinct"]), 1, f"step {s}")
            self.assertEqual(rows[s]["p1_eff_mask"], "08", f"step {s}")

        # Steps 3..9 (loading, gated by 5-step counter): ALL 7 steps are DEAD (distinct == 1)
        for s in range(3, 10):
            self.assertEqual(int(rows[s]["p1_distinct"]), 1, f"loading step {s} should be dead")
            self.assertEqual(int(rows[s]["p2_distinct"]), 1, f"loading step {s}")

        # Step 10 (play at pos=0): Left is clamped at 0 -> 3 distinct outcomes (0, +2, +3)
        self.assertEqual(int(rows[10]["p1_distinct"]), 3)
        # Steps 11..18 (mid-play at pos>0): 4 distinct outcomes (-1, 0, +2, +3)
        for s in range(11, 19):
            self.assertEqual(int(rows[s]["p1_distinct"]), 4, f"play step {s}")
            self.assertEqual(int(rows[s]["p2_distinct"]), 1, f"play step {s}")
        # Step 19 (final play step reaching mode=3): under backward liveness, position is never
        # read after victory so only mode (2 vs 3) is live -> 2 distinct live outcomes.
        self.assertEqual(int(rows[19]["p1_distinct"]), 2)
        self.assertEqual(int(rows[19]["p2_distinct"]), 1)

        # Steps 20..24 (victory): ALL 5 steps are DEAD (distinct == 1)
        for s in range(20, 25):
            self.assertEqual(int(rows[s]["p1_distinct"]), 1, f"victory step {s} should be dead")

    def test_windows_maximum_as_constructed(self):
        out = subprocess.check_output(
            [
                self.bin_path, "windows", self.rom_path,
                "--step-pad", self.pad_path,
                "--pos", "0012:0013",
                "--segment", "0010",
                "--max-k", "10",
            ],
            text=True,
        )
        rows = {int(r["k"]): int(r["max_delta"]) for r in csv.DictReader(out.splitlines())}
        # In mode 2 (steps 10..19, 10 steps -> pos goes 0,3,6,...,27,30; mode changes to 3 on step 19)
        # Contiguous mode==2 segment has 9 entries (pos 3..27 -> k=1..8 give 3*k)
        for k in range(1, 9):
            self.assertEqual(rows[k], 3 * k, f"window k={k}")

    def test_writes_records_exact_pc_site(self):
        out = subprocess.check_output(
            [
                self.bin_path, "writes", self.rom_path,
                "--step-pad", self.pad_path,
                "--watch", "0012,0013",
                "--summary-pos", "0012:0013",
            ],
            text=True,
        )
        rows = list(csv.DictReader(out.splitlines()))
        self.assertEqual(len(rows), 1)
        expected_pc = f"{self.labels['write_pos_lo_inc']:04X}:0013"
        self.assertEqual(rows[0]["sig"], expected_pc)
        self.assertEqual(int(rows[0]["count"]), 10)
        self.assertEqual(int(rows[0]["max_delta"]), 3)

    def test_attack_finds_maximum_advance(self):
        # Start at step 10 (mode=2, pos=0) with horizon 8 -> attack must discover R+B (+3/step = 24)
        out = subprocess.check_output(
            [
                self.bin_path, "attack", self.rom_path,
                "--step-pad", self.pad_path,
                "--samples", "10",
                "--pos", "0012:0013",
                "--horizon", "8",
                "--beam", "16",
                "--same", "0010",
                "--watch", "0012,0013",
                "--threads", "2",
            ],
            text=True,
        )
        rows = list(csv.DictReader(out.splitlines()))
        self.assertEqual(len(rows), 1)
        self.assertEqual(int(rows[0]["best_delta"]), 24)
        self.assertEqual(int(rows[0]["max_1step"]), 3)
        self.assertIn(f"{self.labels['write_pos_lo_inc']:04X}", rows[0]["write_pcs"])

    def test_title_sweep_grid_phase(self):
        # Waiting 0..9 steps cycles the 5-step grid counter ($0011) through all 5 phases,
        # varying whether mode 2 is reached after 7 steps!
        out = subprocess.check_output(
            [
                self.bin_path, "title-sweep", self.rom_path,
                "--max-wait", "9",
                "--after", "7",
                "--inspect", "0010,0011,0014",
            ],
            text=True,
        )
        modes = []
        for ln in out.splitlines():
            if ln.startswith("wait="):
                parts = dict(p.split("=") for p in ln.split())
                modes.append(int(parts["0010"], 16))
        self.assertEqual(len(modes), 10)
        # At the best phase ($11==0 right before wrap), 6 loading steps suffice -> mode==2 after 7 steps;
        # at worse phases, still in mode==1 after 7 steps!
        self.assertIn(2, modes)
        self.assertIn(1, modes)
        self.assertIn("0011", out.splitlines()[-1])

    def test_python_windows_scanner(self):
        # Build a tiny synthetic 12-frame ramtrace-1 .gz file
        buf = bytearray(12 * 2048)
        for i in range(12):
            off = i * 2048
            buf[off + 0x10] = 2  # mode 2
            buf[off + 0x11] = 1  # area kind 1
            pos = i * 3
            buf[off + 0x12] = (pos >> 8) & 0xFF
            buf[off + 0x13] = pos & 0xFF
        tpath = os.path.join(self.tmpdir, "synth.ramtrace.gz")
        with gzip.open(tpath, "wb") as f:
            f.write(buf)
        out = subprocess.check_output(
            [
                "python3", os.path.join(GAP_DIR, "windows.py"), tpath,
                "--pos", "0012:0013", "--group", "0011", "--segment", "0010",
                "--cond", "0010=02", "--max-k", "5",
            ],
            text=True,
        )
        self.assertIn("k=  5 max_delta=   15", out)

    def test_private_image_smoke(self):
        rom = os.path.expanduser(
            os.environ.get("RATNES_SMB_ROM", "~/.cache/ratnes/work/lift/rom/smb.nes")
        )
        work = os.path.expanduser(
            os.environ.get("RATNES_LIFT_WORK", "~/.cache/ratnes/work/lift")
        )
        step_pad = os.path.join(work, "exact", "step_pads", "1715.step.pad")
        if not (os.path.exists(rom) and os.path.exists(step_pad)):
            self.skipTest("private ROM or 1715.step.pad absent")
        out = subprocess.check_output(
            [
                self.bin_path, "decisions", rom,
                "--step-pad", step_pad,
                "--start", "34", "--end", "42",
                "--live", "--ignore", "06FC,06FD,074A,074B",
                "--threads", "2",
            ],
            text=True,
        )
        rows = list(csv.DictReader(out.splitlines()))
        self.assertEqual(len(rows), 8)
        # Step 34 is title-screen Start (3 distinct outcomes); steps 35..41 are dead loading steps (1)
        self.assertEqual(int(rows[0]["p1_distinct"]), 3)
        for r in rows[1:]:
            self.assertEqual(int(r["p1_distinct"]), 1)

    def test_phi_eval_and_check_sound(self):
        # Construct an exact, sound potential for the synthetic NROM image:
        #   - Mode 3 ($10==3): victory (phi = 0)
        #   - Mode 2 ($10==2): pos $12:$13 advances at most +3/step (vmax=48 in 1/16 px/step) to 30
        #   - Mode 1 ($10==1): loading timer $14 decrements on 5-step grid $11 wraps -> Mode 2
        #   - Mode 0 ($10==0): title screen -> at best grid phase (g==1), 1 Start + 6 load + 10 play = 17
        phi_path = os.path.join(self.tmpdir, "synth_sound.phi")
        with open(phi_path, "w") as f:
            f.write(
                "[machine]\n"
                "end 0010 $FF 3\n"
                "pos_px 0012 0013\n"
                "grid 0011 5\n"
                "dispatch 0010\n"
                "\n"
                "node Mode3\n"
                "  when_eq 0010 3\n"
                "  edge END const 0\n"
                "\n"
                "node Mode2\n"
                "  when_eq 0010 2\n"
                "  entry_px 0\n"
                "  edge END pos_fwd 30 48 0 0\n"
                "\n"
                "node Mode1\n"
                "  when_eq 0010 1\n"
                "  entry_g 4\n"
                "  edge Mode2 timer 0014 1 0 grid\n"
                "\n"
                "node Mode0\n"
                "  when_eq 0010 0\n"
                "  edge Mode2 const 7\n"
            )
        # 1) phi-eval on the synthetic run: (a) and (b) hold with 0 violations, phi_start == 17
        eval_out = subprocess.check_output(
            [
                self.bin_path, "phi-eval", self.rom_path,
                "--phi", phi_path,
                "--pad", self.pad_path,
                "--start-bit", "0x08",
            ],
            text=True,
        )
        self.assertIn("phi_start=17", eval_out)
        self.assertIn("end_viols=0", eval_out)
        self.assertIn("step_viols=0", eval_out)

        # 2) phi-check with all256 + beam + random walks: 0 violations
        pads_dir = os.path.join(self.tmpdir, "pads_sound")
        os.makedirs(pads_dir, exist_ok=True)
        shutil.copy(self.pad_path, os.path.join(pads_dir, "run.step.pad"))
        chk_out = subprocess.check_output(
            [
                self.bin_path, "phi-check", self.rom_path,
                "--phi", phi_path,
                "--pads", pads_dir,
                "--threads", "2",
                "--seed-stride", "1",
                "--all256", "25",
                "--beam-starts", "10",
                "--beam-width", "8",
                "--beam-horizon", "8",
                "--walks", "200",
                "--walk-len", "32",
            ],
            text=True,
        )
        self.assertIn("end_viols=0", chk_out)
        self.assertIn("step_viols=0", chk_out)
        self.assertIn("classes=0", chk_out)

    def test_phi_check_detects_violation_and_write_pc(self):
        # Intentionally over-optimistic potential: claims max speed is +2/step (vmax=32) instead of +3/step.
        # Right+B (+3/step) violates phi(s) <= 1 + phi(s') and must report the exact write PC to $0013.
        bad_phi = os.path.join(self.tmpdir, "synth_bad.phi")
        with open(bad_phi, "w") as f:
            f.write(
                "[machine]\n"
                "end 0010 $FF 3\n"
                "pos_px 0012 0013\n"
                "grid 0011 5\n"
                "dispatch 0010\n"
                "\n"
                "node Mode3\n"
                "  when_eq 0010 3\n"
                "  edge END const 0\n"
                "\n"
                "node Mode2\n"
                "  when_eq 0010 2\n"
                "  entry_px 0\n"
                "  edge END pos_fwd 30 32 0 0\n"
                "\n"
                "node Mode1\n"
                "  when_eq 0010 1\n"
                "  edge Mode2 timer 0014 1 0 grid\n"
                "\n"
                "node Mode0\n"
                "  when_eq 0010 0\n"
                "  edge Mode2 const 7\n"
            )
        pads_dir = os.path.join(self.tmpdir, "pads_bad")
        os.makedirs(pads_dir, exist_ok=True)
        shutil.copy(self.pad_path, os.path.join(pads_dir, "run.step.pad"))
        proc = subprocess.run(
            [
                self.bin_path, "phi-check", self.rom_path,
                "--phi", bad_phi,
                "--pads", pads_dir,
                "--threads", "1",
                "--all256", "0",
                "--beam-starts", "0",
                "--walks", "0",
            ],
            text=True,
            capture_output=True,
        )
        self.assertEqual(proc.returncode, 1)
        self.assertIn("end_viols=0", proc.stdout)
        self.assertNotIn("step_viols=0", proc.stdout)
        expected_pc = f"{self.labels['write_pos_lo_inc']:04X}->0013"
        self.assertIn(expected_pc, proc.stdout)

    def test_private_phi_eval_smoke(self):
        rom = os.path.expanduser(
            os.environ.get("RATNES_SMB_ROM", "~/.cache/ratnes/work/lift/rom/smb.nes")
        )
        work = os.path.expanduser(
            os.environ.get("RATNES_LIFT_WORK", "~/.cache/ratnes/work/lift")
        )
        step_pad = os.path.join(work, "exact", "step_pads", "1715.step.pad")
        phi_file = os.path.join(work, "gap", "smb_s5.phi")
        if not (os.path.exists(rom) and os.path.exists(step_pad) and os.path.exists(phi_file)):
            self.skipTest("private ROM, 1715.step.pad, or smb_s5.phi absent")
        out = subprocess.check_output(
            [
                self.bin_path, "phi-eval", rom,
                "--phi", phi_file,
                "--pad", step_pad,
            ],
            text=True,
        )
        self.assertIn("end_viols=0", out)
        self.assertIn("step_viols=0", out)

    def test_members_hulls_fixpoint_roundtrip_and_abs_close(self):
        # Coarse bit-masked potential on the synthetic ROM:
        # Mode 3 -> END (0)
        # Mode 2 -> END via bucketed position (shift=2 -> 4 px/step >= max +3/step, mask $FC)
        # Mode 1 -> Mode 2 via exact grid-gated timer ($14, $11)
        # Mode 0 -> Mode 1 (const 0)
        psi_path = os.path.join(self.tmpdir, "synth_psi.phi")
        with open(psi_path, "w") as f:
            f.write(
                "[machine]\n"
                "end 0010 $FF 3\n"
                "pos_px 0012 0013\n"
                "grid 0011 5\n"
                "dispatch 0010\n"
                "\n"
                "node Mode3\n"
                "  when_eq 0010 3\n"
                "  edge END const 0\n"
                "\n"
                "node Mode2\n"
                "  when_eq 0010 2\n"
                "  entry_px 0\n"
                "  edge END pos_fwd 30 64 0 0 bucket 2\n"
                "\n"
                "node Mode1\n"
                "  when_eq 0010 1\n"
                "  entry_g 4\n"
                "  edge Mode2 timer 0014 1 0 grid\n"
                "\n"
                "node Mode0\n"
                "  when_eq 0010 0\n"
                "  edge Mode2 const 7\n"
            )

        # 1) Verify bucketed phi-eval reports exact bitmask metadata and 0 violations
        eval_out = subprocess.check_output(
            [
                self.bin_path, "phi-eval", self.rom_path,
                "--phi", psi_path,
                "--pad", self.pad_path,
                "--start-bit", "0x08",
            ],
            text=True,
        )
        # pos=0 -> bucket 0, target=30 -> bucket 7 => 7 steps in Mode2 + 7 in Mode1 = 14
        self.assertIn("phi_start=14", eval_out)
        self.assertIn("end_viols=0", eval_out)
        self.assertIn("step_viols=0", eval_out)
        self.assertIn("bytes_read=5", eval_out)

        # 2) Build sampled member hulls + concrete fixpoint widening
        pads_dir = os.path.join(self.tmpdir, "pads_members")
        os.makedirs(pads_dir, exist_ok=True)
        shutil.copy(self.pad_path, os.path.join(pads_dir, "run.step.pad"))
        members_path = os.path.join(self.tmpdir, "synth_members.txt")
        graph_path = os.path.join(self.tmpdir, "synth_graph.txt")
        mem_out = subprocess.check_output(
            [
                self.bin_path, "members", self.rom_path,
                "--phi", psi_path,
                "--pads", pads_dir,
                "--out", members_path,
                "--graph", graph_path,
                "--seed-stride", "1",
                "--all256", "25",
                "--beam-starts", "5",
                "--beam-width", "6",
                "--beam-horizon", "6",
                "--walks", "200",
                "--walk-len", "32",
            ],
            text=True,
        )
        self.assertIn("constancy_viols=0", mem_out)
        self.assertIn("step_viols=0", mem_out)
        self.assertTrue(os.path.exists(members_path))
        self.assertTrue(os.path.exists(graph_path))

        # 3) Check plain-text RLFT-mapped format structure (header + members + graph)
        with open(members_path) as f:
            mlines = [ln.strip() for ln in f if ln.strip()]
        self.assertEqual(mlines[0], "# rlft-members-v1")
        self.assertTrue(any(ln.startswith("# goals ") for ln in mlines))
        member_rows = [ln for ln in mlines if ln.startswith("id=")]
        self.assertGreaterEqual(len(member_rows), 10)
        # Every member row has registers + RAM addr:val:mask triples
        for row in member_rows:
            self.assertIn("kind=", row)
            self.assertIn("pc=", row)
            self.assertIn("ram=", row)

        with open(graph_path) as f:
            glines = [ln.strip() for ln in f if ln.strip()]
        self.assertEqual(glines[0], "# rlft-graph-v1")
        edge_rows = [ln for ln in glines if not ln.startswith("#")]
        self.assertGreaterEqual(len(edge_rows), 10)

        # 4) Round-trip members.txt into abs-close (sound known-bits NMI step).
        # On the bucketed potential, non-key bits cause 0 giveup and 0 unsafe, while
        # unsplit grid phase / bucket carry produce clean ESCAPE diagnostics.
        esc_path = os.path.join(self.tmpdir, "synth_escapes.txt")
        close_out = subprocess.check_output(
            [
                self.bin_path, "abs-close", self.rom_path,
                "--members", members_path,
                "--phi", psi_path,
                "--threads", "2",
                "--out-escapes", esc_path,
            ],
            text=True,
        )
        self.assertIn("ABS_CLOSE:", close_out)
        self.assertIn("giveup=0", close_out)
        self.assertIn("unsafe=0", close_out)
        self.assertIn("ESCAPE_BYTES:", close_out)
        self.assertTrue(os.path.exists(esc_path))

        # 5) Route-only potential (psi_0 reading only mode byte $0010):
        # Every mode branch is exact in the abstract step, so all non-zero members close 100%!
        psi0_path = os.path.join(self.tmpdir, "synth_psi0.phi")
        with open(psi0_path, "w") as f:
            f.write(
                "[machine]\n"
                "end 0010 $FF 3\n"
                "dispatch 0010\n"
                "\n"
                "node Mode3\n"
                "  when_eq 0010 3\n"
                "  edge END const 0\n"
                "\n"
                "node Mode2\n"
                "  when_eq 0010 2\n"
                "  edge Mode3 const 1\n"
                "\n"
                "node Mode1\n"
                "  when_eq 0010 1\n"
                "  edge Mode2 const 1\n"
                "\n"
                "node Mode0\n"
                "  when_eq 0010 0\n"
                "  edge Mode1 const 1\n"
            )
        m0_path = os.path.join(self.tmpdir, "synth_m0.txt")
        m0_out = subprocess.check_output(
            [
                self.bin_path, "members", self.rom_path,
                "--phi", psi0_path,
                "--pads", pads_dir,
                "--out", m0_path,
                "--seed-stride", "1",
                "--all256", "25",
                "--beam-starts", "5",
                "--beam-width", "6",
                "--beam-horizon", "6",
                "--walks", "200",
                "--walk-len", "32",
            ],
            text=True,
        )
        self.assertIn("constancy_viols=0", m0_out)
        self.assertIn("step_viols=0", m0_out)
        cert_path = os.path.join(self.tmpdir, "synth_psi0.cert")
        close0_out = subprocess.check_output(
            [
                self.bin_path, "abs-close", self.rom_path,
                "--members", m0_path,
                "--phi", psi0_path,
                "--widen-rounds", "6",
                "--export-cert", cert_path,
                "--threads", "2",
            ],
            text=True,
        )
        self.assertIn("ABS_CLOSE:", close0_out)
        self.assertIn("(100.0%)", close0_out)
        self.assertIn("escape=0", close0_out)
        self.assertIn("giveup=0", close0_out)
        self.assertIn("unsafe=0", close0_out)
        self.assertIn("EXPORT_CERT:", close0_out)

        # 6) Independently check the cyclic potential certificate via tools/lift/abs's lift_abs_check
        chk_out = subprocess.check_output(
            [self.checker_path, "--rom", self.rom_path, "--cert", cert_path, "--threads", "1"],
            text=True,
        )
        self.assertIn("CERT_OK", chk_out)
        self.assertIn("bound=3", chk_out)
        self.assertIn("unsafes=0", chk_out)
        self.assertIn("giveups=0", chk_out)

        # 7) Verify --refine-key and sharded --start-idx/--end-idx abs-close
        ref_path = os.path.join(self.tmpdir, "refine.txt")
        with open(ref_path, "w") as f:
            f.write("Mode1 0011:FF\n")
        m0_ref = os.path.join(self.tmpdir, "synth_m0_ref.txt")
        ref_out = subprocess.check_output(
            [
                self.bin_path, "members", self.rom_path,
                "--phi", psi0_path,
                "--refine-key", ref_path,
                "--pads", pads_dir,
                "--out", m0_ref,
                "--seed-stride", "1",
                "--all256", "25",
                "--beam-starts", "5",
                "--beam-width", "6",
                "--beam-horizon", "6",
                "--walks", "200",
                "--walk-len", "32",
            ],
            text=True,
        )
        self.assertIn("constancy_viols=0", ref_out)
        self.assertIn("step_viols=0", ref_out)
        # Splitting Mode1 on the 5-step counter ($0011) increases class count from 5 to >= 9
        with open(m0_ref) as f:
            ref_rows = [ln for ln in f if ln.startswith("id=")]
        self.assertGreaterEqual(len(ref_rows), 9)

        mid = len(ref_rows) // 2
        s0 = subprocess.check_output(
            [
                self.bin_path, "abs-close", self.rom_path,
                "--members", m0_ref, "--phi", psi0_path, "--refine-key", ref_path,
                "--start-idx", "0", "--end-idx", str(mid), "--threads", "1",
            ],
            text=True,
        )
        s1 = subprocess.check_output(
            [
                self.bin_path, "abs-close", self.rom_path,
                "--members", m0_ref, "--phi", psi0_path, "--refine-key", ref_path,
                "--start-idx", str(mid), "--end-idx", str(len(ref_rows)), "--threads", "1",
            ],
            text=True,
        )
        self.assertIn(f"range=0..{mid}", s0)
        self.assertIn(f"range={mid}..{len(ref_rows)}", s1)
        self.assertIn("giveup=0", s0)
        self.assertIn("giveup=0", s1)
        self.assertIn("unsafe=0", s0)
        self.assertIn("unsafe=0", s1)

    def test_verify_unmatched_final_frame_is_incomplete(self):
        # Minimal counter NROM-128: idle at $800F with P=$A4, S=$FF; each NMI increments $10.
        reset = bytes([
            0x78,             # SEI
            0xD8,             # CLD
            0xA2, 0xFF,       # LDX #$FF
            0x9A,             # TXS
            0xAD, 0x02, 0x20, # LDA $2002 (wait VBL; exits with N=1, Z=0 -> P=$A4)
            0x10, 0xFB,       # BPL -5
            0xA9, 0x80,       # LDA #$80
            0x8D, 0x00, 0x20, # STA $2000
            0x4C, 0x0F, 0x80, # idle ($800F): JMP $800F
        ])
        nmi = bytes([
            0xA9, 0x00,       # LDA #$00
            0x8D, 0x00, 0x20, # STA $2000
            0xAD, 0x02, 0x20, # LDA $2002
            0xE6, 0x10,       # INC $10
            0xA9, 0x80,       # LDA #$80
            0x8D, 0x00, 0x20, # STA $2000
            0x40,             # RTI
        ])
        prg = bytearray([0xEA] * 16384)
        prg[0 : len(reset)] = reset
        prg[0x0100 : 0x0100 + len(nmi)] = nmi
        prg[0x3FFA] = 0x00
        prg[0x3FFB] = 0x81
        prg[0x3FFC] = 0x00
        prg[0x3FFD] = 0x80
        prg[0x3FFE] = 0x00
        prg[0x3FFF] = 0x81
        rom_path = os.path.join(self.tmpdir, "verify_cnt.nes")
        with open(rom_path, "wb") as f:
            f.write(ines(bytes(prg), mapper=0))
        pad_path = os.path.join(self.tmpdir, "verify_cnt.pad")
        with open(pad_path, "w") as f:
            f.write("........\n" * 8)

        def make_frame(c, after_nmi=True):
            ram = bytearray(2048)
            ram[0x10] = c & 0xFF
            if after_nmi:
                ram[0x01FF] = 0x80
                ram[0x01FE] = 0x0F
                ram[0x01FD] = 0xA4
            return bytes(ram)

        def write_trace(name, frames):
            path = os.path.join(self.tmpdir, name)
            with open(path, "wb") as f:
                f.write(gzip.compress(b"".join(frames)))
            return path

        f0 = make_frame(0, after_nmi=False)
        f1, f2, f3 = make_frame(1), make_frame(2), make_frame(3)
        bad = make_frame(0xFF)
        bad2 = make_frame(0xFE)

        # Control: exact match reports status=MATCH and exits 0.
        t_ok = write_trace("v_ok.ramtrace.gz", [f0, f1, f2, f3])
        r_ok = subprocess.run(
            [self.bin_path, "verify", rom_path, "--pad", pad_path, "--trace", t_ok],
            capture_output=True, text=True,
        )
        self.assertEqual(r_ok.returncode, 0, r_ok.stdout + r_ok.stderr)
        self.assertIn("status=MATCH", r_ok.stdout)
        self.assertIn("lags=0", r_ok.stdout)

        # Control: proved interior lag reports status=MATCH and lags=1.
        t_lag = write_trace("v_lag.ramtrace.gz", [f0, f1, f1, f2, f3])
        r_lag = subprocess.run(
            [self.bin_path, "verify", rom_path, "--pad", pad_path, "--trace", t_lag],
            capture_output=True, text=True,
        )
        self.assertEqual(r_lag.returncode, 0, r_lag.stdout + r_lag.stderr)
        self.assertIn("status=MATCH", r_lag.stdout)
        self.assertIn("lags=1", r_lag.stdout)

        # Defect: 1 or 2 unmatched trailing frames must be INCOMPLETE (exit 3), not MATCH or lag.
        for name, seq in [("v_inc1.ramtrace.gz", [f0, f1, f2, bad]),
                          ("v_inc2.ramtrace.gz", [f0, f1, f2, bad, bad2])]:
            tp = write_trace(name, seq)
            r = subprocess.run(
                [self.bin_path, "verify", rom_path, "--pad", pad_path, "--trace", tp],
                capture_output=True, text=True,
            )
            self.assertEqual(r.returncode, 3, f"{name}: {r.stdout}{r.stderr}")
            self.assertNotIn("status=MATCH", r.stdout)
            self.assertIn("status=INCOMPLETE", r.stdout)
            self.assertIn("lags=0", r.stdout)

        # Interior proved lag followed by unmatched final frame: only the interior lag counts.
        t_lb = write_trace("v_lag_inc.ramtrace.gz", [f0, f1, f1, f2, bad])
        r_lb = subprocess.run(
            [self.bin_path, "verify", rom_path, "--pad", pad_path, "--trace", t_lb],
            capture_output=True, text=True,
        )
        self.assertEqual(r_lb.returncode, 3, r_lb.stdout + r_lb.stderr)
        self.assertNotIn("status=MATCH", r_lb.stdout)
        self.assertIn("status=INCOMPLETE", r_lb.stdout)
        self.assertIn("lags=1", r_lb.stdout)

        # Distinct exit code: 3+ unmatched frames report MISMATCH with exit code 1.
        t_mis = write_trace("v_mis.ramtrace.gz", [f0, f1, f2, bad, bad2, bad])
        r_mis = subprocess.run(
            [self.bin_path, "verify", rom_path, "--pad", pad_path, "--trace", t_mis],
            capture_output=True, text=True,
        )
        self.assertEqual(r_mis.returncode, 1, r_mis.stdout + r_mis.stderr)
        self.assertIn("status=MISMATCH", r_mis.stdout)


if __name__ == "__main__":
    unittest.main()
