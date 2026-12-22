"""Tests for the boards with an MMC1, an MMC3 and a VRC2 or VRC4 in one
(`crates/cart/src/board/multichip.rt`).

Each row gives register writes and what they must select, worked out from the register tables of
mappers 14, 116, 351 and 556 on the wiki. They pin those texts, not a console.
"""
import subprocess
import unittest

from cart_helpers import BoardCase, nes2
from harness import STATECHECK
from test_board_mmc1multi import chip, setup
from test_board_mmc3ext import (CHR, HORIZONTAL, MMC3, PRG, READ_PRG, TABLES, VERTICAL, eight, low,
                                patterns, prg_rom)
from test_board_mmc3multi import quad, up
from test_board_mmc3x import READ_CHR

VRC_CHR = [0x15, 0x26, 0x37, 0x48, 0x59, 0x6A, 0x7B, 0x0C]
VRC_PRG = [5, 9, 30, 31]
# Where the CPU writes for 0 to 3 on the chip's A1 and A0.
A0A1, A2A3, A3A2 = [0, 1, 2, 3], [0, 4, 8, 12], [0x800, 0x808, 0x804, 0x80C]
# The MMC1 with its last bank fixed and 4 KiB CHR banks, and what that selects.
MMC1 = setup(0x1E, 0x05, 0x1F, 0x0A)
MMC1_PRG, MMC1_CHR = [20, 21, 30, 31], [20, 21, 22, 23, 124, 125, 126, 127]


def vrc(lines, *writes):
    return ["w %04X %02X" % (addr & 0xF000 | lines[addr & 3], data) for addr, data in writes]


def vrc_banks(lines):
    writes = [(0x8000, 5), (0xA000, 9)]
    for slot, page in enumerate(VRC_CHR):
        base = 0xB000 + (slot >> 1) * 0x1000 + (slot & 1) * 2
        writes += [(base, page & 15), (base + 1, page >> 4)]
    return vrc(lines, *writes)


def four(*values):
    """556's four registers, one after the other at one address."""
    return ";".join("w 5000 %02X" % value for value in values)


# Every chip of the board set up, each while it is in place.
CHIPS = {
    14: ["w A131 00"] + vrc_banks(A0A1) + ["w A131 02"] + MMC3,
    116: ["w 4100 00"] + vrc_banks(A0A1) + ["w 4100 01"] + MMC3 + ["w 4100 02;clk 2", MMC1],
    351: MMC3 + ["w 5000 02;clk 2", MMC1, "w 5000 03"] + vrc_banks(A2A3),
    556: [four(0, 0, 0x0F, 0)] + MMC3 + [four(0, 0, 0x8F, 0)] + vrc_banks(A2A3),
}


def parts(first, second, third):
    """14's CHR A18 on `CHR` by the three parts of the pattern tables."""
    return [page + 256 * high for page, high in zip(CHR, [first] * 4 + [second] * 2 + [third] * 2)]


def within(pages, mask, outer):
    return [page & mask | outer for page in pages]


