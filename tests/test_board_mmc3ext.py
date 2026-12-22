"""Tests for the 8025 and the AA6023 (`crates/cart/src/board/mmc3ext.rt`).

Each row gives register writes and what they must select, worked out from the register tables of
mappers 176, 268 and 523 on the wiki and from the AA6023's data sheets. They pin those texts, not
a console.
"""
import functools
import subprocess
import unittest

from cart_helpers import BoardCase, nes2
from harness import STATECHECK
from test_board_mmc3multi import quad, up
from test_board_mmc3x import READ_CHR, chr_rom

# The MMC3's registers 0 to 7, and with bits that the MMC3 itself doesn't have in 6 and 7.
MMC3 = ["w 8000 %02X;w 8001 %02X" % pair for pair in enumerate([0x10, 0x22, 0x34, 0x45, 0x56, 0x67, 5, 9])]
CHR = [0x10, 0x11, 0x22, 0x23, 0x34, 0x45, 0x56, 0x67]
PRG = [5, 9, 62, 63]
WIDE = [5, 9, 254, 255]
READ_PRG = [cmd for bank in "8ACE" for cmd in ("r %s100" % bank, "r %s101" % bank)]


@functools.lru_cache(maxsize=2)
def prg_rom(pages):
    """8 KiB pages with their number at $0100, low byte first, and at $0102 the other way round."""
    out = bytearray(b"\xFF" * (8192 * pages))
    for page in range(pages):
        low, high = page & 0xFF, page >> 8
        out[8192 * page + 0x0100:8192 * page + 0x0104] = bytes([low, high, high, low])
        out[8192 * page + 0x1FFC:8192 * page + 0x1FFE] = b"\x00\xE0"
    return bytes(out)


@functools.lru_cache(maxsize=1)
def patterns(pages):
    return chr_rom(pages)


def image(mapper, submapper, prg=1024, chr_pages=2048, **more):
    return nes2(prg_rom(prg), patterns(chr_pages), mapper=mapper, submapper=submapper, **more)


def low(pages, mask, outer):
    return [(page & mask) + outer for page in pages]


def eight(first):
    return list(range(first, first + 8))


# (submapper, writes after `MMC3`, PRG pages seen, CHR pages seen): 176.
ROWS_176 = [
    (0, "", PRG, CHR),
    (0, "w 5011 60", up(192, PRG), CHR),
    (0, "w 5010 01;w 5011 7F", up(224, low(PRG, 31, 0)), CHR),
    (0, "w 5010 02;w 5011 7F", up(240, low(PRG, 15, 0)), CHR),
    (0, "w 5010 03;w 5011 2B", [86, 87, 86, 87], CHR),
    (0, "w 5010 04;w 5011 2B", quad(84), CHR),
    (0, "w 5010 05;w 5011 2B;w 8000 03", [86, 87, 94, 95], CHR),
    (0, "w 5012 E0", PRG, up(0x700, CHR)),
    (0, "w 5010 10;w 5012 F0", PRG, up(0x780, low(CHR, 127, 0))),
    (0, "w 5010 40;w 5012 F1", PRG, eight(0x788)),
    # The address: A12, A14 and A4 count, and A5 to A11 don't.
    (0, "w 5FF1 60", up(192, PRG), CHR),
    (0, "w 5001 60;w 4011 60;w 5021 60;w 5FE1 60", PRG, CHR),
    # Nothing answers at $8002 or $9FFF.
    (0, "w 8002 07;w 8001 0B;w 9FFF 0C", [5, 11, 62, 63], CHR),
    (1, "", WIDE, CHR),
    (1, "w 5010 01;w 5011 7F", up(224, low(PRG, 31, 0)), CHR),
    # CNROM games, by a latch that any write to ROM sets.
    (1, "w 5010 40;w 5012 F1;w F000 03", WIDE, eight(0x780 + 24)),
    (1, "w 5010 50;w 5012 F1;w F000 03", WIDE, eight(0x780 + 8)),
    (1, "w 5010 60;w 5012 F1;w F000 03", WIDE, eight(0x788)),
    # The extended mode.
    (1, "w 5013 02", WIDE, [0x10, 0xFF, 0x22, 0xFF, 0x34, 0x45, 0x56, 0x67]),
    (1, "w 5013 02;w 8000 08;w 8001 71;w 8000 09;w 8001 72;w 8000 0A;w 8001 73;w 8000 0B;w 8001 74",
     [5, 9, 0x71, 0x72], [0x10, 0x73, 0x22, 0x74, 0x34, 0x45, 0x56, 0x67]),
    (1, "w 5013 02;w 8000 08;w 8001 71;w 8000 00;w 8001 13;w 8000 C0",
     [0x71, 9, 5, 255], [0x34, 0x45, 0x56, 0x67, 0x13, 0xFF, 0x22, 0xFF]),
    (1, "w 5013 02;w 5010 04;w 5011 2B", WIDE, None),
    (1, "w 5013 44;w 8000 0E;w 8001 11", [0x11, 9, 254, 255], CHR),
    (2, "", PRG, CHR),
    (2, "w 5010 08", up(256, PRG), CHR),
    (2, "w 5010 80", up(512, PRG), CHR),
    (2, "w 8000 46;w 8001 0D", [62, 13, 5, 63], CHR),
    (2, "w 8000 47;w 8001 0D", [62, 9, 13, 63], CHR),
    (2, "w A001 A0;w 5011 60", PRG, CHR),
    (2, "w A001 E0;w 5011 60", up(192, PRG), CHR),
    (3, "", WIDE, CHR),
    (3, "w 5015 03", up(0x300, WIDE), CHR),
    (3, "w 5010 04;w 5011 2B", quad(84), CHR),
    (3, "w 5013 02;w 5014 01;w 5017 01", WIDE, CHR),
    (4, "w 5012 80", up(256, PRG), up(0x400, CHR)),
    (5, "w 4800 05", up(0x140, PRG), CHR),
    (5, "w 4FFF 05;w 5011 7F;w 5010 02", up(0x170, low(PRG, 15, 0)), CHR),
    (5, "w 5000 05;w 4000 05", PRG, CHR),
]

