"""Tests for files of books whose price has several bytes: format 2 of
`liftcheck ROM CERT --joint FILE`.

The price of a row is its own part plus a sum over bytes, with a table for each that
says what its values count for. No row has to know the bytes.
docs/semantics-lift.md has the layout of the file and the rows that a sum of two
bytes needs ("A price of several bytes").

The programs are made up for these tests. The first adds 0 to 3 to a distance of
two bytes in every frame and ends when the high byte is 2. In one variant the
distance starts below 0, in another it has a fraction in a third byte. The second
program counts two decimal digits down. The third only calls a routine that waits
for a small value.
"""
import struct
import unittest

from tests.test_lift_book import CELL_A, CELL_X, IRQ_OFF, NOT_ZERO, UNCOVERED, ZERO, Row, exact
from tests.test_lift_joint import (
    CALL,
    DONE,
    OWN,
    PLACE,
    STACK,
    Contract,
    Joint,
    JointCase,
    Side,
    make_cert,
    pack_joint,
    run_files,
)
from tests.test_liftcheck import TB_ANY, TB_FALSE, TB_TRUE, make_rom

LO, HI = 0x10, 0x11     # the distance
STEP = 0x12             # what a frame adds: 0 to 3
MARK = 0x13             # 1 once the high byte is FAR
FRACTION = 0x14         # of the distance, in the variant that has one
FAR = 2
MOST = 3                # the largest step, which is also what a frame may add to the price
FAR_FRAMES = 171        # 170 frames of 3 pixels make 510, and it takes 512

ANY_BYTE, UP_TO_3, NOTHING, UP_TO_2, BIT, JUST_2 = range(6)
SAME, UP, OVER, NEXT, MARKED = range(5)

CARRY_0, CARRY_1 = (0x04, 0x05), (0x05, 0x05)
INTERRUPT = "contract interrupt"
OUTSIDE = "link to a book"
BAD_HEADER = "out-of-range record field"


def rising(a, k):
    """The term of a byte that counts k times."""
    return (a, [k * v for v in range(256)])


def falling(a, k):
    """The term of a counter that falls: each step down costs k."""
    return (a, [k * (255 - v) for v in range(256)])


ADD = bytes([
    0x18,                   # 8060 CLC
    0xA5, LO,               # 8061 LDA LO
    0x65, STEP,             # 8063 ADC STEP
    0x85, LO,               # 8065 STA LO
    0xA5, HI,               # 8067 LDA HI
    0x69, 0x00,             # 8069 ADC #0
    0x85, HI,               # 806B STA HI
    0x60,                   # 806D RTS
])


def walk_program(start=b"", add=ADD, near=0x90):
    """What start does comes first. With near the frame is over: a branch if HI < FAR,
    or if HI != FAR."""
    at = len(start)
    main = start + bytes([
        0xA9, 0x80,             # 8000 LDA #$80
        0x2C, 0x02, 0x20,       # 8002 BIT $2002
        0x8D, 0x00, 0x20,       # 8005 STA $2000
        0x4C, 0x08 + at, 0x80,  # 8008 JMP $8008
    ])
    handler = bytes([
        0x20, 0x60, 0x80,       # 8040 JSR $8060
        0xA5, HI,               # 8043 LDA HI
        0xC9, FAR,              # 8045 CMP #FAR
        near, 0x08,             # 8047 BCC $8051
        0xA9, 0x01,             # 8049 LDA #1
        0x85, MARK,             # 804B STA MARK
        0xA4, MARK,             # 804D LDY MARK
        0x84, DONE,             # 804F STY DONE
        0x40,                   # 8051 RTI
    ]).ljust(0x20, b"\xEA") + add
    return make_rom(main, handler)


def add_contract(k=1, most=MOST, g=10):
    """The routine: the distance rises by at most `most`, with weight k a pixel. One
    row for each place, two where the carry matters."""
    clock = iter(range(8000, 0, -200))

    def row(name, pc, cost, fact=None, hi=BIT, **more):
        twos = [] if fact is None else [(CELL_A, *fact)]
        return Row(name, pc, cost, {DONE: exact(0), MARK: exact(0)}, s=0xF8, ones=[(HI, hi)], twos=twos,
                   enabled=TB_TRUE, **{"wait": next(clock), **more})

    after, wrapped = g - most * k, g + (256 - most) * k
    rows = [
        row("clear", 0x8060, g),
        row("low", 0x8061, g, p=CARRY_0),
        row("add", 0x8063, g, (LO, SAME), p=CARRY_0, cuts=[CELL_A, STEP]),
        row("keep", 0x8065, g, (LO, UP), p=CARRY_0, cuts=[CELL_A, LO]),
        row("keep over", 0x8065, g, (LO, OVER), p=CARRY_1, cuts=[CELL_A, LO]),
        row("high", 0x8067, after, p=CARRY_0),
        row("high over", 0x8067, wrapped, p=CARRY_1),
        row("carry", 0x8069, after, (HI, SAME), p=CARRY_0, cuts=[CELL_A]),
        row("carry over", 0x8069, wrapped, (HI, SAME), p=CARRY_1, cuts=[CELL_A, HI]),
        row("store", 0x806B, after, (HI, SAME), p=CARRY_0, cuts=[CELL_A, HI]),
        row("store over", 0x806B, wrapped, (HI, NEXT), p=CARRY_0, cuts=[CELL_A, HI]),
    ]
    return Contract(row("entry", 0x8060, g, wait=8000), [LO, HI],
                    [row("exit", 0x806D, after, hi=UP_TO_2, wait=5000)], rows)


