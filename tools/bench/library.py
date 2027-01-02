"""Check replay and deterministic beam search across a private game index.

RATNES_GAMES contains index.tsv and nes-zips/. Only counts and a digest of
the complete run are printed. Use the same index order on both platforms.
"""
import argparse
import concurrent.futures
import csv
import hashlib
import os
from pathlib import Path
import random
import subprocess
import tempfile
import zipfile


def movie(region, frames, pairs=False):
    # Pause on the title screen before trying Start. No opposing directions.
    lines = ["rnm 1", "region " + region, "power-on.ram fill:00", "power-on.alignment 0",
             "port0 gamepad", "port1 gamepad" if pairs else "port1 none", "port2 none"]
    rng = random.Random(773)
    for i in range(frames):
        if i % 7 == 0:
            held = rng.choice(["........", "R.......", ".L......", "R.....BA",
                               "..D.....", ".......A", "......B.", "...U...A"])
        pad = "........" if i < 32 else "....T..." if i % 96 == 32 else held
        second = ("....T..." if i % 96 == 42 else held) if pairs else "-"
        lines.append("f . " + pad + " " + second)
    return "\n".join(lines) + "\n"


def run(exe, directory, *args, expect=0):
    p = subprocess.run([exe, *args], cwd=directory, capture_output=True, timeout=120)
    if p.returncode != expect:
        message = p.stderr.decode(errors="replace").splitlines()
        raise ValueError(f"{args[0]} exited {p.returncode} {message[:1]}")
    return p.stdout


def check(args, row):
    with tempfile.TemporaryDirectory(prefix="ratnes-library-") as tmp:
        d = Path(tmp)
        with zipfile.ZipFile(args.games / "nes-zips" / row["zip"]) as z:
            image = z.read(row["file"])
        h = hashlib.sha256(image)
        (d / "game.nes").write_bytes(image)
        info = run(args.exe, tmp, "info", "game.nes")
        h.update(info)
        fields = dict(line.split(": ", 1) for line in info.decode().splitlines())
        (d / "start.rnm").write_bytes(movie(fields["region"], args.frames, args.pairs).encode())
        replay = ["run", "game.nes", "--movie", "start.rnm", "--time",
                  "--wav", "audio.wav", "--save-state", "state", "--save-key", "key"]
        output = run(args.exe, tmp, *replay, "--hash-every", "60")
        if output.count(b"sha256=") != args.frames // 60:
            raise ValueError("missing picture hashes")
        h.update(output)
        files = {name: (d / name).read_bytes() for name in ("audio.wav", "key", "state")}
        for name, data in files.items():
            h.update(data)
            (d / name).unlink()
        timing = run(args.exe, tmp, *replay)
        if timing.splitlines() != [line for line in output.splitlines() if b"sha256=" not in line]:
            raise ValueError("running without pictures changed timing")
        for name, data in files.items():
            if (d / name).read_bytes() != data:
                raise ValueError(f"running without pictures changed {name}")
        # An impossible pair of goals forces the same amount of search in
        # every game. Two layers exercise state restoration and tie breaking.
        buttons = "-,R,L,U,D,A,B,RA,LA,UA,DA,RB,LB,UB,DB,AB"
        if args.pairs:
            buttons = "-,R,L,A,B,-/R,-/L,-/A,-/B,R/R,L/R,A/R,R/A,RA/RB,-/T,T/T"
        beam = ["search", "game.nes", "--start-movie", "start.rnm", "--start-frames", "60",
                "--buttons", buttons, "--beam", "8",
                "--score", "0011+0010", "--max-depth", "2", "--max-states", "256",
                "--goal", "eq:0000:00", "--goal", "eq:0000:01"]
        serial = run(args.exe, tmp, *beam, "--threads", "1", expect=1)
        parallel = run(args.exe, tmp, *beam, "--threads", "4", expect=1)
        if serial != parallel or b"depth 2 states" not in serial or b"not found" not in serial:
            raise ValueError("different or incomplete search traces")
        h.update(serial)
        return h.digest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("exe", type=Path)
    p.add_argument("--games", type=Path, default=Path(os.environ.get("RATNES_GAMES", "/games")))
    p.add_argument("--frames", type=int, default=600)
    p.add_argument("--pairs", action="store_true", help="drive both controllers in replay and search")
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--limit", type=int, help="check only this many entries")
    p.add_argument("--details", type=Path, help="write private per-row digests for comparing runs")
    args = p.parse_args()
    if args.frames < 60 or args.frames % 60 or args.jobs < 1 or (args.limit is not None and args.limit < 1):
        p.error("frames must be a positive multiple of 60, jobs and limit must be positive")
    args.exe = args.exe.resolve(strict=True)
    with (args.games / "index.tsv").open(encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE))[:args.limit]
    if not rows:
        p.error("empty index")
    errors, details = 0, []
    total = hashlib.sha256()
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = [pool.submit(check, args, row) for row in rows]
        for i, future in enumerate(futures, 1):
            try:
                digest = future.result()
            except Exception as error:
                errors += 1
                print(f"Row {i}: {type(error).__name__}", str(error) if isinstance(error, ValueError) else "", flush=True)
                digest = b""
            total.update(digest)
            details.append(f"{i} {digest.hex()}\n")
            if i % 100 == 0:
                print(i, "checked,", errors, "failures", flush=True)
    if args.details:
        args.details.write_text("".join(details), encoding="ascii")
    print(len(rows) - errors, "of", len(rows), "matched,", len(set(r['mapper'] for r in rows)),
          "indexed mappers,", args.frames, "frames each, beam with 1 and 4 threads",
          "and two controllers" if args.pairs else "and one controller")
    if errors:
        raise SystemExit(1)
    print("SHA-256 of the ordered results", total.hexdigest())


if __name__ == "__main__":
    main()
