#!/usr/bin/env python3
"""Every instruction of an NROM or MMC1 game that can write memory, with the addresses it can reach.

  writers.py IMAGE [--config FILE] [--cover FILE]... [--writers FILE]... [--reach LO-HI[,LO-HI]..]...
             [--out FILE] [--save FILE] [--quiet]

The tool follows the code from the vectors (engine.py says how) and prints one line for each store:

  place   instruction   how   addresses   index and pointers   seen

`how` says what the addresses rest on:
  fixed     the instruction names the address
  index     proved: the index can only have the values shown
  pointer   proved: the pointer can only have the values shown (or its high byte), with the index shown
  any       the index can be anything as far as the tool knows: base + 00-FF
  unknown   the pointer can be anything
  +claims   follows only if the config's claims hold; the first line for the place is what holds without
"Proved" means by the rules of this tool, and under what the section TAKEN lists; the section STOPS
lists the paths that were not followed, where the lists would lack a store if the path is real.

--cover and --writers take the tables that tools/banked writes for a run. Each address that a run has
seen a store reach is shown as `seen`. An instruction that ran but isn't in the list, or a store that
went elsewhere than the list says, is a fault of this tool or of its config: it is reported under
FAULTS, and the exit status is 1. --reach lists the stores that can reach a region.

The config is JSON; every key is optional. Places are BB:AAAA (bank, address) or wram:AAAA.
  "start":  "fixed"        at power-on the last bank is at $C000 (else every mapping is tried)
  "copies": [{"from": "BB:AAAA", "to": "AAAA", "length": "NNNN"}]
                           code that the game copies to cartridge RAM and runs there
  "tables": {"BB:AAAA": N} number of entries of the jump table that is read at this place: the call of
                           the routine that reads the table behind it, or else the jump
  "jumps":  {"BB:AAAA": ["AAAA", ..]}   the targets of a computed jump
  "nmi":    "known"        NMI goes on only where a value stored in $2000 surely has bit 7 set
  "same_bank": ["BB:AAAA"] routines, or single calls of one, that come back with the banks as they were; a
                           way back with others mapped is not followed
  "claims": {"AAAA": "00-0F 20"}        the values that a RAM cell has at any time; the section CLAIMS
                           lists the stores that may break one, each of which needs a reason
"""
import argparse
import json
import sys

from domain import ANY, show
from engine import settle, span
from image import Image, text


def load(path, config):
    with open(path, "rb") as f:
        data = f.read()
    copies = [(int(c["from"].split(":")[0], 16), int(c["from"].split(":")[1], 16), int(c["to"], 16), int(c["length"], 16))
              for c in config.get("copies", ())]
    im = Image(data, copies)
    cfg = {"tables": {im.parse(k): v for k, v in config.get("tables", {}).items()},
           "jumps": {im.parse(k): [int(a, 16) for a in v] for k, v in config.get("jumps", {}).items()},
           "nmi": config.get("nmi"), "same_bank": {im.parse(k) for k in config.get("same_bank", ())}, "claims": {}}
    if config.get("start") == "fixed":
        cfg["start"] = [m for m in im.maps() if m[0] == 3][:1 if im.mapper == 0 else None]
    for k, v in config.get("claims", {}).items():
        s = 0
        for part in v.split():
            lo, hi = (int(x, 16) for x in (part.split("-") * 2)[:2])
            s |= (1 << hi + 1) - (1 << lo)
        cfg["claims"][int(k, 16)] = s
    return im, cfg


def runs(mask, most=6):
    r = ["%04X" % a if a == b else "%04X-%04X" % (a, b) for a, b in span(mask)]
    return " ".join(r[:most]) + (" .. %s (%d runs)" % (r[-1], len(r)) if len(r) > most else "")


def how(s):
    """What the addresses of a store rest on."""
    mode = s.ins[1]
    if mode in ("zp", "abs"):
        return "fixed"
    if s.wild:
        return "unknown"
    if mode in ("izy", "izx"):
        return "pointer"
    return "any" if s.index == ANY else "index"


def detail(s):
    mode = s.ins[1]
    if mode in ("zp", "abs"):
        return ""
    out = "%s %s" % ("X" if mode in ("zpx", "abx", "izx") else "Y", show(s.index))
    if mode in ("izy", "izx") and not s.wild and s.pointers:
        ps = sorted(s.pointers)
        out += "; pointers " + " ".join("%04X" % p for p in ps[:8]) + (" .. %04X (%d)" % (ps[-1], len(ps)) if len(ps) > 8 else "")
    return out


