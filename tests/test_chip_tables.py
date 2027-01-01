"""The sound chip's tables of periods, as they are on the chips, against the numbers that the other tests use.

The timers of the noise, the samples and the frame counter are shift registers, and each has a table of switches beside it that says
where it starts or ends. The tables below were read from photographs of an RP2A03G (NTSC) and a 2A07 (PAL) by the authors of
https://github.com/emu-russia/breaks (BreakingNESWiki_DeepL/APU/noise.md, dpcm.md, clkgen.md and pal.md, at ae0f1726; CC0). 1 is a switch,
0 is none, and the rows stand as they do on the chip. Here they are turned into cycles of the CPU by stepping the registers.

That ratnes takes just these numbers of cycles is what tests/test_pin_apu.py and tests/test_apu.py measure.
"""
import unittest

from test_apu import FRAME_STEPS
from test_pin_apu import DMC_RATE_NTSC, DMC_RATE_PAL, NOISE_PERIOD_NTSC, NOISE_PERIOD_PAL

# A row for each of the timer's 11 bits, the highest on top; a column for each period, rate 15 on the left.
NOISE_NTSC = """
    11101111 11111111   10001011 11110111   00111100 11001111   11111110 11110011   01100111 00011111   11110010 00000011
    11111111 11000111   11011110 11100001   11011001 01111111   11000001 00010000   11011010 00000111"""
NOISE_PAL = """
    10010100 00000111   01100011 00001111   11001001 01010111   10001011 00011111   00100111 00100011   10001010 11111111
    10101100 11010011   01100001 11100101   01011101 11000011   00111010 10001100   10101010 00010011"""

# A row for each rate, 15 on top; a column for each of the timer's 9 bits, the lowest on the left.
DMC_NTSC = """
    100101010 100011100 011011100 010011101 011000001 011100001 110001001 011011111
    011101000 010000011 000000111 100010000 001001001 001111010 101011101 001100010"""
DMC_PAL = """
    010101000 011100100 011100011 111010101 000110010 000110000 001011100 110110101
    011001101 110100011 110000100 000011110 010111100 100100110 110011000 000101000"""

# Two rows for each of the register's 15 bits, the lowest on top, one for the bit and one for its opposite; a column for each step.
# The sixth column is the register's empty state, which it leaves by itself.
FRAME_NTSC = """
    111110 000001 011100 100011 000110 111001 000100 111011 001100 110011 100000 011111 101000 010111 001010 110101
    000010 111101 010100 101011 011000 100111 001100 110011 110010 001101 011010 100101 000010 111101"""
FRAME_PAL = """
    000010 111101 101000 010111 000010 111101 011110 100001 110010 001101 000110 111001 100110 011001 100100 011011
    100100 011011 110110 001001 101000 010111 101100 010011 000000 111111 011000 100111 010000 101111"""


def steps_to_one(value, bits, tap):
    """How many steps the register takes from `value` until it holds 1 and loads again, that step included."""
    steps = 1
    while value != 1:
        new = 1 if value == 0 else (value ^ value >> tap) & 1
        value = value >> 1 | new << (bits - 1)
        steps += 1
    return steps


def noise_periods(table):
    parts = table.split()
    rows = [a + b for a, b in zip(parts[::2], parts[1::2])]
    values = [sum(1 << (10 - i) for i, row in enumerate(rows) if row[15 - rate] == "0") for rate in range(16)]
    return [2 * steps_to_one(v, 11, 2) for v in values]


def dmc_periods(table):
    rows = table.split()
    values = [sum(1 << b for b in range(9) if rows[15 - rate][b] == "0") for rate in range(16)]
    return [2 * steps_to_one(v, 9, 4) for v in values]


def frame_steps(table):
    rows = table.split()
    values = [sum(1 << b for b in range(15) if rows[2 * b][k] == "1") for k in range(5)]
    at, value, step = {}, 0x7FFF, 0
    while value not in at:
        at[value] = step
        value, step = (value << 1 | (value >> 13 ^ value >> 14) & 1) & 0x7FFF, step + 1
    return tuple(2 * at[v] + 1 for v in values)


class ChipTableTests(unittest.TestCase):
    def test_noise_periods(self):
        self.assertEqual(noise_periods(NOISE_NTSC), NOISE_PERIOD_NTSC)
        self.assertEqual(noise_periods(NOISE_PAL), NOISE_PERIOD_PAL)

    def test_sample_rates(self):
        self.assertEqual(dmc_periods(DMC_NTSC), DMC_RATE_NTSC)
        self.assertEqual(dmc_periods(DMC_PAL), DMC_RATE_PAL)

    def test_steps_of_the_frame_counter(self):
        self.assertEqual(frame_steps(FRAME_NTSC), FRAME_STEPS[False])
        self.assertEqual(frame_steps(FRAME_PAL), FRAME_STEPS[True])

    def test_each_bit_of_the_frame_counter_has_one_switch_of_its_two(self):
        """In the five columns that are steps: a slip in the drawing would show here."""
        for table in (FRAME_NTSC, FRAME_PAL):
            rows = table.split()
            for bit in range(15):
                for k in range(5):
                    self.assertNotEqual(rows[2 * bit][k], rows[2 * bit + 1][k])


if __name__ == "__main__":
    unittest.main()
