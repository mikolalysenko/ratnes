"""Runs a game's program on sets of bytes: one state stands for every machine whose bytes lie in its sets.

    program = Program(image.read("game.nes"))
    m = Machine(program)                    # at reset; the RAM holds 0, registers and board aren't known
    m.ram[0x12] = ANY                       # whatever this byte is
    other = m.run(stops)                    # to one of the places in `stops`; or a branch goes both ways:
                                            # then m went along with it, and `other` stands behind it

It fails closed. What it can't follow raises `Rejected`, and nothing is guessed: an address, a bank or a
return address that isn't known, a port without a rule, an interrupt that might come. So if every path from
a set of states comes to its end, every real run from them is covered, as far as the rules added by the
caller are right. That caller is a subclass of Machine:

    io_read, io_write     the ports. Here every one of them is an error; console.py has rules for them
    store                 every write to RAM, for bytes in `guard` (see `mark`)
    instruction           around one instruction, for places in `traps`
    late                  `hi` has reached `ceiling`
    unmasked              an instruction that lets the IRQ through

`roof` protects a caller: a routine that is looked at alone, or an interrupt's handler, may not pull what was on
the stack before it. Set it to `sp` at its start.

A state is a ctypes structure with the processor's registers, and has the RAM as `ram`, the board's registers
as `map` (tools/kit/boards.py) and the cycles since the caller last cleared them as `lo` and `hi`, at least and
at most. When a port is asked, `lo` and `hi` include the whole instruction, `at` is its address.

engine.c runs the plain instructions, and hands back every other one, so a rule for a place, a byte or a time
only works through `traps`, `guard` and `ceiling`. Without a C compiler, or with KIT_NATIVE=0, all of it runs
here, with the same results. tests/test_kit_lift.py compares the two, and both with concrete runs.

https://www.nesdev.org/wiki/Instruction_reference
https://www.nesdev.org/wiki/CPU_addressing_modes
https://www.nesdev.org/wiki/6502_cycle_times
https://www.nesdev.org/wiki/Status_flags
"""
import ctypes
from array import array
from functools import lru_cache

from tools.kit import boards, cpu, native, sets
from tools.kit.sets import ANY, HIGH, bits, one, show

NO, YES, BOTH = 1, 2, 3
BYTE = tuple(1 << i for i in range(256))
OVER = sets.setof(i for i in range(256) if i & 64)
STACK = 0x100


class Rejected(ValueError):
    """No result: the state isn't known well enough, or something has no rule."""


class Unknown(Rejected):
    """One of these must be known and isn't: `what` is "a", "x", "y", or an address of RAM. See explore.split."""

    def __init__(self, what, value):
        super().__init__("%s must be known, and can be %s" % ("$%04X" % what if isinstance(what, int) else what, show(value)))
        self.what, self.value, self.before = what, value, None


def require(ok, why):
    if not ok:
        raise Rejected(why)


def single(value, what="a byte"):
    """The one byte in a set."""
    if not value or value & value - 1:
        raise Unknown(what, value)
    return value.bit_length() - 1


def flag(value, when):
    """A flag that is set for the bytes in `when`."""
    return (NO if value & ~when else 0) | (YES if value & when else 0)


@lru_cache(1 << 17)
def binary(op, x, y, carry=NO):
    """What an operation of sets.py makes of two sets and a carry: the results, and the carries."""
    r, c = sets.binary(op, sets.of(x), sets.of(y), (carry, None, 0))
    return r[0], c[0]


# --- the RAM: numbers of sets, shared with the engine

ENGINE = native.load("engine", "cpu6502.h")
SETS = list(BYTE) + [ANY]
IDS = {s: i for i, s in enumerate(SETS)}
if ENGINE:
    ENGINE.kit_start()
    _count = ctypes.c_uint32.in_dll(ENGINE, "kit_count")
    _table = ctypes.addressof(ctypes.c_uint64.in_dll(ENGINE, "kit_sets"))
    _P, _N = ctypes.c_void_p, ctypes.c_uint32
    ENGINE.kit_intern.argtypes = [_P]
    ENGINE.kit_join.argtypes = ENGINE.kit_covers.argtypes = [_P, _P, _N]
    ENGINE.kit_fork.argtypes = [_P, _P, _P, _P, _P, _N]
    ENGINE.kit_run.argtypes = [_P, _P, _N, _P, _N, _P, _P, _P, _P, ctypes.c_int32, _N]


