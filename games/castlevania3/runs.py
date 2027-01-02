"""The run on ratnes, in each of the 24 ways in which the clocks can stand at power-on (docs/nondeterminism.md)."""
import itertools
import os
import re

from tools.kit import checks, pads
from tools.kit.lift import require

HERE = os.path.dirname(os.path.abspath(__file__))
CREDITS = os.path.join(HERE, os.pardir, os.pardir, "runs", "castlevania3-13758.rnm")
SPLITS = ("--split", "start=press-any:T", "--split", "credits=ram:eq:0018:0D", "--split", "last=ram:eq:0019:0B")


def image(im):
    return {"mapper": im.mapper, "prg": len(im.prg), "chr": len(im.chr)}


def splits(out):
    return {name: int(frame) for name, frame in re.findall(r"^split (\w+) at=\w+ frame=(\d+) ", out, re.M)}


def title(im):
    """One short, reproducible route through the menu. Frame numbers start at zero."""
    inputs = [(0, 0)] * 302
    inputs[4] = (4, 0)  # Select
    for frame in (10, 175, 300):
        inputs[frame] = (8, 0)  # Start
    with checks.files(im) as (folder, rom):
        movie = os.path.join(folder, "title.rnm")
        pads.write(movie, pads.Movie(inputs), im)
        out = checks.ratnes("run", rom, "--movie", movie, "--frames", str(len(inputs)),
                            "--split", "start=press-any:T", "--split", "play=ram:eq:0018:04")
    at = splits(out)
    require("start" in at and "play" in at, "the menu replay did not reach play")
    return dict(at, frames=at["play"] - at["start"] + 1)


def credits(im):
    """The frames of the first Start, of the credits and of their last screen, which has to stay for 600 frames."""
    with checks.files(im) as (_, rom):
        out = checks.ratnes("run", rom, "--movie", CREDITS, "--frames", "18700", "--peek", "0018,0019", *SPLITS)
    require(re.search(r"\b0018=0D\b", out) and re.search(r"\b0019=0B\b", out), "the last screen didn't stay: " + out[-200:])
    return splits(out)


def phases(im):
    """Where the credits come up, as dot-offset/get-first/alignment, and in which frames."""
    with open(CREDITS) as f:
        text = f.read()
    ends, frames = [], set()
    with checks.files(im) as (folder, rom):
        for dots, get, alignment in itertools.product(range(3), range(2), range(4)):
            changed = text
            for key, value in ("dot-offset", dots), ("get-first", get), ("alignment", alignment):
                changed, n = re.subn(r"(?m)^power-on\.%s \d+$" % key, "power-on.%s %d" % (key, value), changed)
                require(n == 1, "the movie doesn't set " + key)
            movie = os.path.join(folder, "phase.rnm")
            with open(movie, "w") as f:
                f.write(changed)
            out = checks.ratnes("run", rom, "--movie", movie, "--frames", "13800", *SPLITS[:4],
                                optional_split="credits")
            if out is None:
                continue
            at = splits(out)
            require("start" in at and "credits" in at, "unexpected phase replay output: " + out[-200:])
            ends.append("%d/%d/%d" % (dots, get, alignment))
            frames.add(at["credits"])
    return {"tried": 24, "ends": ends, "frames": sorted(frames)}
