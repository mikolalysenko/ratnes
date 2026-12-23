"""How fast an executable runs whole games, in multiples of the console's own speed.

    python3 -B tools/bench/speed.py EXE [--frames N] [--filter TEXT] [--repeat N]
    python3 -B tools/bench/speed.py RACECHECK --race quick|slow|compare [--seed N] ..

Each game in games.txt runs N frames from power-on with no input, with neither picture nor
sound asked for. The figure is processor time, not wall time, so other work on a shared
builder disturbs it less, and the best of the repeats counts. The last lines are the slowest
game, which is what the goal of 100x realtime is about, and the median.

With --race, EXE is tools/racecheck: `quick` and `slow` time the two ways to run a frame, and
`compare` checks that they leave the same state and the same picture after every frame.

The games are not part of the repository: RATNES_GAMES names the folder that has nes-zips/.
"""
import argparse
import os
import resource
import statistics
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NTSC = 39375000 / 655171
PAL = 50.0070


def games(filter_text):
    for line in (HERE / "games.txt").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and filter_text.lower() in line.lower():
            yield line


def cpu_seconds(command):
    """Processor time of one run, and its return code."""
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    spent = after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime
    return spent, done


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exe")
    parser.add_argument("--frames", type=int, default=1200)
    parser.add_argument("--filter", default="")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--extra", default="", help="more arguments for `run`")
    parser.add_argument("--race", default="", help="run tools/racecheck this way")
    parser.add_argument("--seed", default="0", help="buttons to press with --race, 0 for none")
    args = parser.parse_args()
    folder = Path(os.environ.get("RATNES_GAMES", "/games")) / "nes-zips"
    rows = []
    with tempfile.TemporaryDirectory() as temp:
        for name in games(args.filter):
            archive = folder / (name + ".zip")
            if not archive.exists():
                print(f"{'-':>8}  {name}: no such file")
                continue
            with zipfile.ZipFile(archive) as z:
                inner = [n for n in z.namelist() if n.lower().endswith(".nes")][0]
                rom = Path(temp) / "game.nes"
                rom.write_bytes(z.read(inner))
            command = [args.exe, "run", str(rom), "--frames", str(args.frames)]
            command += args.extra.split()
            if args.race:
                command = [args.exe, args.race, str(rom), str(args.frames), args.seed]
            best = None
            for _ in range(args.repeat):
                spent, done = cpu_seconds(command)
                if done.returncode != 0:
                    print(f"{'-':>8}  {name}: exit {done.returncode}: {(done.stderr + done.stdout).decode()[:200].strip()}")
                    break
                best = spent if best is None else min(best, spent)
            if best is None:
                continue
            rate = PAL if "(Europe)" in name else NTSC
            times = args.frames / best / rate
            rows.append((times, name))
            print(f"{times:8.2f}x {args.frames / best:9.1f} fps  {name}  {done.stdout.decode().strip() if args.race else ''}", flush=True)
    if not rows:
        sys.exit("no game ran")
    rows.sort()
    print(f"slowest {rows[0][0]:.2f}x  {rows[0][1]}")
    print(f"median  {statistics.median(r[0] for r in rows):.2f}x of {len(rows)} games")


if __name__ == "__main__":
    main()
