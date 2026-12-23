"""Turns a file for `liftcheck --joint` into its compact form, for the tests.

A compact file has the same contracts and rows, but each row is told by what
changes from the row before it. docs/semantics-lift.md has the layout. This is
written from that description, and not from the code of the checker.
"""
import struct

MAGIC, COMPACT, SUMMED = 0x4A544C52, 4, 3
START = bytes(13) + bytes([2, 2, 2, 2, 2, 0, 0, 0, 0, 2]) + bytes(4)    # nothing is known


class Reader:
    """The old form. Past the end everything reads as 0, as for the checker."""

    def __init__(self, data):
        self.data, self.at = data, 0

    def take(self, n):
        piece = self.data[self.at:self.at + n]
        self.at += n
        return piece + bytes(n - len(piece))

    def number(self, n):
        return int.from_bytes(self.take(n), "little")

    def items(self, kind):
        """A list of sets, relations or limits: what each is about, and its value."""
        keys = ((2,), (2, 2), (4,))[kind]
        return [(tuple(self.number(k) for k in keys), self.number(4)) for _ in range(self.number(2))]

    def row(self, old_ram, summed):
        fixed, ram = self.take(27), dict(old_ram)
        for _ in range(self.number(2)):
            a = self.number(2)
            ram[a] = self.take(2)
        price = self.number(4)
        lists = [self.items(0), self.items(1), self.items(2) if summed else []]
        return fixed, ram, price, lists


def number(v):
    v %= 1 << 32
    if v < 192:
        return bytes([v])
    if v < 16320:
        return bytes([192 + (v - 192) // 256, (v - 192) % 256])
    return b"\xff" + v.to_bytes(4, "little")


def changes(old, new):
    """How many changes make the new list from the old one, and their bytes."""
    out, count, kept, i, j = b"", 0, 0, 0, 0
    while i < len(old) or j < len(new):
        if i < len(old) and j < len(new) and old[i] == new[j]:
            i, j, kept = i + 1, j + 1, kept + 1
            continue
        if j == len(new) or (i < len(old) and old[i][0] < new[j][0]):
            out, i = out + number(4 * kept + 1), i + 1
        elif i < len(old) and old[i][0] == new[j][0]:
            out, i, j = out + number(4 * kept) + number(new[j][1]), i + 1, j + 1
        else:
            out += number(4 * kept + 2) + b"".join(map(number, new[j][0])) + number(new[j][1])
            j += 1
        count, kept = count + 1, 0
    return count, out


def pack_row(row, old):
    (fixed, ram, price, lists), (was, was_ram, was_price, was_lists) = row, old
    pieces = [(k * 2, 2) for k in range(6)] + [(12, 11), (23, 4)]
    regs, out, head = 0, b"", 0
    for bit, (k, n) in enumerate(pieces):
        if fixed[k:k + n] == was[k:k + n]:
            continue
        regs |= 1 << bit
        out += fixed[k:k + n] if bit < 7 else number(
            int.from_bytes(was[k:], "little") - int.from_bytes(fixed[k:], "little"))
    if regs:
        head, out = 1, bytes([regs]) + out
    unknown = bytes(2)
    moved = [a for a in sorted(ram.keys() | was_ram.keys()) if ram.get(a, unknown) != was_ram.get(a, unknown)]
    if moved:
        head |= 2
        out += number(len(moved)) + b"".join(struct.pack("<H", a) + ram.get(a, unknown) for a in moved)
    if price != was_price:
        head |= 4 if price > was_price else 8
        out += number(abs(price - was_price))
    for k in range(3):
        count, more = changes(was_lists[k], lists[k])
        if count:
            head |= 16 << k
            out += number(count) + more
    return bytes([head]) + out


def pack_contract(f, before, summed):
    """The compact form of the next contract, and its entry."""
    entry = f.row(before[1], summed)
    out = pack_row(entry, before)
    writes, runs, end = [f.number(2) for _ in range(f.number(2))], [], 0
    for a in sorted(set(writes)):
        if runs and a == end:
            runs[-1][1] += 1
        else:
            runs.append([a - end, 1])
        end = a + 1
    out += number(len(runs)) + b"".join(number(skip) + number(n) for skip, n in runs)
    count, puts = changes([], f.items(0))
    out += number(count) + puts
    exits, last = [f.row(entry[1], summed) for _ in range(f.number(2))], entry
    out += number(len(exits))
    for r in exits:
        out, last = out + pack_row(r, last), r
    return out, entry


def pack_listing(f, entry, summed):
    count, out, last = f.number(4), b"", entry
    for _ in range(count):
        r = f.row(last[1], summed)
        out, last = out + pack_row(r, last), r
        call, cuts = f.number(4), f.number(1)
        out += number(call) + number(cuts) + b"".join(number(f.number(2)) for _ in range(cuts))
    return struct.pack("<II", count, len(out)) + out


def compact_parts(data):
    """The compact form of the whole file, as its parts by name."""
    f = Reader(data)
    f.take(4)
    form = f.number(4)
    summed = form == SUMMED

    def count(size):
        n = f.number(size)
        f.at -= size
        f.take(size)
        return n

    start = f.at
    if form == 1:
        f.take(2)
    else:
        f.take(1026 * count(2))
    f.take(4)
    f.take(32 * count(4))
    f.take(8192 * count(4))
    f.take(8192)
    pairs = count(2)
    f.take(8 * pairs)
    if summed:
        f.take(1024 * count(4))
        for _ in range(count(4)):
            f.take(6 * count(2))
    books = count(2)
    parts = {"header": struct.pack("<II", MAGIC, form + COMPACT), "table": data[start:f.at]}
    entries, out = [], b""
    for _ in range(books):
        out += f.take(256 + (pairs + 7) // 8)
        contracts, last = f.number(4), (START, {}, 0, [[], [], []])
        out += struct.pack("<I", contracts)
        for _ in range(contracts):
            more, last = pack_contract(f, last, summed)
            out += more
            entries.append(last)
    parts["books"], start = out, f.at
    for _ in range(count(4)):
        f.take(4 + 4 * books)
        f.take(4 * count(2))
    parts["bonds"] = data[start:f.at]
    parts["rows"] = b"".join(pack_listing(f, e, summed) for e in entries)
    return parts


def compact(data):
    return b"".join(compact_parts(data).values())
