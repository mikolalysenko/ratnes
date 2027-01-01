"""Tests for `liftcheck route`: stretches of code, deals from place to place, and tours over them.

The program is the one of `test_lift_places.Counts`: the NMI goes on, and each one adds one to a
byte. At power-on the flag of the vertical blank is down, so every NMI needs the end of a frame, the
first one too. A seat of the tour is the start of the NMI's handler for one value of the byte. A deal
leads from there to the start of the next. What a deal does not write, it knows nothing of.

https://www.nesdev.org/wiki/NMI
https://www.nesdev.org/wiki/PPU_registers#PPUCTRL
"""
import copy
import os
import struct
import subprocess
import tempfile
import unittest

from tests.harness import ines
from tests.test_lift_places import FULL, LATER, NONE, Node, Table, look, program, run, step
from tests.test_liftcheck import LIFTCHECK

NOT_HELD = "rejected: the route does not hold: "
BYTE = 0x12
STACK = (0x1FB, 0x1FC, 0x1FD)
CHAIN, STRETCH = 0, 1
LEAVE, THROUGH, FAN, JOIN, DONE = range(5)
PLACE, TICKS, MARKS, HINT = 0x800, 0x801, 0x802, 0xFFFF


def numbers(values):
    return struct.pack("<I", len(values)) + b"".join(struct.pack("<I", v) for v in values)


def cells(values):
    return struct.pack("<I", len(values)) + b"".join(struct.pack("<H", v) for v in values)


def facts(known):
    """The known bits of some bytes."""
    return struct.pack("<I", len(known)) + b"".join(struct.pack("<HBB", c, *b) for c, b in known.items())


def many(things, pack):
    return struct.pack("<I", len(things)) + b"".join(pack(t) for t in things)


class Seat:
    """A node without its template: only what `known` says is known of the memory."""

    def __init__(self, node, since=0, marks=()):
        self.node, self.since, self.marks = copy.deepcopy(node), since, list(marks)

    def pack(self):
        n = self.node
        return (bytes([*n.a, *n.x, *n.y, *n.s, *n.p]) + struct.pack("<H", n.pc) + bytes(n.chip)
                + bytes([n.on, n.up, n.due, n.held, n.loud, n.bounded, n.late, n.loan,
                         n.soon | n.owed << 2 | n.sure << 4, n.seen, n.glow, n.dusk, 0, 0])
                + struct.pack("<IIIII", n.ticks, n.lo, n.hi, n.rung, self.since) + facts(n.known)
                + many(self.marks, lambda m: struct.pack("<IIII", *m)))


class Deal:
    def __init__(self, how, opened, entry, exits, ground=None):
        self.how, self.opened, self.entry, self.exits = how, list(opened), entry, list(exits)
        self.ground = ground or {}

    def pack(self):
        return (struct.pack("<IIIII", *self.how) + cells(self.opened) + facts(self.ground) + self.entry.pack()
                + many(self.exits, Seat.pack))


class Plan:
    """Trees of questions. A tree is a hint `(kind, ...)`, or a cell with a tree for each answer."""

    def __init__(self, *trees):
        self.trees = list(trees)

    def pack(self):
        knots, keys, hints = [], [], []

        def place(tree):
            if isinstance(tree, tuple):
                hints.append(tree + (0,) * (5 - len(tree)))
                knots.append((HINT, len(hints) - 1, 0))
                return len(knots) - 1
            (ask, answers), = tree.items()
            leads = sorted((key, place(then)) for key, then in answers.items())
            knots.append((ask, len(keys), len(keys) + len(leads)))
            keys.extend(leads)
            return len(knots) - 1

        roots = [place(tree) for tree in self.trees]
        return (numbers(roots) + many(knots, lambda k: struct.pack("<HHII", k[0], 0, k[1], k[2]))
                + many(keys, lambda k: struct.pack("<II", *k)) + many(hints, lambda h: struct.pack("<IIIII", *h)))


class Leg:
    def __init__(self, seats, inner=None, doors=(), ground=None):
        self.seats, self.inner, self.doors = list(seats), len(seats) if inner is None else inner, list(doors)
        self.ground = ground or {}

    def pack(self):
        return (facts(self.ground) + many(self.seats, Seat.pack) + struct.pack("<I", self.inner)
                + numbers(self.doors))


