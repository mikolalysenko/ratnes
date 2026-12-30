"""A piece of a program, looked at alone: a routine, or the stretch between two addresses. Nothing is known of the RAM
and the registers but what the caller says, so what comes out holds wherever the program gets there with that.

    class Piece(Local):
        keep = {0x10, *range(0x300, 0x310)}         # every write to these is noted
        assumed = {0x9000: None}                    # routines that aren't followed, see `assume`
    start = Piece(program, 0x8123, banks, {0x10: BYTE[3]})
    for t in ways(start, may={0x300}): ...          # every way to its RTS; a write to 10 or 301-30F is an error

It is for questions such as "how much can this counter change in one call?", and for a routine that is called so often
that its effect is worth computing once (`functools.lru_cache` around a function that uses `ways`).

What it says is local. That the program calls the piece only so often, or that no interrupt changes these bytes
meanwhile, has to be shown elsewhere, or be named as a premise. The ports have no rules here, as in Machine.
"""
from array import array
from collections import namedtuple

from tools.kit import explore
from tools.kit.lift import STACK, Machine, Ram, mark, marked, number, require

RET = 0x4FFF            # `pc` once the piece has returned to its caller. Nothing can run there
UNKNOWN = 1 << 30       # `hi` once a routine was assumed: it may take any time
Write = namedtuple("Write", "at cell value name")      # `name` is the instruction, or None for one that runs in RAM


class Local(Machine):
    keep = frozenset()      # cells of RAM of which every write is noted in `wrote`
    assumed = {}            # {address of a routine: None, or the places of the JSRs for which it is assumed}
    ceiling = (1 << 31) - 1
    wrote = ()

    def __init_subclass__(cls, **more):
        super().__init_subclass__(**more)
        cls.guard, cls.traps = mark(cls.keep, 0x2800), mark(cls.assumed)

    def __init__(self, program, pc, state, known=(), sp=0xFD, cartridge=False):
        super().__init__(program, state, cartridge)
        self.ram = Ram(array("H", [256]) * len(self.ram))       # 256 is the number of ANY
        self.pc, self.sp, self.roof = pc, sp, sp
        for cell, value in dict(known).items():
            self.ram.ids[cell] = number(value)

    def group(self):
        return super().group() + (self.wrote,)

    def store(self, addr, value):
        c = self.cell(addr)
        if c is not None and marked(self.guard, c):
            known = self.program.decoded.get((self.map, self.at))
            self.wrote += (Write(self.at, c, value, known and known[0].name),)
        super().store(addr, value)

    def implied(self, name):
        if name == "RTS" and self.sp == self.roof:
            self.pc, self.halt = RET, True
        else:
            require(name != "TXS", "the piece moves the stack")
            super().implied(name)

    def instruction(self):
        if self.pc in self.assumed and (self.assumed[self.pc] is None or self.at in self.assumed[self.pc]):
            return self.assume()
        return super().instruction()

    def assume(self):
        """Stands at the start of a routine and takes it for granted that this one returns to its caller, with the
        banks as they are, and has changed neither `keep` nor what is on the stack. All else is forgotten.
        That is a premise: a result that uses it has to say so."""
        old = self.ram.ids[:]
        self.ram.fill(0, len(old), (1 << 256) - 1)
        for c in (*self.keep, *range(STACK + 1 + self.sp, 0x200)):
            self.ram.ids[c] = old[c]
        self.forget()
        self.at = self.pc
        self.implied("RTS")
        self.lo, self.hi = self.lo + 6, UNKNOWN


def ways(piece, stops=(RET,), may=(), splits=0, most=1 << 18):
    """The end of every way through the piece to one of the stops. There the stack and the banks must be as they were
    at its start, and it has written to no cell of `keep` but those in `may`."""
    there, sp, banks, may = mark(stops), piece.sp, tuple(piece.window), frozenset(may)
    for t in explore.paths([piece], there, splits, most):
        require(marked(there, t.pc), "the piece returns before it gets to a stop, at $%04X" % t.at)
        require(t.sp == sp, "something is left on the stack, or missing, at $%04X" % t.pc)
        require(tuple(t.window) == banks, "the banks aren't as they were, at $%04X" % t.pc)
        for w in t.wrote:
            require(w.cell in may, "a write to $%04X that wasn't expected, at $%04X" % (w.cell, w.at))
        yield t
