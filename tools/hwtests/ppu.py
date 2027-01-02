"""The two ROMs that need the PPU: `ppu` with cases_ppu.py and ppu_expected.txt, and `bus` with cases_bus.py and
bus_expected.txt. Both have the runner ppu.s.

    ppu.py rom ppu|oam|bus OUT.nes [--group NAME]...
    ppu.py chips ppu|oam|bus FOLDER [--jobs N] [--all] [--group NAME]...   the answers of the two simulated chips

FOLDER holds the simulator: `chips` (chips.c), its netlists, and pos0.state to pos3.state, a console a while after its
start in each of the four places that the CPU's clock can have against the PPU's. None of it is in the repository
(README.md). The states of the console at `launch` are kept there too, and are made again if the runner has changed.
"""
import argparse
import os
import random
import subprocess
import sys
import tempfile
import time
import zlib
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build
import cases_bus
import cases_oam
import cases_ppu
import hunt

MODULES = {"ppu": cases_ppu, "oam": cases_oam, "bus": cases_bus}
STARTS = 3                      # the first dot, two dots earlier, two dots later
PLACES = 4


def memory():
    """What the PPU's memory gets before each test: pattern tables, two nametables, palettes and OAM, 16 KiB with the
    rest. Tile 0 is empty, 1 is full, 2 and 3 have one pixel in a corner; the others are random, a third of them with
    empty rows. The sprites stand in lines that many of them share, and sprite 0 is on the picture."""
    r = random.Random(3)
    tiles = bytearray(r.randrange(256) if r.random() < 0.7 else 0 for _ in range(8192))
    for table in (0, 0x1000):
        tiles[table : table + 64] = bytes(16) + b"\xFF" * 16 + b"\x80" + bytes(15) + bytes(7) + b"\x01" + bytes(8)
    names = bytes(r.randrange(256) for _ in range(2048))
    colours = bytes(r.randrange(64) for _ in range(32))
    lines = [0, 1, 2, 3, 5, 8, 9, 12, 16, 20, 30, 60, 100, 200, 239, 240, 255]
    oam = bytearray()
    for i in range(64):
        oam += bytes([r.choice(lines) if i else 1, r.randrange(256), r.randrange(256), r.randrange(256) if i else 40])
    out = bytearray(b"\xFF" * build.BANK)
    out[:0x2800] = bytes(tiles) + names
    out[0x2800:0x2820] = colours
    out[0x2900:0x2A00] = oam
    return bytes(out)


def waits():
    """The two tables of the search for the dot: ppu.s says what they count."""
    low, high = [0] * 128, [0] * 128
    for node, cycles in hunt.waits()[1].items():
        rest = cycles - (321 if node > 1 else 312)
        low[node], high[node] = rest & 0xFF, rest >> 8
    return ".align 256\nlows: .byte %s\nhighs: .byte %s\n" % (",".join(map(str, low)), ",".join(map(str, high)))


class Rom(build.Rom):
    MOST = 1536                     # four bits for each until the end
    FILL = 0xC003
    TAIL = "rts\n"                  # where a branch from $FFFF goes in cases_bus.py
    WAKE = "again"

    def source(self):
        return Path(HERE, "ppu.s").read_text(encoding="utf-8") + waits()

    def last(self):
        return Path(HERE, "again.s").read_text(encoding="utf-8")

    def asked(self, case, code):
        want = self.expected(case, code)[1] if self.expected else bytes(PLACES * case.count)
        parts = [want[i : i + case.count] for i in range(0, len(want), case.count)]
        same = len(set(parts)) == 1
        return 2 * (not same) + 16 * case.start, 0, parts[0] if same else b"".join(parts)

    def data(self):
        return [memory()]

    def runner(self, banks, single, start=0):
        return super().runner(banks + 1, single, start)


def path_of(which):
    return os.path.join(HERE, which + "_expected.txt")


def all_cases(which, groups=None):
    found = list(MODULES[which].cases())
    assert len({c.key for c in found}) == len(found), "two tests have one name"
    return [c for c in found if not groups or c.group in groups]


def runners(some_case):
    """The ROM's fixed part for each start, where `launch` is, and a checksum of all that comes before a test."""
    rom = Rom([some_case], None)
    first = memory()
    images = [first + rom.runner(1, 0x80, start)[0] for start in range(STARTS)]
    # What the runner shows at the end doesn't matter here, nor do the names of the groups.
    until = rom.names["launch"] + 13 - 0xC000 + build.BANK
    return images, rom, "%08x" % zlib.crc32(b"".join(i[: build.BANK] + i[build.BANK + 0x3000 : until] for i in images))


