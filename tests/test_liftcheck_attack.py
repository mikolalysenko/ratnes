"""Adversarial attack tests against the proved RLFT v1 checker (`crates/lift`)
and its unproved CLI wrapper (`tools/liftcheck`).

Every ROM image and RLFT certificate is constructed synthetically from bytes
(no external files). Covers:
1. Binary header, record, overflow, DAG-cycle, repeated-split, and DAG-bomb refusals.
2. Semantic safety boundaries (PC > $FFFD, all 6 RMW opcodes on $4016, page-crossing
   and unknown-index RMW on $4016, RTI without NMI, DMC activation at T=1, Controller 2).
3. Malformed ROM images, 32 KiB NROM SHA-256 verification, and malformed --expect-* args.
4. Hardened wrapper regressions in `tools/liftcheck/src/main.rt`:
   duplicate `--expect-*` flags (exit code 2, message naming the flag), iNES 1.0
   Flags 10 PAL / dirty bytes 9-15, NES 2.0 non-standard expansion device / misc ROMs /
   reserved bytes 12-13 (while allowing byte 15 = 0 or 1), trailing ROM bytes.
5. Model-scope and vacuity witnesses: bound_t=0 prints `vacuous` and `--expect-bound 0`
   is refused (A1); stack-page goals `$0100-$01FF` are refused with the mid-JSR frame-end
   console counterexample on `ratnes` retained (A2); power-on shift0=0 and 9th-read=1 (H1).
6. Round 6 (`Attack6Tests`): the in-place fast step against the general step on edges
   the batch tests leave out (RTS into $8000, PLP clearing I, (zp),Y on a device or
   through a partly known pointer, zp,X store wrap, partial-X zp RMW, a branch wrapping
   past $FFFF, JSR below PRG); a 24-bit v3 borrow that wraps out of the top byte;
   routing of `check-v3`, `--jobs 2`, `--carry-at` and packed metadata; and the
   bracket's handling of a zero bound.
7. RLFT v2 potentials, split edges, carry, timing and exact bounds on a small game.
"""
import hashlib
import os
import re
import struct
import subprocess
import tempfile
import unittest

from tests import harness
from tests import test_liftcheck as base
from tests.test_lift_v3 import COMB_SINGLE, pack_cert_v3, pot_v3, slot_bin, std_reset
from tests.test_lift_v3 import nmi_member as v3_nmi_member
from tests.test_lift_v3 import power_on_member as v3_power_on_member
from tests.test_liftcheck_pot import POT_DOWN, POT_UP, pack_cert_v2, pot_const
from tools.liftcheck.pack import pack

LIFTCHECK = os.environ.get("LIFTCHECK", "build/liftcheck")

TB_FALSE = 0
TB_TRUE = 1
TB_ANY = 2

KIND_ZERO = 0
KIND_UNTIL_NMI = 1
KIND_UNTIL_RTI = 2
KIND_UNTIL_PC = 3
KIND_SPLIT = 4

INPUT_LEAF = 0
INPUT_SPLIT = 1
NO_INPUT_TREE = 0xFFFFFFFF

SPLIT_FRAME_RE = re.compile(r"^split goal at=end frame=(\d+) ")


def make_rom(reset_code, nmi_code=b"\x40", reset_addr=0x8000, nmi_addr=0x8040, irq_addr=0x8000, size=16384):
    """Builds a 16 KiB or 32 KiB NROM iNES image with reset/nmi routines and vectors."""
    prg = bytearray(b"\xEA" * size)
    r_off = (reset_addr - 0x8000) % size
    n_off = (nmi_addr - 0x8000) % size
    prg[r_off : r_off + len(reset_code)] = reset_code
    prg[n_off : n_off + len(nmi_code)] = nmi_code
    struct.pack_into("<HHH", prg, size - 6, nmi_addr, reset_addr, irq_addr)
    return harness.ines(bytes(prg))


def member_rec(
    h,
    kind,
    pc=None,
    stop_pc=0,
    split_bit=0,
    started=TB_ANY,
    a=(0, 0),
    x=(0, 0),
    y=(0, 0),
    s=(0, 0),
    p=(0, 0),
    shift0=(0, 0),
    shift1=(0, 0),
    nmi_enabled=TB_ANY,
    vblank=TB_ANY,
    nmi_pending=TB_ANY,
    nmi_inhibit=TB_ANY,
    strobe=TB_ANY,
    dmc_active=TB_ANY,
    min_until_tick=0,
    ram=(),
    default_targets=(),
    aux0=NO_INPUT_TREE,
    aux1=0,
    sort_ram=True,
    pc_known_override=None,
    pc_override=None,
    ram_start_override=None,
    ram_len_override=None,
    dt_len_override=None,
    aux1_override=None,
):
    ram_list = sorted(ram, key=lambda r: r[0]) if sort_ram else list(ram)
    return {
        "h": h,
        "kind": kind,
        "pc": pc,
        "stop_pc": stop_pc,
        "split_bit": split_bit,
        "started": started,
        "a": a,
        "x": x,
        "y": y,
        "s": s,
        "p": p,
        "shift0": shift0,
        "shift1": shift1,
        "nmi_enabled": nmi_enabled,
        "vblank": vblank,
        "nmi_pending": nmi_pending,
        "nmi_inhibit": nmi_inhibit,
        "strobe": strobe,
        "dmc_active": dmc_active,
        "min_until_tick": min_until_tick,
        "ram": ram_list,
        "default_targets": list(default_targets),
        "aux0": aux0,
        "aux1": aux1,
        "pc_known_override": pc_known_override,
        "pc_override": pc_override,
        "ram_start_override": ram_start_override,
        "ram_len_override": ram_len_override,
        "dt_len_override": dt_len_override,
        "aux1_override": aux1_override,
    }


def all_states_member(**overrides):
    m = member_rec(h=0, kind=KIND_ZERO, aux0=0, aux1=0)
    m.update(overrides)
    return m


def power_on_member(h, targets, started=TB_TRUE, reset_pc=0x8000, kind=KIND_UNTIL_NMI, stop_pc=0, ram=None):
    return member_rec(
        h=h,
        kind=kind,
        pc=reset_pc,
        stop_pc=stop_pc,
        started=started,
        a=(0, 0xFF),
        x=(0, 0xFF),
        y=(0, 0xFF),
        s=(0xFD, 0xFF),
        p=(0x24, 0xFF),
        shift0=(0, 0xFF),
        shift1=(0, 0xFF),
        nmi_enabled=TB_FALSE,
        vblank=TB_FALSE,
        nmi_pending=TB_FALSE,
        nmi_inhibit=TB_FALSE,
        strobe=TB_FALSE,
        dmc_active=TB_FALSE,
        min_until_tick=0,
        ram=[(0x0000, 0x00, 0xFF), (0x0001, 0x00, 0xFF)] if ram is None else ram,
        default_targets=targets,
    )


def nmi_entry_member(h, count_val, targets, started=TB_TRUE, input_root=NO_INPUT_TREE, idle_pc=0x8009, p_val=0xA4):
    return member_rec(
        h=h,
        kind=KIND_UNTIL_NMI,
        pc=0x8040,
        started=started,
        s=(0xFC, 0xFF),
        p=(p_val, 0xFF),
        nmi_enabled=TB_TRUE,
        vblank=TB_ANY,
        nmi_pending=TB_FALSE,
        nmi_inhibit=TB_FALSE,
        strobe=TB_FALSE,
        dmc_active=TB_FALSE,
        min_until_tick=20000,
        ram=[
            (0x0000, count_val, 0xFF),
            (0x0001, 0x00, 0xFF),
            (0x01FD, p_val, 0xFF),
            (0x01FE, idle_pc & 0xFF, 0xFF),
            (0x01FF, idle_pc >> 8, 0xFF),
        ],
        default_targets=targets,
        aux0=input_root,
    )


def pack_cert(
    bound_t,
    goals,
    members,
    init_member=0,
    all_states_idx=None,
    wait_for_start=False,
    require_dmc_silent=False,
    max_nodes=4096,
    input_nodes=(),
    extra_targets=(),
    prg_len=16384,
):
    if all_states_idx is None:
        all_states_idx = max(0, len(members) - 1)
    ram_table = []
    target_table = list(extra_targets)
    packed_members = bytearray()
    for m in members:
        ram_start = len(ram_table) if m["ram_start_override"] is None else m["ram_start_override"]
        ram_table.extend(m["ram"])
        ram_len = len(m["ram"]) if m["ram_len_override"] is None else m["ram_len_override"]
        if m["kind"] in (KIND_UNTIL_NMI, KIND_UNTIL_RTI, KIND_UNTIL_PC):
            dt_start = len(target_table)
            target_table.extend(m["default_targets"])
            dt_len = len(m["default_targets"]) if m["dt_len_override"] is None else m["dt_len_override"]
            aux0 = m["aux0"]
            aux1 = dt_start if m["aux1_override"] is None else m["aux1_override"]
        else:
            dt_len = 0 if m["dt_len_override"] is None else m["dt_len_override"]
            aux0 = m["aux0"]
            aux1 = m["aux1"] if m["aux1_override"] is None else m["aux1_override"]
        pc_known = (0 if m["pc"] is None else 1) if m["pc_known_override"] is None else m["pc_known_override"]
        pc_val = (0 if m["pc"] is None else m["pc"]) if m["pc_override"] is None else m["pc_override"]
        packed_members += struct.pack(
            "<IBBHHBB"
            "BBBBBBBBBBBBBB"
            "BBBBBB"
            "IIHHIII",
            m["h"],
            m["kind"],
            pc_known,
            pc_val,
            m["stop_pc"],
            m["split_bit"],
            m["started"],
            m["a"][0], m["a"][1],
            m["x"][0], m["x"][1],
            m["y"][0], m["y"][1],
            m["s"][0], m["s"][1],
            m["p"][0], m["p"][1],
            m["shift0"][0], m["shift0"][1],
            m["shift1"][0], m["shift1"][1],
            m["nmi_enabled"],
            m["vblank"],
            m["nmi_pending"],
            m["nmi_inhibit"],
            m["strobe"],
            m["dmc_active"],
            m["min_until_tick"],
            ram_start,
            ram_len,
            dt_len,
            aux0,
            aux1,
            0,
        )
    flags = (1 if wait_for_start else 0) | (2 if require_dmc_silent else 0)
    header = struct.pack(
        "<4sHHIIIIIIIIII16s",
        b"RLFT",
        1,
        flags,
        bound_t,
        init_member,
        all_states_idx,
        max_nodes,
        len(goals),
        len(members),
        len(ram_table),
        len(input_nodes),
        len(target_table),
        prg_len,
        b"\x00" * 16,
    )
    packed_goals = b"".join(struct.pack("<HBB", a, v, mk) for (a, v, mk) in goals)
    packed_ram = b"".join(struct.pack("<HBB", a, v, mk) for (a, v, mk) in ram_table)
    packed_inputs = b"".join(
        struct.pack("<BBHIII", k, sb, tl, f0, f1, 0)
        for (k, sb, tl, f0, f1) in input_nodes
    )
    packed_targets = b"".join(struct.pack("<I", t) for t in target_table)
    return header + packed_goals + bytes(packed_members) + packed_ram + packed_inputs + packed_targets


def counter_rom(n=3, size=16384):
    reset = bytes([
        0x78, 0xA2, 0xFF, 0x9A,
        0xA9, 0x80, 0x8D, 0x00, 0x20,
        0x4C, 0x09, 0x80,
    ])
    nmi = bytes([
        0xE6, 0x00, 0xA5, 0x00, 0xC9, n, 0xD0, 0x04,
        0xA9, 0x01, 0x85, 0x01, 0x40,
    ])
    return make_rom(reset, nmi, size=size)


def counter_cert(n=3, prg_len=16384):
    goals = [(0x0001, 0x01, 0xFF)]
    members = [power_on_member(h=n, targets=[1])]
    for c in range(n - 1):
        members.append(nmi_entry_member(h=n - 1 - c, count_val=c, targets=[c + 2]))
    members.append(all_states_member())
    return pack_cert(n, goals, members, prg_len=prg_len)


def run_liftcheck(rom_bytes, cert_bytes, extra_args=()):
    with tempfile.TemporaryDirectory() as td:
        rom_path = os.path.join(td, "test.nes")
        cert_path = os.path.join(td, "test.rlft")
        with open(rom_path, "wb") as f:
            f.write(rom_bytes)
        with open(cert_path, "wb") as f:
            f.write(cert_bytes)
        return subprocess.run(
            [LIFTCHECK, rom_path, cert_path, *extra_args],
            capture_output=True,
            text=True,
            timeout=30,
        )


