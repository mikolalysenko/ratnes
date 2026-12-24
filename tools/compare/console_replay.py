#!/usr/bin/env python3
"""Play a console replay file (.r08) on `ratnes pipe`.

An .r08 file is what replay devices for the NES's controller ports are fed with: two bytes a record,
one for each port, bit 7 for A down to bit 0 for Right, no header
(https://github.com/dwangoac/TASBot-Projects, `Dump_Scripts/fceux_dump_frames.lua`). In a "frame" file
there is a record for each frame in which the game reads the controllers. The device can't see the
picture: it answers with one record through all of a frame's reads and goes on to the next one with
the first strobe of a later frame. So a frame in which the game doesn't read, because it had more to
do than fits, uses none up, and a game that takes one frame more or less somewhere than the console
that the file was made for falls out of step with its input for good. In a "poll" file every strobe
uses up a record (`--polls`), and in a "vsync" file every frame, whether the game reads or not
(`--vsync`).

    console_replay.py RATNES ROM FILE.r08 [--polls | --vsync] [--skip N]
        [--get-first 0|1] [--dot-offset 0..2] [--pictures DIR --at 0.25,0.5,1]

prints one JSON object. Where the first record belongs is not in the file: the people who play such
files on consoles set it by hand, as a count of blank records before it or of records to leave out.
`--skip` does both; a game that needs another one than 0 goes wrong within its first menus.
A console also wakes with its two clocks in one of several phases by chance (docs/nondeterminism.md),
and a file may play through in some of them only: `--get-first` and `--dot-offset` choose one of six.
ROM may be a zip with one image in it. No replay file is part of this
repository.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from typing import List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "subframe"))

from render import raw_frame_to_png  # noqa: E402
from replay import PipeDriver, _extract_rom_to_tmp, _make_rnm_power_on  # noqa: E402

MAX_STROBES = 64


def reverse_bits(byte: int) -> int:
    return int(f"{byte:08b}"[::-1], 2)


def records(data: bytes, skip: int = 0) -> List[Tuple[int, int]]:
    """The records as `pipe` takes them, bit 0 for A up to bit 7 for Right, without the first `skip`,
    or behind `-skip` blank ones."""
    pairs = [(reverse_bits(data[i]), reverse_bits(data[i + 1])) for i in range(0, len(data) - 1, 2)]
    return pairs[skip:] if skip >= 0 else [(0, 0)] * -skip + pairs


class Player:
    def __init__(self, pipe: PipeDriver):
        self.pipe = pipe
        self.frames = 0
        self.lag = 0

    def subframes(self, pads: Sequence[Tuple[int, int]]) -> Tuple[int, bool]:
        """Holds each of `pads` up to a strobe's end or a vertical blank, the first of which ends the
        call: how many were used up, and whether a vertical blank came."""
        text = "".join(f"{a:02x}{b:02x}" for a, b in pads)
        reply = self.pipe.cmd("step_subframe " + text).split()
        if reply[:2] != ["ok", "subframe"]:
            raise RuntimeError(" ".join(reply))
        return int(reply[2]), reply[3] == "1"

    def frame(self, pad: Tuple[int, int]) -> bool:
        """One frame with the pads held; whether the game strobed them."""
        strobes = 0
        while True:
            used, blank = self.subframes([pad] * MAX_STROBES)
            strobes += used - blank
            if blank:
                self.frames += 1
                self.lag += strobes == 0
                return strobes > 0

    def polls(self, pad: Tuple[int, int]) -> bool:
        """One strobe; false if a vertical blank came first."""
        _, blank = self.subframes([pad])
        self.frames += blank
        return not blank

    def vsync(self, pad: Tuple[int, int]) -> bool:
        """One frame, which always counts."""
        self.frame(pad)
        return True

    def picture(self, path: str, folder: str) -> None:
        """The next frame as a PNG file, without playing it."""
        state = os.path.join(folder, "state")
        self.checked("save " + state)
        _, _, video = self.pipe.step_frame_video()
        with open(path, "wb") as f:
            f.write(raw_frame_to_png(self.pipe.palette() + video))
        self.checked("load " + state)

    def checked(self, command: str) -> None:
        reply = self.pipe.cmd(command)
        if not reply.startswith("ok"):
            raise RuntimeError(f"{command}: {reply}")


def start_state(ram: str, alignment: int, get_first: int, dot_offset: int) -> str:
    """A movie without frames that has the console's state at power-on."""
    return (_make_rnm_power_on("ntsc", ram, alignment, 0xEE, 0xFF)
            + f"power-on.get-first {get_first}\npower-on.dot-offset {dot_offset}\n")


