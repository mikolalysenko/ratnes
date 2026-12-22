"""Runs the `ratnes` executable and reads what it prints.

Everything `ratnes` can say ends in one of three ways here. It replayed the
movie: a `Replay`. It refused because the movie and the ROM don't belong
together: a `Replay` with `refused` set. Anything else, a crash, a message that
is not known, output that doesn't add up, is an `Unjudged`, which no caller may
take for a verdict on the run.
"""
from collections import namedtuple
from fractions import Fraction
import hashlib
import os
import re
import subprocess

from . import claims, regions

EXACT = r"exact=(?P<whole>\d+) \+ (?P<num>\d+)/(?P<den>\d+) s"
SPLIT = re.compile(
    r"split (?P<name>\S+) at=(?P<at>start|end) frame=(?P<frame>\d+) start_master=(?P<start>\d+) "
    r"end_master=(?P<end>\d+) master=(?P<master>\d+) time=(?P<time>\S+) " + EXACT, re.ASCII)
INTERVAL = re.compile(
    r"interval (?P<name>\S+) from=\S+:(start|end)@\d+ to=\S+:(start|end)@\d+ "
    r"frames=(?P<frames>\d+) master=(?P<master>\d+) time=(?P<time>\S+) " + EXACT, re.ASCII)
LAG = re.compile(r"interval-lag interval=(?P<name>\S+) lag=(?P<lag>\d+)", re.ASCII)
HASH = re.compile(r"hash frame=(\d+) cycles=(\d+) sha256=[0-9a-f]{64}", re.ASCII)
TOTAL = re.compile(r"(frames|lag|cycles|master): (\d+)", re.ASCII)

HASH_MISMATCH = re.compile(
    r"ratnes: ROM (SHA-256|MD5) mismatch \(movie ([0-9a-f]+), rom ([0-9a-f]+)\); pass --force to override")
REGION_MISMATCH = re.compile(
    r"ratnes: movie region '(\w+)' does not match ROM header region '(\w+)'; pass --region to override")

# `boundary` counts frame boundaries as docs/timing.md does.
Split = namedtuple("Split", "at frame boundary start_master end_master master time seconds")
Interval = namedtuple("Interval", "frames lag master time seconds")


class Unjudged(Exception):
    """`ratnes` could not say what the movie does."""


class Replay:
    """What one replay showed.

    refused    why the movie doesn't belong to the ROM, or None
    splits     the splits that happened, by name
    missing    the names of those that didn't
    interval   the timed interval; None if an end of it is missing, or if it runs backwards
    backwards  whether the interval's end came before its start
    totals     frames, lag, cycles and master clocks of the whole replay
    starts     the CPU cycle on which each frame begins, if asked for
    state      the SHA-256 of the machine's state at the end, if asked for
    """

    def __init__(self):
        self.refused = None
        self.splits = {}
        self.missing = []
        self.interval = None
        self.backwards = False
        self.totals = None
        self.starts = None
        self.state = None

    def goal_problem(self, start, end):
        """Why the interval from `start` to `end` was not completed, or None."""
        gone = [name for name in (start, end) if name in self.missing]
        if gone:
            return "%s did not happen" % " and ".join("'%s'" % name for name in gone)
        if self.backwards:
            return "'%s' (frame %d) happened before '%s' (frame %d)" % (
                end, self.splits[end].frame, start, self.splits[start].frame)
        if self.interval.frames == 0:
            return "'%s' happened at the same instant as '%s'" % (end, start)
        return None


