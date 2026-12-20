"""Both parities are compulsory, with raw and packed input."""
import unittest

import test_liftcheck as lift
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

    def test_affine(self):
        rom = gated_game(5)
        for raw in (affine_cert(5), affine_cert(5, bound=6), affine_cert(5)[:-1]):
            expected = lift.run_liftcheck(rom, raw)
            got = lift.run_liftcheck(rom, raw, ("--jobs", "2"))
            self.assertEqual((got.returncode, got.stdout, got.stderr),
                             (expected.returncode, expected.stdout, expected.stderr))
        self.assertEqual(lift.run_liftcheck(rom, affine_cert(5), ("--jobs", "2")).returncode, 0)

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
