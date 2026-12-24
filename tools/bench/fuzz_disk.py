#!/usr/bin/env python3
"""Compares the fast path with the slow one on made-up disk systems, as `fuzz.py` does on cartridges.

    tools/builder.sh run sh -c 'python3 -B tools/bench/fuzz_disk.py /work/build/racecheck --rounds 50'

No disk of a real game is used. In the place of Nintendo's program are the tests' own ones, which
read a disk, write one and play a sound, a program that only waits in the adapter's RAM, where the
watchdog wakes it, and one that does all of it at random, from the console's memory or the adapter's.
"""
import argparse
import random
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent.parent / "tests")]

import fuzz
import speed
from fds_helpers import block, image, misc, player, reader, track, writer

# Registers, with what is always and what is never in a value for them.
PLACES = [
    (0x4020, 0x00, 0x00), (0x4021, 0x00, 0xF8), (0x4022, 0x00, 0x00), (0x4022, 0x03, 0x00),
    (0x4023, 0x83, 0x00), (0x4023, 0x01, 0x00), (0x4024, 0x00, 0x00), (0x4025, 0x25, 0x1A),
    (0x4025, 0x65, 0x12), (0x4025, 0xE5, 0x12), (0x4025, 0x61, 0x06), (0x4025, 0xE1, 0x06),
    (0x4025, 0x00, 0x00), (0x4026, 0x00, 0x00), (0x4080, 0x80, 0x40), (0x4080, 0x00, 0x80),
    (0x4082, 0x00, 0x00), (0x4083, 0x00, 0xC0), (0x4083, 0x00, 0x00), (0x4084, 0x00, 0x00),
    (0x4085, 0x00, 0x00), (0x4086, 0x00, 0x00), (0x4087, 0x00, 0x80), (0x4087, 0x80, 0x00),
    (0x4088, 0x00, 0x00), (0x4089, 0x00, 0x80), (0x4089, 0x80, 0x00), (0x408A, 0x00, 0x00),
    (0x4040, 0x00, 0x00), (0x4055, 0x00, 0x00), (0x407F, 0x00, 0x00), (0x4023, 0x02, 0x80),
]

POKE = """
poke:
    jsr rnd
    and #$1F
    tax
    lda lows,x
    sta $10
    lda #$40
    sta $11
    jsr rnd
    ora always,x
    and most,x
    ldy #$00
    sta ($10),y
    rts

peek:
    lda $4032
    sta $15
    jsr rnd
    cmp #$80
    bcs peek1
    and #$03
    ora #$30
    jmp peek2
peek1:
    and #$7F
    ora #$40
peek2:
    sta $10
    lda #$40
    sta $11
    ldy #$00
    lda ($10),y
    eor $12
    sta $12
    rts

; Memory of the adapter's, and a wait there.
call:
    jsr rnd
    tay
    and #$07
    ora #$A8
    sta $11
    lda #$00
    sta $10
call1:
    lda ($10),y
    eor $12
    sta ($10),y
    inc $B000,x
    dey
    bne call1
    rts
"""

IRQ = """
irq:
    pha
    inc $13
    lda $4030
    eor $12
    sta $12
    lda $4031
    sta $4024
    sta $C000,x
    lda $4015
    lda $13
    cmp #$20
    bcs irq1
    pla
    rti
irq1:
    pla
    plp
    php
    pla
    ora #$04
    pha
    lda $13
    rti
"""

STUB = """
    sei
    cld
    ldx #$FF
    txs
    lda #$00
    sta $2000
    sta $2001
    sta $4023
    lda #$83
    sta $4023
    ldx #$00
copy:
    lda $E000,x
    sta {0},x
    lda $E100,x
    sta {1},x
    lda $E200,x
    sta {2},x
    inx
    bne copy
    lda $FFF6
    sta $00
    lda $FFF7
    sta $01
    lda $FFF8
    sta $02
    jmp {0}
"""

SPIN = """
start:
    lda #$40
    sta $4017
    lda #$80
    sta $2000
    lda #$0A
    sta $2001
    cli
spin:
    jmp spin
nmi:
    inc $14
    lda #$02
    sta $4014
    lda $14
    sta $2005
    sta $2005
    rti
irq:
    inc $13
    lda $4030
    sta $12
    rti
"""


def wild():
    """`fuzz.MAIN` with this board's registers."""
    text = fuzz.MAIN
    head, rest = text[:text.index("; A register:")], text[text.index("show:"):]
    text = head + POKE + rest[:rest.index("; Lets the program go on")] + IRQ
    # It may write over some of the adapter's memory, but not itself.
    return text.replace("$6000,x", "$C100,x").replace("$7000,x", "$C200,x").replace("$6100,x", "$C300,x").replace("$6F00,x", "$C400,x")


