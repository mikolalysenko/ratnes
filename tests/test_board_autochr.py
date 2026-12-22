"""Tests for the boards that switch their CHR RAM by the nametable address
(`crates/cart/src/board/autochr.rt`) and for their serial EEPROM (`microwire.rt`).

Each row gives register writes and what they must select, worked out from the register tables of
mappers 162, 163, 164, 257, 371, 497, 514, 518 and 558 on the wiki, and from a data sheet of the 93C66:
https://www.onsemi.com/pdf/datasheet/cat93c66-d.pdf. They pin those texts, not a console.
"""
import os
import subprocess
import unittest

from cart_helpers import BoardCase, nes2, run_cartcheck
from harness import RATNES, STATECHECK, ines
from test_board_mmc3ext import HORIZONTAL, READ_PRG, TABLES, VERTICAL, prg_rom

RAM = {497: 9}
FILL = ["pw 2000 11", "pw 2C00 22"]


def image(mapper, prg=256, **more):
    more.setdefault("chr_ram_shift", RAM.get(mapper, 7))
    return nes2(prg_rom(prg), b"", mapper=mapper, **more)


def wide(bank):
    """32 KiB as the 8 KiB pages it holds."""
    return list(range(4 * bank, 4 * bank + 4))


# (mapper, writes, 8 KiB pages of PRG seen)
ROWS = [
    # A15 and A16 come from three places, and the first register alone gives A17 and A18.
    (162, "", wide(2)), (162, "w 5100 02", wide(3)), (162, "w 5300 01", wide(3)), (162, "w 5000 03", wide(2)),
    (162, "w 5000 0D;w 5300 04", wide(12)), (162, "w 5000 0D;w 5100 02;w 5300 04", wide(13)),
    (162, "w 5000 0F;w 5300 04", wide(14)), (162, "w 5000 0D;w 5300 05", wide(13)), (162, "w 5000 0C;w 5300 01", wide(15)),
    (162, "w 5000 01;w 5200 03;w 5300 07", wide(49)), (162, "w 50FF 0D;w 53AA 05;w 5400 02;w 4000 02;w 6000 02", wide(13)),
    (163, "", wide(3)), (163, "w 5000 0C", wide(15)), (163, "w 5300 04;w 5000 05", wide(5)),
    # D0 and D1 cross on the way in, so that the mode counts when a register is written.
    (163, "w 5300 05;w 5000 05", wide(6)), (163, "w 5000 05;w 5300 05", wide(5)), (163, "w 5300 05;w 5000 05;w 5300 04", wide(6)),
    (163, "w 5300 04;w 5200 01", wide(16)), (163, "w 5300 05;w 5200 01", wide(32)),
    (164, "", [0, 1, 62, 63]), (164, "w 5000 2B", [54, 55, 62, 63]), (164, "w 5000 40", [0, 1, 56, 57]),
    (164, "w 5000 41", [2, 3, 60, 61]), (164, "w 5000 15", wide(5)), (164, "w 5000 75", wide(5)),
    (164, "w 5100 02;w 5000 15", wide(37)), (164, "w 51FF 03;w 5000 01", [194, 195, 254, 255]),
    (558, "", wide(3)), (558, "w 5300 02;w 5000 04", wide(7)), (558, "w 5300 06;w 5000 05", wide(5)),
    (558, "w 5300 04;w 5000 05", wide(6)), (558, "w 5300 06;w 5100 01", wide(16)), (558, "w 5300 06;w 5500 01", wide(16)),
    (558, "w 5300 04;w 5100 01", wide(32)), (558, "w 5300 07;w 5200 03", wide(0)),
    (497, "w 8000 03;w 5000 03", wide(0)),
    (514, "", wide(0)), (514, "w 8000 05", wide(5)), (514, "w FFFF C5", wide(5)), (514, "w 5000 05", wide(0)),
    (518, "", [0, 1, 0, 1]), (518, "w 5000 05", [10, 11, 0, 1]), (518, "w 5000 45", [138, 139, 0, 1]),
    (518, "w 5200 04;w 5000 05", wide(5)), (518, "w 8000 05", [0, 1, 0, 1]),
    # 371: 64 KiB with a fixed half, or 512 KiB twice over, of which $5100 picks a half at first.
    (371, "", [0, 1, 6, 7]), (371, "w 5000 02", [4, 5, 6, 7]), (371, "w 50FF 8E", [4, 5, 6, 7]),
    (371, "w 5000 53", [46, 47, 46, 47]), (371, "w 5000 53;w 5100 02", [14, 15, 14, 15]),
    (371, "w 5000 5F;w 51AA 01", [70, 71, 70, 71]), (371, "w 5000 53;w 5200 00;w 5800 00;w 4000 00", [46, 47, 46, 47]),
]
ALL = (162, 163, 164, 257, 371, 497, 514, 518, 558)


