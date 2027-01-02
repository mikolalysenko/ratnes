"""tools/route: the planner's machine against `ratnes`, and its searches against a small game whose best run is known.

The images of test_clocked.py ask the most of the clock: sample DMA at changing moments, a loop that stirs a number
until the next interrupt, handlers longer than a frame, sprite 0 and pictures that are switched on in the middle.

The game for the searches is made here. Right speeds up, A jumps for twelve frames and halves the speed, and a pit has
to be crossed in the air. Behind it, whoever is fast enough gets faster still. A model in Python tries everything, so
the fewest frames are known. A routine that only stirs memory of its own stands for the sound.

The translated code in its form for a graphics card is compared with `ratnes` too, on the processor. The kernels around it have
no test here: the hosted machines have no card.
"""
import collections
import contextlib
import io
import os
from pathlib import Path
import random
import re
import struct
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness
import test_apu
import test_apu_edges
from test_clocked import FRAMES, asm, game, h, inputs, split_game

ROUTE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools", "route")
sys.path.insert(0, ROUTE)
import improve
import lift
import route
import translate
from tools.kit import pads as kit


def heard_game(seed):
    """A program that hears of the sound chip: it reads $4015 at changing moments and lets in the interrupts of the frame
    counter and of the sample channel, also inside its NMI handler. $34 is stirred until the next interrupt, $61 counts
    interrupts, $62 to $64 hold what $4015 said. The buttons start and stop samples, load length counters and change
    $4017."""
    rnd = random.Random(seed)
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    from_34 = lambda *regs: h("A5 34") + b"".join(bytes([0x8D, r & 0xFF, r >> 8]) for r in regs)
    on = lambda bit, name, code: [bytes([0xA5, 0x04, 0x29, bit]), (0xF0, name)] + code + [(name,)]
    reset = asm(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20 AA"), ("ram",), h("95 00 CA"), (0xD0, "ram"),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        lda_sta(0x1E, 0x2001), lda_sta(rnd.choice([0, 0x40, 0x80]), 0x4017), lda_sta(0x90, 0x2000), h("58")] + rnd.choice([
        [("idle",), h("A5 1A 65 34 85 34"), (0x4C, "idle")],
        [("idle",), h("A5 1A"), ("same",), h("C5 1A"), (0xF0, "same"), h("E6 35"), (0x4C, "idle")],
        [("idle",), h("AD 15 40 85 64 E6 34"), (0x4C, "idle")]]))
    busy = []
    for i in range(4):
        busy += [bytes([0xA6, rnd.choice([0x34, 0x34, 0x04, 0x1A])]), ("b%d" % i,), h("CA"), (0xD0, "b%d" % i),
                 rnd.choice([h("AD 15 40 65 34 85 34"), h("AD 15 40 85 62 45 34 85 34"), h("2C 02 20 A5 34 69 07 85 34"), h("00 EA A5 34 69 03 85 34")])]
    nmi = asm(0xD000, [
        h("48 8A 48 98 48 A5 1B"), (0xF0, "first"), (0x4C, "nested"), ("first",), h("E6 1B E6 1A"),
        lda_sta(0, 0x2003), lda_sta(2, 0x4014), h("A2 01 8E 16 40 CA 8E 16 40 A0 08"),
        ("pad",), h("AD 16 40 4A 26 04 AD 17 40 4A 26 05 88"), (0xD0, "pad")] + busy
        + on(0x80, "a", [h("A5 34 29") + bytes([rnd.choice([0x8F, 0xCF, 0x4F])]) + h("8D 10 40 A5 34 8D 12 40 29 03 8D 13 40"), lda_sta(0x0F, 0x4015), lda_sta(0x1F, 0x4015)])
        + on(0x40, "b", [lda_sta(0x0F, 0x4015)])
        + on(0x20, "s", [from_34(0x4017)])
        + on(0x10, "t", [lda_sta(0x1F, 0x4015), from_34(0x4003, 0x4007), h("49 FF 8D 0B 40 8D 0F 40")])
        + on(0x08, "u", [from_34(0x4000, 0x4008, 0x400C), h("0A 8D 04 40")])
        + on(0x04, "d", [from_34(0x4015)])
        + on(0x02, "l", [h("58 E6 36 EA EA 78")])
        + on(0x01, "r", [h("A0") + bytes([rnd.randrange(20, 50)]) + h("A2 00"), ("long",), h("CA"), (0xD0, "long"), h("88"), (0xD0, "long")])
        + [h("AD 15 40 85 63 A9 00 85 1B"), (0x4C, "out"), ("nested",), h("E6 50"), ("out",), h("68 A8 68 AA 68 40")])
    # one way to let go of the line and then the other; a sample's flag stays up until $4015 or $4010 is written
    irq = asm(0xE000, [h("48 E6 61 A5 61 4A"), (0x90, "even"), h("AD 15 40 65 34 85 34"), lda_sta(0x0F, 0x4010), (0x4C, "end"),
                       ("even",), h("AD 15 40 85 62"), lda_sta(rnd.choice([0x0F, 0x1F]), 0x4015), ("end",), h("68 40")])
    prg = bytearray(rnd.randrange(256) for _ in range(0x4000))
    for at, code in ((0xC000, reset), (0xD000, nmi), (0xE000, irq), (0xFFFA, h("00 D0 00 C0 00 E0"))):
        prg[at - 0xC000:at - 0xC000 + len(code)] = code
    return harness.ines(bytes(prg), bytes(0x2000))


def open_game(seed):
    """A program that reads where nothing answers and with an index that crosses into another page, and that stores with
    an index to the registers, which reads them first. Samples run all the time, so that some of their bytes come just
    before such a read. What was read goes to $0300 and on, and into $34, which the main program stirs as well."""
    rnd = random.Random(seed)
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    word = lambda a: bytes([a & 0xFF, a >> 8])
    loads = {"LDA": (0xAD, 0xBD, 0xB9), "ADC": (0x6D, 0x7D, 0x79), "EOR": (0x4D, 0x5D, 0x59)}
    empty = lambda: rnd.choice([rnd.randrange(0x4020, 0x6000), rnd.randrange(0x6000, 0x8000), rnd.choice([0x4000, 0x4014, 0x4018, 0x401F, 0x40F0])])
    def look(n):
        """One read, and its byte put away."""
        kind, a, by = rnd.choice(sorted(loads)), empty(), rnd.randrange(256)
        base, form = a - by, rnd.randrange(5)
        if base < 0x4018 and a >> 8 != base >> 8: base, by = a, 0
        load = [bytes([loads[kind][0]]) + word(a), bytes([0xA2, by, loads[kind][1]]) + word(base), bytes([0xA0, by, loads[kind][2]]) + word(base),
                bytes([0xA9, base & 0xFF, 0x85, 0x10, 0xA9, base >> 8, 0x85, 0x11, 0xA0, by, 0xB1, 0x10]),
                rnd.choice([h("A2 01 BD 15 40"), h("AD 16 40"), h("A0 01 B9 16 40"), h("A2 16 BD 00 40")])][form]
        return load + bytes([0x8D, n, 0x03]) + h("65 34 85 34")
    def twice():
        """One store to a register that the processor reads just before."""
        return rnd.choice([
            h("A2 02 A5 34 9D 00 20"), h("A0 15 A9 1F 99 00 40"), h("A2 16 A9 00 9D 00 40"), h("A2 01 A9 00 9D 16 40"), h("A2 05 A9 00 9D 10 40"),
            h("A9 00 85 10 A9 40 85 11 A0 15 A9 1F 91 10")] + [h("A2 07 A5 34 9D 00 20")] * (rnd.random() < 0.5))
    reset = asm(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20 AA"), ("ram",), h("95 00 CA"), (0xD0, "ram"), lda_sta(0x40, 0x4017),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        lda_sta(rnd.choice([0x4F, 0x4E, 0x4D]), 0x4010), lda_sta(rnd.randrange(256), 0x4012), lda_sta(rnd.randrange(256), 0x4013), lda_sta(0x1F, 0x4015),
        lda_sta(0x1E, 0x2001), lda_sta(0x80, 0x2000), ("idle",)] + [look(64 + n) for n in range(6)] + [h("A5 1A 65 34 85 34"), (0x4C, "idle")])
    # in the blank: an address in the nametables, then stores and reads
    nmi = asm(0xD000, [
        h("48 8A 48 98 48 E6 1A"), lda_sta(0x20 | rnd.randrange(8), 0x2006), h("A5 34 8D 06 20"), twice(), twice(),
        lda_sta(rnd.choice([0x20, 0x27]), 0x2006), h("A5 04 8D 06 20 AD 07 20 AD 07 20 65 34 85 34"), lda_sta(0, 0x2006), lda_sta(0, 0x2006), lda_sta(0, 0x2005), lda_sta(0, 0x2005),
        lda_sta(2, 0x4014), h("A2 01 8E 16 40 CA 8E 16 40 A0 08"),
        ("pad",), h("AD 16 40 4A 26 04 AD 17 40 4A 26 05 88"), (0xD0, "pad")] + [look(n) for n in range(24)] + [twice().replace(h("07 A5 34"), h("06 A9 00")), lda_sta(0x1F, 0x4015),
        h("AD 02 20 A9 00 8D 05 20 8D 05 20 68 A8 68 AA 68 40")])
    prg = bytearray(rnd.randrange(256) for _ in range(0x4000))
    for at, code in ((0xC000, reset), (0xD000, nmi), (0xFFFA, h("00 D0 00 C0 00 C0"))):
        prg[at - 0xC000:at - 0xC000 + len(code)] = code
    return harness.ines(bytes(prg), bytes(0x2000))


def counted_game(seed, reads=False):
    """An MMC3 game. Its NMI handler sets the board's counter, and the interrupt handler sets it again for a second one
    further down, or writes to the picture chip in the middle of the picture: another table for the tiles or the sprites,
    rendering off or on, another address. Tables, sprites of 16 rows from both tables, latches, the time at which
    everything happens and the banks depend on the seed, on the pads and on $34, which a loop stirs until the next
    interrupt. $61 counts interrupts. `reads`: the interrupt handler reads $2007 three times while the picture is drawn, at
    times that depend on $34, and puts what it got into $0340 to $0342. Sprite 0 is out of the way."""
    rnd = random.Random(seed)
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    on = lambda bit, name, code: [bytes([0xA5, 0x04, 0x29, bit]), (0xF0, name)] + code + [(name,)]
    ctrl = 0x80 | rnd.choice([0x08, 0x08, 0x10, 0x20, 0x30, 0x18, 0x00])
    if reads:
        ctrl = 0x80 | rnd.choice([0x08, 0x10, 0x20, 0x30])
    names = [lda_sta(0x20, 0x2006), lda_sta(0, 0x2006), h("A0 08"), ("names",), h("BD 80 FE 8D 07 20 E8"), (0xD0, "names"), h("88"), (0xD0, "names"), h("2C 02 20")] if reads else []
    reset = asm(0xE000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20 AA"), ("ram",), h("95 00 CA"), (0xD0, "ram"),
        lda_sta(0x40, 0x4017), lda_sta(0, 0xE000), lda_sta(0x80, 0xA001), lda_sta(rnd.randrange(2), 0xA000),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        h("A2 00"), ("banks",), h("8E 00 80 BD 00 FF 8D 01 80 E8 E0 08"), (0xD0, "banks"),
        # sprites: a table of bytes; many of the tiles of one table only
        h("A2 00"), ("oam",), h("BD 00 FE 9D 00 02 E8"), (0xD0, "oam"),
        lda_sta(0, 0x2003), lda_sta(2, 0x4014)] + names + [lda_sta(0x1E, 0x2001), lda_sta(ctrl, 0x2000), h("58")] + rnd.choice([
        [("idle",), h("A5 1A 65 34 85 34"), (0x4C, "idle")],
        [("idle",), h("A5 1A"), ("same",), h("C5 1A"), (0xF0, "same"), h("E6 35"), (0x4C, "idle")]]))
    palette = [lda_sta(0x3F, 0x2006), lda_sta(0, 0x2006), h("A5 34 8D 07 20 8D 07 20"), lda_sta(rnd.choice([0, 0x10, 0x3F]), 0x2006), lda_sta(0, 0x2006), h("AD 02 20 A5 34"),
               rnd.choice([h("29 0F"), h("29 00"), h("EA EA")]), h("8D 05 20"), h("A5 1A") + rnd.choice([h("29 07"), h("29 00"), h("EA EA")]) + h("8D 05 20")]
    latch = [bytes([0xA9, rnd.choice([0, 1, 20, 60, 100, 180, 239, 240])]) if rnd.random() < 0.6 else h("A5 34"), h("8D 00 C0 8D 01 C0"), h("8D 00 E0") if rnd.random() < 0.5 else h("EA"), h("8D 01 E0")]
    if reads:
        latch = [h("A5 34 29 7F 69 10 8D 00 C0 8D 01 C0 8D 00 E0 8D 01 E0")]
    first, second = (palette, latch) if rnd.random() < 0.5 else (latch, palette)
    nmi = asm(0xE200, [
        h("48 8A 48 98 48 E6 1A"), lda_sta(0, 0x2003), h("A5 04 29 03 A8"), lda_sta(2, 0x4014)] + first
        + [h("A2 01 8E 16 40 CA 8E 16 40 A0 08"), ("pad",), h("AD 16 40 4A 26 04 AD 17 40 4A 26 05 88"), (0xD0, "pad")] + second
        + [bytes([0xA6, rnd.choice([0x34, 0x04, 0x1A])]), ("busy",), h("CA"), (0xD0, "busy")]
        # A turns the sprites' tables, B switches the picture off and Up on, Left moves a sprite; Right: a bank by $34
        + on(0x80, "a", [h("A6 34 BD 01 02 49 01 9D 01 02")])
        + on(0x40, "b", [lda_sta(0, 0x2001)])
        + on(0x08, "u", [lda_sta(0x1E, 0x2001)])
        + on(0x02, "l", [h("A5 34 09 04 29 FC AA FE 00 02" if reads else "A5 34 29 FC AA FE 00 02")])
        + on(0x01, "r", [lda_sta(6, 0x8000), h("A5 34 29 03 8D 01 80 20 00 80"), lda_sta(0x46, 0x8000), h("A5 34 29 03 8D 01 80 20 00 C0"), lda_sta(6, 0x8000)])
        # Start: what is left of the handler lets interrupts in
        + on(0x10, "t", [h("58 E6 36 A2 40"), ("more",), h("CA"), (0xD0, "more")])
        + [h("68 A8 68 AA 68 40")])
    middle = rnd.choice([
        lda_sta(ctrl ^ rnd.choice([0x08, 0x10, 0x18, 0x20]), 0x2000), lda_sta(0, 0x2001), lda_sta(0x1E, 0x2001), lda_sta(0x10, 0x2006) + lda_sta(0x40, 0x2006),
        h("A5 34 8D 05 20 8D 05 20"), h("AD 02 20 85 62")])
    after = rnd.choice([lda_sta(ctrl, 0x2000), lda_sta(0x1E, 0x2001), h("EA")])
    if reads:
        look = lambda n: [h("A5 34 29 1F AA"), ("wait%d" % n,), h("CA"), (0x10, "wait%d" % n), h("A5 34 4A"), (0x90, "odd%d" % n), ("odd%d" % n,), h("AD 07 20 8D") + bytes([0x40 + n, 3]) + h("65 34 85 34")]
        middle = [h("8A 48 A5 34 29 2F 8D 06 20 A5 34 8D 06 20")] + look(0) + look(1) + look(2) + [h("68 AA")]
    irq = asm(0xE400, [
        h("48 8D 00 E0 E6 61 A5 61 4A"), (0x90, "even"),
        rnd.choice([lda_sta(rnd.randrange(60), 0xC000), h("A5 34 29 1F 8D 00 C0"), h("EA")]), rnd.choice([h("8D 01 C0"), h("EA EA EA")]), h("8D 01 E0")] + (middle if reads else [middle]) + [(0x4C, "end"),
        ("even",), h("A5 34 69 07 85 34"), h("EA") if reads else after, ("end",), h("68 40")])
    banks = b"".join((bytes([0xA5, 0x34, 0x69, 17 * n + 1, 0x9D, 0x00, 0x03, 0xE6, 0x60 + (n & 3), 0x60])).ljust(0x2000, bytes([n])) for n in range(7))
    last = bytearray(rnd.randrange(256) for _ in range(0x2000))
    tiles = rnd.choice([lambda: rnd.randrange(256), lambda: rnd.randrange(256) | 1, lambda: rnd.randrange(256) & 0xFE, lambda: 1 if rnd.random() < 0.9 else 0])
    sprites = b"".join(bytes([rnd.choice([rnd.randrange(256), rnd.randrange(60, 90), 0xF8]), tiles(), rnd.randrange(4), rnd.randrange(256)]) for _ in range(64))
    if reads:
        sprites = b"\xF8" + sprites[1:2] + bytes(v if n % 4 != 2 else v | rnd.choice([0, 0x80]) for n, v in enumerate(sprites[2:], 2))
    for at, code in ((0xE000, reset), (0xE200, nmi), (0xE400, irq), (0xFE00, sprites), (0xFF00, bytes([0, 2, 4, 5, 6, 7, 0, 1])), (0xFFFA, h("00 E2 00 E0 00 E4"))):
        last[at - 0xE000:at - 0xE000 + len(code)] = code
    return harness.ines(banks + bytes(last), bytes(rnd.randrange(256) if reads else rnd.choice([0, 0, 0x18, 0xFF]) for _ in range(0x2000)), mapper=4)


