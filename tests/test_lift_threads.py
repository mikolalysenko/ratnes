"""Tests for `liftcheck ROM CERT --joint FILE --threads N`.

The contracts of a compact file of books are checked on several threads. The
answer has to be the one without the option, with the same words and the same
place, whatever the number of threads and whichever of them is done first. So
every test of the compact files runs again here with each number of threads.
"""
import unittest

from tests import test_lift_compact
from tests.test_lift_compact import NO_ROWS, pack_compact
from tests.test_lift_joint import (
    PLACE,
    SLOT,
    UNCOVERED,
    JointCase,
    pack_joint,
    run_files,
    slot_side,
)

THREADS = (1, 2, 4, 8)
OLD_FORM = "--threads needs a compact file of books: format 5, 6 or 7 instead of 1, 2 or 3"
MODES = "--threads needs --joint, without --via, --segment or --also"
NUMBERS = "expected --threads with a number from 1 to 16"


def threads(n):
    return ("--threads", str(n))


def answer(result):
    return result.returncode, result.stdout, result.stderr


class Alike:
    """Every run is one without the option, and the ones with it give the same."""

    def run_it(self, cert=None, args=()):
        plain = super().run_it(cert, args)
        for n in THREADS:
            with self.subTest(threads=n):
                self.assertEqual(answer(super().run_it(cert, (*args, *threads(n)))), answer(plain))
        return plain


for _name, _case in list(vars(test_lift_compact).items()):
    if _name.startswith("Compact") and issubclass(_case, JointCase):
        _name = _name.replace("Compact", "Threaded", 1)
        globals()[_name] = type(_name, (Alike, _case), {"__module__": __name__})
del _name, _case


class ManyTests(Alike, JointCase):
    """Fifteen books with 31 contracts, all but three of them of no use."""

    pack = staticmethod(pack_compact)
    BOOKS = 15

    def setUp(self):
        super().setUp()
        for _ in range(self.BOOKS - 2):
            more = slot_side()
            more.cells = set()
            more.contracts.append(self.short())
            self.joint.sides.append(more)
        self.joint.bonds = [(0, [0] * self.BOOKS, [1])]

    @staticmethod
    def short():
        """A contract of the second book that starts in the middle and has fewer rows."""
        k = slot_side().contracts[0]
        k.rows = k.rows[k.at("wait"):]
        k.entry = k.rows[0]
        return k

    def spoil(self, book, contract, name="load"):
        """Leave out a row, so that the one before it has no place to go to."""
        k = self.joint.sides[book].contracts[contract]
        del k.rows[k.at(name)]

    def test_accepted(self):
        self.accepts(self.run_it())
        for n in (3, 5, 7, 15, 16):
            with self.subTest(threads=n):
                self.accepts(super(Alike, self).run_it(args=threads(n)))

    def test_order_of_the_options(self):
        data = self.pack(self.joint)
        self.accepts(run_files(self.rom, self.cert, ("--threads", "4", "--joint", "f"), f=data))
        self.accepts(run_files(self.rom, self.cert, ("--joint", "f", "--expect-bound", "3", "--threads", "4"), f=data))

    def test_one_refusal(self):
        for book, contract in ((1, 0), (2, 0), (2, 1), (8, 0), (8, 1), (14, 0), (14, 1)):
            with self.subTest(book=book, contract=contract):
                kept = self.joint.sides[book]
                self.joint.sides[book] = slot_side()
                self.joint.sides[book].cells = kept.cells
                self.joint.sides[book].contracts += kept.contracts[1:]
                self.spoil(book, contract)
                self.refuses_row(book, contract, "note", PLACE)
                self.joint.sides[book] = kept
                kept.contracts[contract] = self.short() if contract else slot_side().contracts[0]
        self.accepts(self.run_it())

    def test_first_and_last_contract(self):
        # The first one has the price, and no other book can help it.
        self.main.contracts[0].row("store 3").g += 1
        first = answer(self.run_it())
        self.assertIn(" table=0 row=0 ", first[2])
        self.spoil(self.BOOKS - 1, 1)
        self.assertEqual(answer(self.run_it()), first)

    def test_two_refusals(self):
        # The later one is in a short contract, and found first.
        for first, last in (((2, 0), (2, 1)), ((3, 0), (3, 1)), ((5, 0), (12, 1)), ((13, 1), (14, 1))):
            with self.subTest(first=first, last=last):
                self.setUp()
                self.spoil(*last, name="fetch")
                self.refuses_row(*last, "bump", PLACE)
                self.spoil(*first)
                self.refuses_row(*first, "note", PLACE)

    def test_all_refused(self):
        for k in range(2, self.BOOKS):
            self.spoil(k, 0)
            self.spoil(k, 1, name="fetch")
        for _ in range(5):
            self.refuses_row(2, 0, "note", PLACE)

    def test_fact_without_an_owner(self):
        # This is found before the contracts, whatever is wrong with them.
        self.spoil(8, 0)
        self.helper.cells.remove(SLOT)
        self.refuses_table(SLOT)

    def test_member(self):
        self.joint.bonds = [(0, [0, 1] + [0] * (self.BOOKS - 2), [1])]
        self.refuses_member("entry of a book", 1)

    def test_one_large_contract(self):
        # It has more rows than all others together, and comes last.
        k = self.joint.sides[-1].contracts[1]
        k.rows += [r for _ in range(40) for r in self.short().rows]
        self.accepts(self.run_it())
        self.spoil(7, 0)
        self.refuses_row(7, 0, "note", PLACE)


