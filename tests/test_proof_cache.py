"""Tests of tools/proof_cache.py: what a crate's key covers, and which files of a disk cache are a crate's."""
import contextlib
import hashlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools import proof_cache

# In place of Bazel: ppu needs cart, and cart has a .bzl file in another folder.
BAZEL = """#!/bin/sh
case "$3" in
    *//crates/cart*) printf '%s\\n' @@rattle+//library/std crates/cart tools/rules ;;
    *//crates/ppu*) printf '%s\\n' @@rattle+//library/std crates/cart crates/ppu tools/rules ;;
    *) printf '%s\\n' @@rattle+//library/std ;;
esac
"""


class KeyTests(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.root = Path(place.name) / "tree"
        fake = Path(place.name) / "bin" / "bazel"
        fake.parent.mkdir()
        fake.write_text(BAZEL)
        fake.chmod(0o755)
        for patch in (mock.patch.dict(os.environ, {
                          "PATH": "%s:%s" % (fake.parent, os.environ["PATH"]), "GIT_CONFIG_GLOBAL": os.devnull}),
                      mock.patch.object(proof_cache, "system", lambda: "ubuntu 24.04 x86_64")):
            patch.start()
            self.addCleanup(patch.stop)
        self.root.mkdir()
        self.git("init", "-q")
        for name in ("crates/cart/src/lib.rt", "crates/ppu/src/lib.rt", "crates/cart/proofs/Lib.antt",
                     "crates/apu/src/lib.rt", "tools/rules/own.bzl", "tools/rattle-source.sh",
                     "tools/preview-toolchain.sh", ".bazelversion", "docs/notes.txt",
                     ".github/workflows/check.yml"):
            self.write(name, "first of " + name)
        self.commit()
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.root)

    def git(self, *args):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a", "-c", "commit.gpgsign=false", *args],
                       cwd=self.root, check=True, capture_output=True)

    def write(self, name, text):
        (self.root / name).parent.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_text(text)

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "state")

    def key(self, crate):
        with contextlib.redirect_stderr(io.StringIO()):
            return proof_cache.key(crate)

    def changed(self, name, text="second"):
        """Which of the two crates' keys change with that file."""
        before = {crate: self.key(crate) for crate in ("cart", "ppu")}
        self.write(name, text)
        self.commit()
        return [crate for crate in before if self.key(crate) != before[crate]]

    def test_what_changes_a_key(self):
        for name, crates in (
                ("crates/cart/src/lib.rt", ["cart", "ppu"]), ("crates/cart/proofs/Lib.antt", ["cart", "ppu"]),
                ("crates/cart/src/more.rt", ["cart", "ppu"]), ("crates/ppu/src/lib.rt", ["ppu"]),
                ("tools/rules/own.bzl", ["cart", "ppu"]), ("tools/rattle-source.sh", ["cart", "ppu"]),
                ("tools/preview-toolchain.sh", ["cart", "ppu"]), (".bazelversion", ["cart", "ppu"]),
                (".bazelrc", ["cart", "ppu"]), ("MODULE.bazel", ["cart", "ppu"]),
                (".github/workflows/check.yml", ["cart", "ppu"]),
                ("crates/apu/src/lib.rt", []), ("docs/notes.txt", [])):
            with self.subTest(name=name):
                self.assertEqual(self.changed(name), crates)

    def test_same_tree_same_key(self):
        first = self.key("ppu")
        self.commit()
        self.assertEqual(self.key("ppu"), first)
        self.assertRegex(first, r"^ratnes-proof-\w+-ppu-[0-9a-f]{64}$")

    def test_mode_and_system(self):
        first = self.key("cart")
        with mock.patch.object(proof_cache, "system", lambda: "ubuntu 26.04 x86_64"):
            self.assertNotEqual(self.key("cart"), first)
        (self.root / "crates/cart/src/lib.rt").chmod(0o755)
        self.commit()
        self.assertNotEqual(self.key("cart"), first)

    def test_links_are_refused(self):
        os.symlink("../../../docs/notes.txt", self.root / "crates/cart/src/notes.txt")
        self.commit()
        with self.assertRaisesRegex(SystemExit, "(?s)can't cover.*crates/cart/src/notes.txt"):
            self.key("ppu")

    def test_bazel_has_to_name_the_crate(self):
        with self.assertRaisesRegex(SystemExit, "does not name crates/apu"):
            self.key("apu")


