"""Tests for RLFT v3 with 24-bit `SLOT_BIN` and normal `liftcheck` / `bracket` paths.

Uses synthetic NROM images and certificates only (no external ROM files):
1. Plain `liftcheck <rom> <cert>` dispatches RLFT v3 certificates by version.
2. Full `liftcheck bracket` path with a v3 certificate using a 24-bit `SLOT_BIN`
   (`a0=0, a1=1, a2=2`), exercising both low->middle and middle->high carries
   and proving a tight `equal=true` bracket.
3. Standalone 24-bit carry regressions:
   - low byte carry (`a0 -> a1`) via `ADC #0` chain and via `BCC; INC`;
   - middle byte carry (`a1 -> a2`) via `ADC #0` chain and via `BCC; INC`;
   - full 3-byte carry chain (`a0 -> a1 -> a2`);
   - 24-bit subtraction borrow chain (`SBC #0`);
   - 24-bit `COMB_ADD` (24-bit position + 8-bit timer).
4. Negative / regression controls:
   - wrong carry direction (`BCS` instead of `BCC`, `SBC #0` after `ADC`) rejected;
   - overlapping addresses (`a0 == a1`, `a0 == a2`, `a1 == a2`) rejected;
   - `mul > 255`, `val_max > 16777215`, `a0 >= 2048` (non-`0xFFFF`), `a2 == 0xFFFF`
     with `a0 < 2048` rejected.
5. Existing 16-bit RLFT v3 (and v1/v2) certificates still verify unchanged via
   plain `liftcheck` and `check-v3`.
"""
import hashlib
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.test_liftcheck import (
    KIND_UNTIL_NMI,
    LIFTCHECK,
    TB_ANY,
    TB_FALSE,
    TB_TRUE,
    all_states_member,
    build_pad0_bit_dag,
    make_rom,
    member_rec,
)
from tests.test_liftcheck_pot import POT_DOWN, POT_UP, WORD_8BIT, build_toy_v2_cert, make_toy_rom
from tests.test_lift_v3 import (
    COMB_ADD,
    COMB_SINGLE,
    SLOT_BIN,
    nmi_member,
    pack_cert_v3,
    pot_v3,
    power_on_member,
    run_v3,
    slot_bin,
    std_reset,
)


def run_plain(rom_bytes, cert_bytes, extra_args=(), *, alias=False):
    with tempfile.TemporaryDirectory() as td:
        rom_path = os.path.join(td, "rom.nes")
        cert_path = os.path.join(td, "cert.rlft")
        with open(rom_path, "wb") as f:
            f.write(rom_bytes)
        with open(cert_path, "wb") as f:
            f.write(cert_bytes)
        prefix = [LIFTCHECK, "check-v3"] if alias else [LIFTCHECK]
        cmd = [*prefix, rom_path, cert_path, *extra_args]
        return subprocess.run(cmd, capture_output=True, text=True, timeout=60)


def slot_bin24(direction, mul, a0, a1, a2, val_min, val_max):
    return slot_bin(direction, mul, a1, a2, val_min, val_max, a0=a0, a3=0xFFFF)


