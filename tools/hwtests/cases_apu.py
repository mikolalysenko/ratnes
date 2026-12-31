"""Tests of the sound chip's half of the 2A03 that a program can see: the frame counter, the length counters, the
sample channel, its DMA and that of the sprites, and interrupts.

A test begins at rate $F with a byte in the DMC's buffer and the channel stopped. The output unit takes that byte at
TURN, and comes back each 432 cycles. So a sample that a test starts at once is fetched from TURN on, in a refill,
and one that it starts later finds the buffer empty, which makes a load. The two halves of the APU's cycle fall the
same way in every test. The frame counter was reset shortly before.
https://www.nesdev.org/wiki/APU_DMC https://www.nesdev.org/wiki/DMA
"""
from case import Case, Script

TURN = 399              # the first cycle that a refill takes from the CPU, measured on the chip
PERIOD = 432
TIMER = {"PULSE 1": 0x4003, "PULSE 2": 0x4007, "TRIANGLE": 0x400B, "NOISE": 0x400F}
HALT = {"PULSE 1": (0x4000, 0x20), "PULSE 2": (0x4004, 0x20), "TRIANGLE": (0x4008, 0x80), "NOISE": (0x400C, 0x20)}
BIT = {"PULSE 1": 1, "PULSE 2": 2, "TRIANGLE": 4, "NOISE": 8}


def handler(label):
    return "lda #<%s\nsta $041A\nlda #>%s\nsta $041B\n" % (label, label)


def many(group, series, shifts, make, count, timed=True, steady=False):
    """The same test at several times. `make(k)` gives its code. `steady`: the time must not matter."""
    for k in shifts:
        yield Case(group, "%s %+d" % (series, k), make(k), count, timed, series=series, shift=k, steady=steady)


# ---- length counters ----

def lengths():
    """The table: how many half frames each of the 32 values lasts. $4017 with bit 7 clocks the counters at once.
    https://www.nesdev.org/wiki/APU_Length_Counter"""
    for name, at in TIMER.items():
        for half in (0, 1):
            code = Script().put(BIT[name], 0x4015).put(0, HALT[name][0]).text + "ldx #0\n"
            code += "l1: txa\nasl a\nasl a\nasl a\n%ssta $%04X\nldy #0\n" % ("ora #$80\n" if half else "", at)
            code += "l2: lda #$%02X\nbit $4015\nbeq l3\nlda #$C0\nsta $4017\niny\nbne l2\n" % BIT[name]
            code += "l3: tya\nsta $0300,x\ninx\ncpx #16\nbne l1\n"
            yield Case("LENGTH COUNTERS", "%s TABLE %s" % (name, "10-1F" if half else "00-0F"), code, 16, timed=False)


def length_switches():
    """$4015 empties a counter when it switches a channel off, and a write to a channel that is off sets nothing."""
    def load(s):
        for at in TIMER.values():
            s.put(0x08, at)
        return s
    s = load(Script().put(0x0F, 0x4015)).look(0x4015, 0).put(0x05, 0x4015).look(0x4015, 1).put(0x0F, 0x4015)
    s.look(0x4015, 2).put(0x00, 0x4015)
    yield Case("LENGTH COUNTERS", "SWITCHING CHANNELS OFF", load(s).put(0x0F, 0x4015).look(0x4015, 3).text, 4)
    for name, at in TIMER.items():
        where, bit = HALT[name]
        s = Script().put(BIT[name], 0x4015).put(bit, where).put(0x18, at)      # two half frames, but halted
        s.put(0xC0, 0x4017).put(0xC0, 0x4017).put(0xC0, 0x4017).look(0x4015, 0).put(0, where)
        s.put(0xC0, 0x4017).look(0x4015, 1).put(0xC0, 0x4017).look(0x4015, 2)
        yield Case("LENGTH COUNTERS", "%s HALTED" % name, s.text, 3, timed=False)


