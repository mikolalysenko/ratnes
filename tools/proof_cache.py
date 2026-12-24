#!/usr/bin/env python3
"""Pass the proof results of single crates from main's hosted runs to other branches' runs.

    python3 tools/proof_cache.py keys CRATE..
        prints a line CRATE=KEY for each, for $GITHUB_OUTPUT
    python3 tools/proof_cache.py publish CACHE FOLDER CRATE..
        links what the build put in Bazel's disk cache CACHE for crates/CRATE to FOLDER/CRATE
    python3 tools/proof_cache.py take FOLDER CACHE
        links all that is in FOLDER to the disk cache
    python3 tools/proof_cache.py none CACHE
        fails if the disk cache has any result of crates/

.github/workflows/check.yml runs these, after the build of Rattle's library and from the
top of the checkout. Main only publishes: there every proof is checked again in every run,
and only a run that passed the whole suite publishes. A branch takes the results of a crate
if main published some under the same key.

Two things have to agree before a result stands in for a proof:

1. The key. It names all that a crate's proof reads, so that one that differs in anything
   finds nothing:
   - the crate and every crate below it. They are not listed here but asked of Bazel:
     `deps(//crates/X)` is what the build itself goes by, and it has the package of every
     file that any action of X reads, or of its dependencies' actions. `buildfiles` adds
     the packages of the .bzl files that their BUILD files load. The key has the git tree of
     each of those packages: the names, modes and contents of all its files, whether or not
     the build reads them. A symbolic link or a submodule could lead out of a package, and
     git's tree has only where it points, so those are refused;
   - the settings of the build: Bazel's version and its options (.bazelversion, .bazelrc),
     the module files, the workflow with its command lines, and this script;
   - the tools: the two scripts that fetch Rattle pin its source, which has the rules, the
     logic and the standard library, and the compiler's binary, each by its SHA-256;
   - the system: its name, its version and the processor's architecture.
   There is no more to it. The checkout is a fresh one of HEAD on a runner that is new for
   each run, Bazel gives an action a folder with only its declared inputs, and the compiler
   is one static binary. Of the rest of the machine the key has no more than the name above:
   GitHub's updates of that image don't change it.
2. Bazel's own key. What is passed on are entries of its disk cache, and it uses one only
   for an action with the same command line, environment and contents of all its inputs.
   So even a key that missed something would not let an old result stand for a new proof:
   the entry would lie there unused.

The theorems of the programs and their verdicts, which put the crates' theorems together,
are never passed on: every run checks those.
"""
import hashlib
import os
import platform
import subprocess
import sys
from pathlib import Path

# Part of each key: change it when what is published changes its form.
FORM = "v3"
SETTINGS = [
    ".bazelversion", ".bazelrc", ".bazelignore", "BUILD.bazel", "MODULE.bazel", "MODULE.bazel.lock", "REPO.bazel",
    "WORKSPACE", "WORKSPACE.bazel", ".github/workflows/check.yml", "tools/proof_cache.py",
    "tools/rattle-source.sh", "tools/preview-toolchain.sh",
]


def output(*command):
    return subprocess.run(command, check=True, stdout=subprocess.PIPE, text=True).stdout


def system():
    names = dict(line.split("=", 1) for line in Path("/etc/os-release").read_text().splitlines() if "=" in line)
    return " ".join([names["ID"], names["VERSION_ID"], platform.machine()]).replace('"', "")


def packages(crate):
    """The folders of this repository that the crate's build reads."""
    target = "//crates/" + crate
    found = output("bazel", "query", "--output=package", "deps(%s) + buildfiles(deps(%s))" % (target, target)).splitlines()
    # Those of other modules start with their name, as in @@rattle+//library/std. The scripts in SETTINGS pin them.
    own = sorted(name for name in found if not name.startswith("@"))
    if "crates/" + crate not in own:
        sys.exit("proof_cache.py: bazel query does not name crates/%s itself: %s" % (crate, own))
    # The package at the top is named "", and its tree is the whole repository.
    return [name or "." for name in own]


def key(crate):
    paths = packages(crate)
    tree = output("git", "ls-tree", "-r", "--full-tree", "HEAD", "--", *SETTINGS, *paths)
    links = [line for line in tree.splitlines() if not line.startswith("100")]
    if links:
        sys.exit("proof_cache.py: the key of %s can't cover what these lead to:\n%s" % (crate, "\n".join(links)))
    print("%s: %d files of %s, on %s" % (crate, len(tree.splitlines()), " ".join(paths), system()), file=sys.stderr)
    text = "\n".join([FORM, crate, system(), tree])
    return "ratnes-proof-%s-%s-%s" % (FORM, crate, hashlib.sha256(text.encode()).hexdigest())


