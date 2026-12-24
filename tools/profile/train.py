"""Plays the games of tools/bench on a counting build of racecheck, and writes lines of a profile.

    python3 -B tools/profile/train.py calls|functions COUNTING_RACECHECK OUTPUT

The mix stands for real use: every game of games.txt, slow.txt and play.txt runs with buttons
pressed on the fast path, with picture and sound and without, and for a few frames on the plain
path, which would otherwise drown the rest. The seeds are not those that the benchmarks use, so that a
measurement isn't made on what the profile was made from.

The games are not part of the repository: RATNES_GAMES names the folder that has nes-zips/.
"""
import argparse
import concurrent.futures
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "bench"))
sys.path.insert(0, str(HERE))
import counts  # noqa: E402
import speed  # noqa: E402

# How to run it, for how many frames, and the seed of the buttons.
MIX = [("play", 700, 1), ("quick", 600, 2), ("draw", 200, 3), ("slow", 15, 4)]

LISTS = ("games.txt", "slow.txt", "play.txt")

# As many of the calls as make up this share of all may be inlined, but at most so many.
HOT_CALLS = 0.97
MOST_CALLS = 1500

PROGRAM = None


def start(path):
    global PROGRAM
    PROGRAM = counts.Program(path)


def play(job):
    rom, mode, frames, seed = job
    return PROGRAM.run([mode, rom, str(frames), str(seed)])


def images(folder, temp):
    """The games' images, unpacked."""
    paths = []
    names = list(dict.fromkeys(name for listing in LISTS for name in speed.games("", listing)))
    for name in names:
        archive = folder / (name + ".zip")
        if not archive.exists():
            archive = folder / (speed.title(name) + ".zip")
        path = Path(temp) / f"{len(paths)}.nes"
        path.write_bytes(speed.image(archive))
        paths.append(str(path))
    return paths


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("lines", choices=["calls", "functions"])
    parser.add_argument("exe")
    parser.add_argument("output", type=Path)
    parser.add_argument("--jobs", type=int, default=3)
    args = parser.parse_args()
    folder = Path(os.environ.get("RATNES_GAMES", "/games")) / "nes-zips"
    start(args.exe)
    total = [0] * PROGRAM.blocks
    with tempfile.TemporaryDirectory() as temp:
        jobs = [(rom, *how) for rom in images(folder, temp) for how in MIX]
        with concurrent.futures.ProcessPoolExecutor(args.jobs, initializer=start, initargs=(args.exe,)) as pool:
            for done in pool.map(play, jobs):
                total = [a + b for a, b in zip(total, done)]
    if args.lines == "calls":
        lines = PROGRAM.call_lines(total, HOT_CALLS, MOST_CALLS)
    else:
        lines = PROGRAM.function_lines(total)
    args.output.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"{len(jobs)} runs: {len(lines)} lines of {args.lines}, {args.output.stat().st_size} bytes")


if __name__ == "__main__":
    main()
