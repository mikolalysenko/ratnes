"""nestest through the whole console, against its golden log.

In automation mode the ROM starts at $C000 and runs every official and
unofficial opcode. The log records the registers before each instruction,
the PPU's position and the cycle count, so this also checks the console's
clocking: seven cycles of reset, then three dots per cycle.
"""
import unittest

from harness import need, ratnes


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
            if columns(want) != columns(got):
                self.fail(f"line {number}:\n  want {want.rstrip()}\n  got  {got}")


if __name__ == "__main__":
    unittest.main()
