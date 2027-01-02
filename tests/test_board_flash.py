"""Tests for UNROM 512, GTROM and mappers 218 and 595 (`crates/cart/src/board/ntbank_flash.rt`).

The wiring is read off https://www.nesdev.org/wiki/UNROM_512, https://www.nesdev.org/wiki/GTROM,
https://www.nesdev.org/wiki/INES_Mapper_218 and https://www.nesdev.org/wiki/NES_2.0_Mapper_595, and the flash chip's commands and status bits
off its data sheet, https://ww1.microchip.com/downloads/en/DeviceDoc/20005022C.pdf. They pin
those texts, not a cartridge.
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import nes2, run_cartcheck
from harness import RATNES, STATECHECK, ines, ratnes
from test_board_paged import H, HIGH, LAST, LOW, SECOND, V, prg_rom

READS = ["r 8100", "r A100", "r C100", "r E100"]


def unlock30(last):
    """The chip's $5555 is $9555 in bank 1, and its $2AAA is $AAAA in bank 0."""
    return ["w C000 01", "w 9555 AA", "w C000 00", "w AAAA 55", "w C000 01", "w 9555 " + last]


def unlock111(last):
    return ["w D555 AA", "w AAAA 55", "w D555 " + last]


def shift595(bank):
    """Five writes, the lowest bit first. Only bit 0 of each counts."""
    return ["w %04X %02X" % (0xC000 + 0x0CCC * n, 0xFE | bank >> n & 1) for n in range(5)]


class FlashBoardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.prg = prg_rom()

    def rom(self, image):
        path = os.path.join(self.dir.name, "flash.nes")
        with open(path, "wb") as out:
            out.write(image)
        return path

    def run_cmds(self, image, commands):
        done = run_cartcheck(self.rom(image), "\n".join(commands) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").split()

    def pages(self, image, commands):
        return [int(v, 16) for v in self.run_cmds(image, commands + READS)]

    def saving(self):
        return ines(self.prg, mapper=30, flags6=2)

    def test_unrom512_prg(self):
        whole, upper = [10, 11, SECOND, LAST], [0, 1, SECOND, LAST]
        # Which half has the latch, and whether the ROM's own byte joins in.
        for image, low_half, conflicts in (
                (ines(self.prg, mapper=30), whole, True),
                (self.saving(), upper, False),
                (nes2(self.prg, mapper=30, submapper=1, chr_ram_shift=9), upper, False),
                (nes2(self.prg, mapper=30, submapper=2, chr_ram_shift=9), whole, True),
                (nes2(self.prg, mapper=30, submapper=3, chr_ram_shift=9), upper, False),
                (nes2(self.prg, mapper=30, submapper=4, chr_ram_shift=9), upper, False)):
            with self.subTest(header=image[:16].hex()):
                self.assertEqual(self.pages(image, ["w C000 05"]), whole)
                self.assertEqual(self.pages(image, ["w 8000 05"]), low_half)
                # $E100 holds LAST, $3F.
                bank = (0x5F & LAST if conflicts else 0x5F) & 0x1F
                self.assertEqual(self.pages(image, ["w E100 5F"])[0], bank * 2)
                self.assertEqual(self.pages(image, ["w C100 41"])[0], (0x41 & SECOND if conflicts else 1) * 2)
                self.assertEqual(self.run_cmds(image, ["w 6000 12", "r 6000"]), ["--"])

    def test_unrom512_chr_ram(self):
        fill = [cmd for bank in range(4) for cmd in ("w C000 %02X" % (bank << 5), "pw 0005 %02X" % (bank + 1),
                                                     "pw 1C05 %02X" % (bank + 0x11))]
        reads = [cmd for bank in range(4) for cmd in ("w C000 %02X" % (bank << 5), "pr 0005", "pr 1C05")]
        wanted = [v for bank in range(4) for v in ("%02X" % (bank + 1), "%02X" % (bank + 0x11))]
        self.assertEqual(self.run_cmds(ines(self.prg, mapper=30), fill + reads), wanted)
        # A NES 2.0 header can give 8 KiB.
        small = nes2(self.prg, mapper=30, submapper=1, chr_ram_shift=7)
        self.assertEqual(self.run_cmds(small, fill + ["w C000 00", "pr 0005"]), ["04"])

    def nametables(self, image, commands, wanted):
        got = self.run_cmds(image, commands + [
            cmd for n in range(4)
            for cmd in ("pw %04X %02X" % (0x2000 + 0x400 * n, n + 1), "ci 000", "ci 400")])
        for n, page in enumerate(wanted):
            self.assertEqual([v == "%02X" % (n + 1) for v in got[2 * n:2 * n + 2]], [page == 0, page == 1])

    def test_unrom512_nametables(self):
        for flags6, latch, wanted in ((0, 0x80, H), (1, 0x80, V), (8, 0x00, LOW), (8, 0x80, HIGH)):
            with self.subTest(flags6=flags6, latch=latch):
                self.nametables(ines(self.prg, mapper=30, flags6=flags6), ["w FFF0 %02X" % latch], wanted)
        switched = nes2(self.prg, mapper=30, submapper=3, chr_ram_shift=9)
        self.nametables(switched, ["w C000 00"], H)
        self.nametables(switched, ["w C000 80"], V)

    def test_unrom512_four_nametables(self):
        """They are the last 8 KiB of CHR RAM, and $3000-$3EFF is RAM of its own."""
        image = ines(self.prg, mapper=30, flags6=9)
        places = [0x2005, 0x2405, 0x2805, 0x2C05, 0x3005, 0x3405, 0x3805, 0x3C05]
        got = self.run_cmds(image, ["pw %04X %02X" % (a, n + 1) for n, a in enumerate(places)]
                            + ["w C000 60"] + ["pr %04X" % (n * 0x400 + 5) for n in range(8)]
                            + ["pr %04X" % a for a in places] + ["ci 005", "ci 405"])
        marks = ["%02X" % (n + 1) for n in range(8)]
        self.assertEqual(got, marks + marks + ["00", "00"])

    def test_programming_a_byte(self):
        image = self.saving()
        start = unlock30("A0") + ["w C000 03", "w 8123 5A"]
        # Busy: DQ7 is the complement of the data's, and DQ6 is high first and then toggles.
        self.assertEqual(self.run_cmds(image, start + ["r 8123", "r 8123", "r C000", "r 8123"]),
                         ["C0", "80", "C0", "80"])
        done = start + ["clk 40"]
        self.assertEqual(self.run_cmds(image, done + ["r 8123", "r 8123", "r 8124", "w C000 02", "r 8123"]),
                         ["5A", "5A", "FF", "FF"])
        # Only an erase sets bits.
        again = done + unlock30("A0") + ["w C000 03", "w 8123 F0", "r 8123", "clk 40", "r 8123"]
        self.assertEqual(self.run_cmds(image, again), ["40", "50"])
        # Writes while it is busy are nothing to it, and one unlocking serves one byte.
        self.assertEqual(self.run_cmds(image, start + ["w 8124 00", "clk 40", "w 8124 00", "r 8123", "r 8124"]),
                         ["5A", "FF"])

    def test_how_long_it_is_busy(self):
        """The data sheet's typical times: 14 us, 18 ms and 70 ms, at 1.789773 MHz."""
        erase = unlock30("80") + unlock30("AA")[:4]
        for commands, cycles in ((unlock30("A0") + ["w 8123 FF"], 14e-6),
                                 (erase + ["w 8000 30"], 18e-3),
                                 (erase + ["w C000 01", "w 9555 10"], 70e-3)):
            cycles = round(cycles * 1789772.7)
            got = self.run_cmds(self.saving(), commands + ["clk %d" % (cycles - 2), "r C000", "clk 4", "r F123"])
            self.assertEqual(got[0], "40")
            self.assertEqual(got[1], "FF")

    def test_erasing(self):
        image = self.saving()
        erase = unlock30("80") + unlock30("AA")[:4]
        sector = erase + ["w C000 02", "w 9ABC 30", "r 8100", "r 8100", "clk 40000"]
        # The 4 KiB at $9000 of bank 2 go; $A100 there and the page before hold their numbers.
        got = self.run_cmds(image, sector + ["r 9200", "r 8100", "r A100", "r 8200", "w C000 01", "r 9FFC", "r BFFC"])
        self.assertEqual(got, ["40", "00", "FF", "04", "05", "4C", "00", "00"])
        got = self.run_cmds(image, erase + ["w C000 02", "w B000 30", "clk 40000", "r BFFC", "r A100", "r 9FFC"])
        self.assertEqual(got, ["FF", "05", "00"])
        chip = erase + ["w C000 01", "w 9555 10", "clk 200000"] + READS + ["r 8200", "r FFFC"]
        self.assertEqual(self.run_cmds(image, chip), ["FF"] * 6)

    def test_identity(self):
        for size, device in ((16, "B5"), (32, "B6"), (64, "B7")):
            image = ines(prg_rom(size), mapper=30, flags6=2)
            enter = unlock30("90") + ["w C000 00"]
            self.assertEqual(self.run_cmds(image, enter + ["r 8000", "r 8001"]), ["BF", device])
            for leave in (["w 8000 F0"], unlock30("F0") + ["w C000 00"]):
                self.assertEqual(self.run_cmds(image, enter + leave + ["r 8000", "r 8100", "r A100"]),
                                 ["FF", "00", "01"])

    def test_wrong_commands(self):
        image = self.saving()
        good = unlock30("A0")
        for at, wrong in ((1, "w 9555 AB"), (1, "w 9554 AA"), (3, "w AAAB 55"), (3, "w AAAA 54"), (5, "w 9555 A1"),
                          (5, "w 9556 A0")):
            with self.subTest(wrong=wrong):
                commands = good[:at] + [wrong] + good[at + 1:]
                self.assertEqual(self.run_cmds(image, commands + ["w 8123 00", "clk 40", "r 8123"]), ["FF"])
        # Without the battery bit, or with bus conflicts, the chip can't be written at all.
        for image in (ines(self.prg, mapper=30), nes2(self.prg, mapper=30, submapper=1, chr_ram_shift=9),
                      nes2(self.prg, mapper=30, submapper=2, battery=True, chr_ram_shift=9)):
            got = self.run_cmds(image, good + ["w C000 00", "w 8123 00", "w C000 00", "r 8123", "clk 40", "r 8123"])
            self.assertEqual(got, ["FF", "FF"])

    def test_gtrom_banks(self):
        image = ines(self.prg, mapper=111)
        for where in ("5000", "5FFF", "7000", "7FFF"):
            self.assertEqual(self.pages(image, ["w %s 05" % where]), [20, 21, 22, 23])
        for where in ("4FFF", "6000", "6FFF", "8000", "C000"):
            self.assertEqual(self.pages(image, ["w %s 05" % where]), [0, 1, 2, 3])
        # Bit 4 picks the pattern tables, bit 5 the nametables, $3000-$3EFF included.
        places = [0x0005, 0x1C05, 0x2005, 0x2C05, 0x3005, 0x3C05]
        fill = [cmd for bank in range(4) for cmd in ["w 5000 %02X" % (bank << 4)] + [
            "pw %04X %02X" % (a, 0x10 * (bank & 1 if a < 0x2000 else bank >> 1) + n + 1)
            for n, a in enumerate(places)]]
        for bank in range(4):
            got = self.run_cmds(image, fill + ["w 5000 %02X" % (bank << 4)] + ["pr %04X" % a for a in places])
            self.assertEqual(got, ["%02X" % (0x10 * (bank & 1 if a < 0x2000 else bank >> 1) + n + 1)
                                   for n, a in enumerate(places)])
        self.assertEqual(self.run_cmds(image, fill + ["ci 005", "ci 405"]), ["00", "00"])

    def test_gtrom_read_latches_the_open_bus(self):
        """cartcheck has the address's high byte left on the bus, as after an absolute load."""
        image = ines(self.prg, mapper=111)
        for where, bank in (("5000", 0), ("5FFF", 15), ("7ABC", 10), ("7123", 1)):
            got = self.run_cmds(image, ["w 5000 05", "r " + where] + READS)
            self.assertEqual((got[0], [int(v, 16) for v in got[1:]]), ("--", [4 * bank + n for n in range(4)]))
        for where in ("4FFF", "6000", "6FFF"):
            self.assertEqual(self.run_cmds(image, ["w 5000 05", "r " + where] + READS)[1:], ["14", "15", "16", "17"])

    def test_gtrom_read_in_a_console(self):
        """LDA $7ABC leaves $7A on the bus: bank 10, whose first page is 40."""
        code = b"\xA9\x05\x8D\x00\x50\xAD\x00\x81\x85\x00"  # $5000 = 5; $00 = [$8100]
        code += b"\xAD\xBC\x7A\x85\x01\xAD\x00\x81\x85\x02"  # $01 = [$7ABC]; $02 = [$8100]
        code += b"\x4C\x14\xE0"
        prg = bytearray(self.prg)
        for page in range(3, len(prg) // 8192, 4):
            prg[page * 8192:page * 8192 + len(code)] = code
            prg[page * 8192 + 0x1FFA:page * 8192 + 0x2000] = b"\x14\xE0\x00\xE0\x14\xE0"
        done = subprocess.run([RATNES, "pipe", self.rom(ines(bytes(prg), mapper=111))],
                              input=b"step_n 1 00 00\npeek 0000 3\nquit\n", capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(b"147a28", done.stdout.lower())

    def test_gtrom_dirty_bank_edges(self):
        """Read both ends of all four CPU banks in the last 32 KiB, up through flash byte $7FFFF."""
        # https://www.nesdev.org/wiki/GTROM
        prg = bytearray([0xFF]) * 0x80000
        code = bytearray([0x78, 0xA9, 15, 0x8D, 0x00, 0x50])  # SEI, bank 15
        offsets = [base + limit for base in range(0, 0x8000, 0x2000) for limit in (0, 0x1FFF)]
        for i, offset in enumerate(offsets):
            code += bytes([0xAD, offset & 255, 0x80 + (offset >> 8), 0x85, i])
        code += bytes([0x4C, len(code), 0xE1])
        for bank in (0, 15):
            start = bank * 0x8000 + 0x6100
            prg[start:start + len(code)] = code
        prg[0x7FFC:0x7FFE] = b"\x00\xE1"
        path = self.rom(ines(prg, mapper=111, flags6=2))
        save = os.path.join(self.dir.name, "edge.sav")
        for i, offset in enumerate(offsets):
            with self.subTest(offset=offset):
                chip = prg.copy()
                value = 0xFF ^ (1 << i)
                chip[0x78000 + offset] = value
                with open(save, "wb") as f:
                    f.write(chip)
                done = ratnes("run", path, "--frames", 1, "--save-ram", save, "--peek", f"{i:04X}")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn(f"peek {i:04X}={value:02X}".encode(), done.stdout)

    def test_gtrom_flash(self):
        image = ines(self.prg, mapper=111)
        write = ["w 5000 07"] + unlock111("A0") + ["w F123 5A", "r F123", "r F123", "clk 40", "r F123", "r B123"]
        self.assertEqual(self.run_cmds(image, write), ["C0", "80", "5A", "FF"])
        erase = ["w 5000 07"] + unlock111("80") + unlock111("AA")[:2] + ["w E000 30", "clk 40000"]
        self.assertEqual(self.pages(image, erase), [28, 29, 30, 0xFF])

    def test_mapper_218(self):
        """CIRAM A10 on PPU A11, A10, A12 or A13, and the pattern tables are the same 2 KiB."""
        for flags6, line in ((0, 11), (1, 10), (8, 12), (9, 13)):
            image = ines(prg_rom(4), mapper=218, flags6=flags6)
            self.assertEqual(self.pages(image, ["w 8000 05"]), [0, 1, 2, 3])
            for window in range(16):
                at = window * 0x400 + 5
                got = self.run_cmds(image, ["pw %04X 77" % at, "ci 005", "ci 405", "pr %04X" % at])
                upper = at >> line & 1
                self.assertEqual(got, (["00", "77"] if upper else ["77", "00"]) + ["77"], (flags6, window))

    def image595(self, **more):
        return nes2(self.prg, mapper=595, prg_ram_shift=7, **more)

    def test_595_banks(self):
        image = self.image595(chr_ram_shift=8)
        for bank in (5, 18, 31, 0):
            self.assertEqual(self.pages(image, shift595(bank)), [2 * bank, 2 * bank + 1, SECOND, LAST])
        # Every write shows, and none to the flash chip's half is one.
        got = []
        for bit in (1, 0, 1, 1, 0, 0):
            got.append("w FFFF %02X" % bit)
            got += ["r 8100", "w 8000 01", "w BFFF 01"]
        banks = [16, 8, 20, 26, 13, 6]
        self.assertEqual(self.run_cmds(image, got), ["%02X" % (2 * bank) for bank in banks])
        self.assertEqual(self.run_cmds(image, ["w 6123 42", "w 7FFF 43", "r 6123", "r 7FFF"]), ["42", "43"])

    def test_595_has_all_its_video_memory(self):
        """16 KiB, of which $3000-$3EFF is no mirror, whatever the header says of it."""
        places = [n * 0x400 + 5 for n in range(16)]
        for more in ({"chr_ram_shift": 8}, {"chr_ram_shift": 7, "four_screen": True}):
            got = self.run_cmds(self.image595(**more), ["pw %04X %02X" % (a, n + 1) for n, a in enumerate(places)]
                                + ["pr %04X" % a for a in places] + ["ci 005", "ci 405"])
            self.assertEqual(got, ["%02X" % (n + 1) for n in range(16)] + ["00", "00"])

    def test_595_flash(self):
        unlock = shift595(1) + ["w 9555 AA"] + shift595(0) + ["w AAAA 55"] + shift595(1)
        image = self.image595(chr_ram_shift=8)
        got = self.run_cmds(image, unlock + ["w 9555 A0"] + shift595(3) + ["w 8123 5A", "clk 40", "r 8123"])
        self.assertEqual(got, ["5A"])
        erase = unlock + ["w 9555 80"] + unlock + shift595(2) + ["w 9ABC 30", "clk 40000", "r 9200", "r 8100", "r A100"]
        self.assertEqual(self.run_cmds(image, erase), ["FF", "04", "05"])

    def test_a_program_saves_in_flash(self):
        """Code in the console's RAM writes a byte, polls the chip, and finds it on the next run."""
        def store(value, address):
            return bytes([0xA9, value, 0x8D, address & 0xFF, address >> 8])

        code = store(3, 0xC000) + b"\xAD\x23\x81\x85\x01"
        for bank, value, address in ((1, 0xAA, 0x9555), (0, 0x55, 0xAAAA), (1, 0xA0, 0x9555), (3, 0x42, 0x8123)):
            code += store(bank, 0xC000) + store(value, address)
        # LDA $8123, CMP $8123, BNE back; STA $00; JMP to itself.
        code += b"\xAD\x23\x81\xCD\x23\x81\xD0\xF8\x85\x00"
        code += b"\x4C" + (0x0200 + len(code)).to_bytes(2, "little")
        prg = bytearray(self.prg)
        # LDX #0; LDA $E300,X; STA $0200,X; INX; BNE back; JMP $0200.
        prg[-0x1E00:-0x1E00 + 14] = b"\xA2\x00\xBD\x00\xE3\x9D\x00\x02\xE8\xD0\xF7\x4C\x00\x02"
        prg[-0x1D00:-0x1D00 + len(code)] = code
        path = self.rom(ines(prg, mapper=30, flags6=2))
        save = os.path.join(self.dir.name, "chip.sav")
        for found in ("FF", "42"):
            done = ratnes("run", path, "--frames", 3, "--save-ram", save, "--peek", "0000,0001")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn(b"peek 0000=42", done.stdout)
            self.assertIn(b"peek 0001=" + found.encode(), done.stdout)
        with open(save, "rb") as f:
            chip = f.read()
        prg[3 * 0x4000 + 0x123] = 0x42
        self.assertEqual(chip, bytes(prg))

    def test_state_round_trip(self):
        for image in (self.saving(), ines(self.prg, mapper=111), ines(prg_rom(4), mapper=218, flags6=8),
                      self.image595(chr_ram_shift=8)):
            done = subprocess.run([STATECHECK, "roundtrip", self.rom(image), "200", "3"], capture_output=True,
                                  timeout=60)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
