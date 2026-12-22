"""Tests for the boards of one game or one multicart (`crates/cart/src/board/lone.rt`).

Each row gives register writes and what they must select, worked out from the pages of mappers 55,
233, 283, 331, 352, 354, 360, 400, 433, 452, 551 and 553 on the wiki, and for 51 and 418 from the
boards traced on the forum. They pin those texts, not a console.
"""
import subprocess
import unittest

from cart_helpers import BoardCase, nes2
from harness import STATECHECK, ines
from test_board_mmc1multi import READ_CHR, rom
from test_board_mmc3ext import HORIZONTAL, READ_PRG, TABLES, UPPER, VERTICAL, prg_rom

FILL = ["pw 2000 11", "pw 2C00 22"]
# 8 KiB pages of PRG ROM in an image, and the size of CHR RAM as the header gives it.
PRG = {51: 64, 55: 6, 283: 64, 331: 64, 354: 512, 400: 512, 418: 16, 474: 6, 551: 512, 553: 2}
CHR_RAM = {51: 7, 233: 7, 283: 7, 354: 7, 400: 9, 418: 7, 433: 7, 452: 7}
ALL = ((51, 0), (51, 1), (55, 0), (233, 0), (283, 0), (331, 0), (354, 0), (354, 1), (360, 0), (400, 0), (418, 0), (433, 0), (452, 0), (474, 0), (474, 1), (551, 0), (553, 0))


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


# (mapper, submapper, writes, 8 KiB pages of PRG seen)
ROWS = [
    (55, 0, "w 8000 01", two(0, 1)), (553, 0, "", [0x3A, 0x3A, 0, 1]),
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

    def test_ram(self):
        for mapper in (233, 331, 360, 551, 553):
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
            (452, 0, latch(0, 0x01), HORIZONTAL), (452, 0, latch(0, 0x7E), VERTICAL),
        ):
            for header in (0, 1):
                with self.subTest(mapper=mapper, writes=cmds, header=header):
                    first = ["w 8000 40"] if mapper == 233 else []
                    got = self.run_cmds(image(mapper, submapper, mirroring=header), first + FILL + [cmds] + TABLES)
                    self.assertEqual(got, wanted.split())
        for mapper in (55, 283, 352, 551, 553):
            for header, wanted in ((0, HORIZONTAL), (1, VERTICAL)):
                got = self.run_cmds(image(mapper, mirroring=header), FILL + ["w 8000 FF"] + TABLES)
                self.assertEqual(got, wanted.split(), mapper)

    def test_reset(self):
        """354's page says that a reset clears its latch."""
        for lockout in "01":
            for submapper in (0, 1):
                self.assertEqual(self.prg(image(354, submapper), ["w F001 4A", "rst " + lockout]), two(0, 1))
            self.assertEqual(self.prg(image(233), ["w 8000 05", "rst " + lockout]), two(4, 5))

    def test_ines_1_images(self):
        self.assertEqual(self.prg(ines(prg_rom(6), chr_data=rom(2, 4096), mapper=55), []), two(0, 1))
        # 352 starts over after the last game of the image, 256 resets or not.
        short = nes2(prg_rom(16), rom(8, 4096), mapper=352)
        self.assertEqual(self.prg(short, ["rst 0"] * 5), two(2, 3))
        self.assertEqual(self.prg(image(352), ["rst 0"] * 256), two(0, 1))
        self.assertEqual(self.prg(ines(prg_rom(64), chr_data=b"", mapper=233), ["w 8000 3E"]), two(30, 30))

    def test_state_round_trip(self):
        for mapper, submapper in ALL:
            if mapper in (55, 360, 474, 553):
                continue  # They have no register, so `statecheck` cannot give them another state.
            with self.subTest(mapper=mapper):
                path = self.rom(image(mapper, submapper, prg_ram_shift=7))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
