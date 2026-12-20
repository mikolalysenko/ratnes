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


def build_nrom128(reset_code, nmi_code, reset_addr=0x8000, nmi_addr=0x8100):
    """Build a 16 KiB mapper-0 iNES image using tests/harness.py."""
    prg = bytearray([0xEA] * 16384)
    prg[reset_addr - 0x8000 : reset_addr - 0x8000 + len(reset_code)] = reset_code
    prg[nmi_addr - 0x8000 : nmi_addr - 0x8000 + len(nmi_code)] = nmi_code
    struct.pack_into("<HHH", prg, 0x3FFA, nmi_addr, reset_addr, reset_addr)
    return harness.ines(bytes(prg), mapper=0)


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

        rc = self.run_check("--rom", rom_path, "--cert", cert_path)
        self.assertEqual(rc.returncode, 0, rc.stdout + rc.stderr)
        self.assertIn("CERT_OK bound=10", rc.stdout)

        # Now tamper with the certificate in 5 distinct ways and verify lift_abs_check rejects each!
        with open(cert_path, "rb") as f:
            orig = bytearray(f.read())

        HEADER_SIZE = 2200
        RECORD_SIZE = 4128
        self.assertEqual((len(orig) - HEADER_SIZE) % RECORD_SIZE, 0)
        n_members = struct.unpack_from("<I", orig, 16)[0]
        self.assertGreaterEqual(n_members, 11)

        # Tamper 1: inflate bound_T from 10 to 11 (Condition 1 failure)
        t1 = bytearray(orig)
        struct.pack_into("<I", t1, 12, 11)
        p1 = self.write_file("t1.cert", t1)
        r1 = self.run_check("--rom", rom_path, "--cert", p1)
        self.assertNotEqual(r1.returncode, 0)
        self.assertIn("condition 1", r1.stderr.lower())

        # Tamper 2: inflate h of init member (index 1) from 10 to 11 (Condition 2 failure)
        t2 = bytearray(orig)
        struct.pack_into("<I", t2, HEADER_SIZE + RECORD_SIZE + 4120, 11)
        p2 = self.write_file("t2.cert", t2)
        r2 = self.run_check("--rom", rom_path, "--cert", p2)
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("condition 2", r2.stderr.lower())

        # Tamper 3: set h = 1 on Top member (index 0) (Condition 4 failure)
        t3 = bytearray(orig)
        struct.pack_into("<I", t3, HEADER_SIZE + 4120, 1)
        p3 = self.write_file("t3.cert", t3)
        r3 = self.run_check("--rom", rom_path, "--cert", p3)
        self.assertNotEqual(r3.returncode, 0)
        self.assertIn("condition 4", r3.stderr.lower())

        # Tamper 4: clear is_top on member 0 (Condition 5 failure)
        t4 = bytearray(orig)
        t4[HEADER_SIZE + 4098] = 0
        p4 = self.write_file("t4.cert", t4)
        r4 = self.run_check("--rom", rom_path, "--cert", p4)
        self.assertNotEqual(r4.returncode, 0)
        self.assertIn("condition 5", r4.stderr.lower())

        # Tamper 5: corrupt ROM SHA-1 in header
        t5 = bytearray(orig)
        t5[32] ^= 0xFF
        p5 = self.write_file("t5.cert", t5)
        r5 = self.run_check("--rom", rom_path, "--cert", p5)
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

        rc = self.run_check("--rom", rom_a, "--cert", cert_a)
        self.assertEqual(rc.returncode, 0, rc.stdout + rc.stderr)
        self.assertIn("CERT_OK bound=8", rc.stdout)

        # Tamper once per checker condition (Conditions 1..5) on the AFTER_START certificate:
        with open(cert_a, "rb") as f:
            orig = bytearray(f.read())
        HEADER_SIZE = 2200
        RECORD_SIZE = 4128
        n_members = struct.unpack_from("<I", orig, 16)[0]
        init_idx = struct.unpack_from("<I", orig, 20)[0]

        def rec_off(i):
            return HEADER_SIZE + i * RECORD_SIZE

        # Find a phase-0 non-init member and a phase-1 non-Top member with h > 1.
        p0_other = None
        p1_mid = None
        for i in range(n_members):
            is_top = orig[rec_off(i) + 4098]
            h = struct.unpack_from("<I", orig, rec_off(i) + 4120)[0]
            ph = orig[rec_off(i) + 4124]
            if not is_top and ph == 0 and i != init_idx and p0_other is None:
                p0_other = i
            if not is_top and ph == 1 and h >= 2 and p1_mid is None:
                p1_mid = i
        self.assertIsNotNone(p0_other)
        self.assertIsNotNone(p1_mid)

        # Condition 1 tamper: flip init member phase from 0 to 1
        c1 = bytearray(orig)
        c1[rec_off(init_idx) + 4124] = 1
        r = self.run_check("--rom", rom_a, "--cert", self.write_file("c1.cert", c1))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("condition 1", r.stderr.lower())

        # Condition 2a tamper (phase-0 no-Start drop): reduce p0_other's h from 8 to 7
        c2a = bytearray(orig)
        struct.pack_into("<I", c2a, rec_off(p0_other) + 4120, 7)
        r = self.run_check("--rom", rom_a, "--cert", self.write_file("c2a.cert", c2a))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("condition 2", r.stderr.lower())

        # Condition 2b tamper (phase-0 Start edge): raise all phase-0 h from 8 to 9 (breaks Start -> phase 1)
        c2b = bytearray(orig)
        struct.pack_into("<I", c2b, 12, 9)
        for i in range(n_members):
            if c2b[rec_off(i) + 4124] == 0:
                struct.pack_into("<I", c2b, rec_off(i) + 4120, 9)
        r = self.run_check("--rom", rom_a, "--cert", self.write_file("c2b.cert", c2b))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("condition 2", r.stderr.lower())

        # Condition 3 tamper (phase-1 edge): raise p1_mid's h by +1
        c3 = bytearray(orig)
        h_old = struct.unpack_from("<I", c3, rec_off(p1_mid) + 4120)[0]
        struct.pack_into("<I", c3, rec_off(p1_mid) + 4120, h_old + 1)
        r = self.run_check("--rom", rom_a, "--cert", self.write_file("c3.cert", c3))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("condition 3", r.stderr.lower())

        # Condition 4 tamper (end condition): force p1_mid's $10 to goal value 8 while h > 0
        c4 = bytearray(orig)
        c4[rec_off(p1_mid) + 0x10] = 0x08
        c4[rec_off(p1_mid) + 2048 + 0x10] = 0xFF
        r = self.run_check("--rom", rom_a, "--cert", self.write_file("c4.cert", c4))
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("condition 4", r.stderr.lower())

        # Condition 5 tamper (Top phase / safety): flip Top's phase from 1 to 0
        c5 = bytearray(orig)
        c5[rec_off(0) + 4124] = 0
        r = self.run_check("--rom", rom_a, "--cert", self.write_file("c5.cert", c5))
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
        rc_b = self.run_check("--rom", rom_b, "--cert", cert_b)
        self.assertEqual(rc_b.returncode, 0, rc_b.stdout + rc_b.stderr)
        self.assertIn("CERT_OK bound=5", rc_b.stdout)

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
        rc_p = self.run_check("--rom", rom_a, "--cert", cert_part, "--threads", "2")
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
        rc_c = self.run_check("--rom", rom_c, "--cert", cert_c, "--threads", "2")
        self.assertEqual(rc_c.returncode, 0, rc_c.stdout + rc_c.stderr)
        self.assertIn("CERT_OK bound=4", rc_c.stdout)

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
        self.assertIn("max_unk_ram=0 giveups=0 unsafes=0", r.stdout)


if __name__ == "__main__":
    unittest.main()
