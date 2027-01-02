"""Both parities are compulsory, with raw and packed input."""
import struct
import unittest

import test_liftcheck as lift
from test_liftcheck_pot import pack_cert_v2, pot_const
from test_packed import counter, invoke
from test_witness import affine_cert, expected_lower, gated_cert, gated_game
from tools.liftcheck.pack import pack


def redirected(index, *, strengthen=True):
    members = [
        lift.power_on_member(h=3, targets=[1]),
        lift.nmi_entry_member(h=2, count_val=0, targets=[2]),
        lift.nmi_entry_member(h=1, count_val=1, targets=[3]),
        lift.all_states_member(),
    ]
    # A valid member still has to cover the successors of its own
    # program. Make exactly this work item point at the wrong target.
    members[index]["default_targets"] = [0]
    # With only one tick of credit, member 2 uses that last tick
    # before transferring control. Require one further tick in the
    # negative case, so its redirected edge must really be checked.
    if index == 2 and strengthen:
        members[2]["h"] = 2
    return lift.pack_cert(3, [(1, 1, 255)], members)


def cut_certificate(*, pc=0x8040, limit=4, claim=5, invalid_kind=False):
    """Stop after five paid frames in a game whose goal needs nine."""
    from test_liftcheck_pot import WORD_8BIT, pot_up

    nodes, targets = lift.build_pad0_bit_dag(start_targets=[2, 3], no_start_targets=[1, 2, 3])
    active = lift.nmi_entry_member(h=0, count_val=0, targets=[], input_root=0, idle_pc=0x8014)
    active["ram"] = [r for r in active["ram"] if r[0] != 0]
    members = [
        lift.power_on_member(h=5, targets=[1, 2], started=lift.TB_FALSE),
        lift.nmi_entry_member(h=5, count_val=0, targets=[], started=lift.TB_FALSE,
                              input_root=0, idle_pc=0x8014),
        active,
        lift.member_rec(h=0, kind=lift.KIND_ZERO, pc=pc, started=lift.TB_TRUE, aux0=0),
        lift.all_states_member(),
    ]
    # On increment, w = 0..2 returns to active. Only w = 3 needs
    # the separate zero target. The all-states member is never named.
    price = pot_up(0, WORD_8BIT, 0, 3, limit, 1)
    zero = price if invalid_kind else pot_const()
    return pack_cert_v2(claim, [(1, 1, 255)], members,
                        [pot_const(), pot_const(), price, zero, pot_const()],
                        wait_for_start=True, require_dmc_silent=True, max_nodes=16384,
                        input_nodes=nodes, extra_targets=targets)


class BatchTests(unittest.TestCase):
    def compare(self, rom, raw, accepted, expected=None):
        meta, pages = pack(raw)
        reference = lift.run_liftcheck(rom, raw)
        self.assertEqual(reference.returncode == 0, accepted, reference)
        if expected is not None:
            self.assertEqual(reference.stdout.strip(), expected)
        for extra in ((), ("--jobs", "1"), ("--jobs", "2")):
            for packed in (False, True):
                with self.subTest(packed=packed, extra=extra):
                    r = (invoke(rom, meta, pages, *extra) if packed else
                         lift.run_liftcheck(rom, raw, extra))
                    self.assertEqual((r.returncode, r.stdout), (reference.returncode, reference.stdout))
                    if accepted or extra != ("--jobs", "2"):
                        self.assertEqual(reference.stderr, r.stderr)
                    else:
                        self.assertIn("rejected:", r.stderr)

    def test_accepted(self):
        self.compare(gated_game(), gated_cert(), True, expected_lower())
        self.compare(lift.counter_rom(n=3), counter(2048), True)

    def test_any_initial_shifts(self):
        rom = lift.counter_rom(n=3)
        opts = ("--expect-shifts", "any")
        # The initial row is last. Checking row zero would incorrectly
        # accept both negative single-bit restrictions.
        for mask0, mask1 in ((0, 0), (1, 0), (0, 128), (255, 255)):
            root = lift.power_on_member(h=3, targets=[1])
            root["shift0"] = (0, mask0)
            root["shift1"] = (0, mask1)
            raw = lift.pack_cert(3, [(1, 1, 255)], [
                lift.all_states_member(),
                lift.nmi_entry_member(h=2, count_val=0, targets=[2]),
                lift.nmi_entry_member(h=1, count_val=1, targets=[0]),
                root,
            ], init_member=3, all_states_idx=0)
            base = lift.run_liftcheck(rom, raw)
            self.assertEqual(base.returncode, 0, base.stderr)
            self.assertNotIn("initial_shifts", base.stdout)
            meta, pages = pack(raw)
            for extra in ((), ("--jobs", "1"), ("--jobs", "2")):
                for packed in (False, True):
                    with self.subTest(masks=(mask0, mask1), args=extra, packed=packed):
                        args = opts + extra
                        got = (invoke(rom, meta, pages, *args) if packed
                               else lift.run_liftcheck(rom, raw, args))
                        if mask0 or mask1:
                            self.assertEqual(got.returncode, 1, got.stderr)
                            self.assertFalse(got.stdout)
                            self.assertIn("shift", got.stderr)
                        else:
                            self.assertEqual(got.returncode, 0, got.stderr)
                            self.assertEqual(got.stdout.strip(), base.stdout.strip() + " initial_shifts=any")

    def test_any_initial_shifts_from_start(self):
        rom, raw = gated_game(), gated_cert()
        meta, pages = pack(raw)
        opts = ("--expect-shifts", "any", "--expect-bound", "2", "--expect-flags", "3",
                "--expect-dmc-silent", "1", "--expect-goals", "0001&FF=01", "--expect-clock")
        for jobs in ("1", "2"):
            with self.subTest(jobs=jobs):
                got = invoke(rom, meta, pages, *opts, "from-start", "--jobs", jobs)
                self.assertEqual(got.returncode, 0, got.stderr)
                self.assertEqual(got.stdout.strip(), expected_lower() + " initial_shifts=any")
                wrong = lift.run_liftcheck(rom, raw, opts + ("from-power-on", "--jobs", jobs))
                self.assertEqual(wrong.returncode, 1, wrong.stderr)
                self.assertFalse(wrong.stdout)
                self.assertIn("clock convention differs", wrong.stderr)

    def test_shift_option_requires_a_valid_v1_check(self):
        opts = ("--expect-shifts", "any")
        duplicate = lift.run_liftcheck(lift.counter_rom(n=3), counter(2), opts + opts)
        self.assertEqual(duplicate.returncode, 2, duplicate.stderr)
        self.assertFalse(duplicate.stdout)
        self.assertEqual(duplicate.stderr.strip(), "rejected: duplicate option: --expect-shifts")
        for raw, args in ((counter(2), ("--expect-shifts", "0")),
                          (redirected(1), opts), (redirected(2), opts + ("--jobs", "2"))):
            got = lift.run_liftcheck(lift.counter_rom(n=3), raw, args)
            self.assertEqual(got.returncode, 1, got.stderr)
            self.assertFalse(got.stdout)
        bad = lift.run_liftcheck(gated_game(5), affine_cert(5), opts)
        self.assertEqual(bad.returncode, 1)
        self.assertIn("needs a v1 certificate", bad.stderr)

    def test_affine(self):
        rom = gated_game(5)
        for raw in (affine_cert(5), affine_cert(5, bound=6), affine_cert(5)[:-1]):
            expected = lift.run_liftcheck(rom, raw)
            got = lift.run_liftcheck(rom, raw, ("--jobs", "2"))
            self.assertEqual((got.returncode, got.stdout, got.stderr),
                             (expected.returncode, expected.stdout, expected.stderr))
        self.assertEqual(lift.run_liftcheck(rom, affine_cert(5), ("--jobs", "2")).returncode, 0)

    def test_affine_cut(self):
        rom = gated_game(9)
        for args in ((), ("--jobs", "2")):
            with self.subTest(args=args):
                run = lift.run_liftcheck(rom, cut_certificate(), args)
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertIn("accepted 5 clock=from-start flags=0x0003", run.stdout)
                for change in (dict(pc=0x8041), dict(limit=5), dict(limit=5, claim=1),
                               dict(invalid_kind=True)):
                    with self.subTest(change=change):
                        run = lift.run_liftcheck(rom, cut_certificate(**change), args)
                        self.assertNotEqual(run.returncode, 0)
                        reason = "invalid member kind" if "invalid_kind" in change else "not covered"
                        self.assertIn(reason, run.stderr)

    def test_even_and_odd(self):
        rom = lift.counter_rom(n=3)
        for i in range(3):
            with self.subTest(i=i):
                self.compare(rom, redirected(i), False)
        self.compare(rom, redirected(2, strengthen=False), True)

    def test_flags_and_files(self):
        rom, raw = gated_game(), gated_cert()
        meta, pages = pack(raw)
        for args in (["--jobs"], ["--jobs", "0"], ["--jobs", "3"],
                     ["--jobs", "-1"], ["--jobs", "2", "--jobs", "1"],
                     ["--jobs", "2", "--expect-bound", "3"]):
            self.assertNotEqual(lift.run_liftcheck(rom, raw, args).returncode, 0)
        for m, b in [(meta, pages[:-1]), (raw, pages), (meta[:-1], pages)]:
            self.assertNotEqual(invoke(rom, m, b, "--jobs", "2").returncode, 0)

def carry_pair(subtract=False, routes=(1, 2)):
    """The correct sum or difference is $ff or $00. The joined byte is unconstrained."""
    opcode, a = (0xE9, 0) if subtract else (0x69, 255)
    code = bytes([
        0xAD, 0x07, 0x20,       # LDA $2007
        0x4A,                   # LSR A, C unknown
        0xA9, a,                # LDA #a
        opcode, 0,              # ADC or SBC #0 at $8006
        0x85, 0,                # STA $00
        0x4C, 0x0A, 0x80,       # spin
    ])
    src = lift.power_on_member(1, routes)
    src.update(kind=lift.KIND_UNTIL_PC, stop_pc=0x800A)
    members = [src]
    for v in (0, 255):
        members.append(lift.member_rec(
            h=1, kind=lift.KIND_UNTIL_NMI, pc=0x800A,
            p=(4, 4), nmi_enabled=lift.TB_FALSE, nmi_pending=lift.TB_FALSE,
            ram=[(0, v, 255)], dmc_active=lift.TB_FALSE,
        ))
    members.append(lift.all_states_member())
    return lift.make_rom(code, b"\x40"), lift.pack_cert(1, [(0, 1, 255)], members)


class CarryTests(unittest.TestCase):
    def test_raw_v3_carry(self):
        # v3 keeps the v1 row layout. Append four constant potential records.
        for sub in (False, True):
            for routes in ((1, 2), (1,), (2,)):
                rom, v1 = carry_pair(sub, routes)
                v3 = v1[:4] + b"\x03\x00" + v1[6:] + bytes(4 * 80)
                for sites in ("", "8005", "8006", "adc-sbc"):
                    with self.subTest(subtract=sub, routes=routes, sites=sites):
                        args = ("--carry-at", sites) if sites else ()
                        result = lift.run_liftcheck(rom, v3, args)
                        if len(routes) == 2 and sites in ("8006", "adc-sbc"):
                            self.assertEqual(result.returncode, 0, result.stderr)
                            self.assertTrue(result.stdout.startswith("accepted 1 "))
                        else:
                            self.assertEqual(result.returncode, 1)
                            self.assertFalse(result.stdout)
                            self.assertIn("rejected:", result.stderr)

    def test_raw_v3_auto_keeps_v1_only_spelling(self):
        rom, v1 = carry_pair()
        v3 = v1[:4] + b"\x03\x00" + v1[6:] + bytes(4 * 80)
        for args in ((), ("--acc-at", "8000")):
            result = lift.run_liftcheck(rom, v3, ("--carry-at", "auto", *args))
            self.assertEqual((result.returncode, result.stdout), (1, ""))
            self.assertIn("needs a v1 certificate", result.stderr)

    def test_both_arms(self):
        for sub in (False, True):
            for routes in ((1, 2), (1,), (2,)):
                rom, raw = carry_pair(sub, routes)
                meta, pages = pack(raw)
                # LDA at $8004 preserves the unknown carry, so splitting there
                # also works. $8005 is an operand, and $8008 is too late.
                for mode in ("auto", "8006", "0x8006,8007", "8004", "8001", "8005", "8008", ""):
                    with self.subTest(subtract=sub, routes=routes, mode=mode):
                        ok = len(routes) == 2 and mode in ("auto", "8006", "0x8006,8007", "8004")
                        options = ["--carry-at", mode] if mode else []
                        for r in (lift.run_liftcheck(rom, raw, options),
                                  invoke(rom, meta, pages, "--jobs", "2", *options)):
                            self.assertEqual(r.returncode, 0 if ok else 1, r.stderr)
                            if ok:
                                self.assertTrue(r.stdout.startswith("accepted 1 "), r.stdout)
                            else:
                                self.assertEqual(r.stdout, "")
                                self.assertIn("rejected:", r.stderr)

    def test_hint_arguments(self):
        rom, raw = carry_pair()
        for option in ("0x", "10000", "-1", "8006,", "8006,0x8006", "hi"):
            r = lift.run_liftcheck(rom, raw, ("--carry-at", option))
            self.assertEqual(r.returncode, 1, r)
            self.assertEqual(r.stdout, "")
        r = lift.run_liftcheck(rom, raw, ("--carry-at", "auto", "--carry-at", "8006"))
        self.assertEqual(r.returncode, 2, r)
        r = lift.run_liftcheck(gated_game(5), affine_cert(5), ("--carry-at", "auto"))
        self.assertEqual(r.returncode, 1, r)
        self.assertIn("needs a v1 certificate", r.stderr)


