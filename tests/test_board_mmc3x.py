"""Tests for the boards with registers around an MMC3 (`crates/cart/src/board/mmc3x.rt`).

Each row gives register writes and what they must select, worked out from the register tables of
the wiki pages listed in `mmc3x.rt`. They pin the wiki's text, not a console.
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import nes2, run_cartcheck
from harness import STATECHECK, ines
from test_board_paged import prg_rom

# What `setup` puts on the MMC3's own lines: its PRG pages of 8 KiB, then its CHR pages of 1 KiB.
REGS = [0x04, 0x0A, 0x10, 0x11, 0x12, 0x13, 0x03, 0x14]
C = [0x04, 0x05, 0x0A, 0x0B, 0x10, 0x11, 0x12, 0x13]
READ_PRG = ["r 8100", "r A100", "r C100", "r E100"]
READ_CHR = [cmd for n in range(8) for cmd in ("pr %04X" % (n * 0x400), "pr %04X" % (n * 0x400 + 1))]


def setup(select=0x8000, data=0x8001, index=range(8)):
    """Bank registers 0 to 7. `index[m]` is what the board calls the MMC3's register `m`."""
    return [cmd for m, value in enumerate(REGS)
            for cmd in ("w %04X %02X" % (select, index[m]), "w %04X %02X" % (data, value))]


def chr_rom(pages):
    """1 KiB pages that hold their number, low byte first."""
    return b"".join(bytes([page & 0xFF, page >> 8]) * 512 for page in range(pages))


def plus(offset, first=0, count=8):
    return [page + offset if first <= n < first + count else page for n, page in enumerate(C)]


# Mapper 114's scrambled numbers, and 123's; then those of 114's submapper 1.
MIXED = [0, 2, 6, 1, 7, 3, 4, 5]
MIXED_1 = [0, 5, 1, 3, 7, 2, 4, 6]
PLAIN = setup()
S114 = setup(0xA000, 0xC000, MIXED)
S114_1 = setup(0xA000, 0x8001, MIXED_1)
S123 = setup(index=MIXED)

