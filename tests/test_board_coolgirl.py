"""Tests for the multicart COOLGIRL (`crates/cart/src/board/coolgirl.rt`), mapper 342.

The chip can do as 49 other mapper numbers. `AsTheBoard` gives it and the mapper's own board in ratnes the same writes and
compares what they map after each of them. The other tests have what the chip adds, and where it differs from those
boards: from https://www.nesdev.org/wiki/NES_2.0_Mapper_342 and the logic of the cartridge's author at
https://github.com/ClusterM/coolgirl-famicom-multicart. They pin those texts, not a cartridge.
"""
import functools
import random
import subprocess

from cart_helpers import BoardCase, nes2
from harness import STATECHECK
from test_board_mmc3ext import READ_PRG, patterns, prg_rom

# The game's place in the chip, in pages of 8 KiB.
BASE = 128
READ_CHR = ["pr %04X" % (0x400 * page + byte) for page in range(8) for byte in (0, 1)]
MARKS = ["pw 2000 01;pw 2400 02;pw 2800 03;pw 2C00 04"]
READ_TABLES = ["pr 2000;pr 2400;pr 2800;pr 2C00"]
READS = READ_PRG + READ_CHR + MARKS + READ_TABLES


def write(addr, data):
    """A write, and a cycle without one: the chip ignores the second of two in a row."""
    return "w %04X %02X;clk 2" % (addr, data)


