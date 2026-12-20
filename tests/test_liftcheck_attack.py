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
"""
import hashlib
import os
import re
import struct
import subprocess
import tempfile
import unittest

from tests import harness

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

        # NES 2.0 reserved PRG-RAM shift count 15 (0x0F).
        nes2_badram = bytearray(rom16)
        nes2_badram[7] = 0x08
        nes2_badram[10] = 0x0F
        self.assertRejected(run_liftcheck(bytes(nes2_badram), cert16), "NES 2.0 RAM shift=15")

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


if __name__ == "__main__":
    unittest.main()
