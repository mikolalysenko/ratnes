"""Planning measurements against known synthetic joint books."""
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from tests.compact_book import compact, compact_parts, number
from tests.test_lift_joint import make_joint, pack_joint
from tests.test_lift_sums import timers_joint
from tests.test_lift_terms import walk_joint
from tools.liftcheck import bookstats


class BookStats(unittest.TestCase):
    def test_signed_changes(self):
        for v in (0, 191, 192, 16319, 16320, 0xffffffff):
            for flags, change in ((4, v), (8, -v)):
                data = bytes([flags]) + number(v) + b"\0"
                reader = bookstats.Reader(data)
                self.assertEqual(reader.row(False), change)
                self.assertEqual(reader.row(True), 0)
                self.assertEqual(reader.pos, len(data))
        for flags, sums in ((12, True), (64, False), (128, True)):
            with self.assertRaises(ValueError):
                bookstats.Reader(bytes([flags, 0, 0])).row(sums)

    def test_change_skips_match_all_tag_widths(self):
        for width in (1, 2):
            values = [0, 191, 192, 447, 16319, 16320, 0xFFFFFFFF]
            edits = []
            for base in (0, 188, 192, 16316, 16320, 0xFFFFFFFC):
                for kind in range(4):
                    fields = (1, 0, 1 + width, 1 + width)[kind]
                    for value in values:
                        edits.append(number(base + kind) + number(value) * fields)
            stream = number(len(edits)) + b"".join(edits)
            reader = bookstats.Reader(stream + b"!")
            reader.changes(width)
            self.assertEqual(reader.pos, len(stream))
            for size in range(len(stream)):
                with self.assertRaises(ValueError):
                    bookstats.Reader(stream[:size]).changes(width)

    def test_delete_runs_stop_at_declared_count(self):
        # Include characters that have a special meaning in byte patterns.
        run = bytes(range(1, 192, 4)) * 5
        for n in (7, 8, 9, 191, 192, len(run)):
            data = number(n) + run[:n]
            reader = bookstats.Reader(data + b"\x01\x05\x09")
            reader.changes(2)
            self.assertEqual(reader.pos, len(data))
            with self.assertRaises(ValueError):
                bookstats.Reader(data[:-1]).changes(2)

    def test_write_ranges_and_following_changes(self):
        data = number(3) + b"".join(map(number, (0, 1, 192, 16319, 16320, 0xFFFFFFFF)))
        data += number(1) + number(2) + number(195) + number(16321)
        reader = bookstats.Reader(data + b"\x00")
        reader.writes()
        self.assertEqual(reader.pos, len(data))
        for size in range(len(data)):
            with self.assertRaises(ValueError):
                bookstats.Reader(data[:size]).writes()

    def test_counts_include_every_side_and_contract(self):
        for version, joint in enumerate([make_joint(), walk_joint(), timers_joint()], 5):
            with self.subTest(version=version):
                data = compact(pack_joint(joint))
                report = bookstats.measure(data, 16, None)
                listings = [(len(c.rows), i, j) for i, side in enumerate(joint.sides)
                            for j, c in enumerate(side.contracts)]
                self.assertEqual(report["format"], version)
                self.assertEqual(report["contracts"], len(listings))
                self.assertEqual(report["bonds"], len(joint.bonds))
                self.assertEqual(report["sides"], len(joint.sides))
                exits = sum(len(c.exits) for side in joint.sides for c in side.contracts)
                self.assertEqual(report["exits"], exits)
                self.assertEqual(report["rows"], sum(n for n, _, _ in listings))
                top = sorted(listings, key=lambda t: -t[0])[:16]
                self.assertEqual([(r["rows"], r["side"], r["contract"]) for r in report["largest"]], top)
                self.assertEqual(report["largest"][-1]["concurrent_rows"], sum(t[0] for t in top))

    def test_one_large_listing_can_exhaust_a_row_budget(self):
        data = compact(pack_joint(timers_joint()))
        top = bookstats.measure(data, 3, None)["largest"]
        self.assertEqual(len(top), 3)
        self.assertGreater(top[-1]["rows"], 0)
        for i, row in enumerate(top):
            budget = row["concurrent_rows"]
            self.assertEqual(bookstats.measure(data, 3, budget)["fitting_threads"], i + 1)
            self.assertEqual(bookstats.measure(data, 3, budget - 1)["fitting_threads"], i)

    def test_bad_layout_produces_no_estimate(self):
        plain = pack_joint(make_joint())
        parts = compact_parts(plain)
        data = compact(plain)
        start = len(data) - len(parts["rows"])
        high = struct.pack("<I", 0xFFFFFFFF)
        for bad in (plain, b"", data[:8], data[:start - 1], data[:-1], data + b"!",
                    data[:start] + high + data[start + 4:],
                    data[:start + 4] + high + data[start + 8:]):
            with self.assertRaises(ValueError):
                bookstats.measure(bad, 4, None)

    def test_cli_binds_measurements_to_file_hashes(self):
        with tempfile.TemporaryDirectory() as folder:
            paths = [Path(folder) / name for name in ("first", "second")]
            for path, joint in zip(paths, (walk_joint(), make_joint())):
                path.write_bytes(compact(pack_joint(joint)))
            cmd = [sys.executable, "-B", bookstats.__file__, "--threads", "2", "--row-budget", "500"]
            result = subprocess.run([*cmd, *paths], check=True, capture_output=True, text=True)
            rows = [json.loads(s) for s in result.stdout.splitlines()]
            self.assertEqual([r["file"] for r in rows], list(map(str, paths)))
            for row, path in zip(rows, paths):
                self.assertEqual(row["sha256"], hashlib.sha256(path.read_bytes()).hexdigest())
            paths[1].write_bytes(b"bad")
            result = subprocess.run([*cmd, *paths], capture_output=True, text=True)
            self.assertEqual((result.returncode, result.stdout), (2, ""))
            for threads, budget in ((0, None), (17, 100), (2, -1)):
                with self.assertRaises(ValueError):
                    bookstats.profile(paths[0], threads, budget)
