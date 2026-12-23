"""The analysis: from the vectors along every path, with (mapping, address) as the place.

Every routine has one summary for each mapping it is entered with: what it is entered with, what it
returns, and which cells it may write. A routine that takes its own return address off the stack is
followed anew from each call, with that address known; so a dispatcher that reads a table behind the
call needs no rule of its own. Where NMI may be on, the handler is taken to run between any two
instructions, as a call. The rules only ever add to what is possible; whatever is taken for granted
is written to `Analysis.taken`, and every path that is not followed to `Analysis.stops`.

States at one place are kept apart while their index registers are known exactly, so a loop that counts
by constants is followed turn by turn; in a routine that stores through a pointer that was not found
otherwise, the pointers in zero page count too.

The config can claim that a cell only ever holds certain values. A run that uses the claims lists the
stores that may break one.
"""
import heapq

from domain import (ANY, ASL, DEC, EITHER, HIGH, INC, LSR, ODD, SAME, UNKNOWN, apply, binary, bits, const, count, fixed, flag,
                    image, join, join_flag, low, of, one, preimage)
from image import MODIFY, STORES

BRANCH = {"BPL": ("n", 0), "BMI": ("n", 1), "BVC": ("v", 0), "BVS": ("v", 1),
          "BCC": ("c", 0), "BCS": ("c", 1), "BNE": ("z", 0), "BEQ": ("z", 1)}
LOAD = {"LDA": "a", "LDX": "x", "LDY": "y"}
HELD = {"STA": "a", "STX": "x", "STY": "y"}
MOVE = {"TAX": ("a", "x"), "TAY": ("a", "y"), "TXA": ("x", "a"), "TYA": ("y", "a")}
COUNT = {"INX": ("x", INC), "INY": ("y", INC), "DEX": ("x", DEC), "DEY": ("y", DEC)}
ENTRY = {"A0": "a", "X0": "x", "Y0": "y"}
SPACE = (1 << 65536) - 1
RAM = (1 << 0x800) - 1
CART = ((1 << 0x2000) - 1) << 0x6000
CTRL = sum(1 << a for a in range(0x2000, 0x4000, 8))
ROMSPACE = SPACE ^ ((1 << 0x8000) - 1)
OFF, ON, FRESH = 0, 1, 2
FRESH_LIMIT = 64
MAX_PAIRS = 1024
MAX_SPLIT = 16
MAX_TURNS = 40
MAX_APART = 300
MAX_DEEP = 9000


def cells_of(mask):
    """RAM and cartridge RAM cells of a set of CPU addresses, the RAM's mirrors folded."""
    r = mask & CART
    for i in range(4):
        r |= mask >> 0x800 * i & RAM
    return r


def span(mask):
    """The runs of consecutive addresses in a set: [(lo, hi)]."""
    out = []
    row = bin(mask)[:1:-1] + "0"
    a = row.find("1")
    while a >= 0:
        b = row.find("0", a)
        out.append((a, b - 1))
        a = row.find("1", b)
    return out


class State:
    __slots__ = ("a", "x", "y", "c", "z", "n", "v", "mem", "pairs", "stk", "ser", "age")

    def equal(self, o):
        return self is o or all(getattr(self, k) == getattr(o, k) for k in State.__slots__)

    def copy(self):
        t = State()
        for k in State.__slots__:
            setattr(t, k, getattr(self, k))
        t.mem = dict(self.mem)
        t.pairs = dict(self.pairs)
        return t


REGS = ("a", "x", "y")
FLAGS = ("c", "z", "n", "v")


def pair(st, z):
    """The pointers that the cells z, z + 1 can hold, if they are few enough to be listed; else None."""
    old = st.pairs.get(z)
    if old is not None:
        return old
    p, h = st.mem.get(z), st.mem.get(z + 1 & 255)
    if p is None or h is None:
        return None
    if p[1] and p[1] == h[1]:
        dom = preimage(p[2], p[0]) & preimage(h[2], h[0])
        return frozenset(p[2][i] | h[2][i] << 8 for i in bits(dom))
    if count(p[0]) * count(h[0]) <= 64:
        return frozenset(i | j << 8 for i in bits(p[0]) for j in bits(h[0]))
    return None


def merge(a, b):
    """The join of two states, or a itself if b adds nothing."""
    if a is b:
        return a
    t = State()
    same = True
    for k in REGS:
        u = getattr(a, k)
        w = join(u, getattr(b, k))
        same = same and w == u
        setattr(t, k, w)
    for k in FLAGS:
        u = getattr(a, k)
        w = join_flag(u, getattr(b, k))
        same = same and w == u
        setattr(t, k, w)
    t.mem = {}
    for k, u in a.mem.items():
        w = b.mem.get(k)
        if w is not None:
            w = join(u, w)
            if w[0] != ANY or w[1]:
                t.mem[k] = w
        if w is None or w != u:
            same = False
    t.pairs = {}
    for z, u in a.pairs.items():
        w = pair(b, z)
        w = u if w is u or w == u else u | w if w is not None else None
        if w is not None and len(w) <= MAX_PAIRS:
            t.pairs[z] = w
        if w != u:
            same = False
    t.stk = tuple(join(u, w) for u, w in zip(a.stk, b.stk))
    t.ser = a.ser if a.ser == b.ser else None
    t.age = max(a.age, b.age)
    same = same and t.stk == a.stk and t.ser == a.ser and t.age == a.age
    return a if same else t


def drop_seed(st, seed):
    """Forgets what hangs on a seed that is about to stand for another byte."""
    for k in REGS:
        v = getattr(st, k)
        if v[1] == seed:
            setattr(st, k, of(v[0]))
    for k in FLAGS:
        f = getattr(st, k)
        if f[1] == seed:
            setattr(st, k, (f[0], None, 0))
    for k, v in st.mem.items():
        if v[1] == seed:
            st.mem[k] = of(v[0])
    if any(v[1] == seed for v in st.stk):
        st.stk = tuple(of(v[0]) if v[1] == seed else v for v in st.stk)


