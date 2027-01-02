"""Bit-bang both directions of the Miracle cable from a synthetic NROM.

https://www.nesdev.org/wiki/Miracle_Piano
https://problemkaputt.de/everynes.htm#controllerspianomiraclepianocontrollerport
"""
import unittest

from harness import ratnes
from test_devices import P1, P2, read, store, wait
import test_readers as readers


def delay(cycles):
    return (b"\x24\x00" + wait(cycles - 3)) if cycles % 2 else wait(cycles)


def poll(n=9, width=12):
    # Reads 18 cycles apart, with six cycles after the short strobe.
    return store(1) + delay(width - 6) + store(0) + delay(6) + (read(P1) + delay(7)) * n


def send(data, width=79):
    out = bytearray()
    for byte in data:
        out += store(1) + delay(width - 6)
        for i in reversed(range(8)):
            # STA, LDA $4016, three NOPs and LDA immediate place the
            # writes sixteen CPU cycles apart. OUT1 and OUT2 also move.
            out += store((byte >> i) & 7) + bytes.fromhex("AD 16 40") + delay(6)
        out += store(0) + delay(22)
    return bytes(out)


def packet(data):
    return [bit for v in data for bit in [1] + [1 ^ (v >> i & 1) for i in reversed(range(8))]]


class Piano(unittest.TestCase):
    setUp = readers.Readers.setUp
    sample = readers.Readers.sample

    def check(self, accessory, code, want, *options, cycles=24000):
        got = self.sample(accessory, code, len(want), *options, cycles=cycles)
        self.assertEqual([v & 1 for v in got], want)

    def test_receive_all_bytes_then_idle(self):
        for i in range(0, 256, 16):
            data = bytes(range(i, i + 16))
            with self.subTest(i=i):
                self.check("miracle:" + data.hex(), poll() * 16 + poll(1), packet(data) + [0])

    def test_transmit_all_bytes_in_both_timing_reports(self):
        capture = self.path.with_suffix(".bin")
        for width in (66, 79):
            for i in range(0, 256, 64):
                data = bytes(range(i, i + 64))
                with self.subTest(width=width, i=i):
                    self.check("miracle", send(data, width) + poll(1), [0],
                               "--miracle-out", capture)
                    self.assertEqual(capture.read_bytes(), data)

    def test_short_and_long_boundary_and_trailing_bits(self):
        capture = self.path.with_suffix(".bin")
        # A first data bit of one does not lower OUT0 at the boundary.
        for first in (0, 1):
            for value in (0x40, 0xC0):
                body = poll(11, 38) + send([value], 40) + poll(2)
                self.check("miracle@1/0/40/1:A5", body, packet([0xA5]) + [1, 1, 0, 1],
                           "--power-on-get-first", first, "--miracle-out", capture)
                self.assertEqual(capture.read_bytes(), bytes([value]))

    def test_partial_poll_keeps_byte_and_does_not_advance_other_socket(self):
        # OUT0 latches both controllers. Reading the other socket during
        # a byte leaves all eight data bits of this one in place.
        data = packet([0xB6])
        code = poll(3) + poll(1) + read(P2, 4) + read(P1, 8) + poll(1)
        self.check("miracle:B6", code, data[:3] + [1, 1, 0, 0, 1] + data[1:] + [0],
                   "--device", "snes2:B+START")

    def test_manufacturer_reply_queues_behind_keyboard_data(self):
        # Inject a MIDI timing clock inside the System Exclusive block.
        request = bytes.fromhex("F0 00 00 42 F8 01 04 F7")
        reply = bytes.fromhex("90 3C 7F F0 00 00 42 01 05 02 09 F7")
        capture = self.path.with_suffix(".bin")
        self.check("miracle@2/9:903C7F", send(request) + poll() * len(reply) + poll(1),
                   packet(reply) + [0], "--miracle-out", capture)
        self.assertEqual(capture.read_bytes(), request)

    def test_no_reply_to_other_manufacturer_or_incomplete_packet(self):
        request = bytes.fromhex("F0 00 00 41 01 04 F7 F0 00 00 42 01 04")
        self.check("miracle", send(request) + poll(1), [0])

    def test_byte_arrives_in_the_next_frame(self):
        # Two nested loops span 35,900 CPU cycles. Keep X, the result
        # cursor, intact by using Y and a zero-page byte as counters.
        pause = bytes.fromhex("A9 1C 85 01 A0 FF 88 D0 FD C6 01 D0 F7")
        self.check("miracle:1=80", poll(1) + pause + poll(), [0] + packet([128]), cycles=40000)

    def test_console_wiring_and_regions(self):
        for region in ("ntsc", "pal", "dendy"):
            self.check("miracle:9092", poll() * 2, packet([144, 146]), "--region", region)
        self.check("miracle:B0", poll(), packet([176]), "--console", "nes-101")

    def test_invalid_configuration_or_port_collision(self):
        self.path.write_bytes(readers.once(poll(1)))
        capture = self.path.with_suffix(".bin")
        for name in ("miracle:9", "miracle:", "miracle:07,0=12", "miracle:é",
                     "miracle@2", "miracle@0/0", "miracle@1/100", "miracle@2/3/0",
                     "miracle@1/2/65536", "miracle@1/0/42/2"):
            with self.subTest(name=name):
                r = ratnes("run", self.path, "--device", name, "--cycles", 100)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(b"--device", r.stderr)
        for args in (("--miracle-out", capture), ("--device", "miracle", "--device", "snes1"),
                     ("--device", "miracle", "--miracle-out", self.path),
                     ("--device", "miracle", "--console", "famicom")):
            r = ratnes("run", self.path, "--cycles", 100, *args)
            self.assertNotEqual(r.returncode, 0)
        self.assertFalse(capture.exists())
        self.assertEqual(self.path.read_bytes(), readers.once(poll(1)))