COUNT = "ldy #0\nlda #$%02X\nl1: bit $4015\nbeq l2\nldx #$C0\nstx $4017\niny\ncpy #40\nbne l1\nl2: sty $0300\n"
HALF = 14913


def length_edges():
    """The halt flag or a new length written around the clock of the first half frame. The page above: the flag
    takes effect late, and a new length is ignored if it comes with the clock and the counter isn't 0."""
    for name, at in TIMER.items():
        where, bit = HALT[name]
        for what, first, value, place in (("HALT", 0, bit, where), ("RESUME", bit, 0, where), ("LENGTH", 0, 0x10, at)):
            def make(k):
                s = Script().put(BIT[name], 0x4015).put(first, where).until(40).put(0x40, 0x4017)
                begin = s.t
                s.put(0x08 if what == "LENGTH" else 0x28, at).until(begin + HALF - 6 + k)
                s.put(value, place).until(begin + HALF + 60)
                return (s.put(0, where) if what == "HALT" else s).text + COUNT % BIT[name]
            yield from many("LENGTH COUNTERS", "%s %s" % (name, what), range(-1, 6), make, 1, timed=False)


# ---- frame counter ----

def frame_counter():
    """When its clocks and its flag come, seen from both halves of the APU's cycle.
    https://www.nesdev.org/wiki/APU_Frame_Counter"""
    for odd in (0, 1):
        for mode, step, load, clocks in ((0x40, 14913, 0x18, 1), (0x40, 29829, 0x18, 0), (0xC0, 14913, 0x18, 0),
                                         (0xC0, 37281, 0x28, 1)):
            def make(k):
                s = Script().put(1, 0x4015).put(0, 0x4000).put(load, 0x4003)
                for _ in range(clocks):
                    s.put(0xC0, 0x4017)
                s.until(60 + odd).put(mode, 0x4017)
                return s.until(s.t + step - 4 + k).look(0x4015, 0).until(s.t + 20).look(0x4015, 1).text
            yield from many("FRAME COUNTER", "MODE %02X STEP %d %d" % (mode, step, odd), range(-1, 6), make, 2, timed=False)

        def flag(k):
            s = Script().until(60 + odd).put(0, 0x4017)
            s.until(s.t + 29822 + k).do("lda $4015\nldx $4015\nldy $4015\nsta $0300\nstx $0301\nsty $0302\n")
            return s.look(0x4015, 3).text
        yield from many("FRAME COUNTER", "FLAG %d" % odd, range(-1, 9), flag, 4, timed=False)
        for value in (0x00, 0x40, 0x80):
            def rewritten(k):
                s = Script().until(60 + odd).put(0, 0x4017)
                return s.until(s.t + 29820 + k).put(value, 0x4017).look(0x4015, 0).until(s.t + 9).look(0x4015, 1).text
            yield from many("FRAME COUNTER", "FLAG, THEN %02X %d" % (value, odd), range(-1, 9), rewritten, 2, timed=False,
                            steady=value == 0x40)


CHANGE = """ldx #0
stx $0340
c1: ldy #1
sty $4015
ldy #0
sty $4000
sty $4003
lda $4015
ldy #$%(old)02X
sty $4017
lda $0340
clc
adc #%(low)d
ldx #%(high)d
jsr pause
ldy #$%(new)02X
sty $4017
nop
nop
lda $4015
pha
ldy #0
c2: lda $4015
and #1
beq c3
lda #$C0
sta $4017
bit $00
iny
bne c2
c3: sty $00
lda $0340
asl a
tax
pla
sta $0300,x
lda $00
sta $0301,x
lda #%(last)d
sec
sbc $0340
ldx #0
jsr pause
inc $0340
lda $0340
cmp #%(last)d+1
bne c1
"""


