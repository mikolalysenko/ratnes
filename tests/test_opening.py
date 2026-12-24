"""Tests for `ratnes opening`: the first cycles, in which no button can be seen."""
import re
import tempfile
import unittest
from pathlib import Path

import harness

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

    def test_refuses_bad_arguments(self):
        self.image("4c0080")
        for args in [], ["--goal", "eq:0800:00"], ["--goal", "eq:0010:00", "--cycles", "x"], \
                ["--goal", "eq:0010:00", "--power-on-get-first", "2"], ["--goal", "eq:0010:00", "--ram", "1"]:
            self.assertNotEqual(harness.ratnes("opening", str(self.rom), *args).returncode, 0, args)


if __name__ == "__main__":
    unittest.main()