# --- Bazel's disk cache ---
#
# ac/ has a file for each action, named after the hash of the action: an ActionResult of
# https://github.com/bazelbuild/remote-apis/blob/main/build/bazel/remote/execution/v2/remote_execution.proto
# cas/ has the files, each named after its SHA-256.

def fields(message):
    """The numbers and values of a protocol buffer's fields."""
    def varint():
        nonlocal at
        value = shift = 0
        while True:
            byte = message[at]
            at += 1
            value |= (byte & 0x7F) << shift
            shift += 7
            if byte < 0x80:
                return value

    at = 0
    while at < len(message):
        tag = varint()
        kind = tag & 7
        if kind == 0:
            value = varint()
        elif kind in (1, 5):
            size = 8 if kind == 1 else 4
            value, at = message[at:at + size], at + size
        elif kind == 2:
            size = varint()
            value, at = message[at:at + size], at + size
            if len(value) != size:
                raise ValueError("a field is cut off")
        else:
            raise ValueError("field of kind %d" % kind)
        yield tag >> 3, value


def every(message, number):
    return [value for found, value in fields(message) if found == number]


def digest(message):
    """The hash in a Digest, or None for that of an empty file, which Bazel need not keep."""
    size = every(message, 2)
    return every(message, 1)[0].decode() if size and size[0] else None


def results(cache):
    """Each action's file, with the paths of its outputs and the hashes of all the files that it refers to."""
    for file in sorted((cache / "ac").rglob("*")):
        if not file.is_file():
            continue
        result = file.read_bytes()
        files, folders = every(result, 2), every(result, 3)
        paths = [every(output, 1)[0].decode() for output in files + folders]
        hashes = [digest(every(output, 2)[0]) for output in files]
        hashes += [digest(printed) for printed in every(result, 6) + every(result, 8)]
        for folder in folders:
            tree = digest(every(folder, 3)[0])
            hashes.append(tree)
            for part in every(stored(cache, "cas", tree).read_bytes(), 1) + every(stored(cache, "cas", tree).read_bytes(), 2):
                hashes += [digest(every(node, 2)[0]) for node in every(part, 1)]
        yield file, paths, {it for it in hashes if it}


def stored(cache, kind, name):
    return cache / kind / name[:2] / name


def add(source, target):
    """Links a file unless it is there: the cache names each after its contents, or after its action's.

    Bazel replaces the files of its cache and never writes into one, so both places can share them.
    """
    if target.exists():
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    os.link(source, target)
    return 1


def none(cache):
    for _, paths, _ in results(cache):
        if any("/bin/crates/" in path for path in paths):
            sys.exit("proof_cache.py: %s already has results of %s" % (cache, paths))


def publish(cache, folder, crates):
    found = list(results(cache)) if crates else []
    for crate in crates:
        place, actions, entries = "/bin/crates/%s/" % crate, 0, 0
        for file, paths, hashes in found:
            if not any(place in path for path in paths):
                continue
            if not all(place in path for path in paths):
                sys.exit("proof_cache.py: an action writes to %s and elsewhere: %s" % (place, paths))
            actions += 1
            entries += add(file, folder / crate / file.relative_to(cache))
            for name in hashes:
                entries += add(stored(cache, "cas", name), stored(folder / crate, "cas", name))
        if not actions:
            sys.exit("proof_cache.py: the build left nothing of crates/%s in %s" % (crate, cache))
        print("%s: %d actions, %d files" % (crate, actions, entries), flush=True)


def take(folder, cache):
    for crate in sorted(it for it in folder.iterdir() if it.is_dir()) if folder.is_dir() else []:
        files = [it for it in crate.rglob("*") if it.is_file()]
        print("%s: %d files, %d of them new" % (crate.name, len(files), sum(add(it, cache / it.relative_to(crate)) for it in files)))


def main():
    command, rest = sys.argv[1] if len(sys.argv) > 1 else "", sys.argv[2:]
    if command == "keys" and rest:
        for crate in rest:
            print("%s=%s" % (crate, key(crate)), flush=True)
    elif command == "publish" and len(rest) >= 2:
        publish(Path(rest[0]), Path(rest[1]), rest[2:])
    elif command == "take" and len(rest) == 2:
        take(Path(rest[0]), Path(rest[1]))
    elif command == "none" and len(rest) == 1:
        none(Path(rest[0]))
    else:
        sys.exit(__doc__.split("\n\n")[1])


if __name__ == "__main__":
    main()
