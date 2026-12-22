#!/usr/bin/env python3
"""Check a crate's proofs incrementally, inside tools/sandbox.sh.

    tools/builder.sh trial CRATE [--only PREFIX].. [--no-callees] [--threads N]

This is the loop to use while writing a proof. The hosted job proves every crate
from nothing after any edit; this keeps the prover's caches between runs, checks
one crate, and with --only just the functions so named and those that they use.
It is what Rattle's own `bazel run //CRATE:NAME.dev` does (rattle/bazel/dev.bzl),
without Bazel, for a builder that has only the compiler.

It gives NO verdict. A trial trusts the caches that it keeps, does not link or
type check the theorem, and does not look at the crates above this one. What
counts is the hosted job: finish with tools/prove.sh.

CRATE is a folder with a BUILD.bazel, such as crates/lift or tools/liftcheck; a
bare name such as `lift` is looked up under crates/ and tools/.

A theorem step of a large crate takes about 3 GB with two threads, the default,
and more with each further one. Past the sandbox's limit the run just dies.

State is under $RATNES_TRIAL_STATE (default /work/trial), in a folder named after
the compiler and the logic it reads. Deleting it is always safe.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
RATTLE_HOME = Path(os.environ.get("RATTLE_HOME", "/rattle/rattle"))
STATE = Path(os.environ.get("RATNES_TRIAL_STATE", "/work/trial"))
# As rattle/bazel/malloc.bzl sets it for every step.
TUNING = {"GLIBC_TUNABLES": "glibc.malloc.top_pad=67108864:glibc.malloc.hugetlb=1:glibc.malloc.tcache_count=1000"}
LIBRARY = "@rattle//library/"


def digest(*parts):
    h = hashlib.sha256()
    for part in parts:
        data = part if isinstance(part, bytes) else str(part).encode()
        h.update(len(data).to_bytes(8, "little"))
        h.update(data)
    return h.hexdigest()


def digest_files(paths):
    return digest(*[x for p in paths for x in (str(p), p.read_bytes())])


def read_build(path, wanted):
    """The keyword arguments of each call of a function in `wanted`, in a BUILD file.

    BUILD files are Python as far as these ones go. Every other name is a stub.
    """
    calls = []

    class Stub(tuple):  # an empty list, or a function that does nothing
        def __call__(self, *args, **kw):
            return self

    class Stubs(dict):
        def __missing__(self, name):
            if name in wanted:
                return lambda *args, **kw: calls.append((name, kw))
            return Stub()

    exec(compile(path.read_text(), str(path), "exec"), Stubs())
    return calls


class Crate:
    def __init__(self, label, folder, is_library):
        self.label, self.folder, self.is_library = label, folder, is_library
        self.name = folder.name if is_library else label.rpartition("/")[2]
        calls = [kw for _, kw in read_build(folder / "BUILD.bazel", {"rattle_library", "rattle_binary"})]
        rule = next((kw for kw in calls if kw["name"] == self.name), None)
        if rule is None:
            sys.exit(f"trial: {folder}/BUILD.bazel has no rattle target named {self.name}")
        core = [LIBRARY + "core"] if rule.get("uses_core", True) else []
        self.deps = core + [LIBRARY + d.removeprefix("//library/") if is_library else d for d in rule.get("deps", [])]
        self.const_eval = rule.get("const_eval", False)
        depth = rule.get("needs_type_depth", -1)
        self.limits = ["--max-type-depth", str(depth)] if depth >= 0 else []
        self.unproved = rule.get("unproved", [])
        root = [p for p in (folder / "src/lib.rt", folder / "src/main.rt") if p.exists()]
        self.root = folder / rule["root"] if "root" in rule else root[0]
        self.sources = files_below(folder / "src", "")
        self.specs = files_below(folder / "specs") + files_below(folder / "lemmas")
        self.proofs = files_below(folder / "proofs")

    def spec_name(self, path):
        path = path.relative_to(self.folder)
        head, rest = path.parts[0], "/".join(path.parts[1:])
        return {"specs": rest, "lemmas": "Lemmas/" + rest}.get(head, "../" + str(path))

    def read_by_contracts(self):
        impls = [p for p in self.proofs if p.relative_to(self.folder / "proofs").parts[0] in ("Impls.antt", "Impls")]
        return self.specs + impls


def folder_of(label):
    if label.startswith(LIBRARY):
        return RATTLE_HOME / "library" / label.removeprefix(LIBRARY), True
    return PROJECT / label.removeprefix("//"), False


def load_crates(label):
    """The crate and all below it, each after those it depends on."""
    order, seen = [], {}

    def visit(label):
        if label not in seen:
            seen[label] = crate = Crate(label, *folder_of(label))
            for dep in crate.deps:
                visit(dep)
            order.append(crate)

    visit(label)
    return order, seen


def files_below(folder, suffix=".antt"):
    """Sorted as text by path. Many of the logic's folders are links."""
    found = [Path(top) / name for top, _, names in os.walk(folder, followlinks=True) for name in names]
    return sorted((p for p in found if p.name.endswith(suffix)), key=lambda p: str(p.relative_to(folder)))


