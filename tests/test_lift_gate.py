"""Tables whose books are joined by gates: --gates and --gate-joint.

Each file of books has a table, a price and a numbering of its own. A gate lies
between them. It has a table, a price and a claim too, and rows for the states in
which a run may come to it. A contract that starts at a row of a gate has to show
that every exit fits a row of a gate or a member of the certificate.
docs/semantics-lift.md has the rule and the layout of the file ("Gates").

The game is the one of the chains in tests/test_batch.py: Start counts byte 0 up,
and a count of 5 meets the goal. It never touches P and Q. They are only there for
facts that one book has to hand on to the next.
"""
import itertools
import struct
import unittest
from copy import deepcopy
from dataclasses import dataclass, field, replace

from tests import test_batch as batch
from tests import test_lift_joint as joint
from tests import test_lift_ring as ring
from tests import test_liftcheck as lift
from tests.test_lift_book import UNKNOWN, Row, exact, pack_row
from tests.test_lift_joint import Joint, Side, pack_joint, pack_parts, run_files, turns_of
from tests.test_lift_terms import CARRY_0, CARRY_1
from tests.test_lift_v3 import pack_cert_v3, pot_v3, slot_bin

COUNT, DONE = 0, 1
P, Q = 0x30, 0x31
CLEAR = [(P, 0, 0xFF), (Q, 0, 0xFF)]
START, END = 1, 2       # the members of the table: count 1, and the goal
CLAIM = 14              # 3 frames from count 1, whose price is 10. The goal's is 13.
MOST = 5                # what P and Q are at most together

NO_ROW = "there is no such row, or a wrong number of exits"
STEP = "the price may rise by another amount for a frame"
STRAY = "the exit is outside the table of its book"
MACHINE = "registers or the state of the console do not fit"
TABLE = "the set in the next table lacks a value of a byte"
BITS = "the next row knows more of a byte"
SET = "a set that the next row lists lacks a value of a byte"
PAIR = "a pair of the next table lacks two values that can meet"
ROW_PAIR = "a pair of the next row lacks two values that can meet"
LIMIT = "a limit of the next row can be passed"
PRICE = "the price does not leave enough of the claim"
MEMBER = "a member of the certificate and a row do not fit"
NOT_STARTED = "a member that has not started, or with a potential, can't use a gate"
ROOT = "the contract that a bond names is missing or can't be used"
NO_GATE = "the number does not name a row of a gate"
UNSERVED = "no contract starts at the row"


def name(gate, row=0):
    """The number of a row of a gate, where a book has that of a member."""
    return 0x8000_0000 + 65536 * gate + row


def itself():
    return list(range(256))


@dataclass
class Gate:
    """The sets, relations and sums have other numbers here than in the books."""
    rows: list
    claim: int = CLAIM
    per: int = 1
    terms: list = field(default_factory=lambda: [(DONE, itself())])
    sets: list = field(default_factory=lambda: [set(range(256)), {0}, set(range(8))])
    relations: list = field(default_factory=lambda: [{(w, v) for v in range(256) for w in range(v, 256)}])
    kinds: dict = field(default_factory=lambda: {DONE: 1, P: 2, Q: 2})
    pairs: list = field(default_factory=lambda: [(Q, P, 0)])
    weights: list = field(default_factory=lambda: [[0] * 256, itself()])
    sums: list = field(default_factory=lambda: [[(Q, 1), (P, 1)]])


def pack_gate(g):
    parts = pack_parts(Joint([], g.sets, g.relations, g.kinds, g.pairs, terms=g.terms, weights=g.weights, sums=g.sums))
    out = struct.pack("<H", len(g.terms)) + b"".join(struct.pack("<H256I", a, *f) for a, f in g.terms)
    out += struct.pack("<IQ", g.per, g.claim)
    out += b"".join(parts[k] for k in ("sets", "relations", "kinds", "pairs", "weights", "sums"))
    out += struct.pack("<I", len(g.rows))
    before = {}
    for r in g.rows:
        out += pack_row(r, before, True)
        before = r.ram
    return out


def pack_gates(gates, enters=((START, name(0)),)):
    return b"".join([struct.pack("<4sII", b"RLTG", 1, len(gates)), *map(pack_gate, gates),
                     struct.pack("<I", len(enters)), *(struct.pack("<II", *e) for e in enters)])


