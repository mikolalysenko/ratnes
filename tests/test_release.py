"""The release walkthrough must also work with a checkout and a checked executable."""
import os
from pathlib import Path
import re
import sys
import tempfile
import unittest

import harness

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.release import native, package, smoke
from tools.sentar import __version__
from tools.sentar.demo import KEYS
from tools.video.movie_util import format_pad_str


class Quickstart(unittest.TestCase):
    def test_windows_runtime_check(self):
        package.check_windows_runtime("ratnes.exe", b"KERNEL32.dll\0msvcrt.dll\0ntdll.dll\0")
        for dll in (b"VCRUNTIME140.dll", b"vcruntime140_1.DLL", b"MSVCP140.dll", b"MSVCR120.dll"):
            with self.subTest(dll=dll), self.assertRaisesRegex(ValueError, "probe.exe references"):
                package.check_windows_runtime("probe.exe", b"MZ\0" + dll + b"\0")

    def test_offline_guide(self):
        guide = (ROOT / "docs/guide.html").read_text(encoding="utf-8")
        answers, = re.findall(r"^const answers = \[(.+)\];$", guide, re.M)
        self.assertEqual(answers.split(","), [repr(format_pad_str(key)) for key in KEYS])
        self.assertNotIn("<script src=", guide)
        self.assertNotIn("https://", guide)
        self.assertNotIn("http://", guide)

    def test_example(self):
        exe = str(Path(harness.RATNES).resolve())
        env = dict(os.environ, RATNES=exe)
        sentar = [sys.executable, "-B", str(ROOT / "tools/sentar")]
        with tempfile.TemporaryDirectory(prefix="ratnes docs ") as folder:
            root = Path(folder)
            self.assertEqual(smoke.run([*sentar, "--version"], root, env).strip(), "sentar " + __version__)
            self.assertTrue(smoke.run([exe, "--version"], root, env).startswith("ratnes " + __version__))
            smoke.example(root, exe, sentar, env)

    def test_translation_preserves_code(self):
        text = """#![dialect(Rust)]
#[total]
fn add(n: u8) -> u8
    ensures { result ≡ n }
{
    prove! { { x } };
    n
}
"""
        self.assertEqual(native.translate(text).splitlines(), ["", "", "fn add(n: u8) -> u8", "", "{", "", "    n", "}"])
        for wrong in ("ensures { unfinished", "ghost { x } let n = 3;", "prove! { x } }"):
            with self.assertRaises(ValueError):
                native.translate(wrong)