def refine(st, seed, allowed):
    """Keeps only the states in which the seed's byte is in the set. False if there is none."""
    def cut(v):
        return (v[0] & image(allowed, v[2]),) + v[1:]
    for k in REGS:
        v = getattr(st, k)
        if v[1] == seed:
            v = cut(v)
            if not v[0]:
                return False
            setattr(st, k, v)
    for k, v in st.mem.items():
        if v[1] == seed:
            st.mem[k] = v = cut(v)
            if not v[0]:
                return False
    if any(v[1] == seed for v in st.stk):
        st.stk = tuple(cut(v) if v[1] == seed else v for v in st.stk)
        if any(not v[0] for v in st.stk):
            return False
    for k in FLAGS:
        f = getattr(st, k)
        if f[1] == seed:
            m = f[0] & ((2 if f[2] & allowed else 0) | (1 if allowed & ~f[2] else 0))
            if not m:
                return False
            setattr(st, k, (m, seed, f[2]))
    return True


class Frame:
    """A routine: entered at a place with a mapping, NMI off or on, and perhaps one value of a register."""
    __slots__ = ("id", "pc", "place", "map", "nmi", "split", "states", "inputs", "turns", "exits", "ends", "mod", "callers",
                 "kind", "order", "calls", "many")

    def __init__(self, i, pc, place, m, nmi, split, kind):
        self.id, self.pc, self.place, self.map, self.nmi, self.split, self.kind = i, pc, place, m, nmi, split, kind
        self.states, self.inputs, self.turns = {}, {}, {}
        self.exits, self.ends, self.mod, self.callers, self.order, self.calls = {}, {}, 0, set(), 0, {}
        self.many = {}


class Store:
    """What is known of one store instruction, over all states it was met in."""
    __slots__ = ("ins", "mask", "index", "wild", "pcs", "maps", "pointers")

    def __init__(self, ins):
        self.ins, self.mask, self.index, self.wild, self.pcs, self.maps, self.pointers = ins, 0, 0, False, set(), set(), set()


