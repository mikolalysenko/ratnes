"""Asks a second 2A03, read from another chip by other people, what the tests of the CPU ROM leave behind.

    second.py CHECKOUT [--jobs N] [--only TEXT]    runs them all, compares with expected.txt, writes second.txt
    second.py CHECKOUT --order 0                   the same with the other order of events (second.c), writes nothing
    second.py CHECKOUT --names FILE                only the names of the nets, for a look with WATCH (second.c)

CHECKOUT is https://github.com/emu-russia/breaks (CC0) at COMMIT. Its authors read the circuit from photographs of an
RP2A03G. The Visual 2A03, from which expected.txt comes, is an earlier chip and somebody else's work. So where both give
the same bytes in the same number of cycles, two readings of two revisions agree.

This file translates the Verilog in HDL/ to a table of gates, which second.c runs. The Verilog is simple: gates,
assignments of expressions, switches and a few latches. Each bit of a wire becomes a net. A net that nothing drives keeps
its value, or goes to 1 if it is a `tri1`, and a 0 beats a 1. The latches with an `always` block are built in below. The
set/reset flip-flops follow the gates of the drawing and not the simpler model for Icarus, because with both inputs up both
outputs are down, and $4015 shows that.

The PPU of the same project is no second source: its sprite memory, its palette and its shift registers are models there.
"""
import argparse
import glob
import hashlib
import os
import re
import subprocess
import tempfile

import build

COMMIT = "ae0f1726ce972065adcbc236b2d22db31be752f6"
HERE = os.path.dirname(os.path.abspath(__file__))
RESULT = os.path.join(HERE, "second.txt")

LATCHES = {"dlatch", "sdff", "sdffe", "sdffr", "sdffre", "sdffr2e", "AddrBusFF"}
FLIPFLOPS = {"rsff": ("r",), "rsff_2_3": ("res1", "res2"), "rsff_2_4": ("res1", "res2", "res3")}
IGNORED = {"DAC_Square", "DAC_Others"}
GATES = {"nor", "or", "and", "nand", "not", "buf", "xor", "xnor", "bufif0", "bufif1", "notif0", "notif1", "tranif1"}
# Slips in the Verilog: the file, what it says, what it has to say. In each case the same authors' C++ of the same circuit
# (https://github.com/emu-russia/breaknes, Chips/) has it right.
SLIPS = [
    # bus_control.cpp: n_ADH_ABH = NOR(Z_ADL0, AND(OR(SBA, NOR(n_ready, NOR4(n1))), NOT(BR3))). `temp4` is that inner NOR.
    # As it stands, JMP ($0400) takes the high byte of its target from $FF01.
    ("Core6502/bus_control.v", "or (temp6, SBA, temp5);", "or (temp6, SBA, temp4);"),
    # bus_control.cpp: IMPLIED = AND(IMPLIED, NOT(IR0)), and BreakingNESWiki/6502/decoder.md on line 128. Without it no
    # immediate operand gets to the accumulator.
    ("Core6502/decoder.v", "assign X[128] = ~|{d[12],d[13]};", "assign X[128] = ~|{d[12],d[13],IR[0]};"),
]
# The gate that silences a pulse channel with a short period has an input for bit 2 on the chip, but nothing is connected to it
# (https://www.nesdev.org/wiki/Talk:APU_Sweep). The Visual 2A03 has none, and a NES of 1988 is silent below 8, not below 4
# (https://www.nesdev.org/apu_ref.txt).
SLIPS += [("APU/square.v", "nor (SW_UVF, Fx[2], Fx[3],", "nor (SW_UVF, Fx[3],")]
# The Verilog has the 6502's decimal mode. In the 2A03 its two signals are cut (breaknes: BCD_Hack in alu.cpp).
SLIPS += [("Core6502/alu_control.v", ".nq(n_%s));" % x, ".nq()); assign n_%s = 1'b1;" % x) for x in ("DAA", "DSA")]
# Two registers with a reset: the reset has to empty the node that holds the bit, or the bit is back after it. In Icarus
# the node floats then, and the latch behind it keeps the 0.
SLIPS += [
    ("APU/common.v", "dlatch transp (.d(latch_in & ~%s), .en(1'b1), .nq(ntq));" % r,
     "assign latch_in = %s ? 1'b0 : 1'bz; dlatch transp (.d(latch_in), .en(1'b1), .nq(ntq));" % r) for r in ("res", "(res1 | res2)")]
