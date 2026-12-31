"""Tests for Sunsoft FME-7 / 5A / 5B (iNES mapper 69, without 5B expansion audio).

Hardware references:
- https://www.nesdev.org/wiki/Sunsoft_FME-7
- https://www.nesdev.org/wiki/INES_Mapper_069
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import byte_at, info_cmd, nes2, parse_info, run_cartcheck, tagged_banks
from harness import STATECHECK


def _make_fme7_prg(num_8k_banks):
    """Build `num_8k_banks` 8 KiB PRG banks with a tag byte at offset 0x0100 and a
    reset loop in the last bank for `statecheck`."""
    out = bytearray()
    for bank in range(num_8k_banks):
        buf = bytearray(tagged_banks(1, 8192, seed=bank + 1))
        buf[0x0000:0x0003] = bytes([0x4C, 0x00, 0x80])
        buf[0x0100] = (0xC0 + bank) & 0xFF
        if bank == num_8k_banks - 1:
            buf[0x1FFC] = 0x00
            buf[0x1FFD] = 0x80
        out.extend(buf)
    return bytes(out)


class Fme7Tests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write_rom(self, image, name="test.nes"):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as out:
            out.write(image)
        return path

    def check_cmds(self, image, cmds, name="test.nes"):
        path = self.write_rom(image, name)
        done = run_cartcheck(path, "\n".join(cmds) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").splitlines()

    def test_fme7_prg_chr_ram_rom_6000_and_mirroring(self):
        # 16 x 8 KiB PRG ROM, 32 x 1 KiB CHR ROM, 16 KiB banked PRG RAM (shift=8 -> 16384).
        prg = _make_fme7_prg(16)
        chr_data = tagged_banks(32, 1024, seed=5)
        img = nes2(prg, chr_data=chr_data, mapper=69, prg_ram_shift=8)

        info = dict(parse_info(info_cmd(self.write_rom(img, "fme7_info.nes")).stdout))
        self.assertEqual(info["mapper"], "69")
        self.assertEqual(info["board"], "FME-7")

        out = self.check_cmds(img, [
            # $E000-$FFFF is fixed to last 8 KiB bank (bank 15 = 0xCF).
            "r E100",
            # Commands 9, A, B switch $8000, $A000, $C000.
            "w 8000 09", "w A000 03",
            "w 8000 0A", "w A000 07",
            "w 8000 0B", "w A000 0B",
            "r 8100", "r A100", "r C100",
            # Command 8 ($6000-$7FFF):
            # R=0 (ROM), bank 5 -> reads PRG ROM bank 5 (0xC5); writes ignored.
            "w 8000 08", "w A000 05",
            "r 6100", "w 6100 99", "r 6100",
            # R=1, E=0 (0x40): disabled PRG RAM -> open bus (--).
            "w 8000 08", "w A000 40",
            "r 6100", "w 6100 77", "r 6100",
            # R=1, E=1 (0xC0 / 0xC1): banked 8 KiB PRG RAM (bank 0 vs bank 1).
            "w 8000 08", "w A000 C0", "w 6100 12",
            "w 8000 08", "w A000 C1", "w 6100 34",
            "w 8000 08", "w A000 C0", "r 6100",
            "w 8000 08", "w A000 C1", "r 6100",
            # Commands 0..7 switch eight 1 KiB CHR banks ($0000-$1FFF).
            "w 8000 00", "w A000 1A",
            "w 8000 03", "w A000 0E",
            "w 8000 07", "w A000 1F",
            "pr 0000", "pr 0C00", "pr 1C00",
            # Command C: mirroring 0=Vertical, 1=Horizontal, 2=SingleLower, 3=SingleUpper.
            "w 8000 0C", "w A000 00", "pw 2000 11", "pw 2400 22", "pr 2800", "pr 2C00",
            "w 8000 0C", "w A000 01", "pw 2000 33", "pw 2800 44", "pr 2400", "pr 2C00",
            "w 8000 0C", "w A000 02", "pr 2000", "pr 2400", "pr 2800", "pr 2C00",
            "w 8000 0C", "w A000 03", "pr 2000", "pr 2400", "pr 2800", "pr 2C00",
            # $C000-$FFFF (5B audio) writes are ignored without affecting board state.
            "w C000 07", "w E000 FF", "r 8100",
        ])
        self.assertEqual(out, [
            "CF",
            "C3", "C7", "CB",
            "C5", "C5",
            "--", "--",
            "12", "34",
            f"{byte_at(0x1A, 0, seed=5):02X}",
            f"{byte_at(0x0E, 0, seed=5):02X}",
            f"{byte_at(0x1F, 0, seed=5):02X}",
            "11", "22",
            "33", "44",
            "33", "33", "33", "33",
            "44", "44", "44", "44",
            "C3",
        ])

    def test_the_enable_bit_needs_a_pin_on_the_ram(self):
        """"The enable bit is NOT functional with 2048x8, 32768x8, and 524288x8 RAMs, because those RAMs don't have
        a +CE input." https://www.nesdev.org/wiki/Sunsoft_FME-7"""
        prg = _make_fme7_prg(4)
        cmds = ["w 8000 08", "w A000 C0", "w 6010 12", "w A000 40", "r 6010", "w 6010 34", "w A000 C0", "r 6010"]
        for shift, pin in ((5, False), (7, True), (8, True), (9, False), (11, True), (13, False)):
            with self.subTest(size=64 << shift):
                img = nes2(prg, mapper=69, prg_ram_shift=shift)
                self.assertEqual(self.check_cmds(img, cmds), ["--", "12"] if pin else ["12", "34"])

    def test_fme7_irq_16bit_downcounter_and_savestate(self):
        prg = _make_fme7_prg(4)
        chr_data = tagged_banks(16, 1024, seed=2)
        img = nes2(prg, chr_data=chr_data, mapper=69, prg_ram_shift=7)

        # Command $E = low byte, $F = high byte, $D = bit 7 counter enable, bit 0 IRQ enable.
        # Load counter = 0x0003:
        #   - clk 3 -> counter reaches 0x0000 (no underflow yet -> irq 0)
        #   - clk 1 -> underflow 0x0000 -> 0xFFFF -> irq 1
        #   - write $D = 0x00 -> clears pending IRQ, halts counter
        # Also verify C=1, T=0 (0x80) decrements across 0 without firing IRQ, and
        # high-byte write works (0x0101 -> 257 clocks to 0, 258th clock fires).
        out = self.check_cmds(img, [
            "w 8000 0E", "w A000 03",   # low = 0x03
            "w 8000 0F", "w A000 00",   # high = 0x00 -> counter = 3
            "w 8000 0D", "w A000 81",   # C=1, T=1
            "clk 3", "irq",             # counter = 0, no IRQ yet
            "clk 1", "irq",             # 0 -> 0xFFFF, IRQ asserted
            "w 8000 0D", "w A000 00",   # ack + halt
            "irq",
            # Counter enabled (C=1) with IRQ disabled (T=0): underflow does NOT assert IRQ.
            "w 8000 0E", "w A000 01",
            "w 8000 0F", "w A000 00",
            "w 8000 0D", "w A000 80",   # C=1, T=0
            "clk 5", "irq",
            # 16-bit counter test: 0x0101 = 257 -> 257 clocks reaches 0, 258th fires.
            "w 8000 0E", "w A000 01",
            "w 8000 0F", "w A000 01",
            "w 8000 0D", "w A000 81",   # C=1, T=1
            "clk 257", "irq",
            "clk 1", "irq",
        ])
        self.assertEqual(out, ["0", "1", "0", "0", "0", "1"])

        path = self.write_rom(img, "fme7_state.nes")
        done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