class Route:
    SPLIT = None  # For a route that starts at its first seat, the condition of its claim: two cycles.

    def __init__(self, cell, value, ticks, parts, deals, plan, legs, rolls=()):
        self.cell, self.value, self.ticks, self.parts = cell, value, ticks, list(parts)
        self.deals, self.plan, self.legs, self.rolls = list(deals), plan, list(legs), list(rolls)

    def pack(self):
        def part(table):
            data = table.pack()
            return struct.pack("<I", len(data)) + data

        def roll(r):
            return cells(r[0]) + many(r[1], lambda row: struct.pack("<I", row[1]) + facts(row[0]))

        split = b"" if self.SPLIT is None else struct.pack("<II", *self.SPLIT)
        return ((b"TOUR0002" if split else b"TOUR0001")
                + struct.pack("<HBBI", self.cell, self.value, 0, self.ticks) + split + many(self.parts, part)
                + many(self.rolls, roll) + many(self.deals, Deal.pack) + self.plan.pack()
                + many(self.legs, Leg.pack))


def exact(value):
    """What a plan calls a byte that is known."""
    return 0xFF00 | value


class RouteCase(unittest.TestCase):
    CODE = b""
    COMMAND = "route"

    def answer(self, data, command=None):
        with tempfile.TemporaryDirectory() as root:
            for name, content in (("rom", ines(program(self.CODE), mapper=1)), ("route", data)):
                with open(os.path.join(root, name), "wb") as out:
                    out.write(content)
            return subprocess.run([os.path.abspath(LIFTCHECK), command or self.COMMAND, "rom", "route"], cwd=root,
                                  capture_output=True, text=True, timeout=60)

    def accept(self, route):
        result = self.answer(route.pack())
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertIn(f"{self.COMMAND} ram[{route.cell}]={route.value} not-before={route.ticks} "
                      f"legs={len(route.legs)} seats={sum(len(leg.seats) for leg in route.legs)} "
                      f"deals={len(route.deals)} ", result.stdout)
        return result.stdout

    def refuse(self, route, change=None, message=NOT_HELD):
        """With a change, the route without it is accepted. So the change alone is what is wrong."""
        route = copy.deepcopy(route)
        if change:
            self.accept(route)
            change(route)
        result = self.answer(route.pack())
        self.assertEqual((result.returncode, result.stdout, result.stderr[:len(message)]), (1, "", message))


