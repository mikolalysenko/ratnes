"""A late start to sprite fetches still arms the sprite-zero detector.

Each row gives the first $2002 sample with D6 set, in base 18, or '-' if
none. Columns are successive CPU cycles for the final $2001 write.
All 200 runs are from the Visual 2A03 and 2C02G netlists, with the boot,
four phases and delays of test_clock_edges. Keep both sides of the last
transfer and the cases where slot zero doesn't produce an opaque pixel.

https://www.nesdev.org/wiki/Visual_2C02
https://www.nesdev.org/wiki/PPU_sprite_evaluation
https://www.nesdev.org/wiki/PPU_OAM#Sprite_0_hits
"""
import concurrent.futures
import tempfile
import unittest

from test_clock_edges import ram_after


FIRST = (
    "FFFFF--------",
    "FFFFF--------",
    "GGGFFFFF-----",
    "GGGFFFFF-----",
)
SECOND = (
    "-------------------------------------",
    "000000--21111111000000000000000000000",
    "4--44--43----------------------------",
    "44--4--433--1111111100000000000------",
)


def resume(line, cycle):
    """Every 'at' is the cycle of the store, starting at 0 for the first fetch at $C000."""
    code = bytearray()
    now = 0

    def store(at, reg, value):
        nonlocal now
        delay = at - now - 5
        assert delay == 0 or delay >= 2
        if delay & 1:
            code.extend([0x24, 0])  # BIT $00
            delay -= 3
        code.extend([0xEA] * (delay // 2))
        code.extend([0xA9, value, 0x8D, reg, 0x20])
        now = at + 1

    store(5, 0, 0)
    if line == 1:
        store(11, 1, 0x10)
        switches = [(1969, 0)]
    else:
        store(11, 1, 0x1E)
        switches = [(1909, 0), (1944, 0x18), (1974, 0x1E), (2010, 0x1E), (2049, 0x18), (2082, 0)]
    for at, mask in switches + [(cycle, 0x1E)]:
        store(at, 1, mask)
        # Look at OAM and status after each switch, as in the original
        # randomized program. The status read also clears the write toggle.
        code.extend(bytes.fromhex("AD 04 20 8D 00 04 AD 02 20 8D 01 04"))
        now += 16
    for i in range(18):
        code.extend([0xAD, 2, 0x20, 0x8D, i, 3])
        now += 8
    code.extend([0x4C, len(code) & 255, 0xC0 + (len(code) >> 8)])
    return bytes(code), now + 12


class LateSpriteZero(unittest.TestCase):
    def test_hit_after_forced_blank(self):
        jobs = []
        with tempfile.TemporaryDirectory() as tmp, concurrent.futures.ThreadPoolExecutor(2) as pool:
            for line, start, table in ((1, 2038, FIRST), (2, 2129, SECOND)):
                for position, row in enumerate(table):
                    for cycle, mark in enumerate(row, start):
                        program, cycles = resume(line, cycle)
                        name = f"hit-{cycle}-{position}"
                        result = pool.submit(ram_after, tmp, name, program, cycles, position)
                        jobs.append((line, position, cycle, mark, result))
            for line, position, cycle, mark, result in jobs:
                with self.subTest(line=line, position=position, cycle=cycle):
                    first = 18 if mark == "-" else int(mark, 18)
                    got = [b >> 6 & 1 for b in result.result()[0x300:0x312]]
                    self.assertEqual(got, [int(i >= first) for i in range(18)])
