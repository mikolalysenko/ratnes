"""Tests for NES-EVENT, mapper 105 (`crates/cart/src/board/event.rt`): an MMC1 whose CHR lines
bank the PRG ROM and hold a cycle counter.

https://www.nesdev.org/wiki/NES-EVENT, http://kevtris.org/mappers/nes_custom/NES_EVENT.html.
They pin those pages, not a console.
"""
import subprocess
import unittest

from cart_helpers import nes2, run_cartcheck
from harness import STATECHECK
from test_board_mmc1 import Mmc1BoardTests, mmc1_write_cmds

READS = ["r 8100", "r C100"]


def prg_rom():
    """Sixteen 16 KiB banks whose byte $0100 is the bank's number, with an idle loop."""
    out = bytearray()
    for bank in range(16):
        data = bytearray(16384)
        data[0x0100] = bank
        data[0x0200:0x0203] = b"\x4C\x00\x82"
        data[0x3FFC:0x3FFE] = b"\x00\x82"
        out += data
    return bytes(out)


class EventTests(unittest.TestCase):
    setUp = Mmc1BoardTests.setUp
    write_rom = Mmc1BoardTests.write_rom
    check_cmds = Mmc1BoardTests.check_cmds

    def image(self):
        return nes2(prg_rom(), mapper=105, prg_ram_shift=7, chr_ram_shift=7)

    def banks(self, cmds):
        got = self.check_cmds(self.image(), cmds + READS)
        return [int(v, 16) for v in got[-2:]]

    def test_first_32k_until_line_4_rises(self):
        for value in (0x00, 0x02, 0x0E):
            self.assertEqual(self.banks(mmc1_write_cmds(0xA000, value)), [0, 1])
        # The MMC1's lowest PRG line reaches the ROM even then: 16 KiB modes show it.
        self.assertEqual(self.banks(mmc1_write_cmds(0xE000, 0x06)), [0, 1])
        self.assertEqual(self.banks(mmc1_write_cmds(0xE000, 0x07)), [1, 1])

    def test_banks_once_unlocked(self):
        start = mmc1_write_cmds(0xA000, 0x00) + mmc1_write_cmds(0xA000, 0x10)
        for a in range(4):  # the first ROM, 32 KiB by lines 2 and 1
            self.assertEqual(self.banks(start + mmc1_write_cmds(0xA000, a << 1)), [2 * a, 2 * a + 1])
        for mode, want in ((0x00, [12, 13]), (0x04, [12, 13]), (0x08, [8, 13]), (0x0C, [13, 15])):
            cmds = start + mmc1_write_cmds(0xA000, 0x08) + mmc1_write_cmds(0xE000, 0x05)
            self.assertEqual(self.banks(cmds + mmc1_write_cmds(0x8000, mode)), want, hex(mode))

    def test_reset_locks_it_again(self):
        # "On powerup and reset, the first 32k of PRG is selected at $8000 no matter what."
        # By the lockout chip: a console without one leaves it alone.
        cmds = mmc1_write_cmds(0xA000, 0x00) + mmc1_write_cmds(0xA000, 0x10) + mmc1_write_cmds(0xA000, 0x04)
        self.assertEqual(self.banks(cmds), [4, 5])
        self.assertEqual(self.banks(cmds + ["rst 0"]), [4, 5])
        self.assertEqual(self.banks(cmds + ["rst 1"]), [0, 1])
        self.assertEqual(self.banks(cmds + ["rst 1"] + mmc1_write_cmds(0xA000, 0x02)), [0, 1])
        again = mmc1_write_cmds(0xA000, 0x10) + mmc1_write_cmds(0xA000, 0x02)
        self.assertEqual(self.banks(cmds + ["rst 1"] + again), [2, 3])

    def test_ram_and_mirroring(self):
        image = self.image()
        cmds = ["w 6000 5A", "clk 2", "r 6000"] + mmc1_write_cmds(0xE000, 0x10) + ["r 6000"]
        # CHR RAM isn't banked, whatever the CHR registers say.
        cmds += ["pw 0123 77"] + mmc1_write_cmds(0x8000, 0x1C) + mmc1_write_cmds(0xA000, 0x02) + ["pr 0123", "pr 1123"]
        self.assertEqual(self.check_cmds(image, cmds), ["5A", "--", "77", "00"])

    def test_timer(self):
        # Bit 29, and bit 27 for the one switch closed in the tournament: 6.254 minutes at
        # 1.789773 MHz. The page's tables give 5.001 and 6.254 for bit 29 alone and with it.
        due = 0x28000000
        self.assertAlmostEqual(due / 1789772.7 / 60, 6.254, places=2)
        cmds = mmc1_write_cmds(0xA000, 0x10) + ["irq"] + mmc1_write_cmds(0xA000, 0x00)
        # The write's own `clk 2` ran the counter twice.
        # `clk` takes a million at a time.
        steps, rest = divmod(due - 3, 1000000)
        cmds += ["clk 1000000"] * steps + [f"clk {rest}", "irq", "clk 1", "irq", "clk 1000", "irq"]
        cmds += mmc1_write_cmds(0xA000, 0x10) + ["irq"]
        got = self.check_cmds(self.image(), cmds)
        self.assertEqual(got[0], got[1])
        self.assertEqual(got[2], got[3])
        self.assertEqual(got[4], got[0])
        self.assertNotEqual(got[1], got[2])

    def test_state_round_trip(self):
        path = self.write_rom(self.image())
        done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
