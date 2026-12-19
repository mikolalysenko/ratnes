#!/usr/bin/env python3
"""Compare ratnes against pinned libretro NES cores across every public ROM.

Covers:
  - every .nes under $RATNES_ROMS/nes-test-roms/ (fetched by tools/fetch-test-roms.sh)
  - AccuracyCoin.nes (with the Start press movie from tests/accuracycoin_matrix.py)
  - every probe ROM in tools/compare/probes
  - the synthetic ROMs built with tests/harness.py

Reuses tools/compare/ratnes_trace.py, tools/compare/libretro/trace.py, and
tools/compare/diff.py. Writes or checks tests/expected/compare-public.txt.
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
import ratnes_trace  # noqa: E402
from tools.compare import probes as probe_reg  # noqa: E402

CORES = ("nestopia", "fceumm", "quicknes", "mesen")
# Cores that share ratnes's 0x00 power-on RAM fill (QuickNES hardcodes dirty 0xFF).
ZERO_RAM_CORES = ("nestopia", "fceumm", "mesen")

DEFAULT_TEST_FRAMES = 120
DEFAULT_SYNTH_FRAMES = 60
ACCURACYCOIN_BOOT_FRAMES = 30
ACCURACYCOIN_FRAMES = 4500


def _map_verdict(raw_verdict: str) -> str:
    if raw_verdict == "identical":
        return "identical"
    if raw_verdict == "blip_only":
        return "blips"
    if raw_verdict in ("differs_from_frame_0", "diverges"):
        return "differs"
    return raw_verdict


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
            # Collapse verbose picture failure reasons to concise pass/fail/unsupported.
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
    # Start held for 2 frames at menu top (AutomaticallyRunEveryTestInROM).
    frames.append(common.PadFrame(0x08, 0, False))
    frames.append(common.PadFrame(0x08, 0, False))
    while len(frames) < total_frames:
        frames.append(common.PadFrame(0, 0, False))
    return common.PadFile(
        headers={"source": "accuracycoin-start", "frames": str(len(frames))},
        frames=frames,
    )


def _make_button_sweep_pad(n_frames: int) -> common.PadFile:
    # Deterministic button sweep covering every bit of RLDUTSBA.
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


def _build_synthetic_jobs(work_dir: Path, verdicts: Dict[str, str]) -> List[dict]:
    import test_compare  # noqa: E402
    import test_host  # noqa: E402
    import test_state  # noqa: E402
    import test_timing  # noqa: E402

    synth_dir = work_dir / "synthetic"
    synth_dir.mkdir(parents=True, exist_ok=True)
    specs = [
        ("synthetic/solid_color.nes", test_host.solid_color_rom(0x01), "zero", DEFAULT_SYNTH_FRAMES),
        ("synthetic/screen_text.nes", test_host.screen_text_rom(b"OK"), "zero", DEFAULT_SYNTH_FRAMES),
        ("synthetic/controller_log.nes", test_host.controller_log_rom(), "sweep", DEFAULT_SYNTH_FRAMES),
        ("synthetic/always_poll.nes", test_host.always_poll_rom(), "sweep", DEFAULT_SYNTH_FRAMES),
        ("synthetic/pulse_tone.nes", test_host.pulse_tone_rom(), "zero", DEFAULT_SYNTH_FRAMES),
        ("synthetic/frame_counter_ntsc.nes", test_timing.build_counter_rom(pal=False), "zero", DEFAULT_SYNTH_FRAMES),
        ("synthetic/frame_counter_pal.nes", test_timing.build_counter_rom(pal=True), "zero", DEFAULT_SYNTH_FRAMES),
        ("synthetic/counter_and_pad.nes", test_compare._make_counter_and_pad_rom(), "sweep", DEFAULT_SYNTH_FRAMES),
        ("synthetic/active_nrom.nes", test_state.build_active_nrom(), "zero", DEFAULT_SYNTH_FRAMES),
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


def _build_probe_jobs(work_dir: Path, verdicts: Dict[str, str]) -> List[dict]:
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
            "frames": int(probe["frames"]),
            "pad_kind": "zero",
            "verdict": verdicts[job_id],
        })
    return jobs


def _build_fetched_jobs(roms_root: Path, test_frames: int, verdicts: Dict[str, str]) -> List[dict]:
    jobs = []
    ntr = roms_root / "nes-test-roms"
    if ntr.is_dir():
        for rom_path in sorted(ntr.rglob("*.nes")):
            rel = rom_path.relative_to(roms_root).as_posix()
            # Match tests/expected/onscreen.txt convention for cpu_timing_test6 (holds B).
            pad_kind = "hold_b" if rel.endswith("cpu_timing_test6/cpu_timing_test.nes") else "zero"
            jobs.append({
                "id": rel,
                "rom": str(rom_path),
                "frames": test_frames,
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
            "alone": "n/a",
            "alone_all4": "n/a",
        }

    # 2. Run each libretro core.
    core_traces: Dict[str, Tuple[bytes, dict, str]] = {}
    core_verdicts: Dict[str, str] = {}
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
                core_verdicts[core] = "unsupported" if _is_unsupported_error(err) else "error"
                core_details[core] = {"error": err[:200]}
                continue
            raw, meta = common.read_ramtrace(prefix)
            core_traces[core] = (raw, meta, prefix)
            res = trace_diff.compare_two(ratnes_raw, ratnes_meta, ratnes_prefix, raw, meta, prefix)
            core_verdicts[core] = _map_verdict(res["verdict"])
            core_details[core] = {
                "shift": res["shift"],
                "equal": res["equal_frames"],
                "compared": res["frames_compared"],
                "first_diff": res["first_diff"],
                "first_lasting_diff": res["first_lasting_diff"],
            }
        except Exception as exc:
            core_verdicts[core] = "error"
            core_details[core] = {"error": str(exc)[:200]}

    # 3. Check whether ratnes stands alone: all available cores agree with each other
    #    (identical or blips) while disagreeing with ratnes (differs).
    def _check_alone(group: Tuple[str, ...]) -> str:
        avail = [c for c in group if c in core_traces]
        if len(avail) < 2:
            return "n/a"
        if any(core_verdicts[c] != "differs" for c in avail):
            return "no"
        base_c = avail[0]
        base_tr = core_traces[base_c]
        for other_c in avail[1:]:
            pr = trace_diff.compare_two(*base_tr, *core_traces[other_c])
            if _map_verdict(pr["verdict"]) == "differs":
                return "no"
        return "yes"

    alone_zero = _check_alone(ZERO_RAM_CORES)
    alone_all4 = _check_alone(CORES)

    # Remove per-job raw trace files promptly to keep runner disk usage small.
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
        "details": core_details,
        "alone": alone_zero,
        "alone_all4": alone_all4,
    }


def _format_expected_line(row: dict) -> str:
    cols = [row["id"], row["verdict"]]
    for core in CORES:
        cols.append(f"{core}={row['cores'][core]}")
    cols.append(f"alone={row['alone']}")
    return "\t".join(cols)


def _format_summary_md(rows: List[dict]) -> str:
    total = len(rows)
    agree_all_ok = 0
    agree_zero_ok = 0
    alone_rows: List[dict] = []
    alone_all4_rows: List[dict] = []
    ratnes_unsupported = 0
    ratnes_errors = 0
    per_core: Dict[str, Dict[str, int]] = {
        c: {"identical": 0, "blips": 0, "differs": 0, "unsupported": 0, "error": 0}
        for c in CORES
    }
    for r in rows:
        if r["ratnes"] == "unsupported":
            ratnes_unsupported += 1
        elif r["ratnes"] == "error":
            ratnes_errors += 1
        ok_cores = []
        ok_zero = []
        for c in CORES:
            v = r["cores"][c]
            per_core[c][v] = per_core[c].get(v, 0) + 1
            if v in ("identical", "blips", "differs"):
                ok_cores.append(v)
                if c in ZERO_RAM_CORES:
                    ok_zero.append(v)
        if r["ratnes"] == "ok" and ok_cores and all(v in ("identical", "blips") for v in ok_cores):
            agree_all_ok += 1
        if r["ratnes"] == "ok" and ok_zero and all(v in ("identical", "blips") for v in ok_zero):
            agree_zero_ok += 1
        if r["alone"] == "yes":
            alone_rows.append(r)
        if r["alone_all4"] == "yes":
            alone_all4_rows.append(r)

    lines = [
        "## Public ROM comparison (ratnes vs libretro cores)",
        "",
        "> **Another emulator is not hardware.** Agreement pins nothing and removes no `UNPINNED` mark; \"ratnes stands alone\" is a lead, not a failure.",
        "",
        "| Metric | Count |",
        "| --- | ---: |",
        f"| Total ROMs | {total} |",
        f"| ratnes agrees (`identical` or `blips`) with every supported core | {agree_all_ok} |",
        f"| ratnes agrees with every supported `$00`-RAM core (`nestopia`, `fceumm`, `mesen`) | {agree_zero_ok} |",
        f"| ratnes stands alone (all `$00`-RAM cores agree with each other, differ from ratnes) | {len(alone_rows)} |",
        f"| ratnes stands alone (all 4 cores incl. QuickNES agree with each other, differ from ratnes) | {len(alone_all4_rows)} |",
        f"| ratnes unsupported | {ratnes_unsupported} |",
        f"| ratnes error | {ratnes_errors} |",
        "",
        "### Per-core breakdown",
        "",
        "| Core | identical | blips | differs | unsupported | error |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for c in CORES:
        d = per_core[c]
        lines.append(
            f"| `{c}` | {d['identical']} | {d['blips']} | {d['differs']} | {d['unsupported']} | {d['error']} |"
        )
    lines.extend(["", "### ROMs where ratnes stands alone (`nestopia`, `fceumm`, `mesen` agree)", ""])
    if alone_rows:
        lines.append("| ROM | `tests/expected` | `nestopia` | `fceumm` | `quicknes` | `mesen` |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for r in alone_rows:
            cs = r["cores"]
            lines.append(
                f"| `{r['id']}` | {r['verdict']} | {cs['nestopia']} | {cs['fceumm']} | {cs['quicknes']} | {cs['mesen']} |"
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
    parser.add_argument("--frames", type=int, default=DEFAULT_TEST_FRAMES,
                        help="Frame count for nes-test-roms/*.nes (default: 120)")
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
        jobs.extend(_build_probe_jobs(work_dir, verdicts))
        jobs.extend(_build_synthetic_jobs(work_dir, verdicts))
        jobs.sort(key=lambda j: j["id"])

        if args.filter:
            jobs = [j for j in jobs if args.filter in j["id"]]
        if args.limit is not None:
            jobs = jobs[: args.limit]

        t0 = time.monotonic()
        print(f"compare-public: running {len(jobs)} ROMs with jobs={args.jobs}", flush=True)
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
        output_text = "\n".join(_format_expected_line(r) for r in rows) + "\n"
        summary_md = _format_summary_md(rows)

        if args.actual_out:
            Path(os.path.expanduser(args.actual_out)).write_text(output_text, encoding="utf-8")
        if args.summary:
            Path(os.path.expanduser(args.summary)).write_text(summary_md, encoding="utf-8")
        if args.json_out:
            Path(os.path.expanduser(args.json_out)).write_text(
                json.dumps({"rows": rows, "elapsed_seconds": round(time.monotonic() - t0, 2)}, indent=2) + "\n",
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
