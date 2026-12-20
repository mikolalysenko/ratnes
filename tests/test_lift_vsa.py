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
        # Exhaustive over byte pairs: seconds on a fast machine, minutes on a small shared builder.
        res = subprocess.run([self.bins["test_transfer"]], capture_output=True, text=True, timeout=600)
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
        # Put table dispatcher at $8100, handlers at $8200/$8210/$8220/$8230, dispatch helper at $8080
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

        # Case B: Unbounded table dispatch index jumping outside table/ROM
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

    def test_synthetic_ghost_bound_and_tampering(self):
        # Title/Demo loop ($10=0, $11 cycles 0->1->2->0 while Start not held on either port).
        # First step with Start held on P1 or P2 enters play ($10=1), increments $12,
        # and sets goal $13=$AA when $12 == 5 (exact lower bound N = 5 steps).
        nmi = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # 00: LDA #$00; STA $2000
            0xAD, 0x02, 0x20,              # 05: LDA $2002
            0xA9, 0x01, 0x8D, 0x16, 0x40,  # 08: LDA #$01; STA $4016 (strobe high)
            0xA9, 0x00, 0x8D, 0x16, 0x40,  # 0D: LDA #$00; STA $4016 (strobe low)
            0xA2, 0x08,                    # 12: LDX #$08
            0xAD, 0x16, 0x40,              # 14: LDA $4016
            0x4A,                          # 17: LSR A
            0x26, 0x14,                    # 18: ROL $14
            0xCA,                          # 1A: DEX
            0xD0, 0xF7,                    # 1B: BNE $8054 (-9)
            0xA2, 0x08,                    # 1D: LDX #$08
            0xAD, 0x17, 0x40,              # 1F: LDA $4017
            0x4A,                          # 22: LSR A
            0x26, 0x15,                    # 23: ROL $15
            0xCA,                          # 25: DEX
            0xD0, 0xF7,                    # 26: BNE $805F (-9)
            0xA5, 0x10,                    # 28: LDA $10 (mode)
            0xD0, 0x17,                    # 2A: BNE +23 ($43 play)
            0xA5, 0x14,                    # 2C: LDA $14
            0x05, 0x15,                    # 2E: ORA $15
            0x29, 0x10,                    # 30: AND #$10 (Start bit rolled MSB-first)
            0xD0, 0x0F,                    # 32: BNE +15 ($43 play)
            0xE6, 0x11,                    # 34: INC $11 (demo cycle 0->1->2->0)
            0xA5, 0x11,                    # 36: LDA $11
            0xC9, 0x03,                    # 38: CMP #$03
            0x90, 0x1B,                    # 3A: BCC +27 ($57 done)
            0xA9, 0x00, 0x85, 0x11,        # 3C: LDA #$00; STA $11
            0x4C, 0x97, 0x80,              # 40: JMP $8097 ($57 done)
            # 43 (play):
            0xA9, 0x01, 0x85, 0x10,        # 43: LDA #$01; STA $10
            0xE6, 0x12,                    # 47: INC $12
            0xA5, 0x12,                    # 49: LDA $12
            0xC9, 0x05,                    # 4B: CMP #$05
            0x90, 0x08,                    # 4D: BCC +8 ($57 done)
            0xA9, 0xAA, 0x85, 0x13,        # 4F: LDA #$AA; STA $13 (GOAL!)
            0xA9, 0x05, 0x85, 0x12,        # 53: LDA #$05; STA $12
            # 57 ($8097 done):
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # 57: LDA #$80; STA $2000
            0x40,                          # 5C: RTI
        ])
        rom = self._write_rom("ghost_bound.nes", make_nrom(std_reset(), nmi))
        cert = os.path.join(self.bin_dir, "ghost_bound.cert")

        # Bound N=5 MUST succeed and check cleanly
        r1 = subprocess.run(
            [self.bins["vsa"], rom, "--bound", "5", "--goal", "0013=AA",
             "--partition", "0010,0011", "--stop-on-error", "--write-cert", cert],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(r1.returncode, 0, r1.stderr + r1.stdout)
        self.assertIn("status: CONVERGED_CLEAN", r1.stdout)

        r2 = subprocess.run([self.bins["check"], rom, cert], capture_output=True, text=True, timeout=30)
        self.assertEqual(r2.returncode, 0, r2.stderr + r2.stdout)
        self.assertIn("CERT_OK: bound_n=5", r2.stdout)

        r3 = subprocess.run([self.bins["exact"], "sample-cert", rom, cert, "300", "29"], capture_output=True, text=True, timeout=30)
        self.assertEqual(r3.returncode, 0, r3.stderr + r3.stdout)
        self.assertIn("SAMPLE_OK", r3.stdout)

        # Bound N=6 MUST fail because goal is reachable at step 5 < 6!
        r_too_high = subprocess.run(
            [self.bins["vsa"], rom, "--bound", "6", "--goal", "0013=AA",
             "--partition", "0010,0011", "--stop-on-error"],
            capture_output=True, text=True, timeout=30,
        )
        self.assertNotEqual(r_too_high.returncode, 0, "vsa failed to reject over-claimed bound N=6")
        self.assertIn("goal", r_too_high.stdout.lower())

        # Certificate tampering tests on ghost-counter bound cert
        with open(cert, "rb") as f:
            raw = bytearray(f.read())
        _, _, _, n_scope, bound_n, n_goal, _, n_chunks, n_nodes, _, n_idle_e, _ = struct.unpack_from("<QHBBHBBIIIII", raw, 8)
        self.assertEqual(bound_n, 5)
        # Locate ghost_tick offset of a PRE_START idle node and an active idle node
        pos = 44 + n_scope * 4 + n_goal * 4
        for _ in range(n_chunks):
            clen, = struct.unpack_from("<H", raw, pos); pos += 2 + clen
        def skip_val(buf, p):
            t = buf[p]; p += 1
            if t in (0, 2): return p
            if t == 1: return p + 1
            if t == 3: return p + 1 + buf[p]
            if t == 4: return p + 32
            if t == 7: return p + 2
            raise AssertionError(f"bad val tag {t}")
        g0_off = g1_off = None
        for _ in range(n_nodes):
            _, is_idle, _ = struct.unpack_from("<HBB", raw, pos); pos += 4 + 32 * 4
            mlen, = struct.unpack_from("<H", raw, pos); pos += 2
            mstart = pos; pos += mlen
            if is_idle:
                p = mstart
                for _ in range(4): p = skip_val(raw, p)
                p += 10
                gt, = struct.unpack_from("<H", raw, p)
                if gt == 0 and g0_off is None: g0_off = (p, gt)
                elif 1 <= gt < bound_n and g1_off is None: g1_off = (p, gt)
        self.assertIsNotNone(g0_off)
        self.assertIsNotNone(g1_off)

        mutations = [
            ("bound_plus1",  lambda b: struct.pack_into("<H", b, 20, bound_n + 1)),
            ("ghost_plus1",  lambda b: struct.pack_into("<H", b, g1_off[0], g1_off[1] + 1)),
            ("ghost_minus1", lambda b: struct.pack_into("<H", b, g1_off[0], g1_off[1] - 1)),
            ("pre_to_1",     lambda b: struct.pack_into("<H", b, g0_off[0], 1)),
            ("drop_node",    lambda b: struct.pack_into("<I", b, 28, n_nodes - 1)),
            ("drop_edge",    lambda b: struct.pack_into("<I", b, 36, n_idle_e - 1)),
        ]
        for mname, fn in mutations:
            mut = bytearray(raw)
            fn(mut)
            mp = os.path.join(self.bin_dir, f"mut_{mname}.cert")
            with open(mp, "wb") as f:
                f.write(mut)
            rm = subprocess.run([self.bins["check"], rom, mp], capture_output=True, text=True, timeout=30)
            self.assertNotEqual(rm.returncode, 0, f"checker accepted mutation {mname}")
            self.assertIn("CERT_FAIL", rm.stderr)

    def test_synthetic_rel_diff_paired_counter(self):
        # A counter decremented with no test for zero, safe only because it moves in step with
        # a second byte:
        #   $21 = length counter ($FF when idle; initialized to 1..8 when <0; decremented each step)
        #   $20 = table index (initialized to 9 when $21 < 0; decremented before dispatch)
        # Dispatch table has 9 valid entries (0..8) and $0000 at index 9..255 (underflow to $FF fails!).
        reset = bytes([
            0x78, 0xD8, 0xA2, 0xFF, 0x9A,
            0xA9, 0xFF, 0x85, 0x21,        # $21 = $FF (inactive)
            0xA9, 0x00, 0x85, 0x20,        # $20 = $00
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # enable NMI
            0x4C, 0x12, 0x80,              # JMP $8012 (idle)
        ])
        je_addr, disp_addr, h_ok = 0x8100, 0x8140, 0x8200
        nmi = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # disable NMI
            0xAD, 0x02, 0x20,              # read $2002
            0xA5, 0x21,                    # LDA $21
            0x10, 0x0E,                    # BPL +14 (skip init -> DEC $20)
            0xAD, 0x16, 0x40,              # LDA $4016
            0x29, 0x07,                    # AND #$07
            0x18, 0x69, 0x01,              # CLC; ADC #$01 (len in 1..8)
            0x85, 0x21,                    # STA $21
            0xA9, 0x09, 0x85, 0x20,        # LDA #$09; STA $20
            # cont:
            0xC6, 0x20,                    # DEC $20 (8..0; underflows to $FF without RelDiff!)
            0xA5, 0x20,                    # LDA $20
            0x20, disp_addr & 0xFF, disp_addr >> 8,
            0xC6, 0x21,                    # DEC $21 (len-1..$FF)
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # enable NMI
            0x40,                          # RTI
        ])
        disp = bytes([0x20, je_addr & 0xFF, je_addr >> 8]) + struct.pack("<9H", *([h_ok] * 9)) + b"\x00\x00"
        chunks = { je_addr: jump_engine_code(), disp_addr: disp, h_ok: bytes([0x60]) }
        rom = self._write_rom("paired_cnt.nes", make_nrom(reset, nmi, chunks))
        cert = os.path.join(self.bin_dir, "paired_cnt.cert")

        # Without RelDiff: non-relational domain allows $20=0 with $21>=0 -> underflow $FF -> crashes!
        r_fail = subprocess.run([self.bins["vsa"], rom, "--stop-on-error"], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r_fail.returncode, 0, "expected counter underflow without --rel-diff")
        self.assertIn("FF}", r_fail.stdout)

        # With RelDiff 0020-0021: proves $20 stays in [0..8], never underflows, checks & samples cleanly!
        r_ok = subprocess.run(
            [self.bins["vsa"], rom, "--rel-diff", "0020-0021", "--stop-on-error",
             "--dump-ram", "0020-0021", "--write-cert", cert],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(r_ok.returncode, 0, r_ok.stderr + r_ok.stdout)
        self.assertIn("status: CONVERGED_CLEAN", r_ok.stdout)
        self.assertIn("$0020: cnt=9[00..08]", r_ok.stdout)

        rc = subprocess.run([self.bins["check"], rom, cert], capture_output=True, text=True, timeout=30)
        self.assertEqual(rc.returncode, 0, rc.stderr + rc.stdout)
        self.assertIn("CERT_OK", rc.stdout)

        rs = subprocess.run([self.bins["exact"], "sample-cert", rom, cert, "300", "31"], capture_output=True, text=True, timeout=30)
        self.assertEqual(rs.returncode, 0, rs.stderr + rs.stdout)
        self.assertIn("SAMPLE_OK", rs.stdout)

    def test_synthetic_rel_budget_once_only(self):
        # A counter incremented with no upper test, safe only because each watched cell is
        # consumed once:
        #   Buffer $50..$57 initially holds one watched byte ($56) at $53; counter $30=0.
        #   NMI picks arbitrary Y in 0..7, reads ($08),Y; if == $56, restores Y from $02,
        #   replaces ($08),Y with $23, dispatches on $30 (only entry 0 valid!), and INC $30.
        reset = bytes([
            0x78, 0xD8, 0xA2, 0xFF, 0x9A,
            0xA9, 0x50, 0x85, 0x08,        # ($08/$09) = $0050 (disjoint from dispatch dst_zp=$06)
            0xA9, 0x00, 0x85, 0x09,
            0xA9, 0x56, 0x85, 0x53,        # single watched byte at $53
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # enable NMI
            0x4C, 0x16, 0x80,              # JMP $8016 (idle)
        ])
        je_addr, disp_addr, h_hit = 0x8100, 0x8140, 0x8200
        nmi = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # 00: disable NMI
            0xAD, 0x02, 0x20,              # 05: read $2002
            0xAD, 0x16, 0x40,              # 08: LDA $4016
            0x29, 0x07,                    # 0B: AND #$07
            0x85, 0x02,                    # 0D: STA $02
            0xA8,                          # 0F: TAY
            0xB1, 0x08,                    # 10: LDA ($08),Y
            0xC9, 0x56,                    # 12: CMP #$56
            0xD0, 0x0B,                    # 14: BNE +11 ($21 done)
            0xA4, 0x02,                    # 16: LDY $02 (restore same Y!)
            0xA9, 0x23,                    # 18: LDA #$23
            0x91, 0x08,                    # 1A: STA ($08),Y (consume watched byte!)
            0xA5, 0x30,                    # 1C: LDA $30
            0x20, disp_addr & 0xFF, disp_addr >> 8,  # 1E: JSR disp
            # 21 (done):
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # 21: enable NMI
            0x40,                          # 26: RTI
        ])
        # Dispatch table: ONLY index 0 is valid ($8200); index 1 is $0000 (outside ROM!)
        disp = bytes([0x20, je_addr & 0xFF, je_addr >> 8]) + struct.pack("<HH", h_hit, 0x0000)
        chunks = {
            je_addr: jump_engine_code(),
            disp_addr: disp,
            h_hit: bytes([0xE6, 0x30, 0x60]),  # INC $30; RTS
        }
        rom = self._write_rom("once_budget.nes", make_nrom(reset, nmi, chunks))
        cert = os.path.join(self.bin_dir, "once_budget.cert")

        # Without RelBudget: $30 increments past 1 -> dispatch index 1 -> $0000 (outside ROM!)
        r_fail = subprocess.run([self.bins["vsa"], rom, "--stop-on-error"], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r_fail.returncode, 0, "expected counter overflow without --rel-budget")
        self.assertIn("outside ROM", r_fail.stdout)

        # With RelBudget 0030:0050-0057:56/5B: proves $30 in {0,1}, never dispatches >=1, checks & samples!
        r_ok = subprocess.run(
            [self.bins["vsa"], rom, "--rel-budget", "0030:0050-0057:56/5B", "--stop-on-error",
             "--dump-ram", "0030-0030", "--write-cert", cert],
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(r_ok.returncode, 0, r_ok.stderr + r_ok.stdout)
        self.assertIn("status: CONVERGED_CLEAN", r_ok.stdout)
        self.assertIn("$0030: cnt=2[00..01]{00,01}", r_ok.stdout)

        rc = subprocess.run([self.bins["check"], rom, cert], capture_output=True, text=True, timeout=30)
        self.assertEqual(rc.returncode, 0, rc.stderr + rc.stdout)
        self.assertIn("CERT_OK", rc.stdout)

        rs = subprocess.run([self.bins["exact"], "sample-cert", rom, cert, "300", "37"], capture_output=True, text=True, timeout=30)
        self.assertEqual(rs.returncode, 0, rs.stderr + rs.stdout)
        self.assertIn("SAMPLE_OK", rs.stdout)

    def test_synthetic_r1_safety_checks_and_header_flag(self):
        # 1. CLI clears interrupt-disable flag I -> R1 violation reported
        nmi_cli = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # disable NMI
            0xAD, 0x02, 0x20,              # read $2002
            0x58,                          # CLI (clears I!)
            0xEA,                          # NOP (executed with I=0!)
            0x78,                          # SEI
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # enable NMI
            0x40,                          # RTI
        ])
        rom_cli = self._write_rom("r1_cli.nes", make_nrom(std_reset(), nmi_cli))
        r_cli = subprocess.run([self.bins["vsa"], rom_cli, "--stop-on-error"], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r_cli.returncode, 0)
        self.assertIn("interrupt-disable flag I", r_cli.stdout)

        # 2. BRK instruction -> R1 violation reported
        nmi_brk = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,
            0xAD, 0x02, 0x20,
            0x00,                          # BRK
            0xA9, 0x80, 0x8D, 0x00, 0x20,
            0x40,
        ])
        rom_brk = self._write_rom("r1_brk.nes", make_nrom(std_reset(), nmi_brk))
        r_brk = subprocess.run([self.bins["vsa"], rom_brk, "--stop-on-error"], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r_brk.returncode, 0)
        self.assertIn("BRK", r_brk.stdout)

        # 3. Direct and indexed RMW targeting $4016 -> R1 violation reported
        nmi_rmw = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,
            0xAD, 0x02, 0x20,
            0xEE, 0x16, 0x40,              # INC $4016 (RMW at $4016!)
            0xA9, 0x80, 0x8D, 0x00, 0x20,
            0x40,
        ])
        rom_rmw = self._write_rom("r1_rmw.nes", make_nrom(std_reset(), nmi_rmw))
        r_rmw = subprocess.run([self.bins["vsa"], rom_rmw, "--stop-on-error"], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r_rmw.returncode, 0)
        self.assertIn("$4016", r_rmw.stdout)

        nmi_rmwx = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,
            0xAD, 0x02, 0x20,
            0xAD, 0x16, 0x40,              # LDA $4016
            0x29, 0x01,                    # AND #$01 (X in {0,1})
            0xAA,                          # TAX
            0xFE, 0x15, 0x40,              # INC $4015,X (hits $4016 when X=1!)
            0xA9, 0x80, 0x8D, 0x00, 0x20,
            0x40,
        ])
        rom_rmwx = self._write_rom("r1_rmwx.nes", make_nrom(std_reset(), nmi_rmwx))
        r_rmwx = subprocess.run([self.bins["vsa"], rom_rmwx, "--stop-on-error"], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r_rmwx.returncode, 0)
        self.assertIn("$4016", r_rmwx.stdout)

        # 4. Jump to $FFFE (outside $8000..$FFFD) -> R1 violation reported
        nmi_fffe = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,
            0xAD, 0x02, 0x20,
            0x4C, 0xFE, 0xFF,              # JMP $FFFE
        ])
        rom_fffe = self._write_rom("r1_fffe.nes", make_nrom(std_reset(), nmi_fffe))
        r_fffe = subprocess.run([self.bins["vsa"], rom_fffe, "--stop-on-error"], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r_fffe.returncode, 0)
        self.assertIn("$8000..$FFFD", r_fffe.stdout)

        # 5. Old certificate lacking CERT_HDR_FLAG_R1 (header byte 23 bit 1) rejected by check
        nmi_ok = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,
            0xAD, 0x02, 0x20,
            0xA9, 0x80, 0x8D, 0x00, 0x20,
            0x40,
        ])
        rom_ok = self._write_rom("r1_ok.nes", make_nrom(std_reset(), nmi_ok))
        cert = os.path.join(self.bin_dir, "r1_ok.cert")
        r_ok = subprocess.run([self.bins["vsa"], rom_ok, "--stop-on-error", "--write-cert", cert],
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(r_ok.returncode, 0, r_ok.stderr + r_ok.stdout)
        rc_ok = subprocess.run([self.bins["check"], rom_ok, cert], capture_output=True, text=True, timeout=30)
        self.assertEqual(rc_ok.returncode, 0, rc_ok.stderr + rc_ok.stdout)
        self.assertIn("CERT_OK: r1=1", rc_ok.stdout)

        with open(cert, "rb") as f:
            raw = bytearray(f.read())
        self.assertTrue((raw[23] & 0x02) != 0, "expected CERT_HDR_FLAG_R1 set in header")
        raw[23] &= ~0x02
        old_cert = os.path.join(self.bin_dir, "r1_old_no_flag.cert")
        with open(old_cert, "wb") as f:
            f.write(raw)
        rc_old = subprocess.run([self.bins["check"], rom_ok, old_cert], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(rc_old.returncode, 0, "checker accepted old certificate without R1 flag")
        self.assertIn("R1 safety flag", rc_old.stderr)

    def test_synthetic_rank_cert_and_conditional(self):
        # 16-bit big-endian progress counter ($10:$11) advancing by 0..3 per step
        # via ADC + BCC + INC (add-with-carry across $00FF->$0100 and $01FF->$0200).
        # Exits scope ($12=00) as completed ($12=01) when $10 >= 2 (>=512), or
        # lost ($12=02) when a 3rd controller bit is set.
        nmi_prog = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # 00: disable NMI
            0xAD, 0x02, 0x20,              # 05: clear vblank
            0xA5, 0x12,                    # 08: LDA $12
            0xD0, 0x30,                    # 0A: BNE done (0x3C)
            0xAD, 0x16, 0x40,              # 0C: LDA $4016
            0x29, 0x01,                    # 0F: AND #$01
            0x85, 0x13,                    # 11: STA $13
            0xAD, 0x16, 0x40,              # 13: LDA $4016
            0x29, 0x01,                    # 16: AND #$01
            0x0A,                          # 18: ASL A
            0x18, 0x65, 0x13,              # 19: CLC; ADC $13 -> delta in 0..3
            0x18, 0x65, 0x11,              # 1C: CLC; ADC $11
            0x85, 0x11,                    # 1F: STA $11
            0x90, 0x02,                    # 21: BCC no_carry (0x25)
            0xE6, 0x10,                    # 23: INC $10
            0xAD, 0x16, 0x40,              # 25: LDA $4016 (3rd bit -> lost?)
            0x29, 0x01,                    # 28: AND #$01
            0xF0, 0x06,                    # 2A: BEQ chk_done (0x32)
            0xA9, 0x02,                    # 2C: LDA #$02
            0x85, 0x12,                    # 2E: STA $12
            0xD0, 0x0A,                    # 30: BNE done (0x3C)
            0xA5, 0x10,                    # 32: LDA $10
            0xC9, 0x02,                    # 34: CMP #$02
            0x90, 0x04,                    # 36: BCC done (0x3C)
            0xA9, 0x01,                    # 38: LDA #$01
            0x85, 0x12,                    # 3A: STA $12
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # 3C: enable NMI
            0x40,                          # 41: RTI
        ])
        rom = self._write_rom("rank_prog.nes", make_nrom(std_reset(), nmi_prog))
        cert = os.path.join(self.bin_dir, "rank_d3.cert")

        # 1. D = 3 closes cleanly, checker accepts and certifies >= 170 steps to completed
        r3 = subprocess.run([
            self.bins["vsa"], rom,
            "--partition", "0010",
            "--scope", "0012=00",
            "--rank", "0010,0011:512:3",
            "--exit-kind", "completed:0012=01;lost:0012=02",
            "--stop-on-error",
            "--write-cert", cert,
        ], capture_output=True, text=True, timeout=30)
        self.assertEqual(r3.returncode, 0, r3.stderr + r3.stdout)
        self.assertIn("status: CONVERGED_CLEAN", r3.stdout)

        rc = subprocess.run([self.bins["check"], rom, cert], capture_output=True, text=True, timeout=30)
        self.assertEqual(rc.returncode, 0, rc.stderr + rc.stdout)
        self.assertIn("CERT_OK: rank D=3 target=512 init_r=170 exits=[completed:max_r=1(>=170),lost:max_r=170(>=1)]", rc.stdout)

        rs = subprocess.run([self.bins["exact"], "sample-cert", rom, cert, "500", "42"],
                            capture_output=True, text=True, timeout=30)
        self.assertEqual(rs.returncode, 0, rs.stderr + rs.stdout)
        self.assertIn("SAMPLE_OK", rs.stdout)

        # 2. D = 2 (one too small: +3 advance drops rank by 2) is rejected
        r2 = subprocess.run([
            self.bins["vsa"], rom,
            "--partition", "0010",
            "--scope", "0012=00",
            "--rank", "0010,0011:512:2",
            "--exit-kind", "completed:0012=01;lost:0012=02",
            "--stop-on-error",
        ], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r2.returncode, 0, "D=2 should fail rank-drop check")
        self.assertIn("rank drop", r2.stdout)

        # 3. Tampering rank divisor in certificate (D=3 -> D=2) is rejected by check
        with open(cert, "rb") as f:
            raw = bytearray(f.read())
        # Header layout: 8 magic + 8 rom_hash + 2 idle_pc + 1 init_kind + 1 n_scope +
        # 2 bound_n + 1 n_goal + 1 reserved + 20 (5x u32 counts) = 44 bytes,
        # + 4*n_scope (4) = 48 bytes, then rank: 1 n_bytes + 4 target + 4 divisor!
        div_off = 44 + 4 + 1 + 4
        self.assertEqual(int.from_bytes(raw[div_off:div_off + 4], "little"), 3)
        raw[div_off:div_off + 4] = (2).to_bytes(4, "little")
        tampered = os.path.join(self.bin_dir, "rank_tampered_d.cert")
        with open(tampered, "wb") as f:
            f.write(raw)
        rt = subprocess.run([self.bins["check"], rom, tampered], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(rt.returncode, 0, "checker accepted tampered rank divisor")
        self.assertIn("CERT_FAIL", rt.stderr)

        # 3b. Dropping an idle edge (breaks completeness / rank coverage) is rejected by check
        raw_drop = bytearray(raw)
        raw_drop[div_off:div_off + 4] = (3).to_bytes(4, "little")
        # n_idle_edges is at header offset 36 (8 magic + 8 hash + 2 idle + 1 init + 1 n_scope +
        # 2 bound + 1 n_goal + 1 res + 4 chunks + 4 nodes + 4 init_id = 36)
        n_ie = int.from_bytes(raw_drop[36:40], "little")
        self.assertGreater(n_ie, 1)
        raw_drop[36:40] = (n_ie - 1).to_bytes(4, "little")
        tampered_drop = os.path.join(self.bin_dir, "rank_tampered_drop.cert")
        with open(tampered_drop, "wb") as f:
            f.write(raw_drop)
        rt2 = subprocess.run([self.bins["check"], rom, tampered_drop], capture_output=True, text=True, timeout=30)
        self.assertNotEqual(rt2.returncode, 0, "checker accepted rank cert with dropped idle edge")
        self.assertIn("CERT_FAIL", rt2.stderr)

        # 4. Conditional --assume certificate prints CERT_CONDITIONAL (never CERT_OK)
        nmi_cond = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # disable NMI
            0xAD, 0x02, 0x20,              # clear vblank
            0xE6, 0x10,                    # INC $10 (unbounded without --assume)
            0xA6, 0x10,                    # LDX $10
            0xA9, 0x55,                    # LDA #$55
            0x9D, 0x00, 0x01,              # STA $0100,X (corrupts active stack when $10 >= $FA)
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # enable NMI
            0x40,
        ])
        rom_cond = self._write_rom("cond_assume.nes", make_nrom(std_reset(), nmi_cond))
        r_uncond = subprocess.run([self.bins["vsa"], rom_cond, "--stop-on-error"],
                                  capture_output=True, text=True, timeout=30)
        self.assertNotEqual(r_uncond.returncode, 0, "unconditional run should report stack corruption")

        cert_cond = os.path.join(self.bin_dir, "cond_assume.cert")
        r_cond = subprocess.run([
            self.bins["vsa"], rom_cond,
            "--assume", "0010<10",
            "--stop-on-error",
            "--write-cert", cert_cond,
        ], capture_output=True, text=True, timeout=30)
        self.assertEqual(r_cond.returncode, 0, r_cond.stderr + r_cond.stdout)
        rc_cond = subprocess.run([self.bins["check"], rom_cond, cert_cond],
                                 capture_output=True, text=True, timeout=30)
        self.assertEqual(rc_cond.returncode, 0, rc_cond.stderr + rc_cond.stdout)
        self.assertIn("CERT_CONDITIONAL: assume=$0010<$10", rc_cond.stdout)
        self.assertNotIn("CERT_OK", rc_cond.stdout)

    def test_private_image_reset_and_title_cert(self):
        # Runs only where a private cartridge image and its parameter file are present. The
        # parameters (what the reset run must print, and the analyser's partition and scope
        # rules) belong to that image, so they are read from a file outside the repository:
        # first line "expect: TEXT", then one command-line argument per line.
        rom = os.path.expanduser(
            os.environ.get("RATNES_SMB_ROM", "~/.cache/ratnes/work/lift/rom/smb.nes")
        )
        args_file = os.path.expanduser(
            os.environ.get("RATNES_VSA_TITLE_ARGS", "~/.cache/ratnes/work/lift/vsa/title.args")
        )
        if not os.path.isfile(rom):
            self.skipTest("private ROM absent (set RATNES_SMB_ROM)")
        if not os.path.isfile(args_file):
            self.skipTest("private parameter file absent (set RATNES_VSA_TITLE_ARGS)")
        with open(args_file) as f:
            lines = [l.rstrip("\n") for l in f if l.strip()]
        self.assertTrue(lines and lines[0].startswith("expect: "), "bad parameter file")
        expect = lines[0][len("expect: "):]
        extra = lines[1:]
        r_rst = subprocess.run([self.bins["exact"], "reset", rom], capture_output=True, text=True, timeout=30)
        self.assertEqual(r_rst.returncode, 0, r_rst.stderr + r_rst.stdout)
        self.assertIn(expect, r_rst.stdout)

        cert = os.path.join(self.bin_dir, "title_test.cert")
        r1 = subprocess.run(
            [
                self.bins["vsa"], rom,
                *extra,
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
