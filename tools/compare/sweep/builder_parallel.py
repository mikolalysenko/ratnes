#!/usr/bin/env python3
"""Parallel batch worker for the builder sandbox (strictly max_workers=2).

Runs ratnes_trace.py for every job in a JSON manifest using at most 2
concurrent ratnes processes, trims pads to max_frames (default 60,000),
and writes one uncompressed tar stream of .ramtrace.gz/.ramtrace.json
files plus errors.json to stdout. All progress logs go to stderr.
"""
from __future__ import annotations

import concurrent.futures
import json
import os
import sys
import tarfile
import tempfile
import traceback
from typing import Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
COMPARE_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
if COMPARE_DIR not in sys.path:
    sys.path.insert(0, COMPARE_DIR)

import ratnes_trace  # noqa: E402


def _run_one(args: Tuple[int, int, dict, str, str, str]) -> Tuple[str, List[Tuple[str, str]], Optional[str]]:
    idx, total, job, manifest_dir, out_dir, ratnes_bin = args
    jid = job["id"]
    rom = job["builder_rom"]
    pad = job["pad"]
    if not os.path.isabs(pad):
        pad = os.path.join(manifest_dir, pad)
    frames = job.get("frames")
    offset = int(job.get("ratnes_offset", 0))
    timeout = job.get("job_timeout", 480)
    pref = os.path.join(out_dir, f"{jid}.ratnes")
    print(f"[{idx}/{total}] start {jid} ({frames or 'pad'}f)...", file=sys.stderr, flush=True)
    try:
        meta = ratnes_trace.run_trace(
            ratnes_bin=ratnes_bin,
            rom_spec=rom,
            pad_path=pad,
            out_prefix=pref,
            frames_override=frames,
            input_offset=offset,
            ram_spec=job.get("ram", "fill:00"),
            alignment=int(job.get("alignment", 0)),
            ane_magic=int(str(job.get("ane_magic", "ee")), 16),
            lxa_magic=int(str(job.get("lxa_magic", "ff")), 16),
            timeout=timeout,
            reset_point=job.get("reset_point", "auto"),
            get_first=job.get("get_first"),
            dot_offset=job.get("dot_offset"),
            reset_at=ratnes_trace.parse_reset_at(job.get("reset_at", "240,0")),
        )
        print(f"[{idx}/{total}] done {jid} in {meta['elapsed_seconds']}s", file=sys.stderr, flush=True)
        return jid, [
            (f"{jid}.ratnes.ramtrace.gz", pref + ".ramtrace.gz"),
            (f"{jid}.ratnes.ramtrace.json", pref + ".ramtrace.json"),
        ], None
    except Exception as exc:
        print(f"[{idx}/{total}] FAILED {jid}: {exc}", file=sys.stderr, flush=True)
        return jid, [], f"{exc}\n{traceback.format_exc(limit=3)}"


def main(argv: Optional[List[str]] = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) < 1:
        print("usage: builder_parallel.py MANIFEST.json [RATNES_BIN]", file=sys.stderr)
        return 2
    manifest_path = args[0]
    ratnes_bin = args[1] if len(args) >= 2 else os.environ.get("RATNES", "/work/build/ratnes-fast")
    with open(manifest_path, "r", encoding="utf-8") as f:
        jobs = json.load(f)
    manifest_dir = os.path.dirname(os.path.abspath(manifest_path))

    errors: Dict[str, str] = {}
    produced: List[Tuple[str, str]] = []

    with tempfile.TemporaryDirectory(prefix="ratnes_par_") as out_dir:
        tasks = [(i + 1, len(jobs), job, manifest_dir, out_dir, ratnes_bin) for i, job in enumerate(jobs)]
        # Strictly 2 concurrent processes inside the builder sandbox.
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            for jid, files, err in pool.map(_run_one, tasks):
                if err is not None:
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