def field(number, value):
    """One field of a protocol buffer: a number, or bytes."""
    def varint(n):
        out = b""
        while True:
            out += bytes([n & 0x7F | (0x80 if n > 0x7F else 0)])
            n >>= 7
            if not n:
                return out

    if isinstance(value, int):
        return varint(number << 3) + varint(value)
    return varint(number << 3 | 2) + varint(len(value)) + value


class DiskCacheTests(unittest.TestCase):
    def setUp(self):
        place = tempfile.TemporaryDirectory()
        self.addCleanup(place.cleanup)
        self.cache, self.folder = Path(place.name) / "cache", Path(place.name) / "folder"

    def put(self, kind, name, data):
        path = proof_cache.stored(self.cache, kind, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return "%s/%s/%s" % (kind, name[:2], name)

    def blob(self, data):
        """Puts a file in the cache and returns its Digest and its place."""
        name = hashlib.sha256(data).hexdigest()
        where = self.put("cas", name, data) if data else None
        return field(1, name.encode()) + (field(2, len(data)) if data else b""), where

    def action(self, name, result):
        return self.put("ac", hashlib.sha256(name.encode()).hexdigest(), result)

    def theorem(self, crate, text):
        """An action of a proof, with one output, a folder of two files and something printed."""
        path = "bazel-out/k8-fastbuild/bin/crates/%s/%s.theorem" % (crate, crate)
        out, a = self.blob(text)
        one, b = self.blob(b"module one of " + text)
        two, c = self.blob(b"module two of " + text)
        none, _ = self.blob(b"")
        top = field(1, field(1, b"one") + field(2, one)) + field(1, field(1, b"none") + field(2, none))
        below = field(1, field(1, b"two") + field(2, two) + field(4, 1))
        tree, d = self.blob(field(1, top) + field(2, below))
        printed, e = self.blob(b"note about " + text)
        result = (field(2, field(1, path.encode()) + field(2, out)) + field(4, 0) + field(8, printed)
                  + field(3, field(1, (path + ".cache").encode()) + field(3, tree)))
        return {self.action(crate, result), a, b, c, d, e}

    def found(self, crate):
        top = self.folder / crate
        return {str(path.relative_to(top)) for path in top.rglob("*") if path.is_file()}

    def test_each_crate_gets_its_own(self):
        cart, ppu = self.theorem("cart", b"cart's"), self.theorem("ppu", b"ppu's")
        library, _ = self.blob(b"library's")
        self.action("std", field(2, field(1, b"bazel-out/k8-fastbuild/bin/external/rattle+/library/std/std.rtb") + field(2, library)))
        with contextlib.redirect_stdout(io.StringIO()):
            proof_cache.publish(self.cache, self.folder, ["cart", "ppu"])
        self.assertEqual(self.found("cart"), cart)
        self.assertEqual(self.found("ppu"), ppu)

        # Another run's cache has one of the files already and gets the rest.
        other = self.folder.parent / "other"
        there = other / sorted(cart)[0]
        there.parent.mkdir(parents=True)
        there.write_bytes((self.cache / sorted(cart)[0]).read_bytes())
        with contextlib.redirect_stdout(io.StringIO()):
            proof_cache.take(self.folder, other)
        got = {str(path.relative_to(other)) for path in other.rglob("*") if path.is_file()}
        self.assertEqual(got, cart | ppu)
        for name in got:
            self.assertEqual((other / name).read_bytes(), (self.cache / name).read_bytes())

    def test_shared_files_go_to_both(self):
        self.theorem("cart", b"the same")
        self.theorem("ppu", b"the same")
        with contextlib.redirect_stdout(io.StringIO()):
            proof_cache.publish(self.cache, self.folder, ["cart", "ppu"])
        self.assertEqual({it for it in self.found("cart") if it.startswith("cas/")},
                         {it for it in self.found("ppu") if it.startswith("cas/")})

    def test_none(self):
        library, _ = self.blob(b"library's")
        self.action("std", field(2, field(1, b"bazel-out/k8-fastbuild/bin/external/rattle+/library/std/std.rtb") + field(2, library)))
        proof_cache.none(self.cache)
        self.theorem("cart", b"cart's")
        with self.assertRaisesRegex(SystemExit, "already has results of .*cart.theorem"):
            proof_cache.none(self.cache)

    def test_nothing_built(self):
        self.theorem("cart", b"cart's")
        with self.assertRaisesRegex(SystemExit, "left nothing of crates/ppu"):
            proof_cache.publish(self.cache, self.folder, ["ppu"])

    def test_nothing_to_take(self):
        proof_cache.take(self.folder, self.cache)
        self.assertFalse(self.cache.exists())


if __name__ == "__main__":
    unittest.main()
