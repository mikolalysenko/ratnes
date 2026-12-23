"""Tests for `liftcheck ROM CERT --joint FILE`: several books that share a table,
and for the files of books of a chain, `--segment-joint` and `--then-joint`.

The table gives each byte of RAM a set and relates some pairs of bytes. Every
such fact is owned by a book, which shows that no step breaks it, and the other
books may use it. The first book has the price and the exits.
docs/semantics-lift.md has the layout of the file.

The program below is made up for these tests. Its interrupt handler stores
through two indices, SLOT and PICK, and counts frames down in LEFT. The first
book knows LEFT and PICK exactly but never SLOT; the second knows only that SLOT
is small. So each of them needs the set of the index that the other one owns:
without it a store could hit any byte.
"""
import os
import struct
import subprocess
import tempfile
import unittest
from dataclasses import dataclass, field, replace

from tests import test_lift_book
from tests.test_lift_book import (
    CELL_A,
    CELL_X,
    CELL_Y,
    IRQ_OFF,
    NOT_ZERO,
    UNCOVERED,
    UNKNOWN,
    ZERO,
    Row,
    exact,
    pack_flags,
    pack_ones,
    pack_row,
    pack_twos,
)
from tests.test_lift_v3 import pack_cert_v3, pot_v3, power_on_member
from tests.test_liftcheck import (
    KIND_ZERO,
    LIFTCHECK,
    TB_ANY,
    TB_FALSE,
    TB_TRUE,
    all_states_member,
    make_rom,
    member_rec,
)

LEFT = 0x10             # the frames that are left, which is also the price byte
SLOT = 0x11             # 0 to 3, and 4 for a moment
PICK = 0x12             # 0 or 1
DONE = 0x20             # the goal: this byte is 1
SLOTS = 0x40            # five bytes that nobody reads
PICKS = 0x230           # and two more
GOALS = [(DONE, 1, 0xFF)]
STACK = [0x1FB, 0x1FC, 0x1FD]

ANY_BYTE, UP_TO_3, UP_TO_4, BIT, NOTHING = range(5)
TURNS = 0               # the relation of LEFT and PICK
FRAMES = 3

OWN, PLACE, WRITES = "fact that the book owns", "successor without a row", "contract write set"
CALL, STRAY = "contract call or return stack", "row outside the table"
FIRST = "contract entry against its first row"


def program(twist=3, step=1):
    main = bytes([
        0xA9, FRAMES,           # 8000 LDA #FRAMES
        0x85, LEFT,             # 8002 STA LEFT
        0xA9, 0x80,             # 8004 LDA #$80
        0x2C, 0x02, 0x20,       # 8006 BIT $2002
        0x8D, 0x00, 0x20,       # 8009 STA $2000
        0x4C, 0x0C, 0x80,       # 800C JMP $800C
    ])
    handler = bytes([
        0xE6, SLOT,             # 8040 INC SLOT
        0xA5, SLOT,             # 8042 LDA SLOT
        0x29, twist,            # 8044 AND #3
        0x85, SLOT,             # 8046 STA SLOT
        0xA6, SLOT,             # 8048 LDX SLOT
        0x95, SLOTS,            # 804A STA SLOTS,X
        0xA4, PICK,             # 804C LDY PICK
        0x99, 0x30, 0x02,       # 804E STA PICKS,Y
        0xA5, PICK,             # 8051 LDA PICK
        0x49, step,             # 8053 EOR #1
        0x85, PICK,             # 8055 STA PICK
        0xC6, LEFT,             # 8057 DEC LEFT
        0xD0, 0x04,             # 8059 BNE $805F
        0xA9, 0x01,             # 805B LDA #1
        0x85, DONE,             # 805D STA DONE
        0x40,                   # 805F RTI
    ])
    return make_rom(main, handler)


@dataclass
class Contract(test_lift_book.Contract):
    # Bytes that it leaves as they are or puts a value of a set in.
    puts: list = field(default_factory=list)


@dataclass
class Side:
    contracts: list
    cells: set
    ties: set = field(default_factory=set)


@dataclass
class Joint:
    sides: list
    sets: list = field(default_factory=lambda: [set(range(256)), {0, 1, 2, 3}, {0, 1, 2, 3, 4}, {0, 1}, {0}])
    relations: list = field(default_factory=lambda: [turns()])
    kinds: dict = field(default_factory=lambda: {SLOT: UP_TO_4, PICK: BIT, DONE: NOTHING})
    pairs: list = field(default_factory=lambda: [(LEFT, PICK, TURNS)])
    per: int = 1
    cell: int = LEFT
    # The bytes of the price in a file of format 2: address, and what each value counts for.
    terms: list = None
    # In a file of format 3 also tables of 256 numbers, and sums: lists of address and table.
    weights: list = None
    sums: list = field(default_factory=list)
    # member, the contract of each book, destinations
    bonds: list = field(default_factory=lambda: [(0, [0, 0], [1])])


def pick(left):
    return (FRAMES - left) % 2


def turns():
    """The values that LEFT and PICK have together, at any time."""
    seen = {(0, 0)}
    for left in range(FRAMES, 0, -1):
        seen |= {(left, pick(left)), (left, 1 - pick(left)), (left - 1, 1 - pick(left))}
    return seen


def main_side():
    """The first book: the price, LEFT, PICK and the goal byte."""
    def row(name, pc, left, seen, pick, ram=(), **more):
        g = FRAMES + 5 + seen - left
        return Row(name, pc, g, {LEFT: exact(left), PICK: exact(pick), DONE: exact(0), **dict(ram)}, **more)

    on = {"enabled": TB_TRUE}
    pushed = {0x1FB: IRQ_OFF, 0x1FC: exact(0x0C), 0x1FD: exact(0x80)}
    rows = [
        row("entry", 0x8000, 0, 0, 0),
        row("frames", 0x8002, 0, 0, 0, a=exact(FRAMES)),
        row("set", 0x8004, FRAMES, 0, 0),
        row("clear", 0x8006, FRAMES, 0, 0, a=exact(0x80)),
        row("early", 0x8009, FRAMES, 0, 0, a=exact(0x80), vblank=TB_FALSE),
        row("late", 0x8009, FRAMES, 1, 0, a=exact(0x80), vblank=TB_TRUE),
    ]
    for left in range(FRAMES, 0, -1):
        seen, was = FRAMES - left, pick(left)
        clock = iter(range(20000, 0, -500))

        def inner(name, pc, now=was, less=0, **more):
            return row(f"{name} {left}", pc, left - less, seen + 1, now, pushed, s=0xFA,
                       wait=next(clock), **on, **more)

        rows += [
            row(f"wait {left}", 0x800C, left, seen, was, inhibit=TB_ANY, **on),
            row(f"due {left}", 0x800C, left, seen + 1, was, inhibit=TB_ANY, pending=TB_TRUE, **on),
            inner("bump", 0x8040),
            inner("fetch", 0x8042),
            inner("mask", 0x8044),
            inner("keep", 0x8046),
            inner("index", 0x8048),
            inner("fill", 0x804A, ones=[(CELL_X, UP_TO_4)], cuts=[CELL_X]),
            inner("other", 0x804C),
            inner("note", 0x804E, y=exact(was)),
            inner("load", 0x8051),
            inner("flip", 0x8053, a=exact(was)),
            inner("store", 0x8055, a=exact(1 - was)),
            inner("count", 0x8057, 1 - was),
            inner("test", 0x8059, 1 - was, 1, p=NOT_ZERO if left > 1 else ZERO),
        ]
        if left > 1:
            rows.append(inner("return", 0x805F, 1 - was, 1))
    end = pick(0)
    late = {"s": 0xFA, **on}
    rows.append(row("last", 0x805B, 0, FRAMES, end, pushed, wait=8000, call=2, **late))

    def leave():
        # DONE is outside its set here, and the first fact of the row names it.
        return row("exit", 0x805F, 0, FRAMES, end, {DONE: exact(1)}, ones=[(DONE, ANY_BYTE)], **late)

    def last():
        return row("entry", 0x805B, 0, FRAMES, end, wait=8000, **late)

    writes = [LEFT, SLOT, PICK, DONE, *STACK, *range(SLOTS, SLOTS + 5), PICKS, PICKS + 1]
    finish = Contract(last(), [DONE], [leave()], [
        last(), row("done", 0x805D, 0, FRAMES, end, a=exact(1), wait=7000, **late)])
    return Side([Contract(row("entry", 0x8000, 0, 0, 0), writes, [leave()], rows), finish],
                {PICK, DONE}, {0})


