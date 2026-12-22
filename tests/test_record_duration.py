"""Regression drafts for RNM recordings cut or extended using explicit limits."""
from itertools import product
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from harness import RATNES, ratnes
from test_host import controller_log_rom, make_rnm, parse_peeks, reset_probe_rom, two_reads_rom

LIFTCHECK = os.environ.get("LIFTCHECK", "build/liftcheck")


def trace(frames, events, limit):
    # Frame starts are the cycles observed at runtime. Frame commands before
    # equal-cycle events, last levels win, every power pulse still occurs.
    levels = (0, 0, False)
    for tick in range(limit):
        powers = 0
        for when, p0, p1, reset, power in frames + events:
            if tick == when:
                levels = p0, p1, reset
                powers += power
        yield levels, powers


def encode_partial(frames, events, limit):
    # Flatten the executed prefix (including final partial frame) into events.
    # Python sort is stable, so equal timestamps keep frame-first ordering.
    rows = sorted((r for r in frames + events if r[0] < limit), key=lambda r: r[0])
    if limit and (not rows or rows[-1][0] < limit - 1):
        levels = rows[-1][1:4] if rows else (0, 0, False)
        rows.append((limit - 1, *levels, False))
    return rows


class Encoding(unittest.TestCase):
    def test_terminal_level_and_power(self):
        # Include reset holds, coincident power events, cuts before any input
        # and pauses after the final input, as well as no complete frames.
        choices = [(0, 0, False, False), (9, 1, True, False),
                   (128, 8, False, True), (4, 3, True, True)]
        n = 0
        for a, b, c, d in product(choices, repeat=4):
            for frames in ([], [(0, *a), (3, *b)]):
                for events in ([], [(3, *c)], [(3, *c), (3, *d)]):
                    for limit in range(7):
                        flat = encode_partial(frames, events, limit)
                        stop = 1 + flat[-1][0] if flat else 0
                        self.assertEqual(stop, limit)
                        self.assertEqual(list(trace([], flat, stop)), list(trace(frames, events, limit)))
                        n += 1
        self.assertEqual(n, 10752)

    def test_counterexamples(self):
        frames = [(0, 1, 0, False, False)]
        events = [(45, 0, 0, False, False)]
        observed = lambda seq: [seq[i][0][0] & 1 for i in (20, 37)]
        self.assertEqual(observed(list(trace(frames, events, 46))), [1, 1])
        self.assertEqual(observed(list(trace([], events, 46))), [0, 0])
        start = [(0, 9, 0, False, False)]
        self.assertEqual(start[-1][0] + 1, 1)
        self.assertEqual(encode_partial([], start, 27393)[-1], (27392, 9, 0, False, False))


