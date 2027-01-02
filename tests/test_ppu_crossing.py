"""A PPUDATA access submitted in vblank and completed around pre-render dot 0.

Expected bytes from Quietust's 2A03 and 2C02 together with the same memories
and delays as test_clock_edges. A register access must be neither dropped
nor charged twice as the PPU passes from vblank to rendering.
https://www.nesdev.org/wiki/PPU_rendering#Cycle_0
https://www.nesdev.org/wiki/PPU_scrolling#$2007_(PPUDATA)_reads_and_writes
https://www.nesdev.org/wiki/Visual_2C02
"""
import concurrent.futures
import tempfile
import unittest

from test_clock_edges import RESULTS, ram_after


def finish(code):
    code.extend((0x4C, len(code) & 255, 0xC0 + (len(code) >> 8)))
    return bytes(code)


def store_read(code, reg, k):
    code.extend((0xAD, reg, 0x20, 0x8D, k, 3))


def crossing(addr, step, write, cycle):
    """Read or write on cycle, with X=0. Save A, then the buffer and
    four following reads. Rewind to check what remained in CIRAM.
    """
    setup = bytes((0xA9, addr >> 8, 0x8D, 6, 0x20, 0xA9, addr & 255, 0x8D, 6, 0x20))
    code = bytearray((0xA9, 4 if step == 32 else 0, 0x8D, 0, 0x20))
    code += setup + bytes.fromhex("A91E 8D0120")
    delay = cycle - 29
    if delay % 2:
        code += bytes.fromhex("2400")
        delay -= 3
    code += b"\xea" * (delay // 2)
    code += bytes((0xA9, 0xBF, 0x8D if write else 0xAD, 7, 0x20))
    code += bytes.fromhex("8E0120 8D0003")
    for i in range(1, 6):
        store_read(code, 7, i)
    code += setup
    for i in range(6, 9):
        store_read(code, 7, i)
    return finish(code)


def indexed(addr, step, cycle):
    """X=8 puts the dummy and effective addresses at $2007 and $2107.
    The preceding low address in the external latch is $C3.
    """
    code = bytearray((0xA9, 4 if step == 32 else 0, 0x8D, 0, 0x20))
    for byte in (addr >> 8, addr & 255):
        code.extend((0xA9, byte, 0x8D, 6, 0x20))
    code += bytes.fromhex("A918 8D0120")
    delay = cycle - 31
    if delay % 2:
        code += bytes.fromhex("2400")
        delay -= 3
    code += b"\xea" * (delay // 2)
    code += bytes.fromhex("A208 A9BF BDFF20 8C0120 8D0003")
    store_read(code, 7, 1)
    return finish(code)


def dma():
    """The $2BD7 read in this transfer straddles the line in position 2.
    The mistake only shows in CPU RAM after two more $2007 reads by DMA.
    """
    code = bytearray.fromhex("A904 8D0020 A93E 8D0620 A9EA 8D0620 A908 8D0120")
    code += b"\xea" * 622
    code += bytes.fromhex("A9F8 8D0320 A92B 8D1440")
    for i, reg in enumerate((2, 4, 7, 2, 7, 4, 7, 2, 7, 7)):
        if i == 2:
            code += bytes.fromhex("A900 8D0120")
        store_read(code, reg, i)
    return finish(code)


# Three successive CPU cycles per row. Each group is nine bytes in RAM
# at $0300..$0308. Samples bracket the handover from the CPU to the
# first nametable fetch. The crossing cycle depends on the alignment.
RESPONSES = (
    (0x2185, 1, False, 0, 1707, "0086622fceb8598662 00862fceb859a28662 00002fceb859a28662"),
    (0x2185, 1, False, 1, 1707, "0086622fceb8598662 00622fceb859a28662 00f92fceb859a28662"),
    (0x2185, 1, False, 2, 1710, "0086622fceb8598662 00862fceb859a28662 008c2fceb859a28662"),
    (0x2185, 1, False, 3, 1710, "0086622fceb8598662 00862fceb859a28662 00862fceb859a28662"),
    (0x2185, 32, False, 0, 1707, "00861e727262fc861e 00862f4476ea6b861e 00002f4476ea6b861e"),
    (0x2185, 32, False, 1, 1707, "00861e727262fc861e 00622f4476ea6b861e 00f92f4476ea6b861e"),
    (0x2185, 32, False, 2, 1710, "00861e727262fc861e 0086c8aaf97ef0861e 008c2f4476ea6b861e"),
    (0x2185, 32, False, 3, 1710, "00861e727262fc861e 00861e727262fc861e 00862f4476ea6b861e"),
    (0x2185, 1, True, 0, 1707, "bf00622fceb859bf62 bf002fceb859a28562 bf002fceb859a28662"),
    (0x2185, 1, True, 1, 1707, "bf00622fceb859bf62 bf002fceb859a28562 bf002fceb859a28662"),
    (0x2185, 1, True, 2, 1710, "bf00622fceb859bf62 bf002fceb859a2bf62 bf002fceb859a28662"),
    (0x2185, 1, True, 3, 1710, "bf00622fceb859bf62 bf002fceb859a2bf62 bf002fceb859a28562"),
    (0x2185, 32, True, 0, 1707, "bf001e727262fcbf1e bf002f4476ea6b851e bf002f4476ea6b861e"),
    (0x2185, 32, True, 1, 1707, "bf001e727262fcbf1e bf002f4476ea6b851e bf002f4476ea6b861e"),
    (0x2185, 32, True, 2, 1710, "bf001e727262fcbf1e bf00c8aaf97ef0bf1e bf002f4476ea6b861e"),
    (0x2185, 32, True, 3, 1710, "bf001e727262fcbf1e bf001e727262fcbf1e bf002f4476ea6b851e"),
    (0x23FF, 1, False, 0, 1707, "00262c796511c0262c 00262e10588cf0262c 00dd2e10588cf0262c"),
    (0x23FF, 1, False, 1, 1707, "00262c796511c0262c 00db2e10588cf0262c 00262e10588cf0262c"),
    (0x23FF, 1, False, 2, 1710, "00262c796511c0262c 0026796511c09d262c 00db2e10588cf0262c"),
    (0x23FF, 1, False, 3, 1710, "00262c796511c0262c 0026796511c09d262c 00262e10588cf0262c"),
    (0x23FF, 32, False, 0, 1707, "002697112efb582697 00262e5870d2c32697 00dd2e5870d2c32697"),
    (0x23FF, 32, False, 1, 1707, "002697112efb582697 00db2e5870d2c32697 00262e5870d2c32697"),
    (0x23FF, 32, False, 2, 1710, "002697112efb582697 0026b68e3f6d882697 00db2e5870d2c32697"),
    (0x23FF, 32, False, 3, 1710, "002697112efb582697 002697112efb582697 00262e5870d2c32697"),
    (0x23FF, 1, True, 0, 1707, "bf002c796511c0bf2c bf002e10588cf0ff2c bf002e10588cf0262c"),
    (0x23FF, 1, True, 1, 1707, "bf002c796511c0bf2c bf002e10588cf0ff2c bf002e10588cf0ff2c"),
    (0x23FF, 1, True, 2, 1710, "bf002c796511c0bf2c bf00796511c09dbf2c bf002e10588cf0ff2c"),
    (0x23FF, 1, True, 3, 1710, "bf002c796511c0bf2c bf00796511c09dbf2c bf002e10588cf0ff2c"),
    (0x23FF, 32, True, 0, 1707, "bf0097112efb58bf97 bf002e5870d2c3ff97 bf002e5870d2c32697"),
    (0x23FF, 32, True, 1, 1707, "bf0097112efb58bf97 bf002e5870d2c3ff97 bf002e5870d2c3ff97"),
    (0x23FF, 32, True, 2, 1710, "bf0097112efb58bf97 bf00b68e3f6d88bf97 bf002e5870d2c3ff97"),
    (0x23FF, 32, True, 3, 1710, "bf0097112efb58bf97 bf0097112efb58bf97 bf002e5870d2c3ff97"),
)


# Same accesses later, in the first pattern fetch. Even allowing a shift
# to any of the twelve tested cycles, Mesen 2.1.1 returned different rows
# (docs/compare-probes.md). These are NTSC switch results, with no console
# measurement of the external latch's response time.
LATE = (
    (0x2185, False, 1715,
     "0000b859a209b98662 00e5b859a209b98662 00f9ceb859a2098662 00dfceb859a2098662"),
    (0x23FF, False, 1714,
     "0033588cf0d81a262c 0074588cf0d81a262c 008410588cf0d8262c 00002e10588cf0262c"),
    (0x23FF, True, 1714,
     "bf00588cf0d81a262c bf00588cf0d81a262c bf0010588cf0d8262c bf002e10588cf0262c"),
)


class PreRenderBus(unittest.TestCase):
    def test_dummy_read_opens_latch_at_dot_zero(self):
        # At cycle 1708, ALE from the second read opens the latch before
        # the first reply. At 1707 and 1709 that collision is absent.
        rows = (
            (0x2185, 1, "0062 00bc 002e"),
            (0x23FF, 32, "0097 00d8 0000"),
            (0x3F1F, 1, "1804 18b2 0000"),
            (0x1FFF, 32, "00a3 00b8 00ed"),
            (0x2000, 1, "0058 0024 0000"),
            (0x3EEF, 32, "0045 002d 0041"),
            (0x2FBE, 1, "0071 009e 000b"),
            (0x2F00, 32, "0012 00e4 00bc"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            for addr, step, row in rows:
                for cycle, want in enumerate(row.split(), 1707):
                    with self.subTest(addr=hex(addr), step=step, cycle=cycle):
                        code = indexed(addr, step, cycle)
                        got = ram_after(tmp, "indexed", code, cycle + 50, 0)
                        self.assertEqual(got[RESULTS:RESULTS + 2].hex(), want)

    def test_first_tile(self):
        with tempfile.TemporaryDirectory() as tmp:
            for addr, write, cycle, row in LATE:
                for pos, want in enumerate(row.split()):
                    with self.subTest(addr=hex(addr), write=write, cycle=cycle, position=pos):
                        code = crossing(addr, 1, write, cycle)
                        got = ram_after(tmp, "late", code, cycle + 100, pos)
                        self.assertEqual(got[RESULTS:RESULTS + 9].hex(), want)

    def test_increment_and_memory(self):
        jobs = []
        with tempfile.TemporaryDirectory() as tmp, concurrent.futures.ThreadPoolExecutor(4) as pool:
            for addr, step, write, pos, first, row in RESPONSES:
                for cycle, want in enumerate(row.split(), first):
                    name = f"cross-{addr}-{step}-{write}-{pos}-{cycle}"
                    code = crossing(addr, step, write, cycle)
                    job = pool.submit(ram_after, tmp, name, code, cycle + 100, pos)
                    jobs.append((addr, step, write, pos, cycle, want, job))
            for addr, step, write, pos, cycle, want, job in jobs:
                with self.subTest(addr=hex(addr), step=step, write=write, pos=pos, cycle=cycle):
                    self.assertEqual(job.result()[RESULTS:RESULTS + 9].hex(), want)

    def test_dma_changes_the_next_cpu_read(self):
        expected = ("065f41010ef8ce0e0e0e", "0b5fee0e0e020e0e0e0e",
                    "00ff08080e320e0e0e0e", "06ff00000e320e0e0e0e")
        with tempfile.TemporaryDirectory() as tmp:
            for pos, want in enumerate(expected):
                with self.subTest(position=pos):
                    got = ram_after(tmp, f"dma-{pos}", dma(), 1899, pos)
                    self.assertEqual(got[RESULTS:RESULTS + 10].hex(), want)
