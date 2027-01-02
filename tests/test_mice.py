"""Clock the serial mouse reports from a 6502. Keep the raw byte order
of the published protocols, including byte numbers and unused bits.
"""
import unittest

from harness import ratnes
from test_devices import P1, P2, latch, read, store, wait
import test_readers as readers


def packet(*values):
    return [(v >> i) & 1 for v in values for i in range(7, -1, -1)]


def yuxing(*words):
    # https://www.nesdev.org/wiki/Yuxing_Mouse#Response
    bits = []
    for word in words:
        bits.extend([1] + [bit ^ 1 for bit in packet(word)[1:]] + [0])
    return bits


class Mice(unittest.TestCase):
    setUp = readers.Readers.setUp
    sample = readers.Readers.sample

    def check(self, action, body, expected, pin=0, *args, cycles=24000):
        got = self.sample(action, body, len(expected), *args, cycles=cycles)
        self.assertEqual([(v >> pin) & 1 for v in got], expected, action)

    def test_snes_reports(self):
        # https://www.nesdev.org/wiki/Super_NES_Mouse
        body = latch() + read(P2, 34) + latch() + read(P2, 32)
        # Held left button. A second poll repeats the sign at zero.
        self.check("snes-mouse2:-5/10+L", body, packet(0, 0x41, 10, 0x85) + [1, 1]
                   + packet(0, 0x41, 0, 0x80))
        self.check("snes-mouse2:80/-64+R", body, packet(0, 0x81, 0xBF, 63) + [1, 1]
                   + packet(0, 0x81, 0x80, 0))

    def test_sensitivity(self):
        # High-strobe clocks for the opposite port must not change speed.
        for clocks, mode in ((0, 0), (1, 1), (2, 2), (3, 0)):
            seq = store(1) + read(P2) + read(P1, clocks) + store(0) + read(P1, 32)
            for count, medium, high in ((0, 0, 0), (1, 1, 1), (2, 2, 4), (3, 3, 9),
                                        (4, 8, 12), (5, 10, 20), (6, 12, 24),
                                        (7, 21, 28), (19, 21, 28)):
                with self.subTest(clocks=clocks, count=count):
                    v = (count, medium, high)[mode]
                    first = packet(0, 0xC1 | mode << 4, v | (128 if count else 0), v)
                    self.check(f"snes-mouse1:{count}/-{count}+L+R", seq, [0] * (clocks + 1) + first)

    def test_expansion_pair(self):
        # D0 and D1 use the same clocks and independent state.
        seq = store(1) + read(P1) + store(0) + read(P1, 32)
        got = self.sample("fc-mouse1:6/-7+L", seq, 33, "--device", "snes-mouse1@2:8/4+R")
        self.assertEqual([v & 1 for v in got], [0] + packet(0, 0x81, 4, 8))
        self.assertEqual([(v >> 1) & 1 for v in got], [0] + packet(0, 0x51, 0x95, 12))
        self.check("fc-mouse2:3/4", latch() + read(P2, 32), packet(0, 1, 4, 3),
                   1, "--console", "famicom")

    def test_subor_single_strobe(self):
        # https://www.nesdev.org/wiki/Subor_Mouse
        for action, values in (("1:1/-1+L", [0x89, 0, 0]), ("2:-1/1+R", [0x46, 0, 0]),
                               ("1:2/-127+L", [0xA9, 2, 127]), ("2:-77/0+R", [0x62, 77, 0]),
                               ("1@1:0/0+L+R", [0xE0, 0, 0]), ("2@1:1/-1", [0x29, 1, 1])):
            port = P1 if action[0] == "1" else P2
            self.check("subor-mouse" + action, latch() + read(port, 24), packet(*values))

    def test_winners_restrobes(self):
        # https://www.nesdev.org/wiki/Macro_Winners_Mouse
        read_byte = latch() + read(P2, 8)
        for name, short, large in (("macro", 0xB4, [0x71, 0x16, 0x0F]),
                                   ("mega", 0x8D, [0x5C, 0x25, 0x33])):
            self.check(name + "-mouse:-1/1+L", read_byte * 2, packet(short, 0x80))
            self.check(name + "-mouse:-21/3+R", read_byte * 4, packet(*large, 0x40))
        # X = 2, Y = -31. The second byte waits for a new strobe.
        self.check("macro-mouse:2/-31", read_byte + read(P2, 8) + read_byte * 2,
                   packet(0x0D, 0, 0x0A, 0x3F))

    def test_frame_between_bytes(self):
        # Motion arriving in frame one belongs to the next packet.
        read_byte = latch() + read(P2, 8)
        seq = read_byte + wait(32000) + read_byte * 4
        self.check("mega-mouse:17/-2+L,1=-1/1+R", seq, packet(0x96, 0x21, 0x32, 0x4D, 0x40),
                   cycles=40000)

    def test_motion_sums_between_polls(self):
        seq = wait(32000) + (latch() + read(P2, 24)) * 2
        self.check("subor-mouse2:-13/3+L,1=4/-7+R", seq, packet(0x6A, 9, 4, 0x40, 0, 0),
                   cycles=40000)

    def test_track(self):
        # https://www.nesdev.org/wiki/Hori_Track
        # A, Start and Left are the first, fourth and seventh bits.
        for switch, axes, flags in (("L/HI/1", 0x1C, 0x90), ("R/LO/2", 0x21, 0x60)):
            self.check("hori-track@" + switch + ":3/-2+A+START+LEFT",
                       (latch() + read(P1, 24)) * 2,
                       packet(0x92, axes, flags, 0x92, 0xFF, flags), 1, "--console", "famicom")
        self.check("hori-track:7/-8", latch() + read(P1, 24), packet(0, 0x78, 0x90), 1)

    def test_yuxing_clocks(self):
        # Low strobe reads zero. High strobe reads one inverted bit,
        # stable across multiple port reads. Y comes before X.
        for name, port, flags in (("1", P1, 0x6D), ("2@1", P2, 0x4D)):
            seq = (store(0) + read(port) + store(1) + read(port, 2)) * 27
            bits = yuxing(flags, 6, 61)  # -3, +70
            self.check("yuxing-mouse" + name + ":-3/70+L", seq, [v for b in bits for v in (0, b, b)])

    def test_yuxing_activity_and_drain(self):
        # OUT2 inhibits the serial clock. The 28th rising edge pops
        # the last stop bit, then a new sample sees no more motion.
        rise = store(0) + store(1) + read(P2)
        activity = store(4) + store(5) + read(P2)
        seq = activity + rise * 9 + activity + rise * 19 + rise * 27
        self.check("yuxing-mouse2:127/-127+R", seq,
                   [1] + yuxing(0x56) + [1] + yuxing(1, 63) + [0] + yuxing(0x50, 0, 0))
        self.check("yuxing-mouse2:1/0", activity + rise + activity + rise, [1, 1, 0, 0])

    def test_rejected(self):
        self.path.write_bytes(readers.once(b""))
        for device in ("snes-mouse1:1", "snes-mouse2:128/0", "fc-mouse1:0/-128",
                       "snes-mouse1@3", "hori-track@L/HI/3", "hori-track:0/0+L",
                       "subor-mouse1@2", "subor-mouse2:0/0+R+R", "mega-mouse@1",
                       "macro-mouse:5=5/5,1=1/1", "mega-mouse:0/0+A", "fc-mouse1:2//3",
                       "yuxing-mouse1@2", "yuxing-mouse2:0/128"):
            self.assertNotEqual(ratnes("run", self.path, "--device", device, "--cycles", 100).returncode,
                                0, device)
        for a, b in (("snes-mouse1", "snes1"), ("fc-mouse2", "pachinko"), ("snes-mouse2", "mega-mouse")):
            r = ratnes("run", self.path, "--device", a, "--device", b, "--cycles", 100)
            self.assertNotEqual(r.returncode, 0, (a, b))
