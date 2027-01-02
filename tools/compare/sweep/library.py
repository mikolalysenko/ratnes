#!/usr/bin/env python3
"""Every game of the library beside Mesen 2.1.1, in pictures, with input that gets into the game.

`pictures.py` compares the games of a few boards while they show their titles. This suite takes the
whole library, presses its way into each game and plays on. It keeps Mesen's pictures, so that a
later build of ratnes is compared without running Mesen again:

    library.py mesen  --store DIR [--jobs 3]                      Mesen's pictures; resumes
    library.py ratnes --store DIR --label NAME [--bin PATH] ...   ratnes on the builder; resumes
    library.py colours --store DIR --label NAME                   Mesen's colours, by the votes of a whole pass
    library.py report --store DIR NAME [NAME ...]                 what each game came to

DIR lies outside the repository: its files are pictures of commercial games. For every sample the
best match within WINDOW frames counts, since the two number frames slightly differently. A game is

    same      every picture that shows something matches, to PIXELS / 1000
    late      the last picture matches, some before it don't
    parts     it matches up to some picture and not from there on
    differs   no picture that shows something matches
    blank     no picture shows more than two colours on either side

and with several labels the report gives each game its best class and the label that reached it.
A colour that ratnes and Mesen map differently in only one game is listed too; the comparison of
single pictures can't see it.

Another emulator is not hardware. A difference is a lead, and a match pins nothing.
"""
import argparse
import concurrent.futures
import io
import json
import os
import subprocess
import sys
import tarfile
import tempfile
import zlib
from collections import Counter, defaultdict

SWEEP = os.path.dirname(os.path.abspath(__file__))
COMPARE = os.path.dirname(SWEEP)
ROOT = os.path.dirname(os.path.dirname(COMPARE))
sys.path[:0] = [COMPARE, SWEEP]

sys.path.append(ROOT)
import commercial  # noqa: E402
import common  # noqa: E402
import mesen_home  # noqa: E402
import mesen_trace  # noqa: E402
import pictures  # noqa: E402
from tools.kit import image as kit  # noqa: E402

PIXELS = pictures.PIXELS
WINDOW = 3
SAMPLES = list(range(100, 1801, 100))
A, B, START, RIGHT = 0x01, 0x02, 0x08, 0x80
# Start gets most games going within ten seconds, A picks from their menus; then walk and jump.
PADS = ([[f, f + 3, START] for f in range(200, 900, 90)]
        + [[f, f + 5, A] for f in range(515, 900, 90)]
        + [[920, 1800, RIGHT]]
        + [[f, f + 11, A] for f in range(940, 1800, 60)]
        + [[f, f + 5, B] for f in range(970, 1800, 60)])
CLOSE = PIXELS // 1000
# ratnes's own start in Mesen's terms (docs/compare-sweep.md, Section 0.9).
MESEN_START = "24/8/8/1016"
# On a PAL console no start of ratnes goes with that one: there Mesen's picture begins at dot 27. An odd count of CPU cycles, as
# Mesen has by itself, would put its sample channel's timer on the wrong half of the APU's cycle (docs/compare-sweep.md, Section 0.12).
MESEN_PAL_START = "27/8/8/1016"
MESEN_PAL = ["alignment 3", "dot-offset 1"]
# On a Dendy ratnes's own start runs the same instructions as Mesen from this one.
MESEN_DENDY_START = "25/8/8/1016"
MESEN_STARTS = {"pal": MESEN_PAL_START, "dendy": MESEN_DENDY_START}
CLASSES = ["same", "late", "parts", "differs", "blank", "error"]


def library(args):
    games = commercial.load_supported_roms(args.index, args.zips)
    return [g for g in games if args.only in g["id"] and args.region in ("", region(g))]


def image_of(game):
    """The game's image. An old header that hides that it is for PAL or Dendy is replaced by the one that ratnes takes (src/known.rt),
    or Mesen would play it as NTSC."""
    data = common.load_rom_spec(game["local_rom"])[0]
    row = kit.known().get(zlib.crc32(data[16:])) if data[7] & 0x0C != 8 else None
    return data[:6] + row + bytes(3) + data[16:] if row and row[6] in (1, 3) else data


def on_a_famicom(game):
    """Whether ratnes takes a Famicom for it (tools/boards/famicom.txt)."""
    with open(os.path.join(ROOT, "tools", "boards", "famicom.txt"), encoding="utf-8") as listed:
        need = {line.split()[0] for line in listed if line.strip() and line[0] != "#"}
    return "%08X" % zlib.crc32(common.load_rom_spec(game["local_rom"])[0][16:]) in need


