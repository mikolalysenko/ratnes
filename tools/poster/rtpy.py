"""Runs ratnes' processor source, crates/cpu/src/*.rt, as Python.

Reads just the part of Rattle that those files use: integers, bools, enums without fields, structs changed in
place, `if`, `match` and calls. Contracts are skipped. Anything else stops with an error.
"""
import re
from types import SimpleNamespace

from facts import ROOT

SRC = ROOT / "crates/cpu/src"
FILES = ("decode", "ops", "interrupts", "modes", "lib")
ENUM = {"Phase": "Ph", "IntKind": "IK"}  # variants become the names the Lean files use
TOK = re.compile(r"\s*(?://[^\n]*\n\s*)*(0x[0-9A-Fa-f_]+(?:u8|u16)?|\d[\d_]*(?:u8|u16)?|[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*|=>|->|==|!=|<=|>=|&&|\|\||<<|>>|\+=|-=|&=|\|=|\^=|\.\.=?|[-+*/%&|^!<>=(){}\[\],;:.])")
BIN = [["||"], ["&&"], ["==", "!=", "<", ">", "<=", ">="], ["|"], ["^"], ["&"], ["<<", ">>"], ["+", "-"], ["*", "/", "%"]]
WRAP = dict(wrapping_add="+", wrapping_sub="-", wrapping_shl="<<")
BITS = dict(u8=8, u16=16, u32=32, u64=64, usize=64, i8=-8, i16=-16, i32=-32)


def cast(x, bits):
    n = abs(bits)
    x = int(x) & (1 << n) - 1
    return x - (1 << n) if bits < 0 and x >> n - 1 else x


def inv(x):
    return not x if isinstance(x, bool) else x ^ 0xFF


def after(s, i):
    """The index after the bracket that opens at s[i]."""
    n = 0
    for j in range(i, len(s)):
        n += (s[j] == "{") - (s[j] == "}")
        if not n:
            return j + 1
    raise ValueError("unbalanced")


def tokens(s):
    out, i = [], 0
    s = s.rstrip() + "\n"
    while i < len(s) and s[i:].strip():
        k = TOK.match(s, i)
        if not k:
            assert re.fullmatch(r"\s*(//[^\n]*\n\s*)*", s[i:]), s[i:i + 60]
            break
        out.append(k.group(1))
        i = k.end()
    return out