# Two places where signals change on one edge of the clock and a gate's delay decides. Consoles say which comes first, and
# chip.c has the same two rules. A register opens for a write only when the CPU's byte is there: a $00 for $4017 leaves the
# frame counter's flag alone (blargg's apu_test, 3-irq_flag), though a $40, the high byte of the address, was on the bus.
# And the latch that reports a fetched sample byte closes a little after its clock (AccuracyCoin, "Interrupt flag latency").
SLIPS += [
    ("APU/regs.v", "nor (REGRD,", "wire PHI1_late; assign #2 PHI1_late = PHI1; nor (REGRD,"),
    ("APU/dpcm.v", "dlatch pcm_latch (.d(pcm_ff_nq), .en(ACLK1),",
     "wire ACLK1_late; assign #2 ACLK1_late = ACLK1; dlatch pcm_latch (.d(pcm_ff_nq), .en(ACLK1 | ACLK1_late),")]
SLIPS += [("APU/regs.v", "nor(W%s, PHI1," % r, "nor(W%s, PHI1 | PHI1_late," % r) for r in (
    "4000 4001 4002 4003 4004 4005 4006 4007 4008 400A 400B 400C 400E 400F 4010 4011 4012 4013 4014 4015 4016 4017 401A").split()]
TOKEN = re.compile(r"\s*(\d+'[bhd][0-9a-fA-FxzXZ_]+|\d+|[A-Za-z_][\w$]*|&&|\|\||==|!=|~\^|\^~|<=|[-~!&|^?:(){}\[\]@,;.=#+*<>])")


def tokens(path):
    text = open(path, encoding="utf-8").read()
    for name, wrong, right in SLIPS:
        if path.endswith(name):
            if text.count(wrong) != 1:
                raise SystemExit("%s has changed: look at SLIPS again" % path)
            text = text.replace(wrong, right)
    text = re.sub(r"//[^\n]*|/\*.*?\*/|\(\*.*?\*\)", "", text, flags=re.S)
    macros, lines, keep = {}, [], []            # `keep`: is this part of an `ifdef wanted, and was one before it
    for line in text.split("\n"):
        word = line.split()
        if word and word[0] == "`ifdef":
            keep.append((word[1] == "ICARUS", word[1] == "ICARUS"))
        elif word and word[0] in ("`elsif", "`else"):
            wanted = word[0] == "`else" and not keep[-1][1]
            keep[-1] = (wanted, wanted or keep[-1][1])
        elif word and word[0] == "`endif":
            keep.pop()
        elif not all(k for k, _ in keep):
            continue
        elif word and word[0] == "`define":
            macros[word[1]] = " ".join(word[2:])
        elif word and word[0] == "`timescale":
            continue
        else:
            lines.append(re.sub(r"`(\w+)", lambda m: macros[m[1]], line))
    text, at, out = "\n".join(lines), 0, []
    while text[at:].strip():
        m = TOKEN.match(text, at)
        if not m:
            raise SystemExit("%s: can't read %r" % (path, text[at:at + 60]))
        out.append(m[1])
        at = m.end()
    return out


