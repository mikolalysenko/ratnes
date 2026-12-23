"""NES region framerates, social-media presets, and ffmpeg filter/command builders."""
from __future__ import annotations

import dataclasses
from fractions import Fraction
import shutil
from typing import Dict, List, Optional, Tuple

NES_WIDTH = 256
NES_HEIGHT = 240
OVERSCAN_CROP_Y = 8  # classic NTSC 8px top + 8px bottom -> 256x224

# Exact NES region frame rates derived from crystal / PPU frame dots:
#   NTSC : (236,250,000 / 11 Hz) / 4 / 89,341.5 avg dots = 39,375,000 / 655,171 (~60.098814 fps)
#   PAL  : (212,813,700 / 8 Hz)  / 5 / 106,392 dots      = 53,203,425 / 1,063,920 (~50.006979 fps)
#   Dendy: (212,813,700 / 8 Hz)  / 5 / 106,392 dots      = 53,203,425 / 1,063,920 (~50.006979 fps)
# Source: https://www.nesdev.org/wiki/Clock_rate
REGION_FPS: Dict[str, Fraction] = {
    "ntsc": Fraction(39_375_000, 655_171),
    "pal": Fraction(53_203_425, 1_063_920),
    "dendy": Fraction(53_203_425, 1_063_920),
}


@dataclasses.dataclass(frozen=True)
class Preset:
    name: str
    aliases: Tuple[str, ...]
    container: str
    description: str
    default_scale: int
    default_aspect: str  # "square" | "4:3"
    canvas: Optional[Tuple[int, int]]  # None = tightly fit scaled video; (W, H) = pad/matte
    matte_hex: str
    video_codec: str
    crf: Optional[int]
    audio_codec: Optional[str]
    audio_bitrate: Optional[str]
    default_fps: str  # "native" | "60" | "50" | "30"
    pix_fmt: Optional[str]
    faststart: bool
    is_gif: bool = False
    gif_dither: str = "none"


PRESETS: Tuple[Preset, ...] = (
    Preset(
        name="x",
        aliases=("twitter", "bluesky", "social", "mp4"),
        container="mp4",
        description="X / Twitter, Bluesky, Mastodon, GitHub (crisp 4x 4:3 H.264 + AAC)",
        default_scale=4,
        default_aspect="4:3",
        canvas=None,
        matte_hex="141418",
        video_codec="libx264",
        crf=18,
        audio_codec="aac",
        audio_bitrate="192k",
        default_fps="60",
        pix_fmt="yuv420p",
        faststart=True,
    ),
    Preset(
        name="discord",
        aliases=("chat",),
        container="mp4",
        description="Discord / Slack lightweight clip (3x 4:3 H.264 + AAC, small files)",
        default_scale=3,
        default_aspect="4:3",
        canvas=None,
        matte_hex="141418",
        video_codec="libx264",
        crf=21,
        audio_codec="aac",
        audio_bitrate="128k",
        default_fps="60",
        pix_fmt="yuv420p",
        faststart=True,
    ),
    Preset(
        name="youtube",
        aliases=("1080p", "yt"),
        container="mp4",
        description="YouTube / 1080p landscape (1920x1080 dark-matted 4:3, high quality)",
        default_scale=4,
        default_aspect="4:3",
        canvas=(1920, 1080),
        matte_hex="101014",
        video_codec="libx264",
        crf=16,
        audio_codec="aac",
        audio_bitrate="256k",
        default_fps="60",
        pix_fmt="yuv420p",
        faststart=True,
    ),
    Preset(
        name="vertical",
        aliases=("shorts", "reels", "tiktok", "9x16"),
        container="mp4",
        description="YouTube Shorts / Reels / TikTok (1080x1920 9:16 vertical matte)",
        default_scale=4,
        default_aspect="square",
        canvas=(1080, 1920),
        matte_hex="141418",
        video_codec="libx264",
        crf=18,
        audio_codec="aac",
        audio_bitrate="192k",
        default_fps="60",
        pix_fmt="yuv420p",
        faststart=True,
    ),
    Preset(
        name="gif",
        aliases=(),
        container="gif",
        description="Sharp animated GIF (two-pass palettegen/paletteuse, 2x, 30 fps)",
        default_scale=2,
        default_aspect="square",
        canvas=None,
        matte_hex="141418",
        video_codec="gif",
        crf=None,
        audio_codec=None,
        audio_bitrate=None,
        default_fps="30",
        pix_fmt=None,
        faststart=False,
        is_gif=True,
        gif_dither="none",
    ),
    Preset(
        name="webm",
        aliases=("vp9",),
        container="webm",
        description="Web / wiki clip (4x 4:3 VP9 + Opus)",
        default_scale=4,
        default_aspect="4:3",
        canvas=None,
        matte_hex="141418",
        video_codec="libvpx-vp9",
        crf=24,
        audio_codec="libopus",
        audio_bitrate="160k",
        default_fps="60",
        pix_fmt="yuv420p",
        faststart=False,
    ),
    Preset(
        name="lossless",
        aliases=("raw", "archival"),
        container="mkv",
        description="Lossless archival capture (1x square RGB H.264 crf 0 + PCM WAV audio)",
        default_scale=1,
        default_aspect="square",
        canvas=None,
        matte_hex="000000",
        video_codec="libx264rgb",
        crf=0,
        audio_codec="pcm_s16le",
        audio_bitrate=None,
        default_fps="native",
        pix_fmt="rgb24",
        faststart=False,
    ),
)