def walk_contract(k=1, most=MOST, g=20, at=0, back=0x806D):
    """The program: a frame's end pays most * k, and the call spends it. The main
    part is at bytes further on, and the routine returns from back."""
    def row(name, pc, cost=0, hi=BIT, ram=(), ones=(), **more):
        return Row(name, pc, g + cost, {DONE: exact(0), MARK: exact(0), **dict(ram)},
                   ones=[(HI, hi), *ones], **more)

    paid = most * k
    on = {"enabled": TB_TRUE}
    pushed = {0x1FB: IRQ_OFF, 0x1FC: exact(0x08 + at), 0x1FD: exact(0x80)}
    called = {**pushed, 0x1F9: exact(0x42), 0x1FA: exact(0x80)}
    clock = iter([20000, *range(4800, 0, -200)])

    def inner(name, pc, cost=0, hi=BIT, ram=(), **more):
        return row(name, pc, cost, hi, {**pushed, **dict(ram)}, s=0xFA, wait=next(clock), **on, **more)

    rows = [
        row("entry", 0x8000 + at),
        row("clear", 0x8002 + at, a=exact(0x80)),
        row("early", 0x8005 + at, a=exact(0x80), vblank=TB_FALSE),
        row("late", 0x8005 + at, paid, a=exact(0x80), vblank=TB_TRUE),
        row("wait", 0x8008 + at, inhibit=TB_ANY, **on),
        row("due", 0x8008 + at, paid, inhibit=TB_ANY, pending=TB_TRUE, **on),
        inner("begin", 0x8040, paid),
        row("call", 0x8060, paid, ram=called, s=0xF8, wait=8000, call=1, **on),
        row("back", back, 0, UP_TO_2, called, s=0xF8, wait=5000, **on),
        inner("look", 0x8043, hi=UP_TO_2),
        inner("compare", 0x8045, hi=UP_TO_2, twos=[(CELL_A, HI, SAME)], cuts=[CELL_A]),
        inner("near", 0x8047, p=CARRY_0),
        inner("far", 0x8047, hi=JUST_2, p=CARRY_1),
        inner("return", 0x8051),
        inner("one", 0x8049, hi=JUST_2),
        inner("mark", 0x804B, hi=JUST_2, a=exact(1)),
        # From here on only the pair of MARK and HI says where the distance is.
        inner("fetch", 0x804D, hi=ANY_BYTE, ram={MARK: exact(1)}),
        inner("done", 0x804F, hi=ANY_BYTE, ram={MARK: exact(1)}, y=exact(1)),
    ]
    end = row("exit", 0x8051, 0, JUST_2, {DONE: exact(1), MARK: exact(1)}, s=0xFA, **on)
    end.ones.insert(0, (DONE, ANY_BYTE))
    return Contract(row("entry", 0x8000), [LO, HI, MARK, DONE, 0x1F9, 0x1FA, *STACK], [end], rows)


def walk_joint(k=1, most=MOST):
    side = Side([add_contract(k, most, 10 * k), walk_contract(k, most)], {HI, STEP, MARK, DONE}, {0})
    lows = range(256)
    return Joint(
        [side],
        sets=[set(range(256)), set(range(most + 1)), {0}, {0, 1, 2}, {0, 1}, {2}],
        relations=[
            {(v, v) for v in lows},
            {(w + s, w) for w in lows for s in range(most + 1) if w + s < 256},
            {(w + s - 256, w) for w in lows for s in range(most + 1) if w + s >= 256},
            {(w + 1, w) for w in range(255)},
            {(0, 0), (0, 1), (0, 2), (1, 2)},
        ],
        kinds={HI: UP_TO_2, STEP: UP_TO_3, MARK: BIT, DONE: NOTHING},
        pairs=[(MARK, HI, MARKED)],
        per=most * k,
        terms=[rising(LO, k), rising(HI, 256 * k)],
        bonds=[(0, [1], [1])],
    )


class TermCase(JointCase):
    BOUND = FAR_FRAMES
    ZEROS = (LO, HI, STEP, MARK, DONE)

    def setUp(self):
        self.rom = walk_program()
        self.cert = make_cert(self.BOUND, self.ZEROS)
        self.use(walk_joint())

    def use(self, joint):
        self.joint = joint
        self.add, self.main = joint.sides[0].contracts

    def accepts(self, result):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertTrue(result.stdout.startswith(f"accepted {self.BOUND} clock=from-power-on "), result.stdout)

    def refuses_link(self, cert=None):
        self.refuses_member(OUTSIDE, cert=cert)


