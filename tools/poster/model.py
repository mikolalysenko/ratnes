"""The CPU model as the poster prints it.

Every formula here is a string in a small language (Python's grammar). `mathml` typesets it and
`ev`/`run` evaluate it, so the thing `verify.py` compares with the Lean files is the printed thing.

    x % 256     x with a bar            a @ b       (a + b) mod 65536      u(h, l)   h:l
    p.C         flag C of p             p.set(C=c)  p[C := c]              m[a, k]   m_k[a]
    sg(b)       signed byte             out(n)      n not in [-128, 127]   S(k), s_(k)  stack
    load(z, w, C=c)    z <= w [C := c]  (z becomes w; C, then Z and N of w, go into p)
"""
import ast
import functools

FLAG = dict(C=1, Z=2, I=4, D=8, B=16, U=32, V=64, N=128)

# ---------------------------------------------------------------- operations: (Lean tag, name, body)
READ = [(1, "ORA", "load(a, a | v)"), (2, "AND", "load(a, a & v)"), (3, "EOR", "load(a, a ^ v)"),
        (4, "ADC", "ADD(v, p.C)"), (5, "SBC", "SUB(v, p.C)"),
        (6, "CMP", "CMPR(a, v)"), (7, "CPX", "CMPR(x, v)"), (8, "CPY", "CMPR(y, v)"),
        (9, "BIT", "p = p.set(Z=(a & v) == 0, V=v.V, N=v.N)"),
        (10, "LDA", "load(a, v)"), (11, "LDX", "load(x, v)"), (12, "LDY", "load(y, v)"), (13, "LAX", "load(a, v); x = v")]
STORE = [(33, "STA", "a"), (34, "STX", "x"), (35, "STY", "y"), (36, "SAX", "a & x")]
RMW = [(21, "ASL", "load(v1, 2 * v % 256, C=v >= 128)"), (22, "ROL", "load(v1, (2 * v + p.C) % 256, C=v >= 128)"),
       (23, "LSR", "load(v1, v // 2, C=v % 2 == 1)"), (24, "ROR", "load(v1, v // 2 + 128 * p.C, C=v % 2 == 1)"),
       (25, "DEC", "load(v1, (v - 1) % 256)"), (26, "INC", "load(v1, (v + 1) % 256)"),
       (27, "SLO", "v1 = 2 * v % 256; load(a, a | v1, C=v >= 128)"),
       (28, "RLA", "v1 = (2 * v + p.C) % 256; load(a, a & v1, C=v >= 128)"),
       (29, "SRE", "v1 = v // 2; load(a, a ^ v1, C=v % 2 == 1)"),
       (30, "RRA", "v1 = v // 2 + 128 * p.C; ADD(v1, v % 2 == 1)"),
       (31, "DCP", "v1 = (v - 1) % 256; CMPR(a, v1)"), (32, "ISC", "v1 = (v + 1) % 256; SUB(v1, p.C)")]
IMP = [(0, "NOP", ""), (41, "DEX", "load(x, (x - 1) % 256)"), (42, "DEY", "load(y, (y - 1) % 256)"),
       (43, "INX", "load(x, (x + 1) % 256)"), (44, "INY", "load(y, (y + 1) % 256)"),
       (45, "TAX", "load(x, a)"), (46, "TAY", "load(y, a)"), (47, "TSX", "load(x, s)"), (48, "TXA", "load(a, x)"),
       (49, "TXS", "s = x"), (50, "TYA", "load(a, y)"),
       (51, "CLC", "p = p.set(C=0)"), (52, "CLD", "p = p.set(D=0)"), (53, "CLI", "p = p.set(I=0)"), (54, "CLV", "p = p.set(V=0)"),
       (55, "SEC", "p = p.set(C=1)"), (56, "SED", "p = p.set(D=1)"), (57, "SEI", "p = p.set(I=1)")]
BRANCH = [(62, "BPL", "not p.N"), (63, "BMI", "p.N"), (64, "BVC", "not p.V"), (65, "BVS", "p.V"),
          (66, "BCC", "not p.C"), (67, "BCS", "p.C"), (68, "BNE", "not p.Z"), (69, "BEQ", "p.Z")]
CONTROL = [(58, "PHA"), (59, "PHP"), (60, "PLA"), (61, "PLP"), (70, "BRK"), (71, "JMP"), (72, "JSR"), (73, "RTS"), (74, "RTI")]
MACRO = {"ADD": (("w", "c"), "load(a, (a + w + c) % 256, C=a + w + c >= 256, V=out(sg(a) + sg(w) + c))"),
         "SUB": (("w", "c"), "load(a, (a - w - (1 - c)) % 256, C=w + (1 - c) <= a, V=out(sg(a) - sg(w) - (1 - c)))"),
         "CMPR": (("z", "w"), "load(_, (z - w) % 256, C=w <= z)")}
