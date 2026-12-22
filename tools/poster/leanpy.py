"""Runs the exported Lean model (lean/RatnesModel/Cpu/*.lean) as Python, so that `verify.py` can
compare the poster's equations with it without a Lean installation.

Only the subset that tools/lean/export.py emits is understood. Enum constructors become strings,
`Read a` a tuple, `Option.some x` a tuple, structures dicts, `Nat` subtraction stops at 0.
Definitions that state propositions (their result is a `Type`) are listed in SKIPPED.
"""
import re
from pathlib import Path

DIR = Path(__file__).resolve().parents[2] / "lean/RatnesModel"
FILES = ["Ops", "Instructions", "Cycles", "CycleStep", "Interrupts", "Refinement", "Bus", "Unofficial"]
TOK = re.compile(r"\s*(::|:=|=>|&&|\|\||[A-Za-z_][\w']*(?:\.[A-Za-z_]\w*(?:\?)?)*|\d+|\.\d+|\.[a-z_]\w*|[(){}\[\],;|+\-*/%:→×])")


def modulo(a, n):
    return a % n if n else max(a, 0)


ENV = {
    "Nat_beq": lambda a, b: a == b, "Nat_ble": lambda a, b: a <= b, "Nat_blt": lambda a, b: a < b,
    "Nat_lor": lambda a, b: a | b, "Nat_land": lambda a, b: a & b, "Nat_xor": lambda a, b: a ^ b, "Nat_succ": lambda n: n + 1,
    "Bool_not": lambda a: not a, "Int_ofNat": lambda n: n, "Int_negSucc": lambda n: -1 - n, "List_length": len,
    "intAdd": lambda a, b: a + b, "intSub": lambda a, b: a - b, "intLtb": lambda a, b: a < b, "intDifference": lambda a, b: a - b,
    "intModulo": modulo, "sub_": lambda a, b: max(0, a - b), "Read": lambda a: ("Read", a), "Write": lambda a, d: ("Write", a, d),
    "some_": lambda x: ("some", x),
}
ENUMS, STRUCTS, DEFS, SKIPPED = {}, {}, [], []
ident = lambda n: n.replace("RatnesModel.Prelude.", "").replace("'", "_q").replace(".", "_")
KW = {"with", "match", "let", "fun"}


class Parser:
    def __init__(self, s):
        self.t, i = [], 0
        while s[i:].strip():
            k = TOK.match(s, i)
            assert k, s[i:i + 60]
            # `r.a` lexes as one name: split fields off local variables (lower-case head)
            w = k.group(1)
            if re.match(r"[a-z]\w*'?\.", w) and not w.startswith("intM"):
                h, *fs = w.split(".")
                self.t += [h] + ["." + f for f in fs]
            else:
                self.t.append(w)
            i = k.end()
        self.i = 0

    def peek(self, o=0):
        return self.t[self.i + o] if self.i + o < len(self.t) else None

    def eat(self, w=None):
        x = self.t[self.i]
        assert w is None or x == w, (w, self.t[max(0, self.i - 8):self.i + 5])
        self.i += 1
        return x

    LEVELS = [["||"], ["&&"], ["::"], ["+", "-"], ["*", "/", "%"]]

    def expr(self, lv=0):
        if self.peek() == "let":
            self.eat()
            v = ident(self.eat())
            if self.peek() == ":":
                while self.peek() != ":=":
                    self.eat()
            self.eat(":=")
            e = self.expr()
            self.eat(";")
            return f"(lambda {v}: {self.expr()})({e})"
        if self.peek() == "match":
            return self.match()
        if self.peek() == "fun":
            self.eat()
            v = self.eat()
            self.eat("=>")
            return f"(lambda {v}: {self.expr()})"
        if lv == len(self.LEVELS):
            return self.app()
        a = self.expr(lv + 1)
        while self.peek() in self.LEVELS[lv]:
            o = self.eat()
            if o == "::":
                return f"[{a}, *{self.expr(lv)}]"
            b = self.expr(lv + 1)
            a = f"sub_({a}, {b})" if o == "-" else f"({a} {dict([('||', 'or'), ('&&', 'and'), ('/', '//')]).get(o, o)} {b})"
        return a

    def app(self):
        f, args = self.atom(), []
        while self.peek() and (re.match(r"[A-Za-z_\d({\[]", self.peek()) and self.peek() not in KW):
            args.append(self.atom())
        return f"{f}({', '.join(args)})" if args else f

    def atom(self):
        w = self.eat()
        if w == "(":
            xs = [self.expr()]
            while self.peek() == ",":
                self.eat()
                xs.append(self.expr())
            self.eat(")")
            r = xs[-1]
            for x in reversed(xs[:-1]):
                r = f"({x}, {r})"
            r = f"({r})"
        elif w == "[":
            self.eat("]")
            r = "[]"
        elif w == "{":
            base = ""
            if self.peek(1) in ("with", ".1"):
                base = self.atom()
                self.eat("with")
                base = f"**{base}, "
            fs = []
            while self.peek() != "}":
                k = self.eat()
                self.eat(":=")
                fs.append(f"{k!r}: {self.expr()}")
                if self.peek() == ",":
                    self.eat()
            self.eat("}")
            r = "{" + base + ", ".join(fs) + "}"
        elif w.isdigit():
            r = w
        elif w in ("true", "false"):
            r = w.capitalize()
        elif w == "Option.none":
            r = "None"
        elif w == "Option.some":
            r = "some_"
        elif w in ENUMS:
            r = repr(w)
        else:
            assert re.match(r"[A-Za-z_]", w), (w, self.t[max(0, self.i - 8):self.i + 5])
            r = ident(w)
        while self.peek() and self.peek()[0] == "." and self.peek() != ".":
            k = self.eat()[1:]
            r += f"[{int(k) - 1}]" if k.isdigit() else f"[{k!r}]"
        return r

    def match(self):
        self.eat("match")
        e, arms = self.expr(), []
        self.eat("with")
        while self.peek() == "|":
            self.eat()
            p = [self.eat()]
            while self.peek() != "=>":
                p.append(self.eat())
            self.eat("=>")
            arms.append((p, self.expr()))
        if arms[0][0] == ["true"]:
            return f"({arms[0][1]} if {e} else {arms[1][1]})"
        out = "fail_()"
        for p, b in reversed(arms):
            c, b = pattern(p, "_m", b)
            out = f"({b} if {c} else {out})"
        return f"(lambda _m: {out})({e})"


