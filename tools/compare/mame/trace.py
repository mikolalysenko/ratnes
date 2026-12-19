#!/usr/bin/env python3
"""Run MAME headlessly on a NES ROM and emit ramtrace-1 (.ramtrace.gz + .ramtrace.json)."""

import argparse
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Optional, Tuple

EXPECTED_RECORD_SIZE = 2048


def sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def count_pad_lines(pad_path: Path) -> int:
    n = 0
    with pad_path.open("r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if s and not s.startswith("#"):
                n += 1
    return n


def prepare_rom(rom_path: Path, scratch_dir: Path) -> Tuple[Path, str]:
    """Return a .nes file path (extracting from .zip if needed) and SHA-1 of the .nes file."""
    if rom_path.suffix.lower() == ".zip":
        with zipfile.ZipFile(rom_path, "r") as zf:
            nes_members = [m for m in zf.namelist() if m.lower().endswith(".nes")]
            if not nes_members:
                raise SystemExit(f"error: no .nes file inside zip: {rom_path}")
            member = nes_members[0]
            data = zf.read(member)
        out = scratch_dir / Path(member).name
        out.write_bytes(data)
        return out, hashlib.sha1(data).hexdigest()
    return rom_path.resolve(), sha1_file(rom_path)


def resolve_mame_binary(explicit: Optional[str]) -> str:
    if explicit:
        return os.path.expanduser(explicit)
    env_bin = os.environ.get("RATNES_REF_MAME")
    if env_bin:
        return os.path.expanduser(env_bin)
    found = shutil.which("mame")
    if found:
        return found
    raise SystemExit("error: mame not found on PATH; pass --mame or set RATNES_REF_MAME")


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Dump per-frame NES internal RAM ($0000-$07FF) from MAME in ramtrace-1 format."
    )
    parser.add_argument("rom", help="Path to a .nes or .zip ROM image")
    parser.add_argument("pad", nargs="?", default=None, help="Optional .pad input file")
    parser.add_argument(
        "-o",
        "--out",
        required=True,
        help="Output base name (writes <out>.ramtrace.gz and <out>.ramtrace.json)",
    )
    parser.add_argument(
        "--frames",
        type=int,
        default=None,
        help="Number of frames to capture (default: pad line count, or 120 with no pad file)",
    )
    parser.add_argument(
        "--input-offset",
        type=int,
        default=0,
        help="Pad alignment D: pad line k is applied to MAME frame k+D (default: 0)",
    )
    parser.add_argument(
        "--region",
        choices=("ntsc", "pal"),
        default="ntsc",
        help="MAME driver region: ntsc (nes) or pal (nespal)",
    )
    parser.add_argument(
        "--mame",
        default=None,
        help="Path to mame binary (defaults to $RATNES_REF_MAME or 'mame' on PATH)",
    )
    parser.add_argument(
        "--seconds-to-run",
        type=int,
        default=None,
        help="Optional safety timeout passed to MAME -seconds_to_run",
    )
    parser.add_argument(
        "--work-dir",
        default=None,
        help="Directory for MAME scratch files (cfg/, nvram/, unzipped ROM); defaults to a temp dir",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Pass -verbose to MAME and print MAME stderr/stdout on exit",
    )
    args = parser.parse_args()

    rom_path = Path(os.path.expanduser(args.rom))
    if not rom_path.is_file():
        raise SystemExit(f"error: ROM not found: {rom_path}")

    pad_path: Optional[Path] = None
    pad_sha1: Optional[str] = None
    pad_lines = 0
    if args.pad:
        pad_path = Path(os.path.expanduser(args.pad)).resolve()
        if not pad_path.is_file():
            raise SystemExit(f"error: pad file not found: {pad_path}")
        pad_sha1 = sha1_file(pad_path)
        pad_lines = count_pad_lines(pad_path)

    frames = args.frames if args.frames is not None else (pad_lines if pad_lines > 0 else 120)
    if frames <= 0:
        raise SystemExit("error: --frames must be positive")

    mame_bin = resolve_mame_binary(args.mame)
    lua_script = Path(__file__).resolve().with_name("trace.lua")
    out_base = Path(os.path.expanduser(args.out))
    out_base.parent.mkdir(parents=True, exist_ok=True)
    trace_gz = Path(f"{out_base}.ramtrace.gz")
    trace_json = Path(f"{out_base}.ramtrace.json")

    machine = "nes" if args.region == "ntsc" else "nespal"

    temp_ctx = None
    if args.work_dir:
        work_dir = Path(os.path.expanduser(args.work_dir))
        work_dir.mkdir(parents=True, exist_ok=True)
        scratch = work_dir
    else:
        temp_ctx = tempfile.TemporaryDirectory(prefix="ratnes-mame-")
        scratch = Path(temp_ctx.name)

    try:
        cart_path, rom_sha1 = prepare_rom(rom_path, scratch)
        raw_out = scratch / "ram.bin"
        lua_log = scratch / "lua_log.json"

        env = os.environ.copy()
        env["RATNES_MAME_OUT"] = str(raw_out)
        env["RATNES_MAME_LOG"] = str(lua_log)
        env["RATNES_MAME_FRAMES"] = str(frames)
        env["RATNES_MAME_INPUT_OFFSET"] = str(args.input_offset)
        if pad_path is not None:
            env["RATNES_MAME_PAD"] = str(pad_path)
        else:
            env.pop("RATNES_MAME_PAD", None)

        cmd = [
            mame_bin,
            machine,
            "-cart",
            str(cart_path),
            "-video",
            "none",
            "-sound",
            "none",
            "-nothrottle",
            "-skip_gameinfo",
            "-autoboot_delay",
            "0",
            "-autoboot_script",
            str(lua_script),
        ]
        if args.seconds_to_run is not None:
            cmd.extend(["-seconds_to_run", str(args.seconds_to_run)])
        if args.verbose:
            cmd.append("-verbose")

        proc = subprocess.run(
            cmd,
            cwd=str(scratch),
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )

        if args.verbose:
            if proc.stdout:
                sys.stderr.write(proc.stdout)
            if proc.stderr:
                sys.stderr.write(proc.stderr)

        lua_info = {}
        if lua_log.is_file():
            lua_info = json.loads(lua_log.read_text(encoding="utf-8"))

        if proc.returncode != 0 or not lua_info.get("ok", False):
            sys.stderr.write(f"error: MAME failed (rc={proc.returncode}, lua={lua_info})\n")
            if not args.verbose and proc.stderr:
                sys.stderr.write(proc.stderr)
            if not args.verbose and proc.stdout:
                sys.stderr.write(proc.stdout)
            return 1

        if not raw_out.is_file():
            sys.stderr.write("error: MAME exited ok but produced no RAM dump file\n")
            return 1

        raw = raw_out.read_bytes()
        expected = frames * EXPECTED_RECORD_SIZE
        if len(raw) != expected:
            sys.stderr.write(
                f"error: expected {expected} bytes ({frames} frames), got {len(raw)} bytes\n"
            )
            return 1

        with gzip.open(trace_gz, "wb") as gz:
            gz.write(raw)

        meta = {
            "format": "ramtrace-1",
            "emulator": "mame",
            "version": lua_info.get("mame_version", "unknown"),
            "rom_sha1_file": rom_sha1,
            "pad_sha1": pad_sha1,
            "frames": frames,
            "sample_point": "emu.add_machine_frame_notifier (end of MAME video frame)",
            "input_offset": args.input_offset,
            "power_on": {
                "ram": "00 ff alternating (nes_state::machine_start)",
                "ram_first16_observed": lua_info.get("power_on_ram_first16", ""),
                "alignment": "not modeled (scanline-level ppu2c0x)",
                "region": args.region,
            },
            "settings": {
                "machine": machine,
                "video": "none",
                "sound": "none",
                "nothrottle": True,
                "port1_found": lua_info.get("port1_found", False),
                "port2_found": lua_info.get("port2_found", False),
            },
        }
        trace_json.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        return 0
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()


if __name__ == "__main__":
    raise SystemExit(main())
