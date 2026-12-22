"""nestest through the whole console, against its golden log.

In automation mode the ROM starts at $C000 and runs every official and
unofficial opcode. The log records the registers before each instruction,
the PPU's position and the cycle count, so this also checks the console's
clocking: three dots per cycle, on every line.

The log is an emulator's, which starts the picture with the CPU's seven reset
cycles and so has the PPU at dot 21 when the first instruction starts. On a
console two more cycles pass after /RST is released, and ratnes is six dots
further on: `nes::clock::RELEASE_LEAD`,
https://www.nesdev.org/wiki/PPU_power_up_state. The expected positions here are
the log's plus exactly those six dots.
"""
import re
import unittest

from harness import need, ratnes


RELEASE_LEAD = 6
POSITION = re.compile(r"PPU:([ 0-9]{3}),([ 0-9]{3})")


def on_the_console(line):
    """A line of the golden log with the PPU `RELEASE_LEAD` dots further on. The
    program never turns rendering on, so every frame is 262 lines of 341 dots."""
    def moved(match):
        at = int(match[1]) * 341 + int(match[2]) + RELEASE_LEAD
        return "PPU:%3d,%3d" % (at // 341 % 262, at % 341)
    line, count = POSITION.subn(moved, line)
    assert count == 1
    return line


def columns(line):
    """The PC and everything from the registers on. The golden log also has
    the instruction's bytes and its disassembly, which ratnes doesn't print."""
    return line[:4], line[line.index("A:"):].rstrip()


class Nestest(unittest.TestCase):
    def test_trace_matches_the_golden_log(self):
        rom = need(self, "nes-test-roms", "other", "nestest.nes")
        log = need(self, "nes-test-roms", "other", "nestest.log")
        with open(log, encoding="ascii") as source:
            golden = [line for line in source if line.strip()]
        self.assertEqual(len(golden), 8991)
        last = int(golden[-1].rsplit("CYC:", 1)[1])
        done = ratnes("run", rom, "--pc", "C000", "--trace", "--cycles", last + 1)
        self.assertEqual(done.returncode, 0, done.stderr)
        ours = done.stdout.decode("ascii").splitlines()
        self.assertGreaterEqual(len(ours), len(golden))
        for number, (want, got) in enumerate(zip(golden, ours), 1):
            want = on_the_console(want)
            if columns(want) != columns(got):
                self.fail(f"line {number}:\n  want {want.rstrip()}\n  got  {got}")


if __name__ == "__main__":
    unittest.main()
