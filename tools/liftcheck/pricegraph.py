"""Read the price inequalities of gate books with explicit terms.

Only the declarations, transfers and fixed member charges matter here. The
instruction listings and the validity of all predicates are left to liftcheck.
"""
from collections import namedtuple
from dataclasses import dataclass
from functools import lru_cache
import mmap
from pathlib import Path
import struct

if __package__:
    from . import bookstats, fold, pricecache
    from .gateprices import GATE, Prices
else:
    import bookstats
    import fold
    import pricecache
    from gateprices import GATE, Prices


def terms(reader):
    count = reader.short()
    if count > 16:
        raise ValueError("too many price terms")
    cells = []
    for _ in range(count):
        cell = reader.short()
        if cell > 2050:
            raise ValueError("price cell out of range")
        cells.append((cell, struct.unpack_from("<256I", reader.data, reader.skip(1024))))
    return tuple(cells)


@dataclass
class Gate:
    terms: tuple
    step: int
    claim: int
    position: int
    charges: list
    pools: tuple
    rows_at: int


def read_gate(reader):
    weights = terms(reader)
    step = reader.word()
    pos = reader.skip(8)
    claim = struct.unpack_from("<Q", reader.data, pos)[0]
    if not step or claim >= 1 << 48:
        raise ValueError("invalid gate price")
    count = reader.word()
    sets = reader.skip(32 * count)
    reader.skip(8192 * reader.word())
    kinds = reader.skip(8192)
    pools = (sets, count, kinds)
    reader.skip(8 * reader.short())
    reader.skip(1024 * reader.word())
    for _ in range(reader.word()):
        reader.skip(6 * reader.short())
    count = reader.word()
    if count > 65536:
        raise ValueError("too many rows in gate")
    rows_at = reader.pos
    charges = []
    for _ in range(count):
        reader.skip(27)
        reader.skip(4 * reader.short())
        charges.append((reader.pos, reader.word()))
        for width in (6, 8, 8):
            reader.skip(width * reader.short())
    return Gate(weights, step, claim, pos, charges, pools, rows_at)


class Gates:
    def __init__(self, data):
        r = bookstats.Reader(data)
        if data[:8] != b"RLTG\x01\0\0\0":
            raise ValueError("expected RLTG v1")
        r.skip(8)
        n = r.word()
        if not 0 < n <= 32768:
            raise ValueError("invalid gate count")
        self.gates = [read_gate(r) for _ in range(n)]
        self.units = {GATE + (k << 16) + i: g.claim - charge
                      for k, g in enumerate(self.gates)
                      for i, (_, charge) in enumerate(g.charges)}
        self.entrances = [(r.word(), r.word()) for _ in range(r.word())]
        if r.pos != len(data) or any(x not in self.units for _, x in self.entrances):
            raise ValueError("invalid gate admissions")
        self.data = data

    def alignment(self, gate, terms):
        """Worst differences on entry. Only unlike prices require row values."""
        g = self.gates[gate]
        delta = differences(g.terms, terms)
        if not delta:
            return None
        r = bookstats.Reader(self.data)
        r.sets_at, r.set_count, r.kinds_at = g.pools
        r.pos = g.rows_at
        domains = Domains(r)
        row = fold.START
        costs = []
        for _ in g.charges:
            row = plain_row(r, row, True)
            costs.append(sum(f(domains.domain(row, c, True)) for c, f in delta))
        return costs

    def change(self, increases):
        """Return gate bytes with the specified increases, preserving all other fields."""
        if set(self.units) != set(increases) or min(increases.values(), default=0) < 0:
            raise ValueError("expected one nonnegative increase per row")
        result = bytearray(self.data)
        for k, gate in enumerate(self.gates):
            ids = [GATE + (k << 16) + i for i in range(len(gate.charges))]
            values = [self.units[i] + increases[i] for i in ids]
            claim = max(gate.claim, max(values, default=0))
            if claim >= 1 << 48 or any(claim - u > 0xffffffff for u in values):
                raise ValueError("new prices do not fit gate %d" % k)
            struct.pack_into("<Q", result, gate.position, claim)
            for (offset, _), value in zip(gate.charges, values):
                struct.pack_into("<I", result, offset, claim - value)
        return result


