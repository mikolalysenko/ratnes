#!/usr/bin/env python3
"""Run public test ROMs on Mesen 2.1.1 and judge them with run.py's judges.

Reuses:
  - tools/compare/mesen_trace.py::build_mesen_settings for exact power-on settings
  - tools/compare/mesen/public_dump.lua for headless --testrunner execution
  - tools/compare/public/run.py for job list, pad generation, and verdict judges

Hardware rule: another emulator is not hardware. A Mesen 2 verdict pins nothing
and removes no UNPINNED mark.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[3]
PUBLIC_DUMP_LUA = ROOT / "tools" / "compare" / "mesen" / "public_dump.lua"
DEFAULT_COMPARE_PUBLIC = ROOT / "tests" / "expected" / "compare-public.txt"

for p in (str(ROOT), str(ROOT / "tools" / "compare"), str(ROOT / "tests")):
    if p not in sys.path:
        sys.path.insert(0, p)

import accuracycoin_matrix  # noqa: E402
import common  # noqa: E402
import host_screen  # noqa: E402
import mesen_home  # noqa: E402
import mesen_trace  # noqa: E402
from tools.compare.public import run as pub_run  # noqa: E402

MESEN2_VERSION = "2.1.1"
INTERACTIVE_ONSCREEN = ("read_joy3/test_buttons.nes", "other/nestest.nes")


def _load_compare_public_verdicts(path: Path) -> Dict[str, str]:
    """Load column 2 (ratnes's verdict) from tests/expected/compare-public.txt."""
    out: Dict[str, str] = {}
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 2:
            out[parts[0]] = parts[1]
    return out


def _run_mesen_once(
    mesen_bin: str,
    rom_path: str,
    pad_path: str,
    frames: int,
    input_offset: int,
    region_eff: str,
    ram_spec: str,
    blargg_reset: bool,
    wram_out: Optional[Path],
    vram_out: Optional[Path],
    ram_out: Optional[Path],
    log_out: Path,
    timeout: float,
    use_xvfb: bool = False,
    ld_preload: Optional[str] = None,
) -> Tuple[int, str, str, Dict[str, str], Dict[str, str]]:
    # Every run gets a new, empty Mesen home (mesen_home.py): no battery save,
    # debugger workspace or settings file of an earlier run reaches it, and the
    # user's own Mesen folder and install are never written.
    with mesen_home.isolated_mesen(mesen_bin) as run_bin:
        return _run_mesen_in_home(
            run_bin, rom_path, pad_path, frames, input_offset, region_eff, ram_spec,
            blargg_reset, wram_out, vram_out, ram_out, log_out, timeout, use_xvfb, ld_preload,
        )


def _run_mesen_in_home(
    mesen_bin: str,
    rom_path: str,
    pad_path: str,
    frames: int,
    input_offset: int,
    region_eff: str,
    ram_spec: str,
    blargg_reset: bool,
    wram_out: Optional[Path],
    vram_out: Optional[Path],
    ram_out: Optional[Path],
    log_out: Path,
    timeout: float,
    use_xvfb: bool,
    ld_preload: Optional[str],
) -> Tuple[int, str, str, Dict[str, str], Dict[str, str]]:
    settings = mesen_trace.build_mesen_settings(region_eff, ram_spec)
    # Mesen TestRunner defaults to 100s if --timeout is omitted.
    mesen_timeout = max(30, int(timeout))

    cmd: List[str] = []
    if use_xvfb:
        cmd.extend(["xvfb-run", "-a"])
    cmd.extend([
        mesen_bin,
        "--testrunner",
        f"--timeout={mesen_timeout}",
        "--debug.scriptWindow.allowIoOsAccess=true",
    ])
    for k, v in settings.items():
        cmd.append(f"--{k}={v}")
    cmd.extend([str(PUBLIC_DUMP_LUA), rom_path])

    env = os.environ.copy()
    if ld_preload:
        prev = env.get("LD_PRELOAD", "")
        env["LD_PRELOAD"] = f"{ld_preload}:{prev}" if prev else ld_preload
    env["RATNES_TRACE_PAD"] = os.path.abspath(pad_path)
    env["RATNES_TRACE_FRAMES"] = str(frames)
    env["RATNES_TRACE_OFFSET"] = str(input_offset)
    env["RATNES_BLARGG_RESET"] = "1" if blargg_reset else "0"
    env["RATNES_WRAM_OUT"] = str(wram_out) if wram_out is not None else ""
    env["RATNES_VRAM_OUT"] = str(vram_out) if vram_out is not None else ""
    env["RATNES_RAM_OUT"] = str(ram_out) if ram_out is not None else ""
    env["RATNES_TRACE_LOG"] = str(log_out)

    proc = subprocess.run(
        cmd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout + 30.0,
    )
    log_info = mesen_trace._parse_kv_log(str(log_out))
    return proc.returncode, proc.stdout, proc.stderr, settings, log_info


def _judge_interactive_onscreen_mesen2(
    mesen_bin: str,
    rom_path: str,
    rel_ntr: str,
    region_eff: str,
    ram_spec: str,
    input_offset: int,
    jdir: Path,
    timeout: float,
    use_xvfb: bool,
    ld_preload: Optional[str],
) -> Tuple[dict, List[dict]]:
    seqs = host_screen.movie_lines_for(rel_ntr) or []
    outcomes: List[str] = []
    reasons: List[str] = []
    logs: List[dict] = []
    source = "none"
    for idx, seq in enumerate(seqs):
        pf = pub_run._rnm_lines_to_pad(seq)
        pad_path = jdir / f"int_{idx}.pad"
        common.write_pad_file(str(pad_path), pf, include_pad1=True)
        vram_out = jdir / f"int_{idx}.vram"
        log_out = jdir / f"int_{idx}.log"
        try:
            rc, stdout, stderr, _, log_info = _run_mesen_once(
                mesen_bin=mesen_bin,
                rom_path=rom_path,
                pad_path=str(pad_path),
                frames=len(seq),
                input_offset=input_offset,
                region_eff=region_eff,
                ram_spec=ram_spec,
                blargg_reset=False,
                wram_out=None,
                vram_out=vram_out,
                ram_out=None,
                log_out=log_out,
                timeout=timeout,
                use_xvfb=use_xvfb,
                ld_preload=ld_preload,
            )
            logs.append(log_info)
        except Exception as exc:
            return {"outcome": "error", "short": "error", "source": "none", "reason": str(exc)[:200]}, logs
        if rc != 0:
            err = (log_info.get("lua_error") or stderr or stdout or f"exit {rc}").strip()
            st = "unsupported" if pub_run._is_unsupported_error(err) else "error"
            return {"outcome": st, "short": st, "source": "none", "reason": err[:200]}, logs
        if not vram_out.is_file() or vram_out.stat().st_size < 2048:
            return {
                "outcome": "unreadable",
                "short": "unreadable",
                "source": "none",
                "reason": "no nametable RAM dumped",
            }, logs
        source = "vram:nesNametableRam"
        o, r = pub_run._judge_ciram_screen(vram_out.read_bytes(), rel_ntr)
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
    res: dict = {"outcome": final, "short": pub_run._short_verdict(final), "source": source}
    if reasons:
        res["reason"] = "; ".join(reasons)[:200]
    return res, logs


def _run_job(
    job: dict,
    mesen_bin: str,
    pad_dir: Path,
    work_dir: Path,
    timeout: float,
    ram_spec: str,
    region_mode: str,
    input_offset: int,
    judgments: Dict[str, Dict[str, str]],
    ratnes_pub_verdicts: Dict[str, str],
    ac_tests: Optional[List[dict]],
    use_xvfb: bool,
    ld_preload: Optional[str],
) -> dict:
    job_id = job["id"]
    rom_path = job["rom"]
    frames = job["frames"]
    pad_path = pub_run._ensure_pad(pad_dir, job["pad_kind"], frames)
    safe = job_id.replace("/", "__").removesuffix(".nes")
    jdir = work_dir / "jobs" / safe
    jdir.mkdir(parents=True, exist_ok=True)

    rel_ntr = job_id[len("nes-test-roms/"):] if job_id.startswith("nes-test-roms/") else None
    is_blargg = job_id in judgments["blargg"]
    is_onscreen = job_id in judgments["onscreen"]
    is_ac = job_id == "AccuracyCoin/AccuracyCoin.nes"
    if is_blargg:
        suite = "blargg"
        ratnes_exact = judgments["blargg"][job_id]
    elif is_onscreen:
        suite = "onscreen"
        ratnes_exact = judgments["onscreen"][job_id]
    elif is_ac:
        suite = "accuracycoin"
        ratnes_exact = ratnes_pub_verdicts.get(job_id, job["verdict"])
    else:
        suite = "other"
        ratnes_exact = ratnes_pub_verdicts.get(job_id, job["verdict"])

    ratnes_pub = ratnes_pub_verdicts.get(job_id, job["verdict"])

    if region_mode == "auto":
        rom_bytes = Path(rom_path).read_bytes()
        region_eff = common.rom_header_region(rom_bytes)
    else:
        region_eff = region_mode

    t0 = time.monotonic()
    ac_data: Optional[dict] = None
    log_info: Dict[str, str] = {}
    settings_used: Dict[str, str] = {}
    verdict: dict

    try:
        if is_onscreen and rel_ntr in INTERACTIVE_ONSCREEN:
            settings_used = mesen_trace.build_mesen_settings(region_eff, ram_spec)
            verdict, int_logs = _judge_interactive_onscreen_mesen2(
                mesen_bin=mesen_bin,
                rom_path=rom_path,
                rel_ntr=rel_ntr,
                region_eff=region_eff,
                ram_spec=ram_spec,
                input_offset=input_offset,
                jdir=jdir,
                timeout=timeout,
                use_xvfb=use_xvfb,
                ld_preload=ld_preload,
            )
            if int_logs:
                log_info = int_logs[0]
        else:
            wram_out = jdir / "wram.bin"
            vram_out = jdir / "vram.bin"
            ram_out = jdir / "ram.bin"
            log_out = jdir / "mesen.log"
            rc, stdout, stderr, settings_used, log_info = _run_mesen_once(
                mesen_bin=mesen_bin,
                rom_path=rom_path,
                pad_path=pad_path,
                frames=frames,
                input_offset=input_offset,
                region_eff=region_eff,
                ram_spec=ram_spec,
                blargg_reset=is_blargg,
                wram_out=wram_out,
                vram_out=vram_out,
                ram_out=ram_out,
                log_out=log_out,
                timeout=timeout,
                use_xvfb=use_xvfb,
                ld_preload=ld_preload,
            )
            if rc != 0:
                err = (log_info.get("lua_error") or stderr or stdout or f"exit {rc}").strip()
                st = "unsupported" if pub_run._is_unsupported_error(err) else "error"
                verdict = {"outcome": st, "short": st, "source": "none", "reason": err[:200]}
            elif is_blargg:
                wram_bytes = wram_out.read_bytes() if wram_out.is_file() else b""
                b_res = pub_run._judge_blargg_wram(wram_bytes)
                if b_res is not None:
                    out_s, _ = b_res
                    verdict = {
                        "outcome": out_s,
                        "short": pub_run._short_verdict(out_s),
                        "source": "wram:nesDebug",
                    }
                elif vram_out.is_file() and vram_out.stat().st_size >= 2048:
                    out_s, reason = pub_run._judge_ciram_screen(vram_out.read_bytes(), None)
                    verdict = {
                        "outcome": out_s,
                        "short": pub_run._short_verdict(out_s),
                        "source": "vram:nesNametableRam",
                    }
                    if reason:
                        verdict["reason"] = reason[:200]
                else:
                    verdict = {
                        "outcome": "unreadable",
                        "short": "unreadable",
                        "source": "none",
                        "reason": "no WRAM signature or nametable RAM dumped",
                    }
            elif is_onscreen and rel_ntr is not None:
                if vram_out.is_file() and vram_out.stat().st_size >= 2048:
                    out_s, reason = pub_run._judge_ciram_screen(vram_out.read_bytes(), rel_ntr)
                    verdict = {
                        "outcome": out_s,
                        "short": pub_run._short_verdict(out_s),
                        "source": "vram:nesNametableRam",
                    }
                    if reason:
                        verdict["reason"] = reason[:200]
                else:
                    verdict = {
                        "outcome": "unreadable",
                        "short": "unreadable",
                        "source": "none",
                        "reason": "no nametable RAM dumped",
                    }
            elif is_ac and ac_tests:
                ram_bytes = ram_out.read_bytes() if ram_out.is_file() else b""
                ac_data = pub_run._judge_accuracycoin_ram(ram_bytes, ac_tests)
                verdict = {
                    "outcome": ac_data["outcome"],
                    "short": ac_data["short"],
                    "source": "ram:nesInternalRam",
                }
                if "reason" in ac_data:
                    verdict["reason"] = ac_data["reason"]
            else:
                verdict = {"outcome": "-", "short": "-", "source": "none"}
    except subprocess.TimeoutExpired:
        verdict = {"outcome": "timeout", "short": "timeout", "source": "none", "reason": f"exceeded {timeout}s"}
    except Exception as exc:
        verdict = {"outcome": "error", "short": "error", "source": "none", "reason": str(exc)[:200]}

    elapsed = round(time.monotonic() - t0, 3)

    for f in jdir.iterdir():
        try:
            f.unlink()
        except OSError:
            pass
    try:
        jdir.rmdir()
    except OSError:
        pass

    row = {
        "id": job_id,
        "suite": suite,
        "frames": frames,
        "region_eff": region_eff,
        "ratnes_public": ratnes_pub,
        "ratnes_verdict": ratnes_exact,
        "mesen2": verdict,
        "elapsed_seconds": elapsed,
        "mesen_log": log_info,
        "settings": settings_used,
    }
    if ac_data is not None:
        row["accuracycoin"] = ac_data
    return row


def _format_table_line(row: dict) -> str:
    m = row["mesen2"]
    return "\t".join([
        row["id"],
        f"{row['frames']}f",
        f"ratnes={row['ratnes_public']}",
        f"mesen2={m['outcome']}",
        f"src={m.get('source', 'none')}",
        f"region={row['region_eff']}",
    ])


def _compute_report(rows: List[dict], judgments: Dict[str, Dict[str, str]]) -> dict:
    suites = ("blargg", "onscreen")
    scores: Dict[str, Dict[str, Dict[str, int]]] = {
        s: {
            e: {"total": 0, "pass": 0, "fail": 0, "timeout": 0, "unreadable": 0, "error": 0, "unsupported": 0}
            for e in ("ratnes", "mesen2")
        }
        for s in suites
    }
    ratnes_fails_mesen2_passes: List[dict] = []
    ratnes_passes_mesen2_fails: List[dict] = []
    other_disagreements: List[dict] = []
    ac_report: Optional[dict] = None
    mem_stats = {
        "runs": 0,
        "wram_dumped_8k": 0,
        "vram_dumped_2k": 0,
        "ram_dumped_2k": 0,
        "wram_sig_match": 0,
        "blargg_resets": 0,
        "errors": 0,
        "unsupported": 0,
    }

    for r in rows:
        log = r.get("mesen_log") or {}
        mem_stats["runs"] += 1
        if int(log.get("wram_dumped", 0) or 0) == 8192:
            mem_stats["wram_dumped_8k"] += 1
        if int(log.get("vram_dumped", 0) or 0) == 2048:
            mem_stats["vram_dumped_2k"] += 1
        if int(log.get("ram_dumped", 0) or 0) == 2048:
            mem_stats["ram_dumped_2k"] += 1
        if log.get("wram_sig_match") == "1":
            mem_stats["wram_sig_match"] += 1
        mem_stats["blargg_resets"] += int(log.get("blargg_resets", 0) or 0)
        ms = r["mesen2"]["short"]
        if ms == "error":
            mem_stats["errors"] += 1
        elif ms == "unsupported":
            mem_stats["unsupported"] += 1

        s = r["suite"]
        if s in suites:
            rv_exact = r["ratnes_verdict"]
            rv = pub_run._short_verdict(rv_exact)
            mv_exact = r["mesen2"]["outcome"]
            mv = r["mesen2"]["short"]
            sd_r = scores[s]["ratnes"]
            sd_m = scores[s]["mesen2"]
            sd_r["total"] += 1
            sd_m["total"] += 1
            sd_r[rv if rv in sd_r else "error"] += 1
            sd_m[mv if mv in sd_m else "error"] += 1
            if rv in ("fail", "timeout", "crash") and mv == "pass":
                ratnes_fails_mesen2_passes.append({
                    "suite": s,
                    "id": r["id"],
                    "ratnes": rv_exact,
                    "mesen2": mv_exact,
                    "source": r["mesen2"].get("source", "none"),
                })
            elif rv == "pass" and mv in ("fail", "timeout", "crash"):
                ratnes_passes_mesen2_fails.append({
                    "suite": s,
                    "id": r["id"],
                    "ratnes": rv_exact,
                    "mesen2": mv_exact,
                    "source": r["mesen2"].get("source", "none"),
                })
            elif rv != mv:
                other_disagreements.append({
                    "suite": s,
                    "id": r["id"],
                    "ratnes": rv_exact,
                    "mesen2": mv_exact,
                    "source": r["mesen2"].get("source", "none"),
                })
        elif s == "accuracycoin" and "accuracycoin" in r:
            acd = r["accuracycoin"]
            ac_expected = judgments.get("accuracycoin", {})
            per_test_m = acd.get("per_test", {})
            ratnes_pass_cnt = sum(1 for v in ac_expected.values() if v == "pass")
            ratnes_total = len(ac_expected) or acd.get("total", 0)
            for key, rv in sorted(ac_expected.items()):
                mv = per_test_m.get(key, "unreadable")
                if rv.startswith("fail") and mv == "pass":
                    ratnes_fails_mesen2_passes.append({
                        "suite": "accuracycoin",
                        "id": f"AccuracyCoin / {key}",
                        "ratnes": rv,
                        "mesen2": mv,
                        "source": "ram:nesInternalRam",
                    })
                elif rv == "pass" and mv.startswith("fail"):
                    ratnes_passes_mesen2_fails.append({
                        "suite": "accuracycoin",
                        "id": f"AccuracyCoin / {key}",
                        "ratnes": rv,
                        "mesen2": mv,
                        "source": "ram:nesInternalRam",
                    })
                elif acd.get("short") != "unfinished" and pub_run._short_verdict(rv) != pub_run._short_verdict(mv):
                    other_disagreements.append({
                        "suite": "accuracycoin",
                        "id": f"AccuracyCoin / {key}",
                        "ratnes": rv,
                        "mesen2": mv,
                        "source": "ram:nesInternalRam",
                    })
            ac_report = {
                "ratnes": {"passed": ratnes_pass_cnt, "total": ratnes_total},
                "mesen2": {k: v for k, v in acd.items() if k != "per_test"},
                "per_test_mesen2": per_test_m,
            }

    return {
        "suite_scores": scores,
        "accuracycoin": ac_report,
        "memory_stats": mem_stats,
        "ratnes_fails_mesen2_passes": ratnes_fails_mesen2_passes,
        "ratnes_passes_mesen2_fails": ratnes_passes_mesen2_fails,
        "other_disagreements": other_disagreements,
    }


def _format_summary_md(report: dict, meta: dict) -> str:
    scores = report["suite_scores"]
    ac = report.get("accuracycoin") or {}
    ms = report["memory_stats"]
    lines = [
        f"## ratnes vs Mesen {MESEN2_VERSION} (public test ROMs)",
        "",
        "> **Hardware rule:** another emulator is not hardware. Agreement with Mesen 2.1.1 pins nothing and removes no `UNPINNED` mark.",
        "",
        f"Settings: `ram={meta['ram']}`, `region={meta['region_mode']}`, `input_offset={meta['input_offset']}`, `blargg_reset={meta['blargg_reset']}`, `xvfb={meta['use_xvfb']}`, `elapsed={meta['elapsed_seconds']}s`.",
        "",
        "| Suite | `ratnes` | `Mesen 2.1.1` |",
        "| --- | ---: | ---: |",
    ]
    for s, label in (("blargg", "`blargg.txt`"), ("onscreen", "`onscreen.txt`")):
        sr = scores[s]["ratnes"]
        sm = scores[s]["mesen2"]
        lines.append(
            f"| {label} | {sr['pass']}/{sr['total']} (fail {sr['fail']}, to {sr['timeout']}, unr {sr['unreadable']}) "
            f"| {sm['pass']}/{sm['total']} (fail {sm['fail']}, to {sm['timeout']}, unr {sm['unreadable']}, err {sm['error']}, unsup {sm['unsupported']}) |"
        )
    if ac:
        ar = ac.get("ratnes", {})
        am = ac.get("mesen2", {})
        if am.get("short") == "unfinished":
            m_cell = f"unfinished ({am.get('passed', 0)}/{am.get('total', '?')} so far)"
        elif "passed" in am and "total" in am:
            m_cell = f"{am['passed']}/{am['total']} (fail {am.get('failed', 0)})"
        else:
            m_cell = str(am.get("outcome", "n/a"))
        lines.append(
            f"| `AccuracyCoin` | {ar.get('passed', '?')}/{ar.get('total', '?')} | {m_cell} |"
        )
    lines.extend([
        "",
        f"Memory dumps: runs={ms['runs']}, wram_8k={ms['wram_dumped_8k']}, vram_2k={ms['vram_dumped_2k']}, "
        f"ram_2k={ms['ram_dumped_2k']}, wram_sig_match={ms['wram_sig_match']}, "
        f"blargg_resets={ms['blargg_resets']}, errors={ms['errors']}, unsupported={ms['unsupported']}.",
        "",
    ])

    for title, items in (
        ("Tests `ratnes` fails that Mesen 2.1.1 passes", report["ratnes_fails_mesen2_passes"]),
        ("Tests `ratnes` passes that Mesen 2.1.1 fails", report["ratnes_passes_mesen2_fails"]),
        ("Other disagreements (unreadable/error/unsupported/unfinished)", report["other_disagreements"]),
    ):
        lines.extend([f"### {title} ({len(items)})", ""])
        if items:
            lines.append("| Suite | Test | `ratnes` | `Mesen 2.1.1` | Source |")
            lines.append("| --- | --- | --- | --- | --- |")
            for it in items:
                lines.append(
                    f"| `{it['suite']}` | `{it['id']}` | `{it['ratnes']}` | `{it['mesen2']}` | `{it['source']}` |"
                )
        else:
            lines.append("None.")
        lines.append("")
    return "\n".join(lines)


def _smoke_check(
    mesen_bin: str,
    work_dir: Path,
    ram_spec: str,
    timeout: float,
    use_xvfb: bool,
    ld_preload: Optional[str],
) -> dict:
    """Run one tiny synthetic ROM sequentially to warm native extraction and verify startup."""
    import test_host  # noqa: E402

    sdir = work_dir / "smoke"
    sdir.mkdir(parents=True, exist_ok=True)
    rom_path = sdir / "smoke.nes"
    rom_path.write_bytes(test_host.solid_color_rom(0x01))
    pad_path = sdir / "smoke.pad"
    common.write_pad_file(str(pad_path), pub_run._make_zero_pad(5), include_pad1=True)
    wram_out = sdir / "wram.bin"
    vram_out = sdir / "vram.bin"
    ram_out = sdir / "ram.bin"
    log_out = sdir / "smoke.log"

    rc, stdout, stderr, settings, log_info = _run_mesen_once(
        mesen_bin=mesen_bin,
        rom_path=str(rom_path),
        pad_path=str(pad_path),
        frames=5,
        input_offset=0,
        region_eff="ntsc",
        ram_spec=ram_spec,
        blargg_reset=False,
        wram_out=wram_out,
        vram_out=vram_out,
        ram_out=ram_out,
        log_out=log_out,
        timeout=min(timeout, 60.0),
        use_xvfb=use_xvfb,
        ld_preload=ld_preload,
    )
    if rc != 0:
        raise RuntimeError(
            f"Mesen 2 smoke check failed (exit {rc}): stdout={stdout!r} stderr={stderr!r} log={log_info!r}"
        )
    if not ram_out.is_file() or ram_out.stat().st_size != 2048:
        raise RuntimeError(
            f"Mesen 2 smoke check produced invalid RAM dump: stdout={stdout!r} stderr={stderr!r} log={log_info!r}"
        )
    if not vram_out.is_file() or vram_out.stat().st_size < 2048:
        raise RuntimeError(
            f"Mesen 2 smoke check produced invalid nametable dump: log={log_info!r}"
        )
    if not wram_out.is_file() or wram_out.stat().st_size != 8192:
        raise RuntimeError(
            f"Mesen 2 smoke check produced invalid WRAM dump: log={log_info!r}"
        )
    return {"settings": settings, "log": log_info}


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Run public test ROMs on Mesen 2.1.1.")
    parser.add_argument("--mesen", default=common.env_path("RATNES_REF_MESEN", common.DEFAULT_REF_MESEN))
    parser.add_argument("--mesen-sha256", default=None, help="Pinned archive SHA-256 to record in metadata")
    parser.add_argument("--roms", default=os.environ.get("RATNES_ROMS", str(ROOT / "roms")))
    parser.add_argument("--expected-public", default=str(DEFAULT_COMPARE_PUBLIC))
    parser.add_argument("--frames", type=int, default=pub_run.MIN_FRAMES)
    parser.add_argument("--jobs", type=int, default=max(1, os.cpu_count() or 2))
    parser.add_argument("--timeout", type=float, default=180.0)
    parser.add_argument("--ram", default="fill:00")
    parser.add_argument("--region", default="auto", choices=("auto", "ntsc", "pal", "dendy"))
    parser.add_argument("--input-offset", type=int, default=0)
    parser.add_argument("--xvfb", action="store_true", help="Wrap Mesen in xvfb-run -a")
    parser.add_argument("--ld-preload", default=None, help="Set LD_PRELOAD for Mesen subprocesses")
    parser.add_argument("--filter", default=None)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--table-out", default=None)
    parser.add_argument("--json-out", default=None)
    parser.add_argument("--summary", default=None)
    parser.add_argument("--work", default=None)
    args = parser.parse_args(argv)

    mesen_bin = os.path.expanduser(args.mesen)
    if not os.path.isfile(mesen_bin):
        raise SystemExit(f"error: Mesen binary not found: {mesen_bin}")

    verdicts = pub_run._load_expected_verdicts()
    judgments = pub_run._load_suite_judgments()
    ratnes_pub_verdicts = _load_compare_public_verdicts(Path(os.path.expanduser(args.expected_public)))
    roms_root = Path(os.path.expanduser(args.roms))
    ac_asm_path = roms_root / "AccuracyCoin" / "AccuracyCoin.asm"
    ac_tests: Optional[List[dict]] = None
    if ac_asm_path.is_file():
        ac_tests = accuracycoin_matrix.parse_tests(str(ac_asm_path))

    temp_ctx = None
    if args.work:
        work_dir = Path(os.path.expanduser(args.work))
        work_dir.mkdir(parents=True, exist_ok=True)
    else:
        temp_ctx = tempfile.TemporaryDirectory(prefix="ratnes-cmp-mesen2-")
        work_dir = Path(temp_ctx.name)

    try:
        # Fail fast on setup errors and extract Mesen native deps before fanning out.
        print("compare-mesen2: running smoke check", flush=True)
        smoke = _smoke_check(mesen_bin, work_dir, args.ram, args.timeout, args.xvfb, args.ld_preload)
        print(f"compare-mesen2: smoke OK ({smoke['log']})", flush=True)

        pad_dir = work_dir / "pads"
        pad_dir.mkdir(parents=True, exist_ok=True)
        jobs: List[dict] = []
        jobs.extend(pub_run._build_fetched_jobs(roms_root, args.frames, verdicts))
        jobs.extend(pub_run._build_probe_jobs(work_dir, args.frames, verdicts))
        jobs.extend(pub_run._build_synthetic_jobs(work_dir, args.frames, verdicts))
        jobs.sort(key=lambda j: (-j["frames"], j["id"]))

        if args.filter:
            jobs = [j for j in jobs if args.filter in j["id"]]
        if args.limit is not None:
            jobs = jobs[: args.limit]

        total_frames = sum(j["frames"] for j in jobs)
        t0 = time.monotonic()
        print(
            f"compare-mesen2: running {len(jobs)} ROMs ({total_frames} frames) with jobs={args.jobs}",
            flush=True,
        )
        rows: List[dict] = []
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
            futs = {
                pool.submit(
                    _run_job,
                    job,
                    mesen_bin,
                    pad_dir,
                    work_dir,
                    args.timeout,
                    args.ram,
                    args.region,
                    args.input_offset,
                    judgments,
                    ratnes_pub_verdicts,
                    ac_tests,
                    args.xvfb,
                    args.ld_preload,
                ): job["id"]
                for job in jobs
            }
            done = 0
            for fut in concurrent.futures.as_completed(futs):
                rows.append(fut.result())
                done += 1
                if done % 25 == 0 or done == len(jobs):
                    print(f"compare-mesen2: {done}/{len(jobs)} done ({time.monotonic() - t0:.1f}s)", flush=True)

        rows.sort(key=lambda r: r["id"])
        elapsed = round(time.monotonic() - t0, 2)
        report = _compute_report(rows, judgments)
        meta = {
            "emulator": "mesen",
            "version": MESEN2_VERSION,
            "archive_sha256": args.mesen_sha256,
            "ram": args.ram,
            "region_mode": args.region,
            "input_offset": args.input_offset,
            "blargg_reset": True,
            "use_xvfb": args.xvfb,
            "ld_preload": args.ld_preload,
            "sample_point": "inputPolled (scanline 241, dot 0, before NMI)",
            "settings_by_region": {
                reg: mesen_trace.build_mesen_settings(reg, args.ram)
                for reg in ("ntsc", "pal", "dendy")
            },
            "smoke": smoke,
            "total_frames": total_frames,
            "elapsed_seconds": elapsed,
        }

        table_text = "\n".join(_format_table_line(r) for r in rows) + "\n"
        summary_md = _format_summary_md(report, meta)

        if args.table_out:
            out_p = Path(os.path.expanduser(args.table_out))
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(table_text, encoding="utf-8")
        if args.summary:
            out_p = Path(os.path.expanduser(args.summary))
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(summary_md, encoding="utf-8")
        if args.json_out:
            out_p = Path(os.path.expanduser(args.json_out))
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_text(
                json.dumps(
                    {
                        "metadata": meta,
                        "rows": rows,
                        "suite_scores": report["suite_scores"],
                        "accuracycoin": report["accuracycoin"],
                        "memory_stats": report["memory_stats"],
                        "ratnes_fails_mesen2_passes": report["ratnes_fails_mesen2_passes"],
                        "ratnes_passes_mesen2_fails": report["ratnes_passes_mesen2_fails"],
                        "other_disagreements": report["other_disagreements"],
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )

        print(summary_md)
        return 0
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
