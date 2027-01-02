"""Measure single-game headless replay across every .nes member of a private ZIP library.

    python3 -B tools/bench/sweep.py EXE --frames 1200 --repeat 3 --seed 17 --minimum 1000

Report the slowest individual median, including process startup. Use the exact
emulated duration printed by ratnes, including the short first frame. A bad
archive, failed run, incomplete replay or missed minimum makes the command fail.
Only row numbers, mapper numbers and summary statistics are printed by default.
With --check, run separate untimed comparisons against cycle-by-cycle execution
and, if supplied, the old build. Use --check-only for a correctness pass alone.
Use --rows to reproduce individual results on an unchanged library.
"""
import argparse
from fractions import Fraction
import os
from pathlib import Path
import re
import statistics
import subprocess
import tempfile
import time
import zipfile

if __package__:
    from . import speed
else:
    import speed


def elapsed(output, frames):
    """Check completion before crediting the emulator for the work."""
    counts = re.findall(rb"^frames: (\d+)$", output, re.M)
    times = re.findall(rb"^exact: (\d+) \+ (\d+)/(\d+) s$", output, re.M)
    if counts != [str(frames).encode()] or len(times) != 1:
        raise ValueError("incomplete replay")
    whole, num, den = map(int, times[0])
    if num >= den or (whole == 0 and num == 0):
        raise ValueError("invalid duration")
    return whole + Fraction(num, den)


def execute(exe, command):
    start = time.perf_counter_ns()
    result = subprocess.run([exe, *command], capture_output=True, timeout=180)
    ns = time.perf_counter_ns() - start
    if result.returncode:
        raise ValueError(f"{command[0]} exited {result.returncode}")
    return result.stdout.replace(b"\r\n", b"\n"), ns


def verify(exe, command, frames, folder, against):
    """Compare the complete state even when no picture or sound is requested."""
    state, sound, coverage = (folder / name for name in ("end.state", "audio.wav", "coverage"))
    replay = [*command, "--save-state", state]
    media = ["--hash-every", "1", "--wav", sound]

    def run(build, draw, cycles=False):
        # Never compare with a file from a previous invocation if a build
        # returns success without delivering the output it was asked for.
        state.unlink(missing_ok=True)
        sound.unlink(missing_ok=True)
        flags = media if draw else []
        if cycles:
            flags = [*flags, "--coverage", coverage]
        output, _ = execute(build, [*replay, *flags])
        elapsed(output, frames)
        if output.count(b"sha256=") != (frames if draw else 0):
            raise ValueError("missing or extra picture")
        return state.read_bytes(), output.splitlines(), sound.read_bytes() if draw else None

    expected = run(exe, True, cycles=True)
    saved, lines, _ = expected
    blind = (saved, [s for s in lines if b"sha256=" not in s], None)
    if run(exe, False) != blind:
        raise ValueError("headless state or timing differs")
    if run(exe, True) != expected:
        raise ValueError("state, timing, picture or sound differs")
    if against and run(against, False) != blind:
        raise ValueError("baseline state or timing differs")
    if against and run(against, True) != expected:
        raise ValueError("baseline state, timing, picture or sound differs")


def measure(args, rom):
    info, _ = execute(args.exe, ["info", rom])
    fields = dict(line.split(b": ", 1) for line in info.splitlines())
    region = fields.get(b"region")
    if region not in (b"ntsc", b"pal", b"dendy"):
        raise ValueError("unknown region")
    mapper = int(fields.get(b"mapper", b""))
    command = ["run", rom, "--frames", str(args.frames), "--time"]
    if args.seed:
        movie = rom.with_suffix(".fm2")
        movie.write_bytes(speed.buttons(args.frames, args.seed, region != b"ntsc").encode())
        command += ["--movie", movie, "--force", "--region", region.decode()]
    if args.check or args.check_only:
        verify(args.exe, command, args.frames, rom.parent, args.against)
        if args.check_only:
            return mapper, None, None
    builds = [args.exe] + ([args.against] if args.against else [])
    samples = [[] for _ in builds]
    expected = None
    for trial in range(args.repeat):
        order = range(len(builds))
        for i in reversed(order) if trial % 2 else order:
            output, ns = execute(builds[i], command)
            if expected is not None and output != expected:
                raise ValueError("timing or lag differs")
            expected = output
            samples[i].append(ns)
    duration = elapsed(expected, args.frames)
    medians = [statistics.median(map(Fraction, times)) for times in samples]
    rate = duration * 10**9 / medians[0]
    return mapper, rate, float(medians[-1] / medians[0])


