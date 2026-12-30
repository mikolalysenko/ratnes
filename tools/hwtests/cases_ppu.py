"""Tests of the PPU's registers, flags and memories, each from a known dot on (ppu.s).

A test begins in line 246, dot 296, with rendering off. `start` moves that by two dots, so an access can be put on any
dot. A frame has 262 lines of 341 dots, and the CPU takes three dots for a cycle. The frame that a test sees begin is
one that loses its last dot if it is rendered. The memory is what ppu.memory() makes: tile 0 is empty, tile 1 is full.
https://www.nesdev.org/wiki/PPU_rendering https://www.nesdev.org/wiki/PPU_registers
"""
import random

from case import Case, Script

BEGIN = 246 * 341 + 296
MOVES = (0, -2, 2)              # what `start` does to it
PRE = 261                       # the line before the picture
DMA_ODD = 0                     # which cycles are the CPU's writes, seen from the start
EDGE = 0                        # the last dot of line 241 in which a look doesn't find the flag, in all four places


class Dots(Script):
    """A Script that knows the beam. `first`: the line and dot in which an access of this test must fall, which settles
    the start. An access is the last cycle of its instruction, and its dot the one in which that cycle begins."""

    def __init__(self, first, skips=False):
        super().__init__()
        self.skips = skips      # rendering is on as the frame begins
        self.wrote = set()
        self.table = None
        away = self.away(*first)
        self.start = next(i for i, m in enumerate(MOVES) if (away - m) % 3 == 0)

    def away(self, line, dot):
        """How many dots from the start. Lines go on from 262 for the next frame."""
        if line < 246:
            line += 262
        return line * 341 + dot - BEGIN - (self.skips and line > PRE)

    def to(self, line, dot, lead=0):
        """Waits so that an access falls there, or up to two dots later. It comes in the last of four cycles, and `lead`
        cycles of other code go before them. A wait of more than 400 cycles spoils the registers."""
        dots = self.away(line, dot) - MOVES[self.start]
        return self.until(-(-dots // 3) - 3 - lead)

    def put(self, value, at):
        self.wrote.add(at)
        return super().put(value, at)

    def start_of(self, line, dot):
        """As `to`, for a test whose start was chosen for something else: the access falls there or up to two dots before."""
        dots = self.away(line, dot) - MOVES[self.start]
        return self.until(dots // 3 - 3)

    def put_on(self, value, at, line, dot):
        return self.to(line, dot, 2).put(value, at)

    def on(self, value=0x1E):
        return self.put(value, 0x2001)

    def address(self, v):
        return self.put(v >> 8, 0x2006).put(v & 0xFF, 0x2006)

    def sprites(self, table):
        """The test's own OAM, which comes behind its code, by DMA."""
        self.table = table
        self.put(0, 0x2003).do("lda #>sprites\nsta $4014\n")
        self.t += 513 + (self.t + DMA_ODD) % 2
        return self

    def case(self, group, name, count):
        text = self.text
        if self.table:
            text += "jmp done\n.align 256\nsprites: .byte " + ",".join(map(str, self.table)) + "\n"
        return Case(group, name, text, count, timed=False, start=self.start)


def loose(s, text):
    """Code whose cycles nobody counts, at the end of a test."""
    s.text += text
    return s


OAM = "jsr oam_sum\nsty $%04X\nsta $%04X\n"
WHERE = "lda $2007\nsta $%04X\nlda $2007\nsta $%04X\n"


def flags():
    """The end of the vertical blank: its flag, and those of the frame before, go in dot 1 of the line before the picture."""
    for dot in range(-5, 9):
        s = Dots((PRE, dot)).to(PRE, dot).look(0x2002, 0).look(0x2002, 1)
        yield s.case("FLAGS", "END OF BLANK %+d" % dot, 2)
    # Its start, a frame later, and what a look in the wrong moment does to it.
    for dot in range(-6, 9):
        s = Dots((241 + 262, dot)).look(0x2002, 2).to(241 + 262, dot).look(0x2002, 0).look(0x2002, 1)
        yield s.case("FLAGS", "START OF BLANK %+d" % dot, 3)
    # The low bits are those of the last write to any register.
    for value in (0x00, 0x1F, 0xFF):
        s = Dots((250, 0)).put(value, 0x2003).look(0x2002, 0).look(0x2002, 1).put(value ^ 0x15, 0x2002).look(0x2000, 2)
        s.look(0x2001, 3).look(0x2003, 4).look(0x2005, 5).look(0x2006, 6)
        yield s.case("FLAGS", "OPEN BITS %02X" % value, 7)


NMI = "jmp n1\nn0: txa\nsta $0300,y\niny\nlda #$80\nrti\nn1: lda #<n0\nsta $0418\nlda #>n0\nsta $0419\n"
NMI_CYCLES = 3 + 2 + 4 + 2 + 4
READY = "ldx #0\nldy #0\nlda #$80\n"        # X counts the steps below, Y the interrupts
STEPS = "inx\n" * 12 + "sty $0308\n"


def blank_interrupt():
    """Which instruction the interrupt comes after, and how many come.
    https://www.nesdev.org/wiki/NMI https://www.nesdev.org/wiki/PPU_frame_timing"""
    def begin(first):
        s = Dots(first)
        s.text, s.t = NMI, NMI_CYCLES
        return s

    def end(s, name):
        return loose(s, STEPS).case("BLANK INTERRUPT", name, 9)

    for dot in range(-8, 10):
        yield end(begin((PRE, dot)).to(PRE, dot, 6).do(READY + "sta $2000\n"), "ALLOWED AT THE END %+d" % dot)
    for gap in (0, *range(2, 12)):      # allowed while the flag is up, and then a look, or off and on again
        for what, code in (("LOOK", "bit $2002\n"), ("OFF", "stx $2000\n"), ("OFF AND ON", "stx $2000\nsta $2000\n")):
            s = begin((250, 0)).to(250, 0, 6).do(READY + "sta $2000\n")
            yield end(s.until(s.t + gap).do(code), "%s %d LATER" % (what, gap))
    for dot in range(-8, 10):
        for what, code in (("LOOK", "bit $2002\n"), ("OFF", "stx $2000\n"), ("ON", "sta $2000\n")):
            s = begin((241 + 262, dot)).do("bit $2002\n").put(0x00 if what == "ON" else 0x80, 0x2000)
            yield end(s.to(241 + 262, dot, 6).do(READY + code), "%s AT THE START %+d" % (what, dot))


def odd_frames():
    """The last dot of the line before the picture is left out in every other frame, if the PPU renders just then. The
    vertical blank after it tells. https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames"""
    for before, after in ((0x1E, 0x00), (0x00, 0x1E), (0x08, 0x10)):
        for dot in range(332, 345):
            s = Dots((PRE, dot)).on(before).put_on(after, 0x2001, PRE, dot)
            s.until(s.t + 40).put(0, 0x2001)
            s.start_of(241 + 262, EDGE).look(0x2002, 0).look(0x2002, 1)
            yield s.case("ODD FRAMES", "%02X TO %02X AT %d" % (before, after, dot), 2)


def sprite_zero(s, y, tile, attributes, x):
    s.put(0, 0x2003)
    for v in (y, tile, attributes, x):
        s.put(v, 0x2004)
    return s


def full_rows(s, rows=2):
    """The first rows of the picture get the full tile."""
    s.address(0x2000).do("lda #1\n")
    return s.do("sta $2007\n" * 32 * rows).put(0, 0x2005).put(0, 0x2005).put(0, 0x2000).put(0, 0x2006).put(0, 0x2006)


def hits():
    """The flag for sprite 0 on a full background: when it comes, and where it doesn't.
    https://www.nesdev.org/wiki/PPU_OAM#Sprite_zero_hits"""
    for x in (0, 1, 7, 8, 9, 100, 248, 253, 254, 255):
        for shown in (0x1E, 0x18, 0x1A, 0x1C):
            if shown != 0x1E and x > 9:
                continue
            for k in range(3):
                line, dot = 4, x + 1 + k
                s = sprite_zero(full_rows(Dots((line, dot), True)), 3, 1, 0x20 * (x & 1), x).on(shown)
                s.to(line, dot).look(0x2002, 0).look(0x2002, 1).to(line + 9, 100).look(0x2002, 2)
                yield s.case("SPRITE 0", "X %d WITH %02X %+d" % (x, shown, k), 3)
    for tile, attributes in ((0, 0), (2, 0), (2, 0x40), (3, 0), (3, 0x80), (3, 0xC0)):
        for y in (0, 14, 238, 239):
            s = sprite_zero(full_rows(Dots((20, 0), True)), y, tile, attributes, 60)
            if y > 200:         # the last rows of the picture
                s.address(0x23A0).do("lda #1\n" + "sta $2007\n" * 32).put(0, 0x2005).put(0, 0x2005).put(0, 0x2000)
                s.put(0, 0x2006).put(0, 0x2006)
            s.on()
            for i, line in enumerate((1, 2, 9, 15, 22, 24) if y < 200 else (239, 240, 241, 242)):
                s.to(line + 262, 0).look(0x2002, i)
            yield s.case("SPRITE 0", "TILE %d %02X LINE %d" % (tile, attributes, y), 6 if y < 200 else 4)


def crowded(r, most=12):
    """64 sprites whose lines are close to each other."""
    base = r.randrange(0, 6)
    many = r.randrange(6, most)
    slots = set(r.sample(range(64), many))
    out = bytearray()
    for i in range(64):
        y = base + r.randrange(-1, 4) & 0xFF if i in slots else r.choice((0xF8, 0xF0, 200, 255))
        near = [r.choice((base, 0xF0, 255)) if r.random() < 0.3 else r.randrange(256) for _ in range(3)]
        out += bytes([y] + near)
    return bytes(out)


def overflow():
    """The flag for too many sprites, with the search that goes astray after the eighth.
    https://www.nesdev.org/wiki/PPU_sprite_evaluation"""
    for n in range(48):
        r = random.Random("overflow %d" % n)
        line = r.randrange(1, 8)
        tall = 0x20 * (n % 4 == 3)
        s = Dots((line, 66 + n % 3), True).sprites(crowded(r)).put(tall, 0x2000).on()
        for i in range(8):
            s.to(line + 262, 66 + n % 3 + 24 * i).look(0x2002, i)
        s.to(line + 263, 10).look(0x2002, 8)
        yield s.case("SPRITE OVERFLOW", "CROWD %02d" % n, 9)


def oam_reads():
    """What $2004 shows while the chip works on the sprites, on all the dots of a line.
    https://www.nesdev.org/wiki/PPU_sprite_evaluation"""
    for what, line, seed in (("LINE 3", 3, 1), ("LINE 4", 4, 2), ("BEFORE", PRE, 3), ("LAST", 239, 4), ("AFTER", 240, 5)):
        for dot in range(24):
            s = Dots((line, dot), line != PRE).sprites(crowded(random.Random("reads %d" % seed))).on()
            for i in range(14):
                s.to(line + 262 * (line < 246), dot + 24 * i).look(0x2004, i)
            yield s.case("OAM READS", "%s DOT %d" % (what, dot), 14)


def oam_writes():
    """$2003 and $2004 written while the chip works on the sprites, and rendering switched off and on again: what they do to
    OAM. https://www.nesdev.org/wiki/PPU_registers#OAMADDR"""
    for what, register in (("ADDRESS", 0x2003), ("DATA", 0x2004), ("OFF", 0x2001)):
        for n, dot in enumerate([1, 2, 7, 8, 30, 62, 63, 64, 65, 66, 67, 68, 100, 101, 180, 254, 255, 256, 257, 258, 290, 319,
                                 320, 321, 322, 339, 340]):
            r = random.Random("writes %s %d" % (what, dot))
            s = Dots((3, dot), True).sprites(crowded(r)).on()
            s.put_on(0 if what == "OFF" else r.randrange(256), register, 265, dot)
            if what == "OFF":
                s.to(267, 20 + n).on()
            s.look(0x2004, 0).to(268, 300).put(0, 0x2001).look(0x2004, 1)
            yield loose(s, OAM % (0x0302, 0x0303)).case("OAM WRITES", "%s DOT %d" % (what, dot), 4)


def scrolls():
    """$2000, $2005 and $2006 written around the dots in which the PPU moves its own address.
    https://www.nesdev.org/wiki/PPU_scrolling"""
    spots = [(PRE, d) for d in range(276, 308, 3)] + [(3, d) for d in (*range(249, 263), *range(318, 341, 2), *range(0, 12))]
    for line, dot in spots:
        for what in (0x2000, 0x2005, 0x2006):
            r = random.Random("scroll %d %d %04X" % (line, dot, what))
            s = Dots((line, dot), line != PRE)
            s.put(r.randrange(4), 0x2000).put(r.randrange(256), 0x2005).put(r.randrange(240), 0x2005).on()
            at = line + 262 * (line < 246)
            if what == 0x2006:
                s.put_on(r.randrange(64), 0x2006, at, dot - 60)
            s.put_on(r.randrange(4) if what == 0x2000 else r.randrange(256), what, at, dot)
            s.to(at + 1, 100 + r.randrange(100)).put(0, 0x2001)
            yield loose(s, WHERE % (0x0300, 0x0301)).case("SCROLLING", "%04X LINE %d DOT %d" % (what, line, dot), 2)


def colours():
    """The palettes through $2007: their mirrors, what lies behind them, and what $2001 does to them.
    https://www.nesdev.org/wiki/PPU_palettes"""
    for shown in (0x00, 0x01, 0xE0, 0xE1):
        s = Dots((250, 0)).put(shown, 0x2001).address(0x3F00)
        for i in range(16):
            s.look(0x2007, i)
        yield s.case("PALETTES", "READ WITH %02X" % shown, 16)
    for at in (0x3F00, 0x3F04, 0x3F0C, 0x3F10, 0x3F14, 0x3F1F, 0x3FE0, 0x3F13):
        s = Dots((250, 0)).address(at).put(0xFF, 0x2007).put(0x2A, 0x2007).address(at ^ 0x10).look(0x2007, 0).look(0x2007, 1)
        s.address(at).look(0x2007, 2).look(0x2007, 3).address(at & 0x2FFF).look(0x2007, 4).look(0x2007, 5)
        yield s.case("PALETTES", "WRITE %04X" % at, 6)
    for step in (0x00, 0x04):
        for at in (0x3EFF, 0x3FFE, 0x3EE0, 0x2FFF, 0x0FFF):
            s = Dots((250, 0)).put(step, 0x2000).address(at)
            for i in range(6):
                s.look(0x2007, i)
            yield s.case("PALETTES", "OVER THE EDGE %04X +%d" % (at, 32 if step else 1), 6)


READS, WRITES = {"r2": 0x2002, "r4": 0x2004, "r7": 0x2007}, {"w0": 0x2000, "w1": 0x2001, "w3": 0x2003, "w4": 0x2004,
                                                              "w5": 0x2005, "w6": 0x2006, "w7": 0x2007}
KINDS = {"RANDOM SCROLL": "r2 r7 w0 w5 w5 w6 w6 w6", "RANDOM OAM": "r2 r4 r4 w1 w3 w3 w4", "RANDOM DATA": "r7 r7 w7 w7 w6 w5",
         "RANDOM ALL": "r2 r4 r7 w0 w1 w3 w4 w5 w6 w7"}


def random_programs():
    """Any accesses at any distance while the picture is drawn, and then all that is left."""
    for group, kinds in KINDS.items():
        for n in range(100):
            r = random.Random("%s %d" % (group, n))
            line, place = r.choice([PRE, 262, 263, 264, 265, 266]), 0
            s = Dots((line % 262 if line > PRE else line, n % 3), True)
            s.put(r.randrange(64) & ~4, 0x2000).put(r.randrange(256), 0x2005)
            s.put(r.randrange(240), 0x2005).on(r.choice((0x1E, 0x1E, 0x18, 0x08, 0x10, 0x1F))).to(line, r.randrange(3, 341))
            for _ in range(r.randrange(6, 15)):
                what = r.choice(kinds.split())
                if what in READS and place < 20:
                    s.look(READS[what], place)
                    place += 1
                elif what in WRITES:
                    value = r.randrange(256)
                    if what == "w0":
                        value &= 0x3F       # no interrupts, and nothing to the pins that end in a console
                    if what == "w1":
                        value = r.choice((0x00, 0x1E, 0x18, 0x08, 0x10, value))
                    s.put(value, WRITES[what])
                s.until(s.t + r.choice((0, 0, 2, 3, 4, 5, 7, 9, 12, 20, 31, 50)))
            s.put(0, 0x2001)
            loose(s, WHERE % (0x0300 + place, 0x0301 + place))
            loose(s, OAM % (0x0302 + place, 0x0303 + place))
            loose(s, "jsr colour_sum\nsta $%04X\n" % (0x0304 + place))
            count = place + 5
            if 0x2007 in s.wrote:
                loose(s, "jsr name_sum\nsta $%04X\n" % (0x0305 + place))
                count += 1
            yield s.case(group, "%s %02d" % (group[7:], n), count)


def cases():
    for make in (flags, blank_interrupt, odd_frames, hits, overflow, oam_reads, oam_writes, scrolls, colours, random_programs):
        yield from make()