def mode_changes():
    """A write to $4017 at nine distances around a step of the sequence that runs, which goes on for 2 or 3 cycles more.
    For each distance: $4015 behind the write, and how many half frames a length of 10 has left. The new mode counts
    for the flag from the cycle of the write on, for the half frame at 29,829 from the next one on, and the half
    frame at 37,281 comes in both modes. An inhibited flag shows for two cycles, and a write that lifts the inhibit
    in them makes it stay if the new mode has four steps. No document has this; it is read from the chip's transistors."""
    todo = [(old, new, 29829) for old in (0x00, 0x40, 0x80, 0xC0) for new in (0x00, 0x40, 0x80, 0xC0)]
    todo += [(old, new, 14913) for old in (0x00, 0x80) for new in (0x00, 0x80)]
    todo += [(0x80, new, 37281) for new in (0x00, 0x80)]
    for old, new, step in todo:
        for half in (0, 1):
            wait = step - 3 - 304       # the first write comes 3 cycles before the step
            assert (wait & 0xFF) + 8 < 256
            code = CHANGE % dict(old=old, new=new, low=wait & 0xFF, high=wait >> 8, last=8)
            yield Case("MODE CHANGES", "%02X TO %02X AT %d %d" % (old, new, step, half), "jmp *+3\n" * (1 - half) + code, 18,
                       timed=False)


# ---- the sample channel ----

def sample_rates():
    """Four samples of one byte at each rate, timed by $4015."""
    for rate in range(16):
        code = Script().put(0, 0x4013).put(rate, 0x4010).put(0x10, 0x4015).text
        code += "".join("r%d: bit $4015\nbne r%d\nsta $4015\n" % (i, i) for i in range(4))
        yield Case("DMC", "RATE %X" % rate, code + "lda $4015\nsta $0300\n", 1)


