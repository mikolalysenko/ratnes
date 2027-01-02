"""Read the tablet's handshake and the dial's two separate latches in 6502 code."""
import re
import tempfile
import unittest
from pathlib import Path

from harness import ines, ratnes
from test_devices import P1, P2, latch, read, store, wait


def once(body):
    # SEI, CLD, LDX #0. A marker distinguishes a zero from a hung poll.
    code = b"\x78\xD8\xA2\x00" + body + bytes.fromhex("A9 59 8D FE 02")
    code += b"\x4C" + (0x8000 + len(code)).to_bytes(2, "little")
    assert len(code) < 32762
    return ines(code.ljust(32762, b"\xEA") + b"\x00\x80" * 3)


def poll(value):
    # A=$04, BIT $4017. After $01 loop while zero, after $03 while nonzero.
    # https://github.com/zorchenhimer/keytest/blob/master/tablet.asm
    # https://github.com/pinobatch/little-things-nes/blob/master/oekakids/src/main.s
    return store(value) + bytes.fromhex("A9 04 2C 17 40") + bytes([0xF0 if value == 1 else 0xD0, 0xFB])


def tablet():
    return store(0) + (poll(1) + poll(3) + read(P2, 2)) * 18


def report(dial, pad=0):
    # https://www.nesdev.org/wiki/Coconuts_Pachinko#Output_($4016_read)
    return [(pad >> i) & 1 for i in range(8)] + [1] + [1 ^ (dial >> i & 1) for i in reversed(range(7))] + [1, 1]


class Readers(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "sensor.nes"

    def sample(self, device, body, count, *options, cycles=24000):
        self.path.write_bytes(once(body))
        where = [("%04X" % (0x300 + i)).encode() for i in range(count)] + [b"02FE"]
        r = ratnes("run", self.path, "--device", device, "--cycles", cycles,
                   "--peek", b",".join(where).decode(), *options)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = dict(re.findall(rb"peek ([0-9A-F]{4})=([0-9A-F]{2})", r.stdout))
        self.assertEqual(got[b"02FE"], b"59", "the 6502 did not finish the read")
        return [int(got[a], 16) for a in where[:-1]]

    def test_polled_tablet(self):
        # https://www.nesdev.org/wiki/Oeka_Kids_tablet
        for config, word in (("none", 0), ("CLICK", 1), ("0/0", 2), ("239/255+CLICK", 0x3BFFF),
                             ("128/1", 0x20006), ("51/202+CLICK", 0x0CF2B)):
            with self.subTest(config=config):
                got = self.sample("tablet:" + config, tablet(), 36, "--console", "famicom")
                # Reading each bit twice must give the same inverted level.
                bits = [8 if x == "0" else 0 for x in f"{word:018b}" for _ in range(2)]
                self.assertEqual([v & 12 for v in got], bits)

    def test_delayed_acknowledgement_and_reload(self):
        # X=$40 starts with a zero then a one. Repeated $03 and changes
        # on OUT2 must not advance the report. OUT0 low resamples it.
        def edge(value):
            return store(value) + read(P2) + wait(300) + read(P2)

        body = store(0) + read(P2) + edge(1) + edge(3) + edge(3) + edge(7)
        body += edge(1) + edge(3) + store(0) + read(P2) + poll(1) + poll(3) + read(P2)
        for phase in ("0", "1"):
            got = self.sample("tablet:64/16", body, 15, "--power-on-get-first", phase)
            self.assertEqual([b & 12 for b in got], [0, 0, 4, 4, 8, 8, 8, 8, 8, 8, 4, 4, 0, 0, 8])

    def test_independent_waits(self):
        body = store(0)
        for value in (1, 3, 1):
            body += store(value) + wait(44) + read(P2) + wait(200) + read(P2)
        for times, expected in (("80/0/0", [0, 4, 8, 8, 4, 4]), ("0/80/0", [4, 4, 8, 8, 8, 4]),
                                ("0/0/80", [4, 4, 4, 8, 4, 4])):
            got = self.sample("tablet@" + times + ":0/1", body, 6)
            self.assertEqual([b & 12 for b in got], expected)

    def test_dial_serial_order_and_tail(self):
        for pos in (3, 4, 15, 32, 65, 99, 116, 127):
            with self.subTest(pos=pos):
                got = self.sample(f"pachinko:{pos}+A+START+LEFT", wait(12000) + latch() + read(P1, 18),
                                  18, "--console", "famicom")
                self.assertEqual([(v >> 1) & 1 for v in got], report(pos, 0x49))

    def test_dial_conversion_in_the_middle_of_a_report(self):
        # The 20 kHz ramp reaches 3 about 269 NTSC cycles after power.
        # Reading the dial portion later still gives the old conversion.
        take = latch() + read(P1, 18)
        got = self.sample("pachinko@20000/0/2:3", wait(180) + take + take, 36)
        self.assertEqual([(v >> 1) & 1 for v in got], report(2) + report(3))

    def test_dial_clock_is_independent_of_the_cpu_and_strobe(self):
        # At 20 kHz the counter reaches 100 at 8314 PAL cycles or 8949
        # NTSC cycles. Strobing at intervals must not restart the ramp.
        take = latch() + read(P1, 18)
        body = latch() * 20 + wait(8300) + take + wait(900) + take
        for region, first in (("pal", 100), ("ntsc", 0), ("dendy", 0)):
            got = self.sample("pachinko:100", body, 36, "--region", region)
            self.assertEqual([(v >> 1) & 1 for v in got], report(first) + report(100))

    def test_dial_dead_zone_retains_last_value(self):
        take = latch() + read(P1, 18)
        body = wait(15000) + take + wait(30000) + take
        for position in range(3):
            got = self.sample(f"pachinko:6+B,1={position}", body, 36, cycles=50000)
            self.assertEqual([(v >> 1) & 1 for v in got], report(6, 2) + report(6))

    def test_start_count_and_wrap(self):
        take = latch() + read(P1, 18)
        body = wait(440) + take + wait(500) + take
        got = self.sample("pachinko@20000/124/1:3", body, 36)
        self.assertEqual([(v >> 1) & 1 for v in got], report(1) + report(3))

    def test_bad_positions_timings_and_socket_conflicts(self):
        self.path.write_bytes(once(b""))
        for name in ("tablet:240/12", "tablet:0/256", "tablet:0/1+click", "tablet:-1/0",
                     "tablet@0/1:3/4", "tablet@1/2/65536", "tablet:1=none,1=CLICK",
                     "pachinko:128", "pachinko:23+A+A", "pachinko:00+L", "pachinko@0/0/0",
                     "pachinko@1/128/0", "pachinko@1/1/128", "pachinko:5,4=3,1=0"):
            r = ratnes("run", self.path, "--cycles", 1, "--device", name)
            self.assertNotEqual(r.returncode, 0, name)
        for name in ("tablet", "pachinko", "mahjong"):
            r = ratnes("run", self.path, "--cycles", 1, "--device", "tablet", "--device", name)
            self.assertNotEqual(r.returncode, 0, name)
