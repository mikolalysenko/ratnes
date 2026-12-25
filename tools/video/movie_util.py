"""Pure-Python `.rnm`, `.fm2`, and `.bk2` movie inspection, trimming, and range parsing."""
from __future__ import annotations

import dataclasses
from fractions import Fraction
import os
import re
from typing import Dict, List, Optional, Sequence, Tuple

from .hud import BTN_START
from .presets import region_fps

# Canonical button order in .rnm and .fm2 files: bit 7 down to bit 0.
# Source: docs/movie-format.md
PAD_ORDER = "RLDUTSBA"
_PAD_BITS: Dict[str, int] = {
    "R": 0x80,
    "L": 0x40,
    "D": 0x20,
    "U": 0x10,
    "T": 0x08,
    "S": 0x04,
    "B": 0x02,
    "A": 0x01,
}

_POS_HMS_RE = re.compile(r"^(?:(\d+):)?(\d+):(\d+(?:\.\d+)?)$")
_POS_SEC_RE = re.compile(r"^(\d+(?:\.\d+)?)s$", re.IGNORECASE)
_POS_FRM_RE = re.compile(r"^(\d+)f?$", re.IGNORECASE)


class MovieUtilError(ValueError):
    """Raised on malformed movies or invalid clip range specifications."""


@dataclasses.dataclass
class MovieInfo:
    path: str
    fmt: str  # "rnm" | "fm2" | "bk2"
    region: str
    frame_count: int
    first_start_frame: Optional[int]
    resets: int
    power_cycles: int
    headers: Dict[str, str]
    pads: List[Tuple[int, int]]  # per-frame (pad0, pad1) bitmasks, as the emulator plays them

    @property
    def duration_sec(self) -> float:
        fps = region_fps(self.region)
        return float(Fraction(self.frame_count) / fps)


def parse_pad_str(text: str) -> int:
    """Parse an `.rnm`/`.fm2` controller token (`RLDUTSBA`, `.`, or `-`) into an 8-bit mask."""
    tok = text.strip()
    if not tok or tok == "-":
        return 0
    mask = 0
    if len(tok) == 8:
        for ch, bit_char in zip(tok, PAD_ORDER):
            if ch not in (".", " ", "-"):
                mask |= _PAD_BITS[bit_char]
        return mask
    # Fallback: match explicit button letters
    for ch in tok.upper():
        if ch in _PAD_BITS:
            mask |= _PAD_BITS[ch]
    return mask


def format_pad_str(mask: int) -> str:
    """Format an 8-bit controller mask as an `.rnm` `RLDUTSBA` string."""
    chars = [ch if (mask & _PAD_BITS[ch]) else "." for ch in PAD_ORDER]
    return "".join(chars)


def _parse_rnm_text(text: str, path: str, fmt: str = "rnm") -> MovieInfo:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "rnm 1":
        raise MovieUtilError(f"{path}: expected 'rnm 1' header on line 1")

    headers: Dict[str, str] = {}
    pads: List[Tuple[int, int]] = []
    resets = 0
    power_cycles = 0
    first_start: Optional[int] = None

    for lineno, raw in enumerate(lines[1:], 2):
        line = raw.strip()
        if not line:
            continue
        parts = line.split()
        tag = parts[0]
        if tag == "f":
            if len(parts) < 4:
                raise MovieUtilError(f"{path}:{lineno}: malformed frame line {line!r}")
            flags = parts[1]
            if "r" in flags:
                resets += 1
            if "p" in flags:
                power_cycles += 1
            p0 = parse_pad_str(parts[2])
            p1 = parse_pad_str(parts[3])
            if first_start is None and ((p0 & BTN_START) or (p1 & BTN_START)):
                first_start = len(pads)
            pads.append((p0, p1))
        elif tag == "fraw":
            if len(parts) < 4:
                raise MovieUtilError(f"{path}:{lineno}: malformed fraw line {line!r}")
            flags = parts[1]
            if "r" in flags:
                resets += 1
            if "p" in flags:
                power_cycles += 1
            p0 = int(parts[2], 16) if parts[2] != "-" else 0
            p1 = int(parts[3], 16) if parts[3] != "-" else 0
            if first_start is None and ((p0 & BTN_START) or (p1 & BTN_START)):
                first_start = len(pads)
            pads.append((p0 & 0xFF, p1 & 0xFF))
        elif tag == "e":
            # Cycle-stamped event; doesn't advance frame count.
            continue
        else:
            key = tag
            val = line[len(tag):].strip()
            if key != "comment":
                headers[key] = val

    region = headers.get("region", "ntsc").strip().lower()
    if region not in ("ntsc", "pal", "dendy"):
        region = "ntsc"

    return MovieInfo(
        path=path,
        fmt=fmt,
        region=region,
        frame_count=len(pads),
        first_start_frame=first_start,
        resets=resets,
        power_cycles=power_cycles,
        headers=headers,
        pads=pads,
    )


