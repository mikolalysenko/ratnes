"""Tests for RLFT v2 affine potentials (`crates/lift` and `tools/liftcheck`).

Covers:
1. The scaling toy ROM (16-bit unsigned position `$00:$01`, speed `$02` in `0..=4`
   accelerating/decelerating by 1 per frame according to Right on controller 0,
   goal `$03 == 1` once `pos >= P`), verified accepted with exact optimal bound
   `T = ceil((P + 6) / 4)` at **constant size (8 members, 840 bytes)** across
   three orders of magnitude: `P = 40, 400, 4000, 40000`.
2. Alternative 16-bit addition idiom (`LDA $00; ADC $02; STA $00; LDA $01; ADC #$00; STA $01`).
3. `wait_for_start = true` (`clock=from-start`) variant of the toy ROM.
4. 8-bit countdown timer (`POT_DOWN`) with `DEC`/`BNE` and 16-bit subtraction (`SBC`).
5. Adversarial mutations (claiming `T + 1`, lying about `pot_limit`, lying about
   `pot_div`, lying about `w_max`, wraparound near `P = 65535`, untracked write
   clobbering `pos_hi`, non-zero reserved bytes, bad `PotRec` fields) all rejected.
"""
import math
import os
import struct
import subprocess
import tempfile
import unittest

from tests import harness
from tests.test_liftcheck import (
    INPUT_LEAF,
    INPUT_SPLIT,
    KIND_SPLIT,
    KIND_UNTIL_NMI,
    KIND_ZERO,
    LIFTCHECK,
    NO_INPUT_TREE,
    TB_ANY,
    TB_FALSE,
    TB_TRUE,
    all_states_member,
    build_pad0_bit_dag,
    make_rom,
    member_rec,
    run_liftcheck,
)

POT_CONST = 0
POT_UP = 1
POT_DOWN = 2
WORD_8BIT = 0xFFFF


def pot_const():
    return (POT_CONST, 0, 0, 0, 0, 0, 0)


def pot_up(w_lo, w_hi, w_min, w_max, pot_limit, pot_div):
    return (POT_UP, pot_div, w_lo, w_hi, w_min, w_max, pot_limit)


def pot_down(w_lo, w_hi, w_min, w_max, pot_limit, pot_div):
    return (POT_DOWN, pot_div, w_lo, w_hi, w_min, w_max, pot_limit)


def pack_cert_v2(
    bound_t,
    goals,
    members,
    pots,
    init_member=0,
    all_states_idx=None,
    wait_for_start=False,
    require_dmc_silent=False,
    max_nodes=4096,
    input_nodes=(),
    extra_targets=(),
    prg_len=16384,
):
    """Serializes an RLFT v2 binary certificate (docs/semantics-lift.md)."""
    assert len(members) == len(pots)
    if all_states_idx is None:
        all_states_idx = len(members) - 1
    ram_table = []
    target_table = list(extra_targets)
    packed_members = bytearray()
    for m in members:
        ram_start = len(ram_table)
        ram_table.extend(m["ram"])
        ram_len = len(m["ram"])
        if m["kind"] in (KIND_UNTIL_NMI, 2, 3):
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
        2,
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
    packed_pots = b"".join(
        struct.pack("<BBHHHHHI", d, 0, div, w_lo, w_hi, w_min, w_max, lim)
        for (d, div, w_lo, w_hi, w_min, w_max, lim) in pots
    )
    return (
        header
        + packed_goals
        + bytes(packed_members)
        + packed_ram
        + packed_inputs
        + packed_targets
        + packed_pots
    )