def straight(code, target, *, source=None, elapsed=0, v2=False):
    """One non-root obligation, kept independent of reset and its optional tick."""
    start = 0x8040
    stop = start + len(code)
    rom = lift.make_rom(b"\x4c\x00\x80", code + bytes((0x4C, stop & 255, stop >> 8)))
    initial = lift.power_on_member(1, [])
    extra = lift.power_on_member(1, [2])
    extra.update(kind=lift.KIND_UNTIL_PC, pc=start, stop_pc=stop,
                 min_until_tick=100, shift0=(0xAA, 255), shift1=(0x55, 255))
    extra.update(source or {})
    want = lift.member_rec(
        1, lift.KIND_UNTIL_NMI, pc=stop, p=(4, 4), started=lift.TB_TRUE,
        nmi_enabled=lift.TB_FALSE, nmi_pending=lift.TB_FALSE,
        nmi_inhibit=lift.TB_FALSE, dmc_active=lift.TB_FALSE,
        min_until_tick=100 - elapsed, ram=[(1, 0, 255)],
    )
    want.update(target)
    if v2:
        members = [initial, extra, want, lift.all_states_member()]
        return rom, pack_cert_v2(1, [(1, 1, 255)], members, [pot_const()] * len(members),
                                 require_dmc_silent=True)
    raw = lift.pack_cert(1, [(1, 1, 255)], [initial, extra, want, lift.all_states_member()],
                         require_dmc_silent=True)
    return rom, raw


