"""Multi-emulator RAM trace comparison helpers (stdlib only).

Computes pairwise and majority comparisons across ratnes and reference
emulators (Mesen 2.1.1, FCEUmm, Nestopia), distinguishing stack-only
differences ($0100-$01FF), isolated 1-frame blips, and lasting non-stack
divergences. Never stores full traces: extracts compact summaries and a
small window of differing bytes around the first lasting difference.
"""
from __future__ import annotations

import os
import sys
from typing import Dict, List, Optional, Tuple

COMPARE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if COMPARE_DIR not in sys.path:
    sys.path.insert(0, COMPARE_DIR)

import common  # noqa: E402
import diff as trace_diff  # noqa: E402

RAM_SIZE = common.RAM_SIZE
WINDOW = 600
MAX_ADDRS = 32


def is_stack_addr(addr: int) -> bool:
    return 0x0100 <= addr <= 0x01FF


def frame_equal_nonstack(a: memoryview, b: memoryview) -> bool:
    return a[0:0x100] == b[0:0x100] and a[0x200:RAM_SIZE] == b[0x200:RAM_SIZE]


def diff_addrs(a: memoryview, b: memoryview, nonstack_only: bool = False, limit: int = MAX_ADDRS) -> Tuple[int, List[dict]]:
    total = 0
    out: List[dict] = []
    for addr in range(RAM_SIZE):
        if nonstack_only and is_stack_addr(addr):
            continue
        va = a[addr]
        vb = b[addr]
        if va != vb:
            total += 1
            if len(out) < limit:
                out.append({"addr": f"0x{addr:04X}", "a": f"0x{va:02X}", "b": f"0x{vb:02X}"})
    return total, out


# Super Mario Bros. end condition (docs/optimality.md, "Clock end"): the first
# frame at whose end game mode $0770 == 2, world $075F == 7 (the eighth) and
# level $075C == 3 (the fourth). These three bytes are the only game RAM this
# check reads.
SMB_MODE = 0x0770
SMB_WORLD = 0x075F
SMB_LEVEL = 0x075C
SMB_ENDPOINT = "$0770 == 2, $075F == 7, $075C == 3"
# The test the sweeps used before the triple: mode and world only. It also
# holds at a moment after 7-4 where no finish follows, so it is kept only as a
# separately named legacy field, to compare with old results.
SMB_LEGACY_PAIR = "$0770 == 2, $075F == 7"


def check_smb_ending(raw: bytes) -> dict:
    """Find the Super Mario Bros. end condition in a RAM trace.

    `reached_ending` and `ending_frame` use the strict triple (SMB_ENDPOINT).
    `legacy_pair` reports the old mode-and-world test on its own, never as the
    verdict.
    """
    n = len(raw) // RAM_SIZE
    first_end: Optional[int] = None
    first_pair: Optional[int] = None
    max_world = -1
    max_level = -1
    last_mode = 0
    last_world = 0
    last_level = 0
    transitions: List[Tuple[int, int, int, int]] = []
    prev_wl = None
    for f in range(n):
        o = f * RAM_SIZE
        mode = raw[o + SMB_MODE]
        world = raw[o + SMB_WORLD]
        level = raw[o + SMB_LEVEL]
        last_mode, last_world, last_level = mode, world, level
        if world <= 7 and level <= 3:
            if (world, level) > (max_world, max_level):
                max_world, max_level = world, level
            if mode == 1 and (world, level) != prev_wl:
                transitions.append((f, mode, world + 1, level + 1))
                prev_wl = (world, level)
        if first_pair is None and mode == 2 and world == 7:
            first_pair = f
        if first_end is None and mode == 2 and world == 7 and level == 3:
            first_end = f
            transitions.append((f, mode, world + 1, level + 1))
    return {
        "endpoint": SMB_ENDPOINT,
        "reached_ending": first_end is not None,
        "ending_frame": first_end,
        "legacy_pair": {
            "test": SMB_LEGACY_PAIR,
            "reached": first_pair is not None,
            "frame": first_pair,
        },
        "max_world_level": f"{max_world + 1}-{max_level + 1}" if max_world >= 0 else None,
        "final_state": {"0770": f"0x{last_mode:02X}", "075F": f"0x{last_world:02X}", "075C": f"0x{last_level:02X}"},
        "transitions": transitions[:20],
    }


def ram_changes_after_frame2(raw: bytes) -> bool:
    n = len(raw) // RAM_SIZE
    if n <= 3:
        return False
    m = memoryview(raw)
    base = m[2 * RAM_SIZE : 3 * RAM_SIZE]
    for f in range(3, n):
        if m[f * RAM_SIZE : (f + 1) * RAM_SIZE] != base:
            return True
    return False


