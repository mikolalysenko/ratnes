#!/usr/bin/env python3
"""Run Section 5 exact and budgeted BFS experiments and save logs under RATNES_LIFT_WORK.

NOTE: Budgeted BFS (pruning states more than W pixels behind the reference run)
is a MEASUREMENT WITH AN UNPROVED ASSUMPTION — never a sound lower bound.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
EXACT_BIN = os.path.join(SCRIPT_DIR, "lift-exact")

DEFAULT_ROM = "~/.cache/ratnes/work/lift/rom/smb.nes"
DEFAULT_WORK = "~/.cache/ratnes/work/lift/exact"


def env_path(var: str, default: str) -> str:
    return os.path.expanduser(os.environ.get(var, default))


def run_one(cmd: list, log_fp) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True)
    out = r.stdout
    print(out, end="", flush=True)
    log_fp.write(out)
    if r.stderr:
        print("STDERR:", r.stderr, flush=True)
        log_fp.write("STDERR: " + r.stderr + "\n")
    log_fp.flush()
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Run Section 5 exact and budgeted BFS suites.")
    ap.add_argument("--mode", choices=["exact", "budget", "both"], default="budget")
    ap.add_argument("--r-file", help="Path to R address ranges file (default: $RATNES_LIFT_WORK/R_union.txt or R_1715.txt)")
    ap.add_argument("--step-pad", help="Path to 1715.step.pad")
    ap.add_argument("--max-mem-mb", type=int, default=2048)
    ap.add_argument("--budget-depth", type=int, default=250)
    ap.add_argument("--threads", type=int, default=12)
    args = ap.parse_args()

    rom = env_path("RATNES_SMB_ROM", DEFAULT_ROM)
    work = env_path("RATNES_LIFT_WORK", DEFAULT_WORK)
    pad = args.step_pad or os.path.join(work, "1715.step.pad")
    rfile = args.r_file
    if not rfile:
        cand = os.path.join(work, "R_union.txt")
        rfile = cand if os.path.exists(cand) else os.path.join(work, "R_1715.txt")
    r_arg = "@" + rfile

    if args.mode in ("exact", "both"):
        log_path = os.path.join(work, "bfs_exact_final.log")
        configs = [
            ("start188_allRAM",   188, ["--key", "all"]),
            ("start188_R",        188, ["--key", r_arg]),
            ("start188_R_nobtn",  188, ["--key", r_arg, "--mask-byte", "074A:30", "--mask-byte", "000D:00"]),
            ("start344_allRAM",   344, ["--key", "all"]),
            ("start344_R",        344, ["--key", r_arg]),
            ("start344_R_nobtn",  344, ["--key", r_arg, "--mask-byte", "074A:30", "--mask-byte", "000D:00"]),
        ]
        with open(log_path, "w", encoding="utf-8") as lf:
            for name, sstep, kargs in configs:
                hdr = f"=== {name} (start_step={sstep}) ==="
                print(hdr, flush=True)
                lf.write(hdr + "\n")
                cmd = [
                    EXACT_BIN, "bfs", rom, pad,
                    "--start-step", str(sstep),
                    *kargs,
                    "--max-depth", "30",
                    "--max-mem-mb", str(args.max_mem_mb),
                    "--threads", str(args.threads),
                ]
                run_one(cmd, lf)

    if args.mode in ("budget", "both"):
        log_path = os.path.join(work, "bfs_budget.log")
        with open(log_path, "w", encoding="utf-8") as lf:
            for sstep, sname in [(188, "start188"), (344, "start344")]:
                for pos_spec, pname in [("071A:071C", "screen_left"), ("006D:0086", "player_x")]:
                    for W in (4, 16, 64):
                        hdr = f"=== BUDGET (UNPROVED) {sname} {pname} ({pos_spec}) W={W} ==="
                        print(hdr, flush=True)
                        lf.write(hdr + "\n")
                        cmd = [
                            EXACT_BIN, "bfs", rom, pad,
                            "--start-step", str(sstep),
                            "--key", r_arg,
                            "--mask-byte", "074A:30",
                            "--mask-byte", "000D:00",
                            "--budget-pos", pos_spec,
                            "--budget-W", str(W),
                            "--max-depth", str(args.budget_depth),
                            "--max-mem-mb", str(args.max_mem_mb),
                            "--threads", str(args.threads),
                        ]
                        run_one(cmd, lf)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