def rate_changes():
    """$4010 written around the moment at which the channel's timer starts again. It takes the rate that is there then, so
    a write in time makes the whole next step long or short. A fetch waits for the output unit's eighth step and tells
    when that was. Found with a game that changes the rate just there.
    https://www.nesdev.org/wiki/APU_DMC"""
    for rate in (0x00, 0x0B, 0x0E):
        def make(k):
            s = Script().put(0, 0x4013).put(0x0F, 0x4010).put(0x10, 0x4015).until(TURN + 20).put(0x10, 0x4015)
            s.do("lda #$%02X\n" % rate).until(TURN + PERIOD // 8 * 3 - 3 + k).do("sta $4010\n")
            return s.text + "lda #$10\nr0: bit $4015\nbne r0\nlda $4015\nsta $0300\n"
        yield from many("DMC", "RATE F TO %X" % rate, range(-9, 7), make, 1)


def sample_flags():
    """The interrupt flag, the loop flag and whether bytes are left, before the first fetch and after each."""
    for flags in (0x00, 0x40, 0x80, 0xC0):
        for length in (0, 1):
            s = Script().put(length, 0x4013).put(flags | 0x0F, 0x4010).put(0x10, 0x4015)
            for i in range(4):
                s.until(TURN - 40 + PERIOD * i).look(0x4015, i)
            s.until(TURN + 60 + 3 * PERIOD).put(0x0F, 0x4010).look(0x4015, 4).put(0x10, 0x4015).look(0x4015, 5).put(0, 0x4015).look(0x4015, 6)
            yield Case("DMC", "FLAGS %02X LENGTH %02X" % (flags, 16 * length + 1), s.text, 7)


def sample_stops():
    """$4015 stops the channel around a fetch, and perhaps starts it again. A byte that arrives after the stop is
    kept: it is played, it ends the sample, and with it in the buffer a new start fetches nothing. No document has
    this; it is read from the chip's transistors.

    A stop 1 or 2 cycles before the output unit takes the buffer is a race between two gates, which the simulation
    can't decide: it makes the whole fetch, and a console gives it up after a cycle (AccuracyCoin, "Explicit DMA Abort").
    So the sample of one byte has no test there. With two bytes both ways take equally long and leave the same."""
    for length, flags in ((0, 0x80), (1, 0x00), (1, 0x40)):
        for gap in (0, 4, 7, 10):
            def make(k):
                s = Script().put(length, 0x4013).put(flags | 0x0F, 0x4010).put(0x10, 0x4015)
                s.until(TURN - 9 + k).do("ldy #0\nlda #$10\nsty $4015\n")
                if gap:
                    s.until(s.t + gap - 4).do("sta $4015\n")
                s.until(TURN + 30).look(0x4015, 0).put(0x10, 0x4015).until(TURN + 60).look(0x4015, 1)
                return s.until(TURN + PERIOD + 40).look(0x4015, 2).put(0x10, 0x4015).look(0x4015, 3).text
            what = "STOP" if not gap else "STOP, START %d" % gap
            near = [k for k in range(-6, 8) if length or k not in (-1, 0)]
            yield from many("DMC", "%s L%d F%02X" % (what, length, flags), near, make, 4)


def looks():
    """$4015 read while a fetch holds the CPU. Bit 5 isn't driven, so it shows what was on the bus last."""
    for length, flags in ((0, 0x80), (1, 0x00)):
        def make(k):
            s = Script().put(length, 0x4013).put(flags | 0x0F, 0x4010).put(0x10, 0x4015)
            return s.until(TURN - 6 + k).look(0x4015, 0).look(0x4015, 1).text
        yield from many("DMC", "LOOK AT A FETCH L%d" % length, range(0, 9), make, 2)


# ---- DMA ----

# What the CPU can be doing when a DMA wants the bus: only a read lets it in. The unstable stores at the end lose
# the high byte of the address if a DMA comes before their last cycle.
# https://www.nesdev.org/wiki/DMA https://www.nesdev.org/wiki/CPU_unofficial_opcodes
DOING = {
    "NOP": "nop\nnop\nnop\nnop\nnop\n", "LDA": "lda $0600\nlda $0601\nlda $0602\n", "STA": "sta $0600\nsta $0601\nsta $0602\n",
    "INC": "inc $0600\ninc $0600\n", "INC,X": "inc $05E1,x\ninc $05E1,x\n", "JSR": "jsr nothing\n",
    "PHA": "pha\npha\npla\npla\n", "STA (),Y": "sta ($20),y\nsta ($20),y\n", "BRK": "brk\nnop\n", "RTI": "rti\nt1: nop\n",
    "SHA": "sha ($20),y\nnop\nnop\n", "SHX": "shx $0600,y\nnop\nnop\n", "SHY": "shy $0600,x\nnop\nnop\n",
    "SHX PAGE": "shx $05FF,y\nnop\nnop\n", "SHS": "shs $0600,y\nldx $22\ntxs\n",
}
# On a page crossing the address is masked as well, and that it stays whether a DMA comes or not. From $06FF with $32 the byte
# goes to $0200, and nothing to $0700. https://www.nesdev.org/wiki/Programming_with_unofficial_opcodes
WHERE = "lda $0200\nsta $0600\nlda $0700\nsta $0601\n"
CROSSING = {
    "SHA": "sha $06FF,y\n" + WHERE, "SHX": "shx $06FF,y\n" + WHERE, "SHY": "shy $06FF,x\n" + WHERE,
    "SHS": "shs $06FF,y\nldx $22\ntxs\n" + WHERE,
}
STEADY = ("NOP", "LDA", "RTI")          # these only read


def ready(what):
    """What an instruction needs, before the clock matters. The interrupt's handler goes on behind the text."""
    s = Script("lda #$00\nsta $20\nlda #$06\nsta $21\ntsx\nstx $22\n" + handler("t2"))
    if what == "RTI":
        s.do("lda #>t1\npha\nlda #<t1\npha\nphp\n")
    return s.put(1, 0x4013).put(0x0F, 0x4010)


REGISTERS = "ldx #$1F\nldy #$01\nlda #$%s\n"            # with $1F in $4015 the sample starts
BEHIND = "jmp t3\nt2: pla\npla\npla\nt3: lda $4015\nsta $0300\n" + "".join(
    "lda $%04X\nsta $%04X\n" % (at, 0x0301 + i) for i, at in enumerate((0x0600, 0x0601, 0x061F)))


def dma_and_cpu():
    for what, text in DOING.items():
        values = REGISTERS % ("FF" if what[:2] == "SH" else "5A")

        def refill(k):
            return ready(what).put(0x1F, 0x4015).until(TURN - 18 + k).do(values).text + text + BEHIND
        yield from many("DMC DMA, REFILLS", what, range(0, 13), refill, 4, steady=what in STEADY)
        for half in (0, 1):
            def load(k):
                s = ready(what).until(TURN + 60 + half).do(values + "stx $4015\n")
                return s.until(s.t + k).text + text + BEHIND
            # A load comes 3 or 4 cycles after the write, so it meets the first cycles only.
            for k in (0, *range(2, 5)):
                yield Case("DMC DMA, LOADS", "%s, HALF %d +%d" % (what, half, k), load(k), 4)


def crossings():
    """The same for the unstable stores that cross a page, with $32 in the register that goes into the byte."""
    for what, text in CROSSING.items():
        x, y, start = ("01", "32", "sty") if what == "SHY" else ("32", "01", "stx")
        values = "ldx #$%s\nldy #$%s\nlda #$FF\n" % (x, y)

        def refill(k):
            return ready(what).put(0x1F, 0x4015).until(TURN - 18 + k).do(values).text + text + BEHIND
        yield from many("STORES THAT CROSS A PAGE", what + " REFILL", range(4, 13), refill, 4)

        def load(k):
            s = ready(what).until(TURN + 60 + k % 2).do(values + start + " $4015\n")
            return s.until(s.t + (0, 0, 2, 3)[k]).text + text + BEHIND
        yield from many("STORES THAT CROSS A PAGE", what + " LOAD", range(4), load, 4)


def conflicts():
    """The refill of a sample's 22nd byte, at $C015, while the CPU waits to read $4000: the sound chip then answers that
    address as its $4015 too, which clears the frame counter's interrupt flag. The fetches before have held the CPU for 82
    cycles in all. Four distances earlier the fetch holds the look at $4015 itself, which clears the flag anywhere.
    https://www.nesdev.org/wiki/DMA#Register_conflicts"""
    for at in (0x4000, 0x0310):
        for k in range(-5, 4):
            s = Script().put(0, 0x4017).put(2, 0x4013).put(0, 0x4012).put(0x0F, 0x4010).until(TURN + 49 * PERIOD + 60).put(0x10, 0x4015)
            s.until(TURN + 70 * PERIOD + k - 4 - 82).do("lda $%04X\n" % at).look(0x4015, 0).look(0x4015, 1).put(0, 0x4015)
            yield Case("DMC DMA, REFILLS", "CONFLICT AT $%04X %+d" % (at, k), s.text, 2, timed=False)


def sprite_dma():
    """$4014 from both halves of the APU's cycle, alone and with a fetch in each part of it.
    https://www.nesdev.org/wiki/DMA#OAM_DMA"""
    for page in (0x02, 0x07, 0xC0):
        yield from many("SPRITE DMA", "PAGE %02X" % page, (0, 1), lambda k: Script().until(20 + k).put(page, 0x4014).look(0x4015, 0).text, 1)
    yield from many("SPRITE DMA", "TWICE", (0, 1), lambda k: Script().until(20 + k).do("lda #2\nsta $4014\nsta $4014\n").text, 1)

    def refill(k):
        s = Script().put(1, 0x4013).put(0x0F, 0x4010).put(0x10, 0x4015).do("ldx #2\nldy #0\n")
        return s.until(TURN - k - 4).do("stx $4014\nlda $4015\nsta $0300\n").text
    for name, waits in (("BEGINS", range(-3, 5)), ("MIDDLE", range(200, 204))):
        yield from many("SPRITE DMA", "REFILL " + name, waits, refill, 1)

    yield from many("SPRITE DMA", "REFILL ENDS", range(506, 520), at_the_end, 1)

    def load(k):
        s = Script().put(0, 0x4013).put(0x0F, 0x4010).until(TURN + 60).do("lda #$10\nldx #2\nsta $4015\n")
        return s.until(s.t + k).do("stx $4014\nlda $4015\nsta $0300\n").text
    yield from many("SPRITE DMA", "AFTER A LOAD", (0, *range(2, 8)), load, 1)


def at_the_end(k):
    """A sprite DMA whose write comes k cycles before the output unit's second turn. It holds the first turn too, which
    finds the channel stopped or not: so the start comes before both, and the DMA takes a fetch near its end."""
    s = Script().put(1, 0x4013).put(0x0F, 0x4010).put(0x10, 0x4015).do("ldx #2\nldy #0\n")
    return s.until(TURN + PERIOD - k - 4).do("stx $4014\nlda $4015\nsta $0300\n").text


# ---- interrupts ----

AFTER = "inx\n" * 6


def interrupted(text, s):
    """Runs `text` with X = 0, and says where the interrupt came: the low byte of the address and the flags that it
    pushed, X, and how often it came."""
    code = s.text + text + "sei\njmp i3\n"
    return code + "i2: stx $0302\npla\nsta $0301\npla\nsec\nsbc #<i1\nsta $0300\npla\nlda #0\nsta $4015\ni3: nop\n"


def interrupts():
    """The DMC's flag, raised by the fetch of a sample's only byte, at each distance from an instruction.
    https://www.nesdev.org/wiki/CPU_interrupts"""
    doing = {
        "NOP": "nop\n", "LDA": "lda $0600\n", "INC": "inc $0600\n", "JMP": "jmp i4\ni4:\n", "JSR": "jsr i4\ni4:\n",
        "BRANCH NOT TAKEN": "bcs i4\ni4:\n", "BRANCH TAKEN": "bcc i4\nnop\ni4:\n", "BRK": "brk\nnop\n", "PLA": "pla\n",
        "SEI": "sei\n", "CLI SEI": "cli\nsei\n", "PLP": "plp\n", "RTS": "rts\ni4:\n",
    }
    for name, text in doing.items():
        def make(k):
            s = Script(handler("i2")).put(0, 0x4013).put(0x8F, 0x4010)
            s.do("lda #>i4-1\npha\nlda #<i4-1\npha\n" if name == "RTS" else "lda #4\npha\npha\n").put(0x10, 0x4015)
            return interrupted("i1: " + text + AFTER, s.until(TURN - 14 + k).do("clc\nldx #0\ncli\n"))
        yield from many("INTERRUPTS", name, range(0, 13), make, 3)
    for name, text in {
        "CLI": "cli\n", "CLI, SEI": "cli\nsei\n", "PLP CLEARS I": "lda #0\npha\nplp\n",
        "RTI CLEARS I": "lda #>i5\npha\nlda #<i5\npha\nlda #0\npha\nrti\ni5: ",
        "CLI BEFORE RTI": "lda #>i5\npha\nlda #<i5\npha\nlda #4\npha\ncli\nrti\ni5: ",
        "CLI, BRANCH": "clc\ncli\nbcc i4\nnop\ni4: ", "CLI, BRK": "cli\nbrk\nnop\n", "CLI, JSR": "cli\njsr i4\ni4: ",
    }.items():
        s = Script(handler("i2")).put(0, 0x4013).put(0x8F, 0x4010).put(0x10, 0x4015).until(TURN + 40).do("ldx #0\n")
        yield Case("INTERRUPTS", "WAITING, " + name, interrupted("i1: " + text + AFTER, s), 3)


def cases():
    for make in (length_switches, lengths, length_edges, frame_counter, mode_changes, sample_rates, rate_changes, sample_flags, sample_stops, looks,
                 dma_and_cpu, crossings, conflicts, sprite_dma, interrupts):
        yield from make()
