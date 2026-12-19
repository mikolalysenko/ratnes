#!/usr/bin/env python3
"""Convert FCEUX (.fm2) and BizHawk (.bk2) NES movies to ratnes .pad format.

Python 3 standard library only. Compatible with Python 3.9+.

Shared .pad format:
  Optional header lines `# key: value` (rom_sha1_file, source, region, frames,
  power_on). Then one line per frame: 8 characters for controller 1 in order
  `RLDUTSBA` (letter if held, `.` if not), optionally `|` and 8 more for
  controller 2, optionally ` reset` (soft reset during this frame).

  Frame 0 is the first frame after power-on in ratnes's numbering (ending at
  the first start of vertical blank). An FM2 movie's frame k is ratnes's
  frame k-1, so its first input line is dropped during conversion.

References:
  - FM2: https://fceux.com/web/help/fm2.html
  - BK2: https://tasvideos.org/Bizhawk/BK2Format
"""
from __future__ import annotations

import argparse
import base64
import dataclasses
import hashlib
import io
import json
import os
import sys
import zipfile
from typing import Dict, List, Optional, Sequence, Tuple

PAD_ORDER = "RLDUTSBA"
LEGACY_FORMATS = {
    ".fcm": "FCE Ultra movie (legacy binary FCM)",
    ".fmv": "Famtasia movie (legacy FMV)",
    ".vmv": "VirtuaNES movie (legacy VMV)",
    ".bkm": "BizHawk pre-1.7.2 movie (legacy BKM)",
    ".smv": "Snes9x movie (wrong system)",
    ".nmg": "Nintendulator movie (legacy NMG)",
    ".nmv": "Nintendulator movie (legacy NMV)",
    ".nsv": "NESoid/legacy movie (NSV)",
    ".ymv": "legacy YMV movie",
}

FM2_BTN_NAMES = {
    0: "A",
    1: "B",
    2: "S",
    3: "T",
    4: "U",
    5: "D",
    6: "L",
    7: "R",
}


class UnsupportedFormatError(Exception):
    """Raised for legacy or unknown movie formats that cannot be converted."""


@dataclasses.dataclass
class MovieResult:
    """Converted movie data, metadata, and any features .pad cannot express."""

    pad_lines: List[str]
    format: str
    headers: Dict[str, str]
    region: str = "ntsc"
    rom_md5: Optional[str] = None
    rom_sha1: Optional[str] = None
    rom_crc32: Optional[str] = None
    rom_name: Optional[str] = None
    power_on: Optional[str] = None
    has_p2: bool = False
    issues: List[str] = dataclasses.field(default_factory=list)
    soft_reset_frames: List[int] = dataclasses.field(default_factory=list)
    power_cycle_frames: List[int] = dataclasses.field(default_factory=list)
    dropped_leading_frames: int = 0
    raw_frame_count: int = 0

    def add_issue(self, code: str) -> None:
        if code not in self.issues:
            self.issues.append(code)

    @property
    def convertible_cleanly(self) -> bool:
        """True if no feature was lost that prevents faithful .pad replay."""
        blocking = {
            "starts_from_savestate",
            "starts_from_saveram",
            "power_cycle",
            "zapper",
            "expansion_device",
            "other_device",
            "four_players",
            "fds",
            "vs_system",
            "analog_input",
            "subframe_input",
            "binary_unhandled",
            "pal",
        }
        return not any(i in blocking for i in self.issues)


def _decode_fm2_checksum(raw: str) -> Optional[str]:
    """Decode FM2 `romChecksum` (`base64:<16-byte MD5>`) to lowercase hex."""
    val = raw.strip()
    if val.startswith("base64:"):
        b64 = val[len("base64:") :].strip()
        try:
            digest = base64.b64decode(b64)
        except Exception:
            return None
        if len(digest) == 16:
            return digest.hex()
        try:
            text = digest.decode("ascii").strip().lower()
            if len(text) == 32 and all(c in "0123456789abcdef" for c in text):
                return text
        except Exception:
            pass
    elif len(val) == 32 and all(c in "0123456789abcdefABCDEF" for c in val):
        return val.lower()
    return None