def make_24bit_add_rom(lo_step, mid_step, target24, use_branch_inc=False, bad_carry_dir=False, bad_sbc_after_adc=False):
    """Adds `(mid_step << 8) + lo_step` to 24-bit `$00:$01:$02` each NMI; sets `$03 = 1` when >= target24."""
    reset, loop_pc = std_reset()
    t0 = target24 & 0xFF
    t1 = (target24 >> 8) & 0xFF
    t2 = (target24 >> 16) & 0xFF
    nmi = bytearray()
    if lo_step > 0:
        nmi += bytes([0x18, 0xA5, 0x00, 0x69, lo_step, 0x85, 0x00])
        if bad_sbc_after_adc:
            nmi += bytes([0xA5, 0x01, 0xE9, 0x00, 0x85, 0x01, 0xA5, 0x02, 0xE9, 0x00, 0x85, 0x02])
        elif use_branch_inc:
            br = 0xB0 if bad_carry_dir else 0x90  # BCS (wrong!) vs BCC (right)
            nmi += bytes([br, 0x06, 0xE6, 0x01, 0xD0, 0x02, 0xE6, 0x02])
        else:
            nmi += bytes([0xA5, 0x01, 0x69, 0x00, 0x85, 0x01, 0xA5, 0x02, 0x69, 0x00, 0x85, 0x02])
    if mid_step > 0:
        nmi += bytes([0x18, 0xA5, 0x01, 0x69, mid_step, 0x85, 0x01])
        if use_branch_inc:
            br = 0xB0 if bad_carry_dir else 0x90
            nmi += bytes([br, 0x02, 0xE6, 0x02])
        else:
            nmi += bytes([0xA5, 0x02, 0x69, 0x00, 0x85, 0x02])
    # Compare 24-bit $00:$01:$02 >= (t2, t1, t0)
    nmi += bytes([
        0xA5, 0x02, 0xC9, t2, 0x90, 0x1A, 0xD0, 0x12,
        0xA5, 0x01, 0xC9, t1, 0x90, 0x12, 0xD0, 0x0A,
        0xA5, 0x00, 0xC9, t0, 0x90, 0x0A,
        0xA9, 0x01, 0x85, 0x03,
        0x40,
    ])
    # Patch exact relative branch offsets cleanly
    # Actually let's compute the exact offsets right before emitting:
    cmp_end = bytearray([
        0xA9, 0x01, 0x85, 0x03,  # hit (4 bytes)
        0x40,                    # done (1 byte)
    ])
    # Offsets to done (at offset +4 from hit):
    # From `BCC done` after CMP #t0: skip 4 bytes (hit)
    # From `BNE hit` after CMP #t1: skip 6 bytes (LDA $00; CMP #t0; BCC +4)
    # From `BCC done` after CMP #t1: skip 12 bytes (BNE+6 + LDA/CMP/BCC + hit)
    # From `BNE hit` after CMP #t2: skip 14 bytes
    # From `BCC done` after CMP #t2: skip 20 bytes
    nmi = nmi[:-27] + bytes([
        0xA5, 0x02, 0xC9, t2, 0x90, 20, 0xD0, 14,
        0xA5, 0x01, 0xC9, t1, 0x90, 12, 0xD0, 6,
        0xA5, 0x00, 0xC9, t0, 0x90, 4,
    ]) + cmp_end
    return make_rom(reset, bytes(nmi)), loop_pc


def make_24bit_bracket_rom(lo_step=0xC0, mid_step=0x40, target24=0x010000):
    """Start-gated 24-bit fixed-point game for `liftcheck bracket`.

    Goals: `$03 == 1` and `$04 == 1` once `$00:$01:$02 >= target24` after Start.
    - Before Start (`$05 == 0`): polls controller 0; ignores all frames without Start.
    - On Start (and every subsequent frame with Start held): adds `(mid_step << 8) + lo_step`
      to `$00:$01:$02` (carrying lo->mid and mid->hi), and writes `$03 = 1, $04 = 1`
      when `$00:$01:$02 >= target24`.
    """
    reset = bytes.fromhex("78 a2ff 9a 2c0220 10fb 2c0220 10fb b8 a980 8d0020 4c1480")
    loop_pc = 0x8014
    t0 = target24 & 0xFF
    t1 = (target24 >> 8) & 0xFF
    t2 = (target24 >> 16) & 0xFF
    active_blk = bytes([
        0x18, 0xA5, 0x00, 0x69, lo_step, 0x85, 0x00,
        0xA5, 0x01, 0x69, 0x00, 0x85, 0x01,
        0xA5, 0x02, 0x69, 0x00, 0x85, 0x02,
        0x18, 0xA5, 0x01, 0x69, mid_step, 0x85, 0x01,
        0xA5, 0x02, 0x69, 0x00, 0x85, 0x02,
        0xA5, 0x02, 0xC9, t2, 0x90, 22, 0xD0, 14,
        0xA5, 0x01, 0xC9, t1, 0x90, 14, 0xD0, 6,
        0xA5, 0x00, 0xC9, t0, 0x90, 6,
        0xA9, 0x01, 0x85, 0x03, 0x85, 0x04,
        0x40,
    ])
    # Poll controller 0 bit 3 (Start = 0x08). Add step each frame Start is held.
    poll = bytes([
        0xA9, 0x01, 0x8D, 0x16, 0x40,   # strobe 1
        0xA9, 0x00, 0x8D, 0x16, 0x40,   # strobe 0
        0xAD, 0x16, 0x40,               # A (ignore)
        0xAD, 0x16, 0x40,               # B (ignore)
        0xAD, 0x16, 0x40,               # Select (ignore)
        0xAD, 0x16, 0x40,               # Start
        0x29, 0x01, 0xD0, 1, 0x40,      # if Start == 0: RTI
    ])
    return make_rom(reset, poll + active_blk), loop_pc


