#!/usr/bin/env python3
"""Play runs beside another emulator's RAM traces, and read RAM at that emulator's instant.

A RAM trace (docs/compare-trace.md) has one sample a frame. Mesen reads RAM at scanline 241,
dot 0, `Nes::run_frame` ends with the CPU cycle that reaches dot 1, and that cycle's own write
is in ratnes's sample but not in Mesen's. So a trace made by ratnes_trace.py differs from
Mesen's now and then for one frame although both machines did the same. This tool holds the
trace against ratnes's RAM after the frame's last CPU cycle and after the one before it.

    python3 tools/compare/sweep/beside.py --ratnes BIN --plan PLAN.json [--jobs 2]

PLAN is a list of runs: id, rom (.nes, or a .zip with one), pad, trace (path without
`.ramtrace.gz`), and optionally frames, region, and what a console leaves to chance: get_first,
dot_offset and alignment (where the clocks stand at power-on; on PAL Mesen's place is alignment 3 with dot_offset 1, if Mesen
starts at 27/8/8/1016),
reset_point, reset_half (0 or 1: which half of an APU cycle a reset falls in) and reset_dot_offset
(which dot of a CPU cycle the PPU restarts at). Mesen 2.1.1 restarts both clocks from the same place
at every reset, wherever they stood: beside its traces that is reset_dot_offset 1 and reset_half 0.
unexpected_dmc_reload 0 is an earlier chip, without a second DMA after a late sample byte, as Mesen has it.
early_input true gives the machine a frame's input from the CPU cycle on that contains dot 0 of line
241, where Mesen takes it (its setting InputScanline), and not from the cycle after the frame's end:
*Dragon Warrior IV* ends the controllers' strobe between the two. No console knows this moment: a
player's hands do not follow the PPU.
One JSON line comes out for each: how many frames were `equal`, `earlier` (equal one cycle before
the end), equal but for the stack page (`stack`: bytes above the stack pointer are never read),
and the ranges of frames that `differ`. Nothing is written elsewhere.

Whole frames run in blocks (`step_n`), many times as fast as cycle by cycle. A state is saved every
64 frames, and a frame whose RAM isn't equal at its end is played again from there, its last cycles
one by one. So the verdicts are the same as with every frame played that way (`--slow`), but that a frame
in which only the stack page differs counts as `stack` without another look.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import common  # noqa: E402
import ratnes_trace as rt  # noqa: E402

LINES = {"ntsc": 262, "pal": 312, "dendy": 312}


class Machine:
    """A `ratnes pipe` that runs whole frames and keeps the RAM of the cycle before the end."""

    def __init__(self, ratnes, rom, region, options):
        self.lines, self.dots = LINES[region], 3.2 if region == "pal" else 3.0
        self.region = region
        self.proc = subprocess.Popen(
            [ratnes, "pipe", rom, "--region", region] + options,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        assert rt._read_line(self.proc).startswith("ok ratnes-pipe ")
        self.settle()

    def say(self, command):
        reply = rt._send_and_reply(self.proc, command)
        if not reply.startswith("ok"):
            raise RuntimeError(f"{command!r}: {reply!r}")
        return reply

    def ram(self):
        return bytes.fromhex(self.say("peek 0000 2048").split(" ")[3])

    def cycles(self, n, pads):
        """Runs n cycles; true when the frame count has moved on."""
        part = self.say(f"step_cycles {n} {pads[0]:02x} {pads[1]:02x}").split(" ")
        frames, self.line, self.dot = int(part[3]), int(part[5]), int(part[6])
        moved, self.frames = frames != self.frames, frames
        return moved

    def whole(self, pads):
        """Runs to the end of the frame in blocks: RAM there."""
        self.frames = int(self.say(f"step_n 1 {pads[0]:02x} {pads[1]:02x}").split(" ")[3])
        return self.ram()

    def settle(self):
        """Reads where the console is, after steps that didn't say so."""
        place = self.say("ppu").split(" ")
        self.line, self.dot, self.frames = int(place[2]), int(place[3]), int(place[4])

    def frame(self, pads, after=None):
        """Runs to the end of the frame: RAM one cycle before it, and at it. With `after`, the
        cycle that contains dot 0 of line 241 and those after it have that input already."""
        left = ((241 - self.line) % self.lines) * 341 + 1 - self.dot
        if left <= 0:
            left += self.lines * 341
        if self.cycles(max(1, int((left - 1) / self.dots) - 1), pads):
            raise RuntimeError("the frame ended early")
        before = self.ram()
        while not self.cycles(1, after if after and (self.line == 241 or self.dot >= 339) else pads):
            before = self.ram()
        return before, self.ram()

    def frame_with_reset(self, pads, late, half):
        if late:
            rt._frame_with_late_reset(self.proc, pads[0], pads[1], self.region, half=half)
        else:
            self.say("reset")
        self.settle()
        ram = self.ram()
        return ram, ram


def _cut(ram):
    return ram[:0x100] + ram[0x200:]