def play(ratnes: str, rom: str, pads: Sequence[Tuple[int, int]], *, kind: str = "frame",
         pictures: Optional[str] = None, at: Sequence[float] = (), after: int = 0, alignment: int = 0,
         get_first: int = 0, dot_offset: int = 0, ram: str = "fill:00", max_frames: int = 2_000_000) -> dict:
    """Plays `pads` to the end and `after` frames more. `kind`: what uses up a record, "frame", "polls"
    or "vsync". `at`: the parts of the file, from 0 to 1, after which a picture is taken; one more is
    taken at the end."""
    with tempfile.TemporaryDirectory(prefix="ratnes_r08_") as folder:
        start = os.path.join(folder, "start.rnm")
        with open(start, "w", encoding="ascii") as f:
            f.write(start_state(ram, alignment, get_first, dot_offset))
        pipe = PipeDriver(ratnes, _extract_rom_to_tmp(rom, folder), start)
        try:
            player = Player(pipe)
            use = {"frame": player.frame, "polls": player.polls, "vsync": player.vsync}[kind]
            marks = sorted(int(part * len(pads)) for part in at)
            taken: List[dict] = []

            def take(done: int) -> None:
                if pictures:
                    name = f"{len(taken):02d}.png"
                    player.picture(os.path.join(pictures, name), folder)
                    taken.append({"picture": name, "records": done, "frames": player.frames})

            done = 0
            while done < len(pads) and player.frames < max_frames:
                while marks and done >= marks[0]:
                    marks.pop(0)
                    take(done)
                done += use(pads[done])
            for _ in range(after):
                player.frame((0, 0))
            take(done)
            state = pipe.cmd("hash")
            pipe.quit()
            return {"records": len(pads), "played": done, "frames": player.frames, "lag": player.lag,
                    "hash": state.split()[-1], "pictures": taken}
        finally:
            pipe.close()


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Play a console replay file (.r08) on ratnes.")
    p.add_argument("ratnes")
    p.add_argument("rom")
    p.add_argument("replay")
    kind = p.add_mutually_exclusive_group()
    kind.add_argument("--polls", dest="kind", action="store_const", const="polls", default="frame",
                      help="a record for each strobe")
    kind.add_argument("--vsync", dest="kind", action="store_const", const="vsync",
                      help="a record for each frame, also one without a strobe")
    p.add_argument("--skip", type=int, default=0, help="records to leave out at the start; below 0, blank ones to put before them")
    p.add_argument("--after", type=int, default=600, help="frames to run on with nothing pressed")
    p.add_argument("--alignment", type=int, default=0)
    p.add_argument("--get-first", type=int, choices=(0, 1), default=0)
    p.add_argument("--dot-offset", type=int, default=0)
    p.add_argument("--ram", default="fill:00")
    p.add_argument("--pictures", help="folder for pictures, PNG files")
    p.add_argument("--at", default="", help="parts of the file after which to take one")
    a = p.parse_args(argv)
    with open(a.replay, "rb") as f:
        pads = records(f.read(), a.skip)
    at = [float(x) for x in a.at.split(",") if x]
    print(json.dumps(play(a.ratnes, a.rom, pads, kind=a.kind, pictures=a.pictures, at=at,
                          after=a.after, alignment=a.alignment, get_first=a.get_first,
                          dot_offset=a.dot_offset, ram=a.ram)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