class LiftCheckAttackTests(unittest.TestCase):
    def assertRejected(self, res, msg=""):
        self.assertNotEqual(res.returncode, 0, f"unexpectedly accepted ({msg}): {res.stdout!r}")
        self.assertIn("rejected:", res.stderr, f"missing rejected prefix ({msg}): {res.stderr!r}")

    def assertAccepted(self, res, bound):
        self.assertEqual(res.returncode, 0, res.stderr)
        line = res.stdout.strip()
        self.assertTrue(line.startswith(f"accepted {bound} "), f"got {line!r}")
        return line

    # ------------------------------------------------------------------
    # 1. Binary header, record, overflow, DAG, split, init/AllStates attacks
    # ------------------------------------------------------------------

    def test_header_and_count_refusals(self):
        rom = counter_rom(n=2)
        base_members = [power_on_member(h=2, targets=[1]), nmi_entry_member(h=1, count_val=0, targets=[2]), all_states_member()]
        goals = [(0x0001, 0x01, 0xFF)]
        valid = pack_cert(2, goals, base_members)
        self.assertAccepted(run_liftcheck(rom, valid), 2)

        # Truncated headers.
        self.assertRejected(run_liftcheck(rom, b""), "empty cert")
        self.assertRejected(run_liftcheck(rom, valid[:63]), "63-byte cert")

        # Zero counts / out-of-range max_nodes / out-of-range header member indices.
        self.assertRejected(run_liftcheck(rom, pack_cert(2, [], base_members)), "goal_count=0")
        self.assertRejected(run_liftcheck(rom, pack_cert(0, goals, [], init_member=0, all_states_idx=0)), "member_count=0")
        self.assertRejected(run_liftcheck(rom, pack_cert(2, goals, base_members, max_nodes=0)), "max_nodes=0")
        self.assertRejected(run_liftcheck(rom, pack_cert(2, goals, base_members, max_nodes=1_048_577)), "max_nodes>limit")
        self.assertRejected(run_liftcheck(rom, pack_cert(2, goals, base_members, init_member=3)), "init_member OOB")
        self.assertRejected(run_liftcheck(rom, pack_cert(2, goals, base_members, all_states_idx=3)), "all_states OOB")

        # Invalid GoalRec fields.
        self.assertRejected(run_liftcheck(rom, pack_cert(2, [(2048, 0x01, 0xFF)], base_members)), "goal addr=2048")
        self.assertRejected(run_liftcheck(rom, pack_cert(2, [(0x0001, 0x00, 0x00)], base_members)), "goal mask=0")
        self.assertRejected(run_liftcheck(rom, pack_cert(2, [(0x0001, 0x03, 0x01)], base_members)), "goal non-canonical")

    def test_member_record_and_ram_refusals(self):
        rom = counter_rom(n=2)
        goals = [(0x0001, 0x01, 0xFF)]

        def check_bad_m1(**kw):
            m1 = nmi_entry_member(h=1, count_val=0, targets=[2])
            m1.update(kw)
            cert = pack_cert(2, goals, [power_on_member(h=2, targets=[1]), m1, all_states_member()])
            self.assertRejected(run_liftcheck(rom, cert), str(kw))

        # pc_known invalid or pc != 0 when pc_known == 0.
        check_bad_m1(pc_known_override=2)
        check_bad_m1(pc_known_override=0, pc_override=0x8040)

        # Invalid TriBool = 3 on every TriBool field.
        for field in ("started", "nmi_enabled", "vblank", "nmi_pending", "nmi_inhibit", "strobe", "dmc_active"):
            check_bad_m1(**{field: 3})

        # Invalid kind and KIND_ZERO / stepped kind field violations.
        check_bad_m1(kind=5)
        for bad_zero in (
            {"h": 1},
            {"stop_pc": 0x8000},
            {"split_bit": 1},
            {"dt_len_override": 1},
            {"aux0": 1},
            {"aux1": 1},
        ):
            m0 = power_on_member(h=1, targets=[1])
            z = all_states_member(**bad_zero)
            # Keep a clean AllStates at index 2 so BadKind is tested on index 1.
            cert = pack_cert(1, goals, [m0, z, all_states_member()], all_states_idx=2)
            self.assertRejected(run_liftcheck(rom, cert), f"KIND_ZERO {bad_zero}")
        check_bad_m1(stop_pc=0x8000)
        check_bad_m1(split_bit=1)
        check_bad_m1(kind=KIND_UNTIL_RTI, stop_pc=0x8000)

        # Bad RAM records: addr >= 2048, mask == 0, non-canonical, unsorted, duplicate, overflow.
        check_bad_m1(ram=[(2048, 0, 0xFF)])
        check_bad_m1(ram=[(0x0000, 0, 0x00)])
        check_bad_m1(ram=[(0x0000, 0x03, 0x01)])
        m1_unsorted = nmi_entry_member(h=1, count_val=0, targets=[2])
        m1_unsorted["ram"] = [(0x0002, 0, 0xFF), (0x0001, 0, 0xFF)]
        self.assertRejected(
            run_liftcheck(rom, pack_cert(2, goals, [power_on_member(h=2, targets=[1]), m1_unsorted, all_states_member()])),
            "unsorted RAM",
        )
        m1_dup = nmi_entry_member(h=1, count_val=0, targets=[2])
        m1_dup["ram"] = [(0x0001, 0, 0xFF), (0x0001, 0, 0xFF)]
        self.assertRejected(
            run_liftcheck(rom, pack_cert(2, goals, [power_on_member(h=2, targets=[1]), m1_dup, all_states_member()])),
            "duplicate RAM",
        )
        # u32 overflow in ram_start + ram_len and aux1 + default_target_len.
        check_bad_m1(ram_start_override=0xFFFFFFFF, ram_len_override=1)
        check_bad_m1(ram_len_override=2049)
        check_bad_m1(aux1_override=0xFFFFFFFF, dt_len_override=1)
        # Out-of-bounds target index.
        check_bad_m1(default_targets=[99])

    def test_input_dag_attacks_refused(self):
        rom = counter_rom(n=2)
        goals = [(0x0001, 0x01, 0xFF)]

        def check_bad_dag(nodes, targets, label):
            m0 = power_on_member(h=2, targets=[1])
            m1 = nmi_entry_member(h=1, count_val=0, targets=[2], input_root=0)
            cert = pack_cert(2, goals, [m0, m1, all_states_member()], input_nodes=nodes, extra_targets=targets)
            self.assertRejected(run_liftcheck(rom, cert), label)

        # Invalid node kind.
        check_bad_dag([(2, 0, 0, 0, 0)], [], "kind=2")
        # split_bit >= 16.
        check_bad_dag([(INPUT_SPLIT, 16, 0, 1, 1), (INPUT_LEAF, 0, 1, 0, 0)], [2], "split_bit=16")
        # Non-zero target_len on INPUT_SPLIT.
        check_bad_dag([(INPUT_SPLIT, 3, 1, 1, 1), (INPUT_LEAF, 0, 1, 0, 0)], [2], "split target_len!=0")
        # Self-loop / backward edge / OOB child.
        check_bad_dag([(INPUT_SPLIT, 3, 0, 0, 1), (INPUT_LEAF, 0, 1, 0, 0)], [2], "split self-loop")
        check_bad_dag(
            [(INPUT_SPLIT, 3, 0, 1, 2), (INPUT_SPLIT, 4, 0, 0, 2), (INPUT_LEAF, 0, 1, 0, 0)],
            [2],
            "split backward edge",
        )
        check_bad_dag([(INPUT_SPLIT, 3, 0, 1, 2), (INPUT_LEAF, 0, 1, 0, 0)], [2], "split child OOB")
        # Bad INPUT_LEAF fields and u32 overflow in target slice.
        check_bad_dag([(INPUT_LEAF, 1, 1, 0, 0)], [2], "leaf split_bit!=0")
        check_bad_dag([(INPUT_LEAF, 0, 1, 0, 1)], [2], "leaf field1!=0")
        check_bad_dag([(INPUT_LEAF, 0, 1, 0xFFFFFFFF, 0)], [2], "leaf target_start u32 overflow")

        # Repeated split_bit along a path (degenerate/incomplete partition).
        check_bad_dag(
            [
                (INPUT_SPLIT, 3, 0, 1, 2),
                (INPUT_SPLIT, 3, 0, 2, 2),
                (INPUT_LEAF, 0, 1, 0, 0),
            ],
            [2],
            "repeated split_bit on path",
        )

        # Exponential 18-level diamond DAG bomb (2^18 = 262,144 > 131,072 expansion fuel).
        # Bits 0..15 plus two repeated bits (or 16-bit full diamond = 65,536 leaves -> 131,071 pops;
        # use 17-bit diamond? Wait: split_bit < 16 allows at most 16 distinct bits = 65,536 leaves = 131,071 pops;
        # a 16-bit full binary diamond has 65,535 internal nodes + 65,536 leaves = 131,071 stack pops,
        # which fits in fuel=131,072; repeat bit 0 on level 16 triggers repeated-bit refusal immediately).
        diamond_17 = [(INPUT_SPLIT, b % 16, 0, b + 1, b + 1) for b in range(17)]
        diamond_17.append((INPUT_LEAF, 0, 1, 0, 0))
        check_bad_dag(diamond_17, [2], "17-level repeated-bit diamond bomb")

    def test_kind_split_attacks_refused(self):
        rom = counter_rom(n=2)
        goals = [(0x0001, 0x01, 0xFF)]
        m0 = power_on_member(h=2, targets=[1])
        m_c0 = nmi_entry_member(h=1, count_val=0, targets=[4])
        m_c0["vblank"] = TB_FALSE
        m_c1 = nmi_entry_member(h=1, count_val=0, targets=[4])
        m_c1["vblank"] = TB_TRUE

        def mk_split(**kw):
            ms = member_rec(
                h=1, kind=KIND_SPLIT, pc=0x8040, stop_pc=0x2002, split_bit=0, started=TB_TRUE,
                s=(0xFC, 0xFF), p=(0xA4, 0xFF),
                nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=20000,
                ram=[(0x0000, 0, 0xFF), (0x0001, 0, 0xFF), (0x01FD, 0xA4, 0xFF), (0x01FE, 0x09, 0xFF), (0x01FF, 0x80, 0xFF)],
                aux0=2, aux1=3,
            )
            ms.update(kw)
            return pack_cert(2, goals, [m0, ms, m_c0, m_c1, all_states_member()])

        self.assertAccepted(run_liftcheck(rom, mk_split()), 2)
        self.assertRejected(run_liftcheck(rom, mk_split(aux0=1)), "split self-loop")
        self.assertRejected(run_liftcheck(rom, mk_split(aux0=0)), "split backward edge")
        self.assertRejected(run_liftcheck(rom, mk_split(h=2)), "split h inflation h(parent)>h(child)")
        self.assertRejected(run_liftcheck(rom, mk_split(stop_pc=0x0800)), "invalid RAM selector 0x0800")
        self.assertRejected(run_liftcheck(rom, mk_split(stop_pc=0x1007)), "invalid reg selector 0x1007")
        self.assertRejected(run_liftcheck(rom, mk_split(stop_pc=0x2007)), "invalid TriBool selector 0x2007")
        self.assertRejected(run_liftcheck(rom, mk_split(stop_pc=0x0000, split_bit=8)), "split_bit=8")
        self.assertRejected(run_liftcheck(rom, mk_split(stop_pc=0x2002, split_bit=1)), "TriBool split_bit!=0")
        self.assertRejected(run_liftcheck(rom, mk_split(dt_len_override=1)), "split default_target_len!=0")
        # Swapped children (c0 requires vblank=True, c1 requires vblank=False).
        self.assertRejected(run_liftcheck(rom, mk_split(aux0=3, aux1=2)), "swapped TriBool children")

    def test_all_states_init_fuel_and_u32_potential_attacks(self):
        rom = counter_rom(n=2)
        goals = [(0x0001, 0x01, 0xFF)]
        m0 = power_on_member(h=2, targets=[1])
        m1 = nmi_entry_member(h=1, count_val=0, targets=[2])

        # Corrupted AllStates member.
        for bad_as in (
            {"h": 1, "kind": KIND_UNTIL_NMI, "aux0": NO_INPUT_TREE, "default_targets": [2]},
            {"pc": 0x8000},
            {"a": (0, 0xFF)},
            {"vblank": TB_FALSE},
            {"min_until_tick": 1},
            {"ram": [(0x0000, 0, 0xFF)]},
            {"kind": KIND_UNTIL_NMI, "aux0": NO_INPUT_TREE, "default_targets": [2]},
        ):
            cert = pack_cert(2, goals, [m0, m1, all_states_member(**bad_as)], all_states_idx=2)
            self.assertRejected(run_liftcheck(rom, cert), f"bad AllStates {bad_as}")

        # Header bound_t > init_member.h (claim inflation in header).
        self.assertRejected(run_liftcheck(rom, pack_cert(3, goals, [m0, m1, all_states_member()])), "bound_t > init.h")

        # Wrong started polarity vs wait_for_start.
        self.assertRejected(
            run_liftcheck(rom, pack_cert(2, goals, [m0, m1, all_states_member()], wait_for_start=True)),
            "wait_for_start=True but init.started=TRUE",
        )
        m0_f = power_on_member(h=2, targets=[1], started=TB_FALSE)
        self.assertRejected(
            run_liftcheck(rom, pack_cert(2, goals, [m0_f, m1, all_states_member()], wait_for_start=False)),
            "wait_for_start=False but init.started=FALSE",
        )

        # Wrong power-on register/flag constraints on init_member.
        for bad_init in (
            {"s": (0xFF, 0xFF)},
            {"p": (0x20, 0xFF)},
            {"min_until_tick": 1},
            {"vblank": TB_TRUE},
            {"pc": 0x8001},
        ):
            m0_bad = power_on_member(h=2, targets=[1])
            m0_bad.update(bad_init)
            self.assertRejected(
                run_liftcheck(rom, pack_cert(2, goals, [m0_bad, m1, all_states_member()])),
                f"bad init {bad_init}",
            )

        # OutOfFuel: max_nodes=1 on a branching member (poll_2002 needs >1 node).
        rom_branch = make_rom(
            bytes([
                0x78, 0xA2, 0xFF, 0x9A,
                0x2C, 0x02, 0x20, 0x10, 0xFB,
                0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x0E, 0x80,
            ]),
            b"\x40",
        )
        self.assertRejected(
            run_liftcheck(rom_branch, pack_cert(1, goals, [power_on_member(h=1, targets=[1]), all_states_member()], max_nodes=1)),
            "OutOfFuel max_nodes=1",
        )

        # u32::MAX potential arithmetic: h_src = 0xFFFFFFFF, tm.h = 0xFFFFFFFD, cost = 1 -> must NOT wrap/accept!
        m0_max = power_on_member(h=0xFFFFFFFF, targets=[1])
        m1_max = nmi_entry_member(h=0xFFFFFFFD, count_val=0, targets=[2])
        self.assertRejected(
            run_liftcheck(rom, pack_cert(0xFFFFFFFF, goals, [m0_max, m1_max, all_states_member()])),
            "u32::MAX potential gap",
        )

    # ------------------------------------------------------------------
    # 2. Semantic safety boundaries, Controller 2, RTI-without-NMI, DMC T=1
    # ------------------------------------------------------------------

    def test_safety_pc_bounds_rmw4016_rti_and_dmc_t1(self):
        goals = [(0x0001, 0x01, 0xFF)]
        cert_h1 = pack_cert(1, goals, [power_on_member(h=1, targets=[1]), all_states_member()])

        # PC = $FFFE (NOP at $FFFE..$FFFF -> pc > 0xFFFD fails safe_instr!).
        prg_fffe = bytearray(b"\xEA" * 16384)
        struct.pack_into("<HHH", prg_fffe, 0x3FFA, 0x8040, 0xFFFE, 0xEAEA)
        rom_fffe = harness.ines(bytes(prg_fffe))
        m0_fffe = power_on_member(h=1, targets=[1], reset_pc=0xFFFE)
        self.assertRejected(
            run_liftcheck(rom_fffe, pack_cert(1, goals, [m0_fffe, all_states_member()])),
            "PC=$FFFE",
        )

        # PC = $FFFD (1-byte NOP at $FFFD advances PC to $FFFE -> rejected!).
        prg_fffd = bytearray(b"\xEA" * 16384)
        struct.pack_into("<HHH", prg_fffd, 0x3FFA, 0x8040, 0xFFFD, 0xEAEA)
        rom_fffd = harness.ines(bytes(prg_fffd))
        m0_fffd = power_on_member(h=1, targets=[1], reset_pc=0xFFFD)
        self.assertRejected(
            run_liftcheck(rom_fffd, pack_cert(1, goals, [m0_fffd, all_states_member()])),
            "PC=$FFFD -> $FFFE",
        )

        # All 6 official RMW opcodes targeting $4016 (absolute): ASL, ROL, LSR, ROR, DEC, INC.
        for name, opcode in (("ASL", 0x0E), ("ROL", 0x2E), ("LSR", 0x4E), ("ROR", 0x6E), ("DEC", 0xCE), ("INC", 0xEE)):
            rom_rmw = make_rom(bytes([opcode, 0x16, 0x40, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x08, 0x80]))
            self.assertRejected(run_liftcheck(rom_rmw, cert_h1), f"{name} $4016")

        # Page-crossing abx_addr RMW hitting $4016: LDX #$F6; INC $3F20,X -> $3F20 + $F6 = $4016!
        rom_rmw_cross = make_rom(bytes([0xA2, 0xF6, 0xFE, 0x20, 0x3F, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x0A, 0x80]))
        self.assertRejected(run_liftcheck(rom_rmw_cross, cert_h1), "INC $3F20,X with X=$F6")

        # Unknown-index RMW possibly hitting $4016: LDA $2007; AND #$1F; TAX; INC $4000,X.
        rom_rmw_unk = make_rom(
            bytes([0xAD, 0x07, 0x20, 0x29, 0x1F, 0xAA, 0xFE, 0x00, 0x40, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x0E, 0x80])
        )
        self.assertRejected(run_liftcheck(rom_rmw_unk, cert_h1), "INC $4000,X with X in 0..31")

        # KIND_UNTIL_RTI must NOT stop on an RTI executed before any EvNmi (has_nmi == false):
        # Reset pushes ($800E, $24), executes RTI -> $800E sets goal $01 = 1 immediately!
        rom_fake_rti = make_rom(
            bytes([
                0xA9, 0x80, 0x48,  # $8000: LDA #$80; PHA
                0xA9, 0x0E, 0x48,  # $8003: LDA #$0E; PHA
                0xA9, 0x24, 0x48,  # $8006: LDA #$24; PHA
                0x40,              # $8009: RTI -> $800E (no NMI!)
                0xEA, 0xEA, 0xEA, 0xEA,
                0xA9, 0x01, 0x85, 0x01,  # $800E: sets goal $01=1!
                0x4C, 0x12, 0x80,
            ])
        )
        m0_rti = power_on_member(h=1, targets=[1], kind=KIND_UNTIL_RTI)
        # If KIND_UNTIL_RTI erroneously stopped at $8009's RTI, target 1 (AllStates? wait: cost=0,
        # so give target 1 h=1 at $800E? No, m1 at $800E would fail goal check; give m1 at $800E h=0
        # wouldn't cover h=1 at cost=0; instead test a self-looping reset RTI to $8000 with h=5 where
        # $800E is unreachable vs reachable: even simpler, reset pushes $8000 and does RTI -> $8000,
        # wait if $800E sets goal then m0 (h=1, KIND_UNTIL_RTI, targets=[1]) MUST reject!)
        self.assertRejected(
            run_liftcheck(rom_fake_rti, pack_cert(1, goals, [m0_rti, all_states_member()])),
            "KIND_UNTIL_RTI fake RTI before NMI",
        )

        # DmcSilentBound at T=1 (wait_for_start=True, require_dmc_silent=True):
        # Writing $4015 = #$10 on instruction 2 (at cost=0, where Start flips cost to 1 == h) MUST be rejected!
        rom_dmc_t1 = make_rom(
            bytes([0xA9, 0x10, 0x8D, 0x15, 0x40, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x0A, 0x80])
        )
        m0_dmc = power_on_member(h=1, targets=[1], started=TB_FALSE)
        self.assertRejected(
            run_liftcheck(
                rom_dmc_t1,
                pack_cert(1, goals, [m0_dmc, all_states_member()], wait_for_start=True, require_dmc_silent=True),
            ),
            "DmcSilentBound violated at T=1",
        )

    def test_controller2_start_and_nonstart_attacks_refused(self):
        goals = [(0x0001, 0x01, 0xFF)]
        reset = bytes([0x78, 0xA2, 0xFF, 0x9A, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x09, 0x80])

        # ROM A: reads $4017 bit 0 (Controller 2 A button, NOT Start); if set, writes goal $01=1.
        # Can win with Start NEVER held -> T=1 (from-start) MUST be rejected!
        nmi_p2_a = bytes([
            0xA9, 0x01, 0x8D, 0x16, 0x40,  # strobe 1
            0xA9, 0x00, 0x8D, 0x16, 0x40,  # strobe 0
            0xAD, 0x17, 0x40,              # read P2 bit 0 (A)
            0x29, 0x01, 0xF0, 0x04,        # BEQ done
            0xA9, 0x01, 0x85, 0x01,        # goal!
            0x40,                          # RTI
        ])
        rom_p2_a = make_rom(reset, nmi_p2_a)
        in_p1_only = [
            (INPUT_SPLIT, 3, 0, 1, 2),
            (INPUT_LEAF, 0, 2, 0, 0),
            (INPUT_LEAF, 0, 1, 2, 0),
        ]
        m0_p2 = power_on_member(h=1, targets=[1, 2], started=TB_FALSE)
        m1_p2 = nmi_entry_member(h=1, count_val=0, targets=[], started=TB_FALSE, input_root=0)
        self.assertRejected(
            run_liftcheck(
                rom_p2_a,
                pack_cert(1, goals, [m0_p2, m1_p2, all_states_member()], wait_for_start=True, input_nodes=in_p1_only, extra_targets=[1, 2, 2]),
            ),
            "Controller 2 A reaches goal without Start",
        )

        # ROM B: reads $4017 bit 3 (Controller 2 Start); if set, writes goal $01=1 on that frame (cost=1).
        # Claiming T=2 (from-start) with a P1-only Start DAG MUST be rejected!
        nmi_p2_start = bytes([
            0xA9, 0x01, 0x8D, 0x16, 0x40,
            0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x17, 0x40,              # A
            0xAD, 0x17, 0x40,              # B
            0xAD, 0x17, 0x40,              # Select
            0xAD, 0x17, 0x40,              # Start (bit 3)
            0x29, 0x01, 0xF0, 0x04,
            0xA9, 0x01, 0x85, 0x01,
            0x40,
        ])
        rom_p2_start = make_rom(reset, nmi_p2_start)
        m0_p2s = power_on_member(h=2, targets=[1, 2], started=TB_FALSE)
        m1_p2s = nmi_entry_member(h=2, count_val=0, targets=[], started=TB_FALSE, input_root=0)
        self.assertRejected(
            run_liftcheck(
                rom_p2_start,
                pack_cert(2, goals, [m0_p2s, m1_p2s, all_states_member()], wait_for_start=True, input_nodes=in_p1_only, extra_targets=[1, 2, 2]),
            ),
            "Controller 2 Start reaches goal in 1 frame (T=2 false)",
        )

    # ------------------------------------------------------------------
    # 3. 32 KiB ROM, malformed ROM images, and malformed --expect-* CLI args
    # ------------------------------------------------------------------

    def test_32k_rom_and_malformed_rom_refusals(self):
        rom32 = counter_rom(n=3, size=32768)
        prg32 = rom32[16 : 16 + 32768]
        sha32 = hashlib.sha256(prg32).hexdigest()
        cert32 = counter_cert(n=3, prg_len=32768)
        res = run_liftcheck(
            rom32,
            cert32,
            extra_args=["--expect-bound", "3", "--expect-prg-len", "32768", "--expect-prg-sha256", sha32],
        )
        self.assertAccepted(res, 3)

        # Certificate expecting 16 KiB rejected on 32 KiB ROM.
        self.assertRejected(run_liftcheck(rom32, counter_cert(n=3, prg_len=16384)), "prg_len 16384 vs 32768")

        # Malformed / unsupported ROM images.
        rom16 = counter_rom(n=2)
        cert16 = counter_cert(n=2)
        self.assertRejected(run_liftcheck(b"", cert16), "empty ROM")
        self.assertRejected(run_liftcheck(rom16[:15], cert16), "15-byte ROM")
        bad_magic = bytearray(rom16)
        bad_magic[0] = ord("X")
        self.assertRejected(run_liftcheck(bytes(bad_magic), cert16), "bad iNES magic")
        no_prg = bytearray(rom16[:16])
        no_prg[4] = 0
        self.assertRejected(run_liftcheck(bytes(no_prg), cert16), "prg_len=0")
        self.assertRejected(run_liftcheck(rom16[:-1], cert16), "truncated PRG")

        # NES 2.0 8 KiB PRG (exponent E=13, MM=0 -> 8192 bytes, not NROM 16/32 KiB).
        nes2_8k = bytearray(b"NES\x1a" + bytes(12)) + b"\xEA" * 8192
        nes2_8k[4] = 13 << 2
        nes2_8k[7] = 0x08
        nes2_8k[9] = 0x0F
        self.assertRejected(run_liftcheck(bytes(nes2_8k), cert16), "NES 2.0 8 KiB PRG")

        # Every NES 2.0 shift count for PRG RAM is a size, 15 (2 MiB) as well as 14, and the theorem
        # holds for a cartridge with RAM of any size: https://www.nesdev.org/wiki/NES_2.0#PRG-(NV)RAM/EEPROM
        for shift in (0, 7, 14, 15):
            nes2_ram = bytearray(rom16)
            nes2_ram[7] = 0x08
            nes2_ram[10] = shift
            self.assertAccepted(run_liftcheck(bytes(nes2_ram), cert16), 2)

        # Non-standard console types in byte 7: PlayChoice-10 (2) and Extended (3).
        for ct in (2, 3):
            r = bytearray(rom16)
            r[7] = ct
            self.assertRejected(run_liftcheck(bytes(r), cert16), f"console type {ct}")

        # NES 2.0 mapper 256 (byte 8 low nibble = 1).
        nes2_m256 = bytearray(rom16)
        nes2_m256[7] = 0x08
        nes2_m256[8] = 0x01
        self.assertRejected(run_liftcheck(bytes(nes2_m256), cert16), "NES 2.0 mapper 256")

    def test_malformed_expect_cli_options_refused(self):
        rom = counter_rom(n=2)
        cert = counter_cert(n=2)
        bad_args_list = [
            ["--expect-bound"],
            ["--expect-bound", "-1"],
            ["--expect-bound", "4294967296"],
            ["--expect-bound", "abc"],
            ["--expect-flags", "65536"],
            ["--expect-flags", "0x10000"],
            ["--expect-flags", "0x"],
            ["--expect-clock", "bad"],
            ["--expect-dmc-silent", "yes"],
            ["--expect-goals", ""],
            ["--expect-goals", "0001&FF=01,"],
            ["--expect-goals", "0001=01&FF"],
            ["--expect-goals", "0001&100=01"],
            ["--expect-goals", "0002&FF=01,0001&FF=01"],
            ["--expect-prg-sha256", "0" * 63],
            ["--expect-prg-sha256", "0" * 65],
            ["--expect-prg-sha256", "g" * 64],
        ]
        for extra in bad_args_list:
            self.assertRejected(run_liftcheck(rom, cert, extra_args=extra), f"CLI {extra}")

    # ------------------------------------------------------------------
    # 4. Wrapper hardening regressions in tools/liftcheck/src/main.rt
    # ------------------------------------------------------------------

    def test_wrapper_rejects_duplicate_expect_flags(self):
        """Finding W1: repeated --expect-* flags fail with exit code 2 and name the flag."""
        rom = counter_rom(n=3)
        cert = counter_cert(n=3)
        sha = hashlib.sha256(rom[16 : 16 + 16384]).hexdigest()
        cases = [
            ("--expect-bound", ["99999", "3"]),
            ("--expect-clock", ["from-start", "from-power-on"]),
            ("--expect-flags", ["0x0001", "0x0000"]),
            ("--expect-dmc-silent", ["1", "0"]),
            ("--expect-goals", ["0002&FF=99", "0001&FF=01"]),
            ("--expect-prg-len", ["32768", "16384"]),
            ("--expect-prg-sha256", ["0" * 64, sha]),
        ]
        for flag, (first, second) in cases:
            res = run_liftcheck(rom, cert, extra_args=[flag, first, flag, second])
            self.assertEqual(res.returncode, 2, f"{flag}: rc={res.returncode} stderr={res.stderr!r}")
            self.assertIn("rejected:", res.stderr)
            self.assertIn(flag, res.stderr)

    def test_wrapper_rejects_ines1_pal_flags10_and_dirty_bytes9_11(self):
        """Finding W2: iNES 1.0 bytes 9-15 must be zero for clean NTSC."""
        base = counter_rom(n=2)
        cert = counter_cert(n=2)
        for off, val, label in (
            (9, 0x02, "byte 9 reserved bits"),
            (10, 0x02, "Flags 10 PAL"),
            (11, 0x01, "byte 11 non-zero"),
            (12, 0x01, "byte 12 non-zero"),
            (13, 0x01, "byte 13 non-zero"),
            (14, 0x01, "byte 14 non-zero"),
            (15, 0x01, "byte 15 non-zero"),
        ):
            rom = bytearray(base)
            rom[off] = val
            self.assertRejected(run_liftcheck(bytes(rom), cert), label)
        # Combined dirty bytes 9..11.
        rom_dirty = bytearray(base)
        rom_dirty[9] = 0xFE
        rom_dirty[10] = 0xFF
        rom_dirty[11] = 0xFF
        self.assertRejected(run_liftcheck(bytes(rom_dirty), cert), "dirty bytes 9..11")

    def test_wrapper_rejects_nes2_nonstandard_expansion_device(self):
        """Finding W3: NES 2.0 byte 15 accepts only 0 or 1; reserved byte 12/13 bits rejected."""
        base = counter_rom(n=2)
        cert = counter_cert(n=2)
        # Byte 15 = 0 (unspecified) and 1 (standard NES/Famicom controllers) are accepted.
        for ok_dev in (0x00, 0x01):
            rom = bytearray(base)
            rom[7] = 0x08
            rom[15] = ok_dev
            self.assertAccepted(run_liftcheck(bytes(rom), cert), 2)
        # Non-standard expansion devices and reserved bits in bytes 12, 13, 15 are rejected.
        for mods, label in (
            ({7: 0x08, 15: 0x02}, "byte 15 = 0x02 (Four Score)"),
            ({7: 0x08, 15: 0x03}, "byte 15 = 0x03 (Famicom 4P)"),
            ({7: 0x08, 15: 0x2B}, "byte 15 = 0x2B (Famicom mic)"),
            ({7: 0x08, 15: 0x40}, "byte 15 reserved bit 6"),
            ({7: 0x08, 12: 0x04}, "byte 12 reserved bit 2"),
            ({7: 0x08, 13: 0x01}, "byte 13 non-zero"),
        ):
            rom = bytearray(base)
            for k, v in mods.items():
                rom[k] = v
            self.assertRejected(run_liftcheck(bytes(rom), cert), label)

    def test_wrapper_rejects_nes2_misc_roms_and_trailing_bytes(self):
        """Finding W3b/W4: NES 2.0 byte 14 misc ROMs and trailing bytes after CHR are rejected."""
        base = counter_rom(n=2)
        cert = counter_cert(n=2)
        rom_misc = bytearray(base)
        rom_misc[7] = 0x08
        rom_misc[14] = 0x01
        self.assertRejected(run_liftcheck(bytes(rom_misc), cert), "NES 2.0 byte 14 misc ROMs")

        rom_misc_rsv = bytearray(base)
        rom_misc_rsv[7] = 0x08
        rom_misc_rsv[14] = 0x04
        self.assertRejected(run_liftcheck(bytes(rom_misc_rsv), cert), "NES 2.0 byte 14 reserved")

        self.assertRejected(run_liftcheck(base + b"\xAA" * 1024, cert), "trailing 1024 bytes")
        self.assertRejected(run_liftcheck(base + b"\x00", cert), "trailing 1 byte")

    # ------------------------------------------------------------------
    # 5. Model-scope and vacuity witnesses (pinning boundaries of the claim)
    # ------------------------------------------------------------------

    def test_bound_zero_vacuity_witness(self):
        """Finding A1: bound_t=0 prints `vacuous 0` (exit 0) and `--expect-bound 0` is refused."""
        prg_jam = bytearray(b"\x02" * 16384)  # 0x02 = unofficial JAM opcode everywhere
        struct.pack_into("<HHH", prg_jam, 0x3FFA, 0x8000, 0x8000, 0x8000)
        rom_jam = harness.ines(bytes(prg_jam))
        cert_zero = pack_cert(
            0,
            [(0x0000, 0x00, 0xFF)],
            [all_states_member()],
            init_member=0,
            all_states_idx=0,
            wait_for_start=True,
            require_dmc_silent=True,
        )
        res = run_liftcheck(rom_jam, cert_zero)
        self.assertEqual(res.returncode, 0, res.stderr)
        line = res.stdout.strip()
        self.assertTrue(line.startswith("vacuous 0 "), f"expected 'vacuous 0 ...', got {line!r}")
        self.assertIn("flags=0x0003(wait_for_start=1,require_dmc_silent=1)", line)

        # `--expect-bound 0` must be refused even when the certificate itself is vacuous.
        res_exp0 = run_liftcheck(rom_jam, cert_zero, extra_args=["--expect-bound", "0"])
        self.assertRejected(res_exp0, "--expect-bound 0")
        self.assertIn("vacuous", res_exp0.stderr.lower())

    def test_stack_page_goal_mid_instruction_console_counterexample(self):
        """Finding A2: stack-page goal holds mid-JSR on a console frame end (< 30 frames);
        liftcheck refuses goals in `$0100-$01FF` with a message explaining why.
        """
        # 29-cycle loop (coprime to 29780 and 29781 cycles/frame):
        #   $8000: LDA #$00; STA $01FD; STA $01FC; JSR $8012
        #   $8012: PLA; PLA; NOP; JMP $8000
        # Cycle 4 of JSR writes $01FD=$80 while $01FC is still $00; Cycle 5 writes $01FC=$0A.
        # At every instruction boundary ($01FC, $01FD) is (00,00), (0A,00), or (0A,80) — never (00,80).
        reset = bytearray(b"\xEA" * 0x20)
        part1 = bytes([
            0xA9, 0x00,        # $8000: LDA #$00
            0x8D, 0xFD, 0x01,  # $8002: STA $01FD
            0x8D, 0xFC, 0x01,  # $8005: STA $01FC
            0x20, 0x12, 0x80,  # $8008: JSR $8012 (pushes $80 to $01FD on cycle 4, $0A to $01FC on cycle 5)
        ])
        part2 = bytes([
            0x68,              # $8012: PLA
            0x68,              # $8013: PLA
            0xEA,              # $8014: NOP
            0x4C, 0x00, 0x80,  # $8015: JMP $8000
        ])
        reset[0 : len(part1)] = part1
        reset[0x12 : 0x12 + len(part2)] = part2
        rom = make_rom(bytes(reset))
        goals = [(0x01FC, 0x00, 0xFF), (0x01FD, 0x80, 0xFF)]

        # 1. Wrapper refuses stack-page goals because frame ends can fall between the two JSR writes.
        m0 = member_rec(
            h=100, kind=KIND_UNTIL_PC, pc=0x8000, stop_pc=0x8000, started=TB_TRUE,
            a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
            shift0=(0, 0xFF), shift1=(0, 0xFF),
            nmi_enabled=TB_FALSE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=0,
            ram=[(0x01FC, 0x00, 0xFF), (0x01FD, 0x00, 0xFF)],
            default_targets=[0, 1],
        )
        m1 = member_rec(
            h=100, kind=KIND_UNTIL_PC, pc=0x8000, stop_pc=0x8000, started=TB_TRUE,
            s=(0xFD, 0xFF), p=(0x04, 0x04),
            nmi_enabled=TB_FALSE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=0,
            ram=[(0x01FC, 0x0A, 0xFF), (0x01FD, 0x80, 0xFF)],
            default_targets=[1],
        )
        cert = pack_cert(100, goals, [m0, m1, all_states_member()])
        res_lc = run_liftcheck(rom, cert)
        self.assertRejected(res_lc, "stack-page goal must be refused")
        self.assertIn("stack page", res_lc.stderr.lower())
        self.assertIn("jsr", res_lc.stderr.lower())

        # 2. On the actual console (`ratnes`), the same goal holds at a frame end within 30 frames!
        with tempfile.TemporaryDirectory() as td:
            rom_path = os.path.join(td, "jsr_stack.nes")
            with open(rom_path, "wb") as f:
                f.write(rom)
            res = harness.ratnes(
                "run", rom_path, "--frames", "30", "--split", "goal=ram:eq:01FC:00,eq:01FD:80"
            )
            self.assertEqual(res.returncode, 0, res.stderr.decode("utf-8", "replace"))
            out = res.stdout.decode("utf-8", "replace")
            matches = [int(m.group(1)) for line in out.splitlines() if (m := SPLIT_FRAME_RE.match(line))]
            self.assertEqual(len(matches), 1, f"expected mid-JSR frame-end hit in <30 frames, got:\n{out}")
            self.assertLess(matches[0], 30)

    def test_controller_power_on_shift_and_9th_read_model_assumptions(self):
        """Finding H1: L fixes power-on shift0=0 (before first strobe) and 9th+ read=1 (OEM plugged-in pad)."""
        goals = [(0x0001, 0x01, 0xFF)]

        # Witness M4: reads $4016 WITHOUT strobing; sets goal $01=1 if bit 0 == 1, else spins.
        # Real CD4021B power-on latches are undefined; L fixes shift0=0 and accepts T=100!
        rom_nostrobe = make_rom(bytes([
            0xAD, 0x16, 0x40,  # $8000: LDA $4016 (no prior strobe!)
            0x29, 0x01,        # $8003: AND #$01
            0xF0, 0x04,        # $8005: BEQ $800B
            0xA9, 0x01, 0x85, 0x01,  # $8007: unreachable in L: STA $01
            0x4C, 0x0B, 0x80,  # $800B: JMP $800B
        ]))
        m_idle = member_rec(
            h=100, kind=KIND_UNTIL_PC, pc=0x800B, stop_pc=0x800B, started=TB_TRUE,
            s=(0xFD, 0xFF), p=(0x04, 0x04),
            nmi_enabled=TB_FALSE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            ram=[(0x0001, 0x00, 0xFF)], default_targets=[1],
        )
        m0_ns = power_on_member(h=100, targets=[1], kind=KIND_UNTIL_PC, stop_pc=0x800B, ram=[(0x0001, 0x00, 0xFF)])
        self.assertAccepted(run_liftcheck(rom_nostrobe, pack_cert(100, goals, [m0_ns, m_idle, all_states_member()])), 100)

        # Witness M5: strobes $4016, reads $4017 9 times; sets goal $01=1 if 9th read bit 0 == 0.
        # Real NES-001 with Player 2 unplugged returns 0 on 9th read; L forces 1 and accepts T=100!
        code_9th = bytes([
            0xA9, 0x01, 0x8D, 0x16, 0x40,  # $8000: strobe 1
            0xA9, 0x00, 0x8D, 0x16, 0x40,  # $8005: strobe 0
        ]) + bytes([0xAD, 0x17, 0x40]) * 9 + bytes([  # 9x LDA $4017 (27 bytes -> $8025)
            0x29, 0x01,        # $8025: AND #$01
            0xD0, 0x04,        # $8027: BNE $802D (always taken in L!)
            0xA9, 0x01, 0x85, 0x01,  # $8029: unreachable in L: STA $01
            0x4C, 0x2D, 0x80,  # $802D: JMP $802D
        ])
        rom_9th = make_rom(code_9th)
        m_idle9 = member_rec(
            h=100, kind=KIND_UNTIL_PC, pc=0x802D, stop_pc=0x802D, started=TB_TRUE,
            s=(0xFD, 0xFF), p=(0x04, 0x04),
            nmi_enabled=TB_FALSE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            ram=[(0x0001, 0x00, 0xFF)], default_targets=[1],
        )
        m0_9 = power_on_member(h=100, targets=[1], kind=KIND_UNTIL_PC, stop_pc=0x802D, ram=[(0x0001, 0x00, 0xFF)])
        self.assertAccepted(run_liftcheck(rom_9th, pack_cert(100, goals, [m0_9, m_idle9, all_states_member()])), 100)


