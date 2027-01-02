"""Light guns, plugged in with `--zapper` or by a movie.

What a program must see is what https://www.nesdev.org/wiki/Zapper says; how long the light stays on is
measured on a console, https://forums.nesdev.org/viewtopic.php?p=127780#p127780
"""
import hashlib
import os
import re
import tempfile
import unittest

from harness import ines, ratnes

# Lines for which the light stayed on with the gun close to the screen of one console, for the test pattern's hues
# and brightnesses in Zap Ruder. "B 5+: HT= 26" stands for 5 to 8 here.
MEASURED = {
    0: {0: 0, 1: 17, 2: 23, 3: 24, 4: 25, 5: 26, 6: 26, 7: 26, 8: 26},
    2: {0: 0, 1: 10, 2: 20, 3: 22, 4: 24, 5: 25, 6: 26, 7: 26, 8: 26},
    6: {0: 0, 1: 0, 2: 0, 3: 13, 4: 20, 5: 23, 6: 24, 7: 25, 8: 26},
    8: {0: 0, 1: 0, 2: 0, 3: 15, 4: 22, 5: 24, 6: 25, 7: 25, 8: 26},
    10: {0: 0, 1: 0, 2: 0, 3: 18, 4: 22, 5: 24, 6: 25, 7: 26, 8: 26},
}
# "Heavy fluctuation" there.
RESTLESS = {(2, 1), (6, 3), (8, 3)}


def pattern(hue, bright):
    """The two colours that Zap Ruder's `testpatterns.s` mixes for a hue and a brightness."""
    first = (bright << 3 & 0xF0) | hue
    if bright == 0:
        return 0x0F, 0x0F
    if first & 0xF0 == 0x40:
        first = 0x30
    return first, ((bright - 1) << 3 & 0xF0) | hue


def lda_sta(value, address):
    return bytes([0xA9, value, 0x8D, address & 0xFF, address >> 8])


def program(first, second, port=1, once=True):
    """A screen of two colours in a chequerboard. The NMI handler reads the port once a line, from line 241 on, 256
    times into $0300-$03FF: 114 cycles a round."""
    body = bytes([0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0x2C, 0x02, 0x20])
    for _ in range(2):
        body += bytes([0x2C, 0x02, 0x20, 0x10, 0xFB])
    body += lda_sta(0x3F, 0x2006) + lda_sta(0x00, 0x2006)
    for colour in (0x0F, first, second, 0x0F):
        body += lda_sta(colour, 0x2007)
    body += lda_sta(0x20, 0x2006) + lda_sta(0x00, 0x2006)
    # 1,024 zeros: tile 0 everywhere, palette 0.
    body += bytes([0xA9, 0, 0xA2, 0, 0xA0, 4, 0x8D, 0x07, 0x20, 0xCA, 0xD0, 0xFA, 0x88, 0xD0, 0xF7])
    body += lda_sta(0, 0x2005) + lda_sta(0, 0x2005)
    body += bytes([0x2C, 0x02, 0x20, 0x10, 0xFB]) + lda_sta(0x0A, 0x2001) + lda_sta(0x80, 0x2000)
    body += bytes([0x4C, (0x8000 + len(body)) & 0xFF, 0x80 + (len(body) >> 8)])
    handler = bytes([0xA2, 0x00])
    loop = bytes([0xAD, 0x16 + port, 0x40, 0x9D, 0x00, 0x03, 0xA0, 19, 0x88, 0xD0, 0xFD, 0xEA, 0xEA, 0xE8])
    handler += loop + bytes([0xD0, (-(len(loop) + 2)) & 0xFF, 0x40])
    prg = bytearray(b"\xEA" * 32768)
    prg[: len(body)] = body
    prg[0x1000 : 0x1000 + len(handler)] = handler
    prg[0x7FFA:0x8000] = bytes([0x00, 0x90, 0x00, 0x80, 0x00, 0x80])
    chequers = bytes([0xAA, 0x55] * 4 + [0x55, 0xAA] * 4)
    return ines(bytes(prg), chequers)


