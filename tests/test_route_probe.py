"""Find useful goal bytes by comparing button presses from the same state."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from harness import RATNES

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.sentar.demo import sprite_rom


class ProbeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="probe game ")
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.cart = self.folder / "dots.nes"
        self.cart.write_bytes(sprite_rom())

    def probe(self, *args, status=0, table=False):
        cmd = [sys.executable, "-B", ROOT / "tools/route/route.py", "probe", self.cart, "--ratnes", RATNES, *args]
        if not table:
            cmd.append("--json")
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=60,
                           env=dict(os.environ, CC="no-compiler-here"))
        self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(p.returncode, status, p.stdout + p.stderr)
        if status:
            return p.stderr
        return p.stdout if table else json.loads(p.stdout)

    def test_demo_goal_and_elapsed_time(self):
        sample = self.probe("--start-frames", "7", "--buttons", "A,B")
        self.assertEqual(sample["columns"], ["idle", "A", "B"])
        self.assertEqual(sample["ram"], {"0000": [0, 1, 2], "0200": [64, 96, 64], "0204": [64, 64, 96]})
        out = self.probe("--start-frames", "7", "--buttons", "B,A", "--limit", "1", table=True)
        self.assertIn("1 of 3", out)
        self.assertEqual(out.splitlines()[2].split(), ["0000", "00", "02", "01"])
        self.assertNotIn("0200", out)

    def test_hold_and_release(self):
        out = self.probe("--buttons", "R,RA", "--hold", "3")
        self.assertEqual(out["start"], 60)
        self.assertEqual(out["ram"]["0001"], [0, 128, 129])
        out = self.probe("--buttons", "R,RA", "--hold", "3", "--after", "1")
        self.assertEqual(out["ram"], {"0001": [0, 128, 129]})
        out = self.probe("--buttons", "R,RA", "--after", "2", table=True)
        self.assertIn("Try --scan 600", out)

    def test_scan_uses_only_idle_between_probes(self):
        out = self.probe("--start-frames", "0", "--buttons", "A,B", "--scan", "60")
        start = out["start"]
        self.assertGreater(start, 0)
        self.assertLess(start, 7)
        self.assertEqual(out["ram"]["0000"], [0, 1, 2])
        self.assertEqual(out, self.probe("--start-frames", str(start), "--buttons", "A,B"))
        before = self.probe("--start-frames", "0", "--buttons", "A,B", "--scan", str(start - 1))
        self.assertEqual(before["total"], 0)
        self.assertEqual(before["start"], start - 1)

    def test_no_difference_across_many_snapshots(self):
        out = self.probe("--start-frames", "10", "--buttons", "A", "--after", "2", "--scan", "901")
        self.assertEqual(out["total"], 0)
        self.assertEqual(out["start"], 910)

    def test_two_players(self):
        self.cart.write_bytes(sprite_rom(two_players=True))
        out = self.probe("--start-frames", "7", "--buttons", "A,-/B,A/B,-,A")
        self.assertEqual(out["columns"], ["idle", "A", "-/B", "A/B"])
        self.assertEqual(out["ram"]["0000"], [0, 1, 32, 33])

    def test_start_movie(self):
        movie = self.folder / "start.rnm"
        movie.write_text("rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\n"
                         "port0 gamepad\nport1 gamepad\nport2 none\n" + "f . .......A ........\n" * 10)
        out = self.probe("--start-movie", movie, "--buttons", "A,B")
        self.assertEqual(out["start"], 10)
        self.assertNotIn("0001", out["ram"])
        out = self.probe("--start-movie", movie, "--start-frames", "7", "--buttons", "A,B")
        self.assertEqual(out["start"], 7)
        self.assertEqual(out["ram"]["0000"], [0, 1, 2])
        self.assertIn("movie ended", self.probe("--start-movie", movie, "--start-frames", "11", status=2))

    def test_invalid(self):
        for flag, val in (("--buttons", "-"), ("--buttons", "A/B/R"), ("--buttons", "R,"),
                          ("--buttons", "X"), ("--hold", "0"), ("--after", "-1"),
                          ("--limit", "2049"), ("--start-frames", "-1"), ("--scan", "-1")):
            with self.subTest(flag=flag, value=val):
                self.assertIn("route:", self.probe(flag, val, status=2))
