"""Offline checks of the published metadata and the replay guards."""
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import replay


class Checkpoints(unittest.TestCase):
    def test_all_checkpoints(self):
        checkpoints = sorted(replay.HERE.glob("[0-9]*.json"))
        self.assertTrue(checkpoints)
        for path in checkpoints:
            with self.subTest(name=path.name):
                replay.load(int(path.stem))

    def test_ground_extensions(self):
        records = [
            (2322, 2321, 13, 2440301835,
             "d4afcdfafb2ba36d4be1788f27b2dfb317bdf190e63646748278d831ad6609dd"),
            (2329, 2322, 16, 2672529237,
             "f078a0eef3cc4357813d3b9214de4dc26aa0c15c095daf13a26bafe09b0f44e1"),
        ]
        for n, previous, count, size, digest in records:
            with self.subTest(bound=n):
                before = {h for _, _, h in replay.load(previous)["files"]}
                record = replay.load(n)
                new = [b for _, b, h in record["files"] if h not in before]
                self.assertEqual((len(new), sum(new)), (count, size))
                self.assertEqual(record["manifest_sha256"], digest)
                claim = record["checks"]["claim"]
                self.assertEqual(claim["args"].count("--gate-joint") + 7, len(record["files"]))
                self.assertNotIn("--receipts", claim["args"])
                self.assertIn(f"entry_l_min=152 remaining={n - 152} ", claim["result"])
                self.assertIn("initial_shifts=any tables=1 exits=0", claim["result"])

    def test_2321_inputs(self):
        previous = {h for _, _, h in replay.load(2319)["files"]}
        record = replay.load(2321)
        new = [size for _, size, h in record["files"] if h not in previous]
        self.assertEqual((len(record["files"]), len(new), sum(new)), (121, 13, 2401422777))
        self.assertEqual(record["manifest_sha256"],
                         "33e4f3eaa4f099b44b7855c343f235f4ef0542dcb492f9dbc7d5bed7741b5b25")
        claim = record["checks"]["claim"]
        self.assertEqual(claim["args"].count("--gate-joint"), 114)
        self.assertNotIn("--receipts", claim["args"])
        self.assertIn("entry_l_min=152 remaining=2169 ", claim["result"])
        self.assertIn("initial_shifts=any tables=1 exits=0", claim["result"])

    def test_2319_inputs(self):
        previous = {h for _, _, h in replay.load(2275)["files"]}
        record = replay.load(2319)
        new = [size for _, size, h in record["files"] if h not in previous]
        self.assertEqual((len(record["files"]), len(new), sum(new)), (118, 24, 3172816537))
        claim = record["checks"]["claim"]
        self.assertEqual(claim["args"].count("--gate-joint"), 111)
        self.assertNotIn("--receipts", claim["args"])
        self.assertIn("entry_l_min=152 remaining=2167 ", claim["result"])
        self.assertIn("initial_shifts=any tables=1 exits=0", claim["result"])

    def test_431_inputs(self):
        previous = {h for _, _, h in replay.load(430)["files"]}
        current = replay.load(431)
        self.assertEqual(current["manifest_sha256"],
                         "e57b61197fc02a5638011f556b25c73873e9339d5e4ac65a2b22a7a5f5b18ccf")
        self.assertEqual(sum(row[1] for row in current["files"]), 6885494802)
        needed = [size for _, size, sha in current["files"] if sha not in previous]
        self.assertEqual((len(needed), sum(needed)), (22, 2248609354))

    def test_compact_checkpoints(self):
        checkpoints = sorted((replay.HERE / "compact").glob("[0-9]*.json"))
        self.assertTrue(checkpoints)
        for path in checkpoints:
            with self.subTest(name=path.name):
                original = replay.load(int(path.stem))
                compact = replay.load(int(path.stem), compact=True)
                self.assertNotEqual(compact["manifest_sha256"], original["manifest_sha256"])
                for case in replay.CASES:
                    self.assertEqual(compact["checks"][case]["result"],
                                     original["checks"][case]["result"])

    def test_compact_435_inputs(self):
        original = replay.load(435)
        compact = replay.load(435, compact=True)
        self.assertEqual(compact["manifest_sha256"],
                         "a11d391b435f1f9513bcace9b42f4569d6346787cd92393a5755a77da909d720")
        self.assertEqual(compact["checker_sha256"], original["checker_sha256"])
        self.assertEqual((len(compact["files"]), len(compact["joint_order"])), (105, 89))
        command = [sys.executable, "-B", str(replay.HERE / "replay.py"), "435", "--compact"]
        self.assertEqual(subprocess.check_output(command + ["--manifest"]), replay.manifest(compact))
        lines = subprocess.check_output(command + ["--from-lower", "435"], text=True).splitlines()
        self.assertEqual(lines, [
            "435 frames (compact), 105 inputs, 10,381,013,616 bytes",
            "Absent from 435 by digest: 44 inputs, 3,399,175,717 bytes",
            "Checker not run",
        ])

    def test_missing_compact_record_never_uses_original(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(replay, "HERE", Path(folder)):
            (Path(folder) / "435.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(FileNotFoundError):
                replay.load(435, compact=True)

    def test_432_inputs(self):
        previous = {h for _, _, h in replay.load(431)["files"]}
        current = replay.load(432)
        self.assertEqual(current["manifest_sha256"],
                         "66976d26bbc11e334e4bafa17231edb3bafeca8e799ebd4bf08ade3f88076af7")
        self.assertEqual(len(current["files"]), 113)
        self.assertEqual(sum(row[1] for row in current["files"]), 6582102902)
        needed = [size for _, size, sha in current["files"] if sha not in previous]
        self.assertEqual((len(needed), sum(needed)), (22, 1779728040))

    def test_controls(self):
        record = replay.load(431)
        claim = replay.arguments(record, "claim")
        for case, changes in [("more", 5), ("fact", 1)]:
            other = replay.arguments(record, case)
            self.assertEqual(len(claim), len(other))
            self.assertEqual(sum(x != y for x, y in zip(claim, other)), changes)

    def test_metadata_changes(self):
        record = replay.load(431)
        for key in ["files", "joint_order", "checks"]:
            with self.subTest(key=key):
                changed = copy.deepcopy(record)
                if key == "checks":
                    changed[key]["more"]["result"] = changed[key]["claim"]["result"]
                else:
                    changed[key].reverse()
                with patch.object(Path, "read_text", return_value=json.dumps(changed)):
                    with self.assertRaises(ValueError):
                        replay.load(431)

    def test_modified_input(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "file"
            path.write_bytes(b"abc")
            record = {"files": [[path.name, 3, replay.sha256(path)]]}
            replay.check_files(record, path.parent)
            path.write_bytes(b"abd")
            with self.assertRaisesRegex(ValueError, "digest mismatch"):
                replay.check_files(record, path.parent)
            path.write_bytes(b"ab")
            with self.assertRaisesRegex(ValueError, "size mismatch"):
                replay.check_files(record, path.parent)

    def chain_records(self):
        found = [json.loads(path.read_text(encoding="utf-8"))
                 for path in sorted(replay.HERE.glob("[0-9]*.json"))]
        found = [record for record in found if record["version"] == 2]
        self.assertTrue(found)
        return found

    def test_chain_controls(self):
        for record in self.chain_records():
            claim = replay.arguments(record, "claim")
            higher = 3 if replay.raises_first_book(record) else 2
            for case, changes in [("more", higher), ("fact", 1)]:
                with self.subTest(lower=record["lower"], case=case):
                    other = replay.arguments(record, case)
                    self.assertEqual(len(claim), len(other))
                    self.assertEqual(sum(x != y for x, y in zip(claim, other)), changes)

    def test_chain_claim_is_not_taken_from_the_record(self):
        """Another claim with a digest that fits it must still be refused."""
        def swap(old, new):
            return lambda args: [new if arg == old else arg for arg in args]
        for record in self.chain_records():
            lower = record["lower"]
            for change in [
                swap(str(lower - 152), str(lower - 153)),
                swap("152", "151"),
                swap(replay.GOALS, "0770&FF=02"),
                swap(replay.VIA, "0770&FF=01"),
                swap(replay.PRG, "0" * 64),
                swap("--jobs", "--remaining"),
                swap("--expect-dmc-silent", "--silent"),
                lambda args: args[:-2],
                lambda args: args + ["--gates"],
                lambda args: args[:-len(replay.EXPECT)] + ["/tmp/x"] + args[-len(replay.EXPECT):],
            ]:
                changed = copy.deepcopy(record)
                check = changed["checks"]["claim"]
                check["args"] = change(check["args"])
                self.assertNotEqual(check["args"], record["checks"]["claim"]["args"])
                digest = hashlib.sha256("\0".join(check["args"]).encode()).hexdigest()
                check["args_sha256"] = digest
                with patch.object(Path, "read_text", return_value=json.dumps(changed)):
                    with self.assertRaises(ValueError):
                        replay.load(lower)

    def raised_record(self):
        """The record of 2,051 as if its higher claim had raised the first book's promise as well."""
        record = replay.load(2051)
        args = record["checks"]["more"]["args"]
        args[args.index("--gates") + 2] = "more.rlg"
        record["files"] = sorted(record["files"] + [["more.rlg", 1, "0" * 64]])
        record["checks"]["more"]["result"] = (
            "rejected: gate=0 row=0 exit=0: the price does not leave enough of the claim "
            f"[{replay.value_of_first(args, '--gate-joint')}]")
        return record

    @staticmethod
    def sealed(record):
        """All digests made anew, so that a record can only be refused for what it says."""
        for check in record["checks"].values():
            check["args_sha256"] = hashlib.sha256("\0".join(check["args"]).encode()).hexdigest()
        record["manifest_sha256"] = hashlib.sha256(replay.manifest(record)).hexdigest()
        return json.dumps(record)

    def test_a_higher_claim_may_raise_the_first_book(self):
        self.assertFalse(replay.raises_first_book(replay.load(2051)))
        self.assertFalse(replay.raises_first_book(replay.load(431)))
        good = self.raised_record()
        self.assertTrue(replay.raises_first_book(good))
        line = good["checks"]["more"]["result"]
        for result, holds in [
            (line, True),
            (line.replace("row=0 exit=0", "row=31 exit=7"), True),
            (line.replace("gate=0", "gate=5"), False),
            (line.replace("price", "set"), False),
            (line.replace("[book-0.rltj]", "[book-1.rltj]"), False),
            (line.replace(" exit=0", ""), False),
            ("rejected: gate=0 row=0: the price does not leave enough of the claim [more.rlg]", False),
        ]:
            with self.subTest(result=result):
                record = self.raised_record()
                record["checks"]["more"]["result"] = result
                with patch.object(Path, "read_text", return_value=self.sealed(record)):
                    if holds:
                        replay.load(2051)
                    else:
                        with self.assertRaisesRegex(ValueError, "more result differs"):
                            replay.load(2051)

    def test_a_higher_claim_changes_nothing_else(self):
        for old, new in [("book-3.rltj", "book-4.rltj"), ("more.rlft", "chain.rlft")]:
            with self.subTest(old=old):
                record = self.raised_record()
                args = record["checks"]["more"]["args"]
                args[args.index(old)] = new
                with patch.object(Path, "read_text", return_value=self.sealed(record)):
                    with self.assertRaisesRegex(ValueError, "more than its numbers"):
                        replay.load(2051)

    @patch("replay.subprocess.run")
    def test_a_raised_claim_may_fail_at_any_way_out_of_the_first_book(self, run):
        record = self.raised_record()
        lines = {case: record["checks"][case]["result"] for case in replay.CASES}
        short = lines["more"]
        for line, holds in [(short, True), (short.replace("row=0 exit=0", "row=12 exit=3"), True),
                            (short.replace("price", "set"), False), (lines["claim"], False)]:
            said = dict(lines, more=line)
            run.side_effect = [subprocess.CompletedProcess([], int(case != "claim"),
                                                           (said[case] + "\n").encode())
                               for case in replay.CASES]
            with self.subTest(line=line), patch("builtins.print"), \
                    patch("replay.sha256", return_value=record["checker_sha256"]):
                if holds:
                    replay.replay(record, Path("."), Path("liftcheck"), Path("image"), 7)
                else:
                    with self.assertRaisesRegex(ValueError, "more returned"):
                        replay.replay(record, Path("."), Path("liftcheck"), Path("image"), 7)

    def test_threads_change_nothing_else(self):
        for record in self.chain_records():
            for case in replay.CASES:
                with self.subTest(lower=record["lower"], case=case):
                    args = replay.run_arguments(record, case, 5)
                    at = args.index("--threads")
                    self.assertEqual(args[at + 1], "5")
                    self.assertEqual(args[:at] + args[at + 2:], replay.arguments(record, case))
        old = replay.load(431)
        self.assertEqual(replay.run_arguments(old, "claim", 5), replay.arguments(old, "claim"))

    @patch("replay.subprocess.run")
    def test_a_chain_is_replayed_with_the_threads(self, run):
        record = replay.load(self.chain_records()[-1]["lower"])
        run.side_effect = [
            subprocess.CompletedProcess([], int(case != "claim"),
                                        (record["checks"][case]["result"] + "\n").encode())
            for case in replay.CASES]
        with patch("replay.sha256", return_value=record["checker_sha256"]), patch("builtins.print"):
            replay.replay(record, Path("."), Path("liftcheck"), Path("image"), 7)
        self.assertEqual(run.call_count, 3)
        for call in run.call_args_list:
            command = call.args[0]
            self.assertEqual(command[command.index("--threads") + 1], "7")

    @patch("replay.subprocess.run")
    def test_another_checker_has_to_be_named_in_the_record(self, run):
        record = replay.load(2020)
        lines = [subprocess.CompletedProcess([], int(case != "claim"),
                                             (record["checks"][case]["result"] + "\n").encode())
                 for case in replay.CASES]
        self.assertEqual(len(record["also_checked_by"]), 1)
        for sha in replay.checkers(record):
            run.side_effect = lines
            with patch("replay.sha256", return_value=sha), patch("builtins.print"):
                replay.replay(record, Path("."), Path("liftcheck"), Path("image"), 7)
        self.assertEqual(run.call_count, 6)
        old = replay.load(1965)
        self.assertEqual(replay.checkers(old), [old["checker_sha256"]])
        with patch("replay.sha256", return_value=record["also_checked_by"][0]):
            with self.assertRaisesRegex(ValueError, "checker digest"):
                replay.replay(old, Path("."), Path("liftcheck"), Path("image"), 7)
        self.assertEqual(run.call_count, 6)

    @patch("replay.subprocess.run")
    def test_replay_requires_exact_controls(self, run):
        record = replay.load(431)
        root = Path(".")
        binary = root / "liftcheck"
        image = root / "image"
        with patch("replay.sha256", return_value="0" * 64):
            with self.assertRaisesRegex(ValueError, "checker digest"):
                replay.replay(record, root, binary, image)
            run.assert_not_called()
        with patch("replay.sha256", return_value=record["checker_sha256"]), patch("builtins.print"):
            for failure in (None, "unexpected reason", "accepted"):
                replies = []
                for case in replay.CASES:
                    status = int(case != "claim")
                    line = replay.verdict(431, case) + "\n"
                    if case == "fact" and failure:
                        if failure == "accepted":
                            status = 0
                        else:
                            line = "another rejection\n"
                    replies.append(subprocess.CompletedProcess([], status, line.encode()))
                run.side_effect = replies
                if failure:
                    with self.assertRaisesRegex(ValueError, "fact returned"):
                        replay.replay(record, root, binary, image)
                else:
                    replay.replay(record, root, binary, image)
                    self.assertEqual(run.call_count, 3)

    def test_all_unfinished_records(self):
        found = sorted((replay.HERE / "unfinished").glob("[0-9]*.json"))
        self.assertTrue(found)
        for path in found:
            with self.subTest(name=path.name):
                record = replay.load(int(path.stem), unfinished=True)
                claim = replay.arguments(record, "claim")
                for case, changes in [("more", 2), ("fact", 1)]:
                    other = replay.arguments(record, case)
                    self.assertEqual(len(claim), len(other))
                    self.assertEqual(sum(x != y for x, y in zip(claim, other)), changes)
                with self.assertRaises((ValueError, FileNotFoundError)):
                    replay.load(int(path.stem))

    REFUSED = ("rejected: abstract successor not covered by witness targets (condition 2) "
               "[successor without a row table=0 book=0 row=4195 pc=$%s node=24 target=0] "
               "[book-%d.rltj]")

    def unfinished_record(self):
        """A record of the other statement, made from a chain on file."""
        record = copy.deepcopy(self.chain_records()[-1])
        lower, checks = record["lower"], record["checks"]
        checks["real"] = copy.deepcopy(checks["claim"])
        checks["real"]["result"] = self.REFUSED % ("B2FD", 41)
        for case in replay.CASES:
            checks[case]["args"][-1] = replay.COPY_PRG
            checks[case]["result"] = checks[case]["result"].replace(replay.PRG, replay.COPY_PRG)
        for check in checks.values():
            check["args_sha256"] = hashlib.sha256("\0".join(check["args"]).encode()).hexdigest()
        return dict(record, copy=True), lower

    def test_unfinished_records_are_kept_apart(self):
        record, lower = self.unfinished_record()
        with patch.object(Path, "read_text", return_value=json.dumps(record)):
            self.assertEqual(replay.load(lower, unfinished=True)["lower"], lower)
            with self.assertRaisesRegex(ValueError, "other statement"):
                replay.load(lower)
        plain = json.dumps(self.chain_records()[-1])
        with patch.object(Path, "read_text", return_value=plain):
            with self.assertRaisesRegex(ValueError, "other statement"):
                replay.load(lower, unfinished=True)

    def test_unfinished_record_names_the_right_games(self):
        """Only the control with the real game may name it, and it must fail at the one place."""
        record, lower = self.unfinished_record()
        for case, prg in [("claim", replay.PRG), ("more", replay.PRG), ("fact", replay.PRG),
                          ("real", replay.COPY_PRG)]:
            changed = copy.deepcopy(record)
            check = changed["checks"][case]
            check["args"][-1] = prg
            check["args_sha256"] = hashlib.sha256("\0".join(check["args"]).encode()).hexdigest()
            with self.subTest(case=case):
                with patch.object(Path, "read_text", return_value=json.dumps(changed)):
                    with self.assertRaisesRegex(ValueError, "another game"):
                        replay.load(lower, unfinished=True)
        def swap(old, new):
            return lambda args: [new if arg == old else arg for arg in args]
        for change in [lambda args: args[:-1] + ["--jobs"] + args[-1:],
                       swap(str(lower - 152), str(lower - 153)),
                       swap("book-0.rltj", "book-1.rltj")]:
            changed = copy.deepcopy(record)
            check = changed["checks"]["real"]
            check["args"] = change(check["args"])
            check["args_sha256"] = hashlib.sha256("\0".join(check["args"]).encode()).hexdigest()
            with patch.object(Path, "read_text", return_value=json.dumps(changed)):
                with self.assertRaises(ValueError):
                    replay.load(lower, unfinished=True)
        for line in [self.REFUSED % ("B2F0", 41), record["checks"]["claim"]["result"],
                     record["checks"]["more"]["result"]]:
            changed = copy.deepcopy(record)
            changed["checks"]["real"]["result"] = line
            with patch.object(Path, "read_text", return_value=json.dumps(changed)):
                with self.assertRaisesRegex(ValueError, "changed instruction"):
                    replay.load(lower, unfinished=True)

    def image(self):
        """A made-up game: its digests stand in for the real ones."""
        program = bytes(range(256)) * 128
        at = replay.COPY_AT - 0x8000
        changed = program[:at] + replay.COPY_CODE + program[at + len(replay.COPY_CODE):]
        digests = [hashlib.sha256(x).hexdigest() for x in (program, changed)]
        return b"NES\x1a\x02\x01" + bytes(10) + program + bytes(8192), digests

    def test_copy_changes_one_instruction(self):
        image, (real, changed) = self.image()
        with patch.object(replay, "PRG", real), patch.object(replay, "COPY_PRG", changed):
            made = replay.copy_of(image)
            self.assertEqual(len(made), len(image))
            self.assertEqual([i for i in range(len(image)) if made[i] != image[i]],
                             [16 + replay.COPY_AT - 0x8000 + i for i in range(3)])
            for bad in [image[:40] + b"?" + image[41:], b"NES?" + image[4:], image[:100]]:
                with self.assertRaises((ValueError, IndexError)):
                    replay.copy_of(bad)

    @patch("replay.subprocess.run")
    def test_unfinished_replay_uses_the_copy(self, run):
        """Three runs with the copy and one with the untouched file, which stays as it is."""
        record, _ = self.unfinished_record()
        image, (real, changed) = self.image()
        seen = []

        def answer(cmd, **_):
            case = replay.cases(record)[len(seen)]
            seen.append(Path(cmd[1]).read_bytes())
            line = record["checks"][case]["result"] + "\n"
            return subprocess.CompletedProcess([], int(case != "claim"), line.encode())
        run.side_effect = answer
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "game.nes"
            path.write_bytes(image)
            with patch.object(replay, "PRG", real), patch.object(replay, "COPY_PRG", changed):
                made = replay.copy_of(image)
                with patch("replay.sha256", return_value=record["checker_sha256"]), \
                        patch("replay.run_arguments", return_value=[]), patch("builtins.print"):
                    replay.replay(record, Path(folder), Path("liftcheck"), path)
            self.assertEqual(seen, [made, made, made, image])
            self.assertEqual(path.read_bytes(), image)

    @patch("replay.subprocess.run")
    def test_real_game_may_fail_in_any_book_but_only_there(self, run):
        record, _ = self.unfinished_record()
        for line, code, good in [
                (self.REFUSED % ("B2FD", 41) + "\n", 1, True),
                (self.REFUSED % ("B2FD", 46) + "\n", 1, True),
                (self.REFUSED % ("B2FD", 46) + "\n", 0, False),
                (self.REFUSED % ("B2F0", 41) + "\n", 1, False),
                (self.REFUSED % ("B2FD", 41) + "\nmore\n", 1, False),
                ("", 1, False), ("killed\n", 1, False)]:
            run.return_value = subprocess.CompletedProcess([], code, line.encode())
            with self.subTest(line=line, code=code), patch("builtins.print"), \
                    patch("replay.run_arguments", return_value=[]), \
                    patch("replay.cases", return_value=("real",)):
                if good:
                    replay.run_cases(record, Path("."), Path("liftcheck"), lambda case: "game", 1)
                else:
                    with self.assertRaisesRegex(ValueError, "real returned"):
                        replay.run_cases(record, Path("."), Path("liftcheck"),
                                         lambda case: "game", 1)


if __name__ == "__main__":
    unittest.main()
