"""Compare the repeated ADC path against full bus cycles.

https://www.nesdev.org/wiki/Instruction_reference#ADC
https://www.nesdev.org/wiki/Status_flags
"""
from pathlib import Path
import tempfile
import unittest

from harness import ines, ratnes


def additions(by, value, carry, delay):
    # SEI, CLD. Vary the initial phase so the last cycle need not be a fetch.
    program = [0x78, 0xD8] + [0xEA] * delay
    program.extend([0xA9, by, 0x85, 0x10, 0xA9, value, 0x85, 0x11, 0x38 if carry else 0x18])
    loop = len(program)
    # LDA $10, ADC $11, STA $11, JMP loop
    program.extend([0xA5, 0x10, 0x65, 0x11, 0x85, 0x11, 0x4C, loop, 0x80])
    prg = bytearray(16384)
    prg[:len(program)] = bytes(program)
    prg[-6:] = bytes([0, 0x80] * 3)
    return ines(prg, bytes(8192))


class Adding(unittest.TestCase):
    def test_carry_and_overflow(self):
        # Include zero, both ways of making 255 and the fixed point 511.
        cases = [(0, 0, 0), (0, 255, 1), (0, 255, 0), (255, 0, 0),
                 (255, 255, 1), (1, 254, 1), (254, 255, 1), (128, 128, 0),
                 (127, 127, 1), (17, 201, 0), (63, 97, 1), (253, 59, 0)]
        with tempfile.TemporaryDirectory() as tmp:
            rom = Path(tmp) / "add.nes"
            state = Path(tmp) / "save"
            for delay, (by, value, carry) in enumerate(cases):
                region = ("ntsc", "pal", "dendy")[delay % 3]
                with self.subTest(by=by, value=value, carry=carry, region=region):
                    rom.write_bytes(additions(by, value, carry, delay))
                    states = []
                    for extra in (["--coverage", Path(tmp) / "coverage"], []):
                        run = ratnes("run", rom, "--frames", 5, "--region", region, "--time",
                                     "--save-state", state, *extra)
                        self.assertEqual(run.returncode, 0, run.stderr)
                        states.append((run.stdout, state.read_bytes()))
                    self.assertEqual(states[0], states[1])