# The rest, for the 53 opcodes that the Lean files leave out. k is a constant of the chip.
READ_X = [(14, "LAS", "load(a, s & v); x = a; s = a"), (15, "ANC", "load(a, a & v, C=a & v >= 128)".replace("a & v >=", "(a & v) >=")),
          (16, "ALR", "load(a, (a & v) // 2, C=(a & v) % 2 == 1)"),
          (17, "ARR", "w = (a & v) // 2 + 128 * p.C; load(a, w, C=bit(w, 6), V=bit(w, 6) ^ bit(w, 5))"),
          (18, "ANE", "load(a, (a | k) & x & v)"), (19, "LXA", "load(a, (a | k) & v); x = a"),
          (20, "SBX", "load(x, ((a & x) - v) % 256, C=v <= (a & x))")]
STORE_X = [(37, "SHA", "a & x"), (38, "SHY", "y"), (39, "SHX", "x"), (40, "TAS", "a & x")]
TAS = "s = a & x"  # when it computes the byte
UNOFFICIAL = {"LAX", "SAX", "SLO", "RLA", "SRE", "RRA", "DCP", "ISC"}

# ---------------------------------------------------------------- one instruction at a time
# label, Lean mode, tag, definitions, bus accesses before the operand, address, its access number, bytes
B1, B2 = "m[pc @ 1, 1]", "m[pc @ 2, 2]"
MEMORY = [
    ("zp", "MZp", 2, "", "rd(pc), rd(pc @ 1)", "b1 % 256", "2", 2),
    ("zx", "MZpx", 5, "", "rd(pc), rd(pc @ 1), rd(b1 % 256)", "(b1 + x) % 256", "3", 2),
    ("zy", "MZpy", 8, "", "rd(pc), rd(pc @ 1), rd(b1 % 256)", "(b1 + y) % 256", "3", 2),
    ("abs", "MAbs", 10, "", "rd(pc), rd(pc @ 1), rd(pc @ 2)", "u(b2, b1)", "3", 3),
    ("ax", "MAbx", 13, "g = u(b2, b1); i = x", "rd(pc), rd(pc @ 1), rd(pc @ 2), rd(j) ** K", "g @ (i % 256)", "3 + K", 3),
    ("ay", "MAby", 16, "g = u(b2, b1); i = y", "rd(pc), rd(pc @ 1), rd(pc @ 2), rd(j) ** K", "g @ (i % 256)", "3 + K", 3),
    ("ix", "MIzx", 19, "ptr = (b1 + x) % 256", "rd(pc), rd(pc @ 1), rd(b1), rd(ptr), rd((ptr + 1) % 256)", "u(m[(ptr + 1) % 256, 4], m[ptr, 3])", "5", 2),
    ("iy", "MIzy", 22, "g = u(m[(b1 + 1) % 256, 3], m[b1 % 256, 2]); i = y", "rd(pc), rd(pc @ 1), rd(b1), rd((b1 + 1) % 256), rd(j) ** K", "g @ (i % 256)", "4 + K", 2),
]
CROSS = dict(j="u(hi(g), (lo(g) + i) % 256)", X="g % 256 + i % 256 >= 256", K="store or rmw or X")
# label, Lean mode, tag, definitions, trace, state change
OTHER = [
    ("imp", "MImp", 0, "", "rd(pc), rd(pc @ 1)", "pc = pc @ 1; APPLY_I"),
    ("acc", "MAcc", 0, "", "rd(pc), rd(pc @ 1)", "pc = pc @ 1; APPLY_I"),
    ("#", "MImm", 1, "", "rd(pc), rd(pc @ 1)", "pc = pc @ 2; APPLY_R"),
    ("rel", "MRel", 25, "n = pc @ 2; T = n @ sg(b1 % 256)", "rd(pc), rd(pc @ 1), rd(n) ** beta, rd(u(hi(n), lo(T))) ** (beta and hi(T) != hi(n))", "pc = T if beta else n"),
    ("jmp", "MJmpAbs", 26, "", "rd(pc), rd(pc @ 1), rd(pc @ 2)", "pc = u(b2, b1)"),
    ("ind", "MJmpInd", 27, "e = u(b2, b1); j = u(b2, (b1 + 1) % 256)", "rd(pc), rd(pc @ 1), rd(pc @ 2), rd(e), rd(j)", "pc = u(m[j, 4], m[e, 3])"),
    ("jsr", "MJsr", 28, "n = pc @ 2", "rd(pc), rd(pc @ 1), rd(S(0)), wr(S(0), hi(n)), wr(S(-1), lo(n)), rd(n)", "m[S(0)] = hi(n); m[S(-1)] = lo(n); s = s_(-2); pc = u(m[n, 5], b1)"),
    ("rts", "MRts", 29, "n = u(m[S(2), 4], m[S(1), 3])", "rd(pc), rd(pc @ 1), rd(S(0)), rd(S(1)), rd(S(2)), rd(n)", "s = s_(2); pc = n @ 1"),
    ("rti", "MRti", 30, "n = u(m[S(3), 5], m[S(2), 4])", "rd(pc), rd(pc @ 1), rd(S(0)), rd(S(1)), rd(S(2)), rd(S(3))", "p = norm(m[S(1), 3]); s = s_(3); pc = n"),
    ("push", "MPush", 31, "v = p.set(U=1, B=1) if PHP else a", "rd(pc), rd(pc @ 1), wr(S(0), v)", "m[S(0)] = v; s = s_(-1); pc = pc @ 1"),
    ("pull", "MPull", 32, "v = m[S(1), 3]", "rd(pc), rd(pc @ 1), rd(S(0)), rd(S(1))", "s = s_(1); pc = pc @ 1\nif PLP: p = norm(v)\nelse: load(a, v)"),
    ("brk", "MBrk", 33, "n = pc @ 2; w = p.set(U=1, B=1)", "rd(pc), rd(pc @ 1), wr(S(0), hi(n)), wr(S(-1), lo(n)), wr(S(-2), w), rd(0xFFFE), rd(0xFFFF)",
     "m[S(0)] = hi(n); m[S(-1)] = lo(n); m[S(-2)] = w; s = s_(-3); p = p.set(I=1); pc = u(m[0xFFFF, 6], m[0xFFFE, 5])"),
]
INTERRUPT = [
    ("NMI, IRQ", None, None, "w = p.set(U=1, B=0)", "rd(pc), rd(pc), wr(S(0), hi(pc)), wr(S(-1), lo(pc)), wr(S(-2), w), rd(V), rd(V + 1)",
     "m[S(0)] = hi(pc); m[S(-1)] = lo(pc); m[S(-2)] = w; s = s_(-3); p = p.set(I=1); pc = u(m[V + 1, 6], m[V, 5])"),
    ("reset", None, None, "", "rd(pc), rd(pc), rd(S(0)), rd(S(-1)), rd(S(-2)), rd(V), rd(V + 1)", "s = s_(-3); p = p.set(I=1); pc = u(m[V + 1, 6], m[V, 5])"),
]