class Seen:
    """What runs have shown: executed places, and lowest and highest address of each store."""

    def __init__(self, im, covers, writers):
        self.ran, self.wrote = {}, {}
        for path in covers:
            for row in self.rows(path):
                p = im.parse(row[0]) if not row[0].startswith("ram:") else row[0]
                self.ran[p] = self.ran.get(p, 0) + int(row[1])
        for path in writers:
            for row in self.rows(path):
                p = im.parse(row[0]) if not row[0].startswith("ram:") else row[0]
                lo, hi = (int(x, 16) for x in row[1].split("-"))
                a, b, n = self.wrote.get(p, (lo, hi, 0))
                self.wrote[p] = min(a, lo), max(b, hi), n + int(row[2])

    @staticmethod
    def rows(path):
        with open(path) as f:
            return [line.split() for line in f if line.strip()]

    def faults(self, im, an):
        name = lambda p: p if isinstance(p, str) else im.name(p)
        for p in sorted(self.ran, key=str):
            if p not in an.code:
                yield "%s ran and is not in the list of instructions" % name(p)
        for p, (lo, hi, _) in sorted(self.wrote.items(), key=str):
            s = an.stores.get(p)
            if s is None:
                yield "%s stored and is not in the list of stores" % name(p)
            elif not s.mask >> lo & 1 or not s.mask >> hi & 1:
                yield "%s stored at %04X-%04X, the list has %s" % (name(p), lo, hi, runs(s.mask))

    def of(self, p):
        w = self.wrote.get(p)
        return "seen %s %d times" % (runs(1 << w[0]) if w[0] == w[1] else "%04X-%04X" % w[:2], w[2]) if w else "ran, no store" if p in self.ran else "not seen"


def line(im, p, s, seen=None, mark=""):
    rest = [x for x in (detail(s), seen) if x]
    return "%-10s %-13s %-8s %s%s" % (im.name(p), text(s.ins), how(s) + mark, runs(s.mask), "   | " + "   | ".join(rest) if rest else "")


def depth(an):
    """The most bytes that can be on the stack at a time; or, if calls can go in a circle, the routines in it."""
    best, on = {}, []

    def deep(fr):
        if fr.id in best:
            return best[fr.id]
        if fr.id in on:
            return [an.byid[i] for i in on[on.index(fr.id):]] + [fr]
        on.append(fr.id)
        most = max([key[3] for key in fr.states] + [0])
        for (_, i), n in fr.calls.items():
            d = deep(an.byid[i])
            if isinstance(d, list):
                most = d
                break
            most = max(most, n + d)
        on.pop()
        best[fr.id] = most
        return most
    sys.setrecursionlimit(10000)
    tops = [deep(fr) for fr in an.byid if fr.kind == "reset"]
    return next((t for t in tops if isinstance(t, list)), max([t for t in tops if not isinstance(t, list)] + [0]))


