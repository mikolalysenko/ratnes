"""Unit tests for tools/pin/unpinned.py on a synthetic toy tree (no builder)."""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "pin" / "unpinned.py"


def _load_tool():
    spec = importlib.util.spec_from_file_location("unpinned_tool", TOOL)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


unpinned = _load_tool()


def _run_cli(*args: str, cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(TOOL), *args],
        cwd=str(cwd or ROOT),
        capture_output=True,
        text=True,
        timeout=30,
    )


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_toy_repo(base: Path) -> Path:
    repo = base / "repo"
    (repo / "crates" / "toy" / "src").mkdir(parents=True)
    (repo / "tests").mkdir(parents=True)

    toy_rt = textwrap.dedent("""\
        #![dialect(Rust)]
        // Comments mentioning ensures or ghost or #[total] must not trigger proof guard.
        // "requires" in a comment does not mean this file carries proofs.

        /// UNPINNED: fake scalar constant.
        pub const FAKE_PINNED_VAL: u32 = 10;

        /// UNPINNED: fake unpinned constant (ignored by tests).
        pub const FAKE_FREE_VAL: u64 = 1_234_567;

        /// UNPINNED: fake hex constant.
        pub const FAKE_HEX_VAL: u8 = 0x0C;

        /// UNPINNED: fake zero constant.
        pub const FAKE_ZERO_VAL: u8 = 0;

        /// UNPINNED: fake multi-line array table.
        const FAKE_TABLE: [u16; 5] = [
            10, 20, 30, 40, 50,
        ];

        pub fn sample(odd: bool, dot: u16, flag: &mut bool) -> u8 {
            // UNPINNED: fake if/else delay pair.
            let delay = if odd { 4 } else { 3 };
            match dot {
                // UNPINNED: fake match arm.
                745 => {}
                _ => {}
            }
            // UNPINNED: fake exact dot comparison.
            if dot == 257 {
            }
            // UNPINNED: fake range window.
            if dot >= 280 && dot <= 304 {
            }
            // UNPINNED: fake boolean default.
            *flag = false;
            delay
        }

        pub struct FakeTiming {
            /// UNPINNED: struct field comment.
            pub read_at: u64,
            pub write_at: u64,
        }

        pub fn timing() -> FakeTiming {
            FakeTiming { read_at: 5, write_at: 7 }
        }
    """)
    (repo / "crates" / "toy" / "src" / "toy.rt").write_text(toy_rt, encoding="utf-8")

    toy_test = textwrap.dedent("""\
        import os
        import re
        import unittest

        SRC = os.environ["TOY_SRC"]


        class ToyPinTests(unittest.TestCase):
            def _text(self):
                with open(os.path.join(SRC, "crates", "toy", "src", "toy.rt"), encoding="utf-8") as f:
                    return f.read()

            def test_pinned_val_is_10(self):
                text = self._text()
                m = re.search(r"pub const FAKE_PINNED_VAL: u32 = (\\d+);", text)
                self.assertIsNotNone(m)
                self.assertEqual(int(m.group(1)), 10)

            def test_hex_val_is_0x0c(self):
                text = self._text()
                m = re.search(r"pub const FAKE_HEX_VAL: u8 = (0x[0-9A-Fa-f]+);", text)
                self.assertIsNotNone(m)
                self.assertEqual(m.group(1), "0x0C")

            def test_delay_pair(self):
                text = self._text()
                self.assertIn("if odd { 4 } else { 3 }", text)
    """)
    (repo / "tests" / "test_toy.py").write_text(toy_test, encoding="utf-8")
    return repo


def _make_proved_files(repo: Path) -> None:
    proved_dir = repo / "crates" / "proved"
    (proved_dir / "src").mkdir(parents=True)
    (proved_dir / "proofs").mkdir(parents=True)
    (proved_dir / "specs").mkdir(parents=True)
    (proved_dir / "src" / "lib.rt").write_text(
        "#![dialect(Rust)]\n#![total]\n\n/// UNPINNED: proved const.\npub const P: u8 = 5;\n",
        encoding="utf-8",
    )
    (proved_dir / "src" / "helper.rt").write_text(
        "#![dialect(Rust)]\n\n/// UNPINNED: in total crate.\npub const H: u8 = 9;\n",
        encoding="utf-8",
    )
    (proved_dir / "proofs" / "Lib.antt").write_text("-- proof file\n", encoding="utf-8")
    (proved_dir / "specs" / "Spec.antt").write_text(
        "-- UNPINNED: spec note.\n", encoding="utf-8"
    )
    # Standalone file with `ensures` outside any crates/*/proofs directory.
    (repo / "crates" / "toy" / "src" / "contracted.rt").write_text(
        textwrap.dedent("""\
            #![dialect(Rust)]
            /// UNPINNED: contracted constant.
            pub const C: u8 = 4;
            pub fn f(x: u8) -> u8
                ensures { result == x }
            {
                x
            }
        """),
        encoding="utf-8",
    )


