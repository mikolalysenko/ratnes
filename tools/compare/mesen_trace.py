#!/usr/bin/env python3
"""Produce a RAM trace from Mesen 2.1.1 via --testrunner and mesen/trace.lua.

Explicitly sets all relevant --nes.* configuration switches on the command line
(never trusting settings.json defaults) and records them in NAME.ramtrace.json.
Every run starts from its own empty Mesen home folder (mesen_home.py), so no
battery save or other state from an earlier run reaches it.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from typing import Dict, List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import common  # noqa: E402
import mesen_home  # noqa: E402

TRACE_LUA = os.path.join(SCRIPT_DIR, "mesen", "trace.lua")

REGION_MAP = {
    "ntsc": "Ntsc",
    "pal": "Pal",
    "dendy": "Dendy",
    "auto": "Auto",
}


# Named starting states for `--mesen-start`. A start is (PPU dot, CPU cycle
# count) and optionally (DMC bits left, DMC timer), written into Mesen with
# emu.setState once, as the first instruction at the reset vector executes.
# Mesen 2.1.1's own start there is dot 25 of scanline 0 with cycle count 7, 8 bits
# and timer 419. Dot 24 with count 8 is ratnes's default power-on: from there both give the same
# RAM in every frame of the movies tried (docs/compare-sweep.md, Section 0.9). It was dot 25 until
# reads of $2002 got their own master clock in ratnes (docs/pinning.md, "The CPU's cycle among the
# dots"), and dot 19 while ratnes started its picture six dots too early
# (`nes::clock::RELEASE_LEAD`). Traces taken at 25/8 match `power-on.dot-offset 1` now, and Mesen's
# own start is `power-on.get-first 1` with `power-on.dot-offset 1`. The DMC timer is ratnes's
# power-on value (1023, crates/apu/src/dmc.rt) less the seven cycles of the reset sequence; without
# it the samples of a game come at other times. It is a
# measured correspondence between two emulators' numbering, not a hardware
# state: another emulator is not hardware. A reset inside a movie puts Mesen's clocks back to
# its own start, 25/7, wherever they stood (NesCpu::Reset and NesPpu::Reset set both master clocks
# to 0). ratnes matches that with `--reset-dot-offset 1` and a reset in the right half of an APU
# cycle (sweep/beside.py); each emulator keeps its own DMC phase after it.
MESEN_START_PRESETS = {
    "ratnes": (24, 8, 8, 1016),
}


# Mesen 2.1.1 resets only at the end of a frame, at the start of scanline 240, at the end
# of the frame in which the script's emu.reset() was latched by an input poll; so a reset
# requested on pad line k - L takes effect at the end of frame k - L + 1. FCEUX applies an
# .fm2 reset at the start of its frame k, which begins at scanline 240 of the frame before
# (lead 2); BizHawk latches a .bk2 reset on frame k and applies it at the start of frame
# k + 1, at vblank (lead 1, one scanline earlier). ratnes_trace.py pulls /RST low at the
# same scanline-240 points (its --reset-point). tests/test_compare.py TestMesenResetLead;
# docs/compare-sweep.md Section 0.3.
DEFAULT_RESET_LEAD = 2
RESET_LEAD_BY_FORMAT = {"fm2": 2, "bk2": 1}


def reset_lead_for(pad: common.PadFile) -> int:
    """The lead that resets Mesen where the movie's own emulator resets (from the pad's
    `format` header; DEFAULT_RESET_LEAD when the header is absent or unknown)."""
    return RESET_LEAD_BY_FORMAT.get(pad.headers.get("format", "").lower(), DEFAULT_RESET_LEAD)

# How the console's /RST reaches the PPU, named as ratnes's own --reset-wiring names it
# (docs/nondeterminism.md). Mesen's NES-001 setting restarts the PPU at the top of the
# picture on a reset (NesPpu::Reset); with nes.disablePpuReset the PPU keeps running,
# as on the Famicom and the NES-101. https://www.nesdev.org/wiki/PPU_power_up_state
RESET_WIRINGS = {"front-loader": "false", "ignored": "true"}


def parse_mesen_start(spec: Optional[str]) -> Optional[Tuple[int, ...]]:
    """Parse `DOT/CYCLES`, `DOT/CYCLES/BITS/TIMER` or a preset name; None or "" means Mesen's
    own start. BITS and TIMER set the DMC output unit's phase: the bits left in its byte and
    the CPU cycles left in the bit."""
    if spec is None:
        return None
    text = str(spec).strip()
    if text in ("", "mesen", "default"):
        return None
    if text in MESEN_START_PRESETS:
        return MESEN_START_PRESETS[text]
    parts = text.split("/")
    if len(parts) not in (2, 4) or not all(p.strip().isdigit() for p in parts):
        raise ValueError("Mesen start must be DOT/CYCLES, DOT/CYCLES/BITS/TIMER or one of "
                         f"{sorted(MESEN_START_PRESETS)}, got {spec!r}")
    values = tuple(int(p) for p in parts)
    if values[0] > 340:
        raise ValueError(f"Mesen start dot must be 0..340, got {values[0]}")
    if len(values) == 4 and not 1 <= values[2] <= 8:
        raise ValueError(f"Mesen start needs 1 to 8 DMC bits, got {values[2]}")
    return values


def mesen_start_env(start: Optional[Tuple[int, ...]]) -> str:
    """The RATNES_MESEN_START value the Lua scripts read ("" = no intervention)."""
    return "" if start is None else "/".join(str(v) for v in start)


def _mesen_ram_state(ram_spec: str) -> str:
    kind, byte = common.parse_ram_init(ram_spec)
    if kind == "fill" and byte == 0x00:
        return "AllZeros"
    if kind == "fill" and byte == 0xFF:
        return "AllOnes"
    raise ValueError(
        f"Mesen supports only fill:00 (AllZeros) or fill:ff (AllOnes), got {ram_spec!r}"
    )


def build_mesen_settings(region: str, ram_spec: str, reset_wiring: str = "front-loader") -> Dict[str, str]:
    """Explicit --nes.* settings passed to Mesen 2.1.1 --testrunner."""
    if reset_wiring not in RESET_WIRINGS:
        raise ValueError(f"reset wiring must be one of {sorted(RESET_WIRINGS)}, got {reset_wiring!r}")
    mesen_region = REGION_MAP[region.lower()]
    mesen_ram = _mesen_ram_state(ram_spec)
    return {
        "nes.region": mesen_region,
        "nes.ramPowerOnState": mesen_ram,
        "nes.randomizeCpuPpuAlignment": "false",
        "nes.randomizeMapperPowerOnState": "false",
        "nes.consoleType": "Nes001",
        "nes.disablePpuReset": RESET_WIRINGS[reset_wiring],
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
    mesen_start: Optional[str] = None,
    reset_lead: Optional[int] = None,
    reset_wiring: str = "front-loader",
) -> dict:
    """`reset_lead` requests each pad reset that many frames early (see trace.lua;
    None: reset_lead_for the pad); `reset_wiring` is a key of RESET_WIRINGS."""
    t0 = time.monotonic()
    start = parse_mesen_start(mesen_start)
    if reset_lead is not None and reset_lead < 0:
        raise ValueError("reset_lead must not be negative")
    rom_bytes, rom_name, rom_sha1 = common.load_rom_spec(rom_spec)
    pad, pad_sha1 = common.read_pad_file(pad_path)
    if reset_lead is None:
        reset_lead = reset_lead_for(pad)
    n_frames = frames_override if frames_override is not None else len(pad.frames)
    if n_frames <= 0:
        raise ValueError("number of frames must be positive")

    if region == "auto":
        region_eff = common.rom_header_region(rom_bytes)
    else:
        region_eff = region.lower()

    settings = build_mesen_settings(region_eff, ram_spec, reset_wiring)

    with tempfile.TemporaryDirectory(prefix="mesen_trace_") as tmp:
        if rom_spec.lower().endswith(".nes") and os.path.isfile(rom_spec):
            rom_path = rom_spec
        else:
            rom_path = os.path.join(tmp, os.path.basename(rom_name) or "game.nes")
            with open(rom_path, "wb") as f:
                f.write(rom_bytes)

        raw_out = os.path.join(tmp, "trace.bin")
        log_out = os.path.join(tmp, "trace.log")

        env = os.environ.copy()
        env["RATNES_TRACE_OUT"] = raw_out
        env["RATNES_TRACE_PAD"] = os.path.abspath(pad_path)
        env["RATNES_TRACE_FRAMES"] = str(n_frames)
        env["RATNES_TRACE_OFFSET"] = str(input_offset)
        env["RATNES_TRACE_LOG"] = log_out
        env["RATNES_MESEN_START"] = mesen_start_env(start)
        env["RATNES_MESEN_RESET_LEAD"] = str(reset_lead)

        with mesen_home.isolated_mesen(mesen_bin) as run_bin:
            cmd = [run_bin, "--testrunner"]
            if timeout is not None:
                cmd.append(f"--timeout={max(1, int(timeout))}")
            for k, v in settings.items():
                cmd.append(f"--{k}={v}")
            cmd.extend([TRACE_LUA, rom_path])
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
        "mesen_start": mesen_start_env(start) or "mesen default",
        "mesen_home": "isolated (new empty home per run)",
        "mesen_reset_lead": reset_lead,
        "reset_wiring": reset_wiring,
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
    p.add_argument("--mesen-start", default=None,
                   help="Set Mesen's PPU dot and CPU cycle count at the first reset-vector "
                        "instruction: DOT/CYCLES, or 'ratnes' for the start that matches "
                        "ratnes's default power-on (default: Mesen's own start)")
    p.add_argument("--reset-lead", type=int, default=None,
                   help="Request each pad reset this many frames early (Mesen applies a Lua "
                        "reset request at the end of the frame after the request; default: "
                        "2 for .fm2 pads, 1 for .bk2)")
    p.add_argument("--reset-wiring", default="front-loader", choices=sorted(RESET_WIRINGS),
                   help="Whether a reset restarts the PPU at the top of the picture "
                        "(front-loader, NES-001) or leaves it running (ignored)")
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
        mesen_start=args.mesen_start,
        reset_lead=args.reset_lead,
        reset_wiring=args.reset_wiring,
    )
    print(f"mesen_trace: {args.out}.ramtrace.gz ({args.frames or 'pad'} frames, {meta['elapsed_seconds']}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
