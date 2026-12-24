"""The programs with which the DMC's transfers were worked out on consoles, judged by what those consoles showed.

They are Fiskbit's and lidnariq's, from https://forums.nesdev.org/viewtopic.php?t=19915 and
https://forums.nesdev.org/viewtopic.php?t=23543; https://www.nesdev.org/wiki/DMA tells what came out of them.
`tests/expected/suites_dma.txt` has a line for each, in the form that `tests/test_suites.py` explains.

dmc_dma_start_test_v2 was measured on two consoles: an AV Famicom with an RP2A03H, and a first Famicom whose RP2A03
has no letter. That chip never adds the transfer after the end of a sample
(`power-on.unexpected-dmc-reload 0`), and the pads there see a clock in every read cycle (`--console famicom`).

Four of the programs were also run on a Dendy's chips, a UA6527P with a UA6538 and a TA-03NP1 with a TA-02NP, which see
the end of a sample one APU cycle later: https://forums.nesdev.org/viewtopic.php?p=286151#p286151 has the pictures.
"""
import os
import tempfile
import unittest
import wave
from concurrent.futures import ThreadPoolExecutor

from harness import ratnes
from test_pipe import PipeSession
from test_suites import ROOT, SuiteMatrix, load_expected, pad_movie, show

EXPECTED_PATH = os.path.join(ROOT, "tests", "expected", "suites_dma.txt")
FORUM = "nesdev-forum/"
A, START = 0x01, 0x08
PASSED = [0x19, 0x0A, 0x1C, 0x1C, 0x0E, 0x0D, 0x48]  # "PASSED!" in tiles: 0-9, A-Z, then signs

# "Results from a non-laser RP2A03H/RP2C02H AV Famicom" in the readme: for each test and each half of the APU's
# cycle, how many cycles the grey bar is long, and by how many it is longer in a few of the pictures.
BARS = {
    0x0: ((13, ()), (13, ())),
    0x1: ((16, (1, 4)), (16, (1, 4))),
    0x2: ((16, (1, 4)), (16, (4,))),
    0x3: ((16, (1, 4)), (17, (1, 4))),
    0x4: ((17, (1, 4)), (16, (1, 4))),
    0x5: ((8, ()), (11, (4,))),
    0x8: ((17, (1, 4)), (17, (4,))),
    0x9: ((17, (4,)), (17, (1, 4))),
    0xA: ((17, (4,)), (17, (4,))),
    0xB: ((17, (4,)), (18, (4,))),
}
PICTURES = 720
# Tests C to E count at $E0 the pictures in which the second pad lost a bit or more, and at $E1 those in which it lost
# two or more. For each half, how often that is: on the AV Famicom, then on the first Famicom.
BITS = {
    0xC: ((("all", "few"), ("none", "none")), (("all", "all"), ("none", "none"))),
    0xD: ((("none", "none"), ("none", "none")), (("none", "none"), ("few", "none"))),
    0xE: ((("none", "none"), ("none", "none")), (("few", "none"), ("none", "none"))),
}
ROUNDS = 3


def start_test(rom, test, half, *options):
    """The program at one of its tests: A goes on to the next, Start to one half of the APU's cycle."""
    pipe = PipeSession(rom, options)
    pipe.cmd("step_n 30 00 00")
    for button in [A] * test + [START] * half:
        pipe.cmd("step_n 2 %02x 00" % button)
        pipe.cmd("step_n 2 00 00")
    pipe.cmd("step_n 10 00 00")
    return pipe


def bar(video):
    """The length of the grey bar in cycles; it lies in the lines 77 to 81, and between two white dots."""
    dots = 0
    for y in range(77, 82):
        line = [video[2 * (256 * y + x)] & 0x3F for x in range(256)]
        grey = [x for x, colour in enumerate(line) if colour == 0]
        if grey:
            dots += sum(colour in (0x00, 0x30) for colour in line[grey[0] - 1:grey[-1] + 2])
    return dots / 3


def bar_problems(lengths, want):
    solid = min(lengths)
    longer = tuple(sorted({n - solid for n in lengths} - {0}))
    return [] if (solid, longer) == want else ["%g and longer by %s, want %d and %s" % (solid, longer, *want)]


