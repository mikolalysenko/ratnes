"""The command line: arguments in, text or JSON out, and the exit code."""
import argparse
import json
import os
import shutil
import sys
import tempfile
import traceback

from . import category as categories
from . import claims, comparison, movies, phases, regions, verdict
from .emulator import Emulator, Unjudged

# How many broken rules, or other findings of one kind, the text output lists. JSON has all.
LISTED = 20


class UsageError(Exception):
    """Something to put right before there can be a verdict."""


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        for path in files_to_read(args):
            check_readable(path)
        emulator = Emulator(find_ratnes(args), args.timeout)
        return args.command(emulator, args)
    except (UsageError, categories.CategoryError) as err:
        print("speedrun: %s" % err, file=sys.stderr)
    except Unjudged as err:
        print("speedrun: ratnes could not judge: %s" % err, file=sys.stderr)
    except Exception:
        # Python would exit with 1, which says REJECTED.
        traceback.print_exc()
    return 2


def parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--ratnes", metavar="PATH", help="the executable (default: $RATNES)")
    common.add_argument("--timeout", metavar="SECONDS", type=positive, default=3600,
                        help="give up on a replay after this long (default: 3600)")
    common.add_argument("--json", action="store_true", help="print JSON")
    top = argparse.ArgumentParser(prog="speedrun", description="Judges speedruns with ratnes: see docs/speedrun.md.")
    commands = top.add_subparsers(dest="name", metavar="COMMAND", required=True)

    one = commands.add_parser("verify", parents=[common], help="judge a run by a category")
    one.set_defaults(command=run_verify)
    one.add_argument("rom", metavar="ROM")
    one.add_argument("movie", metavar="MOVIE")
    one.add_argument("--category", metavar="FILE", required=True)
    one.add_argument("--claim", metavar="TIME", help="m:ss.mmm, seconds, or frames as in 1234f")
    one.add_argument("--tolerance", metavar="FRAMES", type=whole, help="how far off the claim may be (default: 1)")
    receipts = one.add_mutually_exclusive_group()
    receipts.add_argument("--receipt", metavar="FILE", help="write a receipt")
    receipts.add_argument("--check-receipt", metavar="FILE", help="run again and compare with a receipt")

    one = commands.add_parser("phases", parents=[common], help="replay in every power-on state")
    one.set_defaults(command=run_phases)
    one.add_argument("rom", metavar="ROM")
    one.add_argument("movie", metavar="MOVIE")
    one.add_argument("--category", metavar="FILE", required=True)
    one.add_argument("--jobs", metavar="N", type=positive, default=1, help="replays at a time (default: 1)")
    one.add_argument("--all", action="store_true", help="try each RAM fill in each clock phase")

    one = commands.add_parser("compare", parents=[common], help="split times of several movies")
    one.set_defaults(command=run_compare)
    one.add_argument("rom", metavar="ROM")
    one.add_argument("movie", metavar="MOVIE")
    one.add_argument("others", metavar="MOVIE", nargs="+")
    one.add_argument("--category", metavar="FILE", required=True)

    one = commands.add_parser("inputs", parents=[common], help="what is pressed in a movie")
    one.set_defaults(command=run_inputs)
    one.add_argument("movie", metavar="MOVIE")
    one.add_argument("--category", metavar="FILE", help="also check this category's input rules")
    return top


def whole(text):
    if not (text.isascii() and text.isdigit()):
        raise argparse.ArgumentTypeError("'%s' is not a whole number" % text)
    return int(text)


def positive(text):
    if whole(text) == 0:
        raise argparse.ArgumentTypeError("must be at least 1")
    return int(text)


def find_ratnes(args):
    path = args.ratnes or os.environ.get("RATNES")
    if not path:
        raise UsageError("give --ratnes PATH or set RATNES")
    return shutil.which(path) or path


def files_to_read(args):
    return [path for path in [getattr(args, "rom", None), args.movie] + getattr(args, "others", []) if path]


def check_readable(path):
    try:
        with open(path, "rb"):
            pass
    except OSError as err:
        raise UsageError("cannot read %s: %s" % (path, err.strerror))


def show(value):
    print(json.dumps(value, indent=2))


# verify

def run_verify(emulator, args):
    category = categories.load(args.category)
    if args.check_receipt:
        return check_receipt(emulator, args, category)
    if args.claim is not None:
        try:
            claims.parse(args.claim)
        except ValueError as err:
            raise UsageError(str(err))
    receipt = verdict.verify(emulator, args.rom, args.movie, category, args.claim,
                             1 if args.tolerance is None else args.tolerance)
    if args.receipt:
        try:
            with open(args.receipt, "w", encoding="utf-8") as f:
                f.write(json.dumps(receipt, indent=2) + "\n")
        except OSError as err:
            raise UsageError("cannot write the receipt: %s" % err.strerror)
    if args.json:
        show(receipt)
    else:
        print_verdict(receipt)
    return verdict.EXIT[receipt["verdict"]]