class Chip:
    """Drives the lines of a serial EEPROM on a board, whose program is all writes to $5200."""

    def __init__(self, mode, lines, one, port="5200", out="5500"):
        self.mode, self.lines, self.one, self.port, self.out = mode, lines, one, port, out

    def set(self, select, clock, data):
        chip, clk, line = self.lines
        return "w " + self.port + " %02X" % (select * chip + clock * clk + data * line)

    def send(self, bits):
        """CS falls and rises, and the bits go in."""
        out = [self.set(0, 0, 0), self.set(1, 0, 0)]
        for bit in bits:
            out += [self.set(1, 0, int(bit)), self.set(1, 1, int(bit))]
        return out + [self.set(1, 0, 0)]

    def take(self, count):
        return [cmd for _ in range(count) for cmd in (self.set(1, 1, 0), "r " + self.out, self.set(1, 0, 0))]

    def end(self):
        return [self.set(0, 0, 0)]


CHIPS = (
    (164, Chip([], (0x10, 0x04, 0x01), "00")),
    # Either way round.
    (558, Chip(["w 5300 06"], (0x04, 0x02, 0x01), "04")),
    (558, Chip(["w 5300 04"], (0x04, 0x01, 0x02), "04")),
)
ENABLE, DISABLE, ERASE_ALL = "10011" + "0" * 7, "10000" + "0" * 7, "10010" + "0" * 7


def read(word):
    return "110" + format(word, "09b")


def write(word, byte):
    return "101" + format(word, "09b") + format(byte, "08b")


def write_all(byte):
    return "10001" + "0" * 7 + format(byte, "08b")


def erase(word):
    return "111" + format(word, "09b")


