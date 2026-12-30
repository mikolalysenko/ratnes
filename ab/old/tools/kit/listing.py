"""The code of a game as a listing, and which instructions name a byte: for reading, not for proving.

Follows the program from its vectors, the one for IRQ only if a CLI, a BRK or the board makes use of it. Where a jump goes through a table it looks for the usual ways to write that:

    JSR through; .word a, b, c        a routine that takes its return address off the stack and jumps on
    LDA hi,X; PHA; LDA lo,X; PHA; RTS             the entries are one less than where they lead
    LDA lo,X; STA p; LDA hi,X; STA p+1; JMP (p)   also with INX or INY between, and one table of words

Behind a branch that is always taken, as in LDA #0; BEQ, nothing is taken for code unless something else leads there.

A table ends where the code begins that it leads to, at the first entry that can't be an address, or after as many
entries as `tables` says. A jump into a bank that isn't known here is noted in `open`, and so is everything else that
isn't followed; name such places in `entries`. tools/writers follows the same code with what the registers can hold,
which takes minutes instead of a moment and says which addresses a store can reach.

    it = Listing(image.read("game.nes"))
    print("\n".join(it.lines()))
    it.refs(0x10)                    # [Ref(place, access, how)]
"""
import re
from typing import NamedTuple

from tools.kit import boards, cpu

MOST = 256              # entries of a table
_LOAD = b"[\xBD\xB9](..)"
_PUSHED = re.compile(_LOAD + b"\x48" + _LOAD + b"\x48\\Z", re.S)
_STORED = re.compile(b"(?=" + _LOAD + b"(?:\x85(.)|\x8D(..))([\xC8\xE8]?)" + _LOAD + b"(?:\x85(.)|\x8D(..)))", re.S)    # may overlap


class Line(NamedTuple):
    addr: int           # where the processor sees it
    op: cpu.Op
    value: object       # the operand, None if there is none


class Ref(NamedTuple):
    place: int
    access: str         # "r", "w" or "m"
    how: str            # "" if the instruction names the byte, "index" if an index may lead there, or "pointer"


