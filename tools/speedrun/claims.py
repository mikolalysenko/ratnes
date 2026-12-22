"""A claimed time: `m:ss.mmm`, seconds, or `Nf` for a number of frames."""
from collections import namedtuple
from fractions import Fraction
import re

from . import regions

# One of the two is None.
Claim = namedtuple("Claim", "frames seconds")

FRAMES = re.compile(r"([0-9]+)f")
SECONDS = re.compile(r"[0-9]+(\.[0-9]+)?")
CLOCK = re.compile(r"(?:([0-9]+):)?([0-9]+):([0-9]{2}(?:\.[0-9]+)?)")

# Times are written to the millisecond, truncated or rounded, so a claim may be
# off by less than this without being wrong.
WRITTEN_TO = Fraction(1, 1000)


def parse(text):
    """The claim, or ValueError."""
    match = FRAMES.fullmatch(text)
    if match:
        return Claim(int(match.group(1)), None)
    if SECONDS.fullmatch(text):
        return Claim(None, Fraction(text))
    match = CLOCK.fullmatch(text)
    if match:
        hours, minutes, seconds = match.groups()
        if Fraction(seconds) < 60 and (hours is None or (len(minutes) == 2 and int(minutes) < 60)):
            return Claim(None, int(hours or 0) * 3600 + int(minutes) * 60 + Fraction(seconds))
    raise ValueError("'%s' is not a time: write m:ss.mmm, seconds, or frames as in 1234f" % text)


def holds(claim, frames, seconds, tolerance, region):
    """Whether a run of `frames` and `seconds` is within `tolerance` frames of the claim."""
    if claim.frames is not None:
        return abs(claim.frames - frames) <= tolerance
    allowed = tolerance * regions.frame_seconds(region) + WRITTEN_TO
    return abs(claim.seconds - seconds) < allowed


def difference(claim, frames, seconds):
    """How far the claim is from the run, in words."""
    if claim.frames is not None:
        off = claim.frames - frames
        amount = plural(abs(off), "frame")
    else:
        off = claim.seconds - seconds
        amount = "%.4f s" % abs(off)
    if off == 0:
        return "exactly the run's time"
    return "%s %s than the run" % (amount, "longer" if off > 0 else "shorter")


def clock(seconds):
    """`h:mm:ss.mmm`, truncated, as `ratnes` prints it."""
    total = int(abs(seconds) * 1000)
    return "%s%d:%02d:%02d.%03d" % ("-" if seconds < 0 else "", total // 3_600_000,
                                    total // 60_000 % 60, total // 1000 % 60, total % 1000)


def plural(count, word):
    return "%d %s%s" % (count, word, "" if count == 1 else "s")
