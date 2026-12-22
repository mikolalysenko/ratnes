"""Tests for mapper 394 (`crates/cart/src/board/jy_mmc3.rt`), an MMC3 and J.Y. Company's chip in one.

The rows are worked out from the tables of https://www.nesdev.org/wiki/NES_2.0_Mapper_394. They pin the wiki's
text, not a console. What the page doesn't say (`UNPINNED` in the module) is marked below.
"""
import subprocess
import unittest

from cart_helpers import BoardCase
from harness import STATECHECK
from test_board_jy import CHR, FILL, HALF, SET, TABLES
from test_board_mmc3multi import board_image, commands, quad, up
from test_board_mmc3x import READ_CHR, READ_PRG

# The MMC3's eight registers: CHR 0-1, 2-3, 4, 5, 6, 7 (bit 7 set in the last two), and PRG 5 and $1A.
OWN = ["w 8000 %02X;w 8001 %02X" % pair for pair in enumerate((0x10, 0x22, 0x34, 0x45, 0xD6, 0xE7, 0x05, 0x1A))]
LOW = [0x10, 0x11, 0x22, 0x23, 0x34, 0x45, 0x56, 0x67]          # 128 KiB of CHR
ALL = LOW[:6] + [0xD6, 0xE7]                                    # 256 KiB

# (submapper, writes after the registers of both chips, PRG pages seen, CHR pages seen)
ASIC = [
    (0, "w 5009 10", HALF, CHR),
    (0, "w 5009 18", HALF, CHR),
    (0, "w 5009 11", up(0x20, HALF), up(0x100, CHR)),
    (0, "w 5009 12", up(0x40, HALF), up(0x200, CHR)),
    (0, "w 5009 13", up(0x60, HALF), up(0x300, CHR)),
    (0, "w 5009 14", HALF, CHR),
    (1, "w 5009 11", up(0x20, HALF), CHR),
    (1, "w 5009 14", HALF, up(0x100, CHR)),
    (1, "w 5009 16", up(0x40, HALF), up(0x300, CHR)),
    # A17 comes from the chip whatever $500B says, and $D003 has no outer bank.
    (0, "w 5009 10;w 500B 00", HALF, CHR),
    (0, "w 5009 10;w 500B 48", HALF, CHR),
    (0, "w 5009 10;w D003 1F", HALF, CHR),
    (0, "w 5009 10;w A000 01", HALF, CHR),
    # The latches of $D003's bit 7 do work.
    (0, "w 5009 10;w D000 0A;w D003 80;pr 0FE8", HALF, [0xC8, 0xC9, 0xCA, 0xCB, 0x50, 0x51, 0x52, 0x53]),
]
MMC3 = [
    (0, "w 5009 08;w 500B 90", [5, 0x1A, 0x1E, 0x1F], ALL),
    (0, "w 5009 08;w 500B 00", [5, 0x0A, 0x0E, 0x0F], LOW),
    (0, "w 5009 08;w 500B 08", [0x15, 0x1A, 0x1E, 0x1F], LOW),
    (0, "w 5009 08;w 500B 40", [5, 0x0A, 0x0E, 0x0F], up(0x80, LOW)),
    (0, "w 5009 08;w 500B 10", [5, 0x1A, 0x1E, 0x1F], LOW),
    (0, "w 5009 08;w 500B 80", [5, 0x0A, 0x0E, 0x0F], ALL),
    # Bits 3 and 6 count only while the chip doesn't have the line; 1 and 2 only on the BNROM.
    (0, "w 5009 08;w 500B DE", [5, 0x1A, 0x1E, 0x1F], ALL),
    (0, "w 5009 0B;w 500B 90", up(0x60, [5, 0x1A, 0x1E, 0x1F]), up(0x300, ALL)),
    (0, "w 5009 0C;w 500B 90", [5, 0x1A, 0x1E, 0x1F], ALL),
    (1, "w 5009 0D;w 500B 90", up(0x20, [5, 0x1A, 0x1E, 0x1F]), up(0x100, ALL)),
    (1, "w 5009 0A;w 500B 48", up(0x40, [0x15, 0x1A, 0x1E, 0x1F]), up(0x280, LOW)),
    # The other order of the banks.
    (0, "w 5009 08;w 500B 90;w 8000 C0", [0x1E, 0x1A, 5, 0x1F], ALL[4:] + ALL[:4]),
]
# 32 KiB from bits 1 to 3 of $500B. That the CHR is the MMC3's is UNPINNED.
BNROM = [
    (0, "w 5009 00;w 500B 80", quad(0), ALL),
    (0, "w 5009 00;w 500B 82", quad(4), ALL),
    (0, "w 5009 00;w 500B 84", quad(8), ALL),
    (0, "w 5009 00;w 500B 0E", quad(0x1C), LOW),
    (0, "w 5009 03;w 500B 8A", quad(0x74), up(0x300, ALL)),
    (1, "w 5009 05;w 500B 81", quad(0x20), up(0x100, ALL)),
]
BOTH = ["w 5009 10"] + SET + ["w 5009 08"] + OWN
RISES = ["pa 0000", "clk 20", "pa 1000"]


