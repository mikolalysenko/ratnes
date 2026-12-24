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
    get_first: Optional[int] = None,
    dot_offset: Optional[int] = None,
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
    # The CPU/PPU clock phase (docs/movie-format.md); written only when asked for, so
    # builds that predate these keys still read the header.
    if get_first is not None:
        lines.append(f"power-on.get-first {get_first}")
    if dot_offset is not None:
        lines.append(f"power-on.dot-offset {dot_offset}")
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


# Where a pad line's reset pulls /RST low. A ratnes frame runs from one start of vblank
# (scanline 241, just after the VBL flag sets and the NMI edge) to the next.
#   fm2:    at the start of scanline 240 of the frame before the line. FCEUX's frame starts
#           there: FCEUI_Emulate applies the movie's reset (ResetNES) before FCEUPPU_Loop,
#           whose first step is one scanline of CPU time before the VBL flag is set.
#   bk2:    at the start of scanline 240 of the line's own frame. BizHawk's NesHawk latches
#           Reset on frame k and applies it at the start of frame k+1, whose first phase is
#           vblank (scanline 241, before the flag); scanline 240 is one scanline earlier and
#           is where Mesen can reset.
#   vblank: at the start of the line's own frame, held through the frame (`reset`): after
#           the frame's VBL flag and NMI edge. What this tool did before sweep 3.
#   auto:   fm2 or bk2, from the pad's `format` header (fm2 when absent).
RESET_POINTS = ("auto", "fm2", "bk2", "vblank")
# What a reset reaches, as `ratnes pipe --reset-wiring` names it (docs/nondeterminism.md).
RESET_WIRINGS = ("front-loader", "ignored")
RESET_SCANLINE = 240


def _resolve_reset_point(reset_point: str, pad: common.PadFile) -> str:
    if reset_point not in RESET_POINTS:
        raise ValueError(f"unknown reset point {reset_point!r}; expected one of {RESET_POINTS}")
    if reset_point != "auto":
        return reset_point
    return "bk2" if pad.headers.get("format", "").lower() == "bk2" else "fm2"


def _reset_plan(
    frames: List[common.PadFrame], n_frames: int, input_offset: int, point: str
) -> Tuple[set, set]:
    """Emulator frames that start with `reset` (/RST held through the frame), and those
    whose scanline 240 pulls /RST low."""
    whole: set = set()
    late: set = set()
    for k, fr in enumerate(frames):
        if not fr.reset:
            continue
        f = k + input_offset
        if point == "fm2":
            f -= 1
        if point == "vblank" or f < 0:
            whole.add(k + input_offset)
        elif f < n_frames:
            late.add(f)
    return whole, late


def _step_cycles(proc: subprocess.Popen, n: int, pad0: int, pad1: int, reset: bool = False) -> Tuple[int, int]:
    cmd = f"step_cycles {n} {pad0:02x} {pad1:02x}" + (" reset" if reset else "")
    reply = _send_and_reply(proc, cmd)
    if not reply.startswith("ok cycles "):
        raise RuntimeError(f"{cmd!r} failed: {reply!r}")
    parts = reply.split(" ")
    return int(parts[-2]), int(parts[-1])


def _cycles_done(proc: subprocess.Popen) -> int:
    """CPU cycles since power-on."""
    reply = _send_and_reply(proc, "ppu")
    if not reply.startswith("ok ppu "):
        raise RuntimeError(f"ppu failed: {reply!r}")
    return int(reply.split(" ")[5])


def _dots_until(scanline: int, dot: int, target: Tuple[int, int], lines: int) -> int:
    """PPU dots from (scanline, dot) forward to `target`, modulo one frame."""
    frame = lines * 341
    return (((target[0] - scanline) % lines) * 341 + target[1] - dot) % frame


