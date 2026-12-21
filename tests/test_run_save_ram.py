"""Tests for host-side battery-backed RAM persistence (`--save-ram FILE`).

Covers `ratnes run` and `ratnes pipe` with synthetic battery-backed MMC1
(iNES 1.0, Flags 6 bit 1) and NES 2.0 PRG+CHR NVRAM images:
- https://www.nesdev.org/wiki/INES
- https://www.nesdev.org/wiki/NES_2.0#PRG-RAM_Area
"""
import hashlib
import os
import subprocess
import tempfile
import unittest

from cart_helpers import nes2
from harness import RATNES, ines, ratnes


def build_mmc1_battery_rom(battery=True):
    """Synthetic MMC1 (mapper 1) ROM whose reset code reads/increments battery RAM.

    On reset:
      1. Copy $6000 -> $00 (previous run count seen at startup)
      2. Copy $6001 -> $01 (previous sentinel byte)
      3. Increment $6000 and store $A5 into $6001
      4. Spin forever
    """
    code = bytearray([
        0x78,             # SEI
        0xD8,             # CLD
        0xA2, 0xFF,       # LDX #$FF
        0x9A,             # TXS
        0xAD, 0x00, 0x60, # LDA $6000
        0x85, 0x00,       # STA $00
        0xAD, 0x01, 0x60, # LDA $6001
        0x85, 0x01,       # STA $01
        0xEE, 0x00, 0x60, # INC $6000
        0xA9, 0xA5,       # LDA #$A5
        0x8D, 0x01, 0x60, # STA $6001
    ])
    spin = 0xC000 + len(code)
    code.extend([0x4C, spin & 0xFF, (spin >> 8) & 0xFF])

    # MMC1 needs 2x16 KiB PRG (last bank fixed at $C000-$FFFF) with CHR RAM.
    prg0 = bytearray([0xEA] * 16384)
    prg1 = bytearray([0xEA] * 16384)
    prg1[0x0000:len(code)] = code
    prg1[0x3FFA:0x4000] = bytes([0x00, 0xC0, 0x00, 0xC0, 0x00, 0xC0])
    flags6 = 0x02 if battery else 0x00
    return ines(prg0 + prg1, chr_data=b"", mapper=1, flags6=flags6)


def build_nes2_prg_chr_nvram_rom():
    """Synthetic NES 2.0 NROM image with 8 KiB PRG NVRAM and 8 KiB CHR NVRAM."""
    code = bytearray([
        0x78, 0xD8, 0xA2, 0xFF, 0x9A,
        0xAD, 0x00, 0x60, 0x85, 0x00, # LDA $6000; STA $00
        0xEE, 0x00, 0x60,             # INC $6000
        # Wait past NTSC PPU power-on ignore window (~29,658 cycles) before $2006 writes.
        # https://www.nesdev.org/wiki/PPU_power_up_state
        0xA0, 0x20, 0xA2, 0x00, 0xCA, 0xD0, 0xFD, 0x88, 0xD0, 0xF8,
        # Read PPU $0000 (CHR NVRAM) after dummy read into $01, then increment it.
        0xAD, 0x02, 0x20,             # reset PPU latch
        0xA9, 0x00, 0x8D, 0x06, 0x20, # PPUADDR = $0000
        0x8D, 0x06, 0x20,
        0xAD, 0x07, 0x20,             # dummy read
        0xAD, 0x07, 0x20,             # actual CHR NVRAM[0]
        0x85, 0x01,                   # STA $01
        0xAA, 0xE8,                   # TAX; INX
        0xA9, 0x00, 0x8D, 0x06, 0x20, # PPUADDR = $0000
        0x8D, 0x06, 0x20,
        0x8E, 0x07, 0x20,             # STX $2007 (write incremented byte back)
    ])
    spin = 0xC000 + len(code)
    code.extend([0x4C, spin & 0xFF, (spin >> 8) & 0xFF])
    prg = bytearray([0xEA] * 16384)
    prg[0x0000:len(code)] = code
    prg[0x3FFA:0x4000] = bytes([0x00, 0xC0, 0x00, 0xC0, 0x00, 0xC0])

    # NES 2.0 header: byte 7 bits 2..3 == 0b10 (0x08), byte 6 bit 1 = battery.
    # byte 10 high nibble = 7 -> 64 << 7 = 8192 bytes PRG NVRAM.
    # byte 11 high nibble = 7 -> 64 << 7 = 8192 bytes CHR NVRAM.
    header = bytes([
        0x4E, 0x45, 0x53, 0x1A,
        1, 0,
        0x02, 0x08,
        0x00, 0x00,
        0x70, 0x70,
        0x00, 0x00, 0x00, 0x00,
    ])
    return header + bytes(prg)


