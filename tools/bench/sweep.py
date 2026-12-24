"""How fast every game of a folder runs, and which are slow.

    python3 -B tools/bench/sweep.py EXE [--frames N] [--below X] [--repeat N] [--seed S]

Every game runs until it is X times as fast as real time, 30 times at most, and its best run
counts.
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import speed

UNLICENSED = ("(Unl)", "(Pirate)", "(Hack)", "(Proto", "(Beta", "(Demo", "(Sample", "(Test", "(Program", "[b", "[BIOS]", "(Aftermarket")


def timed(command, frames, name, repeat, enough):
    """The best of up to `repeat` runs, in times real time: on a busy machine the best of many
    short runs is steady, and it was reached."""
    best, words = 0, ""
    for _ in range(repeat):
        spent, done = speed.cpu_seconds(command)
        if done.returncode != 0:
            return None, (done.stderr + done.stdout).decode(errors="replace").strip().splitlines()[-1][:150]
        times = frames / spent / (speed.PAL if "(Europe)" in name else speed.NTSC)
        if times > best:
            best, words = times, done.stdout.decode().strip()
        if best >= enough:
            break
    return best, words


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exe")
    parser.add_argument("--frames", type=int, default=900)
    parser.add_argument("--below", type=float, default=100.0, help="run a game again while it is slower")
    parser.add_argument("--repeat", type=int, default=30)
    parser.add_argument("--seed", default="5")
    args = parser.parse_args()
    folder = Path(os.environ.get("RATNES_GAMES", "/games")) / "nes-zips"
    archives = [a for a in sorted(folder.glob("*.zip")) if not any(w in a.stem for w in UNLICENSED)]
    speeds, failed = {}, 0
    with tempfile.TemporaryDirectory() as temp:
        speed.pin()
        rom = Path(temp) / "game.nes"
        for archive in archives:
            try:
                data = speed.image(archive)
            except (IndexError, OSError) as wrong:
                print(f"       -  {archive.stem}: {wrong!r}", flush=True)
                continue
            rom.write_bytes(data)
            command = [args.exe, "quick", str(rom), str(args.frames), args.seed]
            times, words = timed(command, args.frames, archive.stem, args.repeat, args.below)
            if times is None:
                failed += 1
                print(f"       -  {archive.stem}: {words}", flush=True)
                continue
            speeds[archive.stem] = times
            if times < args.below:
                mapper = (data[7] & 0xF0) | (data[6] >> 4) | ((data[8] & 0x0F) << 8 if data[7] & 0x0C == 8 else 0)
                print(f"{times:8.1f}  {mapper:3}  {archive.stem}  {words}", flush=True)
    order = sorted(speeds.values())
    print(f"{len(order)} games, {failed} failed; below 100x: {sum(t < 100 for t in order)}; "
          f"slowest {order[0]:.1f}x, median {order[len(order) // 2]:.1f}x")


if __name__ == "__main__":
    main()
