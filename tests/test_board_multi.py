"""Tests for the boards that choose whole games at once (`crates/cart/src/board/multi.rt`).

Each row gives register writes and what they must select, worked out from the register tables of
the wiki pages listed in `multi.rt`. They pin the wiki's text, not a console.
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import nes2, run_cartcheck
from harness import STATECHECK, ines
from test_board_paged import prg_rom

H, V, HEADER = "horizontal", "vertical", None


def chr_rom(banks):
    """8 KiB banks whose first bytes are the bank's number, low byte first."""
    return b"".join(bytes([bank & 0xFF, bank >> 8]) * 4096 for bank in range(banks))


def twice(bank):
    return [2 * bank, 2 * bank + 1] * 2


def wide(bank):
    """32 KiB bank `bank`."""
    return [4 * bank + n for n in range(4)]


def halves(low, high):
    return [2 * low, 2 * low + 1, 2 * high, 2 * high + 1]


# (mapper, submapper, 8 KiB pages of PRG ROM, 8 KiB banks of CHR ROM, writes, pages seen, CHR bank, mirroring)
ROWS = [
    # 15: A1-A0 the mode, D5-D0 the bank, D6 the mirroring, D7 the 8 KiB page of mode 2.
    (15, 0, 128, 0, "", wide(0), 0, V),
    (15, 0, 128, 0, "w 8000 05", wide(2), 0, V),
    (15, 0, 128, 0, "w 8001 45", halves(5, 7), 0, H),
    (15, 0, 128, 0, "w 8001 2A", halves(42, 47), 0, V),
    (15, 0, 128, 0, "w 8002 05", [10] * 4, 0, V),
    (15, 0, 128, 0, "w FFFE C5", [11] * 4, 0, H),
    (15, 0, 128, 0, "w 8003 0B", twice(11), 0, V),
    # 41: A2-A0 the bank, A4-A3 the outer CHR bank, A5 the mirroring; the inner one needs A2.
    (41, 0, 32, 16, "w 6025 00", wide(5), 0, H),
    (41, 0, 32, 16, "w 67ED 00;w 8000 02", wide(5), 6, H),
    (41, 0, 32, 16, "w 601D 00;w 8000 FF", wide(5), 15, V),
    (41, 0, 32, 16, "w 6002 00;w 8000 03", wide(2), 0, V),
    (41, 0, 32, 16, "w 6805 00", wide(0), 0, V),
    # The ROM drives page 20's number at $8100: 3 & $14 = 0; page 21's at $A100: 3 & $15 = 1.
    (41, 0, 32, 16, "w 6005 00;w 8100 03", wide(5), 0, V),
    (41, 0, 32, 16, "w 6005 00;w A100 03", wide(5), 1, V),
    (46, 0, 128, 128, "", wide(0), 0, HEADER),
    (46, 0, 128, 128, "w 6000 A3;w 8000 51", wide(7), 85, HEADER),
    (46, 0, 128, 128, "w 7FFF 5F;w FFFF F0", wide(30), 47, HEADER),
    # 57: with bit 7 of the first register clear, its own low bits are the CHR bank's.
    (57, 0, 16, 16, "w 8800 2A", twice(1), 0, H),
    (57, 0, 16, 16, "w 8000 C1;w 8800 5E", wide(1), 14, H),
    (57, 0, 16, 16, "w 8000 41;w 8800 56", wide(1), 13, V),
    (57, 0, 16, 16, "w F7FF 02;w FFFF E0", twice(7), 2, V),
    (58, 0, 16, 8, "w 80DA 00", twice(2), 3, H),
    (58, 0, 16, 8, "w 801B FF", wide(1), 3, V),
    (213, 0, 16, 8, "w 80DA 00", twice(2), 3, H),
    (59, 0, 16, 8, "w 80AD 00", twice(2), 5, H),
    (59, 0, 16, 8, "w 8035 00", wide(1), 5, V),
    # A9 locks it.
    (59, 0, 16, 8, "w 82AD 00;w 8035 00", twice(2), 5, H),
    (61, 0, 64, 32, "w 85B3 00", twice(7), 5, H),
    (61, 0, 64, 32, "w 8543 00", wide(3), 5, V),
    (61, 1, 64, 32, "w 85B3 00", twice(7), 10, H),
    (61, 1, 64, 32, "w 8543 00", wide(3), 11, V),
    (62, 0, 256, 128, "w 85E3 02", twice(69), 14, H),
    (62, 0, 256, 128, "w 8553 01", wide(34), 77, V),
    (143, 0, 4, 1, "w 8000 FF;w 4100 FF", wide(0), 0, HEADER),
    (177, 0, 128, 0, "w 8000 25", wide(5), 0, H),
    (177, 0, 128, 0, "w FFFF DF", wide(31), 0, V),
    (178, 0, 128, 0, "w 4801 05;w 4802 01", wide(6), 0, V),
    (178, 0, 128, 0, "w 4800 03;w 4801 05;w 4802 01", halves(13, 15), 0, H),
    (178, 0, 128, 0, "w 4800 04;w 4801 05;w 4802 01", twice(13), 0, V),
    (178, 0, 128, 0, "w 4800 06;w 4801 01;w 4802 01", halves(9, 15), 0, V),
    (178, 0, 128, 0, "w 4800 06;w 4801 02;w 4802 01", halves(10, 14), 0, V),
    (178, 0, 128, 0, "w 8000 FF;w 4804 FF", wide(0), 0, V),
    # 188: bit 4 clear is the cartridge plugged into this one, second in the image.
    (188, 0, 32, 0, "w 8000 33", halves(3, 7), 0, H),
    (188, 0, 32, 0, "w 8000 03", halves(11, 7), 0, V),
    # $C100 holds page 14's number: $13 & $0E = 2, the plugged one.
    (188, 0, 32, 0, "w C100 13", halves(10, 7), 0, V),
    (200, 0, 32, 16, "w 800B 00", twice(11), 11, H),
    (200, 0, 32, 16, "w 8005 00", twice(5), 5, V),
    (200, 1, 16, 8, "w 8005 00", twice(5), 5, H),
    (200, 1, 16, 8, "w 800B 00", twice(3), 3, V),
    (201, 0, 16, 4, "w 8002 00", wide(2), 2, HEADER),
    (201, 0, 256, 64, "w 8025 00", wide(37), 37, HEADER),
    (202, 0, 16, 8, "w 8009 00", wide(2), 4, H),
    (202, 0, 16, 8, "w 8006 00", twice(3), 3, V),
    (202, 0, 16, 8, "w 8008 00", twice(4), 4, V),
    (202, 0, 16, 8, "w 8001 00", twice(0), 0, H),
    (203, 0, 8, 4, "w 8000 0E", twice(3), 2, HEADER),
    (212, 0, 16, 8, "w C00B 00", wide(1), 3, H),
    (212, 0, 16, 8, "w 8005 00", twice(5), 5, V),
    (221, 0, 256, 0, "w 8007 00;w C005 00", wide(6), 0, H),
    (221, 0, 256, 0, "w 8106 00;w C005 00", halves(13, 15), 0, V),
    (221, 0, 256, 0, "w 8005 00;w C005 00", twice(13), 0, H),
    (221, 0, 256, 0, "w 8204 00;w C001 00", twice(73), 0, V),
    (225, 0, 256, 128, "w B143 00", twice(5), 3, H),
    (225, 0, 256, 128, "w C145 00", wide(34), 69, V),
    (255, 0, 256, 128, "w B143 00", twice(5), 3, H),
    (226, 0, 256, 0, "", wide(0), 0, H),
    (226, 0, 256, 0, "w 8000 E5", twice(37), 0, V),
    (226, 0, 256, 0, "w 8000 05", wide(2), 0, H),
    (226, 0, 256, 0, "w FFFF 01;w FFFE 65", twice(69), 0, V),
    (227, 0, 128, 0, "", twice(0), 0, V),
    (227, 0, 128, 0, "w 8094 00", twice(5), 0, V),
    (227, 0, 128, 0, "w 8097 00", wide(2), 0, H),
    (227, 0, 128, 0, "w 8234 00", halves(13, 15), 0, V),
    (227, 0, 128, 0, "w 8034 00", halves(13, 8), 0, V),
    (227, 0, 128, 0, "w 8134 00", halves(45, 40), 0, V),
    (227, 0, 128, 0, "w 8235 00", halves(12, 15), 0, V),
    (227, 2, 128, 0, "w 8134 00", halves(45, 32), 0, V),
    (227, 2, 128, 0, "w 8334 00", halves(45, 47), 0, V),
    (228, 0, 192, 64, "w A1A5 02", twice(6), 22, H),
    (228, 0, 192, 64, "w 8981 00", wide(19), 4, V),
    # The third chip in the image is number 3 on the board.
    (228, 0, 192, 64, "w 99A0 00", twice(70), 0, V),
    (229, 0, 64, 32, "w 8000 00", wide(0), 0, V),
    (229, 0, 64, 32, "w 8025 00", twice(5), 5, H),
    (229, 0, 64, 32, "w 8001 00", twice(1), 1, V),
    (231, 0, 64, 0, "w 80A6 00", halves(6, 7), 0, H),
    (231, 0, 64, 0, "w 8006 00", twice(6), 0, V),
    (242, 0, 64, 0, "", twice(0), 0, V),
    (242, 0, 64, 0, "w 8094 00", twice(5), 0, V),
    (242, 0, 64, 0, "w 8097 00", wide(2), 0, H),
    (242, 0, 64, 0, "w 8234 00", halves(13, 15), 0, V),
    (242, 0, 64, 0, "w 8034 00", halves(13, 8), 0, V),
    # With 640 KiB the second chip, last in the image, is in place until A10 is latched.
    (242, 0, 80, 0, "", twice(32), 0, V),
    (242, 0, 80, 0, "w 8094 00", twice(37), 0, V),
    (242, 0, 80, 0, "w 8494 00", twice(5), 0, V),
    (290, 0, 64, 32, "w DAC5 00", twice(23), 21, V),
    (290, 0, 64, 32, "w 9705 00", wide(2), 29, H),
]
READ_PRG = ["r 8100", "r A100", "r C100", "r E100"]


