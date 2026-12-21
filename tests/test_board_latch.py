"""Tests for the single-latch boards (`crates/cart/src/board/latch.rt`).

Each row gives a register write and the banks it must select, read off the register diagram
of https://www.nesdev.org/wiki/INES_Mapper_NNN (79 and 146: NINA-003-006; 232's submapper 1:
NES_2.0_submappers). They pin the wiki's text, not a console.
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import nes2, run_cartcheck
import harness
from harness import STATECHECK

PRG_BANKS = 32  # of 16 KiB
CHR_BANKS = 256  # of 4 KiB
LAST = PRG_BANKS - 1
H, V, LOW, HIGH = "horizontal", "vertical", "lower", "upper"


def prg_rom(fill=0xFF):
    """Banks of `fill` (no bus conflict when $FF) whose byte $0100 is the bank's number."""
    out = bytearray()
    for bank in range(PRG_BANKS):
        data = bytearray([fill]) * 16384
        data[0x0100] = bank
        # An idle loop at $8200, clear of the addresses the tests write to.
        data[0x0200:0x0203] = b"\x4C\x00\x82"
        data[0x3FFC:0x3FFE] = b"\x00\x82"
        out += data
    return bytes(out)


def chr_rom():
    return b"".join(bytes([bank]) * 4096 for bank in range(CHR_BANKS))


# mapper: [(writes, 16 KiB bank at $8000, at $C000, 4 KiB CHR at $0000, at $1000, mirroring)]
# `None` for mirroring means the header's.
ROWS = {
    38: [("w 7000 0E", 4, 5, 6, 7, None), ("w 7FFF 01", 2, 3, 0, 1, None), ("w 6FFF FF", 0, 1, 0, 1, None)],
    70: [("w 8000 5C", 5, LAST, 24, 25, None), ("w FFFF F3", 15, LAST, 6, 7, None)],
    72: [
        ("w 8000 85", 5, LAST, 0, 1, None),
        ("w 8000 4B", 0, LAST, 22, 23, None),
        ("w 8000 C3", 3, LAST, 6, 7, None),
        # Bit 7 stays high: no edge, so no second load until it has been low.
        ("w 8000 85;w 8000 86", 5, LAST, 0, 1, None),
        ("w 8000 85;w 8000 06;w 8000 86", 6, LAST, 0, 1, None),
        ("w 8000 85;w 8000 49;w 8000 09", 5, LAST, 18, 19, None),
    ],
    79: [("w 4100 0D", 2, 3, 10, 11, None), ("w 5FFF 07", 0, 1, 14, 15, None),
         ("w 4200 0F", 0, 1, 0, 1, None), ("w 8000 0F", 0, 1, 0, 1, None)],
    146: [("w 4100 0D", 2, 3, 10, 11, None)],
    86: [("w 6000 21", 4, 5, 2, 3, None), ("w 6FFF 72", 6, 7, 12, 13, None),
         ("w 7000 FF", 0, 1, 0, 1, None), ("w E000 31", 6, 7, 2, 3, None)],
    87: [("w 6000 01", 0, 1, 4, 5, None), ("w 7FFF 02", 0, 1, 2, 3, None), ("w 6000 03", 0, 1, 6, 7, None)],
    89: [("w 8000 D2", 5, LAST, 20, 21, LOW), ("w 8000 2F", 2, LAST, 14, 15, HIGH)],
    92: [("w 8000 85", 0, 5, 0, 1, None), ("w 8000 8F;w 8000 4B", 0, 15, 22, 23, None)],
    94: [("w 8000 14", 5, LAST, 0, 1, None), ("w 8000 FF", 7, LAST, 0, 1, None)],
    97: [("w 8000 05", LAST, 5, 0, 1, H), ("w BFFF 92", LAST, 18, 0, 1, V), ("w C000 9F", LAST, 0, 0, 1, H)],
    101: [("w 6000 01", 0, 1, 2, 3, None), ("w 7FFF 06", 0, 1, 12, 13, None)],
    107: [("w 8000 07", 6, 7, 14, 15, None)],
    113: [("w 4100 6B", 10, 11, 22, 23, H), ("w 5F00 95", 4, 5, 10, 11, V)],
    133: [("w 4100 06", 2, 3, 4, 5, None), ("w 4100 FB", 0, 1, 6, 7, None)],
    140: [("w 6000 2B", 4, 5, 22, 23, None), ("w 7FFF F1", 6, 7, 2, 3, None)],
    144: [("w 8000 53", 6, 7, 10, 11, None)],
    145: [("w 4100 80", 0, 1, 2, 3, None), ("w 4100 7F", 0, 1, 0, 1, None)],
    148: [("w 8000 0D", 2, 3, 10, 11, None)],
    149: [("w 8000 80", 0, 1, 2, 3, None)],
    152: [("w 8000 5C", 5, LAST, 24, 25, LOW), ("w 8000 A3", 2, LAST, 6, 7, HIGH)],
    184: [("w 6000 53", 0, 1, 3, 5, None), ("w 7FFF 06", 0, 1, 6, 4, None)],
    232: [("w 8000 10;w C000 02", 10, 11, 0, 1, None), ("w BFFF 08;w FFFF 01", 5, 7, 0, 1, None)],
    240: [("w 4800 5B", 10, 11, 22, 23, None), ("w 4100 F1", 30, 31, 2, 3, None)],
    241: [("w 8000 06", 12, 13, 0, 1, None)],
}
CONFLICTS = (70, 72, 89, 92, 94, 148, 149, 152)


class LatchBoardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def rom(self, image):
        path = os.path.join(self.dir.name, "latch.nes")
        with open(path, "wb") as out:
            out.write(image)
        return path

    def run_cmds(self, image, commands):
        done = run_cartcheck(self.rom(image), "\n".join(commands) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").split()

    def mirroring(self, image, before):
        """Which arrangement the board shows, by writing two pages and reading all four."""
        got = self.run_cmds(image, before + [
            "pw 2000 01", "pw 2400 02", "pw 2800 03", "pw 2C00 04",
            "pr 2000", "pr 2400", "pr 2800", "pr 2C00",
            "pw 2000 05", "pr 2C00"])
        shown = tuple(got[-5:])
        return {
            ("02", "02", "04", "04", "04"): H,
            ("03", "04", "03", "04", "04"): V,
            ("04", "04", "04", "04", "05"): "single",
        }[shown]

    def test_banks(self):
        chars = chr_rom()
        for mapper, rows in ROWS.items():
            image = nes2(prg_rom(), chr_data=chars, mapper=mapper)
            for writes, low, high, chr_low, chr_high, _ in rows:
                with self.subTest(mapper=mapper, writes=writes):
                    got = self.run_cmds(image, writes.split(";") + ["r 8100", "r C100", "pr 0000", "pr 1FFF"])
                    self.assertEqual(got, ["%02X" % v for v in (low, high, chr_low, chr_high)])

    def test_mirroring(self):
        for mapper, rows in ROWS.items():
            for header, name in ((0, H), (1, V)):
                image = nes2(prg_rom(), mapper=mapper, chr_ram_shift=7, mirroring=header)
                for writes, _, _, _, _, wanted in rows:
                    with self.subTest(mapper=mapper, header=name, writes=writes):
                        wanted_name = {None: name, LOW: "single", HIGH: "single"}.get(wanted, wanted)
                        self.assertEqual(self.mirroring(image, writes.split(";")), wanted_name)

    def test_single_screen_pages(self):
        for mapper, low, high in ((89, "00", "08"), (152, "00", "80")):
            with self.subTest(mapper=mapper):
                image = nes2(prg_rom(), chr_data=chr_rom(), mapper=mapper)
                got = self.run_cmds(image, [
                    "w 8000 " + low, "pw 2000 11", "w 8000 " + high, "pw 2000 22", "pr 2C00",
                    "w 8000 " + low, "pr 2C00"])
                self.assertEqual(got, ["22", "11"])

    def test_bus_conflicts(self):
        # Every ROM byte is 0, so a board with conflicts latches 0 whatever is written.
        for mapper in CONFLICTS:
            with self.subTest(mapper=mapper):
                image = nes2(prg_rom(0), chr_data=chr_rom(), mapper=mapper)
                got = self.run_cmds(image, ["w 8000 FF", "r 8100", "pr 0000"])
                self.assertEqual(got, ["00", "00"])
        for mapper in (97, 107, 241):
            with self.subTest(mapper=mapper, conflicts=False):
                image = nes2(prg_rom(0), chr_data=chr_rom(), mapper=mapper)
                got = self.run_cmds(image, ["w 9000 FF", "r C100"])
                self.assertEqual(got, ["1F"])

    def test_death_race_conflict(self):
        # Mapper 144: only the ROM's bit 0 always wins. ROM $01, write $52 -> $01.
        image = nes2(prg_rom(0x01), chr_data=chr_rom(), mapper=144)
        self.assertEqual(self.run_cmds(image, ["w 8000 52", "r 8100", "pr 0000"]), ["02", "00"])
        # ROM $FF, write $52 -> $53.
        image = nes2(prg_rom(0xFF), chr_data=chr_rom(), mapper=144)
        self.assertEqual(self.run_cmds(image, ["w 8000 52", "r 8100", "pr 0000"]), ["06", "0A"])

    def test_aladdin_swaps_the_block_bits(self):
        image = nes2(prg_rom(), mapper=232, submapper=1, chr_ram_shift=7)
        self.assertEqual(self.run_cmds(image, ["w 8000 08", "r 8100", "r C100"]), ["08", "0B"])
        self.assertEqual(self.run_cmds(image, ["w 8000 10", "r 8100", "r C100"]), ["04", "07"])

    def test_mapper_93_switches_its_chr_ram_off(self):
        image = nes2(prg_rom(), mapper=93, chr_ram_shift=7)
        got = self.run_cmds(image, [
            "w 8000 51", "r 8100", "r C100", "pw 0123 AA", "pr 0123",
            "w 8000 20", "r 8100", "pw 0123 BB", "pr 0123", "w 8000 01", "pr 0123"])
        self.assertEqual(got, ["05", "1F", "AA", "02", "23", "AA"])

    def test_mapper_185_selects_its_chr_rom(self):
        # Submapper 4 + N: the ROM answers when bits 1 and 0 of the latch hold N, else the bus
        # keeps the address's low byte, with D0 pulled up. The latch switches no bank.
        chars = b"".join(bytes([0x40 + n]) * 1024 for n in range(8))
        for right in range(4):
            image = nes2(prg_rom(), mapper=185, submapper=4 + right, chr_data=chars)
            for value in range(4):
                for high in (0x00, 0x30):
                    got = self.run_cmds(image, ["w 8000 %02X" % (high | value), "pr 0000", "pr 1F20"])
                    self.assertEqual(got, ["40", "47"] if value == right else ["01", "21"])
        # Bus conflicts: the ROM byte 1 under a written 3.
        image = nes2(prg_rom(0x01), mapper=185, submapper=5, chr_data=chars)
        self.assertEqual(self.run_cmds(image, ["w 8000 03", "pr 0400"]), ["41"])

    def test_mapper_185_without_a_submapper(self):
        chars = b"".join(bytes([0x40 + n]) * 1024 for n in range(8))
        for submapper in (0, 1, 15):
            image = nes2(prg_rom(), mapper=185, submapper=submapper, chr_data=chars)
            # The first value latched is taken for a wrong one, by its low two bits, for good.
            got = self.run_cmds(image, ["pr 0004", "w 8000 20", "pr 0004", "w 8000 22", "pr 0004", "w 8000 11", "pr 1000",
                                        "w 8000 F0", "pr 0004"])
            self.assertEqual(got, ["40", "05", "40", "44", "05"])

    def test_mapper_77(self):
        # 2 KiB of CHR ROM and 6 KiB of RAM after it, which an iNES header can't declare, and
        # four separate nametables, which it can. https://www.nesdev.org/wiki/INES_Mapper_077
        chr_data = b"".join(bytes([bank]) * 2048 for bank in range(16))
        image = harness.ines(prg_rom(), chr_data, mapper=77, flags6=8)
        got = self.run_cmds(image, ["w 8000 93", "r 8100", "r C100", "pr 0000", "pr 07FF", "pw 0000 55", "pr 0000",
                                    "pw 0800 66", "pw 1FFF 77", "w 8000 20", "pr 0000", "pr 0800", "pr 1FFF"])
        self.assertEqual(got, ["06", "07", "09", "09", "09", "02", "66", "77"])
        writes = [f"pw {0x2000 + 0x400 * n:04X} {n + 1:02X}" for n in range(4)]
        reads = [f"pr {0x2000 + 0x400 * n:04X}" for n in range(4)]
        self.assertEqual(self.run_cmds(image, writes + reads), ["01", "02", "03", "04"])

    def test_mapper_96(self):
        # PPU A9 and A8 choose the lower 4 KiB as the bus turns to $2000-$2FFF; the upper is
        # the outer bank's last. https://www.nesdev.org/wiki/INES_Mapper_096
        image = harness.ines(prg_rom(), b"", mapper=96)
        cmds = []
        for bank in range(8):
            cmds += [f"w 8000 {bank & 4:02X}", f"pa {0x2000 + (bank & 3) * 0x100:04X}", f"pw 0000 {bank + 0x10:02X}"]
        cmds += ["w 8000 02", "r 8100", "pa 2100", "pr 0000", "pr 0000", "pr 1000"]
        # A move within the nametables, or to $3000, latches nothing.
        cmds += ["pa 2200", "pa 2100", "pr 0000", "pa 3300", "pr 0000", "pa 2FFF", "pr 0000"]
        cmds += ["w 8000 07", "r C100", "pr 0000", "pa 2400", "pr 0000", "pr 1000"]
        self.assertEqual(self.run_cmds(image, cmds),
                         ["04", "11", "11", "13", "12", "12", "13", "07", "17", "14", "17"])

    def test_prg_ram(self):
        for mapper in ROWS:
            with self.subTest(mapper=mapper):
                image = nes2(prg_rom(), chr_data=chr_rom(), mapper=mapper, prg_ram_shift=7)
                got = self.run_cmds(image, ["w 6123 42", "r 6123"])
                has_ram = mapper not in (38, 86, 87, 101, 140, 184)
                self.assertEqual(got, ["42" if has_ram else "--"])

    def test_state_round_trip(self):
        for mapper in list(ROWS) + [93, 185]:
            with self.subTest(mapper=mapper):
                path = self.rom(nes2(prg_rom(), chr_data=chr_rom(), mapper=mapper))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
