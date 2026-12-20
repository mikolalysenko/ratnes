"""Tests for tools/lift/abs: abstract interpreter of L, certificate generator, and checker.

Compiles tools/lift/abs into a temporary directory (skips via harness.need_c() if no
C compiler is available), verifies:
  1. Exhaustive single-instruction transfer functions (all unary masks, random binary masks,
     all 151 official 2A03 opcodes).
  2. Randomized soundness property test on a synthetic NROM image against tools/lift/exact.
  3. R1 safety check enforcement (unofficial opcode, BRK, I-flag clear, double write to $4016,
     PC out of ROM, missing $2002 read).
  4. Certificate generation and standalone checking on a synthetic counting ROM (exact bound
     equals the count; tampered certificates are rejected for conditions 1-4 and ROM hash).
  5. Skipped without a private cartridge parameter file: all-bits-known replay against
     tools/lift/exact.
"""
import hashlib
import os
import struct
import subprocess
import tempfile
import unittest

try:
    from tests import harness
except ImportError:
    import harness

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ABS_DIR = os.path.join(ROOT, "tools", "lift", "abs")

DEFAULT_PRIVATE_REPLAY_ARGS = "~/.cache/ratnes/work/lift/abs/replay.args"
DEFAULT_PRIVATE_DIFF_PAD_ARGS = "~/.cache/ratnes/work/lift/abs/diff_pad.args"


def build_nrom128(reset_code, nmi_code, reset_addr=0x8000, nmi_addr=0x8100, chr8=None):
    """Build a 16 KiB mapper-0 iNES image using tests/harness.py."""
    prg = bytearray([0xEA] * 16384)
    prg[reset_addr - 0x8000 : reset_addr - 0x8000 + len(reset_code)] = reset_code
    prg[nmi_addr - 0x8000 : nmi_addr - 0x8000 + len(nmi_code)] = nmi_code
    struct.pack_into("<HHH", prg, 0x3FFA, nmi_addr, reset_addr, reset_addr)
    return harness.ines(bytes(prg), chr_data=bytes(chr8) if chr8 is not None else b"", mapper=0)


def retarget_cert_rom_hashes(cert_bytes, rom_bytes):
    """Return a copy of cert_bytes with rom_sha1 and prg_sha1 updated to match rom_bytes (NROM-128)."""
    out = bytearray(cert_bytes)
    prg16 = rom_bytes[16 : 16 + 16384]
    out[32:52] = hashlib.sha1(rom_bytes).digest()
    out[52:72] = hashlib.sha1(prg16 + prg16).digest()
    return out


# Standard minimal reset: SEI, CLD, LDX #$FF, TXS, wait $2002, zero $10-$1F, enable NMI, JMP idle.
STD_RESET = bytes([
    0x78,             # SEI
    0xD8,             # CLD
    0xA2, 0xFF,       # LDX #$FF
    0x9A,             # TXS
    0xAD, 0x02, 0x20, # LDA $2002
    0x10, 0xFB,       # BPL -5
    0xA9, 0x00,       # LDA #$00
    0x85, 0x10,       # STA $10
    0x85, 0x11,       # STA $11
    0x85, 0x12,       # STA $12
    0xA9, 0x80,       # LDA #$80
    0x8D, 0x00, 0x20, # STA $2000
    0x4C, 0x17, 0x80, # $8017: JMP $8017
])


