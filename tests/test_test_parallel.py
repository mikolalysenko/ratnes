"""Tests of tools/test_parallel.py: what it must notice, on small suites of its own."""
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest

from tools import test_parallel

TESTS = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(os.path.dirname(TESTS), "tools", "test_parallel.py")
GOOD = """
    import unittest
    class Good(unittest.TestCase):
        def test_one(self): pass
        def test_two(self): pass
"""


class RunnerTests(unittest.TestCase):
    def run_it(self, files, *options):
        """The status and the output of a run on a tree with these files in tests/."""
        with tempfile.TemporaryDirectory() as root:
            os.mkdir(os.path.join(root, "tools"))
            os.mkdir(os.path.join(root, "tests"))
            runner = shutil.copy(RUNNER, os.path.join(root, "tools"))
            for name, text in files.items():
                with open(os.path.join(root, "tests", name), "w", encoding="utf-8") as out:
                    out.write(textwrap.dedent(text))
            # This test may itself be run by the runner, which tells its processes so in this variable.
            env = {name: value for name, value in os.environ.items() if name != "RATNES_TEST_RESULT"}
            done = subprocess.run([sys.executable, "-B", runner, *options], cwd=root, env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120)
            return done.returncode, done.stdout

    def fails(self, files, *wanted, options=()):
        status, text = self.run_it({"test_good.py": GOOD, **files}, *options)
        self.assertEqual(status, 1, text)
        for part in wanted:
            self.assertIn(part, text)
        self.assertRegex(text.splitlines()[-1], r"^FAILED \(")

    def test_all_pass(self):
        status, text = self.run_it({"test_good.py": GOOD, "test_more.py": """
            import unittest
            class Skips(unittest.TestCase):
                @classmethod
                def setUpClass(cls): raise unittest.SkipTest("no file")
                def test_a(self): pass
                def test_b(self): pass
            class Others(unittest.TestCase):
                @unittest.skip("not now")
                def test_c(self): pass
                @unittest.expectedFailure
                def test_d(self): self.fail()
                def test_e(self):
                    for i in range(3):
                        with self.subTest(i=i): self.assertLess(i, 3)
        """})
        self.assertEqual(status, 0, text)
        # As unittest counts: a class whose set-up skips is one skip and no test.
        self.assertIn("Ran 5 tests of 7 (the others are in classes that skipped) in 2 files", text)
        self.assertEqual(text.splitlines()[-1], "OK (skipped=2, expected failures=1)")

    def test_same_test_twice(self):
        # A second name for a class has its tests run twice, as unittest does.
        status, text = self.run_it({"test_good.py": GOOD + "    Again = Good\n"})
        self.assertEqual(status, 0, text)
        self.assertIn("Ran 4 tests of 4 in 1 files", text)

    def test_slow_names_are_there(self):
        for name in test_parallel.SLOW:
            with self.subTest(name=name):
                file, _, kind = name.partition(".")
                with open(os.path.join(TESTS, file + ".py"), encoding="utf-8") as source:
                    self.assertIn("class %s(" % kind if kind else "class ", source.read())

    def test_verbose_names_each_test(self):
        status, text = self.run_it({"test_good.py": GOOD}, "-v")
        self.assertEqual(status, 0, text)
        self.assertRegex(text, r"test_one .*\.\.\. ok")
        self.assertRegex(text, r"test_two .*\.\.\. ok")

    def test_selection(self):
        files = {"test_good.py": GOOD, "test_more.py": GOOD.replace("test_two", "test_three")}
        status, text = self.run_it(files, "-k", "test_three")
        self.assertEqual(status, 0, text)
        self.assertIn("Ran 1 tests of 1 in 2 files", text)
        status, text = self.run_it(files, "-k", "test_four")
        self.assertEqual(status, 1, text)
        self.assertIn("there is no test to run", text)

    def test_failures(self):
        self.fails({"test_bad.py": """
            import unittest
            class Bad(unittest.TestCase):
                def test_wrong(self): self.assertEqual(1, 2)
                def test_error(self): raise KeyError("lost key")
        """}, "FAIL: test_wrong", "AssertionError: 1 != 2", "ERROR: test_error", "lost key", "Ran 4 tests of 4")

    def test_unexpected_success(self):
        self.fails({"test_bad.py": """
            import unittest
            class Bad(unittest.TestCase):
                @unittest.expectedFailure
                def test_works(self): pass
        """}, "UNEXPECTED SUCCESS: test_works")

    def test_class_that_cannot_be_set_up(self):
        self.fails({"test_bad.py": """
            import unittest
            class Bad(unittest.TestCase):
                @classmethod
                def setUpClass(cls): raise OSError("no place")
                def test_a(self): pass
        """}, "no place")

    def test_process_that_ends(self):
        # Neither a signal nor a quiet exit in the middle of a test may pass for a success.
        for ending in ("os.kill(os.getpid(), 9)", "os._exit(0)"):
            with self.subTest(ending=ending):
                self.fails({"test_bad.py": """
                    import os, unittest
                    class Bad(unittest.TestCase):
                        def test_a(self): pass
                        def test_b(self): %s
                """ % ending}, "test_bad crashed", "Ran 2 tests of 4")

    def test_file_that_cannot_be_loaded(self):
        self.fails({"test_bad.py": "import no_such_module\n"}, "no_such_module")

    def test_file_without_tests(self):
        self.fails({"test_bad.py": "import unittest\n"}, "test_bad.py has no test")

    def test_tests_that_get_lost(self):
        self.fails({"test_bad.py": """
            import os, unittest
            class Bad(unittest.TestCase):
                def test_a(self): pass
                if "RATNES_TEST_RESULT" not in os.environ:
                    def test_b(self): pass
        """}, "test_bad.Bad.test_b did not run as often as test_bad.py has it", "Ran 3 tests of 4")

    def test_first_failure_stops_it(self):
        self.fails({"test_bad.py": """
            import unittest
            class Bad(unittest.TestCase):
                def test_a(self): self.fail()
                def test_b(self): pass
        """}, "FAIL: test_a", "Ran 1 tests of 4", options=("-f", "-j", "1"))


if __name__ == "__main__":
    unittest.main()
