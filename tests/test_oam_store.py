"""A byte written to $2004 is stored late: with what the CPU's next cycle has put on the PPU's data bus.

The 2C02 stores the byte about two dots after the CPU's write has ended. It takes it from its own data
bus, where the register that the next cycle reads or writes has put another byte by then. So the first
of the two writes of INC $2004 already stores the new value, and a sprite DMA from the page $20 stores
for each byte what the read after it returns.

The expected values are readings of a switch-level simulation of the 2A03's and 2C02's netlists
(https://www.nesdev.org/wiki/Visual_2C02). For the first write of INC $2004 a console's record agrees: Joel Yliluoma's
cpu_dummy_writes_oam.nes expects the old value there, and all 42 of its opcodes failed on a console whose OAM reads were fine
(https://forums.nesdev.org/viewtopic.php?t=8738&start=30, infiniteneslives, 2 April 2012). For the DMA it is number 67 of his
test_ppu_read_buffer.nes, which failed whenever it ran on two consoles (https://forums.nesdev.org/viewtopic.php?t=8847).
For a read right after a write none is known. The bytes below are the same in all four positions of the CPU's clock
within a dot. Whether the second write of INC $2004 stores as well is another matter. In one of the four positions the simulation loses
it, by half a master clock, which is less than a gate's delay on a chip, and no simulation without
delays can settle it. ratnes stores it in every position, and `test_both_writes_store` says so.
https://www.nesdev.org/wiki/PPU_registers#OAMDATA
"""
import hashlib
import os
import re
import subprocess
import tempfile
import unittest

from exact_delay import _emit_exact_delay
from harness import RATNES, ines, need

ORG = 0xC000
PLACES = [(alignment, dots) for alignment in range(4) for dots in range(3)]


def program(body, moved):
    """OAM[i] = i ^ $A5, then `body`, which leaves OAMADDR at `moved`; at last OAM goes to $0300 by reads of
    $2004, each followed by a write that moves OAMADDR on. It never writes $2003, as that can copy a row."""
    code = bytearray([0x78, 0xD8, 0xA2, 0xFF, 0x9A])                      # SEI; CLD; LDX #$FF; TXS
    code += bytes([0xE8, 0x8E, 0x00, 0x20, 0x8E, 0x01, 0x20])             # INX; STX $2000; STX $2001
    code += bytes([0x2C, 0x02, 0x20, 0x10, 0xFB] * 3)                     # three times: BIT $2002; BPL back
    code += bytes([0xA9, 0x21, 0x8D, 0x06, 0x20, 0xA9, 0x00, 0x8D, 0x06, 0x20, 0x2C, 0x07, 0x20])   # v = $2100; BIT $2007
    code += bytes([0xA2, 0x00, 0x8A, 0x49, 0xA5, 0x8D, 0x04, 0x20, 0xE8, 0xD0, 0xF7])               # fill
    code += bytes(body)
    code += bytes([0xA2, moved, 0xAD, 0x04, 0x20, 0x8D, 0x04, 0x20, 0xE8, 0xD0, 0xF7])              # on to 256
    code += bytes([0xA2, 0x00, 0xAD, 0x04, 0x20, 0x9D, 0x00, 0x03, 0x8D, 0x04, 0x20, 0xE8, 0xD0, 0xF4])
    at = ORG + len(code)
    code += bytes([0x4C, at & 0xFF, at >> 8])
    prg = code + bytes(0x3FFA - len(code)) + bytes([ORG & 0xFF, ORG >> 8] * 3)
    return ines(bytes(prg), bytes(8192))


