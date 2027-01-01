"""Round 10: receipts for the members of a table with gates, --issue-members and --receipts.

A run that accepts prints such a line for each table with gates. It says that the members
before the exits are right, except those that go on through a gate. A later run with the line
leaves them unread, and its answer has to say so. Looked for are a wrong member that is taken
without the line for exactly its table, a fault anywhere else that is no longer seen once
there is a line, a line from a run that refuses or for a member that nobody looked at, and an
answer that hides what it relied on. Round 8 does the same for the receipts of books.

Each false file stands beside a true twin. The game counts the frames with Start, and its
goal is met in the fifth frame and not before (TrueAnswerTests of round 7). So 5 is true and
6 is false. In two other worlds 6 is true for the same table: in a game that counts to 6, and
for a goal that is never met. The lines from there are real ones. A line that somebody made
up for a wrong table is no attack: it shows that only the line stands between the false table
and the answer 6.

ROUND10_FUZZ=SECONDS makes RandomTests go on for that long, ROUND10_SEED=N has other cases.
"""
import functools
import os
import random
import re
import subprocess
import time
import unittest
from copy import deepcopy

from tests import test_batch as batch
from tests import test_lift_gate as gate
from tests import test_liftcheck as lift
from tests.round7_helpers import launch
from tests.test_lift_compact import pack_compact
from tests.test_lift_gate import END, MEMBER, NO_ROW, PRICE, START, STEP, UNSERVED, Gate, goal_member, member, name, start
from tests.test_lift_joint import TOO_LONG, pack_joint, turns_of
from tests.test_lift_v3 import pack_cert_v3, pot_v3
from tests.test_liftcheck_round8 import NO_RECEIPT, PLACE, digest
from tools.liftcheck.pack import pack as pack_pages

GOAL = ((1, 1, 0xFF),)
NEVER = ((1, 2, 0xFF),)         # the game only ever stores 1 there
ISSUE = ("--issue-members", 1)
LONE = dict(gates=[], books=[], enters=())
GATED = 6                       # the number of rows of mixed()


def table(*rows, goals=GOAL, nodes=16384):
    """Row 0 takes every state at no price. So many nodes are enough to follow a row for a
    whole frame, so each has to hold by itself unless a gate or a book answers for it."""
    rows = [lift.all_states_member(), *rows]
    return pack_cert_v3(0, list(goals), rows, [pot_v3()] * len(rows), all_states_idx=0, wait_for_start=True,
                        require_dmc_silent=True, max_nodes=nodes)


def chain_rows(bound, at=1):
    """The counts from 1 on, a row for each, with the frames that are left if the goal is met
    in frame number bound. The first of them is row number at."""
    last = bound - 2
    return [member(c, bound - 1 - c, [at + c - 1, at + c] if c < last else [0]) for c in range(1, last + 1)]


def chain(bound, **more):
    return table(*chain_rows(bound), **more)


def mixed(rows=None):
    """Member 1 goes on through a gate and doesn't hold by itself. Nothing leads to members 3
    to 5, which do."""
    return table(member(1, 3), goal_member(), *(rows or chain_rows(5, at=3)))


def leave(count, h):
    """An exit."""
    return dict(member(count, h, []), kind=lift.KIND_UNTIL_PC, stop_pc=0)


@functools.lru_cache(None)
def opening(bound, goals=GOAL, less=0):
    """opening() of tests/test_lift_gate.py and false_opening() of round 7, for any goals. As
    the start of a segment both are right, unless one row has less than the others need."""
    dag, targets = lift.build_pad0_bit_dag(start_targets=[2, 3], no_start_targets=[1, 2])
    rows = [lift.power_on_member(h=bound, targets=[1, 2], started=lift.TB_FALSE),
            lift.nmi_entry_member(bound, 0, [], started=lift.TB_FALSE, input_root=0, idle_pc=0x8014),
            lift.nmi_entry_member(bound - 1 - less, 0, [], input_root=0, idle_pc=0x8014),
            lift.nmi_entry_member(bound - 2, 1, [4], idle_pc=0x8014)]
    for r in rows:
        r["ram"][2:2] = gate.CLEAR
    return lift.pack_cert(bound, list(goals), [*rows, lift.all_states_member()], wait_for_start=True, all_states_idx=4,
                          require_dmc_silent=True, max_nodes=16384, input_nodes=dag, extra_targets=targets)


def shown(goals):
    return ",".join(f"{a:04X}&{m:02X}={v:02X}" for a, v, m in goals)


def at(row, place=0):
    """Where the refusal of a wrong member is."""
    return f"[step table={place} row={row} "