# ---------------------------------------------------------------- one cycle at a time
# A step is (what the pins do, what the clock does); `fin` ends the instruction. e is l in the zero
# page modes and h:l elsewhere. A memory mode first finds its address, then does ACCESS.
_ix = "X = l + i >= 256; l = (l + i) % 256; h = d"
_fix = "if X: h = (h + 1) % 256"
ADDRESS = {
    "zp": ((2, 3, 4), [("rd(pc)", "l = d; pc = pc @ 1")]),
    "zx, zy": (((5, 8), (6, 9), 7), [("rd(pc)", "l = d; pc = pc @ 1"), ("rd(e)", "l = (l + i) % 256")]),
    "abs": ((10, 11, 12), [("rd(pc)", "l = d; pc = pc @ 1"), ("rd(pc)", "h = d; pc = pc @ 1")]),
    "ax, ay": (((13, 16), (14, 17), (15, 18)), [("rd(pc)", "l = d; pc = pc @ 1"), ("rd(pc)", _ix + "; pc = pc @ 1"), ("rd(e)", _fix)]),
    "ix": ((19, 20, 21), [("rd(pc)", "ptr = d; pc = pc @ 1"), ("rd(ptr)", "ptr = (ptr + x) % 256"), ("rd(ptr)", "l = d"), ("rd((ptr + 1) % 256)", "h = d")]),
    "iy": ((22, 23, 24), [("rd(pc)", "ptr = d; pc = pc @ 1"), ("rd(ptr)", "l = d"), ("rd((ptr + 1) % 256)", _ix), ("rd(e)", _fix)]),
}
ACCESS = {"read": [("rd(e)", "APPLY_Rd; fin")], "store": [("wr(e, APPLY_W)", "fin")], "rmw": [("rd(e)", "q = d"), ("wr(e, q)", "APPLY_M"), ("wr(e, q)", "fin")]}
# where the high byte may need correcting, that step does more for reads and stores, and a store then writes q
FIX_READ, FIX_STORE = "\nelse: APPLY_Rd; fin", "q = APPLY_W\n"
FIX_SH = "q = APPLY_W & (h + 1) % 256\nif X: h = q"  # SHA, SHY, SHX and TAS, unless the chip was held on that read
OTHER_PINS = "wr(e, q)"  # at any step not in the chain; the clock then does what it does last