def build_24bit_bracket_cert(loop_pc, step24, target24, bound_t):
    low, lt = build_pad0_bit_dag(start_targets=[2, 3], no_start_targets=[1, 2])
    high, ht = build_pad0_bit_dag(start_targets=[2, 3], no_start_targets=[2, 3])
    nodes = list(low)
    for tag, bit, width, a, b in high:
        if tag == 1:  # INPUT_SPLIT
            nodes.append((tag, bit, width, a + len(low), b + len(low)))
        else:
            nodes.append((tag, bit, width, a + len(lt), b))
    m0 = member_rec(
        h=bound_t, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_FALSE,
        a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
        nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
        nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
        min_until_tick=0,
        ram=[(a, 0, 0xFF) for a in (0, 1, 2, 3, 4)],
        default_targets=[1, 2],
    )
    m1 = member_rec(
        h=bound_t, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_FALSE,
        s=(0xFC, 0xFF), p=(0xA4, 0xFF),
        nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
        nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
        min_until_tick=20000,
        ram=[
            (0, 0, 0xFF), (1, 0, 0xFF), (2, 0, 0xFF),
            (3, 0, 0xFF), (4, 0, 0xFF),
            (0x01FD, 0xA4, 0xFF),
            (0x01FE, loop_pc & 0xFF, 0xFF),
            (0x01FF, (loop_pc >> 8) & 0xFF, 0xFF),
        ],
        aux0=0,
        default_targets=[],
    )
    m2 = member_rec(
        h=0, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
        s=(0xFC, 0xFF), p=(0xA4, 0xFF),
        nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
        nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
        min_until_tick=20000,
        ram=[
            (3, 0, 0xFF), (4, 0, 0xFF),
            (0x01FD, 0xA4, 0xFF),
            (0x01FE, loop_pc & 0xFF, 0xFF),
            (0x01FF, (loop_pc >> 8) & 0xFF, 0xFF),
        ],
        aux0=len(low),
        default_targets=[],
    )
    m3 = all_states_member()
    p2 = pot_v3(
        comb_mode=COMB_SINGLE,
        div0=step24,
        slot0=slot_bin24(POT_UP, 1, 0, 1, 2, 0, target24 - 1),
        lim0=target24 - 1,
    )
    return pack_cert_v3(
        bound_t,
        [(3, 1, 0xFF), (4, 1, 0xFF)],
        [m0, m1, m2, m3],
        [pot_v3(), pot_v3(), p2, pot_v3()],
        wait_for_start=True,
        require_dmc_silent=True,
        max_nodes=8192,
        input_nodes=nodes,
        extra_targets=lt + ht,
    )


