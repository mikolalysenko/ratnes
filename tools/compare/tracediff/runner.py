"""CLI and runner helpers for tools/compare/tracediff (stdlib only)."""
from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
from typing import Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
COMPARE_DIR = os.path.dirname(SCRIPT_DIR)
if COMPARE_DIR not in sys.path:
    sys.path.insert(0, COMPARE_DIR)

import common  # noqa: E402
from .classify import compare_streams  # noqa: E402
from .parser import iter_trace, open_trace_stream  # noqa: E402

MESEN_EXEC_LUA = os.path.join(SCRIPT_DIR, "mesen_exec.lua")


def read_rom_vectors(rom_bytes: bytes) -> Tuple[Optional[int], Optional[int], Optional[int]]:
    """Return (nmi_vec, reset_vec, irq_vec) from the end of PRG ROM if iNES/NES 2.0."""
    if len(rom_bytes) < 16 or rom_bytes[:4] != b"NES\x1a":
        return None, None, None
    prg_banks = rom_bytes[4]
    if (rom_bytes[7] & 0x0C) == 0x08:
        prg_banks |= (rom_bytes[9] & 0x0F) << 8
    has_trainer = bool(rom_bytes[6] & 0x04)
    prg_start = 16 + (512 if has_trainer else 0)
    prg_len = prg_banks * 16384
    prg_end = prg_start + prg_len
    if prg_len < 6 or len(rom_bytes) < prg_end:
        return None, None, None
    nmi = rom_bytes[prg_end - 6] | (rom_bytes[prg_end - 5] << 8)
    rst = rom_bytes[prg_end - 4] | (rom_bytes[prg_end - 3] << 8)
    irq = rom_bytes[prg_end - 2] | (rom_bytes[prg_end - 1] << 8)
    return nmi, rst, irq


def make_rnm_movie(
    pad: common.PadFile,
    region: str = "ntsc",
    ram_spec: str = "fill:00",
    alignment: int = 0,
    frames: Optional[int] = None,
    ane_magic: int = 0xEE,
    lxa_magic: int = 0xFF,
) -> str:
    """Serialize a PadFile into a valid `.rnm` version 1 movie for `ratnes run --movie`."""
    kind, byte = common.parse_ram_init(ram_spec)
    ram_str = "stripes" if kind == "stripes" else f"fill:{(byte or 0):02x}"
    lines = [
        "rnm 1",
        f"region {region.lower()}",
        f"power-on.ram {ram_str}",
        f"power-on.alignment {alignment}",
    ]
    if ane_magic != 0xEE:
        lines.append(f"power-on.ane-magic {ane_magic:02x}")
    if lxa_magic != 0xFF:
        lines.append(f"power-on.lxa-magic {lxa_magic:02x}")
    lines.extend(["port0 gamepad", "port1 gamepad", "port2 none"])

    n = frames if frames is not None else len(pad.frames)
    for i in range(n):
        fr = pad.frames[i] if i < len(pad.frames) else common.PadFrame(0, 0, False)
        flags = "r" if fr.reset else "."
        p0 = common.format_pad_byte(fr.pad0)
        p1 = common.format_pad_byte(fr.pad1)
        lines.append(f"f {flags} {p0} {p1}")
    return "\n".join(lines) + "\n"