class Parser:
    def __init__(self, toks):
        self.t, self.i, self.modules = toks, 0, {}

    def peek(self, k=0):
        return self.t[self.i + k] if self.i + k < len(self.t) else None

    def next(self, want=None):
        x = self.t[self.i]
        if want and x != want:
            raise SystemExit("wanted %s, got %s near %s" % (want, x, " ".join(self.t[self.i - 12:self.i + 8])))
        self.i += 1
        return x

    def file(self):
        while self.peek():
            self.next("module")
            self.module()

    def module(self):
        name, ports = self.next(), []
        if self.peek() == "(":
            self.next()
            while self.peek() != ")":
                x = self.next()
                if x != ",":
                    ports.append(x)
            self.next()
        self.next(";")
        m = dict(name=name, ports=ports, wires={}, tri1=set(), items=[], always=False)
        while self.peek() != "endmodule":
            self.item(m)
        self.next()
        self.modules[name] = m

    def range(self):
        if self.peek() != "[":
            return (0, 0)
        self.next()
        hi = int(self.next()); self.next(":"); lo = int(self.next()); self.next("]")
        return (hi, lo)

    def item(self, m):
        x = self.peek()
        if x in ("input", "output", "inout", "wire", "reg", "tri1"):
            self.next()
            if self.peek() in ("wire", "reg"):
                self.next()
            r = self.range()
            while True:
                n = self.next()
                if n not in m["wires"] or r != (0, 0):
                    m["wires"][n] = r
                if x == "tri1":
                    m["tri1"].add(n)
                if self.peek() == "=":
                    self.next()
                    m["items"].append(("assign", ("id", n, None), self.expr(), False))
                if self.next() == ";":
                    return
        if x == "assign":
            self.next()
            slow = self.peek() == "#"
            if slow:
                self.next(); self.next()
            while True:
                left = self.primary(); self.next("=")
                m["items"].append(("assign", left, self.expr(), slow))
                if self.next() == ";":
                    return
        if x in ("always", "initial"):
            m["always"] = True
            self.next()
            depth = 0
            while True:                     # skips the block: these modules are built in
                y = self.next()
                if y == "begin":
                    depth += 1
                if y == "end":
                    depth -= 1
                if depth == 0 and (y == "end" or y == ";") and self.peek() != "else":
                    return
        kind = self.next()
        while True:
            name, r = None, None
            if self.peek() != "(":
                name = self.next()
            if self.peek() == "[":
                r = self.range()
            self.next("(")
            args = []
            while self.peek() != ")":
                if self.peek() == ".":
                    self.next(); port = self.next(); self.next("(")
                    args.append((port, None if self.peek() == ")" else self.expr())); self.next(")")
                else:
                    args.append((None, self.expr()))
                if self.peek() == ",":
                    self.next()
            self.next(")")
            m["items"].append(("inst", kind, name or "%s%d" % (kind, self.i), r, args))
            if self.next() == ";":
                return

    LEVELS = [("||",), ("&&",), ("|",), ("^", "~^", "^~"), ("&",), ("==", "!=")]

    def expr(self):
        c = self.binary(0)
        if self.peek() == "?":
            self.next(); a = self.expr(); self.next(":"); b = self.expr()
            return ("?", c, a, b)
        return c

    def binary(self, k):
        if k == len(self.LEVELS):
            return self.unary()
        a = self.binary(k + 1)
        while self.peek() in self.LEVELS[k]:
            a = (self.next(), a, self.binary(k + 1))
        return a

    def unary(self):
        if self.peek() in ("~", "!"):
            return (self.next(), self.unary())
        if self.peek() in ("&", "|", "^") :
            return ("reduce", self.next(), self.unary())
        return self.primary()

    def primary(self):
        x = self.next()
        if x == "(":
            e = self.expr(); self.next(")")
            return e
        if x == "{":
            if re.fullmatch(r"\d+", self.peek()) and self.peek(1) == "{":
                n = int(self.next()); self.next("{"); e = self.expr(); self.next("}"); self.next("}")
                return ("cat", [e] * n)
            parts = [self.expr()]
            while self.peek() == ",":
                self.next(); parts.append(self.expr())
            self.next("}")
            return ("cat", parts)
        m = re.fullmatch(r"(\d+)'([bhd])(\w+)", x)
        if m:
            n, digits = int(m[1]), m[3].replace("_", "").lower()
            if m[2] == "h":
                digits = "".join(4 * d if d in "xz" else format(int(d, 16), "04b") for d in digits)
            if m[2] == "d":
                digits = format(int(digits), "b")
            return ("const", list(reversed(digits.rjust(n, digits[0] if digits[0] in "xz" else "0")))[:n])
        if re.fullmatch(r"\d+", x):
            return ("const", [str(int(x) >> i & 1) for i in range(32)])
        if self.peek() == "[":
            self.next(); hi = int(self.next()); lo = hi
            if self.peek() == ":":
                self.next(); lo = int(self.next())
            self.next("]")
            return ("id", x, (hi, lo))
        return ("id", x, None)


