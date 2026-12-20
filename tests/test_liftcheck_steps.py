"""Tests for step-level capabilities from `gap4`:
1. Counted write-only PPU streaming loops (`LDX $02; BEQ done; loop: LDA ($00),Y; STA $2007; INY; DEX; BNE loop; done: ...; RTI`).
2. Bounded pure-RAM indexed sprite-shadow stores (`STA $0200,Y` with unknown `Y`)
   and indirect-Y tile-buffer stores (`STA ($06),Y` with partial high byte `< $1F`
   and unknown low byte / `Y` via `abs_step_izy_ram_range`).
"""
import unittest

from tests.test_liftcheck import (
    KIND_UNTIL_NMI,
    TB_ANY,
    TB_FALSE,
    TB_TRUE,
    all_states_member,
    make_rom,
    member_rec,
    pack_cert,
    run_liftcheck,
)
from tests.test_liftcheck_pot import (
    WORD_8BIT,
    pack_cert_v2,
    pot_const,
    pot_up,
)


def make_ppu_stream_rom(init_y_zero=True, goal_count=None):
    """Write-only PPU streaming loop with unknown 8-bit count `$02`, base `$00:$01 = $0300`.
    Disables NMI around the loop and resets `S = $FF` at NMI entry so an overlong
    loop cannot trigger a nested NMI under `min_until_tick` widening."""
    reset = bytes([
        0x78,                    # $8000: SEI
        0xA2, 0xFF,              # $8001: LDX #$FF
        0x9A,                    # $8003: TXS
        0xA9, 0x03,              # $8004: LDA #$03
        0x85, 0x01,              # $8006: STA $01  ($00:$01 = $0300)
        0xA9, 0x80,              # $8008: LDA #$80
        0x8D, 0x00, 0x20,        # $800A: STA $2000
        0x4C, 0x0D, 0x80,        # $800D: JMP $800D
    ])
    y_load = bytes([0xA0, 0x00]) if init_y_zero else bytes([0xA4, 0x04])
    nmi = bytearray([
        0xA2, 0xFF,              # $8040: LDX #$FF
        0x9A,                    # $8042: TXS        (reset S = $FF)
        0xA9, 0x00,              # $8043: LDA #$00
        0x8D, 0x00, 0x20,        # $8045: STA $2000  (disable NMI during loop)
    ])
    nmi += y_load                # $8048: LDY #$00 / LDY $04
    nmi += bytes([
        0xA6, 0x02,              # $804A: LDX $02    (unknown count)
        0xF0, 0x09,              # $804C: BEQ $8057  (done)
        # loop ($804E):
        0xB1, 0x00,              # $804E: LDA ($00),Y
        0x8D, 0x07, 0x20,        # $8050: STA $2007  (write-only PPU data)
        0xC8,                    # $8053: INY
        0xCA,                    # $8054: DEX
        0xD0, 0xF7,              # $8055: BNE $804E  (loop)
        # done ($8057):
        0xE6, 0x03,              # $8057: INC $03    (progress counter)
    ])
    if goal_count is not None:
        nmi += bytes([
            0xA5, 0x03,          # $8059: LDA $03
            0xC9, goal_count,    # $805B: CMP #goal_count
            0x90, 0x04,          # $805D: BCC $8063
            0xA9, 0x01,          # $805F: LDA #$01
            0x85, 0x05,          # $8061: STA $05 (goal byte)
        ])
    wait_pc = 0x8040 + len(nmi) + 8
    nmi += bytes([
        0x2C, 0x02, 0x20,        # BIT $2002 (clear vblank)
        0xA9, 0x80,              # LDA #$80
        0x8D, 0x00, 0x20,        # STA $2000 (re-enable NMI)
        0x4C, wait_pc & 0xFF, (wait_pc >> 8) & 0xFF,  # JMP wait_pc
    ])
    return make_rom(reset, bytes(nmi))


def make_sprite_shadow_rom():
    """Indexed sprite-shadow store `STA $0200,Y` with unknown `Y` from `$10`."""
    reset = bytes([
        0x78,                    # $8000: SEI
        0xA2, 0xFF,              # $8001: LDX #$FF
        0x9A,                    # $8003: TXS
        0xA9, 0x80,              # $8004: LDA #$80
        0x8D, 0x00, 0x20,        # $8006: STA $2000
        0x4C, 0x09, 0x80,        # $8009: JMP $8009
    ])
    nmi = bytes([
        0xA4, 0x10,              # $8040: LDY $10 (unknown offset)
        0xA9, 0x42,              # $8042: LDA #$42
        0x99, 0x00, 0x02,        # $8044: STA $0200,Y
        0xE6, 0x00,              # $8047: INC $00 (progress counter)
        0x40,                    # $8049: RTI
    ])
    return make_rom(reset, nmi)