class Case(unittest.TestCase):
    ROM, SIX = batch.gated_game(n=5), batch.gated_game(n=6)

    def setUp(self):
        self.gates = [Gate([start(k)]) for k in (1, 2, 3)]
        self.joints = [gate.section(1, 2), gate.section(2, 3), gate.section(3)]
        for k, b in enumerate(self.joints):
            b.bonds = [(name(k), [0], [name(k + 1) if k < 2 else END])]
        self.books = [pack_compact(b) for b in self.joints]
        self.mixed = mixed()

    def spoiled(self, k=1, bonds=None):
        """Book k without a row that it needs."""
        b = deepcopy(self.joints[k])
        c = b.sides[0].contracts[0]
        del c.rows[c.at(f"load {k + 1}")]
        b.bonds = b.bonds if bonds is None else bonds
        return pack_compact(b)

    def go(self, rows, text=None, *, bound=5, goals=GOAL, rom=None, gates=None, books=None, enters=((START, name(0)),),
           then=None, front=(), first=(), extra=(), more=None, **run):
        """The run for this bound with the table rows. text is what the file of receipts has.
        then is another table, a dict with its rows and what else is not like here."""
        files = {"rom": rom or self.ROM, "cert": opening(bound, goals)}
        first, last = list(first), []
        for k, one in enumerate([dict(rows=rows, gates=gates, books=books, enters=enters)] + ([then] if then else [])):
            g, bs = one.get("gates"), one.get("books")
            g, bs = self.gates if g is None else g, self.books if bs is None else bs
            files[f"t{k}"] = one["rows"]
            files[f"g{k}"] = g if isinstance(g, bytes) else gate.pack_gates(g, one.get("enters", ((START, name(0)),)))
            last += ["--gates", k, f"g{k}"]
            for i, b in enumerate(bs):
                files["bc"[k] + str(i)] = b
                last += ["--gate-joint", "bc"[k] + str(i)]
            if k:
                first += ["--also", f"t{k}"]
        args = [str(bound) if a == "5" else shown(goals) if a == "0001&FF=01" else a for a in batch.CheckpointTests.args]
        args = [*front, *args, "--via-delay", 2, "--segment", "t0", *first, "--remaining", bound - 2]
        if text is not None:
            files["r"] = text if isinstance(text, bytes) else text.encode()
            args += ["--receipts", "r"]
        return launch(["rom", "cert", *args, *extra, *last], {**files, **(more or {})}, **run)

    def plain(self, result, bound=5):
        """An answer that relies on nothing."""
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertTrue(result.stdout.startswith(f"segment lower={bound} before={bound} "), result.stdout)
        self.assertNotIn("receipts", result.stdout)
        self.assertEqual(result.stdout.count("\n"), 1)
        return result

    def relies(self, result, plain, lines):
        """The answer of plain, which says that it relied on these lines, in this order."""
        want = f"if-receipts {plain.stdout[:-1]} receipts={len(lines)} receipts_sha256={digest(''.join(lines))}\n"
        self.assertEqual((result.returncode, result.stdout, result.stderr), (0, want, ""))

    def believes(self, result, bound=6, count=1):
        """A made up line is taken. The answer may be false, and says what it relied on."""
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertRegex(result.stdout, rf"^if-receipts segment lower={bound} .* receipts={count} receipts_sha256=[0-9a-f]{{64}}\n$")

    def refuses(self, result, *reasons):
        self.assertEqual((result.returncode, result.stdout), (1, ""), "ACCEPTED, OR GAVE A LINE: " + result.stdout)
        self.assertTrue(result.stderr.startswith("rejected: "), result.stderr)
        for r in reasons:
            self.assertIn(r, result.stderr)
        return result

    def same(self, got, want):
        self.assertEqual((got.returncode, got.stdout, got.stderr), (want.returncode, want.stdout, want.stderr))

    def issued(self, rows, text=None, extra=(), **more):
        """The lines that an accepted run prints before its answer."""
        plain = self.go(rows, text, extra=extra, **more)
        self.assertEqual((plain.returncode, plain.stderr), (0, ""))
        got = self.go(rows, text, extra=(*ISSUE, *extra), **more)
        self.assertEqual((got.returncode, got.stderr), (0, ""))
        *lines, answer = got.stdout.splitlines(keepends=True)
        self.assertEqual(answer, plain.stdout)
        return lines

    def typed(self, rows, to, but="none", rom=None):
        """A line that somebody made up."""
        rom = rom or self.ROM
        return f"members form=1 sha256={digest(rows)} to={to} but={but} prg_sha256={digest(rom[16:16 + 16384 * rom[4]])} right\n"

    def book_lines(self, *books):
        files = {f"b{k}": b for k, b in enumerate(books)}
        got = launch(["books", "rom", shown(GOAL), *files], {"rom": self.ROM, **files})
        self.assertEqual((got.returncode, got.stderr), (0, ""))
        return got.stdout.splitlines(keepends=True)


