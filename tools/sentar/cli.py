"""Command line for sentar, the offline inverse of ratnes."""
from __future__ import annotations

import argparse
from fractions import Fraction
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from tools.video.movie_util import PAD_ORDER
from tools.video.pipe_client import PipeClientError
from .capture import Capture, HEIGHT, WIDTH, decode, digest
from . import __version__, preset
from .replay import solve
from .review import page
from .search import opposing
from .worker import remote, stage_inputs


def pads(text):
    if text.lower() == "common":
        directions = ("", "U", "D", "L", "R", "UL", "UR", "DL", "DR", "RL", "UD")
        choices = [d + a or "." for d in directions for a in ("", "A", "B", "BA")]
        text = ",".join(choices + ["T", "S"])
    if text.lower() == "all":
        return list(range(256))
    if text.lower() == "no-opposites":
        return [p for p in range(256) if not opposing(p)]
    result = []
    for token in text.upper().split(","):
        token = token.strip()
        letters = token.replace(".", "")
        if (not token or any(c not in PAD_ORDER for c in letters)
                or len(letters) != len(set(letters))):
            raise argparse.ArgumentTypeError("use comma-separated pads like .,R,RB,RA,T or all")
        value = sum(128 >> PAD_ORDER.index(c) for c in letters)
        if value not in result:
            result.append(value)
    return result


def coordinates(text):
    return tuple(int(v) for v in text.split(","))


def viewport(text):
    return text if text in ("auto", "sync") else coordinates(text)


def rate(text):
    if text == "native":
        return 0
    if text == "timestamps":
        return None
    try:
        value = float(Fraction(text))
        if math.isfinite(value) and value > 0:
            return value
    except (ValueError, OverflowError, ZeroDivisionError):
        pass
    raise argparse.ArgumentTypeError("use timestamps, native, a positive number or a ratio like 60000/1001")


def boot_sequence(text):
    opening = []
    for token in text.split(","):
        pad, colon, count = token.partition(":")
        if (pad.lower() in ("all", "common", "no-opposites") or
                (colon and (not count.isdecimal() or int(count) < 1))):
            raise argparse.ArgumentTypeError("use a sequence like .:40,T,.:154")
        opening.append((pads(pad)[0], int(count) if colon else 1))
    return opening


def recording_options(parser, review=True, comparison=False):
    if comparison:
        parser.add_argument("ref_video", help="reference recording")
        parser.set_defaults(send_rom=False, builder=False)
    else:
        parser.add_argument("rom", help="ROM path or single-ROM ZIP (use --send-rom with --builder)")
        parser.add_argument("--ratnes", help="path to the ratnes executable")
        parser.add_argument("--builder", action="store_true", help="decode here and solve via tools/builder.sh")
        parser.add_argument("--send-rom", action="store_true", help="transfer a local ROM to the builder sandbox")
    parser.add_argument("video", help="local recording")
    if review:
        parser.add_argument("--review", type=Path, metavar="FILE.html", help="write a visual comparison offline")
    parser.add_argument("--progress", type=int, default=100, metavar="N",
                        help="report every N steps (trials in backtracking), 0 to mute")
    if comparison:
        source_options(parser.add_argument_group("reference recording"), "--ref-")
    source_options(parser.add_argument_group("recording"), "--")
    source = parser.add_argument_group("shared viewport")
    source.add_argument("--ignore", type=coordinates, action="append", default=[], metavar="X,Y,W,H",
                        help="exclude a rectangle in NES coordinates, repeatable")
    source.add_argument("--shift", type=int, default=0, help="allow this many pixels of translation (0-4)")


def source_options(source, prefix):
    source.add_argument(prefix + "skip", type=int, default=0, help="discard this many video pictures first")
    source.add_argument(prefix + "frames", type=int, help="take exactly this many pictures after skipping")
    source.add_argument(prefix + "fps", type=rate, help="timestamps, a rate or native (one per step)")
    source.add_argument(prefix + "raw", action="store_true", help="packed 256x240 RGB24 file, default native rate")
    box = source.add_mutually_exclusive_group()
    box.add_argument(prefix + "crop", type=viewport, metavar="X,Y,W,H|auto|sync",
                     help="explicit viewport, auto for black bars, or sync for a large opening transition")
    box.add_argument(prefix + "corners", type=coordinates, metavar="X0,Y0,...,X3,Y3",
                     help="screen corners in source pixels, TL TR BL BR")
    source.add_argument(prefix + "overscan", type=int, default=0, help="NES rows absent at both top and bottom")
    source.add_argument(prefix + "scale-filter", choices=("area", "neighbor"), default="area",
                        help="average each pixel area or sample its center when resizing")


