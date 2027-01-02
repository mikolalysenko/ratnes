"""Build native ratnes and sentar programs from the project's Rust-dialect sources.

Only the temporary copy is adapted. The checked Linux distribution uses Bazel's
Rattle binary, never the output of this script.
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CRATES = {
    "cart": (),
    "cpu": (),
    "apu": (),
    "ppu": ("cart",),
    "nes": ("cart", "cpu", "ppu", "apu"),
    "hash": (),
    "movie": (),
    "search": ("hash",),
    "exact": ("cart", "cpu", "ppu", "apu", "nes", "hash", "search"),
    "quick": ("cart", "cpu", "ppu", "apu", "nes"),
}
RATNES = ("apu", "cart", "nes", "quick", "hash", "movie", "search", "exact")
LIFT = ("cart", "cpu", "ppu", "apu", "nes", "movie")
PROBE = ("cart", "cpu", "nes", "quick", "exact", "lift")
TEST_TOOLS = {
    "cpucheck": ("cpu",),
    "cartcheck": ("cart",),
    "ppucheck": ("cart", "ppu"),
    "apucheck": ("apu",),
    "statecheck": ("cart", "nes", "hash", "search"),
    "liftcheck": ("cart", "lift", "hash", "movie"),
}

# All contract clauses, proof-only fields and imports in these crates start
# on their own lines. Stop on mixed syntax instead of discarding Rust code.
ATTRIBUTE = re.compile(r'^\s*#(!?\[total\]|!\[dialect\(Rust\)\]|!\[targets\("x86_64-linux"\)\])\s*$')
PROOF = re.compile(r"^\s*(?:(?:ensures|requires)(?:\s+\w+)?|(?:pub\s+)?ghost(?:\s+\w+:)?|prove!)\s*\{")
ADAPT = {
    "use std::lang::rust::native::PartialEq as CheckedEq;": "use std::cmp::PartialEq as CheckedEq;",
    "use core::simd::prelude::*;": "use lanes::*;",
    "use std::simd::prelude::*;": "use lanes::*;",
    "use std::simd::{f64x8, i32x8, StdFloat};": "",
    "use std::simd::cmp::SimdPartialEq;": "",
    "use std::simd::{Select, Simd};": "use lanes::Lanes as Simd;",
    "use std::simd::Simd;": "use lanes::Lanes as Simd;",
    "#[derive(Clone, Debug, PartialEq, Eq, Drop)]": "#[derive(Clone, Debug, PartialEq, Eq)]",
    "#[derive(Clone, Debug, Drop)]": "#[derive(Clone, Debug)]",
    "    out.extend_from_copies(us);": "    out.extend_from_slice(us);",
    "    out.extend_repeating(&runs, count as usize);":
        "    for _ in 0..count { out.extend_from_slice(&runs); }",
}
# Rattle's Seen<T> records a value only in the proof. No run-time access
# to that value is possible, and none of the state comparisons use it.
SEEN = """
pub struct Seen<T>(std::marker::PhantomData<T>);
impl<T> Seen<T> {
    pub fn of(_: &T) -> Self { Self(std::marker::PhantomData) }
}
"""
JOIN = """
fn join<A: Send, B>(left: impl FnOnce() -> A + Send, right: impl FnOnce() -> B) -> (A, B) {
    std::thread::scope(|s| {
        let a = s.spawn(left);
        let b = right();
        (a.join().unwrap(), b)
    })
}
"""


def translate(text):
    """Erase only proof syntax in generated sources, retaining line numbers."""
    lines = []
    depth = 0
    for number, line in enumerate(text.splitlines(), 1):
        if depth or PROOF.match(line):
            body = line.split("//", 1)[0]
            for index, char in enumerate(body):
                if char == "{":
                    depth += 1
                elif char == "}":
                    depth -= 1
                    if not depth and body[index + 1:].strip() not in ("", ",", ";"):
                        raise ValueError(f"unexpected code after proof on line {number}")
            line = ""
        elif ATTRIBUTE.match(line):
            line = ""
        else:
            line = ADAPT.get(line, line).replace("std::cell::Seen", "crate::Seen")
        lines.append(line)
    if depth:
        raise ValueError("unclosed proof")
    return "\n".join(lines) + "\n"


def sources(folder, crates):
    programs = {"ratnes": ROOT / "src", "sentar_probe": ROOT / "tools" / "sentar"}
    for name in TEST_TOOLS:
        programs[name] = ROOT / "tools" / name / "src"
    for crate in crates:
        root = programs.get(crate, ROOT / "crates" / crate / "src")
        for src in sorted(root.rglob("*.rt")):
            # macOS stores Finder metadata in AppleDouble files on some
            # network volumes. These are binary sidecars, even for .rt files.
            if src.name.startswith("._"):
                continue
            target = folder / crate / src.relative_to(root).with_suffix(".rs")
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                generated = translate(src.read_text(encoding="utf-8"))
            except ValueError as error:
                raise ValueError(f"{src}: {error}") from error
            if crate in ("exact", "lift") and src.name == "lib.rt":
                generated += SEEN
            if crate == "liftcheck":
                generated = generated.replace("use crate::Seen;", "use lift::Seen;")
                if src.name == "parallel.rt":
                    generated = generated.replace("std::thread::join(", "join(") + JOIN
            if crate == "ratnes" and src.name == "main.rt":
                generated, count = re.subn(r'(const VERSION: &str = "ratnes [^"\\]+)', r'\1 (native Rust, unverified)', generated)
                if count != 1:
                    raise ValueError("missing ratnes version")
            target.write_text(generated, encoding="utf-8")
    shutil.copyfile(HERE / "lanes.rs", folder / "lanes.rs")


def compile_native(folder, args):
    crates = CRATES.copy()
    binaries = {}
    if args.output:
        crates["ratnes"] = RATNES
        binaries["ratnes"] = ("main.rs", args.output)
    if args.test_tools or args.probe:
        crates["lift"] = LIFT
    if args.probe:
        crates["sentar_probe"] = PROBE
        binaries["sentar_probe"] = ("probe.rs", args.probe)
    if args.test_tools:
        crates.update(TEST_TOOLS)
        for name in TEST_TOOLS:
            binaries[name] = ("main.rs", args.test_tools / name)
    sources(folder, crates)
    rustc, target, flags = args.rustc, args.target, args.rustflag
    common = [rustc, "--edition=2021", "-Funsafe-code", "-Copt-level=3",
              "-Ccodegen-units=1", "-Cpanic=abort", "-Coverflow-checks=yes",
              "-L", "dependency=" + str(folder)]
    if target:
        common.extend(("--target", target))
    common.extend(flags)
    for name, deps in {"lanes": (), **crates}.items():
        command = common + ["--crate-name", name]
        for dep in deps:
            command.extend(("--extern", f"{dep}={folder / ('lib' + dep + '.rlib')}"))
        if name in ("quick", "ppu", "ratnes", "lift"):
            command.extend(("--extern", f"lanes={folder / 'liblanes.rlib'}"))
        if name in binaries:
            main, output = binaries[name]
            output.parent.mkdir(parents=True, exist_ok=True)
            command.extend(["-Clto=fat", "-Cstrip=symbols", str(folder / name / main), "-o", str(output.resolve())])
        else:
            root = folder / "lanes.rs" if name == "lanes" else folder / name / "lib.rs"
            command.extend(["--crate-type=rlib", str(root), "--out-dir", str(folder)])
        print(f"Building {name}", flush=True)
        subprocess.run(command, check=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("-o", "--output", type=Path, help="output file for native ratnes")
    p.add_argument("--sentar", type=Path, help="output file for the sentar launcher")
    p.add_argument("--planner", type=Path, help="output file for the translated search launcher")
    p.add_argument("--probe", type=Path, help="output file for sentar's optional --lift observer")
    p.add_argument("--test-tools", type=Path, help="build unverified test harnesses here (never distributed)")
    p.add_argument("--rustc", default=os.environ.get("RUSTC", "rustc"))
    p.add_argument("--target", help="Rust target triple (default is the host)")
    p.add_argument("--rustflag", action="append", default=[])
    args = p.parse_args()
    if not (args.output or args.sentar or args.planner or args.probe or args.test_tools):
        p.error("specify at least one of --output, --sentar, --planner, --probe, --test-tools")
    if args.output or args.probe or args.test_tools:
        with tempfile.TemporaryDirectory(prefix="ratnes-native-") as d:
            compile_native(Path(d), args)
    for name, dest in (("sentar", args.sentar), ("ratnes-route", args.planner)):
        if not dest:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        command = [args.rustc, "--edition=2021", "-Funsafe-code", "-Copt-level=3",
                   "-Ccodegen-units=1", "-Clto=fat", "-Cpanic=abort", "-Cstrip=symbols"]
        if args.target:
            command.extend(("--target", args.target))
        if name == "ratnes-route":
            command.extend(("--cfg", "planner"))
        print(f"Building {name} launcher", flush=True)
        subprocess.run(command + args.rustflag + [str(HERE / "launcher.rs"), "-o", str(dest)], check=True)


if __name__ == "__main__":
    main()
