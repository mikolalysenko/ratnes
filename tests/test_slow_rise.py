"""A byte that reaches the PPU's registers late: which positions of the clocks show it.

The registers follow the data bus while M2 is high, and the CPU's byte comes a little after M2's rise. A dot
that ends in between sees what was on the bus before, the high byte of the address:
https://www.nesdev.org/wiki/PPU_registers#Bit_0_race_condition

`--slow-rise on` is a console whose CPU takes longer to raise a bit than to pull one down. Of 90 resets of one
console 47 showed the fault of a write to $2000 that raises bit 0, and 20 to 25 those of writes that raise none:
https://forums.nesdev.org/viewtopic.php?p=231283#p231283
https://forums.nesdev.org/viewtopic.php?p=231289#p231289
"""
import os

from cart_helpers import BoardCase
from harness import ines, ratnes
from screen_pictures import decode_png
from test_board_mmc5 import _Asm, _emit_load_palette, _emit_wait_vblanks, _solid_tile
from test_host import make_rnm

FRAMES = 12


def program(address, value):
    """Black in the nametable at $2000, white at $2400, and `value` to `address` every 21 dots: in 21 lines of the
    picture each dot of a line gets a write once."""
    a = _Asm(0xE000)
    a.sei()
    a.ldx_imm(0xFF)
    a.txs()
    _emit_wait_vblanks(a, 2)
    _emit_load_palette(a, [0x0F, 0x30, 0x30, 0x30] * 4)
    a.lda_imm(0x20)
    a.sta_abs(0x2006)
    a.lda_imm(0x00)
    a.sta_abs(0x2006)
    for page in range(8):
        if page % 4 == 0:
            a.lda_imm(page // 4)
        a.ldx_imm(0)
        a.label("fill%d" % page)
        a.sta_abs(0x2007)
        a.inx()
        a.bne("fill%d" % page)
    a.lda_imm(0)
    # The attribute tables were filled too; colour 1 is white in every palette that they name.
    a.sta_abs(0x2005)
    a.sta_abs(0x2005)
    a.bit_abs(0x2002)
    a.label("top")
    a.bit_abs(0x2002)
    a.bpl("top")
    a.lda_imm(0x0A)
    a.sta_abs(0x2001)
    a.lda_imm(value)
    a.label("again")
    a.sta_abs(address)
    a.jmp("again")
    code = a.finish()
    prg = bytearray(b"\xEA" * 0x8000)
    prg[0x6000:0x6000 + len(code)] = code
    prg[-6:] = b"\x00\xE0" * 3
    return ines(bytes(prg), _solid_tile(0) + _solid_tile(1), flags6=1)


class SlowRiseTests(BoardCase):
    def wrong_lines(self, address, value, alignment, *args):
        """The lines of the picture that show the other nametable."""
        image = program(address, value)
        rom, movie, picture = self.rom(image), os.path.join(self.dir.name, "a.rnm"), os.path.join(self.dir.name, "a.png")
        with open(movie, "wb") as out:
            out.write(make_rnm(image, ["f . ........ -"] * FRAMES, alignment=alignment))
        done = ratnes("run", rom, "--movie", movie, "--frames", FRAMES, "--png", picture, *args)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(picture, "rb") as drawn:
            _, _, rows = decode_png(drawn.read())
        usual = max(rows, key=rows.count)
        return [n for n, row in enumerate(rows) if row != usual]

    def positions(self, address, value, *args):
        """For each position of the clocks, whether lines are wrong: if so, every 21st."""
        found = []
        for alignment in range(4):
            wrong = self.wrong_lines(address, value, alignment, *args)
            with self.subTest(address=hex(address), value=value, alignment=alignment, args=args):
                if wrong:
                    self.assertLess(wrong[0], 22)
                    self.assertEqual(wrong, list(range(wrong[0], 240, 21)))
            found.append(bool(wrong))
        return found

    def test_a_bit_that_rises(self):
        """$01 to $2000: the bus has $20 before."""
        self.assertEqual(self.positions(0x2000, 0x01), [True, False, False, False])
        self.assertEqual(self.positions(0x2000, 0x01, "--slow-rise", "off"), [True, False, False, False])
        self.assertEqual(self.positions(0x2000, 0x01, "--slow-rise", "on"), [True, True, False, False])

    def test_a_bit_that_falls(self):
        """$00 to $2100: the bus has $21 before, and the CPU has nothing to raise."""
        for args in ((), ("--slow-rise", "on")):
            self.assertEqual(self.positions(0x2100, 0x00, *args), [True, False, False, False])

    def test_a_bit_that_was_there(self):
        """$01 to $2100: every byte on the bus names the same nametable."""
        self.assertEqual(self.positions(0x2100, 0x01, "--slow-rise", "on"), [False] * 4)

    def test_what_the_option_takes(self):
        done = ratnes("run", self.rom(program(0x2000, 1)), "--frames", 1, "--slow-rise", "maybe")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(b"--slow-rise", done.stderr)
