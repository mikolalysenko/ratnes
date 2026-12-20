#!/usr/bin/env python3
"""Produce a RAM trace from ratnes via `ratnes pipe` (docs/pipe-protocol.md).

Runs wherever `ratnes` runs (typically inside the builder sandbox).
Drives `ratnes pipe` with at most one `peek 0000 2048` per frame.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
import time
from typing import List, Optional, Tuple

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPT_DIR not in sys.path:
    sys.path.insert(0, SCRIPT_DIR)

import common  # noqa: E402


def _make_rnm_power_on(
    region: str,
    ram_kind: str,
    ram_byte: Optional[int],
    alignment: int,
    ane_magic: int,
    lxa_magic: int,
) -> str:
    if ram_kind == "stripes":
        ram_str = "stripes"
    else:
        ram_str = f"fill:{(ram_byte or 0):02x}"
    lines = [
        "rnm 1",
        f"region {region}",
        f"power-on.ram {ram_str}",
        f"power-on.alignment {alignment}",
    ]
    if ane_magic != 0xEE:
        lines.append(f"power-on.ane-magic {ane_magic:02x}")
    if lxa_magic != 0xFF:
        lines.append(f"power-on.lxa-magic {lxa_magic:02x}")
    lines.extend(["port0 gamepad", "port1 gamepad", "port2 none"])
    return "\n".join(lines) + "\n"


def _pad_input_for_frame(frames: List[common.PadFrame], emu_frame: int, input_offset: int) -> common.PadFrame:
    # Pad line k is applied to emulator frame k + input_offset.
    pad_idx = emu_frame - input_offset
    if 0 <= pad_idx < len(frames):
        return frames[pad_idx]
    return common.PadFrame(0, 0, False)


def _read_line(proc: subprocess.Popen) -> str:
    assert proc.stdout is not None
    raw = proc.stdout.readline()
    if not raw:
        err = ""
        if proc.stderr is not None:
            err = proc.stderr.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"ratnes pipe exited unexpectedly: {err}")
    return raw.decode("utf-8").rstrip("\r\n")


def _send_and_reply(proc: subprocess.Popen, cmd: str) -> str:
    assert proc.stdin is not None
    proc.stdin.write((cmd + "\n").encode("utf-8"))
    proc.stdin.flush()
    return _read_line(proc)


def run_trace(
    ratnes_bin: str,
    rom_spec: str,
    pad_path: str,
    out_prefix: str,
    frames_override: Optional[int] = None,
    input_offset: int = 0,
    ram_spec: str = "fill:00",
    alignment: int = 0,
    ane_magic: int = 0xEE,
    lxa_magic: int = 0xFF,
    timeout: Optional[float] = None,
) -> dict:
    t0 = time.monotonic()
    rom_bytes, rom_name, rom_sha1 = common.load_rom_spec(rom_spec)
    pad, pad_sha1 = common.read_pad_file(pad_path)
    ram_kind, ram_byte = common.parse_ram_init(ram_spec)
    n_frames = frames_override if frames_override is not None else len(pad.frames)
    if n_frames <= 0:
        raise ValueError("number of frames must be positive")
    region_guess = common.rom_header_region(rom_bytes)

    use_movie = not (
        ram_kind == "fill"
        and ram_byte == 0
        and alignment == 0
        and ane_magic == 0xEE
        and lxa_magic == 0xFF
    )

    with tempfile.TemporaryDirectory(prefix="ratnes_trace_") as tmp:
        if rom_spec.lower().endswith(".nes") and os.path.isfile(rom_spec):
            rom_path = rom_spec
        else:
            rom_path = os.path.join(tmp, os.path.basename(rom_name) or "game.nes")
            with open(rom_path, "wb") as f:
                f.write(rom_bytes)

        cmd = [ratnes_bin, "pipe", rom_path]
        if use_movie:
            rnm_path = os.path.join(tmp, "poweron.rnm")
            with open(rnm_path, "w", encoding="utf-8") as f:
                f.write(
                    _make_rnm_power_on(
                        region_guess, ram_kind, ram_byte, alignment, ane_magic, lxa_magic
                    )
                )
            cmd.extend(["--movie", rnm_path, "--force"])

        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            greeting = _read_line(proc)
            if not greeting.startswith("ok ratnes-pipe "):
                raise RuntimeError(f"unexpected greeting from ratnes pipe: {greeting!r}")
            gparts = greeting.split(" ")
            actual_region = gparts[3] if len(gparts) > 3 else region_guess

            buf = bytearray(n_frames * common.RAM_SIZE)
            deadline = (t0 + timeout) if timeout else None

            for fidx in range(n_frames):
                if deadline is not None and time.monotonic() > deadline:
                    raise TimeoutError(f"ratnes_trace exceeded timeout at frame {fidx}")
                fr = _pad_input_for_frame(pad.frames, fidx, input_offset)
                if fr.reset:
                    step_cmd = "reset"
                else:
                    step_cmd = f"step_n 1 {fr.pad0:02x} {fr.pad1:02x}"
                # Pipeline step + peek together (single flush, two replies).
                assert proc.stdin is not None
                proc.stdin.write(f"{step_cmd}\npeek 0000 2048\n".encode("utf-8"))
                proc.stdin.flush()

                r_step = _read_line(proc)
                if not r_step.startswith("ok "):
                    raise RuntimeError(f"frame {fidx} step failed: {r_step!r}")
                r_peek = _read_line(proc)
                if not r_peek.startswith("ok peek 0000 "):
                    raise RuntimeError(f"frame {fidx} peek failed: {r_peek!r}")
                hex_data = r_peek[len("ok peek 0000 ") :]
                if len(hex_data) != common.RAM_SIZE * 2:
                    raise RuntimeError(
                        f"frame {fidx} peek returned {len(hex_data)} hex chars, expected {common.RAM_SIZE * 2}"
                    )
                off = fidx * common.RAM_SIZE
                buf[off : off + common.RAM_SIZE] = bytes.fromhex(hex_data)

            r_quit = _send_and_reply(proc, "quit")
            if not r_quit.startswith("ok "):
                raise RuntimeError(f"quit failed: {r_quit!r}")
            rc = proc.wait(timeout=15)
            if rc != 0:
                err = proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else ""
                raise RuntimeError(f"ratnes pipe exited {rc}: {err}")
        except Exception:
            proc.kill()
            proc.wait()
            raise
        finally:
            for stream in (proc.stdin, proc.stdout, proc.stderr):
                if stream is not None:
                    stream.close()

    elapsed = round(time.monotonic() - t0, 3)
    power_on = {
        "ram": "stripes" if ram_kind == "stripes" else f"fill:{(ram_byte or 0):02x}",
        "alignment": alignment,
        "ane_magic": f"{ane_magic:02x}",
        "lxa_magic": f"{lxa_magic:02x}",
        "region": actual_region,
    }
    metadata = {
        "emulator": "ratnes",
        "version": os.path.basename(ratnes_bin),
        "rom_sha1_file": rom_sha1,
        "pad_sha1": pad_sha1,
        "sample_point": "end of Nes::run_frame (start of vblank, scanline 241, dot 1, before NMI)",
        "input_offset": input_offset,
        "power_on": power_on,
        "settings": {
            "binary": os.path.basename(ratnes_bin),
            "pipe_greeting": greeting,
            "via_movie_header": use_movie,
            "region": actual_region,
            "ram": power_on["ram"],
            "alignment": alignment,
            "ane_magic": power_on["ane_magic"],
            "lxa_magic": power_on["lxa_magic"],
        },
        "elapsed_seconds": elapsed,
    }
    common.write_ramtrace(out_prefix, bytes(buf), metadata)
    return metadata


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Capture a RAM trace from ratnes via `ratnes pipe`.")
    p.add_argument("rom", help="ROM path (.nes, ZIP:member, or single-.nes .zip)")
    p.add_argument("pad", help="Input .pad file")
    p.add_argument("--out", required=True, help="Output prefix (writes .ramtrace.gz and .ramtrace.json)")
    p.add_argument("--ratnes", default=os.environ.get("RATNES", "/work/build/ratnes-fast"),
                   help="Path to ratnes binary (default: $RATNES or /work/build/ratnes-fast)")
    p.add_argument("--frames", type=int, default=None, help="Override frame count (default: pad length)")
    p.add_argument("--input-offset", type=int, default=0,
                   help="Pad line k is applied to emulator frame k + D (default: 0)")
    p.add_argument("--ram", default="fill:00", help="Power-on RAM: fill:XX or stripes (default: fill:00)")
    p.add_argument("--alignment", type=int, default=0, help="CPU/PPU clock alignment (default: 0)")
    p.add_argument("--ane-magic", default="ee", help="ANE ($8B) magic byte hex (default: ee)")
    p.add_argument("--lxa-magic", default="ff", help="LXA ($AB) magic byte hex (default: ff)")
    p.add_argument("--timeout", type=float, default=None, help="Optional timeout in seconds")
    return p.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    meta = run_trace(
        ratnes_bin=args.ratnes,
        rom_spec=args.rom,
        pad_path=args.pad,
        out_prefix=args.out,
        frames_override=args.frames,
        input_offset=args.input_offset,
        ram_spec=args.ram,
        alignment=args.alignment,
        ane_magic=int(args.ane_magic, 16),
        lxa_magic=int(args.lxa_magic, 16),
        timeout=args.timeout,
    )
    print(f"ratnes_trace: {args.out}.ramtrace.gz ({args.frames or 'pad'} frames, {meta['elapsed_seconds']}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
