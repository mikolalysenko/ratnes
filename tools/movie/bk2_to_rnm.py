#!/usr/bin/env python3
"""Convert a BizHawk NES `.bk2` movie archive into ratnes's native `.rnm` format.

Host tool (untrusted, outside the verified crates). Python standard library only.

Reference: https://tasvideos.org/Bizhawk/BK2Format

Usage:
    python3 tools/movie/bk2_to_rnm.py INPUT.bk2 [-o OUTPUT.rnm]
        [--region ntsc|pal|dendy] [--ram fill:XX|stripes]
        [--alignment N] [--rom PATH]
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import sys
import zipfile
from typing import Dict, List, Optional, Sequence, Tuple

PAD_ORDER = "RLDUTSBA"

BUTTON_NAMES: Dict[str, str] = {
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

ALLOWED_PLATFORMS = {"NES", "FC"}
ALLOWED_CORES = {"NESHAWK", "QUICKNES"}

HEX_BYTE_RE = re.compile(r"^[0-9a-fA-F]{2}$")
RAM_SPEC_RE = re.compile(r"^(stripes|fill:[0-9a-fA-F]{2})$")


class Bk2Error(Exception):
    """Raised when a `.bk2` file is malformed or uses unsupported features."""


def _clean_text(value: str) -> str:
    """Strip NUL bytes and collapse CR/LF so text is safe for `.rnm` header lines."""
    return value.replace("\x00", "").replace("\r", " ").replace("\n", " ").strip()


def _parse_header_txt(text: str) -> Dict[str, str]:
    headers: Dict[str, str] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        key = parts[0]
        val = parts[1].strip() if len(parts) > 1 else ""
        headers[key] = val
    return headers


def _check_header_support(headers: Dict[str, str], member_names: Sequence[str]) -> None:
    platform = headers.get("Platform", "").strip()
    if platform and platform.upper() not in ALLOWED_PLATFORMS:
        raise Bk2Error(f"unsupported platform '{platform}' (only NES is supported)")

    core = headers.get("Core", "").strip()
    if core.upper() == "SUBNESHAWK":
        # BizHawk SubNESHawk.IEmulator.cs (FrameAdvance/DoFrame) and NES.Core.cs
        # (ResetControllerDefinition/do_single_step/strobe_joyport): every line is
        # one subframe ending on either a $4016.0 strobe falling edge or VBlank
        # with no marker, and 'Reset Cycle' counts PPU steps from VBlank/SoftReset.
        raise Bk2Error(
            "unsupported core 'SubNESHawk': input lines are poll-based subframes "
            "(ending on either a $4016.0 strobe falling edge or VBlank, with no "
            "boundary marker in Input Log.txt) and 'Reset Cycle' is a frame-relative "
            "PPU-step offset rather than a power-on CPU cycle; .rnm cannot represent "
            "this without running the core"
        )
    if core and core.upper() not in ALLOWED_CORES:
        raise Bk2Error(
            f"unsupported core '{core}' (only NesHawk and QuickNES are supported)"
        )

    lower_names = [n.lower() for n in member_names]
    if headers.get("StartsFromSavestate", "").strip().lower() == "true":
        raise Bk2Error("savestate-anchored movies (StartsFromSavestate=true) are not supported")
    for name in lower_names:
        base = os.path.basename(name)
        if base.startswith("corestate") or base == "core.bin" or base == "greenzone":
            raise Bk2Error(f"savestate-anchored movie member '{base}' is not supported")

    if headers.get("StartsFromSaveRam", "").strip().lower() == "true":
        raise Bk2Error("SaveRAM-anchored movies (StartsFromSaveRam=true) are not supported")
    for name in lower_names:
        base = os.path.basename(name)
        if base.startswith("saveram"):
            raise Bk2Error(f"SaveRAM-anchored movie member '{base}' is not supported")


def _parse_sync_settings(raw: str) -> Tuple[Optional[str], Optional[str], Optional[dict]]:
    """Return `(region, ram_init, controls)` extracted from `SyncSettings.json`.

    Refuses invalid JSON and unsupported controller/peripheral configurations.
    """
    if not raw.strip():
        return None, None, None
    try:
        cfg = json.loads(raw)
    except Exception as exc:
        raise Bk2Error(f"invalid SyncSettings.json: {exc}") from exc
    if not isinstance(cfg, dict):
        raise Bk2Error("invalid SyncSettings.json: expected a JSON object")

    inner = cfg.get("o") if isinstance(cfg.get("o"), dict) else cfg

    if inner.get("FourScore") is True or inner.get("fourscore") is True:
        raise Bk2Error("Four Score adapter is not supported")

    _check_sync_controllers(inner)

    region = _extract_sync_region(inner)
    ram_init = _extract_sync_ram(inner)
    controls = inner.get("Controls") if isinstance(inner.get("Controls"), dict) else None
    return region, ram_init, controls


def _check_sync_controllers(obj: dict) -> None:
    for key, val in obj.items():
        klow = key.lower()
        if isinstance(val, dict) and (klow == "controls" or "controller" in klow):
            _check_sync_controllers(val)
            continue
        if not isinstance(val, str):
            continue
        vlow = val.strip().lower()
        if klow == "controls" or klow.startswith("controller") or klow.endswith("controller") or klow in ("p1", "p2", "p3", "p4"):
            if vlow and vlow not in ("controllernes", "nes", "gamepad", "unplugged", "none", "null"):
                raise Bk2Error(f"unsupported controller setting {key}='{val}'")
        if "zapper" in vlow or "arkanoid" in vlow or "vaus" in vlow or "powerpad" in vlow:
            raise Bk2Error(f"unsupported peripheral setting {key}='{val}'")


def _extract_sync_region(inner: dict) -> Optional[str]:
    if "RegionOverride" in inner:
        raw = inner["RegionOverride"]
    elif "Region" in inner:
        raw = inner["Region"]
    else:
        return None

    if raw is None:
        return None
    if isinstance(raw, bool):
        raise Bk2Error(f"invalid region value in SyncSettings.json: {raw!r}")
    if isinstance(raw, int):
        # BizHawk NESSyncSettings.RegionOverride: 0=Auto, 1=NTSC, 2=PAL, 3=Dendy.
        mapping = {0: None, 1: "ntsc", 2: "pal", 3: "dendy"}
        if raw not in mapping:
            raise Bk2Error(f"unsupported RegionOverride value {raw} in SyncSettings.json")
        return mapping[raw]
    text = str(raw).strip().lower()
    if text in ("", "auto", "default"):
        return None
    if text == "ntsc":
        return "ntsc"
    if text == "pal":
        return "pal"
    if text == "dendy":
        return "dendy"
    raise Bk2Error(f"unsupported region '{raw}' in SyncSettings.json")


def _extract_sync_ram(inner: dict) -> Optional[str]:
    pattern = inner.get("InitialWRamStatePattern")
    if isinstance(pattern, list) and pattern:
        if not all(isinstance(x, int) and 0 <= x <= 255 for x in pattern):
            raise Bk2Error("unsupported InitialWRamStatePattern in SyncSettings.json")
        if all(x == pattern[0] for x in pattern):
            return f"fill:{pattern[0]:02x}"
        if len(pattern) % 8 == 0:
            stripes = [0x00, 0x00, 0x00, 0x00, 0xFF, 0xFF, 0xFF, 0xFF] * (len(pattern) // 8)
            if pattern == stripes:
                return "stripes"
        raise Bk2Error(
            "InitialWRamStatePattern in SyncSettings.json is neither a uniform fill nor stripes"
        )
    if "RamState" in inner or "ramstate" in inner:
        rs = inner.get("RamState", inner.get("ramstate"))
        if rs is None:
            return None
        rlow = str(rs).strip().lower()
        if rlow in ("", "default", "stripes", "bizhawk"):
            return "stripes"
        if rlow in ("zero", "zeros", "all00", "allzeros"):
            return "fill:00"
        if rlow in ("allff", "ff"):
            return "fill:ff"
        raise Bk2Error(f"unsupported RamState '{rs}' in SyncSettings.json")
    return None


def _resolve_region(
    cli_region: Optional[str],
    headers: Dict[str, str],
    sync_region: Optional[str],
) -> str:
    if cli_region is not None:
        r = cli_region.strip().lower()
        if r not in ("ntsc", "pal", "dendy"):
            raise Bk2Error(f"unknown region '{cli_region}' (expected ntsc, pal, or dendy)")
        return r

    hdr_region: Optional[str] = None
    if "PAL" in headers:
        val = headers["PAL"].strip().lower()
        if val in ("1", "true"):
            hdr_region = "pal"
        elif val in ("0", "false", ""):
            hdr_region = None
        else:
            raise Bk2Error(f"invalid PAL header value '{headers['PAL']}'")

    if hdr_region is not None and sync_region is not None and hdr_region != sync_region:
        raise Bk2Error(
            f"conflicting regions: Header.txt says '{hdr_region}' "
            f"but SyncSettings.json says '{sync_region}'; pass --region to override"
        )
    return hdr_region or sync_region or "ntsc"


def _parse_logkey_groups(logkey_line: str) -> Tuple[List[List[Tuple[str, str]]], bool, bool]:
    """Parse a BK2 `LogKey:` line into `#`-delimited groups of `(kind, value)`.

    Returns `(groups, has_p1, has_p2)`. Raises `Bk2Error` on any unsupported or
    duplicate column.
    """
    body = logkey_line[len("LogKey:"):] if logkey_line.startswith("LogKey:") else logkey_line
    # Groups in BK2 are separated by `|` segments that begin with `#`.
    raw_items = body.split("|")
    groups: List[List[Tuple[str, str]]] = []
    current: List[Tuple[str, str]] = []
    seen_p1 = set()
    seen_p2 = set()
    seen_sys = set()
    has_p1 = False
    has_p2 = False

    for raw in raw_items:
        item = raw.strip()
        if not item:
            continue
        if item.startswith("#"):
            if current:
                groups.append(current)
                current = []
            name = item[1:].strip()
        else:
            name = item
        if not name:
            continue

        col = _classify_column(name)
        kind, val = col
        if kind == "p1":
            if val in seen_p1:
                raise Bk2Error(f"duplicate LogKey column '{name}'")
            seen_p1.add(val)
            has_p1 = True
        elif kind == "p2":
            if val in seen_p2:
                raise Bk2Error(f"duplicate LogKey column '{name}'")
            seen_p2.add(val)
            has_p2 = True
        else:
            if kind in seen_sys:
                raise Bk2Error(f"duplicate LogKey column '{name}'")
            seen_sys.add(kind)
        current.append(col)

    if current:
        groups.append(current)
    if not groups:
        raise Bk2Error("LogKey defines no input columns")
    return groups, has_p1, has_p2


def _infer_default_neshawk_logkey(
    headers: Dict[str, str],
    controls: Optional[dict],
) -> Optional[Tuple[List[List[Tuple[str, str]]], bool, bool]]:
    """Infer BizHawk's default NesHawk `ControllerDefinition` layout when `LogKey:` is empty.

    Matches `Bk2Controller.cs` (which keeps the core's default `ControllerDefinition`
    when `logKey` is empty), `NES.Core.cs` (`Power`, `Reset`), and `NESControllers.cs`
    (`Up, Down, Left, Right, Start, Select, B, A`).
    """
    core = headers.get("Core", "").strip().upper()
    if core not in ("", "NESHAWK"):
        return None
    if not isinstance(controls, dict):
        return None
    if controls.get("Famicom") is True:
        return None
    exp = str(controls.get("FamicomExpPort", "") or "").strip().lower()
    if exp not in ("", "unpluggedfam"):
        return None

    left = str(controls.get("NesLeftPort", "") or "").strip().lower()
    right = str(controls.get("NesRightPort", "") or "").strip().lower()
    if left not in ("controllernes", "unpluggednes") or right not in (
        "controllernes",
        "unpluggednes",
    ):
        return None

    pad_order = ("U", "D", "L", "R", "T", "S", "B", "A")
    groups: List[List[Tuple[str, str]]] = [[("power", ""), ("reset", "")]]
    has_p1 = left == "controllernes"
    has_p2 = right == "controllernes"
    if has_p1:
        groups.append([("p1", b) for b in pad_order])
    if has_p2:
        groups.append([("p2", b) for b in pad_order])
    return groups, has_p1, has_p2


def _classify_column(name: str) -> Tuple[str, str]:
    low = name.lower()
    if low == "reset":
        return ("reset", "")
    if low == "power":
        return ("power", "")
    if low == "reset cycle":
        raise Bk2Error(
            f"unsupported LogKey column '{name}': SubNESHawk 'Reset Cycle' is a "
            "frame-relative PPU-step offset (0..500000, reset on VBlank and soft "
            "reset), not a power-on CPU cycle; .rnm cannot represent it statically"
        )
    if low.startswith("p1 "):
        btn = BUTTON_NAMES.get(low[3:].strip())
        if btn is None:
            if not name.isascii():
                raise Bk2Error(
                    f"unsupported localized LogKey column '{name}' "
                    "(upstream BizHawk uses English names: Power, Reset, Up, Down, "
                    "Left, Right, Start, Select, B, A)"
                )
            raise Bk2Error(f"unsupported controller 1 input '{name}'")
        return ("p1", btn)
    if low.startswith("p2 "):
        btn = BUTTON_NAMES.get(low[3:].strip())
        if btn is None:
            if not name.isascii():
                raise Bk2Error(
                    f"unsupported localized LogKey column '{name}' "
                    "(upstream BizHawk uses English names: Power, Reset, Up, Down, "
                    "Left, Right, Start, Select, B, A)"
                )
            raise Bk2Error(f"unsupported controller 2 input '{name}'")
        return ("p2", btn)
    if not name.isascii():
        raise Bk2Error(
            f"unsupported localized LogKey column '{name}' "
            "(upstream BizHawk uses English names: Power, Reset, Up, Down, "
            "Left, Right, Start, Select, B, A)"
        )
    raise Bk2Error(f"unsupported LogKey column '{name}'")


def _parse_input_log(
    text: str,
    default_layout: Optional[Tuple[List[List[Tuple[str, str]]], bool, bool]] = None,
) -> Tuple[List[Tuple[bool, bool, str, str]], bool, bool, bool]:
    """Parse BK2 `Input Log.txt` into `(frames, has_p1, has_p2, inferred_logkey)`.

    Each frame tuple is `(reset, power, pad0, pad1)`.
    """
    in_input = False
    saw_input_section = False
    logkey: Optional[str] = None
    groups: List[List[Tuple[str, str]]] = []
    has_p1 = False
    has_p2 = False
    inferred_logkey = False
    frames: List[Tuple[bool, bool, str, str]] = []

    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue
        if line == "[Input]":
            in_input = True
            saw_input_section = True
            continue
        if line == "[/Input]":
            in_input = False
            continue
        if saw_input_section and not in_input:
            continue
        if line.startswith("LogKey:"):
            if logkey is not None:
                raise Bk2Error(f"Input Log.txt:{lineno}: duplicate LogKey line")
            logkey = line
            if line[len("LogKey:"):].strip() == "":
                if default_layout is None:
                    raise Bk2Error(
                        "LogKey defines no input columns and default controller layout "
                        "could not be inferred from Core/SyncSettings.json"
                    )
                groups, has_p1, has_p2 = default_layout
                inferred_logkey = True
            else:
                groups, has_p1, has_p2 = _parse_logkey_groups(logkey)
            continue
        if line.startswith("|"):
            if logkey is None:
                raise Bk2Error(f"Input Log.txt:{lineno}: frame line before LogKey")
            frames.append(_parse_frame_line(line, lineno, groups, has_p1, has_p2))
            continue
        raise Bk2Error(f"Input Log.txt:{lineno}: unexpected line '{line}'")

    if logkey is None:
        raise Bk2Error("Input Log.txt is missing a LogKey line")
    return frames, has_p1, has_p2, inferred_logkey


def _parse_frame_line(
    line: str,
    lineno: int,
    groups: Sequence[Sequence[Tuple[str, str]]],
    has_p1: bool,
    has_p2: bool,
) -> Tuple[bool, bool, str, str]:
    if not line.endswith("|"):
        raise Bk2Error(f"Input Log.txt:{lineno}: frame line must end with '|'")
    inner = line[1:-1]
    if "," in inner:
        raise Bk2Error(
            f"Input Log.txt:{lineno}: analog/subframe comma input is not supported"
        )
    segments = inner.split("|")
    # BizHawk Bk2Controller.SetFromMnemonic skips consecutive '|' delimiters and
    # stops after reading the groups defined in LogKey, ignoring trailing empty '|'.
    while len(segments) > len(groups) and segments[-1] == "":
        segments.pop()
    if len(segments) != len(groups):
        raise Bk2Error(
            f"Input Log.txt:{lineno}: expected {len(groups)} input groups "
            f"(from LogKey), found {len(segments)} in '{line}'"
        )

    p1 = {c: False for c in PAD_ORDER}
    p2 = {c: False for c in PAD_ORDER}
    reset = False
    power = False

    for seg, cols in zip(segments, groups):
        if len(seg) != len(cols):
            raise Bk2Error(
                f"Input Log.txt:{lineno}: expected {len(cols)} characters in group, "
                f"found {len(seg)} ('{seg}')"
            )
        for ch, (kind, val) in zip(seg, cols):
            pressed = ch != "." and ch != " "
            if not pressed:
                continue
            if kind == "p1":
                p1[val] = True
            elif kind == "p2":
                p2[val] = True
            elif kind == "reset":
                reset = True
            elif kind == "power":
                power = True

    pad0 = "".join(c if p1[c] else "." for c in PAD_ORDER) if has_p1 else "-"
    pad1 = "".join(c if p2[c] else "." for c in PAD_ORDER) if has_p2 else "-"
    return (reset, power, pad0, pad1)


def convert_bk2_bytes(
    data: bytes,
    *,
    region: Optional[str] = None,
    ram: Optional[str] = None,
    alignment: int = 0,
    rom_bytes: Optional[bytes] = None,
) -> str:
    """Convert raw `.bk2` zip bytes to native `.rnm` text (version 1)."""
    if not (0 <= alignment <= 255):
        raise Bk2Error(f"power-on alignment {alignment} out of range (0..255)")

    if ram is not None:
        ram_norm = ram.strip().lower()
        if not RAM_SPEC_RE.match(ram_norm):
            raise Bk2Error(f"invalid --ram value '{ram}' (expected fill:XX or stripes)")
    else:
        ram_norm = None

    try:
        zf = zipfile.ZipFile(io.BytesIO(data), "r")
    except zipfile.BadZipFile as exc:
        raise Bk2Error(f"not a valid zip/.bk2 archive: {exc}") from exc

    with zf:
        names = [n for n in zf.namelist() if not n.endswith("/")]
        lower_map = {n.lower(): n for n in names}

        headers: Dict[str, str] = {}
        if "header.txt" in lower_map:
            try:
                hdr_text = zf.read(lower_map["header.txt"]).decode("utf-8")
            except UnicodeDecodeError as exc:
                raise Bk2Error(f"Header.txt is not valid UTF-8: {exc}") from exc
            headers = _parse_header_txt(hdr_text)

        _check_header_support(headers, names)

        sync_region: Optional[str] = None
        sync_ram: Optional[str] = None
        sync_controls: Optional[dict] = None
        if "syncsettings.json" in lower_map:
            try:
                ss_text = zf.read(lower_map["syncsettings.json"]).decode("utf-8")
            except UnicodeDecodeError as exc:
                raise Bk2Error(f"SyncSettings.json is not valid UTF-8: {exc}") from exc
            sync_region, sync_ram, sync_controls = _parse_sync_settings(ss_text)

        if "input log.txt" not in lower_map:
            raise Bk2Error("archive is missing Input Log.txt")
        try:
            input_text = zf.read(lower_map["input log.txt"]).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise Bk2Error(f"Input Log.txt is not valid UTF-8: {exc}") from exc

        eff_region = _resolve_region(region, headers, sync_region)
        eff_ram = ram_norm if ram_norm is not None else (sync_ram or "fill:00")
        default_layout = _infer_default_neshawk_logkey(headers, sync_controls)

        frames, has_p1, has_p2, inferred_logkey = _parse_input_log(
            input_text, default_layout=default_layout
        )

    return _format_rnm(
        headers=headers,
        region=eff_region,
        ram=eff_ram,
        alignment=alignment,
        has_p1=has_p1,
        has_p2=has_p2,
        frames=frames,
        rom_bytes=rom_bytes,
        inferred_logkey=inferred_logkey,
    )


def _format_rnm(
    *,
    headers: Dict[str, str],
    region: str,
    ram: str,
    alignment: int,
    has_p1: bool,
    has_p2: bool,
    frames: Sequence[Tuple[bool, bool, str, str]],
    rom_bytes: Optional[bytes],
    inferred_logkey: bool = False,
) -> str:
    lines: List[str] = ["rnm 1"]
    if rom_bytes is not None:
        lines.append(f"rom-sha256 {hashlib.sha256(rom_bytes).hexdigest()}")
    lines.append(f"region {region}")
    lines.append(f"power-on.ram {ram}")
    lines.append(f"power-on.alignment {alignment}")
    lines.append(f"port0 {'gamepad' if has_p1 else 'none'}")
    lines.append(f"port1 {'gamepad' if has_p2 else 'none'}")
    lines.append("port2 none")

    game_name = _clean_text(headers.get("GameName", ""))
    if game_name:
        lines.append(f"rom-filename {game_name}")

    rerecord = headers.get("rerecordCount", "").strip()
    if rerecord.isdigit():
        lines.append(f"rerecord-count {int(rerecord)}")

    guid = _clean_text(headers.get("guid", ""))
    if guid:
        lines.append(f"guid {guid}")

    for key in ("MovieVersion", "Core", "Author", "SHA1", "MD5", "CRC32"):
        val = _clean_text(headers.get(key, ""))
        if val:
            lines.append(f"comment bk2 {key} {val}")
    if inferred_logkey:
        lines.append("comment bk2 note empty LogKey; inferred default NesHawk layout")

    for reset, power, pad0, pad1 in frames:
        flags = ("r" if reset else "") + ("p" if power else "")
        if not flags:
            flags = "."
        lines.append(f"f {flags} {pad0} {pad1}")

    return "\n".join(lines) + "\n"


def convert_bk2_file(
    path: str,
    *,
    region: Optional[str] = None,
    ram: Optional[str] = None,
    alignment: int = 0,
    rom_path: Optional[str] = None,
) -> str:
    try:
        with open(path, "rb") as f:
            data = f.read()
    except OSError as exc:
        raise Bk2Error(f"cannot read '{path}': {exc}") from exc

    rom_bytes: Optional[bytes] = None
    if rom_path is not None:
        try:
            with open(rom_path, "rb") as f:
                rom_bytes = f.read()
        except OSError as exc:
            raise Bk2Error(f"cannot read ROM '{rom_path}': {exc}") from exc

    return convert_bk2_bytes(
        data,
        region=region,
        ram=ram,
        alignment=alignment,
        rom_bytes=rom_bytes,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Convert a BizHawk NES .bk2 movie to ratnes .rnm format."
    )
    parser.add_argument("input", help="Path to .bk2 movie archive.")
    parser.add_argument("-o", "--output", help="Output .rnm path (default: stdout).")
    parser.add_argument(
        "--region",
        choices=("ntsc", "pal", "dendy"),
        default=None,
        help="Override console region.",
    )
    parser.add_argument(
        "--ram",
        default=None,
        help="Override power-on RAM initialization (fill:XX or stripes).",
    )
    parser.add_argument(
        "--alignment",
        type=int,
        default=0,
        help="Power-on CPU/PPU divider alignment (0..255, default: 0).",
    )
    parser.add_argument(
        "--rom",
        default=None,
        help="Optional ROM file path to record rom-sha256 in the output header.",
    )
    args = parser.parse_args(argv)
    try:
        rnm_text = convert_bk2_file(
            args.input,
            region=args.region,
            ram=args.ram,
            alignment=args.alignment,
            rom_path=args.rom,
        )
    except Bk2Error as exc:
        print(f"bk2_to_rnm: {exc}", file=sys.stderr)
        return 1

    if args.output:
        parent = os.path.dirname(os.path.abspath(args.output))
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(args.output, "w", encoding="utf-8", newline="\n") as f:
            f.write(rnm_text)
    else:
        sys.stdout.write(rnm_text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