def _parse_fm2_text(text: str, path: str) -> MovieInfo:
    """Read an `.fm2` the way the emulator does (`crates/movie/src/fm2.rt`).

    FCEUX counts one frame after power-on that the console doesn't have, so the
    first frame line is dropped, with any reset or power flag on it. Frame k of
    the result is what the console sees in frame k; without this the overlay
    would show every button one picture late.
    """
    headers: Dict[str, str] = {}
    pads: List[Tuple[int, int]] = []
    resets = 0
    power_cycles = 0
    first_start: Optional[int] = None
    dropped_lead = False

    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("|"):
            segs = line.split("|")
            # Format: |cmd|port0|port1|port2|
            cmd = int(segs[1]) if len(segs) > 1 and segs[1].isdigit() else 0
            p0 = parse_pad_str(segs[2]) if len(segs) > 2 else 0
            p1 = parse_pad_str(segs[3]) if len(segs) > 3 else 0
            if not dropped_lead:
                dropped_lead = True
                if p0 or p1:
                    raise MovieUtilError(
                        f"{path}: first FM2 frame has buttons pressed; cannot drop power-on lead frame"
                    )
                continue
            if cmd & 1:
                resets += 1
            if cmd & 2:
                power_cycles += 1
            if first_start is None and ((p0 & BTN_START) or (p1 & BTN_START)):
                first_start = len(pads)
            pads.append((p0, p1))
        else:
            parts = line.split(None, 1)
            key = parts[0]
            val = parts[1].strip() if len(parts) > 1 else ""
            headers[key] = val

    pal_flag = headers.get("palFlag", "0").strip()
    region = "pal" if pal_flag == "1" else "ntsc"
    return MovieInfo(
        path=path,
        fmt="fm2",
        region=region,
        frame_count=len(pads),
        first_start_frame=first_start,
        resets=resets,
        power_cycles=power_cycles,
        headers=headers,
        pads=pads,
    )


def _convert_bk2_to_rnm_text(path: str, rom_path: Optional[str] = None) -> str:
    import sys

    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if repo_root not in sys.path:
        sys.path.insert(0, repo_root)
    from tools.movie import bk2_to_rnm

    try:
        return bk2_to_rnm.convert_bk2_file(path, rom_path=rom_path)
    except bk2_to_rnm.Bk2Error as exc:
        raise MovieUtilError(f"failed to convert {path}: {exc}") from exc


def inspect_movie(path: str, *, rom_path: Optional[str] = None) -> MovieInfo:
    """Inspect a `.rnm`, `.fm2`, or `.bk2` movie without launching the emulator."""
    low = path.lower()
    if low.endswith(".bk2"):
        rnm_text = _convert_bk2_to_rnm_text(path, rom_path=rom_path)
        return _parse_rnm_text(rnm_text, path, fmt="bk2")

    try:
        with open(path, "r", encoding="utf-8") as f:
            text = f.read()
    except OSError as exc:
        raise MovieUtilError(f"cannot read movie {path!r}: {exc}") from exc

    first_line = text.splitlines()[0].strip() if text.splitlines() else ""
    if first_line == "rnm 1" or low.endswith(".rnm"):
        return _parse_rnm_text(text, path, fmt="rnm")
    return _parse_fm2_text(text, path)


def prepare_movie_for_pipe(
    path: str,
    tmp_dir: str,
    *,
    rom_path: Optional[str] = None,
) -> Tuple[str, MovieInfo]:
    """Return `(pipe_movie_path, MovieInfo)`, transparently converting `.bk2` into `tmp_dir`."""
    low = path.lower()
    if low.endswith(".bk2"):
        rnm_text = _convert_bk2_to_rnm_text(path, rom_path=rom_path)
        out_rnm = os.path.join(tmp_dir, "converted.rnm")
        with open(out_rnm, "w", encoding="utf-8", newline="\n") as f:
            f.write(rnm_text)
        info = _parse_rnm_text(rnm_text, path, fmt="bk2")
        return out_rnm, info
    return path, inspect_movie(path, rom_path=rom_path)


def trim_rnm(
    src_path: str,
    dst_path: str,
    *,
    start: int = 0,
    end: Optional[int] = None,
) -> Tuple[int, int]:
    """Trim an `.rnm` movie to frames `[start, end)`, preserving headers.

    Returns `(original_frames, written_frames)`.
    Note: keeping `start == 0` preserves exact power-on replay fidelity; slicing
    `start > 0` creates a standalone movie starting from that frame's inputs.
    """
    if start < 0:
        raise MovieUtilError("start frame must be >= 0")
    if end is not None and end < start:
        raise MovieUtilError(f"end frame ({end}) must be >= start frame ({start})")

    low = src_path.lower()
    if low.endswith(".bk2"):
        text = _convert_bk2_to_rnm_text(src_path)
    else:
        try:
            with open(src_path, "r", encoding="utf-8") as f:
                text = f.read()
        except OSError as exc:
            raise MovieUtilError(f"cannot read movie {src_path!r}: {exc}") from exc

    lines = text.splitlines()
    if not lines or lines[0].strip() != "rnm 1":
        raise MovieUtilError(f"{src_path}: trim supports .rnm (or .bk2 converted to .rnm)")

    header_lines: List[str] = ["rnm 1"]
    frame_lines: List[str] = []
    event_lines: List[str] = []

    for raw in lines[1:]:
        line = raw.strip()
        if not line:
            continue
        tag = line.split()[0]
        if tag in ("f", "fraw"):
            frame_lines.append(line)
        elif tag == "e":
            event_lines.append(line)
        else:
            header_lines.append(line)

    total = len(frame_lines)
    eff_end = total if end is None else min(total, end)
    if start >= total and total > 0:
        raise MovieUtilError(f"start frame {start} is past end of movie ({total} frames)")
    kept = frame_lines[start:eff_end]

    out_lines = header_lines + kept
    if start == 0:
        out_lines.extend(event_lines)

    parent = os.path.dirname(os.path.abspath(dst_path))
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(dst_path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out_lines) + "\n")
    return total, len(kept)