class HskBoard(BoardCase):
    def image(self, submapper=0, **more):
        return board_image(394, submapper, 256, 1024, **more)

    def test_pages(self):
        """Each chip keeps its registers while the other is in place (UNPINNED)."""
        for submapper, writes, wanted_prg, wanted_chr in ASIC + MMC3 + BNROM:
            with self.subTest(submapper=submapper, writes=writes):
                got = self.run_cmds(self.image(submapper), BOTH + commands(writes) + READ_PRG + READ_CHR)
                self.assertNotIn("err", got)
                got = [int(v, 16) for v in got][-20:]
                self.assertEqual((got[:4], [lo | hi << 8 for lo, hi in zip(got[4::2], got[5::2])]),
                                 (wanted_prg, wanted_chr))

    def test_power_on_and_reset(self):
        """$0F and $90: an MMC3 in the last 256 KiB of 1 MiB. That the button does the same is UNPINNED."""
        for lockout in "01":
            got = self.run_cmds(self.image(), ["r C100", "r E100"] + BOTH + ["w 5009 10", "rst " + lockout]
                                + ["r C100", "r E100"])
            self.assertEqual(got, ["7E", "7F", "7E", "7F"])

    def test_registers_need_a3(self):
        """$5001 and $5003 are no registers; nor are $5801, the multiplier's, and $5809 (UNPINNED)."""
        for writes in ("w 5001 10;w 5003 0E", "w 5801 10;w 5803 0E", "w 5809 10;w 580B 0E", "w 5008 10;w 500A 0E"):
            with self.subTest(writes=writes):
                got = self.run_cmds(self.image(), BOTH + ["w 500B 90"] + commands(writes) + READ_PRG)
                self.assertEqual([int(v, 16) for v in got], [5, 0x1A, 0x1E, 0x1F])

    def test_nametables(self):
        """$A000's mirroring while the MMC3 is there, and $D001's, or CHR ROM, with J.Y.'s chip."""
        fill = ["w 5009 10"] + FILL + ["w B000 92", "w B001 93", "w B002 94", "w B003 95"]
        for writes, wanted in (
            ("w D001 01;w 5009 08;w A000 00", "11 22 11 22"), ("w D001 00;w 5009 08;w A000 01", "11 11 22 22"),
            ("w D000 7A;w 5009 08;w A000 00", "11 22 11 22"), ("w D001 03;w 5009 00;w A000 01", "11 11 22 22"),
            ("w 5009 08;w A000 01;w 5009 10", "11 22 11 22"), ("w 5009 08;w A000 00;w 5009 10;w D001 02", "11 11 11 11"),
            ("w D000 7A", "92 93 94 95"),
        ):
            with self.subTest(writes=writes):
                self.assertEqual(self.run_cmds(self.image(), fill + commands(writes) + TABLES), wanted.split())

    def test_mmc3_irq(self):
        ready = ["w 5009 08", "w C000 02", "w C001 00", "w E001 00"]
        got = self.run_cmds(self.image(), ready + RISES * 2 + ["irq"] + RISES + ["irq", "w 5009 10", "irq", "w 5009 08",
                                                               "irq", "w E000 00", "irq"])
        self.assertEqual(got, ["0", "1", "0", "1", "0"], "only the chip in place holds the line (UNPINNED)")

    def test_asic_irq(self):
        ready = ["w 5009 10", "w C001 44", "w C004 07", "w C005 FF", "w C003 00"]
        got = self.run_cmds(self.image(), ready + ["irq", "clk 1", "irq", "w 5009 08", "irq", "w 5009 10", "irq"])
        self.assertEqual(got, ["0", "1", "0", "1"])

    def test_multiplier(self):
        got = self.run_cmds(self.image(), ["w 5009 10", "w 5800 11", "w 5801 22", "clk 8", "r 5800", "r 5801"])
        self.assertEqual(got, ["42", "02"])

    def test_chr_ram(self):
        """An MMC3's takes every write, J.Y.'s only those that $D002 allows."""
        image = board_image(394, 0, 256, 0, chr_ram_shift=7)
        self.assertEqual(self.run_cmds(image, ["w 5009 08", "pw 0123 5A", "pr 0123"]), ["5A"])
        got = self.run_cmds(image, ["w 5009 10", "pw 0123 5A", "pr 0123", "w D002 40", "pw 0123 5A", "pr 0123"])
        self.assertEqual(got, ["00", "5A"])

    def test_state_round_trip(self):
        for submapper in (0, 1):
            path = self.rom(board_image(394, submapper, 64, 256))
            done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
