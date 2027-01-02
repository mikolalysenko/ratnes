"""Run the quickstart from outside an extracted archive. No external ROM or video required."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tempfile

# Quickstart outputs, checked with the Rattle binary and native Apple silicon build.
EXPECTED = {
    "dots.nes": "92a42ec0d1ab8e59e9aad9d6a0a757bfaa8a9ad982c5fdbaeb3e116216e0a373",
    "clip.rgb": "88b6ae5b4fecd84c5add7cedcdea4df35377a14a285f1bf093c1ad8a0b3ea78e",
    "guess.rnm": "407b0f7adbda81b02f4b3893148c1b8186f849078d938bdc524b8b8f1036a92d",
    "last.png": "c510ab3934a0c4d3d613be8f3d83dbfeed330e048d5b1e16f3643f7858e98dbc",
    "replay.wav": "e5ac1e7cdebaf54606e08a94234254277857de555a73711cb37ca8699197fed8",
    "end.state": "44466830decb8a94c60cbf8cb585d956928124fd5299fba567cc30843c260c7f",
    "end.key": "3fb9f3e4966341ccf5c4b1c34d94e586ffb9a1608f9de7c13fb1aac2984efa93",
}


def require(value, message):
    if not value:
        raise AssertionError(message)


def run(cmd, folder, env, expected=0):
    result = subprocess.run(cmd, cwd=folder, env=env, capture_output=True, text=True, timeout=120)
    if result.returncode != expected:
        raise RuntimeError(f"{cmd} returned {result.returncode}\n{result.stdout}\n{result.stderr}")
    return result.stdout


def example(folder, ratnes, sentar, env, lifted=False, video=False):
    name = "my example"
    dest = folder / name
    run([*sentar, "demo", name] + (["--video"] if video else []), folder, env)
    run([*sentar, "demo", name], folder, env, expected=2)
    require("board: NROM" in run([ratnes, "info", "dots.nes"], dest, env), "wrong demo cartridge")
    solve = [*sentar, "dots.nes", "clip.rgb", "--raw", "--start", "7", "--pads", "all", "--exhaustive", "0"]
    run([*solve, "--threads", "4", "-o", "guess.rnm", "--review", "review.html"], dest, env)
    run([*solve, "--threads", "1", "-o", "serial.rnm"], dest, env)
    require((dest / "guess.rnm").read_bytes() == (dest / "serial.rnm").read_bytes(),
            "parallel sentar produced different controller inputs")
    report = json.loads((dest / "guess.json").read_bytes())
    require(report["summary"]["exact_pictures"] == 12 and report["histories"] == "1", "unexpected search result")
    rows = [line.split()[2] for line in (dest / "guess.rnm").read_text().splitlines() if line.startswith("f ")]
    require(rows == ["........"] * 7 + (dest / "answers.txt").read_text().splitlines(), "wrong inputs")
    require((dest / "review.html").stat().st_size > 1000, "missing visual review")
    run([*sentar, "verify", "dots.nes", "clip.rgb", "guess.rnm", "-o", "check.json"], dest, env)
    if lifted:
        run([*solve, "--lift", "-o", "lift.rnm"], dest, env)
        require((dest / "lift.rnm").read_bytes() == (dest / "guess.rnm").read_bytes(), "different lifted movie")
    if video:
        run([*sentar, "dots.nes", "clip.mkv", "--fps", "native", "--start", "7", "--pads", "all",
             "--exhaustive", "0", "-o", "video.rnm"], dest, env)
        require((dest / "video.rnm").read_bytes() == (dest / "guess.rnm").read_bytes(), "video mismatch")
    replay = run([ratnes, "run", "dots.nes", "--movie", "guess.rnm", "--time", "--hash",
                  "--png", "last.png", "--wav", "replay.wav", "--save-state", "end.state", "--save-key", "end.key"], dest, env)
    require("frame=19 cycles=563442 sha256=3cb2a35583219764" in replay, "wrong replay timing or picture")
    for file, expected in EXPECTED.items():
        actual = sha256((dest / file).read_bytes()).hexdigest()
        require(actual == expected, f"{file} has unexpected SHA-256 {actual}")
    found = run([ratnes, "search", "dots.nes", "--start-movie", "guess.rnm", "--start-frames", "7",
                 "--buttons", "-,A,B", "--goal", "eq:0000:01", "--max-depth", "2", "--write-movie", "press.rnm"], dest, env)
    require("found depth 1 moves A" in found, "unexpected search witness")
    check = run([ratnes, "run", "dots.nes", "--movie", "press.rnm", "--peek", "0000"], dest, env)
    require("peek 0000=01" in check, "the witness did not replay")
    # Exercise the actual worker API on every OS, with an exact witness to compare.
    beam = [ratnes, "search", "dots.nes", "--start-movie", "guess.rnm", "--start-frames", "7",
            "--buttons", "-,R,L,U,D,B,RB,LB,UB,DB,RA,LA,UA,DA,AB,A", "--goal", "eq:0000:01",
            "--max-depth", "2", "--beam", "8", "--score", "0000"]
    serial = run([*beam, "--threads", "1"], dest, env)
    parallel = run([*beam, "--threads", "2", "--write-movie", "beam.rnm"], dest, env)
    require(serial == parallel and "found depth 1 frames 1 moves A" in parallel, "beam search differs")
    require((dest / "beam.rnm").read_bytes() == (dest / "press.rnm").read_bytes(), "wrong beam witness")
    idle = run([*beam[:3], *beam[5:], "--threads", "2", "--write-movie", "idle.rnm"], dest, env)
    require(serial == idle, "starting from power-on changed the search")
    verify = run([ratnes, "run", "dots.nes", "--movie", "idle.rnm", "--peek", "0000"], dest, env)
    require("peek 0000=01" in verify, "the movie from power-on did not replay")
    pair = beam.copy()
    pair[pair.index("--buttons") + 1] = "-,-/A,R/B,U/R,D/L,B/B,RB,LB,UB,DB,RA,LA,UA,DA,AB,A/R"
    result = run([*pair, "--threads", "2", "--write-movie", "both.rnm"], dest, env)
    require("found depth 1 frames 1 moves A/R" in result, "unexpected two-pad witness")
    again = [ratnes, "run", "dots.nes", "--movie", "both.rnm", "--peek", "0000", "--hash-every", "3", "--hash"]
    visible = run(again, dest, env)
    require("peek 0000=01" in visible and visible == run([*again, "--draw-all"], dest, env),
            "two-pad replay or frame selection differs")


def verify_files(root):
    names = set()
    for line in (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        expected, name = line.split("  ", 1)
        path = root / name
        require(path.resolve().is_relative_to(root), f"unexpected path {name}")
        require(name not in names, f"duplicate file {name}")
        names.add(name)
        require(sha256(path.read_bytes()).hexdigest() == expected, f"damaged file {name}")
    require({"BUILD.txt", "LICENSE", "guide.html", "app/smoke.py"}.issubset(names), "incomplete package")
    guide = (root / "guide.html").read_text(encoding="utf-8")
    require('href="README.md"' in guide and 'href="BUILD.txt"' in guide, "guide links are missing")
    print("Verified", len(names), "file checksums.")


def check_planner(folder, ratnes, planner, env):
    """Exercise translation and full replay with independent cache and input paths."""
    env = dict(env, ROUTE_CACHE=str(folder / "planner cache"))
    dest = folder / "my example"
    check = run([planner, "check", "dots.nes", "--movie", "guess.rnm"], dest, env)
    require(check.count(", 19 frames equal") == 2, "planner and ratnes disagree on demo RAM")
    report = run([planner, "search", "press.txt", "--threads", "2", "-o", "translated.fm2"], dest, env)
    require("goal after 1 inputs, frame 8" in report, "translated search missed the goal")
    result = run([ratnes, "run", "dots.nes", "--movie", "translated.fm2", "--peek", "0000"], dest, env)
    require("peek 0000=01" in result, "translated result failed independent replay")
    print("Verified 19 frames of RAM on both planner CPUs, translated search and replay at frame 8.")


def check_bundle(root, folder, video, translate=False):
    verify_files(root)
    env = os.environ.copy()
    for var in ("RATNES", "SENTAR_PROBE", "PYTHONPATH", "PYTHONHOME"):
        env.pop(var, None)
    suffix = ".exe" if os.name == "nt" else ""
    ratnes, sentar = root / ("ratnes" + suffix), root / ("sentar" + suffix)
    planner = root / ("ratnes-route" + suffix)
    version = (root / "BUILD.txt").read_text(encoding="utf-8").splitlines()[0].split()[-1]
    for program in (ratnes, sentar, planner):
        reported = run([program, "--version"], folder, env).strip()
        expected = program.stem + " " + version
        if program == ratnes and not (root / "liftcheck").is_file():
            expected += " (native Rust, unverified)"
        require(reported == expected, f"expected {expected!r}, got {reported!r}")
        print(reported)
    python = root / ("python/python.exe" if suffix else "python/bin/python3.13")
    code = ("import sys,ctypes; sys.path.insert(0,sys.argv[1]); import numpy; "
            "from tools.sentar.smb_lift import library; "
            "lib=ctypes.CDLL(str(library(sys.argv[2]))); "
            "lib.lift_load_rom_mem, lib.lift_init, lib.lift_step_fast; "
            "print(numpy.__version__, lib.state_size(), lib.rom_size())")
    print("NumPy and library sizes", run([python, "-I", "-B", "-c", code, root / "app", folder], folder, env).strip())
    print(run([python, "-I", "-B", root / "app/check_pixels.py"], folder, env).strip())
    for cmd in ("demo", "sync", "splits", "time", "scan", "compare", "tally", "verify", "inputs", "route", "continuity"):
        run([sentar, cmd, "--help"], folder, env)
    example(folder, ratnes, [sentar], env, lifted=True, video=video)
    demo = folder / "my example" / "dots.nes"
    bench = root / "app/tools/bench"
    elapsed = run([python, "-I", "-B", bench / "speed.py", ratnes, "--rom", demo, "--wall",
                   "--seed", "17", "--frames", "90", "--repeat", "1", "--sound"], folder, env)
    require("fps" in elapsed, "the playback benchmark failed")
    layers = run([python, "-I", "-B", bench / "beam.py", ratnes, demo, "--threads", "2",
                  "--layers", "3", "--repeat", "1"], folder, env)
    require("3 layers" in layers and "Speedup" in layers, "the beam benchmark failed")
    run([planner, "--help"], folder, env)
    probe = json.loads(run([planner, "probe", demo, "--start-frames", "7",
                            "--buttons", "A,B", "--json"], folder, env))
    require(probe["ram"]["0000"] == [0, 1, 2], "controller probe missed the demo goal byte")
    scan = json.loads(run([planner, "probe", demo, "--start-frames", "0", "--scan", "7",
                           "--buttons", "A,B", "--json"], folder, env))
    require(0 < scan["start"] < 7 and scan["ram"]["0000"] == [0, 1, 2], "input scan failed")
    if translate:
        check_planner(folder, ratnes, planner, env)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--video", action="store_true", help="also test lossless FFV1 via FFmpeg")
    p.add_argument("--planner", action="store_true", help="also translate and replay the demo with a C compiler")
    args = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="ratnes example ") as d:
        check_bundle(args.directory.resolve(), Path(d), args.video, args.planner)
    print("Verified 12 pictures, 19 rows, state, key, audio, screenshot, input recovery and search.")


if __name__ == "__main__":
    main()
