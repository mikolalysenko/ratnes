"""The sound chip's five levels, cycle by cycle, as the 2A03's transistors give them.

    sound.py chip NETLIST-FOLDER WORK-FOLDER [JOBS] > sound_expected.txt
    sound.py second BREAKS-CHECKOUT WORK-FOLDER [JOBS] > OTHER        the same programs on the second 2A03 (second.py)

Each program writes the sound registers and nothing else. Some are random. The others aim one write at a clock of the frame
counter, or at the cycle before or after it, on both halves of the APU's cycle: there the chip's latches decide, which are
open in every second cycle (docs/pinning.md, "When a channel starts and stops"). `tests/test_sound_levels.py` plays the same
writes to ratnes. What a line has: the program's name, its cycles, the noise's shift register at the start, a digest of each
channel's levels (`digest`), and the writes and sample bytes with their cycles.

The netlist (https://www.nesdev.org/wiki/Visual_2A03) has one switch too many in the noise's table of periods, which `netlist.py`
leaves out (`SURPLUS`).
"""
import hashlib
import os
import random
import subprocess
import sys

import netlist

HERE = os.path.dirname(os.path.abspath(__file__))
FIRST = 100           # The levels count from this cycle on, when the reset is over for all channels.
CLOCK = (0x4017, 0xC0)   # One clock of everything.
ON = (0x4015, 0x0F)