def _build_mesen_settings(region: str, ram_spec: str) -> Dict[str, str]:
    region_map = {"ntsc": "Ntsc", "pal": "Pal", "dendy": "Dendy", "auto": "Auto"}
    kind, byte = common.parse_ram_init(ram_spec)
    if kind == "fill" and byte == 0x00:
        ram_state = "AllZeros"
    elif kind == "fill" and byte == 0xFF:
        ram_state = "AllOnes"
    else:
        raise ValueError(f"Mesen supports only fill:00 or fill:ff, got {ram_spec!r}")
    return {
        "nes.region": region_map[region.lower()],
        "nes.ramPowerOnState": ram_state,
        "nes.randomizeCpuPpuAlignment": "false",
        "nes.randomizeMapperPowerOnState": "false",
        "nes.consoleType": "Nes001",
        "nes.disablePpuReset": "false",
        "nes.restrictPpuAccessOnFirstFrame": "true",
        "nes.ppuExtraScanlinesBeforeNmi": "0",
        "nes.ppuExtraScanlinesAfterNmi": "0",
        "nes.enableOamDecay": "false",
        "nes.disableOamAddrBug": "false",
        "nes.disablePaletteRead": "false",
        "nes.disablePpu2004Reads": "false",
        "nes.enablePpu2000ScrollGlitch": "false",
        "nes.enablePpu2006ScrollGlitch": "false",
        "nes.enablePpuOamRowCorruption": "false",
        "nes.enablePpuSpriteEvalBug": "false",
        "nes.enableDmcSampleDuplicationGlitch": "false",
        "nes.enableCpuTestMode": "false",
        "nes.disableGameGenieBusConflicts": "false",
        # Without this Mesen picks devices from its game database or the NES 2.0
        # header whatever the port types below say (NesConsole.cpp), so a game
        # that shipped with a paddle or a four-player adapter is compared with
        # different hardware attached.
        "nes.autoConfigureInput": "false",
        "nes.port1.type": "NesController",
        "nes.port2.type": "NesController",
        "nes.expPort.type": "None",
    }


def _resolve_rom_spec(spec: str) -> str:
    if os.path.exists(spec):
        return spec
    if spec.startswith("/roms/") and not spec.startswith("/roms/nes-test-roms/"):
        alt = "/roms/nes-test-roms/" + spec[len("/roms/"):]
        if os.path.exists(alt):
            return alt
    return spec


def _extract_rom(rom_spec: str, tmp_dir: str) -> Tuple[str, bytes]:
    rom_spec = _resolve_rom_spec(rom_spec)
    rom_bytes, rom_name, _ = common.load_rom_spec(rom_spec)
    if rom_spec.lower().endswith(".nes") and os.path.isfile(rom_spec):
        return rom_spec, rom_bytes
    rom_path = os.path.join(tmp_dir, os.path.basename(rom_name) or "game.nes")
    with open(rom_path, "wb") as f:
        f.write(rom_bytes)
    return rom_path, rom_bytes


def run_mesen_exec(
    mesen_bin: str,
    rom_spec: str,
    pad_path: Optional[str],
    frames: int,
    out_path: str,
    start_frame: int = 0,
    head_count: int = 0,
    input_offset: int = 0,
    ram_spec: str = "fill:00",
    region: str = "auto",
    with_op: bool = True,
    with_rd: bool = False,
    digest_out: Optional[str] = None,
    timeout: int = 300,
) -> None:
    with tempfile.TemporaryDirectory(prefix="tracediff_mesen_") as td:
        rom_path, rom_bytes = _extract_rom(rom_spec, td)
        region_eff = common.rom_header_region(rom_bytes) if region == "auto" else region.lower()
        settings = _build_mesen_settings(region_eff, ram_spec)
        cmd = [mesen_bin, "--testrunner"]
        if timeout is not None:
            cmd.append(f"--timeout={max(1, int(timeout))}")
        for k, v in settings.items():
            cmd.append(f"--{k}={v}")
        cmd.extend([MESEN_EXEC_LUA, rom_path])

        env = os.environ.copy()
        env["RATNES_TRACE_OUT"] = out_path
        env["RATNES_TRACE_PAD"] = os.path.abspath(pad_path) if pad_path else ""
        env["RATNES_TRACE_FRAMES"] = str(frames)
        env["RATNES_TRACE_START_FRAME"] = str(start_frame)
        env["RATNES_TRACE_HEAD_COUNT"] = str(head_count)
        env["RATNES_TRACE_OFFSET"] = str(input_offset)
        env["RATNES_TRACE_WITH_OP"] = "1" if with_op else "0"
        env["RATNES_TRACE_WITH_RD"] = "1" if with_rd else "0"
        if digest_out:
            env["RATNES_TRACE_DIGEST_OUT"] = digest_out
        else:
            env.pop("RATNES_TRACE_DIGEST_OUT", None)

        proc = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            timeout=(timeout + 30 if timeout is not None else None),
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Mesen exited {proc.returncode}: stderr={proc.stderr!r} stdout={proc.stdout[-500:]!r}"
            )


