"""Tables that hand a run over to each other in circles: --also and --hand.

Two checks of a handoff can't be seen from outside. A table that allows DMC
is already refused when it is decoded, and an exit that needn't be started
is never covered, since its root has to be.
"""
import tempfile
import unittest
from pathlib import Path

import test_batch as batch
import test_liftcheck as lift
from tests import test_lift_joint as joint
from test_packed import invoke
from test_witness import gated_game
from tools.liftcheck.pack import pack

IDLE = 0x8014


def relapse_game(n=5, back=1, floor=3):
    """Start counts up to n. From floor on, a frame without Start sets the count back."""
    rom = bytearray(gated_game(n=n))
    code = 16 + 0x40
    branch = rom.index(bytes.fromhex("f00c"), code)
    done = branch + 2 + 0x0C
    assert rom[done] == 0x40
    rom[branch + 1] += 1
    rom[done + 1:done + 12] = bytes([0xA5, 0, 0xC9, floor, 0x90, 4, 0xA9, back, 0x85, 0, 0x40])
    return bytes(rom)


def node(h, count, targets, **more):
    return dict(lift.nmi_entry_member(h, count, targets, idle_pc=IDLE), **more)


def leave(h, count, **more):
    return dict(node(h, count, []), kind=lift.KIND_UNTIL_PC, stop_pc=0, **more)


def table(*rows, goals=((1, 1, 255),), pots=None, wait=True, silent=True):
    """Row 0 takes every state at no price."""
    from test_lift_v3 import pack_cert_v3, pot_v3

    rows = [lift.all_states_member(), *rows]
    return pack_cert_v3(0, goals, rows, pots or [pot_v3()] * len(rows), all_states_idx=0,
                        wait_for_start=wait, require_dmc_silent=silent, max_nodes=16384)


def early(top=3, out=1):
    """Counts 1 and 2. The exit is count 3."""
    return table(node(top, 1, [1, 2]), node(top - 1, 2, [2, 3]), leave(out, 3))


def late(top=1, out=3):
    """Counts 3 and 4. The exit is count 1 again."""
    return table(node(top, 3, [2, 3]), node(0, 4, [0], kind=lift.KIND_ZERO, default_targets=[], aux0=0, aux1=0),
                 leave(out, 1))