class DistanceTests(TermCase):
    def test_accepted(self):
        self.accepts(self.run_it())
        self.refuses_link(make_cert(FAR_FRAMES + 1, self.ZEROS))

    def test_weights(self):
        # The same distance in smaller units gives the same bound.
        for k in (2, 256):
            with self.subTest(k=k):
                self.use(walk_joint(k))
                self.accepts(self.run_it())
                self.refuses_link(make_cert(FAR_FRAMES + 1, self.ZEROS))

    def test_price_too_high_by_one(self):
        for contract, dear, name, what, state in (
            (0, "high", "keep", PLACE, 6),          # A = 3, LO = 0: the first step of 3
            (0, "high over", "keep over", PLACE, 0),    # A = 0, LO = 253
            (0, "store", "carry", PLACE, 0),
            (1, "back", "call", CALL, 0),
            (1, "due", "late", PLACE, 0),
            (1, "begin", "due", INTERRUPT, 0),
        ):
            with self.subTest(dear=dear):
                self.use(walk_joint())
                self.joint.sides[0].contracts[contract].row(dear).g += 1
                self.refuses_row(0, contract, name, what, state)
        self.use(walk_joint())
        self.main.exits[0].g += 1
        self.refuses_row(0, 1, "done", OWN)

    def test_frame_pays_too_little(self):
        self.joint.per -= 1
        self.refuses_row(0, 1, "early", "contract tick closure")

    def test_contract_that_hides_a_rise(self):
        # The exit says that the distance rises by 2 inside. The caller would
        # have a pixel left, but the routine is refused first.
        self.add.exits[0].g += 1
        self.main.row("back").g += 1
        self.refuses_row(0, 0, "store", PLACE)
        # A contract may say more than it does. The caller pays for it.
        self.use(walk_joint())
        self.add.exits[0].g -= 1
        self.refuses_row(0, 1, "call", CALL)
        self.main.row("back").g -= 1
        self.refuses_row(0, 1, "back", PLACE)

    def test_step_larger_than_said(self):
        self.joint.sets[UP_TO_3] = {0, 1, 2, 3, 4}
        self.refuses_row(0, 0, "add", PLACE, 4)

    def test_low_byte_wraps(self):
        # Without the carry nobody has a right to the 253.
        self.add.row("high over").p = IRQ_OFF
        self.add.row("high").g = self.add.row("high over").g
        self.refuses_row(0, 0, "keep", PLACE)
        # And a wrap has to say that it is one.
        self.use(walk_joint())
        del self.add.rows[self.add.at("keep over")]
        self.refuses_row(0, 0, "add", PLACE, 253 * 4 + 3)
        # The high byte takes back all that the low byte gave.
        self.use(walk_joint())
        self.add.row("store over").twos = [(CELL_A, HI, SAME)]
        self.refuses_row(0, 0, "carry over", PLACE)

    def test_store_without_a_fact(self):
        # Then the register may hold anything, and the worst pair decides.
        self.add.row("keep").twos = []
        self.refuses_row(0, 0, "keep", PLACE, 4 * 256)      # A = 4, LO = 0
        self.use(walk_joint())
        self.add.row("store").twos = []
        self.refuses_row(0, 0, "store", PLACE, 2)

    def test_store_without_a_split(self):
        for name in ("keep", "keep over", "store", "store over"):
            for cuts in ([], [CELL_A], [self.add.row(name).twos[0][1]]):
                with self.subTest(name=name, cuts=cuts):
                    self.use(walk_joint())
                    self.add.row(name).cuts = cuts
                    # With nothing known of A, the set of HI is in doubt too.
                    what = OWN if name.startswith("store") and not cuts else PLACE
                    self.refuses_row(0, 0, name, what)

    def test_carry_without_a_split_of_the_high_byte(self):
        # A = 255 would set the carry again. Only the set of HI rules it out.
        self.add.row("carry over").cuts = [CELL_A]
        self.refuses_row(0, 0, "carry over", PLACE, 255)

    def test_same_byte_twice(self):
        self.joint.terms = [rising(LO, 1), rising(HI, 100), rising(HI, 156)]
        self.accepts(self.run_it())
        self.joint.terms[2] = rising(HI, 157)
        self.refuses_row(0, 0, "store over", PLACE)

    def test_interrupt_pushes_on_a_term(self):
        self.joint.terms.append(rising(0x1FB, 1))
        self.refuses_row(0, 1, "due", INTERRUPT)
        self.joint.terms[2] = rising(0x1FB, 0)         # not even if it is worth nothing
        self.refuses_row(0, 1, "due", INTERRUPT)


class ExitTests(TermCase):
    """How far the bytes have come at least is what the exit says itself."""

    def test_exit_without_the_set(self):
        self.main.exits[0].ones.pop()
        self.refuses_link(make_cert(1, self.ZEROS))

    def test_wider_set(self):
        self.joint.sets.append({1, 2})
        self.main.exits[0].ones[-1] = (HI, len(self.joint.sets) - 1)
        self.refuses_link()
        self.BOUND = 86                             # 85 frames make 255
        self.accepts(self.run_it(make_cert(86, self.ZEROS)))
        self.refuses_link(make_cert(87, self.ZEROS))

    def test_set_from_a_pair_of_the_table(self):
        # The row before the exit knows MARK exactly and nothing about HI.
        self.assertEqual(self.main.row("done").ones, [(HI, ANY_BYTE)])
        self.accepts(self.run_it())
        self.joint.relations[MARKED].add((1, 1))
        self.refuses_row(0, 1, "done", OWN)
        self.joint.pairs = []
        self.joint.sides[0].ties = set()
        self.refuses_row(0, 1, "done", OWN)

    def test_pair_with_a_byte_known_as_a_set(self):
        # A set for MARK is not enough, until the row is split on it.
        done = self.main.row("done")
        self.joint.sets.append({1})
        del done.ram[MARK]
        done.ones.append((MARK, len(self.joint.sets) - 1))
        del self.main.exits[0].ram[MARK]
        self.refuses_row(0, 1, "done", OWN)
        done.cuts = [MARK]
        self.accepts(self.run_it())

    def test_start_of_the_member(self):
        # A member that is further has less to go, whatever the entry allows.
        self.assertEqual(self.main.entry.ones, [(HI, BIT)])
        self.refuses_member("entry outside the table", cert=make_cert(FAR_FRAMES, (LO, STEP, MARK, DONE)))
        self.refuses_link(make_cert(FAR_FRAMES, (HI, STEP, MARK, DONE)))
        self.BOUND = 86                             # LO may be 255: 257 pixels are left
        self.accepts(self.run_it(make_cert(86, (HI, STEP, MARK, DONE))))
        self.refuses_link(make_cert(87, (HI, STEP, MARK, DONE)))