class MultiBoard(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def rom(self, image):
        path = os.path.join(self.dir.name, "multi.nes")
        with open(path, "wb") as out:
            out.write(image)
        return path

    def run_cmds(self, image, commands):
        done = run_cartcheck(self.rom(image), "\n".join(commands) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").split()

    def test_banks(self):
        for mapper, submapper, prg, chr_banks, writes, pages, chr_bank, _ in ROWS:
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                image = nes2(prg_rom(prg), chr_rom(chr_banks), mapper=mapper, submapper=submapper,
                             chr_ram_shift=0 if chr_banks else 7)
                got = self.run_cmds(image, [w for w in writes.split(";") if w] + READ_PRG + ["pr 0000", "pr 0001"])
                got = [int(v, 16) for v in got]
                self.assertEqual((got[:4], got[4] | got[5] << 8), (pages, chr_bank))

    def test_mirroring(self):
        marks = ["pw 2000 11", "pw 2400 22", "pw 2800 33", "pw 2C00 44"]
        seen = {("33", "44", "33", "44"): V, ("22", "22", "44", "44"): H}
        for mapper, submapper, prg, chr_banks, writes, _, _, wanted in ROWS:
            for header, name in ((0, H), (1, V)):
                with self.subTest(mapper=mapper, submapper=submapper, writes=writes, header=name):
                    image = nes2(prg_rom(prg), chr_rom(chr_banks), mapper=mapper, submapper=submapper, mirroring=header,
                                 chr_ram_shift=0 if chr_banks else 7)
                    got = self.run_cmds(image, [w for w in writes.split(";") if w] + marks
                                        + ["pr 2000", "pr 2400", "pr 2800", "pr 2C00"])
                    self.assertEqual(seen[tuple(got)], wanted or name)

    def takes_chr(self, image, writes):
        got = self.run_cmds(image, [w for w in writes.split(";") if w] + ["pw 0123 5A", "pr 0123"])
        return got[-1] == "5A"

    def test_chr_ram_protection(self):
        """The multicarts protect it in the modes for games that had CHR ROM."""
        for mapper, submapper, battery, writes, wanted in (
            (15, 0, False, "w 8000 00", False), (15, 0, False, "w 8001 00", True), (15, 0, False, "w 8002 00", True),
            (15, 0, False, "w 8003 00", False), (15, 0, True, "w 8000 00", True), (15, 0, True, "w 8003 00", True),
            (221, 0, False, "w C007 00", True), (221, 0, False, "w C008 00", False),
            (227, 1, False, "", True), (227, 1, False, "w 8080 00", False), (227, 2, False, "w 8080 00", False),
            (227, 0, False, "w 8080 00", True), (227, 1, False, "w 8280 00;w 8200 00", True),
            (242, 0, False, "", True), (242, 0, False, "w 8081 00", False), (242, 0, True, "w 8081 00", True),
        ):
            with self.subTest(mapper=mapper, submapper=submapper, battery=battery, writes=writes):
                image = nes2(prg_rom(64), mapper=mapper, submapper=submapper, battery=battery, chr_ram_shift=7,
                             prg_nvram_shift=7 if battery else 0)
                self.assertEqual(self.takes_chr(image, writes), wanted)

    def test_227_by_battery(self):
        """An iNES header has no submapper: the games with a battery write CHR RAM in every mode."""
        for battery in (False, True):
            image = bytearray(ines(prg_rom(64), mapper=227))
            image[6] |= 2 if battery else 0
            self.assertEqual(self.takes_chr(bytes(image), "w 8080 00"), battery)

    def test_reset(self):
        """A reset clears the latches of the boards whose pages say so, and of no other."""
        cleared = {15, 41, 59, 226, 227, 228, 242}
        reads = READ_PRG + ["pr 0000", "pr 0001"]
        for mapper, submapper, prg, chr_banks, writes, _, _, _ in ROWS:
            if not writes:
                continue
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                image = nes2(prg_rom(prg), chr_rom(chr_banks), mapper=mapper, submapper=submapper,
                             chr_ram_shift=0 if chr_banks else 7)
                before = [] if mapper in cleared else writes.split(";")
                wanted = self.run_cmds(image, before + reads)
                for lockout in "01":
                    self.assertEqual(self.run_cmds(image, writes.split(";") + ["rst " + lockout] + reads), wanted)

    def test_reset_unlocks_59(self):
        image = nes2(prg_rom(16), chr_rom(8), mapper=59)
        got = self.run_cmds(image, ["w 82AD 00", "rst 0", "w 8035 00"] + READ_PRG)
        self.assertEqual([int(v, 16) for v in got], wide(1))

    def test_reads(self):
        """What answers besides ROM banks and RAM. `--` is an open bus."""
        for mapper, submapper, pages, commands, wanted in (
            # 59's jumpers in the low two bits, the open bus above.
            (59, 0, 16, "w 8100 00;r 8100;r C1F3;w 8000 00;r A100", "80 C0 01"),
            (143, 0, 4, "r 4100;r 4115;r 5FFF;r 4000;r 4200;r 6100", "7F 6A 40 -- -- --"),
            (188, 0, 16, "r 6000;r 7FFF;w 8000 03;r 8100;r C100;w 8000 13;r 8100", "63 7B -- 0E 06"),
            (212, 0, 16, "r 6000;r 6010;r 7FEF;r 5FFF", "E0 60 F0 --"),
            (225, 0, 16, "w 5800 AB;w 5803 CD;r 5800;r 5803;r 5FFC;r 5801;r 5700", "5B 5D 5B 50 --"),
            # The board's chip 2 has no ROM.
            (228, 0, 192, "w 9180 00;r 8100;r C100;w 8000 00;r 8100", "-- -- 00"),
            (41, 0, 32, "w 6005 00;r 6005", "--"), (46, 0, 32, "w 6000 01;r 6000", "--"),
            # Solder pads, all closed, in place of the lowest address lines.
            (227, 1, 128, "w 8400 00;r 8100;r 810F", "00 00"), (242, 0, 64, "w 8100 00;r 811F", "00"),
        ):
            with self.subTest(mapper=mapper, commands=commands):
                image = nes2(prg_rom(pages), chr_rom(8), mapper=mapper, submapper=submapper,
                             prg_ram_shift=7 if mapper in (41, 46, 212, 188) else 0)
                self.assertEqual(self.run_cmds(image, commands.split(";")), wanted.split())

    def test_banked_prg_ram(self):
        for mapper, select in ((177, "w 8000 %02X"), (178, "w 4803 %02X")):
            step = 0x40 if mapper == 177 else 1
            put = [cmd for n in range(4) for cmd in (select % (n * step), "w 6000 %02X" % (0xA0 + n))]
            get = [cmd for n in range(4) for cmd in (select % (n * step), "r 6000")]
            with self.subTest(mapper=mapper):
                image = nes2(prg_rom(64), mapper=mapper, chr_ram_shift=7, prg_ram_shift=9)
                self.assertEqual(self.run_cmds(image, put + get), ["A0", "A1", "A2", "A3"])

    def test_state_round_trip(self):
        kinds = {(row[0], row[1], row[2], False) for row in ROWS}
        kinds |= {(15, 0, 64, True), (227, 1, 64, False), (242, 0, 64, True)}
        for mapper, submapper, pages, battery in sorted(kinds):
            with self.subTest(mapper=mapper, submapper=submapper, pages=pages, battery=battery):
                image = nes2(prg_rom(pages), chr_rom(8), mapper=mapper, submapper=submapper, battery=battery)
                done = subprocess.run([STATECHECK, "roundtrip", self.rom(image), "200", "3"],
                                      capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