class StraightTests(unittest.TestCase):
    def check_step(self, accepted, code, target, *, reason=None, **kw):
        rom, raw = straight(code, target, **kw)
        meta, pages = pack(raw)
        for r in (lift.run_liftcheck(rom, raw),
                  invoke(rom, meta, pages, "--jobs", "2")):
            self.assertEqual(r.returncode, 0 if accepted else 1, r.stderr)
            if accepted:
                self.assertTrue(r.stdout.startswith("accepted 1 "), r.stdout)
            else:
                self.assertIn("rejected:", r.stderr)
                self.assertEqual(r.stdout, "")
                if reason is not None:
                    self.assertIn(reason, r.stderr)

    def check_edge(self, accepted, base, index, target, *, elapsed=7, op=0xB9, ram=None):
        # A trailing NOP forces the instruction's successor to be used.
        code = bytes((op, base & 255, base >> 8, 0xEA))
        src = {"x" if op in (0xBD, 0xFE) else "y": index}
        if ram is not None:
            src["ram"] = ram
        self.check_step(accepted, code, target, elapsed=elapsed, source=src)
        rom, raw = straight(code, target, source=src, elapsed=elapsed, v2=True)
        r = lift.run_liftcheck(rom, raw)
        self.assertEqual(r.returncode, 0 if accepted else 1, r.stderr)
        if accepted:
            self.assertTrue(r.stdout.startswith("accepted 1 "), r.stdout)
        else:
            self.assertIn("rejected:", r.stderr)
            self.assertEqual(r.stdout, "")

    def test_indexed_read_wrap(self):
        # Y in {0,16} reads $fff0 ($ea in this ROM) or $0000 ($eb).
        # In the second case a dummy read of $ff00 precedes the RAM read.
        ram = [(0, 0xEB, 255), (1, 0, 255)]
        post = dict(a=(0xEA, 0xFE))
        for op in (0xB9, 0xBD):
            with self.subTest(op=op):
                kw = dict(op=op, ram=ram)
                self.check_edge(True, 0xFFF0, (0, 239), post, **kw)
                self.check_edge(False, 0xFFF0, (0, 239), post, elapsed=6, **kw)
                for exact in (0xEA, 0xEB):
                    self.check_edge(False, 0xFFF0, (0, 239), dict(a=(exact, 255)), **kw)
        # Both possible operands are in RAM. A masked byte must stay masked.
        ram = [(0, 0, 0xF8), (1, 0, 255)]
        self.check_edge(True, 0xFFF0, (16, 254), dict(a=(0, 0xF8)), ram=ram)
        self.check_edge(False, 0xFFF0, (16, 254), dict(a=(0, 255)), ram=ram)
        self.check_edge(False, 0xFFF0, (16, 254), {}, elapsed=6, ram=ram)

    def test_indexed_read_last_page(self):
        # The high byte alone cannot determine whether there is a carry.
        for elapsed in (5, 6):
            self.check_edge(elapsed == 6, 0xFF9A, (0, 254), dict(a=(0xEA, 255)),
                            elapsed=elapsed)
        ram = [(1, 0, 255), (0x700, 0xA0, 255), (0x701, 0xA1, 255)]
        self.check_edge(True, 0x1F00, (0, 254), dict(a=(0xA0, 254)), ram=ram, elapsed=6)
        self.check_edge(False, 0x1F00, (0, 254), dict(a=(0xA0, 255)), ram=ram, elapsed=6)

    def test_indexed_read_unsupported(self):
        # Keep the target weak enough to accept any value or cycle count.
        for base, idx in ((0x1FFF, (0, 254)), (0x4015, (0, 254)), (0x4020, (0, 254)),
                          (0x7FFF, (1, 253))):
            # In the last case both effective addresses are PRG, but
            # the preliminary reads of $7f00 and $7f02 are unmapped.
            with self.subTest(base=base):
                self.check_edge(False, base, idx, {}, elapsed=100)
        for op in (0x99, 0xFE):
            self.check_edge(False, 0xFFF0, (0, 239), {}, elapsed=100, op=op)

    def test_register_run(self):
        # LDA #$81, ASL A, TAX, INX, TAY, CLC, ADC #8, NOP.
        code = bytes.fromhex("a9 81 0a aa e8 a8 18 69 08 ea")
        target = dict(a=(10, 255), x=(3, 255), y=(2, 255),
                      shift0=(0xAA, 255), shift1=(0x55, 255))
        self.check_step(True, code, target, elapsed=16)
        for bad in (dict(a=(9, 255)), dict(x=(2, 255)), dict(y=(3, 255)),
                    dict(shift0=(0, 255)), dict(min_until_tick=85)):
            with self.subTest(bad=bad):
                self.check_step(False, code, {**target, **bad}, elapsed=16)

    def test_stop_and_guard(self):
        # Check a stop on the first immediate instruction. A missed stop
        # would let the spin loop hide an invalid target.
        self.check_step(True, b"\xa9\x31", dict(a=(49, 255)), elapsed=2)
        self.check_step(False, b"\xa9\x31", dict(a=(48, 255)), elapsed=2)
        # CLI followed by SEI still exposes a boundary with IRQ unmasked.
        self.check_step(False, b"\x58\x78", {}, elapsed=4)
        # Unknown strobe loses precision. A pending interrupt can change control flow.
        self.check_step(False, b"\xea\xea", dict(shift0=(0xAA, 255)), elapsed=4,
                        source=dict(strobe=lift.TB_ANY))
        self.check_step(False, b"\xea\xea", {}, elapsed=4,
                        source=dict(nmi_pending=lift.TB_TRUE))

    def test_shift_and_tick(self):
        # An enabled tick that is already covered by this same node
        # must preserve both the source bound and the real successor.
        src = dict(strobe=lift.TB_ANY, vblank=lift.TB_ANY, min_until_tick=0)
        post = dict(min_until_tick=0, a=(5, 255))
        self.check_step(True, b"\xa9\x05\xea", post, source=src)
        self.check_step(False, b"\xa9\x05\xea", {**post, "a": (4, 255)}, source=src)
        self.check_step(False, b"\xa9\x05\xea", {**post, "min_until_tick": 1}, source=src)
        # When strobe can be high, a precise shift register is unjustified.
        for shift, val in (("shift0", 0xAA), ("shift1", 0x55)):
            self.check_step(False, b"\xa9\x05\xea", {**post, shift: (val, 255)}, source=src)

    def test_zero_page_reads(self):
        # LDA $ff, EOR $00 and LDX $ff each use one data cycle.
        code = bytes.fromhex("a5 ff 45 00 a6 ff ea")
        for mask in (255, 240, 0):
            with self.subTest(mask=mask):
                ram = [(0, 0x10, 255), (1, 0, 255)]
                if mask:
                    ram.append((255, 0x42 & mask, mask))
                src = dict(ram=ram)
                post = dict(a=(0x52 & mask, mask), x=(0x42 & mask, mask))
                self.check_step(True, code, post, source=src, elapsed=11)
                self.check_step(False, code, post, source=src, elapsed=10)
                self.check_step(False, code, {**post, "x": (0x43, 255)}, source=src, elapsed=11)

    def test_zero_page_indexed_reads(self):
        # LDA ($fd + X) mod 256, LDY ($ff + X) mod 256,
        # LDX ($ff + Y) mod 256. The base bytes are different.
        code = bytes.fromhex("b5 fd b4 ff b6 ff ea")
        for mask in (0, 0xF0, 255):
            with self.subTest(mask=mask):
                ram = [(1, 0, 255), (4, 6, 255), (5, 9, 255)]
                if mask:
                    ram.append((2, 0x57 & mask, mask))
                src = dict(x=(5, 255), ram=sorted(ram + [
                    (253, 7, 255), (254, 7, 255), (255, 7, 255)]))
                post = dict(a=(0x57 & mask, mask), x=(9, 255), y=(6, 255))
                self.check_step(True, code, post, source=src, elapsed=14)
                self.check_step(False, code, post, source=src, elapsed=13)
                for reg in ("a", "x", "y"):
                    self.check_step(False, code, {**post, reg: (7, 255)}, source=src, elapsed=14)

    def test_zero_page_indexed_partial_index(self):
        # A partly known X must still cover both addresses, $ff and $00.
        src = dict(x=(0, 254), ram=[(0, 0xA5, 255), (1, 0, 255), (255, 0xA4, 255)])
        code = bytes.fromhex("b5 ff ea")
        self.check_step(True, code, dict(a=(0, 0)), source=src, elapsed=6)
        for val in (0xA4, 0xA5):
            self.check_step(False, code, dict(a=(val, 255)), source=src, elapsed=6)

    def test_zero_page_rmw(self):
        # Opcode, old byte, new byte, N/Z/C after the operation. Carry starts set.
        cases = ((0x06, 0x81, 0x02, 1), (0x46, 1, 0, 3), (0x26, 0x80, 1, 1),
                 (0x66, 2, 0x81, 128), (0xE6, 255, 0, 3), (0xC6, 0, 255, 129))
        for op, old, new, nzc in cases:
            with self.subTest(op=op):
                src = dict(p=(0x25, 255), ram=[(1, 0, 255), (255, old, 255)])
                code = bytes((op, 255, 0xEA))
                flags = (nzc | 4, 0x87)
                want = dict(p=flags, ram=[(1, 0, 255), (255, new, 255)])
                self.check_step(True, code, want, source=src, elapsed=7)
                self.check_step(False, code, want, source=src, elapsed=6)
                self.check_step(False, code, dict(ram=src["ram"]), source=src, elapsed=7)
                wrong = dict(p=(flags[0] ^ 1, flags[1]))
                self.check_step(False, code, wrong, source=src, elapsed=7)

    def test_zero_page_rmw_mask_and_goal(self):
        # ASL makes bit zero known even with the low nibble unknown.
        code = bytes.fromhex("06 ff ea")
        src = dict(ram=[(1, 0, 255), (255, 0x80, 0xF0)])
        for mask, ok in ((0xE1, True), (0xE3, False)):
            want = dict(p=(5, 5), ram=[(1, 0, 255), (255, 0, mask)])
            self.check_step(ok, code, want, source=src, elapsed=7)
        # INC reaches the goal. DEC would erase it before the stop PC.
        self.check_step(False, bytes.fromhex("e6 01 c6 01 ea"), {}, elapsed=12)

    def test_memory_rmw_addresses(self):
        # INC $fd,X wraps in zero page. Absolute INC and both forms
        # of INC abs,X see $0002 through its mirror at $1802. The
        # crossing indexed read visits $1702 first. $fffd + 5 uses
        # the general path with a 16-bit wrap to $0002.
        for code, x, cycles in (("f6 fd", 5, 6), ("ee 02 18", 0, 6),
                                ("fe 00 18", 2, 7), ("fe fd 17", 5, 7),
                                ("fe fd ff", 5, 7)):
            with self.subTest(code=code):
                src = dict(x=(x, 255), ram=[(1, 0, 255), (2, 255, 255),
                                            (0xFD, 13, 255), (0x702, 21, 255)])
                want = dict(p=(6, 0x86), ram=[(1, 0, 255), (2, 0, 255),
                                              (0xFD, 13, 255), (0x702, 21, 255)])
                program = bytes.fromhex(code + " ea")
                self.check_step(True, program, want, source=src, elapsed=cycles + 2)
                self.check_step(False, program, want, source=src, elapsed=cycles + 1)
                self.check_step(False, program, dict(ram=src["ram"]), source=src,
                                elapsed=cycles + 2)

    def test_memory_rmw_controls(self):
        # ASL loses a known bit on its way through the mirror.
        src = dict(x=(5, 255), ram=[(1, 0, 255), (2, 0x80, 0xF0)])
        code = bytes.fromhex("1e fd 17 ea")
        for mask, ok in ((0xE1, True), (0xE3, False)):
            want = dict(p=(5, 5), ram=[(1, 0, 255), (2, 0, mask)])
            self.check_step(ok, code, want, source=src, elapsed=9)
        # A partial X cannot preserve both old values.
        src = dict(x=(0, 254), ram=[(1, 0, 255), (2, 7, 255), (3, 7, 255)])
        code = bytes.fromhex("fe 02 00 ea")
        self.check_step(True, code, {}, source=src, elapsed=9)
        for addr in (2, 3):
            self.check_step(False, code, dict(ram=[(addr, 7, 255)]), source=src, elapsed=9)
        # A device write cannot be treated as a mirrored RAM update.
        # INC $1ffc,X with X=4 reaches $2000, making NMI enable unknown.
        src = dict(x=(4, 255))
        code = bytes.fromhex("fe fc 1f ea")
        self.check_step(True, code, dict(nmi_enabled=lift.TB_ANY), source=src, elapsed=9)
        self.check_step(False, code, {}, source=src, elapsed=9)
        # An RMW at $4016 is outside the safe instruction predicate.
        for code in ("ee 16 40 ea", "fe 12 40 ea"):
            self.check_step(False, bytes.fromhex(code), {}, source=src, elapsed=10)
        # An intermediate goal still terminates the obligation.
        self.check_step(False, bytes.fromhex("fe fd 17 de fd 17 ea"), {}, source=src,
                        elapsed=16, reason="goal may hold before bound reaches zero")

    def test_zero_page_stores(self):
        # STA $ff replaces both bits and mask, STX $00 and STY $02
        # do the same. LDA $08ff must see the new value through a mirror.
        code = bytes.fromhex("85 ff 86 00 84 02 ad ff 08 ea")
        for mask in (0, 0xF0, 255):
            with self.subTest(mask=mask):
                value = (0x54 & mask, mask)
                src = dict(a=value, x=(7, 255), y=(9, 255),
                           ram=[(0, 0, 255), (1, 0, 255), (2, 1, 255), (255, 0x24, 255)])
                ram = [(0, 7, 255), (1, 0, 255), (2, 9, 255)]
                post = dict(a=value, ram=ram + ([(255, *value)] if mask else []))
                self.check_step(True, code, post, source=src, elapsed=15)
                self.check_step(False, code, post, source=src, elapsed=14)
                for addr, old in ((0, 0), (2, 1), (255, 0x24)):
                    wrong = sorted([(1, 0, 255), (addr, old, 255)])
                    self.check_step(False, code, dict(ram=wrong), source=src, elapsed=15)
                self.check_step(False, code, dict(a=(0x24, 255)), source=src, elapsed=15)

    def test_zero_page_store_rechecks_goal(self):
        # Starting with RAM[1] zero, writing one already reaches the goal.
        # A following store would write zero again before the stop.
        code = bytes.fromhex("a9 01 85 01 a9 00 85 01 ea")
        self.check_step(False, code, dict(a=(0, 255)), elapsed=12,
                        reason="goal may hold before bound reaches zero")
        safe = bytes.fromhex("a9 02 85 01 a9 00 85 01 ea")
        self.check_step(True, safe, dict(a=(0, 255)), elapsed=12)

    def test_absolute_indexed_ram_stores(self):
        # STA writes through a RAM mirror. The provisional read must not
        # modify $1702, and a load at $0002 must observe the final write.
        for op, reg in ((0x9D, "x"), (0x99, "y")):
            for base in (0x17FD, 0x1800, 0xFFFD):
                idx = 2 if base == 0x1800 else 5
                for mask in (0, 0xF0, 255):
                    with self.subTest(op=op, base=base, mask=mask):
                        value = (0x5C & mask, mask)
                        src = dict(a=value, ram=[(1, 0, 255), (2, 3, 255), (0x702, 9, 255)])
                        src[reg] = (idx, 255)
                        # Clear A before reading it back. $fffd + 5 wraps
                        # to $0002 and exercises the general bus.
                        code = bytes((op, base & 255, base >> 8, 0xA9, 0, 0xA5, 2, 0xEA))
                        ram = [(1, 0, 255), (0x702, 9, 255)]
                        if mask:
                            ram.insert(1, (2, *value))
                        post = dict(a=value, ram=ram)
                        self.check_step(True, code, post, source=src, elapsed=12)
                        self.check_step(False, code, post, source=src, elapsed=11)
                        self.check_step(False, code, dict(a=(3, 255)), source=src, elapsed=12)

    def test_absolute_indexed_store_controls(self):
        for op, reg in ((0x9D, "x"), (0x99, "y")):
            with self.subTest(op=op):
                # $1ffc + 4 controls NMI. No RAM-only shortcut is valid.
                code = bytes((op, 0xFC, 0x1F, 0xEA))
                src = {"a": (128, 255), reg: (4, 255)}
                self.check_step(True, code, dict(nmi_enabled=lift.TB_TRUE), source=src, elapsed=7)
                self.check_step(False, code, {}, source=src, elapsed=7)
                # First store wins, second store would erase the win.
                store = bytes((op, 0xFD, 0x17))
                code = b"\xa9\x01" + store + b"\xa9\x00" + store + b"\xea"
                self.check_step(False, code, {}, source={reg: (4, 255)}, elapsed=16)
                # Either $0102 or $0103 may change. A precise claim about
                # the old value at either address must fail.
                src = {"a": (128, 255), reg: (0, 254),
                       "ram": [(1, 0, 255), (258, 0, 255), (259, 0, 255)]}
                code = bytes((op, 2, 1, 0xEA))
                self.check_step(True, code, {}, source=src, elapsed=7)
                for addr in (258, 259):
                    self.check_step(False, code, dict(ram=[(addr, 0, 255)]), source=src, elapsed=7)

    def test_absolute_ram_stores(self):
        # STA $1fff, STX $0800 and STY $1002. Both the bits and
        # masks must change. The load sees the new value through $07ff.
        code = bytes.fromhex("8d ff 1f 8e 00 08 8c 02 10 ad ff 07 ea")
        for mask in (0, 0xF0, 255):
            with self.subTest(mask=mask):
                value = (0x54 & mask, mask)
                src = dict(a=value, x=(7, 255), y=(9, 255),
                           ram=[(0, 0, 255), (1, 0, 255), (2, 1, 255), (2047, 0x24, 255)])
                ram = [(0, 7, 255), (1, 0, 255), (2, 9, 255)]
                post = dict(a=value, ram=ram + ([(2047, *value)] if mask else []))
                self.check_step(True, code, post, source=src, elapsed=18)
                self.check_step(False, code, post, source=src, elapsed=17)
                for addr, old in ((0, 0), (2, 1), (2047, 0x24)):
                    wrong = sorted([(1, 0, 255), (addr, old, 255)])
                    self.check_step(False, code, dict(ram=wrong), source=src, elapsed=18)
                self.check_step(False, code, dict(a=(0x24, 255)), source=src, elapsed=18)

    def test_absolute_store_rechecks_goal(self):
        # Starting with RAM[1] zero, writing one already reaches the goal.
        # A following store would write zero again before the stop.
        code = bytes.fromhex("a9 01 8d 01 18 a9 00 8d 01 18 ea")
        self.check_step(False, code, dict(a=(0, 255)), elapsed=14,
                        reason="goal may hold before bound reaches zero")
        safe = bytes.fromhex("a9 02 8d 01 18 a9 00 8d 01 18 ea")
        self.check_step(True, safe, dict(a=(0, 255)), elapsed=14)

    def test_implied_and_accumulator_chain(self):
        # LDX #$ff, TXS, INX, TXA, ASL, SEC, ROL, TAY, DEY, TSX,
        # LSR, ROR and NOP. The last rotate shifts the carry into A.
        code = bytes.fromhex("a2 ff 9a e8 8a 0a 38 2a a8 88 ba 4a 6a ea")
        post = dict(a=(128, 255), x=(255, 255), y=(0, 255),
                    s=(255, 255), p=(0x84, 0x87))
        self.check_step(True, code, post, elapsed=26)
        for key in post:
            value, mask = post[key]
            bad = {**post, key: (value ^ 1, mask)}
            self.check_step(False, code, bad, elapsed=26)

    def test_read_flags_across_modes(self):
        # LDA #$7f, CLC, ADC $ff, SBC $1ffe, CMP #1 and NOP.
        # The sum is $80 with carry clear. The subtraction yields zero.
        # The compare leaves V set and clears C and Z.
        code = bytes.fromhex("a9 7f 18 65 ff ed fe 1f c9 01 ea")
        src = dict(ram=[(1, 0, 255), (255, 1, 255), (0x7FE, 127, 255)])
        post = dict(a=(0, 255), p=(0xC4, 0xC7))
        self.check_step(True, code, post, source=src, elapsed=15)
        for flag in (1, 2, 64, 128):
            bad = dict(post, p=(0xC4 ^ flag, 0xC7))
            self.check_step(False, code, bad, source=src, elapsed=15)

    def test_zero_page_write_and_increment(self):
        # A load must see the result of the store and the increment.
        code = bytes.fromhex("a9 fe 85 ff e6 ff a5 ff ea")
        post = dict(a=(255, 255), ram=[(1, 0, 255), (255, 255, 255)])
        self.check_step(True, code, post, elapsed=15)
        self.check_step(False, code, {**post, "a": (254, 255)}, elapsed=15)

    def test_absolute_read_mirrors(self):
        # LDA $1fff, LDX $07ff, LDY $8040 (the opcode byte), NOP.
        code = bytes.fromhex("ad ff 1f ae ff 07 ac 40 80 ea")
        for mask in (0, 0xF0, 255):
            with self.subTest(mask=mask):
                value = (0x53 & mask, mask)
                ram = [(1, 0, 255)]
                if mask:
                    ram.append((0x7FF, *value))
                src = dict(ram=ram)
                post = dict(a=value, x=value, y=(0xAD, 255), ram=ram)
                self.check_step(True, code, post, source=src, elapsed=14)
                self.check_step(False, code, post, source=src, elapsed=13)
                for wrong in (dict(a=(0x52, 255)), dict(y=(0xAC, 255))):
                    self.check_step(False, code, {**post, **wrong}, source=src, elapsed=14)

    def test_indirect_y_reads(self):
        # The high byte for ($ff),Y comes from $00. Using $0100
        # instead would return $aa. The real operand is mirrored RAM.
        code = bytes.fromhex("b1 ff ea")
        for mask in (0xF0, 0xFF):
            value = (0x53 & mask, mask)
            ram = [(0, 0x1F, 255), (1, 0, 255), (2, 0xAA, 255),
                   (255, 0, 255), (256, 0, 255), (0x702, *value)]
            src = dict(ram=ram, y=(2, 255))
            post = dict(a=value, ram=ram, y=(2, 255))
            self.check_step(True, code, post, source=src, elapsed=7)
            self.check_step(False, code, post, source=src, elapsed=6)
            self.check_step(False, code, dict(a=(0xAA, 255)), source=src, elapsed=7)
        # ($20),Y addresses $8040, the instruction itself in PRG.
        code = bytes.fromhex("b1 20 ea")
        src = dict(y=(2, 255), ram=[(1, 0, 255), (32, 0x3E, 255), (33, 0x80, 255)])
        self.check_step(True, code, dict(a=(0xB1, 255)), source=src, elapsed=7)
        self.check_step(False, code, dict(a=(0x20, 255)), source=src, elapsed=7)

    def test_indirect_y_fallback(self):
        # Crossing from $07ff to $0800 costs one more read.
        code = bytes.fromhex("b1 20 ea")
        src = dict(y=(1, 255), ram=[(0, 0x45, 255), (1, 0, 255),
                                   (32, 255, 255), (33, 7, 255), (0x7FF, 0x67, 255)])
        self.check_step(True, code, dict(a=(0x45, 255)), source=src, elapsed=8)
        self.check_step(False, code, dict(a=(0x45, 255)), source=src, elapsed=7)
        self.check_step(False, code, dict(a=(0x67, 255)), source=src, elapsed=8)
        # A partial Y selects two distinct bytes. Neither exact target suffices.
        src = dict(y=(0, 254), ram=[(1, 0, 255), (32, 0x40, 255), (33, 0, 255),
                                   (64, 4, 255), (65, 5, 255)])
        for value in (4, 5):
            self.check_step(False, code, dict(a=(value, 255)), source=src, elapsed=8)

    def test_indexed_absolute_reads(self):
        # LDA $1f00,X ends at $1fff, LDX $803f,Y reads the first opcode.
        code = bytes.fromhex("bd 00 1f be 3f 80 ea")
        for mask in (0, 0xF0, 255):
            with self.subTest(mask=mask):
                value = (0x73 & mask, mask)
                ram = [(1, 0, 255)]
                if mask:
                    ram.append((0x7FF, *value))
                src = dict(x=(255, 255), y=(1, 255), ram=ram)
                post = dict(a=value, x=(0xBD, 255), y=(1, 255), ram=ram)
                self.check_step(True, code, post, source=src, elapsed=10)
                self.check_step(False, code, post, source=src, elapsed=9)
                for wrong in (dict(a=(0x72, 255)), dict(x=(0xBE, 255))):
                    self.check_step(False, code, {**post, **wrong}, source=src, elapsed=10)

    def test_indexed_absolute_fallback(self):
        # Crossing to $0800 costs one extra read, then uses RAM[0].
        code = bytes.fromhex("bd ff 07 ea")
        src = dict(x=(1, 255), ram=[(0, 0x45, 255), (1, 0, 255), (0x7FF, 0x67, 255)])
        self.check_step(True, code, dict(a=(0x45, 255)), source=src, elapsed=7)
        self.check_step(False, code, dict(a=(0x45, 255)), source=src, elapsed=6)
        self.check_step(False, code, dict(a=(0x67, 255)), source=src, elapsed=7)
        # The two possible X values select distinct low bits of A.
        code = bytes.fromhex("bd 20 00 ea")
        src = dict(x=(0, 254), ram=[(1, 0, 255), (32, 4, 255), (33, 5, 255)])
        self.check_step(True, code, dict(a=(4, 254)), source=src, elapsed=7)
        for value in (4, 5):
            self.check_step(False, code, dict(a=(value, 255)), source=src, elapsed=7)

    def test_absolute_fallback(self):
        # STA to the third mirror and read back through the second.
        code = bytes.fromhex("a9 62 8d 00 10 ae 00 08 ea")
        post = dict(x=(0x62, 255), ram=[(0, 0x62, 255), (1, 0, 255)])
        self.check_step(True, code, post, elapsed=12)
        self.check_step(False, code, {**post, "x": (0, 255)}, elapsed=12)

    def test_stack_push_pull(self):
        # The next NOP makes both the stack effect and the exact cycle count observable.
        for sp in (0, 0xFD, 0xFF):
            for op, value in ((0x48, 0x81), (0x08, 0x34)):
                with self.subTest(op=op, sp=sp):
                    code = bytes((op, 0xEA))
                    src = dict(a=(0x81, 255), s=(sp, 255))
                    ram = [(1, 0, 255), (0x100 + sp, value, 255)]
                    post = dict(a=(0x81, 255), p=(0x24, 255), s=((sp - 1) & 255, 255), ram=ram)
                    self.check_step(True, code, post, source=src, elapsed=5)
                    self.check_step(False, code, post, source=src, elapsed=4)
                    bad = [ram[0], (0x100 + sp, value ^ 16, 255)]
                    self.check_step(False, code, {**post, "ram": bad}, source=src, elapsed=5)
            for op, value, a, p in ((0x68, 0, 0, 0x26), (0x68, 0x80, 0x80, 0xA4),
                                    (0x28, 0xDD, 0x51, 0xED)):
                with self.subTest(op=op, sp=sp, value=value):
                    code = bytes((op, 0xEA))
                    after = (sp + 1) & 255
                    ram = [(1, 0, 255), (0x100 + after, value, 255)]
                    src = dict(a=(0x51, 255), s=(sp, 255), ram=ram)
                    post = dict(a=(a, 255), p=(p, 255), s=(after, 255), ram=ram)
                    self.check_step(True, code, post, source=src, elapsed=6)
                    self.check_step(False, code, post, source=src, elapsed=5)
                    self.check_step(False, code, {**post, "p": (p ^ 2, 255)}, source=src, elapsed=6)

    def test_stack_masks(self):
        # PLA retains known bits and a known sign, without deciding the unknown low bits.
        ram = [(1, 0, 255), (0x100, 0xA0, 0xF0)]
        src = dict(s=(255, 255), ram=ram)
        post = dict(s=(0, 255), ram=ram, a=(0xA0, 0xF0), p=(0xA4, 255))
        self.check_step(True, b"\x68\xea", post, source=src, elapsed=6)
        self.check_step(False, b"\x68\xea", {**post, "a": (0xA0, 255)}, source=src, elapsed=6)
        # A whole push and pull restore the stack pointer, even across the wrap.
        src = dict(s=(0, 255), a=(0xA0, 0xF0))
        code = bytes.fromhex("48 a9 00 68 ea")
        self.check_step(True, code, post, source=src, elapsed=11)
        self.check_step(False, code, {**post, "s": (255, 255)}, source=src, elapsed=11)
        for op, elapsed in ((0x48, 5), (0x08, 5), (0x68, 6), (0x28, 6)):
            self.check_step(False, bytes((op, 0xEA)), {}, source={"s": (0, 254)}, elapsed=elapsed)

    def test_subroutine_calls(self):
        # At $8040, JSR $8045 pushes $8042, high byte first.
        code = bytes.fromhex("20 45 80 a9 55 a9 2a ea")
        for sp in (0, 1, 0xFD, 0xFF):
            with self.subTest(sp=sp):
                hi = 0x100 + sp
                lo = 0x100 + ((sp - 1) & 255)
                ram = sorted([(1, 0, 255), (hi, 0x80, 255), (lo, 0x42, 255)])
                src = dict(s=(sp, 255))
                post = dict(s=((sp - 2) & 255, 255), a=(0x2A, 255), ram=ram)
                self.check_step(True, code, post, source=src, elapsed=10)
                self.check_step(False, code, post, source=src, elapsed=9)
                for addr in (hi, lo):
                    bad = [(i, val ^ (i == addr), mask) for i, val, mask in ram]
                    self.check_step(False, code, {**post, "ram": bad}, source=src, elapsed=10)
                # JSR, LDA #$55, RTS, JMP $8049 and NOP. Both writes must feed RTS.
                round_trip = bytes.fromhex("20 46 80 4c 49 80 a9 55 60 ea")
                back = dict(s=(sp, 255), a=(0x55, 255), ram=ram)
                self.check_step(True, round_trip, back, source=src, elapsed=19)
                self.check_step(False, round_trip, back, source=src, elapsed=18)
        self.check_step(False, code, {}, source=dict(s=(0, 254)), elapsed=10)

    def test_subroutine_returns(self):
        # RTS skips LDA #$77, then executes LDA #$2a and NOP.
        # Pulling from S=$fe crosses the stack-page wrap between bytes.
        code = bytes.fromhex("60 a9 77 a9 2a ea")
        for sp in (0xFD, 0xFE, 0xFF, 0):
            with self.subTest(sp=sp):
                lo = 0x100 + ((sp + 1) & 255)
                hi = 0x100 + ((sp + 2) & 255)
                ram = sorted([(1, 0, 255), (lo, 0x42, 255), (hi, 0x80, 255)])
                src = dict(s=(sp, 255), ram=ram)
                post = dict(s=((sp + 2) & 255, 255), a=(0x2A, 255), ram=ram)
                self.check_step(True, code, post, source=src, elapsed=10)
                self.check_step(False, code, post, source=src, elapsed=9)
                self.check_step(False, code, {**post, "s": (sp, 255)}, source=src, elapsed=10)
        # An unknown pointer or either missing return byte cannot justify the same step.
        for s, lo_mask, hi_mask in ((254, 255, 255), (255, 254, 255), (255, 255, 254)):
            with self.subTest(masks=(s, lo_mask, hi_mask)):
                src = dict(s=(0, s), ram=[(1, 0, 255), (257, 0x42, lo_mask), (258, 0x80, hi_mask)])
                self.check_step(False, code, {}, source=src, elapsed=10)
        # A return through $ffff wraps out of PRG and fails the execution guard.
        src = dict(ram=[(1, 0, 255), (0x1FE, 255, 255), (0x1FF, 255, 255)])
        self.check_step(False, code, {}, source=src, elapsed=10)

    def test_branches_and_jumps(self):
        # Two taken branches and an absolute jump skip three loads.
        chain = bytes.fromhex("a9 00 f0 02 a9 77 a2 02 d0 02 a2 88 4c 51 80 a2 35 ea")
        # DEX takes the backwards branch twice and falls through once.
        loop = bytes.fromhex("a2 03 ca d0 fd 8a ea")
        # A taken branch at $80fd crosses a page into $8101.
        across = b"\x4c\xfd\x80" + b"\xea" * (0xFD - 0x43) + b"\xd0\x02\xa9\x07\xea"
        for code, x, cycles in ((chain, 2, 15), (loop, 0, 20), (across, 0, 9)):
            with self.subTest(cycles=cycles):
                want = dict(x=(x, 255), a=(0, 255))
                self.check_step(True, code, want, elapsed=cycles)
                self.check_step(False, code, want, elapsed=cycles - 1)
                self.check_step(False, code, {**want, "a": (7, 255)}, elapsed=cycles)
        # A jump into RAM still has an unsafe next instruction.
        self.check_step(False, bytes.fromhex("4c 00 00 ea"), {}, elapsed=5)

    def test_branch_pages(self):
        # https://www.nesdev.org/6502_cpu.txt (relative addressing).
        # A jump at the destination sends control past the original
        # branch. Both loops terminate at the trailing NOP.
        backward = b"\x4c\x00\x81" + b"\xea" * (0xFD - 0x43)
        backward += bytes.fromhex("4c 02 81 d0 fb ea")
        # At $80fe the post-operand PC is $8100. The backwards hop
        # crosses even though opcode and destination share a page.
        back_edge = b"\x4c\xfe\x80" + b"\xea" * (0xFB - 0x43)
        back_edge += bytes.fromhex("4c 00 81 d0 fb ea")
        # The same post-operand PC has no crossing to $8102.
        forward = b"\x4c\xfe\x80" + b"\xea" * (0xFE - 0x43)
        forward += bytes.fromhex("d0 02 a9 07 ea")
        for code, cycles in ((backward, 12), (back_edge, 12), (forward, 8)):
            with self.subTest(length=len(code), cycles=cycles):
                self.check_step(True, code, dict(a=(0, 255)), elapsed=cycles)
                self.check_step(False, code, dict(a=(0, 255)), elapsed=cycles - 1)
                self.check_step(False, code, dict(a=(7, 255)), elapsed=cycles)
        # A negative offset that leaves PRG still fails the execution guard.
        self.check_step(False, bytes.fromhex("d0 80 ea"), {}, elapsed=6)

    def test_unknown_branch_keeps_both_paths(self):
        # BEQ may skip LDA #7. Neither singleton covers both successors.
        code = bytes.fromhex("f0 02 a9 07 ea")
        src = dict(p=(4, 4))
        self.check_step(True, code, dict(a=(0, 248)), source=src, elapsed=6)
        for a in (0, 7):
            with self.subTest(a=a):
                self.check_step(False, code, dict(a=(a, 255)), source=src, elapsed=6)