class FallingTests(TermCase):
    """A term that falls counts for more, the smaller the byte is."""

    def test_beside_a_rising_one(self):
        # MARK goes from 0 to 1, which gives 7 back. The exit has to know it.
        self.joint.terms.append(falling(MARK, 7))
        self.refuses_link()
        for name in ("fetch", "done"):
            self.main.row(name).g += 7
        self.main.exits[0].g += 7
        self.accepts(self.run_it())
        self.refuses_link(make_cert(FAR_FRAMES + 1, self.ZEROS))
        self.main.row("fetch").g += 1
        self.refuses_row(0, 1, "mark", PLACE)
        self.main.row("fetch").g -= 1
        del self.main.exits[0].ram[MARK]
        self.refuses_link()

    def test_rising_instead(self):
        self.joint.terms.append(rising(MARK, 7))
        self.refuses_row(0, 1, "mark", PLACE)
        for name in ("fetch", "done"):
            self.main.row(name).g -= 7
        self.main.exits[0].g -= 7
        self.accepts(self.run_it())


ONES, TENS = 0x10, 0x11
FIRST = 25              # what the digits start with, and so the frames until both are 0
DIGIT, DIGIT_OR_LESS, TEN_UP = 1, 3, 4
REST, LATER, EQUAL = range(3)


def digits_program():
    main = bytes([
        0xA9, FIRST % 10,       # 8000 LDA #5
        0x85, ONES,             # 8002 STA ONES
        0xA9, FIRST // 10,      # 8004 LDA #2
        0x85, TENS,             # 8006 STA TENS
        0xA9, 0x80,             # 8008 LDA #$80
        0x2C, 0x02, 0x20,       # 800A BIT $2002
        0x8D, 0x00, 0x20,       # 800D STA $2000
        0x4C, 0x10, 0x80,       # 8010 JMP $8010
    ])
    handler = bytes([
        0xC6, ONES,             # 8040 DEC ONES
        0x10, 0x06,             # 8042 BPL $804A
        0xA9, 0x09,             # 8044 LDA #9
        0x85, ONES,             # 8046 STA ONES
        0xC6, TENS,             # 8048 DEC TENS
        0xA5, ONES,             # 804A LDA ONES
        0x05, TENS,             # 804C ORA TENS
        0xD0, 0x04,             # 804E BNE $8054
        0xA9, 0x01,             # 8050 LDA #1
        0x85, DONE,             # 8052 STA DONE
        0x40,                   # 8054 RTI
    ])
    return make_rom(main, handler)


def digits_contract(g=5):
    def row(name, pc, cost, ones, tens, twos=(), ram=(), sets=(), **more):
        known = {c: exact(v) for c, v in ((ONES, ones), (TENS, tens)) if v is not None}
        return Row(name, pc, g + cost, {DONE: exact(0), **known, **dict(ram)}, ones=list(sets),
                   twos=[(ONES, TENS, r) if isinstance(r, int) else r for r in twos], **more)

    pushed = {0x1FB: IRQ_OFF, 0x1FC: exact(0x10), 0x1FD: exact(0x80)}
    clock = iter(range(20000, 0, -500))
    on = {"enabled": TB_TRUE}

    def inner(name, pc, cost, ones=None, tens=None, twos=(), **more):
        return row(name, pc, FIRST + cost, ones, tens, twos, pushed, s=0xFA, **on, **{"wait": next(clock), **more})

    low, high = FIRST % 10, FIRST // 10
    some = [(TENS, TEN_UP)]
    rows = [
        row("entry", 0x8000, 0, 0, 0),
        row("ones", 0x8002, 0, 0, 0, a=exact(low)),
        row("two", 0x8004, low, low, 0),
        row("tens", 0x8006, low, low, 0, a=exact(high)),
        row("on", 0x8008, FIRST, low, high),
        row("clear", 0x800A, FIRST, low, high, a=exact(0x80)),
        row("early", 0x800D, FIRST, low, high, a=exact(0x80), vblank=TB_FALSE),
        row("late", 0x800D, FIRST + 1, low, high, a=exact(0x80), vblank=TB_TRUE),
        row("wait", 0x8010, FIRST, None, None, [REST], inhibit=TB_ANY, **on),
        row("due", 0x8010, FIRST + 1, None, None, [REST], inhibit=TB_ANY, pending=TB_TRUE, **on),
        inner("bump", 0x8040, 1, twos=[REST], cuts=[ONES, TENS]),
        inner("test", 0x8042, 0, twos=[LATER], p=(0x04, 0x84)),
        # The ones went from 0 to 255: 255 more in hand, for a moment.
        inner("borrow", 0x8042, 256, 255, sets=some, p=(0x84, 0x84)),
        inner("nine", 0x8044, 256, 255, sets=some),
        inner("put", 0x8046, 256, 255, sets=some, a=exact(9)),
        inner("down", 0x8048, 10, 9, sets=some, cuts=[TENS]),
        inner("load", 0x804A, 0, twos=[LATER]),
        inner("both", 0x804C, 0, twos=[LATER, (CELL_A, ONES, EQUAL)], cuts=[CELL_A, ONES, TENS]),
        inner("some", 0x804E, 0, twos=[REST], p=NOT_ZERO),
        inner("none", 0x804E, 0, 0, 0, p=ZERO),
        inner("return", 0x8054, 0, twos=[REST]),
        inner("one", 0x8050, 0, 0, 0, wait=1000),
        inner("done", 0x8052, 0, 0, 0, a=exact(1), wait=500),
    ]
    end = row("exit", 0x8054, FIRST, 0, 0, ram={DONE: exact(1)}, sets=[(DONE, ANY_BYTE)], s=0xFA, **on)
    return Contract(row("entry", 0x8000, 0, 0, 0), [ONES, TENS, DONE, *STACK], [end], rows)


