"""Where a cartridge's program stands in the processor's memory: the boards, as plain data.

A board's state is a tuple of small numbers, its registers, so it can be part of a key. A register that
isn't known is None, and so is every place that depends on it. Only what the processor can see of the
program is here: no CHR banks, no nametables, no interrupts of the board (`irq` says that it has some).

    b = board(image)                 # Unsupported if the board isn't listed
    s = b.start                      # the registers at power-on, as `ratnes` has them; b.powers(): all cases
    s = b.write(s, 0x8000, 3)        # after a write; the byte in ROM counts where there are bus conflicts
    b.hears(0x4100)                  # whether a write to this address may change a register
    b.offset(s, 0xC000)              # the place in PRG ROM, or None: RAM, nothing, or not known
    b.name(offset)                   # "BB:AAAA", as tools/banked and tools/writers write places

Nearly every board is a row of the table `ROWS`. The rules are those of crates/cart/src/board, and
tests/test_kit.py plays random writes on both, for every row.
https://www.nesdev.org/wiki/Mapper
"""
import itertools
from typing import NamedTuple

K8, K16, K32 = 0x2000, 0x4000, 0x8000
FIRST, SECOND = 100, 101    # sources that are always the first or the second bank


class Unsupported(ValueError):
    """No such board here. crates/cart may still have it."""


class Row(NamedTuple):
    """A board made of registers that each show a bank."""
    windows: tuple      # (size, source) from $8000 on, or several of those tuples, one for each value of register 0.
    #                     A source is a register, -1 for the last bank, -2 for the one before, FIRST, SECOND, or
    #                     (low, high, shift) for a number that two registers make
    writes: tuple       # (mask, address, register, shift, bits): a write where address & mask is that address gives
    #                     the register value >> shift & bits; with a sixth number only while `command` holds that
    start: tuple = (0,)
    conflicts: object = False   # whether the byte in ROM is ANDed to the one written, or submapper -> that
    irq: bool = False
    command: int = 0    # a register


# --- the usual shapes; a port is (mask, address)

HIGH = (0x8000, 0x8000)
FIXED = Row(((K16, FIRST), (K16, SECOND)), (), ())


def one(windows, shift, bits, port=HIGH, conflicts=False, irq=False):
    """One register."""
    return Row(windows, ((*port, 0, shift, bits),), conflicts=conflicts, irq=irq)


def whole(shift, bits, port=HIGH, conflicts=False):
    """All 32 KiB at once."""
    return one(((K32, 0),), shift, bits, port, conflicts)


def lower(shift, bits, port=HIGH, conflicts=False, irq=False):
    """16 KiB at $8000, and the last bank behind them."""
    return one(((K16, 0), (K16, -1)), shift, bits, port, conflicts, irq)


def pages(*ports, bits=63, irq=False):
    """8 KiB each at $8000, $A000 and, with a third port, $C000."""
    third = len(ports) > 2
    return Row(((K8, 0), (K8, 1), (K8, 2 if third else -2), (K8, -1)), tuple((*p, k, 0, bits) for k, p in enumerate(ports)),
               (0,) * len(ports), irq=irq)


def swapped(a, b):
    """8 KiB of registers a and b at $8000 and $A000; if register 0 is 1, the first of them at $C000 instead."""
    return ((K8, a), (K8, b), (K8, -2), (K8, -1)), ((K8, -2), (K8, b), (K8, a), (K8, -1))


def swapping(modes, bits, start=(0, 0, 0), irq=True):
    """Two ports for 8 KiB each, and (mask, address, shift) for the bit in register 0 that swaps."""
    return Row(swapped(1, 2), ((0xF000, 0x8000, 1, 0, bits), (0xF000, 0xA000, 2, 0, bits)) + tuple((*m, 1) for m in ((m, at, 0, shift) for m, at, shift in modes)),
               start, irq=irq)


def vrc4(a0, a1):
    """The address lines that the chip takes for its A0 and A1; of several any one will do. The swap is at A1 alone.
    https://www.nesdev.org/wiki/VRC2_and_VRC4"""
    return swapping([(0xF000 | sum(a0) | line, 0x9000 | line, 1) for line in a1], 31)


def vrc7(*lines):
    """https://www.nesdev.org/wiki/VRC7: two registers at $8000, told apart by one line or any of two."""
    row = pages((0xF000 | sum(lines), 0x8000), (0, 1), (0xF000 | sum(lines), 0x9000), irq=True)
    return row._replace(writes=(row.writes[0], row.writes[2]) + tuple((0xF000 | n, 0x8000 | n, 1, 0, 63) for n in lines))