def observer_counter(extra_count=42):
    """Append a paid row so the price and deadline branches are observable."""
    nodes, refs = lift.build_pad0_bit_dag(start_targets=[3], no_start_targets=[1, 2])
    rows = [
        lift.power_on_member(h=2, targets=[1, 2], started=lift.TB_FALSE),
        lift.nmi_entry_member(2, 0, [], started=lift.TB_FALSE, input_root=0, idle_pc=0x8014),
        lift.nmi_entry_member(1, 0, [3], idle_pc=0x8014),
        lift.all_states_member(),
        lift.nmi_entry_member(1, extra_count, [3], idle_pc=0x8014),
    ]
    return lift.pack_cert(2, [(1, 1, 255)], rows, all_states_idx=3, wait_for_start=True,
                          require_dmc_silent=True, max_nodes=16384, input_nodes=nodes,
                          extra_targets=refs)


class ObservationTests(unittest.TestCase):
    def flags(self, event="0000&FF=2A", through=1, price=2):
        return ("--observe", event, "--observe-through", str(through), "--observe-price", str(price))

    def test_both_gates_on_the_original_plan(self):
        rom, raw = gated_game(), observer_counter()
        meta, pages = pack(raw)
        base = lift.run_liftcheck(rom, raw)
        self.assertEqual(base.returncode, 0, base.stderr)
        self.assertEqual(base.stdout.strip(), expected_lower())
        for jobs in ("1", "2"):
            for packed in (False, True):
                for b, d, ok in ((0, 2, True), (1, 1, True), (1, 2, False)):
                    with self.subTest(jobs=jobs, packed=packed, through=b, price=d):
                        args = (*self.flags(through=b, price=d), "--jobs", jobs,
                                "--expect-shifts", "any", "--expect-bound", "2",
                                "--expect-goals", "0001&FF=01")
                        got = (invoke(rom, meta, pages, *args) if packed
                               else lift.run_liftcheck(rom, raw, args))
                        if ok:
                            self.assertEqual(got.returncode, 0, got.stderr)
                            note = f" initial_shifts=any event=0000&FF=2A through={b} conditional_l_min={d+1}"
                            self.assertEqual(got.stdout.strip(), expected_lower() + note)
                        else:
                            self.assertEqual(got.returncode, 1)
                            self.assertIn("goal may hold", got.stderr)
                            self.assertFalse(got.stdout)

    def test_never_publish_a_partial_check_as_acceptance(self):
        rom, raw = gated_game(), gated_cert()
        # A hit while stepping the free row can occur even when no
        # positive member has count one at its own entry.
        for value in ("00", "01"):
            hit = self.flags("0000&FF=" + value, price=1)
            got = lift.run_liftcheck(rom, raw, hit)
            self.assertEqual(got.returncode, 1, got.stderr)
            self.assertIn("goal may hold", got.stderr)
            self.assertFalse(got.stdout)
        # The irrelevant row is skipped for this event but must still
        # pass the original check. Starting at one can reach the goal.
        bad = observer_counter(1)
        for x in ((), self.flags(price=1)):
            got = lift.run_liftcheck(rom, bad, x)
            self.assertEqual(got.returncode, 1, got.stderr)
            self.assertIn("goal may hold", got.stderr)
            self.assertFalse(got.stdout)

    def test_observation_request_limits(self):
        rom, raw = gated_game(), gated_cert()
        flags = self.flags()
        for args in (flags[:2], flags[2:], flags[:-2], flags + flags[:2],
                     self.flags(through=2), self.flags(through=4294967295),
                     self.flags("0100&FF=00"), self.flags("0000&01=02"),
                     self.flags("0001&FF=01,0000&FF=00"),
                     flags + ("--expect-bound", "3"), flags + ("--expect-goals", "0000&FF=2A")):
            with self.subTest(args=args):
                got = lift.run_liftcheck(rom, raw, args)
                self.assertNotEqual(got.returncode, 0, got.stdout)
                self.assertIn("rejected:", got.stderr)
                self.assertFalse(got.stdout)
        for other, cert in ((lift.counter_rom(n=3), counter(2)), (gated_game(5), affine_cert(5))):
            got = lift.run_liftcheck(other, cert, flags)
            self.assertEqual(got.returncode, 1, got.stderr)
            self.assertFalse(got.stdout)
        # Both endpoints are inclusive and d+1 is a 64-bit result.
        got = lift.run_liftcheck(rom, raw, self.flags("0001&FF=01", price=4294967295))
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertTrue(got.stdout.strip().endswith("through=1 conditional_l_min=4294967296"))