class TiedTests(Case):
    """What a line stands for. One thing at a time is another one than in the run that gave
    the line, and then the same members are wrong."""

    def test_control(self):
        """Both tables are right in their own world, and the line is what the files say."""
        for rows, more, line in (
            (chain(5), LONE, self.typed(chain(5), 4)), (self.mixed, {}, self.typed(self.mixed, GATED, "1")),
            (chain(6), dict(LONE, bound=6, rom=self.SIX), self.typed(chain(6), 5, rom=self.SIX)),
        ):
            plain = self.plain(self.go(rows, **more), more.get("bound", 5))
            self.assertEqual(self.issued(rows, **more), [line])
            self.relies(self.go(rows, line, **more), plain, [line])
        self.refuses(self.go(chain(6), bound=6, **LONE), at(4))

    def test_another_program(self):
        """The game that counts to 6. Only the digest of the program tells the lines apart."""
        six = chain(6)
        [line] = self.issued(six, bound=6, rom=self.SIX, **LONE)
        for extra in ((), ("--threads", 4)):
            want = self.refuses(self.go(six, bound=6, extra=extra, **LONE), at(4))
            self.same(self.go(six, line, bound=6, extra=extra, **LONE), want)
            self.believes(self.go(six, self.typed(six, 5), bound=6, extra=extra, **LONE))

    def test_other_goals(self):
        """The goals stand in the table. So a line needs no list of them."""
        never = ((1, 1, 0xFF), (gate.P, 1, 0xFF))           # P stays 0
        six = chain(6)
        want = self.refuses(self.go(six, bound=6, **LONE), at(4))
        for goals in (NEVER, never):
            other = chain(6, goals=goals)
            [line] = self.issued(other, bound=6, goals=goals, **LONE)
            self.assertEqual(line, self.typed(other, 5))
            self.same(self.go(six, line, bound=6, **LONE), want)
            # The table for the other goal is no table for this one, whatever a line says.
            self.refuses(self.go(other, line, bound=6, **LONE), "target")
        self.believes(self.go(six, self.typed(six, 5), bound=6, **LONE))

    def test_another_table(self):
        [line] = self.issued(chain(5), **LONE)
        one, two, three = chain_rows(5)
        wrong = {
            "row 1 has a frame more": ([member(1, 4, [1, 2]), two, three], 1),
            "row 2 has a frame more": ([one, member(2, 3, [2, 3]), three], 2),
            "row 3 has a frame more": ([one, two, member(3, 2)], 3),
            "a target is left out": ([member(1, 3, [1, 3]), two, three], 1),
            "another order": ([one, three, two], 1),
            "one is left out": ([one, member(2, 2, [2, 0])], 2),
            "the same count twice": ([one, one, three], 1),
            "one more that is wrong": ([one, two, three, member(3, 2)], 4),
        }
        for what, (rows, k) in wrong.items():
            with self.subTest(what=what):
                n, rows = 1 + len(rows), table(*rows)
                want = self.refuses(self.go(rows, **LONE), at(k))
                for text in (line, line + self.typed(rows, n + 1), self.typed(rows, n, k) + line):
                    self.same(self.go(rows, text, **LONE), want)
                self.believes(self.go(rows, self.typed(rows, n), **LONE), 5)
        right = {
            "another order": [one, member(2, 2, [2, 4]), goal_member(), three],
            "one of them twice": [one, two, three, three],
            "one more": [one, two, three, member(3, 1)],
            "knows less": [member(1, 3, [1, 2], clear=False), member(2, 2, [2, 3], clear=False), member(3, 1, clear=False)],
        }
        for what, rows in right.items():
            with self.subTest(what=what):
                rows = table(*rows)
                self.same(self.go(rows, line, **LONE), self.plain(self.go(rows, **LONE)))

    def test_the_header_of_the_table(self):
        """The members are equal, and the table allows a run of 8 instructions only. What
        stands in the header is also looked at in a run that has a line for the table."""
        [line] = self.issued(chain(5), **LONE)
        short = chain(5, nodes=8)
        want = self.refuses(self.go(short, **LONE), TOO_LONG, at(1))
        self.same(self.go(short, line, **LONE), want)
        self.believes(self.go(short, self.typed(short, 4), **LONE), 5)
        for changed in (chain(5)[:-1], chain(5) + b"\0", b"RLTJ" + chain(5)[4:], chain(5)[:4] + b"\2" + chain(5)[5:], b""):
            with self.subTest(size=len(changed)):
                want = self.refuses(self.go(changed, **LONE))
                self.same(self.go(changed, self.typed(changed, 4) + line, **LONE), want)

    def test_who_goes_through_a_gate(self):
        """Members 1 and 3 are equal here and don't hold by themselves. With both as guests
        the table is right, and the line of that run is a real one."""
        rows = table(member(1, 3), goal_member(), member(1, 3))
        both = dict(enters=((START, name(0)), (3, name(0))))
        [line] = self.issued(rows, **both)
        self.assertEqual(line, self.typed(rows, 4, "1,3"))
        self.relies(self.go(rows, line, **both), self.plain(self.go(rows, **both)), [line])
        for enters, k in ((((START, name(0)),), 3), (((3, name(0)),), 1), ((), 1)):
            but = ",".join(str(m) for m, _ in enters) or "none"
            for extra in ((), ("--threads", 4)):
                with self.subTest(but=but, extra=extra):
                    want = self.refuses(self.go(rows, enters=enters, extra=extra), at(k))
                    self.same(self.go(rows, line, enters=enters, extra=extra), want)
                    self.believes(self.go(rows, line + self.typed(rows, 4, but), enters=enters, extra=extra), 5)

    def test_guests_in_other_words(self):
        """The same guests in another order, twice, or beside one that is no member. The line
        says it as the file of the gates does, and no other line counts."""
        rows = table(member(1, 3), goal_member(), member(1, 3), *chain_rows(5, at=4))
        one, three, none = (START, name(0)), (3, name(0)), (99, name(9))
        lists = [(one, three), (three, one), (one, three, three), (one, one, three), (none, one, three)]
        lines = [self.issued(rows, enters=e)[0] for e in lists]
        self.assertEqual([re.search(" but=(.*?) ", x).group(1) for x in lines], ["1,3", "3,1", "1,3,3", "1,1,3", "99,1,3"])
        for k, enters in enumerate(lists):
            plain = self.plain(self.go(rows, enters=enters))
            self.relies(self.go(rows, "".join(lines), enters=enters), plain, [lines[k]])
            self.same(self.go(rows, "".join(lines[:k] + lines[k + 1:]), enters=enters), plain)

    def test_where_the_guest_goes(self):
        """The line names the guest and not its row. That is looked at in every run."""
        [line] = self.issued(self.mixed)
        for row, reason in ((name(1), f"gate=1 row=0: {MEMBER} [g0]"), (name(0, 1), f"gate=0 row=1: {NO_ROW} [g0]"),
                            (name(7), f"gate=7 row=0: {NO_ROW} [g0]"), (1, "member=1: ")):
            want = self.refuses(self.go(self.mixed, enters=((START, row),)), reason)
            self.same(self.go(self.mixed, line, enters=((START, row),)), want)
        self.gates.append(deepcopy(self.gates[0]))          # a right row that has another number
        books = [*self.books, pack_compact(self.renamed(0, name(3)))]
        enters = ((START, name(3)),)
        self.relies(self.go(self.mixed, line, books=books, enters=enters),
                    self.plain(self.go(self.mixed, books=books, enters=enters)), [line])

    def renamed(self, k, row):
        b = deepcopy(self.joints[k])
        b.bonds = [(row, *b.bonds[0][1:])]
        return b

    def test_exits(self):
        """The first table hands over after one frame. The members before the exit are right in
        the false chain too: it is the other table that is wrong."""
        def parts(bound):
            h = bound - 2
            first = table(member(1, h, [1, 2]), leave(2, h - 1))
            return first, dict(rows=table(*[member(c, h + 1 - c, [c - 1, c] if c < h else [0]) for c in range(2, h + 1)]), **LONE)

        hand = ("--hand", 0, 1, 1, 1)
        (five, rest), (six, more) = parts(5), parts(6)
        lines = self.issued(five, first=hand, then=rest, **LONE)
        self.assertEqual(lines, [self.typed(five, 2), self.typed(rest["rows"], 3)])
        plain = self.plain(self.go(five, first=hand, then=rest, **LONE))
        self.assertIn(" tables=2 exits=1", plain.stdout)
        for some in (lines, lines[:1], lines[1:]):
            self.relies(self.go(five, "".join(some), first=hand, then=rest, **LONE), plain, some)
        false = dict(first=hand, then=more, bound=6, **LONE)
        want = self.refuses(self.go(six, **false), at(3, 1))
        true = self.issued(six, rom=self.SIX, **false)
        here = [self.typed(six, 2), self.typed(more["rows"], 4)]
        for text in (here[0], "".join(true), here[0] + "".join(true + lines)):
            self.same(self.go(six, text, **false), want)
        self.believes(self.go(six, "".join(here), **false), count=2)
        # An exit that asks for more than the next table has, a hand to another row, and none.
        for rows, then, way in ((six, rest, hand), (five, rest, ("--hand", 0, 1, 1, 2)), (five, rest, ()),
                                (five, rest, ("--hand", 0, 2, 1, 1)), (five, rest, ("--hand", 0, 1, 0, 1)),
                                (five, rest, ("--hand", 0, 1, 1, 0))):
            with self.subTest(way=way):
                more = dict(first=way, then=then, **LONE)
                want = self.refuses(self.go(rows, **more))
                text = "".join([*lines, here[0], *(self.typed(rows, n) for n in (1, 3))])
                self.same(self.go(rows, text, **more), want)

    def test_form(self):
        """Only the number after form= ties a line to the tool. A file with any other number
        in it is no file of receipts, even if the right line is there too."""
        six, line = chain(6), self.typed(chain(6), 5)
        self.believes(self.go(six, line, bound=6, **LONE))
        for form in ("0", "2", "10", "01", "1.", "", "1 ", "-1"):
            other = line.replace("form=1", f"form={form}")
            for text in (other, line + other, other + line):
                self.refuses(self.go(six, text, bound=6, **LONE), "receipts r: line ", NO_RECEIPT)

    def test_what_may_change(self):
        """Nothing of this makes a member wrong, so the line counts, and the answer says so."""
        [line] = self.issued(self.mixed)
        cert, pages = pack_pages(opening(5))
        one = Gate([start(1), start(2), start(3)])
        books = []
        for k, b in enumerate(self.joints):
            b = deepcopy(b)
            b.bonds = [(name(0, k), [0], [name(0, k + 1) if k < 2 else END])]
            books.append(pack_compact(b))
        own = deepcopy(self.joints[0])
        own.bonds = []
        rom = self.ROM
        for what, more in {
            "threads": dict(extra=("--threads", 3)),
            "the first look": dict(extra=("--gates-first", 1)),
            "contracts": dict(extra=("--contracts", 1)),
            "carries": dict(extra=("--carry-at", "8061")),
            "jobs": dict(extra=("--jobs", 1)),
            "a packed opening": dict(front=("--blocks", "pages"), more={"cert": cert, "pages": pages}),
            "other gates": dict(gates=[one], books=books),
            "a book twice": dict(books=[*self.books, self.books[1]]),
            "another order": dict(books=self.books[::-1]),
            "files in the old form": dict(books=[pack_joint(b) for b in self.joints]),
            "books of its own": dict(first=("--segment-joint", "own"), more={"own": pack_compact(own)}),
            "pictures": dict(rom=rom[:5] + b"\1" + rom[6:16 + 16384] + bytes(range(256)) * 32),
            "mirroring": dict(rom=rom[:6] + bytes([rom[6] ^ 1]) + rom[7:]),
            "another table": dict(then=dict(rows=chain(5), **LONE)),
            "what is expected": dict(extra=("--expect-prg-len", 16384)),
        }.items():
            with self.subTest(what=what):
                self.relies(self.go(self.mixed, line, **more), self.plain(self.go(self.mixed, **more)), [line])


