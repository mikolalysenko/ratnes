"""Builds the test ROM, and asks the simulated chip what its tests must leave behind.

    build.py rom OUT.nes [--group NAME]...          the ROM, from the tests and expected.txt
    build.py chip NETLIST [--jobs N] [--all]        fills expected.txt from a run on the chip (chip.c)
    build.py calibrate NETLIST                      measures FLAG_AT again

The ROM is not in this repository, and neither is the netlist: see README.md. Each test starts on a page of its own,
so what it does depends on nothing but its text. expected.txt keeps a checksum of the test's bytes, and `rom` refuses
a test that has changed since the chip ran it.
"""
import argparse
import os
import random
import re
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import asm
import font
import cases_apu
import cases_cpu
import cases_held
import cases_random
import cases_twice
from case import Case

EXPECTED = os.path.join(HERE, "expected.txt")
MODULES = (cases_cpu, cases_apu, cases_twice, cases_held, cases_random)
BANK, TESTS = 0x4000, 0x8000
RECORD = 12
# Cycles from the fetch at `launch` to the moment when $4015 first shows the frame counter's flag, less what
# `done` takes on the way to its look. Measured on the chip with a test that does nothing; `calibrate` repeats it.
FLAG_AT = 29798


class Rom:
    MOST = 3072                     # there is room for 3 * 256 bytes of results
    FILL = 0xC000                   # where the pages of fixed numbers begin
    TAIL = ""                       # for the two bytes before the vectors
    WAKE = "reset"                  # where a console starts

    def __init__(self, cases, expected):
        self.cases, self.expected, self.chip = cases, expected, None
        self.groups = list(dict.fromkeys(c.group for c in cases))
        # The runner counts a group's tests in a byte, and has 16 of those.
        assert len(self.groups) <= 16 and len(cases) <= self.MOST
        assert all(sum(c.group == g for c in cases) < 256 for g in self.groups), "a group of more than 255 tests"
        self.fixed, self.names = self.runner(1, 0)

    def source(self):
        return Path(HERE, "runner.s").read_text(encoding="utf-8")

    def last(self):
        """Code behind everything that a test can depend on."""
        return ""

    def runner(self, banks, single, start=0):
        text = self.source()
        text = text.replace("        .include screen\n", Path(HERE, "screen.s").read_text(encoding="utf-8"))
        names = ["group%d: .byte %s,0" % (i, '"%s"' % g) for i, g in enumerate(self.groups)]
        text += "\n".join(["numbers: .byte " + ",".join(map(str, range(64))), "banks: .byte %d" % banks,
                           "groups: .byte %d" % len(self.groups),
                           "group_at: .word " + ",".join("group%d" % i for i in range(len(self.groups)))] + names)
        text += "\n" + self.last() + "\n.org $FFF0\nsingle: .byte %d,%d\nalone_at: .word 0,0,numbers\n%s.org $FFFA\n.word nmi,%s,irq\n" % (single, start, self.TAIL, self.WAKE)
        code, names = asm.assemble(text, 0xC000)
        assert len(code) == BANK, len(code)
        out, r = bytearray(code), random.Random(2)
        at = names["template"] - 0xC000
        begin = self.FILL - 0xC000
        out[begin:at] = bytes(r.randrange(256) for _ in range(begin, at))
        # The zero page as a table of pointers into RAM and ROM that can be read without harm.
        out[at : at + 256] = bytes(r.choice([*range(2, 4), *range(6, 8), *range(0x80, 0xFF)]) for _ in range(256))
        at = names["font"] - 0xC000
        out[at : at + 768] = font.letters()
        return bytes(out), names

    def code(self, case, at):
        own = set(re.findall(r"^\s*(\w+):", case.code, re.M))     # a test's labels hide the runner's
        names = {k: v for k, v in self.names.items() if k not in own}
        code, _ = asm.assemble(case.code + "\njmp done\n", at, names)
        return code

    def banks(self):
        """[(tests, bytes)]: each bank has a table first, then names and expected bytes, then the tests. None of them
        crosses from one page into another unless it is longer than a page, and then it begins with one. If the next test
        would leave the rest of a page empty, the first of the later ones that fits there goes before it."""
        rest, made = [(c, len(needed(c, self.code(c, TESTS)))) for c in self.cases], []
        while rest:
            take, size, used = [], 2, 0
            while rest:
                gap = place(used, rest[0][1])[0] - used
                turn = next((i for i, (_, n) in enumerate(rest) if gap and place(used, n)[0] == used), 0)
                case, long = rest[turn]
                at, long = place(used, long)
                more = RECORD + len(case.name) + 1 + len(self.asked(case, b"")[2])
                if (size + more + 255) // 256 * 256 + at + long > BANK:
                    break
                take.append((case, at))
                size, used = size + more, at + long
                rest.pop(turn)
            assert take, "a test too long for a bank: " + rest[0][0].name
            made.append(self.bank(take, size))
        return made

    def bank(self, take, size):
        table, texts, codes = bytearray(len(take).to_bytes(2, "little")), bytearray(), bytearray()
        text_at = TESTS + 2 + RECORD * len(take)
        code_at = TESTS + (size + 255) // 256 * 256
        for case, at in take:
            code = self.code(case, code_at + at)
            flags, wait, want = self.asked(case, code)
            table += b"".join(v.to_bytes(2, "little") for v in (code_at + at, text_at + len(texts)))
            table += bytes([case.count, flags]) + wait.to_bytes(2, "little")
            table += bytes([self.groups.index(case.group)])
            table += (text_at + len(texts) + len(want)).to_bytes(2, "little") + b"\0"
            texts += want + case.name.encode("ascii") + b"\0"
            codes = codes.ljust(at, b"\xEA") + needed(case, code)
        out = table + texts
        assert len(out) == size
        return [c for c, _ in take], bytes(out.ljust((size + 255) // 256 * 256, b"\xEA") + codes).ljust(BANK, b"\xEA")

    def asked(self, case, code):
        """What the test's record says of it: its flags, the cycles to the look at the clock, and the expected bytes."""
        cycles, want = self.expected(case, code) if self.expected else (0, bytes(case.count))
        wait = FLAG_AT - cycles if case.timed else 512
        assert wait >= 512, "too long for the clock: " + case.name
        return int(case.timed), wait, want[: case.count]

    def alone(self, case, second):
        """32 KiB for the chip: one test, and junk around it. The second time it is somewhere else, with other junk."""
        long = len(self.code(case, TESTS))
        at = TESTS + (0x100 if not second else 0x1380 if long <= 128 else 0x1500)
        code = self.code(case, at)
        bank = bytearray(random.Random(second).randbytes(BANK))
        bank[at - TESTS : at - TESTS + len(code)] = code
        if not self.chip:
            self.chip = self.runner(1, 0x80)
        fixed = bytearray(self.chip[0])
        there = self.chip[1]["alone_at"] - 0xC000
        own = 0 if case.source == "chip" else len(code)
        fixed[there : there + 4] = at.to_bytes(2, "little") + own.to_bytes(2, "little")
        return bytes(bank) + bytes(fixed), self.chip[1]

    def data(self):
        """Banks that come before the tests."""
        return []

    def image(self):
        """A UNROM board, or a larger one of its kind: 16 KiB at $8000 by a write there, the last 16 KiB at $C000.
        https://www.nesdev.org/wiki/UxROM"""
        banks = self.data() + [b for _, b in self.banks()]
        size = 2
        while size < len(banks) + 1:
            size *= 2
        assert size <= 32, "more than 512 KiB"
        fixed, _ = self.runner(len(self.banks()), 0)
        prg = b"".join(banks).ljust((size - 1) * BANK, b"\xFF") + fixed
        # NES 2.0: mapper 2, submapper 2 (the ROM drives the bus too), 8 KiB of character RAM.
        head = b"NES\x1A" + bytes([size, 0, 0x21, 0x08, 0x20, 0, 0, 7, 0, 0, 0, 0])
        return head + prg


def place(used, long):
    """Where in the bank the next test goes, and its length: short tests share a page."""
    long = (long + 63) // 64 * 64
    if used % 256 + long > 256:
        used = (used + 255) // 256 * 256
    return used, long


def needed(case, code):
    """A test that ends with a table has jumped away before it, so the jump behind the table can go: with it, a table of a
    page would take up two."""
    return code[:-3] if "jmp done\n.align" in case.code else code


def checksum(code, at):
    """Of a test's bytes. The page it lies on doesn't count: its own addresses are taken relative to it."""
    return "%08x" % zlib.crc32(bytes(code) + bytes([len(code) & 0xFF]))


def read_expected():
    table = {}
    if os.path.exists(EXPECTED):
        for line in Path(EXPECTED).read_text(encoding="utf-8").splitlines():
            if line.strip() and line[0] != "#":
                key, check, cycles, want = line.rstrip("\n").split("|")
                table[key] = (check, None, b"") if cycles == "stopped" else (check, int(cycles), bytes.fromhex(want))
    return table


def look_up(table):
    def find(case, code):
        if case.key not in table:
            raise SystemExit("no expected values for %s: run `build.py chip`" % case.key)
        return table[case.key][1:]
    return find


def all_cases(groups=None, ready=True):
    """The tests of the ROM, or with `ready` off also those that the chip couldn't finish."""
    found = [c for m in MODULES for c in m.cases()]
    assert len({c.key for c in found}) == len(found), "two tests have one name"
    left_out = {key for key, row in read_expected().items() if row[1] is None} if ready else ()
    return [c for c in found if (not groups or c.group in groups) and c.key not in left_out]


def run_chip(rom, wanted, netlist, jobs, folder, until="timed", most=400000):
    """{key: (cycles, bytes) or a text that says why not} for the tests in `wanted`."""
    tool = os.path.join(folder, "chip")
    subprocess.run(["cc", "-O2", "-o", tool, os.path.join(HERE, "chip.c")], check=True)
    paths, keys = [], []
    for case in rom.cases:
        for second in (0, 1) if case.key in wanted else ():
            image, names = rom.alone(case, second)
            path = os.path.join(folder, "%d.bin" % len(paths))
            with open(path, "wb") as f:
                f.write(image)
            paths.append(path)
            keys.append(case.key)
    listing = os.path.join(folder, "list")
    with open(listing, "w") as f:
        f.write("".join(p + "\n" for p in paths))
    out = subprocess.run([tool, netlist, listing, str(jobs), "%x" % names["launch"], "%x" % names[until],
                          str(most)],
                         capture_output=True, text=True, check=True).stdout
    found = {}
    for line in out.splitlines():
        number, cycles, rest = line.split(None, 2)
        key, got = keys[int(number)], "stopped " + rest if cycles == "stopped" else (int(cycles), bytes.fromhex(rest))
        found[key] = got if found.get(key, got) == got else "depends on its address or on memory that isn't its own"
    return found


def calibrate(netlist, jobs):
    """Measures FLAG_AT: tests that do nothing but set another wait each, run on the chip until after the look."""
    code = "lda #<%d\nsta wait_lo\nlda #>%d\nsta wait_hi\n"

    def run(waits, until):
        cases = [Case("CALIBRATION", str(w), code % (w, w), 1) for w in waits]
        with tempfile.TemporaryDirectory() as folder:
            found = run_chip(Rom(cases, None), {c.key for c in cases}, netlist, jobs, folder, until, 40000)
        return [found[c.key] for c in cases]

    own = run([1000], "timed")[0][0]
    low, step = FLAG_AT - 64 - own, 16
    while step:
        waits = [low + step * i for i in range(9)]
        low += step * next(i for i, r in enumerate(run(waits, "stop")) if r[1][0] & 0x40) - step
        step //= 8 if step > 8 else step + 1 if step == 1 else 2
    print("FLAG_AT = %d" % (low + 1 + own))


# Where consoles decide against the simulation. ASL $4015 writes $20 at the end, which stops the sample channel, and here that comes
# one or two cycles before the output unit takes the buffer. The simulation still makes the whole fetch. Consoles give up after its
# first cycle, three cycles sooner (AccuracyCoin, "Explicit DMA Abort"), and so does the second 2A03 (second.txt).
# https://www.nesdev.org/wiki/DMA#Bugs
CONSOLES = {"TWO WRITES/ASL $4015 AT A FETCH %d" % k: (931, bytes.fromhex("000010")) for k in (-2, -1)}


def fill(netlist, jobs, everything, groups=()):
    cases, table = all_cases(ready=False), read_expected()
    rom = Rom(cases, None)
    checks = {c.key: checksum(rom.code(c, TESTS), TESTS) for c in cases}
    wanted = {c.key for c in cases if c.source.startswith("chip") and (everything or c.group in groups or table.get(c.key, ("",))[0] != checks[c.key])}
    with tempfile.TemporaryDirectory() as folder:
        found = run_chip(rom, wanted, netlist, jobs, folder) if wanted else {}
    found.update((key, row) for key, row in CONSOLES.items() if key in wanted)
    lines = ["# What each test must leave behind: its name, a checksum of its code, the cycles that it takes, its bytes."]
    failed = []
    for case in cases:
        got = found.get(case.key)
        if case.key in wanted:
            if got is None or isinstance(got, str) and case.source == "chip":
                failed.append("%s: %s" % (case.key, got))
                continue
            row = (checks[case.key], None, b"") if isinstance(got, str) else (checks[case.key], got[0], got[1][: case.count])
        else:
            row = table[case.key]
        lines.append("%s|%s|%s|%s" % (case.key, row[0], "stopped" if row[1] is None else row[1], row[2].hex().upper()))
    with open(EXPECTED, "w") as f:
        f.write("\n".join(lines) + "\n")
    table, series = read_expected(), {}
    for case in cases:
        if case.series and case.key in table:
            cycles, want = table[case.key][1:]
            series.setdefault((case.group, case.series, case.steady), set()).add((cycles - case.shift if case.timed else 0, want))
    failed += ["%s/%s: %s" % (group, name, "it changes" if steady else "nothing changes")
               for (group, name, steady), results in series.items() if steady != (len(results) == 1)]
    if failed:
        raise SystemExit("\n".join(failed + ["%d faults" % len(failed)]))
    print("%d tests, %d of them run on the chip now" % (len(cases), len(wanted)))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="what", required=True)
    p = sub.add_parser("rom")
    p.add_argument("out")
    p.add_argument("--group", action="append")
    p = sub.add_parser("chip")
    p.add_argument("netlist")
    p.add_argument("--jobs", type=int, default=6)
    p.add_argument("--all", action="store_true", help="also those that haven't changed")
    p.add_argument("--group", action="append", default=[], help="also this group's")
    p = sub.add_parser("calibrate")
    p.add_argument("netlist")
    args = parser.parse_args()
    if args.what == "calibrate":
        return calibrate(args.netlist, 8)
    if args.what == "chip":
        return fill(args.netlist, args.jobs, args.all, args.group)
    table = read_expected()
    cases = all_cases(args.group)
    plain = Rom(cases, None)
    for case in cases:
        if case.key in table and table[case.key][0] != checksum(plain.code(case, TESTS), TESTS):
            raise SystemExit("%s has changed since the chip ran it: run `build.py chip`" % case.key)
    image = Rom(cases, look_up(table)).image()
    with open(args.out, "wb") as f:
        f.write(image)
    print("%s: %d tests, %d KiB" % (args.out, len(cases), len(image) >> 10))


if __name__ == "__main__":
    main()
