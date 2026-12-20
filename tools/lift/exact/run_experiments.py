#!/usr/bin/env python3
"""Driver for tools/lift/exact experiments (Sections 1, 2, 4).

Uses environment variables with ~-relative defaults:
  RATNES_SMB_ROM     default: ~/.cache/ratnes/work/lift/rom/smb.nes
  RATNES_CORPUS      default: ~/.cache/ratnes/work/corpus
  RATNES_LIFT_WORK   default: ~/.cache/ratnes/work/lift/exact
  RATNES_SMB_TRACE   default: ~/.cache/ratnes/work/harness/out_smb_v2/smb.ratnes.ramtrace.gz
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
EXACT_BIN = os.path.join(SCRIPT_DIR, "lift-exact")

DEFAULT_ROM = "~/.cache/ratnes/work/lift/rom/smb.nes"
DEFAULT_CORPUS = "~/.cache/ratnes/work/corpus"
DEFAULT_WORK = "~/.cache/ratnes/work/lift/exact"
DEFAULT_1715_TRACE = "~/.cache/ratnes/work/harness/out_smb_v2/smb.ratnes.ramtrace.gz"

PUBLISHED_RUNS = [
    "1330", "1331", "1332", "1349", "1715", "1895", "1962", "2676", "2977",
    "3648", "3665", "3728", "4313", "4444", "6313", "6555", "6785", "6972",
]
EXTRA_RUNS = ["idle40k", "select5k"]


def env_path(var: str, default: str) -> str:
    return os.path.expanduser(os.environ.get(var, default))


def find_pad_and_trace(rid: str, corpus_dir: str, work_dir: str, trace_1715: str) -> tuple:
    if rid in EXTRA_RUNS:
        pad = os.path.join(work_dir, "pads", f"{rid}.pad")
        trace = os.path.join(work_dir, "traces", f"{rid}.ratnes.ramtrace.gz")
    elif rid == "1715":
        pad = os.path.join(corpus_dir, "pads", "smb", "1715.pad")
        trace = trace_1715
    else:
        pad = os.path.join(corpus_dir, "pads", "smb", f"{rid}.pad")
        trace = os.path.join(work_dir, "traces", f"{rid}.ratnes.ramtrace.gz")
    return pad, trace


def cmd_compare(args) -> int:
    rom = env_path("RATNES_SMB_ROM", DEFAULT_ROM)
    corpus = env_path("RATNES_CORPUS", DEFAULT_CORPUS)
    work = env_path("RATNES_LIFT_WORK", DEFAULT_WORK)
    trace_1715 = env_path("RATNES_SMB_TRACE", DEFAULT_1715_TRACE)
    step_dir = os.path.join(work, "step_pads")
    os.makedirs(step_dir, exist_ok=True)

    runs = args.ids if args.ids else (PUBLISHED_RUNS + EXTRA_RUNS)
    print(f"{'run':<10} {'frames':>7} {'init':>4} {'steps':>7} {'off':>3} {'lags':>5} {'sp':<7} {'status':<6} first_lags / diff")
    print("-" * 95)

    for rid in runs:
        pad, trace = find_pad_and_trace(rid, corpus, work, trace_1715)
        if not (os.path.exists(pad) and os.path.exists(trace)):
            print(f"{rid:<10} MISSING (pad={os.path.exists(pad)} trace={os.path.exists(trace)})")
            continue
        sp_path = os.path.join(step_dir, f"{rid}.step.pad")
        cmd = [EXACT_BIN, "run", rom, "--pad", pad, "--compare", trace, "--write-step-pads", sp_path]
        if args.no_chr_2007:
            cmd.append("--no-chr-2007")
        r = subprocess.run(cmd, capture_output=True, text=True)
        out = r.stdout + r.stderr
        m = re.search(
            r"summary: frames=(\d+) init_frame=(-?\d+) steps=(\d+) pad_offset=(-?\d+) lag_frames=(\d+) sp=(\[\w+,\w+\]) status=(\w+)",
            out,
        )
        lags_m = re.search(r"first_lag_frames:(.*)", out)
        diff_m = re.search(r"(DIFF .*)", out)
        if m:
            frames, init_f, steps, off, lags, sp, status = m.groups()
            extra = diff_m.group(1) if diff_m else (lags_m.group(1).strip() if lags_m else "")
            if len(extra) > 60 and not diff_m:
                extra = " ".join(extra.split()[:8]) + " ..."
            print(f"{rid:<10} {frames:>7} {init_f:>4} {steps:>7} {off:>3} {lags:>5} {sp:<7} {status:<6} {extra}")
        else:
            print(f"{rid:<10} ERROR rc={r.returncode}: {out.strip().splitlines()[-1] if out.strip() else ''}")
    return 0


def cmd_policy(args) -> int:
    rom = env_path("RATNES_SMB_ROM", DEFAULT_ROM)
    work = env_path("RATNES_LIFT_WORK", DEFAULT_WORK)
    step_dir = os.path.join(work, "step_pads")
    runs = args.ids if args.ids else (PUBLISHED_RUNS + EXTRA_RUNS)

    for rid in runs:
        sp = os.path.join(step_dir, f"{rid}.step.pad")
        if not os.path.exists(sp):
            print(f"{rid:<10} MISSING {sp}")
            continue
        cmd = [EXACT_BIN, "policy-check", rom, sp]
        if args.no_chr_2007:
            cmd.append("--no-chr-2007")
        r = subprocess.run(cmd, capture_output=True, text=True)
        print(f"{rid:<10} {r.stdout.strip()}", flush=True)
    return 0


def cmd_analyze(args) -> int:
    rom = env_path("RATNES_SMB_ROM", DEFAULT_ROM)
    work = env_path("RATNES_LIFT_WORK", DEFAULT_WORK)
    step_dir = os.path.join(work, "step_pads")
    runs = args.ids if args.ids else (PUBLISHED_RUNS + EXTRA_RUNS)
    sp_paths = [os.path.join(step_dir, f"{rid}.step.pad") for rid in runs if os.path.exists(os.path.join(step_dir, f"{rid}.step.pad"))]
    if not sp_paths:
        print("No step_pads found; run `compare` first.", file=sys.stderr)
        return 1
    cmd = [
        EXACT_BIN, "analyze", rom,
        "--seeds", args.seeds,
        "--write-R", os.path.join(work, "R_union.txt"),
        "--write-live-in", os.path.join(work, "live_in_union.txt"),
    ]
    if args.no_ipdom:
        cmd.append("--no-ipdom")
    cmd.extend(sp_paths)
    return subprocess.run(cmd).returncode


def main() -> int:
    ap = argparse.ArgumentParser(description="Run lift-exact experiments across SMB corpus.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_cmp = sub.add_parser("compare", help="Compare lift-exact against console traces")
    p_cmp.add_argument("--ids", nargs="*")
    p_cmp.add_argument("--no-chr-2007", action="store_true")

    p_pol = sub.add_parser("policy", help="Run 5-policy invariance check on step_pads")
    p_pol.add_argument("--ids", nargs="*")
    p_pol.add_argument("--no-chr-2007", action="store_true")

    p_ana = sub.add_parser("analyze", help="Run live-in and taint closure R across step_pads")
    p_ana.add_argument("--ids", nargs="*")
    p_ana.add_argument("--seeds", default="0770,075F,071A,071C")
    p_ana.add_argument("--no-ipdom", action="store_true")

    args = ap.parse_args()
    if args.cmd == "compare":
        return cmd_compare(args)
    if args.cmd == "policy":
        return cmd_policy(args)
    if args.cmd == "analyze":
        return cmd_analyze(args)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