# The same for 268, with R for the page of the registers, and every submapper that a row is for.
OLD, NEW, HALF, PAIR, SMALL, SINGLE = (0, 1), (2, 3), (4, 5), (6, 7), (8, 9), (10, 11)
ALL = OLD + NEW + HALF + PAIR + SMALL + SINGLE
A17_A18 = "w R0 40;w R1 80;"
ROWS_268 = [
    (ALL, "", PRG, CHR),
    (ALL, "w R1 60", WIDE, CHR),
    (ALL, "w R1 60;w 8000 06;w 8001 A5", [0xA5, 9, 254, 255], CHR),
    (OLD + NEW + PAIR, "w R0 47", [85, 89, 126, 127], CHR),
    (OLD + NEW + PAIR, "w R1 80;w R0 47", [117, 121, 126, 127], CHR),
    (OLD + NEW + HALF + SMALL + SINGLE, "w R0 88", PRG, up(128, CHR)),
    (ALL, "w R0 08", PRG, CHR),
    (ALL, "w 8000 05;w 8001 E7", PRG, CHR[:7] + [0xE7]),
    (ALL, "w 8000 05;w 8001 E7;w R0 80", PRG, CHR),
    (OLD + NEW + PAIR, "w R0 30", PRG, up(0x300, CHR)),
    (HALF, "w R0 30", up(0x180, PRG), up(0x300, CHR)),
    (HALF, "w R0 02;w R1 80", up(32, low(PRG, 31, 0)), up(0x400, CHR)),
    (SMALL + SINGLE, "w R0 30", PRG, CHR),
    # PRG A20 to A22, in the order of either version of the chip, and on boards without them.
    (OLD + SINGLE, "w R1 10", up(0x80, PRG), CHR),
    (OLD + SINGLE, "w R1 04", up(0x100, PRG), CHR),
    (OLD + SINGLE, "w R1 08", up(0x200, PRG), CHR),
    (NEW, "w R1 08", up(0x80, PRG), CHR),
    (NEW, "w R1 04", up(0x100, PRG), CHR),
    (NEW, "w R1 02", up(0x200, PRG), CHR),
    (HALF + SMALL, "w R1 1C", PRG, CHR),
    # Two chips of 4 MiB each, told apart by CHR A17.
    (PAIR, "w R0 88", up(0x200, PRG), up(128, CHR)),
    (PAIR, "w R1 1C", up(0x180, PRG), CHR),
    (PAIR, "w R1 1C;w R0 88", up(0x380, PRG), up(128, CHR)),
    (PAIR, "w 8000 05;w 8001 E7;pa 1C00", up(0x200, PRG), CHR[:7] + [0xE7]),
    (PAIR, "w 8000 05;w 8001 E7;pa 0000", PRG, CHR[:7] + [0xE7]),
    # Small games: 16 or 32 KiB, with the MMC3's PRG A17 and A18 unless the masks say otherwise.
    (ALL, "w R3 10", None, eight(0)),
    (OLD + SMALL + SINGLE, "w R3 1A", [10, 11, 58, 59], eight(0)),
    (OLD + SMALL + SINGLE, A17_A18 + "w R3 1A", [10, 11, 10, 11], eight(0)),
    (OLD + SMALL + SINGLE, "w R0 40;w R1 82;w R3 1A", quad(8), eight(0)),
    (NEW, A17_A18 + "w R3 1A", quad(8), eight(0)),
    (NEW, "w R0 40;w R1 90;w R3 1A", [10, 11, 10, 11], eight(0)),
    (ALL, "w R3 10;w R2 05", None, eight(40)),
    (ALL, "w R2 4F;w R3 10", None, eight(56)),
    (ALL, "w R2 1F;w R3 10", None, eight(104)),
    (ALL, "w R2 90;w R2 0F;w R3 10", None, eight(104)),
    (ALL, "w R2 8F;w R2 F0;w R3 10", None, eight(0)),
    # The lock, which small games don't have.
    (ALL, "w R3 80;w R1 60;w R3 10;w R5 10", PRG, CHR),
    (OLD + SINGLE, "w R3 90;w R0 40;w R1 84", [0x100, 0x101, 0x100, 0x101], eight(0)),
    # The mode for more hardware on the board.
    (ALL, "w R3 40", [5, 9, 0, 0], [0x10, 0, 0x22, 0, 0x34, 0x45, 0x56, 0x67]),
    (ALL, "w R3 40;w 8000 00;w 8001 11;w 8000 40", [62, 9, 5, 63], [0x11, 0, 0x22, 0, 0x34, 0x45, 0x56, 0x67]),
    # The mode for large UNROM games: CHR A16 and A17 on PRG A18 and A19, and 1 from $C000 up.
    (OLD + NEW, "w R5 10;pa 0000", [5, 9, 126, 127], CHR),
    (OLD + NEW, "w R5 10;pa 1800", [37, 41, 126, 127], CHR),
    (OLD + NEW, "w 8000 05;w 8001 E7;w R5 10;pa 1C00", [101, 105, 126, 127], CHR[:7] + [0xE7]),
]
FILL = ["w A000 00", "pw 2000 11", "pw 2400 22"]
TABLES = ["pr 2000", "pr 2400", "pr 2800", "pr 2C00"]
VERTICAL, HORIZONTAL, LOWER, UPPER = "11 22 11 22", "11 11 22 22", "11 11 11 11", "22 22 22 22"