class KindTests(Case):
    """A line of one kind for another, and lines of several tables."""

    def test_a_line_of_the_other_kind(self):
        """Every field is right but the kind."""
        six, bad = chain(6), self.spoiled()
        prg = digest(self.ROM[16:16 + 16384])
        false = [f"books form=1 sha256={digest(six)} goals=0001&FF=01 prg_sha256={prg} right\n",
                 f"books form=1 sha256={digest(six)} to=5 but=none prg_sha256={prg} right\n",
                 f"members form=1 sha256={digest(six)} goals=0001&FF=01 prg_sha256={prg} right\n"]
        for text in (*false, "".join(false)):
            self.refuses(self.go(six, text, bound=6, **LONE), at(4))
        self.believes(self.go(six, "".join(false) + self.typed(six, 5), bound=6, **LONE))
        books = [self.books[0], bad, self.books[2]]
        false = [self.typed(bad, to, but) for to in (0, 1, 3, GATED) for but in ("none", "1")]
        false += [f"members form=1 sha256={digest(bad)} goals=0001&FF=01 prg_sha256={prg} right\n"]
        for text in (*false, "".join(false)):
            self.refuses(self.go(self.mixed, text, books=books), PLACE, "[b1]")
        true = f"books form=1 sha256={digest(bad)} goals=0001&FF=01 prg_sha256={prg} right\n"
        self.believes(self.go(self.mixed, true, books=books), 5)

    def test_what_is_no_table(self):
        """`books` has no line for a table, and a table is no file of books."""
        got = launch(["books", "rom", shown(GOAL), "t"], {"rom": self.ROM, "t": chain(5)})
        self.refuses(got, "bad magic")
        for data in (self.books[0], gate.pack_gates(self.gates), b"", b"RLFT"):
            want = self.refuses(self.go(data, **LONE))
            self.same(self.go(data, "".join(self.typed(data, n) for n in range(5)), **LONE), want)

    def test_all_lines_at_once(self):
        """Books and members of two tables. The answer names them in the order of their use."""
        b, [m], [c] = self.book_lines(*self.books), self.issued(self.mixed), self.issued(chain(5), **LONE)
        then = dict(rows=self.mixed)
        plain = self.plain(self.go(self.mixed, then=then))
        for text, used in ((m + "".join(b), [*b, m] * 2), (m, [m, m]), ("".join(b), b * 2), (c + b[1] + m + c, [b[1], m] * 2)):
            self.relies(self.go(self.mixed, text, then=then), plain, used)
        for rows, then, used in ((chain(5), then, [c, *b, m]), (self.mixed, dict(rows=chain(5), **LONE), [*b, m, c])):
            more = dict(then=then, **(LONE if rows == chain(5) else {}))
            plain = self.plain(self.go(rows, **more))
            self.relies(self.go(rows, m + c + "".join(b), **more), plain, used)
            self.relies(self.go(rows, c, **more), plain, [c])

    def test_one_table_right_and_one_wrong(self):
        """The line of the right table says nothing for the wrong one, whatever its place."""
        [line] = self.issued(self.mixed)
        bad = mixed([member(1, 3, [3, 4]), member(2, 2, [4, 5]), member(3, 2)])
        for extra in ((), ("--threads", 4)):
            for rows, other, place in ((self.mixed, bad, 1), (bad, self.mixed, 0), (bad, bad, 0)):
                more = dict(then=dict(rows=other), extra=extra)
                want = self.refuses(self.go(rows, **more), at(5, place))
                self.same(self.go(rows, line, **more), want)
            self.believes(self.go(self.mixed, line + self.typed(bad, GATED, "1"), then=dict(rows=bad), extra=extra), 5, 2)

    def test_equal_tables_with_other_gates(self):
        """The same file in both places. In one of them members 1 and 3 are guests, in the other
        only member 1, and there member 3 is wrong. The line of the first is a real one."""
        rows = table(member(1, 3), goal_member(), member(1, 3))
        both, one = ((START, name(0)), (3, name(0))), ((START, name(0)),)
        [line] = self.issued(rows, enters=both)
        for first, second, place in ((both, one, 1), (one, both, 0)):
            more = dict(enters=first, then=dict(rows=rows, enters=second))
            want = self.refuses(self.go(rows, **more), at(3, place))
            self.same(self.go(rows, line, **more), want)
            self.believes(self.go(rows, line + self.typed(rows, 4, "1"), **more), 5, 2)
        more = dict(enters=both, then=dict(rows=rows, enters=both))
        self.relies(self.go(rows, line, **more), self.plain(self.go(rows, **more)), [line, line])
        # Right members with other guests are looked at.
        more = dict(then=dict(rows=self.mixed, enters=((START, name(0)), (3, name(0)))))
        [line] = self.issued(self.mixed)
        self.relies(self.go(self.mixed, line, **more), self.plain(self.go(self.mixed, **more)), [line])


