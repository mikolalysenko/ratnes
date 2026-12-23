"""Command-line interface for `python3 tools/video`."""
from __future__ import annotations

import argparse
from datetime import datetime
import os
import sys
from typing import Optional, Sequence

from .exporter import VideoExportError, encode_video, export_clip, record_and_export
from .hud import HudConfig, parse_hud_items, parse_watch_spec
from .movie_util import (
    MovieUtilError,
    format_movie_info,
    inspect_movie,
    parse_position,
    trim_rnm,
)
from .pipe_client import ConsoleOptions, PipeClientError, parse_ratnes_cmd
from .presets import format_presets_table, region_fps, resolve_preset

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))


def _human_size(n: int) -> str:
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KiB"
    return f"{n / (1024 * 1024):.2f} MiB"


def _add_ratnes_args(p: argparse.ArgumentParser) -> None:
    grp = p.add_argument_group("emulator / hardware options")
    grp.add_argument("--ratnes", help="Path to ratnes binary (default: $RATNES, build/ratnes-dev, or PATH)")
    grp.add_argument(
        "--ratnes-cmd",
        help="Full command prefix to invoke ratnes (e.g. 'docker exec ... ratnes')",
    )
    grp.add_argument("--region", choices=("ntsc", "pal", "dendy"), help="Console region override")
    grp.add_argument("--ppu", help="PPU revision (e.g. 2C02G, 2C07, 2C03, 2C04-0001..4, 2C05)")
    grp.add_argument("--ppu-warmup", help="PPU warmup mode")
    grp.add_argument("--power-on-palette", help="Power-on palette option")
    grp.add_argument("--power-on-get-first", help="Power-on APU get/put parity")
    grp.add_argument("--power-on-dot-offset", help="Power-on PPU dot offset")
    grp.add_argument("--oam-addr-copies", help="OAMADDR copy behaviour")
    grp.add_argument("--reset-wiring", help="Reset wiring option")
    grp.add_argument("--fds-bios", help="FDS BIOS image path")
    grp.add_argument("--save-ram", help="Initial battery-backed save RAM image")
    grp.add_argument("--force", action="store_true", help="Ignore movie ROM SHA-256 mismatch")


def _add_encode_args(p: argparse.ArgumentParser, *, include_hud: bool = True) -> None:
    enc = p.add_argument_group("video & preset options")
    enc.add_argument(
        "-p", "--preset",
        help="Social-media preset (x, discord, youtube, vertical, gif, webm, lossless; default: infer from extension)",
    )
    enc.add_argument("--scale", type=int, help="Integer pixel-art scale factor (overrides preset)")
    enc.add_argument(
        "--aspect",
        choices=("square", "4:3", "ntsc"),
        help="Display aspect ratio (square = 1:1 pixels; 4:3/ntsc = crisp 8:7 NTSC PAR)",
    )
    enc.add_argument("--overscan", action="store_true", help="Crop classic 8px top + 8px bottom NTSC overscan")
    enc.add_argument("--fps", help="Output framerate (e.g. 60, 50, 30, or native)")
    enc.add_argument("--crf", type=int, help="Video quality CRF override (lower = higher quality)")
    enc.add_argument("--no-audio", action="store_true", help="Omit audio track")
    enc.add_argument("--loop", type=int, default=0, help="GIF loop count (0 = infinite; default: 0)")
    enc.add_argument(
        "--gif-dither",
        choices=("none", "bayer", "floyd_steinberg", "sierra2_4a"),
        help="GIF dithering mode (default: none for crisp flat NES pixels)",
    )
    enc.add_argument("--ffmpeg", help="Path to ffmpeg executable (default: PATH)")

    if include_hud:
        hud = p.add_argument_group("overlay & HUD options")
        hud.add_argument(
            "--hud",
            help="Comma-separated HUD elements outside the 256x240 frame: frame,time,pad1,pad2,ratnes",
        )
        hud.add_argument("--title", help="Top title banner rendered above the NES frame")
        hud.add_argument(
            "--watch",
            action="append",
            default=[],
            metavar="LABEL=ADDR[:ADDR2]",
            help="Live RAM byte watch in HUD (hex in 0000..07FF, e.g. --watch X=006D:0086); repeatable",
        )
        hud.add_argument("--watermark", action="store_true", help="Show small RATNES tag in bottom bar")