def compare_pair_compact(raw_a: bytes, raw_b: bytes, label_a: str, label_b: str,
                         shift_range: Tuple[int, int] = (-3, 3),
                         fixed_shift: Optional[int] = None) -> dict:
    """Pairwise comparison reporting both raw and non-stack verdicts."""
    na = len(raw_a) // RAM_SIZE
    nb = len(raw_b) // RAM_SIZE
    shifts = [fixed_shift] if fixed_shift is not None else list(range(shift_range[0], shift_range[1] + 1))
    mva, mvb = memoryview(raw_a), memoryview(raw_b)

    best_key = None
    best_sh = 0
    best_raw_diffs: List[int] = []
    best_ns_diffs: List[int] = []
    best_count = 0
    best_sa = 0
    best_sb = 0

    for sh in shifts:
        if sh >= 0:
            sa, sb = 0, sh
        else:
            sa, sb = -sh, 0
        cnt = max(0, min(na - sa, nb - sb))
        if cnt == 0:
            continue
        raw_d: List[int] = []
        ns_d: List[int] = []
        for i in range(cnt):
            oa = (sa + i) * RAM_SIZE
            ob = (sb + i) * RAM_SIZE
            va = mva[oa : oa + RAM_SIZE]
            vb = mvb[ob : ob + RAM_SIZE]
            if va != vb:
                raw_d.append(i)
                if not frame_equal_nonstack(va, vb):
                    ns_d.append(i)
        ns_eq = cnt - len(ns_d)
        raw_eq = cnt - len(raw_d)
        ns_fd = ns_d[0] if ns_d else cnt
        key = (ns_eq, raw_eq, ns_fd, -abs(sh))
        if best_key is None or key > best_key:
            best_key = key
            best_sh = sh
            best_raw_diffs = raw_d
            best_ns_diffs = ns_d
            best_count = cnt
            best_sa, best_sb = sa, sb

    raw_fd = best_raw_diffs[0] if best_raw_diffs else None
    raw_fld = trace_diff._find_lasting_diff(best_raw_diffs, best_count)
    ns_fd = best_ns_diffs[0] if best_ns_diffs else None
    ns_fld = trace_diff._find_lasting_diff(best_ns_diffs, best_count)

    if raw_fd is None:
        verdict = "identical"
    elif raw_fld is None:
        verdict = "blip_only"
    elif ns_fld is None:
        verdict = "stack_only"
    else:
        verdict = "diverges"

    res = {
        "a": label_a,
        "b": label_b,
        "shift": best_sh,
        "frames_compared": best_count,
        "raw_equal": best_count - len(best_raw_diffs),
        "raw_first_diff": raw_fd,
        "raw_first_lasting_diff": raw_fld,
        "raw_diffs_next_600": sum(1 for d in best_raw_diffs if raw_fd is not None and raw_fd <= d < raw_fd + WINDOW),
        "nonstack_equal": best_count - len(best_ns_diffs),
        "nonstack_first_diff": ns_fd,
        "nonstack_first_lasting_diff": ns_fld,
        "nonstack_diffs_next_600": sum(1 for d in best_ns_diffs if ns_fd is not None and ns_fd <= d < ns_fd + WINDOW),
        "final_frame_equal": (best_count > 0 and (best_count - 1) not in best_raw_diffs),
        "final_frame_nonstack_equal": (best_count > 0 and (best_count - 1) not in best_ns_diffs),
        "verdict": verdict,
    }
    if ns_fld is not None:
        oa = (best_sa + ns_fld) * RAM_SIZE
        ob = (best_sb + ns_fld) * RAM_SIZE
        cnt_b, addrs = diff_addrs(mva[oa : oa + RAM_SIZE], mvb[ob : ob + RAM_SIZE], nonstack_only=True)
        res["nonstack_lasting_diff_bytes"] = cnt_b
        res["nonstack_lasting_diff_addrs"] = addrs
    elif raw_fld is not None:
        oa = (best_sa + raw_fld) * RAM_SIZE
        ob = (best_sb + raw_fld) * RAM_SIZE
        cnt_b, addrs = diff_addrs(mva[oa : oa + RAM_SIZE], mvb[ob : ob + RAM_SIZE], nonstack_only=False)
        res["raw_lasting_diff_bytes"] = cnt_b
        res["raw_lasting_diff_addrs"] = addrs
    return res