class PinToolTests(unittest.TestCase):
    def test_list_discovers_all_fake_sites_and_formats(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _make_toy_repo(Path(tmp))
            res = _run_cli("--repo-root", str(repo), "list", "--json")
            self.assertEqual(res.returncode, 0, res.stderr)
            sites = json.loads(res.stdout)
            by_const = {s["constant"]: s for s in sites}

            self.assertIn("FAKE_PINNED_VAL", by_const)
            self.assertEqual(by_const["FAKE_PINNED_VAL"]["value"], "10")
            self.assertEqual(by_const["FAKE_PINNED_VAL"]["kind"], "const_int")
            self.assertFalse(by_const["FAKE_PINNED_VAL"]["has_proofs"])

            self.assertIn("FAKE_FREE_VAL", by_const)
            self.assertEqual(by_const["FAKE_FREE_VAL"]["value"], "1_234_567")

            self.assertIn("FAKE_HEX_VAL", by_const)
            self.assertEqual(by_const["FAKE_HEX_VAL"]["value"], "0x0C")

            self.assertIn("FAKE_TABLE", by_const)
            self.assertEqual(by_const["FAKE_TABLE"]["kind"], "const_array")
            self.assertIn("10, 20, 30, 40, 50", by_const["FAKE_TABLE"]["value"])

            self.assertIn("delay", by_const)
            self.assertEqual(by_const["delay"]["value"], "4/3")
            self.assertEqual(by_const["delay"]["kind"], "if_else_pair")

            self.assertIn("arm_745", by_const)
            self.assertEqual(by_const["arm_745"]["kind"], "match_arm")

            self.assertIn("dot", by_const)
            kinds = {s["kind"] for s in sites if s["constant"] == "dot"}
            self.assertEqual(kinds, {"comparison", "range_bounds"})

            self.assertIn("*flag", by_const)
            self.assertEqual(by_const["*flag"]["value"], "false")
            self.assertEqual(by_const["*flag"]["kind"], "bool_assign")

            self.assertIn("read_at", by_const)
            self.assertEqual(by_const["read_at"]["kind"], "field_decl")

    def test_mutant_generation_preserves_formatting(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _make_toy_repo(Path(tmp))
            sites = unpinned.scan_sites(repo)
            by_const = {s.constant: s for s in sites}

            # Underscored decimal
            ms = unpinned.generate_mutants(by_const["FAKE_FREE_VAL"])
            self.assertEqual([m.label for m in ms], ["1_234_566", "1_234_568"])

            # Hex uppercase padded
            ms = unpinned.generate_mutants(by_const["FAKE_HEX_VAL"])
            self.assertEqual([m.label for m in ms], ["0x0B", "0x0D"])

            # Zero skips negative mutant
            ms = unpinned.generate_mutants(by_const["FAKE_ZERO_VAL"])
            self.assertEqual([m.label for m in ms], ["1"])

            # If/else pair ±1 and custom alts
            ms = unpinned.generate_mutants(by_const["delay"])
            self.assertEqual([m.label for m in ms], ["3/2", "5/4"])
            ms_alt = unpinned.generate_mutants(by_const["delay"], alts=["2/1", "6/5"])
            self.assertEqual([m.label for m in ms_alt], ["2/1", "6/5"])
            self.assertIn("if odd { 2 } else { 1 }", ms_alt[0].new_text)

            # Range bounds
            range_site = [s for s in sites if s.kind == "range_bounds"][0]
            ms = unpinned.generate_mutants(range_site)
            self.assertEqual([m.label for m in ms], ["lo=279", "lo=281", "hi=303", "hi=305"])

            # Array defaults to first, middle, last
            ms = unpinned.generate_mutants(by_const["FAKE_TABLE"])
            self.assertEqual(
                [m.label for m in ms],
                ["[0]=9", "[0]=11", "[2]=29", "[2]=31", "[4]=49", "[4]=51"],
            )
            ms_idx = unpinned.generate_mutants(by_const["FAKE_TABLE"], array_indices=[1])
            self.assertEqual([m.label for m in ms_idx], ["[1]=19", "[1]=21"])

            # Bool assign flips
            ms = unpinned.generate_mutants(by_const["*flag"])
            self.assertEqual([m.label for m in ms], ["true"])

    def test_explicit_target_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = _make_toy_repo(tmp_path)
            lines = (repo / "crates/toy/src/toy.rt").read_text(encoding="utf-8").splitlines()
            timing_line = next(
                i + 1 for i, ln in enumerate(lines) if "FakeTiming { read_at: 5" in ln
            )
            site, alts = unpinned._parse_target(
                repo, f"crates/toy/src/toy.rt:{timing_line}:read_at=4,6"
            )
            ms = unpinned.generate_mutants(site, alts=alts)
            self.assertEqual([m.label for m in ms], ["4", "6"])
            self.assertIn("read_at: 4, write_at: 7", ms[0].new_text)
            self.assertIn("read_at: 6, write_at: 7", ms[1].new_text)

            manifest = tmp_path / "m.json"
            manifest.write_text(
                json.dumps([
                    {
                        "file": "crates/toy/src/toy.rt",
                        "line": timing_line,
                        "name": "write_at",
                        "mutants": [{"label": "alt8", "old": "write_at: 7", "new": "write_at: 8"}],
                    }
                ]),
                encoding="utf-8",
            )
            loaded = unpinned.load_manifest(repo, manifest)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0][1][0].label, "alt8")
            self.assertIn("read_at: 5, write_at: 8", loaded[0][1][0].new_text)

    def test_mutate_batch_reports_killed_and_survived_and_leaves_source_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = _make_toy_repo(tmp_path)
            work = tmp_path / "work"
            toy_rt = repo / "crates/toy/src/toy.rt"
            before_sha = _sha256(toy_rt)
            json_out = tmp_path / "results.json"

            # Use a test command that passes TOY_SRC={src} so the test inspects the
            # mutated copy in work/src, never the original repo.
            res = _run_cli(
                "--repo-root", str(repo),
                "mutate",
                "--select", "FAKE_PINNED_VAL",
                "--select", "FAKE_FREE_VAL",
                "--select", "FAKE_HEX_VAL",
                "--select", "delay",
                "--build-targets", "none",
                "--test-cmd", f"TOY_SRC={{src}} {sys.executable} -B -m unittest discover -s {{src}}/tests -p test_toy.py",
                "--work", str(work),
                "--json-out", str(json_out),
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertEqual(_sha256(toy_rt), before_sha)

            results = json.loads(json_out.read_text(encoding="utf-8"))
            by_key = {(r["constant"], r["mutant"]): r for r in results}

            self.assertEqual(by_key[("FAKE_PINNED_VAL", "9")]["status"], "KILLED")
            self.assertIn("test_pinned_val_is_10", " ".join(by_key[("FAKE_PINNED_VAL", "9")]["killed_by"]))
            self.assertEqual(by_key[("FAKE_PINNED_VAL", "11")]["status"], "KILLED")

            self.assertEqual(by_key[("FAKE_FREE_VAL", "1_234_566")]["status"], "SURVIVED")
            self.assertEqual(by_key[("FAKE_FREE_VAL", "1_234_568")]["status"], "SURVIVED")

            self.assertEqual(by_key[("FAKE_HEX_VAL", "0x0B")]["status"], "KILLED")
            self.assertEqual(by_key[("delay", "3/2")]["status"], "KILLED")
            self.assertEqual(by_key[("delay", "5/4")]["status"], "KILLED")

            # Human table should mention both KILLED and SURVIVED and the summary.
            self.assertIn("KILLED", res.stdout)
            self.assertIn("SURVIVED", res.stdout)
            self.assertIn("Summary (8 mutant(s)): KILLED=6, SURVIVED=2", res.stdout)

    def test_refuses_work_dir_inside_source_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _make_toy_repo(Path(tmp))
            res = _run_cli(
                "--repo-root", str(repo),
                "mutate",
                "--select", "FAKE_PINNED_VAL",
                "--build-targets", "none",
                "--test-cmd", "true",
                "--work", str(repo / "inside_work"),
            )
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("outside source tree", res.stderr)

    def test_refuses_proof_carrying_files_unless_asked(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = _make_toy_repo(tmp_path)
            _make_proved_files(repo)

            for sel in ("P", "H", "C", "crates/proved/specs/Spec.antt:1"):
                with self.subTest(selector=sel):
                    res = _run_cli(
                        "--repo-root", str(repo),
                        "mutate",
                        "--select", sel,
                        "--build-targets", "none",
                        "--test-cmd", "true",
                        "--work", str(tmp_path / "work"),
                    )
                    self.assertEqual(res.returncode, 2)
                    self.assertIn("refusing to mutate proof-carrying file", res.stderr)
                    self.assertIn("--allow-proved", res.stderr)

    def test_allow_proved_runs_prover_not_tests_and_reports_broken_proofs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = _make_toy_repo(tmp_path)
            _make_proved_files(repo)
            work = tmp_path / "work"
            marker = tmp_path / "test_was_run"
            json_out = tmp_path / "proof_results.json"

            # Fake prover: fails when `C: u8 = 5`, passes when `C: u8 = 3`.
            prover = (
                f"{sys.executable} -c "
                "'import pathlib,sys; "
                "t=pathlib.Path(sys.argv[1]).read_text(); "
                "(\"C: u8 = 5\" in t) and "
                "(print(\"could not prove c_upper_bound\\nneeds.f-c_ok\\nC-returns-clause-ok\"), sys.exit(1)); "
                "sys.exit(0)' {src}/{file}"
            )
            res = _run_cli(
                "--repo-root", str(repo),
                "mutate",
                "--allow-proved",
                "--select", "C",
                "--prover-cmd", prover,
                "--test-cmd", f"touch {marker}",
                "--work", str(work),
                "--json-out", str(json_out),
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertFalse(marker.exists(), "tests must not run in --allow-proved mode")

            results = json.loads(json_out.read_text(encoding="utf-8"))
            by_mut = {r["mutant"]: r for r in results}
            self.assertEqual(by_mut["3"]["status"], "PROVED")
            self.assertEqual(by_mut["5"]["status"], "PROOF_BROKEN")
            self.assertIn("c_upper_bound", by_mut["5"]["broken_proofs"])
            self.assertIn("needs.f-c_ok", by_mut["5"]["broken_proofs"])
            self.assertIn("C-returns-clause-ok", by_mut["5"]["broken_proofs"])
            self.assertIn("Proofs Broken / Detail", res.stdout)

    def test_dependency_target_inference(self):
        self.assertEqual(unpinned.infer_build_targets(["tests/test_pin_apu.py"]), ["apucheck"])
        self.assertEqual(
            unpinned.infer_build_targets(["tests/test_pin_apu.py", "tests/test_pin_ppu.py"]),
            ["apucheck", "ppucheck"],
        )
        self.assertEqual(
            unpinned.targets_needing_rebuild(["apucheck", "ppucheck"], "crates/apu/src/frame.rt"),
            ["apucheck"],
        )
        self.assertEqual(
            unpinned.targets_needing_rebuild(["apucheck", "ppucheck"], "crates/ppu/src/lib.rt"),
            ["ppucheck"],
        )
        self.assertEqual(
            unpinned.targets_needing_rebuild(["apucheck", "ppucheck", "dev"], "crates/apu/src/frame.rt"),
            ["apucheck", "dev"],
        )

    def test_unittest_failure_parser_and_short_names(self):
        sample = textwrap.dedent("""\
            FAIL: test_a (test_pin_apu.PalTablePinTests) (index=0, period=4)
            FAIL: test_a (test_pin_apu.PalTablePinTests) (index=1, period=8)
            ERROR: test_b (test_pin_ppu.ScrollCopyPinTests.test_b)
        """)
        fails = unpinned.parse_unittest_failures(sample)
        self.assertEqual(len(fails), 3)
        r = unpinned.MutantResult(
            mutant=unpinned.Mutant(
                site=unpinned.Site(1, "toy.rt", 1, 2, "X", "1", "const_int", "const X: u8 = 1;", "", False),
                label="2",
                line=2,
                old_text="const X: u8 = 1;",
                new_text="const X: u8 = 2;",
            ),
            status="KILLED",
            killed_by=fails,
        )
        table = unpinned.format_results_table([r])
        self.assertIn(
            "test_pin_apu.PalTablePinTests.test_a, test_pin_ppu.ScrollCopyPinTests.test_b",
            table,
        )

    def test_cross_crate_batch_rebuilds_restored_target(self):
        """Regression test: switching crates must not leave a stale mutated binary."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo = tmp_path / "repo"
            (repo / "crates" / "apu" / "src").mkdir(parents=True)
            (repo / "crates" / "ppu" / "src").mkdir(parents=True)
            (repo / "tests").mkdir(parents=True)

            (repo / "crates" / "apu" / "src" / "a.rt").write_text(
                "/// UNPINNED: fake apu const.\npub const APU_VAL: u8 = 5;\n",
                encoding="utf-8",
            )
            (repo / "crates" / "ppu" / "src" / "p.rt").write_text(
                "/// UNPINNED: fake ppu const.\npub const PPU_VAL: u8 = 9;\n",
                encoding="utf-8",
            )
            # Fake Makefile that copies source files into $(OUT) as stand-in binaries.
            (repo / "Makefile").write_text(
                textwrap.dedent("""\
                    .PHONY: apucheck ppucheck
                    apucheck:
                    \t@mkdir -p $(OUT)
                    \t@cp crates/apu/src/a.rt $(OUT)/apucheck
                    ppucheck:
                    \t@mkdir -p $(OUT)
                    \t@cp crates/ppu/src/p.rt $(OUT)/ppucheck
                """),
                encoding="utf-8",
            )
            (repo / "tests" / "test_pin_fake.py").write_text(
                textwrap.dedent("""\
                    import os
                    import unittest

                    class FakeCrossCrateTests(unittest.TestCase):
                        def test_apu_is_5(self):
                            with open(os.environ["APUCHECK"], encoding="utf-8") as f:
                                self.assertIn("APU_VAL: u8 = 5;", f.read())

                        def test_ppu_is_9(self):
                            with open(os.environ["PPUCHECK"], encoding="utf-8") as f:
                                self.assertIn("PPU_VAL: u8 = 9;", f.read())
                """),
                encoding="utf-8",
            )
            work = tmp_path / "work"
            json_out = tmp_path / "cross.json"
            res = _run_cli(
                "--repo-root", str(repo),
                "mutate",
                "--select", "APU_VAL",
                "--select", "PPU_VAL",
                "--build-targets", "apucheck,ppucheck",
                "--tests", "tests/test_pin_fake.py",
                "--work", str(work),
                "--json-out", str(json_out),
            )
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            results = json.loads(json_out.read_text(encoding="utf-8"))
            by_const_mut = {(r["constant"], r["mutant"]): r for r in results}
            # Each mutant must only be killed by its own crate's test.
            self.assertEqual(
                by_const_mut[("APU_VAL", "4")]["killed_by"],
                ["test_apu_is_5 (test_pin_fake.FakeCrossCrateTests.test_apu_is_5)"]
                if any(".test_apu_is_5" in t for t in by_const_mut[("APU_VAL", "4")]["killed_by"])
                else ["test_apu_is_5 (test_pin_fake.FakeCrossCrateTests)"],
            )
            self.assertEqual(
                len(by_const_mut[("PPU_VAL", "8")]["killed_by"]),
                1,
            )
            self.assertIn(
                "test_ppu_is_9",
                by_const_mut[("PPU_VAL", "8")]["killed_by"][0],
            )
            self.assertNotIn(
                "test_apu_is_5",
                " ".join(by_const_mut[("PPU_VAL", "8")]["killed_by"]),
            )

    def test_list_on_real_repo_finds_unpinned_and_marks_proofs(self):
        res = _run_cli("list", "--json")
        self.assertEqual(res.returncode, 0, res.stderr)
        sites = json.loads(res.stdout)
        self.assertGreater(len(sites), 0)
        by_const = {s["constant"]: s for s in sites}
        for name in ("DEFAULT_LATCH_DECAY_DOTS", "NOISE_RESET_TIMER", "DMC_RESET_TIMER"):
            self.assertIn(name, by_const)
            self.assertTrue(by_const[name]["has_proofs"])


if __name__ == "__main__":
    unittest.main()
