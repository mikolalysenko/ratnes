#!/usr/bin/env python3
"""Produce a RAM trace from Mesen 2.1.1 via --testrunner and mesen/trace.lua.

Explicitly sets all relevant --nes.* configuration switches on the command line
(never trusting settings.json defaults) and records them in NAME.ramtrace.json.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from typing import Dict, List, Optional

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import common  # noqa: E402

TRACE_LUA = os.path.join(SCRIPT_DIR, "mesen", "trace.lua")

REGION_MAP = {
    "ntsc": "Ntsc",
    "pal": "Pal",
    "dendy": "Dendy",
    "auto": "Auto",
}


def _mesen_ram_state(ram_spec: str) -> str:
    kind, byte = common.parse_ram_init(ram_spec)
    if kind == "fill" and byte == 0x00:
        return "AllZeros"
    if kind == "fill" and byte == 0xFF:
        return "AllOnes"
    raise ValueError(
        f"Mesen supports only fill:00 (AllZeros) or fill:ff (AllOnes), got {ram_spec!r}"
    )


def build_mesen_settings(region: str, ram_spec: str) -> Dict[str, str]:
    """Explicit --nes.* settings passed to Mesen 2.1.1 --testrunner."""
    mesen_region = REGION_MAP[region.lower()]
    mesen_ram = _mesen_ram_state(ram_spec)
    return {
        "nes.region": mesen_region,
        "nes.ramPowerOnState": mesen_ram,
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


def _parse_kv_log(path: str) -> Dict[str, str]:
    info: Dict[str, str] = {}
    if not os.path.exists(path):
        return info
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if "=" in line:
                k, v = line.split("=", 1)
                info[k] = v
    return info


def run_trace(
    mesen_bin: str,
    rom_spec: str,
    pad_path: str,
    out_prefix: str,
    frames_override: Optional[int] = None,
    input_offset: int = 0,
    ram_spec: str = "fill:00",
    region: str = "auto",
    timeout: Optional[float] = 300,
) -> dict:
    t0 = time.monotonic()
    rom_bytes, rom_name, rom_sha1 = common.load_rom_spec(rom_spec)
    pad, pad_sha1 = common.read_pad_file(pad_path)
    n_frames = frames_override if frames_override is not None else len(pad.frames)
    if n_frames <= 0:
        raise ValueError("number of frames must be positive")

    if region == "auto":
        region_eff = common.rom_header_region(rom_bytes)
    else:
        region_eff = region.lower()

    settings = build_mesen_settings(region_eff, ram_spec)

    with tempfile.TemporaryDirectory(prefix="mesen_trace_") as tmp:
        if rom_spec.lower().endswith(".nes") and os.path.isfile(rom_spec):
            rom_path = rom_spec
        else:
            rom_path = os.path.join(tmp, os.path.basename(rom_name) or "game.nes")
            with open(rom_path, "wb") as f:
                f.write(rom_bytes)

        raw_out = os.path.join(tmp, "trace.bin")
        log_out = os.path.join(tmp, "trace.log")

        cmd = [mesen_bin, "--testrunner"]
        if timeout is not None:
            cmd.append(f"--timeout={max(1, int(timeout))}")
        for k, v in settings.items():
            cmd.append(f"--{k}={v}")
        cmd.extend([TRACE_LUA, rom_path])

        env = os.environ.copy()
        env["RATNES_TRACE_OUT"] = raw_out
        env["RATNES_TRACE_PAD"] = os.path.abspath(pad_path)
        env["RATNES_TRACE_FRAMES"] = str(n_frames)
        env["RATNES_TRACE_OFFSET"] = str(input_offset)
        env["RATNES_TRACE_LOG"] = log_out

        proc = subprocess.run(
            cmd,
            env=env,
            capture_output=True,
            text=True,
            timeout=(timeout + 30 if timeout is not None else None),
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Mesen exited {proc.returncode}: stdout={proc.stdout!r} stderr={proc.stderr!r}"
            )
        if not os.path.exists(raw_out):
            raise RuntimeError(
                f"Mesen produced no trace file: stdout={proc.stdout!r} stderr={proc.stderr!r}"
            )
        with open(raw_out, "rb") as f:
            raw_frames = f.read()
        log_info = _parse_kv_log(log_out)

    elapsed = round(time.monotonic() - t0, 3)
    expected_len = n_frames * common.RAM_SIZE
    if len(raw_frames) != expected_len:
        raise RuntimeError(
            f"Mesen produced {len(raw_frames)} bytes, expected {expected_len}"
        )

    kind, byte = common.parse_ram_init(ram_spec)
    ram_label = f"fill:{(byte or 0):02x}"
    sl = log_info.get("first_sample_scanline", "241")
    dot = log_info.get("first_sample_dot", "0")
    power_on = {
        "ram": ram_label,
        "alignment": "fixed (RandomizeCpuPpuAlignment=false)",
        "mapper_power_on": "fixed (RandomizeMapperPowerOnState=false)",
        "region": log_info.get("region", settings["nes.region"]).lower(),
        "console_type": settings["nes.consoleType"],
    }
    metadata = {
        "emulator": "mesen",
        "version": "2.1.1",
        "rom_sha1_file": rom_sha1,
        "pad_sha1": pad_sha1,
        "sample_point": f"inputPolled (scanline {sl}, dot {dot}, before NMI)",
        "input_offset": input_offset,
        "power_on": power_on,
        "settings": settings,
        "elapsed_seconds": elapsed,
        "mesen_log": log_info,
    }
    common.write_ramtrace(out_prefix, raw_frames, metadata)
    return metadata


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Capture a RAM trace from Mesen 2.1.1.")
    p.add_argument("rom", help="ROM path (.nes, ZIP:member, or single-.nes .zip)")
    p.add_argument("pad", help="Input .pad file")
    p.add_argument("--out", required=True, help="Output prefix (writes .ramtrace.gz and .ramtrace.json)")
    p.add_argument("--mesen", default=common.env_path("RATNES_REF_MESEN", common.DEFAULT_REF_MESEN),
                   help="Path to Mesen executable (default: $RATNES_REF_MESEN)")
    p.add_argument("--frames", type=int, default=None, help="Override frame count (default: pad length)")
    p.add_argument("--input-offset", type=int, default=0,
                   help="Pad line k is applied to emulator frame k + D (default: 0)")
    p.add_argument("--ram", default="fill:00", help="Power-on RAM: fill:00 or fill:ff (default: fill:00)")
    p.add_argument("--region", default="auto", choices=("auto", "ntsc", "pal", "dendy"),
                   help="Region override (default: auto from iNES/NES 2.0 header)")
    p.add_argument("--timeout", type=float, default=300, help="Timeout in seconds (default: 300)")
    return p.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    meta = run_trace(
        mesen_bin=args.mesen,
        rom_spec=args.rom,
        pad_path=args.pad,
        out_prefix=args.out,
        frames_override=args.frames,
        input_offset=args.input_offset,
        ram_spec=args.ram,
        region=args.region,
        timeout=args.timeout,
    )
    print(f"mesen_trace: {args.out}.ramtrace.gz ({args.frames or 'pad'} frames, {meta['elapsed_seconds']}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
