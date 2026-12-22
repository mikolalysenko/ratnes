"""Tests for mappers 102 and 284, 495 and 560 (`crates/cart/src/board/tilebank.rt`).

Expected values come from the description of 284's FPGA by its author
(https://www.qmtpro.com/~nes/drip/dripmap.txt), from the pages
https://www.nesdev.org/wiki/NES_2.0_Mapper_495 and
https://www.nesdev.org/wiki/NES_2.0_Mapper_560, and, where a page and its board's schematic
disagree, from the schematic: https://forums.nesdev.org/viewtopic.php?p=301488#p301488 (495's
registers for tiles $FD and $FE) and https://forums.nesdev.org/viewtopic.php?p=272727#p272727
(560's CHR A11 in mode 0).
"""
import os
import random
import subprocess

from cart_helpers import BoardCase, nes2
from harness import STATECHECK, ratnes
from screen_pictures import decode_png
from test_board_mmc5 import (RGB_BLUE, RGB_GREEN, RGB_RED, _Asm, _emit_load_palette, _emit_wait_vblanks, _solid_tile)
from test_board_paged import chr_rom, prg_rom

READ_PRG = "r 8100;r A100;r C100;r E100"


class TilebankCase(BoardCase):
    def ints(self, *cmds):
        return [int(v, 16) for v in self.run_cmds(self.image(), cmds)]

    def program(self, a, prg):
        """An image's PRG ROM with `a` in its last page."""
        code = a.finish()
        prg = bytearray(prg)
        prg[-8192:-8192 + len(code)] = code
        prg[-6:] = bytes([0x00, 0xE0] * 3)
        return bytes(prg)

    def drawn(self, prepare, make_image):
        """The console's picture after `prepare` has written the nametables."""
        a = _Asm(0xE000)
        a.sei()
        a.ldx_imm(0xFF)
        a.txs()

        def register(address, value):
            a.lda_imm(value)
            a.sta_abs(address)

        def write(address, *values):
            register(0x2006, address >> 8)
            register(0x2006, address & 0xFF)
            for value in values:
                register(0x2007, value)

        _emit_wait_vblanks(a, 2)
        _emit_load_palette(a, [0x0F, 0x16, 0x2A, 0x12] + [0x0F, 0x2A] * 2 + [0x0F, 0x12] * 2 + [0x0F, 0x30] * 2 + [0x0F] * 16)
        prepare(register, write)
        a.bit_abs(0x2002)
        a.label("late")
        a.bit_abs(0x2002)
        a.bpl("late")
        for address, value in ((0x2000, 0), (0x2005, 0), (0x2005, 0), (0x2001, 0x0A)):
            register(address, value)
        a.label("idle")
        a.jmp("idle")
        png = os.path.join(self.dir.name, "out.png")
        done = ratnes("run", self.rom(make_image(a)), "--region", "ntsc", "--frames", 8, "--png", png)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(png, "rb") as f:
            return decode_png(f.read())[2]

    def round_trip(self, image):
        done = subprocess.run([STATECHECK, "roundtrip", self.rom(image), "200", "3"], capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class DripTests(TilebankCase):
    """284, and its second number."""

    def image(self, mapper=284, prg=None, chr_data=None):
        return nes2(prg or prg_rom(32), chr_data=chr_data or chr_rom(32), mapper=mapper, prg_ram_shift=7)

    def test_prg_banks(self):
        for mapper in (102, 284):
            for writes, first in (("w 800B 00", 0), ("w 800B 05", 10), ("w BFFB F7", 14), ("w C00B 03;w 800B 01", 2)):
                with self.subTest(mapper=mapper, writes=writes):
                    got = self.run_cmds(self.image(mapper), [writes, READ_PRG])
                    self.assertEqual([int(v, 16) for v in got], [first, first + 1, 30, 31])

    def test_chr_banks(self):
        writes = "w 800C F3;w 901D 00;w 800E 0F;w BFFF 07"
        self.assertEqual(self.ints(writes, "pr 0000;pr 0400;pr 0800;pr 0C00;pr 1000;pr 1400;pr 1800;pr 1C00"),
                         [6, 7, 0, 1, 30, 31, 14, 15])

    def test_ram_needs_its_switch(self):
        self.assertEqual(self.ints("w 800A 08;w 6123 45;w 800A F7;w 6123 67;r 6123;w 800A 08;w 7FFF 89;r 7FFF;r 6123"),
                         [0x45, 0x89, 0x45])

    def test_status(self):
        self.assertEqual(self.run_cmds(self.image(), ["r 4800;r 4FFF;r 47FF;r 5000;r 57FF;r 5800;r 5FFF"]),
                         ["64", "64", "--", "40", "40", "40", "40"])

    def test_mirroring(self):
        for mode, wanted in ((0, [0x11, 0x22, 0x11, 0x22]), (1, [0x11, 0x11, 0x22, 0x22])):
            other = 0x2400 if mode == 0 else 0x2800
            self.assertEqual(self.ints("w 800A %02X;pw 2005 11;pw %04X 22" % (mode | 0xF0, other + 5),
                                       "pr 2005;pr 2405;pr 2805;pr 2C05"), wanted)
        for mode, page in ((2, 0x000), (3, 0x400)):
            self.assertEqual(self.ints("w 800A %02X;pw 2005 11;pw 2C05 22" % mode, "ci %03X;pr 2005;pr 2805" % (page + 5)),
                             [0x22, 0x22, 0x22])

    def test_attributes(self):
        """A byte for each tile, of the nametable that is shown, and only with the switch on."""
        fill = "w C005 01;w C006 FE;w C405 03;w FFFF 02;pw 23C1 1B;pw 27C1 1C;"
        self.assertEqual(self.ints(fill, "w 800A 04", "pr 2005;pr 23C1;pr 2006;pr 23C1;pr 2405;pr 27C1")[1::2],
                         [0x55, 0xAA, 0xFF])
        self.assertEqual(self.ints(fill, "w 800A 05", "pr 2405;pr 27C1;pr 2805;pr 2BC1")[1::2], [0x55, 0xFF])
        self.assertEqual(self.ints(fill, "w 800A 00", "pr 2005;pr 23C1;pr 2405;pr 27C1")[1::2], [0x1B, 0x1C])

    def test_interrupt(self):
        for steps, wanted in (
                ("w 8008 10;w 8009 80;clk 15;irq;clk 1;irq;clk 100;irq", [0, 1, 1]),
                ("w 8008 01;w 8009 81;clk 256;irq;clk 1;irq", [0, 1]),
                ("w 8008 10;w 8009 00;clk 40000;irq", [0]),
                # The low byte waits for the high one, which also ends an interrupt.
                ("w 8008 10;w 8009 80;w 8008 20;clk 16;irq;w 8009 00;irq;clk 40000;irq", [1, 0, 0]),
                # The counter stops when it has asked for one.
                ("w 8008 10;w 8009 80;clk 16;w 8009 80;irq;clk 15;irq;clk 1;irq", [0, 0, 1])):
            with self.subTest(steps=steps):
                self.assertEqual(self.ints(steps), wanted)

    def test_queues(self):
        """Full with 256 samples, and one leaves at the end of each period."""
        for base, status in ((0x8000, 0x5000), (0x8004, 0x5800)):
            period = "w %04X 0A;w %04X F0;" % (base + 2, base + 3)
            put, flags, clear = "w %04X 80;" % (base + 1), "r %04X;" % status, "w %04X 00;" % base
            with self.subTest(base=base):
                self.assertEqual(self.ints(period, put, flags, "clk 9;", flags, "clk 1;", flags), [0, 0, 0x40])
                self.assertEqual(self.ints(period, put * 255, flags, put, flags, "clk 10;", flags, clear, flags),
                                 [0, 0x80, 0, 0x40])
                self.assertEqual(self.ints(period, put * 3, "clk 29;", flags, "clk 1;", flags), [0, 0x40])

    def test_a_picture(self):
        """The console's own fetches: a palette for each of four neighbours."""
        def prepare(register, write):
            write(0x2084, 1, 1, 1, 1)
            for n in range(4):
                register(0xC084 + n, n)
            register(0x800A, 0x04)

        chr_data = bytearray(0x8000)
        chr_data[16:32] = _solid_tile(1)
        rows = self.drawn(prepare, lambda a: self.image(prg=self.program(a, prg_rom(32)), chr_data=chr_data))
        for y in (32, 39):
            self.assertEqual([rows[y][x] for x in (32, 39, 40, 47, 48, 55)],
                             [RGB_RED] * 2 + [RGB_GREEN] * 2 + [RGB_BLUE] * 2)
            self.assertNotIn(rows[y][56], (RGB_RED, RGB_GREEN, RGB_BLUE))

    def test_state_round_trip(self):
        self.round_trip(self.image())


class N46Tests(TilebankCase):
    """495."""
    # $E000 is for tile $FE and $E400 for $FD, by the schematic.
    BANKS = "w E000 01;w E400 02;w E800 03;w EC00 04;"

    def image(self):
        chr_data = b"".join(bytes([page]) * 4096 for page in range(32))
        return nes2(prg_rom(16), chr_data=chr_data, mapper=495)

    def test_prg_banks(self):
        self.assertEqual(self.ints("w 8000 F3;w BFFF 04;w C123 05;w E000 06", READ_PRG), [3, 4, 5, 15])
        self.assertEqual(self.run_cmds(self.image(), ["w 6000 12;r 6000"]), ["--"])

    def test_register_addresses(self):
        """CPU A10 and A11 alone tell the four apart."""
        writes = "w F3FF 21;w F7FF 22;w FBFF 23;w FFFF 24;"
        for tables, fe, fd in ((0x0000, 1, 2), (0x1000, 3, 4)):
            self.assertEqual(self.ints(writes, "pr %04X;pr %04X" % (tables | 0xFE0, tables | 0xFD0)), [fe, fd])

    def test_the_latches(self):
        """A tile $FD or $FE is already read from the bank that it chooses, and at each row's address."""
        for table, fe, fd in ((0x0000, 1, 2), (0x1000, 3, 4)):
            for row in (0, 7, 8, 15):
                got = self.ints(self.BANKS, "pr %04X;pr %04X;pr %04X;pr %04X" % (table | 0xFD0 | row, table, table | 0xFE0 | row, table))
                self.assertEqual(got, [fd, fd, fe, fe])
        # Each has its own, and no other tile touches them.
        self.assertEqual(self.ints(self.BANKS, "pr 0FD0;pr 1FE0;pr 0000;pr 1000;pr 0FC0;pr 0FF0;pr 0ED0;pr 0000"),
                         [2, 3, 2, 3, 2, 2, 2, 2])

    def test_nametable_addresses_move_them_too(self):
        steps = "pw 2FD3 00;pr 0000;pr 1000;pw 3FDF 00;pr 1000;pw 2FE0 00;pr 0000;pr 1000;pw 3FE1 00;pr 1000"
        self.assertEqual(self.ints(self.BANKS, steps), [2, 3, 4, 1, 4, 3])
        self.assertEqual(self.ints(self.BANKS, steps.replace("pw", "pr").replace(" 00;", ";"))[1:3], [2, 3])

    def test_mirroring(self):
        """The two bits of the register that the latch chose, for the lower and the upper tables."""
        pages = {0: [0, 0, 0, 1], 1: [0, 0, 1, 1], 2: [0, 1, 0, 1], 3: [1, 1, 1, 1]}
        for first, chosen in ((0x2000, 0xE000), (0x3000, 0xE800)):
            for mode, wanted in pages.items():
                for tile, register in ((0xFE0, chosen), (0xFD0, chosen + 0x400)):
                    others = "".join("w %04X %02X;" % (at, (3 - mode) << 6) for at in (0xE000, 0xE400, 0xE800, 0xEC00))
                    seek = "pr %04X;" % (first - 0x2000 | tile)
                    for table in range(4):
                        with self.subTest(first=first, mode=mode, tile=tile, table=table):
                            got = self.ints(others, "w %04X %02X;" % (register, mode << 6 | 0x1F), seek,
                                            "pw %04X 77;ci 005;ci 405;pr %04X" % ((first + table * 0x400 + 5,) * 2))
                            self.assertEqual(got[1:], [0x77 * (1 - wanted[table]), 0x77 * wanted[table], 0x77])

    def test_state_round_trip(self):
        self.round_trip(self.image())


class BasicTests(TilebankCase):
    """560, whose two boards differ in what the shadow RAM's byte means."""

    @classmethod
    def setUpClass(cls):
        cls.pictures = random.Random(560).randbytes(0x20000)

    def image(self, submapper=0, prg=None, pictures=None):
        return nes2(prg or prg_rom(8), chr_data=pictures or self.pictures, mapper=560, submapper=submapper, prg_ram_shift=7)

    def of(self, submapper, *cmds):
        return [int(v, 16) for v in self.run_cmds(self.image(submapper), cmds)]

    def test_the_mode_and_its_prg_bank(self):
        """Mode 1 first; the first write after a read changes it, whatever and wherever it writes."""
        for submapper in (0, 1):
            low, high = [0, 1, 2, 3], [4, 5, 6, 7]
            self.assertEqual(self.of(submapper, READ_PRG, "w 8000 00", READ_PRG, "w FFFF 00", READ_PRG), high + low + high)
            # INC writes twice without a read between: one change.
            self.assertEqual(self.of(submapper, "r 9100;w 9100 12;w 9100 13", READ_PRG)[1:], low)

    def test_reset(self):
        """Hongda's flip-flops have no reset, Subor's page says that it goes to mode 1."""
        self.assertEqual(self.of(0, "w 8000 00;rst 0", READ_PRG), [0, 1, 2, 3])
        self.assertEqual(self.of(1, "w 8000 00;rst 0", READ_PRG), [4, 5, 6, 7])

    def test_ram(self):
        self.assertEqual(self.of(0, "w 6123 45;w 7FFF 67;r 6123;r 7FFF"), [0x45, 0x67])

    def test_mirroring(self):
        self.assertEqual(self.of(0, "pw 2005 11;pw 2405 22", "pr 2805;pr 2C05;ci 005;ci 405"), [0x11, 0x22, 0x11, 0x22])

    def test_mode_0(self):
        """Hongda's halves are 64 KiB apart and PPU A12 isn't connected; Subor's ROM is read as it is."""
        dice = random.Random(1)
        for _ in range(12):
            table, tile, row = dice.randrange(2) * 0x1000, dice.randrange(256), dice.randrange(8)
            reads = "w 8000 00;pr %04X;pr %04X" % (table | tile << 4 | row, table | tile << 4 | row | 8)
            self.assertEqual(self.of(0, reads), [self.pictures[tile << 3 | row], self.pictures[0x10000 | tile << 3 | row]])
            self.assertEqual(self.of(1, reads), [self.pictures[table | tile << 4 | row], self.pictures[table | tile << 4 | row | 8]])

    def tile(self, submapper, tile, high, row):
        """The two bytes of a background tile's row, after the PPU's own reads around it."""
        got = self.of(submapper, "pw 2005 %02X;pw 2405 %02X" % (tile, high), "pr 2005;pr 23C1;pr %04X;pr %04X" % (
            tile << 4 | row, tile << 4 | row | 8))
        self.assertEqual(got[0], tile)
        return got[2:]

    def test_mode_1_of_hongda(self):
        dice = random.Random(2)
        for _ in range(20):
            tile, high, row = dice.randrange(256), dice.randrange(256), dice.randrange(8)
            self.assertEqual(self.tile(0, tile, high, row), [self.pictures[(high & 0x3F) << 11 | tile << 3 | row]] * 2)

    def test_mode_1_of_subor(self):
        dice = random.Random(3)
        for n in range(20):
            tile, high, row = dice.randrange(256), dice.randrange(64), dice.randrange(8)
            shown = self.pictures[(high & 0x1F) << 12 | tile << 4 | (high >> 5) << 3 | row]
            plain = [self.pictures[tile << 4 | row], self.pictures[tile << 4 | row | 8]]
            for planes, wanted in enumerate((plain, [0, shown], [shown, 0], [shown, shown])):
                self.assertEqual(self.tile(1, tile, planes << 6 | high, row), wanted)

    def test_a_picture(self):
        """The console's own fetches: four tiles with the same lower eight bits."""
        def prepare(register, write):
            write(0x2084, 1, 1, 1, 1)
            write(0x2484, 0x00, 0x05, 0xC5, 0x3F)

        pictures = bytearray(0x20000)
        pictures[5 << 11 | 1 << 3:(5 << 11 | 1 << 3) + 8] = b"\xFF" * 8
        rows = self.drawn(prepare, lambda a: self.image(0, self.program(a, prg_rom(8)), pictures))
        for y in (32, 39):
            self.assertEqual([rows[y][x] == RGB_BLUE for x in (32, 39, 40, 47, 48, 55, 56, 63)],
                             [False] * 2 + [True] * 4 + [False] * 2)

    def test_state_round_trip(self):
        for submapper in (0, 1):
            self.round_trip(self.image(submapper))