# ----------------------------------------------------------------------
# Round 6 helpers
# ----------------------------------------------------------------------


def straight_edge(code, target, *, source=None, elapsed=0, at=0x8040, reset=b"\x4c\x00\x80", v2=False):
    """One UNTIL_PC obligation from `at` to a trailing `JMP` (as `test_batch.straight`).

    A v1 file runs the obligation through the in-place fast step (`cert.rt`
    straight runs). A v2 file with constant prices runs the same members through
    the general abstract step only. The claimed bound is 1 in both.
    """
    stop = at + len(code)
    rom = make_rom(reset, code + bytes((0x4C, stop & 255, stop >> 8)), nmi_addr=at)
    initial = base.power_on_member(1, [])
    extra = base.power_on_member(1, [2])
    extra.update(kind=base.KIND_UNTIL_PC, pc=at, stop_pc=stop, min_until_tick=100,
                 shift0=(0xAA, 255), shift1=(0x55, 255))
    extra.update(source or {})
    want = base.member_rec(
        1, base.KIND_UNTIL_NMI, pc=stop, p=(4, 4), started=base.TB_TRUE,
        nmi_enabled=base.TB_FALSE, nmi_pending=base.TB_FALSE,
        nmi_inhibit=base.TB_FALSE, dmc_active=base.TB_FALSE,
        min_until_tick=100 - elapsed, ram=[(1, 0, 255)],
    )
    want.update(target)
    members = [initial, extra, want, base.all_states_member()]
    if v2:
        return rom, pack_cert_v2(1, [(1, 1, 255)], members, [pot_const()] * len(members),
                                 require_dmc_silent=True)
    return rom, base.pack_cert(1, [(1, 1, 255)], members, require_dmc_silent=True)


