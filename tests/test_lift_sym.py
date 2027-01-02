"""Tests for the symbolic certificate generator (`tools/lift/sym`).

Synthetic NROM images only. The toy has a title loop that forgets nothing but a
free-running frame counter and the controller byte, and a play phase that
counts `N` frames before the end condition:

    reset ($8000): SEI; LDX #$FF; TXS; LDA #$80; STA $2000; idle: JMP idle
    NMI ($8040):   INC $10                      frame counter (wraps)
                   strobe $4016, shift 8 bits into $11
                   mode $12 == 0: if Start (bit 4 of $11) then $12 = 1
                   mode $12 == 1: INC $13; if $13 == N then $14 = 1
                   RTI

The end condition is `$14 == 1`. On the from-start clock (Start counts from
the instruction that first holds it) the exact bound is `N + 1`: the
Start-holding frame, then `N` counted frames.

What the tests pin:
1. The writer: a hand-placed class certificate built with `rlft.pack` is
   accepted at exactly `N + 1` and rejected at `N + 2` by liftcheck, and the
   members of the title loop carry no frame counter (one member covers all 256
   values of `$10` and every controller byte).
2. The same at v3 with a constant potential record per member.
3. The generator's pure parts: class keys, the forget set, hull joins, the
   price computation over an edge set, and the oracle dump decoder.
4. The suffix layout (`rlft.pack_suffix`): AllStates in slot 0, two roots
   in slots 1 and 2 with constant potentials, per-member targets. Liftcheck
   passes it (`vacuous 0`, every member checked) with the exact root prices
   and refuses one frame more on either root; a root record reads back
   through `rlft.member_from_record`; the suffix generator's prices and
   target lists on a hand-made edge set.
5. The same layout through the segment link (`--via ... --segment
   --remaining R`) behind the opening game of `tests/test_batch.py`, with the
   root read off the prefix's exit member (`rlft.read_members`): the link
   reports `segment lower=D+R` for R = 2, 3 and refuses a root priced below R
   or a root that is not the exit guard.
"""
import json
import os
from pathlib import Path
import random
import shlex
import struct
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_liftcheck import make_rom, run_liftcheck
from tools.lift.sym import rlft, symgen

N = 5
NMI_PC = 0x8040
IDLE_PC = 0x8009


def toy_rom(n=N):
    reset = bytes([0x78, 0xA2, 0xFF, 0x9A, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x09, 0x80])
    nmi = bytearray([
        0xE6, 0x10,              # INC $10
        0xA9, 0x01, 0x8D, 0x16, 0x40,   # LDA #1; STA $4016
        0xA9, 0x00, 0x8D, 0x16, 0x40,   # LDA #0; STA $4016
        0xA2, 0x08,              # LDX #8
        # loop:
        0xAD, 0x16, 0x40,        # LDA $4016
        0x4A,                    # LSR A
        0x26, 0x11,              # ROL $11
        0xCA,                    # DEX
        0xD0, 0xF7,              # BNE loop
        0xA5, 0x12,              # LDA $12
        0xD0, 0x0C,              # BNE play
        0xA5, 0x11,              # LDA $11
        0x29, 0x10,              # AND #$10 (Start)
        0xF0, 0x12,              # BEQ done
        0xA9, 0x01, 0x85, 0x12,  # LDA #1; STA $12
        0xD0, 0x0C,              # BNE done
        # play:
        0xE6, 0x13,              # INC $13
        0xA5, 0x13,              # LDA $13
        0xC9, n,                 # CMP #n
        0xD0, 0x04,              # BNE done
        0xA9, 0x01, 0x85, 0x14,  # LDA #1; STA $14
        # done:
        0x40,                    # RTI
    ])
    return make_rom(reset, bytes(nmi))


