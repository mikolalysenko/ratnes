"""Tests for Konami's Q-Ta adapter and its VRC5 (`crates/cart/src/board/vrc5.rt`).

Expected values come from https://www.nesdev.org/wiki/NES_2.0_Mapper_547: its register tables, its
code for the characters and its formula for the wiring of the ROM with their pictures. They pin
that page, not the adapter. The games' own text shows that characters count from $20, where the
page's text says $21.
"""
import os
import random
import subprocess

from cart_helpers import BoardCase, nes2
from harness import STATECHECK, ratnes
from screen_pictures import decode_png
from test_board_mmc5 import (RGB_BLUE, RGB_GREEN, RGB_RED, _Asm, _emit_clear_oam_and_sprite0,
                             _emit_load_palette, _emit_wait_vblanks, _solid_tile)
from test_board_paged import prg_rom

# "Rows" $20 to $4F and $50 to $7F, a half of 16 rows and a third of the columns at a time.
PAGE_TABLE = [0x0, 0x0, 0x2, 0x2, 0x1, 0x1, 0x4, 0x5, 0x6, 0x7, 0x8, 0x9, 0xA, 0xB, 0xC, 0xD, 0xE, 0xF,
              0x0, 0x1, 0x2, 0x3, 0x4, 0x5, 0x6, 0x7, 0x8, 0x9, 0xA, 0xB, 0xC, 0xD, 0xE, 0xF, 0xD, 0xD]
READ_PRG = "r 8100;r A100;r C100;r E100"


def picture(row, column):
    row, column = row - 0x20, column - 0x20
    code = column % 32 + row % 16 * 32 + column // 32 * 32 * 16 + row // 16 * 32 * 16 * 3
    return code & 0xFF | PAGE_TABLE[code >> 8] << 8


def character(row, column, part):
    """The two bytes to read for a quarter of a picture: tile number and bank."""
    tile = picture(row, column) * 4
    return tile & 0xFF | part & 3, tile >> 8 | 0x40 | (0x80 if part & 4 else 0)


def rom_address(seen):
    """The page's formula, from an address of 256 KiB as the PPU sees them."""
    return (seen & 0x00007) << 1 | (seen & 0x00010) >> 4 | (seen & 0x3FFE0) >> 1


def at(address, value, where):
    """Writes to a nametable (`where` 0) or to QTRAM (1)."""
    return "w DA00 %02X;pw %04X %02X" % (where, address, value)


