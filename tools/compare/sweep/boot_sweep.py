#!/usr/bin/env python3
"""Host driver for the commercial ROM boot sweep (all supported mappers).

Batches ROMs from RATNES_GAMES_INDEX into builder runs using builder_boot.py,
stores per-game JSONL results strictly under --out (default
~/.cache/ratnes/work/sweep2/), and prints per-mapper aggregate counts.
"""
from __future__ import annotations

import argparse
import collections
import json
import os
import shutil
import subprocess
import sys
import time
from typing import Dict, List, Optional

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
COMPARE_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
REPO_ROOT = os.path.abspath(os.path.join(COMPARE_DIR, "..", ".."))
if COMPARE_DIR not in sys.path:
    sys.path.insert(0, COMPARE_DIR)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import commercial  # noqa: E402
import common  # noqa: E402

# Boards added since the round-2 sweep (which covered 0-4, 7, 11, 13, 21-25, 34, 66, 69, 71).
NEW_MAPPERS = {5, 9, 10, 28, 78, 118, 180}


def load_done_ids(results_path: str) -> Dict[str, dict]:
    done: Dict[str, dict] = {}
    if not os.path.exists(results_path):
        return done
    with open(results_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if "id" in rec:
                done[rec["id"]] = rec
    return done


def run_batch(
    chunk: List[dict],
    pad_path: str,
    out_jsonl: str,
    build_fast: bool,
    frames: int,
    job_timeout: int,
    builder_timeout: int,
    ratnes_bin: str,
) -> int:
    scratch = os.path.join(REPO_ROOT, ".compare_batch_tmp")
    if os.path.exists(scratch):
        shutil.rmtree(scratch)
    os.makedirs(scratch, exist_ok=True)
    try:
        shutil.copy2(pad_path, os.path.join(scratch, "start600.pad"))
        jobs = [
            {
                "id": r["id"],
                "mapper": r["mapper"],
                "zip": r["zip"],
                "builder_rom": r["builder_rom"],
                "frames": frames,
                "job_timeout": job_timeout,
            }
            for r in chunk
        ]
        manifest = {"pad": "start600.pad", "jobs": jobs}
        with open(os.path.join(scratch, "boot_jobs.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f)

        cmd = [
            os.path.join(REPO_ROOT, "tools", "builder.sh"),
            "run",
            "python3",
            "/ratnes/tools/compare/sweep/builder_boot.py",
        ]
        if build_fast:
            cmd.append("--build-fast")
        cmd.extend(["/ratnes/.compare_batch_tmp/boot_jobs.json", ratnes_bin])

        env = os.environ.copy()
        env["RATNES_TIMEOUT"] = str(builder_timeout)
        t0 = time.monotonic()
        with open(out_jsonl, "wb") as out_f:
            proc = subprocess.run(cmd, env=env, stdout=out_f, stderr=None, cwd=REPO_ROOT)
        dt = round(time.monotonic() - t0, 1)
        print(f"[boot_sweep] batch size={len(chunk)} rc={proc.returncode} elapsed={dt}s -> {out_jsonl}", file=sys.stderr, flush=True)
        return proc.returncode
    finally:
        if os.path.exists(scratch):
            shutil.rmtree(scratch)


def summarize(results_path: str) -> None:
    recs = load_done_ids(results_path)
    by_mapper: Dict[int, collections.Counter] = collections.defaultdict(collections.Counter)
    for rec in recs.values():
        m = int(rec["mapper"])
        st = rec["status"]
        by_mapper[m]["total"] += 1
        by_mapper[m][st] += 1
        if st == "ok":
            if rec.get("ram_changes"):
                by_mapper[m]["ram_changes"] += 1
            else:
                by_mapper[m]["ram_static"] += 1

    print(f"Total recorded: {len(recs)}")
    print(f"{'Mapper':>6} {'Total':>6} {'OK':>6} {'Actv':>6} {'Stat':>6} {'Ref':>5} {'Crsh':>5} {'Time':>5} {'Err':>5}")
    totals = collections.Counter()
    for m in sorted(by_mapper):
        c = by_mapper[m]
        totals.update(c)
        err = c["pipe_error"] + c["load_error"] + c["worker_error"] + c["unknown"]
        print(f"{m:>6} {c['total']:>6} {c['ok']:>6} {c['ram_changes']:>6} {c['ram_static']:>6} {c['refused']:>5} {c['crash']:>5} {c['timeout']:>5} {err:>5}")
    err_t = totals["pipe_error"] + totals["load_error"] + totals["worker_error"] + totals["unknown"]
    print(f"{'ALL':>6} {totals['total']:>6} {totals['ok']:>6} {totals['ram_changes']:>6} {totals['ram_static']:>6} {totals['refused']:>5} {totals['crash']:>5} {totals['timeout']:>5} {err_t:>5}")


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run commercial boot sweep across all supported mappers.")
    p.add_argument("--out", default=os.path.expanduser("~/.cache/ratnes/work/sweep2"))
    p.add_argument("--index", default=common.env_path("RATNES_GAMES_INDEX", common.DEFAULT_GAMES_INDEX))
    p.add_argument("--zips", default=common.env_path("RATNES_GAMES_ZIPS", common.DEFAULT_GAMES_ZIPS))
    p.add_argument("--batch-size", type=int, default=500)
    p.add_argument("--batch-name", default=None)
    p.add_argument("--build-fast", action="store_true")
    p.add_argument("--frames", type=int, default=600)
    p.add_argument("--job-timeout", type=int, default=60)
    p.add_argument("--builder-timeout", type=int, default=2400)
    p.add_argument("--ratnes-bin", default="/work/build/ratnes-fast")
    p.add_argument("--summarize-only", action="store_true")
    p.add_argument("--new-first", action="store_true", help="Put newly supported mappers first in todo order")
    p.add_argument("--mappers", default="", help="Comma-separated mapper numbers to sweep (default: all supported)")
    return p.parse_args(argv)


def parse_mappers(spec: str) -> Optional[set]:
    """`"5,9"` -> {5, 9}; empty -> None (every supported mapper). Unsupported numbers are an error."""
    if not spec.strip():
        return None
    out = {int(x) for x in spec.split(",") if x.strip()}
    bad = sorted(out - set(common.SUPPORTED_MAPPERS))
    if bad:
        raise ValueError(f"mappers not supported by crates/cart: {bad}")
    return out


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    os.makedirs(args.out, exist_ok=True)
    results_path = os.path.join(args.out, "results.jsonl")
    if args.summarize_only:
        summarize(results_path)
        return 0

    pad_path = commercial.ensure_start600_pad(os.path.join(args.out, "start600.pad"))
    all_roms = commercial.load_supported_roms(args.index, args.zips)
    only = parse_mappers(args.mappers)
    if only is not None:
        all_roms = [r for r in all_roms if r["mapper"] in only]
    if args.new_first:
        all_roms.sort(key=lambda r: (0 if r["mapper"] in NEW_MAPPERS else 1, r["mapper"], r["id"]))
    else:
        all_roms.sort(key=lambda r: (r["mapper"], r["id"]))

    done = load_done_ids(results_path)
    todo = [r for r in all_roms if r["id"] not in done]
    print(f"[boot_sweep] total={len(all_roms)} done={len(done)} todo={len(todo)}", file=sys.stderr, flush=True)
    if not todo:
        summarize(results_path)
        return 0

    chunk = todo[: args.batch_size]
    bname = args.batch_name or f"batch_{int(time.time())}.jsonl"
    out_jsonl = os.path.join(args.out, bname)
    rc = run_batch(
        chunk=chunk,
        pad_path=pad_path,
        out_jsonl=out_jsonl,
        build_fast=args.build_fast,
        frames=args.frames,
        job_timeout=args.job_timeout,
        builder_timeout=args.builder_timeout,
        ratnes_bin=args.ratnes_bin,
    )
    if os.path.exists(out_jsonl):
        with open(out_jsonl, "r", encoding="utf-8") as src, open(results_path, "a", encoding="utf-8") as dst:
            for line in src:
                line = line.strip()
                if not line:
                    continue
                try:
                    json.loads(line)
                except json.JSONDecodeError:
                    continue
                dst.write(line + "\n")
    summarize(results_path)
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
