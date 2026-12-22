"""Tests for the multicarts around an MMC1, and for mapper 1's submappers 5 and 7
(`crates/cart/src/board/mmc1multi.rt`).

Each row gives register writes and what they must select, worked out from the register tables of
mappers 297, 323, 374, 404, 461, 543 and 550 and of mapper 1's submappers on the wiki. They pin
those texts, not a console.
"""
import subprocess
import unittest

from cart_helpers import BoardCase, nes2
from harness import STATECHECK
from test_board_mmc1 import mmc1_write_cmds
from test_board_mmc3ext import HORIZONTAL, TABLES, VERTICAL

PAGE = 16384
FILL = ["pw 2000 11", "pw 2C00 22"]
CONTROL, CHR0, CHR1, PRG = 0x8000, 0xA000, 0xC000, 0xE000
READ_PRG = ["r 8100;r 8101", "r C100;r C101"]
READ_CHR = ["pr 0100;pr 0101", "pr 1100;pr 1101"]


def rom(count, size):
    """`count` pages of `size` bytes with their number at $100."""
    out = bytearray(count * size)
    for page in range(count):
        out[page * size + 0x100:page * size + 0x102] = bytes((page & 0xFF, page >> 8))
    return bytes(out)


def image(mapper, submapper=0, prg=128, chr_pages=256, **more):
    return nes2(rom(prg, PAGE), rom(chr_pages, 4096), mapper=mapper, submapper=submapper, **more)


def chip(address, value):
    """One register of the MMC1, by its five writes."""
    return ";".join(mmc1_write_cmds(address, value))


def outer(address, value):
    return "w %04X %02X;clk 2" % (address, value)


def setup(control, chr0, chr1, prg):
    return ";".join((chip(CONTROL, control), chip(CHR0, chr0), chip(CHR1, chr1), chip(PRG, prg)))


# The MMC1 with 4 KiB CHR banks: 32 KiB of PRG, the first or the last page fixed.
WHOLE, FIRST, LAST = 0x12, 0x1A, 0x1E
# (mapper, submapper, register writes, 16 KiB pages of PRG, 4 KiB pages of CHR)
ROWS = [
    (1, 5, setup(LAST, 0x05, 0x1F, 0x01), (0, 1), (5, 31)), (1, 5, setup(FIRST, 0x05, 0x1F, 0x01), (0, 1), (5, 31)),
    (1, 7, setup(LAST, 0x05, 0x1F, 0x03), (3, 15), (5, 31)), (1, 7, setup(WHOLE, 0x05, 0x1F, 0x07), (6, 7), (5, 31)),
    # $4120: bit 0 for the MMC1 and the upper 128 KiB; bit 1 is PRG A16 of the game without.
    (297, 0, "", (0, 3), (0, 1)), (297, 0, "w 8000 25", (2, 3), (10, 11)), (297, 0, "w 4120 02;w FFFF 1F", (5, 7), (30, 31)),
    (297, 0, "w 5F00 02;w 8000 10", (5, 7), (0, 1)), (297, 0, "w 4020 02;w 4220 02;w 8000 10", (1, 3), (0, 1)),
    (297, 0, "w 4120 01;clk 2;" + setup(LAST, 0x05, 0x1F, 0x0A), (10, 15), (37, 63)),
    (297, 0, "w 8000 25;w 4120 01;clk 2;" + setup(FIRST, 0x05, 0x1F, 0x02), (8, 10), (37, 63)),
    (323, 0, setup(LAST, 0x05, 0x1F, 0x0A), (2, 7), (5, 31)),
    (323, 0, outer(0x6000, 0x30) + ";" + setup(LAST, 0x05, 0x1F, 0x0A), (26, 31), (101, 127)),
    (323, 0, outer(0x7FFF, 0x78) + ";" + outer(0x6000, 0x00) + ";" + setup(WHOLE, 0x05, 0x1F, 0x02), (58, 59), (229, 255)),
    (323, 0, chip(PRG, 0x10) + ";" + outer(0x6000, 0x30), (0, 7), (0, 1)),
    (404, 0, setup(LAST, 0x05, 0x1F, 0x0A), (10, 15), (5, 31)),
    (404, 0, outer(0x6000, 0x07) + ";" + setup(LAST, 0x05, 0x1F, 0x02), (50, 63), (229, 255)),
    (404, 0, outer(0x6000, 0x45) + ";" + setup(LAST, 0x05, 0x1F, 0x02), (42, 47), (165, 191)),
    (404, 0, outer(0x6000, 0x44) + ";" + setup(LAST, 0x05, 0x1F, 0x0A), (34, 39), (133, 159)),
    (404, 0, outer(0x6000, 0x82) + ";" + outer(0x6000, 0x05) + ";" + setup(WHOLE, 0x05, 0x1F, 0x0A), (26, 27), (69, 95)),
    # Address bits: two games for the MMC1, and four of NROM-128 with the second CHR chip.
    (461, 0, outer(0x6004, 0) + ";" + setup(LAST, 0x05, 0x1F, 0x0A), (2, 7), (5, 31)),
    (461, 0, outer(0x600C, 0) + ";" + setup(LAST, 0x05, 0x1F, 0x0A), (14, 15), (37, 63)),
    (461, 0, outer(0x7FFA, 0) + ";" + setup(LAST, 0x05, 0x03, 0x01), (10, 10), (69, 67)),
    (461, 0, outer(0x6000, 0x0C), (0, 0), (64, 65)),
    # Bits 0 to 2 of the outer register are the game without an MMC1, but 6 and 7 are for one.
    (550, 0, "", (0, 1), (0, 1)), (550, 0, outer(0x7005, 0) + ";w 8000 12", (22, 23), (20, 21)),
    (550, 0, outer(0x6005, 0) + ";w 8000 13", (2, 3), (6, 7)), (550, 0, outer(0x7006, 0) + ";" + setup(LAST, 0x0D, 0x1A, 0x0A), (26, 31), (29, 26)),
    (550, 0, outer(0x700B, 0) + ";" + outer(0x7006, 0) + ";w FFFF 01", (12, 13), (10, 11)),
]