def _learn():
    """Takes over the sets that the engine has made."""
    for i in range(len(SETS), _count.value):
        s = int.from_bytes(ctypes.string_at(_table + 32 * i, 32), "little")
        SETS.append(s)
        IDS[s] = i


def restart():
    """Empties the table of sets, which holds 65,535 at most. No machine from before may be used after it."""
    del SETS[257:]
    IDS.clear()
    IDS.update((s, i) for i, s in enumerate(SETS))
    if ENGINE:
        ENGINE.kit_start()


def number(s):
    """The number that stands for a set in `Ram.ids`."""
    i = IDS.get(s)
    if i is not None:
        return i
    require(0 < s <= ANY, "an empty set of bytes")
    if ENGINE:
        i = ENGINE.kit_intern(s.to_bytes(32, "little"))
        _learn()
    else:
        i = len(SETS) if len(SETS) < 65535 else -1
        if i > 0:
            SETS.append(s)
            IDS[s] = i
    require(i >= 0, "more than 65,535 different sets of bytes")
    return i


class Ram:
    """A list of sets, kept as numbers: quick to copy, compare, join and use as a key. `touched` says that it was
    changed from outside the machine, which then forgets which of its registers are equal to a cell."""
    __slots__ = ("ids", "touched")

    def __init__(self, ids, touched=False):
        self.ids, self.touched = ids, touched

    def __len__(self):
        return len(self.ids)

    def __getitem__(self, i):
        got = self.ids[i]
        return [SETS[k] for k in got] if isinstance(i, slice) else SETS[got]

    def __setitem__(self, i, v):
        self.touched = True
        if isinstance(i, slice):
            v = array("H", [number(s) for s in v])
            require(len(v) == len(range(*i.indices(len(self.ids)))), "a slice of RAM of another length")
            self.ids[i] = v
        else:
            self.ids[i] = number(v)

    def copy(self):
        return Ram(self.ids[:], self.touched)

    def key(self):
        return self.ids.tobytes()

    def fill(self, lo, hi, s):
        self.touched = True
        self.ids[lo:hi] = array("H", [number(s)]) * (hi - lo)

    def join(self, other):
        """Adds what is in the other one; whether that changed anything."""
        self.touched = True
        if ENGINE:
            n = ENGINE.kit_join(self.ids.buffer_info()[0], other.ids.buffer_info()[0], len(self.ids))
            require(n >= 0, "more than 65,535 different sets of bytes")
            _learn()
            return n > 0
        changed = False
        for i, (a, b) in enumerate(zip(self.ids, other.ids)):
            if a != b:
                k = number(SETS[a] | SETS[b])
                changed, self.ids[i] = changed or k != a, k
        return changed

    def covers(self, other):
        if ENGINE:
            return bool(ENGINE.kit_covers(self.ids.buffer_info()[0], other.ids.buffer_info()[0], len(self.ids)))
        return all(a == b or not SETS[b] & ~SETS[a] for a, b in zip(self.ids, other.ids))


@lru_cache(1024)
def when(f, k):
    """The bytes for which a compare with k sets the flag n, z or c."""
    return BYTE[k] if f == "z" else ANY ^ BYTE[k] - 1 if f == "c" else sets.setof(r for r in range(256) if r - k & 0x80)


def mark(where, size=0x10000):
    """A map of addresses for `stops`, `traps` or (with size=0x2800) `guard`."""
    out = bytearray(size + 7 >> 3)
    for i in where:
        out[i >> 3] |= 1 << (i & 7)
    return bytes(out)


NOWHERE = mark(())
# What `test` can be: 1 + the number of a register, or CELL; with SETS_C the carry comes from the compare too.
CELL, SETS_C, NONE = 4, 8, (0, 0, 0)
IDS_OF = ("a_id", "x_id", "y_id")
FLAGS = ("fn", "fz", "fc", "v", "i", "d")