class Zapper(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def save(self, name, data):
        path = os.path.join(self.folder, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def samples(self, rom, *args, frames=8):
        """The port once a line, from line 241 of a frame on."""
        peek = ",".join("%04X" % (0x300 + i) for i in range(256))
        res = ratnes("run", rom, "--frames", frames, "--peek", peek, *args)
        self.assertEqual(res.returncode, 0, res.stderr)
        found = dict(re.findall(r"([0-9A-F]{4})[:=] ?\$?([0-9A-F]{2})", res.stdout.decode()))
        return [int(found["%04X" % (0x300 + i)], 16) for i in range(256)]

    def lit(self, samples):
        """The rounds in which the gun saw light: D3 is low then."""
        return [i for i, byte in enumerate(samples) if not byte & 0x08]

    def test_the_light_lasts_as_long_as_measured(self):
        for hue, rows in MEASURED.items():
            for bright, lines in rows.items():
                with self.subTest(hue=hue, bright=bright):
                    rom = self.save("t.nes", program(*pattern(hue, bright)))
                    lit = self.lit(self.samples(rom, "--zapper", "2:128/120"))
                    self.assertAlmostEqual(len(lit), lines, delta=7 if (hue, bright) in RESTLESS else 1)
                    if lit:
                        self.assertEqual(lit, list(range(lit[0], lit[-1] + 1)))

    def test_white_shows_within_the_spot(self):
        # Line 120 comes 141 lines after 241. The light comes on near the spot's upper edge, "on after 3 lines".
        rom = self.save("t.nes", program(0x30, 0x30))
        lit = self.lit(self.samples(rom, "--zapper", "2:128/120"))
        self.assertIn(lit[0], range(141 - 8, 141 - 4))
        lower = self.lit(self.samples(rom, "--zapper", "2:128/150"))
        self.assertEqual([a + 30 for a in lit], lower)

    def test_no_light_from_black_or_beside_the_screen(self):
        black = self.save("b.nes", program(0x0F, 0x0F))
        white = self.save("w.nes", program(0x30, 0x30))
        self.assertEqual(self.lit(self.samples(black, "--zapper", "2:128/120")), [])
        self.assertEqual(self.lit(self.samples(white, "--zapper", "2:away")), [])

    def test_the_trigger_is_high_until_the_gun_goes_off(self):
        # https://www.nesdev.org/wiki/Zapper#Output_($4016/$4017_read): D4 is 0 with the trigger released or fully
        # pulled and 1 while it is half-pulled, for about 100 ms after a pull.
        rom = self.save("t.nes", program(0x0F, 0x0F))
        for frames, high in ((10, 0), (12, 1), (14, 1), (18, 0), (24, 0)):
            with self.subTest(frames=frames):
                got = self.samples(rom, "--zapper", "2:away,10=away+,30=away", frames=frames)
                self.assertEqual({byte >> 4 & 1 for byte in got}, {high})

    def test_bandai_continuous_fire(self):
        # https://www.nesdev.org/wiki/Bandai_Hyper_Shot
        # A fully held switch is still high after the time that a
        # regular Zapper's capacitor takes to discharge.
        rom = self.save("bandai.nes", program(0x30, 0x30))
        options = ("--device", "bandai-shot:128/120+TRIGGER,10=away,15=away+TRIGGER,16=away")
        for frames, high, lines in ((8, 1, 26), (12, 0, 0), (18, 0, 0)):
            with self.subTest(frames=frames):
                got = self.samples(rom, *options, frames=frames)
                self.assertEqual({byte >> 4 & 1 for byte in got}, {high})
                self.assertEqual(len(self.lit(got)), lines)

    def test_each_socket(self):
        for socket, port in (("1", 0), ("2", 1), ("expansion", 1)):
            with self.subTest(socket=socket):
                rom = self.save("t.nes", program(0x30, 0x30, port=port))
                got = self.samples(rom, "--zapper", socket + ":128/120")
                self.assertEqual(len(self.lit(got)), 26)
                # The gun leaves D0 unconnected; beside a controller, a register that was never strobed still
                # answers.
                self.assertEqual({byte & 0xE0 for byte in got}, {0x40})
                if socket != "expansion":
                    self.assertEqual({byte & 1 for byte in got}, {0})
        rom = self.save("t.nes", program(0x30, 0x30, port=0))
        self.assertEqual({byte & 0x18 for byte in self.samples(rom, "--zapper", "2:128/120")}, {0})

    def test_a_movie_aims_the_gun(self):
        image = program(0x30, 0x30)
        rom = self.save("t.nes", image)
        head = "version 3\nport0 1\nport1 2\nport2 0\n|0|........|0 0 0 0 0||\n"
        body = ["|0|........|%s||" % ("128 120 1 0 0" if i >= 4 else "128 60 0 0 0") for i in range(12)]
        fm2 = self.save("m.fm2", (head + "\n".join(body) + "\n").encode())
        rnm = os.path.join(self.folder, "m.rnm")
        self.assertEqual(ratnes("movie", "convert", fm2, rnm).returncode, 0)
        for movie in (fm2, rnm):
            for frames, turns in ((3, "2:128/60"), (8, "2:128/60,4=128/120+")):
                with self.subTest(movie=movie[-3:], frames=frames):
                    want = self.samples(rom, "--zapper", turns, frames=frames)
                    self.assertEqual(self.samples(rom, "--movie", movie, "--force", frames=frames), want)

    def test_what_cannot_hold_a_gun_refuses_it(self):
        image = program(0x30, 0x30)
        rom = self.save("t.nes", image)
        out = os.path.join(self.folder, "out")
        for spec in ("3:1/1", "2", "2:", "2:256/1", "2:1/240", "2:5=1/1,5=2/2", "2:1", "2:1/1,,2/2", "2:x/1"):
            self.assertNotEqual(ratnes("run", rom, "--frames", 1, "--zapper", spec).returncode, 0, spec)
        for flag, name in (("--save-state", out), ("--save-key", out), ("--record", out + ".rnm")):
            res = ratnes("run", rom, "--frames", 1, "--zapper", "2:1/1", flag, name)
            self.assertNotEqual(res.returncode, 0, flag)
        res = ratnes("run", rom, "--frames", 1, "--zapper", "2:1/1", "--console", "famicom")
        self.assertIn(b"expansion", res.stderr)
        movie = self.save("m.fm2", b"version 3\nport0 1\nport1 2\nport2 0\n|0|........|0 0 0 0 0||\n|0|........|x||\n")
        res = ratnes("run", rom, "--movie", movie, "--force")
        self.assertNotEqual(res.returncode, 0)
        self.assertIn(b"zapper", res.stderr)
        good = self.save("g.fm2", b"version 3\nport0 1\nport1 2\nport2 0\n|0|........|0 0 0 0 0||\n|0|........|1 1 0 0 0||\n")
        self.assertNotEqual(ratnes("pipe", rom, "--movie", good, "--force").returncode, 0)


if __name__ == "__main__":
    unittest.main()