class PageOffsetTests(unittest.TestCase):
    def test_equivalent_units(self):
        cases = [(gated_game(), gated_cert()), (gated_game(), observer_counter())]
        cases.extend((lift.counter_rom(n=3), counter(n)) for n in (31, 32, 33, 65, 2048))
        for rom, raw in cases:
            with self.subTest(size=len(raw)):
                a, v1 = pack(raw)
                b, v2 = pack(raw, page_offsets=True)
                self.assertEqual(v1[4:8], bytes([1, 0, 5, 0]))
                self.assertEqual(v2[4:8], bytes([2, 0, 5, 5]))
                self.assertEqual(v1[8:], v2[8:])
                goals, rows = struct.unpack_from("<II", a, 24)
                for j in range(rows):
                    off = 64 + 4 * goals + 56 * j + 36
                    start, n = struct.unpack_from("<IH", a, off)
                    page, length = struct.unpack_from("<IH", b, off)
                    self.assertEqual(length, n)
                    self.assertEqual(page * 32, start if n else 0)
                reference = lift.run_liftcheck(rom, raw)
                self.assertEqual(reference.returncode, 0, reference.stderr)
                for args in ((), ("--jobs", "2")):
                    for meta, data in ((a, v1), (b, v2)):
                        actual = invoke(rom, meta, data, *args)
                        self.assertEqual(actual.returncode, 0, actual.stderr)
                        self.assertEqual(actual.stdout, reference.stdout)

    def test_large_offsets_must_not_wrap(self):
        # Page 2^27 would silently alias page zero if scaled as a u32.
        # No enormous directory is needed to discriminate the two cases.
        rom = lift.counter_rom(n=3)
        meta, pages = pack(counter(65), page_offsets=True)
        pos = 64 + 4 + 36
        self.assertEqual(struct.unpack_from("<IH", meta, pos), (0, 65))
        self.assertEqual(invoke(rom, meta, pages).returncode, 0)
        bad = []
        for start in (1 << 27, 1 << 28, 1 << 31, 0xffffffff):
            copy = bytearray(meta)
            struct.pack_into("<I", copy, pos, start)
            bad.append((copy, pages))
        for version, width, shift in ((1, 5, 5), (2, 5, 0), (2, 6, 5), (2, 5, 1), (3, 5, 5)):
            data = bytearray(pages)
            struct.pack_into("<HBB", data, 4, version, width, shift)
            bad.append((meta, data))
        bad.extend(((meta, pages[:7]), (meta, pages[:-1]), (meta, pages + bytes(1))))
        for m, p in bad:
            for args in ((), ("--jobs", "2")):
                result = invoke(rom, m, p, *args)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn("accepted ", result.stdout)
                self.assertIn("rejected:", result.stderr)

    def test_paged_event(self):
        raw = observer_counter()
        opts = ("--observe", "0000&FF=2A", "--observe-through", "1",
                "--observe-price", "1", "--jobs", "2", "--expect-shifts", "any")
        old = invoke(gated_game(), *pack(raw), *opts)
        new = invoke(gated_game(), *pack(raw, page_offsets=True), *opts)
        self.assertEqual(old.returncode, 0, old.stderr)
        self.assertEqual((new.returncode, new.stdout), (0, old.stdout), new.stderr)

    def test_page_converter_cli(self):
        import subprocess
        import sys
        import tempfile
        from pathlib import Path

        raw = counter(65)
        tool = Path(__file__).resolve().parents[1] / "tools/liftcheck/pack.py"
        with tempfile.TemporaryDirectory() as td:
            src, meta, blocks = (Path(td) / f for f in ("x.rlft", "m.rlft", "p.rblk"))
            src.write_bytes(raw)
            cmd = [sys.executable, "-B", tool, "--page-offsets", src, meta, blocks]
            subprocess.run(cmd, capture_output=True, check=True, timeout=10)
            self.assertEqual((meta.read_bytes(), blocks.read_bytes()), pack(raw, page_offsets=True))
            self.assertEqual(src.read_bytes(), raw)


class VisitTests(unittest.TestCase):
    def logged(self, pads, *args, reject=False):
        import subprocess
        import tempfile
        from pathlib import Path

        from harness import ines
        from test_witness import program

        with tempfile.TemporaryDirectory() as directory:
            rom, movie = (Path(directory) / s for s in ("keys.nes", "pads.raw"))
            rom.write_bytes(ines(program()))
            movie.write_bytes(bytes(pads))
            cmd = [lift.LIFTCHECK, "witness", rom, movie, "16", "1", "17", "1", *args]
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        self.assertEqual(proc.returncode, int(reject), proc.stderr + proc.stdout)
        if reject:
            self.assertEqual(proc.stdout, "")
            self.assertIn("rejected:", proc.stderr)
        else:
            self.assertEqual(proc.stderr, "")
            self.assertTrue(proc.stdout.startswith("witness "))
            return proc.stdout.strip()

    def test_visits_preserve_revisits_and_final(self):
        # READ in test_witness keeps the A bits of the two pads in $10,$11.
        # A,B,A is a real return. A,A in the filtered stream contracts.
        raw = [0, 0, 0, 8, 1, 0, 0, 0, 0, 1, 1, 1, 0, 0]
        for base in ((), ("--also", "17", "1", "0", "238", "255", "1")):
            receipt = self.logged(raw, *base)
            self.assertIn("frames=6 last=5 start=1 billed=5", receipt)
            for guard, pair, result in (
                ("0010&00=00", "10 11", "0000,0100,0000,0001,0101"),
                ("0010&00=00", "11 10", "0000,0001,0000,0100,0101"),
                ("0010&01=00", "10 11", "0000,0001"),
                ("0010&01=01,0011&FF=01", "10 11", "0101"),
                ("0010&01=01,0011&FF=01,0000&FF=01", "10 11", "none"),
            ):
                high, low = pair.split()
                log = self.logged(raw, *base, "--visits", guard, high, low)
                self.assertEqual(log, receipt + f" filter={guard} high=00{high} low=00{low} visits={result}")

    def test_visits_zero_charge_and_unused_suffix(self):
        args = ("--visits", "0011&FF=01", "10", "11")
        got = self.logged([1, 1, 0, 8], *args)
        self.assertEqual(got, self.logged([1, 1], *args))
        self.assertIn("frames=1 last=0 start=none billed=0", got)
        self.assertTrue(got.endswith("visits=0101"))
        self.logged([0, 0], *args, reject=True)
        self.logged([1, 1, 0], *args, reject=True)

    def test_bad_visit_requests(self):
        good = "0010&FF=00"
        for bad in ("", "x", "0800&FF=00", "0010&01=02", ",".join([good] * 4)):
            self.logged([1, 1], "--visits", bad, "10", "11", reject=True)
        for high, low in (("800", "0"), ("0", "800"), ("", "0"), ("z", "10")):
            self.logged([1, 1], "--visits", good, high, low, reject=True)
        self.logged([1, 1], "--visits", good, "10", "11", "--cycles", reject=True)


def opening_game(cut=6, *, wait=True, force=True, pose=1, extra=()):
    """Every success must have passed a paid interrupt with a single count."""
    dag, targets = lift.build_pad0_bit_dag(start_targets=[2, 3], no_start_targets=[1, 2])
    free = lift.TB_FALSE
    paid = lift.TB_TRUE
    members = [
        lift.power_on_member(h=5, targets=[1, 2], started=free),
        lift.nmi_entry_member(5, 0, [], started=free, input_root=0, idle_pc=0x8014),
        lift.nmi_entry_member(4, 0, [], started=paid, input_root=0, idle_pc=0x8014),
        lift.nmi_entry_member(cut, pose, [4], started=paid if force else lift.TB_ANY, idle_pc=0x8014),
        lift.all_states_member(),
        *extra,
    ]
    return lift.pack_cert(5, [(1, 1, 255)], members, wait_for_start=wait, all_states_idx=4,
                          require_dmc_silent=True, max_nodes=16384,
                          input_nodes=dag, extra_targets=targets)


class CheckpointTests(unittest.TestCase):
    args = ("--via", "0000&FF=01,0001&FF=00", "--expect-before", "5",
            "--expect-clock", "from-start", "--expect-flags", "3",
            "--expect-goals", "0001&FF=01", "--expect-shifts", "any")

    def test_actual_checkpoint_is_not_a_global_receipt(self):
        import hashlib

        rom = gated_game()
        for delay, height in ((1, 6), (2, 3)):
            raw = opening_game(height)
            meta, pages = pack(raw)
            args = (*self.args, "--via-delay", str(delay))
            for report in (lift.run_liftcheck(rom, raw, args), invoke(rom, meta, pages, *args)):
                self.assertEqual(report.returncode, 0, report.stderr)
                self.assertFalse(report.stderr)
                self.assertEqual(report.stdout.strip(), (
                    f"via before=5 clock=from-start flags=0x0003 goals=0001&FF=01 "
                    f"checkpoint=0000&FF=01,0001&FF=00 entry_l_min={delay} "
                    f"prg_len=16384 prg_sha256={hashlib.sha256(rom[16:16+16384]).hexdigest()} initial_shifts=any"))
                self.assertNotIn("accepted", report.stdout)
                self.assertNotIn("bound", report.stdout)
            ordinary = lift.run_liftcheck(rom, raw)
            self.assertEqual(ordinary.returncode, 1)
            self.assertFalse(ordinary.stdout)

    def test_faster_win_that_never_visits_the_requested_guard(self):
        # This reset path writes the goal immediately, then loops without
        # enabling NMI. Byte zero never changes, even during the first frame.
        import subprocess
        import tempfile
        from pathlib import Path
        from test_witness import LIFTCHECK

        rom = bytearray(gated_game())
        rom[16:23] = bytes.fromhex("A9 01 85 01 4C 04 80")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)
            (path / "fast.nes").write_bytes(rom)
            (path / "one.raw").write_bytes(bytes([8, 0]))
            movie = subprocess.run([LIFTCHECK, "witness", path / "fast.nes", path / "one.raw",
                                    "0", "0", "1", "1"], text=True, capture_output=True, timeout=30)
            self.assertEqual(movie.returncode, 0, movie.stderr)
            self.assertIn("billed=1 ", movie.stdout)
            self.assertIn("ram[0]=0 ram[1]=1", movie.stdout)
        raw = opening_game()
        meta, pages = pack(raw)
        for report in (lift.run_liftcheck(bytes(rom), raw, self.args),
                       invoke(bytes(rom), meta, pages, *self.args)):
            self.assertEqual(report.returncode, 1, report.stderr)
            self.assertFalse(report.stdout)
            self.assertIn("goal may hold", report.stderr)

    def test_reject_unpaid_or_inconsistent_exits(self):
        for raw in (opening_game(force=False), opening_game(pose=2), opening_game(wait=False)):
            report = lift.run_liftcheck(gated_game(), raw, self.args)
            self.assertEqual(report.returncode, 1, report.stdout)
            self.assertFalse(report.stdout)
        for tag in ("0000&FF=02", "0100&FF=00", "0000&00=00", "0000&FF=01,0001&FF=01", "0800&FF=00"):
            report = lift.run_liftcheck(gated_game(), opening_game(), ("--via", tag))
            self.assertNotEqual(report.returncode, 0, tag)
            self.assertFalse(report.stdout)

    def test_never_mix_verdicts(self):
        for args in (("--expect-before", "5"), ("--via-delay", "1"), ("--via", "0000&FF=01", "--jobs", "2"),
                     (*self.args, "--via-delay", "0"), (*self.args, "--via-delay", "5"),
                     (*self.args, "--expect-bound", "5"),
                     ("--via", "0000&FF=01", "--expect-before", "4"),
                     (*self.args, "--observe", "0000&FF=01", "--observe-through", "1", "--observe-price", "1")):
            report = lift.run_liftcheck(gated_game(), opening_game(), args)
            self.assertNotEqual(report.returncode, 0, args)
            self.assertFalse(report.stdout)


