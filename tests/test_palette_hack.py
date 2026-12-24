"""The picture while a program moves `v` through the palettes with rendering off, against the 2C02
itself, in all four positions of the clocks.

With rendering off the PPU draws the backdrop, and while `v` points into the palettes, the entry at
`v` (https://www.nesdev.org/wiki/PPU_palettes#The_background_palette_hack). Pictures such as those
of `full_palette` are made that way: the program writes $2006 or $2007 in the middle of a line. The
colour follows some dots after the access, and how many depends on where the CPU's cycle lies among
the dots. A byte written to the palettes shows for one dot before `v` moves on.

`expected/palette_hack.txt` has three programs with pairs of writes to $2006, three with reads of
$2007 and three with writes to it, each about 26 accesses at random distances, and the colours that
the switch-level simulation described in tests/test_clock_edges.py puts out for them, from the first
pixel of the picture to the end of the last line that the program finishes. In the position 3, 7, 11
the writes to $2006 end 23 ns after M2's fall there, for the reason in docs/pinning.md. The programs and the
memories are of the same kind as there.

Not covered: accesses in neighbouring cycles (`INC $2007`), of which ratnes shows only the last.
"""
import concurrent.futures
import os
import re
import subprocess
import tempfile
import unittest

from harness import RATNES
from screen_pictures import decode_png
from test_clock_edges import POSITIONS, image, movie, write

HERE = os.path.dirname(os.path.abspath(__file__))
ROWS = os.path.join(HERE, "expected", "palette_hack.txt")
COLOURS = os.path.join(HERE, "..", "src", "png.rt")

# The frame, counted from power-on, that shows the program's picture in each position.
FRAMES = [8, 8, 7, 7]


def colours():
    """What a PNG file of ratnes has for each of the 64 colours."""
    with open(COLOURS) as f:
        table = re.search(r"PALETTE_2C02: \[u32; 64\] = \[(.*?)\]", f.read(), re.S).group(1)
    values = [int(v, 16) for v in re.findall(r"0x([0-9A-F]{6})", table)]
    return [(v >> 16, v >> 8 & 0xFF, v & 0xFF) for v in values]


def picture(folder, name, program, position):
    """The pixels of the program's picture, line after line."""
    rom, mov, png = (os.path.join(folder, name + end) for end in (".nes", ".rnm", ".png"))
    write(rom, image(program))
    write(mov, movie(POSITIONS[position], 12).encode())
    command = [RATNES, "run", rom, "--movie", mov, "--force", "--frames", str(FRAMES[position]),
               "--png", png]
    r = subprocess.run(command, capture_output=True, text=True)
    if not os.path.exists(png):
        raise AssertionError(r.stdout[-300:] + r.stderr[-300:])
    with open(png, "rb") as f:
        _, _, rows = decode_png(f.read())
    return [tuple(pixel) for row in rows for pixel in row]


def first_difference(got, want):
    """Where the two begin to differ, as a line and a column."""
    for i, (a, b) in enumerate(zip(got, want)):
        if a != b:
            return f"line {i // 256}, column {i % 256}: {a} instead of {b}"
    return None


class PaletteHackTests(unittest.TestCase):
    def test_colours_change_when_the_chips_do(self):
        table = colours()
        self.assertEqual(len(table), 64)
        with open(ROWS) as f:
            rows = [line.split() for line in f if not line.startswith("#")]
        self.assertEqual([row[0] for row in rows], ["2006"] * 3 + ["r2007"] * 3 + ["w2007"] * 3)
        with tempfile.TemporaryDirectory(prefix="ratnes_palette_") as folder:
            with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
                jobs = []
                for kind, number, code, *chip in rows:
                    for position, runs in enumerate(chip):
                        run = pool.submit(picture, folder, f"{kind}_{number}_{position}",
                                          bytes.fromhex(code), position)
                        jobs.append((kind, number, position, runs, run))
            for kind, number, position, runs, run in jobs:
                with self.subTest(access=kind, program=number, position=position):
                    want = []
                    for part in runs.split(","):
                        length, colour = part.split(":")
                        want += [table[int(colour, 16)]] * int(length)
                    self.assertGreater(len(want), 4 * 256)
                    self.assertIsNone(first_difference(run.result(), want))


if __name__ == "__main__":
    unittest.main()
