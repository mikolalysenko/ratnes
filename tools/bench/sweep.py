"""How fast every game of a folder runs, and which are slow.

    python3 -B tools/bench/sweep.py EXE [--frames N] [--below X] [--seed S] [--skip WORD ..]

Every game runs once; those below X times real time run again, the best of five counting. The
speeds are scaled to an idle builder, as with `speed.py --calibrate`.
"""
import argparse
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import speed

UNLICENSED = ("(Unl)", "(Pirate)", "(Hack)", "(Proto", "(Beta", "(Demo", "(Sample", "(Test", "(Program", "[b", "[BIOS]", "(Aftermarket")


def timed(command, calibration, frames, name, repeat):
    best, words = None, ""
    for _ in range(repeat):
        before = calibration.factor()
        spent, done = speed.cpu_seconds(command)
        after = calibration.factor()
        if done.returncode != 0:
            return None, (done.stderr + done.stdout).decode(errors="replace").strip().splitlines()[-1][:150]
        spent = spent * 2 / (before + after)
        if best is None or spent < best:
            best, words = spent, done.stdout.decode().strip()
    return frames / best / (speed.PAL if "(Europe)" in name else speed.NTSC), words


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exe")
    parser.add_argument("--frames", type=int, default=900)
    parser.add_argument("--below", type=float, default=130.0)
    parser.add_argument("--seed", default="5")
    args = parser.parse_args()
    folder = Path(os.environ.get("RATNES_GAMES", "/games")) / "nes-zips"
    archives = [a for a in sorted(folder.glob("*.zip")) if not any(w in a.stem for w in UNLICENSED)]
    speeds, failed = {}, 0
    with tempfile.TemporaryDirectory() as temp:
        calibration = speed.Calibration(args.exe, folder, temp)
        rom = Path(temp) / "game.nes"
        for archive in archives:
            try:
                data = speed.image(archive)
            except (IndexError, OSError) as wrong:
                print(f"       -  {archive.stem}: {wrong!r}", flush=True)
                continue
            rom.write_bytes(data)
            command = [args.exe, "quick", str(rom), str(args.frames), args.seed]
            times, words = timed(command, calibration, args.frames, archive.stem, 1)
            if times is not None and times < args.below and times > 5:
                times, words = timed(command, calibration, args.frames, archive.stem, 4)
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
