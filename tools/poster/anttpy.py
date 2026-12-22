"""Runs ratnes' AnTT specifications as Python, so that verify_console.py can compare the poster with them.

`load()` reads the definitions (not the proofs) of the picture, sound, cartridge and console specs.
It uses the tokenizer and expression parser of tools/lean/export.py, with the extra syntax these files
need. Records are dicts, lists are tuples, a constructor C applied to x is Con("C", (x,)).
A definition that states a proposition is left out; calling it raises KeyError.
"""
import re
import sys
from collections import namedtuple
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/lean"))
sys.dont_write_bytecode = True
import export as X  # noqa: E402

sys.setrecursionlimit(20000)
Con = namedtuple("Con", "name args")
FILES = ["ppu/specs/" + f for f in ("Palette", "Timing", "Background", "Sprites", "Registers", "Ppu")] + \
        ["apu/specs/" + f for f in ("Envelope", "Length", "Sweep", "Pulse", "Triangle", "Noise", "Frame", "Dmc", "Apu")] + \
        ["cart/specs/" + f for f in ("Addressing", "Boards", "Cart")] + ["nes/specs/" + f for f in ("Clock", "Dma", "Ports", "MemoryMap", "CpuView", "NesCycle")]


class EList(X.Expr):
    def __init__(self, xs):
        self.xs = xs


class EMany(X.Expr):
    def __init__(self, xs):
        self.xs = xs


class Parser(X.Parser):
    def peek_infix_op(self):
        if self.expr_ended():
            return None
        t = self.cur()
        if t.kind in ("IDENT", "SYM") and t.text in X.INFIX_OPS:
            return (t.text, *X.INFIX_OPS[t.text])
        return None

    def parse_atom_pat(self):
        t = self.cur()
        if t.kind == "IDENT" and self.peek().text == "." and not self.peek().space_before:
            self.bump()
            self.bump()
        return super().parse_atom_pat()

    def can_start_atom(self):
        return super().can_start_atom() or (not self.expr_ended() and self.at_sym("["))

    def parse_atom(self):
        if self.at_sym("["):
            self.bump()
            saved, self._min_col = getattr(self, "_min_col", 0), 0
            xs = []
            while not self.at_sym("]"):
                xs.append(self.parse_expr())
                if self.at_sym(","):
                    self.bump()
            self.bump()
            self._min_col = saved
            return EList(xs)
        if self.cur().text == "[]":
            self.bump()
            return EList([])
        return super().parse_atom()

    def parse_paren_or_tuple(self):
        self.expect_sym("(")
        saved, self._min_col = getattr(self, "_min_col", 0), 0
        xs = [self.parse_expr()]
        while self.at_sym(","):
            self.bump()
            xs.append(self.parse_expr())
        self.expect_sym(")")
        self._min_col = saved
        return EMany(xs) if len(xs) > 1 else xs[0]

    def parse_atom_with_proj(self):
        e = self.parse_atom()
        while not self.at_eof() and self.at_sym(".") and not self.cur().space_before:
            self.bump()
            e = X.EProj(base=e, field=self.bump().text)
        return e


def mangle(s):
    return "v_" + re.sub(r"\W", lambda k: f"_{ord(k[0]):x}_", s.strip("«»"))


OPS = {"+": "({}+{})", "*": "({}*{})", "^": "({}**{})", "&&": "({} and {})", "||": "({} or {})", "-": "sub({},{})", "/": "div({},{})", "%": "mod({},{})", "++": "({}+{})", "∷": "(({},)+{})"}
CONSTS = {"true": "True", "false": "False", "zero": "0"}