class Analysis:
    def __init__(self, image, config=None, plain=True, code=frozenset(), before=None):
        self.im, self.cfg = image, config or {}
        pullers, splitters, levels = before or ((), {}, {})     # what the round before has learnt
        self.pullers = set(pullers)     # routines that take their return address: followed from each call
        self.splitters = {p: dict(k) for p, k in splitters.items()}     # routine -> register -> how it is
                                        # followed, once for each value or sign
        self.levels = levels
        self.loops = {}                 # (first, last) place -> 2 to keep states apart by registers and pointers,
        self.loop_of = {}               # 1 by registers, 0 not at all; and the loops around each place
        self.scanned = set()
        self.old_code = code            # places reached in the round before; they end a jump table
        self.frames, self.byid, self.heap, self.waiting = {}, [], [], set()
        self.stores, self.pushes, self.code = {}, {}, {}
        self.stops, self.taken, self.tables, self.rows = {}, {}, {}, {}
        self.handlers = {}              # mapping -> frames that the NMI enters with it
        self.irq = set()
        self.steps = self.seq = 0
        self.tabs = {}
        self.halves = {}                # loop -> the cells of the pointers that it stores through
        self.claims = {} if plain else self.cfg.get("claims", {})
        self.claimed = sum(1 << c for c in self.claims)
        self.open = {}                  # stores that may break a claim: place -> cell -> values

    def learnt(self):
        return self.pullers, self.splitters, self.loops

    def forget(self):
        """Drops the states, which take most of the memory; the lists stay."""
        for f in self.byid:
            f.states, f.inputs, f.exits, f.ends = dict.fromkeys(f.states), {}, {}, {}

    # --- what is reported

    def stop(self, place, why):
        self.stops.setdefault((place, why), 0)
        self.stops[place, why] += 1

    def take(self, kind, place, what):
        self.taken.setdefault(kind, {}).setdefault(place, set()).add(what)

    # --- the work list

    def push(self, fr, key):
        if (fr.id, key) not in self.waiting:
            self.waiting.add((fr.id, key))
            self.seq += 1
            heapq.heappush(self.heap, (-fr.order, key[0], self.seq, fr.id, key))

    def flow(self, fr, key, st, tag=0):
        """Notes the state that the instruction in hand sends to a key of a frame: (pc, mapping, nmi, stack
        depth, sites). The state there is the join of the last one from each place that leads to it; so
        what a place sent before it was known well does not stay."""
        place = self.im.place(key[1], key[0])
        if place not in self.scanned:
            self.scan(key[1], key[0])
        key = key[:5] + (self.apart(place, st),)
        put = fr.inputs.setdefault(key, {})
        src = (self.now, tag)
        was = put.get(src)
        if was is not None and was.equal(st):
            return
        put[src] = st
        if key not in fr.states and key[5] and not self.room(fr, key, place):
            return
        self.joined(fr.states, key, put, was, st, fr.turns, lambda: self.push(fr, key))

    def apart(self, place, st):
        """What keeps a state in a loop apart from others at the same place: the index registers if they are
        known exactly, and in some loops the pointers."""
        loops = self.loop_of.get(place)
        if not loops:
            return None
        how = [self.loops[k] for k in loops]
        if 0 in how:
            return None
        x, y = (low(v[0]) if one(v[0]) else None for v in (st.x, st.y))
        if 2 in how:
            cells = sorted(set().union(*(self.halves[k] for k in loops)) & st.mem.keys())
            return x, y, tuple((z, low(st.mem[z][0])) for z in cells if one(st.mem[z][0]))
        return x, y

    def room(self, fr, key, place):
        """Counts the states at a place in a loop; if they are too many the loop is followed less closely."""
        k = key[:5]
        n = fr.many[k] = fr.many.get(k, 0) + 1
        if n <= (MAX_DEEP if len(key[5]) == 3 else MAX_APART):
            return True
        self.coarser(fr, place)
        return False

    def coarser(self, fr, place):
        """Follows the loops around a place less closely from now on, and this routine from its start again."""
        top = max(self.loops[k] for k in self.loop_of[place])
        for k in self.loop_of[place]:
            self.loops[k] = min(self.loops[k], top - 1)
        first = [k for k in fr.states if k[5] is None and k[3] == 0 and k[4] == () and k[0] == fr.pc and k[1] == fr.map and k[2] == fr.nmi]
        fr.states = {k: fr.states[k] for k in first}
        fr.inputs = {k: {None: fr.states[k]} for k in first}
        fr.exits, fr.ends, fr.many, fr.turns = {}, {}, {}, {}
        for k in first:
            self.push(fr, k)

    def scan(self, m, pc):
        """Finds the loops ahead: what a backward branch or jump spans, up to 256 bytes."""
        todo = [pc]
        while todo:
            pc = todo.pop()
            while True:
                place = self.im.place(m, pc)
                ins = self.im.decode(m, pc) if place is not None and place not in self.scanned else None
                if ins is None:
                    break
                self.scanned.add(place)
                name, mode, x, n, _ = ins
                if (mode == "rel" or name == "JMP" and mode == "abs") and 0 <= pc - x < 256 and (pc >= 0x8000) == (x >= 0x8000):
                    k = place - (pc - x), place + n - 1
                    how, cells = self.worth(m, x, pc)
                    if how and k not in self.loops:
                        self.loops[k], self.halves[k] = min(how, self.levels.get(k, how)), cells
                        for p in range(k[0], k[1] + 1):
                            self.loop_of.setdefault(p, []).append(k)
                if mode == "rel" or name == "JMP" and mode == "abs":
                    todo.append(x)
                if name in ("JMP", "RTS", "RTI", "BRK"):
                    break
                pc = pc + n & 0xFFFF

    def worth(self, m, pc, end):
        """How closely to follow a loop: 2 if it stores through a pointer, 1 if it stores with an index; and
        the cells of those pointers."""
        how, cells = 0, set()
        while pc <= end:
            ins = self.im.decode(m, pc)
            if ins is None:
                break
            if ins[0] in STORES or ins[0] in MODIFY:
                how = max(how, {"izy": 2, "zpx": 1, "zpy": 1, "abx": 1, "aby": 1, "izx": 1}.get(ins[1], 0))
                if ins[1] == "izy":
                    cells |= {ins[2], ins[2] + 1 & 255}
            pc += ins[3]
        return how, cells

    def joined(self, states, key, put, was, st, turns, changed):
        """Brings the state at a key up to date after one of the states that lead to it went from `was` to `st`."""
        old = states.get(key)
        n = turns[key] = turns.get(key, 0) + 1
        if old is None or len(put) == 1 and n <= MAX_TURNS:
            new = st
        elif was is None or n > MAX_TURNS or st.equal(merge(st, was)):
            new = merge(old, st)
        else:
            new = None
            for t in put.values():
                new = t if new is None else merge(new, t)
        if old is None or not old.equal(new):
            states[key] = new
            changed()

    def enter(self, pc, m, nmi, split, st, kind="call", order=0):
        """The frame for a routine, with the state joined to what it is entered with."""
        place = self.im.place(m, pc)
        k = (pc, m, nmi, split, kind)
        fr = self.frames.get(k)
        if fr is None:
            fr = self.frames[k] = Frame(len(self.byid), pc, place, m, nmi, split, kind)
            fr.order = order
            self.byid.append(fr)
        e = State()
        regs = {}
        for seed, r in ENTRY.items():
            v = getattr(st, r)
            if v[1]:
                regs[v[1], v[2]] = seed
            setattr(e, r, (v[0], seed, SAME, None))
        for f in FLAGS:
            g = getattr(st, f)
            setattr(e, f, (g[0], None, 0))
        e.mem = {}
        for c, v in st.mem.items():
            seed = regs.get((v[1], v[2])) if v[1] else None
            if seed or v[0] != ANY:
                e.mem[c] = (v[0], seed, SAME if seed else None, None)
        e.pairs = {}
        for z in self.pointer_cells():
            p = pair(st, z)
            if p is not None and len(p) <= MAX_PAIRS:
                e.pairs[z] = p
        e.stk, e.ser, e.age = (), st.ser, st.age if nmi == FRESH else 0
        key = (pc, m, nmi, 0, (), None)
        old = fr.states.get(key)
        new = e if old is None else merge(old, e)
        if new is not old:
            fr.states[key] = new
            fr.inputs[key] = {None: new}
            self.push(fr, key)
        return fr

    _pcells = None

    def pointer_cells(self):
        """Zero page cells that some (zp),Y or JMP () in the image could use; only these are worth pairs."""
        if self._pcells is None:
            prg = self.im.prg
            s = {prg[i + 1] for i in range(len(prg) - 1) if prg[i] & 0x1F == 0x11}
            s |= {prg[i + 1] for i in range(len(prg) - 2) if prg[i] == 0x6C and prg[i + 2] == 0}
            self._pcells = frozenset(s)
        return self._pcells

    def run(self):
        """Follows everything from the vectors until nothing changes."""
        top = State()
        top.a = top.x = top.y = UNKNOWN
        top.c = top.z = top.n = top.v = EITHER
        top.mem, top.pairs, top.stk, top.ser, top.age = {}, {}, (), None, 0
        self.top = top
        for m in self.cfg.get("start") or self.im.maps():
            pc = self.vector(m, 0xFFFC)
            if pc is not None and self.im.place(m, pc) is not None:
                self.enter(pc, m, OFF, (), top, "reset")
            else:
                self.stop(None, "the reset vector with mapping %s leads to no code" % (m,))
        while self.heap:
            *_, i, key = heapq.heappop(self.heap)
            self.waiting.discard((i, key))
            if key in self.byid[i].states:
                self.step(self.byid[i], key)
                self.steps += 1
        return self

    def vector(self, m, at):
        lo, hi = self.im.byte(m, at), self.im.byte(m, at + 1)
        return None if lo is None or hi is None else lo | hi << 8

    # --- memory

    def tracked(self, m, a):
        """The cell for a CPU address if its content can be followed, else None."""
        if a < 0x2000:
            a &= 0x7FF
            return None if 0x100 <= a < 0x200 else a
        if 0x6000 <= a < 0x8000 and m[2] and self.im.copy(a) is None:
            return a
        return None

    def cell(self, fr, key, st, c):
        """The value of a cell; from now on the state knows that the cell holds it."""
        v = st.mem.get(c)
        if v is None:
            v = of(self.claims.get(c, ANY))
        if v[1] is None and not one(v[0]):
            seed = (key[0], c)
            drop_seed(st, seed)
            v = (v[0], seed, SAME, None)
            st.mem[c] = v
        return v

    def peek(self, st, c):
        v = st.mem.get(c)
        return self.claims.get(c, ANY) if v is None else v[0]

    def content(self, m, st, mask):
        """The set of bytes that a read somewhere in a set of addresses can give."""
        if count(mask) > 0x2000:
            return ANY
        s = 0
        for lo, hi in span(mask):
            for a in range(lo, hi + 1):
                b = self.im.byte(m, a)
                if b is not None:
                    s |= 1 << b
                else:
                    c = self.tracked(m, a)
                    if c is None:
                        return ANY
                    s |= self.peek(st, c)
                if s == ANY:
                    return s
        return s

    def table(self, m, base):
        """The 256 bytes from a CPU address on, and the set of the indices at which they are known."""
        k = (m, base)
        r = self.tabs.get(k)
        if r is None:
            bs = [self.im.byte(m, base + i & 0xFFFF) for i in range(256)]
            r = self.tabs[k] = (bytes(b or 0 for b in bs), sum(1 << i for i, b in enumerate(bs) if b is not None))
        return r

    def indexed(self, fr, key, st, base, i, wrap):
        """The value read at base + index."""
        m = key[1]
        if not wrap:
            t, known = self.table(m, base)
            if i[0] & ~known == 0:
                if one(i[0]) and not i[1]:
                    return const(t[low(i[0])])
                return (image(i[0], t), i[1], i[2].translate(t) if i[1] else None, (base, i[2]) if i[1] else None)
        elif one(i[0]):
            return self.cell(fr, key, st, base + low(i[0]) & 255)
        mask = 0
        for v in bits(i[0]):
            mask |= 1 << (base + v & (255 if wrap else 0xFFFF))
        return of(self.content(m, st, mask))

    def pointer(self, st, z):
        """What the pointer at z, z + 1 can be: a set of pointers, or (low bytes, high bytes)."""
        p = pair(st, z)
        lo, hi = self.peek(st, z), self.peek(st, z + 1 & 255)
        if p is None:
            return lo, hi
        return p if lo == ANY == hi else frozenset(q for q in p if lo >> (q & 255) & 1 and hi >> (q >> 8) & 1)

    def through(self, ptr, ys):
        """The addresses of (pointer) + index as a set, and whether the high byte is unknown."""
        if isinstance(ptr, frozenset):
            r = 0
            for p in ptr:
                r |= ys << p
            return (r | r >> 65536) & SPACE, False
        lo, hi = ptr
        if hi == ANY:
            return SPACE, True
        t = 0
        for v in bits(lo):
            t |= ys << v
        r = 0
        for h in bits(hi):
            r |= t << (h << 8)
        return (r | r >> 65536) & SPACE, False

    def write(self, fr, key, st, ins, mask, v, wild):
        """One store: notes it, and does to the state what it may do."""
        m = key[1]
        exact = one(mask)
        mod = SPACE if wild else mask
        cells = cells_of(mod)
        if cells & ~fr.mod:
            fr.mod |= cells
            for c in fr.callers:
                self.push(self.byid[c[0]], c[1])
        if exact:
            a = low(mask)
            c = self.tracked(m, a)
            if c is None:
                st.mem.pop(a, None)
            if c is not None:
                for z in (c, c - 1 & 255 if c < 256 else None):
                    st.pairs.pop(z, None)
                if v[0] == ANY and not v[1]:
                    st.mem.pop(c, None)
                elif c in st.mem or ins[1] in ("zp", "abs", "zpx", "zpy"):
                    st.mem[c] = v           # what clears all of the RAM leaves nothing worth keeping
                if c < 256:
                    for z in (c, c - 1 & 255):
                        if z in self.pointer_cells() and z in st.mem and (z + 1 & 255) in st.mem:
                            p = pair(st, z)
                            if p is not None and len(p) <= MAX_PAIRS:
                                st.pairs[z] = p
        else:
            for c in [c for c in st.mem if cells >> c & 1]:
                w = None if wild else st.mem[c][0] | v[0]
                if w is None or w == ANY:
                    del st.mem[c]
                else:
                    st.mem[c] = of(w)
            for z in [z for z in st.pairs if cells >> z & 1 or cells >> (z + 1 & 255) & 1]:
                del st.pairs[z]
        if cells & self.claimed:
            for c, s in self.claims.items():
                if cells >> c & 1 and v[0] & ~s:
                    at = self.open.setdefault(self.im.place(m, key[0]), {})
                    at[c] = at.get(c, 0) | v[0] & ~s

    # --- the mapper and the PPU

    def register(self, fr, key, st, place, a, v, first=None):
        """A store at an exact address outside of RAM: returns the (mapping, nmi) that follow, or None to stop."""
        m, nmi = key[1], key[2]
        if 0x2000 <= a < 0x4000 and a & 7 == 0:
            if not v[0] & HIGH:
                return m, OFF
            if v[0] & ~HIGH and self.split(fr, v, "sign"):
                return None
            if v[0] & ~HIGH and nmi == OFF and self.cfg.get("nmi") == "known":
                self.take("NMI stays off where the value stored in $2000 is not known to switch it on", place, "taken")
                return m, OFF
            return m, ON
        if a < 0x8000 or self.im.mapper != 1:
            return m, nmi
        if first is not None:
            v = first              # of the two writes of INC and the like only the first counts
        mode, bank, ram = m
        if v[0] & HIGH and v[0] & ~HIGH:
            if self.split(fr, v, "sign"):
                return None
            st.ser = None
            self.stop(place, "a mapper write that may or may not have bit 7 set")
            return (None, None, None), nmi
        if v[0] & HIGH:
            st.ser = (0, 0)
            return (3, bank, ram), nmi
        bit = 0 if not v[0] & ODD else 1 if not v[0] & ~ODD else None
        if bit is None and self.split(fr, v, "value"):
            return None
        if st.ser is None:
            self.stop(place, "a mapper write with the shift register unknown")
            return (None, None, None), nmi
        n, val = st.ser
        val = None if bit is None or val is None else val | bit << n
        if n < 4:
            st.ser = (n + 1, val)
            return m, nmi
        st.ser = (0, 0)
        reg = a >> 13 & 3
        if reg == 0:
            return (None if val is None else 0 if val & 12 < 8 else val >> 2 & 3, bank, ram), nmi
        if reg == 3:
            if val is None:
                self.stop(fr.place, "switches to a bank that is not known")
                return (mode, None, None), nmi
            return (mode, val & 15 & self.im.banks - 1, not val & 16), nmi
        return m, nmi

    def split(self, fr, v, how):
        """From now on follows a routine once for each value, or each sign, of the register that it was
        entered with and that decides here. False if that is done already or can't help."""
        if v[1] not in ENTRY or fr.kind != "call":
            return False
        k = self.splitters.setdefault(fr.place, {})
        r = ENTRY[v[1]]
        if k.get(r) in ("value", how):
            return False
        k[r] = how
        self.again(fr.place)
        return True

    def again(self, place):
        """The calls of a routine have to be done anew, because it is followed in another way now."""
        for f in self.byid:
            if f.place == place and f.kind == "call":
                for i, key in f.callers:
                    self.push(self.byid[i], key)

    # --- calls

    def call(self, fr, key, st, pc, ret, kind="call"):
        """A JSR to pc (or an interrupt): enters the routine and goes on at `ret` with what it returns."""
        m, nmi = key[1], key[2]
        place = self.im.place(m, pc)
        splits = [((), st)]
        for r, how in sorted(self.splitters.get(place, {}).items()) if kind == "call" else ():
            out = []
            for sp, s in splits:
                v = getattr(s, r)
                if how == "value" and count(v[0]) <= MAX_SPLIT:
                    parts = [(b, 1 << b) for b in bits(v[0])]
                else:
                    parts = [("plus", v[0] & ~HIGH), ("minus", v[0] & HIGH)]
                for b, part in parts:
                    t = s.copy()
                    if not part or v[1] and not refine(t, v[1], preimage(v[2], part)):
                        continue
                    setattr(t, r, (part,) + getattr(t, r)[1:])
                    out.append((sp + ((r, b),), t))
            splits = out
        for sp, s in splits:
            if kind == "call":
                f = self.enter(pc, m, nmi, sp, s, order=fr.order + 1)
            else:
                f = self.enter(pc, m, FRESH, sp, s, "nmi", order=fr.order + 1)
            fr.calls[key, f.id] = len(st.stk) + (2 if kind == "call" else 3)
            f.callers.add((fr.id, key))
            if f.mod & ~fr.mod:
                fr.mod |= f.mod
                for c in fr.callers:
                    self.push(self.byid[c[0]], c[1])
            for (m2, nmi2), e in list(f.exits.items()):
                if m2[:2] != m[:2] and kind == "call":
                    p = {place, self.im.place(m, key[0])} & self.cfg.get("same_bank", set())
                    if p:
                        self.take("a routine, or this call of one, comes back with the banks as they were", min(p), "taken")
                        continue
                t = self.back(s, e, f.mod)
                if t is not None:
                    if kind == "nmi":
                        t.c, t.z, t.n, t.v = s.c, s.z, s.n, s.v  # RTI brings them back
                        if nmi2 == FRESH:
                            nmi2 = ON
                    if nmi2 != FRESH:
                        t.age = 0
                    self.flow(fr, (ret, m2, nmi2) + key[3:], t, (f.id, m2, nmi2))

    def back(self, st, e, mod):
        """The caller's state after a routine that ends with e and may write the cells `mod`."""
        t = State()

        def value(v):
            if v[1] in ENTRY:
                c = getattr(st, ENTRY[v[1]])
                s = image(c[0], v[2]) & v[0]
                return (s, c[1], c[2].translate(v[2]) if c[1] else None, None)
            return of(v[0])
        for r in REGS:
            v = value(getattr(e, r))
            if not v[0]:
                return None
            setattr(t, r, v)
        for f in FLAGS:
            g = getattr(e, f)
            if g[1] in ENTRY:
                c = getattr(st, ENTRY[g[1]])
                dom = c[0]
                k = g[0] & ((2 if dom & g[2] else 0) | (1 if dom & ~g[2] else 0))
                if not k:
                    return None
                setattr(t, f, (k, c[1], preimage(c[2], g[2]) if c[1] else 0))
            else:
                setattr(t, f, (g[0], None, 0))
        t.mem = {c: v for c, v in st.mem.items() if not mod >> c & 1}
        for c, v in e.mem.items():
            if mod >> c & 1:
                v = value(v)
                if not v[0]:
                    return None
                if v[0] != ANY or v[1]:
                    t.mem[c] = v
        t.pairs = {z: p for z, p in st.pairs.items() if not (mod >> z & 1 or mod >> (z + 1 & 255) & 1)}
        for z, p in e.pairs.items():
            if z not in t.pairs and (mod >> z & 1 or mod >> (z + 1 & 255) & 1):
                t.pairs[z] = p
        t.stk, t.ser, t.age = st.stk, e.ser, e.age
        return t

    def leave(self, fr, key, st):
        """The routine returns to its caller."""
        e = State()
        for r in REGS + FLAGS:
            v = getattr(st, r)
            if v[1] not in ENTRY:
                v = of(v[0]) if r in REGS else (v[0], None, 0)
            setattr(e, r, v[:3] + (None,) if r in REGS else v)
        e.mem = {}
        for c, v in st.mem.items():
            v = v[:3] + (None,) if v[1] in ENTRY else of(v[0])
            if v[0] != ANY or v[1]:
                e.mem[c] = v
        e.pairs = {}
        for z in self.pointer_cells():
            p = pair(st, z)
            if p is not None and len(p) <= MAX_PAIRS:
                e.pairs[z] = p
        e.stk, e.ser, e.age = (), st.ser, st.age
        k = (key[1], key[2])
        put = fr.ends.setdefault(k, {})
        was = put.get(key)
        put[key] = e

        def changed():
            for c in fr.callers:
                self.push(self.byid[c[0]], c[1])
        self.joined(fr.exits, k, put, was, e, fr.turns, changed)

    def pull(self, fr, key, place):
        """The routine takes a byte that its caller pushed: from now on it is followed from each call."""
        if fr.kind == "call":
            if fr.place not in self.pullers:
                self.pullers.add(fr.place)
                self.again(fr.place)
        else:
            self.stop(place, "a pull below the start of the stack")

    # --- jumps to computed places

    def goto(self, fr, key, st, pc, place, tag=0):
        if self.im.place(key[1], pc) is None:
            self.stop(place, "goes to %s, where no code is known" % self.where(key[1], pc))
        else:
            self.flow(fr, (pc,) + key[1:], st, tag)

    def where(self, m, pc):
        return "%04X%s" % (pc, " in an unknown bank" if pc >= 0x8000 and self.im.rom(m, pc) is None else "")

    def jump(self, fr, key, st, place, lo, hi, add):
        """A jump to the address that two values form, plus `add`. `key` has the stack after it."""
        m, sites = key[1], key[4]
        site = place
        if sites and add == 0:
            site = self.im.place(m, sites[-1] - 2 & 0xFFFF)
            site = place if site is None else site
        said = self.cfg.get("jumps", {}).get(site)
        if said is not None:
            self.take("a jump whose targets the config states", site, "%d targets" % len(said))
            for pc in said:
                self.goto(fr, key, st, pc, place)
            return
        if one(lo[0]) and one(hi[0]):
            pc = low(lo[0]) + (low(hi[0]) << 8) + add & 0xFFFF
            back = add and sites and sites[-1] == pc - 1
            self.goto(fr, key[:4] + (sites[:-1] if back else sites if add else (),), st, pc, place)
            return
        key = key[:4] + ((),)
        if lo[1] is None or lo[1] != hi[1]:
            if count(lo[0]) * count(hi[0]) <= 16:
                for a in bits(lo[0]):
                    for b in bits(hi[0]):
                        self.goto(fr, key, st, a + (b << 8) + add & 0xFFFF, place, (a, b))
            else:
                self.stop(site, "a computed jump whose targets are not known")
            return
        dom = preimage(lo[2], lo[0]) & preimage(hi[2], hi[0])
        rows = {}
        for i in bits(dom):
            at = (lo[3][0] + lo[3][1][i], hi[3][0] + hi[3][1][i]) if lo[3] and hi[3] else (i, i)
            rows.setdefault(at, [lo[2][i] + (hi[2][i] << 8) + add & 0xFFFF, 0])[1] |= 1 << i
        n, status = self.length(m, site, rows, bool(lo[3] and hi[3]))
        self.rows[m, site] = rows, bool(lo[3] and hi[3]), n
        order = sorted(rows)
        self.tables[site] = (n, status, tuple(rows[at][0] for at in order[:n]), order[0][0] if lo[3] else None)
        for at in order[:n]:
            pc, seeds = rows[at]
            t = st.copy()
            if refine(t, lo[1], seeds):
                self.goto(fr, key, t, pc, place, at)

    def length(self, m, site, rows, known):
        """How many entries of a jump table to follow, and how that is known."""
        order = sorted(rows)
        said = self.cfg.get("tables", {}).get(site)
        if said is not None:
            return min(said, len(order)), "stated"
        n, floor = 0, 0x10000
        start = order[0][0]
        split = known and order[0][1] - order[0][0] > 1
        for at in order:
            pc = rows[at][0]
            if known:
                here = [self.im.place(m, a & 0xFFFF) for a in at]
                if max(at) >= floor and not split or split and at[0] >= order[0][1] > start or any(p in self.old_code for p in here):
                    break
            if self.im.place(m, pc) is None or self.im.decode(m, pc) is None:
                break
            if start < pc < floor:
                floor = pc
            n += 1
        if n == len(order) and n < 128:
            return n, "index"
        self.take("the length of a jump table by the rule that code ends it", site, "%d entries" % n)
        return n, "rule"

    # --- one instruction

    def step(self, fr, key):
        self.now = key
        pc, m, nmi, depth, sites, _ = key
        old = fr.states[key]
        place = self.im.place(m, pc)
        ins = self.im.decode(m, pc)
        if ins is None:
            self.stop(place, "not one of the official opcodes" if self.im.byte(m, pc) is not None
                      else "goes on at %s, where no code is known" % self.where(m, pc))
            return
        if place not in self.code:
            self.code[place] = (pc, ins)
        name, mode, x, n, op = ins
        st = old.copy()
        if nmi == FRESH:
            st.age += 1
            if st.age > FRESH_LIMIT:
                self.flow(fr, (pc, m, ON, depth, sites), old)
                return
        if nmi == ON:
            self.interrupt(fr, key, old)
        nxt = pc + n & 0xFFFF
        self.simple(fr, key, st, place, ins, nxt)

    def interrupt(self, fr, key, st):
        m = key[1]
        v = self.vector(m, 0xFFFA)
        if v is None or self.im.place(m, v) is None:
            self.stop(None, "the NMI vector with mapping %s leads to no code" % (m,))
            return
        self.call(fr, key, st, v, key[0], "nmi")

    def reg(self, st, pc, r):
        """A register that is about to be used: gets a seed if it varies and has none."""
        v = getattr(st, r)
        if v[1] is None and not one(v[0]):
            seed = (pc, r)
            drop_seed(st, seed)
            v = (v[0], seed, SAME, None)
            setattr(st, r, v)
        return v

    def simple(self, fr, key, st, place, ins, nxt):
        name, mode, x, n, op = ins
        pc, m, nmi, depth, sites, _ = key
        go = (nxt, m, nmi, depth, sites)
        if name in BRANCH:
            f, want = BRANCH[name]
            for w in (0, 1):
                g = getattr(st, f)
                if not g[0] >> w & 1:
                    continue
                t = st.copy()
                setattr(t, f, (1 << w, g[1], g[2]))
                if g[1] and not refine(t, g[1], g[2] if w else ANY & ~g[2]):
                    continue
                self.flow(fr, ((x if w == want else nxt),) + go[1:], t, w)
            return
        if name in LOAD or name in ("ADC", "SBC", "AND", "ORA", "EOR", "CMP", "CPX", "CPY", "BIT"):
            self.alu(fr, key, st, ins)
        elif name in STORES or name in MODIFY and mode != "acc":
            go = self.store(fr, key, st, place, ins, nxt)
            if go is None:
                return
        elif name in MOVE:
            v = self.reg(st, pc, MOVE[name][0])
            setattr(st, MOVE[name][1], v)
            self.nz(st, v)
        elif name in COUNT:
            r, t = COUNT[name]
            v = apply(self.reg(st, pc, r), t)
            setattr(st, r, v)
            self.nz(st, v)
        elif name in MODIFY:
            st.a = self.modify(st, name, self.reg(st, pc, "a"))
        elif name in ("CLC", "SEC", "CLV"):
            setattr(st, "v" if name == "CLV" else "c", fixed(name == "SEC"))
        elif name in ("PHA", "PHP"):
            v = self.reg(st, pc, "a") if name == "PHA" else (ANY, "P", SAME, (st.c[0], st.z[0], st.n[0], st.v[0]))
            self.pushed(fr, place, depth, ins)
            if depth > 60:
                self.stop(place, "a push in a loop: the depth of the stack is not known")
                return
            st.stk += (v,)
            go = go[:3] + (depth + 1, sites)
        elif name in ("PLA", "PLP"):
            if not depth:
                self.pull(fr, key, place)
                return
            v, st.stk = st.stk[-1], st.stk[:-1]
            go = go[:3] + (depth - 1, sites)
            if name == "PLA":
                st.a = v if v[1] != "P" else UNKNOWN
                self.nz(st, self.reg(st, pc, "a"))
            elif v[1] == "P" and v[3]:
                for f, k in zip(FLAGS, v[3]):
                    setattr(st, f, (k, None, 0))
            else:
                st.c = st.z = st.n = st.v = EITHER
                if v[1] != "P":
                    self.irq.add(place)
        elif name == "TSX":
            st.x = UNKNOWN
            self.nz(st, self.reg(st, pc, "x"))
        elif name == "TXS":
            if fr.kind == "call" or not one(st.x[0]):
                self.take("TXS keeps the return addresses in place", place, "taken")
            else:
                st.stk = ()
                go = go[:3] + (0, ())
        elif name in ("JSR", "JMP", "RTS", "RTI", "BRK"):
            self.control(fr, key, st, place, ins, nxt)
            return
        elif name == "CLI":
            self.irq.add(place)
        self.flow(fr, go, st)

    def pushed(self, fr, place, depth, ins):
        old = self.pushes.get(place)
        self.pushes[place] = (ins, max(depth, old[1]) if old else depth)

    def nz(self, st, v):
        st.z = flag(v, 1)
        st.n = flag(v, HIGH)

    def modify(self, st, name, v):
        """The result of a shift, INC or DEC; sets the flags."""
        if name in ("INC", "DEC"):
            r = apply(v, INC if name == "INC" else DEC)
        elif name in ("ASL", "LSR"):
            r = apply(v, ASL if name == "ASL" else LSR)
            st.c = flag(v, HIGH if name == "ASL" else ODD)
        else:
            r, st.c = binary(name.lower(), v, const(0), st.c)
        self.nz(st, r)
        return r

    def operand(self, fr, key, st, mode, x):
        """The value that an instruction reads."""
        pc = key[0]
        if mode == "imm":
            return const(x)
        if mode in ("zp", "abs"):
            b = self.im.byte(key[1], x)
            if b is not None:
                return const(b)
            c = self.tracked(key[1], x)
            return UNKNOWN if c is None else self.cell(fr, key, st, c)
        if mode in ("zpx", "zpy", "abx", "aby"):
            return self.indexed(fr, key, st, x, self.reg(st, pc, mode[2]), mode[0] == "z")
        if mode == "izy":
            y = self.reg(st, pc, "y")
            p = self.pointer(st, x)
            if isinstance(p, frozenset) and len(p) == 1:
                return self.indexed(fr, key, st, next(iter(p)), y, False)
            mask, wild = self.through(p, y[0])
            return UNKNOWN if wild else of(self.content(key[1], st, mask))
        return UNKNOWN

    def alu(self, fr, key, st, ins):
        name, mode, x = ins[:3]
        pc = key[0]
        if name in LOAD:
            r = LOAD[name]
            v = self.operand(fr, key, st, mode, x)
            if v[1] is None and not one(v[0]):
                setattr(st, r, v)
                v = self.reg(st, pc, r)
            setattr(st, r, v)
            self.nz(st, v)
            return
        a = self.reg(st, pc, {"CPX": "x", "CPY": "y"}.get(name, "a"))
        v = self.operand(fr, key, st, mode, x)
        a = getattr(st, {"CPX": "x", "CPY": "y"}.get(name, "a"))
        if name in ("CMP", "CPX", "CPY"):
            r, st.c = binary("cmp", a, v)
            self.nz(st, r)
        elif name == "BIT":
            self.nz(st, binary("and", a, v)[0])
            st.n = flag(v, HIGH)
            st.v = flag(v, sum(1 << i for i in range(256) if i & 64))
        else:
            if name == "SBC":
                v = apply(v, bytes(255 - i for i in range(256)))
            r, c = binary({"ADC": "add", "SBC": "add"}.get(name, name.lower()), a, v, st.c)
            if name in ("ADC", "SBC"):
                st.c, st.v = c, EITHER
            st.a = r
            self.nz(st, self.reg(st, pc, "a"))

    def store(self, fr, key, st, place, ins, nxt):
        name, mode, x = ins[:3]
        pc, m, nmi, depth, sites, _ = key
        wild, index = False, 1
        if mode in ("zp", "abs"):
            mask = 1 << x
        elif mode in ("zpx", "zpy", "abx", "aby"):
            index = self.reg(st, pc, mode[2])[0]
            if mode[0] == "z":
                t = index << x
                mask = t & ANY | t >> 256
            else:
                t = index << x
                mask = (t | t >> 65536) & SPACE
        else:
            i = self.reg(st, pc, "y" if mode == "izy" else "x")[0]
            index = i
            if mode == "izy":
                p = self.pointer(st, x)
                mask, wild = self.through(p, i)
            else:
                mask = 0
                p = frozenset()
                for v in bits(i):
                    q = self.pointer(st, x + v & 255)
                    k, w = self.through(q, 1)
                    mask |= k
                    wild = wild or w
                    p = p | q if isinstance(q, frozenset) and p is not None else None
        rec = self.stores.get(place)
        if rec is None:
            rec = self.stores[place] = Store(ins)
        rec.mask |= mask
        rec.index |= index
        if wild and any(self.loops[k] == 2 for k in self.loop_of.get(place, ())):
            self.coarser(fr, place)     # no use in keeping the pointers apart
            return None
        rec.wild = rec.wild or wild
        rec.pcs.add(pc)
        rec.maps.add(m)
        if mode in ("izy", "izx") and rec.pointers is not None:
            if isinstance(p, frozenset) and len(p) + len(rec.pointers) <= MAX_PAIRS:
                rec.pointers |= p
            else:
                rec.pointers = None
        first = None
        if name in HELD:
            v = self.reg(st, pc, HELD[name])
        else:
            if one(mask):
                first = self.operand(fr, key, st, "abs", low(mask))
            else:
                first = of(ANY if wild else self.content(m, st, mask))
                if not one(first[0]):
                    drop_seed(st, (pc, "r"))
                    first = (first[0], (pc, "r"), SAME, None)
            v = self.modify(st, name, first)
        self.write(fr, key, st, ins, mask, v, wild)
        after = (m, nmi)
        if one(mask):
            a = low(mask)
            if a >= 0x2000 and (a < 0x4000 or a >= 0x8000):
                after = self.register(fr, key, st, place, a, v, first)
                if after is None:
                    return None
        else:
            if mask & CTRL and v[0] & HIGH and nmi != ON:
                if wild or self.cfg.get("nmi") == "known":
                    self.take("a store that may reach $2000 does not switch NMI on", place, "taken")
                else:
                    after = (m, ON)
            if mask & ROMSPACE and self.im.mapper == 1:
                self.take("a store that may reach the mapper does not switch the bank", place, "taken")
        if after[1] != nmi:
            st.age = 0
        return (nxt,) + after + (depth, sites)

    def control(self, fr, key, st, place, ins, nxt):
        name, mode, x = ins[:3]
        pc, m, nmi, depth, sites, _ = key
        if name == "BRK":
            self.stop(place, "BRK")
        elif name == "JSR":
            self.pushed(fr, place, depth, ins)
            to = self.im.place(m, x)
            ret = pc + 2 & 0xFFFF
            if to is None:
                self.stop(place, "calls %s, where no code is known" % self.where(m, x))
            elif to in self.pullers:
                if len(sites) > 6 or depth > 60:
                    self.stop(place, "calls that take their return address are nested too deeply")
                    return
                st.stk += (const(ret >> 8), const(ret & 255))
                self.flow(fr, (x, m, nmi, depth + 2, sites + (ret,)), st)
            else:
                self.call(fr, key, st, x, nxt)
        elif name == "JMP" and mode == "abs":
            self.goto(fr, (x,) + key[1:], st, x, place)
        elif name == "JMP":
            y = x & 0xFF00 | x + 1 & 0xFF
            lo = self.operand(fr, key, st, "abs", x)
            hi = self.operand(fr, key, st, "abs", y)
            lo = st.mem.get(x, lo) if x < 0x800 else lo
            self.jump(fr, key, st, place, lo, hi, 0)
        elif name == "RTS":
            if depth == 0:
                if fr.kind == "call":
                    self.leave(fr, key, st)
                else:
                    self.stop(place, "RTS below the start of the stack")
            elif depth == 1:
                self.pull(fr, key, place)
            else:
                lo, hi = st.stk[-1], st.stk[-2]
                st.stk = st.stk[:-2]
                self.jump(fr, (pc, m, nmi, depth - 2, sites), st, place, lo, hi, 1)
        else:  # RTI
            if depth == 0 and fr.kind == "nmi":
                self.leave(fr, key, st)
            elif depth >= 3:
                lo, hi = st.stk[-2], st.stk[-3]
                st.stk = st.stk[:-3]
                st.c = st.z = st.n = st.v = EITHER
                self.jump(fr, (pc, m, nmi, depth - 3, sites), st, place, lo, hi, 0)
            else:
                self.stop(place, "RTI with something else on the stack")


def settle(image, config, plain=True, log=None):
    """Runs the analysis until the ends of the jump tables agree with the code that was found, and nothing was
    learnt about how to follow a routine that the round did not know from its start."""
    code, old = frozenset(), None
    for i in range(12):
        an = Analysis(image, config, plain, code, old).run()
        an.old_code = now = frozenset(q for p, (_, ins) in an.code.items() for q in range(p, p + ins[3]))
        if log:
            log("round %d: %d steps, %d instructions, %d stores, %d routines" % (i + 1, an.steps, len(an.code), len(an.stores), len(an.frames)))
        an.forget()
        same = old is not None and old[:2] == an.learnt()[:2]
        if same and all(an.length(m, site, rows, known)[0] == n for (m, site), (rows, known, n) in an.rows.items()):
            return an
        code, old = now, an.learnt()
        del an
    raise RuntimeError("the ends of the jump tables do not settle")