class RingTests(unittest.TestCase):
    CIRCLE = ("0 1 1 1", "1 1 0 1")

    def run_ring(self, tables, hands, *, r=3, d=2, cut=3, packed=False, extra=(), rom=None, books=None):
        raw = batch.opening_game(cut)
        with tempfile.TemporaryDirectory() as folder:
            args = [*batch.CheckpointTests.args, "--via-delay", str(d), "--remaining", str(r)]
            for k, data in enumerate(tables):
                path = Path(folder) / f"table{k}.rlft"
                path.write_bytes(data)
                args += ["--segment" if k == 0 else "--also", str(path)]
                if books and books.get(k) is not None:
                    name = Path(folder) / f"books{k}.rltj"
                    name.write_bytes(books[k])
                    args += ["--segment-joint" if k == 0 else "--also-joint", str(name)]
            for hand in hands:
                args += ["--hand", *hand.split()]
            args += extra
            rom = relapse_game() if rom is None else rom
            return invoke(rom, *pack(raw), *args) if packed else lift.run_liftcheck(rom, raw, args)

    def accept(self, tables, hands, **kw):
        got = self.run_ring(tables, hands, **kw)
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertFalse(got.stderr)
        return got.stdout.strip()

    def refuse(self, tables, hands, reason=None, **kw):
        got = self.run_ring(tables, hands, **kw)
        self.assertEqual(got.returncode, 1, got.stdout + got.stderr)
        self.assertFalse(got.stdout)
        self.assertIn("rejected:", got.stderr)
        if reason is not None:
            self.assertIn(reason, got.stderr)

    def test_circle(self):
        for packed in (False, True):
            line = self.accept([early(), late()], self.CIRCLE, packed=packed)
            self.assertTrue(line.startswith("segment lower=5 before=5 "), line)
            self.assertTrue(line.endswith(" initial_shifts=any tables=2 exits=2"), line)
        # One more than the game takes, with a prefix that would allow it.
        self.accept([early(), late()], self.CIRCLE, d=1, cut=6)
        self.refuse([early(4), late()], self.CIRCLE, "[step table=0 row=2 ", d=1, r=4, cut=6)
        self.refuse([early(4, 2), late(2)], self.CIRCLE, "[step table=1 row=1 ", d=1, r=4, cut=6)
        self.refuse([early(), late()], self.CIRCLE, "[prefix coverage ", d=1, r=4, cut=6)

    def test_price_of_an_exit(self):
        # Each exit has a price of its own, at most that of the root.
        for out in (1, 2, 3):
            self.accept([early(), late(out=out)], self.CIRCLE)
        self.refuse([early(), late(out=4)], self.CIRCLE, "[handoff table=1 row=3 ")
        self.refuse([early(out=2), late()], self.CIRCLE, "[handoff table=0 row=3 ")
        self.refuse([early(), late(out=0)], self.CIRCLE)

    def test_state_of_an_exit(self):
        for wrong in (leave(3, 2), leave(3, 1, min_until_tick=19999), leave(3, 1, started=lift.TB_ANY),
                      leave(3, 1, ram=[(1, 0, 255)])):
            rows = [node(1, 3, [2, 3]), node(0, 4, [], kind=lift.KIND_ZERO, aux0=0, aux1=0), wrong]
            self.refuse([early(), table(*rows)], self.CIRCLE)
        self.refuse([early(), late()], ("0 1 1 1", "1 1 0 2"), "[handoff table=1 row=3 ")
        self.refuse([early(), late()], ("0 1 0 1", "1 1 0 1"), "[handoff table=0 row=3 ")
        self.refuse([late(), early()], self.CIRCLE)
        # The same table with the goals of the first one and with others.
        end = (node(1, 3, [2]), node(0, 4, [], kind=lift.KIND_ZERO, aux0=0, aux1=0))
        rise = gated_game(n=5)
        self.accept([early(), table(*end)], ("0 1 1 1",), rom=rise)
        self.refuse([early(), table(*end, goals=((1, 2, 255),))], ("0 1 1 1",), "[handoff table=0 row=3 ", rom=rise)

    def test_one_hand_for_several_exits(self):
        # The exits of one --hand go to rows that follow each other.
        rise = gated_game(n=5)
        end = node(0, 4, [], kind=lift.KIND_ZERO, aux0=0, aux1=0)
        first = table(node(3, 1, [1, 2]), leave(2, 2), leave(1, 3))
        second = table(node(2, 2, [1, 2]), node(1, 3, [3]), end)
        self.accept([first, second], ("0 2 1 1",), rom=rise)
        self.accept([first, second], ("0 1 1 1", "0 1 1 2"), rom=rise)
        self.refuse([first, second], ("0 1 1 2", "0 1 1 1"), "[handoff table=0 row=2 ", rom=rise)
        self.refuse([first, second], ("0 2 1 2",), "[handoff table=0 row=2 ", rom=rise)
        self.refuse([first, second], ("0 2 1 3",), rom=rise)

    def test_a_root_has_to_be_started(self):
        rise = gated_game(n=5)
        loose = dict(started=lift.TB_ANY)
        rows = (node(1, 3, [2], **loose), node(0, 4, [], kind=lift.KIND_ZERO, aux0=0, aux1=0, **loose))
        self.refuse([early(), table(*rows)], ("0 1 1 1",), "[handoff table=0 row=3 ", rom=rise)

    def test_a_price_that_depends_on_the_state(self):
        from test_lift_v3 import pot_v3, slot_bin

        rise, flat = gated_game(n=5), pot_v3()
        varying = pot_v3(slot0=slot_bin(2, 1, 5, 0xFFFF, 0, 255), div0=1)
        end = (node(1, 3, [2]), node(0, 4, [], kind=lift.KIND_ZERO, aux0=0, aux1=0))
        start = (node(3, 1, [1, 2]), node(2, 2, [2, 3]), leave(1, 3))
        for first, second in (([flat] * 3 + [varying], None), (None, [flat, varying, flat])):
            tables = [table(*start, pots=first), table(*end, pots=second)]
            self.refuse(tables, ("0 1 1 1",), "[handoff table=0 row=3 ", rom=rise)

    def test_no_circle_without_a_step(self):
        # Every row of these tables holds as long as nobody asks who takes the step.
        idle = "takes no step"
        still = table(leave(3, 1))
        self.refuse([still, still], self.CIRCLE, idle)
        self.refuse([still], ("0 1 0 1",), idle)
        split = dict(node(3, 1, []), kind=lift.KIND_SPLIT, stop_pc=0x1001, split_bit=0, aux0=2, aux1=3,
                     default_targets=[])
        fork = table(split, leave(3, 1, x=(0, 1)), leave(3, 1, x=(1, 1)))
        self.refuse([fork, fork], ("0 2 1 1", "1 2 0 1"), idle)
        self.refuse([fork], ("0 1 0 1", "0 1 0 1"), idle)

    def test_a_table_may_hand_over_to_itself(self):
        rows = (node(3, 1, [1, 2]), node(2, 2, [2, 3]), node(1, 3, [4, 5]),
                node(0, 4, [], kind=lift.KIND_ZERO, aux0=0, aux1=0), leave(2, 1))
        line = self.accept([table(*rows)], ("0 1 0 1",))
        self.assertTrue(line.endswith(" tables=1 exits=1"), line)

    def test_hands_use_every_exit(self):
        a, b = early(), late()
        for hands in ((), ("0 1 1 1",), ("1 1 0 1",), ("0 2 1 1", "1 1 0 1"), ("0 0 1 1", "1 1 0 1"),
                      (*self.CIRCLE, "1 1 0 1"), ("0 1 2 1", "1 1 0 1"), ("0 1 1 9", "1 1 0 1"),
                      ("0 1 1 0", "1 1 0 1"), ("0 4294967295 1 1", "1 1 0 1"), ("2 1 0 1", *self.CIRCLE)):
            with self.subTest(hands=hands):
                self.refuse([a, b], hands)
        self.refuse([a, table(node(1, 3, [0]), leave(3, 1), node(0, 4, [0]))], self.CIRCLE)

    def test_header(self):
        for bad in (dict(wait=False), dict(silent=False)):
            row = table(node(1, 3, [0]), **bad)
            self.refuse([early(), row], ("0 1 1 1",))

    def test_options(self):
        a, b = early(), late()
        self.refuse([a, b], self.CIRCLE, "--then", extra=("--then", "1", "1", "absent"))
        self.refuse([a, b], self.CIRCLE, "--gap-site", extra=("--gap-site", "0x8014"))
        self.refuse([a, b], self.CIRCLE, extra=("--hand", "0", "1", "1"))
        self.refuse([a, b], self.CIRCLE, extra=("--also",))
        self.refuse([a, b], self.CIRCLE, extra=("--also", "absent"))
        behind = "--also-joint FILE has to come directly after the --also V3 of its table"
        self.refuse([a, b], self.CIRCLE, behind, extra=("--also-joint", "absent"))
        self.refuse([a, b], self.CIRCLE, "--segment-joint or --also-joint", extra=("--joint", "absent"))
        self.refuse([a, b], self.CIRCLE, "missing value for option --also-joint",
                    extra=("--also", "absent", "--also-joint"))


