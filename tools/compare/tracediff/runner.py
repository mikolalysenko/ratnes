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
from typing import Dict, List, Optional, Sequence, Set, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
COMPARE_DIR = os.path.dirname(SCRIPT_DIR)
if COMPARE_DIR not in sys.path:
    sys.path.insert(0, COMPARE_DIR)

import common  # noqa: E402
import mesen_home  # noqa: E402
import mesen_trace  # noqa: E402
import ratnes_trace  # noqa: E402
from . import blocks  # noqa: E402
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
    reset_frames: Optional[Set[int]] = None,
    reset_cycles: Sequence[Tuple[int, int, int]] = (),
    get_first: Optional[int] = None,
    dot_offset: Optional[int] = None,
) -> str:
    """Serialize a PadFile into a valid `.rnm` version 1 movie for `ratnes run --movie`.

    `reset_frames` and `reset_cycles` (cycle, pad0, pad1) place the resets as
    `ratnes_trace.reset_events` found them; without them each one starts its line's frame."""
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
    if get_first is not None:
        lines.append(f"power-on.get-first {get_first}")
    if dot_offset is not None:
        lines.append(f"power-on.dot-offset {dot_offset}")
    lines.extend(["port0 gamepad", "port1 gamepad", "port2 none"])

    n = frames if frames is not None else len(pad.frames)
    for i in range(n):
        fr = pad.frames[i] if i < len(pad.frames) else common.PadFrame(0, 0, False)
        flags = "r" if (fr.reset if reset_frames is None else i in reset_frames) else "."
        p0 = common.format_pad_byte(fr.pad0)
        p1 = common.format_pad_byte(fr.pad1)
        lines.append(f"f {flags} {p0} {p1}")
    for cycle, pad0, pad1 in reset_cycles:
        pads = f"{common.format_pad_byte(pad0)} {common.format_pad_byte(pad1)}"
        lines += [f"e {cycle} r {pads}", f"e {cycle + 1} . {pads}"]
    return "\n".join(lines) + "\n"


def _write_movie(path: str, ratnes_bin: str, rom_path: str, pad: common.PadFile, region: str, ram_spec: str,
                 alignment: int, frames: int, get_first: Optional[int] = None,
                 dot_offset: Optional[int] = None) -> None:
    """The movie of a pad file with its resets where the movie's emulator had them, which is
    where Mesen's side of a trace has them too (`ratnes_trace.RESET_POINTS`)."""
    where = {"region": region, "ram_spec": ram_spec, "alignment": alignment,
             "get_first": get_first, "dot_offset": dot_offset}
    whole: Set[int] = set()
    late: List[Tuple[int, int, int]] = []
    if any(fr.reset for fr in pad.frames[: frames + 1]):
        with open(path, "w", encoding="utf-8") as f:
            f.write(make_rnm_movie(common.PadFile({}, []), frames=0, **where))
        whole, late = ratnes_trace.reset_events(ratnes_bin, rom_path, pad, frames, region, path)
    with open(path, "w", encoding="utf-8") as f:
        f.write(make_rnm_movie(pad, frames=frames, reset_frames=whole, reset_cycles=late, **where))