PRESET_BY_NAME: Dict[str, Preset] = {}
for _p in PRESETS:
    PRESET_BY_NAME[_p.name] = _p
    for _a in _p.aliases:
        PRESET_BY_NAME[_a] = _p


def resolve_preset(name: Optional[str], output_path: Optional[str] = None) -> Preset:
    """Resolve a preset by name/alias, or infer from output file extension."""
    if name:
        key = name.strip().lower()
        if key not in PRESET_BY_NAME:
            valid = ", ".join(p.name for p in PRESETS)
            raise ValueError(f"unknown preset {name!r} (choose from: {valid})")
        return PRESET_BY_NAME[key]
    if output_path:
        low = output_path.lower()
        if low.endswith(".gif"):
            return PRESET_BY_NAME["gif"]
        if low.endswith(".webm"):
            return PRESET_BY_NAME["webm"]
        if low.endswith(".mkv"):
            return PRESET_BY_NAME["lossless"]
    return PRESET_BY_NAME["x"]


def region_fps(region: str) -> Fraction:
    key = region.strip().lower()
    if key not in REGION_FPS:
        raise ValueError(f"unknown region {region!r} (expected ntsc, pal, or dendy)")
    return REGION_FPS[key]


def region_fps_str(region: str) -> str:
    frac = region_fps(region)
    return f"{frac.numerator}/{frac.denominator}"


def find_ffmpeg(explicit: Optional[str] = None) -> str:
    """Locate ffmpeg executable or raise FileNotFoundError with install instructions."""
    if explicit:
        found = shutil.which(explicit)
        if found:
            return found
        raise FileNotFoundError(f"ffmpeg binary not found: {explicit!r}")
    found = shutil.which("ffmpeg")
    if found:
        return found
    raise FileNotFoundError(
        "ffmpeg not found on PATH. Install it (e.g. `brew install ffmpeg` on macOS "
        "or `sudo apt install ffmpeg` on Debian/Ubuntu) or pass --ffmpeg PATH."
    )


def _even(n: int) -> int:
    return n if (n % 2 == 0) else (n + 1)


def compute_scaled_size(
    src_w: int,
    src_h: int,
    scale: int,
    aspect: str,
    canvas: Optional[Tuple[int, int]] = None,
) -> Tuple[int, int]:
    """Compute final crisp display width and height (even dimensions for yuv420p).

    For `4:3` / `ntsc`, uses the classic NTSC 8:7 pixel aspect ratio (256x240 -> 292.57x240),
    keeping vertical scaling strictly integer and rounding horizontal width to even pixels.
    """
    if scale < 1:
        raise ValueError("scale must be >= 1")
    out_h = src_h * scale
    if aspect == "square":
        out_w = src_w * scale
    elif aspect in ("4:3", "ntsc"):
        # 8:7 NTSC pixel aspect ratio matches 4:3 display on 256x224/240.
        out_w = _even(round(src_w * scale * 8 / 7))
    else:
        raise ValueError(f"unknown aspect {aspect!r} (expected square, 4:3, or ntsc)")

    if canvas is not None:
        cw, ch = canvas
        if out_w > cw or out_h > ch:
            ratio = min(cw / out_w, ch / out_h)
            out_w = max(2, _even(int(out_w * ratio)))
            out_h = max(2, _even(int(out_h * ratio)))
    return _even(out_w), _even(out_h)