def _add_trim_args(p: argparse.ArgumentParser) -> None:
    tr = p.add_argument_group("clip range options")
    tr.add_argument("--start", help="Start position (frame e.g. 180 or 180f, seconds e.g. 3.5s, or MM:SS.sss)")
    tr.add_argument("--end", help="End position (exclusive; same syntax as --start)")
    tr.add_argument("--duration", help="Clip duration from start (same syntax as --start)")
    tr.add_argument(
        "--from-start",
        action="store_true",
        help="Begin clip at the movie's first Start button press (skips title screen idle)",
    )
    tr.add_argument(
        "--last",
        help="Capture only the last N frames/seconds of the movie (e.g. --last 15s for instant replay)",
    )


def _console_from_args(args: argparse.Namespace) -> ConsoleOptions:
    return ConsoleOptions(
        region=args.region,
        ppu=args.ppu,
        ppu_warmup=args.ppu_warmup,
        power_on_palette=args.power_on_palette,
        power_on_get_first=args.power_on_get_first,
        power_on_dot_offset=args.power_on_dot_offset,
        oam_addr_copies=args.oam_addr_copies,
        reset_wiring=args.reset_wiring,
        fds_bios=args.fds_bios,
        save_ram=args.save_ram,
        force=args.force,
    )


def _hud_from_args(args: argparse.Namespace) -> HudConfig:
    items = parse_hud_items(args.hud)
    watches = tuple(parse_watch_spec(spec) for spec in (args.watch or []))
    return HudConfig(
        title=args.title,
        items=items,
        watches=watches,
        watermark=bool(args.watermark),
    )


def _make_progress_cb(quiet: bool):
    if quiet or not sys.stderr.isatty():
        return None

    def _cb(done: int, total: int) -> None:
        pct = (100.0 * done / total) if total > 0 else 100.0
        sys.stderr.write(f"\rrendering {done}/{total} frames ({pct:5.1f}%)")
        if done >= total:
            sys.stderr.write("\n")
        sys.stderr.flush()

    return _cb


def _stem(path: str) -> str:
    return os.path.splitext(os.path.basename(path))[0] or "clip"


def _default_export_output(rom: str, movie: Optional[str], preset_name: Optional[str]) -> str:
    preset = resolve_preset(preset_name)
    base = _stem(movie) if movie else _stem(rom)
    return f"{base}.{preset.container}"


def _default_record_output(rom: str, preset_name: Optional[str]) -> str:
    preset = resolve_preset(preset_name)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    return f"{_stem(rom)}_{stamp}.{preset.container}"


def _default_encode_output(input_path: str, preset_name: Optional[str]) -> str:
    preset = resolve_preset(preset_name)
    return f"{_stem(input_path)}_{preset.name}.{preset.container}"


def _default_trim_output(movie: str) -> str:
    return f"{_stem(movie)}_trimmed.rnm"


def _cmd_export(args: argparse.Namespace) -> int:
    ratnes_cmd = parse_ratnes_cmd(args.ratnes, args.ratnes_cmd, REPO_ROOT)
    output_path = args.output or _default_export_output(args.rom, args.movie, args.preset)
    res = export_clip(
        rom=args.rom,
        output_path=output_path,
        ratnes_cmd=ratnes_cmd,
        movie=args.movie,
        console=_console_from_args(args),
        preset_name=args.preset,
        scale=args.scale,
        aspect=args.aspect,
        overscan=args.overscan,
        fps_out=args.fps,
        crf=args.crf,
        no_audio=args.no_audio,
        loop=args.loop,
        gif_dither=args.gif_dither,
        start=args.start,
        end=args.end,
        duration=args.duration,
        from_start=args.from_start,
        last=args.last,
        hud=_hud_from_args(args),
        ffmpeg_bin=args.ffmpeg,
        progress_cb=_make_progress_cb(args.quiet),
    )
    audio_tag = "+audio" if res.has_audio else "no-audio"
    print(
        f"wrote {res.output_path} ({res.frames} frames, {res.duration_sec:.2f} s "
        f"{res.region.upper()}, {_human_size(res.size_bytes)}, preset={res.preset}, {audio_tag})"
    )
    return 0


