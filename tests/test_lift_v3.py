"""Tests for RLFT v3 core potentials (`crates/lift` and `tools/liftcheck`).

Covers every core term and erratum/owner-review requirement using synthetic NROM
images (no external ROM files):
1. v1 and v2 certificates round-tripping through the v3 entry with unchanged claims.
2. Parser/layout negative checks: zero denominator, non-zero reserved/aux header
   words, unsupported future slot kinds, `grid_cap != 0`, `f_shift > 1`, odd `div0`
   with `f_shift == 1`, `f_addr == g_addr`.
3. Rational slopes (Rules E1 and E2c): 2.5 px/frame toy at constant size across
   two scales, off-by-one slope rejected, unequal-slope E2c-Endpoints accepted and
   violated endpoint rejected.
4. `COMB_ADD` (Rules E2a and E2c): coupled two-slot potential, swapped operands
   accepted, overlapping 8-bit/16-bit slots accepted, mutated bound rejected.
5. `COMB_MAX` (Rule E2b): dual-entity escort gate, swapped operands accepted,
   undercounting max term rejected.
6. Periodic grid rounding (`GF_GRID`, `GridTrack`, Rule G1): count-down (`DEC/BPL`)
   and count-up (`GF_UP`, `INC/CMP/BCC`) 21-step grids accepted at exact rounded
   bound, wrong phase rejected, clobbered grid reload rejected.
7. Freeze-aware grid rounding (`GF_FREEZE`, `R1Freeze` half-units): active->frozen
   (`enter`), frozen->frozen (`during`), frozen exit (`leave` dropping `200 -> 0`)
   accepted with `f_base = 205, f_shift = 1`; old literal §2.2 formula (`f_base = 0,
   f_shift = 0` on `200 -> 0` exit) rejected; unaccounted freeze rejected; mixed
   endpoint (`f` straddling 0 and >0) rejected.
"""
import os
import struct
import subprocess
import tempfile
import unittest

from tests.test_liftcheck import (
    KIND_UNTIL_NMI,
    KIND_UNTIL_PC,
    KIND_ZERO,
    LIFTCHECK,
    TB_ANY,
    TB_FALSE,
    TB_TRUE,
    all_states_member,
    make_rom,
    member_rec,
)
from tests.test_liftcheck_pot import (
    POT_DOWN,
    POT_UP,
    WORD_8BIT,
    build_toy_v2_cert,
    make_toy_rom,
)

SLOT_NONE = 0
SLOT_BIN = 1
SLOT_SLOW = 2
SLOT_BCD = 3

COMB_SINGLE = 0
COMB_ADD = 1
COMB_MAX = 2

GF_GRID = 0x01
GF_FREEZE = 0x02
GF_UP = 0x04


def run_v3(rom_bytes, cert_bytes, subcmd="check-v3", args=()):
    with tempfile.TemporaryDirectory() as td:
        rom_path = os.path.join(td, "rom.nes")
        cert_path = os.path.join(td, "cert.rlft")
        with open(rom_path, "wb") as f:
            f.write(rom_bytes)
        with open(cert_path, "wb") as f:
            f.write(cert_bytes)
        cmd = [LIFTCHECK, subcmd, rom_path, cert_path] if subcmd else [LIFTCHECK, rom_path, cert_path]
        return subprocess.run([*cmd, *args], capture_output=True, text=True, timeout=60)


def slot_none():
    return (SLOT_NONE, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0)


def slot_bin(direction, mul, a1, a2, val_min, val_max, a0=0xFFFF, a3=0xFFFF, param=0, slot_flags=0, pad=0):
    return (SLOT_BIN, direction, param, slot_flags, mul, a0, a1, a2, a3, pad, val_min, val_max)


def pot_v3(
    comb_mode=COMB_SINGLE,
    grid_flags=0,
    div0=0,
    div1=0,
    pad0=0,
    slot0=None,
    slot1=None,
    lim0=0,
    lim1=0,
    pre_add=0,
    g_addr=0,
    g_period=0,
    g_phase=0,
    f_addr=0,
    f_min=0,
    f_max=0,
    grid_cap=0,
    f_base=0,
    f_shift=0,
    pad1=0,
):
    if slot0 is None:
        slot0 = slot_none()
    if slot1 is None:
        slot1 = slot_none()
    return (
        comb_mode, grid_flags, div0, div1, pad0,
        slot0, slot1, lim0, lim1, pre_add,
        g_addr, g_period, g_phase, f_addr, f_min, f_max,
        grid_cap, f_base, f_shift, pad1,
    )


def pack_slot_v3(s):
    rec = struct.pack("<BBBBHHHHHHII", *s)
    assert len(rec) == 24
    return rec


def pack_pot_v3(p):
    (
        comb_mode, grid_flags, div0, div1, pad0,
        slot0, slot1, lim0, lim1, pre_add,
        g_addr, g_period, g_phase, f_addr, f_min, f_max,
        grid_cap, f_base, f_shift, pad1,
    ) = p
    rec = (
        struct.pack("<BBHHH", comb_mode, grid_flags, div0, div1, pad0)
        + pack_slot_v3(slot0)
        + pack_slot_v3(slot1)
        + struct.pack(
            "<IIIHBBHBBBBBB",
            lim0, lim1, pre_add,
            g_addr, g_period, g_phase,
            f_addr, f_min, f_max, grid_cap, f_base, f_shift, pad1,
        )
    )
    assert len(rec) == 80
    return rec


def pack_cert_v3(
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
    aux_header=b"\x00" * 16,
):
    """Serializes an RLFT v3 binary certificate (64-byte header + 80-byte PotRecV3 table)."""
    assert len(members) == len(pots)
    if all_states_idx is None:
        all_states_idx = len(members) - 1
    ram_table = []
    target_table = list(extra_targets)
    packed_members = bytearray()
    for m in members:
        ram_start = len(ram_table)
        ram_table.extend(m["ram"])
        ram_len = len(ram_table) - ram_start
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
        3,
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
        aux_header,
    )
    packed_goals = b"".join(struct.pack("<HBB", a, v, mk) for (a, v, mk) in goals)
    packed_ram = b"".join(struct.pack("<HBB", a, v, mk) for (a, v, mk) in ram_table)
    packed_inputs = b"".join(
        struct.pack("<BBHIII", k, sb, tl, f0, f1, 0)
        for (k, sb, tl, f0, f1) in input_nodes
    )
    packed_targets = b"".join(struct.pack("<I", t) for t in target_table)
    packed_pots = b"".join(pack_pot_v3(p) for p in pots)
    return (
        header
        + packed_goals
        + bytes(packed_members)
        + packed_ram
        + packed_inputs
        + packed_targets
        + packed_pots
    )


def std_reset(init_writes=()):
    """SEI; LDX #$FF; TXS; optional (addr, val) init writes; LDA #$80; STA $2000; JMP self."""
    code = bytearray([0x78, 0xA2, 0xFF, 0x9A])
    for addr, val in init_writes:
        code += bytes([0xA9, val, 0x85, addr])
    code += bytes([0xA9, 0x80, 0x8D, 0x00, 0x20])
    loop_pc = 0x8000 + len(code)
    code += bytes([0x4C, loop_pc & 0xFF, (loop_pc >> 8) & 0xFF])
    return bytes(code), loop_pc


def power_on_member(h, ram_zeros, targets):
    return member_rec(
        h=h, kind=KIND_UNTIL_NMI, pc=0x8000, started=TB_TRUE,
        a=(0, 0xFF), x=(0, 0xFF), y=(0, 0xFF), s=(0xFD, 0xFF), p=(0x24, 0xFF),
        nmi_enabled=TB_FALSE, vblank=TB_FALSE, nmi_pending=TB_FALSE,
        nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
        min_until_tick=0,
        ram=[(addr, 0, 0xFF) for addr in ram_zeros],
        default_targets=targets,
    )


def nmi_member(h, loop_pc, ram_extra, targets):
    return member_rec(
        h=h, kind=KIND_UNTIL_NMI, pc=0x8040, started=TB_TRUE,
        s=(0xFC, 0xFF), p=(0xA4, 0xFF),
        nmi_enabled=TB_TRUE, vblank=TB_ANY, nmi_pending=TB_FALSE,
        nmi_inhibit=TB_FALSE, strobe=TB_FALSE, dmc_active=TB_FALSE,
        min_until_tick=20000,
        ram=list(ram_extra) + [
            (0x01FD, 0xA4, 0xFF),
            (0x01FE, loop_pc & 0xFF, 0xFF),
            (0x01FF, (loop_pc >> 8) & 0xFF, 0xFF),
        ],
        default_targets=targets,
    )


def make_rational_slope_rom(P):
    """Advances 16-bit $00:$01 by +2 when $02==0, +3 when $02==1 (avg 2.5 px/frame), toggling $02.
    Goal byte $03 := 1 once $00:$01 >= P.
    """
    reset, loop_pc = std_reset()
    p_lo, p_hi = P & 0xFF, (P >> 8) & 0xFF
    even_blk = bytes([
        0xA9, 0x01,              # LDA #$01
        0x85, 0x02,              # STA $02
        0x18,                    # CLC
        0xA5, 0x00,              # LDA $00
        0x69, 0x02,              # ADC #$02
        0x85, 0x00,              # STA $00
        0x90, 0x02,              # BCC +2
        0xE6, 0x01,              # INC $01
    ])
    odd_blk = bytes([
        0xA9, 0x00,              # LDA #$00
        0x85, 0x02,              # STA $02
        0x18,                    # CLC
        0xA5, 0x00,              # LDA $00
        0x69, 0x03,              # ADC #$03
        0x85, 0x00,              # STA $00
        0x90, 0x02,              # BCC +2
        0xE6, 0x01,              # INC $01
    ])
    cmp_pc = 0x8040 + 4 + len(even_blk) + 3 + len(odd_blk)
    nmi = (
        bytes([0xA5, 0x02, 0xD0, len(even_blk) + 3])
        + even_blk
        + bytes([0x4C, cmp_pc & 0xFF, (cmp_pc >> 8) & 0xFF])
        + odd_blk
        + bytes([
            0xA5, 0x01, 0xC9, p_hi, 0x90, 0x0C, 0xD0, 0x06,
            0xA5, 0x00, 0xC9, p_lo, 0x90, 0x04,
            0xA9, 0x01, 0x85, 0x03,
            0x40,
        ])
    )
    return make_rom(reset, nmi), loop_pc