def _norm_pad_8(field: str) -> str:
    """Normalize an 8-char FM2 gamepad field to `RLDUTSBA`."""
    if not field:
        return "........"
    padded = (field + "........")[:8]
    return "".join(
        PAD_ORDER[i] if padded[i] not in (".", " ") else "." for i in range(8)
    )


def _byte_to_pad_8(b: int) -> str:
    """Decode one binary FM2 gamepad byte (bit0=A .. bit7=R) to `RLDUTSBA`."""
    # PAD_ORDER indices: R=0, L=1, D=2, U=3, T=4, S=5, B=6, A=7
    bits = [7, 6, 5, 4, 3, 2, 1, 0]
    return "".join(PAD_ORDER[i] if (b & (1 << bits[i])) else "." for i in range(8))


def _parse_fm2_headers(data: bytes) -> Tuple[Dict[str, str], int, bool]:
    """Parse ASCII header lines until the first `|` byte.

    Returns (headers, input_offset, has_pipe).
    """
    headers: Dict[str, str] = {}
    pos = 0
    n = len(data)
    while pos < n:
        if data[pos : pos + 1] == b"|":
            return headers, pos, True
        nl = data.find(b"\n", pos)
        if nl == -1:
            line_bytes = data[pos:]
            pos = n
        else:
            line_bytes = data[pos:nl]
            pos = nl + 1
        line = line_bytes.rstrip(b"\r").decode("utf-8", errors="replace")
        if not line.strip():
            continue
        parts = line.split(" ", 1)
        key = parts[0]
        val = parts[1] if len(parts) > 1 else ""
        if key in ("comment", "subtitle") and key in headers:
            headers[key] = headers[key] + "\n" + val
        else:
            headers[key] = val
    return headers, pos, False


def _fm2_header_metadata(headers: Dict[str, str], res: MovieResult) -> Tuple[int, int, int, bool, Optional[int], bool]:
    """Populate MovieResult metadata from FM2 headers and return layout flags."""
    res.rom_name = headers.get("romFilename") or None
    if "romChecksum" in headers:
        res.rom_md5 = _decode_fm2_checksum(headers["romChecksum"])
    if headers.get("palFlag", "0").strip() == "1":
        res.region = "pal"
        res.add_issue("pal")
    if headers.get("FDS", "0").strip() == "1":
        res.add_issue("fds")
    if "savestate" in headers and headers["savestate"].strip():
        res.add_issue("starts_from_savestate")
    if "RAMInitOption" in headers or "ramInitOption" in headers:
        opt = headers.get("RAMInitOption", headers.get("ramInitOption", ""))
        seed = headers.get("RAMInitSeed", headers.get("ramInitSeed", ""))
        res.power_on = f"fm2_ram_init={opt}" + (f",seed={seed}" if seed else "")
    fourscore = headers.get("fourscore", "0").strip() == "1"
    port0 = _safe_int(headers.get("port0", "1"), 1)
    port1 = _safe_int(headers.get("port1", "1"), 1)
    port2 = _safe_int(headers.get("port2", "0"), 0)
    if fourscore:
        res.add_issue("four_players")
    else:
        for p in (port0, port1):
            if p == 2:
                res.add_issue("zapper")
            elif p not in (0, 1):
                res.add_issue("other_device")
    if port2 != 0:
        res.add_issue("expansion_device")
    length_raw = headers.get("length")
    max_len = _safe_int(length_raw, -1) if length_raw is not None else -1
    max_frames = max_len if max_len >= 0 else None
    is_binary = headers.get("binary", "0").strip() == "1"
    return port0, port1, port2, fourscore, max_frames, is_binary


def _safe_int(val: str, default: int = 0) -> int:
    try:
        return int(val.strip())
    except (ValueError, AttributeError):
        return default