# (mapper, submapper, PRG pages, CHR pages, set-up, writes, PRG pages seen, CHR pages seen)
ROWS = [
    (37, 0, 32, 256, PLAIN, "w 6000 00", [3, 4, 6, 7], C),
    (37, 0, 32, 256, PLAIN, "w 7FFF 02", [3, 4, 6, 7], C),
    (37, 0, 32, 256, PLAIN, "w 6000 03", [11, 12, 14, 15], C),
    (37, 0, 32, 256, PLAIN, "w 6000 04", [19, 20, 30, 31], plus(0x80)),
    (37, 0, 32, 256, PLAIN, "w 6000 06", [19, 20, 30, 31], plus(0x80)),
    (37, 0, 32, 256, PLAIN, "w 6000 07", [27, 28, 30, 31], plus(0x80)),
    # The MMC3 takes the register for its RAM: disabled, or protected, it does not listen.
    (37, 0, 32, 256, PLAIN, "w A001 00;w 6000 07", [3, 4, 6, 7], C),
    (37, 0, 32, 256, PLAIN, "w A001 C0;w 6000 07", [3, 4, 6, 7], C),
    (44, 0, 128, 1024, PLAIN, "", [3, 4, 14, 15], C),
    (44, 0, 128, 1024, PLAIN, "w A001 82", [0x23, 0x24, 0x2E, 0x2F], plus(0x100)),
    (44, 0, 128, 1024, PLAIN, "w A001 85", [0x53, 0x54, 0x5E, 0x5F], plus(0x280)),
    (44, 0, 128, 1024, PLAIN, "w A001 86", [0x63, 0x74, 0x7E, 0x7F], plus(0x300)),
    (44, 0, 128, 1024, PLAIN, "w A001 87", [0x63, 0x74, 0x7E, 0x7F], plus(0x300)),
    (45, 0, 128, 1024, PLAIN, "", [3, 20, 62, 63], C),
    (45, 0, 128, 1024, PLAIN, "w 6000 80;w 6000 40;w 6000 1E;w 6000 30",
     [0x43, 0x44, 0x4E, 0x4F], plus(0x180)),
    # $F: all of the MMC3's lines, $8: one of them, $7: none.
    (45, 0, 128, 1024, PLAIN, "w 6000 20;w 6000 00;w 6000 0F;w 6000 00", [3, 20, 62, 63],
     [0x24, 0x25, 0x2A, 0x2B, 0x30, 0x31, 0x32, 0x33]),
    (45, 0, 128, 1024, PLAIN, "w 6000 20;w 6000 00;w 6000 08;w 6000 00", [3, 20, 62, 63], [0x20, 0x21] * 4),
    (45, 0, 128, 1024, PLAIN, "w 6000 20;w 6000 00;w 6000 07;w 6000 00", [3, 20, 62, 63], [0x20] * 8),
    # The fifth write is the first register's; $6001 starts over; bit 6 of the fourth locks.
    (45, 0, 128, 1024, PLAIN, "w 6000 80;w 6000 40;w 6000 1E;w 6000 30;w 6000 00",
     [0x43, 0x44, 0x4E, 0x4F], plus(0x100)),
    (45, 0, 128, 1024, PLAIN, "w 6000 80;w 6000 40;w 6000 1E;w 6000 70;w 6000 00",
     [0x43, 0x44, 0x4E, 0x4F], plus(0x180)),
    (45, 0, 128, 1024, PLAIN, "w 6000 80;w 6000 40;w 6000 1E;w 6000 70;w 6001 00", [3, 20, 62, 63], C),
    (45, 0, 128, 1024, PLAIN, "w 6000 80;w 6000 40;w 6000 1E;w 6000 70;w 6001 00;w 6000 00;w 6000 40",
     [0x43, 0x54, 0x7E, 0x7F], C),
    (47, 0, 32, 256, PLAIN, "w 6000 00", [3, 4, 14, 15], C),
    (47, 0, 32, 256, PLAIN, "w 6000 01", [19, 20, 30, 31], plus(0x80)),
    (47, 0, 32, 256, PLAIN, "w A001 00;w 6000 01", [3, 4, 14, 15], C),
    (49, 0, 64, 512, PLAIN, "", [0, 1, 2, 3], C),
    (49, 0, 64, 512, PLAIN, "w 6000 01", [3, 4, 14, 15], C),
    (49, 0, 64, 512, PLAIN, "w 6000 C1", [0x33, 0x34, 0x3E, 0x3F], plus(0x180)),
    (49, 0, 64, 512, PLAIN, "w 6000 60", [24, 25, 26, 27], plus(0x80)),
    (52, 0, 128, 1024, PLAIN, "", [3, 20, 30, 31], C),
    (52, 0, 128, 1024, PLAIN, "w 6000 7F", [0x73, 0x74, 0x7E, 0x7F], plus(0x380)),
    (52, 0, 128, 1024, PLAIN, "w 6000 26", [0x63, 0x74, 0x7E, 0x7F], plus(0x300)),
    # Without the mode bits, those of A17 mean nothing.
    (52, 0, 128, 1024, PLAIN, "w 6000 11", [3, 20, 30, 31], C),
    (52, 0, 128, 1024, PLAIN, "w 6000 FF;w 6000 00", [0x73, 0x74, 0x7E, 0x7F], plus(0x380)),
    (52, 14, 128, 1024, PLAIN, "w 6000 56", [0x63, 0x74, 0x7E, 0x7F], plus(0x380)),
    (52, 14, 128, 1024, PLAIN, "w 6000 42", [0x23, 0x34, 0x3E, 0x3F], plus(0x100)),
    (114, 0, 64, 512, S114, "", [3, 20, 62, 63], C),
    (114, 0, 64, 512, S114, "w 6001 01", [3, 20, 62, 63], plus(0x100)),
    (114, 0, 64, 512, S114, "w 6000 85", [10, 11, 10, 11], C),
    (114, 0, 64, 512, S114, "w 6000 A5", [8, 9, 10, 11], C),
    (182, 0, 64, 512, S114, "w 6000 A5", [8, 9, 10, 11], C),
    (114, 1, 64, 512, S114_1, "", [3, 20, 62, 63], C),
    (115, 0, 64, 512, PLAIN, "", [3, 20, 30, 31], C),
    (115, 0, 64, 512, PLAIN, "w 6001 01", [3, 20, 30, 31], plus(0x100)),
    (115, 0, 64, 512, PLAIN, "w 6000 40", [35, 52, 62, 63], C),
    (115, 0, 64, 512, PLAIN, "w 6000 EB", [52, 53, 54, 55], C),
    (248, 0, 64, 512, PLAIN, "w 6000 CB", [54, 55, 54, 55], C),
    # These two have nothing to do with the MMC3's RAM.
    (115, 0, 64, 512, PLAIN, "w A001 00;w 6000 EB", [52, 53, 54, 55], C),
    (123, 0, 64, 256, S123, "", [3, 20, 62, 63], C),
    (123, 0, 64, 256, S123, "w 5800 71", [22, 23, 22, 23], C),
    (123, 0, 64, 256, S123, "w 5FFF 73", [20, 21, 22, 23], C),
    (123, 0, 64, 256, S123, "w 5800 44", [8, 9, 8, 9], C),
    (187, 0, 64, 512, PLAIN, "", [3, 20, 62, 63], plus(0x100, 4)),
    (187, 0, 64, 512, PLAIN, "w 5000 96", [22, 23, 22, 23], plus(0x100, 4)),
    (187, 0, 64, 512, PLAIN, "w 5000 B6", [20, 21, 22, 23], plus(0x100, 4)),
    (189, 0, 64, 256, PLAIN, "", [0, 1, 2, 3], C),
    (189, 0, 64, 256, PLAIN, "w 4132 20", [8, 9, 10, 11], C),
    (189, 0, 64, 256, PLAIN, "w 6003 03", [12, 13, 14, 15], C),
    (191, 1, 32, 256, PLAIN, "", [3, 20, 24, 25], plus(0x80)),
    (191, 1, 32, 256, PLAIN, "w 90AA 01", [3, 20, 26, 27], plus(0x80)),
    (191, 1, 32, 256, PLAIN, "w 9FAA 02", [3, 20, 28, 29], plus(0x80)),
    (191, 1, 32, 256, PLAIN, "w 90AA 03", [3, 20, 30, 31], C),
    (191, 0, 32, 128, PLAIN, "w 90AA 01", [3, 20, 30, 31], C),
    (196, 0, 64, 256, setup(data=0x8002), "", [3, 20, 62, 63], C),
    (196, 0, 64, 256, setup(data=0x8004), "", [3, 20, 62, 63], C),
    (196, 0, 64, 256, setup(data=0x8008), "", [3, 20, 62, 63], C),
    (196, 0, 64, 256, setup(data=0x8002), "w 6000 20", [8, 9, 10, 11], C),
    (196, 1, 64, 256, setup(data=0x8002), "w 6000 20", [3, 20, 62, 63], C),
    (196, 2, 64, 256, setup(data=0x8004), "w 6000 20", [3, 20, 62, 63], C),
    (196, 3, 64, 256, setup(data=0x8002), "", [0, 1, 2, 3], C),
    (196, 3, 64, 256, setup(data=0x8002), "w 6000 10", [4, 5, 6, 7], C),
    (197, 0, 64, 512, PLAIN, "", [3, 20, 62, 63], [8, 9, 10, 11, 32, 33, 34, 35]),
    (197, 1, 64, 512, PLAIN, "", [3, 20, 62, 63], [20, 21, 22, 23, 36, 37, 38, 39]),
    (197, 2, 64, 512, PLAIN, "", [3, 20, 62, 63], [8, 9, 22, 23, 32, 33, 38, 39]),
    (197, 3, 32, 512, PLAIN, "w 6000 00", [3, 20, 30, 31], [8, 9, 10, 11, 32, 33, 34, 35]),
    (197, 3, 32, 512, PLAIN, "w 6000 08", [3, 4, 14, 15], [8, 9, 10, 11, 32, 33, 34, 35]),
    (197, 3, 32, 512, PLAIN, "w 6000 09", [19, 20, 30, 31], [8, 9, 10, 11, 32, 33, 34, 35]),
    (205, 0, 64, 512, PLAIN, "w 6000 00", [3, 20, 30, 31], C),
    (205, 0, 64, 512, PLAIN, "w 6000 01", [19, 20, 30, 31], plus(0x80)),
    (205, 0, 64, 512, PLAIN, "w 6000 02", [0x23, 0x24, 0x2E, 0x2F], plus(0x100)),
    (205, 0, 64, 512, PLAIN, "w 6000 03", [0x33, 0x34, 0x3E, 0x3F], plus(0x180)),
    # 367: 205's register, on the address lines.
    (367, 0, 64, 512, PLAIN, "w 6000 03", [3, 20, 30, 31], C),
    (367, 0, 64, 512, PLAIN, "w 6001 00", [19, 20, 30, 31], plus(0x80)),
    (367, 0, 64, 512, PLAIN, "w 7FFE 00", [0x23, 0x24, 0x2E, 0x2F], plus(0x100)),
    (367, 0, 64, 512, PLAIN, "w 6ABF 00", [0x33, 0x34, 0x3E, 0x3F], plus(0x180)),
    (367, 0, 64, 512, PLAIN, "w 5FFF 03", [3, 20, 30, 31], C),
    # 410 is a 45 as long as bit 6 of the third register is clear.
    (410, 0, 128, 1024, PLAIN, "", [3, 20, 62, 63], C),
    (410, 0, 128, 1024, PLAIN, "w 6000 80;w 6000 40;w 6000 1E;w 6000 30", [0x43, 0x44, 0x4E, 0x4F], [0x180 | page & 0x7F for page in C]),
    (250, 0, 64, 256, [cmd for m, v in enumerate(REGS) for cmd in ("w %04X FF" % (0x8000 + m), "w %04X FF" % (0x8400 + v))],
     "", [3, 20, 62, 63], C),
    (262, 0, 64, 1024, PLAIN, "w 4100 08", [3, 20, 62, 63], plus(0x100, 0, 2)),
    (262, 0, 64, 1024, PLAIN, "w 4100 04", [3, 20, 62, 63], plus(0x100, 2, 2)),
    (262, 0, 64, 1024, PLAIN, "w 4100 01", [3, 20, 62, 63], plus(0x100, 4, 2)),
    (262, 0, 64, 1024, PLAIN, "w 4100 02", [3, 20, 62, 63], plus(0x100, 6, 2)),
    # 472: the values that the menu writes for its four games, and then each combination of the PRG bits.
    (472, 0, 64, 512, PLAIN, "", [3, 20, 62, 63], C),
    (472, 0, 64, 512, PLAIN, "w 6001 B3", [3, 4, 14, 15], plus(0x80)),
    (472, 0, 64, 512, PLAIN, "w 6001 7B", [19, 20, 30, 31], plus(0x100)),
    (472, 0, 64, 512, PLAIN, "w 6001 BF", [35, 36, 46, 47], plus(0x180)),
    (472, 0, 64, 512, PLAIN, "w 6001 77", [51, 52, 62, 63], C),
    (472, 0, 64, 512, PLAIN, "w 6001 02", [3, 20, 30, 31], C),
    (472, 0, 64, 512, PLAIN, "w 6001 46", [35, 52, 62, 63], C),
    (472, 0, 64, 512, PLAIN, "w 6001 14", [3, 4, 46, 47], C),
    (472, 0, 64, 512, PLAIN, "w 6001 50", [19, 20, 62, 63], C),
    # The MMC3's highest CHR line counts only without bit 5.
    (472, 0, 64, 512, PLAIN, "w 8000 02;w 8001 90;w 6001 88", [3, 20, 62, 63], [n + 0x100 for n in C[:4] + [0x90] + C[5:]]),
    (472, 0, 64, 512, PLAIN, "w 8000 02;w 8001 90;w 6001 28", [3, 20, 62, 63], plus(0x100)),
    # Bit 0 locks it, a reset opens it, and it has one address in four.
    (472, 0, 64, 512, PLAIN, "w 6001 B3;w 6001 7A", [3, 4, 14, 15], plus(0x80)),
    (472, 0, 64, 512, PLAIN, "w 6001 B2;w 7FFD 7A", [19, 20, 30, 31], plus(0x100)),
    (472, 0, 64, 512, PLAIN, "w 6001 B3;rst 0", [3, 20, 62, 63], C),
    (472, 0, 64, 512, PLAIN, "w 6000 B3;w 6002 B3;w 6003 B3;w 5001 B3", [3, 20, 62, 63], C),
    # 473 starts with page 63 everywhere, then has any page four times, or an MMC3 of 16 KiB to 2 MiB.
    (473, 0, 256, 256, PLAIN, "", [63] * 4, list(range(8))),
    (473, 0, 256, 256, PLAIN, "w 4801 47;w 4800 5F", [63] * 4, list(range(8))),
    (473, 0, 256, 256, PLAIN, "w 4800 80", [63] * 4, C),
    (473, 0, 256, 256, PLAIN, "w 4800 20;w 4801 47;w 4803 FF", [0x47] * 4, list(range(0xF8, 0x100))),
    (473, 0, 256, 256, PLAIN, "w 4800 A5", [3, 20, 62, 63], C),
    (473, 0, 256, 256, PLAIN, "w 4800 A5;w 4801 C0;w 4803 1F", [0xC3, 0xD4, 0xFE, 0xFF], C),
    (473, 0, 256, 256, PLAIN, "w 4800 A0;w 4801 47", [0x47, 0x46, 0x46, 0x47], C),
    (473, 0, 256, 256, PLAIN, "w 4800 A3;w 4801 47", [0x43, 0x44, 0x4E, 0x4F], C),
    (473, 0, 256, 256, PLAIN, "w 4800 A6;w 4801 80", [0x83, 0x94, 0xFE, 0xFF], C),
    (473, 0, 256, 256, PLAIN, "w 4800 A7;w 4801 55;w 8000 47;w 8001 94", [0xFE, 0x94, 3, 0xFF], C),
    (473, 0, 256, 256, PLAIN, "w 4800 A7;w 8000 06;w 8001 C5;w 8000 02;w 8001 90", [0xC5, 0x14, 0xFE, 0xFF], C[:4] + [0x90] + C[5:]),
    (473, 0, 256, 256, PLAIN, "w 8000 06;w 8001 C5;w 4800 A5", [5, 20, 62, 63], C),
    (473, 0, 256, 256, PLAIN, "w 4800 E7;w 8001 94", [3, 20, 0xFE, 0xFF], C),
    # Bit 6 locks the MMC3's registers and not the ones around it.
    (473, 0, 256, 256, PLAIN, "w 4800 E5;w 8000 06;w 8001 05;w 4801 40", [0x43, 0x54, 0x7E, 0x7F], C),
    (473, 0, 256, 256, PLAIN, "w 4804 20;w 4C00 20;w 5800 20;w 6800 20;rst 0", [63] * 4, list(range(8))),
]


