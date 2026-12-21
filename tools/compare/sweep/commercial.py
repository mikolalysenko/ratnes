#!/usr/bin/env python3
"""Part 3 resumable commercial ROM sweep (600 frames each, mappers 0/1/2/3/4/7).

Runs every game in index.tsv on a supported board for 600 frames (idle 300,
then Start held 1 frame every 60 frames) in ratnes (2 concurrent processes on
the builder, <10 min per call) and Mesen 2.1.1 locally. Writes one compact JSON
result file per ROM and deletes raw .ramtrace.gz files immediately.
"""
from __future__ import annotations

import argparse
import csv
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
COMPARE_DIR = os.path.abspath(os.path.join(SCRIPT_DIR, ".."))
REPO_ROOT = os.path.abspath(os.path.join(COMPARE_DIR, "..", ".."))
if COMPARE_DIR not in sys.path:
    sys.path.insert(0, COMPARE_DIR)
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import common  # noqa: E402
import compare_multi  # noqa: E402
import mesen_trace  # noqa: E402

# index.tsv holds mapper numbers as text.
SUPPORTED_MAPPERS = {str(m) for m in common.SUPPORTED_MAPPERS}


def make_slug(zip_name: str, mapper: str, sha1: str) -> str:
    stem = zip_name[:-4] if zip_name.lower().endswith(".zip") else zip_name
    s = "".join(c if c.isalnum() else "_" for c in stem)
    while "__" in s:
        s = s.replace("__", "_")
    s = s.strip("_")[:36]
    return f"m{mapper}_{s}_{sha1[:8]}"


def ensure_start600_pad(path: str) -> str:
    if not os.path.exists(path):
        frames = [
            common.PadFrame(0x08 if (f >= 300 and (f - 300) % 60 == 0) else 0x00, 0)
            for f in range(600)
        ]
        common.write_pad_file(
            path,
            common.PadFile(
                headers={"source": "synthetic: idle 300 then Start 1f/60f", "region": "ntsc", "frames": "600"},
                frames=frames,
            ),
        )
    return path