def build_video_filter(
    src_w: int,
    src_h: int,
    preset: Preset,
    *,
    scale: Optional[int] = None,
    aspect: Optional[str] = None,
    overscan: bool = False,
    crop_top: int = 0,
    crop_bottom: int = 0,
    fps_out: Optional[str] = None,
    matte_hex: Optional[str] = None,
) -> str:
    """Build an ffmpeg `-vf` filtergraph that keeps NES pixels razor-sharp."""
    eff_scale = preset.default_scale if scale is None else scale
    eff_aspect = preset.default_aspect if aspect is None else aspect
    eff_matte = preset.matte_hex if matte_hex is None else matte_hex.lstrip("#")
    eff_fps = preset.default_fps if fps_out is None else fps_out

    filters: List[str] = []
    cur_w, cur_h = src_w, src_h

    if overscan and crop_top == 0 and crop_bottom == 0:
        crop_top = OVERSCAN_CROP_Y
        crop_bottom = OVERSCAN_CROP_Y

    if crop_top > 0 or crop_bottom > 0:
        new_h = cur_h - crop_top - crop_bottom
        if new_h <= 0:
            raise ValueError("overscan crop removes the entire frame")
        filters.append(f"crop={cur_w}:{new_h}:0:{crop_top}")
        cur_h = new_h

    final_w, final_h = compute_scaled_size(cur_w, cur_h, eff_scale, eff_aspect, preset.canvas)

    if eff_aspect == "square":
        if (final_w, final_h) != (cur_w, cur_h):
            flag = "lanczos" if (final_w < cur_w or final_h < cur_h) else "neighbor"
            filters.append(f"scale={final_w}:{final_h}:flags={flag}")
    else:
        # Crisp pixel-art 4:3 trick: integer nearest-neighbor prescale vertically,
        # then sharp lanczos horizontal stretch to target PAR so scanlines never blur.
        pre_w = cur_w * eff_scale
        pre_h = cur_h * eff_scale
        if eff_scale > 1:
            filters.append(f"scale={pre_w}:{pre_h}:flags=neighbor")
        if (final_w, final_h) != (pre_w, pre_h):
            filters.append(f"scale={final_w}:{final_h}:flags=lanczos")

    if preset.canvas is not None:
        cw, ch = preset.canvas
        filters.append(f"pad={cw}:{ch}:(ow-iw)/2:(oh-ih)/2:color=#{eff_matte}")

    if eff_fps and eff_fps != "native":
        filters.append(f"fps={eff_fps}")

    filters.append("setsar=1")
    return ",".join(filters)


