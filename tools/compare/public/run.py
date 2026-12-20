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

import accuracycoin_matrix  # noqa: E402
import blargg_matrix  # noqa: E402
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


def _ciram_to_screen_bytes(ciram: bytes) -> bytes:
    """Format the first 30x32 nametable identically to src/run.rt::print_screen."""
    lines: List[str] = []
    for row in range(30):
        base = row * 32
        lines.append(
            "".join(chr(c) if 0x20 <= c <= 0x7E else "." for c in ciram[base : base + 32])
        )
    return ("\n".join(lines) + "\n").encode("utf-8")


def _judge_blargg_wram(wram: bytes) -> Optional[Tuple[str, str]]:
    """Read blargg's $6000 protocol using blargg_matrix.parse_outcome."""
    if len(wram) < 4 or wram[1:4] != b"\xde\xb0\x61":
        return None
    status = wram[0]
    body = wram[4:].split(b"\x00", 1)[0].decode("utf-8", errors="replace")
    if status == 0x00:
        rc, stdout = 0, f"status: 00\n{body}\n"
    elif status < 0x80:
        rc, stdout = 1, f"status: {status:02X}\n{body}\n"
    else:
        rc, stdout = 2, f"status: timeout\n{body}\n"
    return blargg_matrix.parse_outcome(rc, stdout.encode("utf-8"))


def _judge_ciram_screen(ciram: bytes, rel_ntr: Optional[str]) -> Tuple[str, str]:
    """Read a nametable verdict using host_screen.classify_screen."""
    outcome = host_screen.classify_screen(0, _ciram_to_screen_bytes(ciram), rel=rel_ntr)
    if outcome.startswith("error "):
        return "unreadable", outcome
    return outcome, ""


def _short_verdict(outcome: str) -> str:
    if outcome == "-" or outcome == "":
        return "-"
    if outcome == "pass" or outcome.startswith("pass "):
        return "pass"
    if outcome.startswith("fail"):
        return "fail"
    for tok in ("timeout", "unsupported", "unreadable", "unfinished", "crash", "error"):
        if outcome == tok or outcome.startswith(tok + " "):
            return tok
    return outcome


def _rnm_lines_to_pad(lines: List[str]) -> common.PadFile:
    """Convert host_screen.movie_lines_for() entries ('f . RLDUTSBA -') into a PadFile."""
    frames: List[common.PadFrame] = []
    for raw in lines:
        parts = raw.split()
        pad0 = common.parse_pad_byte(parts[2])
        reset = len(parts) > 3 and parts[3] == "r"
        frames.append(common.PadFrame(pad0=pad0, pad1=0, reset=reset))
    return common.PadFile(
        headers={"source": "host_screen-movie", "frames": str(len(frames))},
        frames=frames,
    )


def _load_suite_judgments() -> Dict[str, Dict[str, str]]:
    """Load exact ratnes verdicts from blargg.txt, onscreen.txt, accuracycoin.txt."""
    blargg: Dict[str, str] = {}
    for rel, outcome in blargg_matrix.load_expected():
        if outcome == "pass" or outcome.startswith("fail ") or outcome in ("timeout", "crash"):
            blargg["nes-test-roms/" + rel] = outcome
    onscreen: Dict[str, str] = {}
    for rel, outcome in host_screen.load_expected():
        onscreen["nes-test-roms/" + rel] = outcome
    ac: Dict[str, str] = {}
    for key, outcome in accuracycoin_matrix.load_expected():
        ac[key] = outcome
    return {"blargg": blargg, "onscreen": onscreen, "accuracycoin": ac}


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
            pad_kind = "cpu_timing_test6" if rel_ntr == "cpu_timing_test6/cpu_timing_test.nes" else "zero"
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
        elif pad_kind == "cpu_timing_test6":
            seqs = host_screen.movie_lines_for("cpu_timing_test6/cpu_timing_test.nes")
            pf = _rnm_lines_to_pad(seqs[0])
            while len(pf.frames) < frames:
                pf.frames.append(common.PadFrame(0, 0, False))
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


