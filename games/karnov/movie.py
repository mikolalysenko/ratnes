"""The runs on ratnes: their times, and for win.rnm the route premises and timing landmarks on every cycle of it.

This is a regression test for the ROM interpretation. A passing movie does
not justify using the same route premises for all controller streams.
"""
import itertools
import os
import re
import struct
from collections import Counter, namedtuple
from hashlib import sha256

from tools.kit import checks
from tools.kit.console import LONG, SAFE
from tools.kit.lift import require

from .block import HEAD, HP, MASK, STATE, TIME
from .route import TICK, X, Y
from .rules import BEFORE_HIT, LAST_HIT

HERE = os.path.dirname(os.path.abspath(__file__))
MOVIE = os.path.join(HERE, "win.rnm")
ORDINARY = os.path.join(HERE, "ordinary.rnm")
JUMP = os.path.join(HERE, os.pardir, os.pardir, "runs", "karnov-2743.rnm")

EVENT = namedtuple("Event", "nmi count sprite y hit poll camera init setup boss end text rti wait high cycles")
HEADER = struct.Struct("<16H")
SIZE = HEADER.size + 2048


def frames(data):
    require(len(data) == 6400 * SIZE, "incomplete trace")
    ev, rows = [], []
    for i in range(0, len(data), SIZE):
        ev.append(EVENT(*HEADER.unpack_from(data, i)))
        rows.append(data[i + HEADER.size:i + SIZE])
    return ev, rows


def progress(r):
    return 16 * (r[X] - r[Y]) + r[TICK]


def camera(rows):
    require((rows[272][X], rows[272][Y], rows[272][TICK]) == (0, 12, 0), "replay origin")
    require((rows[5234][X], rows[5234][Y], rows[5234][TICK]) == (144, 0, 0), "replay exit")
    displacement = Counter()
    for i in range(273, 5236):
        r = rows[i]
        d = progress(r) - progress(rows[i - 1])
        require(r[TICK] < 16 and d <= 1, f"camera rate at {i}")
        displacement[d] += 1
    require(displacement == Counter({1: 3829, 0: 1091, -31: 43}), "camera steps")
    return sum(k * n for k, n in displacement.items())