class Mmc3xBoardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def rom(self, image, name="mmc3x.nes"):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as out:
            out.write(image)
        return path

    def run_cmds(self, image, commands):
        done = run_cartcheck(self.rom(image), "\n".join(commands) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").split()

    def seen(self, image, commands):
        got = self.run_cmds(image, commands + READ_PRG + READ_CHR)
        self.assertNotIn("err", got)
        got = [int(v, 16) for v in got]
        return got[:4], [lo | hi << 8 for lo, hi in zip(got[4::2], got[5::2])]

    def test_pages(self):
        for mapper, submapper, prg, chr_pages, first, writes, wanted_prg, wanted_chr in ROWS:
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                image = nes2(prg_rom(prg), chr_rom(chr_pages), mapper=mapper, submapper=submapper)
                got = self.seen(image, first + [w for w in writes.split(";") if w])
                self.assertEqual(got, (wanted_prg, wanted_chr))

    def test_prg_mode(self):
        """Bit 6 of the bank select swaps the first page with the third, inside the block too."""
        swap = ["w 8000 40"]
        for mapper, writes, wanted in ((37, "w 6000 04", [30, 20, 19, 31]), (47, "w 6000 01", [30, 20, 19, 31]),
                                       (205, "w 6000 03", [0x3E, 0x34, 0x33, 0x3F])):
            image = nes2(prg_rom(64), chr_rom(512), mapper=mapper)
            self.assertEqual(self.seen(image, PLAIN + writes.split(";") + swap)[0], wanted)

    def chr_ram(self, image, page):
        """Whether 1 KiB page `page` takes writes, and what it holds without them."""
        put = ["w 8000 02", "w 8001 %02X" % page]
        before, after = self.run_cmds(image, put + ["pr 1000", "pw 1000 A7", "pr 1000"])
        return after == "A7", int(before, 16)

    def test_chr_ram_beside_chr_rom(self):
        """iNES headers say nothing of the RAM, so the mapper number has to."""
        for mapper, chr_pages, ram, rom in (
            (74, 256, [8, 9], [0, 7, 10, 255]), (192, 256, [8, 9, 10, 11], [0, 7, 12, 255]),
            (194, 256, [0, 1], [2, 8, 255]), (119, 64, [0x40, 0x47, 0x7F], [0, 8, 0x3F]),
            (191, 128, [0x80, 0x81, 0xFF], [0, 8, 0x7F]),
        ):
            image = ines(prg_rom(32), chr_rom(chr_pages), mapper=mapper)
            for page in ram:
                with self.subTest(mapper=mapper, ram=page):
                    self.assertEqual(self.chr_ram(image, page), (True, 0))
            for page in rom:
                with self.subTest(mapper=mapper, rom=page):
                    self.assertEqual(self.chr_ram(image, page), (False, page))

    def test_chr_ram_pages_differ(self):
        for mapper, pages in ((74, [8, 9]), (192, [8, 9, 10, 11]), (194, [0, 1]), (119, list(range(0x40, 0x48)))):
            image = ines(prg_rom(32), chr_rom(64), mapper=mapper)
            put = [cmd for page in pages for cmd in ("w 8000 02", "w 8001 %02X" % page, "pw 1000 %02X" % (page + 0x80))]
            get = [cmd for page in pages for cmd in ("w 8000 02", "w 8001 %02X" % page, "pr 1000")]
            self.assertEqual([int(v, 16) for v in self.run_cmds(image, put + get)], [page + 0x80 for page in pages])

    def test_191_trimmed_image(self):
        """An iNES image with all 256 KiB of CHR has the outer bank."""
        whole = ines(prg_rom(32), chr_rom(256), mapper=191)
        self.assertEqual(self.seen(whole, PLAIN), ([3, 20, 24, 25], plus(0x80)))
        self.assertEqual(self.chr_ram(whole, 0x80), (False, 0x80))
        trimmed = ines(prg_rom(32), chr_rom(128), mapper=191)
        self.assertEqual(self.seen(trimmed, PLAIN), ([3, 20, 30, 31], C))

    def test_unbanked_chr_ram(self):
        """8 KiB on the PPU's own lines, whatever the MMC3's banks are."""
        put = ["pw %04X %02X" % (n * 0x400, 0x90 + n) for n in range(8)]
        get = ["pr %04X" % (n * 0x400) for n in range(8)]
        wanted = [0x90 + n for n in range(8)]
        for mapper, submapper, switch, back in ((52, 13, "w 6000 0B", "w 6000 00"), (52, 14, "w 6000 20", "w 6000 00"),
                                                (262, 0, "w 4100 40", "w 4100 00"),
                                                # 410's third register; $6001 starts over.
                                                (410, 0, "w 6000 00;w 6000 00;w 6000 4F", "w 6001 00")):
            with self.subTest(mapper=mapper, submapper=submapper):
                image = nes2(prg_rom(64), chr_rom(1024), mapper=mapper, submapper=submapper, chr_ram_shift=7)
                got = self.run_cmds(image, switch.split(";") + put + PLAIN + get + [back] + get)
                self.assertEqual([int(v, 16) for v in got], wanted + C)

    def test_245_prg_a19(self):
        """The CHR lines that the board has no use for bank PRG ROM."""
        image = ines(prg_rom(128), mapper=245)
        put = ["pw 0400 5A", "pw 1C00 A5"]
        low, high = [3, 20, 62, 63], [67, 84, 126, 127]
        for writes, wanted in (([], low), (["w 8000 00", "w 8001 02"], high),
                               (["w 8000 82", "w 8001 02"], high), (["w 8000 82", "w 8001 01"], low)):
            with self.subTest(writes=writes):
                got = self.run_cmds(image, put + PLAIN + writes + READ_PRG + ["pr 0400", "pr 1C00"])
                self.assertEqual([int(v, 16) for v in got], wanted + [0x5A, 0xA5])

    def test_low_reads(self):
        """What answers below $8000. `--` is an open bus."""
        for mapper, chr_pages, commands, wanted in (
            (37, 256, "w 6000 04;r 6000", "--"), (47, 256, "w 6000 01;r 6000", "--"), (49, 512, "r 6000", "--"),
            (115, 512, "r 6002;r 6000", "60 --"), (187, 512, "r 5000", "D0"), (262, 1024, "r 4100", "41"),
            (205, 512, "r 6000", "--"), (367, 512, "r 6000", "--"), (410, 1024, "r 6000", "--"), (189, 256, "r 6000", "--"),
            (472, 512, "r 6001", "--"), (473, 256, "r 4800;w 6000 5A;r 6000", "-- 5A"),
        ):
            with self.subTest(mapper=mapper):
                image = nes2(prg_rom(32), chr_rom(chr_pages), mapper=mapper, prg_ram_shift=7)
                self.assertEqual(self.run_cmds(image, commands.split(";")), wanted.split())

    def test_473_prg_a21(self):
        """The third register's low half is above the second."""
        big = b"".join(bytes([page & 0xFF, page >> 8]) * 4096 for page in range(1024))
        image = nes2(big, chr_rom(256), mapper=473)
        for writes, wanted in (("w 4800 20;w 4801 05;w 4802 F2", 0x205), ("w 4800 A2;w 4801 05;w 4802 03;w 8000 06;w 8001 0E", 0x306)):
            got = self.run_cmds(image, writes.split(";") + ["r 8100", "r 8101"])
            self.assertEqual(int(got[1] + got[0], 16), wanted)

    def test_254_garbled_ram(self):
        image = nes2(prg_rom(32), chr_rom(128), mapper=254, prg_ram_shift=7)
        got = self.run_cmds(image, ["w A001 A5", "w 6000 3C", "r 6000", "w 8001 00", "r 6000", "w 8000 00", "r 6000"])
        self.assertEqual(got, ["%02X" % (0x3C ^ 0xA5)] * 2 + ["3C"])

    def irq(self, mapper, submapper, writes, lines=3):
        """Whether the line is low after `lines` rises of PPU A12."""
        image = nes2(prg_rom(32), chr_rom(256), mapper=mapper, submapper=submapper)
        rise = ["pa 0000", "clk 20", "pa 1000"]
        return self.run_cmds(image, writes.split(";") + rise * lines + ["irq"])[-1]

    def test_irq(self):
        normal = "w C000 %02X;w C001 00;w E001 00"
        for mapper, submapper, writes in ((115, 0, normal), (37, 0, normal), (119, 0, normal),
                                          (114, 0, "w A001 %02X;w C001 00;w E001 00"),
                                          (114, 1, "w C001 %02X;w A001 00;w E001 00"),
                                          (250, 0, "w C0%02X 00;w C400 00;w E400 00"),
                                          (196, 1, "w C000 %02X;w C002 00;w E002 00")):
            with self.subTest(mapper=mapper, submapper=submapper):
                self.assertEqual(self.irq(mapper, submapper, writes % 2), "1")
                self.assertEqual(self.irq(mapper, submapper, writes % 3), "0")
        # A latch of 0 is an interrupt for each line on 115 and none on 114.
        self.assertEqual(self.irq(115, 0, normal % 0), "1")
        self.assertEqual(self.irq(114, 0, "w A001 00;w C001 00;w E001 00", 1), "1")

    def test_state_round_trip(self):
        for mapper, submapper in sorted({(row[0], row[1]) for row in ROWS} | {(74, 0), (119, 0), (192, 0), (194, 0),
                                                                              (245, 0), (254, 0), (52, 13)}):
            with self.subTest(mapper=mapper, submapper=submapper):
                image = nes2(prg_rom(64), chr_rom(256), mapper=mapper, submapper=submapper)
                done = subprocess.run([STATECHECK, "roundtrip", self.rom(image), "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
