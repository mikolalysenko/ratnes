"""A CPU and PPU exerciser for the two proposed Double Dragon II layouts.

These tests pin the conventions and the gate interpretation in docs/boards.md.
No commercial image or physical cartridge is involved.
https://www.nesdev.org/wiki/INES_Mapper_127
http://krzysiobal.com/carts/?action=view&id=90
"""
import re
import tempfile
import unittest
from pathlib import Path

from cart_helpers import nes2
from harness import ines, ratnes
from test_board_paged import chr_rom
from test_console import _parse_trace


def write(addr, value):
    return bytes([0xA9, value, 0x8D, addr & 255, addr >> 8])


def read(addr, where):
    return bytes([0xAD, addr & 255, addr >> 8, 0x85, where])


def address(addr):
    return write(0x2006, addr >> 8) + write(0x2006, addr & 255)


def ppu_read(addr, where):
    return address(addr) + bytes.fromhex("AD 07 20") + read(0x2007, where)


def cart(code, header=2):
    # All 16 pages have the same instructions, but a different marker.
    # The CPU can switch its own bank without losing the next opcode.
    start = 0xE200
    stop = start + len(code)
    program = code + bytes([0x4C, stop & 255, stop >> 8])
    assert stop < 0xF800
    bank = bytearray([0xEA]) * 8192
    bank[0x200:0x200 + len(program)] = program
    bank[0x1800:0x1808] = bytes.fromhex("E6 1F A9 00 8D 40 80 40")  # INC $1F, disable and RTI
    bank[-6:] = bytes.fromhex("00 F8 00 E2 00 F8")
    prg = b"".join(bytes([n]) + bank[1:] for n in range(16))
    if header == 1:
        return ines(prg, chr_data=chr_rom(128), mapper=127)
    return nes2(prg, mapper=127, chr_data=chr_rom(128))


def switches():
    code = bytes.fromhex("78 D8")  # SEI, CLD
    for i, v in enumerate((0x61, 0x22, 0x73, 0x21)):
        code += read(0x8000 + 8192 * i, i) + write(0xFF8C + i, v) + read(0x8000 + 8192 * i, i + 4)
    for i, v in enumerate((0xA2, 0xC3, 0xFF, 0x01, 0x7F, 0x42, 0x15, 0x23)):
        code += write(0x8010 + (i // 4) * 16 + i % 4, v) + ppu_read(1024 * i, 8 + i)
    return code


def tables(base):
    # Mark CIRAM pages 0 and 1 via $2000 and $2C00. Select different
    # values in slots 1 and 2 so crossing the row lines is visible.
    code = b"".join(write(base + i, v) for i, v in enumerate((2, 1, 0, 3)))
    code += address(0x2000) + write(0x2007, 0x11) + address(0x2C00) + write(0x2007, 0x22)
    for i in range(4):
        code += ppu_read(0x2000 + 1024 * i, 16 + i)
    return code


class Dragon(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "banks.nes"

    def run_board(self, program, pcb, *args, header=2):
        self.path.write_bytes(cart(program, header))
        revision = ("--board-revision", "dd2-90") if pcb else ()
        r = ratnes("run", self.path, *revision, "--ppu-warmup", "off", *args)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def test_pages_on_the_bus(self):
        for pcb in (True, False):
            for header in (1, 2):
                with self.subTest(pcb=pcb, header=header):
                    code = switches() + tables(0x8030 if pcb else 0x8050)
                    output = self.run_board(code, pcb, "--cycles", 3000, "--peek",
                                            ",".join(f"{a:04X}" for a in range(20)), header=header)
                    seen = dict(re.findall(rb"peek ([0-9A-F]{4})=([0-9A-F]{2})", output))
                    got = [int(seen[f"{i:04X}".encode()], 16) for i in range(20)]
                    self.assertEqual(got[:8], [15] * 4 + [1, 2, 3, 15 if pcb else 13])
                    self.assertEqual(got[8:16], [0x42, 0x23, 127, 1, 127, 0x22, 0x15, 0x43] if pcb else
                                     [0x22, 0x43, 127, 1, 127, 0x42, 0x15, 0x23])
                    self.assertEqual(got[16:], [17, 17, 34, 34] if pcb else [17, 34, 17, 34])

    def test_physical_irq_line(self):
        for pcb, enable, clocks in ((False, 0x8030, 256), (True, 0x8050, 1345)):
            code = write(0x4017, 64) + write(0x8040, 0) + b"\x58"  # inhibit frame IRQ, CLI
            pc = 0xE200 + len(code) + 2
            code += write(enable, 0) + b"\xEA" * 20 + write(enable, 1)
            for bit in (b"", b"\x24\x00"):  # BIT zp shifts the NOPs by three cycles.
                with self.subTest(pcb=pcb, bit=bit):
                    data = self.run_board(code + bit + b"\xEA" * 800, pcb, "--cycles", 4000, "--trace")
                    trace = _parse_trace(data)
                    hits = [row["cyc"] for row in trace if row["pc"] == 0xF800]
                    start = next(row["cyc"] for row in trace if row["pc"] == pc) + 3
                    # The first tick comes at the end of the store. The
                    # first NOP whose fetch sees /IRQ takes two cycles,
                    # then the CPU takes seven more to reach the handler.
                    # https://www.nesdev.org/wiki/CPU_interrupts
                    poll = (clocks + 1) & ~1 if bit else clocks | 1
                    self.assertEqual(len(hits), 1)
                    self.assertEqual(hits[0] - start, poll + 2 + 7)

    def test_block_execution(self):
        for pcb, enable in ((False, 0x8030), (True, 0x8050)):
            code = switches() + tables(0x8030 if pcb else 0x8050) + write(0x4017, 64)
            code += b"\x58" + write(enable, 0) + b"\xEA" * 800
            state = self.path.with_suffix(".state")
            args = ("--frames", 2, "--save-state", state, "--peek", "001F")
            fast = self.run_board(code, pcb, *args)
            saved = state.read_bytes()
            slow = self.run_board(code, pcb, *args, "--coverage", self.path.with_suffix(".txt"))
            self.assertEqual(fast, slow)
            self.assertIn(b"peek 001F=01", fast)
            self.assertEqual(saved, state.read_bytes())