def serial(value):
    """Four bits for 543's register, lowest first."""
    return ";".join("w 5000 %02X;clk 2" % (0xF7 | (value >> bit & 1) << 3) for bit in range(4))


class Mmc1MultiBoard(BoardCase):
    def pages(self, rom_image, cmds, reads):
        got = [int(v, 16) for v in self.run_cmds(rom_image, cmds + reads)]
        return tuple(low | high << 8 for low, high in zip(got[::2], got[1::2]))

    def test_pages(self):
        for mapper, submapper, cmds, prg, chr_pages in ROWS:
            with self.subTest(mapper=mapper, writes=cmds):
                size = {(1, 5): 2, (1, 7): 16}.get((mapper, submapper), 128)
                rom_image = image(mapper, submapper, size, 32 if mapper == 1 else 256)
                self.assertEqual(self.pages(rom_image, [cmds] if cmds else [], READ_PRG), prg)
                self.assertEqual(self.pages(rom_image, [cmds] if cmds else [], READ_CHR), chr_pages)

    def test_8k_chr_banks(self):
        """With CHR in 8 KiB banks the lowest bit doesn't count."""
        for mapper, first, base in ((1, "", 0), (323, outer(0x6000, 0x10), 32), (404, outer(0x6000, 0x01), 32)):
            got = self.pages(image(mapper, 7 if mapper == 1 else 0), [first] * bool(first) + [setup(0x0E, 0x05, 0x1F, 0)], READ_CHR)
            self.assertEqual(got, (base + 4, base + 5))

    def test_374_goes_on_with_a_reset(self):
        for resets in range(6):
            for lockout in "01":
                cmds = ["rst " + lockout] * resets + [setup(LAST, 0x05, 0x1F, 0x0A)]
                game = resets % 4
                rom_image = image(374, prg=32, chr_pages=128)
                self.assertEqual(self.pages(rom_image, cmds, READ_PRG), (8 * game + 2, 8 * game + 7))
                self.assertEqual(self.pages(rom_image, cmds, READ_CHR), (32 * game + 5, 32 * game + 31))

    def test_323_menu_after_a_reset(self):
        cmds = [outer(0x6000, 0x38), "rst 0"]
        self.assertEqual(self.pages(image(323), cmds, READ_PRG), (0, 7))
        # The lock is off too.
        self.assertEqual(self.pages(image(323), cmds + [outer(0x6000, 0x10)], READ_PRG), (8, 15))
        # The others keep theirs.
        self.assertEqual(self.pages(image(404), [outer(0x6000, 0x82), "rst 0"], READ_PRG), (16, 31))

    def test_543(self):
        """PRG of 256 KiB, picked by four bits that come one by one."""
        rom_image = nes2(rom(128, PAGE), b"", mapper=543, prg_nvram_shift=10, chr_ram_shift=9)
        inner = setup(LAST, 0, 1, 0x0A)
        for value in range(16):
            game = value & 7
            self.assertEqual(self.pages(rom_image, [serial(value), inner], READ_PRG), (16 * game + 10, 16 * game + 15))
        # Three bits change nothing yet, and there is no way to start over.
        some = serial(5).split(";")
        self.assertEqual(self.pages(rom_image, [";".join(some[:6]), inner], READ_PRG), (10, 15))
        self.assertEqual(self.pages(rom_image, [";".join(some[:6]), inner, ";".join(some[6:])], READ_PRG), (90, 95))
        self.assertEqual(self.pages(rom_image, ["w 4FFF 08;w 6000 08;w 5FFF 08;clk 2;w 5000 08;clk 2", inner], READ_PRG), (10, 15))
        # 8 KiB of its CHR RAM can be reached.
        got = self.run_cmds(rom_image, [setup(LAST, 0, 1, 0), "pw 0000 11;pw 1000 22", setup(LAST, 2, 3, 0), "pr 0000;pr 1000", setup(LAST, 9, 4, 0), "pr 0000;pr 1000"])
        self.assertEqual(got, ["11", "22", "22", "11"])

    def test_543_ram(self):
        """Two chips of 32 KiB, 8 KiB of which are seen: (outer register, CHR bank) and the page."""
        rom_image = nes2(rom(128, PAGE), b"", mapper=543, prg_nvram_shift=10, chr_ram_shift=9)
        pages = {}
        for value in (8, 9, 10, 11, 12, 13, 14, 15):
            for bank in (0, 8):
                if value & 2:
                    pages[value, bank] = 4 + (value >> 2 & 1) * 2 + (value & 1)
                else:
                    pages[value, bank] = (value & 1) * 2 + (bank >> 3)
        self.assertEqual(set(pages.values()), set(range(8)))
        fill = []
        for (value, bank), page in pages.items():
            fill += [serial(value), chip(CHR0, bank), "w 6123 %02X;clk 2" % (0x40 + page)]
        look = []
        for value, bank in pages:
            look += [serial(value), chip(CHR0, bank), "r 6123"]
        self.assertEqual(self.run_cmds(rom_image, fill + look), ["%02X" % (0x40 + page) for page in pages.values()])

    def test_ram(self):
        """The MMC1's bit disables it, but not on 461."""
        for mapper, submapper, off in ((1, 7, "--"), (297, 0, "5A"), (404, 0, "--"), (461, 0, "5A"), (550, 0, "--")):
            with self.subTest(mapper=mapper):
                got = self.run_cmds(image(mapper, submapper, prg_ram_shift=7), ["w 6801 5A;clk 2;r 6801", chip(PRG, 0x10), "r 6801"])
                self.assertEqual(got, ["5A", off])
        self.assertEqual(self.run_cmds(image(323), ["w 6801 5A;clk 2;r 6801"]), ["--"])

    def test_nametables(self):
        both = ((0, HORIZONTAL), (1, VERTICAL))
        for header, wanted in both:
            got = self.run_cmds(image(1, 7, mirroring=header), FILL + [chip(CONTROL, 0x0C)] + TABLES)
            self.assertEqual(got, wanted.split())
            got = self.run_cmds(image(297, mirroring=header), FILL + ["w 4120 01;clk 2", chip(CONTROL, 0x0F)] + TABLES)
            self.assertEqual(got, VERTICAL.split())
            for mapper, submapper in ((1, 5), (323, 0), (374, 0), (404, 0), (461, 0), (543, 0), (550, 0)):
                for control, wanted_too in ((0x0E, VERTICAL), (0x0F, HORIZONTAL)):
                    got = self.run_cmds(image(mapper, submapper, mirroring=header), [chip(CONTROL, 0x0E)] + FILL + [chip(CONTROL, control)] + TABLES)
                    self.assertEqual(got, wanted_too.split(), mapper)

    def test_plain_mapper_1(self):
        """Submappers 0 and 5 differ where a program banks 32 KiB of PRG; iNES 1.0 has none."""
        for submapper, wanted in ((0, (1, 1)), (3, (1, 1)), (5, (0, 1))):
            got = self.pages(image(1, submapper, 2, 32), [setup(LAST, 0, 0, 1)], READ_PRG)
            self.assertEqual(got, wanted)

    def test_state_round_trip(self):
        for mapper, submapper in ((1, 5), (1, 7), (297, 0), (323, 0), (374, 0), (404, 0), (461, 0), (543, 0), (550, 0)):
            with self.subTest(mapper=mapper):
                path = self.rom(image(mapper, submapper, prg_ram_shift=7))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
