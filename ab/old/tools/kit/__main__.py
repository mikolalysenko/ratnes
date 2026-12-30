"""Looks at a game with the kit. An IMAGE is FILE.nes, a zip with one image, or FILE.zip:MEMBER.

  python3 -m tools.kit info IMAGE                  board, sizes, vectors, checksum, loops that look like waits
  python3 -m tools.kit list IMAGE [--out FILE]     the code as a listing, with jump tables followed
  python3 -m tools.kit refs IMAGE ADDR[-ADDR]..    the instructions that may read or write these bytes
  python3 -m tools.kit pads IN [OUT]               what a movie holds, or the movie in another form (by the suffix)
  python3 -m tools.kit game PROFILE [IMAGE]        checks a profile and prints what it says
  python3 -m tools.kit when PROFILE TRACE          the first frame in which each goal holds in a trace of the RAM
  python3 -m tools.kit check FOLDER [IMAGE] [NAME..]  runs the checks of a game, such as games/example; without an
                                                   IMAGE it lists them. --all runs the slow ones too
  python3 -m tools.kit header                      writes tools/kit/cpu6502.h and known.h anew

list and refs take --profile FILE for names, --from BB:AAAA for code that nothing leads to, --cover FILE for places
that a run has shown to be code (one BB:AAAA to a line, as tools/banked writes them), --table BB:AAAA=N for a jump table
whose length isn't found, and --unofficial to follow unofficial opcodes. refs takes --stores FILE, what
tools/writers/writers.py --save has written: then a store is listed only if it can reach the byte, also through a
pointer. A listing is a guess about what is code, good for reading; it proves nothing.

A TRACE has 2,048 bytes of RAM for each frame, as tools/clocked, tools/lift/exact and tools/compare write it, also
packed with gzip. when --show NAME,NAME.. prints these bytes of the profile each time that one of them changes.
"""
import argparse
import gzip
import json
import os
import sys

from tools.kit import boards, checks, console, cpu, game, image, lift, listing, pads


