"""Tests for Bandai's boards and their serial EEPROMs (`crates/cart/src/board/fcg.rt`, `fcg_serial.rt`).

The register rows are read off the wiki pages listed in `fcg.rt`. The EEPROM tests talk to the
chip through the cartridge's registers as the figures of Xicor's data sheets do; `Wire` is the
master of those figures. They pin those texts, not a console.
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import nes2, run_cartcheck
from harness import RATNES, STATECHECK, ines
from test_board_paged import EIGHT, H, HIGH, LOW, V, chr_rom, prg_rom


def chars(base):
    return ";".join("w %04X %02X" % (base + n, v) for n, v in enumerate(EIGHT))


class Wire:
    """The clock and data lines of $800D, and what $6000 answers."""

    def __init__(self, external=False, late=False):
        self.external, self.late = external, late
        self.commands = []

    def lines(self, clock, data, listen=False):
        if self.external:
            # The Datach game cartridge's clock is bit 3 of $8000, and only its data is $800D's.
            self.commands.append("w 800D %02X" % (listen << 7 | data << 6))
            self.commands.append("w 8000 %02X" % (clock << 3))
        else:
            self.commands.append("w 800D %02X" % (listen << 7 | data << 6 | clock << 5))

    def start(self):
        self.lines(0, 1)
        self.lines(1, 1)
        self.lines(1, 0)
        self.lines(0, 0)

    def stop(self):
        self.lines(0, 0)
        self.lines(1, 0)
        self.lines(1, 1)

    def listen(self):
        """One clock with the line let go. `late`, it is let go when the clock is already high,
        as some games do: the chip still holds it low then, so that is no stop."""
        self.lines(0, 0, not self.late)
        self.lines(1, 0, not self.late)
        self.lines(1, 0, True)
        self.commands.append("r 6000")
        self.lines(0, 0, True)

    def send(self, byte):
        """Eight bits and the clock of the acknowledgement."""
        for n in range(8):
            bit = byte >> (7 - n) & 1
            self.lines(0, bit)
            self.lines(1, bit)
            self.lines(0, bit)
        self.listen()

    def receive(self, more):
        for _ in range(8):
            self.listen()
        self.lines(0, 0 if more else 1)
        self.lines(1, 0 if more else 1)
        self.lines(0, 0 if more else 1)

    def write(self, *values):
        self.start()
        for value in values:
            self.send(value)
        self.stop()

    def read(self, setup, count):
        """`setup` is the bytes sent after each start."""
        for values in setup:
            self.start()
            for value in values:
                self.send(value)
        for n in range(count):
            self.receive(n + 1 < count)
        self.stop()


class Latched(Wire):
    """The lines of mapper 636: the clock on D2 and the data on D0 of a byte written at $6000-$7FFF."""

    def lines(self, clock, data, listen=False):
        self.commands.append("w 6000 %02X" % (0x50 | clock << 2 | (data or listen)))


def answers(replies):
    """The replies as bits. The other seven lines keep the address's high byte, $60."""
    assert set(replies) <= {"60", "70"}, replies
    return [int(v == "70") for v in replies]


def bytes_of(bits):
    return [int("".join(map(str, bits[n:n + 8])), 2) for n in range(0, len(bits), 8)]


class FcgBoardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.prg, self.chr = prg_rom(32), chr_rom()

    def rom(self, image):
        path = os.path.join(self.dir.name, "fcg.nes")
        with open(path, "wb") as out:
            out.write(image)
        return path

    def image(self, mapper, submapper=0, **more):
        more.setdefault("chr_data", self.chr)
        return nes2(self.prg, mapper=mapper, submapper=submapper, **more)

    def run_cmds(self, image, commands):
        done = run_cartcheck(self.rom(image), "\n".join(commands) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").split()

    def test_prg_and_chr_pages(self):
        reads = ["r 8100", "r A100", "r C100", "r E100"] + ["pr %04X" % (n * 0x400 + 5) for n in range(8)]
        reset = [0, 1, 30, 31]
        for mapper, submapper, base, hits in (
            (16, 4, 0x6000, True), (16, 4, 0x8000, False), (16, 5, 0x8000, True), (16, 5, 0x6000, False),
            # Without a submapper either chip may be meant.
            (16, 0, 0x6000, True), (16, 0, 0x8000, True), (16, 0, 0x7FF0, True), (16, 0, 0xFFF0, True),
            (159, 0, 0x8000, True), (159, 0, 0x6000, False),
        ):
            with self.subTest(mapper=mapper, submapper=submapper, base=hex(base)):
                writes = (chars(base) + ";w %04X F5" % (base + 8)).split(";")
                got = [int(v, 16) for v in self.run_cmds(self.image(mapper, submapper), writes + reads)]
                self.assertEqual(got, [10, 11, 30, 31] + EIGHT if hits else reset + [0] * 8)

    def test_153_outer_bank(self):
        image = nes2(prg_rom(64), mapper=153, chr_ram_shift=7, prg_nvram_shift=7, battery=True)
        reads = ["r 8100", "r A100", "r C100", "r E100"]
        for writes, wanted in (("w 8008 03", [6, 7, 30, 31]),
                               ("w 8000 01;w 8001 01;w 8002 01;w 8003 01;w 8008 03", [38, 39, 62, 63])):
            self.assertEqual([int(v, 16) for v in self.run_cmds(image, writes.split(";") + reads)], wanted)

    def test_153_ram(self):
        image = nes2(prg_rom(64), mapper=153, chr_ram_shift=7, prg_nvram_shift=7, battery=True)
        got = self.run_cmds(image, ["r 6123", "w 800D 20", "w 6123 42", "r 6123", "w 800D 00", "w 6123 55",
                                    "r 6123", "w 800D 20", "r 6123"])
        self.assertEqual(got, ["--", "42", "--", "42"])

    def test_chr_ram_has_no_banks(self):
        for mapper in (153, 157):
            image = self.image(mapper, chr_data=b"", chr_ram_shift=7)
            got = self.run_cmds(image, ["pw 0005 11", "pw 1C05 22"] + chars(0x8000).split(";")
                                + ["pr 0005", "pr 1C05", "pr 0405"])
            self.assertEqual(got, ["11", "22", "00"], mapper)

    def test_mirroring(self):
        for base, submapper in ((0x6009, 4), (0x8009, 5)):
            for value, wanted in ((0, V), (1, H), (2, LOW), (3, HIGH), (0xFD, H)):
                got = self.run_cmds(self.image(16, submapper), ["w %04X %02X" % (base, value)] + [
                    cmd for n in range(4) for cmd in ("pw %04X %02X" % (0x2000 + 0x400 * n, n + 1), "ci 000", "ci 400")])
                for n, page in enumerate(wanted):
                    mark = "%02X" % (n + 1)
                    self.assertEqual([v == mark for v in got[2 * n:2 * n + 2]], [page == 0, page == 1])

    def irqs(self, submapper, steps):
        out = self.run_cmds(self.image(16, submapper), steps.split(";"))
        return "".join(v for v in out if len(v) == 1)

    def test_irq_counts_down(self):
        # The FCG chips: $600B and $600C are the counter.
        self.assertEqual(self.irqs(4, "w 600B 03;w 600C 00;w 600A 01;clk 3;irq;clk 1;irq;w 600A 00;irq"), "010")
        self.assertEqual(self.irqs(4, "w 600B 00;w 600C 01;w 600A 01;clk 256;irq;clk 1;irq"), "01")
        self.assertEqual(self.irqs(4, "w 600B 03;w 600A 00;clk 99;irq"), "0")
        # The LZ93D50: they are a latch, copied when $800A is written, whether it enables or not.
        self.assertEqual(self.irqs(5, "w 800B 03;w 800C 00;w 800A 01;clk 3;irq;clk 1;irq;w 800A 00;irq"), "010")
        self.assertEqual(self.irqs(5, "w 800B 09;w 800A 01;w 800B 01;clk 9;irq;clk 1;irq"), "01")
        self.assertEqual(self.irqs(4, "w 600B 09;w 600A 01;w 600B 01;clk 1;irq;clk 1;irq"), "01")
        # Enabled at zero, it requests at once.
        for submapper, control in ((4, "600A"), (5, "800A")):
            self.assertEqual(self.irqs(submapper, "w %s 01;clk 1;irq" % control), "1")

    def chip(self, mapper, wire, battery=True):
        more = {"chr_data": b"", "chr_ram_shift": 7} if mapper == 157 else {}
        return self.run_cmds(self.image(mapper, 5 if mapper == 16 else 0, battery=battery, **more), wire.commands)

    def test_24c02(self):
        # Data sheet figures 5, 6, 8 and 9.
        for mapper in (16, 157):
            wire = Wire()
            wire.write(0xA0, 0x35, 0xC9)
            wire.write(0xA0, 0x36, 0x5A)
            wire.read([[0xA0, 0x35], [0xA1]], 2)
            bits = answers(self.chip(mapper, wire))
            self.assertEqual(bits[:9], [0] * 9)
            self.assertEqual(bytes_of(bits[9:]), [0xC9, 0x5A])

    def test_the_board_lets_go_during_an_acknowledgement(self):
        for mapper, writes, reads in ((16, [0xA0, 0x35, 0x00], [[0xA0, 0x35], [0xA1]]),
                                      (159, [0x35 << 1, 0x00], [[0x35 << 1 | 1]])):
            wire = Wire(late=True)
            wire.write(*writes)
            wire.read(reads, 1)
            bits = answers(self.chip(mapper, wire))
            self.assertEqual(bits, [0] * len(bits))
            self.assertGreater(len(bits), 8)

    def test_24c02_answers_to_its_own_address(self):
        for first, wanted in ((0xA0, 0), (0xA2, 1), (0xB0, 1), (0x20, 1)):
            wire = Wire()
            wire.write(first, 0x00)
            self.assertEqual(answers(self.chip(16, wire)), [wanted, wanted])

    def test_24c02_page_is_four_bytes(self):
        wire = Wire()
        wire.write(0xA0, 0x12, 1, 2, 3, 4, 5)
        wire.read([[0xA0, 0x10], [0xA1]], 5)
        self.assertEqual(bytes_of(answers(self.chip(16, wire))[10:]), [3, 4, 5, 2, 0])

    def test_24c02_address_counts_through_the_chip(self):
        wire = Wire()
        wire.write(0xA0, 0xFF, 0x81)
        wire.write(0xA0, 0x00, 0x7E)
        wire.read([[0xA0, 0xFF], [0xA1]], 2)
        # A read without an address goes on from the last one.
        wire.write(0xA0, 0x01, 0x33)
        wire.read([[0xA0, 0x00], [0xA1]], 1)
        wire.read([[0xA1]], 1)
        bits = answers(self.chip(16, wire))
        self.assertEqual(bytes_of(bits[9:25]), [0x81, 0x7E])
        self.assertEqual(bytes_of(bits[31:39]), [0x7E])
        self.assertEqual(bytes_of(bits[40:48]), [0x33])

    def test_24c01(self):
        # The first byte is seven bits of address and the read bit; there is no device address.
        wire = Wire()
        wire.write(0x35 << 1, 0xC9)
        wire.write(0x7F << 1, 0x5A)
        wire.write(0x00, 0xA7)
        wire.read([[0x35 << 1 | 1]], 1)
        wire.read([[0x7F << 1 | 1]], 2)
        bits = answers(self.chip(159, wire))
        self.assertEqual(bits[:7], [0] * 7)
        self.assertEqual(bytes_of(bits[7:15]), [0xC9])
        self.assertEqual(bytes_of(bits[16:]), [0x5A, 0xA7])

    def test_24c01_page_is_four_bytes(self):
        wire = Wire()
        wire.write(0x12 << 1, 1, 2, 3, 4, 5)
        wire.read([[0x10 << 1 | 1]], 5)
        self.assertEqual(bytes_of(answers(self.chip(159, wire))[7:]), [3, 4, 5, 2, 0])

    def test_datach_has_two_chips(self):
        # Barcode line at rest: bit 3 of $6000 reads 0, and the rest keeps $60.
        outer, inner = Wire(external=True), Wire()
        outer.write(0x35 << 1, 0xC9)
        inner.write(0xA0, 0x35, 0x5A)
        check = Wire(external=True)
        check.read([[0x35 << 1 | 1]], 1)
        again = Wire()
        again.read([[0xA0, 0x35], [0xA1]], 1)
        both = Wire()
        both.commands = outer.commands + inner.commands + check.commands + again.commands
        bits = answers(self.chip(157, both))
        self.assertEqual(bits[:5], [0] * 5)
        self.assertEqual(bytes_of(bits[6:14]), [0xC9])
        self.assertEqual(bytes_of(bits[17:25]), [0x5A])
        # A game cartridge without a chip of its own lets the line stay high.
        self.assertEqual(answers(self.chip(157, outer, battery=False)), [1, 1])

    def latched(self, commands, mirroring=0):
        """Mapper 636, which is experimental: https://github.com/libretro/libretro-fceumm/blob/fb919fb/src/boards/636.c"""
        return self.run_cmds(nes2(prg_rom(128), mapper=636, chr_ram_shift=7, mirroring=mirroring), commands)

    def test_636_banks(self):
        """32 KiB by D1 to D4 and D7, which FCEUmm's core showed too, in 20 images of random writes."""
        reads = ["r 8100", "r A100", "r C100", "r E100"]
        for data, bank in ((0x00, 0), (0x02, 1), (0x1E, 15), (0x80, 16), (0x9E, 31), (0x61, 0), (0xFF, 31)):
            for addr in (0x8000, 0xFFFF):
                got = [int(v, 16) for v in self.latched(["w %04X %02X" % (addr, data)] + reads)]
                self.assertEqual(got, [bank * 4 + n for n in range(4)])
        self.assertEqual([int(v, 16) for v in self.latched(["w 6000 1E", "w 5000 1E"] + reads)], [0, 1, 2, 3])

    def test_636_eeprom(self):
        wire = Latched()
        wire.write(0xA0, 0x35, 0xC9)
        wire.write(0xA0, 0x36, 0x5A)
        wire.read([[0xA0, 0x35], [0xA1]], 2)
        # A write to the latch moves neither line.
        moved = [c for command in wire.commands for c in (command, "w 8000 05")]
        for commands in (wire.commands, moved, [c.replace("6000", "7FFF") for c in wire.commands]):
            replies = self.latched(commands)
            self.assertLessEqual(set(replies), {"00", "01"})
            self.assertEqual(replies[:9], ["00"] * 9)
            self.assertEqual(bytes_of([int(v) for v in replies[9:]]), [0xC9, 0x5A])

    def test_636_nametables_are_wired(self):
        """By the header, whatever the byte that chooses them on Bandai's boards."""
        for mirroring, wanted in ((0, ["02", "02"]), (1, ["03", "02"])):
            got = self.latched(["w 8009 02", "pw 2000 01", "pw 2400 02", "pw 2800 03", "pr 2000", "pr 2400"], mirroring)
            self.assertEqual(got, wanted)

    def test_no_eeprom(self):
        self.assertEqual(self.run_cmds(self.image(16, 5), ["r 6000", "r 7FFF"]), ["--", "--"])
        self.assertEqual(self.run_cmds(self.image(16, 4, battery=True), ["r 6000"]), ["--"])
        self.assertEqual(self.run_cmds(ines(self.prg, chr_data=self.chr, mapper=16, flags6=2), ["r 6000", "r 7FFF"]),
                         ["70", "7F"])

    def test_save_files(self):
        for mapper, battery, size in ((16, True, 256), (157, True, 384), (157, False, 256), (159, True, 128),
                                      (636, False, 256)):
            with self.subTest(mapper=mapper, battery=battery):
                contents = bytes((n * 7 + 3) & 0xFF for n in range(size))
                path, save = self.rom(self.image(mapper, battery=battery)), os.path.join(self.dir.name, "chip.sav")
                with open(save, "wb") as out:
                    out.write(contents)
                done = subprocess.run([RATNES, "run", path, "--frames", "2", "--save-ram", save],
                                      capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                with open(save, "rb") as kept:
                    self.assertEqual(kept.read(), contents)

    def test_state_round_trip(self):
        for mapper, submapper, battery in ((16, 0, 0), (16, 0, 1), (16, 4, 0), (16, 5, 0), (16, 5, 1), (153, 0, 1),
                                           (157, 0, 0), (157, 0, 1), (159, 0, 1), (636, 0, 0)):
            with self.subTest(mapper=mapper, submapper=submapper, battery=battery):
                path = self.rom(self.image(mapper, submapper, battery=bool(battery)))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