def _judge_interactive_onscreen(
    core: str,
    rom_path: str,
    rel_ntr: str,
    libretro_dir: str,
    pins: dict,
    jdir: Path,
    wall_timeout: float,
) -> dict:
    """Run host_screen.movie_lines_for() sequences on a libretro core to judge onscreen ROMs."""
    seqs = host_screen.movie_lines_for(rel_ntr) or []
    off = int(pins[core].get("default_input_offset", 0))
    outcomes: List[str] = []
    reasons: List[str] = []
    source = "none"
    for idx, seq in enumerate(seqs):
        pf = _rnm_lines_to_pad(seq)
        pad_path = jdir / f"int_{core}_{idx}.pad"
        common.write_pad_file(str(pad_path), pf, include_pad1=True)
        prefix = str(jdir / f"int_{core}_{idx}")
        vram_path = jdir / f"int_{core}_{idx}.vram"
        if vram_path.exists():
            vram_path.unlink()
        cmd = [
            sys.executable,
            str(LIBRETRO_TRACE),
            "--core",
            core,
            rom_path,
            str(pad_path),
            "-o",
            prefix,
            "--frames",
            str(len(seq)),
            "--input-offset",
            str(off),
            "--libretro-dir",
            libretro_dir,
            "--vram-out",
            str(vram_path),
        ]
        try:
            proc = subprocess.run(
                cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=wall_timeout
            )
        except Exception as exc:
            return {"outcome": "error", "short": "error", "source": "none", "reason": str(exc)[:160]}
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout).strip()
            st = "unsupported" if _is_unsupported_error(err) else "error"
            return {"outcome": st, "short": st, "source": "none", "reason": err[:160]}
        _, meta = common.read_ramtrace(prefix)
        mem = meta.get("memory", {})
        if not vram_path.is_file():
            return {
                "outcome": "unreadable",
                "short": "unreadable",
                "source": "none",
                "reason": "no video_ram or nametable memory_map exposed",
            }
        source = f"vram:{mem.get('vram_source', 'unknown')}"
        o, r = _judge_ciram_screen(vram_path.read_bytes(), rel_ntr)
        outcomes.append(o)
        if r:
            reasons.append(r)

    if all(o == "pass" for o in outcomes):
        final = "pass"
    elif all(o == "unreadable" for o in outcomes):
        final = "unreadable"
    else:
        non_pass = [
            f"p{i + 1}: {o}" for i, o in enumerate(outcomes) if o != "pass"
        ] if len(outcomes) > 1 else [outcomes[0]]
        final = "; ".join(non_pass)
        if len(outcomes) > 1 and not final.startswith(("fail ", "crash", "error ", "unreadable")):
            final = f"fail {final}"
    res = {"outcome": final, "short": _short_verdict(final), "source": source}
    if reasons:
        res["reason"] = "; ".join(reasons)[:200]
    return res


def _judge_accuracycoin_ram(raw: bytes, tests: List[dict]) -> dict:
    """Decode all AccuracyCoin sub-tests from final 2048 bytes of internal RAM."""
    if len(raw) < common.RAM_SIZE:
        return {"outcome": "unreadable", "short": "unreadable", "source": "ram", "reason": "short trace"}
    last = raw[-common.RAM_SIZE :]
    ram = {a: last[a] for a in range(common.RAM_SIZE)}
    finish_err = accuracycoin_matrix.check_finished(ram, len(tests))
    per_test: Dict[str, str] = {}
    decode_errs: List[str] = []
    passed = 0
    failed = 0
    for t in tests:
        try:
            val = accuracycoin_matrix.decode_result(ram[t["addr"]])
            per_test[t["key"]] = val
            if val == "pass":
                passed += 1
            elif val.startswith("fail "):
                failed += 1
        except ValueError as exc:
            per_test[t["key"]] = "unreadable"
            decode_errs.append(f"{t['key']}: {exc}")
    if finish_err is not None:
        return {
            "outcome": "unfinished",
            "short": "unfinished",
            "source": "ram",
            "passed": passed,
            "failed": failed,
            "total": len(tests),
            "reason": finish_err[:200],
            "per_test": per_test,
        }
    return {
        "outcome": f"{passed}/{len(tests)} pass",
        "short": f"{passed}/{len(tests)}",
        "source": "ram",
        "passed": passed,
        "failed": failed,
        "total": len(tests),
        "decode_errors": decode_errs[:16],
        "per_test": per_test,
    }


