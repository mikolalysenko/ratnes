"""Tests for the independent Lean 4 CPU model, AnTT->Lean exporter, and differential check."""

import hashlib
import json
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest

import harness

ROOT = pathlib.Path(__file__).resolve().parents[1]
TOOLS_LEAN = ROOT / "tools" / "lean"
LEAN_DIR = ROOT / "lean"
FIXTURE_DIR = TOOLS_LEAN / "fixtures"
SUBSET_JSON = FIXTURE_DIR / "sst_nes6502_v1_subset.json"
SUBSET_LICENSE = FIXTURE_DIR / "LICENSE-65x02"
ANTT_EDGE_CASES = TOOLS_LEAN / "native_edge_cases.antt"

sys.path.insert(0, str(TOOLS_LEAN))
import export as lean_export  # noqa: E402
import validate_cpu  # noqa: E402


def _find_lake():
    """Return path to Lean 4.24.0 `lake` binary if available, else None."""
    env_bin = os.environ.get("LEAN_BIN")
    if env_bin:
        cand = pathlib.Path(env_bin) / "lake"
        if cand.is_file():
            return str(cand)
    elan_cand = (
        pathlib.Path.home()
        / ".elan"
        / "toolchains"
        / "leanprover--lean4---v4.24.0"
        / "bin"
        / "lake"
    )
    if elan_cand.is_file():
        return str(elan_cand)
    which = shutil.which("lake")
    if which:
        return which
    return None


def _encode_subset_cchk():
    data = json.loads(SUBSET_JSON.read_text(encoding="utf-8"))
    buf = bytearray(validate_cpu.HEADER_BYTES)
    cases = data["cases"]
    for entry in cases:
        buf.extend(validate_cpu.encode_case(entry["opcode"], entry["case"]))
    return bytes(buf), len(cases)


def _hash_antt_library(name, files_by_relpath):
    """Compute the line format expected by `rattle logic --logic-hashes`."""
    body = bytearray()
    rels = []
    for rel, raw in files_by_relpath:
        rels.append(rel)
        body.extend(raw)
        body.append(0)
    prefix = struct.pack("<Q", len(body))
    digest = hashlib.sha256(prefix + body).hexdigest()
    return f"{name} {digest} " + " ".join(rels)


