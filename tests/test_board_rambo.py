"""Tests for Tengen's RAMBO-1 (`crates/cart/src/board/paged_rambo.rt`, mappers 64 and 158).

`HardwareRoms` runs six test ROMs that their author has run on a console with the chip: what
they check is pinned to hardware. The other tests give the rules measured in the same study
(https://github.com/teaguecl/nes_tengen_rambo1_research, `docs/emulator_guide.md`, whose
finding numbers are F-nnn) one at a time, without files from outside the repository. Mapper
158's wiring comes from the wiki alone: https://www.nesdev.org/wiki/INES_Mapper_158.
"""
import os
import re
import subprocess
import tempfile
import unittest

from cart_helpers import nes2, run_cartcheck
from harness import STATECHECK, need, ratnes
from test_board_paged import H, V, chr_rom, prg_rom

ROMS = ("g1_power_on", "g2_banking", "g3_bus", "g4_cpu_irq", "g5_a12_irq", "g6_raster")
COUNTS = (6, 14, 7, 15, 12, 11)

# Registers 0 to 5, 8 and 9 (CHR) and 6, 7 and 15 (PRG), all different and all odd.
BANKS = {0: 0x11, 1: 0x23, 2: 0x35, 3: 0x47, 4: 0x59, 5: 0x6B, 8: 0x7D, 9: 0x8F, 6: 3, 7: 5, 15: 7}
LOW = "pa 0000;"
PULSE = "pa 1000;clk 1;pa 0000;clk 20;"


class HardwareRoms(unittest.TestCase):
    def test_the_six_roms_pass(self):
        """$0300 holds 0 once every test has passed, and the report follows the signature."""
        for name, count in zip(ROMS, COUNTS):
            with self.subTest(rom=name):
                path = need(self, "rambo1", "rom", "build", name + ".nes")
                where = ",".join("%04X" % a for a in range(0x0300, 0x0700))
                done = ratnes("run", path, "--frames", 450, "--peek", where, timeout=120)
                self.assertEqual(done.returncode, 0, done.stderr)
                memory = bytes(int(v, 16) for v in re.findall(r"^peek 0[3-6][0-9A-F]{2}=([0-9A-F]{2})$",
                                                              done.stdout.decode("ascii"), re.M))
                self.assertEqual(len(memory), 0x400, done.stdout[-200:])
                report = memory[4:].split(b"\0")[0].decode("ascii", "replace")
                self.assertEqual(memory[:4], b"\x00\xDE\xB0\x61", report)
                self.assertEqual(len(re.findall(r" PASS$", report, re.M)), count, report)


class RamboTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.images = {}

    def rom(self, mapper, mirroring=0):
        path = os.path.join(self.dir.name, "%d-%d.nes" % (mapper, mirroring))
        if path not in self.images:
            self.images[path] = nes2(prg_rom(32), mapper=mapper, chr_data=chr_rom(), mirroring=mirroring)
            with open(path, "wb") as out:
                out.write(self.images[path])
        return path

    def run_cmds(self, commands, mapper=64, mirroring=0):
        done = run_cartcheck(self.rom(mapper, mirroring), "\n".join(c for c in commands.split(";") if c) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").split()

    def banks(self, before, mapper=64):
        """What the four PRG windows and the eight CHR windows show."""
        reads = ["r 8100", "r A100", "r C100", "r E100"] + ["pr %04X" % (n * 0x400 + 5) for n in range(8)]
        got = [int(v, 16) for v in self.run_cmds(before + ";" + ";".join(reads), mapper)]
        return got[:4], got[4:]

    def load(self, control):
        return ";".join("w 8000 %02X;w 8001 %02X" % pair for pair in BANKS.items()) + ";w 8000 %02X" % control

    def test_banking(self):
        pairs, singles = [0x10, 0x11, 0x22, 0x23], [0x11, 0x7D, 0x23, 0x8F]
        upper = [0x35, 0x47, 0x59, 0x6B]
        self.assertEqual(self.banks(self.load(0x00)), ([3, 5, 7, 31], pairs + upper))
        self.assertEqual(self.banks(self.load(0x20)), ([3, 5, 7, 31], singles + upper))
        self.assertEqual(self.banks(self.load(0x80)), ([3, 5, 7, 31], upper + pairs))
        self.assertEqual(self.banks(self.load(0xE0)), ([7, 5, 3, 31], upper + singles))
        # Bit 4 of the control byte does nothing (F-040).
        self.assertEqual(self.banks(self.load(0x70)), self.banks(self.load(0x60)))

    def test_register_decode(self):
        before = self.load(0x00)
        # Indices 10 to 14 store nothing (F-039), and PRG banks have five bits (F-010).
        unused = "".join(";w 8000 %02X;w 8001 1C" % n for n in range(10, 15))
        self.assertEqual(self.banks(before + unused), self.banks(before))
        self.assertEqual(self.banks(before + ";w 8000 06;w 8001 E9")[0], [9, 5, 7, 31])
        # Only A0, A13 and A14 take part (F-063).
        self.assertEqual(self.banks(before + ";w 9FFE 06;w 9FFF 09")[0], [9, 5, 7, 31])
        # Nothing at $A001 (F-042), and no RAM.
        self.assertEqual(self.banks(before + ";w A001 FF"), self.banks(before))
        self.assertEqual(self.run_cmds("w A001 80;w 6000 41;r 6000"), ["--"])

    def test_smaller_prg(self):
        # 128 KiB: the chip still puts out bank $1F, whose top bit reaches nothing.
        image = nes2(prg_rom(16), mapper=64, chr_data=chr_rom())
        path = os.path.join(self.dir.name, "small.nes")
        with open(path, "wb") as out:
            out.write(image)
        self.assertEqual(run_cartcheck(path, "r E100\nr 8100\n").stdout.split(), [b"0F", b"0F"])

    def test_power_on(self):
        # F-001 to F-004: every PRG bank $1F, CHR bank 0 in 1 KiB windows, the line low.
        self.assertEqual(self.banks(""), ([31] * 4, [0] * 8))
        self.assertEqual(self.run_cmds("irq;w E001 00;irq;w E000 00;irq"), ["1", "1", "0"])
        # F-096: the index is 15 and P is set, so the first $8001 moves the bank at $8000.
        self.assertEqual(self.banks("w 8001 05"), ([5, 31, 31, 31], [0] * 8))
        # F-088: the counter runs from the first cycle, and expires at the 1,018th.
        self.assertEqual(self.run_cmds("w E000 00;w E001 00;clk 1017;irq;clk 1;irq"), ["0", "1"])

    def nametables(self, before, mapper=64, mirroring=0):
        """The page of the console's RAM that each nametable shows, as writes through it find."""
        got = self.run_cmds(before + ";" + ";".join(
            "pw %04X %02X;ci 000;ci 400" % (0x2000 + 0x400 * n, n + 1) for n in range(4)), mapper, mirroring)
        return tuple(int(got[2 * n + 1] == "%02X" % (n + 1)) for n in range(4))

    def test_nametables(self):
        for header in (0, 1):  # the header does not decide
            self.assertEqual(self.nametables("clk 1", mirroring=header), V)
            self.assertEqual(self.nametables("w A000 01", mirroring=header), H)
            self.assertEqual(self.nametables("w A000 01;w BFFE FE", mirroring=header), V)

    def test_158(self):
        # Bit 7 of the bank in each window picks the page, and CHR ROM sees the other seven.
        chars = "w 8000 %02X;w 8001 80;w 8000 %02X;w 8001 00;w 8000 %02X;w 8001 81;w 8000 %02X;w 8001 01;w 8000 %02X;w A000 01"
        inverted = chars % (2, 3, 4, 5, 0x80)
        self.assertEqual(self.nametables(inverted, 158), (1, 0, 1, 0))
        self.assertEqual(self.banks(inverted, 158)[1], [0, 0, 1, 1, 0, 1, 0, 1])
        single = chars % (0, 8, 1, 9, 0x20)
        self.assertEqual(self.nametables(single, 158), (1, 0, 1, 0))
        double = "w 8000 00;w 8001 05;w 8000 01;w 8001 85;w 8000 00"
        self.assertEqual(self.nametables(double, 158), (0, 0, 1, 1))
        # The copy at $3000 has A12 high, so the other four windows' banks decide there.
        got = self.run_cmds(inverted + ";pw 2000 01;pw 3000 02;ci 000;ci 400", 158)
        self.assertEqual(got, ["02", "01"])

    def irqs(self, commands):
        return "".join(self.run_cmds("w E000 00;" + commands))

    def first(self, commands, limit, step="clk 1;"):
        """How many times `step` is run before the line goes low."""
        got = self.irqs(commands + (step + "irq;") * limit)
        return got.index("1") + 1 if "1" in got else None

    def test_cpu_cycles(self):
        # The first interrupt 4(L + 1) + 2 cycles after the write's own cycle (F-018, F-028).
        for latch in (0, 1, 2, 9, 63):
            start = LOW + "clk 20;w C000 %02X;w C001 01;w E001 00;clk 1;" % latch
            self.assertEqual(self.first(start, 300), 4 * (latch + 1) + 2)
            # Then every 4(L + 1) cycles, except that a latch of 0 gives only one (F-093).
            again = start + "clk %d;w E000 00;w E001 00;" % (4 * (latch + 1) + 2)
            self.assertEqual(self.first(again, 300), None if latch == 0 else 4 * (latch + 1))

    def test_cpu_cycles_latch(self):
        start = LOW + "clk 20;w C000 02;w C001 01;w E001 00;clk 1;"
        # The latch counts as it is 5 cycles after $C001 (F-028).
        self.assertEqual(self.irqs(start + "clk 4;w C000 05;clk 21;irq;clk 1;irq"), "01")
        self.assertEqual(self.irqs(start + "clk 5;w C000 05;clk 8;irq;clk 1;irq"), "01")
        # And for the next interval, as it is 3 cycles after the expiry (F-091).
        after = start + "clk 14;w E000 00;w E001 00;"
        self.assertEqual(self.irqs(after + "clk 2;w C000 05;clk 21;irq;clk 1;irq"), "01")
        self.assertEqual(self.irqs(after + "clk 3;w C000 05;clk 8;irq;clk 1;irq"), "01")
        # An expiry while disabled is lost (F-031); in the same cycle the write comes first (F-071).
        self.assertEqual(self.irqs(start + "w E000 00;clk 14;w E001 00;irq;clk 11;irq;clk 1;irq"), "001")
        self.assertEqual(self.irqs(start + "clk 13;w E000 00;clk 1;irq"), "0")
        self.assertEqual(self.irqs(start + "w E000 00;clk 13;w E001 00;clk 1;irq"), "1")
        # $C001 starts again and drops no request; bits 1 to 7 of what it is given are ignored.
        self.assertEqual(self.irqs(start + "clk 13;w C001 FF;clk 14;irq;clk 1;irq"), "01")
        self.assertEqual(self.irqs(start + "clk 14;w C001 01;irq"), "1")

    def test_early_start(self):
        # From A12 mode with the filter not full, the first interval is 4 cycles shorter (F-087).
        start = "pa 1000;w C001 00;clk 1;pa 0000;clk %d;w C000 02;w C001 01;w E001 00;clk 1;"
        self.assertEqual(self.first(start % 15, 40), 4 * 3 - 2)
        self.assertEqual(self.first(start % 16, 40), 4 * 3 + 2)
        self.assertEqual(self.first(start % 3 + "w C001 01;clk 1;", 40), 4 * 3 + 2)

    def test_a12(self):
        for latch in (0, 1, 2, 7):
            load = LOW + "%s;w C000 %02X;w C001 00;w E001 00;" % ("clk %d", latch)
            # With the filter full the first pulse is not counted: pulse L + 2 (F-052, F-055).
            full = load % 20 + "clk 20;"
            self.assertEqual(self.first(full, 20, PULSE), latch + 2)
            # Not full, pulse L + 1.
            fresh = "pa 1000;clk 1;" + load % 15 + "clk 1;"
            self.assertEqual(self.first(fresh, 20, PULSE), latch + 1)
            # Then every L + 1 pulses, and never again with a latch of 0 (F-075).
            again = full + PULSE * (latch + 2) + "w E000 00;w E001 00;"
            self.assertEqual(self.first(again, 20, PULSE), None if latch == 0 else latch + 1)

    def test_a12_filter(self):
        # Sixteen falls of M2 with A12 low, and not fifteen, before a rise that counts (F-022).
        start = "pa 1000;clk 1;" + LOW + "clk 1;w C000 01;w C001 00;w E001 00;clk 20;" + PULSE
        self.assertEqual(self.irqs(start + "pa 1000;clk 1;pa 0000;clk 15;pa 1000;clk 9;irq")[-1], "1")
        near = "pa 1000;clk 1;" + LOW + "clk 1;w C000 01;w C001 00;w E001 00;clk 20;pa 1000;clk 1;pa 0000;"
        self.assertEqual(self.irqs(near + "clk 15;pa 1000;clk 9;irq"), "0")
        self.assertEqual(self.irqs(near + "clk 16;pa 1000;clk 9;irq"), "1")
        # The level counts only at the end of a cycle (F-081).
        self.assertEqual(self.irqs(near + "clk 16;pa 1000;pa 0000;clk 9;irq"), "0")

    def test_a12_line(self):
        # The line follows one cycle after the clock, if enabled by then (F-050, F-074).
        start = LOW + "clk 20;w C000 00;w C001 00;%s;clk 20;" + PULSE + "pa 1000;clk 1;"
        self.assertEqual(self.irqs(start % "w E001 00" + "irq;clk 1;irq"), "01")
        self.assertEqual(self.irqs(start % "w E001 00" + "w E000 00;clk 1;irq"), "0")
        self.assertEqual(self.irqs(start % "clk 1" + "w E001 00;clk 1;irq"), "1")
        self.assertEqual(self.irqs(start % "clk 1" + "clk 1;w E001 00;clk 9;irq"), "0")

    def test_changing_mode(self):
        # $C001 cancels what the other mode had under way (F-057).
        pending = LOW + "clk 20;w C000 02;w C001 01;w E001 00;clk 14;"
        self.assertEqual(self.irqs(pending + "irq;w C001 00;clk 200;irq"), "00")
        self.assertEqual(self.irqs(pending + "irq;clk 1;irq"), "01")

    def test_state_round_trip(self):
        for mapper in (64, 158):
            with self.subTest(mapper=mapper):
                done = subprocess.run([STATECHECK, "roundtrip", self.rom(mapper), "200", "3"],
                                      capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