def make_toy_rom(P, v=4, adc_hi_idiom=False, clobber_hi=False):
    """Builds the Round 6 scaling toy NROM image for target position P and speed cap v."""
    p_lo = P & 0xFF
    p_hi = (P >> 8) & 0xFF
    reset = bytes([
        0x78,                    # $8000: SEI
        0xA2, 0xFF,              # $8001: LDX #$FF
        0x9A,                    # $8003: TXS
        0xA9, 0x80,              # $8004: LDA #$80
        0x8D, 0x00, 0x20,        # $8006: STA $2000
        0x4C, 0x09, 0x80,        # $8009: JMP $8009
    ])
    nmi = bytearray([
        0xA9, 0x01,              # $8040: LDA #$01
        0x8D, 0x16, 0x40,        # $8042: STA $4016
        0xA9, 0x00,              # $8045: LDA #$00
        0x8D, 0x16, 0x40,        # $8047: STA $4016
        0xA2, 0x08,              # $804A: LDX #$08
        0xAD, 0x16, 0x40,        # $804C: LDA $4016
        0xCA,                    # $804F: DEX
        0xD0, 0xFA,              # $8050: BNE $804C
        0x29, 0x01,              # $8052: AND #$01 (Right = pad0 bit 7)
        0xF0, 0x0B,              # $8054: BEQ $8061 (not_right)
        # right_held @ $8056:
        0xA5, 0x02,              # $8056: LDA $02
        0xC9, v,                 # $8058: CMP #v
        0xB0, 0x0B,              # $805A: BCS $8067 (add_pos)
        0xE6, 0x02,              # $805C: INC $02
        0x4C, 0x67, 0x80,        # $805E: JMP $8067
        # not_right @ $8061:
        0xA5, 0x02,              # $8061: LDA $02
        0xF0, 0x02,              # $8063: BEQ $8067 (add_pos)
        0xC6, 0x02,              # $8065: DEC $02
        # add_pos @ $8067:
        0x18,                    # $8067: CLC
        0xA5, 0x00,              # $8068: LDA $00
        0x65, 0x02,              # $806A: ADC $02
        0x85, 0x00,              # $806C: STA $00
    ])
    if adc_hi_idiom:
        nmi += bytes([
            0xA5, 0x01,          # LDA $01
            0x69, 0x00,          # ADC #$00
            0x85, 0x01,          # STA $01
        ])
    else:
        nmi += bytes([
            0x90, 0x02,          # BCC check_goal
            0xE6, 0x01,          # INC $01
        ])
    if clobber_hi:
        # Adversarial ROM: unconditionally sets pos_hi = $FF!
        nmi += bytes([
            0xA9, 0xFF,          # LDA #$FF
            0x85, 0x01,          # STA $01
        ])
    nmi += bytes([
        0xA5, 0x01,              # LDA $01
        0xC9, p_hi,              # CMP #P_hi
        0x90, 0x0C,              # BCC done
        0xD0, 0x06,              # BNE hit_goal
        0xA5, 0x00,              # LDA $00
        0xC9, p_lo,              # CMP #P_lo
        0x90, 0x04,              # BCC done
        # hit_goal:
        0xA9, 0x01,              # LDA #$01
        0x85, 0x03,              # STA $03
        # done:
        0x40,                    # RTI
    ])
    return make_rom(reset, bytes(nmi))


def build_toy_v2_cert(P, bound_override=None, limit_delta=0, div_override=4, wmax_delta=0):
    """Builds the 8-member constant-size RLFT v2 certificate for the toy ROM (v=4)."""
    assert 10 <= P <= 65529
    t_exact = 1 + (P + 5) // 4  # == ceil((P + 6) / 4)
    bound_t = t_exact if bound_override is None else bound_override
    d = div_override

    def nmi_m(h, spd, targets):
        return member_rec(
            h=h,
            kind=KIND_UNTIL_NMI,
            pc=0x8040,
            started=TB_TRUE,
            s=(0xFC, 0xFF),
            p=(0xA4, 0xFF),
            nmi_enabled=TB_TRUE,
            vblank=TB_ANY,
            nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE,
            strobe=TB_FALSE,
            dmc_active=TB_FALSE,
            min_until_tick=20000,
            ram=[
                (0x0002, spd, 0xFF),
                (0x0003, 0x00, 0xFF),
                (0x01FD, 0xA4, 0xFF),
                (0x01FE, 0x09, 0xFF),
                (0x01FF, 0x80, 0xFF),
            ],
            default_targets=targets,
        )

    members = [
        # 0: power_on
        member_rec(
            h=bound_t,
            kind=KIND_UNTIL_NMI,
            pc=0x8000,
            started=TB_TRUE,
            a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
            nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=0,
            ram=[(0, 0, 0xFF), (1, 0, 0xFF), (2, 0, 0xFF), (3, 0, 0xFF)],
            default_targets=[1],
        ),
        nmi_m(0, 0, [1, 3]),        # 1: speed=0, [0, P-4]
        nmi_m(1, 0, [2, 7]),        # 2: speed=0, [P-3, P-2], const h=1
        nmi_m(0, 1, [1, 2, 4]),     # 3: speed=1, [0, P-3]
        nmi_m(0, 2, [3, 5, 7]),     # 4: speed=2, [0, P-1]
        nmi_m(0, 3, [4, 6]),        # 5: speed=3, [0, P-1]
        nmi_m(0, 4, [5, 6]),        # 6: speed=4, [0, P-1]
        all_states_member(),        # 7: AllStates
    ]
    pots = [
        pot_const(),
        pot_up(0, 1, 0, P - 4 + wmax_delta, P + 5 + limit_delta, d),
        pot_up(0, 1, P - 3, P - 2, 0, 1),
        pot_up(0, 1, 0, P - 3, P + 2 + limit_delta, d),
        pot_up(0, 1, 0, P - 1, P + limit_delta, d),
        pot_up(0, 1, 0, P - 1, P - 1 + limit_delta, d),
        pot_up(0, 1, 0, P - 1, P - 1 + limit_delta, d),
        pot_const(),
    ]
    goals = [(0x0003, 0x01, 0xFF)]
    return pack_cert_v2(bound_t, goals, members, pots), bound_t


