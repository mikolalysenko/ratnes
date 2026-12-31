"""Tests for the boards around a VRC2 or VRC4 with something of their own
(`crates/cart/src/board/vrcclone.rt`).

Each row gives register writes and what they must select, worked out from the register tables of
the wiki pages listed in `vrcclone.rt`. They pin the wiki's text, not a console.
"""
import subprocess
import unittest

from cart_helpers import BoardCase
from harness import STATECHECK, ines
from test_board_autochr import Chip
from test_board_mmc3multi import board_image, commands, pair, quad, up
from test_board_mmc3x import READ_CHR, READ_PRG, chr_rom
from test_board_paged import prg_rom

CHR = [0x15, 0x26, 0x37, 0x48, 0x59, 0x6A, 0x7B, 0x0C]
PRG = [5, 9, 30, 31]
P16, C16 = [5, 9, 14, 15], [page & 0x7F for page in CHR]

# How the CPU's lines reach the chip's A0 and A1.
A0A1 = [0, 1, 2, 3]
A2A3 = [0, 4, 8, 12]
A1A0 = [0, 2, 1, 3]
A10A11 = [0, 0x400, 0x800, 0xC00]
LINES = {222: A0A1, 272: A0A1, 527: A0A1, 530: A0A1, 308: A0A1, 362: A0A1, 398: A0A1, 450: A0A1, 542: A0A1, 298: A1A0, 544: A10A11}


def lines(mapper):
    return LINES.get(mapper, A2A3)


def seen_as(mapper, addr):
    """Where the CPU writes so that the chip sees `addr`, whose A0 and A1 are the chip's."""
    page = addr >> 12
    if mapper == 266:
        page = {0xA: 0xC, 0xB: 0xD, 0xC: 0xA, 0xD: 0xB}.get(page, page)
    return page << 12 | lines(mapper)[addr & 3]


def chip(mapper, *writes):
    """Commands for (address, byte) pairs, with the addresses as the chip sees them."""
    return ["w %04X %02X" % (seen_as(mapper, addr), data) for addr, data in writes]


def banks(mapper):
    """PRG 5 and 9, and the CHR pages of `CHR`."""
    writes = [(0x8000, 5), (0xA000, 9)]
    for slot, page in enumerate(CHR):
        base = 0xB000 + (slot >> 1) * 0x1000 + (slot & 1) * 2
        writes += [(base, page & 15), (base + 1, page >> 4)]
    return chip(mapper, *writes)


def on(mapper):
    """The VRC4's RAM on, its PRG banks as they were."""
    return chip(mapper, (0x9002, 1))