def digits_joint():
    values = [(v % 10, v // 10) for v in range(FIRST + 1)]
    return Joint(
        [Side([digits_contract()], {ONES, TENS, DONE})],
        sets=[set(range(256)), {*range(10), 255}, {0}, {0, 1, 2}, {1, 2}],
        relations=[set(values[1:]), set(values[:-1]), {(v, v) for v in range(256)}],
        kinds={ONES: DIGIT, TENS: DIGIT_OR_LESS, DONE: NOTHING},
        pairs=[],
        per=1,
        terms=[falling(ONES, 1), falling(TENS, 10)],
        bonds=[(0, [0], [1])],
    )


class DigitTests(TermCase):
    """A countdown in decimal digits, of which no row knows the value."""
    BOUND = FIRST
    ZEROS = (ONES, TENS, DONE)

    def setUp(self):
        self.rom = digits_program()
        self.cert = make_cert(self.BOUND, self.ZEROS)
        self.joint = digits_joint()
        self.main, = self.joint.sides[0].contracts

    def test_accepted(self):
        self.accepts(self.run_it())
        self.refuses_link(make_cert(FIRST + 1, self.ZEROS))

    def test_order_of_the_terms(self):
        self.joint.terms.reverse()
        self.accepts(self.run_it())

    def test_price_too_high_by_one(self):
        for dear, name in (("two", "ones"), ("on", "tens"), ("borrow", "bump"), ("down", "put"), ("load", "test")):
            with self.subTest(dear=dear):
                self.joint = digits_joint()
                self.main, = self.joint.sides[0].contracts
                self.main.row(dear).g += 1
                self.refuses_row(0, 0, name, PLACE)

    def test_wrong_way(self):
        # As a byte that rises, 0 to 255 is a rise by 255 and not a fall by 1.
        self.joint.terms[0] = rising(ONES, 1)
        self.refuses_row(0, 0, "ones", PLACE)
        for r in self.main.rows[self.main.at("two"):]:
            r.g -= 2 * (FIRST % 10)
        self.refuses_row(0, 0, "bump", PLACE)       # ONES = 0
        self.main.row("bump").cuts.reverse()
        self.refuses_row(0, 0, "bump", PLACE, 9)    # TENS = 0 has nine states before

    def test_wrong_weight(self):
        self.joint.terms[1] = falling(TENS, 11)
        self.refuses_row(0, 0, "down", PLACE)
        self.joint.terms[1] = falling(TENS, 9)
        self.refuses_row(0, 0, "tens", PLACE)


SEED, CELL, SLOTS = 0x30, 0x31, 0x40
LOW_BITS, BELOW_4, IN_BOTH, ONLY_0, ONLY_1 = range(1, 6)


def twice_known_program():
    main = bytes([
        0xA5, SEED,             # 8000 LDA SEED
        0x29, 0x05,             # 8002 AND #5
        0x85, CELL,             # 8004 STA CELL
        0x20, 0x20, 0x80,       # 8006 JSR $8020
        0xA6, CELL,             # 8009 LDX CELL
        0x95, SLOTS,            # 800B STA SLOTS,X
        0xA9, 0x01,             # 800D LDA #1
        0x85, DONE,             # 800F STA DONE
        0x4C, 0x11, 0x80,       # 8011 JMP $8011
    ]).ljust(0x20, b"\xEA") + bytes([
        0xA5, CELL,             # 8020 LDA CELL
        0xC9, 0x04,             # 8022 CMP #4
        0xB0, 0xFE,             # 8024 BCS $8024
        0x60,                   # 8026 RTS
    ])
    return make_rom(main, bytes([0x40]))


def twice_known_contracts():
    """The caller has put one of 0, 1, 4 and 5 in CELL. The routine writes nothing
    and only returns when CELL is below 4."""
    def row(name, pc, ones=(), ram=(), **more):
        return Row(name, pc, 1, {SLOTS + 9: exact(0), DONE: exact(0), **dict(ram)}, ones=list(ones), **more)

    pushed = {0x1FC: exact(0x08), 0x1FD: exact(0x80)}
    one, both = [(CELL, LOW_BITS)], [(CELL, LOW_BITS), (CELL, BELOW_4)]
    main = [
        row("entry", 0x8000),
        row("mask", 0x8002),
        row("store", 0x8004, [(CELL_A, LOW_BITS)]),
        row("jump", 0x8006, one),
        row("call", 0x8020, one, pushed, s=0xFB, call=1),
        row("back", 0x8026, both, pushed, s=0xFB),
        row("use", 0x8009, both, cuts=[CELL]),
        row("fill", 0x800B, [(CELL_X, IN_BOTH)], cuts=[CELL_X]),
        row("one", 0x800D),
        row("done", 0x800F, a=exact(1)),
    ]
    routine = [
        row("entry", 0x8020, s=0xFB),
        row("test", 0x8022, s=0xFB, twos=[(CELL_A, CELL, SAME)], cuts=[CELL_A]),
        row("small", 0x8024, [(CELL, BELOW_4)], s=0xFB, p=CARRY_0),
        row("large", 0x8024, s=0xFB, p=CARRY_1),
    ]
    return [
        Contract(row("entry", 0x8020, s=0xFB), [], [row("exit", 0x8026, [(CELL, BELOW_4)], s=0xFB)], routine),
        Contract(row("entry", 0x8000), [CELL, DONE, 0x1FC, 0x1FD, SLOTS, SLOTS + 1],
                 [row("exit", 0x8011, ram={DONE: exact(1)})], main),
    ]


class TwoSetsTests(JointCase):
    """A row may list two sets for one byte: one that the caller knew, and one that
    the routine found out without writing the byte."""

    def setUp(self):
        self.rom = twice_known_program()
        self.cert = make_cert(0, (SLOTS + 9, DONE))
        self.use(None)

    def use(self, terms):
        self.routine, self.main = twice_known_contracts()
        self.joint = Joint(
            [Side([self.routine, self.main], set())], relations=[{(v, v) for v in range(256)}], kinds={}, pairs=[],
            sets=[set(range(256)), {0, 1, 4, 5}, {0, 1, 2, 3}, {0, 1}, {0}, {1}],
            cell=SLOTS + 9, terms=terms, bonds=[(0, [1], [1])])

    def accepts(self, result):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertTrue(result.stdout.startswith("vacuous 0 "), result.stdout)

    def test_both_formats(self):
        for terms in (None, [rising(SLOTS + 9, 1)], []):
            with self.subTest(terms=terms):
                self.use(terms)
                self.accepts(self.run_it())
                # The split of the row that lists both has the two states 0 and 1.
                self.main.row("fill").ones = [(CELL_X, ONLY_0)]
                self.refuses_row(0, 1, "use", PLACE, 1)
                self.main.row("fill").ones = [(CELL_X, ONLY_1)]
                self.refuses_row(0, 1, "use", PLACE, 0)

    def test_either_alone(self):
        for ones, state in (([(CELL, LOW_BITS)], 2), ([(CELL, BELOW_4)], 2)):
            with self.subTest(ones=ones):
                self.use(None)
                self.main.row("back").ones = self.main.row("use").ones = ones
                self.refuses_row(0, 1, "use", PLACE, state)

    def test_both_have_to_hold(self):
        # The routine may write the byte: the caller's set is gone.
        self.routine.writes = [CELL]
        self.refuses_row(0, 1, "call", CALL)
        self.use(None)
        self.routine.exits[0].ones = []
        self.refuses_row(0, 1, "call", CALL)


class OldBondTests(TwoSetsTests):
    """A file of format 1 is judged as before there was a format 2."""
    test_both_formats = test_either_alone = test_both_have_to_hold = None

    def test_byte_that_the_entry_does_not_know(self):
        # The member knows it. Format 1 asks the entry only.
        for terms in (None, [rising(SLOTS + 9, 1)]):
            with self.subTest(terms=terms):
                self.use(terms)
                for k in (self.routine, self.main):
                    for r in (k.entry, *k.exits, *k.rows):
                        del r.ram[SLOTS + 9]
                if terms is None:
                    self.refuses_member(OUTSIDE)
                else:
                    self.accepts(self.run_it())

    def test_byte_at_the_exit(self):
        # The store to DONE costs 1, which the exit has in the byte itself.
        for terms in (None, [rising(DONE, 1)]):
            with self.subTest(terms=terms):
                self.use(terms)
                self.joint.cell = DONE
                self.main.exits[0].g = 1
                self.refuses_row(0, 1, "done", PLACE)
                self.main.exits[0].g = 0
                if terms is None:
                    self.refuses_member(OUTSIDE)
                else:
                    self.accepts(self.run_it())


class ShapeTests(TermCase):
    """What a value counts for is up to the table of its term."""

    def test_step(self):
        # MARK is worth 7 while it is 1 or more, whatever else it could be.
        self.joint.terms.append((MARK, [0] + [7] * 255))
        self.refuses_row(0, 1, "mark", PLACE)
        for name in ("fetch", "done"):
            self.main.row(name).g -= 7
        self.main.exits[0].g -= 7
        self.accepts(self.run_it())
        # The exit has to know that it is past the step, but not by how much.
        self.joint.sets.append(set(range(1, 256)))
        del self.main.exits[0].ram[MARK]
        self.refuses_link()
        self.main.exits[0].ones.append((MARK, len(self.joint.sets) - 1))
        self.accepts(self.run_it())

    def test_high_byte_with_a_cap(self):
        # Beyond FAR the distance is worth no more, so an exit without a set for
        # HI has only its least value.
        self.joint.terms[1] = (HI, [256 * min(v, FAR) for v in range(256)])
        self.accepts(self.run_it())
        self.joint.terms[1] = (HI, [256 * min(v, 1) for v in range(256)])
        self.refuses_link()
        self.BOUND = 86
        self.accepts(self.run_it(make_cert(86, self.ZEROS)))
        self.refuses_link(make_cert(87, self.ZEROS))

    def test_worst_value_is_not_at_an_end(self):
        # Nobody knows or writes the byte at $700. So it counts for its greatest
        # value at the entry and for its least one at the exit.
        for v in (0, 100, 255):
            for odd, others in ((9, 0), (0, 9)):
                with self.subTest(v=v, odd=odd):
                    self.use(walk_joint())
                    self.joint.terms.append((0x700, [others] * v + [odd] + [others] * (255 - v)))
                    self.BOUND = FAR_FRAMES - 3
                    self.accepts(self.run_it(make_cert(FAR_FRAMES - 3, self.ZEROS)))
                    self.refuses_link(make_cert(FAR_FRAMES - 2, self.ZEROS))


BELOW_0 = bytes([
    0xA9, 0xFF,             # 8000 LDA #$FF
    0x85, HI,               # 8002 STA HI
    0xA9, 0xFE,             # 8004 LDA #$FE
    0x85, LO,               # 8006 STA LO
])


class BelowZeroTests(TermCase):
    """A distance that starts at -2, so that the high byte goes from 255 to 0. Its
    table is one page further on: 0 for 255, and 256 for 0."""
    BOUND = 172             # 171 frames make 513, and it takes 514

    def setUp(self):
        self.rom = walk_program(BELOW_0, near=0xD0)     # BNE
        self.cert = make_cert(self.BOUND, self.ZEROS)
        joint = walk_joint()
        joint.sides[0].contracts[1] = walk_contract(at=len(BELOW_0))
        self.use(joint)
        for p in (BIT, UP_TO_2):
            joint.sets[p].add(255)
        joint.relations[MARKED].add((0, 255))
        joint.relations.append({(0, 255)})
        joint.terms[1] = (HI, [256 * ((v + 1) % 256) for v in range(256)])
        carried = self.add.row("store over")
        last = Row(**{**vars(carried), "name": "store last", "p": CARRY_1})
        last.twos = [(CELL_A, HI, len(joint.relations) - 1)]
        self.add.rows.append(last)
        self.main.row("near").p, self.main.row("far").p = NOT_ZERO, ZERO
        self.start()

    def start(self):
        """The rows that set the distance to -2."""
        first = self.main.row("entry")
        ram = {**first.ram, HI: exact(0), LO: exact(0)}
        below = {**ram, HI: exact(255)}

        def row(name, pc, cost, ram, **more):
            return Row(name, pc, first.g + cost, ram, ones=list(first.ones), **more)

        first.name = "set"
        self.main.rows[:0] = [
            row("entry", 0x8000, -2, ram),
            row("start high", 0x8002, -2, ram, a=exact(255)),
            row("low", 0x8004, 254, below),
            row("start low", 0x8006, 254, below, a=exact(254)),
        ]
        self.main.entry = row("entry", 0x8000, -2, ram)

    def test_accepted(self):
        self.accepts(self.run_it())
        self.refuses_link(make_cert(self.BOUND + 1, self.ZEROS))

    def test_price_too_high_by_one(self):
        for dear, name in (("low", "start high"), ("set", "start low")):
            with self.subTest(dear=dear):
                self.setUp()
                self.main.row(dear).g += 1
                self.refuses_row(0, 1, name, PLACE)
        self.setUp()
        self.add.row("store last").g += 1
        self.refuses_row(0, 0, "carry over", PLACE, 2)      # A = HI = 255, after 0 and 1

    def test_table_that_only_rises(self):
        # Then -2 is a long way ahead.
        self.joint.terms[1] = rising(HI, 256)
        self.refuses_row(0, 1, "start high", PLACE)

    def test_no_row_for_the_step_over_zero(self):
        self.add.rows.pop()
        self.refuses_row(0, 0, "carry over", PLACE, 2)


ADD_FRACTION = bytes([
    0x18,                   # 8060 CLC
    0xA5, FRACTION,         # 8061 LDA FRACTION
    0x65, STEP,             # 8063 ADC STEP
    0x85, FRACTION,         # 8065 STA FRACTION
    0xA5, LO,               # 8067 LDA LO
    0x69, 0x02,             # 8069 ADC #2
    0x85, LO,               # 806B STA LO
    0xA5, HI,               # 806D LDA HI
    0x69, 0x00,             # 806F ADC #0
    0x85, HI,               # 8071 STA HI
    0x60,                   # 8073 RTS
])
PARTS = (0x00, 0x40, 0x80)      # what STEP may be: 0, 1/4 or 1/2
FASTEST = 0x280                 # 2.5 pixels a frame, with 256 to a pixel
PART_UP, PART_OVER, BY_2, BY_2_OVER, BY_3, BY_3_OVER = range(5, 11)


def fraction_contract(g=700):
    """The routine: a carry from the fraction to LO and one from LO to HI."""
    clock = iter(range(8000, 0, -100))

    def row(name, pc, cost, fact=None, hi=BIT, **more):
        twos = [] if fact is None else [(CELL_A, *fact)]
        return Row(name, pc, cost, {DONE: exact(0), MARK: exact(0)}, s=0xF8, ones=[(HI, hi)], twos=twos,
                   enabled=TB_TRUE, **{"wait": next(clock), **more})

    half, page, after = 0x80, 256 * 256, g - FASTEST
    rows = [
        row("clear", 0x8060, g),
        row("part", 0x8061, g, p=CARRY_0),
        row("add part", 0x8063, g, (FRACTION, SAME), p=CARRY_0, cuts=[CELL_A, STEP]),
        row("keep part", 0x8065, g, (FRACTION, PART_UP), p=CARRY_0, cuts=[CELL_A, FRACTION]),
        row("keep part over", 0x8065, g, (FRACTION, PART_OVER), p=CARRY_1, cuts=[CELL_A, FRACTION]),
        row("low", 0x8067, g - half, p=CARRY_0),
        row("low, 1 more", 0x8067, g - half + 256, p=CARRY_1),
        row("add", 0x8069, g - half, (LO, SAME), p=CARRY_0, cuts=[CELL_A]),
        row("add, 1 more", 0x8069, g - half + 256, (LO, SAME), p=CARRY_1, cuts=[CELL_A]),
        row("keep", 0x806B, g - half, (LO, BY_2), p=CARRY_0, cuts=[CELL_A, LO]),
        row("keep over", 0x806B, g - half, (LO, BY_2_OVER), p=CARRY_1, cuts=[CELL_A, LO]),
        row("keep, 1 more", 0x806B, g - half + 256, (LO, BY_3), p=CARRY_0, cuts=[CELL_A, LO]),
        row("keep over, 1 more", 0x806B, g - half + 256, (LO, BY_3_OVER), p=CARRY_1, cuts=[CELL_A, LO]),
        row("high", 0x806D, after, p=CARRY_0),
        row("high over", 0x806D, after + page, p=CARRY_1),
        row("carry", 0x806F, after, (HI, SAME), p=CARRY_0, cuts=[CELL_A]),
        row("carry over", 0x806F, after + page, (HI, SAME), p=CARRY_1, cuts=[CELL_A, HI]),
        row("store", 0x8071, after, (HI, SAME), p=CARRY_0, cuts=[CELL_A, HI]),
        row("store over", 0x8071, after + page, (HI, NEXT), p=CARRY_0, cuts=[CELL_A, HI]),
    ]
    return Contract(row("entry", 0x8060, g, wait=8000), [FRACTION, LO, HI],
                    [row("exit", 0x8073, after, hi=UP_TO_2, wait=5000)], rows)


class FractionTests(TermCase):
    """A distance of three bytes, one of them a fraction: weights 1, 256 and 65536."""
    BOUND = 205             # 204 frames of 2.5 pixels make 510, and it takes 512
    ZEROS = (FRACTION, *TermCase.ZEROS)

    def setUp(self):
        self.rom = walk_program(add=ADD_FRACTION)
        self.cert = make_cert(self.BOUND, self.ZEROS)
        joint = walk_joint()
        self.main = walk_contract(1, FASTEST, back=0x8073)
        self.main.writes.append(FRACTION)
        self.add = fraction_contract()
        joint.sides[0].contracts = [self.add, self.main]
        joint.sets[UP_TO_3] = set(PARTS)
        lows = range(256)
        for steps in (PARTS, (2,), (3,)):
            joint.relations.append({(w + s, w) for w in lows for s in steps if w + s < 256})
            joint.relations.append({(w + s - 256, w) for w in lows for s in steps if w + s >= 256})
        joint.per = FASTEST
        joint.terms = [rising(FRACTION, 1), rising(LO, 256), rising(HI, 65536)]
        self.joint = joint

    def test_accepted(self):
        self.accepts(self.run_it())
        self.refuses_link(make_cert(self.BOUND + 1, self.ZEROS))

    def test_price_too_high_by_one(self):
        for dear, name, state in (
            ("low", "keep part", 64 + 2 * 64),      # A = 80 hex, FRACTION = 0
            ("low, 1 more", "keep part over", 0),
            ("high", "keep", 0),
            ("high over", "keep over", 0),
        ):
            with self.subTest(dear=dear):
                self.setUp()
                self.add.row(dear).g += 1
                self.refuses_row(0, 0, name, PLACE, state)

    def test_a_little_faster(self):
        # A step of 81 hex in the fraction is 1/256 of a pixel too much.
        self.joint.sets[UP_TO_3] = {*PARTS, 0x81}
        for r, over in ((PART_UP, False), (PART_OVER, True)):
            self.joint.relations[r] |= {
                ((w + 0x81) % 256, w) for w in range(256) if (w + 0x81 >= 256) == over}
        self.refuses_row(0, 0, "keep part", PLACE, 64 + 2 * 64 + 3)     # A = 81 hex, FRACTION = 0

    def test_without_the_fraction(self):
        # A price that doesn't see the fraction has to take every frame for 3 pixels.
        del self.joint.terms[0]
        self.refuses_row(0, 0, "keep part over", PLACE)


class HeaderTests(JointCase):
    def test_one_term_is_the_old_format(self):
        self.joint.terms = [rising(self.joint.cell, 1)]
        self.accepts(self.run_it())
        self.refuses_member(OUTSIDE, cert=make_cert(4))
        self.main.contracts[0].row("load 3").g += 1
        self.refuses_row(0, 0, "note 3", PLACE)

    def test_sixteen_terms(self):
        self.joint.terms = [rising(self.joint.cell, 1)] + [falling(0x700 + i, 5) for i in range(15)]
        self.refuses_member(OUTSIDE)                # nobody knows what the others are worth
        self.joint.terms = [rising(self.joint.cell, 1)] + [(0x700 + i, [5] * 256) for i in range(15)]
        self.accepts(self.run_it())
        self.joint.terms.append(rising(0x710, 0))   # one too many
        self.rejects(self.run_it(), BAD_HEADER)

    def test_format(self):
        self.joint.terms = [rising(self.joint.cell, 1)]
        data = pack_joint(self.joint)
        for number in (0, 4, 0x10002):
            with self.subTest(number=number):
                bad = data[:4] + struct.pack("<I", number) + data[8:]
                self.rejects(run_files(self.rom, self.cert, ("--joint", "f"), f=bad),
                             "unsupported certificate version")


if __name__ == "__main__":
    unittest.main()