def has_keyboard(game):
    """Whether ratnes plugs the keyboard of Family BASIC in for it (`keyboard::comes_with`)."""
    data = common.load_rom_spec(game["local_rom"])[0]
    if data[7] & 0x0C == 8:
        # https://www.nesdev.org/wiki/NES_2.0#Default_Expansion_Device
        return data[15] & 0x7F == 0x23
    with open(os.path.join(ROOT, "src", "known.rt"), encoding="utf-8") as source:
        rows = source.read().split("const KEYBOARD")[1].split("];")[0]
    return "0x%08X" % zlib.crc32(data[16:]) in rows


def region(game):
    return common.rom_header_region(image_of(game))


# Mesen's side.

def mesen_path(store, game):
    return os.path.join(store, "mesen", game["id"] + ".z")


def play_mesen(game, store, binary_path):
    data = image_of(game)
    settings = mesen_trace.build_mesen_settings(common.rom_header_region(data), "fill:00", "front-loader", not on_a_famicom(game))
    if has_keyboard(game):
        settings["nes.expPort.type"] = "FamilyBasicKeyboard"
    with tempfile.TemporaryDirectory() as folder, mesen_home.isolated_mesen(binary_path) as binary:
        rom, out = os.path.join(folder, "game.nes"), os.path.join(folder, "pictures")
        with open(rom, "wb") as image:
            image.write(data)
        env = dict(os.environ, RATNES_PIC_OUT=out, RATNES_PIC_FRAMES=",".join(map(str, SAMPLES)),
                   RATNES_PIC_PADS=",".join("%d-%d:%02X" % tuple(p) for p in PADS),
                   RATNES_MESEN_START=MESEN_STARTS.get(region(game), MESEN_START))
        env.pop("RATNES_PIC_START", None)
        command = [binary, "--testrunner", "--timeout=240"]
        command += ["--%s=%s" % item for item in settings.items()]
        done = subprocess.run(command + [os.path.join(COMPARE, "mesen", "pictures.lua"), rom],
                              env=env, capture_output=True, text=True, timeout=300)
        if done.returncode or not os.path.exists(out):
            raise RuntimeError("Mesen exited %d: %s" % (done.returncode, (done.stdout + done.stderr)[-200:]))
        with open(out, "rb") as made:
            raw = made.read()
    if len(raw) != PIXELS * 3 * len(SAMPLES):
        raise RuntimeError("Mesen wrote %d bytes" % len(raw))
    path = mesen_path(store, game)
    with open(path + ".new", "wb") as kept:
        kept.write(zlib.compress(raw, 6))
    os.replace(path + ".new", path)


def one_mesen(job):
    game, store, binary = job
    try:
        play_mesen(game, store, binary)
        return game["id"], ""
    except (RuntimeError, ValueError, OSError, subprocess.TimeoutExpired) as error:
        return game["id"], str(error)[:300]


def mesen(args):
    os.makedirs(os.path.join(args.store, "mesen"), exist_ok=True)
    todo = [g for g in library(args) if not os.path.exists(mesen_path(args.store, g))]
    print("%d games to play in Mesen" % len(todo), flush=True)
    failed = 0
    with concurrent.futures.ProcessPoolExecutor(args.jobs) as pool:
        for n, (name, error) in enumerate(pool.map(one_mesen, [(g, args.store, args.mesen) for g in todo]), 1):
            if error:
                failed += 1
                print("error %s %s" % (name, error), flush=True)
            if n % 50 == 0:
                print("%d of %d" % (n, len(todo)), flush=True)
    print("done, %d errors" % failed, flush=True)


def load_mesen(store, game):
    with open(mesen_path(store, game), "rb") as kept:
        raw = zlib.decompress(kept.read())
    size = PIXELS * 3
    out = []
    for n in range(len(SAMPLES)):
        one = raw[n * size:(n + 1) * size]
        out.append([r | g << 8 | b << 16 for r, g, b in zip(one[0::3], one[1::3], one[2::3])])
    return out


# ratnes's side.

def ratnes_frames():
    return sorted({f + d for f in SAMPLES for d in range(-WINDOW, WINDOW + 1)})


def on_builder(games, args):
    shared = os.path.join(ROOT, ".compare_batch_tmp")
    os.makedirs(shared, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="library-", dir=shared)
    os.chmod(scratch, 0o755)
    manifest = os.path.join(scratch, "jobs.json")
    with open(manifest, "w", encoding="utf-8") as out:
        json.dump([{"id": g["id"], "rom": g["builder_rom"], "frames": ratnes_frames(),
                    "pads": [[first + args.later, last + args.later, buttons] for first, last, buttons in PADS],
                    "options": args.option, "power_on": args.power_on or (MESEN_PAL if region(g) == "pal" else []), "region": region(g)} for g in games], out)
    try:
        done = subprocess.run(
            [os.path.join(ROOT, "tools", "builder.sh"), "run", "python3",
             "/ratnes/tools/compare/sweep/builder_pictures.py",
             "/ratnes/.compare_batch_tmp/%s/jobs.json" % os.path.basename(scratch), args.bin, str(args.workers)],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env=dict(os.environ, RATNES_TIMEOUT=os.environ.get("RATNES_TIMEOUT", "3000")), check=True)
    finally:
        os.remove(manifest)
        os.rmdir(scratch)
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as tar:
        return {entry.name: tar.extractfile(entry).read() for entry in tar}


