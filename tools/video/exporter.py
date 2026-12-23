"""Core video export, transcode, and interactive record-and-export pipelines."""
from __future__ import annotations

import dataclasses
from fractions import Fraction
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from typing import Dict, List, Optional, Sequence, Tuple
import wave

from .hud import HudConfig, compose_frame
from .movie_util import MovieInfo, inspect_movie, prepare_movie_for_pipe, resolve_frame_range
from .pipe_client import ConsoleOptions, PipeSession, pixels_to_rgb24
from .presets import (
    OVERSCAN_CROP_Y,
    Preset,
    build_ffmpeg_command,
    build_mux_command,
    find_ffmpeg,
    region_fps,
    region_fps_str,
    resolve_preset,
)

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(os.path.dirname(HERE))
PLAY_SCRIPT = os.path.join(REPO_ROOT, "tools", "play", "play.py")


class VideoExportError(RuntimeError):
    """Raised when ffmpeg encoding or clip export fails."""


@dataclasses.dataclass(frozen=True)
class ExportResult:
    output_path: str
    frames: int
    region: str
    src_width: int
    src_height: int
    preset: str
    duration_sec: float
    size_bytes: int
    has_audio: bool


def _crop_overscan_rgb24(rgb: bytes, width: int, height: int, crop_y: int = OVERSCAN_CROP_Y) -> Tuple[bytes, int]:
    """Trim `crop_y` pixels from top and bottom of an RGB24 frame before HUD composition."""
    new_h = height - 2 * crop_y
    if new_h <= 0:
        raise VideoExportError("overscan crop removes entire frame")
    stride = width * 3
    return rgb[crop_y * stride:(height - crop_y) * stride], new_h


def _format_watches(session: PipeSession, hud: HudConfig) -> Dict[str, str]:
    values: Dict[str, str] = {}
    if not hud.watches:
        return values
    # Cache single-byte peeks per frame so multi-watch clips don't re-peek identical addrs.
    cache: Dict[int, int] = {}
    for w in hud.watches:
        parts: List[str] = []
        for addr in w.addrs:
            if addr not in cache:
                cache[addr] = session.peek(addr, 1)[0]
            parts.append(f"{cache[addr]:02X}")
        values[w.label] = "".join(parts)
    return values


def _run_checked(cmd: Sequence[str], label: str) -> None:
    proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise VideoExportError(f"{label} failed (exit {proc.returncode}): {err}")