# (mapper, writes after `banks`, PRG pages seen, CHR pages seen)
ROWS = [
    (183, [], PRG, CHR),
    (183, chip(183, (0x9002, 2)), [30, 9, 5, 31], CHR),
    (222, [], PRG, CHR),
    (222, ["w 9002 02", "w F000 FF", "w F001 FF", "w F002 FF"], PRG, CHR),
    (252, [], PRG, CHR),
    (253, [], PRG, CHR),
    # 266: the chip's bank at $A000 is the CPU's at $C000, and the other way round.
    (266, [], [1, 2, 1, 3], CHR),
    (266, ["w 900C 0C"], up(12, [1, 2, 1, 3]), CHR),
    (266, ["w 97FC F7"], up(4, [1, 2, 1, 3]), CHR),
    (266, ["w 980C 0F;w 9008 02"], [2, 1, 1, 3], CHR),
    # 272's PAL listens beside the VRC2, which takes $8004 for its PRG register and $C004 for a CHR one.
    (272, [], PRG, CHR),
    (272, ["w 8004 07;w C004 03;w A00C 06"], [7, 6, 30, 31], CHR[:2] + [0x33] + CHR[3:]),
    (273, [], PRG, CHR),
    (298, [], PRG, CHR),
    (298, chip(298, (0x9002, 2)), [30, 9, 5, 31], CHR),
    (308, [], PRG, CHR),
    (308, ["w 9002 02"], PRG, CHR),
    # 362: PRG A17 and A18 from the CHR register of the PPU's address; those with A2 high are ignored.
    (362, [], P16, CHR),
    (362, ["w B001 19"], up(0x30, P16), [0x195] + CHR[1:]),
    (362, ["w B001 19;pa 0400"], P16, [0x195] + CHR[1:]),
    (362, ["w C001 0B;pa 0800"], up(0x10, P16), CHR[:2] + [0xB7] + CHR[3:]),
    (362, ["w E003 10;pa 1C00"], up(0x20, P16), CHR[:7] + [0x10C]),
    (362, ["w B004 0F;w B005 1F;w E007 1F"], P16, CHR),
    (384, [], P16, C16),
    (384, ["w 6800 02"], up(0x20, P16), up(0x100, C16)),
    (384, ["w 6FFF 0B;w 6800 00"], up(0x30, P16), up(0x180, C16)),
    (384, ["w 67FF 03;w 7800 03;w 6000 03"], P16, C16),
    # 398 with the first CHR chip, and with the second, where each KiB asks its own CHR register
    # for the 8 KiB bank.
    (398, [], P16, CHR),
    (398, ["w F0C0 00;w F040 00"], P16, CHR),
    (398, ["w F0C0 00"], None, [0x240 + (page & 7) * 8 + n for n, page in enumerate(CHR)]),
    (398, ["w F080 00"], None, [0x200 + (page & 7) * 8 + n for n, page in enumerate(CHR)]),
    (398, ["w F0C0 00;pa 0000"], quad(0x1C), None),
    (398, ["w F080 00;pa 1000"], quad(0x10), None),
    (398, ["w F080 00;pa 2C00"], quad(0x10), None),
    # 447: the outer bank is in the address, and needs the VRC4's RAM on.
    (447, ["w 6003 00"], P16, C16),
    (447, on(447) + ["w 6003 00"], up(0x30, P16), up(0x180, C16)),
    (447, on(447) + ["w 7FFA 00"], up(0x20, P16), up(0x100, C16)),
    (447, on(447) + ["w 6001 00;w 6002 00"], up(0x10, P16), up(0x80, C16)),
    (447, on(447) + ["w 6004 00"], [5, 9, 7, 11], C16),
    (447, on(447) + ["w 6006 00"], up(0x20, [5, 9, 5, 9]), up(0x100, C16)),
    # 448: UNROM, UOROM, AOROM.
    (448, on(448), pair(10)[:2] + [14, 15], list(range(8))),
    (448, on(448) + ["w 6003 00"], up(0x30, [10, 11, 14, 15]), list(range(8))),
    (448, on(448) + ["w 6002 00;w 8000 0F"], up(0x20, [14, 15, 14, 15]), list(range(8))),
    (448, on(448) + ["w 6004 00;w 8000 1B"], up(0x40, [0x16, 0x17, 0x1E, 0x1F]), list(range(8))),
    (448, on(448) + ["w 6008 00;w FFFF 13"], quad(12), list(range(8))),
    (448, on(448) + ["w 600E 00;w 8000 07"], quad(0x7C), list(range(8))),
    (450, [], P16, C16),
    (450, ["w 6000 03"], up(0x30, P16), up(0x180, C16)),
    (450, ["w 6FFF FE;w 7000 01"], up(0x20, P16), up(0x100, C16)),
    (524, [], PRG, CHR),
    (524, ["w F008 00"], PRG, CHR),
    (527, [], PRG, CHR),
    # 530: A14 is A16 of the ROM and the other way round, and so are the CHR's A15 and A16.
    (530, [], [5, 3, 30, 31], [0x15, 0x46, 0x57, 0x28, 0x39, 0x6A, 0x7B, 0x0C]),
    (530, chip(530, (0x8000, 0x02), (0xA000, 0x1A), (0xB000, 0), (0xB001, 0x1A)), [8, 0x1A, 30, 31], None),
    # 529: 16 KiB, for which only the VRC4's second PRG register counts.
    (529, [], [18, 19, 62, 63], CHR),
    (529, chip(529, (0x9002, 2)), [18, 19, 62, 63], CHR),
    (529, chip(529, (0x8000, 7), (0xA002, 0x23)), [6, 7, 62, 63], CHR),
    (542, [], PRG, CHR),
    (544, ["w 9C00 0D"], [5, 9, 13, 31], CHR),
    (544, ["w 9FF8 2D"], [5, 9, 13, 31], CHR),
]
VRC4 = [183, 252, 253, 266, 298, 362, 384, 398, 447, 448, 520, 529, 530, 542, 544]
MAPPERS = sorted({row[0] for row in ROWS} | {520, 525, 528})
TABLES = ["pr 2000", "pr 2400", "pr 2800", "pr 2C00"]
FILL = ["pw 2000 11", "pw 2400 22"]
WAYS = {0: "11 22 11 22", 1: "11 11 22 22", 2: "11 11 11 11", 3: "22 22 22 22"}


