"""Tests for the Vs. System's own board, mapper 99 (`crates/cart/src/board/lone.rt`).

What they expect is worked out from https://www.nesdev.org/wiki/INES_Mapper_099 and
https://www.nesdev.org/wiki/Vs._System. They pin those texts, not a console.
"""
import unittest

from cart_helpers import BoardCase, nes2
from harness import ines, ratnes
from test_board_mmc1multi import rom
from test_board_mmc3ext import READ_PRG, TABLES, prg_rom
from test_board_mmc5 import _Asm


def image(prg=4, chr_pages=2, **more):
    size = {1: (13, 0), 2: (14, 0), 3: (13, 1), 4: (15, 0), 5: (13, 2), 6: (14, 1)}[prg]
    return nes2(prg_rom(prg), rom(2 * chr_pages, 4096), mapper=99, prg_exp=size, **more)


class VsBoardTests(BoardCase):
    def pages(self, prg, *cmds):
        got = self.run_cmds(image(prg), [*cmds, *READ_PRG])
        return [None if low == "--" else int(low, 16) for low in got[-8::2]]

    def test_prg(self):
        """Only the first socket's ROM can be a larger one, whose other half comes last in the image."""
        for data, page in (("04", 4), ("FF", 4), ("00", 0), ("FB", 0)):
            self.assertEqual(self.pages(5, "out " + data), [page, 1, 2, 3])
            self.assertEqual(self.pages(6, "out " + data), [page, 1, 2, 3])
            self.assertEqual(self.pages(4, "out " + data), [0, 1, 2, 3])
        self.assertEqual(self.pages(5), [0, 1, 2, 3])
        self.assertEqual(self.pages(5, "w 4016 04", "w 8000 04"), [0, 1, 2, 3])

    def test_empty_prg_sockets(self):
        """An image too small for the four sockets isn't there twice."""
        self.assertEqual(self.pages(3), [None, 0, 1, 2])
        self.assertEqual(self.pages(2, "out 04"), [None, None, 0, 1])
        self.assertEqual(self.pages(1), [None, None, None, 0])

    def test_chr(self):
        """The same pin picks 8 KiB of CHR; from an empty socket the PPU reads the address's low byte."""
        read = ["pr 0100", "pr 1100"]
        got = self.run_cmds(image(), [*read, "out 04", *read, "out 03", *read, "out 05", *read])
        self.assertEqual(got, "00 01 02 03 00 01 02 03".split())
        got = self.run_cmds(image(chr_pages=1), [*read, "out 04", *read, "pr 0A7E", "pr 1FA5", "out 00", *read])
        self.assertEqual(got, "00 01 00 00 7E A5 00 01".split())

    def test_ram(self):
        """2 KiB, four times over, even if the header asks for more."""
        for more in ({"prg_ram_shift": 5}, {"prg_ram_shift": 7}, {"prg_ram_shift": 0}):
            got = self.run_cmds(image(**more), ["w 6123 5A", "r 6123", "r 6923", "r 7123", "r 7923", "r 6124"])
            self.assertEqual(got, ["--"] * 5 if more == {"prg_ram_shift": 0} else ["5A"] * 4 + ["00"])

    def test_four_screens(self):
        """The nametables' RAM is the console's own, so no header changes it."""
        fill = ["pw %d%d00 %02X" % (2, low, value) for low, value in ((0, 0x11), (4, 0x22), (8, 0x33))] + ["pw 2C00 44"]
        for rom_image in (image(mirroring=0), image(mirroring=1), image(four_screen=True),
                          ines(prg_rom(4), rom(1, 8192), mapper=99)):
            self.assertEqual(self.run_cmds(rom_image, fill + TABLES), "11 22 33 44".split())

    def test_program(self):
        """A program's own write to $4016 reaches the board, beside the controllers' strobe."""
        a = _Asm(0xE200)
        a.sei(), a.cld(), a.ldx_imm(0xFF), a.txs()
        a.ldx_imm(0)
        for value in (0x00, 0x04, 0x03, 0x05):
            a.lda_imm(value), a.sta_abs(0x4016)
            a.lda_abs(0x8100), a.emit(0x95, 0x10), a.inx()
        a.label("end")
        a.jmp("end")
        prg = bytearray(prg_rom(5))
        code = a.finish()
        prg[3 * 8192 + 0x200:3 * 8192 + 0x200 + len(code)] = code
        prg[3 * 8192 + 0x1FFA:3 * 8192 + 0x2000] = a.labels["end"].to_bytes(2, "little") + b"\x00\xE2" + b"\x00\xE2"
        path = self.rom(nes2(bytes(prg), rom(1, 8192), mapper=99, prg_exp=(13, 2)))
        done = ratnes("run", path, "--frames", 1, "--peek", "0010,0011,0012,0013")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode().split()[-7::2], ["0010=00", "0011=04", "0012=00", "0013=04"])


if __name__ == "__main__":
    unittest.main()