def mute_ports(reads, writes):
    """A map for `mute`: ports of which `io_read` just gives any byte, and on which `io_write` does nothing. An address
    from $4020 to $5FFF stands for all of those."""
    return mark([_port(a) for a in reads] + [48 + _port(a) for a in writes], 96)


def _port(a):
    """The place of a port in the map of `mute`."""
    return a & 7 if a < 0x4000 else 8 + (a & 31) if a < 0x4020 else 40


@lru_cache(None)
def heard(mute):
    """The same for a board with registers below $8000: a write there isn't mute."""
    i = 48 + _port(0x4020)
    return mute[:i >> 3] + bytes([mute[i >> 3] & ~(1 << (i & 7))]) + mute[(i >> 3) + 1:]


def marked(there, i):
    return there[i >> 3] >> (i & 7) & 1


# --- the program and the machine

class Program:
    """A game's PRG ROM behind its board, with what has been decoded."""

    def __init__(self, image):
        self.image, self.board, self.prg = image, boards.board(image), image.prg
        self.decoded, self.switched, self._windows = {}, {}, {}

    def windows(self, state):
        """Where the four windows of 8 KiB from $8000 on stand in the ROM, for the engine."""
        if state not in self._windows:
            at = [self.board.offset(state, a) for a in range(0x8000, 0x10000, 0x2000)]
            self._windows[state] = tuple(-1 if a is None else a for a in at)
        return self._windows[state]

    def expect(self, state, at, code):
        """An error unless these bytes (in hex) stand at an address: for a rule that takes the place of a piece of the
        program and is only right for that piece."""
        for i, b in enumerate(bytes.fromhex(code)):
            require(self.board.byte(state, at + i) == b, "the program at $%04X isn't what a rule for it takes for granted" % at)

    def word(self, state, addr):
        lo, hi = self.board.byte(state, addr), self.board.byte(state, addr + 1)
        require(lo is not None and hi is not None, "the vector at $%04X isn't known" % addr)
        return hi << 8 | lo