def info(args):
    im = image.read(args.image)
    ram = ", ".join("%d KiB %s" % (n // 1024, what) if n >= 1024 else "%d bytes %s" % (n, what)
                    for n, what in ((im.prg_ram, "PRG RAM"), (im.prg_nvram, "PRG RAM with a battery"), (im.chr_ram, "CHR RAM"), (im.chr_nvram, "CHR RAM with a battery")) if n)
    print("name       %s\nsha256     %s" % (im.name, im.sha256))
    print("mapper     %d, submapper %d%s, %s, %s nametables" % (im.mapper, im.submapper, " (by the %s)" % im.named_by if im.named_by else " (NES 2.0)" if im.nes2 else "", im.region, im.mirroring))
    print("sizes      %d KiB PRG ROM, %d KiB CHR ROM%s" % (len(im.prg) // 1024, len(im.chr) // 1024, ", " + ram if ram else ""))
    try:
        b = boards.board(im)
    except boards.Unsupported as e:
        print("board      not in the kit: %s" % e)
        return 0
    word = lambda a: b.byte(b.start, a) | b.byte(b.start, a + 1) << 8
    print("vectors    NMI %04X, reset %04X, IRQ %04X, at power-on" % (word(0xFFFA), word(0xFFFC), word(0xFFFE)))
    for at, kind in sorted(console.loops(lift.Program(im)).items()):
        print("wait       %s  %s" % (b.name(b.offset(b.start, at)), {"flag": "for the blank flag in $2002", "byte": "for a byte of RAM", "idle": "jumps to itself"}[kind]))
    return 0


def covered(b, path):
    """The places in a table of tools/banked, those in ROM."""
    with open(path) as f:
        rows = [line.split()[0] for line in f if line.strip()]
    return [entry(b, r) for r in rows if not r.startswith(("ram:", "wram:"))]


def entry(b, text):
    at = b.parse(text)
    return at, int(text.split(":")[1], 16)


def listed(args):
    """The listing that the options ask for, with the names of memory and of places."""
    im = image.read(args.image)
    g = game.load(args.profile) if args.profile else game.Game({})
    if g.sha256 and g.sha256 != im.sha256:
        raise game.GameError("%s isn't the image of this profile" % args.image)
    b = boards.board(im)
    ways = [entry(b, t) for t in list(g.places) + args.start] + [e for f in args.cover for e in covered(b, f)]
    tables = {b.parse(k): n for k, n in g.writers.get("tables", {}).items()}
    tables.update((b.parse(t.split("=")[0]), int(t.split("=")[1])) for t in args.table)
    names = {a: name + (".%d" % i if len(at) > 1 else "") for name, at in g.names.items() for i, a in enumerate(reversed(at))}
    return listing.Listing(im, ways, tables, args.unofficial), names, {b.parse(k): v for k, v in g.places.items()}


def show_list(args):
    it, names, places = listed(args)
    out = "\n".join(it.lines(names, places)) + "\n"
    if args.out:
        with open(args.out, "w") as f:
            f.write(out)
    else:
        sys.stdout.write(out)
    n = sum(line.op.length for line in it.code.values())
    print("%d instructions, %d bytes of %d; %d bytes of tables; %d places not followed" % (len(it.code), n, len(it.prg), len(it.words), len(it.open)), file=sys.stderr)
    return 0


def show_refs(args):
    it, names, _ = listed(args)
    stores = None
    if args.stores:
        with open(args.stores) as f:
            stores = [(s["place"], s["instruction"], s["how"], [(int(a, 16), int(b, 16)) for a, b in s["addresses"]] or [(0, 0xFFFF)]) for s in json.load(f)["stores"]]
    for part in args.address:
        lo, hi = (int(x, 16) for x in (part.split("-") * 2)[:2])
        for a in range(lo, hi + 1):
            print("%04X %s" % (a, names.get(a, "")))
            for r in it.refs(a):
                if stores is not None and r.access != "r":
                    continue
                line = it.code[r.place]
                print("  %s  %-14s %s%s" % (it.board.name(r.place), cpu.text(line.op.name, line.op.mode, line.value),
                                            {"r": "reads", "w": "writes", "m": "changes"}[r.access], {"": "", "index": ", if the index fits", "pointer": " as a pointer"}[r.how]))
            for place, text, how, spans in stores or ():
                if any(x <= m <= y for x, y in spans for m in ([a + 0x800 * i for i in range(4)] if a < 0x800 else [a])):
                    print("  %-8s %-14s writes, %s" % (place, text, how))
    return 0


def show_pads(args):
    m = pads.read(args.input, args.input_form)
    if args.output:
        pads.write(args.output, m, image.read(args.image) if args.image else None, args.output_form)
        lost = ["%s %s" % kv for kv in m.head.items() if kv[0].startswith("power-on.") and kv[1] not in ("0", "fill:00")]
        if lost and (args.output_form or args.output).endswith((".pad", ".pads", ".raw1", ".raw2")):
            print("kit: the file doesn't say %s" % ", ".join(lost), file=sys.stderr)
        return 0
    last = max((i for i, p in enumerate(m.pads) if p != (0, 0)), default=-1)
    print("%d frames, last input in frame %d%s" % (len(m.pads), last, "; %d changes within frames" % len(m.events) if m.events else ""))
    for k, v in m.head.items():
        print("%s %s" % (k, v))
    start = 0
    for i in range(1, len(m.pads) + 1):
        if args.runs and (i == len(m.pads) or m.pads[i] != m.pads[start]):
            print("%7d %5d  %s  %s" % (start, i - start, pads.show(m.pads[start][0]), pads.show(m.pads[start][1])))
            start = i
    return 0


def show_game(args):
    g = game.load(args.profile)
    if args.image:
        im = g.image(args.image)
        b = boards.board(im)
        code = listing.Listing(im, [entry(b, t) for t in g.places]).code
        for text in g.places:
            if not code[b.parse(text)].op.official:
                raise game.GameError("%s isn't code" % text)
    print(g.title or "(no title)")
    for name, at in g.names.items():
        print("byte  %-12s %s" % (name, "+".join("%04X" % a for a in at)))
    for goal in g.goals:
        print("goal  %-12s ratnes search IMAGE %s" % (goal, " ".join(g.search(goal))))
    return 0


def show_when(args):
    g = game.load(args.profile)
    with (gzip.open if args.trace.endswith(".gz") else open)(args.trace, "rb") as f:
        data = f.read()
    if not data or len(data) % 0x800:
        raise game.GameError("%s isn't a trace: %d bytes, not a multiple of 2,048" % (args.trace, len(data)))
    rows = [data[i:i + 0x800] for i in range(0, len(data), 0x800)]
    names, last = args.show.split(",") if args.show else [], None
    for i, ram in enumerate(rows if names else ()):
        now = ["%s=%0*X" % (n, 2 * len(g.cells(n)), g.value(n, ram)) for n in names]
        if now != last:
            print("frame %-7d %s" % (i, " ".join(now)))
        last = now
    for goal in g.goals:
        first = next((i for i, ram in enumerate(rows) if g.done(goal, ram)), None)
        print("goal %-12s %s" % (goal, "never" if first is None else "first holds in frame %d" % first))
    for c in g.avoid:
        first = next((i for i, ram in enumerate(rows) if game.holds(c, ram)), None)
        print("avoid %-11s %s" % (game.show(c), "never happens" if first is None else "happens first in frame %d" % first))
    print("%d frames, counted from 0" % len(rows))
    return 0


def show_check(args):
    folder = checks.load(args.folder)
    if not args.image:
        for c in folder.checks.values():
            print("%-10s %s%s\n%10s expects %s" % (c.name, c.says, " (slow)" if c.slow else "", "", checks.show(c.expect)))
        return 0
    states = []
    for name, state, text in checks.run(folder, folder.game.image(args.image), args.name, args.all):
        print("%-8s %-10s %s" % (state, name, text), flush=True)
        states.append(state)
    return 1 if "failed" in states else 0 if "passed" in states else 2


def write_header(args):
    for name, text in (("cpu6502.h", cpu.header()), ("known.h", image.known_header())):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), name), "w") as f:
            f.write(text)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python3 -m tools.kit", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="what", metavar="COMMAND")
    sub.required = True
    p = sub.add_parser("info")
    p.add_argument("image")
    p.set_defaults(run=info)
    for name, run in (("list", show_list), ("refs", show_refs)):
        p = sub.add_parser(name)
        p.add_argument("image")
        if name == "refs":
            p.add_argument("address", nargs="+")
            p.add_argument("--stores")
        else:
            p.add_argument("--out")
        p.add_argument("--profile")
        p.add_argument("--from", dest="start", action="append", default=[])
        p.add_argument("--cover", action="append", default=[])
        p.add_argument("--table", action="append", default=[])
        p.add_argument("--unofficial", action="store_true")
        p.set_defaults(run=run)
    p = sub.add_parser("pads")
    p.add_argument("input")
    p.add_argument("output", nargs="?")
    p.add_argument("--image", help="is named in the movie that is written")
    p.add_argument("--input-form", help="a suffix like .pads, if the file is named otherwise")
    p.add_argument("--output-form")
    p.add_argument("--runs", action="store_true", help="also print the buttons, one line for each change")
    p.set_defaults(run=show_pads)
    p = sub.add_parser("game")
    p.add_argument("profile")
    p.add_argument("image", nargs="?")
    p.set_defaults(run=show_game)
    p = sub.add_parser("when")
    p.add_argument("profile")
    p.add_argument("trace")
    p.add_argument("--show")
    p.set_defaults(run=show_when)
    p = sub.add_parser("check")
    p.add_argument("folder")
    p.add_argument("image", nargs="?")
    p.add_argument("name", nargs="*")
    p.add_argument("--all", action="store_true", help="the slow ones too")
    p.set_defaults(run=show_check)
    p = sub.add_parser("header")
    p.set_defaults(run=write_header)
    args = ap.parse_args(argv)
    try:
        return args.run(args)
    except (ValueError, OSError, KeyError) as e:
        print("kit: %s" % (e if not isinstance(e, KeyError) else "missing %s" % e), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
