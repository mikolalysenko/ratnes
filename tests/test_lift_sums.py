"""Tests for files of books whose rows limit sums over bytes: format 3 of
`liftcheck ROM CERT --joint FILE`. docs/semantics-lift.md has the layout and the
rules ("A limit on a sum").

The programs are made up for these tests, and neither ever writes 1 to DONE. In the
first a count grows by 5 whenever one of two timers runs out, and it is the index of
a store. Only the sum of the count and what the timers may still add tells that the
store never reaches DONE. In the second one number of two bytes follows another one
and never passes it.
"""
import unittest

from tests.test_lift_book import CELL_A, CELL_X, IRQ_OFF, NOT_ZERO, ZERO, Row, exact
from tests.test_lift_joint import (
    CALL,
    DONE,
    PLACE,
    STACK,
    Contract,
    Joint,
    JointCase,
    Side,
    make_cert,
)
from tests.test_lift_terms import BAD_HEADER, CARRY_0, CARRY_1, INTERRUPT
from tests.test_liftcheck import TB_ANY, TB_FALSE, TB_TRUE, make_rom

EVER = 1000             # neither program meets the goal, so any bound will do
TICK = "contract tick closure"


class SumCase(JointCase):
    BOUND = EVER

    def accepts(self, result):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertTrue(result.stdout.startswith(f"accepted {self.BOUND} clock=from-power-on "), result.stdout)


T1, T2, COUNT = 0x10, 0x11, 0x12
SLOTS = 0x15            # up to 1F for a count of up to 10, and then comes DONE
MORE = 5                # what a timer adds to the count when it runs out
ANY_BYTE, NOTHING, UP_TO_10, UP_TO_3, NOT_0 = range(5)
SAME, PLUS = range(2)
ITSELF, WHILE_ON, FROM_1_TO_3, ZEROS = range(4)
HELD, HELD_SHORT, HELD_BY_X = range(3)


def timers_program(more=MORE):
    main = bytes([
        0xA9, 0x03,             # 8000 LDA #3
        0x85, T1,               # 8002 STA T1
        0xA9, 0x07,             # 8004 LDA #7
        0x85, T2,               # 8006 STA T2
        0xA9, 0x80,             # 8008 LDA #$80
        0x2C, 0x02, 0x20,       # 800A BIT $2002
        0x8D, 0x00, 0x20,       # 800D STA $2000
        0x4C, 0x10, 0x80,       # 8010 JMP $8010
    ])
    handler = bytes([
        0x20, 0x90, 0x80,       # 8040 JSR $8090
        0xA6, COUNT,            # 8043 LDX COUNT
        0x95, SLOTS,            # 8045 STA SLOTS,X
        0xA5, T1,               # 8047 LDA T1
        0xF0, 0x07,             # 8049 BEQ $8052
        0xC6, T1,               # 804B DEC T1
        0xD0, 0x03,             # 804D BNE $8052
        0x20, 0x80, 0x80,       # 804F JSR $8080
        0xA5, T2,               # 8052 LDA T2
        0xF0, 0x07,             # 8054 BEQ $805D
        0xC6, T2,               # 8056 DEC T2
        0xD0, 0x03,             # 8058 BNE $805D
        0x20, 0x80, 0x80,       # 805A JSR $8080
        0x40,                   # 805D RTI
    ]).ljust(0x40, b"\xEA") + bytes([
        0x18,                   # 8080 CLC
        0xA5, COUNT,            # 8081 LDA COUNT
        0x69, more,             # 8083 ADC #5
        0x85, COUNT,            # 8085 STA COUNT
        0x60,                   # 8087 RTS
    ]).ljust(0x10, b"\xEA") + bytes([
        0xA0, 0x00,             # 8090 LDY #0
        0x60,                   # 8092 RTS
    ])
    return make_rom(main, handler)


ON = {"enabled": TB_TRUE}


