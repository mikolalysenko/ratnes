"""Tests for the boards that map the nametables page by page (`crates/cart/src/board/ntbank.rt`).

Each row gives register writes and what they must select, read off the register diagrams of
the pages listed in `ntbank.rt`. They pin the wiki's text, not a console.
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import nes2, run_cartcheck
from harness import STATECHECK, ines
from test_board_paged import EIGHT, H, HIGH, LAST, LOW, SECOND, V, chr_rom, prg_rom

N163_CHR = ";".join("w %04X %02X" % (0x8000 + 0x800 * n, v) for n, v in enumerate(EIGHT))
VRC6_CHR = ";".join("w %04X %02X" % (0xD000 + 0x1000 * (n >> 2) + (n & 3), v) for n, v in enumerate(EIGHT))
VRC6B_CHR = ";".join("w %04X %02X" % (0xD000 + 0x1000 * (n >> 2) + (0, 2, 1, 3)[n & 3], v)
                     for n, v in enumerate(EIGHT))

CHR_417 = ";".join("w %04X %02X" % (0x8010 + 0x10 * (n >> 2) + (n & 3), v) for n, v in enumerate(EIGHT))


# 326: A4 with A3 to A0 for the PPU's pages, A14 and A13 for the PRG banks.
CHR_326 = ";".join("w %04X %02X" % (0x8010 + n, v) for n, v in enumerate(EIGHT))


def vrc7_chr(line):
    return ";".join("w %04X %02X" % (0xA000 + 0x1000 * (n >> 1) + line * (n & 1), v) for n, v in enumerate(EIGHT))


def couples(*banks):
    """The two pages of each 2 KiB that a 1 KiB bank number falls in."""
    return [page for bank in banks for page in (bank & 0xFE, bank | 1)]


SUNSOFT_CHR = "w 8FFF 02;w 9000 05;w A000 10;w B000 13"
SUNSOFT_PAGES = [4, 5, 10, 11, 32, 33, 38, 39]
R = EIGHT

# (mapper, submapper, writes, PRG pages, CHR pages). `None`: unchecked.
ROWS = [
    (19, 0, N163_CHR + ";w E000 43;w E800 04;w F7FF 05", [3, 4, 5, LAST], EIGHT),
    # With $E800 bits 6 and 7 set the last 32 pages are CHR too.
    (19, 0, "w 87FF E0;w 9800 FF;w A000 E1;w B800 FE;w E800 C0", None, [0xE0, 0, 0, 0xFF, 0xE1, 0, 0, 0xFE]),
    (24, 0, VRC6_CHR + ";w B003 20;w 8003 05;w CFFF 12", [10, 11, 0x12, LAST], R),
    (26, 0, VRC6B_CHR + ";w B003 20;w 8003 05;w C000 12", [10, 11, 0x12, LAST], R),
    # Two of 2 KiB: the PPU's A10 is the lowest bit, or with bit 5 clear the bank's own.
    (24, 0, VRC6_CHR + ";w B003 21", None, couples(*R[:4])),
    (24, 0, VRC6_CHR + ";w B003 01", None, [R[0], R[0], R[1], R[1], R[2], R[2], R[3], R[3]]),
    (24, 0, VRC6_CHR + ";w B003 22", None, R[:4] + couples(R[4], R[5])),
    (24, 0, VRC6_CHR + ";w B003 23", None, R[:4] + couples(R[4], R[5])),
    # $B000 to $B002 are the sound's.
    (24, 0, VRC6_CHR + ";w B000 21;w B001 21;w B002 21", None, R),
    (85, 0, vrc7_chr(0x08) + ";w 8000 03;w 8008 04;w 9000 05", [3, 4, 5, LAST], EIGHT),
    (85, 0, vrc7_chr(0x10) + ";w 8000 03;w 8010 04;w 9000 05", [3, 4, 5, LAST], EIGHT),
    (85, 1, vrc7_chr(0x08) + ";w 8000 03;w 8008 04;w 9000 05", [3, 4, 5, LAST], EIGHT),
    (85, 2, vrc7_chr(0x10) + ";w 8000 03;w 8010 04;w 9000 05", [3, 4, 5, LAST], EIGHT),
    # The line that the other board uses says nothing; $9010 and $9030 are the sound's.
    (85, 1, "w 8000 03;w 8010 04;w 9000 05;w 9018 06", [4, 0, 5, LAST], None),
    (85, 2, "w 8000 03;w 8008 04;w 9000 05;w 9010 06;w 9030 07", [4, 0, 5, LAST], None),
    (68, 0, SUNSOFT_CHR + ";w F000 15", [10, 11, SECOND, LAST], SUNSOFT_PAGES),
    # 127's historical convention. Upper bits float high in the last slot.
    (127, 0, "w 8000 E3;w 8001 54;w 8002 B5;w 8003 F1", [3, 4, 5, 13], [0] * 8),
    (127, 0, CHR_417 + ";w FF8C F7;w 8405 06;w 900E 8B;w 8003 02",
     [7, 6, 11, 14], [n & 127 for n in EIGHT]),
    # 417 looks at A15, A6 to A4, A1 and A0.
    (417, 0, CHR_417 + ";w 8000 03;w 8001 04;w 8002 05", [3, 4, 5, LAST], EIGHT),
    (417, 1, CHR_417 + ";w FF8C 03;w 8405 04;w 900E 05;w 8003 09;w 0000 07", [3, 4, 5, LAST], EIGHT),
    (326, 0, CHR_326 + ";w 8000 03;w A000 04;w C000 05", [3, 4, 5, LAST], EIGHT),
    (326, 0, CHR_326.replace("w 8", "w F") + ";w 9FEF 03;w BFE0 04;w DFE5 05;w E000 09", [3, 4, 5, LAST], EIGHT),
    (326, 0, CHR_326 + ";w 801C 01;w 801D 01;w 801E 01;w 801F 01;w 7010 01", [0, 0, 0, LAST], EIGHT),
    # 330's are the 163's, but where A10 is high.
    (330, 0, N163_CHR + ";w E000 03;w E800 04;w F3FF 05", [3, 4, 5, LAST], EIGHT),
    (330, 0, N163_CHR + ";w E000 E3;w E800 24;w F000 45;w F800 09", [3, 4, 5, LAST], EIGHT),
    (330, 0, N163_CHR + ";w 8400 01;w 8C00 01;w C400 01;w E400 01;w EC00 01;w F400 01", [0, 0, 0, LAST], EIGHT),
    # The 163's two ways to show the console's RAM as a pattern table are not there.
    (330, 0, "w 87FF 05;w 8000 E0;w B800 FF", None, [0xE0, 0, 0, 0, 0, 0, 0, 0xFF]),
    (417, 0, CHR_417 + ";w 8060 01;w 8070 01;w 8030 01;w 8040 01;w 8050 01", None, EIGHT),
]

# (mapper, writes, pages of the console's RAM)
CIRAM_ROWS = [
    (19, "w C000 E0;w C800 E1;w D000 E0;w DFFF E1", V),
    (19, "w C000 FE;w C800 EE;w D000 E1;w D800 FF", H),
    # The bits that give the pattern tables all of CHR leave the nametables alone.
    (19, "w E800 C0;w C000 E1;w C800 E0;w D000 E0;w D800 E1", (1, 0, 0, 1)),
    (24, "w B003 20", V),
    (24, "w B003 24", H),
    (24, "w B003 28", LOW),
    (24, "w B003 2C", HIGH),
    # Bank by bank: from $E000 to $E003, and from $E002 and $E003 twice over.
    (24, "w B003 21;w E000 01;w E001 00;w E002 00;w E003 01", (1, 0, 0, 1)),
    (24, "w B003 22;w E002 01;w E003 00", (1, 0, 1, 0)),
    (24, "w B003 00;w E002 01;w E003 00", (1, 1, 0, 0)),
    # The fourth banking mode wires the lowest bit the other way round.
    (24, "w B003 23", H),
    (24, "w B003 27", V),
    (26, "w B003 24", H),
    (85, "w E000 00", V),
    (85, "w E000 01", H),
    (85, "w E000 02", LOW),
    (85, "w E000 03", HIGH),
    (68, "w E000 00", V),
    (68, "w E000 01", H),
    (68, "w E000 02", LOW),
    (68, "w EFFF 03", HIGH),
    (127, "w 8050 FE;w 8051 01;w 8052 02;w 8053 03", V),
    (127, "w 8050 01;w 8051 00;w 8052 00;w 8053 01", (1, 0, 0, 1)),
    (417, "w 8050 FE;w 8051 01;w 8052 02;w 8053 03", V),
    (417, "w 8050 01;w 8051 00;w 8052 00;w 8053 01", (1, 0, 0, 1)),
    (417, "w 8010 80;w 8011 80", LOW),
    (326, "w 8018 FE;w 8019 01;w 801A 02;w 801B 03", V),
    (326, "w 8018 01;w 8019 00;w 801A 00;w 801B 01", (1, 0, 0, 1)),
    (326, "w 8010 E1;w E018 00;w E019 00", LOW),
    (330, "w C000 E0;w C800 E1;w D000 E0;w DBFF E1", V),
    (330, "w C000 01;w C800 00;w D000 04;w D800 07", (1, 0, 0, 1)),
    (330, "w C400 01;w CC00 01;w D400 01;w DC00 01", LOW),
]

# (mapper, writes, pages of CHR ROM shown as nametables)
ROM_ROWS = [
    (19, "w C000 05;w C800 DF;w D000 22;w D800 23", [5, 0xDF, 0x22, 0x23]),
    (68, "w C000 05;w D000 86;w E000 10", [0x85, 0x86, 0x85, 0x86]),
    (68, "w C000 05;w D000 86;w E000 11", [0x85, 0x85, 0x86, 0x86]),
    (68, "w C000 05;w D000 86;w E000 13", [0x86] * 4),
]

# VRC6: the registers of the four nametables for each lower half of $B003. The first table has
# bit 5 set, which makes the page even or odd in the first and fourth banking modes; the
# second has it clear. https://www.nesdev.org/wiki/VRC6#Mirroring
E6, O6, E7, O7 = R[6] & 0xFE, R[6] | 1, R[7] & 0xFE, R[7] | 1
BY_ROW, BY_COLUMN = [R[6], R[6], R[7], R[7]], [R[6], R[7], R[6], R[7]]
VRC6_RULED = {
    0x0: [E6, O6, E7, O7], 0x4: [E6, E7, O6, O7], 0x8: [E6, E6, E7, E7], 0xC: [O6, O7, O6, O7],
    0x2: BY_COLUMN, 0x6: BY_ROW, 0xA: BY_COLUMN, 0xE: BY_ROW,
    0x3: [E6, E7, O6, O7], 0x7: [E6, O6, E7, O7], 0xB: [O6, O7, O6, O7], 0xF: [E6, E6, E7, E7],
}
VRC6_PLAIN = {0: BY_ROW, 6: BY_ROW, 7: BY_ROW, 2: BY_COLUMN, 3: BY_COLUMN, 4: BY_COLUMN}
for low in range(16):
    four = R[4:] if low & 3 == 1 else None
    ROM_ROWS.append((24, VRC6_CHR + ";w B003 %02X" % (0x30 | low), four or VRC6_RULED[low]))
    ROM_ROWS.append((24, VRC6_CHR + ";w B003 %02X" % (0x10 | low), four or VRC6_PLAIN[low & 7]))


class NtbankBoardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.prg, self.chr = prg_rom(), chr_rom()

    def rom(self, image):
        path = os.path.join(self.dir.name, "ntbank.nes")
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

    def test_prg_and_chr_pages(self):
        reads = ["r 8100", "r A100", "r C100", "r E100"] + ["pr %04X" % (n * 0x400 + 5) for n in range(8)]
        for mapper, submapper, writes, prg, chars in ROWS:
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                got = [int(v, 16) for v in self.run_cmds(self.image(mapper, submapper), writes.split(";") + reads)]
                if prg is not None:
                    self.assertEqual(got[:4], prg)
                if chars is not None:
                    self.assertEqual(got[4:], chars)

    def test_nametables_in_the_consoles_ram(self):
        for mapper, writes, wanted in CIRAM_ROWS:
            with self.subTest(mapper=mapper, writes=writes):
                got = self.run_cmds(self.image(mapper), writes.split(";") + [
                    cmd for n in range(4)
                    for cmd in ("pw %04X %02X" % (0x2000 + 0x400 * n, n + 1), "ci 000", "ci 400",
                                "pr %04X" % (0x3000 + 0x400 * n if n < 3 else 0x2C00))])
                for n, page in enumerate(wanted):
                    mark = "%02X" % (n + 1)
                    self.assertEqual([v == mark for v in got[3 * n:3 * n + 2]], [page == 0, page == 1])
                    self.assertEqual(got[3 * n + 2], mark)

    def test_nametables_in_chr_rom(self):
        for mapper, writes, wanted in ROM_ROWS:
            with self.subTest(mapper=mapper, writes=writes):
                # They are ROM: a write changes neither them nor the console's RAM.
                got = self.run_cmds(self.image(mapper), writes.split(";") + ["pw 2005 EE", "ci 005", "ci 405"] + [
                    "pr %04X" % (0x2005 + 0x400 * n) for n in range(4)])
                self.assertEqual(got, ["00", "00"] + ["%02X" % page for page in wanted])

    def test_163_pattern_tables_in_the_consoles_ram(self):
        writes = ["w 8000 E1", "w 9800 E0", "w A000 FF", "pw 0123 41", "pw 0C45 42", "ci 523", "ci 045", "pr 1123"]
        self.assertEqual(self.run_cmds(self.image(19), writes), ["41", "42", "41"])
        # Each of the two bits speaks for one pattern table.
        for bits, wanted in (("40", ["E1", "41"]), ("80", ["41", "FF"])):
            got = self.run_cmds(self.image(19), writes[:4] + ["w E800 " + bits, "pr 0123", "pr 1123"])
            self.assertEqual(got, wanted)

    def test_prg_ram(self):
        for mapper, enable, disable in ((24, "w B003 80", "w B003 00"), (85, "w E000 80", "w E000 00"),
                                        (68, "w F000 10", "w F000 00")):
            with self.subTest(mapper=mapper):
                got = self.run_cmds(self.image(mapper, prg_ram_shift=7), [
                    "r 6123", enable, "w 6123 42", "r 6123", disable, "w 6123 55", "r 6123", enable, "r 6123"])
                self.assertEqual(got, ["--", "42", "--", "42"])

    def test_330_ram(self):
        got = self.run_cmds(self.image(330, prg_ram_shift=7), ["w 6123 42", "w 7FFF 24", "r 6123", "r 7FFF", "w F800 00",
                                                               "w 6123 55", "r 6123"])
        self.assertEqual(got, ["42", "24", "55"])
        self.assertEqual(self.run_cmds(self.image(326, prg_ram_shift=7), ["w 6123 42", "r 6123"]), ["--"])

    def test_330_irq(self):
        """Two bytes at $8400 and $A400, whose highest bit lets the counter run up to its own carry."""
        for commands, wanted in (
            ("w 8400 FB;w A400 FF;clk 4;irq;clk 1;irq", "0 1"),
            # The write to $A400 takes the interrupt back, the one to $8400 doesn't.
            ("w 8400 FB;w A400 FF;clk 5;w 8400 00;irq;w A400 00;irq;clk 200000;irq", "1 0 0"),
            # At 0 the counter has cleared its own switch.
            ("w 8400 FE;w A400 FF;clk 2;w 8400 FF;clk 9;irq;w A400 7F;irq;clk 70000;irq", "1 0 0"),
            ("w 8400 FB;w A400 7F;clk 70000;irq", "0"),
            ("w A400 80;clk 32767;irq;clk 1;irq", "0 1"),
            # A10 low, or another A14 and A13: not the counter.
            ("w 8400 FB;w A400 FF;w 8000 00;w A000 00;w C400 00;w E400 00;clk 4;irq;clk 1;irq", "0 1"),
            ("w 8FFF FB;w BFFF FF;clk 4;irq;clk 1;irq", "0 1"),
        ):
            with self.subTest(commands=commands):
                self.assertEqual(self.run_cmds(self.image(330), commands.split(";")), wanted.split())

    def test_163_write_protection(self):
        # The upper half of $F800 must be 4; each lower bit protects 2 KiB. Reads always answer.
        for value, wanted in (("00", "00000000"), ("40", "41424344"), ("4A", "41004300"), ("50", "00000000"),
                              ("C0", "00000000"), ("4F", "00000000")):
            got = self.run_cmds(self.image(19, prg_ram_shift=7), ["w F800 " + value] + [
                "w %04X %02X" % (0x6000 + 0x800 * n, 0x41 + n) for n in range(4)] + [
                "r %04X" % (0x6000 + 0x800 * n) for n in range(4)])
            self.assertEqual("".join(got), wanted, value)

    def test_163_ram_port(self):
        image = self.image(19)
        self.assertEqual(self.run_cmds(image, ["w F800 80", "w 4800 11", "w 4FFF 22", "w F800 80", "r 4800", "r 4FFF"]),
                         ["11", "22"])
        self.assertEqual(self.run_cmds(image, ["w F800 05", "w 4800 33", "w 4800 44", "r 4800", "r 4800"]), ["44", "44"])
        # The address stops at $7F rather than wrap.
        self.assertEqual(self.run_cmds(image, ["w F800 00", "w 4800 55", "w F800 FE", "w 4800 01", "w 4800 02",
                                               "w 4800 03", "r 4800", "r 4800", "w F800 7E", "r 4800"]),
                         ["03", "03", "01"])

    def sound(self, setup, cycles, *addresses):
        """The 163's bytes at `addresses` after `cycles`, from (address, value) pairs."""
        commands = [cmd for pair in setup for cmd in ("w F800 %02X" % pair[0], "w 4800 %02X" % pair[1])]
        reads = [cmd for a in addresses for cmd in ("w F800 %02X" % a, "r 4800")]
        return [int(v, 16) for v in self.run_cmds(self.image(19), commands + ["clk %d" % cycles] + reads)]

    def test_163_sound_phases(self):
        # One channel: its phase moves by its frequency once in 15 cycles.
        one = [(0x78, 0x10), (0x7A, 0x02), (0x7C, 0xF0)]
        self.assertEqual(self.sound(one, 14, 0x79, 0x7B), [0, 0])
        self.assertEqual(self.sound(one, 15, 0x79, 0x7B), [0x10, 2])
        self.assertEqual(self.sound(one, 15 * 16, 0x79, 0x7B, 0x7D), [0, 0x21, 0])
        # Eighteen bits of frequency, and a wave of 256 - $F0 = 16 samples.
        self.assertEqual(self.sound([(0x7C, 0xF3)], 15 * 5, 0x7D), [15])
        self.assertEqual(self.sound([(0x7C, 0xF3)], 15 * 6, 0x7D), [2])
        # Three channels take turns.
        three = [(0x7F, 0x20), (0x78, 1), (0x70, 1), (0x68, 1), (0x60, 1)]
        self.assertEqual(self.sound(three, 45, 0x79, 0x71, 0x69, 0x61), [1, 1, 1, 0])
        self.assertEqual(self.sound(three, 60, 0x79, 0x71, 0x69, 0x61), [2, 1, 1, 0])
        # Bit 6 of $E000 stops them.
        commands = ["w E000 40", "w F800 78", "w 4800 10", "clk 1000", "w F800 79", "r 4800"]
        self.assertEqual(self.run_cmds(self.image(19), commands), ["00"])

    def irqs(self, mapper, steps, submapper=0):
        """Runs `steps`; the `irq` answers come back as a string of 0 and 1."""
        out = self.run_cmds(self.image(mapper, submapper), steps.split(";"))
        return "".join(v for v in out if len(v) == 1)

    def test_irq_163(self):
        load = "w 5000 FD;w 5800 FF;"
        self.assertEqual(self.irqs(19, load + "clk 1;irq;clk 1;irq;clk 9;irq"), "011")
        # It stays at $7FFF, whose reads show 15 bits and acknowledge nothing.
        image = self.image(19)
        self.assertEqual(self.run_cmds(image, (load + "clk 9;r 57FF;r 5FFF;irq").split(";")), ["FF", "7F", "1"])
        for write in ("w 5000 00", "w 5800 80"):
            self.assertEqual(self.irqs(19, load + "clk 9;" + write + ";irq"), "0")
        self.assertEqual(self.irqs(19, "w 5000 FD;w 5800 7F;clk 99;irq"), "0")

    def test_irq_vrc(self):
        for mapper, submapper, latch, control, acknowledge in (
            (24, 0, "F000", "F001", "F002"), (26, 0, "F000", "F002", "F001"),
            (85, 1, "E008", "F000", "F008"), (85, 2, "E010", "F000", "F010"),
        ):
            with self.subTest(mapper=mapper, submapper=submapper):
                names = {"latch": "w " + latch, "control": "w " + control, "ack": "w %s 00" % acknowledge}
                # Cycles: the wrap past $FF requests, and the count starts again from the latch.
                cycles = "{latch} FD;{control} 07;clk 2;irq;clk 1;irq;{ack};irq;clk 2;irq;clk 1;irq".format(**names)
                self.assertEqual(self.irqs(mapper, cycles, submapper), "01001")
                # Scanlines: 114, 114 and 113 cycles.
                lines = "{latch} FF;{control} 03;clk 113;irq;clk 1;irq;{ack};clk 113;irq;clk 1;irq;{ack};" \
                        "clk 112;irq;clk 1;irq".format(**names)
                self.assertEqual(self.irqs(mapper, lines, submapper), "010101")
                # An acknowledgement copies bit 0 of the control to its bit 1.
                stop = "{latch} FF;{control} 06;clk 1;irq;{ack};clk 999;irq".format(**names)
                self.assertEqual(self.irqs(mapper, stop, submapper), "10")

    def test_417_roms_and_nametables(self):
        """Submapper 1 has the nametables in bit 7 of the first four CHR banks."""
        got = self.run_cmds(self.image(417, 1), [
            "w 8010 80", "w 8011 05", "w 8012 85", "w 8013 7F", "w 8050 00", "w 8051 01", "pw 2000 11", "pw 2400 22",
            "pr 2000", "pr 2400", "pr 2800", "pr 2C00", "ci 000", "ci 400", "pr 0405", "pr 0C05"])
        self.assertEqual(got, ["11", "22", "11", "22", "22", "11", "05", "7F"])

    def test_irq_127(self):
        # A second enable does not lose time or clear a pending IRQ.
        seq = ("clk 2050;irq;w 8030 00;clk 200;w 803F 11;clk 55;irq;clk 1;irq;"
               "w FFB1 00;irq;clk 888;irq;w 804F 00;irq;clk 555;irq;"
               "w 8033 00;clk 255;irq;clk 1;irq")
        self.assertEqual(self.irqs(127, seq), "001110001")

    def test_irq_417(self):
        for submapper, cycles in ((0, 1024), (1, 4096)):
            with self.subTest(submapper=submapper):
                steps = "clk 9000;irq;w 8030 00;clk %d;irq;clk 1;irq;clk 9;irq;w 8040 00;irq;clk 9000;irq" % (cycles - 1)
                self.assertEqual(self.irqs(417, steps, submapper), "001100")
                # Enabling it again takes no interrupt back, and starts from 0.
                steps = "w 8030 00;clk %d;w 803F 00;irq;clk 1;irq;clk %d;irq;clk 1;irq;w 8030 00;irq" % (cycles - 1, cycles - 2)
                self.assertEqual(self.irqs(417, steps, submapper), "00011")

    def test_dual_sunsoft4(self):
        # 128 KiB, and a second cartridge of 16 that repeats. Bit 3 of $F000 clear selects it.
        prg = prg_rom(18)
        for image in (nes2(prg, mapper=68, submapper=1, chr_data=self.chr, prg_ram_shift=7),
                      ines(prg, chr_data=self.chr, mapper=68)):
            fixed = ["0E", "0F"]
            got = self.run_cmds(image, ["w F000 0A", "r 8100", "r A100", "r C100", "r E100"])
            self.assertEqual(got, ["04", "05"] + fixed)
            # It answers for 1,024 * 105 cycles after a write to $6000 with the RAM off.
            got = self.run_cmds(image, ["w F000 03", "r 8100", "r C100", "w 6000 00", "r 8100", "r A100",
                                        "clk 107519", "r 8100", "clk 1", "r 8100", "r E100"])
            self.assertEqual(got, ["--", "0E", "10", "11", "10", "--", "0F"])
            got = self.run_cmds(image, ["w F000 13", "w 6000 00", "r 8100"])
            self.assertEqual(got, ["--"])
        # The main cartridge alone, and an ordinary board of 256 KiB.
        for size in (16, 32):
            got = self.run_cmds(ines(prg_rom(size), chr_data=self.chr, mapper=68), ["w F000 02", "r 8100", "r E100"])
            self.assertEqual(got, ["04", "%02X" % (size - 1)])

    def test_state_round_trip(self):
        for mapper, submapper in sorted({row[:2] for row in ROWS} | {(68, 1)}):
            with self.subTest(mapper=mapper, submapper=submapper):
                path = self.rom(self.image(mapper, submapper))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
