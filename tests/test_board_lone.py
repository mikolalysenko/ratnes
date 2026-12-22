"""Tests for the boards of one game or one multicart (`crates/cart/src/board/lone.rt`).

Each row gives register writes and what they must select, worked out from the pages of mappers 55,
233, 283, 331, 352, 354, 360, 400, 433, 452, 515, 517, 551 and 553 on the wiki, for 51, 216, 329 and
418 from the boards that people traced, and for 244 from the tables in the game's ROM. They pin those
texts, not a console. Those of 53, 170, 175, 204, 428, 500, 501 and 502 pin less: what other emulators
answered, for boards that no text describes.
"""
import subprocess
import unittest

from cart_helpers import BoardCase, nes2
from harness import STATECHECK, ines
from test_board_mmc1multi import READ_CHR, rom
from test_board_mmc3ext import HORIZONTAL, LOWER, READ_PRG, TABLES, UPPER, VERTICAL, prg_rom

FILL = ["pw 2000 11", "pw 2C00 22"]
# 8 KiB pages of PRG ROM in an image, and the size of CHR RAM as the header gives it.
PRG = {53: 260, 170: 4, 175: 32, 204: 16, 428: 16, 501: 512, 502: 512, 51: 64, 55: 6, 216: 8, 244: 16, 283: 64, 329: 4, 515: 128, 517: 64, 331: 64, 354: 512, 400: 512, 418: 16, 474: 6, 551: 512, 553: 2}
CHR_RAM = {53: 7, 51: 7, 233: 7, 283: 7, 354: 7, 400: 9, 418: 7, 433: 7, 452: 7, 515: 7, 517: 7}
ALL = ((51, 0), (51, 1), (53, 0), (170, 0), (175, 0), (204, 0), (428, 0), (500, 0), (501, 0), (502, 0), (55, 0), (216, 0), (233, 0), (244, 0), (283, 0), (329, 0), (331, 0), (354, 0), (354, 1), (360, 0), (400, 0), (418, 0), (433, 0), (452, 0), (474, 0), (474, 1), (515, 0), (517, 0),
       (551, 0), (553, 0))


def image(mapper, submapper=0, prg=None, **more):
    prg = prg_rom(prg or PRG.get(mapper, 256))
    if mapper in CHR_RAM:
        return nes2(prg, b"", mapper=mapper, submapper=submapper, chr_ram_shift=CHR_RAM[mapper], **more)
    return nes2(prg, rom(256, 4096), mapper=mapper, submapper=submapper, **more)


def two(low, high):
    """Two 16 KiB banks as the 8 KiB pages they hold."""
    return [2 * low, 2 * low + 1, 2 * high, 2 * high + 1]


def latch(page, data):
    """A write to 452's latch."""
    return "w %04X %02X" % (0x8000 | page << 1, data)


# What the game of 244 writes for each bank of PRG (rows of four) and of CHR (rows of eight), one row for
# each of the keys it may use.
DECATHLON_PRG = "00010203 13121110 20222123 33313230"
DECATHLON_CHR = """08090A0B0C0D0E0F 181A191B1C1E1D1F 28292C2D2A2B2E2F 383A3C3E393B3D3F
                   484C4A4E494D4B4F 585C595D5A5E5B5F 6F6E6D6C6B6A6968"""