def add_contract(left):
    """The routine at 8080: from a sum of at most 5 to one of at most 10.
    It is called when the frame has at least that much time left."""
    def row(name, pc, most, used, fact=None, **more):
        twos = [] if fact is None else [(CELL_A, COUNT, fact)]
        return Row(name, pc, 0, {DONE: exact(0)}, s=0xF8, twos=twos, wait=left - used, caps=[(HELD, most)],
                   **ON, **more)

    return Contract(row("entry", 0x8080, 5, 0), [COUNT], [row("exit", 0x8087, 10, 400)], [
        row("clear", 0x8080, 5, 0),
        row("fetch", 0x8081, 5, 100, p=CARRY_0),
        row("add", 0x8083, 5, 200, SAME, p=CARRY_0, cuts=[CELL_A, COUNT]),
        row("keep", 0x8085, 5, 300, PLUS, cuts=[CELL_A, COUNT]),
    ])


def idle_contract():
    """The routine at 8090, which knows nothing about the sum and does not touch it."""
    def row(name, pc, wait, **more):
        return Row(name, pc, 0, {DONE: exact(0)}, s=0xF8, wait=wait, **ON, **more)

    return Contract(row("entry", 0x8090, 19000), [], [row("exit", 0x8092, 18000)], [row("begin", 0x8090, 19000)])


def timers_contract():
    def row(name, pc, most=10, ram=(), **more):
        return Row(name, pc, 0, {DONE: exact(0), **dict(ram)}, **{"caps": [(HELD, most)], **more})

    pushed = {0x1FB: IRQ_OFF, 0x1FC: exact(0x10), 0x1FD: exact(0x80)}

    def called(back):
        return {**pushed, 0x1F9: exact(back - 1 & 255), 0x1FA: exact(0x80)}

    def inner(name, pc, wait, most=10, ram=(), **more):
        return row(name, pc, most, {**pushed, **dict(ram)}, wait=wait, **{"s": 0xFA, **ON, **more})

    start = {T1: exact(0), T2: exact(0), COUNT: exact(0)}
    rows = [
        row("entry", 0x8000, 0, start),
        row("first", 0x8002, 0, start, a=exact(3)),
        row("then", 0x8004, 5, {**start, T1: exact(3)}),
        row("second", 0x8006, 5, {**start, T1: exact(3)}, a=exact(7)),
        row("on", 0x8008),
        row("ready", 0x800A, a=exact(0x80)),
        row("early", 0x800D, a=exact(0x80), vblank=TB_FALSE),
        row("late", 0x800D, a=exact(0x80), vblank=TB_TRUE),
        row("wait", 0x8010, inhibit=TB_ANY, **ON),
        row("due", 0x8010, inhibit=TB_ANY, pending=TB_TRUE, **ON),
        inner("begin", 0x8040, 20000),
        inner("idle", 0x8090, 19000, ram=called(0x8043), s=0xF8, call=3),
        inner("awake", 0x8092, 18000, ram=called(0x8043), s=0xF8),
        inner("index", 0x8043, 17000, cuts=[COUNT]),
        inner("fill", 0x8045, 16000, ones=[(CELL_X, UP_TO_10)], cuts=[CELL_X]),
        inner("look 1", 0x8047, 15000, cuts=[T1]),
        inner("off 1", 0x8049, 14000, p=ZERO),
        inner("on 1", 0x8049, 14000, p=NOT_ZERO, ones=[(T1, NOT_0)]),
        inner("down 1", 0x804B, 13000, ones=[(T1, NOT_0)], cuts=[T1]),
        inner("more 1", 0x804D, 12000, p=NOT_ZERO),
        inner("out 1", 0x804D, 12000, 5, p=ZERO),
        inner("jump 1", 0x804F, 11000, 5),
        inner("call 1", 0x8080, 10000, 5, called(0x8052), s=0xF8, call=2),
        inner("back 1", 0x8087, 9000, ram=called(0x8052), s=0xF8),
        inner("look 2", 0x8052, 8000, cuts=[T2]),
        inner("off 2", 0x8054, 7000, p=ZERO),
        inner("on 2", 0x8054, 7000, p=NOT_ZERO, ones=[(T2, NOT_0)]),
        inner("down 2", 0x8056, 6000, ones=[(T2, NOT_0)], cuts=[T2]),
        inner("more 2", 0x8058, 5000, p=NOT_ZERO),
        inner("out 2", 0x8058, 5000, 5, p=ZERO),
        inner("jump 2", 0x805A, 4000, 5),
        inner("call 2", 0x8080, 3000, 5, called(0x805D), s=0xF8, call=4),
        inner("back 2", 0x8087, 2000, ram=called(0x805D), s=0xF8),
        inner("return", 0x805D, 1000),
    ]
    writes = [T1, T2, COUNT, 0x1F9, 0x1FA, *STACK, *range(SLOTS, SLOTS + 11)]
    return Contract(row("entry", 0x8000, 0, start), writes, [], rows)