def chains(f, k):
    """The whole chain of family f for class k."""
    steps, end = list(ADDRESS[f][1]), list(ACCESS[k])
    if steps[-1][1] == _fix and k == "read":
        steps[-1] = (steps[-1][0], _fix + FIX_READ)
    if steps[-1][1] == _fix and k == "store":
        steps[-1], end = (steps[-1][0], FIX_STORE + _fix), [("wr(e, q)", "fin")]
    return steps + end


_lo, _hi = "l = d; pc = pc @ 1", "h = d; pc = pc @ 1"
_up = "s = s_(1)"
SPECIAL = {
    "imp, acc": (0, [("*", "rd(pc)")], [("*", "APPLY_I; fin")]),
    "#": (1, [("*", "rd(pc)")], [("*", "pc = pc @ 1; APPLY_Rd; fin")]),
    "rel": (25, [("*", "rd(pc)")], [(1, "pc = pc @ 1\nif beta: q = d\nelse: fin"),
                                   (2, "T = pc @ sg(q % 256); h = hi(T); pc = u(hi(pc), lo(T))\nif h == hi(pc): fin"), ("*", "pc = u(h, lo(pc)); fin")]),
    "jmp": (26, [("*", "rd(pc)")], [(1, _lo), ("*", "pc = u(d, l); fin")]),
    "ind": (27, [("0..2", "rd(pc)"), ("*", "rd(e)")], [(1, _lo), (2, _hi), (3, "q = d; l = (l + 1) % 256"), ("*", "pc = u(d, q); fin")]),
    "jsr": (28, [(1, "rd(pc)"), (2, "rd(S(0))"), (3, "wr(S(0), hi(pc))"), ("*", "wr(S(0), lo(pc))"), (5, "rd(pc)")],
            [(1, _lo), (2, ""), (3, "s = s_(-1)"), (4, "s = s_(-1)"), ("*", "pc = u(d, l); fin")]),
    "rts": (29, [(1, "rd(pc)"), ("*", "rd(S(0))"), (5, "rd(pc)")], [(1, ""), (2, _up), (3, "l = d; " + _up), (4, "pc = u(d, l)"), ("*", "pc = pc @ 1; fin")]),
    "rti": (30, [(1, "rd(pc)"), ("*", "rd(S(0))")], [(1, ""), (2, _up), (3, "p = norm(d); " + _up), (4, "l = d; " + _up), ("*", "pc = u(d, l); fin")]),
    "push": (31, [(1, "rd(pc)"), ("*", "wr(S(0), q)")], [(1, "q = p.set(U=1, B=1) if PHP else a"), ("*", "s = s_(-1); fin")]),
    "pull": (32, [(1, "rd(pc)"), ("*", "rd(S(0))")], [(1, ""), (2, _up), ("*", "if PLP: p = norm(d)\nelse: load(a, d)\nfin")]),
}
_w = "p.set(U=1, B=isbrk)"
INT = ([(0, "rd(pc)"), (1, "rd(pc)"), (2, "wr(S(0), hi(pc))"), (3, "wr(S(0), lo(pc))"), (4, f"wr(S(0), {_w})"), (5, "rd(V)"), ("*", "rd(V @ 1)")],
       [(0, ""), (1, "if isbrk: pc = pc @ 1"), (2, "s = s_(-1)"), (3, "s = s_(-1)"), (4, "s = s_(-1)"), (5, "l = d; p = p.set(I=1)"), ("*", "pc = u(d, l); fin")])
JAM_UP = "if t < 5: t = t + 1"
JAM = [(1, "rd(pc)"), (3, "rd(0xFFFE)"), (4, "rd(0xFFFE)"), ("*", "rd(0xFFFF)")]

# ---------------------------------------------------------------- interrupt lines
SAMPLE = "pend = nmi and not prev or pend; prev = nmi; line = irq"
POLL = "gonmi = pend; goirq = line and not p.I"
POLL_OR = "gonmi = pend or gonmi; goirq = line and not p.I or goirq"
# finish_decision_spec: when, what else changes, next phase, int_kind, vec_nmi
FINISH = [("gonmi", "pend = 0; gonmi = 0; goirq = 0", "PhInterrupt", "IKNmi", True), ("goirq", "gonmi = 0; goirq = 0", "PhInterrupt", "IKIrq", False),
          (None, "gonmi = 0; goirq = 0", "PhFetch", None, None)]
HIJACK = "notreset and pend"
RDY = "not (reset and not rprev) and not rdy and not write"
RELPOLL = "t == 1 or taken and crossed and t == 3"

# One whole cycle of the chip with its lines is, in this order: EDGE, or else held if RDY, or else POLL and
# the arrow of "One cycle"; then SAMPLE and LAST; then HIJACK after arrow 3 of an interrupt.
EDGE, EDGE_DO = "reset and not rprev", "ph = INTERRUPT; ik = RESET; vec = 0; t = 0; gonmi = 0; goirq = 0"
LAST = "rprev = reset"
HIJACK_DO = "vec = 1; pend = 0"
INT_END = "gonmi = 0; goirq = 0; ph = FETCH"
POWER = "p = 36; ph = INTERRUPT; ik = RESET"  # and everything else 0

