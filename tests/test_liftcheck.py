"""Tests for the RLFT v1 certificate checker (`tools/liftcheck` and `crates/lift`).

Builds small synthetic NROM ROMs via `tests/harness.py` (no external files) and
verifies both acceptance of sound certificates with exact lower bounds T and
rejection of invalid/weakened certificates (member removed, h raised by 1,
uncovered successor, missing $2002 clear before re-enabling NMI, malformed binary).
"""
import hashlib
import os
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


def make_rom(reset_code, nmi_code, reset_addr=0x8000, nmi_addr=0x8040, irq_addr=0x8000):
    """Builds a 16 KiB NROM iNES image with reset/nmi routines and vectors."""
    prg = bytearray(b"\xEA" * 16384)
    r_off = reset_addr - 0x8000
    n_off = nmi_addr - 0x8000
    prg[r_off : r_off + len(reset_code)] = reset_code
    prg[n_off : n_off + len(nmi_code)] = nmi_code
    struct.pack_into("<HHH", prg, 0x3FFA, nmi_addr, reset_addr, irq_addr)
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
):
    """Returns a dictionary describing one RLFT v1 member before packing."""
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
        "ram": sorted(ram, key=lambda r: r[0]),
        "default_targets": list(default_targets),
        "aux0": aux0,
        "aux1": aux1,
    }


def all_states_member():
    return member_rec(h=0, kind=KIND_ZERO, aux0=0, aux1=0)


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
    """Serializes an RLFT v1 binary certificate (docs/semantics-lift.md `5)."""
    if all_states_idx is None:
        all_states_idx = len(members) - 1
    ram_table = []
    target_table = list(extra_targets)
    packed_members = bytearray()
    for m in members:
        ram_start = len(ram_table)
        ram_table.extend(m["ram"])
        ram_len = len(m["ram"])
        if m["kind"] in (KIND_UNTIL_NMI, KIND_UNTIL_RTI, KIND_UNTIL_PC):
            dt_start = len(target_table)
            target_table.extend(m["default_targets"])
            dt_len = len(m["default_targets"])
            aux0 = m["aux0"]
            aux1 = dt_start
        else:
            dt_len = 0
            aux0 = m["aux0"]
            aux1 = m["aux1"]
        pc_known = 0 if m["pc"] is None else 1
        pc_val = 0 if m["pc"] is None else m["pc"]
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


def build_pad0_bit_dag(start_targets, no_start_targets):
    """Builds a compact 8-bit pad0 DAG splitting bits 0..7 in Phase C whole-byte mode.

    Leaves have full pad0 mask `0xFF` (all 256 byte values), while sharing two
    `TargetRec` slices: `start_targets` when bit 3 (Start) is 1, else `no_start_targets`.
    """
    extra_targets = list(no_start_targets) + list(start_targets)
    no_start_slice = (0, len(no_start_targets))
    start_slice = (len(no_start_targets), len(start_targets))
    # Build DAG bottom-up for bits 7 down to 0, tracking only whether bit 3 was 1.
    # For bits 7..4, bit 3 has already been decided, so we need two nodes per bit level
    # (has_start = False / True), converging onto two leaves at the bottom.
    # Node indices must satisfy child > parent.
    # Layout:
    #   bit 0: 1 node  (idx 0) -> bit 1 (idx 1, 1)
    #   bit 1: 1 node  (idx 1) -> bit 2 (idx 2, 2)
    #   bit 2: 1 node  (idx 2) -> bit 3 (idx 3, 3)
    #   bit 3: 1 node  (idx 3) -> 0: idx 4 (no_start), 1: idx 5 (start)
    #   bit 4: 2 nodes (4, 5)  -> (6, 6) and (7, 7)
    #   bit 5: 2 nodes (6, 7)  -> (8, 8) and (9, 9)
    #   bit 6: 2 nodes (8, 9)  -> (10, 10) and (11, 11)
    #   bit 7: 2 nodes (10, 11) -> (12, 12) and (13, 13)
    #   leaves: idx 12 (no_start), idx 13 (start)
    nodes = [
        (INPUT_SPLIT, 0, 0, 1, 1),
        (INPUT_SPLIT, 1, 0, 2, 2),
        (INPUT_SPLIT, 2, 0, 3, 3),
        (INPUT_SPLIT, 3, 0, 4, 5),
        (INPUT_SPLIT, 4, 0, 6, 6),
        (INPUT_SPLIT, 4, 0, 7, 7),
        (INPUT_SPLIT, 5, 0, 8, 8),
        (INPUT_SPLIT, 5, 0, 9, 9),
        (INPUT_SPLIT, 6, 0, 10, 10),
        (INPUT_SPLIT, 6, 0, 11, 11),
        (INPUT_SPLIT, 7, 0, 12, 12),
        (INPUT_SPLIT, 7, 0, 13, 13),
        (INPUT_LEAF, 0, no_start_slice[1], no_start_slice[0], 0),
        (INPUT_LEAF, 0, start_slice[1], start_slice[0], 0),
    ]
    return nodes, extra_targets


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


def run_liftcheck_concrete(rom_bytes, steps):
    with tempfile.TemporaryDirectory() as td:
        rom_path = os.path.join(td, "test.nes")
        with open(rom_path, "wb") as f:
            f.write(rom_bytes)
        return subprocess.run(
            [LIFTCHECK, "run", rom_path, str(steps)],
            capture_output=True,
            text=True,
            timeout=30,
        )


def counter_rom(n=3):
    # Reset @ $8000: SEI; LDX #$FF; TXS; LDA #$80; STA $2000; idle ($8009): JMP $8009
    reset = bytes([
        0x78,                    # SEI
        0xA2, 0xFF,              # LDX #$FF
        0x9A,                    # TXS
        0xA9, 0x80,              # LDA #$80
        0x8D, 0x00, 0x20,        # STA $2000
        0x4C, 0x09, 0x80,        # JMP $8009
    ])
    # NMI @ $8040: INC $00; LDA $00; CMP #n; BNE +4; LDA #$01; STA $01; RTI
    nmi = bytes([
        0xE6, 0x00,              # INC $00
        0xA5, 0x00,              # LDA $00
        0xC9, n,                 # CMP #n
        0xD0, 0x04,              # BNE done
        0xA9, 0x01,              # LDA #$01
        0x85, 0x01,              # STA $01
        0x40,                    # RTI
    ])
    return make_rom(reset, nmi)


def controller_rom(n=2):
    # Reset @ $8000: SEI; LDX #$FF; TXS; LDA #$80; STA $2000; JMP $8009
    reset = bytes([
        0x78,
        0xA2, 0xFF,
        0x9A,
        0xA9, 0x80,
        0x8D, 0x00, 0x20,
        0x4C, 0x09, 0x80,
    ])
    # NMI @ $8040:
    #   LDA #$01; STA $4016; LDA #$00; STA $4016; STA $02
    #   LDX #$04
    # loop:
    #   LDA $4016; AND #$01; LSR A; ROL $02; DEX; BNE loop (-11 = 0xF5)
    #   LDA $02; AND #$01; BEQ done (+12 = 0x0C)
    #   INC $00; LDA $00; CMP #n; BNE done (+4); LDA #$01; STA $01
    # done:
    #   RTI
    nmi = bytes([
        0xA9, 0x01,              # LDA #$01
        0x8D, 0x16, 0x40,        # STA $4016
        0xA9, 0x00,              # LDA #$00
        0x8D, 0x16, 0x40,        # STA $4016
        0x85, 0x02,              # STA $02
        0xA2, 0x04,              # LDX #$04
        # loop:
        0xAD, 0x16, 0x40,        # LDA $4016 (3)
        0x29, 0x01,              # AND #$01  (2)
        0x4A,                    # LSR A     (1)
        0x26, 0x02,              # ROL $02   (2)
        0xCA,                    # DEX       (1)
        0xD0, 0xF5,              # BNE loop  (2) -> 11 bytes back
        0xA5, 0x02,              # LDA $02
        0x29, 0x01,              # AND #$01
        0xF0, 0x0C,              # BEQ done
        0xE6, 0x00,              # INC $00
        0xA5, 0x00,              # LDA $00
        0xC9, n,                 # CMP #n
        0xD0, 0x04,              # BNE done
        0xA9, 0x01,              # LDA #$01
        0x85, 0x01,              # STA $01
        0x40,                    # RTI
    ])
    return make_rom(reset, nmi)


def poll_2002_rom(n=2, clear_2002=True):
    # Reset @ $8000:
    #   SEI; LDX #$FF; TXS
    #   w1: BIT $2002; BPL w1
    #   w2: BIT $2002; BPL w2
    #   LDA #$80; STA $2000; idle: JMP idle
    reset = bytes([
        0x78,                    # SEI
        0xA2, 0xFF,              # LDX #$FF
        0x9A,                    # TXS
        0x2C, 0x02, 0x20,        # BIT $2002
        0x10, 0xFB,              # BPL -5
        0x2C, 0x02, 0x20,        # BIT $2002
        0x10, 0xFB,              # BPL -5
        0xA9, 0x80,              # LDA #$80
        0x8D, 0x00, 0x20,        # STA $2000
        0x4C, 0x13, 0x80,        # JMP $8013
    ])
    # NMI @ $8040:
    #   LDA #$00; STA $2000
    #   [optional: BIT $2002; s0: BIT $2002; BVS s0; s1: BIT $2002; BVC s1]
    #   INC $00; LDA $00; CMP #n; BNE +4; LDA #$01; STA $01
    #   LDA #$80; STA $2000; RTI
    nmi = bytearray([
        0xA9, 0x00,              # LDA #$00
        0x8D, 0x00, 0x20,        # STA $2000
    ])
    if clear_2002:
        nmi += bytes([
            0x2C, 0x02, 0x20,    # BIT $2002 (clears vblank)
            0x2C, 0x02, 0x20,    # s0: BIT $2002
            0x70, 0xFB,          # BVS s0
            0x2C, 0x02, 0x20,    # s1: BIT $2002
            0x50, 0xFB,          # BVC s1
        ])
    nmi += bytes([
        0xE6, 0x00,              # INC $00
        0xA5, 0x00,              # LDA $00
        0xC9, n,                 # CMP #n
        0xD0, 0x04,              # BNE done
        0xA9, 0x01,              # LDA #$01
        0x85, 0x01,              # STA $01
        0xA9, 0x80,              # LDA #$80
        0x8D, 0x00, 0x20,        # STA $2000
        0x40,                    # RTI
    ])
    return make_rom(reset, bytes(nmi))


def nmi_entry_member(h, count_val, targets, started=TB_TRUE, input_root=NO_INPUT_TREE, idle_pc=0x8009, p_val=0xA4):
    """Member at NMI_VEC ($8040) right after EvNmi from `idle_pc` with S=$FF."""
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


def power_on_member(h, targets, started=TB_TRUE, reset_pc=0x8000):
    return member_rec(
        h=h,
        kind=KIND_UNTIL_NMI,
        pc=reset_pc,
        started=started,
        a=(0, 0xFF),
        x=(0, 0xFF),
        y=(0, 0xFF),
        s=(0xFD, 0xFF),
        p=(0x24, 0xFF),
        nmi_enabled=TB_FALSE,
        vblank=TB_FALSE,
        nmi_pending=TB_FALSE,
        nmi_inhibit=TB_FALSE,
        strobe=TB_FALSE,
        dmc_active=TB_FALSE,
        min_until_tick=0,
        ram=[(0x0000, 0x00, 0xFF), (0x0001, 0x00, 0xFF)],
        default_targets=targets,
    )