def timers_joint():
    return Joint(
        [Side([timers_contract(), add_contract(10000), idle_contract(), add_contract(3000)], {DONE})],
        sets=[set(range(256)), {0}, set(range(11)), {0, 1, 2, 3}, set(range(1, 256))],
        relations=[{(v, v) for v in range(256)}, {(v + MORE, v) for v in range(256 - MORE)}],
        kinds={DONE: NOTHING}, pairs=[], per=0, terms=[], bonds=[(0, [0], [])],
        weights=[list(range(256)), [0] + [MORE] * 255, [0] + [MORE] * 3 + [0] * 252, [0] * 256],
        sums=[
            [(COUNT, ITSELF), (T1, WHILE_ON), (T2, WHILE_ON)],
            [(COUNT, ITSELF), (T1, FROM_1_TO_3), (T2, WHILE_ON)],
            [(CELL_X, ITSELF), (T1, WHILE_ON), (T2, WHILE_ON)],
        ],
    )


class TimerTests(SumCase):
    ZEROS = (T1, T2, COUNT, DONE)

    def setUp(self):
        self.rom = timers_program()
        self.cert = make_cert(EVER, self.ZEROS)
        self.use()

    def use(self):
        self.joint = timers_joint()
        self.main, self.add, self.idle, _ = self.joint.sides[0].contracts

    def test_accepted(self):
        self.accepts(self.run_it())

    def test_store_needs_the_limit(self):
        # Without it a count of 1 is too much for the next row's limit.
        self.main.row("index").caps = []
        self.refuses_row(0, 0, "index", PLACE, 1)
        # With one that is too high the count may be 11, and the store hits DONE.
        self.use()
        for r in self.main.rows[self.main.at("on"):self.main.at("fill") + 1]:
            r.caps = [(HELD, 11)]
        self.refuses_row(0, 0, "index", PLACE, 11)

    def test_limit_too_low_by_one(self):
        for contract, low, name, what, state in (
            (0, "then", "first", PLACE, 0),
            (0, "on", "second", PLACE, 0),
            (0, "due", "late", PLACE, 0),
            (0, "begin", "due", INTERRUPT, 0),
            (0, "awake", "idle", CALL, 0),
            (0, "out 1", "down 1", PLACE, 0),       # T1 = 1
            (0, "more 1", "down 1", PLACE, 1),      # T1 = 2
            (0, "back 1", "call 1", CALL, 0),
            (1, "keep", "add", PLACE, 0),
        ):
            with self.subTest(low=low):
                self.use()
                k = self.joint.sides[0].contracts[contract]
                q, most = k.row(low).caps[0]
                k.row(low).caps = [(q, most - 1)]
                self.refuses_row(0, contract, name, what, state)
        self.use()
        self.add.exits[0].caps = [(HELD, 9)]
        self.refuses_row(0, 1, "keep", PLACE)
        self.use()
        self.add.entry.caps = self.add.row("clear").caps = [(HELD, 4)]
        self.refuses_row(0, 0, "call 1", CALL)

    def test_routine_adds_more(self):
        self.rom = timers_program(MORE + 1)
        self.joint.relations[PLUS] = {(v + MORE + 1, v) for v in range(255 - MORE)}
        self.refuses_row(0, 1, "keep", PLACE)

    def test_limit_across_a_call(self):
        # The routine that does not touch the bytes leaves the caller its limit.
        self.assertEqual(self.idle.exits[0].caps, [])
        self.idle.writes = [COUNT]
        self.refuses_row(0, 0, "idle", CALL)
        # What the other one says at its exit is all there is.
        self.use()
        self.add.exits[0].caps = []
        self.refuses_row(0, 0, "call 1", CALL)

    def test_limit_across_a_tick(self):
        self.main.row("wait").caps = []
        self.refuses_row(0, 0, "wait", TICK)

    def test_no_split_of_the_timer(self):
        # Then nothing tells whether the timer has run out.
        self.main.row("down 1").cuts = []
        self.refuses_row(0, 0, "down 1", PLACE)

    def test_timer_that_was_off(self):
        # It would go on with 255 and add 5 that the limit doesn't have.
        self.main.row("on 1").ones = self.main.row("down 1").ones = []
        self.refuses_row(0, 0, "down 1", PLACE, 0)

    def test_no_split_of_the_count(self):
        # The old count may then be 0, and the new one more than 5.
        self.add.row("keep").cuts = [CELL_A]
        self.refuses_row(0, 1, "keep", PLACE, 6)

    def test_limit_drops_states(self):
        # At the addition the count is at most 5, so the sum can't carry.
        self.accepts(self.run_it())
        self.add.row("add").caps = []
        self.refuses_row(0, 1, "add", PLACE)

    def test_other_table(self):
        # A table that counts T1 only from 1 to 3 says as much if T1 is at most 3.
        # The tables change while nothing is written.
        for r in (self.main.row("wait"), self.main.row("due")):
            r.caps = [(HELD_SHORT, 10)]
        self.refuses_row(0, 0, "due", INTERRUPT)
        self.joint.kinds[T1] = UP_TO_3
        self.refuses_table(T1)
        self.joint.sides[0].cells.add(T1)
        self.accepts(self.run_it())

    def test_place_of_a_term(self):
        # Terms are compared by their place in the sum.
        self.joint.sums.append([self.joint.sums[HELD][i] for i in (1, 0, 2)])
        self.main.row("wait").caps = self.main.row("due").caps = [(3, 10)]
        self.refuses_row(0, 0, "early", PLACE)
        # One that is missing needs a table of zeros. Then its part is lost.
        self.use()
        self.joint.sums.append(self.joint.sums[HELD][:2])
        self.main.row("due").caps = [(3, 10)]
        self.refuses_row(0, 0, "late", PLACE)
        self.joint.sums[3] = [*self.joint.sums[HELD][:2], (T2, ZEROS)]
        self.refuses_row(0, 0, "due", INTERRUPT)
        self.main.row("due").caps = [(HELD, 10), (3, 10)]
        self.accepts(self.run_it())

    def test_register_in_a_sum(self):
        # The load copies the count, and the split makes both exact.
        self.main.row("fill").caps = [(HELD_BY_X, 10)]
        self.main.row("fill").ones = []
        self.refuses_row(0, 0, "fill", PLACE)       # the sum of X doesn't tell the count's
        self.main.row("fill").caps = [(HELD, 10), (HELD_BY_X, 10)]
        self.accepts(self.run_it())
        self.main.row("fill").caps = [(HELD, 10), (HELD_BY_X, 9)]
        self.refuses_row(0, 0, "index", PLACE)

    def test_load_copies_a_term(self):
        # Without the split the load still puts into X what the count was.
        self.main.row("index").cuts = []
        self.main.row("index").ones = [(COUNT, UP_TO_10)]
        self.main.row("fill").caps = [(HELD, 10), (HELD_BY_X, 10)]
        self.refuses_row(0, 0, "awake", PLACE)
        self.main.row("awake").cuts = [COUNT]
        self.accepts(self.run_it())
        self.main.row("fill").caps = [(HELD, 10), (HELD_BY_X, 9)]
        self.refuses_row(0, 0, "index", PLACE)

    def test_limit_falls_at_a_branch(self):
        # A table that counts T1 even when it is off allows 5 more. The branch
        # that is taken knows that T1 is off, and takes the 5 back.
        self.joint.weights.append([MORE] * 256)
        self.joint.sums.append([(COUNT, ITSELF), (T1, len(self.joint.weights) - 1), (T2, WHILE_ON)])
        off = self.main.row("off 1")
        off.caps, off.ones = [(3, 10 + MORE)], [(T1, NOTHING)]
        self.accepts(self.run_it())
        off.caps = [(3, 11 + MORE)]
        self.refuses_row(0, 0, "off 1", PLACE)
        off.caps, off.ones = [(3, 10 + MORE)], []
        self.refuses_row(0, 0, "off 1", PLACE)

    def test_interrupt_pushes_on_a_term(self):
        self.joint.sums[HELD].append((0x1FB, ITSELF))
        self.refuses_row(0, 0, "due", INTERRUPT)

    def test_entry(self):
        # The member has to be within the limit of the entry.
        self.refuses_member("entry of a book", cert=make_cert(EVER, (T1, T2, DONE)))

    def test_sum_that_is_not_there(self):
        self.main.row("due").caps = [(7, 0xFFFFFFFF)]
        self.refuses_row(0, 0, "late", PLACE)

    def test_header(self):
        self.joint.sums.append([(COUNT, ZEROS)] * 16)
        self.accepts(self.run_it())
        self.joint.sums.append([(COUNT, ZEROS)] * 17)
        self.rejects(self.run_it(), BAD_HEADER)


