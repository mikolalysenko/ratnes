#!/usr/bin/env python3
"""Compare pictures of commercial games between ratnes and Mesen 2.1.1.

A RAM comparison cannot see a wrong CHR bank or nametable arrangement; the picture can.
Both emulators run each game from the same start, pressing Start now and then. At each
sampled frame Mesen's picture is compared with ratnes's pictures of the frames around it
(the two number frames slightly differently), and the best match counts. Colours are
matched by giving each ratnes palette index the Mesen colour it most often falls on.

Another emulator is not hardware: a difference is a lead and a match pins nothing.
Results name local ROM files, so they go to --out, outside the repository.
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

SWEEP = os.path.dirname(os.path.abspath(__file__))
COMPARE = os.path.dirname(SWEEP)
ROOT = os.path.dirname(os.path.dirname(COMPARE))
sys.path[:0] = [COMPARE, SWEEP]

import commercial  # noqa: E402
import common  # noqa: E402
import mesen_home  # noqa: E402
import mesen_trace  # noqa: E402

PIXELS = 256 * 240
SAMPLES = list(range(60, 961, 60))
WINDOW = 3
START = [(f, f + 3) for f in range(200, 960, 90)]


# A PAL or Dendy console draws a black border over the picture: the top line and two columns on
# each side (https://www.nesdev.org/wiki/PAL_video). ratnes does; Mesen shows what is under it.
BORDER = [i for i in range(PIXELS) if i < 256 or i % 256 < 2 or i % 256 >= 254]


def ratnes_frames():
    return sorted({f + d for f in SAMPLES for d in range(-WINDOW, WINDOW + 1)})


def without_border(picture):
    """The border as a colour of its own: 0 is a grey in ratnes's pictures and black in Mesen's."""
    out = list(picture)
    for i in BORDER:
        out[i] = -1
    return out


def mismatch(ours, theirs):
    """Pixels whose Mesen colour is not the usual one for their ratnes index."""
    pairs = {}
    for pair in zip(ours, theirs):
        pairs[pair] = pairs.get(pair, 0) + 1
    best = {}
    for (index, _), count in pairs.items():
        best[index] = max(best.get(index, 0), count)
    return PIXELS - sum(best.values())


def run_ratnes(games, ratnes, famicom):
    # The folder is git-ignored, and each run has its own inside it, so that two can overlap.
    shared = os.path.join(ROOT, ".compare_batch_tmp")
    os.makedirs(shared, exist_ok=True)
    scratch = tempfile.mkdtemp(prefix="pictures-", dir=shared)
    os.chmod(scratch, 0o755)
    manifest = os.path.join(scratch, "jobs.json")
    with open(manifest, "w", encoding="utf-8") as out:
        json.dump([{"id": g["id"], "rom": g["builder_rom"], "frames": ratnes_frames(), "start": START,
                    "options": ["--ppu-warmup", "off"] if famicom else []}
                   for g in games], out)
    try:
        done = subprocess.run(
            [os.path.join(ROOT, "tools", "builder.sh"), "run", "python3",
             "/ratnes/tools/compare/sweep/builder_pictures.py",
             "/ratnes/.compare_batch_tmp/%s/jobs.json" % os.path.basename(scratch), ratnes],
            stdout=subprocess.PIPE, env=dict(os.environ, RATNES_TIMEOUT="3000"), check=True)
    finally:
        os.remove(manifest)
        os.rmdir(scratch)
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as tar:
        return {entry.name: tar.extractfile(entry).read() for entry in tar}


def run_mesen(game, mesen, start="ratnes"):
    """Mesen's pictures at SAMPLES, each a list of 24-bit colours."""
    data, _, _ = common.load_rom_spec(game["local_rom"])
    settings = mesen_trace.build_mesen_settings(common.rom_header_region(data), "fill:00", "front-loader")
    with tempfile.TemporaryDirectory() as folder, mesen_home.isolated_mesen(mesen) as binary:
        rom, out = os.path.join(folder, "game.nes"), os.path.join(folder, "pictures")
        with open(rom, "wb") as image:
            image.write(data)
        env = dict(
            os.environ, RATNES_PIC_OUT=out, RATNES_PIC_FRAMES=",".join(map(str, SAMPLES)),
            RATNES_PIC_START=",".join("%d-%d" % span for span in START),
            RATNES_MESEN_START=mesen_trace.mesen_start_env(mesen_trace.parse_mesen_start(start)))
        command = [binary, "--testrunner", "--timeout=120"]
        command += ["--%s=%s" % item for item in settings.items()]
        done = subprocess.run(command + [os.path.join(COMPARE, "mesen", "pictures.lua"), rom],
                              env=env, capture_output=True, text=True, timeout=150)
        if done.returncode or not os.path.exists(out):
            raise RuntimeError("Mesen exited %d: %s" % (done.returncode, (done.stdout + done.stderr)[-200:]))
        with open(out, "rb") as pictures:
            raw = pictures.read()
    if len(raw) != PIXELS * 3 * len(SAMPLES):
        raise RuntimeError("Mesen wrote %d bytes" % len(raw))
    size = PIXELS * 3
    return [[raw[i] | raw[i + 1] << 8 | raw[i + 2] << 16 for i in range(n * size, (n + 1) * size, 3)]
            for n in range(len(SAMPLES))]


