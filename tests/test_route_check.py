"""Cross-check both planner CPUs with the executable used by the rest of the suite."""
import contextlib
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import harness
from test_clocked import game

HERE = Path(__file__).resolve().parents[1] / "tools" / "route"
sys.path.insert(0, str(HERE))
import route
import routecheck
from tools.bench import library
from tools.kit import pads


class CheckTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="game check ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.cart = self.root / "cartridge.nes"
        self.cart.write_bytes(game(31))

    def check(self, *args, status=0):
        cmd = [sys.executable, "-B", HERE / "route.py", "check", *args, "--ratnes", harness.RATNES]
        p = subprocess.run(cmd, text=True, capture_output=True, timeout=120)
        self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(p.returncode, status, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def test_sample_matches_library(self):
        path = self.root / "sample.rnm"
        path.write_text(library.movie("ntsc", 1200))
        self.assertEqual(routecheck.inputs(None, None), pads.read(path).pads)

    def test_movie_both_controllers_and_phase(self):
        harness.need_c()
        archive = self.root / "one game.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.write(self.cart, "folder/game.nes")
        path = self.root / "two.rnm"
        path.write_text(library.movie("ntsc", 80, pairs=True).replace(
            "rnm 1\n", "rnm 1\npower-on.dot-offset 2\npower-on.get-first 1\n"))
        out = self.check(archive, "--movie", path, "--frames", "60")
        self.assertIn("interpreted: 60 frames,", out)
        self.assertIn("translated: 60 frames,", out)
        self.assertEqual(out.count(", 60 frames equal"), 2)
        self.assertIn("RAM matched", out)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["cartridge.nes", "one game.zip", "two.rnm"])

    def test_incomplete_sequence(self):
        path = self.root / "one.pads"
        path.write_text("10 02\n")
        self.assertIn("movie length is 1", self.check(self.cart, "--movie", path, "--frames", "2", status=2))
        self.assertIn("between 1 and", self.check(self.cart, "--frames", "0", status=2))
        self.assertIn("between 1 and", self.check(self.cart, "--frames", "1048577", status=2))
        path = self.root / "reset.rnm"
        path.write_text("rnm 1\nf r ........ ........\n")
        self.assertIn("resets", self.check(self.cart, "--movie", path, status=2))

    def test_unrepresentable_start(self):
        path = self.root / "start.rnm"
        for key, value in (("palette", "blargg-nes"), ("get-first", "2"), ("dot-offset", "-1")):
            with self.subTest(key=key):
                path.write_text(f"rnm 1\npower-on.{key} {value}\nf . ........ ........\n")
                self.assertIn(key, self.check(self.cart, "--movie", path, status=2))

    def test_unavailable(self):
        self.cart.write_bytes(harness.ines(b"", mapper=5))
        out = self.check(self.cart, status=2)
        self.assertIn("mapper 5", out)
        self.assertIn("ratnes search", out)
        path = self.root / "bad.zip"
        path.write_bytes(b"not a zip")
        self.assertIn("zip", self.check(path, status=2).lower())

    def test_unsupported_instruction(self):
        harness.need_c()
        # Unofficial NOP at reset. The main emulator can step it.
        prg = b"\x1a\x4c\x00\x80".ljust(0x3ffa, b"\xea") + b"\x00\x80" * 3
        self.cart.write_bytes(harness.ines(prg))
        out = self.check(self.cart, "--frames", "4", status=1)
        self.assertIn("frame 0: error 1", out)
        self.assertIn("unsupported opcode", out)
        self.assertIn("ratnes search", out)
        self.assertNotIn("RAM matched", out)

    def test_detects_last_byte_of_last_frame(self):
        harness.need_c()
        original = routecheck.reference

        def altered(directory, *args):
            original(directory, *args)
            path = directory / "ref.ram"
            ram = bytearray(path.read_bytes())
            ram[-1] ^= 1
            path.write_bytes(ram)

        cmd = ["route.py", "check", str(self.cart), "--frames", "8", "--ratnes", harness.RATNES]
        out = io.StringIO()
        with patch.object(sys, "argv", cmd), patch.object(routecheck, "reference", altered), \
                contextlib.redirect_stderr(out), contextlib.redirect_stdout(out):
            self.assertEqual(route.main(), 1)
        self.assertIn("frame 7 differs", out.getvalue())
        self.assertIn("07FF=", out.getvalue())
        self.assertIn("ratnes search", out.getvalue())
        self.assertNotIn("translated:", out.getvalue())

    def test_short_trace_cannot_pass(self):
        p = subprocess.CompletedProcess(["replay"], 0, "1200 frames, 200 frames equal\n")
        with patch.object(routecheck.subprocess, "run", return_value=p):
            with self.assertRaisesRegex(ValueError, "did not compare all 1200 frames"):
                routecheck.compare(self.root, "cc", 1200, False)

    def test_interpret_only(self):
        harness.need_c()
        out = self.check(self.cart, "--interpret", "--frames", "20")
        self.assertIn(", 20 frames equal", out)
        self.assertNotIn("translated:", out)