def without_license(text):
    """As rattle/logic/linux/table/model.bzl does."""
    if text.startswith("-- Copyright "):
        lines = text.split("\n")
        for at, line in enumerate(lines):
            if line.startswith(("-- SPDX-License-Identifier: ", "-- Modified by ")):
                return "\n".join(lines[at + 1:])
            if not line.startswith("--"):
                break
    return text


def write_call_table(folder):
    """The library that rattle/logic/linux/table takes from the model of x86, beside Rattle's folder."""
    table, model = RATTLE_HOME / "logic/linux/table", RATTLE_HOME.resolve().parent / "x86-model"
    modules = []
    for line in (table / "model.lock").read_text().splitlines():
        known, _, path = line.partition("  ")
        text = without_license((model / path).read_text())
        if hashlib.sha256(text.encode()).hexdigest() != known:
            sys.exit(f"trial: {path} in the model of x86 differs from {table}/model.lock")
        module = path.split("/", 3)[3]
        (folder / module).parent.mkdir(parents=True, exist_ok=True)
        (folder / module).write_text(re.sub(r"\bX86(User)?\.([A-Z])", r"RattleCallTable.\2", text))
        modules.append(module)
    children = {}
    for module in modules:
        parent = folder
        for part in module.removesuffix(".antt").split("/"):
            children.setdefault(parent, {})[f"pub mod {part}\n"] = None
            parent = parent / part
    for parent, lines in children.items():
        if not parent.with_suffix(".antt").exists() or parent == folder:
            (parent / "Lib.antt").write_text("".join(lines))


def logic_libraries(table):
    """Name and src/ of each AnTT library, in the order that the compiler knows."""
    build = RATTLE_HOME / "bazel/BUILD.bazel"
    logics = {kw["name"]: kw for _, kw in read_build(build, {"logic"})}
    chain, name = [], "logic"
    while name:
        chain.insert(0, logics[name])
        name = chain[0].get("base", "").removeprefix(":")
    own = {"//antt:" + kw["name"]: "antt/" + kw["folder"]
           for _, kw in read_build(RATTLE_HOME / "antt/BUILD.bazel", {"antt_own_library"})}
    found = []
    for logic in chain:
        for label, name in logic["libraries"].items():
            folder = RATTLE_HOME / own.get(label, label.removeprefix("//")) / "src"
            found.append((name, table if label == "//logic/linux/table" else folder))
    return found