class Counted(RouteCase):
    CODE = bytes([0x78, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x06, 0xC0]) + b"\xEA" * 23 + bytes([0xE6, 0x12, 0x40])
    NEAR = {"soon": 2, "due": 2, "held": 2}

    def loop(self, count, **words):
        return Node(0xC006, a=(0x80, 255), p=(0xA4, 255), on=1, lo=0, hi=FULL, base=1,
                    known={BYTE: (count, 255)}, **words)

    def handler(self, count, ticks):
        return Node(0xC020, a=(0x80, 255), p=(0xA4, 255), s=(0xFA, 255), on=1, lo=0, hi=3840, ticks=ticks, base=1,
                    known={BYTE: (count, 255), 0x1FD: (0xC0, 255), 0x1FC: (0x06, 255), 0x1FB: (0xA4, 255)})

    def start(self, **words):
        return Node(0xC000, lo=2395, hi=2396, seen=1, base=1, known={BYTE: (0, 255)}, **words)

    def route(self, value=3, ticks=3, legs=1):
        """The parts: from power-on to the first NMI, and from each to the next. Of each part the last
        row is the way out."""
        def last(count, at):
            return [(self.loop(count, ticks=1, **self.NEAR), [step(at + 1, at)], at),
                    (self.handler(count, 1), [], NONE)]
        first = Table(BYTE, value, ticks, (self.start(), [run(3)], 1),
                      (self.loop(0, seen=1, due=2, held=2), [step(NONE, 2)], 1), *last(0, 2))
        turns = [Table(BYTE, value, ticks, (self.handler(k, 0), [run(2)], 1),
                       (self.loop(k + 1), [step(NONE, 2)], 1), *last(k + 1, 2)) for k in range(value - 1)]
        opened = (BYTE, *STACK)
        deals = [Deal((STRETCH, 0, 0, 3, 4), opened, Seat(self.start()), [Seat(self.handler(0, 1))])]
        deals += [Deal((STRETCH, k + 1, 0, 3, 4), opened, Seat(self.handler(k, 0)), [Seat(self.handler(k + 1, 1))])
                  for k in range(value - 1)]
        seats = [Seat(self.start(ticks=1))] + [Seat(self.handler(k, 1), since=k + 1) for k in range(value)]
        turn = {exact(k): (THROUGH, k + 1) for k in range(value - 1)}
        turn[exact(value - 1)] = (DONE,)
        where = {0xC000: (THROUGH, 0), 0xC020: {BYTE: turn}}
        nothing = (LEAVE, 0)

        def tree(shift):
            return {TICKS: {0: {PLACE: where}, 1: {BYTE: {exact(k): (LEAVE, k + shift) for k in range(value)}}}}
        if legs == 1:
            tours, trees = [Leg(seats)], [tree(1)]
        else:
            tours, trees = [Leg(seats[:2], 1, [0]), Leg(seats[1:])], [tree(1), tree(0)]
        return Route(BYTE, value, ticks, [first, *turns], deals, Plan(*[nothing] * len(deals), *trees), tours)

    def test_each_nmi_needs_a_frame(self):
        for value in (1, 2, 3, 9):
            with self.subTest(value):
                self.accept(self.route(value, value))

    def test_no_more_than_that(self):
        self.refuse(self.route(3, 4))
        self.accept(self.route(3, 2))

    def test_two_legs(self):
        self.accept(self.route(legs=2))

    def test_a_wrong_door(self):
        def later(r):
            r.legs[0].doors = [1]
        self.refuse(self.route(legs=2), later)

        def none(r):
            r.legs[0].doors = []
        self.refuse(self.route(legs=2), none)

        def beyond(r):
            r.legs[0].doors = [3]
        self.refuse(self.route(legs=2), beyond)

    def test_the_last_leg_has_no_doors(self):
        def change(r):
            r.legs[-1].inner -= 1
        self.refuse(self.route(), change)

        def longer(r):
            r.legs[-1].inner += 1
        self.refuse(self.route(), longer)

    def test_a_seat_that_claims_too_much(self):
        for k, change in ((1, {"since": 2}), (2, {"since": 3}), (3, {"since": 4})):
            with self.subTest(k):
                def more(r):
                    r.legs[0].seats[k].since = change["since"]
                self.refuse(self.route(), more)

    def test_a_seat_that_says_too_little(self):
        def change(r):
            r.legs[0].seats[3].since = 2
        self.refuse(self.route(), change)

    def test_a_seat_without_a_tick(self):
        for words in ({"ticks": 0}, {"ticks": 2}, {"late": 1}):
            with self.subTest(words):
                def change(r):
                    for name, value in words.items():
                        setattr(r.legs[0].seats[2].node, name, value)
                self.refuse(self.route(), change)

    def test_a_wrong_start(self):
        for words in ({"pc": 0xC001}, {"lo": 2396}, {"hi": 2395}, {"on": 1}, {"known": {BYTE: (1, 255)}},
                      {"known": {BYTE: (0, 255), 0x7FF: (1, 255)}}):
            with self.subTest(words):
                def change(r):
                    for name, value in words.items():
                        setattr(r.legs[0].seats[0].node, name, value)
                self.refuse(self.route(), change)

    def test_a_cell_that_is_written(self):
        for cell in (BYTE, *STACK):
            with self.subTest(cell):
                def change(r):
                    r.deals[1].opened.remove(cell)
                self.refuse(self.route(), change)

    def test_a_wrong_way_out(self):
        def count(r):
            r.deals[1].exits[0].node.known[BYTE] = (2, 255)
        self.refuse(self.route(), count)

        def time(r):
            r.deals[1].exits[0].node.ticks = 2
        self.refuse(self.route(), time)

        def none(r):
            r.deals[1].exits = []
        self.refuse(self.route(), none)

    def test_a_wrong_way_in(self):
        def change(r):
            del r.deals[1].entry.node.known[0x1FC]
        self.refuse(self.route(), change)

    def test_a_wrong_row(self):
        def change(r):
            node, _, to = r.parts[1].entries[2]
            r.parts[1].entries[2] = (node, [step(NONE, 2)], to)
        self.refuse(self.route(), change)

    def test_rows_that_are_not_there(self):
        for how in ((STRETCH, 9, 0, 3, 4), (STRETCH, 1, 0, 3, 5), (STRETCH, 1, 0, 2, 3), (STRETCH, 1, 1, 3, 4),
                    (STRETCH, 1, 3, 3, 4), (CHAIN, 0, 0, 0, 0)):
            with self.subTest(how):
                def change(r):
                    r.deals[1].how = how
                self.refuse(self.route(), change)

    def test_wrong_guesses(self):
        for hint in ((LEAVE, 0), (LEAVE, 99), (THROUGH, 0), (THROUGH, 2), (THROUGH, 99), (FAN, 0), (JOIN, 0, 0, 1, 0),
                     (DONE,)):
            with self.subTest(hint):
                def change(r):
                    r.plan.trees[-1][TICKS][0][PLACE][0xC020][BYTE][exact(0)] = hint
                self.refuse(self.route(), change)

    def test_what_the_rest_of_the_memory_is_does_not_matter(self):
        """The seats may say more than the deals ask for, of cells that no deal writes."""
        route = self.route()
        for seat in route.legs[0].seats:
            seat.node.known[0x345] = (0, 255)
        self.accept(route)
        route = self.route()
        route.legs[0].ground = {0x345: (0, 255)}
        self.accept(route)

        def change(r):
            r.legs[0].ground = {0x345: (1, 255)}
        self.refuse(route, change)

    def test_a_deal_that_follows_from_two(self):
        """From the first NMI to the third at once, by a chain over two deals. Then a round takes two
        frames, and the seat behind it stands one tick behind what has gone by."""
        route = self.route(3, 3)
        whole = Deal((CHAIN, 0, 0, 0, 0), (BYTE, *STACK), Seat(self.handler(0, 0)), [Seat(self.handler(2, 2))])
        route.deals.append(whole)
        route.plan.trees.insert(3, {BYTE: {exact(0): (THROUGH, 1), exact(1): (THROUGH, 2), exact(2): (LEAVE, 0)}})
        route.plan.trees[-1][TICKS][0][PLACE][0xC020][BYTE][exact(0)] = (THROUGH, 3)
        self.accept(route)

        def sooner(r):
            r.deals[3].exits[0].node.ticks = 3
        self.refuse(route, sooner)

        def shut(r):
            r.deals[3].opened.remove(0x1FC)
        self.refuse(route, shut)

        def itself(r):
            r.plan.trees[3][BYTE][exact(0)] = (THROUGH, 3)
        self.refuse(route, itself)

    def marked(self):
        """The time as a function of the byte. A roll has a row for each value, and the seat one mark
        that says: one of the rows holds, and its time has gone by. So one seat serves for all turns."""
        route = self.route()
        route.rolls = [([BYTE], [({BYTE: (k, 255)}, k + 1) for k in range(3)])]
        mark = (0, 0, 3, 0)
        node = self.handler(0, 1)
        del node.known[BYTE]
        route.legs = [Leg([Seat(self.start(ticks=1)), Seat(node, marks=[mark])])]
        turn = {exact(0): (THROUGH, 1), exact(1): (THROUGH, 2), exact(2): (DONE,), 0: (FAN, 0)}
        route.plan.trees[-1] = {TICKS: {0: {PLACE: {0xC000: (THROUGH, 0), 0xC020: {BYTE: turn}}},
                                        1: {MARKS: {0: (JOIN, *mark), 1: (LEAVE, 1)}}}}
        return route

    def test_marks(self):
        self.accept(self.marked())

        def sooner(r):
            r.rolls[0][1][1] = (r.rolls[0][1][1][0], 1)
        self.refuse(self.marked(), sooner)

        def later(r):
            r.rolls[0][1][1] = (r.rolls[0][1][1][0], 3)
        self.refuse(self.marked(), later)

        def missing(r):
            del r.rolls[0][1][2]
        self.refuse(self.marked(), missing)

    def test_a_mark_that_claims_too_much(self):
        for mark in ((0, 0, 3, 1), (0, 0, 2, 0), (0, 1, 3, 0), (1, 0, 3, 0)):
            with self.subTest(mark):
                def change(r):
                    r.legs[0].seats[1].marks = [mark]
                self.refuse(self.marked(), change)

    def test_a_roll_that_does_not_name_its_cells(self):
        """Else a mark could be carried over a deal that writes one of them."""
        def change(r):
            r.rolls[0][0].clear()
        self.refuse(self.marked(), change)


