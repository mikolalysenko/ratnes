"""Tests for `ratnes opening`: the first cycles, in which no button can be seen."""
import re
import tempfile
import unittest
from pathlib import Path

import harness
from test_host import make_rnm

PADS = "a button could be seen in the next cycle"
GOAL = "the goal holds with every button released"
LIMIT = "the cycles asked for are over"
CLOCK = "the next cycle is outside the checked part of the CPU"
# The CPU's reset sequence: https://www.nesdev.org/wiki/CPU_power_up_state
RESET = 7


class OpeningTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.rom = Path(tmp.name) / "a.nes"

    def image(self, code):
        prg = bytearray(b"\xea" * 16384)
        body = bytes.fromhex(code)
        prg[:len(body)] = body
        prg[-6:] = bytes.fromhex("0080 0080 0080")
        self.rom.write_bytes(harness.ines(prg, mapper=0))

    def opening(self, code, *more, goal="eq:0010:FF"):
        self.image(code)
        run = harness.ratnes("opening", str(self.rom), "--goal", goal, *more)
        self.assertEqual(run.returncode, 0, run.stderr + run.stdout)
        found = re.match(r"opening cycles (\d+) frames (\d+): (.*)\n", run.stdout.decode())
        return int(found[1]), int(found[2]), found[3]

    def peek(self, cycles):
        run = harness.ratnes("run", str(self.rom), "--cycles", cycles, "--peek", "0010")
        return re.search(rb"peek 0010=(..)", run.stdout)[1]

    def checkpoint(self, data, silent, goal, limit=32000, status=0):
        pairs = self.rom.with_suffix(".pairs")
        pairs.write_bytes(data)
        run = harness.ratnes("opening", str(self.rom), "--goal", goal,
                             "--after-pairs", str(pairs), "--silent", silent, "--cycles", limit)
        self.assertEqual(run.returncode, status, run.stderr + run.stdout)
        if status:
            self.assertNotIn(b"excluded", run.stdout)
        else:
            first, *words = run.stdout.decode().strip().split()
            self.assertEqual(first, "excluded")
            values = dict(word.split("=", 1) for word in words)
            self.assertEqual(int(values["frame"]), len(data) // 2)
            self.assertEqual(int(values["silent"]), silent)
            self.assertEqual(int(values["tail"]), limit)
            self.assertEqual(int(values["cycles_mod64"]) == 0, len(data) == 0)

    def test_exclusion_after_a_fixed_prefix(self):
        # A silent loop and a stopped CPU outside the instruction monitor.
        for body in ("4c0080", "02"):
            with self.subTest(code=body):
                self.image(body)
                pairs = bytes([0, 8, 0xff, 0xff])
                self.checkpoint(pairs, 0, "eq:0010:01")
                self.checkpoint(pairs, 0, "eq:0010:00", status=3)
                self.checkpoint(pairs, 0, "eq:0010:01", limit=0, status=3)
        self.checkpoint(bytes([8]), 0, "eq:0010:01", status=1)
        for flag, value in (("--after-pairs", self.rom), ("--silent", 0)):
            bad = harness.ratnes("opening", str(self.rom), "--goal", "eq:0010:01", flag, str(value))
            self.assertEqual(bad.returncode, 1)

    def test_exclusion_at_one_high_read(self):
        # Write either pad's live A bit into $10 and leave it there.
        for port in ("16", "17"):
            hint, _, why = self.opening(f"a901 8d1640 ea ad{port}40 2901 8510 4c0d80")
            self.assertEqual(why, PADS)
            self.checkpoint(b"", hint, "eq:0010:02")
            self.checkpoint(b"", hint, "eq:0010:01", status=3)
            self.checkpoint(b"", hint, "eq:0010:00", status=3)
            self.checkpoint(b"", hint + 1, "eq:0010:02", status=3)
            self.checkpoint(b"", hint - 1, "eq:0010:02", status=3)
        hint, _, _ = self.opening("a901 8d1640 ea ad1640 ad1740 4c0c80")
        self.checkpoint(b"", hint, "eq:0010:02", status=3)

    def test_independent_initial_shift_registers(self):
        def check(code, limit, status):
            self.image(code)
            result = harness.ratnes("opening", str(self.rom), "--initial-shifts", "--cycles", limit)
            self.assertEqual(result.returncode, status, result.stdout + result.stderr)
            if status:
                self.assertEqual(result.stdout, b"")
            else:
                self.assertIn(b"independent pairs=65536", result.stdout)

        high = "a901 8d1640 ea ad1640 4c0980"
        check(high, 100, 0)
        check(high, 0, 3)
        check("4c0080", 100, 3)
        for port in ("16", "17"):
            check(f"ad{port}40 " + high, 100, 3)
        bad = harness.ratnes("opening", str(self.rom), "--initial-shifts", "--goal", "eq:0010:00")
        self.assertEqual(bad.returncode, 1)

    def test_stops_before_the_pads_are_latched(self):
        # The strobe falls with the second write, on its cycle or the next.
        write = RESET + 2 + 4 + 2 + 4
        for first in 0, 1:
            for dot in 0, 1, 2:
                cycles, frames, why = self.opening(
                    "a901 8d1640 a900 8d1640 4c0a80",
                    "--power-on-get-first", first, "--power-on-dot-offset", dot)
                self.assertIn(cycles, (write - 1, write))
                self.assertEqual((frames, why), (0, PADS))

    def test_stops_before_a_read_with_the_strobe_high(self):
        for port in "16", "17":
            read = RESET + 2 + 4 + 2 + 4
            self.assertEqual(self.opening(f"a901 8d1640 eaad{port}40 4c0980"), (read - 1, 0, PADS))

    def test_reads_without_a_latch_do_not_end_it(self):
        self.assertEqual(self.opening("ad1640 ad1740 4c0080", "--cycles", 5000), (5000, 0, LIMIT))

    def test_goal_without_buttons_is_exact(self):
        cycles, frames, why = self.opening("e610 4c0080", goal="eq:0010:03")
        self.assertEqual((frames, why), (0, GOAL))
        self.assertEqual((self.peek(cycles - 1), self.peek(cycles)), (b"02", b"03"))

    def test_goal_on_the_blank_console(self):
        self.assertEqual(self.opening("4c0080", goal="eq:0010:00"), (0, 0, GOAL))

    def test_counts_frames(self):
        # 341 dots by 262 lines, three dots a cycle; vertical blanking starts in line 241.
        for cycles in 27_000, 28_000, 57_000, 58_000, 100_000:
            want = max(0, (cycles * 3 - 241 * 341) // (341 * 262) + 1)
            self.assertEqual(self.opening("4c0080", "--cycles", cycles), (cycles, want, LIMIT))

    def test_stops_at_an_instruction_the_checker_does_not_cover(self):
        cycles, frames, why = self.opening("ea 02")
        self.assertEqual((frames, why), (0, CLOCK))
        self.assertLess(cycles, RESET + 2 + 4)

    def test_image_without_prg_whose_length_leaves_8_kib(self):
        # `run` reads such a file as 8 KiB of PRG ROM: https://www.nesdev.org/wiki/NROM (Galaxian). So do the exact ones.
        prg = bytearray(b"\xea" * 8192)
        prg[:7] = bytes.fromhex("a95a 8510 4c04e0")
        prg[-6:] = bytes.fromhex("00e0 00e0 00e0")
        self.rom.write_bytes(bytes.fromhex("4e45531a 0001") + bytes(10) + prg + bytes(8192))
        run = harness.ratnes("opening", str(self.rom), "--goal", "eq:0010:5A")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn(GOAL.encode(), run.stdout)
        movie = self.rom.with_suffix(".rnm")
        movie.write_bytes(make_rnm(self.rom.read_bytes(), ["f . ........ -"]))
        run = harness.ratnes("search", str(self.rom), "--start-movie", str(movie), "--start-frames", 0, "--buttons", "-",
                             "--goal", "eq:0010:5A", "--max-depth", 1)
        self.assertEqual(run.returncode, 0, run.stderr)

    def test_refuses_bad_arguments(self):
        self.image("4c0080")
        for args in [], ["--goal", "eq:0800:00"], ["--goal", "eq:0010:00", "--cycles", "x"], \
                ["--goal", "eq:0010:00", "--power-on-get-first", "2"], ["--goal", "eq:0010:00", "--ram", "1"]:
            self.assertNotEqual(harness.ratnes("opening", str(self.rom), *args).returncode, 0, args)


if __name__ == "__main__":
    unittest.main()
