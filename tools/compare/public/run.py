#!/usr/bin/env python3
"""Compare ratnes against pinned libretro NES cores across every public ROM.

Covers:
  - every .nes under $RATNES_ROMS/nes-test-roms/ (fetched by tools/fetch-test-roms.sh)
  - AccuracyCoin.nes (with the Start press movie from tests/accuracycoin_matrix.py)
  - every probe ROM in tools/compare/probes
  - the synthetic ROMs built with tests/harness.py

Measures both the whole run (tools/compare/diff.py: identical / blips / differs)
and the final state (whether the last 30 aligned frames are identical, and if
not how many bytes differ in the final frame). Also computes the 5x5 pairwise
agreement matrix across ratnes, nestopia, fceumm, quicknes, and mesen.

Writes or checks tests/expected/compare-public.txt.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import difflib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[3]
EXPECTED_DIR = ROOT / "tests" / "expected"
DEFAULT_EXPECTED = EXPECTED_DIR / "compare-public.txt"
PINS_PATH = ROOT / "tools" / "compare" / "libretro" / "pins.json"
LIBRETRO_TRACE = ROOT / "tools" / "compare" / "libretro" / "trace.py"

for p in (str(ROOT), str(ROOT / "tools" / "compare"), str(ROOT / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

import common  # noqa: E402
import diff as trace_diff  # noqa: E402
import host_screen  # noqa: E402
import ratnes_trace  # noqa: E402
from tools.compare import probes as probe_reg  # noqa: E402

CORES = ("nestopia", "fceumm", "quicknes", "mesen")
ALL_EMUS = ("ratnes",) + CORES
# Cores that share ratnes's 0x00 power-on RAM fill (QuickNES hardcodes dirty 0xFF).
ZERO_RAM_CORES = ("nestopia", "fceumm", "mesen")

MIN_FRAMES = 600
FINAL_WINDOW = 30
ACCURACYCOIN_BOOT_FRAMES = 30
ACCURACYCOIN_FRAMES = 4500
MAX_SAMPLE_ADDRS = 16

# Measured settle frames (+margin) for the 14 blargg.txt ROMs still active
# past frame 550 in Nestopia (all <= blargg_matrix.py's 80M-cycle ~2686f limit).
BLARGG_ROM_FRAMES: Dict[str, int] = {
    "apu_mixer/triangle.nes": 900,
    "cpu_interrupts_v2/cpu_interrupts.nes": 900,
    "apu_mixer/dmc.nes": 900,
    "apu_mixer/square.nes": 1200,
    "instr_timing/rom_singles/1-instr_timing.nes": 1200,
    "apu_mixer/noise.nes": 1400,
    "ppu_read_buffer/test_ppu_read_buffer.nes": 1500,
    "instr_timing/instr_timing.nes": 1500,
    "ppu_vbl_nmi/ppu_vbl_nmi.nes": 1800,
    "oam_stress/oam_stress.nes": 1900,
    "instr_test-v3/official_only.nes": 2100,
    "instr_test-v5/official_only.nes": 2100,
    "instr_test-v3/all_instrs.nes": 2600,
    "instr_test-v5/all_instrs.nes": 2600,
}


def _map_verdict(raw_verdict: str) -> str:
    if raw_verdict == "identical":
        return "identical"
    if raw_verdict == "blip_only":
        return "blips"
    if raw_verdict in ("differs_from_frame_0", "diverges"):
        return "differs"
    return raw_verdict


def _frames_for_nes_test_rom(rel_under_ntr: str, min_frames: int) -> int:
    frames = min_frames
    if rel_under_ntr in BLARGG_ROM_FRAMES:
        frames = max(frames, BLARGG_ROM_FRAMES[rel_under_ntr])
    suite = host_screen.suite_of(rel_under_ntr)
    if (
        rel_under_ntr in host_screen.ROM_FRAMES
        or suite in host_screen.SUITE_FRAMES
        or rel_under_ntr in host_screen.EXTRA_ROMS
    ):
        frames = max(frames, host_screen.frames_for(rel_under_ntr))
    return frames


def _final_state_check(
    raw_a: bytes,
    raw_b: bytes,
    shift: int,
    window: int = FINAL_WINDOW,
) -> Tuple[bool, int, List[dict]]:
    """Check whether the last `window` aligned frames match identically.

    Returns (final_ok, last_frame_diff_bytes, sample_last_frame_addrs).
    """
    na = len(raw_a) // common.RAM_SIZE
    nb = len(raw_b) // common.RAM_SIZE
    if shift >= 0:
        sa, sb = 0, shift
    else:
        sa, sb = -shift, 0
    count = max(0, min(na - sa, nb - sb))
    if count == 0:
        return False, common.RAM_SIZE, []
    sz = common.RAM_SIZE
    mva = memoryview(raw_a)
    mvb = memoryview(raw_b)
    start_i = max(0, count - window)
    ok = True
    for i in range(start_i, count):
        oa = (sa + i) * sz
        ob = (sb + i) * sz
        if mva[oa : oa + sz] != mvb[ob : ob + sz]:
            ok = False
            break
    last_a = mva[(sa + count - 1) * sz : (sa + count) * sz]
    last_b = mvb[(sb + count - 1) * sz : (sb + count) * sz]
    if last_a == last_b:
        return ok, 0, []
    diff_bytes = 0
    sample: List[dict] = []
    for addr in range(sz):
        va = last_a[addr]
        vb = last_b[addr]
        if va != vb:
            diff_bytes += 1
            if len(sample) < MAX_SAMPLE_ADDRS:
                sample.append({"addr": f"0x{addr:04X}", "a": f"0x{va:02X}", "b": f"0x{vb:02X}"})
    return False, diff_bytes, sample


def _final_token(final_ok: bool, last_bytes: int) -> str:
    return "ok" if final_ok else f"diff:{last_bytes}"


def _load_expected_verdicts() -> Dict[str, str]:
    """Load each ROM's own verdict from tests/expected/*.txt."""
    verdicts: Dict[str, str] = {}

    for fname, prefix in (
        ("blargg.txt", "nes-test-roms/"),
        ("onscreen.txt", "nes-test-roms/"),
        ("pictures.txt", "nes-test-roms/"),
    ):
        path = EXPECTED_DIR / fname
        if not path.is_file():
            continue
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            rel = parts[0]
            status = parts[1] if len(parts) > 1 else "unjudged"
            if status.startswith("pass"):
                short = "pass"
            elif status.startswith("fail"):
                short = "fail"
            elif status.startswith("unsupported"):
                short = "unsupported"
            else:
                short = status
            verdicts[prefix + rel] = short

    screen_path = EXPECTED_DIR / "screen.txt"
    if screen_path.is_file():
        for raw in screen_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            rel = line.split("\t", 1)[0]
            verdicts.setdefault("nes-test-roms/" + rel, "unjudged")

    ac_path = EXPECTED_DIR / "accuracycoin.txt"
    if ac_path.is_file():
        total = 0
        passed = 0
        for raw in ac_path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) >= 2:
                total += 1
                if parts[1] == "pass":
                    passed += 1
        if total:
            verdicts["AccuracyCoin/AccuracyCoin.nes"] = f"{passed}/{total} pass"

    return verdicts


