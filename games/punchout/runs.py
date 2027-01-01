"""The two runs on ratnes, in each of the 24 ways in which the clocks can stand at power-on (docs/nondeterminism.md)."""
import itertools
import os
import re

from tools.kit import checks
from tools.kit.lift import require

HERE = os.path.dirname(os.path.abspath(__file__))
RUNS = os.path.join(HERE, os.pardir, os.pardir, "runs")


def image(im):
    return {"mapper": im.mapper, "prg": len(im.prg), "chr": len(im.chr)}


def phases(im, name, count, goals):
    """For each goal, the frames at whose end it holds for the first time."""
    with open(os.path.join(RUNS, name)) as f:
        text = f.read()
    splits = [part for goal, test in goals.items() for part in ("--split", "%s=ram:%s" % (goal, test))]
    found = {goal: set() for goal in goals}
    with checks.files(im) as (folder, rom):
        for dots, get, alignment in itertools.product(range(3), range(2), range(4)):
            changed = text
            for key, value in ("dot-offset", dots), ("get-first", get), ("alignment", alignment):
                changed, n = re.subn(r"(?m)^power-on\.%s \d+$" % key, "power-on.%s %d" % (key, value), changed)
                require(n == 1, "the movie doesn't set " + key)
            movie = os.path.join(folder, "phase.rnm")
            with open(movie, "w") as f:
                f.write(changed)
            out = checks.ratnes("run", rom, "--movie", movie, "--frames", str(count), *splits)
            at = dict(re.findall(r"^split (\w+) at=\w+ frame=(\d+) ", out, re.M))
            require(set(at) == set(goals), "the movie doesn't get to the end: " + out[-200:])
            for goal in goals:
                found[goal].add(int(at[goal]))
    return {"tried": 24, **{goal: sorted(frames) for goal, frames in found.items()}}


def credits(im):
    return phases(im, "punchout-926.rnm", 1000, {"ends": "eq:04B0:F6"})


def fight(im):
    return phases(im, "punchout-5856.rnm", 9900, {"ends": "eq:0000:FC,eq:0001:0D", "text": "eq:0001:0E,eq:04B0:F5"})