def at(submapper, writes):
    """268's writes, with the registers where the submapper has them."""
    page = "500" if submapper & 1 else "700" if submapper == 2 else "600"
    return [one.replace("R", page) for one in writes.split(";")]


class Mmc3ExtBoard(BoardCase):
    def seen(self, rom, cmds):
        got = self.run_cmds(rom, cmds + READ_PRG + READ_CHR)
        self.assertNotIn("err", got)
        got = [int(v, 16) for v in got][-24:]
        pages = [first | second << 8 for first, second in zip(got[::2], got[1::2])]
        return pages[:4], pages[4:]

    def check(self, rom, cmds, wanted_prg, wanted_chr):
        got = self.seen(rom, cmds)
        self.assertEqual(got, (got[0] if wanted_prg is None else wanted_prg, got[1] if wanted_chr is None else wanted_chr))

    def test_176_pages(self):
        for submapper, writes, wanted_prg, wanted_chr in ROWS_176:
            with self.subTest(submapper=submapper, writes=writes):
                self.check(image(176, submapper), MMC3 + [writes], wanted_prg, wanted_chr)

    def test_268_pages(self):
        for submappers, writes, wanted_prg, wanted_chr in ROWS_268:
            for submapper in submappers:
                with self.subTest(submapper=submapper, writes=writes):
                    self.check(image(268, submapper), MMC3 + at(submapper, writes), wanted_prg, wanted_chr)

    def test_268_registers_are_nowhere_else(self):
        for submapper in ALL:
            for page in {0x5000, 0x6000, 0x7000} - {0x5000 if submapper & 1 else 0x7000 if submapper == 2 else 0x6000}:
                with self.subTest(submapper=submapper, page=page):
                    self.check(image(268, submapper), MMC3 + ["w %04X 60" % (page + 1)], PRG, CHR)

    def test_523(self):
        """FS005 with 2 KiB CHR banks, and nametables that the board wires."""
        chrs = [0x20, 0x21, 0x44, 0x45, 0x68, 0x69, 0xAC, 0xAD]
        for writes, wanted_prg, wanted_chr in (
            ("", PRG, chrs), ("w 8000 80", PRG, chrs[4:] + chrs[:4]), ("w 5013 02", WIDE, chrs),
            ("w 5012 01", PRG, chrs), ("w 5010 40;w 5012 02", PRG, [32, 33, 36, 37, 40, 41, 44, 45]),
            ("w 5010 08", up(256, PRG), chrs),
        ):
            with self.subTest(writes=writes):
                self.check(image(523, 0), MMC3 + [writes], wanted_prg, wanted_chr)
        for vertical, wanted in ((0, HORIZONTAL), (1, VERTICAL)):
            for select in ("w A000 00", "w A000 01", "w A001 A0;w A000 02"):
                got = self.run_cmds(image(523, 0, mirroring=vertical), ["pw 2000 11", "pw 2C00 22", select] + TABLES)
                self.assertEqual(got, wanted.split())

    def test_64_mib(self):
        """268's two halves of 32 MiB, which PRG A0 tells apart after a reset; 176's A23 to A25."""
        rom = nes2(prg_rom(8192), patterns(2048), mapper=268, submapper=0, prg_exp=(26, 0))
        read = ["r 8101", "r 8102"]
        for writes, wanted in (([], ["10", "00"]), (["w 6003 01"], ["10", "10"]), (["w 6001 01"], ["00", "00"]),
                               (["w 6001 01", "w 6003 01"], ["00", "00"]), (["w 6000 20", "w 6001 01"], ["08", "08"]),
                               (["w 6000 10", "w 6001 01"], ["04", "04"])):
            self.assertEqual(self.run_cmds(rom, MMC3 + writes + read), wanted, writes)
        rom = nes2(prg_rom(8192), patterns(2048), mapper=176, submapper=2, prg_exp=(26, 0))
        for value, wanted in (("40", "04"), ("80", "08"), ("20", "10")):
            self.assertEqual(self.run_cmds(rom, MMC3 + ["w 5012 " + value] + read), [wanted] * 2)

    def test_chr_ram_beside_rom(self):
        for mapper, submapper, on, inside, outside in (
            (268, 0, "w 6004 09", ("08", "09"), ("0A", "07", "88")), (268, 1, "w 5004 01", ("00", "01"), ("02", "80")),
            (268, 0, "w 6004 08", (), ("08", "09")),
            (176, 0, "w 5010 20", ("08", "0A", "88"), ()), (176, 1, "w 5010 20", ("08", "0A"), ()),
            (176, 2, "w A001 A4", ("00", "07"), ("08", "87")), (176, 2, "w A001 84", (), ("00", "07")),
            (176, 3, "w 5010 20", (), ("08",)), (523, 0, "w A001 A4", ("01",), ("08",)),
        ):
            for page in inside + outside:
                with self.subTest(mapper=mapper, submapper=submapper, on=on, page=page):
                    got = self.run_cmds(image(mapper, submapper, chr_ram_shift=7), [
                        "w 8000 02", "w 8001 " + page, on, "pw 1000 5C", "pr 1000"])[-1]
                    first = "%02X" % (int(page, 16) * (2 if mapper == 523 else 1) & 0xFF)
                    self.assertEqual(got, "5C" if page in inside else first)

    def test_268_protects_chr_ram(self):
        for submapper in ALL:
            rom = nes2(prg_rom(64), b"", mapper=268, submapper=submapper, chr_ram_shift=7)
            got = self.run_cmds(rom, ["pw 0000 5A"] + at(submapper, "w R0 20") + ["pw 0000 A5", "pr 0000"])
            self.assertEqual(got, ["5A" if submapper in SMALL else "A5"])

    def test_prg_ram(self):
        for mapper, submapper, writes, wanted in (
            (268, 0, "w 6106 5A;r 6106;w A001 00;r 6106;w A001 C0;w 6106 A5;r 6106", "5A -- A5"),
            # 12 KiB, from $5000.
            (268, 0, "w 5106 77;r 5106;w 6003 20;w 5106 77;r 5106;r 7106;r 6106", "-- 77 00 00"),
            (268, 1, "w 6101 60;r 6101;w 5003 A0;w 5106 77;r 5106", "60 77"),
            (176, 0, "w 6100 5A;w A001 C0;w 6100 A5;r 6100;w A001 00;r 6100", "5A --"),
            (176, 2, "w 6100 5A;w A001 C0;w 6100 A5;r 6100;r 5100", "5A --"),
            # 32 KiB, a window at $5000 on the last 4 KiB of its third bank, and no protection.
            (176, 2, "w A001 A1;w 6100 11;w A001 A2;w 6100 22;w 5100 33;r 5100;r 7100;r 6100", "33 33 22"),
            (176, 2, "w A001 A2;w 7100 33;w A001 A1;r 5100;r 7100;w A001 E1;r 5100;w A001 21;r 6100", "33 00 -- --"),
            (176, 2, "w 6100 5A;w A001 E0;w 6100 A5;r 6100", "A5"),
        ):
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                rom = image(mapper, submapper, 64, prg_ram_shift=9)
                self.assertEqual(self.run_cmds(rom, [writes]), wanted.split())

    def test_nametables(self):
        rows = [(176, sub, "w A000 %02X" % way, (VERTICAL, HORIZONTAL)[way & 1]) for sub in range(6) for way in range(4)]
        rows += [(176, 2, "w A001 A0;w A000 %02X" % way, wanted)
                 for way, wanted in enumerate((VERTICAL, HORIZONTAL, LOWER, UPPER))]
        rows += [(268, sub, "w A000 %02X" % way, (VERTICAL, HORIZONTAL)[way & 1]) for sub in range(10) for way in range(2)]
        for mapper, submapper, writes, wanted in rows:
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                got = self.run_cmds(image(mapper, submapper, 64), FILL + [writes] + TABLES)
                self.assertEqual(got, wanted.split())
        for submapper in SINGLE:
            for writes, wanted in (("w R0 00", LOWER), ("w R0 10", UPPER), ("w A000 01;w R0 30", HORIZONTAL)):
                got = self.run_cmds(image(268, submapper, 64), at(submapper, "w R0 20") + FILL + at(submapper, writes) + TABLES)
                self.assertEqual(got, wanted.split())
            self.assertEqual(self.run_cmds(image(268, submapper, 64), ["pw 2C00 22"] + TABLES), UPPER.split())

    def test_irq(self):
        """268's counter is NEC's, which fires once with a latch of 0, and small games have none."""
        rise = ["pa 0000", "clk 20", "pa 1000"]
        for mapper, submapper, again in ((176, 0, "1"), (176, 2, "1"), (523, 0, "1"), (268, 0, "0"), (268, 5, "0")):
            with self.subTest(mapper=mapper, submapper=submapper):
                rom = image(mapper, submapper, 64)
                start = ["w C001 00", "w E001 00"]
                self.assertEqual(self.run_cmds(rom, ["w C000 02"] + start + rise * 2 + ["irq"] + rise + ["irq"]), ["0", "1"])
                got = self.run_cmds(rom, ["w C000 00"] + start + rise + ["irq", "w E000 00", "w E001 00"] + rise + ["irq"])
                self.assertEqual(got, ["1", again])
        got = self.run_cmds(image(268, 0, 64), start + rise + ["irq", "w 6003 10", "irq", "w 6003 00", "irq"])
        self.assertEqual(got, ["1", "0", "1"])

    def test_reset(self):
        """A reset clears 268's outer registers, locks and all, and leaves 176's."""
        for lockout in "01":
            for submapper in ALL:
                rom = image(268, submapper)
                self.check(rom, MMC3 + at(submapper, "w R0 FF;w R1 FF;w R2 FF;w R4 FF;w R5 FF;w R3 80;rst " + lockout), PRG, CHR)
                self.check(rom, MMC3 + at(submapper, "w R3 80;rst %s;w R1 60" % lockout), WIDE, CHR)
            self.check(image(176, 0), MMC3 + ["w 5011 60", "rst " + lockout], up(192, PRG), CHR)

    def test_state_round_trip(self):
        for mapper, submapper in [(176, n) for n in range(6)] + [(268, n) for n in range(12)] + [(523, 0)]:
            with self.subTest(mapper=mapper, submapper=submapper):
                path = self.rom(image(mapper, submapper, 64, 256))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