class Gen:
    """AST to Python source."""
    def __init__(self, known):
        self.known, self.k = known, 0

    def e(self, t, env):
        n = type(t)
        if n is X.EVar:
            if t.name in env:
                return env[t.name]
            if t.name in CONSTS:
                return CONSTS[t.name]
            if t.name[0].isupper():
                return f"Con({t.name!r},())"
            return f"G[{t.name!r}]"
        if n is X.ENum:
            return str(t.value)
        if n is EList:
            return "(" + "".join(self.e(x, env) + "," for x in t.xs) + ")"
        if n is EMany:
            return "(" + ",".join(self.e(x, env) for x in t.xs) + ")"
        if n is X.EProj:
            if type(t.base) is X.EVar and t.base.name[0].isupper() and t.base.name not in env:
                return f"Con({t.field!r},())"
            return self.e(t.base, env) + (f"[{t.field}]" if t.field.isdigit() else f"[{t.field.strip('«»')!r}]")
        if n is X.EBinOp:
            if t.op not in OPS:
                raise NotImplementedError(t.op)
            return OPS[t.op].format(self.e(t.left, env), self.e(t.right, env))
        if n is X.ELet:
            v = self.fresh(t.name)
            return f"(lambda {v}: {self.e(t.body, {**env, t.name: v})})({self.e(t.val, env)})"
        if n is X.ELam:
            vs = {p: self.fresh(p) for p, _ in t.params}
            return "(" + "".join(f"lambda {v}: " for v in vs.values()) + self.e(t.body, {**env, **vs}) + ")"
        if n is X.ERecord:
            f = ",".join(f"{k.strip('«»')!r}:{self.e(v, env)}" for k, v in t.fields)
            return f"upd({self.e(t.base, env)},{{{f}}})" if t.base is not None else "{" + f + "}"
        if n is X.EElim:
            v = self.fresh("s")
            out = "no_case()"
            for p, b in reversed(t.arms):
                c, bind = self.pat(p, v)
                out = f"({self.e(b, {**env, **bind})} if {c} else {out})"
            return f"(lambda {v}: {out})({self.e(t.scrut, env)})"
        if n is X.EApp:
            a, f = [], t
            while type(f) is X.EApp:
                a.insert(0, f.arg)
                f = f.fn
            if type(f) is X.EVar and f.name == "cond" and len(a) == 3:
                c, x, y = (self.e(z, env) for z in a)
                return f"({x} if {c} else {y})"
            con = f.name if type(f) is X.EVar and f.name[0].isupper() and f.name not in env else f.field if type(f) is X.EProj and type(f.base) is X.EVar and f.base.name[0].isupper() else None
            if con:
                return f"Con({con!r},({''.join(self.e(x, env) + ',' for x in a)}))"
            return f"ap({self.e(f, env)},{','.join(self.e(x, env) for x in a)})"
        raise NotImplementedError(n.__name__)

    def fresh(self, s):
        self.k += 1
        return f"{mangle(s)}_{self.k}"

    def pat(self, p, v):
        """(test, bindings) of pattern p against expression v."""
        if type(p) is X.PVar:
            if p.name == "_":
                return "True", {}
            if p.name in CONSTS:
                return f"{v}=={CONSTS[p.name]}", {}
            if p.name == "[]":
                return f"{v}==()", {}
            if p.name[0].isupper():
                return f"{v}[0]=={p.name!r}", {}
            return "True", {p.name: v}
        if type(p) is X.PCons:
            a, b = self.pat(p.head, f"{v}[0]"), self.pat(p.tail, f"{v}[1:]")
            return f"({v}!=() and {a[0]} and {b[0]})", {**a[1], **b[1]}
        if p.head == "suc":
            c, b = self.pat(p.args[0], f"({v}-1)")
            return f"({v}>0 and {c})", b
        cs, env = [f"{v}[0]=={p.head!r}"], {}
        for i, a in enumerate(p.args):
            c, b = self.pat(a, f"{v}[1][{i}]")
            cs.append(c)
            env.update(b)
        return "(" + " and ".join(cs) + ")", env


class Fn:
    """A curried definition, called with some or all of its arguments."""
    def __init__(self, f, n, a=()):
        self.f, self.n, self.a = f, n, a

    def __call__(self, *a):
        a = self.a + a
        if len(a) < self.n:
            return Fn(self.f, self.n, a)
        r = self.f(*a[:self.n])
        return ap(r, *a[self.n:]) if len(a) > self.n else r