HELD_BY_A = 3


def register_program():
    """The same program, but the routine at 8080 counts in X."""
    rom = bytearray(timers_program())
    code = bytes([
        0xA5, COUNT,            # 8080 LDA COUNT
        0xAA,                   # 8082 TAX
        0xE8, 0xE8, 0xE8,       # 8083 INX, five times
        0xE8, 0xE8,
        0x8A,                   # 8088 TXA
        0x85, COUNT,            # 8089 STA COUNT
        0x60,                   # 808B RTS
    ])
    old = bytes([0x18, 0xA5, COUNT, 0x69, MORE, 0x85, COUNT, 0x60])
    at = rom.index(old)
    rom[at:at + len(code)] = code
    return bytes(rom)


def register_contract(left):
    def row(name, pc, q, most, used, **more):
        return Row(name, pc, 0, {DONE: exact(0)}, s=0xF8, wait=left - used, caps=[(q, most)], **ON, **more)

    return Contract(row("entry", 0x8080, HELD, 5, 0), [COUNT], [row("exit", 0x808B, HELD, 10, 400)], [
        row("load", 0x8080, HELD, 5, 0),
        row("move", 0x8082, HELD_BY_A, 5, 20),
        *(row(f"up {i}", 0x8083 + i, HELD_BY_X, 5 + i, 40 + 20 * i, cuts=[CELL_X]) for i in range(5)),
        row("back", 0x8088, HELD_BY_X, 10, 200),
        row("store", 0x8089, HELD_BY_A, 10, 220),
    ])


