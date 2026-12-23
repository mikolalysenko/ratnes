"""Tests for compact files of books: formats 5, 6 and 7 of `liftcheck --joint FILE`.

They have the contracts and rows of formats 1, 2 and 3, each row told by what
changes from the one before (docs/semantics-lift.md). So every test of those
formats has to come out the same, down to the place that a refusal names. The
rest is about damaged files: whatever is in them, the answer is a refusal.
"""
import os
import resource
import struct
import subprocess
import tempfile
import unittest

from tests import test_lift_joint, test_lift_sums, test_lift_terms
from tests.compact_book import COMPACT, compact, compact_parts, number
from tests.test_lift_joint import UNCOVERED, JointCase, make_joint, pack_joint, run_files
from tests.test_liftcheck import LIFTCHECK


NO_ROWS = "contract entry or return PC/SP"


def pack_compact(joint):
    data = compact(pack_joint(joint))
    assert data[4] > COMPACT
    return data


def in_compact_form(module):
    """The test classes of a module that check a file of books, with compact files."""
    for name, case in vars(module).items():
        if isinstance(case, type) and issubclass(case, JointCase) and case.__module__ == module.__name__:
            if any(k.startswith("test") for k in vars(case)) and name != "FileTests":
                more = {"pack": staticmethod(pack_compact), "__module__": __name__}
                yield f"Compact{name}", type(f"Compact{name}", (case,), more)


for _module in (test_lift_joint, test_lift_terms, test_lift_sums):
    globals().update(in_compact_form(_module))


class DamagedTests(JointCase):
    MEMORY = 1 << 30

    def setUp(self):
        super().setUp()
        self.place = tempfile.TemporaryDirectory()
        self.addCleanup(self.place.cleanup)
        for name, data in (("rom", self.rom), ("cert", self.cert)):
            with open(os.path.join(self.place.name, name), "wb") as f:
                f.write(data)
        self.parts = compact_parts(pack_joint(self.joint))
        self.data = b"".join(self.parts.values())

    def start_of(self, name):
        names = list(self.parts)
        return sum(len(self.parts[k]) for k in names[:names.index(name)])

    def check(self, data, more=()):
        return run_files(self.rom, self.cert, ("--joint", "f", *more), f=data)

    def refused(self, data):
        result = self.check(data)
        self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
        self.assertTrue(result.stderr.startswith("rejected: "), result.stderr)

    def test_much_smaller(self):
        old = pack_joint(self.joint)
        table = len(self.parts["table"])
        self.assertLess(2 * (len(self.data) - table), len(old) - table)
        self.accepts(self.check(self.data))

    def test_format_number(self):
        # Compact content under an old number, old content under a compact one,
        # and numbers that don't exist.
        old = pack_joint(self.joint)
        self.refused(self.data[:4] + b"\x01" + self.data[5:])
        self.refused(old[:4] + b"\x05" + old[5:])
        for v in (0, 4, 8, 9, 255):
            with self.subTest(format=v):
                self.rejects(self.check(self.data[:4] + bytes([v]) + self.data[5:]),
                             "unsupported certificate version")

    def test_cut_off(self):
        for name in self.parts:
            start, size = self.start_of(name), len(self.parts[name])
            for end in {start, start + 1, start + size // 3, start + size // 2, start + size - 1}:
                if end >= 4:
                    with self.subTest(part=name, end=end):
                        self.refused(self.data[:end])

    def test_bytes_after_the_end_do_not_count(self):
        self.accepts(self.check(self.data + b"\x01"))

    def test_length_of_a_listing(self):
        # Without it the rows of the next contract would not be found.
        at = self.start_of("rows")
        count, size = struct.unpack_from("<II", self.data, at)
        for wrong in (size - 1, size + 1, 0, 0xFFFFFFFF):
            with self.subTest(size=wrong):
                bad = self.data[:at + 4] + struct.pack("<I", wrong) + self.data[at + 8:]
                self.rejects(self.check(bad), f"{UNCOVERED} [{NO_ROWS} table=0 row=0 pc=? node=0 target=0]")
        for wrong in (count - 1, count + 1, 0, 0xFFFFFFFF):
            with self.subTest(count=wrong):
                self.refused(self.data[:at] + struct.pack("<I", wrong) + self.data[at + 4:])

    def test_first_byte_of_the_first_row(self):
        # The first entry is told from a state of which nothing is known, so
        # changes to items that it doesn't have come up here too.
        at = self.start_of("books") + 2 + 256 + 1 + 4
        self.any_answer(at, range(256))

    def test_changes_beyond_the_list(self):
        # Four changes to sets where the row before has none: another value,
        # one left out, and both again after more items than there are.
        at = self.start_of("books") + 2 + 256 + 1 + 4
        for change in (number(0) + number(1), number(1), number(4000) + number(7), number(4001)):
            row = bytes([16]) + number(1) + change
            with self.subTest(change=change.hex()):
                self.refused(self.data[:at] + row + self.data[at:])

    def any_answer(self, at, values):
        """With another value there the checker doesn't fail. It may even accept: a
        cycle more or less in a row that nothing depends on. And it may run out of
        memory, as with any file whose rows ask to be split on too many bytes."""
        for v in values:
            with self.subTest(at=at, value=v):
                result, peak = self.check_within(self.data[:at] + bytes([v]) + self.data[at + 1:])
                if result.returncode == 0:
                    self.accepts(result)
                elif result.returncode < 0:
                    self.assertGreater(peak, self.MEMORY // 5, "it stopped, but not for lack of memory")
                else:
                    self.assertEqual((result.returncode, result.stdout), (1, ""), result.stderr)
                    self.assertTrue(result.stderr.startswith("rejected: "), result.stderr)

    def check_within(self, data, more=()):
        """The result with a limit on memory, and the most that it took."""
        def limited():
            resource.setrlimit(resource.RLIMIT_AS, (self.MEMORY, self.MEMORY))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))

        command = [os.path.abspath(LIFTCHECK), "rom", "cert", "--joint", "f", *more]
        with open(os.path.join(self.place.name, "f"), "wb") as f:
            f.write(data)
        with tempfile.TemporaryFile("w+") as out, tempfile.TemporaryFile("w+") as err:
            child = subprocess.Popen(command, cwd=self.place.name, stdout=out, stderr=err, preexec_fn=limited)
            _, status, used = os.wait4(child.pid, 0)
            child.returncode = os.waitstatus_to_exitcode(status)
            out.seek(0)
            err.seek(0)
            result = subprocess.CompletedProcess(command, child.returncode, out.read(), err.read())
        return result, used.ru_maxrss * 1024

    def test_any_byte_changed(self):
        start = self.start_of("books")
        for i in range(start, len(self.data)):
            self.any_answer(i, [self.data[i] ^ (1 << i % 8)])


del JointCase       # its subclasses above are the tests


if __name__ == "__main__":
    unittest.main()