def _parse_fm2_binary(
    payload: bytes,
    port0: int,
    port1: int,
    fourscore: bool,
    max_frames: Optional[int],
    res: MovieResult,
) -> List[Tuple[str, Optional[str], int]]:
    """Decode FM2 binary input records starting after the leading `|` byte."""
    if payload.startswith(b"|"):
        payload = payload[1:]
    p0_size = 1 if port0 == 1 else (12 if port0 == 2 else 0)
    p1_size = 1 if port1 == 1 else (12 if port1 == 2 else 0)
    rec_size = 1 + (4 if fourscore else p0_size + p1_size)
    if rec_size <= 1 and not fourscore and (port0 == 0 and port1 == 0):
        rec_size = 1
    frames: List[Tuple[str, Optional[str], int]] = []
    pos = 0
    while pos + rec_size <= len(payload):
        if max_frames is not None and len(frames) >= max_frames:
            break
        rec = payload[pos : pos + rec_size]
        pos += rec_size
        cmd = rec[0]
        off = 1
        if fourscore:
            p1 = _byte_to_pad_8(rec[off])
            p2 = _byte_to_pad_8(rec[off + 1])
            frames.append((p1, p2, cmd))
        else:
            p1 = _byte_to_pad_8(rec[off]) if port0 == 1 else "........"
            off += p0_size
            p2 = _byte_to_pad_8(rec[off]) if port1 == 1 else None
            frames.append((p1, p2, cmd))
    if pos < len(payload) and (max_frames is None or len(frames) < max_frames):
        res.add_issue("truncated_binary_record")
    return frames


def _parse_fm2_text(
    payload: bytes,
    port0: int,
    port1: int,
    fourscore: bool,
    max_frames: Optional[int],
) -> List[Tuple[str, Optional[str], int]]:
    """Decode FM2 ASCII text input records."""
    frames: List[Tuple[str, Optional[str], int]] = []
    text = payload.decode("utf-8", errors="replace")
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line.startswith("|"):
            continue
        if max_frames is not None and len(frames) >= max_frames:
            break
        parts = line.split("|")
        # Leading empty before first '|', then cmd, port0, port1, ...
        cmd = _safe_int(parts[1], 0) if len(parts) > 1 else 0
        if fourscore:
            p1 = _norm_pad_8(parts[2]) if len(parts) > 2 else "........"
            p2 = _norm_pad_8(parts[3]) if len(parts) > 3 else None
        else:
            p1_field = parts[2] if len(parts) > 2 else ""
            p2_field = parts[3] if len(parts) > 3 else ""
            p1 = _norm_pad_8(p1_field) if port0 == 1 else "........"
            if port1 == 1:
                p2: Optional[str] = _norm_pad_8(p2_field)
            else:
                p2 = None
        frames.append((p1, p2, cmd))
    return frames


def _record_cmd_issues(cmd: int, frame_idx: int, res: MovieResult) -> bool:
    """Record command-bit issues for one frame. Returns True if soft reset."""
    soft_reset = bool(cmd & 1)
    if soft_reset:
        res.soft_reset_frames.append(frame_idx)
    if cmd & 2:
        res.power_cycle_frames.append(frame_idx)
        res.add_issue("power_cycle")
    if cmd & 12:
        res.add_issue("fds")
    if cmd & 16:
        res.add_issue("vs_system")
    return soft_reset


