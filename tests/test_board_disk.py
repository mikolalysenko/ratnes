"""Tests for the disk system's games on cartridges (`crates/cart/src/board/disk.rt`, `disk_write.rt`).

Each row gives register writes and what they must select, worked out from the bank and register
tables of the wiki pages listed in `disk.rt`. They pin the wiki's text, not a console.
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import nes2, run_cartcheck
from harness import STATECHECK, ines

H, V, HEADER = "horizontal", "vertical", None
ONE = "one nametable"
RAM, OPEN = "00", "--"


def prg_rom(banks):
    """2 KiB pages in which every byte is 128 plus the page's number, but for an idle loop at the
    end: PRG RAM, which starts at 0, looks like none of them."""
    loop = b"\x4C\xF0\xFF" + b"\xEA" * 9 + b"\xF0\xFF" + b"\xEA" * 2
    return b"".join(bytes([0x80 | page & 0x7F]) * 2032 + loop for page in range(4 * banks))


def chr_rom(banks):
    """8 KiB banks in which every byte is the number of its 1 KiB page."""
    return b"".join(bytes([page]) * 1024 for page in range(8 * banks))


def rom(*pages):
    return ["%02X" % (0x80 | page) for page in pages]


def show(window):
    """The four 2 KiB pages of an 8 KiB window: a bank's number, RAM, an open bus, or a list."""
    if isinstance(window, int):
        return rom(*range(4 * window, 4 * window + 4))
    return window if isinstance(window, list) else [window] * 4


