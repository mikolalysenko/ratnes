"""`verify`: replays a movie and judges it by a category.

Every check starts as not judged. A run is VERIFIED only if each check that the
category asks for was made and passed, REJECTED if one failed, and INCONCLUSIVE
otherwise, so a step that is skipped or that goes wrong can't become a verdict.
"""
import json
import os
import tempfile

from . import claims, movies
from .emulator import Unjudged, file_sha256

FORMAT = "ratnes-speedrun-receipt 1"
VERIFIED, REJECTED, INCONCLUSIVE = "VERIFIED", "REJECTED", "INCONCLUSIVE"
EXIT = {VERIFIED: 0, REJECTED: 1, INCONCLUSIVE: 2}

# The checks, in the order in which they are reported.
CHECKS = ("rom", "region", "movie", "events", "order", "claim", "input-rules")
PASSED, FAILED, NOT_JUDGED, NOT_ASKED = "passed", "failed", "not judged", "not asked"

POWER_ON = "power-on."


class Judgement:
    def __init__(self):
        self.checks = {name: NOT_JUDGED for name in CHECKS}
        self.reasons = []
        self.notes = []

    def passed(self, name):
        self.checks[name] = PASSED

    def not_asked(self, name):
        self.checks[name] = NOT_ASKED

    def failed(self, name, text):
        self.checks[name] = FAILED
        self.reasons.append({"check": name, "result": FAILED, "text": text})

    def unjudged(self, name, text):
        self.reasons.append({"check": name, "result": NOT_JUDGED, "text": text})

    def verdict(self):
        results = set(self.checks.values())
        if FAILED in results:
            return REJECTED
        if results <= {PASSED, NOT_ASKED} and not self.reasons:
            return VERIFIED
        return INCONCLUSIVE


def verify(emulator, rom, movie, category, claim, tolerance):
    """The receipt of a run, as a dict in the order in which it is written.

    `claim` is None or the text that `claims.parse` takes.
    """
    judgement = Judgement()
    receipt = {
        "format": FORMAT,
        "category": category.name,
        "verdict": None,
        "reasons": judgement.reasons,
        "notes": judgement.notes,
        "checks": judgement.checks,
        "rom-sha256": file_sha256(rom),
        "movie-sha256": file_sha256(movie),
        "category-sha256": category.sha256,
        "executable-sha256": None,
        "ratnes-version": None,
        "region": None,
        "power-on": None,
        "claim": claim,
        "tolerance-frames": tolerance,
        "splits": None,
        "interval": None,
        "replay": None,
        "final-state-sha256": None,
        "input-violations": None,
    }
    if category.accepts(receipt["rom-sha256"]):
        judgement.passed("rom")
        if category.roms is None:
            judgement.notes.append("the category accepts any ROM")
    else:
        judgement.failed("rom", "the category does not accept this ROM")
    if claim is None:
        judgement.not_asked("claim")
    if not category.has_rules():
        judgement.not_asked("input-rules")
    try:
        receipt["executable-sha256"] = emulator.sha256()
        receipt["ratnes-version"] = emulator.version()
        info = emulator.movie_info(movie)
        read_header(judgement, receipt, category, info)
        with tempfile.TemporaryDirectory(prefix="ratnes_speedrun_") as folder:
            judge_replay(emulator, rom, movie, category, judgement, receipt, folder)
    except Unjudged as err:
        judgement.unjudged("replay", str(err))
    receipt["verdict"] = judgement.verdict()
    # A copy that shares nothing with the judgement.
    return json.loads(json.dumps(receipt))


def read_header(judgement, receipt, category, info):
    receipt["region"] = info["region"]
    receipt["power-on"] = {key[len(POWER_ON):]: value for key, value in info.items() if key.startswith(POWER_ON)}
    if info["region"] == category.region:
        judgement.passed("region")
    else:
        judgement.failed("region", "the movie is for a console of region %s, and the category for %s"
                         % (info["region"], category.region))
    if "rom-sha256" not in info and "rom-md5" not in info:
        judgement.notes.append("the movie does not say which ROM it was made for")


