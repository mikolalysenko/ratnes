"""Full-library speed checks must count the work of every image, including failures."""
import contextlib
from fractions import Fraction
import io
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

import harness

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.bench import sweep  # noqa: E402


class Sweep(unittest.TestCase):
    def test_duration_and_completion(self):
        line = b"frames: 7\nexact: 1 + 1/3 s\n"
        self.assertEqual(sweep.elapsed(line, 7), Fraction(4, 3))
        for output in (b"", line * 2, line.replace(b"7", b"6"), line.replace(b"1/3", b"1/0"),
                       line.replace(b"1 + 1", b"0 + 0")):
            with self.assertRaises(ValueError):
                sweep.elapsed(output, 7)

    def test_slowest_and_errors_gate_the_result(self):
        rows = [(2000, 1, 0, 1), (2000, 2, 1, 1), (Fraction(9999999, 10000), 3, 2, 1)]
        with contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit):
                sweep.report(rows, 0, 1000, False)
            with self.assertRaises(SystemExit):
                sweep.report(rows, 1, 900, False)
            sweep.report([(1000, 1, 0, 1)], 0, 1000, False)

    def test_alternating_replays_use_medians_and_reject_differences(self):
        args = SimpleNamespace(exe="new", against="old", frames=7, repeat=3, seed=0,
                               check=False, check_only=False)
        timing = b"frames: 7\nlag: 1\nexact: 1 + 0/1 s\n"
        info = (b"region: ntsc\nmapper: 0\n", 100)
        results = [info] + [(timing, n) for n in (1000000, 2000000, 2000000, 9000000, 1000000, 3000000)]
        with patch.object(sweep, "execute", side_effect=results) as run:
            self.assertEqual(sweep.measure(args, Path("test.nes")), (0, 1000, 2))
            self.assertEqual([c.args[0] for c in run.call_args_list[1:]], ["new", "old", "old", "new", "new", "old"])
        results[2] = (timing.replace(b"lag: 1", b"lag: 2"), 2000000)
        with patch.object(sweep, "execute", side_effect=results):
            with self.assertRaisesRegex(ValueError, "differs"):
                sweep.measure(args, Path("test.nes"))

    def test_all_members_including_bad_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            args = SimpleNamespace(exe=harness.RATNES, against=None, games=folder, rows=[],
                                   frames=5, repeat=1, seed=17, details=False, check=True, check_only=False)
            with zipfile.ZipFile(folder / "private.zip", "w") as z:
                z.writestr("a.nes", harness.ines([0x4C, 0, 0x80]))
                z.writestr("b.NES", harness.ines([0xEA]))
                z.writestr("bad.nes", b"broken")
                z.writestr("readme", b"not a game")
            (folder / "corrupt.zip").write_bytes(b"bad zip")
            with contextlib.redirect_stdout(io.StringIO()) as output:
                rows, failures = sweep.sweep(args, folder / "image.nes")
            self.assertEqual([row[1] for row in rows], [1, 2])
            self.assertEqual(failures, 2)
            self.assertNotIn("private", output.getvalue())
            self.assertIn("3 images", output.getvalue())

    def test_subset_keeps_row_numbers_and_rejects_missing_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            args = SimpleNamespace(games=folder, rows=[2, 5], details=False)
            with zipfile.ZipFile(folder / "private.zip", "w") as z:
                z.writestr("first.nes", b"first")
                z.writestr("second.nes", b"second")
            rom = folder / "image.nes"
            with contextlib.redirect_stdout(io.StringIO()) as output:
                with patch.object(sweep, "measure", return_value=(0, 1001, 1)):
                    rows, failures = sweep.sweep(args, rom)
            self.assertEqual(rom.read_bytes(), b"second")
            self.assertEqual(rows, [(1001, 2, 0, 1)])
            self.assertEqual(failures, 1)
            self.assertIn("Subset", output.getvalue())
            self.assertIn("row 5 missing", output.getvalue())

    def test_check_only_and_missing_or_different_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            args = SimpleNamespace(exe="new", against="old", frames=1, repeat=3, seed=0,
                                   check=False, check_only=True)

            def fake(exe, command):
                if command[0] == "info":
                    return b"region: pal\nmapper: 4\n", 1
                draw = "--wav" in command
                ref = "--coverage" in command
                out = b"frames: 1\nexact: 0 + 1/50 s\n"
                data = b"bad" if failure == "headless" and not draw else b"state"
                if exe == "old" and failure == "old":
                    data = b"different"
                (folder / "end.state").write_bytes(data)
                if draw:
                    if ref or failure != "missing":
                        mismatch = failure == "audio" and not ref or failure == "old sound" and exe == "old"
                        sound = b"noise" if mismatch else b"sound"
                        (folder / "audio.wav").write_bytes(sound)
                    out += b"sha256=bad\n" if failure == "picture" and not ref else b"sha256=abc\n"
                return out, 1

            with patch.object(sweep, "execute", side_effect=fake) as calls:
                failure = None
                self.assertEqual(sweep.measure(args, folder / "game.nes"), (4, None, None))
                self.assertEqual(calls.call_count, 6)
                for failure in ("headless", "missing", "audio", "picture", "old", "old sound"):
                    with self.subTest(failure=failure), self.assertRaises((OSError, ValueError)):
                        sweep.measure(args, folder / "game.nes")
