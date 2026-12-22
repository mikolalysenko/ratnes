"""Tests for the boards with J.Y. Company's ASIC (`crates/cart/src/board/jy.rt`).

Each row gives register writes and what they must select, worked out from the register tables of
https://www.nesdev.org/wiki/J.Y._Company_ASIC and of the mapper pages listed in `jy.rt`. They pin
the wiki's text, not a console.
"""
import subprocess
import unittest

from cart_helpers import BoardCase
from harness import STATECHECK, ines
from test_board_mmc3multi import board_image, commands, quad, up
from test_board_mmc3x import READ_CHR, READ_PRG, chr_rom
from test_board_paged import prg_rom

BANKS = ["w 8000 05", "w 8001 09", "w 8002 12", "w 8003 07"] + [
    "w 900%d %d%d" % (n, n + 1, n) for n in range(8)]
SET = BANKS + ["w D000 1A"]                              # 8 KiB of PRG, 1 KiB of CHR
CHR = [0x10, 0x21, 0x32, 0x43, 0x54, 0x65, 0x76, 0x87]
WHOLE, HALF, SMALL = [5, 9, 0x12, 0x3F], [5, 9, 0x12, 0x1F], [5, 9, 2, 0x0F]
CHR_SMALL = CHR[:7] + [7]


def runs(size, *banks):
    """The pages of CHR banks of `size` KiB, within 256 KiB."""
    return [(bank * size + n) & 0xFF for bank in banks for n in range(size)]


