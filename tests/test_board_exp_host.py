"""Tests for the experimental multicarts whose logic chip imitates many boards (`crates/cart/src/board/exp_host.rt`
and `guise.rt`): 446, the SMD172B_FPGA, and 468, BlazePro's.

`expected/board-exp-host.txt` has random writes for each number that chooses a board, and the banks after them.
FCEUmm's libretro core showed the same banks at each of these looks, but for the CHR of 468's Nanjing board, which
is left out there and in `test_halves_of_the_screen`. The rest is what https://www.nesdev.org/wiki/NES_2.0_Mapper_446 says
and what FCEUmm does: see `docs/boards.md`.
"""
import os
import re
import subprocess
import unittest
import zlib

from cart_helpers import BoardCase, info_cmd, nes2, parse_info
from harness import STATECHECK
from test_board_exp_mmc3 import CHR, PRG, READ_CHR, READ_PRG

EXPECTED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "expected", "board-exp-host.txt")
TABLES = ["pr %04X" % (0x2000 + 0x400 * n) for n in range(4)] + ["ci 0"]
LOOK = len(READ_PRG + READ_CHR + TABLES)
# Which of four marks are left: horizontal and vertical mirroring, and one screen, the console's first or second page.
NAMES = {"22442": "H", "34343": "V", "44444": "0"}


def look(number):
    """The marks for the nametables have the look's number, so that no earlier one can pass for them."""
    return READ_PRG + READ_CHR + ["pw %04X %X%d" % (0x2000 + 0x400 * n, number, n + 1) for n in range(4)] + TABLES


# Of the table's 512 numbers, with spaces between them.
TABLE_CRC = 0x103B6271


def image(mapper, submapper=0, **more):
    return nes2(PRG, CHR, mapper=mapper, submapper=submapper, **dict({"prg_ram_shift": 7}, **more))


def writes(text):
    """Two cycles before each: an MMC1 doesn't take one in the cycle after another."""
    return ["clk 2;w " + " ".join(w.split("=")) for w in text.split()]


def picture(got, number):
    chars = ("%03X" % (int(got[4 + 2 * n], 16) << 8 | int(got[5 + 2 * n], 16)) for n in range(8))
    marks = "".join(v[1] if v[0] == "%X" % number else "-" for v in got[20:])
    return "%s | %s | %s" % (" ".join(got[:4]), " ".join(chars), NAMES.get(marks, "1" if marks == "4444-" else marks))


def boards():
    """(mapper, submapper, number, [(writes, picture), ...]) for each board in the file."""
    with open(EXPECTED) as f:
        text = re.sub(r"(?m)^#.*\n", "", f.read())
    for part in text.split("\n\n"):
        name, *lines = part.strip().split("\n")
        mapper, submapper, number = name.split(".")
        yield int(mapper), int(submapper), number, list(zip(lines[0::2], lines[1::2]))


