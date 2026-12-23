"""Turning rendering off in the middle of sprite evaluation: what is left in OAMADDR.

The program turns rendering on during vertical blanking and off again at a chosen dot of line
6 or 7, by a write to $2001. It then writes a marker through $2004, which lands at OAMADDR,
and looks for it in all 256 bytes of OAM.

The expected values are readings of a switch-level simulation of the 2A03's and 2C02's
netlists (https://www.nesdev.org/wiki/Visual_2C02), started in each of the four positions the
CPU's clock can have within a dot, not of a console: no published test covers this. Between the
two chips the simulation has the delay of a console, 140 ns there and back (docs/pinning.md,
"The CPU's cycle among the dots"); a table read without it stood here until 2026-12-23. OAMADDR
was read off the chip's own counter, because the program's search for its marker writes $2003,
which on the chip can copy a row of OAM (ratnes: --oam-addr-copies, off here). The rule the
readings show is written up in docs/semantics-ppu.md. An OAM DMA started from such an OAMADDR
loads the sprites shifted, which is how a game can depend on it.
https://www.nesdev.org/wiki/PPU_sprite_evaluation
"""
import hashlib
import os
import subprocess
import tempfile
import unittest

from harness import RATNES, ines
from exact_delay import _emit_exact_delay

MARKER = 0x42  # in no sprite below, and the same through $2004 in an attribute byte
OFF = bytes([0xA0, 0x00, 0x8C, 0x01, 0x20])  # LDY #0; STY $2001: the write is cycle 6
FOUND = 0x10
IMAGE = 0x3000  # of the PRG ROM: $F000

# Y of each sprite in the "ranged" layout. The other three bytes do not matter here: an
# aligned OAMADDR stays aligned after a copied sprite whatever its X is.
RANGED_Y = [
    1, 8, 3, 8, 1, 30, 1, 8, 200, 2, 20, 1, 240, 100, 239, 239,
    0, 200, 12, 20, 239, 0, 30, 200, 16, 1, 1, 5, 3, 3, 255, 5,
    20, 5, 16, 1, 240, 2, 255, 16, 5, 20, 240, 239, 8, 20, 16, 60,
    5, 9, 100, 0, 0, 240, 8, 1, 200, 240, 0, 16, 2, 12, 255, 240,
]
LAYOUTS = {
    # name: (OAM, OAMADDR written before the line, or None)
    "hidden": (bytes([0xF8, 0x11, 0x22, 0x33] * 64), None),
    "ranged": (b"".join(bytes([y, 0x11, 0x22, 0x33]) for y in RANGED_Y), None),
    "odd": (bytes([0xF8, 0x11, 0x22, 0x33] * 64), 1),
}