def waiting_game(**decoy):
    """The first increment must reach the reset loop before a second increment."""
    dag, targets = lift.build_pad0_bit_dag(start_targets=[4, 5], no_start_targets=[3, 4])
    free, paid = lift.TB_FALSE, lift.TB_TRUE

    def handler(cost, started):
        node = lift.nmi_entry_member(cost, 0, [], started=started, input_root=0, idle_pc=0x8014)
        # Starting inside an interrupt, UNTIL_RTI would first wait
        # for another NMI. Stop at the current return instead.
        node["kind"] = lift.KIND_UNTIL_PC
        node["stop_pc"] = 0x8014
        return node

    def loop(cost, started, count):
        return lift.member_rec(
            h=cost, started=started, kind=lift.KIND_UNTIL_NMI, pc=0x8014,
            s=(255, 255), p=(4, 4) if count else (0xA4, 255),
            nmi_enabled=paid, nmi_pending=free, nmi_inhibit=free, strobe=free, dmc_active=free,
            min_until_tick=1, ram=[(0, count, 255), (1, 0, 255)], default_targets=[1, 2])

    members = [
        lift.power_on_member(h=5, targets=[1, 2], started=free),
        handler(5, free), handler(4, paid),
        loop(5, free, 0), loop(4, paid, 0), loop(6, paid, 1),
    ]
    if decoy:
        # Keep the real route and its targets unchanged. A second eligible
        # candidate has to be checked even if the movie never uses that row.
        extra = loop(6, paid, 1)
        extra.update(decoy)
        members.append(extra)
    members.append(lift.all_states_member())
    return lift.pack_cert(5, [(1, 1, 255)], members, wait_for_start=True,
                          require_dmc_silent=True, max_nodes=16384,
                          input_nodes=dag, extra_targets=targets)


class WaitingTests(unittest.TestCase):
    args = ("--via-idle", *CheckpointTests.args[1:])

    def test_frame_receipt(self):
        rom = gated_game()
        raw = waiting_game()
        meta, pages = pack(raw)
        for report in (lift.run_liftcheck(rom, raw, self.args), invoke(rom, meta, pages, *self.args)):
            self.assertEqual(report.returncode, 0, report.stderr)
            self.assertFalse(report.stderr)
            self.assertTrue(report.stdout.startswith("via before=5 "))
            self.assertIn(" checkpoint=0000&FF=01,0001&FF=00 ", report.stdout)
            self.assertTrue(report.stdout.strip().endswith(" initial_shifts=any sampled=frame"))
            self.assertNotIn("accepted", report.stdout)
            self.assertNotIn("bound", report.stdout)

    def test_frame_admission(self):
        rom = gated_game()
        for name, change in [
            ("NMI disabled", dict(nmi_enabled=lift.TB_FALSE)),
            ("pending NMI", dict(nmi_pending=lift.TB_TRUE)),
            ("no tick delay", dict(min_until_tick=0)),
            ("IRQ enabled", dict(p=(0, 4))),
            ("unknown IRQ", dict(p=(0, 0))),
            ("wrong opcode", dict(pc=0x8015)),
            ("RAM", dict(pc=0x0014)),
            ("end of ROM", dict(pc=0xFFFE)),
        ]:
            with self.subTest(name=name):
                self.cpu_only(rom, waiting_game(**change))

    def cpu_only(self, rom, raw):
        cpu = lift.run_liftcheck(rom, raw, CheckpointTests.args)
        self.assertEqual(cpu.returncode, 0, cpu.stderr)
        self.assertNotIn("sampled=", cpu.stdout)
        sample = lift.run_liftcheck(rom, raw, self.args)
        self.assertEqual(sample.returncode, 1, sample.stdout)
        self.assertFalse(sample.stdout)
        self.assertIn("checkpoint", sample.stderr)

    def test_jump_destination_and_conflicting_options(self):
        rom = bytearray(gated_game())
        # A separate candidate with a jump one byte past itself. The real
        # waiting instruction remains available to all interior paths.
        rom[16+0x180:16+0x183] = bytes.fromhex("4C 81 81")
        self.cpu_only(bytes(rom), waiting_game(pc=0x8180))
        for key in ("--via", "--via-idle"):
            report = lift.run_liftcheck(bytes(rom), waiting_game(), (*self.args, key, self.args[1]))
            self.assertNotEqual(report.returncode, 0)
            self.assertFalse(report.stdout)


def release_row(h, count, started=lift.TB_TRUE):
    # Cut immediately before RTI. The return PC and interrupt mask
    # are carried through the stack back to the stationary JMP.
    row = lift.nmi_entry_member(h, count, [1, 2], started=started, idle_pc=0x8014)
    # Also cover longer release sequences before RTI. With just
    # one cycle left a new interrupt could preempt those instructions.
    row.update(pc=0x806B, p=(4, 4), min_until_tick=300)
    return row


def release_game(*extra):
    free, paid = lift.TB_FALSE, lift.TB_TRUE
    dag, targets = lift.build_pad0_bit_dag(start_targets=[4, 5], no_start_targets=[3, 4])

    def enter(h, bit):
        row = lift.nmi_entry_member(h, 0, [], started=bit, input_root=0, idle_pc=0x8014)
        row.update(kind=lift.KIND_UNTIL_PC, stop_pc=0x806B)
        return row

    rows = [lift.power_on_member(h=5, targets=[1, 2], started=free),
            enter(5, free), enter(4, paid), release_row(5, 0, free),
            release_row(4, 0), release_row(6, 1), *extra, lift.all_states_member()]
    return lift.pack_cert(5, [(1, 1, 255)], rows, wait_for_start=True, require_dmc_silent=True,
                          max_nodes=16384, input_nodes=dag, extra_targets=targets)


class ReleaseTests(unittest.TestCase):
    args = (*CheckpointTests.args, "--via-delay", "1", "--persist", "0x806B")

    def submit(self, raw, *, rom=None, packed=False, args=None, ok=False):
        if rom is None:
            rom = gated_game()
        if args is None:
            args = self.args
        result = invoke(rom, *pack(raw), *args) if packed else lift.run_liftcheck(rom, raw, args)
        if not ok:
            self.assertNotEqual(result.returncode, 0, result.stdout)
            self.assertFalse(result.stdout)
            self.assertIn("rejected:", result.stderr)
            return
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(result.stderr)
        self.assertTrue(result.stdout.startswith("via before=5 "))
        self.assertIn(" checkpoint=0000&FF=01,0001&FF=00 entry_l_min=1 ", result.stdout)
        self.assertTrue(result.stdout.strip().endswith(" sampled=frame"))
        self.assertNotIn("lower=", result.stdout)
        return result.stdout.strip()

    def test_release_to_fixed_point(self):
        # No tick before RTI on the actual guard. The additional
        # guard also needs closure under an immediate tick.
        tick = dict(release_row(6, 1), min_until_tick=0, nmi_enabled=lift.TB_FALSE)
        for packed in (False, True):
            self.submit(release_game(), packed=packed, ok=True)
            self.submit(release_game(tick), packed=packed, ok=True)
        extended = bytearray(gated_game())
        extended[16 + 0x6B:16 + 0x70] = bytes.fromhex("ad0220 ea 40")
        self.submit(release_game(tick), rom=bytes(extended), ok=True)

    def test_release_requires_closure(self):
        for change in [dict(nmi_pending=lift.TB_TRUE), dict(p=(0, 4)), dict(p=(0, 0)),
                       dict(min_until_tick=0), dict(dmc_active=lift.TB_ANY),
                       dict(min_until_tick=0, nmi_enabled=lift.TB_FALSE, vblank=lift.TB_FALSE)]:
            with self.subTest(change=change):
                self.submit(release_game(dict(release_row(6, 1), **change)))
        # A transient change before the original value returns must fail.
        for code in (bytes.fromhex("e600 c600 40"), bytes.fromhex("ea") * 33 + bytes([0x40])):
            rom = bytearray(gated_game())
            rom[16 + 0x6B:16 + 0x6B + len(code)] = code
            raw = release_game()
            cpu = lift.run_liftcheck(bytes(rom), raw, self.args[:-2])
            self.assertEqual(cpu.returncode, 0, cpu.stderr)
            self.submit(raw, rom=bytes(rom))

    def test_release_requires_selected_cut(self):
        for args in (self.args[:-1] + ("0x806A",), self.args[:-1] + ("65536",),
                     self.args + ("--persist", "0x806B"), ("--persist", "0x806B"),
                     ("--via-idle", *self.args[1:]), (*CheckpointTests.args, *self.args[-2:]),
                     self.args + ("--segment", "file", "--remaining", "1")):
            with self.subTest(args=args):
                self.submit(release_game(), args=args)

    def test_release_priced_alternative(self):
        from pathlib import Path
        import tempfile
        from test_lift_v3 import pack_cert_v3, pot_v3

        # With NMI disabled this extra guard releases to a closed JMP.
        # Price its entire sentinel, including the surplus over the floor.
        alt = dict(release_row(6, 2), nmi_enabled=lift.TB_FALSE)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "alternative.rlft"
            args = (*self.args, "--otherwise", str(path))
            path.write_bytes(b"")
            self.submit(release_game(alt), args=args)
            tail = [lift.all_states_member(), dict(alt, default_targets=[0])]
            path.write_bytes(pack_cert_v3(0, [(1, 1, 255)], tail, [pot_v3()] * 2,
                                          all_states_idx=0, wait_for_start=True, require_dmc_silent=True))
            for packed in (False, True):
                out = self.submit(release_game(alt), packed=packed, args=args, ok=True)
                self.assertTrue(out.endswith(" alternatives=priced sampled=frame"))
                self.submit(release_game(dict(alt, h=7)), packed=packed, args=args)
            self.submit(release_game(alt))
            self.submit(release_game(), args=args)
            self.submit(release_game(dict(release_row(6, 3), nmi_enabled=lift.TB_FALSE)), args=args)


def gap_tail(*, height=3, alternative=None, marker=1, goals=((1, 1, 255),), swapped=False, split=False):
    from test_lift_v3 import pack_cert_v3, pot_v3

    # RTI, one tick, then count once per NMI. Include the fallback
    # before the NMI continuation rows, in order of prefix admissions.
    next_slot = 2 if alternative is None else 3
    rows = [lift.all_states_member(), dict(release_row(height, marker), default_targets=[next_slot])]
    if alternative is not None:
        rows.append(dict(alternative, default_targets=[0]))
        if swapped:
            rows[1], rows[2] = rows[2], rows[1]
    rows.extend([lift.nmi_entry_member(2, marker, [next_slot, next_slot + 1], idle_pc=0x8014),
                 lift.nmi_entry_member(1, marker + 1, [0], idle_pc=0x8014)])
    if split:
        rows[-1].update(kind=lift.KIND_UNTIL_PC, stop_pc=0, default_targets=[])
    return pack_cert_v3(0, goals, rows, [pot_v3()] * len(rows), all_states_idx=0,
                        wait_for_start=True, require_dmc_silent=True, max_nodes=16384)