# (mapper, writes, PRG pages seen, CHR pages seen)
ROWS = [
    (209, "", WHOLE, CHR),
    (209, "w D000 1E", [5, 9, 0x12, 7], CHR),
    (209, "w 8000 85;w 8003 47;w D000 1E", [5, 9, 0x12, 7], CHR),
    # Mode 3 turns bits 0 to 6 round: 5 is $50, 9 is $48, $12 is $24, 7 is $70.
    (209, "w D000 1B", [0x10, 0x08, 0x24, 0x3F], CHR),
    (209, "w D000 1F", [0x10, 0x08, 0x24, 0x30], CHR),
    (209, "w D000 19", [18, 19, 62, 63], CHR),
    (209, "w D000 1D", [18, 19, 14, 15], CHR),
    (209, "w D000 18", quad(60), CHR),
    (209, "w D000 1C", quad(28), CHR),
    # Banks of 8, 4 and 2 KiB of CHR.
    (209, "w 9000 2A;w D000 02", WHOLE, runs(8, 0x2A)),
    (209, "w 9000 2A;w D000 02;w D003 20", WHOLE, up(0x100, runs(8, 0x2A))),
    (209, "w D000 0A", WHOLE, runs(4, 0x10, 0x54)),
    (209, "w D000 12", WHOLE, runs(2, 0x10, 0x32, 0x54, 0x76)),
    # The MMC4's latches, and what turns them.
    (209, "w D000 0A;pr 0FE8", WHOLE, runs(4, 0x10, 0x54)),
    (209, "w D000 0A;w D003 80;pr 0FE8", WHOLE, runs(4, 0x32, 0x54)),
    (209, "w D000 0A;w D003 80;pr 1FEF", WHOLE, runs(4, 0x10, 0x76)),
    (209, "w D000 0A;w D003 80;pr 0FEC;pr 1FE8;pr 0FDF", WHOLE, runs(4, 0x10, 0x76)),
    (209, "w D000 0A;w D003 80;pr 0FE7;pr 0FF0;pr 1FD8;pa 0FE8;pr 2FE8", WHOLE, runs(4, 0x10, 0x54)),
    (209, "w D003 80;pr 0FE8;pr 1FE8", WHOLE, CHR),
    # Outer banks: PRG in bits 1 and 2; CHR in bits 0, 3 and 4, or without bit 0 as 512 KiB.
    (209, "w D003 02", up(0x40, WHOLE), CHR),
    (209, "w D003 04", up(0x80, WHOLE), CHR),
    (209, "w D003 01", WHOLE, up(0x100, CHR)),
    (209, "w D003 08", WHOLE, up(0x200, CHR)),
    (209, "w D003 10", WHOLE, up(0x400, CHR)),
    (209, "w A000 03", WHOLE, CHR),
    (209, "w A000 03;w D003 21", WHOLE, [0x110] + CHR[1:]),
    (209, "w A007 01;w D003 28", WHOLE, up(0x200, CHR[:7] + [0x187])),
    # The CPU's A11 must be low, but for the boards that don't wire it.
    (209, "w 8800 01;w 9800 01;w A800 01;w D800 02;w D803 02", WHOLE, CHR),
    (209, "w 87FC 01;w 97F8 02;w D7FF 02", up(0x40, [1] + WHOLE[1:]), [2] + CHR[1:]),
    (35, "w D003 02", up(0x40, WHOLE), CHR),
    (211, "w D003 0C", up(0x80, WHOLE), up(0x200, CHR)),
    (90, "w D003 0D", up(0x80, WHOLE), up(0x300, CHR)),
    (281, "", HALF, CHR),
    (281, "w D003 02", up(0x40, HALF), up(0x200, CHR)),
    (281, "w D803 21;w A000 01", up(0x20, HALF), up(0x100, CHR)),
    (282, "w D003 04", up(0x40, HALF), CHR),
    (282, "w D003 09", HALF, up(0x100, CHR)),
    (282, "w D003 1A", up(0x20, HALF), up(0x200, CHR)),
    (282, "w D003 39;w A000 01", HALF, up(0x200, [0x110] + CHR[1:])),
    (295, "", SMALL, CHR_SMALL),
    (295, "w D003 03", up(0x30, SMALL), up(0x180, CHR_SMALL)),
    (295, "w D003 06", up(0x60, SMALL), up(0x300, CHR_SMALL)),
    (358, "w D003 05", up(0x40, HALF), up(0x300, CHR)),
    (363, "w D003 05", up(0x40, HALF), up(0x300, CHR)),
    (358, "w D003 25", up(0x40, HALF), up(0x200, CHR)),
    (358, "w D803 05", HALF, CHR),
    (386, "w D003 0A", up(0x60, HALF), CHR),
    (386, "w D003 02", up(0x20, HALF), CHR),
    (386, "w D003 05", HALF, up(0x300, CHR)),
    (386, "w D003 25", HALF, up(0x200, CHR)),
    (387, "w D003 0A", up(0x30, SMALL), CHR),
    (387, "w D003 08", up(0x20, SMALL), CHR),
    (387, "w D003 05", SMALL, up(0x300, CHR)),
    (388, "w D003 04", up(0x20, HALF), CHR),
    (388, "w D003 08", up(0x40, HALF), CHR),
    (388, "w D003 03", HALF, up(0x300, CHR)),
    (388, "w D003 23", HALF, up(0x200, CHR)),
    # 421 is known from other emulators' answers only.
    (421, "", HALF, CHR),
    (421, "w D003 01", HALF, up(0x100, CHR)),
    (421, "w D003 02", up(0x20, HALF), up(0x200, CHR)),
    # Bit 2: 512 KiB for the bank registers, and bit 1 then does nothing.
    (421, "w D003 04", up(0x40, WHOLE), CHR),
    (421, "w D003 06", up(0x40, WHOLE), up(0x200, CHR)),
    (421, "w 8001 21;w D003 02", [0x25, 0x21, 0x32, 0x3F], up(0x200, CHR)),
    (421, "w 8001 21;w D003 04", [0x45, 0x61, 0x52, 0x7F], CHR),
    (421, "w D003 F8", HALF, CHR),
    (421, "w A000 03", HALF, [0x110] + CHR[1:]),
    (421, "w A000 03;w D003 21", HALF, up(0x100, CHR)),
    (397, "w D003 05", up(0x40, HALF), up(0x280, CHR_SMALL)),
    (397, "w D003 02", up(0x20, HALF), up(0x100, CHR_SMALL)),
]
MAPPERS = sorted({row[0] for row in ROWS})
TABLES = ["pr 2000", "pr 2400", "pr 2800", "pr 2C00"]
FILL = ["w D001 00", "pw 2000 11", "pw 2400 22"]