# (mapper, submapper, 8 KiB banks of PRG ROM, 8 KiB banks of CHR ROM, writes,
#  windows at $6000, $8000, $A000, $C000 and $E000, 1 KiB CHR pages or an 8 KiB bank, mirroring)
LAST = [12, 13, 14, 15]
ROWS = [
    (40, 0, 8, 1, "", [6, 4, 5, 0, 7], 0, HEADER),
    (40, 0, 8, 1, "w FFFF 03;w C07F FF", [6, 4, 5, 3, 7], 0, HEADER),
    (40, 1, 16, 4, "w E000 06", [6, 4, 5, 6, 7], 0, V),
    (40, 1, 16, 4, "w E000 06;w C007 00", [6, 4, 5, 6, 7], 3, H),
    (40, 1, 16, 4, "w C02A 00", [6, 10, 11, 10, 11], 1, V),
    (40, 1, 16, 4, "w DFFD 00", [6, 12, 13, 14, 15], 2, H),
    (40, 1, 16, 4, "w C058 00", [6, 12, 13, 14, 15], 0, V),
    (42, 0, 16, 16, "w E000 F5;w 8000 F9;w E001 08", [5] + LAST, 9, H),
    (42, 0, 16, 16, "w FFFC 05;w 9FFC 03;w FFFD F7", [5] + LAST, 3, V),
    (42, 0, 16, 16, "w A000 05;w 8001 07;w E003 03", [0] + LAST, 0, V),
    (43, 0, 10, 1, "", [2, 1, 0, 4, 9], 0, HEADER),
    (50, 0, 16, 1, "", [15, 8, 9, 0, 11], 0, HEADER),
    (50, 0, 16, 1, "w 5EFF 09", [15, 8, 9, 12, 11], 0, HEADER),
    (50, 0, 16, 1, "w 4020 F2", [15, 8, 9, 1, 11], 0, HEADER),
    (50, 0, 16, 1, "w 4020 04;w 4120 0F;w 4000 0F;w 6020 0F", [15, 8, 9, 2, 11], 0, HEADER),
    # 56: a write to $F000 fills the register chosen before and, by its address, one more.
    (56, 0, 32, 16, "", [RAM, 16, 16, 16, 31], [0] * 8, H),
    (56, 0, 32, 16, "w E000 01;w F000 05;w E000 02;w F001 16;w EFFF F3;w F3FE 07",
     [RAM, 5, 22, 7, 31], [0] * 8, H),
    (56, 0, 32, 16, "w E000 04;w F003 00;w F800 01", [RAM, 16, 16, 16, 15], [0] * 8, V),
    (56, 0, 32, 16, "w E000 06;w FC00 FF;w FC03 12;w FFFD 34;w FC07 56", [RAM, 16, 16, 16, 31],
     [127, 0, 0, 18, 0, 52, 0, 86], H),
    # 103: banks 12 to 15 except where its RAM is.
    (103, 0, 16, 0, "w 8FFF F5;w E000 08", [RAM, 12, rom(52, 53, 54) + [RAM], [RAM] * 3 + rom(59), 15], 0, H),
    (103, 0, 16, 0, "w 8000 05;w F000 10", [5] + LAST, 0, V),
    (106, 0, 32, 16, "", [RAM, 31, 31, 31, 31], [0, 1] * 2 + [0] * 4, V),
    (106, 0, 32, 16, "w 8008 F3;w 8009 03;w FFFA F4;w 800B 06;w 800C 01", [RAM, 19, 3, 20, 22],
     [0, 1] * 2 + [0] * 4, H),
    (106, 0, 32, 16, "w 8000 13;w 8001 14;w 8002 FF;w 8003 22;w 8004 13;w 8005 14;w 8006 7F;w 8007 80",
     [RAM, 31, 31, 31, 31], [18, 21, 126, 35, 19, 20, 127, 0], V),
    (108, 1, 16, 0, "w F000 05;w E000 03;w 8000 07", [5] + LAST, 0, HEADER),
    (108, 2, 16, 4, "w E000 03;w DFFF 01", [3] + LAST, 3, HEADER),
    (108, 3, 16, 0, "w 8000 07", [7] + LAST, 0, HEADER),
    (108, 4, 16, 2, "w 8000 01", [15] + LAST, 1, HEADER),
    (120, 0, 12, 0, "w 41FF FD", [5, 8, 9, 10, 11], 0, HEADER),
    (120, 0, 12, 0, "w 5F00 05;w 4000 03;w 4200 03;w 8100 03", [5, 8, 9, 10, 11], 0, HEADER),
    (125, 0, 16, 0, "w 6000 F9;w 8000 03", [9, 12, 13, RAM, 15], 0, HEADER),
    (142, 0, 16, 0, "w E000 01;w F000 F5;w E000 02;w F000 06;w E000 03;w F000 07;w E000 04;w FFFF 08",
     [8, 5, 6, 7, 15], 0, HEADER),
    (142, 0, 16, 0, "w E000 06;w F000 05", [0, 0, 0, 0, 15], 0, HEADER),
    (302, 0, 16, 0, "w B000 F1;w B001 F2;w B002 04;w C000 05;w CFFE 06;w D000 07;w D002 08;w E000 09;w E003 01",
     [rom(7, 8, 9, 16), rom(33, 4, 5, 6), 13, 14, 15], 0, H),
    (302, 0, 16, 0, "w 9FFF 01;w A000 00;w F000 05", [rom(0) * 4, rom(0) * 4, 13, 14, 15], 0, V),
    # 303's bank is A6, A3 and A2, and waits for $5100.
    (303, 0, 16, 0, "", [RAM, 0, 1, 4, 5], 0, V),
    (303, 0, 16, 0, "w 4A4C 00", [RAM, 0, 1, 4, 5], 0, V),
    (303, 0, 16, 0, "w 4AFF 00;w 51FF 00", [RAM, 14, 15, 4, 5], 0, V),
    (303, 0, 16, 0, "w 4A48 00;w 5100 00;w 4A04 00;w 4025 08", [RAM, 12, 13, 4, 5], 0, H),
    (303, 0, 16, 0, "w 4A44 00;w 4B00 00;w 5000 00;w 5200 00;w 5100 00;w 4025 F7", [RAM, 10, 11, 4, 5], 0, V),
    (304, 0, 8, 1, "", [4, 0, 1, 2, 3], 0, HEADER),
    (304, 0, 8, 1, "w 4027 FF", [5, 0, 1, 2, 3], 0, HEADER),
    (304, 0, 4, 1, "w 4027 01", [1, 0, 1, 2, 3], 0, HEADER),
    (305, 0, 16, 0, "w 8000 11;w 8FFF 12;w F7FF 13;w 9800 34",
     [rom(17, 18, 19, 52)] + [rom(*range(n, n - 4, -1)) for n in (15, 11, 7, 3)], 0, HEADER),
    (306, 0, 16, 0, "w D94B 00", [2] + LAST, 0, HEADER),
    (306, 0, 16, 0, "w D91F 00", [11] + LAST, 0, HEADER),
    (306, 0, 16, 0, "w D957 00", [5] + LAST, 0, HEADER),
    (306, 0, 16, 0, "w D94B 00;w D902 00;w C903 00;w 5903 00", [2] + LAST, 0, HEADER),
    (306, 0, 16, 0, "w D973 00", [11] + LAST, 0, HEADER),
    # 549: the address picks the bank, not the byte. Banks 8 to 11 are only at $8000-$FFFF.
    (549, 0, 16, 0, "", [0, 8, 9, 10, 11], 0, HEADER),
    (549, 0, 16, 0, "w 8014 00", [5, 8, 9, 10, 11], 0, HEADER),
    (549, 0, 16, 0, "w FFDC 03", [7, 8, 9, 10, 11], 0, HEADER),
    (549, 0, 16, 0, "w 8020 00", [12, 8, 9, 10, 11], 0, HEADER),
    (549, 0, 16, 0, "w A02F 00", [15, 8, 9, 10, 11], 0, HEADER),
    (549, 0, 16, 0, "w C038 00", [14, 8, 9, 10, 11], 0, HEADER),
    (549, 0, 16, 0, "w 8008 00;w 7FFC 00;w 5010 00", [2, 8, 9, 10, 11], 0, HEADER),
    (307, 0, 16, 0, "w 8000 06;w 8001 05;w 9FFE 07;w 9FFF 09;w A001 03",
     [[RAM] * 2 + rom(30, 31), 5, rom(56, 57) + [RAM] * 2, 9, 15], 0, ONE),
    (307, 0, 16, 0, "w 8000 03;w 8001 01;w 8000 05;w 8001 01",
     [[RAM] * 2 + rom(30, 31), 0, rom(56, 57) + [RAM] * 2, 0, 15], 0, H),
    (307, 0, 16, 0, "w 8000 04;w 8001 FF;w 8000 05;w 8001 01",
     [[RAM] * 2 + rom(30, 31), 0, rom(56, 57) + [RAM] * 2, 0, 15], 0, V),
    (309, 0, 16, 0, "w 8000 F5;w E000 08;w A000 00;w C000 03", [RAM, 5, 13, 14, 15], 0, H),
    (312, 0, 16, 0, "w 6000 FD;w 8000 01", [OPEN, 10, 11, 14, 15], 0, H),
    (312, 0, 16, 0, "w 7FFF 02;w FFFF FE", [OPEN, 4, 5, 14, 15], 0, V),
    (346, 0, 8, 0, "", [RAM, 4, 5, 6, 7], 0, HEADER),
    (346, 0, 8, 0, "w E0A0 00", [RAM, 0, 1, 2, 3], 0, HEADER),
    (346, 0, 8, 0, "w E0A0 00;w EE36 00", [RAM, 4, 5, 6, 7], 0, HEADER),
    (347, 0, 16, 0, "w 800D 00;w 9FF6 FF",
     [[RAM] * 2 + rom(42, 43), 12, rom(52, 53, 54) + [RAM], rom(12, 13) + [RAM] + rom(59), 15], 0, H),
    (357, 0, 64, 0, "", [2, 1, 0, 4, 10], 0, V),
    (357, 0, 64, 0, "w 4022 04;w 4120 01;w 8000 07", [0, 1, 0, 6, 8], 0, V),
    (368, 0, 16, 1, "", [2, 1, 0, 4, 8], 0, HEADER),
    (368, 0, 16, 1, "w C022 05;w 4120 01", [2, 1, 0, 4, 8], 0, HEADER),
    (415, 0, 16, 0, "w 8000 15", [5] + LAST, 0, H),
    (415, 0, 16, 0, "w FFFF EA", [10] + LAST, 0, V),
    (416, 0, 16, 4, "w 4020 05", [7, 0, 1, 6, 3], 0, V),
    (416, 0, 16, 4, "w 8000 06;w 4020 02", [7, 0, 1, 1, 3], 3, H),
    (416, 0, 16, 4, "w 8000 08;w 4020 05;w 8000 00", [7, 0, 1, 0, 3], 0, V),
    (416, 0, 16, 4, "w 8000 28", [7, 10, 10, 10, 10], 0, V),
    (416, 0, 16, 4, "w 8000 4A", [7, 8, 9, 8, 9], 1, V),
    (416, 0, 16, 4, "w 8000 8C", [7, 12, 13, 14, 15], 2, H),
    (522, 0, 16, 0, "w 8000 06;w 8001 05;w 8000 07;w 9FFF 06;w 8000 05;w 8001 03", [14, 5, 6, RAM, 15], 0, HEADER),
    (535, 0, 16, 0, "w F000 05", [5, 12, rom(52, 53, 54) + [RAM], [RAM] * 3 + rom(59), 15], 0, HEADER),
    (539, 0, 16, 0, "w A000 F5;w FFFF 08;w A001 03;w FFFE 00", [13, 12, 5, [RAM] * 3 + rom(59), 15], 0, H),
    (548, 0, 16, 0, "", [RAM, 14, 15, 6, 7], 0, HEADER),
    (548, 0, 16, 0, "w 4800 00", [RAM, 14, 15, 6, 7], 0, HEADER),
    (548, 0, 16, 0, "w 4FFF 00;w 57FF 00", [RAM, 4, 5, 6, 7], 0, HEADER),
    (548, 0, 16, 0, "w 4828 00;w 5000 00;w 4800 00;w 5800 00", [RAM, 6, 7, 6, 7], 0, HEADER),
    (554, 0, 16, 16, "w CAB6 00", [0, 10, 11, 6, 7], 0, HEADER),
]
# 43, 357 and 368: the bank at $C000 for each number.
ROWS += [(43, 0, 10, 1, "w 4022 %02X" % n, [2, 1, 0, bank, 9], 0, HEADER)
         for n, bank in enumerate((4, 3, 4, 4, 4, 7, 5, 6))]
