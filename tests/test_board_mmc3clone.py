"""Tests for the clones of the MMC3 that a pirate board wires, guards or scrambles
(`crates/cart/src/board/mmc3clone.rt`).

Each row gives register writes and what they must select, worked out from the register tables of
the wiki pages listed in `mmc3clone.rt`. They pin the wiki's text, not a console. Those of 238 and 258 pin
less: what other emulators answered, for boards that no text describes.
"""
import subprocess
import unittest

from cart_helpers import BoardCase, nes2, run_cartcheck
from harness import STATECHECK, ines
from test_board_mmc3multi import HC, HIGH, P128, P256, P512, board_image, commands, pair, quad, up
from test_board_mmc3port import eight
from test_board_mmc3x import C, PLAIN, READ_CHR, READ_PRG, chr_rom, plus, setup
from test_board_paged import prg_rom


def crossed(value):
    """The byte that the MMC3 of mapper 263 sees when the CPU writes `value`."""
    return (value & 0xD8) | (value & 0x20) >> 4 | (value & 4) << 3 | (value & 2) >> 1 | (value & 1) << 2


UNCROSSED = {crossed(value): value for value in range(256)}


def through_263(cmds):
    """MMC3 writes as 263 wants them: A12 for A0, and the byte's bits in another order."""
    out = []
    for cmd in commands(";".join(cmds)):
        word = cmd.split()
        if word[0] == "w" and int(word[1], 16) >= 0x8000:
            addr = int(word[1], 16)
            cmd = "w %04X %02X" % (addr & 0xE000 | (addr & 1) << 12, UNCROSSED[int(word[2], 16)])
        out.append(cmd)
    return out


def through_325(cmds):
    """MMC3 writes as 325 wants them: A3 for A0."""
    return [cmd.replace("01 ", "08 ", 1) if cmd[:2] == "w " else cmd for cmd in commands(";".join(cmds))]


# What 215 calls the MMC3's addresses and bank registers: the wiki's tables, for $5007 = 0 to 7.
ADDRS = [0x8000, 0x8001, 0xA000, 0xA001, 0xC000, 0xC001, 0xE000, 0xE001]
REAL_ADDRS = {
    1: [0xA001, 0xA000, 0x8000, 0xC000, 0x8001, 0xC001, 0xE000, 0xE001],
    3: [0xC001, 0x8000, 0x8001, 0xA000, 0xA001, 0xE001, 0xE000, 0xC000],
    4: [0xA001, 0x8001, 0x8000, 0xC000, 0xA000, 0xC001, 0xE000, 0xE001],
}
REAL_INDEX = {1: [0, 2, 6, 1, 7, 3, 4, 5], 2: [0, 5, 4, 1, 7, 2, 6, 3], 3: [0, 6, 3, 7, 5, 2, 4, 1],
              4: [0, 2, 5, 3, 6, 1, 7, 4]}


def through_215(mode, cmds):
    """MMC3 writes as 215 wants them while $5007 holds `mode`."""
    addrs = dict(zip(REAL_ADDRS.get(mode, ADDRS), ADDRS))
    index = {real: n for n, real in enumerate(REAL_INDEX.get(mode, range(8)))}
    out = ["w 5007 %02X" % mode]
    for cmd in commands(";".join(cmds)):
        word = cmd.split()
        if word[0] == "w" and int(word[1], 16) >= 0x8000:
            addr, data = int(word[1], 16), int(word[2], 16)
            if addr == 0x8000:
                data = data & 0xC0 | index[data & 7]
            cmd = "w %04X %02X" % (addrs[addr], data)
        out.append(cmd)
    return out


S263, S325 = through_263(PLAIN), through_325(PLAIN)
C325 = [0x04, 0x05, 0x28, 0x29, 0x10, 0x11, 0x30, 0x31]
C165 = [4, 5, 6, 7, 0x10, 0x11, 0x12, 0x13]
SECOND = ("w 8002 26;w 8001 04;w 8000 25;w 8001 20;w 8000 24;w 8001 18;w 8000 23;w 8001 3C;"
          "w 8000 08;w 8001 05;w 8000 09;w 8001 0E;w 8000 0B;w 8001 0C;w 8000 0D;w 8001 0C;w 8000 0F;w 8001 08;"
          "w 8000 10;w 8001 02;w 8000 11;w 8001 02;w 8000 17;w 8001 04;w 8000 19;w 8001 06;w 8000 1D;w 8001 08")