def parse_position(spec: str, fps: Fraction) -> int:
    """Parse a frame or time specification into an integer frame count.

    Accepted forms:
      - `180` or `180f`    -> 180 frames
      - `4.5s`             -> round(4.5 * fps) frames
      - `0:04.5`           -> round(4.5 * fps) frames (MM:SS[.fff])
      - `1:02:03.5`        -> round(3723.5 * fps) frames (HH:MM:SS[.fff])
    """
    s = spec.strip()
    if not s:
        raise MovieUtilError("empty time/frame specification")

    m = _POS_FRM_RE.match(s)
    if m:
        return int(m.group(1))

    m = _POS_SEC_RE.match(s)
    if m:
        secs = Fraction(m.group(1))
        return int(round(secs * fps))

    m = _POS_HMS_RE.match(s)
    if m:
        hrs = int(m.group(1)) if m.group(1) else 0
        mins = int(m.group(2))
        secs = Fraction(m.group(3))
        total_secs = Fraction(hrs * 3600 + mins * 60) + secs
        return int(round(total_secs * fps))

    raise MovieUtilError(
        f"invalid position {spec!r} (expected frames like 300 or 300f, seconds like 5.5s, or MM:SS.sss)"
    )


def resolve_frame_range(
    total_frames: Optional[int],
    fps: Fraction,
    *,
    start: Optional[str] = None,
    end: Optional[str] = None,
    duration: Optional[str] = None,
    from_start: bool = False,
    last: Optional[str] = None,
    first_start: Optional[int] = None,
    default_no_movie_frames: int = 300,
) -> Tuple[int, int]:
    """Resolve `[start_frame, end_frame)` from CLI trim flags."""
    if last is not None:
        if total_frames is None:
            raise MovieUtilError("--last requires a movie with known length")
        if start is not None or from_start:
            raise MovieUtilError("--last cannot be combined with --start or --from-start")
        span = parse_position(last, fps)
        if span <= 0:
            raise MovieUtilError("--last duration must be > 0")
        eff_end = parse_position(end, fps) if end is not None else total_frames
        eff_end = min(eff_end, total_frames)
        eff_start = max(0, eff_end - span)
        return eff_start, eff_end

    if start is not None and from_start:
        raise MovieUtilError("--start and --from-start cannot be combined")

    if from_start:
        if first_start is None:
            eff_start = 0
        else:
            eff_start = first_start
    elif start is not None:
        eff_start = parse_position(start, fps)
    else:
        eff_start = 0

    if end is not None and duration is not None:
        raise MovieUtilError("--end and --duration cannot be combined")

    if duration is not None:
        span = parse_position(duration, fps)
        if span <= 0:
            raise MovieUtilError("--duration must be > 0")
        eff_end = eff_start + span
        if total_frames is not None:
            eff_end = min(eff_end, total_frames)
    elif end is not None:
        eff_end = parse_position(end, fps)
        if total_frames is not None:
            eff_end = min(eff_end, total_frames)
    elif total_frames is not None:
        eff_end = total_frames
    else:
        eff_end = eff_start + default_no_movie_frames

    if eff_end <= eff_start:
        raise MovieUtilError(
            f"empty frame range [{eff_start}, {eff_end}) (movie frames: {total_frames})"
        )
    return eff_start, eff_end


def format_movie_info(info: MovieInfo) -> str:
    """Format a concise multi-line report for `tools/video info`."""
    fps = region_fps(info.region)
    lines = [
        f"File:        {info.path}",
        f"Format:      {info.fmt}",
        f"Region:      {info.region.upper()} ({float(fps):.6f} fps)",
        f"Frames:      {info.frame_count} ({info.duration_sec:.3f} s)",
        f"First Start: {info.first_start_frame if info.first_start_frame is not None else 'none'}",
        f"Resets:      {info.resets} soft, {info.power_cycles} power",
    ]
    for key in ("rom-filename", "rom-sha256", "power-on.ram", "power-on.alignment", "rerecord-count"):
        if key in info.headers:
            lines.append(f"{key + ':':<13}{info.headers[key]}")
    return "\n".join(lines)
