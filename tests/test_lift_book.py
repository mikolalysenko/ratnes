"""Tests for `liftcheck ROM CERT --book FILE`: contracts beside a v3 certificate.

A book says what pieces of the program do, row by row, and what they cost. A
member of the certificate may then go on through a contract of the book, instead
of being followed instruction by instruction. docs/semantics-lift.md has the
layout of the file.

The program below is made up for these tests. It runs a counted loop, calls a
routine that stores a number of frames, turns interrupts on and waits. The
interrupt handler counts the number down and sets the goal byte at zero. The
bound comes from the price of the rows alone: a row costs its own part plus the
frames that are left, a frame may add `per`, and nothing else may add anything.

Every refusal is checked down to the contract, the row and the reason that
liftcheck prints. Reasons (`typed_line.fault`): 0 the entry or a call, 1 the goal
or an interrupt that no contract may meet, 2 the end of a frame, 3 the interrupt,
4 + i the instruction, in state i of the row's split.
"""
import os
import struct
import subprocess
import tempfile
import unittest
from dataclasses import dataclass, field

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
    pack_cert,
)

LEFT = 0x10             # the frames that are left, which is also the price byte
TURN = 0x11             # the loop leaves its count here
COPY = 0x12             # the routine writes it, and nobody reads it
DONE = 0x20             # the goal: this byte is 1
GOALS = [(DONE, 1, 0xFF)]
MOVED = 0x30            # a value that only goes from place to place
KEPT = 0x231
CELL_A, CELL_X, CELL_Y = 2048, 2049, 2050

UNKNOWN = (0, 0)
IRQ_OFF = (0x04, 0x04)  # of the flags, only I is known, and it is set
NOT_ZERO = (0x04, 0x06)
ZERO = (0x06, 0x06)

# The numbers of the sets and of the one relation.
ANY_BYTE, UP_TO_3, FROM_1_TO_3, ONE_OR_TWO = range(4)
SAME = 0

UNCOVERED = "abstract successor not covered by witness targets (condition 2)"


def program(frames):
    # Reading $2002 clears the vertical blank flag, and bit 7 of $2000 turns its
    # interrupt on: https://www.nesdev.org/wiki/PPU_registers
    main = bytes.fromhex(
        "a203"          # 8000 LDX #3
        "8611"          # 8002 STX TURN     the loop
        "ca"            # 8004 DEX
        "d0fb"          # 8005 BNE $8002
        "202080"        # 8007 JSR $8020
        "a980"          # 800A LDA #$80
        "2c0220"        # 800C BIT $2002
        "8d0020"        # 800F STA $2000
        "4c1280"        # 8012 JMP $8012
    )
    routine = bytes([
        0xA9, frames,   # 8020 LDA #frames
        0x85, LEFT,     # 8022 STA LEFT
        0x85, COPY,     # 8024 STA COPY
        0x60,           # 8026 RTS
    ])
    handler = bytes.fromhex(
        "c610"          # 8040 DEC LEFT
        "d004"          # 8042 BNE $8048
        "a901"          # 8044 LDA #1
        "8520"          # 8046 STA DONE
        "40"            # 8048 RTI
    )
    return make_rom(main.ljust(0x20, b"\xEA") + routine, handler)


def exact(v):
    return (v, 0xFF)


@dataclass
class Row:
    """A state with its facts and its part of the price. A byte is (value, mask),
    and a byte of RAM that ram does not name is unknown."""
    name: str
    pc: int
    g: int
    ram: dict
    s: int = 0xFD
    p: tuple = IRQ_OFF
    a: tuple = UNKNOWN
    y: tuple = UNKNOWN
    enabled: int = TB_FALSE
    vblank: int = TB_ANY
    pending: int = TB_FALSE
    inhibit: int = TB_FALSE
    wait: int = 0           # cycles until the frame can end
    ones: list = field(default_factory=list)
    twos: list = field(default_factory=list)
    call: int = 0           # 1 + the number of the contract that it goes on through
    cuts: list = field(default_factory=list)
    strobe: int = TB_FALSE
    caps: list = field(default_factory=list)    # only in files with sums: sum, limit