class DamagedTests(test_lift_compact.DamagedTests):
    """The same answer for files that are cut off or have a wrong byte."""

    THREADS = (1, 3, 8)

    def check(self, data, more=()):
        plain = super().check(data, more)
        for n in self.THREADS:
            if data[4:8] in (b"\1\0\0\0", b"\2\0\0\0", b"\3\0\0\0"):
                self.rejects(super().check(data, threads(n)), OLD_FORM)
            else:
                self.assertEqual(answer(super().check(data, threads(n))), answer(plain))
        return plain

    def check_within(self, data, more=()):
        plain, peak = super().check_within(data, more)
        threaded, used = super().check_within(data, threads(4))
        if plain.returncode < 0 or threaded.returncode < 0:
            self.assertGreater(max(peak, used), self.MEMORY // 5, "it stopped, but not for lack of memory")
        else:
            self.assertEqual(answer(threaded), answer(plain))
        return plain, peak

    def test_no_rows_at_all(self):
        # The file ends where the rows start, or inside the first length.
        at = self.start_of("rows")
        for end in (at, at + 3, at + 6):
            self.rejects(self.check(self.data[:end]),
                         f"{UNCOVERED} [{NO_ROWS} table=0 row=0 pc=? node=0 target=0]")


class OptionTests(JointCase):
    def run_args(self, *args, data=None):
        data = data or pack_compact(self.joint)
        return run_files(self.rom, self.cert, args, f=data, b=b"RLTB" + data[4:], t=b"")

    def test_old_form(self):
        self.rejects(self.run_args("--joint", "f", "--threads", "2", data=pack_joint(self.joint)), OLD_FORM)
        self.rejects(self.run_args("--joint", "f", "--threads", "1", data=pack_joint(self.joint)), OLD_FORM)

    def test_numbers(self):
        for n in ("0", "17", "4294967297", "-1", "two", ""):
            with self.subTest(n=n):
                self.rejects(self.run_args("--joint", "f", "--threads", n), NUMBERS)
        self.rejects(self.run_args("--joint", "f", "--threads"), "missing value for option --threads")
        twice = self.run_args("--joint", "f", "--threads", "2", "--threads", "2")
        self.assertEqual(answer(twice), (2, "", "rejected: duplicate option: --threads\n"))

    def test_other_modes(self):
        via = ("--via", "0010&FF=01", "--via-delay", "1")
        segment = (*via, "--segment", "t", "--remaining", "1")
        for args in (
            (),
            ("--book", "b"),
            ("--contracts", "1"),
            ("--joint", "f", *via),
            ("--joint", "f", *segment),
            (*segment, "--segment-joint", "f"),
            (*segment, "--then", "1", "1", "t", "--then-joint", "f"),
            ("--joint", "f", *segment, "--then", "1", "1", "t"),
            (*segment, "--also", "t", "--also-joint", "f"),
        ):
            with self.subTest(args=args):
                self.rejects(self.run_args(*args, "--threads", "2"), MODES)
                self.rejects(self.run_args("--threads", "2", *args), MODES)
        self.rejects(self.run_args("--joint", "f", "--blocks", "t", "--threads", "2"),
                     "--threads needs a raw v3 certificate")

    def test_files(self):
        for data, message in (
            (b"RLTB" + pack_compact(self.joint)[4:], "bad magic (expected RLTJ)"),
            (b"RLTJ\x08\0\0\0", "unsupported certificate version"),
        ):
            with self.subTest(message=message):
                self.rejects(self.run_args("--joint", "f", "--threads", "2", data=data), message)
        self.rejects(self.run_args("--joint", "absent", "--threads", "2"),
                     "cannot read book absent: No such file or directory (os error 2)")


del JointCase       # its subclasses above are the tests


if __name__ == "__main__":
    unittest.main()