# layout -> alignment -> line -> dot that the PPU has reached when the write's cycle ends ->
# OAMADDR twelve CPU cycles later.
CHIP = {
    "hidden": {
        0: {
            6: {59: 0, 62: 0, 65: 0, 68: 0, 71: 4, 74: 9, 77: 16, 80: 21, 83: 28, 251: 108,
                254: 113, 257: 120, 260: 125},
            7: {60: 0, 63: 0, 66: 0, 69: 0, 72: 5, 75: 12, 78: 17, 81: 24, 84: 29, 252: 109,
                255: 116, 258: 121, 261: 0},
        },
        1: {
            6: {58: 0, 61: 0, 64: 0, 67: 0, 70: 5, 73: 9, 76: 17, 79: 21, 82: 29, 250: 109,
                253: 113, 256: 121, 259: 125, 262: 0},
            7: {59: 0, 62: 0, 65: 0, 68: 0, 71: 5, 74: 13, 77: 17, 80: 25, 83: 29, 251: 109,
                254: 117, 257: 121, 260: 0},
        },
        2: {
            6: {59: 0, 62: 0, 65: 0, 68: 0, 71: 5, 74: 13, 77: 17, 80: 25, 83: 29, 251: 109,
                254: 117, 257: 121, 260: 0},
            7: {60: 0, 63: 0, 66: 0, 69: 1, 72: 9, 75: 13, 78: 21, 81: 25, 84: 33, 252: 113,
                255: 117, 258: 125, 261: 0},
        },
        3: {
            6: {58: 0, 61: 0, 64: 0, 67: 0, 70: 1, 73: 8, 76: 13, 79: 20, 82: 25, 250: 105,
                253: 112, 256: 117, 259: 124, 262: 0},
            7: {59: 0, 62: 0, 65: 0, 68: 0, 71: 4, 74: 9, 77: 16, 80: 21, 83: 28, 251: 108,
                254: 113, 257: 120, 260: 125},
        },
    },
    "ranged": {
        0: {
            6: {59: 0, 62: 0, 65: 0, 68: 0, 71: 1, 74: 3, 77: 4, 80: 9, 83: 10, 125: 46, 128: 48,
                251: 0, 254: 5, 257: 12, 260: 17},
            7: {60: 0, 63: 0, 66: 0, 69: 0, 72: 2, 75: 3, 78: 5, 81: 9, 84: 11, 126: 47, 129: 48,
                252: 1, 255: 8, 258: 13, 261: 0},
        },
        1: {
            6: {58: 0, 61: 0, 64: 0, 67: 0, 70: 1, 73: 3, 76: 4, 79: 9, 82: 10, 124: 46, 127: 48,
                130: 53, 250: 1, 253: 5, 256: 13, 259: 17, 262: 0},
            7: {59: 0, 62: 0, 65: 0, 68: 0, 71: 2, 74: 3, 77: 5, 80: 9, 83: 11, 125: 47, 128: 48,
                251: 1, 254: 9, 257: 13, 260: 0},
        },
        2: {
            6: {59: 0, 62: 0, 65: 0, 68: 0, 71: 2, 74: 3, 77: 5, 80: 9, 83: 11, 125: 47, 128: 48,
                251: 1, 254: 9, 257: 13, 260: 0},
            7: {60: 0, 63: 0, 66: 0, 69: 1, 72: 2, 75: 4, 78: 9, 81: 10, 84: 11, 126: 47, 129: 49,
                252: 5, 255: 9, 258: 17, 261: 0},
        },
        3: {
            6: {58: 0, 61: 0, 64: 0, 67: 0, 70: 1, 73: 2, 76: 4, 79: 8, 82: 10, 124: 46, 127: 47,
                130: 49, 250: 253, 253: 4, 256: 9, 259: 16, 262: 0},
            7: {59: 0, 62: 0, 65: 0, 68: 0, 71: 1, 74: 3, 77: 4, 80: 9, 83: 10, 125: 46, 128: 48,
                251: 0, 254: 5, 257: 12, 260: 17},
        },
    },
    "odd": {
        0: {
            6: {62: 0, 65: 0, 68: 0, 71: 4, 74: 9},
            7: {63: 0, 66: 0, 69: 0, 72: 5, 75: 12},
        },
        1: {
            6: {64: 0, 67: 0, 70: 5, 73: 9, 76: 17},
            7: {62: 0, 65: 0, 68: 0, 71: 5, 74: 13},
        },
        2: {
            6: {62: 0, 65: 0, 68: 0, 71: 5, 74: 13},
            7: {63: 0, 66: 0, 69: 1, 72: 9, 75: 13},
        },
        3: {
            6: {64: 0, 67: 0, 70: 1, 73: 8, 76: 13},
            7: {62: 0, 65: 0, 68: 0, 71: 4, 74: 9},
        },
    },
}


def _program(layout, on_to_off, first_addr_at):
    """The ROM image, and the address after the write that turns rendering off, which ends
    `on_to_off` CPU cycles after the one that turns it on."""
    oam, first_addr = LAYOUTS[layout]
    code = bytearray(b"\x78\xD8\xA2\xFF\x9A\xA9\x00\x8D\x00\x20\x8D\x01\x20")
    code += b"\xA2\x00\xBD\x00\xF0\x9D\x00\x02\xE8\xD0\xF7"  # sprites to $0200
    _emit_exact_delay(code, 83500)  # past the PPU's warm-up, to end in a vertical blank
    code += b"\xA9\x00\x8D\x03\x20\xA9\x02\x8D\x14\x40"  # OAM DMA to OAMADDR 0
    _emit_exact_delay(code, 20)
    code += b"\xA0\x1E\x8C\x01\x20"  # rendering on
    if first_addr is None:
        _emit_exact_delay(code, on_to_off - 6)
    else:
        _emit_exact_delay(code, first_addr_at - 6)
        code += bytes([0xA0, first_addr, 0x8C, 0x03, 0x20])
        _emit_exact_delay(code, on_to_off - first_addr_at - 6)
    code += OFF
    after = 0xC000 + len(code)
    _emit_exact_delay(code, 40)
    code += bytes([0xA9, MARKER, 0x8D, 0x04, 0x20])
    code += b"\xA2\x00\x8E\x03\x20"  # X = 0, OAMADDR = 0
    #       LDA $2004   CMP #marker    BEQ +6      STA $2004      INX   BNE -15
    code += b"\xAD\x04\x20" + bytes([0xC9, MARKER]) + b"\xF0\x06\x8D\x04\x20\xE8\xD0\xF3"
    code += bytes([0x86, FOUND, 0xE6, FOUND + 1])  # STX found; INC done
    end = 0xC000 + len(code)
    code += bytes([0x4C, end & 0xFF, end >> 8])
    assert len(code) <= 0x1000
    prg = bytearray(b"\xEA" * 16384)
    prg[0:len(code)] = code
    prg[IMAGE:IMAGE + 256] = oam
    prg[0x3FFA:0x4000] = bytes([0x00, 0xD0, 0x00, 0xC0, 0x00, 0xD0])
    prg[0x1000] = 0x40
    return ines(bytes(prg)), after


