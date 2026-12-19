#!/usr/bin/env python3
"""Batch runner: capture Mesen traces locally, ratnes traces in ONE builder
call, compare them, and print/write a summary table.

Skips work whose output trace files already exist.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from typing import Dict, List, Optional

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, "..", ".."))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import common  # noqa: E402
import diff as trace_diff  # noqa: E402
import mesen_trace  # noqa: E402


def _has_trace(out_dir: str, jid: str, emu: str) -> bool:
    gz = os.path.join(out_dir, f"{jid}.{emu}.ramtrace.gz")
    js = os.path.join(out_dir, f"{jid}.{emu}.ramtrace.json")
    return os.path.exists(gz) and os.path.exists(js)


def _run_mesen_batch(jobs: List[dict], out_dir: str, mesen_bin: str, force: bool) -> Dict[str, str]:
    errors: Dict[str, str] = {}
    todo = [j for j in jobs if force or not _has_trace(out_dir, j["id"], "mesen")]
    print(f"Mesen: {len(todo)} to run, {len(jobs) - len(todo)} cached", file=sys.stderr, flush=True)
    for idx, job in enumerate(todo, start=1):
        jid = job["id"]
        out_prefix = os.path.join(out_dir, f"{jid}.mesen")
        print(f"[{idx}/{len(todo)}] mesen {jid} ({job.get('frames', 'pad')} frames)...", file=sys.stderr, flush=True)
        try:
            meta = mesen_trace.run_trace(
                mesen_bin=mesen_bin,
                rom_spec=job["local_rom"],
                pad_path=job["pad"],
                out_prefix=out_prefix,
                frames_override=job.get("frames"),
                input_offset=int(job.get("mesen_offset", 0)),
                ram_spec=job.get("ram", "fill:00"),
                region=job.get("region", "auto"),
                timeout=job.get("job_timeout", 300),
            )
            print(f"  done in {meta['elapsed_seconds']}s", file=sys.stderr, flush=True)
        except Exception as exc:
            print(f"  FAILED {jid}: {exc}", file=sys.stderr, flush=True)
            errors[jid] = str(exc)
    return errors


def _run_ratnes_batch(
    jobs: List[dict],
    out_dir: str,
    ratnes_bin: str,
    builder_timeout: int,
    force: bool,
) -> Dict[str, str]:
    errors: Dict[str, str] = {}
    todo = [j for j in jobs if force or not _has_trace(out_dir, j["id"], "ratnes")]
    print(f"ratnes: {len(todo)} to run, {len(jobs) - len(todo)} cached", file=sys.stderr, flush=True)
    if not todo:
        return errors

    scratch_name = ".compare_batch_tmp"
    scratch_dir = os.path.join(REPO_ROOT, scratch_name)
    if os.path.exists(scratch_dir):
        shutil.rmtree(scratch_dir)
    os.makedirs(scratch_dir, exist_ok=True)
    try:
        # Copy unique pad files into scratch dir so the builder sandbox can read them.
        pad_map: Dict[str, str] = {}
        worker_jobs = []
        for job in todo:
            pad_abs = os.path.abspath(job["pad"])
            if pad_abs not in pad_map:
                rel = f"pad_{len(pad_map)}.pad"
                shutil.copy2(pad_abs, os.path.join(scratch_dir, rel))
                pad_map[pad_abs] = rel
            wj = dict(job)
            wj["pad"] = pad_map[pad_abs]
            wj.pop("local_rom", None)
            worker_jobs.append(wj)

        manifest_local = os.path.join(scratch_dir, "jobs.json")
        with open(manifest_local, "w", encoding="utf-8") as f:
            json.dump(worker_jobs, f, indent=2)

        builder_sh = os.path.join(REPO_ROOT, "tools", "builder.sh")
        env = os.environ.copy()
        env["RATNES_TIMEOUT"] = str(builder_timeout)

        with tempfile.NamedTemporaryFile(prefix="ratnes_tar_", suffix=".tar", delete=False) as tf:
            tar_path = tf.name
        try:
            t0 = time.monotonic()
            cmd = [
                builder_sh, "run",
                "python3", "/ratnes/tools/compare/batch_worker.py",
                f"/ratnes/{scratch_name}/jobs.json",
                ratnes_bin,
            ]
            with open(tar_path, "wb") as out_f:
                proc = subprocess.run(cmd, env=env, stdout=out_f, stderr=None, cwd=REPO_ROOT)
            dt = round(time.monotonic() - t0, 3)
            print(f"builder batch finished rc={proc.returncode} in {dt}s", file=sys.stderr, flush=True)
            if proc.returncode != 0:
                raise RuntimeError(f"tools/builder.sh exited {proc.returncode}")

            with tarfile.open(tar_path, mode="r:") as tar:
                for member in tar.getmembers():
                    name = os.path.basename(member.name)
                    if not name or name.startswith("."):
                        continue
                    extracted = tar.extractfile(member)
                    if extracted is None:
                        continue
                    data = extracted.read()
                    if name == "errors.json":
                        errors.update(json.loads(data.decode("utf-8")))
                    else:
                        with open(os.path.join(out_dir, name), "wb") as f:
                            f.write(data)
        finally:
            if os.path.exists(tar_path):
                os.remove(tar_path)
    finally:
        if os.path.exists(scratch_dir):
            shutil.rmtree(scratch_dir)
    return errors


def _format_table(rows: List[dict]) -> str:
    hdr = f"{'id':<38} {'verdict':<21} {'sh':>3} {'cmp':>6} {'fd':>6} {'fld':>6} {'n600':>5} {'rat_s':>6} {'mes_s':>6}"
    sep = "-" * len(hdr)
    lines = [hdr, sep]
    for r in rows:
        if "error" in r:
            lines.append(f"{r['id'][:38]:<38} ERROR: {r['error'][:60]}")
            continue
        fd = "-" if r["first_diff"] is None else str(r["first_diff"])
        fld = "-" if r["first_lasting_diff"] is None else str(r["first_lasting_diff"])
        rs = f"{r['ratnes_s']:.2f}" if r.get("ratnes_s") is not None else "-"
        ms = f"{r['mesen_s']:.2f}" if r.get("mesen_s") is not None else "-"
        lines.append(
            f"{r['id'][:38]:<38} {r['verdict']:<21} {r['shift']:>+3d} "
            f"{r['frames_compared']:>6} {fd:>6} {fld:>6} {r['diffs_next_600']:>5} {rs:>6} {ms:>6}"
        )
    return "\n".join(lines)


def run_batch(
    jobs_path: str,
    out_dir: str,
    mesen_bin: str,
    ratnes_bin: str,
    builder_timeout: int,
    skip_mesen: bool = False,
    skip_ratnes: bool = False,
    force: bool = False,
) -> List[dict]:
    with open(jobs_path, "r", encoding="utf-8") as f:
        jobs = json.load(f)
    os.makedirs(out_dir, exist_ok=True)

    mesen_err: Dict[str, str] = {}
    ratnes_err: Dict[str, str] = {}
    if not skip_mesen:
        mesen_err = _run_mesen_batch(jobs, out_dir, mesen_bin, force)
    if not skip_ratnes:
        ratnes_err = _run_ratnes_batch(jobs, out_dir, ratnes_bin, builder_timeout, force)

    rows: List[dict] = []
    for job in jobs:
        jid = job["id"]
        if jid in mesen_err or jid in ratnes_err:
            err = "; ".join(
                p for p in [
                    f"mesen: {mesen_err[jid]}" if jid in mesen_err else "",
                    f"ratnes: {ratnes_err[jid].splitlines()[0]}" if jid in ratnes_err else "",
                ] if p
            )
            rows.append({"id": jid, "error": err})
            continue
        if not (_has_trace(out_dir, jid, "ratnes") and _has_trace(out_dir, jid, "mesen")):
            rows.append({"id": jid, "error": "missing trace"})
            continue
        ra, ma = common.read_ramtrace(os.path.join(out_dir, f"{jid}.ratnes"))
        rb, mb = common.read_ramtrace(os.path.join(out_dir, f"{jid}.mesen"))
        res = trace_diff.compare_two(ra, ma, f"{jid}.ratnes", rb, mb, f"{jid}.mesen")
        res["id"] = jid
        res["ratnes_s"] = ma.get("elapsed_seconds")
        res["mesen_s"] = mb.get("elapsed_seconds")
        if "meta" in job:
            res["meta"] = job["meta"]
        rows.append(res)

    results_json = os.path.join(out_dir, "results.json")
    with open(results_json, "w", encoding="utf-8") as f:
        json.dump(rows, f, indent=2)
        f.write("\n")

    results_tsv = os.path.join(out_dir, "results.tsv")
    with open(results_tsv, "w", encoding="utf-8") as f:
        f.write("id\tverdict\tshift\tframes_compared\tfirst_diff\tfirst_lasting_diff\tdiffs_next_600\tlasting_addrs\tratnes_s\tmesen_s\n")
        for r in rows:
            if "error" in r:
                f.write(f"{r['id']}\terror\t\t\t\t\t\t{r['error']}\t\t\n")
                continue
            addrs = ",".join(f"{d['addr']}:{d['a']}/{d['b']}" for d in r["lasting_diff_addrs"][:8])
            f.write(
                f"{r['id']}\t{r['verdict']}\t{r['shift']}\t{r['frames_compared']}\t"
                f"{r['first_diff'] if r['first_diff'] is not None else ''}\t"
                f"{r['first_lasting_diff'] if r['first_lasting_diff'] is not None else ''}\t"
                f"{r['diffs_next_600']}\t{addrs}\t{r.get('ratnes_s', '')}\t{r.get('mesen_s', '')}\n"
            )

    print(_format_table(rows))
    return rows


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run a batch of ratnes vs Mesen RAM trace comparisons.")
    p.add_argument("jobs", help="Path to jobs JSON manifest")
    p.add_argument("--out", required=True, help="Output directory for traces and results")
    p.add_argument("--mesen", default=common.env_path("RATNES_REF_MESEN", common.DEFAULT_REF_MESEN))
    p.add_argument("--ratnes", default="/work/build/ratnes-fast")
    p.add_argument("--builder-timeout", type=int, default=2400)
    p.add_argument("--skip-mesen", action="store_true")
    p.add_argument("--skip-ratnes", action="store_true")
    p.add_argument("--force", action="store_true", help="Re-run even if trace files already exist")
    return p.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    run_batch(
        jobs_path=args.jobs,
        out_dir=args.out,
        mesen_bin=args.mesen,
        ratnes_bin=args.ratnes,
        builder_timeout=args.builder_timeout,
        skip_mesen=args.skip_mesen,
        skip_ratnes=args.skip_ratnes,
        force=args.force,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
