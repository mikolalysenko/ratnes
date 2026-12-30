"""What was pressed, frame by frame: reads and writes every form of it that the tools use.

  .rnm    ratnes's movies (docs/movie-format.md)
  .fm2    FCEUX's. Its first line is a frame before the console's first, so it is dropped here and
          written again on the way out, as `ratnes` does it. Power-on settings that it has no words
          for become comments, "comment ratnes power-on.dot-offset 1", and are read back from there
  .bk2    BizHawk's; read only, through tools/movie/bk2_to_rnm.py
  .pad    RLDUTSBA|RLDUTSBA a line (tools/compare)
  .pads   two hexadecimal bytes a line, controller 1 and 2 (tools/banked, tools/clocked)
  .raw1   one byte a frame, controller 1 only          .raw2   two bytes a frame

A byte has A in bit 0, then B, Select, Start, Up, Down, Left, and Right in bit 7. What a form can't say
is an error, not left out: resets in .pads, input that changes within a frame in anything but .rnm.
"""
import base64
import hashlib
import os
import re
from typing import NamedTuple

BUTTONS = "RLDUTSBA"
START = {"region": "ntsc", "power-on.ram": "fill:00", "power-on.alignment": "0"}
OURS = "ratnes "         # begins the comments of an .fm2 that hold the settings an .fm2 has no words for
PORTS = {"port0": "gamepad", "port1": "gamepad", "port2": "none"}


class PadError(ValueError):
    """Input that this form, or these tools, can't express."""


class Movie(NamedTuple):
    pads: list           # (controller 1, controller 2) for each frame from power-on
    flags: dict = {}     # frame -> "r" (reset), "p" (power) or "rp"
    head: dict = {}      # the header of an .rnm: power-on, region, ROM
    events: tuple = ()   # the `e` lines of an .rnm: (cycle, flags, controller 1, controller 2)
    notes: tuple = ()    # comments


def show(byte):
    """A byte as RLDUTSBA, with dots for what isn't pressed."""
    return "".join(c if byte >> 7 - i & 1 else "." for i, c in enumerate(BUTTONS))


def parse(text):
    """The byte that RLDUTSBA stands for; "-" is a port without a controller."""
    if text == "-":
        return 0
    if len(text) != 8 or any(c not in (b, ".", " ") for c, b in zip(text, BUTTONS)):
        raise PadError("no buttons: %r" % text)
    return sum(1 << 7 - i for i, c in enumerate(text) if c not in ". ")


def buttons(text):
    """The byte for a button set as the search writes it: "-", or letters of RLDUTSBA in any order."""
    if text in ("", "-"):
        return 0
    if len(set(text)) != len(text) or set(text) - set(BUTTONS):
        raise PadError("no button set: %r" % text)
    return sum(1 << 7 - BUTTONS.index(c) for c in text)


def _flags(text):
    if text not in (".", "r", "p", "rp"):
        raise PadError("the command %r" % text)
    return "" if text == "." else text


# What else stands there means another device: https://www.nesdev.org/wiki/Input_devices
_PLAIN = {"port0": ("none", "gamepad"), "port1": ("none", "gamepad"), "port2": ("none",), "fourscore": ("0",), "microphone": ("0",)}


def _read_rnm(data):
    lines = data.decode().replace("\r\n", "\n").rstrip("\n").split("\n")
    if lines[0] != "rnm 1":
        raise PadError("not an .rnm of version 1")
    pads, flags, head, events, notes = [], {}, {}, [], []
    for line in lines[1:]:
        key, _, rest = line.partition(" ")
        if key == "f":
            f, a, b = rest.split(" ")
            if _flags(f):
                flags[len(pads)] = f
            pads.append((parse(a), parse(b)))
        elif key == "e":
            at, f, a, b = rest.split(" ")
            events.append((int(at), _flags(f), parse(a), parse(b)))
        elif key == "fraw":
            raise PadError("an .rnm with more than two controllers")
        elif key == "comment":
            notes.append(rest)
        elif rest not in _PLAIN.get(key, (rest,)):
            raise PadError("an .rnm with %s" % line)
        else:
            head[key] = rest
    return Movie(pads, flags, head, tuple(events), tuple(notes))


