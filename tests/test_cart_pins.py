"""Which pins an EEPROM drives on the CPU bus during indexed reads.

https://www.nesdev.org/wiki/Open_bus_behavior#CPU_open_bus
https://www.nesdev.org/wiki/INES_Mapper_157
https://www.nesdev.org/wiki/Bandai_FCG_board
"""
import re
import tempfile
import unittest
from pathlib import Path

from cart_helpers import nes2
from harness import ratnes


def cartridge(mapper, body, battery=True, submapper=0):
    # Execute in the fixed bank. The first 16 KiB can be switched freely.
    prg = bytearray([0xEA] * 32768)
    stop = 0xC000 + len(body)
    assert stop < 0xFFF7
    code = body + bytes([0x4C, stop & 255, stop >> 8])
    prg[0x4000:0x4000 + len(code)] = code
    prg[-6:] = bytes.fromhex("00 C0 00 C0 00 C0")
    return nes2(bytes(prg), mapper=mapper, submapper=submapper, battery=battery,
                chr_data=b"" if mapper == 157 else bytes(8192), chr_ram_shift=7 if mapper == 157 else 0)


class BusProbe(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "pins.nes"

    def sample(self, rom, count, *opts, cycles=5000):
        self.path.write_bytes(rom)
        wanted = ",".join(f"{i:04X}" for i in range(count))
        r = ratnes("run", self.path, "--cycles", cycles, "--peek", wanted, *opts)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = {int(a, 16): int(v, 16) for a, v in re.findall(rb"peek ([0-9A-F]{4})=([0-9A-F]{2})", r.stdout)}
        return [got[i] for i in range(count)]


class PartialBus(BusProbe):
    def test_wrong_page_drives_next_read(self):
        # The dummy cycle of LDA $5FFF,X reads $5F00. Nothing drives
        # the data lines, so they still hold $5F. The final read is
        # $6000. Only D4 (and D3 on Datach) may change at that point.
        body = bytes.fromhex("A2 01 A0 01 AD 00 60 85 00 BD FF 5F 85 01 "
                             "BD FF 67 85 02 BD FF 6F 85 03 "
                             "A9 FF 85 10 A9 5F 85 11 B1 10 85 04")
        for mapper, sub, battery, want in (
            (16, 5, True, [0x70, 0x5F, 0x77, 0x7F, 0x5F]),
            (16, 0, True, [0x70, 0x5F, 0x77, 0x7F, 0x5F]),
            (159, 0, True, [0x70, 0x5F, 0x77, 0x7F, 0x5F]),
            (157, 0, True, [0x70, 0x57, 0x77, 0x77, 0x57]),
            (157, 0, False, [0x70, 0x57, 0x77, 0x77, 0x57]),
            (16, 5, False, [0x60, 0x5F, 0x67, 0x6F, 0x5F]),
        ):
            with self.subTest(mapper=mapper, sub=sub, battery=battery):
                image = cartridge(mapper, body, battery, sub)
                self.assertEqual(self.sample(image, 5), want)
