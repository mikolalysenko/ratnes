"""The extra write produced by INC $2007 on the measured console.

Additional cases from 100thCoin's RMW2007Test, not sampled from the emulator.
https://github.com/100thCoin/NES-INC2007Alignment/blob/main/readme.txt
https://github.com/100thCoin/NES-INC2007Alignment/blob/main/source/RMW2007Test.asm
https://www.nesdev.org/wiki/PPU_registers#PPUDATA
"""
import tempfile
import unittest

from test_clock_edges import at, ram_after


# Buffer contents, starting PPUADDR, address written, byte found.
# A nonzero initial byte also distinguishes the wrap to $00 from no write.
CASES = (
    (0x55, 0x2110, 0x2156, 0x56),
    (0x7F, 0x2000, 0x2080, 0x80),
    (0x00, 0x2F7F, 0x2F01, 0x01),
    (0xFF, 0x2222, 0x2200, 0x00),
    (0x55, 0x21FF, 0x2256, 0x56),
    (0x7F, 0x1FFF, 0x2080, 0x80),
)


def put(address, value):
    return at(address) + bytes([0xA9, value, 0x8D, 7, 0x20])


def inc(address, buffered):
    # Prime the buffer independently of the old value at the destination.
    return (put(0x2300, buffered) + at(0x2300) + bytes.fromhex("AD 07 20")
            + put(0x2300, 0) + at(address) + bytes.fromhex("EE 07 20"))


def read(address, slot):
    return (at(address) + (bytes.fromhex("AD 07 20") if address < 0x3F00 else b"")
            + bytes([0xAD, 7, 0x20, 0x8D, slot, 3]))


def results(folder, code, n, position):
    code += bytes([76, len(code) & 255, 192 + (len(code) >> 8)])
    return ram_after(folder, "rmw", code, 1500, position)[0x300:0x300 + n]


class ExtraWrite(unittest.TestCase):
    def test_extra_byte_and_page_crossing(self):
        code = bytearray()
        for i, (buffered, address, target, value) in enumerate(CASES):
            code.extend(put(target, value ^ 255) + inc(address, buffered) + read(target, i))
        expected = bytes(x[3] for x in CASES)
        with tempfile.TemporaryDirectory() as folder:
            for position in range(4):
                with self.subTest(position=position):
                    self.assertEqual(results(folder, code, len(CASES), position), expected)

    def test_extra_address_does_not_select_a_palette_cell(self):
        # Test 3 of the assembly checks only the colour. Its second
        # buffer value is $10 (the readme says $20). It makes no
        # assertion about underlying nametable RAM.
        code = bytearray()
        for i, (buffered, address, target) in enumerate(((4, 0x3F00, 0x3F05), (0x10, 0x3F14, 0x3F11))):
            code.extend(put(target, 0) + inc(address, buffered) + read(target, i))
        with tempfile.TemporaryDirectory() as folder:
            for position in range(4):
                with self.subTest(position=position):
                    self.assertEqual(results(folder, code, 2, position), bytes(2))
