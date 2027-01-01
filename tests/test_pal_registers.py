"""When a write to $2000 reaches the NMI on a PAL console and on a Dendy.

In a 2C07 the enable bit of the NMI leaves its register through a transistor that conducts only while
$2000 isn't being written, so a write that turns the NMI on or off moves the line once the write has ended.
The Dendy's UA6538 has the same circuit. In a 2C02 it does so while the write is still on. The circuit is read from photographs of
the 2C07's die; no program has been run on a console to see it:
https://github.com/emu-russia/breaks/blob/master/BreakingNESWiki_DeepL/PPU/pal.md
https://github.com/emu-russia/breaks/blob/master/BreakingNESWiki_DeepL/PPU/umc6538.md
What an edge in one cycle or the next means for the processor: https://www.nesdev.org/wiki/CPU_interrupts

Greyscale has the same transistor; tests/test_region_timing.py and tests/test_host.py have that.
"""
import itertools
import os
import re
import tempfile
import unittest

from harness import ines, ratnes
from test_region_timing import RELEASE_LEAD, emit_delay

FRAME = {"ntsc": 29781, "pal": 33248, "dendy": 35464}
TRACE = re.compile(r"^([0-9A-F]{4}) .*CYC:(\d+)$", re.M)


def enabling_rom(region, extra):
    """Sees a vertical blank, lets most of a frame go by and turns the NMI on well inside the next one. Then
    come NOPs."""
    code = bytearray([0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20])
    for _ in range(3):
        code.extend((0x2C, 0x02, 0x20, 0x10, 0xFB))  # BIT $2002; BPL
    emit_delay(code, FRAME[region] + 700 + extra)
    code.extend((0xA9, 0x80, 0x8D, 0x00, 0x20))      # LDA #$80; STA $2000
    code.extend([0xEA] * 12)
    spin = 0xC000 + len(code)
    code.extend((0x4C, spin & 0xFF, spin >> 8))
    assert len(code) < 0x100
    prg = bytearray([0xEA] * 16384)
    prg[:len(code)] = code
    prg[0x100:0x106] = bytes([0xE6, 0x10, 0x2C, 0x02, 0x20, 0x40])  # INC $10; BIT $2002; RTI
    prg[0x3FFA:0x4000] = bytes([0x00, 0xC1, 0x00, 0xC0, 0x00, 0xC0])
    return ines(prg)


def disabling_rom(region, extra, blanks):
    """Sees some vertical blanks, turns the NMI on, and off again about when the next one begins. Gives the ROM image
    and the address of the instruction that does it."""
    code = bytearray([0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20])
    for _ in range(blanks):
        code.extend((0x2C, 0x02, 0x20, 0x10, 0xFB))  # BIT $2002; BPL
    code.extend((0xA9, 0x80, 0x8D, 0x00, 0x20))      # LDA #$80; STA $2000
    emit_delay(code, FRAME[region] - 40 + extra)
    code.extend((0xA9, 0x00))                        # LDA #$00
    store = 0xC000 + len(code)
    code.extend((0x8D, 0x00, 0x20))                  # STA $2000
    spin = 0xC000 + len(code)
    code.extend((0x4C, spin & 0xFF, spin >> 8))
    assert len(code) < 0x100
    prg = bytearray([0xEA] * 16384)
    prg[:len(code)] = code
    prg[0x100:0x103] = bytes([0xE6, 0x10, 0x40])     # INC $10; RTI
    prg[0x3FFA:0x4000] = bytes([0x00, 0xC1, 0x00, 0xC0, 0x00, 0xC0])
    return ines(prg), store


class EnableTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def run_rom(self, rom, region, *options):
        path = os.path.join(self.folder, "on.nes")
        with open(path, "wb") as out:
            out.write(rom)
        done = ratnes("run", path, "--region", region, "--frames", 8, *options)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def test_switched_off_as_the_vertical_blank_begins(self):
        # The flag rises `gap` master clocks after the write's cycle has begun. The processor looks at the
        # line once a cycle (`lines_at` in crates/nes/src/clock.rt: 7 of 12, 10 of 16, 10 of 15) and needs to
        # find it low once. A 2C02's enable bit is off before the processor looks in the write's cycle, so
        # the look before that is the last that can count. A 2C07's is off only after it.
        # https://www.nesdev.org/wiki/PPU_frame_timing
        cases = (
            # region, clocks in a cycle and in a dot, dots in a frame, line of the flag, last gap with an NMI
            ("ntsc", 12, 4, 262 * 341, 241, 7 - 12),
            ("pal", 16, 5, 312 * 341, 241, 10),
            ("dendy", 15, 5, 312 * 341, 291, 10),
        )
        for region, cycle, dot, frame, line, last in cases:
            # A PAL frame is half a cycle more than a whole number, and a dot 5 of a cycle's 16 clocks.
            starts = [(0, 3)] if region != "pal" else [(0, 3), (1, 3), (2, 3), (2, 4), (3, 4)]
            gaps = {}
            for (offset, blanks), extra in itertools.product(starts, range(12, 30)):
                rom, store = disabling_rom(region, extra, blanks)
                text = self.run_rom(rom, region, "--trace", "--power-on-dot-offset", offset).decode()
                seen = TRACE.findall(text)
                at = [int(cyc) for pc, cyc in seen if int(pc, 16) == store]
                self.assertEqual(len(at), 1)
                start = (at[0] + 3) * cycle
                rises = [(n * frame + line * 341 + 1 - RELEASE_LEAD - offset + 1) * dot for n in range(8)]
                gap = min((rise - start for rise in rises), key=abs)
                gaps[gap] = any(pc == "C100" for pc, _ in seen)
            with self.subTest(region=region):
                self.assertEqual(gaps, {gap: gap <= last for gap in gaps})
                near = (max(gap for gap in gaps if gap <= last), min(gap for gap in gaps if gap > last))
                self.assertLess(near[1] - near[0], 4 if region == "pal" else cycle + 1, near)

    def test_blocks_wait_for_the_bit(self):
        # A block of instructions takes the line as it is. It must not start before the bit has arrived.
        for extra in range(6):
            with self.subTest(extra=extra):
                rom = enabling_rom("pal", extra)
                saves = [os.path.join(self.folder, name) for name in ("blocks", "cycles")]
                blocks = self.run_rom(rom, "pal", "--hash-every", 1, "--save-state", saves[0])
                cycles = self.run_rom(rom, "pal", "--hash-every", 1, "--save-state", saves[1],
                                      "--coverage", os.path.join(self.folder, "coverage"))
                self.assertEqual(blocks, cycles)
                states = []
                for name in saves:
                    with open(name, "rb") as source:
                        states.append(source.read())
                self.assertEqual(*states)


if __name__ == "__main__":
    unittest.main()
