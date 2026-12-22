"""Tests for the multicarts around an MMC3 with outer registers at $6000-$7FFF
(`crates/cart/src/board/mmc3multi.rt`).

Each row gives register writes and what they must select, worked out from the register tables of
the wiki pages listed in `mmc3multi.rt`. They pin the wiki's text, not a console. Those of 259, 377 and 420
pin less: what other emulators answered, for boards that no text describes.
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import nes2, run_cartcheck
from harness import STATECHECK, ines
from test_board_mmc3x import C, PLAIN, READ_CHR, READ_PRG, chr_rom, plus
from test_board_paged import prg_rom

# The set-up again with CHR pages $90-$93 at $1000-$1FFF, to see where CHR A17 comes from.
HIGH = PLAIN + ["w 8000 %02X;w 8001 %02X" % (m, 0x8E + m) for m in range(2, 6)] + ["w 8000 07"]
HC = [0x04, 0x05, 0x0A, 0x0B, 0x90, 0x91, 0x92, 0x93]
WIRED = [8, 9, 22, 23, 32, 33, 38, 39]  # the set-up through 197's third wiring
P128, P256, P512 = [3, 4, 14, 15], [3, 20, 30, 31], [3, 20, 62, 63]


def up(offset, pages):
    return [page + offset for page in pages]


def pair(page):
    return [page, page + 1] * 2


def quad(page):
    return [page, page + 1, page + 2, page + 3]


R45 = "w 6000 80;w 6000 40;w 6000 %s;w 6000 30"

# (mapper, submapper, set-up, writes, PRG pages seen, CHR pages seen) with 1 MiB of each ROM.
ROWS = [
    # 126 and 422 differ in the order of two CHR lines, of which the board inverts one.
    (126, 0, PLAIN, "", P256, plus(0x100)),
    (126, 0, PLAIN, "w 6000 42", up(0x20, P128), plus(0x100)),
    (126, 0, PLAIN, "w 6000 23", up(0x20, P256), C),
    (126, 0, PLAIN, "w 6000 30", P256, plus(0x200)),
    (422, 0, PLAIN, "", P256, plus(0x200)),
    (422, 0, PLAIN, "w 6000 30", P256, plus(0x100)),
    (422, 0, PLAIN, "w 6000 43", up(0x30, P128), plus(0x200)),
    (422, 0, PLAIN, "w 6000 04", up(0x40, P256), plus(0x200)),
    (422, 0, HIGH, "w 6000 98", P256, plus(0x380)),
    (422, 0, HIGH, "w 6000 18", P256, up(0x300, HC)),
    # The games of other boards: NROM, UNROM, AxROM, and what the pages call nonsense.
    (422, 0, PLAIN, "w 6003 01", pair(2), plus(0x200)),
    (422, 0, PLAIN, "w 6003 02", pair(2), plus(0x200)),
    (422, 0, PLAIN, "w 6003 03", quad(0), plus(0x200)),
    (422, 0, PLAIN, "w 6003 0C", [7, 8, 30, 31], plus(0x200)),
    (422, 0, PLAIN, "w 6003 0E", [15, 16, 30, 31], plus(0x200)),
    (422, 0, PLAIN, "w 6003 0C;w 8000 06", [7, 14, 30, 31], plus(0x200)),
    (422, 0, PLAIN, "w 8000 06;w 6003 0D;w C000 02", [4, 5, 30, 31], plus(0x200)),
    (422, 0, PLAIN, "w 8000 06;w 6003 0F;w 9122 05", quad(20), plus(0x200)),
    # 8 KiB of CHR, and the locks: bit 7 of the fourth register, and those of the third's own.
    (422, 0, PLAIN, "w 6002 05;w 6003 10", P256, list(range(0x228, 0x230))),
    (422, 0, PLAIN, "w 6003 80;w 6000 42", P256, plus(0x200)),
    (422, 0, PLAIN, "w 6002 12;w 6002 05;w 6003 10", P256, list(range(0x238, 0x240))),
    (422, 0, PLAIN, "w 6002 80;w 6002 1D;w 6002 05;w 6003 10", P256, list(range(0x228, 0x230))),
    (422, 0, PLAIN, "w A001 00;w 6000 42", P256, plus(0x200)),
    (534, 0, PLAIN, "w 6000 43", up(0x30, P128), plus(0x200)),
    (134, 0, PLAIN, "", P256, C),
    (134, 0, PLAIN, "w 6001 05", up(0x10, P128), C),
    (134, 0, PLAIN, "w 6001 02", up(0x20, P256), C),
    (134, 0, PLAIN, "w 6001 84", quad(0), C),
    (134, 0, PLAIN, "w 6001 8D", pair(0x12), C),
    (134, 0, HIGH, "w 6001 70", P256, plus(0x180)),
    (134, 0, HIGH, "w 6001 30", P256, up(0x100, HC)),
    (134, 0, PLAIN, "w 6000 10", up(0x40, P256), C),
    (134, 0, PLAIN, "w 6000 20", P256, plus(0x200)),
    (134, 0, PLAIN, "w 6002 05;w 6000 08", P256, list(range(40, 48))),
    (134, 0, PLAIN, "w 6002 15;w 6000 08;w 6001 40", P256, list(range(40, 48))),
    (134, 0, PLAIN, "w 6000 80;w 6001 05", P256, C),
    (134, 0, PLAIN, "w 6002 04;w 6000 88;w 6002 0B", P256, list(range(56, 64))),
    # 259's register has the whole PRG bank, and takes a write whether or not the RAM may.
    (259, 0, PLAIN, "", pair(0), C),
    (259, 0, HIGH, "w 7FFF F5", pair(10), HC),
    (259, 0, PLAIN, "w 6000 0D", quad(24), C),
    (259, 0, PLAIN, "w A001 C0;w 6000 05", pair(10), C),
    (259, 0, PLAIN, "w A001 40;w 6000 05", pair(0), C),
    # 420: how many lines the MMC3 keeps, or 32 KiB from the first register alone.
    (420, 0, HIGH, "", P512, HC),
    (420, 0, PLAIN, "w 6000 20", P128, C),
    (420, 0, PLAIN, "w 6003 20", P256, C),
    (420, 0, PLAIN, "w 6003 04", [0x23, 0x34, 62, 63], C),
    (420, 0, PLAIN, "w 7FFC 20;w 6803 04", up(0x20, P128), C),
    (420, 0, PLAIN, "w 6003 DB;w 6002 FF;w 6000 51", P512, C),
    (420, 0, PLAIN, "w 6000 8B;w 6003 20", quad(20), C),
    (420, 0, PLAIN, "w 6000 FF", quad(28), C),
    (420, 0, PLAIN, "w A001 00;w 6000 82", quad(4), C),
    (420, 0, HIGH, "w 6001 7B", P512, HC),
    (420, 0, PLAIN, "w 6001 04", P512, plus(0x80)),
    (420, 0, HIGH, "w 6001 04", P512, plus(0x80)),
    (420, 0, HIGH, "w 6001 80", P512, plus(0x100)),
    (420, 0, HIGH, "w 6001 84", P512, plus(0x180)),
    (377, 0, PLAIN, "", P128, C),
    (377, 0, PLAIN, "w 6000 02", up(0x10, P128), plus(0x80)),
    (377, 0, PLAIN, "w 6000 04", up(0x20, P128), plus(0x100)),
    (377, 0, HIGH, "w 7FFF 20", up(0x40, P128), plus(0x200)),
    (377, 0, PLAIN, "w 6000 5B", up(0x10, P128), plus(0x80)),
    (377, 0, PLAIN, "w 6000 82;w 6000 04", up(0x10, P128), plus(0x80)),
    (377, 0, PLAIN, "w A001 00;w 6000 02", up(0x10, P128), plus(0x80)),
    (267, 0, PLAIN, "w 6000 C2", up(0x20, P256), plus(0x80)),
    (267, 0, HIGH, "w 6000 04", up(0x40, P256), plus(0x100)),
    (267, 0, PLAIN, "w 6000 20", P256, plus(0x200)),
    (287, 0, PLAIN, "w 6000 05", up(0x50, P128), plus(0x280)),
    (287, 0, PLAIN, "w 6000 2A", quad(0x28), plus(0x100)),
    (287, 0, PLAIN, "w A001 00;w 6000 05", P128, C),
    (291, 0, PLAIN, "w 6000 40", up(0x10, P128), plus(0x100)),
    (291, 0, PLAIN, "w 6000 64", quad(0x18), plus(0x100)),
    (291, 0, PLAIN, "w A001 00;w 6000 40", up(0x10, P128), plus(0x100)),
    (315, 0, PLAIN, "w 6800 03", up(0x10, P128), plus(0x180)),
    (315, 0, PLAIN, "w 6800 0C", up(0x20, P128), plus(0x40)),
    (315, 0, PLAIN, "w 6800 06", [0x31, 0x34, 0x33, 0x36], plus(0x80)),
    (315, 0, PLAIN, "w A001 C0;w 6800 03", P128, C),
    (321, 0, PLAIN, "", P128, C),
    (321, 0, PLAIN, "w 6004 00", up(0x10, P128), plus(0x80)),
    (321, 0, PLAIN, "w 6038 00", quad(12), C),
    (321, 0, PLAIN, "w 7FDC 00", quad(0x14), plus(0x80)),
    (321, 0, PLAIN, "w 6030 00", P128, C),
    (321, 0, PLAIN, "w A001 00;w 6004 00", P128, C),
    (322, 0, PLAIN, "w 6005 00", quad(8), C),
    (322, 0, PLAIN, "w 6004 00", pair(8), C),
    (322, 0, PLAIN, "w 6052 00", quad(0x64), plus(0x300)),
    (322, 0, PLAIN, "w 6028 00", up(0x10, P128), plus(0x80)),
    (322, 0, PLAIN, "w 60B0 00", up(0x40, P256), plus(0x200)),
    (322, 0, PLAIN, "w A001 00;w 6005 00", pair(0), C),
    (327, 0, PLAIN, "", P128, C),
    (327, 0, HIGH, "w 6003 00", up(0x30, P128), plus(0x180)),
    (327, 0, HIGH, "w 602B 00", up(0x20, P256), up(0x100, HC)),
    (327, 0, PLAIN, "w 6003 00;w 6005 00", up(0x30, P128), plus(0x180)),
    (334, 0, PLAIN, "w 6000 04", quad(8), C),
    (334, 0, PLAIN, "w 6001 04", quad(0), C),
    (339, 0, PLAIN, "w 6006 00", quad(12), C),
    (339, 0, PLAIN, "w 6005 00", pair(10), C),
    (339, 0, PLAIN, "w 601C 00", pair(0x38), plus(0x180)),
    (339, 1, PLAIN, "w 6005 00", quad(8), C),
    (339, 2, PLAIN, "w 6003 00", quad(4), C),
    (339, 2, PLAIN, "w 6002 00", pair(4), C),
    (339, 3, PLAIN, "w 6008 00", quad(0x10), plus(0x80)),
    (339, 3, PLAIN, "w 6005 00", pair(10), C),
    (339, 4, PLAIN, "w 6004 00", quad(8), C),
    (339, 4, PLAIN, "w 6003 00", pair(6), C),
    (339, 0, PLAIN, "w 6030 00;w 6005 00", up(0x20, P128), plus(0x100)),
    (344, 0, HIGH, "w 6001 00", up(0x10, P128), HC),
    (344, 0, HIGH, "w 6003 00", up(0x30, P128), plus(0x180)),
    (344, 0, HIGH, "w 6002 00", up(0x20, P128), plus(0x100)),
    (344, 0, PLAIN, "w 6005 00", pair(0x12), C),
    (348, 0, PLAIN, "w 6800 04", up(0x10, P128), plus(0x80)),
    (348, 0, PLAIN, "w 6800 0C", [0x31, 0x34, 0x33, 0x36], plus(0x180)),
    (361, 0, PLAIN, "w 7000 30", up(0x30, P128), plus(0x180)),
    (361, 0, PLAIN, "w 6000 30", P128, C),
    (361, 0, PLAIN, "w A001 00;w 7000 30", up(0x30, P128), plus(0x180)),
    (364, 0, PLAIN, "w 6000 40", up(0x20, P256), C),
    (364, 0, HIGH, "w 6000 30", P128, plus(0x100)),
    (366, 0, PLAIN, "w 6830 00", up(0x30, P128), plus(0x180)),
    (366, 0, PLAIN, "w 6890 00;w 6830 00", up(0x10, P128), plus(0x80)),
    (372, 0, PLAIN, "", P512, C),
    (372, 0, PLAIN, R45 % "1E", up(0x40, P128), plus(0x180)),
    (373, 0, PLAIN, R45 % "1E", up(0x40, P128), plus(0x180)),
    (373, 0, PLAIN, R45 % "3E", [0x41, 0x44, 0x43, 0x46], plus(0x180)),
    (373, 0, PLAIN, "w 6000 00;w 6000 00;w 6000 08;w 6000 00", P512, [0, 1] * 4),
    (373, 0, PLAIN, "w 6000 80;w 6000 40;w 6000 1E;w 6000 70;w 6000 00", up(0x40, P128), plus(0x180)),
    (373, 0, PLAIN, "w 6000 80;w 6000 40;w 6000 1E;w 6000 70;w 6001 00", P512, C),
    (401, 0, PLAIN, "w 6000 00;w 6000 04;w 6000 6F;w 6000 38", [0x67, 0x64, 0x66, 0x67], plus(0x200)),
    (376, 0, PLAIN, "w 7000 40", up(0x10, P128), plus(0x80)),
    (376, 0, PLAIN, "w 7001 01", up(0x20, P128), plus(0x100)),
    (376, 0, PLAIN, "w 7000 85", pair(10), C),
    (376, 0, PLAIN, "w 7000 A5", quad(8), C),
    (376, 0, PLAIN, "w 6000 40", P128, C),
    (391, 0, PLAIN, "w 6000 0A", up(0x20, P128), C),
    (391, 0, PLAIN, "w 6000 01", P256, C),
    (391, 0, HIGH, "w 6100 50", P256, plus(0x180)),
    (391, 0, HIGH, "w 6000 10", P256, HC),
    (391, 0, PLAIN, "w 6000 28", [3, 4, 3, 4], C),
    (391, 0, PLAIN, "w 6000 2C", [1, 4, 3, 6], C),
    (391, 0, PLAIN, "w 6000 80;w 6000 0A", P256, C),
    # 392 takes one write, whatever the MMC3 says of its RAM. Its menu has a test of its own.
    (392, 0, PLAIN, "w 6000 10", P128, C),
    (392, 0, PLAIN, "w 6000 FA", up(0x20, P128), plus(0x100)),
    (392, 0, HIGH, "w 7FFF 17", up(0x70, P128), plus(0x380)),
    (392, 0, PLAIN, "w 6000 11;w 6000 12", up(0x10, P128), plus(0x80)),
    (392, 0, PLAIN, "w 6000 03;w 6000 12", up(0x20, P128), plus(0x100)),
    (392, 0, PLAIN, "w A001 00;w 6000 12", up(0x20, P128), plus(0x100)),
    (393, 0, PLAIN, "w 6003 00", up(0x30, P128), C),
    (393, 0, PLAIN, "w 6022 00", quad(0x20), C),
    (393, 0, PLAIN, "w 8000 06;w 8001 06;w 6022 00", quad(0x24), C),
    (393, 0, PLAIN, "w 6031 00;w 8000 45", [0x1A, 0x1B, 0x1E, 0x1F], C),
    (395, 0, PLAIN, "w 6000 18", up(0x20, P256), plus(0x100)),
    (395, 0, PLAIN, "w 6000 20", up(0x40, P256), plus(0x200)),
    (395, 0, PLAIN, "w 6010 09", up(0x10, P128), C),
    (395, 0, HIGH, "w 6010 50", P256, plus(0x80)),
    (395, 0, PLAIN, "w 6010 80;w 6000 18", P256, C),
    (412, 0, PLAIN, "", P512, C),
    (412, 0, PLAIN, "w 6001 02", P256, C),
    (412, 0, PLAIN, "w 6001 06", up(0x20, P256), C),
    (412, 0, PLAIN, "w 6001 50", [0x13, 0x14, 0x3E, 0x3F], C),
    (412, 0, HIGH, "w 6001 A8", P512, plus(0x180)),
    (412, 0, HIGH, "w 6001 08", P512, up(0x100, HC)),
    (412, 0, PLAIN, "w 6000 14;w 6002 5A", pair(22), list(range(40, 48))),
    (412, 0, PLAIN, "w 6000 14;w 6002 5E", quad(20), list(range(40, 48))),
    (412, 0, PLAIN, "w 6001 01;w 6001 06", P512, C),
    (430, 0, HIGH, "w 6001 00", up(0x10, P128), HC),
    (430, 0, HIGH, "w 6002 00", up(0x20, P128), up(0x100, HC)),
    (430, 0, HIGH, "w 6007 00", up(0x30, P128), plus(0x180)),
    (430, 0, PLAIN, "w 6008 00", [3, 4, 3, 4], C),
    (432, 0, PLAIN, "w 6001 03", up(0x10, P128), C),
    (432, 0, HIGH, "w 6001 05", P256, plus(0x80)),
    (432, 0, PLAIN, "w 6001 18", up(0x20, P256), plus(0x100)),
    (432, 0, PLAIN, "w 6001 20", up(0x40, P256), plus(0x200)),
    (432, 1, PLAIN, "w 6001 42", [3, 4, 3, 4], C),
    (432, 1, PLAIN, "w 6001 C2", [1, 4, 3, 6], C),
    (432, 2, PLAIN, "w 6001 62", [1, 4, 3, 6], C),
    (432, 2, PLAIN, "w 6001 82;w 6001 03", P128, C),
    (432, 3, PLAIN, "w 6001 A0;w 6001 03", P256, WIRED),
    (432, 4, PLAIN, "w 6001 83;w 6001 03", up(0x10, P128), C),
    (441, 0, PLAIN, "w 6000 09", up(0x10, P128), C),
    (441, 0, PLAIN, "w 6000 02", up(0x20, P256), C),
    (441, 0, PLAIN, "w 6000 0C", [0, 5, 2, 7], C),
    (441, 0, HIGH, "w 6000 70", P256, plus(0x180)),
    (441, 0, HIGH, "w 6000 10", P256, HC),
    (441, 0, PLAIN, "w 6000 80;w 6000 09", P256, C),
    (443, 0, PLAIN, "w 6012 00", up(0x30, P128), C),
    (443, 0, HIGH, "w 6001 00", P128, up(0x100, HC)),
    (443, 0, PLAIN, "w 6004 00", quad(0), C),
    (443, 0, PLAIN, "w 600C 00", pair(2), C),
    (444, 0, HIGH, "w 6003 00", up(0x30, P128), plus(0x180)),
    (444, 1, HIGH, "w 6003 00", up(0x30, P128), up(0x100, HC)),
    (444, 2, HIGH, "w 6011 00", up(0x10, P128), plus(0x180)),
    (444, 3, HIGH, "w 6012 00", up(0x20, P128), up(0x100, HC)),
    (444, 3, HIGH, "w 6003 00", up(0x30, P128), HC),
    (444, 0, PLAIN, "w 6004 00", quad(0), C),
    (444, 0, PLAIN, "w 600C 00", pair(2), C),
    (457, 0, HIGH, "w 6000 03", up(0x30, P128), plus(0x180)),
    (457, 0, HIGH, "w 6000 0B", up(0x20, P256), up(0x100, HC)),
    (458, 0, PLAIN, "w 6005 00", pair(10), C),
    (458, 0, PLAIN, "w 6015 00", quad(8), C),
    (458, 1, PLAIN, "w 600D 00", quad(24), C),
    (458, 1, PLAIN, "w 6015 00", pair(10), C),
    (460, 0, PLAIN, "w 6005 00", up(0x10, P128), WIRED),
    (460, 0, PLAIN, "w 6024 00", [3, 4, 3, 4], WIRED),
    (460, 0, PLAIN, "w 6034 00", [1, 4, 3, 6], WIRED),
]


def commands(writes):
    return [w for w in writes.split(";") if w]


def board_image(mapper, submapper, prg=128, chr_pages=1024, **more):
    return nes2(prg_rom(prg), chr_rom(chr_pages), mapper=mapper, submapper=submapper, **more)


class Mmc3MultiBoard(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def rom(self, image):
        path = os.path.join(self.dir.name, "mmc3multi.nes")
        with open(path, "wb") as out:
            out.write(image)
        return path

    def run_cmds(self, image, cmds):
        cmds = [one for cmd in cmds for one in cmd.split(";")]
        done = run_cartcheck(self.rom(image), "\n".join(cmds) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").split()

    def seen(self, image, cmds):
        got = self.run_cmds(image, cmds + READ_PRG + READ_CHR)
        self.assertNotIn("err", got)
        got = [int(v, 16) for v in got]
        return got[:4], [lo | hi << 8 for lo, hi in zip(got[4::2], got[5::2])]

    def test_pages(self):
        for mapper, submapper, first, writes, wanted_prg, wanted_chr in ROWS:
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                got = self.seen(board_image(mapper, submapper), first + commands(writes))
                self.assertEqual(got, (wanted_prg, wanted_chr))

    def test_two_chips(self):
        """422's submappers pick the second chip, which follows the first, in different ways."""
        for submapper, writes, wanted in ((1, "", up(128, P256)), (1, "w 6000 20", P256),
                                          (2, "", P256), (2, "w 6001 04", up(128, P256))):
            with self.subTest(submapper=submapper, writes=writes):
                got = self.seen(board_image(422, submapper, prg=256), PLAIN + commands(writes))
                self.assertEqual(got[0], wanted)

    def test_392_menu(self):
        """A third chip of 32 KiB behind the other two, and 8 KiB of CHR RAM."""
        image = board_image(392, 0, prg=132, chr_ram_shift=7)
        got = self.run_cmds(image, PLAIN + READ_PRG + [
            "w 6000 03"] + READ_PRG + ["pw 0000 5A;pw 1C01 A5;pr 0000;pr 1C01;w 6000 10;pr 0000;pr 1C01"] + READ_PRG)
        self.assertEqual(got, ["80", "81", "82", "83"] * 2 + ["5A", "A5", "04", "00", "03", "04", "0E", "0F"])

    def test_ines_header(self):
        """Without NES 2.0 there is no submapper to read."""
        for mapper in (126, 134):
            image = ines(prg_rom(64), chr_rom(256), mapper=mapper)
            self.assertEqual(self.seen(image, PLAIN), (P256, C))

    def test_unbanked_chr_ram(self):
        """8 KiB on the PPU's own lines, whatever the MMC3's banks are."""
        put = ["pw %04X %02X" % (n * 0x400, 0x90 + n) for n in range(8)]
        get = ["pr %04X" % (n * 0x400) for n in range(8)]
        for mapper, switch, back, rom in (
            (372, "w 6000 00;w 6000 00;w 6000 2F", "w 6001 00", C), (393, "w 6008 00", "w 6000 00", C),
            (460, "w 6000 00", "w 6004 00", WIRED),
        ):
            with self.subTest(mapper=mapper):
                image = board_image(mapper, 0, chr_ram_shift=7)
                got = self.run_cmds(image, commands(switch) + put + PLAIN + get + [back] + get)
                self.assertEqual([int(v, 16) for v in got], [0x90 + n for n in range(8)] + rom)

    def test_banked_chr_ram(self):
        """8 KiB that the MMC3 banks: page 2 at $1000 is page 2 at $1400 too, and page 10."""
        for mapper, chr_pages, switch in ((327, 1024, "w 6010 00"), (345, 0, "w 6000 04")):
            with self.subTest(mapper=mapper):
                image = board_image(mapper, 0, chr_pages=chr_pages, chr_ram_shift=7)
                got = self.run_cmds(image, [switch, "w 8000 02", "w 8001 02", "pw 1000 A7", "w 8001 03", "pr 1000",
                                            "w 8000 03", "w 8001 02", "pr 1400", "w 8001 0A", "pr 1400"])
                self.assertEqual(got, ["00", "A7", "A7"])

    def test_345_prg(self):
        for writes, wanted in (("w 6000 82", quad(0x28)), ("w 6000 44", up(0x10, P128)), ("w 6000 C8", up(0x30, P128))):
            got = self.run_cmds(board_image(345, 0, chr_pages=0, chr_ram_shift=7), PLAIN + [writes] + READ_PRG)
            self.assertEqual([int(v, 16) for v in got], wanted)

    def test_single_nametables(self):
        """What one screen shows is still there in the other's half of the video memory."""
        for mapper, chr_pages, low, high in (
            (345, 0, "w 6000 20", "w 6000 30"),
            (422, 1024, "w 6001 02;w A000 02", "w 6001 02;w A000 03"),
            (126, 1024, "w 6003 20;w 8000 06;w 8001 00", "w 6003 20;w 8000 06;w 8001 10"),
        ):
            with self.subTest(mapper=mapper):
                image = board_image(mapper, 0, chr_pages=chr_pages, chr_ram_shift=0 if chr_pages else 7)
                got = self.run_cmds(image, ["w A000 00", "pw 2000 11", "pw 2C00 44", low, "pr 2400", high, "pr 2400",
                                            low, "pr 2C00"])
                self.assertEqual(got, ["11", "44", "11"])

    def test_mmc3_nametables(self):
        """$A000 still picks the arrangement, and on 422 its bit 1 needs the outer register's."""
        for mapper, submapper in sorted({row[:2] for row in ROWS}):
            for value, wanted in (("00", ["11", "22"]), ("01", ["11", "11"]), ("02", ["11", "22"])):
                with self.subTest(mapper=mapper, submapper=submapper, value=value):
                    got = self.run_cmds(board_image(mapper, submapper), [
                        "w A000 00", "pw 2000 11", "pw 2400 22", "w A000 " + value, "pr 2000", "pr 2400"])
                    self.assertEqual(got, wanted)

    def test_solder_pads(self):
        """A menu reads its pads in place of the ROM, or of its lowest address lines."""
        for mapper, submapper, writes, wanted in (
            (134, 0, "w 6000 40;r 8100", "00"), (443, 0, "w 6008 00;r 8100", "80"), (444, 0, "w 6008 00;r C100", "C0"),
            (432, 0, "w 6000 01;r 8100;w 6000 00;r 8100", "00 03"), (432, 1, "w 6000 01;r 8100;w 6001 20;r 8100", "03 00"),
            (432, 4, "w 6000 01;r 8100", "03"),
            (422, 0, "r 8101;w 6001 01;r 8101", "FF 03"), (126, 0, "w 6001 01;r 8101", "03"),
            (339, 0, "r 8103;w 6080 00;r 8103", "FF 00"),
            (458, 0, "w 6040 00;r 811F;w 6020 00;r 811F", "FF 00"), (458, 1, "w 6020 00;r 811F;w 6080 00;r 811F", "FF 00"),
        ):
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                self.assertEqual(self.run_cmds(board_image(mapper, submapper), PLAIN + commands(writes)), wanted.split())

    def test_ram(self):
        """Some boards have RAM under the registers. 422's never turns it off."""
        for mapper, writes, wanted in (
            (422, "w 6104 5A;w A001 00;r 6104", "5A"), (422, "w 6104 5A;w A001 C0;w 6104 A5;r 6104", "5A"),
            (126, "w A001 00;w 6104 5A;r 6104", "5A"), (366, "w 6100 5A;r 6100;w A001 00;r 6100", "5A --"),
            (327, "w 6100 5A;r 6100", "5A"), (395, "w 6100 5A;r 6100;w A001 00;r 6100", "5A --"),
            (287, "w 6100 5A;r 6100", "--"), (334, "r 6002;r 6000;w A001 00;r 6002", "60 -- --"),
            (457, "w 6100 5A;r 6100", "--"), (259, "w 6100 5A;r 6100", "--"), (377, "w 6100 5A;r 6100", "--"), (420, "w 6100 5A;r 6100", "--"), (134, "w 6100 5A;r 6100", "--"),
        ):
            with self.subTest(mapper=mapper, writes=writes):
                got = self.run_cmds(board_image(mapper, 0, prg_ram_shift=7), commands(writes))
                self.assertEqual(got, wanted.split())

    def irq(self, mapper, latch, lines=3):
        """Whether the line is low after `lines` rises of PPU A12."""
        rise = ["pa 0000", "clk 20", "pa 1000"]
        return self.run_cmds(board_image(mapper, 0, 32, 256),
                             ["w C000 %02X" % latch, "w C001 00", "w E001 00"] + rise * lines + ["irq"])[-1]

    def test_irq(self):
        for mapper in sorted({row[0] for row in ROWS} | {345}):
            invert = 0xFF if mapper == 534 else 0
            with self.subTest(mapper=mapper):
                self.assertEqual(self.irq(mapper, 2 ^ invert), "1")
                self.assertEqual(self.irq(mapper, 3 ^ invert), "0")

    def test_reset(self):
        """A reset clears the registers of the boards whose pages say so, and of no other."""
        cleared = {126, 134, 372, 373, 401, 412, 422, 457, 458, 460, 534}
        cleared |= {377, 420}  # No page says so, but two emulators do it.
        for mapper, submapper, first, writes, _, _ in ROWS:
            if "w 8" in writes or "w A" in writes:
                continue
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                image = board_image(mapper, submapper)
                wanted = self.seen(image, first + ([] if mapper in cleared else commands(writes)))
                for lockout in "01":
                    self.assertEqual(self.seen(image, first + commands(writes) + ["rst " + lockout]), wanted)

    def test_reset_opens_the_locks(self):
        for mapper, writes, pages in ((134, "w 6000 80;rst 0;w 6001 05", up(0x10, P128)),
                                      (412, "w 6001 01;rst 0;w 6001 06", up(0x20, P256)),
                                      (377, "w 6000 80;rst 0;w 6000 02", up(0x10, P128)),
                                      (422, "w 6003 80;rst 0;w 6000 42", up(0x20, P128)),
                                      (339, "w 6030 00;rst 0;w 6005 00", up(0x20, P128)),
                                      (327, "w 6003 00;rst 0;w 6005 00", up(0x30, P128))):
            with self.subTest(mapper=mapper):
                self.assertEqual(self.seen(board_image(mapper, 0), PLAIN + commands(writes))[0], pages)

    def test_state_round_trip(self):
        for mapper, submapper in sorted({row[:2] for row in ROWS} | {(345, 0)}):
            with self.subTest(mapper=mapper, submapper=submapper):
                path = self.rom(board_image(mapper, submapper, 64, 256))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