class Flat:
    def __init__(self, modules):
        self.modules, self.names, self.parent, self.pull = modules, [], [], set()
        self.drivers, self.latches, self.flipflops, self.switches, self.scopes = [], [], [], [], {}

    def net(self, name):
        self.names.append(name)
        self.parent.append(len(self.parent))
        return len(self.parent) - 1

    def root(self, x):
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def join(self, a, b):
        a, b = self.root(a), self.root(b)
        if a != b:
            self.parent[max(a, b)] = min(a, b)

    def lookup(self, scope, name):
        if name not in scope["nets"]:
            r = scope["module"]["wires"].get(name, (0, 0))
            lo, hi = min(r), max(r)
            ids = [self.net("%s%s[%d]" % (scope["path"], name, i) if r != (0, 0) else scope["path"] + name) for i in range(lo, hi + 1)]
            if name in scope["module"]["tri1"]:
                self.pull.update(ids)
            scope["nets"][name] = (lo, ids, r[0] < r[1])
        return scope["nets"][name]

    def bits(self, scope, e):
        """The bits of an expression, lowest first."""
        kind = e[0]
        if kind == "id":
            lo, ids, up = self.lookup(scope, e[1])
            if up:
                raise SystemExit("a range that goes up: " + e[1])
            if e[2] is None:
                return [("n", x) for x in ids]
            hi, low = e[2]
            return [("n", ids[i - lo]) for i in range(low, hi + 1)]
        if kind == "const":
            return [("c", b) for b in e[1]]
        if kind == "cat":
            out = []
            for part in reversed(e[1]):
                out += self.bits(scope, part)
            return out
        if kind == "~":
            return [("~", b) for b in self.bits(scope, e[1])]
        if kind == "!":
            return [("~", self.any(self.bits(scope, e[1])))]
        if kind == "reduce":
            bits = self.bits(scope, e[2])
            out = bits[0]
            for b in bits[1:]:
                out = (e[1], out, b)
            return [out]
        if kind == "?":
            c, a, b = (self.bits(scope, x) for x in e[1:])
            c, n = self.any(c), max(len(a), len(b))
            return [("?", c, x, y) for x, y in zip(self.wide(a, n), self.wide(b, n))]
        a, b = self.bits(scope, e[1]), self.bits(scope, e[2])
        if kind in ("&&", "||"):
            return [("&" if kind == "&&" else "|", self.any(a), self.any(b))]
        n = max(len(a), len(b))
        a, b = self.wide(a, n), self.wide(b, n)
        if kind in ("==", "!="):
            d = self.any([("^", x, y) for x, y in zip(a, b)])
            return [("~", d) if kind == "==" else d]
        if kind in ("~^", "^~"):
            return [("~", ("^", x, y)) for x, y in zip(a, b)]
        return [(kind, x, y) for x, y in zip(a, b)]

    @staticmethod
    def wide(a, n):
        return a + [("c", "0")] * (n - len(a))

    @staticmethod
    def any(bits):
        e = bits[0]
        for b in bits[1:]:
            e = ("|", e, b)
        return e

    def module(self, name, path):
        m = self.modules[name]
        scope = dict(module=m, path=path, nets={})
        self.scopes[path] = scope
        for item in m["items"]:
            if item[0] == "assign":
                left, right = self.bits(scope, item[1]), self.bits(scope, item[2])
                for l, r in zip(left, self.wide(right, len(left))):
                    self.drivers.append((l[1], r, item[3]))
            else:
                self.instance(scope, *item[1:])
        return scope

    def instance(self, scope, kind, name, r, args):
        if kind in IGNORED:
            return
        n = abs(r[0] - r[1]) + 1 if r else 1
        order = (range(n) if not r or r[0] >= r[1] else range(n - 1, -1, -1))
        args = [(p, None if e is None else self.bits(scope, e)) for p, e in args]
        for k in order:
            def part(bits, width):
                if len(bits) == width * n and n > 1:
                    return bits[k * width:(k + 1) * width]
                if len(bits) < width:
                    return self.wide(bits, width)
                return bits[:width]
            path = "%s%s%s." % (scope["path"], name, "[%d]" % k if r else "")
            if kind in GATES:
                self.gate(kind, [part(e, 1)[0] for _, e in args])
                continue
            m = self.modules[kind]
            built = kind in LATCHES or kind in FLIPFLOPS
            child = dict(module=m, path=path, nets={}) if built else self.module(kind, path)
            for i, (port, bits) in enumerate(args):
                if bits is None:
                    continue
                lo, ids, _ = self.lookup(child, port or m["ports"][i])
                for x, b in zip(ids, part(bits, len(ids))):
                    if b[0] == "n":
                        self.join(x, b[1])
                    else:
                        self.drivers.append((x, b, False))
            if built:
                pins = {p: self.lookup(child, p)[1][0] for p in m["ports"]}
                (self.latches if kind in LATCHES else self.flipflops).append((kind, pins, path))

    def gate(self, kind, a):
        z = ("c", "z")
        if kind == "tranif1":
            self.switches.append((a[0][1], a[1][1], a[2]))
            return
        if kind.startswith(("bufif", "notif")):
            v = a[1] if kind[0] == "b" else ("~", a[1])
            e = ("?", a[2], v, z) if kind[-1] == "1" else ("?", a[2], z, v)
        elif kind in ("not", "buf"):
            e = ("~", a[1]) if kind == "not" else a[1]
        else:
            op = {"nor": "|", "or": "|", "and": "&", "nand": "&", "xor": "^", "xnor": "^"}[kind]
            e = a[1]
            for b in a[2:]:
                e = (op, e, b)
            if kind in ("nor", "nand", "xnor"):
                e = ("~", e)
        self.drivers.append((a[0][1], e, False))