def nmi_state(mode, count, p_val=0xA4):
    """State right after EvNmi from the idle loop: S = $FC, return to idle."""
    st = rlft.AbsState()
    st.regs = {"a": (0, 0), "x": (0, 0), "y": (0, 0), "s": (0xFC, 0xFF), "p": (0x04, 0x04)}
    st.pc_known = True
    st.pc = NMI_PC
    st.flags = {"nmi_enabled": rlft.TB_TRUE, "vblank": rlft.TB_ANY, "nmi_pending": rlft.TB_FALSE,
                "nmi_inhibit": rlft.TB_FALSE, "strobe": rlft.TB_FALSE, "dmc_active": rlft.TB_FALSE}
    st.shift0 = (0, 0)
    st.shift1 = (0, 0)
    st.min_until_tick = 20000
    st.set_ram(0x1FD, (p_val & 0xFB | 0x04, 0x04))   # only I is needed
    st.set_ram(0x1FE, (IDLE_PC & 0xFF, 0xFF))
    st.set_ram(0x1FF, (IDLE_PC >> 8, 0xFF))
    st.set_ram(0x12, (mode, 0xFF))
    st.set_ram(0x13, (count, 0xFF))
    st.set_ram(0x14, (0, 0xFF))
    return st


def toy_members(bound, title_counter=None):
    """Init, the title loop before and after Start is first held, N play
    members, AllStates. Prices are frames still to be counted before the end
    condition can hold: N - 1 - k at play count k, and one more for the title
    once Start has been held somewhere without being read."""
    prg = toy_rom()[16:16 + 16384]
    title_f, title_t = nmi_state(0, 0), nmi_state(0, 0)
    if title_counter is not None:
        title_f.set_ram(0x10, (title_counter, 0xFF))
        title_t.set_ram(0x10, (title_counter, 0xFF))
    members = [
        rlft.Member(bound, rlft.KIND_UNTIL_NMI, rlft.power_on_state(prg), started=rlft.TB_FALSE),
        rlft.Member(bound, rlft.KIND_UNTIL_NMI, title_f, started=rlft.TB_FALSE),
        rlft.Member(bound - 1, rlft.KIND_UNTIL_NMI, title_t, started=rlft.TB_TRUE),
    ]
    for k in range(N):
        members.append(rlft.Member(N - 1 - k, rlft.KIND_UNTIL_NMI, nmi_state(1, k), started=rlft.TB_TRUE))
    members.append(rlft.Member(0, rlft.KIND_ZERO, None))
    return members


def toy_cert(bound, version=None, title_counter=None):
    members = toy_members(bound, title_counter)
    shared = list(range(1, len(members)))
    return rlft.pack(members, [(0x14, 0xFF, 1)], bound, 0, len(members) - 1, shared_targets=shared,
                     max_nodes=4096, prg_len=16384, version=version, input_bits=(3, 11))


class WriterTest(unittest.TestCase):
    def test_exact_bound_v1(self):
        rom = toy_rom()
        res = run_liftcheck(rom, toy_cert(N + 1), ["--expect-clock", "from-start"])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(f"accepted {N + 1} clock=from-start", res.stdout)
        res = run_liftcheck(rom, toy_cert(N + 2))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("rejected", res.stderr)

    def test_exact_bound_v3(self):
        rom = toy_rom()
        res = run_liftcheck(rom, toy_cert(N + 1, version=3))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn(f"accepted {N + 1}", res.stdout)
        res = run_liftcheck(rom, toy_cert(N + 2, version=3))
        self.assertNotEqual(res.returncode, 0)

    def test_title_member_without_frame_counter(self):
        # Pinning the frame counter in the title members breaks closure: the
        # successor has the counter one higher, which no member covers.
        res = run_liftcheck(toy_rom(), toy_cert(N + 1, title_counter=0))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("rejected", res.stderr)