def dress(book, counted=False):
    """Give the one book of turns_of facts about P and Q, and format 3. With counted
    its price has the count as a term, and the rows have that much less."""
    side = book.sides[0]
    book.sets = book.sets + [set(range(8))]
    book.kinds = book.kinds | {P: 7, Q: 7}
    book.relations, book.pairs = [{(v, w) for v in range(256) for w in range(v, 256)}], [(P, Q, 0)]
    side.cells, side.ties = side.cells | {P, Q}, {0}
    book.weights, book.sums = [itself()], [[(P, 0), (Q, 0)]]
    book.terms = [(COUNT if counted else DONE, itself())]
    rows = {id(r): r for k in side.contracts for r in (k.entry, *k.exits, *k.rows)}
    for r in rows.values():
        r.caps = [(0, MOST)]
        if counted:
            r.g -= r.ram[COUNT][0]
    return book


def section(first, last=None, **more):
    """The book from one count to another, or to the goal."""
    return dress(turns_of(first, last), **more)


def helper(lead):
    """A book for any count, which never leaves: once DONE is 1 the table is wrong, and
    that is the business of the book lead."""
    rows = []
    for r in turns_of(1).sides[0].contracts[0].rows:
        place, turn = r.name.rsplit(" ", 1)
        if turn == "1":
            ram = {a: v for a, v in r.ram.items() if a != COUNT}
            known = {"a": UNKNOWN} if place == "compare" else {"p": (0x04, 0x04)} if place == "enough" else {}
            rows.append(replace(r, name=place, g=0, ram=ram, caps=[(0, MOST)], **known))
    end = turns_of(4).sides[0].contracts[0].exits[0]
    ram = {a: v for a, v in end.ram.items() if a != COUNT}
    rows += [replace(end, name="goal", g=0, ram=ram, caps=[(0, MOST)]),
             replace(end, name="store", pc=0x8069, g=0, ram=ram, a=exact(1), wait=end.wait - 10, caps=[(0, MOST)])]
    writes = [*lead.contracts[0].writes, DONE]
    side = Side([joint.Contract(rows[0], writes, [], rows)], {P, Q}, {0})
    lead.cells, lead.ties = lead.cells - {P, Q}, set()
    return side


def start(count, **more):
    """The row of a gate at which a frame finds that count."""
    r = deepcopy(turns_of(count).sides[0].contracts[0].entry)
    return replace(r, **{"caps": [(0, MOST)], **more})


def opening():
    """opening_game(3) of tests/test_batch.py, which also knows that P and Q are 0."""
    dag, targets = lift.build_pad0_bit_dag(start_targets=[2, 3], no_start_targets=[1, 2])
    rows = [lift.power_on_member(h=5, targets=[1, 2], started=lift.TB_FALSE),
            lift.nmi_entry_member(5, 0, [], started=lift.TB_FALSE, input_root=0, idle_pc=0x8014),
            lift.nmi_entry_member(4, 0, [], input_root=0, idle_pc=0x8014),
            lift.nmi_entry_member(3, 1, [4], idle_pc=0x8014)]
    for r in rows:
        r["ram"][2:2] = CLEAR
    return lift.pack_cert(5, [(DONE, 1, 0xFF)], [*rows, lift.all_states_member()], wait_for_start=True,
                          all_states_idx=4, require_dmc_silent=True, max_nodes=16384, input_nodes=dag,
                          extra_targets=targets)


def member(count, h, targets=(0,), clear=True, **more):
    r = dict(lift.nmi_entry_member(h, count, list(targets), idle_pc=0x8014), **more)
    if clear:
        r["ram"] = [*r["ram"][:2], *CLEAR, *r["ram"][2:]]
    return r


def goal_member():
    return lift.member_rec(h=0, kind=lift.KIND_ZERO, started=lift.TB_TRUE, aux0=0, aux1=0)


def table(*rows, pots=None):
    """Without the gates the member at the start doesn't hold: a row may only be
    followed for 8 instructions."""
    rows = [lift.all_states_member(), *rows]
    return pack_cert_v3(0, [(DONE, 1, 0xFF)], rows, pots or [pot_v3()] * len(rows), all_states_idx=0,
                        wait_for_start=True, require_dmc_silent=True, max_nodes=8)