def convert_fm2(data: bytes, source: str = "", drop_first: int = 1) -> MovieResult:
    """Convert FM2 movie bytes into a MovieResult.

    Per shared definitions, FM2's frame k is ratnes's frame k-1, so drop_first
    defaults to 1 (dropping FM2's initial input line).
    """
    headers, offset, has_pipe = _parse_fm2_headers(data)
    res = MovieResult(pad_lines=[], format="fm2", headers=headers)
    if source:
        res.headers["_source"] = source
    port0, port1, _port2, fourscore, max_frames, is_binary = _fm2_header_metadata(headers, res)
    if not has_pipe:
        return res
    payload = data[offset:]
    if is_binary:
        raw_frames = _parse_fm2_binary(payload, port0, port1, fourscore, max_frames, res)
    else:
        raw_frames = _parse_fm2_text(payload, port0, port1, fourscore, max_frames)
    res.raw_frame_count = len(raw_frames)
    res.has_p2 = (port1 == 1) or fourscore
    dropped = min(drop_first, len(raw_frames))
    res.dropped_leading_frames = dropped
    if dropped > 0:
        for i in range(dropped):
            _cmd = raw_frames[i][2]
            if _cmd & 1:
                res.add_issue("dropped_frame_soft_reset")
            if _cmd & 2:
                res.add_issue("dropped_frame_power_cycle")
    for idx, (p1, p2, cmd) in enumerate(raw_frames[dropped:]):
        soft_reset = _record_cmd_issues(cmd, idx, res)
        line = f"{p1}|{p2}" if p2 is not None else p1
        if soft_reset:
            line += " reset"
        res.pad_lines.append(line)
    if res.soft_reset_frames:
        res.add_issue("soft_reset")
    return res


def _parse_bk2_headers(text: str) -> Dict[str, str]:
    headers: Dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        key = parts[0]
        val = parts[1] if len(parts) > 1 else ""
        headers[key] = val
    return headers


def _identify_bk2_hash(val: str, res: MovieResult) -> None:
    """Assign BK2 `SHA1` field, which docs note may hold CRC32, MD5, or SHA1."""
    clean = val.strip().lower()
    if not clean or not all(c in "0123456789abcdef" for c in clean):
        return
    if len(clean) == 40:
        res.rom_sha1 = clean
    elif len(clean) == 32:
        res.rom_md5 = clean
    elif len(clean) == 8:
        res.rom_crc32 = clean


def _parse_bk2_sync_settings(raw: str, res: MovieResult) -> None:
    if not raw.strip():
        return
    try:
        cfg = json.loads(raw)
    except Exception:
        res.add_issue("unparseable_sync_settings")
        return
    if not isinstance(cfg, dict):
        return
    # BizHawk sometimes wraps settings under {"o": {...}}.
    inner = cfg.get("o") if isinstance(cfg.get("o"), dict) else cfg
    region = inner.get("RegionOverride", inner.get("Region", ""))
    if isinstance(region, int):
        # NES+NESSyncSettings.RegionOverride: 0=Auto, 1=NTSC, 2=PAL, 3=Dendy.
        if region == 2:
            res.region = "pal"
            res.add_issue("pal")
        elif region == 3:
            res.region = "dendy"
            res.add_issue("dendy")
    else:
        rlow = str(region).lower()
        if "pal" in rlow:
            res.region = "pal"
            res.add_issue("pal")
        elif "dendy" in rlow:
            res.region = "dendy"
            res.add_issue("dendy")
    dump = json.dumps(inner).lower()
    if "zapper" in dump:
        res.add_issue("zapper")
    if "fourscore" in dump and ('"fourscore": true' in dump or '"fourscore":true' in dump):
        res.add_issue("four_players")
    if "famicom" in dump and ("arkanoid" in dump or "vaus" in dump or "paddle" in dump):
        res.add_issue("other_device")
    if "ramstate" in inner or "RamState" in inner:
        rs = inner.get("RamState", inner.get("ramstate"))
        res.power_on = f"bk2_ram_state={rs}"


