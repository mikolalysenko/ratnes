"""Compare whole-loop shortcuts with CPU cycles, including the final latches.

https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS
https://www.nesdev.org/wiki/CPU_interrupts"""

from pathlib import Path
import tempfile
import unittest

from cart_helpers import nes2
from harness import ratnes


class Loops(unittest.TestCase):
    def compare(self, image, region, frames=9):
        with tempfile.TemporaryDirectory() as tmp:
            rom = Path(tmp) / "wait.nes"
            state = Path(tmp) / "state"
            rom.write_bytes(image)
            results = []
            for extra in (["--coverage", Path(tmp) / "coverage"], []):
                run = ratnes("run", rom, "--frames", frames, "--region", region, "--time",
                             "--save-state", state, *extra)
                self.assertEqual(run.returncode, 0, run.stderr)
                results.append((run.stdout, state.read_bytes()))
            self.assertEqual(*results)

    def test_increment_and_jump(self):
        # https://www.nesdev.org/wiki/Instruction_reference#INC
        # https://www.nesdev.org/wiki/Instruction_reference#JMP
        for delay in range(8):
            addr = (0, 1, 0x43, 0xFF)[delay % 4]
            initial = (0xFF, 0x7F, 0x80, 0)[delay % 4]
            prg = bytearray(32768)
            code = [0x78, 0xA9, initial, 0x85, addr, 0x38 if delay & 1 else 0x18]
            code += [0xEA] * delay
            code += [0xE6, addr, 0x4C, len(code), 0x80]
            prg[:len(code)] = bytes(code)
            prg[-6:] = bytes([0, 0x80] * 3)
            image = nes2(prg, bytes(8192), mapper=0)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(delay=delay, region=region):
                    self.compare(image, region, frames=5)