def _frame_with_late_reset(
    proc: subprocess.Popen, pad0: int, pad1: int, region: str,
    reset_at: Tuple[int, int] = (RESET_SCANLINE, 0), half: Optional[int] = None,
) -> int:
    """Run one frame, pulling /RST low for one CPU cycle at the first CPU cycle that ends at or
    after PPU position `reset_at` (default: the start of scanline 240, where FCEUX starts a
    frame). With `half` 0 or 1 it waits one cycle more if that is what it takes for the low
    cycle's number to have that parity: which of the APU's two halves comes first after a reset
    is chance on a console. Returns the number of the low cycle since power-on."""
    pal = region.lower().startswith("pal")
    lines = 312 if pal or region.lower().startswith("dendy") else 262
    dots_per_cycle = 3.2 if pal else 3.0
    frame = lines * 341
    scanline, dot = _step_cycles(proc, 1, pad0, pad1)
    n = int(_dots_until(scanline, dot, reset_at, lines) / dots_per_cycle) - 8
    if n > 0:
        scanline, dot = _step_cycles(proc, n, pad0, pad1)
    guard = 0
    while True:
        left = _dots_until(scanline, dot, reset_at, lines)
        if left == 0 or left > frame - 64:
            break
        scanline, dot = _step_cycles(proc, 1, pad0, pad1)
        guard += 1
        if guard > 64:
            raise RuntimeError(f"could not reach {reset_at} (at {scanline},{dot})")
    if half is not None:
        now = _cycles_done(proc)
        if now % 2 != half:
            _step_cycles(proc, 1, pad0, pad1)
    reply = _send_and_reply(proc, f"step_cycles 1 {pad0:02x} {pad1:02x} reset")
    if not reply.startswith("ok cycles "):
        raise RuntimeError(f"reset failed: {reply!r}")
    cycle = int(reply.split(" ")[-3]) - 1
    reply = _send_and_reply(proc, f"step_n 1 {pad0:02x} {pad1:02x}")
    if not reply.startswith("ok "):
        raise RuntimeError(f"step after reset failed: {reply!r}")
    return cycle


def reset_events(
    ratnes_bin: str, rom_path: str, pad: common.PadFile, n_frames: int, region: str,
    power_on_movie: str, reset_point: str = "auto",
) -> Tuple[set, List[Tuple[int, int, int]]]:
    """Where `run_trace` would pull /RST low for the pad's resets, as a movie can say it: the
    frames that start with one, and the (cycle, pad0, pad1) of the others. It plays the
    movie up to the last of them, for only the machine knows on which cycle scanline 240 starts."""
    whole, late = _reset_plan(pad.frames, n_frames, 0, _resolve_reset_point(reset_point, pad))
    events: List[Tuple[int, int, int]] = []
    if not late:
        return whole, events
    cmd = [ratnes_bin, "pipe", rom_path, "--region", region.lower(), "--movie", power_on_movie, "--force"]
    with subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as proc:
        try:
            greeting = _read_line(proc)
            if not greeting.startswith("ok ratnes-pipe "):
                raise RuntimeError(f"unexpected greeting from ratnes pipe: {greeting!r}")
            for fidx in range(max(late) + 1):
                fr = _pad_input_for_frame(pad.frames, fidx, 0)
                if fidx in late:
                    cycle = _frame_with_late_reset(proc, fr.pad0, fr.pad1, region)
                    events.append((cycle, fr.pad0, fr.pad1))
                    continue
                step = "reset" if fidx in whole else f"step_n 1 {fr.pad0:02x} {fr.pad1:02x}"
                reply = _send_and_reply(proc, step)
                if not reply.startswith("ok "):
                    raise RuntimeError(f"frame {fidx} step failed: {reply!r}")
        finally:
            proc.kill()
    return whole, events