def commanded(windows, command, value, commands, bits, most=7, irq=False):
    """Register 0 says where a value goes: `commands` has the numbers that stand for registers 1, 2 and so on."""
    return Row(windows, ((*command, 0, 0, most),) + tuple((*value, k, 0, bits, c) for k, c in enumerate(commands, 1)),
               (0,) * (len(commands) + 1), irq=irq)


VRC2 = pages((0xF000, 0x8000), (0xF000, 0xA000), bits=31)
VRC6 = Row(((K16, 0), (K8, 1), (K8, -1)), ((0xF000, 0x8000, 0, 0, 15), (0xF000, 0xC000, 1, 0, 31)), (0, 0), irq=True)
X1_005 = pages((0xFF7E, 0x7E7A), (0xFF7E, 0x7E7C), (0xFF7E, 0x7E7E))
NAMCO = commanded(((K8, 1), (K8, 2), (K8, -2), (K8, -1)), (0xE001, 0x8000), (0xE001, 0x8001), (6, 7), 63)
# Register 1 is the command, and register 0 its bit 6.
MMC3 = Row(swapped(2, 3), ((0xE001, 0x8000, 0, 6, 1), (0xE001, 0x8000, 1, 0, 7), (0xE001, 0x8001, 2, 0, 63, 6), (0xE001, 0x8001, 3, 0, 63, 7)),
           (0, 0, 0, 0), irq=True, command=1)
RAMBO = Row(tuple(((K8, a), (K8, 3), (K8, b), (K8, -1)) for a, b in ((2, 4), (4, 2))),
            ((0xE001, 0x8000, 0, 6, 1), (0xE001, 0x8000, 1, 0, 15)) + tuple((0xE001, 0x8001, k, 0, 31, c) for k, c in ((2, 6), (3, 7), (4, 15))),
            (1, 15, 31, 31, 31), irq=True, command=1)
LOW, FCG, LZ = (0xE100, 0x4100), (0xE00F, 0x6008), (0x800F, 0x8008)


def sachen(bits):
    """https://www.nesdev.org/wiki/Sachen_8259, https://www.nesdev.org/wiki/INES_Mapper_150"""
    return commanded(((K32, 1),), (0xC101, 0x4100), (0xC101, 0x4101), (5,), bits)