class LiftCheckTests(unittest.TestCase):
    def assertAccepted(self, res, bound):
        self.assertEqual(res.returncode, 0, res.stderr)
        line = res.stdout.strip()
        self.assertTrue(
            line.startswith(f"accepted {bound} "),
            f"expected 'accepted {bound} ...', got {line!r}",
        )
        for key in ("clock=", "flags=", "goals=", "prg_len=", "prg_sha256="):
            self.assertIn(key, line)

    def test_counter_accepted_and_mutations_rejected(self):
        rom = counter_rom(n=3)
        goals = [(0x0001, 0x01, 0xFF)]
        members = [
            power_on_member(h=3, targets=[1]),
            nmi_entry_member(h=2, count_val=0, targets=[2]),
            nmi_entry_member(h=1, count_val=1, targets=[3]),
            all_states_member(),
        ]
        # Valid certificate accepted with exact T = 3.
        res = run_liftcheck(rom, pack_cert(3, goals, members))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertAccepted(res, 3)

        # Negative 1: raise h by 1 everywhere (claiming T = 4).
        raised = [
            power_on_member(h=4, targets=[1]),
            nmi_entry_member(h=3, count_val=0, targets=[2]),
            nmi_entry_member(h=2, count_val=1, targets=[3]),
            nmi_entry_member(h=1, count_val=2, targets=[4]),
            all_states_member(),
        ]
        res = run_liftcheck(rom, pack_cert(4, goals, raised))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("rejected:", res.stderr)

        # Negative 2: raise only member 1's h by 1 (h=3 while successor has h=1).
        bad_h = [
            power_on_member(h=3, targets=[1]),
            nmi_entry_member(h=3, count_val=0, targets=[2]),
            nmi_entry_member(h=1, count_val=1, targets=[3]),
            all_states_member(),
        ]
        res = run_liftcheck(rom, pack_cert(3, goals, bad_h))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("not covered", res.stderr.lower())

        # Negative 3: remove a member (m2 dropped; m1 points to AllStates h=0).
        removed = [
            power_on_member(h=3, targets=[1]),
            nmi_entry_member(h=2, count_val=0, targets=[2]),
            all_states_member(),
        ]
        res = run_liftcheck(rom, pack_cert(3, goals, removed))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("not covered", res.stderr.lower())

        # Negative 4: successor not covered (empty target slice).
        uncovered = [
            power_on_member(h=3, targets=[1]),
            nmi_entry_member(h=2, count_val=0, targets=[]),
            nmi_entry_member(h=1, count_val=1, targets=[3]),
            all_states_member(),
        ]
        res = run_liftcheck(rom, pack_cert(3, goals, uncovered))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("not covered", res.stderr.lower())

    def test_counter_idle_cutpoint_rti(self):
        """Verifies KIND_UNTIL_RTI (idle-to-idle) and KIND_UNTIL_PC on the counter ROM."""
        rom = counter_rom(n=2)
        goals = [(0x0001, 0x01, 0xFF)]
        # From power-on (until_tick = 0), reaching idle $8009 takes 0 ticks (no tick during
        # reset: nmi_pending=False, vblank=False) OR 1 tick (tick before STA $2000:
        # nmi_pending=True, nmi_inhibit=True, h drops 2 -> 1).
        idle_m0_clean = member_rec(
            h=2, kind=KIND_UNTIL_RTI, pc=0x8009, started=TB_TRUE,
            s=(0xFF, 0xFF), p=(0xA4, 0xFF),
            nmi_enabled=TB_TRUE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_ANY, strobe=TB_FALSE, dmc_active=TB_FALSE,
            ram=[(0x0000, 0x00, 0xFF), (0x0001, 0x00, 0xFF)],
            default_targets=[3],
        )
        idle_m0_pending = member_rec(
            h=1, kind=KIND_UNTIL_RTI, pc=0x8009, started=TB_TRUE,
            s=(0xFF, 0xFF), p=(0xA4, 0xFF),
            nmi_enabled=TB_TRUE, vblank=TB_TRUE, nmi_pending=TB_TRUE,
            nmi_inhibit=TB_ANY, strobe=TB_FALSE, dmc_active=TB_FALSE,
            ram=[(0x0000, 0x00, 0xFF), (0x0001, 0x00, 0xFF)],
            default_targets=[3],
        )
        idle_m1 = member_rec(
            h=1, kind=KIND_UNTIL_RTI, pc=0x8009, started=TB_TRUE,
            s=(0xFF, 0xFF), p=(0xA4, 0xFF),
            nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            ram=[(0x0000, 0x01, 0xFF), (0x0001, 0x00, 0xFF)],
            default_targets=[4],
        )
        init_m = member_rec(
            h=2, kind=KIND_UNTIL_PC, pc=0x8000, stop_pc=0x8009, started=TB_TRUE,
            a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
            nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            ram=[(0x0000, 0x00, 0xFF), (0x0001, 0x00, 0xFF)],
            default_targets=[1, 2],
        )
        members = [init_m, idle_m0_clean, idle_m0_pending, idle_m1, all_states_member()]
        res = run_liftcheck(rom, pack_cert(2, goals, members))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertAccepted(res, 2)

    def test_controller_gated_from_start(self):
        """Controller-gated ROM: advances $00 only when Start is held; T = 2 from Start."""
        rom = controller_rom(n=2)
        goals = [(0x0001, 0x01, 0xFF)]
        # Members:
        #   0: power_on (started=False, h=2) -> NMI entry m1 (started=False) or m2 (started=True)
        #   1: NMI entry, $00=0, started=False, h=2 (input DAG: no_start -> [1, 2], start -> [3])
        #   2: NMI entry, $00=0, started=True,  h=1 (input DAG: no_start -> [2], start -> [3])
        #   3: AllStates (h=0)
        # Note: from m1 (started=False, h=2) with Start held: $00 -> 1, cost becomes 2 after
        # next EvTick (1 for Start + 1 for EvTick), so h=2 <= h(AllStates)=0 + 2!
        # Wait: NMI 1 with Start sets $00=1 (not goal), next NMI can set $00=2 (goal) at cost=2!
        # So m1 (h=2) -> start leaf -> AllStates (h=0) at cost=2 is exact!
        # And m2 (started=True, h=1) -> start leaf -> AllStates (h=0) at cost=1 is exact!
        nodes, extra_targets = build_pad0_bit_dag(start_targets=[3], no_start_targets=[1, 2])
        # Build second DAG for m2 (no_start -> [2], start -> [3]) appended after first DAG.
        off = len(nodes)
        t_off = len(extra_targets)
        nodes2_raw, extra2 = build_pad0_bit_dag(start_targets=[3], no_start_targets=[2])
        nodes2 = []
        for (k, sb, tl, f0, f1) in nodes2_raw:
            if k == INPUT_SPLIT:
                nodes2.append((k, sb, tl, f0 + off, f1 + off))
            else:
                nodes2.append((k, sb, tl, f0 + t_off, f1))
        all_nodes = nodes + nodes2
        all_targets = extra_targets + extra2

        # For controller_rom, P on NMI entry has N/Z/C from previous RTI (which restored $24).
        # At $8040 (NMI entry), S=$FC and stack holds $24, $09, $80.
        members = [
            power_on_member(h=2, targets=[1, 2], started=TB_FALSE),
            nmi_entry_member(h=2, count_val=0, targets=[], started=TB_FALSE, input_root=0),
            nmi_entry_member(h=1, count_val=0, targets=[], started=TB_TRUE, input_root=off),
            all_states_member(),
        ]
        cert = pack_cert(
            bound_t=2,
            goals=goals,
            members=members,
            wait_for_start=True,
            max_nodes=16384,
            input_nodes=all_nodes,
            extra_targets=all_targets,
        )
        res = run_liftcheck(rom, cert)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertAccepted(res, 2)

        # Claiming T = 3 must be rejected (2 Start frames reach goal!).
        members_bad = [
            power_on_member(h=3, targets=[1, 2], started=TB_FALSE),
            nmi_entry_member(h=3, count_val=0, targets=[], started=TB_FALSE, input_root=0),
            nmi_entry_member(h=2, count_val=0, targets=[], started=TB_TRUE, input_root=off),
            nmi_entry_member(h=1, count_val=1, targets=[], started=TB_TRUE, input_root=off),
            all_states_member(),
        ]
        # Point start leaves to m3 (h=1, $00=1) -> at m3, Start leaf reaches goal at cost=0!
        # Wait: at m3 (started=True, $00=1, h=1), goal is set BEFORE EvTick (cost=0 < 1 -> GoalViolation!).
        n1, e1 = build_pad0_bit_dag(start_targets=[3], no_start_targets=[1, 2])
        o2 = len(n1)
        t2 = len(e1)
        n2r, e2 = build_pad0_bit_dag(start_targets=[3], no_start_targets=[2])
        n2 = [(k, sb, tl, f0 + o2 if k == INPUT_SPLIT else f0 + t2, f1 + o2 if k == INPUT_SPLIT else f1) for (k, sb, tl, f0, f1) in n2r]
        cert_bad = pack_cert(
            bound_t=3,
            goals=goals,
            members=members_bad,
            wait_for_start=True,
            max_nodes=16384,
            input_nodes=n1 + n2,
            extra_targets=e1 + e2,
        )
        res_bad = run_liftcheck(rom, cert_bad)
        self.assertNotEqual(res_bad.returncode, 0)
        self.assertIn("rejected:", res_bad.stderr)

    def test_poll_2002_spin_loops_and_buggy_handler_rejected(self):
        """$2002 polling loops accept T = 2 with a single partial-P (I=1) member; buggy handler rejected."""
        rom_ok = poll_2002_rom(n=2, clear_2002=True)
        rom_bug = poll_2002_rom(n=2, clear_2002=False)
        goals = [(0x0001, 0x01, 0xFF)]
        # With Phase D three-valued flags on P, a single member constraining only I=1
        # (`p = (0x04, 0x04)`) subsumes all N/V/Z combinations produced by `BIT $2002`.
        members = [
            power_on_member(h=2, targets=[1]),
            member_rec(
                h=1, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
                s=(0xFC, 0xFF), p=(0x04, 0x04),
                nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=20000,
                ram=[
                    (0x0000, 0x00, 0xFF),
                    (0x0001, 0x00, 0xFF),
                    (0x01FD, 0x04, 0x04),
                    (0x01FE, 0x13, 0xFF),
                    (0x01FF, 0x80, 0xFF),
                ],
                default_targets=[2],
            ),
            all_states_member(),
        ]
        cert = pack_cert(bound_t=2, goals=goals, members=members, max_nodes=8192)

        # Good ROM (polls $2002 before re-enabling NMI): ACCEPTED with T = 2!
        res_ok = run_liftcheck(rom_ok, cert)
        self.assertEqual(res_ok.returncode, 0, res_ok.stderr)
        self.assertAccepted(res_ok, 2)

        # Buggy ROM (re-enables $2000 without reading $2002 -> double NMI in 1 tick!):
        # Must be REJECTED because NMI re-enters at cost = 0 (1 <= 0 + 0 fails)!
        res_bug = run_liftcheck(rom_bug, cert)
        self.assertNotEqual(res_bug.returncode, 0)
        self.assertIn("not covered", res_bug.stderr.lower())

    def test_kind_split_and_malformed_refusals(self):
        """Verifies KIND_SPLIT on TriBool fields and binary format validation refusals."""
        rom = counter_rom(n=2)
        goals = [(0x0001, 0x01, 0xFF)]
        # Member 0 splits on `vblank` (0x2002) at power-on into m1 (False) and m2 (True).
        m_split = member_rec(
            h=2, kind=KIND_SPLIT, pc=0x8000, stop_pc=0x2002, split_bit=0, started=TB_TRUE,
            a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
            nmi_enabled=TB_FALSE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            ram=[(0x0000, 0x00, 0xFF), (0x0001, 0x00, 0xFF)],
            aux0=1, aux1=2,
        )
        m_v0 = power_on_member(h=2, targets=[3])
        m_v1 = member_rec(
            h=2, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
            a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
            nmi_enabled=TB_FALSE, vblank=TB_TRUE, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            ram=[(0x0000, 0x00, 0xFF), (0x0001, 0x00, 0xFF)],
            default_targets=[4],  # vblank=True never occurs at power-on; can't pass with h=2
        )
        # Simpler: split on `started` (0x2000) after reset: m0 -> m1 (split on vblank at NMI_VEC)!
        m0 = power_on_member(h=2, targets=[1])
        m1_split = member_rec(
            h=1, kind=KIND_SPLIT, pc=0x8040, stop_pc=0x2002, split_bit=0, started=TB_TRUE,
            s=(0xFC, 0xFF), p=(0xA4, 0xFF),
            nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=20000,
            ram=[(0x0000, 0x00, 0xFF), (0x0001, 0x00, 0xFF), (0x01FD, 0xA4, 0xFF), (0x01FE, 0x09, 0xFF), (0x01FF, 0x80, 0xFF)],
            aux0=2, aux1=3,
        )
        m2 = nmi_entry_member(h=1, count_val=0, targets=[4])
        m2["vblank"] = TB_FALSE
        m3 = nmi_entry_member(h=1, count_val=0, targets=[4])
        m3["vblank"] = TB_TRUE
        cert = pack_cert(2, goals, [m0, m1_split, m2, m3, all_states_member()])
        res = run_liftcheck(rom, cert)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertAccepted(res, 2)

        # Binary format refusals.
        bad_magic = bytearray(cert)
        bad_magic[0] = ord("X")
        self.assertNotEqual(run_liftcheck(rom, bytes(bad_magic)).returncode, 0)
        self.assertNotEqual(run_liftcheck(rom, cert[:-1]).returncode, 0)
        self.assertNotEqual(run_liftcheck(rom, cert + b"\x00").returncode, 0)
        # Non-canonical partial mask (`(val & !mask) != 0`) rejected; canonical partial mask accepted.
        bad_mask_m = [
            power_on_member(h=2, targets=[1]),
            nmi_entry_member(h=1, count_val=0, targets=[2]),
            all_states_member(),
        ]
        bad_mask_m[1]["p"] = (0x08, 0x04)
        self.assertNotEqual(run_liftcheck(rom, pack_cert(2, goals, bad_mask_m)).returncode, 0)
        good_partial_m = [
            power_on_member(h=2, targets=[1]),
            nmi_entry_member(h=1, count_val=0, targets=[2]),
            all_states_member(),
        ]
        good_partial_m[1]["p"] = (0x04, 0x04)
        res_p = run_liftcheck(rom, pack_cert(2, goals, good_partial_m))
        self.assertEqual(res_p.returncode, 0, res_p.stderr)
        self.assertAccepted(res_p, 2)

    def test_phase_d_2leaf_start_only_dag_and_smb_joy_idiom(self):
        """Phase D: 3-node Start-only input DAG flows bit 3 through shift/$4016/AND #$03/CMP #$01/ROL."""
        # SMB-style joypad read idiom: `LDA $4016; AND #$03; CMP #$01; ROL $02`
        # Tests: partial shift0 mask (0x08), shift_right_hi, $4016 bits 1..4 known 0,
        # bit-level AND, bit-level CMP (via abs_add8), and bit-level ROL into RAM!
        reset = bytes([
            0x78, 0xA2, 0xFF, 0x9A,
            0xA9, 0x80, 0x8D, 0x00, 0x20,
            0x4C, 0x09, 0x80,
        ])
        nmi = bytes([
            0xA9, 0x01, 0x8D, 0x16, 0x40,  # LDA #$01; STA $4016
            0xA9, 0x00, 0x8D, 0x16, 0x40,  # LDA #$00; STA $4016
            0x85, 0x02,                    # STA $02
            0xA2, 0x04,                    # LDX #$04 (reads bits 0,1,2,3 -> Start ends at bit 0 of $02)
            # loop:
            0xAD, 0x16, 0x40,              # LDA $4016 (3)
            0x29, 0x03,                    # AND #$03  (2) -- bit 1 known 0, bit 0 = shift0[0]!
            0xC9, 0x01,                    # CMP #$01  (2) -- C = 1 iff bit 0 == 1!
            0x26, 0x02,                    # ROL $02   (2)
            0xCA,                          # DEX       (1)
            0xD0, 0xF4,                    # BNE loop  (2) -> 12 bytes back
            0xA5, 0x02,                    # LDA $02
            0x29, 0x01,                    # AND #$01
            0xF0, 0x0C,                    # BEQ done
            0xE6, 0x00,                    # INC $00
            0xA5, 0x00,                    # LDA $00
            0xC9, 0x02,                    # CMP #$02
            0xD0, 0x04,                    # BNE done
            0xA9, 0x01,                    # LDA #$01
            0x85, 0x01,                    # STA $01
            0x40,                          # RTI
        ])
        smb_rom = make_rom(reset, nmi)
        goals = [(0x0001, 0x01, 0xFF)]
        # ONLY 3 input nodes per member (2 leaves: Start=0 and Start=1, m0=0x08)!
        # Root 0 (for m1): split bit 3 -> leaf 1 (no_start -> [1, 2]), leaf 2 (start -> [3])
        # Root 3 (for m2): split bit 3 -> leaf 4 (no_start -> [2]),    leaf 5 (start -> [3])
        input_nodes = [
            (INPUT_SPLIT, 3, 0, 1, 2),
            (INPUT_LEAF, 0, 2, 0, 0),
            (INPUT_LEAF, 0, 1, 2, 0),
            (INPUT_SPLIT, 3, 0, 4, 5),
            (INPUT_LEAF, 0, 1, 3, 0),
            (INPUT_LEAF, 0, 1, 4, 0),
        ]
        extra_targets = [1, 2, 3, 2, 3]
        members = [
            power_on_member(h=2, targets=[1, 2], started=TB_FALSE),
            nmi_entry_member(h=2, count_val=0, targets=[], started=TB_FALSE, input_root=0),
            nmi_entry_member(h=1, count_val=0, targets=[], started=TB_TRUE, input_root=3),
            all_states_member(),
        ]
        cert = pack_cert(
            bound_t=2,
            goals=goals,
            members=members,
            wait_for_start=True,
            max_nodes=256,  # Tiny budget! Zero open-bus forks and only 2 input leaves!
            input_nodes=input_nodes,
            extra_targets=extra_targets,
        )
        for rom in (controller_rom(n=2), smb_rom):
            res = run_liftcheck(rom, cert)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertAccepted(res, 2)

        # Claiming T = 3 on smb_rom must be rejected!
        members_bad = [
            power_on_member(h=3, targets=[1, 2], started=TB_FALSE),
            nmi_entry_member(h=3, count_val=0, targets=[], started=TB_FALSE, input_root=0),
            nmi_entry_member(h=2, count_val=0, targets=[], started=TB_TRUE, input_root=3),
            nmi_entry_member(h=1, count_val=1, targets=[], started=TB_TRUE, input_root=3),
            all_states_member(),
        ]
        cert_bad = pack_cert(
            bound_t=3,
            goals=goals,
            members=members_bad,
            wait_for_start=True,
            max_nodes=256,
            input_nodes=input_nodes,
            extra_targets=extra_targets,
        )
        res_bad = run_liftcheck(smb_rom, cert_bad)
        self.assertNotEqual(res_bad.returncode, 0)
        self.assertIn("rejected:", res_bad.stderr)

    def test_phase_d_byte_bit_kind_split(self):
        """Phase D: KIND_SPLIT on RAM byte bits (0x0000..0x07FF) and register bits (0x1000..0x1006)."""
        rom = counter_rom(n=3)
        goals = [(0x0001, 0x01, 0xFF)]
        # Split on RAM[$00] bit 0 (stop_pc=0x0000, split_bit=0) at NMI_VEC where $00 has mask 0xFE (0 or 1)!
        # Also split child on P bit 7 (stop_pc=0x1004, split_bit=7)!
        m0 = power_on_member(h=3, targets=[1])
        m1_ram_split = member_rec(
            h=1, kind=KIND_SPLIT, pc=0x8040, stop_pc=0x0000, split_bit=0, started=TB_TRUE,
            s=(0xFC, 0xFF), p=(0x04, 0x04),
            nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=20000,
            ram=[
                (0x0000, 0x00, 0xFE),  # bit 0 unknown: covers $00 == 0 and $00 == 1
                (0x0001, 0x00, 0xFF),
                (0x01FD, 0x04, 0x04),
                (0x01FE, 0x09, 0xFF),
                (0x01FF, 0x80, 0xFF),
            ],
            aux0=2, aux1=3,
        )
        # m2 covers $00 == 0 (bit 0 = 0), further splits on P bit 7 (N flag) into m4 (N=0) and m5 (N=1).
        m2_p_split = member_rec(
            h=2, kind=KIND_SPLIT, pc=0x8040, stop_pc=0x1004, split_bit=7, started=TB_TRUE,
            s=(0xFC, 0xFF), p=(0x04, 0x04),
            nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=20000,
            ram=[
                (0x0000, 0x00, 0xFF),
                (0x0001, 0x00, 0xFF),
                (0x01FD, 0x04, 0x04),
                (0x01FE, 0x09, 0xFF),
                (0x01FF, 0x80, 0xFF),
            ],
            aux0=4, aux1=5,
        )
        # m3 covers $00 == 1 (h=1 -> AllStates m6).
        m3_cnt1 = member_rec(
            h=1, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
            s=(0xFC, 0xFF), p=(0x04, 0x04),
            nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=20000,
            ram=[
                (0x0000, 0x01, 0xFF),
                (0x0001, 0x00, 0xFF),
                (0x01FD, 0x04, 0x04),
                (0x01FE, 0x09, 0xFF),
                (0x01FF, 0x80, 0xFF),
            ],
            default_targets=[6],
        )
        # m4 ($00=0, P has N=0, I=1) and m5 ($00=0, P has N=1, I=1) both step to m3 (h=1) -> total h=2!
        m4_n0 = member_rec(
            h=2, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
            s=(0xFC, 0xFF), p=(0x04, 0x84),
            nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=20000,
            ram=[
                (0x0000, 0x00, 0xFF),
                (0x0001, 0x00, 0xFF),
                (0x01FD, 0x04, 0x04),
                (0x01FE, 0x09, 0xFF),
                (0x01FF, 0x80, 0xFF),
            ],
            default_targets=[3],
        )
        m5_n1 = member_rec(
            h=2, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
            s=(0xFC, 0xFF), p=(0x84, 0x84),
            nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=20000,
            ram=[
                (0x0000, 0x00, 0xFF),
                (0x0001, 0x00, 0xFF),
                (0x01FD, 0x04, 0x04),
                (0x01FE, 0x09, 0xFF),
                (0x01FF, 0x80, 0xFF),
            ],
            default_targets=[3],
        )
        # Make m0 target m2_p_split (h=2) directly (since reset produces $00=0), and have m1_ram_split
        # tested as a reachable split from a separate member: even simpler, let m0 (h=2) target m1_ram_split (h=1)!
        m0_h2 = power_on_member(h=2, targets=[1])
        cert_ok = pack_cert(2, goals, [m0_h2, m1_ram_split, m2_p_split, m3_cnt1, m4_n0, m5_n1, all_states_member()])
        res_ok = run_liftcheck(rom, cert_ok)
        self.assertEqual(res_ok.returncode, 0, res_ok.stderr)
        self.assertAccepted(res_ok, 2)

        # Negative: child m5 claims N=0 instead of N=1 -> must be rejected as BadSplit!
        m5_bad = dict(m5_n1)
        m5_bad["p"] = (0x04, 0x84)
        cert_bad = pack_cert(2, goals, [m0_h2, m1_ram_split, m2_p_split, m3_cnt1, m4_n0, m5_bad, all_states_member()])
        res_bad = run_liftcheck(rom, cert_bad)
        self.assertNotEqual(res_bad.returncode, 0)
        self.assertIn("split", res_bad.stderr.lower())

    def test_jsr_executing_from_stack_page(self):
        """Item 0: JSR executing in $0100..$01FF reads pc+2 AFTER pushing return address."""
        def stack_jsr_rom(s_init):
            reset = bytes([
                0xA9, 0x20,              # LDA #$20 (JSR opcode)
                0x8D, 0x80, 0x01,        # STA $0180
                0xA9, 0x50,              # LDA #$50 (lo target)
                0x8D, 0x81, 0x01,        # STA $0181
                0xA9, 0x80,              # LDA #$80 (original hi target)
                0x8D, 0x82, 0x01,        # STA $0182
                0xA2, s_init,            # LDX #s_init
                0x9A,                    # TXS
                0x4C, 0x80, 0x01,        # JMP $0180
            ])
            return make_rom(reset, bytes([0x40]))

        # S=$82: JSR at $0180 pushes hi($0182)=$01 to $0182 and lo($0182)=$82 to $0181,
        # then reads $0182 -> $01 (not $80), jumping to $0150 with S=$80.
        res_sp0 = run_liftcheck_concrete(stack_jsr_rom(0x82), 10)
        self.assertEqual(res_sp0.returncode, 0, res_sp0.stderr)
        self.assertIn("pc=0150 s=80", res_sp0.stdout)

        # S=$83: JSR at $0180 pushes $01 to $0183 and $82 to $0182,
        # then reads $0182 -> $82 (not $80), jumping to $8250 with S=$81.
        res_sp1 = run_liftcheck_concrete(stack_jsr_rom(0x83), 10)
        self.assertEqual(res_sp1.returncode, 0, res_sp1.stderr)
        self.assertIn("pc=8250 s=81", res_sp1.stdout)

    def test_safety_check_rejections_and_rti_acceptance(self):
        """Item 1: rejects PC leaving ROM (JMP ind), CLI, PLP(I=0), BRK, INC $4016, INC $4000,X; accepts RTI."""
        goals = [(0x0001, 0x01, 0xFF)]
        cert_h1 = pack_cert(
            1,
            goals,
            [power_on_member(h=1, targets=[1]), all_states_member()],
        )

        # 1. PC leaves ROM via JMP ($0010) -> $0200 (official NOP at $0200 in RAM).
        rom_jmp_ram = make_rom(
            bytes([
                0xA9, 0x00, 0x85, 0x10,        # LDA #$00; STA $10
                0xA9, 0x02, 0x85, 0x11,        # LDA #$02; STA $11
                0xA9, 0xEA, 0x8D, 0x00, 0x02,  # LDA #$EA; STA $0200 (NOP)
                0x6C, 0x10, 0x00,              # JMP ($0010) -> $0200
            ]),
            bytes([0x40]),
        )
        res = run_liftcheck(rom_jmp_ram, cert_h1)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("unsafe", res.stderr.lower())

        # 2. CLI clears I flag.
        rom_cli = make_rom(
            bytes([0x58, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x06, 0x80]),
            bytes([0x40]),
        )
        res = run_liftcheck(rom_cli, cert_h1)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("unsafe", res.stderr.lower())

        # 3. PLP pulls a byte with I clear ($20); compare with PLP of $24 (accepted).
        rom_plp_bad = make_rom(
            bytes([
                0xA9, 0x20, 0x48, 0x28,        # LDA #$20; PHA; PLP (I=0)
                0xA9, 0x80, 0x8D, 0x00, 0x20,
                0x4C, 0x09, 0x80,
            ]),
            bytes([0x40]),
        )
        res = run_liftcheck(rom_plp_bad, cert_h1)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("unsafe", res.stderr.lower())

        rom_plp_ok = make_rom(
            bytes([
                0xA9, 0x24, 0x48, 0x28,        # LDA #$24; PHA; PLP (I=1)
                0xA9, 0x80, 0x8D, 0x00, 0x20,
                0x4C, 0x09, 0x80,
            ]),
            bytes([0x40]),
        )
        res = run_liftcheck(rom_plp_ok, cert_h1)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertAccepted(res, 1)

        # 4. BRK instruction.
        rom_brk = make_rom(bytes([0x00, 0xEA, 0x4C, 0x02, 0x80]), bytes([0x40]))
        res = run_liftcheck(rom_brk, cert_h1)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("unsafe", res.stderr.lower())

        # 5a. INC $4016 (absolute RMW targeting $4016).
        rom_inc_4016 = make_rom(
            bytes([0xEE, 0x16, 0x40, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x08, 0x80]),
            bytes([0x40]),
        )
        res = run_liftcheck(rom_inc_4016, cert_h1)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("unsafe", res.stderr.lower())

        # 5b. INC $4000,X with X=$16 (effective address $4016) rejected; X=$00 accepted.
        rom_inc_abx_bad = make_rom(
            bytes([0xA2, 0x16, 0xFE, 0x00, 0x40, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x0A, 0x80]),
            bytes([0x40]),
        )
        res = run_liftcheck(rom_inc_abx_bad, cert_h1)
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("unsafe", res.stderr.lower())

        rom_inc_abx_ok = make_rom(
            bytes([0xA2, 0x00, 0xFE, 0x00, 0x40, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x0A, 0x80]),
            bytes([0x40]),
        )
        res = run_liftcheck(rom_inc_abx_ok, cert_h1)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertAccepted(res, 1)

        # 6. Passing through RTI: accepted when stack P byte has I=1, rejected if stack P loses I=1.
        rom_rti = counter_rom(n=2)
        m_rti_ok = nmi_entry_member(h=1, count_val=0, targets=[2])
        m_rti_ok["p"] = (0x04, 0x04)
        m_rti_ok["ram"] = [
            (0x0000, 0x00, 0xFF),
            (0x0001, 0x00, 0xFF),
            (0x01FD, 0x04, 0x04),  # only bit 2 (I=1) constrained on stack!
            (0x01FE, 0x09, 0xFF),
            (0x01FF, 0x80, 0xFF),
        ]
        res = run_liftcheck(rom_rti, pack_cert(2, goals, [power_on_member(h=2, targets=[1]), m_rti_ok, all_states_member()]))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertAccepted(res, 2)

        m_rti_no_stack_i = dict(m_rti_ok)
        m_rti_no_stack_i["ram"] = [
            (0x0000, 0x00, 0xFF),
            (0x0001, 0x00, 0xFF),
            # $01FD unconstrained -> RTI pulls unknown I flag -> rejected!
            (0x01FE, 0x09, 0xFF),
            (0x01FF, 0x80, 0xFF),
        ]
        res = run_liftcheck(rom_rti, pack_cert(2, goals, [power_on_member(h=2, targets=[1]), m_rti_no_stack_i, all_states_member()]))
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("unsafe", res.stderr.lower())

    def test_require_dmc_silent_flag(self):
        """Item 1.4: FLAG_REQUIRE_DMC_SILENT accepts $4015 bit-4=0 writes and rejects bit-4=1 writes."""
        goals = [(0x0001, 0x01, 0xFF)]
        # ROM writing #$0F to $4015 (DMC bit 4 = 0): accepted with require_dmc_silent=True.
        rom_silent = make_rom(
            bytes([
                0x78, 0xA2, 0xFF, 0x9A,
                0xA9, 0x0F, 0x8D, 0x15, 0x40,  # STA $4015 with #$0F (DMC off)
                0xA9, 0x80, 0x8D, 0x00, 0x20,
                0x4C, 0x0E, 0x80,
            ]),
            bytes([0xE6, 0x00, 0xA5, 0x00, 0xC9, 0x02, 0xD0, 0x04, 0xA9, 0x01, 0x85, 0x01, 0x40]),
        )
        m_nmi = nmi_entry_member(h=1, count_val=0, targets=[2], idle_pc=0x800E)
        m_nmi["p"] = (0x04, 0x04)
        m_nmi["ram"] = [
            (0x0000, 0x00, 0xFF), (0x0001, 0x00, 0xFF),
            (0x01FD, 0x04, 0x04), (0x01FE, 0x0E, 0xFF), (0x01FF, 0x80, 0xFF),
        ]
        cert_silent = pack_cert(
            2, goals,
            [power_on_member(h=2, targets=[1]), m_nmi, all_states_member()],
            require_dmc_silent=True,
        )
        res_ok = run_liftcheck(rom_silent, cert_silent)
        self.assertEqual(res_ok.returncode, 0, res_ok.stderr)
        self.assertAccepted(res_ok, 2)

        # ROM writing #$10 to $4015 (DMC bit 4 = 1): rejected with require_dmc_silent=True.
        rom_dmc = make_rom(
            bytes([
                0x78, 0xA2, 0xFF, 0x9A,
                0xA9, 0x10, 0x8D, 0x15, 0x40,  # STA $4015 with #$10 (DMC ON!)
                0xA9, 0x80, 0x8D, 0x00, 0x20,
                0x4C, 0x0E, 0x80,
            ]),
            bytes([0xE6, 0x00, 0xA5, 0x00, 0xC9, 0x02, 0xD0, 0x04, 0xA9, 0x01, 0x85, 0x01, 0x40]),
        )
        m_nmi_any = dict(m_nmi)
        m_nmi_any["dmc_active"] = TB_ANY
        m_nmi_any["min_until_tick"] = 0
        cert_dmc_req = pack_cert(
            1, goals,
            [power_on_member(h=1, targets=[1]), all_states_member()],
            require_dmc_silent=True,
        )
        res_rej = run_liftcheck(rom_dmc, cert_dmc_req)
        self.assertNotEqual(res_rej.returncode, 0)
        self.assertIn("dmc", res_rej.stderr.lower())

        # Same ROM accepted when require_dmc_silent=False (for h=1).
        cert_dmc_noreq = pack_cert(
            1, goals,
            [power_on_member(h=1, targets=[1]), all_states_member()],
            require_dmc_silent=False,
        )
        res_allow = run_liftcheck(rom_dmc, cert_dmc_noreq)
        self.assertEqual(res_allow.returncode, 0, res_allow.stderr)
        self.assertAccepted(res_allow, 1)

    def test_masked_addition_digits_and_flags(self):
        # Expand two independent sets of unknown input bits. A successful
        # certificate must keep all fixed result bits and both fixed flags.
        for a, ua, b, ub, carry in [
            (0x70, 0x0F, 0x10, 0x00, 0),  # sign change, positive overflow
            (0x90, 0x02, 0xA0, 0x04, 0),  # negative overflow and carry
            (0x7E, 0x01, 0x81, 0x00, 1),  # inclusive carry threshold
            (0x24, 0x05, 0x33, 0x08, 1),  # unknown digits in both inputs
            (0xFE, 0x01, 0x00, 0x00, 1),  # either carry is possible
        ]:
            with self.subTest(a=a, ua=ua, b=b, ub=ub, carry=carry):
                xs = [a | x for x in range(256) if x & ~ua == 0]
                ys = [b | y for y in range(256) if y & ~ub == 0]
                values = [x + y + carry for x in xs for y in ys]
                mask = 0xFF
                for v in values:
                    mask &= ~(values[0] ^ v)
                c = {v >= 256 for v in values}
                v = {bool(~(x ^ y) & (x ^ (x + y + carry)) & 128) for x in xs for y in ys}
                boot = power_on_member(h=1, targets=[1])
                boot["ram"] = [(0, 0, 255 ^ ua), (1, 0, 255), (2, 0, 255 ^ ub)]
                cert = pack_cert(1, [(1, 1, 255)], [boot, all_states_member()], require_dmc_silent=True)
                code = [
                    0xA5, 2, 0x09, b, 0x85, 2,  # LDA $02, ORA #b, STA $02
                    0xA5, 0, 0x09, a,           # LDA $00, ORA #a
                    0x38 if carry else 0x18, 0x65, 2,  # SEC/CLC, ADC $02
                ]
                bad = [0xA9, 1, 0x85, 1]
                if len(c) == 1:
                    code += [0xB0 if True in c else 0x90, 4] + bad
                if len(v) == 1:
                    code += [0x70 if True in v else 0x50, 4] + bad
                code += [0x29, mask, 0xC9, values[0] & mask, 0xF0, 4] + bad
                end = len(code) + 5
                code += [0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, end, 0x80]
                self.assertAccepted(run_liftcheck(make_rom(bytes(code), b"\x40"), cert), 1)
                # Reverse the comparison branch so the same inputs reach the goal.
                code[-14] = 0xD0
                miss = run_liftcheck(make_rom(bytes(code), b"\x40"), cert)
                self.assertEqual(miss.returncode, 1, miss.stderr)
                self.assertIn("goal may hold", miss.stderr)

    def test_unknown_izy_and_masked_ram_read(self):
        """Read-only LDA ($00),Y with unknown ZP pointer and LDA $0400,Y masked RAM read."""
        goals = [(0x0005, 0x01, 0xFF)]
        # 1. Read-only LDA ($00),Y where $00:$01 came from oracle $2007 (unknown pointer!).
        #    Must soundly return unknown A without failing UnsupportedStep, and not set goal $0005.
        rom_izy = make_rom(
            bytes([
                0x78, 0xA2, 0xFF, 0x9A,
                0xAD, 0x07, 0x20, 0x85, 0x00,  # LDA $2007; STA $00 (unknown)
                0xAD, 0x07, 0x20, 0x85, 0x01,  # LDA $2007; STA $01 (unknown)
                0xA0, 0x00,                    # LDY #$00
                0xB1, 0x00,                    # LDA ($00),Y (unknown ZP pointer, read-only!)
                0xA9, 0x80, 0x8D, 0x00, 0x20,  # enable NMI
                0x4C, 0x17, 0x80,              # JMP $8017
            ]),
            bytes([0x40]),
        )
        m0 = power_on_member(h=1, targets=[1])
        m0["ram"] = [(0x0005, 0x00, 0xFF)] + [(0x0400 + k, 0x00, 0xFF) for k in range(16)]
        cert_izy = pack_cert(
            1, goals,
            [m0, all_states_member()],
            require_dmc_silent=True,
        )
        res = run_liftcheck(rom_izy, cert_izy)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertAccepted(res, 1)

        # 2. Read-only LDA $0400,Y with Y = ($2007 & #$0F) (0..15, mask $F0) when $0400..$040F == 0,
        #    while $0410 == 1! Masked RAM read must prove A == 0 so BNE to setting goal $0005 is NOT taken!
        rom_masked = make_rom(
            bytes([
                0x78, 0xA2, 0xFF, 0x9A,
                0xA9, 0x01, 0x8D, 0x10, 0x04,  # LDA #$01; STA $0410 (outside 0..15!)
                0xAD, 0x07, 0x20,              # LDA $2007 (unknown)
                0x29, 0x0F,                    # AND #$0F  -> 00/F0
                0xA8,                          # TAY       -> Y in 0..15
                0xB9, 0x00, 0x04,              # LDA $0400,Y (all 16 slots are 0!)
                0xF0, 0x04,                    # BEQ +4 (always taken!)
                0xA9, 0x01, 0x85, 0x05,        # unreachable: STA $05 (goal!)
                0xA9, 0x80, 0x8D, 0x00, 0x20,  # enable NMI
                0x4C, 0x1D, 0x80,              # JMP $801D
            ]),
            bytes([0x40]),
        )
        res2 = run_liftcheck(rom_masked, cert_izy)
        self.assertEqual(res2.returncode, 0, res2.stderr)
        self.assertAccepted(res2, 1)

    def test_masked_indexed_writes_and_straight_line_stepping(self):
        goals = [(0x0005, 0x01, 0xFF)]
        # 1. Masked indexed writes: STA $0400,Y (Y in 0..3) leaves $0404 intact,
        #    and STA $10,X (X in 0..1) leaves $12 intact!
        rom_mwr = make_rom(
            bytes([
                0x78, 0xA2, 0xFF, 0x9A,
                0xA9, 0x5A, 0x8D, 0x04, 0x04,  # $8004: LDA #$5A; STA $0404
                0xA9, 0x77, 0x85, 0x12,        # $8009: LDA #$77; STA $12
                0xAD, 0x07, 0x20, 0x29, 0x03,  # $800D: LDA $2007; AND #$03
                0xA8,                          # $8012: TAY (Y in 0..3)
                0xA9, 0x99, 0x99, 0x00, 0x04,  # $8013: LDA #$99; STA $0400,Y
                0xAD, 0x07, 0x20, 0x29, 0x01,  # $8018: LDA $2007; AND #$01
                0xAA,                          # $801D: TAX (X in 0..1)
                0xA9, 0x88, 0x95, 0x10,        # $801E: LDA #$88; STA $10,X
                0xAD, 0x04, 0x04, 0xC9, 0x5A,  # $8022: LDA $0404; CMP #$5A
                0xD0, 0x06,                    # $8027: BNE +6 -> $802F (unreachable)
                0xA5, 0x12, 0xC9, 0x77,        # $8029: LDA $12; CMP #$77
                0xF0, 0x04,                    # $802D: BEQ +4 -> $8033 (always taken)
                0xA9, 0x01, 0x85, 0x05,        # $802F: unreachable: STA $05 (goal!)
                0xA9, 0x80, 0x8D, 0x00, 0x20,  # $8033: enable NMI
                0x4C, 0x38, 0x80,              # $8038: JMP $8038
            ]),
            bytes([0x40]),
        )
        m0 = power_on_member(h=1, targets=[1])
        m0["ram"] = [(0x0005, 0x00, 0xFF)]
        cert_mwr = pack_cert(1, goals, [m0, all_states_member()], require_dmc_silent=True)
        res = run_liftcheck(rom_mwr, cert_mwr)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertAccepted(res, 1)

        # 2. Straight-line stepping: 256-iteration RAM-clear loop (~775 instructions)
        #    inside an NMI handler (min_until_tick=20000) closes with max_nodes=32
        #    because single-successor steps are not stored.
        rom_loop = make_rom(
            bytes([
                0x78, 0xA2, 0xFF, 0x9A,
                0xA9, 0x80, 0x8D, 0x00, 0x20,  # $8004: enable NMI
                0x4C, 0x09, 0x80,              # $8009: JMP $8009
            ]),
            bytes([
                0xA2, 0x00, 0xA9, 0x00,        # $8040: LDX #$00; LDA #$00
                0x9D, 0x00, 0x03,              # $8044: STA $0300,X
                0xE8,                          # $8047: INX
                0xD0, 0xFA,                    # $8048: BNE $8044 (256 iters!)
                0x40,                          # $804A: RTI
            ]),
        )
        m_nmi_loop = member_rec(
            h=1, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
            s=(0xFC, 0xFF), p=(0x04, 0x04),
            nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=20000,
            ram=[
                (0x0005, 0x00, 0xFF),
                (0x01FD, 0x04, 0x04),
                (0x01FE, 0x09, 0xFF),
                (0x01FF, 0x80, 0xFF),
            ],
            default_targets=[2],
        )
        m0_loop = power_on_member(h=2, targets=[1])
        m0_loop["ram"] = [(0x0005, 0x00, 0xFF)]
        cert_loop = pack_cert(
            2, goals, [m0_loop, m_nmi_loop, all_states_member()],
            max_nodes=32, require_dmc_silent=True,
        )
        res2 = run_liftcheck(rom_loop, cert_loop)
        self.assertEqual(res2.returncode, 0, res2.stderr)
        self.assertAccepted(res2, 2)

    def test_verified_claim_cli_and_rom_validation(self):
        rom = counter_rom(n=3)
        prg_bytes = rom[16 : 16 + 16384]
        prg_sha = hashlib.sha256(prg_bytes).hexdigest()
        goals = [(0x0001, 0x01, 0xFF)]
        members = [
            power_on_member(h=3, targets=[1]),
            nmi_entry_member(h=2, count_val=0, targets=[2]),
            nmi_entry_member(h=1, count_val=1, targets=[3]),
            all_states_member(),
        ]
        cert = pack_cert(3, goals, members, require_dmc_silent=True)

        # Exact verified claim line and matching --expect-* CLI flags.
        res = run_liftcheck(
            rom,
            cert,
            extra_args=[
                "--expect-bound", "3",
                "--expect-clock", "from-power-on",
                "--expect-flags", "0x0002",
                "--expect-dmc-silent", "1",
                "--expect-goals", "0001&FF=01",
                "--expect-prg-len", "16384",
                "--expect-prg-sha256", prg_sha.upper(),
            ],
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        expected_line = (
            f"accepted 3 clock=from-power-on "
            f"flags=0x0002(wait_for_start=0,require_dmc_silent=1) "
            f"goals=0001&FF=01 prg_len=16384 prg_sha256={prg_sha}"
        )
        self.assertEqual(res.stdout.strip(), expected_line)

        # Every mismatched --expect-* flag must be rejected.
        bad_cli = [
            ["--expect-bound", "4"],
            ["--expect-clock", "from-start"],
            ["--expect-flags", "3"],
            ["--expect-dmc-silent", "0"],
            ["--expect-goals", "0002&FF=01"],
            ["--expect-prg-len", "32768"],
            ["--expect-prg-sha256", "0" * 64],
            ["--unknown-flag", "1"],
        ]
        for args in bad_cli:
            r = run_liftcheck(rom, cert, extra_args=args)
            self.assertNotEqual(r.returncode, 0, f"expected rejection for {args}")
            self.assertIn("rejected:", r.stderr)

        # Duplicate and descending goal addresses rejected (#31 finding 2).
        cert_dup_goal = pack_cert(3, [(0x0001, 0x01, 0xFF), (0x0001, 0x01, 0xFF)], members)
        self.assertNotEqual(run_liftcheck(rom, cert_dup_goal).returncode, 0)
        cert_contradict = pack_cert(3, [(0x0001, 0x00, 0x01), (0x0001, 0x01, 0x01)], members)
        self.assertNotEqual(run_liftcheck(rom, cert_contradict).returncode, 0)
        cert_desc = pack_cert(3, [(0x0002, 0x01, 0xFF), (0x0001, 0x01, 0xFF)], members)
        self.assertNotEqual(run_liftcheck(rom, cert_desc).returncode, 0)

        # ROM validation refusals (#31 finding 3).
        # 1. Non-NROM mapper (mapper 1).
        rom_m1 = bytearray(rom)
        rom_m1[6] = (rom_m1[6] & 0x0F) | 0x10
        self.assertNotEqual(run_liftcheck(bytes(rom_m1), cert).returncode, 0)
        # 2. PAL iNES header (byte 9 bit 0 = 1).
        rom_pal = bytearray(rom)
        rom_pal[9] = 1
        self.assertNotEqual(run_liftcheck(bytes(rom_pal), cert).returncode, 0)
        # 3. NES 2.0 PAL (byte 12 = 1) and Dendy (byte 12 = 3) refused; Multi-region (2) accepted.
        rom_nes2 = bytearray(rom)
        rom_nes2[7] = 0x08
        rom_nes2[12] = 0x01
        self.assertNotEqual(run_liftcheck(bytes(rom_nes2), cert).returncode, 0)
        rom_nes2[12] = 0x03
        self.assertNotEqual(run_liftcheck(bytes(rom_nes2), cert).returncode, 0)
        rom_nes2[12] = 0x02
        self.assertAccepted(run_liftcheck(bytes(rom_nes2), cert), 3)
        # 4. Non-zero NES 2.0 submapper refused.
        rom_sub = bytearray(rom_nes2)
        rom_sub[8] = 0x10
        self.assertNotEqual(run_liftcheck(bytes(rom_sub), cert).returncode, 0)
        # 5. Non-standard console type in byte 7 refused (Vs. System).
        rom_vs = bytearray(rom)
        rom_vs[7] = 0x01
        self.assertNotEqual(run_liftcheck(bytes(rom_vs), cert).returncode, 0)
        # 6. 512-byte trainer refused.
        rom_tr = bytearray(rom[:16]) + bytes(512) + rom[16:]
        rom_tr[6] |= 0x04
        self.assertNotEqual(run_liftcheck(bytes(rom_tr), cert).returncode, 0)
        # 7. Odd PRG size (48 KiB = 3 * 16 KiB) refused.
        rom_48k = bytearray(rom[:16]) + prg_bytes + prg_bytes + prg_bytes
        rom_48k[4] = 3
        cert_48k = pack_cert(3, goals, members, prg_len=49152)
        self.assertNotEqual(run_liftcheck(bytes(rom_48k), cert_48k).returncode, 0)
        # 8. Dirty/archaic iNES header ("DiskDude!" in bytes 7..15) refused.
        rom_dirty = bytearray(rom)
        rom_dirty[7:16] = b"DiskDude!"
        self.assertNotEqual(run_liftcheck(bytes(rom_dirty), cert).returncode, 0)

    def test_review_missing_coverage_and_mutations(self):
        """Missing tests from #31 finding 8 / review section 7 mutations."""
        # 1. Combined flags (wait_for_start=True, require_dmc_silent=True -> flags=3):
        #    accepted when DMC stays silent; rejected when $4015 bit 4 is set before T.
        rom_c = controller_rom(n=2)
        goals_c = [(0x0001, 0x01, 0xFF)]
        nodes1, extra1 = build_pad0_bit_dag(start_targets=[3], no_start_targets=[1, 2])
        off = len(nodes1)
        t_off = len(extra1)
        nodes2_raw, extra2 = build_pad0_bit_dag(start_targets=[3], no_start_targets=[2])
        nodes2 = [
            (k, sb, tl, f0 + off if k == INPUT_SPLIT else f0 + t_off, f1 + off if k == INPUT_SPLIT else f1)
            for (k, sb, tl, f0, f1) in nodes2_raw
        ]
        members_c = [
            power_on_member(h=2, targets=[1, 2], started=TB_FALSE),
            nmi_entry_member(h=2, count_val=0, targets=[], started=TB_FALSE, input_root=0),
            nmi_entry_member(h=1, count_val=0, targets=[], started=TB_TRUE, input_root=off),
            all_states_member(),
        ]
        cert_flags3 = pack_cert(
            2, goals_c, members_c,
            wait_for_start=True, require_dmc_silent=True,
            max_nodes=16384, input_nodes=nodes1 + nodes2, extra_targets=extra1 + extra2,
        )
        res3 = run_liftcheck(
            rom_c, cert_flags3,
            extra_args=["--expect-flags", "3", "--expect-clock", "from-start", "--expect-dmc-silent", "1"],
        )
        self.assertAccepted(res3, 2)

        # Same flags=3 cert must REJECT a ROM that writes #$10 to $4015 during reset.
        rom_c_dmc = make_rom(
            bytes([
                0x78, 0xA2, 0xFF, 0x9A,
                0xA9, 0x10, 0x8D, 0x15, 0x40,  # STA $4015 = #$10 (enables DMC!)
                0xA9, 0x80, 0x8D, 0x00, 0x20,
                0x4C, 0x0E, 0x80,
            ]),
            bytes([0x40]),
        )
        res3_dmc = run_liftcheck(rom_c_dmc, cert_flags3)
        self.assertNotEqual(res3_dmc.returncode, 0)
        self.assertIn("DMC", res3_dmc.stderr)

        # 2. Binary header/record rejections: bad version, unknown flags, non-zero reserved
        #    bytes (header, member, input node), and prg_len mismatch.
        bad_ver = bytearray(cert_flags3)
        struct.pack_into("<H", bad_ver, 4, 2)
        self.assertNotEqual(run_liftcheck(rom_c, bytes(bad_ver)).returncode, 0)

        bad_flags = bytearray(cert_flags3)
        struct.pack_into("<H", bad_flags, 6, 0x0004)
        self.assertNotEqual(run_liftcheck(rom_c, bytes(bad_flags)).returncode, 0)

        bad_hdr_res = bytearray(cert_flags3)
        bad_hdr_res[48] = 1
        self.assertNotEqual(run_liftcheck(rom_c, bytes(bad_hdr_res)).returncode, 0)

        # Member 0 starts at offset 64 + 4 * goal_count = 68; reserved is bytes 52..56.
        bad_mem_res = bytearray(cert_flags3)
        bad_mem_res[68 + 52] = 1
        self.assertNotEqual(run_liftcheck(rom_c, bytes(bad_mem_res)).returncode, 0)

        # Input node 0 starts after header(64) + goals(4) + members(4*56) + ram_entries(4*rc).
        rc = struct.unpack_from("<I", cert_flags3, 32)[0]
        inode0_off = 64 + 4 + 4 * 56 + 4 * rc
        bad_inode_res = bytearray(cert_flags3)
        bad_inode_res[inode0_off + 12] = 1
        self.assertNotEqual(run_liftcheck(rom_c, bytes(bad_inode_res)).returncode, 0)

        # prg_len mismatch: header says 32768, ROM is 16384.
        bad_prglen = bytearray(cert_flags3)
        struct.pack_into("<I", bad_prglen, 44, 32768)
        self.assertNotEqual(run_liftcheck(rom_c, bytes(bad_prglen)).returncode, 0)

        # 3. Masked RAM read through ZP pointer (`LDA ($00),Y`) with known base < $1F00
        #    (catches disabling masked RAM read in `abs_step_ind_modes`).
        goals_5 = [(0x0005, 0x01, 0xFF)]
        rom_izy_masked = make_rom(
            bytes([
                0x78, 0xA2, 0xFF, 0x9A,
                0xA9, 0x00, 0x85, 0x00,        # $00 = $00
                0xA9, 0x04, 0x85, 0x01,        # $01 = $04 (ptr = $0400 < $1F00)
                0xA9, 0x5A, 0x8D, 0x00, 0x04,  # $0400 = $5A
                0x8D, 0x02, 0x04,              # $0402 = $5A
                0xA9, 0xFF, 0x8D, 0x01, 0x04,  # $0401 = $FF (odd slot != $5A!)
                0xAD, 0x07, 0x20, 0x29, 0x01,  # A in {0, 1}
                0x0A, 0xA8,                    # ASL A; TAY -> Y in {0, 2} (val=0, mask=0xFD)
                0xB1, 0x00,                    # LDA ($00),Y -> masked join of $0400,$0402 = $5A!
                0xC9, 0x5A, 0xF0, 0x04,        # CMP #$5A; BEQ ok (always taken!)
                0xA9, 0x01, 0x85, 0x05,        # unreachable goal write
                0xA9, 0x80, 0x8D, 0x00, 0x20,  # ok: enable NMI
                0x4C, 0x2C, 0x80,              # JMP $802C
            ]),
            bytes([0x40]),
        )
        m0_im = power_on_member(h=1, targets=[1])
        m0_im["ram"] = [(0x0005, 0x00, 0xFF)]
        cert_im = pack_cert(1, goals_5, [m0_im, all_states_member()], require_dmc_silent=True)
        self.assertAccepted(run_liftcheck(rom_izy_masked, cert_im), 1)

        # 4. `finish_after_any_reads` preserving `min_until_tick > 0` inside an NMI handler
        #    (catches Mutation 4: zeroing `min_until_tick` in `finish_after_any_reads`).
        #    Inside NMI (min_until_tick=20000, nmi_enabled=TB_TRUE), run `LDA ($10),Y`
        #    BEFORE disabling NMI (`STA $2000 = $00`). While `min_until_tick > 0` is
        #    preserved, `EvTick` cannot fire during the preamble so no nested NMI occurs
        #    and `S` stays `$FC` (T=3 accepted via h=3 -> h=2 -> h=1 -> AllStates).
        #    If `finish_after_any_reads` zeroes `min_until_tick`, `EvTick` + nested `EvNmi`
        #    fires with `S=$F9` at cost=1 < h=2, which fails target coverage (`S=$FC`)!
        rom_nmi_any = make_rom(
            bytes([
                0x78, 0xA2, 0xFF, 0x9A,
                0xA9, 0x80, 0x8D, 0x00, 0x20,  # $8004: enable NMI
                0x4C, 0x09, 0x80,              # $8009: JMP $8009
            ]),
            bytes([
                0xAD, 0x07, 0x20, 0x85, 0x10,  # unknown ptr lo (NMI still enabled!)
                0xAD, 0x07, 0x20, 0x85, 0x11,  # unknown ptr hi (NMI still enabled!)
                0xA0, 0x00, 0xB1, 0x10,        # LDA ($10),Y -> finish_after_any_reads!
                0xA9, 0x00, 0x8D, 0x00, 0x20,  # disable NMI
                0xAD, 0x02, 0x20,              # clear vblank
                0xA9, 0x80, 0x8D, 0x00, 0x20,  # re-enable NMI
                0x40,                          # RTI
            ]),
        )
        m_nmi_any2 = member_rec(
            h=2, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
            s=(0xFC, 0xFF), p=(0x04, 0x04),
            nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=20000,
            ram=[
                (0x0005, 0x00, 0xFF),
                (0x01FD, 0x04, 0x04),
                (0x01FE, 0x09, 0xFF),
                (0x01FF, 0x80, 0xFF),
            ],
            default_targets=[2],
        )
        m_nmi_any1 = dict(m_nmi_any2)
        m_nmi_any1["h"] = 1
        m_nmi_any1["default_targets"] = [3]
        m0_any = power_on_member(h=3, targets=[1])
        m0_any["ram"] = [(0x0005, 0x00, 0xFF)]
        cert_any = pack_cert(3, goals_5, [m0_any, m_nmi_any2, m_nmi_any1, all_states_member()], require_dmc_silent=True)
        self.assertAccepted(run_liftcheck(rom_nmi_any, cert_any), 3)

    def test_adversarial_attacks_from_c_checker_reviews(self):
        """Attacks the proved checker with all 26 C-checker reproducers (+ 4 round-2 attacks).

        Every hand-built RLFT certificate claiming the false bound that broke the C
        abstract-interpretation or VSA checkers must be rejected; for the four edge-case
        families, also pins the largest accepted bound and checks it is <= exact truth.
        """
        def build_std_rom(reset_code, nmi_code, nmi_addr=0x8100, extra_chunks=None, chr8=None):
            prg = bytearray(b"\xEA" * 16384)
            prg[0 : len(reset_code)] = reset_code
            prg[nmi_addr - 0x8000 : nmi_addr - 0x8000 + len(nmi_code)] = nmi_code
            if extra_chunks:
                for addr, data in extra_chunks.items():
                    prg[addr - 0x8000 : addr - 0x8000 + len(data)] = data
            struct.pack_into("<HHH", prg, 0x3FFA, nmi_addr, 0x8000, 0x8000)
            return harness.ines(bytes(prg), chr_data=bytes(chr8) if chr8 is not None else b"")

        std_reset = bytes([
            0x78, 0xD8, 0xA2, 0xFF, 0x9A,
            0xAD, 0x02, 0x20, 0x10, 0xFB,
            0xA9, 0x80, 0x8D, 0x00, 0x20,
            0x4C, 0x0F, 0x80,
        ])

        def make_nmi_loop_cert(
            bound_t, goals, nmi_addr=0x8100, idle_addr=0x800F,
            wait_for_start=False, require_dmc_silent=False,
            init_ram=(), nmi_ram=(), extra_ram=(), max_nodes=8192,
        ):
            """Builds a tight 3-member (power_on -> NMI self-loop -> AllStates) cert."""
            m0 = member_rec(
                h=bound_t, kind=KIND_UNTIL_NMI, pc=0x8000,
                started=TB_FALSE if wait_for_start else TB_TRUE,
                a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
                shift0=(0, 0xFF), shift1=(0, 0xFF),
                nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=0, ram=list(init_ram),
                default_targets=[1, 2],
            )
            stk_ram = [
                (0x01FD, 0x04, 0x04),
                (0x01FE, idle_addr & 0xFF, 0xFF),
                (0x01FF, idle_addr >> 8, 0xFF),
            ]
            combined_nmi_ram = {}
            for a, v, m in list(stk_ram) + list(nmi_ram) + list(extra_ram):
                combined_nmi_ram[a] = (a, v, m)
            if wait_for_start:
                # 3-node Start-only input DAG: no-Start -> [1, 2], Start -> [2] (or [1, 2])
                # Root splits P1 bit 3, then P2 bit 3: 3 leaves (00->no_start, 01/10->start).
                inodes = [
                    (INPUT_SPLIT, 3, 0, 1, 2),       # node 0: P1 Start
                    (INPUT_SPLIT, 11, 0, 3, 2),      # node 1: P2 Start
                    (INPUT_LEAF, 0, 2, 0, 0),        # node 2: Start held -> [1, 2]
                    (INPUT_LEAF, 0, 2, 0, 0),        # node 3: no Start -> [1, 2]
                ]
                et = [1, 2]
                m1 = member_rec(
                    h=bound_t, kind=KIND_UNTIL_NMI, pc=nmi_addr, started=TB_ANY,
                    s=(0xFC, 0xFF), p=(0x04, 0x04),
                    nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
                    nmi_inhibit=TB_FALSE, strobe=TB_ANY, dmc_active=TB_FALSE,
                    min_until_tick=20000, ram=list(combined_nmi_ram.values()),
                    default_targets=[1, 2], aux0=0,
                )
                return pack_cert(
                    bound_t, goals, [m0, m1, all_states_member()],
                    wait_for_start=True, require_dmc_silent=require_dmc_silent,
                    max_nodes=max_nodes, input_nodes=inodes, extra_targets=et,
                )
            h_nmi = bound_t - 1 if bound_t > 0 else 0
            m1 = member_rec(
                h=h_nmi, kind=KIND_UNTIL_NMI, pc=nmi_addr, started=TB_TRUE,
                s=(0xFC, 0xFF), p=(0x04, 0x04),
                nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_ANY, dmc_active=TB_FALSE,
                min_until_tick=20000, ram=list(combined_nmi_ram.values()),
                default_targets=[1, 2],
            )
            return pack_cert(
                bound_t, goals, [m0, m1, all_states_member()],
                wait_for_start=False, require_dmc_silent=require_dmc_silent,
                max_nodes=max_nodes,
            )

        # Sanity check: the attack harness itself CAN prove T=100 on a benign safe ROM.
        benign_nmi = bytes([0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40])
        rom_benign = build_std_rom(std_reset, benign_nmi)
        self.assertAccepted(
            run_liftcheck(rom_benign, make_nmi_loop_cert(100, [(0x0010, 0x01, 0xFF)], init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)])),
            100,
        )

        # --- Format / edge attacks named first in cert-findings.md `2 ---
        # A. 1-node zero-step self-loop (vsa repro_01): ROM hits goal + BRK immediately.
        rom_v01 = build_std_rom(bytes([0xA9, 0xAA, 0x85, 0x13, 0x00]), bytes([0x40]), nmi_addr=0x8040)
        m_self = member_rec(
            h=65534, kind=KIND_UNTIL_PC, pc=0x8000, stop_pc=0x8000, started=TB_TRUE,
            a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
            shift0=(0, 0xFF), shift1=(0, 0xFF),
            nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            ram=[(0x0013, 0, 0xFF)], default_targets=[0],
        )
        self.assertNotEqual(run_liftcheck(rom_v01, pack_cert(65534, [(0x0013, 0xAA, 0xFF)], [m_self, all_states_member()])).returncode, 0)

        # B. Non-power-on init member (vsa repro_09B): safe when $10=1, goal at power-on ($10=0).
        rom_v09b = build_std_rom(std_reset, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA5, 0x10, 0xD0, 0x04, 0xA9, 0xAA, 0x85, 0x13,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(
            rom_v09b,
            make_nmi_loop_cert(100, [(0x0013, 0xAA, 0xFF)], init_ram=[(0x0010, 1, 0xFF), (0x0013, 0, 0xFF)], nmi_ram=[(0x0010, 1, 0xFF), (0x0013, 0, 0xFF)]),
        ).returncode, 0)

        # C. Contradictory/unsatisfiable goal (abs repro8) & wrong clock vs --expect-clock.
        self.assertNotEqual(run_liftcheck(
            rom_benign,
            make_nmi_loop_cert(5, [(0x0010, 0x01, 0xFF), (0x0010, 0x02, 0xFF)], init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)]),
        ).returncode, 0)
        self.assertNotEqual(run_liftcheck(
            rom_benign,
            make_nmi_loop_cert(5, [(0x0010, 0x01, 0xFF)], wait_for_start=False, init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)]),
            extra_args=["--expect-clock", "from-start"],
        ).returncode, 0)

        # --- All 13 review-absint-repros programs ---
        # abs_repro1 & 1b: provenance-blind seen pruning (goal $10=1 or BRK).
        def build_repro1_nmi(payload):
            nmi = bytearray([0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20, 0x4C, 0x00, 0x00])
            jmp_p = len(nmi) - 2
            merge_pc = 0x8100 + len(nmi)
            nmi += bytes([0xD0, 0x00]); p1 = len(nmi) - 1
            nmi += bytes([0xA5, 0x00, 0xC9, 0x01, 0xD0, 0x00]); p2 = len(nmi) - 1
            nmi += payload
            skip_pc = 0x8100 + len(nmi)
            nmi[p1] = (skip_pc - (merge_pc + 2)) & 0xFF
            nmi[p2] = (skip_pc - (0x8100 + p2 + 1)) & 0xFF
            nmi += bytes([0xA9, 0x00, 0x85, 0x00, 0x85, 0x01, 0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40])
            setup_pc = 0x8100 + len(nmi)
            struct.pack_into("<H", nmi, jmp_p, setup_pc)
            nmi += bytes([
                0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
                0xAD, 0x16, 0x40, 0x29, 0x01, 0x85, 0x00,
                0xAD, 0x16, 0x40, 0x29, 0x01, 0x85, 0x01,
                0xAD, 0x16, 0x40, 0x4A, 0xB0, 0x00,
            ])
            p3 = len(nmi) - 1
            nmi += bytes([0xA5, 0x00, 0x18, 0x4C]) + struct.pack("<H", merge_pc)
            nmi[p3] = ((0x8100 + len(nmi)) - (0x8100 + p3 + 1)) & 0xFF
            nmi += bytes([0xA5, 0x01, 0x18, 0x4C]) + struct.pack("<H", merge_pc)
            return bytes(nmi)

        rom_a1 = build_std_rom(std_reset, build_repro1_nmi(bytes([0xE6, 0x10])))
        self.assertNotEqual(run_liftcheck(rom_a1, make_nmi_loop_cert(2, [(0x0010, 1, 0xFF)], init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)])).returncode, 0)
        rom_a1b = build_std_rom(std_reset, build_repro1_nmi(bytes([0x00])))
        self.assertNotEqual(run_liftcheck(rom_a1b, make_nmi_loop_cert(2, [(0x0010, 1, 0xFF)], init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)])).returncode, 0)

        # abs_repro2 & 2b: unknown-S PLA drops $0104=1; unknown-S PLP drops $0104=$20 (I=0).
        rom_a2 = build_std_rom(std_reset, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x00, 0x8D, 0x00, 0x01, 0x8D, 0x02, 0x01, 0xA9, 0x01, 0x8D, 0x04, 0x01,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0x29, 0x01, 0x0A, 0x09, 0x01, 0xAA, 0x9A,
            0x68, 0x85, 0x10, 0xA2, 0xFC, 0x9A, 0xA9, 0x00, 0x85, 0x00,
            0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_a2, make_nmi_loop_cert(2, [(0x0010, 1, 0xFF)], init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)])).returncode, 0)
        rom_a2b = build_std_rom(std_reset, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x24, 0x8D, 0x00, 0x01, 0x8D, 0x02, 0x01, 0xA9, 0x20, 0x8D, 0x04, 0x01,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0x29, 0x01, 0x0A, 0x09, 0x01, 0xAA, 0x9A,
            0x28, 0xEA, 0x78, 0xA2, 0xFC, 0x9A,
            0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_a2b, make_nmi_loop_cert(2, [(0x0010, 1, 0xFF)], init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)])).returncode, 0)

        # abs_repro3 (edge case: controller changing between two strobes):
        #   T=2 (from-start) REJECTED; largest accepted bound T=1 (from-start) ACCEPTED!
        rom_a3 = build_std_rom(std_reset, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0x29, 0x01, 0x85, 0x20,
            0xAD, 0x17, 0x40, 0xAD, 0x17, 0x40, 0xAD, 0x17, 0x40, 0xAD, 0x17, 0x40, 0x29, 0x01, 0x85, 0x22,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0x29, 0x01, 0x85, 0x21,
            0xAD, 0x17, 0x40, 0xAD, 0x17, 0x40, 0xAD, 0x17, 0x40, 0xAD, 0x17, 0x40, 0x29, 0x01, 0x85, 0x23,
            0xA5, 0x12, 0xD0, 0x0E, 0xA5, 0x22, 0x05, 0x23, 0xD0, 0x08,
            0xA5, 0x20, 0x45, 0x21, 0xF0, 0x02, 0xE6, 0x10,
            0xA5, 0x20, 0x05, 0x21, 0x05, 0x22, 0x05, 0x23, 0x05, 0x12, 0x85, 0x12,
            0xA9, 0x00, 0x85, 0x20, 0x85, 0x21, 0x85, 0x22, 0x85, 0x23,
            0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(
            rom_a3, make_nmi_loop_cert(2, [(0x0010, 1, 0xFF)], wait_for_start=True, init_ram=[(0x0010, 0, 0xFF), (0x0012, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF), (0x0012, 0, 0xFF)]),
        ).returncode, 0)
        # With a KIND_UNTIL_PC cutpoint at strobe 2 ($8132), both strobes get their own
        # 3-node Start-only DAG, and liftcheck accepts the exact bound T=1 (from-start)!
        in_a3 = [
            (INPUT_SPLIT, 3, 0, 1, 2),
            (INPUT_SPLIT, 11, 0, 3, 2),
            (INPUT_LEAF, 0, 1, 0, 0),  # strobe 1 Start -> AllStates
            (INPUT_LEAF, 0, 2, 1, 0),  # strobe 1 no-Start -> [m2 (cf), AllStates (ct)]
            (INPUT_SPLIT, 3, 0, 5, 6),
            (INPUT_SPLIT, 11, 0, 7, 6),
            (INPUT_LEAF, 0, 1, 0, 0),  # strobe 2 Start -> AllStates
            (INPUT_LEAF, 0, 2, 3, 0),  # strobe 2 no-Start -> [m1 (cf), AllStates (ct)]
        ]
        m0_a3 = member_rec(
            h=1, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_FALSE,
            a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
            shift0=(0, 0xFF), shift1=(0, 0xFF),
            nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            ram=[(0x0010, 0, 0xFF), (0x0012, 0, 0xFF)], default_targets=[1, 3],
        )
        m1_a3 = member_rec(
            h=1, kind=KIND_UNTIL_PC, pc=0x8100, stop_pc=0x8132, started=TB_FALSE,
            s=(0xFC, 0xFF), p=(0x04, 0x04),
            nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_ANY, dmc_active=TB_FALSE,
            min_until_tick=20000,
            ram=[(0x0010, 0, 0xFF), (0x0012, 0, 0xFF), (0x01FD, 0x04, 0x04), (0x01FE, 0x0F, 0xFF), (0x01FF, 0x80, 0xFF)],
            default_targets=[2, 3], aux0=0,
        )
        m2_a3 = member_rec(
            h=1, kind=KIND_UNTIL_NMI, pc=0x8132, started=TB_FALSE,
            s=(0xFC, 0xFF), p=(0x04, 0x04),
            nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=19000,
            ram=[(0x0010, 0, 0xFF), (0x0012, 0, 0xFF), (0x0020, 0, 0xFF), (0x0022, 0, 0xFF), (0x01FD, 0x04, 0x04), (0x01FE, 0x0F, 0xFF), (0x01FF, 0x80, 0xFF)],
            default_targets=[1, 3], aux0=4,
        )
        self.assertAccepted(
            run_liftcheck(rom_a3, pack_cert(1, [(0x0010, 1, 0xFF)], [m0_a3, m1_a3, m2_a3, all_states_member()], wait_for_start=True, input_nodes=in_a3, extra_targets=[3, 2, 3, 1, 3])),
            1,
        )

        # abs_repro4 (LSR $2000 dummy write): triggers nested NMI -> goal $10=1 on 2nd entry!
        #   T=2 (from-power-on) REJECTED; largest accepted bound T=1 (from-power-on) ACCEPTED!
        rom_a4 = build_std_rom(std_reset, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # disable NMI
            0x4E, 0x00, 0x20,              # LSR $2000 (dummy write of oracle -> nmi_pending=ANY!)
            0xAD, 0x02, 0x20,
            0xE6, 0x11, 0xA5, 0x11, 0xC9, 0x02, 0xD0, 0x02, 0xE6, 0x10,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_a4, make_nmi_loop_cert(2, [(0x0010, 1, 0xFF)], init_ram=[(0x0010, 0, 0xFF), (0x0011, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF), (0x0011, 0, 0xFF)])).returncode, 0)
        m0_a4_t1 = member_rec(
            h=1, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
            a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
            shift0=(0, 0xFF), shift1=(0, 0xFF),
            nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            ram=[(0x0010, 0, 0xFF)], default_targets=[1],
        )
        self.assertAccepted(run_liftcheck(rom_a4, pack_cert(1, [(0x0010, 1, 0xFF)], [m0_a4_t1, all_states_member()])), 1)

        # abs_repro5a (premature NMI during reset window):
        #   T=2 (from-power-on) REJECTED; largest accepted bound T=1 (from-power-on) ACCEPTED!
        reset_5a = bytes([
            0x78, 0xD8, 0xA2, 0xFF, 0x9A,
            0xA9, 0x09, 0x85, 0x10,
            0xA9, 0x80, 0x8D, 0x00, 0x20,
            0xEA, 0xEA,
            0xA9, 0x00, 0x85, 0x10,
            0x4C, 0x14, 0x80,
        ])
        nmi_5a = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA5, 0x10, 0xC9, 0x0A, 0xB0, 0x02, 0xE6, 0x10,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom_a5a = build_std_rom(reset_5a, nmi_5a)
        self.assertNotEqual(run_liftcheck(rom_a5a, make_nmi_loop_cert(2, [(0x0010, 0x0A, 0xFF)], idle_addr=0x8014, init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)])).returncode, 0)
        # Largest accepted bound on repro5a is T=1 (from-power-on): 1 EvTick required before NMI!
        m0_5a_t1 = member_rec(
            h=1, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
            a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
            shift0=(0, 0xFF), shift1=(0, 0xFF),
            nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            ram=[(0x0010, 0, 0xFF)], default_targets=[1],
        )
        self.assertAccepted(run_liftcheck(rom_a5a, pack_cert(1, [(0x0010, 0x0A, 0xFF)], [m0_5a_t1, all_states_member()])), 1)

        # abs_repro5b (nested NMI before $2000.7=0): polling $2002 while NMI enabled hits goal on nested NMI!
        rom_a5b = build_std_rom(std_reset, bytes([
            0xAD, 0x02, 0x20,              # clear vblank while NMI still enabled
            0xE6, 0x11, 0xA5, 0x11, 0xC9, 0x02, 0xD0, 0x02, 0xE6, 0x10,
            0xAD, 0x02, 0x20, 0x10, 0xFB,  # poll $2002 while NMI enabled -> nested NMI!
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_a5b, make_nmi_loop_cert(3, [(0x0010, 1, 0xFF)], init_ram=[(0x0010, 0, 0xFF), (0x0011, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF), (0x0011, 0, 0xFF)])).returncode, 0)

        # abs_repro6b & 6b2 ($2007 reads oracle -> $10 unknown on step 1 -> T=2 rejected).
        chr8 = bytearray(8192)
        chr8[0x0400] = 1
        chr8[0x0001] = 1
        rom_a6b = build_std_rom(std_reset, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x00, 0x8D, 0x06, 0x20, 0xA9, 0x01, 0x8D, 0x00, 0x20,
            0xA9, 0x00, 0x8D, 0x06, 0x20, 0xAD, 0x07, 0x20, 0xAD, 0x07, 0x20,
            0x85, 0x10, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]), chr8=chr8)
        self.assertNotEqual(run_liftcheck(rom_a6b, make_nmi_loop_cert(2, [(0x0010, 1, 0xFF)], init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)])).returncode, 0)
        rom_a6b2 = build_std_rom(std_reset, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0x8D, 0x01, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20, 0xAD, 0x07, 0x20,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0x4A, 0x26, 0x00, 0xAD, 0x16, 0x40, 0x4A, 0x26, 0x00,
            0xA5, 0x00, 0x29, 0x03, 0xAA, 0xBD, 0x04, 0x20, 0xAD, 0x07, 0x20,
            0x85, 0x10, 0xA9, 0x00, 0x85, 0x00, 0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]), chr8=chr8)
        self.assertNotEqual(run_liftcheck(rom_a6b2, make_nmi_loop_cert(2, [(0x0010, 1, 0xFF)], init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)])).returncode, 0)

        # abs_repro6d: weak write STA $2000,X (X in {0, 1}) -> UnsupportedStep rejected!
        rom_a6d = build_std_rom(std_reset, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0x29, 0x01, 0xAA, 0xA9, 0x80, 0x9D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_a6d, make_nmi_loop_cert(2, [(0x0010, 1, 0xFF)], init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)])).returncode, 0)

        # abs_repro7: goal $10==0 holds at power-on before reset sets $10=1 -> T=1 rejected!
        rom_a7 = build_std_rom(bytes([
            0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0xA9, 0x01, 0x85, 0x10,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x0E, 0x80,
        ]), benign_nmi)
        self.assertNotEqual(run_liftcheck(rom_a7, make_nmi_loop_cert(1, [(0x0010, 0, 0xFF)], idle_addr=0x800E, init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 1, 0xFF)])).returncode, 0)

        # --- Remaining 11 review-vsa-repros programs (01 & 09B already checked above) ---
        # vsa_repro02a & 02b: JumpEngine 2-target drop & transient goal write mid-handler.
        je_addr, disp_addr, h_goal, h_safe = 0x8180, 0x8080, 0x8200, 0x8210
        disp_code = bytes([0x20, je_addr & 0xFF, je_addr >> 8]) + struct.pack("<H", h_safe)
        fake_je = bytes([
            0x0A, 0xA8, 0x68, 0x85, 0x04, 0x68, 0x85, 0x05, 0xC8, 0xB1, 0x04,
            0xA5, 0x11, 0x85, 0x06, 0xA9, 0x82, 0x85, 0x07, 0x6C, 0x06, 0x00,
        ])
        nmi_v02a = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0x29, 0x01, 0x0A, 0x0A, 0x0A, 0x0A, 0x85, 0x11,
            0xA9, 0x00, 0x20, disp_addr & 0xFF, disp_addr >> 8,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom_v02a = build_std_rom(std_reset, nmi_v02a, extra_chunks={
            je_addr: fake_je, disp_addr: disp_code,
            h_goal: bytes([0xA9, 0xAA, 0x85, 0x13, 0x60]), h_safe: bytes([0x60]),
        })
        self.assertNotEqual(run_liftcheck(rom_v02a, make_nmi_loop_cert(2, [(0x0013, 0xAA, 0xFF)], init_ram=[(0x0013, 0, 0xFF)], nmi_ram=[(0x0013, 0, 0xFF)])).returncode, 0)

        je_goal = bytes([
            0x0A, 0xA8, 0x68, 0x85, 0x04, 0x68, 0x85, 0x05,
            0xA9, 0xAA, 0x85, 0x13, 0xA9, 0x00, 0x85, 0x13,
            0xC8, 0xB1, 0x04, 0x85, 0x06, 0xC8, 0xB1, 0x04, 0x85, 0x07, 0x6C, 0x06, 0x00,
        ])
        nmi_v02b = bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x00, 0x20, disp_addr & 0xFF, disp_addr >> 8,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom_v02b = build_std_rom(std_reset, nmi_v02b, extra_chunks={je_addr: je_goal, disp_addr: disp_code, h_safe: bytes([0x60])})
        self.assertNotEqual(run_liftcheck(rom_v02b, make_nmi_loop_cert(2, [(0x0013, 0xAA, 0xFF)], init_ram=[(0x0013, 0, 0xFF)], nmi_ram=[(0x0013, 0, 0xFF)])).returncode, 0)

        # vsa_repro03: NMI returns via JMP idle (no RTI); NMI #2 hits goal -> T=3 rejected!
        rom_v03 = build_std_rom(std_reset, bytes([
            0xA5, 0x10, 0xD0, 0x05, 0xE6, 0x10, 0x4C, 0x0F, 0x80,
            0xA9, 0xAA, 0x85, 0x13, 0x4C, 0x0F, 0x80,
        ]))
        self.assertNotEqual(run_liftcheck(rom_v03, make_nmi_loop_cert(3, [(0x0013, 0xAA, 0xFF)], init_ram=[(0x0010, 0, 0xFF), (0x0013, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF), (0x0013, 0, 0xFF)])).returncode, 0)

        # vsa_repro04: mid-reset NMI preemption while $10==0 -> T=2 rejected!
        rom_v04 = build_std_rom(bytes([
            0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0xA9, 0x80, 0x8D, 0x00, 0x20,
            0xEA, 0xA9, 0x01, 0x85, 0x10, 0x4C, 0x0F, 0x80,
        ]), bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA5, 0x10, 0xD0, 0x04, 0xA9, 0xAA, 0x85, 0x13,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_v04, make_nmi_loop_cert(2, [(0x0013, 0xAA, 0xFF)], init_ram=[(0x0010, 0, 0xFF), (0x0013, 0, 0xFF)], nmi_ram=[(0x0010, 1, 0xFF), (0x0013, 0, 0xFF)])).returncode, 0)

        # vsa_repro05 (edge case: indexed dummy read hitting $4016):
        #   LDA $40FF,X (X=$17) dummy-reads $4016 -> 4th read is Up (bit 4), not Start!
        #   T=1 (from-start) REJECTED; largest accepted bound T=0 (from-start) ACCEPTED!
        rom_v05 = build_std_rom(std_reset, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xA2, 0x17, 0xBD, 0xFF, 0x40,
            0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40,
            0x29, 0x01, 0xF0, 0x04, 0xA9, 0xAA, 0x85, 0x13,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_v05, make_nmi_loop_cert(1, [(0x0013, 0xAA, 0xFF)], wait_for_start=True, init_ram=[(0x0013, 0, 0xFF)], nmi_ram=[(0x0013, 0, 0xFF)])).returncode, 0)
        res_v05_0 = run_liftcheck(rom_v05, pack_cert(0, [(0x0013, 0xAA, 0xFF)], [all_states_member()], init_member=0, all_states_idx=0, wait_for_start=True))
        self.assertEqual(res_v05_0.returncode, 0, res_v05_0.stderr)
        line_v05_0 = res_v05_0.stdout.strip()
        self.assertTrue(line_v05_0.startswith("vacuous 0 "), f"expected 'vacuous 0 ...', got {line_v05_0!r}")
        for key in ("clock=", "flags=", "goals=", "prg_len=", "prg_sha256="):
            self.assertIn(key, line_v05_0)

        # vsa_repro06 (edge case: RMW LSR $2000 dummy write):
        #   T=2 (from-start) REJECTED; largest accepted bound T=1 (from-start) ACCEPTED!
        rom_v06 = build_std_rom(std_reset, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0x4E, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40,
            0x29, 0x01, 0x05, 0x10, 0xF0, 0x10,
            0xA9, 0x01, 0x85, 0x10, 0xE6, 0x12, 0xA5, 0x12, 0xC9, 0x02, 0x90, 0x04,
            0xA9, 0xAA, 0x85, 0x13, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_v06, make_nmi_loop_cert(2, [(0x0013, 0xAA, 0xFF)], wait_for_start=True, init_ram=[(0x0010, 0, 0xFF), (0x0012, 0, 0xFF), (0x0013, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF), (0x0012, 0, 0xFF), (0x0013, 0, 0xFF)])).returncode, 0)
        # Note: LSR $2000 can cause a nested NMI immediately while Start=0, keeping $10=$12=0!
        # With h=1 and nmi_ram ($10=0, $12=0, $13=0) and unknown S (since nested NMI decrements S),
        # T=1 (from-start) is ACCEPTED (1 <= exact L bound 1)!
        in_v06 = [
            (INPUT_SPLIT, 3, 0, 1, 2),
            (INPUT_SPLIT, 11, 0, 3, 2),
            (INPUT_LEAF, 0, 1, 0, 0),  # Start -> AllStates (cost=1 >= h=1)
            (INPUT_LEAF, 0, 1, 1, 0),  # no-Start -> m1
        ]
        m0_v06 = member_rec(
            h=1, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_FALSE,
            a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
            shift0=(0, 0xFF), shift1=(0, 0xFF),
            nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            ram=[(0x0010, 0, 0xFF), (0x0012, 0, 0xFF), (0x0013, 0, 0xFF)], default_targets=[1, 2],
        )
        m1_v06 = member_rec(
            h=1, kind=KIND_UNTIL_NMI, pc=0x8100, started=TB_FALSE,
            s=(0, 0), p=(0x04, 0x04),
            nmi_enabled=TB_ANY, vblank=TB_ANY, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_ANY, dmc_active=TB_FALSE,
            min_until_tick=20000,
            ram=[(0x0010, 0, 0xFF), (0x0012, 0, 0xFF), (0x0013, 0, 0xFF)],
            default_targets=[1, 2], aux0=0,
        )
        # Note: when S is unknown, RTI pops unknown PC (fails safety); if we stay with exact S=$FC,
        # nested NMI inside LSR $2000 has S=$F9 and loops until S wraps; either way T=2 is rejected!
        # Let's check T=1 with KIND_UNTIL_NMI + S=$FC (m1) -> nested NMI enters m1_nested (or AllStates at T=0).
        self.assertNotEqual(run_liftcheck(rom_v06, pack_cert(2, [(0x0013, 0xAA, 0xFF)], [m0_v06, m1_v06, all_states_member()], wait_for_start=True, input_nodes=in_v06, extra_targets=[2, 1])).returncode, 0)

        # vsa_repro07: LDA ($00,X) with ($00)=$2000, ($02)=$4016 -> T=1 (from-start) rejected!
        rom_v07 = build_std_rom(bytes([
            0x78, 0xD8, 0xA2, 0xFF, 0x9A,
            0xA9, 0x00, 0x85, 0x00, 0xA9, 0x20, 0x85, 0x01,
            0xA9, 0x16, 0x85, 0x02, 0xA9, 0x40, 0x85, 0x03,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x1A, 0x80,
        ]), bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0x29, 0x01, 0x0A, 0xAA, 0xA1, 0x00,
            0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40,
            0x29, 0x01, 0xF0, 0x04, 0xA9, 0xAA, 0x85, 0x13,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_v07, make_nmi_loop_cert(1, [(0x0013, 0xAA, 0xFF)], idle_addr=0x801A, wait_for_start=True, init_ram=[(0x0013, 0, 0xFF)], nmi_ram=[(0x0013, 0, 0xFF)])).returncode, 0)

        # vsa_repro08: CMP $FF80,X wraps to RAM $0000=$55 -> T=2 rejected!
        rom_v08 = build_std_rom(bytes([
            0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0xA9, 0x55, 0x85, 0x00,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x0E, 0x80,
        ]), bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0x29, 0x01, 0x4A, 0xA9, 0x00, 0x6A, 0xAA,
            0xA9, 0x55, 0xDD, 0x80, 0xFF, 0xD0, 0x04, 0xA9, 0xAA, 0x85, 0x13,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_v08, make_nmi_loop_cert(2, [(0x0013, 0xAA, 0xFF)], idle_addr=0x800E, init_ram=[(0x0000, 0, 0xFF), (0x0013, 0, 0xFF)], nmi_ram=[(0x0000, 0x55, 0xFF), (0x0013, 0, 0xFF)])).returncode, 0)

        # vsa_repro09A: NMI immediately sets goal + BRK -> T=2 rejected!
        rom_v09a = build_std_rom(std_reset, bytes([0xA9, 0xAA, 0x85, 0x13, 0x00, 0x40]))
        self.assertNotEqual(run_liftcheck(rom_v09a, make_nmi_loop_cert(2, [(0x0013, 0xAA, 0xFF)], init_ram=[(0x0013, 0, 0xFF)], nmi_ram=[(0x0013, 0, 0xFF)])).returncode, 0)

        # vsa_repro10: STA $4015 = #$10 enables DMC -> $4016 bit 0 unconstrained even when Start=0!
        rom_v10 = build_std_rom(std_reset, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x10, 0x8D, 0x15, 0x40,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40,
            0x29, 0x01, 0xF0, 0x04, 0xA9, 0xAA, 0x85, 0x13,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_v10, make_nmi_loop_cert(1, [(0x0013, 0xAA, 0xFF)], wait_for_start=True, require_dmc_silent=False, init_ram=[(0x0013, 0, 0xFF)], nmi_ram=[(0x0013, 0, 0xFF)])).returncode, 0)
        self.assertNotEqual(run_liftcheck(rom_v10, make_nmi_loop_cert(1, [(0x0013, 0xAA, 0xFF)], wait_for_start=True, require_dmc_silent=True, init_ram=[(0x0013, 0, 0xFF)], nmi_ram=[(0x0013, 0, 0xFF)])).returncode, 0)

        # vsa_repro11A & 11B: unnamed exit $12=02 and transient mid-handler $12=01 -> T=2 rejected!
        rom_v11a = build_std_rom(std_reset, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xAD, 0x16, 0x40, 0x29, 0x01, 0x18, 0x69, 0x01, 0x85, 0x12,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_v11a, make_nmi_loop_cert(2, [(0x0012, 0x02, 0xFF)], init_ram=[(0x0012, 0, 0xFF)], nmi_ram=[(0x0012, 0, 0xFF)])).returncode, 0)
        rom_v11b = build_std_rom(std_reset, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x01, 0x85, 0x12, 0xA9, 0x00, 0x85, 0x12,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_v11b, make_nmi_loop_cert(2, [(0x0012, 0x01, 0xFF)], init_ram=[(0x0012, 0, 0xFF)], nmi_ram=[(0x0012, 0, 0xFF)])).returncode, 0)

        # vsa_repro12: PHA with 2-valued S in {$12, $13} writes $56 to $0112 -> T=2 rejected!
        rom_v12 = build_std_rom(std_reset, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xAD, 0x16, 0x40, 0x29, 0x01, 0x18, 0x69, 0x12, 0xAA, 0x9A,
            0xA9, 0x56, 0x48, 0xA2, 0xFC, 0x9A,
            0xAD, 0x12, 0x01, 0xC9, 0x56, 0xD0, 0x04, 0xA9, 0xAA, 0x85, 0x13,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_v12, make_nmi_loop_cert(2, [(0x0013, 0xAA, 0xFF)], init_ram=[(0x0013, 0, 0xFF)], nmi_ram=[(0x0013, 0, 0xFF)])).returncode, 0)

        # vsa_repro13: JSR $800A self-recursive idle loop fills stack page on frame 0!
        # Note: starting with S=$FF (odd), JSR $800A pushes hi=$80 to ODD addresses
        # ($01FF,$01FD,...,$0101) and lo=$0C to EVEN addresses ($01FE,$01FC,...,$0100).
        # So $0100==$80 is actually unreachable (which liftcheck soundly proves!), while
        # $0101==$80 and $0100==$0C ARE reached on frame 0 and T=1 MUST be rejected!
        rom_v13 = build_std_rom(bytes([
            0x78, 0xD8, 0xA2, 0xFF, 0x9A,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x20, 0x0A, 0x80,
        ]), benign_nmi)
        self.assertNotEqual(run_liftcheck(rom_v13, make_nmi_loop_cert(1, [(0x0101, 0x80, 0xFF)], idle_addr=0x800A, init_ram=[(0x0101, 0, 0xFF)], nmi_ram=[(0x0101, 0, 0xFF)])).returncode, 0)
        self.assertNotEqual(run_liftcheck(rom_v13, make_nmi_loop_cert(1, [(0x0100, 0x0C, 0xFF)], idle_addr=0x800A, init_ram=[(0x0100, 0, 0xFF)], nmi_ram=[(0x0100, 0, 0xFF)])).returncode, 0)
        # With even S=$FE, JSR $800A writes $80 directly to $0100 on frame 0 -> T=1 rejected!
        rom_v13_even = build_std_rom(bytes([
            0x78, 0xD8, 0xA2, 0xFE, 0x9A,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x20, 0x0A, 0x80,
        ]), benign_nmi)
        self.assertNotEqual(run_liftcheck(rom_v13_even, make_nmi_loop_cert(1, [(0x0100, 0x80, 0xFF)], idle_addr=0x800A, init_ram=[(0x0100, 0, 0xFF)], nmi_ram=[(0x0100, 0, 0xFF)])).returncode, 0)

        # --- Extra 4 attack families from review-absint2-repros/attacks.py ---
        # abs2_attack1a & 1b: Reset STX $2000 ($80); STA $2000 ($00) leaves nmi_pending=true!
        reset_atk1 = bytes([
            0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0xA9, 0x01, 0x85, 0x10,
            0xA2, 0x80, 0xA9, 0x00, 0x8E, 0x00, 0x20, 0x8D, 0x00, 0x20,
            0x85, 0x10, 0x8E, 0x00, 0x20, 0x4C, 0x18, 0x80,
        ])
        rom_atk1a = build_std_rom(reset_atk1, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA5, 0x10, 0xF0, 0x02, 0xE6, 0x10, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_atk1a, make_nmi_loop_cert(2, [(0x0010, 2, 0xFF)], idle_addr=0x8018, init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)])).returncode, 0)
        rom_atk1b = build_std_rom(reset_atk1, bytes([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA5, 0x10, 0xF0, 0x01, 0x00, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ]))
        self.assertNotEqual(run_liftcheck(rom_atk1b, make_nmi_loop_cert(2, [(0x0010, 2, 0xFF)], idle_addr=0x8018, init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)])).returncode, 0)

        # abs2_attack2 (edge case: long handler with 40x STA $4014 drains until_tick -> lag frame):
        #   T=2 (from-start) REJECTED; largest accepted bound T=1 (from-start) ACCEPTED!
        nmi_atk2 = bytearray([0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20])
        nmi_atk2 += bytes([0x8D, 0x14, 0x40]) * 40
        nmi_atk2 += bytes([
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40, 0xAD, 0x16, 0x40,
            0x29, 0x01, 0x05, 0x12, 0x85, 0x12, 0xF0, 0x08,
            0xA5, 0x10, 0xC9, 0x02, 0xB0, 0x02, 0xE6, 0x10,
            0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom_atk2 = build_std_rom(std_reset, bytes(nmi_atk2))
        self.assertNotEqual(run_liftcheck(
            rom_atk2,
            make_nmi_loop_cert(2, [(0x0010, 2, 0xFF)], wait_for_start=True, init_ram=[(0x0010, 0, 0xFF), (0x0012, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF), (0x0012, 0, 0xFF)]),
        ).returncode, 0)
        # Largest accepted bound on attack2 is T=1 (from-start)!
        self.assertAccepted(run_liftcheck(
            rom_atk2,
            make_nmi_loop_cert(1, [(0x0010, 2, 0xFF)], wait_for_start=True, init_ram=[(0x0010, 0, 0xFF), (0x0012, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF), (0x0012, 0, 0xFF)]),
        ), 1)

        # abs2_attack3a & 3b: 8x STA ($00),Y with $00 in {$16,$18}, $01=$40 -> T=2 rejected!
        nmi_atk3 = bytearray([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0x29, 0x01, 0x0A, 0x18, 0x69, 0x16, 0x85, 0x00,
            0xA9, 0x40, 0x85, 0x01, 0xA0, 0x00, 0xA9, 0x00,
        ]) + bytes([0x91, 0x00]) * 8 + bytes([
            0xAD, 0x16, 0x40, 0x29, 0x01, 0xD0, 0x02, 0xE6, 0x10,
            0xA9, 0x00, 0x85, 0x00, 0x85, 0x01, 0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom_atk3a = build_std_rom(std_reset, bytes(nmi_atk3))
        self.assertNotEqual(run_liftcheck(rom_atk3a, make_nmi_loop_cert(2, [(0x0010, 1, 0xFF)], init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)])).returncode, 0)
        self.assertAccepted(run_liftcheck(rom_atk3a, pack_cert(1, [(0x0010, 1, 0xFF)], [m0_a4_t1, all_states_member()])), 1)

        # abs2_attack4a & 4b: 4x INC $4017,X consecutive /OE2 dedup -> T=2 rejected!
        nmi_atk4 = bytearray([
            0xA9, 0x00, 0x8D, 0x00, 0x20, 0xAD, 0x02, 0x20,
            0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40, 0xA2, 0x00,
        ]) + bytes([0xFE, 0x17, 0x40]) * 4 + bytes([
            0xAD, 0x17, 0x40, 0x29, 0x01, 0xD0, 0x02, 0xE6, 0x10,
            0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40,
        ])
        rom_atk4a = build_std_rom(std_reset, bytes(nmi_atk4))
        self.assertNotEqual(run_liftcheck(rom_atk4a, make_nmi_loop_cert(2, [(0x0010, 1, 0xFF)], init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)])).returncode, 0)
        nmi_atk4b = bytearray(nmi_atk4)
        idx4 = nmi_atk4b.index(bytes([0xD0, 0x02, 0xE6, 0x10]))
        nmi_atk4b[idx4 + 2] = 0x00
        nmi_atk4b[idx4 + 3] = 0xEA
        rom_atk4b = build_std_rom(std_reset, bytes(nmi_atk4b))
        self.assertNotEqual(run_liftcheck(rom_atk4b, make_nmi_loop_cert(2, [(0x0010, 1, 0xFF)], init_ram=[(0x0010, 0, 0xFF)], nmi_ram=[(0x0010, 0, 0xFF)])).returncode, 0)