# (mapper, submapper, set-up, writes, PRG pages seen, CHR pages seen)
ROWS = [
    # 12: CHR A18 for either pattern table, whichever registers the MMC3 uses for it.
    (12, 0, PLAIN, "", P512, C),
    (12, 0, PLAIN, "w 4132 01", P512, plus(0x100, 0, 4)),
    (12, 0, PLAIN, "w 5F00 10", P512, plus(0x100, 4, 4)),
    (12, 0, PLAIN, "w 4132 11;w 8000 87", P512, up(0x100, C[4:] + C[:4])),
    (12, 0, PLAIN, "w 4132 01;w 8000 87", P512, up(0x100, C[4:]) + C[:4]),
    (12, 0, PLAIN, "w 4032 11", P512, C),
    # 121 with an outer bank; its guard has tests of its own.
    (121, 0, HIGH, "", P256, HC),
    (121, 0, HIGH, "w 5180 80", up(0x20, P256), up(0x100, HC)),
    (121, 0, HIGH, "w 5080 80;w 5100 80", P256, HC),
    (165, 0, PLAIN, "", P512, C165),
    (165, 0, PLAIN, "pr 0FE0", P512, [8, 9, 10, 11] + C165[4:]),
    (165, 0, PLAIN, "w 8000 04;w 8001 26;pr 1FE8", P512, C165[:4] + [0x24, 0x25, 0x26, 0x27]),
    (165, 0, PLAIN, "w 8000 04;w 8001 26;pr 1FE0;pr 1FD0", P512, C165),
    (165, 0, PLAIN, "pr 2FE0;pr 0EE0;pr 0FF0;pa 0FE0", P512, C165),
    (195, 0, HIGH, "", P512, HC),
    (536, 0, HIGH, "", P512, HC),
    (537, 0, HIGH, "", P512, HC),
    # 198's second chip, and 199's plain megabyte. Neither banks its CHR.
    (198, 0, PLAIN, "", [3, 20, 0x4E, 0x4F], eight(0)),
    (198, 0, PLAIN, "w 8001 45", [3, 0x45, 0x4E, 0x4F], eight(0)),
    (198, 0, PLAIN, "w 8001 5A;w 8000 06;w 8001 BF", [0x3F, 0x4A, 0x4E, 0x4F], eight(0)),
    (198, 0, PLAIN, "w 8000 46", [0x4E, 20, 3, 0x4F], eight(0)),
    (199, 0, PLAIN, "", [3, 20, 126, 127], eight(0)),
    (199, 0, PLAIN, "w 8001 45;w 8000 06;w 8001 DA", [0x5A, 0x45, 126, 127], eight(0)),
    (199, 0, PLAIN, "w 8000 46", [126, 20, 3, 127], eight(0)),
    # 208: 32 KiB of PRG by the board's register, or by the MMC3's register 6.
    (208, 0, HIGH, "", quad(12), HC),
    (208, 0, PLAIN, "w 4800 00", quad(0), C),
    (208, 0, PLAIN, "w 4FFF CE", quad(0), C),
    (208, 0, PLAIN, "w 6800 01", quad(4), C),
    (208, 0, PLAIN, "w 6FFF 10", quad(8), C),
    (208, 0, PLAIN, "w 4700 00;w 5000 00;w 7000 00", quad(12), C),
    (208, 1, PLAIN, "", quad(0), C),
    (208, 1, PLAIN, "w 4800 11;w 8000 06;w 8001 17", quad(20), C),
    # 258: 215's NROM games, without its outer banks or its scrambling.
    (258, 0, HIGH, "", P128, HC),
    (258, 0, HIGH, "w 5001 3F;w 5007 01;w 5000 4F", P128, HC),
    (258, 0, HIGH, "w 5000 85", pair(10), HC),
    (258, 0, HIGH, "w 5FF8 8F", pair(14), HC),
    (258, 0, HIGH, "w 5000 A5", quad(8), HC),
    (258, 0, HIGH, "w 5000 E6", quad(12), HC),
    (258, 0, HIGH, "w 5002 85;w 6000 85;w 4000 85", P128, HC),
    (238, 0, HIGH, "w 4020 03;w 5000 FF;w 7FFF 01", P512, HC),
    # 215: outer banks of 256 or 128 KiB, and NROM games inside them.
    (215, 0, HIGH, "", up(0x60, P256), up(0x300, HC)),
    (215, 0, HIGH, "w 5001 05", up(0x20, P256), up(0x100, HC)),
    (215, 0, HIGH, "w 5001 0A", up(0x40, P256), up(0x200, HC)),
    (215, 0, HIGH, "w 5000 40;w 5001 3F", up(0x70, P128), plus(0x380)),
    (215, 0, HIGH, "w 5000 40;w 5001 00", P128, C),
    (215, 0, HIGH, "w 5FF8 40;w 5FF9 20", P128, plus(0x80)),
    (215, 0, PLAIN, "w 5001 00;w 5000 85", pair(10), C),
    (215, 0, PLAIN, "w 5001 00;w 5000 A5", quad(8), C),
    (215, 0, PLAIN, "w 5001 01;w 5000 8D", pair(0x3A), C),
    (215, 0, PLAIN, "w 5001 10;w 5000 E5", quad(0x18), C),
    (215, 0, PLAIN, "w 5001 00;w 5000 ED", quad(8), C),
    (215, 0, PLAIN, "w 5001 00;w 5002 85", P256, C),
    (215, 1, HIGH, "", up(0xE0, P256), up(0x700, HC)),
    (215, 1, HIGH, "w 5001 09", up(0xA0, P256), up(0x400, HC)),
    (215, 1, HIGH, "w 5001 06", up(0x40, P256), up(0x300, HC)),
    # 219: 128 KiB in an outer bank of two registers, and the second set of bank registers.
    (219, 0, HIGH, "", up(0x30, P128), plus(0x180)),
    (219, 0, HIGH, "w 5002 00", up(0x20, P128), plus(0x100)),
    (219, 0, HIGH, "w 5FFF DF", up(0x10, P128), plus(0x80)),
    (219, 0, HIGH, "w 5002 FE;w 5003 DF", P128, C),
    (219, 0, HIGH, "w 5002 00;w 5003 00;w 5003 20", up(0x20, P128), plus(0x100)),
    (219, 0, PLAIN, SECOND, up(0x30, [8, 1, 6, 15]), up(0x180, [0x57, 0x57, 0x56, 0x55, 0x21, 0x22, 0x23, 0x24])),
    (219, 0, PLAIN, SECOND + ";w 8002 07", up(0x30, P128), plus(0x180)),
    (219, 0, PLAIN, SECOND + ";w 8002 07;w 8001 05", up(0x30, [3, 5, 14, 15]), plus(0x180)),
    # 263 and 325: the MMC3 as it is, behind other lines.
    (263, 0, S263, "", P512, C),
    (325, 0, S325, "", [3, 24, 62, 63], C325),
    (325, 0, S325, "w 8004 06;w 8008 0B", [7, 24, 62, 63], C325),
    # 369: two NROM games, mapper 40's, and two of the MMC3's in 128 and 256 KiB.
    (369, 0, PLAIN, "", quad(0), eight(0)),
    (369, 0, PLAIN, "w 4100 01", quad(4), eight(8)),
    (369, 0, PLAIN, "w 4100 13", [12, 13, 8, 15], eight(24)),
    (369, 0, PLAIN, "w 5FFF 13;w FFFF 05", [12, 13, 13, 15], eight(24)),
    (369, 0, PLAIN, "w 4100 37", up(0x10, P128), plus(0x80)),
    (369, 0, HIGH, "w 4100 37", up(0x10, P128), up(0x80, [page & 0x7F for page in HC])),
    (369, 0, PLAIN, "w 4100 FF", up(0x20, P256), plus(0x100)),
    (369, 0, PLAIN, "w 4100 FF;w 4000 37;w 6100 37;w 8100 37", up(0x20, P256), plus(0x100)),
    # 399: the byte's highest bit says which of two banks.
    (399, 0, [], "", [0, 0, 0, 127], quad(0) * 2),
    (399, 0, [], "w 8000 05;w 8000 82;w 8001 23;w 8001 C5", [0, 0x23, 0x45, 127], quad(20) + quad(8)),
    (399, 0, [], "w 9FFE FD;w 9FFF 7E", [0, 0x7E, 0, 127], quad(0) + quad(20)),
    # 513: PRG A19 and A20 are the top of the CHR register for the PPU's address.
    (513, 0, PLAIN, "", P512, C),
    (513, 0, PLAIN, "w 8000 00;w 8001 44", [0x43, 0x54, 62, 63], C),
    (513, 0, PLAIN, "w 8000 00;w 8001 84", [0x83, 0x94, 62, 63], C),
    (513, 0, PLAIN, "w 8000 00;w 8001 C4", [0x83, 0x94, 62, 63], C),
    (513, 0, PLAIN, "w 8000 02;w 8001 50", P512, C),
    (513, 0, PLAIN, "w 8000 02;w 8001 50;pa 1000", [0x43, 0x54, 62, 63], C),
    (513, 0, PLAIN, "w 8000 02;w 8001 50;pa 3000;w 8000 47", [62, 0x54, 0x43, 63], C),
]
MAPPERS = sorted({row[:2] for row in ROWS})
SIZES = {(198, 0): (80, 1024), (215, 1): (256, 2048), (513, 0): (192, 1024)}

