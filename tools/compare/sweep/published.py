#!/usr/bin/env python3
"""Part 2 sweep runner: published TASVideos runs (SMB, extreme, hard cases).

Compares ratnes against three reference emulators:
  - Mesen 2.1.1 (tools/compare/mesen_trace.py)
  - FCEUmm (tools/compare/libretro/trace.py --core fceumm)
  - Nestopia (tools/compare/libretro/trace.py --core nestopia)

Calibrates each reference's input_offset in [-2, +2] per run by maximizing
non-stack agreement across references (breaking ties toward SMB defaults:
mesen=0, nestopia=0, fceumm=+1). Caps runs at 60,000 frames, trims uploaded
pads to 60,000 frames, writes one compact JSON result per run, and deletes
raw .ramtrace.gz traces immediately after comparing so disk stays tiny.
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
from typing import Dict, List, Optional, Tuple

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

LIBRETRO_TRACE = os.path.join(COMPARE_DIR, "libretro", "trace.py")
SUPPORTED_MAPPERS = set(common.SUPPORTED_MAPPERS)
MAX_FRAMES = 60000
CAL_FRAMES = 2500
DEFAULT_OFFSETS = {"mesen": 0, "nestopia": 0, "fceumm": 1}


def _read_pad_meta(path: str) -> Tuple[Dict[str, str], int]:
    hdrs: Dict[str, str] = {}
    n = 0
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.startswith("#"):
                b = line[1:].strip()
                if ":" in b:
                    k, v = b.split(":", 1)
                    hdrs[k.strip()] = v.strip()
            elif line.strip():
                n += 1
    return hdrs, n


def _write_trimmed_pad(src: str, dst: str, max_frames: int) -> int:
    written = 0
    with open(src, "r", encoding="utf-8") as fin, open(dst, "w", encoding="utf-8") as fout:
        for line in fin:
            if line.startswith("#"):
                fout.write(line)
                continue
            if not line.strip():
                continue
            if written >= max_frames:
                break
            fout.write(line if line.endswith("\n") else line + "\n")
            written += 1
    return written


def _run_libretro(core: str, rom_zip: str, pad_path: str, out_prefix: str, frames: int, input_offset: int, timeout: int = 180) -> bytes:
    cmd = [
        sys.executable, LIBRETRO_TRACE,
        "--core", core,
        rom_zip, pad_path,
        "-o", out_prefix,
        "--frames", str(frames),
        "--input-offset", str(input_offset),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(f"libretro {core} failed ({proc.returncode}): {proc.stderr.strip()[:300]}")
    raw, _ = common.read_ramtrace(out_prefix)
    for ext in (".ramtrace.gz", ".ramtrace.json"):
        p = out_prefix + ext
        if os.path.exists(p):
            os.remove(p)
    return raw


def _run_mesen(mesen_bin: str, rom_zip: str, pad_path: str, out_prefix: str, frames: int, input_offset: int, region: str = "auto", timeout: int = 240) -> bytes:
    mesen_trace.run_trace(
        mesen_bin=mesen_bin,
        rom_spec=rom_zip,
        pad_path=pad_path,
        out_prefix=out_prefix,
        frames_override=frames,
        input_offset=input_offset,
        ram_spec="fill:00",
        region=region,
        timeout=timeout,
    )
    raw, _ = common.read_ramtrace(out_prefix)
    for ext in (".ramtrace.gz", ".ramtrace.json"):
        p = out_prefix + ext
        if os.path.exists(p):
            os.remove(p)
    return raw


def calibrate_offsets(
    mesen_bin: str,
    rom_zip: str,
    pad_path: str,
    n_frames: int,
    region: str,
    tmp_dir: str,
) -> Tuple[Dict[str, int], dict]:
    """Find best input_offset in -2..+2 for nestopia, fceumm, and mesen.

    Checks SMB-calibrated defaults (mesen=0, nestopia=0, fceumm=+1) first; if
    all three agree outside the stack for the entire calibration prefix, keep
    them without sweeping. Otherwise sweep -2..+2 allowing record shifts -2..+2.
    """
    cal_n = min(n_frames, CAL_FRAMES)
    nes_traces: Dict[int, bytes] = {}
    fce_traces: Dict[int, bytes] = {}
    nes_traces[0] = _run_libretro("nestopia", rom_zip, pad_path, os.path.join(tmp_dir, "c_nes_0"), cal_n, 0)
    fce_traces[1] = _run_libretro("fceumm", rom_zip, pad_path, os.path.join(tmp_dir, "c_fce_1"), cal_n, 1)
    p0 = compare_multi.compare_pair_compact(nes_traces[0], fce_traces[1], "nestopia", "fceumm", shift_range=(-2, 2))
    if p0["nonstack_first_lasting_diff"] is None and p0["frames_compared"] >= cal_n - 2:
        m0 = _run_mesen(mesen_bin, rom_zip, pad_path, os.path.join(tmp_dir, "c_mes_0"), cal_n, 0, region=region)
        pm0 = compare_multi.compare_pair_compact(nes_traces[0], m0, "nestopia", "mesen", shift_range=(-2, 2))
        if pm0["nonstack_first_lasting_diff"] is None and pm0["frames_compared"] >= cal_n - 2:
            return dict(DEFAULT_OFFSETS), {
                "cal_frames": cal_n,
                "nestopia_vs_fceumm_run_len": p0["frames_compared"],
                "nestopia_vs_fceumm_shift": p0["shift"],
                "mesen_run_len": pm0["frames_compared"],
                "method": "SMB defaults (mesen=0, nestopia=0, fceumm=+1) agreed cleanly across calibration prefix",
            }

    for d in (-2, -1, 0, 1, 2):
        if d not in nes_traces:
            nes_traces[d] = _run_libretro("nestopia", rom_zip, pad_path, os.path.join(tmp_dir, f"c_nes_{d}"), cal_n, d)
        if d not in fce_traces:
            fce_traces[d] = _run_libretro("fceumm", rom_zip, pad_path, os.path.join(tmp_dir, f"c_fce_{d}"), cal_n, d)

    # Pick (dn, df) maximizing longest agreement before first lasting non-stack diff.
    # Allow shift in -2..+2 because cores like FCEUmm sample 1 frame later than Nestopia/Mesen.
    best_key = None
    best_dn, best_df = 0, 1
    best_shift_nf = 0
    for dn in (-2, -1, 0, 1, 2):
        for df in (-2, -1, 0, 1, 2):
            p = compare_multi.compare_pair_compact(nes_traces[dn], fce_traces[df], "nestopia", "fceumm", shift_range=(-2, 2))
            run_len = p["nonstack_first_lasting_diff"] if p["nonstack_first_lasting_diff"] is not None else p["frames_compared"]
            tie = -abs(dn - DEFAULT_OFFSETS["nestopia"]) - abs(df - DEFAULT_OFFSETS["fceumm"])
            key = (run_len, p["nonstack_equal"], p["raw_equal"], tie)
            if best_key is None or key > best_key:
                best_key = key
                best_dn, best_df = dn, df
                best_shift_nf = p["shift"]

    # Try Mesen at best_dn first; sweep -2..+2 if it diverges before cal_n.
    best_dm = best_dn
    m_raw = _run_mesen(mesen_bin, rom_zip, pad_path, os.path.join(tmp_dir, f"c_mes_{best_dn}"), cal_n, best_dn, region=region)
    pm = compare_multi.compare_pair_compact(nes_traces[best_dn], m_raw, "nestopia", "mesen", shift_range=(-2, 2))
    pmf = compare_multi.compare_pair_compact(fce_traces[best_df], m_raw, "fceumm", "mesen", shift_range=(-2, 2))
    m_len = max(
        pm["nonstack_first_lasting_diff"] if pm["nonstack_first_lasting_diff"] is not None else pm["frames_compared"],
        pmf["nonstack_first_lasting_diff"] if pmf["nonstack_first_lasting_diff"] is not None else pmf["frames_compared"],
    )
    best_m_key = (
        m_len,
        pm["nonstack_equal"] + pmf["nonstack_equal"],
        pm["raw_equal"] + pmf["raw_equal"],
        -abs(best_dn - DEFAULT_OFFSETS["mesen"]),
    )

    if m_len < pm["frames_compared"]:
        for dm in (-2, -1, 0, 1, 2):
            if dm == best_dn:
                continue
            cand = _run_mesen(mesen_bin, rom_zip, pad_path, os.path.join(tmp_dir, f"c_mes_{dm}"), cal_n, dm, region=region)
            pc = compare_multi.compare_pair_compact(nes_traces[best_dn], cand, "nestopia", "mesen", shift_range=(-2, 2))
            cl = pc["nonstack_first_lasting_diff"] if pc["nonstack_first_lasting_diff"] is not None else pc["frames_compared"]
            pf = compare_multi.compare_pair_compact(fce_traces[best_df], cand, "fceumm", "mesen", shift_range=(-2, 2))
            fl = pf["nonstack_first_lasting_diff"] if pf["nonstack_first_lasting_diff"] is not None else pf["frames_compared"]
            key = (max(cl, fl), pc["nonstack_equal"] + pf["nonstack_equal"], pc["raw_equal"] + pf["raw_equal"], -abs(dm - DEFAULT_OFFSETS["mesen"]))
            if key > best_m_key:
                best_m_key = key
                best_dm = dm

    info = {
        "cal_frames": cal_n,
        "nestopia_vs_fceumm_run_len": best_key[0] if best_key else 0,
        "nestopia_vs_fceumm_shift": best_shift_nf,
        "mesen_run_len": best_m_key[0],
        "method": "sweep -2..+2 on min(frames,2500) allowing record shift -2..+2; max non-stack run length before lasting diff, then non-stack eq, then SMB defaults (mesen=0, nestopia=0, fceumm=+1)",
    }
    return {"mesen": best_dm, "nestopia": best_dn, "fceumm": best_df}, info


def _load_manifest_titles(group: str) -> Dict[str, dict]:
    corpus_dir = os.path.expanduser(common.env_path("RATNES_CORPUS", "~/.cache/ratnes/work/corpus"))
    man_map = {
        "smb": os.path.join(COMPARE_DIR, "corpus", "smb_runs.json"),
        "extreme": os.path.join(COMPARE_DIR, "corpus", "extreme_runs.json"),
        "hard_cases": os.path.join(corpus_dir, "hard_cases_runs.json"),
    }
    titles: Dict[str, dict] = {}
    path = man_map.get(group)
    if path and os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        rows = data.get("runs", []) if isinstance(data, dict) else data
        for row in rows:
            pid = str(row.get("id", ""))
            titles[pid] = {
                "title": row.get("title") or "",
                "game": row.get("game_name") or ("Super Mario Bros." if group == "smb" else ""),
                "branch": row.get("branch") or "",
                "emulator": row.get("emulator_version") or "",
                "current": bool(row.get("current")),
                "why_extreme": row.get("why_extreme") or "",
            }
    return titles


def build_group_plan(group: str, corpus_dir: str, zips_dir: str) -> List[dict]:
    with open(os.path.join(corpus_dir, "matches.json"), "r", encoding="utf-8") as f:
        matches = json.load(f)
    pad_dir = os.path.join(corpus_dir, "pads", group)
    titles = _load_manifest_titles(group)
    mkey = {"smb": "smb_runs", "extreme": "extreme_runs", "hard_cases": "hard_cases"}[group]

    plan: List[dict] = []
    for pf in sorted(os.listdir(pad_dir)):
        if not pf.endswith(".pad"):
            continue
        pid = pf[:-4]
        pad_path = os.path.join(pad_dir, pf)
        hdrs, raw_frames = _read_pad_meta(pad_path)
        tinfo = titles.get(pid, {})
        cand_keys = [f"{mkey}:{pid}", f"hard_cases:{pid}", f"nes_runs:{pid}"]
        game_name = tinfo.get("game")
        if game_name:
            cand_keys.append(f"hard_cases:{game_name}")
        match = None
        for ck in cand_keys:
            if ck in matches:
                match = matches[ck]
                break
        if match is None:
            plan.append({
                "id": pid, "group": group, "skip_reason": "unmatched_rom",
                "raw_frames": raw_frames, "region": hdrs.get("region", "ntsc"),
                "issues": hdrs.get("issues", ""), "pub": tinfo,
            })
            continue
        mapper = match.get("mapper")
        if mapper not in SUPPORTED_MAPPERS:
            plan.append({
                "id": pid, "group": group, "skip_reason": f"unsupported_mapper_{mapper}",
                "mapper": mapper, "raw_frames": raw_frames, "region": hdrs.get("region", "ntsc"),
                "issues": hdrs.get("issues", ""), "pub": tinfo,
            })
            continue
        zip_name = match["zip"]
        local_rom = os.path.join(zips_dir, zip_name)
        if not os.path.exists(local_rom):
            plan.append({
                "id": pid, "group": group, "skip_reason": "missing_local_zip",
                "mapper": mapper, "raw_frames": raw_frames, "region": hdrs.get("region", "ntsc"),
                "issues": hdrs.get("issues", ""), "pub": tinfo,
            })
            continue
        plan.append({
            "id": pid,
            "group": group,
            "pad_path": pad_path,
            "local_rom": local_rom,
            "builder_rom": "/games/nes-zips/" + zip_name,
            "mapper": mapper,
            "raw_frames": raw_frames,
            "frames": min(raw_frames, MAX_FRAMES),
            "truncated": raw_frames > MAX_FRAMES,
            "region": hdrs.get("region", "ntsc"),
            "issues": hdrs.get("issues", ""),
            "pub": tinfo,
        })
    return plan


def run_ratnes_chunk(chunk: List[dict], out_traces_dir: str, ratnes_bin: str = "/work/build/ratnes-fast", builder_timeout: int = 580) -> Dict[str, str]:
    """Run a chunk of jobs in ratnes on the builder (2 concurrent processes, <10 min)."""
    errors: Dict[str, str] = {}
    if not chunk:
        return errors
    scratch = os.path.join(REPO_ROOT, ".compare_batch_tmp")
    if os.path.exists(scratch):
        shutil.rmtree(scratch)
    os.makedirs(scratch, exist_ok=True)
    try:
        worker_jobs = []
        for job in chunk:
            rel_pad = f"pad_{job['id']}.pad"
            _write_trimmed_pad(job["pad_path"], os.path.join(scratch, rel_pad), job["frames"])
            worker_jobs.append({
                "id": job["id"],
                "builder_rom": job["builder_rom"],
                "pad": rel_pad,
                "frames": job["frames"],
                "ratnes_offset": 0,
                "ram": "fill:00",
                "job_timeout": 420,
            })
        with open(os.path.join(scratch, "jobs.json"), "w", encoding="utf-8") as f:
            json.dump(worker_jobs, f, indent=2)

        env = os.environ.copy()
        env["RATNES_TIMEOUT"] = str(builder_timeout)
        with tempfile.NamedTemporaryFile(prefix="ratnes_sw_", suffix=".tar", delete=False) as tf:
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
            print(f"[builder] chunk of {len(chunk)} finished rc={proc.returncode} in {dt}s", file=sys.stderr, flush=True)
            if proc.returncode != 0:
                raise RuntimeError(f"builder.sh exited {proc.returncode}")
            with tarfile.open(tar_path, "r:") as tar:
                for member in tar.getmembers():
                    name = os.path.basename(member.name)
                    ef = tar.extractfile(member)
                    if ef is None:
                        continue
                    data = ef.read()
                    if name == "errors.json":
                        errors.update(json.loads(data.decode("utf-8")))
                    else:
                        with open(os.path.join(out_traces_dir, name), "wb") as f:
                            f.write(data)
        finally:
            if os.path.exists(tar_path):
                os.remove(tar_path)
    finally:
        if os.path.exists(scratch):
            shutil.rmtree(scratch)
    return errors


def process_group(
    group: str,
    out_dir: str,
    corpus_dir: str,
    zips_dir: str,
    mesen_bin: str,
    max_chunk_frames: int = 160000,
    only_ids: Optional[List[str]] = None,
    max_runs: Optional[int] = None,
    run_ratnes: bool = True,
) -> List[dict]:
    gdir = os.path.join(out_dir, group)
    os.makedirs(gdir, exist_ok=True)
    plan = build_group_plan(group, corpus_dir, zips_dir)
    if only_ids:
        want = set(only_ids)
        plan = [j for j in plan if j["id"] in want]

    todo: List[dict] = []
    for job in plan:
        res_path = os.path.join(gdir, f"{job['id']}.json")
        if os.path.exists(res_path):
            continue
        if "skip_reason" in job:
            with open(res_path, "w", encoding="utf-8") as f:
                json.dump(job, f, indent=2)
                f.write("\n")
            continue
        todo.append(job)

    if max_runs is not None:
        todo = todo[:max_runs]

    # Partition todo into chunks that stay well under 10 minutes on the builder (~340 fps w/ 2 workers).
    chunks: List[List[dict]] = []
    cur: List[dict] = []
    cur_f = 0
    for job in todo:
        if cur and (cur_f + job["frames"] > max_chunk_frames):
            chunks.append(cur)
            cur = []
            cur_f = 0
        cur.append(job)
        cur_f += job["frames"]
    if cur:
        chunks.append(cur)

    print(f"[{group}] {len(todo)} runnable jobs in {len(chunks)} chunk(s)", file=sys.stderr, flush=True)

    for cidx, chunk in enumerate(chunks, 1):
        print(f"[{group}] === Chunk {cidx}/{len(chunks)} ({len(chunk)} runs, {sum(j['frames'] for j in chunk)} frames) ===", file=sys.stderr, flush=True)
        with tempfile.TemporaryDirectory(prefix=f"sw_{group}_") as tmp_dir:
            ratnes_errors: Dict[str, str] = {}
            if run_ratnes:
                ratnes_errors = run_ratnes_chunk(chunk, tmp_dir)

            for job in chunk:
                pid = job["id"]
                res_path = os.path.join(gdir, f"{pid}.json")
                entry = {
                    "id": pid,
                    "group": group,
                    "mapper": job["mapper"],
                    "raw_frames": job["raw_frames"],
                    "frames_run": job["frames"],
                    "truncated": job["truncated"],
                    "region": job["region"],
                    "issues": job["issues"],
                    "pub": job["pub"],
                }
                try:
                    t0 = time.monotonic()
                    offsets, cal_info = calibrate_offsets(
                        mesen_bin, job["local_rom"], job["pad_path"], job["frames"], job["region"], tmp_dir
                    )
                    entry["offsets"] = offsets
                    entry["offsets"]["ratnes"] = 0
                    entry["calibration"] = cal_info

                    traces: Dict[str, bytes] = {}
                    traces["mesen"] = _run_mesen(mesen_bin, job["local_rom"], job["pad_path"], os.path.join(tmp_dir, f"f_mes_{pid}"), job["frames"], offsets["mesen"], region=job["region"])
                    traces["nestopia"] = _run_libretro("nestopia", job["local_rom"], job["pad_path"], os.path.join(tmp_dir, f"f_nes_{pid}"), job["frames"], offsets["nestopia"])
                    traces["fceumm"] = _run_libretro("fceumm", job["local_rom"], job["pad_path"], os.path.join(tmp_dir, f"f_fce_{pid}"), job["frames"], offsets["fceumm"])

                    rat_gz = os.path.join(tmp_dir, f"{pid}.ratnes.ramtrace.gz")
                    if pid in ratnes_errors:
                        entry["ratnes_error"] = ratnes_errors[pid].splitlines()[0]
                    elif os.path.exists(rat_gz):
                        raw_rat, meta_rat = common.read_ramtrace(os.path.join(tmp_dir, f"{pid}.ratnes"))
                        traces["ratnes"] = raw_rat
                        entry["ratnes_elapsed_s"] = meta_rat.get("elapsed_seconds")
                        os.remove(rat_gz)
                        jpath = os.path.join(tmp_dir, f"{pid}.ratnes.ramtrace.json")
                        if os.path.exists(jpath):
                            os.remove(jpath)

                    entry["comparison"] = compare_multi.compare_majority_lead(
                        traces, primary="ratnes", refs=("mesen", "fceumm", "nestopia")
                    )
                    if group == "smb":
                        # Verdict: the strict end condition. The old
                        # mode-and-world test stays as its own field.
                        ends = {
                            emu: compare_multi.check_smb_ending(raw)
                            for emu, raw in traces.items()
                        }
                        entry["smb_end"] = ends
                        entry["smb_end_pair"] = {
                            emu: end["legacy_pair"] for emu, end in ends.items()
                        }
                    entry["local_elapsed_s"] = round(time.monotonic() - t0, 2)
                    lead = entry["comparison"].get("primary_lead")
                    lead_s = f"LEAD@f={lead['frame']}({lead['byte_count']}b)" if lead else "no_lead"
                    print(
                        f"  #{pid} ({job['frames']}f) off={offsets} refs_agree={entry['comparison']['refs_all_agree_nonstack_frames']}/{entry['comparison']['frames_compared']} {lead_s} [{entry['local_elapsed_s']}s]",
                        file=sys.stderr, flush=True,
                    )
                except Exception as exc:
                    entry["error"] = str(exc)
                    print(f"  #{pid} ERROR: {exc}", file=sys.stderr, flush=True)

                with open(res_path, "w", encoding="utf-8") as f:
                    json.dump(entry, f, indent=2)
                    f.write("\n")

    results = []
    for fn in sorted(os.listdir(gdir)):
        if fn.endswith(".json"):
            results.append(json.load(open(os.path.join(gdir, fn), "r", encoding="utf-8")))
    return results


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Run published TASVideos sweep across ratnes, Mesen, FCEUmm, Nestopia.")
    p.add_argument("group", choices=("smb", "extreme", "hard_cases"))
    p.add_argument("--out", default=os.path.expanduser("~/.cache/ratnes/work/harness/sweep/published"))
    p.add_argument("--corpus", default=common.env_path("RATNES_CORPUS", "~/.cache/ratnes/work/corpus"))
    p.add_argument("--zips", default=common.env_path("RATNES_GAMES_ZIPS", common.DEFAULT_GAMES_ZIPS))
    p.add_argument("--mesen", default=common.env_path("RATNES_REF_MESEN", common.DEFAULT_REF_MESEN))
    p.add_argument("--max-chunk-frames", type=int, default=160000)
    p.add_argument("--ids", default=None, help="Comma-separated publication IDs to run")
    p.add_argument("--max-runs", type=int, default=None, help="Max runnable jobs in this invocation")
    p.add_argument("--refs-only", action="store_true", help="Skip builder call (references only)")
    return p.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    only_ids = [x.strip() for x in args.ids.split(",") if x.strip()] if args.ids else None
    process_group(
        group=args.group,
        out_dir=args.out,
        corpus_dir=args.corpus,
        zips_dir=args.zips,
        mesen_bin=args.mesen,
        max_chunk_frames=args.max_chunk_frames,
        only_ids=only_ids,
        max_runs=args.max_runs,
        run_ratnes=not args.refs_only,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
