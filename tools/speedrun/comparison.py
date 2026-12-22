"""`compare`: the split times of several movies side by side, and where their input parts."""
import tempfile

from . import movies
from .emulator import Unjudged


def compare(emulator, rom, paths, category):
    """One dict for each movie. All but the first say how they differ from the first."""
    out = []
    first = None
    for path in paths:
        row, frames = measure(emulator, rom, path, category)
        if first is None:
            first = row, frames
        else:
            against(row, frames, *first)
        out.append(row)
    return out


def measure(emulator, rom, path, category):
    row = {"problem": None, "region": None, "power-on": None, "frames": None, "splits": None, "interval": None}
    try:
        info = emulator.movie_info(path)
        row["region"] = info["region"]
        row["power-on"] = {key: value for key, value in info.items() if key.startswith("power-on.")}
        with tempfile.TemporaryDirectory(prefix="ratnes_speedrun_") as folder:
            movie = movies.parse(emulator.canonical_movie(path, folder))
        replay = emulator.replay(rom, path, info["region"], category.splits, category.start, category.end,
                                 frame_starts=bool(movie.events))
        if replay.refused:
            raise Unjudged(replay.refused)
    except (Unjudged, movies.MovieError) as err:
        row["problem"] = str(err)
        return row, None
    row["frames"] = replay.totals["frames"]
    row["splits"] = {name: split_row(replay, category, name) for name in category.splits}
    if replay.interval is not None:
        row["interval"] = {"frames": replay.interval.frames, "master": replay.interval.master,
                           "time": replay.interval.time}
    return row, movies.timeline(movie, replay.starts, replay.totals["cycles"])


def split_row(replay, category, name):
    """When a split happened, counted from the start of the interval, or None.

    `since-start` is None if the start itself did not happen.
    """
    split = replay.splits.get(name)
    if split is None:
        return None
    row = {"frame": split.frame, "master": split.master, "since-start": None}
    start = replay.splits.get(category.start)
    if start is not None:
        row["since-start"] = {"frames": split.boundary - start.boundary, "master": split.master - start.master}
    return row


def against(row, frames, first, first_frames):
    """Adds how a movie differs from the first: each split's time since the start, and the input."""
    row["difference"] = {}
    row["first-different-input"] = None
    row["input"] = None
    if frames is None or first_frames is None:
        return
    for name, split in row["splits"].items():
        other = first["splits"][name]
        if split and other and split["since-start"] and other["since-start"]:
            row["difference"][name] = {key: split["since-start"][key] - other["since-start"][key]
                                       for key in ("frames", "master")}
    k = movies.first_difference(first_frames, frames)
    if k is not None:
        row["first-different-input"] = {"frame": k, "first": describe(first_frames[k]), "this": describe(frames[k])}
        row["input"] = "differs"
    elif len(frames) != len(first_frames):
        row["input"] = "longer" if len(frames) > len(first_frames) else "shorter"
    else:
        row["input"] = "same"


def describe(spans):
    """A frame's input as in a movie: both controllers, then r and p, and the cycle of any later change."""
    out = []
    for span in spans:
        text = movies.written(span.pads) + (" reset" if span.reset else "") + (" power" if span.power else "")
        out.append("%s at cycle +%d" % (text, span.offset) if span.offset else text)
    return ", then ".join(out)