class RingBookTests(unittest.TestCase):
    """One file of books for any of the tables. The tables and books are those of
    test_lift_joint.ChainTests, with --hand in place of --then."""
    ORDER = ("0", "1", "1", "1", "1", "1", "2", "1")

    def setUp(self):
        self.chain = joint.ChainTests()

    def run_links(self, links, **kw):
        files, args = {}, ["--remaining", "3"]
        for i, k in enumerate(links):
            files[f"t{i}"] = k.table
            args += ["--also" if i else "--segment", f"t{i}"]
            if k.book is not None:
                files[f"b{i}"] = k.book
                args += ["--also-joint" if i else "--segment-joint", f"b{i}"]
        args += ["--hand", *self.ORDER[:4], "--hand", *self.ORDER[4:]]
        return self.chain.run_args(args, **files, **kw)

    def test_each_table_has_its_books(self):
        for bits in range(8):
            booked = {i for i in range(3) if bits >> i & 1}
            links = self.chain.links([1, 2, 3], booked)
            with self.subTest(booked=booked):
                self.chain.accepts(self.run_links(links), " tables=3 exits=2")
            for i in booked:                    # and each of these books is needed
                with self.subTest(booked=booked, without=i):
                    book, links[i].book = links[i].book, None
                    self.chain.rejects(self.run_links(links), f"{joint.TOO_LONG} [step table={i} row=1 ")
                    links[i].book = book
        self.chain.accepts(self.run_links(links, packed=True), " tables=3 exits=2")

    def test_swapped_books(self):
        for i, j in ((0, 1), (0, 2), (1, 2)):
            with self.subTest(tables=(i, j)):
                links = self.chain.links([1, 2, 3], {0, 1, 2})
                links[i].book, links[j].book = links[j].book, links[i].book
                # The tables are checked in their order.
                self.chain.rejects(self.run_links(links),
                                   f"{joint.UNCOVERED} [entry of a book table={i} row=1 pc=$8040 ")

    def test_exits_are_checked_before_books(self):
        links = self.chain.links([1, 2, 3], {0, 1, 2})
        links[0].book = b"no book"
        links[1], links[2] = links[2], links[1]
        got = self.run_links(links)
        self.assertEqual((got.returncode, got.stdout), (1, ""))
        self.assertNotIn("book", got.stderr)


if __name__ == "__main__":
    unittest.main()
