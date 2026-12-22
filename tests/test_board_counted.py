"""Tests for the boards with an interrupt counter of their own (`crates/cart/src/board/counted.rt`).

Each row gives register writes and what they must select, worked out from the register tables of
mappers 83, 91, 104, 117, 168, 264, 328, 359, 471, 526 and 540 on the wiki. They pin those texts,
not a console.
"""
import subprocess
import unittest

from cart_helpers import BoardCase, nes2
from harness import STATECHECK, ines
from test_board_mmc3ext import HORIZONTAL, LOWER, READ_PRG, TABLES, UPPER, VERTICAL, image, prg_rom
from test_board_mmc3multi import up
from test_board_mmc3x import READ_CHR

REGS = [0x10, 0x22, 0x34, 0x46, 0x58, 0x6A, 0x7C, 0x8E]
PLAIN = list(range(8))


def writes(first, values, step=1):
    return ";".join("w %04X %02X" % (first + step * n, value) for n, value in enumerate(values))


def pairs(values):
    """2 KiB banks as the 1 KiB pages they hold."""
    return [2 * value + half for value in values for half in (0, 1)]


CONY = writes(0x8310, REGS)
CONY_264 = writes(0x8C10, REGS)
WIDE = pairs([0x10, 0x22, 0x7C, 0x8E])
CHR_91 = writes(0x6000, REGS[:4])
CHR_359 = writes(0xA000, REGS[:4]) + ";" + writes(0xB000, REGS[4:])
PRG_359 = "w 8000 05;w 8001 09;w 8002 2B"
LOW = [value & 0x7F for value in REGS]

# 104's registers take writes once the capacitor on the board is charged.
FREE = "clk 131072;"