class TestLiftAbs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness.need_c()
        cls.tmp = tempfile.TemporaryDirectory(prefix="test_lift_abs_")
        cls.build_dir = os.path.join(cls.tmp.name, "build")
        cls.abs_bin = os.path.join(cls.build_dir, "lift_abs")
        cls.check_bin = os.path.join(cls.build_dir, "lift_abs_check")
        res = subprocess.run(
            ["make", "-C", ABS_DIR, f"OUT={cls.build_dir}"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if res.returncode != 0:
            cls.tmp.cleanup()
            raise AssertionError(
                f"failed to build tools/lift/abs:\n{res.stdout}\n{res.stderr}"
            )

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "tmp"):
            cls.tmp.cleanup()

    def write_file(self, name, data):
        path = os.path.join(self.tmp.name, name)
        mode = "wb" if isinstance(data, (bytes, bytearray)) else "w"
        with open(path, mode) as f:
            f.write(data)
        return path

    def run_abs(self, *args, timeout=60):
        return subprocess.run(
            [self.abs_bin, *map(str, args)],
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    def run_check(self, *args, timeout=60):
        return subprocess.run(
            [self.check_bin, *map(str, args)],
            capture_output=True,
            text=True,
            timeout=timeout,
        )

    def test_transfer_functions_exhaustive(self):
        r = self.run_abs("test-ops", timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("TEST_OPS_OK", r.stdout)

    def test_synthetic_property_soundness_vs_exact(self):
        # Synthetic NMI exercising: $2000 disable, $2002 poll loop, $4016 strobe & 8-bit read,
        # bitmask branch refinement (AND #$07), indexed table read/write, ADC/SBC/EOR, $2000 enable, RTI.
        nmi = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # LDA #$00; STA $2000 (disable NMI)
            0xAD, 0x02, 0x20,              # loop1 ($8105): LDA $2002
            0x29, 0x40,                    # AND #$40
            0xD0, 0xF9,                    # BNE loop1
            0xA9, 0x01, 0x8D, 0x16, 0x40,  # LDA #$01; STA $4016
            0xA9, 0x00, 0x8D, 0x16, 0x40,  # LDA #$00; STA $4016
            0xA2, 0x08,                    # LDX #$08
            0xAD, 0x16, 0x40,              # read_loop: LDA $4016
            0x4A,                          # LSR A
            0x26, 0x10,                    # ROL $10
            0xCA,                          # DEX
            0xD0, 0xF7,                    # BNE read_loop
            0xA5, 0x10,                    # LDA $10
            0x29, 0x03,                    # AND #$03
            0xAA,                          # TAX
            0xF6, 0x20,                    # INC $20,X
            0x18, 0xA5, 0x11, 0x65, 0x10,  # CLC; LDA $11; ADC $10
            0x85, 0x11,                    # STA $11
            0xA5, 0x12, 0x49, 0x5A,        # LDA $12; EOR #$5A
            0x85, 0x12,                    # STA $12
            0xAD, 0x02, 0x20,              # LDA $2002
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # LDA #$80; STA $2000
            0x40,                          # RTI
        ])
        rom_path = self.write_file("prop_synth.nes", build_nrom128(STD_RESET, nmi))
        r = self.run_abs(
            "prop-test",
            "--rom", rom_path,
            "--cases", "15000",
            "--max-seconds", "15",
            "--threads", "2",
            "--sample-steps", "40",
            "--forget-bits", "6",
            "--samples-per-step", "8",
            timeout=30,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("PROP_TEST_OK", r.stdout)

    def test_r1_safety_checks_reject_unsafe_roms(self):
        # Helper to build an NMI body inserted between disable+$2002 and enable+RTI
        def check_rejected(name, nmi_bytes, expected_tag):
            rom_path = self.write_file(f"unsafe_{name}.nes", build_nrom128(STD_RESET, nmi_bytes))
            cert_path = os.path.join(self.tmp.name, f"unsafe_{name}.cert")
            r = self.run_abs(
                "gen-cert", "--rom", rom_path,
                "--goal", "eq:0010:05", "--out", cert_path, "--max-depth", "10",
            )
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("unsafes=1", r.stdout, f"{name}: expected unsafes=1 in {r.stdout}")
            # Verify bound is 0 (cannot certify past unsafe step)
            self.assertIn("bound=0", r.stdout, f"{name}: {r.stdout}")

        hdr = bytes([0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20])
        ftr = bytes([0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40])

        # 1. Unofficial opcode ($02 JAM / $1A unofficial NOP)
        check_rejected("unofficial", hdr + bytes([0x1A]) + ftr, "unofficial_opcode")
        # 2. BRK ($00)
        check_rejected("brk", hdr + bytes([0x00]) + ftr, "brk")
        # 3. CLI ($58) clearing I flag
        check_rejected("cli", hdr + bytes([0x58, 0xEA]) + ftr, "i_flag_clear")
        # 4. Double write to $4016 via RMW INC $4016 ($EE $16 $40)
        check_rejected("rmw4016", hdr + bytes([0xEE, 0x16, 0x40]) + ftr, "double_write_4016")
        # 5. Jump into RAM ($4C $00 $02)
        check_rejected("jmp_ram", hdr + bytes([0x4C, 0x00, 0x02]) + ftr, "pc_out_of_rom")
        # 6. Missing $2002 read between disable and enable
        no2002 = bytes([0xA9, 0x00, 0x8D, 0x00, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40])
        check_rejected("no2002", no2002, "side_condition")
        # 7. Write to $4015 with bit 4 set (DMC sample channel enable: LDA #$10; STA $4015)
        check_rejected("dmc4015", hdr + bytes([0xA9, 0x10, 0x8D, 0x15, 0x40]) + ftr, "dmc_enable_4015")
        # 8. PC > $FFFD (JMP $FFFE)
        check_rejected("pc_fffe", hdr + bytes([0x4C, 0xFE, 0xFF]) + ftr, "pc_out_of_rom")
        # 9. Write to $4015 with unknown bit 4 (LDA $2002; STA $4015)
        check_rejected("dmc4015_unk", hdr + bytes([0xAD, 0x02, 0x20, 0x8D, 0x15, 0x40]) + ftr, "dmc_enable_4015")
        # 10. Indexed RMW targeting $4016 (LDX #$00; INC $4016,X)
        check_rejected("rmw4016_idx", hdr + bytes([0xA2, 0x00, 0xFE, 0x16, 0x40]) + ftr, "double_write_4016")
        # 11. Extra instruction executed after re-enabling NMI before RTI (STA $2000; NOP; RTI)
        after_en = bytes([0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0xEA, 0x40])
        check_rejected("after_enable", after_en, "side_condition")

    def test_certificate_counting_rom_and_tamper_rejection(self):
        # Handler increments $10 up to 10 (clamped at 10) while branching on controller 1 bit 0
        # to toggle $11 (so the abstract step genuinely forks and covers all 65,536 inputs).
        # Exact bound from power-on ($10 == 0) to goal ($10 == 10) must equal 10!
        nmi = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # LDA #$00; STA $2000
            0xAD, 0x02, 0x20,              # LDA $2002
            0xA9, 0x01, 0x8D, 0x16, 0x40,  # LDA #$01; STA $4016
            0xA9, 0x00, 0x8D, 0x16, 0x40,  # LDA #$00; STA $4016
            0xAD, 0x16, 0x40,              # LDA $4016 (bit 0 = button A, unknown)
            0x29, 0x01,                    # AND #$01
            0x85, 0x11,                    # STA $11 (unknown bit 0; does not affect counter)
            0xA5, 0x10,                    # LDA $10
            0xC9, 0x0A,                    # CMP #$0A
            0xB0, 0x02,                    # BCS done (+2)
            0xE6, 0x10,                    # INC $10
            0xAD, 0x02, 0x20,              # done: LDA $2002
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # LDA #$80; STA $2000
            0x40,                          # RTI
        ])
        rom_path = self.write_file("count10.nes", build_nrom128(STD_RESET, nmi))
        cert_path = os.path.join(self.tmp.name, "count10.cert")

        rg = self.run_abs(
            "gen-cert",
            "--rom", rom_path,
            "--goal", "eq:0010:0A",
            "--clock", "all",
            "--out", cert_path,
            "--max-depth", "20",
        )
        self.assertEqual(rg.returncode, 0, rg.stdout + rg.stderr)
        self.assertIn("bound=10", rg.stdout)
        self.assertIn("unsafes=0", rg.stdout)
        self.assertIn("giveups=0", rg.stdout)

        rc = self.run_check(
            "--rom", rom_path, "--cert", cert_path,
            "--clock", "all", "--ram-fill", "00", "--goal", "eq:0010:0A",
        )
        self.assertEqual(rc.returncode, 0, rc.stdout + rc.stderr)
        self.assertIn("CERT_OK bound=10", rc.stdout)
        self.assertIn("clock=all ram_fill=00 goal=eq:0010:0A", rc.stdout)

        # Now tamper with the certificate in 5 distinct ways and verify lift_abs_check rejects each!
        with open(cert_path, "rb") as f:
            orig = bytearray(f.read())

        HEADER_SIZE = 2720
        RECORD_SIZE = 8232
        IS_TOP_OFF = 8194
        H_OFF = 8224
        self.assertEqual((len(orig) - HEADER_SIZE) % RECORD_SIZE, 0)
        n_members = struct.unpack_from("<I", orig, 16)[0]
        self.assertGreaterEqual(n_members, 11)

        chk_args = ("--clock", "all", "--ram-fill", "00", "--goal", "eq:0010:0A")

        # Tamper 1: inflate bound_T from 10 to 11 (Condition 1 failure)
        t1 = bytearray(orig)
        struct.pack_into("<I", t1, 12, 11)
        p1 = self.write_file("t1.cert", t1)
        r1 = self.run_check("--rom", rom_path, "--cert", p1, *chk_args)
        self.assertNotEqual(r1.returncode, 0)
        self.assertIn("condition 1", r1.stderr.lower())

        # Tamper 2: inflate h of init member (index 1) from 10 to 11 (Condition 2 failure)
        t2 = bytearray(orig)
        struct.pack_into("<I", t2, HEADER_SIZE + RECORD_SIZE + H_OFF, 11)
        p2 = self.write_file("t2.cert", t2)
        r2 = self.run_check("--rom", rom_path, "--cert", p2, *chk_args)
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("condition 2", r2.stderr.lower())

        # Tamper 3: set h = 1 on Top member (index 0) (Condition 4 failure)
        t3 = bytearray(orig)
        struct.pack_into("<I", t3, HEADER_SIZE + H_OFF, 1)
        p3 = self.write_file("t3.cert", t3)
        r3 = self.run_check("--rom", rom_path, "--cert", p3, *chk_args)
        self.assertNotEqual(r3.returncode, 0)
        self.assertIn("condition 4", r3.stderr.lower())

        # Tamper 4: clear is_top on member 0 (Condition 5 failure)
        t4 = bytearray(orig)
        t4[HEADER_SIZE + IS_TOP_OFF] = 0
        p4 = self.write_file("t4.cert", t4)
        r4 = self.run_check("--rom", rom_path, "--cert", p4, *chk_args)
        self.assertNotEqual(r4.returncode, 0)
        self.assertIn("condition 5", r4.stderr.lower())

        # Tamper 5: corrupt ROM SHA-1 in header
        t5 = bytearray(orig)
        t5[32] ^= 0xFF
        p5 = self.write_file("t5.cert", t5)
        r5 = self.run_check("--rom", rom_path, "--cert", p5, *chk_args)
        self.assertNotEqual(r5.returncode, 0)
        self.assertIn("sha-1", r5.stderr.lower())

    def test_clock_after_start_wait_free_p2_and_all_conditions(self):
        # Synthetic ROM A: waiting before Start cycles $11 in 0..3 forever (free on theorem clock);
        # holding Start (bit 3 = 0x08) on EITHER controller 1 or controller 2 latches $12 = 1
        # and counts $10 from 0 to 8 (inclusive of the Start step: bound must be exactly 8).
        nmi_wait_free = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # $8100: LDA #$00; STA $2000
            0xAD, 0x02, 0x20,              # $8105: LDA $2002
            0xA5, 0x11, 0x18, 0x69, 0x01,  # $8108: LDA $11; CLC; ADC #$01
            0x29, 0x03, 0x85, 0x11,        # $810D: AND #$03; STA $11 (cycles 0..3 before Start)
            0xA9, 0x01, 0x8D, 0x16, 0x40,  # $8111: strobe 1
            0xA9, 0x00, 0x8D, 0x16, 0x40,  # $8116: strobe 0
            # Read 4 bits of P1 ($4016) -> 4th read (X=0) is Start (bit 3)
            0xAD, 0x16, 0x40,              # A
            0xAD, 0x16, 0x40,              # B
            0xAD, 0x16, 0x40,              # Select
            0xAD, 0x16, 0x40,              # Start (P1)
            0x29, 0x01, 0x85, 0x13,        # AND #$01; STA $13
            # Read 4 bits of P2 ($4017) -> 4th read is Start (P2)
            0xAD, 0x17, 0x40,              # A
            0xAD, 0x17, 0x40,              # B
            0xAD, 0x17, 0x40,              # Select
            0xAD, 0x17, 0x40,              # Start (P2)
            0x29, 0x01, 0x05, 0x13,        # AND #$01; ORA $13 (either P1 or P2 Start)
            0x05, 0x12, 0x85, 0x12,        # ORA $12; STA $12 (latch started)
            0xF0, 0x08,                    # BEQ done (+8)
            0xA5, 0x10, 0xC9, 0x08,        # LDA $10; CMP #$08
            0xB0, 0x02,                    # BCS done (+2)
            0xE6, 0x10,                    # INC $10
            0xA9, 0x00, 0x85, 0x13,        # done: LDA #$00; STA $13 (clear scratch)
            0xAD, 0x02, 0x20,              # LDA $2002
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # LDA #$80; STA $2000
            0x40,                          # RTI
        ])
        rom_a = self.write_file("wait_free.nes", build_nrom128(STD_RESET, nmi_wait_free))
        cert_a = os.path.join(self.tmp.name, "wait_free.cert")
        rg = self.run_abs(
            "gen-cert", "--rom", rom_a,
            "--goal", "eq:0010:08", "--clock", "start",
            "--out", cert_a, "--max-depth", "30",
        )
        self.assertEqual(rg.returncode, 0, rg.stdout + rg.stderr)
        self.assertIn("bound=8", rg.stdout)
        self.assertIn("unsafes=0", rg.stdout)
        self.assertIn("giveups=0", rg.stdout)

        chk_a = ("--clock", "start", "--ram-fill", "00", "--goal", "eq:0010:08")
        rc = self.run_check("--rom", rom_a, "--cert", cert_a, *chk_a)
        self.assertEqual(rc.returncode, 0, rc.stdout + rc.stderr)
        self.assertIn("CERT_OK bound=8", rc.stdout)

        # Tamper once per checker condition (Conditions 1..5) on the AFTER_START certificate:
        with open(cert_a, "rb") as f:
            orig = bytearray(f.read())
        HEADER_SIZE = 2720
        RECORD_SIZE = 8232
        IS_TOP_OFF = 8194
        H_OFF = 8224
        PHASE_OFF = 8228
        n_members = struct.unpack_from("<I", orig, 16)[0]
        init_idx = struct.unpack_from("<I", orig, 20)[0]

        def rec_off(i):
            return HEADER_SIZE + i * RECORD_SIZE

        # Find a phase-0 non-init member and a phase-1 non-Top member with h > 1.
        p0_other = None
        p1_mid = None
        for i in range(n_members):
            is_top = orig[rec_off(i) + IS_TOP_OFF]
            h = struct.unpack_from("<I", orig, rec_off(i) + H_OFF)[0]
            ph = orig[rec_off(i) + PHASE_OFF]
            if not is_top and ph == 0 and i != init_idx and p0_other is None:
                p0_other = i
            if not is_top and ph == 1 and h >= 2 and p1_mid is None:
                p1_mid = i
        self.assertIsNotNone(p0_other)
        self.assertIsNotNone(p1_mid)

        # Condition 1 tamper: flip init member phase from 0 to 1
        c1 = bytearray(orig)
        c1[rec_off(init_idx) + PHASE_OFF] = 1
        r = self.run_check("--rom", rom_a, "--cert", self.write_file("c1.cert", c1), *chk_a)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("condition 1", r.stderr.lower())

        # Condition 2a tamper (phase-0 no-Start drop): reduce p0_other's h from 8 to 7
        c2a = bytearray(orig)
        struct.pack_into("<I", c2a, rec_off(p0_other) + H_OFF, 7)
        r = self.run_check("--rom", rom_a, "--cert", self.write_file("c2a.cert", c2a), *chk_a)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("condition 2", r.stderr.lower())

        # Condition 2b tamper (phase-0 Start edge): raise all phase-0 h from 8 to 9 (breaks Start -> phase 1)
        c2b = bytearray(orig)
        struct.pack_into("<I", c2b, 12, 9)
        for i in range(n_members):
            if c2b[rec_off(i) + PHASE_OFF] == 0:
                struct.pack_into("<I", c2b, rec_off(i) + H_OFF, 9)
        r = self.run_check("--rom", rom_a, "--cert", self.write_file("c2b.cert", c2b), *chk_a)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("condition 2", r.stderr.lower())

        # Condition 3 tamper (phase-1 edge): raise p1_mid's h by +1
        c3 = bytearray(orig)
        h_old = struct.unpack_from("<I", c3, rec_off(p1_mid) + H_OFF)[0]
        struct.pack_into("<I", c3, rec_off(p1_mid) + H_OFF, h_old + 1)
        r = self.run_check("--rom", rom_a, "--cert", self.write_file("c3.cert", c3), *chk_a)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("condition 3", r.stderr.lower())

        # Condition 4 tamper (end condition): force p1_mid's $10 to goal value 8 while h > 0
        c4 = bytearray(orig)
        c4[rec_off(p1_mid) + 0x10] = 0x08
        c4[rec_off(p1_mid) + 2048 + 0x10] = 0xFF
        c4[rec_off(p1_mid) + 4096 + 0x10] = 0x08
        c4[rec_off(p1_mid) + 6144 + 0x10] = 0x08
        r = self.run_check("--rom", rom_a, "--cert", self.write_file("c4.cert", c4), *chk_a)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("condition 4", r.stderr.lower())

        # Condition 5 tamper (Top phase / safety): flip Top's phase from 1 to 0
        c5 = bytearray(orig)
        c5[rec_off(0) + PHASE_OFF] = 0
        r = self.run_check("--rom", rom_a, "--cert", self.write_file("c5.cert", c5), *chk_a)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("condition 5", r.stderr.lower())

        # Synthetic ROM B: ONLY Controller 2 Start starts the clock (P1 completely ignored).
        nmi_p2_only = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # LDA #$00; STA $2000
            0xAD, 0x02, 0x20,              # LDA $2002
            0xA9, 0x01, 0x8D, 0x16, 0x40,  # strobe 1
            0xA9, 0x00, 0x8D, 0x16, 0x40,  # strobe 0
            0xAD, 0x17, 0x40,              # P2 A
            0xAD, 0x17, 0x40,              # P2 B
            0xAD, 0x17, 0x40,              # P2 Select
            0xAD, 0x17, 0x40,              # P2 Start
            0x29, 0x01, 0x05, 0x12, 0x85, 0x12,
            0xF0, 0x08,                    # BEQ done (+8)
            0xA5, 0x10, 0xC9, 0x05,        # LDA $10; CMP #$05
            0xB0, 0x02,                    # BCS done (+2)
            0xE6, 0x10,                    # INC $10
            0xAD, 0x02, 0x20,              # done: LDA $2002
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # LDA #$80; STA $2000
            0x40,                          # RTI
        ])
        rom_b = self.write_file("p2_start.nes", build_nrom128(STD_RESET, nmi_p2_only))
        cert_b = os.path.join(self.tmp.name, "p2_start.cert")
        rg_b = self.run_abs(
            "gen-cert", "--rom", rom_b,
            "--goal", "eq:0010:05", "--clock", "start",
            "--out", cert_b, "--max-depth", "20",
        )
        self.assertEqual(rg_b.returncode, 0, rg_b.stdout + rg_b.stderr)
        self.assertIn("bound=5", rg_b.stdout)
        chk_b = ("--clock", "start", "--ram-fill", "00", "--goal", "eq:0010:05")
        rc_b = self.run_check("--rom", rom_b, "--cert", cert_b, *chk_b)
        self.assertEqual(rc_b.returncode, 0, rc_b.stdout + rc_b.stderr)
        self.assertIn("CERT_OK bound=5", rc_b.stdout)

        # Tamper P2-only Start certificate: inflate bound & all phase-0 h from 5 to 6!
        # Checker must reject because P2 Start transitions into phase 1 where only 5 steps remain.
        with open(cert_b, "rb") as f:
            b_orig = bytearray(f.read())
        b_n = struct.unpack_from("<I", b_orig, 16)[0]
        struct.pack_into("<I", b_orig, 12, 6)
        for i in range(b_n):
            if b_orig[rec_off(i) + PHASE_OFF] == 0:
                struct.pack_into("<I", b_orig, rec_off(i) + H_OFF, 6)
        rb_bad = self.run_check("--rom", rom_b, "--cert", self.write_file("p2_bad.cert", b_orig), *chk_b)
        self.assertNotEqual(rb_bad.returncode, 0)
        self.assertIn("condition 2", rb_bad.stderr.lower())

        # Also exercise part-cert (partitioned generator + auto-key refinement) on wait_free.nes!
        cert_part = os.path.join(self.tmp.name, "wait_free_part.cert")
        rp = self.run_abs(
            "part-cert", "--rom", rom_a,
            "--goal", "eq:0010:08", "--clock", "start",
            "--key", "0010,0012",
            "--out", cert_part, "--max-depth", "20", "--threads", "2",
        )
        self.assertEqual(rp.returncode, 0, rp.stdout + rp.stderr)
        self.assertIn("PART_CERT_DONE bound=8", rp.stdout)
        rc_p = self.run_check("--rom", rom_a, "--cert", cert_part, "--threads", "2", *chk_a)
        self.assertEqual(rc_p.returncode, 0, rc_p.stdout + rc_p.stderr)
        self.assertIn("CERT_OK bound=8", rc_p.stdout)

        # Synthetic ROM C: joining across $14 (00 vs FF) triggers GIVEUP:write_limit on STA $0200,X;
        # part-cert starting from an EMPTY key must auto-add $0014 via AUTO_KEY and pass lift_abs_check.
        nmi_autokey = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # LDA #$00; STA $2000
            0xAD, 0x02, 0x20,              # LDA $2002
            0xA6, 0x14,                    # LDX $14 (00 or FF; joined -> Top -> write_limit!)
            0xA9, 0x01, 0x9D, 0x00, 0x02,  # LDA #$01; STA $0200,X
            0xA5, 0x14, 0x49, 0xFF, 0x85, 0x14,  # toggle $14 between $00 and $FF
            0xA9, 0x01, 0x8D, 0x16, 0x40,  # strobe 1
            0xA9, 0x00, 0x8D, 0x16, 0x40,  # strobe 0
            0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40,
            0x29, 0x01, 0x05, 0x12, 0x85, 0x12,
            0xF0, 0x08,                    # BEQ done (+8)
            0xA5, 0x10, 0xC9, 0x04,        # LDA $10; CMP #$04
            0xB0, 0x02,                    # BCS done (+2)
            0xE6, 0x10,                    # INC $10
            0xAD, 0x02, 0x20,              # done: LDA $2002
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # LDA #$80; STA $2000
            0x40,                          # RTI
        ])
        rom_c = self.write_file("autokey.nes", build_nrom128(STD_RESET, nmi_autokey))
        cert_c = os.path.join(self.tmp.name, "autokey.cert")
        rg_c = self.run_abs(
            "part-cert", "--rom", rom_c,
            "--goal", "eq:0010:04", "--clock", "start",
            "--key", "0010,0012",
            "--out", cert_c, "--max-depth", "20", "--max-retries", "8", "--threads", "2",
        )
        self.assertEqual(rg_c.returncode, 0, rg_c.stdout + rg_c.stderr)
        self.assertIn("AUTO_KEY retry=1", rg_c.stdout)
        self.assertIn("$0014", rg_c.stdout)
        self.assertIn("PART_CERT_DONE bound=4", rg_c.stdout)
        rc_c = self.run_check(
            "--rom", rom_c, "--cert", cert_c, "--threads", "2",
            "--clock", "start", "--ram-fill", "00", "--goal", "eq:0010:04",
        )
        self.assertEqual(rc_c.returncode, 0, rc_c.stdout + rc_c.stderr)
        self.assertIn("CERT_OK bound=4", rc_c.stdout)

    def test_close_region_with_widening_and_exits(self):
        # Synthetic ROM: $10 = mode (0 active, 1 exitA, 2 exitB), $11 = free-running counter,
        # $12 = masked index compared CMP #$06; BCS skip -> LDA $0200,X (exact [0..5] interval
        # never reads $0206 which holds $FF).
        # Must converge via widening on $11, pass lift_abs_check in REGION mode, and reject
        # a tampered certificate missing one exit condition.
        reset_with_sentinel = bytes([
            0x78, 0xD8, 0xA2, 0xFF, 0x9A,
            0xAD, 0x02, 0x20, 0x10, 0xFB,
            0xA9, 0xFF, 0x8D, 0x06, 0x02,  # $0206 = $FF (out-of-bounds sentinel)
            0xA9, 0x80, 0x8D, 0x00, 0x20,
            0x4C, 0x14, 0x80,              # JMP $8014
        ])
        nmi = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # disable NMI
            0xAD, 0x02, 0x20,              # read $2002
            0xE6, 0x11,                    # INC $11 (unbounded counter -> widens to Top)
            0xA5, 0x11, 0x29, 0x0F,        # LDA $11; AND #$0F -> [0..15]
            0xC9, 0x06, 0xB0, 0x08,        # CMP #$06; BCS +8 (skip)
            0xAA, 0xBD, 0x00, 0x02,        # TAX; LDA $0200,X (X in [0..5] -> always $00!)
            0xF0, 0x02,                    # BEQ +2 (must always be taken, never hit $FF)
            0x02, 0x02,                    # unofficial opcode trap if X=6 leaked!
            0xA9, 0x01, 0x8D, 0x16, 0x40,  # strobe 1
            0xA9, 0x00, 0x8D, 0x16, 0x40,  # strobe 0
            0xAD, 0x16, 0x40, 0x29, 0x01,  # P1 A
            0xF0, 0x06,                    # BEQ +6
            0xA9, 0x01, 0x85, 0x10, 0x85, 0x13,  # $10 = 1, $13 = 1 (exitA)
            0xAD, 0x16, 0x40, 0x29, 0x01,  # P1 B
            0xF0, 0x06,                    # BEQ +6
            0xA9, 0x02, 0x85, 0x10, 0x85, 0x13,  # $10 = 2, $13 = 2 (exitB)
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # enable NMI
            0x40,                          # RTI
        ])
        rom = self.write_file("region.nes", build_nrom128(reset_with_sentinel, nmi))
        cert = os.path.join(self.tmp.name, "region.cert")

        r = self.run_abs(
            "close-region", "--rom", rom, "--from-reset",
            "--exit", "eq:0010:01", "--exit", "eq:0010:02",
            "--key", "0010", "--widen-k", "2", "--widen-top-k", "4",
            "--out", cert, "--threads", "2",
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("CLOSE_REGION_CONVERGED", r.stdout)

        rc = self.run_check("--rom", rom, "--cert", cert, "--clock", "region", "--threads", "2")
        self.assertEqual(rc.returncode, 0, rc.stdout + rc.stderr)
        self.assertIn("CERT_OK region=1 bound=0", rc.stdout)
        self.assertNotIn("region_exits=0 ", rc.stdout)

        # Tamper: drop the second exit condition (n_region_exits 2 -> 1); checker must reject!
        with open(cert, "rb") as f:
            bad = bytearray(f.read())
        struct.pack_into("<I", bad, 140, 1)
        bad_p = self.write_file("region_bad.cert", bad)
        rb = self.run_check("--rom", rom, "--cert", bad_p, "--clock", "region")
        self.assertNotEqual(rb.returncode, 0)
        self.assertIn("CERT_REJECT", rb.stderr)

    def _build_repro1_rom(self, hide_brk=False):
        nmi = bytearray()
        def pos():
            return 0x8100 + len(nmi)
        nmi += bytes([0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20, 0x4C, 0x00, 0x00])
        jmp_setup = len(nmi) - 2
        merge_pc = pos()
        nmi += bytes([0xD0, 0x00]); p1 = len(nmi) - 1
        nmi += bytes([0xA5, 0x00, 0xC9, 0x01, 0xD0, 0x00]); p2 = len(nmi) - 1
        nmi += bytes([0x00]) if hide_brk else bytes([0xE6, 0x10])
        skip_pc = pos()
        nmi[p1] = (skip_pc - (merge_pc + 2)) & 0xFF
        nmi[p2] = (skip_pc - (p2 + 1)) & 0xFF
        nmi += bytes([0xA9, 0x00, 0x85, 0x00, 0x85, 0x01])
        nmi += bytes([0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40])
        setup_pc = pos()
        struct.pack_into("<H", nmi, jmp_setup, setup_pc)
        nmi += bytes([0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40])
        nmi += bytes([0xAD, 0x16, 0x40, 0x29, 0x01, 0x85, 0x00])
        nmi += bytes([0xAD, 0x16, 0x40, 0x29, 0x01, 0x85, 0x01])
        nmi += bytes([0xAD, 0x16, 0x40, 0x4A, 0xB0, 0x00]); p3 = len(nmi) - 1
        nmi += bytes([0xA5, 0x00, 0x18, 0x4C]) + struct.pack("<H", merge_pc)
        path2_pc = pos()
        nmi[p3] = (path2_pc - (p3 + 1)) & 0xFF
        nmi += bytes([0xA5, 0x01, 0x18, 0x4C]) + struct.pack("<H", merge_pc)
        return build_nrom128(STD_RESET, bytes(nmi))

    def _build_repro2_rom(self, plp_clear_i=False):
        if not plp_clear_i:
            nmi = bytes([
                0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
                0xA9, 0x00, 0x8D, 0x00, 0x01, 0x8D, 0x02, 0x01,
                0xA9, 0x01, 0x8D, 0x04, 0x01,
                0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
                0xAD, 0x16, 0x40, 0x29, 0x01, 0x0A, 0x09, 0x01, 0xAA, 0x9A,
                0x68, 0x85, 0x10, 0xA2, 0xFC, 0x9A,
                0xA9, 0x00, 0x85, 0x00, 0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
            ])
        else:
            nmi = bytes([
                0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
                0xA9, 0x24, 0x8D, 0x00, 0x01, 0x8D, 0x02, 0x01,
                0xA9, 0x20, 0x8D, 0x04, 0x01,
                0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
                0xAD, 0x16, 0x40, 0x29, 0x01, 0x0A, 0x09, 0x01, 0xAA, 0x9A,
                0x28, 0xEA, 0x78, 0xA2, 0xFC, 0x9A,
                0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
            ])
        return build_nrom128(STD_RESET, nmi)

    def _build_repro6c_rom(self):
        # Indexed dummy read on $4016 via STA $4016,X (X=0) shifts out bit 0 (A) before
        # LDA $4016 reads bit 1 (B) into $10!
        nmi = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xA2, 0x00, 0xA9, 0x00, 0x9D, 0x16, 0x40,  # STA $4016,X (dummy read shifts shift[0]!)
            0xAD, 0x16, 0x40, 0x29, 0x01, 0x85, 0x10,  # reads bit 1 (B), not bit 0 (A)
            0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        return build_nrom128(STD_RESET, nmi)

    def test_reviewer_findings_repros(self):
        # Every adversarial repro program from the soundness review (Findings 1..8).
        # 1. Finding 1: provenance-blind seen pruning must NOT hide goal ($10 == 1 in 1 step).
        rom1 = self.write_file("r1.nes", self._build_repro1_rom(hide_brk=False))
        c1 = os.path.join(self.tmp.name, "r1.cert")
        rg1 = self.run_abs("gen-cert", "--rom", rom1, "--goal", "eq:0010:01", "--clock", "all", "--out", c1, "--max-depth", "10")
        self.assertEqual(rg1.returncode, 0, rg1.stdout + rg1.stderr)
        self.assertIn("bound=1", rg1.stdout)
        rc1 = self.run_check("--rom", rom1, "--cert", c1, "--clock", "all", "--ram-fill", "00", "--goal", "eq:0010:01")
        self.assertEqual(rc1.returncode, 0, rc1.stdout + rc1.stderr)
        self.assertIn("CERT_OK bound=1", rc1.stdout)

        # 2. Finding 1b: provenance-blind seen pruning must NOT hide BRK.
        rom1b = self.write_file("r1b.nes", self._build_repro1_rom(hide_brk=True))
        c1b = os.path.join(self.tmp.name, "r1b.cert")
        rg1b = self.run_abs("gen-cert", "--rom", rom1b, "--goal", "eq:0010:01", "--clock", "all", "--out", c1b, "--max-depth", "5")
        self.assertIn("unsafes=1", rg1b.stdout)
        self.assertIn("bound=0", rg1b.stdout)

        # 3. Finding 2: stack_pull with unknown S ({1,3}) must include $0104 (bound=1, not 5).
        rom2 = self.write_file("r2.nes", self._build_repro2_rom(plp_clear_i=False))
        c2 = os.path.join(self.tmp.name, "r2.cert")
        rg2 = self.run_abs("gen-cert", "--rom", rom2, "--goal", "eq:0010:01", "--clock", "all", "--out", c2, "--max-depth", "5")
        self.assertIn("bound=1", rg2.stdout)
        rc2 = self.run_check("--rom", rom2, "--cert", c2, "--clock", "all", "--ram-fill", "00", "--goal", "eq:0010:01")
        self.assertEqual(rc2.returncode, 0, rc2.stdout + rc2.stderr)

        # 4. Finding 2b: PLP with unknown S must catch I=0 at $0104 as unsafe.
        rom2b = self.write_file("r2b.nes", self._build_repro2_rom(plp_clear_i=True))
        c2b = os.path.join(self.tmp.name, "r2b.cert")
        rg2b = self.run_abs("gen-cert", "--rom", rom2b, "--goal", "eq:0010:01", "--clock", "all", "--out", c2b, "--max-depth", "5")
        self.assertIn("unsafes=1", rg2b.stdout)
        self.assertIn("bound=0", rg2b.stdout)

        # 5. Finding 3: double-strobe Start toggle between two strobes in one step (bound=1 on start clock).
        nmi3 = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0x29, 0x01, 0x85, 0x20,
            0xAD, 0x17, 0x40, 0xAD, 0x17, 0x40, 0xAD, 0x17, 0x40, 0xAD, 0x17, 0x40, 0x29, 0x01, 0x85, 0x22,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0x29, 0x01, 0x85, 0x21,
            0xAD, 0x17, 0x40, 0xAD, 0x17, 0x40, 0xAD, 0x17, 0x40, 0xAD, 0x17, 0x40, 0x29, 0x01, 0x85, 0x23,
            0xA5, 0x12, 0xD0, 0x0E,
            0xA5, 0x22, 0x05, 0x23, 0xD0, 0x08,
            0xA5, 0x20, 0x45, 0x21, 0xF0, 0x02,
            0xE6, 0x10,
            0xA5, 0x20, 0x05, 0x21, 0x05, 0x22, 0x05, 0x23, 0x05, 0x12, 0x85, 0x12,
            0xA9, 0x00, 0x85, 0x20, 0x85, 0x21, 0x85, 0x22, 0x85, 0x23,
            0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom3 = self.write_file("r3.nes", build_nrom128(STD_RESET, nmi3))
        c3 = os.path.join(self.tmp.name, "r3.cert")
        rg3 = self.run_abs("gen-cert", "--rom", rom3, "--goal", "eq:0010:01", "--clock", "start", "--out", c3, "--max-depth", "10")
        self.assertIn("bound=1", rg3.stdout)
        rc3 = self.run_check("--rom", rom3, "--cert", c3, "--clock", "start", "--ram-fill", "00", "--goal", "eq:0010:01")
        self.assertEqual(rc3.returncode, 0, rc3.stdout + rc3.stderr)
        self.assertIn("CERT_OK bound=1", rc3.stdout)

        # 6. Finding 4: LSR $2000 RMW dummy write before $2002 must be flagged unsafe.
        nmi4 = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,
            0x4E, 0x00, 0x20,
            0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom4 = self.write_file("r4.nes", build_nrom128(STD_RESET, nmi4))
        rg4 = self.run_abs("gen-cert", "--rom", rom4, "--goal", "eq:0010:01", "--clock", "all", "--out", os.path.join(self.tmp.name, "r4.cert"), "--max-depth", "5")
        self.assertIn("unsafes=1", rg4.stdout)
        self.assertIn("bound=0", rg4.stdout)

        # 7. Finding 5a: reset premature NMI window ($10=9, enable NMI, 2 NOPs, $10=0, JMP idle) -> bound=1!
        reset5a = bytes([
            0x78, 0xD8, 0xA2, 0xFF, 0x9A,
            0xA9, 0x09, 0x85, 0x10,
            0xA9, 0x80, 0x8D, 0x00, 0x20,
            0xEA, 0xEA,
            0xA9, 0x00, 0x85, 0x10,
            0x4C, 0x14, 0x80,
        ])
        nmi5a = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA5, 0x10, 0xC9, 0x0A, 0xB0, 0x02, 0xE6, 0x10,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom5a = self.write_file("r5a.nes", build_nrom128(reset5a, nmi5a))
        c5a = os.path.join(self.tmp.name, "r5a.cert")
        rg5a = self.run_abs("gen-cert", "--rom", rom5a, "--goal", "eq:0010:0A", "--clock", "all", "--out", c5a, "--max-depth", "20")
        self.assertIn("bound=1", rg5a.stdout)
        rc5a = self.run_check("--rom", rom5a, "--cert", c5a, "--clock", "all", "--ram-fill", "00", "--goal", "eq:0010:0A")
        self.assertEqual(rc5a.returncode, 0, rc5a.stdout + rc5a.stderr)
        self.assertIn("CERT_OK bound=1", rc5a.stdout)

        # 8. Finding 5b: $2002 poll loop before $2000.7=0 (nested NMI window) must be rejected (bound=0).
        nmi5b = bytes([
            0xAD, 0x02, 0x20,
            0xAD, 0x02, 0x20, 0x10, 0xFB,
            0xA9, 0x00, 0x8D, 0x00, 0x20,
            0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom5b = self.write_file("r5b.nes", build_nrom128(STD_RESET, nmi5b))
        rg5b = self.run_abs("gen-cert", "--rom", rom5b, "--goal", "eq:0010:01", "--clock", "all", "--out", os.path.join(self.tmp.name, "r5b.cert"), "--max-depth", "5")
        self.assertIn("bound=0", rg5b.stdout)
        self.assertTrue("unsafes=1" in rg5b.stdout or "giveups=1" in rg5b.stdout, rg5b.stdout)

        # 9. Findings 6a/6b/6b2: $2007 reads return Top (unconstrained oracle byte per L), so both
        # $2000-between-$2006 and $2004,X early-exit repros reach $10=1 in 1 step!
        chr8 = bytearray(8192)
        chr8[0x0001] = 0x01
        chr8[0x0400] = 0x01
        nmi6b = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x00, 0x8D, 0x06, 0x20, 0xA9, 0x01, 0x8D, 0x00, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20,
            0xAD, 0x07, 0x20, 0xAD, 0x07, 0x20, 0x85, 0x10,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom6b = self.write_file("r6b.nes", build_nrom128(STD_RESET, nmi6b, chr8=chr8))
        c6b = os.path.join(self.tmp.name, "r6b.cert")
        rg6b = self.run_abs("gen-cert", "--rom", rom6b, "--goal", "eq:0010:01", "--clock", "all", "--out", c6b, "--max-depth", "5")
        self.assertIn("bound=1", rg6b.stdout)

        nmi6b2 = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20, 0xAD, 0x07, 0x20,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0x4A, 0x26, 0x00, 0xAD, 0x16, 0x40, 0x4A, 0x26, 0x00,
            0xA5, 0x00, 0x29, 0x03, 0xAA, 0xBD, 0x04, 0x20, 0xAD, 0x07, 0x20, 0x85, 0x10,
            0xA9, 0x00, 0x85, 0x00, 0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom6b2 = self.write_file("r6b2.nes", build_nrom128(STD_RESET, nmi6b2, chr8=chr8))
        c6b2 = os.path.join(self.tmp.name, "r6b2.cert")
        rg6b2 = self.run_abs("gen-cert", "--rom", rom6b2, "--goal", "eq:0010:01", "--clock", "all", "--out", c6b2, "--max-depth", "5")
        self.assertIn("bound=1", rg6b2.stdout)

        # 10. Finding 6d: weak write STA $2000,X (X in {0,1}) must be flagged unsafe.
        nmi6d = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0x29, 0x01, 0xAA,
            0xA9, 0x80, 0x9D, 0x00, 0x20, 0x40,
        ])
        rom6d = self.write_file("r6d.nes", build_nrom128(STD_RESET, nmi6d))
        rg6d = self.run_abs("gen-cert", "--rom", rom6d, "--goal", "eq:0010:01", "--clock", "all", "--out", os.path.join(self.tmp.name, "r6d.cert"), "--max-depth", "5")
        self.assertIn("unsafes=1", rg6d.stdout)
        self.assertIn("bound=0", rg6d.stdout)

        # 11. Finding 7: goal eq:0010:00 holds at power-on before reset overwrites $10=1 -> bound=0!
        reset7 = bytes([
            0x78, 0xD8, 0xA2, 0xFF, 0x9A,
            0xA9, 0x01, 0x85, 0x10,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x0E, 0x80,
        ])
        nmi7 = bytes([0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40])
        rom7 = self.write_file("r7.nes", build_nrom128(reset7, nmi7))
        c7 = os.path.join(self.tmp.name, "r7.cert")
        rg7 = self.run_abs("gen-cert", "--rom", rom7, "--goal", "eq:0010:00", "--clock", "all", "--out", c7, "--max-depth", "5")
        self.assertIn("bound=0", rg7.stdout)
        # Tamper bound_T to 1 -> lift_abs_check must reject (mid-reset goal)!
        with open(c7, "rb") as f:
            c7_bad = bytearray(f.read())
        struct.pack_into("<I", c7_bad, 12, 1)
        rc7_bad = self.run_check("--rom", rom7, "--cert", self.write_file("r7_bad.cert", c7_bad),
                                 "--clock", "all", "--ram-fill", "00", "--goal", "eq:0010:00")
        self.assertNotEqual(rc7_bad.returncode, 0)

        # 12. Finding 8: lift_abs_check refuses mismatched goal/clock/ram-fill and echoes them in CERT_OK.
        rc8_bad_goal = self.run_check("--rom", rom1, "--cert", c1, "--clock", "all", "--ram-fill", "00", "--goal", "eq:0010:02")
        self.assertNotEqual(rc8_bad_goal.returncode, 0)
        self.assertIn("header goal=", rc8_bad_goal.stderr.lower())
        rc8_bad_clock = self.run_check("--rom", rom1, "--cert", c1, "--clock", "start", "--ram-fill", "00", "--goal", "eq:0010:01")
        self.assertNotEqual(rc8_bad_clock.returncode, 0)
        self.assertIn("header clock_mode=", rc8_bad_clock.stderr.lower())
        rc8_bad_fill = self.run_check("--rom", rom1, "--cert", c1, "--clock", "all", "--ram-fill", "FF", "--goal", "eq:0010:01")
        self.assertNotEqual(rc8_bad_fill.returncode, 0)
        self.assertIn("header ram_fill=", rc8_bad_fill.stderr.lower())

    def test_differential_pad_sweep_synthetic(self):
        # Differential check across all 256 P1 concrete pad values vs (Top, Top) on branching
        # pad-reading ROMs that mirror Findings 1, 1b, 2, 2b, and 6c.
        cases = [
            ("diff_r1", self._build_repro1_rom(hide_brk=False), 0),
            ("diff_r1b", self._build_repro1_rom(hide_brk=True), 1),
            ("diff_r2", self._build_repro2_rom(plp_clear_i=False), 0),
            ("diff_r2b", self._build_repro2_rom(plp_clear_i=True), 1),
            ("diff_r6c", self._build_repro6c_rom(), 0),
        ]
        for name, rom_bytes, expect_abs_unsafe in cases:
            rp = self.write_file(f"{name}.nes", rom_bytes)
            r = self.run_abs("diff-pad", "--rom", rp, "--from-reset", "--all-p1", "--threads", "2")
            self.assertEqual(r.returncode, 0, f"{name}: {r.stdout}\n{r.stderr}")
            self.assertIn("DIFF_PAD_OK", r.stdout, name)
            self.assertIn("fails=0", r.stdout, name)
            self.assertIn(f"abs_unsafes={expect_abs_unsafe}", r.stdout, f"{name}: {r.stdout}")

    def test_checker_untested_conditions_review_s7(self):
        # Directly verify EVERY condition listed in Review §7 through lift_abs_check itself!
        # Start from a clean 2-step counting ROM and valid certificate.
        nmi_ok = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA5, 0x10, 0xC9, 0x02, 0xB0, 0x02, 0xE6, 0x10,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom_ok_bytes = build_nrom128(STD_RESET, nmi_ok)
        rom_ok = self.write_file("s7_ok.nes", rom_ok_bytes)
        cert_ok = os.path.join(self.tmp.name, "s7_ok.cert")
        rg = self.run_abs("gen-cert", "--rom", rom_ok, "--goal", "eq:0010:02", "--clock", "all", "--out", cert_ok, "--max-depth", "10")
        self.assertEqual(rg.returncode, 0, rg.stdout + rg.stderr)
        chk_ok = ("--clock", "all", "--ram-fill", "00", "--goal", "eq:0010:02")
        self.assertEqual(self.run_check("--rom", rom_ok, "--cert", cert_ok, *chk_ok).returncode, 0)
        with open(cert_ok, "rb") as f:
            orig = bytes(f.read())

        HEADER_SIZE = 2720
        RECORD_SIZE = 8232
        PHASE_OFF = 8228

        # 1. has_unsafe directly in lift_abs_check (BRK in NMI on retargeted cert)
        rom_brk_bytes = build_nrom128(STD_RESET, bytes([0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20, 0x00, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40]))
        rom_brk = self.write_file("s7_brk.nes", rom_brk_bytes)
        cert_brk = self.write_file("s7_brk.cert", retarget_cert_rom_hashes(orig, rom_brk_bytes))
        r_brk = self.run_check("--rom", rom_brk, "--cert", cert_brk, *chk_ok)
        self.assertNotEqual(r_brk.returncode, 0)
        self.assertIn("condition 5 (safety)", r_brk.stderr.lower())

        # 2. gave_up directly in lift_abs_check (STA $0200,X with unknown X > write_limit)
        nmi_gu = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xAE, 0x02, 0x20,              # LDX $2002 -> X = Top (256 targets > write_limit=32!)
            0x9D, 0x00, 0x02,              # STA $0200,X -> GIVEUP_WRITE_LIMIT!
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom_gu_bytes = build_nrom128(STD_RESET, nmi_gu)
        rom_gu = self.write_file("s7_gu.nes", rom_gu_bytes)
        cert_gu = self.write_file("s7_gu.cert", retarget_cert_rom_hashes(orig, rom_gu_bytes))
        r_gu = self.run_check("--rom", rom_gu, "--cert", cert_gu, *chk_ok)
        self.assertNotEqual(r_gu.returncode, 0)
        self.assertIn("condition 5 (give-up)", r_gu.stderr.lower())

        # 3. Condition 4b: mid-step goal met ($10=2) and cleared back to 1 before RTI!
        nmi_mid = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x02, 0x85, 0x10,        # $10 = 2 (HITS GOAL MID-STEP!)
            0xA9, 0x01, 0x85, 0x10,        # $10 = 1 (clears goal before RTI!)
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom_mid_bytes = build_nrom128(STD_RESET, nmi_mid)
        rom_mid = self.write_file("s7_mid.nes", rom_mid_bytes)
        cert_mid = self.write_file("s7_mid.cert", retarget_cert_rom_hashes(orig, rom_mid_bytes))
        r_mid = self.run_check("--rom", rom_mid, "--cert", cert_mid, *chk_ok)
        self.assertNotEqual(r_mid.returncode, 0)
        self.assertIn("condition 4", r_mid.stderr.lower())

        # 4. Reset failure directly in lift_abs_check (BRK in reset)
        rom_rfail_bytes = build_nrom128(bytes([0x78, 0x00]), nmi_ok)
        rom_rfail = self.write_file("s7_rfail.nes", rom_rfail_bytes)
        cert_rfail = self.write_file("s7_rfail.cert", retarget_cert_rom_hashes(orig, rom_rfail_bytes))
        r_rfail = self.run_check("--rom", rom_rfail, "--cert", cert_rfail, *chk_ok)
        self.assertNotEqual(r_rfail.returncode, 0)
        self.assertIn("reset", r_rfail.stderr.lower())

        # 5. Mid-reset goal met and cleared before idle
        reset_mid = bytes([
            0x78, 0xD8, 0xA2, 0xFF, 0x9A,
            0xA9, 0x02, 0x85, 0x10,        # hits goal eq:0010:02 mid-reset!
            0xA9, 0x00, 0x85, 0x10,        # clears before idle
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x12, 0x80,
        ])
        rom_rmid_bytes = build_nrom128(reset_mid, nmi_ok)
        rom_rmid = self.write_file("s7_rmid.nes", rom_rmid_bytes)
        cert_rmid = self.write_file("s7_rmid.cert", retarget_cert_rom_hashes(orig, rom_rmid_bytes))
        r_rmid = self.run_check("--rom", rom_rmid, "--cert", cert_rmid, *chk_ok)
        self.assertNotEqual(r_rmid.returncode, 0)
        self.assertIn("reset", r_rmid.stderr.lower())

        # 6. Header & canonicality checks:
        # 6a. prg_sha1 corrupted alone (rom_sha1 untouched)
        b_prg = bytearray(orig); b_prg[52] ^= 0xFF
        self.assertNotEqual(self.run_check("--rom", rom_ok, "--cert", self.write_file("h_prg.cert", b_prg), *chk_ok).returncode, 0)
        # 6b. bad magic
        b_mag = bytearray(orig); b_mag[0] = ord('X')
        self.assertNotEqual(self.run_check("--rom", rom_ok, "--cert", self.write_file("h_mag.cert", b_mag), *chk_ok).returncode, 0)
        # 6c. bad version
        b_ver = bytearray(orig); struct.pack_into("<I", b_ver, 8, 99)
        self.assertNotEqual(self.run_check("--rom", rom_ok, "--cert", self.write_file("h_ver.cert", b_ver), *chk_ok).returncode, 0)
        # 6d. truncated file & trailing bytes
        self.assertNotEqual(self.run_check("--rom", rom_ok, "--cert", self.write_file("h_trunc.cert", orig[:-4]), *chk_ok).returncode, 0)
        self.assertNotEqual(self.run_check("--rom", rom_ok, "--cert", self.write_file("h_trail.cert", orig + b"\x00"), *chk_ok).returncode, 0)
        # 6e. non-canonical AbsState (val bit set where mask bit is 0 in member 1 RAM byte 0)
        b_can = bytearray(orig)
        b_can[HEADER_SIZE + RECORD_SIZE + 0] = 0xFF      # ram_val[0] = 0xFF
        b_can[HEADER_SIZE + RECORD_SIZE + 2048] = 0x00   # ram_mask[0] = 0x00 (non-canonical!)
        self.assertNotEqual(self.run_check("--rom", rom_ok, "--cert", self.write_file("h_can.cert", b_can), *chk_ok).returncode, 0)
        # 6f. invalid phase (phase=2) and non-zero phase in ALL_STEPS
        b_ph2 = bytearray(orig); b_ph2[HEADER_SIZE + RECORD_SIZE + PHASE_OFF] = 2
        self.assertNotEqual(self.run_check("--rom", rom_ok, "--cert", self.write_file("h_ph2.cert", b_ph2), *chk_ok).returncode, 0)
        b_ph1 = bytearray(orig); b_ph1[HEADER_SIZE + RECORD_SIZE + PHASE_OFF] = 1
        self.assertNotEqual(self.run_check("--rom", rom_ok, "--cert", self.write_file("h_ph1.cert", b_ph1), *chk_ok).returncode, 0)
        # 6g. post-reset state_subset mismatch (corrupt RAM byte $00 of init member from $00 to $FF)
        b_sub = bytearray(orig)
        b_sub[HEADER_SIZE + RECORD_SIZE + 0] = 0xFF
        b_sub[HEADER_SIZE + RECORD_SIZE + 2048 + 0] = 0xFF
        b_sub[HEADER_SIZE + RECORD_SIZE + 4096 + 0] = 0xFF
        b_sub[HEADER_SIZE + RECORD_SIZE + 6144 + 0] = 0xFF
        r_sub = self.run_check("--rom", rom_ok, "--cert", self.write_file("h_sub.cert", b_sub), *chk_ok)
        self.assertNotEqual(r_sub.returncode, 0)
        self.assertIn("condition 1", r_sub.stderr.lower())

    def test_private_image_diff_pad(self):
        # Optional private differential test driven by an external parameter file.
        args_file = os.path.expanduser(
            os.environ.get("RATNES_ABS_DIFF_PAD_ARGS", DEFAULT_PRIVATE_DIFF_PAD_ARGS)
        )
        if not os.path.isfile(args_file):
            self.skipTest("private parameter file absent (set RATNES_ABS_DIFF_PAD_ARGS)")
        with open(args_file) as f:
            lines = [l.rstrip("\n") for l in f if l.strip()]
        self.assertTrue(lines and lines[0].startswith("expect: "), "bad parameter file")
        expect = lines[0][len("expect: "):]
        extra = [os.path.expanduser(a) if a.startswith("~") else a for a in lines[1:]]
        for i, a in enumerate(extra):
            if a in ("--rom", "--step-pad", "--cert") and i + 1 < len(extra):
                if not os.path.isfile(extra[i + 1]):
                    self.skipTest(f"private input absent: {extra[i + 1]}")
        r = self.run_abs("diff-pad", *extra, timeout=180)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(expect, r.stdout)
        self.assertIn("fails=0", r.stdout)

    def test_private_image_replay_vs_exact(self):
        # Runs only when a private parameter file is present outside the repository:
        # first line "expect: TEXT", then one CLI argument per line for replay-exact
        # (with "~" expanded in path arguments).
        args_file = os.path.expanduser(
            os.environ.get("RATNES_ABS_REPLAY_ARGS", DEFAULT_PRIVATE_REPLAY_ARGS)
        )
        if not os.path.isfile(args_file):
            self.skipTest("private parameter file absent (set RATNES_ABS_REPLAY_ARGS)")
        with open(args_file) as f:
            lines = [l.rstrip("\n") for l in f if l.strip()]
        self.assertTrue(lines and lines[0].startswith("expect: "), "bad parameter file")
        expect = lines[0][len("expect: "):]
        extra = [os.path.expanduser(a) if a.startswith("~") else a for a in lines[1:]]
        for i, a in enumerate(extra):
            if a in ("--rom", "--step-pad") and i + 1 < len(extra):
                if not os.path.isfile(extra[i + 1]):
                    self.skipTest(f"private input absent: {extra[i + 1]}")
        r = self.run_abs("replay-exact", *extra, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(expect, r.stdout)
        self.assertIn("giveups=0 unsafes=0", r.stdout)


if __name__ == "__main__":
    unittest.main()
