"""The serial port of the ASCII Turbo File and the bank switch on the II.

https://www.nesdev.org/wiki/Turbo_File#Hardware_interface
"""
import re
import tempfile
import unittest
from pathlib import Path

from harness import ratnes
from test_devices import P2, read, store
from test_readers import once


RESET = store(0) + store(2)


def clock(bit):
    return store(6 | bit) + store(2 | bit)


def put(value):
    return b"".join(clock((value >> bit) & 1) for bit in range(8))


def keep(count):
    # Read D2. Save the returned byte, put the old bit back on OUT0,
    # then pulse OUT2. This is how a game seeks without destroying data.
    pulse = bytes.fromhex("29 04 4A 4A 09 06 8D 16 40 49 04 8D 16 40")
    return (read(P2) + pulse) * count


def bits(data):
    return [(v >> i) & 1 for v in data for i in range(8)]


class TurboFile(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.rom = Path(folder.name) / "sram.nes"
        self.save = Path(folder.name) / "store.bin"

    def run_code(self, body, count, *options, cycles=6000):
        self.rom.write_bytes(once(body))
        targets = ",".join("%04X" % (0x300 + i) for i in range(count))
        result = ratnes("run", self.rom, "--console", "famicom", "--cycles", cycles, "--turbo-file", self.save,
                        "--peek", "02FE," + targets, *options)
        self.assertEqual(result.returncode, 0, result.stderr)
        got = dict(re.findall(rb"peek ([0-9A-F]{4})=([0-9A-F]{2})", result.stdout))
        self.assertEqual(got[b"02FE"], b"59")
        return [(int(got[("%04X" % (0x300 + i)).encode()], 16) >> 2) & 1 for i in range(count)]

    def test_seek_over_old_data_then_replace_one_byte(self):
        initial = bytearray([0xA5] * 8192)
        initial[:4] = bytes.fromhex("58 24 72 C3")
        body = RESET + keep(16) + put(0xB4) + keep(8) + RESET + keep(32)
        for phase in ("0", "1"):
            self.save.write_bytes(initial)
            want = initial.copy()
            want[2] = 0xB4
            got = self.run_code(body, 56, "--power-on-get-first", phase)
            self.assertEqual(got, bits(initial[:2] + initial[3:4] + want[:4]))
            self.assertEqual(self.save.read_bytes(), bytes(want))

    def test_reads_and_repeated_high_writes_do_not_advance(self):
        # Duplicate writes while high, duplicate writes while low, and
        # ordinary reads all leave the counter at its current address.
        self.save.write_bytes(b"\x01" + bytes(8191))
        body = RESET + read(P2, 2) + store(7) * 2 + read(P2) + store(3) * 2 + read(P2, 2)
        body += clock(1) + read(P2) + RESET + keep(3)
        self.assertEqual(self.run_code(body, 9), [1, 1, 1, 0, 0, 0, 1, 1, 0])
        self.assertEqual(self.save.read_bytes(), b"\x03" + bytes(8191))

    def test_store_persists_and_reload_uses_raw_lsb_first_bytes(self):
        body = RESET + put(0x41) + put(0x42) + RESET + keep(16)
        self.assertEqual(self.run_code(body, 16), bits(b"AB"))
        self.assertEqual(self.save.read_bytes(), b"AB" + bytes(8190))
        self.assertEqual(self.run_code(RESET + keep(16), 16), bits(b"AB"))

    def test_protection_blocks_writes_and_still_advances(self):
        raw = bytes.fromhex("96 37") + bytes(8190)
        self.save.write_bytes(raw)
        before = self.save.stat().st_mtime_ns
        body = RESET + put(0xFF) + keep(8) + RESET + keep(8)
        self.assertEqual(self.run_code(body, 16, "--turbo-protect"), bits([0x37, 0x96]))
        self.assertEqual(self.save.read_bytes(), raw)
        self.assertEqual(self.save.stat().st_mtime_ns, before)

    def test_four_banks(self):
        expected = bytearray(32768)
        for bank in (4, 1, 3, 2):
            value = 0x50 + bank
            expected[8192 * (bank - 1)] = value
            got = self.run_code(RESET + put(value) + RESET + keep(8), 8, "--turbo-bank", bank)
            self.assertEqual(got, bits([value]))
            self.assertEqual(self.save.read_bytes(), bytes(expected))
        # Omission selects the first bank even with an existing 32 KiB file.
        self.assertEqual(self.run_code(RESET + keep(8), 8), bits([0x51]))

    def test_counter_wrap_does_not_select_the_next_bank(self):
        # X and Y both count from zero back to zero. 256 * 256 clocks.
        self.save.write_bytes(b"\xFF" * 32768)
        pulse = clock(0)
        loop = pulse + bytes([0xE8, 0xD0, 256 - len(pulse) - 3, 0xC8, 0xD0, 256 - len(pulse) - 6])
        body = RESET + b"\xA0\x00" + loop + clock(1) + RESET + keep(8)
        self.assertEqual(self.run_code(body, 8, "--turbo-bank", 3, cycles=1200000), bits([1]))
        want = b"\xFF" * 16384 + b"\x01" + bytes(8191) + b"\xFF" * 8192
        self.assertEqual(self.save.read_bytes(), want)

    def test_invalid_files_and_other_expansion_devices(self):
        self.rom.write_bytes(once(RESET))
        def reject(*args):
            result = ratnes("run", self.rom, "--cycles", 500, *args)
            self.assertNotEqual(result.returncode, 0, args)

        flags = ("--turbo-file", self.save)
        reject("--turbo-bank", 1)
        reject("--turbo-protect")
        reject(*flags, "--turbo-protect")
        self.assertFalse(self.save.exists())
        raw = bytes(8192)
        self.save.write_bytes(raw)
        for args in (("--turbo-bank", 0), ("--turbo-bank", 2), ("--turbo-bank", 5),
                     ("--keyboard", "none"), ("--device", "tablet"), ("--panel", "on"),
                     ("--save-ram", self.save), ("--save-key", self.save), ("--save-state", self.save)):
            reject(*flags, *args)
            self.assertEqual(self.save.read_bytes(), raw)
        for length in (0, 8191, 8193, 32767, 32769):
            self.save.write_bytes(bytes(length))
            reject(*flags)
            self.assertEqual(self.save.read_bytes(), bytes(length))