# By mapper, and where submappers differ, by those, with None for the others. A board that is known to be different
# and isn't here is None itself. https://www.nesdev.org/wiki/INES_Mapper_002 and so on, by the number.
ROWS = {
    # nothing of the program is switched: only pictures
    **dict.fromkeys((0, 3, 13, 87, 101, 145, 149, 172, 173, 184, 185), FIXED),
    # 32 KiB
    7: whole(0, 7, conflicts=lambda sub: sub == 2), 11: whole(0, 3, conflicts=lambda sub: sub == 2),
    34: {1: whole(0, 255, (0xFFFF, 0x7FFD)), None: whole(0, 255, conflicts=True)}, 38: whole(0, 3, (0xF000, 0x7000)),
    66: whole(4, 3, conflicts=True), 77: whole(0, 15, conflicts=True), 79: whole(3, 1, LOW), 86: whole(4, 3, (0x7000, 0x6000)),
    96: whole(0, 3, conflicts=True), 107: whole(1, 127), 113: whole(3, 7, LOW), 133: whole(2, 1, LOW), 140: whole(4, 3, (0xE000, 0x6000)),
    146: whole(3, 1, LOW), 148: whole(3, 1, conflicts=True), 240: whole(4, 15, (0xE000, 0x4000)), 241: whole(0, 255),
    **dict.fromkeys((137, 138, 139, 141), sachen(7)), **dict.fromkeys((150, 243), sachen(3)),
    # 16 KiB, and a bank that stays
    2: lower(0, 255, conflicts=lambda sub: sub != 1), 10: lower(0, 15, (0xF000, 0xA000)),
    16: {4: lower(0, 15, FCG, irq=True), 5: lower(0, 15, LZ, irq=True),
         None: Row(((K16, 0), (K16, -1)), ((*FCG, 0, 0, 15), (*LZ, 0, 0, 15)), irq=True)},
    67: lower(0, 15, (0xF800, 0xF800), irq=True), 68: {1: None, None: lower(0, 15, (0xF000, 0xF000))}, 70: lower(4, 15, conflicts=True),
    71: lower(0, 15, (0xC000, 0xC000)), 73: lower(0, 7, (0xF000, 0xF000), irq=True), 78: lower(0, 7, conflicts=True), 89: lower(4, 7, conflicts=True),
    93: lower(4, 7, conflicts=True), 94: lower(2, 7, conflicts=True), 152: lower(4, 7, conflicts=True), 156: lower(0, 127, (0xC01F, 0xC010)),
    157: lower(0, 15, LZ, irq=True), 159: lower(0, 15, LZ, irq=True),
    97: one(((K16, -1), (K16, 0)), 0, 31, (0xC000, 0x8000)), 180: one(((K16, FIRST), (K16, 0)), 0, 7, conflicts=True),
    232: Row(((K16, (1, 0, 2)), (K16, (2, 0, 2))), ((0xC000, 0x8000, 0, 3, 3), (0xC000, 0xC000, 1, 0, 3)), (0, 0, 3)),
    # 8 KiB
    9: one(((K8, 0), (K8, -3), (K8, -2), (K8, -1)), 0, 15, (0xF000, 0xA000)), 193: one(((K8, 0), (K8, -3), (K8, -2), (K8, -1)), 0, 15, (0xE007, 0x6003)),
    18: Row(((K8, (0, 1, 4)), (K8, (2, 3, 4)), (K8, (4, 5, 4)), (K8, -1)),
            tuple((0xF003, at, k, 0, 3 if k & 1 else 15) for k, at in enumerate((0x8000, 0x8001, 0x8002, 0x8003, 0x9000, 0x9001))), (0,) * 6, irq=True),
    19: pages((0xF800, 0xE000), (0xF800, 0xE800), (0xF800, 0xF000), irq=True), 210: pages((0xF800, 0xE000), (0xF800, 0xE800), (0xF800, 0xF000)),
    21: {1: vrc4((2,), (4,)), 2: vrc4((0x40,), (0x80,)), None: vrc4((2, 0x40), (4, 0x80))}, 22: VRC2,
    23: {1: vrc4((1,), (2,)), 2: vrc4((4,), (8,)), 3: VRC2, None: vrc4((1, 4), (2, 8))},
    25: {1: vrc4((2,), (1,)), 2: vrc4((8,), (4,)), 3: VRC2, None: vrc4((2, 8), (1, 4))}, 27: vrc4((1,), (2,)),
    24: VRC6, 26: VRC6, 85: {1: vrc7(8), 2: vrc7(16), None: vrc7(8, 16)}, 75: pages((0xF000, 0x8000), (0xF000, 0xA000), (0xF000, 0xC000), bits=15),
    32: {1: VRC2, None: swapping([(0xF000, 0x9000, 1)], 31, irq=False)}, 65: swapping([(0xF007, 0x9000, 7)], 255, (0, 0, 1)),
    33: pages((0xE003, 0x8000), (0xE003, 0x8001)), 48: pages((0xE003, 0x8000), (0xE003, 0x8001), irq=True), 80: X1_005, 207: X1_005,
    82: Row(((K8, 0), (K8, 1), (K8, 2), (K8, -1)), tuple((0xFFFF, 0x7EFA + k, k, 2, 15) for k in range(3)), (0, 0, 0), irq=True),
    # a command, and the value that it is for
    **dict.fromkeys((74, 118, 119, 191, 192, 194, 195), MMC3), 4: {5: None, None: MMC3}, 64: RAMBO, 158: RAMBO,
    **dict.fromkeys((76, 88, 95, 154), NAMCO), 206: {1: FIXED, None: NAMCO},
    69: commanded(((K8, 1), (K8, 2), (K8, 3), (K8, -1)), (0xE000, 0x8000), (0xE000, 0xA000), (9, 10, 11), 63, 15, irq=True),
    112: commanded(((K8, 1), (K8, 2), (K8, -2), (K8, -1)), (0xE001, 0x8000), (0xE001, 0xA000), (0, 1), 255),
}


# --- the boards

