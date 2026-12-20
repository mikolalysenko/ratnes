#!/usr/bin/env python3
"""Run a libretro NES core headlessly and emit ramtrace-1 (.ramtrace.gz + .ramtrace.json)."""

import argparse
import gzip
import hashlib
import json
import os
import platform
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Dict, List, Optional, Tuple

EXPECTED_RECORD_SIZE = 2048
SCRIPT_DIR = Path(__file__).resolve().parent
PINS_PATH = SCRIPT_DIR / "pins.json"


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


def lib_ext() -> str:
    return "dylib" if platform.system() == "Darwin" else "so"


def main() -> int:
    pins: Dict[str, dict] = json.loads(PINS_PATH.read_text(encoding="utf-8"))

    parser = argparse.ArgumentParser(
        description="Dump per-frame NES internal RAM ($0000-$07FF) from a libretro core in ramtrace-1 format."
    )
    parser.add_argument(
        "--core",
        required=True,
        help=f"Core name ({', '.join(pins.keys())}) or path to a *_libretro.{lib_ext()} library",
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
        help="Pad alignment D: pad line k is applied to core frame k+D (default: 0)",
    )
    parser.add_argument(
        "--opt",
        action="append",
        default=[],
        metavar="KEY=VAL",
        help="Override a libretro core option (repeatable)",
    )
    parser.add_argument(
        "--no-default-opts",
        action="store_true",
        help="Do not apply default_opts from pins.json (use the core's own defaults)",
    )
    parser.add_argument(
        "--libretro-dir",
        default=None,
        help="Directory built by build.sh (defaults to $RATNES_LIBRETRO_DIR or ~/.cache/ratnes/work/mame/libretro)",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Path to compiled host binary (defaults to <libretro-dir>/host)",
    )
    parser.add_argument(
        "--wram-out",
        default=None,
        help="Optional output path for final $6000-$7FFF WRAM/save RAM (8192 bytes, if exposed)",
    )
    parser.add_argument(
        "--vram-out",
        default=None,
        help="Optional output path for final 2048-byte nametable RAM (if exposed)",
    )
    parser.add_argument(
        "--blargg-reset",
        action="store_true",
        help="Honor blargg's $6000=$81 reset request via retro_reset() after ~7 frames",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print host stderr (env callbacks and core option answers)",
    )
    args = parser.parse_args()

    lr_dir = Path(
        os.path.expanduser(
            args.libretro_dir
            or os.environ.get("RATNES_LIBRETRO_DIR")
            or "~/.cache/ratnes/work/mame/libretro"
        )
    )
    host_bin = Path(os.path.expanduser(args.host)) if args.host else (lr_dir / "host")
    if not host_bin.is_file():
        raise SystemExit(f"error: host binary not found: {host_bin} (run build.sh first)")

    pin_info: Optional[dict] = None
    core_name = args.core
    if args.core in pins:
        pin_info = pins[args.core]
        core_path = lr_dir / "cores" / f"{pin_info['core']}.{lib_ext()}"
    else:
        core_path = Path(os.path.expanduser(args.core))
        core_name = core_path.stem
    if not core_path.is_file():
        raise SystemExit(f"error: core library not found: {core_path} (run build.sh first)")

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

    opts: Dict[str, str] = {}
    if pin_info and not args.no_default_opts:
        opts.update(pin_info.get("default_opts", {}))
    for item in args.opt:
        if "=" not in item:
            raise SystemExit(f"error: --opt expects KEY=VAL, got {item}")
        k, v = item.split("=", 1)
        opts[k] = v

    out_base = Path(os.path.expanduser(args.out))
    out_base.parent.mkdir(parents=True, exist_ok=True)
    trace_gz = Path(f"{out_base}.ramtrace.gz")
    trace_json = Path(f"{out_base}.ramtrace.json")

    with tempfile.TemporaryDirectory(prefix="ratnes-lr-") as td:
        scratch = Path(td)
        cart_path, rom_sha1 = prepare_rom(rom_path, scratch)
        raw_out = scratch / "ram.bin"
        meta_out = scratch / "meta.json"
        sys_dir = scratch / "sys"
        sys_dir.mkdir()

        cmd: List[str] = [
            str(host_bin),
            str(core_path),
            str(cart_path),
            str(pad_path) if pad_path is not None else "-",
            str(raw_out),
            "--input-offset",
            str(args.input_offset),
            "--frames",
            str(frames),
            "--sysdir",
            str(sys_dir),
            "--savedir",
            str(sys_dir),
            "--meta",
            str(meta_out),
        ]
        for k, v in opts.items():
            cmd.extend(["--opt", f"{k}={v}"])
        if args.wram_out:
            wram_path = Path(os.path.expanduser(args.wram_out))
            wram_path.parent.mkdir(parents=True, exist_ok=True)
            cmd.extend(["--wram-out", str(wram_path)])
        if args.vram_out:
            vram_path = Path(os.path.expanduser(args.vram_out))
            vram_path.parent.mkdir(parents=True, exist_ok=True)
            cmd.extend(["--vram-out", str(vram_path)])
        if args.blargg_reset:
            cmd.append("--blargg-reset")
        if not args.verbose:
            cmd.append("--quiet")

        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        if args.verbose and proc.stderr:
            sys.stderr.write(proc.stderr)
        if proc.returncode != 0:
            sys.stderr.write(f"error: libretro host failed (rc={proc.returncode})\n")
            if not args.verbose and proc.stderr:
                sys.stderr.write(proc.stderr)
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

        host_meta = json.loads(meta_out.read_text(encoding="utf-8"))
        meta = {
            "format": "ramtrace-1",
            "emulator": f"libretro:{core_name}",
            "version": host_meta.get("library_version", "unknown"),
            "library_name": host_meta.get("library_name"),
            "commit": pin_info["commit"] if pin_info else None,
            "license": pin_info["license"] if pin_info else None,
            "rom_sha1_file": rom_sha1,
            "pad_sha1": pad_sha1,
            "frames": frames,
            "sample_point": "after retro_run() via retro_get_memory_data(RETRO_MEMORY_SYSTEM_RAM)",
            "input_offset": args.input_offset,
            "power_on": {
                "ram_first16_observed": host_meta.get("power_on_ram_first16", ""),
                "fps": host_meta.get("fps"),
            },
            "settings": {
                "options_requested": opts,
                "variables_queried": host_meta.get("variables_queried", {}),
            },
            "memory": {
                "save_ram_size": host_meta.get("save_ram_size", 0),
                "video_ram_size": host_meta.get("video_ram_size", 0),
                "mmap_wram_size": host_meta.get("mmap_wram_size", 0),
                "mmap_nt_size": host_meta.get("mmap_nt_size", 0),
                "wram_source": host_meta.get("wram_source", "none"),
                "vram_source": host_meta.get("vram_source", "none"),
                "mmap_nt_space": host_meta.get("mmap_nt_space"),
            },
        }
        trace_json.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