ROWS += [row for n, bank in enumerate((4, 3, 5, 3, 6, 3, 7, 3)) for row in (
    (357, 0, 64, 0, "w 4022 %02X" % n, [2, 1, 0, bank, 10], 0, V),
    (368, 0, 16, 1, "w 4E22 %02X" % (0xF8 | n), [2, 1, 0, bank, 8], 0, HEADER))]
# 538's table.
ROWS += [(538, 0, 16, 0, "w C000 %02X;w E000 00;w 8000 00" % n, [six, eight, 13, 14, 15], 0, HEADER)
         for n, (six, eight) in enumerate(zip((1, 1, 3, 3, 5, 5, 7, 7, 9, 9, 11, 11, 13, 13, 15, 15),
                                              (0, 10, 2, 10, 4, 10, 6, 10, 8, 8, 10, 10, 12, 12, 14, 14)))]
# RAM covers only part of some pages of 347 and 539: `test_ram_windows` looks closer.
READ_AT = ["r %04X" % (page + 0x0110) for page in range(0x6000, 0x10000, 0x0800)]


def board_image(mapper, submapper, prg, chr_banks, header=0, **more):
    size = 8 if mapper == 103 else 7
    return nes2(prg_rom(prg), chr_rom(chr_banks), mapper=mapper, submapper=submapper, mirroring=header,
                prg_ram_shift=size, chr_ram_shift=0 if chr_banks else 7, **more)