def _run_job(
    job: dict,
    ratnes_bin: str,
    libretro_dir: str,
    pins: dict,
    pad_dir: Path,
    traces_dir: Path,
    wall_timeout: float,
    judgments: Dict[str, Dict[str, str]],
    ac_tests: Optional[List[dict]],
) -> dict:
    job_id = job["id"]
    rom_path = job["rom"]
    frames = job["frames"]
    pad_path = _ensure_pad(pad_dir, job["pad_kind"], frames)
    safe = job_id.replace("/", "__").removesuffix(".nes")
    jdir = traces_dir / safe
    jdir.mkdir(parents=True, exist_ok=True)

    rel_ntr = job_id[len("nes-test-roms/") :] if job_id.startswith("nes-test-roms/") else None
    is_blargg = job_id in judgments["blargg"]
    is_onscreen = job_id in judgments["onscreen"]
    is_ac = job_id == "AccuracyCoin/AccuracyCoin.nes"
    if is_blargg:
        suite = "blargg"
        ratnes_verdict = judgments["blargg"][job_id]
    elif is_onscreen:
        suite = "onscreen"
        ratnes_verdict = judgments["onscreen"][job_id]
    elif is_ac:
        suite = "accuracycoin"
        ratnes_verdict = job["verdict"]
    else:
        suite = "other"
        ratnes_verdict = job["verdict"]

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
            "suite": suite,
            "verdict": job["verdict"],
            "ratnes_verdict": ratnes_verdict,
            "frames": frames,
            "ratnes": status,
            "ratnes_error": msg[:200],
            "cores": {c: status for c in CORES},
            "finals": {c: "-" for c in CORES},
            "core_verdicts": {
                c: {"outcome": status, "short": status, "source": "none"} for c in CORES
            },
            "memory": {},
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
    core_rom_verdicts: Dict[str, dict] = {}
    core_memory: Dict[str, dict] = {}
    ac_per_emu: Dict[str, dict] = {}
    if is_ac and ac_tests:
        ac_per_emu["ratnes"] = _judge_accuracycoin_ram(ratnes_raw, ac_tests)

    for core in CORES:
        prefix = str(jdir / core)
        wram_path = jdir / f"{core}.wram"
        vram_path = jdir / f"{core}.vram"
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
        if is_blargg:
            cmd.extend(["--wram-out", str(wram_path), "--vram-out", str(vram_path), "--blargg-reset"])
        elif is_onscreen:
            cmd.extend(["--vram-out", str(vram_path)])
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
                core_rom_verdicts[core] = {"outcome": st, "short": st, "source": "none"}
                continue
            raw, meta = common.read_ramtrace(prefix)
            all_traces[core] = (raw, meta, prefix)
            mem = meta.get("memory", {})
            core_memory[core] = mem
            if is_blargg:
                b_res = _judge_blargg_wram(wram_path.read_bytes()) if wram_path.is_file() else None
                if b_res is not None:
                    out_s, _ = b_res
                    core_rom_verdicts[core] = {
                        "outcome": out_s,
                        "short": _short_verdict(out_s),
                        "source": f"wram:{mem.get('wram_source', 'unknown')}",
                    }
                elif vram_path.is_file():
                    out_s, reason = _judge_ciram_screen(vram_path.read_bytes(), None)
                    entry = {
                        "outcome": out_s,
                        "short": _short_verdict(out_s),
                        "source": f"vram:{mem.get('vram_source', 'unknown')}",
                    }
                    if reason:
                        entry["reason"] = reason[:200]
                    core_rom_verdicts[core] = entry
                else:
                    core_rom_verdicts[core] = {
                        "outcome": "unreadable",
                        "short": "unreadable",
                        "source": "none",
                        "reason": "no save_ram/wram signature or nametable exposed",
                    }
            elif is_onscreen and rel_ntr is not None:
                if rel_ntr in ("read_joy3/test_buttons.nes", "other/nestest.nes"):
                    core_rom_verdicts[core] = _judge_interactive_onscreen(
                        core, rom_path, rel_ntr, libretro_dir, pins, jdir, wall_timeout
                    )
                elif vram_path.is_file():
                    out_s, reason = _judge_ciram_screen(vram_path.read_bytes(), rel_ntr)
                    entry = {
                        "outcome": out_s,
                        "short": _short_verdict(out_s),
                        "source": f"vram:{mem.get('vram_source', 'unknown')}",
                    }
                    if reason:
                        entry["reason"] = reason[:200]
                    core_rom_verdicts[core] = entry
                else:
                    core_rom_verdicts[core] = {
                        "outcome": "unreadable",
                        "short": "unreadable",
                        "source": "none",
                        "reason": "no video_ram or nametable memory_map exposed",
                    }
            elif is_ac and ac_tests:
                ac_res = _judge_accuracycoin_ram(raw, ac_tests)
                ac_per_emu[core] = ac_res
                core_rom_verdicts[core] = {
                    "outcome": ac_res["outcome"],
                    "short": ac_res["short"],
                    "source": "ram",
                }
                if "reason" in ac_res:
                    core_rom_verdicts[core]["reason"] = ac_res["reason"]
            else:
                core_rom_verdicts[core] = {"outcome": "-", "short": "-", "source": "none"}
        except Exception as exc:
            core_verdicts[core] = "error"
            core_finals[core] = "-"
            core_details[core] = {"error": str(exc)[:200]}
            core_rom_verdicts[core] = {
                "outcome": "error",
                "short": "error",
                "source": "none",
                "reason": str(exc)[:200],
            }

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

    row_out = {
        "id": job_id,
        "suite": suite,
        "verdict": job["verdict"],
        "ratnes_verdict": ratnes_verdict,
        "frames": frames,
        "ratnes": "ok",
        "cores": core_verdicts,
        "finals": core_finals,
        "core_verdicts": core_rom_verdicts,
        "memory": core_memory,
        "alone": alone_run,
        "alone_final": alone_final,
        "alone_all4": alone_all4_run,
        "alone_all4_final": alone_all4_final,
        "pairs": pairs,
        "details": core_details,
    }
    if ac_per_emu:
        row_out["accuracycoin"] = ac_per_emu
    return row_out