def floats(e):
    return e == ("c", "z") or e[0] == "?" and (floats(e[2]) or floats(e[3]))


def used(e, into):
    if e[0] == "n":
        into.add(e[1])
    elif e[0] != "c":
        for x in e[1:]:
            used(x, into)
    return into


def c(e, f):
    if e[0] == "n":
        return "s[%d]" % f(e[1])
    if e[0] == "c":
        return "1" if e[1] == "1" else "0"
    if e[0] == "~":
        return "!%s" % c(e[1], f)
    if e[0] == "?":
        return "(%s?%s:%s)" % tuple(c(x, f) for x in e[1:])
    return "(%s%s%s)" % (c(e[1], f), e[0], c(e[2], f))


def pulls(e, f, to):
    """Whether an expression that may let go drives its net to 0 or to 1."""
    if e == ("c", "z"):
        return "0"
    if e[0] == "?" and floats(e):
        return "(%s?%s:%s)" % (c(e[1], f), pulls(e[2], f, to), pulls(e[3], f, to))
    return c(e, f) if to else c(("~", e), f)


def read(folder):
    parser = Parser([])
    for part in ("Common", "Core6502", "APU"):
        for path in sorted(glob.glob("%s/HDL/%s/*.v" % (folder, part))):
            if "test_design" in path:
                continue
            parser.t, parser.i = tokens(path), 0
            parser.file()
    for name in parser.modules:
        if parser.modules[name]["always"] and name not in LATCHES and name not in FLIPFLOPS:
            raise SystemExit("no model for " + name)
    return parser.modules