def suffix_cert(root_h0, root_h1):
    """A two-root suffix of the toy's play phase. Roots: play counts 0 and 1 at
    NMI entry (slots 1 and 2), constant potentials; inner members: counts
    2 .. N-1, priced N-1-k, each targeting the next count (the last one AllStates).
    From count k the end condition holds after N-1-k more counted frames."""
    roots = [
        rlft.Member(root_h0, rlft.KIND_UNTIL_NMI, nmi_state(1, 0), started=rlft.TB_TRUE, targets=[2]),
        rlft.Member(root_h1, rlft.KIND_UNTIL_NMI, nmi_state(1, 1), started=rlft.TB_TRUE, targets=[3]),
    ]
    inner = []
    for k in range(2, N):
        nxt = 3 + (k - 1) if k + 1 < N else 0
        inner.append(rlft.Member(N - 1 - k, rlft.KIND_UNTIL_NMI, nmi_state(1, k), started=rlft.TB_TRUE,
                                 targets=[nxt]))
    return rlft.pack_suffix(roots, inner, [(0x14, 0xFF, 1)], max_nodes=4096, prg_len=16384)


class SuffixTest(unittest.TestCase):
    def test_two_root_suffix(self):
        rom = toy_rom()
        res = run_liftcheck(rom, suffix_cert(N - 1, N - 2), ["--expect-clock", "from-start"])
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("vacuous 0 clock=from-start", res.stdout)
        # One frame more on either root is refused.
        for hs in ((N, N - 2), (N - 1, N - 1)):
            res = run_liftcheck(rom, suffix_cert(*hs))
            self.assertNotEqual(res.returncode, 0, hs)
            self.assertIn("rejected", res.stderr)

    def test_layout_and_roots(self):
        cert = suffix_cert(N - 1, N - 2)
        version, = struct.unpack_from("<H", cert, 4)
        bound, init, alls = struct.unpack_from("<III", cert, 8)
        self.assertEqual((version, bound, init, alls), (3, 0, 0, 0))
        # A root record read back through member_from_record.
        g = 1
        m1 = 64 + 4 * g + 56 * 1
        rec = cert[m1:m1 + 56]
        ram_start, ram_len = struct.unpack_from("<IH", rec, 36)
        n_members, n_ram = struct.unpack_from("<II", cert, 28)
        ram_off = 64 + 4 * g + 56 * n_members
        triples = [struct.unpack_from("<HBB", cert, ram_off + 4 * (ram_start + i)) for i in range(ram_len)]
        h, started, kind, stop, st = rlft.member_from_record(rec, triples)
        self.assertEqual((h, started, kind), (N - 1, rlft.TB_TRUE, rlft.KIND_UNTIL_NMI))
        self.assertEqual(st.key_bytes(), nmi_state(1, 0).key_bytes())
        with self.assertRaises(ValueError):
            rlft.pack_suffix([rlft.Member(0, rlft.KIND_ZERO, None)], [], [(0x14, 0xFF, 1)])

    def test_suffix_prices_and_targets(self):
        prg = toy_rom()[16:16 + 16384]
        params = symgen.Params({"goals": [[0x14, 0xFF, 1]], "key": [0x12, 0x13], "root_h": 9})
        roots = [(0, rlft.TB_TRUE, 1, 0, nmi_state(1, 0)), (0, rlft.TB_TRUE, 1, 0, nmi_state(1, 1))]
        gen = symgen.SuffixGenerator(prg, params, ["true"], "/tmp", roots)
        for k in (2, 3):
            gen.add(nmi_state(1, k), rlft.TB_TRUE)
        # roots are members 1, 2; classes 0, 1 are members 3, 4.
        gen.edges = {(1, 0, 1), (2, 0, 1), (3, 1, 1), (4, -1, 1)}
        prices, root_p = gen.prices(9)
        self.assertEqual(prices, [2, 1])
        self.assertEqual(root_p, [3, 3])
        self.assertEqual(gen.targets_of(1), [3])
        self.assertEqual(gen.targets_of(4), [0])


