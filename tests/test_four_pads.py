"""Movies with four controllers, on each of the adapters that brought them to a console.

What a program must read is what https://www.nesdev.org/wiki/Four_player_adapters says.
"""
import os
import re
import tempfile
import unittest

from harness import ines, ratnes

BUTTONS = "RLDUTSBA"


def program():
    """Every frame: strobe, then 26 reads of $4016 to $0300 and 26 of $4017 to $0320."""
    body = bytes([0x78, 0xD8, 0xA2, 0xFF, 0x9A])
    start = len(body)
    body += bytes([0x2C, 0x02, 0x20, 0x10, 0xFB])
    body += bytes([0xA9, 1, 0x8D, 0x16, 0x40, 0xA9, 0, 0x8D, 0x16, 0x40])
    for port, to in ((0x16, 0x00), (0x17, 0x20)):
        body += bytes([0xA2, 0, 0xAD, port, 0x40, 0x9D, to, 0x03, 0xE8, 0xE0, 26, 0xD0, 0xF5])
    body += bytes([0x4C, (0x8000 + start) & 0xFF, 0x80])
    prg = bytearray(body + b"\xEA" * (32768 - len(body)))
    prg[0x7FFA:0x8000] = bytes([0x00, 0x80] * 3)
    return ines(bytes(prg))


def field(pad):
    return "".join(name if pad >> (7 - i) & 1 else "." for i, name in enumerate(BUTTONS))


def reads(pad):
    """A controller's eight reports: A, B, Select, Start, Up, Down, Left, Right."""
    return [pad >> i & 1 for i in range(8)]


PADS = (0x81, 0x42, 0x24, 0x18)