def translate(folder, out, all_names=None):
    """Writes the table of gates for second.c."""
    flat = Flat(read(folder))
    put = lambda text: out.write(text + "\n")
    top = flat.module("APU", "")
    # The memory's side of the data pins, and what the console holds at the others.
    outside = {n: flat.net(n) for n in ["ext_e"] + ["ext%d" % i for i in range(8)]}
    pads = flat.lookup(top, "D")[1]
    for i in range(8):
        flat.drivers.append((pads[i], ("?", ("n", outside["ext_e"]), ("n", outside["ext%d" % i]), ("c", "z")), False))
    f, ids = flat.root, {}

    def number(x):
        return ids.setdefault(f(x), len(ids))
    number_of = number
    by_net = {}
    for x, e, slow in flat.drivers:
        by_net.setdefault(f(x), []).append((e, slow))
    pull = {f(x) for x in flat.pull}
    grouped, processes = {}, []
    for a, b, e in flat.switches:
        grouped.setdefault(f(a), []).append((f(b), e))
    inner = {b for v in grouped.values() for b, _ in v} | set(grouped)
    for x, ds in by_net.items():
        if x in inner:
            continue
        slow = any(s for _, s in ds)
        needs = set()
        for e, _ in ds:
            used(e, needs)
        if len(ds) == 1 and not floats(ds[0][0]):
            code = "set(%d,%s);" % (number(x), c(ds[0][0], number))
        else:
            zero = "|".join(pulls(e, number, 0) for e, _ in ds)
            one = "|".join(pulls(e, number, 1) for e, _ in ds)
            rest = "1" if x in pull else "s[%d]" % number(x)
            code = "set(%d,(%s)?0:(%s)?1:%s);" % (number(x), zero, one, rest)
        processes.append((slow, needs, code))
    for a, ends in grouped.items():                 # the side bus and what its switches join to it
        nets, needs = [a] + [b for b, _ in ends], set()
        assert all(x in pull for x in nets)
        zero = {}
        for x in nets:
            for e, _ in by_net.get(x, []):
                used(e, needs)
            zero[x] = "|".join(pulls(e, number, 0) for e, _ in by_net.get(x, [])) or "0"
        code = "{int " + ",".join("z%d=(%s)" % (i, zero[x]) for i, x in enumerate(nets))
        for i, (_, e) in enumerate(ends):
            used(e, needs)
            code += ",e%d=%s" % (i + 1, c(e, number))
        code += ",z=z0" + "".join("|(e%d&z%d)" % (i + 1, i + 1) for i in range(len(ends))) + ";set(%d,!z);" % number(a)
        for i, (b, _) in enumerate(ends):
            code += "set(%d,!(e%d?z:z%d));" % (number(b), i + 1, i + 1)
        processes.append((False, needs, code + "}"))
    held = []
    for kind, pins, path in flat.latches:
        p = {k: "s[%d]" % number(v) for k, v in pins.items()}
        q, nq = number(pins["q"]), number(pins["nq"])
        if kind == "dlatch":
            always = [e for e, _ in by_net.get(f(pins["en"]), [])] == [("c", "1")]
            go, v = p["en"], p["d"]
        elif kind == "AddrBusFF":
            always, go, v = False, "(%s&%s)" % (p["en"], p["phi_load"]), p["val"]
        else:
            always = False
            go = "!%s" % p["phi_keep"] + ("&" + p["en"] if "en" in p else "")
            v = p["d"]
            res = [p[k] for k in ("res", "res1", "res2") if k in p]
            if res:
                go, v = "((%s)|%s)" % (go, "|".join(res)), "(%s&!(%s))" % (v, "|".join(res))
        needs = {x for k, x in pins.items() if k not in ("q", "nq")}
        code = "if(%s){int v=%s;set(%d,v);set(%d,!v);}" % (go, v, q, nq)
        (processes if always else held).append((False, needs, code))
    for kind, pins, path in flat.flipflops:
        r = "|".join("s[%d]" % number(pins[k]) for k in FLIPFLOPS[kind])
        t, q, nq = "s[%d]" % number(pins["s"]), number(pins["q"]), number(pins["nq"])
        needs = {x for k, x in pins.items() if k not in ("q", "nq")}
        code = "{int r=%s,t=%s;if(r|t){set(%d,!r&t);set(%d,r&!t);}else if(!s[%d]&&!s[%d]){set(%d,1);undecided++;}}" % (
            r, t, q, nq, q, nq, nq)
        processes.append((False, needs, code))
    combinational = len(processes)
    processes += held
    users = {}
    for i, (_, needs, _) in enumerate(processes):
        for x in needs:
            users.setdefault(number(x), set()).add(i)
    n = len(ids)
    put("enum { NETS = %d, PROCESSES = %d, FIRST_LATCH = %d };" % (n, len(processes), combinational))
    put("static const char *const net_names[NETS] = {")
    names = {}
    for x, name in enumerate(flat.names):
        if f(x) in ids:
            names.setdefault(ids[f(x)], name)
    put(",".join('"%s"' % names[i] for i in range(n)) + "};")
    start, flat_users = [0], []
    for i in range(n):
        flat_users += sorted(users.get(i, ()))
        start.append(len(flat_users))
    put("static const int first_user[NETS + 1] = {%s};" % ",".join(map(str, start)))
    put("static const int user[] = {%s};" % ",".join(map(str, flat_users)))
    put("static const char is_slow[PROCESSES] = {%s};" % ",".join(str(int(p[0])) for p in processes))
    put("static void evaluate(int p) {\n    switch (p) {")
    for i, (_, _, code) in enumerate(processes):
        put("    case %d: %s break;" % (i, code))
    put("    }\n}")

    def pin(path, name, bit=0):
        return number_of(flat.lookup(flat.scopes[path], name)[1][bit])
    one = lambda what, x: put("static const int %s = %d;" % (what, x))
    many = lambda what, xs: put("static const int %s[] = {%s};" % (what, ",".join(map(str, xs))))
    for what, name in (("clk", "CLK"), ("res", "n_RES"), ("irq", "n_IRQ"), ("nmi", "n_NMI"), ("dbg", "DBG"), ("rw", "RnW"), ("phi2", "PHI2")):
        one(what, pin("", name))
    one("fetches", pin("core.embedded_6502.", "SYNC"))
    one("rdy", pin("core.embedded_6502.", "RDY"))
    one("ext_e", number(outside["ext_e"]))
    many("ext", [number(outside["ext%d" % i]) for i in range(8)])
    many("starts_at_1", [number(pins["nq"]) for _, pins, _ in flat.latches + flat.flipflops])
    many("data", [pin("", "D", i) for i in range(8)])
    many("address", [pin("", "A", i) for i in range(16)])
    assert len(ids) == n, "a pin that nothing uses"
    if all_names:
        with open(all_names, "w") as f:
            for x, name in enumerate(flat.names):
                if flat.root(x) in ids:
                    f.write("%d %s\n" % (ids[flat.root(x)], name))