def slot_side():
    """The second book: SLOT, in one row for each place and any number of frames."""
    def row(name, pc, slot=UP_TO_3, ones=(), ram=(), **more):
        return Row(name, pc, 0, {DONE: exact(0), **dict(ram)}, ones=[(SLOT, slot), *ones], **more)

    on = {"enabled": TB_TRUE}
    pushed = {0x1FB: IRQ_OFF, 0x1FC: exact(0x0C), 0x1FD: exact(0x80)}
    clock = iter(range(20000, 0, -500))

    def inner(name, pc, slot=UP_TO_3, ones=(), **more):
        return row(name, pc, slot, ones, pushed, s=0xFA, wait=next(clock), **on, **more)

    rows = [
        row("entry", 0x8000),
        row("frames", 0x8002),
        row("set", 0x8004),
        row("clear", 0x8006, a=exact(0x80)),
        row("early", 0x8009, a=exact(0x80), vblank=TB_FALSE),
        row("late", 0x8009, a=exact(0x80), vblank=TB_TRUE),
        row("wait", 0x800C, inhibit=TB_ANY, **on),
        row("due", 0x800C, inhibit=TB_ANY, pending=TB_TRUE, **on),
        inner("bump", 0x8040, cuts=[SLOT]),
        inner("fetch", 0x8042, UP_TO_4),
        inner("mask", 0x8044, UP_TO_4),
        inner("keep", 0x8046, UP_TO_4, [(CELL_A, UP_TO_3)]),
        inner("index", 0x8048),
        inner("fill", 0x804A, ones=[(CELL_X, UP_TO_3)], cuts=[CELL_X]),
        inner("other", 0x804C),
        inner("note", 0x804E, ones=[(CELL_Y, BIT)], cuts=[CELL_Y]),
        inner("load", 0x8051),
        inner("flip", 0x8053),
        inner("store", 0x8055),
        inner("count", 0x8057),
        inner("test", 0x8059),
        inner("one", 0x805B),
        inner("done", 0x805D, a=exact(1)),
        inner("return", 0x805F),
    ]
    writes = [LEFT, SLOT, PICK, DONE, *STACK, *range(SLOTS, SLOTS + 4), PICKS, PICKS + 1]
    return Side([Contract(row("entry", 0x8000), writes, [], rows)], {SLOT})


def make_joint():
    return Joint([main_side(), slot_side()])


def pack_contracts(contracts, summed=False):
    out, before = struct.pack("<I", len(contracts)), {}
    for k in contracts:
        out += pack_row(k.entry, before, summed)
        before = k.entry.ram
        out += struct.pack("<H", len(k.writes)) + b"".join(struct.pack("<H", c) for c in k.writes)
        out += pack_ones(k.puts)
        out += struct.pack("<H", len(k.exits)) + b"".join(pack_row(r, before, summed) for r in k.exits)
    return out


def pack_listings(contracts, summed=False):
    out = b""
    for k in contracts:
        out += struct.pack("<I", len(k.rows))
        before = k.entry.ram
        for r in k.rows:
            out += pack_row(r, before, summed) + struct.pack("<IB", r.call, len(r.cuts))
            out += b"".join(struct.pack("<H", c) for c in r.cuts)
            before = r.ram
    return out


def pack_parts(j):
    """The bytes of the file, part by part."""
    summed = j.weights is not None
    if j.terms is None:
        parts = {"header": struct.pack("<4sIHI", b"RLTJ", 1, j.cell, j.per)}
    else:
        terms = b"".join(struct.pack("<H256I", a, *f) for a, f in j.terms)
        parts = {"header": struct.pack("<4sIH", b"RLTJ", 3 if summed else 2, len(j.terms)) + terms + struct.pack("<I", j.per)}
    parts["sets"] = struct.pack("<I", len(j.sets)) + b"".join(pack_flags(s, 256) for s in j.sets)
    parts["relations"] = struct.pack("<I", len(j.relations)) + b"".join(
        pack_flags([v * 256 + w for v, w in r], 65536) for r in j.relations)
    parts["kinds"] = struct.pack("<2048I", *(j.kinds.get(c, ANY_BYTE) for c in range(2048)))
    parts["pairs"] = pack_twos(j.pairs)
    if summed:
        parts["weights"] = struct.pack("<I", len(j.weights)) + b"".join(struct.pack("<256I", *f) for f in j.weights)
        parts["sums"] = struct.pack("<I", len(j.sums)) + b"".join(
            struct.pack("<H", len(ys)) + b"".join(struct.pack("<HI", *y) for y in ys) for ys in j.sums)
    ties = (len(j.pairs) + 7) // 8 * 8
    parts["books"] = struct.pack("<H", len(j.sides)) + b"".join(
        pack_flags(h.cells, 2048) + pack_flags(h.ties, ties) + pack_contracts(h.contracts, summed) for h in j.sides)
    parts["bonds"] = struct.pack("<I", len(j.bonds)) + b"".join(
        struct.pack(f"<I{len(roots)}IH{len(to)}I", m, *roots, len(to), *to) for m, roots, to in j.bonds)
    parts["rows"] = b"".join(pack_listings(h.contracts, summed) for h in j.sides)
    return parts


def pack_joint(j):
    return b"".join(pack_parts(j).values())