SETS = {"is_official_store": {33, 34, 35}, "is_official_rmw": set(range(21, 27)), "is_official_imp": {0, *range(21, 25), *range(41, 58)},
        "is_official_branch": set(range(62, 70)), "is_official_read": set(range(13)),
        "is_read_mode": {1, 2, 5, 8, 10, 13, 16, 19, 22}, "is_store_mode": {3, 6, 9, 11, 14, 17, 20, 23}, "is_rmw_mode": {4, 7, 12, 15, 18, 21, 24},
        "is_unoff_read_op": {13}, "is_unoff_store_op": {36}, "is_unoff_rmw_op": set(range(27, 33)),
        "is_unoff_read_mode": {2, 8, 10, 16, 19, 22}, "is_unoff_store_mode": {3, 9, 11, 20}, "is_unoff_rmw_mode": {4, 7, 12, 15, 18, 21, 24}}


# ================================================================ meaning
def flag(p, f):
    return p // FLAG[f] % 2 == 1


def put(p, f, on):
    return p | FLAG[f] if on else p & (255 - FLAG[f])


def nz(p, w):
    return put(put(p, "Z", w % 256 == 0), "N", w % 256 >= 128)


FIELD = dict(X=(0, 5), Y=(5, 5), N0=(10, 1), N1=(11, 1), N=(10, 2), y=(12, 3))  # of the scroll registers: first bit, width


def field(v, f):
    return v >> FIELD[f][0] & (1 << FIELD[f][1]) - 1


class M:
    """Memory, or a list of read results `rd` where m_k[a] is rd k."""
    def __init__(self, f=None, rd=None):
        self.f, self.rd, self.wr = f, rd, {}

    def get(self, a, k=None):
        return self.rd(k) if self.rd else self.wr.get(a, None) if a in self.wr else self.f(a)

    def put(self, a, v):
        self.wr[a] = v % 256


FN = {"u": lambda h, l: l % 256 + 256 * (h % 256), "hi": lambda a: a // 256 % 256, "lo": lambda a: a % 256,
      "sg": lambda b: b if b < 128 else b - 256, "out": lambda n: n < -128 or n > 127, "rd": lambda a: ("Read", a), "wr": lambda a, v: ("Write", a, v),
      "norm": lambda p: put(put(p, "U", 1), "B", 0),
      "bit": lambda n, k: n >> k & 1, "max": max, "abs": abs, "count": lambda f, n: sum(map(f, range(n)))}


@functools.lru_cache(None)
def expr(s):
    return ast.parse(s, mode="eval").body


@functools.lru_cache(None)
def body_(s):
    return ast.parse(s).body


def ev(n, E):
    if isinstance(n, str):
        n = expr(n)
    r = lambda k: ev(k, E)
    t = type(n)
    if t is ast.Constant:
        return n.value
    if t is ast.Name:
        v = E[n.id]
        return v(E) if callable(v) else v
    if t is ast.BinOp:
        a, b = r(n.left), r(n.right)
        if type(n.op) is ast.Pow and type(n.left) is ast.Constant:
            return a ** b
        return {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.Mult: lambda: a * b, ast.Mod: lambda: a % b, ast.FloorDiv: lambda: a // b, ast.MatMult: lambda: (a + b) % 65536,
                ast.BitOr: lambda: a | b, ast.BitAnd: lambda: a & b, ast.BitXor: lambda: a ^ b, ast.Pow: lambda: [a] if b else []}[type(n.op)]()
    if t is ast.UnaryOp:
        return not r(n.operand) if type(n.op) is ast.Not else -r(n.operand)
    if t is ast.BoolOp:
        vs = [r(v) for v in n.values]
        return all(vs) if type(n.op) is ast.And else any(vs)
    if t is ast.Compare:
        vs = [r(n.left), *map(r, n.comparators)]
        return all({ast.Eq: lambda: a == b, ast.NotEq: lambda: a != b, ast.Lt: lambda: a < b, ast.LtE: lambda: a <= b, ast.Gt: lambda: a > b, ast.GtE: lambda: a >= b}[type(o)]()
                   for a, b, o in zip(vs, vs[1:], n.ops))
    if t is ast.IfExp:
        return r(n.body) if r(n.test) else r(n.orelse)
    if t is ast.Attribute:
        return field(r(n.value), n.attr) if n.value.id in ("vv", "tt") else flag(r(n.value), n.attr)
    if t is ast.Tuple:
        out = []
        for x in n.elts:
            v = r(x)
            out += v if isinstance(v, list) else [v]
        return out
    if t is ast.Subscript and n.value.id != "m":
        f, i = E[n.value.id], r(n.slice)
        return f(i) if callable(f) else f[i]
    if t is ast.Subscript:
        k = n.slice
        return E["m"].get(*(map(r, k.elts) if type(k) is ast.Tuple else [r(k)]))
    if t is ast.Call:
        if type(n.func) is ast.Attribute:
            p = r(n.func.value)
            for k in n.keywords:
                p = put(p, k.arg, r(k.value))
            return p
        f, a = n.func.id, [r(x) for x in n.args]
        if f in ("s_", "S"):
            s = E["s"]
            for _ in range(abs(a[0])):
                s = (s + (1 if a[0] > 0 else 255)) % 256
            return s if f == "s_" else 256 + s % 256
        return FN[f](*a)
    raise ValueError(ast.dump(n))