# (mapper, submapper, writes, PRG pages seen, CHR pages seen)
ROWS = [
    (83, 0, CONY + ";w 8000 05", [10, 11, 30, 31], REGS),
    (83, 0, CONY + ";w 8000 15", [42, 43, 62, 63], REGS),
    (83, 0, CONY + ";w 8000 15;w 8100 08", [42, 43, 42, 43], REGS),
    (83, 0, CONY + ";w 8000 15;w 8100 10;w 8300 03;w 8301 14;w 8302 05", [35, 52, 37, 63], REGS),
    (83, 0, CONY + ";w 8000 15;w 8100 18;w 8300 03;w 8301 14;w 8302 05", [35, 52, 37, 63], REGS),
    # What the chip decodes: A9 and A8, with A4 and A3 for the banks.
    (83, 0, "w B0FF 15;w 9DFF 10;w 87E8 03;w 8301 14;w FFEE 05;w 83F2 77", [35, 52, 37, 63], [0, 0, 0x77, 0, 0, 0, 0, 0]),
    (83, 0, "w 4100 15;w 6000 15;w 7310 15", [0, 1, 30, 31], [0] * 8),
    (83, 1, CONY + ";w 8000 15", [42, 43, 62, 63], WIDE),
    (83, 2, CONY + ";w 8000 15", [42, 43, 62, 63], up(0x100, REGS)),
    (83, 2, CONY + ";w 8000 F5", [106, 107, 126, 127], up(0x300, REGS)),
    (83, 2, CONY + ";w 8000 C5", [10, 11, 30, 31], REGS),
    (83, 3, CONY + ";w 8000 45", [10, 11, 14, 15], up(0x100, REGS)),
    (83, 3, CONY + ";w 8000 D5", [42, 43, 46, 47], up(0x300, REGS)),
    (83, 3, "w 8000 15;w 8100 10;w 8300 03;w 8301 14;w 8302 05", [35, 36, 37, 47], None),
    (264, 0, CONY_264 + ";w 8000 15", [42, 43, 46, 47], WIDE),
    (264, 0, CONY_264 + ";w 8000 15;w 8400 10;w 8C00 03;w 8C01 14;w 8C02 05", [35, 36, 37, 47], WIDE),
    (264, 0, "w 8300 15", [42, 43, 46, 47], None),
    (91, 0, CHR_91 + ";w 7000 05;w 7001 09", [5, 9, 14, 15], pairs(REGS[:4])),
    (91, 0, CHR_91 + ";w 7004 15;w 7005 19;w 8006 00", up(48, [5, 9, 14, 15]), pairs(REGS[:4])),
    (91, 0, CHR_91 + ";w 7000 05;w 7001 09;w 8003 00", up(16, [5, 9, 14, 15]), up(0x200, pairs(REGS[:4]))),
    (91, 0, "w 6004 10;w 6007 22;w A001 00", None, pairs([0x10, 0, 0, 0x22])),
    (91, 1, CHR_91 + ";w 7000 15;w 7001 29;w 8007 00", [0x15, 0x29, 254, 255], pairs(REGS[:4])),
    (91, 1, "w 6004 10;w 7005 22;w 6FF9 33", [0, 0, 254, 255], pairs([0, 0x33, 0, 0])),
    (117, 0, writes(0xA000, REGS + [1] * 8) + ";w 8000 05;w 8001 19;w 8002 8B;w 8003 77", [5, 0x19, 0x8B, 255], REGS),
    (359, 0, CHR_359 + ";" + PRG_359, [5, 9, 43, 63], LOW),
    (359, 0, CHR_359 + ";" + PRG_359 + ";w 9001 41", [5, 9, 11, 31], REGS),
    (359, 0, CHR_359 + ";" + PRG_359 + ";w 9001 02", [5, 9, 43, 47], LOW),
    (359, 0, CHR_359 + ";" + PRG_359 + ";w 9001 03;w 9000 38;w 9003 03", up(112, [5, 9, 11, 15]), up(0x180, LOW)),
    (359, 0, CHR_359 + ";w 8FF4 05;w 9FF7 02", [5, 0, 0, 63], up(0x100, LOW)),
    (540, 0, CHR_359 + ";" + PRG_359 + ";w 9001 43", [5, 9, 11, 15], WIDE),
    (104, 0, FREE, [0, 1, 30, 31], PLAIN),
    (104, 0, FREE + "w C000 05;w BFFF 03", up(96, [10, 11, 30, 31]), PLAIN),
    (104, 0, FREE + "w FFFF F5;w 8000 F4", up(128, [10, 11, 30, 31]), PLAIN),
    # Bit 3 locks the game and not its bank.
    (104, 0, FREE + "w 8000 0A;w 8000 01;w C000 07", up(64, [14, 15, 30, 31]), PLAIN),
    (104, 0, FREE + "w 6000 03;w 7FFF 03", [0, 1, 30, 31], PLAIN),
    # The menu's own write at $8927 in cycle 101,077, which has to come to nothing.
    (104, 0, "clk 101077;w 8927 0C;w C000 05", [0, 1, 30, 31], PLAIN),
    (104, 0, "clk 101077;w 8927 0C;" + FREE + "w 8000 01", up(32, [0, 1, 30, 31]), PLAIN),
    (328, 0, "w 8000 FF;w C000 FF", [0, 1, 2, 3], PLAIN),
    (471, 0, "", [0, 1, 2, 3], PLAIN),
    (471, 0, "w 8001 00", [4, 5, 6, 7], up(8, PLAIN)),
    (471, 0, "w FFFF 00;w 9000 FF", [0, 1, 2, 3], PLAIN),
    (471, 0, "w 7FFF 00", [0, 1, 2, 3], PLAIN),
    (526, 0, writes(0x8000, REGS + [5, 9, 0x2B, 0x11]), [5, 9, 0x2B, 0x11], REGS),
    (526, 0, "w 800C 77;w 800E 77;w FFF9 09", [0, 9, 0, 255], [0] * 8),
]
ALL = [(83, 0), (83, 1), (83, 2), (83, 3), (91, 0), (91, 1), (117, 0), (168, 0), (264, 0), (359, 0), (471, 0),
       (526, 0), (540, 0), (104, 0), (328, 0)]
FILL = ["pw 2000 11", "pw 2C00 22"]
RISE = ["pa 0000", "pa 1000"]
LINE = ["pa 0000", "clk 20", "pa 1000"]


