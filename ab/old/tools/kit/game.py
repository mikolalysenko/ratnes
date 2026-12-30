"""What the tools need to know about one game, in one JSON file: names for bytes, goals, where to start.

    {"title": "Example", "sha256": "...",             of the image, as `sha256sum` prints it
     "movie": "to-level.rnm", "frame": 120,           where a search starts: after this many frames of it
     "bytes": {"x": "0086+0071", "mode": "0012"},     high byte first, as in docs/search.md
     "goals": {"level": ["ge:x:0B40", "eq:mode:05"]}, all of them must hold; ways to be done, by name
     "avoid": ["eq:mode:0B"],                         none may hold
     "same": ["mode", "x"],                           states that agree in these count as one (a guess)
     "score": "x", "buttons": "-,R,RA,RB,RAB",
     "places": {"00:8123": "read the controllers"},   names for code, for the listing
     "writers": {...}}                                the config of tools/writers

Every key but `bytes` is optional. A condition is OP:BYTES:VALUE as `ratnes search` takes it, where
BYTES may use names. Paths are relative to the file. An unknown key is an error, so a typing mistake
can't silently weaken a goal. A profile says where to look and what counts; it proves nothing.
"""
import json
import os
import re

from tools.kit import image as images

KEYS = {"title", "sha256", "movie", "frame", "bytes", "goals", "avoid", "same", "score", "buttons", "places", "writers"}
TESTS = {"eq": lambda a, b: a == b, "ne": lambda a, b: a != b, "ge": lambda a, b: a >= b, "le": lambda a, b: a <= b}


class GameError(ValueError):
    """The profile says something that the tools can't use."""


class Game:
    def __init__(self, fields, folder="."):
        extra = set(fields) - KEYS
        if extra:
            raise GameError("unknown keys: " + ", ".join(sorted(extra)))
        self.fields, self.folder = fields, folder
        self.title = fields.get("title", "")
        self.sha256 = fields.get("sha256")
        self.frame = fields.get("frame")
        self.names = {}
        for name, at in fields.get("bytes", {}).items():
            if re.fullmatch("[0-9A-Fa-f]{4}", name) or not re.fullmatch(r"\w+", name):
                raise GameError("%r can't be a name" % name)
            self.names[name] = self._addresses(at)
        self.goals = {k: tuple(self.condition(c) for c in v) for k, v in fields.get("goals", {}).items()}
        self.avoid = tuple(self.condition(c) for c in fields.get("avoid", ()))
        self.same = tuple(a for n in fields.get("same", ()) for a in self.cells(n))
        self.score = self.cells(fields["score"]) if "score" in fields else None
        self.buttons = fields.get("buttons")
        self.places = fields.get("places", {})
        self.writers = fields.get("writers", {})
        for goal, conditions in self.goals.items():
            if not conditions:
                raise GameError("the goal %r has no condition" % goal)

    @staticmethod
    def _addresses(text):
        out = tuple(int(p, 16) if re.fullmatch("[0-9A-Fa-f]{1,4}", p) else 0x800 for p in text.split("+"))
        if not 1 <= len(out) <= 8 or max(out) > 0x7FF:
            raise GameError("%r: 1 to 8 addresses from 0000 to 07FF, joined by +" % text)
        return out

    def cells(self, text):
        """The addresses that a name, or several joined by +, stands for; high byte first."""
        out = []
        for part in text.split("+"):
            out += self.names[part] if part in self.names else self._addresses(part)
        if len(out) > 8:
            raise GameError("%r: more than 8 bytes" % text)
        return tuple(out)

    def value(self, text, ram):
        return int.from_bytes(bytes(ram[a] for a in self.cells(text)), "big")

    def condition(self, text):
        """(operation, addresses, value) for OP:BYTES:VALUE."""
        part = text.split(":")
        if len(part) != 3 or part[0] not in TESTS or not re.fullmatch("[0-9A-Fa-f]+", part[2]):
            raise GameError("no condition: %r" % text)
        cells, value = self.cells(part[1]), int(part[2], 16)
        if value >> 8 * len(cells):
            raise GameError("%r: the value doesn't fit into %d bytes" % (text, len(cells)))
        return part[0], cells, value

    def done(self, goal, ram):
        """Whether the RAM meets a goal, and nothing in it is to be avoided."""
        return all(holds(c, ram) for c in self.goals[goal]) and not any(holds(c, ram) for c in self.avoid)

    def key(self, ram):
        return bytes(ram[a] for a in self.same or range(0x800))

    def path(self, field):
        return os.path.join(self.folder, self.fields[field])

    def image(self, spec):
        """The game's image; an error if it is another one."""
        got = images.read(spec)
        if self.sha256 and got.sha256 != self.sha256:
            raise GameError("%s isn't the image of this profile" % spec)
        return got

    def search(self, goal):
        """The options for `ratnes search`, without the image and the depth."""
        out = ["--start-movie", self.path("movie")] if "movie" in self.fields else []
        out += ["--start-frames", str(self.frame)] if self.frame is not None else []
        out += ["--buttons", self.buttons] if self.buttons else []
        for option, conditions in (("--goal", self.goals[goal]), ("--avoid", self.avoid)):
            for c in conditions:
                out += [option, show(c)]
        return out


def show(condition):
    op, cells, value = condition
    return "%s:%s:%0*X" % (op, "+".join("%04X" % a for a in cells), 2 * len(cells), value)


def holds(condition, ram):
    op, cells, value = condition
    return TESTS[op](int.from_bytes(bytes(ram[a] for a in cells), "big"), value)


def load(path):
    with open(path) as f:
        return Game(json.load(f), os.path.dirname(os.path.abspath(path)))
