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
  5. Skipped without the private SMB image: all-bits-known replay against tools/lift/exact.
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

DEFAULT_SMB_ROM = "~/.cache/ratnes/work/lift/rom/smb.nes"
DEFAULT_SMB_STEP_PAD = "~/.cache/ratnes/work/lift/exact/step_pads/1715.step.pad"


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

        # Tamper 3: set h = 1 on Top member (index 0) (Condition 3 failure)
        t3 = bytearray(orig)
        struct.pack_into("<I", t3, HEADER_SIZE + 4120, 1)
        p3 = self.write_file("t3.cert", t3)
        r3 = self.run_check("--rom", rom_path, "--cert", p3)
        self.assertNotEqual(r3.returncode, 0)
        self.assertIn("condition 3", r3.stderr.lower())

        # Tamper 4: clear is_top on member 0 (Condition 4 failure)
        t4 = bytearray(orig)
        t4[HEADER_SIZE + 4098] = 0
        p4 = self.write_file("t4.cert", t4)
        r4 = self.run_check("--rom", rom_path, "--cert", p4)
        self.assertNotEqual(r4.returncode, 0)
        self.assertIn("condition 4", r4.stderr.lower())

        # Tamper 5: corrupt ROM SHA-1 in header
        t5 = bytearray(orig)
        t5[32] ^= 0xFF
        p5 = self.write_file("t5.cert", t5)
        r5 = self.run_check("--rom", rom_path, "--cert", p5)
        self.assertNotEqual(r5.returncode, 0)
        self.assertIn("sha-1", r5.stderr.lower())

    def test_private_smb_replay_vs_exact(self):
        rom_path = os.path.expanduser(os.environ.get("RATNES_SMB_ROM", DEFAULT_SMB_ROM))
        pad_path = os.path.expanduser(DEFAULT_SMB_STEP_PAD)
        if not (os.path.isfile(rom_path) and os.path.isfile(pad_path)):
            self.skipTest("private SMB image or step pad absent")
        r = self.run_abs(
            "replay-exact",
            "--rom", rom_path,
            "--step-pad", pad_path,
            "--max-steps", "500",
            timeout=60,
        )
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("REPLAY_EXACT_OK steps=500/500", r.stdout)
        self.assertIn("max_unk_ram=0 giveups=0 unsafes=0", r.stdout)


if __name__ == "__main__":
    unittest.main()