def make_cert(bound=FRAMES, zeros=(LEFT, SLOT, PICK, DONE)):
    """Power-on, then what the exit goes to: any state at all, once the clock runs."""
    members = [
        power_on_member(bound, zeros, [1]),
        member_rec(h=0, kind=KIND_ZERO, started=TB_TRUE, aux0=0, aux1=0),
        all_states_member(),
    ]
    return pack_cert_v3(bound, GOALS, members, [pot_v3() for _ in members])


def run_files(rom, cert, args, **files):
    with tempfile.TemporaryDirectory() as td:
        for name, data in {"rom": rom, "cert": cert, **files}.items():
            with open(os.path.join(td, name), "wb") as f:
                f.write(data)
        return subprocess.run([os.path.abspath(LIFTCHECK), "rom", "cert", *args], cwd=td,
                              capture_output=True, text=True, timeout=60)


class JointCase(unittest.TestCase):
    pack = staticmethod(pack_joint)     # tests/test_lift_compact.py has another one

    def setUp(self):
        self.rom = program()
        self.cert = make_cert()
        self.joint = make_joint()
        self.main, self.helper = self.joint.sides

    def run_it(self, cert=None, args=()):
        return run_files(self.rom, cert or self.cert, ("--joint", "joint", *args), joint=self.pack(self.joint))

    def accepts(self, result):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertTrue(result.stdout.startswith(f"accepted {FRAMES} clock=from-power-on "), result.stdout)
        self.assertIn(" goals=0020&FF=01 ", result.stdout)

    def rejects(self, result, message):
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1, "", f"rejected: {message}\n"))

    def refuses_row(self, book, contract, name, what, state=0):
        """The file is refused at that row of that contract of that book."""
        k = self.joint.sides[book].contracts[contract]
        self.rejects(self.run_it(), f"{UNCOVERED} [{what} table={book} row={contract} "
                     f"pc=${k.row(name).pc:04X} node={k.at(name)} target={state}]")

    def refuses_table(self, node, target=0):
        """A fact of the table has no owner: the byte node, or pair number target."""
        self.rejects(self.run_it(), f"{UNCOVERED} [fact without an owner table=0 row=0 pc=? "
                     f"node={node} target={target}]")

    def refuses_member(self, what, target=0, cert=None):
        """The books are right, and member 0 may not go on through them."""
        self.rejects(self.run_it(cert), f"{UNCOVERED} [{what} table=0 row=0 pc=$8000 node=0 target={target}]")


class TogetherTests(JointCase):
    def test_accepted(self):
        self.accepts(self.run_it())
        self.refuses_member("link to a book", cert=make_cert(FRAMES + 1))

    def test_neither_alone(self):
        # The first book can't show the set of SLOT, and without the set the
        # index of a store may be anything.
        self.joint.sides, self.joint.bonds = [self.main], [(0, [0], [1])]
        self.refuses_table(SLOT)
        self.main.cells.add(SLOT)
        self.refuses_row(0, 0, f"bump {FRAMES}", OWN)
        self.main.cells.remove(SLOT)
        del self.joint.kinds[SLOT]
        self.refuses_row(0, 0, f"index {FRAMES}", PLACE)
        # The second one can't show the set of PICK, and it has no exit.
        self.joint = make_joint()
        self.helper = self.joint.sides[1]
        self.joint.sides, self.joint.bonds, self.joint.pairs = [self.helper], [(0, [0], [1])], []
        self.refuses_table(PICK)
        self.helper.cells |= {PICK, DONE}
        self.refuses_row(0, 0, "frames", PLACE)     # it doesn't know the price

    def test_order_of_the_books(self):
        # Only the first book has a price.
        self.joint.sides.reverse()
        self.refuses_row(0, 0, "frames", PLACE)

    def test_three_books(self):
        # One more that owns nothing changes nothing, and it has to be right.
        third = slot_side()
        third.cells = set()
        self.joint.sides.append(third)
        self.joint.bonds = [(0, [0, 0, 0], [1])]
        self.accepts(self.run_it())
        del third.contracts[0].rows[third.contracts[0].at("load")]
        self.refuses_row(2, 0, "note", PLACE)


class OwnerTests(JointCase):
    def test_fact_without_an_owner(self):
        for cell, side in ((SLOT, self.helper), (PICK, self.main), (DONE, self.main)):
            with self.subTest(cell=hex(cell)):
                side.cells.remove(cell)
                self.refuses_table(cell)
                side.cells.add(cell)
        self.main.ties.clear()
        self.refuses_table(2048)

    def test_every_pair_needs_an_owner(self):
        # The relation of all pairs of bytes is a relation like any other.
        self.joint.relations.append({(v, w) for v in range(256) for w in range(256)})
        self.joint.pairs.append((SLOT, LEFT, 1))
        self.refuses_table(2048, 1)
        self.helper.ties = {1}
        self.accepts(self.run_it())

    def test_two_owners(self):
        # Both have to show it then.
        self.helper.cells.add(PICK)
        self.refuses_row(1, 0, "store", OWN)

    def test_owned_store_outside_the_set(self):
        self.joint.sets[BIT] = {0}
        self.refuses_row(0, 0, f"store {FRAMES}", OWN)
        self.joint = make_joint()
        self.joint.sets[UP_TO_4] = {0, 1, 2, 3}
        self.refuses_row(1, 0, "bump", OWN, 3)

    def test_owned_store_breaks_a_pair(self):
        self.joint.relations[TURNS].remove((FRAMES, 1))
        self.refuses_row(0, 0, f"store {FRAMES}", OWN)

    def test_unowned_store_outside_the_set(self):
        # The second book has no row for DONE = 1: it leaves that to the first.
        self.accepts(self.run_it())
        self.main.cells.remove(DONE)
        self.helper.cells.add(DONE)
        self.refuses_row(1, 0, "done", OWN)
        # Without a set for DONE it has nothing to leave it to.
        self.helper.cells.remove(DONE)
        del self.joint.kinds[DONE]
        self.main.contracts[0].exits[0].ones = []
        self.refuses_row(1, 0, "done", PLACE)

    def test_unowned_store_breaks_a_pair(self):
        # The second book follows LEFT for every value that goes with PICK. It
        # says that LEFT stays small, for the pair of the first book rules out
        # that it goes from 0 to 255.
        k = self.helper.contracts[0]
        k.row("count").cuts = [LEFT, PICK]
        k.row("test").ones.append((LEFT, UP_TO_3))
        self.accepts(self.run_it())
        self.joint.relations[TURNS] = {(v, w) for v in range(256) for w in range(256)}
        self.refuses_row(1, 0, "count", PLACE)


