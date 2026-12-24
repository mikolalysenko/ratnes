#!/usr/bin/env python3
"""Compares the fast path with the slow one on cartridges that no game is at hand for.

    tools/builder.sh run sh -c 'python3 -B tools/bench/fuzz.py /work/build/racecheck --mappers 0-599'

Every image has the same program and differs in its sizes and in what fills its banks. The
program runs from the console's own memory, so no bank switch can take it away. At random it
writes to the cartridge's registers, reads from anywhere, calls routines in whatever banks are
there, waits, turns the picture's parts on and off, and takes interrupts. A mapper that ratnes
does not have, or that refuses the sizes, is passed over.
"""
import argparse
import random
import subprocess
import sys
import tempfile
from pathlib import Path

IMPLIED = {
    "brk": 0x00, "php": 0x08, "clc": 0x18, "plp": 0x28, "sec": 0x38, "rti": 0x40, "pha": 0x48,
    "cli": 0x58, "rts": 0x60, "pla": 0x68, "sei": 0x78, "dey": 0x88, "txa": 0x8A, "tya": 0x98,
    "txs": 0x9A, "tay": 0xA8, "tax": 0xAA, "iny": 0xC8, "dex": 0xCA, "cld": 0xD8, "inx": 0xE8,
    "nop": 0xEA, "asl a": 0x0A, "rol a": 0x2A, "lsr a": 0x4A, "ror a": 0x6A,
}
BRANCH = {"bpl": 0x10, "bmi": 0x30, "bvc": 0x50, "bvs": 0x70, "bcc": 0x90, "bcs": 0xB0, "bne": 0xD0, "beq": 0xF0}
# Immediate, zero page, absolute, (zero page),y, absolute,x.
MODES = {
    "ora": (0x09, 0x05, 0x0D, 0x11, 0x1D), "and": (0x29, 0x25, 0x2D, 0x31, 0x3D),
    "eor": (0x49, 0x45, 0x4D, 0x51, 0x5D), "adc": (0x69, 0x65, 0x6D, 0x71, 0x7D),
    "sta": (None, 0x85, 0x8D, 0x91, 0x9D), "lda": (0xA9, 0xA5, 0xAD, 0xB1, 0xBD),
    "cmp": (0xC9, 0xC5, 0xCD, 0xD1, 0xDD), "ldx": (0xA2, 0xA6, 0xAE, None, None),
    "ldy": (0xA0, 0xA4, 0xAC, None, 0xBC), "stx": (None, 0x86, 0x8E, None, None),
    "sty": (None, 0x84, 0x8C, None, None), "bit": (None, 0x24, 0x2C, None, None),
    "inc": (None, 0xE6, 0xEE, None, 0xFE), "asl": (None, 0x06, 0x0E, None, 0x1E),
    "rol": (None, 0x26, 0x2E, None, 0x3E), "lsr": (None, 0x46, 0x4E, None, 0x5E),
    "jmp": (None, None, 0x4C, None, None), "jsr": (None, None, 0x20, None, None),
}


def assemble(text, origin):
    """A few hundred bytes of 6502 code; labels end in a colon, numbers are hexadecimal."""
    labels, out = {}, b""
    for last in (False, True):
        at, out = origin, bytearray()
        for line in text.splitlines():
            line = line.split(";")[0].strip()
            if not line:
                continue
            if line.endswith(":"):
                labels[line[:-1]] = at
                continue
            code = encode(line, at, labels, last)
            out += code
            at += len(code)
    return bytes(out), labels


def number(text, labels, last):
    if text.startswith("$"):
        return int(text[1:], 16)
    name, _, more = text.partition("+")
    return (labels[name] if name in labels or last else 0x300) + int(more or "0", 16)


def encode(line, at, labels, last):
    if line in IMPLIED:
        return bytes([IMPLIED[line]])
    name, _, operand = line.partition(" ")
    operand = operand.strip()
    if name in BRANCH:
        away = number(operand, labels, last) - at - 2
        if last and not -128 <= away <= 127:
            raise ValueError(f"branch too far: {line}")
        return bytes([BRANCH[name], away & 0xFF])
    modes = MODES[name]
    if operand.startswith("#"):
        return bytes([modes[0], number(operand[1:], labels, last) & 0xFF])
    if operand.startswith("("):
        return bytes([modes[3], number(operand[1:].split(")")[0], labels, last)])
    base, _, index = operand.partition(",")
    value = number(base, labels, last)
    if index:
        return bytes([modes[4], value & 0xFF, value >> 8])
    if base.startswith("$") and len(base) == 3 and modes[1] is not None:
        return bytes([modes[1], value])
    return bytes([modes[2], value & 0xFF, value >> 8])