def _parse_bk2_logkey_columns(logkey_line: str, res: MovieResult) -> List[Tuple[str, str]]:
    """Map BK2 LogKey entries to (kind, token) descriptors.

    BizHawk NES LogKey typically looks like:
      LogKey:#Reset|Power|#P1 Up|P1 Down|P1 Left|P1 Right|P1 Start|P1 Select|P1 B|P1 A|#P2 ...|
    where each pipe-delimited entry is one boolean column (or analog column).
    """
    body = logkey_line[len("LogKey:") :] if logkey_line.startswith("LogKey:") else logkey_line
    cols: List[Tuple[str, str]] = []
    for raw in body.split("|"):
        name = raw.strip().lstrip("#").strip()
        if not name:
            continue
        low = name.lower()
        if low in ("reset", "soft reset", "p1 reset"):
            cols.append(("reset", name))
        elif low in ("power", "hard reset", "power cycle"):
            cols.append(("power", name))
        elif low == "reset cycle":
            res.add_issue("subframe_input")
            cols.append(("reset_cycle", name))
        elif "fds" in low:
            res.add_issue("fds")
            cols.append(("other", name))
        elif "coin" in low or low.startswith("vs "):
            res.add_issue("vs_system")
            cols.append(("other", name))
        elif "zapper" in low:
            res.add_issue("zapper")
            cols.append(("other", name))
        elif any(k in low for k in ("paddle", "arkanoid", "vaus", "mouse", "power pad", "snes")):
            res.add_issue("other_device")
            cols.append(("other", name))
        elif low.startswith("p3 ") or low.startswith("p4 "):
            res.add_issue("four_players")
            cols.append(("other", name))
        elif low.startswith("p1 "):
            btn = _bk2_btn_letter(low[3:].strip())
            cols.append(("p1", btn) if btn else ("other", name))
        elif low.startswith("p2 "):
            btn = _bk2_btn_letter(low[3:].strip())
            cols.append(("p2", btn) if btn else ("other", name))
        else:
            cols.append(("other", name))
    return cols


def _bk2_btn_letter(name: str) -> Optional[str]:
    mapping = {
        "right": "R",
        "r": "R",
        "left": "L",
        "l": "L",
        "down": "D",
        "d": "D",
        "up": "U",
        "u": "U",
        "start": "T",
        "t": "T",
        "select": "S",
        "s": "S",
        "b": "B",
        "a": "A",
    }
    return mapping.get(name)


def _extract_bk2_frame_tokens(line: str, cols: List[Tuple[str, str]], res: MovieResult) -> List[str]:
    """Flatten one BK2 `|...|` frame line into one token per LogKey column."""
    inner = line.strip()
    if inner.startswith("|"):
        inner = inner[1:]
    if inner.endswith("|"):
        inner = inner[:-1]
    tokens: List[str] = []
    has_reset_cycle = any(kind == "reset_cycle" for kind, _ in cols)
    if "," in inner and not has_reset_cycle:
        res.add_issue("analog_input")
    for seg in inner.split("|"):
        if "," in seg:
            parts = seg.split(",")
            for part in parts[:-1]:
                tokens.append(part.strip())
            tail = parts[-1]
            # Tail after the last comma holds boolean chars (e.g. "0,..") unless empty.
            # Keep pure integer analog values (e.g. Zapper "100,50,1") intact as one token.
            if tail:
                if tail.strip().isdigit() and not has_reset_cycle:
                    tokens.append(tail.strip())
                else:
                    for ch in tail:
                        tokens.append(ch)
        else:
            for ch in seg:
                tokens.append(ch)
    if len(tokens) > len(cols) and cols:
        res.add_issue("logkey_length_mismatch")
    return tokens