def _find_bazel_checked_logic():
    """Locate Bazel-built `@rattle//bazel:checked_logic`, `logic.hashes`, `rattle`, and logic dirs."""
    bazel_bin = ROOT / "bazel-bin"
    if not bazel_bin.exists():
        return None
    checked_dirs = list(bazel_bin.glob("external/*rattle*/bazel/checked_logic"))
    if not checked_dirs:
        return None
    checked_logic = checked_dirs[0]
    hashes_file = checked_logic.parent / "logic.hashes"
    if not hashes_file.is_file():
        return None

    rattle_exe = None
    for cand in [
        ROOT.parent / "rattle" / "rattle" / "build" / "rattle",
        pathlib.Path("/rattle/rattle/build/rattle"),
    ]:
        if cand.is_file():
            rattle_exe = cand
            break
    if rattle_exe is None:
        return None

    rattle_root = rattle_exe.parents[1]  # .../rattle/rattle
    antt_root = rattle_root.parent / "antt"
    if not antt_root.is_dir():
        return None

    # Locate `@call_table`'s generated src/ in Bazel's execroot/external
    execroot = bazel_bin.resolve().parents[2]
    call_table_dirs = list(execroot.glob("external/*call_table*/src"))
    if not call_table_dirs:
        return None
    call_table_src = call_table_dirs[0]

    lib_dirs = {
        "std": antt_root / "lib" / "src",
        "native": antt_root / "lib" / "native" / "src",
        "collections": antt_root / "port" / "collections" / "src",
        "seplogic": antt_root / "port" / "seplogic" / "src",
        "reals": antt_root / "lib" / "reals" / "src",
        "text": antt_root / "lib" / "native-text" / "src",
        "RattleIntegers": rattle_root / "logic" / "semantics" / "integers" / "src",
        "RattleTrees": rattle_root / "logic" / "semantics" / "trees" / "src",
        "RattleIeee": rattle_root / "logic" / "semantics" / "ieee" / "src",
        "RattleLanguage": rattle_root / "logic" / "semantics" / "language" / "src",
        "RattleTypeCheck": rattle_root / "logic" / "guarantees" / "typecheck" / "src",
        "RattleMemory": rattle_root / "logic" / "semantics" / "memory" / "src",
        "RattleDenotation": rattle_root / "logic" / "semantics" / "denotation" / "src",
        "RattleMachine": rattle_root / "logic" / "semantics" / "machine" / "src",
        "RattleGuarantees": rattle_root / "logic" / "guarantees" / "src",
        "RattleLinuxInputs": rattle_root / "logic" / "linux" / "inputs" / "src",
        "RattleAssembly": rattle_root / "logic" / "assembly" / "src",
        "RattleRoutines": rattle_root / "logic" / "routines" / "src",
        "RattleCallTable": call_table_src,
        "RattleLinux": rattle_root / "logic" / "linux" / "calls" / "src",
        "RattleAssertions": rattle_root / "logic" / "assertions" / "src",
        "RattleTriples": rattle_root / "logic" / "triples" / "src",
        "RattleOwnership": rattle_root / "logic" / "ownership" / "src",
        "RattleSpecs": rattle_root / "logic" / "specs" / "src",
        "RattleLinuxSignatures": rattle_root / "logic" / "linux" / "signatures" / "src",
        "RattleDescriptions": rattle_root / "logic" / "descriptions" / "src",
        "RattleGenerated": rattle_root / "logic" / "generated" / "src",
        "RattleSep": rattle_root / "logic" / "sep" / "src",
        "RattleTypes": rattle_root / "logic" / "types" / "src",
        "RattleContracts": rattle_root / "logic" / "contracts" / "src",
        "RattleStatements": rattle_root / "logic" / "statements" / "src",
        "RattleCoroutines": rattle_root / "logic" / "coroutines" / "src",
        "RattleTyping": rattle_root / "logic" / "typing" / "src",
        "RattleFutures": rattle_root / "logic" / "futures" / "src",
        "RattleGlue": rattle_root / "logic" / "glue" / "src",
        "RattleFloats": rattle_root / "logic" / "floats" / "src",
        "RattleForeign": rattle_root / "logic" / "foreign" / "src",
        "RattleSwapping": rattle_root / "logic" / "swapping" / "src",
        "RattleChecker": rattle_root / "logic" / "checker" / "src",
        "RattleLinuxDescriptors": rattle_root / "logic" / "linux" / "descriptors" / "src",
        "RattleReordering": rattle_root / "logic" / "reordering" / "src",
        "RattleLinuxHost": rattle_root / "logic" / "linux" / "host" / "src",
    }
    return rattle_exe, checked_logic, hashes_file, lib_dirs