def make_comb_add_rom(P, B):
    """Coupled two-slot ROM:
    - 16-bit $00:$01 increases by +2 per frame while < P (starts at 0).
    - 8-bit $02 decreases by -1 per frame when > 0 (starts at B <= 200).
    - Goal $03 := 1 when $00:$01 >= P AND $02 == 0.
    """
    reset, loop_pc = std_reset(init_writes=[(0x02, B)])
    p_lo, p_hi = P & 0xFF, (P >> 8) & 0xFF
    inc0 = bytes([0x18, 0xA5, 0x00, 0x69, 0x02, 0x85, 0x00, 0x90, 0x02, 0xE6, 0x01])
    chk_inc0 = bytes([
        0xA5, 0x01, 0xC9, p_hi, 0x90, 0x08, 0xD0, 0x06 + len(inc0),
        0xA5, 0x00, 0xC9, p_lo, 0xB0, len(inc0),
    ]) + inc0
    nmi = chk_inc0 + bytes([
        0xA5, 0x02,              # LDA $02
        0xF0, 0x02,              # BEQ chk
        0xC6, 0x02,              # DEC $02
        # chk:
        0xA5, 0x02,              # LDA $02
        0xD0, 0x12,              # BNE done
        0xA5, 0x01,              # LDA $01
        0xC9, p_hi,              # CMP #p_hi
        0x90, 0x0C,              # BCC done
        0xD0, 0x06,              # BNE hit
        0xA5, 0x00,              # LDA $00
        0xC9, p_lo,              # CMP #p_lo
        0x90, 0x04,              # BCC done
        0xA9, 0x01,              # LDA #$01
        0x85, 0x03,              # STA $03
        0x40,                    # RTI
    ])
    return make_rom(reset, nmi), loop_pc


def make_comb_max_rom(P, Q):
    """Dual-entity escort gate ROM:
    - 16-bit $00:$01 advances by +2/frame (clamped at P);
      16-bit $02:$03 advances by +1/frame (clamped at Q).
    - Goal $04 := 1 only once $00:$01 >= P AND $02:$03 >= Q.
    """
    reset, loop_pc = std_reset()
    p_lo, p_hi = P & 0xFF, (P >> 8) & 0xFF
    q_lo, q_hi = Q & 0xFF, (Q >> 8) & 0xFF
    inc0 = bytes([0x18, 0xA5, 0x00, 0x69, 0x02, 0x85, 0x00, 0x90, 0x02, 0xE6, 0x01])
    inc1 = bytes([0x18, 0xA5, 0x02, 0x69, 0x01, 0x85, 0x02, 0x90, 0x02, 0xE6, 0x03])
    # if w0 < P: inc0
    chk_inc0 = bytes([
        0xA5, 0x01, 0xC9, p_hi, 0x90, 0x08, 0xD0, 0x06 + len(inc0),
        0xA5, 0x00, 0xC9, p_lo, 0xB0, len(inc0),
    ]) + inc0
    # if w1 < Q: inc1
    chk_inc1 = bytes([
        0xA5, 0x03, 0xC9, q_hi, 0x90, 0x08, 0xD0, 0x06 + len(inc1),
        0xA5, 0x02, 0xC9, q_lo, 0xB0, len(inc1),
    ]) + inc1
    nmi = chk_inc0 + chk_inc1 + bytes([
        # if w0 < P -> done
        0xA5, 0x01, 0xC9, p_hi, 0x90, 0x1A, 0xD0, 0x06,
        0xA5, 0x00, 0xC9, p_lo, 0x90, 0x12,
        # if w1 < Q -> done
        0xA5, 0x03, 0xC9, q_hi, 0x90, 0x0C, 0xD0, 0x06,
        0xA5, 0x02, 0xC9, q_lo, 0x90, 0x04,
        # hit:
        0xA9, 0x01, 0x85, 0x04,
        # done:
        0x40,
    ])
    return make_rom(reset, nmi), loop_pc


def make_grid_rom(P, period=21, is_up=False, bad_reload=False):
    """21-step periodic grid ROM:
    - $00:$01 advances by +2/frame (clamped once >= P).
    - $04 ticks modulo `period` (down with DEC/BPL/LDA #(P-1)/STA, or up with INC/LDA/CMP #P/BCC/LDA #0/STA).
    - Goal $03 := 1 only when $00:$01 >= P AND $04 == 0.
    """
    init_g = 0 if is_up else (period - 1)
    reset, loop_pc = std_reset(init_writes=[(0x04, init_g)])
    p_lo, p_hi = P & 0xFF, (P >> 8) & 0xFF
    inc0 = bytes([0x18, 0xA5, 0x00, 0x69, 0x02, 0x85, 0x00, 0x90, 0x02, 0xE6, 0x01])
    nmi = bytearray([
        0xA5, 0x01, 0xC9, p_hi, 0x90, 0x08, 0xD0, 0x06 + len(inc0),
        0xA5, 0x00, 0xC9, p_lo, 0xB0, len(inc0),
    ]) + bytearray(inc0)
    if is_up:
        reload_v = 1 if bad_reload else 0
        nmi += bytes([
            0xE6, 0x04,              # INC $04
            0xA5, 0x04,              # LDA $04
            0xC9, period,            # CMP #period
            0x90, 0x04,              # BCC +4
            0xA9, reload_v,          # LDA #0 (or 1 if bad_reload)
            0x85, 0x04,              # STA $04
        ])
    else:
        reload_v = (period - 2) if bad_reload else (period - 1)
        nmi += bytes([
            0xC6, 0x04,              # DEC $04
            0x10, 0x04,              # BPL +4
            0xA9, reload_v,          # LDA #(period-1) (or period-2 if bad_reload)
            0x85, 0x04,              # STA $04
        ])
    nmi += bytes([
        0xA5, 0x04, 0xD0, 0x12,      # LDA $04; BNE done
        0xA5, 0x01, 0xC9, p_hi, 0x90, 0x0C, 0xD0, 0x06,
        0xA5, 0x00, 0xC9, p_lo, 0x90, 0x04,
        0xA9, 0x01, 0x85, 0x03,
        0x40,
    ])
    return make_rom(reset, bytes(nmi)), loop_pc


def make_freeze_rom(P, period=21, exit_drop_from=200, mixed_entry=False):
    """Freeze-aware 21-step periodic grid ROM:
    - `$05` is the freeze counter (0 = active, >0 = frozen).
    - Reads controller 0 bit 0 (A button) when active: if pressed, enters freeze with `$05 = 255`.
      (When `mixed_entry=True`, writes `pad0 & 1` branchlessly into `$05`, creating a genuine
      mixed target endpoint `tf_lo = 0, tf_hi = 1` in one abstract successor.)
    - When active (`$05 == 0`): `$00:$01 += 2` (clamped at P), `$04` ticks down mod `period`,
      goal fires if `$00:$01 >= P && $04 == 0`.
    - When frozen (`$05 > 0`): `$04` and `$00:$01` do NOT move; if `$05 <= exit_drop_from`, `$05 := 0`
      (exit freeze dropping directly from `exit_drop_from` to 0!); else `$05 := $05 - 2`.
    """
    reset, loop_pc = std_reset(init_writes=[(0x04, period - 1), (0x05, 0)])
    p_lo, p_hi = P & 0xFF, (P >> 8) & 0xFF
    inc0 = bytes([0x18, 0xA5, 0x00, 0x69, 0x02, 0x85, 0x00, 0x90, 0x02, 0xE6, 0x01])
    chk_inc0 = bytes([
        0xA5, 0x01, 0xC9, p_hi, 0x90, 0x08, 0xD0, 0x06 + len(inc0),
        0xA5, 0x00, 0xC9, p_lo, 0xB0, len(inc0),
    ]) + inc0
    if mixed_entry:
        # Branchlessly sets $05 := pad0 & 1 without branching, leaving $05 mixed in {0, 1}!
        full_nmi = bytes([
            0xA9, 0x01, 0x8D, 0x16, 0x40,
            0xA9, 0x00, 0x8D, 0x16, 0x40,
            0xAD, 0x16, 0x40, 0x29, 0x01, 0x85, 0x05,
        ]) + chk_inc0 + bytes([
            0xC6, 0x04, 0x10, 0x04, 0xA9, period - 1, 0x85, 0x04,
            0xA5, 0x04, 0xD0, 0x12,
            0xA5, 0x01, 0xC9, p_hi, 0x90, 0x0C, 0xD0, 0x06,
            0xA5, 0x00, 0xC9, p_lo, 0x90, 0x04,
            0xA9, 0x01, 0x85, 0x03, 0x40,
        ])
        return make_rom(reset, full_nmi), loop_pc
    nmi_pre = bytes([
        0xA9, 0x01, 0x8D, 0x16, 0x40,
        0xA9, 0x00, 0x8D, 0x16, 0x40,
        0xAD, 0x16, 0x40, 0x29, 0x01, 0xAA,
        0xA5, 0x05,
    ])
    active_blk = bytes([
        0xE0, 0x00, 0xF0, 0x05, 0xA9, 0xFF, 0x85, 0x05, 0x40,
    ]) + chk_inc0 + bytes([
        0xC6, 0x04, 0x10, 0x04, 0xA9, period - 1, 0x85, 0x04,
        0xA5, 0x04, 0xD0, 0x12,
        0xA5, 0x01, 0xC9, p_hi, 0x90, 0x0C, 0xD0, 0x06,
        0xA5, 0x00, 0xC9, p_lo, 0x90, 0x04,
        0xA9, 0x01, 0x85, 0x03, 0x40,
    ])
    frozen_blk = bytes([
        0xA5, 0x05,
        0xC9, exit_drop_from + 1,
        0xB0, 0x05,
        0xA9, 0x00, 0x85, 0x05, 0x40,
        0x38, 0xA5, 0x05, 0xE9, 0x02, 0x85, 0x05, 0x40,
    ])
    full_nmi = nmi_pre + bytes([0xD0, len(active_blk)]) + active_blk + frozen_blk
    return make_rom(reset, full_nmi), loop_pc