class JyBoard(BoardCase):
    def image(self, mapper, **more):
        return board_image(mapper, 0, 256, 2048, **more)

    def test_pages(self):
        for mapper, writes, wanted_prg, wanted_chr in ROWS:
            with self.subTest(mapper=mapper, writes=writes):
                got = self.run_cmds(self.image(mapper), SET + commands(writes) + READ_PRG + READ_CHR)
                self.assertNotIn("err", got)
                got = [int(v, 16) for v in got][-20:]
                self.assertEqual((got[:4], [lo | hi << 8 for lo, hi in zip(got[4::2], got[5::2])]),
                                 (wanted_prg, wanted_chr))

    def test_power_on(self):
        """The last 32 KiB of the first outer bank."""
        for mapper, last in ((209, 63), (281, 31), (295, 15)):
            got = self.run_cmds(self.image(mapper), READ_PRG)
            self.assertEqual([int(v, 16) for v in got], quad(last - 3))

    def test_rom_at_6000(self):
        for writes, wanted in (("w D000 9A", "07"), ("w D000 9E", "07"), ("w D000 99", "0F"), ("w D000 98", "1F"),
                               ("w D000 98;w D003 02", "5F")):
            with self.subTest(writes=writes):
                got = self.run_cmds(self.image(209, prg_ram_shift=7), SET + [writes, "w 6100 5A", "r 6100", "r 7100"])
                self.assertEqual(got[0], wanted)
                self.assertEqual(got[1], "FF")

    def test_ram_at_6000(self):
        """Writes reach the RAM only while the ROM isn't there; without RAM the bus is open."""
        got = self.run_cmds(self.image(209, prg_ram_shift=7),
                            SET + ["w 6100 5A", "w D000 9A", "w 6100 A5", "r 6100", "w D000 1A", "r 6100"])
        self.assertEqual(got, ["07", "5A"])
        self.assertEqual(self.run_cmds(self.image(209), SET + ["w 6100 5A", "r 6100"]), ["--"])

    def test_nametables(self):
        for mapper in MAPPERS:
            for value, wanted in (("00", "11 22 11 22"), ("01", "11 11 22 22"), ("02", "11 11 11 11"),
                                  ("03", "22 22 22 22")):
                with self.subTest(mapper=mapper, value=value):
                    got = self.run_cmds(self.image(mapper), FILL + ["w D001 " + value] + TABLES)
                    self.assertEqual(got, wanted.split())

    def test_chosen_nametables(self):
        """$D001 bit 3 gives each nametable a page of the console's RAM, but not on 90 and 388."""
        pages = ["w B000 00", "w B001 01", "w B002 FF", "w B003 FE", "w D001 09"]
        for mapper in MAPPERS:
            with self.subTest(mapper=mapper):
                wanted = "11 11 22 22" if mapper in (90, 388) else "11 22 22 11"
                self.assertEqual(self.run_cmds(self.image(mapper), FILL + pages + TABLES), wanted.split())
                got = self.run_cmds(self.image(mapper), FILL + pages + ["pw 2800 33"] + TABLES)
                self.assertEqual(got, ("11 11 33 33" if mapper in (90, 388) else "11 33 33 11").split())

    def test_rom_nametables(self):
        """From CHR ROM: all four, or those whose bit 7 differs from $D002's."""
        pages = ["w B000 92", "w B001 01", "w B002 80", "w B003 13", "w B004 01"]
        for mapper, writes, wanted in (
            (209, "w D000 7A", "92 01 80 13"), (209, "w D000 5A", "11 22 11 22"), (209, "w D000 3A", "92 22 80 22"),
            (209, "w D000 3A;w D002 80", "11 01 11 13"), (90, "w D000 7A", "11 22 11 22"),
            (388, "w D000 3A", "11 22 11 22"), (295, "w D000 7A", "12 01 00 13"),
        ):
            with self.subTest(mapper=mapper, writes=writes):
                got = self.run_cmds(self.image(mapper), SET + FILL + pages + commands(writes) + TABLES)
                self.assertEqual(got, wanted.split())
        got = self.run_cmds(self.image(209), SET + pages + ["w D000 7A", "w D003 20", "pr 2000", "pr 23C1"])
        self.assertEqual(got, ["92", "01"], "page $192")

    def test_rom_nametables_take_no_writes(self):
        got = self.run_cmds(self.image(209), SET + FILL + ["w D000 7A", "pw 2000 77", "pw 2400 88", "w D000 1A"] + TABLES)
        self.assertEqual(got, "11 22 11 22".split())

    def test_chr_ram(self):
        """$D002 bit 6 lets the PPU write."""
        image = board_image(209, 0, 64, 0, chr_ram_shift=7)
        got = self.run_cmds(image, SET + ["pw 0005 5A", "pr 0005", "w D002 40", "pw 0005 5A", "pr 0005", "w D002 00",
                                          "pw 0005 A5", "pr 0005"])
        self.assertEqual(got, ["00", "5A", "5A"])

    def test_multiplier(self):
        """The product after eight cycles; the adder and the test byte."""
        for mapper in (35, 90, 209, 211, 358, 421):
            for a, b in ((0x7B, 0xC9), (0xFF, 0xFF), (0x01, 0x80), (0x00, 0xFF)):
                got = self.run_cmds(self.image(mapper), ["w 5800 %02X" % a, "w 5801 %02X" % b, "clk 8", "r 5800", "r 5801",
                                                         "clk 50", "r 5FF8", "r 5FF9"])
                self.assertEqual(got, ["%02X" % (a * b & 0xFF), "%02X" % (a * b >> 8)] * 2)
        got = self.run_cmds(self.image(209), ["w 5802 F0", "w 5802 20", "r 5802", "w 5803 5A", "r 5802", "r 5803"])
        self.assertEqual(got, ["10", "00", "5A"])

    def test_multiplier_keeps_the_factor(self):
        got = self.run_cmds(self.image(209), ["w 5800 11", "w 5801 22", "clk 8", "w 5801 03", "clk 8", "r 5800", "r 5801"])
        self.assertEqual(got, ["33", "00"])

    def test_multiplier_needs_a11(self):
        got = self.run_cmds(self.image(281), ["w 5800 11", "w 5801 22", "clk 8", "r 5801", "w 5803 5A", "r 5803"])
        self.assertEqual(got, ["--", "--"])

    def test_solder_pads(self):
        self.assertEqual(self.run_cmds(self.image(209), ["r 5000", "r 5400", "r 5C00", "r 5001", "r 4FFF"]),
                         ["00", "00", "00", "--", "--"])

    def counted(self, setup, clock, count):
        """Whether the line is low after `count` and one fewer of `clock`."""
        run = lambda n: self.run_cmds(self.image(209), commands(setup) + commands(clock) * n + ["irq"])[-1]
        return run(count - 1), run(count)

    def test_irq_sources(self):
        """Up from $FE with the small prescaler: the 16th clock wraps the counter."""
        for source, clock in ((4, "clk 1"), (5, "pa 1000;pa 0000"), (6, "pr 0000"), (7, "w 5000 00")):
            with self.subTest(source=source):
                setup = "w C001 4%d;w C004 00;w C005 FE;w C003 00" % source
                self.assertEqual(self.counted(setup, clock, 16), ("0", "1"))
        # A12 that stays high counts once.
        self.assertEqual(self.counted("w C001 45;w C004 07;w C005 FF;w C003 00;pa 1000;pa 1FFF", "pa 1000", 9), ("1", "1"))
        self.assertEqual(self.counted("w C001 45;w C004 06;w C005 FF;w C003 00;pa 1000;pa 1FFF", "pa 1000", 9), ("0", "0"))

    def test_irq_directions(self):
        """Down: the prescaler wraps from 0 to all ones, and so does the counter."""
        for setup, count in (
            ("w C001 84;w C004 00;w C005 01;w C003 00", 9), ("w C001 80;w C004 02;w C005 00;w C003 00", 3),
            ("w C001 40;w C004 FD;w C005 FF;w C003 00", 3), ("w C001 40;w C004 00;w C005 FF;w C000 01", 256),
            ("w C001 44;w C006 FF;w C004 02;w C005 00;w C003 00", 3),
        ):
            with self.subTest(setup=setup):
                self.assertEqual(self.counted(setup, "clk 1", count), ("0", "1"))
        for off in ("w C001 04", "w C001 C4", "w C002 00", "w C000 00"):
            got = self.run_cmds(self.image(209), ["w C001 44", "w C005 FF", "w C003 00", off, "clk 600", "irq"])
            self.assertEqual(got, ["0"], off)

    def test_irq_acknowledge(self):
        """Turning it off drops the line and clears the prescaler; the counter goes on from where it was."""
        ready = ["w C001 44", "w C004 07", "w C005 FF", "w C003 00", "clk 1", "irq"]
        for off in ("w C000 00", "w C002 FF", "w CFFA 00"):
            with self.subTest(off=off):
                got = self.run_cmds(self.image(209), ready + ["clk 3", off, "irq", "w C003 00", "irq", "w C005 FF", "clk 7",
                                                              "irq", "clk 1", "irq"])
                self.assertEqual(got, ["1", "0", "0", "0", "1"])
        self.assertEqual(self.run_cmds(self.image(209), ready + ["w C003 00", "irq"]), ["1", "1"])

    def test_reset_keeps_the_registers(self):
        for mapper in MAPPERS:
            for lockout in "01":
                got = self.run_cmds(self.image(mapper), SET + ["w D003 02"] + READ_PRG + ["rst " + lockout] + READ_PRG)
                self.assertEqual(got[:4], got[4:])

    def test_ines_header(self):
        """The four numbers below 256 need no NES 2.0 header; their RAM is the usual 8 KiB."""
        for mapper in (35, 90, 209, 211):
            image = ines(prg_rom(32), chr_rom(256), mapper=mapper)
            got = self.run_cmds(image, SET + ["w 6100 5A", "r 6100"] + READ_PRG)
            self.assertEqual(got, ["5A", "05", "09", "12", "1F"])

    def test_state_round_trip(self):
        for mapper in MAPPERS:
            with self.subTest(mapper=mapper):
                path = self.rom(board_image(mapper, 0, 64, 256))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