def parse_peek(stdout_bytes):
    out = {}
    for line in stdout_bytes.decode("utf-8").splitlines():
        if line.startswith("peek "):
            k, v = line[5:].split("=", 1)
            out[int(k, 16)] = int(v, 16)
    return out


class SaveRamTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def _save(self, name, data):
        path = os.path.join(self.dir.name, name)
        mode = "wb" if isinstance(data, (bytes, bytearray)) else "w"
        with open(path, mode) as f:
            f.write(data)
        return path

    def _sha256(self, path):
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()

    def test_run_persists_mmc1_battery_ram_and_keeps_rom_readonly(self):
        rom_path = self._save("batt.nes", build_mmc1_battery_rom(battery=True))
        sav_path = os.path.join(self.dir.name, "batt.sav")
        rom_digest_before = self._sha256(rom_path)

        # First run creates the save file starting from zeros.
        r1 = ratnes("run", rom_path, "--frames", 1, "--save-ram", sav_path, "--peek", "0000,0001")
        self.assertEqual(r1.returncode, 0, r1.stderr.decode(errors="replace"))
        p1 = parse_peek(r1.stdout)
        self.assertEqual((p1[0x00], p1[0x01]), (0x00, 0x00))
        with open(sav_path, "rb") as f:
            sav1 = f.read()
        self.assertEqual(len(sav1), 8192)
        self.assertEqual((sav1[0], sav1[1]), (0x01, 0xA5))

        # Second run loads the saved bytes and increments again.
        r2 = ratnes("run", rom_path, "--frames", 1, "--save-ram", sav_path, "--peek", "0000,0001")
        self.assertEqual(r2.returncode, 0, r2.stderr.decode(errors="replace"))
        p2 = parse_peek(r2.stdout)
        self.assertEqual((p2[0x00], p2[0x01]), (0x01, 0xA5))
        with open(sav_path, "rb") as f:
            sav2 = f.read()
        self.assertEqual((sav2[0], sav2[1]), (0x02, 0xA5))

        # Run WITHOUT --save-ram starts clean and leaves sav_path untouched.
        r3 = ratnes("run", rom_path, "--frames", 1, "--peek", "0000,0001")
        self.assertEqual(r3.returncode, 0, r3.stderr.decode(errors="replace"))
        p3 = parse_peek(r3.stdout)
        self.assertEqual((p3[0x00], p3[0x01]), (0x00, 0x00))
        with open(sav_path, "rb") as f:
            self.assertEqual(f.read(), sav2)

        # ROM image is never modified.
        self.assertEqual(self._sha256(rom_path), rom_digest_before)

    def test_power_cycle_preserves_battery_ram(self):
        rom_path = self._save("batt.nes", build_mmc1_battery_rom(battery=True))
        sav_path = os.path.join(self.dir.name, "pwr.sav")
        mov_path = self._save(
            "pwr.rnm",
            "\n".join([
                "rnm 1",
                "region ntsc",
                "power-on.ram fill:00",
                "power-on.alignment 0",
                "port0 gamepad",
                "port1 none",
                "port2 none",
                "f . ........ -",
                "f p ........ -",
            ]) + "\n",
        )
        r = ratnes(
            "run", rom_path, "--movie", mov_path, "--force",
            "--save-ram", sav_path, "--peek", "0000,0001",
        )
        self.assertEqual(r.returncode, 0, r.stderr.decode(errors="replace"))
        p = parse_peek(r.stdout)
        # After frame 0: $6000=1, $6001=$A5. Power cycle preserves both, so
        # frame 1's reset reads $00=1, $01=$A5 and increments $6000 to 2.
        self.assertEqual((p[0x00], p[0x01]), (0x01, 0xA5))
        with open(sav_path, "rb") as f:
            sav = f.read()
        self.assertEqual((sav[0], sav[1]), (0x02, 0xA5))

    def test_pipe_loads_and_saves_battery_ram(self):
        rom_path = self._save("batt.nes", build_mmc1_battery_rom(battery=True))
        sav_path = os.path.join(self.dir.name, "pipe.sav")
        init_sav = bytearray(8192)
        init_sav[0] = 0x05
        init_sav[1] = 0xA5
        self._save("pipe.sav", init_sav)

        proc = subprocess.Popen(
            [RATNES, "pipe", rom_path, "--save-ram", sav_path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            greeting = proc.stdout.readline()
            self.assertTrue(greeting.startswith(b"ok ratnes-pipe "), greeting)
            proc.stdin.write(b"step 00 00\n")
            proc.stdin.flush()
            hdr = proc.stdout.readline().decode("utf-8").strip().split()
            self.assertEqual(hdr[0], "frame")
            to_read = int(hdr[3]) + int(hdr[4]) + 4
            buf = bytearray()
            while len(buf) < to_read:
                chunk = proc.stdout.read(to_read - len(buf))
                self.assertTrue(chunk)
                buf.extend(chunk)
            proc.stdin.write(b"peek 0000 2\nquit\n")
            proc.stdin.flush()
            peek_line = proc.stdout.readline().decode("utf-8").strip()
            bye_line = proc.stdout.readline().decode("utf-8").strip()
            self.assertEqual(peek_line, "ok peek 0000 05A5")
            self.assertEqual(bye_line, "ok bye")
            self.assertEqual(proc.wait(timeout=10), 0)
        finally:
            for s in (proc.stdin, proc.stdout, proc.stderr):
                if s is not None:
                    s.close()

        with open(sav_path, "rb") as f:
            updated = f.read()
        self.assertEqual(len(updated), 8192)
        self.assertEqual((updated[0], updated[1]), (0x06, 0xA5))

    def test_nes2_prg_and_chr_nvram_roundtrip(self):
        rom_path = self._save("nes2.nes", build_nes2_prg_chr_nvram_rom())
        sav_path = os.path.join(self.dir.name, "nes2.sav")

        r1 = ratnes("run", rom_path, "--frames", 3, "--save-ram", sav_path, "--peek", "0000,0001")
        self.assertEqual(r1.returncode, 0, r1.stderr.decode(errors="replace"))
        p1 = parse_peek(r1.stdout)
        self.assertEqual((p1[0x00], p1[0x01]), (0x00, 0x00))
        with open(sav_path, "rb") as f:
            sav1 = f.read()
        self.assertEqual(len(sav1), 16384)
        self.assertEqual(sav1[0], 0x01)
        self.assertEqual(sav1[8192], 0x01)

        r2 = ratnes("run", rom_path, "--frames", 3, "--save-ram", sav_path, "--peek", "0000,0001")
        self.assertEqual(r2.returncode, 0, r2.stderr.decode(errors="replace"))
        p2 = parse_peek(r2.stdout)
        self.assertEqual((p2[0x00], p2[0x01]), (0x01, 0x01))
        with open(sav_path, "rb") as f:
            sav2 = f.read()
        self.assertEqual(sav2[0], 0x02)
        self.assertEqual(sav2[8192], 0x02)

    def test_namco_163_saves_the_ram_inside_the_chip(self):
        # Counts runs in the chip's byte $05, through its address and data ports.
        # https://www.nesdev.org/wiki/INES_Mapper_019
        code = bytes([
            0xA9, 0x05, 0x8D, 0x00, 0xF8,  # LDA #$05; STA $F800
            0xAD, 0x00, 0x48, 0x85, 0x00,  # LDA $4800; STA $00
            0x18, 0x69, 0x01, 0x8D, 0x00, 0x48,  # CLC; ADC #1; STA $4800
            0x4C, 0x10, 0xE0,  # JMP $E010
        ])
        prg = bytearray(b"\xEA" * 32768)
        prg[0x6000:0x6000 + len(code)] = code
        prg[0x7FFC:0x7FFE] = b"\x00\xE0"
        for prg_nvram_shift, before in ((0, 0), (7, 8192)):
            rom_path = self._save("n163.nes", nes2(
                bytes(prg), chr_data=bytes(8192), mapper=19, battery=True, prg_nvram_shift=prg_nvram_shift))
            sav_path = os.path.join(self.dir.name, "n163-%d.sav" % before)
            for run in range(3):
                done = ratnes("run", rom_path, "--frames", 2, "--save-ram", sav_path, "--peek", "0000")
                self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
                self.assertEqual(parse_peek(done.stdout)[0], run)
                with open(sav_path, "rb") as f:
                    saved = f.read()
                self.assertEqual(len(saved), before + 128)
                self.assertEqual(saved[before + 5], run + 1)

    def test_save_ram_refusals(self):
        no_batt = self._save("nobatt.nes", build_mmc1_battery_rom(battery=False))
        sav_path = os.path.join(self.dir.name, "nb.sav")
        r_nb = ratnes("run", no_batt, "--frames", 1, "--save-ram", sav_path)
        self.assertNotEqual(r_nb.returncode, 0)
        self.assertIn(b"no battery-backed RAM", r_nb.stderr)
        self.assertFalse(os.path.exists(sav_path))

        batt = self._save("batt.nes", build_mmc1_battery_rom(battery=True))
        bad_sav = self._save("bad.sav", b"short")
        r_bad = ratnes("run", batt, "--frames", 1, "--save-ram", bad_sav)
        self.assertNotEqual(r_bad.returncode, 0)
        self.assertIn(b"length", r_bad.stderr)
        with open(bad_sav, "rb") as f:
            self.assertEqual(f.read(), b"short")

        r_blargg = ratnes("run", batt, "--blargg", "--save-ram", sav_path)
        self.assertNotEqual(r_blargg.returncode, 0)


if __name__ == "__main__":
    unittest.main()