def build_ffmpeg_command(
    ffmpeg_bin: str,
    *,
    src_w: int,
    src_h: int,
    in_fps: str,
    output_path: str,
    preset: Preset,
    audio_wav: Optional[str] = None,
    keep_input_audio: bool = False,
    video_input: str = "-",
    is_raw_rgb: bool = True,
    scale: Optional[int] = None,
    aspect: Optional[str] = None,
    overscan: bool = False,
    fps_out: Optional[str] = None,
    crf: Optional[int] = None,
    loop: int = 0,
    gif_dither: Optional[str] = None,
    start_sec: Optional[str] = None,
    duration_sec: Optional[str] = None,
    faststart: Optional[bool] = None,
) -> List[str]:
    """Assemble a complete ffmpeg CLI invocation for raw RGB24 or container input."""
    cmd: List[str] = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error"]

    if is_raw_rgb:
        cmd.extend([
            "-f", "rawvideo",
            "-pixel_format", "rgb24",
            "-video_size", f"{src_w}x{src_h}",
            "-framerate", in_fps,
            "-i", video_input,
        ])
    else:
        if start_sec is not None:
            cmd.extend(["-ss", str(start_sec)])
        cmd.extend(["-i", video_input])
        if duration_sec is not None:
            cmd.extend(["-t", str(duration_sec)])

    has_wav_audio = audio_wav is not None and preset.audio_codec is not None
    has_in_audio = (
        not is_raw_rgb
        and not has_wav_audio
        and keep_input_audio
        and preset.audio_codec is not None
    )
    if has_wav_audio:
        cmd.extend(["-i", audio_wav])

    vf = build_video_filter(
        src_w, src_h, preset,
        scale=scale, aspect=aspect, overscan=overscan, fps_out=fps_out,
    )

    if preset.is_gif:
        dither = gif_dither or preset.gif_dither
        # Single-command two-pass palettegen + paletteuse graph for razor-sharp pixel-art GIFs.
        # Avoids extra temp files while giving full per-clip optimal 256-color palette!
        dither_opt = "dither=none" if dither == "none" else f"dither={dither}"
        fc = (
            f"[0:v]{vf},split[s0][s1];"
            f"[s0]palettegen=stats_mode=diff[p];"
            f"[s1][p]paletteuse={dither_opt}"
        )
        cmd.extend(["-filter_complex", fc, "-loop", str(loop), output_path])
        return cmd

    cmd.extend(["-vf", vf])
    cmd.extend(["-c:v", preset.video_codec])
    eff_crf = preset.crf if crf is None else crf
    if preset.video_codec in ("libx264", "libx264rgb"):
        cmd.extend(["-preset", "medium"])
        if eff_crf is not None:
            cmd.extend(["-crf", str(eff_crf)])
        if preset.pix_fmt == "yuv420p":
            cmd.extend(["-profile:v", "high"])
    elif preset.video_codec == "libvpx-vp9":
        if eff_crf is not None:
            cmd.extend(["-crf", str(eff_crf), "-b:v", "0"])
        cmd.extend(["-row-mt", "1"])

    if preset.pix_fmt:
        cmd.extend(["-pix_fmt", preset.pix_fmt])

    if has_wav_audio:
        cmd.extend(["-map", "0:v:0", "-map", "1:a:0", "-c:a", preset.audio_codec])
        if preset.audio_bitrate:
            cmd.extend(["-b:a", preset.audio_bitrate])
        cmd.append("-shortest")
    elif has_in_audio:
        cmd.extend(["-map", "0:v:0", "-map", "0:a:0?", "-c:a", preset.audio_codec])
        if preset.audio_bitrate:
            cmd.extend(["-b:a", preset.audio_bitrate])
    else:
        cmd.append("-an")

    eff_faststart = preset.faststart if faststart is None else faststart
    if eff_faststart:
        cmd.extend(["-movflags", "+faststart"])

    cmd.append(output_path)
    return cmd


def build_mux_command(
    ffmpeg_bin: str,
    video_path: str,
    audio_wav: str,
    output_path: str,
    preset: Preset,
) -> List[str]:
    """Remux an already-encoded video stream with 48 kHz WAV audio without re-encoding video."""
    cmd: List[str] = [
        ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "error",
        "-i", video_path,
        "-i", audio_wav,
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-c:v", "copy",
    ]
    assert preset.audio_codec is not None
    cmd.extend(["-c:a", preset.audio_codec])
    if preset.audio_bitrate:
        cmd.extend(["-b:a", preset.audio_bitrate])
    cmd.append("-shortest")
    if preset.faststart:
        cmd.extend(["-movflags", "+faststart"])
    cmd.append(output_path)
    return cmd


def format_presets_table() -> str:
    """Return a formatted human-readable table of all presets."""
    lines = [
        f"{'Preset':<10} {'Aliases':<27} {'Ext':<5} {'Scale':<6} {'Aspect':<7} {'Canvas':<11} Description",
        "-" * 112,
    ]
    for p in PRESETS:
        aliases = ",".join(p.aliases) if p.aliases else "-"
        canvas = f"{p.canvas[0]}x{p.canvas[1]}" if p.canvas else "tight"
        lines.append(
            f"{p.name:<10} {aliases:<27} .{p.container:<4} {p.default_scale}x     "
            f"{p.default_aspect:<7} {canvas:<11} {p.description}"
        )
    return "\n".join(lines)
