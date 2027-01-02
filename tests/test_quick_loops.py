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

    def test_indexed_lookup(self):
        # The NMI changes the key on every frame. Exercise different loop
        # phases and the last safe page offset. Also compare nearby cases
        # where the indexed read can cross a page or the operands alias.
        # https://www.nesdev.org/wiki/Instruction_reference#LDA
        # https://www.nesdev.org/wiki/Instruction_reference#TAY
        for delay in range(20):
            prg = bytearray(32768)
            a = 0xFF
            b = a if delay == 17 else 0
            mask = (15, 3, 10, 0)[delay % 4] if delay < 16 else (31, 15, 15, 15)[delay - 16]
            pos = 0x1E1 if delay < 16 else (0x130, 0x130, 0x1E2, 0xFF0)[delay - 16]
            pc = 0x8000 + pos
            table = pc + 15
            code = [0x78, 0xA9, 0x80, 0x8D, 0, 0x20, 0xA9, 0xFF, 0x85, a, 0x38]
            code += [0xEA] * (delay // 2) + [0x24, b] * (delay & 1)
            code += [0x4C, pc & 255, pc >> 8]
            prg[:len(code)] = bytes(code)
            prg[pos:pos + 15] = bytes([
                0xA5, a, 0x05, b, 0x29, mask, 0xA8, 0xB9, table & 255, table >> 8,
                0x85, a, 0x4C, pc & 255, pc >> 8,
            ])
            prg[pos + 15:pos + 47] = bytes((i * 131 + 1) & 255 for i in range(32))
            prg[0x100:0x103] = bytes([0xE6, b, 0x40])
            prg[-6:] = bytes([0, 0x81, 0, 0x80, 0, 0x80])
            image = nes2(prg, bytes(8192), mapper=0)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(delay=delay, region=region):
                    self.compare(image, region, frames=5)

    def test_pic_wait(self):
        # The first PIC settles into a short loop. The other two keep
        # changing a file register even as the CPU repeats its reads.
        # https://www.nesdev.org/wiki/NES_2.0_Mapper_355
        from test_board_pic import PORTB, op, rom_of

        for name in ("MOVWF", "XORWF", "ADDWF"):
            write = op("MOVWF", 12) if name == "MOVWF" else op(name, 12, 1)
            program = rom_of([], [op("MOVF", PORTB, 0), write, op("GOTO", 0x100)])
            prg = bytearray(32768)
            code = [
                0x78, 0x2C, 2, 0x20,               # Clear the old vblank flag
                0x2C, 2, 0x20, 0x10, 0xFB,        # Wait for two new vblanks
                0x2C, 2, 0x20, 0x10, 0xFB,
                0xA9, 0x80, 0x8D, 0, 0x20,        # Enable NMI
                0xA5, 0x10,                       # Load the current frame number
                0xC5, 0x10, 0xF0, 0xFC,           # Wait for the NMI to change it
                0xE6, 0x11, 0x4C, 19, 0x80,        # Write RAM and wait again
            ]
            prg[:len(code)] = bytes(code)
            prg[0x100:0x103] = bytes([0xE6, 0x10, 0x40])
            prg[-6:] = bytes([0, 0x81, 0, 0x80, 0, 0x81])
            image = nes2(prg, b"", mapper=355, chr_ram_shift=7, misc=program)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(program=name, region=region):
                    self.compare(image, region)

    def test_software_interrupts(self):
        # https://www.nesdev.org/wiki/Instruction_reference#BRK
        # https://www.nesdev.org/wiki/CPU_interrupts
        for region in ("ntsc", "pal", "dendy"):
            for vector in (0, 0x8000, 0x8100, 0x8200):
                prg = bytearray(32768)
                # In the first two cases, push the return address and
                # status repeatedly until the stack wraps many times.
                # The other handlers use RTI. One also hits a PPU port.
                prg[:5] = bytes([0, 0xEA, 0x4C, 0, 0x80])
                prg[0x100:0x103] = bytes([0xE6, 0x3E, 0x40])
                prg[0x200:0x206] = bytes([0xAD, 2, 0x20, 0xE6, 0x3E, 0x40])
                prg[-6:] = bytes([0, 0x81, 0, 0x80, vector & 255, vector >> 8])
                with self.subTest(vector=vector, region=region):
                    self.compare(nes2(prg, bytes(8192)), region, frames=6)