class Trial:
    def __init__(self, threads):
        self.threads = threads
        self.rattle = RATTLE_HOME / "build/rattle"
        table = STATE / "call-table/src"
        shutil.rmtree(table.parent, ignore_errors=True)
        table.mkdir(parents=True)
        write_call_table(table)
        self.libraries = logic_libraries(table)
        self.hashes_text = "".join(self.hash_line(*it) for it in self.libraries)
        self.toolchain = digest(self.rattle.read_bytes(), self.hashes_text)[:16]
        self.state = STATE / self.toolchain
        self.state.mkdir(parents=True, exist_ok=True)
        for other in STATE.iterdir():  # of an older compiler
            if other not in (self.state, table.parent):
                shutil.rmtree(other, ignore_errors=True)
        self.hashes = self.state / "logic.hashes"
        self.hashes.write_text(self.hashes_text)
        self.checked = self.state / "logic"
        self.logic_words = ["--logic-hashes", self.hashes]
        for name, src in self.libraries:
            self.logic_words += ["--logic", f"{name}={src}"]
        self.interfaces, self.contracts = {}, {}

    @staticmethod
    def hash_line(name, src):
        """As rattle/bazel/hash_library.sh prints it."""
        paths = [str(p.relative_to(src)) for p in files_below(src)]
        data = b"".join((src / p).read_bytes() + b"\0" for p in paths)
        value = hashlib.sha256(len(data).to_bytes(8, "little") + data).hexdigest()
        return f"{name} {value} {' '.join(paths)}\n"

    def run(self, step, words, quiet=True):
        done = subprocess.run([str(w) for w in [self.rattle, step, *words]], env={**os.environ, **TUNING},
                              capture_output=quiet, text=True)
        if quiet and done.returncode != 0:
            sys.stdout.write(done.stdout + done.stderr)
            print(f"trial: the {step} step failed", flush=True)
            os._exit(done.returncode if done.returncode > 0 else 1)
        return done.returncode

    def cached(self, step, folder, key, outputs, action):
        """Run `action` unless `folder` was last left by the same key, and return the outputs' own hash."""
        stamp = folder / f"{step}.key"
        if not (stamp.exists() and stamp.read_text() == key and all(p.exists() for p in outputs)):
            stamp.unlink(missing_ok=True)
            start = time.monotonic()
            action()
            stamp.write_text(key)
            print(f"  {step} {folder.name} {time.monotonic() - start:.1f}s", flush=True)
        return digest_files(outputs)

    def check_logic(self):
        def action():
            shutil.rmtree(self.checked, ignore_errors=True)
            self.run("logic", ["--crate-name", "logic", "--threads", os.cpu_count() or 1, "--output", self.checked, *self.logic_words])
        stamp = self.state / "logic.key"
        if not (stamp.exists() and self.checked.is_dir()):
            start = time.monotonic()
            action()
            stamp.write_text("ok")
            print(f"  logic {time.monotonic() - start:.1f}s", flush=True)

    def words(self, crate, crates):
        """The dependencies' files that every step of the crate reads."""
        deps = [crates[d] for d in crate.deps]
        words = [w for d in deps for w in ("--interface", self.interfaces[d.label][0])]
        if crate.const_eval:
            words += [w for d in deps for w in ("--codegen-interface", self.interfaces[d.label][1])]
        return words

    def library_below(self, crate, crates):
        found = {}

        def visit(c):
            for dep in c.deps:
                if dep not in found:
                    visit(crates[dep])
                    if crates[dep].is_library:
                        found[dep] = crates[dep]
        visit(crate)
        return list(found.values())

    def contract_words(self, crate, crates):
        below = {c.label: c for c in self.library_below(crate, crates)}
        below.update({d: crates[d] for d in crate.deps})
        return [w for label in below for w in ("--contracts", self.contracts[label])]

    def build_interface(self, crate, crates):
        folder = self.state / crate.name
        folder.mkdir(exist_ok=True)
        rti, rtc = folder / f"{crate.name}.rti", folder / f"{crate.name}.rtc"
        deps = [crates[d] for d in crate.deps]
        words = ["--crate-name", crate.name]
        words += ["--library-crates", crate.name] if crate.is_library else []
        words += [w for d in deps for w in ("--interface", self.interfaces[d.label][0])]
        words += [w for d in deps for w in ("--codegen-interface", self.interfaces[d.label][1])]
        key = digest(*words, digest_files(crate.sources), *[self.interfaces[d.label][2] for d in deps])
        value = self.cached("interface", folder, key, [rti, rtc], lambda: self.run(
            "interface", [*words, "--output", rti, "--codegen-output", rtc, crate.root]))
        self.interfaces[crate.label] = (rti, rtc, value)

    def build_contracts(self, crate, crates):
        folder = self.state / crate.name
        output = folder / f"{crate.name}.contracts"
        library = [c.name for c in self.library_below(crate, crates)] + ([crate.name] if crate.is_library else [])
        words = ["--crate-name", crate.name, "--library-crates", ",".join(library),
                 "--checked-logic", self.checked, *self.logic_words, *crate.limits, *self.words(crate, crates),
                 *self.contract_words(crate, crates)]
        files = crate.read_by_contracts()
        words += [w for p in files for w in ("--antt", f"{crate.spec_name(p)}={p}")]
        beside = [Path(f"{output}{end}") for end in ("", ".below", ".layouts", ".records")]
        below = [p for it in crates.values() if it.label in self.contracts and it is not crate
                 for p in [self.contract_hash[it.label]]]
        key = digest(*words, digest_files(crate.sources + files), self.interfaces[crate.label][2], *below)
        self.contract_hash[crate.label] = self.cached("contracts", folder, key, beside, lambda: self.run(
            "contracts", [*words, "--threads", os.cpu_count() or 1, "--output", output, "--untracked", crate.root]))
        self.contracts[crate.label] = output

    contract_hash = {}

    def theorem(self, crate, crates, options):
        folder = self.state / crate.name
        folder.mkdir(exist_ok=True)
        output = folder / "theorem"
        output.unlink(missing_ok=True)
        words = ["--threads", self.threads, *options, "--untracked", "--output", output, "--trial",
                 "--crate-name", crate.name, *crate.limits, "--checked-logic", self.checked, *self.logic_words,
                 *self.words(crate, crates), *self.contract_words(crate, crates)]
        words += [w for c in crates.values() if c is not crate
                  for w in ("--records", f"{self.contracts[c.label]}.records")]
        words += [w for p in crate.read_by_contracts() for w in ("--spec", f"{crate.spec_name(p)}={p}")]
        words += [w for m in crate.unproved for w in ("--unproved-module", m)]
        words += [w for p in crate.proofs for w in ("--antt", f"{p.relative_to(crate.folder / 'proofs')}={p}")]
        return self.run("theorem", [*words, crate.root], quiet=False)