def _make_zero_pad(n_frames: int) -> common.PadFile:
    return common.PadFile(
        headers={"source": "zero", "frames": str(n_frames)},
        frames=[common.PadFrame(0, 0, False) for _ in range(n_frames)],
    )


def _make_accuracycoin_pad(boot_frames: int, total_frames: int) -> common.PadFile:
    frames = [common.PadFrame(0, 0, False) for _ in range(boot_frames)]
    frames.append(common.PadFrame(0x08, 0, False))
    frames.append(common.PadFrame(0x08, 0, False))
    while len(frames) < total_frames:
        frames.append(common.PadFrame(0, 0, False))
    return common.PadFile(
        headers={"source": "accuracycoin-start", "frames": str(len(frames))},
        frames=frames,
    )


def _make_button_sweep_pad(n_frames: int) -> common.PadFile:
    bits = (0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01)
    frames = []
    for i in range(n_frames):
        if 4 <= i < 4 + len(bits) * 2 and (i % 2 == 0):
            b = bits[(i - 4) // 2]
        elif i == 25:
            b = 0x81  # R+A
        else:
            b = 0
        frames.append(common.PadFrame(b, 0, False))
    return common.PadFile(
        headers={"source": "button-sweep", "frames": str(n_frames)},
        frames=frames,
    )


def _make_hold_pad(n_frames: int, pad0: int) -> common.PadFile:
    return common.PadFile(
        headers={"source": f"hold-{pad0:02x}", "frames": str(n_frames)},
        frames=[common.PadFrame(pad0, 0, False) for _ in range(n_frames)],
    )


def _build_synthetic_jobs(work_dir: Path, min_frames: int, verdicts: Dict[str, str]) -> List[dict]:
    import test_compare  # noqa: E402
    import test_host  # noqa: E402
    import test_state  # noqa: E402
    import test_timing  # noqa: E402

    synth_dir = work_dir / "synthetic"
    synth_dir.mkdir(parents=True, exist_ok=True)
    specs = [
        ("synthetic/solid_color.nes", test_host.solid_color_rom(0x01), "zero", min_frames),
        ("synthetic/screen_text.nes", test_host.screen_text_rom(b"OK"), "zero", min_frames),
        ("synthetic/controller_log.nes", test_host.controller_log_rom(), "sweep", min_frames),
        ("synthetic/always_poll.nes", test_host.always_poll_rom(), "sweep", min_frames),
        ("synthetic/pulse_tone.nes", test_host.pulse_tone_rom(), "zero", min_frames),
        ("synthetic/frame_counter_ntsc.nes", test_timing.build_counter_rom(pal=False), "zero", min_frames),
        ("synthetic/frame_counter_pal.nes", test_timing.build_counter_rom(pal=True), "zero", min_frames),
        ("synthetic/counter_and_pad.nes", test_compare._make_counter_and_pad_rom(), "sweep", min_frames),
        ("synthetic/active_nrom.nes", test_state.build_active_nrom(), "zero", min_frames),
    ]
    jobs = []
    for job_id, data, pad_kind, frames in specs:
        rom_path = synth_dir / Path(job_id).name
        rom_path.write_bytes(data)
        verdicts.setdefault(job_id, "synthetic")
        jobs.append({
            "id": job_id,
            "rom": str(rom_path),
            "frames": frames,
            "pad_kind": pad_kind,
            "verdict": verdicts[job_id],
        })
    return jobs


def _build_probe_jobs(work_dir: Path, min_frames: int, verdicts: Dict[str, str]) -> List[dict]:
    probe_dir = work_dir / "probes"
    probe_dir.mkdir(parents=True, exist_ok=True)
    jobs = []
    for probe in probe_reg.PROBES:
        name = probe["name"]
        rom_path = probe_dir / f"{name}.nes"
        rom_path.write_bytes(probe["builder"]())
        job_id = f"probes/{name}.nes"
        verdicts.setdefault(job_id, "probe")
        jobs.append({
            "id": job_id,
            "rom": str(rom_path),
            "frames": max(min_frames, int(probe["frames"])),
            "pad_kind": "zero",
            "verdict": verdicts[job_id],
        })
    return jobs


def _build_fetched_jobs(roms_root: Path, min_frames: int, verdicts: Dict[str, str]) -> List[dict]:
    jobs = []
    ntr = roms_root / "nes-test-roms"
    if ntr.is_dir():
        for rom_path in sorted(ntr.rglob("*.nes")):
            rel_ntr = rom_path.relative_to(ntr).as_posix()
            rel = "nes-test-roms/" + rel_ntr
            pad_kind = "hold_b" if rel_ntr == "cpu_timing_test6/cpu_timing_test.nes" else "zero"
            jobs.append({
                "id": rel,
                "rom": str(rom_path),
                "frames": _frames_for_nes_test_rom(rel_ntr, min_frames),
                "pad_kind": pad_kind,
                "verdict": verdicts.get(rel, "unjudged"),
            })
    ac = roms_root / "AccuracyCoin" / "AccuracyCoin.nes"
    if ac.is_file():
        rel = "AccuracyCoin/AccuracyCoin.nes"
        jobs.append({
            "id": rel,
            "rom": str(ac),
            "frames": ACCURACYCOIN_FRAMES,
            "pad_kind": "accuracycoin",
            "verdict": verdicts.get(rel, "unjudged"),
        })
    return jobs


def _ensure_pad(pad_dir: Path, pad_kind: str, frames: int) -> str:
    pad_path = pad_dir / f"{pad_kind}_{frames}.pad"
    if not pad_path.is_file():
        if pad_kind == "zero":
            pf = _make_zero_pad(frames)
        elif pad_kind == "hold_b":
            pf = _make_hold_pad(frames, 0x02)
        elif pad_kind == "sweep":
            pf = _make_button_sweep_pad(frames)
        elif pad_kind == "accuracycoin":
            pf = _make_accuracycoin_pad(ACCURACYCOIN_BOOT_FRAMES, frames)
        else:
            raise ValueError(f"unknown pad_kind: {pad_kind}")
        common.write_pad_file(str(pad_path), pf, include_pad1=True)
    return str(pad_path)


def _is_unsupported_error(msg: str) -> bool:
    low = msg.lower()
    return any(
        tok in low
        for tok in (
            "unsupported",
            "not supported",
            "mapper",
            "failed to load",
            "retro_load_game failed",
            "unknown format",
            "invalid header",
            "bad header",
        )
    )


def _run_job(
    job: dict,
    ratnes_bin: str,
    libretro_dir: str,
    pins: dict,
    pad_dir: Path,
    traces_dir: Path,
    wall_timeout: float,
) -> dict:
    job_id = job["id"]
    rom_path = job["rom"]
    frames = job["frames"]
    pad_path = _ensure_pad(pad_dir, job["pad_kind"], frames)
    safe = job_id.replace("/", "__").removesuffix(".nes")
    jdir = traces_dir / safe
    jdir.mkdir(parents=True, exist_ok=True)

    # 1. Run ratnes first.
    ratnes_prefix = str(jdir / "ratnes")
    try:
        ratnes_trace.run_trace(
            ratnes_bin=ratnes_bin,
            rom_spec=rom_path,
            pad_path=pad_path,
            out_prefix=ratnes_prefix,
            frames_override=frames,
            input_offset=0,
            timeout=wall_timeout,
        )
        ratnes_raw, ratnes_meta = common.read_ramtrace(ratnes_prefix)
    except Exception as exc:
        msg = str(exc)
        status = "unsupported" if _is_unsupported_error(msg) else "error"
        return {
            "id": job_id,
            "verdict": job["verdict"],
            "frames": frames,
            "ratnes": status,
            "ratnes_error": msg[:200],
            "cores": {c: status for c in CORES},
            "finals": {c: "-" for c in CORES},
            "alone": "n/a",
            "alone_final": "n/a",
            "alone_all4": "n/a",
            "alone_all4_final": "n/a",
            "pairs": {},
            "details": {},
        }

    # 2. Run each libretro core.
    all_traces: Dict[str, Tuple[bytes, dict, str]] = {
        "ratnes": (ratnes_raw, ratnes_meta, ratnes_prefix)
    }
    core_verdicts: Dict[str, str] = {}
    core_finals: Dict[str, str] = {}
    core_details: Dict[str, dict] = {}
    for core in CORES:
        prefix = str(jdir / core)
        off = int(pins[core].get("default_input_offset", 0))
        cmd = [
            sys.executable,
            str(LIBRETRO_TRACE),
            "--core",
            core,
            rom_path,
            pad_path,
            "-o",
            prefix,
            "--frames",
            str(frames),
            "--input-offset",
            str(off),
            "--libretro-dir",
            libretro_dir,
        ]
        try:
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                timeout=wall_timeout,
            )
            if proc.returncode != 0:
                err = (proc.stderr or proc.stdout).strip()
                st = "unsupported" if _is_unsupported_error(err) else "error"
                core_verdicts[core] = st
                core_finals[core] = "-"
                core_details[core] = {"error": err[:200]}
                continue
            raw, meta = common.read_ramtrace(prefix)
            all_traces[core] = (raw, meta, prefix)
        except Exception as exc:
            core_verdicts[core] = "error"
            core_finals[core] = "-"
            core_details[core] = {"error": str(exc)[:200]}

    # 3. Full 5x5 pairwise comparisons among all emulators that ran.
    pairs: Dict[str, dict] = {}
    for i, a in enumerate(ALL_EMUS):
        if a not in all_traces:
            continue
        for b in ALL_EMUS[i + 1 :]:
            if b not in all_traces:
                continue
            res = trace_diff.compare_two(*all_traces[a], *all_traces[b])
            run_v = _map_verdict(res["verdict"])
            final_ok, last_bytes, last_addrs = _final_state_check(
                all_traces[a][0], all_traces[b][0], res["shift"]
            )
            pkey = f"{a}:{b}"
            pairs[pkey] = {
                "run": run_v,
                "final_ok": final_ok,
                "last_bytes": last_bytes,
                "shift": res["shift"],
                "equal": res["equal_frames"],
                "compared": res["frames_compared"],
                "first_diff": res["first_diff"],
                "first_lasting_diff": res["first_lasting_diff"],
            }
            if a == "ratnes":
                core_verdicts[b] = run_v
                core_finals[b] = _final_token(final_ok, last_bytes)
                detail = dict(pairs[pkey])
                if run_v != "identical":
                    detail["first_diff_addrs"] = res["first_diff_addrs"][:MAX_SAMPLE_ADDRS]
                    detail["lasting_diff_addrs"] = res["lasting_diff_addrs"][:MAX_SAMPLE_ADDRS]
                    detail["last_frame_addrs"] = last_addrs[:MAX_SAMPLE_ADDRS]
                core_details[b] = detail

    # 4. Stand-alone checks (both whole-run and final-state).
    def _pair_entry(a: str, b: str) -> dict:
        if f"{a}:{b}" in pairs:
            return pairs[f"{a}:{b}"]
        return pairs[f"{b}:{a}"]

    def _check_alone_run(group: Tuple[str, ...]) -> str:
        avail = [c for c in group if c in all_traces]
        if len(avail) < 2:
            return "n/a"
        if any(core_verdicts[c] != "differs" for c in avail):
            return "no"
        base = avail[0]
        for other in avail[1:]:
            if _pair_entry(base, other)["run"] == "differs":
                return "no"
        return "yes"

    def _check_alone_final(group: Tuple[str, ...]) -> str:
        avail = [c for c in group if c in all_traces]
        if len(avail) < 2:
            return "n/a"
        if any(_pair_entry("ratnes", c)["final_ok"] for c in avail):
            return "no"
        base = avail[0]
        for other in avail[1:]:
            if not _pair_entry(base, other)["final_ok"]:
                return "no"
        return "yes"

    alone_run = _check_alone_run(ZERO_RAM_CORES)
    alone_final = _check_alone_final(ZERO_RAM_CORES)
    alone_all4_run = _check_alone_run(CORES)
    alone_all4_final = _check_alone_final(CORES)

    for f in jdir.iterdir():
        try:
            f.unlink()
        except OSError:
            pass
    try:
        jdir.rmdir()
    except OSError:
        pass

    return {
        "id": job_id,
        "verdict": job["verdict"],
        "frames": frames,
        "ratnes": "ok",
        "cores": core_verdicts,
        "finals": core_finals,
        "alone": alone_run,
        "alone_final": alone_final,
        "alone_all4": alone_all4_run,
        "alone_all4_final": alone_all4_final,
        "pairs": pairs,
        "details": core_details,
    }