def run_blocks(rom, meta, pages, *opts):
    with tempfile.TemporaryDirectory() as td:
        path = os.path.join(td, "records.rblk")
        with open(path, "wb") as f:
            f.write(pages)
        return run_liftcheck(rom, meta, ["--blocks", path, *opts])


def run_alias(rom, cert, extra_args=()):
    """`liftcheck check-v3 ROM CERT ...`, the alias routed through the shared lower path."""
    with tempfile.TemporaryDirectory() as td:
        rom_path = os.path.join(td, "test.nes")
        cert_path = os.path.join(td, "test.rlft")
        with open(rom_path, "wb") as f:
            f.write(rom)
        with open(cert_path, "wb") as f:
            f.write(cert)
        return subprocess.run([LIFTCHECK, "check-v3", rom_path, cert_path, *extra_args],
                              capture_output=True, text=True, timeout=30)


def run_bracket(image, cert, film, goal, cycles=False):
    with tempfile.TemporaryDirectory() as td:
        paths = []
        movie = "p.rnm" if cycles else "p.raw"
        for name, data in (("g.nes", image), ("c.rlft", cert), (movie, film)):
            path = os.path.join(td, name)
            with open(path, "wb") as f:
                f.write(data)
            paths.append(path)
        tail = ["--cycles"] if cycles else []
        return subprocess.run([LIFTCHECK, "bracket", *paths, *map(str, goal), *tail],
                              capture_output=True, text=True, timeout=60)