# (mapper, submapper, writes, 8 KiB pages of PRG seen)
ROWS = [
    # The menu follows 2 MiB of games; a game has the last 16 KiB of its 128 at $C000.
    (53, 0, "", two(128, 129)), (53, 0, "w 6000 10", two(0, 7)), (53, 0, "w 7FFF 13;w 8000 05", two(29, 31)),
    (53, 0, "w 8000 05;w 6000 12", two(21, 23)), (53, 0, "w 6000 DF;w FFFF FF", two(127, 127)),
    (53, 0, "w 6000 03;w 8000 05", two(128, 129)), (53, 0, "w 5FFF 10", two(128, 129)),
    (170, 0, "w 8000 01;w 6502 FF;w 7000 FF", two(0, 1)),
    (175, 0, "", two(0, 0)), (175, 0, "w A000 05", two(0, 0)), (175, 0, "w 8000 05;w A001 05;w B000 05", two(0, 0)),
    (204, 0, "", two(0, 0)), (204, 0, "w 8005 00", two(5, 5)), (204, 0, "w FFF9 06", two(1, 1)), (204, 0, "w 8006 00", two(6, 7)),
    (204, 0, "w 8007 00", two(6, 7)), (204, 0, "w 8005 00;w 7FFF 00", two(5, 5)),
    (428, 0, "", two(0, 0)), (428, 0, "w 6001 60", two(3, 3)), (428, 0, "w 6001 70", two(2, 3)), (428, 0, "w 7FFD EF", two(7, 7)),
    (428, 0, "w 6001 60;w 6000 FF;w 6002 FF;w 6003 FF;w 8001 FF;w 5FFD FF", two(3, 3)),
    # The outer registers are at even and odd addresses below $7000, and the second's bit 7 locks both, but not the latch.
    (500, 0, "", two(0, 7)), (500, 0, "w 8000 05", two(5, 7)), (500, 0, "w FFFF FA", two(2, 7)), (500, 0, "w 8000 05;w 6FFE 01", two(13, 15)),
    (500, 0, "w 8000 05;w 6000 08", two(69, 71)), (500, 0, "w 8000 1F;w 6001 36", two(7, 7)), (500, 0, "w 5FFE 01;w 5FFF 80;w 7000 02;w 7FFF 80;w 6000 03", two(24, 31)),
    (500, 0, "w 8000 05;w 6000 01;w 6FFF 80;w 6000 02;w 6001 00;w 6000 02;w 8000 03", two(11, 15)),
    # The game's bank is added to the outer one: its third bit is the outer register's first.
    (501, 0, "", two(0, 1)), (501, 0, "w 8000 15", two(10, 11)), (501, 0, "w 8000 05;w 6000 01", two(18, 19)),
    (501, 0, "w 8000 05;w 6000 0F;w 6001 36", two(130, 131)), (501, 0, "w 6001 80;w 6000 01;w 8000 03", two(6, 7)),
    (502, 0, "", two(0, 7)), (502, 0, "w 8000 1F", two(7, 7)), (502, 0, "w 8000 1F;w 6001 10", two(15, 15)), (502, 0, "w 8000 1F;w 6001 28", two(31, 31)),
    (502, 0, "w 8000 1F;w 6001 30", two(31, 63)), (502, 0, "w 8000 1F;w 6001 30;w 6000 07", two(87, 119)), (502, 0, "w 8000 FF;w 6001 70;w 6000 0F", two(183, 183)),
    (502, 0, "w 8000 05;w 6001 02", two(2, 3)), (502, 0, "w 8000 0E;w 6001 04", two(4, 5)), (502, 0, "w 8000 1F;w 6001 12", two(14, 15)),
    (502, 0, "w 8000 1F;w 6001 32;w 6000 07", two(118, 119)), (502, 0, "w 8000 1F;w 6001 32;w 6000 03", two(86, 87)),
    (502, 0, "w 8000 05;w 6000 01;w 6001 80;w 6000 02;w 6001 02;w 8000 03", two(11, 15)),
    (55, 0, "w 8000 01", two(0, 1)), (553, 0, "", [0x3A, 0x3A, 0, 1]),
    # A0 has the PRG bank, whatever byte is written.
    (216, 0, "", two(0, 1)), (216, 0, "w 8001 00", two(2, 3)), (216, 0, "w FFFF 00", two(2, 3)), (216, 0, "w 8001 00;w 800E 01", two(0, 1)),
    (216, 0, "w 5001 01;w 7FFF 01", two(0, 1)),
    (244, 0, "", two(0, 1)), (244, 0, "w 8000 02;w 7FFF 03;w 8000 0B", two(4, 5)),
    (329, 0, "w 8000 05;w 5000 05", two(0, 1)),
    # 1 MiB is the cartridge's own ROM, with nothing plugged into it.
    (515, 0, "w 8000 80", two(0, 63)), (515, 0, "w 8000 C5", two(5, 63)), (515, 0, "w 9FF0 BF", two(63, 63)),
    (515, 0, "w 8000 85;w 8001 86;w 8002 86;w 8008 86;w A000 86;w C000 86;w E000 86;w 6000 86", two(5, 63)),
    (517, 0, "", two(0, 31)), (517, 0, "w 8000 05", two(5, 31)), (517, 0, "w FFFF 9E", two(30, 31)), (517, 0, "w 7FFF 05", two(0, 31)),
    (233, 0, "", two(0, 1)), (233, 0, "w 8000 05", two(4, 5)), (233, 0, "w 8000 25", two(5, 5)),
    (233, 0, "w FFFF FF", two(31, 31)), (233, 0, "w 7FFF 05", two(0, 1)),
    (283, 0, "", two(0, 1)), (283, 0, "w 8000 05", two(10, 11)), (283, 0, "w FFFF 0F", two(30, 31)),
    # The pattern table that the PPU reads picks one of two registers.
    (331, 0, "w A000 05", two(5, 7)), (331, 0, "w BFFF 05;w C000 03;w E000 02;pa 1000", two(19, 23)),
    (331, 0, "w A000 05;w C000 03;w FFFF 02;pa 1000;pa 0FFF", two(21, 23)), (331, 0, "w A000 FD;w E000 0B", two(28, 29)),
    (331, 0, "w 8000 05;w 9FFF 05", two(0, 7)),
    (354, 0, "", two(0, 1)), (354, 0, "w F000 05", two(4, 5)), (354, 0, "w F004 05", two(4, 5)), (354, 0, "w F001 0A", two(10, 15)),
    (354, 0, "w F002 8A", [21] * 4), (354, 0, "w F006 0A", [20] * 4), (354, 0, "w F003 8A", two(10, 10)), (354, 0, "w F007 0A", two(10, 10)),
    (354, 0, "w F005 8A", two(14, 15)), (354, 0, "w F010 05", two(68, 69)), (354, 0, "w F012 85", [139] * 4),
    (354, 0, "w EFFF 05", two(0, 1)), (354, 0, "w FFE1 0A", two(10, 15)),
    (354, 1, "w E000 05", two(4, 5)), (354, 1, "w F000 05", two(132, 133)), (354, 1, "w F011 4A", two(202, 207)),
    (354, 1, "w F012 8A", [405] * 4), (354, 1, "w DFFF 05", two(0, 1)),
    (433, 0, "", two(0, 1)), (433, 0, "w 8000 C5", two(4, 5)), (433, 0, "w FFFF E5", two(5, 5)), (433, 0, "w 7FFF 05", two(0, 1)),
    # 352 has no register but the number of its game.
    (352, 0, "w 8000 05;w 6000 05", two(0, 1)), (352, 0, "rst 0", two(2, 3)), (352, 0, "rst 1;rst 0;rst 1", two(6, 7)),
    (360, 0, "w 8000 05;w 6000 05", two(0, 1)),
    # An inner bank for one half, and an outer one for each. APU registers have copies at $7001.
    (400, 0, "", two(0, 7)), (400, 0, "w C000 05", two(5, 7)), (400, 0, "w FFFF 0D", two(5, 7)), (400, 0, "w 7000 1F;w C000 05", two(29, 7)),
    (400, 0, "w 77C0 18", two(24, 7)), (400, 0, "w 7001 18;w 7015 18", two(0, 7)), (400, 0, "w 7FFF F8", two(0, 255)),
    (400, 0, "w 8000 05;w BFFF 05", two(0, 7)),
    (418, 0, "", two(0, 7)), (418, 0, "w 8001 0A", two(5, 7)), (418, 0, "w 8FFF F5", two(2, 7)), (418, 0, "w 8001 04;w 8000 0A;w 9001 0A;w A001 0A;w 7001 0A", two(2, 7)),
    (452, 0, "", two(0, 0)), (452, 0, latch(0x15, 0x00), two(10, 0)), (452, 0, latch(0x15, 0x02), [21] * 4),
    (452, 0, latch(0x14, 0x08), [20, 21, 22, 23]), (452, 0, latch(0x17, 0x08), [22, 23, 22, 23]), (452, 0, latch(0x10, 0x0A), [16, 17, 18, 19]),
    (452, 0, latch(0x10, 0x0C), [16, 17, 18, 23]), (452, 0, latch(0x10, 0x4C), [16, 17, 18, 31]), (452, 0, latch(0x10, 0x48), [16, 17, 18, 19]),
    (452, 0, latch(0xFF, 0x02), [255] * 4), (452, 0, "w DE2B 02", [21] * 4), (452, 0, "w E02A 02;w 7000 02", two(0, 0)),
    (474, 0, "w 8000 01;w 6000 01", two(1, 2)), (474, 1, "w 8000 01;w 6000 01", two(1, 2)),
    (551, 0, "", two(0, 1)), (551, 0, "w 4801 05", two(4, 5)), (551, 0, "w 4800 02;w 4801 05", two(5, 7)),
    (551, 0, "w 4800 04;w 4801 05", two(5, 5)), (551, 0, "w 4800 06;w 4801 05", two(5, 7)), (551, 0, "w 4800 06;w 4801 0C", two(4, 6)),
    (551, 0, "w 4802 1F;w 4801 05", two(252, 253)), (551, 0, "w 4805 05;w 4C01 05;w 5801 05", two(0, 1)),
]


