"""Reads that a sample's fetch holds, where the repeats aren't just the same read again.

An indexed opcode reads once before the high byte of its address is corrected. If that read is held, its first cycle has the
old page and each repeat the new one. And in a cycle in which the CPU polls for interrupts it polls in each repeat, and keeps
what it saw. `holds.py` has all of it, cycle by cycle, from the chip's RDY pin. Here a program sees it: a repeat at `$4015`
clears the frame counter's interrupt flag. https://www.nesdev.org/wiki/DMA https://www.nesdev.org/wiki/CPU_interrupts

What a program can't show: the address in a held branch, since no register is within its reach, and the NMI that comes before a
handler's first instruction, which needs the PPU's clock too.
"""
from cases_apu import AFTER, PERIOD, TURN, handler, interrupted, many
from case import Script

GROUP = "HELD READS"
FLAG = TURN + 70 * PERIOD       # the frame counter's flag is set by then

# With $20 in X and Y each of these ends at $4015, one page further than it begins. A is $1F, so the sample goes on. An opcode
# that changes memory can't show anything here, nor can NOP: it reads $4015 in any case.
CROSS = {
    "LDA ABS,X": "lda $3FF5,x\n", "LDA ABS,Y": "lda $3FF5,y\n", "LDA (),Y": "lda ($20),y\n", "LAX ABS,Y": "lax $3FF5,y\n",
    "STA ABS,X": "sta $3FF5,x\n", "STA (),Y": "sta ($20),y\n",
}
# With an interrupt waiting behind the I flag. X counts the instructions, and Y is $20. PLP changes the flag in the last of its
# cycles, so a hold makes no difference.
WAITING = {
    "CLI": "cli\n", "CLI, SEI": "cli\nsei\n", "CLI, LDA $4015": "cli\nlda $4015\n", "CLI, LDA $3FF5,Y": "cli\nlda $3FF5,y\n",
    "CLI, BRANCH": "cli\nbcc i4\nnop\ni4: ", "CLI, LDA #": "cli\nlda #0\n",
    "PLP CLEARS I": "plp\nnop\n",
}


def begin(text):
    """A flag of the frame counter, and then a sample whose second byte is fetched at FLAG + PERIOD."""
    s = Script(text).put(0, 0x4017).put(1, 0x4013).put(0x0F, 0x4010).until(FLAG + 60)
    return s.put(0xF5, 0x20).put(0x3F, 0x21).put(0x10, 0x4015)


def addresses():
    """What the opcode got, without bit 5, which nothing drives: it can come from the read before, which finds the PPU's latch.
    Then two looks at the flags."""
    for name, text in CROSS.items():
        def make(k):
            s = begin("").until(FLAG + PERIOD - 16 + k).do("ldx #$20\nldy #$20\nlda #$1F\n")
            return s.text + text + "and #$DF\nsta $0300\nlda $4015\nsta $0301\nlda $4015\nsta $0302\n"
        yield from many(GROUP, name, range(0, 13), make, 3, timed=False)


def interrupts():
    for name, text in WAITING.items():
        def make(k):
            s = begin(handler("i2")).do("lda #0\npha\n").until(FLAG + PERIOD - 16 + k).do("clc\nldx #0\nldy #$20\n")
            return interrupted("i1: " + text + AFTER, s)
        yield from many(GROUP, name, range(0, 13), make, 3, timed=False, steady=name[:3] == "PLP")


def cases():
    yield from addresses()
    yield from interrupts()
