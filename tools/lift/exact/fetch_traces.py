#!/usr/bin/env python3
"""Host-side driver to fetch ratnes console RAM traces for SMB runs in batched builder calls.

Uses environment variables with ~-relative defaults:
  RATNES_CORPUS      default: ~/.cache/ratnes/work/corpus
  RATNES_LIFT_WORK   default: ~/.cache/ratnes/work/lift/exact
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

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.abspath(os.path.join(SCRIPT_DIR, "..", "..", ".."))

DEFAULT_CORPUS = "~/.cache/ratnes/work/corpus"
DEFAULT_WORK = "~/.cache/ratnes/work/lift/exact"
BUILDER_SMB_ROM = "/games/nes-zips/Super Mario Bros. (World).zip"

BATCHES = {
    "1": ["idle40k", "select5k", "1330", "1332", "4444", "6313", "6785", "6972", "6555", "1331"],
    "2": ["1349", "1962", "3665", "3728", "4313"],
    "3": ["3648", "1895", "2676", "2977"],
}


def env_path(var: str, default: str) -> str:
    return os.path.expanduser(os.environ.get(var, default))


def ensure_synthetic_pads(pads_dir: str) -> dict:
    os.makedirs(pads_dir, exist_ok=True)
    idle_path = os.path.join(pads_dir, "idle40k.pad")
    if not os.path.exists(idle_path):
        with open(idle_path, "w", encoding="utf-8") as f:
            f.write("# synthetic idle run: 40100 frames no input\n")
            for _ in range(40100):
                f.write("........\n")

    select_path = os.path.join(pads_dir, "select5k.pad")
    if not os.path.exists(select_path):
        press_frames = {40, 60, 80, 100, 140, 180, 240, 500, 1000, 1500, 2000, 2500, 3000, 3500, 4000, 4500}
        with open(select_path, "w", encoding="utf-8") as f:
            f.write("# synthetic select-only run: 5000 frames with periodic Select presses\n")
            for i in range(5000):
                f.write(".....S..\n" if i in press_frames else "........\n")
    return {"idle40k": idle_path, "select5k": select_path}


def main() -> int:
    ap = argparse.ArgumentParser(description="Fetch ratnes RAM traces in batched builder calls.")
    ap.add_argument("--batch", choices=["1", "2", "3"], help="Predefined batch number")
    ap.add_argument("--ids", nargs="*", help="Explicit run IDs")
    ap.add_argument("--timeout", type=int, default=2400, help="RATNES_TIMEOUT seconds (default 2400)")
    ap.add_argument("--workers", type=int, default=2, help="Parallel workers on builder (default 2)")
    args = ap.parse_args()

    work_dir = env_path("RATNES_LIFT_WORK", DEFAULT_WORK)
    corpus_dir = env_path("RATNES_CORPUS", DEFAULT_CORPUS)
    traces_dir = os.path.join(work_dir, "traces")
    syn_dir = os.path.join(work_dir, "pads")
    os.makedirs(traces_dir, exist_ok=True)
    syn_pads = ensure_synthetic_pads(syn_dir)

    ids = args.ids if args.ids else (BATCHES[args.batch] if args.batch else [])
    if not ids:
        print("Specify --batch {1,2,3} or --ids ...", file=sys.stderr)
        return 2

    todo = []
    for rid in ids:
        gz = os.path.join(traces_dir, f"{rid}.ratnes.ramtrace.gz")
        js = os.path.join(traces_dir, f"{rid}.ratnes.ramtrace.json")
        if os.path.exists(gz) and os.path.exists(js):
            print(f"cached: {rid}", file=sys.stderr)
            continue
        if rid in syn_pads:
            pad_path = syn_pads[rid]
        else:
            pad_path = os.path.join(corpus_dir, "pads", "smb", f"{rid}.pad")
        if not os.path.exists(pad_path):
            print(f"missing pad file: {pad_path}", file=sys.stderr)
            return 1
        todo.append((rid, pad_path))

    if not todo:
        print("All requested traces are already cached.", file=sys.stderr)
        return 0

    scratch_name = ".lift_trace_tmp"
    scratch_dir = os.path.join(REPO_ROOT, scratch_name)
    if os.path.exists(scratch_dir):
        shutil.rmtree(scratch_dir)
    os.makedirs(scratch_dir, exist_ok=True)

    try:
        worker_jobs = []
        for idx, (rid, pad_path) in enumerate(todo):
            rel_pad = f"pad_{idx}.pad"
            shutil.copy2(pad_path, os.path.join(scratch_dir, rel_pad))
            worker_jobs.append({
                "id": rid,
                "builder_rom": BUILDER_SMB_ROM,
                "pad": rel_pad,
                "ratnes_offset": 0,
                "ram": "fill:00",
            })
        manifest_path = os.path.join(scratch_dir, "jobs.json")
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(worker_jobs, f, indent=2)

        with tempfile.NamedTemporaryFile(prefix="lift_tar_", suffix=".tar", delete=False) as tf:
            tar_path = tf.name
        try:
            env = os.environ.copy()
            env["RATNES_TIMEOUT"] = str(args.timeout)
            t0 = time.monotonic()
            cmd = [
                os.path.join(REPO_ROOT, "tools", "builder.sh"),
                "run",
                "python3",
                "/ratnes/tools/lift/exact/builder_trace_worker.py",
                f"/ratnes/{scratch_name}/jobs.json",
                "/work/build/ratnes-fast",
                str(args.workers),
            ]
            print(f"Launching builder batch ({len(todo)} jobs: {[r for r,_ in todo]})...", file=sys.stderr, flush=True)
            with open(tar_path, "wb") as out_f:
                proc = subprocess.run(cmd, env=env, stdout=out_f, stderr=None, cwd=REPO_ROOT)
            dt = round(time.monotonic() - t0, 1)
            print(f"Builder batch exited rc={proc.returncode} in {dt}s", file=sys.stderr, flush=True)
            if proc.returncode != 0:
                return proc.returncode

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
                        errs = json.loads(data.decode("utf-8"))
                        if errs:
                            print(f"Worker errors: {errs}", file=sys.stderr)
                    else:
                        with open(os.path.join(traces_dir, name), "wb") as f:
                            f.write(data)
        finally:
            if os.path.exists(tar_path):
                os.remove(tar_path)
    finally:
        if os.path.exists(scratch_dir):
            shutil.rmtree(scratch_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
