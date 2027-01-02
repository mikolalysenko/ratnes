"""Expansion keyboard matrix scans with actual OUT transitions and CPU reads."""
import unittest

from harness import ratnes
from test_devices import P1, P2, read, store, wait
import test_readers as readers


def subor(rows=13):
    return store(5) + (store(4) + read(P2) + store(6) + read(P2)) * rows


def piano():
    # Read both columns on each row. Reset and count are independent.
    return store(2) + store(0) + read(P2, 2) + (store(1) + store(0) + read(P2, 2)) * 8


class Keys(unittest.TestCase):
    setUp = readers.Readers.setUp
    sample = readers.Readers.sample

    def scan(self, keys, body, size, *options, cycles=2000):
        return [v & 0x1E for v in self.sample(keys, body, size, *options, cycles=cycles)]

    def test_doremikko_keys(self):
        # The key numbers as laid out at https://www.nesdev.org/wiki/Doremikko_Keyboard
        columns = [(), (1, 2), (3, 4, 5, 6), (7, 8), (9, 10, 11, 12), (13, 14),
                   (15, 16, 17, 18), (19, 20), (21, 22, 23, 24), (25, 26),
                   (27, 28, 29, 30), (31, 32), (33, 34, 35, 36), (), (), (), (), (1, 2)]
        for key in range(1, 37):
            with self.subTest(key=key):
                expected = [(2 << keys.index(key)) if key in keys else 0 for keys in columns]
                self.assertEqual(self.scan(f"doremikko:{key}", piano(), 18), expected)

    def test_piano_rollover_and_both_edges(self):
        # No extra keys can be connected by a chord across rows.
        seq = store(2) + store(0) + read(P2) + read(P1) + read(P2) + store(1) + read(P2, 2)
        seq += store(0) + read(P2) + store(2) + read(P2, 2)
        for console in ("nes-001", "famicom"):
            for edge, one, two in (("rise", 0x12, 6), ("fall", 0, 2)):
                action = "doremikko@" + edge + ":1+3+6+7+8+9"
                got = self.scan(action, seq, 8, "--console", console)
                self.assertEqual(got, [0, 0, 2, one, two, 0x12, 0, 2], (edge, console))

    def test_piano_full_chord_and_release(self):
        action = "doremikko:" + "+".join(map(str, range(1, 37))) + ",1=none"
        got = self.scan(action, piano() + wait(32000) + piano(), 36, cycles=40000)
        self.assertEqual(got, [0, 6] + [30, 6] * 5 + [30, 0, 0, 0, 0, 6] + [0] * 18)

    def test_subor_rows(self):
        # A representative switch on each side of each row, plus
        # the extended marker, duplicated keypad and space contacts.
        keys = ("subor:4+5+END+F1+PGDN+HOME+I+O+ENTER+DOWN+Q+1+K+U+SLASH+EQUAL+"
                "SPACE+F3+KP4+KP6+KP8+KPENTER+F12+KPMUL+NUMLOCK+PAUSE+KP0")
        want = [1, 4, 8, 1, 4, 8, 2, 2, 2, 8, 1, 4, 4, 2, 8, 4, 8, 1,
                15, 1, 2, 9, 4, 8, 14, 8, 1, 4]
        got = self.scan(keys, subor(14), 28)
        self.assertEqual(got, [30 ^ (v << 1) for v in want])

    def test_subor_detection_and_reset(self):
        seq = subor(10) + store(0) + read(P2) + store(5) + read(P2, 2)
        for kind, detect in (("subor", 28), ("subor@plain", 30)):
            values = self.scan(kind + ":C", seq, 23)
            self.assertEqual(values, [14] + [30] * 18 + [detect, 30, 14, 14])

    def test_subor_and_mouse(self):
        # The keyboard and mouse share OUT0, but the keyboard occupies
        # only D1..D4. The mouse on D0 sees the same strobe.
        seq = store(5) + store(4) + read(P2, 8)
        got = self.sample("subor:G+F", seq, 8, "--device", "subor-mouse2:1/0+L")
        self.assertEqual([v & 31 for v in got], [19] + [18] * 6 + [19])

    def test_invalid(self):
        self.path.write_bytes(readers.once(b""))
        for text in ("doremikko:0", "doremikko:37", "doremikko:1+1", "doremikko:B",
                     "subor:1+A+1", "subor:-", "subor:2=A,2=none", "subor@unknown", "subor:KP10"):
            r = ratnes("run", self.path, "--device", text, "--cycles", 100)
            self.assertNotEqual(r.returncode, 0, text)