def arguments():
    parser = argparse.ArgumentParser(prog="sentar", description=(
        "Infer controller inputs from video using ratnes. A replay cannot establish cheating."),
        epilog="Try 'sentar demo example' to create a sample. Other commands: sync (opening), splits (transfer marks), time (marked events), "
               "scan (known TAS), compare (two recordings), tally (counter changes), verify (fresh replay), "
               "inputs (two RNMs), route (SMB from power-on), continuity (picture and sound timing).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter)
    parser.add_argument("--version", action="version", version="sentar " + __version__)
    recording_options(parser)
    result_options(parser)
    search = parser.add_argument_group("input search")
    search.add_argument("--preset", choices=preset.CARTS,
                        help="tracking defaults for a 60 Hz Mario stream or a two-game cartridge capture")
    search.add_argument("--extend", action="append", metavar="REPORT.json",
                        help="resume a track with its settings, repeat in order to revisit an older segment")
    movie = opening_options(search)
    movie.add_argument("--candidate", help="check a supplied movie from --start instead of running the beam")
    search_options(search)
    audit_options(search)
    bounded_options(search)
    return parser


def result_options(parser):
    parser.add_argument("-o", "--output", required=True, type=Path, help="new .rnm file")
    parser.add_argument("--report", type=Path, help="new JSON report (default beside movie)")
    parser.add_argument("--time", type=int, nargs=2, metavar=("FIRST", "LAST"),
                        help="measure two events at absolute video picture numbers and include them in --review")
    parser.add_argument("--through", type=Path, metavar="CHECK",
                        help="stop --track at a finish patch, time both cues when uniquely aligned on replay")
    parser.add_argument("--cue-shift", type=int, metavar="N",
                        help="allow a replay offset up to N pixels in each direction with --through (0..4)")
    parser.add_argument("--send-candidate", action="store_true", help="transfer the local --candidate to the builder")


def search_options(search):
    search.add_argument("--fit-menu", type=int, metavar="N",
                        help="vary the last Start press and wait by up to N rows using --candidate or --track")
    search.add_argument("--menu-cues", action="store_true",
                        help="break --fit-menu ties with earlier cuts in the --sync window")
    search.add_argument("--audit-menu", type=int, metavar="N", default=0,
                        help="test alternative Start timings against the final gameplay in --track")
    timing = search.add_mutually_exclusive_group()
    timing.add_argument("--sync", type=int, metavar="N",
                        help="find the end of the opening in up to N pictures, then take --frames")
    timing.add_argument("--counter-start", type=int, metavar="N",
                        help="seek one reset in N pictures of a --display movie-row counter")
    timing.add_argument("--map", dest="mapping", action="append", metavar="REPORT.json",
                        help="reuse picture positions from this video, repeat for successive extractions")
    search.add_argument("--preroll", type=int, default=0, metavar="N",
                        help="also check N preceding one-to-one pictures with --map and --candidate")
    timing.add_argument("--lead", type=int, default=0, help="unobserved input rows before the first picture")
    displays = search.add_mutually_exclusive_group()
    displays.add_argument("--display", metavar="PROFILE.json",
                          help="take button readings from a visible input display and search gaps")
    displays.add_argument("--check-display", metavar="PROFILE.json",
                          help="mask a display and score the result against it only after replay")
    search.add_argument("--gap-pads", type=pads, help="additional values to try in --display gaps")
    search.add_argument("--fit-counter", action="store_true",
                        help="estimate uncertain --display digits from brightness and temporal continuity")
    search.add_argument("--find-start", type=int, default=0, metavar="N", help="try 0..N additional idle frames")
    search.add_argument("--pads", type=pads, default="common",
                        help="player one combinations like .,R,RA,T or common, no-opposites, all")
    search.add_argument("--pads2", type=pads, default=".",
                        help="player two choices, tried in combination with every --pads choice")
    search.add_argument("--beam", type=int, default=8, help="surviving branches per step")
    cores = getattr(os, "process_cpu_count", os.cpu_count)() or 1
    search.add_argument("--threads", type=int, default=min(8, cores), metavar="N",
                        help="use up to N workers for wide beam or exhaustive input sets (1 to 16)")
    search.add_argument("--metric", choices=("rgb", "edges", "luma"), default="rgb",
                        help="compare color, nearby edges or brightness (luma)")
    search.add_argument("--lookahead", type=int, default=2, help="future held-input frames for ranking")
    search.add_argument("--jitter", type=int, default=0, help="allow up to N frames of accumulated drift")


def audit_options(search):
    from .presses import buttons
    search.add_argument("--refine", type=int, default=0, metavar="N",
                        help="try up to N single-input corrections with full suffix replay, then audit")
    search.add_argument("--audit", action="store_true",
                        help="check which individual input changes preserve sampled replay pictures")
    search.add_argument("--audit-edges", type=int, default=0, metavar="N",
                        help="shift each press and release up to N rows and test the replay")
    search.add_argument("--audit-presses", type=buttons, metavar="BUTTONS",
                        help="delete each complete hold independently and test against video limits, e.g. A or BA/B")
    search.add_argument("--save-fewer", action="store_true",
                        help="save a separately replayed .fewer.rnm omitting disjoint holds from --audit-presses")
    search.add_argument("--audit-clock", type=int, default=0, metavar="N",
                        help="find ordered placements within N movie rows under hard image limits (1..16)")
    search.add_argument("--audit-opposites", action="store_true",
                        help="try removing opposing directions jointly and write .reduced.rnm on improvement")
    search.add_argument("--trim-holds", type=int, default=0, metavar="N",
                        help="try releasing constant inputs lasting at least N rows without changing any raw picture")
    search.add_argument("--rest-pads", type=pads, default=".", metavar="PADS",
                        help="preferred player one inputs for --trim-holds, in order (default neutral)")


def bounded_options(search):
    mode = search.add_mutually_exclusive_group()
    mode.add_argument("--exhaustive", type=int, metavar="T", help="keep all paths within T per RGB channel")
    mode.add_argument("--backtrack", type=int, metavar="T", help="find one path with every 8x8 tile MAE at most T")
    mode.add_argument("--track", type=int, metavar="T", help="follow holds and repair recent rows within tile MAE T")
    search.add_argument("--pixel-limit", type=int, metavar="T",
                        help="also bound individual RGB or luma errors in --track or --backtrack, measure for --candidate")
    search.add_argument("--bad-lines", type=int, default=0, metavar="N",
                        help="let up to N scanlines per picture exceed --pixel-limit, still subject to the tile limit")
    search.add_argument("--rewind", type=int, default=16, metavar="N", help="recent inputs to try changing in --track")
    search.add_argument("--lookback", type=int, default=0, metavar="N",
                        help="retry older direction releases with sparse checkpoints in --track (0 disables)")
    search.add_argument("--rescue", type=int, default=0, metavar="N",
                        help="with --track, reopen recent rows with a beam of up to N states")
    search.add_argument("--rescue-window", type=int, metavar="N", default=16,
                        help="how many recent rows to reconsider jointly with --rescue, including the mismatch")
    search.add_argument("--rescue-ahead", type=int, metavar="N", default=0,
                        help="keep the rescue beam alive for up to N more rows after a repair")
    search.add_argument("--resume", type=int, metavar="N",
                        help="with --track, retry the final N rows of --prefix as editable guesses")
    search.add_argument("--keep-prefix", action="store_true",
                        help="save the verified part of an incomplete --track run (still exits 3)")
    search.add_argument("--max-trials", type=int, default=20000,
                        help="frame trial limit for --backtrack, --track and separately --audit-opposites")
    search.add_argument("--outliers", type=int, default=0, metavar="N",
                        help="allow N pixels per picture to exceed --exhaustive T")
    search.add_argument("--fold-final", action="store_true",
                        help="count exhaustive final trials without retaining all final savestates")
    search.add_argument("--lift", action="store_true",
                        help="group equivalent controller actions using the Ratnes bus trace in exhaustive or backtracking search")
    search.add_argument("--game-lift", metavar="PROFILE",
                        help="also check RAM reuse in exhaustive search with smb, smb-combo or a cartridge-bound JSON profile")
    search.add_argument("--max-states", type=int, default=4096,
                        help="frontier, backtracking state limit or beam batch size")


def opening_options(group):
    movie = group.add_mutually_exclusive_group()
    movie.add_argument("--prefix", help="known .rnm or .fm2 opening, on the builder unless sent explicitly")
    movie.add_argument("--boot", type=boot_sequence, metavar="SEQUENCE",
                       help="generate an NTSC opening like .:40,T,.:154 (pad:frames)")
    group.add_argument("--send-prefix", action="store_true", help="transfer the local --prefix to the builder")
    group.add_argument("--start", type=int, help="known movie rows or idle frames before input search")
    group.add_argument("--anchor", type=int, help="movie row with a visible transition inside the opening")
    group.add_argument("--calibrate", type=int, metavar="N",
                       help="during synchronization, fit a fixed edge correction of up to N NES pixels")
    return movie


def check_opening(parser, opts):
    if opts.anchor is not None and not (opts.sync or getattr(opts, "fit_menu", None) or getattr(opts, "audit_menu", 0)):
        parser.error("--anchor requires synchronization, --fit-menu or --audit-menu")
    if opts.calibrate is not None and (not opts.sync or not 1 <= opts.calibrate <= 24):
        parser.error("--calibrate requires synchronization and a radius in 1..24")
    if opts.send_prefix and not (opts.builder and opts.prefix):
        parser.error("--send-prefix requires --builder and a prefix file")
    if opts.sync is not None:
        if opts.sync < 2 or (opts.start is not None and opts.start < 2):
            parser.error("synchronization needs at least two pictures and two opening rows")
        if not (opts.prefix or opts.boot or (opts.candidate and opts.start)):
            parser.error("synchronization needs --prefix, --boot or --candidate with --start")
        if opts.find_start:
            parser.error("choose either --sync or --find-start")


def check_corners(parser, coordinates):
    if len(coordinates) != 8 or min(coordinates) < 0:
        parser.error("--corners needs four X,Y pairs")
    # FFmpeg expects top-left, top-right, bottom-left, bottom-right.
    points = [(coordinates[i], coordinates[i + 1]) for i in (0, 2, 6, 4)]
    for i, (x, y) in enumerate(points):
        a, b = points[i - 1]
        c, d = points[(i + 1) % 4]
        if (x - a) * (d - y) <= (y - b) * (c - x):
            parser.error("--corners must form a convex screen in TL TR BL BR order")


def check_recording(parser, opts):
    if opts.send_rom and not opts.builder:
        parser.error("--send-rom requires --builder")
    if opts.skip < 0 or opts.progress < 0 or (opts.frames is not None and opts.frames < 1):
        parser.error("use nonnegative --skip and --progress and positive --frames")
    if not 0 <= opts.shift <= 4 or not 0 <= opts.overscan < HEIGHT // 2 - opts.shift:
        parser.error("invalid --shift or --overscan")
    opts.auto_crop = opts.crop == "auto"
    if opts.crop == "sync" and not getattr(opts, "sync", None):
        parser.error("--crop sync requires opening synchronization")
    for box in opts.ignore + ([opts.crop] if opts.crop and not isinstance(opts.crop, str) else []):
        if len(box) != 4 or min(box[:2]) < 0 or min(box[2:]) <= 0:
            parser.error("rectangles need X,Y,W,H with nonnegative origin and positive size")
    if any(x + w > WIDTH or y + h > HEIGHT for x, y, w, h in opts.ignore):
        parser.error("--ignore must be within the NES screen")
    if opts.corners:
        check_corners(parser, opts.corners)
    if opts.raw and (opts.crop or opts.corners or opts.overscan):
        parser.error("--raw already has NES dimensions, use --ignore to mask borders")
    if opts.raw and opts.scale_filter != "area":
        parser.error("--raw already has NES dimensions and cannot use a scale filter")


def validate(parser, opts):
    check_recording(parser, opts)
    check_opening(parser, opts)
    if not 1 <= opts.threads <= 16:
        parser.error("--threads must be between 1 and 16")
    if opts.send_candidate and not (opts.builder and opts.candidate):
        parser.error("--send-candidate requires --builder and a candidate file")
    if opts.candidate and (opts.exhaustive is not None or opts.backtrack is not None or opts.rescue or opts.lookback or
                           opts.jitter or opts.find_start or opts.keep_prefix):
        parser.error("--candidate checks one movie at a fixed start and timing, optionally with a --track limit")
    for name in ("start", "find_start", "lead", "lookahead", "jitter", "refine", "audit_edges"):
        if (getattr(opts, name) or 0) < 0:
            parser.error(f"--{name.replace('_', '-')} must be nonnegative")
    if opts.find_start and opts.lead:
        parser.error("--lead cannot be used with --find-start")
    for name in ("beam", "max_states", "max_trials", "rewind"):
        if getattr(opts, name) <= 0:
            parser.error(f"--{name.replace('_', '-')} must be positive")
    if opts.outliers < 0 or (opts.outliers and opts.exhaustive is None):
        parser.error("--outliers must be nonnegative and requires --exhaustive")
    if opts.fold_final and opts.exhaustive is None:
        parser.error("--fold-final requires --exhaustive")
    check_lift(parser, opts)
    if opts.keep_prefix and opts.track is None:
        parser.error("--keep-prefix requires --track")
    if opts.rescue < 0 or (opts.rescue and opts.track is None):
        parser.error("--rescue requires --track and a nonnegative beam width")
    if opts.lookback < 0 or (opts.lookback and opts.track is None):
        parser.error("--lookback requires --track and a nonnegative count")
    if opts.rescue_window < 1 or (opts.rescue_window != 16 and not opts.rescue):
        parser.error("--rescue-window needs --rescue and a positive row count")
    if opts.rescue_ahead < 0 or (opts.rescue_ahead and not opts.rescue):
        parser.error("--rescue-ahead needs --rescue and a nonnegative row count")
    if opts.resume is not None and (opts.resume < 1 or opts.track is None or not opts.prefix or
                                    opts.sync or opts.start is not None):
        parser.error("--resume needs a positive count, --track and --prefix, without --start or --sync")
    if opts.time and not opts.skip <= opts.time[0] < opts.time[1]:
        parser.error("--time requires increasing source picture numbers after --skip")
    if opts.gap_pads and not opts.display:
        parser.error("--gap-pads requires --display")
    if opts.fit_counter and not opts.display:
        parser.error("--fit-counter requires --display")
    if opts.counter_start is not None and (opts.counter_start < 5 or not opts.display or
                                           opts.prefix or opts.boot or opts.start is not None):
        parser.error("--counter-start needs at least five pictures, --display and no supplied opening")
    check_mode(parser, opts)
    if opts.output.suffix != ".rnm":
        parser.error("--output must end in .rnm")
    opts.report = opts.report or opts.output.with_suffix(".json")
    paths = [opts.output, opts.report]
    if opts.audit_opposites:
        paths.append(opts.output.with_suffix(".reduced.rnm"))
    if opts.save_fewer:
        from .fewer import paths as alternate_paths
        if not opts.audit_presses:
            parser.error("--save-fewer needs --audit-presses BUTTONS")
        paths.extend(alternate_paths(opts.output))
    check_paths(parser, opts, paths)


def check_clock(parser, opts):
    if not 0 <= opts.audit_clock <= 16 or (opts.audit_clock and all(
            limit is None for limit in (opts.track, opts.backtrack, opts.exhaustive))):
        parser.error("--audit-clock needs 1..16 with --track, --backtrack or --exhaustive")


def check_timing(parser, opts):
    check_clock(parser, opts)
    if opts.through:
        if opts.track is None or opts.candidate:
            parser.error("--through needs --track without --candidate")
        if not 0 <= (opts.cue_shift or 0) <= 4:
            parser.error("--cue-shift must be 0..4 pixels")
    elif opts.cue_shift is not None:
        parser.error("--cue-shift needs --through")
    if opts.preroll < 0 or (opts.preroll and not (opts.mapping and opts.candidate)):
        parser.error("--preroll needs a positive count with --map and --candidate")


def check_lift(parser, opts):
    if opts.game_lift:
        if opts.exhaustive is None:
            parser.error("--game-lift requires --exhaustive")
        opts.lift = True
    if opts.lift and (opts.candidate or opts.display or (opts.exhaustive is None and opts.backtrack is None)):
        parser.error("--lift requires --exhaustive or --backtrack on standard gamepads")


def check_mode(parser, opts):
    check_timing(parser, opts)
    if opts.audit_presses and opts.track is None and opts.backtrack is None and opts.exhaustive is None:
        parser.error("--audit-presses needs --track, --backtrack or --exhaustive to specify the matching limits")
    if opts.trim_holds < 0 or (opts.trim_holds and opts.track is None and not opts.candidate):
        parser.error("--trim-holds needs a positive duration with --track or --candidate")
    if opts.trim_holds and opts.refine:
        parser.error("run --trim-holds on the refined movie so the reported raw picture chain stays fixed")
    if opts.rest_pads != [0] and not opts.trim_holds:
        parser.error("--rest-pads requires --trim-holds")
    if opts.trim_holds and not set(opts.rest_pads).issubset(opts.pads):
        parser.error("include the desired --rest-pads in --pads")
    if opts.fit_menu is not None:
        fixed = opts.candidate and opts.start
        tracking = opts.track is not None and (opts.prefix or opts.boot) and not opts.resume
        if not (fixed or tracking) or opts.fit_menu <= 0 or opts.mapping:
            parser.error("--fit-menu needs a positive radius and --candidate with --start or "
                         "--track with an opening, without --map or --resume")
    if opts.menu_cues and not (opts.sync and opts.fit_menu):
        parser.error("--menu-cues needs --sync and --fit-menu")
    if opts.audit_menu:
        fixed = opts.candidate and (opts.start or opts.mapping)
        if (opts.audit_menu < 0 or opts.track is None or not (opts.prefix or opts.boot or fixed)
                or opts.resume or opts.preroll):
            parser.error("--audit-menu needs a positive radius, --track and a menu opening "
                         "before the selected gameplay, without --resume or --preroll")
    if opts.bad_lines < 0 or (opts.bad_lines and opts.pixel_limit is None):
        parser.error("--bad-lines needs --pixel-limit and a nonnegative count")
    if opts.pixel_limit is not None:
        if not 0 <= opts.pixel_limit <= 255 or opts.metric == "edges":
            parser.error("--pixel-limit needs a value in 0..255 and RGB or luma")
        if not (opts.candidate or opts.track is not None or opts.backtrack is not None):
            parser.error("--pixel-limit requires --track, --backtrack or --candidate")
    if opts.mapping and (opts.jitter or opts.find_start or opts.resume or opts.display):
        parser.error("--map fixes the timing and cannot use --jitter, --find-start, --resume or --display")
    if opts.metric == "edges" and any(v is not None for v in (opts.track, opts.exhaustive, opts.backtrack)):
        parser.error("--metric edges ranks hypotheses and cannot be used with hard limits.")
    if opts.metric == "luma" and opts.exhaustive is not None:
        parser.error("--exhaustive checks RGB channels and cannot use --metric luma")
    if opts.display and (opts.candidate or opts.track is not None or opts.exhaustive is not None
                         or opts.backtrack is not None or opts.jitter or opts.find_start or opts.audit
                         or opts.refine or opts.pads2 != [0] or opts.pads != pads("common")):
        parser.error("--display reads one controller, use --gap-pads for missing inputs and fixed timing")
    if opts.track is not None:
        if not 0 <= opts.track <= 255:
            parser.error("--track tolerance must be in 0..255")
        if opts.find_start or opts.refine:
            parser.error("--track requires a fixed start and cannot use --refine")
    if opts.backtrack is not None:
        if not 0 <= opts.backtrack <= 255:
            parser.error("--backtrack tolerance must be in 0..255")
        if opts.jitter or opts.find_start or opts.refine:
            parser.error("--backtrack requires fixed timing and start and cannot use --refine")
    if opts.exhaustive is not None:
        if not 0 <= opts.exhaustive <= 255:
            parser.error("--exhaustive tolerance must be in 0..255")
        if opts.audit or opts.refine:
            parser.error("--exhaustive already enumerates matches and cannot use --audit or --refine")
        if opts.jitter or opts.find_start:
            parser.error("--exhaustive requires fixed timing and start")


def check_paths(parser, opts, paths):
    if opts.review:
        paths.append(opts.review)
    if len({p.resolve() for p in paths}) != len(paths):
        parser.error("outputs must have different paths")
    for path in paths:
        if path.exists() or path.is_symlink() or not path.parent.is_dir():
            parser.error(f"choose a new file in an existing directory for {path}")


def print_constraints(c):
    baseline = c["minimum_outliers_without_opposites"]
    restricted = str(baseline) if baseline is not None else "no match within budget"
    print(f"Smallest per-picture outlier budget is {c['minimum_outliers']}. "
          f"Without opposing directions, {restricted}.")
    low, high = c["min_opposing_frames"], c["max_opposing_frames"]
    if low == high:
        unit = "row" if high == 1 else "rows"
        print(f"Every match has {low} inferred {unit} with opposing directions.")
    else:
        print(f"Matching histories include {low} to {high} inferred rows with opposing directions.")
    rows = c["forced_opposing_rows"]
    if rows:
        where = ", ".join(map(str, rows[:10]))
        rest = f" (and {len(rows) - 10} more)" if len(rows) > 10 else ""
        unit = "row" if len(rows) == 1 else "rows"
        print(f"All matches require opposing directions on movie {unit} {where}{rest}.")


def publish_directions(output, text, audit):
    from .opposition import companion
    import hashlib

    if audit["status"] != "complete":
        print(f"Direction audit incomplete at row {audit['stopped_at']} ({audit['status']}). No conclusion.")
        return
    print(f"Deleting directions only from existing opposing pairs, {audit['minimum_rows']} of "
          f"{len(audit['source_rows'])} opposing rows remain in a minimum replay.")
    if audit["edits"]:
        alternate = output.with_suffix(".reduced.rnm")
        data = companion(text, audit).encode()
        if hashlib.sha256(data).hexdigest() != audit["movie_sha256"]:
            raise ValueError("reduced RNM changed after replay")
        with alternate.open("xb") as file:
            file.write(data)
        print(f"Replayed {alternate} with equal raw pictures at all recorded times.")


def publish(options, report, text, gallery):
    patches = {k: report.pop(k) for k in ("cue_patches", "press_patches") if k in report}
    if text is not None:
        with options.output.open("x", encoding="utf-8", newline="\n") as file:
            file.write(text)
    with options.report.open("x", encoding="utf-8") as file:
        json.dump(report, file, indent=2, allow_nan=False)
        file.write("\n")
    if "lift" in report["search"]:
        data = report["search"]["lift"]
        print(f"Lift checked {data['probes']} representatives. {report['search']['trials']} frame trials "
              f"covered {data['logical_trials']} actions. {sum(data['fallbacks'].values())} probes declined.")
        if "game" in data:
            game = data["game"]
            print(f"Game lift {game['profile']['name']} shared {game['shared_actions']} actions across RAM variants. "
                  f"{game['joins']}/{game['checks']} reuse checks passed.")
    if text is None:
        at = report["search"]["movie_frame"]
        if report["status"] in ("trial_limit", "state_limit", "tracking_lost"):
            limit = report["status"].replace("_", " ")
            print(f"Inconclusive at movie frame {at} ({limit}). See {options.report}")
            return 3
        print(f"No match under the specified constraints at movie frame {at}. See {options.report}")
        return 1
    if gallery:
        report.update(patches)
        with options.review.open("x", encoding="utf-8") as file:
            file.write(page(report, gallery))
        print(f"Visual review in {options.review}")
    print_replay(options, report)
    if "alternate" in report.get("press_audit", {}):
        from .fewer import publish as publish_fewer
        publish_fewer(options.output, text, report["press_audit"])
    if "direction_audit" in report:
        publish_directions(options.output, text, report["direction_audit"])
        if report["direction_audit"]["status"] != "complete":
            return 3
    if report["status"] == "partial":
        print(f"Verified prefix only. Tracking stopped at movie frame {report['search']['movie_frame']} "
              f"({report['search']['reason']}). No cheating verdict.")
        return 3
    if report.get("press_audit", {}).get("status") == "trial_limit":
        print("Button audit reached its trial limit. The original movie still replayed.")
        return 3
    if "through" in report:
        event = report["through"].get("match")
        if not event:
            print("Selected pictures replayed, but the requested finish was not observed.")
            return 1
        print(f"Finish patch appeared at video {event['video_frame']} and movie row {event['movie_frame']}. "
              "Check the interval independently with verify --cues-from.")
        if "location" in report:
            from .cue_transfer import describe
            print(describe(report["location"]))
            if report["location"]["marks"] and not report["location"]["aligned"]:
                print("The transferred events disagree with the tracking clock. No automatic time selected.")
    return report_scope(report)


def print_menu(report):
    if "menu_fit" in report:
        menu = report["menu_fit"]
        print(f"Selected Start at movie row {menu['press']}, comparison begins at {menu['start_frame']}. "
              f"{len(menu['tied_presses'])} press timings tied.")
        for cut in menu.get("cues", []):
            if cut["status"] == "matched":
                error = menu["cue_errors"][cut["side"]]
                print(f"Cut {cut['side']} Start at picture {cut['video_frame']}, interval error {error:+g} rows.")
        if "pilot" in menu:
            pilot = menu["pilot"]
            print(f"Initial hold estimate {pilot['hold']} from {pilot['steps']} steps. "
                  f"{len(pilot['tied'])} of {pilot['tested']} holds tied.")
    if "menu_audit" in report:
        audit = report["menu_audit"]
        print(f"Checked {audit['tested']}/{audit['alternatives']} alternate Start positions. "
              f"{len(audit['fits'])} also fit {audit['steps']} gameplay rows. See menu_audit for unresolved timings.")


def print_replay(options, report):
    info = report["summary"]
    print(f"Replayed {options.output} from power-on. Report in {options.report}")
    print(f"{info['exact_pictures']}/{report['picture_count']} exact pictures, "
          f"mean RGB error {info['mean_mae']}, worst 8x8 error {info['worst_tile_mae']} "
          f"at video frame {info['worst_video_frame']}")
    if "worst_luma_mae" in info:
        print(f"Brightness scoring, worst 8x8 luma error {info['worst_luma_mae']} "
              f"at video frame {info['worst_luma_frame']}.")
    if "line_check" in info:
        lines = info["line_check"]
        print(f"Pixels over {lines['limit']} in {lines['affected']} of {report['picture_count']} pictures. "
              f"Scanline allowance exceeded in {lines['violations']} pictures.")
    if "resumed" in report["search"]:
        stats = report["search"]
        print(f"Rechecked {stats['resumed']} prior inputs and revised {stats['revised']}.")
    print_menu(report)
    if "press_audit" in report:
        from .presses import describe as describe_presses
        print(describe_presses(report["press_audit"]))
    if "holds" in report:
        holds = report["holds"]
        print(f"Changed {holds['changed']} rows while preserving all raw replay pictures. "
              f"Tested {holds['checked']} blocks in {holds['trial_steps']} steps.")
        if holds["independent_blocks"]:
            print(f"Disjoint substitutions give at least {holds['minimum_histories']} input histories "
                  "with those pictures.")
        if holds["limited"]:
            print("Hold search reached its trial limit. Later holds were left unchanged.")
    if report["search"].get("clock_edits"):
        edits = report["search"]["clock_edits"]
        print(f"Adjusted the observation clock {len(edits)} times, final offset {edits[-1]['drift']:+d} rows.")
    if "clock_audit" in report:
        from .clock_audit import describe as describe_clock
        print(describe_clock(report["clock_audit"]))
    if "same_raw" in report.get("mapping", {}):
        match = "matched" if report["mapping"]["same_raw"] else "differed from"
        print(f"The raw replay {match} the picture chain in the timing report.")
    if "timing" in report:
        from .timing import describe
        print(describe(report["timing"]))
    elif options.time:
        print("Timing unavailable because a mark is outside the verified prefix.")
    if "display_check" in report:
        check = report["display_check"]
        print(f"Matched the masked controller display on {check['equal']}/{check['readable']} readable pictures.")
        if "counter" in check:
            show_counter(check["counter"])
    if "edge_audit" in report:
        audit = report["edge_audit"]
        print(f"{audit['alternatives']}/{audit['tested']} tested button events can move within "
              f"±{audit['radius']} rows without changing sampled console pictures.")


def show_counter(counter):
    print(f"Display counter offset {counter['modal_offset']:+d} on "
          f"{counter['aligned']}/{counter['readable']} readable pictures.")
    audit = counter.get("audit")
    if audit:
        together = "All readings fit together." if audit["jointly_possible"] else "No alignment fits them all."
        print(f"{audit['included']} readings fit individually in the clock audit. {together}")


def report_scope(report):
    info = report["summary"]
    if report["mode"] == "display":
        source = report["display"]
        if "counter_fit" in source:
            fit = source["counter_fit"]
            print(f"Adaptive counter readings differed from strict masks on {fit['changed']} pictures, "
                  f"{fit['unreadable']} unreadable. Inspect display.counter_fit.edits.")
        print(f"{source['observed']} rows from the display, {source['gaps']} gaps, "
              f"{source['conflicts']} conflicts. Display readings are unverified. No cheating verdict.")
        return 0
    if report["history_scope"] in ("first_match", "candidate"):
        action = "Checked the supplied movie" if report["history_scope"] == "candidate" else (
            "Stopped at the first matching movie")
        print(f"{action}. Other histories may fit. No cheating verdict.")
        return 0
    count = report["histories"]
    labels = {"all_matches": ("matching history", "matching histories"),
              "hold_variants": ("hold history", "checked histories before and after changing holds"),
              "retained_ties": ("retained history (heuristic)", "retained ties (heuristic)"),
              "single_edits": ("replay after checking single-input alternatives",
                               "replays including single-input alternatives"),
              "sampled_edits": ("replay preserving the sampled pictures", "replays preserving the sampled pictures")}
    label = labels[report["history_scope"]][0 if count == "1" else 1]
    if len(count) > 18:
        count = (f"{len(count)}-digit count of" if count.isdecimal() else "Large number of")
    print(f"{count} {label}, {info['ambiguous_inputs']}/{len(report['inputs'])} "
          "inputs with alternatives. No cheating verdict.")
    if report["history_scope"] == "sampled_edits":
        print(f"{report['refinement']['raw_histories']} of these also preserve all "
              f"{info['missing_pictures']} unsampled pictures.")
    if "constraints" in report:
        print_constraints(report["constraints"])
    return 0


def sync_main(argv):
    from .sync import describe_sync, opening, synchronize
    parser = argparse.ArgumentParser(prog="sentar sync", description="Locate an opening in a recording.")
    recording_options(parser, review=False)
    opening_options(parser)
    parser.add_argument("-o", "--output", required=True, type=Path, help="new timing report (.json)")
    parser.set_defaults(candidate=None, review=None, send_candidate=False, find_start=0,
                        exhaustive=None, backtrack=None, outliers=0, frames=1800)
    options = parser.parse_args(argv)
    options.sync = options.frames
    check_recording(parser, options)
    check_opening(parser, options)
    check_paths(parser, options, [options.output])
    options.video_sha256 = digest(options.video)
    with opening(options):
        result = synchronize(options)
    with options.output.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2, allow_nan=False)
        file.write("\n")
    print(describe_sync(result))
    return 0 if result["status"] == "aligned" else 1


