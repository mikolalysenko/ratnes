"""Branch a ratnes pipe session, falling back to private files on older pipes or cache misses."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from tools.video.movie_util import format_pad_str, parse_pad_str
from tools.video.pipe_client import PipeClientError, PipeSession


@dataclass
class Record:
    path: Path

    def to_pipe_args(self):
        return ["--record", str(self.path)]


def advance(pipe, count):
    if count and pipe.skip_movie(count) != count:
        raise ValueError("movie ended before the requested start")


def record_prefix(command, options, path, capture):
    """Let ratnes interpret the movie and produce a canonical header and frame rows."""
    source = options.prefix or options.candidate
    with PipeSession(command, options.rom, movie=source, console=Record(path)) as pipe:
        start = options.start
        if options.candidate:
            start = start or 0
            if options.mapping:
                count = options.mapping["steps"]
            else:
                count = len(capture.timeline(pipe.region, getattr(options, "phase", 0))) + options.lead
            if start + count > pipe.movie_total:
                raise ValueError("candidate ends before the last selected picture")
            advance(pipe, start + count)
        elif options.prefix:
            if start is None:
                start = pipe.movie_total
            advance(pipe, start)
            if options.resume:
                if options.resume > start:
                    raise ValueError("--resume exceeds the length of the prefix")
                start -= options.resume
                count = options.resume
        else:
            start = start or 0
            pipe.step_n(start)
        pipe._send("quit")
        if pipe._readline() != "ok bye" or pipe.proc.wait() != 0:
            raise PipeClientError("could not record the initial movie")
    return start, split_candidate(path, count) if options.candidate or options.resume else None


def split_candidate(path, count):
    """Leave only the known prefix on disk. Use ratnes's own FM2 frame numbering."""
    lines = path.read_bytes().splitlines(keepends=True)
    pads = gamepads(lines[-count:])
    path.write_bytes(b"".join(lines[:-count]))
    return pads


def gamepads(lines):
    """Read a sequence of canonical sentar movie rows."""
    pads = []
    for line in lines:
        fields = line.split()
        if len(fields) != 4 or fields[:2] != [b"f", b"."]:
            raise ValueError("candidate segment must have only ordinary gamepad rows without commands")
        a, b = (parse_pad_str(token.decode("ascii")) for token in fields[2:])
        if (format_pad_str(a).encode(), format_pad_str(b).encode()) != tuple(fields[2:]):
            raise ValueError("candidate requires two standard gamepad ports")
        pads.append(a | (b << 8))
    return pads


def previous_pad(path):
    """Use the last ordinary row in a canonical prefix to seed the next hold."""
    with path.open("rb") as movie:
        movie.seek(max(0, path.stat().st_size - 128))
        rows = movie.read().splitlines()
    fields = rows[-1].split() if rows else []
    if len(fields) == 4 and fields[:2] == [b"f", b"."]:
        return parse_pad_str(fields[2].decode()) | (parse_pad_str(fields[3].decode()) << 8)
    return 0


def append_inputs(path, idle, pads):
    with path.open("a", encoding="utf-8", newline="\n") as movie:
        for _ in range(idle):
            movie.write("f . ........ ........\n")
        for pad in pads:
            movie.write(f"f . {format_pad_str(pad & 255)} {format_pad_str(pad >> 8)}\n")


def format_input(pad, players):
    """One joint action packs player one in the low byte and player two in the high byte."""
    first = format_pad_str(pad & 255)
    return first if players == 1 else first + "/" + format_pad_str(pad >> 8)