class CircleTests(JointCase):
    """Two books that rely on each other can't both be wrong."""

    def test_wrong_at_different_steps(self):
        # SLOT grows to 7, and the second book says so nowhere.
        self.rom = program(twist=7)
        self.refuses_row(1, 0, "mask", PLACE)
        self.helper.contracts[0].row("keep").ones = [(SLOT, UP_TO_4)]
        self.refuses_row(1, 0, "keep", OWN)
        # PICK becomes 3, which the first book passes over in silence.
        self.rom = program(step=3)
        self.refuses_row(0, 0, f"flip {FRAMES}", PLACE)
        for r in self.main.contracts[0].rows:
            if r.name.startswith("store"):
                r.a = UNKNOWN
        self.refuses_row(0, 0, f"store {FRAMES}", OWN)

    def test_wrong_at_the_same_step(self):
        # The interrupt pushes three bytes at once. Each book owns a wrong set
        # for one of them, and could blame the other. The first may, since the
        # second one may not.
        self.joint.kinds |= {0x1FC: NOTHING, 0x1FD: NOTHING}
        self.main.cells.add(0x1FC)
        self.helper.cells.add(0x1FD)
        self.refuses_row(1, 0, "due", "contract interrupt")
        # With both in one book the other is right to blame it.
        self.main.cells.add(0x1FD)
        self.helper.cells.remove(0x1FD)
        self.refuses_row(0, 0, f"due {FRAMES}", "contract interrupt")

    def test_nothing_from_nothing(self):
        # SLOT and PICK would stay inside any sets that hold what they are at
        # the start, so the start has to be looked at.
        for zeros in ((LEFT, SLOT, DONE), (LEFT, PICK, DONE), (SLOT, PICK, DONE)):
            with self.subTest(zeros=zeros):
                self.refuses_member("entry outside the table", cert=make_cert(zeros=zeros))


class StrayTests(JointCase):
    """The first book may leave the table, but only at an exit and for its price."""

    def test_price(self):
        self.main.contracts[1].exits[0].g -= 1      # the step doesn't pay less
        self.refuses_row(0, 0, "last", CALL)
        self.joint = make_joint()
        self.main = self.joint.sides[0]
        self.main.contracts[1].exits[0].g += 1
        self.refuses_row(0, 1, "done", OWN)
        self.joint = make_joint()
        for k in self.joint.sides[0].contracts:     # an exit that says less than it could
            k.exits[0].g -= 1
        self.refuses_member("link to a book")

    def test_mark(self):
        # The first fact of the exit has to name a byte outside its set.
        for ones in ([], [(LEFT, ANY_BYTE)], [(LEFT, ANY_BYTE), (DONE, ANY_BYTE)], [(CELL_A, ANY_BYTE)]):
            with self.subTest(ones=ones):
                self.main.contracts[1].exits[0].ones = ones
                self.refuses_row(0, 1, "done", OWN)
        self.main.contracts[1].exits[0].ones = [(DONE, ANY_BYTE), (LEFT, ANY_BYTE)]
        self.accepts(self.run_it())
        # The fact itself has to be right too.
        self.main.contracts[1].exits[0].ones = [(DONE, BIT), (LEFT, BIT)]
        self.accepts(self.run_it())
        self.main.contracts[1].exits[0].ones = [(DONE, NOTHING)]
        self.refuses_row(0, 1, "done", OWN)

    def test_caller_leaves_too(self):
        # A stray exit of the callee is no row of the caller, and no plain exit.
        self.main.contracts[0].exits[0].ones = []
        self.refuses_row(0, 0, "last", CALL)

    def test_no_row_outside_the_table(self):
        k = self.main.contracts[1]
        k.rows.append(Row(**{**vars(k.exits[0]), "name": "after"}))
        self.refuses_row(0, 1, "after", STRAY)

    def test_helper_can_not_leave(self):
        self.helper.contracts[0].exits = [Row("exit", 0x805F, 0, {DONE: exact(1)}, s=0xFA, enabled=TB_TRUE,
                                              ones=[(DONE, ANY_BYTE)])]
        self.refuses_member("entry of a book", 1)
        self.helper.contracts[0].exits = [Row("exit", 0x8051, 0, {}, s=0xFA, enabled=TB_TRUE)]
        self.refuses_member("entry of a book", 1)


FLAG = 0x13
ONE, ZERO_ONE, ONE_FOUR, ZERO_FOUR, ALL_THREE = range(1, 6)


def twice():
    """$8000 sets FLAG to 0 and then to 4, and calls $8020 after each."""
    main = bytes([
        0xA9, 0x00,             # 8000 LDA #0
        0x85, FLAG,             # 8002 STA FLAG
        0x20, 0x20, 0x80,       # 8004 JSR $8020
        0xA9, 0x04,             # 8007 LDA #4
        0x85, FLAG,             # 8009 STA FLAG
        0x20, 0x20, 0x80,       # 800B JSR $8020
        0xA6, FLAG,             # 800E LDX FLAG
        0x95, SLOTS,            # 8010 STA SLOTS,X
        0xA9, 0x01,             # 8012 LDA #1
        0x85, DONE,             # 8014 STA DONE
        0x4C, 0x16, 0x80,       # 8016 JMP $8016
    ]).ljust(0x20, b"\xEA") + bytes([
        0xA4, PICK,             # 8020 LDY PICK
        0xF0, 0x04,             # 8022 BEQ $8028
        0xA9, 0x01,             # 8024 LDA #1
        0x85, FLAG,             # 8026 STA FLAG
        0x60,                   # 8028 RTS
    ])
    return make_rom(main, bytes([0x40]))


def twice_contracts():
    """The routine puts 1 in FLAG or leaves it. One contract serves both calls."""
    def row(name, pc, ram=(), **more):
        return Row(name, pc, 1, {LEFT: exact(0), DONE: exact(0), **dict(ram)}, **more)

    def pushed(low):
        return {0x1FC: exact(low), 0x1FD: exact(0x80)}

    def know(p):
        return [(FLAG, p)]

    main = [
        row("entry", 0x8000),
        row("zero", 0x8002, a=exact(0)),
        row("jump", 0x8004, {FLAG: exact(0)}),
        row("call", 0x8020, {FLAG: exact(0), **pushed(0x06)}, s=0xFB, call=1),
        row("back", 0x8028, pushed(0x06), s=0xFB, ones=know(ZERO_ONE)),
        row("four", 0x8007, ones=know(ZERO_ONE)),
        row("again", 0x8009, a=exact(4), ones=know(ZERO_ONE)),
        row("jump 2", 0x800B, {FLAG: exact(4)}),
        row("call 2", 0x8020, {FLAG: exact(4), **pushed(0x0D)}, s=0xFB, call=1),
        row("back 2", 0x8028, pushed(0x0D), s=0xFB, ones=know(ONE_FOUR)),
        row("use", 0x800E, ones=know(ONE_FOUR)),
        row("fill", 0x8010, ones=[(CELL_X, ONE_FOUR)], cuts=[CELL_X]),
        row("one", 0x8012),
        row("done", 0x8014, a=exact(1)),
    ]
    routine = [
        row("entry", 0x8020, s=0xFB),
        row("test", 0x8022, s=0xFB),
        row("one", 0x8024, s=0xFB),
        row("store", 0x8026, s=0xFB, a=exact(1)),
    ]
    writes = [FLAG, DONE, 0x1FC, 0x1FD, SLOTS + 1, SLOTS + 4]
    return [
        Contract(row("entry", 0x8020, s=0xFB), [], [row("exit", 0x8028, s=0xFB)], routine, puts=[(FLAG, ONE)]),
        Contract(row("entry", 0x8000), writes, [row("exit", 0x8016, {DONE: exact(1)})], main),
    ]