def export_clip(
    *,
    rom: str,
    output_path: str,
    ratnes_cmd: Sequence[str],
    movie: Optional[str] = None,
    console: Optional[ConsoleOptions] = None,
    preset_name: Optional[str] = None,
    scale: Optional[int] = None,
    aspect: Optional[str] = None,
    overscan: bool = False,
    fps_out: Optional[str] = None,
    crf: Optional[int] = None,
    no_audio: bool = False,
    loop: int = 0,
    gif_dither: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    duration: Optional[str] = None,
    from_start: bool = False,
    last: Optional[str] = None,
    hud: Optional[HudConfig] = None,
    ffmpeg_bin: Optional[str] = None,
    progress_cb=None,
) -> ExportResult:
    """Render a ROM (+ optional movie) through `ratnes pipe` and encode with ffmpeg."""
    ff = find_ffmpeg(ffmpeg_bin)
    preset = resolve_preset(preset_name, output_path)
    eff_hud = hud if hud is not None else HudConfig()

    out_abs = os.path.abspath(output_path)
    out_parent = os.path.dirname(out_abs)
    if out_parent:
        os.makedirs(out_parent, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="ratnes-video-") as tmp_dir:
        pipe_movie: Optional[str] = None
        movie_info: Optional[MovieInfo] = None
        if movie is not None:
            pipe_movie, movie_info = prepare_movie_for_pipe(movie, tmp_dir, rom_path=rom)

        with PipeSession(ratnes_cmd, rom, movie=pipe_movie, console=console) as session:
            fps = region_fps(session.region)
            in_fps_str = region_fps_str(session.region)

            total_frames: Optional[int] = None
            first_start: Optional[int] = None
            if movie_info is not None:
                # Prefer ratnes's authoritative loaded movie length when available.
                total_frames = session.movie_total if session.movie_total > 0 else movie_info.frame_count
                first_start = movie_info.first_start_frame

            start_frame, end_frame = resolve_frame_range(
                total_frames,
                fps,
                start=start,
                end=end,
                duration=duration,
                from_start=from_start,
                last=last,
                first_start=first_start,
            )

            # Fast-forward to start_frame before capturing.
            if start_frame > 0:
                if movie_info is not None:
                    for _ in range(start_frame):
                        res = session.step_movie()
                        if res is None:
                            raise VideoExportError(
                                f"movie ended at frame {session.movie_cursor} before --start {start_frame}"
                            )
                else:
                    session.step_n(start_frame, 0, 0)

            nes_h = session.height - (2 * OVERSCAN_CROP_Y if overscan else 0)
            src_w, src_h = eff_hud.output_size(session.width, nes_h)

            want_audio = (not no_audio) and (not preset.is_gif) and (preset.audio_codec is not None)
            if want_audio:
                video_target = os.path.join(tmp_dir, f"video.{preset.container}")
                audio_wav_path = os.path.join(tmp_dir, "audio.wav")
                wav_file = wave.open(audio_wav_path, "wb")
                wav_file.setnchannels(1)
                wav_file.setsampwidth(2)
                wav_file.setframerate(session.sample_rate)
            else:
                video_target = out_abs
                audio_wav_path = None
                wav_file = None

            ff_cmd = build_ffmpeg_command(
                ff,
                src_w=src_w,
                src_h=src_h,
                in_fps=in_fps_str,
                output_path=video_target,
                preset=preset,
                audio_wav=None,
                video_input="-",
                is_raw_rgb=True,
                scale=scale,
                aspect=aspect,
                overscan=False,  # already cropped before HUD composition
                fps_out=fps_out,
                crf=crf,
                loop=loop,
                gif_dither=gif_dither,
                faststart=(False if want_audio else None),
            )

            ff_proc = subprocess.Popen(
                ff_cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
            )
            assert ff_proc.stdin is not None

            captured = 0
            audio_bytes_written = 0
            need_time = "time" in eff_hud.items
            need_pads = ("pad1" in eff_hud.items) or ("pad2" in eff_hud.items)
            need_watches = bool(eff_hud.watches)
            need_hud = eff_hud.has_top_bar or eff_hud.has_bottom_bar
            target_count = end_frame - start_frame

            try:
                for idx in range(start_frame, end_frame):
                    pad0, pad1 = 0, 0
                    if movie_info is not None:
                        if need_pads and idx < len(movie_info.pads):
                            pad0, pad1 = movie_info.pads[idx]
                        stepped = session.step_movie()
                        if stepped is None:
                            break
                        video_raw, audio_raw = stepped
                    else:
                        video_raw, audio_raw = session.step(0, 0)

                    if wav_file is not None and audio_raw:
                        wav_file.writeframesraw(audio_raw)
                        audio_bytes_written += len(audio_raw)

                    rgb = pixels_to_rgb24(video_raw, session.lut)
                    cur_h = session.height
                    if overscan:
                        rgb, cur_h = _crop_overscan_rgb24(rgb, session.width, cur_h)

                    if need_hud:
                        time_str = ""
                        if need_time:
                            time_str = session.time().hms_ms
                            if time_str.startswith("0:"):
                                time_str = time_str[2:]
                        watches = _format_watches(session, eff_hud) if need_watches else None
                        rgb = compose_frame(
                            rgb,
                            session.width,
                            cur_h,
                            eff_hud,
                            frame_num=session.frame,
                            time_str=time_str,
                            pad0=pad0,
                            pad1=pad1,
                            watch_values=watches,
                        )

                    try:
                        ff_proc.stdin.write(rgb)
                    except BrokenPipeError:
                        break
                    captured += 1
                    if progress_cb is not None and (captured % 60 == 0 or captured == target_count):
                        progress_cb(captured, target_count)
            finally:
                try:
                    ff_proc.stdin.close()
                except Exception:
                    pass
                if wav_file is not None:
                    wav_file.close()

            ff_err = b""
            if ff_proc.stderr is not None:
                ff_err = ff_proc.stderr.read()
                ff_proc.stderr.close()
            if ff_proc.stdout is not None:
                ff_proc.stdout.close()
            ff_proc.wait()
            if ff_proc.returncode != 0:
                msg = ff_err.decode("utf-8", errors="replace").strip()
                raise VideoExportError(f"ffmpeg video encode failed (exit {ff_proc.returncode}): {msg}")

            if captured == 0:
                raise VideoExportError("no frames were captured")

            has_audio = False
            if want_audio:
                assert audio_wav_path is not None
                if audio_bytes_written > 0:
                    mux_cmd = build_mux_command(ff, video_target, audio_wav_path, out_abs, preset)
                    _run_checked(mux_cmd, "ffmpeg audio mux")
                    has_audio = True
                else:
                    # No audio samples produced (e.g. silent stub): remux faststart or move.
                    if preset.faststart:
                        _run_checked(
                            [
                                ff, "-y", "-hide_banner", "-loglevel", "error",
                                "-i", video_target, "-c:v", "copy", "-an",
                                "-movflags", "+faststart", out_abs,
                            ],
                            "ffmpeg faststart remux",
                        )
                    else:
                        shutil.copyfile(video_target, out_abs)

            duration_sec = float(Fraction(captured) / fps)
            size_bytes = os.path.getsize(out_abs)
            return ExportResult(
                output_path=out_abs,
                frames=captured,
                region=session.region,
                src_width=src_w,
                src_height=src_h,
                preset=preset.name,
                duration_sec=duration_sec,
                size_bytes=size_bytes,
                has_audio=has_audio,
            )