# 00-03 random state, 10 pointer, 12 sum, 13 interrupts since the last step, 14 frames.
MAIN = """
start:
    lda #$40
    sta $4017
    ldx #$00
fill:
    jsr rnd
    sta $0200,x
    inx
    bne fill
step:
    lda #$00
    sta $13
    jsr rnd
    and #$0F
    cmp #$05
    bcs n1
    jsr poke
    jmp step
n1:
    cmp #$07
    bcs n2
    jsr peek
    jmp step
n2:
    cmp #$0B
    bcs n3
    jsr call
    jmp step
n3:
    cmp #$0C
    bcs n4
    jsr show
    jmp step
n4:
    cmp #$0D
    bcs n5
    jsr poll
    jmp step
n5:
    cmp #$0E
    bcs n6
    jsr count
    jmp step
n6:
    cmp #$0F
    bcs n7
    jsr video
    jmp step
n7:
    jsr rnd
    cmp #$40
    bcs n8
    lda #$02
    sta $4014
    jmp step
n8:
    cmp #$60
    bcs n9
    sta $4016
    lda $4016
    jmp step
n9:
    cli
    jmp step

rnd:
    lda $00
    asl a
    rol $01
    rol $02
    bcc rnd1
    eor #$2D
rnd1:
    sta $00
    eor $02
    adc $01
    rts

; A register: mostly at the start of a page.
place:
    jsr rnd
    sta $10
    jsr rnd
    cmp #$80
    bcs place1
    lda $10
    and #$03
    sta $10
    jmp place2
place1:
    cmp #$D0
    bcs place2
    lda $10
    and #$1F
    sta $10
place2:
    jsr rnd
    cmp #$40
    bcs place3
    ora #$80
place3:
    sta $11
    rts

poke:
    jsr place
    lda $11
    cmp #$41
    bcs poke1
    ora #$80
    sta $11
poke1:
    jsr rnd
    ldy #$00
    sta ($10),y
    rts

peek:
    jsr place
    lda $11
    cmp #$41
    bcs peek1
    ora #$C0
    sta $11
peek1:
    ldy #$00
    lda ($10),y
    eor $12
    sta $12
    rts

; A routine in some bank, if there is one.
call:
    jsr rnd
    and #$78
    ora #$85
    sta $11
    lda #$00
    sta $10
    ldy #$00
    lda ($10),y
    cmp #$A5
    bne call1
    iny
    lda ($10),y
    cmp #$5A
    bne call1
    iny
    lda ($10),y
    cmp #$C3
    bne call1
    lda $11
    sta there+2
    jsr there
call1:
    rts
there:
    jmp $8503

show:
    jsr rnd
    ora #$80
    sta $2000
    jsr rnd
    cmp #$30
    bcc show1
    ora #$18
show1:
    sta $2001
    jsr rnd
    sta $2005
    jsr rnd
    sta $2005
    rts

poll:
    ldx #$C0
poll1:
    bit $2002
    bmi poll2
    dex
    bne poll1
poll2:
    rts

count:
    jsr rnd
    tax
    and #$01
    beq count1
    inc $6000,x
    sta $7000,x
    lda $6100,x
count1:
    sta $6F00,x
    rts

video:
    jsr rnd
    cmp #$C0
    bcs video1
    rts
video1:
    lda $2002
    jsr rnd
    and #$3F
    sta $2006
    jsr rnd
    sta $2006
    ldx #$08
video2:
    jsr rnd
    sta $2007
    lda $2007
    dex
    bne video2
    rts

nmi:
    pha
    inc $14
    lda $14
    and #$07
    bne nmi1
    lda $2002
nmi1:
    pla
    rti

; Lets the program go on if nothing takes the interrupt away.
irq:
    pha
    inc $13
    lda $13
    cmp #$04
    bcs irq1
    lda $4015
    lda $12
    sta $E000
    pla
    rti
irq1:
    lda #$40
    sta $4017
    lda $4015
    pla
    plp
    php
    pla
    ora #$04
    pha
    lda $13
    rti
"""

# In every 2 KiB, so that it is there whatever the banks are.
STUB = """
    sei
    cld
    ldx #$FF
    txs
    lda #$00
    sta $2000
    sta $2001
    ldx #$00
copy:
    lda $F800,x
    sta $0300,x
    lda $F900,x
    sta $0400,x
    lda $FA00,x
    sta $0500,x
    inx
    bne copy
    lda $FFF6
    sta $00
    lda $FFF7
    sta $01
    lda $FFF8
    sta $02
    jmp $0300
"""

ROUTINE = """
    ldy #$55
again:
    lda ($10),y
    eor $12
    rol a
    sta $12
    sta $20
    dey
    bne again
    rts
"""