TURNING = [ # loops that change memory until the interrupt comes, from their first instruction to the jump back, and their mark
    ([h("A5 1A 65 34 85 34"), (0x4C, "again")], lift.STIR),
    ([h("A5 34 05 1A 29 0F A8 B9 00 C2 85 34"), (0x4C, "again")], lift.MIX),
    ([h("E6 34"), (0x4C, "again")], lift.MIX),
    ([h("CE 34 00 A5 1A C5 1C"), (0xF0, "again")], lift.MIX),
    ([h("A5 34 0A 45 1A 85 34"), (0x4C, "again")], lift.MIX),
    ([h("26 34"), (0x4C, "again")], lift.MIX),
    ([h("E8 86 34"), (0x4C, "again")], lift.MIX),
    ([h("A5 1A 4A"), (0x90, "even"), h("E6 34"), ("even",), h("A5 34 A2 00"), (0x4C, "again")], lift.MIX),
    ([h("2C 02 20 C6 34"), (0x4C, "again")], lift.MIX | lift.POLL),
    ([h("E6 34 D0 02 E6 35"), (0x4C, "again")], 0), # two bytes
    ([(0x20, "stir"), h("A5 1A C5 1C"), (0xF0, "again")], 0)] # a routine


def turning_game(seed):
    """A status bar: every frame waits until sprite 0 is hit, always in the same place, and goes on below it. $37 and $38 keep
    how often these loops went round. The main loop is one of TURNING, and after 16 frames another. What it has made of $34
    decides how long the NMI handler works, so every turn and every cycle of a frame shows. The buttons start and stop
    samples, and Start makes the handler longer than a frame. $1C is what $1A was before the interrupt, for loops that wait
    for a change; they then begin again."""
    rnd = random.Random(seed)
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    on = lambda bit, name, code: [bytes([0xA5, 0x04, 0x29, bit]), (0xF0, name)] + code + [(name,)]
    x, y, line = rnd.randrange(8, 240), rnd.randrange(16, 40), rnd.randrange(8)
    named = lambda i, code: [("again%d" % i,)] + [part if isinstance(part, bytes) else part[:-1] + ((part[-1] + str(i)) if part[-1] != "stir" else "stir",) for part in code]
    reset = link(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20 AA"), ("ram",), h("95 00 CA"), (0xD0, "ram"),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        # every tile of the background is tile 1, whose lines are all full, wherever it is moved; sprite 0 is tile 2, with one line
        lda_sta(0x20, 0x2006), lda_sta(0, 0x2006), h("A9 01 A0 10"), ("names",), h("8D 07 20 CA"), (0xD0, "names"), h("88"), (0xD0, "names"),
        lda_sta(0, 0x2006), lda_sta(0, 0x2006), h("A9 F8"), ("oam",), h("9D 00 02 E8"), (0xD0, "oam"),
        lda_sta(y, 0x0200), lda_sta(2, 0x0201), lda_sta(0, 0x0202), lda_sta(x, 0x0203),
        lda_sta(0x40, 0x4017), lda_sta(0x1E, 0x2001), h("2C 02 20"), lda_sta(0x80, 0x2000),
        ("next",), h("A5 1A 4A 4A 4A 29 1E AA"), (0xBD, "loops"), h("85 1E"), (0xBD, "loops", 1), h("85 1F"),
        ("main",), h("A5 1A 85 1C 6C 1E 00"),
        ("stir",), h("A5 34 0A 90 02 49 1D 85 34 60")] + sum((named(i, code) + [(0x4C, "main")] for i, (code, _) in enumerate(TURNING)), [])
        + [("loops",)] + [(None, "again%d" % i) for i in rnd.sample(range(len(TURNING)), len(TURNING)) + [rnd.randrange(len(TURNING)) for _ in range(16 - len(TURNING))]])
    busy = []
    for i in range(3):
        busy += [h("A6 34"), ("b%d" % i,), h("CA"), (0xD0, "b%d" % i), h("A5 34 69") + bytes([rnd.randrange(256)]) + h("85 34")]
    again = 0xC000 + reset.index(h("A5 1A 4A 4A 4A 29 1E AA")) # "next"
    nmi = asm(0xD000, [
        h("08 48 8A 48 98 48 AD 02 20 A4 1B"), (0xF0, "first"), (0x4C, "nested"), ("first",), h("E6 1B E6 1A"),
        lda_sta(0, 0x2003), lda_sta(2, 0x4014), h("A2 01 8E 16 40 CA 8E 16 40 A0 08"),
        ("pad",), h("AD 16 40 4A 26 04 AD 17 40 4A 26 05 88"), (0xD0, "pad"),
        lda_sta(0, 0x2005), lda_sta(0, 0x2005),
        # the last hit is over, or X is 0; then the next one, and Y counts the turns
        h("A6 34"), ("old",), h("E8"), (0xF0, "over"), h("AD 02 20 29 40"), (0xD0, "old"), ("over",), h("86 37 A4 34"),
        ("hit",), h("2C 02 20"), (0x70, "seen"), h("88"), (0xD0, "hit"), h("E6 36"), (0x4C, "hit"), ("seen",), h("84 38 A5 1A 8D 05 20 8D 05 20")] + busy
        + on(0x80, "a", [h("A5 34 29 0F 8D 10 40 A5 34 8D 12 40 29 03 8D 13 40"), lda_sta(0x0F, 0x4015), lda_sta(0x1F, 0x4015)])
        + on(0x40, "b", [lda_sta(0x0F, 0x4015)])
        + on(0x10, "s", [h("A0") + bytes([rnd.randrange(10, 24)]) + h("A2 00"), ("long",), h("CA"), (0xD0, "long"), h("88"), (0xD0, "long")])
        + [h("A9 00 85 1B A5 1A 29 0F"), (0xD0, "out"), h("A2 FF 9A 4C") + bytes([again & 0xFF, again >> 8]),
           ("nested",), h("E6 50"), ("out",), h("68 A8 68 AA 68 28 40")])
    prg = bytearray(rnd.randrange(256) for _ in range(0x4000))
    assert len(reset) <= 0x200
    for at, code in ((0xC000, reset), (0xC200, bytes(rnd.randrange(256) for _ in range(16))), (0xD000, nmi), (0xFFFA, h("00 D0 00 C0 00 C0"))):
        prg[at - 0xC000:at - 0xC000 + len(code)] = code
    rows = bytearray(8)
    rows[line] = rnd.randrange(1, 256)
    return harness.ines(bytes(prg), (bytes(16) + b"\xFF" * 16 + bytes(rows) + bytes(8)).ljust(0x2000, bytes(1)))


START = 12
PIT, SLOPE, END, AIR, FAST = 8, 10, 12, 12, 0x3C
LATE = 68   # from this frame of the program on, the slope is an ordinary place: only good runs see it, and hardly any random one


def waiting_game(seed):
    """Loops that wait with a time limit: they count their turns with INX, DEX, INY or DEY and give up at 0. The NMI handler
    waits for the flag of sprite 0 to go and to come again, and the main loop waits for a byte that the handler changes.
    How far each came goes to $40 and up and into $34, which moves sprite 0. So the hit comes at any time, or never."""
    rnd = random.Random(seed)
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    COUNT = [(0xE8, 0xA2, 0x86), (0xCA, 0xA2, 0x86), (0xC8, 0xA0, 0x84), (0x88, 0xA0, 0x84)]  # the count, its start, its store

    def wait(name, at, look, back):
        step, start, store = rnd.choice(COUNT)
        first = [bytes([0xA6 if start == 0xA2 else 0xA4, 0x34])] if rnd.random() < 0.3 else [bytes([start, rnd.choice([0, 0, 1, 2, 0x7F, 0x80, 0xFF, rnd.randrange(256)])])]
        return first + [(name,), bytes([step]), (0xF0, name + "_")] + look + [(back, name), (name + "_",), bytes([store, at]), h("98 18 65 34 85 34 8A 18 65 34 85 34")]
    status = lambda: rnd.choice([[h("AD 02 20 29 40")], [h("AD 02 20 29 40 C9 00")], [h("A9 40 2C 02 20")]])
    reset = asm(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20 AA"), ("ram",), h("95 00 9D 00 02 CA"), (0xD0, "ram"), lda_sta(0x40, 0x4017),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        h("2C 02 20"), lda_sta(0x20, 0x2006), lda_sta(0, 0x2006), h("AA A0 04"), ("names",), h("8D 07 20 CA"), (0xD0, "names"), h("88"), (0xD0, "names"),
        lda_sta(0, 0x2005), lda_sta(0, 0x2005), lda_sta(0x1E, 0x2001), lda_sta(0x80, 0x2000),
        ("idle",), h("A5 1A 85 1B")] + wait("still", 0x40, [h("A5 1A C5 1B")], 0xF0) + [h("E6 35"), (0x4C, "idle")])
    nmi = asm(0xD000, [
        h("48 8A 48 98 48 E6 1A"), lda_sta(0, 0x2003), lda_sta(2, 0x4014), h("A2 01 8E 16 40 CA 8E 16 40 A0 08"),
        ("pad",), h("AD 16 40 4A 26 04 88"), (0xD0, "pad"), h("A2 3F"), ("busy",), h("8A 65 34 95 80 CA"), (0xD0, "busy")] + wait("gone", 0x41, status(), 0xD0) + wait("here", 0x42, status(), 0xF0) + wait("more", 0x43, status(), 0xF0)
        + [h("A5 34 45 04 29") + bytes([rnd.choice([0x1F, 0x3F, 0x7F, 0xFF])]) + h("8D 00 02 68 A8 68 AA 68 40")])
    prg = bytearray(rnd.randrange(256) for _ in range(0x4000))
    for at, code in ((0xC000, reset), (0xD000, nmi), (0xFFFA, h("00 D0 00 C0 00 D0"))):
        prg[at - 0xC000:at - 0xC000 + len(code)] = code
    return harness.ines(bytes(prg), bytes([255] * 0x2000))


