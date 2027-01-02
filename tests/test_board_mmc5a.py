"""MMC5A countdown, IRQ sources, CPU reads and GPIO.

https://www.nesdev.org/wiki/MMC5#MMC5A
https://github.com/benboldtumd/mmc5-decap (sheets 8, 26, 27)
"""
from pathlib import Path
import subprocess
import tempfile
import unittest

from cart_helpers import run_cartcheck
from harness import STATECHECK, ratnes
from test_board_mmc5 import _Asm, _build_mmc5_rom, _parse_peeks


def write(a, addr, value):
    a.lda_imm(value)
    a.sta_abs(addr)


def sample(a, addr, at):
    a.lda_abs(addr)
    a.sta_zp(at)


class Mmc5A(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "exrom.nes"
        self.program(_Asm())

    def program(self, asm, irq=None):
        asm.label("done")
        asm.jmp("done")
        self.path.write_bytes(_build_mmc5_rom(asm, bytes(8192), irq_label=irq))

    def cart(self, cmds):
        p = run_cartcheck(self.path, "\n".join(cmds) + "\n")
        self.assertEqual(p.returncode, 0, p.stderr)
        return p.stdout.decode().splitlines()

    def cpu(self, count, *args, revision="mmc5a", cycles=2000):
        flags = ("--board-revision", revision) if revision else ()
        result = ratnes("run", self.path, *flags, "--cycles", cycles, "--peek",
                        ",".join(f"{i:04X}" for i in range(count)), *args)
        self.assertEqual(result.returncode, 0, result.stderr)
        values = _parse_peeks(result.stdout)
        return [values[f"{i:04X}"] for i in range(count)]

    def test_only_revision_a_drives_status(self):
        a = _Asm()
        for i, addr in enumerate([0x5207, 0x5208, 0x5209, 0x520A, 0x5800, 0x5BFF]):
            sample(a, addr, i)
        self.program(a)
        self.assertEqual(self.cpu(6, revision=None), [0x52] * 4 + [0x58, 0x5B])
        for name, inputs in (("mmc5a", 0), ("mmc5a-40", 64), ("mmc5a-80", 128), ("mmc5a-c0", 192)):
            with self.subTest(name=name):
                self.assertEqual(self.cpu(6, revision=name), [0x52, inputs, 0, 0x52, 0x58, 0x5B])

    def test_all_gpio_modes_and_both_strobes(self):
        for inputs in range(0, 256, 64):
            cmds = [f"mmc5a {inputs:02X}"]
            expect = []
            for direction in range(0, 256, 64):
                for output in range(0, 256, 64):
                    # Output latches keep a value written in input mode.
                    cmds += ["w 5207 C0", f"w 5208 {output | 63:02X}"]
                    for strobes in range(4):
                        cmds += [f"w 5207 {direction | 60 | strobes:02X}", "r 5208"]
                        driven = strobes << 6
                        idle = inputs & direction | output & ~direction | driven
                        expect.append(f"{idle:02X}")
                        for addr in (0x57FF, 0x5800, 0x5BFF, 0x5C00):
                            for access, pin in (("r", 64), ("w", 128)):
                                for m2 in (0, 1):
                                    cmds.append(f"pins {addr:X} {access} {m2}")
                                    low = pin & driven if m2 and 0x5800 <= addr < 0x5C00 else 0
                                    expect.append(f"{idle & ~low:02X}")
            with self.subTest(inputs=inputs):
                self.assertEqual(self.cart(cmds), expect)

    def test_timer_starts_on_low_byte_and_stops_at_zero(self):
        self.assertEqual(self.cart([
            "mmc5a 00", "w 520A 01", "clk 66000", "irq", "r 5209",
            "w 5209 00", "clk 255", "irq", "r 5209", "clk 1", "irq",
            "clk 65536", "irq", "r 5209", "irq", "r 5209",
            "w 5209 00", "clk 65536", "irq", "r 5209",
        ]), ["0", "00", "0", "00", "1", "1", "80", "0", "00", "0", "00"])

    def test_writing_either_half_preserves_the_other_live_half(self):
        self.assertEqual(self.cart([
            "mmc5a 00", "w 520A 02", "w 5209 01", "clk 2",  # $01FF
            "w 5209 03", "clk 258", "irq", "clk 1", "irq", "r 5209",
            "w 5209 0A", "clk 3", "w 520A 02", "clk 518", "irq", "clk 1", "irq",
            "w 520A 00", "w 5209 04", "irq", "r 5209", "irq", "clk 4", "irq",
        ]), ["0", "1", "80", "0", "1", "1", "80", "0", "1"])

    def test_maximum_count_and_reset(self):
        self.assertEqual(self.cart([
            "mmc5a 40", "w 5207 00", "w 5208 80", "r 5208", "w 520A FF", "w 5209 FF",
            "clk 65534", "irq", "clk 1", "irq", "rst 1", "irq", "r 5209", "r 5208",
            "w 5207 00", "r 5208", "w 5209 07", "clk 3", "rst 0", "clk 4", "irq",
        ]), ["80", "0", "1", "0", "00", "40", "00", "0"])

    def test_scanline_and_timer_have_independent_latches(self):
        line = ["pr 2000"] * 3 + ["pr 2001"]
        prelude = ["mmc5a 00", "w 5203 01", "w 5204 80", "w 5209 01", "clk 1"] + line * 2
        for addr, first, second in (("5204", "C0", "80"), ("5209", "80", "C0")):
            other = "5204" if addr == "5209" else "5209"
            self.assertEqual(self.cart(prelude + ["irq", "r " + addr, "irq", "r " + other, "irq"]),
                             ["00"] * 8 + ["1", first, "1", second, "0"])

    def test_pcm_read_ack_and_timer_do_not_cancel_each_other(self):
        # Bank 0 holds all zeroes. A read of $8000 feeds a zero to the PCM.
        self.assertEqual(self.cart([
            "mmc5a 00", "w 5114 80", "w 5010 81", "r 8000", "w 5209 01", "clk 1",
            "irq", "r 5209", "irq", "r 5010", "irq",
            "r 8000", "w 5209 01", "clk 1", "r 5010", "irq", "r 5209", "irq",
        ]), ["00", "1", "80", "1", "81", "0", "00", "81", "1", "80", "0"])

    def test_rising_m2_at_exact_status_read(self):
        a = _Asm()
        a.sei()
        expected = []
        for n in (0, 1, 3, 4, 5, 10, 11, 12, 17):
            write(a, 0x5209, n)
            for cycle in (4, 11, 18):
                sample(a, 0x5209, len(expected))
                expected.append(128 if cycle - 7 < n <= cycle and n else 0)
        self.program(a)
        for region in ("ntsc", "pal", "dendy"):
            for first in (0, 1):
                with self.subTest(region=region, first=first):
                    self.assertEqual(self.cpu(len(expected), "--region", region,
                                              "--power-on-get-first", first), expected)

    def test_real_cpu_irq_vector_and_read_clear(self):
        a = _Asm()
        a.sei()
        a.ldx_imm(255)
        a.txs()
        write(a, 0x4017, 0x40)
        write(a, 0, 0)
        write(a, 0x5209, 12)
        a.cli()
        a.label("wait")
        a.jmp("wait")
        a.label("handler")
        a.inc_zp(0)
        sample(a, 0x5209, 1)
        sample(a, 0x5209, 2)
        a.rti()
        self.program(a, "handler")
        self.assertEqual(self.cpu(3), [1, 128, 0])

    def test_save_load_restore_and_keys_during_countdown(self):
        a = _Asm()
        a.sei()
        write(a, 0x5208, 0xFF)
        write(a, 0x5207, 0x80)
        write(a, 0x520A, 1)
        write(a, 0x5209, 0)
        self.program(a)
        state = self.path.with_suffix(".state")
        self.cpu(1, "--save-state", state, revision="mmc5a-80", cycles=64)
        result = subprocess.run([STATECHECK, "roundtrip", self.path, "17", "25", state],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("ok points=25", result.stdout)

    def test_exram_chr_and_nametable_paths_still_work(self):
        self.assertEqual(self.cart([
            "mmc5a 00", "w 5105 E4", "w 5104 00", "pw 2005 11", "pw 2405 22",
            "pw 2810 33", "w 5106 77", "w 5107 02", "pr 2005", "pr 2405", "pr 2810",
            "pr 2C00", "pr 2FC0", "pr 0000", "w 5104 02", "w 5C01 42", "r 5C01",
            "w 5801 99", "r 5801", "r 5C01", "w 5205 12", "w 5206 34", "r 5205", "r 5206",
        ]), ["11", "22", "33", "77", "AA", "00", "42", "--", "42", "A8", "03"])
