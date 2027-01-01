"""Tests for `--threads N` with several tables: `--segment-joint`, `--also-joint`
and `--gate-joint`.

The contracts of each compact file of books are checked on several threads, one
file after the other. As with a single file (tests/test_lift_threads.py), the
answer has to be the one without the option, with the same words and the same
place. So every test of the gates runs again here with each number of threads.
"""
import unittest

from tests import test_lift_gate as gate
from tests.test_batch import CheckpointTests
from tests.test_lift_compact import pack_compact
from tests.test_lift_gate import END, START, Gate, GateCase, goal_member, member, name, start, table
from tests.test_lift_joint import PLACE, UNCOVERED, pack_joint, run_files, turns_of
from tests.test_lift_threads import THREADS, answer, threads


class Alike:
    """Every run is one without the option, and the ones with it give the same."""

    def run_gates(self, gates, books, enters=((START, name(0)),), rows=None, packed=False, extra=(), at=0, **files):
        def go(books, extra):
            return super(Alike, self).run_gates(gates, books, enters, rows, packed, extra, at, **files)

        plain = go(books, extra)
        small = [b if isinstance(b, bytes) else pack_compact(b) for b in books]
        for n in THREADS:
            with self.subTest(threads=n):
                self.assertEqual(answer(go(small, (*threads(n), *extra))), answer(plain))
        return plain


FIRST = ("--gates-first", "1")


class SameVerdict:
    """With `--gates-first` the same is accepted, with the same words. What is refused
    may have another fault named first."""

    def run_gates(self, gates, books, enters=((START, name(0)),), rows=None, packed=False, extra=(), at=0, **files):
        def go(extra):
            return super(SameVerdict, self).run_gates(gates, books, enters, rows, packed, extra, at, **files)

        plain, first = go(extra), go((*FIRST, *extra))
        self.assertEqual((first.returncode, first.stdout), (plain.returncode, plain.stdout), first.stderr)
        return plain


for _name, _case in list(vars(gate).items()):
    if _name.endswith("Tests") and isinstance(_case, type) and issubclass(_case, GateCase):
        _name = f"Threaded{_name}"
        globals()[_name] = type(_name, (Alike, _case), {"__module__": __name__})
        _name = _name.replace("Threaded", "GatesFirst")
        globals()[_name] = type(_name, (SameVerdict, _case), {"__module__": __name__})
del _name, _case


class OldFormTests(gate.ThreeBooks):
    def test_one_thread_reads_it(self):
        books = [pack_joint(self.books[0]), pack_compact(self.books[1]), pack_joint(self.books[2])]
        self.accepts(self.run_gates(self.gates, books, extra=threads(4)))

    def test_refusal(self):
        k = self.books[1].sides[0].contracts[0]
        del k.rows[k.at("load 2")]
        plain = self.go()
        self.assertIn(UNCOVERED, plain.stderr)
        self.assertEqual(answer(self.go(extra=threads(4))), answer(plain))


class FaultTests(gate.ThreeBooks):
    """Mistakes in several files: the first file with one is named, and in it the first
    contract, whichever thread is done first."""

    def spoil(self, k):
        c = self.books[k].sides[0].contracts[0]
        del c.rows[c.at(f"load {k + 1}")]

    def test_two_files(self):
        self.spoil(1)
        self.spoil(2)
        books = [pack_compact(b) for b in self.books]
        for n in THREADS:
            with self.subTest(threads=n):
                result = self.run_gates(self.gates, books, extra=threads(n))
                self.assertEqual((result.returncode, result.stdout), (1, ""))
                self.assertTrue(result.stderr.startswith(f"rejected: {UNCOVERED} [{PLACE} table=0 book=0 row=0 "))
                self.assertTrue(result.stderr.endswith(" [b1]\n"), result.stderr)