def _format_expected_line(row: dict) -> str:
    cols = [row["id"], row["verdict"], f"{row['frames']}f"]
    for core in CORES:
        cols.append(f"{core}={row['cores'][core]}/{row['finals'][core]}")
    cols.append(f"alone={row['alone']}/{row['alone_final']}")
    for core in CORES:
        cv = row.get("core_verdicts", {}).get(core, {})
        cols.append(f"v:{core}={cv.get('short', '-')}")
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


def _compute_suite_report(rows: List[dict], judgments: Dict[str, Dict[str, str]]) -> dict:
    memory_summary: Dict[str, Dict[str, int]] = {
        c: {"runs": 0, "save_ram_gt0": 0, "mmap_wram_8k": 0, "video_ram_gt0": 0, "mmap_nt_ge2k": 0}
        for c in CORES
    }
    suites = ("blargg", "onscreen")
    suite_scores: Dict[str, Dict[str, Dict[str, int]]] = {
        s: {
            e: {"total": 0, "pass": 0, "fail": 0, "timeout": 0, "unreadable": 0, "error": 0, "unsupported": 0}
            for e in ALL_EMUS
        }
        for s in suites
    }
    ratnes_fails_ref_passes: List[dict] = []
    ratnes_passes_ref_fails: List[dict] = []
    ac_report: Optional[dict] = None

    for r in rows:
        for c, mem in r.get("memory", {}).items():
            ms = memory_summary[c]
            ms["runs"] += 1
            if mem.get("save_ram_size", 0) > 0:
                ms["save_ram_gt0"] += 1
            if mem.get("mmap_wram_size", 0) == 8192:
                ms["mmap_wram_8k"] += 1
            if mem.get("video_ram_size", 0) > 0:
                ms["video_ram_gt0"] += 1
            if mem.get("mmap_nt_size", 0) >= 2048:
                ms["mmap_nt_ge2k"] += 1

        s = r.get("suite")
        if s in suites:
            rv = _short_verdict(r.get("ratnes_verdict", ""))
            sd_r = suite_scores[s]["ratnes"]
            sd_r["total"] += 1
            sd_r[rv if rv in sd_r else "error"] += 1
            ref_pass: List[str] = []
            ref_fail: List[str] = []
            for c in CORES:
                cv = r.get("core_verdicts", {}).get(c, {})
                sv = cv.get("short", "unreadable")
                sd = suite_scores[s][c]
                sd["total"] += 1
                sd[sv if sv in sd else "error"] += 1
                if sv == "pass":
                    ref_pass.append(c)
                elif sv in ("fail", "timeout", "crash"):
                    ref_fail.append(c)
            if rv in ("fail", "timeout", "crash") and ref_pass:
                ratnes_fails_ref_passes.append({
                    "suite": s,
                    "id": r["id"],
                    "ratnes": r.get("ratnes_verdict", rv),
                    "refs_pass": ref_pass,
                    "refs_fail": ref_fail,
                    "count": len(ref_pass),
                })
            if rv == "pass" and ref_fail:
                ratnes_passes_ref_fails.append({
                    "suite": s,
                    "id": r["id"],
                    "ratnes": "pass",
                    "refs_fail": ref_fail,
                    "refs_pass": ref_pass,
                    "count": len(ref_fail),
                })

        if r.get("suite") == "accuracycoin" and "accuracycoin" in r:
            ac_data = r["accuracycoin"]
            ac_expected = judgments.get("accuracycoin", {})
            per_emu_summary = {}
            for e in ALL_EMUS:
                ed = ac_data.get(e)
                if ed is None:
                    per_emu_summary[e] = {"status": "missing"}
                else:
                    per_emu_summary[e] = {
                        k: v for k, v in ed.items() if k != "per_test"
                    }
            test_keys = sorted(ac_expected.keys()) or sorted(
                next((d.get("per_test", {}) for d in ac_data.values() if d.get("per_test")), {}).keys()
            )
            for key in test_keys:
                rv = ac_expected.get(key) or ac_data.get("ratnes", {}).get("per_test", {}).get(key, "unknown")
                ref_pass = []
                ref_fail = []
                for c in CORES:
                    cd = ac_data.get(c, {})
                    if cd.get("short") == "unfinished" or "per_test" not in cd:
                        continue
                    cv = cd["per_test"].get(key)
                    if cv == "pass":
                        ref_pass.append(c)
                    elif cv and cv.startswith("fail"):
                        ref_fail.append(c)
                if rv.startswith("fail") and ref_pass:
                    ratnes_fails_ref_passes.append({
                        "suite": "accuracycoin",
                        "id": f"AccuracyCoin / {key}",
                        "ratnes": rv,
                        "refs_pass": ref_pass,
                        "refs_fail": ref_fail,
                        "count": len(ref_pass),
                    })
                if rv == "pass" and ref_fail:
                    ratnes_passes_ref_fails.append({
                        "suite": "accuracycoin",
                        "id": f"AccuracyCoin / {key}",
                        "ratnes": "pass",
                        "refs_fail": ref_fail,
                        "refs_pass": ref_pass,
                        "count": len(ref_fail),
                    })
            ac_report = {
                "summary": per_emu_summary,
                "per_test": {e: ac_data[e].get("per_test", {}) for e in ALL_EMUS if e in ac_data},
            }

    ratnes_fails_ref_passes.sort(key=lambda x: (-x["count"], x["suite"], x["id"]))
    ratnes_passes_ref_fails.sort(key=lambda x: (-x["count"], x["suite"], x["id"]))
    return {
        "memory_summary": memory_summary,
        "suite_scores": suite_scores,
        "accuracycoin": ac_report,
        "ratnes_fails_ref_passes": ratnes_fails_ref_passes,
        "ratnes_passes_ref_fails": ratnes_passes_ref_fails,
    }