def borrow_rom(wrap):
    """Reset stores $10 to $00. Each NMI subtracts 1 from the 24-bit word $00:$01:$02
    (SEC; SBC #1; SBC #0; SBC #0), then tests the new word.

    wrap=True sets $03 = 1 once the word is >= $F00000. The word goes $10, $0F, ...,
    $00, then borrows out of the top byte to $FFFFFF in the 17th NMI, the first
    frame that reaches the goal. wrap=False sets $03 = 1 once the word is < 1,
    which first happens in the 16th NMI with no borrow out of the top byte.
    """
    reset, loop_pc = std_reset(init_writes=[(0x00, 0x10)])
    nmi = bytes([
        0x38, 0xA5, 0x00, 0xE9, 0x01, 0x85, 0x00,
        0xA5, 0x01, 0xE9, 0x00, 0x85, 0x01,
        0xA5, 0x02, 0xE9, 0x00, 0x85, 0x02,
    ])
    if wrap:
        # Unsigned 24-bit word >= $F00000, as in test_liftcheck_v3.
        nmi += bytes([
            0xA5, 0x02, 0xC9, 0xF0, 0x90, 20, 0xD0, 14,
            0xA5, 0x01, 0xC9, 0x00, 0x90, 12, 0xD0, 6,
            0xA5, 0x00, 0xC9, 0x00, 0x90, 4,
            0xA9, 0x01, 0x85, 0x03,
            0x40,
        ])
    else:
        # Unsigned 24-bit word < $000001: BCC to the hit, BNE to the RTI.
        nmi += bytes([
            0xA5, 0x02, 0xC9, 0x00, 0x90, 17, 0xD0, 14,
            0xA5, 0x01, 0xC9, 0x00, 0x90, 9, 0xD0, 6,
            0xA5, 0x00, 0xC9, 0x01, 0x90, 1,
            0x40,
            0xA9, 0x01, 0x85, 0x03,
            0x40,
        ])
    return base.make_rom(reset, nmi), loop_pc


def borrow_wrap_cert(loop_pc, bound_t, pot):
    members = [
        v3_power_on_member(bound_t, [0, 1, 2, 3], [1]),
        v3_nmi_member(0, loop_pc, [(3, 0, 0xFF)], [1, 2]),
        base.all_states_member(),
    ]
    return pack_cert_v3(bound_t, [(3, 1, 0xFF)], members, [pot_v3(), pot, pot_v3()])


def borrow_wrap_exact_cert(loop_pc, bound_t):
    """Constant prices: one NMI row per word value 16..0, priced at the value."""
    members = [v3_power_on_member(bound_t, [0, 1, 2, 3], [1])]
    for w in range(16, -1, -1):
        # The row for w names the row for w - 1. At w = 0 the goal is reached
        # and the borrowed word leaves the table.
        nxt = len(members) + 1
        ram = [(0, w, 0xFF), (1, 0, 0xFF), (2, 0, 0xFF), (3, 0, 0xFF)]
        members.append(v3_nmi_member(w, loop_pc, ram, [nxt]))
    members.append(base.all_states_member())
    return pack_cert_v3(bound_t, [(3, 1, 0xFF)], members, [pot_v3()] * len(members))


def slot24(direction, mul, val_min, val_max):
    # Bytes $00 (low), $01, $02 (high) form one 24-bit SLOT_BIN word.
    return slot_bin(direction, mul, 1, 2, val_min, val_max, a0=0, a3=0xFFFF)