def find_label(name):
    if name.startswith("//"):
        name = name[2:]
    for folder in (name, f"crates/{name}", f"tools/{name}"):
        if (PROJECT / folder / "BUILD.bazel").exists():
            return "//" + folder
    sys.exit(f"trial: no crate {name}")


def main(args):
    if not args or args[0].startswith("-"):
        sys.exit(__doc__)
    label, options, threads = find_label(args[0]), [], 2
    rest = args[1:]
    while rest:
        word = rest.pop(0)
        if word == "--threads" and rest:
            threads = int(rest.pop(0))
        elif word == "--only" and rest:
            options += [word, rest.pop(0)]
        elif word == "--no-callees":
            options.append(word)
        else:
            sys.exit(f"trial: unknown option {word}")
    start = time.monotonic()
    order, crates = load_crates(label)
    trial = Trial(threads)
    trial.check_logic()
    for crate in order:
        if crate.label != label:
            trial.build_interface(crate, crates)
            trial.build_contracts(crate, crates)
    ready = time.monotonic()
    code = trial.theorem(crates[label], crates, options)
    end = time.monotonic()
    verdict = "passes its trial" if code == 0 else f"fails its trial (exit {code})"
    given = f", given {' '.join(options)}" if options else ""
    print(f"trial: {crates[label].name} {verdict}{given}. below {ready - start:.1f}s, theorem {end - ready:.1f}s."
          + (" Only the hosted job (tools/prove.sh) gives a verdict." if code == 0 else ""))
    return 0 if code == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
