"""Compare console states at split boundaries using the emulator's canonical saves."""
from collections import namedtuple
import hashlib
from pathlib import Path
import struct
import tempfile

from .emulator import Replay, Unjudged, read_replay

Snapshot = namedtuple("Snapshot", "boundary sha256 sections ram")


def decode(raw, boundary, totals):
    """Read the outer framing and the RAM field of CONS in docs/savestate-format.md."""
    if raw[:6] != b"RNST\x17\x00":
        raise Unjudged("state comparison needs a version 23 ratnes save")
    pos = 6
    sections = {}
    for tag in (b"CONS", b"CPU\0", b"PPU\0", b"APU\0", b"CART"):
        if raw[pos:pos + 4] != tag or pos + 8 > len(raw):
            raise Unjudged("missing or out of order section in ratnes save")
        size, = struct.unpack_from("<I", raw, pos + 4)
        pos += 8
        if not size or pos + size > len(raw):
            raise Unjudged("empty or truncated section in ratnes save")
        data = memoryview(raw)[pos:pos + size]
        sections[tag.rstrip(b"\0").decode("ascii")] = hashlib.sha256(data).hexdigest()
        if tag == b"CONS":
            # Region, PPU wait, then four u64 counters precede the 2 KiB of RAM.
            if size < 41 + 2048:
                raise Unjudged("truncated console data in ratnes save")
            if struct.unpack_from("<QQ", data, 9) != (totals["master"], totals["cycles"]):
                raise Unjudged("the save and the replay disagree about the clock")
            ram = bytes(data[41:41 + 2048])
        pos += size
    if pos != len(raw):
        raise Unjudged("trailing data in ratnes save")
    return Snapshot(boundary, hashlib.sha256(raw).hexdigest(), sections, ram)


def capture(emulator, rom, movie, region, split):
    # --frames 0 would replay the entire movie.
    if split.boundary == 0:
        raise Unjudged("cannot save the state before the very first frame")
    with tempfile.TemporaryDirectory(prefix="ratnes_split_") as folder:
        path = Path(folder) / "split.state"
        out = emulator.succeed("run", rom, "--movie", movie, "--frames", str(split.boundary),
                               "--time", "--save-state", str(path))
        run = Replay()
        read_replay(run, out, region, [], None, False)
        if run.totals["frames"] != split.boundary or run.totals["master"] != split.master:
            raise Unjudged("the replay did not stop at the requested split")
        try:
            raw = path.read_bytes()
        except OSError as err:
            raise Unjudged("cannot read the split state: %s" % err.strerror)
        return decode(raw, split.boundary, run.totals)


def collect(emulator, rom, movie, region, splits, names):
    states, seen = {}, {}
    for name in names:
        if name in splits:
            split = splits[name]
            if split.boundary not in seen:
                seen[split.boundary] = capture(emulator, rom, movie, region, split)
            states[name] = seen[split.boundary]
    return states


def describe(state, reference):
    if state is None:
        return None
    result = {"boundary": state.boundary, "sha256": state.sha256,
              "different-sections": None, "ram-differences": None}
    if reference is not None:
        result["different-sections"] = [name for name, digest in state.sections.items()
                                        if digest != reference.sections[name]]
        result["ram-differences"] = [{"address": i, "first": a, "this": b}
                                     for i, (a, b) in enumerate(zip(reference.ram, state.ram)) if a != b]
    return result
