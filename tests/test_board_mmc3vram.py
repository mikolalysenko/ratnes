"""Tests for the MMC3 boards with more than CHR ROM for the PPU (`crates/cart/src/board/mmc3vram.rt`).

Each row gives register writes and what they must select, worked out from the register tables of
mappers 269, 356, 512 and 45 on the wiki. They pin those texts, not a console. The rows of 555
are what the program on its cartridge needs.
"""
import functools
import subprocess
import unittest

from cart_helpers import BoardCase, nes2
from harness import STATECHECK
from test_board_mmc3ext import (CHR, HORIZONTAL, MMC3, PRG, READ_PRG, TABLES, VERTICAL, low, patterns,
                                prg_rom)
from test_board_mmc3multi import up
from test_board_mmc3x import READ_CHR

# Where 269's page has the bits 7 to 0 of a tile's byte: the second row of its table.
STORED_AT = [int(bit) for bit in "70615243"]


def mixed(byte):
    """The byte that PRG ROM must hold for the PPU to read `byte`."""
    return sum((byte >> (7 - n) & 1) << at for n, at in enumerate(STORED_AT))


@functools.lru_cache(maxsize=1)
def program_with_tiles():
    """8 MiB: `prg_rom`, and at the start of each 1 KiB its number as the PPU must read it."""
    out = bytearray(prg_rom(1024))
    for page in range(8192):
        out[1024 * page] = mixed(page & 0xFF)
        out[1024 * page + 1] = mixed(page >> 8)
    return bytes(out)


def turn(*values, at=0x5000):
    """The four registers, one after the other at one address."""
    return ";".join("w %04X %02X" % (at, value) for value in values)


def turn6(*values):
    return turn(*values, at=0x6000)


# (mapper, writes after `MMC3`, 8 KiB pages of PRG, 1 KiB pages of CHR)
ROWS = [
    (269, "", PRG, CHR),
    (269, turn(0x80, 0x40, 0x0E, 0x30), up(64, low(PRG, 15, 0)), up(128, CHR)),
    # An outer line counts only where the MMC3's doesn't.
    (269, turn(0xFF, 0xFF, 0x0F, 0x00), up(192, PRG), CHR),
    (269, turn(0x35, 0x02, 0xA7, 0x7F), [0x102] * 4, [0x1A35] * 8),
    (269, turn(0x35, 0x02, 0x08, 0x3E), [3, 3, 2, 3], [0x34 | page & 1 for page in CHR]),
    (269, turn(0, 0, 0x5F, 0x80), up(512, PRG), up(0x500, CHR)),
    # A3 must be low. The fifth write is the first register's.
    (269, "w 5FF7 80;w 5007 40;w 5008 00;w 500F 00;w 5000 0E;w 5FF0 30;w 4000 00;w 6000 00",
     up(64, low(PRG, 15, 0)), up(128, CHR)),
    (269, turn(0x80, 0x40, 0x0E, 0x70, 0x00), up(0x140, low(PRG, 15, 0)), up(0x1000, CHR)),
    (356, turn6(0, 0, 0x2F, 0), PRG, CHR),
    (356, turn6(0x80, 0x40, 0x2E, 0x30), up(64, low(PRG, 15, 0)), up(128, CHR)),
    (356, turn6(0x80, 0xC0, 0x37, 0x3F), [0xC0] * 4, [0x180] * 8),
    (356, turn6(0, 0, 0x3F, 0x20), low(PRG, 31, 0), up(256, CHR)),
    # On 45 the upper bits of the third register are lines of PRG and CHR; here they aren't.
    (356, turn6(0, 0, 0xEF, 0), PRG, CHR),
    # The lock, and the two ways round it.
    (356, turn6(0x80, 0x40, 0x2E, 0x70, 0x00, 0x00), up(64, low(PRG, 15, 0)), up(128, CHR)),
    (356, turn6(0x80, 0x40, 0x2E, 0x70) + ";w 6FFF 00;" + turn6(0, 0x80, 0x2F, 0), up(128, PRG), CHR),
    (356, turn6(0x80, 0x40) + ";w 6001 00;" + turn6(0, 0x80, 0x2F, 0), up(128, PRG), CHR),
    (512, "", low(PRG, 31, 0), CHR),
    (512, "w 4100 01", low(PRG, 31, 0), CHR),
    (555, "", low(PRG, 7, 0), CHR),
    (555, "w 5800 08", low(PRG, 7, 0), CHR),
    (555, "w 5800 09", low(PRG, 15, 0), CHR),
    (555, "w 5800 0B", low(PRG, 31, 0), CHR[:5] + [0, 0, 0]),
    (555, "w 5800 0F", up(32, low(PRG, 31, 0)), up(128, CHR)),
    (555, "w 5BFF 0F;w 5C00 08;w 57FF 08;w 4800 08", up(32, low(PRG, 31, 0)), up(128, CHR)),
]