class Attack6Tests(unittest.TestCase):
    """Round 6. A test that passes pins a defence; `expectedFailure` marks a finding."""

    def check_both_steps(self, accepted, code, target, **kw):
        # Fast and general steps must agree, raw and packed with two workers.
        rom, raw = straight_edge(code, target, **kw)
        _, general = straight_edge(code, target, v2=True, **kw)
        meta, pages = pack(raw)
        runs = (("v1 in-place", run_liftcheck(rom, raw)),
                ("v1 packed --jobs 2", run_blocks(rom, meta, pages, "--jobs", "2")),
                ("v2 general step", run_liftcheck(rom, general)))
        for name, r in runs:
            with self.subTest(path=name, code=code.hex(), target=target, elapsed=kw.get("elapsed")):
                self.assertEqual(r.returncode, 0 if accepted else 1, (r.stdout, r.stderr))
                if accepted:
                    self.assertTrue(r.stdout.startswith("accepted 1 "), r.stdout)
                else:
                    self.assertIn("rejected:", r.stderr)
                    self.assertEqual(r.stdout, "")

    # -- In-place step (crates/lift/src/fast.rt) against the general step ----

    def test_a6_rts_into_8000_and_ffff(self):
        # RTS pulls $7FFF and resumes at $8000. The in-place step refuses a
        # pulled address below $8000 (its dummy read is at $7FFF); the general
        # step must still give PC = $8000 in 6 cycles.
        # https://www.nesdev.org/6502_cpu.txt (RTS)
        stop = 0x8041
        reset = bytes((0xA9, 0x2A, 0x4C, stop & 255, stop >> 8))  # LDA #$2A; JMP stop
        src = dict(s=(0xFD, 255), ram=[(1, 0, 255), (0x1FE, 0xFF, 255), (0x1FF, 0x7F, 255)])
        post = dict(a=(0x2A, 255), s=(0xFF, 255))
        self.check_both_steps(True, b"\x60", post, source=src, elapsed=11, reset=reset)
        self.check_both_steps(False, b"\x60", post, source=src, elapsed=10, reset=reset)
        self.check_both_steps(False, b"\x60", {**post, "a": (0x2B, 255)}, source=src,
                              elapsed=11, reset=reset)
        # A pulled $FFFE resumes at $FFFF, past the last safe PC ($FFFD).
        top = dict(s=(0xFD, 255), ram=[(1, 0, 255), (0x1FE, 0xFE, 255), (0x1FF, 0xFF, 255)])
        self.check_both_steps(False, b"\x60", {}, source=top, elapsed=6)

    def test_a6_plp_clearing_i_is_unsafe(self):
        # PLP; SEI; NOP. The SEI boundary has I clear when the pulled byte has
        # bit 2 clear, so the IRQ guard must fail on both paths.
        # https://www.nesdev.org/wiki/Status_flags
        code = bytes.fromhex("28 78 ea")
        for pulled, ok in ((0x04, True), (0x00, False), (0xFB, False)):
            with self.subTest(pulled=pulled):
                src = dict(s=(0xFE, 255), ram=[(1, 0, 255), (0x1FF, pulled, 255)])
                self.check_both_steps(ok, code, dict(s=(0xFF, 255)), source=src, elapsed=8)

    def test_a6_indirect_y_device_and_partial_pointer(self):
        # LDA ($20),Y with pointer $2000 and Y = 2 reads PPUSTATUS, which clears
        # vblank. The in-place operand reader only takes RAM or PRG.
        # https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS
        code = bytes.fromhex("b1 20 ea")
        src = dict(y=(2, 255), vblank=base.TB_TRUE,
                   ram=[(1, 0, 255), (0x20, 0x00, 255), (0x21, 0x20, 255)])
        self.check_both_steps(True, code, dict(vblank=base.TB_FALSE), source=src, elapsed=7)
        self.check_both_steps(False, code, dict(vblank=base.TB_TRUE), source=src, elapsed=7)
        self.check_both_steps(False, code, dict(vblank=base.TB_FALSE), source=src, elapsed=6)
        # A pointer whose low bit is unknown selects $0040 or $0041. Neither
        # operand may be claimed. The in-place step needs exact pointer bytes,
        # so all three runs take the general step's any-address read here: it
        # drops the operand entirely (not even the shared bits a=(4, $FE)) and
        # allows a page-crossing sixth cycle (8 cycles to the stop, not 7).
        src = dict(y=(0, 255), ram=[(1, 0, 255), (0x20, 0x40, 0xFE), (0x21, 0x00, 255),
                                    (0x40, 4, 255), (0x41, 5, 255)])
        loose = dict(min_until_tick=0)
        self.check_both_steps(True, code, loose, source=src)
        self.check_both_steps(True, code, {}, source=src, elapsed=8)
        self.check_both_steps(False, code, {}, source=src, elapsed=7)
        for a in ((4, 255), (5, 255), (4, 0xFE)):
            self.check_both_steps(False, code, {**loose, "a": a}, source=src)

    def test_a6_zero_page_indexed_store_and_partial_rmw(self):
        # STA $F0,X with X = $20 writes $0010 (zero-page wrap), never $0110.
        # https://www.nesdev.org/wiki/CPU_addressing_modes
        code = bytes.fromhex("95 f0 ea")
        src = dict(a=(0x5A, 255), x=(0x20, 255),
                   ram=[(1, 0, 255), (0x10, 0, 255), (0x110, 0, 255)])
        good = [(1, 0, 255), (0x10, 0x5A, 255), (0x110, 0, 255)]
        self.check_both_steps(True, code, dict(ram=good), source=src, elapsed=6)
        self.check_both_steps(False, code, dict(ram=good), source=src, elapsed=5)
        self.check_both_steps(False, code, dict(ram=[(1, 0, 255), (0x110, 0x5A, 255)]),
                              source=src, elapsed=6)
        self.check_both_steps(False, code, dict(ram=[(1, 0, 255), (0x10, 0, 255)]),
                              source=src, elapsed=6)
        # INC $02,X with X in {0, 1} may change $0002 or $0003. Neither old
        # value may be claimed afterwards.
        code = bytes.fromhex("f6 02 ea")
        src = dict(x=(0, 254), ram=[(1, 0, 255), (2, 7, 255), (3, 7, 255)])
        self.check_both_steps(True, code, {}, source=src, elapsed=8)
        for addr in (2, 3):
            self.check_both_steps(False, code, dict(ram=[(addr, 7, 255)]), source=src, elapsed=8)

    def test_a6_branch_past_ffff_and_jsr_below_prg(self):
        # BNE +$7F at $FF80 targets $FF82 + $7F = $0001 after the 16-bit wrap.
        # Taken, the next fetch is outside PRG. Not taken, it falls through.
        # https://www.nesdev.org/6502_cpu.txt (relative addressing)
        code = bytes.fromhex("d0 7f")
        self.check_both_steps(True, code, {}, source=dict(p=(0x26, 255)), elapsed=2, at=0xFF80)
        self.check_both_steps(False, code, {}, source=dict(p=(0x26, 255)), elapsed=1, at=0xFF80)
        self.check_both_steps(False, code, {}, source=dict(p=(0x24, 255)), elapsed=100, at=0xFF80)
        # JSR $6000 pushes a return address and jumps below PRG.
        self.check_both_steps(False, bytes.fromhex("20 00 60"), {}, elapsed=100)

    # -- RLFT v3 24-bit slots -------------------------------------------------

    def test_a6_v3_24bit_borrow_out_of_top_byte(self):
        """In the wrap ROM the goal is reached in the 17th frame, when the word borrows
        from $000000 to $FFFFFF.

        Control 1: the same SBC chain with a goal below 1 (no top-byte borrow on the
        way) is priced by a 24-bit POT_DOWN slot and proves exactly 16.
        Control 2: in the wrap ROM, one constant-priced row per word value proves 17.
        Attack: price the wrap ROM's word as if it only rose (POT_UP from $0FFFFF,
        div $1000). Every step that stays in [0, $0FFFFF] raises that price. If the
        24-bit track read the borrow chain as w' = w - 1 without the wrap, the goal
        path (w' >= $F00000) would force w >= $F00001, a price of 0, and the file
        would pass with a claim of 1 + 255 = 256.
        """
        rom, loop_pc = borrow_rom(wrap=False)
        down = pot_v3(comb_mode=COMB_SINGLE, div0=1, slot0=slot24(POT_DOWN, 1, 1, 0x0FFFFF), lim0=1)
        r = run_liftcheck(rom, borrow_wrap_cert(loop_pc, 16, down))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("accepted 16 "), r.stdout)
        r = run_liftcheck(rom, borrow_wrap_cert(loop_pc, 17, down))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("rejected:", r.stderr)
        rom, loop_pc = borrow_rom(wrap=True)
        r = run_liftcheck(rom, borrow_wrap_exact_cert(loop_pc, 17))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("accepted 17 "), r.stdout)
        r = run_liftcheck(rom, borrow_wrap_exact_cert(loop_pc, 18))
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("rejected:", r.stderr)
        rising = pot_v3(comb_mode=COMB_SINGLE, div0=0x1000,
                        slot0=slot24(POT_UP, 1, 0, 0x0FFFFF), lim0=0x0FFFFF)
        for bound in (256, 2):
            with self.subTest(bound=bound):
                r = run_liftcheck(rom, borrow_wrap_cert(loop_pc, bound, rising))
                self.assertEqual(r.returncode, 1, r.stdout)
                self.assertIn("rejected: goal may hold before bound reaches zero", r.stderr)

    # -- Routing of the shared lower-bound path (tools/liftcheck/src/main.rt) --

    def test_a6_check_v3_alias_jobs_carry_and_packed_versions(self):
        code, _ = std_reset()
        rom = base.make_rom(code, bytes([0xE6, 0x00, 0x40]))
        members = [v3_power_on_member(1, [0], [1]), base.all_states_member()]
        goals = [(0, 1, 0xFF)]
        v3 = pack_cert_v3(1, goals, members, [pot_v3(), pot_v3()])
        v1 = base.pack_cert(1, goals, members, init_member=0, all_states_idx=1)
        plain = run_liftcheck(rom, v3)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertTrue(plain.stdout.startswith("accepted 1 "), plain.stdout)
        # `--jobs 2` on a v3 file falls back to the serial checker with the same claim
        # (docs/semantics-lift.md "Two-worker checking" names v1 and v2 only).
        for r in (run_liftcheck(rom, v3, ["--jobs", "2"]), run_alias(rom, v3, ["--jobs", "2"]),
                  run_alias(rom, v3)):
            self.assertEqual((r.returncode, r.stdout), (0, plain.stdout), r.stderr)
        # Carry hints exist only for v1, through either spelling.
        for r in (run_liftcheck(rom, v3, ["--carry-at", "auto"]),
                  run_alias(rom, v3, ["--carry-at", "auto"])):
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("needs a v1 certificate", r.stderr)
        # A zero bound and `--expect-bound 0` keep the A1 treatment through the alias.
        zero = pack_cert_v3(0, goals, [base.all_states_member()], [pot_v3()],
                            init_member=0, all_states_idx=0)
        r = run_alias(rom, zero)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(r.stdout.startswith("vacuous 0 "), r.stdout)
        r = run_alias(rom, v3, ["--expect-bound", "0"])
        self.assertEqual(r.returncode, 1, r.stdout)
        self.assertIn("vacuous", r.stderr)
        # The v3 table must end exactly after the last price record.
        for blob in (v3 + b"\0", v3[:-1], v3 + bytes(80)):
            r = run_liftcheck(rom, blob)
            self.assertEqual(r.returncode, 1, r.stdout)
            self.assertIn("rejected:", r.stderr)
        # Packed metadata is v1 only, although docs/semantics-lift.md says v1/v2.
        meta, pages = pack(v1)
        r = run_blocks(rom, meta, pages)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, plain.stdout)
        for version in (2, 3):
            with self.subTest(version=version):
                other = bytearray(meta)
                struct.pack_into("<H", other, 4, version)
                for opts in ((), ("--jobs", "2")):
                    r = run_blocks(rom, bytes(other), pages, *opts)
                    self.assertEqual(r.returncode, 1, r.stdout)
                    self.assertIn("rejected: unsupported certificate version", r.stderr)

    # -- Bracket (crates/lift/src/witness.rt, tools/liftcheck/src/witness.rt) --

    # Same text as test_witness.CycleTests: five idle frames, then two with Start.
    RNM = ("rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\n"
           "port0 gamepad\nport1 gamepad\nport2 none\n"
           + "f . ........ ........\n" * 5 + "f . ....T... ........\n" * 2).encode()

    @staticmethod
    def zero_bracket_inputs():
        # Imported here: a module-level import would rerun test_witness classes.
        from tests.test_witness import gated_game
        # One AllStates row and bound 0, with both bracket flags and a goal
        # implied by the requested comparisons. The movie wins after 2 paid frames.
        cert = base.pack_cert(0, [(1, 1, 255)], [base.all_states_member()], init_member=0,
                              all_states_idx=0, wait_for_start=True, require_dmc_silent=True)
        return gated_game(), cert, bytes(10) + bytes([8, 0, 8, 0])

    def test_a6_bracket_bound_zero_baseline(self):
        image, cert, film = self.zero_bracket_inputs()
        plain = run_liftcheck(image, cert)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        self.assertTrue(plain.stdout.startswith("vacuous 0 "), plain.stdout)
        for cycles, movie in ((False, film), (True, self.RNM)):
            with self.subTest(cycles=cycles):
                r = run_bracket(image, cert, movie, (0, 2, 1, 1), cycles=cycles)
                # Either the zero bound is printed as such, or it is refused as
                # vacuous. No other rejection may hide it.
                if r.returncode == 0:
                    self.assertIn("bracket lower=0 upper=2 equal=false ", r.stdout)
                else:
                    self.assertIn("vacuous", r.stderr)

    def assert_zero_marked(self, cycles):
        image, cert, film = self.zero_bracket_inputs()
        movie = self.RNM if cycles else film
        r = run_bracket(image, cert, movie, (0, 2, 1, 1), cycles=cycles)
        self.assertEqual(r.returncode, 0, r.stderr)
        header, witness = r.stdout.splitlines()
        self.assertIn("bracket lower=0 upper=2 equal=false ", header)
        self.assertEqual(header.split().count("vacuous=true"), 1)
        self.assertNotIn("vacuous", witness)
        self.assertEqual("source=rnm-cycles" in witness, cycles)

    def test_a6_bracket_goal_free_certificate(self):
        # With no goal records, `covers` holds for any requested comparisons, but
        # the empty goal holds at power-on, so no positive bound can be checked.
        from tests.test_witness import gated_cert, gated_game
        cert = gated_cert(goals=())
        self.assertEqual(run_liftcheck(gated_game(), cert).returncode, 1)
        r = run_bracket(gated_game(), cert, bytes(10) + bytes([8, 0, 8, 0]), (0, 2, 1, 1))
        self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
        self.assertIn("Certificate", r.stderr)
        self.assertEqual(r.stdout, "")

    def test_a6_bracket_bound_zero_is_marked(self):
        self.assert_zero_marked(cycles=False)

    def test_a6_bracket_cycles_bound_zero_is_marked(self):
        self.assert_zero_marked(cycles=True)

    def test_a6_positive_bracket_has_no_vacuity_marker(self):
        from tests.test_witness import gated_cert
        image, _, film = self.zero_bracket_inputs()
        for cycles, movie in ((False, film), (True, self.RNM)):
            with self.subTest(cycles=cycles):
                r = run_bracket(image, gated_cert(), movie, (0, 2, 1, 1), cycles=cycles)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertIn("bracket lower=2 upper=2 equal=true ", r.stdout)
                self.assertNotIn("vacuous", r.stdout)


# ----------------------------------------------------------------------
# RLFT v2 bounds checked against a small independent breadth-first search
# ----------------------------------------------------------------------


def _import_v2_helpers():
    from tests import test_liftcheck_pot as pot_t
    return pot_t


def toy_min_steps_oracle(P, v=4):
    """Exact BFS over L's NMI transitions for the toy speed/position game.

    Each tick is one NMI frame with Right in {0, 1}. Returns the true minimum
    number of L-steps from power-on (0, 0, 0) to goal ($03 == 1).
    """
    from collections import deque
    # Power-on -> first NMI entry takes 1 tick (before NMI 1 sets $00..$03).
    q = deque([(0, 0, 1)])  # (pos, spd, ticks_taken_upon_entering_nmi)
    seen = {(0, 0)}
    while q:
        pos, spd, t = q.popleft()
        for right in (0, 1):
            nspd = min(spd + 1, v) if right else max(spd - 1, 0)
            npos = (pos + nspd) & 0xFFFF
            if npos >= P:
                return t
            if (npos, nspd) not in seen:
                seen.add((npos, nspd))
                q.append((npos, nspd, t + 1))
    raise AssertionError(f"goal P={P} unreachable")


def _make_toy_rom_with_hook(P, hook=b"", v=4, adc_hi_idiom=False, inject_before_bcc=b"",
                            hi_adc_imm=0x00, nmi_extra_prefix=b""):
    """Build toy ROM with arbitrary injected bytes to break WordTrack invariants."""
    p_lo = P & 0xFF
    p_hi = (P >> 8) & 0xFF
    reset = bytes([
        0x78, 0xA2, 0xFF, 0x9A,
        0xA9, 0x80, 0x8D, 0x00, 0x20,
        0x4C, 0x09, 0x80,
    ])
    # Jump target after prefix stays symbolic so relative branches never drift.
    nmi = bytearray(nmi_extra_prefix)
    nmi += bytes([
        0xA9, 0x01, 0x8D, 0x16, 0x40,
        0xA9, 0x00, 0x8D, 0x16, 0x40,
        0xA2, 0x08,
        0xAD, 0x16, 0x40,
        0xCA, 0xD0, 0xFA,
        0x29, 0x01,
        0xF0, 0x0B,
    ])
    add_pos_addr = 0x8040 + len(nmi) + 11 + 6
    nmi += bytes([
        0xA5, 0x02, 0xC9, v,
        0xB0, 0x0B,
        0xE6, 0x02,
        0x4C, add_pos_addr & 0xFF, add_pos_addr >> 8,
        0xA5, 0x02, 0xF0, 0x02, 0xC6, 0x02,
        0x18, 0xA5, 0x00, 0x65, 0x02, 0x85, 0x00,
    ])
    nmi += inject_before_bcc
    if adc_hi_idiom:
        nmi += bytes([0xA5, 0x01, 0x69, hi_adc_imm, 0x85, 0x01])
    else:
        nmi += bytes([0x90, 0x02, 0xE6, 0x01])
    nmi += hook
    nmi += bytes([
        0xA5, 0x01, 0xC9, p_hi,
        0x90, 0x0C, 0xD0, 0x06,
        0xA5, 0x00, 0xC9, p_lo,
        0x90, 0x04,
        0xA9, 0x01, 0x85, 0x03,
        0x40,
    ])
    return make_rom(reset, bytes(nmi))


def _make_sbc16_countdown_rom(N, step=1):
    """16-bit countdown using SBC; sets $02 = 1 when $00:$01 reaches 0."""
    n_lo, n_hi = N & 0xFF, (N >> 8) & 0xFF
    reset = bytes([
        0x78, 0xA2, 0xFF, 0x9A,
        0xA9, n_lo, 0x85, 0x00,
        0xA9, n_hi, 0x85, 0x01,
        0xA9, 0x00, 0x85, 0x02,
        0xA9, 0x80, 0x8D, 0x00, 0x20,
        0x4C, 0x15, 0x80,
    ])
    nmi = bytes([
        0x38,                    # SEC
        0xA5, 0x00,              # LDA $00
        0xE9, step,              # SBC #step
        0x85, 0x00,              # STA $00
        0xA5, 0x01,              # LDA $01
        0xE9, 0x00,              # SBC #$00
        0x85, 0x01,              # STA $01
        0xA5, 0x01,              # LDA $01 (reload AT_HI after STA $01)
        0xC9, 0x00,              # CMP #$00 (hi byte)
        0xD0, 0x0A,              # BNE done
        0xA5, 0x00,              # LDA $00
        0xC9, 0x00,              # CMP #$00 (lo byte)
        0xD0, 0x04,              # BNE done
        0xA9, 0x01,              # LDA #$01
        0x85, 0x02,              # STA $02
        0x40,                    # RTI
    ])
    return make_rom(reset, nmi)


