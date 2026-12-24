#!/usr/bin/env python3
"""Compares `ratnes run` with itself: the fast path against cycle by cycle, which `--coverage` asks for.

    tools/builder.sh run sh -c 'python3 -B tools/bench/beside.py /work/build/ratnes-dev'

What is compared is what stands beside the console and what the command line adds: the panel of the
Vs. System and its PPUs, the Arkanoid controller, disks, movies with events in the middle of frames,
runs of so many cycles, and the sound. Every frame's picture, the RAM at the end and each sample of the
sound have to be the same. `--time` has both ways' speed instead.
"""
import argparse
import os
import random
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent.parent / "tests")]

import fuzz
import fuzz_disk
import speed

PADS = "RLDUTSBA"
RAM = ",".join(f"{a:04X}" for a in range(0x800))


def vs_image(rng, ppu, hardware=0, mapper=99):
    """`fuzz.py`'s program on a Vs. System. It reads both ports now and then."""
    text = "    lda $4016\n    jmp step\n"
    if text not in fuzz.MAIN:
        raise ValueError("fuzz.py's program has changed")
    kept, fuzz.MAIN = fuzz.MAIN, fuzz.MAIN.replace(text, "    lda $4016\n    eor $12\n    eor $4017\n    sta $12\n    jmp step\n")
    prg = fuzz.banks(32, rng)
    fuzz.MAIN = kept
    head = bytes([0x4E, 0x45, 0x53, 0x1A, 2, 2, (mapper & 0x0F) << 4 | rng.randrange(2), mapper & 0xF0 | 0x09])
    head += bytes([0, 0, 0, 0, 0, ppu | hardware << 4, 0, 4])
    return head + prg + rng.randbytes(16384)


def panel(rng, frames):
    items = [f"dip={rng.randrange(256):02X}", rng.choice(["left", "right"])]
    items += [f"{rng.choice(['coin', 'coin2'])}={rng.randrange(frames)}" for _ in range(4)]
    first = rng.randrange(frames)
    items.append(f"service={first}-{first + rng.randrange(9)}")
    return ",".join(items + (["main"] if rng.random() < 0.2 else []))


def vaus(rng, frames, socket):
    turns, frame = [], 0
    while frame < frames:
        turns.append(f"{frame}={rng.randrange(512)}{rng.choice(['', '+'])}")
        frame += rng.randrange(1, 12)
    return f"{socket}:" + ",".join(turns)


def pad(rng):
    return "".join(c if rng.random() < 0.2 else "." for c in PADS)


def movie(rng, frames, events, commands):
    """Buttons and now and then one of the `commands` for each frame, and events at any cycle."""
    lines = ["rnm 1", "region ntsc", "power-on.ram fill:00", "power-on.alignment 0", "port0 gamepad", "port1 gamepad", "port2 none"]
    held = pad(rng)
    for i in range(frames):
        held = pad(rng) if i % 5 == 0 else held
        flags = rng.choice(commands) if rng.random() < 0.03 else "."
        lines.append(f"f {flags} {held} {pad(rng)}")
    for cycle in sorted(rng.randrange(1000, frames * 29780) for _ in range(events)):
        flags = rng.choice([".", ".", ".", ".", ".", ".", "r", "p"])
        lines.append(f"e {cycle} {flags} {pad(rng)} {pad(rng)}")
    return "\n".join(lines) + "\n"


def cases(args, folder):
    """Names, images and arguments."""
    frames = args.frames
    for n in range(args.rounds):
        rng = random.Random(f"{args.seed} {n}")
        ppu = [0, 2, 3, 4, 5, 8, 9, 10, 11][n % 9]
        yield f"vs {n} ppu {ppu}", vs_image(rng, ppu), ["--panel", panel(rng, frames)]
        script = folder / "vs.rnm"
        script.write_text(movie(rng, frames, 0, ["r", "+10", "+10"]))
        yield f"vs {n} movie", vs_image(rng, ppu), ["--panel", panel(rng, frames), "--movie", str(script), "--force"]
        image = fuzz.image(0, 0, 32, 8, 0, 8, False, 0, rng)
        yield f"vaus {n}", image, ["--vaus", vaus(rng, frames, rng.choice(["1", "2", "expansion"]))]
        script = folder / "events.rnm"
        script.write_text(movie(rng, frames, 30, ["r"]))
        yield f"events {n}", image, ["--movie", str(script), "--force"]
        yield f"cycles {n}", image, ["--cycles", str(rng.randrange(1000, frames * 29780))]
        kind = rng.choice(["reader", "player", "wild"])
        yield f"disk {n} {kind}", fuzz_disk.image(fuzz_disk.program(kind, rng), fuzz_disk.disks(rng)), []


def games(args):
    folder = Path(os.environ.get("RATNES_GAMES", "/games")) / "nes-zips"
    for name, socket in (("Arkanoid (USA)", "1"), ("Arkanoid II (Japan) (En)", "expansion")):
        rng = random.Random(f"{args.seed} {name}")
        if (folder / (name + ".zip")).exists():
            yield name, speed.image(folder / (name + ".zip")), ["--vaus", vaus(rng, args.frames, socket)]


def outcome(command, wav):
    wav.unlink(missing_ok=True)
    done = subprocess.run(command + ["--wav", str(wav), "--hash-every", "1", "--peek", RAM],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if done.returncode != 0 or not done.stdout:
        raise RuntimeError(f"{command} ended with {done.returncode}: {done.stderr[:500]!r}")
    return done.stdout, wav.read_bytes()


def difference(slow, fast):
    for a, b in zip(slow[0].splitlines(), fast[0].splitlines()):
        if a != b:
            return f"{a.decode()[:90]} and {b.decode()[:90]}"
    at = next((i for i, (a, b) in enumerate(zip(slow[1], fast[1])) if a != b), None)
    return "the length" if at is None else f"the sound from byte {at} of {len(slow[1])} on"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exe")
    parser.add_argument("--rounds", type=int, default=9)
    parser.add_argument("--frames", type=int, default=120)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--only", default="", help="cases whose name has this in it")
    parser.add_argument("--time", action="store_true")
    args = parser.parse_args()
    ran = wrong = 0
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        rom, wav = folder / "t.nes", folder / "t.wav"
        if args.time:
            speed.pin()
        for made in (games(args), cases(args, folder)):
            for name, image, more in made:
                if args.only not in name:
                    continue
                rom.write_bytes(image)
                command = [args.exe, "run", str(rom), *more]
                if "--movie" not in more and "--cycles" not in more or name.startswith("vs"):
                    command += ["--frames", str(args.frames)]
                slowly = command + ["--coverage", str(folder / "c.txt")]
                if args.time:
                    print(f"{name}: {timed(slowly, args.frames):.1f}x and {timed(command, args.frames):.0f}x", flush=True)
                    continue
                slow, fast = outcome(slowly, wav), outcome(command, wav)
                ran += 1
                if slow != fast:
                    wrong += 1
                    print(f"WRONG {name}: {difference(slow, fast)}", flush=True)
                else:
                    print(f"ok    {name}: {len(fast[0].splitlines())} lines, {len(fast[1])} bytes of sound", flush=True)
    if not args.time:
        print(f"{ran} runs, {wrong} wrong")
    sys.exit(wrong != 0)


def timed(command, frames):
    """Multiples of the console's speed, without sound."""
    return frames / speed.NTSC / min(speed.cpu_seconds(command)[0] for _ in range(3))


if __name__ == "__main__":
    main()