class Mmc3VramBoard(BoardCase):
    def image(self, mapper, **more):
        if mapper == 269:
            return nes2(program_with_tiles(), b"", mapper=269, **more)
        prg, chr_pages = {356: (256, 512), 512: (32, 128), 555: (64, 256)}[mapper]
        more.setdefault("chr_ram_shift", 7)
        return nes2(prg_rom(prg), patterns(chr_pages), mapper=mapper, **more)

    def pages(self, mapper, cmds):
        got = self.run_cmds(self.image(mapper), cmds + READ_PRG + READ_CHR)
        self.assertNotIn("err", got)
        got = [int(value, 16) for value in got]
        got = [first | second << 8 for first, second in zip(got[::2], got[1::2])]
        return got[:4], got[4:]

    def test_pages(self):
        for mapper, writes, prg, chr_pages in ROWS:
            with self.subTest(mapper=mapper, writes=writes):
                self.assertEqual(self.pages(mapper, MMC3 + [writes] * bool(writes)), (prg, chr_pages))

    def test_269_order_of_the_bits(self):
        """The page's formula, a bit at a time."""
        formula = {0x01: 0x40, 0x02: 0x10, 0x04: 0x04, 0x08: 0x01, 0x10: 0x02, 0x20: 0x08, 0x40: 0x20, 0x80: 0x80}
        rom = bytes(formula) + b"\xFF" + bytes(32768 - 9)
        got = self.run_cmds(nes2(rom, b"", mapper=269), ["pr %04X" % n for n in range(10)])
        self.assertEqual([int(value, 16) for value in got], list(formula.values()) + [0xFF, 0])

    def test_269_tiles_take_no_writes(self):
        cmds = MMC3 + ["pr 0000;pw 0000 A5;pr 0000"]
        self.assertEqual(self.run_cmds(self.image(269), cmds), ["10", "10"])

    def test_chr_ram(self):
        """8 KiB on the PPU's own lines, beside the ROM, which takes no writes."""
        for mapper, ram, rom in ((356, "w 6001 00;" + turn6(0, 0, 0x0F, 0), "w 6001 00;" + turn6(0, 0, 0x2F, 0)),
                                 (512, "w 4100 02", "w 4100 00"), (512, "w 4100 03", "w 4100 01")):
            cmds = MMC3 + [ram, "pw 0123 5A;pw 1C23 A5", "w 8000 00;w 8001 40;w 8000 05;w 8001 41", "pr 0123;pr 1C23",
                           rom, "pr 1800;pw 1800 77;pr 1800", ram, "pr 0123;pr 1C23;pr 1800"]
            with self.subTest(mapper=mapper, ram=ram):
                self.assertEqual(self.run_cmds(self.image(mapper), cmds), ["5A", "A5", "56", "56", "5A", "A5", "00"])

    def test_nametables(self):
        """Four on the cartridge, and the console's two, which the MMC3 arranges."""
        fill = ["pw 2000 11;pw 2C00 22"]
        for mapper, own, plain in ((356, "w 6001 00;" + turn6(0, 0, 0x4F, 0), "w 6001 00"),
                                   (512, "w 4100 01", "w 4100 00"), (512, "w 4100 01", "w 4100 03")):
            cmds = ["w A000 00", plain] + fill + [own, "pw 2000 33;pw 2400 44;pw 2800 55;pw 2FFF 66"]
            cmds += TABLES[:3] + ["pr 2FFF", plain] + TABLES + ["w A000 01"] + TABLES + [own] + TABLES[:3] + ["pr 2FFF"]
            wanted = ["33", "44", "55", "66"]
            with self.subTest(mapper=mapper, plain=plain):
                got = self.run_cmds(self.image(mapper), cmds)
                self.assertEqual(got, wanted + VERTICAL.split() + HORIZONTAL.split() + wanted)
        for way, wanted in ((0, VERTICAL), (1, HORIZONTAL)):
            got = self.run_cmds(self.image(269), ["w A000 00"] + fill + ["w A000 %02X" % way] + TABLES)
            self.assertEqual(got, wanted.split())

    def test_512_register(self):
        """Mask $C100, below the RAM."""
        for writes, ram in (("w 4100 02", True), ("w 5FFF 02", True), ("w 4200 02", False), ("w 4000 02", False),
                            ("w 6100 02", False), ("w 4100 02;w 4100 01", False)):
            got = self.run_cmds(self.image(512, prg_ram_shift=7), MMC3 + [writes, "pr 0000"])
            self.assertEqual(got, ["00" if ram else "10"], writes)

    def test_555_chr_ram(self):
        """As on TQROM: 1 KiB pages of 8 KiB, by the MMC3's lines."""
        page = "w 8000 02;w 8001 %02X"
        cmds = MMC3 + ["w 5800 0B", page % 0x43, "pw 1000 5A", page % 0x44, "pw 1000 A5", page % 0x4B, "pr 1000",
                       page % 0x04, "pr 1000;pw 1000 77;pr 1000", "w 5800 0F", page % 0x43, "pr 1000"]
        self.assertEqual(self.run_cmds(self.image(555), cmds), ["5A", "04", "04", "C3"])

    def test_555_ram(self):
        """2 KiB at $5000, apart from the 8 KiB at $6000 and from the MMC3's switch."""
        cmds = ["w A001 80;w 5000 11;w 57FF 22;w 6000 33;w 67FF 44", "r 5000;r 57FF;r 6000;r 67FF",
                "w A001 00;w 5000 55", "r 5000;r 6000;r 4FFF;r 5C00"]
        got = self.run_cmds(self.image(555, prg_ram_shift=8), cmds)
        self.assertEqual(got, ["11", "22", "33", "44", "55", "--", "--", "--"])

    def test_555_timer(self):
        """Bit 7 of $5A00 when the time is up; the desk's two bits are 0. Bit 3 of $5800 low clears it."""
        due = 0x28000000
        steps, rest = divmod(due - 1, 1000000)
        run = ["clk 1000000"] * steps + ["clk %d" % rest]
        cmds = ["clk 1000;r 5A00;w 5800 08"] + run + ["r 5A00;clk 1;r 5A00;w 5800 09;r 5A00;clk 1000;r 5A00"]
        cmds += ["w 5800 00;r 5A00;clk 1;r 5A00;w 5800 08;clk 1000;r 5A00"]
        got = self.run_cmds(self.image(555), cmds)
        self.assertEqual(got, ["58", "58", "D8", "D8", "D8", "D8", "58", "58"])

    def test_ram(self):
        """269's as the MMC3 has it, 512's always there, and 356's registers in its place."""
        for mapper, wanted in ((269, ["5A", "--", "5A"]), (356, ["--"] * 3), (512, ["5A", "A5", "A5"]),
                               (555, ["5A", "--", "5A"])):
            cmds = ["w A001 80;w 6123 5A;r 6123", "w A001 00;w 6123 A5;r 6123", "w A001 C0;w 6123 A5;r 6123"]
            self.assertEqual(self.run_cmds(self.image(mapper, prg_ram_shift=7), cmds), wanted, mapper)

    def test_resets(self):
        self.assertEqual(self.pages(269, MMC3 + [turn(0x80, 0x40, 0x0E, 0x30, 0x11), "rst 0"]), (PRG, CHR))
        cmds = MMC3 + [turn6(0x80, 0x40, 0x2E, 0x70), "rst 0", turn6(0, 0x80, 0x2F, 0)]
        self.assertEqual(self.pages(356, cmds), (up(128, PRG), CHR))
        self.assertEqual(self.run_cmds(self.image(512), MMC3 + ["w 4100 02;pw 0000 5A;rst 0;pr 0000"]), ["5A"])
        self.assertEqual(self.pages(555, MMC3 + ["w 5800 0F", "rst 0"]), (up(32, low(PRG, 31, 0)), up(128, CHR)))

    def test_interrupts(self):
        for mapper in (269, 356, 512, 555):
            cmds = ["w C000 01;w C001 00;w E001 00"] + ["pa 0000;clk 12;pa 1000;irq"] * 2
            self.assertEqual(self.run_cmds(self.image(mapper), cmds), ["0", "1"], mapper)

    def test_state_round_trip(self):
        for mapper in (269, 356, 512, 555):
            with self.subTest(mapper=mapper):
                # Without the tiles, which the CPU would run.
                plain = nes2(prg_rom(1024), b"", mapper=269, prg_ram_shift=7)
                path = self.rom(plain if mapper == 269 else self.image(mapper, prg_ram_shift=7))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