class CountedBoard(BoardCase):
    def test_pages(self):
        for mapper, submapper, cmds, wanted_prg, wanted_chr in ROWS:
            with self.subTest(mapper=mapper, submapper=submapper, writes=cmds):
                got = self.run_cmds(image(mapper, submapper), [cmds] + READ_PRG + READ_CHR)
                self.assertNotIn("err", got)
                got = [int(v, 16) for v in got]
                pages = [low | high << 8 for low, high in zip(got[::2], got[1::2])]
                if wanted_prg is not None:
                    self.assertEqual(pages[:4], wanted_prg)
                if wanted_chr is not None:
                    self.assertEqual(pages[4:], wanted_chr)

    def test_rom_at_6000(self):
        for mapper, submapper, cmds, wanted in (
            (83, 0, "w 8303 13;r 6100;w 8100 20;r 6100;w 8000 15;r 6100", "-- 13 33"),
            (83, 1, "w 8303 13;w 8100 20;r 6100", "13"), (83, 3, "w 8303 13;w 8100 20;r 6100", "03"),
            (264, 0, "w 8C03 13;r 6100;w 8400 20;r 6100;w 8000 15;r 6100", "-- 03 23"),
            (359, 0, "w 8003 27;r 6100;w 9001 01;r 6100;w 9000 08;r 6100", "27 07 17"),
            (540, 0, "w 8003 27;r 6100", "27"), (91, 0, "r 6100", "--"), (168, 0, "r 6100", "--"),
        ):
            with self.subTest(mapper=mapper, submapper=submapper, writes=cmds):
                self.assertEqual(self.run_cmds(image(mapper, submapper, prg_ram_shift=9), [cmds]), wanted.split())

    def test_ram(self):
        for mapper, submapper, cmds, wanted in (
            # 32 KiB, and the bit for ROM at $6000 does nothing.
            (83, 2, "w 6100 11;w 8000 40;w 6100 22;w 8000 C0;w 7100 33;r 6100;r 7100;w 8000 00;r 6100;w 8100 20;r 6100",
             "00 33 11 11"),
            (83, 0, "w 6100 11;r 6100", "--"),
            # The solder pads and the four bytes in the chip.
            (83, 0, "w 5100 11;w 5103 44;r 5100;r 5103;r 5101;r 5000;r 5104;r 4100", "11 44 00 00 -- --"),
            (264, 0, "w 5400 11;w 5403 44;r 5400;r 5403;r 5000;r 5100", "11 44 00 00"),
            (91, 0, "w 5100 11;r 5100;r 5000", "-- --"), (359, 0, "r 5100", "--"),
            (117, 0, "w 6100 11;r 6100", "11"), (471, 0, "w 6100 11;r 6100", "11"), (526, 0, "w 6100 11;r 6100", "11"),
        ):
            with self.subTest(mapper=mapper, submapper=submapper, writes=cmds):
                self.assertEqual(self.run_cmds(image(mapper, submapper, prg_ram_shift=9), [cmds]), wanted.split())

    def test_168(self):
        """PRG in 16 KiB, CHR RAM in 4 KiB, of which the half with the battery starts protected."""
        for rom in (nes2(prg_rom(8), b"", mapper=168, chr_ram_shift=10), ines(prg_rom(8), b"", mapper=168)):
            for cmds, wanted in (
                ("r 8100;r A100;r C100;r E100", "00 01 06 07"),
                ("w 8000 40;r 8100;r A100;r C100;w BFFF 80;r 8100;w 7FFF 00;r 8100", "02 03 06 04 04"),
                ("pw 1000 5A;w 8000 07;pw 1000 A5;pr 0000;pr 1000;w 8000 00;pr 1000", "5A A5 5A"),
                ("w 8000 08;pw 1034 5A;pr 1034;w C000 04;pr 1034;w C000 00;pr 1034;pw 1034 5A;pr 1034", "34 34 00 5A"),
                # Of the nine bits that the boards could look at, D2 counts.
                ("w 8000 0F;w F080 FB;w F000 00;pr 1034;w F080 FF;w F000 00;pr 1034;w F080 FF;pr 1034", "34 00 00"),
            ):
                with self.subTest(writes=cmds):
                    self.assertEqual(self.run_cmds(rom, [cmds]), wanted.split())

    def test_359_with_chr_ram(self):
        rom = nes2(prg_rom(64), b"", mapper=359, chr_ram_shift=7)
        self.assertEqual(self.run_cmds(rom, ["pw 0401 5A", "w A001 05", "w 9003 01", "pr 0401"]), ["5A"])

    def test_nametables(self):
        four = (VERTICAL, HORIZONTAL, LOWER, UPPER)
        rows = [(83, sub, "w 8100 %02X" % way, four[way]) for sub in range(4) for way in range(4)]
        rows += [(264, 0, "w 8400 %02X" % way, four[way]) for way in range(4)]
        rows += [(mapper, 0, "w 9002 %02X" % way, four[way & 3]) for mapper in (359, 540) for way in range(8)]
        rows += [(117, 0, "w D000 %02X" % way, four[way & 1]) for way in range(4)]
        rows += [(91, 1, "w 6005 01", VERTICAL), (91, 1, "w 6005 00;w 6004 00", HORIZONTAL)]
        for mapper, submapper, cmds, wanted in rows:
            with self.subTest(mapper=mapper, submapper=submapper, writes=cmds):
                got = self.run_cmds(image(mapper, submapper, 64), FILL + [cmds] + TABLES)
                self.assertEqual(got, wanted.split())
        for mapper, submapper in ((91, 0), (104, 0), (168, 0), (328, 0), (471, 0), (526, 0)):
            for header, wanted in ((0, HORIZONTAL), (1, VERTICAL)):
                got = self.run_cmds(image(mapper, submapper, 64, mirroring=header), FILL + ["w 6005 00"] + TABLES)
                self.assertEqual(got, wanted.split())

    def irq(self, mapper, submapper, rows):
        for cmds, wanted in rows:
            with self.subTest(mapper=mapper, submapper=submapper, commands=cmds):
                self.assertEqual(self.run_cmds(image(mapper, submapper, 64), cmds), wanted.split())

    def test_irq_cony(self):
        down = "w 8100 C0;w 8200 05;w 8201 00;"
        for submapper in range(4):
            self.irq(83, submapper, [
                ([down + "clk 4;irq;clk 1;irq;w 8200 00;irq"], "0 1 0"),
                (["w 8100 80;w 8200 FB;w 8201 FF;clk 4;irq;clk 1;irq"], "0 1"),
                # At 0 it stops until the next write to $8201, which the mode has to allow.
                ([down + "clk 5;w 8200 03;clk 90;irq;w 8201 00;clk 3;irq"], "0 1"),
                (["w 8100 40;w 8200 05;w 8201 00;clk 90;irq;w 8100 C0;clk 90;irq"], "0 0"),
                # The PPU's A12, without a filter, in place of the CPU's clock.
                ([down + "w 8318 FF;clk 90;irq"] + RISE * 4 + ["irq"] + RISE + ["irq"], "0 0 1"),
                ([down] + RISE * 9 + ["irq"], "0"),
            ])
        self.irq(264, 0, [(["w 8400 C0;w 8800 05;w 8801 00;clk 4;irq;clk 1;irq;w 8800 00;irq"], "0 1 0")])

    def test_irq_91(self):
        self.irq(91, 0, [
            (["w 7007 00"] + RISE * 63 + ["irq"] + RISE + ["irq", "w 7006 00", "irq"] + RISE * 64 + ["irq"], "0 1 0 0"),
            (["w 7003 00"] + RISE * 64 + ["irq", "w 7002 00", "irq"], "1 0"),
            (RISE * 64 + ["irq"], "0"),
        ])
        # Five down in every fourth cycle.
        self.irq(91, 1, [
            (["w 6006 F4;w 6007 01;w 7007 00;clk 400;irq;clk 4;irq;w 7006 00;irq;clk 400;irq"], "0 1 0 0"),
            (["w 6006 05"] + RISE * 64 + ["irq;clk 90;irq;w 7003 00;clk 90;irq"], "0 0 0"),
        ])

    def test_irq_117(self):
        start = ["w C001 02;w C003 00;w E000 01"]
        self.irq(117, 0, [
            (start + LINE + ["irq"] + LINE + ["irq", "w C002 00", "irq"] + LINE * 9 + ["irq"], "0 1 0 0"),
            (start + LINE * 2 + ["irq", "w E000 01", "irq", "w C003 00"] + LINE * 2 + ["irq"], "1 0 1"),
            (["w C001 02;w C003 00;w E000 06"] + LINE * 9 + ["irq"], "0"),
        ])

    def test_irq_free_counters(self):
        """168 and 526: the line is one bit of a counter that nothing stops."""
        rom = image(168, 0, 8)
        for start in ("", "w F080 FF;clk 99;w F000 00;", "clk 1500;w C000 04;irq;w C000 00;"):
            got = self.run_cmds(rom, [start + "clk 1023;irq;clk 1;irq;clk 1023;irq;clk 1;irq"])
            self.assertEqual(got, ["0"] * start.count("irq") + ["0", "1", "1", "0"])
        self.assertEqual(self.run_cmds(rom, ["w C000 04;clk 1500;irq"]), ["0"])
        self.irq(526, 0, [
            (["w 800D 00;w 800F 00;clk 4095;irq;clk 1;irq;clk 4095;irq;clk 1;irq;clk 4096;irq"], "0 1 1 0 1"),
            (["w 800D 00;w 800F 00;clk 4096;irq;w 800D 00;w 800F 00;irq;clk 4095;irq;clk 1;irq"], "1 0 0 1"),
        ])

    def test_irq_359(self):
        for mapper in (359, 540):
            self.irq(mapper, 0, [
                (["w C000 05;w C001 00;w C003 01;clk 4;irq;clk 1;irq;w C003 00;irq"], "0 1 0"),
                (["w C000 05;w C001 01;w C002 01;clk 260;irq;clk 1;irq;w C002 00;irq"], "0 1 0"),
                (["w C000 05;w C001 00;clk 90;irq"], "0"),
                # The writes to the counter turn it off and on, and $C003 doesn't.
                (["w C002 04;w C000 05;w C003 01;clk 90;irq;w C001 00;w C003 00;clk 4;irq;clk 1;irq;w C000 00;irq"], "0 0 1 0"),
                # As an MMC3's.
                (["w C002 02;w C001 02;w C000 00;w C003 01"] + LINE * 2 + ["irq"] + LINE + ["irq;w C003 00;irq"], "0 1 0"),
                (["w C002 06;w C000 00;w C001 02"] + LINE * 2 + ["irq"] + LINE + ["irq;w C000 00;irq"], "0 1 0"),
                (["w C002 02;w C001 02;w C000 00"] + LINE * 5 + ["irq;clk 90;irq"], "0 0"),
            ])

    def test_328_weak_bits(self):
        """The test program adds up 128 bytes at two places until the sum is another one."""
        rom = nes2(bytes([0xA5]) * 0x4000, bytes(0x2000), mapper=328)
        for start in (0xCE80, 0xFE80):
            sums = []
            for _ in range(8):
                cmds = ["clk %d" % (1 + 1000 * len(sums))]
                for n in range(128):
                    cmds += ["r %04X" % (start + n), "clk 11"]
                got = [int(v, 16) for v in self.run_cmds(rom, cmds)]
                # D7 to D4 and D1 always read as 1.
                self.assertEqual({v & 0xF2 for v in got}, {0xF2})
                self.assertEqual({v & 0x0D for v in got} - {0, 1, 4, 5, 8, 9, 12, 13}, set())
                sums.append(sum(got))
            self.assertGreater(len(set(sums)), 1)
        around = "r CE7F;r CF00;r FE7F;r FF00;r DE80;r EE80;r 9E80"
        self.assertEqual(self.run_cmds(rom, [around]), ["A5"] * 7)

    def test_104_after_a_reset(self):
        got = self.run_cmds(image(104, 0), [FREE + "w 8000 0B;w C000 05;rst 0;r 8100;r C100;w 8000 01;r 8100"])
        self.assertEqual(got, ["6A", "7E", "6A"])

    def test_irq_471(self):
        self.irq(471, 0, [(["pa 1000;irq;pa 1FFF;irq;pa 0000;irq;w 8000 00;irq;pa 0FFF;irq;pa 1000;pa 2000;irq"],
                           "0 0 1 0 0 1")])

    def test_state_round_trip(self):
        for mapper, submapper in ALL:
            with self.subTest(mapper=mapper, submapper=submapper):
                path = self.rom(image(mapper, submapper, 64, 256))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
