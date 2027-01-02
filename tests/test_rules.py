"""The rules in AGENTS.md that a program can check, over the source itself.

These keep the machine's crates provable: no IO or host state, no trait
objects, no unsafe code, and functions small enough to check one at a time.
"""
import os
import re
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The longest function body allowed, in lines. AGENTS.md asks for about 60.
# The clauses of a contract (`requires`, `ensures`) stand between the signature
# and the body and are not counted: they are specification, and counting them
# only invites joining them into lines nobody can read.
LONGEST = 100
# The longest source line allowed, in characters. Three lines of contract are
# wider than 200 today (the widest is 280); this number only ever goes down.
WIDEST = 300

# What the machine's crates may not mention, and why.
FORBIDDEN = [
    (r"\bunsafe\b", "unsafe code"),
    (r"\bdyn\b", "trait objects"),
    (r"\bstatic\s+mut\b", "mutable statics"),
    (r"\bstd::(fs|io|env|net|process|thread|time|sync)\b", "IO or host state"),
    (r"\b(println|eprintln|print|eprint)!", "printing"),
    (r"\b(RefCell|Rc|Arc|Mutex|Cell)\s*<", "shared mutable state"),
]


def sources(*parts):
    top = os.path.join(ROOT, *parts)
    for folder, _, names in sorted(os.walk(top)):
        for name in sorted(names):
            if name.endswith(".rt") or name.endswith(".rs"):
                yield os.path.join(folder, name)


def code_lines(path):
    """The file's lines with `//` comments removed, numbered from 1."""
    with open(path, encoding="utf-8") as source:
        for number, line in enumerate(source, 1):
            yield number, re.sub(r"//.*", "", line.rstrip("\n"))


def functions(path):
    """(name, first line, length of the body) of each function, by indentation.

    A function with a contract opens its body with a brace alone on a line at
    the function's indentation; the body is counted from there. One without
    has the brace on its signature and is counted from the signature.
    """
    lines = list(code_lines(path))
    for index, (number, line) in enumerate(lines):
        match = re.match(r"^(\s*)(pub(\([a-z]+\))? )?(const )?fn (\w+)", line)
        if not match:
            continue
        indent = match.group(1)
        start = number
        for later, text in lines[index:]:
            if text == indent + "{":
                start = later
            if text == indent + "}":
                yield match.group(5), number, later - start + 1
                break


# Crates whose every function is proved total by the hosted job, and how many
# functions each may still exempt with `#[partial]`. A number here only ever
# goes down; a crate is added when its proof is merged. See docs/proving.md.
PROVED_TOTAL = {"cpu": 0, "apu": 0, "cart": 0, "movie": 0, "ppu": 0, "nes": 0, "search": 0, "lift": 0}
PROVED_TOTAL["exact"] = 0
PROVED_TOTAL["quick"] = 0
PROVED_TOTAL["hash"] = 0


# Statements in a `specs/Theorems.antt` that are not claims of their own: other theorems take them
# as hypotheses or name them in their type. Every other statement there has to have a proof term,
# which the compiler cannot ask for: to it a statement that nothing proves is only a definition.
HYPOTHESES = {
    "nes": {"PpuTickStepValid", "PpuTickStepHyp", "NtscPreRenderStepHyp", "CartClockKeepsBoard",
            "PpuTickKeepsBoard", "PpuTickKeepsBoardSpec"},
}


def antt_sources(crate):
    for part in ("specs", "proofs"):
        for folder, _, names in sorted(os.walk(os.path.join(ROOT, "crates", crate, part))):
            for name in sorted(names):
                if name.endswith(".antt"):
                    with open(os.path.join(folder, name), encoding="utf-8") as source:
                        yield re.sub(r"--.*", "", source.read())


class Rules(unittest.TestCase):
    def test_stated_theorems_have_proofs(self):
        checked = 0
        for crate in sorted(PROVED_TOTAL):
            path = os.path.join(ROOT, "crates", crate, "specs", "Theorems.antt")
            if not os.path.isfile(path):
                continue
            with open(path, encoding="utf-8") as source:
                stated = set(re.findall(r"(?m)^abbrev pub ([A-Z]\w*) : Type 0$", source.read()))
            proved = set()
            for text in antt_sources(crate):
                proved.update(re.findall(r"(?m)^(?:pub )?[a-z][\w'-]* :\s+([A-Z]\w*)[ \t]*$", text))
            checked += len(stated & proved)
            with self.subTest(crate=crate):
                self.assertEqual(stated - proved, HYPOTHESES.get(crate, set()))
        self.assertGreater(checked, 100)

    def test_proved_crates_stay_total(self):
        for crate, allowed in sorted(PROVED_TOTAL.items()):
            with self.subTest(crate=crate):
                src = os.path.join(ROOT, "crates", crate, "src")
                with open(os.path.join(src, "lib.rt")) as f:
                    root = f.read()
                self.assertRegex(root, r"(?m)^#!\[total\]", "%s lost #![total]" % crate)
                partial = 0
                for folder, _, names in os.walk(src):
                    for name in names:
                        if name.endswith(".rt"):
                            with open(os.path.join(folder, name)) as f:
                                partial += len(re.findall(r"(?m)^\s*#\[partial\]", f.read()))
                self.assertLessEqual(partial, allowed, "%s has more #[partial] functions than recorded" % crate)
                self.assertTrue(os.path.isfile(os.path.join(ROOT, "crates", crate, "proofs", "Lib.antt")))
                with open(os.path.join(ROOT, "crates", crate, "BUILD.bazel"), encoding="utf-8") as source:
                    build = source.read()
                self.assertNotIn("axioms", build, "%s uses axioms" % crate)

    def test_crate_roots_use_the_dialect(self):
        roots = [path for path in sources("crates") if path.endswith(os.path.join("src", "lib.rt"))]
        self.assertTrue(roots)
        for path in roots:
            with open(path, encoding="utf-8") as source:
                text = source.read()
            with self.subTest(path=os.path.relpath(path, ROOT)):
                self.assertIn("#![dialect(Rust)]", text)
                self.assertIn('#![targets("x86_64-linux")]', text)

    def test_the_machine_does_no_io(self):
        for path in sources("crates"):
            for number, line in code_lines(path):
                for pattern, what in FORBIDDEN:
                    with self.subTest(path=os.path.relpath(path, ROOT), line=number, rule=what):
                        self.assertIsNone(re.search(pattern, line), line.strip())

    def test_functions_are_small(self):
        for top in ("crates", "src", "tools"):
            for path in sources(top):
                for name, number, length in functions(path):
                    with self.subTest(path=os.path.relpath(path, ROOT), function=name, line=number):
                        self.assertLessEqual(length, LONGEST)

    def test_lines_are_not_too_wide(self):
        for top in ("crates", "src", "tools"):
            for path in sources(top):
                with open(path, encoding="utf-8") as source:
                    for number, line in enumerate(source, 1):
                        with self.subTest(path=os.path.relpath(path, ROOT), line=number):
                            self.assertLessEqual(len(line.rstrip("\n")), WIDEST)

    def test_no_rom_images_are_tracked(self):
        for folder, _, names in os.walk(ROOT):
            if os.sep + "." in folder or os.sep + "roms" in folder or os.sep + "build" in folder:
                continue
            for name in names:
                with self.subTest(file=name):
                    self.assertFalse(name.lower().endswith((".nes", ".fds", ".unf", ".unif")))


if __name__ == "__main__":
    unittest.main()