class GateCase(unittest.TestCase):
    ROM = staticmethod(lambda: batch.gated_game(n=5))

    def run_gates(self, gates, books, enters=((START, name(0)),), rows=None, packed=False, extra=(), at=0, **files):
        from tools.liftcheck.pack import pack

        cert, args = opening(), []
        if packed:
            cert, files["pages"] = pack(cert)
            args = ["--blocks", "pages"]
        files.setdefault("t", rows if isinstance(rows, bytes) else table(*(rows or (member(1, 3), goal_member()))))
        files["g"] = gates if isinstance(gates, bytes) else pack_gates(gates, enters)
        args += [*batch.CheckpointTests.args, "--via-delay", "2", "--segment", "t", "--remaining", "3", *extra,
                 "--gates", str(at), "g"]
        for i, b in enumerate(books):
            files[f"b{i}"] = b if isinstance(b, bytes) else pack_joint(b)
            args += ["--gate-joint", f"b{i}"]
        return run_files(self.ROM(), cert, args, **files)

    def accepts(self, result, tail=" initial_shifts=any tables=1 exits=0\n"):
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertTrue(result.stdout.startswith("segment lower=5 before=5 "), result.stdout)
        self.assertTrue(result.stdout.endswith(tail), result.stdout)

    def rejects(self, result, message):
        self.assertEqual((result.returncode, result.stdout, result.stderr), (1, "", f"rejected: {message}\n"))


class ThreeBooks(GateCase):
    """Three books, from each count to the next one, and a gate before each."""

    def setUp(self):
        self.gates = [Gate([start(k)]) for k in (1, 2, 3)]
        self.books = [section(1, 2), section(2, 3), section(3)]
        for k, b in enumerate(self.books):
            b.bonds = [(name(k), [0], [name(k + 1) if k < 2 else END])]

    def go(self, **more):
        return self.run_gates(self.gates, self.books, **more)