class Gen:
    """Tokens of a function body to Python lines."""
    def __init__(self, toks):
        self.t, self.i, self.out, self.n = toks, 0, [], 0

    def peek(self, k=0):
        return self.t[self.i + k] if self.i + k < len(self.t) else ""

    def eat(self, x=None):
        v = self.peek()
        assert x is None or v == x, (x, self.t[max(0, self.i - 8):self.i + 5])
        self.i += 1
        return v

    def say(self, ind, s):
        self.out.append("    " * ind + s)

    # expressions without blocks come back as Python text
    def expr(self, lv=0, struct=True):
        if lv == len(BIN):
            return self.cast_(struct)
        a = self.expr(lv + 1, struct)
        while self.peek() in BIN[lv]:
            o = self.eat()
            b = self.expr(lv + 1, struct)
            a = f"({a} {({'&&': 'and', '||': 'or', '/': '//'}).get(o, o)} {b})"
        return a

    def cast_(self, struct):
        a = self.unary(struct)
        while self.peek() == "as":
            self.eat()
            a = f"cast({a}, {BITS[self.eat()]})"
        return a

    def unary(self, struct):
        o = self.peek()
        if o == "!":
            self.eat()
            return f"inv({self.unary(struct)})"
        if o == "&":
            self.eat()
            if self.peek() == "mut":
                self.eat()
            return self.unary(struct)
        return self.post(struct)

    def post(self, struct):
        a = self.eat()
        if a == "(":
            a = f"({self.expr()})"
            self.eat(")")
        elif a[0].isdigit():
            a = str(int(re.sub(r"_|u8$|u16$", "", a), 0))
        elif a in ("true", "false"):
            a = a.capitalize()
        elif a == "match":
            self.i -= 1
            a = self.lift()
        elif a == "if":
            self.i -= 1
            a = self.lift()
        elif a[0].isalpha() or a[0] == "_":
            h, _, v = a.rpartition("::")
            if h in ENUM:
                a = repr(ENUM[h] + v)
            elif struct and self.peek() == "{" and a[0].isupper():
                self.eat("{")
                f = []
                while self.peek() != "}":
                    k = self.eat()
                    f.append(f"{k}={self.expr() if self.peek() == ':' and self.eat() else k}")
                    if self.peek() == ",":
                        self.eat()
                self.eat("}")
                a = f"new({', '.join(f)})"
            else:
                a = v
        else:
            raise SyntaxError((a, self.t[self.i - 6:self.i + 6]))
        while self.peek() in (".", "(", "["):
            o = self.eat()
            if o == ".":
                f = self.eat()
                if self.peek() == "(":
                    self.eat()
                    x = self.args()
                    if f in WRAP:  # i32, or 16 bits for the program counter and the vectors, or 8
                        a = f"({a} {WRAP[f]} {x[0]} & {0xFFFFFFFF if '-32)' in a else 0xFFFF if a.endswith('pc') or a.startswith('vector_low') else 0xFF})"
                    else:
                        a = f"{f}({', '.join([a, *x])})"
                else:
                    a = f"{a}.{f}"
            elif o == "(":
                a = f"{a}({', '.join(self.args())})"
            else:
                a = f"{a}[{self.expr()}]"
                self.eat("]")
        return a

    def args(self):
        x = []
        while self.peek() != ")":
            x.append(self.expr())
            if self.peek() == ",":
                self.eat()
        self.eat(")")
        return x

    def lift(self):
        """A match or if used as a value: worked out first, into a new name."""
        self.n += 1
        v = f"_v{self.n}"
        ind = self.ind
        self.stmt_value(ind, v + " = ")
        self.ind = ind
        return v

    # statements; `to` is "", "return " or "name = " for the value of a block
    def block(self, ind, to):
        self.eat("{")
        k = len(self.out)
        while self.peek() != "}":
            self.ind = ind
            self.stmt(ind, to)
        self.eat("}")
        if len(self.out) == k:
            self.say(ind, "pass")

    def stmt_value(self, ind, to):
        self.ind = ind
        if self.peek() == "match":
            self.eat()
            s = self.expr(0, False)
            self.eat("{")
            word = "if"
            while self.peek() != "}":
                pats = [self.pat()]
                while self.peek() == "|":
                    self.eat()
                    pats.append(self.pat())
                self.eat("=>")
                c = "True" if "_" in pats else f"{s} in ({', '.join(pats)},)"
                self.say(ind, f"{word} {c}:")
                word = "elif"
                if self.peek() == "{":
                    self.block(ind + 1, to)
                elif self.peek() in ("match", "if"):
                    self.stmt_value(ind + 1, to)
                else:
                    self.ind = ind + 1
                    self.simple(ind + 1, to)
                if self.peek() == ",":
                    self.eat()
            self.eat("}")
        else:
            self.eat("if")
            self.say(ind, f"if {self.expr(0, False)}:")
            self.block(ind + 1, to)
            if self.peek() == "else":
                self.eat()
                self.say(ind, "else:")
                self.stmt_value(ind + 1, to) if self.peek() == "if" else self.block(ind + 1, to)

    def pat(self):
        a = self.eat()
        h, _, v = a.rpartition("::")
        return repr(ENUM[h] + v) if h in ENUM else str(int(a, 0)) if a[0].isdigit() else v

    def simple(self, ind, to):
        """An expression, or an assignment."""
        a = self.expr()
        o = self.peek()
        if o in ("=", "+=", "-=", "&=", "|=", "^="):
            self.eat()
            self.say(ind, f"{a} {o} {self.expr()}")
        else:
            self.say(ind, (to if self.peek() in ("}", ",") else "") + a)

    def stmt(self, ind, to):
        p = self.peek()
        if p == ";":
            self.eat()
        elif p == "let":
            self.eat()
            if self.peek() == "mut":
                self.eat()
            v = self.eat()
            if self.peek() == ":":
                self.eat()
                self.eat()
            self.eat("=")
            if self.peek() in ("match", "if"):
                self.stmt_value(ind, v + " = ")
            else:
                self.say(ind, f"{v} = {self.expr()}")
            self.eat(";")
        elif p == "return":
            self.eat()
            self.say(ind, "return" if self.peek() == ";" else "return " + self.expr())
            self.eat(";")
        elif p in ("match", "if"):
            self.stmt_value(ind, to)
        else:
            self.simple(ind, to)
            if self.peek() == ";":
                self.eat()


def load():
    """The functions and constants of the crate, by name."""
    out, env = [], dict(cast=cast, inv=inv, new=SimpleNamespace)
    for f in FILES:
        s = re.sub(r"//[^\n]*", "", (SRC / f"{f}.rt").read_text())
        for n, v in re.findall(r"^(?:pub )?const (\w+): u8 = (\w+);", s, re.M):
            out.append(f"{n} = {v}")
        for n, v in re.findall(r"^(?:pub )?const (\w+): \[u8; 256\] = (\[.*?\]);", s, re.S | re.M):
            out.append(f"{n} = {v}")
        for k in re.finditer(r"^ *(?:pub )?fn (\w+)\(([^)]*)\)", s, re.M):
            i = k.end()
            while True:  # the contracts, then the body
                j = s.index("{", i)
                ens = "ensures" in s[i:j] or "requires" in s[i:j]
                i = after(s, j)
                if not ens:
                    break
            ps = [re.sub(r"&|mut|:.*", "", a, flags=re.S).strip() for a in k.group(2).split(",") if a.strip()]
            g = Gen(tokens(s[j:i]))
            g.block(1, "return ")
            out += [f"def {k.group(1)}({', '.join(ps)}):", *g.out]
    src = "\n".join(out)
    exec(compile(src, "crates/cpu/src", "exec"), env)
    env["SOURCE"] = src
    return env