def make_countdown_rom(N):
    """8-bit countdown timer: sets $00 = N on reset; each NMI decrements $00, sets $01 = 1 at 0."""
    reset = bytes([
        0x78,                    # $8000: SEI
        0xA2, 0xFF,              # $8001: LDX #$FF
        0x9A,                    # $8003: TXS
        0xA9, N,                 # $8004: LDA #N
        0x85, 0x00,              # $8006: STA $00
        0xA9, 0x80,              # $8008: LDA #$80
        0x8D, 0x00, 0x20,        # $800A: STA $2000
        0x4C, 0x0D, 0x80,        # $800D: JMP $800D
    ])
    nmi = bytes([
        0xC6, 0x00,              # $8040: DEC $00
        0xD0, 0x04,              # $8042: BNE done
        0xA9, 0x01,              # $8044: LDA #$01
        0x85, 0x01,              # $8046: STA $01
        0x40,                    # $8048: RTI
    ])
    return make_rom(reset, nmi)


class LiftCheckPotTests(unittest.TestCase):
    def assertAccepted(self, res, bound):
        self.assertEqual(res.returncode, 0, res.stderr)
        line = res.stdout.strip()
        self.assertTrue(
            line.startswith(f"accepted {bound} "),
            f"expected 'accepted {bound} ...', got {line!r}",
        )

    def assertRejected(self, res):
        self.assertEqual(res.returncode, 1, f"expected exit 1, got {res.returncode} (stdout={res.stdout!r}, stderr={res.stderr!r})")
        self.assertEqual(res.stdout, "", f"expected empty stdout on rejection, got {res.stdout!r}")
        self.assertTrue(
            res.stderr.startswith("rejected:"),
            f"expected stderr starting with 'rejected:', got {res.stderr!r}",
        )

    def test_toy_constant_size_across_orders_of_magnitude(self):
        sizes = []
        for P in (40, 400, 4000, 40000):
            expected_t = math.ceil((P + 6) / 4)
            rom = make_toy_rom(P, v=4)
            cert, bound_t = build_toy_v2_cert(P)
            self.assertEqual(bound_t, expected_t)
            sizes.append(len(cert))
            res = run_liftcheck(rom, cert, extra_args=["--expect-bound", str(expected_t)])
            self.assertAccepted(res, expected_t)
        # Certificate byte size is strictly identical across P = 40 .. 40,000!
        self.assertEqual(len(set(sizes)), 1, f"expected constant cert size, got {sizes}")
        self.assertEqual(sizes[0], 840)

    def test_toy_adc_hi_idiom_accepted(self):
        for P in (40, 4000):
            expected_t = math.ceil((P + 6) / 4)
            rom = make_toy_rom(P, v=4, adc_hi_idiom=True)
            cert, _ = build_toy_v2_cert(P)
            res = run_liftcheck(rom, cert)
            self.assertAccepted(res, expected_t)

    def test_countdown_pot_down_constant_size(self):
        sizes = []
        for N in (10, 200):
            rom = make_countdown_rom(N)
            members = [
                member_rec(
                    h=N, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
                    a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
                    nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
                    nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                    min_until_tick=0, ram=[(0, 0, 0xFF), (1, 0, 0xFF)],
                    default_targets=[1],
                ),
                member_rec(
                    h=0, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
                    s=(0xFC, 0xFF), p=(0xA4, 0xFF),
                    nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
                    nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                    min_until_tick=20000,
                    ram=[
                        (0x0001, 0x00, 0xFF),
                        (0x01FD, 0xA4, 0xFF),
                        (0x01FE, 0x0D, 0xFF),
                        (0x01FF, 0x80, 0xFF),
                    ],
                    default_targets=[1],
                ),
                all_states_member(),
            ]
            # At NMI entry with $00 = w in [1, N], h(w) = w - 1 ticks remaining!
            pots = [
                pot_const(),
                pot_down(0, WORD_8BIT, 1, N, 1, 1),
                pot_const(),
            ]
            cert = pack_cert_v2(N, [(0x0001, 0x01, 0xFF)], members, pots)
            sizes.append(len(cert))
            res = run_liftcheck(rom, cert)
            self.assertAccepted(res, N)
            # Claiming N + 1 must be rejected!
            bad_members = list(members)
            bad_members[0] = dict(members[0], h=N + 1)
            bad_cert = pack_cert_v2(N + 1, [(0x0001, 0x01, 0xFF)], bad_members, pots)
            res_bad = run_liftcheck(rom, bad_cert)
            self.assertRejected(res_bad)
        self.assertEqual(sizes[0], sizes[1])

    def test_v2_adversarial_mutations_rejected(self):
        P = 400
        exact_t = math.ceil((P + 6) / 4)
        rom = make_toy_rom(P, v=4)

        # 1. Claiming T + 1 (raise init bound & member 0 h by 1).
        cert_t1, _ = build_toy_v2_cert(P, bound_override=exact_t + 1)
        self.assertRejected(run_liftcheck(rom, cert_t1))

        # 2. Lying about pot_limit (+4 on every POT_UP member -> raises h by 1).
        cert_lim, _ = build_toy_v2_cert(P, bound_override=exact_t + 1, limit_delta=4)
        self.assertRejected(run_liftcheck(rom, cert_lim))

        # 3. Lying about pot_div (div=3 instead of 4).
        cert_div, _ = build_toy_v2_cert(P, bound_override=1 + (P + 5) // 3, div_override=3)
        self.assertRejected(run_liftcheck(rom, cert_div))

        # 4. Lying about w_max on m1 (extending above P-4 without covering gap).
        cert_wm, _ = build_toy_v2_cert(P, wmax_delta=5)
        self.assertRejected(run_liftcheck(rom, cert_wm))

        # 5. Adversarial ROM that clobbers pos_hi with $FF (breaks WordTrack).
        bad_rom = make_toy_rom(P, v=4, clobber_hi=True)
        good_cert, _ = build_toy_v2_cert(P)
        self.assertRejected(run_liftcheck(bad_rom, good_cert))

        # 6. Wraparound attempt near P = 65535 (pos + 4 overflows 16-bit!).
        wrap_rom = make_toy_rom(65535, v=4)
        # Attempt to set w_max = 65534 on speed=4: 65534 + 4 overflows 65535 -> WS_LOST -> rejected!
        wrap_cert, _ = build_toy_v2_cert(65529)
        # Even patching P in ROM to 65535 while keeping cert for 65529 or trying w_max=65534:
        # Build explicit cert targeting P=65535 with w_max=65534 on speed=4.
        members = [
            member_rec(
                h=16385, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
                a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
                nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=0, ram=[(0, 0, 0xFF), (1, 0, 0xFF), (2, 0, 0xFF), (3, 0, 0xFF)],
                default_targets=[1],
            ),
            member_rec(
                h=0, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
                s=(0xFC, 0xFF), p=(0xA4, 0xFF),
                nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=20000,
                ram=[(2, 4, 0xFF), (3, 0, 0xFF), (0x01FD, 0xA4, 0xFF), (0x01FE, 0x09, 0xFF), (0x01FF, 0x80, 0xFF)],
                default_targets=[1],
            ),
            all_states_member(),
        ]
        pots = [pot_const(), pot_up(0, 1, 0, 65534, 65534, 4), pot_const()]
        bad_wrap = pack_cert_v2(16385, [(0x0003, 0x01, 0xFF)], members, pots)
        self.assertRejected(run_liftcheck(wrap_rom, bad_wrap))

        # 7. Non-zero reserved byte in PotRec rejected.
        mut = bytearray(good_cert)
        mut[len(mut) - 15] = 1  # reserved byte of last PotRec
        self.assertRejected(run_liftcheck(rom, bytes(mut)))

        # 8. Invalid PotRec: div == 0 on POT_UP rejected.
        mut2 = bytearray(good_cert)
        # Member 1's PotRec is 7 * 16 bytes before end; pot_div is at +2..+4
        p1_off = len(mut2) - 7 * 16
        struct.pack_into("<H", mut2, p1_off + 2, 0)
        self.assertRejected(run_liftcheck(rom, bytes(mut2)))

        # 9. Invalid PotRec: w_hi == w_lo on POT_UP rejected.
        mut3 = bytearray(good_cert)
        struct.pack_into("<H", mut3, p1_off + 6, 0)
        self.assertRejected(run_liftcheck(rom, bytes(mut3)))

    def test_toy_from_start_clock_constant_size(self):
        sizes = []
        for P in (40, 4000, 40000):
            expected_t = (P + 5) // 4 + 2
            rom = make_toy_start_rom(P, v=4)
            cert, bound_t = build_toy_start_v2_cert(P)
            self.assertEqual(bound_t, expected_t)
            sizes.append(len(cert))
            res = run_liftcheck(
                rom, cert,
                extra_args=[
                    "--expect-bound", str(expected_t),
                    "--expect-clock", "from-start",
                    "--expect-flags", "0x0003",
                ],
            )
            self.assertAccepted(res, expected_t)
            bad_cert, _ = build_toy_start_v2_cert(P, bound_override=expected_t + 1)
            self.assertRejected(run_liftcheck(rom, bad_cert))
        self.assertEqual(len(set(sizes)), 1, f"expected constant cert size, got {sizes}")

    def test_countdown16_sbc_pot_down_constant_size(self):
        sizes = []
        for N in (40, 40000):
            expected_t = 1 + (N // 4)
            rom = make_countdown16_sbc_rom(N)
            members = [
                member_rec(
                    h=expected_t, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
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
                    ram=[
                        (0x0002, 0x00, 0xFF),
                        (0x01FD, 0xA4, 0xFF),
                        (0x01FE, 0x11, 0xFF),
                        (0x01FF, 0x80, 0xFF),
                    ],
                    default_targets=[1, 2],
                ),
                # 2: zero-potential range sink for w in [0, 3] (pot_eval == 0 on [0, 3]).
                member_rec(
                    h=0, kind=KIND_UNTIL_NMI, pc=None, started=TB_ANY,
                    default_targets=[],
                ),
                all_states_member(),
            ]
            pots = [
                pot_const(),
                pot_down(0, 1, 4, N, 0, 4),
                pot_down(0, 1, 0, 3, 4, 1),
                pot_const(),
            ]
            cert = pack_cert_v2(expected_t, [(0x0002, 0x01, 0xFF)], members, pots)
            sizes.append(len(cert))
            res = run_liftcheck(rom, cert, extra_args=["--expect-bound", str(expected_t)])
            self.assertAccepted(res, expected_t)
            bad_members = list(members)
            bad_members[0] = dict(members[0], h=expected_t + 1)
            bad_cert = pack_cert_v2(expected_t + 1, [(0x0002, 0x01, 0xFF)], bad_members, pots)
            self.assertRejected(run_liftcheck(rom, bad_cert))
        self.assertEqual(sizes[0], sizes[1])


if __name__ == "__main__":
    unittest.main()