# (mapper, submapper, writes after `CHIPS`, 8 KiB pages of PRG, 1 KiB pages of CHR)
ROWS = [
    (14, 0, "w A131 00", VRC_PRG, VRC_CHR),
    (14, 0, "w A131 02", PRG, CHR),
    (14, 0, "w A131 0A", PRG, parts(1, 0, 0)), (14, 0, "w A131 22", PRG, parts(0, 1, 0)),
    (14, 0, "w A131 82", PRG, parts(0, 0, 1)), (14, 0, "w A131 57", PRG, CHR),
    (14, 0, "w A131 A8", VRC_PRG, up(256, VRC_CHR)),
    # Only the one address.
    (14, 0, "w A133 00;w A031 00;w 4100 00", PRG, CHR),
    (116, 0, "w 4100 00", VRC_PRG, VRC_CHR), (116, 0, "w 4100 01", PRG, CHR),
    (116, 0, "w 4100 02", MMC1_PRG, MMC1_CHR), (116, 0, "w 4100 03", MMC1_PRG, MMC1_CHR),
    (116, 0, "w 4100 04", VRC_PRG, up(256, VRC_CHR)), (116, 0, "w 4100 05", PRG, up(256, CHR)),
    (116, 0, "w 4100 FE", MMC1_PRG, up(256, MMC1_CHR)),
    (116, 0, "w 5FFF 01", PRG, CHR), (116, 0, "w 4322 01", PRG, CHR),
    (116, 0, "w 4200 01;w 5EFF 01;w 6100 01", MMC1_PRG, MMC1_CHR),
    # The Huang-2's MMC1 has a line less for PRG.
    (116, 2, "w 4100 02", [10, 11, 30, 31], MMC1_CHR), (116, 2, "w 4100 01", PRG, CHR),
    # The first game of the multicart has 256 KiB of each.
    (116, 3, "w 4100 01", low(PRG, 31, 0), CHR), (116, 3, "w 4100 04", VRC_PRG, VRC_CHR),
    (351, 0, "", VRC_PRG, VRC_CHR), (351, 0, "w 5000 00", low(PRG, 31, 0), CHR),
    (351, 0, "w 5000 01", low(PRG, 31, 0), CHR), (351, 0, "w 5000 02", MMC1_PRG, MMC1_CHR),
    (351, 0, "w 5001 44", up(32, VRC_PRG), VRC_CHR), (351, 0, "w 5FFD FC", up(96, VRC_PRG), VRC_CHR),
    (351, 0, "w 5002 04;w 5001 68", up(48, [5, 9, 14, 15]), VRC_CHR),
    (351, 0, "w 5002 10;w 5001 44", quad(32), up(0, low(VRC_CHR, 31, 0))),
    (351, 0, "w 5002 14;w 5001 44", [34, 35, 34, 35], low(VRC_CHR, 31, 0)),
    (351, 0, "w 5002 18;w 5001 44", [34] * 4, low(VRC_CHR, 31, 0)),
    (351, 0, "w 5000 84", low(PRG, 31, 0), up(256, CHR)),
    (351, 0, "w 5000 64;w 5002 20", low(PRG, 31, 0), up(128, CHR)),
    (351, 0, "w 5000 66;w 5002 60", MMC1_PRG, eight(200)),
    (351, 0, "w 5000 67;w 5002 10", quad(0), up(192, low(VRC_CHR, 31, 0))),
    # Mask $F003, so $4000 and $6001 aren't its registers.
    (351, 0, "w 4FF0 00;w 6001 44", VRC_PRG, VRC_CHR),
    (556, 0, "", VRC_PRG, VRC_CHR), (556, 0, four(0, 0, 0x0F, 0), PRG, CHR),
    (556, 0, four(0x80, 0x10, 0x0E, 0x30), [21, 25, 30, 31], within(CHR, 127, 128)),
    (556, 0, four(0, 0x80, 0x3F, 0), up(128, PRG), up(1024 + 768, CHR)),
    (556, 0, four(0, 0, 0xCF, 0), up(256, VRC_PRG), up(2048, VRC_CHR)),
    (556, 0, four(0x35, 0x02, 0x07, 0x3F), [2] * 4, [0x35] * 8),
    (556, 0, four(0x35, 0x02, 0x08, 0x3E), [3, 3, 2, 3], within(CHR, 1, 0x35)),
    # The lock, and a turn that isn't over.
    (556, 0, four(0, 0x40, 0x0F, 0x80) + ";" + four(0, 0, 0x8F, 0), up(64, PRG), CHR),
    (556, 0, "w 5000 00;w 5000 40;w 5001 0F;w 4FFF 0F", up(64, VRC_PRG), VRC_CHR),
]