def _read_fm2(data):
    pads, flags, head, notes = [], {}, dict(START), []
    lead = True
    for line in data.decode("utf-8", "replace").splitlines():
        if not line.startswith("|"):
            key, _, rest = line.partition(" ")
            if key == "comment" and rest.startswith(OURS + "power-on."):
                head.update([rest[len(OURS):].split(" ", 1)])
            elif key == "comment":
                notes.append(rest)
            elif (key, rest.strip()) in (("fourscore", "1"), ("microphone", "1"), ("binary", "1"), ("port0", "2"), ("port1", "2")) or key == "port2" and rest.strip() != "0":
                raise PadError("an .fm2 with %s" % line)
            elif key in ("palFlag", "dendy") and rest.strip() == "1":
                head["region"] = "pal" if key == "palFlag" else "dendy"
            elif key == "romChecksum" and rest.startswith("base64:"):
                head["rom-md5"] = base64.b64decode(rest[7:]).hex()
            continue
        part = line.split("|")
        command, two = int(part[1] or 0), tuple(parse((p or "........").ljust(8, ".")) for p in part[2:4])
        if lead:
            if any(two):
                raise PadError("buttons in the line before the console's first frame")
            lead = False
            continue
        if command & ~3:
            raise PadError("the command %d of an .fm2" % command)
        if command:
            flags[len(pads)] = ("r" if command & 1 else "") + ("p" if command & 2 else "")
        pads.append(two)
    return Movie(pads, flags, head, (), tuple(notes))


def _read_bk2(data):
    from tools.movie import bk2_to_rnm
    text = bk2_to_rnm.convert_bk2_bytes(data)
    return _read_rnm((text if isinstance(text, str) else text[0]).encode())


def _read_pad(data):
    pads, flags = [], {}
    for line in data.decode().splitlines():
        if line.startswith("#"):
            continue
        if line.endswith(" reset"):
            flags[len(pads)], line = "r", line[:-6]
        a, _, b = line.partition("|")
        pads.append((parse(a), parse(b or "-")))
    return Movie(pads, flags)


def _read_pads(data):
    out = []
    for line in data.decode().splitlines():
        line = line.split("#")[0].split()
        if line:
            if len(line) > 2 or not all(re.fullmatch("[0-9A-Fa-f]{1,2}", x) for x in line):
                raise PadError("not two hexadecimal bytes: %r" % " ".join(line))
            out.append((int(line[0], 16), int(line[1], 16) if len(line) > 1 else 0))
    return Movie(out)


def _read_raw2(data):
    if len(data) & 1:
        raise PadError("an odd number of bytes")
    return Movie(list(zip(data[::2], data[1::2])))


def _head(movie, image):
    head = dict(START)
    head.update((k, v) for k, v in movie.head.items() if not k.startswith(("rom-", "port")))
    out = ["rnm 1"] + ["%s %s" % (k, head.pop(k)) for k in START]
    out += ["%s %s" % kv for kv in head.items() if kv[0].startswith("power-on.")]
    out += ["%s %s" % kv for kv in PORTS.items()]
    sha = image.sha256 if image else movie.head.get("rom-sha256")
    return out + (["rom-sha256 " + sha] if sha else []) + ["comment " + n for n in movie.notes]


def _write_rnm(movie, image):
    out = _head(movie, image)
    out += ["f %s %s %s" % (movie.flags.get(i, "."), show(a), show(b)) for i, (a, b) in enumerate(movie.pads)]
    out += ["e %d %s %s %s" % (at, f or ".", show(a), show(b)) for at, f, a, b in movie.events]
    return "\n".join(out) + "\n"