def _parse_bk2_input_log(
    text: str,
    res: MovieResult,
    drop_first: int = 0,
) -> List[str]:
    lines = text.splitlines()
    logkey = ""
    frame_lines: List[str] = []
    for raw in lines:
        s = raw.strip()
        if s.startswith("LogKey:"):
            logkey = s
        elif s.startswith("|"):
            frame_lines.append(s)
    cols = _parse_bk2_logkey_columns(logkey, res) if logkey else []
    has_p2 = any(kind == "p2" for kind, _ in cols)
    res.has_p2 = has_p2
    res.raw_frame_count = len(frame_lines)
    dropped = min(drop_first, len(frame_lines))
    res.dropped_leading_frames = dropped
    out: List[str] = []
    for idx, line in enumerate(frame_lines[dropped:]):
        tokens = _extract_bk2_frame_tokens(line, cols, res)
        p1 = {c: False for c in PAD_ORDER}
        p2 = {c: False for c in PAD_ORDER}
        soft_reset = False
        power_cycle = False
        for tok, (kind, val) in zip(tokens, cols):
            if kind == "reset_cycle":
                continue
            pressed = bool(tok) and tok != "." and tok != " "
            if kind == "p1" and pressed:
                p1[val] = True
            elif kind == "p2" and pressed:
                p2[val] = True
            elif kind == "reset" and pressed:
                soft_reset = True
            elif kind == "power" and pressed:
                power_cycle = True
        if soft_reset:
            res.soft_reset_frames.append(idx)
        if power_cycle:
            res.power_cycle_frames.append(idx)
            res.add_issue("power_cycle")
        s1 = "".join(c if p1[c] else "." for c in PAD_ORDER)
        if has_p2:
            s2 = "".join(c if p2[c] else "." for c in PAD_ORDER)
            pad_line = f"{s1}|{s2}"
        else:
            pad_line = s1
        if soft_reset:
            pad_line += " reset"
        out.append(pad_line)
    if res.soft_reset_frames:
        res.add_issue("soft_reset")
    return out


def convert_bk2(data: bytes, source: str = "", drop_first: int = 0) -> MovieResult:
    """Convert BK2 zip archive bytes into a MovieResult."""
    with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
        names = zf.namelist()
        lower_map = {n.lower(): n for n in names}
        header_text = ""
        if "header.txt" in lower_map:
            header_text = zf.read(lower_map["header.txt"]).decode("utf-8", errors="replace")
        headers = _parse_bk2_headers(header_text)
        res = MovieResult(pad_lines=[], format="bk2", headers=headers)
        if source:
            res.headers["_source"] = source
        platform = headers.get("Platform", "").strip().upper()
        if platform == "FDS":
            res.add_issue("fds")
        elif platform and platform not in ("NES", "FC"):
            res.add_issue(f"platform_{platform.lower()}")
        res.rom_name = headers.get("GameName") or None
        for hkey in ("SHA1", "MD5", "CRC32"):
            if hkey in headers:
                _identify_bk2_hash(headers[hkey], res)
        if headers.get("PAL", "0").strip().lower() in ("1", "true"):
            res.region = "pal"
            res.add_issue("pal")
        # Per BK2Format docs, CoreState presence defines a savestate-anchored movie
        # even if StartsFromSavestate is false.
        has_corestate = any(
            n.lower().startswith("corestate") or n.lower() == "greenzone" for n in names
        )
        if has_corestate or headers.get("StartsFromSavestate", "").lower() == "true":
            res.add_issue("starts_from_savestate")
        has_saveram = any(n.lower().startswith("saveram") for n in names)
        if has_saveram or headers.get("StartsFromSaveRam", "").lower() == "true":
            res.add_issue("starts_from_saveram")
        if "syncsettings.json" in lower_map:
            ss_raw = zf.read(lower_map["syncsettings.json"]).decode("utf-8", errors="replace")
            _parse_bk2_sync_settings(ss_raw, res)
        if "input log.txt" not in lower_map:
            res.add_issue("missing_input_log")
            return res
        input_text = zf.read(lower_map["input log.txt"]).decode("utf-8", errors="replace")
        res.pad_lines = _parse_bk2_input_log(input_text, res, drop_first=drop_first)
        return res


def format_pad(
    result: MovieResult,
    rom_sha1_file: Optional[str] = None,
    source: Optional[str] = None,
    power_on: Optional[str] = None,
) -> str:
    """Serialize a MovieResult into the shared `.pad` text format."""
    meta: List[Tuple[str, str]] = []
    if rom_sha1_file:
        meta.append(("rom_sha1_file", rom_sha1_file))
    src = source or result.headers.get("_source")
    if src:
        meta.append(("source", src))
    meta.append(("region", result.region))
    meta.append(("frames", str(len(result.pad_lines))))
    po = power_on or result.power_on
    if po:
        meta.append(("power_on", po))
    meta.append(("format", result.format))
    if result.dropped_leading_frames:
        meta.append(("dropped_leading_frames", str(result.dropped_leading_frames)))
    if result.rom_md5:
        meta.append(("rom_md5_body", result.rom_md5))
    if result.rom_sha1:
        meta.append(("rom_sha1", result.rom_sha1))
    if result.rom_name:
        meta.append(("rom_name", result.rom_name))
    if result.issues:
        meta.append(("issues", ",".join(result.issues)))
    header_lines = [f"# {k}: {v}" for k, v in meta]
    return "\n".join(header_lines + result.pad_lines) + "\n"