def check_bars(rom, test):
    problems = []
    for half in (1, 2):
        pipe = start_test(rom, test, half)
        try:
            # Two pictures with a bar, two without, and so on: the second of those needn't be looked at.
            lengths = []
            for _ in range(2 * PICTURES // 3):
                lengths.append(bar(pipe.step()[2]))
                if not lengths[-1]:
                    pipe.cmd("step_n 1 00 00")
            lengths = [n for n in lengths if n]
        finally:
            pipe.close()
        problems += ["test %X half %d: %s" % (test, half, problem)
                     for problem in bar_problems(lengths, BARS[test][half - 1])]
    return problems


def how_often(count, pictures):
    return "none" if count == 0 else "all" if count >= pictures else "few" if count <= pictures // 10 else "%d" % count


def check_bits(rom, test, movie):
    problems = []
    for want, options in zip(BITS[test], ((), ("--console", "famicom", "--movie", movie))):
        for half in (1, 2):
            pipe = start_test(rom, test, half, *options)
            counts = [bytes.fromhex(pipe.cmd("peek 00E0 2").split()[-1])]
            for _ in range(ROUNDS):
                pipe.cmd("step_n %d 00 00" % (PICTURES // ROUNDS))
                counts.append(bytes.fromhex(pipe.cmd("peek 00E0 2").split()[-1]))
            pipe.close()
            # The program counts in half of the pictures, and each count is one byte.
            sums = [sum((new[n] - old[n]) % 256 for old, new in zip(counts, counts[1:])) for n in (0, 1)]
            got = tuple(how_often(n, PICTURES // 2) for n in sums)
            if got != want[half - 1]:
                problems.append("test %X half %d %s: %s, want %s" % (test, half, options[:2], got, want[half - 1]))
    return problems


def check_start(rom):
    with tempfile.TemporaryDirectory() as folder, ThreadPoolExecutor(max_workers=min(3, os.cpu_count() or 1)) as pool:
        movie = os.path.join(folder, "old_chip.rnm")
        with open(movie, "w", encoding="ascii") as out:
            out.write(pad_movie(rom, 1).replace("port0 ", "power-on.unexpected-dmc-reload 0\nport0 ", 1))
        jobs = [pool.submit(check_bars, rom, test) for test in BARS]
        jobs += [pool.submit(check_bits, rom, test, movie) for test in BITS]
        return [problem for job in jobs for problem in job.result()]


def check_offsets(rows, on_dendy):
    """The tables of the two "stop" programs: the cycles lost, found and wanted, for each place of the write."""
    def check(rom):
        problems = []
        for region, want in (("ntsc", rows), ("dendy", on_dendy)):
            tiles = show(rom, 900, ("--region", region)).tiles
            got = [(row[12], row[20]) for row in tiles[4:16]]
            if got != list(zip(want, rows)):
                problems.append("%s: cycles %s" % (region, got))
            # The program knows the RP2A03's table only.
            if (list(tiles[17][4:11]) == PASSED) != (want == rows):
                problems.append("%s: the wrong verdict" % region)
        return problems
    return check


def check_status(rom):
    # "00000 11111" on a console: https://forums.nesdev.org/viewtopic.php?p=284495#p284495
    problems = []
    for region, zeros in (("ntsc", 5), ("dendy", 3)):
        got = [row[12] for row in show(rom, 900, ("--region", region)).tiles[4:14]]
        if got != [0] * zeros + [1] * (10 - zeros):
            problems.append("%s: %s" % (region, got))
    return problems


def check_activation(rom):
    # The picture in https://forums.nesdev.org/viewtopic.php?p=275132#p275132: 21 bytes $40, then a $10 in every
    # 32, and 0 between them.
    # A Dendy's is the same.
    problems = []
    for region in ("ntsc", "dendy"):
        tiles = [n for row in show(rom, 900, ("--region", region)).tiles[7:23] for n in row]
        got = [16 * high + low for high, low in zip(tiles[::2], tiles[1::2])]
        if got != [0x40] * 21 + [0x10 if n % 32 == 0 else 0 for n in range(len(got) - 21)]:
            problems.append("%s: %s" % (region, " ".join("%02X" % n for n in got[:64])))
    return problems


def check_irq(rom):
    """ "On (my) console, this plays a tone about 50% of the time, consistent with the finding that the CPU starts
    randomly on a get or put cycle." """
    heard = []
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "a.wav")
        for get_first in (0, 1):
            done = ratnes("run", rom, "--frames", 120, "--power-on-get-first", get_first, "--wav", path)
            if done.returncode:
                raise RuntimeError(done.stderr.decode("utf-8", "replace").strip())
            with wave.open(path) as sound:
                sound.setpos(sound.getframerate())
                data = sound.readframes(sound.getnframes() - sound.getframerate())
            samples = [int.from_bytes(data[n:n + 2], "little", signed=True) for n in range(0, len(data), 2)]
            heard.append(max(samples) - min(samples) > 1000)
    return [] if sorted(heard) == [False, True] else ["tone: %s" % heard]


CHECKS = {
    FORUM + "apu_register_activation_test/apu_register_activation_test.nes": check_activation,
    FORUM + "dmc_dma_explicit_stop_test/dmc_dma_explicit_stop_test.nes": check_offsets(
        (4, 4, 4, 4, 3, 4, 1, 1, 0, 0, 0, 0), (4, 4, 4, 4, 3, 4, 1, 1, 0, 0, 0, 0)),
    FORUM + "dmc_dma_implicit_stop_test/dmc_dma_implicit_stop_test.nes": check_offsets(
        (0, 0, 0, 0, 4, 4, 1, 1, 0, 0, 0, 0), (0, 0, 0, 0, 0, 0, 4, 4, 1, 1, 0, 0)),
    FORUM + "dmc_dma_start_test_v2/dmc_dma_start_test_v2/dmc_dma_start_test_v2.nes": check_start,
    FORUM + "dmc_dma_status_test/dmc_dma_status_test.nes": check_status,
    FORUM + "dmc_irq/dmc_irq.nes": check_irq,
}


class Matrix(SuiteMatrix, unittest.TestCase):
    expected, checks = EXPECTED_PATH, CHECKS


class Forms(unittest.TestCase):
    """The judges themselves, with made-up input."""

    def test_a_bar(self):
        video = bytearray(b"\x0F\x00" * 256 * 240)
        for x in range(100, 139):  # 13 cycles in line 78: the white dots of the grid turn grey, and the ends stay
            video[2 * (256 * 78 + x)] = 0x30 if x in (100, 138) else 0x00
        self.assertEqual(bar(video), 13)
        self.assertEqual(bar_problems([16, 16, 17, 20], (16, (1, 4))), [])
        self.assertTrue(bar_problems([16, 16, 17], (16, (1, 4))))
        self.assertTrue(bar_problems([17, 18, 21], (16, (1, 4))))

    def test_how_often(self):
        self.assertEqual([how_often(n, 120) for n in (0, 1, 12, 60, 120)], ["none", "few", "few", "60", "all"])

    def test_the_list_is_well_formed(self):
        judged, unjudged = load_expected(EXPECTED_PATH)
        self.assertEqual((len(judged), len(unjudged)), (6, 1))


if __name__ == "__main__":
    unittest.main()
