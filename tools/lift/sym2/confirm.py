#!/usr/bin/env python3
"""Compare lifted RAM after each input with console RAM after one or more frames.

Use an NTSC NROM cartridge, zero-filled RAM, alignment 0 and step pads without
resets. Repeat the current pair of inputs until the next 2 KiB record matches
or the patience limit is reached. Matching RAM is evidence for those samples
only. It neither establishes where a controller was read nor proves a bound.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from build import build

RNM = "rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\nport0 gamepad\nport1 gamepad\nport2 none\n"


def pads(path):
    # sym2 ramtrace has already checked the button letters, length and separators.
    with path.open(encoding="utf-8") as lines:
        for line in lines:
            line = line.rstrip("\r\n")
            if not line or line.startswith("#"):
                continue
            row = line.split("|") + ["........"]
            yield tuple(sum(0x80 >> i for i, b in enumerate(p) if b != ".") for p in row[:2])


def command(proc, cmd):
    print(cmd, file=proc.stdin, flush=True)
    reply = proc.stdout.readline().strip().split()
    if not reply or reply[0] != "ok":
        raise ValueError(f"{cmd} failed with reply {reply}")
    return reply


def compare(args, proc, trace, count):
    if not proc.stdout.readline().startswith("ok ratnes-pipe 1 ntsc "):
        raise ValueError("expected an NTSC console")
    frame = lags = 0
    trace.seek(2048)  # initial lifted RAM, before the first pair of inputs
    for step, (p1, p2) in enumerate(pads(args.pad), 1):
        expected = trace.read(2048)
        if len(expected) != 2048:
            raise ValueError(f"incomplete trace at step {step}")
        for attempt in range(args.patience):
            command(proc, f"step_n 1 {p1:02x} {p2:02x}")
            frame += 1
            ram = bytes.fromhex(command(proc, "peek 0000 2048")[3])
            if ram == expected:
                if step in args.at and args.peek:
                    dump = " ".join(f"{addr:04X}={ram[addr]:02X}" for addr in args.peek)
                    print(f"peek step={step} frame={frame} {dump}")
                break
            if step > 1:
                lags += 1
        else:
            diff = [i for i in range(2048) if ram[i] != expected[i]]
            first = ",".join(f"{i:04X}:{ram[i]:02X}/{expected[i]:02X}" for i in diff[:12])
            print(f"confirm: steps={step-1}/{count} frames={frame} lags={lags} status=DIVERGED "
                  f"at_step={step} ndiff={len(diff)} first={first}")
            return 1
    if trace.read(1):
        raise ValueError("trace contains more steps than the pad")
    print(f"confirm: steps={count}/{count} frames={frame} lags={lags} status=MATCH")
    return 0


def check(args, folder):
    exe = args.sym2 or build(folder / "sym2")
    trace = folder / "trace.bin"
    result = subprocess.run([exe, "ramtrace", args.rom, args.pad, trace])
    if result.returncode:
        raise ValueError("lifted replay did not finish")
    count = sum(1 for _ in pads(args.pad))
    if not count or trace.stat().st_size != (count + 1) * 2048:
        raise ValueError("expected one RAM image per step plus the initial image and at least one step")
    movie = folder / "power-on.rnm"
    movie.write_text(RNM, encoding="ascii")
    cmd = [args.emu, "pipe", args.rom, "--movie", movie, "--force"]
    with trace.open("rb") as data, subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as proc:
        try:
            code = compare(args, proc, data, count)
            command(proc, "quit")
        finally:
            proc.stdin.close()
        if proc.wait() != 0:
            raise ValueError("console exited abnormally")
        return code


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--emu", required=True)
    ap.add_argument("--rom", required=True, type=Path)
    ap.add_argument("--pad", required=True, type=Path)
    ap.add_argument("--sym2", help="use an existing sym2 executable")
    ap.add_argument("--patience", type=int, default=12)
    ap.add_argument("--peek", default="", help="hex addresses, comma separated")
    ap.add_argument("--at", default="", help="one-based step numbers for --peek")
    ap.add_argument("--work", type=Path, default=os.environ.get("RATNES_WORK", tempfile.gettempdir()))
    args = ap.parse_args()
    try:
        args.peek = [int(x, 16) for x in args.peek.split(",") if x]
        args.at = [int(x) for x in args.at.split(",") if x]
        if args.patience < 1 or any(not 0 <= addr < 2048 for addr in args.peek):
            raise ValueError("patience must be positive and RAM addresses must be 0000..07FF")
        args.work.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="sym2-", dir=args.work) as tmp:
            return check(args, Path(tmp))
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        ap.error(str(exc))


if __name__ == "__main__":
    sys.exit(main())