class VrcCloneBoard(BoardCase):
    def image(self, mapper, **more):
        return board_image(mapper, 0, 128, 1024, **more)

    def seen(self, image, cmds):
        got = self.run_cmds(image, cmds + READ_PRG + READ_CHR)
        self.assertNotIn("err", got)
        got = [int(v, 16) for v in got][-20:]
        return got[:4], [lo | hi << 8 for lo, hi in zip(got[4::2], got[5::2])]

    def test_pages(self):
        for mapper, writes, wanted_prg, wanted_chr in ROWS:
            with self.subTest(mapper=mapper, writes=writes):
                got = self.seen(self.image(mapper), banks(mapper) + writes)
                if wanted_prg is not None:
                    self.assertEqual(got[0], wanted_prg)
                if wanted_chr is not None:
                    self.assertEqual(got[1], wanted_chr)

    def test_398_starts_in_the_menu(self):
        self.assertEqual(self.seen(self.image(398), []), (quad(0x18), up(0x240, list(range(8)))))

    def test_183_rom_at_6000(self):
        """The bank is in the address; there is no RAM to write to."""
        got = self.run_cmds(self.image(183, prg_ram_shift=7),
                            banks(183) + ["r 6100", "w 600B 55", "r 6100", "w 7FF6 55", "r 6100", "w 6100 5A", "r 6100"])
        self.assertEqual(got, ["00", "0B", "06", "00"])

    def test_542_rom_at_6000(self):
        got = self.run_cmds(self.image(542), banks(542) + ["w 6100 00", "r 6100", "r 7100"])
        self.assertEqual(got, ["0F", "FF"])

    def test_ram(self):
        """Some boards have RAM that nothing turns off, the others the VRC4's switch. Its decoder "only decodes RAM
        from $6000-$6FFF" (https://www.nesdev.org/wiki/VRC2_and_VRC4), which 384's page has for that board, too.
        The pages of the other clones say nothing of it. UNPINNED."""
        for mapper in (252, 253, 544):
            self.assertEqual(self.run_cmds(self.image(mapper, prg_ram_shift=7), ["w 6100 5A", "r 6100"]), ["5A"])
        for mapper in (298, 384, 398, 447, 448, 520):
            with self.subTest(mapper=mapper):
                got = self.run_cmds(self.image(mapper, prg_ram_shift=5), ["w 6100 77", "r 6100"] + on(mapper) + [
                    "r 6100", "w 6100 5A", "r 6100", "r 6900", "r 7100"])
                self.assertEqual(got, ["--", "00", "5A", "5A", "--"])
        for mapper in (183, 525, 542):
            got = self.run_cmds(self.image(mapper, prg_ram_shift=7), on(mapper) + ["w 6100 5A", "r 6100"])
            self.assertNotEqual(got, ["5A"])

    def test_vrc2_latch(self):
        """These have a VRC2, which keeps one bit of a write to $6000-$6FFF. The seven other lines are
        open bus, the high byte of the address: https://www.nesdev.org/wiki/VRC2_and_VRC4."""
        for mapper in (222, 272, 273, 308, 450, 524, 527):
            self.assertEqual(self.run_cmds(self.image(mapper), ["w 6000 03", "r 6ABC", "w 6000 02", "r 6000", "r 7000"]),
                             ["6B", "60", "--"])

    def test_chr_ram_pages(self):
        """252 and 253: two pages of 1 KiB; every other page is ROM."""
        for mapper, first in ((252, 6), (253, 4)):
            with self.subTest(mapper=mapper):
                image = ines(prg_rom(32), chr_rom(256), mapper=mapper)
                page = lambda n: chip(mapper, (0xB000, n & 15), (0xB001, n >> 4))
                got = self.run_cmds(image, page(first) + ["pw 0000 5A"] + page(first + 1) + ["pw 0000 A5", "pr 0000"]
                                    + page(first) + ["pr 0000"] + page(first + 2) + ["pw 0000 77", "pr 0000"]
                                    + page(first - 1) + ["pr 0000"] + page(first + 0x100) + ["pr 0001"])
                self.assertEqual(got, ["A5", "5A", "%02X" % (first + 2), "%02X" % (first - 1), "00"])

    def test_544_windows(self):
        """The last CHR page above $7F that the PPU wrote to places 2 KiB of RAM."""
        page = lambda n: chip(544, (0xB000, n & 15), (0xB001, n >> 4))
        image = self.image(544, chr_ram_shift=5)
        for value, pages in ((None, (0x28, 0x2B, 0x12A)), (0x80, (0x28, 0x2B)), (0x82, (0x00, 0x03, 0x100)),
                             (0x88, (0x4C, 0x4F)), (0x8A, (0x64, 0x67)), (0xC0, (0x46, 0x47)), (0xC2, (0x7C, 0x7D)),
                             (0xC8, (0x04, 0x05, 0x105)), (0xCA, ()), (0x90, ()), (0x1C2, (0x7C, 0x17D))):
            put = [] if value is None else page(value) + ["pw 0000 99"]
            for at in (0x00, 0x04, 0x06, 0x0A, 0x2B, 0x28, 0x2C, 0x45, 0x46, 0x47, 0x48, 0x4C, 0x4F, 0x50, 0x64, 0x67,
                       0x7C, 0x7D, 0x7E, 0x100, 0x105, 0x12A, 0x17D):
                near = value is None or value & 0x7F != at & 0x7F
                if not near:
                    continue
                with self.subTest(value=value, at=at):
                    got = self.run_cmds(image, put + page(at) + ["pw 0002 EE", "pr 0002"])
                    ram = at in pages or any(at & 0xFF == n & 0xFF for n in pages) or (
                        len(pages) and value not in (0xC0, 0xC2, 0xC8, 0x1C2) and at & 0xFC == pages[0] & 0xFC)
                    self.assertEqual(got, ["EE" if ram else "%02X" % (at & 0xFF)])

    def test_544_ram_is_2k(self):
        page = lambda n: chip(544, (0xB000, n & 15), (0xB001, n >> 4))
        got = self.run_cmds(self.image(544, chr_ram_shift=5), page(0x28) + ["pw 0000 11"] + page(0x29) + ["pw 0000 22"]
                            + page(0x2A) + ["pr 0000"] + page(0x12B) + ["pr 0000"])
        self.assertEqual(got, ["11", "22"])

    def test_520_prg_follows_the_ppu(self):
        """Bit 3 of a CHR register is PRG A18 while the PPU's address picks that register."""
        image = board_image(520, 0, 64, 0, chr_ram_shift=7)
        setup = banks(520) + chip(520, (0xB000, 8), (0xB002, 1), (0xE002, 0x0A))
        for at, wanted in ((0x0000, up(32, PRG)), (0x03FF, up(32, PRG)), (0x0400, PRG), (0x1C00, up(32, PRG)),
                           (0x2000, up(32, PRG)), (0x2400, PRG)):
            got = self.run_cmds(image, setup + ["pa %04X" % at] + READ_PRG)
            self.assertEqual([int(v, 16) for v in got], wanted, hex(at))
        got = self.run_cmds(image, setup + ["pw 0400 5A"] + chip(520, (0xC000, 9), (0xC001, 0x1F)) + ["pr 0800"])
        self.assertEqual(got, ["5A"], "page 1 again")

    def test_525(self):
        chrs = ["w B00%d %02X" % (n, 0x31 + 0x11 * n) for n in range(8)]
        got = self.seen(self.image(525), chrs + ["w 8ABC 0B"])
        self.assertEqual(got, ([10, 11, 14, 15], [0x31 + 0x11 * n for n in range(8)]))
        got = self.seen(self.image(525), chrs + ["w BFF8 77"])
        self.assertEqual(got[1][0], 0x77)
        for value, way in ((0, 0), (1, 1), (2, 0)):
            got = self.run_cmds(self.image(525), FILL + ["w 9%03X %02X" % (value, value)] + TABLES)
            self.assertEqual(got, WAYS[way].split())

    def test_528(self):
        """Two games, the second one's registers at $C000."""
        for base, prg_first, prg_mask, chr_first in ((0xA000, 0, 15, 0), (0xC000, 16, 31, 0x100)):
            writes = ["w %04X %02X" % (base + n, 0x31 + 0x11 * n) for n in range(8)]
            writes += ["w %04X 2B" % (base + 8), "w %04X 05" % (base + 9), "w %04X 19" % (base + 10),
                       "w %04X 03" % (base + 11)]
            with self.subTest(base=base):
                image = self.image(528, prg_ram_shift=7)
                got = self.seen(image, writes)
                self.assertEqual(got[0], [prg_first + (page & prg_mask) for page in (5, 0x19, 30, 31)])
                self.assertEqual(got[1], [chr_first + 0x31 + 0x11 * n for n in range(8)])
                got = self.run_cmds(image, writes + ["w 6100 77", "r 6100", "w %04X 01" % (base + 8), "r 6100",
                                                     "w 6100 5A", "r 6100"])
                self.assertEqual(got, ["%02X" % (prg_first + (0x2B & prg_mask)), "00", "5A"])
                for way in range(4):
                    got = self.run_cmds(image, FILL + ["w %04X %02X" % (base + 12, way)] + TABLES)
                    self.assertEqual(got, WAYS[way].split())

    def test_nametables(self):
        for mapper in VRC4:
            if mapper == 544:
                continue
            for way, wanted in WAYS.items():
                with self.subTest(mapper=mapper, way=way):
                    got = self.run_cmds(self.image(mapper), FILL + chip(mapper, (0x9000, way)) + TABLES)
                    self.assertEqual(got, wanted.split())
        for mapper in (222, 272, 273, 308, 450, 524):
            got = self.run_cmds(self.image(mapper), FILL + chip(mapper, (0x9000, 3)) + TABLES)
            self.assertEqual(got, WAYS[1].split(), "a VRC2 has one bit")

    def test_272_nametables(self):
        """The PAL's bit 1 takes them away from the VRC2, whose own bit comes back with it."""
        image = self.image(272)
        for value, way in ((2, 2), (3, 3), (0xFE, 2), (0xFF, 3), (0, 1), (1, 1), (0xFD, 1)):
            for where in (0x8004, 0x9004, 0xB004, 0xBFF4):
                # The VRC2 hears the write too: at $9004 it is one to its mirroring.
                own = value & 1 if where == 0x9004 else 1
                wanted = way if way != 1 else own
                with self.subTest(value=value, where=where):
                    got = self.run_cmds(image, FILL + ["w 9000 01", "w %04X %02X" % (where, value)] + TABLES)
                    self.assertEqual(got, WAYS[wanted].split())
        for where in (0x8000, 0x8008, 0xC004, 0x7004):
            got = self.run_cmds(image, FILL + ["w 9000 01", "w %04X 03" % where] + TABLES)
            self.assertEqual(got, WAYS[1].split(), hex(where))

    def test_527_nametables(self):
        """Each is where bit 7 of the CHR register for the same KiB below $1000 says."""
        for pattern in range(16):
            writes = []
            for table in range(4):
                base = 0xB000 + (table >> 1) * 0x1000 + (table & 1) * 2
                writes += [(base, 0x3), (base + 1, 0x8 | table if pattern >> table & 1 else 0x7)]
            # Two nametables that hold 11 and 22, then the pattern.
            fill = chip(527, (0xB001, 0), (0xB003, 8)) + FILL
            got = self.run_cmds(self.image(527), fill + chip(527, *writes) + TABLES + chip(527, (0x9000, 1)) + TABLES)
            self.assertEqual(got, ["22" if pattern >> table & 1 else "11" for table in range(4)] * 2, pattern)

    def test_448_aorom_nametables(self):
        got = self.run_cmds(self.image(448), FILL + on(448) + ["w 6008 00", "w 8000 10"] + TABLES
                            + ["w 8000 0F"] + TABLES + ["w 6000 00"] + TABLES)
        self.assertEqual(got, " ".join([WAYS[3], WAYS[2], WAYS[0]]).split())

    def test_544_nametables(self):
        got = self.run_cmds(self.image(544), ["w 9C0D 01"] + FILL + ["w 9C0C 01", "w 9C0D 00", "w 9C0E FE", "w 9C0F 03"]
                            + TABLES + ["w 9000 03", "pr 2000"])
        self.assertEqual(got, ["22", "11", "11", "22", "22"])

    def test_542_ciram_among_the_tiles(self):
        """$D800 puts the console's second KiB at $0C00, $E800 takes it away; both reach the VRC4 too."""
        got = self.run_cmds(self.image(542), banks(542) + FILL + [
            "pr 0C00", "w D801 05", "pr 0C00", "pw 0C01 33", "pr 2401", "pr 0800", "pr 1C00", "pr 1000",
            "w E802 0C", "pr 0C00"])
        self.assertEqual(got, ["48", "22", "33", "37", "0C", "59", "48"])

    def irq(self, mapper, latch, cycles, after=()):
        writes = chip(mapper, (0xF000, latch & 15), (0xF001, latch >> 4), (0xF002, 6))
        return self.run_cmds(self.image(mapper), writes + ["clk %d" % cycles] + list(after) + ["irq"])[-1]

    def test_irq(self):
        """The VRC4's counter, in its CPU-cycle mode."""
        for mapper in VRC4:
            with self.subTest(mapper=mapper):
                self.assertEqual((self.irq(mapper, 0xF0, 15), self.irq(mapper, 0xF0, 16)), ("0", "1"))

    def test_298_acknowledge(self):
        """$F003 only drops the line: with the VRC4's A bit clear, the counter goes on."""
        for mapper in (298, 362):
            ack = chip(mapper, (0xF003, 0))
            self.assertEqual(self.irq(mapper, 0xF0, 16, ack), "0")
            self.assertEqual(self.irq(mapper, 0xF0, 16, ack + ["clk 16"]), "1")
        ack = chip(183, (0xF003, 0))
        self.assertEqual(self.irq(183, 0xF0, 16, ack + ["clk 16"]), "0")

    def test_308_irq(self):
        """The high counter falls when the low one reaches 2,048."""
        start = ["w F000 00", "w F003 20", "w F001 00"]
        for cycles, wanted in ((2048 + 4095, "0"), (2048 + 4096, "0"), (8191, "0"), (8192, "1"), (8192 + 2047, "1"),
                               (8192 + 2048, "0")):
            with self.subTest(cycles=cycles):
                self.assertEqual(self.run_cmds(self.image(308), start + ["clk %d" % cycles, "irq"]), [wanted])
        self.assertEqual(self.run_cmds(self.image(308), start + ["clk 8192", "w FFFC 00", "irq", "clk 9000", "irq"]), ["0", "0"])

    def falls(self, commands, count, high="2000", low="1FFF"):
        """The interrupt line of 272 after `count` falls of the PPU's A13."""
        return self.run_cmds(self.image(272), commands + ["pa " + high, "pa " + low] * count + ["irq"])[-1]

    def test_272_irq(self):
        """The PAL's interrupt comes with the 86th fall of A13, two lines of the picture."""
        self.assertEqual((self.falls(["w C008 00"], 85), self.falls(["w C008 00"], 86)), ("0", "1"))
        self.assertEqual((self.falls(["w FFF8 FF"], 86, "3FFF", "0000"), self.falls([], 200)), ("1", "0"))
        for run, wanted in (
            # An acknowledge lets the counter go on, which is at 0 after the interrupt.
            (["w C008 00", (86,), "w C004 00", (85,)], "0"), (["w C008 00", (86,), "w C004 00", (86,)], "1"),
            (["w C008 00", (40,), "w C004 00", (46,)], "1"),
            # $C008 again is no acknowledge, and doesn't touch the counter.
            (["w C008 00", (86,), "w C008 00"], "1"), (["w C008 00", (85,), "w C008 00", (1,)], "1"),
            # $C00C clears both, and holds the counter.
            (["w C008 00", (86,), "w C00C 00"], "0"), (["w C008 00", (85,), "w C00C 00", (90,)], "0"),
            (["w C008 00", (85,), "w C00C 00", "w C008 00", (85,)], "0"),
            (["w C008 00", (85,), "w C00C 00", "w C008 00", (86,)], "1"),
            # $800C is an interrupt by itself.
            (["w 800C 00"], "1"), (["w BFFC 00"], "1"), (["w 800C 00", "w C004 00"], "0"), (["w 800C 00", "w C00C 00"], "0"),
            (["w 8008 00"], "0"), (["w C000 00", (90,)], "0"),
            # Addresses that leave A13 as it is don't count.
            (["w C008 00", "pa 2000"] + ["pa 2400", "pa 3FFF"] * 100, "0"), (["w C008 00"] + ["pa 0000", "pa 1FFF"] * 100, "0"),
            # Nor does the CPU's clock.
            (["w C008 00", "clk 100000"], "0"),
        ):
            commands = []
            for step in run:
                commands += ["pa 2000", "pa 0000"] * step[0] if isinstance(step, tuple) else [step]
            with self.subTest(run=run):
                self.assertEqual(self.run_cmds(self.image(272), commands + ["irq"]), [wanted])

    def test_222_irq(self):
        """The schematic's two 74161: the upper one steps as the lower becomes 15, and brings the interrupt."""
        def line(*commands):
            return self.run_cmds(self.image(222), list(commands) + ["irq"])[-1]

        def steps(value):
            count = 0
            while value < 0xF0:
                low = (value + 1) % 16
                value = (value // 16 + (low == 15)) % 16 * 16 + low
                count += 1
            return count
        self.assertEqual([steps(value) for value in (0xEE, 0xED, 0xEF, 0xE0, 0xDE, 0x00)], [1, 2, 16, 15, 17, 239])
        for value in (0xEE, 0xED, 0xEF, 0xE0, 0xDE, 0x00):
            # The prescaler's bit 6 rises after 64 cycles, and then every 128.
            first = 64 + (steps(value) - 1) * 128
            start = ["w F000 00", "w F001 %02X" % value, "w F002 00"]
            for cycles, wanted in ((first - 1, "0"), (first, "1"), (first + 5000, "1")):
                with self.subTest(value=value, cycles=cycles):
                    self.assertEqual(line(*start, "clk %d" % cycles), wanted)
        # Taking it back lets the prescaler go from 0; the upper counter is 15 and comes round after 256 steps.
        start = ["w F001 EE", "w F002 00", "clk 1000", "w F001 00"]
        self.assertEqual(line(*start), "0")
        again = 64 + 255 * 128
        self.assertEqual((line(*start, "clk %d" % (again - 1)), line(*start, "clk %d" % again)), ("0", "1"))
        # A value from $F0 on brings it at once, but only as the upper counter becomes 15.
        self.assertEqual((line("w F001 EF"), line("w F001 F0"), line("w F001 F0", "w F001 FF")), ("0", "1", "0"))
        # No count while it loads, no load while it counts. A2 to A11 are not looked at.
        self.assertEqual(line("w F001 EE", "clk 1000"), "0")
        self.assertEqual(line("w F001 EE", "w FFFE 00", "w F001 00", "clk 64"), "1")
        self.assertEqual(line("w F001 EE", "w FFFE 00", "w FFFC 00", "clk 1000"), "0")
        # $F003 is $F001.
        self.assertEqual(line("w F003 EE", "w F002 00", "clk 64"), "1")
        self.assertEqual(line("w F003 EE", "w F002 00", "clk 64", "w F003 00"), "0")
        self.assertEqual(line("w E001 F0"), "0")

    def test_273_irq(self):
        """The counter steps at the prescaler's 128 and each 256 later; the line is low for 128."""
        def line(*commands):
            return self.run_cmds(self.image(273), list(commands) + ["irq"])[-1]
        for value, first in ((0xFE, 128), (0xFD, 384), (0x00, 128 + 254 * 256)):
            start = ["w F000 %02X" % value, "w F008 01"]
            # The step to $FF finds the prescaler's highest bit set; the line falls with that bit.
            for cycles, wanted in ((first, "0"), (first + 127, "0"), (first + 128, "1"), (first + 255, "1"), (first + 256, "0")):
                with self.subTest(value=value, cycles=cycles):
                    self.assertEqual(line(*start, "clk %d" % cycles), wanted)
        # "Stopping IRQ, loading counter with $FF, and then enabling IRQ will cause an immediate IRQ."
        self.assertEqual(line("w F008 00", "w F000 FF"), "0")
        self.assertEqual(line("w F008 00", "w F000 FF", "w F008 01"), "1")
        self.assertEqual(line("w F008 00", "w F000 FF", "w F008 01", "clk 128"), "0")
        # A halt clears the prescaler and keeps the counter; only bit 0 counts.
        start = ["w F000 FE", "w F008 01", "clk 200", "w F008 FE"]
        self.assertEqual((line(*start), line(*start, "clk 1000"), line(*start, "w F008 FF")), ("0", "0", "1"))
        # A load while it counts leaves the prescaler alone.
        start = ["w F000 00", "w F008 01", "clk 100", "w FFF0 FE"]
        self.assertEqual((line(*start, "clk 155"), line(*start, "clk 156"), line(*start, "clk 284")), ("0", "1", "0"))
        # $F004 and $F00C are nothing.
        self.assertEqual(line("w F000 FE", "w F008 01", "w F004 00", "w F00C 00", "clk 256"), "1")

    def test_524_irq(self):
        """Low for 1,024 cycles out of 2,048."""
        def line(*commands):
            return self.run_cmds(self.image(524), list(commands) + ["irq"])[-1]
        for cycles, wanted in ((1023, "0"), (1024, "1"), (2047, "1"), (2048, "0"), (3071, "0"), (3072, "1")):
            self.assertEqual(line("w F008 00", "clk %d" % cycles), wanted, cycles)
        self.assertEqual(line("clk 1024"), "0")
        self.assertEqual(line("w FFF8 00", "clk 1024", "w F00C 00"), "0")
        self.assertEqual(line("w F008 00", "clk 1000", "w F00C 00", "clk 1024"), "0")
        self.assertEqual(line("w F008 00", "clk 1000", "w FFFC 00", "w F008 00", "clk 1023"), "0")
        self.assertEqual(line("w F008 00", "clk 1000", "w F00C 00", "w F008 00", "clk 1024"), "1")
        # A second start goes on from where the counter is, and $F000 and $F004 are nothing.
        self.assertEqual(line("w F008 00", "clk 1000", "w F008 00", "w F000 00", "w F004 00", "clk 24"), "1")

    def test_528_irq(self):
        for base in (0xA000, 0xC000):
            start = ["w %04X F0" % (base + 15), "w %04X 06" % (base + 13)]
            for cycles, after, wanted in ((15, [], "0"), (16, [], "1"), (16, ["w %04X 00" % (base + 14)], "0")):
                got = self.run_cmds(self.image(528), start + ["clk %d" % cycles] + after + ["irq"])
                self.assertEqual(got, [wanted])

    def test_529_eeprom(self):
        """A 93C56 of 128 words. The registers share $F000-$FFFF with the VRC4's."""
        chip_529 = Chip([], (4, 2, 1), "01", "FFF0", "5ABC")
        enable, word = "10011" + "0" * 6, "{:016b}".format
        at = "{:08b}".format
        write = lambda where, value: "101" + at(where) + word(value)
        send = chip_529.send
        cmds = send(enable) + send(write(5, 0xA7C3)) + send(write(127, 0x1234)) + send(write(0, 0x5678)) + chip_529.end()
        for where, wanted in ((5, word(0xA7C3)), (0x85, word(0xA7C3)), (127, word(0x1234) + word(0x5678)), (6, "0" * 16)):
            got = self.run_cmds(self.image(529, prg_nvram_shift=2),
                                cmds + send("110" + at(where)) + ["r 5000"] + chip_529.take(len(wanted)))
            # `take` reads at $5ABC. Open bus is above D0.
            self.assertEqual([int(v, 16) & 0xFE for v in got], [0x50] + [0x5A] * len(wanted))
            self.assertEqual("".join(str(int(v, 16) & 1) for v in got), "0" + wanted)
        # Without A11 a write is only the VRC4's, and without the chip nothing answers.
        got = self.run_cmds(self.image(529, prg_nvram_shift=2), ["w F000 04;w F000 07;w F000 05;r 5000;r 4FFF;r 6000"])
        self.assertEqual(got, ["51", "--", "--"])
        self.assertEqual(self.run_cmds(self.image(529), ["r 5000"]), ["--"])

    def test_ines_header(self):
        """183, 252 and 253 need no NES 2.0 header; 272 and up cannot do without."""
        for mapper in (183, 252, 253):
            image = ines(prg_rom(32), chr_rom(256), mapper=mapper)
            self.assertEqual(self.seen(image, banks(mapper)), (PRG, CHR))

    def test_reset_keeps_the_registers(self):
        for mapper in MAPPERS:
            for lockout in "01":
                image = self.image(mapper)
                self.assertEqual(self.seen(image, banks(mapper) + ["rst " + lockout]), self.seen(image, banks(mapper)))

    def test_state_round_trip(self):
        for mapper in MAPPERS:
            with self.subTest(mapper=mapper):
                path = self.rom(board_image(mapper, 0, 64, 256))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
