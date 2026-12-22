"""The input in a movie: what is pressed when, and which rules it breaks.

It reads the canonical `.rnm` text that `ratnes movie convert` writes
(docs/movie-format.md), so `ratnes` has already checked the file.
"""
from collections import namedtuple

from . import regions
from .category import BUTTONS, RATE
from .claims import plural

# Bit 7 is Right, as in the movie format.
BIT = {button: 0x80 >> place for place, button in enumerate(BUTTONS)}
NAMES = dict(zip(BUTTONS, ("Right", "Left", "Down", "Up", "Start", "Select", "B", "A")))
OPPOSITES = (("L", "R"), ("U", "D"))

Frame = namedtuple("Frame", "pads reset power other")
Event = namedtuple("Event", "cycle pads reset power")
# The input from `offset` CPU cycles into a frame on. `power` is a power cycle there.
Span = namedtuple("Span", "offset pads reset power")


class MovieError(Exception):
    """The movie has input that these tools can't read."""


class Movie:
    def __init__(self, header, frames, events):
        self.header = header
        self.region = header.get("region")
        self.frames = frames
        self.events = events


def parse(text):
    header, frames, events = {}, [], []
    lines = text.split("\n")
    if lines[0] != "rnm 1":
        raise MovieError("this is not a version 1 .rnm movie")
    for line in lines[1:]:
        key, _, rest = line.partition(" ")
        words = rest.split(" ")
        if key == "f" and len(words) == 3:
            reset, power, other = read_flags(words[0])
            frames.append(Frame((read_pad(words[1]), read_pad(words[2])), reset, power, other))
        elif key == "e" and len(words) == 4:
            reset, power, _ = read_flags(words[1])
            events.append(Event(int(words[0]), (read_pad(words[2]), read_pad(words[3])), reset, power))
        elif key in ("f", "e", "fraw"):
            raise MovieError("the movie has input for other devices than two standard controllers")
        elif key:
            header.setdefault(key, rest)
    for key, value in (("fourscore", "1"), ("microphone", "1")):
        if header.get(key) == value:
            raise MovieError("the movie uses the %s" % key)
    if header.get("region") not in regions.REGIONS:
        raise MovieError("the movie names no region")
    return Movie(header, frames, events)


def read_pad(text):
    if text == "-":
        return 0
    bits = 0
    for place, letter in enumerate(BUTTONS):
        if text[place:place + 1] == letter:
            bits |= 0x80 >> place
        elif text[place:place + 1] != ".":
            raise MovieError("the movie has a controller field that can't be read")
    return bits


def read_flags(text):
    flags, _, other = text.partition("+")
    return "r" in flags, "p" in flags, bool(other)


def written(pads):
    """Both controllers' buttons, as in a movie's frame line."""
    return " ".join("".join(b if pad & BIT[b] else "." for b in BUTTONS) for pad in pads)


def guessed_starts(movie):
    """About where the frames begin and the movie ends, if it has not been replayed."""
    starts = [0]
    if movie.frames:
        while len(starts) <= len(movie.frames):
            starts.append(regions.guessed_frame_start(movie.region, len(starts)))
        return starts, starts[-1]
    end = movie.events[-1].cycle + 1 if movie.events else 0
    while starts[-1] < end:
        starts.append(regions.guessed_frame_start(movie.region, len(starts)))
    return starts, end


def timeline(movie, starts=None, end=None):
    """The input that the console gets, as one list of Spans for each frame.

    `starts` are the CPU cycles on which the frames begin and `end` the cycle
    after the last: a replay knows them. They matter only to a movie with events.
    An event that comes after the last frame is never reached.
    """
    if not movie.events:
        return [[Span(0, f.pads, f.reset, f.power and k > 0)] for k, f in enumerate(movie.frames)]
    count = len(movie.frames) or sum(start < end for start in starts)
    frames, at, held = [], 0, Span(0, (0, 0), False, False)
    for k in range(count):
        if movie.frames:
            # A power cycle on frame 0 only restates the one that the movie starts from.
            f = movie.frames[k]
            held = Span(0, f.pads, f.reset, f.power and k > 0)
        else:
            held = held._replace(offset=0, power=False)
        spans = [held]
        stop = starts[k + 1] if k + 1 < len(starts) else end
        while at < len(movie.events) and movie.events[at].cycle < stop:
            held = apply_event(spans, movie.events[at], starts[k])
            at += 1
        frames.append(spans)
    return frames


