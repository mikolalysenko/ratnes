"""Tests for the VSA static analyser, standalone certificate checker, and exact L interpreter."""
import os
import shutil
import struct
import subprocess
import tempfile
import unittest

from tests.harness import ines

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VSA_DIR = os.path.join(ROOT, "tools", "lift", "vsa")


def find_cc():
    for cc in (os.environ.get("CC"), "cc", "clang", "gcc"):
        if cc and shutil.which(cc):
            return cc
    return None


def make_nrom(reset_code, nmi_code, extra_chunks=None, reset_addr=0x8000, nmi_addr=0x8040):
    """Build a 16 KiB NROM image via harness.ines with given Reset/NMI handlers."""
    prg = bytearray([0xEA] * 16384)
    prg[reset_addr - 0x8000 : reset_addr - 0x8000 + len(reset_code)] = reset_code
    prg[nmi_addr - 0x8000 : nmi_addr - 0x8000 + len(nmi_code)] = nmi_code
    if extra_chunks:
        for addr, chunk in extra_chunks.items():
            prg[addr - 0x8000 : addr - 0x8000 + len(chunk)] = chunk
    # 6502 vectors at $FFFA-$FFFF (offset $3FFA in mirrored 16 KiB PRG bank)
    struct.pack_into("<HHH", prg, 0x3FFA, nmi_addr, reset_addr, reset_addr)
    return ines(prg)


def std_reset(idle_addr=0x800E):
    """Reset routine: SEI, CLD, LDX #$FF, TXS, LDA #$00, STA $10, LDA #$80, STA $2000, JMP idle."""
    return bytes([
        0x78,                    # SEI
        0xD8,                    # CLD
        0xA2, 0xFF,              # LDX #$FF
        0x9A,                    # TXS
        0xA9, 0x00,              # LDA #$00
        0x85, 0x10,              # STA $10
        0xA9, 0x80,              # LDA #$80
        0x8D, 0x00, 0x20,        # STA $2000 (enable NMI)
        0x4C, idle_addr & 0xFF, (idle_addr >> 8) & 0xFF,  # JMP idle_addr
    ])


def jump_engine_code(ret_zp=0x04, dst_zp=0x06):
    """Standard 6502 return-address jump-table dispatcher (no hard-coded address)."""
    return bytes([
        0x0A,                    # ASL A
        0xA8,                    # TAY
        0x68,                    # PLA
        0x85, ret_zp,            # STA ret_zp
        0x68,                    # PLA
        0x85, ret_zp + 1,        # STA ret_zp+1
        0xC8,                    # INY
        0xB1, ret_zp,            # LDA (ret_zp),Y
        0x85, dst_zp,            # STA dst_zp
        0xC8,                    # INY
        0xB1, ret_zp,            # LDA (ret_zp),Y
        0x85, dst_zp + 1,        # STA dst_zp+1
        0x6C, dst_zp, 0x00,      # JMP (dst_zp)
    ])


