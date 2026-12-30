"""Random programs: all opcodes but the unsteady ones, on RAM and ROM, with sample fetches, sprite DMA, the frame
counter's register and interrupts in between. What counts is A, X, Y, the flags, S, a checksum of the memory that they
worked on, what the interrupt handler saw, and the number of cycles.

They are for what nobody thought of. Now and then one of them writes where a console would answer (the PPU, the
board, the runner's own memory); the chip's run finds that out, and such a program is left out of the ROM."""
import random

from case import Case, pause

IMPLIED = "nop clc sec cld sed clv tax txa tay tya inx iny dex dey".split()
IMMEDIATE = "ora and eor adc lda cmp sbc ldx ldy cpx cpy anc asr arr axs".split()
LOADS = "ora and eor adc lda cmp sbc ldx ldy bit cpx cpy lax".split()
STORES = "sta stx sty sax".split()
CHANGES = "asl lsr rol ror inc dec slo rla sre rra dcp isc".split()
MODES = {
    "ora and eor adc lda cmp sbc": "zp zpx abs abx aby inx iny", "sta": "zp zpx abs abx aby inx iny",
    "ldx": "zp zpy abs aby", "ldy": "zp zpx abs abx", "bit": "zp abs", "cpx cpy": "zp abs",
    "stx": "zp zpy abs", "sty": "zp zpx abs", "sax": "zp zpy abs inx", "lax": "zp zpy abs aby inx iny",
    "asl lsr rol ror inc dec": "zp zpx abs abx", "slo rla sre rra dcp isc": "zp zpx abs abx aby inx iny",
}
MODES = {name: modes.split() for names, modes in MODES.items() for name in names.split()}
SHAPE = {"zp": "$%02X", "zpx": "$%02X,x", "zpy": "$%02X,y", "abs": "a:$%04X", "abx": "a:$%04X,x", "aby": "a:$%04X,y",
         "inx": "($%02X,x)", "iny": "($%02X),y"}
KINDS = ("CPU", "DMA", "IRQ")


def memory(r, name):
    mode = r.choice(MODES[name])
    if name not in LOADS and r.random() < 0.9:      # a pointer may lead anywhere by now
        mode = r.choice([m for m in MODES[name] if m not in ("inx", "iny")])
    if mode in ("zp", "zpx", "zpy", "inx", "iny"):
        return "%s %s\n" % (name, SHAPE[mode] % r.randrange(256))
    rom = name in LOADS and r.random() < 0.3
    at = r.randrange(0xC000, 0xDE00) if rom else r.choice((0x0200, 0x0600, 0x0700)) + r.randrange(256)
    if mode != "abs" and not rom:
        at = 0x0600 + r.randrange(256)      # an index can't take it out of $0600 to $07FF
    return "%s %s\n" % (name, SHAPE[mode] % at)


def chip_register(r, kind):
    """Something about the sound chip that the CPU can feel."""
    pick = r.random()
    if pick < 0.30:
        return "lda #$%02X\nsta $4015\n" % r.choice((0x10, 0x10, 0x1F, 0x00, 0x0F))
    if pick < 0.45:
        return "lda $4015\n"
    if pick < 0.60:
        high = r.choice((0x00, 0x40, 0x80)) if kind == "IRQ" else r.choice((0x00, 0x40))
        return "lda #$%02X\nsta $4010\n" % (high | r.randrange(12, 16))
    if pick < 0.70:
        return "lda #$%02X\nsta $4013\n" % r.choice((0, 0, 1, 2))
    if pick < 0.78:
        return "lda #$%02X\nsta $4012\n" % r.randrange(0x70)
    if pick < 0.86:
        return "lda #$%02X\nsta $4014\n" % r.choice((0x02, 0x06, 0x07, 0xC0, 0xD1))
    return "lda #$%02X\nsta $%04X\n" % (r.randrange(256), r.choice((0x4000, 0x4003, 0x4007, 0x400B, 0x400F, 0x4008)))


def program(r, kind):
    lines, label = [], 0
    for _ in range(r.randrange(40, 75)):
        pick = r.random()
        if kind != "CPU" and pick < 0.14:
            lines.append(chip_register(r, kind))
        elif kind == "IRQ" and pick < 0.19:
            lines.append(r.choice(("cli\n", "cli\n", "sei\n", "php\ncli\nplp\n", "brk\nnop\n")))
        elif pick < 0.36:
            lines.append(r.choice(IMPLIED) + "\n")
        elif pick < 0.50:
            lines.append("%s #$%02X\n" % (r.choice(IMMEDIATE), r.randrange(256)))
        elif pick < 0.64:
            lines.append(memory(r, r.choice(LOADS)))
        elif pick < 0.75:
            lines.append(memory(r, r.choice(STORES)))
        elif pick < 0.86:
            lines.append(memory(r, r.choice(CHANGES)))
        elif pick < 0.92:
            label += 1
            lines.append("%s over%d\n%s\nover%d: " % (r.choice("bpl bmi bvc bvs bcc bcs bne beq".split()), label,
                                                r.choice(IMPLIED), label))
        elif pick < 0.96:
            lines.append(r.choice(("pha\npla\n", "php\npla\n", "pha\nplp\nsei\n" if kind != "IRQ" else "php\nplp\n", "jsr nothing\n")))
        else:
            lines.append(pause(r.randrange(2, 24)))
    return "".join(lines)


START = """tsx
stx $03F0
lda #<h1
sta irq_to
lda #>h1
sta irq_to+1
lda #0
sta $03F1
"""
# The handler counts, and folds in what $4015 shows and where it came from.
HANDLER = """jmp e1
h1: pha
txa
pha
tsx
lda $0103,x
eor $0104,x
eor $4015
rol a
eor $03F2
sta $03F2
inc $03F1
pla
tax
pla
rti
"""
END = """e1: php
sei
cld
sta $0300
stx $0301
sty $0302
pla
sta $0303
tsx
stx $0304
ldx $03F0
txs
lda $03F1
sta $0305
lda $03F2
sta $0306
lda #0
sta $4015
jsr fold
sta $0307
sty $0308
"""


def cases():
    for number in range(480):
        kind = KINDS[number % 3]
        r = random.Random("random %d" % number)
        yield Case("RANDOM " + kind, "%s %03d" % (kind, number), START + program(r, kind) + HANDLER + END, 9,
                   source="chip, if it can")
