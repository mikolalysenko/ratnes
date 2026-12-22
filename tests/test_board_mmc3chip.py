"""Tests for the MMC3 boards with one more chip (`crates/cart/src/board/mmc3chip.rt` and
`mmc3chip_flash.rt`).

The registers are read off the wiki's pages for mappers 292, 406, 451 and 594, the flash chip's commands,
status bits and times off the MX29F040C's data sheet. They pin those texts, not a console.
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import BoardCase, nes2
from harness import RATNES, STATECHECK
from test_board_mmc3ext import (CHR, HORIZONTAL, MMC3, PRG, READ_PRG, TABLES, VERTICAL, low, patterns,
                                prg_rom)
from test_board_mmc3multi import up
from test_board_mmc3x import READ_CHR

CLOCK = 1789772.7
# $555 and $2AA on the chip's 11 lines, in the last page. On 406 these are also writes to the MMC3's
# interrupt registers, on 451 to its bank register.
FIRST, SECOND = "E555", "E2AA"
FLASH = [(406, 0), (406, 1), (451, 0)]


def unlock(last):
    return ["w %s AA" % FIRST, "w %s 55" % SECOND, "w %s %s" % (FIRST, last)]


ERASE = unlock("80") + unlock("AA")[:2]
FILL = ["pw 2000 11;pw 2C00 22"]


def wait(cycles):
    """`clk` takes up to a million at a time."""
    return ["clk 1000000"] * (cycles // 1000000) + ["clk %d" % (cycles % 1000000)]


def mode(outer, extra=0):
    return "w B000 %02X;w 9000 %02X" % (outer, extra)


def halves(pages, second):
    return pages[:4] + [page + second for page in pages[4:]]


def latched(first, second):
    """Fills 292's two registers: an index, a byte written anywhere, and a read that takes it."""
    return ["w 6000 C0;w 0010 %02X;r 6000;w 7FFF E0;w 07F0 %02X;r 7FFF" % (first, second)]


def chr_292(first, second, regs, inverted):
    """The eight 1 KiB pages of CHR, by the C code of the wiki's page for 292."""
    own = regs[2:6] if inverted else [regs[0], regs[0], regs[1], regs[1]]
    extra = [first] * 2 + [(second << 1) & 0x80] * 2
    pages = [((extra[n] ^ (own[n] >> 1)) << 1) + (n & 1) for n in range(4)]
    return pages + [((second & 0x3F) << 2) + n for n in range(4)]