def convert_bytes(data: bytes, filename: str, source: str = "", drop_first: Optional[int] = None) -> MovieResult:
    """Convert raw movie bytes, dispatching on extension (including zip wrappers)."""
    lower = filename.lower()
    ext = os.path.splitext(lower)[1]
    if ext == ".fm2" or ext == ".fm3":
        df = 1 if drop_first is None else drop_first
        return convert_fm2(data, source=source or filename, drop_first=df)
    if ext == ".bk2":
        df = 0 if drop_first is None else drop_first
        return convert_bk2(data, source=source or filename, drop_first=df)
    if ext in LEGACY_FORMATS:
        raise UnsupportedFormatError(f"{ext}: {LEGACY_FORMATS[ext]}")
    if ext == ".zip":
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
            for cand in names:
                cext = os.path.splitext(cand.lower())[1]
                if cext in (".fm2", ".fm3", ".bk2"):
                    return convert_bytes(
                        zf.read(cand), cand, source=source or f"{filename}!{cand}", drop_first=drop_first
                    )
            for cand in names:
                cext = os.path.splitext(cand.lower())[1]
                if cext in LEGACY_FORMATS:
                    raise UnsupportedFormatError(f"{cext} inside {filename}: {LEGACY_FORMATS[cext]}")
            raise UnsupportedFormatError(f"no supported movie inside zip {filename}: {names}")
    raise UnsupportedFormatError(f"unknown movie format: {filename}")


def convert_file(path: str, source: str = "", drop_first: Optional[int] = None) -> MovieResult:
    with open(path, "rb") as f:
        data = f.read()
    return convert_bytes(data, os.path.basename(path), source=source, drop_first=drop_first)


def pad_sha1(pad_text: str) -> str:
    return hashlib.sha1(pad_text.encode("utf-8")).hexdigest()


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Convert FM2/BK2 NES movies to .pad format.")
    parser.add_argument("input", help="Path to .fm2, .bk2, or .zip movie archive.")
    parser.add_argument("-o", "--output", help="Output .pad file path (default: stdout).")
    parser.add_argument("--rom-sha1-file", help="Optional rom_sha1_file header value.")
    parser.add_argument("--source", help="Optional source header value.")
    parser.add_argument("--drop-first", type=int, default=None, help="Override leading frames dropped.")
    parser.add_argument("--json-report", action="store_true", help="Print conversion report JSON to stderr.")
    args = parser.parse_args(argv)
    try:
        res = convert_file(args.input, source=args.source or "", drop_first=args.drop_first)
    except UnsupportedFormatError as exc:
        print(f"unsupported: {exc}", file=sys.stderr)
        return 2
    text = format_pad(res, rom_sha1_file=args.rom_sha1_file, source=args.source)
    if args.output:
        os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(text)
    else:
        sys.stdout.write(text)
    if args.json_report:
        report = {
            "format": res.format,
            "region": res.region,
            "frames": len(res.pad_lines),
            "raw_frame_count": res.raw_frame_count,
            "dropped_leading_frames": res.dropped_leading_frames,
            "rom_md5": res.rom_md5,
            "rom_sha1": res.rom_sha1,
            "rom_name": res.rom_name,
            "issues": res.issues,
            "soft_reset_frames": res.soft_reset_frames,
            "power_cycle_frames": res.power_cycle_frames,
            "convertible_cleanly": res.convertible_cleanly,
        }
        print(json.dumps(report, indent=2), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
