"""Builds the counting compiler: the pinned Rattle compiler, patched to count what runs.

    python3 -B tools/profile/build.py [--rattle FOLDER] [--work FOLDER] [--threads N]

It copies the compiler's crates, applies counting.patch, puts this folder's compiler/ in place of the
compiler's own front end, and has the prebuilt compiler build that, unproved. It takes neither antt nor
the network. The result is WORK/counting. Use it for nothing but making a profile: no theorem covers it,
and every program that it builds is slowed down by counters.
"""
import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import routines  # noqa: E402

LIBRARY = "core,os,access,heap,global,alloc,std"
FRONT = "compiler/cli/rattle"
# What the front end's modules use, as the compiler's BUILD.bazel names it. The prover isn't there.
NEEDED = """compiler/backend/build:backend compiler/backend/build/objects compiler/backend/bodies:mir_library
compiler/backend/codegen compiler/backend/codegen/optimizing/worker:o3_worker compiler/backend/fallback
compiler/backend/link compiler/backend/link/versions:link_versions compiler/backend/object
compiler/backend/profile compiler/base compiler/cli compiler/driver compiler/driver/files
compiler/encoding compiler/engine compiler/limits compiler/mir compiler/pool compiler/pool/parallel
compiler/resolve compiler/types library/std""".split()
OWN_FILES = ["bodies.rt", "config.rt", "foreign.rt", "notes.rt", "build.rt", "build"]
LISTINGS = "compiler/backend/abi/tables/listings"
SOURCE_HASH = "compiler/cli/source-hash"


def name(label):
    return re.split(r"[/:]", label)[-1]


def folder(label):
    return label.split(":")[0]


def dependencies(tree, label):
    """The labels that a crate's build file names, as the compiler's bootstrap reads them."""
    found = [] if label == "library/core" else ["library/core"]
    for line in (tree / folder(label) / "BUILD.bazel").read_text(encoding="utf-8").splitlines():
        match = re.match(r'^ *(?:deps = \[)?"//([^"]*)', line)
        if match:
            found.append(match.group(1))
    return found


def in_order(tree, labels):
    """Those crates and all below them, each after what it depends on."""
    order, seen = [], set()

    def visit(label):
        if label in seen:
            return
        seen.add(label)
        for below in dependencies(tree, label):
            visit(below)
        order.append(label)

    for label in labels:
        visit(label)
    return order


def copy(upstream, tree):
    """Copies the compiler's crates with their build files, but no specs and no proofs."""
    for path in ("compiler", "library"):
        shutil.copytree(upstream / path, tree / path, ignore=shutil.ignore_patterns(
            "specs", "proofs", "*.antt"))


def complete(upstream, tree, constants):
    """Puts in what the real build generates, and this folder's front end."""
    lines = (upstream / LISTINGS / "line.rt").read_text(encoding="utf-8")
    listings = tree / LISTINGS / "src"
    listings.mkdir(parents=True)
    (listings / "lib.rt").write_text(lines + constants, encoding="utf-8")
    hashed = tree / SOURCE_HASH / "src"
    hashed.mkdir(parents=True)
    (hashed / "lib.rt").write_text('#![dialect(Rust)]\npub const HASH: &[u8] = b"counting";\n', encoding="utf-8")
    front = tree / "counting"
    front.mkdir()
    for part in OWN_FILES:
        source = upstream / FRONT / "src" / part
        (shutil.copytree if source.is_dir() else shutil.copy)(source, front / part)
    for part in ("main.rt", "proved.rt"):
        shutil.copy(HERE / "compiler" / part, front / part)


def build(rattle, output, words, threads=1):
    """Has the prebuilt compiler make a dev build, and gives its exit code."""
    command = [str(rattle / "build/rattle"), "build", "--unproved", "--library-crates", LIBRARY,
               "--threads", str(threads), "--crate-name", output.name, "--output", str(output), *words]
    return subprocess.run(command).returncode


def routine_constants(rattle, work):
    """The table routines, from the smallest program that the prebuilt compiler builds."""
    empty = work / "empty.rt"
    empty.write_text('#![dialect(Rust)]\n#![targets("x86_64-linux")]\nfn main() {}\n', encoding="utf-8")
    program = work / "empty"
    if build(rattle, program, [*crate_words(rattle, in_order(rattle, ["library/std"])), f"empty={empty},core,std"]):
        sys.exit("the prebuilt compiler doesn't build an empty program")
    constants = routines.constants(str(program))
    empty.unlink()
    program.unlink()
    return constants


def crate_words(tree, labels):
    """Those crates, as `rattle build` takes them."""
    words = []
    for label in labels:
        below = [name(it) for it in dependencies(tree, label)]
        words.append(",".join([f"{name(label)}={tree / folder(label) / 'src/lib.rt'}", *below]))
    return words


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--rattle", type=Path, default=Path("/rattle/rattle"), help="the pinned compiler's tree")
    parser.add_argument("--work", type=Path, default=Path("/work/build/profile"))
    parser.add_argument("--threads", type=int, default=3)
    args = parser.parse_args()
    tree = args.work / "source"
    if tree.exists():
        shutil.rmtree(tree)
    tree.mkdir(parents=True)
    copy(args.rattle, tree)
    # Without this, git takes the tree for a part of whatever repository is above it.
    apply = ["git", "apply", "-p1", "--whitespace=nowarn", str(HERE / "counting.patch")]
    subprocess.run(apply, cwd=tree, check=True, env={**os.environ, "GIT_CEILING_DIRECTORIES": str(args.work)})
    complete(args.rattle, tree, routine_constants(args.rattle, args.work))
    labels = in_order(tree, NEEDED)
    front = ",".join([f"counting={tree / 'counting/main.rt'}", "core", *(name(it) for it in NEEDED)])
    print(f"building the counting compiler from {len(labels)} crates", flush=True)
    failed = build(args.rattle, args.work / "counting", [*crate_words(tree, labels), front], args.threads)
    if not failed:
        shutil.rmtree(tree)
    sys.exit(failed)


if __name__ == "__main__":
    main()