@dataclass
class Contract:
    entry: Row
    writes: list
    exits: list
    rows: list

    def at(self, name):
        return [r.name for r in self.rows].index(name)

    def row(self, name):
        return self.rows[self.at(name)]


@dataclass
class Book:
    per: int                # what a frame may add to the price
    contracts: list
    cell: int = LEFT
    sets: list = field(default_factory=lambda: [
        set(range(256)), {0, 1, 2, 3}, {1, 2, 3}, {1, 2},
    ])
    relations: list = field(default_factory=lambda: [{(v, v) for v in range(256)}])
    kinds: dict = field(default_factory=lambda: {TURN: UP_TO_3})
    pairs: list = field(default_factory=list)
    links: list = field(default_factory=lambda: [(0, 0, [1])])  # member, contract, destinations


def pack_flags(on, count):
    out = bytearray(count // 8)
    for i in on:
        out[i // 8] |= 1 << (i % 8)
    return bytes(out)


def pack_ones(ones):
    return struct.pack("<H", len(ones)) + b"".join(struct.pack("<HI", *u) for u in ones)


def pack_twos(twos):
    return struct.pack("<H", len(twos)) + b"".join(struct.pack("<HHI", *f) for f in twos)


def pack_row(r, before, summed=False):
    """before is the RAM of the row that this one is told from."""
    caps = struct.pack("<H", len(r.caps)) + b"".join(struct.pack("<II", *k) for k in r.caps)
    changes = [(c, *r.ram.get(c, UNKNOWN)) for c in sorted(r.ram.keys() | before.keys())
               if r.ram.get(c, UNKNOWN) != before.get(c, UNKNOWN)]
    return b"".join([
        struct.pack("<10B", *r.a, *UNKNOWN, *r.y, *exact(r.s), *r.p),
        struct.pack("<HB", r.pc, 1),
        struct.pack("<5B", r.enabled, r.vblank, r.pending, r.inhibit, r.strobe),
        struct.pack("<4BBI", *UNKNOWN, *UNKNOWN, TB_FALSE, r.wait),
        struct.pack("<H", len(changes)), *(struct.pack("<HBB", *c) for c in changes),
        struct.pack("<I", r.g), pack_ones(r.ones), pack_twos(r.twos), caps if summed else b"",
    ])


def pack_parts(b):
    """The bytes of a book, part by part."""
    parts = {"header": struct.pack("<4sIHI", b"RLTB", 1, b.cell, b.per)}
    parts["sets"] = struct.pack("<I", len(b.sets)) + b"".join(pack_flags(s, 256) for s in b.sets)
    parts["relations"] = struct.pack("<I", len(b.relations)) + b"".join(
        pack_flags([v * 256 + w for v, w in r], 65536) for r in b.relations)
    parts["kinds"] = struct.pack("<2048I", *(b.kinds.get(c, ANY_BYTE) for c in range(2048)))
    parts["pairs"] = pack_twos(b.pairs)
    out, before = struct.pack("<I", len(b.contracts)), {}
    for k in b.contracts:
        out += pack_row(k.entry, before)
        before = k.entry.ram
        out += struct.pack("<H", len(k.writes)) + b"".join(struct.pack("<H", c) for c in k.writes)
        out += struct.pack("<H", len(k.exits)) + b"".join(pack_row(r, before) for r in k.exits)
    parts["contracts"] = out
    parts["links"] = struct.pack("<I", len(b.links)) + b"".join(
        struct.pack("<IIH", m, k, len(to)) + b"".join(struct.pack("<I", j) for j in to)
        for m, k, to in b.links)
    out = b""
    for k in b.contracts:
        out += struct.pack("<I", len(k.rows))
        before = k.entry.ram
        for r in k.rows:
            out += pack_row(r, before) + struct.pack("<IB", r.call, len(r.cuts))
            out += b"".join(struct.pack("<H", c) for c in r.cuts)
            before = r.ram
    parts["rows"] = out
    return parts


def pack_book(b):
    return b"".join(pack_parts(b).values())


def routine_contract(frames):
    """$8020: the frames go from the row's own part of the price into LEFT."""
    before = {LEFT: exact(0), DONE: exact(0), 0x1FC: exact(0x09), 0x1FD: exact(0x80)}
    after = {**before, LEFT: exact(frames)}
    much, little = frames + 1, 1

    def entry():
        return Row("entry", 0x8020, much, dict(before), s=0xFB)

    return Contract(entry(), [LEFT, COPY], [Row("exit", 0x800A, little, dict(after))], [
        entry(),
        Row("store", 0x8022, much, dict(before), s=0xFB, a=exact(frames)),
        Row("copy", 0x8024, little, dict(after), s=0xFB),
        Row("return", 0x8026, little, dict(after), s=0xFB),
    ])


def main_contract(frames, per):
    """$8000 up to the store that sets the goal byte."""
    def row(name, pc, left, seen, ram=(), **more):
        # The price, LEFT and g together, has gone up by per for each frame seen.
        g = frames + 5 + per * seen - left
        return Row(name, pc, g, {LEFT: exact(left), DONE: exact(0), **dict(ram)}, **more)

    turning = [(CELL_X, FROM_1_TO_3)]
    pushed = {0x1FC: exact(0x09), 0x1FD: exact(0x80)}
    rows = [
        row("entry", 0x8000, 0, 0),
        row("loop", 0x8002, 0, 0, ones=turning),        # one row for every turn
        row("count", 0x8004, 0, 0, ones=turning, twos=[(CELL_X, TURN, SAME)], cuts=[CELL_X]),
        row("again", 0x8005, 0, 0, p=NOT_ZERO, ones=[(CELL_X, ONE_OR_TWO)]),
        row("leave", 0x8005, 0, 0, p=ZERO),
        row("jump", 0x8007, 0, 0),
        row("call", 0x8020, 0, 0, pushed, s=0xFB, call=2),
        row("back", 0x800A, frames, 0),
        row("clear", 0x800C, frames, 0, a=exact(0x80)),
        row("early", 0x800F, frames, 0, a=exact(0x80), vblank=TB_FALSE),
        row("late", 0x800F, frames, 1, a=exact(0x80), vblank=TB_TRUE),
    ]
    on = {"enabled": TB_TRUE}
    inside = {"s": 0xFA, **on}
    pushed = {0x1FB: IRQ_OFF, 0x1FC: exact(0x12), 0x1FD: exact(0x80)}
    for left in range(frames, 0, -1):
        seen = frames - left
        rows += [
            row(f"wait {left}", 0x8012, left, seen, inhibit=TB_ANY, **on),
            row(f"due {left}", 0x8012, left, seen + 1, inhibit=TB_ANY, pending=TB_TRUE, **on),
            row(f"enter {left}", 0x8040, left, seen + 1, pushed, wait=20000, **inside),
            row(f"test {left}", 0x8042, left - 1, seen + 1, pushed, wait=19000,
                p=NOT_ZERO if left > 1 else ZERO, **inside),
        ]
        if left > 1:
            rows.append(row(f"resume {left}", 0x8048, left - 1, seen + 1, pushed, wait=18000, **inside))
    rows += [
        row("last", 0x8044, 0, frames, pushed, wait=18000, **inside),
        row("finish", 0x8046, 0, frames, pushed, wait=17000, a=exact(1), **inside),
    ]
    end = row("exit", 0x8048, 0, frames, {DONE: exact(1)}, **inside)
    writes = [LEFT, TURN, COPY, DONE, 0x1FB, 0x1FC, 0x1FD]
    return Contract(row("entry", 0x8000, 0, 0), writes, [end], rows)


# RAM answers at three more addresses: https://www.nesdev.org/wiki/CPU_memory_map
MOVES = bytes.fromhex(
    "a530"          # 8060 LDA MOVED
    "aa"            # 8062 TAX
    "8e310a"        # 8063 STX KEPT     by its second address
    "a002"          # 8066 LDY #2
    "992f02"        # 8068 STA KEPT - 2,Y
    "ac3102"        # 806B LDY KEPT
    "98"            # 806E TYA
    "8530"          # 806F STA MOVED
    "60"            # 8071 RTS
)


def with_moves(rom):
    at = 16 + 0x60
    return rom[:at] + MOVES + rom[at + len(MOVES):]


def moves_contract():
    """$8060 to $8071. No row knows the value, only what holds of it."""
    waits = iter(range(1000, 0, -10))

    def row(name, pc, cells, same=(), **more):
        return Row(name, pc, 5, {LEFT: exact(0), DONE: exact(0)}, wait=next(waits),
                   ones=[(c, FROM_1_TO_3) for c in sorted(cells)], twos=[(*f, SAME) for f in same], **more)

    rows = [
        row("load", 0x8060, [MOVED]),
        row("transfer", 0x8062, [CELL_A, MOVED], [(CELL_A, MOVED)]),
        row("store", 0x8063, [CELL_A, CELL_X], [(CELL_X, MOVED)]),
        row("index", 0x8066, [CELL_A, KEPT], [(KEPT, MOVED)]),
        row("indexed", 0x8068, [CELL_A, KEPT], y=exact(2)),
        row("reload", 0x806B, [KEPT]),
        row("to a", 0x806E, [CELL_Y], [(CELL_Y, KEPT)]),
        row("last", 0x806F, [CELL_A], [(CELL_A, KEPT)]),
    ]
    end = row("exit", 0x8071, [MOVED], [(MOVED, KEPT)])
    entry = Row(**{**vars(rows[0]), "name": "entry"})
    return Contract(entry, [MOVED, KEPT], [end], rows)


def say(row, cell, allowed):
    """One more fact of the row, at its place in the order of the cells."""
    row.ones = sorted([*row.ones, (cell, allowed)], key=lambda u: u[0])


def make_book(frames=3, per=1):
    return Book(per, [main_contract(frames, per), routine_contract(frames)])


def make_cert(bound, zeros=(LEFT, TURN, DONE)):
    """Power-on, then what the exit goes to: any state at all, once the clock runs."""
    members = [
        power_on_member(bound, zeros, [1]),
        member_rec(h=0, kind=KIND_ZERO, started=TB_TRUE, aux0=0, aux1=0),
        all_states_member(),
    ]
    return pack_cert_v3(bound, GOALS, members, [pot_v3() for _ in members])


def run_book(rom, cert, book=None, args=(), rom_name="rom.nes"):
    with tempfile.TemporaryDirectory() as td:
        for name, data in ((rom_name, rom), ("cert.rlft", cert), ("book.rltb", book)):
            if data is not None:
                with open(os.path.join(td, name), "wb") as f:
                    f.write(data)
        cmd = [os.path.abspath(LIFTCHECK), rom_name, "cert.rlft"]
        if book is not None:
            cmd += ["--book", "book.rltb"]
        return subprocess.run([*cmd, *args], cwd=td, capture_output=True, text=True, timeout=60)


class BookCase(unittest.TestCase):
    def setUp(self):
        self.rom = program(3)
        self.cert = make_cert(3)
        self.book = make_book(3)

    def accepts(self, result, bound):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertTrue(result.stdout.startswith(f"accepted {bound} clock=from-power-on "), result.stdout)
        self.assertIn(" goals=0020&FF=01 ", result.stdout)

    def rejects(self, result, message, code=1):
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (code, "", f"rejected: {message}\n"))

    def run_it(self, book=None, cert=None, **more):
        return run_book(self.rom, cert or self.cert, pack_book(book or self.book), **more)

    def refuses_row(self, contract, name, why, book=None):
        """The book is refused at that row of that contract, for that reason."""
        book = book or self.book
        k = book.contracts[contract]
        self.rejects(self.run_it(book), f"{UNCOVERED} [row of a book table=0 row={contract} "
                     f"pc=${k.row(name).pc:04X} node={k.at(name)} target={why}]")

    def refuses_link(self, book=None, cert=None):
        """The contracts are right, and member 0 may not go on through one."""
        self.rejects(self.run_it(book, cert),
                     f"{UNCOVERED} [link to a book table=0 row=0 pc=$8000 node=0 target=0]")


class AcceptedTests(BookCase):
    def test_bound_is_exact(self):
        for frames, per in ((3, 1), (3, 4), (1, 1), (6, 2)):
            with self.subTest(frames=frames, per=per):
                self.rom, self.book = program(frames), make_book(frames, per)
                self.accepts(self.run_it(cert=make_cert(frames)), frames)
                self.refuses_link(cert=make_cert(frames + 1))

    def test_claim_checks_still_apply(self):
        self.accepts(self.run_it(args=("--expect-bound", "3", "--expect-goals", "0020&FF=01")), 3)
        self.rejects(self.run_it(args=("--expect-bound", "4")),
                     "expected bound 4 but certificate proved 3")

    def test_certificate_needs_the_book(self):
        without = run_book(self.rom, self.cert)
        self.rejects(without, UNCOVERED)
        # A file without a byte in it is a book without contracts.
        empty = run_book(self.rom, self.cert, b"")
        self.assertEqual(empty.returncode, 1)
        self.assertIn(f"rejected: {UNCOVERED} [step table=0 row=0 ", empty.stderr)


class RowTests(BookCase):
    def test_missing_row(self):
        for contract, gone, name, why in (
            (0, "loop", "entry", 4),
            (0, "leave", "count", 4),       # X = 1, the first state of the split
            (0, "again", "count", 5),       # X = 2
            (0, "call", "jump", 4),
            (0, "back", "call", 0),
            (0, "late", "early", 2),
            (0, "due 2", "wait 2", 2),
            (0, "enter 3", "due 3", 3),
            (0, "resume 2", "test 2", 4),
            (1, "copy", "store", 4),
        ):
            with self.subTest(gone=gone):
                book = make_book()
                del book.contracts[contract].rows[book.contracts[contract].at(gone)]
                self.refuses_row(contract, name, why, book)

    def test_wrong_price(self):
        for contract, dear, name, why in (
            (0, "loop", "entry", 4),
            (0, "back", "call", 0),
            (0, "late", "early", 2),        # more than a frame may add
            (0, "due 2", "wait 2", 2),
            (0, "enter 2", "due 2", 3),
            (0, "test 2", "enter 2", 4),    # more than the DEC gives back
            (1, "copy", "store", 4),        # the store to LEFT has to be paid
        ):
            with self.subTest(dear=dear):
                book = make_book()
                book.contracts[contract].row(dear).g += 1
                self.refuses_row(contract, name, why, book)

    def test_price_of_a_call(self):
        # The routine asks one more at its entry, or gives one less at its exit.
        routine = self.book.contracts[1]
        routine.entry.g += 1
        routine.rows[0].g += 1
        self.refuses_row(0, "call", 0)
        self.book = make_book()
        self.book.contracts[1].exits[0].g -= 1
        self.refuses_row(0, "call", 0)

    def test_price_of_a_frame(self):
        self.book.per = 0
        self.refuses_row(0, "early", 2)
        # Dearer frames leave every row right, but fewer of them reach the exit.
        self.book.per = 2
        self.refuses_link()
        # So does an exit that says less than it could.
        self.book = make_book()
        self.book.contracts[0].exits[0].g -= 1
        self.refuses_link()

    def test_entry_is_the_first_row(self):
        self.book.contracts[1].entry.g -= 1
        self.refuses_row(1, "entry", 0)

    def test_missing_write_mark(self):
        for contract, cell, at, name, why in (
            (0, TURN, 0, "loop", 4),
            (0, 0x1FD, 0, "jump", 4),
            (0, COPY, 0, "call", 0),        # the routine writes it
            (0, 0x1FB, 0, "due 3", 3),      # the interrupt pushes the flags there
            (0, DONE, 0, "finish", 4),
            (1, COPY, 1, "copy", 4),
            (1, LEFT, 0, "call", 0),        # the caller, checked first, would find 0 there
        ):
            with self.subTest(contract=contract, cell=hex(cell)):
                book = make_book()
                book.contracts[contract].writes.remove(cell)
                self.refuses_row(at, name, why, book)

    def test_exit_does_not_cover_the_final_state(self):
        for change in ({"ram": {DONE: exact(2)}}, {"s": 0xFD}, {"pc": 0x8049}, {"wait": 17000}, {"g": 12}):
            with self.subTest(change=change):
                book = make_book()
                for key, value in change.items():
                    setattr(book.contracts[0].exits[0], key, value)
                self.refuses_row(0, "finish", 4, book)
        self.book.contracts[0].exits = []
        self.refuses_row(0, "finish", 4)
        self.book = make_book()
        self.book.contracts[1].exits[0].wait = 1    # the frame may end sooner
        self.refuses_row(1, "return", 4)

    def test_goal_inside_a_contract(self):
        del self.book.contracts[0].row("due 3").ram[DONE]
        self.refuses_row(0, "due 3", 1)

    def test_no_such_contract(self):
        self.book.contracts[0].row("call").call = 3
        self.refuses_row(0, "call", 0)


class FactTests(BookCase):
    """The loop has one row for all its turns, so its facts carry the proof."""

    def test_set_of_a_register(self):
        self.book.sets[FROM_1_TO_3] = {1, 2}        # LDX #3 is outside
        self.refuses_row(0, "entry", 4)
        self.book = make_book()
        self.book.sets[ONE_OR_TWO] = {1}            # DEX of 3 is outside
        self.refuses_row(0, "count", 6)
        self.book = make_book()
        self.book.sets[ONE_OR_TWO] = {1, 2, 4}      # 4 may not go round again
        self.refuses_row(0, "again", 4)
        self.book = make_book()
        self.book.contracts[0].row("count").ones = []
        self.refuses_row(0, "count", 4)

    def test_split_is_needed(self):
        self.book.contracts[0].row("count").cuts = []
        self.refuses_row(0, "count", 4)

    def test_set_of_a_byte(self):
        self.book.sets[UP_TO_3] = {0, 1, 2}
        self.refuses_row(0, "loop", 4)
        # Right for the loop, but the contract starts with 0 there.
        self.book.sets[UP_TO_3] = {1, 2, 3}
        self.refuses_link()

    def test_relation(self):
        self.book.relations[SAME].remove((2, 2))
        self.refuses_row(0, "loop", 4)
        self.book = make_book()
        self.book.pairs = [(LEFT, TURN, SAME)]      # not so after LDX #3; STX TURN
        self.refuses_row(0, "loop", 4)


class CopyTests(BookCase):
    """A fact goes with a value from cell to cell, and nowhere else. Nothing calls
    this contract, but every contract of a book has to be right."""

    def setUp(self):
        super().setUp()
        self.rom = with_moves(self.rom)
        self.book.contracts.append(moves_contract())

    def test_facts_go_with_the_value(self):
        self.accepts(self.run_it(), 3)

    def test_fact_of_another_cell(self):
        for claims, cell, name in (
            ("transfer", CELL_X, "load"),
            ("transfer", CELL_Y, "load"),
            ("transfer", MOVED + 1, "load"),
            ("store", CELL_Y, "transfer"),
            ("index", KEPT - 1, "store"),
            ("index", KEPT + 0x100, "store"),
            ("indexed", CELL_X, "index"),       # it was so, but the row before doesn't say it
            ("reload", KEPT - 2, "indexed"),
            ("to a", CELL_A, "reload"),
            ("last", CELL_X, "to a"),
        ):
            with self.subTest(claims=claims, cell=hex(cell)):
                self.book.contracts[2] = moves_contract()
                say(self.book.contracts[2].row(claims), cell, FROM_1_TO_3)
                self.refuses_row(2, name, 4)

    def test_fact_has_to_hold_before(self):
        for gone, name in (("transfer", "transfer"), ("store", "store"), ("reload", "reload"),
                           ("to a", "to a"), ("last", "last")):
            with self.subTest(gone=gone):
                self.book.contracts[2] = moves_contract()
                self.book.contracts[2].row(gone).ones = []
                self.refuses_row(2, name, 4)

    def test_smaller_set(self):
        for claims, cell, name in (("transfer", CELL_A, "load"), ("store", CELL_X, "transfer"),
                                   ("index", KEPT, "store"), ("to a", CELL_Y, "reload")):
            with self.subTest(claims=claims):
                self.book.contracts[2] = moves_contract()
                say(self.book.contracts[2].row(claims), cell, ONE_OR_TWO)
                self.refuses_row(2, name, 4)

    def test_relation_of_other_cells(self):
        for claims, pair, name in (
            ("transfer", (CELL_X, MOVED), "load"),
            ("store", (CELL_Y, MOVED), "transfer"),
            ("index", (KEPT + 1, MOVED), "store"),
            ("reload", (KEPT, MOVED), "indexed"),   # nothing relates A and MOVED there
        ):
            with self.subTest(claims=claims):
                self.book.contracts[2] = moves_contract()
                self.book.contracts[2].row(claims).twos.append((*pair, SAME))
                self.refuses_row(2, name, 4)

    def test_relation_of_a_byte_to_itself(self):
        # After LDA MOVED both cells have the value of one byte, 1 to 3. The relation
        # has to hold of each of these values with itself, whatever it says of others.
        same = {(v, v) for v in range(256)}
        below = {(v, w) for v in range(256) for w in range(v + 1, 256)}
        for name, relation, holds in (
            ("the same", same, True),
            ("at most", same | below, True),
            ("the same, but 9", same - {(9, 9)}, True),
            ("the same, but 2", same - {(2, 2)}, False),
            ("less", below, False),
        ):
            with self.subTest(relation=name):
                self.book = make_book()
                self.book.contracts.append(moves_contract())
                self.book.relations.append(relation)
                claim = (CELL_A, MOVED, len(self.book.relations) - 1)
                self.book.contracts[2].row("transfer").twos.append(claim)
                if holds:
                    self.accepts(self.run_it(), 3)
                else:
                    self.refuses_row(2, "load", 4)

    def test_written_byte_is_not_kept(self):
        # The rows know KEPT exactly up to the store, and the next one still says so.
        k = self.book.contracts[2]
        early = [k.entry, *k.rows[:3]]
        for r in early:
            r.ram[KEPT] = exact(0)
        self.accepts(self.run_it(), 3)
        k.row("index").ram[KEPT] = exact(0)
        self.refuses_row(2, "store", 4)

    def test_other_bytes_are_kept(self):
        # A byte that no instruction writes may be known everywhere, or nowhere,
        # but it can't become known on the way.
        for cell in (0, 0x1F, 0x20 - 1, KEPT - 1, KEPT + 1, 0x7FF):
            k = self.book.contracts[2] = moves_contract()
            with self.subTest(cell=hex(cell)):
                for r in (k.entry, *k.rows, *k.exits):
                    r.ram[cell] = exact(7)
                self.accepts(self.run_it(), 3)
                k.row("index").ram[cell] = exact(8)
                self.refuses_row(2, "store", 4)
                k.row("index").ram[cell] = exact(7)
                del k.row("store").ram[cell]
                self.refuses_row(2, "store", 4)

    def test_write_marks(self):
        for cell, name in ((KEPT, "store"), (MOVED, "last")):
            with self.subTest(cell=hex(cell)):
                self.book.contracts[2] = moves_contract()
                self.book.contracts[2].writes.remove(cell)
                self.refuses_row(2, name, 4)


class LinkTests(BookCase):
    def test_wrong_destinations(self):
        # Too few, too many, power-on itself, no such member. The member of all
        # states is refused too: a destination has to say that the clock runs.
        for to in ([], [1, 1], [0], [9], [2]):
            with self.subTest(to=to):
                self.book.links = [(0, 0, to)]
                self.refuses_link()

    def test_wrong_contract(self):
        for contract in (1, 9):
            with self.subTest(contract=contract):
                self.book.links = [(0, contract, [1])]
                self.refuses_link()

    def test_no_link_for_the_member(self):
        for links in ([], [(1, 0, [1])]):
            with self.subTest(links=links):
                self.book.links = links
                result = self.run_it()
                self.assertEqual(result.returncode, 1)
                self.assertIn(f"rejected: {UNCOVERED} [step table=0 row=0 ", result.stderr)

    def test_member_outside_the_entry(self):
        for cell in (LEFT, TURN, DONE):
            with self.subTest(cell=hex(cell)):
                zeros = [c for c in (LEFT, TURN, DONE) if c != cell]
                self.refuses_link(cert=make_cert(3, zeros))


class FileTests(BookCase):
    def test_not_a_book(self):
        data = pack_book(self.book)
        self.rejects(run_book(self.rom, self.cert, b"RLTC" + data[4:]), "bad magic (expected RLTB)")
        self.rejects(run_book(self.rom, b"RLFX" + self.cert[4:], data), "bad magic (expected RLFT)")
        self.rejects(run_book(self.rom, b"RLFX" + self.cert[4:], b"RLTC" + data[4:]),
                     "bad magic (expected RLFT)")
        self.rejects(run_book(self.rom, self.cert, data[:4] + b"\x02" + data[5:]),
                     "unsupported certificate version")

    def test_truncated(self):
        # Every part cut off at its start, inside it, and just before its end.
        end = 0
        for name, part in pack_parts(self.book).items():
            start, end = end, end + len(part)
            for size in (start, start + len(part) // 3, start + len(part) // 2):
                if size == 0:
                    continue                        # no file at all: see AcceptedTests
                with self.subTest(part=name, size=size):
                    result = run_book(self.rom, self.cert, pack_book(self.book)[:size])
                    self.assertEqual((result.returncode, result.stdout), (1, ""))
                    self.assertTrue(result.stderr.startswith("rejected: "), result.stderr)

    def test_end_reads_as_zero(self):
        data = pack_book(self.book)
        short = data.rstrip(b"\0")
        self.assertLess(len(short), len(data))
        self.accepts(run_book(self.rom, self.cert, short), 3)
        cut = run_book(self.rom, self.cert, short[:-1])
        self.assertEqual(cut.returncode, 1)
        self.assertIn(" [row of a book table=0 row=1 ", cut.stderr)


class OptionTests(BookCase):
    def test_book_as_first_option(self):
        # A ROM may have the name of a subcommand if an option follows CERT.
        for name in ("rom.nes", "witness", "bracket", "reach", "check-v3"):
            with self.subTest(name=name):
                self.accepts(self.run_it(rom_name=name), 3)

    def test_with_other_options(self):
        for args in (("--contracts", "1"), ("--jobs", "2"), ("--carry-at", "8042")):
            with self.subTest(args=args):
                self.accepts(self.run_it(args=args), 3)

    def test_only_beside_a_raw_v3_certificate(self):
        message = "--book needs a raw v3 certificate"
        self.rejects(self.run_it(args=("--blocks", "cert.rlft")), message)
        v1 = pack_cert(1, GOALS, [all_states_member()])
        self.rejects(self.run_it(cert=v1), message)
        via = ("--via", "0011&FF=01", "--via-delay", "1")
        self.rejects(self.run_it(cert=v1, args=(*via, "--otherwise", "cert.rlft")), message)
        self.rejects(self.run_it(cert=v1, args=(*via, "--segment", "cert.rlft", "--remaining", "1")), message)

    def test_bad_use(self):
        self.rejects(self.run_it(args=("--book", "book.rltb")), "duplicate option: --book", code=2)
        self.rejects(run_book(self.rom, self.cert, args=("--book",)), "missing value for option --book")
        missing = run_book(self.rom, self.cert, args=("--book", "nowhere"))
        self.assertEqual(missing.returncode, 1)
        self.assertTrue(missing.stderr.startswith("rejected: cannot read book nowhere: "), missing.stderr)


if __name__ == "__main__":
    unittest.main()