def wait(cycles):
    """Code that takes that many cycles, two or more. A and X are lost."""
    code = []
    while cycles >= 14:
        turns = min(255, (cycles - 4) // 5)
        code += [0xA2, turns, 0xCA, 0xD0, 0xFD]   # LDX #turns; DEX; BNE
        cycles -= 5 * turns + 1
    while cycles > 0:
        code += [0xA5, 0x00] if cycles % 2 else [0xEA]   # LDA $00 or NOP
        cycles -= 3 if cycles % 2 else 2
    return code


def image(writes, seed):
    """32 KiB of ROM that makes `writes`, each (cycles to wait, address, value), six cycles and the wait apart."""
    r = random.Random(seed)
    rom = bytearray(r.randrange(256) for _ in range(0x8000))
    code = [0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0xA9, 0x40, 0x8D, 0x17, 0x40]   # SEI; CLD; the stack; no interrupts
    for cycles, address, value in writes:
        code += (wait(cycles) if cycles >= 2 else []) + [0xA9, value, 0x8D, address & 255, address >> 8]
    end = 0x8000 + len(code)
    code += [0x4C, end & 255, end >> 8]
    rom[:len(code)] = bytes(code)
    rom[0x7FFA:] = bytes([0x00, 0x80] * 3)
    return bytes(rom)


# ---- Random programs

def register(r, kind):
    """A write to one of the channel's registers, with values that keep it audible most of the time."""
    pick, byte = r.choice, r.randrange(256)
    if kind == "all":
        return register(r, pick(("pulse", "pulse", "triangle", "noise", "samples")))
    if kind == "pulse":
        base = pick((0x4000, 0x4004))
        return pick(((base, byte), (base + 1, pick((0, 0x80 | byte, byte, 0x88 | byte & 7))), (base + 2, pick((4 + byte % 36, byte))),
                     (base + 3, pick((0x08, 0x08, 0xF8, byte))), (0x4015, pick((3, 3, 3, 1, 2, 0))), CLOCK))
    if kind == "triangle":
        return pick(((0x4008, pick((0x81, 0xFF, byte & 127, byte, 0))), (0x400A, pick((byte % 6, byte))),
                     (0x400B, pick((0x08, 0xF8, 0x09, byte))), (0x4015, pick((4, 4, 4, 0))), CLOCK))
    if kind == "noise":
        return pick(((0x400C, pick((0x3F, 0x1F, byte))), (0x400E, pick((0, 1, 2, 3, 0x80, 0x81, 0x82, byte))),
                     (0x400F, pick((0x08, 0xF8, byte))), (0x4015, pick((8, 8, 8, 0))), CLOCK))
    return pick(((0x4010, pick((0x0F, 0x4F, 0x0E, 0x4E, 0x4D, byte & 15))), (0x4011, byte), (0x4012, byte),
                 (0x4013, pick((0, 1, 2))), (0x4015, pick((0x10, 0x10, 0x10, 0)))))


START = {
    "pulse": [(0x4015, 3), (0x4000, 0xBF), (0x4002, 10), (0x4003, 8), (0x4004, 0x7F), (0x4006, 20), (0x4007, 8)],
    "triangle": [(0x4015, 4), (0x4008, 0xFF), (0x400A, 3), (0x400B, 8), CLOCK],
    "noise": [(0x4015, 8), (0x400C, 0x3F), (0x400E, 0), (0x400F, 8)],
    "samples": [(0x4010, 0x4F), (0x4012, 0x10), (0x4013, 1), (0x4015, 0x10)],
}
START["all"] = START["pulse"] + START["triangle"] + START["noise"] + START["samples"] + [(0x4015, 0x1F)]


def random_program(kind, seed, cycles):
    r = random.Random("%s %d" % (kind, seed))
    writes, at = [(0, *w) for w in START[kind]], 30 + 6 * len(START[kind])
    while at < cycles - 60:
        gap = r.choice((0, 0, r.randrange(2, 30), r.randrange(2, 200), r.randrange(2, 600)))
        writes.append((gap, *register(r, kind)))
        at += gap + 8
    return writes


# ---- Programs for one clock: (name, writes before, late writes, the write at the clock, writes after)

def clocks(n):
    return [CLOCK] * n


def sweeping(base, control, low, high):
    return [ON, (base, 0xBF), (base + 1, control), (base + 2, low), (base + 3, high)]


def length_cases():
    pulses = [ON, (0x4000, 0x9F), (0x4002, 40), (0x4004, 0x9F), (0x4006, 60)]
    triangle, noise = [ON, (0x4008, 0x7F), (0x400A, 9)], [ON, (0x400C, 0x1F), (0x400E, 0)]
    both, show = [(0x4003, 0x18), (0x4007, 0x18)], clocks(5)
    for value in (0x18, 0xF8):   # The counter is at 1 when a load meets the clock.
        for setup, load in ((pulses + both, 0x4003), (pulses + both, 0x4007), (triangle + [(0x400B, 0x18)], 0x400B),
                            (noise + [(0x400F, 0x18)], 0x400F)):
            yield "last", setup + clocks(1), [], (load, value), show
    for setup, load, halted, free in (   # It is halted.
            (pulses + [(0x4000, 0xBF)] + both, 0x4003, 0xF8, (0x4000, 0x9F)), (pulses + [(0x4004, 0xBF)] + both, 0x4007, 0x28, (0x4004, 0x9F)),
            (triangle + [(0x4008, 0xFF), (0x400B, 0x18)], 0x400B, 0xF8, (0x4008, 0x7F)),
            (noise + [(0x400C, 0x3F), (0x400F, 0x18)], 0x400F, 0xF8, (0x400C, 0x1F))):
        yield "halted", setup, [], (load, halted), [free] + show
    for setup, load in ((pulses + both, 0x4003), (triangle + [(0x400B, 0x18)], 0x400B), (noise + [(0x400F, 0x18)], 0x400F)):
        yield "empty", setup + clocks(3), [], (load, 0x18), show
        yield "off", setup + [(0x4015, 0)], [], (load, 0x18), [ON] + show
    yield "on", pulses + both + [(0x4015, 0)], [], ON, show
    yield "stop", pulses + both + clocks(1), [], (0x4015, 0), [ON] + show
    for setup, write in ((pulses + both, (0x4000, 0xBF)), (triangle + [(0x400B, 0x18)], (0x4008, 0xFF)), (noise + [(0x400F, 0x18)], (0x400C, 0x3F))):
        yield "halt", setup + clocks(1), [], write, show
    yield "free", pulses + [(0x4000, 0xBF)] + both + [(0x4000, 0x9F)] + clocks(1) + [(0x4000, 0xBF)], [], (0x4000, 0x9F), show


def envelope_cases():
    quiet, show = [ON, (0x4002, 40), (0x400E, 0)], clocks(10)
    pulse, noise = quiet + [(0x4000, 0x81), (0x4003, 8)], quiet + [(0x400C, 0x01), (0x400F, 8)]
    for setup, load in ((pulse, (0x4003, 8)), (noise, (0x400F, 8))):
        yield "restart", setup + clocks(4), [], load, show
        yield "restart again", setup + clocks(4), [load], load, show
    yield "restart", pulse + clocks(3), [], (0x4003, 8), show
    for n in (2, 3):
        yield "volume", pulse + clocks(n), [], (0x4000, 0x84), show
        yield "volume", noise + clocks(n), [], (0x400C, 0x03), show
    yield "volume", pulse, [], (0x4000, 0x83), show
    for n in (14, 15, 16):
        yield "loop", quiet + [(0x4000, 0x80), (0x4003, 8)] + clocks(n), [], (0x4000, 0xA0), clocks(5)
        yield "no loop", quiet + [(0x4000, 0xA0), (0x4003, 8)] + clocks(n), [], (0x4000, 0x80), clocks(5)


def sweep_cases():
    after = [(0x4001, 0), (0x4003, 8)]
    for n in range(4):
        for value in (0xB1, 0x91):
            yield "reload", sweeping(0x4000, 0xB1, 40, 8) + clocks(n), [], (0x4001, value), clocks(10)
    yield "reload again", sweeping(0x4000, 0xA1, 40, 8) + clocks(2), [(0x4001, 0xA1)], (0x4001, 0xA1), clocks(10)
    for control, low, high, write in (
            (0x81, 40, 8, (0x4002, 80)), (0x81, 40, 8, (0x4002, 6)), (0x81, 40, 8, (0x4003, 0x0F)), (0x81, 40, 8, (0x4001, 0x82)),
            (0x81, 40, 8, (0x4001, 0x89)), (0x81, 40, 8, (0x4001, 0x01)), (0x81, 40, 8, (0x4001, 0x80)), (0x81, 6, 8, (0x4002, 80)),
            (0x81, 0, 0x0E, (0x4003, 8)), (0x81, 0x10, 0x0E, (0x4001, 0x89)), (0x89, 0, 0x0E, (0x4001, 0x81)), (0x01, 40, 8, (0x4001, 0x81)),
            (0x80, 40, 8, (0x4001, 0x81)), (0x88, 40, 8, (0x4001, 0x89)), (0x88, 40, 8, (0x4001, 0x81)), (0x80, 40, 8, (0x4001, 0x82)),
            (0x8F, 40, 8, (0x4001, 0x81)), (0x89, 0, 8, (0x4002, 80)), (0x81, 0, 8, (0x4002, 80)), (0x89, 1, 8, (0x4002, 80))):
        yield "sum", sweeping(0x4000, control, low, high), [], write, after
    for control, low, write in ((0x81, 40, (0x4006, 80)), (0x81, 40, (0x4005, 0x8A)), (0x88, 40, (0x4005, 0x89)), (0x89, 0, (0x4006, 80))):
        yield "sum 2", sweeping(0x4004, control, low, 8), [], write, [(0x4005, 0), (0x4007, 8)]
    last = [ON, (0x4000, 0x9F), (0x4001, 0x81), (0x4002, 40), (0x4003, 0x18), CLOCK]
    yield "last", last, [], (0x4004, 0), [(0x4000, 0xBF)] + after
    yield "last", last, [], (0x4003, 8), [(0x4000, 0xBF)] + after
    yield "stop", sweeping(0x4000, 0x81, 40, 8), [], (0x4015, 0), [ON] + after


def linear_cases():
    for control, n, write in ((4, 0, (0x400B, 8)), (4, 1, (0x400B, 8)), (0x84, 0, (0x4008, 4)), (0x84, 1, (0x4008, 4)), (4, 0, (0x4008, 0x84)),
                              (4, 1, (0x4008, 0x84)), (0x84, 0, (0x4008, 0)), (4, 0, (0x4008, 2)), (1, 0, (0x400B, 8)), (1, 1, (0x400B, 8))):
        yield "linear", [ON, (0x4008, control), (0x400A, 9), (0x400B, 8)] + clocks(n), [], write, clocks(10)
    yield "linear", [ON, (0x4008, 0x84), (0x400A, 9), (0x400B, 8)], [], (0x400B, 8), [(0x4008, 4)] + clocks(10)
    for control, write in ((3, (0x400B, 8)), (0x83, (0x4008, 3))):
        yield "linear again", [ON, (0x4008, control), (0x400A, 9), (0x400B, 8)], [(0x400B, 8)], write, clocks(10)


HALF = 14913   # The frame counter's first half-frame clock after a reset by $4017.


def at_the_clock(case, odd, off):
    """The writes of a case: its own one `off` cycles beside the clock, at either phase of the APU."""
    _, before, late, (address, value), after = case
    writes = []
    for i, write in enumerate(before + [(0x4017, 0x40)]):
        gap = 3 * odd if i == 0 else 20 if before[i - 1] == CLOCK or i == len(before) else 0
        writes.append((gap, *write))
    writes += [(9000, *write) for write in late]
    writes.append((HALF + 1 + odd + off - 6 - 9006 * len(late), address, value))
    return writes + [(60 + 17 * i % 100, *write) for i, write in enumerate(after)]


def programs():
    """(name, cycles, writes)"""
    for kind in START:
        for seed in range(1, 9):
            yield "%s-%d" % (kind, seed), 4000, random_program(kind, seed, 4000)
    for group, cases in (("length", length_cases()), ("envelope", envelope_cases()), ("sweep", sweep_cases()), ("linear", linear_cases())):
        for n, case in enumerate(cases):
            for odd in (0, 1):
                for off in (-1, 0, 1):
                    yield ("%s-%s-%d-%d%+d" % (group, case[0], n, odd, off)).replace(" ", "-"), 17600, at_the_clock(case, odd, off)


# ---- Recording

def digest(changes):
    """Of one channel: `changes` has (cycle, level) for each new level. What holds in cycle FIRST counts from there."""
    text, level = [], None
    for cycle, new in changes:
        if cycle <= FIRST:
            text = ["%d %d" % (FIRST, new)]
        elif new != level:
            text.append("%d %d" % (cycle, new))
        level = new
    return hashlib.sha256(" ".join(text).encode()).hexdigest()[:10]


def line(name, cycles, path):
    """A program's line from what the chip left in `path`."""
    shift, events, levels = None, [], []
    for what, cycle, *rest in map(str.split, open(path)):
        if what == "N":
            shift = int(format(int(rest[0], 16), "015b")[::-1], 2)
        elif what == "W":
            events.append("%s:%s=%s" % (cycle, rest[0], rest[1]))
        elif what == "S":
            events.append("%s:%s" % (cycle, rest[1]))
        else:
            levels.append((int(cycle), [int(x) for x in rest]))
    digests = [digest([(c, v[k]) for c, v in levels]) for k in range(5)]
    return " ".join([name, str(cycles), "%04X" % shift] + digests + events)


def outputs(who, source, folder):
    """Compiles the simulation with its nodes: the five levels, a fetch of a sample byte and the noise's register."""
    if who == "chip":
        nodes = netlist.read(source)[0]
        outs = [["%s_out%d" % (unit, i) for i in range(bits)] for unit, bits in (("sq0", 4), ("sq1", 4), ("tri", 4), ("noi", 4), ("pcm", 7))]
        shift, sample, code = ["noi_c%d" % i for i in range(15)], "pin(%d)" % nodes["ab_use_pcm"], "chip.c"
        with open(folder + "/2a03.net", "w") as f:
            subprocess.run([sys.executable, HERE + "/netlist.py", source], stdout=f, check=True)
    else:
        import second
        with open(folder + "/second_net.h", "w") as f:
            second.translate(source, f, folder + "/names")
        nodes = {name: int(number) for number, name in (line.split() for line in open(folder + "/names"))}
        outs = [["%s[%d]" % (unit, i) for i in range(bits)] for unit, bits in (("SQA", 4), ("SQB", 4), ("TRI", 4), ("RND", 4), ("DMC", 7))]
        shift, sample, code = ["noise.rnd_lfsr.sout[%d]" % i for i in range(15)], "!pin(%d)" % nodes["n_DMCAB"], "second.c"
    numbers = lambda names: ",".join(str(nodes[name]) for name in names)
    subprocess.run(["cc", "-O2", "-w", "-I", HERE, "-I", folder, '-DPROGRAM="sound.h"', "-DOUTS=" + ",".join("{%s}" % numbers(o) for o in outs),
                    "-DSAMPLE=" + sample, "-DNOISE=" + numbers(shift), "%s/%s" % (HERE, code), "-o", folder + "/sound"], check=True)


def main():
    who, source, work, jobs = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4] if len(sys.argv) > 4 else "4"
    outputs(who, source, work)
    todo = list(programs())
    for length in sorted({cycles for _, cycles, _ in todo}):
        names = []
        for i, (name, cycles, writes) in enumerate(todo):
            if cycles == length:
                names.append("%s/%s" % (work, name))
                with open(names[-1], "wb") as f:
                    f.write(image(writes, i))
        with open(work + "/list", "w") as f:
            f.write("\n".join(names) + "\n")
        subprocess.run([work + "/sound", work + "/2a03.net", work + "/list", jobs, str(length)], check=True)
    for name, cycles, _ in todo:
        print(line(name, cycles, "%s/%s.chip" % (work, name)))


if __name__ == "__main__":
    main()
