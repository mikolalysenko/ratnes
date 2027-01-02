"""When $2001 releases the address bus in the middle of a tile carry.

Measured on the coupled 2A03/2C02G described in test_clock_edges. The
horizontal counters can take bit 10 of a linear increment through Y even
though Y does not load, and even if coarse X does not move at all.
https://www.nesdev.org/wiki/PPU_scrolling#Coarse_X_increment
https://www.nesdev.org/wiki/PPU_registers#PPUMASK
"""
import tempfile
import unittest

from test_clock_edges import RESULTS, ram_after
from test_ppu_crossing import finish, store_read


def stop(addr, stride, cycle):
    code = bytearray((0xA9, 4 if stride == 32 else 0, 0x8D, 0, 0x20))
    for byte in (addr >> 8, addr & 255):
        code.extend((0xA9, byte, 0x8D, 6, 0x20))
    code += bytes.fromhex("A918 8D0120")
    delay = cycle - 24
    if delay % 2:
        code += bytes.fromhex("2400")
        delay -= 3
    code += b"\xea" * (delay // 2)
    code += bytes.fromhex("8C0120")
    for k in range(6):
        store_read(code, 7, k)
    return finish(code)


# Latch, then five memory reads with each stride. Position 3 turns
# rendering off at the end of tile one, position 2 at tile three.
# Position 0 still counts tile two normally. Position 1 stops before it.
ROWS = (
    (3, 1712, 0x23FF, "00f32e10588c", "009ea3b7d5ac"),
    (3, 1712, 0x27FF, "002f84af482f", "002697112efb"),
    (3, 1712, 0x23FE, "00262c796511", "0095f38e1c06"),
    (3, 1712, 0x23E0, "0084af482f6e", "00f3b68e3f6d"),
    (3, 1712, 0x23DF, "0072549ac860", "00cc2697112e"),
    (3, 1712, 0x23DE, "00cc2f84af48", "003a43b4e097"),
    (2, 1717, 0x23FD, "00f32e10588c", "009ea3b7d5ac"),
    (2, 1717, 0x27FD, "002f84af482f", "002697112efb"),
    (2, 1717, 0x23FE, "002e10588cf0", "002f2cface9f"),
    (2, 1717, 0x23DE, "006a95f93962", "0002f3b68e3f"),
    (0, 1711, 0x23FE, "00f32e10588c", "00f3b68e3f6d"),
    (0, 1711, 0x27FE, "002f84af482f", "002f2cface9f"),
    (0, 1711, 0x23FD, "00262c796511", "002697112efb"),
    (1, 1711, 0x23FE, "00262c796511", "002697112efb"),
    (1, 1711, 0x27FE, "009eb658e2f9", "009ea3b7d5ac"),
    (1, 1711, 0x23FD, "0043262c7965", "0043b4e09774"),
)


class NametableCarry(unittest.TestCase):
    def test_linear_carry_into_horizontal_counters(self):
        with tempfile.TemporaryDirectory() as tmp:
            for pos, cycle, addr, one, thirty_two in ROWS:
                for stride, want in ((1, one), (32, thirty_two)):
                    with self.subTest(position=pos, addr=hex(addr), stride=stride):
                        code = stop(addr, stride, cycle)
                        ram = ram_after(tmp, "stop", code, cycle + 65, pos)
                        self.assertEqual(ram[RESULTS:RESULTS + 6].hex(), want)