def _format_expected_line(row: dict) -> str:
    cols = [row["id"], row["verdict"], f"{row['frames']}f"]
    for core in CORES:
        cols.append(f"{core}={row['cores'][core]}/{row['finals'][core]}")
    cols.append(f"alone={row['alone']}/{row['alone_final']}")
    return "\t".join(cols)


def _compute_matrix(rows: List[dict]) -> Dict[str, dict]:
    matrix: Dict[str, dict] = {}
    for i, a in enumerate(ALL_EMUS):
        for b in ALL_EMUS[i + 1 :]:
            compared = 0
            final_agree = 0
            run_agree = 0
            run_identical = 0
            pkey = f"{a}:{b}"
            for r in rows:
                pe = r.get("pairs", {}).get(pkey)
                if pe is None:
                    continue
                compared += 1
                if pe["final_ok"]:
                    final_agree += 1
                if pe["run"] in ("identical", "blips"):
                    run_agree += 1
                if pe["run"] == "identical":
                    run_identical += 1
            matrix[pkey] = {
                "compared": compared,
                "final_agree": final_agree,
                "run_agree": run_agree,
                "run_identical": run_identical,
            }
    return matrix


def _render_matrix_md(matrix: Dict[str, dict], metric: str, title: str) -> List[str]:
    lines = [f"### {title}", ""]
    header = "| Emulator | " + " | ".join(f"`{e}`" for e in ALL_EMUS) + " |"
    sep = "| --- | " + " | ".join("---:" for _ in ALL_EMUS) + " |"
    lines.extend([header, sep])
    for i, a in enumerate(ALL_EMUS):
        cells = []
        for j, b in enumerate(ALL_EMUS):
            if i == j:
                cells.append("—")
                continue
            pkey = f"{a}:{b}" if i < j else f"{b}:{a}"
            m = matrix[pkey]
            if m["compared"] == 0:
                cells.append("0/0")
            else:
                cells.append(f"{m[metric]}/{m['compared']}")
        lines.append(f"| `{a}` | " + " | ".join(cells) + " |")
    lines.append("")
    return lines