def _build_mesen_settings(region: str, ram_spec: str, reset_wiring: str = "front-loader") -> Dict[str, str]:
    if reset_wiring not in mesen_trace.RESET_WIRINGS:
        raise ValueError(f"reset wiring must be one of {sorted(mesen_trace.RESET_WIRINGS)}, got {reset_wiring!r}")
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
        "nes.disablePpuReset": mesen_trace.RESET_WIRINGS[reset_wiring],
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
    mesen_start: Optional[str] = None,
    reset_lead: Optional[int] = None,
    reset_wiring: str = "front-loader",
    blocks_out: Optional[str] = None,
    block_insns: int = blocks.BLOCK_INSNS,
    block_fields: str = "full",
) -> None:
    """Capture a Mesen instruction trace. Mesen runs from a new, empty home
    folder (mesen_home.py), so no save or workspace of an earlier run reaches it.
    `mesen_start` is DOT/CYCLES or a preset name (mesen_trace.parse_mesen_start);
    `reset_lead` requests each pad reset that many frames early (mesen_exec.lua; None:
    mesen_trace.reset_lead_for the pad); `reset_wiring` is a key of mesen_trace.RESET_WIRINGS."""
    start = mesen_trace.parse_mesen_start(mesen_start)
    if reset_lead is not None and reset_lead < 0:
        raise ValueError("reset_lead must not be negative")
    if reset_lead is None:
        if pad_path:
            reset_lead = mesen_trace.reset_lead_for(common.read_pad_file(pad_path)[0])
        else:
            reset_lead = mesen_trace.DEFAULT_RESET_LEAD
    with tempfile.TemporaryDirectory(prefix="tracediff_mesen_") as td:
        rom_path, rom_bytes = _extract_rom(rom_spec, td)
        region_eff = common.rom_header_region(rom_bytes) if region == "auto" else region.lower()
        settings = _build_mesen_settings(region_eff, ram_spec, reset_wiring)

        env = os.environ.copy()
        env["RATNES_MESEN_START"] = mesen_trace.mesen_start_env(start)
        env["RATNES_MESEN_RESET_LEAD"] = str(reset_lead)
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
        if blocks_out:
            env["RATNES_TRACE_BLOCKS_OUT"] = blocks_out
            env["RATNES_TRACE_BLOCK_INSNS"] = str(block_insns)
            if block_fields not in blocks.FIELDS:
                raise ValueError(f"block_fields must be one of {blocks.FIELDS}, got {block_fields!r}")
            env["RATNES_TRACE_BLOCK_FIELDS"] = block_fields
        else:
            env.pop("RATNES_TRACE_DIGEST_OUT", None)

        with mesen_home.isolated_mesen(mesen_bin) as run_bin:
            cmd = [run_bin, "--testrunner"]
            if timeout is not None:
                cmd.append(f"--timeout={max(1, int(timeout))}")
            for k, v in settings.items():
                cmd.append(f"--{k}={v}")
            cmd.extend([MESEN_EXEC_LUA, rom_path])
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
        blocks_out=args.blocks_out,
        block_insns=args.block_insns,
        block_fields=args.block_fields,
        timeout=args.timeout,
        mesen_start=args.mesen_start,
        reset_lead=args.reset_lead,
        reset_wiring=args.reset_wiring,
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
        _write_movie(rnm_path, ratnes_bin, rom_path, pad, region, args.ram, args.alignment, args.frames)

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

        # --region: the movie says which region to run, and ratnes refuses a movie whose
        # region differs from the ROM header's unless the region is passed explicitly.
        ratnes_cmd = [
            ratnes_bin, "run", rom_path,
            "--movie", rnm_path, "--force", "--region", region.lower(),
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

    def _stream_blocks(proc_stdout: io.TextIOBase, out_fp: io.BytesIO, end_frame: int, block_insns: int,
                       block_fields: str = "full") -> int:
        """Block digests (blocks.py) of frames 0..end_frame, frames counted as in _stream_slice."""
        digest = blocks.BlockDigest(block_insns, block_fields)
        frame = 0
        prev = None
        for rec in iter_trace(proc_stdout, collapse_dma_stalls=True):
            if prev is not None and prev.scanline < 241 <= rec.scanline:
                frame += 1
            prev = rec
            if frame >= end_frame:
                break
            digest.add(rec.pc, rec.a, rec.x, rec.y, rec.p, rec.sp, rec.cyc, frame)
        out_fp.write(blocks.format_blocks(digest.blocks).encode("utf-8"))
        return len(digest.blocks)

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
            block_insns = int(job.get("block_insns", 0))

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
                _write_movie(rnm_path, ratnes_bin, rom_path, pad, region, ram_spec, alignment, frames,
                             job.get("get_first"), job.get("dot_offset"))

                cmd = [
                    ratnes_bin, "run", rom_path,
                    "--movie", rnm_path, "--force", "--region", region.lower(),
                    "--frames", str(frames), "--trace",
                ]
                if job.get("reset_dot_offset") is not None:
                    cmd += ["--reset-dot-offset", str(job["reset_dot_offset"])]
                if job.get("unexpected_dmc_reload") is not None:
                    cmd += ["--power-on-unexpected-dmc-reload", str(job["unexpected_dmc_reload"])]
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                buf = io.BytesIO()
                err_txt = ""
                try:
                    assert proc.stdout is not None
                    if block_insns:
                        kept = _stream_blocks(proc.stdout, buf, frames, block_insns,
                                              job.get("block_fields", "full"))
                    else:
                        kept = _stream_slice(proc.stdout, buf, start_frame, frames, head_count, max_lines)
                finally:
                    proc.terminate()
                    try:
                        _, err_txt = proc.communicate(timeout=10)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        _, err_txt = proc.communicate()

                data = buf.getvalue()
                suffix = "blocks" if block_insns else "trace"
                ti = tarfile.TarInfo(name=f"{jid}.ratnes.{suffix}")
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
    pm.add_argument("--blocks-out", default=None,
                    help="Write a block digest (tracediff/blocks.py) per --block-insns instructions")
    pm.add_argument("--block-insns", type=int, default=blocks.BLOCK_INSNS)
    pm.add_argument("--block-fields", choices=blocks.FIELDS, default="full",
                    help="full: PC, registers and cycles per instruction; pc: the PC alone (much faster in Mesen)")
    pm.add_argument("--timeout", type=int, default=300, help="Mesen wall-clock limit in seconds")
    pm.add_argument("--mesen-start", default=None,
                    help="DOT/CYCLES at the first reset-vector instruction, or 'ratnes' "
                         "(default: Mesen's own start)")
    pm.add_argument("--reset-lead", type=int, default=None,
                    help="Request each pad reset this many frames early (default: 2 for .fm2 "
                         "pads, 1 for .bk2)")
    pm.add_argument("--reset-wiring", default="front-loader", choices=sorted(mesen_trace.RESET_WIRINGS),
                    help="front-loader: a reset restarts the PPU at the top of the picture; "
                         "ignored: the PPU keeps running")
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
