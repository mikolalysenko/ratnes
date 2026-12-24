"""How fast an executable runs whole games, in multiples of the console's own speed.

    python3 -B tools/bench/speed.py EXE [--frames N] [--filter TEXT] [--repeat N]
    python3 -B tools/bench/speed.py RACECHECK --race quick|slow|compare|compare-state [--seed N] ..

Each game in games.txt runs N frames from power-on with no input, with neither picture nor
sound asked for. The figure is processor time, not wall time, so other work on a shared
builder disturbs it less, and the best of the repeats counts. The last lines are the slowest
game, which is what the goal of 100x realtime is about, and the median.

With --race, EXE is tools/racecheck: `quick` and `slow` time the two ways to run a frame, and
`compare` checks that they leave the same state and the same picture after every frame. With the
picture asked for, whole lines are not run at once, so `compare-state` has to check those.

With --yardstick COPY and --race, COPY is an executable of racecheck that stays the same while
EXE changes. It runs the same game fast before and after each measurement, the figures are
scaled to a machine on which that run reaches YARDSTICK times the console's speed, and the
median of the repeats counts. On a busy machine this is far steadier than any time, because
whatever slows the one slows the other. YARDSTICK is what the copy made at the commit that
introduced it reaches on the idle builder; another copy needs another figure.

The games are not part of the repository: RATNES_GAMES names the folder that has nes-zips/.
"""
import argparse
import os
import resource
import statistics
import subprocess
import sys
import tempfile
import time
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
NTSC = 39375000 / 655171
PAL = 50.0070
YARDSTICK = 115.2
YARDSTICK_GAME = "Rad Racer II (USA)"


def games(filter_text, listing="games.txt"):
    for line in (HERE / listing).read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and filter_text.lower() in line.lower():
            yield line


def cpu_seconds(command):
    """Processor time of one run, and its return code."""
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    spent = after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime
    return spent, done


def pin():
    """Keeps this process and its children on one of the fastest cores, on Linux: a chip may
    have cores of two kinds."""
    if not hasattr(os, "sched_setaffinity"):
        return
    times = {}
    for cpu in os.sched_getaffinity(0):
        os.sched_setaffinity(0, {cpu})
        times[cpu] = min(counting() for _ in range(5))
    fast = [cpu for cpu in times if times[cpu] < 1.15 * min(times.values())]
    os.sched_setaffinity(0, {fast[os.getpid() % len(fast)]})


def counting():
    """Processor time of a short sum."""
    before = time.thread_time()
    sum(range(300000))
    return time.thread_time() - before


class Yardstick:
    """How fast the machine is right now, from a run whose speed never changes."""

    def __init__(self, exe, folder, temp):
        rom = Path(temp) / "yardstick.nes"
        rom.write_bytes(image(folder / (YARDSTICK_GAME + ".zip")))
        self.command = [exe, "quick", str(rom), "900", "5"]

    def factor(self):
        spent, _ = cpu_seconds(self.command)
        return YARDSTICK * spent * NTSC / 900


def scaled(command, repeat, yardstick):
    """The median time of a command on an idle machine, and its last result."""
    times = []
    before = yardstick.factor()
    for _ in range(repeat):
        spent, done = cpu_seconds(command)
        if done.returncode != 0:
            return None, done
        after = yardstick.factor()
        times.append(spent * 2 / (before + after))
        before = after
    return statistics.median(times), done


def image(archive):
    with zipfile.ZipFile(archive) as z:
        inner = [n for n in z.namelist() if n.lower().endswith(".nes")][0]
        return z.read(inner)


def title(name):
    """The first game of the folder whose title begins with a name, or else has it in it."""
    folder = Path(os.environ.get("RATNES_GAMES", "/games")) / "nes-zips"
    titles = sorted(p.stem for p in folder.glob("*.zip"))
    found = [t for t in titles if t.startswith(name)] or [t for t in titles if name in t]
    if not found:
        sys.exit(f"no game is called {name}")
    return found[0]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exe")
    parser.add_argument("--frames", type=int, default=1200)
    parser.add_argument("--filter", default="")
    parser.add_argument("--list", default="games.txt", help="boards.txt has one game for each mapper")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--enough", type=float, default=0, help="stop repeating a game at this many times real time")
    parser.add_argument("--extra", default="", help="more arguments for `run`")
    parser.add_argument("--race", default="", help="run tools/racecheck this way")
    parser.add_argument("--seed", default="0", help="buttons to press with --race, 0 for none")
    parser.add_argument("--yardstick", default="", help="scale to an idle builder by this copy of racecheck")
    args = parser.parse_args()
    folder = Path(os.environ.get("RATNES_GAMES", "/games")) / "nes-zips"
    rows = []
    with tempfile.TemporaryDirectory() as temp:
        pin()
        yardstick = Yardstick(args.yardstick, folder, temp) if args.yardstick else None
        for name in games(args.filter, args.list):
            if not (folder / (name + ".zip")).exists():
                name = title(name)
            archive = folder / (name + ".zip")
            rom = Path(temp) / "game.nes"
            rom.write_bytes(image(archive))
            command = [args.exe, "run", str(rom), "--frames", str(args.frames)]
            command += args.extra.split()
            if args.race:
                command = [args.exe, args.race, str(rom), str(args.frames), args.seed]
            best = None
            if yardstick:
                best, done = scaled(command, args.repeat, yardstick)
            for _ in range(0 if yardstick else args.repeat):
                if best is not None and args.enough and args.frames / best / NTSC >= args.enough:
                    break
                spent, done = cpu_seconds(command)
                if done.returncode != 0:
                    best = None
                    break
                best = spent if best is None else min(best, spent)
            if best is None:
                print(f"{'-':>8}  {name}: exit {done.returncode}: {(done.stderr + done.stdout).decode().strip()}")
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