def _cmd_compare(args: argparse.Namespace) -> int:
    nmi_vec = irq_vec = None
    region = args.region
    if args.rom:
        rom_bytes, _, _ = common.load_rom_spec(args.rom)
        nmi_vec, _, irq_vec = read_rom_vectors(rom_bytes)
        if region == "auto":
            region = common.rom_header_region(rom_bytes)
    if region == "auto":
        region = "ntsc"

    with open_trace_stream(args.trace_a) as fa, open_trace_stream(args.trace_b) as fb:
        res = compare_streams(
            iter_trace(fa, collapse_dma_stalls=not args.no_collapse_dma),
            iter_trace(fb, collapse_dma_stalls=not args.no_collapse_dma),
            region=region,
            align_window=args.align_window,
            nmi_vec=nmi_vec,
            irq_vec=irq_vec,
        )
    if args.json:
        print(json.dumps(res.to_dict(), indent=2))
    else:
        al = res.alignment
        print(f"classification: {res.classification}")
        print(
            f"alignment: region={al.region} cyc_offset={al.cyc_offset:+d} "
            f"dot_offset={al.dot_offset:+d} window={al.window_checked} "
            f"p_bits_diff=0x{al.p_bits_differ_mask:02X}"
        )
        print(f"summary: {res.summary}")
    return 0