class Machine(PipeSession):
    """Keep the boot state and a bounded ring of recent branch points on the pipe."""

    def __init__(self, command, rom, movie, folder):
        self.source = Path(folder, "parent")
        self.target = Path(folder, "child")
        self.written = None
        prefix = str(movie) if movie is not None else None
        self.opening = (command, rom, prefix)
        super().__init__(command, rom, movie=prefix)
        self._trials = True
        self._batches = True
        self._slots = {}
        self._states = {}
        self._next = 0
        self._capacity = 256
        self._previous = None
        try:
            self.cold = self.save()
        except Exception:
            self.close()
            raise

    def save(self):
        if self._trials:
            state = self._snapshot()
            if state is not None:
                return state
        self._send(f"save {self.target}")
        reply = self._readline()
        if not reply.startswith("ok saved "):
            raise PipeClientError(f"save failed: {reply}")
        state = self.target.read_bytes()
        if not state or reply != f"ok saved {len(state)}":
            raise PipeClientError("short savestate")
        return state

    def _snapshot(self):
        slot = self._next
        self._send(f"snapshot {slot}")
        reply = self._readline()
        if (reply == "err unknown command" and slot == 0) or reply == "err snapshot budget exceeded":
            self._trials = False
            self._slots.clear()
            self._states.clear()
            return None
        fields = reply.split()
        if len(fields) != 2 or fields[0] != "data" or not fields[1].isdigit() or not 0 < int(fields[1]) <= 16 << 20:
            raise PipeClientError(f"snapshot failed: {reply}")
        state = self._read_exact(int(fields[1]))
        self._read_trailer()
        if not slot:
            self._capacity = min(256, (16 << 20) // len(state))
        # Only complete, byte-equal states can share a slot. Keep slot zero
        # pinned for the partial power-on frame. Eviction only costs a load.
        old = self._states.pop(slot, None)
        if old is not None and self._slots.get(old) == slot:
            del self._slots[old]
        if not slot or state != self.cold:
            self._states[slot] = state
            self._slots[state] = slot
        self._next = slot + 1 if slot + 1 < self._capacity else 1
        return state

    def restore(self, state):
        slot = self._slots.get(state)
        if slot is not None:
            self._send(f"recall {slot}")
            fields = self._readline().split()
            if len(fields) != 4 or fields[:2] != ["ok", "loaded"]:
                raise PipeClientError(f"recall failed: {fields}")
            self.frame, self.cycles = map(int, fields[2:])
            if self.cycles == 0:
                self.movie_cursor = 0
            return
        # Output is deliberately absent from savestates (docs/design.md). The
        # partial power-on frame can leave pixels in the host buffer untouched.
        # A clean pipe gives exactly the same initial picture as movie replay.
        if state == self.cold:
            self.close()
            command, rom, movie = self.opening
            super().__init__(command, rom, movie=movie)
            return
        if state is not self.written:
            self.source.write_bytes(state)
            self.written = state
        self._send(f"load {self.source}")
        reply = self._readline()
        if not reply.startswith("ok loaded "):
            raise PipeClientError(f"load failed: {reply}")

    def branch(self, state, pad):
        slot = self._slots.get(state)
        if slot is not None:
            return self._trial(pad, slot)
        self.restore(state)
        return self.play(pad)

    def branches(self, state, pads, workers):
        """A completed batch can be consumed even if pruning moves the live machine."""
        slot = self._slots.get(state)
        if slot is None and self._batches and self._trials:
            self.restore(state)
            if self.save() != state:
                raise PipeClientError("restored parent changed during snapshot")
            slot = self._slots.get(state)
        for start in range(0, len(pads), 64):
            group = pads[start:start + 64]
            if self._batches and slot is not None and self._slots.get(state) == slot:
                values = self._branch_group(slot, group, workers)
                if values is not None:
                    yield from values
                    continue
                self._batches = False
            for pad in group:
                yield pad, self.branch(state, pad), None

    def _branch_group(self, slot, pads, workers):
        pairs = "".join(f"{pad & 255:02x}{pad >> 8 & 255:02x}" for pad in pads)
        self._send(f"branches {slot} {workers} {pairs}")
        reply = self._readline()
        if reply in ("err unknown command", "err branches unavailable"):
            return None
        if reply != f"branches {len(pads)}":
            raise PipeClientError(f"branches failed: {reply}")
        # Always drain this group before yielding. An early state limit or
        # a forecast may start another request before the next child.
        children = []
        video = None
        for pad in pads:
            fields = self._readline().split()
            if len(fields) != 4 or fields[0] != "child" or not all(f.isdigit() for f in fields[1:]):
                raise PipeClientError(f"invalid branch header: {fields}")
            length, offset, picture = map(int, fields[1:])
            row = self.width * 2
            size = row * self.height
            if (not 0 < length <= 16 << 20 or offset + picture > size or
                    offset % row or picture % row):
                raise PipeClientError(f"invalid branch length: {fields}")
            state = self._read_exact(length)
            if picture == size:
                video = self._read_exact(picture)
            elif video is None:
                raise PipeClientError("missing first branch picture")
            elif picture:
                strip = self._read_exact(picture)
                video = b"".join((video[:offset], strip, video[offset + picture:]))
            self._read_trailer()
            children.append((pad, video, state))
        return children

    def play(self, pad):
        if self._trials:
            return self._trial(pad)
        return self.step(pad & 255, pad >> 8)[0]

    def _trial(self, pad, slot=None):
        prefix = "" if slot is None else f"{slot} "
        self._send(f"trial {prefix}{pad & 255:02x} {pad >> 8 & 255:02x}")
        reply = self._readline()
        if reply.startswith("ok same "):
            fields = reply.split()
            if self._previous is None or len(fields) != 4:
                raise PipeClientError(f"invalid repeated picture: {reply}")
            self.frame, self.cycles = map(int, fields[2:])
        else:
            self._previous, _ = self._finish_frame_reply(reply)
        if slot == 0:
            self.movie_cursor = 0
        return self._previous
