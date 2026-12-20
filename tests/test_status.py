"""Unit tests for tools/status.py.

Runs tools/status.py on the real tree (never running --check, so stale docs
never fail this test suite) and exercises every counting function on small
synthetic inputs in a temporary directory.
"""

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "tools", "status.py")

SPEC = importlib.util.spec_from_file_location("status", SCRIPT)
status = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(status)


def write_file(base, rel_path, content):
    full = os.path.join(base, rel_path)
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as f:
        f.write(content)
    return full


class StatusScriptOnTree(unittest.TestCase):
    def test_script_exits_zero_and_prints_expected_keys(self):
        proc = subprocess.run(
            [sys.executable, "-B", SCRIPT],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        rows = {}
        for line in proc.stdout.splitlines():
            self.assertIn("\t", line, line)
            key, value = line.split("\t", 1)
            rows[key] = value
        for required in (
            "expected.blargg.pass",
            "expected.onscreen.pass",
            "expected.pictures.pass",
            "expected.accuracycoin.pass",
            "verdict.pass",
            "verdict.judged",
            "tasvideos.total.pass",
            "tasvideos.total.unmatched",
            "crates.count",
            "crates.fns",
            "crates.partial",
            "crates.spec_lines",
            "crates.proof_lines",
            "crates.unpinned",
            "repo.total_lines",
        ):
            self.assertIn(required, rows)
        self.assertEqual(int(rows["tasvideos.total.total"]), 156)
        self.assertEqual(
            int(rows["verdict.judged"]),
            int(rows["verdict.pass"]) + int(rows["verdict.fail"]),
        )


class StatusCountingFunctions(unittest.TestCase):
    def test_expected_verdicts_and_screen_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = write_file(
                tmp,
                "blargg.txt",
                "a.nes\tpass\n"
                "b.nes\tfail 02 extra\n"
                "c.nes\tunsupported\n"
                "d.nes\tunreadable\n",
            )
            counts = status.count_verdicts(status.load_expected(p))
            self.assertEqual(
                counts,
                {"pass": 1, "fail": 1, "unsupported": 1, "unreadable": 1, "total": 4, "judged": 2},
            )
            sp = write_file(
                tmp,
                "screen.txt",
                "one.nes\n"
                "two.nes\t# unjudged reason\n"
                "three.nes\t# another reason\n",
            )
            self.assertEqual(
                status.count_screen_file(sp),
                {"total": 3, "unjudged": 2, "bare": 1},
            )

    def test_analyze_rt_file_counts_functions_contracts_partial_and_unpinned(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = (
                "// UNPINNED comment in doc\n"
                "fn plain() -> u8 {\n"
                "    1\n"
                "}\n"
                "\n"
                "#[partial]\n"
                "pub(crate) fn guarded(x: u8) -> u8\n"
                "    requires { x < 10 }\n"
                "    ensures sem { result ≡ x }\n"
                "    ensures { result < 10 }\n"
                "{\n"
                "    // fn ignored_in_comment()\n"
                "    x\n"
                "}\n"
                "\n"
                "pub const fn helper(a: u8) -> u8\n"
                "    ensures { result ≡ a }\n"
                "{\n"
                "    a\n"
                "}\n"
            )
            p = write_file(tmp, "sample.rt", src)
            info = status.analyze_rt_file(p)
            self.assertEqual(info["rt_lines"], 20)
            self.assertEqual(info["fns"], 3)
            self.assertEqual(info["partial"], 1)
            self.assertEqual(info["ensures_fns"], 2)
            self.assertEqual(info["ensures_clauses"], 3)
            self.assertEqual(info["ensures_sem"], 1)
            self.assertEqual(info["unpinned"], 1)

    def test_tasvideos_computation_on_synthetic_expected(self):
        rows = [
            ("r1", "mapper", "blargg.txt", "m1.nes", None),
            ("r2", "mapper", "blargg.txt", "m2.nes", None),
            ("r3", "mapper", "blargg.txt", "m3.nes", None),
            ("r4", "ppu", None, None, "no verdict"),
        ]
        expected = {
            "blargg.txt": {
                "m1.nes": "pass",
                "m2.nes": "fail",
                "m3.nes": "unsupported",
            }
        }
        unnamed = {"apu": 0, "cpu": 0, "mapper": 1, "ppu": 0, "misc": 0, "demo": 0}
        cats, tot = status.compute_tasvideos(expected, rows=rows, unnamed_pass=unnamed)
        self.assertEqual(cats["mapper"], {"pass": 2, "fail": 1, "unsupported": 1, "unmatched": 0, "total": 4})
        self.assertEqual(cats["ppu"], {"pass": 0, "fail": 0, "unsupported": 0, "unmatched": 1, "total": 1})
        self.assertEqual(tot, {"pass": 2, "fail": 1, "unsupported": 1, "unmatched": 1, "matched": 4, "judged": 3, "total": 5})

    def test_collect_crate_stats_and_axioms(self):
        with tempfile.TemporaryDirectory() as tmp:
            write_file(
                tmp,
                "crates/alpha/src/lib.rt",
                "pub fn f(x: u8) -> u8\n    ensures { result ≡ x }\n{\n    x\n}\n",
            )
            write_file(tmp, "crates/alpha/specs/Lib.antt", "spec1\nspec2\n")
            write_file(tmp, "crates/alpha/proofs/Lib.antt", "proof1\n-- UNPINNED\naxiom bad : ℕ\n")
            write_file(tmp, "crates/alpha/BUILD.bazel", "rattle_library(name = 'alpha')\n")
            stats = status.collect_crate_stats(os.path.join(tmp, "crates"))
            self.assertEqual(
                stats["alpha"],
                {
                    "rt_lines": 5,
                    "fns": 1,
                    "partial": 0,
                    "ensures_fns": 1,
                    "ensures_clauses": 1,
                    "ensures_sem": 0,
                    "spec_lines": 2,
                    "proof_lines": 3,
                    "antt_lines": 5,
                    "unpinned": 0,
                    "unpinned_antt": 1,
                    "axioms": 1,
                },
            )


if __name__ == "__main__":
    unittest.main()