def probe_video_stream(input_path: str, ffmpeg_bin: str) -> Optional[Tuple[int, int, str]]:
    """Return `(width, height, r_frame_rate)` using ffprobe if adjacent to ffmpeg or on PATH."""
    ff_dir = os.path.dirname(ffmpeg_bin)
    cand = os.path.join(ff_dir, "ffprobe") if ff_dir else None
    ffprobe = cand if (cand and os.path.isfile(cand)) else shutil.which("ffprobe")
    if not ffprobe:
        return None
    proc = subprocess.run(
        [
            ffprobe, "-v", "error",
            "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate",
            "-of", "json",
            input_path,
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        return None
    try:
        data = json.loads(proc.stdout.decode("utf-8"))
        streams = data.get("streams") or []
        if not streams:
            return None
        s0 = streams[0]
        return int(s0["width"]), int(s0["height"]), str(s0.get("r_frame_rate", "60/1"))
    except Exception:
        return None


def encode_video(
    *,
    input_path: str,
    output_path: str,
    preset_name: Optional[str] = None,
    scale: Optional[int] = None,
    aspect: Optional[str] = None,
    overscan: bool = False,
    fps_out: Optional[str] = None,
    crf: Optional[int] = None,
    no_audio: bool = False,
    loop: int = 0,
    gif_dither: Optional[str] = None,
    start_sec: Optional[str] = None,
    duration_sec: Optional[str] = None,
    ffmpeg_bin: Optional[str] = None,
) -> ExportResult:
    """Transcode an existing capture or video file with any social-media preset."""
    if not os.path.isfile(input_path):
        raise VideoExportError(f"input video not found: {input_path!r}")
    ff = find_ffmpeg(ffmpeg_bin)
    preset = resolve_preset(preset_name, output_path)

    probed = probe_video_stream(input_path, ff)
    src_w, src_h, in_fps = probed if probed is not None else (256, 240, "60/1")

    # If the source is already upscaled (> 320 px wide) and the user didn't pass --scale / --aspect,
    # avoid accidentally multiplying a 1024px video by 4x!
    eff_scale = scale
    eff_aspect = aspect
    if src_w > 320:
        if eff_scale is None:
            eff_scale = 1
        if eff_aspect is None:
            eff_aspect = "square"

    out_abs = os.path.abspath(output_path)
    out_parent = os.path.dirname(out_abs)
    if out_parent:
        os.makedirs(out_parent, exist_ok=True)

    cmd = build_ffmpeg_command(
        ff,
        src_w=src_w,
        src_h=src_h,
        in_fps=in_fps,
        output_path=out_abs,
        preset=preset,
        audio_wav=None,
        keep_input_audio=(not no_audio),
        video_input=input_path,
        is_raw_rgb=False,
        scale=eff_scale,
        aspect=eff_aspect,
        overscan=overscan,
        fps_out=fps_out,
        crf=crf,
        loop=loop,
        gif_dither=gif_dither,
        start_sec=start_sec,
        duration_sec=duration_sec,
    )
    _run_checked(cmd, "ffmpeg transcode")

    size_bytes = os.path.getsize(out_abs)
    return ExportResult(
        output_path=out_abs,
        frames=0,
        region="video",
        src_width=src_w,
        src_height=src_h,
        preset=preset.name,
        duration_sec=0.0,
        size_bytes=size_bytes,
        has_audio=(not no_audio and not preset.is_gif and preset.audio_codec is not None),
    )


def _materialize_ratnes_wrapper(ratnes_cmd: Sequence[str], tmp_dir: str) -> str:
    """If `ratnes_cmd` has multiple tokens, write a small shell wrapper for tools/play/play.py."""
    if len(ratnes_cmd) == 1:
        return ratnes_cmd[0]
    import shlex

    wrapper = os.path.join(tmp_dir, "ratnes-wrapper.sh")
    quoted = " ".join(shlex.quote(arg) for arg in ratnes_cmd)
    with open(wrapper, "w", encoding="utf-8", newline="\n") as f:
        f.write(f"#!/bin/sh\nexec {quoted} \"$@\"\n")
    os.chmod(wrapper, os.stat(wrapper).st_mode | stat.S_IXUSR)
    return wrapper


def record_and_export(
    *,
    rom: str,
    output_path: str,
    ratnes_cmd: Sequence[str],
    save_movie: Optional[str] = None,
    use_tk: bool = False,
    host: str = "127.0.0.1",
    port: int = 8080,
    tk_scale: int = 2,
    console: Optional[ConsoleOptions] = None,
    preset_name: Optional[str] = None,
    scale: Optional[int] = None,
    aspect: Optional[str] = None,
    overscan: bool = False,
    fps_out: Optional[str] = None,
    crf: Optional[int] = None,
    no_audio: bool = False,
    loop: int = 0,
    gif_dither: Optional[str] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    duration: Optional[str] = None,
    from_start: bool = False,
    last: Optional[str] = None,
    hud: Optional[HudConfig] = None,
    ffmpeg_bin: Optional[str] = None,
    progress_cb=None,
) -> Tuple[ExportResult, Optional[str]]:
    """Launch interactive play (`tools/play/play.py`), record a `.rnm`, and export on exit."""
    if not os.path.isfile(PLAY_SCRIPT):
        raise VideoExportError(f"play frontend not found: {PLAY_SCRIPT}")
    # Fail fast before the user plays if ffmpeg is missing or preset is invalid!
    ff = find_ffmpeg(ffmpeg_bin)
    resolve_preset(preset_name, output_path)

    with tempfile.TemporaryDirectory(prefix="ratnes-record-") as tmp_dir:
        ratnes_bin = _materialize_ratnes_wrapper(ratnes_cmd, tmp_dir)
        movie_path = os.path.abspath(save_movie) if save_movie else os.path.join(tmp_dir, "session.rnm")
        if save_movie:
            parent = os.path.dirname(movie_path)
            if parent:
                os.makedirs(parent, exist_ok=True)

        play_cmd = [sys.executable, PLAY_SCRIPT, rom, "--ratnes", ratnes_bin]
        if use_tk:
            play_cmd.extend(["--tk", "--movie-out", movie_path, "--scale", str(tk_scale)])
            if console and console.region:
                play_cmd.extend(["--region", console.region])
            print(
                "Recording in tkinter window — close the window when done to export clip.",
                file=sys.stderr,
                flush=True,
            )
        else:
            play_cmd.extend(["--host", host, "--port", str(port), "--record", movie_path])
            print(
                f"Recording in browser at http://{host}:{port}/ — press Ctrl-C here when done to export clip.",
                file=sys.stderr,
                flush=True,
            )

        proc = subprocess.Popen(play_cmd)
        try:
            proc.wait()
        except KeyboardInterrupt:
            # Give tools/play/play.py a clean shutdown so `ratnes pipe` flushes the .rnm!
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.terminate()
                proc.wait(timeout=3)

        if not os.path.isfile(movie_path):
            raise VideoExportError("recording did not produce a .rnm movie file")

        info = inspect_movie(movie_path)
        if info.frame_count == 0:
            raise VideoExportError("recorded 0 frames; nothing to export")

        print(
            f"Recorded {info.frame_count} frames ({info.duration_sec:.2f} s). Exporting to {output_path}...",
            file=sys.stderr,
            flush=True,
        )
        res = export_clip(
            rom=rom,
            output_path=output_path,
            ratnes_cmd=ratnes_cmd,
            movie=movie_path,
            console=console,
            preset_name=preset_name,
            scale=scale,
            aspect=aspect,
            overscan=overscan,
            fps_out=fps_out,
            crf=crf,
            no_audio=no_audio,
            loop=loop,
            gif_dither=gif_dither,
            start=start,
            end=end,
            duration=duration,
            from_start=from_start,
            last=last,
            hud=hud,
            ffmpeg_bin=ff,
            progress_cb=progress_cb,
        )
        return res, (movie_path if save_movie else None)