def _make_countdown_mut_rom(N, body_bytes):
    reset = bytes([
        0x78, 0xA2, 0xFF, 0x9A,
        0xA9, N, 0x85, 0x00,
        0xA9, 0x80, 0x8D, 0x00, 0x20,
        0x4C, 0x0D, 0x80,
    ])
    nmi = bytes(body_bytes) + bytes([
        0xD0, 0x04,
        0xA9, 0x01, 0x85, 0x01,
        0x40,
    ])
    return make_rom(reset, nmi)


def _split_toy_v2_parts(P, child0_pot=None, child1_pot=None, child0_h=0, child1_h=0,
                        split_bit=0, child0_bit=0, child1_bit=1, bound_override=None):
    """Build a valid 10-member RLFT v2 cert splitting member 1 (speed=0) on $00 bit 0."""
    pt = _import_v2_helpers()
    t_exact = toy_min_steps_oracle(P, v=4)
    bound_t = t_exact if bound_override is None else bound_override

    def nmi_m(h, spd, targets, extra_ram=()):
        ram = sorted(list(extra_ram) + [
            (0x0002, spd, 0xFF),
            (0x0003, 0x00, 0xFF),
            (0x01FD, 0xA4, 0xFF),
            (0x01FE, 0x09, 0xFF),
            (0x01FF, 0x80, 0xFF),
        ])
        return member_rec(
            h=h, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
            s=(0xFC, 0xFF), p=(0xA4, 0xFF),
            nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=20000, ram=ram, default_targets=targets,
        )

    m1_parent = member_rec(
        h=0, kind=KIND_SPLIT, pc=0x8040, stop_pc=0x0000, started=TB_TRUE,
        s=(0xFC, 0xFF), p=(0xA4, 0xFF),
        nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
        nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
        min_until_tick=20000,
        ram=[
            (0x0002, 0, 0xFF),
            (0x0003, 0x00, 0xFF),
            (0x01FD, 0xA4, 0xFF),
            (0x01FE, 0x09, 0xFF),
            (0x01FF, 0x80, 0xFF),
        ],
        split_bit=split_bit, aux0=8, aux1=9,
    )
    p1 = pt.pot_up(0, 1, 0, P - 4, P + 5, 4)
    members = [
        member_rec(
            h=bound_t, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
            a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
            nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=0, ram=[(0, 0, 0xFF), (1, 0, 0xFF), (2, 0, 0xFF), (3, 0, 0xFF)],
            default_targets=[1],
        ),
        m1_parent,                                                     # 1: split
        nmi_m(1, 0, [2, 7]),                                           # 2
        nmi_m(0, 1, [1, 2, 4]),                                        # 3
        nmi_m(0, 2, [3, 5, 7]),                                        # 4
        nmi_m(0, 3, [4, 6]),                                           # 5
        nmi_m(0, 4, [5, 6]),                                           # 6
        all_states_member(),                                           # 7
        nmi_m(child0_h, 0, [1, 3], extra_ram=[(0x0000, child0_bit, 1)]),  # 8
        nmi_m(child1_h, 0, [1, 3], extra_ram=[(0x0000, child1_bit, 1)]),  # 9
    ]
    pots = [
        pt.pot_const(),
        p1,
        pt.pot_up(0, 1, P - 3, P - 2, 0, 1),
        pt.pot_up(0, 1, 0, P - 3, P + 2, 4),
        pt.pot_up(0, 1, 0, P - 1, P, 4),
        pt.pot_up(0, 1, 0, P - 1, P - 1, 4),
        pt.pot_up(0, 1, 0, P - 1, P - 1, 4),
        pt.pot_const(),
        p1 if child0_pot is None else child0_pot,
        p1 if child1_pot is None else child1_pot,
    ]
    return pt.pack_cert_v2(bound_t, [(0x0003, 0x01, 0xFF)], members, pots, all_states_idx=7), bound_t