class Mmc3ChipBoard(BoardCase):
    def image(self, mapper, submapper=0, **more):
        if mapper == 292:
            return nes2(prg_rom(64), patterns(512), mapper=292, **more)
        if mapper == 594:
            return nes2(prg_rom(384), patterns(1024), mapper=594, **more)
        if mapper == 451:
            return nes2(prg_rom(64), b"", mapper=451, chr_ram_shift=8, **more)
        return nes2(prg_rom(64), patterns(256), mapper=406, submapper=submapper, **more)

    def pages(self, rom, cmds):
        got = self.run_cmds(rom, cmds + READ_PRG + READ_CHR)
        self.assertNotIn("err", got)
        # The reads that load 292's registers find nothing at $6000.
        got = [int(value, 16) for value in got if value != "--"]
        got = [first | second << 8 for first, second in zip(got[::2], got[1::2])]
        return got[:4], got[4:]

    # ---- 406 ----

    def test_406_wiring(self):
        """CPU A1 in the place of A0; or $8000 and $E000 changed over."""
        by_a1 = [pair.replace("8001", "8002") for pair in MMC3]
        self.assertEqual(self.pages(self.image(406), by_a1), (PRG, CHR))
        # A0 says nothing, and 60-pin code does nothing for the 72-pin board.
        self.assertEqual(self.pages(self.image(406), [p.replace("8000", "8001").replace("8002", "8003") for p in by_a1]),
                         (PRG, CHR))
        swapped = [pair.replace("w 8", "w E") for pair in MMC3]
        self.assertEqual(self.pages(self.image(406, 1), swapped), (PRG, CHR))
        self.assertNotEqual(self.pages(self.image(406, 1), by_a1), (PRG, CHR))
        self.assertNotEqual(self.pages(self.image(406, 0), swapped), (PRG, CHR))

    def test_406_nametables(self):
        for submapper in (0, 1):
            for way, wanted in ((0, VERTICAL), (1, HORIZONTAL)):
                got = self.run_cmds(self.image(406, submapper), ["w A000 00"] + FILL + ["w A000 %02X" % way] + TABLES)
                self.assertEqual(got, wanted.split())

    def test_interrupts(self):
        rise = ["pa 0000;clk 12;pa 1000;irq"]
        for mapper, submapper, start, stop in (
                (406, 0, "w C000 01;w C002 00;w E002 00", "w E000 00;irq"),
                (406, 1, "w C000 01;w C001 00;w 8001 00", "w 8000 00;irq"),
                # A write to $C002 is a latch of 1, a reload and an enable.
                (451, 0, "w C002 00", "w C0FF 00;irq"),
                (594, 0, "w C000 01;w C001 00;w E001 00", "w E000 00;irq")):
            with self.subTest(mapper=mapper, submapper=submapper):
                got = self.run_cmds(self.image(mapper, submapper), [start] + rise * 2 + [stop])
                self.assertEqual(got, ["0", "1", "0"])

    def test_no_ram(self):
        for mapper, submapper in FLASH:
            cmds = ["w A001 80;w 6123 5A;r 6123;r 5001"]
            self.assertEqual(self.run_cmds(self.image(mapper, submapper), cmds), ["--", "--"])

    # ---- 451 ----

    def test_451_banks(self):
        for value, (second, third, chr_page) in enumerate([(0x10, 0x20, 0), (0x11, 0x21, 1), (0x18, 0x28, 0),
                                                           (0x19, 0x29, 1)]):
            fill = ["w E000 00;pw 0123 40;w E001 00;pw 0123 41"]
            got = self.run_cmds(self.image(451), fill + ["w %04X FF" % (0xFFFC + value)] + READ_PRG + ["pr 0123"])
            self.assertEqual([int(v, 16) for v in got], [0, 0, second, 0, third, 0, 0x30, 0, 0x40 + chr_page])
        self.assertEqual(self.pages(self.image(451), MMC3 + ["w E000 00"])[0], [0, 0x10, 0x20, 0x30])

    def test_451_nametables(self):
        for way, wanted in (("A000", VERTICAL), ("BFFE", VERTICAL), ("A001", HORIZONTAL), ("BFFF", HORIZONTAL)):
            got = self.run_cmds(self.image(451), ["w A000 01"] + ["w A000 00"] + FILL + ["w %s 00" % way] + TABLES)
            self.assertEqual(got, wanted.split())

    # ---- The flash chip ----

    def test_identity(self):
        for (mapper, submapper), wanted in zip(FLASH, (["C2", "A4"], ["01", "A4"], ["37", "86"])):
            rom = self.image(mapper, submapper)
            reads = ["r E000", "r E001", "r E002", "r E100", "r E101"]
            for leave in (["w E123 F0"], unlock("F0")):
                got = self.run_cmds(rom, unlock("90") + reads + leave + ["r E100", "r E102"])
                page = 0x30 if mapper == 451 else 0x3F
                self.assertEqual(got, wanted + ["00"] + wanted + ["%02X" % page, "00"], (mapper, submapper))

    def test_programming_a_byte(self):
        for mapper, submapper in FLASH:
            rom = self.image(mapper, submapper)
            start = unlock("A0") + ["w E120 5A"]
            with self.subTest(mapper=mapper, submapper=submapper):
                # Busy: DQ7 is the complement of the data's, DQ6 toggles; at any address.
                self.assertEqual(self.run_cmds(rom, start + ["r E120", "r E120", "r 8000", "r E120"]),
                                 ["C0", "80", "C0", "80"])
                done = start + ["clk 40"]
                self.assertEqual(self.run_cmds(rom, done + ["r E120", "r E120", "r E121"]), ["5A", "5A", "FF"])
                # Only an erase sets bits.
                again = done + unlock("A0") + ["w E120 F0", "r E120", "clk 40", "r E120"]
                self.assertEqual(self.run_cmds(rom, again), ["40", "50"])
                # Deaf while it is busy, and one unlocking serves one byte.
                self.assertEqual(self.run_cmds(rom, start + ["w E121 00", "clk 40", "w E121 00", "r E120", "r E121"]),
                                 ["5A", "FF"])

    def test_how_long_it_is_busy(self):
        """The data sheet's typical times: 9 us, 0.7 s and 4 s."""
        for commands, seconds in ((unlock("A0") + ["w E120 FF"], 9e-6), (ERASE + ["w E000 30"], 0.7),
                                  (ERASE + ["w %s 10" % FIRST], 4)):
            cycles = round(seconds * CLOCK)
            got = self.run_cmds(self.image(406), commands + wait(cycles - 2) + ["r 8000", "clk 4", "r F120"])
            self.assertNotEqual(got[0], "FF")
            self.assertEqual(got[1], "FF")

    def test_erasing_a_sector(self):
        """64 KiB, here pages $30 to $37 of 451, whose fixed page is $30; $28 is in another."""
        rom = self.image(451)
        busy = ["r E100", "r E100", "r C100", "r C100"]
        got = self.run_cmds(rom, ERASE + ["w E002 30"] + busy + wait(1260000) + ["w E002 00", "r E100", "r FFFC", "r C100", "r 8100"])
        # DQ3, and DQ2 beside DQ6 only in the sector itself.
        self.assertEqual(got, ["4C", "08", "48", "08", "FF", "FF", "28", "00"])

    def test_erasing_the_chip(self):
        for mapper, submapper in FLASH:
            rom = self.image(mapper, submapper)
            got = self.run_cmds(rom, ERASE + ["w %s 10" % FIRST, "r 8100", "r E100"] + wait(7200000)
                                + ["r %s100" % bank for bank in "8ACE"])
            self.assertEqual(got, ["4C", "08"] + ["FF"] * 4)
            # Not a sector's command, and not at this address.
            got = self.run_cmds(rom, ERASE + ["w E123 10", "r E102"] + wait(7200000) + ["r E102"])
            self.assertEqual(got, ["00", "00"])

    def test_wrong_commands(self):
        good = unlock("A0")
        for at, wrong in ((0, "w E555 AB"), (0, "w E554 AA"), (1, "w E2AB 55"), (1, "w E2AA 54"), (2, "w E555 A1"),
                          (2, "w E556 A0")):
            with self.subTest(wrong=wrong):
                commands = good[:at] + [wrong] + good[at + 1:]
                got = self.run_cmds(self.image(406), commands + ["w E120 00", "clk 40", "r E120"])
                self.assertEqual(got, ["FF"])
        # Line A11 and those above it don't count.
        got = self.run_cmds(self.image(406), ["w ED55 AA;w FAAA 55;w F555 A0;w E120 00;clk 40;r E120"])
        self.assertEqual(got, ["00"])

    def test_the_mmc3_hears_the_same_writes(self):
        """The chip takes a byte at the page that the write finds there."""
        # On 406 $8002 has the data of the register chosen before, here PRG's page at $8000.
        cmds = ["w 8000 06;w 8002 09"] + unlock("A0") + ["w 8102 05", "clk 40", "r 8100", "w 8002 09", "r 8102"]
        self.assertEqual(self.run_cmds(self.image(406), cmds), ["05", "00"])

    def test_saving(self):
        """A program in the console's RAM writes a byte, and `--save-ram` keeps the whole chip."""
        def store(value, address):
            return bytes([0xA9, value, 0x8D, address & 0xFF, address >> 8])

        code = b"\xAD\x20\xE1\x85\x01"
        for value, address in ((0xAA, 0xE555), (0x55, 0xE2AA), (0xA0, 0xE555), (0x42, 0xE120)):
            code += store(value, address)
        # LDA $E120, CMP $E120, BNE back; STA $00; JMP to itself.
        code += b"\xAD\x20\xE1\xCD\x20\xE1\xD0\xF8\x85\x00"
        code += b"\x4C" + (0x0200 + len(code)).to_bytes(2, "little")
        prg = bytearray(prg_rom(64))
        # SEI; LDX #0; LDA $E300,X; STA $0200,X; INX; BNE back; JMP $0200.
        prg[-0x1E00:-0x1E00 + 15] = b"\x78\xA2\x00\xBD\x00\xE3\x9D\x00\x02\xE8\xD0\xF7\x4C\x00\x02"
        prg[-0x1D00:-0x1D00 + len(code)] = code
        prg[-4:-2] = b"\x00\xE2"
        with tempfile.TemporaryDirectory() as folder:
            save = os.path.join(folder, "chip.sav")
            path = self.rom(nes2(bytes(prg), patterns(256), mapper=406))
            for found in (b"FF", b"42"):
                done = subprocess.run([RATNES, "run", path, "--frames", "3", "--save-ram", save, "--peek", "0000,0001"],
                                      capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn(b"peek 0000=42", done.stdout)
                self.assertIn(b"peek 0001=" + found, done.stdout)
            with open(save, "rb") as kept:
                chip = kept.read()
        prg[63 * 8192 + 0x0120] = 0x42
        self.assertEqual(chip, bytes(prg))

    # ---- 594 ----

    def test_594_pages(self):
        rom = self.image(594)
        self.assertEqual(self.pages(rom, MMC3), (PRG, halves(CHR, 0x100)))
        for writes, prg, chr_pages in (
                (mode(0x40), up(0xC0, PRG), up(0x200, CHR)),
                (mode(0x7F), up(0xC0, PRG), up(0x200, CHR)),
                (mode(0x80), up(0x100, PRG), up(0x300, CHR)),
                ("w BFFF 80", up(0x100, PRG), up(0x300, CHR)),
                (mode(0x80) + ";w B001 00", PRG, halves(CHR, 0x100))):
            with self.subTest(writes=writes):
                self.assertEqual(self.pages(rom, MMC3 + [writes]), (prg, chr_pages))
        # Swapped halves of CHR: PPU A12 still picks the half of 512 KiB.
        got = self.pages(rom, MMC3 + ["w 8000 87"])
        self.assertEqual(got[1], halves(CHR[4:] + CHR[:4], 0x100))

    def test_594_extra_bank(self):
        rom = self.image(594)
        for outer, extra, page in ((0, 0, 0), (0, 0xFF, 0xFF), (0x40, 0x05, 0xC5), (0x40, 0xC5, 0xC5),
                                   (0x80, 0x05, 0x105), (0x80, 0x7F, 0x17F)):
            got = self.run_cmds(rom, [mode(outer, extra), "r 6100", "r 6101", "r 7FFD"])
            self.assertEqual(got, ["%02X" % (page & 0xFF), "%02X" % (page >> 8), "E0"], (outer, extra))
        # $9000 and $9001 aren't the MMC3's here, and $9001 does nothing that is known.
        got = self.pages(rom, MMC3 + ["w 8000 06;w 9001 10;w 9000 21"])
        self.assertEqual(got[0], PRG)
        self.assertEqual(self.run_cmds(rom, ["w 9000 21;w 9001 10;w 8FFE 00;r 6100"]), ["21"])

    def test_594_mirroring(self):
        for way, wanted in ((0, VERTICAL), (1, HORIZONTAL)):
            got = self.run_cmds(self.image(594), ["w A000 00"] + FILL + ["w A000 %02X" % way, "w B000 00"] + TABLES)
            self.assertEqual(got, wanted.split())

    def test_594_queue(self):
        """Bit 6 of $5001 falls with byte 512, and the other bits are the open bus."""
        rom = self.image(594)
        push = "w 5000 00"
        self.assertEqual(self.run_cmds(rom, ["w 5001 00"] + [push] * 511 + ["r 5001", push, "r 5001", "r 5FFF"]),
                         ["50", "10", "1F"])
        # Emptied by a write.
        self.assertEqual(self.run_cmds(rom, [push] * 600 + ["r 5001", "w 5001 00", "r 5001"]), ["10", "50"])
        # Nothing else answers there.
        self.assertEqual(self.run_cmds(rom, [push] * 600 + ["r 5000", "r 4FFF", "r 5002"]), ["--", "--", "--"])

    def test_594_rate(self):
        """Two samples to a byte, at 4, 8, 16 and 32 kHz; the queue holds 1024."""
        rom = self.image(594)
        for rate in range(4):
            second = 2000 << rate
            # From 1024, or more, the 513th byte to go leaves 511.
            for pushes in (1024, 1100):
                cycles = round(513 * CLOCK / second)
                cmds = ["w 5001 %02X" % (rate << 6 | 0x3F)] + ["w 5000 00"] * pushes
                got = self.run_cmds(rom, cmds + ["clk %d" % (cycles - 4), "r 5001", "clk 8", "r 5001"])
                self.assertEqual(got, ["10", "50"], (rate, pushes))

    # ---- 292 ----

    def test_292_banks(self):
        rom = self.image(292)
        regs = [0x10, 0x22, 0x34, 0x45, 0x56, 0x67]
        for first, second in ((0x00, 0x00), (0x05, 0x12), (0x80, 0x40), (0xFF, 0xFF), (0x5A, 0xA5), (0x08, 0x3F)):
            for inverted in (False, True):
                got = self.pages(rom, MMC3 + ["w 8000 %02X" % (0x80 if inverted else 0)] + latched(first, second))
                self.assertEqual(got, (PRG, chr_292(first, second, regs, inverted)), (first, second, inverted))

    def test_292_takes_the_last_byte_written_anywhere(self):
        """A write to any address counts, and $8000-$FFFF is no exception. The index is a write too."""
        rom = self.image(292)
        for addr in ("0000", "1FFF", "2003", "3FFF", "4000", "4014", "4015", "4016", "4017", "401F", "5000", "E000"):
            got = self.run_cmds(rom, ["w 6000 C0;w 0010 11;w %s 06;r 6000;pr 0000" % addr])
            self.assertEqual(got[-1], "0C", addr)
        self.assertEqual(self.run_cmds(rom, ["w 6000 C0;r 6000;pr 0000;pr 0001"])[-2:], ["80", "01"])
        # Reads leave the byte alone, and take it again and again.
        got = self.run_cmds(rom, ["w 6000 C0;w 0010 11;r 8000;r 6000;w 6000 E0;w 0010 07;r 6000;r 6001;pr 0000;pr 1000"])
        self.assertEqual(got[-2:], ["22", "1C"])

    def test_292_only_while_ram_is_enabled(self):
        rom = self.image(292)
        got = self.run_cmds(rom, ["w 6000 C0;w 0010 03;r 6000;w A001 00;w 6000 E0;w 0010 09;r 6000;pr 0000;pr 1000",
                                  "w A001 80;w 0010 09;r 6000;pr 0000;pr 1000"])
        self.assertEqual([value for value in got if value != "--"], ["06", "00", "12", "00"])
        # The board has no RAM: a read gives what was on the bus.
        self.assertEqual(self.run_cmds(rom, ["w 6123 5A;r 6123;r 5FFF"]), ["--", "--"])

    def test_292_in_a_console(self):
        """Which byte the board has after each kind of write, seen through the bank at PPU $0000."""
        def show(kind):
            # LDA $6000; JSR show
            return kind + b"\xAD\x00\x60\x20\x00\xE1"

        code = b"\x78\xA2\xFF\x9A\xE8\xA9\x80\x8D\x01\xA0"                 # SEI; LDX #$FF; TXS; INX; LDA #$80; STA $A001
        code += b"\x2C\x02\x20\x10\xFB" * 2                                 # two vertical blanks: BIT $2002; BPL back
        code += b"\xA9\x2A\x8D\xFF\x02\xA9\xC0\x8D\x00\x60"                 # LDA #$2A; STA $02FF; LDA #$C0; STA $6000
        code += show(b"\xA9\x11\x85\x10")                                    # LDA #$11; STA $10
        code += show(b"\xE6\x10")                                            # INC $10: $11 again, then $12
        code += show(b"\xA9\x33\x48")                                        # LDA #$33; PHA
        code += show(b"\xA9\x05\x8D\x11\x40")                                # LDA #$05; STA $4011
        code += show(b"\xA9\x06\x8D\x16\x40")                                # LDA #$06; STA $4016
        code += show(b"\xA9\x09\x8D\x18\x40")                                # LDA #$09; STA $4018
        code += show(b"\xA9\x0B\x8D\x03\x20")                                # LDA #$0B; STA $2003
        code += show(b"\xA9\x02\x8D\x14\x40")                                # LDA #$02; STA $4014, whose last byte is $2A
        code += b"\x4C" + (0xE000 + len(code)).to_bytes(2, "little")
        # LDA #0; STA $2006; STA $2006; LDA $2007; LDA $2007; STA $30,X; INX; RTS
        read = b"\xA9\x00\x8D\x06\x20\x8D\x06\x20\xAD\x07\x20\xAD\x07\x20\x95\x30\xE8\x60"
        self.assertLessEqual(len(code), 0x100)
        prg = bytearray(prg_rom(64))
        prg[-0x2000:-0x2000 + len(code)] = code
        prg[-0x1F00:-0x1F00 + len(read)] = read
        path = self.rom(nes2(bytes(prg), patterns(512), mapper=292))
        spots = ",".join("%04X" % (0x30 + n) for n in range(8))
        done = subprocess.run([RATNES, "run", path, "--frames", "6", "--peek", spots], capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        got = [int(line.split(b"=")[1], 16) // 2 for line in done.stdout.splitlines() if line.startswith(b"peek ")]
        self.assertEqual(["%02X" % value for value in got], ["11", "12", "33", "05", "06", "09", "0B", "2A"])

    # ---- All ----

    def test_resets(self):
        for mapper, cmds in ((406, [p.replace("8001", "8002") for p in MMC3]), (594, MMC3 + [mode(0x40)]),
                             (292, MMC3 + latched(0x05, 0x12))):
            rom = self.image(mapper)
            self.assertEqual(self.pages(rom, cmds + ["rst 0"]), self.pages(rom, cmds))
        self.assertEqual(self.pages(self.image(451), ["w E003 00;rst 0"])[0], [0, 0x19, 0x29, 0x30])

    def test_unmasked_low_bits(self):
        """PRG pages wrap at the MMC3's 512 KiB in each of 594's spaces."""
        rom = self.image(594)
        got = self.pages(rom, MMC3 + ["w 8000 06;w 8001 45", mode(0x40)])
        self.assertEqual(got[0], up(0xC0, low([0x45, 9, 62, 63], 63, 0)))

    def test_state_round_trip(self):
        for mapper, submapper in FLASH + [(594, 0), (292, 0)]:
            with self.subTest(mapper=mapper, submapper=submapper):
                path = self.rom(self.image(mapper, submapper))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
