"""The end of a DMC sample on a Dendy, whose CPU sees it one APU cycle later than an RP2A03.

https://www.nesdev.org/wiki/CPU_variants says so of the UA6527P. How much later comes from pictures of three of
Fiskbit's programs on a UA6527P and on a TA-03NP1: https://forums.nesdev.org/viewtopic.php?p=286151#p286151.
`tests/test_suites_dma.py` holds those programs against the pictures; these are small programs of our own.
"""
import os
import re
import tempfile
import unittest

from harness import DMC_PHASE_DELAY, ines, ratnes

BASE = 0x8000
SETUP = bytes((
    0xA9, 0x0F, 0x8D, 0x10, 0x40,  # LDA #$0F; STA $4010: 54 cycles to the bit, no loop, no interrupt
    0xA9, 0x00, 0x8D, 0x12, 0x40,  # LDA #$00; STA $4012: from $C000
    0x8D, 0x13, 0x40,              # STA $4013: one byte
    0xA9, 0x10, 0x8D, 0x15, 0x40,  # LDA #$10; STA $4015: a first sample
    0xA2, 0xC8, 0xCA, 0xD0, 0xFD,  # LDX #$C8; DEX; BNE: until its bits are being played
))
START = bytes((0x8D, 0x15, 0x40))  # STA $4015
NOP = 0xEA


class DendySampleEndTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def run_code(self, code, region, *options):
        prg = bytearray([NOP]) * 16384
        prg[:len(code)] = code
        prg[0x3FFC:0x3FFE] = BASE.to_bytes(2, "little")
        path = os.path.join(self.dir.name, "a.nes")
        with open(path, "wb") as out:
            out.write(ines(prg))
        done = ratnes("run", path, "--region", region, "--cycles", 2600, *options)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii")

    def cycles_lost(self, region, nops):
        """Cycles from the start of a second sample to ten NOPs later, by when its transfers are over."""
        code = bytes(DMC_PHASE_DELAY) + SETUP + bytes([NOP] * nops)
        first = BASE + len(code)
        trace = self.run_code(code + START, region, "--trace")
        at = {int(pc, 16): int(cycle) for pc, cycle in re.findall(r"(?m)^([0-9A-F]{4}) .*CYC:(\d+)$", trace)}
        return at[first + len(START) + 10] - at[first] - 4 - 2 * 10

    def test_a_sample_must_start_an_apu_cycle_earlier_for_the_extra_transfer(self):
        # A transfer costs three or four cycles. If the output unit takes the byte just after, a console adds a
        # second transfer of four, or one of a single cycle: which, depends on how much later. A NOP is one APU cycle.
        ntsc = [self.cycles_lost("ntsc", nops) for nops in range(70, 96)]
        dendy = [self.cycles_lost("dendy", nops) for nops in range(70, 96)]
        usual = min(ntsc)
        self.assertEqual(sorted(set(n - usual for n in ntsc)), [0, 1, 4], ntsc)
        self.assertEqual(dendy[:-1], ntsc[1:])

    def status_after(self, region, load, half):
        """Bit 4 of $4015 as `load` sees it, right after the write that starts a sample of one byte."""
        code = bytes(DMC_PHASE_DELAY) + bytes([
            0xA9, 0x15, 0x85, 0x20,  # LDA #$15; STA $20
            0xA9, 0x40, 0x85, 0x21,  # LDA #$40; STA $21: the address $4015
            0xA0, 0x00, 0xA2, 0x00,  # LDY #0; LDX #0
        ]) + SETUP[:-5] + load + bytes((0x85, 0x00))
        spin = BASE + len(code)
        code += bytes((0x4C, spin & 0xFF, spin >> 8))
        got = re.search(r"(?m)^peek 0000=([0-9A-F]{2})$",
                        self.run_code(code, region, "--peek", "0000", "--power-on-get-first", half))
        return int(got.group(1), 16) >> 4 & 1

    def test_the_status_bit_falls_two_cycles_later(self):
        # The transfer stops the CPU three or four cycles after the write, which depends on the half of the APU's
        # cycle, and the CPU does that cycle again when the byte is there. These read $4015 in their last cycle,
        # the fourth, the fifth and the sixth: one, two and three cycles after the byte, or one more each.
        loads = (bytes((0xAD, 0x15, 0x40)), bytes((0xB1, 0x20)), bytes((0xA1, 0x20)))
        self.assertEqual([[self.status_after("ntsc", n, half) for n in loads] for half in (0, 1)], [[0, 0, 0]] * 2)
        self.assertEqual(sorted([self.status_after("dendy", n, half) for n in loads] for half in (0, 1)),
                         [[1, 0, 0], [1, 1, 0]])


if __name__ == "__main__":
    unittest.main()