def members(data):
    if data[:6] != b"RLFT\x03\0":
        raise ValueError("expected RLFT v3")
    r = bookstats.Reader(data)
    r.skip(24)
    goals, count = r.word(), r.word()
    r.skip(32 + 4 * goals)
    at = r.skip(count * 56)
    return [struct.unpack_from("<I", data, at + i * 56)[0] for i in range(count)]


@lru_cache(maxsize=8192)
def cube(value, mask):
    if mask == 255:
        return 1 << value
    return sum(1 << v for v in range(256) if v & mask == value)


def values(bits):
    while bits:
        low = bits & -bits
        yield low.bit_length() - 1
        bits -= low


class Domains:
    def __init__(self, reader):
        self.sets = [int.from_bytes(reader.data[i:i + 32], "little")
                     for i in range(reader.sets_at, reader.sets_at + reader.set_count * 32, 32)]
        self.kinds = struct.unpack_from("<2048I", reader.data, reader.kinds_at)
        self.last = None

    def domain(self, r, c, table):
        if c < 2048:
            value, mask = r.ram.get(c, (0, 0))
        else:
            at = 2 * (c - 2048)
            value, mask = r.state[at:at + 2]
        bits = cube(value, mask)
        if table and c < 2048 and mask != 255:
            bits &= self.sets[self.kinds[c]]
        # Set lists need not be sorted and a cell may occur more than once.
        if self.last is not r:
            self.last = r
            self.listed = {}
            for cell, index in r.sets:
                self.listed[cell] = self.listed.get(cell, -1) & self.sets[index]
        bits &= self.listed.get(c, -1)
        return bits


def extrema(weights, smallest):
    @lru_cache(maxsize=1024)
    def evaluate(mask):
        costs = (weights[v] for v in values(mask))
        return min(costs, default=0xffffffff) if smallest else max(costs, default=-(1 << 48))
    return evaluate


def differences(old, new):
    """Combine repeated occurrences of a cell before maximizing the change."""
    if old == new:
        return ()
    delta = {}
    for sign, group in ((-1, old), (1, new)):
        for c, table in group:
            sums = delta.setdefault(c, [0] * 256)
            for v, w in enumerate(table):
                sums[v] += sign * w
    return tuple((c, extrema(row, False)) for c, row in delta.items() if any(row))


def bonds(reader, counts, exits):
    roots = {}
    for _ in range(reader.word()):
        label = reader.word()
        current = [reader.word() for _ in counts]
        if any(i >= n for i, (n, _) in zip(current, counts)):
            raise ValueError("absent contract")
        n = reader.short()
        if n != exits[current[0]]:
            raise ValueError("exit count mismatch")
        dest = struct.unpack_from("<%dI" % n, reader.data, reader.skip(4 * n))
        if label >= GATE:
            roots.setdefault(current[0], []).append((label, dest))
    return roots


def plain_row(r, before, summed):
    """In formats 2 and 3 only RAM is relative to a previous row."""
    at = r.skip(27)
    ram = before.ram.copy()
    for _ in range(r.short()):
        c, val, mask = struct.unpack_from("<HBB", r.data, r.skip(4))
        if c >= 2048:
            raise ValueError("invalid RAM address")
        if mask:
            ram[c] = val, mask
        else:
            ram.pop(c, None)
    price = r.word()
    ones = tuple(sorted(struct.unpack_from("<HI", r.data, r.skip(6)) for _ in range(r.short())))
    r.skip(8 * r.short())
    if summed:
        r.skip(8 * r.short())
    return fold.Row(r.data[at:at + 27], ram, price, ones, (), ())