@unittest.skipUnless(os.path.isfile(RATNES), "requires ratnes test builder")
class Recording(unittest.TestCase):
    def record(self, frames, events, *opts):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        image = two_reads_rom()
        self.rom = folder / "sample.nes"
        self.rom.write_bytes(image)
        source = folder / "source.rnm"
        source.write_bytes(make_rnm(image, frames, events=events))
        self.recording = folder / "recorded.rnm"
        args = ["--time", "--peek", "0000,0001"]
        first = ratnes("run", self.rom, "--movie", source, *args, *opts, "--record", self.recording)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual(parse_peeks(first.stdout), {"0000": 0x41, "0001": 0x41})
        replay = ratnes("run", self.rom, "--movie", self.recording, *args)
        self.assertEqual(replay.returncode, 0, replay.stderr)
        self.assertEqual(first.stdout, replay.stdout, self.recording.read_text())

    def test_first_partial_frame(self):
        self.record(["f . .......A -"], ["e 45 . ........ ........"], "--cycles", 46)

    def test_terminal_event(self):
        self.record([], ["e 0 . ....T..A ........"], "--frames", 1)

    @unittest.skipUnless(os.path.isfile(LIFTCHECK), "requires liftcheck")
    def test_complete_frame_is_still_a_witness(self):
        self.record([], ["e 0 . ....T..A ........"], "--frames", 1)
        p = subprocess.run([LIFTCHECK, "witness", self.rom, self.recording, "0", "65", "1", "65",
                            "--cycles"], capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("billed=1", p.stdout)
        self.assertIn("cycles_mod64=27393", p.stdout)


@unittest.skipUnless(os.path.isfile(RATNES), "requires ratnes test builder")
class EdgeCases(unittest.TestCase):
    def roundtrip(self, image, frames, events, opts, peeks="0000,0001", expected_body=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        rom = folder / "sample.nes"
        rom.write_bytes(image)
        source = folder / "source.rnm"
        source.write_bytes(make_rnm(image, frames, events=events))
        recording = folder / "recorded.rnm"
        args = ["--time", "--peek", peeks]
        first = ratnes("run", rom, "--movie", source, *args, *opts, "--record", recording)
        self.assertEqual(first.returncode, 0, first.stderr)
        replay = ratnes("run", rom, "--movie", recording, *args)
        self.assertEqual(replay.returncode, 0, replay.stderr)
        text = recording.read_text()
        self.assertEqual(first.stdout, replay.stdout, text)
        if expected_body is not None:
            body = [line for line in text.splitlines() if line.startswith(("f ", "fraw ", "e "))]
            self.assertEqual(body, expected_body, text)
        return first, text

    def test_frame_only_cut_mid_frame(self):
        first, _ = self.roundtrip(
            two_reads_rom(), ["f . .......A -"], [], ["--cycles", 46],
            expected_body=["e 0 . .......A ........", "e 45 . .......A ........"],
        )
        self.assertEqual(parse_peeks(first.stdout), {"0000": 0x41, "0001": 0x41})

    def test_equal_cycle_frame_and_event(self):
        first, _ = self.roundtrip(
            two_reads_rom(), ["f . .......A -"], ["e 0 . ......B. ........"], ["--cycles", 46],
            expected_body=[
                "e 0 . .......A ........",
                "e 0 . ......B. ........",
                "e 45 . ......B. ........",
            ],
        )
        self.assertEqual(parse_peeks(first.stdout), {"0000": 0x40, "0001": 0x40})

    def test_second_partial_frame(self):
        self.roundtrip(
            controller_log_rom(),
            ["f . ........ -", "f . .......A -"],
            ["e 27393 . ......B. ........", "e 28000 . ........ ........"],
            ["--cycles", 30000],
            peeks="0000,0001,0002",
            expected_body=[
                "e 0 . ........ ........",
                "e 27393 . .......A ........",
                "e 27393 . ......B. ........",
                "e 28000 . ........ ........",
                "e 29999 . ........ ........",
            ],
        )

    def test_pure_event_cut_by_cycles(self):
        first, _ = self.roundtrip(
            two_reads_rom(), [], ["e 0 . ....T..A ........"], ["--cycles", 46],
            expected_body=["e 0 . ....T..A ........", "e 45 . ....T..A ........"],
        )
        self.assertEqual(parse_peeks(first.stdout), {"0000": 0x41, "0001": 0x41})

    def test_pure_event_event_after_cut(self):
        first, _ = self.roundtrip(
            two_reads_rom(), [], ["e 100 . ....T..A ........"], ["--cycles", 46],
            expected_body=["e 45 . ........ ........"],
        )
        self.assertEqual(parse_peeks(first.stdout), {"0000": 0x40, "0001": 0x40})

    def test_pure_event_reset_hold(self):
        self.roundtrip(
            reset_probe_rom(), [], ["e 0 r ........ ........"], ["--frames", 1],
            peeks="0010,0011,0012,0014",
            # The PPU starts again at the end of the first cycle, so the frame is a cycle longer.
            expected_body=["e 0 r ........ ........", "e 27393 r ........ ........"],
        )

    def test_frame1_power_cycle_cut_mid_frame(self):
        self.roundtrip(
            reset_probe_rom(),
            ["f . ........ -", "f p ........ -"],
            ["e 27400 . .......A ........"],
            ["--cycles", 27500],
            peeks="0010,0011,0012,0014",
            expected_body=[
                "e 0 . ........ ........",
                "e 27393 p ........ ........",
                "e 27400 . .......A ........",
                "e 27499 . .......A ........",
            ],
        )

    def test_frame0_power_cycle_ignored(self):
        self.roundtrip(
            reset_probe_rom(),
            ["f p .......A -"],
            ["e 100 . ........ ........"],
            ["--cycles", 200],
            peeks="0010,0011,0012,0014",
            expected_body=[
                "e 0 . .......A ........",
                "e 100 . ........ ........",
                "e 199 . ........ ........",
            ],
        )

    def test_exact_frame_boundary_keeps_frames(self):
        self.roundtrip(
            two_reads_rom(),
            ["f . .......A -", "f . ......B. -"],
            ["e 27393 . ........ ........"],
            ["--cycles", 27393],
            expected_body=["f . .......A -"],
        )


if __name__ == "__main__":
    unittest.main()
