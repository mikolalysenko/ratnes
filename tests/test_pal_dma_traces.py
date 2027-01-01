"""The 2A07 halts for DMA at the fetch of an opcode only: three loops as a PAL chip ran them.

lidnariq traced the bus of a PAL chip while a sample played at rate $F, a byte every 400 cycles:
https://forums.nesdev.org/viewtopic.php?p=300927 (4 April 2025). Each trace shows the addresses around a fetch: at which
instruction the chip halted, how often the address of its opcode stands on the bus before the sample's cycle, and how many
cycles after the fetch before. With that, the loops settle into these patterns:

    bit abs / jmp           at the BIT, 3 cycles; at the JMP, 4; at the JMP, 3     400, 402 and 398 cycles apart
    bit abs / nop / jmp     at the JMP, 4 cycles                                   always 400 apart
    dcp (0,x) / nop / jmp   at the NOP, 3 cycles; at the JMP, 4                    404 and 396 apart

The distances must add up with the instructions between two fetches, so there is only one way to order the first three:
400 cycles from the BIT's to the JMP's first, then 402, then 398.

Which pattern the last two loops settle into depends on the cycle in which the sample starts, and the post doesn't say when
that was. So these tests try every start, and the chip's pattern has to be among those that come out.
"""
import os
import re
import tempfile
import unittest

from harness import ines, ratnes

LINE = re.compile(r"^([0-9A-F]{4})\s.*\bCYC:(\d+)")
# Cycles that do nothing, 0 to 13 of them (never 1), made of NOP and BIT $00.
DELAYS = [[0xEA] * (n // 2 - n % 2) + [0x24, 0x00] * (n % 2) for n in range(14) if n != 1]


def program(at, loop):
    """A looped sample at rate $F, then `loop` at the address `at` for ever."""
    def image(delay):
        code = [0x78, 0xD8, 0xA2, 0xFF, 0x9A]                                   # SEI, CLD, LDX #$FF, TXS
        for value, register in ((0x4F, 0x10), (0x00, 0x12), (0xFF, 0x13)):
            code += [0xA9, value, 0x8D, register, 0x40]
        code += [0xA2, 0x00] + delay + [0xA9, 0x10, 0x8D, 0x15, 0x40, 0x4C, at & 0xFF, at >> 8]
        prg = bytearray(0x8000)
        prg[:len(code)] = bytes(code)
        prg[at - 0x8000:at - 0x8000 + len(loop)] = bytes(loop)
        prg[0x7FFA:] = b"\0\x80\0\x80\0\x80"
        return ines(prg)
    return image


def turned(pattern):
    """A pattern that repeats has no first member: take the smallest of its turns."""
    return min(pattern[n:] + pattern[:n] for n in range(len(pattern)))


def settled(fetches):
    """What a run repeats at its end."""
    end = fetches[-36:]
    for length in range(1, 13):
        if all(a == b for a, b in zip(end, end[length:])):
            return turned(tuple(end[:length]))
    return None


class PalDmaTraces(unittest.TestCase):
    def patterns(self, at, loop, lengths):
        """The patterns from every start: (address of the halted opcode, stolen cycles, cycles since the fetch before)."""
        found = set()
        image = program(at, loop)
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "loop.nes")
            for delay in DELAYS:
                with open(path, "wb") as out:
                    out.write(image(delay))
                done = ratnes("run", path, "--region", "pal", "--trace", "--cycles", 24000)
                self.assertEqual(done.returncode, 0, done.stderr)
                rows = [LINE.match(line) for line in done.stdout.decode().splitlines()]
                rows = [(int(row[1], 16), int(row[2])) for row in rows if row]
                fetches, before = [], None
                for (pc, start), (_, end) in zip(rows, rows[1:]):
                    if pc in lengths and end - start != lengths[pc]:
                        # The trace has an opcode at the cycle in which the CPU first asks for it. The sample comes in
                        # the last of the cycles that are stolen there.
                        stolen = end - start - lengths[pc]
                        fetch = start + stolen - 1
                        fetches.append((pc, stolen, fetch - before if before else None))
                        before = fetch
                self.assertGreater(len(fetches), 40)
                found.add(settled(fetches))
        return found

    def test_bit_and_jmp(self):
        # BIT $AFF0 / JMP $FFB9. Every start ends in the chip's pattern.
        found = self.patterns(0xFFB9, [0x2C, 0xF0, 0xAF, 0x4C, 0xB9, 0xFF], {0xFFB9: 4, 0xFFBC: 3})
        self.assertEqual(found, {turned(((0xFFB9, 3, 398), (0xFFBC, 4, 400), (0xFFBC, 3, 402)))})

    def test_bit_nop_and_jmp(self):
        # BIT $AFF0 / NOP / JMP $FFB9
        found = self.patterns(0xFFB9, [0x2C, 0xF0, 0xAF, 0xEA, 0x4C, 0xB9, 0xFF], {0xFFB9: 4, 0xFFBC: 2, 0xFFBD: 3})
        self.assertIn(((0xFFBD, 4, 400),), found)
        self.assertLessEqual(found, {((pc, 4, 400),) for pc in (0xFFB9, 0xFFBC, 0xFFBD)})

    def test_dcp_nop_and_jmp(self):
        # DCP ($00,X) / NOP / JMP $FFC3: in the eight cycles of the first, the chip waits for its end.
        found = self.patterns(0xFFC3, [0xC3, 0x00, 0xEA, 0x4C, 0xC3, 0xFF], {0xFFC3: 8, 0xFFC5: 2, 0xFFC6: 3})
        self.assertIn(turned(((0xFFC5, 3, 404), (0xFFC6, 4, 396))), found)


if __name__ == "__main__":
    unittest.main()