class DiskBoard(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def rom(self, image):
        path = os.path.join(self.dir.name, "disk.nes")
        with open(path, "wb") as out:
            out.write(image)
        return path

    def run_cmds(self, image, commands):
        done = run_cartcheck(self.rom(image), "\n".join(commands) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").split()

    def test_prg_banks(self):
        for mapper, submapper, prg, chr_banks, writes, windows, _, _ in ROWS:
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                got = self.run_cmds(board_image(mapper, submapper, prg, chr_banks),
                                    [w for w in writes.split(";") if w] + READ_AT)
                wanted = [byte for window in windows for byte in show(window)]
                self.assertEqual(got, wanted)

    def test_347_splits_a_bank(self):
        # The first 3 KiB at $C000, the last at $6C00.
        got = self.run_cmds(board_image(347, 0, 16, 0), ["w 9006 00", "r 6BFF", "r 6C00", "r 6FEF", "r CBFF", "r CC00"])
        self.assertEqual(got, [RAM] + rom(13, 13, 13) + [RAM])

    def test_chr_banks(self):
        reads = ["pr %04X" % (page + 0x0123) for page in range(0, 0x2000, 0x0400)]
        for mapper, submapper, prg, chr_banks, writes, _, pages, _ in ROWS:
            if not chr_banks:
                continue
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                got = self.run_cmds(board_image(mapper, submapper, prg, chr_banks),
                                    [w for w in writes.split(";") if w] + reads)
                wanted = pages if isinstance(pages, list) else list(range(8 * pages, 8 * pages + 8))
                self.assertEqual([int(v, 16) for v in got], wanted)

    def test_mirroring(self):
        marks = ["pw 2000 11", "pw 2400 22", "pw 2800 33", "pw 2C00 44"]
        seen = {("33", "44", "33", "44"): V, ("22", "22", "44", "44"): H, ("44",) * 4: ONE}
        for mapper, submapper, prg, chr_banks, writes, _, _, wanted in ROWS:
            for header, name in ((0, H), (1, V)):
                with self.subTest(mapper=mapper, submapper=submapper, writes=writes, header=name):
                    got = self.run_cmds(board_image(mapper, submapper, prg, chr_banks, header),
                                        [w for w in writes.split(";") if w] + marks
                                        + ["pr 2000", "pr 2400", "pr 2800", "pr 2C00"])
                    self.assertEqual(seen[tuple(got)], wanted or name)

    def test_below_6000(self):
        for mapper, prg, wanted in ((43, 10, rom(32, 32)), (357, 64, rom(32, 33)), (40, 8, [OPEN] * 2),
                                    (103, 16, [OPEN] * 2), (302, 16, [OPEN] * 2)):
            with self.subTest(mapper=mapper):
                got = self.run_cmds(board_image(mapper, 0, prg, 0), ["r 4FFF", "r 5123", "r 5923"])
                self.assertEqual(got, [OPEN] + wanted)

    def ram_places(self, mapper, prg):
        """The 256-byte pages of $6000-$DFFF that keep a number of their own: none of the ROM's
        bytes is below 128, and a page whose RAM another one shares would show the other's."""
        pages = range(0x60, 0xE0)
        writes = ["w %02X40 %02X" % (page, page - 0x60) for page in pages]
        got = self.run_cmds(board_image(mapper, 0, prg, 0), writes + ["r %02X40" % page for page in pages])
        return {page for page, byte in zip(pages, got) if byte == "%02X" % (page - 0x60)}

    def test_ram_windows(self):
        """Where RAM answers, and that no two places share a byte of it."""
        span = lambda first, last: set(range(first, last + 1))
        six = span(0x60, 0x7F)
        for mapper, prg, wanted in (
            (303, 16, six), (56, 32, six), (106, 32, six), (309, 16, six), (346, 8, six), (548, 16, six),
            (125, 16, span(0xC0, 0xDF)), (522, 16, span(0xC0, 0xDF)),
            (307, 16, span(0x60, 0x6F) | span(0xB0, 0xBF)), (535, 16, span(0xB8, 0xD7)),
            (347, 16, span(0x60, 0x6B) | span(0xB8, 0xBF) | span(0xCC, 0xD7)),
            (539, 16, {0x60, 0x62, 0x64, 0x65, 0x82, 0xDF} | span(0xC0, 0xD1)),
            (40, 8, set()), (42, 16, set()), (142, 16, set()), (302, 16, set()), (312, 16, set()),
        ):
            with self.subTest(mapper=mapper):
                self.assertEqual(self.ram_places(mapper, prg), wanted)

    def test_103_switches_its_ram_off_for_reads_only(self):
        # Two RAMs of 8 KiB, which an iNES 1.0 header cannot say.
        old = bytearray(ines(prg_rom(16), mapper=103))
        for image in (board_image(103, 0, 16, 0), bytes(old)):
            commands = ["w F000 10", "w 6123 A1", "w C123 A2", "w 7FFF A3", "w B800 A4", "r 6123", "r C123",
                        "w F000 EF", "r 6123", "r C123", "r 7FFF", "r B800", "r D7FF", "r D800"]
            self.assertEqual(self.run_cmds(image, commands),
                             rom(0, 56) + ["A1", "A2", "A3", "A4", "00"] + rom(59))

    def test_108_without_a_submapper(self):
        """As the page tells them apart: by CHR RAM and the mirroring, or by the size of CHR ROM."""
        for chr_banks, vertical, writes, six, page in (
            (0, False, "w 8000 05;w F000 06", 6, None), (0, True, "w F000 06;w 8000 05", 5, None),
            (4, True, "w E000 03;w 8000 02", 3, 24), (2, True, "w E000 00;w 8000 01", 15, 8),
        ):
            image = ines(prg_rom(16), chr_rom(chr_banks), mapper=108)
            image = image[:6] + bytes([image[6] & 0xFE | vertical]) + image[7:]
            with self.subTest(chr_banks=chr_banks, vertical=vertical):
                got = self.run_cmds(image, writes.split(";") + ["r 6123", "pr 0123"])
                self.assertEqual(got[0], rom(4 * six)[0])
                if page is not None:
                    self.assertEqual(int(got[1], 16), page)

    def test_554_banks_by_reads(self):
        image = board_image(554, 0, 16, 16)
        for addr, bank in ((0xCAB6, 13), (0xCAD6, 5), (0xCAC2, 0), (0xEBE2, 8), (0xEE32, 12), (0xFFFC, 15),
                           (0xCAB5, None), (0xCAD7, None), (0xEBE3, None), (0xFFFD, None)):
            with self.subTest(addr=hex(addr)):
                before = ["r CABA", "r %04X" % addr, "r 6123", "pr 0123"]
                got = self.run_cmds(image, before)[2:]
                bank = 14 if bank is None else bank
                self.assertEqual((got[0], int(got[1], 16)), (rom(4 * bank)[0], 8 * bank))

    def test_registers_that_can_be_read(self):
        for mapper, prg, commands, wanted in (
            (303, 16, "r 4030;w 4020 02;w 4021 00;clk 2;r 4030;clk 1;r 4030;r 4030;r 4020;r 4031", "00 00 01 00 -- --"),
            (304, 8, "r 4041;r 4042;r 4055;r 4056", "-- FF FF --"),
            (368, 16, "r 4122;w 4122 FF;r 4122;w 4F22 24;r 4322;r 4120;r 4022;w 4122 CA;r 4122", "8A BF AE -- -- 8A"),
            (43, 10, "r 4122", "--"), (357, 64, "r 4122", "--"),
        ):
            with self.subTest(mapper=mapper):
                self.assertEqual(self.run_cmds(board_image(mapper, 0, prg, 1), commands.split(";")), wanted.split())

    def test_counters(self):
        """Commands with a counter's length in them, and the state of /IRQ at every `irq`."""
        for mapper, submapper, prg, commands, wanted in (
            # 4,096 cycles, then another 4,096 in which it holds; both, again.
            (40, 0, 8, "clk 5000;irq;w A000 00;clk 4095;irq;clk 1;irq;clk 4095;irq;clk 1;irq;clk 4096;irq", "001101"),
            (40, 1, 16, "w BFFF 00;clk 4096;irq;w 9FFF 00;irq;clk 5000;irq;w A000 00;clk 4095;irq;clk 1;irq", "10001"),
            (50, 0, 16, "clk 5000;irq;w 4120 01;clk 4095;irq;clk 1;irq;clk 4096;irq;clk 4096;irq;w 4120 FE;irq", "001010"),
            # Writing 1 again changes nothing.
            (50, 0, 16, "w 4120 01;clk 4000;w 5FFF 01;clk 95;irq;clk 1;irq", "01"),
            (42, 0, 16, "clk 30000;irq;w E002 02;clk 24575;irq;clk 1;irq;clk 8191;irq;clk 1;irq;clk 24576;irq;w E002 FD;irq",
             "0011010"),
            (43, 0, 10, "clk 5000;irq;w 4122 01;clk 4095;irq;clk 1;irq;clk 9000;irq;w 4122 00;irq;clk 5000;irq", "001100"),
            (43, 0, 10, "w 8122 01;clk 4096;irq;w 8122 00;irq;w 8122 01;clk 4095;irq;clk 1;irq", "1001"),
            (357, 0, 64, "w 4122 01;clk 4095;irq;clk 1;irq;w 4122 00;irq", "010"),
            (368, 0, 16, "w 4122 01;clk 4095;irq;clk 1;irq;w 4122 34;irq", "010"),
            (416, 0, 16, "w 4120 01;clk 4095;irq;clk 1;irq;w 4120 00;irq", "010"),
            (416, 0, 16, "w 8000 08;w 4120 01;clk 4096;irq;w 8000 00;w 4120 01;clk 4096;irq", "01"),
            # The disk system's timer: once, and one cycle after it gets to 0.
            (303, 0, 16, "clk 9000;irq;w 4020 05;clk 9000;irq;w 4021 01;clk 261;irq;clk 1;irq;clk 9000;irq;w 4021 01;irq", "000111"),
            # The page quotes 5,750 and 7,560 from another emulator.
            (304, 0, 8, "clk 6000;irq;w 4068 01;clk 5749;irq;clk 1;irq;w 4068 00;irq", "0010"),
            (535, 0, 16, "clk 8000;irq;w E000 02;clk 7559;irq;clk 1;irq;w EFFF 02;irq;clk 7560;irq;w E000 FD;clk 8000;irq",
             "001010"),
            # 548's latch, all ones at power-on, holds it; it asks from 23,680 to 24,319.
            (548, 0, 16, "clk 30000;irq;w 4808 00;clk 23679;irq;clk 1;irq;clk 639;irq;clk 1;irq", "00110"),
            (548, 0, 16, "w 4800 00;clk 23680;irq;w 4804 00;irq;clk 1;w 4800 00;clk 23679;irq;clk 1;irq", "1001"),
            # The counter of 106 always runs and stops at $FFFF by itself.
            (106, 0, 32, "w 800D 00;w 800E 34;w 800F 12;clk 60874;irq;clk 1;irq;clk 9;irq;w 800D 00;irq", "0110"),
            (106, 0, 32, "w 800D 00;clk 65535;irq;w 800F FF;irq;w 800E 00;irq;clk 255;irq", "0101"),
            # The KS202's four nibbles are the counter itself.
            (142, 0, 16, "w 8000 05;w 9000 F3;w A000 02;w B000 01;clk 9;irq;w C000 02;clk 60874;irq;clk 1;irq;w D000 00;irq",
             "0010"),
            (142, 0, 16, "w B000 0F;w A000 0F;w 9000 0F;w 8000 0F;w C000 05;clk 1;irq;w DFFF 00;irq;clk 65535;irq;clk 1;irq",
             "1001"),
            (142, 0, 16, "w B000 0F;w C000 02;clk 4096;irq;w C000 00;irq;clk 65536;irq", "100"),
            (56, 0, 32, "w B000 0F;w A000 0F;w C000 02;clk 255;irq;clk 1;irq;w D000 00;irq", "010"),
        ):
            with self.subTest(mapper=mapper, submapper=submapper, commands=commands):
                got = self.run_cmds(board_image(mapper, submapper, prg, 1), commands.split(";"))
                self.assertEqual("".join(got), wanted)

    def test_303_interrupts_once(self):
        got = self.run_cmds(board_image(303, 0, 16, 1),
                            "w 4021 00;clk 1;irq;r 4030;irq;clk 70000;irq;w 4021 00;clk 1;irq".split(";"))
        self.assertEqual(got, ["1", "01", "0", "0", "1"])

    def test_boards_without_a_counter(self):
        for mapper in (103, 120, 125, 302, 305, 306, 307, 309, 312, 346, 347, 415, 522, 538, 539, 549, 554):
            writes = ["w %X000 FF" % n for n in range(6, 16)] + ["w 4122 01", "w 4120 01", "w 4068 01"]
            with self.subTest(mapper=mapper):
                self.assertEqual(self.run_cmds(board_image(mapper, 0, 16, 0), writes + ["clk 70000", "irq"]), ["0"])

    def test_reset_leaves_them_alone(self):
        for mapper, submapper, prg, chr_banks, writes, windows, _, _ in ROWS:
            if not writes:
                continue
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                image = board_image(mapper, submapper, prg, chr_banks)
                wanted = self.run_cmds(image, writes.split(";") + READ_AT)
                self.assertEqual(self.run_cmds(image, writes.split(";") + ["rst 0", "rst 1"] + READ_AT), wanted)

    def test_state_round_trip(self):
        for mapper, submapper, prg, chr_banks in sorted({row[:4] for row in ROWS}):
            with self.subTest(mapper=mapper, submapper=submapper):
                path = self.rom(board_image(mapper, submapper, prg, chr_banks))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