class RootSplitTest(unittest.TestCase):
    def test_root_split_tree(self):
        # One root, split on the two low bits of the toy's frame counter ($10,
        # unknown in the root): 3 split nodes and 4 stepped leaves before the
        # classes; the table passes with the root priced at its exact cost.
        prg = toy_rom()[16:16 + 16384]
        params = symgen.Params({"goals": [[0x14, 0xFF, 1]], "key": [0x12, 0x13], "root_h": N - 1,
                                "root_split": [[0x10, 0], [0x10, 1]]})
        gen = symgen.SuffixGenerator(prg, params, ["true"], "/tmp", [(0, rlft.TB_TRUE, 1, 0, nmi_state(1, 0))])
        self.assertEqual((gen.class_base, len(gen.leaves)), (8, 4))
        # Classes: counts 1 .. N-2 (count N-1 sets the end condition in its
        # frame, so it is priced 0 and left to AllStates).
        for k in range(1, N - 1):
            gen.add(nmi_state(1, k), rlft.TB_TRUE)
        edges = {(mi, 0, 1) for mi in gen.leaves}
        edges |= {(gen.member_of_class(k), k + 1, 1) for k in range(N - 3)}
        edges.add((gen.member_of_class(N - 3), -1, 1))
        gen.edges = edges
        prices, root_p = gen.prices(N - 1)
        self.assertEqual(root_p, [N - 1])
        for h, ok in ((N - 1, True), (N, False)):
            res = run_liftcheck(toy_rom(), gen.build(prices=prices, root_h=h), ["--expect-clock", "from-start"])
            self.assertEqual(res.returncode == 0, ok, res.stdout + res.stderr)
        with self.assertRaises(ValueError):
            symgen.SuffixGenerator(prg, symgen.Params({"goals": [[0x14, 0xFF, 1]], "root_split": [[0x12, 0]]}),
                                   ["true"], "/tmp", [(0, rlft.TB_TRUE, 1, 0, nmi_state(1, 0))])


class SegmentLinkTest(unittest.TestCase):
    """The suffix layout through the segment link (`--via ... --segment`),
    modelled on `tests/test_batch.py`: the prefix is that file's opening game
    (exit guard: count 1 at NMI entry), and the suffix's root is read off the
    prefix's exit member, as a real suffix takes its roots from published
    guards."""

    def tail(self, root_h, root_count=None):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from test_batch import opening_game
        prefix = opening_game(3)
        rec, triples = rlft.read_members(prefix)[3]
        _h, started, kind, stop, st = rlft.member_from_record(rec, triples)
        if root_count is not None:
            st.set_ram(0x00, (root_count, 0xFF))
        roots = [rlft.Member(root_h, kind, st, started=started, stop_pc=stop, targets=[1, 2])]
        inner = []
        for count, h, targets in ((2, 2, [2, 3]), (3, 1, [0])):
            s = st.copy()
            s.set_ram(0x00, (count, 0xFF))
            inner.append(rlft.Member(h, rlft.KIND_UNTIL_NMI, s, started=rlft.TB_TRUE, targets=targets))
        return prefix, rlft.pack_suffix(roots, inner, [(0x01, 0xFF, 1)], max_nodes=16384, prg_len=16384)

    def link(self, root_h, r, root_count=None):
        import tempfile
        prefix, tail = self.tail(root_h, root_count)
        from test_witness import gated_game
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "suffix.rlft")
            with open(path, "wb") as f:
                f.write(tail)
            args = ("--via", "0000&FF=01,0001&FF=00", "--expect-before", "5", "--expect-clock", "from-start",
                    "--expect-flags", "3", "--expect-goals", "0001&FF=01", "--expect-shifts", "any",
                    "--via-delay", "2", "--segment", path, "--remaining", str(r))
            return run_liftcheck(gated_game(n=5), prefix, args)

    def test_root_from_exit_member(self):
        for r in (2, 3):
            res = self.link(3, r)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertTrue(res.stdout.startswith(f"segment lower={2 + r} before=5 "), res.stdout)
            self.assertIn(f" remaining={r} ", res.stdout)
        # A root priced below R, or a root that is not the exit guard, is refused.
        for root_h, root_count in ((2, None), (3, 2)):
            res = self.link(root_h, 3, root_count)
            self.assertNotEqual(res.returncode, 0, (root_h, root_count))
            self.assertIn("rejected", res.stderr)