def _cmd_record(args: argparse.Namespace) -> int:
    ratnes_cmd = parse_ratnes_cmd(args.ratnes, args.ratnes_cmd, REPO_ROOT)
    output_path = args.output or _default_record_output(args.rom, args.preset)
    res, saved_movie = record_and_export(
        rom=args.rom,
        output_path=output_path,
        ratnes_cmd=ratnes_cmd,
        save_movie=args.save_movie,
        use_tk=args.tk,
        host=args.host,
        port=args.port,
        tk_scale=args.tk_scale,
        console=_console_from_args(args),
        preset_name=args.preset,
        scale=args.scale,
        aspect=args.aspect,
        overscan=args.overscan,
        fps_out=args.fps,
        crf=args.crf,
        no_audio=args.no_audio,
        loop=args.loop,
        gif_dither=args.gif_dither,
        start=args.start,
        end=args.end,
        duration=args.duration,
        from_start=args.from_start,
        last=args.last,
        hud=_hud_from_args(args),
        ffmpeg_bin=args.ffmpeg,
        progress_cb=_make_progress_cb(args.quiet),
    )
    audio_tag = "+audio" if res.has_audio else "no-audio"
    print(
        f"wrote {res.output_path} ({res.frames} frames, {res.duration_sec:.2f} s "
        f"{res.region.upper()}, {_human_size(res.size_bytes)}, preset={res.preset}, {audio_tag})"
    )
    if saved_movie:
        print(f"saved movie {saved_movie}")
    return 0


def _cmd_encode(args: argparse.Namespace) -> int:
    output_path = args.output or _default_encode_output(args.input, args.preset)
    res = encode_video(
        input_path=args.input,
        output_path=output_path,
        preset_name=args.preset,
        scale=args.scale,
        aspect=args.aspect,
        overscan=args.overscan,
        fps_out=args.fps,
        crf=args.crf,
        no_audio=args.no_audio,
        loop=args.loop,
        gif_dither=args.gif_dither,
        start_sec=args.start,
        duration_sec=args.duration,
        ffmpeg_bin=args.ffmpeg,
    )
    print(f"wrote {res.output_path} ({_human_size(res.size_bytes)}, preset={res.preset})")
    return 0


def _cmd_info(args: argparse.Namespace) -> int:
    info = inspect_movie(args.movie)
    print(format_movie_info(info))
    return 0


def _cmd_trim(args: argparse.Namespace) -> int:
    if args.end and args.duration:
        raise MovieUtilError("--end and --duration cannot be combined")
    output_path = args.output or _default_trim_output(args.movie)
    info = inspect_movie(args.movie)
    fps = region_fps(info.region)
    start_f = parse_position(args.start, fps) if args.start else 0
    end_f: Optional[int] = None
    if args.duration:
        end_f = start_f + parse_position(args.duration, fps)
    elif args.end:
        end_f = parse_position(args.end, fps)

    orig, kept = trim_rnm(args.movie, output_path, start=start_f, end=end_f)
    print(f"wrote {output_path} ({kept}/{orig} frames, slice [{start_f}:{start_f + kept}))")
    if start_f > 0:
        print(
            "note: start > 0 drops earlier power-on inputs; use `export --start` to keep exact power-on replay.",
            file=sys.stderr,
        )
    return 0