def fight(rows):
    require(rows[5235][STATE:TIME + 1] == bytes.fromhex("80000000000020"), "boss setup")
    require(all(r[STATE:TIME + 1] == rows[5235][STATE:TIME + 1] for r in rows[5236:5249]),
            "summon changed boss")
    hits = [[], [], []]
    for f in range(5249, 6263):
        r, before = rows[f], rows[f - 1]
        damage = [r[HP + i] - before[HP + i] for i in range(3)]
        require(min(damage) >= 0 and sum(damage) <= 1, f"damage at {f}")
        if sum(damage):
            j = damage.index(1)
            require(2 <= (before[STATE] & 15) <= 5 and j == before[HEAD] % 3,
                    f"hit on wrong head at {f}")
            hits[j].append(f)
        mask = sum(1 << i for i in range(3) if r[HP + i] >= 10)
        require(r[MASK] == mask, f"wrong mask at {f}")
    require([len(h) for h in hits] == [10] * 3, "hit counts")
    require([h[-1] for h in hits] == [5718, 5423, 5530], "head timings")
    for i in range(545):
        r = rows[5718 + i]
        stage = 6 + min(i // 32, 9)
        timer = 32 - i % 32 if stage < 15 else (288 - i) & 255
        require(r[STATE] == (128 | stage) and r[TIME] == timer, f"death timer +{i}")


def timing(ev):
    for i, e in enumerate(ev):
        require(0 < e.cycles <= LONG, f"frame length at {i}")
        require(e.count <= 1, f"second NMI at {i}")
        if e.sprite:
            require(e.sprite < BEFORE_HIT and e.y == 188, f"sprite poll at {i}")
        if e.hit:
            require(e.hit <= LAST_HIT, f"sprite latency at {i}")
        if e.wait:
            require(e.wait < SAFE, f"late wait at {i}")


def check(data):
    ev, rows = frames(data)
    for i, e in enumerate(ev):
        require(e.init == int(i == 5235), f"boss entry at {i}")
        require(e.setup == int(5236 <= i <= 5248), f"redraw at {i}")
        require(e.boss == int(5249 <= i <= 6262), f"boss call at {i}")
        require(e.end == int(i == 6262), f"ending call at {i}")
        require(e.high == int(i in (6262, 6332)), f"unexpected high mode at {i}")
        require(e.camera <= 1, f"multiple camera calls at {i}")
        if 272 <= i < 6262:
            require(rows[i][16] == 11 and rows[i][0x61] == 8, f"left stage nine at {i}")
    require([i for i, e in enumerate(ev) if e.poll][:18] == [*range(48, 65), 273], "polls")
    require(ev[6263].text and rows[6262][16] == 16 and rows[6332][16] == 17, "wrong finish")
    timing(ev)
    advance = camera(rows)
    fight(rows)
    return {"camera": advance, "init": 5235, "setup": 14, "live": 470, "death": 544, "nmi": max(e.nmi for e in ev),
            "sprite": max(e.sprite for e in ev), "hit": max(e.hit for e in ev), "wait": max(e.wait for e in ev),
            "ram": sha256(b"".join(rows)).hexdigest()[:16]}


# --- on the console code of ratnes

def openings(im):
    """The first frames, for each of the six ways in which the clocks can stand at power-on, and Start on each stage."""
    with checks.files(im) as (folder, rom):
        out = checks.driver(os.path.join(HERE, "openings.rt"), folder, rom)
    found = re.fullmatch(r"ok: (\d+) openings and (\d+) fixed prefixes", out.splitlines()[-1])
    require(found, "the openings end with " + out[-200:])
    return {"openings": int(found[1]), "starts": int(found[2])}


def trace(im):
    """The whole movie, cycle by cycle: when the program is where, and who writes what the route is about."""
    with checks.files(im) as (folder, rom):
        table = os.path.join(folder, "trace")
        checks.driver(os.path.join(HERE, "movie.rt"), folder, rom, MOVIE, table)
        with open(table, "rb") as f:
            return check(f.read())


def timed(im, movie, count):
    """The time from the first Start to the ending."""
    with checks.files(im) as (_, rom):
        out = checks.ratnes("run", rom, "--movie", movie, "--frames", str(count), "--split", "start=press-any:T",
                            "--split", "end=ram:eq:0010:10", "--split", "text=ram:eq:0010:11", "--interval", "start..end", "--time")
    at = {name: int(frame) for name, frame in re.findall(r"^split (\w+) at=\w+ frame=(\d+) ", out, re.M)}
    length = re.search(r"^interval start\.\.end .* frames=(\d+) master=(\d+) ", out, re.M)
    require(length and set(at) == {"start", "end", "text"}, "the movie doesn't get to the end: " + out[-200:])
    return {**at, "frames": int(length[1]), "clocks": int(length[2])}


def replay(im):
    return timed(im, MOVIE, 6400)


def ordinary(im):
    return timed(im, ORDINARY, 5090)


def jump(im):
    return timed(im, JUMP, 3000)


def phases(im):
    """The jump in each of the 24 ways in which the clocks can stand at power-on (docs/nondeterminism.md)."""
    with open(JUMP) as f:
        text = f.read()
    ends = []
    with checks.files(im) as (folder, rom):
        for dots, get, alignment in itertools.product(range(3), range(2), range(4)):
            changed = text
            for name, value in ("dot-offset", dots), ("get-first", get), ("alignment", alignment):
                changed, n = re.subn(r"(?m)^power-on\.%s \d+$" % name, "power-on.%s %d" % (name, value), changed)
                require(n == 1, "the movie doesn't set " + name)
            movie = os.path.join(folder, "phase.rnm")
            with open(movie, "w") as f:
                f.write(changed)
            out = checks.ratnes("run", rom, "--movie", movie, "--frames", "3000", "--peek", "0010")
            mode = re.search(r"\b0010=([0-9A-Fa-f]{2})\b", out)
            require(mode, "no mode in: " + out[-200:])
            if mode[1] == "11":
                ends.append("%d/%d/%d" % (dots, get, alignment))
    return {"tried": 24, "ends": ends}
