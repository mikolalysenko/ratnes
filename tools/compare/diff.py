#!/usr/bin/env python3
"""Compare two or three RAM traces (.ramtrace.gz) per shared definitions.

Tries record shifts in [-3, +3] to find the best alignment, distinguishes a
one-frame blip from a lasting divergence, and for three traces reports which
emulator stands alone at the first disagreement.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import common  # noqa: E402

MAX_SHIFT = 3
WINDOW = 600
MAX_JSON_ADDRS = 64
MAX_TEXT_ADDRS = 16


def _label(meta: dict, fallback: str) -> str:
    emu = meta.get("emulator")
    if emu:
        return str(emu)
    return os.path.basename(fallback)


def _byte_diffs(a: memoryview, b: memoryview) -> Tuple[int, List[dict]]:
    diffs: List[dict] = []
    total = 0
    for addr in range(common.RAM_SIZE):
        va = a[addr]
        vb = b[addr]
        if va != vb:
            total += 1
            if len(diffs) < MAX_JSON_ADDRS:
                diffs.append({
                    "addr": f"0x{addr:04X}",
                    "a": f"0x{va:02X}",
                    "b": f"0x{vb:02X}",
                })
    return total, diffs


def _aligned_views(raw_a: bytes, raw_b: bytes, shift: int) -> Tuple[int, int, int]:
    """Return (start_a, start_b, count) for comparing A[start_a + i] vs B[start_b + i].

    shift > 0 means B[i + shift] aligns with A[i] (B leads by `shift` frames).
    """
    na = len(raw_a) // common.RAM_SIZE
    nb = len(raw_b) // common.RAM_SIZE
    if shift >= 0:
        start_a, start_b = 0, shift
    else:
        start_a, start_b = -shift, 0
    count = min(na - start_a, nb - start_b)
    return start_a, start_b, max(0, count)


def _score_shift(raw_a: bytes, raw_b: bytes, shift: int) -> Tuple[int, int, int, List[int]]:
    """Return (equal_count, first_diff_or_n, -abs(shift), diff_indices)."""
    sa, sb, count = _aligned_views(raw_a, raw_b, shift)
    if count == 0:
        return (0, 0, -abs(shift), [])
    mva = memoryview(raw_a)
    mvb = memoryview(raw_b)
    sz = common.RAM_SIZE
    diff_indices: List[int] = []
    eq = 0
    for i in range(count):
        oa = (sa + i) * sz
        ob = (sb + i) * sz
        if mva[oa : oa + sz] == mvb[ob : ob + sz]:
            eq += 1
        else:
            diff_indices.append(i)
    first_diff = diff_indices[0] if diff_indices else count
    return (eq, first_diff, -abs(shift), diff_indices)


def _find_lasting_diff(diff_indices: List[int], total_frames: int) -> Optional[int]:
    """Return the first differing frame that is not a one-frame blip.

    Pass 1 looks for the first frame f where another differing frame follows
    within 3 frames ([f, f + 4)), which skips isolated 1-frame blips even when
    a real divergence begins shortly after.
    Pass 2 (only if no clustered divergence exists) catches periodic mismatches
    where at least 10 frames differ within [f, f + 600).
    """
    if not diff_indices:
        return None
    n = len(diff_indices)
    for i in range(n - 1):
        if diff_indices[i + 1] - diff_indices[i] < 4:
            return diff_indices[i]
    j = 0
    for i, f in enumerate(diff_indices):
        if j < i:
            j = i
        while j < n and diff_indices[j] < f + WINDOW:
            j += 1
        if (j - i) >= 10:
            return f
    return None


def compare_two(
    raw_a: bytes,
    meta_a: dict,
    path_a: str,
    raw_b: bytes,
    meta_b: dict,
    path_b: str,
    fixed_shift: Optional[int] = None,
) -> dict:
    shifts = [fixed_shift] if fixed_shift is not None else list(range(-MAX_SHIFT, MAX_SHIFT + 1))
    best_key: Optional[Tuple[int, int, int]] = None
    best_shift = 0
    best_diffs: List[int] = []
    for sh in shifts:
        eq, fd, neg_abs, diffs = _score_shift(raw_a, raw_b, sh)
        key = (eq, fd, neg_abs)
        if best_key is None or key > best_key:
            best_key = key
            best_shift = sh
            best_diffs = diffs

    sa, sb, count = _aligned_views(raw_a, raw_b, best_shift)
    mva = memoryview(raw_a)
    mvb = memoryview(raw_b)
    sz = common.RAM_SIZE

    first_diff = best_diffs[0] if best_diffs else None
    diffs_next_600 = 0
    if first_diff is not None:
        end = first_diff + WINDOW
        diffs_next_600 = sum(1 for d in best_diffs if first_diff <= d < end)

    first_lasting = _find_lasting_diff(best_diffs, count)
    lasting_diffs_next_600 = 0
    lasting_byte_count = 0
    lasting_addrs: List[dict] = []
    if first_lasting is not None:
        end = first_lasting + WINDOW
        lasting_diffs_next_600 = sum(1 for d in best_diffs if first_lasting <= d < end)
        oa = (sa + first_lasting) * sz
        ob = (sb + first_lasting) * sz
        lasting_byte_count, lasting_addrs = _byte_diffs(
            mva[oa : oa + sz], mvb[ob : ob + sz]
        )

    first_byte_count = 0
    first_addrs: List[dict] = []
    if first_diff is not None:
        if first_diff == first_lasting:
            first_byte_count = lasting_byte_count
            first_addrs = lasting_addrs
        else:
            oa = (sa + first_diff) * sz
            ob = (sb + first_diff) * sz
            first_byte_count, first_addrs = _byte_diffs(
                mva[oa : oa + sz], mvb[ob : ob + sz]
            )

    if first_diff is None:
        verdict = "identical"
    elif first_lasting is None:
        verdict = "blip_only"
    elif first_lasting == 0:
        verdict = "differs_from_frame_0"
    else:
        verdict = "diverges"

    return {
        "mode": "pair",
        "a": _label(meta_a, path_a),
        "b": _label(meta_b, path_b),
        "shift": best_shift,
        "frames_compared": count,
        "equal_frames": count - len(best_diffs),
        "differing_frames": len(best_diffs),
        "first_diff": first_diff,
        "diffs_next_600": diffs_next_600,
        "first_lasting_diff": first_lasting,
        "lasting_diffs_next_600": lasting_diffs_next_600,
        "first_diff_byte_count": first_byte_count,
        "first_diff_addrs": first_addrs,
        "lasting_diff_byte_count": lasting_byte_count,
        "lasting_diff_addrs": lasting_addrs,
        "verdict": verdict,
    }


def compare_three(
    traces: List[Tuple[bytes, dict, str]],
) -> dict:
    (ra, ma, pa), (rb, mb, pb), (rc, mc, pc) = traces
    la, lb, lc = _label(ma, pa), _label(mb, pb), _label(mc, pc)

    pair_ab = compare_two(ra, ma, pa, rb, mb, pb)
    pair_ac = compare_two(ra, ma, pa, rc, mc, pc)
    sh_b = pair_ab["shift"]
    sh_c = pair_ac["shift"]
    pair_bc = compare_two(rb, mb, pb, rc, mc, pc, fixed_shift=sh_c - sh_b)

    # Compute common aligned frame range.
    na = len(ra) // common.RAM_SIZE
    nb = len(rb) // common.RAM_SIZE
    nc = len(rc) // common.RAM_SIZE
    base = max(0, -sh_b, -sh_c)
    end = min(na, nb - sh_b, nc - sh_c)
    count = max(0, end - base)

    mva, mvb, mvc = memoryview(ra), memoryview(rb), memoryview(rc)
    sz = common.RAM_SIZE
    first_split: Optional[int] = None
    lone: Optional[str] = None
    lone_counts = {la: 0, lb: 0, lc: 0, "all_differ": 0}
    for i in range(count):
        fa = (base + i) * sz
        fb = (base + i + sh_b) * sz
        fc = (base + i + sh_c) * sz
        va = mva[fa : fa + sz]
        vb = mvb[fb : fb + sz]
        vc = mvc[fc : fc + sz]
        ab = (va == vb)
        ac = (va == vc)
        bc = (vb == vc)
        if ab and ac:
            continue
        if first_split is None:
            first_split = base + i
        if bc and not ab:
            lone_counts[la] += 1
            if lone is None:
                lone = la
        elif ac and not ab:
            lone_counts[lb] += 1
            if lone is None:
                lone = lb
        elif ab and not ac:
            lone_counts[lc] += 1
            if lone is None:
                lone = lc
        else:
            lone_counts["all_differ"] += 1
            if lone is None:
                lone = "all_differ"

    return {
        "mode": "triple",
        "labels": [la, lb, lc],
        "shifts": {la: 0, lb: sh_b, lc: sh_c},
        "frames_compared": count,
        "first_split": first_split,
        "stands_alone": lone or "none",
        "stands_alone_frame_counts": lone_counts,
        "pairs": {
            f"{la}_vs_{lb}": pair_ab,
            f"{la}_vs_{lc}": pair_ac,
            f"{lb}_vs_{lc}": pair_bc,
        },
    }


def format_pair_text(res: dict) -> str:
    lines = [
        f"{res['a']} vs {res['b']}: {res['verdict']}",
        f"  shift={res['shift']:+d}, compared={res['frames_compared']}, "
        f"equal={res['equal_frames']}, differing={res['differing_frames']}",
    ]
    if res["first_diff"] is not None:
        lines.append(
            f"  first_diff={res['first_diff']} "
            f"(diffs in next {WINDOW}: {res['diffs_next_600']})"
        )
    if res["first_lasting_diff"] is not None:
        lines.append(
            f"  first_lasting_diff={res['first_lasting_diff']} "
            f"(diffs in next {WINDOW}: {res['lasting_diffs_next_600']}, "
            f"bytes={res['lasting_diff_byte_count']})"
        )
        sample = res["lasting_diff_addrs"][:MAX_TEXT_ADDRS]
        parts = [f"{d['addr']}:{d['a']}/{d['b']}" for d in sample]
        extra = res["lasting_diff_byte_count"] - len(sample)
        if extra > 0:
            parts.append(f"... (+{extra} more)")
        lines.append("  addrs: " + ", ".join(parts))
    return "\n".join(lines)


def format_triple_text(res: dict) -> str:
    lines = [
        f"three-way ({', '.join(res['labels'])}): stands_alone={res['stands_alone']}",
        f"  shifts={res['shifts']}, compared={res['frames_compared']}, "
        f"first_split={res['first_split']}",
        f"  frame counts alone: {res['stands_alone_frame_counts']}",
    ]
    for name, p in res["pairs"].items():
        lines.append(f"  [{name}]")
        for pl in format_pair_text(p).splitlines():
            lines.append("  " + pl)
    return "\n".join(lines)


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Compare 2 or 3 RAM traces (.ramtrace.gz).")
    p.add_argument("traces", nargs="+", help="Two or three .ramtrace.gz paths (or prefixes)")
    p.add_argument("--json", action="store_true", help="Emit JSON output")
    p.add_argument("--shift", type=int, default=None, help="Fix shift instead of searching -3..+3 (pair mode)")
    return p.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if len(args.traces) not in (2, 3):
        print("diff.py: expected 2 or 3 trace arguments", file=sys.stderr)
        return 2
    loaded = []
    for p in args.traces:
        raw, meta = common.read_ramtrace(p)
        loaded.append((raw, meta, p))
    if len(loaded) == 2:
        res = compare_two(*loaded[0], *loaded[1], fixed_shift=args.shift)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(format_pair_text(res))
    else:
        res = compare_three(loaded)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(format_triple_text(res))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
