"""Tests for the register-file boards (`crates/cart/src/board/paged.rt` and its neighbours).

Each row gives register writes and what they must select, read off the register diagrams of
the pages listed in `paged.rt`. They pin the wiki's text, not a console.
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import nes2, run_cartcheck
from harness import STATECHECK

PRG_PAGES = 64  # of 8 KiB
CHR_PAGES = 256  # of 1 KiB
LAST, SECOND = PRG_PAGES - 1, PRG_PAGES - 2
H, V, LOW, HIGH = (0, 0, 1, 1), (0, 1, 0, 1), (0, 0, 0, 0), (1, 1, 1, 1)


def prg_rom(pages=PRG_PAGES):
    """8 KiB pages whose byte $0100 is the page's number, each with an idle loop at $0200."""
    out = bytearray()
    for page in range(pages):
        data = bytearray([0xFF]) * 8192
        data[0x0100] = page
        data[0x0200:0x0203] = b"\x4C\x00\xE2"
        data[0x1FFC:0x1FFE] = b"\x00\xE2"
        out += data
    return bytes(out)


def chr_rom(pages=CHR_PAGES):
    return b"".join(bytes([page & 0xFF]) * 1024 for page in range(pages))


def pages(first, count=8):
    return list(range(first, first + count))


def bank32(n):
    return pages(n * 4, 4)


def nibbles(low_address, value):
    return "w %04X %02X;w %04X %02X" % (low_address, value & 15, low_address + 1, value >> 4)


# The windows of a Namco 108: two of 2 KiB and four of 1 KiB, then two of PRG.
N108 = "w 8000 00;w 8001 05;w 8000 01;w 9FFF 0A;w 8000 02;w 8001 10;w 8000 03;w 8001 11;" \
       "w 8000 04;w 8001 12;w 8000 05;w 8001 13;w 8000 06;w 8001 03;w 8000 07;w 8001 14"
CHR_REGS = ";".join("w B%03X %02X" % (n, 0x20 + 3 * n) for n in range(8))
CHR_17X = ";".join("w %04X %02X" % (0x8000 + 0x800 * n, 0x20 + 3 * n) for n in range(8))
CHR_SS = ";".join(nibbles(a, 0x20 + 3 * n) for n, a in enumerate(
    (0xA000, 0xA002, 0xB000, 0xB002, 0xC000, 0xC002, 0xD000, 0xD002)))
EIGHT = [0x20 + 3 * n for n in range(8)]


def sachen(*values):
    """Writes of (register, value) pairs through the index and data ports."""
    return ";".join("w 4100 %02X;w 4101 %02X" % pair for pair in values)


def sachen_2k(*regs):
    return sachen((0, 1), (1, 2), (2, 3), (3, 4), *regs)


# The chip of the TXC and JV001 boards: input, then accumulator, then output.
def chip(value):
    return "w 4102 %02X;w 4100 00;w 8000 00" % value


# Taito's X1 chips: two banks of 2 KiB, whose bit 0 is ignored, then four of 1 KiB.
X1 = "w 7EF0 05;w 7EF1 0A;w 7EF2 21;w 7EF3 22;w 7EF4 23;w 7EF5 24"
X1_CHR = [4, 5, 10, 11, 0x21, 0x22, 0x23, 0x24]