def _cmd_presets(_args: argparse.Namespace) -> int:
    print(format_presets_table())
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 tools/video",
        description="Record and export crisp NES clips from ratnes for social media.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # export
    p_exp = sub.add_parser(
        "export",
        help="Render a ROM + optional .rnm/.fm2/.bk2 movie directly to MP4, GIF, WebM, or MKV",
    )
    p_exp.add_argument("rom", help="Path to iNES or NES 2.0 ROM")
    p_exp.add_argument("-m", "--movie", help="Optional .rnm, .fm2, or .bk2 movie to replay")
    p_exp.add_argument(
        "-o", "--output",
        help="Output clip path (default: <movie-or-rom>.<preset-ext>, e.g. run.mp4)",
    )
    p_exp.add_argument("-q", "--quiet", action="store_true", help="Suppress progress indicator")
    _add_trim_args(p_exp)
    _add_encode_args(p_exp, include_hud=True)
    _add_ratnes_args(p_exp)
    p_exp.set_defaults(func=_cmd_export)

    # record
    p_rec = sub.add_parser(
        "record",
        help="Play interactively via tools/play/play.py and automatically export a clip on exit",
    )
    p_rec.add_argument("rom", help="Path to iNES or NES 2.0 ROM")
    p_rec.add_argument(
        "-o", "--output",
        help="Output clip path (default: <rom>_YYYYMMDD_HHMMSS.<preset-ext>)",
    )
    p_rec.add_argument("--save-movie", help="Keep the recorded .rnm movie at this path")
    p_rec.add_argument("--tk", action="store_true", help="Use tkinter desktop window instead of browser player")
    p_rec.add_argument("--host", default="127.0.0.1", help="Browser player bind host (default: 127.0.0.1)")
    p_rec.add_argument("--port", type=int, default=8080, help="Browser player HTTP port (default: 8080)")
    p_rec.add_argument("--tk-scale", type=int, default=2, help="Tkinter preview zoom (default: 2)")
    p_rec.add_argument("-q", "--quiet", action="store_true", help="Suppress progress indicator")
    _add_trim_args(p_rec)
    _add_encode_args(p_rec, include_hud=True)
    _add_ratnes_args(p_rec)
    p_rec.set_defaults(func=_cmd_record)

    # encode
    p_enc = sub.add_parser(
        "encode",
        help="Re-encode an existing capture or video with a social-media preset",
    )
    p_enc.add_argument("input", help="Input video file (e.g. archival.mkv or clip.mp4)")
    p_enc.add_argument(
        "-o", "--output",
        help="Output video/GIF path (default: <input>_<preset>.<ext>)",
    )
    p_enc.add_argument("--start", help="Optional ffmpeg -ss start offset (e.g. 00:05.0)")
    p_enc.add_argument("--duration", help="Optional ffmpeg -t duration (e.g. 12.5)")
    _add_encode_args(p_enc, include_hud=False)
    p_enc.set_defaults(func=_cmd_encode)

    # info
    p_info = sub.add_parser("info", help="Inspect a .rnm, .fm2, or .bk2 movie without running ratnes")
    p_info.add_argument("movie", help="Path to movie file")
    p_info.set_defaults(func=_cmd_info)

    # trim
    p_trim = sub.add_parser("trim", help="Slice a .rnm (or .bk2) movie to a frame/time range")
    p_trim.add_argument("movie", help="Input .rnm or .bk2 movie")
    p_trim.add_argument("-o", "--output", help="Output .rnm path (default: <movie>_trimmed.rnm)")
    p_trim.add_argument("--start", help="Start frame or time (default: 0)")
    p_trim.add_argument("--end", help="End frame or time (exclusive)")
    p_trim.add_argument("--duration", help="Duration from start")
    p_trim.set_defaults(func=_cmd_trim)

    # presets
    p_pre = sub.add_parser("presets", help="List built-in social-media presets")
    p_pre.set_defaults(func=_cmd_presets)

    return parser


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError, PipeClientError, MovieUtilError, VideoExportError) as exc:
        print(f"video: {exc}", file=sys.stderr)
        return 1