def in_ram(text, origin, rng):
    """A program for the place of Nintendo's that runs `text` from `origin`."""
    tables = {name: origin + 0x2A0 + 32 * i for i, name in enumerate(("lows", "always", "most"))}
    for name, at in tables.items():
        text = text.replace(name, f"${at:04X}")
    main, labels = fuzz.assemble(text, origin)
    if len(main) > 0x2A0:
        raise ValueError(f"the program has {len(main)} bytes")
    out = bytearray(rng.randbytes(8192))
    out[:len(main)] = main
    out[0x2A0:0x300] = (bytes(a & 0xFF for a, _, _ in PLACES) + bytes(on for _, on, _ in PLACES)
                        + bytes(~off & 0xFF for _, _, off in PLACES))
    stub, _ = fuzz.assemble(STUB.format(*(f"${origin + 256 * i:04X}" for i in range(3))), 0xFF00)
    out[0x1F00:0x1F00 + len(stub)] = stub
    for n, target in ((0x1FFA, labels["nmi"]), (0x1FFC, 0xFF00), (0x1FFE, labels["irq"])):
        out[n:n + 2] = target.to_bytes(2, "little")
    return bytes(out)


def disks(rng):
    sides = []
    for _ in range(rng.randrange(1, 3)):
        blocks = [rng.randbytes(rng.randrange(1, 300)) for _ in range(rng.randrange(1, 6))]
        sides.append(track(blocks, lead_in=rng.choice([400, 2000, 28300]), gap=rng.choice([80, 976])))
    return misc(sides, protected=rng.random() < 0.3, stops=rng.random() < 0.7, ready=rng.choice([1, 20, 300]),
                back=rng.choice([1, 40, 300]), first=rng.choice([0, 1, 1, 1, 1, 1]))


KINDS = ("reader", "writer", "player", "spin", "wild", "wild", "wild", "wild")


def program(kind, rng):
    if kind == "reader":
        return reader()
    if kind == "writer":
        return writer(rng.randbytes(rng.randrange(1, 256)))
    if kind == "player":
        sound = [p for p in PLACES if p[0] >= 0x4040]
        writes = [(0x4089, 0x80)] + [(0x4040 + i, rng.randrange(64)) for i in range(64)]
        writes += [(0x4087, 0x80)] + [(0x4088, rng.randrange(8)) for _ in range(32)] + [(0x4089, 0)]
        for _ in range(40):
            addr, on, off = rng.choice(sound)
            writes.append((addr, (rng.randrange(256) | on) & ~off))
        return player(writes)
    return in_ram(SPIN if kind == "spin" else wild(), rng.choice([0x0300, 0x6200, 0x7F80, 0x9200, 0xDC00]), rng)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exe")
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--only", type=int, default=-1, help="only this round")
    parser.add_argument("--frames", type=int, default=60)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--race", default="compare-state")
    parser.add_argument("--time", action="store_true", help="only time the ways, in multiples of the console's speed")
    parser.add_argument("--chars", type=int, default=300, help="how much of the answers to show")
    args = parser.parse_args()
    wrong = 0
    rounds = range(args.rounds) if args.only < 0 else [args.only]
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "disk.nes"
        if args.time:
            speed.pin()
        for n in rounds:
            rng = random.Random(f"{args.seed} {n}")
            kind = KINDS[n % len(KINDS)]
            path.write_bytes(image(program(kind, rng), disks(rng)))
            if args.time:
                times = [min(speed.cpu_seconds([args.exe, way, str(path), str(args.frames), "0"])[0] for _ in range(3))
                         for way in ("slow", "quick", "play")]
                slow, quick, play = (args.frames / speed.NTSC / t for t in times)
                print(f"{n} {kind} {slow:.2f}x the slow way, {quick:.0f}x the fast way, {play:.0f}x with picture and sound", flush=True)
                continue
            done = subprocess.run([args.exe, args.race, str(path), str(args.frames), str(args.seed)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            said = (done.stdout + done.stderr).decode(errors="replace").strip()
            wrong += done.returncode != 0
            print(f"{'WRONG' if done.returncode else 'ok   '} {n} {kind} {said[:args.chars]}", flush=True)
    if not args.time:
        print(f"{len(rounds)} images, {wrong} wrong")
    sys.exit(wrong != 0)


if __name__ == "__main__":
    main()