class Machine(ctypes.Structure):
    _fields_ = [("lo", ctypes.c_int32), ("hi", ctypes.c_int32), ("window", ctypes.c_int32 * 4), ("count", ctypes.c_uint32),
                ("pc", ctypes.c_uint16), ("sp", ctypes.c_uint16), ("at", ctypes.c_uint16),
                ("a_id", ctypes.c_uint16), ("x_id", ctypes.c_uint16), ("y_id", ctypes.c_uint16),
                ("fn", ctypes.c_uint8), ("fz", ctypes.c_uint8), ("fc", ctypes.c_uint8), ("v", ctypes.c_uint8),
                ("i", ctypes.c_uint8), ("d", ctypes.c_uint8), ("test", ctypes.c_uint8), ("than", ctypes.c_uint8),
                ("spot", ctypes.c_uint16), ("twin", ctypes.c_uint16 * 3), ("roof", ctypes.c_uint16)]
    traps = NOWHERE             # places where `instruction` has a rule
    guard = mark((), 0x2800)    # cells of RAM where `store` has a rule: 0000-07FF, then the cartridge's from 0800 on
    mute = mute_ports((), ())   # ports that the engine may pass over, if `io_read` and `io_write` do no more than that
    ceiling = 1 << 30           # `late` is called when `hi` gets there
    quick = True                # False: don't use the engine
    halt = False                # set by a rule that wants `run` to return after this instruction
    careful = False             # True: an `Unknown` has the state before the instruction as `before`

    def __init__(self, program, state=None, cartridge=False):
        """At reset. `state` is the board's, by default the one that covers every power-on. `cartridge`: 8 KiB of
        RAM answer at $6000 at all times; else that is left to the ports. The RAM starts as `ratnes` has it."""
        super().__init__()
        if state is None:
            powers = program.board.powers()
            require(len(powers) == 1, "this board can start in %d ways: name one" % len(powers))
            state = powers[0]
        require(not (cartridge and program.board.ports and any(map(program.board.hears, range(0x6000, 0x8000)))), "registers among the cartridge RAM")
        self.program = program
        self.remap(state)
        self.ram = Ram(array("H", [0]) * (0x2800 if cartridge else 0x800))
        self.pc, self.sp, self.roof = program.word(state, 0xFFFC), 0xFD, 0xFF
        self.forget()
        self.i, self.d = YES, BOTH

    # What a rule sees and sets: the registers as sets, the flags as NO, YES or BOTH. Setting one drops what was
    # known about where it came from; the machine itself uses `load_register` and the fields.
    a = property(lambda self: SETS[self.a_id], lambda self, s: self._assign(0, s))
    x = property(lambda self: SETS[self.x_id], lambda self, s: self._assign(1, s))
    y = property(lambda self: SETS[self.y_id], lambda self, s: self._assign(2, s))
    n = property(lambda self: self.fn, lambda self, f: self._flag("fn", f))
    z = property(lambda self: self.fz, lambda self, f: self._flag("fz", f))
    c = property(lambda self: self.fc, lambda self, f: self._flag("fc", f))

    def _assign(self, k, s):
        setattr(self, IDS_OF[k], number(s))
        self.twin[k] = 0
        if self.test & 7 == k + 1:
            self.test = 0

    def _flag(self, name, f):
        setattr(self, name, f)
        self.test = self.test & 7 if name == "fc" else 0

    def forget(self):
        """Nothing is known of the registers and flags (but for I and D)."""
        self.a_id = self.x_id = self.y_id = 256
        self.fn = self.fz = self.fc = self.v = BOTH
        self.test = 0
        self.twin[:] = NONE

    def settle(self):
        """After a rule has changed the RAM: no register is known to be equal to a cell any more."""
        if self.ram.touched:
            self.ram.touched = False
            self.twin[:] = NONE
            if self.test & 7 == CELL:
                self.test = 0

    def remap(self, state):
        self.map = state
        self.window[:] = self.program.windows(state)

    def copy(self):
        other = type(self).from_buffer_copy(self)
        other.__dict__.update(self.__dict__)
        other.ram = self.ram.copy()
        return other

    def spend(self, n, most=None):
        self.lo += n
        self.hi += n if most is None else most

    # --- many states as one

    def group(self):
        """What must agree for two states to be joined. A subclass adds what its rules keep."""
        return self.pc, self.sp, self.roof, self.map

    def key(self):
        """All that decides how the state goes on, but for the time."""
        self.settle()
        return self.group() + (bytes(self)[Machine.a_id.offset:Machine.test.offset], self.about(), tuple(self.twin), self.ram.key())

    def join(self, other):
        """Makes this state cover the other one too; whether that changed it."""
        require(self.group() == other.group(), "two states that can't be one")
        self.settle()
        other.settle()
        was = bytes(self)
        for r in IDS_OF:
            i, k = getattr(self, r), getattr(other, r)
            if i != k:
                setattr(self, r, number(SETS[i] | SETS[k]))
        for f in FLAGS:
            setattr(self, f, getattr(self, f) | getattr(other, f))
        if self.about() != other.about():
            self.test = 0
        self.twin[:] = [i if i == k else 0 for i, k in zip(self.twin, other.twin)]
        self.lo, self.hi = min(self.lo, other.lo), max(self.hi, other.hi)
        changed = self.ram.join(other.ram) or bytes(self) != was
        self.ram.touched = False        # what is kept above holds in both
        return changed

    def about(self):
        """What the flags come from, or None."""
        return (self.test, self.than, self.spot if self.test & 7 == CELL else 0) if self.test else None

    def agrees(self, other):
        """Whether what this state knows beside its sets is true of the other one: by the same note, or since
        the bytes that it is about are known there."""
        for k, cell in enumerate(self.twin):
            i = getattr(other, IDS_OF[k])
            if cell and other.twin[k] != cell and not (i < 256 and other.ram.ids[cell - 1] == i):
                return False
        if self.about() in (None, other.about()):
            return True
        k = (self.test & 7) - 1
        i = other.ram.ids[self.spot - 1] if k == CELL - 1 else getattr(other, IDS_OF[k])
        return i < 256 and all(not getattr(other, "f" + g) & ~flag(BYTE[i], when(g, self.than))
                               for g in ("nzc" if self.test & SETS_C else "nz"))

    def covers(self, other):
        self.settle()
        other.settle()
        return (self.group() == other.group() and self.lo <= other.lo and self.hi >= other.hi and self.agrees(other)
                and all(not getattr(other, r) & ~getattr(self, r) for r in ("a", "x", "y") + FLAGS) and self.ram.covers(other.ram))

    # --- memory

    def cell(self, addr):
        """The place in `ram` of an address, or None."""
        if addr < 0x2000:
            return addr & 0x7FF
        return addr - 0x6000 + 0x800 if 0x6000 <= addr < 0x8000 and len(self.ram) > 0x800 else None

    def read(self, addr):
        c = self.cell(addr)
        if c is not None:
            return self.ram[c]
        if addr < 0x8000:
            return self.io_read(addr)
        b = self.program.board.byte(self.map, addr)
        require(b is not None, "a read of $%04X in a bank that isn't known" % addr)
        return BYTE[b]

    def store(self, addr, value):
        c = self.cell(addr)
        if c is not None:
            require(not STACK + self.roof < c <= min(STACK + self.roof + 3, 0x1FF), "a store over a return address at $%04X" % self.at)
            self.put(c, value)
        elif self.program.board.hears(addr):
            self.board_write(addr, value)
        else:
            self.io_write(addr, value)

    def put(self, c, value):
        """Writes a cell of RAM."""
        self.ram.ids[c] = number(value)
        if c + 1 in self.twin[:]:
            self.twin[:] = [0 if t == c + 1 else t for t in self.twin]
        if self.test & 7 == CELL and self.spot == c + 1:
            self.test = 0

    def board_write(self, addr, value):
        key = self.map, addr, value
        to = self.program.switched.get(key)
        if to is None:
            new = {self.program.board.write(self.map, addr, v) for v in bits(value)}
            require(len(new) == 1, "a bank switch by one of %s" % show(value))
            to = self.program.switched[key] = new.pop()
        self.remap(to)

    def io_read(self, addr):
        raise Rejected("no rule for a read of $%04X at $%04X" % (addr, self.at))

    def io_write(self, addr, value):
        raise Rejected("no rule for a write to $%04X at $%04X" % (addr, self.at))

    def push(self, value):
        require(self.sp > 0, "the stack is full")
        self.put(STACK + self.sp, value)
        self.sp -= 1

    def pull(self):
        require(self.sp < self.roof, "a pull of what isn't its own, at $%04X" % self.at)
        self.sp += 1
        return self.ram[STACK + self.sp]

    def clear_stack(self):
        """Forgets what lies below the stack pointer: a program can't rely on it once an interrupt may come."""
        self.ram.fill(STACK, STACK + 1 + self.sp, ANY)

    def pointer(self, addr):
        """A pointer in memory. Its high byte comes from the same page, in zero page as in JMP ()."""
        high = addr & 0xFF00 | addr + 1 & 0xFF
        require(all(self.cell(a) is not None or a >= 0x8000 for a in (addr, high)), "a pointer in a port")
        return single(self.read(addr), addr) | single(self.read(high), high) << 8

    def harmless(self, addr):
        """Whether a read that the program doesn't mean, on the way to an indexed address, changes nothing.
        https://www.nesdev.org/wiki/PPU_registers, https://www.nesdev.org/wiki/2A03"""
        return not (0x2000 <= addr < 0x4000 or 0x4014 <= addr < 0x4020) or bool(marked(self.mute, _port(addr)))

    def places(self, mode, arg, write):
        """Every address that an operand can name, each with whether the index crosses a page."""
        if mode in ("zp", "abs"):
            return [(arg, False)]
        if mode == "izx":
            return [(self.pointer(arg + single(self.x, "x") & 0xFF), False)]
        index = self.x if mode in ("zpx", "abx") else self.y
        if mode in ("zpx", "zpy"):
            return [(arg + i & 0xFF, False) for i in bits(index)]
        base, out = self.pointer(arg) if mode == "izy" else arg, []
        for i in bits(index):
            at = base + i & 0xFFFF
            over = (at ^ base) >> 8 != 0
            require(not (over or write) or self.harmless(base & 0xFF00 | at & 0xFF), "an indexed access also reads a port")
            out.append((at, over))
        return out

    def load(self, mode, arg):
        """What an instruction reads, over every address it can mean; and 1 + the cell, if there is just one."""
        places = self.places(mode, arg, False)
        crossed = {over for _, over in places}
        self.spend(int(crossed == {True}), int(True in crossed))
        if len(places) == 1:
            c = self.cell(places[0][0])
            return self.read(places[0][0]), 0 if c is None else c + 1
        value = 0
        for at, _ in places:
            require(self.cell(at) is not None or at >= 0x8000, "one of several addresses to read is a port")
            value |= self.read(at)
        return value, 0

    def write(self, name, mode, arg):
        """A store, or a change of a byte in place."""
        places = self.places(mode, arg, True)
        if name in cpu.STORES:
            k = "AXY".index(name[-1])
            value = SETS[getattr(self, IDS_OF[k])]
            for at, _ in places:
                if len(places) > 1:
                    require(self.cell(at) is not None, "one of several addresses to write isn't RAM")
                self.store(at, value if len(places) == 1 else value | self.read(at))
            if len(places) == 1 and self.kept(places[0][0], value):
                self.twin[k] = self.cell(places[0][0]) + 1
            return
        require(all(self.cell(at) is not None for at, _ in places), "%s of a port, or of one of several addresses that isn't RAM" % name)
        old, new = [self.read(at) for at, _ in places], []
        carry, after = self.fc, 0
        for value in old:
            self.fc = carry
            new.append(self.modify(name, value))
            after |= self.fc
        self.fc, value = after, 0
        for (at, _), was, now in zip(places, old, new):     # with several places each may have stayed as it was
            self.store(at, now if len(places) == 1 else was | now)
            value |= now
        self.fn, self.fz, self.test = flag(value, HIGH), flag(value, 1), 0
        if len(places) == 1 and self.kept(at, value):
            self.test, self.than, self.spot = CELL, 0, self.cell(at) + 1

    def kept(self, at, value):
        """Whether a cell holds just what was stored: a rule in `store` may have put something else there."""
        c = self.cell(at)
        return c is not None and not self.ram.touched and self.ram.ids[c] == number(value)

    # --- instructions

    def load_register(self, k, value, twin=0):
        """Gives a (0), x (1) or y (2) a value, and sets Z and N by it. `twin`: 1 + the cell it is equal to."""
        setattr(self, IDS_OF[k], number(value))
        self.twin[k], self.test, self.than = twin, k + 1, 0
        self.fn, self.fz = flag(value, HIGH), flag(value, 1)

    def alu(self, name, value, twin=0):
        a = SETS[self.a_id]
        if name in ("LDA", "LDX", "LDY"):
            self.load_register("AXY".index(name[-1]), value, twin)
        elif name in ("CMP", "CPX", "CPY"):
            k = ("CMP", "CPX", "CPY").index(name)
            r, self.fc = binary("cmp", SETS[getattr(self, IDS_OF[k])], value)
            self.fn, self.fz, self.test = flag(r, HIGH), flag(r, 1), 0
            if one(value):
                self.test, self.than = k + 1 | SETS_C, single(value)
        elif name in ("AND", "ORA", "EOR"):
            self.load_register(0, binary(name.lower(), a, value)[0])
        elif name in ("ADC", "SBC"):
            if name == "SBC":
                value = binary("eor", value, BYTE[255])[0]
            r, self.fc = binary("add", a, value, self.fc)
            self.v = BOTH
            if one(a) and one(value) and one(r):
                x, y, s = (single(b) for b in (a, value, r))
                self.v = YES if ~(x ^ y) & (x ^ s) & 0x80 else NO
            self.load_register(0, r)
        elif name == "BIT":
            self.fn, self.v = flag(value, HIGH), flag(value, OVER)
            self.fz, self.test = flag(binary("and", a, value)[0], 1), 0
        else:
            raise Rejected("no rule for %s" % name)

    def modify(self, name, value):
        """What a shift, INC or DEC makes of a byte; sets the carry, and leaves the other flags to the caller."""
        if name in ("INC", "DEC"):
            return sets.image(value, sets.INC if name == "INC" else sets.DEC)
        r, self.fc = binary("rol" if name in ("ASL", "ROL") else "ror", value, 1, self.fc if name in ("ROL", "ROR") else NO)
        return r

    def status(self, b):
        """The status register as PHP (b = YES) or an interrupt (NO) pushes it.
        https://www.nesdev.org/wiki/Status_flags#The_B_flag"""
        s = 0
        for k in range(256):
            if k & 32 and all(f >> (k >> at & 1) & 1 for f, at in (
                    (self.fc, 0), (self.fz, 1), (self.i, 2), (self.d, 3), (b, 4), (self.v, 6), (self.fn, 7))):
                s |= 1 << k
        return s

    def set_status(self, value):
        self.test = 0
        for f, at in (("fc", 0), ("fz", 1), ("i", 2), ("d", 3), ("v", 6), ("fn", 7)):
            setattr(self, f, flag(value, sets.setof(k for k in range(256) if k >> at & 1)))
        if self.i != YES:
            self.unmasked()

    def unmasked(self):
        raise Rejected("the IRQ is let through at $%04X, and there is no rule for one" % self.at)

    def implied(self, name):
        ids = "AXY"
        if name in ("CLC", "SEC"):
            self.fc = YES if name == "SEC" else NO
            self.test &= 7
        elif name in ("CLV", "SEI", "CLD", "SED"):
            setattr(self, name[2].lower(), YES if name[0] == "S" else NO)
        elif name == "CLI":
            self.i = NO
            self.unmasked()
        elif name in ("TAX", "TAY", "TXA", "TYA"):
            k = ids.index(name[1])
            self.load_register(ids.index(name[2]), SETS[getattr(self, IDS_OF[k])], self.twin[k])
        elif name in ("INX", "INY", "DEX", "DEY"):
            k = ids.index(name[2])
            self.load_register(k, self.modify("INC" if name[0] == "I" else "DEC", SETS[getattr(self, IDS_OF[k])]))
        elif name == "TXS":
            self.sp = single(self.x, "x")
        elif name == "TSX":
            self.load_register(1, BYTE[self.sp])
        elif name in ("PHA", "PHP"):
            self.push(SETS[self.a_id] if name == "PHA" else self.status(YES))
        elif name == "PLA":
            value = self.pull()
            self.load_register(0, value, STACK + self.sp + 1)
        elif name == "PLP":
            self.set_status(self.pull())
        elif name in ("RTS", "RTI"):
            if name == "RTI":
                self.set_status(self.pull())
            lo = single(self.pull(), STACK + self.sp)
            self.pc = (single(self.pull(), STACK + self.sp) << 8 | lo) + (name == "RTS") & 0xFFFF
        else:
            require(name == "NOP", "no rule for %s" % name)

    def branch(self, name, to):
        """Goes along with the branch if it can be taken; returns the state that doesn't, if there is one."""
        f, want = cpu.BRANCHES[name]
        can, take = getattr(self, "v" if f == "v" else "f" + f), YES if want else NO
        if not can & take:
            return None
        other = None
        if can == BOTH:
            other = self.copy()
            other.know(f, BOTH ^ take)
            self.know(f, take)
        self.spend(1 + ((to ^ self.pc) >> 8 != 0))
        self.pc = to
        return other

    def know(self, f, value):
        """A flag turns out to be set (YES) or clear (NO): so does what it was made from, in every place."""
        setattr(self, "v" if f == "v" else "f" + f, value)
        if not self.test or f == "v" or f == "c" and not self.test & SETS_C:
            return
        k = (self.test & 7) - 1
        twin = self.spot if k == CELL - 1 else self.twin[k]
        same = [i for i in range(3) if i == k or twin and self.twin[i] == twin]
        can = when(f, self.than) if value == YES else ~when(f, self.than)
        for i in same:
            can &= SETS[getattr(self, IDS_OF[i])]
        if twin:
            can &= SETS[self.ram.ids[twin - 1]]
        require(can > 0, "flags that don't belong to their byte")
        for i in same:
            setattr(self, IDS_OF[i], number(can))
        if twin:
            self.ram.ids[twin - 1] = number(can)
        for g in "nzc" if self.test & SETS_C else "nz":
            setattr(self, "f" + g, getattr(self, "f" + g) & flag(can, when(g, self.than)))

    def fetch(self):
        """The instruction at the program counter: (its row of the table, operand, address behind it)."""
        pc, rom = self.pc, self.pc >= 0x8000
        if rom and (self.map, pc) in self.program.decoded:
            return self.program.decoded[self.map, pc]
        require(rom or self.cell(pc) is not None, "the program goes to $%04X" % pc)
        op = cpu.OPS[single(self.read(pc), pc)]
        require(op.official, "%s, not an official opcode, at $%04X" % (op.name, pc))
        require(pc + op.length <= 0x10000, "an instruction across the end of memory")
        rest = bytes(single(self.read(pc + i), pc + i) for i in range(1, op.length))
        got = op, cpu.operand(op, pc, rest), pc + op.length & 0xFFFF
        if rom:
            self.program.decoded[self.map, pc] = got
        return got

    def step(self):
        """One instruction; the other state if a branch can go both ways."""
        self.settle()
        (_, name, mode, _, cycles, _, access, _, _), arg, self_next = self.fetch()
        self.at, self.pc = self.pc, self_next
        self.spend(cycles)
        if mode == "rel":
            return self.branch(name, arg)
        if name == "JMP":
            self.pc = self.pointer(arg) if mode == "ind" else arg
        elif name == "JSR":
            self.push(BYTE[self_next - 1 >> 8 & 0xFF])
            self.push(BYTE[self_next - 1 & 0xFF])
            self.pc = arg
        elif mode == "imp":
            self.implied(name)
        elif mode == "acc":
            self.load_register(0, self.modify(name, SETS[self.a_id]))
        elif mode == "imm":
            self.alu(name, BYTE[arg])
        elif access == "r":
            self.alu(name, *self.load(mode, arg))
        else:
            self.write(name, mode, arg)
        return None

    def interrupt(self, vector=0xFFFA, exact=True):
        """Enters an interrupt between two instructions. With exact=False what it pushes counts as unknown, for a
        state that stands for a stretch of the program; then the caller has to say where it returns to."""
        self.settle()
        self.push(BYTE[self.pc >> 8] if exact else ANY)
        self.push(BYTE[self.pc & 0xFF] if exact else ANY)
        self.push(self.status(NO) if exact else ANY)
        self.i = YES
        self.pc = self.program.word(self.map, vector)
        self.spend(7)

    # --- running

    def instruction(self):
        """One instruction with the caller's rules around it."""
        return self.step()

    def late(self):
        raise Rejected("%d cycles at $%04X, more than the caller allows" % (self.hi, self.pc))

    def run(self, stops, limit=1 << 20):
        """Goes on, by at least one instruction, to one of the places marked in `stops`, and returns None; or
        to a branch that goes both ways, and returns the other state, which may stand at one of them too."""
        mute = heard(self.mute) if self.program.board.ports else self.mute
        while limit > 0:
            self.settle()
            if ENGINE and self.quick:
                why = ENGINE.kit_run(ctypes.addressof(self), self.ram.ids.buffer_info()[0], len(self.ram), self.program.prg,
                                     len(self.program.prg), stops, self.traps, self.guard, mute, self.ceiling, limit)
                if _count.value > len(SETS):
                    _learn()
                limit -= self.count
                if why == 0:
                    return None
                if why == 2:
                    self.late()
                    if marked(stops, self.pc):
                        return None
                    continue
                require(why != 4, "more than 65,535 different sets of bytes")
                if why == 3:
                    break
                if why == 5 and limit > 0:      # a plain branch that goes both ways
                    other = self.copy()
                    rom = self.program.prg
                    require(ENGINE.kit_fork(ctypes.addressof(self), self.ram.ids.buffer_info()[0], ctypes.addressof(other),
                                            other.ram.ids.buffer_info()[0], rom, len(rom)), "flags that don't belong to their byte")
                    if _count.value > len(SETS):
                        _learn()
                    if self.hi >= self.ceiling:
                        self.late()
                    return other
            before = self.copy() if self.careful else None
            try:
                other = self.instruction()
            except Unknown as e:
                e.before = before
                raise
            limit -= 1
            if self.hi >= self.ceiling:
                self.late()
            if other is not None or self.halt or marked(stops, self.pc):
                self.halt = False
                return other
        raise Rejected("no end after so many instructions, at $%04X" % self.pc)