class RenderingOffDuringEvaluationTests(unittest.TestCase):
    FAR = 2600  # cycles from rendering on to a dot below line 7

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def pipe(self, rom, alignment, dot_offset, commands):
        path = os.path.join(self.dir.name, "test.nes")
        with open(path, "wb") as f:
            f.write(rom)
        movie = os.path.join(self.dir.name, "test.rnm")
        with open(movie, "w") as f:
            f.write(f"rnm 1\nrom-sha256 {hashlib.sha256(rom).hexdigest()}\nregion ntsc\n"
                    f"power-on.ram fill:00\npower-on.alignment {alignment}\n"
                    f"power-on.dot-offset {dot_offset}\n"
                    "port0 gamepad\nport1 none\nport2 none\n" + "f . ........ -\n" * 8)
        done = subprocess.run([RATNES, "pipe", path, "--movie", movie],
                              input="\n".join(commands + ["quit", ""]).encode(),
                              capture_output=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        return done.stdout.decode().splitlines()[1:]  # after the greeting

    def write_end(self, layout, alignment, dot_offset):
        """The cycle after which the far write is done, and the line and dot reached then."""
        rom, after = _program(layout, self.FAR, 1000)
        start = 88000
        lines = self.pipe(rom, alignment, dot_offset,
                          [f"step_cycles {start} 00 00"] + ["step_cycles 1 00 00", "ppu"] * 5000)
        ends = [line.split() for line in lines
                if line.startswith("ok ppu ") and line.endswith(" %04X" % after)]
        self.assertTrue(ends, "the program never reached the write")
        # The address counter stands behind the instruction from its third cycle on.
        _, _, line, dot, _, cycles, _ = ends[-1]
        return int(cycles), int(line), int(dot)

    def check(self, layout, alignment):
        rows = CHIP[layout][alignment]
        for dot_offset in range(3):
            cycles, line, dot = self.write_end(layout, alignment, dot_offset)
            # The dot counter of the netlist shows the dot under way, ratnes the next one.
            away = {(at, h): (line - at) * 341 + dot - (h + 1) for at in rows for h in rows[at]}
            if all(dots % 3 == 0 for dots in away.values()):
                break
        else:
            self.fail("no power-on phase puts the write on the dots of the table")
        for (at, h), dots in away.items():
            on_to_off = self.FAR - dots // 3
            # $2003 is written in dots 321 to 340 of the line before.
            first = on_to_off - (h + 18) // 3
            rom, _ = _program(layout, on_to_off, first)
            out = self.pipe(rom, alignment, dot_offset, [
                f"step_cycles {cycles - dots // 3} 00 00", "ppu",
                "step_cycles 8000 00 00", f"peek {FOUND:04X} 2"])
            with self.subTest(layout=layout, alignment=alignment, line=at, dot=h):
                self.assertEqual(out[1].split()[2:4], [str(at), str(h + 1)])
                self.assertEqual(out[3], "ok peek %04X %02X01" % (FOUND, rows[at][h]))

    def test_every_sprite_out_of_range(self):
        for alignment in range(4):
            self.check("hidden", alignment)

    def test_sprites_in_range(self):
        for alignment in range(4):
            self.check("ranged", alignment)

    def test_misaligned_start(self):
        for alignment in range(4):
            self.check("odd", alignment)


if __name__ == "__main__":
    unittest.main()