def setup(code=0, flags=0, prg_mode=0, chr_mode=0, prg=256, chr_pages=512, base=BASE, chr_a=0, prg_a=0, page=0,
          last=0x02, lock=True):
    """What the menu writes. `prg` and `chr_pages` are the game's size in pages of 8 KiB and 1 KiB, a power of 2."""
    prg_mask = 0x7F & ~(max(prg // 2, 1) - 1)
    chr_mask = 0x3F & ~(chr_pages // 8 - 1)
    values = [base >> 9, (base >> 1) & 0xFF, prg_mask | (chr_mask & 0x20) << 2, prg_mode << 5 | (chr_a & 31),
              chr_mode << 5 | (chr_mask & 0x1F), (chr_a >> 5) << 7 | prg_a << 2 | page, flags << 5 | (code & 31),
              (0x80 if lock else 0) | (code >> 5) << 6 | last]
    return [write(0x5000 + n, value) for n, value in enumerate(values)]


def fill(pages):
    """Writes each 1 KiB of CHR RAM its number, as `patterns` has it in ROM."""
    out = ["w 5007 02;clk 2"]
    for bank in range(pages // 8):
        out += [write(0x5003, bank & 31), write(0x5005, bank >> 5 << 7)]
        for page in range(8 * bank, 8 * bank + 8):
            out.append("pw %04X %02X;pw %04X %02X" % (page % 8 * 0x400, page & 0xFF, page % 8 * 0x400 + 1, page >> 8))
    return out


@functools.lru_cache(maxsize=1)
def multicart(prg=256):
    return nes2(prg_rom(prg), b"", mapper=342, chr_ram_shift=13, prg_ram_shift=9)


def pages(values):
    """PRG pages, CHR pages and nametables, from what `READS` prints."""
    numbers = [int(value, 16) for value in values]
    pairs = [low | high << 8 for low, high in zip(numbers[:24:2], numbers[1:24:2])]
    return pairs[:4], pairs[4:], numbers[24:]


def regs(*addrs):
    """Every one of these registers, and any byte for it."""
    return [(addr, 0xFF) for addr in addrs]


def span(first, last, step=1):
    return regs(*range(first, last + 1, step))


# Mapper, submapper; the chip's number for it, flags and modes; pages of PRG and CHR; writes to begin with; and the
# registers, with the bits that the chip has.
MMC3 = [(0x8000, 0xC7), (0x8000, 0x47), (0x8001, 0xFF), (0x8001, 0xFF), (0x8001, 0xFF), (0xA000, 1)]
START_MMC3 = [write for n in range(8) for write in ((0x8000, n), (0x8001, 3 * n + 1))]


def vrc4(low, high):
    """The registers of a VRC4 whose A0 and A1 are the address's lines `low` and `high`."""
    lines = [low * (n & 1) | high * (n >> 1) for n in range(4)]
    out = [(0x8000, 0x1F), (0xA000, 0x1F), (0x9000, 3), (0x9000 | lines[2], 2)]
    return out + [(group | lines[n], 0x0F) for group in (0xB000, 0xC000, 0xD000, 0xE000) for n in range(4)]


def begin_vrc4(low, high):
    return [(addr, 0) for addr, _ in vrc4(low, high)]


BOARDS = [
    (2, 0, 1, 0, 0, 0, 32, 8, [(0x8000, 0)], span(0x8000, 0xFFFF, 0x1111)),
    (71, 0, 1, 0, 0, 0, 32, 8, [(0xC000, 0)], span(0xC000, 0xFFFF, 0x1111)),
    (71, 1, 1, 1, 0, 0, 32, 8, [(0x9000, 0), (0xC000, 0)], regs(0x9000, 0x9FFF, 0xC000, 0xFFFF)),
    (3, 0, 2, 0, 7, 0, 4, 256, [(0x8000, 0)], [(0x8000, 0x1F), (0xFFFF, 0x1F)]),
    (78, 3, 3, 0, 0, 0, 16, 128, [(0x8000, 0)], regs(0x8000, 0xFFFF)),
    (97, 0, 4, 0, 1, 0, 32, 8, [(0x8000, 0)], regs(0x8000, 0xBFFF)),
    (18, 0, 7, 0, 4, 7, 32, 256, [(a, 0) for a in (0x8000, 0x8001, 0x8002, 0x8003, 0x9000, 0x9001, 0xF002)]
     + [(a + n, 0) for a in (0xA000, 0xB000, 0xC000, 0xD000) for n in range(4)],
     [(a, 0x0F) for a in (0x8000, 0x8001, 0x8002, 0x8003, 0x9000, 0x9001, 0xF002)]
     + [(a + n, 0x0F) for a in (0xA000, 0xB000, 0xC000, 0xD000) for n in range(4)]),
    (7, 0, 8, 0, 7, 0, 32, 8, [(0x8000, 0)], [(0x8000, 0x17), (0xFFFF, 0x17)]),
    (34, 2, 8, 1, 7, 0, 32, 8, [(0x8000, 0)], regs(0x8000, 0xFFFF)),
    (11, 0, 10, 0, 7, 0, 16, 128, [(0x8000, 0)], regs(0x8000, 0xFFFF)),
    (66, 0, 11, 0, 7, 0, 16, 32, [(0x8000, 0)], regs(0x8000, 0xFFFF)),
    (87, 0, 12, 0, 7, 0, 4, 32, [(0x6000, 0)], regs(0x6000, 0x7FFF)),
    (65, 0, 14, 0, 4, 7, 64, 256, [(0x8000, 0), (0xA000, 1), (0x9001, 0)]
     + [(0xB000 + n, n) for n in range(8)],
     [(0x8000, 0x3F), (0xA000, 0x3F), (0x9001, 0x80)] + span(0xB000, 0xB007)),
    (70, 0, 18, 0, 0, 0, 32, 128, [(0x8000, 0)], regs(0x8000, 0xFFFF)),
    (152, 0, 18, 1, 0, 0, 16, 128, [(0x8000, 0)], regs(0x8000, 0xFFFF)),
    (73, 0, 19, 0, 0, 0, 16, 8, [(0xF000, 0)], [(0xF000, 7), (0xFFFF, 7)]),
    (4, 0, 20, 0, 4, 2, 64, 256, START_MMC3, MMC3),
    (118, 0, 20, 1, 4, 2, 32, 128, START_MMC3, MMC3),
    (189, 0, 20, 2, 7, 2, 32, 256, [(0x6000, 0)] + START_MMC3,
     [(0x8000, 0x87), (0x8001, 0xFF), (0x8001, 0xFF), (0xA000, 1), (0x4120, 0x0F), (0x7FFF, 0xF0), (0x6000, 0xFF)]),
    (206, 0, 20, 4, 4, 2, 16, 64, START_MMC3,
     [(0x8000, 7), (0x8000, 7), (0x8001, 0xFF), (0x8001, 0xFF), (0x9FFF, 0xFF)]),
    (112, 0, 21, 0, 4, 2, 64, 256, [(a, d) for n in range(8) for a, d in ((0x8000, n), (0xA000, n))] + [(0xE000, 0)],
     [(0x8000, 7), (0xA000, 0xFF), (0xA000, 0xFF), (0xE000, 1)]),
    (33, 0, 22, 0, 4, 2, 64, 256, [(0x8000, 0), (0x8001, 1)] + [(a, 0) for a in (0x8002, 0x8003)]
     + [(0xA000 + n, n) for n in range(4)],
     [(0x8000, 0x7F), (0x8001, 0x3F), (0x8002, 0x7F), (0x8003, 0x7F)] + span(0xA000, 0xA003)),
    (48, 0, 22, 1, 4, 2, 64, 256, [(0x8000, 0), (0x8001, 1), (0xE000, 0)] + [(a, 0) for a in (0x8002, 0x8003)]
     + [(0xA000 + n, n) for n in range(4)],
     [(0x8000, 0x3F), (0x8001, 0x3F), (0x8002, 0x7F), (0x8003, 0x7F), (0xE000, 0x40)] + span(0xA000, 0xA003)),
    (21, 1, 24, 0, 4, 7, 32, 256, begin_vrc4(2, 4), vrc4(2, 4)),
    (21, 2, 24, 0, 4, 7, 32, 256, begin_vrc4(0x40, 0x80), vrc4(0x40, 0x80)),
    (23, 1, 24, 4, 4, 7, 32, 256, begin_vrc4(1, 2), vrc4(1, 2)),
    (23, 2, 24, 4, 4, 7, 32, 256, begin_vrc4(4, 8), vrc4(4, 8)),
    (25, 1, 24, 5, 4, 7, 32, 256, begin_vrc4(2, 1), vrc4(2, 1)),
    (25, 2, 24, 5, 4, 7, 32, 256, begin_vrc4(8, 4), vrc4(8, 4)),
    (22, 0, 24, 3, 4, 7, 32, 128, [(a, 0) for a, _ in vrc4(2, 1) if a != 0x9001],
     [(a, m & 1 if a == 0x9000 else m) for a, m in vrc4(2, 1) if a != 0x9001]),
    (32, 0, 26, 0, 4, 7, 32, 256, [(0x8000, 0), (0xA000, 1), (0x9000, 0)] + [(0xB000 + n, n) for n in range(8)],
     [(0x8000, 0x1F), (0xA000, 0x1F), (0x9000, 3)] + span(0xB000, 0xB007)),
    (79, 0, 27, 0, 7, 0, 8, 64, [(0x4100, 0)], [(0x4100, 0x0F), (0x5F00, 0x0F), (0x4000 + 0x1FF, 0x0F)]),
    (146, 0, 27, 0, 7, 0, 8, 64, [(0x4100, 0)], [(0x4100, 0x0F), (0x5DFF, 0x0F)]),
    (133, 0, 28, 0, 7, 0, 8, 32, [(0x4100, 0)], regs(0x4100, 0x5DFF)),
    (184, 0, 31, 0, 7, 4, 4, 32, [(0x6000, 0)], regs(0x6000, 0x7FFF)),
    (38, 0, 32, 0, 7, 0, 16, 32, [(0x7000, 0)], regs(0x7000, 0x7FFF)),
    (75, 0, 34, 0, 4, 4, 16, 128, [(a, 0) for a in (0x8000, 0x9000, 0xA000, 0xC000, 0xE000, 0xF000)],
     regs(0x8000, 0x9000, 0xA000, 0xC000, 0xE000, 0xF000)),
    (67, 0, 36, 0, 0, 6, 32, 128, [(a, 0) for a in (0x8800, 0x9800, 0xA800, 0xB800, 0xE800, 0xF800)],
     [(0x8800, 0x3F), (0x9800, 0x3F), (0xA800, 0x3F), (0xB800, 0x3F), (0xE800, 3), (0xF800, 0x0F)]),
    (89, 0, 37, 0, 0, 0, 16, 128, [(0x8000, 0)], regs(0x8000, 0xFFFF)),
    (1, 0, 16, 0, 0, 0, 32, 128, [(0x8000, 0x80)] + [(a, 0) for a in (0x8000, 0xA000, 0xC000, 0xE000) for _ in range(5)],
     [(a, 1) for a in (0x8000, 0xA000, 0xC000, 0xE000) for _ in range(4)] + [(0x8000, 0x81)]),
    (9, 0, 17, 0, 4, 5, 16, 128, [(a, 0) for a in (0xA000, 0xB000, 0xC000, 0xD000, 0xE000, 0xF000)],
     [(0xA000, 0x0F), (0xB000, 0x1F), (0xC000, 0x1F), (0xD000, 0x1F), (0xE000, 0x1F), (0xF000, 1)]),
    (10, 0, 17, 1, 0, 5, 32, 128, [(a, 0) for a in (0xA000, 0xB000, 0xC000, 0xD000, 0xE000, 0xF000)],
     [(0xA000, 0x0F), (0xB000, 0x1F), (0xC000, 0x1F), (0xD000, 0x1F), (0xE000, 0x1F), (0xF000, 1)]),
    (69, 0, 25, 0, 4, 7, 64, 256, [(a, d) for n in range(12) for a, d in ((0x8000, n), (0xA000, n))]
     + [(0x8000, 12), (0xA000, 0)], [(0x8000, 0x0F), (0xA000, 0x3F), (0xA000, 0x3F)]),
    (83, 0, 35, 0, 4, 7, 32, 256, [(0x8100, 0x10)] + [(0x8300 + n, n) for n in range(3)]
     + [(0x8310 + n, n) for n in range(8)], span(0x8300, 0x8302) + span(0x8310, 0x8317)),
    (83, 1, 35, 4, 4, 6, 32, 512, [(0x8100, 0x10)] + [(0x8300 + n, n) for n in range(3)]
     + [(0x8310 + n, n) for n in (0, 1, 6, 7)], span(0x8300, 0x8302) + regs(0x8310, 0x8311, 0x8316, 0x8317)),
    (228, 0, 9, 0, 7, 0, 64, 256, [(0x8000, 0)],
     [(0x8000 + page * 0x80 + bank + table * 0x2000, 3) for page in range(16) for bank in (0, 3, 6) for table in (0, 1)]),
]


class AsTheBoard(BoardCase):
    def seen(self, image, start, writes):
        commands = start + [part for addr, data in writes for part in [write(addr, data)] + READS]
        got = self.run_cmds(image, commands)
        self.assertNotIn("err", got)
        self.assertEqual(len(got), len(writes) * (len(READ_PRG) + len(READ_CHR) + 4))
        size = len(got) // len(writes)
        return [pages(got[at:at + size]) for at in range(0, len(got), size)]

    def check(self, row, count=60):
        mapper, submapper, code, flags, prg_mode, chr_mode, prg, chr_pages, begin, registers = row
        chance = random.Random(mapper * 16 + submapper)
        writes = []
        for _ in range(count):
            addr, bits = chance.choice(registers)
            writes.append((addr, chance.randrange(256) & bits))
        begin = [write(addr, data) for addr, data in begin]
        more = {"chr_ram_shift": 7} if chr_pages == 8 else {}
        own = nes2(prg_rom(prg), b"" if more else patterns(chr_pages), mapper=mapper, submapper=submapper,
                   mirroring=1, **more)
        tiles = ["pw %04X %02X;pw %04X 00" % (0x400 * n, n, 0x400 * n + 1) for n in range(8)] if more else []
        want = self.seen(own, tiles + begin, writes)
        chosen = setup(code, flags, prg_mode, chr_mode, prg, chr_pages)
        got = self.seen(multicart(), fill(chr_pages) + chosen + begin, writes)
        for at, (mine, its) in enumerate(zip(got, want)):
            mine = ([page - BASE for page in mine[0]], mine[1], mine[2])
            self.assertEqual(mine, its, "after %s" % " ".join("%04X=%02X" % one for one in writes[:at + 1][-6:]))
        # The writes must have shown something.
        self.assertGreater(len({repr(one) for one in want}), 2)

    def test_the_same_banks(self):
        for row in BOARDS:
            with self.subTest(mapper=row[0], submapper=row[1]):
                self.check(row)


def last(addr, data):
    """A write whose own cycle is the last: what follows are the cycles after it."""
    return "w %04X %02X;clk 1" % (addr, data)


class Chip(BoardCase):
    def after(self, commands, base=BASE):
        """What is mapped: PRG pages from the game's place on, CHR pages, and nametables."""
        got = self.run_cmds(multicart(), commands + READS)
        self.assertNotIn("err", got)
        seen = pages(got[-(len(READ_PRG) + len(READ_CHR) + 4):])
        return [page - base for page in seen[0]], seen[1], seen[2]

    # ---- The chip's own registers ----

    def test_power_on(self):
        """No register is locked, and the first 128 KiB are there: 16 KiB at $8000, and the last of them at $C000."""
        got = self.after([], base=0)
        self.assertEqual(got[0], [0, 1, 14, 15])
        self.assertEqual(got[2], [3, 4, 3, 4])
        # Nothing at $6000, and CHR RAM can't be written.
        self.assertEqual(self.run_cmds(multicart(), ["w 6000 12;clk 2;r 6000;pw 0000 55;pr 0000"]), ["--", "00"])

    def test_prg_modes(self):
        """With PRG bank A = 12, and B, C and D as they are at power-on: 1, 254 and 255."""
        for mode, want in enumerate([[12, 13, 254, 255], [254, 255, 12, 13], [12, 13, 254, 255], [254, 255, 12, 13],
                                     [12, 1, 254, 255], [254, 1, 12, 255], [0, 1, 2, 3], [12, 13, 14, 15]]):
            # A whole game of 2 MiB is as large as this image.
            got = self.after(setup(prg_mode=mode, prg_a=6, base=0), base=0)
            self.assertEqual(got[0], want, mode)

    def test_chr_modes(self):
        """CHR bank A is 0x188, and B to H are 1 to 7."""
        eight = list(range(0x188, 0x190))
        wanted = {0: eight, 1: [0, 1, 2, 3] * 2, 2: [0x188, 0x189, 2, 3, 4, 5, 6, 7], 3: [4, 5, 6, 7, 0x188, 0x189, 2, 3],
                  4: eight[:4] + [4, 5, 6, 7], 5: eight[:4] + [4, 5, 6, 7], 6: [0x188, 0x189, 2, 3, 4, 5, 6, 7],
                  7: [0x188, 1, 2, 3, 4, 5, 6, 7]}
        for mode, want in wanted.items():
            self.assertEqual(self.after(fill(512) + setup(chr_mode=mode, chr_a=0x31))[1], want, mode)

    def test_place_and_masks(self):
        """The mask's bits take address lines away, and the place's put them there."""
        got = self.after(setup(prg_mode=7, prg_a=0x1F, prg=64, base=128))
        self.assertEqual(got[0], [60, 61, 62, 63])
        got = self.after(setup(prg_mode=7, prg_a=0x1F, prg=16, base=128 + 48))
        self.assertEqual(got[0], [60, 61, 62, 63])
        got = self.after(setup(prg_mode=0, prg_a=0, prg=2, base=6), base=0)
        self.assertEqual(got[0], [6, 7, 6, 7])
        # Without the mask the two are combined with OR.
        got = self.after(setup(prg_mode=7, prg_a=6, prg=256, base=8), base=0)
        self.assertEqual(got[0], [12, 13, 14, 15])
        for size in (8, 16, 32, 64, 128, 256, 512):
            got = self.after(fill(512) + setup(chr_a=0x3F, chr_pages=size))
            self.assertEqual(got[1], list(range(size - 8, size)), size)

    def test_lock(self):
        rom = setup(prg_mode=7, prg_a=4, lock=False)
        self.assertEqual(self.after(rom + [write(0x5005, 0x08)])[0], [4, 5, 6, 7])
        self.assertEqual(self.after(rom + [write(0x5007, 0x82), write(0x5005, 0x08), write(0x5007, 0)])[0], [8, 9, 10, 11])
        # Every eighth address, and only up to $5FFF.
        self.assertEqual(self.after(rom + [write(0x5FFD, 0x08)])[0], [4, 5, 6, 7])
        self.assertEqual(self.after(rom + [write(0x4FFD, 0x08), write(0x6005, 0x08)])[0], [8, 9, 10, 11])

    def test_the_second_of_two_writes_is_ignored(self):
        rom = setup(prg_mode=7, lock=False)
        one, two = "w 5005 08;clk 1", "w 5005 10;clk 1"
        self.assertEqual(self.after(rom + [one, two])[0], [4, 5, 6, 7])
        self.assertEqual(self.after(rom + [one, two, two])[0], [4, 5, 6, 7])
        self.assertEqual(self.after(rom + [one, "clk 1", two])[0], [8, 9, 10, 11])

    def test_mirroring_and_four_screens(self):
        for value, want in enumerate([[3, 4, 3, 4], [2, 2, 4, 4], [4] * 4, [4] * 4]):
            self.assertEqual(self.after(setup(last=2 | value << 3))[2], want, value)
        self.assertEqual(self.after(setup(last=0x22))[2], [1, 2, 3, 4])
        # The console's RAM has nothing of it, but $3000 is still there. The tables are pages 252 to 255 of CHR RAM.
        got = self.run_cmds(multicart(), setup(last=0x22, chr_a=31) + MARKS + ["pw 3000 77", "ci 0;ci 400;pr 2000;pr 1000;pr 1C00"])
        self.assertEqual(got, ["77", "00", "01", "01", "04"])

    def test_ram(self):
        """Four pages of 8 KiB, by register 5, if bit 0 of register 7 has them on."""
        rom = setup(last=1, lock=False)
        store = [part for page in range(4) for part in (write(0x5005, page), "w 6000 %02X;w 7FFF %02X;clk 2" % (page + 1, page + 17))]
        look = [part for page in range(4) for part in (write(0x5005, page), "r 6000;r 7FFF")]
        got = self.run_cmds(multicart(), rom + store + look + [write(0x5007, 0), "r 6000;w 6000 99;clk 2", write(0x5007, 1), "r 6000"])
        self.assertEqual(got, ["01", "11", "02", "12", "03", "13", "04", "14", "--", "04"])

    def test_reset_does_nothing(self):
        rom = setup(prg_mode=7, prg_a=4)
        self.assertEqual(self.after(rom + ["rst 0"]), self.after(rom))
        self.assertEqual(self.after(rom + ["rst 1"])[0], [8, 9, 10, 11])

    # ---- Mappers that no board in ratnes has the same way ----

    def test_nrom_reads_zero_at_5000(self):
        self.assertEqual(self.run_cmds(multicart(), ["r 5000;r 5FFF;r 4FFF;r 4020"]), ["00", "00", "--", "--"])
        self.assertEqual(self.run_cmds(multicart(), setup(code=1) + ["r 5000"]), ["--"])

    def test_h3001(self):
        """Mapper 65: here $C000 has a register for the bank at $C000."""
        rom = setup(code=14, prg_mode=4, chr_mode=7, prg=64)
        self.assertEqual(self.after(rom + [write(0xC000, 0x15)])[0], [0, 1, 21, 63])

    def test_unrom_512(self):
        """Mapper 30: PRG and one screen, but its CHR bank does nothing here."""
        rom = fill(32) + setup(code=1, flags=2, prg=64, chr_pages=32)
        self.assertEqual(self.after(rom + [write(0xC000, 0xE5)]), ([10, 11, 62, 63], list(range(8)), [4] * 4))

    def test_sunsoft_2(self):
        """Mapper 93: the bank, and whether CHR RAM can be written."""
        rom = setup(code=5, prg=16, chr_pages=8)
        self.assertEqual(self.after(rom + [write(0x8000, 0x51)])[0], [10, 11, 14, 15])
        got = self.run_cmds(multicart(), rom + [write(0x8000, 1), "pw 0000 12", write(0x8000, 0), "pw 0000 34;pr 0000"])
        self.assertEqual(got, ["12"])

    def test_nanjing(self):
        """Mapper 163: the bank's halves at $5000 and $5200, and a half of the picture for each 4 KiB of CHR."""
        rom = fill(8) + setup(code=6, prg_mode=6, chr_mode=0, chr_pages=8)
        self.assertEqual(self.after(rom + [write(0x5000, 0x05)])[0], [20, 21, 22, 23])
        self.assertEqual(self.after(rom + [write(0x5000, 0x05), write(0x5200, 1)])[0], [84, 85, 86, 87])
        self.assertEqual(self.after(rom + [write(0x5000, 0x05), write(0x5100, 6)])[0], [12, 13, 14, 15])
        self.assertEqual(self.after(rom + [write(0x5000, 0x85)])[1], [0, 1, 2, 3, 0, 1, 2, 3])
        # Line 128: the fourth nametable read in a row counts one.
        line = "pr 0000;pr 2000;pr 2000;pr 2000;pr 2000;"
        got = self.run_cmds(multicart(), rom + [write(0x5000, 0x85), "clk 20", line * 128, "pr 1001;pr 0000", line, "pr 0000"])
        self.assertEqual((got[-7], got[-1]), ("00", "04"))
        # What it reads: $5100 and, by a bit that two writes to $5101 turn, $5500.
        got = self.run_cmds(multicart(), rom + [write(0x5000, 0x12), write(0x5200, 0x03), write(0x5300, 0x44), write(0x5180, 0xA7),
                                                "r 5100;r 5500", write(0x5101, 1), write(0x5101, 0), "r 5500;r 5000"])
        self.assertEqual(got, ["%02X" % (0x57 | (0xA7 ^ 0xFF)), "12", "44", "--"])

    def test_jy(self):
        """Mapper 90, as far as two games need it."""
        rom = fill(256) + setup(code=13, prg_mode=4, chr_mode=7, prg=64, chr_pages=256)
        cmds = [write(0x8000 + n, 0x40 | 7 * n) for n in range(4)] + [write(0x9000 + n, 0x81 + n) for n in range(8)]
        self.assertEqual(self.after(rom + cmds + [write(0xD001, 1)]), ([0, 7, 14, 21], list(range(0x81, 0x89)), [2, 2, 4, 4]))
        got = self.run_cmds(multicart(), rom + [write(0x5800, 0xC7), write(0x5801, 0x3B), "r 5800;r 5801;r 5802"])
        self.assertEqual(got, ["%02X" % (0xC7 * 0x3B & 255), "%02X" % (0xC7 * 0x3B >> 8), "--"])

    def test_mmc5(self):
        rom = fill(256) + setup(code=15, prg_mode=4, chr_mode=7, prg=32, chr_pages=256)
        cmds = [write(0x5115, 0x86), write(0x5116, 0x85), write(0x5117, 0x9F)]
        cmds += [write(0x5120 + n, 0x20 + n) for n in range(4)] + [write(0x5128 + n, 0x90 + n) for n in range(4)]
        self.assertEqual(self.after(rom + cmds)[:2], ([6, 7, 5, 31], [0x20, 0x21, 0x22, 0x23, 0x90, 0x91, 0x92, 0x93]))
        for value, want in ((0x00, [4] * 4), (0x44, [3, 4, 3, 4]), (0x50, [2, 2, 4, 4]), (0x55, [4] * 4), (0xFF, [1, 2, 3, 4])):
            self.assertEqual(self.after(rom + [write(0x5105, value)])[2], want, value)

    def test_mapper_42(self):
        rom = fill(256) + setup(code=23, prg_mode=7, prg_a=6, prg=16, chr_pages=256)
        got = self.after(rom + [write(0xE000, 0x0B), write(0x8000, 0x13), write(0xE001, 8)])
        self.assertEqual(got, ([12, 13, 14, 15], list(range(0x98, 0xA0)), [2, 2, 4, 4]))
        self.assertEqual(self.run_cmds(multicart(), rom + [write(0xE000, 0x0B), "r 6100"]), ["%02X" % (BASE + 11)])

    def test_mapper_36(self):
        rom = fill(128) + setup(code=29, prg_mode=7, prg=16, chr_pages=128)
        self.assertEqual(self.after(rom + [write(0x8000, 0x25)])[:2], ([8, 9, 10, 11], list(range(40, 48))))
        self.assertEqual(self.after(rom + [write(0x8000, 0x25), write(0xFFFE, 0x13)])[0], [8, 9, 10, 11])
        self.assertEqual(self.run_cmds(multicart(), rom + [write(0x8000, 0x25), "r 4100;r 4200;r 5F00"]), ["20", "--", "20"])

    def test_mapper_83(self):
        """16 KiB banks, ROM at $6000 and the switches, which are the flags."""
        rom = fill(512) + setup(code=35, flags=4, prg_mode=4, chr_mode=6, prg=32)
        for addr in range(0x8312, 0x8317):
            self.assertEqual(self.after(rom + [write(0x8314, 0), write(addr, 0x93)])[1][4:6], [0x126, 0x127], addr)
        rom = setup(code=35, flags=2, prg_mode=0, chr_mode=7, prg=32)
        self.assertEqual(self.after(rom + [write(0x8000, 5)])[0], [10, 11, 30, 31])
        got = self.run_cmds(multicart(), rom + [write(0x8100, 0x20), write(0x8303, 9), "r 6100;r 5000"])
        self.assertEqual(got, ["%02X" % (BASE + 9), "02"])

    def test_sunsoft_fme7_at_6000(self):
        rom = setup(code=25, prg_mode=4, chr_mode=7, prg=64, last=3)
        select = [write(0x8000, 8)]
        got = self.run_cmds(multicart(), rom + ["w 6100 12;clk 2"] + select + [write(0xA000, 0x0B), "r 6100", write(0xA000, 0xC0), "r 6100",
                                                                               write(0xA000, 0x40), "r 6100"])
        self.assertEqual(got, ["%02X" % (BASE + 11), "12", "--"])

    def test_mmc1_ram(self):
        """With flag 0, CHR bank 0's bit 3 chooses one of two pages of RAM, 3 and 2."""
        def serial(addr, value):
            return [write(addr, value >> n & 1) for n in range(5)]
        rom = setup(code=16, flags=1, last=3) + [write(0x8000, 0x80)]
        got = self.run_cmds(multicart(), rom + serial(0xA000, 0) + ["w 6000 11;clk 2"] + serial(0xA000, 8) + ["w 6000 22;clk 2;r 6000"]
                            + serial(0xA000, 0) + ["r 6000"] + serial(0xE000, 0x10) + ["r 6000"])
        self.assertEqual(got, ["22", "11", "--"])

    def test_tile_latches(self):
        """The MMC2's, by the reads of tiles $FD and $FE. The change is there already for that read itself."""
        rom = fill(128) + setup(code=17, prg_mode=4, chr_mode=5, prg=16, chr_pages=128)
        rom += [write(0xB000, 5), write(0xC000, 6), write(0xD000, 7), write(0xE000, 8)]
        looks = ["pr 0000;pr 1000", "pr 0FE8", "pr 0000;pr 1000", "pr 1FE8;pr 0000;pr 1000", "pr 0FD8;pr 0000;pr 1000", "pr 1FD8;pr 1000"]
        got = self.run_cmds(multicart(), rom + looks)
        self.assertEqual([got[n] for n in (0, 1, 3, 4, 6, 7, 9, 10, 12)], ["14", "1C", "18", "1C", "18", "20", "14", "20", "1C"])

    # ---- Interrupts ----

    def cycles(self, commands, most):
        """How many cycles after the last write the interrupt comes."""
        got = self.run_cmds(multicart(), commands + ["irq"] + ["clk 1;irq"] * most)
        self.assertEqual(got[0], "0")
        return got.index("1") if "1" in got else None

    def test_counters_of_cycles(self):
        rows = [
            # VRC3: up from the latch. Only a write that finds it going has it start from there.
            ("73", setup(19) + [write(0x8000, 0), write(0x9000, 0xF), write(0xA000, 0xF), write(0xB000, 0xF), write(0xC000, 2), last(0xC000, 2)], 16),
            ("73, 8 bits", setup(19) + [write(0x8000, 8), write(0x9000, 0xF), write(0xC000, 6), last(0xC000, 6)], 8),
            # VRC4: lines of 114, 114 and 113 cycles. It has no mode that counts cycles.
            ("23", setup(24, 4) + [write(0xF000, 0xE), write(0xF001, 0xF), last(0xF002, 2)], 228),
            ("23, 3 lines", setup(24, 4) + [write(0xF000, 0xD), write(0xF001, 0xF), last(0xF002, 2)], 341),
            ("23, cycles", setup(24, 4) + [write(0xF000, 0xE), write(0xF001, 0xF), last(0xF002, 6)], 228),
            # The Sunsoft chip's is a cycle after the counter has gone below 0.
            ("69", setup(25) + [write(a, d) for a, d in ((0x8000, 14), (0xA000, 20), (0x8000, 15), (0xA000, 0), (0x8000, 13))]
             + [last(0xA000, 0x81)], 22),
            ("69, no interrupt", setup(25) + [write(a, d) for a, d in ((0x8000, 14), (0xA000, 20), (0x8000, 13))] + [last(0xA000, 0x80)], None),
            ("18", setup(7) + [write(0xE000, 4), write(0xE001, 1), write(0xF000, 0), last(0xF001, 1)], 21),
            ("18, 4 bits", setup(7) + [write(0xE000, 4), write(0xE001, 1), write(0xF000, 0), last(0xF001, 9)], 5),
            ("65", setup(14) + [write(0x9005, 0), write(0x9006, 20), write(0x9004, 0), last(0x9003, 0x80)], 20),
            ("83", setup(35) + [write(0x8100, 0x80), write(0x8200, 20), last(0x8201, 0)], 21),
            ("83, off", setup(35) + [write(0x8100, 0), write(0x8200, 20), last(0x8201, 0)], None),
            ("67", setup(36) + [write(0xC800, 0), write(0xC800, 20), last(0xD800, 0x10)], 21),
        ]
        for name, commands, want in rows:
            with self.subTest(name):
                self.assertEqual(self.cycles(commands, 400), want)

    def test_acknowledging(self):
        rows = [
            (setup(19) + [write(0xC000, 2), "clk 70000"], 0xD000, 0),
            (setup(24, 4) + [write(0xF002, 2), "clk 30000"], 0xF003, 0),
            (setup(25) + [write(0x8000, 13), write(0xA000, 0x81), "clk 9"], 0xA000, 0),
            (setup(7) + [write(0xF000, 0), write(0xF001, 1), "clk 9"], 0xF001, 0),
            (setup(14) + [write(0x9006, 5), write(0x9004, 0), write(0x9003, 0x80), "clk 9"], 0x9004, 0),
            (setup(35) + [write(0x8100, 0x80), write(0x8201, 0), "clk 9"], 0x8200, 9),
            (setup(36) + [write(0xD800, 0x10), "clk 9"], 0x8000, 0),
        ]
        for commands, addr, data in rows:
            with self.subTest("%04X" % addr):
                self.assertEqual(self.run_cmds(multicart(), commands + ["irq", write(addr, data), "irq"]), ["1", "0"])

    def test_mapper_42_counts_to_24576(self):
        rom = setup(23) + [last(0xE002, 2)]
        got = self.run_cmds(multicart(), rom + ["clk 24575;irq;clk 1;irq;clk 8191;irq;clk 1;irq"])
        self.assertEqual(got, ["0", "1", "1", "0"])
        # The first write that stops it leaves the count, and the second clears it.
        self.assertEqual(self.run_cmds(multicart(), rom + ["clk 24576", write(0xE002, 0), "irq", write(0xE002, 0), "irq"]), ["1", "0"])

    RISE = "pa 0000;clk 4;pa 1000;clk 2;irq"

    def test_the_lines_of_an_mmc3(self):
        """An interrupt when the counter gets to 0, and none from a counter that was 0 all the time."""
        for latch, want in ((1, 2), (2, 3), (5, 6), (0, None)):
            rom = setup(20) + [write(0xC000, latch), write(0xC001, 0), write(0xE000, 0), write(0xE001, 0)]
            got = self.run_cmds(multicart(), rom + [self.RISE] * 8)
            self.assertEqual(got.index("1") + 1 if "1" in got else None, want, latch)
        # A12 has to be low for three cycles.
        rom = setup(20) + [write(0xC000, 1), write(0xC001, 0), write(0xE001, 0)]
        self.assertEqual(self.run_cmds(multicart(), rom + ["pa 0000;clk 2;pa 1000;clk 2;irq"] * 8), ["0"] * 8)
        # Mapper 48 has the latch inverted, and its registers elsewhere.
        rom = setup(22, 1) + [write(0xC000, 0xFD), write(0xC001, 0), write(0xC002, 0)]
        self.assertEqual(self.run_cmds(multicart(), rom + [self.RISE] * 3 + [write(0xC003, 0), "irq"]), ["0", "0", "1", "0"])

    def test_the_lines_of_the_jy_chip(self):
        """A counter of 11 bits that every rise of A12 moves, however short A12 was low."""
        rise = "pa 0000;clk 1;pa 1000;clk 2;irq"
        rom = setup(13) + [write(0xC006, 0x55), write(0xC004, 0x55 ^ 3), write(0xC005, 0x55 ^ 1), write(0xC003, 0)]
        got = self.run_cmds(multicart(), rom + [rise] * 14 + [write(0xC002, 0), "clk 1;irq"])
        self.assertEqual(got, ["0"] * 11 + ["1"] * 3 + ["0"])

    def test_the_lines_of_an_mmc5(self):
        """The fourth read of a nametable in a row is a new line."""
        line = "pr 0000;pr 2000;pr 2000;pr 2000;pr 2000;clk 1;irq"
        rom = setup(15) + [write(0x5203, 5), write(0x5204, 0x80), "clk 20;pr 0000;clk 1"]
        got = self.run_cmds(multicart(), rom + [line] * 8)[1:]
        self.assertEqual(got[5::6], ["0"] * 5 + ["1"] * 3)
        got = self.run_cmds(multicart(), rom + [line] * 6 + ["r 5204;clk 1;pr 0000;irq;r 5204;clk 20;r 5204"])
        self.assertEqual(got[-5:-1] + got[-1:], ["C0", got[-4], "0", "40", "00"])

    # ---- States ----

    def test_state(self):
        done = subprocess.run([STATECHECK, "roundtrip", self.rom(multicart()), "200", "3"], capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