def grid_round_py(g, theta, period, is_up, c):
    dist = (theta + period - g) if is_up else (g + period - theta)
    return c + (dist + period - (c % period)) % period


def routine_case(body="a9 07 85 10 60", writes=(0x10, 0x1FB, 0x1FC),
                 pre=None, post=None, caller=None, dest=None, affine=False,
                 price=None, other_price=None, extra=None, cap=4096):
    """One NMI calls a subroutine. Its own return frame is private to the caller."""
    reset, pc = std_reset()
    nmi = bytes.fromhex("20 50 80 40") + b"\xea" * 12 + bytes.fromhex(body)
    rom = make_rom(reset, nmi)
    h, total = (0, 500) if affine else (1, 2)
    zero = (3, 0, 0xFF)
    src = nmi_member(h, pc, [zero], [6, 3, 4, 5, 2])
    src.update(kind=KIND_UNTIL_PC, stop_pc=0x8043)
    tgt = nmi_member(h, pc, [zero], [1, 6])
    tgt.update(pc=0x8043, min_until_tick=1, p=(4, 4))
    common = dict(s=(0xFC, 0xFF), p=(4, 4), dmc_active=TB_FALSE, nmi_pending=TB_FALSE,
                  nmi_enabled=TB_TRUE, nmi_inhibit=TB_FALSE, strobe=TB_FALSE)
    p = dict(all_states_member(), **common, pc=0x8040, min_until_tick=20000, ram=[zero])
    q = dict(all_states_member(), **common, pc=0x8043, min_until_tick=1)
    w = dict(all_states_member(), ram=[(i, 0, 255) for i in sorted(writes)])
    for row, change in ((src, caller), (tgt, dest), (p, pre), (q, post)):
        row.update(change or {})
    members = [power_on_member(total, [0, 1, 3], [1]), src, tgt, p, q, w, all_states_member()]
    if price is None:
        price = pot_v3(div0=1, slot0=slot_bin(POT_UP, 1, 0, 1, 0, 65535),
                       lim0=499) if affine else pot_v3()
    pots = [pot_v3(), price, other_price or price] + [pot_v3()] * 4
    if extra:
        members += [dict(src, **extra)]
        pots += [price]
    cert = pack_cert_v3(total, [(3, 1, 255)], members, pots, all_states_idx=6,
                        max_nodes=cap, require_dmc_silent=True)
    return rom, cert