def parse_reset_at(text: str) -> Tuple[int, int]:
    """'SCANLINE,DOT' for --reset-at."""
    parts = text.split(",")
    if len(parts) != 2:
        raise ValueError(f"reset position must be SCANLINE,DOT, got {text!r}")
    scanline, dot = int(parts[0]), int(parts[1])
    if not (0 <= scanline < 312 and 0 <= dot <= 340):
        raise ValueError(f"reset position out of range: {text!r}")
    return scanline, dot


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
    reset_point: str = "auto",
    get_first: Optional[int] = None,
    dot_offset: Optional[int] = None,
    reset_at: Tuple[int, int] = (RESET_SCANLINE, 0),
    reset_wiring: str = "front-loader",
    reset_dot_offset: Optional[int] = None,
) -> dict:
    t0 = time.monotonic()
    rom_bytes, rom_name, rom_sha1 = common.load_rom_spec(rom_spec)
    pad, pad_sha1 = common.read_pad_file(pad_path)
    point = _resolve_reset_point(reset_point, pad)
    ram_kind, ram_byte = common.parse_ram_init(ram_spec)
    n_frames = frames_override if frames_override is not None else len(pad.frames)
    if n_frames <= 0:
        raise ValueError("number of frames must be positive")
    region_guess = common.rom_header_region(rom_bytes)

    if get_first not in (None, 0, 1):
        raise ValueError(f"get_first must be 0 or 1, got {get_first}")
    if dot_offset is not None and not 0 <= dot_offset <= 255:
        raise ValueError(f"dot_offset must be 0..255, got {dot_offset}")
    use_movie = not (
        ram_kind == "fill"
        and ram_byte == 0
        and alignment == 0
        and ane_magic == 0xEE
        and lxa_magic == 0xFF
        and get_first is None
        and dot_offset is None
    )

    with tempfile.TemporaryDirectory(prefix="ratnes_trace_") as tmp:
        if rom_spec.lower().endswith(".nes") and os.path.isfile(rom_spec):
            rom_path = rom_spec
        else:
            rom_path = os.path.join(tmp, os.path.basename(rom_name) or "game.nes")
            with open(rom_path, "wb") as f:
                f.write(rom_bytes)

        cmd = [ratnes_bin, "pipe", rom_path, "--reset-wiring", reset_wiring]
        if reset_dot_offset is not None:
            cmd.extend(["--reset-dot-offset", str(reset_dot_offset)])
        if use_movie:
            rnm_path = os.path.join(tmp, "poweron.rnm")
            with open(rnm_path, "w", encoding="utf-8") as f:
                f.write(
                    _make_rnm_power_on(
                        region_guess, ram_kind, ram_byte, alignment, ane_magic, lxa_magic,
                        get_first, dot_offset,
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
            reset_whole, reset_late = _reset_plan(pad.frames, n_frames, input_offset, point)

            for fidx in range(n_frames):
                if deadline is not None and time.monotonic() > deadline:
                    raise TimeoutError(f"ratnes_trace exceeded timeout at frame {fidx}")
                fr = _pad_input_for_frame(pad.frames, fidx, input_offset)
                assert proc.stdin is not None
                if fidx in reset_late:
                    _frame_with_late_reset(proc, fr.pad0, fr.pad1, actual_region, reset_at)
                    proc.stdin.write(b"peek 0000 2048\n")
                    proc.stdin.flush()
                else:
                    if fidx in reset_whole:
                        step_cmd = "reset"
                    else:
                        step_cmd = f"step_n 1 {fr.pad0:02x} {fr.pad1:02x}"
                    # Pipeline step + peek together (single flush, two replies).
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
        "reset_point": point,
        "reset_at": f"{reset_at[0]},{reset_at[1]}",
        "reset_wiring": reset_wiring,
        "reset_dot_offset": "as at power-on" if reset_dot_offset is None else reset_dot_offset,
    }
    if get_first is not None:
        power_on["get_first"] = get_first
    if dot_offset is not None:
        power_on["dot_offset"] = dot_offset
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
    p.add_argument("--reset-point", choices=RESET_POINTS, default="auto",
                   help="Where a pad line's reset pulls /RST low (default: auto, from the pad's format)")
    p.add_argument("--reset-at", default=f"{RESET_SCANLINE},0",
                   help="SCANLINE,DOT where an fm2/bk2 reset pulls /RST low (default: 240,0)")
    p.add_argument("--reset-wiring", choices=RESET_WIRINGS, default="front-loader",
                   help="front-loader: a reset restarts the PPU too; ignored: the PPU keeps running")
    p.add_argument("--reset-dot-offset", type=int, default=None,
                   help="Which dot of a CPU cycle a reset restarts the PPU at (default: as at power-on)")
    p.add_argument("--power-on-get-first", type=int, choices=(0, 1), default=None,
                   help="CPU's first cycle a GET (1) or PUT (0) cycle (default: the build's default)")
    p.add_argument("--power-on-dot-offset", type=int, default=None,
                   help="Whole PPU dots the PPU leads the CPU at power-on (default: the build's default)")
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
        reset_point=args.reset_point,
        reset_at=parse_reset_at(args.reset_at),
        reset_wiring=args.reset_wiring,
        reset_dot_offset=args.reset_dot_offset,
        get_first=args.power_on_get_first,
        dot_offset=args.power_on_dot_offset,
    )
    print(f"ratnes_trace: {args.out}.ramtrace.gz ({args.frames or 'pad'} frames, {meta['elapsed_seconds']}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