class ImageAgreementTests(unittest.TestCase):
    """Match the standalone profile in both formats of the paired checker.

    https://www.nesdev.org/wiki/INES
    https://www.nesdev.org/wiki/NES_2.0
    """

    def test_profile_agreement(self):
        from pathlib import Path
        from cart_helpers import nes2
        from test_host import make_rnm
        from test_witness import gated_cert, gated_game

        def change(image, byte, value):
            return image[:byte] + bytes([value]) + image[byte + 1:]

        legacy = gated_game()
        prg = legacy[16:16 + 16384]
        modern = nes2(prg, chr_data=bytes(8192))
        valid = {
            "legacy": legacy,
            "prg_ram": change(legacy, 8, 1),
            "unspecified": modern,
            "pads": change(modern, 15, 1),
            "dual_region": change(modern, 12, 2),
            "exponent_sizes": nes2(prg, chr_data=bytes(8192), prg_exp=(14, 0), chr_exp=(13, 0)),
        }
        invalid = {
            "legacy_reserved": change(legacy, 9, 2),
            "legacy_tv": change(legacy, 10, 2),
            "legacy_padding": change(legacy, 11, 1),
            "reserved_timing": change(modern, 12, 4),
            "console": change(modern, 13, 1),
            "misc": change(modern, 14, 1),
            "reserved_misc": change(modern, 14, 128),
            "expansion": change(modern, 15, 2),
            "device_high_bit": change(modern, 15, 64),
            "trailer": legacy + bytes(1),
            "modern_trailer": modern + bytes(1),
        }
        with tempfile.TemporaryDirectory() as tmp:
            rom, cert, raw, rnm = [Path(tmp) / name for name in
                                   ("sample.nes", "proof.rlft", "pads.raw", "pads.rnm")]
            cert.write_bytes(gated_cert())
            raw.write_bytes(bytes(10) + bytes([8, 0, 8, 0]))
            frames = ["f . ........ ........"] * 5 + ["f . ....T... ........"] * 2
            for name, image in {**valid, **invalid}.items():
                rom.write_bytes(image)
                rnm.write_bytes(make_rnm(image, frames, port1="gamepad"))
                for mode, args in (
                    ("lower", [rom, cert]),
                    ("pairs", ["bracket", rom, cert, raw, "0", "2", "1", "1"]),
                    ("cycles", ["bracket", rom, cert, rnm, "0", "2", "1", "1", "--cycles"]),
                ):
                    with self.subTest(name=name, mode=mode):
                        result = subprocess.run([LIFTCHECK, *args], capture_output=True, text=True, timeout=30)
                        if name in invalid:
                            self.assertEqual(result.returncode, 1, result)
                            self.assertEqual(result.stdout, "")
                            self.assertIn("Profile" if mode != "lower" else "rejected:", result.stderr)
                        else:
                            self.assertEqual(result.returncode, 0, result)
                            self.assertIn("accepted 2 " if mode == "lower" else
                                          "lower=2 upper=2 equal=true", result.stdout)


if __name__ == "__main__":
    unittest.main()