def run(body, E):
    """Carries out statements left to right, changing E."""
    for st in body_(body) if isinstance(body, str) else body:
        if type(st) is ast.If:
            run(st.body if ev(st.test, E) else st.orelse, E)
        elif type(st) is ast.Assign:
            v, z = ev(st.value, E), st.targets[0]
            if type(z) is ast.Subscript and z.value.id != "m":
                xs = list(E[z.value.id])
                xs[ev(z.slice, E)] = v
                E[z.value.id] = tuple(xs)
            elif type(z) is ast.Attribute:
                a, w = FIELD[z.attr]
                E[z.value.id] = E[z.value.id] - (field(E[z.value.id], z.attr) << a) + (int(v) << a)
            elif type(z) is ast.Subscript:
                E["m"].put(ev(z.slice, E), v)
            else:
                E[z.id] = v
        elif type(st) is ast.Pass:
            pass
        elif type(st.value) is ast.Name:
            E[st.value.id](E)
        else:
            c = st.value
            f = c.func.id
            if f == "load":
                w = ev(c.args[1], E)
                p = E["p"]
                for k in c.keywords:
                    p = put(p, k.arg, ev(k.value, E))
                if c.args[0].id != "_":
                    E[c.args[0].id] = w
                E["p"] = nz(p, w)
            else:
                names, b = MACRO[f]
                E2 = dict(E, **{k: ev(x, E) for k, x in zip(names, c.args)})
                run(b, E2)
                for k in "axyp":
                    E[k] = E2[k]
    return E


# ================================================================ typesetting
SYM = dict(ph="φ", ik="ι", vec="ν", i="ξ", l="ℓ", ptr="π", X="χ", K="κ", beta="β", APPLY_W="𝒲(r)", v1="v′", b1="b_1", b2="b_2", isbrk="brk?", _="·", w="w")
ALIAS = {}  # names of the section being set
WORD = {"taken", "crossed", "write", "reset", "rprev", "pc", "pend", "prev", "line", "gonmi", "goirq", "nmi", "irq", "rdy", "store", "rmw"}
WORDS = dict(rprev="prev_reset", pend="pending", gonmi="run_nmi", goirq="run_irq")
mi = lambda s: f"<mi>{s}</mi>"
mo = lambda s, a="": f"<mo{a}>{s}</mo>"
row = lambda *x: "<mrow>" + "".join(x) + "</mrow>"
txt = lambda s: "<mtext>" + s.replace(" ", "&nbsp;") + "</mtext>"
fence = lambda a, s, b: mo(a, ' stretchy="false"') + s + mo(b, ' stretchy="false"')
sub = lambda a, b: f"<msub><mrow>{a}</mrow><mrow>{b}</mrow></msub>"
sup = lambda a, b: f"<msup><mrow>{a}</mrow><mrow>{b}</mrow></msup>"
sp = lambda w: f'<mspace width="{w}em"/>'
op_name = lambda s: f'<mtext class="op">{s}</mtext>'
GETS = mo("≔")
END = '<mo class="end">□</mo>'
bar = lambda s: f'<mrow class="bar">{s}</mrow>'
HEX = {0x2000, 0x23C0, 0x8000, 0xC000}  # addresses, unless they divide something
num = lambda n: f"<mn>{n}</mn>"
hexa = lambda n: f'<mn class="hex">${n:X}</mn>'
PREC = {ast.BitOr: 3, ast.BitXor: 3, ast.BitAnd: 3, ast.MatMult: 5, ast.Add: 5, ast.Sub: 5, ast.Mult: 6, ast.FloorDiv: 9}
OPS = {ast.BitOr: "∨", ast.BitXor: "⊕", ast.BitAnd: "∧", ast.MatMult: "⊞", ast.Add: "+", ast.Sub: "−", ast.Mult: ""}
CMP = {ast.Eq: "=", ast.NotEq: "≠", ast.Lt: "&lt;", ast.LtE: "≤", ast.Gt: "&gt;", ast.GtE: "≥"}