def launch_states(folder, jobs, some_case):
    """The files with the state at `launch`, for each place and start."""
    images, rom, mark = runners(some_case)
    paths = {(p, s): os.path.join(folder, "launch-%s-%d-%d.state" % (mark, p, s)) for p in range(PLACES) for s in range(STARTS)}
    todo = [k for k, path in paths.items() if not os.path.exists(path)]
    with tempfile.TemporaryDirectory() as made:
        running = []
        for place, start in todo:
            image = os.path.join(made, "%d.bin" % start)
            with open(image, "wb") as f:
                f.write(images[start])
            if len(running) >= jobs:
                finish(running.pop(0))
            path = paths[place, start]
            running.append((path, subprocess.Popen(
                [os.path.join(folder, "chips"), "until", os.path.join(folder, "pos%d.state" % place), image,
                 "%x" % rom.names["launch"], path + ".part"], stdout=subprocess.PIPE, text=True)))
        for one in running:
            finish(one)
    return paths


def made_of(folder):
    """A checksum of the simulator and both netlists: answers of another simulator don't count."""
    total = 0
    for name in ("chips", "cpu.net", "ppu.net"):
        with open(os.path.join(folder, name), "rb") as f:
            total = zlib.crc32(f.read(), total)
    return "%08x" % total


def finish(one):
    path, process = one
    out = process.communicate()[0]
    if process.returncode:
        raise SystemExit("no start for " + path)
    os.rename(path + ".part", path)
    print(os.path.basename(path), out.strip(), flush=True)


def run_chips(folder, cases, jobs, checks, most=200000):
    """{key: four answers, or a text that says why not}. Each answer also goes into a journal in the folder at once, so a run
    that was stopped goes on where it was."""
    states = launch_states(folder, jobs, cases[0])
    rom = Rom(cases, None)
    answers = {c.key: [None] * PLACES for c in cases}
    journal = os.path.join(folder, "journal-%s-%s.txt" % (made_of(folder), runners(cases[0])[2]))
    for line in Path(journal).read_text(encoding="utf-8").splitlines() if os.path.exists(journal) else ():
        key, check, place, left = line.rstrip("\n").split("|")
        if key in answers and checks[key] == check:
            answers[key][int(place)] = bytes.fromhex(left)
    with tempfile.TemporaryDirectory() as made:
        todo = []
        for place, start in [(p, s) for s in range(STARTS) for p in range(PLACES)]:
            some = [c for c in cases if c.start == start and answers[c.key][place] is None]
            for n in range(0, len(some), 8):
                paths = []
                for case in some[n : n + 8]:
                    path = os.path.join(made, "%d.bin" % cases.index(case))
                    if not os.path.exists(path):
                        with open(path, "wb") as f:
                            f.write(rom.alone(case, 0)[0])
                    paths.append(path)
                listing = os.path.join(made, "list-%d-%d-%d" % (place, start, n))
                with open(listing, "w") as f:
                    f.write("\n".join(paths) + "\n")
                todo.append((place, start, listing))
        running = []

        def take():
            """Waits until one of them is done, whichever it is."""
            while all(process.poll() is None for _, process, _ in running):
                time.sleep(0.05)
            place, process, said = running.pop([process.poll() is None for _, process, _ in running].index(False))
            said.seek(0)
            for line in said.read().splitlines():
                path, cycles, left, rings = line.split()
                case = cases[int(os.path.basename(path)[:-4])]
                bad = "it never ends" if int(cycles) < 0 else "a node never settled" if int(rings) else None
                answers[case.key][place] = bad or bytes.fromhex(left)[: case.count]
                if not bad:
                    with open(journal, "a") as f:
                        f.write("%s|%s|%d|%s\n" % (case.key, checks[case.key], place, answers[case.key][place].hex()))

        for place, start, listing in todo:
            if len(running) >= jobs:
                take()
            said = tempfile.TemporaryFile("w+")
            running.append((place, subprocess.Popen(
                [os.path.join(folder, "chips"), "tests", states[place, start], listing, "%x" % rom.names["done"], str(most)],
                stdout=said), said))
        while running:
            take()
    return answers


