"""Tests of the CPU alone: what each opcode does to the registers, the flags, the stack pointer and memory, and how
many cycles it takes, from four random states each."""
import random

import asm
from case import Case

# What these two do depends on the chip and its temperature:
# https://www.nesdev.org/wiki/Visual6502wiki/6502_Opcode_8B_(XAA,_ANE)
UNSTEADY = {"ane", "lxa"}
FLOW = {"jmp", "jsr", "rts", "rti", "brk", "bpl", "bmi", "bvc", "bvs", "bcc", "bcs", "bne", "beq"}
STACK = {"pha", "php", "pla", "plp", "txs", "tsx", "tas"}
WHERE = {"zp": "$%02X", "zpx": "$%02X,x", "zpy": "$%02X,y", "abs": "a:$%04X", "abx": "a:$%04X,x", "aby": "a:$%04X,y",
         "inx": "($%02X,x)", "iny": "($%02X),y"}
# What these store is also the page that they store to if the index leads into the next one: not the runner's, please.
STORED = {"shx": lambda a, x, y: x, "shy": lambda a, x, y: y, "sha": lambda a, x, y: a & x, "tas": lambda a, x, y: a & x,
          "shs": lambda a, x, y: a & x}
FLAGS = {"bpl": 0x80, "bmi": 0x80, "bvc": 0x40, "bvs": 0x40, "bcc": 1, "bcs": 1, "bne": 2, "beq": 2}


def begin(r, x, y, a, p):
    return "lda #$%02X\npha\nlda #$%02X\nldx #$%02X\nldy #$%02X\nplp\n" % (p, a, x, y)


def end(at, cell):
    """Stores A, X, Y, the flags, S and the byte that the opcode worked on."""
    lines = "php\nsta $%04X\nstx $%04X\nsty $%04X\npla\nsta $%04X\ntsx\nstx $%04X\n" % tuple(range(at, at + 5))
    return lines + ("lda $%04X\nsta $%04X\n" % (cell, at + 5) if cell else "")


def operand(r, mode, x, y):
    """An operand for the mode, what must be set up for it, and the byte of RAM that it reaches."""
    cell = 0x0600 + r.randrange(0xF0) + r.choice([0, 0x100])
    if mode == "imp":
        return "", "", None
    if mode == "imm":
        return "#$%02X" % r.randrange(256), "", None
    if mode in ("zp", "zpx", "zpy"):
        cell = 0x10 + r.randrange(0xE0)
        step = {"zp": 0, "zpx": x, "zpy": y}[mode]
        return WHERE[mode] % (cell - step & 0xFF), "", cell
    if mode in ("abs", "abx", "aby"):
        return WHERE[mode] % (cell - {"abs": 0, "abx": x, "aby": y}[mode]), "", cell
    zp = 0x10 + r.randrange(0xE0)
    at = cell - (y if mode == "iny" else 0)
    setup = "lda #$%02X\nsta $%02X\nlda #$%02X\nsta $%02X\n" % (at & 0xFF, zp, at >> 8, zp + 1)
    return WHERE[mode] % (zp - (x if mode == "inx" else 0) & 0xFF), setup, cell


def one(op, name, mode):
    """The test of one opcode. It is written as a byte, since some have more than one."""
    r = random.Random("opcode %02X" % op)
    code = ""
    for k in range(4):
        x, y, a, p = (r.randrange(256) for _ in range(4))
        while name in STORED and STORED[name](a, x, y) & 7 in (4, 5):
            x, y, a, p = (r.randrange(256) for _ in range(4))
        text, setup, cell = operand(r, mode, x, y)
        made, _ = asm.assemble("%s %s" % (name, text), 0x8000)
        code += setup
        if cell:
            code += "lda #$%02X\nsta $%04X\n" % (r.randrange(256), cell)
        if name in ("txs", "tas"):          # keep the stack out of the runner's way
            code += "tsx\nstx $80\n"
        if name in ("pla", "plp"):
            code += "lda #$%02X\npha\n" % r.randrange(256)
        # Interrupts can't come here, so I is free as well. D does nothing on this CPU.
        code += begin(r, x, y, a, p | 0x04)
        code += ".byte %s\n" % ",".join("$%02X" % b for b in bytes([op]) + made[1:])
        if name == "txs" or name == "tas":
            code += "php\nsta $%04X\npla\nsta $%04X\ntsx\nstx $%04X\nldx $80\ntxs\n" % tuple(0x300 + 6 * k + i for i in range(3))
            code += "lda $%04X\nsta $%04X\n" % (cell, 0x303 + 6 * k) if cell else ""
        elif name in ("pha", "php"):
            code += "pla\nsta $%04X\n" % (0x305 + 6 * k) + end(0x300 + 6 * k, None)
        else:
            code += end(0x300 + 6 * k, cell)
    return Case("CPU OPCODES", "%02X %s %s" % (op, name.upper(), mode.upper()), code, 24)