# (mapper, submapper, writes, PRG pages, CHR pages, nametables). `None`: the header's, or unchecked.
ROWS = [
    (206, 0, N108, [3, 0x14, SECOND, LAST], [4, 5, 10, 11, 16, 17, 18, 19], None),
    # Writes at $A000 and above reach nothing.
    (206, 0, "w A000 06;w A001 05;w E001 07", [0, 0, SECOND, LAST], None, None),
    (206, 1, N108, [0, 1, 2, 3], [4, 5, 10, 11, 16, 17, 18, 19], None),
    (88, 0, N108, [3, 0x14, SECOND, LAST], [4, 5, 10, 11, 80, 81, 82, 83], None),
    (154, 0, N108, None, [4, 5, 10, 11, 80, 81, 82, 83], LOW),
    (154, 0, "w C000 40", None, None, HIGH),
    (95, 0, "w 8000 00;w 8001 22;w 8000 01;w 8001 04", None, [34, 35, 4, 5, 0, 0, 0, 0], (1, 1, 0, 0)),
    (95, 0, "w 8000 01;w 8001 20", None, None, (0, 0, 1, 1)),
    (76, 0, N108, [3, 0x14, SECOND, LAST], [32, 33, 34, 35, 36, 37, 38, 39], None),
    (210, 1, CHR_17X + ";w E000 43;w E800 04;w F7FF 05", [3, 4, 5, LAST], EIGHT, None),
    (210, 2, CHR_17X + ";w E000 43;w EFFF 04;w F000 05", [3, 4, 5, LAST], EIGHT, V),
    (210, 2, "w E000 00", None, None, LOW),
    (210, 2, "w E000 80", None, None, HIGH),
    (210, 2, "w E7FF C0", None, None, H),
    (18, 0, CHR_SS + ";" + ";".join((nibbles(0x8000, 0x13), nibbles(0x8002, 0x24), nibbles(0x9000, 0x35))),
     [0x13, 0x24, 0x35, LAST], EIGHT, H),
    (18, 0, "w F002 01", None, None, V),
    (18, 0, "w FFFE 02", None, None, LOW),
    (18, 0, "w F002 03", None, None, HIGH),
    (150, 0, sachen((4, 1), (5, 2), (6, 2)), bank32(2), pages(48), (0, 0, 0, 1)),
    (150, 0, sachen((7, 2)), None, None, H),
    (150, 0, sachen((7, 4)), None, None, V),
    (150, 0, sachen((7, 6)), None, None, HIGH),
    (243, 0, sachen((2, 1), (4, 0), (5, 3), (6, 1)), bank32(3), pages(40), (0, 0, 0, 1)),
    (243, 0, sachen((2, 0), (4, 1), (6, 3)), None, pages(112), None),
    (138, 0, sachen_2k((4, 1), (5, 5)), bank32(5), [18, 19, 20, 21, 22, 23, 24, 25], V),
    (138, 0, sachen_2k((7, 1)), None, [2, 3] * 4, V),
    (138, 0, sachen_2k((7, 3)), None, [2, 3] * 4, V),
    (138, 0, sachen((7, 2)), None, None, H),
    (138, 0, sachen((7, 4)), None, None, (0, 1, 1, 1)),
    (138, 0, sachen((7, 6)), None, None, LOW),
    (141, 0, sachen_2k(), None, [4, 5, 10, 11, 12, 13, 18, 19], None),
    (139, 0, sachen_2k(), None, [8, 9, 18, 19, 28, 29, 38, 39], None),
    (137, 0, sachen((0, 1), (1, 2), (2, 3), (3, 4), (4, 7), (6, 1), (5, 2)), bank32(2),
     [1, 18, 19, 28, 28, 29, 30, 31], H),
    (137, 0, sachen((7, 2)), None, None, V),
    (36, 0, "w 4102 20;w 4100 00;w 8000 00;w 4200 05", bank32(2), pages(40), None),
    (36, 0, "w 4102 20;w 4100 00", bank32(0), None, None),
    (132, 0, chip(6), bank32(1), pages(16), None),
    (173, 0, chip(1), None, pages(24), None),
    (173, 0, chip(1) + ";w 4101 01", None, pages(8), None),
    (136, 0, chip(0x15), bank32(1), pages(40), None),
    (147, 0, chip(0x94), bank32(3), pages(16), None),
    (172, 0, chip(0x20), None, pages(8), H),
    (172, 0, "w 4101 20;w 4102 10;w 4100 00;w 8000 00", None, pages(8), V),
    (32, 0, CHR_REGS + ";w 8000 03;w A000 04;w 9000 01", [3, 4, SECOND, LAST], EIGHT, H),
    (32, 0, "w 8FFF 03;w AFFF 04;w 9FFF 02", [SECOND, 4, 3, LAST], None, V),
    (32, 1, "w 8000 03;w A000 04;w 9000 02", [3, 4, SECOND, LAST], None, HIGH),
    (65, 0, CHR_REGS, [0, 1, SECOND, LAST], EIGHT, V),
    (65, 0, "w 8000 03;w A000 04;w 9000 80;w 9001 80", [SECOND, 4, 3, LAST], None, H),
    (65, 0, "w 9001 40", None, None, LOW),
    (65, 0, "w 9001 C0", None, None, LOW),
    (33, 0, "w 8000 43;w 8001 04;w 8002 05;w 8003 06;w A000 21;w A001 22;w A002 23;w BFFF 24",
     [3, 4, SECOND, LAST], [10, 11, 12, 13, 0x21, 0x22, 0x23, 0x24], H),
    (33, 0, "w 8000 03", None, None, V),
    (48, 0, "w 8000 43;w 8001 04;w 8002 05;w 8003 06;w A000 21;w A001 22;w A002 23;w A003 24",
     [3, 4, SECOND, LAST], [10, 11, 12, 13, 0x21, 0x22, 0x23, 0x24], V),
    (48, 0, "w E000 40", None, None, H),
    (75, 0, "w 8000 03;w A000 04;w CFFF 05;w 9000 03;w E000 02;w F000 05", [3, 4, 5, LAST],
     pages(72, 4) + pages(20, 4), H),
    (75, 0, "w 9000 04;w F000 01", None, pages(0, 4) + pages(68, 4), V),
    (73, 0, "w F000 05", [10, 11, SECOND, LAST], None, None),
    (67, 0, "w 8800 05;w 9FFF 06;w A800 07;w B800 08;w F800 03;w E800 01", [6, 7, SECOND, LAST],
     [10, 11, 12, 13, 14, 15, 16, 17], H),
    (67, 0, "w E800 00", None, None, V),
    (67, 0, "w E800 02", None, None, LOW),
    (67, 0, "w E800 03", None, None, HIGH),
    # NTDEC 112: 0 and 1 PRG, 2 and 3 CHR of 2 KiB, 4 to 7 of 1 KiB.
    (112, 0, ";".join("w 8000 %02X;w A000 %02X" % pair for pair in (
        (0, 3), (1, 4), (2, 5), (3, 0x0A), (4, 0x21), (5, 0x22), (6, 0x23), (7, 0x24))) + ";w E000 01",
     [3, 4, SECOND, LAST], [4, 5, 10, 11, 0x21, 0x22, 0x23, 0x24], H),
    (112, 0, "w E000 00;w 8001 01;w A001 07", [0, 0, SECOND, LAST], None, V),
    (156, 0, ";".join("w C0%02X %02X" % (a, v) for a, v in zip((0, 1, 2, 3, 8, 9, 10, 11), EIGHT))
     + ";w C010 05;w C014 01", [10, 11, SECOND, LAST], EIGHT, H),
    (156, 0, "w C014 00", None, None, V),
    # Its nametable register has not been written: one screen.
    (156, 0, "w C010 01;w C011 02;w C015 01", [2, 3, SECOND, LAST], None, LOW),
    (190, 0, "w 8000 05;w A000 07;w A001 08;w A002 09;w BFFF 0A", [10, 11, 0, 1], pages(14), None),
    (190, 0, "w C000 05", [26, 27, 0, 1], None, None),
    (193, 0, "w 6000 17;w 6001 21;w 6002 32;w 7FFB 05", [5, LAST - 2, SECOND, LAST],
     [0x14, 0x15, 0x16, 0x17, 0x20, 0x21, 0x32, 0x33], None),
    (193, 0, "w 6004 00", None, None, V),
    (193, 0, "w 6004 01", None, None, H),
    (246, 0, "w 6000 03;w 6001 04;w 6002 05;w 6004 07;w 6005 08;w 6006 09;w 6007 0A",
     [3, 4, 5, LAST], pages(14), None),
    (246, 0, "w 6003 02;w 6008 03", [0, 0, 0, 2], None, None),
    # 365: A2 is no part of a PRG register's address, and the last bank is always odd.
    (365, 0, "w 8000 03;w 9FFD 04;w 8002 05;w 8003 06;" + ";".join("w A%03X %02X" % (n, 0x20 + 3 * n) for n in range(8)),
     [3, 4, 5, 7], EIGHT, None),
    (365, 0, "w C000 01;w C001 01;w E000 01;w E001 01", [0, 0, 0, LAST], [0] * 8, None),
    (80, 0, X1 + ";w 7EFA 03;w 7EFC 04;w 7EFE 05;w 7EF6 01", [3, 4, 5, LAST], X1_CHR, V),
    # A7 is ignored, and each PRG register answers at the next address too.
    (80, 0, "w 7E7B 03;w 7E7D 04;w 7E7F 05;w 7E76 00;w 7EF7 01", [3, 4, 5, LAST], None, H),
    (207, 0, "w 7EF0 85;w 7EF1 0A;w 7EF2 A1", None, [4, 5, 10, 11, 0x21, 0, 0, 0], (1, 1, 0, 0)),
    (207, 0, "w 7EF1 80;w 7EF6 01", None, None, (0, 0, 1, 1)),
    (82, 0, X1 + ";w 7EFA 0C;w 7EFB 10;w 7EFC 14;w 7EF6 01", [3, 4, 5, LAST], X1_CHR, V),
    (82, 0, X1 + ";w 7EF6 02", None, X1_CHR[4:] + X1_CHR[:4], H),
    # The same chip read with the ROM's real wiring: bit 5 is PRG A13, bit 0 A18.
    (552, 0, X1 + ";w 7EFA 30;w 7EFB 08;w 7EFC 28;w 7EF6 01", [3, 4, 5, LAST], X1_CHR, V),
]


class PagedBoardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.prg, self.chr = prg_rom(), chr_rom()

    def rom(self, image):
        path = os.path.join(self.dir.name, "paged.nes")
        with open(path, "wb") as out:
            out.write(image)
        return path

    def image(self, mapper, submapper=0, **more):
        more.setdefault("chr_data", self.chr)
        return nes2(self.prg, mapper=mapper, submapper=submapper, **more)

    def run_cmds(self, image, commands):
        done = run_cartcheck(self.rom(image), "\n".join(commands) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").split()

    def nametables(self, image, before):
        """The page of the console's RAM, 0 or 1, that each of the four nametables shows."""
        got = self.run_cmds(image, before + [
            cmd for n in range(4) for cmd in ("pw %04X %02X" % (0x2000 + 0x400 * n, n + 1), "ci 000", "ci 400")])
        pairs = [(got[2 * n], got[2 * n + 1]) for n in range(4)]
        out = []
        for n, (low, high) in enumerate(pairs):
            mark = "%02X" % (n + 1)
            self.assertEqual((low == mark) + (high == mark), 1)
            out.append(1 if high == mark else 0)
        return tuple(out)

    def test_prg_and_chr_pages(self):
        reads = ["r 8100", "r A100", "r C100", "r E100"] + ["pr %04X" % (n * 0x400 + 5) for n in range(8)]
        for mapper, submapper, writes, prg, chars, _ in ROWS:
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                got = [int(v, 16) for v in self.run_cmds(self.image(mapper, submapper), writes.split(";") + reads)]
                if prg is not None:
                    self.assertEqual(got[:4], prg)
                if chars is not None:
                    self.assertEqual(got[4:], chars)

    def test_namco_108_has_four_prg_bank_bits(self):
        # "only bits 3-0 exist for the two 8 KiB PRG banks", on the 128 KiB the chip can
        # address. The rows above give it 512 KiB, which gets the MMC3's six bits.
        # https://www.nesdev.org/wiki/INES_Mapper_206
        for mapper in (206, 88, 95, 76, 154):
            with self.subTest(mapper=mapper):
                image = nes2(prg_rom(16), mapper=mapper, chr_data=self.chr)
                writes = "w 8000 06;w 8001 33;w 8000 07;w 8001 14".split(";")
                got = [int(v, 16) for v in self.run_cmds(image, writes + ["r 8100", "r A100", "r C100", "r E100"])]
                self.assertEqual(got, [3, 4, 14, 15])

    def test_nametables(self):
        for mapper, submapper, writes, _, _, wanted in ROWS:
            for header, name in ((0, H), (1, V)):
                with self.subTest(mapper=mapper, submapper=submapper, writes=writes, header=header):
                    image = self.image(mapper, submapper, mirroring=header)
                    if wanted is not None:
                        self.assertEqual(self.nametables(image, writes.split(";")), wanted)
                    elif mapper in (206, 88, 76, 36, 132, 173, 136, 147, 73, 190, 246, 365) or (mapper, submapper) == (210, 1):
                        self.assertEqual(self.nametables(image, writes.split(";")), name)

    def test_four_screen_header(self):
        # DRROM, the only board of the family with its own nametable RAM.
        image = self.image(206, four_screen=True)
        got = self.run_cmds(image, ["pw 2000 01", "pw 2400 02", "pw 2800 03", "pw 2C00 04",
                                    "pr 2000", "pr 2400", "pr 2800", "pr 2C00"])
        self.assertEqual(got, ["01", "02", "03", "04"])

    def test_second_numbers(self):
        """Numbers that the wiki gives to a board that has another. Each must answer as its twin."""
        registers = [0x5010, 0x5011, 0x5012, 0x5013, 0x6000] + [
            base + n for base in range(0x8000, 0x10000, 0x1000) for n in (0, 1, 2, 3)]
        wide = [0x5000, 0x5001, 0x5002, 0x5003, 0x6000, 0x6000, 0x6001, 0x7000] + [
            base + n for base in range(0x8000, 0x10000, 0x800) for n in (0, 1, 2, 3, 6)]
        # The Sachen chips have two registers; 265's address bit 13 would lock it.
        own = {109: [0x4100, 0x4101, 0x4101], 135: [0x4100, 0x4101, 0x4101],
               128: [0x8000 | n * 0x53 & 0x3FF for n in range(28)]}
        reads = ["r %04X" % a for a in (0x5100, 0x6100, 0x7100, 0x8100, 0xA100, 0xC100, 0xE100)] + [
            "pr %04X" % (n * 0x400 + 5) for n in range(12)] + ["irq"]
        for number, twin, submapper in ((27, 23, 1), (151, 75, 0), (161, 1, 0), (179, 176, 0), (223, 199, 0),
                                        (109, 137, 0), (128, 265, 0), (130, 331, 0), (131, 205, 0), (135, 141, 0),
                                        (160, 90, 0), (224, 268, 1), (251, 45, 0), (431, 396, 0)):
            commands = []
            # Bit 7 would only reset an MMC1.
            places = own.get(number, wide if number in (130, 131, 160, 224, 251, 431) else registers)
            for n in range(400):
                commands += ["clk 2", "w %04X %02X" % (places[n * 29 % len(places)], n * 37 + n // 7 * 11 & 0x7F)] + reads
            with self.subTest(mapper=number):
                got = [self.run_cmds(self.image(mapper, sub, prg_ram_shift=8), commands)
                       for mapper, sub in ((number, 0), (twin, submapper))]
                self.assertEqual(got[0], got[1])
                self.assertGreater(len({tuple(got[0][i:i + 20]) for i in range(0, len(got[0]), 20)}), 20)

    def test_four_screen_vrc1(self):
        image = self.image(151, four_screen=True)
        got = self.run_cmds(image, ["w 9000 01", "pw 2000 01", "pw 2400 02", "pw 2800 03", "pw 2C00 04",
                                    "pr 2000", "pr 2400", "pr 2800", "pr 2C00"])
        self.assertEqual(got, ["01", "02", "03", "04"])

    def test_210_without_a_submapper(self):
        # The page's rule: a battery means a Namco 175, whose nametables are hardwired.
        from harness import ines
        for flags, wanted in ((0x02 | 0x01, V), (0x01, H)):
            image = ines(self.prg, chr_data=self.chr, mapper=210, flags6=flags)
            self.assertEqual(self.nametables(image, ["w E000 C0"]), wanted)

    def test_chr_ram_of_141_is_not_banked(self):
        image = self.image(141, chr_data=b"", chr_ram_shift=7)
        writes = sachen((0, 3), (1, 5), (4, 7)).split(";")
        got = self.run_cmds(image, writes + ["pw %04X %02X" % (n * 0x400, n + 1) for n in range(8)]
                            + ["w 4100 00", "w 4101 00"] + ["pr %04X" % (n * 0x400) for n in range(8)])
        self.assertEqual(got, ["%02X" % (n + 1) for n in range(8)])

    def test_ports(self):
        """Reads at $4100, whose undriven bits are the high byte of the address, $41."""
        both = "w 4103 FF;w 4100 00;w 4103 00"  # count once
        for mapper, writes, addr, wanted in (
            (150, sachen((6, 5)), "4101", 0x40 | 5),
            (243, sachen((3, 7), (2, 4)), "4101", 0x40 | 4),
            (132, "w 4102 0D;w 4100 00", "4100", 0x40 | 0x0D),
            (132, "w 4102 07;w 4100 00;" + both, "4100", 0x40),
            # Inverting: S is flipped at once, the three bits when next copied.
            (132, "w 4102 0D;w 4100 00;w 4101 01", "4100", 0x40 | 5),
            (132, "w 4102 05;w 4101 01;w 4100 00", "4100", 0x40 | 8 | 2),
            (173, "w 4102 0D;w 4100 00", "4100", 0x40 | 0x0D),
            (36, "w 4102 20;w 4100 00", "4100", 0x41 & 0xCF | 0x20),
            (136, "w 4102 2F;w 4100 00", "4100", 0x40 | 0x2F),
            (136, "w 4102 2F;w 4100 00;" + both, "4100", 0x40 | 0x20),
            (136, "w 4102 25;w 4101 01;w 4100 00", "4100", 0x40 | 0x1A),
            (147, "w 4102 5C;w 4100 00", "4100", 0x5C | 1),
            (172, "w 4102 21;w 4100 00", "4100", 0x40 | 0x21),
            (172, "w 4102 20;w 4100 00;w 4103 20;w 4100 00;w 4103 00", "4100", 0x40 | 0x10),
        ):
            with self.subTest(mapper=mapper, writes=writes):
                got = self.run_cmds(self.image(mapper), writes.split(";") + ["r " + addr])
                self.assertEqual(got, ["%02X" % wanted])

    def test_prg_ram(self):
        for mapper, submapper, enable, protect in (
            (206, 0, None, None), (32, 0, None, None), (65, 0, None, None), (33, 0, None, None),
            (73, 0, None, None), (210, 1, "w C000 01", "w C000 00"), (18, 0, "w 9002 03", "w 9002 00"),
        ):
            with self.subTest(mapper=mapper):
                image = self.image(mapper, submapper, prg_ram_shift=7)
                commands = ([enable] if enable else []) + ["w 6123 42", "r 6123"]
                self.assertEqual(self.run_cmds(image, commands), ["42"])
                if protect:
                    got = self.run_cmds(image, commands + [protect, "r 6123", "w 6123 55", enable, "r 6123"])
                    self.assertEqual(got, ["42", "--", "42"])
        # SS 88006: readable but not writable.
        got = self.run_cmds(self.image(18, prg_ram_shift=7), ["w 9002 03", "w 6000 42", "w 9002 01", "w 6000 55", "r 6000"])
        self.assertEqual(got, ["42"])
        self.assertEqual(self.run_cmds(self.image(210, 2, prg_ram_shift=7), ["w C000 01", "w 6000 42", "r 6000"]), ["--"])

    def irqs(self, mapper, steps):
        """Runs `steps`; the `irq` answers come back as a string of 0 and 1."""
        out = self.run_cmds(self.image(mapper), steps.split(";"))
        return "".join(v for v in out if len(v) == 1)

    def test_irq_ss88006(self):
        load = "w E000 %X;w E001 %X;w E002 %X;w E003 %X;w F000 00;"
        # Sixteen bits: the interrupt is the borrow past 0, so N + 1 cycles from N.
        self.assertEqual(self.irqs(18, load % (3, 1, 0, 0) + "w F001 01;clk 19;irq;clk 1;irq;w F001 01;irq"), "010")
        # Four, eight and twelve bits: the bits above neither take part nor change.
        self.assertEqual(self.irqs(18, load % (2, 3, 2, 1) + "w F001 09;clk 2;irq;clk 1;irq"), "01")
        self.assertEqual(self.irqs(18, load % (2, 0, 2, 1) + "w F001 05;clk 2;irq;clk 1;irq"), "01")
        self.assertEqual(self.irqs(18, load % (2, 0, 0, 1) + "w F001 03;clk 2;irq;clk 1;irq"), "01")
        self.assertEqual(self.irqs(18, load % (2, 3, 0, 0) + "w F001 09;clk 3;w F001 01;clk 63;irq;clk 1;irq"), "01")
        # Not enabled.
        self.assertEqual(self.irqs(18, load % (2, 0, 0, 0) + "clk 100;irq"), "0")

    def test_irq_h3001(self):
        load = "w 9005 01;w 9006 02;w 9004 00;w 9003 80;"
        self.assertEqual(self.irqs(65, load + "clk 257;irq;clk 1;irq;w 9003 80;irq;clk 1000;irq"), "0100")
        self.assertEqual(self.irqs(65, load + "clk 258;irq;w 9004 00;irq;clk 258;irq"), "101")
        self.assertEqual(self.irqs(65, "w 9006 02;w 9004 00;clk 9;irq"), "0")

    def test_irq_vrc3(self):
        load = "w 8000 0D;w 9000 0F;w A000 0F;w B000 0F;"
        self.assertEqual(self.irqs(73, load + "w C000 02;clk 2;irq;clk 1;irq;w D000 00;irq;clk 9;irq"), "0100")
        # With A set, an acknowledgement enables it again, from the reloaded count.
        self.assertEqual(self.irqs(73, load + "w C000 03;clk 3;irq;w D000 00;irq;clk 2;irq;clk 1;irq"), "1001")
        # Eight bits: the high byte is no part of it.
        low = "w 8000 0E;w 9000 0F;w A000 00;w B000 00;w C000 06;"
        self.assertEqual(self.irqs(73, low + "clk 1;irq;clk 1;irq"), "01")

    def test_irq_sunsoft3(self):
        load = "w D800 00;w C800 01;w C800 02;w D800 10;"
        self.assertEqual(self.irqs(67, load + "clk 258;irq;clk 1;irq;clk 9;w D800 00;irq;w 8000 00;irq"), "0110")
        # It pauses itself at the wrap, so nothing follows an acknowledgement.
        self.assertEqual(self.irqs(67, load + "clk 259;w 8000 00;clk 70000;irq"), "0")
        # A write to $D800 makes the next $C800 write the high byte again.
        self.assertEqual(self.irqs(67, "w C800 01;w D800 00;w C800 00;w C800 02;w D800 10;clk 3;irq"), "1")

    def test_irq_tc0690(self):
        # From the probe of the chip in https://forums.nesdev.org/viewtopic.php?t=18277.
        line = "pr 1000;pr 2000;pr 0000;"
        # Counts up from the latch; the wrap past $FF requests.
        load = "w C000 FD;w C001 00;w C002 00;"
        self.assertEqual(self.irqs(48, load + line * 2 + "irq;pr 1000;irq;pr 0000;irq"), "001")
        # $C003 masks the request, $C002 shows it again, and only $C001 drops it.
        tripped = load + line * 3
        self.assertEqual(self.irqs(48, tripped + "w C003 00;irq;w C002 00;irq;w C000 00;irq;w C001 00;irq"), "0110")
        # It counts and requests while masked.
        self.assertEqual(self.irqs(48, "w C000 FD;w C001 00;" + line * 3 + "irq;w C002 00;irq"), "01")
        # After the wrap it goes on from 0, not from the latch.
        self.assertEqual(self.irqs(48, tripped + "w C001 00;" + line * 3 + "irq"), "1")
        self.assertEqual(self.irqs(48, load + line * 4 + "w C000 00;w C001 00;" + line * 255 + "irq;" + line + "irq"), "01")
        # An address put on the bus without a read does not clock it; nor does time matter.
        self.assertEqual(self.irqs(48, load + "pa 1000;pa 0000;" * 9 + "clk 99;irq"), "0")

    def test_chr_past_256_banks(self):
        # Page N of 512 or 1,024 is marked with N modulo 251, so N and N + 256 differ.
        chars = b"".join(bytes([page % 251]) * 1024 for page in range(1024))
        reads = ["pr %04X" % (n * 0x400) for n in range(8)]
        image = self.image(156, chr_data=chars)
        writes = ["w C004 01", "w C007 02", "w C00C 03", "w C000 10", "w C003 11", "w C008 12", "w C00F FF"]
        banks = [0x110, 0, 0, 0x211, 0x312, 0, 0, 0x300]
        self.assertEqual(self.run_cmds(image, writes + reads), ["%02X" % (n % 251) for n in banks])
        image = self.image(112, chr_data=chars[:512 * 1024])
        writes = ["w C000 A6"]  # bits 7, 5, 2 and 1: the last two belong to no 1 KiB bank
        for n in range(2, 8):
            writes += ["w 8000 %02X" % n, "w A000 %02X" % (2 * n)]
        banks = [4, 5, 6, 7, 8, 0x100 + 10, 12, 0x100 + 14]
        self.assertEqual(self.run_cmds(image, writes + reads), ["%02X" % (n % 251) for n in banks])

    def test_193_before_its_nametable_register_is_written(self):
        for header, name in ((0, H), (1, V)):
            self.assertEqual(self.nametables(self.image(193, mirroring=header), ["w 6000 00"]), name)

    def test_246_vectors(self):
        # Bank $02 is at $E000, but A17 is forced high at the ends of the last two groups.
        prg = bytearray(self.prg)
        for page in range(PRG_PAGES):
            prg[page * 8192 + 0x1FE0:page * 8192 + 0x2000] = bytes([page]) * 32
        image = nes2(bytes(prg), mapper=246, chr_data=self.chr)
        got = self.run_cmds(image, ["w 6003 02"] + ["r %04X" % a for a in range(0xFFE0, 0x10000)])
        wanted = ["12" if a & 4 else "02" for a in range(0xFFE0, 0x10000)]
        self.assertEqual(got, wanted)

    def test_ram_inside_the_chip(self):
        image = self.image(246, prg_ram_shift=5)
        self.assertEqual(self.run_cmds(image, ["w 6800 41", "w 6FFF 42", "w 7000 43", "r 6800", "r 6FFF", "r 6700", "r 7000"]),
                         ["41", "42", "--", "--"])
        self.assertEqual(self.run_cmds(self.image(193, prg_ram_shift=7), ["w 6100 41", "r 6100"]), ["--"])
        for mapper in (80, 207):
            image = self.image(mapper, prg_ram_shift=1)  # 128 bytes, seen twice
            got = self.run_cmds(image, ["w 7F05 41", "r 7F05", "w 7EF8 A3", "r 7F05", "w 7F05 42", "r 7F85", "r 7E05",
                                        "w 7EF9 A2", "r 7F05", "w 7F05 43", "w 7EF9 A3", "r 7F05"])
            self.assertEqual(got, ["--", "00", "42", "--", "--", "42"])
        for mapper in (82, 552):
            image = self.image(mapper, prg_ram_shift=7)
            # Three keys for three pieces. What does not answer reads as 0: the chip pulls the bus down.
            got = self.run_cmds(image, ["w 7EF7 CA", "w 6000 41", "w 6800 42", "r 6000", "r 6800",
                                        "w 7EF8 69", "r 6800", "w 6FFF 42", "r 6FFF", "w 7EF9 84", "w 7000 43", "w 7400 44",
                                        "r 7000", "r 7400", "w 7EF7 00", "r 6000", "r 6FFF", "r 5000", "r 7EF0"])
            self.assertEqual(got, ["41", "00", "00", "42", "43", "00", "00", "42", "00", "00"])

    def test_irq_x1_017(self):
        # https://forums.nesdev.org/viewtopic.php?p=246602#p246602 gives each of these.
        for mapper in (82, 552):
            # From the disabled state the counter starts at (latch + 2) * 16; the line follows bit 1.
            load = "w 7EFD 02;w 7EFE 00;w 7EFF 00;clk 1;w 7EFE 03;"
            self.assertEqual(self.irqs(mapper, load + "clk 63;irq;clk 1;irq"), "01")
            masked = load.replace("7EFE 03", "7EFE 01") + "clk 64;irq;w 7EFE 02;irq;w 7EFE 00;irq;w 7EFE 02;irq"
            self.assertEqual(self.irqs(mapper, masked), "0101")
            # An acknowledgement drops the request and starts again from (latch + 1) * 16.
            self.assertEqual(self.irqs(mapper, load + "clk 64;w 7EFF 00;irq;clk 47;irq;clk 1;irq"), "001")
            # Latch 0 is 17 cycles, and 1 after an acknowledgement.
            zero = "w 7EFD 00;w 7EFE 00;clk 1;w 7EFE 03;clk 16;irq;clk 1;irq;w 7EFF 00;irq;clk 1;irq"
            self.assertEqual(self.irqs(mapper, zero), "0101")
            # Bit 2 stops it.
            self.assertEqual(self.irqs(mapper, load.replace("7EFE 03", "7EFE 07") + "clk 5000;irq"), "0")

    def test_state_round_trip(self):
        for mapper, submapper in sorted({row[:2] for row in ROWS}):
            with self.subTest(mapper=mapper, submapper=submapper):
                path = self.rom(self.image(mapper, submapper))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
