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
from tests.test_lift_places import FULL, NONE, Node, Table, program, run, step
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
    def __init__(self, cell, value, ticks, parts, deals, plan, legs, rolls=()):
        self.cell, self.value, self.ticks, self.parts = cell, value, ticks, list(parts)
        self.deals, self.plan, self.legs, self.rolls = list(deals), plan, list(legs), list(rolls)

    def pack(self):
        def part(table):
            data = table.pack()
            return struct.pack("<I", len(data)) + data

        def roll(r):
            return cells(r[0]) + many(r[1], lambda row: struct.pack("<I", row[1]) + facts(row[0]))

        return (b"TOUR0001" + struct.pack("<HBBI", self.cell, self.value, 0, self.ticks) + many(self.parts, part)
                + many(self.rolls, roll) + many(self.deals, Deal.pack) + self.plan.pack()
                + many(self.legs, Leg.pack))


def exact(value):
    """What a plan calls a byte that is known."""
    return 0xFF00 | value


class Counted(unittest.TestCase):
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

    def answer(self, data):
        with tempfile.TemporaryDirectory() as root:
            for name, content in (("rom", ines(program(self.CODE), mapper=1)), ("route", data)):
                with open(os.path.join(root, name), "wb") as out:
                    out.write(content)
            return subprocess.run([os.path.abspath(LIFTCHECK), "route", "rom", "route"], cwd=root,
                                  capture_output=True, text=True, timeout=60)

    def accept(self, route):
        result = self.answer(route.pack())
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertIn(f"route ram[{route.cell}]={route.value} not-before={route.ticks} legs={len(route.legs)} "
                      f"seats={sum(len(leg.seats) for leg in route.legs)} deals={len(route.deals)} ", result.stdout)

    def refuse(self, route, change=None, message=NOT_HELD):
        """With a change, the route without it is accepted. So the change alone is what is wrong."""
        route = copy.deepcopy(route)
        if change:
            self.accept(route)
            change(route)
        result = self.answer(route.pack())
        self.assertEqual((result.returncode, result.stdout, result.stderr[:len(message)]), (1, "", message))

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


if __name__ == "__main__":
    unittest.main()