def score(ours, theirs, usual):
    """Pixels off the usual colour of their ratnes index, and that usual colour for each index.

    `usual` has the colours that the whole library agrees on (`colours`). Without them a flat picture of
    Mesen's would match whatever ratnes shows, since every index would find its one colour."""
    pairs = Counter(zip(ours, theirs))
    best, colour = {}, {}
    for (index, shown), count in pairs.items():
        plain = usual.get(index & 63) if index >= 0 else None     # -1 marks the border
        if index < 64 and plain is not None and shown != plain or index >= 64 and plain and not shown:
            best.setdefault(index, 0)
        elif count > best.get(index, 0):
            best[index], colour[index] = count, shown
    return PIXELS - sum(best.values()), {i: colour[i] for i in best if best[i] >= 256}


def compare(job):
    game, reply, store, bordered, usual = job
    entry = {"id": game["id"], "mapper": game["mapper"]}
    if isinstance(reply, str):
        entry["error"] = reply
        return entry
    raw = memoryview(zlib.decompress(reply)).cast("H")
    at = {frame: n for n, frame in enumerate(ratnes_frames())}
    off, moved, shown, palette = [], [], [], {}
    for frame, picture in zip(SAMPLES, load_mesen(store, game)):
        if bordered:
            picture = pictures.without_border(picture)
        best = None
        for d in sorted(range(-WINDOW, WINDOW + 1), key=abs):
            ours = raw[at[frame + d] * PIXELS:(at[frame + d] + 1) * PIXELS]
            if bordered:
                ours = pictures.without_border(ours)
            wrong, colours = score(ours, picture, usual)
            if best is None or wrong < best[0]:
                best = (wrong, d, colours, len(set(ours)))
            if wrong == 0:
                break
        off.append(best[0])
        moved.append(best[1])
        shown.append(max(best[3], len(set(picture))))
        if best[0] <= CLOSE:
            palette.update({str(i): c for i, c in best[2].items()})
    entry.update(off=off, moved=moved, colours=shown, palette=palette)
    return entry


def ratnes(args):
    folder = os.path.join(args.store, "ratnes", args.label)
    os.makedirs(folder, exist_ok=True)
    wanted = library(args)
    if args.of:
        names = {name for name, found in classes(args.store, args.of).items() if found in args.classes.split(",")}
        wanted = [g for g in wanted if g["id"] in names]
    todo = [g for g in wanted if not os.path.exists(os.path.join(folder, g["id"] + ".json"))
            and os.path.exists(mesen_path(args.store, g))]
    print("%d games to play in ratnes" % len(todo), flush=True)
    usual = {}
    if os.path.exists(os.path.join(args.store, "colours.json")):
        usual = colours_of(args.store)
    else:
        print("no colours.json yet, so a flat picture matches anything: run `colours` over this label, then play it again under another")
    with concurrent.futures.ProcessPoolExecutor(args.jobs) as pool:
        for at in range(0, len(todo), args.chunk):
            chunk = todo[at:at + args.chunk]
            replies = on_builder(chunk, args)
            jobs = []
            for game in chunk:
                reply = replies.get(game["id"] + ".pic")
                if reply is None:
                    reply = replies.get(game["id"] + ".err", b"no reply").decode(errors="replace")
                elif args.keep:
                    with open(os.path.join(folder, game["id"] + ".pic"), "wb") as out:
                        out.write(reply)
                jobs.append((game, reply, args.store, region(game) in ("pal", "dendy"), usual))
            for entry in pool.map(compare, jobs):
                with open(os.path.join(folder, entry["id"] + ".json"), "w", encoding="utf-8") as out:
                    json.dump(entry, out)
            print("%d of %d" % (min(at + args.chunk, len(todo)), len(todo)), flush=True)


# What it came to.

def verdict(entry):
    if "off" not in entry:
        return "error"
    seen = [wrong <= CLOSE for wrong, colours in zip(entry["off"], entry["colours"]) if colours > 2]
    if not seen:
        return "blank"
    if all(seen):
        return "same"
    if not any(seen):
        return "differs"
    return "late" if seen[-1] else "parts"


def results(store, label):
    folder = os.path.join(store, "ratnes", label)
    out = {}
    for name in sorted(os.listdir(folder)):
        if name.endswith(".json") and not name.startswith("."):
            with open(os.path.join(folder, name), encoding="utf-8") as kept:
                entry = json.load(kept)
            out[entry["id"]] = entry
    return out