def make_indirect_tilebuf_rom(hi_init=0x05):
    """Indirect tile-buffer store `STA ($06),Y` with `$07 = hi_init` and unknown `$10` -> `Y`."""
    reset = bytes([
        0x78,                    # $8000: SEI
        0xA2, 0xFF,              # $8001: LDX #$FF
        0x9A,                    # $8003: TXS
        0xA9, hi_init,           # $8004: LDA #hi_init
        0x85, 0x07,              # $8006: STA $07
        0xA9, 0x80,              # $8008: LDA #$80
        0x8D, 0x00, 0x20,        # $800A: STA $2000
        0x4C, 0x0D, 0x80,        # $800D: JMP $800D
    ])
    nmi = bytes([
        0xA4, 0x10,              # $8040: LDY $10 (unknown offset)
        0xA9, 0x42,              # $8042: LDA #$42
        0x91, 0x06,              # $8044: STA ($06),Y
        0xE6, 0x00,              # $8046: INC $00 (progress counter)
        0x40,                    # $8048: RTI
    ])
    return make_rom(reset, nmi)


def build_counter_v1_cert(
    bound_t, goal_addr, extra_ram, idle_lo, max_nodes=4096,
    constrain_stack=True, p_state=(0xA4, 0xFF),
):
    """Builds an RLFT v1 certificate counting `goal_addr` from `0` to `bound_t`."""
    init_ram = sorted([(goal_addr, 0, 0xFF)] + [(a, 0, 0xFF) for (a, _, _) in extra_ram if a < 0x100])
    # Deduplicate by addr while preserving power-on zeros.
    seen = set()
    clean_init = []
    for a, v, mk in init_ram:
        if a not in seen:
            seen.add(a)
            clean_init.append((a, v, mk))
    members = [
        member_rec(
            h=bound_t, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
            a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
            nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
            nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
            min_until_tick=0, ram=clean_init, default_targets=[1],
        ),
    ]
    all_idx = bound_t + 1
    stack_ram = (
        [(0x01FD, 0xA4, 0xFF), (0x01FE, idle_lo, 0xFF), (0x01FF, 0x80, 0xFF)]
        if constrain_stack else []
    )
    for c in range(bound_t):
        nxt = all_idx if c + 1 == bound_t else (c + 2)
        ram = sorted([(goal_addr, c, 0xFF)] + list(extra_ram) + stack_ram)
        members.append(
            member_rec(
                h=bound_t - 1 - c, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
                s=(0xFC, 0xFF), p=p_state,
                nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=20000, ram=ram, default_targets=[nxt],
            )
        )
    members.append(all_states_member())
    return pack_cert(
        bound_t, [(goal_addr, bound_t, 0xFF)], members, max_nodes=max_nodes
    )