def banks(kib, rng):
    main, labels = assemble(MAIN, 0x300)
    stub, _ = assemble(STUB, 0xFF80)
    routine, _ = assemble(ROUTINE, 0x8503)
    if len(main) > 0x300 or len(stub) > 0x76:
        raise ValueError(f"the program has {len(main)} and {len(stub)} bytes")
    # The random numbers start the same everywhere.
    seed = rng.randbytes(2) + bytes([rng.randrange(1, 256)])
    out = bytearray(rng.randbytes(kib * 1024))
    for at in range(0, len(out), 0x800):
        out[at:at + len(main)] = main
        out[at + 0x500:at + 0x503] = b"\xA5\x5A\xC3"
        out[at + 0x503:at + 0x503 + len(routine)] = routine
        out[at + 0x504] = rng.choice([2, 4, 9, 30, 100, 255])
        out[at + 0x780:at + 0x780 + len(stub)] = stub
        out[at + 0x7F6:at + 0x7F9] = seed
        for n, target in ((0x7FA, labels["nmi"]), (0x7FC, 0xFF80), (0x7FE, labels["irq"])):
            out[at + n:at + n + 2] = target.to_bytes(2, "little")
    return bytes(out)


def shift(kib):
    """A NES 2.0 size of RAM, 64 bytes times a power of two."""
    size, count = kib * 1024, 0
    while 64 << count < size:
        count += 1
    return count if size else 0


def image(mapper, submapper, prg, chr_kib, chr_ram, ram, battery, wiring, rng):
    head = bytearray(b"NES\x1A")
    head += bytes([(prg // 16) & 0xFF, (chr_kib // 8) & 0xFF])
    head.append((mapper & 0x0F) << 4 | wiring | (2 if battery else 0))
    head.append(mapper & 0xF0 | 0x08)
    head.append((submapper & 0x0F) << 4 | (mapper >> 8) & 0x0F)
    head.append(((chr_kib // 8) >> 8) << 4 | (prg // 16) >> 8)
    head.append(shift(ram) << 4 if battery else shift(ram))
    head.append(shift(chr_ram))
    head += bytes(16 - len(head))
    return bytes(head) + banks(prg, rng) + rng.randbytes(chr_kib * 1024)


def numbers(text):
    for part in text.split(","):
        first, _, last = part.partition("-")
        yield from range(int(first), int(last or first) + 1)


def cases(args):
    if args.cases:
        for case in args.cases.split(","):
            yield tuple(int(n) for n in case.split("."))
        return
    for mapper in numbers(args.mappers):
        for submapper in numbers(args.submappers):
            for round_ in range(args.rounds):
                yield mapper, submapper, round_


def shapes(rng):
    """Sizes to try: program, patterns, pattern RAM, work RAM."""
    prg = rng.choice([32, 64, 128, 256, 256, 512, 512, 1024, 2048])
    kind = rng.randrange(4)
    chr_kib = 0 if kind == 0 else rng.choice([8, 32, 128, 256, 512])
    chr_ram = rng.choice([8, 8, 32]) if kind < 2 else 0
    return prg, chr_kib, chr_ram, rng.choice([0, 8, 8, 8, 32]), rng.random() < 0.3


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("exe")
    parser.add_argument("--mappers", default="0-599")
    parser.add_argument("--submappers", default="0")
    parser.add_argument("--rounds", type=int, default=1, help="images for each")
    parser.add_argument("--cases", default="", help="only these, as `83.0.1,115.0.0`")
    parser.add_argument("--frames", type=int, default=40)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--phases", type=int, default=1, help="power-on states of the clocks to go through, 48 at most")
    parser.add_argument("--race", default="compare-state")
    parser.add_argument("--chars", type=int, default=300, help="how much of the answers to show")
    parser.add_argument("--keep", default="", help="leave the last image here")
    args = parser.parse_args()
    ran = wrong = 0
    with tempfile.TemporaryDirectory() as temp:
        path = args.keep or str(Path(temp) / "fuzz.nes")
        for mapper, submapper, round_ in cases(args):
            rng = random.Random(f"{args.seed} {mapper} {submapper} {round_}")
            shape = shapes(rng)
            wiring = rng.choice([0, 1, 1, 0, 8, 9]) if rng.random() < 0.5 else rng.randrange(2)
            Path(path).write_bytes(image(mapper, submapper, *shape, wiring, rng))
            seed = args.seed + 100 * (round_ % args.phases)
            done = subprocess.run([args.exe, args.race, path, str(args.frames), str(seed)],
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            if done.returncode < 0 and not args.keep:
                print(f"{mapper}.{submapper}.{round_}: signal {-done.returncode}", flush=True)
            said = (done.stdout + done.stderr).decode(errors="replace").strip()
            if "power_on failed" in said or "bad rom" in said:
                continue
            ran += 1
            bad = done.returncode != 0
            wrong += bad
            print(f"{'WRONG' if bad else 'ok   '} {mapper}.{submapper}.{round_} {shape} {wiring} {said[:args.chars]}", flush=True)
    print(f"{ran} images, {wrong} wrong")
    sys.exit(wrong != 0)


if __name__ == "__main__":
    main()