class RegisterTests(SumCase):
    """A term goes from the count to A and X, grows there, and goes back."""

    def setUp(self):
        self.rom = register_program()
        self.cert = make_cert(EVER, (T1, T2, COUNT, DONE))
        self.use()

    def use(self):
        self.joint = timers_joint()
        self.joint.sums.append([(CELL_A, ITSELF), (T1, WHILE_ON), (T2, WHILE_ON)])
        contracts = self.joint.sides[0].contracts
        contracts[1], contracts[3] = register_contract(10000), register_contract(3000)
        self.main, self.add = contracts[:2]
        for name in ("back 1", "back 2"):
            self.main.row(name).pc = 0x808B

    def test_accepted(self):
        # Only the rows that count are split.
        self.assertEqual([r.name for r in self.add.rows if r.cuts], [f"up {i}" for i in range(5)])
        self.accepts(self.run_it())

    def test_limit_too_low_by_one(self):
        for low, name in (
            ("move", "load"), ("up 0", "move"), ("up 1", "up 0"), ("back", "up 4"), ("store", "back"),
        ):
            with self.subTest(low=low):
                self.use()
                (q, most), = self.add.row(low).caps
                self.add.row(low).caps = [(q, most - 1)]
                self.refuses_row(0, 1, name, PLACE)
        self.use()
        self.add.exits[0].caps = [(HELD, 9)]
        self.refuses_row(0, 1, "store", PLACE)

    def test_wrong_register(self):
        # After the load A has the count, and X has anything.
        self.add.row("move").caps = [(HELD_BY_X, 5)]
        self.refuses_row(0, 1, "load", PLACE)
        # After the store the count has what A had, not X.
        self.use()
        self.add.row("store").caps = [(HELD_BY_X, 10)]
        self.refuses_row(0, 1, "store", PLACE)

    def test_count_without_a_split(self):
        self.add.row("up 2").cuts = []
        self.refuses_row(0, 1, "up 2", PLACE)

    def test_shifted_table(self):
        # The limit can stay and the table move instead.
        less = len(self.joint.weights)
        self.joint.weights.append([0] + list(range(255)))
        self.joint.sums.append([(CELL_X, less), (T1, WHILE_ON), (T2, WHILE_ON)])
        self.add.row("up 1").caps = [(4, 5)]
        self.accepts(self.run_it())
        self.add.row("up 1").caps = [(4, 4)]
        self.refuses_row(0, 1, "up 0", PLACE)