class Board:
    """What every board can do. A subclass says what a write does and which bank a window shows."""
    irq = False
    unit = K16              # the bank size that places are named by
    start = ()
    standing = frozenset()  # (bank of `unit` bytes, address): what is always there, as far as the board is used as usual
    moving = 0x8000, 1      # where the others are usually seen, and how many of them side by side
    ports = ()              # (mask, address) of the registers below $8000

    def __init__(self, image):
        self.mapper, self.submapper, self.prg = image.mapper, image.submapper, image.prg
        self.size = len(image.prg)

    def powers(self):
        """States that together cover everything the board can hold at power-on, each with a known reset vector."""
        return [self.start]

    def hears(self, addr):
        """Whether a write to this address may reach a register."""
        return addr >= 0x8000 or addr >= 0x4020 and any(addr & mask == at for mask, at in self.ports)

    def write(self, state, addr, value):
        return state

    def bank(self, state, addr):
        """(number of the bank, its size) that the window with this address shows; the number may be None."""
        raise NotImplementedError

    def offset(self, state, addr):
        if addr < 0x8000:
            return None
        n, size = self.bank(state, addr)
        return None if n is None else (n * size + (addr & size - 1)) % self.size

    def byte(self, state, addr):
        at = self.offset(state, addr)
        return None if at is None else self.prg[at]

    def home(self, n):
        """The address at which bank n of `unit` bytes is usually seen."""
        at, units = self.moving
        return max((a for k, a in self.standing if k == n), default=at + n % units * self.unit)

    def name(self, at):
        """BB:AAAA for a place in PRG ROM."""
        return "%02X:%04X" % (at // self.unit, self.home(at // self.unit) + at % self.unit)

    def parse(self, text):
        """The place that BB:AAAA names."""
        n, a = text.split(":")
        return (int(n, 16) * self.unit + (int(a, 16) & self.unit - 1)) % self.size


class Banked(Board):
    """A board that is a row of the table."""

    def __init__(self, image, row):
        super().__init__(image)
        lists = row.windows if isinstance(row.windows[0][0], tuple) else (row.windows,)
        if row is FIXED and self.size < K16:
            lists = (((K8, FIRST),) * 4,)
        # For each value of register 0, for each 8 KiB from $8000 on: the window that they lie in.
        self.slots = [[w for w in windows for _ in range(w[0] // K8)] for windows in lists]
        self.unit = min(size for windows in lists for size, _ in windows)
        most = max(size for windows in lists for size, _ in windows)
        if not self.size or self.size % most and row is not FIXED or self.size % self.unit:
            raise Unsupported("mapper %d with %d bytes of PRG ROM" % (image.mapper, self.size))
        self.rules, self.start, self.irq, self.command = row.writes, row.start, row.irq, row.command
        self.conflicts = row.conflicts(image.submapper) if callable(row.conflicts) else row.conflicts
        self.ports = tuple(r[:2] for r in row.writes if r[1] < 0x8000)
        # A register that shows one bank keeps no more than the number of that bank.
        self.counts = [256] * len(self.start)
        for size, source in {w for slots in self.slots for w in slots}:
            if not isinstance(source, tuple) and 0 <= source < FIRST:
                self.counts[source] = min(self.counts[source], self.size // size)
        self.start = tuple(v % n for v, n in zip(self.start, self.counts))
        still, moving, base = set(), [], 0x8000
        for size, source in lists[0]:
            units = size // self.unit
            if isinstance(source, tuple) or 0 <= source < FIRST:
                moving.append((base, units))
            else:
                n = self.number(source, size, ()) * units
                still |= {(n + i, base + i * self.unit) for i in range(units)}
            base += size
        self.standing, self.moving = frozenset(still), (moving or [Board.moving])[0]

    def number(self, source, size, state):
        """The bank that a source shows, or None."""
        count = self.size // size
        if isinstance(source, tuple):
            low, high, shift = source
            return None if state[low] is None or state[high] is None else (state[high] << shift | state[low]) % count
        if source < 0:
            return max(count + source, 0)
        return (source - FIRST) % count if source >= FIRST else state[source]

    def bank(self, state, addr):
        slot = addr >> 13 & 3
        if len(self.slots) == 1 or state[0] is not None:
            size, source = self.slots[state[0] if len(self.slots) > 1 else 0][slot]
            return self.number(source, size, state), size
        seen = {(self.number(slots[slot][1], slots[slot][0], state), slots[slot][0]) for slots in self.slots}
        return seen.pop() if len(seen) == 1 else (None, self.unit)

    def powers(self):
        written = {r[2] for r in self.rules}
        unknown = [None if k in written else v for k, v in enumerate(self.start)]
        if self.byte(unknown, 0xFFFC) is not None:
            return [tuple(unknown)]
        source = self.slots[0][3][1]        # no board here with a switched vector has more than one mode
        named = [k for k in (source[:2] if isinstance(source, tuple) else (source,)) if k in written]
        ranges = [range(min(self.counts[k], max(r[4] for r in self.rules if r[2] == k) + 1)) for k in named]
        return [tuple(dict(zip(named, values)).get(k, v) for k, v in enumerate(unknown)) for values in itertools.product(*ranges)]

    def write(self, state, addr, value):
        if not self.hears(addr):
            return state
        if self.conflicts and addr >= 0x8000:
            rom = self.byte(state, addr)
            value = None if rom is None or value is None else value & rom
        out = list(state)
        for mask, at, k, shift, bits, *only in self.rules:
            if addr & mask != at:
                continue
            new = None if value is None else (value >> shift & bits) % self.counts[k]
            if only and state[self.command] is None:
                new = new if new == state[k] else None
            if not only or state[self.command] in (None, only[0]):
                out[k] = new
        return tuple(out)


class Mmc1(Board):
    """https://www.nesdev.org/wiki/MMC1: registers (writes so far, their bits, PRG mode, PRG bank, and which 256 KiB,
    a bit of the first CHR register).

    A second write in the cycle after another is ignored by the chip; that is for the caller to know."""
    start = (0, 0, 3, 0, 0)

    def __init__(self, image):
        super().__init__(image)
        if self.size % K16 or not 0 < self.size <= 0x80000:
            raise Unsupported("an MMC1 with %d bytes of PRG ROM" % self.size)
        self.large = self.size > 0x40000
        self.standing = frozenset() if self.large else frozenset(((self.size // K16 - 1, 0xC000),))

    def powers(self):
        # In mode 3 the last bank has the vectors, in the others any bank can have them.
        half = range(2) if self.large else (0,)
        return [(None, None, 3, None, h) for h in half] + [(None, None, m, b, h) for m in (0, 2) for h in half for b in range(min(16, self.size // K16))]

    def write(self, state, addr, value):
        n, bits, mode, prg, half = state
        if addr < 0x8000:
            return state
        reg = addr >> 13 & 3
        keep = lambda k, old: None if reg == k else old
        outer = lambda v: v if self.large else 0
        if value is None:                   # it may also be a reset, or the fifth
            return None, None, None, keep(3, prg), outer(keep(1, half))
        if value & 0x80:
            return 0, 0, 3, prg, half
        if n is None:                       # it may be the fifth
            return None, None, keep(0, mode), keep(3, prg), outer(keep(1, half))
        if bits is not None:
            bits |= (value & 1) << n
        if n < 4:
            return n + 1, bits, mode, prg, half
        got = lambda k, old, shift, mask: old if reg != k else None if bits is None else bits >> shift & mask
        return 0, 0, got(0, mode, 2, 3), got(3, prg, 0, 31), outer(got(1, half, 4, 1))

    def bank(self, state, addr):
        mode, prg, half = state[2:]
        high = addr >= 0xC000
        if half is None or mode is None:
            return None, K16
        if mode == 2 and not high:
            return half << 4, K16
        if mode == 3 and high:
            return min(half << 4 | 15, self.size // K16 - 1), K16
        if prg is None:
            return None, K16
        return half << 4 | (prg & 15 if mode > 1 else prg & 14 | high), K16


class Mmc5(Banked):
    """https://www.nesdev.org/wiki/MMC5: the PRG mode and four registers, where bit 7 tells ROM from RAM. RAM that
    stands from $8000 on isn't followed: a place in it is None."""
    ROW = Row((((K32, 4),), ((K16, 2), (K16, 4)), ((K16, 2), (K8, 3), (K8, 4)), ((K8, 1), (K8, 2), (K8, 3), (K8, 4))),
              ((0xFFFF, 0x5100, 0, 0, 3),) + tuple((0xFFFF, 0x5113 + k, k, 0, 255) for k in range(1, 5)), (3, 255, 255, 255, 255), irq=True)

    def __init__(self, image):
        super().__init__(image, self.ROW)
        self.counts, self.start = [256] * 5, self.ROW.start
        self.standing = frozenset(((self.size // K8 - 1, 0xE000),))

    def number(self, source, size, state):
        value = state[source]
        if value is None or source != 4 and value < 0x80:
            return None
        return (value & 0x7F) // (size // K8) % (self.size // size)

    def powers(self):
        return [(3, None, None, None, 255)]


def board(image):
    """The board of an image."""
    mapper, sub = image.mapper, image.submapper
    if mapper == 34 and sub not in (1, 2):      # two boards with one number, which such a header can't tell apart
        sub = 1 if len(image.chr) > 0x2000 else 2
    if mapper == 5:
        return Mmc5(image)
    if mapper == 1 and sub not in (5, 7):
        return Mmc1(image)
    row = {5: FIXED}.get(sub) if mapper == 1 else ROWS.get(mapper)
    if isinstance(row, dict):
        row = row.get(sub, row[None])
    if row is None:
        raise Unsupported("mapper %d, submapper %d isn't in tools/kit/boards.py" % (mapper, sub))
    return Banked(image, row)


KNOWN = frozenset(ROWS) | {1, 5}
