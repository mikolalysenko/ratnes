"""The ROM with the tests of the PPU: ppu.s, cases_ppu.py and ppu_expected.txt.

    ppu.py rom OUT.nes [--group NAME]...
    ppu.py chips FOLDER [--jobs N] [--all] [--group NAME]...   the answers of the two simulated chips, from the start on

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
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build
import cases_ppu
import hunt

EXPECTED = os.path.join(HERE, "ppu_expected.txt")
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

    def source(self):
        return open(os.path.join(HERE, "ppu.s")).read() + waits()

    def asked(self, case, code):
        want = self.expected(case, code)[1] if self.expected else bytes(PLACES * case.count)
        parts = [want[i : i + case.count] for i in range(0, len(want), case.count)]
        same = len(set(parts)) == 1
        return 2 * (not same) + 16 * case.start, 0, parts[0] if same else b"".join(parts)

    def data(self):
        return [memory()]

    def runner(self, banks, single, start=0):
        return super().runner(banks + 1, single, start)


def all_cases(groups=None):
    found = list(cases_ppu.cases())
    assert len({c.key for c in found}) == len(found), "two tests have one name"
    return [c for c in found if not groups or c.group in groups]


def launch_states(folder, jobs):
    """The files with the state at `launch`, for each place and start."""
    rom = Rom(all_cases()[:1], None)
    first = memory()
    images = [first + rom.runner(1, 0x80, start)[0] for start in range(STARTS)]
    # What the runner shows at the end doesn't matter here, nor do the names of the groups.
    until = rom.names["launch"] + 13 - 0xC000 + build.BANK
    mark = "%08x" % zlib.crc32(b"".join(i[: build.BANK] + i[build.BANK + 0x3000 : until] for i in images))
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


def finish(one):
    path, process = one
    out = process.communicate()[0]
    if process.returncode:
        raise SystemExit("no start for " + path)
    os.rename(path + ".part", path)
    print(os.path.basename(path), out.strip(), flush=True)


def run_chips(folder, cases, jobs, most=200000):
    """{key: four answers, or a text that says why not}"""
    states = launch_states(folder, jobs)
    rom = Rom(cases, None)
    answers = {c.key: [None] * PLACES for c in cases}
    with tempfile.TemporaryDirectory() as made:
        lists = []
        for start in range(STARTS):
            some = [c for c in cases if c.start == start]
            for n in range(0, len(some), 8):
                paths = []
                for case in some[n : n + 8]:
                    path = os.path.join(made, "%d.bin" % cases.index(case))
                    with open(path, "wb") as f:
                        f.write(rom.alone(case, 0)[0])
                    paths.append(path)
                listing = os.path.join(made, "list-%d-%d" % (start, n))
                with open(listing, "w") as f:
                    f.write("\n".join(paths) + "\n")
                lists.append((start, listing))
        todo = [(place, start, listing) for start, listing in lists for place in range(PLACES)]
        running = []

        def take(one):
            place, process = one
            for line in process.communicate()[0].splitlines():
                path, cycles, left, rings = line.split()
                case = cases[int(os.path.basename(path)[:-4])]
                bad = "it never ends" if int(cycles) < 0 else "a node never settled" if int(rings) else None
                answers[case.key][place] = bad or bytes.fromhex(left)[: case.count]

        for place, start, listing in todo:
            if len(running) >= jobs:
                take(running.pop(0))
            running.append((place, subprocess.Popen(
                [os.path.join(folder, "chips"), "tests", states[place, start], listing, "%x" % rom.names["done"], str(most)],
                stdout=subprocess.PIPE, text=True)))
        for one in running:
            take(one)
    return answers


def read_expected():
    table = {}
    if os.path.exists(EXPECTED):
        for line in open(EXPECTED):
            if line.strip() and line[0] != "#":
                key, check, want = line.rstrip("\n").split("|")
                table[key] = (check, 0, b"".join(bytes.fromhex(w) for w in want.split(" ")))
    return table


def fill(folder, jobs, everything, groups):
    cases, table = all_cases(), read_expected()
    rom = Rom(cases, None)
    checks = {c.key: "%d%s" % (c.start, build.checksum(rom.code(c, build.TESTS), build.TESTS)) for c in cases}
    wanted = [c for c in cases if everything or c.group in groups or table.get(c.key, ("",))[0] != checks[c.key]]
    found = run_chips(folder, wanted, jobs) if wanted else {}
    lines, failed = ["# What each test must leave behind: its name, a checksum of its code, its bytes in each of the four places."], []
    for case in cases:
        got = found.get(case.key)
        if got is None:
            row = table[case.key][2]
            got = [row[i : i + case.count] for i in range(0, len(row), case.count)]
        if any(not isinstance(g, bytes) for g in got):
            failed.append("%s: %s" % (case.key, got))
            continue
        lines.append("%s|%s|%s" % (case.key, checks[case.key], " ".join(g.hex().upper() for g in got)))
    with open(EXPECTED, "w") as f:
        f.write("\n".join(lines) + "\n")
    if failed:
        raise SystemExit("\n".join(failed + ["%d faults" % len(failed)]))
    print("%d tests, %d of them run on the chips now" % (len(cases), len(wanted)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="what", required=True)
    p = sub.add_parser("rom")
    p.add_argument("out")
    p.add_argument("--group", action="append")
    p = sub.add_parser("chips")
    p.add_argument("folder")
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--all", action="store_true")
    p.add_argument("--group", action="append", default=[])
    args = parser.parse_args()
    if args.what == "chips":
        return fill(args.folder, args.jobs, args.all, args.group)
    cases = all_cases(args.group)
    image = Rom(cases, build.look_up(read_expected())).image()
    with open(args.out, "wb") as f:
        f.write(image)
    print("%s: %d tests, %d KiB" % (args.out, len(cases), len(image) >> 10))


if __name__ == "__main__":
    main()
