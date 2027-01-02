"""Read the pins with a synthetic NROM, including the bits past the last switch.

The expected bytes below are transcriptions of the NESdev report tables linked
in each test. A low input leaves the high three bits of the address on the bus.
"""
import os
import re
import tempfile
import unittest

from harness import ines, ratnes

P1, P2 = 0x16, 0x17


def store(value):
    return bytes([0xA9, value, 0x8D, P1, 0x40])  # LDA #value, STA $4016


def wait(n):
    return b"\xEA" * (n // 2)


def latch(row=0):
    return store(row * 2 + 1) + store(row * 2)


def read(port, count=1):
    # LDA $4016/$4017, STA $0300,X, INX. Save even the bits that the
    # controller does not drive, to test it together with other devices.
    return bytes([0xAD, port, 0x40, 0x9D, 0, 3, 0xE8]) * count


def rom(body):
    code = b"\x78\xD8\xA2\x00" + body + b"\x4C\x02\x80"  # SEI, CLD, LDX #0, body, JMP $8002
    prg = bytearray(code.ljust(32768, b"\xEA"))
    prg[-6:] = b"\x00\x80" * 3
    return ines(bytes(prg))


def bits(value, n, pin=2):
    return [pin if value & (1 << i) else 0 for i in range(n)]


class Devices(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = os.path.join(folder.name, "reader.nes")

    def run_reader(self, program, n, *args, frames=None):
        with open(self.path, "wb") as out:
            out.write(rom(program))
        limit = ("--cycles", 5000) if frames is None else ("--frames", frames)
        peek = ",".join("%04X" % (0x300 + i) for i in range(n))
        return ratnes("run", self.path, *limit, "--peek", peek, *args)

    def check(self, program, want, *devices, mask=0xFF, options=(), frames=None):
        args = [arg for text in devices for arg in ("--device", text)]
        result = self.run_reader(program, len(want), *args, *options, frames=frames)
        self.assertEqual(result.returncode, 0, result.stderr)
        found = dict(re.findall(r"([0-9A-F]{4})[:=] ?\$?([0-9A-F]{2})", result.stdout.decode()))
        got = [int(found["%04X" % (0x300 + i)], 16) & mask for i in range(len(want))]
        self.assertEqual(got, [(0x40 | v) & mask for v in want], devices)

    def test_bandai_combines_two_independent_reports(self):
        # https://www.nesdev.org/wiki/Bandai_Hyper_Shot
        # OUT1 and OUT2 drive the vibration unit and speaker. They
        # must not alter either the embedded pad or the trigger line.
        for outputs in range(4):
            with self.subTest(outputs=outputs):
                body = store(2 * outputs + 1) + read(P1, 2) + store(2 * outputs)
                body += (read(P1) + read(P2)) * 10
                want = [0, 0] + [v for bit in bits(0xCA, 8) + [2, 2] for v in (bit, 24)]
                self.check(body, want, "bandai-shot:away+TRIGGER+B+START+LEFT+RIGHT",
                           mask=0x1E, options=("--console", "famicom"))
        self.check(latch() + read(P1, 8) + read(P2), [0] * 8 + [24],
                   "bandai-shot:away+TRIGGER", mask=0x1E)

    def test_bandai_aim_validation(self):
        for script in ("away+A", "away+TRIGGER+TRIGGER", "256/12", "1/240",
                       "away+LEFT,0=10/10", "B", "12/10+"):
            r = self.run_reader(b"", 1, "--device", "bandai-shot:" + script)
            self.assertNotEqual(r.returncode, 0, script)
        r = self.run_reader(b"", 1, "--device", "bandai-shot", "--zapper", "expansion:away")
        self.assertNotEqual(r.returncode, 0)

    def test_power_pad_each_contact_both_streams(self):
        # https://www.nesdev.org/wiki/Power_Pad
        for key in range(1, 13):
            with self.subTest(key=key):
                d3 = [8 * (k == key) for k in (2, 1, 5, 9, 6, 10, 11, 7)]
                d4 = [16 * (k == key) for k in (4, 3, 12, 8)] + [16] * 4
                want = [a | b for a, b in zip(d3, d4)] + [24, 24]
                self.check(latch() + read(P2, 10), want, "power-pad2:%d" % key)

    def test_independent_ports_and_continuous_load(self):
        # A strobe held high exposes the same live contacts on every read.
        body = store(1) + read(P1, 3) + read(P2, 2) + store(0)
        body += read(P1, 2) + read(P2, 3) + read(P1, 2) + latch() + read(P2)
        want = [24, 24, 24, 0, 0, 24, 0, 0, 8, 16, 0, 8, 0]
        self.check(body, want, "power-pad1:2+4+9", "power-pad2:1+12")

    def test_rmw_pulse_can_disappear(self):
        # Shift out the two controllers so that each next bit is 1.
        # DEC $4016 now reads $41 and writes $41 followed by $40.
        # See the two INCs in tools/hwtests/portpins.h for the OUT timing.
        # https://www.nesdev.org/wiki/Controller_reading
        body = latch() + bytes.fromhex("AD 16 40") * 8 + bytes.fromhex("AD 17 40") * 16
        body += bytes.fromhex("CE 16 40") + read(P2, 2)
        # Stop here. Looping the program would change its parity.
        body += b"\x4C" + (0x8004 + len(body)).to_bytes(2, "little")
        # Write cycles 125 and 126, counting from zero. Only a GET
        # first write reaches the pins, loading both released buttons.
        for phase, expected in (("0", [0, 0]), ("1", [1, 1])):
            self.check(body, expected, "snes2", mask=1, options=("--power-on-get-first", phase))

    def test_family_trainer_row_selects_and_rollover(self):
        # https://www.nesdev.org/wiki/Power_Pad#Family_Trainer_Mat
        body = b"".join(store(i) + wait(120) + read(P2) for i in range(8))
        # Side B: upper row 1 and 4, middle 6, lower 11. The selected
        # rows pull D4..1 low in the order left to right.
        for name in ("family-trainer", "tap-tap"):
            self.check(body, [0, 4, 8, 12, 18, 22, 26, 30], name + ":1+4+6+11",
                       options=("--console", "famicom"))
        self.check(body, [30] * 8, "family-trainer")

    def test_hyper_shot_individual_enables(self):
        # https://www.nesdev.org/wiki/Konami_Hyper_Shot
        body = b"".join(store(i) + read(P2) for i in range(8))
        self.check(body, [18, 18, 16, 16, 2, 2, 0, 0], "hyper-shot:RUN1+JUMP2")
        self.check(body, [12, 12, 8, 8, 4, 4, 0, 0], "hyper-shot:JUMP1+RUN2")

    def test_exciting_boxing_banks(self):
        # https://www.nesdev.org/wiki/Exciting_Boxing_Punching_Bag
        # Without a new strobe the ordinary pad shifts in ones on D0.
        self.check(latch() + read(P2, 10), [30] * 8 + [31, 31], "boxing")
        body = latch() + read(P2) + store(2) + read(P2)
        self.check(body, [30, 30], "boxing")
        self.check(body, [24, 6], "boxing:LHOOK+RIGHT+RJAB+STRAIGHT")
        self.check(body, [6, 24], "boxing:LEFT+RHOOK+LJAB+BODY")

    def test_jissen_mahjong_rows_and_end_bit(self):
        # https://www.nesdev.org/wiki/Jissen_Mahjong_controller
        body = b"".join(latch(row) + read(P2, 10) for row in range(4))
        # Row zero joins both letter rows. Row one starts with two
        # unwired positions. The action row starts with one.
        want = []
        for value in (0xB5, 0x24, 0x91, 0x4A):
            want.extend(bits(value, 8) + [2, 2])
        self.check(body, want, "mahjong:N+K+H+D+A+RON+CHII+START", mask=2)

    def test_mahjong_connected_columns(self):
        # https://www.nesdev.org/wiki/Jissen_Mahjong_controller
        # N and F share column 2. Grounding N also grounds H through F,
        # even though there is no physical key at (row 1, column 0).
        body = b"".join(latch(row) + read(P2, 8) for row in range(4))
        self.check(body, bits(5, 8) * 3 + [0] * 8, "mahjong:N+F+H", mask=2)
        # In the other direction a path runs from N to RIICHI and SELECT
        # in the third row and from there to A and H in the second row.
        self.check(body, bits(0x85, 8) * 4, "mahjong:N+RIICHI+SELECT+A+H", mask=2)

    def test_party_tap_and_detection(self):
        # https://www.nesdev.org/wiki/Partytap
        body = store(1) + wait(500) + store(0) + (wait(500) + read(P2)) * 3
        self.check(body, [0, 0, 20], "party-tap")
        self.check(body, [4, 24, 20], "party-tap:1+5+6")
        self.check(body, [24, 4, 20], "party-tap:2+3+4")

    def test_top_rider_game_sequence(self):
        # https://www.nesdev.org/wiki/Top_Rider_Bike
        body = store(3) + wait(60) + store(1) + wait(12) + store(0) + read(P2, 8)
        self.check(body, [16] + [0] * 7, "top-rider")
        self.check(body, [24, 16, 0, 16, 0, 16, 24, 16],
                   "top-rider:TURBO+TILT-R+RIGHT+BRAKE+HIGH+START+WHEELIE")
        self.check(body, [16, 0, 16, 0, 24, 0, 0, 8], "top-rider:FAST+TILT-L+LEFT+SELECT")
        self.check(body, [16, 0, 0, 0, 0, 8, 0, 0], "top-rider:SLOW")

    def test_network_keypad_alongside_standard_pad(self):
        # https://www.nesdev.org/wiki/Famicom_Network_Controller
        want = bits(0xBF_FFFF, 24) + [2]
        for i in range(8, 25):
            want[i] |= 1  # Standard controller stays connected on D0.
        self.check(latch() + read(P1, 25), want,
                   "network:A+B+SELECT+START+UP+DOWN+LEFT+RIGHT+0+1+2+3+4+5+6+7+8+9+*+#+.+C+END")
        self.check(latch() + read(P1, 24), bits(0x953409, 24),
                   "network:A+START+2+4+5+8+*+.+END", mask=2)

    def test_snes_and_virtual_boy_ids(self):
        # https://www.nesdev.org/wiki/SNES_controller
        # https://www.nesdev.org/wiki/Virtual_Boy_controller
        body = latch() + read(P1, 18) + read(P2, 18)
        self.check(body, bits(0x30FFF, 18, 1) + bits(0x34000, 18, 1),
                   "snes1:B+Y+SELECT+START+UP+DOWN+LEFT+RIGHT+A+X+L+R", "vb2")
        self.check(body, bits(0x3EA43, 18, 1) + bits(0x30941, 18, 1),
                   "vb1:R-DOWN+R-LEFT+LEFT+R-UP+R+A+LOW", "snes2:B+LEFT+A+R")

    def test_port_test_two_taps(self):
        # https://www.nesdev.org/wiki/Port_test_controller
        one = [24, 0] * 3 + [24, 8, 24, 24]
        two = [0, 24] * 3 + [0, 16, 0, 0]
        self.check(latch() + read(P1, 10) + read(P2, 10), one + two, "port-test", mask=24)

    def test_script_changes_and_release(self):
        body = latch() + read(P2, 3)
        for n, keys in enumerate(([0, 0, 0], [8, 0, 0], [8, 0, 0], [0, 8, 16], [0, 0, 0])):
            self.check(body, keys, "power-pad2:1=2,3=1+12,4=none", frames=n + 1)

    def test_bad_device_options(self):
        for text in ("", "missing", "snes1:", "power-pad2:0", "tap-tap:13", "boxing:-",
                     "top-rider:FAST+SLOW", "mahjong:A+A", "network:END+", "port-test:A",
                     "vb2:1=A,0=B", "network:0=none,0=A", "hyper-shot:RUN3"):
            with self.subTest(text=text):
                r = self.run_reader(read(P1), 1, "--device", text)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(b"--device", r.stderr)

    def test_socket_conflicts(self):
        for dev, other in (("mahjong", ("--device", "family-trainer")),
                           ("network", ("--keyboard", "none")),
                           ("snes1", ("--device", "port-test")),
                           ("vb2", ("--device", "power-pad2")),
                           ("power-pad1", ("--console", "famicom")),
                           ("snes2", ("--empty-port", "2"))):
            with self.subTest(dev=dev, other=other):
                r = self.run_reader(read(P1), 1, "--device", dev, *other)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(b"--device", r.stderr)