def pattern(p, v, body):
    """(condition, body with the pattern's names bound) for one pattern matched against v"""
    while p[0] == "(" and p[-1] == ")":
        p = p[1:-1]
    if p == ["_"]:
        return "True", body
    if p == ["[", "]"]:
        return f"not {v}", body
    if len(p) == 3 and p[1] == "::":
        return f"{v}", f"(lambda {p[0]}, {p[2]}: {body})({v}[0], {v}[1:])"
    if p[0] == "Nat.zero":
        return f"{v} == 0", body
    if p[0] == "Nat.succ":
        return f"{v} > 0", f"(lambda {p[1]}: {body})({v} - 1)"
    if p[0] == "Option.none":
        return f"{v} is None", body
    if p[0] == "Option.some":
        return f"{v} is not None", f"(lambda {p[1]}: {body})({v}[1])"
    if p[0] in ("Read", "Write"):
        return f"{v}[0] == {p[0]!r}", f"(lambda {', '.join(x if x != '_' else f'_{i}' for i, x in enumerate(p[1:]))}: {body})(*{v}[1:])"
    if p[0] in ENUMS:
        return f"{v} == {p[0]!r}", body
    assert len(p) == 1, p
    return "True", f"(lambda {ident(p[0])}: {body})({v})"


def split_top(s, sep):
    out, d, cur = [], 0, ""
    for ch in s:
        d += ch in "([{"
        d -= ch in ")]}"
        if ch == sep and d == 0:
            out.append(cur)
            cur = ""
        else:
            cur += ch
    return out + [cur]


def fail_():
    raise ValueError("no arm")


def load():
    ENV["fail_"] = fail_
    texts = {f: (DIR / "Cpu" / f"{f}.lean").read_text() for f in FILES}
    for f, s in texts.items():
        for n, body in re.findall(r"^inductive (\w+) : Type where\n((?:  \| .*\n)+)", s, re.M):
            for c in re.findall(r"  \| (\w+) :", body):
                if n != "BusOp":
                    ENUMS[c] = n
        for n, body in re.findall(r"^structure (\w+).*?where\n((?:  .*\n)+)", s, re.M):
            STRUCTS[n] = re.findall(r"^  (\w+) :", body, re.M)
    for f in FILES:
        for blk in re.split(r"\n\n", texts[f]):
            k = re.match(r"def (\w+)(?: \{[^}]*\})?\s*: (.*?)(?: :=)?\n(.*)", blk, re.S)
            if not k:
                continue
            n, ty, body = k.groups()
            DEFS.append((f, n))
            if ty.rstrip().endswith("→ Type"):
                SKIPPED.append(n)
                continue
            if not body.lstrip().startswith("|"):
                exec(f"{n} = {Parser(body).expr()}", ENV)
                continue
            clauses = re.split(r"\n(?=  \| )", "\n" + body)[1:]
            src, ar = "", None
            for c in clauses:
                pats, e = c.strip()[2:].split("=>", 1)
                pats = [Parser(p).t for p in split_top(pats, ",")]
                ar = len(pats)
                b = Parser(e).expr()
                cond = []
                for i, p in reversed(list(enumerate(pats))):
                    q, b = pattern(p, f"_a{i}", b)
                    cond.append(q)
                src += f"    if {' and '.join(reversed(cond))}: return {b}\n"
            exec(f"def {n}({', '.join(f'_a{i}' for i in range(ar))}):\n{src}    fail_()\n", ENV)
    return ENV


if __name__ == "__main__":
    load()
    print(len(DEFS), "definitions;", len(SKIPPED), "propositions:", *SKIPPED)