def ask(folder, cases, jobs, order):
    """{key: (cycles, bytes) or a text that says why not}"""
    rom, found = build.Rom(cases, None), {}
    with tempfile.TemporaryDirectory() as temp:
        with open(os.path.join(temp, "second_net.h"), "w") as f:
            translate(folder, f)
        tool = os.path.join(temp, "second")
        subprocess.run(["cc", "-O2", "-w", "-I", temp, "-o", tool, os.path.join(HERE, "second.c")], check=True)
        listing = os.path.join(temp, "list")
        with open(listing, "w") as f:
            for i, case in enumerate(cases):
                image, names = rom.alone(case, 0)
                with open(os.path.join(temp, "%d.bin" % i), "wb") as g:
                    g.write(image)
                f.write(os.path.join(temp, "%d.bin\n" % i))
        out = subprocess.run([tool, "-", listing, str(jobs), "%x" % names["launch"], "%x" % names["timed"], "400000"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=dict(os.environ, ORDER=str(order)), text=True).stdout
    for line in out.splitlines():
        number, cycles, rest = line.split(None, 2)
        case = cases[int(number)]
        found[case.key] = "stopped " + rest if cycles == "stopped" else (int(cycles), bytes.fromhex(rest)[: case.count])
    return found


def fingerprint(lines):
    """Of the lines of expected.txt that the second chip was compared with."""
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16]


def compared():
    """The tests that a chip answers, and their lines in expected.txt."""
    table = build.read_expected()
    cases = [c for c in build.all_cases(ready=False) if c.source.startswith("chip") and table.get(c.key, (0, None))[1] is not None]
    return cases, table, ["%s|%s|%s|%s" % ((c.key,) + tuple(table[c.key][:2]) + (table[c.key][2].hex(),)) for c in cases]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("checkout")
    parser.add_argument("--jobs", type=int, default=6)
    parser.add_argument("--only", action="append")
    parser.add_argument("--order", type=int, default=1)
    parser.add_argument("--names")
    args = parser.parse_args()
    if args.names:
        with open(os.devnull, "w") as f:
            return translate(args.checkout, f, args.names)
    cases, table, lines = compared()
    print_of = fingerprint(lines)
    if args.only:
        cases = [c for c in cases if any(t in c.key for t in args.only)]
    found, groups, other = ask(args.checkout, cases, args.jobs, args.order), {}, []
    for case in cases:
        _, cycles, want = table[case.key]
        got = found.get(case.key, "doesn't settle")
        same = not isinstance(got, str) and got[1] == want and (got[0] == cycles or not case.timed)
        row = groups.setdefault(case.group, [0, 0])
        row[0] += same
        row[1] += 1
        if not same:
            other.append("%s|%s" % (case.key, got if isinstance(got, str) else "%d|%s" % (got[0], got[1].hex().upper())))
    total = [sum(r[i] for r in groups.values()) for i in (0, 1)]
    text = ["# The CPU ROM's tests on the 2A03 of emu-russia/breaks at %s." % COMMIT,
            "# Compared with the lines %s of expected.txt. %d of %d tests give the same bytes in the same time." % (print_of, *total)]
    text += ["# %-20s %4d of %4d" % (g, *r) for g, r in groups.items()] + other
    print("\n".join(text))
    if not args.only and args.order == 1:
        with open(RESULT, "w") as f:
            f.write("\n".join(text) + "\n")


if __name__ == "__main__":
    main()
