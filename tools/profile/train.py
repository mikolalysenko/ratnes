"""Plays the games of tools/bench on a counting build of the emulator, and writes lines of a profile.

    python3 -B tools/profile/train.py calls|functions COUNTING_RATNES OUTPUT

Every game of games.txt, slow.txt and play.txt runs twice with buttons pressed, once with sound and once
without. For the calls, which take several rounds, every second game is enough. The buttons are not those of the benchmarks, so that a measurement isn't made on what the
profile was made from.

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

# Keep both the renderer and the headless path in the profile. One hash
# at the end requests pictures throughout without training on hashing.
MIX = [(300, 1, ["--wav", "/dev/null", "--hash-every", "300"]), (260, 2, [])]

LISTS = ("games.txt", "slow.txt", "play.txt")

# As many of the calls as make up this share of all may be inlined, but at most so many.
HOT_CALLS = 0.97
MOST_CALLS = 1500

PROGRAM = None


def start(path):
    global PROGRAM
    PROGRAM = counts.Program(path)


def play(job):
    rom, pal, frames, seed, more = job
    with tempfile.NamedTemporaryFile("w", suffix=".fm2") as movie:
        movie.write(speed.buttons(frames, seed, pal))
        movie.flush()
        return PROGRAM.run(["run", rom, "--frames", str(frames), "--movie", movie.name, "--force", *more])


def images(folder, temp, every):
    """The images of every so many games, unpacked, and whether each is a PAL console's."""
    paths = []
    names = list(dict.fromkeys(name for listing in LISTS for name in speed.games("", listing)))
    for name in names[::every]:
        archive = folder / (name + ".zip")
        if not archive.exists():
            archive = folder / (speed.title(name) + ".zip")
        path = Path(temp) / f"{len(paths)}.nes"
        path.write_bytes(speed.image(archive))
        paths.append((str(path), speed.is_pal(archive.stem)))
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
        games = images(folder, temp, 2 if args.lines == "calls" else 1)
        jobs = [(rom, pal, *how) for rom, pal in games for how in MIX]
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