# 208's table, as the wiki gives it.
TABLE_208 = bytes.fromhex(
    "59595959595959595949190959491909" "59595959595959595141110151411101"
    "59595959595959595949190959491909" "59595959595959595141110151411101"
    "00104050001040500000000000000000" "08184858081848580000000000000000"
    "00104050001040500000000000000000" "08184858081848580000000000000000"
    "59595959595959595848180858481808" "59595959595959595040100050401000"
    "59595959595959595848180858481808" "59595959595959595040100050401000"
    "01114151011141510000000000000000" "09194959091949590000000000000000"
    "01114151011141510000000000000000" "09194959091949590000000000000000")


class Mmc3CloneBoard(BoardCase):
    def image(self, mapper, submapper=0, **more):
        return board_image(mapper, submapper, *SIZES.get((mapper, submapper), (128, 1024)), **more)

    def written(self, mapper, cmds):
        """`cmds` for an MMC3, as the board wants them."""
        through = {263: through_263, 325: through_325}.get(mapper)
        return through(cmds) if through else commands(";".join(cmds))

    def seen(self, image, cmds):
        """The PRG and CHR pages after `cmds`, which may read something themselves."""
        got = self.run_cmds(image, cmds + READ_PRG + READ_CHR)
        self.assertNotIn("err", got)
        got = [int(v, 16) for v in got[-20:]]
        return got[:4], [lo | hi << 8 for lo, hi in zip(got[4::2], got[5::2])]

    def test_pages(self):
        for mapper, submapper, first, writes, wanted_prg, wanted_chr in ROWS:
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                got = self.seen(self.image(mapper, submapper), first + commands(writes))
                self.assertEqual(got, (wanted_prg, wanted_chr))

    def test_12_language(self):
        """The bit that is set on every cartridge known; the others are the bus's."""
        self.assertEqual(self.run_cmds(self.image(12), ["r 4132;r 5100;r 5E32;r 4032"]), ["41", "51", "--", "--"])

    def test_12_magic_card(self):
        """Submapper 1 is a copier's RAM cartridge, not this board: it answers at $4500 and not at $4100."""
        self.assertEqual(self.run_cmds(self.image(12, 1), ["r 4500;r 4100"]), ["4F", "--"])

    def test_121_array(self):
        got = self.run_cmds(self.image(121), [
            "r 5000", "w 5000 01", "r 5FFF", "w 5123 02", "r 5000", "w 5000 FF", "r 5000", "w 5000 04", "r 5000", "r 4FFF"])
        self.assertEqual(got, ["83", "83", "42", "00", "83", "--"])

    def test_121_guard(self):
        """$8003 puts what $8001 last got, turned round, in place of one of the MMC3's banks."""
        for writes, wanted in (
                ("w 8001 14;w 8003 2A", [3, 10, 30, 31]),
                ("w 8001 14;w 8003 2A;w 8001 21;w 8001 28", [3, 5, 30, 31]),
                ("w 8001 14;w 8003 28;w 8001 28", [3, 20, 5, 31]),
                ("w 8001 14;w 8003 26;w 8001 28", [8, 20, 30, 5]),  # $26 names the MMC3's register 6 too
                ("w 8001 14;w 8003 2C;w 8001 28", [3, 20, 30, 10]),
                ("w 8001 14;w 8003 2C;w 8001 00;w 8003 2C", [3, 20, 30, 10]),
                ("w 8001 14;w 8003 2A;w 8003 3F;w 8003 2F", [3, 10, 30, 10]),
                ("w 8001 14;w 8003 2A;w 8003 28;w 8003 01", P256),
                ("w 8001 14;w 8003 20;w 8001 28;w 8003 6F", [30, 20, 3, 10]),
                ("w 8001 14;w 8003 29", [3, 20, 30, 10]),
                ("w 8001 14;w 8003 2B", [3, 20, 30, 10]),
                ("w 8001 14;w 8003 3C", [3, 20, 30, 10])):
            for pages in (32, 128):
                with self.subTest(writes=writes, pages=pages):
                    got = self.seen(board_image(121, 0, pages, 512), PLAIN + commands(writes))[0]
                    self.assertEqual(got, wanted)

    def test_121_chr_a18(self):
        """The board without an outer bank wires CHR A18 to the PPU's A12."""
        got = self.seen(board_image(121, 0, 32, 512), PLAIN + ["w 5180 80"])
        self.assertEqual(got, (P256, plus(0x100, 4, 4)))

    def test_165_chr_ram(self):
        """Page 0 of either pattern table is the board's 4 KiB of RAM."""
        old = ines(prg_rom(16), chr_rom(128), mapper=165)
        for image in (self.image(165, chr_ram_shift=6), old):
            got = self.run_cmds(image, PLAIN + [
                "w 8000 00", "w 8001 03", "pw 0D23 5A", "pr 0D23", "w 8000 02", "w 8001 00", "pr 1D23",
                "w 8001 04", "pr 1C00", "pw 1C00 99", "pr 1C00", "pr 0FE0", "pr 0C00"])
            self.assertEqual(got, ["5A", "5A", "07", "07", "00", "0B"])

    def test_165_latch_turns_after_the_read(self):
        got = self.run_cmds(self.image(165), PLAIN + ["w 8000 01;w 8001 20;w 8000 00;w 8001 10", "pr 0C00", "pr 0FE0", "pr 0C00"])
        self.assertEqual(got, ["13", "13", "23"])

    def test_195_windows(self):
        """A write to the CHR page `select` moves the RAM to `first`."""
        image = self.image(195, chr_ram_shift=7)
        for select, first, count in ((0x80, 0x28, 4), (0x82, 0x00, 4), (0x88, 0x4C, 4), (0x8A, 0x64, 4),
                                     (0xC0, 0x46, 2), (0xC2, 0x7C, 2), (0xC8, 0x0A, 2)):
            with self.subTest(select=select):
                cmds = ["w 8000 02", "w 8001 %02X" % select, "pw 1000 00"]
                wanted = []
                for page in range(max(first - 1, 0), first + count + 1):
                    cmds += ["w 8001 %02X" % page, "pw 1000 A5", "pr 1000"]
                    wanted.append("A5" if first <= page < first + count else "%02X" % page)
                self.assertEqual(self.run_cmds(image, cmds), wanted)

    def test_195_no_window(self):
        image = self.image(195, chr_ram_shift=7)
        for select in (0xCA, 0x90, 0xD0):
            with self.subTest(select=select):
                cmds = ["w 8000 02", "w 8001 %02X" % select, "pw 1000 00"]
                pages = (0x28, 0x00, 0x4C, 0x64, 0x46, 0x7C, 0x0A)
                for page in pages:
                    cmds += ["w 8001 %02X" % page, "pw 1000 A5", "pr 1000"]
                self.assertEqual(self.run_cmds(image, cmds), ["%02X" % page for page in pages])

    def test_195_ram(self):
        """RAM lies at $28-$2B at power-on; it is 8 KiB, seen through the MMC3's low three lines;
        and only a write to a page of ROM from $80 on moves it."""
        image = self.image(195, chr_ram_shift=7)
        got = self.run_cmds(image, [
            "w 8000 02;w 8001 28;pw 1000 A5;pr 1000", "w 8001 30;pw 1000 00;w 8001 28;pr 1000",
            "w 8001 82;pr 1000;w 8001 28;pr 1000", "w 8001 82;pw 1000 00;w 8001 28;pr 1000;w 8001 00;pr 1000",
            "w 8001 88;pw 1000 00;w 8001 4C;pw 1000 5A;w 8001 82;pw 1000 00;w 8001 00;pr 1000"])
        self.assertEqual(got, ["A5", "A5", "82", "A5", "28", "A5", "A5"])

    def test_low_ram(self):
        """4 KiB more of RAM at $5000-$5FFF, if the header counts it or the board always has it."""
        cmds = ["w 5123 5A", "w 6123 A5", "r 5123", "r 6123", "r 5FFF", "r 4FFF"]
        for mapper in (195, 198, 199):
            with self.subTest(mapper=mapper):
                self.assertEqual(self.run_cmds(self.image(mapper, prg_ram_shift=6, prg_nvram_shift=7), cmds), ["5A", "A5", "00", "--"])
                self.assertEqual(self.run_cmds(self.image(mapper, prg_nvram_shift=7), cmds), ["--", "A5", "--", "--"])
        for mapper, first in ((195, "--"), (198, "5A"), (199, "5A")):
            with self.subTest(mapper=mapper, header="iNES"):
                got = self.run_cmds(ines(prg_rom(16), b"", mapper=mapper), cmds)
                self.assertEqual(got[:2], [first, "A5"])

    def test_plain_chr_ram(self):
        """198 and 199 don't bank their 8 KiB; 513 banks 32 KiB."""
        for mapper in (198, 199):
            with self.subTest(mapper=mapper):
                got = self.run_cmds(nes2(prg_rom(32), b"", mapper=mapper, chr_ram_shift=7), PLAIN + [
                    "pw 0123 5A;pw 1123 A5", "w 8000 80;w 8001 44", "pr 0123;pr 1123"])
                self.assertEqual(got, ["5A", "A5"])
        got = self.run_cmds(nes2(prg_rom(32), b"", mapper=513, chr_ram_shift=9), [
            "w 8000 02;w 8001 1F;pw 1123 5A;w 8001 0F;pw 1123 A5;pr 1123;w 8001 DF;pr 1123"])
        self.assertEqual(got, ["A5", "5A"])

    def test_208_guard(self):
        cmds, wanted = [], []
        for index, value in enumerate(TABLE_208):
            data = (index * 37 + 11) & 0xFF
            at = index & 3
            cmds += ["w %04X %02X" % (0x5000 + index * 8 % 0x800, index), "w %04X %02X" % (0x5800 + index * 4 + at, data),
                     "r %04X" % (0x5FFC + at)]
            wanted.append("%02X" % (data ^ value))
        self.assertEqual(self.run_cmds(self.image(208), cmds), wanted)
        self.assertEqual(self.run_cmds(self.image(208, 1), ["w 5000 40;w 5800 4C;r 5800"]), ["--"])
        got = self.run_cmds(self.image(208), ["w 5000 48;w 5800 11;w 5801 22;w 5802 33;w 5803 44;r 5800;r 5801;r 5802;r 5803;r 5000"])
        self.assertEqual(got, ["11", "22", "33", "44", "--"])

    def test_238_guard(self):
        """One byte for all addresses, in place of the RAM."""
        got = self.run_cmds(self.image(238, prg_ram_shift=7), [
            "r 5000;w 4020 01;r 4020;r 7FFF;w 5123 FE;r 6000;w 6000 FF;r 4100;w 7FFF 7C;r 5000", "w 6000 03;w 8000 00;w FFFF 01;r 6000"])
        self.assertEqual(got, "00 02 02 02 03 00 03".split())

    def test_258_guard(self):
        got = self.run_cmds(self.image(258), ["w 5000 FF"] + ["r %04X" % (0x5000 + n) for n in range(8)] + ["r 5FFB;r 57F6;r 4FFB"])
        self.assertEqual(got, "50 50 50 51 52 54 5F 50 51 5F --".split())

    def test_208_nametables(self):
        cmds = ["w 4800 00", "w A000 01", "pw 2000 11", "pw 2400 22", "pr 2400", "w 4800 20", "w A000 00", "pr 2400"]
        self.assertEqual(self.run_cmds(self.image(208), cmds), ["22", "11"])

    def test_215_scrambled(self):
        """Every pattern of $5007 leads to the same MMC3, by the wiki's tables."""
        rise = ["pa 0000", "clk 20", "pa 1000"]
        for mode in range(8):
            with self.subTest(mode=mode):
                image = self.image(215)
                got = self.seen(image, ["w 5001 00"] + through_215(mode, PLAIN))
                self.assertEqual(got, (P256, C))
                got = self.run_cmds(image, through_215(mode, [
                    "w A000 00", "pw 2000 11", "pw 2400 22", "pr 2400", "w A000 01", "pr 2400"]))
                self.assertEqual(got, ["22", "11"])
                for latch, wanted in ((2, "1"), (3, "0")):
                    cmds = ["w C000 %02X" % latch, "w C001 00", "w E001 00"] + rise * 3 + ["irq", "w E000 00", "irq"]
                    self.assertEqual(self.run_cmds(image, through_215(mode, cmds)), [wanted, "0"])

    def test_mmc3_nametables(self):
        for mapper, submapper in MAPPERS:
            if (mapper, submapper) == (208, 0):
                continue
            with self.subTest(mapper=mapper, submapper=submapper):
                got = self.run_cmds(self.image(mapper, submapper), self.written(mapper, [
                    "w A000 00", "pw 2000 11", "pw 2400 22", "pr 2400", "w A000 01", "pr 2400"]))
                self.assertEqual(got, ["22", "11"])

    def test_ram(self):
        """$6000-$7FFF is the MMC3's RAM, which $A001 turns off."""
        for mapper, submapper in MAPPERS:
            if mapper == 238:
                continue  # Its guard answers there.
            with self.subTest(mapper=mapper):
                cmds = self.written(mapper, ["w A001 80", "w 6104 5A", "r 6104", "w A001 00", "r 6104"])
                self.assertEqual(self.run_cmds(self.image(mapper, submapper, prg_ram_shift=7), cmds), ["5A", "--"])

    def test_irq(self):
        rise = ["pa 0000", "clk 20", "pa 1000"]
        for mapper, submapper in MAPPERS:
            for latch, wanted in ((2, "1"), (3, "0")):
                with self.subTest(mapper=mapper, latch=latch):
                    cmds = ["w C000 %02X" % latch, "w C001 00", "w E001 00"] + rise * 3 + ["irq"]
                    self.assertEqual(self.run_cmds(self.image(mapper, submapper), self.written(mapper, cmds)), [wanted])

    def test_325_second_line(self):
        """From $C000 on, A2 does what A3 does."""
        rise = ["pa 0000", "clk 20", "pa 1000"]
        got = self.run_cmds(self.image(325), ["w C000 02", "w C004 00", "w E004 00"] + rise * 3 + ["irq", "w E002 00", "irq"])
        self.assertEqual(got, ["1", "0"])

    def test_12_counter(self):
        """An MMC3A asks for no interrupt when a counter of 0 stays 0."""
        rise = ["pa 0000", "clk 20", "pa 1000"]
        for mapper, wanted in ((12, "0"), (195, "1")):
            with self.subTest(mapper=mapper):
                cmds = ["w C000 00", "w C001 00", "w E001 00"] + rise + ["irq", "w E000 00", "w E001 00"] + rise + ["irq"]
                self.assertEqual(self.run_cmds(self.image(mapper), cmds), ["1", wanted])

    def test_369_mapper_40(self):
        """The counter's thirteenth bit is the interrupt, and there is ROM at $6000."""
        got = self.run_cmds(self.image(369, prg_ram_shift=7), [
            "w 6100 5A;r 6100;w 4100 13;r 6100;clk 5000;irq;w A000 00;clk 4095;irq;clk 1;irq;clk 4095;irq;clk 1;irq",
            "clk 4096;irq;w 8000 00;irq;clk 5000;irq;w 4100 37;r 6100"])
        self.assertEqual(got, "5A 0E 0 0 1 1 0 1 0 0 5A".split())
        # $C000 is none of its registers.
        self.assertEqual(self.run_cmds(self.image(369), ["w 4100 13;w C000 05;r C100;clk 5000;irq"]), ["08", "0"])

    def test_reset(self):
        """A reset gives 215 its last outer bank again. Nothing else changes."""
        for mapper, submapper, first, writes, _, _ in ROWS:
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                image = self.image(mapper, submapper)
                kept = commands(writes) + (["w 5001 0F"] if mapper == 215 else [])
                wanted = self.seen(image, first + kept)
                self.assertEqual(self.seen(image, first + commands(writes) + ["rst 0"]), wanted)

    def test_state_round_trip(self):
        for mapper, submapper in MAPPERS:
            with self.subTest(mapper=mapper, submapper=submapper):
                path = self.rom(board_image(mapper, submapper, 64, 256))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