class GapTests(unittest.TestCase):
    args = (*CheckpointTests.args, "--via-delay", "1", "--gap-site", "0x806B")

    def submit(self, tail, *rows, rom=None, args=None, packed=False, price="3", ok=False, then=None):
        from pathlib import Path
        import tempfile

        if rom is None:
            rom = gated_game(n=5)
        raw = release_game(*rows)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "roots.rlft"
            path.write_bytes(tail)
            opts = (*(self.args if args is None else args), "--segment", str(path), "--remaining", price)
            if then is not None:
                last = Path(folder) / "last.rlft"
                last.write_bytes(then)
                opts += ("--then", "1", "1", str(last))
            result = invoke(rom, *pack(raw), *opts) if packed else lift.run_liftcheck(rom, raw, opts)
            if not ok:
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertFalse(result.stdout)
                self.assertIn("rejected:", result.stderr)
                return
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertFalse(result.stderr)
            self.assertTrue(result.stdout.startswith("segment lower=4 before=5 "))
            self.assertIn(" checkpoint=0000&FF=01,0001&FF=00 entry_l_min=1 remaining=3 ", result.stdout)
            self.assertIn(" sampled=frame gap_site=0x806B elapsed_min=2", result.stdout)

            if then is not None:
                self.assertTrue(result.stdout.strip().endswith(" elapsed_min=2 parts=1+2+1"))

    def test_gap_spans_a_chain(self):
        first = gap_tail(split=True)
        self.submit(first, then=SegmentTests.piece(2, 1), ok=True)
        self.submit(first, then=SegmentTests.piece(3, 1))
        self.submit(first)

    def test_paid_frame_gap(self):
        alt = dict(release_row(6, 2), nmi_enabled=lift.TB_FALSE)
        for packed in (False, True):
            self.submit(gap_tail(), packed=packed, ok=True)
            self.submit(gap_tail(alternative=alt), alt, packed=packed, ok=True)
            self.submit(gap_tail(alternative=alt), dict(alt, h=7), packed=packed)
            self.submit(gap_tail(alternative=alt, swapped=True), alt, packed=packed)
            self.submit(gap_tail(), alt, packed=packed)

    def test_gap_is_tied_to_this_admission(self):
        self.submit(gap_tail(), price="4")
        self.submit(gap_tail(), price="1")
        self.submit(gap_tail(marker=2))
        self.submit(gap_tail(goals=[(2, 1, 255)]))
        self.submit(gap_tail(), args=(*self.args[:-1], "0x806A"))
        self.submit(gap_tail(), args=(*self.args, "--gap-site", "0x806B"))
        self.submit(gap_tail(), args=(*self.args, "--persist", "0x806B"))
        self.submit(gap_tail(), args=("--via-idle", *self.args[1:]))
        result = lift.run_liftcheck(gated_game(n=5), release_game(), self.args)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertFalse(result.stdout)

    def test_gap_requires_stable_marker(self):
        # The same return state and suffix price cannot justify a
        # frame marker lost at an intermediate instruction boundary.
        rom = bytearray(gated_game(n=5))
        rom[16 + 0x6B:16 + 0x70] = bytes.fromhex("e600 c600 40")
        self.submit(gap_tail(), rom=bytes(rom))


def continuation(*, height=3, count=1, wait=True, silent=True, missing=False, goals=((1, 1, 255),),
                 ticks=20000, pose=lift.TB_TRUE, shift=False):
    from test_lift_v3 import pack_cert_v3, pot_v3

    # Index zero is the universal terminal; the paid suffix does not
    # claim a separate power-on price.  The first checkpoint is slot 1.
    rows = [lift.all_states_member()]
    if not missing:
        root = lift.nmi_entry_member(height, count, [1, 2], started=pose, idle_pc=0x8014)
        root["min_until_tick"] = ticks
        if shift:
            root["shift0"] = (0, 1)
        rows += [root, lift.nmi_entry_member(2, 2, [2, 3], idle_pc=0x8014),
                 lift.nmi_entry_member(1, 3, [0], idle_pc=0x8014)]
    return pack_cert_v3(0, goals, rows, [pot_v3()] * len(rows), all_states_idx=0,
                        wait_for_start=wait, require_dmc_silent=silent, max_nodes=16384)


class SegmentTests(unittest.TestCase):
    def check(self, tail, r="3", d="2", *, packed=False, rom=None, raw=None, opts=None, extra=(),
              ok=False, status=1, branch=None, diagnostic=None):
        from pathlib import Path
        import tempfile

        if raw is None:
            raw = opening_game(3)
        if rom is None:
            rom = gated_game(n=5)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "suffix.rlft"
            path.write_bytes(tail)
            if branch is not None:
                opts = ("--via", branch, *CheckpointTests.args[2:], "--via-delay", d, "--otherwise", str(path))
            if opts is None:
                opts = (*CheckpointTests.args, "--via-delay", d, "--segment", str(path), "--remaining", r)
            args = (*opts, *extra)
            if packed:
                report = invoke(rom, *pack(raw), *args)
            else:
                report = lift.run_liftcheck(rom, raw, args)
            if ok:
                self.assertEqual(report.returncode, 0, report.stderr)
                self.assertFalse(report.stderr)
            else:
                self.assertEqual(report.returncode, status, report.stdout + report.stderr)
                self.assertFalse(report.stdout)
                self.assertIn("rejected:", report.stderr)
                if diagnostic is not None:
                    self.assertIn(diagnostic, report.stderr)
            return report.stdout.strip()

    @staticmethod
    def piece(count, price, *, exit_price=None, exit_count=None, shift=False, started=lift.TB_TRUE,
              wait=True, silent=True, goals=((1, 1, 255),), change=None, copies=1, variable=False):
        from test_lift_v3 import pack_cert_v3, pot_v3, slot_bin

        targets = [0] if exit_price is None else [1, 2]
        root = lift.nmi_entry_member(price, count, targets, started=started, idle_pc=0x8014)
        if shift:
            root["shift0"] = (0, 1)
        rows = [lift.all_states_member(), root]
        if exit_price is not None:
            out = lift.nmi_entry_member(exit_price, count + 1 if exit_count is None else exit_count,
                                        [], idle_pc=0x8014)
            out.update(kind=lift.KIND_UNTIL_PC, stop_pc=0)
            rows.extend([out] * copies)
        if change is not None:
            rows[-1] = dict(rows[-1], **change)
        pots = [pot_v3()] * len(rows)
        if variable:
            pots[-1] = pot_v3(slot0=slot_bin(2, 1, 0, 0xFFFF, 0, 255), div0=1)
        return pack_cert_v3(0, goals, rows, pots, all_states_idx=0, wait_for_start=wait,
                            require_dmc_silent=silent, max_nodes=16384)

    def pieces(self, first, *others, **kw):
        from pathlib import Path
        import tempfile

        with tempfile.TemporaryDirectory() as folder:
            args = []
            for i, (count, residual, data) in enumerate(others):
                path = Path(folder) / ("part%d.rlft" % i)
                path.write_bytes(data)
                args.extend(("--then", str(count), str(residual), str(path)))
            return self.check(first, extra=tuple(args), **kw)

    @staticmethod
    def counting_book(end=5):
        """From the interrupt with a count of 1 to the store that meets the goal, in one book.

        A frame without the button leaves the count as it is. So a row's price goes by
        its count only, and the frames until the store are at least end - 2."""
        from tests.test_lift_book import CELL_X, NOT_ZERO, UNKNOWN, ZERO, IRQ_OFF, Row, exact
        from tests.test_lift_joint import Contract, Joint, Side

        COUNT, DONE, BITS, STACK = 0, 1, 2, [0x1FD, 0x1FE, 0x1FF]
        on = {"enabled": lift.TB_TRUE}

        def row(name, pc, count, g, **more):
            return Row(name, pc, g, {COUNT: exact(count), DONE: exact(0), **more.pop("ram", {})}, **on, **more)

        rows, exits = [], []
        for k in range(1, end):
            clock = iter(range(20000, 0, -100))

            def inner(name, pc, count=k, **more):
                pushed = {STACK[0]: IRQ_OFF, STACK[1]: exact(0x14), STACK[2]: exact(0x80)}
                return row(f"{name} {k}", pc, count, 9 + k, ram=pushed, s=0xFC, wait=next(clock), **more)

            rows += [inner("start", 0x8040), inner("high", 0x8042, a=exact(1)),
                     inner("zero", 0x8045, strobe=lift.TB_TRUE),
                     inner("low", 0x8047, a=exact(0), strobe=lift.TB_TRUE),
                     inner("clear", 0x804A), inner("four", 0x804C)]
            for x in range(4, 0, -1):
                left, less = [(CELL_X, x)], [(CELL_X, x - 1)]
                rows += [inner(f"read {x}", 0x804E, ones=left), inner(f"bit {x}", 0x8051, ones=left),
                         inner(f"carry {x}", 0x8053, ones=left), inner(f"push {x}", 0x8054, ones=left),
                         inner(f"next {x}", 0x8056, ones=left, cuts=[CELL_X]),
                         inner(f"again {x}", 0x8057, ones=less, p=NOT_ZERO if x > 1 else ZERO)]
            rows += [inner("bits", 0x8059), inner("last", 0x805B), inner("pressed", 0x805D),
                     inner("count", 0x805F), inner("load", 0x8061, k + 1),
                     inner("compare", 0x8063, k + 1, a=exact(k + 1)),
                     inner("enough", 0x8065, k + 1, p=NOT_ZERO if k + 1 < end else ZERO)]
            if k + 1 == end:
                exits = [inner("goal", 0x8067, end)]
            rows += [row(f"back {k}", 0x806B, k, 8 + k, s=0xFC, wait=16000,
                         ram={STACK[0]: IRQ_OFF, STACK[1]: exact(0x14), STACK[2]: exact(0x80)}),
                     row(f"wait {k}", 0x8014, k, 8 + k, s=0xFF, inhibit=lift.TB_ANY),
                     row(f"due {k}", 0x8014, k, 9 + k, s=0xFF, inhibit=lift.TB_ANY, pending=lift.TB_TRUE)]
        # Set x is {x}, and the last two are {0} for the goal byte and all bytes.
        sets = [{x} for x in range(5)] + [{0}, set(range(256))]
        book = Contract(rows[0], [COUNT, BITS, *STACK], exits, rows)
        kinds = {c: 6 for c in range(2048)} | {DONE: 5}
        return Joint([Side([book], {DONE})], sets, [], kinds, [], cell=DONE, bonds=[(1, [0], [2])])

    def test_books_under_the_segment(self):
        from pathlib import Path
        import tempfile
        from tests.test_lift_joint import pack_joint
        from test_lift_v3 import pack_cert_v3, pot_v3

        def tail(h):
            # Member 1 has no rows of its own that would do: it goes on through the book.
            rows = [lift.all_states_member(), lift.nmi_entry_member(h, 1, [0], idle_pc=0x8014),
                    lift.member_rec(h=0, kind=lift.KIND_ZERO, started=lift.TB_TRUE, aux0=0, aux1=0)]
            return pack_cert_v3(0, [(1, 1, 255)], rows, [pot_v3()] * 3, all_states_idx=0, wait_for_start=True,
                                require_dmc_silent=True, max_nodes=16384)

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "books.rltj"

            def check(joint, h=3, **kw):
                path.write_bytes(pack_joint(joint))
                return self.check(tail(h), extra=("--joint", str(path)), **kw)

            good = self.counting_book()
            for packed in (False, True):
                msg = check(good, ok=True, packed=packed)
                self.assertTrue(msg.startswith("segment lower=5 before=5 "), msg)
            self.check(tail(3))                 # the member alone does not hold
            check(good, h=4, diagnostic="link to a book")
            bad = self.counting_book()
            k = bad.sides[0].contracts[0]
            del k.rows[k.at("load 2")]
            check(bad, diagnostic="successor without a row")
            bad = self.counting_book()
            bad.sides[0].cells.clear()
            check(bad, diagnostic="fact without an owner")
            check(good, opts=(*GapTests.args, "--segment", "suffix", "--remaining", "3"), status=1)
            check(good, opts=(*CheckpointTests.args, "--via-delay", "2"),
                  diagnostic="--joint needs a raw v3 certificate, or --via with --segment")

    def test_two_handoffs(self):
        first = self.piece(1, 3, exit_price=2)
        mid = self.piece(2, 2, exit_price=1)
        last = self.piece(3, 1)
        for packed in (False, True):
            msg = self.pieces(first, (1, 2, mid), (1, 1, last), ok=True, packed=packed)
            self.assertTrue(msg.startswith("segment lower=5 before=5 "))
            self.assertTrue(msg.endswith(" initial_shifts=any parts=2+1+1+1"))
        # Two exits are checked independently, even when the first covers
        # every successor. Each file numbers its roots from one.
        many = self.piece(1, 3, exit_price=2, copies=2)
        self.pieces(many, (2, 2, mid), (1, 1, last))
        self.pieces(first, (1, 2, mid), (1, 1, last[:-1]))
        self.pieces(first, (1, 2, mid))
        self.check(first)

    def test_locate_a_failed_join(self):
        first = self.piece(1, 3, exit_price=2)
        mid = self.piece(2, 2, exit_price=1)
        last = self.piece(3, 1, shift=True)
        for packed in (False, True):
            self.pieces(first, (1, 2, mid), (1, 1, last), packed=packed,
                        diagnostic="[handoff table=1 row=2 pc=")
            self.check(continuation(height=2), packed=packed,
                       diagnostic="[prefix coverage table=prefix row=")
            self.check(continuation(shift=True), packed=packed,
                       diagnostic="[step table=0 row=1 pc=$8014")

    def test_handoff_coverage(self):
        first = self.piece(1, 3, exit_price=2)
        mid = self.piece(2, 2, exit_price=1)
        last = self.piece(3, 1)
        for bad in (dict(shift=True), dict(wait=False), dict(silent=False), dict(started=lift.TB_ANY),
                    dict(goals=[(1, 2, 255)]), dict(change={"min_until_tick": 20001})):
            with self.subTest(changes=bad):
                self.pieces(first, (1, 2, mid), (1, 1, self.piece(3, 1, **bad)))
        # An open row must itself be explicit, started, positive and flat.
        for change in (dict(h=1), dict(h=0), dict(started=lift.TB_ANY), dict(stop_pc=0x8040),
                       dict(default_targets=[0]), dict(kind=lift.KIND_UNTIL_NMI)):
            with self.subTest(changes=change):
                broken = self.piece(1, 3, exit_price=2, change=change)
                self.pieces(broken, (1, 2, mid), (1, 1, last))
        self.pieces(self.piece(1, 3, exit_price=2, variable=True), (1, 2, mid), (1, 1, last))
        self.pieces(first, (1, 2, self.piece(2, 1)))
        self.pieces(first, (1, 2, self.piece(2, 2, exit_price=1, variable=True)), (1, 1, last))
        # Last file is checked first, but the middle file must still cover
        # its real incoming state and all its internal transitions.
        self.pieces(first, (1, 2, self.piece(2, 2, exit_price=1, shift=True)), (1, 1, last))
        self.pieces(first, (1, 2, self.piece(2, 2, exit_price=1, exit_count=2)), (1, 1, last))

    def test_handoff_counts_and_options(self):
        a = self.piece(1, 3, exit_price=2)
        b = self.piece(2, 2, exit_price=1)
        c = self.piece(3, 1)
        for k, r in ((0, 2), (1, 0), (2, 2), (3, 2), (0xFFFFFFFF, 2), (1, 1), (1, 4)):
            with self.subTest(count=k, residual=r):
                self.pieces(a, (k, r, b), (1, 1, c))
        self.check(a, opts=("--then", "1", "2", "absent"))
        self.check(a, extra=("--then", "1", "2"))
        self.check(a, extra=("--then", "1", "2", "absent"))

    def test_checked_sum_and_clipping(self):
        import hashlib

        sha = hashlib.sha256(gated_game(n=5)[16:16+16384]).hexdigest()
        for packed in (False, True):
            for r in (2, 3):
                line = self.check(continuation(), str(r), packed=packed, ok=True)
                self.assertEqual(line, (
                    f"segment lower={2+r} before=5 clock=from-start flags=0x0003 goals=0001&FF=01 "
                    f"checkpoint=0000&FF=01,0001&FF=00 entry_l_min=2 remaining={r} "
                    f"prg_len=16384 prg_sha256={sha} initial_shifts=any"))

    def test_priced_checkpoint_alternatives(self):
        # The actual cut has count one. Include two extra guards. Request
        # count three as the marker so both preceding guards must have
        # paid continuations. No success is promised below the ceiling.
        two = lift.nmi_entry_member(2, 2, [4], idle_pc=0x8014)
        three = lift.nmi_entry_member(1, 3, [4], idle_pc=0x8014)
        raw = opening_game(3, extra=[two, three])
        tag = "0000&FF=03,0001&FF=00"
        tail = continuation()
        for packed in (False, True):
            line = self.check(tail, raw=raw, packed=packed, branch=tag, ok=True)
            self.assertTrue(line.startswith("via before=5 "))
            self.assertIn("checkpoint=" + tag + " entry_l_min=2 ", line)
            self.assertTrue(line.endswith(" initial_shifts=any alternatives=priced"))
            self.assertNotIn("lower=", line)
            self.check(continuation(height=2), raw=raw, packed=packed, branch=tag)
            self.check(continuation(shift=True), raw=raw, packed=packed, branch=tag)
            self.check(tail, raw=opening_game(3, extra=[dict(two, h=3), three]),
                       packed=packed, branch=tag)
        self.check(tail, raw=raw, branch=tag, extra=("--contracts", "1"), ok=True)
        # A marker may precede the unmarked cut in member order.
        self.check(tail, raw=opening_game(3, extra=[three, two]), branch=tag, ok=True)
        self.check(tail, raw=raw, branch=tag, rom=gated_game(n=2))
        for changes in (dict(goals=[(1, 2, 255)]), dict(wait=False), dict(silent=False),
                        dict(missing=True), dict(ticks=20001)):
            self.check(continuation(**changes), raw=raw, branch=tag)
        self.check(tail, branch=tag)  # no marked cut
        self.check(tail, branch=CheckpointTests.args[1])  # no alternative
        self.check(tail, raw=raw, branch=tag, extra=("--remaining", "1"))
        self.check(tail, raw=raw, branch=tag, extra=("--segment", "file", "--remaining", "1"))
        self.check(tail, raw=raw, branch=tag, extra=("--otherwise", "file"), status=2)
        self.check(tail, opts=("--otherwise", "file"))
        self.check(tail, opts=("--otherwise", "file", "--via-idle", tag, "--via-delay", "2"))
        self.check(tail, opts=("--otherwise", "file", "--via", tag))

    def test_segment_with_shared_routine(self):
        from test_lift_v3 import pack_cert_v3, pot_v3

        # Insert a JSR before the original NMI. All its branches are relative.
        # Only the first paid suffix row uses a contract. Later iterations
        # run the same instructions via the ordinary checker.
        game = bytearray(gated_game(n=5))
        off = 16 + 0x40
        game[off+3:off+128] = game[off:off+125]
        game[off:off+3] = bytes.fromhex("20 c0 80")
        game[off+128:off+130] = bytes.fromhex("ea 60")
        caller = lift.nmi_entry_member(3, 1, [0, 5, 6, 7, 4], idle_pc=0x8014)
        after = lift.nmi_entry_member(3, 1, [1, 2], idle_pc=0x8014)
        after.update(pc=0x8043, min_until_tick=19980)
        caller.update(kind=lift.KIND_UNTIL_PC, stop_pc=0x8043)
        pre = dict(caller, h=0, kind=lift.KIND_ZERO, stop_pc=0, aux0=0, default_targets=[],
                   ram=[(1, 0, 255)])
        post = dict(pre, pc=0x8043, min_until_tick=19980, ram=[])

        def suffix(slots):
            writes = dict(lift.all_states_member(), ram=[(addr, 0, 255) for addr in slots])
            rows = [lift.all_states_member(), caller,
                    lift.nmi_entry_member(2, 2, [2, 3], idle_pc=0x8014),
                    lift.nmi_entry_member(1, 3, [0], idle_pc=0x8014), after, pre, post, writes]
            return pack_cert_v3(0, [(1, 1, 255)], rows, [pot_v3()] * len(rows), all_states_idx=0,
                                wait_for_start=True, require_dmc_silent=True, max_nodes=16384)

        opts = ("--contracts", "1")
        tail = suffix([0x1FB, 0x1FC])
        for packed in (False, True):
            line = self.check(tail, packed=packed, extra=opts, rom=bytes(game), ok=True)
            self.assertIn("segment lower=5 before=5 ", line)
            self.check(suffix([0x1FB]), packed=packed, extra=opts, rom=bytes(game))
        self.check(tail, extra=("--contracts", "0"), rom=bytes(game))
        self.check(tail, extra=opts + opts, rom=bytes(game), status=2)
        self.check(tail, opts=opts, rom=bytes(game))

    def test_reject_incomplete_coverage(self):
        for changes in (dict(count=2), dict(height=2), dict(missing=True),
                        dict(wait=False), dict(silent=False), dict(pose=lift.TB_ANY),
                        dict(ticks=20001), dict(shift=True), dict(goals=[(1, 2, 255)])):
            with self.subTest(changes=changes):
                self.check(continuation(**changes))
        self.check(continuation(), rom=gated_game(n=2), packed=True)
        self.check(continuation(), raw=opening_game(4))
        self.check(continuation(), raw=opening_game(3, force=False))
        self.check(continuation()[:-1])
        self.check(opening_game())

    def test_reject_bad_modes_and_prices(self):
        tail = continuation()
        for r, d in (("0", "2"), ("3", "0"), ("4", "2"), ("4294967295", "2"), ("1", "4294967295")):
            self.check(tail, r, d)
        for extra in (("--expect-bound", "5"), ("--remaining", "1"), ("--segment", "second"),
                      ("--jobs", "2"), ("--expect-dmc-silent", "0")):
            self.check(tail, extra=extra, status=2 if extra[0] in ('--remaining', '--segment') else 1)
        base = CheckpointTests.args
        for opts in (("--remaining", "3"), ("--segment", "absent"), (*base, "--remaining", "3"),
                     (*base, "--segment", "absent", "--remaining", "3"),
                     ("--via-idle", base[1], "--via-delay", "2", "--segment", "absent", "--remaining", "3")):
            self.check(tail, opts=opts)