class PutTests(JointCase):
    """A contract may say which values it puts in a byte that it may also leave."""

    def setUp(self):
        self.rom = twice()
        self.cert = make_cert(0, (LEFT, DONE))
        self.routine, self.main = twice_contracts()
        self.joint = Joint([Side([self.routine, self.main], set())], relations=[], kinds={}, pairs=[],
                           sets=[set(range(256)), {1}, {0, 1}, {1, 4}, {0, 4}, {0, 1, 4}],
                           bonds=[(0, [1], [1])])

    def accepts(self, result):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertTrue(result.stdout.startswith("vacuous 0 "), result.stdout)

    def test_two_callers(self):
        self.accepts(self.run_it())

    def test_any_value(self):
        # A byte that the routine marks may hold anything, listed or not.
        self.routine.writes = [FLAG]
        self.refuses_row(0, 1, "call", CALL)
        self.routine.puts = []
        self.refuses_row(0, 1, "call", CALL)

    def test_caller_knows_both(self):
        # What it was and what is put there: neither alone will do.
        for name, p in (("back", ONE), ("back", ZERO_FOUR), ("back 2", ONE), ("back 2", ZERO_FOUR)):
            with self.subTest(name=name, p=p):
                _, self.main = self.joint.sides[0].contracts = twice_contracts()
                self.main.row(name).ones = [(FLAG, p)]
                self.refuses_row(0, 1, name.replace("back", "call"), CALL)
        _, self.main = self.joint.sides[0].contracts = twice_contracts()
        self.main.row("back").ones = []
        self.main.row("back").ram[FLAG] = exact(0)
        self.refuses_row(0, 1, "call", CALL)

    def test_store_outside_the_list(self):
        for puts in ([], [(FLAG, ZERO_FOUR)], [(PICK, ONE)]):
            with self.subTest(puts=puts):
                self.routine.puts = puts
                self.refuses_row(0, 0, "store", WRITES)

    def test_two_sets_for_a_byte(self):
        # One of them has to hold the value, and a caller has to expect both.
        self.routine.puts = [(FLAG, ZERO_FOUR), (FLAG, ONE)]
        self.refuses_row(0, 1, "call", CALL)
        for name in ("back", "four", "again"):
            self.main.row(name).ones = [(FLAG, ALL_THREE)]
        self.refuses_row(0, 1, "call 2", CALL)

    def test_caller_lists_it_too(self):
        self.main.writes.remove(FLAG)
        self.refuses_row(0, 1, "zero", WRITES)
        self.main.puts = [(FLAG, ALL_THREE)]
        self.accepts(self.run_it())
        self.main.puts = [(FLAG, ZERO_FOUR)]        # not what the routine puts there
        self.refuses_row(0, 1, "call", CALL)
        self.main.puts = [(FLAG, ZERO_ONE)]
        self.refuses_row(0, 1, "again", WRITES)
        self.main.puts.append((FLAG, ZERO_FOUR))
        self.accepts(self.run_it())


class RowTests(JointCase):
    def test_missing_row(self):
        for book, gone, name, what, state in (
            (0, "frames", "entry", PLACE, 0),
            (0, "late", "early", "contract tick closure", 0),
            (0, f"bump {FRAMES}", f"due {FRAMES}", "contract interrupt", 0),
            (0, f"other {FRAMES}", f"fill {FRAMES}", PLACE, 0),
            (0, "return 2", "test 2", PLACE, 0),
            (1, "due", "late", PLACE, 0),
            (1, "one", "test", PLACE, 0),
            (1, "return", "test", PLACE, 0),
        ):
            with self.subTest(book=book, gone=gone):
                self.joint = make_joint()
                k = self.joint.sides[book].contracts[0]
                del k.rows[k.at(gone)]
                self.refuses_row(book, 0, name, what, state)

    def test_facts_in_any_order(self):
        # The quick look for a likely row reads the facts of two rows side by
        # side, in the order of the cells. It misses all rows of this list,
        # and then every row gets the whole check.
        for r in self.helper.contracts[0].rows:
            r.ones = [(PICK + 1, ANY_BYTE), *r.ones]
        self.accepts(self.run_it())
        del self.helper.contracts[0].rows[self.helper.contracts[0].at("load")]
        self.refuses_row(1, 0, "note", PLACE)

    def test_goal_inside_a_contract(self):
        del self.main.contracts[0].row("last").ram[DONE]
        self.refuses_row(0, 0, "last", CALL)
        self.joint = make_joint()
        del self.joint.sides[0].contracts[0].row("set").ram[DONE]
        self.refuses_row(0, 0, "set", "contract goal")

    def test_write_marks(self):
        self.main.contracts[0].writes.remove(SLOTS + 4)
        self.refuses_row(0, 0, f"fill {FRAMES}", WRITES, 4)
        self.joint = make_joint()
        self.joint.sides[1].contracts[0].writes.remove(PICKS + 1)
        self.refuses_row(1, 0, "note", WRITES, 1)
        self.joint = make_joint()
        self.joint.sides[0].contracts[0].writes.remove(DONE)
        self.refuses_row(0, 0, "last", CALL)

    def test_entry_against_the_first_row(self):
        # Every row is right, and the entry is not a state of the first row.
        self.main.contracts[0].entry.g += 1
        self.refuses_row(0, 0, "entry", FIRST)
        self.joint = make_joint()
        self.joint.sides[1].contracts[0].entry.ones = [(SLOT, UP_TO_4)]
        self.refuses_row(1, 0, "entry", FIRST)

    def test_price_of_a_row(self):
        self.main.contracts[0].row(f"load {FRAMES}").g += 1
        self.refuses_row(0, 0, f"note {FRAMES}", PLACE)


