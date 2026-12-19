"""The ratnes command line: what it accepts and what it refuses."""
import os
import re
import tempfile
import unittest

from harness import ines, ratnes


class Cli(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def rom(self, image, name="test.nes"):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as out:
            out.write(image)
        return path

    def test_prints_version(self):
        done = ratnes("--version")
        self.assertEqual(done.returncode, 0)
        self.assertTrue(done.stdout.startswith(b"ratnes "))

    def test_no_arguments_is_an_error(self):
        done = ratnes()
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(b"usage", done.stderr)

    def test_missing_rom_is_an_error(self):
        done = ratnes("run", os.path.join(self.dir.name, "absent.nes"), "--cycles", 1)
        self.assertNotEqual(done.returncode, 0)

    def test_garbage_is_not_a_rom(self):
        done = ratnes("run", self.rom(b"not a rom image at all"), "--cycles", 1)
        self.assertNotEqual(done.returncode, 0)

    def test_truncated_rom_is_refused(self):
        done = ratnes("run", self.rom(ines(b"")[:1000]), "--cycles", 1)
        self.assertNotEqual(done.returncode, 0)

    def test_unknown_board_is_refused(self):
        done = ratnes("run", self.rom(ines(b"", mapper=255)), "--cycles", 1)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(b"not supported", done.stderr)

    def test_run_needs_a_limit(self):
        done = ratnes("run", self.rom(ines(b"")))
        self.assertNotEqual(done.returncode, 0)

    def test_trace_lines_have_the_nestest_columns(self):
        done = ratnes("run", self.rom(ines(b"")), "--cycles", 64, "--trace")
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.decode().splitlines()
        self.assertTrue(lines)
        shape = re.compile(
            r"^[0-9A-F]{4}  A:[0-9A-F]{2} X:[0-9A-F]{2} Y:[0-9A-F]{2} P:[0-9A-F]{2} SP:[0-9A-F]{2} "
            r"PPU:[ 0-9]{3},[ 0-9]{3} CYC:\d+$")
        for line in lines:
            self.assertRegex(line, shape)

    def test_frames_limit_stops_the_run(self):
        done = ratnes("run", self.rom(ines(b"")), "--frames", 2)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