class MultiChipBoard(BoardCase):
    def image(self, mapper, submapper=0, prg=512, chr_pages=4096, **more):
        return nes2(prg_rom(prg), patterns(chr_pages), mapper=mapper, submapper=submapper, **more)

    def pages(self, image, cmds):
        got = self.run_cmds(image, cmds + READ_PRG + READ_CHR)
        self.assertNotIn("err", got)
        got = [int(value, 16) for value in got]
        got = [first | second << 8 for first, second in zip(got[::2], got[1::2])]
        return got[:4], got[4:]

    def test_pages(self):
        for mapper, submapper, writes, prg, chr_pages in ROWS:
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                got = self.pages(self.image(mapper, submapper), CHIPS[mapper] + [writes] * bool(writes))
                self.assertEqual(got, (prg, chr_pages))

    def test_start(self):
        """14 and 116 start with the MMC3 in place, and the VRC2 with ones in its CHR registers."""
        for mapper, off in ((14, "w A131 00"), (116, "w 4100 00")):
            image = self.image(mapper)
            self.assertEqual(self.pages(image, MMC3), (PRG, CHR))
            self.assertEqual(self.pages(image, [off])[1], [0xFF] * 8)

    def test_116_multicart(self):
        """Each reset shows the next of five games, with the MMC3 in place."""
        image = self.image(116, 3)
        for resets in range(7):
            game = resets % 5
            got = self.pages(image, ["w 4100 02"] + ["rst 0"] * resets + ["w 4100 01"] * (resets == 0) + MMC3)
            if game == 0:
                self.assertEqual(got, (low(PRG, 31, 0), CHR))
            else:
                self.assertEqual(got, (up(16 * (game + 1), low(PRG, 15, 0)), up(128 * (game + 1), low(CHR, 127, 0))))
        # The other submappers go on as they were.
        self.assertEqual(self.pages(self.image(116), CHIPS[116] + ["rst 0"]), (MMC1_PRG, MMC1_CHR))

    def test_116_starts_the_serial_register_over(self):
        """Submappers 0 and 3, when the MMC1 is put in place; on 1 its two bits are still there."""
        two = "w E000 01;clk 2;w E000 01;clk 2"
        for submapper, page in ((0, 10), (1, 11), (3, 10)):
            cmds = ["w 4100 02;clk 2", setup(0x1E, 0, 0, 0), two, "w 4100 01;w 4100 02;clk 2", chip(0xE000, 0x0A)]
            got = self.pages(self.image(116, submapper), cmds)[0]
            self.assertEqual(got, [2 * page, 2 * page + 1, 30, 31], submapper)

    def test_351_lines_change_places(self):
        """With A11 high the VRC4's A0 and A1 are the CPU's A3 and A2."""
        for lines in (A2A3, A3A2):
            got = self.pages(self.image(351), ["w 5000 03"] + vrc_banks(lines))
            self.assertEqual(got, (VRC_PRG, VRC_CHR))

    def test_351_chr_ram(self):
        """In CHR RAM mode the CHR ROM continues the PRG ROM."""
        image = self.image(351, prg=64, chr_pages=512, chr_ram_shift=7)
        first = CHIPS[351] + ["w 5002 55"]
        got = self.run_cmds(image, first + ["pw 0123 5A;pr 0123;pw 1C23 A5;pr 1C23", "w 5002 54", "pr 0401;pw 0400 77;pr 0400"])
        self.assertEqual(got, ["5A", "A5", "00", "01"])
        # 16 KiB from the PRG ROM's end on: pages of 1 KiB with their number.
        got = [int(value, 16) for value in self.run_cmds(image, first + ["w 5001 84"] + READ_PRG)]
        self.assertEqual(got[::2], [16, 24, 16, 24])
        self.assertEqual(self.pages(image, first + ["w 5001 7C"])[0], [62, 63, 62, 63])
        # Without that mode the PRG ROM comes round again.
        self.assertEqual(self.pages(image, first + ["w 5002 14;w 5001 84"])[0], [2, 3, 2, 3])

    def test_resets(self):
        self.assertEqual(self.pages(self.image(351), CHIPS[351] + ["w 5001 44;w 5002 04", "rst 0"]), (low(PRG, 31, 0), CHR))
        cmds = CHIPS[556] + [four(0x80, 0x10, 0x8E, 0xB0) + ";w 5000 11", "rst 0"]
        self.assertEqual(self.pages(self.image(556), cmds), (PRG, CHR))
        self.assertEqual(self.pages(self.image(556), cmds + ["w 5000 00;w 5000 40"]), (up(64, PRG), CHR))
        self.assertEqual(self.pages(self.image(14), CHIPS[14] + ["w A131 A8", "rst 0"]), (VRC_PRG, up(256, VRC_CHR)))

    def test_ram(self):
        for mapper in (14, 116, 351, 556):
            got = self.run_cmds(self.image(mapper, prg_ram_shift=7), ["w 6123 5A;w 7FFF A5;r 6123;r 7FFF;r 5000"])
            self.assertEqual(got, ["5A", "A5", "--"], mapper)

    def test_nametables(self):
        """Each chip has its own setting, and the chip in place decides."""
        fill = ["pw 2000 11", "pw 2C00 22"]
        places = {
            14: {"vrc": "w A131 00", "mmc3": "w A131 02"},
            116: {"vrc": "w 4100 00", "mmc3": "w 4100 01", "mmc1": "w 4100 02;clk 2"},
            351: {"vrc": "w 5000 03", "mmc3": "w 5000 00", "mmc1": "w 5000 02;clk 2"},
            556: {"vrc": four(0, 0, 0x8F, 0), "mmc3": four(0, 0, 0x0F, 0)},
        }
        turn = {"vrc": "w 9000 %02X", "mmc3": "w A000 %02X"}
        for mapper, chips in places.items():
            for name in chips:
                for way, wanted in ((0, VERTICAL), (1, HORIZONTAL)):
                    cmds = []
                    for other, place in chips.items():
                        value = way if other == name else 1 - way
                        cmds += [place, chip(0x8000, 0x0E + value) if other == "mmc1" else turn[other] % value]
                    # The two pages of the console's RAM, written under vertical mirroring.
                    before = [chips["mmc3"], "w A000 00"] + fill
                    with self.subTest(mapper=mapper, chip=name, way=way):
                        got = self.run_cmds(self.image(mapper), before + cmds + [chips[name]] + TABLES)
                        self.assertEqual(got, wanted.split())

    def test_351_disk_system_mirroring(self):
        """$4025 turns the nametables, but only for the games without a chip."""
        fill = ["w A000 00", "pw 2000 11", "pw 2C00 22"]
        for mode, value, wanted in ((0x10, 0x08, HORIZONTAL), (0x10, 0xF7, VERTICAL), (0x00, 0x08, VERTICAL)):
            for place, first in (("w 5000 00", ""), ("w 5000 02", chip(0x8000, 0x0E)), ("w 5000 03", "w 9000 00")):
                cmds = fill + [place + ";clk 2"] + [first] * bool(first) + ["w 5002 %02X" % mode, "w 4025 %02X" % value]
                self.assertEqual(self.run_cmds(self.image(351), cmds + TABLES), wanted.split(), (mode, value, place))

    def test_interrupts(self):
        """The VRC4 counts CPU cycles and the MMC3 scanlines, each while it is in place."""
        count = vrc(A2A3, (0xF000, 0x0E), (0xF001, 0x0F), (0xF002, 0x06))
        for mapper, on, off in ((351, "w 5000 03", "w 5000 00"), (556, four(0, 0, 0x8F, 0), four(0, 0, 0x0F, 0))):
            self.assertEqual(self.run_cmds(self.image(mapper), [on] + count + ["irq;clk 4;irq"]), ["0", "1"])
            self.assertEqual(self.run_cmds(self.image(mapper), [on] + count + [off, "clk 4;irq", on, "irq;clk 4;irq"]), ["0", "0", "1"])
        for mapper, on, off in ((14, "w A131 02", "w A131 00"), (116, "w 4100 01", "w 4100 00")):
            count = ["w C000 00;w C001 00;w E001 00", "pa 0000;clk 12;pa 1000;irq"]
            self.assertEqual(self.run_cmds(self.image(mapper), [on] + count + [off, "irq", on, "irq"]), ["1", "0", "1"])

    def test_state_round_trip(self):
        for mapper, submapper in ((14, 0), (116, 0), (116, 3), (351, 0), (556, 0)):
            with self.subTest(mapper=mapper):
                path = self.rom(self.image(mapper, submapper, prg_ram_shift=7))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
