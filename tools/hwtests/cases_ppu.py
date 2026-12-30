"""Tests of the PPU's registers, flags and memories, each from a known dot on."""
from case import Case, Script


def cases():
    for k in range(3):
        yield Case("FLAGS", "TRY %d" % k, Script().look(0x2002, 0).look(0x2004, 1).look(0x2007, 2).look(0x2007, 3).text, 4, timed=False, start=k)