def classes(store, label):
    return {name: verdict(entry) for name, entry in results(store, label).items()}


def colours_of(store):
    """What `colours` wrote: {ratnes index below 64: Mesen's colour}."""
    path = os.path.join(store, "colours.json")
    if not os.path.exists(path):
        sys.exit("no %s: run `library.py colours` over any label first" % path)
    with open(path, encoding="utf-8") as kept:
        return {int(index): colour for index, colour in json.load(kept).items()}


def colours(args):
    """Mesen's colour for each index, by the votes of all the games of a label."""
    votes = defaultdict(Counter)
    for entry in results(args.store, args.label).values():
        for index, colour in entry.get("palette", {}).items():
            votes[int(index)][colour] += 1
    usual = {index: count.most_common(1)[0] + (sum(count.values()),) for index, count in votes.items() if 0 <= index < 64}
    for index, (colour, agreed, asked) in sorted(usual.items()):
        print("%02X %06X %d of %d games" % (index, colour, agreed, asked))
    with open(os.path.join(args.store, "colours.json"), "w", encoding="utf-8") as out:
        json.dump({index: colour for index, (colour, _, _) in sorted(usual.items())}, out)


def odd_colours(entries):
    """(game, index, colour, usual colour) where a game's match needs another colour than the rest."""
    votes = defaultdict(Counter)
    for entry in entries:
        for index, colour in entry.get("palette", {}).items():
            votes[index][colour] += 1
    usual = {index: count.most_common(1)[0][0] for index, count in votes.items()}
    return [(e["id"], int(i), c, usual[i]) for e in entries
            for i, c in e.get("palette", {}).items() if c != usual[i]]


def report(args):
    best, entries = {}, []
    for label in args.labels:
        found = results(args.store, label)
        entries += found.values()
        for name, entry in found.items():
            rank = CLASSES.index(verdict(entry))
            if name not in best or rank < best[name][0]:
                best[name] = (rank, label, entry)
    per = defaultdict(Counter)
    for rank, label, entry in best.values():
        per[entry["mapper"]][CLASSES[rank]] += 1
        per["all"][CLASSES[rank]] += 1
        per["all"]["by " + label] += 1
    for mapper in sorted(per, key=lambda m: (m == "all", m if m != "all" else 0)):
        print(mapper, dict(per[mapper]))
    for rank, label, entry in sorted(best.values(), key=lambda b: (b[0], b[2]["mapper"], b[2]["id"])):
        if CLASSES[rank] not in ("same", "blank"):
            print("%-8s %-12s %s %s" % (CLASSES[rank], label, entry["id"], entry.get("off") or entry.get("error")))
    for game, index, colour, usual in odd_colours(entries):
        print("colour   %s index %03X is %06X, elsewhere %06X" % (game, index, colour, usual))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    actions = parser.add_subparsers(dest="action", required=True)
    for name, run in (("mesen", mesen), ("ratnes", ratnes), ("colours", colours), ("report", report)):
        action = actions.add_parser(name)
        action.set_defaults(run=run)
        action.add_argument("--store", required=True, help="folder outside the repository")
        action.add_argument("--only", default="", help="only games whose result name contains this text")
        action.add_argument("--region", default="", help="only games whose header names it: ntsc, pal or dendy")
        action.add_argument("--index", default=common.env_path("RATNES_GAMES_INDEX", common.DEFAULT_GAMES_INDEX))
        action.add_argument("--zips", default=common.env_path("RATNES_GAMES_ZIPS", common.DEFAULT_GAMES_ZIPS))
        action.add_argument("--jobs", type=int, default=3)
        if name == "mesen":
            action.add_argument("--mesen", default=common.env_path("RATNES_REF_MESEN", common.DEFAULT_REF_MESEN))
        elif name == "ratnes":
            action.add_argument("--label", required=True, help="names this build and its options")
            action.add_argument("--bin", default="/work/build/ratnes-fast")
            action.add_argument("--option", action="append", default=[], help="one more argument for ratnes")
            action.add_argument("--power-on", action="append", default=[], metavar="LINE",
                                help="a state at power-on as in a movie's head, such as \"ram fill:ff\" or \"alignment 2\"")
            action.add_argument("--later", type=int, default=0, metavar="FRAMES",
                                help="press the buttons so many frames later: many games take their chance from that")
            action.add_argument("--chunk", type=int, default=60, help="games in one builder run")
            action.add_argument("--workers", type=int, default=3, help="processes on the builder")
            action.add_argument("--keep", action="store_true", help="keep ratnes's pictures too")
            action.add_argument("--of", default="", help="only games of these --classes under another label")
            action.add_argument("--classes", default="late,parts,differs,error")
        elif name == "colours":
            action.add_argument("--label", required=True, help="whose results vote")
        else:
            action.add_argument("labels", nargs="+")
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