def compare(game, replies, mesen, keep, start="ratnes"):
    entry = {"id": game["id"], "mapper": game["mapper"]}
    if game["id"] + ".pic" not in replies:
        entry["ratnes_error"] = replies.get(game["id"] + ".err", b"no reply").decode()
        return entry
    raw = memoryview(zlib.decompress(replies[game["id"] + ".pic"])).cast("H")
    at = {frame: n for n, frame in enumerate(ratnes_frames())}
    try:
        theirs = run_mesen(game, mesen, start)
    except (RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        entry["mesen_error"] = str(error)
        return entry
    bordered = common.rom_header_region(common.load_rom_spec(game["local_rom"])[0]) in ("pal", "dendy")
    scores, colours = [], []
    for frame, picture in zip(SAMPLES, theirs):
        ours = [raw[at[frame + d] * PIXELS:(at[frame + d] + 1) * PIXELS] for d in range(-WINDOW, WINDOW + 1)]
        if bordered:
            ours, picture = [without_border(one) for one in ours], without_border(picture)
        scores.append(min(mismatch(one, picture) for one in ours))
        colours.append([len(set(ours[WINDOW])), len(set(picture))])
    entry["mismatch"] = scores
    # Few colours on both sides means a blank picture, which proves nothing.
    entry["colours"] = colours
    if keep:
        with open(os.path.join(keep, game["id"] + ".mesen.json"), "w", encoding="utf-8") as out:
            json.dump(theirs, out)
        with open(os.path.join(keep, game["id"] + ".ratnes.pic"), "wb") as out:
            out.write(replies[game["id"] + ".pic"])
    return entry


def verdict(entry):
    if "mismatch" not in entry:
        return "error"
    shown = [score for score, (a, b) in zip(entry["mismatch"], entry["colours"]) if max(a, b) > 2]
    if not shown:
        return "blank"
    same = sum(score <= PIXELS // 200 for score in shown)
    return "match" if same == len(shown) else "mostly" if same * 2 >= len(shown) else "differs"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", required=True, help="folder for ID.json results (outside the repository)")
    parser.add_argument("--mappers", required=True, help="comma-separated mapper numbers")
    parser.add_argument("--limit", type=int, default=0, help="at most this many games of each mapper")
    parser.add_argument("--keep", action="store_true", help="keep every picture beside the results")
    parser.add_argument("--only", default="", help="only games whose result name contains this text")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--famicom", action="store_true",
                        help="start ratnes with its PPU warmed up, as a Famicom does")
    parser.add_argument("--index", default=common.env_path("RATNES_GAMES_INDEX", common.DEFAULT_GAMES_INDEX))
    parser.add_argument("--zips", default=common.env_path("RATNES_GAMES_ZIPS", common.DEFAULT_GAMES_ZIPS))
    parser.add_argument("--mesen", default=common.env_path("RATNES_REF_MESEN", common.DEFAULT_REF_MESEN))
    parser.add_argument("--mesen-start", default="ratnes", help="as in mesen_trace.py")
    parser.add_argument("--ratnes-bin", default="/work/build/ratnes-fast")
    args = parser.parse_args()
    os.makedirs(args.out, exist_ok=True)
    wanted = [int(m) for m in args.mappers.split(",")]
    games, seen = [], {}
    for game in commercial.load_supported_roms(args.index, args.zips):
        if game["mapper"] in wanted and args.only in game["id"]:
            seen[game["mapper"]] = seen.get(game["mapper"], 0) + 1
            if not args.limit or seen[game["mapper"]] <= args.limit:
                games.append(game)
    replies = run_ratnes(games, args.ratnes_bin, args.famicom)
    keep = args.out if args.keep else None
    with concurrent.futures.ProcessPoolExecutor(args.jobs) as pool:
        futures = [pool.submit(compare, game, replies, args.mesen, keep, args.mesen_start) for game in games]
        for future in futures:
            entry = future.result()
            with open(os.path.join(args.out, entry["id"] + ".json"), "w", encoding="utf-8") as out:
                json.dump(entry, out)
            print("%-8s %s %s" % (verdict(entry), entry["id"],
                                  entry.get("mismatch") or entry.get("ratnes_error") or entry.get("mesen_error")), flush=True)


if __name__ == "__main__":
    main()