class ManyContractsTests(Alike, gate.ThreeBooks):
    """One file with more contracts than a thread takes at once. Each run is compared with
    the one without the option."""

    def with_faults(self, faults):
        bonds = [self.one] * 9
        for i, to in faults.items():
            bonds[i] = (name(1), [0], [to])
        self.books[1].bonds = bonds
        return self.run_gates(self.gates, self.books)

    def setUp(self):
        super().setUp()
        [self.one] = self.books[1].bonds

    def test_accepted(self):
        self.accepts(self.with_faults({}))

    def test_one_fault(self):
        for i in range(9):
            with self.subTest(contract=i):
                self.assertEqual(self.with_faults({i: name(9)}).returncode, 1)

    def test_the_first_of_two_is_named(self):
        # An exit in the wrong row, and one in a row that there is not.
        inside, nowhere = self.with_faults({4: name(0)}).stderr, self.with_faults({4: name(9)}).stderr
        self.assertNotEqual(inside, nowhere)
        for i, k in ((0, 8), (1, 2), (3, 4), (6, 7)):
            with self.subTest(contracts=(i, k)):
                self.assertEqual(self.with_faults({i: name(0), k: name(9)}).stderr, inside)
                self.assertEqual(self.with_faults({i: name(9), k: name(0)}).stderr, nowhere)


class FirstLookTests(gate.ThreeBooks):
    """With `--gates-first`, what the gates ask is compared before the rows of any book are
    read. Here a book has a wrong row too, and the answer doesn't name it."""

    def setUp(self):
        super().setUp()
        c = self.books[0].sides[0].contracts[0]
        del c.rows[c.at("load 1")]

    def each(self, message, **more):
        for pack in (pack_joint, pack_compact):
            books = [pack(b) for b in self.books]
            for n in (None, *THREADS):
                with self.subTest(pack=pack.__name__, threads=n):
                    extra = (*FIRST, *threads(n)) if n else FIRST
                    self.rejects(self.run_gates(self.gates, books, extra=extra, **more), message)

    def test_the_book_is_wrong(self):
        self.assertIn(UNCOVERED, self.go().stderr)
        self.assertEqual(answer(self.go(extra=FIRST)), answer(self.go()))

    def test_without_the_option_the_book_comes_first(self):
        self.gates[2].claim += 1
        self.assertIn(UNCOVERED, self.go().stderr)

    def test_the_option_itself(self):
        self.rejects(self.go(extra=("--gates-first", "2")), "expected --gates-first 1")
        result = self.go(extra=(*FIRST, *FIRST))
        self.assertEqual((result.returncode, result.stderr), (2, "rejected: duplicate option: --gates-first\n"))

    def test_a_claim_of_a_gate(self):
        self.gates[2].claim += 1
        self.each(f"gate=2 row=0 exit=0: {gate.PRICE} [b2]")

    def test_the_claim_of_the_table(self):
        self.each(f"gate=0 row=0: {gate.PRICE} [g]", rows=(member(1, 4), goal_member()))

    def test_a_book_is_missing(self):
        self.books.pop()
        self.each(f"gate=2 row=0: {gate.UNSERVED} [g]")


class MemberTests(gate.ThreeBooks):
    """A table of many members, so that each worker has several turns. The first
    member goes on through a gate, and the others hold by themselves."""

    FIRST, COUNT = 3, 100

    def many(self, wrong=(), first=member(1, 3)):
        rows = [gate.lift.all_states_member(), first, goal_member()]
        for i in range(self.FIRST, self.FIRST + self.COUNT):
            rows.append(member(3, 2 if i in wrong else 1))     # one frame before the end
        return gate.pack_cert_v3(0, [(gate.DONE, 1, 0xFF)], rows, [gate.pot_v3()] * len(rows), all_states_idx=0,
                                 wait_for_start=True, require_dmc_silent=True, max_nodes=16384)

    def test_accepted(self):
        plain = self.go(rows=self.many())
        self.accepts(plain)
        for n in THREADS:
            with self.subTest(threads=n):
                self.assertEqual(answer(self.go(rows=self.many(), extra=threads(n))), answer(plain))

    def test_the_first_wrong_member_is_named(self):
        last = self.FIRST + self.COUNT - 1
        for wrong in ({self.FIRST}, {40}, {40, 41}, {90, 40}, {last}, {last, 60}):
            rows = self.many(wrong)
            plain = self.go(rows=rows)
            self.assertEqual((plain.returncode, plain.stdout), (1, ""))
            self.assertIn(f" table=0 row={min(wrong)} ", plain.stderr)
            for n in THREADS:
                with self.subTest(threads=n, wrong=wrong):
                    self.assertEqual(answer(self.go(rows=rows, extra=threads(n))), answer(plain))

    def test_a_wrong_member_before_a_gate(self):
        """No worker marks a member that goes on through a gate, so only the last look can refuse it."""
        too_much, too_wide = member(1, 4), member(1, 3, clear=False)
        for first, message in ((too_much, gate.PRICE), (too_wide, gate.MEMBER)):
            rows = self.many(first=first)
            plain = self.go(rows=rows)
            self.rejects(plain, f"gate=0 row=0: {message} [g]")
            for n in THREADS:
                with self.subTest(threads=n, message=message):
                    self.assertEqual(answer(self.go(rows=rows, extra=threads(n))), answer(plain))

    def test_gates_are_still_looked_at(self):
        """The marks say nothing about the member that goes on through a gate."""
        self.gates[2].claim += 1
        rows = self.many()
        plain = self.go(rows=rows)
        self.assertEqual(plain.returncode, 1)
        for n in THREADS:
            with self.subTest(threads=n):
                self.assertEqual(answer(self.go(rows=rows, extra=threads(n))), answer(plain))


