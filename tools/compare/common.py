"""Shared formats and helpers for tools/compare (stdlib only).

Implements the shared definitions for pad files (.pad), RAM traces
(.ramtrace.gz + .ramtrace.json), ROM spec loading (.nes, ZIP:member, or
single-.nes .zip), and default environment-variable paths.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import zipfile
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

RAM_SIZE = 2048
RAMTRACE_FORMAT = "ramtrace-1"

# RLDUTSBA order matches the shared .pad format and crates/movie/src/lib.rt.
PAD_CHARS = "RLDUTSBA"
PAD_BITS = (0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01)

# iNES mapper numbers that `build_board` in crates/cart/src/lib.rt builds a board for.
# The sweep and corpus tools take their list from here; tests/test_compare.py checks it
# against the crate's source so that a new board cannot be left out of the sweeps.
SUPPORTED_MAPPERS = frozenset({
    0, 1, 2, 3, 4, 5, 7, 9, 10, 11, 13, 21, 22, 23, 25, 28, 30, 34, 66, 69, 71, 78, 105, 111, 118, 155, 180, 218,
    # One bank latch (crates/cart/src/board/latch.rt).
    38, 70, 72, 79, 86, 87, 89, 92, 93, 94, 97, 101, 107, 113, 133, 140, 144, 145, 146, 148, 149,
    152, 184, 185, 232, 240, 241, 77, 96,
    # A register file (crates/cart/src/board/paged.rt).
    18, 32, 33, 36, 48, 65, 67, 73, 75, 76, 88, 95, 132, 136, 137, 138, 139, 141, 147, 150, 154,
    172, 173, 206, 210, 243, 80, 82, 112, 156, 190, 193, 207, 246, 552, 64, 158, 365,
    # Nametables mapped page by page (crates/cart/src/board/ntbank.rt).
    19, 24, 26, 68, 85, 127, 326, 330, 417, 595,
    # Bandai's boards (crates/cart/src/board/fcg.rt).
    16, 153, 157, 159,
    # Registers around an MMC3 (crates/cart/src/board/mmc3x.rt).
    37, 44, 45, 47, 49, 52, 74, 114, 115, 119, 123, 182, 187, 189, 191, 192, 194, 196, 197, 205,
    245, 248, 250, 254, 262, 367, 410, 472, 473,
    # Whole games at a time (crates/cart/src/board/multi.rt).
    15, 41, 46, 57, 58, 59, 60, 61, 62, 143, 177, 178, 188, 200, 201, 202, 203, 212, 213, 221,
    225, 226, 227, 228, 229, 230, 231, 234, 242, 255, 290,
    # The disk system's games on cartridges (crates/cart/src/board/disk.rt).
    40, 42, 43, 50, 56, 103, 106, 108, 120, 125, 142, 302, 303, 304, 305, 306, 307, 309, 312, 346,
    347, 357, 368, 415, 416, 522, 535, 538, 539, 548, 549, 554,
    # Multicarts with one latch (crates/cart/src/board/menu.rt).
    29, 63, 81, 174, 214, 217, 235, 261, 265, 271, 277, 279, 280, 285, 288, 299, 300, 338,
    340, 341, 349, 375, 378, 379, 380, 381, 382, 385, 402, 409, 414, 429, 435, 438, 449, 453, 454, 481, 519, 541,
    # Multicarts with an outer register (crates/cart/src/board/outer.rt).
    31, 122, 166, 167, 236, 237, 274, 286, 289, 293, 294, 310, 314, 319, 320, 324, 332, 335,
    336, 337, 350, 389, 390, 396, 403, 434, 437, 439, 470, 487, 493, 521, 533,
    # Multicarts around an MMC3 (crates/cart/src/board/mmc3multi.rt).
    126, 134, 259, 267, 287, 291, 315, 321, 322, 327, 334, 339, 344, 345, 348, 361, 364, 366, 372, 373,
    376, 377, 391, 392, 393, 395, 401, 412, 420, 422, 430, 432, 441, 443, 444, 457, 458, 460, 534,
    # Multicarts around an MMC3 with registers elsewhere (crates/cart/src/board/mmc3port.rt).
    260, 313, 333, 353, 370, 383, 411, 445, 455, 456, 467, 516, 545,
    # Clones of the MMC3 (crates/cart/src/board/mmc3clone.rt).
    12, 121, 165, 195, 198, 199, 208, 215, 219, 238, 249, 258, 263, 325, 369, 399, 513, 536, 537,
    # J.Y. Company's ASIC (crates/cart/src/board/jy.rt).
    35, 90, 209, 211, 281, 282, 295, 358, 363, 386, 387, 388, 394, 397, 421,
    # Around a VRC2 or VRC4 (crates/cart/src/board/vrcclone.rt).
    183, 222, 252, 253, 266, 272, 273, 298, 308, 362, 384, 398, 447, 448, 450, 520, 524, 525, 527,
    528, 529, 530, 542, 544,
    # The 8025 and the AA6023 (crates/cart/src/board/mmc3ext.rt).
    176, 268, 523,
    # Boards with a counter of their own (crates/cart/src/board/counted.rt).
    83, 91, 104, 117, 168, 264, 328, 359, 471, 526, 540,
    # Boards that switch their CHR RAM by the nametable address (crates/cart/src/board/autochr.rt).
    162, 163, 164, 257, 371, 497, 514, 518, 558,
    # Multicarts around an MMC1 (crates/cart/src/board/mmc1multi.rt).
    297, 323, 374, 404, 461, 543, 550,
    # Boards of one game or one multicart (crates/cart/src/board/lone.rt).
    51, 53, 55, 99, 170, 175, 204, 216, 233, 244, 283, 329, 331, 352, 354, 360, 400, 418, 428, 433, 452,
    474, 500, 501, 502, 515, 517, 551, 553,
    # Boards with several chips in one (crates/cart/src/board/multichip.rt).
    14, 116, 351, 556,
    # An MMC3 with more memory for the PPU (crates/cart/src/board/mmc3vram.rt).
    269, 356, 512, 555,
    # An MMC3 with a flash chip, an ADPCM queue or a write latch (crates/cart/src/board/mmc3chip.rt).
    292, 406, 451, 594,
    # Konami's Q-Ta adapter (crates/cart/src/board/vrc5.rt).
    547,
    # Boards that choose tiles by what the PPU read (crates/cart/src/board/tilebank.rt).
    102, 284, 495, 560,
    # A microcontroller (crates/cart/src/board/pic.rt).
    355,
    # Copiers' RAM cartridges, and the multicart COOLGIRL (crates/cart/src/board/ramcart.rt).
    6, 8, 17, 342, 561, 562,
    # The Famicom Disk System (crates/cart/src/board/fds.rt).
    20,
    # Experimental: known only from another emulator's source (crates/cart/src/board/exp.rt).
    459, 462, 463, 464, 465, 466, 476, 477, 482, 485, 488, 489, 491, 492, 494, 564, 573, 574, 575,
    576, 577, 579, 580, 581, 582, 583, 584, 585, 586, 589, 590, 591, 592, 599, 603, 606, 607, 608,
    610, 611, 612, 619, 622, 623, 624, 625, 626, 627, 628, 632, 633, 634, 639,
    475, 478, 480, 484, 490, 503, 504, 505, 506, 507, 508, 509, 510, 511, 566, 567, 568, 569, 572,
    578, 596, 597, 616, 618, 620, 629, 630, 631,
    181, 239, 343, 486, 557, 587, 588, 598, 605, 609, 614, 615, 640,
    483, 498, 499, 546, 613, 621, 637, 638,
    559, 563, 565, 570, 571, 617, 635,
    84, 100, 171, 186, 413, 636,
    446, 468,
    256, 270, 408, 419, 436,
    # Second numbers of boards listed above.
    27, 39, 54, 109, 110, 128, 129, 130, 131, 135, 151, 160, 161, 179, 223, 224, 251, 301, 431,
})

# Default locations (all use ~ or env vars; never hardcode a home directory).
DEFAULT_REF_MESEN = "~/.cache/ratnes/ref/mesen-2.1.1/Mesen.app/Contents/MacOS/Mesen"
DEFAULT_REF_MAME = "mame"
DEFAULT_GAMES_ZIPS = "~/.cache/ratnes/games/nes-zips"
DEFAULT_GAMES_INDEX = "~/.cache/ratnes/games/index.tsv"
DEFAULT_CORPUS = "~/.cache/ratnes/work/harness"


def env_path(var: str, default: str) -> str:
    return os.path.expanduser(os.environ.get(var, default))


@dataclass(frozen=True)
class PadFrame:
    pad0: int
    pad1: int
    reset: bool = False

    def format_line(self, include_pad1: bool = False) -> str:
        s = format_pad_byte(self.pad0)
        if include_pad1 or self.pad1:
            s += "|" + format_pad_byte(self.pad1)
        if self.reset:
            s += " reset"
        return s


@dataclass
class PadFile:
    headers: Dict[str, str]
    frames: List[PadFrame]

    def has_pad1(self) -> bool:
        return any(f.pad1 != 0 for f in self.frames)


def parse_pad_byte(field: str, line_no: int = 0) -> int:
    if len(field) != 8:
        where = f"line {line_no}: " if line_no else ""
        raise ValueError(f"{where}pad field must be 8 chars (RLDUTSBA), got {field!r}")
    val = 0
    for i, ch in enumerate(field):
        if ch == PAD_CHARS[i]:
            val |= PAD_BITS[i]
        elif ch != ".":
            where = f"line {line_no}: " if line_no else ""
            raise ValueError(
                f"{where}invalid char {ch!r} at position {i} in pad field {field!r}"
            )
    return val


def format_pad_byte(val: int) -> str:
    return "".join(
        PAD_CHARS[i] if (val & PAD_BITS[i]) else "." for i in range(8)
    )


def parse_pad_text(text: str) -> PadFile:
    headers: Dict[str, str] = {}
    frames: List[PadFrame] = []
    in_frames = False
    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        if raw_line.startswith("#"):
            if in_frames:
                raise ValueError(f"line {line_no}: header comment after frame data")
            body = raw_line[1:].strip()
            if ":" in body:
                key, val = body.split(":", 1)
                headers[key.strip()] = val.strip()
            elif body:
                headers[body] = ""
            continue
        if raw_line == "":
            # Allow trailing blank line only if no frame follows? Reject blank lines cleanly.
            raise ValueError(f"line {line_no}: unexpected blank line in pad file")
        in_frames = True
        reset = False
        body = raw_line
        if body.endswith(" reset"):
            reset = True
            body = body[:-6]
        if "|" in body:
            parts = body.split("|")
            if len(parts) != 2:
                raise ValueError(f"line {line_no}: expected at most one '|' in {raw_line!r}")
            pad0 = parse_pad_byte(parts[0], line_no)
            pad1 = parse_pad_byte(parts[1], line_no)
        else:
            pad0 = parse_pad_byte(body, line_no)
            pad1 = 0
        frames.append(PadFrame(pad0=pad0, pad1=pad1, reset=reset))
    return PadFile(headers=headers, frames=frames)


def read_pad_file(path: str) -> Tuple[PadFile, str]:
    """Read a .pad file and return (PadFile, sha1_hex_of_file_bytes)."""
    with open(path, "rb") as f:
        data = f.read()
    sha1 = hashlib.sha1(data).hexdigest()
    text = data.decode("utf-8")
    return parse_pad_text(text), sha1


def write_pad_file(path: str, pad: PadFile, include_pad1: Optional[bool] = None) -> str:
    """Write a .pad file and return its file SHA-1 hex digest."""
    if include_pad1 is None:
        include_pad1 = pad.has_pad1()
    lines: List[str] = []
    for k, v in pad.headers.items():
        if v == "":
            lines.append(f"# {k}")
        else:
            lines.append(f"# {k}: {v}")
    for fr in pad.frames:
        lines.append(fr.format_line(include_pad1=include_pad1))
    data = ("\n".join(lines) + ("\n" if lines else "")).encode("utf-8")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)
    return hashlib.sha1(data).hexdigest()


def load_rom_spec(spec: str) -> Tuple[bytes, str, str]:
    """Load a ROM from a .nes path, ZIP:member spec, or single-.nes .zip path.

    Returns (rom_bytes, display_name, sha1_hex_of_file_bytes).
    """
    if ".zip:" in spec.lower() and not os.path.exists(spec):
        sep = spec.lower().rfind(".zip:") + 4
        zip_path = spec[:sep]
        member = spec[sep + 1 :]
        with zipfile.ZipFile(zip_path, "r") as zf:
            data = zf.read(member)
        return data, member, hashlib.sha1(data).hexdigest()

    if spec.lower().endswith(".zip"):
        with zipfile.ZipFile(spec, "r") as zf:
            nes_members = [
                n for n in zf.namelist()
                if n.lower().endswith(".nes") and not n.endswith("/")
            ]
            if len(nes_members) != 1:
                raise ValueError(
                    f"zip {spec!r} must contain exactly 1 .nes member, found {len(nes_members)}: {nes_members}"
                )
            member = nes_members[0]
            data = zf.read(member)
        return data, member, hashlib.sha1(data).hexdigest()

    with open(spec, "rb") as f:
        data = f.read()
    return data, os.path.basename(spec), hashlib.sha1(data).hexdigest()


def rom_header_region(rom_bytes: bytes) -> str:
    """Region from iNES / NES 2.0 header bytes (ntsc, pal, dendy).

    Matches `crates/cart/src/ines.rt`: NES 2.0 uses byte 12 bits 1..0
    (1 = pal, 3 = dendy, 0/2 = ntsc); iNES 1.0 trusts byte 9 bit 0 only when
    `(byte7 & 0x0C) == 0x00` and bytes 12..15 are all zero (ignoring byte 10).
    """
    if len(rom_bytes) < 16 or rom_bytes[:4] != b"NES\x1a":
        return "ntsc"
    flags7 = rom_bytes[7]
    if (flags7 & 0x0C) == 0x08:
        mode = rom_bytes[12] & 0x03
        if mode == 1:
            return "pal"
        if mode == 3:
            return "dendy"
        return "ntsc"
    clean_ines = (flags7 & 0x0C) == 0x00 and rom_bytes[12:16] == b"\x00\x00\x00\x00"
    if clean_ines and (rom_bytes[9] & 0x01) != 0:
        return "pal"
    return "ntsc"


def parse_ram_init(spec: str) -> Tuple[str, Optional[int]]:
    """Parse --ram spec: 'fill:XX' or 'stripes' (also 'zero'/'ones' aliases)."""
    low = spec.lower()
    if low in ("zero", "zeros", "allzeros"):
        return "fill", 0x00
    if low in ("ones", "allones"):
        return "fill", 0xFF
    if low == "stripes":
        return "stripes", None
    if low.startswith("fill:"):
        hx = low[5:]
        if len(hx) != 2:
            raise ValueError(f"invalid --ram fill byte: {spec!r}")
        return "fill", int(hx, 16)
    raise ValueError(f"invalid --ram spec: {spec!r} (expected fill:XX or stripes)")


def sha1_bytes(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


def sha1_file(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def trace_paths(prefix_or_gz: str) -> Tuple[str, str]:
    """Normalize a trace path prefix or .ramtrace.gz path to (gz_path, json_path)."""
    if prefix_or_gz.endswith(".ramtrace.gz"):
        base = prefix_or_gz[: -len(".ramtrace.gz")]
    elif prefix_or_gz.endswith(".ramtrace.json"):
        base = prefix_or_gz[: -len(".ramtrace.json")]
    else:
        base = prefix_or_gz
    return base + ".ramtrace.gz", base + ".ramtrace.json"


def write_ramtrace(
    out_prefix: str,
    raw_frames: bytes,
    metadata: dict,
) -> Tuple[str, str]:
    """Write NAME.ramtrace.gz and NAME.ramtrace.json from raw N*2048 bytes."""
    if len(raw_frames) % RAM_SIZE != 0:
        raise ValueError(
            f"RAM trace byte length {len(raw_frames)} is not a multiple of {RAM_SIZE}"
        )
    frames = len(raw_frames) // RAM_SIZE
    gz_path, json_path = trace_paths(out_prefix)
    parent = os.path.dirname(os.path.abspath(gz_path))
    os.makedirs(parent, exist_ok=True)
    with gzip.open(gz_path, "wb", compresslevel=6) as gz:
        gz.write(raw_frames)
    doc = {
        "format": RAMTRACE_FORMAT,
        "emulator": metadata["emulator"],
        "version": metadata["version"],
        "rom_sha1_file": metadata["rom_sha1_file"],
        "pad_sha1": metadata["pad_sha1"],
        "frames": frames,
        "sample_point": metadata["sample_point"],
        "input_offset": metadata["input_offset"],
        "power_on": metadata["power_on"],
        "settings": metadata["settings"],
    }
    for k, v in metadata.items():
        if k not in doc:
            doc[k] = v
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(doc, f, indent=2, sort_keys=True)
        f.write("\n")
    return gz_path, json_path


def read_ramtrace(path: str) -> Tuple[bytes, dict]:
    """Read (raw_bytes, metadata_dict) from a .ramtrace.gz or prefix."""
    gz_path, json_path = trace_paths(path)
    with gzip.open(gz_path, "rb") as gz:
        raw = gz.read()
    if len(raw) % RAM_SIZE != 0:
        raise ValueError(
            f"{gz_path}: length {len(raw)} is not a multiple of {RAM_SIZE}"
        )
    meta: dict = {}
    if os.path.exists(json_path):
        with open(json_path, "r", encoding="utf-8") as f:
            meta = json.load(f)
    return raw, meta


def fm2_to_pad(fm2_text: str, source: str = "", rom_sha1_file: str = "") -> PadFile:
    """Convert an FCEUX FM2 text movie to a PadFile (dropping frame 0 per spec).

    Per shared definitions: FM2 frame k is ratnes frame k-1, so the first FM2
    input line (the power-on lead frame) is dropped.
    """
    region = "ntsc"
    saw_pal = False
    saw_dendy = False
    frames: List[PadFrame] = []
    dropped = False
    for line_no, line in enumerate(fm2_text.splitlines(), start=1):
        if line == "":
            continue
        if line.startswith("|"):
            parts = line.split("|")
            if len(parts) != 6 or parts[0] != "" or parts[5] != "":
                raise ValueError(f"FM2 line {line_no}: bad input line {line!r}")
            cmd = int(parts[1])
            p0_s = parts[2].replace(" ", ".")
            p1_s = parts[3].replace(" ", ".") if parts[3] else "........"
            pad0 = parse_pad_byte(p0_s, line_no)
            pad1 = parse_pad_byte(p1_s, line_no)
            reset = bool(cmd & 0x01)
            if not dropped:
                dropped = True
                if pad0 != 0 or pad1 != 0:
                    raise ValueError(
                        f"FM2 line {line_no}: first frame has buttons pressed"
                    )
                continue
            frames.append(PadFrame(pad0=pad0, pad1=pad1, reset=reset))
        else:
            if line.startswith("palFlag "):
                saw_pal = line.split(" ", 1)[1].strip() == "1"
            elif line.startswith("dendy "):
                saw_dendy = line.split(" ", 1)[1].strip() == "1"
    if saw_dendy:
        region = "dendy"
    elif saw_pal:
        region = "pal"
    headers: Dict[str, str] = {}
    if rom_sha1_file:
        headers["rom_sha1_file"] = rom_sha1_file
    if source:
        headers["source"] = source
    headers["region"] = region
    headers["frames"] = str(len(frames))
    return PadFile(headers=headers, frames=frames)