def plain_transfers(r, pairs, sides, summed):
    first = []
    counts = []
    for side in range(sides):
        n = r.book(pairs)
        counts.append((n, None))
        entry = fold.START
        for _ in range(n):
            entry = plain_row(r, entry, summed)
            r.skip(2 * r.short())
            r.skip(6 * r.short())
            exits = [plain_row(r, entry, summed) for _ in range(r.short())]
            if side == 0:
                first.append((entry.price, exits))
    roots = bonds(r, counts, [len(xs) for _, xs in first])
    for i, offers in roots.items():
        price, exits = first[i]
        for label, dest in offers:
            yield label, price, dest, exits
    for n, _ in counts:
        for _ in range(n):
            last = fold.START
            for _ in range(r.word()):
                last = plain_row(r, last, summed)
                r.skip(4)
                r.skip(2 * r.byte())
    if r.pos != len(r.data):
        raise ValueError("trailing bytes after listings")


def header(reader, gates=None, project=False):
    if reader.data[:4] != b"RLTJ":
        raise ValueError("expected RLTJ")
    reader.skip(4)
    version = reader.word()
    if version not in (2, 3, 6, 7):
        raise ValueError("expected a book with explicit price terms")
    old = terms(reader)
    step = reader.word()
    reader.set_count = reader.word()
    reader.sets_at = reader.skip(32 * reader.set_count)
    reader.skip(8192 * reader.word())
    reader.kinds_at = reader.skip(8192)
    pairs = reader.short()
    reader.skip(8 * pairs)
    summed = version in (3, 7)
    if summed:
        reader.skip(1024 * reader.word())
        for _ in range(reader.word()):
            reader.skip(6 * reader.short())
    sides = reader.short()
    if not sides:
        raise ValueError("no leading book")
    if version < 6:
        return old, step, plain_transfers(reader, pairs, sides, summed)

    @lru_cache(maxsize=None)
    def needs_table(k):
        # Price tables cancel exactly. Do this comparison once per book pair.
        return gates is None or gates.gates[k].terms != old

    def needs_row(target):
        if target < GATE:
            return gates is None or bool(old)
        return needs_table((target - GATE) >> 16)

    cells = None
    if project and gates is not None:
        cells = {c for gate in gates.gates for c, _ in gate.terms}
        cells.update(c for c, _ in old)
    return old, step, transfers(reader, pairs, sides, summed, needs_row, cells)


Price = namedtuple("Price", "price")


def declarations(reader, pairs, summed):
    """Remember offsets and prices while locating the binding table."""
    starts = []
    total = price = 0
    for _ in range(reader.book(pairs)):
        start = reader.pos
        price += reader.row(summed)
        if not 0 <= price <= fold.U32:
            raise ValueError("invalid entry price")
        reader.writes()
        count = reader.number()
        prices = []
        starts.append((start, prices, reader.pos))
        total += count
        value = price
        for _ in range(count):
            value += reader.row(summed)
            if not 0 <= value <= fold.U32:
                raise ValueError("invalid exit price")
            prices.append(value)
    return starts, (len(starts), total)


def project_sets(items, cells):
    """Keep the original positions too. Edits address the unfiltered list."""
    return len(items), [(i, c, p) for i, (c, p) in enumerate(items) if c in cells]


def patch_sets(reader, projection, cells):
    """Apply a compact list patch to selected cells, including duplicates."""
    length, selected = projection
    before = change = j = 0
    keep = []
    number = reader.number
    for _ in range(number()):
        amount, kind = divmod(number(), 4)
        end = before + amount
        if end > length or (kind < 2 and end == length) or kind == 3:
            raise ValueError("invalid set edit")
        # The unchanged span and the edited item have positions relative
        # to the old list. Insertions leave its cursor in place.
        while j < len(selected) and selected[j][0] < end:
            i, c, p = selected[j]
            keep.append((i + change, c, p))
            j += 1
        if kind == 2:
            c, p = number(), number()
            if c in cells:
                keep.append((end + change, c, p))
            change += 1
        else:
            if kind == 0:
                p = number()
            if j < len(selected) and selected[j][0] == end:
                if kind == 0:
                    keep.append((end + change, selected[j][1], p))
                j += 1
            if kind == 1:
                change -= 1
        before = end + (kind != 2)
    for i, c, p in selected[j:]:
        keep.append((i + change, c, p))
    return length + change, keep