def sweep(args, rom):
    archives = sorted(p for p in args.games.iterdir() if p.suffix.lower() == ".zip")
    rows, errors, empty, count = [], 0, 0, 0
    selected = set(args.rows)
    if selected:
        print(f"Subset of {len(selected)} requested image rows", flush=True)
    for index, path in enumerate(archives, 1):
        try:
            with zipfile.ZipFile(path) as z:
                members = [m for m in z.infolist() if m.filename.lower().endswith(".nes")]
                if not members:
                    empty += 1
                for member in members:
                    count += 1
                    if selected and count not in selected:
                        continue
                    try:
                        rom.write_bytes(z.read(member))
                        mapper, rate, gain = measure(args, rom)
                        rows.append((rate, count, mapper, gain))
                        if args.details and args.check_only:
                            print(f"row {count} mapper {mapper} checked {path.stem}", flush=True)
                        elif args.details:
                            print(f"row {count} mapper {mapper} {float(rate):.3f}x {gain:.3f}x {path.stem}", flush=True)
                    except (OSError, ValueError, subprocess.TimeoutExpired, zipfile.BadZipFile) as error:
                        errors += 1
                        reason = str(error) if args.details else type(error).__name__
                        print(f"row {count} failed ({reason})", flush=True)
        except (OSError, zipfile.BadZipFile) as error:
            errors += 1
            print(f"archive {index} failed ({type(error).__name__})", flush=True)
        if not selected and index % 200 == 0:
            print(f"{index}/{len(archives)} archives, {errors} failures", flush=True)
    for row in sorted(r for r in selected if r < 1 or r > count):
        print(f"row {row} missing")
        errors += 1
    print(f"{len(archives)} archives, {empty} without .nes files, {count} images, {errors} failures")
    return rows, errors


def report(rows, errors, minimum, against):
    if not rows:
        raise SystemExit("no game ran")
    rows.sort()
    for rate, index, mapper, gain in rows[:10]:
        compare = f"  {gain:.3f}x baseline" if against else ""
        print(f"row {index} mapper {mapper}  {float(rate):.3f}x{compare}")
    median = statistics.median(r[0] for r in rows)
    print(f"slowest {float(rows[0][0]):.3f}x  median {float(median):.3f}x")
    if against:
        print(f"median speedup {statistics.median(r[3] for r in rows):.3f}x")
    passed = sum(rate >= minimum for rate, *_ in rows)
    print(f"{passed}/{len(rows)} successful replays at or above {minimum}x realtime")
    if errors or passed != len(rows):
        raise SystemExit(1)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("exe", type=Path)
    parser.add_argument("--against", type=Path)
    parser.add_argument("--games", type=Path, default=Path(os.environ.get("RATNES_GAMES", "/games")) / "nes-zips")
    parser.add_argument("--frames", type=int, default=1200)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--seed", type=int, default=17, help="as in speed.py, 0 leaves both pads idle")
    parser.add_argument("--minimum", type=int, default=1000)
    parser.add_argument("--rows", type=int, nargs="+", default=[], help="only run these image rows (one-based)")
    verify_mode = parser.add_mutually_exclusive_group()
    verify_mode.add_argument("--check", action="store_true", help="compare state, pictures and audio before timing")
    verify_mode.add_argument("--check-only", action="store_true", help="only compare state, pictures and audio")
    parser.add_argument("--details", action="store_true", help="print private titles and per-image rates")
    args = parser.parse_args()
    if min(args.frames, args.repeat) < 1 or args.minimum < 0:
        parser.error("frames and repeat must be positive, minimum must be nonnegative")
    if args.check_only:
        print(f"Checking {args.frames} frames per image, seed {args.seed}", flush=True)
    else:
        print(f"Elapsed time for {args.frames} frames, {args.repeat} runs per build, seed {args.seed}", flush=True)
    with tempfile.TemporaryDirectory() as temp:
        rows, errors = sweep(args, Path(temp) / "game.nes")
    if args.check_only:
        print(f"{len(rows)} images matched cycle-by-cycle state, timing, pictures and sound")
        if errors or not rows:
            raise SystemExit(1)
    else:
        report(rows, errors, args.minimum, args.against)


if __name__ == "__main__":
    main()