def compare_majority_lead(
    traces: Dict[str, bytes],
    primary: str = "ratnes",
    refs: Tuple[str, ...] = ("mesen", "fceumm", "nestopia"),
) -> dict:
    """Compare `primary` against `refs`, aligning each ref to Mesen (or first ref).

    Reports:
    - per-emulator pairwise summaries against the anchor reference
    - whether references agree with each other (non-stack)
    - first lasting non-stack difference where all present refs agree and `primary`
      stands alone (a high-signal lead), plus a compact +/-2 frame diff window
    - whether the final frames agree across the majority
    """
    present_refs = [r for r in refs if r in traces]
    if not present_refs:
        raise ValueError("no reference traces provided")
    anchor = present_refs[0]
    raw_anchor = traces[anchor]

    # Align every emulator to anchor using shift in -3..+3.
    shifts: Dict[str, int] = {anchor: 0}
    pairs: Dict[str, dict] = {}
    for name in list(present_refs[1:]) + ([primary] if primary in traces else []):
        p = compare_pair_compact(raw_anchor, traces[name], anchor, name)
        shifts[name] = p["shift"]
        pairs[f"{anchor}_vs_{name}"] = p

    # Compute common aligned index window relative to anchor.
    all_names = [n for n in [primary] + present_refs if n in traces]
    base = max(0, *(-shifts[n] for n in all_names))
    end = min((len(traces[n]) // RAM_SIZE) - shifts[n] for n in all_names)
    count = max(0, end - base)

    mvs = {n: memoryview(traces[n]) for n in all_names}

    # Track frame-by-frame non-stack agreement among refs and against primary.
    refs_all_agree_frames = 0
    lead_diff_frames: List[int] = []
    any_ref_disagree_frames: List[int] = []
    maj_diff_by_emu: Dict[str, List[int]] = {n: [] for n in all_names}

    for i in range(count):
        slices = {}
        for n in all_names:
            o = (base + i + shifts[n]) * RAM_SIZE
            slices[n] = mvs[n][o : o + RAM_SIZE]

        # Do all refs agree with each other outside the stack?
        ref_slices = [slices[r] for r in present_refs]
        refs_ok = all(frame_equal_nonstack(ref_slices[0], rs) for rs in ref_slices[1:])
        if refs_ok:
            refs_all_agree_frames += 1
            if primary in slices and not frame_equal_nonstack(slices[primary], ref_slices[0]):
                lead_diff_frames.append(i)
        else:
            any_ref_disagree_frames.append(i)

        # Majority vote among all emulators present on non-stack RAM.
        groups: List[Tuple[str, List[str]]] = []
        for n in all_names:
            placed = False
            for rep, members in groups:
                if frame_equal_nonstack(slices[rep], slices[n]):
                    members.append(n)
                    placed = True
                    break
            if not placed:
                groups.append((n, [n]))
        groups.sort(key=lambda g: len(g[1]), reverse=True)
        if len(groups[0][1]) >= 2:
            maj_members = set(groups[0][1])
            for n in all_names:
                if n not in maj_members:
                    maj_diff_by_emu[n].append(i)
        else:
            for n in all_names:
                maj_diff_by_emu[n].append(i)

    # First lasting non-stack lead: refs agree and ratnes stands alone.
    lead_fld = trace_diff._find_lasting_diff(lead_diff_frames, count)
    refs_disagree_fld = trace_diff._find_lasting_diff(any_ref_disagree_frames, count)

    lead_info: Optional[dict] = None
    if lead_fld is not None:
        o_p = (base + lead_fld + shifts[primary]) * RAM_SIZE
        o_a = (base + lead_fld + shifts[anchor]) * RAM_SIZE
        cnt_b, addrs = diff_addrs(mvs[primary][o_p : o_p + RAM_SIZE], mvs[anchor][o_a : o_a + RAM_SIZE], nonstack_only=True)
        # Compact window: [-2, +2] around lead_fld showing only changed addresses.
        changed_set = [int(d["addr"], 16) for d in addrs[:16]]
        window_frames = []
        for df in range(max(0, lead_fld - 2), min(count, lead_fld + 3)):
            snap = {}
            for addr in changed_set:
                vals = {}
                for n in all_names:
                    o = (base + df + shifts[n]) * RAM_SIZE + addr
                    vals[n] = f"0x{mvs[n][o]:02X}"
                snap[f"0x{addr:04X}"] = vals
            window_frames.append({"frame": df, "bytes": snap})
        lead_info = {
            "frame": base + lead_fld,
            "aligned_idx": lead_fld,
            "diffs_in_next_600": sum(1 for d in lead_diff_frames if lead_fld <= d < lead_fld + WINDOW),
            "byte_count": cnt_b,
            "addrs": addrs,
            "window": window_frames,
        }

    # Per-emulator first lasting diff from majority.
    per_emu = {}
    for n in all_names:
        dl = maj_diff_by_emu[n]
        fld = trace_diff._find_lasting_diff(dl, count)
        entry: dict = {
            "shift_vs_anchor": shifts[n],
            "maj_diff_frames": len(dl),
            "maj_first_diff": (base + dl[0]) if dl else None,
            "maj_first_lasting_diff": (base + fld) if fld is not None else None,
            "final_matches_majority": (count > 0 and (count - 1) not in dl),
        }
        if fld is not None:
            o_n = (base + fld + shifts[n]) * RAM_SIZE
            # Pick a majority member as comparison baseline.
            other = next((r for r in present_refs if r != n), anchor)
            o_o = (base + fld + shifts[other]) * RAM_SIZE
            cb, ad = diff_addrs(mvs[n][o_n : o_n + RAM_SIZE], mvs[other][o_o : o_o + RAM_SIZE], nonstack_only=True, limit=16)
            entry["maj_diff_byte_count"] = cb
            entry["maj_diff_addrs"] = ad
        per_emu[n] = entry

    return {
        "anchor": anchor,
        "frames_compared": count,
        "shifts": shifts,
        "refs_present": present_refs,
        "refs_all_agree_nonstack_frames": refs_all_agree_frames,
        "refs_disagree_first_lasting": (base + refs_disagree_fld) if refs_disagree_fld is not None else None,
        "primary_lead": lead_info,
        "per_emulator": per_emu,
        "pairs": pairs,
    }