def load_supported_roms(index_path: str, zips_dir: str) -> List[dict]:
    rows: List[dict] = []
    with open(index_path, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            m = row["mapper"]
            if m not in SUPPORTED_MAPPERS:
                continue
            zn = row["zip"]
            lp = os.path.join(zips_dir, zn)
            if not os.path.exists(lp):
                continue
            rows.append({
                "id": make_slug(zn, m, row["sha1_file"]),
                "mapper": int(m),
                "zip": zn,
                "local_rom": lp,
                "builder_rom": "/games/nes-zips/" + zn,
                "prg_kib": int(row["prg_kib"]),
                "chr_kib": int(row["chr_kib"]),
                "header": row["header"],
                "battery": row["battery"],
                "sha1_file": row["sha1_file"],
            })
    return rows


def run_ratnes_batch(chunk: List[dict], pad_path: str, out_dir: str, ratnes_bin: str = "/work/build/ratnes-fast", builder_timeout: int = 580) -> Dict[str, str]:
    errors: Dict[str, str] = {}
    scratch = os.path.join(REPO_ROOT, ".compare_batch_tmp")
    if os.path.exists(scratch):
        shutil.rmtree(scratch)
    os.makedirs(scratch, exist_ok=True)
    try:
        shutil.copy2(pad_path, os.path.join(scratch, "start600.pad"))
        jobs = [
            {
                "id": r["id"],
                "builder_rom": r["builder_rom"],
                "pad": "start600.pad",
                "frames": 600,
                "ratnes_offset": 0,
                "ram": "fill:00",
                "job_timeout": 90,
            }
            for r in chunk
        ]
        with open(os.path.join(scratch, "jobs.json"), "w", encoding="utf-8") as f:
            json.dump(jobs, f)
        env = os.environ.copy()
        env["RATNES_TIMEOUT"] = str(builder_timeout)
        with tempfile.NamedTemporaryFile(prefix="ratnes_comm_", suffix=".tar", delete=False) as tf:
            tar_path = tf.name
        try:
            t0 = time.monotonic()
            cmd = [
                os.path.join(REPO_ROOT, "tools", "builder.sh"), "run",
                "python3", "/ratnes/tools/compare/sweep/builder_parallel.py",
                "/ratnes/.compare_batch_tmp/jobs.json",
                ratnes_bin,
            ]
            with open(tar_path, "wb") as out_f:
                proc = subprocess.run(cmd, env=env, stdout=out_f, stderr=None, cwd=REPO_ROOT)
            dt = round(time.monotonic() - t0, 1)
            print(f"[builder] commercial chunk {len(chunk)} rc={proc.returncode} in {dt}s", file=sys.stderr, flush=True)
            if proc.returncode != 0:
                raise RuntimeError(f"builder.sh exited {proc.returncode}")
            with tarfile.open(tar_path, "r:") as tar:
                for m in tar.getmembers():
                    name = os.path.basename(m.name)
                    ef = tar.extractfile(m)
                    if ef is None:
                        continue
                    data = ef.read()
                    if name == "errors.json":
                        errors.update(json.loads(data.decode("utf-8")))
                    else:
                        with open(os.path.join(out_dir, name), "wb") as f:
                            f.write(data)
        finally:
            if os.path.exists(tar_path):
                os.remove(tar_path)
    finally:
        if os.path.exists(scratch):
            shutil.rmtree(scratch)
    return errors


def run_sweep(
    out_dir: str,
    index_path: str,
    zips_dir: str,
    mesen_bin: str,
    batch_size: int = 120,
    max_batches: int = 1,
    mappers: Optional[List[int]] = None,
) -> None:
    os.makedirs(out_dir, exist_ok=True)
    pad_path = ensure_start600_pad(os.path.join(out_dir, "start600.pad"))
    all_roms = load_supported_roms(index_path, zips_dir)
    if mappers:
        all_roms = [r for r in all_roms if r["mapper"] in mappers]
    todo = [r for r in all_roms if not os.path.exists(os.path.join(out_dir, f"{r['id']}.json"))]
    print(f"[commercial] total={len(all_roms)} done={len(all_roms) - len(todo)} todo={len(todo)}", file=sys.stderr, flush=True)

    for bidx in range(max_batches):
        chunk = todo[bidx * batch_size : (bidx + 1) * batch_size]
        if not chunk:
            break
        print(f"[commercial] batch {bidx + 1}/{max_batches}: {len(chunk)} ROMs", file=sys.stderr, flush=True)
        with tempfile.TemporaryDirectory(prefix="sw_comm_") as tmp_dir:
            rat_errs = run_ratnes_batch(chunk, pad_path, tmp_dir)
            for idx, r in enumerate(chunk, 1):
                rid = r["id"]
                res_path = os.path.join(out_dir, f"{rid}.json")
                entry = {
                    "id": rid,
                    "mapper": r["mapper"],
                    "prg_kib": r["prg_kib"],
                    "chr_kib": r["chr_kib"],
                    "header": r["header"],
                    "battery": r["battery"],
                }
                if rid in rat_errs:
                    entry["ratnes_error"] = rat_errs[rid].splitlines()[0]
                try:
                    mes_pref = os.path.join(tmp_dir, f"{rid}.mesen")
                    mesen_trace.run_trace(mesen_bin, r["local_rom"], pad_path, mes_pref, frames_override=600, input_offset=0, ram_spec="fill:00", region="auto", timeout=60)
                    raw_m, meta_m = common.read_ramtrace(mes_pref)
                    entry["mesen_elapsed_s"] = meta_m.get("elapsed_seconds")
                    entry["mesen_ram_changes"] = compare_multi.ram_changes_after_frame2(raw_m)
                    for ext in (".ramtrace.gz", ".ramtrace.json"):
                        p = mes_pref + ext
                        if os.path.exists(p):
                            os.remove(p)

                    rat_pref = os.path.join(tmp_dir, f"{rid}.ratnes")
                    if os.path.exists(rat_pref + ".ramtrace.gz"):
                        raw_r, meta_r = common.read_ramtrace(rat_pref)
                        entry["ratnes_elapsed_s"] = meta_r.get("elapsed_seconds")
                        entry["ratnes_ram_changes"] = compare_multi.ram_changes_after_frame2(raw_r)
                        entry["comparison"] = compare_multi.compare_pair_compact(raw_r, raw_m, "ratnes", "mesen")
                        for ext in (".ramtrace.gz", ".ramtrace.json"):
                            p = rat_pref + ext
                            if os.path.exists(p):
                                os.remove(p)
                except Exception as exc:
                    entry["error"] = str(exc)
                with open(res_path, "w", encoding="utf-8") as f:
                    json.dump(entry, f, indent=2)
                    f.write("\n")
                if idx % 20 == 0 or idx == len(chunk):
                    print(f"  compared {idx}/{len(chunk)}", file=sys.stderr, flush=True)


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Resumable commercial ROM sweep across supported boards.")
    p.add_argument("--out", default=os.path.expanduser("~/.cache/ratnes/work/harness/sweep/commercial_all"))
    p.add_argument("--index", default=common.env_path("RATNES_GAMES_INDEX", common.DEFAULT_GAMES_INDEX))
    p.add_argument("--zips", default=common.env_path("RATNES_GAMES_ZIPS", common.DEFAULT_GAMES_ZIPS))
    p.add_argument("--mesen", default=common.env_path("RATNES_REF_MESEN", common.DEFAULT_REF_MESEN))
    p.add_argument("--batch-size", type=int, default=120)
    p.add_argument("--max-batches", type=int, default=1)
    p.add_argument("--mappers", default="", help="Comma-separated mapper numbers (default: all supported)")
    return p.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    run_sweep(
        out_dir=args.out,
        index_path=args.index,
        zips_dir=args.zips,
        mesen_bin=args.mesen,
        batch_size=args.batch_size,
        max_batches=args.max_batches,
        mappers=[int(m) for m in args.mappers.split(",") if m],
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
