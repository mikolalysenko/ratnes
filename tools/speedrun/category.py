"""The category file: what a run has to do, and which input is allowed.

docs/speedrun.md describes the format. Anything unknown in the file is an error,
so that a misspelt rule can't pass for a rule that was checked.
"""
import hashlib
import json
import re

from . import regions

BUTTONS = "RLDUTSBA"
FLAGS = ("opposite-directions", "controller-2", "reset", "input-inside-frame")
RATE = "max-presses-per-second"
KEYS = ("name", "region", "rom-sha256", "splits", "interval", "input-rules")


class CategoryError(Exception):
    pass


class Category:
    """`splits` maps names to events in the file's order; `start` and `end` name
    two of them. `forbidden` has the FLAGS that are false; `rates` maps buttons
    to presses per second. `roms` is None if any ROM will do."""

    def __init__(self, data, digest):
        check_object(data, "the category", KEYS)
        for key in ("name", "region", "splits", "interval"):
            if key not in data:
                raise CategoryError("the category has no '%s'" % key)
        self.sha256 = digest
        self.name = data["name"]
        if not isinstance(self.name, str) or not self.name.strip():
            raise CategoryError("'name' must be some text")
        self.region = data["region"]
        if self.region not in regions.REGIONS:
            raise CategoryError("'region' must be ntsc, pal or dendy")
        self.roms = read_roms(data["rom-sha256"]) if "rom-sha256" in data else None
        self.splits = read_splits(data["splits"])
        self.start, self.end = read_interval(data["interval"], self.splits)
        self.forbidden, self.rates = read_rules(data.get("input-rules", {}))

    def has_rules(self):
        return bool(self.forbidden or self.rates)

    def accepts(self, digest):
        return self.roms is None or digest in self.roms


def no_duplicates(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise CategoryError("'%s' is there twice" % key)
        out[key] = value
    return out


def load(path):
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError as err:
        raise CategoryError("cannot read the category file: %s" % err.strerror)
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=no_duplicates)
    except ValueError as err:
        raise CategoryError("the category file is not JSON: %s" % err)
    return Category(data, hashlib.sha256(raw).hexdigest())


def check_object(value, what, known):
    if not isinstance(value, dict):
        raise CategoryError("%s must be a JSON object" % what)
    for key in value:
        if key not in known:
            raise CategoryError("%s has the unknown key '%s' (known: %s)" % (what, key, ", ".join(known)))


def read_roms(value):
    if not isinstance(value, list) or not value:
        raise CategoryError("'rom-sha256' must be a list of hashes; leave it out to accept any ROM")
    for digest in value:
        if not isinstance(digest, str) or not re.fullmatch("[0-9a-fA-F]{64}", digest):
            raise CategoryError("'rom-sha256' has something that is not 64 hexadecimal digits")
    return [digest.lower() for digest in value]


def read_splits(value):
    if not isinstance(value, dict) or not value:
        raise CategoryError("'splits' must map names to events")
    for name, event in value.items():
        # What `ratnes run --split` takes as a name (docs/timing.md).
        if not re.fullmatch(r"[^\s=]+", name) or ".." in name:
            raise CategoryError("'%s' can't name a split: no spaces, '=' or '..'" % name)
        if not isinstance(event, str) or not event:
            raise CategoryError("the event of split '%s' must be some text" % name)
    return value


def read_interval(value, splits):
    if not isinstance(value, str) or ".." not in value:
        raise CategoryError("'interval' must be two splits, as in \"start..end\"")
    start, _, end = value.partition("..")
    for name in (start, end):
        if name not in splits:
            raise CategoryError("'interval' names '%s', which is not one of the splits" % name)
    if start == end:
        raise CategoryError("'interval' must have two different splits")
    return start, end


def read_rules(value):
    check_object(value, "'input-rules'", FLAGS + (RATE,))
    forbidden = []
    for flag in FLAGS:
        if flag in value:
            if not isinstance(value[flag], bool):
                raise CategoryError("the rule '%s' must be true (allowed) or false" % flag)
            if not value[flag]:
                forbidden.append(flag)
    rates = value.get(RATE, {})
    check_object(rates, "'%s'" % RATE, tuple(BUTTONS))
    for button, rate in rates.items():
        if isinstance(rate, bool) or not isinstance(rate, int) or rate < 0:
            raise CategoryError("the press rate of %s must be a whole number" % button)
    return forbidden, dict(rates)