class LiftCheckStepCapabilityTests(unittest.TestCase):
    def assertAccepted(self, res, bound):
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(
            res.stdout.strip().startswith(f"accepted {bound} "),
            f"expected 'accepted {bound} ...', got {res.stdout!r}",
        )

    def assertRejected(self, res):
        self.assertEqual(
            res.returncode, 1,
            f"expected exit 1, got {res.returncode} (stdout={res.stdout!r}, stderr={res.stderr!r})",
        )
        self.assertEqual(res.stdout, "", f"expected empty stdout on rejection, got {res.stdout!r}")
        self.assertTrue(
            res.stderr.startswith("rejected:"),
            f"expected stderr starting with 'rejected:', got {res.stderr!r}",
        )

    def test_ppu_streaming_loop_unknown_y_closes_in_tiny_worklist(self):
        # Unknown initial Y (`LDY $04`): closes in <= 256 nodes per interrupt!
        rom = make_ppu_stream_rom(init_y_zero=False)
        extra = [(0x0000, 0x00, 0xFF), (0x0001, 0x03, 0xFF)]
        cert = build_counter_v1_cert(
            5, 0x0003, extra, idle_lo=0x0D, max_nodes=256,
            constrain_stack=False, p_state=(0x04, 0x04),
        )
        self.assertAccepted(run_liftcheck(rom, cert), 5)
        bad_v1 = bytearray(cert)
        bad_v1[8:12] = (6).to_bytes(4, "little")
        self.assertRejected(run_liftcheck(rom, bytes(bad_v1)))

        # RLFT v2: 3 members prove exact T = 200 across the streaming loop in <= 256 nodes!
        rom_v2 = make_ppu_stream_rom(init_y_zero=False, goal_count=200)
        v2_members = [
            member_rec(
                h=200, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
                a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
                nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=0,
                ram=[(0, 0, 0xFF), (1, 0, 0xFF), (3, 0, 0xFF), (5, 0, 0xFF)],
                default_targets=[1],
            ),
            member_rec(
                h=0, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
                s=(0xFC, 0xFF), p=(0x04, 0x04),
                nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
                nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
                min_until_tick=20000,
                ram=[(0, 0, 0xFF), (1, 3, 0xFF), (5, 0, 0xFF)],
                default_targets=[1, 2],
            ),
            all_states_member(),
        ]
        v2_pots = [pot_const(), pot_up(3, WORD_8BIT, 0, 198, 199, 1), pot_const()]
        v2_cert = pack_cert_v2(200, [(0x0005, 1, 0xFF)], v2_members, v2_pots, max_nodes=256)
        self.assertAccepted(run_liftcheck(rom_v2, v2_cert), 200)
        v2_bad_m = list(v2_members)
        v2_bad_m[0] = dict(v2_bad_m[0], h=201)
        v2_bad = pack_cert_v2(201, [(0x0005, 1, 0xFF)], v2_bad_m, v2_pots, max_nodes=256)
        self.assertRejected(run_liftcheck(rom_v2, v2_bad))

    def test_ppu_streaming_loop_exact_y_closes_without_cutpoint(self):
        # Exact initial Y (`LDY #$00`): closes cleanly in a single KIND_UNTIL_NMI
        # member (unrolling Y = 0..255 until wraparound widens min_until_tick).
        rom = make_ppu_stream_rom(init_y_zero=True)
        extra = [(0x0000, 0x00, 0xFF), (0x0001, 0x03, 0xFF)]
        cert = build_counter_v1_cert(
            5, 0x0003, extra, idle_lo=0x0D, max_nodes=16384,
            constrain_stack=False, p_state=(0x04, 0x04),
        )
        self.assertAccepted(run_liftcheck(rom, cert), 5)
        bad = bytearray(cert)
        bad[8:12] = (6).to_bytes(4, "little")
        self.assertRejected(run_liftcheck(rom, bytes(bad)))

    def test_sprite_shadow_indexed_store_256_targets(self):
        rom = make_sprite_shadow_rom()
        cert = build_counter_v1_cert(5, 0x0000, [], idle_lo=0x09, max_nodes=40)
        self.assertAccepted(run_liftcheck(rom, cert), 5)
        # Claiming T = 6 on `$00 == 5` must be rejected.
        bad = bytearray(cert)
        bad[8:12] = (6).to_bytes(4, "little")
        self.assertRejected(run_liftcheck(rom, bytes(bad)))

    def test_indirect_tilebuf_store_partial_hi_and_unknown_lo(self):
        rom = make_indirect_tilebuf_rom(hi_init=0x05)
        # 1. Exact lo = $00, partial hi in {4, 5, 6, 7} -> $0400..$07FF (1024 B), disjoint from $0000..$03FF.
        cert1 = build_counter_v1_cert(
            5, 0x0000, [(0x0006, 0x00, 0xFF), (0x0007, 0x04, 0xFC)], idle_lo=0x0D, max_nodes=40
        )
        self.assertAccepted(run_liftcheck(rom, cert1), 5)

        # 2. Unknown lo, exact hi = $05 -> $0500..$06FE (511 B), disjoint from $0000..$04FF and $0700..$07FF.
        cert2 = build_counter_v1_cert(
            5, 0x0000, [(0x0007, 0x05, 0xFF)], idle_lo=0x0D, max_nodes=40
        )
        self.assertAccepted(run_liftcheck(rom, cert2), 5)

        # 3. Unknown lo, partial hi in {4, 5} -> $0400..$06FE (767 B), disjoint from $0000..$03FF.
        cert3 = build_counter_v1_cert(
            5, 0x0000, [(0x0007, 0x04, 0xFE)], idle_lo=0x0D, max_nodes=40
        )
        self.assertAccepted(run_liftcheck(rom, cert3), 5)

        # Adversarial 1: unknown lo + hi in {4, 5, 6, 7} reaches $08FE, which mirrors
        # `% 2048` into $0000..$00FE (clobbering progress counter `$00`) -> must reject!
        bad_wrap = build_counter_v1_cert(
            5, 0x0000, [(0x0007, 0x04, 0xFC)], idle_lo=0x0D, max_nodes=40
        )
        self.assertRejected(run_liftcheck(rom, bad_wrap))

        # Adversarial 2: hi in {0, 1} touches zero-page `$00` and stack `$0100..$01FF` -> must reject!
        rom_zp = make_indirect_tilebuf_rom(hi_init=0x00)
        bad_zp = build_counter_v1_cert(
            5, 0x0000, [(0x0007, 0x00, 0xFE)], idle_lo=0x0D, max_nodes=40
        )
        self.assertRejected(run_liftcheck(rom_zp, bad_zp))

        # Adversarial 3: hi in {$20, $21} touches PPU I/O `$2000` (hi_max >= $1F) -> must reject!
        rom_io = make_indirect_tilebuf_rom(hi_init=0x20)
        bad_io = build_counter_v1_cert(
            5, 0x0000, [(0x0006, 0x00, 0xFF), (0x0007, 0x20, 0xFE)], idle_lo=0x0D, max_nodes=40
        )
        self.assertRejected(run_liftcheck(rom_io, bad_io))


if __name__ == "__main__":
    unittest.main()
