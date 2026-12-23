#!/usr/bin/env python3
"""Measure on Breaknes when the CPU's accesses to the PPU's registers count.

Breaknes (https://github.com/emu-russia/breaknes) simulates the NES's chips from their gates. This
builds its core without the window, runs small programs of our own on it in the four positions that
the clocks of an NTSC console can take, and prints what the CPU got and when a write arrived:

    measure.py BREAKNES OUT tables                        limits, writes, and rendering switched off
    measure.py BREAKNES OUT screens ROM...                what test programs print, in each position
    measure.py BREAKNES OUT accuracycoin ROM ASM          AccuracyCoin's results (about an hour each)
    measure.py BREAKNES OUT stress ROM ASM                the bytes behind its "$2004 Stress Test"

BREAKNES is a checkout, which is only read; everything goes to OUT (some 300 MB, most of it tables
that Breaknes keeps between runs). `--positions 1,3` picks positions by the master clock at which the
first dot begins, `--jobs` says how many runs go at once and `--limit` how many seconds each may take.
Test programs aren't part of this repository. docs/compare-breaknes.md has the results.

Times are in master clocks from the start of the CPU's cycle, as in docs/pinning.md ("The CPU's cycle
among the dots").
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import sys
import threading
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
FRAME = 714736  # steps in a frame without a picture: 341 * 262 dots of 8 steps

# The PPU's reset length, in steps, that puts the first dot of a CPU cycle at each master clock. The
# PPU's divider starts when its reset ends, the CPU's runs on: 8 steps more are a dot more.
RESETS = {1: 70, 2: 64, 3: 66, 4: 68}


def cycle_step(cycle: int) -> int:
    """The step at which the program's CPU cycle of this number begins (as M2 and PHI2 fall)."""
    return 24 * cycle + 276


def instant(step: int) -> float:
    """A step of the CPU's cycle as a time: M2 falls at 10, and PHI2 rises at 4."""
    return (step - 4) / 2


def dot_clock(step: int) -> int:
    """The step at which a dot begins as the master clock that numbers it. Dots begin at odd steps."""
    assert step % 2 == 1, step
    return (step - 3) // 2


# --- The programs ------------------------------------------------------------------------------