def report(im, an, sharp, seen, reach, out):
    faults = list(seen.faults(im, an)) if seen else []
    kinds = {}
    for s in an.stores.values():
        kinds[how(s)] = kinds.get(how(s), 0) + 1
    out("%d instructions, %d stores: %s; %d places that push" % (
        len(an.code), len(an.stores), ", ".join("%d %s" % (kinds.get(k, 0), k) for k in ("fixed", "index", "pointer", "any", "unknown")),
        len(an.pushes)))
    d = depth(an)
    if isinstance(d, list):
        out("stack: no bound, these can call each other in a circle: " + " > ".join(im.name(f.place) + (" (NMI)" if f.kind == "nmi" else "") for f in d))
    else:
        out("stack: at most %d bytes at a time" % d)
    if seen:
        out("runs: %d instructions and %d stores seen; missing here or going elsewhere: %d" % (len(seen.ran), len(seen.wrote), len(faults)))

    def one(p):
        s = an.stores[p]
        out(line(im, p, s, seen and seen.of(p)))
        t = sharp.stores.get(p) if sharp else None
        if t is not None and (t.mask != s.mask or t.wild != s.wild):
            out(line(im, p, t, None, "+claims"))
    out("\nSTORES")
    for p in sorted(an.stores):
        one(p)
    for lo, hi in reach:
        want = (1 << hi + 1) - (1 << lo)
        if hi < 0x2000:         # the RAM's mirrors
            want |= want << 0x800 | want << 0x1000 | want << 0x1800
            want &= (1 << 0x2000) - 1
        hits = [p for p in sorted(an.stores) if an.stores[p].mask & want]
        out("\nREACH %04X-%04X: %d stores" % (lo, hi, len(hits)))
        for p in hits:
            one(p)
    out("\nPUSHES")
    out(" ".join(im.name(p) for p in sorted(an.pushes)))
    out("\nTABLES of jumps: entries, how the number is known (index: proved, stated: by the config, rule: code ends it)")
    for p, (n, status, targets, at) in sorted(an.tables.items()):
        out("%-10s %3d %-6s %s" % (im.name(p), n, status, " ".join("%04X" % t for t in targets)))
    out("\nTAKEN: what the lists rest on")
    if im.copies:
        out("the cartridge RAM holds the stated copies wherever code runs from them or reads them")
    out("no store changes a return address on the stack: see the stores that can reach 0100-01FF")
    for kind, places in sorted(an.taken.items()):
        out("%s: %d places\n  %s" % (kind, len(places), " ".join(im.name(p) + ("" if w == {"taken"} else " (%s)" % ", ".join(sorted(w))) for p, w in sorted(places.items()))))
    if an.irq:
        out("IRQ stays off, or its handler changes nothing that the lists use: %s" % " ".join(im.name(p) for p in sorted(an.irq)))
    out("\nSTOPS: paths that were not followed")
    for (p, why), _ in sorted(an.stops.items(), key=lambda x: (x[0][0] is None, x[0])):
        out("%-10s %s%s" % ("-" if p is None else im.name(p), why, "" if not seen or p not in seen.ran else "   | ran"))
    if sharp:
        out("\nCLAIMS: the stores that may break one")
        for p, cells in sorted(sharp.open.items()):
            out("%-10s %-13s %s" % (im.name(p), text(sharp.stores[p].ins), "; ".join("%04X: %s" % (c, show(s)) for c, s in sorted(cells.items()))))
    if faults:
        out("\nFAULTS")
        for f in faults:
            out(f)
    return faults


def save(im, an, seen, path):
    """The lists for other programs: one object for each store, and the places of all instructions."""
    rows = []
    for p, s in sorted(an.stores.items()):
        w = seen.wrote.get(p) if seen else None
        rows.append({"place": im.name(p), "instruction": text(s.ins), "how": how(s), "index": show(s.index),
                     "addresses": [] if s.wild else [["%04X" % a, "%04X" % b] for a, b in span(s.mask)],
                     "seen": ["%04X" % w[0], "%04X" % w[1], w[2]] if w else None})
    with open(path, "w") as f:
        json.dump({"stores": rows, "instructions": [im.name(p) for p in sorted(an.code)]}, f, indent=0)
        f.write("\n")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image")
    ap.add_argument("--config")
    ap.add_argument("--cover", action="append", default=[])
    ap.add_argument("--writers", action="append", default=[])
    ap.add_argument("--reach", action="append", default=[])
    ap.add_argument("--out")
    ap.add_argument("--save")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)
    config = {}
    if args.config:
        with open(args.config) as f:
            config = json.load(f)
    try:
        im, cfg = load(args.image, config)
    except ValueError as e:
        print("writers: " + str(e), file=sys.stderr)
        return 2
    log = None if args.quiet else lambda s: print(s, file=sys.stderr, flush=True)
    an = settle(im, cfg, log=log)
    sharp = settle(im, cfg, plain=False, log=log) if cfg["claims"] else None
    seen = Seen(im, args.cover, args.writers) if args.cover or args.writers else None
    reach = [tuple(int(x, 16) for x in (r.split("-") * 2)[:2]) for part in args.reach for r in part.split(",")]
    f = open(args.out, "w") if args.out else sys.stdout
    faults = report(im, an, sharp, seen, reach, lambda s: print(s, file=f))
    if args.out:
        f.close()
    if args.save:
        save(im, an, seen, args.save)
    return 1 if faults else 0


if __name__ == "__main__":
    sys.exit(main())