def judge_replay(emulator, rom, movie, category, judgement, receipt, folder):
    parsed = None
    if category.has_rules():
        try:
            parsed = movies.parse(emulator.canonical_movie(movie, folder))
        except movies.MovieError as err:
            judgement.unjudged("input-rules", str(err))
    in_frames = parsed is not None and not parsed.events
    if in_frames:
        judge_input(judgement, receipt, category, parsed, None)
    replay = emulator.replay(rom, movie, receipt["region"], category.splits, category.start, category.end,
                             state_file=os.path.join(folder, "state"),
                             frame_starts=parsed is not None and not in_frames)
    if replay.refused:
        judgement.failed("movie", replay.refused)
        return
    judgement.passed("movie")
    if parsed is not None and not in_frames:
        judge_input(judgement, receipt, category, parsed, replay)
    receipt["replay"] = replay.totals
    receipt["final-state-sha256"] = replay.state
    receipt["splits"] = {name: describe_split(category.splits[name], replay.splits.get(name))
                         for name in category.splits}
    judge_events(judgement, category, replay)
    if replay.interval is not None:
        receipt["interval"] = describe_interval(category, replay.interval)
        judge_claim(judgement, receipt, category, replay.interval)


def judge_input(judgement, receipt, category, parsed, replay):
    """Judges the input rules. A movie with events needs the replay, which knows where frames begin."""
    if replay is None:
        frames = movies.timeline(parsed)
    else:
        frames = movies.timeline(parsed, replay.starts, replay.totals["cycles"])
    found = movies.violations(frames, category, parsed.region)
    receipt["input-violations"] = found
    if not found:
        judgement.passed("input-rules")
    for rule in dict.fromkeys(each["rule"] for each in found):
        broken = [each for each in found if each["rule"] == rule]
        judgement.failed("input-rules", "the input breaks the rule '%s' %s, first on frame %d: %s"
                         % (rule, claims.plural(len(broken), "time"), broken[0]["frame"], broken[0]["text"]))


def judge_events(judgement, category, replay):
    problem = replay.goal_problem(category.start, category.end)
    ends = (category.start, category.end)
    if any(name in replay.missing for name in ends):
        judgement.failed("events", problem)
    else:
        judgement.passed("events")
        if problem:
            judgement.failed("order", problem)
        else:
            judgement.passed("order")
    for name in replay.missing:
        if name not in ends:
            judgement.notes.append("the split '%s' did not happen; it is not an end of the interval" % name)


def judge_claim(judgement, receipt, category, interval):
    if receipt["claim"] is None:
        return
    claim, tolerance = claims.parse(receipt["claim"]), receipt["tolerance-frames"]
    if claims.holds(claim, interval.frames, interval.seconds, tolerance, receipt["region"]):
        judgement.passed("claim")
    else:
        judgement.failed("claim", "the claim %s is %s, which took %s (%s); %s allowed" % (
            receipt["claim"], claims.difference(claim, interval.frames, interval.seconds),
            interval.time, claims.plural(interval.frames, "frame"),
            claims.plural(tolerance, "frame") + (" is" if tolerance == 1 else " are")))


def describe_split(event, split):
    if split is None:
        return {"event": event, "happened": False}
    return {"event": event, "happened": True, "at": split.at, "frame": split.frame,
            "start-master": split.start_master, "end-master": split.end_master,
            "master": split.master, "time": split.time, "seconds": fraction(split.seconds)}


def describe_interval(category, interval):
    return {"from": category.start, "to": category.end, "frames": interval.frames, "lag": interval.lag,
            "master": interval.master, "time": interval.time, "seconds": fraction(interval.seconds)}


def fraction(value):
    return {"numerator": value.numerator, "denominator": value.denominator}


def flatten(value, path=""):
    """Every value in a receipt by its path, as JSON. A list is one value."""
    if not isinstance(value, dict) or not value:
        return {path: json.dumps(value)}
    out = {}
    for key, each in value.items():
        out.update(flatten(each, path + "/" + key if path else key))
    return out


def differences(recorded, now):
    """[(path, recorded, now)] for each value that is not the same in two receipts."""
    old, new = flatten(recorded), flatten(now)
    paths = list(old) + [path for path in new if path not in old]
    return [(path, old.get(path), new.get(path)) for path in paths if old.get(path) != new.get(path)]


def read_receipt(path):
    """A receipt from a file, or ValueError. Its claim and tolerance have to be usable."""
    with open(path, "rb") as f:
        raw = f.read()
    receipt = json.loads(raw.decode("utf-8"))
    if not isinstance(receipt, dict) or receipt.get("format") != FORMAT:
        raise ValueError("it does not say '%s'" % FORMAT)
    claim, tolerance = receipt.get("claim"), receipt.get("tolerance-frames")
    if claim is not None:
        if not isinstance(claim, str):
            raise ValueError("its claim is not text")
        claims.parse(claim)
    if isinstance(tolerance, bool) or not isinstance(tolerance, int) or tolerance < 0:
        raise ValueError("its tolerance is not a number of frames")
    return receipt
