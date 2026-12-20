#!/usr/bin/env python3
"""Remote builder worker: builds /work/build/ratnes-fast if missing, runs
tools.compare.ratnes_trace across a manifest of jobs (up to 2 workers in
parallel to use the builder's cores), and writes a tar stream to stdout.
All progress logs go to stderr.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import traceback

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from tools.compare import ratnes_trace  # noqa: E402


def ensure_ratnes_fast(ratnes_bin: str) -> None:
    if os.path.isfile(ratnes_bin) and os.access(ratnes_bin, os.X_OK):
        return
    print(f"Building {ratnes_bin} via make fast...", file=sys.stderr, flush=True)
    proc = subprocess.run(
        ["make", "OUT=/work/build", "RATTLE=/rattle/rattle", "fast"],
        cwd=REPO_ROOT,
        stdout=sys.stderr,
        stderr=sys.stderr,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"make fast failed with rc={proc.returncode}")


def run_one(job: dict, manifest_dir: str, out_dir: str, ratnes_bin: str) -> tuple:
    jid = job["id"]
    rom = job["builder_rom"]
    pad = job["pad"]
    if not os.path.isabs(pad):
        pad = os.path.join(manifest_dir, pad)
    out_prefix = os.path.join(out_dir, f"{jid}.ratnes")
    print(f"[start] {jid} ({job.get('frames', 'pad')} frames)", file=sys.stderr, flush=True)
    try:
        meta = ratnes_trace.run_trace(
            ratnes_bin=ratnes_bin,
            rom_spec=rom,
            pad_path=pad,
            out_prefix=out_prefix,
            frames_override=job.get("frames"),
            input_offset=int(job.get("ratnes_offset", 0)),
            ram_spec=job.get("ram", "fill:00"),
        )
        print(f"[done]  {jid} in {meta['elapsed_seconds']}s", file=sys.stderr, flush=True)
        return (
            jid,
            None,
            [
                (f"{jid}.ratnes.ramtrace.gz", out_prefix + ".ramtrace.gz"),
                (f"{jid}.ratnes.ramtrace.json", out_prefix + ".ramtrace.json"),
            ],
        )
    except Exception as exc:
        tb = traceback.format_exc(limit=4)
        print(f"[FAIL]  {jid}: {exc}", file=sys.stderr, flush=True)
        return (jid, f"{exc}\n{tb}", [])


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: builder_trace_worker.py MANIFEST.json [RATNES_BIN] [WORKERS]", file=sys.stderr)
        return 2
    manifest_path = sys.argv[1]
    ratnes_bin = sys.argv[2] if len(sys.argv) >= 3 else "/work/build/ratnes-fast"
    workers = int(sys.argv[3]) if len(sys.argv) >= 4 else 2

    ensure_ratnes_fast(ratnes_bin)

    with open(manifest_path, "r", encoding="utf-8") as f:
        jobs = json.load(f)
    manifest_dir = os.path.dirname(os.path.abspath(manifest_path))

    errors = {}
    produced = []
    with tempfile.TemporaryDirectory(prefix="lift_traces_") as out_dir:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            futs = [ex.submit(run_one, j, manifest_dir, out_dir, ratnes_bin) for j in jobs]
            for fut in concurrent.futures.as_completed(futs):
                jid, err, files = fut.result()
                if err:
                    errors[jid] = err
                else:
                    produced.extend(files)

        err_path = os.path.join(out_dir, "errors.json")
        with open(err_path, "w", encoding="utf-8") as f:
            json.dump(errors, f, indent=2)
        produced.append(("errors.json", err_path))

        with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tf:
            for arcname, filepath in produced:
                tf.add(filepath, arcname=arcname)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