class PartnerTests(JointCase):
    """A fact that no set of the row says: it follows from a relation of the row
    itself to a byte whose value the row knows."""

    def relate(self, cell, values, other=DONE, turned=False):
        """Start again, with a row at LDX SLOT that relates the cell to another byte:
        if that is 0, the cell has one of the values. Of other numbers it says nothing."""
        self.joint = make_joint()
        self.main, self.helper = self.joint.sides
        pairs = {(v, 0) for v in values} | {(v, w) for v in range(256) for w in range(1, 256)}
        r = len(self.joint.relations)
        self.joint.relations.append({(w, v) for v, w in pairs} if turned else pairs)
        row = self.helper.contracts[0].row("index")
        row.ones = []
        row.twos = [(other, cell, r) if turned else (cell, other, r)]

    def refused(self):
        self.refuses_row(1, 0, "index", PLACE)

    def test_byte_that_stays_and_its_copy(self):
        # SLOT stays 0 to 3 and X becomes a copy of it; its set in the table has the 4 too.
        for turned in (False, True):
            with self.subTest(turned=turned):
                self.relate(SLOT, {0, 1, 2, 3}, turned=turned)
                self.accepts(self.run_it())

    def test_relation_says_too_little(self):
        fill = ((SLOT, UP_TO_3), (CELL_X, UP_TO_3))
        for turned in (False, True):
            for fact in fill:
                with self.subTest(turned=turned, cell=hex(fact[0])):
                    self.relate(SLOT, {0, 1, 2, 3, 4}, turned=turned)
                    self.helper.contracts[0].row("fill").ones = [fact]
                    self.refused()

    def test_partner_without_a_known_value(self):
        # Beside 0 it would be enough, but this book knows nothing of LEFT.
        for turned in (False, True):
            with self.subTest(turned=turned):
                self.relate(SLOT, {0, 1, 2, 3}, other=LEFT, turned=turned)
                self.refused()

    def test_every_value_counts(self):
        # A may also be the value more: on both sides of the places where the
        # checker goes on to the next flags, and at the ends.
        for more in (4, 31, 32, 63, 64, 127, 128, 254, 255):
            for turned in (False, True):
                with self.subTest(more=more, turned=turned):
                    self.relate(CELL_A, {0, 1, 2, 3, more}, turned=turned)
                    self.helper.contracts[0].row("index").ones = [(SLOT, UP_TO_3)]
                    self.joint.sets.append({0, 1, 2, 3, more})
                    fill = self.helper.contracts[0].row("fill")
                    fill.ones.append((CELL_A, len(self.joint.sets) - 1))
                    self.accepts(self.run_it())
                    fill.ones[-1] = (CELL_A, UP_TO_3)
                    self.refused()

    def test_set_inside_a_set(self):
        # The same for a register that keeps its value, and a set of the row that says so.
        for more in (4, 31, 32, 63, 64, 127, 128, 254, 255):
            with self.subTest(more=more):
                self.joint = make_joint()
                self.main, self.helper = self.joint.sides
                rows, first = self.helper.contracts[0], len(self.joint.sets)
                self.joint.sets += [{0, 1, 2, 3, more}, set(range(256)) - {more}]
                rows.row("index").ones.append((CELL_A, first))
                rows.row("fill").ones.append((CELL_A, first))
                self.accepts(self.run_it())
                rows.row("fill").ones[-1] = (CELL_A, first + 1)
                self.refused()
                self.joint.sets[first + 1].add(more)
                self.accepts(self.run_it())


class BondTests(JointCase):
    def test_wrong_contracts(self):
        for roots, what, target in (
            ([1, 0], "entry of a book", 0),
            ([9, 0], "link to a book", 0),
            ([0, 9], "entry of a book", 1),
        ):
            with self.subTest(roots=roots):
                self.joint.bonds = [(0, roots, [1])]
                self.refuses_member(what, target)

    def test_wrong_destinations(self):
        for to in ([], [1, 1], [0], [9]):
            with self.subTest(to=to):
                self.joint.bonds = [(0, [0, 0], to)]
                self.refuses_member("link to a book")

    def test_member_outside_an_entry(self):
        # A state may obey the table and still not be where a book starts.
        for k, side in enumerate(self.joint.sides):
            with self.subTest(book=k):
                side.contracts[0].entry.ram[SLOTS] = exact(0)
                self.refuses_member("entry of a book", k)
                self.accepts(self.run_it(make_cert(zeros=(LEFT, SLOT, PICK, DONE, SLOTS))))
                del side.contracts[0].entry.ram[SLOTS]

    def test_no_bond(self):
        self.joint.bonds = []
        result = self.run_it()
        self.assertEqual(result.returncode, 1)
        self.assertIn(f"rejected: {UNCOVERED} [step table=0 row=0 ", result.stderr)