class ExpHostTests(BoardCase):
    def looks(self, mapper, submapper, texts):
        got = self.run_cmds(image(mapper, submapper), [c for n, t in enumerate(texts, 1) for c in writes(t) + look(n)])
        return [picture(got[n * LOOK:n * LOOK + LOOK], n + 1) for n in range(len(texts))]

    def test_every_board(self):
        count = 0
        for mapper, submapper, number, looks in boards():
            with self.subTest(mapper=mapper, submapper=submapper, number=number):
                got = self.looks(mapper, submapper, [text for text, _ in looks])
                if number == "0E" and mapper == 468:
                    got = [re.sub(r"\|.*\|", "|", line) for line in got]
                self.assertEqual(got, [wanted for _, wanted in looks])
            count += 1
        self.assertEqual(count, 91)

    def value(self, mapper, submapper, text, cmds, **more):
        return self.run_cmds(image(mapper, submapper, **more), writes(text) + cmds)

    def test_446_starts_with_its_menu(self):
        """And comes back to it, with registers that a game can't write, only by a reset."""
        for submapper, last in ((0, "3E 3F"), (1, "3E 3F"), (2, "3E 3F"), (3, "1E 1F"), (4, "3E 3F")):
            with self.subTest(submapper=submapper):
                self.assertEqual(self.value(446, submapper, "", READ_PRG), ["00", "01"] + last.split())
        self.assertEqual(self.value(446, 0, "5001=12 5006=03", READ_PRG + READ_CHR[1::2]),
                         "12 13 3E 3F 18 19 1A 1B 1C 1D 1E 1F".split())
        closed = "5001=10 5003=F0 5000=80 5001=20 5006=01 5000=03 8000=02"
        got = self.value(446, 0, closed, READ_PRG + READ_CHR[1:2] + ["rst 1"] + READ_PRG + ["w 5001 20"] + READ_PRG[:1])
        self.assertEqual(got, "14 15 1E 1F 00 00 01 3E 3F 20".split())
        # By A2 to A0, in all of $5000-$5FFF, and nowhere else.
        self.assertEqual(self.value(446, 0, "5FF9=12", READ_PRG[:1]), ["12"])
        self.assertEqual(self.value(446, 0, "4FF9=12 6001=12 8001=12", READ_PRG[:1]), ["00"])

    def test_446_numbers_without_a_board(self):
        """Nobody knows them: the menu stays, and its registers close."""
        named = {(m, s): set() for m in (446, 468) for s in range(6)}
        for mapper, submapper, number, _ in boards():
            named[mapper, submapper].add(int(number, 16))
        # The page of the wiki has these three, but FCEUmm doesn't.
        named[446, 2] |= {0x07, 0x0D, 0x0F, 0x10}
        for submapper in range(5):
            for number in set(range(32)) - named[446, submapper]:
                with self.subTest(submapper=submapper, number=number):
                    got = self.value(446, submapper, "5001=12 5000=%02X 5001=20" % (0x80 | number), READ_PRG[:2])
                    self.assertEqual(got, ["12", "13"])

    def test_446_large_numbers_of_submapper_2(self):
        """An SUROM, two MMC3s and a VRC6 that only the wiki's page has there."""
        for text, wanted in (
            ("5003=7F 5000=87 8000=0 8000=0 8000=1 8000=1 8000=0 A000=0 A000=0 A000=0 A000=0 A000=1 E000=1 E000=1 E000=0 E000=0 E000=0",
             "26 27 3E 3F"),
            ("5003=7F 5000=8D 8000=06 8001=12 8000=07 8001=13", "12 13 7E 7F"),
            ("5003=3F 5001=40 5000=8F 6000=02", "48 49 4A 4B"),
            ("5003=7F 5000=90 8000=05 C000=23", "0A 0B 23 7F"),
        ):
            with self.subTest(text=text):
                self.assertEqual(" ".join(self.value(446, 2, text, READ_PRG)), wanted)

    def test_446_mmc3_starts_with_the_nametables_of_5004(self):
        cmds = ["pw 2000 1", "pw 2400 2", "pw 2800 3", "pr 2000", "pr 2400"]
        for text, wanted in (("5000=81", ["02", "02"]), ("5004=04 5000=81", ["03", "02"]), ("5000=81 A000=00", ["03", "02"])):
            with self.subTest(text=text):
                self.assertEqual(self.value(446, 1, text, cmds), wanted)

    def test_446_ram(self):
        """$5005 picks one of four pages, on the boards whose chip can have RAM."""
        fill = [c for n in range(4) for c in ["rst 1"] + writes("5005=%02X 5000=84 A001=80 6123=%02X" % (n, 0x51 + n))]
        got = self.value(446, 0, "", fill + [c for n in range(8) for c in
                                             ["rst 1"] + writes("5005=%02X 5000=84 A001=80" % n) + ["r 6123"]], prg_ram_shift=9)
        self.assertEqual(got, ["51", "52", "53", "54"] * 2)
        on = "A001=80 8000=08 A000=C0 9002=01 9008=01 B003=80 E000=80 6123=5A"
        have = {0: "01 04 06 07 08 09 0A 0B 0C 0D", 1: "01 05 06 07 0E 10 12 15 18", 2: "01 05 06 07 08 09 0D 0E 10 12 15 18", 3: "",
                4: "01 02 03 06"}
        for submapper in range(5):
            for number in range(32):
                with self.subTest(submapper=submapper, number=number):
                    got = self.value(446, submapper, "5000=%02X %s" % (0x80 | number, on), ["r 6123"])
                    self.assertEqual(got, ["5A" if "%02X" % number in have[submapper].split() else "--"])

    def test_the_mmc6_has_its_own_ram(self):
        got = self.value(446, 1, "5000=8A 8000=20 A001=F0 7001=12 7201=34 6001=56", ["r 7001", "r 7201", "r 7401", "r 6001"])
        self.assertEqual(got, ["12", "34", "12", "--"])
        self.assertEqual(self.value(446, 1, "5000=8A 8000=20 A001=F0 7001=12 A001=C0", ["r 7001", "r 7201"]), ["00", "00"])

    def test_446_can_protect_its_chr_ram(self):
        for text, wanted in (("5000=80", "77"), ("5005=04 5000=80", "00")):
            got = self.run_cmds(nes2(PRG, b"", mapper=446, prg_ram_shift=7, chr_ram_shift=9), writes(text) + ["pw 0123 77", "pr 0123"])
            self.assertEqual(got, [wanted])

    def test_low_rom_of_an_fme7(self):
        got = self.value(446, 4, "5001=40 5003=F0 5000=82 8000=08 A000=05", ["r 6100"])
        self.assertEqual(got, ["45"])
        self.assertEqual(self.value(468, 5, "5701=02 5702=00 5700=00 8000=08 A000=05", ["r 6100"]), ["45"])

    def test_468_keeps_the_nametables_of_an_mmc3(self):
        """A new choice starts the board again, but for them."""
        cmds = ["pw 2000 1", "pw 2400 2", "pw 2800 3", "pr 2000", "pr 2400"]
        for text, wanted in (("5700=00", ["03", "02"]), ("5700=00 A000=01", ["02", "02"]), ("5700=00 A000=01 5700=00", ["02", "02"]),
                             ("5700=00 A000=01 5700=20 5700=00", ["03", "02"])):
            with self.subTest(text=text):
                self.assertEqual(self.value(468, 1, text, cmds), wanted)

    def test_468_registers(self):
        """$5601 closes itself with bit 7. No mirror of any of them is a register."""
        for text, wanted in (("5601=80 5700=40 5601=00", 0), ("5701=01 5700=40", 0x20), ("5711=01 5700=40", 0xFF & 0xE0),
                             ("5701=01 5710=00 5700=40", 0x20)):
            with self.subTest(text=text):
                self.assertEqual(int(self.value(468, 0, "5701=00 " + text if "80" in text else text, READ_PRG[:1])[0], 16), wanted)
        self.assertEqual(self.value(468, 0, "", ["r 5000", "r 5301", "r 5601", "r 5700", "r 5FFF", "r 4FFF"]),
                         ["FF", "80", "80", "FF", "FF", "--"])

    def send(self, port, data, lines):
        """Eight bits to 468's serial chip, highest first, with a look at its answer after each."""
        cmds = []
        for n in range(7, -1, -1):
            bit = data >> n & 1
            cmds += ["w %s %02X" % (port, bit), "w %s %02X" % (port, bit | 2)] + (["r " + port] if lines else [])
        return cmds

    def byte(self, port, command, data, lines=True):
        off = "w %s %02X" % (port, 0x04 if port == "5301" else 0x10)
        return [off] + self.send(port, command, False) + self.send(port, data, lines)

    def answers(self, got):
        bits = "".join("1" if v == "80" else "0" for v in got)
        return [int(bits[n:n + 8], 2) for n in range(0, len(bits), 8)]

    def test_serial_chip(self):
        for submapper, port in ((0, "5301"), (1, "5601")):
            with self.subTest(submapper=submapper):
                cmds = [c for n in range(16) for c in self.byte(port, 0xA0 | n, 0x11 * n ^ 0x5A, False)]
                cmds += [c for n in range(16) for c in self.byte(port, 0x50 | n, 0)]
                # The button leaves its bytes.
                cmds += ["rst 1"] + self.byte(port, 0x53, 0)
                got = self.answers(self.run_cmds(image(468, submapper), cmds))
                self.assertEqual(got, [0x11 * n ^ 0x5A for n in range(16)] + [0x33 ^ 0x5A])
        # The other commands are none, and the chip waits for the next.
        cmds = self.byte("5301", 0xA3, 0x77, False) + ["w 5301 04"] + self.send("5301", 0x93, False) + self.send("5301", 0x53, False)
        self.assertEqual(self.answers(self.run_cmds(image(468), cmds + self.send("5301", 0, True))), [0x77])
        # In submapper 0 it isn't at $5601, and a Nanjing board has its own register at $5301.
        cmds = self.byte("5301", 0xA3, 0x77, False) + ["w 5700 E0"] + self.byte("5301", 0xA3, 0x12, False) + ["w 5700 00"]
        cmds += self.byte("5601", 0xA3, 0x34, False) + self.byte("5301", 0x53, 0)
        self.assertEqual(self.answers(self.run_cmds(image(468), cmds)), [0x77])

    def test_table_of_the_serial_chip(self):
        """What it answers to a write: the number that goes with the 9 bits in its bytes 0 to 2."""
        cmds = []
        for n in range(512):
            for command, value in ((0xA0, n & 0xF0), (0xA1, n & 0x0F), (0xA2, n >> 8 | 0x54)):
                cmds += self.byte("5301", command, value, False)
            cmds += self.byte("5301", 0xA4, 0) + self.byte("5301", 0xA5, 0)
        got = self.answers(self.run_cmds(image(468), cmds))
        table = [got[2 * n] << 8 | got[2 * n + 1] for n in range(512)]
        self.assertEqual((table[0], table[66], table[86], table[253], table[511]), (7, 0, 4, 256, 517))
        self.assertEqual(zlib.crc32(" ".join(map(str, table)).encode()), TABLE_CRC)

    def test_halves_of_the_screen(self):
        """468's Nanjing board, with bit 7 of $5000: both pattern tables come from one half of 8 KiB of CHR RAM, the one
        of the half of the screen that the PPU reads. FCEUmm changes it at two scanlines instead."""
        rom = nes2(PRG, b"", mapper=468, prg_ram_shift=7, chr_ram_shift=7)
        cmds = writes("5700=E0") + ["pw 0010 11", "pw 1010 22"] + writes("5000=80")
        for addr, wanted in (("2000", "11"), ("21FF", "11"), ("2200", "22"), ("23C0", "22"), ("2400", "11"), ("2E00", "22")):
            got = self.run_cmds(rom, cmds + ["pa 0000", "pa " + addr, "pr 0010", "pa " + addr, "pr 1010"])
            self.assertEqual(got, [wanted, wanted], addr)
        self.assertEqual(self.run_cmds(rom, cmds + writes("5000=00") + ["pa 2200", "pr 0010", "pr 1010"]), ["11", "22"])

    def interrupts(self, mapper, submapper, text, waits, off):
        """When the line rises after the last write, and that `off` takes it back."""
        cmds = writes(text)
        for n in waits:
            cmds += ["clk %d" % n, "irq"]
        return "".join(self.run_cmds(image(mapper, submapper), cmds + writes(off)[0].split(";")[1:] + ["irq"]))

    def test_interrupts(self):
        for name, mapper, submapper, text, waits, off, wanted in (
            ("VRC3", 446, 0, "5000=8C 8000=C 9000=F A000=F B000=F C000=02", (3, 1), "D000=00", "010"),
            ("VRC3, 8 bits", 446, 0, "5000=8C 8000=C 9000=F A000=0 B000=0 C000=06", (3, 1), "C000=00", "010"),
            ("VRC3 again", 446, 0, "5000=8C 8000=C 9000=F A000=F B000=F C000=03 D000=00", (1, 1), "D000=00", "010"),
            ("VRC6", 446, 0, "5000=89 F000=FC F001=06", (3, 1), "F002=00", "010"),
            ("VRC6, other lines", 446, 0, "5000=8B F000=FC F002=06", (3, 1), "F001=00", "010"),
            ("VRC7", 446, 0, "5000=8D E008=FC F000=06", (3, 1), "F010=00", "010"),
            ("VRC7 in 468", 468, 4, "5700=10 E010=FC F000=06", (3, 1), "F008=00", "010"),
            ("VRC4", 446, 0, "5000=88 F000=0C F004=0F F008=06", (3, 1), "F00C=00", "010"),
            ("VRC4 by lines", 446, 0, "5000=88 F000=0C F004=0F F008=02", (113 * 3, 113 * 2), "F00C=00", "010"),
            ("H3001", 446, 3, "5000=81 9005=01 9006=04 9004=00 9003=80", (259, 1), "9003=00", "010"),
            ("FME-7", 446, 4, "5000=82 8000=0E A000=06 8000=0F A000=00 8000=0D A000=81", (6, 1), "A000=00", "010"),
            ("LF36", 468, 0, "5700=70 A000=00", (4095, 1), "8000=00", "010"),
        ):
            with self.subTest(name=name):
                self.assertEqual(self.interrupts(mapper, submapper, text, waits, off), wanted)
        rise = ["pa 0000", "clk 8", "pa 1000", "irq"]
        for mapper, submapper, number in ((446, 0, "5000=84"), (446, 1, "5000=8A"), (446, 1, "5000=8E"), (468, 1, "5700=00")):
            got = self.value(mapper, submapper, number + " C000=02 C001=00 E001=00", rise * 3 + writes("E000=00") + ["irq"])
            self.assertEqual("".join(got), "0010", number)

    def test_states(self):
        for mapper, submapper in ((446, 0), (446, 4), (468, 0), (468, 1), (468, 2), (468, 4)):
            with self.subTest(mapper=mapper, submapper=submapper):
                done = subprocess.run([STATECHECK, "roundtrip", self.rom(image(mapper, submapper)), "200", "3"],
                                      capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_info_says_that_they_are_experimental(self):
        for mapper in (446, 468):
            with self.subTest(mapper=mapper):
                facts = dict(parse_info(info_cmd(self.rom(image(mapper))).stdout))
                self.assertEqual(facts["experimental"], "yes")
                self.assertNotEqual(facts["board"], "unknown")


if __name__ == "__main__":
    unittest.main()
