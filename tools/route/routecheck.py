"""Compare both CPU versions of the route planner with ratnes on one input sequence."""
from pathlib import Path
import os
import random
import re
import subprocess
import sys
import tempfile
import zipfile

import lift
import translate
from tools.kit import image
from tools.video.pipe_client import ConsoleOptions, PipeClientError, PipeSession, default_ratnes_cmd

HERE = Path(__file__).resolve().parent
LIMIT = 1 << 20  # replay.c's input buffer
REASONS = {1: "unsupported opcode", 2: "program counter outside executable memory",
           3: "frame did not finish", 4: "unmodelled operation"}


def sample(frames):
    """The same pad stream as tools/bench/library.py, including the initial pause."""
    rng = random.Random(773)
    for i in range(frames):
        if i % 7 == 0:
            held = rng.choice((0, 128, 64, 131, 32, 1, 2, 17))
        yield (0 if i < 32 else 8 if i % 96 == 32 else held), 0


def inputs(movie, frames):
    if frames is None:
        frames = len(movie.pads) if movie else 1200
    if not 1 <= frames <= LIMIT:
        raise ValueError(f"choose between 1 and {LIMIT} frames")
    if movie and frames > len(movie.pads):
        raise ValueError(f"requested {frames} frames, movie length is {len(movie.pads)}")
    if movie and movie.head.get('power-on.palette', 'zero') != 'zero':
        raise ValueError("the planner requires a zero power-on palette")
    if movie and not 0 <= int(movie.head.get('power-on.dot-offset', 0)) <= 255:
        raise ValueError("power-on.dot-offset must be in 0..255")
    return movie.pads[:frames] if movie else list(sample(frames))


def reference(directory, ratnes, buttons, phase):
    """Stream the trace to disk. Each frame contributes exactly 2 KiB."""
    cmd = [ratnes] if ratnes else default_ratnes_cmd(HERE.parents[1])
    options = ConsoleOptions(power_on_dot_offset=phase[0], power_on_get_first=phase[1])
    with PipeSession(cmd, str(directory / "game.nes"), console=options) as pipe, \
            (directory / "ref.ram").open("wb") as trace, (directory / "input.pads").open("w") as pads:
        if pipe.region.lower() != "ntsc":
            raise ValueError(f"ratnes selected {pipe.region}, expected NTSC")
        for i, (a, b) in enumerate(buttons):
            pipe.step_n(1, a, b)
            ram = pipe.peek(0, 2048)
            if len(ram) != 2048 or pipe.frame != i + 1:
                raise ValueError(f"incomplete ratnes reply at frame {i}")
            trace.write(ram)
            pads.write(f"{a:02x} {b:02x}\n")


def compare(directory, cc, frames, translated):
    name = "translated" if translated else "interpreted"
    exe = directory / (name + (".exe" if os.name == "nt" else ""))
    flags = ["-DRT_LIFTED"] if translated else ["-DCOVER"]
    subprocess.run([cc, "-O3", "-march=native", "-w", *flags, "-I.", "-I", HERE,
                    HERE / "replay.c", "-o", exe.name], cwd=directory, check=True)
    coverage = [] if translated else ["--cover", "cover"]
    proc = subprocess.run([exe, "rom.bin", "input.pads", "--compare", "ref.ram", *coverage],
                          cwd=directory, stdout=subprocess.PIPE, text=True)
    out = proc.stdout.strip()
    if proc.returncode in (1, 3):
        code = re.search(r"error (\d+) at", out)
        reason = REASONS.get(int(code[1])) if code else None
        print(f"{name}: {out}" + (f" ({reason})" if reason else ""), file=sys.stderr)
        return False
    proc.check_returncode()
    if not out.endswith(f", {frames} frames equal"):
        raise ValueError(f"{name} replay did not compare all {frames} frames")
    print(f"{name}: {out}", flush=True)
    return True


def replay(a, buttons, phase, compiler, directory):
    rom = directory / "game.nes"
    rom.write_bytes(image.load(a.game)[0])
    game = lift.Game(str(rom), ram_code=True, wram=True, sound=True, phase=phase)
    cc = compiler()
    (directory / "spec.h").write_text(game.spec())
    (directory / "rom.bin").write_bytes(game.image())
    print(f"Checking 2048 RAM bytes per frame against ratnes for {len(buttons)} frames.", flush=True)
    reference(directory, a.ratnes, buttons, phase)
    if not compare(directory, cc, len(buttons), False):
        return False
    if a.interpret:
        return True
    t = translate.Translator(game, translate.seen_in(directory / "cover", len(game.prg)))
    t.run()
    t.write(str(directory / "blocks.inc"))
    with (directory / "rom.bin").open("ab") as output:
        output.write(t.index())
    return compare(directory, cc, len(buttons), True)


def check(a, movie, phase, compiler):
    try:
        buttons = inputs(movie, a.frames)
        if phase[1] not in (0, 1):
            raise ValueError("power-on.get-first must be 0 or 1")
        with tempfile.TemporaryDirectory(prefix="ratnes-route-") as tmp:
            if replay(a, buttons, phase, compiler, Path(tmp).resolve()):
                print("RAM matched for this sequence. Replay any new route on ratnes.")
                return 0
    except lift.Refused as error:
        print(f"route: {error}", file=sys.stderr)
        return fallback(2)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, PipeClientError, subprocess.CalledProcessError) as error:
        print(f"route: {error}", file=sys.stderr)
        return 2
    return fallback(1)


def fallback(status):
    print("Use ratnes search for a full emulator search.", file=sys.stderr)
    return status