def name(i):
    if i in ("b1", "b2"):
        return sub(mi("b"), f"<mn>{i[1]}</mn>")
    if i == "v1":
        return row(mi("v"), mo("′", ' lspace="0" rspace="0"'))
    if i == "APPLY_W":
        return row(mi("𝒲"), fence("(", mi("r"), ")"))
    if i in ("PHP", "PLP"):
        return row(mi("ω"), mo("="), op_name(i))
    if i in ("INTERRUPT", "RESET", "FETCH"):
        return op_name(i.lower())
    if i == "notreset":
        return mi("ι") + mo("≠") + mi("reset")
    if i == "isbrk":
        return fence("[", mi("ι") + mo("=") + mi("brk"), "]")
    if i in ALIAS:
        a = ALIAS[i]
        return a if a.startswith("<") else mi(a)
    if i in WORD:
        return mi(WORDS.get(i, i))
    return mi(SYM.get(i, i))


def size(n):
    """A divisor: a number of bytes, not an address."""
    return num(n.value) if type(n) is ast.Constant else tx(n, 7)


def tx(n, lv=0):
    """Expression to MathML; brackets when it binds more loosely than `lv`."""
    if isinstance(n, str):
        n = ast.parse(n, mode="eval").body
    t = type(n)
    wrap = lambda s, my: fence("(", s, ")") if my < lv else s
    if t is ast.Constant:
        return mi("∅") if n.value is None else hexa(n.value) if n.value >= 0xF000 or ALIAS and n.value in HEX else num(int(n.value))
    if t is ast.Name:
        return name(n.id)
    if t is ast.BinOp:
        o = type(n.op)
        if o is ast.Mod and type(n.right) is ast.Constant and n.right.value == 256:
            return bar(tx(n.left))
        if o is ast.Mod:
            return wrap(tx(n.left, 6) + mo("mod", ' lspace=".25em" rspace=".25em"') + size(n.right), 5)
        if o is ast.FloorDiv:
            return fence("⌊", tx(n.left, 6) + mo("/", ' lspace="0" rspace="0"') + size(n.right), "⌋")
        if o is ast.Pow and type(n.left) is ast.Constant:
            return sup(num(n.left.value), tx(n.right))
        if o is ast.Pow:
            return sup(row(fence("(", tx(n.left), ")")), row(tx(n.right)))
        k = PREC[o]
        bits = lambda x: type(x) is ast.BinOp and PREC.get(type(x.op)) == 3
        if k == 3 and bits(n.left) and type(n.left.op) is not o:  # a mixture of ∧, ∨ and ⊕ shows its order
            return wrap(fence("(", tx(n.left), ")") + mo(OPS[o]) + tx(n.right, k + 1), k)
        return wrap(tx(n.left, k) + (mo(OPS[o]) if OPS[o] else sp(.12)) + tx(n.right, k + 1), k)
    if t is ast.UnaryOp:
        return mo("¬", ' lspace="0" rspace="0"') + tx(n.operand, 9) if type(n.op) is ast.Not else mo("−", ' lspace="0" rspace="0"') + tx(n.operand, 9)
    if t is ast.BoolOp:
        k, s = (2, "∧") if type(n.op) is ast.And else (1, "∨")
        return wrap(mo(s).join(tx(v, k + 1) for v in n.values), k)
    if t is ast.Compare:
        a, b, o = n.left, n.comparators[0], type(n.ops[0])
        if len(n.ops) > 1:
            return wrap(tx(a, 5) + "".join(mo(CMP[type(o)]) + tx(b, 5) for o, b in zip(n.ops, n.comparators)), 4)
        if o is ast.GtE:  # Lean writes 128 <= v
            a, b, o = b, a, ast.LtE
        return wrap(tx(a, 5) + mo(CMP[o]) + tx(b, 5), 4)
    if t is ast.IfExp:
        return tx(n.body, 1) + txt("  if ") + tx(n.test) + txt(", else ") + tx(n.orelse)
    if t is ast.Attribute:
        return sub(tx(n.value, 9), mi(n.attr) if len(n.attr) == 1 else sub(mi(n.attr[0]), num(int(n.attr[1]))))
    if t is ast.Tuple:
        return sp(.55).join(tx(x) for x in n.elts)
    if t is ast.Subscript and n.value.id == "f":
        return sub(mi("f"), tx(n.slice))
    if t is ast.Subscript and n.value.id != "m":
        return name(n.value.id) + fence("[", tx(n.slice), "]")
    if t is ast.Subscript:
        k = n.slice
        a, i = k.elts if type(k) is ast.Tuple else (k, None)
        return (sub(mi("m"), tx(i)) if i is not None else mi("m")) + fence("[", tx(a), "]")
    if t is ast.Call:
        if type(n.func) is ast.Attribute:
            return tx(n.func.value, 9) + flags(n.keywords)
        f, a = n.func.id, n.args
        if f == "bit":
            b = tx(a[0], 9)
            return sub(fence("(", b, ")") if b.startswith("<msub") else b, tx(a[1]))
        if f == "abs":
            return mo("|", ' stretchy="false" lspace="0" rspace="0"') + tx(a[0]) + mo("|", ' stretchy="false" lspace="0" rspace="0"')
        if f == "max":
            return mi("max") + fence("(", mo(",").join(tx(x) for x in a), ")")
        if f == "u":
            return wrap(tx(a[0], 7) + mo(":", ' lspace=".12em" rspace=".12em"') + tx(a[1], 7), 8)
        if f == "rd":
            return f'<mrow class="bus">{tx(a[0], 1)}{mo("?", " lspace=%s rspace=%s" % (chr(34) + ".06em" + chr(34), chr(34) + "0" + chr(34)))}</mrow>'
        if f == "wr":
            return f'<mrow class="bus">{tx(a[0], 1)}{mo("!", " lspace=%s rspace=%s" % (chr(34) + ".06em" + chr(34), chr(34) + ".12em" + chr(34)))}{tx(a[1], 6)}</mrow>'
        if f in ("s_", "S"):
            return sub(mi(f[0]), tx(a[0]))
        if f in ("hi", "lo"):
            return mi(f) + sp(.16) + tx(a[0], 9)
        if f == "sg":
            return sup(tx(a[0], 9), mo("±", ' lspace="0" rspace="0"'))
        if f == "out":
            return tx(a[0], 5) + mo("∉") + fence("[", mo("−", ' lspace="0" rspace="0"') + num(128) + mo(",") + num(127), "]")
        if f == "norm":
            return mi("norm") + sp(.16) + tx(a[0], 9)
    raise ValueError(ast.dump(n))


