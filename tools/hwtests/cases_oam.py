"""Tests of sprite memory: what $2003, $2004 and a sprite DMA do to it, also while the chip looks for sprites and fetches them.
The way they count dots is that of cases_ppu.py.
https://www.nesdev.org/wiki/PPU_OAM https://www.nesdev.org/wiki/PPU_sprite_evaluation
"""
import random

from cases_ppu import DMA_ODD, OAM, PRE, Dots, crowded, loose, random_programs


def copy_from(s, page):
    """A sprite DMA from the given page."""
    s.do("lda #%d\nsta $4014\n" % page)
    s.t += 513 + (s.t + DMA_ODD) % 2
    return s


def copy(s):
    """A sprite DMA from $0200."""
    return copy_from(s, 2)


# The first byte of each row of OAM. What was read is written back, which moves OAMADDR on.
ROWS = ("ldy #0\nr0: lda $2004\nsta $0300,y\nldx #8\nr1: lda $2004\nsta $2004\ndex\nbne r1\niny\ncpy #32\nbne r0\n")


def oam_reads():
    """What $2004 shows while the chip works on the sprites, on all the dots of a line.
    https://www.nesdev.org/wiki/PPU_sprite_evaluation"""
    for what, line, seed in (("LINE 3", 3, 1), ("LINE 4", 4, 2), ("BEFORE", PRE, 3), ("LAST", 239, 4), ("AFTER", 240, 5)):
        for dot in range(24):
            s = Dots((line, dot), line != PRE).sprites(crowded(random.Random("reads %d" % seed))).on()
            for i in range(14):
                s.to(line + 262 * (line < 246), dot + 24 * i).look(0x2004, i)
            yield s.case("OAM READS", "%s DOT %d" % (what, dot), 14)


def oam_turns():
    """$2004 read in the dots in which the picture begins and ends, with OAMADDR somewhere else than the sprite unit looks: which of
    the two it shows. https://www.nesdev.org/wiki/PPU_registers#OAMDATA"""
    for what, line, after in (("AT THE END", 239, 501), ("AT THE BEGIN", 260, 260)):
        for dot in range(334, 349):
            name = "%s DOT %d" % (what, dot - 341)
            r = random.Random("turns " + name)
            s = Dots((line, dot), line == 239).sprites(crowded(r)).on()
            s.put_on(r.randrange(8, 256), 0x2003, after, dot - 12).look(0x2004, 0).look(0x2002, 1).look(0x2004, 2)
            yield s.case("OAM READS", name, 3)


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


def off_before_the_picture():
    """Rendering is switched off on the line before the picture, on which the chip doesn't look for sprites. OAMADDR stays, so
    the next sprite DMA begins with sprite 0. Journey to the West does this. In the line's sprite fetches it is 0 in any case.
    https://www.nesdev.org/wiki/PPU_sprite_evaluation"""
    for dot in (1, 30, 63, 66, 69, 94, 95, 129, 201, 253, 254, 255, 256, 300, 319, 321):
        s = Dots((PRE, dot)).sprites(bytes(range(256))).on().put_on(0, 0x2001, PRE, dot).look(0x2004, 0)
        s.to(PRE + 1, 40).look(0x2004, 1).put(0x5B, 0x2004).look(0x2004, 2)
        yield loose(s, OAM % (0x0303, 0x0304)).case("OAM WRITES", "OFF BEFORE %d" % dot, 5)


