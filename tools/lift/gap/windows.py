#!/usr/bin/env python3
"""
windows.py — Generic multi-trace window-maximum scanner for ramtrace-1 files.

Computes the maximum advance over k = 1..max_k steps of a 1- or 2-byte RAM
position within contiguous segments where `--segment` bytes are constant and
`--cond` predicates hold, grouped by `--group` bytes.

Nothing game-specific is hardcoded: all RAM addresses and predicates are
passed on the command line.
"""
import argparse
import gzip
from collections import defaultdict


def parse_pos(spec):
    if ":" in spec:
        hi, lo = spec.split(":", 1)
        return int(hi, 16), int(lo, 16)
    return -1, int(spec, 16)


def parse_addr_list(spec):
    if not spec:
        return []
    return [int(x, 16) for x in spec.split(",") if x.strip()]


def parse_conds(spec):
    if not spec:
        return []
    out = []
    for item in spec.split(","):
        item = item.strip()
        if not item:
            continue
        addr_s, val_s = item.split("=", 1)
        out.append((int(addr_s, 16), int(val_s, 16)))
    return out


def read_pos(mv, off, page_addr, x_addr):
    if page_addr < 0:
        return mv[off + x_addr]
    return (mv[off + page_addr] << 8) | mv[off + x_addr]


def scan_traces(trace_paths, pos_spec, group_addrs=(), seg_addrs=(), conds=(),
                lag_addrs=(), max_k=256):
    page_addr, x_addr = pos_spec
    best = defaultdict(lambda: [(-10**9, None)] * (max_k + 1))
    counts = defaultdict(int)

    for label, path in trace_paths:
        with gzip.open(path, "rb") as f:
            raw = f.read()
        n = len(raw) // 2048
        mv = memoryview(raw)

        # Optionally deduplicate lag frames where all lag_addrs are unchanged
        steps = []
        prev_off = None
        for i in range(n):
            off = i * 2048
            if lag_addrs and prev_off is not None:
                if all(mv[off + a] == mv[prev_off + a] for a in lag_addrs):
                    continue
            steps.append((i, off))
            prev_off = off

        cur_seg_key = None
        cur_group_key = None
        cur_vals = []

        def flush():
            if not cur_vals:
                return
            m = len(cur_vals)
            counts[cur_group_key] += m
            b = best[cur_group_key]
            for a_i in range(m):
                fno_a, pa = cur_vals[a_i]
                lim = min(max_k, m - 1 - a_i)
                for k in range(1, lim + 1):
                    d = cur_vals[a_i + k][1] - pa
                    if d > b[k][0]:
                        b[k] = (d, (label, fno_a, cur_vals[a_i + k][0], pa, cur_vals[a_i + k][1]))

        for fno, off in steps:
            if conds and not all(mv[off + a] == v for a, v in conds):
                flush()
                cur_seg_key = None
                cur_group_key = None
                cur_vals = []
                continue
            skey = tuple(mv[off + a] for a in seg_addrs)
            gkey = tuple(mv[off + a] for a in group_addrs)
            pv = read_pos(mv, off, page_addr, x_addr)
            if skey != cur_seg_key or gkey != cur_group_key:
                flush()
                cur_seg_key = skey
                cur_group_key = gkey
                cur_vals = [(fno, pv)]
            else:
                cur_vals.append((fno, pv))
        flush()

    return counts, best


def main():
    ap = argparse.ArgumentParser(description="Generic ramtrace-1 window-maximum scanner")
    ap.add_argument("traces", nargs="+", help="One or more .ramtrace.gz files")
    ap.add_argument("--pos", required=True, help="Position address PAGE:X or X (hex)")
    ap.add_argument("--group", default="", help="Comma-separated hex RAM addresses defining area kind")
    ap.add_argument("--segment", default="", help="Comma-separated hex RAM addresses that must stay constant in a window")
    ap.add_argument("--cond", default="", help="Comma-separated ADDR=VAL (hex) predicates")
    ap.add_argument("--lag-addrs", default="", help="Comma-separated hex RAM addresses unchanged on lag frames")
    ap.add_argument("--max-k", type=int, default=256)
    args = ap.parse_args()

    pos_spec = parse_pos(args.pos)
    group_addrs = parse_addr_list(args.group)
    seg_addrs = parse_addr_list(args.segment)
    conds = parse_conds(args.cond)
    lag_addrs = parse_addr_list(args.lag_addrs)

    labeled = [(p, p) for p in args.traces]
    counts, best = scan_traces(labeled, pos_spec, group_addrs, seg_addrs, conds, lag_addrs, args.max_k)

    for gkey in sorted(counts):
        print(f"group={gkey} steps={counts[gkey]}")
        b = best[gkey]
        for k in range(1, args.max_k + 1):
            if b[k][1] is not None:
                d, info = b[k]
                print(f"  k={k:3d} max_delta={d:5d} ({d/k:.4f}/step) frame={info[1]}->{info[2]} pos={info[3]}->{info[4]}")


if __name__ == "__main__":
    main()