class ReachTests(unittest.TestCase):
    movie = bytes(10) + bytes((8, 0)) * 2
    goals = "0000&03=02,0001&FF=01,0002&01=01"

    def replay(self, goals, pads=movie, fail=None, *, extra=(), image=None):
        import hashlib
        import subprocess
        import tempfile
        from pathlib import Path

        with tempfile.TemporaryDirectory() as tmp:
            image = gated_game() if image is None else image
            rom, movie = Path(tmp) / "game.nes", Path(tmp) / "pads"
            rom.write_bytes(image)
            movie.write_bytes(pads)
            p = subprocess.run([lift.LIFTCHECK, "reach", rom, movie, goals, *extra],
                               text=True, capture_output=True, timeout=10)
        if fail is not None:
            self.assertEqual((p.returncode, p.stdout), (1, ""), p)
            self.assertIn(fail, p.stderr)
            return
        self.assertEqual((p.returncode, p.stderr), (0, ""), p)
        verb, *fields = p.stdout.strip().split()
        self.assertEqual(verb, "reach")
        report = dict(field.split("=", 1) for field in fields)
        self.assertEqual(report["goals"], goals)
        self.assertEqual(report["prg_sha256"], hashlib.sha256(image[16:16+16384]).hexdigest())
        self.assertEqual(report["movie_sha256"], hashlib.sha256(pads).hexdigest())
        return report

    def test_full_conjunction_first_frame(self):
        # The third and later paid frames cannot change the first hit.
        for movie in (self.movie, self.movie + bytes(8)):
            r = self.replay(self.goals, movie)
            self.assertEqual([r[k] for k in ("frames", "last", "start", "billed", "cycles_mod64")],
                             ["7", "6", "5", "2", "206077"])
        self.replay(self.goals, self.movie[:-2], "NoMatch")
        # The counter is 1 on frame six. The latch first reaches 1 on seven.
        self.replay("0000&FF=01,0001&FF=01", fail="NoMatch")
        self.replay("0000&03=02,0001&FF=01,0002&01=00", fail="NoMatch")
        self.replay(self.goals, self.movie + b"!", "OddLength")

    def test_before_start_and_second_pad(self):
        r = self.replay("0001&FF=00")
        self.assertEqual((r["frames"], r["start"], r["billed"]), ("1", "none", "0"))
        r = self.replay(self.goals, bytes((0, 8)) + self.movie[2:])
        self.assertEqual((r["frames"], r["start"], r["billed"]), ("7", "0", "7"))

    def test_whole_preserves_first_hit_and_billing(self):
        opt = ("--whole",)
        for goals, pads in ((self.goals, self.movie + bytes(8)),
                            (self.goals, bytes((0, 8)) + self.movie[2:]),
                            ("0001&FF=00", self.movie)):
            expected = self.replay(goals, pads)
            self.assertNotIn("replay", expected)
            self.assertEqual(self.replay(goals, pads, extra=opt), dict(expected, replay="whole"))
        self.replay(self.goals, self.movie[:-2], "NoMatch", extra=opt)
        self.replay(self.goals, self.movie + b"!", "OddLength", extra=opt)
        self.replay("0000&FF=01,0001&FF=01", fail="NoMatch", extra=opt)
        self.replay("0100&FF=00", fail="rejected:", extra=opt)
        for options in (("--other",), opt * 2):
            self.replay(self.goals, fail="usage:", extra=options)

    def test_whole_accepts_unofficial_fetch(self):
        from harness import ines
        from test_witness import program

        # SLO $0010 shifts $03 to $06 and ORs the result into A.
        # https://www.nesdev.org/wiki/CPU_unofficial_opcodes
        image = ines(program("a903 8510 0f1000 8511 4c0980"))
        goals = "0010&FF=06,0011&FF=07"
        pads = bytes((0, 8))
        self.replay(goals, pads, "Unchecked", image=image)
        r = self.replay(goals, pads, extra=("--whole",), image=image)
        self.assertEqual([r[k] for k in ("frames", "last", "start", "billed", "replay")],
                         ["1", "0", "0", "1", "whole"])
        self.replay("0010&FF=03", pads, "NoMatch", extra=("--whole",), image=image)

    def test_bad_checkpoint(self):
        for goals in ("", "0001&00=00", "0001&01=02", "0800&FF=00", "0100&FF=00",
                      "0000&FF=00,", "0001&FF=01,0000&03=02", "0000&01=00,0000&02=02"):
            with self.subTest(goals=goals):
                self.replay(goals, fail="rejected:")