def oam_edges():
    """$2004 written, by hand and by DMA, where the picture begins and ends, on the line before it, and while the chip fetches
    the sprites. A write takes effect some dots after its cycle, and what the chip does then depends on that dot.
    https://www.nesdev.org/wiki/PPU_registers#OAMDATA"""
    def crowd(name):
        r = random.Random("edges " + name)
        return r, crowded(r)

    for what, line, after in (("END", 239, 501), ("BEGIN", 260, 260)):
        for dot in range(334, 346):
            for row in (0, 1):
                name = "%s DOT %d ROW %d" % (what, dot - 341, row)
                r, table = crowd(name)
                s = Dots((line, dot), line == 239).sprites(table).on()
                s.put_on(8 * row + r.randrange(8), 0x2003, after, dot - 18).put(r.randrange(256), 0x2004)
                s.to(after + 2, 30).look(0x2004, 0)
                s.to(after + (4 if line == 239 else 8), 300).put(0, 0x2001).look(0x2004, 1)
                yield loose(s, OAM % (0x0302, 0x0303)).case("OAM EDGES", name, 4)
        for phase in range(12):     # a DMA writes every sixth dot, and each write is followed by a read
            name = "%s DMA %d" % (what, phase)
            r, table = crowd(name)
            s = Dots((line - 2, phase), line == 239).sprites(table).on()
            s.to(after - 2, phase).do("lda #>sprites\nsta $4014\n")
            yield loose(s, "ldx #200\ne1: dex\nbne e1\nstx $2001\n" + OAM % (0x0300, 0x0301)).case("OAM EDGES", name, 2)
    for dot in (1, 2, 3, 4, 7, 8, 31, 62, 63, 64, 65, 66, 67, 68, 101, 102, 255, 256, 257, 258, 259, 290, 319, 320, 321, 322, 338):
        name = "BEFORE DOT %d" % dot
        r, table = crowd(name)
        s = Dots((PRE, dot)).sprites(table).on().put_on(r.randrange(256), 0x2004, PRE, dot)
        for i in range(4):
            s.to(PRE, max(dot + 20, 258) + 24 * i).look(0x2004, i)
        yield loose(s.to(268, 300).put(0, 0x2001), OAM % (0x0304, 0x0305)).case("OAM EDGES", name, 6)
    for dot in range(252, 324, 2):
        name = "FETCH DOT %d" % dot
        r, table = crowd(name)
        s = Dots((4, dot), True).sprites(table).on().put_on(r.randrange(256), 0x2004, 266, dot)
        for i in range(5):
            s.to(266, dot + 20 + 24 * i).look(0x2004, i)
        yield loose(s.to(268, 300).put(0, 0x2001), OAM % (0x0305, 0x0306)).case("OAM EDGES", name, 7)


def oam_ends():
    """What tells the sprite unit that it has seen all of OAM. OAMADDR's step out of the last sprite sets it, whoever makes that
    step, and only the first dots of a line that is rendered take it back. So a write to $2004 can end the search for sprites,
    and so can one long before, if rendering comes on in the middle of a line.
    https://www.nesdev.org/wiki/PPU_sprite_evaluation"""
    def seen(s, line):
        """Which sprites the search has found, from the bytes that the chip shows while it fetches them."""
        for i in range(3):
            s.to(line, 262 + 24 * i).look(0x2004, i)
        return s

    def table(name, sprites):
        r = random.Random("ends " + name)
        t = [r.randrange(256) if i & 3 else 0xF8 for i in range(256)]
        for i in sprites:
            t[4 * i] = 20 - r.randrange(4)
        return t

    # Rendering is on. $2003 puts OAMADDR into the last sprite or before it, and $2004 is written around the search's start.
    for at, dots in ((0xFC, (*range(58, 74), 100, 101)), (0xF8, (*range(62, 70), 101)), (0xFF, (*range(62, 70), 101))):
        for dot in dots:
            name = "%02X DOT %d" % (at, dot)
            s = Dots((22, dot), True).sprites(table(name, (0, 9, 23, 40, 62, 63))).on().put_on(at, 0x2003, 22 + 262, dot - 18).put(0x14, 0x2004)
            yield loose(seen(s, 22 + 262).to(268 + 22, 0).put(0, 0x2001), OAM % (0x0303, 0x0304)).case("END OF OAM", name, 5)
    # Rendering comes on in the middle of a line, with or without a step out of the last sprite since the last search.
    for dot in range(32, 248, 18):
        for what in ("DMA", "NOTHING", "WRITE", "SHORT"):
            name = "%s, ON AT %d" % (what, dot)
            s = Dots((22, dot)).sprites(table(name, range(64)))
            if what != "DMA":           # a line that is rendered takes it back
                s.put_on(0x1E, 0x2001, 280, 300).put_on(0, 0x2001, 282, 40)
            if what in ("WRITE", "SHORT"):
                s.put(0xFF if what == "WRITE" else 0xFE, 0x2003).put(0x14, 0x2004)
            s.put_on(0, 0x2003, 283, 200).put_on(0x1E, 0x2001, 22 + 262, dot)
            yield loose(seen(s, 22 + 262).to(268 + 22, 0).put(0, 0x2001), OAM % (0x0303, 0x0304)).case("END OF OAM", name, 5)