class Listing:
    def __init__(self, image, entries=(), tables=None, unofficial=False):
        """`entries` are (place, address) beside the vectors; `tables` {place of the jump: number of entries}. Without
        `unofficial` an unofficial opcode is taken for a sign that this isn't code."""
        self.image, self.board = image, boards.board(image)
        self.prg, self.given, self.unofficial = image.prg, tables or {}, unofficial
        self.code = {}          # place -> Line
        self.into = {}          # place -> {(place it is reached from, "call", "jump", "branch" or "table")}
        self.words = {}         # place of a table's byte -> (first place, what it is)
        self.open = {}          # place -> why the code isn't followed there
        self.takers = set()     # places of a JMP () that goes on through the words behind a call
        self.sure = {}          # place of a branch that is always taken -> (place, address) behind it
        self.todo = []
        self.vector(0xFFFC, "reset", self.board.powers())
        # Where all 32 KiB are switched at once each bank needs its own handler; else it stands in the fixed bank.
        whole = self.board.powers() if self.board.unit == 0x8000 else []
        self.vector(0xFFFA, "NMI", whole)
        for p, a in entries:
            self.go(p, a, a, "given")
        self.follow()
        if self.board.irq or any(line.op.name in ("CLI", "BRK") for line in self.code.values()):
            self.vector(0xFFFE, "IRQ", whole)
            self.follow()

    def vector(self, at, name, states):
        b = self.board
        for s in [b.start] + states:
            lo, hi = b.offset(s, at), b.offset(s, at + 1)
            if lo is None or hi is None:
                continue
            to = self.prg[lo] | self.prg[hi] << 8
            there = b.offset(s, to) if name == "reset" and s == b.start else None
            if there is not None:           # the banks are still those of the power-on
                self.into.setdefault(there, set()).add((lo, name))
                self.todo.append((there, to))
            elif self.go(lo, at, to, name) is None and s == b.start:
                self.open[lo] = "%s to $%04X, %s" % (name, to, "in a bank that isn't known here" if to >= 0x8000 else "not in ROM")

    # --- where an address is

    def where(self, place, addr, to):
        """The place that `to` stands for in code at `place`, which runs at `addr`; None if the bank isn't known."""
        b = self.board
        if to < 0x8000:
            return None
        size = b.bank(b.start, addr)[1]
        if addr // size == to // size:
            return (place + to - addr) % b.size
        at = b.offset(b.start, to)
        return at if at is not None and (at // b.unit, to - at % b.unit) in b.standing else None

    def go(self, place, addr, to, how):
        """Notes a way from `place` to the address `to`."""
        at = self.where(place, addr, to)
        if at is None:
            if how not in ("NMI", "IRQ", "reset"):
                self.open[place] = "%s $%04X, %s" % (how, to, "in a bank that isn't known here" if to >= 0x8000 else "not in ROM")
            return None
        self.into.setdefault(at, set()).add((place, how))
        self.todo.append((at, to))
        if at in self.sure:             # another way leads to it, with other flags
            self.todo.append(self.sure.pop(at))
        return at

    # --- following

    def follow(self):
        while self.todo:
            p, a = self.todo.pop()
            before = None
            while p not in self.code:
                op = cpu.OPS[self.prg[p]] if p < len(self.prg) else None
                if op is None or a + op.length > 0x10000 or p + op.length > len(self.prg):
                    self.open[p] = "runs over the end of the bank"
                    break
                if not op.official and (op.name == "JAM" or not self.unofficial):
                    self.open[p] = "unofficial opcode %02X" % op.code
                    break
                v = cpu.operand(op, a, self.prg[p + 1:p + op.length])
                self.code[p] = Line(a, op, v)
                if before and op.mode == "rel" and p not in self.into and _always(*before, op.name):
                    self.sure[p] = p + 2, a + 2
                    self.go(p, a, v, "branch")
                    break
                if not self.next(p, a, op, v):
                    break
                before = op, v
                p, a = p + op.length, a + op.length

    def next(self, p, a, op, v):
        """Follows where an instruction leads beside the next one; says whether it goes on there."""
        if op.mode == "rel":
            self.go(p, a, v, "branch")
        elif op.name == "JSR":
            to = self.go(p, a, v, "call")
            kind = to is not None and self.taker(to, v)
            if kind == "data" and not self.near(p, a):
                self.open[p] = "the routine takes its return address: what is behind the call isn't followed"
            elif kind:
                self.table(p, a, p + 3, p + 4, 2, kind == "pushed")
            return not kind
        elif op.name == "JMP" and op.mode == "abs":
            self.go(p, a, v, "jump")
        elif op.name == "JMP":
            self.through(p, a, v)
        elif op.name == "RTS":
            m = _PUSHED.search(self.prg[max(p - 8, 0):p])
            if m:
                self.pair(p, a, *(int.from_bytes(t, "little") for t in m.groups()[::-1]), 1)
        return op.name not in ("JMP", "RTS", "RTI", "BRK")

    def near(self, p, a):
        """Whether what stands behind a call reads as addresses, the lowest of which is a little further on."""
        low, n = 0x10000, 0
        while n < MOST and a + 3 + 2 * n < low:
            t = int.from_bytes(self.prg[p + 3 + 2 * n:p + 5 + 2 * n], "little")
            if self.where(p, a, t) is None:
                return False
            low, n = min(low, t) if t > a else low, n + 1
        return low < 0x10000 and low - (a + 3 + 2 * n) < 16

    def taker(self, p, a):
        """What a routine does with its return address: None, "table" if it jumps through a pointer then, "pushed" if it
        pushes two bytes from behind the call and returns to them, or "data"."""
        depth = pulled = pushed = 0
        last = None
        for _ in range(40):
            op = cpu.OPS[self.prg[p]]
            pushed += op.name == "PHA" and last is not None and last.mode == "izy"
            last = op
            if not op.official or op.mode == "rel" or op.name in ("JSR", "RTI", "BRK", "TXS"):
                return "data" if pulled else None
            depth += {"PHA": 1, "PHP": 1, "PLA": -1, "PLP": -1}.get(op.name, 0)
            pulled = pulled or depth < 0
            if pulled and op.mode == "ind":
                self.takers.add(p)
                self.open.pop(p, None)
            if op.name == "RTS" or op.mode == "ind":
                return None if not pulled else "table" if op.mode == "ind" else "pushed" if pushed == 2 else "data"
            if op.name == "JMP":
                to = cpu.operand(op, a, self.prg[p + 1:p + 3])
                p, a = self.where(p, a, to), to
                if p is None:
                    return "data" if pulled else None
            else:
                p, a = (p + op.length) % len(self.prg), a + op.length
        return "data" if pulled else None

    def through(self, p, a, v):
        """JMP (v): looks for the loads that made the pointer."""
        found = None
        for m in _STORED.finditer(self.prg[max(p - 40, 0):p]):
            t1, z1, w1, step, t2, z2, w2 = (None if g is None else int.from_bytes(g, "little") for g in m.groups())
            one, two = z1 if w1 is None else w1, z2 if w2 is None else w2
            t2 += step > 0
            if (one, two) == (v, v + 1):
                found = t1, t2
            elif (one, two) == (v + 1, v):
                found = t2, t1
        if found:
            self.pair(p, a, *found, 0)
        elif p not in self.takers:
            self.open[p] = "jumps through $%04X" % v

    def pair(self, p, a, lo, hi, more):
        """A table given by the addresses of its low and its high bytes."""
        at, up = self.where(p, a, lo), self.where(p, a, hi)
        if at is None or up is None:
            self.open[p] = "a table at $%04X, not in a known bank" % lo
        else:
            self.table(p, a, at, up, 2 if abs(lo - hi) == 1 else 1, more)

    def entry(self, p, a, lo, hi, more):
        """Whether two bytes can be an entry: not code themselves, and the address of a place that is known."""
        return lo not in self.code and hi not in self.code and self.where(p, a, (self.prg[lo] | self.prg[hi] << 8) + more & 0xFFFF) is not None

    def table(self, p, a, lo, hi, step, more):
        """Follows the entries of a table: byte `lo` + `step` * i with byte `hi` + `step` * i, and `more` on top."""
        most = self.given.get(p, MOST if step == 2 else min(MOST, abs(lo - hi)))
        first, n = min(lo, hi), 0
        end = len(self.prg)
        if p not in self.given and not self.entry(p, a, lo, hi, more):      # often no case has the number 0
            n = 1
        skipped = n
        while n < most and max(lo, hi) + step * n < len(self.prg):
            here = lo + step * n, hi + step * n
            if p not in self.given and (min(here) >= end or not self.entry(p, a, *here, more)):
                break
            to = (self.prg[here[0]] | self.prg[here[1]] << 8) + more & 0xFFFF
            at = self.where(p, a, to)
            for h in here:
                self.words[h] = first, "entry %d of %s" % (n, self.board.name(p))
            if at is not None:
                self.go(p, a, to, "table")
                end = min(end, at) if at > first else end
            n += 1
        if n == skipped:
            self.open[p] = "a table without an entry that can be followed"

    # --- what is printed

    def lines(self, names=None, places=None, bytes_=True):
        """The listing. `names` is {address: name} for memory, `places` {place: words} for the code."""
        names, places, b, p = names or {}, places or {}, self.board, 0
        while p < len(self.prg):
            if p in self.code:
                a, op, v = self.code[p]
                ways = sorted(self.into.get(p, ()))
                if ways and any(w[1] != "branch" for w in ways) or p in places:
                    who = ["%s %s" % (how, b.name(q)) for q, how in ways if how not in ("branch", "given")]
                    yield ""
                    yield "; %s" % " ".join(filter(None, [places.get(p), "<- " + ", ".join(who[:8]) + (" and %d more" % (len(who) - 8) if len(who) > 8 else "") if who else ""]))
                note = [names[v]] if op.access and v in names else []
                if op.mode in ("abs", "rel", "ind") and not op.access and v is not None and op.mode != "ind":
                    to = self.where(p, a, v)
                    note += [places[to]] if to in places else []
                note += [self.open[p]] if p in self.open else []
                raw = self.prg[p:p + op.length].hex(" ").upper() if bytes_ else ""
                yield ("%s%s %-9s %-14s%s" % (b.name(p), ">" if any(w[1] == "branch" for w in ways) else " ", raw, cpu.text(op.name, op.mode, v),
                                              "; " + "; ".join(note) if note else "")).rstrip()
                p += op.length
                if op.name in ("RTS", "RTI", "JMP") and p not in self.into:
                    yield ""
            else:
                q = p
                while q < len(self.prg) and q not in self.code and q - p < 16 and (q in self.words) == (p in self.words) and (q == p or q not in self.open):
                    q += 1
                raw = self.prg[p:q]
                if len(set(raw)) == 1 and p not in self.words:      # a run of one byte is said once
                    while q < len(self.prg) and q not in self.code and q not in self.words and self.prg[q] == raw[0]:
                        q += 1
                what = self.words[p][1] if p in self.words else self.open.get(p, "")
                yield ("%s  %s%s" % (b.name(p), "%d times %02X" % (q - p, raw[0]) if q - p > 16 else ".byte " + raw.hex(" ").upper(),
                                     "    ; " + what if what else ""))
                p = q

    def refs(self, addr):
        """The instructions that may read or write a byte of memory, those that name it first. Those that go through a
        pointer could reach anything and are left out, but for the pointer's own two bytes."""
        cell, out = _fold(addr), []
        same = range(cell, 0x2000, 0x800) if cell < 0x2000 else range(cell, 0x4000, 8) if cell < 0x4000 else [cell]
        for p, (_, op, v) in self.code.items():
            if not op.access and op.mode != "ind":
                continue
            if op.mode in ("zp", "abs"):
                if _fold(v) == cell:
                    out.append(Ref(p, op.access, ""))
            elif op.mode in ("izy", "ind"):
                if cell in (_fold(v), v & 0xFF00 | v + 1 & 0xFF):
                    out.append(Ref(p, "r", "pointer"))
            elif op.mode in ("zpx", "zpy", "izx"):
                if cell < 0x100:
                    out.append(Ref(p, "r" if op.mode == "izx" else op.access, "index"))
            elif any(v <= a < v + 0x100 for a in same):
                out.append(Ref(p, op.access, "index"))
        return sorted(out, key=lambda r: (("", "pointer", "index").index(r.how), r.place))


def _always(op, v, branch):
    """Whether a branch is always taken right behind this instruction."""
    if op.mode == "imm" and op.name in ("LDA", "LDX", "LDY"):
        return branch == ("BEQ" if v == 0 else "BNE") or branch == ("BMI" if v & 0x80 else "BPL")
    return (op.name, branch) in (("CLC", "BCC"), ("SEC", "BCS"), ("CLV", "BVC"))


def _fold(a):
    """The RAM's and the PPU's mirrors as one address."""
    return a & 0x7FF if a < 0x2000 else a & 0x2007 if a < 0x4000 else a