def odd_game():
    """Code that is nearly what the tools look for. A stirred number whose jump goes on to another place, as far into its 8 KiB as
    the loop would begin; a count that isn't what ends its loop, and goes past 0; a store with an index past $FFFF, into RAM;
    and two whose first read, in the page before, is of $2002 or a pad."""
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    reset = asm(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20 AA"), ("ram",), h("95 00 CA"), (0xD0, "ram"), lda_sta(0x40, 0x4017),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"), lda_sta(0x80, 0x2000), h("4C 00 C1")])
    idle = asm(0xC100, [h("A5 1A"), ("same",), h("C5 1A"), (0xF0, "same"), h("E6 36 A0 0A A2 02"), ("count",), h("CA A5 36"), (0xD0, "count"), h("86 37 84 38 4C 00 C8")])
    nmi = asm(0xD000, [
        h("48 8A 48 98 48 E6 1A A9 00 85 36 A2 12 9D F0 3F AD 02 20 85 40 A2 80 A5 1A 9D 80 FF"),
        h("A2 01 8E 16 40 CA 8E 16 40 A2 26 9D F0 40 A0 08"), ("pad",), h("AD 16 40 4A 26 04 88"), (0xD0, "pad"), h("68 A8 68 AA 68 40")])
    prg = bytearray(b"\xEA" * 0x4000)
    for at, code in ((0xC000, reset), (0xC100, idle), (0xC800, h("A5 30 65 31 85 31 4C 00 E8")), (0xD000, nmi), (0xE800, h("E6 33 A5 33 85 30 4C 00 C1")), (0xFFFA, h("00 D0 00 C0 00 C0"))):
        prg[at - 0xC000:at - 0xC000 + len(code)] = code
    return harness.ines(bytes(prg), bytes(0x2000))