def ap(f, *a):
    if isinstance(f, Fn):
        return f(*a)
    for x in a:
        f = f(x)
    return f


def no_case():
    raise ValueError("no case matches")


def put(xs, i, v):
    return xs[:i] + (v,) + xs[i + 1:] if i < len(xs) else xs


PRIM = {"bit_and": (2, lambda a, b: a & b), "bit_or": (2, lambda a, b: a | b), "bit_xor": (2, lambda a, b: a ^ b), "not": (1, lambda a: not a),
        "eqb": (2, lambda a, b: a == b), "ltb": (2, lambda a, b: a < b), "leb": (2, lambda a, b: a <= b), "get_or": (3, lambda xs, i, d: xs[i] if i < len(xs) else d),
        "get_elem?": (2, lambda xs, i: Con("Some", (xs[i],)) if i < len(xs) else Con("None", ())), "set": (3, put), "replicate": (2, lambda n, x: (x,) * n),
        "length": (1, len), "min": (2, min), "take": (2, lambda n, xs: xs[:n]), "drop": (2, lambda n, xs: xs[n:]), "suc": (1, lambda n: n + 1), "pos": (1, lambda n: n), "cond": (3, lambda c, a, b: a if c else b)}


def blocks(src):
    """Top-level pieces: each starts in column 0."""
    out = []
    for ln in src.split("\n"):
        ln = re.sub(r"(^|\s)--.*", "", ln)
        if ln[:1].strip() and ln[0] not in "}])":
            out.append(ln)
        elif out:
            out[-1] += "\n" + (" " + ln if ln[:1].strip() else ln)  # a closing bracket in column 0
    return out


def load():
    G = {k: Fn(f, n) for k, (n, f) in PRIM.items()}
    env = dict(G=G, Con=Con, ap=ap, no_case=no_case, upd=lambda a, b: {**a, **b}, sub=lambda a, b: max(a - b, 0), div=lambda a, b: a // b if b else 0, mod=lambda a, b: a % b if b else a)
    left, where = {}, {}
    for f in FILES:
        path, name, defs = ROOT / "crates" / (f + ".antt"), None, {}
        for b in blocks(path.read_text()):
            h = re.match(r"(?:abbrev|unfoldable)(?: pub)? ([^\s:]+)", b)
            if h:
                name = h[1]
                defs[name] = []
            elif name and re.match(re.escape(name) + r"(?=[\s=])", b) and not re.match(re.escape(name) + r"\s*:", b):
                defs[name].append(b)
            else:
                name = None
        for n, cl in defs.items():
            assert n not in where, f"{n} is in {where.get(n)} and {f}"
            where[n] = f
            try:
                gen, out, ar = Gen(G), "no_case()", 0
                for c in reversed(cl):
                    p = Parser(X.tokenize(c, f), f)
                    c = p.parse_clause(n)
                    ar = len(c.pats)
                    ts, bind = [], {}
                    for i, q in enumerate(c.pats):
                        t, b = gen.pat(q, f"a{i}")
                        ts.append(t)
                        bind.update(b)
                    out = f"({gen.e(c.body, bind)} if {' and '.join(ts) or 'True'} else {out})"
                fn = eval(f"lambda {','.join(f'a{i}' for i in range(ar))}: {out}", env)
                G[n] = Fn(fn, ar) if ar else (lambda fn=fn: fn)()
                if not ar:
                    G[n] = fn()
            except Exception as e:  # propositions, mostly
                left[n] = f"{type(e).__name__} {str(e)[:100]}"
    return G, left, where


if __name__ == "__main__":
    G, left, where = load()
    print(len(where) - len(left), "definitions run;", len(left), "left out:")
    for n, e in left.items():
        print("  ", where[n], n, "|", e)