class AutoChrBoard(BoardCase):
    def test_prg_pages(self):
        for mapper, cmds, wanted in ROWS:
            with self.subTest(mapper=mapper, writes=cmds):
                got = [int(v, 16) for v in self.run_cmds(image(mapper), [cmds] + READ_PRG)]
                self.assertEqual([low | high << 8 for low, high in zip(got[::2], got[1::2])], wanted)

    def test_257_prg(self):
        """In pages of 1 KiB, each full of its number: the page's three ways to bank them."""
        prg = b"".join(bytes([page & 0xFF, page >> 8]) * 512 for page in range(512))
        scattered = [0x107 + 8 * n for n in range(32)]
        reads = ["r %04X;r %04X" % (at, at + 1) for at in range(0x8000, 0x10000, 0x400)]
        for cmds, wanted in (
            ("", scattered), ("w 5000 07", scattered), ("w 5000 15", list(range(160, 192))),
            ("w 5800 7F", list(range(224, 256))), ("w 5000 40", list(range(256, 264)) + scattered[8:]),
            ("w 5000 EA", list(range(0x1D0, 0x1D8)) + scattered[8:]), ("w 5000 15;w 5100 00;w 4000 00", list(range(160, 192))),
        ):
            for submapper in (0, 2):
                got = [int(v, 16) for v in self.run_cmds(nes2(prg, b"", mapper=257, submapper=submapper, chr_ram_shift=7), [cmds] + reads)]
                self.assertEqual([low | high << 8 for low, high in zip(got[::2], got[1::2])], wanted, cmds)
        got = self.run_cmds(nes2(prg, b"", mapper=257, chr_ram_shift=7), ["w 5000 15;rst 0;r 8000;r 8001;r 5300;r 5B00;r 5000;r 5500"])
        self.assertEqual(got, ["07", "01", "00", "00", "--", "--"])

    def test_257_other_board(self):
        """The page has no registers for the Russian one, so that it is refused."""
        for prg, submapper in ((32, 0), (32, 1), (64, 1)):
            done = run_cartcheck(self.rom(image(257, prg, submapper=submapper)), "r 8000\n")
            self.assertNotEqual(done.returncode, 0)

    def test_371_expansion(self):
        for choice in (1, 2, 3, 4, 6, 7):
            self.assertEqual(self.run_cmds(image(371), ["w 5000 %X0;r 8100;r C100" % choice]), ["--"] * 2)
        self.assertEqual(self.run_cmds(image(371), ["r 5500;r 5300;r 5000"]), ["00", "--", "--"])

    def test_163_with_1_mib(self):
        """Its two highest lines are one."""
        for cmds, wanted in (("w 5200 01", 19), ("w 5200 02", 19), ("w 5200 03", 19), ("w 5200 04", 3)):
            self.assertEqual(self.run_cmds(image(163, 128), [cmds, "r 8100"]), ["%02X" % (4 * wanted)])

    def test_163_feedback(self):
        self.assertEqual(self.run_cmds(image(163), [
            "r 5500;w 5100 04;r 5500;r 5501;r 5100;w 5100 00;r 5500", "w 5101 01;r 5500;w 5101 00;r 5500;w 5101 05;r 5500",
            "w 5300 01;w 5101 01;r 5500;w 5101 02;r 5500", "r 5000;r 5200;r 5600",
        ]), "04 00 00 00 04 00 00 04 04 00 -- -- --".split())
        for mapper in (162, 497, 514):
            self.assertEqual(self.run_cmds(image(mapper), ["r 5000;r 5100;r 5300;r 5500"]), ["--"] * 4)

    def test_switch_at_the_half(self):
        """A9 of the last nametable address picks the half of CHR RAM."""
        for mapper in (162, 163, 164, 257, 371):
            with self.subTest(mapper=mapper):
                # Attribute fetches don't count: A13 is high already.
                got = self.run_cmds(image(mapper), [
                    "pw 0010 11;pw 1010 22;pa 2200;pr 0010;pr 1010;w 5000 80", "pa 2000;pr 0010;pr 1010",
                    "pa 2200;pr 0010;pr 1010", "pa 21FE;pa 23C0;pr 0010;pa 2FFE;pa 2000;pr 0010", "pw 0010 33;w 5000 00;pr 0010;pr 1010"])
                self.assertEqual(got, "11 22 11 11 22 22 11 22 11 33".split())

    def test_164_one_bit_a_dot(self):
        """Both planes from the same eight bytes: A0 of the nametable address says which."""
        fill = "pw 0002 11;pw 000A 22;pw 1002 33;pw 100A 44;w 5000 80"
        for address, wanted in (("2000", "11"), ("2001", "22"), ("2200", "33"), ("2201", "44"), ("2FDF", "44")):
            for mapper in (164, 257, 371):
                got = self.run_cmds(image(mapper), [fill, "pa " + address, "pr 0002;pr 000A;pr 1002;pr 100A"])
                self.assertEqual(got, [wanted] * 4)

    def test_497(self):
        fill = ["w 8000 02"] + ["pa 2%d00;pw 1000 A%d" % (n, n + 2) for n in range(4)] + ["w 8000 00;pw 1000 A1;pw 0000 A0"]
        for mode, wanted in ((0, "A1 A1 A1 A1"), (1, "A1 A1 A1 A1"), (2, "A2 A3 A4 A5"), (3, "A2 A3 A4 A1"), (6, "A2 A3 A4 A5")):
            for quarter, tile in enumerate(wanted.split()):
                got = self.run_cmds(image(497), fill + ["w 9000 %02X" % mode, "pa 2%d1F" % quarter, "pa 23C0", "pr 0000", "pr 1000"])
                self.assertEqual(got, ["A0", tile])

    def test_subor(self):
        """514 and 518: by the nametable that the console shows, for reads and the lower half."""
        fill = "pw 0000 11;pw 1000 22"
        for mapper, off, vertical, horizontal in ((514, "w 8000 00", "w 8000 C0", "w 8000 80"),
                                                  (518, "w 5200 00", "w 5200 02", "w 5200 03")):
            for mode, wanted in ((off, "11 11 11 11"), (vertical, "11 22 11 22"), (horizontal, "11 11 22 22")):
                for table, tile in enumerate(wanted.split()):
                    with self.subTest(mapper=mapper, mode=mode, table=table):
                        look = "pa %04X;" % (0x2000 + 0x400 * table)
                        got = self.run_cmds(image(mapper), [fill, mode, look + "pr 0000;pr 1000", look + "pw 0000 33", off, "pr 0000;pr 1000"])
                        self.assertEqual(got, [tile, "22", "33", "22"])
        self.assertEqual(self.run_cmds(image(518), ["r 5300;r 5000;r 5500"]), ["8F", "--", "--"])

    def test_nametables(self):
        for mapper, cmds, wanted in (
            (164, "w 5000 00;w 5300 00", VERTICAL), (164, "w 5000 00;w 5300 80", VERTICAL),
            (164, "w 5000 10;w 5300 00", HORIZONTAL), (164, "w 5000 10;w 5300 80", VERTICAL),
            (514, "w 8000 00", HORIZONTAL), (514, "w 8000 40", VERTICAL), (518, "w 5200 00", VERTICAL), (518, "w 5200 01", HORIZONTAL),
            (257, "w 5000 00", VERTICAL), (257, "w 5000 08", HORIZONTAL), (371, "w 5000 00", VERTICAL),
            (371, "w 5100 01", HORIZONTAL), (371, "w 5100 02", VERTICAL),
        ):
            for header in (0, 1):
                got = self.run_cmds(image(mapper, mirroring=header), FILL + [cmds] + TABLES)
                self.assertEqual(got, wanted.split(), (mapper, cmds))
        for mapper in (162, 163, 497, 558):
            for header, wanted in ((0, HORIZONTAL), (1, VERTICAL)):
                self.assertEqual(self.run_cmds(image(mapper, mirroring=header), FILL + TABLES), wanted.split())

    def test_ram(self):
        # 2 KiB four times over, whatever the EEPROM has.
        got = self.run_cmds(image(164, prg_ram_shift=5, prg_nvram_shift=3), ["w 6001 5A;r 6001;r 6801;r 7801;r 6201"])
        self.assertEqual(got, ["5A", "5A", "5A", "00"])
        self.assertEqual(self.run_cmds(image(164, prg_nvram_shift=3), ["w 6001 5A;r 6001"]), ["--"])
        # Where 8 KiB are saved there is no EEPROM.
        got = self.run_cmds(image(558, prg_nvram_shift=7), ["w 6001 5A;r 6001;r 7FFF;r 5500;r 5400"])
        self.assertEqual(got, ["5A", "00", "04", "--"])
        for mapper in (162, 163, 257, 371, 497, 514, 518):
            self.assertEqual(self.run_cmds(image(mapper, prg_ram_shift=7), ["w 7001 5A;r 7001"]), ["5A"])

    def test_reset(self):
        for lockout in "01":
            for mapper, set_up, first in ((162, "w 5000 0D;w 5300 05", 8), (163, "w 5300 04;w 5000 05", 12),
                                          (164, "w 5000 15", 0), (371, "w 5000 53", 0), (558, "w 5300 06;w 5000 05", 12), (514, "w 8000 05", 20)):
                got = self.run_cmds(image(mapper), [set_up, "rst " + lockout, "r 8100"])
                self.assertEqual(got, ["%02X" % first], mapper)

    def chip(self, mapper, chip, *steps):
        """What the chip sends, a string of bits for each read. A step is an instruction, or a
        read and how many bits to take."""
        cmds = list(chip.mode)
        counts = []
        for step in steps:
            bits, count = step if isinstance(step, tuple) else (step, 0)
            cmds += chip.send(bits) + (["r 5500"] + chip.take(count) if count else [])
            counts.append(count + 1 if count else 0)
        got = self.run_cmds(image(mapper, prg_nvram_shift=3), cmds)
        got = "".join("1" if value == chip.one else "0" for value in got)
        out = []
        for count in counts:
            if count:
                out.append(got[:count])
                got = got[count:]
        return out

    def test_eeprom(self):
        """A read has a 0 before its data and goes on with the next address."""
        eight = "{:08b}".format
        for mapper, chip in CHIPS:
            for name, steps, wanted in (
                ("write", [ENABLE, write(0x105, 0xA7), (read(0x105), 8)], ["0" + eight(0xA7)]),
                ("disabled at first", [write(5, 0xA7), (read(5), 8)], ["0" * 9]),
                ("disabled again", [ENABLE, write(5, 0xA7), DISABLE, write(5, 0x11), (read(5), 8)], ["0" + eight(0xA7)]),
                ("in a row", [ENABLE, write(0x1FF, 0x81), write(0, 0x42), write(1, 0x3C), (read(0x1FF), 24)],
                 ["0" + eight(0x81) + eight(0x42) + eight(0x3C)]),
                ("erase", [ENABLE, write(6, 0x11), erase(5), (read(5), 16)], ["0" + "1" * 8 + eight(0x11)]),
                ("erase all", [ENABLE, write(6, 0x11), ERASE_ALL, (read(5), 16)], ["0" + "1" * 16]),
                ("write all", [ENABLE, write_all(0x5A), (read(0x1FF), 16)], ["0" + eight(0x5A) * 2]),
                ("zeros before the start", [ENABLE, write(5, 0xA7), ("000" + read(5), 8)], ["0" + eight(0xA7)]),
                ("cut short", [ENABLE, write(5, 0xA7), write(5, 0x11)[:-1], (read(5), 8)], ["0" + eight(0xA7)]),
            ):
                with self.subTest(mapper=mapper, mode=chip.mode, name=name):
                    self.assertEqual(self.chip(mapper, chip, *steps), wanted)

    def test_eeprom_stores_when_cs_falls(self):
        """CS has to fall before a write begins, and the output is high while nothing is sent."""
        for mapper, chip in CHIPS:
            before = chip.mode + chip.send(ENABLE) + chip.send(write(5, 0xA7))
            got = self.run_cmds(image(mapper, prg_nvram_shift=3), before + ["r 5500"] + chip.end() + ["r 5500"] + chip.send(read(5)) + chip.take(8))
            self.assertEqual(got[:2], [chip.one] * 2)
            self.assertEqual(["1" if value == chip.one else "0" for value in got[2:]], list("10100111"))

    def test_ines_1_images_of_164(self):
        """What such a header calls saved RAM is the EEPROM, and the board has room for 8 KiB beside it."""
        got = self.run_cmds(ines(prg_rom(16), chr_data=b"", mapper=164, flags6=2), ["w 6001 5A;r 6001;r 6801;r 7801;r 5500"])
        self.assertEqual(got, ["5A", "00", "00", "00"])

    def test_save_files(self):
        """The EEPROM's contents, or the saved RAM of a 558 without one."""
        for mapper, shift, size in ((164, 3, 512), (558, 3, 512), (558, 7, 8192), (163, 7, 8192), (529, 2, 256)):
            with self.subTest(mapper=mapper, size=size):
                contents = bytes((n * 7 + 3) & 0xFF for n in range(size))
                path = self.rom(image(mapper, 64, prg_nvram_shift=shift, battery=True))
                save = os.path.join(self.dir.name, "chip.sav")
                with open(save, "wb") as out:
                    out.write(contents)
                done = subprocess.run([RATNES, "run", path, "--frames", "2", "--save-ram", save],
                                      capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                with open(save, "rb") as kept:
                    self.assertEqual(kept.read(), contents)

    def test_state_round_trip(self):
        for mapper in ALL:
            with self.subTest(mapper=mapper):
                path = self.rom(image(mapper, 64, prg_nvram_shift=3))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