LL, LH, FL, FH = 0x10, 0x11, 0x12, 0x13     # the leader and the follower
FAR = 2                 # they stop when the leader's high byte is there
UP_TO_2, BIT = 2, 3
SAME, UP, OVER, NEXT = range(4)
LOW, HIGH, LOW_LEFT, HIGH_LEFT = range(4)
IN_ORDER = 65535


def order_program(step=2):
    main = bytes([
        0xA9, 0x80,             # 8000 LDA #$80
        0x2C, 0x02, 0x20,       # 8002 BIT $2002
        0x8D, 0x00, 0x20,       # 8005 STA $2000
        0x4C, 0x08, 0x80,       # 8008 JMP $8008
    ])
    handler = bytes([
        0xA5, LH,               # 8040 LDA LH
        0xC9, FAR,              # 8042 CMP #2
        0xB0, 0x24,             # 8044 BCS $806A
        0x18,                   # 8046 CLC
        0xA5, LL,               # 8047 LDA LL
        0x69, 0x02,             # 8049 ADC #2
        0x85, LL,               # 804B STA LL
        0xA5, LH,               # 804D LDA LH
        0x69, 0x00,             # 804F ADC #0
        0x85, LH,               # 8051 STA LH
        0x18,                   # 8053 CLC
        0xA5, FL,               # 8054 LDA FL
        0x69, step,             # 8056 ADC #2
        0x85, FL,               # 8058 STA FL
        0xA5, FH,               # 805A LDA FH
        0x69, 0x00,             # 805C ADC #0
        0x85, FH,               # 805E STA FH
        0xA5, LH,               # 8060 LDA LH
        0xC5, FH,               # 8062 CMP FH
        0xB0, 0x04,             # 8064 BCS $806A
        0xA9, 0x01,             # 8066 LDA #1
        0x85, DONE,             # 8068 STA DONE
        0x40,                   # 806A RTI
    ])
    return make_rom(main, handler)


def order_contract():
    clock = iter(range(20000, 0, -500))

    def row(name, pc, change=0, ram=(), **more):
        return Row(name, pc, 0, {DONE: exact(0), **dict(ram)}, caps=[(0, IN_ORDER + change)], **more)

    pushed = {0x1FB: IRQ_OFF, 0x1FC: exact(0x08), 0x1FD: exact(0x80)}

    def inner(name, pc, change=0, fact=None, **more):
        twos = [] if fact is None else [(CELL_A, *fact)]
        return row(name, pc, change, pushed, s=0xFA, wait=next(clock), twos=twos, **ON, **more)

    near = {"ones": [(LH, BIT)]}
    rows = [
        row("entry", 0x8000),
        row("clear", 0x8002, a=exact(0x80)),
        row("early", 0x8005, a=exact(0x80), vblank=TB_FALSE),
        row("late", 0x8005, a=exact(0x80), vblank=TB_TRUE),
        row("wait", 0x8008, inhibit=TB_ANY, **ON),
        row("due", 0x8008, inhibit=TB_ANY, pending=TB_TRUE, **ON),
        inner("begin", 0x8040),
        inner("far?", 0x8042, fact=(LH, SAME), cuts=[LH, CELL_A]),
        inner("far", 0x8044, p=CARRY_1),
        inner("near", 0x8044, p=CARRY_0, **near),
        inner("lead", 0x8046, **near),
        inner("lead low", 0x8047, p=CARRY_0, **near),
        inner("lead add", 0x8049, fact=(LL, SAME), p=CARRY_0, cuts=[CELL_A], **near),
        inner("lead keep", 0x804B, fact=(LL, UP), p=CARRY_0, cuts=[CELL_A, LL], **near),
        inner("lead over", 0x804B, fact=(LL, OVER), p=CARRY_1, cuts=[CELL_A, LL], **near),
        inner("lead high", 0x804D, -2, p=CARRY_0, **near),
        inner("lead high over", 0x804D, 254, p=CARRY_1, **near),
        inner("lead same", 0x804F, -2, (LH, SAME), p=CARRY_0, cuts=[LH, CELL_A], **near),
        inner("lead next", 0x804F, 254, (LH, SAME), p=CARRY_1, cuts=[LH, CELL_A], **near),
        inner("lead store", 0x8051, -2, (LH, SAME), cuts=[CELL_A, LH], **near),
        inner("lead store next", 0x8051, 254, (LH, NEXT), cuts=[CELL_A, LH], **near),
        inner("follow", 0x8053, -2),
        inner("follow low", 0x8054, -2, p=CARRY_0),
        inner("follow add", 0x8056, -2, (FL, SAME), p=CARRY_0, cuts=[CELL_A]),
        inner("follow keep", 0x8058, -2, (FL, UP), p=CARRY_0, cuts=[CELL_A, FL]),
        inner("follow over", 0x8058, -2, (FL, OVER), p=CARRY_1, cuts=[CELL_A, FL]),
        inner("follow high", 0x805A, p=CARRY_0),
        inner("follow high over", 0x805A, -256, p=CARRY_1),
        inner("follow same", 0x805C, 0, (FH, SAME), p=CARRY_0, cuts=[FH, CELL_A]),
        inner("follow next", 0x805C, -256, (FH, SAME), p=CARRY_1, cuts=[FH, CELL_A]),
        inner("follow store", 0x805E, 0, (FH, SAME), cuts=[CELL_A, FH]),
        inner("follow store next", 0x805E, -256, (FH, NEXT), cuts=[CELL_A, FH]),
        inner("compare", 0x8060),
        inner("passed?", 0x8062, fact=(LH, SAME), cuts=[LH, CELL_A, FH]),
        inner("not passed", 0x8064, p=CARRY_1),
        inner("return", 0x806A),
    ]
    return Contract(row("entry", 0x8000), [LL, LH, FL, FH, *STACK], [], rows)