def _cmd_mesen(args: argparse.Namespace) -> int:
    mesen_bin = args.mesen or common.env_path("RATNES_REF_MESEN", common.DEFAULT_REF_MESEN)
    run_mesen_exec(
        mesen_bin=mesen_bin,
        rom_spec=args.rom,
        pad_path=args.pad,
        frames=args.frames,
        out_path=args.out,
        start_frame=args.start_frame,
        head_count=args.head_count,
        input_offset=args.input_offset,
        ram_spec=args.ram,
        region=args.region,
        with_op=not args.no_op,
        with_rd=args.with_rd,
        digest_out=args.digest_out,
    )
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    """Run a single ROM in both Mesen (local) and ratnes (local or $RATNES), then compare."""
    ratnes_bin = args.ratnes or os.environ.get("RATNES", "/work/build/ratnes-fast")
    mesen_bin = args.mesen or common.env_path("RATNES_REF_MESEN", common.DEFAULT_REF_MESEN)
    pad, _ = common.read_pad_file(args.pad) if args.pad else (common.PadFile({}, []), "")
    with tempfile.TemporaryDirectory(prefix="tracediff_run_") as td:
        rom_path, rom_bytes = _extract_rom(args.rom, td)
        region = common.rom_header_region(rom_bytes) if args.region == "auto" else args.region
        nmi_vec, _, irq_vec = read_rom_vectors(rom_bytes)
        rnm_path = os.path.join(td, "input.rnm")
        with open(rnm_path, "w", encoding="utf-8") as f:
            f.write(make_rnm_movie(pad, region=region, ram_spec=args.ram, alignment=args.alignment, frames=args.frames))

        mesen_trace = os.path.join(td, "mesen.trace")
        run_mesen_exec(
            mesen_bin=mesen_bin,
            rom_spec=rom_path,
            pad_path=args.pad,
            frames=args.frames,
            out_path=mesen_trace,
            ram_spec=args.ram,
            region=region,
            with_op=True,
            with_rd=True,
        )

        ratnes_cmd = [
            ratnes_bin, "run", rom_path,
            "--movie", rnm_path, "--force",
            "--frames", str(args.frames), "--trace",
        ]
        proc = subprocess.Popen(ratnes_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            assert proc.stdout is not None
            with open(mesen_trace, "r", encoding="utf-8") as fm:
                res = compare_streams(
                    iter_trace(proc.stdout, collapse_dma_stalls=True),
                    iter_trace(fm, collapse_dma_stalls=True),
                    region=region,
                    align_window=args.align_window,
                    nmi_vec=nmi_vec,
                    irq_vec=irq_vec,
                )
        finally:
            proc.terminate()
            proc.wait(timeout=10)

    if args.json:
        print(json.dumps(res.to_dict(), indent=2))
    else:
        print(f"classification: {res.classification}")
        print(f"summary: {res.summary}")
    return 0


def _cmd_batch_ratnes(args: argparse.Namespace) -> int:
    """Run inside `tools/builder.sh run`: stream ratnes traces for a manifest of jobs.

    For each job, writes a JSON summary and, if requested, captures the matching
    slice of lines around the job's `start_frame`..`frames` (plus `head_count`
    lines from frame 0) into a single gzipped tar stream on stdout.
    """
    ratnes_bin = args.ratnes or os.environ.get("RATNES", "/work/build/ratnes-fast")
    with open(args.manifest, "r", encoding="utf-8") as f:
        jobs = json.load(f)

    # Track frame index in a stream of ratnes trace lines by watching scanline
    # cross from <241 to >=241 (start of vertical blank, where Nes::run_frame ends).
    def _stream_slice(
        proc_stdout: io.TextIOBase,
        out_fp: io.BytesIO,
        start_frame: int,
        end_frame: int,
        head_count: int,
        max_lines: int,
    ) -> int:
        frame = 0
        prev_sl = 0
        total = 0
        kept = 0
        for line in proc_stdout:
            # Fast scanline extract without full regex on skipped frames.
            pidx = line.find("PPU:")
            if pidx != -1:
                comma = line.find(",", pidx + 4)
                if comma != -1:
                    try:
                        sl = int(line[pidx + 4 : comma])
                    except ValueError:
                        sl = prev_sl
                    if prev_sl < 241 and sl >= 241:
                        frame += 1
                    prev_sl = sl
            total += 1
            if frame >= end_frame:
                break
            if (frame == 0 and total <= head_count) or (frame >= start_frame):
                out_fp.write(line.encode("utf-8"))
                kept += 1
                if max_lines and kept >= max_lines:
                    break
        return kept

    with tarfile.open(fileobj=sys.stdout.buffer, mode="w|gz") as tf:
        results: List[dict] = []
        for job in jobs:
            jid = job["id"]
            rom_spec = job["builder_rom"]
            frames = int(job["frames"])
            start_frame = int(job.get("start_frame", 0))
            head_count = int(job.get("head_count", 250))
            max_lines = int(job.get("max_lines", 0))
            alignment = int(job.get("alignment", 0))
            ram_spec = job.get("ram", "fill:00")
            region = job.get("region", "ntsc")
            pad_path = job.get("pad_path")
            pad_lines = job.get("pad_lines")

            with tempfile.TemporaryDirectory(prefix="td_batch_") as td:
                try:
                    rom_path, _ = _extract_rom(rom_spec, td)
                except FileNotFoundError as exc:
                    results.append({"id": jid, "kept_lines": 0, "bytes": 0, "stderr": f"missing: {exc}"})
                    continue
                if pad_path and os.path.exists(pad_path):
                    pad, _ = common.read_pad_file(pad_path)
                elif pad_lines:
                    pad = common.parse_pad_text("\n".join(pad_lines) + "\n")
                else:
                    pad = common.PadFile({}, [])
                rnm_path = os.path.join(td, "in.rnm")
                with open(rnm_path, "w", encoding="utf-8") as rf:
                    rf.write(make_rnm_movie(pad, region=region, ram_spec=ram_spec, alignment=alignment, frames=frames))

                cmd = [
                    ratnes_bin, "run", rom_path,
                    "--movie", rnm_path, "--force",
                    "--frames", str(frames), "--trace",
                ]
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                buf = io.BytesIO()
                err_txt = ""
                try:
                    assert proc.stdout is not None
                    kept = _stream_slice(proc.stdout, buf, start_frame, frames, head_count, max_lines)
                finally:
                    proc.terminate()
                    try:
                        _, err_txt = proc.communicate(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        _, err_txt = proc.communicate()

                data = buf.getvalue()
                ti = tarfile.TarInfo(name=f"{jid}.ratnes.trace")
                ti.size = len(data)
                tf.addfile(ti, io.BytesIO(data))
                results.append({"id": jid, "kept_lines": kept, "bytes": len(data), "stderr": err_txt.strip()})

        meta_bytes = (json.dumps(results, indent=2) + "\n").encode("utf-8")
        mi = tarfile.TarInfo(name="_manifest_results.json")
        mi.size = len(meta_bytes)
        tf.addfile(mi, io.BytesIO(meta_bytes))
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="tracediff", description="Instruction-level trace aligner and classifier.")
    sub = p.add_subparsers(dest="cmd", required=True)

    pc = sub.add_parser("compare", help="Compare two instruction trace files (plain or .gz).")
    pc.add_argument("trace_a", help="First trace (e.g. ratnes).")
    pc.add_argument("trace_b", help="Second trace (e.g. Mesen).")
    pc.add_argument("--rom", default=None, help="Optional ROM image (.nes/.zip) for interrupt vectors.")
    pc.add_argument("--region", default="auto", choices=("auto", "ntsc", "pal", "dendy"))
    pc.add_argument("--align-window", type=int, default=200)
    pc.add_argument("--no-collapse-dma", action="store_true", help="Do not collapse consecutive RDY-low DMA halt lines.")
    pc.add_argument("--json", action="store_true")
    pc.set_defaults(func=_cmd_compare)

    pm = sub.add_parser("mesen", help="Capture an instruction trace from Mesen 2.1.1.")
    pm.add_argument("rom")
    pm.add_argument("pad", nargs="?", default=None)
    pm.add_argument("--out", required=True, help="Output file or '-' for stdout.")
    pm.add_argument("--mesen", default=None)
    pm.add_argument("--frames", type=int, required=True)
    pm.add_argument("--start-frame", type=int, default=0)
    pm.add_argument("--head-count", type=int, default=0)
    pm.add_argument("--input-offset", type=int, default=0)
    pm.add_argument("--ram", default="fill:00")
    pm.add_argument("--region", default="auto", choices=("auto", "ntsc", "pal", "dendy"))
    pm.add_argument("--no-op", action="store_true")
    pm.add_argument("--with-rd", action="store_true")
    pm.add_argument("--digest-out", default=None)
    pm.set_defaults(func=_cmd_mesen)

    pr = sub.add_parser("run", help="Run a ROM in both Mesen and ratnes (local) and compare.")
    pr.add_argument("rom")
    pr.add_argument("pad", nargs="?", default=None)
    pr.add_argument("--frames", type=int, required=True)
    pr.add_argument("--alignment", type=int, default=0)
    pr.add_argument("--ram", default="fill:00")
    pr.add_argument("--region", default="auto", choices=("auto", "ntsc", "pal", "dendy"))
    pr.add_argument("--align-window", type=int, default=200)
    pr.add_argument("--ratnes", default=None)
    pr.add_argument("--mesen", default=None)
    pr.add_argument("--json", action="store_true")
    pr.set_defaults(func=_cmd_run)

    pb = sub.add_parser("batch-ratnes", help="Run a manifest of ratnes instruction traces to a tar.gz on stdout.")
    pb.add_argument("manifest")
    pb.add_argument("--ratnes", default=None)
    pb.set_defaults(func=_cmd_batch_ratnes)

    args = p.parse_args(argv)
    return args.func(args)