def _write_fm2(movie, image):
    if movie.events:
        raise PadError("an .fm2 can't say that input changes within a frame")
    region = movie.head.get("region", "ntsc")
    out = ["version 3", "emuVersion 22020", "rerecordCount 0", "palFlag %d" % (region == "pal")]
    out += ["dendy 1"] if region == "dendy" else []
    if image:
        body = hashlib.md5(image.prg + image.chr).digest()
        out += ["romFilename " + image.name, "romChecksum base64:" + base64.b64encode(body).decode()]
    out += ["guid 00000000-0000-0000-0000-000000000000", "fourscore 0", "port0 1", "port1 1", "port2 0"]
    out += ["comment %s%s %s" % (OURS, k, v) for k, v in movie.head.items() if k.startswith("power-on.") and v != START.get(k)]
    out += ["comment " + n for n in movie.notes] + ["|0|........|........||"]
    for i, (a, b) in enumerate(movie.pads):
        f = movie.flags.get(i, "")
        out.append("|%d|%s|%s||" % (("r" in f) + 2 * ("p" in f), show(a), show(b)))
    return "\n".join(out) + "\n"


def _plain(movie, form):
    lost = [what for what, there in (("resets", movie.flags), ("changes within a frame", movie.events)) if there]
    if lost:
        raise PadError("%s can't say %s" % (form, " or ".join(lost)))
    return movie.pads


def _write_pad(movie, image):
    if movie.events or any(f != "r" for f in movie.flags.values()):
        raise PadError("a .pad has only whole frames, with or without a reset")
    return "".join("%s|%s%s\n" % (show(a), show(b), " reset" if i in movie.flags else "")
                   for i, (a, b) in enumerate(movie.pads))


def _write_pads(movie, image):
    return "".join("%02x %02x\n" % p for p in _plain(movie, ".pads"))


def _write_raw1(movie, image):
    if any(b for _, b in movie.pads):
        raise PadError(".raw1 has no controller 2")
    return bytes(a for a, _ in _plain(movie, ".raw1"))


def _write_raw2(movie, image):
    return bytes(x for p in _plain(movie, ".raw2") for x in p)


READ = {".rnm": _read_rnm, ".fm2": _read_fm2, ".bk2": _read_bk2, ".pad": _read_pad, ".pads": _read_pads,
        ".raw1": lambda data: Movie([(a, 0) for a in data]), ".raw2": _read_raw2}
WRITE = {".rnm": _write_rnm, ".fm2": _write_fm2, ".pad": _write_pad, ".pads": _write_pads,
         ".raw1": _write_raw1, ".raw2": _write_raw2}


def _form(path, form, table):
    form = form or os.path.splitext(os.fspath(path))[1].lower()
    if form not in table:
        raise PadError("don't know the form %r; there are %s" % (form, " ".join(sorted(table))))
    return table[form]


def read(path, form=None):
    """The movie in a file. `form` is a suffix like ".pads", for a file that is named otherwise."""
    with open(path, "rb") as f:
        data = f.read()
    try:
        return _form(path, form, READ)(data)
    except PadError:
        raise
    except (ValueError, IndexError) as e:
        raise PadError("not a movie of this form: %s" % str(e)[:80])


def write(path, movie, image=None, form=None):
    """Writes a movie, or a list of pairs of bytes. The image, if given, is named in it."""
    if not isinstance(movie, Movie):
        movie = Movie(list(movie))
    out = _form(path, form, WRITE)(movie, image)
    with open(path, "wb") as f:
        f.write(out if isinstance(out, bytes) else out.encode())


def trim(movie):
    """Without the frames at the end in which nothing happens."""
    n = len(movie.pads)
    while n and movie.pads[n - 1] == (0, 0) and n - 1 not in movie.flags:
        n -= 1
    return movie._replace(pads=movie.pads[:n])