class OtherFaultsTests(Case):
    """All that is not a member is looked at as without a line, and refused with the same words."""

    def faults(self):
        def gates(change):
            g = deepcopy(self.gates)
            change(g)
            return g

        half = [self.books[0], self.spoiled(), self.books[2]]
        own = dict(first=("--segment-joint", "own"), more={"own": self.spoiled(bonds=[])})
        wrong = table(*chain_rows(5)[:2], member(3, 2))
        return {
            "a claim": (dict(gates=gates(lambda g: setattr(g[2], "claim", g[2].claim + 1))), f"gate=2 row=0 exit=0: {PRICE} [b2]"),
            "a claim of the first gate": (dict(gates=gates(lambda g: setattr(g[0], "claim", 13))), f"gate=0 row=0: {PRICE} [g0]"),
            "a step": (dict(gates=gates(lambda g: setattr(g[1], "per", 2))), STEP),
            "a gate that is missing": (dict(gates=gates(lambda g: g.pop())), NO_ROW),
            "a row that nobody serves": (dict(gates=gates(lambda g: g[2].rows.append(start(4)))), f"gate=2 row=1: {UNSERVED} [g0]"),
            "a set of a gate": (dict(gates=gates(lambda g: g[1].kinds.pop(gate.P))), "[b1]"),
            "an entrance": (dict(enters=((START, name(1)),)), f"gate=1 row=0: {MEMBER} [g0]"),
            "a file that is no gates": (dict(gates=b"RLTG"), ""),
            "a book": (dict(books=half), PLACE),
            "a book that is missing": (dict(books=self.books[:2]), f"gate=2 row=0: {UNSERVED} [g0]"),
            "a file that is no book": (dict(books=[*self.books, b"RLTJ"]), ""),
            "a book of the table": (own, PLACE),
            "the bound": (dict(bound=6), "prefix coverage"),
            "the other table": (dict(then=dict(rows=wrong, **LONE)), at(3, 1)),
            "the gates of the other table": (dict(then=dict(rows=self.mixed, books=half)), "[c1]"),
            "a hand": (dict(first=("--hand", 0, 1, 0, 1)), "--hand"),
            "the program's size": (dict(extra=("--expect-prg-len", 32768)), "program size"),
            "the program's digest": (dict(extra=("--expect-prg-sha256", "0" * 64)), "program differs"),
            "another opening": (dict(more={"cert": opening(5, NEVER)}), ""),
            "a wrong opening": (dict(more={"cert": opening(5, less=1)}), "prefix"),
        }

    def each(self, check):
        """Every fault is refused without a line. check gets the same run again."""
        for what, (more, reason) in self.faults().items():
            for way in ((), ("--threads", 4), ("--gates-first", 1)):
                with self.subTest(what=what, way=way):
                    now = {**more, "extra": (*way, *more.get("extra", ()))}
                    check(now, self.refuses(self.go(self.mixed, **now), reason))

    def test_with_the_line(self):
        [line], books = self.issued(self.mixed), self.book_lines(*self.books)

        def check(more, want):
            for text in (line, "".join([*books, line])):
                self.same(self.go(self.mixed, text, **more), want)

        self.each(check)

    def test_no_line_from_a_run_that_refuses(self):
        """Every member of the table is right, and some of these faults are found long after
        they were looked at. Then nothing is printed."""
        self.each(lambda more, want: self.same(self.go(self.mixed, **{**more, "extra": (*ISSUE, *more["extra"])}), want))

    def test_the_guest(self):
        """A false bound through a gate. The line that is made up for the table is true of all
        members that it speaks of, and doesn't help."""
        rows = table(member(1, 4), goal_member(), *chain_rows(5, at=3))
        line = self.typed(rows, GATED, "1")
        for extra in ((), ("--threads", 4), ("--gates-first", 1)):
            want = self.refuses(self.go(rows, bound=6, extra=extra), f"gate=0 row=0: {PRICE} [g0]")
            self.same(self.go(rows, line, bound=6, extra=extra), want)
            for g in self.gates:
                g.claim += 1
            want = self.refuses(self.go(rows, bound=6, extra=extra), f"gate=2 row=0 exit=0: {PRICE} [b2]")
            self.same(self.go(rows, line, bound=6, extra=extra), want)
            for g in self.gates:
                g.claim -= 1

    def test_a_member_that_needs_a_book_of_the_table(self):
        """Member 1 goes on through a book of --segment-joint, and the table allows 8
        instructions only. The line doesn't name that book. A run without the book takes the
        line, and the member is right, since a run with the book has shown it. But the full
        check of the same files refuses. A wrong book there is never taken."""
        bare = dict(kinds={gate.DONE: 1}, pairs=[])
        gates = [Gate([start(k, caps=[])], **bare) for k in (2, 3)]
        own, *joints = [turns_of(1, 2), turns_of(2, 3), turns_of(3)]
        own.bonds = [(1, [0], [2])]
        joints[0].bonds, joints[1].bonds = [(name(0), [0], [name(1)])], [(name(1), [0], [3])]
        rows = table(member(1, 3), member(2, 2, clear=False), goal_member(), nodes=8)
        more = dict(gates=gates, books=[pack_compact(b) for b in joints], enters=((2, name(0)),))
        bad = deepcopy(own)
        c = bad.sides[0].contracts[0]
        del c.rows[c.at("load 1")]

        def beside(b):
            return dict(more, first=("--segment-joint", "own"), more={"own": pack_compact(b)})

        plain = self.plain(self.go(rows, **beside(own)))
        [line] = self.issued(rows, **beside(own))
        self.assertEqual(line, self.typed(rows, 4, "2"))
        self.relies(self.go(rows, line, **beside(own)), plain, [line])
        self.same(self.go(rows, line, **beside(bad)), self.refuses(self.go(rows, **beside(bad)), PLACE, "table=0"))
        self.refuses(self.go(rows, extra=ISSUE, **beside(bad)), PLACE)
        self.refuses(self.go(rows, **more), TOO_LONG, at(1))
        self.relies(self.go(rows, line, **more), plain, [line])