def order_joint():
    lows = range(256)
    return Joint(
        [Side([order_contract()], {LH, DONE})],
        sets=[set(lows), {0}, {0, 1, 2}, {0, 1}],
        relations=[
            {(v, v) for v in lows},
            {(v + 2, v) for v in range(254)},
            {(v - 254, v) for v in (254, 255)},
            {(v + 1, v) for v in range(255)},
        ],
        kinds={LH: UP_TO_2, DONE: NOTHING}, pairs=[], per=0, terms=[], bonds=[(0, [0], [])],
        weights=[list(lows), [256 * v for v in lows], [255 - v for v in lows], [256 * (255 - v) for v in lows]],
        sums=[[(FL, LOW), (FH, HIGH), (LL, LOW_LEFT), (LH, HIGH_LEFT)]],
    )


class OrderTests(SumCase):
    """(FH, FL) <= (LH, LL), for as long as the program runs."""

    def setUp(self):
        self.rom = order_program()
        self.cert = make_cert(EVER, (LL, LH, FL, FH, DONE))
        self.use()

    def use(self):
        self.joint = order_joint()
        self.main, = self.joint.sides[0].contracts

    def test_accepted(self):
        self.accepts(self.run_it())

    def test_follower_is_faster(self):
        self.rom = order_program(3)
        self.joint.relations[UP] |= {(v + 3, v) for v in range(253)}
        self.joint.relations[OVER] |= {(v - 253, v) for v in (253, 254, 255)}
        self.refuses_row(0, 0, "follow keep", PLACE, 1)

    def test_limit_too_low_by_one(self):
        for low, name in (
            ("lead high", "lead keep"), ("lead high over", "lead over"), ("follow high", "follow keep"),
            ("follow high over", "follow over"), ("compare", "follow store"),
        ):
            with self.subTest(low=low):
                self.use()
                self.main.row(low).caps = [(0, self.main.row(low).caps[0][1] - 1)]
                self.refuses_row(0, 0, name, PLACE, 0)

    def test_limit_too_high_by_one(self):
        # 65536 would allow the follower to be 1 ahead: 100 against FF.
        self.main.row("compare").caps = self.main.row("passed?").caps = [(0, IN_ORDER + 1)]
        self.main.row("not passed").caps = self.main.row("return").caps = []
        self.refuses_row(0, 0, "passed?", PLACE, 1)


if __name__ == "__main__":
    unittest.main()