def read_expected(which):
    table = {}
    if os.path.exists(path_of(which)):
        for line in Path(path_of(which)).read_text(encoding="utf-8").splitlines():
            if line.strip() and line[0] != "#":
                key, check, want = line.rstrip("\n").split("|")
                table[key] = (check, 0, b"".join(bytes.fromhex(w) for w in want.split(" ")))
    return table


# Where consoles are known to do something else than the simulated chips: {test: {place: the place whose answer is right there}}.
# In place 0 a read of `$2002` ends 23 ns after the pulse that raises the vertical blank flag, in the simulation, which has no
# delays, and so the flag is lost, as in place 1. AccuracyCoin's author found one position of the clocks in which that happens a
# dot sooner than in the others, not two ("NMI Suppression": "With a single CPU/PPU clock alignment, this will be off by 1").
# https://github.com/100thCoin/AccuracyCoin
# In place 1 the flag goes, and with it the interrupt, in the master clock in which the CPU looks at the line. The simulated CPU sees it
# gone. But /INT is only pulled down, and rises through a resistor. AccuracyCoin's "NMI at VBlank end" has the last enabling that still
# gives an interrupt and the first that doesn't, and with the simulation's answer it fails in that place.
CONSOLES = {key: {0: 3} for key in (
    "FLAGS/START OF BLANK -3", "BLANK INTERRUPT/LOOK AT THE START -3", "TWO WRITES/$2002 READ, START -3",
    "TWO WRITES/$2002 READ, START +0", "TWO WRITES/$2002, INTERRUPT -3", "TWO WRITES/$2002, INTERRUPT +0")}
CONSOLES["BLANK INTERRUPT/ALLOWED AT THE END -4"] = {1: 0}


def fill(which, folder, jobs, everything, groups):
    cases, table = all_cases(which), read_expected(which)
    # The tests call routines of the runner, so its checksum counts as well as theirs.
    mark = "# The runner's checksum: %s" % runners(cases[0])[2]
    if not everything and os.path.exists(path_of(which)):
        with open(path_of(which)) as f:
            everything = mark not in f.read().split("\n")
    rom = Rom(cases, None)
    checks = {c.key: "%d%s" % (c.start, build.checksum(rom.code(c, build.TESTS), build.TESTS)) for c in cases}
    wanted = [c for c in cases if not c.answers and (
        everything or c.group in groups or table.get(c.key, ("",))[0] != checks[c.key])]
    found = run_chips(folder, wanted, jobs, checks) if wanted else {}
    found.update({c.key: [bytes.fromhex(a) for a in c.answers] for c in cases if c.answers})
    lines, failed = ["# What each test must leave behind: its name, a checksum of its code, its bytes in each of the four places.",
                      mark], []
    for case in cases:
        got = found.get(case.key)
        if got is None:
            row = table[case.key][2]
            got = [row[i : i + case.count] for i in range(0, len(row), case.count)]
        if any(not isinstance(g, bytes) for g in got):
            failed.append("%s: %s" % (case.key, got))
            continue
        if case.key in found:
            got = [got[CONSOLES.get(case.key, {}).get(place, place)] for place in range(PLACES)]
        lines.append("%s|%s|%s" % (case.key, checks[case.key], " ".join(g.hex().upper() for g in got)))
    with open(path_of(which), "w") as f:
        f.write("\n".join(lines) + "\n")
    if failed:
        raise SystemExit("\n".join(failed + ["%d faults" % len(failed)]))
    print("%d tests, %d of them run on the chips now" % (len(cases), len(wanted)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="what", required=True)
    p = sub.add_parser("rom")
    p.add_argument("which", choices=MODULES)
    p.add_argument("out")
    p.add_argument("--group", action="append")
    p = sub.add_parser("chips")
    p.add_argument("which", choices=MODULES)
    p.add_argument("folder")
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--all", action="store_true")
    p.add_argument("--group", action="append", default=[])
    args = parser.parse_args()
    if args.what == "chips":
        return fill(args.which, args.folder, args.jobs, args.all, args.group)
    cases = all_cases(args.which, args.group)
    image = Rom(cases, build.look_up(read_expected(args.which))).image()
    with open(args.out, "wb") as f:
        f.write(image)
    print("%s: %d tests, %d KiB" % (args.out, len(cases), len(image) >> 10))


if __name__ == "__main__":
    main()