class ChainTests(ThreeBooks):
    def test_accepted(self):
        self.accepts(self.go())
        self.accepts(self.go(packed=True))

    def test_files_in_any_order(self):
        for books in itertools.permutations(self.books):
            self.accepts(self.run_gates(self.gates, books))
        self.accepts(self.run_gates(self.gates, [*self.books, self.books[1]]))

    def test_the_table_needs_its_gates(self):
        self.rejects(self.run_gates([], [], enters=()), f"{joint.TOO_LONG} [step table=0 row=1 pc=$8051 node=7 target=0]")

    def test_one_gate_with_three_rows(self):
        self.gates = [Gate([start(1), start(2), start(3)])]
        for k, b in enumerate(self.books):
            b.bonds = [(name(0, k), [0], [name(0, k + 1) if k < 2 else END])]
        self.accepts(self.go())
        # Each row has its own part of the price, so the claim is the same for all.
        self.gates[0].rows[1].g += 1
        self.rejects(self.go(), f"gate=0 row=0 exit=0: {PRICE} [b0]")
        self.gates[0].rows[1].g -= 2
        self.rejects(self.go(), f"gate=0 row=1 exit=0: {PRICE} [b1]")

    def test_one_file_for_several_rows(self):
        # The second and the third contract in one file, with one table.
        both = section(2, 3)
        both.sides[0].contracts.append(section(3).sides[0].contracts[0])
        both.bonds = [(name(1), [0], [name(2)]), (name(2), [1], [END])]
        self.accepts(self.run_gates(self.gates, [self.books[0], both]))
        both.bonds.pop()
        self.rejects(self.run_gates(self.gates, [self.books[0], both]), f"gate=2 row=0: {UNSERVED} [g]")
        both.bonds.append((name(2), [0], [END]))        # the contract for the other count
        self.rejects(self.run_gates(self.gates, [self.books[0], both]), f"gate=2 row=0 byte=$0000: {BITS} [b1]")

    def test_a_book_is_missing(self):
        for k in range(3):
            left = [b for i, b in enumerate(self.books) if i != k]
            self.rejects(self.run_gates(self.gates, left), f"gate={k} row=0: {UNSERVED} [g]")

    def test_claims(self):
        # The exit to the goal is worth 13, and a frame less than the claim is enough.
        self.gates[2].claim += 1
        self.rejects(self.go(), f"gate=2 row=0 exit=0: {PRICE} [b2]")
        self.gates[2].claim -= 2
        self.rejects(self.go(), f"gate=1 row=0 exit=0: {PRICE} [b1]")
        for g in self.gates:
            g.claim = CLAIM - 1
        self.rejects(self.go(), f"gate=0 row=0: {PRICE} [g]")       # the member asks for more
        for g in self.gates:
            g.claim = CLAIM + 1
        self.rejects(self.go(), f"gate=2 row=0 exit=0: {PRICE} [b2]")

    def scaled(self, step):
        for gate, book in zip(self.gates, self.books):
            gate.per = book.per = step
            gate.claim *= step
            gate.terms = []
            gate.rows[0].g *= step
            contract = book.sides[0].contracts[0]
            rows = [contract.entry, *contract.rows, *contract.exits]
            for row in {id(r): r for r in rows}.values():
                row.g *= step

    def test_whole_frames_between_gates(self):
        self.scaled(3)
        # The middle row advertises nine units at three units a frame.
        # Its last exit can pay only seven, enough for exactly the same
        # strict whole-frame requests (0, 1 and 2).
        self.gates[2].claim -= 2
        self.accepts(self.go())
        self.gates[2].claim -= 1
        self.rejects(self.go(), f"gate=1 row=0 exit=0: {PRICE} [b1]")

    def test_whole_frames_on_return_to_a_member(self):
        self.scaled(120)
        # Leave just one unit above a frame. The last row must cover one
        # frame. Raising its claim above two frames would require two.
        self.books[2].sides[0].contracts[0].exits[0].g -= 119
        self.accepts(self.go())
        self.gates[2].claim += 1
        self.rejects(self.go(), f"gate=2 row=0 exit=0: {PRICE} [b2]")

    def test_nonconstant_terms_keep_the_original_price_check(self):
        self.scaled(3)
        self.gates[1].terms = [(DONE, itself())]
        self.gates[2].claim -= 2
        self.rejects(self.go(), f"gate=1 row=0 exit=0: {PRICE} [b1]")

    def test_claim_too_large_to_add(self):
        for k, at in ((2, "gate=1 row=0 exit=0"), (0, "gate=0 row=0")):
            for claim in (1 << 48, (1 << 64) - 1):
                self.gates[k].claim, old = claim, self.gates[k].claim
                self.rejects(self.go(), f"{at}: {PRICE} [b{max(0, k - 1)}]")
                self.gates[k].claim = old

    def test_member_with_more_frames(self):
        self.rejects(self.go(rows=(member(1, 4), goal_member())), f"gate=0 row=0: {PRICE} [g]")

    def test_other_step(self):
        self.gates[0].per = 2
        self.rejects(self.go(), f"gate=0 row=0: {STEP} [b0]")
        self.gates[0].per, self.gates[1].per = 1, 2
        self.rejects(self.go(), f"gate=0 row=0 exit=0: {STEP} [b0]")
        self.gates[1].per, self.gates[2].per = 1, 2
        self.rejects(self.go(), f"gate=1 row=0 exit=0: {STEP} [b1]")

    def test_not_started(self):
        self.rejects(self.go(rows=(member(1, 3, started=lift.TB_ANY), goal_member())),
                     f"gate=0 row=0: {NOT_STARTED} [g]")
        varying = pot_v3(slot0=slot_bin(2, 1, 5, 0xFFFF, 0, 255), div0=1)
        rows = table(member(1, 3), goal_member(), pots=[pot_v3(), varying, pot_v3()])
        self.rejects(self.go(rows=rows), f"gate=0 row=0: {NOT_STARTED} [g]")

    def test_member_outside_the_row(self):
        self.rejects(self.go(rows=(member(2, 3), goal_member())), f"gate=0 row=0: {MEMBER} [g]")
        self.gates[0].sets[2] = set(range(1, 8))                    # P and Q are 0 there
        self.rejects(self.go(), f"gate=0 row=0: {MEMBER} [g]")