class TableTests(gate.TableTests):
    """Books of the tables themselves, in compact files."""

    def both(self, go, own, check):
        plain = go(pack_joint(own), ())
        check(plain)
        for n in THREADS:
            with self.subTest(threads=n):
                self.assertEqual(answer(go(pack_compact(own), threads(n))), answer(plain))

    def spoiled(self, own, label):
        c = own.sides[0].contracts[0]
        del c.rows[c.at(label)]
        return own

    def beside(self, own):
        bare = dict(kinds={gate.DONE: 1}, pairs=[])
        gates = [Gate([start(k, caps=[])], **bare) for k in (2, 3)]
        books = [turns_of(2, 3), turns_of(3)]
        own.bonds = [(1, [0], [2])]
        books[0].bonds, books[1].bonds = [(name(0), [0], [name(1)])], [(name(1), [0], [3])]
        rows = (member(1, 3), member(2, 2, clear=False), goal_member())
        return lambda data, more: self.run_gates(
            gates, [pack_compact(b) for b in books], enters=((2, name(0)),), rows=rows,
            extra=("--segment-joint", "own", *more), own=data)

    def test_beside_gates(self):
        own = turns_of(1, 2)
        self.both(self.beside(own), own, self.accepts)

    def test_beside_gates_refused(self):
        own = self.spoiled(turns_of(1, 2), "load 1")
        self.both(self.beside(own), own, lambda r: self.assertIn(f"{UNCOVERED} [{PLACE} table=0 book=0 ", r.stderr))

    def second(self, own):
        """The first table counts to 2 and hands over. The second one has two contracts
        for the last two counts."""
        own.sides[0].contracts += turns_of(3).sides[0].contracts
        own.bonds = [(1, [0], [2]), (2, [1], [3])]
        out = dict(member(2, 2, []), kind=gate.lift.KIND_UNTIL_PC, stop_pc=0)
        rows = [gate.lift.all_states_member(), dict(member(1, 3, [1, 2])), out]
        first = gate.pack_cert_v3(0, [(gate.DONE, 1, 0xFF)], rows, [gate.pot_v3()] * 3, all_states_idx=0,
                                  wait_for_start=True, require_dmc_silent=True, max_nodes=16384)
        args = (*CheckpointTests.args, "--via-delay", "2", "--segment", "t", "--remaining", "3",
                "--also", "u", "--also-joint", "own", "--hand", "0", "1", "1", "1")
        return lambda data, more: run_files(
            self.ROM(), gate.opening(), (*args, *more), t=first,
            u=table(member(2, 2), member(3, 1, clear=False), goal_member()), own=data)

    def test_second_table_with_books(self):
        own = turns_of(2, 3)
        self.both(self.second(own), own, lambda r: self.accepts(r, " tables=2 exits=1\n"))

    def test_second_table_with_books_refused(self):
        own = self.spoiled(turns_of(2, 3), "load 2")
        self.both(self.second(own), own, lambda r: self.assertIn(f"{UNCOVERED} [{PLACE} table=1 book=0 ", r.stderr))


del GateCase        # its subclasses above are the tests


if __name__ == "__main__":
    unittest.main()
