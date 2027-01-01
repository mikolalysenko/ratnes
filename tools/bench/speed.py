"""How fast the emulator runs whole games, in multiples of the console's own speed.

    python3 -B tools/bench/speed.py EXE [--sound] [--seed N] [--frames N] [--list slow.txt]
    python3 -B tools/bench/speed.py EXE --against OLD ..

Each game of the list runs N frames from power-on, with random buttons if a seed is given and with its
sound written if asked for. The figure is processor time, not wall time, so other work on a shared machine
disturbs it less, and the median of the repeats counts. With --against, another build runs the same game
between any two runs, and the last column is how many times as fast EXE is. On a busy machine that is far
steadier than either time, because whatever slows the one slows the other.

The games are not part of the repository: RATNES_GAMES names the folder that has nes-zips/.
"""
import argparse
import os
import random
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
PAL_COUNTRIES = ("(Europe)", "(Germany)", "(France)", "(Spain)", "(Italy)", "(Sweden)", "(Scandinavia)", "(Australia)")


def games(filter_text, listing="games.txt"):
    for line in (HERE / listing).read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and filter_text.lower() in line.lower():
            yield line


def is_pal(name):
    """Whether a game is for PAL consoles, by the countries in its name."""
    return any(country in name for country in PAL_COUNTRIES)


def cpu_seconds(command):
    """Processor time of one run, and how it ended."""
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    return after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime, done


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


def one_way(held):
    """The same without two opposite directions, which a pad can't press. One game crashes on them."""
    if held[:2] == "RL":
        held = "R." + held[2:]
    if held[2:4] == "DU":
        held = held[:2] + ".U" + held[4:]
    return held


def buttons(frames, seed, pal=False):
    """A movie, as FCEUX has them, of random buttons on the first pad, each held for seven frames. Start is
    pressed now and then."""
    rng = random.Random(seed)
    lines = ["version 3", "emuVersion 22020", "rerecordCount 0", f"palFlag {int(pal)}", "romFilename game",
             "romChecksum base64:AAAAAAAAAAAAAAAAAAAAAA==", "guid 00000000-0000-0000-0000-000000000000",
             "fourscore 0", "port0 1", "port1 0", "port2 0"]
    # The first one is the console's start, on which none can be pressed.
    lines.append("|0|........|||")
    held = ""
    for frame in range(frames):
        if frame % 7 == 0:
            held = "".join(it if it != "S" and it != "T" and rng.random() < 0.5 else "." for it in "RLDUTSBA")
            held = one_way(held)
        start = frame // 16 % 8 == 3
        lines.append(f"|0|{held[:4] + 'T' + held[5:] if start else held}|||")
    return "\n".join(lines) + "\n"


def command(exe, rom, movie, args):
    words = [exe, "run", str(rom), "--frames", str(args.frames)]
    if args.seed:
        words += ["--movie", str(movie), "--force"]
    return words + (["--wav", "/dev/null"] if args.sound else []) + args.extra.split()


def measure(args, rom, movie):
    """The times of the build and of the other one, or how a run failed."""
    own, other = [], []
    for _ in range(args.repeat):
        for exe, times in ((args.exe, own), (args.against, other)):
            if exe:
                spent, done = cpu_seconds(command(exe, rom, movie, args))
                if done.returncode != 0:
                    return None, None, (done.stderr + done.stdout).decode(errors="replace").strip()[:200]
                times.append(spent)
    return statistics.median(own), statistics.median(other) if other else None, ""


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("exe")
    parser.add_argument("--against", default="", help="another build to compare with")
    parser.add_argument("--frames", type=int, default=1200)
    parser.add_argument("--filter", default="")
    parser.add_argument("--list", default="games.txt")
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--seed", type=int, default=0, help="press random buttons")
    parser.add_argument("--sound", action="store_true")
    parser.add_argument("--extra", default="", help="more arguments for `run`")
    args = parser.parse_args()
    folder = Path(os.environ.get("RATNES_GAMES", "/games")) / "nes-zips"
    rows, gains = [], []
    with tempfile.TemporaryDirectory() as temp:
        pin()
        rom, movie = Path(temp) / "game.nes", Path(temp) / "game.fm2"
        for name in games(args.filter, args.list):
            if not (folder / (name + ".zip")).exists():
                name = title(name)
            rom.write_bytes(image(folder / (name + ".zip")))
            movie.write_text(buttons(args.frames, args.seed, is_pal(name)), encoding="utf-8")
            own, other, wrong = measure(args, rom, movie)
            if own is None:
                print(f"{'-':>8}  {name}: {wrong}")
                continue
            times = args.frames / own / (PAL if is_pal(name) else NTSC)
            rows.append((times, name))
            gain = f"  {other / own:5.2f}" if other else ""
            if other:
                gains.append(other / own)
            print(f"{times:8.2f}x {args.frames / own:9.1f} fps{gain}  {name}", flush=True)
    if not rows:
        sys.exit("no game ran")
    rows.sort()
    print(f"slowest {rows[0][0]:.2f}x  {rows[0][1]}")
    print(f"median  {statistics.median(r[0] for r in rows):.2f}x of {len(rows)} games")
    if gains:
        print(f"against the other build: {min(gains):.2f} to {max(gains):.2f} times as fast, median {statistics.median(gains):.2f}")


if __name__ == "__main__":
    main()