class OamStore(unittest.TestCase):
    def oam(self, body, moved=0, place=(0, 0)):
        """What `body` leaves in OAM, with the clocks at (alignment, dot offset)."""
        rom = program(body, moved)
        with tempfile.TemporaryDirectory() as folder:
            path, movie = os.path.join(folder, "t.nes"), os.path.join(folder, "t.rnm")
            with open(path, "wb") as f:
                f.write(rom)
            with open(movie, "w") as f:
                f.write(f"rnm 1\nrom-sha256 {hashlib.sha256(rom).hexdigest()}\nregion ntsc\n"
                        f"power-on.ram fill:00\npower-on.alignment {place[0]}\n"
                        f"power-on.dot-offset {place[1]}\n"
                        "port0 gamepad\nport1 none\nport2 none\n" + "f . ........ -\n" * 8)
            done = subprocess.run([RATNES, "pipe", path, "--movie", movie],
                                  input=b"step_cycles 200000 00 00\npeek 0300 256\nquit\n",
                                  capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return bytes.fromhex(done.stdout.decode().splitlines()[2].split()[-1])

    def before(self, i):
        return (i ^ 0xA5) & (0xE3 if i & 3 == 2 else 0xFF)

    def test_the_first_write_of_inc_stores_the_new_value(self):
        for place in PLACES:
            oam = self.oam([0xEE, 0x04, 0x20], 2, place)
            self.assertEqual(oam[0], 0xA6, place)

    def test_both_writes_store(self):
        oam = self.oam([0xEE, 0x04, 0x20], 2)
        self.assertEqual(oam[:4].hex(), "a6a6a3a6")
        oam = self.oam([0xA2, 0x00, 0x1F, 0x04, 0x20], 2)                 # LDX #0; SLO $2004,X
        self.assertEqual(oam[:4].hex(), "4a4aa3a6")

    def test_a_write_with_nothing_after_it_is_as_ever(self):
        oam = self.oam([0xA9, 0x77, 0x8D, 0x04, 0x20, 0x2C, 0x02, 0x20], 1)
        self.assertEqual(oam[0], 0x77)
        self.assertEqual(oam[1:], bytes(self.before(i) for i in range(1, 256)))

    def test_a_dma_from_the_registers_stores_the_next_read(self):
        # $2000 to $2007 again and again; the reads of $2007 go through the memory of the pattern tables
        # and nametables from $2101 on, which is 0 here.
        for page in (0x20, 0x3F):
            for place in PLACES:
                oam = self.oam([0xA9, page, 0x8D, 0x14, 0x40], 0, place)
                self.assertEqual(oam[3:6].hex(), "a6a6a6", (page, place))

    def test_a_dma_from_ram_is_as_ever(self):
        fill = [0xA2, 0x00, 0x8A, 0x9D, 0x00, 0x02, 0xE8, 0xD0, 0xF9]     # $0200+i = i
        oam = self.oam(fill + [0xA9, 0x02, 0x8D, 0x14, 0x40])
        self.assertEqual(oam, bytes(i & (0xE3 if i & 3 == 2 else 0xFF) for i in range(256)))


def rendering(body, wait):
    """Sprites that are all out of range, F8 11 22 33 again and again, by a DMA; rendering on in the vertical
    blank; `body` so that it starts `wait` cycles later; rendering off long after; then $2003 = 0 and OAM goes to $0300."""
    code = bytearray([0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20])
    code += bytes([0xA2, 0x00, 0x8A, 0x29, 0x03, 0xA8, 0xB9, 0x00, 0xF0, 0x9D, 0x00, 0x02, 0xE8, 0xD0, 0xF3])
    _emit_exact_delay(code, 83500)
    code += bytes([0xA9, 0x00, 0x8D, 0x03, 0x20, 0xA9, 0x02, 0x8D, 0x14, 0x40, 0xA9, 0x1E, 0x8D, 0x01, 0x20])
    _emit_exact_delay(code, wait)
    code += bytes(body)
    code += bytes([0x2C, 0x02, 0x20, 0x2C, 0x02, 0x20, 0x10, 0xFB])       # to the next vertical blank
    code += bytes([0xA9, 0x00, 0x8D, 0x01, 0x20, 0x8D, 0x03, 0x20, 0xAA])
    code += bytes([0xAD, 0x04, 0x20, 0x9D, 0x00, 0x03, 0x8D, 0x04, 0x20, 0xE8, 0xD0, 0xF4])
    at = ORG + len(code)
    code += bytes([0x4C, at & 0xFF, at >> 8])
    prg = bytearray(code + bytes(0x4000 - len(code)))
    prg[0x3000:0x3004] = bytes([0xF8, 0x11, 0x22, 0x33])
    prg[0x3FFA:] = bytes([ORG & 0xFF, ORG >> 8] * 3)
    return ines(bytes(prg), bytes(8192))


class WhileRendering(unittest.TestCase):
    """A write to $2004 while the PPU renders. The byte goes nowhere, but OAMADDR moves on, about two dots after the
    write has ended. In the odd dots of the clear, dots 1 to 63, the write also puts $FF into OAM at OAMADDR.

    The rule is read from the 2C02's netlist, and no console's record is known. These tests hold what it says; the
    chips' own answers, for each dot and in all four positions, are in tools/hwtests (OAM WRITES, RANDOM OAM)."""

    STY = [0xA0, 0x77, 0x8C, 0x04, 0x20]                                  # LDY #$77; STY $2004
    LINE = 2700                                                           # cycles from rendering on to a visible line

    def after(self, body, wait, alignment):
        rom = rendering(body, wait)
        with tempfile.TemporaryDirectory() as folder:
            path, movie = os.path.join(folder, "t.nes"), os.path.join(folder, "t.rnm")
            with open(path, "wb") as f:
                f.write(rom)
            with open(movie, "w") as f:
                f.write(f"rnm 1\nrom-sha256 {hashlib.sha256(rom).hexdigest()}\nregion ntsc\n"
                        f"power-on.ram fill:00\npower-on.alignment {alignment}\npower-on.dot-offset 0\n"
                        "port0 gamepad\nport1 none\nport2 none\n" + "f . ........ -\n" * 8)
            done = subprocess.run([RATNES, "pipe", path, "--movie", movie],
                                  input=b"step_cycles 140000 00 00\npeek 0300 256\nquit\n",
                                  capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        oam = bytes.fromhex(done.stdout.decode().splitlines()[2].split()[-1])
        plain = bytes([0xF8, 0x11, 0x22, 0x33] * 64)
        return {i: oam[i] for i in range(256) if oam[i] != plain[i]}

    def test_every_other_cycle_of_the_clear_stores_ff(self):
        # One line is 113 2/3 cycles, and the clear 21 1/3 of them. A cycle is three dots, so every other write hits an odd dot.
        for alignment in range(4):
            hits = []
            for k in range(114):
                left = self.after(self.STY, self.LINE + k, alignment)
                self.assertIn(left, ({}, {0: 0xFF}), (alignment, k))
                if left:
                    hits.append(k)
            with self.subTest(alignment=alignment, hits=hits):
                self.assertIn(len(hits), (10, 11))
                steps = [(b - a) % 114 for a, b in zip(hits, hits[1:] + hits[:1])]
                self.assertEqual(sorted(steps)[:-1], [2] * (len(hits) - 1))

    def test_oamaddr_moves_on_by_four(self):
        # Two writes seven cycles apart, so that one of them hits an odd dot and the other an even one.
        twice = self.STY + [0xA5, 0x00, 0x8C, 0x04, 0x20]                 # LDA $00; STY $2004
        for alignment in range(4):
            seen = {tuple(self.after(twice, self.LINE + k, alignment).items()) for k in range(114)}
            with self.subTest(alignment=alignment):
                self.assertEqual(seen, {(), ((0, 0xFF),), ((4, 0xFF),)})


class SecondCopy(unittest.TestCase):
    """INC $2006, whose first write asks for the copy to v: the second changes v's high half while the copy goes on.
    In position 0 the copy is over before the CPU's new byte is on the bus. Read from the 2C02's netlist (tools/hwtests, TWICE IN A
    ROW); no console's record is known. https://www.nesdev.org/wiki/PPU_registers#PPUADDR"""

    def test_inc_2006(self):
        code = bytearray([0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0xE8, 0x8E, 0x00, 0x20, 0x8E, 0x01, 0x20])
        code += bytes([0x2C, 0x02, 0x20, 0x10, 0xFB] * 3)
        for high, mark in ((0x21, 0x11), (0x22, 0x22)):                   # [$2121] = $11, [$2221] = $22
            code += bytes([0xA9, high, 0x8D, 0x06, 0x20, 0xA9, 0x21, 0x8D, 0x06, 0x20, 0xA9, mark, 0x8D, 0x07, 0x20])
        code += bytes([0xA9, 0x21, 0x8D, 0x06, 0x20, 0xEE, 0x06, 0x20])   # $21 for the high half, then INC $2006
        code += bytes([0x2C, 0x02, 0x20, 0xAD, 0x07, 0x20, 0xAD, 0x07, 0x20, 0x85, 0x10])
        at = ORG + len(code)
        code += bytes([0x4C, at & 0xFF, at >> 8])
        rom = ines(bytes(code + bytes(0x3FFA - len(code)) + bytes([ORG & 0xFF, ORG >> 8] * 3)), bytes(8192))
        got = []
        for alignment in range(4):
            with tempfile.TemporaryDirectory() as folder:
                path, movie = os.path.join(folder, "t.nes"), os.path.join(folder, "t.rnm")
                with open(path, "wb") as f:
                    f.write(rom)
                with open(movie, "w") as f:
                    f.write(f"rnm 1\nrom-sha256 {hashlib.sha256(rom).hexdigest()}\nregion ntsc\n"
                            f"power-on.ram fill:00\npower-on.alignment {alignment}\npower-on.dot-offset 0\n"
                            "port0 gamepad\nport1 none\nport2 none\n" + "f . ........ -\n" * 8)
                done = subprocess.run([RATNES, "pipe", path, "--movie", movie],
                                      input=b"step_cycles 120000 00 00\npeek 0010 1\nquit\n", capture_output=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            got.append(done.stdout.decode().splitlines()[2].split()[-1])
        self.assertEqual(got, ["11", "22", "22", "22"])


class OnConsoles(unittest.TestCase):
    """Two ROMs whose author expects a store at once, against what infiniteneslives' console printed after about 20 resets:
    "Failed tests: 67" and "Failed tests: 67 63", and no other list; for the other ROM either reads of OAM that fail (error 2) or
    "OK", 42 failed opcodes and error 5. Which it is depends on where the clocks are, since on this chip a write to $2003 can
    copy a row of OAM. (https://forums.nesdev.org/viewtopic.php?t=8847 and ?t=8738, April 2012)"""

    def printed(self, name, place):
        rom = need(self, "nes-test-roms", *name.split("/"))
        with tempfile.TemporaryDirectory() as folder:
            movie = os.path.join(folder, "t.rnm")
            with open(movie, "w") as f:
                f.write(f"rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment {place[0]}\n"
                        f"power-on.dot-offset {place[1]}\npower-on.get-first {place[2]}\n"
                        "port0 gamepad\nport1 gamepad\nport2 none\nf . ........ ........\n")
            done = subprocess.run([RATNES, "run", rom, "--blargg", "--frames", "2500", "--movie", movie,
                                   "--oam-addr-copies", "on"], capture_output=True, timeout=120)
        text = re.sub(r"[.\x1b]\[[0-9;]*m", "", done.stdout.decode("latin-1"))       # ratnes shows the ROM's escapes as dots
        return " ".join(text.split())

    # One for each of the four ways that the clocks can lie, with the other two settings mixed.
    FOUR = [(0, 0, 0), (1, 1, 1), (2, 2, 1), (3, 0, 0)]

    def test_the_read_buffer_rom(self):
        lists = [re.search(r"Failed tests: ([\d ]*\d)", self.printed("ppu_read_buffer/test_ppu_read_buffer.nes", p)) for p in self.FOUR]
        self.assertEqual([m and m.group(1) for m in lists], ["67", "67", "67 63", "67"])

    def test_the_dummy_writes_rom(self):
        texts = [self.printed("cpu_dummy_writes/cpu_dummy_writes_oam.nes", p) for p in self.FOUR]
        self.assertEqual([re.findall(r"Failed #(\d+)", t)[-1:] for t in texts], [["2"], ["2"], ["2"], ["5"]])
        self.assertIn("42 OPCODES FAILED", texts[3])
        self.assertEqual(["FAILED READS" in t for t in texts], [True, True, True, False])


if __name__ == "__main__":
    unittest.main()
