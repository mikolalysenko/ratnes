"""Smoke tests for the ratnes command line."""
import os
import subprocess
import unittest

RATNES = os.environ.get("RATNES", "build/ratnes-dev")


class Version(unittest.TestCase):
    def test_prints_version(self):
        done = subprocess.run([RATNES, "--version"], capture_output=True, timeout=30)
        self.assertEqual(done.returncode, 0)
        self.assertTrue(done.stdout.startswith(b"ratnes "))


if __name__ == "__main__":
    unittest.main()
