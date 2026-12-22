"""`phases`: does a run still work whichever way the console powers on?

docs/nondeterminism.md lists what a console leaves to chance. The clock phase is
`alignment`, `dot-offset` and `get-first`; all its values are tried. RAM can hold
anything, so only a few fills are.
"""
from collections import namedtuple
from concurrent.futures import ThreadPoolExecutor
import os
import tempfile

from . import regions
from .emulator import Unjudged

State = namedtuple("State", "ram alignment dot_offset get_first")
RAM_FILLS = ("fill:00", "fill:ff", "stripes")
REACHED, NOT_REACHED, NOT_JUDGED = "reached", "not reached", "not judged"


def recorded_state(info):
    """The movie's own state, with numbers that `ratnes` takes for the same phase made equal."""
    region = info["region"]
    return State(info["power-on.ram"],
                 int(info["power-on.alignment"]) % len(regions.alignments(region)),
                 int(info["power-on.dot-offset"]) % len(regions.dot_offsets(region)),
                 int(info["power-on.get-first"]))


def states(recorded, region, everything):
    """Every clock phase with the movie's RAM, then the other RAM fills in the movie's own phase,
    or with `everything` each fill in each phase."""
    phases = [State(recorded.ram, alignment, offset, get_first)
              for alignment in regions.alignments(region)
              for offset in regions.dot_offsets(region)
              for get_first in (0, 1)]
    fills = [ram for ram in RAM_FILLS if ram != recorded.ram]
    others = phases if everything else [recorded]
    return phases + [state._replace(ram=ram) for ram in fills for state in others]


def with_state(text, state):
    """A canonical `.rnm` movie that powers on in another state."""
    header = {"power-on.ram": state.ram, "power-on.alignment": state.alignment,
              "power-on.dot-offset": state.dot_offset, "power-on.get-first": state.get_first}
    lines = text.split("\n")
    kept = [line for line in lines[1:] if line.partition(" ")[0] not in header]
    return "\n".join(lines[:1] + ["%s %s" % pair for pair in header.items()] + kept)


def phases(emulator, rom, movie, category, jobs, everything):
    """The report as a dict. Raises Unjudged if the movie can't be read at all."""
    info = emulator.movie_info(movie)
    region = info["region"]
    recorded = recorded_state(info)
    ends = {name: category.splits[name] for name in category.splits if name in (category.start, category.end)}
    with tempfile.TemporaryDirectory(prefix="ratnes_speedrun_") as folder:
        text = emulator.canonical_movie(movie, folder)

        def attempt(numbered):
            number, state = numbered
            path = os.path.join(folder, "state%d.rnm" % number)
            with open(path, "w", encoding="utf-8", newline="") as f:
                f.write(with_state(text, state))
            return outcome(emulator, rom, path, region, category, ends, state, state == recorded)

        with ThreadPoolExecutor(max_workers=jobs) as pool:
            rows = list(pool.map(attempt, enumerate(states(recorded, region, everything))))
    count = {result: sum(row["result"] == result for row in rows)
             for result in (REACHED, NOT_REACHED, NOT_JUDGED)}
    return {"category": category.name, "region": region, "states": rows, "count": count}


def outcome(emulator, rom, path, region, category, ends, state, as_recorded):
    row = dict(state._asdict(), recorded=as_recorded, result=NOT_JUDGED,
               frames=None, master=None, time=None, reason=None)
    try:
        replay = emulator.replay(rom, path, region, ends, category.start, category.end)
    except Unjudged as err:
        row["reason"] = str(err)
        return row
    if replay.refused:
        row["reason"] = replay.refused
        return row
    row["reason"] = replay.goal_problem(category.start, category.end)
    row["result"] = NOT_REACHED if row["reason"] else REACHED
    if not row["reason"]:
        row.update(frames=replay.interval.frames, master=replay.interval.master, time=replay.interval.time)
    return row