class Emulator:
    def __init__(self, path, timeout):
        self.path = path
        self.timeout = timeout

    def sha256(self):
        try:
            return file_sha256(self.path)
        except OSError as err:
            raise Unjudged("the ratnes executable can't be read: %s" % err.strerror)

    def version(self):
        out = self.succeed("--version").strip()
        if not re.fullmatch(r"ratnes \S+", out):
            raise Unjudged("the executable doesn't say that it is ratnes")
        return out

    def call(self, *args):
        """The exit code, the output and the lines on stderr."""
        try:
            done = subprocess.run([self.path] + list(args), stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            raise Unjudged("ratnes was stopped after %d seconds" % self.timeout)
        except OSError as err:
            raise Unjudged("ratnes can't be run: %s" % err.strerror)
        if done.returncode < 0:
            raise Unjudged("ratnes was killed by signal %d" % -done.returncode)
        lines = done.stderr.decode("utf-8", "replace").splitlines()
        return done.returncode, done.stdout.decode("utf-8", "replace"), lines

    def succeed(self, *args):
        code, out, lines = self.call(*args)
        if code != 0:
            raise Unjudged(complaint(code, lines, args))
        return out

    def movie_info(self, movie):
        """The lines of `ratnes movie info` as a dict."""
        info = {}
        for line in self.succeed("movie", "info", movie).splitlines():
            key, colon, value = line.partition(": ")
            if colon:
                info[key] = value
        if info.get("region") not in regions.REGIONS or "power-on.alignment" not in info:
            raise Unjudged("ratnes movie info did not describe the movie")
        return info

    def canonical_movie(self, movie, folder):
        """The movie as `.rnm` text in the one form that `ratnes` writes."""
        path = os.path.join(folder, "canonical.rnm")
        self.succeed("movie", "convert", movie, path)
        try:
            with open(path, encoding="utf-8", newline="") as f:
                return f.read()
        except (OSError, ValueError):
            raise Unjudged("ratnes movie convert left no movie")

    def replay(self, rom, movie, region, splits, start, end, state_file=None, frame_starts=False):
        """Replays the movie from `start` to `end`. `splits` maps names to events.

        `ratnes` prints no split at all if one is missing or if the interval runs
        backwards. The movie is then replayed once more without what was wrong, to
        learn the rest.
        """
        found = Replay()
        wanted = dict(splits)
        timed = True
        for _ in range(3):
            args = ["run", rom, "--movie", movie, "--time"]
            if frame_starts:
                args += ["--hash-every", "1"]
            if state_file:
                args += ["--save-state", state_file]
            for name, event in wanted.items():
                args += ["--split", "%s=%s" % (name, event)]
            if timed:
                args += ["--interval", "%s..%s" % (start, end)]
            code, out, lines = self.call(*args)
            if code == 0:
                read_replay(found, out, region, list(wanted), (start, end) if timed else None, frame_starts)
                if state_file:
                    found.state = state_sha256(state_file)
                return found
            found.refused = refusal(lines) if code == 1 else None
            if found.refused:
                return found
            missing = [name for name in wanted
                       if "ratnes: split '%s' did not occur during the run" % name in lines]
            backwards = lines == ["ratnes: interval '%s..%s' ends before it starts" % (start, end)]
            if code == 1 and missing and len(missing) == len(lines) and not found.missing:
                found.missing = missing
                for name in missing:
                    del wanted[name]
                timed = timed and start in wanted and end in wanted
            elif code == 1 and backwards and timed:
                found.backwards = True
                timed = False
            else:
                raise Unjudged(complaint(code, lines, args))
        raise Unjudged("ratnes did not say the same thing about the same movie twice")


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def state_sha256(path):
    try:
        return file_sha256(path)
    except OSError:
        raise Unjudged("ratnes left no state file")


def complaint(code, lines, args):
    """What `ratnes` said when it failed, without the folders of anybody's files."""
    text = " / ".join(line.strip() for line in lines if line.strip())
    for arg in args:
        if os.sep in arg:
            text = text.replace(arg, os.path.basename(arg))
    text = re.sub(r"(?<![\w.])/(?:[^\s/'\"]+/)+", "", text)
    if not text:
        return "ratnes failed with exit code %d and no message" % code
    return "ratnes failed: " + re.sub("^ratnes: ", "", text)[:400]


def refusal(lines):
    if len(lines) != 1:
        return None
    match = HASH_MISMATCH.fullmatch(lines[0])
    if match:
        return "the movie was made for another ROM: it names %s %s, and this ROM has %s" % match.groups()
    match = REGION_MISMATCH.fullmatch(lines[0])
    if match:
        return "the movie is for a console of region %s, and the ROM's header says %s" % match.groups()
    return None


def read_replay(found, out, region, names, interval, frame_starts):
    """Fills `found` from the output of a run that succeeded, and leaves nothing unchecked."""
    totals, starts, lag = {}, [0], None
    for line in out.splitlines():
        match = TOTAL.fullmatch(line)
        if match:
            totals[match.group(1)] = int(match.group(2))
            continue
        match = HASH.fullmatch(line)
        if match:
            if int(match.group(1)) != len(starts):
                raise Unjudged("ratnes left out a frame")
            starts.append(int(match.group(2)))
            continue
        match = SPLIT.fullmatch(line)
        if match:
            found.splits[match.group("name")] = read_split(match, region)
            continue
        match = INTERVAL.fullmatch(line)
        if match and interval and match.group("name") == "..".join(interval):
            master = int(match.group("master"))
            found.interval = Interval(int(match.group("frames")), None, master, match.group("time"),
                                      seconds(match, master, region))
            continue
        match = LAG.fullmatch(line)
        if match and interval and match.group("name") == "..".join(interval):
            lag = int(match.group("lag"))
            continue
        if not line.startswith(("time: ", "exact: ")):
            raise Unjudged("ratnes printed a line that is not known: %s" % line[:80])
    if list(found.splits) != names or sorted(totals) != ["cycles", "frames", "lag", "master"]:
        raise Unjudged("ratnes did not print every split and total")
    if frame_starts:
        if len(starts) != totals["frames"] + 1:
            raise Unjudged("ratnes did not print a line for every frame")
        found.starts = starts
    found.totals = totals
    if interval:
        check_interval(found, interval, lag)


def read_split(match, region):
    at, frame = match.group("at"), int(match.group("frame"))
    start, end, master = (int(match.group(key)) for key in ("start", "end", "master"))
    if master != (start if at == "start" else end):
        raise Unjudged("ratnes gave a split two different instants")
    return Split(at, frame, frame if at == "start" else frame + 1, start, end, master,
                 match.group("time"), seconds(match, master, region))


def seconds(match, master, region):
    """The exact time on a line, which has to be the line's master clocks."""
    whole, num, den = (int(match.group(key)) for key in ("whole", "num", "den"))
    exact = master / regions.HZ[region]
    if den == 0 or whole + Fraction(num, den) != exact or match.group("time") != claims.clock(exact):
        raise Unjudged("ratnes gave a time that is not its master clocks")
    return exact


def check_interval(found, interval, lag):
    """The interval has to be the difference of its two splits."""
    start, end = found.splits[interval[0]], found.splits[interval[1]]
    if found.interval is None or lag is None:
        raise Unjudged("ratnes did not print the interval")
    if (found.interval.master != end.master - start.master
            or found.interval.frames != end.boundary - start.boundary):
        raise Unjudged("ratnes gave an interval that is not the difference of its splits")
    found.interval = found.interval._replace(lag=lag)
