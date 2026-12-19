#!/usr/bin/env python3
"""Remote batch worker executed inside the builder sandbox by run.py.

Runs ratnes_trace.py for every job listed in a JSON manifest and writes a
single uncompressed tar archive of the resulting .ramtrace.gz/.ramtrace.json
files (plus errors.json if any job failed) to stdout. All logs go to stderr.
"""
from __future__ import annotations

import json
import os
import sys
import tarfile
import tempfile
import traceback
from typing import List, Optional

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import ratnes_trace  # noqa: E402


def main(argv: Optional[List[str]] = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    if len(args) < 1:
        print("usage: batch_worker.py MANIFEST.json [RATNES_BIN]", file=sys.stderr)
        return 2
    manifest_path = args[0]
    ratnes_bin = args[1] if len(args) >= 2 else os.environ.get("RATNES", "/work/build/ratnes-fast")

    with open(manifest_path, "r", encoding="utf-8") as f:
        jobs = json.load(f)

    manifest_dir = os.path.dirname(os.path.abspath(manifest_path))
    errors = {}
    produced = []

    with tempfile.TemporaryDirectory(prefix="ratnes_batch_") as out_dir:
        for idx, job in enumerate(jobs, start=1):
            jid = job["id"]
            rom = job["builder_rom"]
            pad = job["pad"]
            if not os.path.isabs(pad):
                pad = os.path.join(manifest_dir, pad)
            out_prefix = os.path.join(out_dir, f"{jid}.ratnes")
            print(f"[{idx}/{len(jobs)}] ratnes {jid} ({job.get('frames', 'pad')} frames)...", file=sys.stderr, flush=True)
            try:
                meta = ratnes_trace.run_trace(
                    ratnes_bin=ratnes_bin,
                    rom_spec=rom,
                    pad_path=pad,
                    out_prefix=out_prefix,
                    frames_override=job.get("frames"),
                    input_offset=int(job.get("ratnes_offset", 0)),
                    ram_spec=job.get("ram", "fill:00"),
                    alignment=int(job.get("alignment", 0)),
                    ane_magic=int(str(job.get("ane_magic", "ee")), 16),
                    lxa_magic=int(str(job.get("lxa_magic", "ff")), 16),
                    timeout=job.get("job_timeout"),
                )
                print(f"  done in {meta['elapsed_seconds']}s", file=sys.stderr, flush=True)
                produced.append((f"{jid}.ratnes.ramtrace.gz", out_prefix + ".ramtrace.gz"))
                produced.append((f"{jid}.ratnes.ramtrace.json", out_prefix + ".ramtrace.json"))
            except Exception as exc:
                tb = traceback.format_exc(limit=3)
                print(f"  FAILED {jid}: {exc}", file=sys.stderr, flush=True)
                errors[jid] = f"{exc}\n{tb}"

        err_path = os.path.join(out_dir, "errors.json")
        with open(err_path, "w", encoding="utf-8") as f:
            json.dump(errors, f, indent=2)
        produced.append(("errors.json", err_path))

        # Write a single tar stream to stdout.
        with tarfile.open(fileobj=sys.stdout.buffer, mode="w|") as tf:
            for arcname, filepath in produced:
                tf.add(filepath, arcname=arcname)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
