"""How fast every game of a folder runs, and which are slow.

    python3 -B tools/bench/sweep.py EXE [--race play] [--frames N] [--below X] [--repeat N] [--seed S]
    python3 -B tools/bench/sweep.py EXE --check compare-state [--part 1/8] ..

Every game runs until it is X times as fast as real time, N times at most, and its best run
counts. With --check, every game is run once the fast way and the slow way instead, and the
games in which they differ are listed.
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import speed

UNLICENSED = ("(Unl)", "(Pirate)", "(Hack)", "(Proto", "(Beta", "(Demo", "(Sample", "(Test", "(Program", "[b", "[BIOS]", "(Aftermarket")


def timed(command, frames, name, repeat, enough, yardstick):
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
            return best, words
    if yardstick is None:
        return best, words
    spent, _ = speed.scaled(command, 9, yardstick)
    return frames / spent / (speed.PAL if "(Europe)" in name else speed.NTSC), words


def check(args, archives, folder, temp):
    """Runs `racecheck MODE` on each game and prints those that don't end well."""
    rom, wrong, ran = Path(temp) / "game.nes", 0, 0
    for archive in archives:
        try:
            rom.write_bytes(speed.image(archive))
        except (IndexError, OSError):
            continue
        _, done = speed.cpu_seconds([args.exe, args.check, str(rom), str(args.frames), args.seed])
        said = (done.stdout + done.stderr).decode(errors="replace").strip()
        ran += 1
        if done.returncode != 0 or "same for" not in said:
            wrong += 1
            print(f"{archive.stem}: exit {done.returncode}: {said[:300]}", flush=True)
    print(f"{ran} games ran, {wrong} not the same")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exe")
    parser.add_argument("--frames", type=int, default=900)
    parser.add_argument("--below", type=float, default=100.0, help="run a game again while it is slower")
    parser.add_argument("--repeat", type=int, default=10)
    parser.add_argument("--yardstick", default="", help="as with speed.py, for the games that stay below X")
    parser.add_argument("--seed", default="5")
    parser.add_argument("--race", default="quick", help="quick: no picture and no sound; draw: with a picture; play: with both")
    parser.add_argument("--check", default="", help="compare, compare-state or another mode of racecheck")
    parser.add_argument("--part", default="1/1", help="K/N: only each Nth game, from the Kth on")
    args = parser.parse_args()
    folder = Path(os.environ.get("RATNES_GAMES", "/games")) / "nes-zips"
    archives = [a for a in sorted(folder.glob("*.zip")) if not any(w in a.stem for w in UNLICENSED)]
    part, parts = (int(n) for n in args.part.split("/"))
    archives = archives[part - 1::parts]
    if args.check:
        with tempfile.TemporaryDirectory() as temp:
            check(args, archives, folder, temp)
        return
    speeds, failed = {}, 0
    with tempfile.TemporaryDirectory() as temp:
        speed.pin()
        yardstick = speed.Yardstick(args.yardstick, folder, temp) if args.yardstick else None
        rom = Path(temp) / "game.nes"
        for archive in archives:
            try:
                data = speed.image(archive)
            except (IndexError, OSError) as wrong:
                print(f"       -  {archive.stem}: {wrong!r}", flush=True)
                continue
            rom.write_bytes(data)
            command = [args.exe, args.race, str(rom), str(args.frames), args.seed]
            times, words = timed(command, args.frames, archive.stem, args.repeat, args.below, yardstick)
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