class FactTests(ThreeBooks):
    """What the exit of the first book has to show for the row of the second gate."""

    def setUp(self):
        super().setUp()
        self.next = self.gates[1]
        self.row = self.next.rows[0]
        self.first = self.books[0].sides[0].contracts[0]

    def refuses(self, what):
        self.rejects(self.go(), f"gate=0 row=0 exit=0{what} [b0]")

    def asks(self, what):
        """The first book fits. Now the gate says less than the second one needs."""
        self.rejects(self.go(), f"gate=1 row=0{what} [b1]")

    def test_set_of_the_table(self):
        self.next.sets[2] = set(range(7))               # not 7, which the first book allows
        self.refuses(f" byte=$0030: {TABLE}")
        self.next.sets[2] = set(range(9))
        self.asks(f" byte=$0030: {TABLE}")

    def test_set_of_the_row(self):
        self.next.sets.append(set(range(7)))
        self.row.ones = [(Q, 3)]
        self.refuses(f" byte=$0031: {SET}")
        self.next.sets[3] = set(range(8))
        self.accepts(self.go())

    def test_known_bits(self):
        self.row.ram[P] = (0, 8)                        # up to 7, so this bit is clear
        self.accepts(self.go())
        self.row.ram[P] = (0, 4)
        self.refuses(f" byte=$0030: {BITS}")
        self.row.ram[P] = exact(0)
        self.refuses(f" byte=$0030: {BITS}")

    def test_registers(self):
        for change in ({"a": exact(1)}, {"wait": 20001}, {"vblank": lift.TB_TRUE}, {"s": 0xFB}, {"pc": 0x8042}):
            with self.subTest(change=change):
                self.next.rows[0] = replace(self.row, **change)
                self.refuses(f": {MACHINE}")
        # A row may also list a set for a register.
        self.next.sets.append(set(range(128)))
        self.next.rows[0] = replace(self.row, ones=[(joint.CELL_X, 3)])
        self.refuses(f" byte=$0801: {SET}")

    def test_pair_of_the_table(self):
        self.next.relations[0].discard((5, 3))          # Q is 5 and P is 3
        self.refuses(f" byte=$0031: {PAIR}")
        self.next.relations[0].add((5, 3))
        self.next.relations[0].discard((3, 5))          # which the first book's pair denies
        self.next.relations[0] = {(w, v) for w, v in self.next.relations[0] if w < 8}
        self.accepts(self.go())                         # and its sets deny the rest

    def test_pair_that_the_first_book_lacks(self):
        self.books[0].pairs, self.books[0].sides[0].ties = [], set()
        self.refuses(f" byte=$0031: {PAIR}")

    def pair_in_the_rows(self):
        """The first book has P <= Q in each of its rows, and no longer in its table. So
        the entry of its contract asks for P <= Q."""
        self.books[0].pairs, self.books[0].sides[0].ties = [], set()
        for r in {id(r): r for r in (self.first.entry, *self.first.exits, *self.first.rows)}.values():
            r.twos = [(P, Q, 0)]

    def test_pair_that_the_table_of_the_gate_has(self):
        """The row of the gate lists no pair, and still this is meant to be accepted: the
        table of the gate has Q >= P, and a run that comes to a gate obeys its table."""
        self.pair_in_the_rows()
        self.assertEqual((self.gates[0].pairs, self.gates[0].rows[0].twos), ([(Q, P, 0)], []))
        self.accepts(self.go())

    def test_pair_that_the_table_of_the_gate_lacks(self):
        """The same files without that pair in the table of the gate. Now nothing says
        P <= Q where the contract starts, until the row of the gate does."""
        self.pair_in_the_rows()
        self.gates[0].pairs = []
        self.rejects(self.go(), f"gate=0 row=0 byte=$0030: {ROW_PAIR} [b0]")
        self.gates[0].rows[0].twos = [(Q, P, 0)]
        self.accepts(self.go())

    def test_pair_of_the_row(self):
        self.next.relations.append({(v, w) for v in range(256) for w in range(v, 256)})
        self.row.twos = [(P, Q, 1)]
        self.accepts(self.go())
        self.next.relations[1].discard((2, 2))
        self.refuses(f" byte=$0030: {ROW_PAIR}")
        # Two bytes that the row knows say everything themselves.
        self.row.twos = [(COUNT, DONE, 1)]
        self.next.relations[1].clear()
        self.accepts(self.go())

    def test_limit(self):
        self.row.caps = [(0, MOST - 1)]
        self.refuses(f" limit=0: {LIMIT}")
        self.row.caps = [(0, MOST + 1)]
        self.asks(f" limit=0: {LIMIT}")
        self.next.sums[0].append((COUNT, 1))            # 2 more, which both rows know
        self.refuses(f" limit=0: {LIMIT}")
        self.row.caps = [(0, MOST + 2)]
        self.accepts(self.go())
        self.row.caps = [(0, MOST + 3)]
        self.asks(f" limit=0: {LIMIT}")
        self.row.caps = [(1, 1000)]
        self.refuses(f" limit=0: {LIMIT}")              # there is no such sum

    def test_limit_from_the_bytes_alone(self):
        self.first.exits[0] = replace(self.first.exits[0], caps=[])
        self.refuses(f" limit=0: {LIMIT}")
        self.row.caps = [(0, 13)]
        self.refuses(f" limit=0: {LIMIT}")
        self.row.caps = [(0, 14)]                       # 7 and 7
        self.asks(f" limit=0: {LIMIT}")

    def test_weights(self):
        self.next.weights[1] = [3 * v for v in range(256)]
        self.refuses(f" limit=0: {LIMIT}")
        # At most 5 together, and 7 more each for at most 7 of them.
        self.row.caps = [(0, 5 + 2 * 14 - 1)]
        self.refuses(f" limit=0: {LIMIT}")
        self.row.caps = [(0, 5 + 2 * 14)]
        self.asks(f" limit=0: {LIMIT}")

    def test_price_with_another_byte(self):
        # The next gate also counts P, which can be 7 there.
        self.next.terms.append((P, itself()))
        self.refuses(f": {PRICE}")
        self.next.claim += 7
        self.rejects(self.go(), f"gate=1 row=0 exit=0: {PRICE} [b1]")
        self.next.claim -= 7
        self.next.rows[0] = replace(self.row, g=self.row.g - 7)
        self.rejects(self.go(), f"gate=1 row=0 exit=0: {PRICE} [b1]")

    def test_price_that_all_count(self):
        # P is worth the same everywhere, so nothing is lost at a gate.
        for part in (*self.gates, *self.books):
            part.terms = [(DONE, itself()), (P, itself())]
        self.accepts(self.go())

    def test_price_by_the_count(self):
        """The same price with the count as a term, in any of the books or gates."""
        for bits in range(8):
            for k in range(3):
                counted = bool(bits >> k & 1)
                old = self.books[k].bonds
                self.books[k] = section(k + 1, k + 2 if k < 2 else None, counted=counted)
                self.books[k].bonds = old
                g = self.gates[k]
                g.terms = [(COUNT if not counted else DONE, itself())]
                g.rows[0].g = 9 if not counted else 10 + k
            with self.subTest(bits=bits):
                self.accepts(self.go())

    def test_stray_exit(self):
        """The last book stores 1 in DONE, which is outside its table. The exit there may
        be the goal, but not a gate."""
        k = self.books[2].sides[0].contracts[0]
        end = k.exits[0]
        k.rows += [replace(end, name="one 4", pc=0x8067), replace(end, name="done 4", pc=0x8069, a=exact(1),
                                                                 wait=end.wait - 10)]
        k.exits = [replace(end, name="over", pc=0x806B, g=end.g - 1, ram={**end.ram, DONE: exact(1)},
                           ones=[(DONE, 6)], wait=end.wait - 20)]       # DONE is worth 1
        k.writes.append(DONE)
        self.accepts(self.go())
        self.gates.append(Gate([replace(k.exits[0], ones=[])], kinds={P: 2, Q: 2}))
        self.books[2].bonds = [(name(2), [0], [name(3)])]
        self.rejects(self.go(), f"gate=2 row=0 exit=0: {STRAY} [b2]")