def prepare_recording(argv):
    parser = arguments()
    options = preset.parse(parser, argv)
    if options.extend:
        from . import continuation
        options = continuation.parse(parser, argv, options)
    validate(parser, options)
    if options.game_lift:
        from .game_lift import profile
        options.game_lift = profile(options.game_lift)
    if options.through:
        from .cue_transfer import area, template
        boxes, hashes, source = template(options.through)
        for box in boxes:
            area(options, box)
        options.cues, options.cue_hashes, options.cue_source = boxes, hashes, source
        options.cue_window = 8
        options.through = dict(box=boxes[1], after_rgb_sha256=hashes[1], source_sha256=source,
                               shift_limit=options.cue_shift or 0)
    check_display = options.check_display
    del options.check_display
    if options.display or check_display:
        from .display import exclusion, profile
        config, excluded = profile(options.display or check_display)
        if options.display:
            options.display = config
            if options.fit_counter and "counter" not in config:
                raise ValueError("--fit-counter requires a counter in the display profile")
        else:
            check_display = config
        masks = {tuple(rect) for rect in options.ignore}
        for box in excluded:
            extra = exclusion(box, options.shift)
            if tuple(extra) not in masks:
                masks.add(tuple(extra))
                options.ignore.append(extra)
    options.video_sha256 = digest(options.video)
    if options.extend:
        continuation.check_source(options)
        print(f"Rechecking {options.resume} movie rows from video picture {options.skip}. "
              f"The previous comparison covered {options.extend['previous_pictures']} pictures from here.",
              file=sys.stderr)
    counter_start = None
    if options.mapping:
        from .mapping import prepare
        prepare(options)
    if options.counter_start is not None:
        from .display import locate_counter
        counter_start = locate_counter(options)
        options.skip, options.start = counter_start["video_frame"], counter_start["movie_frame"]
        print(f"Counter start at video {options.skip} ↔ movie {options.start}. "
              f"Assuming {options.start} initial idle rows.", file=sys.stderr)
    return options, check_display, counter_start