def branch(op, name):
    """Not taken, taken, taken into the next page and into the one before."""
    take = FLAGS[name] if name in ("bmi", "bvs", "bcs", "beq") else 0
    skip = FLAGS[name] - take
    code = "ldy #0\n"
    code += "lda #$%02X\npha\nplp\n%s a1\niny\na1: sty $0300\n" % (skip | 4, name)
    code += "lda #$%02X\npha\nplp\n%s a2\niny\na2: sty $0301\njmp a3\n" % (take | 4, name)
    code += ".align 256\n.fill 240\na3: lda #$%02X\npha\nplp\nnop\nnop\n%s a4\niny\n.fill 12\na4: sty $0302\n" % (take | 4, name)
    code += "jmp a6\n.align 256\n.fill 236\na5: iny\nsty $0303\njmp a7\n.fill 20\n"
    code += "a6: lda #$%02X\npha\nplp\n%s a5\na7: nop\n" % (take | 4, name)
    return Case("CPU OPCODES", "%02X %s" % (op, name.upper()), code, 4)


def flow():
    """The jumps, with what they leave on the stack."""
    top = "ldx #$FF\ntxs\n"
    # The address on the stack, less that of f1, and the two bytes below it.
    dump = "lda $01FE\nsec\nsbc #<f1\nsta $0300\nlda $01FF\nsbc #>f1\nsta $0301\nlda $01FD\nsta $0302\nlda $01FC\nsta $0303\n"
    end_s = "tsx\nstx $0304\n"
    yield "20 JSR", top + "jsr f1\nf1: " + end_s + dump
    yield "60 RTS", top + "lda #>f1-1\npha\nlda #<f1-1\npha\nrts\nnop\nf1: " + end_s + dump
    yield "60 RTS TO $XX00", top + "lda #>f0\npha\nlda #<f0\npha\nrts\n.align 256\n.fill 255\nf0: nop\nf1: " + end_s + dump
    yield "40 RTI", top + "lda #>f1\npha\nlda #<f1\npha\nlda #$EB\npha\nrti\nnop\nf1: php\npla\nsta $0305\n" + end_s
    yield "4C JMP", "ldy #1\njmp f1\niny\nf1: sty $0300\n"
    yield "6C JMP IND", ("lda #<f1\nsta $06FF\nlda #>f1\nsta $0600\nlda #>f2\nsta $0700\nldy #1\njmp ($06FF)\n"
                         "f1: sty $0300\njmp f3\n.align 256\nf2: iny\nnop\nnop\njmp f1\nf3: nop\n")
    yield "00 BRK", (top + "lda #<f1\nsta irq_to\nlda #>f1\nsta irq_to+1\nlda #$C3\npha\nplp\nbrk\nnop\nnop\nnop\n"
                     "f1: php\npla\nsta $0305\n" + end_s + dump)


# The opcodes that do the same as another one, which is the one that `asm` writes.
# https://www.nesdev.org/wiki/CPU_unofficial_opcodes
TWINS = {0x2B: ("anc", "imm"), 0xEB: ("sbc", "imm")}
TWINS.update({op: ("nop", "imp") for op in (0x1A, 0x3A, 0x5A, 0x7A, 0xDA, 0xFA)})
TWINS.update({op: ("nop", "imm") for op in (0x82, 0x89, 0xC2, 0xE2)})
TWINS.update({op: ("nop", "zp") for op in (0x44, 0x64)})
TWINS.update({op: ("nop", "zpx") for op in (0x34, 0x54, 0x74, 0xD4, 0xF4)})
TWINS.update({op: ("nop", "abx") for op in (0x3C, 0x5C, 0x7C, 0xDC, 0xFC)})


def cases():
    names = {op: (name, mode) for name, modes in asm.table().items() for mode, op in modes.items()}
    names.update(TWINS)
    for op in range(256):
        if op not in names:
            continue            # it stops the CPU
        name, mode = names[op]
        if name in UNSTEADY or name in ("jmp", "jsr", "rts", "rti", "brk"):
            continue
        yield branch(op, name) if name in FLAGS else one(op, name, mode)
    for name, code in flow():
        yield Case("CPU OPCODES", name, code, 6)
