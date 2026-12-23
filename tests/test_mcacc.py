"""Tests for Acclaim's MC-ACC, the MMC3 of mapper 4 submapper 3 (`crates/cart/src/board/mmc3.rt`).

How it counts was measured on a real cartridge, https://forums.nesdev.org/viewtopic.php?p=242427#p242427:
the first of each eight pulses of A12 clocks the counter, however short they are, and a write to
$C001 starts the eight again. https://forums.nesdev.org/viewtopic.php?p=116691#p116691 has the
interrupt at A12's fall.
"""
import os
import subprocess

from cart_helpers import BoardCase, nes2
from harness import STATECHECK, ratnes
from test_board_mmc5 import _Asm, _emit_clear_oam_and_sprite0, _emit_wait_vblanks
from test_host import make_rnm

LOAD = "w C000 %02X;w C001 00;w E000 00;w E001 00;"


def steps(count):
    """`count` pulses of A12 with one CPU cycle between them, and the interrupt line after each half."""
    return ";".join(["pa 1000;irq;pa 0000;irq;clk 1"] * count)


class McAccTests(BoardCase):
    def lines(self, submapper, cmds):
        image = nes2(bytes(0x8000), bytes(0x2000), mapper=4, submapper=submapper)
        return [int(v) for v in self.run_cmds(image, [cmds])]

    def first(self, submapper, latch, before="", count=80):
        """The half pulse, counted from 1, at which the interrupt comes."""
        got = self.lines(submapper, before + LOAD % latch + steps(count))
        return got.index(1) + 1 if 1 in got else None

    def test_every_eighth_fall(self):
        # The first fall loads the counter; each eighth after it counts one down.
        for latch in (0, 1, 2, 7):
            self.assertEqual(self.first(3, latch), 2 * (8 * latch + 1))

    def test_the_sharp_chip_ignores_short_pulses(self):
        self.assertIsNone(self.first(0, 1))

    def test_c001_starts_the_eight_again(self):
        """After any number of pulses, the first one behind a write to $C001 clocks the counter."""
        for pulses in range(10):
            self.assertEqual(self.first(3, 1, before=steps(pulses).replace("irq;", "") + ";" if pulses else ""), 18)
        # The latch at $C000 leaves them alone: three pulses, so the sixth from here is the ninth.
        got = self.lines(3, LOAD % 1 + steps(3) + ";w C000 05;" + steps(8))
        self.assertEqual(got[6:].index(1) + 1, 12)

    def test_time_does_not_count(self):
        got = self.lines(3, LOAD % 1 + ";".join(["pa 1000;clk 50;pa 1FFF;pa 0000;clk 50;pa 2FFF;pa 0FFF;irq"] * 10))
        self.assertEqual(got, [0] * 8 + [1] * 2)

    def interrupts(self, submapper, latch, nops=0):
        """How many interrupts come in a frame with a handler that starts the counter again,
        `nops` NOPs after counting: for each clock alignment (0 to 3) a row, and in it for each
        dot offset (0 to 2) the count."""
        a = _Asm(0xE000)
        a.sei()
        a.ldx_imm(0xFF)
        a.txs()
        a.lda_imm(0x40)
        a.sta_abs(0x4017)
        _emit_wait_vblanks(a, 2)
        _emit_clear_oam_and_sprite0(a, 0xF0, 0, 0, 0)
        for address, value in ((0x2006, 0), (0x2006, 0), (0xC000, latch), (0xC001, 0), (0xE000, 0), (0xE001, 0)):
            a.lda_imm(value)
            a.sta_abs(address)
        a.bit_abs(0x2002)
        a.label("top")
        a.bit_abs(0x2002)
        a.bpl("top")
        a.lda_imm(0x08)  # Sprites at $1000.
        a.sta_abs(0x2000)
        a.lda_imm(0x1E)
        a.sta_abs(0x2001)
        a.cli()
        a.label("bottom")
        a.bit_abs(0x2002)
        a.bpl("bottom")
        a.sei()
        a.lda_zp(0x10)
        a.sta_zp(0x11)
        a.label("idle")
        a.jmp("idle")
        a.label("irq")
        a.inc_zp(0x10)
        for _ in range(nops):
            a.nop()
        for address in (0xE000, 0xC001, 0xE001):
            a.sta_abs(address)
        a.rti()
        code = a.finish()
        prg = bytearray(b"\xEA" * 0x8000)
        prg[0x6000:0x6000 + len(code)] = code
        prg[-6:] = b"\x00\xE0\x00\xE0" + a.labels["irq"].to_bytes(2, "little")
        image = nes2(bytes(prg), bytes(0x2000), mapper=4, submapper=submapper)
        path = self.rom(image)
        return [[self.count(path, image, alignment, offset) for offset in range(3)] for alignment in range(4)]

    def count(self, path, image, alignment, offset):
        movie = os.path.join(self.dir.name, f"{alignment}.rnm")
        with open(movie, "wb") as f:
            f.write(make_rnm(image, ["f . ........ -"] * 8, alignment=alignment))
        done = ratnes("run", path, "--movie", movie, "--region", "ntsc", "--frames", 8, "--peek", "0011",
                      "--power-on-dot-offset", offset)
        self.assertEqual(done.returncode, 0, done.stderr)
        return int(done.stdout.split(b"peek 0011=")[1][:2], 16)

    def test_interrupts_in_a_frame(self):
        """What a real cartridge of Alien 3 counted with such a handler, 120 and 241:
        https://forums.nesdev.org/viewtopic.php?p=128148#p128148.

        With an interrupt on every line the count hangs on the clock phase, which the post
        doesn't give. The handler reaches $C001 about 60 dots after the pulse that called it,
        and the last of the line's eight pulses ends 56 dots after that one. A write before
        that end lets the last pulse clock the counter while the interrupt is off, and lines
        are lost. Two cycles later the write is behind the pulse in every phase."""
        self.assertEqual(self.interrupts(3, 1), [[120] * 3] * 4)
        self.assertEqual(self.interrupts(3, 0), [[241, 226, 241], [241, 226, 241], [241, 226, 241], [241, 226, 226]])
        self.assertEqual(self.interrupts(3, 0, nops=1), [[241] * 3] * 4)

    def test_host_choice(self):
        """An iNES 1.0 image can't name the chip; `--board-revision mc-acc` does."""
        from harness import ines
        path = self.rom(ines(bytes(0x8000), bytes(0x2000), mapper=4))
        self.assertEqual(ratnes("run", path, "--frames", 1, "--board-revision", "mc-acc").returncode, 0)

    def test_state_round_trip(self):
        path = self.rom(nes2(bytes(0x8000), bytes(0x2000), mapper=4, submapper=3))
        done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
