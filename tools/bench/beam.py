"""Compare two beam searches and check every reported layer.

From a checkout, run python3 -B tools/bench/beam.py /path/to/ratnes.
Without a cartridge this generates the route suite's jumping game.
"""
import argparse
import hashlib
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
import time


def generated(folder):
    root = Path(__file__).resolve().parents[2]
    if not (root / "tests" / "test_route.py").is_file():
        raise SystemExit("Pass a cartridge after the executable, for example example/dots.nes from sentar demo.")
    sys.path[:0] = [str(root), str(root / "tests")]
    from test_route import walker
    path = folder / "walker.nes"
    path.write_bytes(walker(wind=True))
    return path


def idle(args, game, folder):
    # Early binaries require an explicit movie even for a silent prefix.
    info = subprocess.check_output([args.exe, "info", game])
    region = dict(line.split(": ", 1) for line in info.decode().splitlines())["region"]
    pair = "/" in args.buttons
    lines = ["rnm 1", f"region {region}", "power-on.ram fill:00", "power-on.alignment 0",
             "port0 gamepad", "port1 gamepad" if pair else "port1 none", "port2 none"]
    frame = "f . ........ ........\n" if pair else "f . ........ -\n"
    path = folder / "idle.rnm"
    path.write_bytes(("\n".join(lines) + "\n" + frame * args.start_frames).encode())
    return path


def run(exe, threads, command, layers):
    args = [exe, *command]
    if threads is not None:
        args += ["--threads", str(threads)]
    start = time.perf_counter()
    process = subprocess.run(args, capture_output=True)
    elapsed = time.perf_counter() - start
    trace = process.stdout
    counts = re.findall(rb"^depth (\d+) states .* expanded (\d+) ", trace, re.M)
    if (process.returncode != 1 or b"not found" not in trace or len(counts) != layers
            or any(int(page) != i for i, (page, _) in enumerate(counts, 1))):
        sys.stderr.buffer.write(process.stdout[-500:] + process.stderr[-500:])
        raise SystemExit(f"Incomplete run of {exe}, exit {process.returncode}")
    return trace, sum(int(count) for _, count in counts), elapsed


def compare(args, game):
    # Mutually exclusive goals prevent an accidental early win.
    command = ["search", game, "--start-frames", str(args.start_frames),
               "--buttons", args.buttons, "--goal", "eq:0000:00", "--goal", "eq:0000:01",
               "--max-depth", str(args.layers), "--beam", str(args.width), "--score", args.score,
               "--max-states", str(args.width * len(args.buttons.split(",")))]
    command += ["--start-movie", args.movie]
    baseline = args.against_threads if args.against else 1
    cases = [(args.against or args.exe, baseline), (args.exe, args.threads)]
    times = [[], []]
    reference = None
    for repeat in range(args.repeat):
        for i in (0, 1) if repeat % 2 == 0 else (1, 0):
            trace, frames, elapsed = run(*cases[i], command, args.layers)
            if reference is not None and trace != reference:
                raise SystemExit("Layer traces differ. No speed comparison is valid.")
            reference = trace
            times[i].append(elapsed)
    medians = [statistics.median(t) for t in times]
    print(f"{args.layers} layers, {frames} logical frame steps, SHA-256 {hashlib.sha256(reference).hexdigest()}")
    for (exe, threads), seconds in zip(cases, medians):
        unit = "thread" if threads == 1 else "threads"
        print(f"{exe} ({threads or 'default'} {unit}) {seconds:.5f} s, {frames / seconds:.0f} logical steps/s")
    print(f"Speedup {medians[0] / medians[1]:.2f}x across {args.repeat} alternating pairs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path)
    parser.add_argument("game", type=Path, nargs="?", help="an uncompressed cartridge image")
    parser.add_argument("--against", type=Path, help="baseline binary at its defaults (otherwise EXE --threads 1)")
    parser.add_argument("--against-threads", type=int, help="set the worker count for --against")
    parser.add_argument("--threads", type=int, default=8)
    parser.add_argument("--repeat", type=int, default=3)
    parser.add_argument("--layers", type=int, default=35)
    parser.add_argument("--width", type=int, default=128)
    parser.add_argument("--movie", type=Path, help="RNM with the initial controller inputs")
    parser.add_argument("--start-frames", type=int, default=12)
    parser.add_argument("--buttons", default="-,R,L,A,B,RA,RB,RBA,D,U")
    parser.add_argument("--score", default="0011+0010+0012")
    args = parser.parse_args()
    if min(args.repeat, args.layers, args.width) < 1 or args.start_frames < 0 or not 1 <= args.threads <= 64:
        parser.error("use positive counts, 1–64 threads and a nonnegative prefix length")
    if args.against_threads is not None and (not args.against or not 1 <= args.against_threads <= 64):
        parser.error("--against-threads needs --against and a worker count from 1 to 64")
    args.exe = args.exe.resolve(strict=True)
    if args.against:
        args.against = args.against.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="ratnes-beam-") as folder:
        game = args.game or generated(Path(folder))
        args.movie = args.movie or idle(args, game, Path(folder))
        compare(args, game)


if __name__ == "__main__":
    main()