def judge(before, end, want):
    if end == want:
        return "equal"
    if before == want:
        return "earlier"
    return "stack" if _cut(want) in (_cut(end), _cut(before)) else "differ"


class Player:
    """Plays a run's frames in order. `state` is a file for the state that a frame is played again from."""

    def __init__(self, machine, frames, run, n, state):
        self.machine, self.frames, self.run, self.n, self.state = machine, frames, run, n, state
        self.saved = None               # the frame that comes first after the saved state

    def pads(self, f):
        fr = rt._pad_input_for_frame(self.frames, f, 0)
        return fr.pad0, fr.pad1

    def slowly(self, f):
        after = self.pads(f + 1) if self.run.get("early_input") and f + 1 < self.n else None
        return self.machine.frame(self.pads(f), after)

    def after_reset(self, f, late):
        self.saved = None
        return self.machine.frame_with_reset(self.pads(f), late, self.run.get("reset_half"))

    def quickly(self, f, want):
        if self.saved is None or f - self.saved >= 64:
            self.machine.say("save " + self.state)
            self.saved = f
        end = self.machine.whole(self.pads(f))
        if _cut(end) == _cut(want):
            return end, end
        self.machine.say("load " + self.state)
        for g in range(self.saved, f):
            self.machine.whole(self.pads(g))
        self.machine.settle()
        self.saved = None               # the next one may be such a frame too
        return self.slowly(f)


def play(task):
    ratnes, run, base = task
    begun = time.monotonic()
    path = lambda p: p if os.path.isabs(p) else os.path.join(base, p)
    pad = common.read_pad_file(path(run["pad"]))[0]
    want = common.read_ramtrace(path(run["trace"]))[0]
    n = min(len(want) // common.RAM_SIZE, run.get("frames") or len(pad.frames))
    whole, late = rt._reset_plan(
        pad.frames, n, 0, rt._resolve_reset_point(run.get("reset_point", "auto"), pad))
    options = []
    for key, option in (("get_first", "--power-on-get-first"), ("dot_offset", "--power-on-dot-offset")):
        if run.get(key) is not None:
            options += [option, str(run[key])]
    count = {"equal": 0, "earlier": 0, "stack": 0, "differ": 0}
    ranges = []
    with tempfile.TemporaryDirectory() as scratch:
        rom = os.path.join(scratch, "game.nes")
        with open(rom, "wb") as f:
            f.write(common.load_rom_spec(run["rom"])[0])
        if run.get("alignment") is not None:
            # The alignment has no option of its own: a movie's header says where the clocks stand.
            header = os.path.join(scratch, "start.rnm")
            with open(header, "w", encoding="utf-8") as f:
                f.write(rt._make_rnm_power_on(
                    run.get("region", "ntsc"), "fill", 0, run["alignment"], 0xEE, 0xFF,
                    run.get("get_first"), run.get("dot_offset")))
            options = ["--movie", header, "--force"]
        for key, option in (("reset_dot_offset", "--reset-dot-offset"),
                            ("unexpected_dmc_reload", "--power-on-unexpected-dmc-reload")):
            if run.get(key) is not None:
                options += [option, str(run[key])]
        machine = Machine(ratnes, rom, run.get("region", "ntsc"), options)
        player = Player(machine, pad.frames, run, n, os.path.join(scratch, "last.state"))
        slow = run.get("slow") or run.get("early_input")
        try:
            for f in range(n):
                theirs = want[f * common.RAM_SIZE:(f + 1) * common.RAM_SIZE]
                if f in late or f in whole:
                    before, end = player.after_reset(f, f in late)
                elif slow:
                    before, end = player.slowly(f)
                else:
                    before, end = player.quickly(f, theirs)
                verdict = judge(before, end, theirs)
                count[verdict] += 1
                if verdict == "differ":
                    if ranges and ranges[-1][1] == f - 1:
                        ranges[-1][1] = f
                    else:
                        ranges.append([f, f])
        finally:
            machine.proc.kill()
            machine.proc.wait()
    return {"id": run["id"], "frames": n, **count, "ranges": ranges[:200], "ranges_total": len(ranges),
            "resets": sorted(whole | late), "seconds": round(time.monotonic() - begun, 1)}


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--ratnes", required=True)
    p.add_argument("--plan", required=True)
    p.add_argument("--jobs", type=int, default=2)
    p.add_argument("--slow", action="store_true", help="every frame cycle by cycle at its end")
    a = p.parse_args()
    with open(a.plan, encoding="utf-8") as f:
        plan = json.load(f)
    base = os.path.dirname(os.path.abspath(a.plan))
    bad = 0
    with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
        waiting = {pool.submit(play, (a.ratnes, {**run, "slow": a.slow}, base)): run["id"] for run in plan}
        for done in concurrent.futures.as_completed(waiting):
            try:
                line = done.result()
            except Exception as exc:  # one run's failure must not hide the others
                line, bad = {"id": waiting[done], "error": str(exc)[:300]}, 1
            print(json.dumps(line), flush=True)
    return bad


if __name__ == "__main__":
    sys.exit(main())