class LiftCheckV2AttackTests(unittest.TestCase):
    """Round 8 soundness attacks against RLFT v2 (`cert_v2.rt`, `pot.rt`)."""

    def assertRejected(self, res, msg=""):
        self.assertGreater(res.returncode, 0, f"{msg} exit {res.returncode} {res.stdout!r}")
        self.assertIn("rejected:", res.stderr, f"{msg} {res.stderr!r}")
        self.assertNotIn("accepted ", res.stdout, f"FALSELY ACCEPTED ({msg}): stdout={res.stdout!r}")

    def assertAccepted(self, res, bound):
        self.assertEqual(res.returncode, 0, res.stderr)
        line = res.stdout.strip()
        self.assertTrue(line.startswith(f"accepted {bound} "), f"expected 'accepted {bound} ...', got {line!r}")

    # 1. Ground-truth oracle vs accepted bound and off-by-one boundary rejections.
    def test_v2_oracle_exact_bounds_and_off_by_one_rejected(self):
        pt = _import_v2_helpers()
        for P in (10, 15, 16, 17, 20, 40, 255, 256, 257, 400):
            with self.subTest(P=P):
                t_true = toy_min_steps_oracle(P, v=4)
                rom = pt.make_toy_rom(P, v=4)
                cert, bound_t = pt.build_toy_v2_cert(P)
                self.assertEqual(bound_t, t_true, f"oracle mismatch at P={P}: {t_true} vs {bound_t}")
                self.assertAccepted(run_liftcheck(rom, cert), t_true)
                # Off-by-one bound_t = t_true + 1 must always be rejected.
                bad, _ = pt.build_toy_v2_cert(P, bound_override=t_true + 1)
                self.assertRejected(run_liftcheck(rom, bad), f"P={P} T+1")

    def test_v2_boundary_potentials_limit_div_range_and_wrap(self):
        pt = _import_v2_helpers()
        P = 400
        t_true = toy_min_steps_oracle(P, v=4)
        rom = pt.make_toy_rom(P, v=4)
        good_cert, _ = pt.build_toy_v2_cert(P)
        self.assertAccepted(run_liftcheck(rom, good_cert), t_true)

        # Off-by-one pot_limit (+1..+4) on every member while raising bound_t by 1.
        for ld in (1, 2, 3, 4):
            bad, _ = pt.build_toy_v2_cert(P, bound_override=t_true + 1, limit_delta=ld)
            self.assertRejected(run_liftcheck(rom, bad), f"limit_delta={ld}, T+1")

        # Mutate individual member PotRecs: limit +1, div -1, div +1, w_min/w_max gaps.
        def mut_pot(member_idx, pot_tuple, bound=None):
            # PotRec table is last 8 * 16 bytes.
            buf = bytearray(good_cert)
            off = len(buf) - (8 - member_idx) * 16
            d, div, wl, wh, wmin, wmax, lim = pot_tuple
            struct.pack_into("<BBHHHHHI", buf, off, d, 0, div, wl, wh, wmin, wmax, lim)
            if bound is not None:
                struct.pack_into("<I", buf, 8, bound)
            return bytes(buf)

        # Member 1: w_max + 1 (P-3), pot_limit + 1, pot_div 3, pot_div 0.
        self.assertRejected(run_liftcheck(rom, mut_pot(1, pt.pot_up(0, 1, 0, P - 3, P + 5, 4))), "m1 w_max+1")
        self.assertRejected(run_liftcheck(rom, mut_pot(1, pt.pot_up(0, 1, 0, P - 4, P + 6, 4))), "m1 lim+1")
        self.assertRejected(run_liftcheck(rom, mut_pot(1, pt.pot_up(0, 1, 0, P - 4, P + 5, 3))), "m1 div=3")
        self.assertRejected(run_liftcheck(rom, mut_pot(1, pt.pot_up(0, 1, 0, P - 4, P + 5, 0))), "m1 div=0")
        self.assertRejected(run_liftcheck(rom, mut_pot(1, pt.pot_up(0, 1, 1, P - 4, P + 5, 4))), "m1 w_min=1 gap")
        # Member 2: leave a reachable gap at P-3 (rejected); shrinking out unreachable (P-2, 0) stays accepted.
        self.assertRejected(run_liftcheck(rom, mut_pot(2, pt.pot_up(0, 1, P - 2, P - 2, 0, 1))), "m2 gap at P-3")
        self.assertAccepted(run_liftcheck(rom, mut_pot(2, pt.pot_up(0, 1, P - 3, P - 3, 0, 1))), t_true)
        # Member 3 (speed 1): shrinking w_max to P-4 leaves reachable (P-3, 1) uncovered.
        self.assertRejected(run_liftcheck(rom, mut_pot(3, pt.pot_up(0, 1, 0, P - 4, P + 2, 4))), "m3 gap at P-3")
        # Member 6 (speed 4): pot_limit + 1 breaks self-loop potential inequality.
        self.assertRejected(run_liftcheck(rom, mut_pot(6, pt.pot_up(0, 1, 0, P - 1, P, 4))), "m6 lim+1")
        self.assertRejected(run_liftcheck(rom, mut_pot(6, pt.pot_up(0, 1, 0, P - 1, P - 1, 3))), "m6 div=3")
        # AllStates (member 7) carrying non-CONST PotRec must be rejected.
        self.assertRejected(run_liftcheck(rom, mut_pot(7, pt.pot_up(0, 1, 0, 10, 10, 1))), "AllStates non-const")
        # Init member (member 0) with w_min != 0 on POT_UP must be rejected.
        self.assertRejected(run_liftcheck(rom, mut_pot(0, pt.pot_up(0, 1, 1, 10, 10, 1))), "init w_min!=0")

        # POT_DOWN off-by-one on countdown timer.
        N = 20
        rom_cd = pt.make_countdown_rom(N)
        m_cd = [
            member_rec(
                h=N, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
                a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
                nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=0, ram=[(0, 0, 0xFF), (1, 0, 0xFF)], default_targets=[1],
            ),
            member_rec(
                h=0, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
                s=(0xFC, 0xFF), p=(0xA4, 0xFF),
                nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=20000,
                ram=[(1, 0, 0xFF), (0x01FD, 0xA4, 0xFF), (0x01FE, 0x0D, 0xFF), (0x01FF, 0x80, 0xFF)],
                default_targets=[1],
            ),
            all_states_member(),
        ]
        # pot_limit = 0 instead of 1 gives h = N at entry, claiming N+1 (false!).
        m_cd_bad = [dict(m_cd[0], h=N + 1), m_cd[1], m_cd[2]]
        self.assertRejected(
            run_liftcheck(rom_cd, pt.pack_cert_v2(
                N + 1, [(1, 1, 0xFF)], m_cd_bad,
                [pt.pot_const(), pt.pot_down(0, pt.WORD_8BIT, 1, N, 0, 1), pt.pot_const()],
            )),
            "POT_DOWN pot_limit=0 claiming N+1",
        )

    def test_v2_wordtrack_write_and_aliasing_attacks_rejected(self):
        pt = _import_v2_helpers()
        P = 400
        cert, _ = pt.build_toy_v2_cert(P)
        # Each hook drastically reduces the true minimum below T_oracle(400) = 102.
        hooks = [
            ("zp_x_clobber_hi", bytes([0xA2, 0x01, 0xA9, 0xFF, 0x95, 0x00])),              # STA $00,X
            ("abs_x_clobber_hi", bytes([0xA2, 0x01, 0xA9, 0xFF, 0x9D, 0x00, 0x00])),       # STA $0000,X
            ("abs_y_wrap_clobber_hi", bytes([0xA0, 0x02, 0xA9, 0xFF, 0x99, 0xFF, 0xFF])),  # STA $FFFF,Y -> $0001
            ("izy_clobber_hi", bytes([0xA9, 0x01, 0x85, 0x10, 0xA9, 0x00, 0x85, 0x11,
                                      0xA0, 0x00, 0xA9, 0xFF, 0x91, 0x10])),               # STA ($10),Y -> $01
            ("rmw_asl_hi", bytes([0x06, 0x01])),                                           # ASL $01
            ("rmw_rol_hi", bytes([0x26, 0x01])),                                           # ROL $01
            ("mirror_sta_0801", bytes([0xA9, 0xFF, 0x8D, 0x01, 0x08])),                    # STA $0801 (mirror of $01)
            ("stx_hi", bytes([0xA2, 0xFF, 0x86, 0x01])),                                   # STX $01
            ("sty_hi", bytes([0xA0, 0xFF, 0x84, 0x01])),                                   # STY $01
            ("sta_1000_mirror_lo", bytes([0xA9, 0xFF, 0x8D, 0x00, 0x10])),                 # STA $1000 (mirror of $00)
        ]
        for label, hook in hooks:
            with self.subTest(hook=label):
                rom = _make_toy_rom_with_hook(P, hook=hook)
                self.assertRejected(run_liftcheck(rom, cert), label)

        # SEC injected right before BCC forces carry=1 so pos_hi increments every frame (true min = 2).
        rom_sec = _make_toy_rom_with_hook(P, inject_before_bcc=bytes([0x38]))
        self.assertRejected(run_liftcheck(rom_sec, cert), "SEC before BCC")

        # ADC #$01 on pos_hi instead of ADC #$00 adds 256 per frame (true min = 2).
        rom_adc1 = _make_toy_rom_with_hook(P, adc_hi_idiom=True, hi_adc_imm=0x01)
        self.assertRejected(run_liftcheck(rom_adc1, cert), "ADC #$01 on pos_hi")

        # Countdown ROM replacing DEC $00 with ASL $00 or immediate goal write.
        N = 200
        rom_cd = pt.make_countdown_rom(N)
        m_cd = [
            member_rec(
                h=N, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
                a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
                nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=0, ram=[(0, 0, 0xFF), (1, 0, 0xFF)], default_targets=[1],
            ),
            member_rec(
                h=0, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
                s=(0xFC, 0xFF), p=(0xA4, 0xFF),
                nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=20000,
                ram=[(1, 0, 0xFF), (0x01FD, 0xA4, 0xFF), (0x01FE, 0x0D, 0xFF), (0x01FF, 0x80, 0xFF)],
                default_targets=[1],
            ),
            all_states_member(),
        ]
        cd_cert = pt.pack_cert_v2(
            N, [(1, 1, 0xFF)], m_cd,
            [pt.pot_const(), pt.pot_down(0, pt.WORD_8BIT, 1, N, 1, 1), pt.pot_const()],
        )
        self.assertAccepted(run_liftcheck(rom_cd, cd_cert), N)
        self.assertRejected(run_liftcheck(_make_countdown_mut_rom(N, [0x06, 0x00]), cd_cert), "countdown ASL $00")
        self.assertRejected(run_liftcheck(_make_countdown_mut_rom(N, [0xE6, 0x00]), cd_cert), "countdown INC $00")

    def test_v2_kind_split_disagreements_rejected(self):
        pt = _import_v2_helpers()
        P = 400
        rom = pt.make_toy_rom(P, v=4)
        valid_split, t_true = _split_toy_v2_parts(P)
        self.assertAccepted(run_liftcheck(rom, valid_split), t_true)

        p1 = pt.pot_up(0, 1, 0, P - 4, P + 5, 4)
        bad_cases = [
            ("c0_diff_limit", dict(child0_pot=pt.pot_up(0, 1, 0, P - 4, P + 6, 4))),
            ("c1_diff_limit", dict(child1_pot=pt.pot_up(0, 1, 0, P - 4, P + 4, 4))),
            ("c0_diff_div", dict(child0_pot=pt.pot_up(0, 1, 0, P - 4, P + 5, 3))),
            ("c0_diff_wmax", dict(child0_pot=pt.pot_up(0, 1, 0, P - 5, P + 5, 4))),
            ("c0_const", dict(child0_pot=pt.pot_const())),
            ("c1_diff_word", dict(child1_pot=pt.pot_up(2, 1, 0, P - 4, P + 5, 4))),
            ("same_split_bit_value", dict(child1_bit=0)),
            ("split_bit_8", dict(split_bit=8)),
            ("c0_higher_h", dict(child0_h=1)),
        ]
        for label, kwargs in bad_cases:
            with self.subTest(case=label):
                cert, _ = _split_toy_v2_parts(P, **kwargs)
                self.assertRejected(run_liftcheck(rom, cert), label)

    def test_v2_missing_target_and_unlisted_edge_rejected(self):
        pt = _import_v2_helpers()
        P = 400
        rom = pt.make_toy_rom(P, v=4)
        good_cert, _ = pt.build_toy_v2_cert(P)
        # Target table for build_toy_v2_cert:
        #   m0: [1] (idx 0)
        #   m1: [1, 3] (idx 1, 2)  <-- drop target 3 (Right-held edge!)
        # Header: gc=1, mc=8, rc=34, ic=0, tc=14.
        gc, mc, rc, ic, tc = struct.unpack_from("<5I", good_cert, 24)
        t_off = 64 + 4 * gc + 56 * mc + 4 * rc + 16 * ic
        # Rewrite m1's default_targets len from 2 to 1 (drops the unlisted Right-held edge -> m3).
        m1_off = 64 + 4 * gc + 56 * 1
        bad_drop_edge = bytearray(good_cert)
        struct.pack_into("<H", bad_drop_edge, m1_off + 42, 1)
        self.assertRejected(run_liftcheck(rom, bytes(bad_drop_edge)), "m1 drops target m3")
        # Rewrite m4's default_targets to point away from m7 (AllStates).
        bad_tgt = bytearray(good_cert)
        # Verify m1 target [1, 3] -> [1, 1] leaves Right-held edge uncovered.
        struct.pack_into("<I", bad_tgt, t_off + 2 * 4, 1)
        self.assertRejected(run_liftcheck(rom, bytes(bad_tgt)), "m1 target 3 replaced with 1")

    def test_v2_dmc_and_nmi_timing_edges(self):
        pt = _import_v2_helpers()
        P = 400
        t_true = toy_min_steps_oracle(P, v=4)
        # DMC activated mid-NMI with require_dmc_silent=True must be rejected.
        rom_dmc = _make_toy_rom_with_hook(P, hook=bytes([0xA9, 0x10, 0x8D, 0x15, 0x40]))
        cert, _ = pt.build_toy_v2_cert(P)
        cert_dmc = bytearray(cert)
        struct.pack_into("<H", cert_dmc, 6, 2)  # FLAG_REQUIRE_DMC_SILENT
        self.assertRejected(run_liftcheck(rom_dmc, bytes(cert_dmc)), "DMC active with flag")

        # Stack-page watched word ($01FD) under NMI must lose tracking and reject.
        reset_s = bytes([
            0x78, 0xA2, 0xFF, 0x9A,
            0xA9, 0x10, 0x8D, 0xFD, 0x01,
            0xA9, 0x80, 0x8D, 0x00, 0x20,
            0x4C, 0x0E, 0x80,
        ])
        nmi_s = bytes([0xC6, 0xFD, 0x01, 0xD0, 0x04, 0xA9, 0x01, 0x85, 0x01, 0x40])
        rom_s = make_rom(reset_s, nmi_s)
        ms = [
            member_rec(
                h=16, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
                a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
                nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=0, ram=[(1, 0, 0xFF)], default_targets=[1],
            ),
            member_rec(
                h=0, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
                s=(0xFC, 0xFF), p=(0xA4, 0xFF),
                nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=20000, ram=[(1, 0, 0xFF)], default_targets=[1],
            ),
            all_states_member(),
        ]
        self.assertRejected(
            run_liftcheck(rom_s, pt.pack_cert_v2(
                16, [(1, 1, 0xFF)], ms,
                [pt.pot_const(), pt.pot_down(0x01FD, pt.WORD_8BIT, 1, 16, 1, 1), pt.pot_const()],
            )),
            "stack-page watched word $01FD",
        )

    def test_v2_sbc16_countdown_oracle_and_forgery(self):
        pt = _import_v2_helpers()
        N = 300
        rom_ok = _make_sbc16_countdown_rom(N, step=1)
        rom_fast = _make_sbc16_countdown_rom(N, step=2)  # true min = 150, not 300!
        members = [
            member_rec(
                h=N, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
                a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
                nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=0, ram=[(0, 0, 0xFF), (1, 0, 0xFF), (2, 0, 0xFF)],
                default_targets=[1],
            ),
            member_rec(
                h=0, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
                s=(0xFC, 0xFF), p=(0xA4, 0xFF),
                nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=20000,
                ram=[(2, 0, 0xFF), (0x01FD, 0xA4, 0xFF), (0x01FE, 0x15, 0xFF), (0x01FF, 0x80, 0xFF)],
                default_targets=[1],
            ),
            all_states_member(),
        ]
        pots = [pt.pot_const(), pt.pot_down(0, 1, 1, N, 1, 1), pt.pot_const()]
        cert_ok = pt.pack_cert_v2(N, [(2, 1, 0xFF)], members, pots)
        self.assertAccepted(run_liftcheck(rom_ok, cert_ok), N)
        # Claiming N + 1 must be rejected.
        bad_h = [dict(members[0], h=N + 1), members[1], members[2]]
        self.assertRejected(run_liftcheck(rom_ok, pt.pack_cert_v2(N + 1, [(2, 1, 0xFF)], bad_h, pots)), "sbc16 N+1")
        # Claiming N on step=2 ROM (true min 150) must be rejected.
        self.assertRejected(run_liftcheck(rom_fast, cert_ok), "sbc16 step=2 claiming N=300")

    def test_v2_header_body_confusion_truncation_overlength_and_dups(self):
        pt = _import_v2_helpers()
        P = 400
        rom = pt.make_toy_rom(P, v=4)
        good_v2, t_true = pt.build_toy_v2_cert(P)
        gc, mc, rc, ic, tc = struct.unpack_from("<5I", good_v2, 24)
        v1_body_len = len(good_v2) - mc * 16

        # v2 header + v1 body (missing pot table).
        self.assertRejected(run_liftcheck(rom, good_v2[:v1_body_len]), "v2 header + v1 body")
        # v1 header + v2 body (extra pot bytes forwarded to v1 checker).
        v1_hdr_v2_body = bytearray(good_v2)
        struct.pack_into("<H", v1_hdr_v2_body, 4, 1)
        self.assertRejected(run_liftcheck(rom, bytes(v1_hdr_v2_body)), "v1 header + v2 body")
        # Truncations and trailing bytes.
        for label, blob in (
            ("trunc_1", good_v2[:-1]),
            ("trunc_16", good_v2[:-16]),
            ("trunc_hdr", good_v2[:32]),
            ("over_1", good_v2 + b"\x00"),
            ("over_16", good_v2 + b"\x00" * 16),
            ("ver_0", good_v2[:4] + b"\x00\x00" + good_v2[6:]),
            ("ver_3", good_v2[:4] + b"\x03\x00" + good_v2[6:]),
            ("bad_flags", good_v2[:6] + b"\x04\x00" + good_v2[8:]),
            ("bad_reserved", good_v2[:48] + b"\x01" + good_v2[49:]),
            ("bad_prg_len", good_v2[:44] + struct.pack("<I", 32768) + good_v2[48:]),
            ("zero_goals", good_v2[:24] + struct.pack("<I", 0) + good_v2[28:]),
            ("zero_members", good_v2[:28] + struct.pack("<I", 0) + good_v2[32:]),
            ("zero_max_nodes", good_v2[:20] + struct.pack("<I", 0) + good_v2[24:]),
        ):
            with self.subTest(case=label):
                self.assertRejected(run_liftcheck(rom, blob), label)

        # Duplicate identical member (valid at t_true, still rejects t_true + 1).
        dup_ok, _ = _split_toy_v2_parts(P)  # exercises extra valid members
        self.assertAccepted(run_liftcheck(rom, dup_ok), t_true)
        dup_bad, _ = _split_toy_v2_parts(P, bound_override=t_true + 1)
        self.assertRejected(run_liftcheck(rom, dup_bad), "split T+1")

    def test_v2_sbc_clear_carry_u32_limit_and_oob_indices(self):
        pt = _import_v2_helpers()
        N = 300
        # Replacing SEC with CLC before SBC #$01 subtracts 2 per frame (true min = 150, not 300).
        rom_clc = bytearray(_make_sbc16_countdown_rom(N, step=1))
        # iNES header (16) + NMI at offset 0x40: first byte is SEC (0x38) -> CLC (0x18).
        self.assertEqual(rom_clc[16 + 0x40], 0x38)
        rom_clc[16 + 0x40] = 0x18
        members = [
            member_rec(
                h=N, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
                a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
                nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=0, ram=[(0, 0, 0xFF), (1, 0, 0xFF), (2, 0, 0xFF)],
                default_targets=[1],
            ),
            member_rec(
                h=0, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
                s=(0xFC, 0xFF), p=(0xA4, 0xFF),
                nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=20000,
                ram=[(2, 0, 0xFF), (0x01FD, 0xA4, 0xFF), (0x01FE, 0x15, 0xFF), (0x01FF, 0x80, 0xFF)],
                default_targets=[1],
            ),
            all_states_member(),
        ]
        pots = [pt.pot_const(), pt.pot_down(0, 1, 1, N, 1, 1), pt.pot_const()]
        cert_cd = pt.pack_cert_v2(N, [(2, 1, 0xFF)], members, pots)
        self.assertRejected(run_liftcheck(bytes(rom_clc), cert_cd), "SBC with CLC instead of SEC")

        # Huge pot_limit = 0xFFFFFFFF, pot_div = 65535 on toy ROM must be rejected.
        P = 400
        rom = pt.make_toy_rom(P, v=4)
        good_v2, _ = pt.build_toy_v2_cert(P)
        huge = bytearray(good_v2)
        p1_off = len(huge) - 7 * 16
        struct.pack_into("<BBHHHHHI", huge, p1_off, pt.POT_UP, 0, 65535, 0, 1, 0, P - 4, 0xFFFFFFFF)
        struct.pack_into("<I", huge, 8, 65536)
        self.assertRejected(run_liftcheck(rom, bytes(huge)), "u32::MAX pot_limit")

        # Out-of-bounds init_member and all_states_member rejected.
        bad_init = bytearray(good_v2)
        struct.pack_into("<I", bad_init, 12, 8)
        self.assertRejected(run_liftcheck(rom, bytes(bad_init)), "oob init_member")
        bad_as = bytearray(good_v2)
        struct.pack_into("<I", bad_as, 16, 8)
        self.assertRejected(run_liftcheck(rom, bytes(bad_as)), "oob all_states_member")


if __name__ == "__main__":
    unittest.main()
