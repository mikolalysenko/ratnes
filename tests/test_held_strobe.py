"""Programs that leave the controllers' strobe line up, or end a read just before a long wait.

The fast path takes the ports through a block of cycles at once. Here a program writes `$4016` and reads
`$4016` and `$4017` in a random order, with random waits between that last from no cycle to some hundred,
while the buttons change with every frame. Blocks and single cycles (`--coverage`) must agree on every
byte that was read and on the console at the end.

https://www.nesdev.org/wiki/Standard_controller
"""
import os
import tempfile
import unittest

from harness import ines, ratnes

FRAMES = 40


def program(held):
    """Endless rounds of one access to the ports and one wait. With `held`, the line is up most of the time."""
    code = bytearray([0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0xA9, 0x5D, 0x85, 0x10, 0xA9, 0xA7, 0x85, 0x11])
    top = len(code)
    # A 16-bit shift register in $10 and $11.
    number = [0x46, 0x11, 0x66, 0x10, 0x90, 0x06, 0xA5, 0x11, 0x49, 0xB4, 0x85, 0x11, 0xA5, 0x10]
    code += bytes(number)
    # One time in four a write: bit 2, or a 1 if the line is held.
    write = [0xA5, 0x10, 0x4A, 0x4A] + ([0x09, 0x01] if held else []) + [0x8D, 0x16, 0x40]
    code += bytes([0x29, 0x03, 0xD0, len(write)]) + bytes(write)
    # One time in eight a write of 0, which begins the reports.
    code += bytes([0xA5, 0x11, 0x29, 0x07, 0xD0, 0x05, 0xA9, 0x00, 0x8D, 0x16, 0x40])
    # Reads, kept in a page that goes round.
    for port, bit in ((0x16, 0x20), (0x17, 0x40)):
        keep = [0xAD, port, 0x40, 0xA6, 0x12, 0x9D, 0x00, 0x03, 0xE6, 0x12]
        code += bytes([0xA5, 0x10, 0x29, bit, 0xF0, len(keep)]) + bytes(keep)
    # A wait of up to 31 turns, and one cycle more for an odd number.
    code += bytes(number) + bytes([0x29, 0x1F, 0xAA, 0x4A, 0x90, 0x00, 0xE0, 0x00, 0xF0, 0x03, 0xCA, 0xD0, 0xFD])
    code += bytes([0x4C, top & 0xFF, 0x80 + (top >> 8)])
    prg = bytearray(code + b"\xEA" * (32768 - len(code)))
    prg[0x7FFA:0x8000] = bytes([0x00, 0x80] * 3)
    return ines(bytes(prg))


def movie(frames):
    """Other buttons on both controllers in every frame."""
    def field(pad):
        return "".join(name if pad >> (7 - i) & 1 else "." for i, name in enumerate("RLDUTSBA"))
    # The first line is for the frame before the program begins.
    pads = [(0, 0)] + [(i * 73 + 5 & 0xFF, i * 151 + 90 & 0xFF) for i in range(frames)]
    lines = ["|0|%s|%s||" % (field(one), field(two)) for one, two in pads]
    return "version 3\nport0 1\nport1 1\nport2 0\n" + "\n".join(lines) + "\n"


class HeldStrobe(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        with open(self.path("keys.fm2"), "w", encoding="utf-8") as f:
            f.write(movie(FRAMES + 2))

    def path(self, name):
        return os.path.join(self.folder, name)

    def end(self, name, *options):
        """The console after a run, as it is saved."""
        state = self.path(name + ".state")
        res = ratnes("run", self.path("t.nes"), "--frames", FRAMES, "--movie", self.path("keys.fm2"), "--force",
                     "--save-state", state, *options)
        self.assertEqual(res.returncode, 0, res.stderr)
        with open(state, "rb") as f:
            return f.read()

    def test_blocks_and_single_cycles_agree(self):
        for held in (True, False):
            with open(self.path("t.nes"), "wb") as f:
                f.write(program(held))
            for options in ((), ("--region", "pal"), ("--console", "famicom")):
                with self.subTest(held=held, options=options):
                    blocks = self.end("blocks", *options)
                    cycles = self.end("cycles", "--coverage", self.path("coverage.txt"), *options)
                    self.assertEqual(blocks, cycles)

    def test_the_reports_change_with_the_buttons(self):
        """What the program keeps isn't always the same, so that a comparison of it means something."""
        with open(self.path("t.nes"), "wb") as f:
            f.write(program(True))
        res = ratnes("run", self.path("t.nes"), "--frames", FRAMES, "--movie", self.path("keys.fm2"), "--force",
                     "--peek", ",".join("%04X" % (0x300 + i) for i in range(64)))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertGreater(len(set(res.stdout.decode().split())), 4)


if __name__ == "__main__":
    unittest.main()
