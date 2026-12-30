"""Sets of bytes, and what the processor's operations make of them. The domain of tools/writers and of the lift.

A set of bytes is an int of 256 bits. A value is a tuple (set, seed, table, origin): the byte is in the
set, and if `seed` is given it is table[v], where v is the byte that the seed stands for. So two values
with one seed are known to belong together, for example the two halves of an entry of a pointer table.
`origin` is (base, table) for a byte that was read at base + table[v], else None.

A flag is a tuple (mask, seed, when): bit 0 of the mask says that it can be clear, bit 1 that it can be
set; if `seed` is given the flag is set exactly for the seed's values in the set `when`.
"""
from functools import lru_cache

ANY = (1 << 256) - 1
SAME = bytes(range(256))
HIGH = ANY ^ ((1 << 128) - 1)
UNKNOWN = (ANY, None, None, None)
EITHER = (3, None, 0)


@lru_cache(1 << 16)
def bits(s):
    return tuple(i for i, c in enumerate(reversed(bin(s)[2:])) if c == "1")


def count(s):
    return bin(s).count("1")


def one(s):
    return s & (s - 1) == 0


def low(s):
    return (s & -s).bit_length() - 1


def const(v):
    return (1 << v, None, None, None)


def setof(vs):
    r = 0
    for v in vs:
        r |= 1 << v
    return r


@lru_cache(1 << 17)
def image(s, t):
    """The set of table[v] for v in the set."""
    if t == SAME:
        return s
    return setof(set(t) if s == ANY else {t[i] for i in bits(s)})


@lru_cache(1 << 17)
def preimage(t, s):
    """The set of v with table[v] in the set."""
    if t == SAME:
        return s
    return setof(i for i in range(256) if s >> t[i] & 1)


def show(s):
    """A set as ranges of hexadecimal bytes."""
    out = []
    for v in bits(s):
        if out and out[-1][1] == v - 1:
            out[-1][1] = v
        else:
            out.append([v, v])
    return " ".join("%02X" % a if a == b else "%02X-%02X" % (a, b) for a, b in out) or "-"


def of(s):
    return (s, None, None, None)


def apply(v, t):
    """The value of a function, given as a table, of a value."""
    return (image(v[0], t), v[1], v[2].translate(t) if v[1] else None, None)


def flag(v, when):
    """The flag that is set when the value is in the set `when`."""
    s, seed, t, _ = v
    return ((1 if s & ~when else 0) | (2 if s & when else 0), seed, preimage(t, when) if seed else 0)


def fixed(b):
    return (2 if b else 1, None, 0)


INC = bytes((i + 1) & 255 for i in range(256))
DEC = bytes((i - 1) & 255 for i in range(256))
ASL = bytes(i << 1 & 255 for i in range(256))
LSR = bytes(i >> 1 for i in range(256))
ODD = setof(range(1, 256, 2))
# What any byte AND v can be, and any byte ORA v.
UNDER = [setof(i for i in range(256) if not i & ~v) for v in range(256)]
ABOVE = [setof(i for i in range(256) if i & v == v) for v in range(256)]


def _calc(op, a, b, c):
    """One byte operation: the result and the carry."""
    if op == "add":
        r = a + b + c
        return r & 255, r > 255
    if op == "cmp":
        return (a - b) & 255, a >= b
    if op == "and":
        return a & b, 0
    if op == "ora":
        return a | b, 0
    if op == "eor":
        return a ^ b, 0
    if op == "rol":
        return (a << 1 | c) & 255, a >> 7
    return a >> 1 | c << 7, a & 1  # ror


@lru_cache(1 << 16)
def _tables(op, ta, tb, tc):
    out = bytearray(256)
    carry = 0
    for i in range(256):
        out[i], k = _calc(op, ta[i], tb[i], tc >> i & 1)
        if k:
            carry |= 1 << i
    return bytes(out), carry


@lru_cache(1 << 17)
def _sets(op, a, b, cm):
    """The operation on two sets and a mask of carries, without any relation between them."""
    cs = [c for c in (0, 1) if cm >> c & 1]
    if op in ("rol", "ror"):
        res = [_calc(op, x, 0, c) for x in bits(a) for c in cs]
        return setof({r for r, _ in res}), setof({int(k) for _, k in res})
    if op == "add":
        if bin(a).count("1") < bin(b).count("1"):
            a, b = b, a
        t = 0
        for x in bits(b):
            t |= a << x
        r = 0
        for c in cs:
            r |= t << c
        return r & ANY | r >> 256, (1 if r & ANY else 0) | (2 if r >> 256 else 0)
    if op == "cmp":
        r, _ = _sets("add", a, setof(255 - x for x in bits(b)), 2)
        return r, (2 if a.bit_length() > low(b) else 0) | (1 if low(a) < b.bit_length() - 1 else 0)
    if a == ANY or b == ANY:
        r = 0
        for v in bits(b if a == ANY else a):
            r |= ANY if op == "eor" else UNDER[v] if op == "and" else ABOVE[v]
        return r, 1
    return setof({_calc(op, x, y, 0)[0] for x in bits(a) for y in bits(b)}), 1


def _fill(v):
    return bytes([v]) * 256


def binary(op, a, b, c=(1, None, 0)):
    """The operation on two values and a carry flag: (value, carry flag). The value has a seed only if
    everything that varies hangs on one seed."""
    if not a[0] or not b[0]:
        return of(0), (0, None, 0)
    seeds = set()
    for v in (a, b):
        if not one(v[0]):
            seeds.add(v[1])
    if op in ("add", "rol", "ror") and c[0] == 3:
        seeds.add(c[1])
    if len(seeds) == 0:
        r, k = _calc(op, low(a[0]), low(b[0]), 1 if c[0] == 2 else 0)
        seed = a[1] or b[1]
        if not seed or a[1] and b[1] and a[1] != b[1]:
            return const(r), fixed(k)
        seeds.add(seed)
    if len(seeds) == 1 and None not in seeds:
        seed = seeds.pop()
        ta, tb = (v[2] if v[1] == seed else _fill(low(v[0])) for v in (a, b))
        tc = c[2] if c[0] == 3 else ANY if c[0] == 2 else 0
        t, k = _tables(op, ta, tb, tc)
        dom = preimage(ta, a[0]) & preimage(tb, b[0])
        return (image(dom, t), seed, t, None), ((1 if dom & ~k else 0) | (2 if dom & k else 0), seed, k)
    r, k = _sets(op, a[0], b[0], c[0])
    return of(r), (k, None, 0)


def join(a, b):
    if a == b:
        return a
    keep = a[1] is not None and a[1] == b[1] and a[2] == b[2]
    return (a[0] | b[0], a[1] if keep else None, a[2] if keep else None, a[3] if keep and a[3] == b[3] else None)


def join_flag(a, b):
    if a == b:
        return a
    keep = a[1] is not None and a[1] == b[1] and a[2] == b[2]
    return (a[0] | b[0], a[1] if keep else None, a[2] if keep else 0)