def check_receipt(emulator, args, category):
    if args.claim is not None or args.tolerance is not None:
        raise UsageError("--check-receipt takes the claim and the tolerance from the receipt")
    try:
        recorded = verdict.read_receipt(args.check_receipt)
    except OSError as err:
        raise UsageError("cannot read the receipt: %s" % err.strerror)
    except ValueError as err:
        raise UsageError("this is not a receipt that can be checked: %s" % err)
    now = verdict.verify(emulator, args.rom, args.movie, category, recorded["claim"], recorded["tolerance-frames"])
    changed = verdict.differences(recorded, now)
    if args.json:
        show({"matches": not changed, "now": now,
              "differences": [{"value": path, "receipt": old, "now": new} for path, old, new in changed]})
    else:
        print_check(changed)
        print_verdict(now)
    if changed and now["verdict"] != verdict.INCONCLUSIVE:
        return 1
    return verdict.EXIT[now["verdict"]]


def print_check(changed):
    if not changed:
        print("RECEIPT MATCHES: this replay gave every value in it.")
        return
    print("RECEIPT DIFFERS in %s:" % claims.plural(len(changed), "value"))
    for path, old, new in changed[:LISTED]:
        print("  %s: the receipt has %s, this replay gave %s" % (path, cut(old), cut(new)))
    print_rest(changed)
    if {path for path, _, _ in changed} <= {"executable-sha256", "ratnes-version"}:
        print("Only the executable is another one. It gave the same results.")


def cut(value):
    if value is None:
        return "nothing"
    return value if len(value) <= 100 else value[:100] + "..."


def print_rest(found):
    if len(found) > LISTED:
        print("  and %d more (--json has them all)" % (len(found) - LISTED))


def print_verdict(receipt):
    print("%s: %s" % (receipt["verdict"], receipt["category"]))
    interval = receipt["interval"]
    if interval:
        print("time: %s, %s, exactly %s s, from '%s' to '%s'" % (
            interval["time"], claims.plural(interval["frames"], "frame"),
            "%(numerator)d/%(denominator)d" % interval["seconds"], interval["from"], interval["to"]))
    for reason in receipt["reasons"]:
        print("%s: %s" % (reason["result"], reason["text"]))
    violations = receipt["input-violations"] or []
    print_violations(violations)
    for note in receipt["notes"]:
        print("note: %s" % note)
    for result in (verdict.PASSED, verdict.NOT_JUDGED):
        names = [name for name, each in receipt["checks"].items() if each == result]
        if names:
            print("checks %s: %s" % (result, ", ".join(names)))


def print_violations(violations):
    for each in violations[:LISTED]:
        print("  %s: %s" % (span_text(each["frame"], each["last-frame"]), each["text"]))
    print_rest(violations)


def span_text(first, last):
    return "frame %d" % first if first == last else "frames %d to %d" % (first, last)


# phases

def run_phases(emulator, args):
    category = categories.load(args.category)
    report = phases.phases(emulator, args.rom, args.movie, category, args.jobs, args.all)
    count = report["count"]
    if args.json:
        show(report)
    else:
        print_phases(report)
    if count[phases.NOT_JUDGED]:
        return 2
    return 1 if count[phases.NOT_REACHED] else 0


def print_phases(report):
    rows, count = report["states"], report["count"]
    print("  %-8s %9s %10s %9s  %s" % ("ram", "alignment", "dot-offset", "get-first", "result"))
    for row in rows:
        if row["result"] == phases.REACHED:
            result = "%s, %s" % (row["time"], claims.plural(row["frames"], "frame"))
        else:
            result = "%s: %s" % (row["result"], row["reason"])
        print("%s %-8s %9d %10d %9d  %s" % ("*" if row["recorded"] else " ", row["ram"], row["alignment"],
                                            row["dot_offset"], row["get_first"], result))
    print("* the state that the movie names")
    print("The goal is reached in %d of %d power-on states." % (count[phases.REACHED], len(rows)))
    if count[phases.NOT_JUDGED]:
        print("%d could not be judged." % count[phases.NOT_JUDGED])
    frames = [row["frames"] for row in rows if row["result"] == phases.REACHED]
    for each in sorted(set(frames)):
        print("  in %s: %s" % (claims.plural(each, "frame"), claims.plural(frames.count(each), "state")))


# compare

def run_compare(emulator, args):
    category = categories.load(args.category)
    paths = [args.movie] + args.others
    rows = comparison.compare(emulator, args.rom, paths, category)
    names = [os.path.basename(path) for path in paths]
    if args.json:
        show({"category": category.name, "movies": [dict(row, name=name) for name, row in zip(names, rows)]})
    else:
        print_comparison(category, names, rows)
    return 2 if any(row["problem"] for row in rows) else 0