class FromASeat(Counted):
    """The same from the start of the first handler on: the route without its first seat."""

    COMMAND = "onward"

    def route(self, value=3, ticks=None, legs=1):
        whole = super().route(value, value if ticks is None else ticks + 1)
        whole.ticks -= 1
        whole.SPLIT = (0, 0)
        leg = whole.legs[0]
        leg.seats, leg.inner = leg.seats[1:], leg.inner - 1
        for seat in leg.seats:
            seat.since -= 1
        for key in whole.plan.trees[-1][TICKS][1][BYTE]:
            whole.plan.trees[-1][TICKS][1][BYTE][key] = (LEAVE, key & 0xFF)
        return whole

    def test_each_nmi_needs_a_frame(self):
        for value in (2, 3, 9):
            with self.subTest(value):
                text = self.accept(self.route(value))
                self.assertIn(" clock=from:pc:C020:lo:0:hi:3840:facts:4:", text)
                self.assertIn(" split=0..0 ", text)

    def test_no_more_than_that(self):
        self.refuse(self.route(3, 3))
        self.accept(self.route(3, 1))

    def test_the_first_seat_has_no_marks(self):
        def since(r):
            r.legs[0].seats[0].since = 1
        self.refuse(self.route(), since)

        def mark(r):
            r.rolls = [([BYTE], [({BYTE: (0, 255)}, 0)])]
            r.legs[0].seats[0].marks = [(0, 0, 1, 0)]
        self.refuse(self.route(), mark)

    def test_the_two_kinds_are_kept_apart(self):
        whole = Counted.route(self)
        self.assertEqual(self.answer(whole.pack(), "route").returncode, 0)
        for data, command in ((whole.pack(), "onward"), (self.route().pack(), "route")):
            result = self.answer(data, command)
            self.assertEqual((result.returncode, result.stderr), (1, "rejected: not a route of this kind\n"))

    # These speak of the seat at power-on, of two legs or of marks.
    for name in ("test_two_legs", "test_a_wrong_door", "test_a_wrong_start", "test_marks",
                 "test_a_mark_that_claims_too_much", "test_a_roll_that_does_not_name_its_cells",
                 "test_a_deal_that_follows_from_two", "test_what_the_rest_of_the_memory_is_does_not_matter",
                 "test_a_seat_that_claims_too_much", "test_a_seat_that_says_too_little",
                 "test_a_seat_without_a_tick", "test_wrong_guesses"):
        locals()[name] = None
    del name


