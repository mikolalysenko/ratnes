"""Tests for the T9552 of early Waixing boards: mapper 249, and mapper 4 submapper 5
(`crates/cart/src/board/mmc3clone.rt`).

The tables are those of https://www.nesdev.org/wiki/INES_Mapper_249, and what each value of $5000
must select is worked out from them by the page's own rule: find the MMC3's line in the column of
the value, then take what that row has in the column that the image is ordered by. They pin the
wiki's text, not a console.
"""
import subprocess
import unittest

from cart_helpers import BoardCase, nes2
from harness import STATECHECK, ines
from test_board_mmc3x import READ_CHR, READ_PRG, chr_rom
from test_board_paged import prg_rom

# Rows as the page has them; a column for each value of $5000.
PRG = ["16 17 14 15 16 17 14 15", "17 16 15 14 17 16 15 14", "15 14 16 17 15 14 16 17", "14 15 17 16 14 15 17 16"]
CHR = ["15 14 12 16 15 14 13 12", "12 15 13 14 13 12 16 15", "16 13 14 12 17 15 14 16",
       "17 12 15 13 16 16 15 17", "14 17 16 17 12 17 12 13", "13 16 17 15 14 13 17 14"]
# The column that an image is ordered by.
ORDER = {(249, 0): 0, (4, 5): 2}
# Each line alone, then mixtures.
BANKS = [0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x35, 0xCA, 0x96, 0xFE]


def crossed(rows, lowest, value, order, page):
    """The image's page for a page of the MMC3's. `lowest`: the address line of the page's bit 0."""
    table = [[int(line) - lowest for line in row.split()] for row in rows]
    moved = {row[value]: row[order] for row in table}
    return sum(1 << moved.get(bit, bit) for bit in range(8) if page >> bit & 1)


def bank_writes(bank):
    """`bank` in every register of the MMC3 but 7, which gets the next."""
    return [cmd for index in range(8)
            for cmd in ("w 8000 %02X" % index, "w 8001 %02X" % (bank + 1 if index == 7 else bank))]


class T9552Board(BoardCase):
    def seen(self, key, cmds):
        """The PRG and CHR pages after `cmds`."""
        image = nes2(prg_rom(64), chr_rom(256), mapper=key[0], submapper=key[1])
        got = self.run_cmds(image, cmds + READ_PRG + READ_CHR)
        self.assertNotIn("err", got)
        got = [int(v, 16) for v in got]
        return got[:4], got[4::2]

    def wanted(self, key, value, bank):
        """What the MMC3 selects after `bank_writes(bank)`, crossed as `value` says."""
        order = ORDER[key]
        prg = [bank & 0x3F, bank + 1 & 0x3F, 0x3E, 0x3F]
        chr_pages = [bank & 0xFE, bank | 1] * 2 + [bank] * 4
        return ([crossed(PRG, 13, value & 7, order, page) for page in prg],
                [crossed(CHR, 10, value & 7, order, page) for page in chr_pages])

    def test_the_tables_name_each_line_once(self):
        for rows, lines in ((PRG, range(14, 18)), (CHR, range(12, 18))):
            for column in range(8):
                self.assertEqual(sorted(int(row.split()[column]) for row in rows), list(lines))

    def test_the_pages_example(self):
        """For 249 with 2 at $5000, the MMC3's bank 2 is bank 8 of the file."""
        self.assertEqual(crossed(PRG, 13, 2, 0, 0x02), 0x08)
        self.assertEqual(self.seen((249, 0), ["w 5000 02", "w 8000 06", "w 8001 02"])[0][0], 0x08)

    def test_patterns(self):
        for key in ORDER:
            for value in range(8):
                for bank in BANKS:
                    with self.subTest(board=key, value=value, bank=bank):
                        got = self.seen(key, ["w 5000 %02X" % value] + bank_writes(bank))
                        self.assertEqual(got, self.wanted(key, value, bank))

    def test_power_on(self):
        """The register holds 0 at power-on, so only 249's image is in order then."""
        self.assertEqual(self.wanted((249, 0), 0, 0x16)[0], [0x16, 0x17, 0x3E, 0x3F])
        self.assertNotEqual(self.wanted((4, 5), 0, 0x16)[0], [0x16, 0x17, 0x3E, 0x3F])
        for key in ORDER:
            self.assertEqual(self.seen(key, bank_writes(0x16)), self.wanted(key, 0, 0x16))

    def test_the_games_choice(self):
        """Every known game writes 2, which is no crossing at all for submapper 5."""
        plain = self.seen((4, 0), bank_writes(0x5A))
        self.assertEqual(self.seen((4, 5), ["w 5000 02"] + bank_writes(0x5A)), plain)

    def test_address(self):
        """All of $5000-$5FFF is the register, and nothing beside it."""
        for key in ORDER:
            for cmds, value in (("w 5FFF FD", 5), ("w 5000 03;w 4FFF 01;w 6000 01", 3), ("w 5ABC 06", 6)):
                with self.subTest(board=key, cmds=cmds):
                    self.assertEqual(self.seen(key, [cmds] + bank_writes(0x5A)), self.wanted(key, value, 0x5A))

    def test_only_nes2_has_the_submapper(self):
        """An iNES header has no submapper, so mapper 4 there is the plain MMC3."""
        image = ines(prg_rom(64), chr_rom(256), mapper=4)
        got = self.run_cmds(image, ["w 5000 01"] + bank_writes(0x16) + READ_PRG)
        self.assertEqual([int(v, 16) for v in got], [0x16, 0x17, 0x3E, 0x3F])

    def test_the_rest_is_an_mmc3(self):
        """Mirroring, RAM and the interrupt."""
        for key in ORDER:
            image = nes2(prg_rom(64), chr_rom(256), mapper=key[0], submapper=key[1], prg_ram_shift=7)
            got = self.run_cmds(image, ["pw 2000 11;pw 2C00 22", "pr 2400;pr 2800;w A000 01;pr 2400;pr 2800",
                                        "w A001 80;w 6123 5A;r 6123"])
            self.assertEqual(got, ["22", "11", "11", "22", "5A"])
            line = self.run_cmds(image, ["w C000 01;w C001 00;w E001 00"] + ["pa 0000;clk 20;pa 1000;irq"] * 3)
            self.assertEqual(line, ["0", "1", "1"])

    def test_state(self):
        for key in ORDER:
            path = self.rom(nes2(prg_rom(64), chr_rom(256), mapper=key[0], submapper=key[1]))
            done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