class IssueTests(Case):
    """When a line is printed, and for what."""

    def many(self, wrong=()):
        """Member 1 is a guest, and members 3 to 102 hold by themselves."""
        return table(member(1, 3), goal_member(), *(member(3, 2 if k in wrong else 1) for k in range(3, 103)))

    def test_no_line_with_a_wrong_member(self):
        """The threads take 16 members at a time and stop after a fault."""
        self.assertEqual(self.issued(self.many(), extra=("--threads", 4)), [self.typed(self.many(), 103, "1")])
        for wrong in ({3}, {15}, {16}, {17}, {102}, {95, 102}, {3, 102}):
            for n in (None, 1, 2, 4, 16):
                with self.subTest(wrong=wrong, threads=n):
                    extra = ("--threads", n) if n else ()
                    self.refuses(self.go(self.many(wrong), extra=(*ISSUE, *extra)), at(min(wrong)))

    def test_a_line_that_does_not_fit(self):
        """Lines for nearly the same thing. All members are looked at, and the line of the run
        is the one of a run without them."""
        good, bad = self.many(), self.many({40})

        def near(rows):
            return "".join([self.typed(rows, 102, "1"), self.typed(rows, 104, "1"), self.typed(rows, 103),
                            self.typed(rows, 103, "1,40"), self.typed(rows, 103, "1", self.SIX)])

        for extra in ((), ("--threads", 4)):
            self.assertEqual(self.issued(good, near(good), extra=extra), [self.typed(good, 103, "1")])
            self.refuses(self.go(bad, near(bad) + self.typed(good, 103, "1"), extra=(*ISSUE, *extra)), at(40))

    def test_two_tables(self):
        """With a line for one of them, the run prints that for the other. It doesn't say again
        what it took from the file."""
        one, two = self.mixed, chain(5)
        then = dict(rows=two, **LONE)
        lines = [self.typed(one, GATED, "1"), self.typed(two, 4)]
        self.assertEqual(self.issued(one, then=then), lines)
        self.assertEqual(self.issued(one, lines[0], then=then), lines[1:])
        self.assertEqual(self.issued(one, lines[1], then=then), lines[:1])
        self.assertEqual(self.issued(one, "".join(lines), then=then), [])
        self.assertEqual(self.issued(one, then=dict(rows=one)), lines[:1] * 2)      # twice, and equal
        # The second table is wrong, so nothing is said of the first. The other way too.
        bad = table(*chain_rows(5)[:2], member(3, 2))
        for extra in (ISSUE, (*ISSUE, "--threads", 4)):
            self.refuses(self.go(one, then=dict(rows=bad, **LONE), extra=extra), at(3, 1))
            self.refuses(self.go(one, lines[0], then=dict(rows=bad, **LONE), extra=extra), at(3, 1))
            self.refuses(self.go(bad, then=dict(rows=one), extra=extra, **LONE), at(3))

    def test_a_table_without_gates(self):
        """There is no line for it, and no run takes one: its members are always looked at."""
        one, bad = self.mixed, table(*chain_rows(5)[:2], member(3, 2))
        for rows, k in ((chain(5), None), (bad, 3)):
            files = dict(first=("--also", "u"), more={"u": rows})
            if k is None:
                self.assertEqual(self.issued(one, **files), [self.typed(one, GATED, "1")])
            else:
                text = self.typed(one, GATED, "1") + "".join(self.typed(bad, 4, b) for b in ("none", "1"))
                want = self.refuses(self.go(one, **files), at(3, 1))
                self.same(self.go(one, text, **files), want)
                self.same(self.go(one, text, **{**files, "extra": ISSUE}), want)

    def test_beside_books_that_were_taken(self):
        """A run that takes books by their lines prints the line for its members without a mark.
        They don't depend on those books. Here one of them is wrong, by a made up line, and the
        line for the members is still the true one."""
        true = self.issued(self.mixed)
        self.assertEqual(self.issued(self.mixed, "".join(self.book_lines(*self.books))), true)
        bad = self.spoiled()
        line = self.book_lines(self.books[1])[0].replace(digest(self.books[1]), digest(bad))
        half = dict(books=[self.books[0], bad, self.books[2]])
        self.believes(self.go(self.mixed, line, **half), 5)
        self.assertEqual(self.issued(self.mixed, line, **half), true)
        # A wrong member there is found, and then there is no line.
        worse = mixed([*chain_rows(5, at=3)[:2], member(3, 2)])
        self.refuses(self.go(worse, line, extra=ISSUE, **half), at(5))

    def test_output_that_cannot_be_written(self):
        with open("/dev/full", "w") as full:
            got = self.go(self.mixed, extra=ISSUE, stdout=full)
        self.assertNotEqual(got.returncode, 0)