class LeanExportTests(unittest.TestCase):
    def test_export_up_to_date(self):
        """Re-running tools/lean/export.py must match lean/RatnesModel/Cpu/ byte for byte."""
        done = subprocess.run(
            [sys.executable, str(TOOLS_LEAN / "export.py"), "--check"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("verified 8 modules", done.stdout)

    def test_export_refuses_unsupported_constructs(self):
        """The exporter must fail loudly on every unsupported AnTT construct."""
        bad_cases = [
            ("mutual", "mutual\n  f : ℕ\n  f = 0\n"),
            ("axiom", "axiom pub foo : ℕ\n"),
            ("instance", "instance abbrev foo : ℕ\nfoo = 0\n"),
            ("hole_q", "from Prim.Native.Nat use ℕ\nabbrev f : ℕ\nf = ?todo\n"),
            ("hole_bang", "from Prim.Native.Nat use ℕ\nabbrev f : ℕ\nf = {! 0 !}\n"),
            ("type1", "pub data Foo : Type 1 where\n  mk : Foo\n"),
            ("abbrev_no_body", "from Prim.Native.Nat use ℕ\nabbrev f : ℕ\n"),
            ("abbrev_unfolding", "from Prim.Native.Nat use ℕ\nabbrev f : ℕ\nunfolding g\nf = 0\n"),
            ("triple_tuple", "from Prim.Native.Nat use ℕ\nabbrev f : ℕ × ℕ\nf = (1, 2, 3)\n"),
            ("proj_2", "from Prim.Native.Nat use ℕ\nabbrev f : ℕ × ℕ → ℕ\nf p = p.2\n"),
            (
                "elim_lam",
                "from std.Bool use Bool, true, false\nabbrev f : Bool → Bool\nf = elim [ true ↦ false | false ↦ true ]\n",
            ),
            (
                "elim_as",
                "from std.Bool use Bool, true, false\nabbrev f : Bool → Bool\nf b = elim b as (λ _. Bool) [ true ↦ false | false ↦ true ]\n",
            ),
            (
                "elim_empty",
                "from std.Bool use Bool\nabbrev f : Bool → Bool\nf b = elim b [ ]\n",
            ),
            (
                "where_block",
                "from Prim.Native.Nat use ℕ\nabbrev f : ℕ\nf = g\n  where\n    g : ℕ\n    g = 0\n",
            ),
            ("tactic_grind", "from Prim.Native.Nat use ℕ\nabbrev f : ℕ\nf = grind\n"),
            ("string_lit", 'from Prim.Native.Nat use ℕ\nabbrev f : ℕ\nf = "hi"\n'),
            ("unimported_op", "from Prim.Native.Nat use ℕ\nabbrev f : ℕ\nf = 1 + 2\n"),
            ("unknown_import", "from Foo.Bar use baz\n"),
            ("sigma_type", "from Prim.Native.Nat use ℕ\nabbrev f : Type 0\nf = (x : ℕ) × ℕ\n"),
            ("list_lit", "from std.List use List\nfrom Prim.Native.Nat use ℕ\nabbrev f : List ℕ\nf = [ 1, 2 ]\n"),
            ("mod_block", "mod _ where\n  abbrev f : ℕ\n  f = 0\n"),
            ("renamed_import", "from Prim.Native.Nat use ℕ as Nat\n"),
            ("nested_record_upd", "from Prim.Native.Nat use ℕ\nabbrev f : ℕ → ℕ\nf r = record r { a.b = 0 }\n"),
            ("anon_record_ty", "from Prim.Native.Nat use ℕ\nabbrev f : Type 0\nf = record { a : ℕ }\n"),
            ("underscore_expr", "from Prim.Native.Nat use ℕ\nabbrev f : ℕ\nf = _\n"),
            (
                "ih_pattern",
                "from Prim.Native.Nat use ℕ, zero, suc\nabbrev f : ℕ → ℕ\nf n = elim n [ zero ↦ 0 | suc (m → ih) ↦ ih ]\n",
            ),
        ]
        for name, src in bad_cases:
            with self.subTest(construct=name):
                with self.assertRaises(lean_export.ExportError):
                    toks = lean_export.tokenize(src, f"{name}.antt")
                    mod = lean_export.Parser(toks, f"{name}.antt").parse_file(
                        name, pathlib.Path(f"{name}.antt"), "0" * 40
                    )
                    lean_export.Emitter(mod, {}).emit_module()

    def test_committed_subset_fixture_integrity(self):
        """The committed SingleStepTests subset stays <= 200 KB with MIT license and attribution."""
        self.assertTrue(SUBSET_JSON.is_file(), f"missing {SUBSET_JSON}")
        self.assertTrue(SUBSET_LICENSE.is_file(), f"missing {SUBSET_LICENSE}")
        total_size = SUBSET_JSON.stat().st_size + SUBSET_LICENSE.stat().st_size
        self.assertLessEqual(total_size, 200 * 1024, f"fixture exceeds 200 KB: {total_size}")
        data = json.loads(SUBSET_JSON.read_text(encoding="utf-8"))
        self.assertEqual(data["commit"], "2f6980a2d95757486c7bee24355c360e40e2a224")
        self.assertIn("MIT", data["license"])
        opcodes = {entry["opcode"] for entry in data["cases"]}
        self.assertEqual(len(opcodes), 256)
        self.assertEqual(len(data["cases"]), 512)

    def test_cpucheck_on_committed_subset(self):
        """ratnes's own cpucheck passes 100% of the committed SingleStepTests subset."""
        if not os.path.isfile(harness.CPUCHECK):
            self.skipTest(f"cpucheck not built at {harness.CPUCHECK}")
        payload, count = _encode_subset_cchk()
        done = subprocess.run(
            [harness.CPUCHECK],
            input=payload,
            capture_output=True,
            timeout=60,
        )
        msg = (done.stdout + done.stderr).decode("utf-8", "replace").strip()
        self.assertEqual(done.returncode, 0, msg)
        self.assertIn(f"passed {count}/{count} cases", msg)


class AnttNativeEdgeCaseTests(unittest.TestCase):
    def test_antt_native_edge_cases(self):
        """Check tools/lean/native_edge_cases.antt in AnTT when Bazel checked_logic is available."""
        found = _find_bazel_checked_logic()
        if found is None:
            self.skipTest("Bazel checked_logic unavailable (runs in proved CI build)")
        rattle_exe, checked_logic, hashes_file, lib_dirs = found
        base_hashes = hashes_file.read_text(encoding="utf-8").strip().splitlines()

        with tempfile.TemporaryDirectory(prefix="ratnes_antt_edges_") as tmp:
            tmp_path = pathlib.Path(tmp)
            cache_dir = tmp_path / "checked"
            shutil.copytree(checked_logic, cache_dir, symlinks=False)
            os.chmod(cache_dir, 0o755)
            for p in cache_dir.rglob("*"):
                os.chmod(p, 0o755 if p.is_dir() else 0o644)

            edge_dir = tmp_path / "edge_src"
            edge_dir.mkdir()
            raw = ANTT_EDGE_CASES.read_bytes()
            (edge_dir / "Lib.antt").write_bytes(raw)
            extra_line = _hash_antt_library("NativeEdgeCases", [("Lib.antt", raw)])
            combined_hashes = tmp_path / "logic.hashes"
            combined_hashes.write_text(
                "\n".join(base_hashes + [extra_line]) + "\n", encoding="utf-8"
            )

            cmd = [
                str(rattle_exe),
                "logic",
                "--crate-name",
                "native_edge_cases",
                "--output",
                str(cache_dir),
                "--logic-hashes",
                str(combined_hashes),
            ]
            for line in base_hashes:
                lib_name = line.split(" ", 1)[0]
                if lib_name not in lib_dirs or not lib_dirs[lib_name].is_dir():
                    self.skipTest(f"logic library folder for {lib_name} unavailable")
                cmd.extend(["--logic", f"{lib_name}={lib_dirs[lib_name]}"])
            cmd.extend(["--logic", f"NativeEdgeCases={edge_dir}"])

            done = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class LeanCpuModelTests(unittest.TestCase):
    def test_lean_build_native_edge_cases_and_axioms(self):
        """Build the Lean CPU model, verify NativeEdgeCases kernel proofs, and check axioms."""
        lake = _find_lake()
        if lake is None:
            self.skipTest("Lean 4 toolchain not installed")
        done = subprocess.run(
            [
                lake,
                "build",
                "RatnesModel",
                "RatnesCheck.NativeEdgeCases",
                "RatnesCheck.Axioms",
                "ratnes-cpu-check",
            ],
            cwd=str(LEAN_DIR),
            capture_output=True,
            text=True,
            timeout=300,
        )
        out = done.stdout + done.stderr
        self.assertEqual(done.returncode, 0, out)
        # Ensure no unexpected axioms (no sorryAx, Classical.choice, Quot.sound, ofReduceBool)
        for forbidden in ("sorryAx", "Classical.choice", "Quot.sound", "ofReduceBool"):
            self.assertNotIn(forbidden, out, f"unexpected axiom {forbidden} in build output")

    def test_lean_differential_subset(self):
        """Run the Lean CPU model on the 512-case committed SingleStepTests subset."""
        lake = _find_lake()
        if lake is None:
            self.skipTest("Lean 4 toolchain not installed")
        build = subprocess.run(
            [lake, "build", "ratnes-cpu-check"],
            cwd=str(LEAN_DIR),
            capture_output=True,
            text=True,
            timeout=300,
        )
        self.assertEqual(build.returncode, 0, build.stdout + build.stderr)

        checker = LEAN_DIR / ".lake" / "build" / "bin" / "ratnes-cpu-check"
        self.assertTrue(checker.is_file(), f"missing built executable {checker}")
        payload, count = _encode_subset_cchk()
        done = subprocess.run(
            [str(checker)],
            input=payload,
            capture_output=True,
            timeout=120,
        )
        msg = (done.stdout + done.stderr).decode("utf-8", "replace").strip()
        self.assertEqual(done.returncode, 0, msg)
        self.assertIn(f"passed {count}/{count} cases (0 failed)", msg)


if __name__ == "__main__":
    unittest.main()