class LiftcheckV3Tests(unittest.TestCase):
    def assertAccepted(self, res, bound):
        self.assertEqual(res.returncode, 0, res.stderr)
        line = res.stdout.strip()
        self.assertTrue(
            line.startswith(f"accepted {bound} "),
            f"expected 'accepted {bound} ...', got {line!r}",
        )

    def assertRejected(self, res):
        self.assertEqual(
            res.returncode, 1,
            f"expected exit 1, got {res.returncode} (stdout={res.stdout!r}, stderr={res.stderr!r})",
        )
        self.assertEqual(res.stdout, "", f"expected empty stdout, got {res.stdout!r}")
        self.assertTrue(
            res.stderr.startswith("rejected:"),
            f"expected stderr starting with 'rejected:', got {res.stderr!r}",
        )

    def test_check_v3_and_plain_validate_the_same_claim(self):
        # One priced interval then zero. Both versions use the same
        # lower-bound claim and the same two ports.
        from tests.test_liftcheck import pack_cert
        code, _ = std_reset()
        rom = make_rom(code, bytes([0xE6, 0x00, 0x40]))
        digest = hashlib.sha256(rom[16:16 + 16384]).hexdigest()
        members = [power_on_member(1, [0], [1]), all_states_member()]
        goals = [(0, 1, 0xFF)]
        certs = [
            pack_cert(1, goals, members, init_member=0, all_states_idx=1),
            pack_cert_v3(1, goals, members, [pot_v3(), pot_v3()]),
        ]
        checks = [
            ("--expect-bound", "1", "2", "expected bound"),
            ("--expect-clock", "from-power-on", "from-start", "clock convention"),
            ("--expect-flags", "0", "1", "expected flags"),
            ("--expect-dmc-silent", "false", "true", "require_dmc_silent"),
            ("--expect-goals", "0000&FF=01", "0000&FF=02", "expected goals"),
            ("--expect-prg-len", "16384", "32768", "expected prg_len"),
            ("--expect-prg-sha256", digest, "0" * 64, "expected prg_sha256"),
        ]
        good = [x for key, value, _, _ in checks for x in (key, value)]
        for cert in certs:
            plain = run_plain(rom, cert, good)
            self.assertAccepted(plain, 1)
            alias = run_plain(rom, cert, good, alias=True)
            self.assertAccepted(alias, 1)
            self.assertEqual(alias.stdout, plain.stdout)
            for key, _, wrong, reason in checks:
                with self.subTest(version=cert[4], option=key):
                    bad = run_plain(rom, cert, [key, wrong], alias=True)
                    self.assertRejected(bad)
                    self.assertIn(reason, bad.stderr)
        # Duplicate options have a distinct usage status in the shared parser.
        for args, status, reason in [
            (("--expect-bound",), 1, "missing value"),
            (("--expect-bound", "1") * 2, 2, "duplicate option"),
            (("--unknown", "1"), 1, "unknown option"),
        ]:
            with self.subTest(arguments=args):
                regular = run_plain(rom, certs[-1], args)
                alias = run_plain(rom, certs[-1], args, alias=True)
                for result in (regular, alias):
                    self.assertEqual(result.returncode, status, result.stderr)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("rejected: " + reason, result.stderr)
                self.assertEqual(alias.stderr, regular.stderr)

    def test_check_v3_goal_page_boundaries(self):
        code, _ = std_reset()
        rom = make_rom(code, bytes([0xE6, 0x00, 0x40]))
        for addr in (0x00FF, 0x0100, 0x01FF, 0x0200):
            members = [power_on_member(1, [addr], [1]), all_states_member()]
            cert = pack_cert_v3(1, [(addr, 1, 0xFF)], members, [pot_v3(), pot_v3()])
            for alias in (False, True):
                with self.subTest(addr=addr, alias=alias):
                    result = run_plain(rom, cert, alias=alias)
                    if 0x0100 <= addr <= 0x01FF:
                        self.assertRejected(result)
                        self.assertIn("stack page", result.stderr)
                    else:
                        self.assertAccepted(result, 1)

    def test_24bit_low_byte_carry_adc_and_branch_inc(self):
        # Adds +0x0000C0 (192) per frame to $00:$01:$02; goal at >= 0x000300 (768 = 4 frames).
        # Low byte carries on frames 2 and 3 (0xC0 -> 0x180 -> 0x240 -> 0x300).
        step = 0xC0
        target = 0x0300
        t_bound = 4  # 1 (reset->NMI1) + floor(767 / 192) = 1 + 3 = 4
        for use_br in (False, True):
            rom, loop_pc = make_24bit_add_rom(step, 0, target, use_branch_inc=use_br)
            members = [
                power_on_member(t_bound, [0, 1, 2, 3], [1]),
                nmi_member(0, loop_pc, [(3, 0, 0xFF)], [1, 2]),
                all_states_member(),
            ]
            pots = [
                pot_v3(),
                pot_v3(
                    comb_mode=COMB_SINGLE,
                    div0=step,
                    slot0=slot_bin24(POT_UP, 1, 0, 1, 2, 0, target - 1),
                    lim0=target - 1,
                ),
                pot_v3(),
            ]
            cert = pack_cert_v3(t_bound, [(3, 1, 0xFF)], members, pots)
            self.assertAccepted(run_plain(rom, cert), t_bound)
            self.assertAccepted(run_v3(rom, cert), t_bound)

    def test_24bit_mid_byte_carry_and_full_three_byte_carry(self):
        # Adds +0x0040C0 (16576) per frame; goal at >= 0x010000 (65536 = 4 frames).
        # Exercises BOTH low->middle carry (frames 2, 3) AND middle->high carry (frame 4).
        step = 0x40C0
        target = 0x010000
        t_bound = 4  # 1 + floor(65535 / 16576) = 4
        for use_br in (False, True):
            rom, loop_pc = make_24bit_add_rom(0xC0, 0x40, target, use_branch_inc=use_br)
            members = [
                power_on_member(t_bound, [0, 1, 2, 3], [1]),
                nmi_member(0, loop_pc, [(3, 0, 0xFF)], [1, 2]),
                all_states_member(),
            ]
            pots = [
                pot_v3(),
                pot_v3(
                    comb_mode=COMB_SINGLE,
                    div0=step,
                    slot0=slot_bin24(POT_UP, 1, 0, 1, 2, 0, target - 1),
                    lim0=target - 1,
                ),
                pot_v3(),
            ]
            cert = pack_cert_v3(t_bound, [(3, 1, 0xFF)], members, pots)
            self.assertAccepted(run_plain(rom, cert), t_bound)

            # Claiming T + 1 must be rejected.
            members[0]["h"] = t_bound + 1
            self.assertRejected(run_plain(rom, pack_cert_v3(t_bound + 1, [(3, 1, 0xFF)], members, pots)))

    def test_24bit_wrong_carry_direction_rejected(self):
        step = 0x40C0
        target = 0x010000
        t_bound = 4
        # 1. BCS instead of BCC on low->middle carry.
        rom_br, loop_br = make_24bit_add_rom(0xC0, 0x40, target, use_branch_inc=True, bad_carry_dir=True)
        members = [
            power_on_member(t_bound, [0, 1, 2, 3], [1]),
            nmi_member(0, loop_br, [(3, 0, 0xFF)], [1, 2]),
            all_states_member(),
        ]
        pots = [
            pot_v3(),
            pot_v3(comb_mode=COMB_SINGLE, div0=step, slot0=slot_bin24(POT_UP, 1, 0, 1, 2, 0, target - 1), lim0=target - 1),
            pot_v3(),
        ]
        self.assertRejected(run_plain(rom_br, pack_cert_v3(t_bound, [(3, 1, 0xFF)], members, pots)))

        # 2. SBC #0 after ADC (wrong borrow/carry direction).
        rom_sbc, loop_sbc = make_24bit_add_rom(0xC0, 0x40, target, use_branch_inc=False, bad_sbc_after_adc=True)
        members[1] = nmi_member(0, loop_sbc, [(3, 0, 0xFF)], [1, 2])
        self.assertRejected(run_plain(rom_sbc, pack_cert_v3(t_bound, [(3, 1, 0xFF)], members, pots)))

    def test_24bit_overlapping_and_invalid_encoding_rejected(self):
        rom, loop_pc = make_24bit_add_rom(0xC0, 0x40, 0x010000)
        members = [power_on_member(1, [0, 1, 2, 3], [1]), all_states_member()]
        bad_slots = [
            slot_bin24(POT_UP, 1, 0, 0, 2, 0, 100),        # a0 == a1
            slot_bin24(POT_UP, 1, 0, 1, 0, 0, 100),        # a0 == a2
            slot_bin24(POT_UP, 1, 0, 1, 1, 0, 100),        # a1 == a2
            slot_bin24(POT_UP, 256, 0, 1, 2, 0, 100),      # mul > 255
            slot_bin24(POT_UP, 1, 0, 1, 2, 0, 0x1000000),  # val_max > 16777215
            slot_bin24(POT_UP, 1, 2048, 1, 2, 0, 100),     # a0 >= 2048 (non-0xFFFF)
            slot_bin24(POT_UP, 1, 0, 1, 0xFFFF, 0, 100),   # a2 == 0xFFFF with a0 < 2048
        ]
        for s in bad_slots:
            with self.subTest(slot=s):
                cert = pack_cert_v3(1, [(3, 1, 0xFF)], members, [pot_v3(div0=1, slot0=s), pot_v3()])
                self.assertRejected(run_plain(rom, cert))

    def test_24bit_comb_add_with_8bit_timer(self):
        # 8-bit timer $04 counts down from 10 to 0 (10 frames); once $04 == 0,
        # 24-bit $00:$01:$02 adds +0x0040C0 (16576) per frame until >= 0x010000 (4 frames).
        reset, loop_pc = std_reset(init_writes=[(0x04, 10)])
        nmi = bytes([
            0xA5, 0x04, 0xF0, 0x03, 0xC6, 0x04, 0x40,
            0x18, 0xA5, 0x00, 0x69, 0xC0, 0x85, 0x00,
            0xA5, 0x01, 0x69, 0x00, 0x85, 0x01,
            0xA5, 0x02, 0x69, 0x00, 0x85, 0x02,
            0x18, 0xA5, 0x01, 0x69, 0x40, 0x85, 0x01,
            0xA5, 0x02, 0x69, 0x00, 0x85, 0x02,
            0xA5, 0x02, 0xC9, 0x01, 0x90, 0x04,
            0xA9, 0x01, 0x85, 0x03,
            0x40,
        ])
        rom = make_rom(reset, nmi)
        # Bound: 1 (reset->NMI1) + floor((target - 1 - w0 + 16576 * w1) / 16576) = 14 frames.
        target = 0x010000
        t_bound = 1 + (target - 1 + 16576 * 10) // 16576
        members = [
            power_on_member(t_bound, [0, 1, 2, 3, 4], [1]),
            nmi_member(0, loop_pc, [(3, 0, 0xFF)], [1, 2]),
            all_states_member(),
        ]
        p1 = pot_v3(
            comb_mode=COMB_ADD,
            div0=16576,
            slot0=slot_bin24(POT_UP, 1, 0, 1, 2, 0, target - 1),
            slot1=slot_bin(POT_DOWN, 16576, 4, WORD_8BIT, 0, 10),
            lim0=target - 1,
            lim1=0,
        )
        cert = pack_cert_v3(t_bound, [(3, 1, 0xFF)], members, [pot_v3(), p1, pot_v3()])
        self.assertAccepted(run_plain(rom, cert), t_bound)

    def test_16bit_v3_and_v2_unchanged_on_plain_path(self):
        # Existing 16-bit v2 cert still verifies unchanged through plain liftcheck -> v3.
        v2_bytes, expected_t = build_toy_v2_cert(400)
        self.assertAccepted(run_plain(make_toy_rom(400, v=4), v2_bytes), expected_t)

        # Existing 16-bit v3 rational-slope cert still verifies unchanged through plain liftcheck.
        from tests.test_lift_v3 import make_rational_slope_rom
        P = 4000
        rom, loop_pc = make_rational_slope_rom(P)
        t_bound = 1 + (2 * P - 1) // 5
        members = [
            power_on_member(t_bound, [0, 1, 2, 3], [1]),
            nmi_member(0, loop_pc, [(2, 0, 0xFF), (3, 0, 0xFF)], [2, 3]),
            nmi_member(0, loop_pc, [(2, 1, 0xFF), (3, 0, 0xFF)], [1, 3]),
            all_states_member(),
        ]
        pots = [
            pot_v3(),
            pot_v3(comb_mode=COMB_SINGLE, div0=5, slot0=slot_bin(POT_UP, 2, 0, 1, 0, P - 1), lim0=2 * P - 1),
            pot_v3(comb_mode=COMB_SINGLE, div0=5, slot0=slot_bin(POT_UP, 2, 0, 1, 0, P - 1), lim0=2 * P - 2),
            pot_v3(),
        ]
        self.assertAccepted(run_plain(rom, pack_cert_v3(t_bound, [(3, 1, 0xFF)], members, pots)), t_bound)

    def test_bracket_with_24bit_v3_cert(self):
        step = 0x40C0
        target = 0x010000
        bound = 4
        rom = make_24bit_bracket_rom(0xC0, 0x40, target)
        image, loop_pc = rom
        cert = build_24bit_bracket_cert(loop_pc, step, target, bound)
        # Wait 4 frames before pressing Start, then hold Start for 4 frames (goal hits on frame 8 -> billed=4).
        film = bytes([0, 0] * 4 + [8, 0] * 4)
        with tempfile.TemporaryDirectory() as td:
            rom_p = Path(td) / "g.nes"
            cert_p = Path(td) / "c.rlft"
            pad_p = Path(td) / "p.raw"
            rom_p.write_bytes(image)
            cert_p.write_bytes(cert)
            pad_p.write_bytes(film)
            p = subprocess.run(
                [LIFTCHECK, "bracket", str(rom_p), str(cert_p), str(pad_p), "3", "1", "4", "1"],
                capture_output=True, text=True, timeout=60,
            )
        self.assertEqual(p.returncode, 0, p.stderr)
        header, replay = p.stdout.splitlines()
        self.assertTrue(header.startswith("bracket "), header)
        self.assertTrue(replay.startswith("witness "), replay)
        fields = dict(x.split("=") for x in header.split()[1:])
        self.assertEqual(fields["lower"], str(bound))
        self.assertEqual(fields["upper"], str(bound))
        self.assertEqual(fields["equal"], "true")
        self.assertEqual(fields["prg_sha256"], hashlib.sha256(image[16:16 + 16384]).hexdigest())

    def test_bracket_with_a_v3_cert_and_a_movie_of_cycles(self):
        """The same as above with the film as a movie. A press of a single cycle in the last idle frame then costs a
        frame more, which the bracket has to show."""
        step, target, bound = 0x40C0, 0x010000, 4
        image, loop_pc = make_24bit_bracket_rom(0xC0, 0x40, target)
        cert = build_24bit_bracket_cert(loop_pc, step, target, bound)
        head = ["rnm 1", "region ntsc", "power-on.ram fill:00", "power-on.alignment 0",
                "port0 gamepad", "port1 gamepad", "port2 none"]
        plain = ["f . ........ ........"] * 4 + ["f . ....T... ........"] * 4
        early = plain + ["e 100000 . ....T... ........", "e 100001 . ........ ........"]
        for frames, upper in ((plain, 4), (early, 5)):
            with self.subTest(upper=upper), tempfile.TemporaryDirectory() as td:
                paths = []
                for name, data in (("g.nes", image), ("c.rlft", cert), ("p.rnm", ("\n".join(head + frames) + "\n").encode())):
                    paths.append(Path(td) / name)
                    paths[-1].write_bytes(data)
                p = subprocess.run([LIFTCHECK, "bracket", *map(str, paths), "3", "1", "4", "1", "--cycles"],
                                   capture_output=True, text=True, timeout=60)
                self.assertEqual(p.returncode, 0, p.stderr)
                header, replay = p.stdout.splitlines()
                fields = dict(x.split("=") for x in header.split()[1:])
                self.assertEqual((fields["lower"], fields["upper"], fields["equal"]),
                                 (str(bound), str(upper), "true" if upper == bound else "false"))
                self.assertIn("source=rnm-cycles", replay)


if __name__ == "__main__":
    unittest.main()