class Vrc5Tests(BoardCase):
    @classmethod
    def setUpClass(cls):
        cls.prg = prg_rom(80)
        cls.pictures = random.Random(547).randbytes(0x20000)

    def image(self, prg=None, pictures=None):
        return nes2(prg or self.prg, chr_data=pictures or self.pictures, mapper=547, battery=True,
                    prg_ram_shift=7, prg_nvram_shift=7, chr_ram_shift=7)

    def ints(self, *cmds):
        return [int(v, 16) for v in self.run_cmds(self.image(), cmds)]

    def test_prg_banks(self):
        """The adapter's 16 pages come first in the image, then the game's 64."""
        for writes, wanted in (
                ("", [0, 0, 0, 79]),
                ("w D200 45;w D300 05;w D400 7F", [21, 5, 79, 79]),
                ("w D2FF 9F;w D312 C0;w D4AA 3E", [15, 16, 14, 79]),
                ("w C200 01;w E300 01;w F400 01;w 8000 01", [0, 0, 0, 79])):
            with self.subTest(writes=writes):
                self.assertEqual(self.ints(writes, READ_PRG), wanted)

    def test_ram_banks(self):
        fill = ";".join("w D000 %02X;w 6123 %02X" % (bank, 0x11 * n) for n, bank in enumerate((0, 1, 8, 9), 1))
        for window, register in ((0x6123, 0xD000), (0x7123, 0xD100)):
            reads = ";".join("w %04X %02X;r %04X" % (register, bank | 0xF6, window) for bank in (0, 1, 8, 9))
            self.assertEqual(self.ints(fill, reads), [0x11, 0x22, 0x33, 0x44])
        self.assertEqual(self.ints(fill, "w D100 01;w 7FFF 77;w D000 01;r 6FFF"), [0x77])

    def test_the_battery_keeps_the_games_ram(self):
        """Bank 0 and 1 are the game's, whose 8 KiB come first in `prg_ram` and are what is saved."""
        a = _Asm(0xE000)
        for bank, value in ((0, 0x11), (1, 0x22), (8, 0x33), (9, 0x44)):
            a.lda_imm(bank)
            a.sta_abs(0xD000)
            a.lda_imm(value)
            a.sta_abs(0x6000)
        a.label("idle")
        a.jmp("idle")
        path, save = self.rom(self.program(a)), os.path.join(self.dir.name, "game.sav")
        done = ratnes("run", path, "--frames", 2, "--save-ram", save)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(save, "rb") as f:
            kept = f.read()
        self.assertEqual((len(kept), kept[0], kept[0x1000]), (8192, 0x11, 0x22))

    def test_characters(self):
        codes = [(row, column) for row in range(0x20, 0x80) for column in (0x20, 0x21, 0x3F, 0x40, 0x5A, 0x60, 0x7F)]
        cmds, wanted = [], []
        for n, (row, column) in enumerate(codes):
            part = n * 5 & 7
            # Bit 7 of a code is not part of it.
            cmds.append("w DB00 %02X;w DC00 %02X;w DD00 %02X;r DC00;r DD00" % (part | 0xF8, column | n % 2 << 7, row | n % 3 // 2 << 7))
            wanted += character(row, column, part)
        self.assertEqual(self.ints(*cmds), wanted)

    def test_the_games_hiragana(self):
        """Worked out by hand: $2422 is 130 codes past $2020, in the page that stays where it is."""
        self.assertEqual(self.ints("w DD00 24;w DC00 22;r DC00;r DD00"), [0x08, 0x42])

    def test_background_and_sprites(self):
        """What the PPU reads around a pattern decides whose bank it gets."""
        ram = "w D500 00;pw 0125 11;w D500 01;pw 0125 22;w D500 %02X;"
        for bank, wanted in ((0x00, 0x11), (0x01, 0x22), (0x3E, 0x11), (0xBF, 0x22)):
            for plain, sprite in ((0, 0x11), (1, 0x22)):
                with self.subTest(bank=bank, plain=plain):
                    got = self.ints(ram % plain, at(0x2005, 0x12, 0), at(0x2005, bank, 1),
                                    # Background, at either side's address: the PPU's A12 doesn't count.
                                    "pr 2005;pr 23C1;pr 0125;pr 1125", "pr 2005;pr 23C1;pr 1125;pr 0125",
                                    # A sprite, then a program's reads.
                                    "pr 2005;pr 2005;pr 0125;pr 1125", "pr 0125;pr 1125")
                    self.assertEqual(got[2:4] + got[6:8], [wanted] * 4)
                    self.assertEqual(got[0], 0x12)
                    self.assertEqual(got[10:], [sprite, 0x22, sprite, 0x22])

    def test_the_pictures_rom(self):
        dice = random.Random(1)
        for _ in range(40):
            bank, tile, row = dice.randrange(256) | 0x40, dice.randrange(256), dice.randrange(8)
            seen = (bank & 0x3F) << 12 | tile << 4 | row
            got = self.ints(at(0x2805, bank, 1), "pr 2805;pr 2BC1;pr %04X;pr %04X" % (tile << 4 | row, tile << 4 | row | 8))
            self.assertEqual(got[2:], [self.pictures[rom_address(seen)], 0xFF if bank & 0x80 else 0])

    def test_nametables(self):
        """QTRAM follows the console's nametables, both ways of arranging them."""
        for arrangement, same, other in ((0, 0x2800, 0x2400), (2, 0x2400, 0x2800)):
            got = self.ints("w DA00 %02X" % arrangement, "pw 2005 31;pw %04X 32" % (other + 5),
                            "w DA00 %02X;pw 2005 41;pw %04X 80" % (arrangement | 1, other + 5),
                            "pr %04X;pr %04X;ci 005;ci 405" % (same + 5, other + 5),
                            "pr %04X;pr %04X;pr 0008" % (same + 5, same + 0x3C1),
                            "pr %04X;pr %04X;pr 0008" % (other + 5, other + 0x3C1))
            self.assertEqual(got[:4], [0x31, 0x32, 0x31, 0x32])
            self.assertEqual(got[6], 0)
        got = self.ints("w DA00 01;pw 2005 C1;pw 2405 41", "pr 2005;pr 23C1;pr 0008;pr 2405;pr 27C1;pr 0008")
        self.assertEqual([got[2], got[5]], [0xFF, 0])

    def test_interrupt(self):
        load = "w D600 F0;w D700 FF;"
        for steps, wanted in (
                ("w D900 02;clk 15;irq;clk 1;irq;clk 100;irq", [0, 1, 1]),
                ("clk 70000;irq;w D900 01;clk 70000;irq", [0, 0]),
                # Without bit 0 an acknowledgement also stops the counter; with it, it goes on.
                ("w D900 02;clk 16;w D800 00;irq;clk 70000;irq", [0, 0]),
                ("w D900 03;clk 16;w D800 00;irq;clk 15;irq;clk 1;irq", [0, 0, 1]),
                ("w D900 01;w D800 00;clk 65535;irq;clk 1;irq", [0, 1]),
                # The control register ends an interrupt too, and loads the counter if it turns it on.
                ("w D900 03;clk 16;w D900 02;irq;clk 15;irq;clk 1;irq", [0, 0, 1]),
                ("w D900 02;clk 9;w D900 02;clk 15;irq;clk 1;irq", [0, 1]),
                ("w D900 02;w D600 FE;clk 16;irq;w D900 03;clk 1;irq;clk 1;irq;w D800 00;clk 1;irq;clk 1;irq",
                 [1, 0, 1, 0, 1])):
            with self.subTest(steps=steps):
                self.assertEqual(self.ints(load + steps), wanted)

    def program(self, a, pictures=None):
        code = a.finish()
        prg = bytearray(self.prg)
        prg[-8192:-8192 + len(code)] = code
        prg[-6:] = bytes([0x00, 0xE0] * 3)
        return self.image(bytes(prg), pictures)

    def picture_of(self, sprite_bank):
        """Four background tiles and a sprite, drawn by the console."""
        a = _Asm(0xE000)
        a.sei()
        a.ldx_imm(0xFF)
        a.txs()

        def write(address, *values):
            a.lda_imm(address >> 8)
            a.sta_abs(0x2006)
            a.lda_imm(address & 0xFF)
            a.sta_abs(0x2006)
            for value in values:
                a.lda_imm(value)
                a.sta_abs(0x2007)

        def register(address, value):
            a.lda_imm(value)
            a.sta_abs(address)

        _emit_wait_vblanks(a, 2)
        _emit_load_palette(a, [0x0F, 0x16, 0x2A, 0x12] * 8)
        for bank in (0, 1):  # Tile 1: red in one half of the RAM, green in the other.
            register(0xD500, bank)
            write(0x0010, *_solid_tile(bank + 1))
        register(0xDA00, 0)
        write(0x2084, 1, 1, 0, 0)
        register(0xDA00, 1)
        write(0x2084, 0x00, 0x01, 0x40, 0xC0)
        register(0xD500, sprite_bank)
        _emit_clear_oam_and_sprite0(a, 79, 0x01, 0x00, 64)
        a.bit_abs(0x2002)
        a.label("late")
        a.bit_abs(0x2002)
        a.bpl("late")
        for address, value in ((0x2000, 0), (0x2005, 0), (0x2005, 0), (0x2001, 0x1E)):
            register(address, value)
        a.label("idle")
        a.jmp("idle")
        path, png = self.rom(self.program(a, b"\xFF" * 0x20000)), os.path.join(self.dir.name, "out.png")
        done = ratnes("run", path, "--region", "ntsc", "--frames", 8, "--png", png)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(png, "rb") as f:
            return decode_png(f.read())[2]

    def test_a_picture(self):
        """The console's own fetches: banks for each background tile, and another for the sprite."""
        for sprite_bank, colour in ((0, RGB_RED), (1, RGB_GREEN)):
            rows = self.picture_of(sprite_bank)
            for y in (32, 39):
                self.assertEqual([rows[y][x] for x in (32, 39, 40, 47, 48, 55, 56, 63)],
                                 [RGB_RED] * 2 + [RGB_GREEN] * 2 + [RGB_RED] * 2 + [RGB_BLUE] * 2)
            self.assertEqual({rows[y][x] for y in range(80, 88) for x in range(64, 72)}, {colour})

    def test_state_round_trip(self):
        done = subprocess.run([STATECHECK, "roundtrip", self.rom(self.image()), "200", "3"], capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