class FourPads(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.rom = self.save("t.nes", program())

    def save(self, name, data):
        path = os.path.join(self.folder, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def fm2(self, pads=PADS, extra="port0 1\nport1 1\nport2 0\n", frames=8):
        """As FCEUX writes it: a field for each controller and one for the expansion port."""
        lead = "|0|" + "|".join(["........"] * 4) + "||\n"
        line = "|0|" + "|".join(field(pad) for pad in pads) + "||\n"
        return ("version 3\nfourscore 1\n" + extra + lead + line * frames).encode()

    def ports(self, movie, *args, frames=6):
        peek = ",".join("%04X" % (base + i) for base in (0x300, 0x320) for i in range(26))
        res = ratnes("run", self.rom, "--frames", frames, "--movie", movie, "--force", "--peek", peek, *args)
        self.assertEqual(res.returncode, 0, res.stderr)
        found = dict(re.findall(r"([0-9A-F]{4})[:=] ?\$?([0-9A-F]{2})", res.stdout.decode()))
        return [[int(found["%04X" % (base + i)], 16) for i in range(26)] for base in (0x300, 0x320)]

    def test_four_score(self):
        # Controllers 1 and 3 on $4016, 2 and 4 on $4017, then a signature: $10 and $20, first bit highest.
        first, second = self.ports(self.save("m.fm2", self.fm2()))
        self.assertEqual([b & 1 for b in first], reads(PADS[0]) + reads(PADS[2]) + [0, 0, 0, 1, 0, 0, 0, 0] + [1, 1])
        self.assertEqual([b & 1 for b in second], reads(PADS[1]) + reads(PADS[3]) + [0, 0, 1, 0, 0, 0, 0, 0] + [1, 1])
        self.assertEqual({b & 0xFE for b in first + second}, {0x40})

    def test_hori_answers_on_d1_with_the_signatures_exchanged(self):
        for console in ((), ("--console", "famicom")):
            with self.subTest(console=console):
                first, second = self.ports(self.save("m.fm2", self.fm2()), "--four-player", "hori", *console)
                self.assertEqual(
                    [b >> 1 & 1 for b in first], reads(PADS[0]) + reads(PADS[2]) + [0, 0, 1, 0, 0, 0, 0, 0] + [1, 1]
                )
                self.assertEqual(
                    [b >> 1 & 1 for b in second], reads(PADS[1]) + reads(PADS[3]) + [0, 0, 0, 1, 0, 0, 0, 0] + [1, 1]
                )

    def test_simple_adapter_adds_two_controllers_on_d1(self):
        for args in (("--four-player", "simple"), ("--console", "famicom"), ("--console", "av-famicom", "--four-player", "simple")):
            with self.subTest(args=args):
                first, second = self.ports(self.save("m.fm2", self.fm2((0x81, 0x42, 0x24, 0x18))), *args)
                self.assertEqual([b & 1 for b in first][:8], reads(PADS[0]))
                self.assertEqual([b >> 1 & 1 for b in first], reads(PADS[2]) + [1] * 18)
                self.assertEqual([b >> 1 & 1 for b in second], reads(PADS[3]) + [1] * 18)

    def test_the_famicoms_adapter_in_a_movie(self):
        # FCEUX names it as device 3 of the expansion port, beside `fourscore 1`.
        movie = self.save("m.fm2", self.fm2(extra="port0 1\nport1 1\nport2 3\n"))
        first, _ = self.ports(movie)
        self.assertEqual([b & 1 for b in first][8:16], reads(PADS[2]))

    def test_buttons_change_with_the_frames(self):
        text = self.fm2(frames=4) + self.fm2(pads=(0, 0, 0, 0xFF), frames=4).split(b"||\n", 1)[1]
        movie = self.save("m.fm2", text)
        for frames, pads in ((4, PADS), (8, (0, 0, 0, 0xFF))):
            first, second = self.ports(movie, frames=frames)
            self.assertEqual([b & 1 for b in first][:16], reads(pads[0]) + reads(pads[2]))
            self.assertEqual([b & 1 for b in second][:16], reads(pads[1]) + reads(pads[3]))

    def test_conversion_keeps_all_four(self):
        source = self.save("m.fm2", self.fm2())
        rnm, back = (os.path.join(self.folder, name) for name in ("m.rnm", "back.fm2"))
        self.assertEqual(ratnes("movie", "convert", source, rnm).returncode, 0)
        self.assertEqual(ratnes("movie", "convert", rnm, back).returncode, 0)
        with open(back, "rb") as f:
            text = f.read()
        lines = [line for line in text.split(b"\n") if line.startswith(b"|")]
        self.assertEqual(lines, [line for line in self.fm2().split(b"\n") if line.startswith(b"|")])
        self.assertEqual(self.ports(rnm), self.ports(source))
        self.assertEqual(self.ports(back), self.ports(source))
        info = ratnes("movie", "info", source).stdout.decode()
        self.assertIn("frames: 8", info)
        self.assertIn("replayable: yes", info)

    def test_the_microphone_beside_the_hori_adapter(self):
        """With `microphone 1` the second pad's Start stands for the console's microphone, on D2 of $4016."""
        pads = (0, 0x08, 0, 0)
        movie = self.save("m.fm2", self.fm2(pads, "microphone 1\nport0 1\nport1 1\nport2 0\n"))
        heard = set()
        for frames in range(3, 8):
            one, two = self.ports(movie, "--console", "famicom", "--four-player", "hori", frames=frames)
            heard |= {b & 0x04 for b in one}
            self.assertEqual([b >> 1 & 1 for b in two[:8]], [0] * 8)     # and it isn't a button in the adapter
        self.assertEqual(heard, {0, 4})
        movie = self.save("n.fm2", self.fm2(pads))
        one, two = self.ports(movie, "--console", "famicom", "--four-player", "hori")
        self.assertEqual({b & 0x04 for b in one}, {0})
        self.assertEqual([b >> 1 & 1 for b in two[:8]], reads(0x08))

    def test_an_empty_port_reads_0_after_the_eighth_bit_too(self):
        """https://www.nesdev.org/wiki/Standard_controller#Report"""
        def d0(*args):
            movie = self.save("e.fm2", b"version 3\nport0 1\nport1 1\nport2 0\n|0|........|........||\n" + b"|0|.......A|........||\n" * 8)
            return [[b & 1 for b in port] for port in self.ports(movie, *args)]
        pad, idle, empty = [1] + [0] * 7 + [1] * 18, [0] * 8 + [1] * 18, [0] * 26
        self.assertEqual(d0(), [pad, idle])
        self.assertEqual(d0("--empty-port", "2"), [pad, empty])
        for args, words in ((("--empty-port", "1"), b"buttons"), (("--empty-port", "3"), b"expects 1 or 2"),
                            (("--empty-port", "2", "--zapper", "2:0=away"), b"a device in it"),
                            (("--empty-port", "2", "--console", "famicom"), b"needs a console with ports")):
            movie = self.save("e.fm2", b"version 3\nport0 1\nport1 1\nport2 0\n|0|........|........||\n" + b"|0|.......A|........||\n" * 8)
            res = ratnes("run", self.rom, "--frames", 2, "--movie", movie, "--force", *args)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn(words, res.stderr)

    def test_what_cannot_be_played_is_refused(self):
        movie = self.save("m.fm2", self.fm2())
        for args in (
            ("--console", "famicom", "--four-player", "four-score"),
            ("--four-player", "five"),
            ("--save-state", os.path.join(self.folder, "s")),
            ("--record", os.path.join(self.folder, "r.rnm")),
        ):
            self.assertNotEqual(ratnes("run", self.rom, "--movie", movie, "--force", "--frames", 2, *args).returncode, 0, args)
        # A Four Score is in both ports, and the Famicom's adapter in the expansion port.
        for args in (("--zapper", "2:0=away"), ("--vaus", "1:5"), ("--console", "famicom", "--zapper", "expansion:0=away")):
            res = ratnes("run", self.rom, "--movie", movie, "--force", "--frames", 2, *args)
            self.assertNotEqual(res.returncode, 0, args)
            self.assertIn(b"the adapter is there", res.stderr)
        self.assertNotEqual(ratnes("run", self.rom, "--frames", 2, "--four-player", "hori").returncode, 0)
        self.assertNotEqual(ratnes("pipe", self.rom, "--movie", movie, "--force").returncode, 0)
        for bad in (b"|0|........|........|........||\n", b"|0|........|........|........|...x....||\n"):
            path = self.save("bad.fm2", self.fm2(frames=1) + bad)
            res = ratnes("run", self.rom, "--movie", path, "--force", "--frames", 2)
            self.assertNotEqual(res.returncode, 0, bad)
            self.assertIn(b"fourscore", res.stderr)
        # A pressed button in the frame that FCEUX puts before the first is refused, whoever presses it.
        lead = self.fm2(frames=1).replace(b"|0|........|........|........|........||", b"|0|........|........|........|A.......||", 1)
        self.assertNotEqual(ratnes("movie", "info", self.save("lead.fm2", lead)).returncode, 0)


if __name__ == "__main__":
    unittest.main()