class LineTests(Case):
    """Files that are nearly right. With the exact line the false table is taken."""

    def setUp(self):
        super().setUp()
        self.six = chain(6)
        self.line = self.typed(self.six, 5)
        self.five = chain(5)
        self.true = self.typed(self.five, 4)
        self.answer = self.plain(self.go(self.five, **LONE))

    def near(self, text):
        """Nothing that is not the exact line counts. The run is refused because of the file,
        or else because of the member."""
        with self.subTest(text=text[:260]):
            got = self.refuses(self.go(self.six, text, bound=6, **LONE))
            self.assertRegex(got.stderr, rf"receipts r: line \d+{NO_RECEIPT}|receipts r is cut off|receipts r is empty| row=4 ")

    def test_the_exact_line(self):
        self.believes(self.go(self.six, self.line, bound=6, **LONE))
        self.refuses(self.go(self.six, bound=6, **LONE), at(4))

    def test_one_letter(self):
        line = self.line[:-1]
        for i, c in enumerate(line):
            other = {"0": "O", "1": "l"}.get(c, c.swapcase() if c.swapcase() != c else "7" if c != "7" else "8")
            for text in (line[:i] + other + line[i + 1:], line[:i] + line[i + 1:], line[:i] + " " + line[i:],
                         line[:i] + "\n" + line[i:]):
                if text != line:
                    self.near(text + "\n")

    def test_numbers_in_other_words(self):
        rows = mixed([*chain_rows(5, at=3)[:2], member(3, 2)])
        line = self.typed(rows, GATED, "1")
        self.believes(self.go(rows, line), 5)
        for old, new in (("to=6", "to=06"), ("to=6", "to=+6"), ("to=6", "to=0x6"), ("to=6", "to=5"), ("to=6", "to=7"),
                         ("to=6", "to=4294967302"), ("to=6", "to="), ("but=1 ", "but=01 "), ("but=1 ", "but=1, "),
                         ("but=1 ", "but=,1 "), ("but=1 ", "but=1,1 "), ("but=1 ", "but=4294967297 "), ("but=1 ", "but= "),
                         ("but=1 ", "but=none "), ("but=1 ", "but=1,5 "), ("but=1 ", "but=5 "), ("but=1 ", "but=1  "),
                         ("to=6 but=1 ", "but=1 to=6 "), ("to=6 but=1 ", "to=6 "), ("members ", "member "), ("members ", "MEMBERS ")):
            with self.subTest(new=new):
                self.assertEqual(line.count(old), 1)
                got = self.refuses(self.go(rows, line.replace(old, new)))
                self.assertRegex(got.stderr, rf"receipts r: line 1{NO_RECEIPT}| row=5 ")

    def test_lines_that_only_begin_so(self):
        line = self.line[:-1]
        for text in (line + line, line + " " + line, line + " right", f"{line} x right", line.upper(), line.replace(" ", "\t"),
                     "\ufeff" + line, "# " + line, line + "\v", "members form=1 sha256= right", "members form=1 sha256=right",
                     line.replace("right", "wrong"), "members form=1 sha256=" + "0" * 1_000_000 + " right", " " + line, line + " "):
            self.near(text + "\n")

    def test_files(self):
        """Blank lines, a last line without its end, a newer kind, and no text at all. All of
        them are refused, also for the right table, which needs no line."""
        for text in ("", "\n", self.line + "\n", "\n" + self.line, self.line[:-1], self.line + self.line[:-1], self.line + "members",
                     self.line + "gates form=1 sha256=" + "0" * 64 + " right\n", self.line + "members form=2 sha256=0 right\n",
                     self.line + "rejected: no\n", self.line + self.answer.stdout, self.line.encode("utf-16"),
                     self.line.encode() + b"\xff\n", self.line.encode() + b"\0", self.six):
            with self.subTest(text=text[-60:]):
                self.refuses(self.go(self.six, text, bound=6, **LONE), "receipts r")
                self.refuses(self.go(self.five, text, **LONE), "receipts r")

    def test_ends_of_lines(self):
        """CR LF is an end of a line too, as in round 8. The digest is that of the lines with LF."""
        self.relies(self.go(self.five, self.true.replace("\n", "\r\n"), **LONE), self.answer, [self.true])
        self.near(self.true.replace("\n", "\r\n"))
        self.near(self.line.replace("\n", "\r"))
        self.near(self.line.replace("\n", "\r\r\n"))

    def test_twice_and_against_each_other(self):
        """A line can only say that something is right, so no two of them disagree. What fits
        is used once for each table."""
        others = [self.typed(self.five, n, b) for n in (0, 3, 5) for b in ("none", "1", "2,3")]
        wrong = self.true.replace(" right", " wrong")
        for text in (self.true * 3, "".join([*others, self.true, *others]), "".join([self.line, self.true])):
            self.relies(self.go(self.five, text, **LONE), self.answer, [self.true])
        self.same(self.go(self.five, "".join(others), **LONE), self.answer)
        self.refuses(self.go(self.five, self.true + wrong, **LONE), "receipts r: line 2" + NO_RECEIPT)

    def test_a_long_file(self):
        others = [self.true.replace(digest(self.five), digest(b"%d" % k)) for k in range(50_000)]
        self.relies(self.go(self.five, "".join([*others, self.true]), **LONE), self.answer, [self.true])
        self.near("".join(others))


