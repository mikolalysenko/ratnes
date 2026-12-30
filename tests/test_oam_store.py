"""A byte written to $2004 is stored late: with what the CPU's next cycle has put on the PPU's data bus.

The 2C02 stores the byte about two dots after the CPU's write has ended. It takes it from its own data
bus, where the register that the next cycle reads or writes has put another byte by then. So the first
of the two writes of INC $2004 already stores the new value, and a sprite DMA from the page $20 stores
for each byte what the read after it returns.

The expected values are readings of a switch-level simulation of the 2A03's and 2C02's netlists
(https://www.nesdev.org/wiki/Visual_2C02), not of a console: no published test or document covers this.
The bytes below are the same in all four positions of the CPU's clock within a dot. Whether the second
write of INC $2004 stores as well is another matter. In one of the four positions the simulation loses
it, by half a master clock, which is less than a gate's delay on a chip, and no simulation without
delays can settle it. ratnes stores it in every position, and `test_both_writes_store` says so.
https://www.nesdev.org/wiki/PPU_registers#OAMDATA
"""
import hashlib
import os
import subprocess
import tempfile
import unittest

from harness import RATNES, ines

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
                                  input=b"step_cycles 200000 00 00\nread_ram 0300 0100\nquit\n",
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


if __name__ == "__main__":
    unittest.main()