class BondTests(ThreeBooks):
    def refuses(self, bonds, message):
        self.books[1].bonds = bonds
        self.rejects(self.go(), message)

    def test_numbers(self):
        self.refuses([(1, [0], [name(2)])], f"bond=0: {NO_GATE} [b1]")
        self.refuses([(name(1, 1), [0], [name(2)])], f"gate=1 row=1: {NO_ROW} [b1]")
        self.refuses([(name(3), [0], [name(2)])], f"gate=3 row=0: {NO_ROW} [b1]")
        self.refuses([(name(1), [1], [name(2)])], f"gate=1 row=0: {ROOT} [b1]")
        for to in (name(2, 1), name(3), 0xFFFF_FFFF):
            self.refuses([(name(1), [0], [to])], f"gate=1 row=0 exit=0: {NO_ROW} [b1]")
        for to in ([], [name(2), name(2)]):
            self.refuses([(name(1), [0], to)], f"gate=1 row=0: {NO_ROW} [b1]")
        self.refuses([(name(1), [0], [3])], f"gate=1 row=0 exit=0: {MEMBER} [b1]")
        self.refuses([(name(1), [0], [START])], f"gate=1 row=0 exit=0: {MEMBER} [b1]")
        self.refuses([(name(1), [0], [END])], f"gate=1 row=0 exit=0: {PRICE} [b1]")
        self.refuses([], f"gate=1 row=0: {UNSERVED} [g]")

    def test_entrances(self):
        for enters, message in (
            (((START, name(0, 1)),), f"gate=0 row=1: {NO_ROW} [g]"),
            (((START, name(3)),), f"gate=3 row=0: {NO_ROW} [g]"),
            (((START, 1),), f"member=1: {NO_GATE} [g]"),
            (((START, name(1)),), f"gate=1 row=0: {MEMBER} [g]"),
            (((START, name(0)), (END, name(1))), f"gate=1 row=0: {MEMBER} [g]"),
        ):
            with self.subTest(enters=enters):
                rows = (member(1, 3), goal_member())
                self.rejects(self.go(enters=enters, rows=rows), message)
        self.accepts(self.go(enters=((START, name(0)), (9, name(9)))))      # there is no member 9

    def test_a_helper(self):
        """A second book of each file, which starts at the gate too, owns the facts about
        P and Q."""
        for b in self.books:
            b.sides.append(helper(b.sides[0]))
            b.bonds = [(m, [0, 0], to) for m, _, to in b.bonds]
        self.accepts(self.go())
        good, second = self.books[1].bonds, self.books[1].sides[1].contracts[0]
        self.refuses([(name(1), [0, 1], [name(2)])], f"gate=1 row=0: {ROOT} [b1]")
        self.refuses([(name(1), [1, 0], [name(2)])], f"gate=1 row=0: {ROOT} [b1]")
        self.books[1].bonds = good
        second.entry = replace(second.entry, ram={**second.entry.ram, P: exact(0)})     # more than the gate says
        self.rejects(self.go(), f"gate=1 row=0 byte=$0030: {BITS} [b1]")