class RandomTests(Case):
    """Files with a few changed bytes. What a run says with a line is compared with the full
    check of the same files. Only a fault of a member that the line speaks of may be missed,
    and only with a line that was made up for that table."""
    SECONDS = float(os.environ.get("ROUND10_FUZZ") or 2)
    MEMBER_FAULT = re.compile(r" \[(?:step|split|link to a book) table=0 row=(\d+) ")

    def changed(self, rng, data):
        data = bytearray(data)
        for _ in range(rng.choice((1, 1, 2))):
            i = rng.randrange(len(data))
            data[i] = rng.choice((data[i] ^ 1 << rng.randrange(8), data[i] + 1 & 255, data[i] - 1 & 255, 0))
        return bytes(data)

    def rounds(self, salt):
        rng, end = random.Random(f"{os.environ.get('ROUND10_SEED') or 10} {salt}"), time.monotonic() + self.SECONDS
        self.count = {}
        while time.monotonic() < end:
            try:
                key = self.one(rng, rng.choice(((), (), ("--threads", 3))))
            except subprocess.TimeoutExpired:       # a split into very many states, as in round 7
                key = "slow"
            self.count[key] = self.count.get(key, 0) + 1
        if self.SECONDS > 2:
            print(salt, self.count, flush=True)

    def test_changed_tables(self):
        [true] = self.issued(self.mixed)

        def one(rng, extra):
            data = self.changed(rng, self.mixed)
            if data == self.mixed:
                return "equal"
            where = [(i, a, b) for i, (a, b) in enumerate(zip(self.mixed, data)) if a != b]
            full = self.go(data, extra=(*ISSUE, *extra))
            late = self.go(data, true, extra=extra)
            line = self.typed(data, GATED, "1")
            typed = self.go(data, line, extra=extra)
            self.assertIn(full.returncode, (0, 1), where)
            if full.returncode == 0:
                first, answer = full.stdout.splitlines(keepends=True)
                self.assertEqual(first, line, where)
                self.assertEqual((late.returncode, late.stdout, late.stderr), (0, answer, ""), where)
                self.relies(typed, late, [line])
                return "right"
            self.assertEqual(full.stdout, "", where)
            self.same(late, full)
            fault = self.MEMBER_FAULT.search(full.stderr)
            if fault and int(fault.group(1)) != START:
                self.assertTrue(typed.returncode == 1 or typed.stdout.startswith("if-receipts "), where)
                return "a member" if typed.returncode else "a member that the line covers"
            self.assertEqual((typed.returncode, typed.stdout, typed.stderr), (1, "", full.stderr), where)
            return "something else"

        self.one = one
        self.rounds("tables")

    def test_changed_gates(self):
        """The line is a real one, and the gates, the guests or a book are changed."""
        [true] = self.issued(self.mixed)
        gates = gate.pack_gates(self.gates)

        def one(rng, extra):
            k, more = rng.randrange(4), dict(extra=extra)
            if k == 3:
                more["gates"] = self.changed(rng, gates)
            else:
                more["books"] = [*self.books[:k], self.changed(rng, self.books[k]), *self.books[k + 1:]]
            want, got = self.go(self.mixed, **more), self.go(self.mixed, true, **more)
            self.assertIn(want.returncode, (0, 1))
            if got.stdout.startswith("if-receipts "):
                self.relies(got, self.plain(want), [true])
                return "right, with the line"
            self.same(got, want)
            return "refused" if want.returncode else "right, with other guests"

        self.one = one
        self.rounds("gates")


del Case        # its subclasses above are the tests


if __name__ == "__main__":
    unittest.main()