def _format_summary_md(rows: List[dict], matrix: Dict[str, dict]) -> str:
    total = len(rows)
    agree_all_run = 0
    agree_zero_run = 0
    agree_zero_final = 0
    alone_run_rows: List[dict] = []
    alone_final_rows: List[dict] = []
    alone_all4_run = 0
    alone_all4_final = 0
    ratnes_unsupported = 0
    ratnes_errors = 0
    per_core: Dict[str, Dict[str, int]] = {
        c: {"identical": 0, "blips": 0, "differs": 0, "final_ok": 0, "unsupported": 0, "error": 0}
        for c in CORES
    }
    for r in rows:
        if r["ratnes"] == "unsupported":
            ratnes_unsupported += 1
        elif r["ratnes"] == "error":
            ratnes_errors += 1
        ok_cores = []
        ok_zero = []
        ok_zero_f = []
        for c in CORES:
            v = r["cores"][c]
            fv = r["finals"][c]
            per_core[c][v] = per_core[c].get(v, 0) + 1
            if fv == "ok":
                per_core[c]["final_ok"] += 1
            if v in ("identical", "blips", "differs"):
                ok_cores.append(v)
                if c in ZERO_RAM_CORES:
                    ok_zero.append(v)
                    ok_zero_f.append(fv == "ok")
        if r["ratnes"] == "ok" and ok_cores and all(v in ("identical", "blips") for v in ok_cores):
            agree_all_run += 1
        if r["ratnes"] == "ok" and ok_zero and all(v in ("identical", "blips") for v in ok_zero):
            agree_zero_run += 1
        if r["ratnes"] == "ok" and ok_zero_f and all(ok_zero_f):
            agree_zero_final += 1
        if r["alone"] == "yes":
            alone_run_rows.append(r)
        if r["alone_final"] == "yes":
            alone_final_rows.append(r)
        if r["alone_all4"] == "yes":
            alone_all4_run += 1
        if r["alone_all4_final"] == "yes":
            alone_all4_final += 1

    lines = [
        "## Public ROM comparison (ratnes vs libretro cores)",
        "",
        "> **Another emulator is not hardware.** Agreement pins nothing and removes no `UNPINNED` mark; \"ratnes stands alone\" is a lead, not a failure.",
        "",
        "| Metric | Count |",
        "| --- | ---: |",
        f"| Total ROMs | {total} |",
        f"| ratnes agrees (final 30 frames) with every supported `$00`-RAM core | {agree_zero_final} |",
        f"| ratnes agrees (whole run: `identical` or `blips`) with every supported core | {agree_all_run} |",
        f"| ratnes agrees (whole run) with every supported `$00`-RAM core (`nestopia`, `fceumm`, `mesen`) | {agree_zero_run} |",
        f"| ratnes stands alone (final 30 frames, `$00`-RAM cores agree with each other) | {len(alone_final_rows)} |",
        f"| ratnes stands alone (whole run, `$00`-RAM cores agree with each other) | {len(alone_run_rows)} |",
        f"| ratnes stands alone (all 4 cores incl. QuickNES: run / final) | {alone_all4_run} / {alone_all4_final} |",
        f"| ratnes unsupported | {ratnes_unsupported} |",
        f"| ratnes error | {ratnes_errors} |",
        "",
        "### Per-core breakdown (vs ratnes)",
        "",
        "| Core | identical | blips | differs | final 30f ok | unsupported | error |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for c in CORES:
        d = per_core[c]
        lines.append(
            f"| `{c}` | {d['identical']} | {d['blips']} | {d['differs']} | {d['final_ok']} | {d['unsupported']} | {d['error']} |"
        )
    lines.append("")
    lines.extend(_render_matrix_md(matrix, "final_agree", "5x5 matrix: final state agrees (last 30 frames identical)"))
    lines.extend(_render_matrix_md(matrix, "run_agree", "5x5 matrix: whole run agrees (`identical` or `blips`)"))

    lines.extend(["### ROMs where ratnes stands alone (final 30 frames, `$00`-RAM cores agree)", ""])
    if alone_final_rows:
        lines.append("| ROM | `tests/expected` | frames | `nestopia` | `fceumm` | `quicknes` | `mesen` |")
        lines.append("| --- | --- | ---: | --- | --- | --- | --- |")
        for r in alone_final_rows:
            cs = r["cores"]
            fs = r["finals"]
            lines.append(
                f"| `{r['id']}` | {r['verdict']} | {r['frames']} | "
                + " | ".join(f"{cs[c]}/{fs[c]}" for c in CORES)
                + " |"
            )
    else:
        lines.append("None.")
    lines.append("")

    lines.extend(["### ROMs where ratnes stands alone (whole run, `$00`-RAM cores agree)", ""])
    if alone_run_rows:
        lines.append("| ROM | `tests/expected` | frames | `nestopia` | `fceumm` | `quicknes` | `mesen` |")
        lines.append("| --- | --- | ---: | --- | --- | --- | --- |")
        for r in alone_run_rows:
            cs = r["cores"]
            fs = r["finals"]
            lines.append(
                f"| `{r['id']}` | {r['verdict']} | {r['frames']} | "
                + " | ".join(f"{cs[c]}/{fs[c]}" for c in CORES)
                + " |"
            )
    else:
        lines.append("None.")
    lines.append("")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Compare ratnes vs libretro cores on public ROMs.")
    parser.add_argument("--ratnes", default=os.environ.get("RATNES", str(ROOT / "bazel-bin" / "ratnes")))
    parser.add_argument("--roms", default=os.environ.get("RATNES_ROMS", str(ROOT / "roms")))
    parser.add_argument(
        "--libretro-dir",
        default=os.environ.get("RATNES_LIBRETRO_DIR", os.path.expanduser("~/.cache/ratnes/work/mame/libretro")),
    )
    parser.add_argument("--expected", default=str(DEFAULT_EXPECTED))
    parser.add_argument("--frames", type=int, default=MIN_FRAMES,
                        help="Minimum frame count for test ROMs (default: 600)")
    parser.add_argument("--jobs", type=int, default=max(1, os.cpu_count() or 2))
    parser.add_argument("--timeout", type=float, default=180.0, help="Per-emulator timeout in seconds")
    parser.add_argument("--filter", default=None, help="Run only ROM ids containing this substring")
    parser.add_argument("--limit", type=int, default=None, help="Run at most N ROMs")
    parser.add_argument("--write", action="store_true", help="Write results to --expected")
    parser.add_argument("--summary", default=None, help="Write Markdown summary to this path")
    parser.add_argument("--actual-out", default=None, help="Always write actual table text to this path")
    parser.add_argument("--json-out", default=None, help="Write detailed JSON report to this path")
    parser.add_argument("--work", default=None, help="Scratch directory (default: temp dir)")
    args = parser.parse_args(argv)

    pins = json.loads(PINS_PATH.read_text(encoding="utf-8"))
    verdicts = _load_expected_verdicts()

    temp_ctx = None
    if args.work:
        work_dir = Path(os.path.expanduser(args.work))
        work_dir.mkdir(parents=True, exist_ok=True)
    else:
        temp_ctx = tempfile.TemporaryDirectory(prefix="ratnes-cmp-pub-")
        work_dir = Path(temp_ctx.name)

    try:
        pad_dir = work_dir / "pads"
        traces_dir = work_dir / "traces"
        pad_dir.mkdir(parents=True, exist_ok=True)
        traces_dir.mkdir(parents=True, exist_ok=True)

        jobs = []
        jobs.extend(_build_fetched_jobs(Path(os.path.expanduser(args.roms)), args.frames, verdicts))
        jobs.extend(_build_probe_jobs(work_dir, args.frames, verdicts))
        jobs.extend(_build_synthetic_jobs(work_dir, args.frames, verdicts))
        # Schedule longest jobs first to avoid a slow tail in the worker pool.
        jobs.sort(key=lambda j: (-j["frames"], j["id"]))

        if args.filter:
            jobs = [j for j in jobs if args.filter in j["id"]]
        if args.limit is not None:
            jobs = jobs[: args.limit]

        total_frames = sum(j["frames"] for j in jobs)
        t0 = time.monotonic()
        print(f"compare-public: running {len(jobs)} ROMs ({total_frames} frames) with jobs={args.jobs}", flush=True)
        rows: List[dict] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futs = {
                pool.submit(
                    _run_job,
                    job,
                    os.path.expanduser(args.ratnes),
                    os.path.expanduser(args.libretro_dir),
                    pins,
                    pad_dir,
                    traces_dir,
                    args.timeout,
                ): job["id"]
                for job in jobs
            }
            done = 0
            for fut in concurrent.futures.as_completed(futs):
                row = fut.result()
                rows.append(row)
                done += 1
                if done % 25 == 0 or done == len(jobs):
                    print(f"compare-public: {done}/{len(jobs)} done ({time.monotonic() - t0:.1f}s)", flush=True)

        rows.sort(key=lambda r: r["id"])
        matrix = _compute_matrix(rows)
        output_text = "\n".join(_format_expected_line(r) for r in rows) + "\n"
        summary_md = _format_summary_md(rows, matrix)

        if args.actual_out:
            Path(os.path.expanduser(args.actual_out)).write_text(output_text, encoding="utf-8")
        if args.summary:
            Path(os.path.expanduser(args.summary)).write_text(summary_md, encoding="utf-8")
        if args.json_out:
            Path(os.path.expanduser(args.json_out)).write_text(
                json.dumps(
                    {
                        "rows": rows,
                        "matrix": matrix,
                        "total_frames": total_frames,
                        "elapsed_seconds": round(time.monotonic() - t0, 2),
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

        expected_path = Path(os.path.expanduser(args.expected))
        if args.write:
            expected_path.parent.mkdir(parents=True, exist_ok=True)
            expected_path.write_text(output_text, encoding="utf-8")
            print(f"compare-public: wrote {len(rows)} rows to {expected_path}")
            print(summary_md)
            return 0

        if not expected_path.is_file():
            print(f"error: expected file not found: {expected_path}", file=sys.stderr)
            print(summary_md)
            return 1

        old_text = expected_path.read_text(encoding="utf-8")
        if old_text != output_text:
            diff_lines = list(
                difflib.unified_diff(
                    old_text.splitlines(keepends=True),
                    output_text.splitlines(keepends=True),
                    fromfile=str(expected_path),
                    tofile="actual",
                )
            )
            sys.stdout.writelines(diff_lines)
            print(summary_md)
            return 1

        print(f"compare-public: OK ({len(rows)} ROMs match {expected_path})")
        print(summary_md)
        return 0
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