def _format_summary_md(rows: List[dict], matrix: Dict[str, dict], report: dict) -> str:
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

    lines.extend(["### Per-emulator test-ROM verdicts (measured here)", ""])
    lines.append("| Emulator | `blargg.txt` pass | `onscreen.txt` pass | `AccuracyCoin` pass |")
    lines.append("| --- | ---: | ---: | ---: |")
    ac_sum = (report.get("accuracycoin") or {}).get("summary", {})
    for e in ALL_EMUS:
        bs = report["suite_scores"]["blargg"][e]
        os_ = report["suite_scores"]["onscreen"][e]
        acd = ac_sum.get(e, {})
        if acd.get("short") == "unfinished":
            ac_cell = f"unfinished ({acd.get('passed', 0)}/{acd.get('total', '?')} so far)"
        elif "passed" in acd and "total" in acd:
            ac_cell = f"{acd['passed']}/{acd['total']}"
        else:
            ac_cell = acd.get("status", "n/a")
        lines.append(
            f"| `{e}` | {bs['pass']}/{bs['total']} (fail {bs['fail']}, to {bs['timeout']}, unr {bs['unreadable']}) "
            f"| {os_['pass']}/{os_['total']} (fail {os_['fail']}, unr {os_['unreadable']}) | {ac_cell} |"
        )
    lines.append("")

    lines.extend(["### Core memory API exposure (libretro)", ""])
    lines.append("| Core | runs | `SAVE_RAM` > 0 | `SET_MEMORY_MAPS` `$6000-$7FFF` (8K) | `VIDEO_RAM` > 0 | `SET_MEMORY_MAPS` nametable (>=2K) |")
    lines.append("| --- | ---: | ---: | ---: | ---: | ---: |")
    for c in CORES:
        ms = report["memory_summary"][c]
        lines.append(
            f"| `{c}` | {ms['runs']} | {ms['save_ram_gt0']} | {ms['mmap_wram_8k']} "
            f"| {ms['video_ram_gt0']} | {ms['mmap_nt_ge2k']} |"
        )
    lines.append("")

    lines.extend(["### Tests ratnes fails that a reference passes (accuracy work list)", ""])
    rf_list = report["ratnes_fails_ref_passes"]
    if rf_list:
        lines.append("| Suite | Test | `ratnes` | Passing refs | Failing refs |")
        lines.append("| --- | --- | --- | --- | --- |")
        for item in rf_list:
            lines.append(
                f"| `{item['suite']}` | `{item['id']}` | `{item['ratnes']}` | "
                f"{item['count']}: {', '.join(item['refs_pass'])} | "
                f"{', '.join(item['refs_fail']) if item['refs_fail'] else '-'} |"
            )
    else:
        lines.append("None.")
    lines.append("")

    lines.extend(["### Tests ratnes passes that a reference fails", ""])
    rp_list = report["ratnes_passes_ref_fails"]
    if rp_list:
        lines.append("| Suite | Test | Failing refs | Passing refs |")
        lines.append("| --- | --- | --- | --- |")
        for item in rp_list:
            lines.append(
                f"| `{item['suite']}` | `{item['id']}` | "
                f"{item['count']}: {', '.join(item['refs_fail'])} | "
                f"{', '.join(item['refs_pass']) if item['refs_pass'] else '-'} |"
            )
    else:
        lines.append("None.")
    lines.append("")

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
    judgments = _load_suite_judgments()
    ac_asm_path = Path(os.path.expanduser(args.roms)) / "AccuracyCoin" / "AccuracyCoin.asm"
    ac_tests: Optional[List[dict]] = None
    if ac_asm_path.is_file():
        ac_tests = accuracycoin_matrix.parse_tests(str(ac_asm_path))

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
                    judgments,
                    ac_tests,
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
        report = _compute_suite_report(rows, judgments)
        output_text = "\n".join(_format_expected_line(r) for r in rows) + "\n"
        summary_md = _format_summary_md(rows, matrix, report)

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
                        "memory_summary": report["memory_summary"],
                        "suite_scores": report["suite_scores"],
                        "accuracycoin": report["accuracycoin"],
                        "ratnes_fails_ref_passes": report["ratnes_fails_ref_passes"],
                        "ratnes_passes_ref_fails": report["ratnes_passes_ref_fails"],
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