def projected_exits(reader, entry, summed, cells, prices, count):
    """Read just what can affect a term. The first pass checked price deltas."""
    state, ram = entry.state, entry.ram
    projection = project_sets(entry.sets, cells)
    pairs = [(c, p) for _, c, p in projection[1]]
    for i in range(count):
        flags = reader.byte()
        if flags & 1:
            state = fold.registers(reader, state)
        if flags & 2:
            ram = fold.ram_delta(reader, ram)
        if flags & 12:
            reader.number()
        if flags & 16:
            projection = patch_sets(reader, projection, cells)
            pairs = [(c, p) for _, c, p in projection[1]]
        if flags & 32:
            reader.changes(2)
        if summed and flags & 64:
            reader.changes(1)
        yield fold.Row(state, ram, prices[i], pairs, (), ())


def transfers(reader, pairs, sides, summed, needs_row, cells):
    if not sides:
        raise ValueError("no leading book")
    starts, count = declarations(reader, pairs, summed)
    counts = [count] + [reader.contracts(summed, pairs) for _ in range(sides - 1)]
    roots = bonds(reader, counts, [len(prices) for _, prices, _ in starts])
    for _ in reader.listings(counts):
        pass
    # Every entry depends on the previous entry. Exits depend on the
    # preceding exits of this contract only. Decode through the last exit
    # whose domain matters for any binding and reuse the remaining prices.
    entry = fold.START
    for i in range(max(roots, default=-1) + 1):
        reader.pos, prices, start = starts[i]
        entry = fold.decode(reader, entry, summed)
        if i not in roots:
            continue
        needed = 0
        for _, dest in roots[i]:
            for j in range(len(dest) - 1, needed - 1, -1):
                if needs_row(dest[j]):
                    needed = j + 1
                    break
        reader.pos = start
        exits = []
        if cells is None:
            row = entry
            for _ in range(needed):
                row = fold.decode(reader, row, summed)
                exits.append(row)
        elif needed:
            exits.extend(projected_exits(reader, entry, summed, cells, prices, needed))
        exits.extend(Price(value) for value in prices[needed:])
        for label, dest in roots[i]:
            yield label, entry.price, dest, exits


def add_book(graph, gates, bounds, data):
    reader = bookstats.Reader(data)
    old, step, rows = header(reader, gates, project=True)
    domains = Domains(reader)
    low = [(c, extrema(row, True)) for c, row in old]
    spans = {}

    def offer(target, row):
        if target < GATE:
            # typed_price::low does not assume the whole table at a home exit.
            return (bounds[target] + 1) * step + sum(
                f(domains.domain(row, c, False)) for c, f in low)
        k = (target - GATE) >> 16
        if k not in spans:
            if gates.gates[k].step != step:
                raise ValueError("different step at destination")
            spans[k] = differences(old, gates.gates[k].terms)
        return gates.units[target] - sum(
            f(domains.domain(row, c, True)) for c, f in spans[k])

    aligned = {}
    for label, price, dest, exits in rows:
        k = (label - GATE) >> 16
        if k not in aligned:
            if gates.gates[k].step != step:
                raise ValueError("different step at source")
            aligned[k] = gates.alignment(k, old)
        if aligned[k] is not None:
            price += aligned[k][label & 65535]
        u = gates.units[label]
        charges = ((t, offer(t, x) + x.price - price - u) for t, x in zip(dest, exits))
        graph.row(label, u, step if not gates.gates[k].terms else 1, charges)


def read(gate_file, member_file, book_files, cache=None):
    gates = Gates(Path(gate_file).read_bytes())
    with Path(member_file).open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as raw:
        bounds = members(raw)
    graph = Prices()
    saved = None if cache is None else pricecache.Books(cache, gates, bounds)
    for path in book_files:
        try:
            with Path(path).open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as raw:
                if saved is None:
                    add_book(graph, gates, bounds, raw)
                else:
                    saved.add(graph, raw, add_book)
        except (IndexError, KeyError, ValueError, struct.error) as exc:
            raise ValueError("%s: invalid price transfer (%s)" % (path, exc)) from exc
    if graph.units != gates.units:
        raise ValueError("books do not cover every gate row")
    if saved is not None:
        graph.cache = {"hits": saved.hits, "misses": saved.misses}
    return gates, graph