def extract_main(argv):
    from .sync import align_start, opening
    options, check_display, counter_start = prepare_recording(argv)
    with opening(options), tempfile.TemporaryFile() as scratch:
        sync = align_start(options)
        attachments = stage_inputs(options, scratch)
        capture = Capture(scratch, preceding=bool(options.through and options.skip))
        decode(capture, options)
        if options.time and not options.skip <= options.time[0] < options.time[1] < options.skip + len(capture.index):
            raise ValueError("--time marks must lie in the selected video range after synchronization")
        if options.builder:
            result = remote(capture, options, attachments)
        else:
            result = solve(capture, options)
        if check_display and result[1] is not None:
            from .display import held_out
            result[0]["display_check"] = held_out(result[0], capture, check_display)
    report = result[0]
    if counter_start:
        report["counter_start"] = counter_start
    marks = options.time
    if not marks and report.get("location", {}).get("aligned"):
        marks = report["location"]["marks"]
    if marks and result[1] is not None and marks[1] < options.skip + report["picture_count"]:
        from .timing import measure, source_times
        report["timing"] = measure(report, *marks)
        if not options.time:
            report["through"]["timed"] = True
        if not options.raw:
            source_times(report["timing"], options.video)
    if sync:
        for field in ("rom_sha256", "region", "ratnes_sha256", "known_frames", "prefix_sha256"):
            key = "candidate_sha256" if field == "prefix_sha256" and options.candidate else field
            actual = report[key]
            if field == "known_frames" and "menu_fit" in report:
                actual = report["menu_fit"]["original_start"]
            if actual != sync[field]:
                raise ValueError("opening changed between synchronization and extraction")
        report["synchronization"] = sync
    if options.boot:
        report["boot"] = options.boot
    return publish(options, *result)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        if argv and argv[0] == "demo":
            from .demo import demo_main
            return demo_main(argv[1:])
        if argv and argv[0] == "continuity":
            from .continuity import continuity_main
            return continuity_main(argv[1:])
        if argv and argv[0] == "route":
            from .route import route_main
            return route_main(argv[1:])
        if argv and argv[0] == "inputs":
            from .inputs import inputs_main
            return inputs_main(argv[1:])
        if argv and argv[0] == "tally":
            from .tally import tally_main
            return tally_main(argv[1:])
        if argv and argv[0] == "verify":
            from .verify import verify_main
            return verify_main(argv[1:])
        if argv and argv[0] == "scan":
            from .scan import scan_main
            return scan_main(argv[1:])
        if argv and argv[0] == "compare":
            from .scan import scan_main
            return scan_main(argv[1:], comparison=True)
        if argv and argv[0] == "sync":
            return sync_main(argv[1:])
        if argv and argv[0] == "splits":
            from .splits import splits_main
            return splits_main(argv[1:])
        if argv and argv[0] == "time":
            from .timing import time_main
            return time_main(argv[1:])
        return extract_main(argv)
    except subprocess.CalledProcessError as exc:
        print(f"sentar: {exc.cmd[0]} exited with status {exc.returncode}", file=sys.stderr)
        return 2
    except (OSError, PipeClientError, ValueError) as exc:
        print(f"sentar: {exc}", file=sys.stderr)
        return 2