class LoneBoard(BoardCase):
    def prg(self, rom_image, cmds):
        got = [int(v, 16) for v in self.run_cmds(rom_image, cmds + READ_PRG)]
        return [low | high << 8 for low, high in zip(got[::2], got[1::2])]

    def test_prg_pages(self):
        for mapper, submapper, cmds, wanted in ROWS:
            with self.subTest(mapper=mapper, submapper=submapper, writes=cmds):
                if mapper == 553:
                    wanted = [0x3A3A, 0x3A3A] + wanted[2:]
                self.assertEqual(self.prg(image(mapper, submapper), [cmds] if cmds else []), wanted)

    def test_553_has_a_buffer(self):
        self.assertEqual(self.run_cmds(image(553), ["r 8000;r BFFF;r C100;r C101"]), ["3A", "3A", "00", "00"])

    def test_53_rom_at_6000(self):
        got = self.run_cmds(image(53, prg_ram_shift=7), ["r 6100;w 6000 13;r 6100;w 6000 0F;r 6100;w 8000 05;r 6100"])
        self.assertEqual(got, "0F 3F FF FF".split())

    def test_170_guard(self):
        """Two addresses show bit 6 of what two others last took, in bit 7. There is no RAM."""
        got = self.run_cmds(image(170, prg_ram_shift=7), [
            "r 7001;r 7777;w 6502 40;r 7001;r 7777;w 7000 BF;r 7001;w 7000 FF;r 7777",
            "w 6503 00;w 7001 00;w 6000 00;r 7001;r 7000;r 6502;r 6000;r 7776"])
        self.assertEqual(got, "70 77 F0 F7 70 F7 F0 -- -- -- --".split())

    def test_175_turns_at_the_vector(self):
        """The bank written to $A000 waits until the console reads $FFFC, whose byte is the new bank's."""
        rom_image = bytearray(image(175))
        for bank in range(16):
            rom_image[16 + bank * 0x4000 + 0x3FFC:16 + bank * 0x4000 + 0x3FFE] = bytes((0xA0 + bank, 0xB0 + bank))
        look = ["r 8100", "r C100", "r E100"]
        got = self.run_cmds(bytes(rom_image), ["w A000 F5", "r FFFD"] + look + ["r FFFC", "r FFFD"] + look)
        self.assertEqual(got, "B0 00 00 01 A5 B5 0A 0A 0B".split())
        # The other vectors don't; the CHR turns with the PRG; and a reset has the first game again.
        got = self.run_cmds(bytes(rom_image), ["w A000 05", "r FFFA;r FFFE;r BFFC;r 8100"] + READ_CHR + ["r FFFC"] + READ_CHR)
        self.assertEqual([got[3:8], got[8:]], [["00", "00", "00", "01", "00"], ["A5", "0A", "00", "0B", "00"]])
        for lockout in "01":
            got = self.run_cmds(bytes(rom_image), ["w A000 05;r FFFC;r 8100", "rst " + lockout, "r 8100;r FFFC;r 8100"])
            self.assertEqual(got, "A5 0A 00 A0 00".split())

    def test_rom_at_6000(self):
        # 2 KiB behind the 32 KiB for $8000, and RAM of the same size, both twice.
        got = self.run_cmds(image(55, prg_ram_shift=5), [
            "r 6100;r 6900;w 6100 77;r 6100", "w 7123 5A;r 7123;r 7923;r 7023"])
        self.assertEqual(got, "04 04 04 5A 5A 00".split())
        for pages, wanted in ((64, 31), (128, 31), (16, 15), (34, 33), (66, 65)):
            got = self.run_cmds(image(283, prg=pages, prg_ram_shift=7), ["r 6100", "w 6100 77;w 8000 03;r 6100"])
            self.assertEqual(got, ["%02X" % wanted] * 2)
        # 354 has ROM there in one mode, and RAM otherwise.
        got = self.run_cmds(image(354, prg_ram_shift=7), [
            "w 6100 77;r 6100", "w F005 8A;r 6100;w 6100 55;w F015 0A;r 6100", "w F000 00;r 6100"])
        self.assertEqual(got, ["77", "15", "94", "77"])

    def test_474_rom_below_8000(self):
        """48 KiB for $4000-$FFFF, of which the console sees what is above its own registers."""
        prg = bytes((n * 7 + n // 256) & 0xFF for n in range(0xC000))
        for submapper, first in ((0, 0x4020), (1, 0x4800)):
            rom_image = nes2(prg, rom(2, 4096), mapper=474, submapper=submapper, prg_ram_shift=7)
            seen = [first, first + 1, 0x4FFF, 0x5000, 0x5FFF, 0x6000, 0x7FFF, 0x8000, 0xBFFF, 0xC000, 0xFFFF]
            got = self.run_cmds(rom_image, ["w 6000 FF;w 5000 FF"] + ["r %04X" % at for at in [first - 1] + seen])
            self.assertEqual(got, ["--"] + ["%02X" % prg[at - 0x4000] for at in seen])

    def test_244_keys(self):
        for key, row in enumerate(DECATHLON_PRG.split()):
            for bank, value in enumerate(bytes.fromhex(row)):
                with self.subTest(key=key, bank=bank):
                    got = self.prg(image(244), ["w %04X %02X" % (0x8065 + 8 * key + bank, value)])
                    self.assertEqual(got, two(2 * bank, 2 * bank + 1))
        for key, row in enumerate(DECATHLON_CHR.split()):
            for bank, value in enumerate(bytes.fromhex(row)):
                with self.subTest(key=key, chr_bank=bank):
                    got = self.run_cmds(image(244), ["w 8000 01;w %04X %02X" % (0x80A5 + 8 * key + bank, value)] + READ_CHR)
                    self.assertEqual([int(v, 16) for v in got], [2 * bank, 0, 2 * bank + 1, 0])

    def test_216_card_readers(self):
        """Both empty: they answer when the register's bit 3 lets the cards drive their lines."""
        got = self.run_cmds(image(216, prg_ram_shift=7), ["r 5000;r 57FF;r 5800;r 4FFF;r 6000;r 7000", "w 5000 08;r 5000;w 57FF F7;r 5000"])
        self.assertEqual(got, "D1 D7 -- -- -- -- -- D1".split())

    def test_329_keyboard(self):
        """No key: the two halves of its shift register are clear. RAM is above it."""
        got = self.run_cmds(image(329, prg_ram_shift=7), ["r 5000;r 5001;r 5002;r 5FFF;r 4FFF", "w 6001 5A;r 6001;irq"])
        self.assertEqual(got, "50 50 50 50 -- 5A 0".split())

    def test_515_two_cartridges(self):
        """The one plugged into it comes first in the image, and bit 7 picks it when clear."""
        for shift, own in ((256, 64), (384, 128)):
            rom_image = image(515, prg=128 + 2 * own)
            self.assertEqual(self.prg(rom_image, []), two(0, own + 63), shift)
            self.assertEqual(self.prg(rom_image, ["w 8000 25"]), two(0x25, own + 63))
            self.assertEqual(self.prg(rom_image, ["w 8000 A5"]), two(own + 0x25, own + 63))
            self.assertEqual(self.prg(rom_image, ["w 8000 7F"]), two(0x7F % own, own + 63))
        self.assertEqual(self.run_cmds(image(515), ["w 8000 05;r 8100;r BFFF;r C100"]), ["--", "--", "7E"])

    def test_515_converter(self):
        """The game's own sequence: three clocks with the line high, then eight bits, all low in silence."""
        begin = "w C002 00;w C003 00" + ";w C003 FF;w C003 00" * 3
        rom_image = image(515, prg_ram_shift=7)
        self.assertEqual(self.run_cmds(rom_image, ["r 6003", begin + ";r 6003", "w C003 FF;w C003 00;r 7FFF;w C002 80;r 6003"]),
                         ["E0", "60", "7F", "E0"])
        # Not before the third clock, nor without the select line; and only at that address.
        self.assertEqual(self.run_cmds(rom_image, ["w C002 00;w C003 00" + ";w C003 FF;w C003 00" * 2 + ";r 6003;w C003 80;r 6003;r 6000;r 6002"]),
                         ["E0", "60", "--", "--"])
        self.assertEqual(self.run_cmds(rom_image, ["w C003 00" + ";w C003 FF;w C003 00" * 9 + ";r 6003;w C002 00;r 6003"]), ["E0", "E0"])

    def test_517_microphone(self):
        self.assertEqual(self.run_cmds(image(517, prg_ram_shift=7), ["w 6000 5A;r 6000;r 6001"]), ["--", "--"])

    def test_ram(self):
        for mapper in (233, 244, 331, 360, 551, 553):
            got = self.run_cmds(image(mapper, prg_ram_shift=7), ["w 6001 5A;r 6001;w 7FFF A5;r 7FFF;r 7801"])
            self.assertEqual(got, ["5A", "A5", "00"], mapper)

    def test_51(self):
        """Both boards' tables, copied: the 8 KiB pages from $6000 on, as letters of the registers."""
        table = {(0, 0): "1B1111 ABCD00 ABCD01 AB1110 AB1111", (0, 1): "1BCD11 ABCD00 ABCD01 ABCD10 ABCD11",
                 (1, 0): "1B1111 ABCD10 ABCD11 AB1110 AB1111", (1, 1): "1BCD11 ABCD00 ABCD01 ABCD10 ABCD11"}
        read = ["r 6100"] + ["r %s100" % bank for bank in "8ACE"]
        for submapper in (0, 1):
            rom_image = image(51, submapper)
            for (mode, other), row in table.items():
                for bank in range(16):
                    bits = dict(zip("ABCD01", "{:04b}01".format(bank)))
                    wanted = [int("".join(bits[c] for c in cell), 2) for cell in row.split()]
                    if submapper == 1:
                        ways = ["w 7FFF %02X;w BFFF %02X" % (0xED | mode << 4 | other << 1, 0xF0 | bank),
                                # A write from $C000 on has the first register's bit too, and leaves its other one.
                                "w 6000 %02X;w C000 %02X" % (other << 1, mode << 4 | bank)]
                        across = (mode, other) == (1, 1) or bank >= 12
                    else:
                        # The PAL's mirroring is on its own, and the mode beside the bank.
                        ways = ["w 6000 %02X;w 8000 %02X" % (other << 1, mode << 4 | bank),
                                "w 7FFF %02X;w FFFF %02X" % (0x10 | other << 1, 0xE0 | mode << 4 | bank)]
                    for way, cmds in enumerate(ways):
                        with self.subTest(submapper=submapper, writes=cmds):
                            got = self.run_cmds(rom_image, FILL + [cmds] + read + TABLES)
                            self.assertEqual([int(v, 16) for v in got[:5]], wanted)
                            horizontal = across if submapper == 1 else way == 1
                            self.assertEqual(got[5:], (HORIZONTAL if horizontal else VERTICAL).split())

    def test_51_starts_in_its_menu(self):
        for submapper in (0, 1):
            for cmds in ([], ["w 6000 00;w C000 1D", "rst 0"], ["w 6000 00;w C000 1D", "rst 1"]):
                self.assertEqual(self.prg(image(51, submapper), cmds), two(0, 1))
        # The PAL's equation for the mirroring has no reset in it; the other board's register is cleared.
        for submapper, wanted in ((0, HORIZONTAL), (1, VERTICAL)):
            got = self.run_cmds(image(51, submapper), FILL + ["w 6000 12;rst 0"] + TABLES)
            self.assertEqual(got, wanted.split())
        self.assertEqual(self.run_cmds(image(51, prg_ram_shift=7), ["w 6100 02;r 6100"]), ["23"])

    def test_452_ram_in_place_of_rom(self):
        """8 KiB of it, at one place, or two of them when one page of ROM is there four times."""
        rom_image = image(452, prg_ram_shift=7)
        store = latch(0, 0x30) + ";w E123 5A"
        look = ["r 8123;r A123;r C123;r E123"]
        for where in range(4):
            for mode in (0x00, 0x02, 0x08, 0x0A):
                with self.subTest(where=where, mode=mode):
                    shown = {where, where ^ 2} if mode == 0x02 else {where}
                    got = self.run_cmds(rom_image, [store, latch(0, where << 4 | mode)] + look)
                    self.assertEqual(got, ["5A" if slot in shown else "FF" for slot in range(4)])
        # A write to it below $E000 is one to the latch too.
        self.assertEqual(self.run_cmds(rom_image, ["w 8123 40;r 8123;r A123"]), ["40", "FF"])
        self.assertEqual(self.run_cmds(rom_image, ["w 6000 5A;r 6000;r 8000"]), ["--", "00"])

    def test_chr_pages(self):
        for mapper, cmds, wanted in (
            (170, "w 8000 01", (0, 1)), (204, "w 8005 00", (10, 11)), (204, "w 8007 00", (12, 13)),
            # 428's latch has the lines that $6002 gives it.
            (428, "w 6001 05", (10, 11)), (428, "w 6001 02;w 8000 FF", (4, 5)), (428, "w 6001 04;w 6002 40;w 8000 03", (10, 11)),
            (428, "w 6001 04;w 6002 80;w FFFF 03", (12, 13)), (428, "w 6001 07;w 6002 C0;w 8000 00", (8, 9)),
            (428, "w 6001 00;w 6002 3F;w 8000 03", (0, 1)), (428, "w 6001 F8;w 6002 C0;w 8000 FE", (4, 5)),
            (216, "w 800F 00", (14, 15)), (216, "w 8004 0F", (4, 5)), (216, "w 8001 0F", (0, 1)), (329, "w 8000 05", (0, 1)),
            (55, "w 8000 05", (0, 1)), (553, "w 8000 05", (0, 1)), (360, "", (0, 1)),
            (331, "w A000 2F;w C000 F8", (5, 31)), (331, "w A000 2F;w C000 F8;w E000 03", (101, 127)),
            (352, "w 8000 05", (0, 1)), (352, "rst 0", (2, 3)), (352, "rst 0;rst 1", (4, 5)), (551, "w 4803 05", (10, 11)), (551, "w 4803 7F", (254, 255)),
        ):
            with self.subTest(mapper=mapper, writes=cmds):
                got = [int(v, 16) for v in self.run_cmds(image(mapper), ([cmds] if cmds else []) + READ_CHR)]
                self.assertEqual((got[0] | got[1] << 8, got[2] | got[3] << 8), wanted)

    def test_chr_ram(self):
        fill = ["w C000 %02X;pw 0000 %02X;pw 1000 %02X" % (bank << 5, 0x10 + bank, 0x20 + bank) for bank in range(4)]
        for bank in range(4):
            got = self.run_cmds(image(400), fill + ["w C000 %02X;pr 0000;pr 1000" % (0x87 | bank << 5)])
            self.assertEqual(got, ["%02X" % (0x10 + bank), "%02X" % (0x20 + bank)])
        # 354 can protect its.
        got = self.run_cmds(image(354), ["pw 0000 11;w F008 00;pw 0000 22;pr 0000;w F000 00;pw 0000 33;pr 0000"])
        self.assertEqual(got, ["11", "33"])

    def test_nametables(self):
        for mapper, submapper, cmds, wanted in (
            (233, 0, "w 8000 40", VERTICAL), (233, 0, "w 8000 80", HORIZONTAL), (233, 0, "w 8000 C0", UPPER), (233, 0, "w 8000 00", "11 11 11 22"),
            (331, 0, "w E000 04", HORIZONTAL), (331, 0, "w E000 0B", VERTICAL), (354, 0, "w F000 40", HORIZONTAL), (354, 0, "w F000 BF", VERTICAL),
            (354, 1, "w E000 40", HORIZONTAL), (360, 0, "w 8000 10", VERTICAL), (400, 0, "w 7800 20", HORIZONTAL), (400, 0, "w 7800 DF", VERTICAL),
            (433, 0, "w 8000 40", HORIZONTAL), (433, 0, "w 8000 C0", HORIZONTAL), (433, 0, "w 8000 80", VERTICAL), (433, 0, "w 8000 00", VERTICAL),
            (418, 0, "w 9001 01", HORIZONTAL), (418, 0, "w 9FFF FE", VERTICAL), (418, 0, "w 9001 01;w 9000 00;w 8001 0E", HORIZONTAL), (418, 0, "w 8001 01", VERTICAL),
            (53, 0, "w 6000 20", HORIZONTAL), (53, 0, "w 6000 DF", VERTICAL), (175, 0, "w 8000 04", HORIZONTAL), (175, 0, "w 8000 FB", VERTICAL),
            (175, 0, "w 8000 04;w 8001 00;w 9000 00", HORIZONTAL), (204, 0, "w 8010 00", HORIZONTAL), (204, 0, "w FFEF 10", VERTICAL),
            (428, 0, "w 6001 08", HORIZONTAL), (428, 0, "w 6001 F7", VERTICAL),
            (500, 0, "w 8000 FF", HORIZONTAL), (500, 0, "w 6001 01", VERTICAL), (500, 0, "w 8000 10;w 6001 36", HORIZONTAL),
            (502, 0, "w 8000 10", HORIZONTAL), (502, 0, "w 8000 10;w 6001 01", VERTICAL), (502, 0, "w 8000 10;w 6001 04", HORIZONTAL),
            (502, 0, "w 8000 10;w 6001 05", VERTICAL), (502, 0, "w 8000 EF;w 6001 02", LOWER), (502, 0, "w 8000 10;w 6001 03", UPPER),
            (452, 0, latch(0, 0x01), HORIZONTAL), (452, 0, latch(0, 0x7E), VERTICAL),
        ):
            for header in (0, 1):
                with self.subTest(mapper=mapper, writes=cmds, header=header):
                    first = ["w 8000 40"] if mapper == 233 else []
                    got = self.run_cmds(image(mapper, submapper, mirroring=header), first + FILL + [cmds] + TABLES)
                    self.assertEqual(got, wanted.split())
        for mapper in (55, 170, 216, 244, 283, 329, 352, 515, 517, 551, 553):
            for header, wanted in ((0, HORIZONTAL), (1, VERTICAL)):
                got = self.run_cmds(image(mapper, mirroring=header), FILL + ["w 8000 FF"] + TABLES)
                self.assertEqual(got, wanted.split(), mapper)

    def test_501_has_one_screen(self):
        fill = ["w 8000 00;pw 2000 11;w 8000 10;pw 2C00 22"]
        for cmds, wanted in (("w 8000 EF", LOWER), ("w 8000 10", UPPER), ("w 8000 10;w 6001 01", UPPER), ("w 8000 00;w 6001 05", LOWER)):
            self.assertEqual(self.run_cmds(image(501), fill + [cmds] + TABLES), wanted.split())

    def test_reset(self):
        """354's page says that a reset clears its latch. In two emulators it clears the outer registers of 428, 500, 501
        and 502 with their lock, but not the game's latch."""
        for lockout in "01":
            for submapper in (0, 1):
                self.assertEqual(self.prg(image(354, submapper), ["w F001 4A", "rst " + lockout]), two(0, 1))
            for mapper, writes, wanted in ((233, "w 8000 05", two(4, 5)), (53, "w 6000 13;w 8000 05", two(29, 31)),
                                           (204, "w 8005 00", two(5, 5)), (428, "w 6001 60", two(0, 0)),
                                           (500, "w 8000 05;w 6000 01;w 6001 81", two(5, 7)), (501, "w 8000 05;w 6000 01;w 6001 80", two(10, 11)),
                                           (502, "w 8000 05;w 6000 01;w 6001 92", two(5, 7))):
                self.assertEqual(self.prg(image(mapper), [writes, "rst " + lockout]), wanted)
            self.assertEqual(self.prg(image(500), ["w 6001 80", "rst " + lockout, "w 6000 01"]), two(8, 15))

    def test_ines_1_images(self):
        self.assertEqual(self.prg(ines(prg_rom(6), chr_data=rom(2, 4096), mapper=55), []), two(0, 1))
        # 352 starts over after the last game of the image, 256 resets or not.
        short = nes2(prg_rom(16), rom(8, 4096), mapper=352)
        self.assertEqual(self.prg(short, ["rst 0"] * 5), two(2, 3))
        self.assertEqual(self.prg(image(352), ["rst 0"] * 256), two(0, 1))
        self.assertEqual(self.prg(ines(prg_rom(64), chr_data=b"", mapper=233), ["w 8000 3E"]), two(30, 30))

    def test_state_round_trip(self):
        for mapper, submapper in ALL:
            if mapper in (55, 170, 329, 360, 474, 553):
                # They have no register, or for 170 one at two addresses that `statecheck` doesn't write, so it cannot
                # give them another state.
                continue
            with self.subTest(mapper=mapper):
                path = self.rom(image(mapper, submapper, prg_ram_shift=7))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