def walker(long=False, wind=False, gate=False, rests=False, paints=False, draws=False):
    """`long`: in column 5 at full speed the program does so much that nobody needs that the frame doesn't end in time.
    `wind`: $14 changes in every frame by the place and the speed before it, whatever the input is, and helps in column 6.
    `gate`: a step takes TURNS[n] + $15 turns of a long loop, where n is the time - 6 * the place. For a run that is far
    ahead TURNS has -1. The routine for the sound, which comes first, sets $15 to 2 for it, and to 1 for all others.
    `rests`: it does nothing in every second frame, and doesn't read the pads there.
    `paints`: each frame reads a byte of the memory for tiles, of a nametable and of the cartridge's RAM, two of that, stirs $17 with them,
    and then puts others there, which hang on the input. The tiles are in memory that can be written.
    `draws`: the main loop adds $1A to $34 until the interrupt comes, and one number in eight makes the player faster."""
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    reset = asm(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20 AA"), ("ram",), h("95 00 CA"), (0xD0, "ram"),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        lda_sta(0x40, 0x4017), lda_sta(0x90, 0x2000), ("idle",), *draws * [h("A5 1A 65 34 85 34")], (0x4C, "idle")])
    there = lambda high: h("AD 02 20 A5 1A 29 03 09") + bytes([high]) + h("8D 06 20 A9 22 8D 06 20") # the same address for all inputs
    ahead = h("A5 11 0A 85 16 0A 65 16 85 16 A5 1A 38 E5 16 AA")
    far = [n < 5 or n > 247 for n in range(256)]
    # $04 the pad, A in bit 7 and Right in bit 0; $10/$11 the place, $12 the speed, $13 frames left in the air, $20 dead
    nmi = asm(0xD000, [
        h("48 8A 48 98 48 AD 02 20 E6 1A"), *rests * [h("A5 1A 4A"), (0xB0, "out")], lda_sta(0, 0x2003), lda_sta(2, 0x4014),
        h("A2 01 8E 16 40 CA 8E 16 40 A0 08"), ("pad",), h("AD 16 40 4A 26 04 88"), (0xD0, "pad"),
        *wind * [(0x20, "wind")], *gate * [(0x20, "sound")], (0x20, "move"), (0x20, "slope"), *paints * [(0x20, "paint")], *(not gate) * [(0x20, "sound")], ("out",), h("68 A8 68 AA 68 40"),
        ("move",), *gate * [
            ahead, h("BD 00 D8 18 65 15 AA A5 18"), ("turn",), h("49 FF" * 58 + "18 69 01 CA"), (0xD0, "turn"), h("85 18")],
        h("A5 20"), (0xD0, "done"),
        h("A5 04 29 01"), (0xF0, "slow"), h("A5 12 C9 40"), (0xB0, "step"), h("18 69 03 85 12"), (0x4C, "step"),
        ("slow",), h("A5 12"), (0xF0, "step"), h("C6 12"),
        ("step",), *draws * [h("A5 34 29 07"), (0xD0, "drawn"), h("E6 12"), ("drawn",)], h("18 A5 10 65 12 85 10 A5 11 69 00 85 11"),
        h("A5 13"), (0xF0, "ground"), h("C6 13"), (0x4C, "air"),
        ("ground",), h("A5 04"), (0x10, "air"), h("A9") + bytes([AIR]) + h("85 13 46 12"),
        ("air",), h("A5 11 C9") + bytes([PIT]), (0xD0, "done"), h("A5 13"), (0xD0, "done"), h("E6 20"),
        ("done",), h("60"),
        ("slope",), h("A5 11 C9") + bytes([SLOPE]), (0x90, "flat"), h("A5 12 C9") + bytes([FAST]), (0x90, "flat"),
        h("A5 1A C9") + bytes([LATE]), (0xB0, "flat"),
        h("18 A5 10 69 40 85 10 A5 11 69 00 85 11"), ("flat",), h("60"),
        *paints * [
            ("paint",), h("A5 12 65 04 85 19"), *(there(high) + h("AD 07 20 AD 07 20 45 17 85 17") + there(high) + h("E6 19 A5 19 8D 07 20") for high in (0x00, 0x20)),
            h("A5 1A 29 07 AA BD 00 60 18 65 17 5D 00 7F 85 17 A5 19 9D 00 60 0A 9D 00 7F"), lda_sta(0, 0x2006), lda_sta(0, 0x2006), h("60")],
        ("sound",)] + gate * [ahead, h("BD 00 D9 85 15")] + long * [h("A5 11 C9 05"), (0xD0, "short"), h("A5 12 C9") + bytes([FAST]), (0x90, "short"),
        h("A2 20 A0 00"), ("long",), h("88"), (0xD0, "long"), h("CA"), (0xD0, "long"), ("short",)] + [
        h("A2 0F"), ("s",), h("B5 70 65 1A 95 70 CA"), (0x10, "s"), h("60"),
        ("wind",), h("A5 11 C9 06"), (0xD0, "calm"), h("A5 14 29 C0"), (0xD0, "calm"), h("18 A5 10 69 10 85 10 A5 11 69 00 85 11"),
        ("calm",), h("A2 0A"), ("gust",), h("18 A5 14 65 12 45 10 85 14 CA"), (0xD0, "gust"), h("60")])
    prg = bytearray(b"\xEA" * 0x4000)
    turns = bytes(255 if there else n & 3 for n, there in enumerate(far)), bytes(1 + there for there in far)
    for at, code in ((0xC000, reset), (0xD000, nmi), (0xD800, turns[0]), (0xD900, turns[1]), (0xFFFA, h("00 D0 00 C0 00 C0"))):
        prg[at - 0xC000:at - 0xC000 + len(code)] = code
    return harness.ines(bytes(prg), b"" if paints else bytes(0x2000))


WALL, HIGH = 40, 20 # who comes to this place has to be so high, and only places 8 to 19 lead up


def wall():
    """Right and Left move by one place, A up by one step where there is a ladder. Without the height nobody gets past the wall, and
    who stands there has to go back 20 places first. $12 and $14 are stirred by the pad, so that no two ways are the same."""
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    reset = asm(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20 AA"), ("ram",), h("95 00 CA"), (0xD0, "ram"),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        lda_sta(0x40, 0x4017), lda_sta(0x90, 0x2000), ("idle",), (0x4C, "idle")])
    # $04 the pad, A in bit 7, Left and Right in bits 1 and 0; $10 the place, $13 the height
    nmi = asm(0xD000, [
        h("48 8A 48 98 48 AD 02 20 E6 1A"), lda_sta(0, 0x2003), lda_sta(2, 0x4014),
        h("A2 01 8E 16 40 CA 8E 16 40 A0 08"), ("pad",), h("AD 16 40 4A 26 04 88"), (0xD0, "pad"),
        h("A5 04"), (0x10, "walk"), h("A5 10 C9 08"), (0x90, "done"), h("C9 14"), (0xB0, "done"), h("A5 13 C9 3F"), (0xB0, "done"), h("E6 13"), (0x4C, "done"),
        ("walk",), h("4A"), (0xB0, "right"), h("4A"), (0x90, "done"), h("A5 10"), (0xF0, "done"), h("C6 10"), (0x4C, "done"),
        ("right",), h("A5 10 C9") + bytes([WALL]), (0xD0, "free"), h("A5 13 C9") + bytes([HIGH]), (0x90, "done"), ("free",), h("E6 10"),
        ("done",), h("18 A5 12 65 04 2A 85 12 65 14 85 14 68 A8 68 AA 68 40")])
    prg = bytearray(b"\xEA" * 0x4000)
    for at, code in ((0xC000, reset), (0xD000, nmi), (0xFFFA, h("00 D0 00 C0 00 C0"))):
        prg[at - 0xC000:at - 0xC000 + len(code)] = code
    return harness.ines(bytes(prg), bytes(0x2000))


def room(i):
    return len(i) if isinstance(i, bytes) else 0 if len(i) == 1 else 2 if i[0] is None or i[0] & 0x1F == 0x10 else 3


def link(org, items):
    """As asm, with addresses as data, (None, "name"), and a number to add to one."""
    places, at, out = {}, org, b""
    for i in items:
        if len(i) == 1 and not isinstance(i, bytes): places[i[0]] = at
        at += room(i)
    for i in items:
        if isinstance(i, bytes): out += i
        elif len(i) > 1:
            to = places[i[1]] + (i[2] if len(i) > 2 else 0)
            if i[0] is not None and i[0] & 0x1F == 0x10:
                far = to - org - len(out) - 2
                assert -128 <= far < 128, i
                out += bytes([i[0], far & 0xFF])
            else: out += bytes([i[0]] * (i[0] is not None)) + bytes([to & 0xFF, to >> 8])
    return out


def busy_game(seed):
    """A program of made-up routines, for what tools/route/slice.h has to understand: calls and tail jumps, loops that end
    at the top or at the bottom, tables of routines behind a call, RTS as a jump, a routine that returns for its caller,
    the stack as a place to keep things, flags as results, pointers, tables in the program, instructions as data, and an
    instruction inside another. $20 to $3F are its variables, $0300 to $033F an array. The question is about $20 to $22."""
    rnd = random.Random(seed)
    routines, tables, names, held = 12, [], ("n%d" % i for i in range(100000)), [0]
    gives = {r for r in range(3, routines - 1) if rnd.random() < 0.3}  # these may return for their callers
    size = lambda items: sum(room(i) for i in items)
    callee = lambda r: "r%d" % rnd.choice([t for t in range(r + 1, routines) if not (held[0] and t in gives)])
    var = lambda: 0x20 + rnd.randrange(32)
    load = lambda: bytes([0xA5, rnd.choice([var(), var(), var(), 0x04, 0x1A])])
    store = lambda: bytes([0x85, var()])

    def value():
        return rnd.choice([load, load, lambda: bytes([0xA9, rnd.randrange(256)]), lambda: b"\xA6" + load()[1:] + h("BD 00 C1"),
                           lambda: load() + h("29 3F AA BD 00 03"), lambda: load() + h("29 3F A8 B9 00 03")])()

    def unless(name):
        """A test, and a branch to `name` if it fails."""
        test, branch = rnd.choice([(bytes([0x29, 1 << rnd.randrange(8)]), (0xF0, 0xD0)), (bytes([0xC9, rnd.randrange(256)]), (0x90, 0xB0)), (h("49 5A"), (0x10, 0x30))])
        return [load() + test, (rnd.choice(branch), name)]

    def sums(depth, r):
        return [value() + bytes([rnd.choice([0x18, 0x38]), rnd.choice([0x65, 0xE5, 0x45, 0x25, 0x05]), var()]) + store()]

    def counts(depth, r):
        return [bytes([rnd.choice([0xE6, 0xC6, 0x06, 0x46, 0x26, 0x66]), var()])]

    def itself(depth, r):
        """A byte of its own program."""
        return [(0xAD, "r%d" % rnd.randrange(routines), rnd.randrange(4)), store()]

    def points(depth, r):
        return [h("A9 00 85 06 A9 03 85 07") + load() + h("29 3F A8") + load() + h("91 06")]

    def inside(depth, r):
        """Two ways to one store. One runs through a BIT whose operand is the other's instruction."""
        a, b = next(names), next(names)
        return unless(a) + [bytes([0xA9, rnd.randrange(256), 0x2C]), (a,), bytes([0xA9, rnd.choice([rnd.randrange(32), rnd.randrange(128, 256)])]), (b,), store()]

    def holding(depth, r):
        held[0] += 1
        body = some(depth, r, 2)
        held[0] -= 1
        return body

    def flags(depth, r):
        return [load() + h("C9 80 08")] + holding(depth, r) + [h("28 A9 00 2A") + store()]

    def keeps(depth, r):
        return [value() + h("48")] + holding(depth, r) + [h("68") + store()]

    def loops(depth, r):
        a, b, n, body = next(names), next(names), bytes([0x40 + 3 * r + depth - 1]), some(depth, r, 2)
        first = [load() + h("29 03 85") + n, (a,)]
        if rnd.random() < 0.5 or size(body) > 90:
            return first + [b"\xA5" + n + h("D0 03"), (0x4C, b)] + body + [b"\xC6" + n, (0x4C, a), (b,)]
        return first + body + [b"\xC6" + n, (0x10, a)]

    def either(depth, r):
        a, b, yes, no = next(names), next(names), some(depth, r, 2), some(depth, r, 2)
        if size(yes) > 100:
            return unless(a + "t") + [(0x4C, a + "u"), (a + "t",), (0x4C, a), (a + "u",)] + yes + [(0x4C, b), (a,)] + no + [(b,)]
        return unless(a) + yes + rnd.choice([[(0x4C, b), (a,)] + no + [(b,)], [(a,)]])

    def calls(depth, r):
        to, a = callee(r), next(names)
        return rnd.choice([[(0x20, to)], [(0x20, to), (0x90, a), b"\xE6" + load()[1:].replace(b"\x04", b"\x30").replace(b"\x1A", b"\x31"), (a,)], [value(), (0x20, to), store()]])

    def chooses(depth, r):
        """One of four routines, by a table: behind a call that takes its own return address, or with RTS."""
        if len(tables) == 12:
            return []
        to = [callee(r) for _ in range(4)]
        go, on, form = next(names), next(names), rnd.randrange(2)
        tables.append((go + "t", to, form))
        if form:
            return [(0x20, go), (0x4C, on), (go,), load() + h("29 03 0A AA"), (0xBD, go + "t", 1), h("48"), (0xBD, go + "t"), h("48 60"), (on,)]
        return [(0x20, go), (0x4C, on), (go,), load() + h("29 03"), (0x20, "pick"), (go + "t",)] + [(None, t) for t in to] + [(on,)]

    def gives_up(depth, r):
        """In some frames the routine's caller doesn't come back either."""
        a = next(names)
        return unless(a) + [h("68 68 60"), (a,)]

    def some(depth, r, most):
        out, kinds = [], [sums] * 5 + [counts] * 2 + [points, inside, itself]
        if depth < 3: kinds += [flags, keeps, keeps, loops, loops, either, either, either]
        if r + 1 < routines: kinds += [calls, calls, chooses]
        for _ in range(rnd.randrange(1, most + 1)): out += rnd.choice(kinds)(depth + 1, r)
        return out

    code = []
    for r in range(routines):
        code += [("r%d" % r,)] + some(0, r, 5)
        if r in gives: code += gives_up(1, r)
        on = [t for t in range(r + 1, routines) if t not in gives]
        code += some(0, r, 3) + [(0x4C, "r%d" % rnd.choice(on)) if on and rnd.random() < 0.3 else h("60")]
    code += [("pick",), h("0A A8 68 85 08 68 85 09 C8 B1 08 85 0A C8 B1 08 85 0B 6C 0A 00")]
    for name, to, form in tables:
        if form: code += [(name,)] + [(None, t, -1) for t in to]
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    reset = [h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20 AA"), ("ram",), h("8A 95 00 9D 00 03 E8"), (0xD0, "ram"),
             ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
             lda_sta(0x40, 0x4017), lda_sta(0x90, 0x2000), ("idle",), (0x4C, "idle")]
    nmi = [h("48 8A 48 98 48 AD 02 20 E6 1A"), lda_sta(2, 0x4014), h("A2 01 8E 16 40 CA 8E 16 40 A0 08"),
           ("pad",), h("AD 16 40 4A 26 04 88"), (0xD0, "pad"), (0x20, "r0"), (0x20, "r1"), (0x20, "r2"), h("68 A8 68 AA 68 40")]
    prg = bytearray(rnd.randrange(256) for _ in range(0x4000))
    for at, items in ((0xC200, reset), (0xC300, nmi + code), (0xFFFA, [h("00 C3 00 C2 00 C2")])):
        part = link(at, items)
        assert at + len(part) <= (0xFFFA if at < 0xFFFA else 0x10000)
        prg[at - 0xC000:at - 0xC000 + len(part)] = part
    return harness.ines(bytes(prg), bytes(0x2000))


def frame(state, right, jump):
    x, v, air = state
    if right:
        v += 3 if v < 0x40 else 0
    elif v:
        v -= 1
    x += v
    if air:
        air -= 1
    elif jump:
        air, v = AIR, v >> 1
    if x >> 8 == PIT and not air:
        return None
    return (x + 0x40 if x >> 8 >= SLOPE and v >= FAST else x, v, air)


def fewest():
    """The fewest frames to the end, by trying everything. That is before LATE."""
    n = 0
    for layer in layers_of_all():
        if any(places >> (END << 8) for places in layer.values()): return n
        n += 1


def layers_of_all():
    """What `frame` makes of all inputs, layer by layer: for each speed and time in the air one number, whose bits are the places."""
    layer, below = {(0, 0): 1}, lambda room: (1 << (room << 8)) - 1
    while True:
        yield layer
        after = collections.defaultdict(int)
        for (v, air), places in layer.items():
            for w in (v + 3 if v < 0x40 else v, v - 1 if v else 0):
                for jump in ((0, 1) if not air else (0,)):
                    to, fly, speed = places << w, max(air - 1, 0), w
                    if jump: fly, speed = AIR, w >> 1
                    if not fly: to &= ~(below(PIT + 1) ^ below(PIT))
                    if speed >= FAST: to = to & below(SLOPE) | to >> (SLOPE << 8) << (SLOPE << 8) + 0x40
                    if to: after[speed, fly] |= to
        layer = after


class Fewest:
    """The class's `best`, counted when somebody asks for it. A test may have another one."""
    def __get__(self, test, its_class):
        its_class.best = fewest()
        return its_class.best


QUESTION = """
rom    = walker.nes
start  = start.pads
inputs = R - R+A A             # two buttons matter
let x  = word(0x10, 0x11)
score  = x + ram[0x12] * 4
goal   = ram[0x11] >= 12
dead   = ram[0x20] == 1
"""

OWN = """/* one frame of the game in tests/test_route.py: its routines for the player and the slope, and the rest by hand */
FN u32 lift_step(Ctx *c) {
    u32 v = 0;
    for (u32 i = 0; i < 8u; i++) v = v << 1 | (c->pad[0] >> i & 1u);
    c->s->ram[4] = (u8)v;
    c->s->ram[0x1A]++;
    const u32 e = rt_call(c, 0x%04Xu);
    return e ? e : rt_call(c, 0x%04Xu);
}
"""


class RouteSourceTests(unittest.TestCase):
    def test_frequent_branch_into_split_instruction(self):
        """A high profile count cannot make the next bank known at translation time."""
        with tempfile.TemporaryDirectory() as d:
            rom = Path(d) / 'game.nes'
            for target, load in ((0x1FFF, 'A9 01'), (0x1FFE, 'AD 00 02')):
                code = bytearray(b'\xea' * 0x4000)
                code[0x1FF0:0x1FF3] = bytes([0xD0, target - 0x1FF2, 0x60])
                code[target:0x2001] = bytes.fromhex(load)
                rom.write_bytes(harness.ines(code))
                g = lift.Game(str(rom))
                self.assertIsNone(g.decode(target))
                pc = 0x8000 + target
                seen = {(0x1FF0, 0x9FF0): 128, (0x1FF2, 0x9FF2): 1, (target, pc): 127}
                for once in (False, True):
                    t = translate.Translator(g, seen, once=once)
                    t.run()
                    block, _ = t.text[0x1FF0, 0x9FF0]
                    self.assertIn("LEAVE(0x%04Xu);" % pc, " ".join(block))
                    self.assertNotIn((target, pc), t.text)

    def test_fast_loop_scan_includes_every_possible_end(self):
        """Compare with decoding every byte, including operands and the ends of banks."""
        with tempfile.TemporaryDirectory() as d:
            rom = Path(d) / 'game.nes'
            rom.write_bytes(walker())
            g = lift.Game(str(rom))
            prg = bytearray(g.prg)
            prg[0x1000:0x1800] = bytes(range(256)) * 8
            prg[0x1FF8:0x2000] = bytes.fromhex('CA D0 FD 4C F8 9F D0 4C')
            g.prg = bytes(prg)
            for sliced in (False, True):
                g.sliced, g.waits_of = sliced, (None, None)
                fast = g.waits()
                self.assertTrue(any(fast))
                g.waits_of = (None, None)
                with unittest.mock.patch.object(lift, 'LOOP_END', re.compile(b'.', re.S)):
                    self.assertEqual(g.waits(), fast)

    def test_translate_only_marks_loops_at_executed_addresses(self):
        with tempfile.TemporaryDirectory() as d:
            rom = Path(d) / 'game.nes'
            rom.write_bytes(walker())
            g = lift.Game(str(rom))
            code, marks = bytearray(g.prg), bytearray(len(g.prg))
            code[0x102:0x105] = bytes.fromhex('4C 00 81')
            code[0x112:0x114] = bytes.fromhex('D0 FC')
            marks[0x102], marks[0x112] = lift.LOOK, lift.COUNT
            g.prg, g.marks = bytes(code), bytes(marks)
            seen = {(0x112, 0x8112): 2, (0x112, 0xC112): 3}
            branch = set(range(0x110, 0x114))
            self.assertEqual(translate.Translator(g, seen).idle, branch)
            seen[0x102, 0x8102] = 1
            jump = set(range(0x100, 0x105))
            self.assertEqual(translate.Translator(g, seen).idle, jump | branch)
            self.assertEqual(translate.Translator(g, seen, plain=True).idle, jump)

    def test_no_names_that_the_card_s_language_keeps(self):
        """The card compiles the same headers as OpenCL C, which keeps more words than C. The suite has no card to find out.
        https://registry.khronos.org/OpenCL/specs/3.0-unified/html/OpenCL_C.html#keywords"""
        kept = "half quad complex imaginary generic pipe uniform read_only write_only read_write event_t sampler_t".split()
        kept += [t + n for t in "bool char uchar short ushort int uint long ulong half float double quad".split() for n in ("2", "3", "4", "8", "16")]
        spaces = "kernel global local constant private".split()
        for name in ("machine.h", "plain.h", "clock.h", "mmc3.h", "layer.h", "lifted.h"):
            with open(os.path.join(ROUTE, name)) as f:
                code = re.sub(r'/\*.*?\*/|"[^"\n]*"', " ", f.read(), flags=re.S)
            code = "\n".join(line for line in code.split("\n") if not line.startswith("#"))
            self.assertEqual(sorted(set(re.findall(r"\w+", code)) & set(kept + spaces)), [], name)


CHOICE = """/* layers of children by hand, through choose() in beam.c: "number width", then "score key niche" for each; prints who goes on */
#define main beam_main
#include "beam.c"
#undef main
int main(int argc, char **argv) {
    enum { MOST = 70000 };
    static Child child[MOST];
    static Pick pick[MOST];
    Choice q = {0};
    unsigned n, width, score, key, niche, threads_ = (unsigned)atoi(argv[1]);
    threads = threads_; inputs = 1;
    q.child = child; q.quota = 2;
    q.a = room(MOST * sizeof(Cand)); q.b = room(MOST * sizeof(Cand)); q.win = room(MOST);
    q.place = room(2 * PARTS * sizeof(size_t)); q.to = room(2 * sizeof(size_t)); q.keys = room(MOST * 8);
#if SEEK_SHARE
    q.had = room(HAD_SLOTS * sizeof(u64));
#else
    q.quota = (u32)atoi(argv[2]);
#endif
    while (scanf("%u %u", &n, &width) == 2) {
        for (unsigned i = 0; i < n; i++) {
            if (scanf("%u %u %u", &score, &key, &niche) != 3) return 2;
            child[i].key[0] = i; child[i].key[1] = key; child[i].score = (i32)score; child[i].info = niche & 0xFFFFu;
#if SEEK_SHARE
            child[i].niche = niche;
#endif
        }
        q.n = n;
        const size_t m = choose(&q, pick, width);
        for (size_t i = 0; i < m; i++) printf("%u ", pick[i].parent);
        printf("\\n");
    }
    if (team.count) finish_team();
    return 0;
}
"""


def quota_out(states, width, quota):
    """Order by score and upper key. If the next rank would be split, none of that rank advances."""
    def best(group, count):
        rank = lambda i: states[i][:2]
        ordered = sorted(group, key=rank, reverse=True)
        if len(ordered) <= count: return ordered
        return [i for i in ordered[:count] if rank(i) > rank(ordered[count])]
    if len(states) <= width: return list(range(len(states)))
    if not quota: return sorted(best(range(len(states)), width))
    groups = collections.defaultdict(list)
    for i, state in enumerate(states): groups[state[2]].append(i)
    first = {i for group in groups.values() for i in best(group, quota)}
    won = best(first, width)
    if len(won) < width:
        won += best(set(range(len(states))) - first, width - len(won))
    return sorted(won)


def share_out(states, had, width, quota, share):
    """Which of (score, key, niche) go on: layer.h says how. `had` counts the states of each niche in earlier layers."""
    if len(states) <= width: return list(range(len(states)))
    niches = {}
    for i, s in enumerate(states): niches.setdefault(s[2] & 0xFFFF, []).append(i)
    rank = lambda i: states[i][:2]
    offered = lambda g, k: max(0, min(quota << k, (share << k) - max(had.get(states[i][2], 0) for i in g)))
    def best(some, n):
        """The best n of them, but none of several equal ones if not all fit."""
        some = sorted(some, key=rank, reverse=True)
        return some if len(some) <= n else [i for i in some[:n] if rank(i) > rank(some[n])]
    level = next(k for k in range(32) if sum(min(len(g), offered(g, k)) for g in niches.values()) >= width)
    first = [i for g in niches.values() for i in best(g, offered(g, level - 1) if level else 0)]
    last = [i for g in niches.values() for i in best(g, offered(g, level)) if i not in first]
    won = first
    for more in (last, [i for i in range(len(states)) if i not in first + last]): won = won + best(more, width - len(won))
    return sorted(won)


class RouteCacheTests(unittest.TestCase):
    def setUp(self):
        harness.need_c()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / 'walker.nes').write_bytes(walker())
        route.write_pads(self.root / 'start.pads', [(0, 0)] * START)
        self.learn = self.root / 'learn.pads'
        route.write_pads(self.learn, [(0, 0)] * (START + 6))
        self.args = self.root / 'q.txt'
        self.args.write_text(QUESTION + 'learn = learn.pads\nignore = auto\nwidth = 300\n')
        env = unittest.mock.patch.dict(os.environ, ROUTE_CACHE=str(self.root / 'cache'), ROUTE_FORM='')
        env.start()
        self.addCleanup(env.stop)

    def build(self, gpu=False):
        q = route.Question(str(self.args))
        q.gpu = gpu
        with unittest.mock.patch.object(subprocess, 'run', wraps=subprocess.run) as calls:
            b = route.Build(q)
            b.lock.close()
        trials = [args[0] for args, _ in calls.call_args_list if '--ways' in args[0]]
        self.assertTrue(all('--cover' in c and '--carried' in c for c in trials))
        folder = Path(b.dir)
        results = [q.carried, (folder / 'blocks.inc').read_bytes(), Path(b.image).read_bytes()]
        return folder, results, len(trials)

    def test_one_profile_and_no_card_on_cpu(self):
        folder, original, count = self.build()
        self.assertEqual(count, 1)
        self.assertFalse((folder / 'card').exists())
        self.assertFalse((folder / 'tries.once').exists())
        with unittest.mock.patch.object(translate.Translator, 'run', side_effect=AssertionError('retranslated')):
            self.assertEqual(self.build(), (folder, original, 0))
        self.assertEqual(self.build(gpu=True), (folder, original, 1))
        self.assertTrue((folder / 'card' / 'blocks.inc').is_file())
        self.assertTrue((folder / 'tries.once').is_file())
        self.assertEqual(self.build(gpu=True), (folder, original, 0))
        self.assertEqual(self.build(), (folder, original, 1))

    def test_changed_movie_and_cartridge_in_the_same_paths(self):
        folder, original, _ = self.build()
        route.write_pads(self.learn, [(0, 0)] * START + [(1, 0)] * 6)
        new, _, count = self.build()
        self.assertEqual((new, count), (folder, 1))
        (self.root / 'walker.nes').write_bytes(walker(wind=True))
        new, changed, count = self.build()
        self.assertEqual(count, 1)
        self.assertNotEqual(new, folder)
        self.assertNotEqual(changed[-1], original[-1])

    def test_missing_or_damaged_profile_and_translation(self):
        folder, original, _ = self.build()
        for name in ('tries.cover', 'tries.carried', 'tries.key', 'blocks.inc', 'lifted.bin', 'blocks.key'):
            with self.subTest(file=name):
                path = folder / name
                saved = path.read_bytes()
                if name.endswith('.key'): path.unlink()
                else: path.write_bytes(bytes([saved[0] ^ 1]) + saved[1:])
                self.assertEqual(self.build(), (folder, original, int(name.startswith('tries.'))))
                self.assertEqual(path.read_bytes(), saved)


class RouteTests(unittest.TestCase):
    best = Fewest()

    @classmethod
    def setUpClass(cls):
        harness.need_c()
        cls.dir = tempfile.TemporaryDirectory()
        cls.meets = [] # how many places to wait at the machines had

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def path(self, name):
        return os.path.join(self.dir.name, name)

    def theirs(self, rom, pads, phase=(0, 0)):
        """RAM at the start of every vertical blank, from `ratnes`."""
        cmds = "".join("step_n 1 %02x %02x\npeek 0000 2048\n" % p for p in pads) + "quit\n"
        res = subprocess.run([harness.RATNES, "pipe", rom, "--power-on-dot-offset", str(phase[0]), "--power-on-get-first", str(phase[1])], input=cmds.encode(), capture_output=True, timeout=300)
        lines = [l for l in res.stdout.decode().splitlines() if l.startswith("ok peek")]
        self.assertEqual(len(lines), len(pads), res.stdout[-300:])
        return b"".join(bytes.fromhex(l.split()[3]) for l in lines)

    # -- the machine

    def machine(self, image, seed, phase=(0, 0)):
        """replay.c for one image, with the interpreter and with translated code in both of its forms, against `ratnes`."""
        d = tempfile.mkdtemp(prefix="machine", dir=self.dir.name)
        at = lambda n: os.path.join(d, n)
        with open(at("g.nes"), "wb") as f:
            f.write(image)
        given = inputs(seed)
        with open(at("g.pads"), "w") as f:
            f.write("".join("%02X %02X\n" % p for p in given))
        with open(at("one"), "w") as f:
            f.write("00 00\n")
        with open(at("way"), "w") as f:
            f.write("way\n" + "".join("%02X %02X\n" % p for p in given))
        with open(at("g.ram"), "wb") as f:
            f.write(self.theirs(at("g.nes"), given, phase))
        g = lift.Game(at("g.nes"), ram_code=True, phase=phase, wram=True)
        with open(at("spec.h"), "w") as f:
            f.write(g.spec())
        with open(at("rom.bin"), "wb") as f:
            f.write(g.image())
        build = lambda name, *flags: subprocess.run(["cc", "-O2", "-w", "-I" + d, "-I" + ROUTE, *flags, "-o", at(name), os.path.join(ROUTE, "replay.c")], check=True)
        build("plain", "-DCOVER")
        out = subprocess.run([at("plain"), at("rom.bin"), at("g.pads"), "--compare", at("g.ram"), "--cover", at("cover")], capture_output=True, text=True, timeout=300)
        self.assertIn("%d frames equal" % FRAMES, out.stdout, "seed %d" % seed)
        self.assertIn(" 0.0 % of them translated", out.stdout)
        t = translate.Translator(g, translate.seen_in(at("cover"), len(g.prg)))
        t.run()
        t.write(at("blocks.inc"))
        with open(at("lifted.bin"), "wb") as f:
            f.write(g.image() + t.index())
        build("fast", "-DRT_LIFTED")
        out = subprocess.run([at("fast"), at("lifted.bin"), at("g.pads"), "--compare", at("g.ram"), "--forks", "3"], capture_output=True, text=True, timeout=300)
        self.assertIn("%d frames equal" % FRAMES, out.stdout, "seed %d, translated" % seed)
        share = float(re.search(r"([\d.]+) % of them", out.stdout).group(1))
        self.assertGreater(share, 5.0)
        self.assertLessEqual(share, 100.0)
        # the form for a graphics card, whose lanes wait for each other at some places
        subprocess.run([at("plain"), at("rom.bin"), at("one"), "--ways", at("way"), "--cover", at("cover"), "--once", at("once")], check=True, capture_output=True, timeout=300)
        t = translate.Translator(g, translate.seen_in(at("cover"), len(g.prg)), 200, once=True)
        t.run()
        with open(at("once"), "rb") as f:
            t.keep(0.9999, 2000, f.read())
        t.write(at("blocks.inc"))
        with open(at("card.bin"), "wb") as f:
            f.write(g.image() + t.index())
        build("card", "-DRT_LIFTED", "-DRT_CARD=1", "-DRT_MEETS=%d" % t.meets, "-DRT_STORE=%d" % (len(t.text) + 1))
        out = subprocess.run([at("card"), at("card.bin"), at("g.pads"), "--compare", at("g.ram"), "--forks", "3"], capture_output=True, text=True, timeout=300)
        self.assertIn("%d frames equal" % FRAMES, out.stdout, "seed %d, translated for a card" % seed)
        self.assertLessEqual(float(re.search(r"([\d.]+) % of them", out.stdout).group(1)), 100.0)
        self.meets.append(t.meets)
        return g

    def test_the_clock_is_that_of_ratnes(self):
        for seed in range(4):
            self.machine(game(seed), seed, (seed % 3, seed // 2 % 2))

    def test_replay_a_branch_into_the_last_byte_of_a_bank(self):
        # BNE to $DFFF. Fetch the operand of LDA from $E000, then update RAM.
        code = bytearray(b'\xea' * 0x4000)
        code[0x1FF0:0x1FF5] = bytes.fromhex('78 A9 01 D0 0A')
        code[0x1FFF:0x2006] = bytes.fromhex('A9 05 E6 07 4C F1 DF')
        code[-6:] = bytes.fromhex('F0 DF F0 DF F0 DF')
        self.machine(harness.ines(code), 0)

    def test_the_picture_is_that_of_ratnes(self):
        for seed in range(4):
            self.machine(split_game(seed), seed, (seed % 3, seed // 2 % 2))

    def test_the_sound_chip_s_counters_are_those_of_ratnes(self):
        # in 33 and 48 a sample comes in the last cycle of a branch just as the vertical blank begins
        for seed in (0, 1, 2, 3, 4, 5, 6, 7, 33, 48):
            self.machine(heard_game(seed), seed, (seed % 3, seed // 2 % 2))

    def test_reads_where_nothing_answers_are_those_of_ratnes(self):
        # in 7 a sample's byte comes in the very cycle in which the channel needs it
        for seed in range(10):
            self.machine(open_game(seed), seed, (seed % 3, seed // 2 % 2))

    def test_loops_with_a_time_limit_are_those_of_ratnes(self):
        for seed in range(8):
            self.assertTrue(set(lift.COUNTED.values()) & set(self.machine(waiting_game(seed), seed, (seed % 3, seed // 2 % 2)).waits()))

    def test_code_that_looks_like_something_else(self):
        for seed in range(2):
            self.machine(odd_game(), seed, (seed, seed))

    def test_the_board_s_interrupts_are_those_of_ratnes(self):
        for seed in range(16):
            self.machine(counted_game(seed), seed, (seed % 3, seed // 2 % 2))

    def test_reads_while_the_picture_is_drawn_are_those_of_ratnes(self):
        for seed in range(16):
            self.machine(counted_game(seed, reads=True), seed, (seed % 3, seed // 2 % 2))

    def lift_with_a_clock(self, image, seed, begin=60):
        """clock.h for one image, against `ratnes`: from the state of the whole machine after `begin` frames on, once with the
        interpreter, once with the marks at waiting loops taken away, once with translated code and forks. The marks."""
        given = inputs(seed)
        name = "c%d" % len(os.listdir(self.dir.name))
        with open(self.path(name + ".nes"), "wb") as f:
            f.write(image)
        ram = self.theirs(self.path(name + ".nes"), given)
        for part, frames in (("start", given[:begin]), ("rest", given[begin:])):
            with open(self.path("%s.%s.pads" % (name, part)), "w") as f:
                f.write("".join("%02X %02X\n" % p for p in frames))
        with open(self.path(name + ".ram"), "wb") as f:
            f.write(ram[begin * 2048:])
        with open(self.path(name + ".txt"), "w") as f:
            f.write("rom = %s.nes\nstart = %s.start.pads\ninputs = A B ST - R/A\nscore = ram[0x34]\ngoal = 0\nlift = clock\n" % (name, name))
        err = io.StringIO()
        with contextlib.redirect_stderr(err), unittest.mock.patch.dict(os.environ, ROUTE_CACHE=self.path("cache")):
            q = route.Question(self.path(name + ".txt"))
            try: b = route.Build(q)
            except route.Needs as e: b = route.Build(q, **{str(e): True})
            self.assertIn("lift with a clock: 3840 of 3840 frames", err.getvalue(), "seed %d" % seed)
            rest = [self.path(name + ".rest.pads"), "--hand", b.hand, "--compare", self.path(name + ".ram")]
            fast, b.translated = b.compile("clock", "replay.c", [], b.goal()), False
            slow, marks = b.compile("clock", "replay.c", [], b.goal()), b.game.waits()
        bare = self.path(name + ".bare")
        with open(bare, "wb") as f:
            f.write(b.game.image()[:-len(marks)] + bytes(len(marks)))
        for how in ([slow, b.start, *rest], [slow, bare, *rest], [fast, b.image, *rest, "--forks", "3"]):
            out = subprocess.run(how, capture_output=True, text=True, timeout=300)
            self.assertIn("%d frames equal" % (FRAMES - begin), out.stdout, "seed %d" % seed)
        return marks

    def test_the_lift_s_clock_is_that_of_ratnes(self):
        """Samples that disturb the reading of the pads, handlers longer than a frame, a number that every cycle changes."""
        for seed in range(4):
            self.lift_with_a_clock(game(seed), seed)

    def test_the_lift_hears_the_sound_chip_s_counters(self):
        for seed in range(4):
            self.lift_with_a_clock(heard_game(seed), seed)

    def test_loops_that_change_memory(self):
        """All loops of TURNING, in a program that also waits for sprite 0. The planner sees which of them change a single
        byte for as long as nobody stops them, and leaves out the turns that come again."""
        for seed in range(2):
            image = turning_game(seed)
            self.machine(image, seed)
            marks = [m if m == lift.STIR else m & 7 for m in self.lift_with_a_clock(image, seed)]
            self.assertEqual(sorted(m for m in marks[:0x200] if m > lift.POLL), sorted(m for _, m in TURNING if m))
            self.assertEqual([m for m in marks[0x1000:0x1060] if m], [lift.COUNT, lift.COUNT])

    def test_the_sound_chip_s_counters_are_those_of_the_chip(self):
        """The programs whose results a simulation of the 2A03's netlist has recorded: tests/test_apu_edges.py."""
        d, r = self.path("edges"), None
        os.mkdir(d)
        at = lambda n: os.path.join(d, n)
        with open(at("pads"), "w") as f:
            f.write("00 00\n" * 4)
        n = 0
        for group, number, _, program, handler, want in test_apu_edges.rows():
            if group == "early":  # an older chip than this machine's
                continue
            with open(at("g.nes"), "wb") as f:
                f.write(test_apu_edges.image(program, handler))
            g = lift.Game(at("g.nes"), sound=True)
            if not n:
                with open(at("spec.h"), "w") as f:
                    f.write(g.spec())
                subprocess.run(["cc", "-O2", "-w", "-I" + d, "-I" + ROUTE, "-o", at("replay"), os.path.join(ROUTE, "replay.c"), "-lpthread"], check=True)
            with open(at("rom.bin"), "wb") as f:
                f.write(g.image())
            r = subprocess.run([at("replay"), at("rom.bin"), at("pads"), "--trace", at("ram")], capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout)
            with open(at("ram"), "rb") as f:
                ram = f.read()[2 * 2048:3 * 2048]
            # the results in the order of their addresses; what the handler wrote went to one address, last to first
            told = [e.split(":")[1] for e in want if ":" in e]
            inside = [e for e in want if e.endswith("!")]
            if not inside:
                self.assertEqual(["%02X" % v for v in ram[0x300:0x300 + len(told)]], told, "%s %d" % (group, number))
            n += 1
        self.assertGreater(n, 300)

    def test_a_second_write_to_4017(self):
        """The old sequence runs on until its reset, but in the new mode: the table of tests/test_apu.py, from programs."""
        d = self.path("modes")
        os.mkdir(d)
        at = lambda n: os.path.join(d, n)
        with open(at("pads"), "w") as f: f.write("00 00\n" * 4)
        made = False
        for (old, new), rows in test_apu.FrameCounterTests.MODE_CHANGES.items():
            for late, want in enumerate(rows):
                got = []
                for k in range(9):
                    left = 29829 - 3 + k - 6 - 23 * 1281 # what LDA # and STA leave, and 23 whole turns of X
                    n = (left - 1) // 5 - 1
                    left -= 5 * n + 1
                    program = (h("A9 01 8D 15 40 A9 00 8D 00 40 8D 03 40") + h(("EA EA", "EA A5 00")[late]) + bytes([0xA9, old]) + h("8D 17 40")
                               + h("A2 00 CA D0 FD") * 23 + bytes([0xA2, n]) + h("CA D0 FD") + left % 2 * h("A5 00") + (left // 2 - left % 2) * h("EA")
                               + bytes([0xA9, new]) + h("8D 17 40 EA EA AD 15 40 8D 00 03 A2 00 29 01 F0 0E")
                               + h("E8 A9 C0 8D 17 40 EA AD 15 40 29 01 D0 F2 8E 01 03 B8 50 FE"))
                    with open(at("g.nes"), "wb") as f: f.write(test_apu_edges.image(program, h("40")))
                    g = lift.Game(at("g.nes"), sound=True)
                    if not made:
                        made = True
                        with open(at("spec.h"), "w") as f: f.write(g.spec())
                        subprocess.run(["cc", "-O2", "-w", "-I" + d, "-I" + ROUTE, "-o", at("replay"), os.path.join(ROUTE, "replay.c"), "-lpthread"], check=True)
                    with open(at("rom.bin"), "wb") as f: f.write(g.image())
                    subprocess.run([at("replay"), at("rom.bin"), at("pads"), "--trace", at("ram")], check=True, capture_output=True, timeout=60)
                    with open(at("ram"), "rb") as f: ram = f.read()[-2048:]
                    got.append("%02X%02X" % (ram[0x300], ram[0x301]))
                with self.subTest(old=hex(old), new=hex(new), late=late): self.assertEqual(" ".join(got), want)

    # -- searches

    def write(self, more, start=START, **game):
        with open(self.path("walker.nes"), "wb") as f:
            f.write(walker(**game))
        with open(self.path("start.pads"), "w") as f:
            f.write("00 00\n" * start)
        with open(self.path("q.txt"), "w") as f:
            f.write(QUESTION + more)
        if os.path.exists(self.path("q.fm2")):
            os.remove(self.path("q.fm2"))

    def search(self, more, *args, first=True, form=""):
        self.write(more)
        out = self.path("q.fm2")
        r = subprocess.run([sys.executable, "-B", os.path.join(ROUTE, "route.py"), "search", self.path("q.txt"), "--every", "10", *args],
                           env=dict(os.environ, ROUTE_CACHE=self.path("cache"), ROUTE_FORM=form), capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        if self.best is None:
            self.best = int(re.search(r"goal after (\d+) inputs", r.stdout).group(1))
        self.assertIn("goal after %d inputs" % self.best, r.stdout)
        if first:
            self.assertEqual(r.stdout.count("goal after"), 1 + r.stdout.count("a narrow search"))
        # the run on `ratnes`: it gets there in its last frame and not before
        rom = re.findall(r"^rom *= *(\S+)", QUESTION + more, re.M)[-1]
        pads = route.read_pads(out)
        self.assertEqual(len(pads), START + self.best)
        ram = self.theirs(self.path(rom), pads)
        there = [f for f in range(len(pads)) if ram[f * 2048 + 0x11] >= END]
        self.assertEqual(there, [len(pads) - 1])
        return r.stdout + r.stderr

    def layers(self, text):
        """What a search says of its layers, but for its speed."""
        return [re.sub(r", [\d]+ frames/s", "", l) for l in text.splitlines() if re.match(r" *\d+: \d+ states", l)]

    def test_the_count_of_all_ways(self):
        """In rows of places, as `fewest` counts, and one by one."""
        one = {(0, 0, 0)}
        for _, layer in zip(range(16), layers_of_all()):
            self.assertEqual({(x, v, air) for (v, air), places in layer.items() for x in range(places.bit_length()) if places >> x & 1}, one)
            one = {t for s in one for r in (0, 1) for j in (0, 1) for t in [frame(s, r, j)] if t}

    def test_nothing_left_out(self):
        text = self.search("width = 200000\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n")
        self.assertIn("no way with these inputs is shorter", text)

    def test_narrow_and_the_same_on_any_number_of_threads(self):
        more = "width = 300\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\nniche = ram[0x13] + 16 * (ram[0x12] // 32)\nquota = 40\n"
        one, five = self.layers(self.search(more, "--threads", "1")), self.layers(self.search(more, "--threads", "5"))
        self.assertGreater(len(one), 3)
        self.assertEqual(one, five)
        self.assertEqual(one, self.layers(self.search(more, "--interpret")))
        self.assertEqual(one, self.layers(self.search(more + "lift = plain\n")))
        self.assertEqual(one, self.layers(self.search(more, form="card")))
        self.assertEqual(one, self.layers(self.search(more + "lift = plain\n", form="card")))

    def test_wide_odd_beam_has_identical_layers_and_movie(self):
        """Cross the scheduling threshold and leave one more state than a multiple of the batch size."""
        self.write("width = 4097\nframes = 100\n", wind=True)
        movie = self.path("q.fm2")
        runs = []
        for threads in ("1", "8"):
            cmd = [sys.executable, "-B", route.__file__, "search", self.path("q.txt"), "--threads", threads, "--every", "1"]
            run = subprocess.run(cmd, env=dict(os.environ, ROUTE_CACHE=self.path("cache")), capture_output=True,
                                 text=True, timeout=600)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            rows = self.layers(run.stderr)
            self.assertTrue(any("4097 states" in row for row in rows), rows)
            runs.append((rows, Path(movie).read_bytes()))
            Path(movie).unlink()
        self.assertEqual(runs[0], runs[1])

    def test_memory_that_carries_nothing(self):
        text = self.search("width = 200000\nlift = plain\nignore = auto 0x1A 0x70-0x7F\n")
        # the place, the speed, the air, the mark of death; the pad, whose old bits are shifted out; the counter; the sound's 16
        self.assertRegex(text, r"auto: 23 bytes")
        self.assertIn("no way with these inputs is shorter", text)

    def test_a_score_of_memory_that_does_not_count(self):
        """The routine for the sound can't go if the score looks at what it writes, even if two states with other sounds are equal."""
        self.write("width = 300\nlift = plain\nreduce = safe\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\nscore = x + ram[0x70] // 64\n")
        status, text = self.says("search", self.path("q.txt"))
        self.assertEqual(status, 0, text)
        self.assertIn("reduced: 0 of 3 calls can be left out", text)

    def test_held_inputs_and_what_is_seen_for_one_frame(self):
        """An input counts for five frames. The goal is there in one of them only; then a place where it's over is passed in one."""
        more = "width = 300\nhold = 5\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n"
        self.write(more + "goal = x >= 0xC00 and x < 0xC43\n")
        status, text = self.says("search", self.path("q.txt"))
        self.assertEqual(status, 0, text)
        ram = self.theirs(self.path("walker.nes"), route.read_pads(self.path("q.fm2")))
        there = [f for f in range(len(ram) // 2048) if 0xC00 <= ram[f * 2048 + 0x10] + 256 * ram[f * 2048 + 0x11] < 0xC43]
        self.assertEqual(there, [len(ram) // 2048 - 1])
        self.write(more + "dead = x >= 0x300 and x < 0x343\nframes = 60\n")
        status, text = self.says("search", self.path("q.txt"))
        self.assertNotEqual(status, 0, text)
        self.assertIn("no goal", text)

    def test_nothing_shorter_is_possible(self):
        """The start ends two frames before the goal, and an input counts for five."""
        self.search("width = 300\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n")
        near = route.read_pads(self.path("q.fm2"))[:-2]
        self.write("width = 300\nhold = 5\nbudget = 1\nignore = auto\n")
        with open(self.path("start.pads"), "w") as f:
            f.write("".join("%02X %02X\n" % p for p in near))
        status, text = self.says("search", self.path("q.txt"))
        self.assertEqual(status, 0, text)
        self.assertEqual(len(route.read_pads(self.path("q.fm2"))), len(near) + 2)

    def test_what_a_child_wrote_is_put_back(self):
        """The card's form gives a state's next child back only those parts of the large memories that the last one wrote."""
        more = "rom = paints.nes\nwidth = 300\nignore = 0x04 0x70-0x7F 0x100-0x1FF\nscore = x + ram[0x17]\nframes = 40\ngoal = 0\n"
        with open(self.path("paints.nes"), "wb") as f: f.write(walker(paints=True))
        told = []
        for form, *args in (("",), ("", "--interpret"), ("card",)):
            self.write(more)
            r = subprocess.run([sys.executable, "-B", os.path.join(ROUTE, "route.py"), "search", self.path("q.txt"), "--every", "1", *args],
                               env=dict(os.environ, ROUTE_CACHE=self.path("cache"), ROUTE_FORM=form), capture_output=True, text=True, timeout=600)
            told.append(self.layers(r.stderr))
        self.assertEqual(len(told[0]), 40, r.stdout + r.stderr)
        self.assertEqual(told[0], told[1])
        self.assertEqual(told[0], told[2])

    def test_calls_left_out(self):
        text = self.search("width = 300\nlift = plain\nreduce = safe\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n")
        self.assertIn("reduced: 1 of 3 calls can be left out", text)
        text = self.search("width = 300\nreduce = bold\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n")
        self.assertRegex(text, r"reduced: 1 of 3 calls can be left out.* in [2-9] rounds")

    def test_single_instructions_left_out(self):
        text = self.search("width = 300\nlift = plain\nreduce = bold\nignore = auto\n")
        self.assertRegex(text, r"reduced: 1 of 3 calls can be left out: (\d+) instructions")
        self.assertRegex(text, r"[1-9]\d single instructions can be left out too")

    def test_what_changes_for_all_children_alike(self):
        """The wind doesn't depend on the input, but children of two states are only equal if it is. So a reduced search
        has to find the same states equal as one with nothing left out."""
        with open(self.path("wind.nes"), "wb") as f: f.write(walker(wind=True))
        more = "rom = wind.nes\nwidth = 300\nlift = plain\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n"
        best, self.best = self.best, None
        try:
            whole, less = self.search(more), self.search(more + "reduce = bold\n")
        finally:
            self.best = best
        self.assertIn("single instructions can be left out too", less)
        self.assertGreater(len(self.layers(whole)), 3)
        self.assertEqual(self.layers(whole), self.layers(less)[-len(self.layers(whole)):])

    def test_what_can_be_left_out_of_a_busy_program(self):
        """The tool plays the shorter program against the whole one, on all the runs that it was made from."""
        with open(self.path("start.pads"), "w") as f:
            f.write("00 00\n" * 12)
        for seed in (4, 5, 8, 13, 15, 17, 22, 38): # between them they notice each of five deliberate faults in slice.h
            with open(self.path("busy.nes"), "wb") as f:
                f.write(busy_game(seed))
            with open(self.path("b.txt"), "w") as f:
                f.write("rom = busy.nes\nstart = start.pads\ninputs = R L A B R+A L+B -\nscore = ram[0x20] + 256 * ram[0x21]\ngoal = 0\n"
                        "niche = ram[0x22]\nlift = plain\nreduce = bold\n")
            err = io.StringIO()
            with contextlib.redirect_stderr(err), unittest.mock.patch.dict(os.environ, ROUTE_CACHE=self.path("cache")):
                q = route.Question(self.path("b.txt"))
                route.Build(q, False).reduced(q)
            self.assertNotIn("can't be left out here", err.getvalue(), "seed %d" % seed)
            self.assertRegex(err.getvalue(), r"\d\d single instructions can be left out too", "seed %d" % seed)

    def test_a_reduction_that_was_wrong(self):
        """Without the narrow search before it, a reduction doesn't know of the slope. The search itself notices."""
        self.wrong_reduction("")

    def test_a_reduction_that_stops_alone(self):
        """A few random runs don't get far, so $15 is always 1 before the search, and the reduced program doesn't set it. Then
        the fastest runs turn 256 times, which doesn't fit into a frame: they would be given up. The whole program goes on
        there, and the reduction learns of it."""
        with open(self.path("gate.nes"), "wb") as f: f.write(walker(gate=True))
        with unittest.mock.patch.object(route, "RUNS", 4):
            self.wrong_reduction("rom = gate.nes\nlift = plain\nniche = ram[0x18]\n")

    def wrong_reduction(self, more):
        was, seen = route.scout, []
        route.scout = lambda b, q, a: seen.append(q)
        try:
            self.write("width = 300\nreduce = bold\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n" + more)
            err = io.StringIO()
            with contextlib.redirect_stderr(err), unittest.mock.patch.dict(os.environ, ROUTE_CACHE=self.path("cache")), \
                    unittest.mock.patch.object(sys, "argv", ["route.py", "search", self.path("q.txt"), "--every", "10"]):
                self.assertEqual(route.main(), 0, err.getvalue())
        finally:
            route.scout = was
        self.assertEqual(len(seen), 1)
        self.assertIn("reduced: 2 of 3 calls can be left out", err.getvalue())
        self.assertIn("round 2", err.getvalue())
        self.assertEqual(len(route.read_pads(self.path("q.fm2"))), START + self.best)

    def test_a_search_in_a_game_that_draws_numbers(self):
        """The main loop adds up a number until the interrupt comes, and a run gets faster by it. `lift = plain` sees that
        it needs the clock, and then finds what the whole machine finds, layer by layer. Without it nothing fits."""
        with open(self.path("draws.nes"), "wb") as f: f.write(walker(draws=True))
        more = "rom = draws.nes\nwidth = 300\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n"
        best, self.best = self.best, None
        try: whole, plain = self.search(more), self.search(more + "lift = plain\n")
        finally: self.best = best
        self.assertIn("lift: 0 of 0 frames", plain)
        self.assertIn("lift with a clock: 3840 of 3840 frames", plain)
        self.assertGreater(len(self.layers(whole)), 3)
        self.assertEqual(self.layers(whole), self.layers(plain))

    def test_work_that_the_interrupt_breaks_off(self):
        """With `lift = clock` a frame ends where the interrupt comes, also in the middle of the work: nothing is given up."""
        with open(self.path("long.nes"), "wb") as f: f.write(walker(long=True))
        more = "rom = long.nes\nwidth = 300\nignore = auto\n"
        best, self.best = self.best, None
        try: whole, clock = self.search(more), self.search(more + "lift = clock\n")
        finally: self.best = best
        self.assertNotIn("doesn't fit into a frame", clock)
        self.assertGreater(len(self.layers(whole)), 3)
        self.assertEqual(self.layers(whole), self.layers(clock))

    def test_work_that_does_not_fit_into_a_frame(self):
        """The reduced program leaves the work out and would run through column 5. The search on the whole one can't."""
        with open(self.path("long.nes"), "wb") as f: f.write(walker(long=True))
        more = "rom = long.nes\nwidth = 300\nlift = plain\nignore = auto\n"
        best, self.best = self.best, None
        self.assertIn("doesn't fit into a frame", self.search(more))
        self.assertGreater(self.best, best)
        text = self.search(more + "reduce = bold\n")
        self.assertIn("winners were given up: the whole program stops there, or its work doesn't fit into the frame", text)
        self.assertNotIn("round 2:", text)

    def test_states_of_one_kind(self):
        """A niche of several things, and at most two states in each: a narrow search keeps its variety."""
        text = self.search("width = 60\nniche = x // 64, ram[0x12] // 8, ram[0x13]\nquota = 2\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n")
        self.assertIn("checked on the whole game", text)

    def test_a_niche_over_all_layers(self):
        """`share`: the same states go on with any number of threads, with a niche that is the whole layer's or several things."""
        for niche in ("ram[0x13]", "score // 512, ram[0x12] // 16, ram[0x13]"):
            more = "width = 200\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\nniche = %s\nquota = 2\nshare = 5\n" % niche
            best, self.best = self.best, None # so narrow a search may take a longer way, but always the same
            try:
                one, five = self.layers(self.search(more, "--threads", "1")), self.layers(self.search(more, "--threads", "5"))
                self.assertGreater(len(one), 3)
                self.assertEqual(one, five)
                self.assertEqual(one, self.layers(self.search(more + "lift = plain\n")))
            finally:
                self.best = best

    def build_choice(self, share):
        self.write("width = 10\nniche = score, ram[0x13]\nquota = 2\nshare = %d\n" % share)
        with contextlib.redirect_stderr(io.StringIO()), unittest.mock.patch.dict(os.environ, ROUTE_CACHE=self.path("cache")):
            q = route.Question(self.path("q.txt"))
            q.numbers["quota"] = 2
            b = route.Build(q, False)
            where = b.goal()
        with open(self.path("choice.c"), "w") as f: f.write(CHOICE)
        subprocess.run(["cc", "-O1", "-w", "-I" + where, "-I" + b.dir, "-I" + ROUTE, "-o", self.path("choice"), self.path("choice.c"), "-lm", "-ldl", "-lpthread"], check=True)

    def test_quota_and_rank_ties_across_block_sizes(self):
        """Short lists, sorting and radix selection must agree with the same stable rule at every width."""
        self.build_choice(0)
        rnd = random.Random(713)
        for quota in (0, 1, 3, 8, 9, 40):
            text, want = [], []
            for n, width in ((1, 1), (132, 170), (4099, 43), (17000, 700), (65536, 2400), (70000, 7000), (60, 2)):
                scores = (-(1 << 31), -5, 0, 17, (1 << 31) - 1)
                states = [(rnd.choice(scores), rnd.getrandbits(8 if i % 3 else 32),
                           rnd.choice((0, 65535, 0xFE11, 17, rnd.getrandbits(16)))) for i in range(n)]
                won = quota_out(states, width, quota)
                want.append(" ".join(map(str, won)))
                text.append("%d %d\n" % (n, width) + "".join("%d %d %d\n" % item for item in states))
            for threads in ("1", "6"):
                r = subprocess.run([self.path("choice"), threads, str(quota)], input="".join(text),
                                   capture_output=True, text=True, timeout=60, check=True)
                self.assertEqual([line.strip() for line in r.stdout.splitlines()], want)

    def test_what_a_niche_offers(self):
        """The rule of `share` in layer.h, and the choice between children made by hand, against the same rule in Python."""
        self.build_choice(5)
        rnd = random.Random(1)
        had, text, want = {}, [], []
        for layer in range(60):
            n, width = rnd.choice([12, 60, 300]), rnd.choice([5, 20, 50])
            if layer % 20 == 19: n, width = 20000, 3000 # so many that the threads share the work
            if layer % 7 == 0: some = [rnd.randrange(1 << 32) for _ in range(rnd.choice([2, 8, 30]))]
            # (score, upper half of the key, niche), few scores and few keys, so that many ranks are equal
            states = sorted({(rnd.randrange(4), rnd.randrange(1, 40 if layer % 2 else 1 << 20), rnd.choice(some)) for _ in range(n)})
            rnd.shuffle(states)
            won = share_out(states, had, width, 2, 5)
            for i in won: had[states[i][2]] = had.get(states[i][2], 0) + 1
            text.append("%d %d\n" % (len(states), width) + "".join("%d %d %d\n" % s for s in states))
            want.append(" ".join(map(str, won)))
        for threads in ("1", "4"):
            r = subprocess.run([self.path("choice"), threads], input="".join(text), capture_output=True, text=True, timeout=60)
            self.assertEqual([l.strip() for l in r.stdout.splitlines()], want)

    def test_a_beam_that_goes_back(self):
        """A narrow beam stands at the wall for good. With `share` the places there are full after a while, and it goes back."""
        with open(self.path("wall.nes"), "wb") as f: f.write(wall())
        with open(self.path("start.pads"), "w") as f: f.write("00 00\n" * START)
        def search(more):
            with open(self.path("w.txt"), "w") as f:
                f.write("rom = wall.nes\nstart = start.pads\ninputs = R L A -\nscore = ram[0x10]\ngoal = ram[0x10] >= %d\nignore = 0x04 0x1A 0x100-0x1FF\n"
                        "width = 60\nframes = 400\n" % (WALL + 8) + more)
            r = subprocess.run([sys.executable, "-B", os.path.join(ROUTE, "route.py"), "search", self.path("w.txt"), "-o", self.path("w.fm2")],
                               env=dict(os.environ, ROUTE_CACHE=self.path("cache")), capture_output=True, text=True, timeout=600)
            return r.returncode, r.stdout + r.stderr
        for niche in ("niche = score // 3, ram[0x13] // 6\n", "niche = auto\n"):
            code, text = search(niche)
            self.assertEqual(code, 1, text)
            self.assertIn("no goal in 400 layers", text)
            code, text = search(niche + "share = 30\n")
            self.assertEqual(code, 0, text)
            ram = self.theirs(self.path("wall.nes"), route.read_pads(self.path("w.fm2")))
            self.assertGreaterEqual(ram[-2048 + 0x10], WALL + 8)
        self.assertRegex(text, r"niche: the score in steps of \d+ and byte 0013 in steps of \d")

    def test_a_share_without_a_niche(self):
        self.write("share = 5\n")
        with contextlib.redirect_stderr(io.StringIO()) as err, unittest.mock.patch.object(sys, "argv", ["route.py", "search", self.path("q.txt")]):
            self.assertEqual(route.main(), 2)
        self.assertIn("share needs a niche", err.getvalue())

    def test_a_niche_that_is_found(self):
        """`niche = auto`: the score hangs on the place, the speed and the air, on no byte that the sound or the pad leaves."""
        for more in ("", "lift = plain\nreduce = bold\n"):
            text = self.search("width = 60\nniche = auto\nignore = auto\n" + more)
            found = [set(l.split(": ")[2].split()) for l in text.splitlines() if l.startswith("niche: the score hangs on")]
            self.assertEqual(len(found), 2, text) # once on random inputs, once along a way that a narrow search found
            for one in found:
                self.assertLessEqual({"0010", "0012", "0013"}, one)
                self.assertLessEqual(one, {"0010", "0011", "0012", "0013", "001A", "0020"}) # $1A: the slope is there until LATE

    def test_a_niche_that_is_learned(self):
        """`niche = learn`, on a way that is long enough: of the bytes that `auto` finds, a few, from a narrow search. They and the layers
        after them are the same on any number of threads."""
        self.write("")
        texts = []
        for name, more, threads in (("one", "", "1"), ("five", "", "5"), ("lift", "lift = plain\n", "3")):
            with open(self.path(name + ".txt"), "w") as f:
                f.write(QUESTION.replace(">= 12", ">= 50") + "width = 60\nniche = learn\nignore = auto\n" + more)
            r = subprocess.run([sys.executable, "-B", os.path.join(ROUTE, "route.py"), "search", self.path(name + ".txt"), "--every", "10", "--threads", threads],
                               env=dict(os.environ, ROUTE_CACHE=self.path("cache-" + name)), capture_output=True, text=True, timeout=600) # no answer is kept from the one to the other
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("checked on the whole game", r.stdout)
            texts.append(r.stdout + r.stderr)
        said = [[l for l in t.splitlines() if l.startswith("niche: ")] for t in texts]
        for one in said:
            self.assertEqual(len(one), 2, one) # what was found, and what was picked of it
            self.assertIn("niche: learned: the score in steps of", one[1])
            found, picked = set(one[0].split(": ")[2].split()), one[1].split(": ")[-1].split()
            self.assertLess(set(picked), found)
            self.assertFalse({"0010", "0011", "0012"} & set(picked), one) # the score reads the place and the speed
            self.assertIn("0013", picked) # the air
        self.assertEqual(said[0], said[1])
        self.assertEqual(self.layers(texts[0]), self.layers(texts[1]))
        self.assertGreater(len(self.layers(texts[0])), 10)

    def test_the_bytes_that_a_score_reads(self):
        lets = {}
        for name, text in (("x", "word(0x10, 0x11)"), ("y", "s8(ram[0x12]) if x < 5 else wram[0x6003]")):
            lets[name] = route.formula(text, lets)
        self.assertEqual(route.read_by(route.formula("y * 2 + ram[7]", lets), lets), {7, 0x10, 0x11, 0x12, 0x6003})
        self.assertEqual(route.read_by(route.formula("x", lets), lets), {0x10, 0x11})
        self.assertEqual(route.read_by("0", lets), set())

    def test_a_niche_from_a_search_that_tells_nothing(self):
        """The usual way is too short to learn from: `niche = learn` does what `auto` does."""
        auto, learn = (self.search("width = 60\nniche = %s\nignore = auto\n" % n, "--threads", "3") for n in ("auto", "learn"))
        self.assertIn("niche: the narrow search tells nothing of it", learn)
        self.assertEqual(self.layers(auto), self.layers(learn))

    def test_what_a_search_tells_of_its_bytes(self):
        """learn.c alone, on a search of its own making. A state's first byte says how its score goes on; the second is the number of the
        layer, the third is chance. Nothing is to be had if the first is chance as well."""
        exe = self.path("learn")
        subprocess.run(["cc", "-O1", "-w", "-ffp-contract=off", "-o", exe, os.path.join(ROUTE, "learn.c"), "-lm"], check=True)
        for tells in (True, False):
            rnd, told, was = random.Random(5), [], [(0, 0)] * 100
            for n in range(400):
                # each state has one child, which gains 10, or 3 behind a first byte above 99; the worst third is dropped
                gains = [10 if b < 100 or not tells else 3 for _, b in was]
                score = [s + g for (s, _), g in zip(was, gains)]
                order = sorted(range(100), key=lambda i: (-score[i], rnd.random()))[:66]
                parent = (order + order)[:100]
                now = [(score[i], rnd.randrange(256)) for i in parent]
                told.append(struct.pack("<2I100i", 100, 100, *score) + b"".join(struct.pack("<2i3B", i, s, b, n & 255, rnd.randrange(256)) for i, (s, b) in zip(parent, now)))
                was = now
            with open(self.path("states.told"), "wb") as f:
                f.write(b"".join(told))
            r = subprocess.run([exe, self.path("states.told"), "3"], capture_output=True, text=True, check=True)
            rows = [tuple(map(str, l.split())) for l in r.stdout.splitlines()]
            self.assertEqual(rows[0][0], "usual")
            self.assertEqual(rows[1][0], "holds")
            if tells:
                self.assertIn(int(rows[0][1]), (9, 10))
                self.assertGreater(int(rows[1][1]), route.HOLDS)
                self.assertEqual(rows[2][0], "0")
                self.assertGreater(int(rows[2][1]), 750) # the rest goes to chance
                self.assertLess(int(dict(rows[2:]).get("1", 0)), 150) # the same for a whole layer
            else:
                self.assertLess(int(rows[1][1]), route.HOLDS)

    def test_the_movie_plays_on_ratnes(self):
        """The file that a search writes, from a start in another phase of the console, as `ratnes run --movie` plays it."""
        self.write("")
        head = {"power-on.dot-offset": "2", "power-on.get-first": "1"}
        for form in (".rnm", ".fm2"):
            start, out = self.path("start" + form), self.path("found" + form)
            kit.write(start, kit.Movie([(0, 0)] * START, head=head))
            with open(self.path("p.txt"), "w") as f:
                f.write(QUESTION.replace("start.pads", "start" + form) + "width = 300\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n")
            r = subprocess.run([sys.executable, "-B", os.path.join(ROUTE, "route.py"), "search", self.path("p.txt"), "-o", out],
                               env=dict(os.environ, ROUTE_CACHE=self.path("cache")), capture_output=True, text=True, timeout=600)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            pads = route.read_pads(out)
            self.assertEqual(len(pads), START + self.best)
            last = self.theirs(self.path("walker.nes"), pads, (2, 1))[-2048:]
            self.assertGreaterEqual(last[0x11], END)
            at = (0x04, 0x10, 0x11, 0x12, 0x13, 0x1A)
            r = subprocess.run([harness.RATNES, "run", self.path("walker.nes"), "--movie", out, "--peek", ",".join("%04X" % a for a in at)],
                               capture_output=True, text=True, timeout=300)
            self.assertEqual([l for l in r.stdout.splitlines() if l.startswith("peek")], ["peek %04X=%02X" % (a, last[a]) for a in at], r.stdout[-500:] + r.stderr[-500:])

    def test_a_place_to_come_by(self):
        """A jump right at the start costs speed, and nobody would make it."""
        more = "stage = ram[0x13] == %d and word(0x10, 0x11) < 16\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n" % AIR
        best, self.best = self.best, None
        self.assertIn("no way with these inputs is shorter", self.search("width = 200000\n" + more))
        self.assertGreater(self.best, best)
        ram = self.theirs(self.path("walker.nes"), route.read_pads(self.path("q.fm2")))
        at = [ram[f:f + 2048] for f in range(START * 2048, len(ram), 2048)]
        self.assertTrue(any(r[0x13] == AIR and r[0x11] == 0 and r[0x10] < 16 for r in at))
        self.search("width = 300\nlift = plain\nreduce = bold\n" + more)

    def test_a_search_that_widens(self):
        text = self.search("width = 2\ntime = 60\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n", first=False)
        self.assertRegex(text, r"seconds are left: a search of width 8 for something shorter")
        self.assertRegex(text, r"no shorter way: nothing was left out|no way with these inputs is shorter")

    # -- searches within a run

    def slow_run(self, arrives=True):
        """Right in two of three frames, and a jump just before the pit; or only the way to the pit."""
        state, run = (0, 0, 0), []
        while state[0] >> 8 < (END if arrives else PIT - 1):
            right, jump = len(run) % 3 > 0, state[0] >= (PIT << 8) - 0x44
            state = frame(state, right, jump)
            self.assertIsNotNone(state)
            run.append((0x80 * right | jump, 0))
        return run

    def improve(self, more, run, *args):
        """What `improve` says, and the length of its run, which has to reach the goal in its last frame."""
        self.write(more)
        kit.write(self.path("slow.fm2"), kit.Movie([(0, 0)] * START + run))
        r = subprocess.run([sys.executable, "-B", os.path.join(ROUTE, "route.py"), "improve", self.path("q.txt"), self.path("slow.fm2"), *args],
                           env=dict(os.environ, ROUTE_CACHE=self.path("cache")), capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        pads = route.read_pads(self.path("q.fm2"))
        ram = self.theirs(self.path("walker.nes"), pads)
        self.assertEqual([f for f in range(len(pads)) if ram[f * 2048 + 0x11] >= END], [len(pads) - 1])
        return r.stdout, len(pads) - START

    def test_a_run_gets_shorter(self):
        run = self.slow_run()
        self.assertGreater(len(run), self.best + 5)
        more = "budget = 1\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n"
        one, n = self.improve(more, run, "--threads", "1")
        self.assertEqual(n, self.best)
        self.assertEqual(one, self.improve(more, run, "--threads", "5")[0])
        self.assertEqual(self.improve(more + "lift = plain\nreduce = bold\nniche = auto\n", run)[1], self.best)

    def test_a_run_that_does_not_arrive_goes_on(self):
        text, n = self.improve("budget = 1\nlift = plain\nignore = auto\n", self.slow_run(arrives=False))
        self.assertIn("which does not arrive yet", text)
        self.assertEqual(n, self.best)

    def test_a_run_that_goes_on_after_the_goal(self):
        run = self.slow_run()
        text, n = self.improve("budget = 1\nlift = plain\nignore = auto\n", run + [(0x80, 0)] * 9)
        self.assertIn("within a run of %d inputs, which arrives" % len(run), text)
        self.assertEqual(n, self.best)

    def says(self, *args):
        """The status of route.py with these arguments, and what it says."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), unittest.mock.patch.dict(os.environ, ROUTE_CACHE=self.path("cache")), \
                unittest.mock.patch.object(sys, "argv", ["route.py", *args]):
            return route.main(), out.getvalue()

    def test_a_run_that_cannot_be_taken(self):
        self.write("")
        kit.write(self.path("slow.fm2"), kit.Movie([(1, 0)] * START + self.slow_run()))
        status, text = self.says("improve", self.path("q.txt"), self.path("slow.fm2"))
        self.assertEqual(status, 2)
        self.assertIn("does not begin with the inputs of the start", text)
        status, text = self.says("improve", self.path("q.txt"), self.path("slow.fm2"), "-o", self.path("slow.fm2"))
        self.assertEqual(status, 2)
        self.assertIn("needs another name", text)
        self.assertFalse(os.path.exists(self.path("q.fm2")))

    def test_a_lift_that_is_wrong_from_some_place_on(self):
        """It makes the player faster behind the middle. A run is only of use up to there, and what seems shorter is given up."""
        image = walker()
        call = image.index(h("20"), 16 + 0x1000 + 40)
        own = OWN % tuple(image[at + 1] | image[at + 2] << 8 for at in (call, call + 3))
        with open(self.path("own.h"), "w") as f:
            f.write(own.replace("lift_step(", "right_step(") + "FN u32 lift_step(Ctx *c) { const u32 e = right_step(c); if (c->s->ram[0x11] >= 6u) c->s->ram[0x10] |= 0x3Fu; return e; }\n")
        self.write("budget = 1\nlift = own.h\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n")
        kit.write(self.path("slow.fm2"), kit.Movie([(0, 0)] * START + self.slow_run()))
        status, text = self.says("improve", self.path("q.txt"), self.path("slow.fm2"))
        self.assertEqual(status, 0, text)
        self.assertIn("this run is another one in the whole game", text)
        self.assertIn("nothing shorter was found", text)
        self.assertFalse(os.path.exists(self.path("q.fm2")))

    def test_a_search_with_a_budget(self):
        """Counted in frames, so it says the same on any number of threads."""
        more = "width = 20\nbudget = 3\nlift = plain\nignore = auto\n"
        text = [re.sub(r"in [\d.]+ s: .*|, \d+ frames/s", "", self.search(more, "--threads", n, first=False)) for n in ("1", "5")]
        self.assertEqual(text[0], text[1])
        self.assertRegex(text[0], r"million frames are left: a search of width \d+ for something shorter")

    def test_a_search_that_begins_with_no_run(self):
        """If the first search finds nothing, the searches within a run find a way from nothing."""
        self.write("width = 20\nbudget = 1\nlift = plain\nignore = auto\n")
        with unittest.mock.patch.object(route, "scout", lambda *a: None):
            status, text = self.says("search", self.path("q.txt"))
        self.assertEqual(status, 0, text)
        self.assertIn("within a run of 0 inputs, which does not arrive yet", text)
        self.assertEqual(len(route.read_pads(self.path("q.fm2"))) - START, self.best)

    def test_pad_goals_before_the_first_controller_read(self):
        # During startup the CPU ignores the pad. A question can still
        # distinguish inputs, even on the second port and through a let.
        self.write("""inputs = - A -/B
let chosen = pad
stage = chosen == 1
goal = chosen == 512
dead = chosen == 0
score = chosen
frames = 2
width = 4
""", start=1)
        status, text = self.says("search", self.path("q.txt"))
        self.assertEqual(status, 0, text)
        self.assertEqual(route.read_pads(self.path("q.fm2")), [(0, 0), (1, 0), (0, 2)])

    def test_a_kept_input_that_is_not_read_at_once(self):
        """The first of the frames for which a state keeps an input may be one that doesn't read the pads. There is still a choice."""
        for start in START, START + 1:
            self.write("width = 300\nbudget = 1\nframes = 400\nignore = auto\n", start, rests=True)
            status, text = self.says("search", self.path("q.txt"))
            self.assertEqual(status, 0, text)
            first = text[text.index("a narrow search"):text.index("searches within a run")]
            self.assertIn("goal after", first)
            self.assertIn("which arrives", text)

    def test_searches_from_saved_states(self):
        """Each search within a run begins at a state that was kept when the run was played. It finds what it finds without that."""
        there, seen = improve.Mender.call, []
        said = lambda r: ([l for l in r[0].splitlines() if not re.match(r"\d+ layers|run:|top:", l)], r[1])

        def both(mender, name, way, *more, run=None):
            mine = there(mender, name, way, *more, run=run)
            if name != "play":
                i = more.index("--marks")
                full = there(mender, name + "a", way, *more[:i], *more[i + 2:], run=run)
                seen.append((said(mine) == said(full), mine[2] < full[2], more, said(mine), said(full)))
            return mine
        self.write("budget = 1\nlift = plain\nignore = auto\nniche = auto\n")
        kit.write(self.path("slow.fm2"), kit.Movie([(0, 0)] * START + self.slow_run()))
        with unittest.mock.patch.object(improve.Mender, "call", both):
            status, text = self.says("improve", self.path("q.txt"), self.path("slow.fm2"))
        self.assertEqual(status, 0, text)
        self.assertGreater(len(seen), 50)
        self.assertEqual([x[2:] for x in seen if not x[0]], [])
        self.assertGreater(sum(x[1] for x in seen), len(seen) // 2)

    def test_a_goal_within_a_window_of_held_inputs(self):
        """beam.c writes such a way frame by frame, but a run has one input for each layer."""
        class Told(improve.Mender):
            def call(self, name, way, *more, run=None):
                if name == "play": return "run: 9 inputs, score 9, arrives\ntop: " + " ".join(map(str, range(10))), [], 9
                return "goal after 3 inputs", ([(1, 0)] * 2 + [(2, 0)] * 2 + [(3, 0)], None, None), 50
        m = Told([], self.path("told"), [(9, 0)] * 9, [], 1, hold=2)
        found, leads, frames = m.window((1, None, 4, 32, 10, "", 0, 1))
        self.assertEqual(found, ((0, 7, 0), [(9, 0)] * 4 + [(1, 0), (2, 0), (3, 0)]))
        self.assertEqual((leads, frames, m.frames), ([], 50, 9))

    def test_a_budget_with_inputs_that_are_held(self):
        """The goal may be reached before the last input was held for long enough."""
        self.write("hold = 5\nwidth = 20\nbudget = 2\nlift = plain\nignore = auto\n")
        r = subprocess.run([sys.executable, "-B", os.path.join(ROUTE, "route.py"), "search", self.path("q.txt")],
                           env=dict(os.environ, ROUTE_CACHE=self.path("cache")), capture_output=True, text=True, timeout=600)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        pads = route.read_pads(self.path("q.fm2"))[START:]
        self.assertEqual(pads, [p for p in pads[::5] for _ in range(5)][:len(pads)])
        self.assertLessEqual(self.best, len(pads))
        ram = self.theirs(self.path("walker.nes"), [(0, 0)] * START + pads)
        self.assertGreaterEqual(ram[-2048 + 0x11], END)
        self.assertLess(ram[-2 * 2048 + 0x11], END)
        self.assertIn("a search of width", r.stdout)

    def test_a_start_that_cannot_be_kept(self):
        self.write("")
        for head, flags in (({"power-on.ram": "fill:FF"}, {}), ({"region": "pal"}, {}), ({}, {3: "r"})):
            kit.write(self.path("odd.rnm"), kit.Movie([(0, 0)] * START, flags, head))
            with open(self.path("p.txt"), "w") as f:
                f.write(QUESTION.replace("start.pads", "odd.rnm"))
            with self.assertRaises(route.Mistake):
                route.Question(self.path("p.txt"))

    def test_a_step_of_ones_own(self):
        image = walker()
        call = image.index(h("20"), 16 + 0x1000 + 40)
        with open(self.path("own.h"), "w") as f:
            f.write(OWN % tuple(image[at + 1] | image[at + 2] << 8 for at in (call, call + 3)))
        text = self.search("width = 200000\nlift = own.h\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n")
        self.assertIn("lift: 3840 of 3840 frames", text)
        self.assertIn("no way with these inputs is shorter", text)

    def test_a_wrong_lift_is_noticed(self):
        with open(self.path("own.h"), "w") as f:
            f.write("FN u32 lift_step(Ctx *c) { c->s->ram[0x11]++; return RT_OK; }\n")
        with self.assertRaises(AssertionError) as e:
            self.search("width = 300\nlift = own.h\nignore = 0x04 0x1A 0x70-0x7F 0x100-0x1FF\n")
        self.assertIn("do not reach the goal in the whole game", str(e.exception))
        self.assertFalse(os.path.exists(self.path("q.fm2")))


if __name__ == "__main__":
    unittest.main()