def print_comparison(category, names, rows):
    for number, (name, row) in enumerate(zip(names, rows), 1):
        print("%d: %s%s" % (number, name, " (not replayed: %s)" % row["problem"] if row["problem"] else ""))
    print("Times since '%s', and how much later than in movie 1:" % category.start)
    width = max(len(name) for name in category.splits)
    print("  ".join(["%-*s" % (width, "split")] + ["%-37s" % number for number in range(1, len(rows) + 1)]).rstrip())
    for split in category.splits:
        cells = [split_text(row, split) for row in rows]
        print("  ".join(["%-*s" % (width, split)] + ["%-37s" % cell for cell in cells]).rstrip())
    for number, row in enumerate(rows[1:], 2):
        print(input_text(number, row))


def split_text(row, split):
    found = row["splits"] and row["splits"][split]
    if not found:
        return "-"
    since = found["since-start"]
    if since is None:
        return "on frame %d" % found["frame"]
    hz = regions.HZ[row["region"]]
    text = "%s %df" % (claims.clock(since["master"] / hz), since["frames"])
    difference = row.get("difference", {}).get(split)
    if difference is None:
        return text
    seconds = difference["master"] / hz
    return "%s (%s%s %+df)" % (text, "+" if seconds >= 0 else "", claims.clock(seconds), difference["frames"])


def input_text(number, row):
    if row["input"] is None:
        return "Movie %d's input was not compared." % number
    if row["input"] == "differs":
        found = row["first-different-input"]
        return "Movie %d's input first differs on frame %d: %s in movie 1, %s in movie %d." % (
            number, found["frame"], found["first"], found["this"], number)
    if row["input"] == "same":
        return "Movie %d has the same input as movie 1." % number
    return "Movie %d has the same input as movie 1 for as long as both last, and is %s." % (number, row["input"])


# inputs

def run_inputs(emulator, args):
    category = categories.load(args.category) if args.category else None
    with tempfile.TemporaryDirectory(prefix="ratnes_speedrun_") as folder:
        try:
            movie = movies.parse(emulator.canonical_movie(args.movie, folder))
        except movies.MovieError as err:
            raise UsageError(str(err))
    report = describe_inputs(movie, category)
    if args.json:
        show(report)
    else:
        print_inputs(report)
    return 1 if report["violations"] else 0


def describe_inputs(movie, category):
    starts, end = movies.guessed_starts(movie)
    frames = movies.timeline(movie, starts, end)
    down = movies.presses(frames)
    buttons = {}
    for pad in range(2):
        for button, pressed in down[pad].items():
            if pressed:
                buttons["%d%s" % (pad + 1, button)] = {
                    "presses": len(pressed), "most-in-a-second": movies.most_in_a_second(pressed, movie.region)}
    return {
        "region": movie.region,
        "frames": len(frames),
        "frames-are-exact": not movie.events,
        "buttons": buttons,
        "opposite-directions": [{"controller": pad, "buttons": one + other, "frame": first, "last-frame": last}
                                for pad, one, other, first, last in movies.opposites(frames)],
        "controller-2-frames": sum(last - first + 1 for first, last in movies.used(frames, 1)),
        "resets": [{"frame": k, "what": what} for k, what in movies.resets(frames)],
        "changes-inside-frames": len(movies.changes_inside(frames)),
        "disk-or-coin-commands": sum(frame.other for frame in movie.frames),
        "last-input": movies.last_input(frames),
        "violations": movies.violations(frames, category, movie.region) if category else None,
    }


def print_inputs(report):
    print("%s, %s" % (claims.plural(report["frames"], "frame"), report["region"]))
    if not report["frames-are-exact"]:
        print("This movie changes input on CPU cycles. Without a replay the frames below are estimates.")
    print("button    presses  most in a second")
    for button, found in report["buttons"].items():
        name = "%s %s" % (button[0], movies.NAMES[button[1]])
        print("%-8s  %7d  %16d" % (name, found["presses"], found["most-in-a-second"]))
    print("opposite directions: %s" % listed(
        "%s and %s on controller %d, %s" % (movies.NAMES[each["buttons"][0]], movies.NAMES[each["buttons"][1]],
                                            each["controller"], span_text(each["frame"], each["last-frame"]))
        for each in report["opposite-directions"]))
    print("controller 2: %s" % ("used on " + claims.plural(report["controller-2-frames"], "frame")
                                if report["controller-2-frames"] else "none"))
    print("resets: %s" % listed("%s on frame %d" % (each["what"], each["frame"]) for each in report["resets"]))
    print("input changes inside a frame: %d" % report["changes-inside-frames"])
    if report["disk-or-coin-commands"]:
        print("disk or coin commands: %d" % report["disk-or-coin-commands"])
    print("last input: %s" % ("none" if report["last-input"] is None else "frame %d" % report["last-input"]))
    if report["violations"] is not None:
        print("rules broken: %d" % len(report["violations"]))
        print_violations(report["violations"])


def listed(items):
    items = list(items)
    more = "; and %d more" % (len(items) - LISTED) if len(items) > LISTED else ""
    return "; ".join(items[:LISTED]) + more if items else "none"