SHORT = [False]
STEP = {"pc = pc @ 1": ("pc", "+"), "s = s_(1)": ("s", "+"), "s = s_(-1)": ("s", "−")}


def flags(kw):
    return fence("[", mo(",").join(mi(k.arg) + GETS + tx(k.value) for k in kw), "]") if kw else ""


def sts(body, sep=None):
    """Statements to MathML."""
    out = []
    sep = sep or mo(",", ' rspace=".42em"')
    for st in ast.parse(body).body if isinstance(body, str) else body:
        if type(st) is ast.If:
            s = txt("if ") + tx(st.test).replace(name("isbrk"), mi("ι") + mo("=") + mi("brk")) + txt(": ") + sts(st.body, sep)
            out.append(s + (mo(";", ' rspace=".3em"') + txt("else ") + sts(st.orelse, sep) if st.orelse else ""))  # "else if" comes out of nesting
        elif type(st) is ast.Assign and SHORT[0] and ast.unparse(st) in STEP:
            r, k = STEP[ast.unparse(st)]
            out.append(sup(mi(r), mo(k, ' lspace="0" rspace="0"')))
        elif type(st) is ast.Assign:
            z = st.targets[0]
            if type(z) is ast.Subscript and z.value.id == "m":
                out.append(mi("m") + fence("[", tx(z.slice), "]") + GETS + tx(st.value))
            else:
                out.append(tx(z) + GETS + tx(st.value))
        elif type(st) is ast.Pass:
            out.append(txt("nothing"))
        elif type(st.value) is ast.Name:
            i = st.value.id
            ap = lambda f, x: mi("r") + GETS + mi(f) + fence("(", mi("r") + (mo(",") + x if x else ""), ")")
            s = {"fin": END, "APPLY_I": ap("ℐ", ""), "APPLY_R": ap("ℛ", tx("b1")), "APPLY_Rd": ap("ℛ", mi("d")),
                 "APPLY_M": fence("(", mi("r") + mo(",") + mi("q"), ")") + GETS + mi("ℳ") + fence("(", mi("r") + mo(",") + mi("q"), ")")}.get(i) or op_name(i)
            if i == "fin" and out:
                out[-1] += sp(.45) + s
            else:
                out.append(s)
        else:
            c = st.value
            f = c.func.id
            if f == "load":
                out.append(tx(c.args[0]) + mo("⇐") + tx(c.args[1]) + (sp(.35) + flags(c.keywords) if c.keywords else ""))
            else:
                out.append(op_name({"ADD": "add", "SUB": "sub", "CMPR": "cmp"}[f]) + fence("(", mo(",").join(tx(x) for x in c.args), ")"))
    return sep.join(out)


math = lambda s, d=False: f'<math{" display=%sblock%s" % (chr(34), chr(34)) if d else ""}>{s}</math>'