class Program:
    """A 6502 program of known length: `cycles` is how many CPU cycles have gone by so far."""

    def __init__(self) -> None:
        self.code = bytearray()
        self.cycles = 0
        self.op(8, 0x78, 0xD8, 0xA2, 0xFF, 0x9A)  # SEI, CLD, LDX #$FF, TXS

    def op(self, cycles: int, *code: int) -> None:
        self.code += bytes(code)
        self.cycles += cycles

    def back_to(self, start: int) -> int:
        """The operand of a branch that comes next. A branch into another page takes a cycle more."""
        end = len(self.code) + 2
        assert end >> 8 == start >> 8, "loop crosses a page"
        return (start - end) & 0xFF

    def load(self, address: int) -> int:
        """LDA from an address: the number of the cycle that reads it."""
        self.op(4, 0xAD, address & 0xFF, address >> 8)
        return self.cycles - 1

    def write(self, address: int, value: int) -> int:
        """LDA #value and STA: the number of the cycle that writes."""
        self.op(6, 0xA9, value, 0x8D, address & 0xFF, address >> 8)
        return self.cycles - 1

    def until(self, cycle: int) -> None:
        """Waits so that the next instruction begins at this cycle. Uses X and Y."""
        left = cycle - self.cycles
        while left > 1400:
            turns = min(255, (left - 20) // 1256)
            self.op(2, 0xA0, turns)  # LDY #turns
            outer = len(self.code)
            self.op(0, 0xA2, 250)  # LDX #250
            inner = len(self.code)
            self.op(0, 0xCA)  # DEX
            self.op(0, 0xD0, self.back_to(inner))
            self.op(0, 0x88)  # DEY
            self.op(turns * 1256 - 1, 0xD0, self.back_to(outer))
            left = cycle - self.cycles
        while left >= 14:
            turns = min(255, (left - 3) // 5)
            self.op(2, 0xA2, turns)
            inner = len(self.code)
            self.op(0, 0xCA)
            self.op(turns * 5 - 1, 0xD0, self.back_to(inner))
            left = cycle - self.cycles
        if left % 2:
            self.op(3, 0x24, 0x00)  # BIT $00
        while self.cycles < cycle:
            self.op(2, 0xEA)
        assert self.cycles == cycle, (self.cycles, cycle)

    def keep(self) -> None:
        """STA $10, and a loop without end."""
        self.op(3, 0x85, 0x10)
        here = 0x8000 + len(self.code)
        self.op(3, 0x4C, here & 0xFF, here >> 8)

    def image(self) -> bytes:
        """An NROM image. Every tile of the first pattern table is solid; the NMI's handler returns."""
        prg = bytearray([0xEA]) * 0x8000
        prg[: len(self.code)] = self.code
        prg[0x6000:0x6100] = SPRITES
        prg[0x7000] = 0x40
        prg[0x7FFA:] = bytes([0x00, 0xF0, 0x00, 0x80, 0x00, 0xF0])
        return b"NES\x1a" + bytes([2, 1]) + bytes(10) + bytes(prg) + bytes([0xFF] * 0x1000) + bytes(0x1000)


# Sprite n is at line $51 with tile $10 + n, attributes $E0 | n & 3 and x = $A0 + n.
SPRITES = bytes(b for n in range(64) for b in (0x50, 0x10 + n, 0xE0 | n & 3, (0xA0 + n) & 0xFF))
AFTER_RESET = 30308  # a cycle past the first pre-render line, where the PPU's registers wake up
PICTURE_ON = AFTER_RESET + 27300  # in the second vertical blank


def picture(own_sprites: bool = False) -> Program:
    """A picture of solid tiles from the third frame on. OAM keeps its zeros from power-on, which are
    64 sprites in the picture's top left corner, or gets `SPRITES`."""
    p = Program()
    p.until(AFTER_RESET)
    if own_sprites:
        p.write(0x2003, 0)
        p.op(2, 0xA2, 0)  # LDX #0
        loop = len(p.code)
        p.op(0, 0xBD, 0x00, 0xE0, 0x8D, 0x04, 0x20, 0xE8)  # LDA $E000,X; STA $2004; INX
        p.op(256 * 13 - 1, 0xD0, p.back_to(loop))
    p.until(PICTURE_ON)
    p.write(0x2006, 0x3F)
    p.write(0x2006, 0x00)
    for colour in (0x0F, 0x11, 0x21, 0x31):
        p.write(0x2007, colour)
    p.write(0x2000, 0)
    p.write(0x2006, 0)
    p.write(0x2006, 0)
    p.load(0x2002)
    p.write(0x2005, 0)
    p.write(0x2005, 0)
    p.write(0x2003, 0)
    p.write(0x2001, 0x1E)
    return p


def reads_at(p: Program, address: int, cycle: int) -> Tuple[bytes, int]:
    """The program, going on to read the address in this cycle and to keep the byte at $10."""
    p.until(cycle - 3)
    assert p.load(address) == cycle
    p.keep()
    return p.image(), cycle


# --- Running them ------------------------------------------------------------------------------


class Breaknes:
    def __init__(self, checkout: str, out: str, jobs: int, limit: float):
        self.checkout, self.out = os.path.abspath(checkout), os.path.abspath(out)
        self.jobs, self.limit = jobs, limit

    def build(self) -> None:
        os.makedirs(self.out, exist_ok=True)
        subprocess.run(["make", "-s", "-C", HERE, f"-j{self.jobs}", f"BREAKNES={self.checkout}", f"OUT={self.out}"], check=True)

    def store(self, name: str, image: bytes) -> str:
        path = os.path.join(self.out, name)
        with open(path, "wb") as f:
            f.write(image)
        return path

    def run(self, rom: str, *args: object, driver: str = "driver",
            stop: Callable[[List[str]], bool] = lambda fields: False) -> List[List[str]]:
        """The driver's lines, split at the commas. Ends when `stop` says so of one of them."""
        # Breaknes leaves its tables in the current folder.
        command = [os.path.join(self.out, driver), rom, "--db", os.path.join(self.checkout, "Nescartdb")]
        lines = []
        with subprocess.Popen(command + [str(a) for a in args], cwd=self.out, stdout=subprocess.PIPE, text=True) as p:
            late = threading.Event()
            timer = threading.Timer(self.limit, lambda: (late.set(), p.kill()))
            timer.start()
            try:
                for line in p.stdout:
                    lines.append(line.rstrip("\n").split(","))
                    if stop(lines[-1]):
                        p.kill()
                        return lines
            finally:
                timer.cancel()
        if late.is_set():
            print(f"{os.path.basename(rom)} {args}: stopped after {self.limit:.0f} s", file=sys.stderr)
        elif p.returncode:
            raise RuntimeError(f"driver ended with {p.returncode}: {command}")
        return lines

    def map(self, work: Callable, jobs: Iterable) -> List:
        with ThreadPoolExecutor(self.jobs) as pool:
            return list(pool.map(work, jobs))


class Trace:
    """One run's steps around an access, counted from the start of the cycle it happens in."""

    def __init__(self, rows: List[Dict[str, str]], start: int, ram: bytes):
        self.rows, self.start, self.ram = rows, start, ram

    def __call__(self, step: int, column: str) -> str:
        return self.rows[step + self.start - int(self.rows[0]["step"])][column]

    def changes(self, column: str) -> List[Tuple[int, str, str]]:
        found = []
        for a, b in zip(self.rows, self.rows[1:]):
            if a[column] != b[column]:
                found.append((int(b["step"]) - self.start, a[column], b[column]))
        return found

    def dots(self) -> List[Tuple[int, int, int]]:
        """(step, line, dot) for each dot that begins."""
        return [(s, int(self(s, "V")), int(self(s, "H"))) for s, _, now in self.changes("PCLK") if now == "1"]

    def position(self) -> int:
        return dot_clock(self.dots()[0][0]) % 4 or 4


def traces(lines: List[List[str]], cycle: int) -> Dict[int, Trace]:
    """By reset length."""
    header: List[str] = []
    rows: Dict[int, List[Dict[str, str]]] = {}
    ram = {}
    for f in lines:
        if f[0] == "trace" and f[1] == "D":
            header = f
        elif f[0] == "trace":
            rows.setdefault(int(f[1]), []).append(dict(zip(header, f)))
        elif f[0] == "ram":
            ram[int(f[1])] = bytes.fromhex(f[3])
    return {reset: Trace(rows[reset], cycle_step(cycle), ram[reset]) for reset in rows}


def access(breaknes: Breaknes, name: str, image: bytes, cycle: int, address: int, resets: Sequence[int],
           before: int = 60, after: int = 60, driver: str = "driver") -> Dict[int, Trace]:
    start = cycle_step(cycle)
    lines = breaknes.run(breaknes.store(name + ".nes", image), "--sweep", *resets, "--steps", start + after + 60,
                         "--trace", start - before, start + after, driver=driver)
    found = traces(lines, cycle)
    for trace in found.values():
        assert int(trace(11, "addr"), 16) == address, (name, trace(11, "addr"))
    return found


# --- Limits ------------------------------------------------------------------------------------

SWEEP = (64, 112, 2)  # reset lengths: six dots in each position
M2_FALLS = 23  # the last step of a cycle with M2 high

# name, program, the cycle that reads, the event's line and dot, the flag, its value once the event has come
FLAGS = (
    ("vertical blank set", Program, 27385, (241, 1), 0x80, True),
    ("vertical blank cleared", picture, 89220, (261, 1), 0x80, False),
    ("sprite 0 hit cleared", picture, 89220, (261, 1), 0x40, False),
    ("sprite overflow cleared", picture, 89220, (261, 1), 0x20, False),
    ("sprite 0 hit set, mid-dot", picture, 59667, (1, 2), 0x40, True),
    ("sprite overflow set", picture, 59596, (0, 131), 0x20, True),
)
Cutoffs = Dict[int, Tuple[int, int]]  # position: the last dot that counted, the first that didn't
Read = Tuple[str, Cutoffs, Optional[Cutoffs]]  # event, what the CPU got, what the bus held as M2 fell


def cutoffs(seen: Iterable[Tuple[int, int, bool]]) -> Cutoffs:
    """From (position, clock at which the event's dot began, whether the CPU saw it)."""
    found = {}
    seen = list(seen)
    for position in RESETS:
        yes = [clock for at, clock, ok in seen if at == position and ok]
        no = [clock for at, clock, ok in seen if at == position and not ok]
        assert yes and no and max(yes) < min(no), (position, yes, no)
        found[position] = (max(yes), min(no))
    return found


def last_clock(found: Cutoffs) -> int:
    """The last master clock at which a dot still counts, which the four positions have in common."""
    last = max(yes for yes, _ in found.values())
    assert sorted(found) == sorted(RESETS) and last + 1 == min(no for _, no in found.values()), found
    return last


def flag_reads(breaknes: Breaknes) -> List[Read]:
    def work(key):
        image, cycle = reads_at(key[0](), 0x2002, key[1])
        return key, access(breaknes, f"read-2002-{cycle}", image, cycle, 0x2002, SWEEP)

    runs = dict(breaknes.map(work, dict.fromkeys((start, cycle) for _, start, cycle, *_ in FLAGS)))
    rows = []
    for name, start, cycle, dot, flag, value in FLAGS:
        got, held = [], []
        for trace in runs[start, cycle].values():
            for step, *place in trace.dots():
                if tuple(place) == dot:
                    where = trace.position(), dot_clock(step)
                    got.append((*where, bool(trace.ram[0x10] & flag) == value))
                    held.append((*where, bool(int(trace(M2_FALLS, "bus"), 16) & flag) == value))
        rows.append((name, cutoffs(got), cutoffs(held)))
    # A read clears the flag, and one that comes too early to see it can still keep it from being set.
    name, start, cycle, dot, *_ = FLAGS[0]
    kept = [(trace.position(), dot_clock(step), trace.rows[-1]["vblank"] == "0")
            for trace in runs[start, cycle].values() for step, *place in trace.dots() if tuple(place) == dot]
    rows.insert(1, ("vertical blank gone after the read", cutoffs(kept), None))
    return rows


def oam_reads(breaknes: Breaknes) -> Read:
    """A read of $2004 while the sprites of the next line are fetched: the dot whose byte the CPU got,
    which is the one that the OAM buffer holds at the end of that dot. Of each sprite's eight dots two
    have a byte of their own, the tile and the attributes."""
    image, cycle = reads_at(picture(own_sprites=True), 0x2004, 68960)
    found: List[Dict[int, set]] = [{}, {}]
    for trace in access(breaknes, "read-2004", image, cycle, 0x2004, SWEEP).values():
        dots = [step for step, *_ in trace.dots() if step + 7 <= 60]
        for clocks, byte in zip(found, (trace.ram[0x10], int(trace(M2_FALLS, "bus"), 16))):
            of_byte = [step for step in dots if int(trace(step + 7, "oam_buffer"), 16) == byte]
            if len(of_byte) == 1:
                clocks.setdefault(trace.position(), set()).add(dot_clock(of_byte[0]))
    got, held = ({at: (clock, clock + 4) for at, (clock,) in clocks.items()} for clocks in found)
    return "byte of OAM for $2004", got, held


def nmi_falls(breaknes: Breaknes) -> Cutoffs:
    """The NMI in a run of NOPs. The vector is fetched seven cycles after the first cycle of the last
    NOP. If the line falls too late for that cycle, one more NOP runs, and the vector comes two
    cycles later: that jump gives the cutoff."""
    p = Program()
    p.until(AFTER_RESET)
    p.load(0x2002)
    p.write(0x2000, 0x80)
    p.until(56618)
    for _ in range(1200):
        p.op(2, 0xEA)
    p.keep()
    base = 57163  # a cycle just before the vertical blank
    start = cycle_step(base)
    lines = breaknes.run(breaknes.store("nmi.nes", p.image()), "--sweep", 64, 112, 2, "--steps", start + 600,
                         "--trace", start, start + 560)
    seen = []
    for trace in traces(lines, base).values():
        fall = next(step for step, _, now in trace.changes("nmi") if now == "0")
        vector = next(step for step, _, now in trace.changes("addr") if now == "FFFA") // 24
        seen.append((trace.position(), fall, vector))
    first, *later = sorted({vector for _, _, vector in seen})
    assert later == [first + 2], (first, later)
    sample = 24 * (first - 7)
    return cutoffs((at, dot_clock(fall - sample), vector == first) for at, fall, vector in seen)


# --- Writes ------------------------------------------------------------------------------------

# register, value, what shows it: the column, and what to call it
WRITES = (
    (0x2003, (("oam_addr", "OAM address"),)),
    (0x2005, (("th", "t, coarse x"), ("fh", "fine x"))),
    (0x2006, (("tv", "t, coarse y"), ("v", "v"))),
    (0x2000, (("ctrl0", "register"), ("nt", "t, screen page"))),
    (0x2001, (("ctrl1", "register"), ("raw", "colour at the pin"), ("black", "BLACK"), ("blank", "BLNK"))),
)


def write_program() -> Tuple[bytes, Dict[int, int]]:
    """Writes to each register with the picture off, over zeros, and the cycle of each."""
    p = Program()
    p.until(AFTER_RESET)
    p.load(0x2002)
    p.write(0x2003, 0)
    p.write(0x2005, 0)
    p.write(0x2005, 0)
    at = {0x2003: p.write(0x2003, 0xFF), 0x2005: p.write(0x2005, 0xFF)}
    p.load(0x2002)
    p.write(0x2006, 0)
    at[0x2006] = p.write(0x2006, 0xFF)
    at[0x2000] = p.write(0x2000, 0x7F)
    at[0x2001] = p.write(0x2001, 0xFF)
    p.keep()
    return p.image(), at


def write_in_picture() -> Tuple[bytes, int]:
    """The second write to $2006 while the next line's sprites are fetched, where v stands still."""
    p = picture()
    p.until(68949)
    p.write(0x2006, 0)
    cycle = p.write(0x2006, 0xFF)
    p.keep()
    return p.image(), cycle


def after_the_fall(breaknes: Breaknes) -> List[Read]:
    """What waits for M2's fall, by the last dot that begins too early for it: rendering switched on
    around dot 340 of a pre-render line, which an odd frame leaves out if it renders, and the copy of
    t to v, which comes in the middle of a dot."""
    p = Program()
    p.until(AFTER_RESET)
    p.load(0x2002)
    p.until(59547)
    cycle = p.write(0x2001, 0x08)
    p.keep()
    missing = []
    for trace in access(breaknes, "write-2001-dot-340", p.image(), cycle, 0x2001, SWEEP, 60, 90).values():
        dots = [(place, step) for step, *place in trace.dots()]
        for place, step in dots:
            if place == [261, 339]:
                missing.append((trace.position(), dot_clock(step + 8), [261, 340] in [place for place, _ in dots]))
    copied = {}
    for trace in access(breaknes, "write-2006-picture", *write_in_picture(), 0x2006, (64, 70, 2), 2, 46).values():
        (step, *_), = trace.changes("v")
        clock = dot_clock(max(begin for begin, *_ in trace.dots() if begin <= step))
        copied[trace.position()] = (clock - 4, clock)
    return [("$2001, for the odd frame's missing dot", cutoffs(missing), None), ("$2006, the copy to v", copied, None)]


def writes(breaknes: Breaknes, driver: str) -> List[Tuple[str, Dict[int, str]]]:
    image, at = write_program()
    jobs = [(f"write-{register:04X}-{driver}", image, at[register], register, columns) for register, columns in WRITES]
    jobs.append((f"write-2006-picture-{driver}", *write_in_picture(), 0x2006, (("v", "v, in the picture"),)))
    rows = []
    for (*_, register, columns), found in zip(jobs, breaknes.map(
            lambda job: access(breaknes, *job[:4], (64, 70, 2), 2, 46, driver), jobs)):
        for column, name in columns:
            cells = {trace.position(): ", ".join(f"{instant(step):g} {new}" for step, _, new in trace.changes(column))
                     for trace in found.values()}
            rows.append((f"${register:04X} {name}", cells))
    return rows


# --- Rendering switched off --------------------------------------------------------------------


def switch_offs(breaknes: Breaknes) -> List[List[str]]:
    """The picture off and on every 15 CPU cycles, 45 dots, for a frame and a half."""
    def program(control: bool) -> bytes:
        p = picture(own_sprites=True)
        p.until(PICTURE_ON + 1800)
        p.op(4, 0xA2, 0x00, 0xA0, 0x08)  # LDX #0, LDY #8
        loop = len(p.code)
        p.write(0x2001, 0)
        p.write(0x2001, 0x1E)
        p.op(0, 0xCA)
        p.op(0, 0xD0, p.back_to(loop))
        p.op(0, 0x88)
        p.op(0, 0xD0, p.back_to(loop))
        if control:  # the comparison must notice one byte
            p.write(0x2001, 0)
            p.write(0x2003, 0x21)
            p.write(0x2004, 0x99)
        p.keep()
        return p.image()

    jobs = [("switch-off", False, reset) for reset in RESETS.values()] + [("switch-off-control", True, 64)]
    lines = breaknes.map(lambda job: breaknes.run(breaknes.store(f"{job[0]}-{job[2]}.nes", program(job[1])),
                                                  "--sweep", job[2], job[2], 2, "--steps", 2300000, "--switch-offs"), jobs)
    return [next(f for f in found if f[0] == "switch-offs") for found in lines]


def print_tables(breaknes: Breaknes) -> None:
    rows: List[Read] = [*flag_reads(breaknes), oam_reads(breaknes), ("NMI goes low", nmi_falls(breaknes), None),
                        *after_the_fall(breaknes)]
    print("Limits: the clock at which the last dot that comes before the access begins / the first that comes\n"
          "after it, the last clock of a dot before it in any position, and the same for the bus as M2 falls")
    print("| Event | " + " | ".join(f"{k}, {k + 4}, {k + 8}" for k in RESETS) + " | Limit | Bus |\n" + "| --- " * 7 + "|")
    for name, got, held in rows:
        print(f"| {name} | " + " | ".join("%d / %d" % got[k] for k in RESETS) + f" | {last_clock(got)} | "
              + (f"{last_clock(held)} |" if held else "|"))
    for driver, title in (("driver", "Writes: when each value arrives"),
                          ("driver-ungated", "Writes without the board's PHI2 gate")):
        print(f"\n{title}\n| Register | " + " | ".join(f"{k}, {k + 4}, {k + 8}" for k in RESETS) + " |\n" + "| --- " * 5 + "|")
        for name, cells in writes(breaknes, driver):
            print(f"| {name} | " + " | ".join(cells[k] for k in RESETS) + " |")
    print("\nRendering switched off: reset length, switch-offs in the picture, dots hit with a row of OAM\n"
          "open, dots hit with none, first step with a change of OAM (-1: none; the last run writes a byte)")
    for fields in switch_offs(breaknes):
        print("  " + ", ".join(fields[1:]))


# --- Test programs -----------------------------------------------------------------------------


def text_of(page: bytes) -> List[str]:
    """The screen page of a program whose tiles have their characters' ASCII codes."""
    rows = ("".join(chr(b) if 32 < b < 127 else " " for b in page[i:i + 32]).strip() for i in range(0, 960, 32))
    return [row for row in rows if row]


def print_screens(breaknes: Breaknes, roms: List[str], positions: List[int]) -> None:
    def work(job):
        rom, position = job
        with open(rom, "rb") as f:
            image = bytearray(f.read())
        if image[5] == 0:  # Breaknes's NROM board has no CHR RAM. The tiles stay blank: only their numbers count here.
            image[5] = 1
            image += bytes(0x2000)
        name = os.path.splitext(os.path.basename(rom))[0]
        text: List[str] = []

        def ended(fields: List[str]) -> bool:
            if fields[0] != "screen":
                return False
            text[:] = text_of(bytes.fromhex(fields[3]))
            return any(word in " ".join(text).upper() for word in ("PASSED", "FAILED"))

        breaknes.run(breaknes.store(f"{name}-{position}.nes", bytes(image)), "--sweep", RESETS[position], RESETS[position], 2,
                     "--steps", 900 * FRAME, "--every", 10 * FRAME, stop=ended)
        print(f"== {name}, position {position}\n" + "\n".join("  " + row for row in text), flush=True)

    breaknes.map(work, [(rom, position) for rom in roms for position in positions])


MENU = 40 * FRAME  # AccuracyCoin shows its menu by then, and Start runs every test


def coin():
    """The module of the test suite that knows AccuracyCoin's source and its results."""
    sys.dont_write_bytecode = True
    sys.path.insert(0, os.path.join(HERE, os.pardir, os.pardir, os.pardir, "tests"))
    import accuracycoin_matrix
    return accuracycoin_matrix


def run_coin(breaknes: Breaknes, rom: str, position: int, skipped: Iterable[Dict],
             ended: Callable[[bytes], bool]) -> Tuple[bytes, bool]:
    """The console's RAM when `ended` says so of it, or as it was when the time was up. The program
    leaves out a test whose result is $FF before it starts."""
    ram = b""

    def stop(fields: List[str]) -> bool:
        nonlocal ram
        if fields[0] == "ram":
            ram = bytes.fromhex(fields[3])
        return fields[0] == "ram" and int(fields[2]) > MENU + 20 * FRAME and ended(ram)

    pokes = [arg for t in skipped for arg in ("--poke", MENU - FRAME, t["addr"], 0xFF)]
    breaknes.run(rom, "--sweep", RESETS[position], RESETS[position], 2, "--steps", 4600 * FRAME, "--every", 5 * FRAME,
                 "--start", MENU, MENU + 6 * FRAME, *pokes, stop=stop)
    return ram, ended(ram)


def print_coin(breaknes: Breaknes, rom: str, asm: str, positions: List[int], skip: List[str]) -> None:
    matrix = coin()
    tests = matrix.parse_tests(asm)
    skipped = [t for t in tests if t["name"] in skip]
    assert len(skipped) == len(skip), [t["name"] for t in tests]

    def work(position: int) -> Dict[str, str]:
        # RunningAllTests is 0 again, and the results screen has counted every test.
        ram, ended = run_coin(breaknes, rom, position, skipped, lambda ram: ram[0x35] == 0 and ram[0x37] == len(tests))
        with open(os.path.join(breaknes.out, f"accuracycoin-{position}.ram"), "wb") as f:
            f.write(ram)
        found = {}
        for t in tests:
            code = ram[t["addr"]]
            found[t["key"]] = "in progress" if code & 3 == 3 and code != 0xFF else matrix.decode_result(code)
        print(f"position {position}: {'ended' if ended else 'DID NOT END'}, " + ", ".join(
            f"{sum(r.split()[0] == kind for r in found.values())} {kind}" for kind in ("pass", "fail", "skipped", "not-run")), flush=True)
        return found

    results = breaknes.map(work, positions)
    print("| Test | " + " | ".join(f"{k}, {k + 4}, {k + 8}" for k in positions) + " |\n" + "| --- " * (len(positions) + 1) + "|")
    for t in tests:
        row = [found[t["key"]] for found in results]
        if any(r != "pass" for r in row):
            print(f"| {t['key']} | " + " | ".join(row) + " |")


def answer_key(asm: str, number: int) -> List[int]:
    with open(asm, encoding="utf-8", errors="replace") as f:
        lines = iter(f.read().splitlines())
    for line in lines:
        if line.startswith(f"Test_2004_Stress_AnswerKey{number}:"):
            break
    key = []
    for line in lines:
        if not line.strip().startswith(".byte"):
            break
        key += [int(b.strip().lstrip("$"), 16) for b in line.split(".byte")[1].split(",")]
    return key[:341]


def print_stress(breaknes: Breaknes, rom: str, asm: str, positions: List[int]) -> None:
    """Runs "$2004 Stress Test" alone. It reads $2004 at each of a line's 341 dots, one dot a frame,
    and leaves the bytes at $0500."""
    tests = coin().parse_tests(asm)
    result = next(t["addr"] for t in tests if t["name"] == "$2004 Stress Test")
    others = [t for t in tests if t["addr"] != result]

    def work(position: int) -> None:
        ram, ended = run_coin(breaknes, rom, position, others, lambda ram: ram[result] != 0)
        with open(os.path.join(breaknes.out, f"stress-{position}.ram"), "wb") as f:
            f.write(ram)
        code = ram[result]
        lines = [f"== position {position}: " + (coin().decode_result(code) if ended else "DID NOT END")]
        key = answer_key(asm, 2 if code == 1 or code >> 2 == 3 else 1)
        got = ram[0x500:0x500 + len(key)]
        wrong = [dot for dot in range(len(key)) if got[dot] != key[dot]]
        lines.append(f"  {len(wrong)} of {len(key)} bytes aren't the key's (dot: got, wanted):")
        lines += ["    " + "  ".join(f"{dot}: {got[dot]:02X}, {key[dot]:02X}" for dot in wrong[i:i + 8])
                  for i in range(0, len(wrong), 8)]
        for shift in (-1, 1):
            pairs = [(got[dot], key[dot + shift]) for dot in range(len(key)) if 0 <= dot + shift < len(key)]
            lines.append(f"  against the key's byte for the dot {'before' if shift < 0 else 'after'}: "
                         f"{sum(g != w for g, w in pairs)} of {len(pairs)}")
        print("\n".join(lines), flush=True)

    breaknes.map(work, positions)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("checkout", metavar="BREAKNES")
    ap.add_argument("out", metavar="OUT")
    ap.add_argument("--jobs", type=int, default=2)
    ap.add_argument("--limit", type=float, default=7200)
    ap.add_argument("--positions", default="1,2,3,4")
    what = ap.add_subparsers(dest="what", required=True)
    what.add_parser("tables")
    what.add_parser("screens").add_argument("roms", nargs="+", metavar="ROM")
    for name in ("accuracycoin", "stress"):
        sub = what.add_parser(name)
        sub.add_argument("rom", metavar="ROM")
        sub.add_argument("asm", metavar="ASM")
        if name == "accuracycoin":
            sub.add_argument("--skip", action="append", default=[], metavar="TEST")
    args = ap.parse_args()
    positions = [int(k) for k in args.positions.split(",")]
    sys.stdout.reconfigure(line_buffering=True)
    breaknes = Breaknes(args.checkout, args.out, args.jobs, args.limit)
    breaknes.build()
    if args.what == "tables":
        print_tables(breaknes)
    elif args.what == "screens":
        print_screens(breaknes, args.roms, positions)
    elif args.what == "accuracycoin":
        print_coin(breaknes, os.path.abspath(args.rom), args.asm, positions, args.skip)
    else:
        print_stress(breaknes, os.path.abspath(args.rom), args.asm, positions)
    return 0


if __name__ == "__main__":
    sys.exit(main())