class PureTest(unittest.TestCase):
    def params(self, **kw):
        d = {"goals": [[0x14, 0xFF, 1]], "key": [0x12, 0x13], "forget": [[0x10, 0x11]],
             "key_regs": ["s"], "key_stack": 3}
        d.update(kw)
        return symgen.Params(d)

    def test_join_and_subsume(self):
        a, b = nmi_state(0, 0), nmi_state(0, 0)
        a.set_ram(0x20, (0x12, 0xFF))
        b.set_ram(0x20, (0x13, 0xFF))
        self.assertTrue(a.join_into(b))
        self.assertEqual(a.ram(0x20), (0x12, 0xFE))
        self.assertTrue(a.subsumes(b))
        self.assertFalse(a.join_into(b))
        self.assertFalse(b.subsumes(a))

    def test_classes_and_forget(self):
        prg = toy_rom()[16:16 + 16384]
        gen = symgen.Generator(prg, self.params(), ["true"], "/tmp")
        s0 = nmi_state(0, 0)
        s0.set_ram(0x10, (7, 0xFF))
        s1 = nmi_state(0, 0)
        s1.set_ram(0x10, (8, 0xFF))
        c0, ch0 = gen.add(s0, rlft.TB_FALSE)
        c1, ch1 = gen.add(s1, rlft.TB_FALSE)
        self.assertEqual((c0, ch0, c1, ch1), (0, True, 0, False))
        self.assertEqual(gen.hulls[0].ram(0x10), (0, 0))
        c2, _ = gen.add(nmi_state(1, 0), rlft.TB_FALSE)
        c3, _ = gen.add(s0, rlft.TB_TRUE)
        c4, _ = gen.add(nmi_state(1, 1), rlft.TB_FALSE)
        self.assertEqual((c2, c3, c4), (1, 2, 3))

    def test_prices(self):
        prg = toy_rom()[16:16 + 16384]
        gen = symgen.Generator(prg, self.params(), ["true"], "/tmp")
        for k in range(3):
            gen.add(nmi_state(1, k), rlft.TB_TRUE)
        # init -> c0 (cost 0), c0 -> c1 (1), c1 -> c2 (1), c2 -> zero (1), c2 -> c2 (1)
        gen.edges = {(0, 0, 0), (1, 1, 1), (2, 2, 1), (3, -1, 1), (3, 2, 1)}
        prices, init_p = gen.prices(100)
        self.assertEqual(prices, [3, 2, 1])
        self.assertEqual(init_p, 3)
        prices, init_p = gen.prices(2)
        self.assertEqual((prices, init_p), ([2, 2, 1], 2))

    def test_shortest_costs_against_full_relaxation(self):
        rng = random.Random(390)
        for _ in range(200):
            n, cap, base = rng.randrange(1, 60), rng.randrange(200), rng.randrange(1, 20)
            zeros = rng.sample(range(n), rng.randrange(n + 1))
            edges = [(rng.randrange(n + base), rng.randrange(-1, n), rng.randrange(6))
                     for _ in range(rng.randrange(6 * n))]
            reference = [0 if i in zeros else cap for i in range(n)]
            for _ in range(n):
                for member, dest, cost in edges:
                    if member >= base:
                        node = member - base
                        reference[node] = min(reference[node], cost + (0 if dest == -1 else reference[dest]))
            self.assertEqual(symgen.class_prices(n, base, edges, cap, zeros), reference)
        n = 60000
        chain = [(i, i, 1) for i in range(1, n)] + [(n, -1, 1)]
        self.assertEqual(symgen.class_prices(n, 1, chain, n + 1), list(range(n, 0, -1)))

    def test_command_writes_a_checkable_candidate(self):
        # For this toy, before Start there is a single title class. Its
        # successors cost 0 if no Start was held and at least 1 otherwise.
        with tempfile.TemporaryDirectory(prefix="sym example ") as tmp:
            folder = Path(tmp)
            (folder / "rom.nes").write_bytes(toy_rom())
            (folder / "params.json").write_text(json.dumps({"goals": [[20, 255, 1]], "bound": 1}))
            oracle = folder / "step toy.py"
            oracle.write_text(
                "import sys, struct\nfrom pathlib import Path\n"
                "i = int(Path(sys.argv[2]).stem.split('_')[-1])\n"
                "suffix = Path(__file__).with_suffix('.state').read_bytes()\n"
                "Path(sys.argv[-1]).write_bytes(struct.pack('<IBIBI', i, 1, 0, 1, 1) + suffix)\n")
            oracle.with_suffix(".state").write_bytes(nmi_state(0, 0).key_bytes())
            cert = folder / "test.rlft"
            args = [sys.executable, "-B", str(Path(symgen.__file__).resolve()), "--work", tmp,
                    "--rom", str(folder / "rom.nes"), "--params", str(folder / "params.json"),
                    "--oracle", shlex.join([sys.executable, str(oracle)]), "--out", str(cert)]
            result = subprocess.run(args, cwd=folder, capture_output=True, text=True, timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout.splitlines()[-1])["status"], "unverified")
            answer = run_liftcheck(toy_rom(), cert.read_bytes(), ["--expect-clock", "from-start", "--expect-bound", "1"])
            self.assertEqual(answer.returncode, 0, answer.stderr)

    def test_failed_oracle_does_not_reuse_a_dump(self):
        with tempfile.TemporaryDirectory() as folder:
            stale = Path(folder, "round_0.succ")
            stale.write_bytes(b"")
            program = Path(folder, "no_dump.py")
            program.write_text("import sys\nsys.exit(0)\n")
            gen = symgen.Generator(toy_rom()[16:16 + 16384], self.params(),
                                   [sys.executable, str(program)], folder)
            with self.assertRaisesRegex(RuntimeError, "no dump"):
                gen.run_oracle("rom.nes", b"candidate", 0)
            self.assertTrue(stale.exists())
            program.write_text("import sys, pathlib\npathlib.Path(sys.argv[-1]).touch()\nsys.exit(1)\n")
            with self.assertRaisesRegex(RuntimeError, "exit 1"):
                gen.run_oracle("rom.nes", b"candidate", 0)

    def test_image_profile(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "game.nes")
            path.write_bytes(toy_rom())
            self.assertEqual(rlft.read_ines_prg(path), toy_rom()[16:16 + 16384])
            for index, value in [(6, 16), (7, 1), (6, 4), (9, 1), (10, 8)]:
                data = bytearray(toy_rom())
                data[index] = value
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    rlft.read_ines_prg(path)
            path.write_bytes(toy_rom()[:100])
            with self.assertRaises(ValueError):
                rlft.read_ines_prg(path)

    def test_dump_roundtrip(self):
        st = nmi_state(1, 3)
        st.min_until_tick = 123
        rec = struct.pack("<IBIBI", 7, 1, 0, 1, 2)
        g = st.regs
        rec += bytes([*g["a"], *g["x"], *g["y"], *g["s"], *g["p"], 1, st.pc & 0xFF, st.pc >> 8])
        rec += bytes(st.flags[f] for f in rlft.FLAGS) + bytes([*st.shift0, *st.shift1])
        rec += struct.pack("<I", st.min_until_tick) + bytes(st.ram_val) + bytes(st.ram_mask)
        (mi, hcf, cf, hct, ct, back), = rlft.parse_dump(rec)
        self.assertEqual((mi, hcf, cf, hct, ct), (7, True, 0, True, 2))
        self.assertEqual(back.key_bytes(), st.key_bytes())


if __name__ == "__main__":
    unittest.main()
