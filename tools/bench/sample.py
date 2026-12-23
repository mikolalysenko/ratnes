"""A sampling profiler for a builder without perf: stops a program a thousand times a second
and counts which function it was in.

    python3 -B tools/bench/sample.py [--game NAME] [--lines FUNCTION] EXE ARG ..

With --game, the word ROM among the arguments stands for that game of games.txt. x86-64 Linux
only. Inlined functions count for the one they were inlined into; --lines breaks one function
down by address, for reading beside objdump -d.
"""
import argparse
import bisect
import collections
import ctypes
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SEIZE, INTERRUPT, CONT, GETREGS = 0x4206, 0x4207, 7, 12
libc = ctypes.CDLL(None, use_errno=True)
libc.ptrace.argtypes = [ctypes.c_long, ctypes.c_long, ctypes.c_void_p, ctypes.c_void_p]


def symbols(exe):
    found = []
    for line in subprocess.run(["nm", "-C", exe], capture_output=True, text=True).stdout.splitlines():
        parts = line.split(" ", 2)
        if len(parts) == 3 and parts[1] in "tTwW":
            found.append((int(parts[0], 16), parts[2]))
    return sorted(found)


def samples(command):
    child = subprocess.Popen(command, stdout=subprocess.DEVNULL)
    base = None
    if libc.ptrace(SEIZE, child.pid, None, None) != 0:
        sys.exit("ptrace is not allowed here")
    regs = (ctypes.c_ulonglong * 27)()
    while True:
        time.sleep(0.001)
        if libc.ptrace(INTERRUPT, child.pid, None, None) != 0:
            break
        _, status = os.waitpid(child.pid, 0)
        if os.WIFEXITED(status) or os.WIFSIGNALED(status):
            break
        libc.ptrace(GETREGS, child.pid, None, ctypes.byref(regs))
        if base is None:
            maps = Path(f"/proc/{child.pid}/maps").read_text().splitlines()
            first = next(line for line in maps if command[0] in line)
            base = int(first.split("-")[0], 16)
        yield regs[16], base
        libc.ptrace(CONT, child.pid, None, None)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--game")
    parser.add_argument("--lines")
    parser.add_argument("--top", type=int, default=30)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        command = args.command
        if args.game:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import speed
            folder = Path(os.environ.get("RATNES_GAMES", "/games")) / "nes-zips"
            rom = Path(temp) / "game.nes"
            rom.write_bytes(speed.image(folder / (next(speed.games(args.game)) + ".zip")))
            command = [str(rom) if word == "ROM" else word for word in command]
        table = symbols(command[0])
        starts = [at for at, _ in table]
        fixed = starts and starts[0] >= 0x400000
        count = collections.Counter()
        where = collections.Counter()
        for rip, base in samples(command):
            at = rip if fixed else rip - base
            i = bisect.bisect_right(starts, at) - 1
            name = table[i][1] if i >= 0 else "?"
            count[name] += 1
            if name == args.lines:
                where[at] += 1
    total = sum(count.values())
    for name, n in count.most_common(args.top):
        print(f"{100 * n / total:6.1f}%  {name[:110]}")
    for at, n in sorted(where.items()):
        print(f"{at:x} {n}")
    print(f"{total} samples")


if __name__ == "__main__":
    main()