def oam_steps():
    """How far a write to $2004 moves OAMADDR while the chip looks for sprites. It is one byte while the byte on the sprite unit's
    bus could be the Y of a sprite on this line, and otherwise the rest of the sprite. That byte needn't be a Y.
    https://www.nesdev.org/wiki/PPU_registers#OAMDATA"""
    def seen(s, line):
        for i in range(3):
            s.to(line, 262 + 24 * i).look(0x2004, i)
        return loose(s.to(line + 6, 0).put(0, 0x2001), OAM % (0x0303, 0x0304))

    def table(r, sprites, all_near):
        t = [r.randrange(24, 240) if i & 3 else 0xF8 for i in range(256)]
        for i in sprites:
            t[4 * i] = 20 - r.randrange(4)
            if all_near:            # the tile, the attributes and X as well
                t[4 * i + 1 : 4 * i + 4] = [r.randrange(16, 23) for _ in range(3)]
        return t

    for what, sprites, near, dots in (("NEAR", (0, 1, 3, 6, 10, 11, 20, 63), True, range(66, 100)),
                                      ("FULL", (*range(8), 13, 30, 31), False, (*range(126, 150), 200, 201, 202, 203))):
        for dot in dots:
            name = "%s DOT %d" % (what, dot)
            r = random.Random("steps " + name)
            s = Dots((22, dot), True).sprites(table(r, sprites, near)).on().put_on(r.randrange(256), 0x2004, 284, dot)
            yield seen(s, 284).case("OAM STEPS", name, 5)
    # Behind the search and the fetches the bus shows the Y of the first sprite found.
    for dot in range(318, 346):
        name = "BEHIND DOT %d" % (dot % 341)
        r = random.Random("steps " + name)
        s = Dots((22 + dot // 341, dot % 341), True).sprites(table(r, (0, 1, 3, 6, 10, 11, 20, 63), True)).on()
        yield seen(s.put_on(r.randrange(256), 0x2004, 284 + dot // 341, dot % 341), 285).case("OAM STEPS", name, 5)
    # Rendering has come on too late for the search to end in its line, and the write comes behind it.
    for dot in range(318, 348):
        name = "UNFINISHED DOT %d" % (dot % 341)
        r = random.Random("steps " + name)
        s = Dots((22 + dot // 341, dot % 341)).sprites(table(r, range(64), False)).put_on(0x1E, 0x2001, 280, 300).put_on(0, 0x2001, 282, 40)
        s.put_on(0, 0x2003, 283, 200).put_on(0x1E, 0x2001, 284, 140).put_on(r.randrange(256), 0x2004, 284 + dot // 341, dot % 341)
        yield seen(s, 285).case("OAM STEPS", name, 5)


def oam_cuts():
    """The picture is switched off in the sprite fetches of its last line, OAM is written anew, and the picture comes back in the
    vertical blank. The address in secondary OAM stays where the fetches were stopped, and dot 0 of the next frame's first line
    goes there from OAMADDR with a row open: row 0 lands on that row. A game that shows its status line this way loses two
    sprites (Mick & Mack as the Global Gladiators). https://www.nesdev.org/wiki/Errata#Video
    Leaves the first byte of each row of OAM."""
    for dot in range(254, 326, 3):
        # Every byte says which row it is in: Y is 192 to 223, so no sprite is on the last line. $0200 is filled in 5,121 cycles.
        s = Dots((239, dot)).do("ldx #0\n")
        s.text += "f0: txa\nlsr a\nlsr a\nlsr a\nora #$C0\nsta $0200,x\ninx\nbne f0\n"
        s.t += 20 * 256 - 1
        copy(copy(s).on().put_on(0, 0x2001, 239 + 262, dot))
        s.to(250 + 262, 20).on().to(PRE + 262, 328).put(0, 0x2001)
        yield loose(s, ROWS).case("OAM CUTS", "DOT %d" % dot, 32)


def dma_from_registers():
    """A sprite DMA from the PPU's own registers. Each write to $2004 is followed at once by a read of the next register, and what
    that puts on the PPU's bus is the byte that OAM gets. This goes over the ends of the picture, through its first
    lines, and through the vertical blank. Such a DMA writes every sixth dot. A frame that begins with the picture on loses
    a dot, and with that the same DMA meets the dots between: BEGIN AGAIN comes after such a loss, END AGAIN without it.
    https://www.nesdev.org/wiki/PPU_registers#OAMDATA"""
    for what, line, after in (("END", 237, 499), ("BEGIN", 258, 258), ("LINES", 2, 264), ("BLANK", 253, 253),
                              ("BEGIN AGAIN", 520, 520), ("END AGAIN", 237, 499)):
        for phase in range(12 if what != "BLANK" else 4):
            name = "%s %d" % (what, phase)
            r = random.Random("registers " + name)
            loses = what in ("END", "LINES", "BEGIN AGAIN")
            s = Dots((line, phase), loses).sprites(crowded(r))
            if what == "END AGAIN":
                s.to(400, 0)        # in the middle of the picture
            if what != "BLANK":
                s.on()
            s.to(after, phase).do("lda #%s\nsta $4014\n" % r.choice(("$20", "$3F")))
            yield loose(s, "ldx #200\ne1: dex\nbne e1\nstx $2001\n" + OAM % (0x0300, 0x0301)).case("REGISTERS TO OAM", name, 2)


# The row of pixels to which the PPU's address has to point two lines before the end of the picture, so that a DMA from its registers
# moves it into the palette by then. One of the two is right in places 0 and 1, one in 2 and 3, or both are in some.
INTO_PALETTE = {("ENDS", 0): (193, 192), ("ENDS", 2): (192, 200), ("ENDS AGAIN", 2): (192, 200), ("ENDS AGAIN", 4): (193, 201)}


def turned(name, loses, line, phase, high, on, row=None):
    """A sprite DMA from the PPU's registers that starts in `line` of the second frame. `loses`: the picture is on as that frame
    begins, so it has lost a dot. `on`: it is still on then. `row`: the row of pixels to which the PPU's address points just before."""
    r = random.Random("turn " + name)
    s = Dots((line, phase), loses).sprites(crowded(r))
    if not loses:
        s.to(400, 0)
    s.on().to(440, 20).on(0).put(high, 0x2006).put(r.randrange(256), 0x2006)
    if on:
        s.on()
    if row is not None:
        at = (row & 7) << 12 | 0xC00 | row >> 3 << 5 | r.randrange(16)
        s.to(line - 1, 262).put(at >> 8, 0x2006).put(at & 0xFF, 0x2006)
    s.to(line, phase).do("lda #$20\nsta $4014\n")
    return loose(s, "ldx #200\ne1: dex\nbne e1\nstx $2001\n" + OAM % (0x0300, 0x0301)).case("REGISTERS TO OAM", name, 2)


def stores_at_the_turn():
    """A write to $2004 that takes effect in dot 0 of the line before the picture, where OAM turns from one address to another with a
    cell open. The next cycle reads each of the eight registers, and what it gets may still come in time for the cell. With the
    address in the palette $2007 gives a colour. The same with the two writes of INC $2004.
    https://www.nesdev.org/wiki/PPU_registers#OAMDATA"""
    for what, line, first in (("TURN", 258, 4), ("TURN AGAIN", 520, 3)):
        for place, high in (("", 0x21), (" COLOUR", 0x3F)):
            for k in range(8):
                name, phase = "%s %d%s" % (what, k, place), first + 6 * k
                r = random.Random("turn " + name)
                s = Dots((line, phase), line > PRE).sprites(crowded(r)).put(high, 0x2006).put(r.randrange(256), 0x2006).on()
                if line > PRE:
                    s.to(503, 20).put(high, 0x2006).put(r.randrange(256), 0x2006)
                s.to(line, phase).do("lda #$20\nsta $4014\n")
                yield loose(s, "ldx #200\ne1: dex\nbne e1\nstx $2001\n" + OAM % (0x0300, 0x0301)).case("REGISTERS TO OAM", name, 2)
    # Around the start of the line after the picture, where $2007 goes from the PPU's own fetches to the colour, and with two
    # dots between the DMAs of a pair. The reads: of $2007 twice with a colour, of $2007, $2004 and $2002.
    # Each read of $2007 in the picture moves the address on by a row, so a row that gives a colour in the end depends on how many
    # there are, and that on the place: the first of the two tests is made for places 0 and 1, the other for 2 and 3.
    for (what, more), rows in INTO_PALETTE.items():
        for read, k in ((7, 0), (4, 3), (2, 5)):
            phase = 4 + more + 6 * k
            yield turned("%s %d %d" % (what, phase, read), what == "ENDS", 499, phase, 0x21, True)
        for name, row in zip("AB", rows):
            yield turned("%s %d COLOUR %s" % (what, 4 + more, name), what == "ENDS", 499, 4 + more, 0x21, True, row)
    # Around the start and the end of the vertical blank, with a read of $2002 as its flag changes, and the sprites' flags. One
    # is left out: the simulated chips lose the flag there in place 0, and consoles don't (ppu.CONSOLES).
    for what, line, on in (("BLANK'S START", 500, True), ("BLANK'S END", 520, False)):
        for loses, phase in ((True, 34), (True, 36), (False, 34), (False, 36)):
            if not (on and loses and phase == 36):
                yield turned("%s %d%s" % (what, phase, "" if loses else " AGAIN"), loses, line, phase, 0x21, on)
    # Which colours lose their lower bits depends on the place on the screen. The palette is full of $2F here, and a DMA reads it
    # every 48 dots, 32 times.
    for line, dots in ((265, range(0, 48, 8)), (258, (0,)), (500, (0,))):
        for dot in dots:
            s = Dots((line, dot)).put(0, 0x2001).address(0x3F00)
            s.text += "ldx #32\nlda #$2F\np1: sta $2007\ndex\nbne p1\n"
            s.t += 291
            s.address(0x3F00).to(line, dot).do("lda #$20\nsta $4014\n")
            yield loose(s, "ldx #200\ne1: dex\nbne e1\nldx #6\nd1: lda $2004\nsta $2004\ndex\nbne d1\n" + ROWS).case(
                "REGISTERS TO OAM", "SCREEN %d/%d" % (line, dot), 32)
    for dot in range(334, 346):
        name = "INC DOT %d" % (dot - 341)
        r = random.Random("turn " + name)
        s = Dots((260, dot)).sprites(crowded(r)).put(r.randrange(8, 256), 0x2003).on().to(260, dot).do("inc $2004\n")
        yield loose(s, "ldx #200\ne1: dex\nbne e1\nstx $2001\n" + OAM % (0x0300, 0x0301)).case("REGISTERS TO OAM", name, 2)


def oam_bus():
    """What evaluation sees when a write changes the cell or the column while the sprite bus is in use.
    https://www.nesdev.org/wiki/PPU_OAM#Byte_2 https://www.nesdev.org/wiki/Errata#Video"""
    def primary(s, line, addr, place):
        # Stop in the sprite fetches with OAMADDR at zero. Walk to the byte without writing $2003.
        s.to(line, 300).on(0)
        loose(s, "ldx #%d\nb1: lda $2004\nsta $2004\ndex\nbne b1\n" % addr)
        return s.look(0x2004, place)

    # In places 2 and 3 the pulse in dot 73 writes the tile to an attribute cell. Read the copy
    # from secondary OAM during the fetch ($9E), then the primary cell with three bits missing ($82).
    t = [0xF8] * 256
    t[8:12] = [1, 0x9E, 0x20, 0x55]
    s = Dots((1, 68), True).sprites(t).on().put_on(0x89, 0x2004, 263, 68)
    s.to(263, 257).look(0x2004, 0)
    yield primary(s, 263, 0x0A, 1).case("OAM BUS", "TILE TO ATTRIBUTES", 2)

    # Start two bytes out of step. The same pulse now puts X ($04) in the place of the next Y.
    # $04 is on line 9 and $00 isn't. Read ahead in the search and then read the Y in the fetches.
    t = [0xF8] * 256
    t[6:14] = [2, 0x33, 0x51, 4, 0x83, 0xA4, 0xA5, 0x18]
    s = Dots((9, 68), True).sprites(t).on().put_on(6, 0x2003, 271, 20)
    s.put_on(0xA4, 0x2004, 271, 68).look(0x2004, 0).to(271, 263).look(0x2004, 1)
    yield s.case("OAM BUS", "X AS Y", 2)
    # A DMA repeats the pulse six dots later. Its destination depends on which Y was judged.
    s = Dots((9, 68), True).sprites(t).on().put_on(6, 0x2003, 271, 20)
    copy_from(s.to(271, 53), 0x20)
    yield primary(s, 276, 0x0E, 0).case("OAM BUS", "DMA AFTER X", 1)

    # In place 3 the address goes from $07 to the high byte of the STA operand and then to
    # the written address, all in dot 73. Read the X that was copied. Vary the old byte in the
    # middle row, and put an attribute column on each side of the second change.
    for high, addr, old in ((0x20, 0x35, 0xA5), (0x20, 0x35, 0x5A), (0x20, 0x36, 0), (0x26, 0x35, 0xFF)):
        t = [0xF8] * 256
        t[:8] = [0xF0, 0x12, 0x84, 0x80, 1, 3, 0x42, 0x5F]
        t[(high & 0xF8) | (addr & 7)] = old
        s = Dots((1, 71), True).sprites(t).on().put_on(addr, high * 256 + 3, 263, 71)
        s.to(263, 260).look(0x2004, 0)
        yield s.case("OAM BUS", "X VIA %02X TO %02X OLD %02X" % (high, addr, old), 1)

    # Four sprites found by dot 179. In place 3 the address goes $B4 -> $20 -> $35. The
    # sprite bus holds $FF while $35 gets $00. Finding another sprite would move the DMA stores.
    t = [0xF8] * 256
    for i in range(0, 16, 4):
        t[i] = 1
    t[0xB0] = t[0x25] = t[0x40] = 0xFF
    t[0xB5], t[0xFC] = 0, 0xC8
    s = Dots((1, 177), True).sprites(t).on().put_on(0x35, 0x2003, 263, 177)
    copy_from(s.to(263, 213), 0x20)
    yield primary(s, 268, 0x40, 0).case("OAM BUS", "DMA AFTER ADDRESS", 1)


def sprites_at_random():
    return random_programs(("RANDOM OAM",))


def cases():
    for make in (oam_reads, oam_turns, oam_writes, off_before_the_picture, oam_edges, oam_ends, oam_steps, oam_cuts,
                 dma_from_registers, stores_at_the_turn, oam_bus, sprites_at_random):
        yield from make()