class LiftV3Tests(unittest.TestCase):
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

    def test_v1_and_v2_roundtrip_through_v3(self):
        # v1 cert
        rom1, loop_pc = std_reset()
        rom1_img = make_rom(rom1, bytes([0xE6, 0x00, 0x40]))
        m0 = power_on_member(1, [0], [1])
        m1 = all_states_member()
        # Pack minimal v1 manually via v2 header with version=1 & no pots:
        v2_bytes, expected_t = build_toy_v2_cert(400)
        res_v2 = run_v3(make_toy_rom(400, v=4), v2_bytes)
        self.assertAccepted(res_v2, expected_t)
        # Also v1 through v3: build from test_liftcheck.pack_cert
        from tests.test_liftcheck import pack_cert
        v1_bytes = pack_cert(
            1, [(0x0000, 0x01, 0xFF)], [m0, m1],
            init_member=0, all_states_idx=1,
        )
        res_v1 = run_v3(rom1_img, v1_bytes)
        self.assertAccepted(res_v1, 1)

    def test_routine_frame(self):
        for affine, total in ((False, 2), (True, 500)):
            with self.subTest(affine=affine):
                pair = routine_case(affine=affine)
                self.assertAccepted(run_v3(*pair, args=("--contracts", "1")), total)
                self.assertAccepted(run_v3(*pair), total)

    def test_routine_cache_and_write_set(self):
        opt = ("--contracts", "1")
        # A second caller uses the same proof, but keeps different RAM.
        _, pc = std_reset()
        other = nmi_member(1, pc, [(3, 0, 255), (90, 42, 255)], [1])["ram"]
        self.assertAccepted(run_v3(*routine_case(extra=dict(ram=other)), args=opt), 2)
        for name, change in (
            ("mirror", dict(body="a9 07 8d 10 18 60")),
            ("rmw", dict(body="e6 10 60")),
            ("indexed", dict(body="a2 01 9d 0f 10 60")),
            ("nested", dict(body="20 54 80 60 48 68 60", writes=range(0x1F8, 0x1FD))),
            ("both branches", dict(body="90 02 85 10 60")),
            ("dma time", dict(body="8d 14 40 60", post=dict(min_until_tick=19470))),
        ):
            with self.subTest(name=name):
                self.assertAccepted(run_v3(*routine_case(**change), args=opt), 2)
        # The previous checker can step this call without the hint. With
        # summaries enabled its incomplete W must be rejected.
        missing = routine_case(writes=[0x1FB, 0x1FC])
        self.assertAccepted(run_v3(*missing), 2)
        self.assertRejected(run_v3(*missing, args=opt))

    def test_accumulator_partition(self):
        # On an arbitrary byte AND #7 admits all eight values. Both
        # the accumulator and its flags must reach the same successor.
        def check(mask=7, missing=None, args=("--acc-at", "8000"), direct=False):
            rom = make_rom(bytes([0x29, mask, 0x4C, 0, 0x80]), bytes([0x40]))
            values = [k for k in range(256) if k & mask == k and k != missing]
            first = power_on_member(1000, [3], list(range(1, len(values) + 1)))
            first.update(a=(0, 0), p=(4, 4), vblank=TB_ANY, kind=KIND_UNTIL_PC, stop_pc=0x8002)
            ms = [first]
            for v in values:
                flags = 4 | (2 if v == 0 else 0) | (v & 128)
                ms.append(dict(first, pc=0x8002, stop_pc=0x8000, a=(v, 255),
                               p=(flags, 0x86), default_targets=[0]))
            ms.append(all_states_member())
            data = pack_cert_v3(1000, [(3, 1, 255)], ms, [pot_v3()] * len(ms),
                                require_dmc_silent=True)
            return run_v3(rom, data, subcmd=None if direct else "check-v3", args=args)

        self.assertAccepted(check(), 1000)
        self.assertAccepted(check(direct=True), 1000)
        self.assertAccepted(check(mask=255), 1000)
        self.assertAccepted(check(args=("--carry-at", "adc-sbc", "--acc-at", "8000")), 1000)
        self.assertAccepted(check(args=("--acc-at", "8000,8002", "--carry-at", "8000")), 1000)
        for lost in (0, 1, 4, 7):
            self.assertRejected(check(missing=lost))
        self.assertRejected(check(mask=255, missing=255))
        self.assertRejected(check(args=()))
        self.assertRejected(check(args=("--acc-at", "8002")))
        for invalid in ("", "auto", "8000,8000", "10000", "0,"):
            self.assertRejected(check(args=("--acc-at", invalid)))
        duplicate = check(args=("--acc-at", "8000", "--acc-at", "8002"))
        self.assertEqual((duplicate.returncode, duplicate.stdout), (2, ""))
        self.assertIn("--acc-at", duplicate.stderr)

    def test_block_proves_both_branches_and_preservation(self):
        # Both BCS arms must reach the same assertion at $8006. The
        # shorter arm preserves $10, the longer one writes 7 there.
        def check(code="b0 04 a9 07 85 10", writes=(16,), post=None, short=False,
                  reuse=False, cap=64, contracts=True, cost=100000):
            rom = make_rom(bytes.fromhex(code + " ea 4c 00 80"), bytes.fromhex("40"))
            dest = 0x8000 + len(bytes.fromhex(code))
            call = [5, 2, 3, 4, 1]
            src = power_on_member(cost, [3, 90], call if short else call + [5])
            src.update(kind=KIND_UNTIL_PC, vblank=TB_ANY, stop_pc=dest, p=(4, 4), a=(0, 0))
            back = dict(src, pc=dest, stop_pc=0x8000, default_targets=[0])
            pre = dict(src, h=0, kind=KIND_ZERO, default_targets=[], stop_pc=0, aux0=0,
                       ram=[(3, 0, 255)])
            q = dict(pre, pc=dest, ram=[])
            q.update(post or {})
            w = dict(all_states_member(), ram=[(i, 0, 255) for i in writes])
            rows = [src, back, pre, q, w, all_states_member()]
            if reuse:
                rows.append(dict(src, default_targets=call))
            cert = pack_cert_v3(cost, [(3, 1, 255)], rows, [pot_v3()] * len(rows),
                                all_states_idx=5, max_nodes=cap, require_dmc_silent=True)
            return run_v3(rom, cert, args=("--contracts", "1") if contracts else ())

        self.assertAccepted(check(), 100000)
        self.assertAccepted(check(contracts=False), 100000)
        for change in (dict(writes=()), dict(writes=(16, 90)),
                       dict(post=dict(ram=[(16, 7, 255)])), dict(post=dict(ram=[(16, 0, 255)])),
                       dict(post=dict(s=(0xFC, 255))), dict(cap=1), dict(short=True),
                       dict(reuse=True), dict(post=dict(pc=0x8000))):
            with self.subTest(change=change):
                self.assertRejected(check(**change))

    def test_block_can_end_inside_call(self):
        # A JSR changes S. The following inline row must have enough
        # stack information to check the rest of the body and the RTS.
        _, pc = std_reset()
        stack = [(0x1FB, 0x42, 255), (0x1FC, 0x80, 255)]
        ram = nmi_member(1, pc, [(3, 0, 255), *stack], [1])["ram"]
        case = dict(caller=dict(stop_pc=0x8050, default_targets=[6, 3, 4, 5, 2, 6]),
                    dest=dict(pc=0x8050, s=(0xFA, 255), ram=ram))
        opt = ("--contracts", "1")
        post = dict(pc=0x8050, s=(0xFA, 255), ram=stack)
        self.assertAccepted(run_v3(*routine_case(**case, post=post), args=opt), 2)
        for changed in (dict(post, ram=stack[:1]), dict(post, s=(0xFC, 255))):
            self.assertRejected(run_v3(*routine_case(**case, post=changed), args=opt))

    def test_routine_tick_closure(self):
        # The reset loop has NMI disabled but can tick anywhere, including
        # just before RTS. No amount of waiting can set the goal byte.
        rom = make_rom(bytes.fromhex("20 06 80 4c 00 80 ea 60"), bytes.fromhex("40"))

        def check(**more):
            height = 1000000
            src = power_on_member(height, [3], [5, 2, 3, 4, 1])
            src.update(kind=KIND_UNTIL_PC, vblank=TB_ANY, stop_pc=0x8003)
            back = dict(src, pc=0x8003, stop_pc=0x8000, default_targets=[0])
            pre = dict(src, h=0, kind=KIND_ZERO, default_targets=[], stop_pc=0, aux0=0)
            post = dict(pre, pc=0x8003, ram=[])
            pre.update(more)
            w = dict(all_states_member(), ram=[(0x1FC, 0, 255), (0x1FD, 0, 255)])
            rows = [src, back, pre, post, w, all_states_member()]
            cert = pack_cert_v3(height, [(3, 1, 255)], rows, [pot_v3()] * len(rows),
                                require_dmc_silent=True)
            return run_v3(rom, cert, args=("--contracts", "1"))

        self.assertAccepted(check(), 1000000)
        self.assertRejected(check(nmi_enabled=TB_ANY))
        self.assertRejected(check(vblank=TB_FALSE))
        self.assertRejected(check(min_until_tick=1))

    def test_routine_loops_with_unknown_count(self):
        # Every loop here repeats while an unknown byte is nonzero, so no
        # number of turns bounds it. The rows must close on earlier rows.
        def check(code, writes=(), cap=64):
            rom = make_rom(bytes.fromhex("20 06 80 4c 00 80" + code), bytes.fromhex("40"))
            height = 1000000
            wide = dict(vblank=TB_ANY, a=(0, 0), x=(0, 0), y=(0, 0), p=(4, 4), ram=[(3, 0, 255)])
            src = power_on_member(height, [3], [5, 2, 3, 4, 1])
            src.update(wide, kind=KIND_UNTIL_PC, stop_pc=0x8003)
            back = dict(src, pc=0x8003, stop_pc=0x8000, default_targets=[0])
            pre = dict(src, h=0, kind=KIND_ZERO, default_targets=[], stop_pc=0, aux0=0)
            post = dict(pre, pc=0x8003)
            w = dict(all_states_member(), ram=[(a, 0, 255) for a in (*writes, 0x1FC, 0x1FD)])
            rows = [src, back, pre, post, w, all_states_member()]
            cert = pack_cert_v3(height, [(3, 1, 255)], rows, [pot_v3()] * len(rows),
                                max_nodes=cap, require_dmc_silent=True)
            return run_v3(rom, cert, args=("--contracts", "1"))

        # LDA $20 / BNE back / RTS needs the JSR and one row for each.
        wait = "a5 20 d0 fc 60"
        self.assertAccepted(check(wait, cap=4), 1000000)
        self.assertRejected(check(wait, cap=3))
        # INC $21 inside the loop is a write on every turn.
        count = "e6 21 a5 20 d0 fa 60"
        self.assertAccepted(check(count, [0x21]), 1000000)
        self.assertRejected(check(count))
        # X stays zero, or counts down from zero and stores the goal value
        # one only after 255 turns. Closing the loop must not hide that.
        self.assertAccepted(check("a2 00 86 03 ea a5 20 d0 f9 60", [3]), 1000000)
        self.assertRejected(check("a2 00 86 03 ca a5 20 d0 f9 60", [3], cap=4096))

    def test_routine_sparse_clear(self):
        # 63 stores with a known Y, at stride four. Neither the stack nor
        # bytes between the stores are part of the cleared region.
        body = "a0 04 a9 f8 99 00 02 c8 c8 c8 c8 d0 f7 60"
        writes = [0x1FB, 0x1FC, *range(0x204, 0x300, 4)]
        args = ("--contracts", "1")
        post = dict(a=(248, 255), y=(0, 255), ram=[(0x204, 248, 255), (0x2FC, 248, 255)])
        for footprint in (writes, [0x1FB, 0x1FC, *range(0x200, 0x300)]):
            pair = routine_case(body, footprint, post=post, cap=382)
            self.assertAccepted(run_v3(*pair, args=args), 2)
        for change in (dict(writes=writes[:-1]), dict(writes=writes, cap=381),
                       dict(writes=writes, post=dict(ram=[(0x205, 248, 255)]))):
            self.assertRejected(run_v3(*routine_case(body, **change), args=args))

    def test_routine_rejects_incomplete_proofs(self):
        bad = {
            "caller omitted by P": dict(pre=dict(x=(99, 255))),
            "reuse mismatched SP": dict(extra=dict(s=(0xFD, 255))),
            "reuse underfunded": dict(extra=dict(h=2)),
            "wrong return PC": dict(post=dict(pc=0x8044)),
            "wrong return SP": dict(post=dict(s=(0xFB, 255))),
            "early exit": dict(body="4c 43 80"),
            "unbalanced push": dict(body="48 60", writes=range(0x1FA, 0x1FD)),
            "missing push": dict(body="48 68 60"),
            "missing JSR low": dict(writes=[0x10, 0x1FC]),
            "missing JSR high": dict(writes=[0x10, 0x1FB]),
            "mirror": dict(body="8d 11 18 60"),
            "indexed": dict(body="a2 02 9d 0f 10 60"),
            "rmw": dict(body="e6 11 60"),
            "conditional store": dict(body="90 02 85 11 60"),
            "incorrect post": dict(post=dict(ram=[(0x10, 6, 255)])),
            "deadline": dict(post=dict(min_until_tick=20000)),
            "short timer": dict(pre=dict(min_until_tick=6)),
            "pending NMI": dict(pre=dict(nmi_pending=TB_ANY)),
            "IRQ": dict(pre=dict(p=(0, 0))),
            "DMC": dict(body="a9 10 8d 15 40 60"),
            "PPU control": dict(body="a9 00 8d 00 20 60"),
            "controller strobe": dict(body="a9 01 8d 16 40 60"),
            "DMA": dict(body="8d 14 40 60", post=dict(min_until_tick=19984)),
            "goal transient": dict(body="a9 01 85 03 a9 00 85 03 60",
                                   writes=[3, 0x1FB, 0x1FC], post=dict(ram=[(3, 0, 255)])),
            "goal unknown": dict(pre=dict(ram=[])),
            "overlap low byte": dict(affine=True, writes=[0, 0x10, 0x1FB, 0x1FC]),
            "overlap high byte": dict(affine=True, writes=[1, 0x10, 0x1FB, 0x1FC]),
            "different price": dict(affine=True, other_price=pot_v3()),
            "wrong target": dict(caller=dict(default_targets=[6, 3, 4, 5, 6])),
            "missing Q": dict(caller=dict(default_targets=[6, 3, 2, 5, 2])),
            "entry not started": dict(caller=dict(started=TB_ANY)),
        }
        for name, change in bad.items():
            with self.subTest(name=name):
                self.assertRejected(run_v3(*routine_case(**change), args=("--contracts", "1")))

    def test_routine_rejection_location(self):
        # The failed check should identify the caller and the interior
        # instruction. A reused contract can also fail at another caller.
        cases = [
            ("write set", 1, "8052", dict(writes=[0x1FB, 0x1FC])),
            ("postcondition", 1, "8054", dict(post=dict(ram=[(0x10, 6, 255)]))),
            ("interrupt", 1, "8040", dict(pre=dict(nmi_pending=TB_ANY))),
            ("precondition", 7, "8040", dict(extra=dict(s=(0xFD, 255)))),
            ("goal", 1, "8040", dict(pre=dict(ram=[]))),
            ("watched byte written", 1, "8040", dict(affine=True, writes=[1, 0x10, 0x1FB, 0x1FC])),
        ]
        for stage, row, site, change in cases:
            with self.subTest(stage=stage):
                result = run_v3(*routine_case(**change), args=("--contracts", "1"))
                self.assertRejected(result)
                self.assertIn(f"[contract {stage} table=0 row={row} pc=${site} node=", result.stderr)

    def test_indexed_writes_preserve_disjoint_words(self):
        # The recurring row knows nothing about $00:$01. Its whole
        # [0,65535] interval must survive by a relation to the entry word.
        reset, pc = std_reset()
        members = [
            power_on_member(500, [0, 1, 3], [1]),
            nmi_member(0, pc, [(3, 0, 0xFF)], [1, 2]),
            all_states_member(),
        ]
        pot = pot_v3(div0=1, slot0=slot_bin(POT_UP, 1, 0, 1, 0, 65535), lim0=499)
        cert = pack_cert_v3(500, [(3, 1, 0xFF)], members, [pot_v3(), pot, pot_v3()])
        # LDA $60 / AND #3 gives an abstract offset in [0,3].
        x = "a5 60 29 03 aa "
        y = "a5 60 29 03 a8 "
        # STA ($10),Y with $10 in [0,3], high byte $11 and Y exact.
        ptr = "a5 60 29 03 85 10 a9 07 85 11 a0 "
        # STA ($0D,X) with X=3 reads its pointer at $10 and $11.
        ind_x = "a9 08 85 11 a2 03 a9 "
        cases = [
            ("zpx", x + "95 fc", x + "95 fd"),
            ("zpx_rmw", x + "f6 fc", x + "f6 fd"),
            ("zpy", y + "96 fc", y + "96 fd"),
            ("abx", x + "9d fc 07", x + "9d fd 07"),
            ("abx_rmw", x + "fe fc 0f", x + "fe fd 0f"),
            ("aby", y + "99 fc 17", y + "99 fd 17"),
            ("abx_full", "9d 00 04", "9d 01 07"),
            ("abx_wrap", "a2 05 9d ff ff", "a2 02 9d ff ff"),
            ("izx", ind_x + "02 85 10 81 0d", ind_x + "01 85 10 81 0d"),
            ("izy", ptr + "fc 91 10", ptr + "fd 91 10"),
        ]
        for mode, clean, alias in cases:
            for passes, code in [(True, clean), (False, alias)]:
                with self.subTest(mode=mode, disjoint=passes):
                    result = run_v3(make_rom(reset, bytes.fromhex(code + " 40")), cert)
                    if passes:
                        self.assertAccepted(result, 500)
                    else:
                        self.assertRejected(result)
                        self.assertIn("condition 2", result.stderr)

    def test_pc_index_matches_the_linear_worklist(self):
        # Constant prices have identical v2/v3 semantics. V2 still
        # searches the whole worklist. V3 has four rows at the same
        # NMI vector, nine X values at the loop PC and two distinct
        # instructions whose addresses map to the same bucket.
        from tests.test_liftcheck import counter_rom
        from tests.test_liftcheck_pot import pack_cert_v2, pot_const

        def game(n):
            rom = bytearray(counter_rom(n))
            rom[16+0x1040:16+0x104d] = rom[16+0x40:16+0x4d]
            # LDX #9 / DEX / BNE back to DEX / JMP $9040
            rom[16+0x40:16+0x48] = bytes.fromhex("a2 09 ca d0 fd 4c 40 90")
            return bytes(rom)

        for n, cap, omit, ok in ((5, 256, False, True), (4, 256, False, False),
                                 (5, 256, True, False), (5, 8, False, False)):
            with self.subTest(n=n, cap=cap, omit=omit):
                rows = [power_on_member(5, [0, 1], [1])]
                for c in range(4):
                    dest = 5 if omit and c == 1 else 2 + c
                    rows.append(nmi_member(4-c, 0x8009, [(0, c, 255), (1, 0, 255)], [dest]))
                rows.append(all_states_member())
                args = (5, [(1, 1, 255)], rows)
                linear = pack_cert_v2(*args, [pot_const()] * len(rows), max_nodes=cap)
                indexed = pack_cert_v3(*args, [pot_v3()] * len(rows), max_nodes=cap)
                a, b = (run_v3(game(n), data) for data in (linear, indexed))
                self.assertEqual((a.returncode, a.stdout, a.stderr), (b.returncode, b.stdout, b.stderr))
                if ok:
                    self.assertAccepted(b, 5)
                else:
                    self.assertRejected(b)

    def test_commuted_adc_carry_across_the_low_byte(self):
        # Track a whole interval of 16-bit positions over a repeated
        # update. A is the addend, the low byte is the memory operand.
        reset, pc = std_reset()
        def trial(addend, carry=0x18, low="65 00", second="69 00"):
            body = bytes.fromhex(
                f"{addend} 98 {carry:02x} {low} 85 00 85 20 a5 01 {second} 85 01 "
                "a5 01 c9 03 90 0c d0 06 a5 00 c9 e8 90 04 a9 01 85 03 40"
            )
            return run_v3(make_rom(reset, body), cert)

        # The goal can be raised one instruction before the next tick.
        # A price floor((999-x)/2) is zero at x >= 998.
        rows = [
            power_on_member(500, [0, 1, 3], [1]),
            nmi_member(0, pc, [(3, 0, 0xFF)], [1, 2]),
            all_states_member(),
        ]
        pot = pot_v3(div0=2, slot0=slot_bin(POT_UP, 1, 0, 1, 0, 999), lim0=999)
        cert = pack_cert_v3(500, [(3, 1, 0xFF)], rows, [pot_v3(), pot, pot_v3()])
        self.assertAccepted(trial("a0 02"), 500)                       # zero page
        self.assertAccepted(trial("a0 02", low="6d 00 08"), 500)     # RAM mirror
        self.assertRejected(trial("a0 03"))                           # +3 exceeds the slope
        self.assertRejected(trial("a0 02", carry=0x38))               # SEC
        self.assertRejected(trial("a0 02", low="6d 00 01"))         # different byte
        self.assertRejected(trial("a0 02", second="69 01"))         # +258
        self.assertRejected(trial("a4 20"))                           # unrestricted addend

    def test_slot_interval_common_bits_at_member_entry(self):
        # Only the interval constrains these bytes at the NMI. Any missing
        # high bit permits a path to the goal before the next tick.
        def trial(lo, hi, width, addr, mask, want, second=False, initial=None):
            value = lo if initial is None else initial
            reset, pc = std_reset([(i, (value >> (8*i)) & 255) for i in range(width)])
            body = bytes([0xa5, addr, 0x29, mask, 0xc9, want, 0xf0, 4,
                          0xa9, 1, 0x85, 3, 0x40])
            rows = [
                power_on_member(2, [0, 1, 2, 3], [1]),
                nmi_member(1, pc, [(3, 0, 255)], [2]),
                all_states_member(),
            ]
            # Zero slope over the slot domain isolates the interval check.
            a0, a1, a2 = {1: (65535, 0, 65535), 2: (65535, 0, 1), 3: (0, 1, 2)}[width]
            slot = slot_bin(POT_UP, 1, a1, a2, lo, hi, a0=a0)
            if second:
                zero = slot_bin(POT_UP, 1, 3, WORD_8BIT, 0, 0)
                pot = pot_v3(COMB_ADD, div0=1, slot0=zero, slot1=slot)
            else:
                pot = pot_v3(div0=1, slot0=slot)
            data = pack_cert_v3(2, [(3, 1, 255)], rows, [pot_v3(), pot, pot_v3()])
            return run_v3(make_rom(reset, body), data)

        self.assertAccepted(trial(40, 42, 1, 0, 0xf8, 40), 2)
        self.assertAccepted(trial(0x128e, 0x1290, 2, 1, 255, 0x12), 2)
        self.assertAccepted(trial(0x128e, 0x1290, 2, 0, 0xe0, 0x80), 2)
        for addr, mask, value in [(0, 0xfc, 40), (1, 255, 2), (2, 255, 1)]:
            self.assertAccepted(trial(0x010228, 0x01022b, 3, addr, mask, value), 2)
        self.assertAccepted(trial(40, 42, 1, 0, 0xf8, 40, second=True), 2)
        # Matching endpoints do not imply that an interior bit is fixed.
        self.assertRejected(trial(40, 42, 1, 0, 1, 0, initial=41))
        self.assertRejected(trial(255, 256, 2, 0, 0x80, 0x80, initial=256))
        self.assertRejected(trial(0xffff, 0x10000, 3, 1, 0x80, 0x80, initial=0x10000))
        self.assertRejected(trial(40, 42, 1, 0, 0xf8, 40, initial=48))

    def test_indexed_word_with_carried_signed_addend(self):
        # A low-byte split gives both possible carries from an untracked
        # fractional part. The middle byte can wrap and the high byte
        # has to include the corresponding carry or borrow. Using X=3
        # also wraps the effective address at the zero-page boundary.
        def trial(lo, hi, carry="18", backwards=False, index="a2 03", between="", low_store="95 fd", save=False):
            initial = 1256 if backwards else 0
            reset, pc = std_reset([(0, initial & 255), (1, initial >> 8)])
            finish = ("a5 01 c9 01 b0 04" if backwards else
                      "a5 01 c9 03 90 0c d0 06 a5 00 c9 e8 90 04")
            spill, pop = ("a9 00 2a 48 6a", "68") if save else ("", "")
            body = bytes.fromhex(
                f"{index} a9 {lo} 85 10 a9 {hi} 85 11 {carry} {spill} "
                f"b5 fd 65 10 {low_store} {between} b5 fe 65 11 95 fe {pop} "
                f"{finish} a9 01 85 03 40"
            )
            rows = [
                power_on_member(500, [0, 1, 3], [1]),
                nmi_member(0, pc, [(3, 0, 0xff)], [1, 2]),
                all_states_member(),
            ]
            if backwards:
                pot = pot_v3(div0=2, slot0=slot_bin(POT_DOWN, 1, 0, 1, 256, 1256), lim0=256)
            else:
                pot = pot_v3(div0=2, slot0=slot_bin(POT_UP, 1, 0, 1, 0, 999), lim0=999)
            data = pack_cert_v3(500, [(3, 1, 255)], rows, [pot_v3(), pot, pot_v3()])
            return run_v3(make_rom(reset, body), data)

        self.assertAccepted(trial("02", "00"), 500)
        self.assertAccepted(trial("01", "00", "38"), 500)
        self.assertAccepted(trial("01", "00", "38", save=True), 500)
        self.assertAccepted(trial("fe", "ff", backwards=True), 500)
        self.assertAccepted(trial("fe", "ff", backwards=True, save=True), 500)
        self.assertAccepted(trial("fd", "ff", "38", backwards=True), 500)
        self.assertAccepted(trial("ff", "ff", "38"), 500)  # exact cancellation
        self.assertRejected(trial("02", "00", "38"))       # +3
        self.assertRejected(trial("02", "00", between="18"))  # discarded carry
        self.assertRejected(trial("02", "00", between="38"))  # forced page increment
        self.assertRejected(trial("00", "ff"))                 # -256 at the lower boundary
        self.assertRejected(trial("02", "00", "38", save=True))
        self.assertRejected(trial("fe", "00"))                 # missing sign extension
        self.assertRejected(trial("fd", "ff", backwards=True))  # -3
        self.assertRejected(trial("02", "00", index="a6 22"))  # arbitrary alias
        self.assertRejected(trial("02", "00", low_store="95 fe"))

    def test_ranged_adc_charges_the_largest_possible_step(self):
        reset, pc = std_reset()
        rows = [power_on_member(500, [0, 1, 3], [1]),
                nmi_member(0, pc, [(3, 0, 255)], [1, 2]), all_states_member()]

        def run(addend, lo="65 00", carry="18", div=3, lim=1499, top=1499):
            # A = Y. Add to the low byte, store a copy, then settle
            # the carry into the high byte. Win on reaching 1500.
            body = bytes.fromhex(
                f"a5 60 {addend} a8 98 {carry} {lo} 85 00 85 20 a5 01 69 00 85 01 "
                "a5 01 c9 05 90 0c d0 06 a5 00 c9 dc 90 04 a9 01 85 03 40"
            )
            pot = pot_v3(div0=div, slot0=slot_bin(POT_UP, 1, 0, 1, 0, top), lim0=lim)
            cert = pack_cert_v3(500, [(3, 1, 255)], rows, [pot_v3(), pot, pot_v3()])
            return run_v3(make_rom(reset, body), cert)

        self.assertAccepted(run("29 03"), 500)                     # 0 to 3
        self.assertAccepted(run("29 03", lo="6d 00 08"), 500)     # mirror
        self.assertAccepted(run("29 02"), 500)                     # 0 or 2
        self.assertAccepted(run("29 02 09 01"), 500)               # 1 or 3
        self.assertRejected(run("29 03", div=2))                   # 3 too fast
        self.assertRejected(run("29 03", top=1494))                # uncovered high end
        self.assertRejected(run("29 03", carry="38"))              # carry makes 4
        self.assertRejected(run("29 07"))                          # 0 to 7
        self.assertRejected(run("29 03", lo="6d 00 01"))          # different byte

    def test_rational_slope_constant_size_and_mutations(self):
        sizes = []
        for P in (400, 4000, 20003):
            rom, loop_pc = make_rational_slope_rom(P)
            # Goal fires inside NMI (before EvTick) when w + step >= P, so pot must be 0
            # at w = P - 2 (even) and w = P - 3 (odd):
            #   even: L = 2*P - 1 -> at w=P-2: (2*P - 1 - 2*(P-2)) // 5 = 3 // 5 = 0
            #   odd:  L = 2*P - 2 -> at w=P-3: (2*P - 2 - 2*(P-3)) // 5 = 4 // 5 = 0
            #   even -> odd (w+2): 2*P-1-2w <= 2*P-2-2(w+2)+5 = 2*P-1-2w (EXACT!)
            #   odd -> even (w+3): 2*P-2-2w <= 2*P-1-2(w+3)+5 = 2*P-2-2w (EXACT!)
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
            cert = pack_cert_v3(t_bound, [(3, 1, 0xFF)], members, pots)
            sizes.append(len(cert))
            self.assertAccepted(run_v3(rom, cert), t_bound)
        self.assertEqual(len(set(sizes)), 1)

        # Off-by-one slope (div0 = 4 instead of 5) must be rejected!
        P = 400
        rom, loop_pc = make_rational_slope_rom(P)
        t_bad = 1 + (2 * P - 1) // 4
        members = [
            power_on_member(t_bad, [0, 1, 2, 3], [1]),
            nmi_member(0, loop_pc, [(2, 0, 0xFF), (3, 0, 0xFF)], [2, 3]),
            nmi_member(0, loop_pc, [(2, 1, 0xFF), (3, 0, 0xFF)], [1, 3]),
            all_states_member(),
        ]
        pots_bad_slope = [
            pot_v3(),
            pot_v3(comb_mode=COMB_SINGLE, div0=4, slot0=slot_bin(POT_UP, 2, 0, 1, 0, P - 1), lim0=2 * P - 1),
            pot_v3(comb_mode=COMB_SINGLE, div0=4, slot0=slot_bin(POT_UP, 2, 0, 1, 0, P - 1), lim0=2 * P - 2),
            pot_v3(),
        ]
        self.assertRejected(run_v3(rom, pack_cert_v3(t_bad, [(3, 1, 0xFF)], members, pots_bad_slope)))

        # Zero denominator must be rejected!
        pots_zero_div = [
            pot_v3(),
            pot_v3(comb_mode=COMB_SINGLE, div0=0, slot0=slot_bin(POT_UP, 2, 0, 1, 0, P - 1), lim0=2 * P - 1),
            pot_v3(comb_mode=COMB_SINGLE, div0=5, slot0=slot_bin(POT_UP, 2, 0, 1, 0, P - 1), lim0=2 * P - 2),
            pot_v3(),
        ]
        self.assertRejected(run_v3(rom, pack_cert_v3(1, [(3, 1, 0xFF)], members, pots_zero_div)))

        # Unequal-slope E2c-Endpoints: member 1 ($02=0, slope 1/2, L=198, [0, 200]) ->
        # member 2 ($02=1, slope 1/3, L=300, [0, 299]).
        # At w=0: m1=99, m2(2)=(300-2)//3=99 -> 99 <= 99 + 1; at w=200: m1=0, m2(202)=32.
        # At goal w=298 -> 300: m2(298) = (300-298)//3 = 0 (clean before EvTick!).
        rom_u, loop_u = std_reset()
        nmi_u = bytes([
            0x18, 0xA5, 0x00, 0x69, 0x02, 0x85, 0x00, 0x90, 0x02, 0xE6, 0x01,
            0xA5, 0x02, 0xD0, 0x03,
            0xE6, 0x02, 0x40,
            0xA5, 0x01, 0xC9, 0x01, 0x90, 0x0C, 0xD0, 0x06,
            0xA5, 0x00, 0xC9, 0x2C, 0x90, 0x04,
            0xA9, 0x01, 0x85, 0x03, 0x40,
        ])
        rom_u_img = make_rom(rom_u, nmi_u)
        m_u = [
            power_on_member(100, [0, 1, 2, 3], [1]),
            nmi_member(0, loop_u, [(2, 0, 0xFF), (3, 0, 0xFF)], [2]),
            nmi_member(0, loop_u, [(2, 1, 0xFF), (3, 0, 0xFF)], [2, 3]),
            all_states_member(),
        ]
        p_u_ok = [
            pot_v3(),
            pot_v3(comb_mode=COMB_SINGLE, div0=2, slot0=slot_bin(POT_UP, 1, 0, 1, 0, 200), lim0=198),
            pot_v3(comb_mode=COMB_SINGLE, div0=3, slot0=slot_bin(POT_UP, 1, 0, 1, 0, 299), lim0=300),
            pot_v3(),
        ]
        self.assertAccepted(run_v3(rom_u_img, pack_cert_v3(100, [(3, 1, 0xFF)], m_u, p_u_ok)), 100)
        p_u_bad = list(p_u_ok)
        p_u_bad[2] = pot_v3(comb_mode=COMB_SINGLE, div0=3, slot0=slot_bin(POT_UP, 1, 0, 1, 0, 299), lim0=290)
        self.assertRejected(run_v3(rom_u_img, pack_cert_v3(100, [(3, 1, 0xFF)], m_u, p_u_bad)))

    def test_comb_add_and_swapped_operands_and_overlapping_slots(self):
        # 1. Coupled COMB_ADD + swapped operands between members 1 and 2!
        P, B = 400, 100
        rom, loop_pc = make_comb_add_rom(P, B)
        # While $02 > 0: w0 += 2 (clamped at P), w1 -= 1.
        # Potential phi = floor((P - 1 - w0 + 2*w1) / 4):
        #   at w0=P-2, w1=1 (goal fires before EvTick): (399 - 398 + 2) // 4 = 3 // 4 = 0!
        #   while w1 >= 2: num drops by 2 + 2 = 4 (or 0 + 2 = 2 when clamped at w0>=P) -> wait:
        #   when w0 >= P, w0' = w0 (delta = 0), so (P-1 - w0 + 2*w1)/4 drops by 2/4 <= 1!
        # Once $02 == 0: w0 += 2, phi = floor((P - 1 - w0) / 2).
        t_bound = 1 + (P - 1 + 2 * B) // 4
        members = [
            power_on_member(t_bound, [0, 1, 2, 3], [1]),
            nmi_member(0, loop_pc, [(3, 0, 0xFF)], [2, 3, 4]),
            nmi_member(0, loop_pc, [(3, 0, 0xFF)], [1, 3, 4]),
            nmi_member(0, loop_pc, [(3, 0, 0xFF)], [3, 4]),
            all_states_member(),
        ]
        s_pos = slot_bin(POT_UP, 1, 0, 1, 0, P + 1)
        s_cnt = slot_bin(POT_DOWN, 2, 2, WORD_8BIT, 1, B)
        pots = [
            pot_v3(),
            pot_v3(comb_mode=COMB_ADD, div0=4, slot0=s_pos, slot1=s_cnt, lim0=P - 1, lim1=0),
            pot_v3(comb_mode=COMB_ADD, div0=4, slot0=s_cnt, slot1=s_pos, lim0=P - 1, lim1=0),
            pot_v3(comb_mode=COMB_SINGLE, div0=2, slot0=slot_bin(POT_UP, 1, 0, 1, 0, P + 1), lim0=P - 1),
            pot_v3(),
        ]
        self.assertAccepted(run_v3(rom, pack_cert_v3(t_bound, [(3, 1, 0xFF)], members, pots)), t_bound)
        # Claiming T + 1 must be rejected
        members[0]["h"] = t_bound + 1
        self.assertRejected(run_v3(rom, pack_cert_v3(t_bound + 1, [(3, 1, 0xFF)], members, pots)))

        # 2. Overlapping slots: slot0 = 16-bit $00:$01, slot1 = 8-bit $00 (shared byte $00)!
        reset_o, loop_o = std_reset()
        nmi_o2 = bytes([
            0x18, 0xA5, 0x00, 0x69, 0x01, 0x85, 0x00, 0x90, 0x02, 0xE6, 0x01,
            0xA5, 0x01, 0xC9, 0x00, 0xD0, 0x06,
            0xA5, 0x00, 0xC9, 200, 0x90, 0x04,
            0xA9, 0x01, 0x85, 0x03, 0x40,
        ])
        rom_o2 = make_rom(reset_o, nmi_o2)
        # At w = 199 -> 200 (goal fires before EvTick): (399 - 199 - 199) // 2 = 0!
        # At w = 0: 399 // 2 = 199 -> t = 1 + 199 = 200!
        m_o = [
            power_on_member(200, [0, 1, 3], [1]),
            nmi_member(0, loop_o, [(3, 0, 0xFF)], [1, 2]),
            all_states_member(),
        ]
        p_o = [
            pot_v3(),
            pot_v3(
                comb_mode=COMB_ADD, div0=2,
                slot0=slot_bin(POT_UP, 1, 0, 1, 0, 199),
                slot1=slot_bin(POT_UP, 1, 0, WORD_8BIT, 0, 199),
                lim0=399, lim1=0,
            ),
            pot_v3(),
        ]
        self.assertAccepted(run_v3(rom_o2, pack_cert_v3(200, [(3, 1, 0xFF)], m_o, p_o)), 200)

    def test_comb_max_and_swapped_and_undercount_rejected(self):
        P, Q = 1000, 800
        rom, loop_pc = make_comb_max_rom(P, Q)
        # True time: max(ceil(P/2) = 500, Q = 800) = 800 (NMI 800 sets goal before EvTick!).
        # lim0 = P - 1, lim1 = Q - 1 -> at (w0=P-2, w1=Q-1) pot = max(0, 0) = 0; at (0, 0) pot = 799!
        t_bound = 800
        s0 = slot_bin(POT_UP, 1, 0, 1, 0, P + 1)
        s1 = slot_bin(POT_UP, 1, 2, 3, 0, Q + 1)
        members = [
            power_on_member(t_bound, [0, 1, 2, 3, 4], [1]),
            nmi_member(0, loop_pc, [(4, 0, 0xFF)], [2, 3]),
            nmi_member(0, loop_pc, [(4, 0, 0xFF)], [1, 3]),
            all_states_member(),
        ]
        pots = [
            pot_v3(),
            pot_v3(comb_mode=COMB_MAX, div0=2, div1=1, slot0=s0, slot1=s1, lim0=P - 1, lim1=Q - 1),
            pot_v3(comb_mode=COMB_MAX, div0=1, div1=2, slot0=s1, slot1=s0, lim0=Q - 1, lim1=P - 1),
            pot_v3(),
        ]
        self.assertAccepted(run_v3(rom, pack_cert_v3(t_bound, [(4, 1, 0xFF)], members, pots)), t_bound)

        # Overclaiming max term (lim1 = Q + 1 -> claims 802) must be rejected!
        pots_bad = list(pots)
        pots_bad[1] = pot_v3(comb_mode=COMB_MAX, div0=2, div1=1, slot0=s0, slot1=s1, lim0=P - 1, lim1=Q + 1)
        pots_bad[2] = pot_v3(comb_mode=COMB_MAX, div0=1, div1=2, slot0=s1, slot1=s0, lim0=Q + 1, lim1=P - 1)
        members[0]["h"] = t_bound + 2
        self.assertRejected(run_v3(rom, pack_cert_v3(t_bound + 2, [(4, 1, 0xFF)], members, pots_bad)))

    def test_grid_rounding_down_and_up_and_mutations(self):
        # Count-down 21-step grid (Idiom A): goal fires inside NMI when entry $04==1 (becomes 0)
        # and pos >= P - 2 -> target phase theta = 1, lim0 = P - 1!
        # P = 400 -> raw(0) = 399 // 2 = 199; initial g0 = 20, theta = 1:
        # R_down(20, 1, 21, 199) = 199 + (19 + 21 - 10)%21 = 199 + 9 = 208 -> t_dn = 209!
        P = 400
        rom_dn, loop_dn = make_grid_rom(P, period=21, is_up=False)
        r_dn = grid_round_py(20, 1, 21, False, (P - 1) // 2)
        self.assertEqual(r_dn, 208)
        t_dn = 1 + r_dn
        m_dn = [
            power_on_member(t_dn, [0, 1, 3, 4], [1]),
            nmi_member(0, loop_dn, [(3, 0, 0xFF)], [1, 2]),
            all_states_member(),
        ]
        p_dn = [
            pot_v3(),
            pot_v3(
                comb_mode=COMB_SINGLE, grid_flags=GF_GRID, div0=2,
                slot0=slot_bin(POT_UP, 1, 0, 1, 0, P + 1), lim0=P - 1,
                pre_add=0, g_addr=4, g_period=21, g_phase=1,
            ),
            pot_v3(),
        ]
        self.assertAccepted(run_v3(rom_dn, pack_cert_v3(t_dn, [(3, 1, 0xFF)], m_dn, p_dn)), t_dn)

        # Wrong phase (g_phase = 5 instead of 1) must be rejected!
        r_wrong = grid_round_py(20, 5, 21, False, (P - 1) // 2)
        p_wrong = list(p_dn)
        p_wrong[1] = pot_v3(
            comb_mode=COMB_SINGLE, grid_flags=GF_GRID, div0=2,
            slot0=slot_bin(POT_UP, 1, 0, 1, 0, P + 1), lim0=P - 1,
            pre_add=0, g_addr=4, g_period=21, g_phase=5,
        )
        m_wrong = [
            power_on_member(1 + r_wrong, [0, 1, 3, 4], [1]),
            nmi_member(0, loop_dn, [(3, 0, 0xFF)], [1, 2]),
            all_states_member(),
        ]
        self.assertRejected(run_v3(rom_dn, pack_cert_v3(1 + r_wrong, [(3, 1, 0xFF)], m_wrong, p_wrong)))

        # Clobbered reload ROM must be rejected!
        rom_bad_reload, _ = make_grid_rom(P, period=21, is_up=False, bad_reload=True)
        self.assertRejected(run_v3(rom_bad_reload, pack_cert_v3(t_dn, [(3, 1, 0xFF)], m_dn, p_dn)))

        # Count-up 21-step grid (GF_UP, Idiom B): goal fires when entry $04==20 (wraps to 0)
        # -> target phase theta = 20, lim0 = P - 1!
        # initial g0 = 0, theta = 20, c = 199 -> R_up(0, 20, 21, 199) = 209 -> t_up = 210!
        rom_up, loop_up = make_grid_rom(P, period=21, is_up=True)
        r_up = grid_round_py(0, 20, 21, True, (P - 1) // 2)
        self.assertEqual(r_up, 209)
        t_up = 1 + r_up
        m_up = [
            power_on_member(t_up, [0, 1, 3, 4], [1]),
            nmi_member(0, loop_up, [(3, 0, 0xFF)], [1, 2]),
            all_states_member(),
        ]
        p_up = [
            pot_v3(),
            pot_v3(
                comb_mode=COMB_SINGLE, grid_flags=GF_GRID | GF_UP, div0=2,
                slot0=slot_bin(POT_UP, 1, 0, 1, 0, P + 1), lim0=P - 1,
                pre_add=0, g_addr=4, g_period=21, g_phase=20,
            ),
            pot_v3(),
        ]
        self.assertAccepted(run_v3(rom_up, pack_cert_v3(t_up, [(3, 1, 0xFF)], m_up, p_up)), t_up)

    def test_freeze_aware_grid_and_errata_regressions(self):
        # Fixed freeze formula (`f_base = 205, f_shift = 1`), `g_phase = 1`, `lim0 = P - 1`:
        # - Active (`$05 = 0`): R_down(g, 1, 21, floor((P - 1 - pos)/2))
        # - Frozen (`$05 in [1, 255]`): floor((floor((P - 1 - pos)/1) + (f - 205)_+) / 2)
        P = 400
        rom, loop_pc = make_freeze_rom(P, period=21, exit_drop_from=200)
        r0 = grid_round_py(20, 1, 21, False, (P - 1) // 2)
        t_bound = 1 + r0

        def build_freeze_cert(f_base, f_shift, use_freeze_flag=True, mix_endpoints=False):
            gf = (GF_GRID | GF_FREEZE) if use_freeze_flag else GF_GRID
            if mix_endpoints:
                ms = [
                    power_on_member(t_bound, [0, 1, 3, 4, 5], [1]),
                    nmi_member(0, loop_pc, [(3, 0, 0xFF)], [1, 2]),
                    all_states_member(),
                ]
                ps = [
                    pot_v3(),
                    pot_v3(
                        comb_mode=COMB_SINGLE, grid_flags=gf, div0=2,
                        slot0=slot_bin(POT_UP, 1, 0, 1, 0, P + 1), lim0=P - 1,
                        g_addr=4, g_period=21, g_phase=1,
                        f_addr=5 if use_freeze_flag else 0,
                        f_min=0, f_max=255 if use_freeze_flag else 0,
                        f_base=f_base if use_freeze_flag else 0,
                        f_shift=f_shift if use_freeze_flag else 0,
                    ),
                    pot_v3(),
                ]
                return pack_cert_v3(t_bound, [(3, 1, 0xFF)], ms, ps)

            ms = [
                power_on_member(t_bound, [0, 1, 3, 4, 5], [1]),
                # 1: active ($05 == 0)
                nmi_member(0, loop_pc, [(3, 0, 0xFF), (5, 0, 0xFF)], [1, 2, 3]),
                # 2: frozen ($05 in [1, 255])
                nmi_member(0, loop_pc, [(3, 0, 0xFF)], [1, 2]),
                all_states_member(),
            ]
            ps = [
                pot_v3(),
                pot_v3(
                    comb_mode=COMB_SINGLE, grid_flags=gf, div0=2,
                    slot0=slot_bin(POT_UP, 1, 0, 1, 0, P + 1), lim0=P - 1,
                    g_addr=4, g_period=21, g_phase=1,
                    f_addr=5 if use_freeze_flag else 0,
                    f_min=0, f_max=0,
                    f_base=f_base if use_freeze_flag else 0,
                    f_shift=f_shift if use_freeze_flag else 0,
                ),
                pot_v3(
                    comb_mode=COMB_SINGLE, grid_flags=gf, div0=2,
                    slot0=slot_bin(POT_UP, 1, 0, 1, 0, P + 1), lim0=P - 1,
                    g_addr=4, g_period=21, g_phase=1,
                    f_addr=5 if use_freeze_flag else 0,
                    f_min=1 if use_freeze_flag else 0,
                    f_max=255 if use_freeze_flag else 0,
                    f_base=f_base if use_freeze_flag else 0,
                    f_shift=f_shift if use_freeze_flag else 0,
                ),
                pot_v3(),
            ]
            return pack_cert_v3(t_bound, [(3, 1, 0xFF)], ms, ps)

        # 1. Fixed formula (`f_base = 205, f_shift = 1`) ACCEPTED!
        self.assertAccepted(run_v3(rom, build_freeze_cert(205, 1)), t_bound)

        # 2. Old literal §2.2 formula (`f_base = 0, f_shift = 0`) on 200 -> 0 exit REJECTED!
        self.assertRejected(run_v3(rom, build_freeze_cert(0, 0)))

        # 3. Unaccounted freeze (`GF_GRID` only, no `GF_FREEZE`) on a ROM where the
        #    grid counter pauses during freeze while position still advances (+2/frame):
        #    without `GF_FREEZE`, `grid_round` can drop by a full period when `c` crosses
        #    a multiple of 21 while `g` is frozen -> MUST BE REJECTED!
        reset_uf, loop_uf = std_reset(init_writes=[(0x04, 20), (0x05, 0)])
        p_lo, p_hi = P & 0xFF, (P >> 8) & 0xFF
        inc0 = bytes([0x18, 0xA5, 0x00, 0x69, 0x02, 0x85, 0x00, 0x90, 0x02, 0xE6, 0x01])
        chk_inc0 = bytes([
            0xA5, 0x01, 0xC9, p_hi, 0x90, 0x08, 0xD0, 0x06 + len(inc0),
            0xA5, 0x00, 0xC9, p_lo, 0xB0, len(inc0),
        ]) + inc0
        nmi_uf = (
            bytes([0xA9, 0x01, 0x8D, 0x16, 0x40, 0xA9, 0x00, 0x8D, 0x16, 0x40,
                   0xAD, 0x16, 0x40, 0x29, 0x01, 0xAA])
            + chk_inc0
            + bytes([
                0xE0, 0x00, 0xD0, 0x08,  # if A held: skip grid tick (unaccounted freeze!)
                0xC6, 0x04, 0x10, 0x04, 0xA9, 20, 0x85, 0x04,
                0xA5, 0x04, 0xD0, 0x12,
                0xA5, 0x01, 0xC9, p_hi, 0x90, 0x0C, 0xD0, 0x06,
                0xA5, 0x00, 0xC9, p_lo, 0x90, 0x04,
                0xA9, 0x01, 0x85, 0x03, 0x40,
            ])
        )
        rom_uf = make_rom(reset_uf, nmi_uf)
        ms_uf = [
            power_on_member(t_bound, [0, 1, 3, 4, 5], [1]),
            nmi_member(0, loop_uf, [(3, 0, 0xFF)], [1, 2]),
            all_states_member(),
        ]
        ps_uf = [
            pot_v3(),
            pot_v3(
                comb_mode=COMB_SINGLE, grid_flags=GF_GRID, div0=2,
                slot0=slot_bin(POT_UP, 1, 0, 1, 0, P + 1), lim0=P - 1,
                g_addr=4, g_period=21, g_phase=1,
            ),
            pot_v3(),
        ]
        self.assertRejected(run_v3(rom_uf, pack_cert_v3(t_bound, [(3, 1, 0xFF)], ms_uf, ps_uf)))

        # 4. Mixed endpoint (`f` straddling 0 and >0 in one unsplit transition) REJECTED!
        rom_mix, loop_mix = make_freeze_rom(P, period=21, exit_drop_from=200, mixed_entry=True)
        ms_mix = [
            power_on_member(t_bound, [0, 1, 3, 4, 5], [1]),
            nmi_member(0, loop_mix, [(3, 0, 0xFF)], [1, 2]),
            all_states_member(),
        ]
        ps_mix = [
            pot_v3(),
            pot_v3(
                comb_mode=COMB_SINGLE, grid_flags=GF_GRID | GF_FREEZE, div0=2,
                slot0=slot_bin(POT_UP, 1, 0, 1, 0, P + 1), lim0=P - 1,
                g_addr=4, g_period=21, g_phase=1,
                f_addr=5, f_min=0, f_max=255, f_base=205, f_shift=1,
            ),
            pot_v3(),
        ]
        self.assertRejected(run_v3(rom_mix, pack_cert_v3(t_bound, [(3, 1, 0xFF)], ms_mix, ps_mix)))

    def test_parser_layout_rejections(self):
        rom, loop_pc = make_rational_slope_rom(400)
        m = [power_on_member(1, [0, 1, 2, 3], [1]), all_states_member()]
        # Non-zero aux header
        self.assertRejected(run_v3(rom, pack_cert_v3(1, [(3, 1, 0xFF)], m, [pot_v3(), pot_v3()], aux_header=struct.pack("<IIII", 1, 0, 0, 0))))
        # Future slot kind SLOT_SLOW / SLOT_BCD
        bad_slot = (SLOT_SLOW, POT_UP, 0, 0, 1, 0xFFFF, 0, 1, 0xFFFF, 0, 0, 100)
        self.assertRejected(run_v3(rom, pack_cert_v3(1, [(3, 1, 0xFF)], m, [pot_v3(div0=1, slot0=bad_slot), pot_v3()])))
        # Non-zero grid_cap / pad0 / pad1
        self.assertRejected(run_v3(rom, pack_cert_v3(1, [(3, 1, 0xFF)], m, [pot_v3(grid_cap=1), pot_v3()])))
        self.assertRejected(run_v3(rom, pack_cert_v3(1, [(3, 1, 0xFF)], m, [pot_v3(pad0=1), pot_v3()])))
        self.assertRejected(run_v3(rom, pack_cert_v3(1, [(3, 1, 0xFF)], m, [pot_v3(pad1=1), pot_v3()])))
        # f_shift == 1 with odd div0
        p_odd = pot_v3(
            comb_mode=COMB_SINGLE, grid_flags=GF_GRID | GF_FREEZE, div0=3,
            slot0=slot_bin(POT_UP, 1, 0, 1, 0, 100), lim0=100,
            g_addr=4, g_period=21, g_phase=0, f_addr=5, f_min=0, f_max=255, f_base=0, f_shift=1,
        )
        self.assertRejected(run_v3(rom, pack_cert_v3(1, [(3, 1, 0xFF)], m, [p_odd, pot_v3()])))
        # f_addr == g_addr
        p_same = pot_v3(
            comb_mode=COMB_SINGLE, grid_flags=GF_GRID | GF_FREEZE, div0=2,
            slot0=slot_bin(POT_UP, 1, 0, 1, 0, 100), lim0=100,
            g_addr=4, g_period=21, g_phase=0, f_addr=4, f_min=0, f_max=255, f_base=0, f_shift=0,
        )
        self.assertRejected(run_v3(rom, pack_cert_v3(1, [(3, 1, 0xFF)], m, [p_same, pot_v3()])))


    def test_freeze_shift_one_rejects_comb_max(self):
        # f_shift == 1 is accepted only for a constant COMB_SINGLE or a linear
        # COMB_SINGLE/COMB_ADD with even div0 (cert_v3.rt). COMB_MAX is rejected
        # whatever div0 is, even when both denominators are even.
        rom, loop_pc = make_rational_slope_rom(400)
        m = [power_on_member(1, [0, 1, 2, 3], [1]), all_states_member()]
        s0 = slot_bin(POT_UP, 1, 0, 1, 0, 100)
        s1 = slot_bin(POT_UP, 1, 2, 3, 0, 100)

        def max_pot(f_shift):
            return pot_v3(
                comb_mode=COMB_MAX, grid_flags=GF_GRID | GF_FREEZE, div0=2, div1=2,
                slot0=s0, slot1=s1, lim0=100, lim1=100,
                g_addr=4, g_period=21, g_phase=0, f_addr=5, f_min=0, f_max=255, f_base=0, f_shift=f_shift,
            )

        bad = run_v3(rom, pack_cert_v3(1, [(3, 1, 0xFF)], m, [max_pot(1), pot_v3()]))
        self.assertRejected(bad)
        self.assertIn("out-of-range record field", bad.stderr)
        # Control: the same record with f_shift == 0 passes the field check.
        ok = run_v3(rom, pack_cert_v3(1, [(3, 1, 0xFF)], m, [max_pot(0), pot_v3()]))
        self.assertNotIn("out-of-range record field", ok.stderr)

if __name__ == "__main__":
    unittest.main()