class Split(RouteCase):
    """A program waits until the flag of the sprite 0 hit is down, as it is at the top of a picture,
    and then until it comes up, but for that no more than `TURNS` times. If it has not come by then,
    the program stores the value of the claim. A claim with the condition that the flag comes up
    between two cycles of each frame holds if the program looks before the first of them, and if
    the second loop is long enough. The first of them has a margin of a sixteenth.

    https://www.nesdev.org/wiki/PPU_OAM#Sprite_zero_hits"""

    COMMAND = "onward"
    TURNS, FIRST, PASS = 30, 2408, 11
    SOUND = {}
    CODE = bytes([0xA2, TURNS, 0x2C, 0x02, 0x20, 0x70, 0xFB, 0x2C, 0x02, 0x20, 0x70, 0x07, 0xCA, 0xD0, 0xF8, 0xA9, 0x13, 0x85, 0x12,
                  0x4C, 0x13, 0xC0])

    def route(self, split=2600, dark=2570):
        start = Node(0xC000, lo=2400, hi=2410, seen=1, base=1, known={BYTE: (0, 255)}, **self.SOUND)
        rows, n = [(start, [run(1), step(), run(1)], 1)], -(-(split - self.FIRST) // self.PASS)
        for k in range(n + 1):
            node = Node(0xC007, x=(self.TURNS - k, 255), p=(0x24, 0x7D), lo=self.FIRST + self.PASS * k,
                        hi=self.FIRST + 10 + self.PASS * k, seen=1, base=1, known={BYTE: (0, 255)}, **self.SOUND)
            rows.append((node, [look(n + 2), run(3)], k + 2) if k < n else (node, [step()], n + 2))
        found = Node(0xC00A, x=(0, 0), p=(0x64, 0xFD), lo=self.FIRST, hi=4000, seen=1, base=1, known={BYTE: (0, 255)},
                     **self.SOUND)
        rest = Node(0xC013, x=(0, 0), p=(0x64, 0xFD), lo=0, bounded=0, late=1, soon=2, base=1, known={BYTE: (0, 255)},
                    **self.SOUND)
        rows += [(found, [LATER, run(1)], n + 3), (rest, [run(1)], n + 3)]
        part = Table(BYTE, 0x13, 1000000, *rows)
        seat = copy.deepcopy(start)
        seat.ticks = 1
        out = Route(BYTE, 0x13, 1000000, [part], [Deal((STRETCH, 0, 0, n + 4, n + 4), (BYTE,), Seat(start), [])],
                    Plan((LEAVE, 0), (THROUGH, 0)), [Leg([Seat(seat)])])
        out.SPLIT = (dark, split)
        return out

    def test_the_loop_ends(self):
        for split in (2570, 2600, self.FIRST + self.PASS * 29):
            with self.subTest(split):
                self.assertIn(f" split=2570..{split} ", self.accept(self.route(split)))

    def test_without_the_condition(self):
        for split in ((2570, 0), (0, 0), (2570, 2601 + 11), (2570, 20000)):
            with self.subTest(split):
                def change(r):
                    r.SPLIT = split
                self.refuse(self.route(), change)

    def test_a_flag_that_may_be_up_already(self):
        """The first load begins at cycle 2402 to 2412, and 17 * 2412 is 16 * 2563 less 4."""
        self.accept(self.route(dark=2563))
        for dark in (0, 2412, 2562):
            with self.subTest(dark):
                self.refuse(self.route(dark=dark))

    def test_a_condition_that_can_not_be(self):
        """The flag can not be down until a cycle and up from an earlier one on."""
        self.refuse(self.route(split=2600, dark=2601))

    def test_a_loop_that_is_too_short(self):
        self.refuse(self.route(self.FIRST + self.PASS * 30))


class Endless(RouteCase):
    """The same program, but it waits for the flag as long as it takes. The place of the loop leads to
    itself. A load that finds the flag down ends by `split`, and with the branch back that makes
    `split` + 3 cycles at most in front of the next one. So the loop is left by `split` + 7.

    https://www.nesdev.org/wiki/PPU_OAM#Sprite_zero_hits"""

    COMMAND = "onward"
    CODE = bytes([0x2C, 0x02, 0x20, 0x70, 0xFB, 0x2C, 0x02, 0x20, 0x50, 0xFB, 0x4C, 0x0A, 0xC0])
    SPLIT, SOUND = 2600, {}

    def route(self, wait=3, out=7):
        words = dict(seen=1, base=1, known={BYTE: (0, 255)}, **self.SOUND)
        start = Node(0xC000, lo=2400, hi=2410, **words)
        loop = Node(0xC005, p=(0x24, 0x7D), lo=2406, hi=self.SPLIT + wait, **words)
        found = Node(0xC008, p=(0x64, 0xFD), lo=2410, hi=self.SPLIT + out, **words)
        rest = Node(0xC00A, p=(0x64, 0xFD), lo=0, bounded=0, late=1, soon=2, base=1, known={BYTE: (0, 255)},
                    **self.SOUND)
        part = Table(BYTE, 0x13, 1000000, (start, [step(), run(1)], 1), (loop, [look(2), run(1)], 1),
                     (found, [run(1), LATER], 3), (rest, [run(1)], 3))
        seat = copy.deepcopy(start)
        seat.ticks = 1
        route = Route(BYTE, 0x13, 1000000, [part], [Deal((STRETCH, 0, 0, 4, 4), (BYTE,), Seat(start), [])],
                      Plan((LEAVE, 0), (THROUGH, 0)), [Leg([Seat(seat)])])
        route.SPLIT = (2570, self.SPLIT)
        return route

    def test_the_time_behind_the_loop(self):
        self.accept(self.route())
        for wait, out in ((2, 7), (3, 6)):
            with self.subTest((wait, out)):
                self.refuse(self.route(wait, out))

    def test_without_the_condition(self):
        for split in ((0, 0), (2570, 2601)):
            with self.subTest(split):
                def change(r):
                    r.SPLIT = split
                self.refuse(self.route(), change)


class EndlessWithSamples(Endless):
    SOUND = {"loud": 1, "loan": 1}


class SplitWithSamples(Split):
    """The same while the sample channel plays. Then the clock counts in another way.

    https://www.nesdev.org/wiki/APU_DMC"""

    SOUND = {"loud": 1, "loan": 1}


if __name__ == "__main__":
    unittest.main()