def apply_event(spans, event, frame_start):
    """Adds an event to a frame's spans, unless it changes nothing. Returns the input held after it."""
    offset, last = event.cycle - frame_start, spans[-1]
    if offset == last.offset:
        # It takes effect before the cycle runs, so what it overwrites was never seen.
        spans[-1] = Span(offset, event.pads, event.reset, last.power or event.power)
        if len(spans) > 1 and not spans[-1].power and spans[-2][1:3] == spans[-1][1:3]:
            spans.pop()
    elif event.power or (event.pads, event.reset) != (last.pads, last.reset):
        spans.append(Span(offset, event.pads, event.reset, event.power))
    return spans[-1]


def presses(frames):
    """For each controller, the frames on which each button goes down."""
    down = [{b: [] for b in BUTTONS} for _ in range(2)]
    before = (0, 0)
    for k, spans in enumerate(frames):
        for span in spans:
            for pad in range(2):
                new = span.pads[pad] & ~before[pad]
                if new:
                    for button in BUTTONS:
                        if new & BIT[button]:
                            down[pad][button].append(k)
            before = span.pads
    return down


def most_in_a_second(pressed, region):
    """The most presses within any second, counted in whole frames."""
    window = regions.frames_per_second(region)
    most = first = 0
    for last, frame in enumerate(pressed):
        while pressed[first] <= frame - window:
            first += 1
        most = max(most, last - first + 1)
    return most


def resets(frames):
    """(frame, "reset" or "power cycle") for each one."""
    out, before = [], False
    for k, spans in enumerate(frames):
        for span in spans:
            if span.power:
                out.append((k, "power cycle"))
                before = False
            if span.reset and not before:
                out.append((k, "reset"))
            before = span.reset
    return out


def changes_inside(frames):
    """(frame, CPU cycles into it) for each change of input after a frame has begun."""
    return [(k, span.offset) for k, spans in enumerate(frames) for span in spans if span.offset > 0]


def stretches(marked):
    """Runs of consecutive frames in an ascending list, as (first, last)."""
    out = []
    for k in marked:
        if out and k <= out[-1][1] + 1:
            out[-1] = (out[-1][0], k)
        else:
            out.append((k, k))
    return out


def opposites(frames):
    """(controller, "L", "R", first frame, last frame) for each stretch with both held at once."""
    out = []
    for pad in range(2):
        for one, other in OPPOSITES:
            both = BIT[one] | BIT[other]
            held = [k for k, spans in enumerate(frames) if any(s.pads[pad] & both == both for s in spans)]
            out += [(pad + 1, one, other, first, last) for first, last in stretches(held)]
    return out


def used(frames, pad):
    """Stretches of frames with a button down on this controller."""
    return stretches([k for k, spans in enumerate(frames) if any(span.pads[pad] for span in spans)])


def too_fast(pressed, limit, region):
    """Stretches of frames, each with more than `limit` presses within one of its seconds."""
    window = regions.frames_per_second(region)
    out = []
    for last in range(limit, len(pressed)):
        first = last - limit
        if pressed[last] - pressed[first] < window:
            if out and pressed[first] <= out[-1][1]:
                out[-1] = (out[-1][0], pressed[last])
            else:
                out.append((pressed[first], pressed[last]))
    return out


def violations(frames, category, region):
    """What the category's input rules forbid, each as a dict with its rule, frames and words."""
    out = []

    def broken(rule, first, last, text):
        out.append({"rule": rule, "frame": first, "last-frame": last, "text": text})

    if "opposite-directions" in category.forbidden:
        for pad, one, other, first, last in opposites(frames):
            broken("opposite-directions", first, last,
                   "%s and %s together on controller %d" % (NAMES[one], NAMES[other], pad))
    if "controller-2" in category.forbidden:
        for first, last in used(frames, 1):
            broken("controller-2", first, last, "input on controller 2")
    if "reset" in category.forbidden:
        for k, what in resets(frames):
            broken("reset", k, k, "a " + what)
    if "input-inside-frame" in category.forbidden:
        for k, offset in changes_inside(frames):
            broken("input-inside-frame", k, k, "the input changes %d CPU cycles into the frame" % offset)
    down = presses(frames)
    for button, limit in category.rates.items():
        for pad in range(2):
            for first, last in too_fast(down[pad][button], limit, region):
                broken(RATE, first, last, "%s goes down more than %s in a second on controller %d"
                       % (NAMES[button], plural(limit, "time"), pad + 1))
    return out


def last_input(frames):
    """The last frame on which the input changed, as `last-input` in docs/timing.md, or None."""
    before, last = ((0, 0), False), None
    for k, spans in enumerate(frames):
        for span in spans:
            if span.power or (span.pads, span.reset) != before:
                last = k
            before = (span.pads, span.reset)
    return last


def first_difference(one, other):
    """The first frame whose input differs, or None if one movie only goes on for longer."""
    for k, (a, b) in enumerate(zip(one, other)):
        if a != b:
            return k
    return None