class FileTests(JointCase):
    def test_magic_goes_with_the_option(self):
        data = pack_joint(self.joint)
        self.rejects(run_files(self.rom, self.cert, ("--joint", "f"), f=b"RLTB" + data[4:]),
                     "bad magic (expected RLTJ)")
        self.rejects(run_files(self.rom, self.cert, ("--joint", "f"), f=b""), "bad magic (expected RLTJ)")
        self.rejects(run_files(self.rom, self.cert, ("--book", "f"), f=data), "bad magic (expected RLTB)")
        self.rejects(run_files(self.rom, self.cert, ("--joint", "f"), f=data[:4] + b"\xFF" + data[5:]),
                     "unsupported certificate version")
        self.rejects(run_files(self.rom, self.cert, ("--joint", "f", "--book", "f"), f=data),
                     "--book and --joint exclude each other")

    def test_only_beside_a_raw_v3_certificate(self):
        self.rejects(self.run_it(args=("--blocks", "cert")),
                     "--joint needs a raw v3 certificate, or --via with --segment")

    def test_truncated(self):
        end = 0
        for name, part in pack_parts(self.joint).items():
            start, end = end, end + len(part)
            for size in (start, start + len(part) // 3, start + len(part) // 2, end - 1):
                with self.subTest(part=name, size=size):
                    data = pack_joint(self.joint)[:size]
                    if data.rstrip(b"\0") == pack_joint(self.joint).rstrip(b"\0"):
                        continue                    # past its end everything reads as 0
                    result = run_files(self.rom, self.cert, ("--joint", "f"), f=data)
                    self.assertEqual((result.returncode, result.stdout), (1, ""))
                    self.assertTrue(result.stderr.startswith("rejected: "), result.stderr)


TOO_LONG = "member exceeded max_nodes worklist budget"


def turns_of(first, last=None):
    """The one book from the interrupt that finds a count of first to the one that
    finds last, or without it to the goal, which a count of 5 meets.

    The game is the one of the chains in tests/test_batch.py: each frame counts up
    or, without the button, leaves the count as it is."""
    from tests.test_batch import SegmentTests

    joint = SegmentTests.counting_book()
    book = joint.sides[0].contracts[0]
    rows = {}
    for r in book.rows + book.exits:
        name, turn = r.name.rsplit(" ", 1)
        between = name in ("back", "wait", "due")
        if 0x1FD in r.ram:
            r.ram[0x1FD] = exact(0xA4)      # the flags that nmi_entry_member has
        if name in ("start", "wait", "due"):
            r.p = exact(0xA4)
        if int(turn) >= first and (last is None or int(turn) < last or between and int(turn) == last):
            rows[r.name] = r
        if name == "start" and int(turn) in (first, last):
            rows[r.name] = r
    book.entry = rows[f"start {first}"]
    book.exits = [rows.pop("goal 4" if last is None else f"start {last}")]
    book.rows = list(rows.values())
    return joint


def turns_table(count, last=None):
    """The table for turns_of. Without the book its first row doesn't hold, since the
    file allows the checker to follow a row for 8 instructions only."""
    from tests.test_liftcheck import KIND_UNTIL_PC, nmi_entry_member

    if last is None:
        out = member_rec(h=0, kind=KIND_ZERO, started=TB_TRUE, aux0=0, aux1=0)
    else:
        out = nmi_entry_member(4 - last, last, [], idle_pc=0x8014)
        out.update(kind=KIND_UNTIL_PC, stop_pc=0)
    rows = [all_states_member(), nmi_entry_member(4 - count, count, [0], idle_pc=0x8014), out]
    return pack_cert_v3(0, [(1, 1, 0xFF)], rows, [pot_v3()] * 3, all_states_idx=0, wait_for_start=True,
                        require_dmc_silent=True, max_nodes=8)


def after_start(held, targets):
    """The interrupt after the first count, when A was held together with Start or
    was not. The game keeps the buttons of the last frame in byte 2, A in bit 3."""
    from tests.test_liftcheck import nmi_entry_member

    row = nmi_entry_member(3, 1, targets, idle_pc=0x8014)
    row["ram"].insert(2, (2, 8 if held else 0, 8))
    return row


def two_openings():
    """opening_game(3) of tests/test_batch.py, but it hands over in two rows: first
    the one without A, then the one with it."""
    from tests import test_liftcheck as lift

    dag, targets = lift.build_pad0_bit_dag(start_targets=[2, 3, 4], no_start_targets=[1, 2])
    rows = [lift.power_on_member(h=5, targets=[1, 2], started=TB_FALSE),
            lift.nmi_entry_member(5, 0, [], started=TB_FALSE, input_root=0, idle_pc=0x8014),
            lift.nmi_entry_member(4, 0, [], input_root=0, idle_pc=0x8014),
            after_start(False, [5]), after_start(True, [5]), all_states_member()]
    return lift.pack_cert(5, [(1, 1, 0xFF)], rows, wait_for_start=True, all_states_idx=5,
                          require_dmc_silent=True, max_nodes=16384, input_nodes=dag, extra_targets=targets)


def two_entries(*order):
    """The table behind two_openings, with one member for each value of A in order.
    Like the one of turns_table it doesn't hold without books."""
    rows = [all_states_member(), *(after_start(held, [0]) for held in order),
            member_rec(h=0, kind=KIND_ZERO, started=TB_TRUE, aux0=0, aux1=0)]
    return pack_cert_v3(0, [(1, 1, 0xFF)], rows, [pot_v3()] * len(rows), all_states_idx=0, wait_for_start=True,
                        require_dmc_silent=True, max_nodes=8)


@dataclass
class Link:
    """One table of a chain: from a count to the next table's, and its file of books."""
    count: int
    table: bytes
    book: bytes = None


class ChainTests(unittest.TestCase):
    """`--segment` and `--then` with a file of books for any of the tables."""

    def links(self, cuts, booked):
        """Tables that start at the counts in cuts. Those in booked need their books,
        and the others, which are for one frame, hold by themselves."""
        from tests.test_batch import SegmentTests

        out = []
        for i, (count, last) in enumerate(zip(cuts, [*cuts[1:], None])):
            if i in booked:
                out.append(Link(count, turns_table(count, last), pack_joint(turns_of(count, last))))
            else:
                self.assertEqual(last or 4, count + 1)
                out.append(Link(count, SegmentTests.piece(count, 4 - count, exit_price=last and 4 - last)))
        return out

    def run_args(self, args, packed=False, opening=None, **files):
        from tests.test_batch import CheckpointTests, gated_game, opening_game
        from tools.liftcheck.pack import pack

        cert = opening or opening_game(3)
        if packed:
            cert, files["pages"] = pack(cert)
            args = ("--blocks", "pages", *args)
        return run_files(gated_game(n=5), cert, (*CheckpointTests.args, "--via-delay", "2", *args), **files)

    def run_chain(self, links, extra=(), **kw):
        files, args = {}, []
        for i, k in enumerate(links):
            files[f"t{i}"] = k.table
            args += ["--then", "1", str(4 - k.count), f"t{i}"] if i else ["--segment", "t0", "--remaining", "3"]
            if k.book is not None:
                files[f"b{i}"] = k.book
                args += ["--then-joint" if i else "--segment-joint", f"b{i}"]
        return self.run_args((*args, *extra), **files, **kw)

    def accepts(self, result, parts=""):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertTrue(result.stdout.startswith("segment lower=5 before=5 "), result.stdout)
        self.assertTrue(result.stdout.endswith(f" initial_shifts=any{parts}\n"), result.stdout)

    def rejects(self, result, message, code=1):
        self.assertEqual((result.returncode, result.stdout), (code, ""))
        self.assertIn(f"rejected: {message}", result.stderr)

    def test_two_tables(self):
        # The first table may also be for two frames, with the second one on its own.
        for cuts, booked, parts in (([1, 2], {0, 1}, "2+1+2"), ([1, 2], {1}, "2+1+2"), ([1, 3], {0}, "2+2+1")):
            with self.subTest(cuts=cuts, booked=booked):
                self.accepts(self.run_chain(self.links(cuts, booked)), f" parts={parts}")

    def test_three_tables(self):
        for bits in range(8):
            booked = {i for i in range(3) if bits >> i & 1}
            links = self.links([1, 2, 3], booked)
            with self.subTest(booked=booked):
                self.accepts(self.run_chain(links), " parts=2+1+1+1")
            for i in booked:                    # and each of these books is needed
                with self.subTest(booked=booked, without=i):
                    book, links[i].book = links[i].book, None
                    self.rejects(self.run_chain(links), f"{TOO_LONG} [step table={i} row=1 ")
                    links[i].book = book
        self.accepts(self.run_chain(links, packed=True), " parts=2+1+1+1")

    def test_one_table(self):
        links = self.links([1], {0})
        self.accepts(self.run_chain(links))
        same = self.run_args(("--segment", "t", "--remaining", "3", "--joint", "b"), t=links[0].table, b=links[0].book)
        self.assertEqual(same.stdout, self.run_chain(links).stdout)

    def test_a_changed_row(self):
        links = self.links([1, 2, 3], {0, 1, 2})
        for i, last in ((0, 2), (1, 3), (2, None)):
            for change in ("gone", "dear"):
                with self.subTest(table=i, change=change):
                    joint = turns_of(i + 1, last)
                    book = joint.sides[0].contracts[0]
                    name = f"load {i + 1}"
                    if change == "gone":
                        del book.rows[book.at(name)]
                    else:
                        book.row(name).g += 1
                    good, links[i].book = links[i].book, pack_joint(joint)
                    self.rejects(self.run_chain(links), f"{UNCOVERED} [{PLACE} table={i} book=0 row=0 "
                                 f"pc=$805F node={book.at(f'count {i + 1}')} target=0]")
                    links[i].book = good

    def test_swapped_books(self):
        for i, j in ((0, 1), (0, 2), (1, 2)):
            with self.subTest(tables=(i, j)):
                links = self.links([1, 2, 3], {0, 1, 2})
                links[i].book, links[j].book = links[j].book, links[i].book
                # The tables are checked from the last one to the first.
                self.rejects(self.run_chain(links), f"{UNCOVERED} [entry of a book table={j} row=1 pc=$8040 ")

    def test_a_book_without_a_bond(self):
        # The books are right, but the row that needs them doesn't get them. The
        # exits of a table are never asked for a bond.
        for i, last in ((0, 2), (1, 3), (2, None)):
            for bonds in ([], [(2, [0], [2])], [(9, [0], [2])]):
                with self.subTest(table=i, bonds=bonds):
                    links = self.links([1, 2, 3], {0, 1, 2})
                    joint = turns_of(i + 1, last)
                    joint.bonds = bonds
                    links[i].book = pack_joint(joint)
                    self.rejects(self.run_chain(links), f"{TOO_LONG} [step table={i} row=1 ")

    def test_two_members_start_one_book(self):
        def run(joint, *order, **kw):
            return self.run_args(("--segment", "t", "--remaining", "3", "--joint", "b"), opening=two_openings(),
                                 t=two_entries(*order), b=pack_joint(joint), **kw)

        # Both in the same contract, which asks nothing about A.
        joint = turns_of(1)
        joint.bonds = [(1, [0], [3]), (2, [0], [3])]
        self.accepts(run(joint, False, True))
        self.accepts(run(joint, False, True, packed=True))
        # The rows of the opening go to the members in their order.
        self.rejects(run(joint, True, False), "initial or segment entry coverage or price failed "
                     "[prefix coverage table=prefix row=3 pc=$8040 node=0 target=1]\n")
        # Every member needs a bond of its own.
        for left, gone in ((0, 2), (1, 1)):
            with self.subTest(without=gone):
                one = turns_of(1)
                one.bonds = [joint.bonds[left]]
                self.rejects(run(one, False, True), f"{TOO_LONG} [step table=0 row={gone} ")
        # A contract for each value of A: now the bonds have an order as well.
        side = joint.sides[0]
        k = side.contracts[0]
        side.contracts = [replace(k, entry=replace(k.entry, ram={**k.entry.ram, 2: (bit, 8)})) for bit in (0, 8)]
        joint.bonds = [(1, [0], [3]), (2, [1], [3])]
        self.accepts(run(joint, False, True))
        joint.bonds = [(1, [1], [3]), (2, [0], [3])]
        self.rejects(run(joint, False, True), f"{UNCOVERED} [entry of a book table=0 row=1 pc=$8040 ")

    def test_which_book_of_the_file(self):
        links = self.links([1, 2, 3], {0, 1, 2})
        joint = turns_of(1, 2)
        start = joint.sides[0].contracts[0].entry
        joint.sides.append(Side([Contract(start, [], [], [start])], set()))
        links[0].book = pack_joint(joint)
        self.rejects(self.run_chain(links), f"{UNCOVERED} [{PLACE} table=0 book=1 row=0 pc=$8040 node=0 ")
        joint = turns_of(2, 3)
        joint.sides[0].cells.clear()
        links[1].book = pack_joint(joint)
        self.rejects(self.run_chain(links), f"{UNCOVERED} [fact without an owner table=1 row=0 pc=? node=1 ")

    def test_joint_belongs_to_the_last_table(self):
        links = self.links([1, 2, 3], {2})
        named = self.run_chain(links)
        book, links[2].book = links[2].book, None
        self.accepts(self.run_chain(links, ("--joint", "b"), b=book), " parts=2+1+1+1")
        self.assertEqual(self.run_chain(links, ("--joint", "b"), b=book).stdout, named.stdout)
        # Not to the first one, wherever the option stands. Without a bond the last
        # table, which holds by itself here, has no use for the books.
        links = self.links([1, 2, 3], {0})
        args = ("--segment", "t0", "--remaining", "3", "--joint", "b", "--then", "1", "2", "t1", "--then", "1", "1", "t2")
        files = {f"t{i}": k.table for i, k in enumerate(links)}
        self.rejects(self.run_args(args, b=links[0].book, **files),
                     f"{UNCOVERED} [entry of a book table=2 row=1 pc=$8040 ")
        joint = turns_of(1, 2)
        joint.bonds = []
        self.rejects(self.run_args(args, b=pack_joint(joint), **files), f"{TOO_LONG} [step table=0 row=1 ")

    def test_files(self):
        for i in range(3):
            links = self.links([1, 2, 3], {0, 1, 2})
            good = links[i].book
            for data, message in ((b"", "bad magic (expected RLTJ)"), (b"RLTB" + good[4:], "bad magic (expected RLTJ)"),
                                  (good[:4] + b"\xFF" + good[5:], "unsupported certificate version")):
                with self.subTest(table=i, message=message):
                    links[i].book = data
                    self.rejects(self.run_chain(links), f"{message} [file of books table={i}]\n")

    def test_usage(self):
        first = ("--segment", "t", "--remaining", "3")
        then = ("--then", "1", "2", "t")
        behind = "--then-joint FILE has to come directly after the --then K RESIDUAL V3 of its table"
        mixed = "--joint cannot be combined with --segment-joint or --then-joint"
        for args, message in (
            ((*first, "--then-joint", "b"), behind),
            ((*first, "--then-joint", "b", *then), behind),
            ((*first, *then, "--contracts", "1", "--then-joint", "b"), behind),
            ((*first, *then, "--then-joint", "b", "--then-joint", "b"), behind),
            ((*first, *then, "--then-joint"), "missing value for option --then-joint"),
            (("--segment-joint", "b"), "--segment-joint needs --segment"),
            ((*first, "--joint", "b", "--segment-joint", "b"), mixed),
            ((*first, "--segment-joint", "b", *then, "--joint", "b"), mixed),
            ((*first, *then, "--then-joint", "b", "--joint", "b"), mixed),
            ((*first, "--joint", "b", *then, *then, "--then-joint", "b"), mixed),
            ((*first, "--segment-joint", "b", "--gap-site", "0x806B"), "--segment-joint and --then-joint cannot be"),
            ((*first, *then, "--then-joint", "b", "--gap-site", "0x806B"), "--segment-joint and --then-joint cannot be"),
            ((*first, *then, "--joint", "b", "--gap-site", "0x806B"), "--joint cannot be combined with --gap-site"),
            ((*first, "--segment-joint", "b", "--book", "b"), "--book needs a raw v3 certificate"),
            ((*first, "--segment-joint", "absent"), "cannot read book absent: "),
            ((*first, *then, "--then-joint", "absent"), "cannot read book absent: "),
        ):
            with self.subTest(args=args):
                self.rejects(self.run_args(args, t=b"", b=b"RLTJ"), message)
        twice = (*first, "--segment-joint", "b", "--segment-joint", "b")
        self.rejects(self.run_args(twice, t=b"", b=b"RLTJ"), "duplicate option: --segment-joint", 2)


if __name__ == "__main__":
    unittest.main()