class FileTests(ThreeBooks):
    def test_cut_short(self):
        whole = pack_gates(self.gates)
        ends = {0, 3, 8, 12, 13, len(whole) - 1, len(whole) - 5, len(whole) - 9}
        for n in sorted(ends | set(range(20, len(whole), len(whole) // 23))):
            with self.subTest(n=n):
                result = self.run_gates(whole[:n], self.books)
                self.assertEqual((result.returncode, result.stdout), (1, ""))
                self.assertTrue(result.stderr.startswith("rejected: "), result.stderr)
        self.assertEqual(self.run_gates(whole + b"\0", self.books).returncode, 1)
        self.accepts(self.run_gates(whole, self.books))

    def test_other_files(self):
        whole = pack_gates(self.gates)
        for bad in (b"RLTJ" + whole[4:], whole[:4] + b"\2" + whole[5:], pack_joint(self.books[0])):
            self.assertEqual(self.run_gates(bad, self.books).returncode, 1)
        self.rejects(self.run_gates(self.gates, [whole]), "bad magic (expected RLTJ) [file of books table=0]")

    def test_wrong_book(self):
        k = self.books[1].sides[0].contracts[0]
        del k.rows[k.at("load 2")]
        result = self.go()
        self.assertEqual(result.returncode, 1)
        self.assertTrue(result.stderr.startswith(f"rejected: {joint.UNCOVERED} [{joint.PLACE} table=0 book=0 row=0 "),
                        result.stderr)
        self.assertTrue(result.stderr.endswith(" [b1]\n"), result.stderr)

    def test_options(self):
        for extra, message in (
            (("--gates", "0", "g"), "two files of gates for table 0"),
            (("--gates", "1", "g"), "--gates names a table after the last one, which is 0"),
            (("--gates", "0", "g", "--gate-joint"), None),
        ):
            with self.subTest(extra=extra):
                result = self.go(extra=extra)
                self.assertEqual((result.returncode, result.stdout), (1, ""))
                if message:
                    self.assertIn(message, result.stderr)
        self.assertIn("--gate-joint", self.go(extra=("--gate-joint", "b0")).stderr)


def frame(k):
    """One frame from a count: Start counts up, and without it a count from 3 on falls
    back to 1. This is relapse_game of tests/test_lift_ring.py."""
    book = turns_of(k, k + 1 if k < 4 else None)
    c = book.sides[0].contracts[0]
    low = turns_of(1, 2).sides[0].contracts[0]
    here = c.entry
    c.rows = [r for r in c.rows if r.name not in (f"back {k}", f"wait {k}", f"due {k}")]
    then = 1 if k >= 3 else k
    back = {r.name.split()[0]: r for r in turns_of(then, then + 1).sides[0].contracts[0].rows
            if r.name in (f"back {then}", f"wait {then}", f"due {then}")}
    clock = iter(range(16000, 0, -100))

    def step(name, pc, count=k, **more):
        return Row(f"{name} {k}", pc, 9 + k, {**here.ram, COUNT: exact(count)}, s=0xFC, wait=next(clock),
                   enabled=lift.TB_TRUE, **more)

    c.rows += [step("less", 0x806C), step("floor", 0x806E, a=exact(k)),
               step("branch", 0x8070, p=CARRY_1 if k >= 3 else CARRY_0)]
    if k >= 3:
        c.rows += [step("reset", 0x8072), step("keep", 0x8074, a=exact(1))]
    c.rows += [replace(back["back"], name=f"over {k}", pc=0x8076, wait=15000), back["wait"], back["due"]]
    c.exits = [*c.exits, deepcopy(low.entry if k >= 3 else here)]
    for r in c.rows:                    # the frame that counted ends in the same place
        if r.pc == 0x806B:
            r.wait = min(r.wait, 16000)
    return book


class CircleTests(GateCase):
    """Two gates that lead to each other: without Start the second section falls back to
    the first. While a count stays, the run stays in its contract."""
    ROM = staticmethod(lambda: ring.relapse_game(n=5))

    def setUp(self):
        self.gates = [Gate([start(1), start(2)]), Gate([start(3), start(4)])]
        self.books = []
        for low, to in ((1, [[name(0, 1), name(0, 0)], [name(1, 0), name(0, 1)]]),
                        (3, [[name(1, 1), name(0, 0)], [END, name(0, 0)]])):
            book, other = frame(low), frame(low + 1)
            book.sides[0].contracts += other.sides[0].contracts
            dress(book)
            book.bonds = [(name(low // 2, i), [i], to[i]) for i in range(2)]
            self.books.append(book)

    def go(self, **more):
        return self.run_gates(self.gates, self.books, **more)

    def test_accepted(self):
        self.accepts(self.go())

    def test_claims_one_frame_higher(self):
        for g in self.gates:
            g.claim += 1
        # Every crossing still fits, but not the way out.
        self.rejects(self.go(), f"gate=1 row=1 exit=0: {PRICE} [b1]")

    def test_no_way_out(self):
        # Then nothing speaks against any claim. The game doesn't end without Start.
        for g in self.gates:
            g.claim += 100
        self.books[1].bonds[1] = (name(1, 1), [1], [name(1, 1), name(0, 0)])
        self.rejects(self.go(), f"gate=1 row=1 exit=0: {MACHINE} [b1]")

    def test_a_dear_way_back(self):
        self.gates[0].rows[0].g += 3                    # as much as the count has lost
        self.assertEqual(self.go().returncode, 1)


class TableTests(GateCase):
    """Gates beside other tables, and beside a book for other members."""

    def books_from(self, first):
        gates = [Gate([start(k)]) for k in range(first, 4)]
        books = [section(k, k + 1 if k < 3 else None) for k in range(first, 4)]
        return gates, books

    def test_second_table(self):
        gates, books = self.books_from(2)
        books[0].bonds, books[1].bonds = [(name(0), [0], [name(1)])], [(name(1), [0], [END])]
        node = dict(member(1, 3, [1, 2]))
        out = dict(member(2, 2, []), kind=lift.KIND_UNTIL_PC, stop_pc=0)
        rows = [lift.all_states_member(), node, out]
        first = pack_cert_v3(0, [(DONE, 1, 0xFF)], rows, [pot_v3()] * 3, all_states_idx=0, wait_for_start=True,
                             require_dmc_silent=True, max_nodes=16384)
        extra = ("--also", "u", "--hand", "0", "1", "1", "1")
        more = dict(rows=first, u=table(member(2, 2), goal_member()), extra=extra)
        self.accepts(self.run_gates(gates, books, at=1, **more), " tables=2 exits=1\n")
        result = self.run_gates(gates, books, at=0, **more)
        self.assertEqual(result.returncode, 1)

    def test_beside_a_book(self):
        """The first member goes on through a book of the table itself, the second one
        through a gate. None of the files knows anything about P and Q."""
        bare = dict(kinds={DONE: 1}, pairs=[])
        gates = [Gate([start(k, caps=[])], **bare) for k in (2, 3)]
        own, *books = [turns_of(1, 2), turns_of(2, 3), turns_of(3)]
        own.bonds = [(1, [0], [2])]
        books[0].bonds, books[1].bonds = [(name(0), [0], [name(1)])], [(name(1), [0], [3])]
        rows = (member(1, 3), member(2, 2, clear=False), goal_member())
        more = dict(rows=rows, enters=((2, name(0)),))
        self.accepts(self.run_gates(gates, books, extra=("--segment-joint", "own"), own=pack_joint(own), **more))
        self.assertIn(f"{joint.TOO_LONG} [step table=0 row=1 ", self.run_gates(gates, books, **more).stderr)


if __name__ == "__main__":
    unittest.main()