class TestLiftVSA(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = find_cc()
        if not cc:
            raise unittest.SkipTest("no C compiler available")
        cls._tmpdir = tempfile.TemporaryDirectory()
        cls.bin_dir = cls._tmpdir.name
        cls.bins = {}
        for name in ("vsa", "check", "exact", "test_transfer"):
            src = os.path.join(VSA_DIR, f"{name}.c")
            out = os.path.join(cls.bin_dir, name)
            res = subprocess.run(
                [cc, "-O2", "-Wall", "-Wextra", src, "-o", out],
                capture_output=True, text=True, check=False,
            )
            if res.returncode != 0:
                cls._tmpdir.cleanup()
                raise RuntimeError(f"Failed to compile {name}.c:\n{res.stderr}")
            cls.bins[name] = out

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "_tmpdir"):
            cls._tmpdir.cleanup()

    def _write_rom(self, name, data):
        path = os.path.join(self.bin_dir, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def test_transfer_functions_exhaustive(self):
        res = subprocess.run([self.bins["test_transfer"]], capture_output=True, text=True, timeout=30)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("TRANSFER_OK", res.stdout)

    def test_synthetic_masked_index(self):
        # NMI: disable NMI, read $2002, LDA $4016, AND #$03, TAX, INC $10,X, enable NMI, RTI
        nmi = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # LDA #$00; STA $2000
            0xAD, 0x02, 0x20,              # LDA $2002
            0xAD, 0x16, 0x40,              # LDA $4016
            0x29, 0x03,                    # AND #$03
            0xAA,                          # TAX
            0xF6, 0x10,                    # INC $10,X
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # LDA #$80; STA $2000
            0x40,                          # RTI
        ])
        rom = self._write_rom("masked.nes", make_nrom(std_reset(), nmi))
        cert = os.path.join(self.bin_dir, "masked.cert")

        r1 = subprocess.run(
            [self.bins["vsa"], rom, "--write-cert", cert, "--dump-ram", "0010-0015"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(r1.returncode, 0, r1.stderr + r1.stdout)
        self.assertIn("status: CONVERGED_CLEAN", r1.stdout)
        # $10..$13 written; $14 and $15 stay constant $00
        self.assertIn("$0014: cnt=1[00..00]{00}", r1.stdout)
        self.assertIn("$0015: cnt=1[00..00]{00}", r1.stdout)

        r2 = subprocess.run([self.bins["check"], rom, cert], capture_output=True, text=True, timeout=30)
        self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
        self.assertIn("CERT_OK", r2.stdout)

        r3 = subprocess.run([self.bins["exact"], "sample-cert", rom, cert, "200", "7"], capture_output=True, text=True, timeout=30)
        self.assertEqual(r3.returncode, 0, r3.stderr + r3.stdout)
        self.assertIn("SAMPLE_OK", r3.stdout)

    def test_synthetic_compare_bounded_index(self):
        # NMI: disable NMI, read $2002, LDA $4016, CMP #$05, BCS +3 (skip), TAX, INC $20,X, enable NMI, RTI
        nmi = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # LDA #$00; STA $2000
            0xAD, 0x02, 0x20,              # LDA $2002
            0xAD, 0x16, 0x40,              # LDA $4016
            0xC9, 0x05,                    # CMP #$05
            0xB0, 0x03,                    # BCS +3 (skip TAX; INC $20,X)
            0xAA,                          # TAX
            0xF6, 0x20,                    # INC $20,X
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # LDA #$80; STA $2000
            0x40,                          # RTI
        ])
        rom = self._write_rom("cmp_bounded.nes", make_nrom(std_reset(), nmi))
        cert = os.path.join(self.bin_dir, "cmp_bounded.cert")

        r1 = subprocess.run(
            [self.bins["vsa"], rom, "--write-cert", cert, "--dump-ram", "0020-0026"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(r1.returncode, 0, r1.stderr + r1.stdout)
        self.assertIn("status: CONVERGED_CLEAN", r1.stdout)
        # $20..$24 incremented, $25..$26 untouched
        self.assertIn("$0024: cnt=256[00..FF]", r1.stdout)
        self.assertIn("$0025: cnt=1[00..00]{00}", r1.stdout)

        r2 = subprocess.run([self.bins["check"], rom, cert], capture_output=True, text=True, timeout=30)
        self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
        self.assertIn("CERT_OK", r2.stdout)

        r3 = subprocess.run([self.bins["exact"], "sample-cert", rom, cert, "200", "11"], capture_output=True, text=True, timeout=30)
        self.assertEqual(r3.returncode, 0, r3.stderr + r3.stdout)
        self.assertIn("SAMPLE_OK", r3.stdout)

    def test_synthetic_jump_engine_table(self):
        # Put JumpEngine at $8100, handlers at $8200/$8210/$8220/$8230, dispatch helper at $8080
        je_addr = 0x8100
        disp_addr = 0x8080
        h0, h1, h2, h3 = 0x8200, 0x8210, 0x8220, 0x8230
        nmi = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # LDA #$00; STA $2000
            0xAD, 0x02, 0x20,              # LDA $2002
            0xAD, 0x16, 0x40,              # LDA $4016
            0x29, 0x03,                    # AND #$03
            0x20, disp_addr & 0xFF, disp_addr >> 8,  # JSR disp_addr
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # LDA #$80; STA $2000
            0x40,                          # RTI
        ])
        disp = bytes([0x20, je_addr & 0xFF, je_addr >> 8]) + struct.pack("<HHHH", h0, h1, h2, h3)
        chunks = {
            je_addr: jump_engine_code(),
            disp_addr: disp,
            h0: bytes([0xE6, 0x30, 0x60]),  # INC $30; RTS
            h1: bytes([0xE6, 0x31, 0x60]),  # INC $31; RTS
            h2: bytes([0xE6, 0x32, 0x60]),  # INC $32; RTS
            h3: bytes([0xE6, 0x33, 0x60]),  # INC $33; RTS
        }
        rom = self._write_rom("je_bounded.nes", make_nrom(std_reset(), nmi, chunks))
        cert = os.path.join(self.bin_dir, "je_bounded.cert")

        r1 = subprocess.run(
            [self.bins["vsa"], rom, "--write-cert", cert, "--dump-ram", "0030-0035"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(r1.returncode, 0, r1.stderr + r1.stdout)
        self.assertIn("status: CONVERGED_CLEAN", r1.stdout)
        self.assertIn("jump_engine_sites=1", r1.stdout)
        self.assertIn("$8080: A_count=4 min=0 max=3 vals={00,01,02,03}", r1.stdout)
        self.assertIn("$0034: cnt=1[00..00]{00}", r1.stdout)

        r2 = subprocess.run([self.bins["check"], rom, cert], capture_output=True, text=True, timeout=30)
        self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
        self.assertIn("CERT_OK", r2.stdout)

        r3 = subprocess.run([self.bins["exact"], "sample-cert", rom, cert, "200", "19"], capture_output=True, text=True, timeout=30)
        self.assertEqual(r3.returncode, 0, r3.stderr + r3.stdout)
        self.assertIn("SAMPLE_OK", r3.stdout)

        # Verify tampering rejection on this certificate!
        with open(cert, "rb") as f:
            raw = bytearray(f.read())

        # Tamper 1: flip a byte inside a node's state payload
        tampered_state = bytearray(raw)
        tampered_state[len(tampered_state) // 2] ^= 0xFF
        p1 = os.path.join(self.bin_dir, "tamper_state.cert")
        with open(p1, "wb") as f:
            f.write(tampered_state)
        t1 = subprocess.run([self.bins["check"], rom, p1], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(t1.returncode, 0, "checker accepted tampered node state")
        self.assertIn("CERT_FAIL", t1.stderr)

        # Tamper 2: truncate certificate (missing transition records)
        p2 = os.path.join(self.bin_dir, "tamper_trunc.cert")
        with open(p2, "wb") as f:
            f.write(raw[:-4])
        t2 = subprocess.run([self.bins["check"], rom, p2], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(t2.returncode, 0, "checker accepted truncated certificate")
        self.assertIn("CERT_FAIL", t2.stderr)

        # Tamper 3: wrong ROM (hash mismatch)
        other_rom = self._write_rom("other.nes", make_nrom(std_reset(), bytes([0x40])))
        t3 = subprocess.run([self.bins["check"], other_rom, cert], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(t3.returncode, 0, "checker accepted cert for wrong ROM")
        self.assertIn("ROM hash mismatch", t3.stderr)

        # Tamper 4: flip last target ID in the final body edge
        tampered_tgt = bytearray(raw)
        tampered_tgt[-4] ^= 0x01
        p4 = os.path.join(self.bin_dir, "tamper_tgt.cert")
        with open(p4, "wb") as f:
            f.write(tampered_tgt)
        t4 = subprocess.run([self.bins["check"], rom, p4], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(t4.returncode, 0, "checker accepted tampered target node ID")
        self.assertIn("CERT_FAIL", t4.stderr)

        # Tamper 5: corrupt header idle_pc
        tampered_hdr = bytearray(raw)
        tampered_hdr[16] ^= 0x01  # idle_pc low byte
        p5 = os.path.join(self.bin_dir, "tamper_hdr.cert")
        with open(p5, "wb") as f:
            f.write(tampered_hdr)
        t5 = subprocess.run([self.bins["check"], rom, p5], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(t5.returncode, 0, "checker accepted tampered idle_pc")
        self.assertIn("CERT_FAIL", t5.stderr)

    def test_synthetic_unbounded_index_reported(self):
        # Case A: Unbounded write into page 1 (hits active stack)
        nmi_wr = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # LDA #$00; STA $2000
            0xAD, 0x02, 0x20,              # LDA $2002
            0xAD, 0x16, 0x40,              # LDA $4016 (unbounded 0..255!)
            0xAA,                          # TAX
            0x9D, 0x00, 0x01,              # STA $0100,X (unbounded stack write!)
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # LDA #$80; STA $2000
            0x40,                          # RTI
        ])
        rom_wr = self._write_rom("unbounded_wr.nes", make_nrom(std_reset(), nmi_wr))
        r1 = subprocess.run([self.bins["vsa"], rom_wr, "--stop-on-error"], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r1.returncode, 0)
        self.assertTrue("stack" in r1.stdout or "unbounded write" in r1.stdout, r1.stdout)

        # Case B: Unbounded JumpEngine index jumping outside table/ROM
        je_addr, disp_addr, h0 = 0x8100, 0x8080, 0x8200
        nmi_je = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,
            0xAD, 0x02, 0x20,
            0xAD, 0x16, 0x40,              # LDA $4016 (unmasked!)
            0x20, disp_addr & 0xFF, disp_addr >> 8,
            0xA9, 0x80, 0x8D, 0x00, 0x20,
            0x40,
        ])
        # Table has 1 valid entry followed by $0000 (outside ROM!)
        disp = bytes([0x20, je_addr & 0xFF, je_addr >> 8]) + struct.pack("<HH", h0, 0x0000)
        chunks = { je_addr: jump_engine_code(), disp_addr: disp, h0: bytes([0x60]) }
        rom_je = self._write_rom("unbounded_je.nes", make_nrom(std_reset(), nmi_je, chunks))
        r2 = subprocess.run([self.bins["vsa"], rom_je, "--stop-on-error"], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r2.returncode, 0)
        self.assertIn("outside ROM", r2.stdout)

    def test_synthetic_side_condition_violation_reported(self):
        # NMI re-enables $2000 bit 7 WITHOUT reading $2002!
        nmi_bad = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # disable NMI
            0xEA,                          # NOP (missing LDA $2002!)
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # re-enable NMI -> side condition violation!
            0x40,                          # RTI
        ])
        rom = self._write_rom("bad_side_cond.nes", make_nrom(std_reset(), nmi_bad))
        r = subprocess.run([self.bins["vsa"], rom, "--stop-on-error"], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("side condition failed", r.stdout)

    def test_private_smb_reset_and_title_cert(self):
        rom = os.path.expanduser(
            os.environ.get("RATNES_SMB_ROM", "~/.cache/ratnes/work/lift/rom/smb.nes")
        )
        if not os.path.isfile(rom):
            self.skipTest("private ROM absent (set RATNES_SMB_ROM)")
        r_rst = subprocess.run([self.bins["exact"], "reset", rom], capture_output=True, text=True, timeout=30)
        self.assertEqual(r_rst.returncode, 0, r_rst.stderr + r_rst.stdout)
        self.assertIn("idle_pc=$8057", r_rst.stdout)

        cert = os.path.join(self.bin_dir, "smb_title_test.cert")
        r1 = subprocess.run(
            [
                self.bins["vsa"], rom,
                "--partition", "0770,0772,073C,071E,06E0,0773,071F",
                "--scope", "0770=00,0772!03",
                "--spec-x", "40",
                "--max-nodes", "131072",
                "--stop-on-error",
                "--write-cert", cert,
            ],
            capture_output=True, text=True, timeout=180,
        )
        self.assertEqual(r1.returncode, 0, r1.stderr + r1.stdout)
        self.assertIn("status: CONVERGED_CLEAN", r1.stdout)

        r2 = subprocess.run([self.bins["check"], rom, cert], capture_output=True, text=True, timeout=60)
        self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
        self.assertIn("CERT_OK", r2.stdout)

        r3 = subprocess.run(
            [self.bins["exact"], "sample-cert", rom, cert, "500", "99"],
            capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(r3.returncode, 0, r3.stderr + r3.stdout)
        self.assertIn("SAMPLE_OK", r3.stdout)


if __name__ == "__main__":
    unittest.main()
