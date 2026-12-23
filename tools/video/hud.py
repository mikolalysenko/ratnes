"""Pure-Python pixel-art HUD & controller input renderer (zero third-party dependencies).

Draws crisp 5x7 bitmap text, a miniature NES controller pad display, exact timestamps,
frame counters, and watched RAM bytes directly onto a 256-pixel-wide RGB24 buffer.
Because it renders at native NES pixel resolution before nearest-neighbor upscaling,
every character and controller icon scales razor-sharp with zero font/freetype dependency.
"""
from __future__ import annotations

import dataclasses
from typing import Dict, List, Optional, Sequence, Tuple

# Standard NES controller bit order (matching crates/movie & docs/pipe-protocol.md)
BTN_A = 0x01
BTN_B = 0x02
BTN_SELECT = 0x04
BTN_START = 0x08
BTN_UP = 0x10
BTN_DOWN = 0x20
BTN_LEFT = 0x40
BTN_RIGHT = 0x80

# Compact 5x7 bitmap font (uppercase + digits + punctuation; 7 rows of 5-bit masks).
_FONT_5X7: Dict[str, Tuple[int, ...]] = {
    " ": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00),
    "!": (0x04, 0x04, 0x04, 0x04, 0x04, 0x00, 0x04),
    "#": (0x0A, 0x0A, 0x1F, 0x0A, 0x1F, 0x0A, 0x0A),
    "$": (0x04, 0x0F, 0x14, 0x0E, 0x05, 0x1E, 0x04),
    "%": (0x18, 0x19, 0x02, 0x04, 0x08, 0x13, 0x03),
    "&": (0x0C, 0x12, 0x14, 0x08, 0x15, 0x12, 0x0D),
    "'": (0x04, 0x04, 0x08, 0x00, 0x00, 0x00, 0x00),
    "(": (0x02, 0x04, 0x08, 0x08, 0x08, 0x04, 0x02),
    ")": (0x08, 0x04, 0x02, 0x02, 0x02, 0x04, 0x08),
    "*": (0x00, 0x0A, 0x04, 0x1F, 0x04, 0x0A, 0x00),
    "+": (0x00, 0x04, 0x04, 0x1F, 0x04, 0x04, 0x00),
    ",": (0x00, 0x00, 0x00, 0x00, 0x00, 0x04, 0x08),
    "-": (0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00),
    ".": (0x00, 0x00, 0x00, 0x00, 0x00, 0x0C, 0x0C),
    "/": (0x01, 0x02, 0x02, 0x04, 0x08, 0x08, 0x10),
    "0": (0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E),
    "1": (0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "2": (0x0E, 0x11, 0x01, 0x06, 0x08, 0x10, 0x1F),
    "3": (0x1F, 0x02, 0x04, 0x06, 0x01, 0x11, 0x0E),
    "4": (0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02),
    "5": (0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E),
    "6": (0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E),
    "7": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08),
    "8": (0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E),
    "9": (0x0E, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C),
    ":": (0x00, 0x0C, 0x0C, 0x00, 0x0C, 0x0C, 0x00),
    ";": (0x00, 0x0C, 0x0C, 0x00, 0x0C, 0x04, 0x08),
    "<": (0x02, 0x04, 0x08, 0x10, 0x08, 0x04, 0x02),
    "=": (0x00, 0x00, 0x1F, 0x00, 0x1F, 0x00, 0x00),
    ">": (0x08, 0x04, 0x02, 0x01, 0x02, 0x04, 0x08),
    "?": (0x0E, 0x11, 0x01, 0x06, 0x04, 0x00, 0x04),
    "@": (0x0E, 0x11, 0x17, 0x15, 0x17, 0x10, 0x0E),
    "A": (0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11),
    "B": (0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E),
    "C": (0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E),
    "D": (0x1C, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1C),
    "E": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F),
    "F": (0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10),
    "G": (0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F),
    "H": (0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11),
    "I": (0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E),
    "J": (0x07, 0x02, 0x02, 0x02, 0x02, 0x12, 0x0C),
    "K": (0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11),
    "L": (0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F),
    "M": (0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11),
    "N": (0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x11),
    "O": (0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    "P": (0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10),
    "Q": (0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D),
    "R": (0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11),
    "S": (0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E),
    "T": (0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04),
    "U": (0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E),
    "V": (0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04),
    "W": (0x11, 0x11, 0x11, 0x15, 0x15, 0x1B, 0x11),
    "X": (0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11),
    "Y": (0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x04),
    "Z": (0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F),
    "[": (0x0E, 0x08, 0x08, 0x08, 0x08, 0x08, 0x0E),
    "]": (0x0E, 0x02, 0x02, 0x02, 0x02, 0x02, 0x0E),
    "_": (0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x1F),
    "|": (0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04),
    "~": (0x00, 0x00, 0x08, 0x15, 0x02, 0x00, 0x00),
    "\u00b7": (0x00, 0x00, 0x00, 0x04, 0x00, 0x00, 0x00),
    "\u2013": (0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00),
    "\u2014": (0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00),
}

# Colors (clean warm dark bar matching NES hardware palette)
COL_BAR_BG = (20, 20, 24)
COL_BAR_BORDER = (58, 56, 64)
COL_TITLE_BG = (24, 23, 28)
COL_TEXT = (242, 238, 228)
COL_MUTED = (148, 144, 136)
COL_ACCENT = (110, 212, 162)
COL_PAD_SHELL = (44, 44, 52)
COL_PAD_OFF = (82, 82, 92)
COL_PAD_DPAD_ON = (244, 240, 230)
COL_PAD_BTN_ON = (228, 58, 52)
COL_PAD_SEL_ON = (245, 192, 66)


@dataclasses.dataclass(frozen=True)
class RamWatch:
    """One named RAM watch read via `ratnes pipe` `peek`, e.g. `X=006D:0086`."""
    label: str
    addrs: Tuple[int, ...]  # ordered high-to-low bytes, each 0x0000..0x07FF


@dataclasses.dataclass
class HudConfig:
    title: Optional[str] = None
    items: Tuple[str, ...] = ()  # e.g. ("frame", "time", "pad1", "pad2", "watch")
    watches: Tuple[RamWatch, ...] = ()
    watermark: bool = False  # adds small "RATNES" tag in bar

    @property
    def has_top_bar(self) -> bool:
        return bool(self.title)

    @property
    def has_bottom_bar(self) -> bool:
        return bool(self.items or self.watches or self.watermark)

    @property
    def top_height(self) -> int:
        return 14 if self.has_top_bar else 0

    @property
    def bottom_height(self) -> int:
        if not self.has_bottom_bar:
            return 0
        # Extra 11px row if watches are displayed alongside frame/time/pad
        return 26 if (self.watches and (self.items or self.watermark)) else 16

    def output_size(self, width: int, height: int) -> Tuple[int, int]:
        return width, height + self.top_height + self.bottom_height


def parse_watch_spec(spec: str) -> RamWatch:
    """Parse `LABEL=ADDR[:ADDR2...]` where addresses are hex in 0000..07FF.

    Examples:
        `W=075F`        -> single byte at $075F
        `X=006D:0086`   -> 16-bit value composed of $006D (hi) and $0086 (lo)
    """
    if "=" not in spec:
        raise ValueError(f"watch spec {spec!r} must be LABEL=HEXADDR[:HEXADDR...]")
    label, rhs = spec.split("=", 1)
    label = label.strip()
    if not label:
        raise ValueError(f"watch spec {spec!r} has empty label")
    parts = [p.strip() for p in rhs.split(":") if p.strip()]
    if not parts:
        raise ValueError(f"watch spec {spec!r} has no addresses")
    addrs: List[int] = []
    for p in parts:
        cleaned = p.lstrip("$")
        if cleaned.lower().startswith("0x"):
            cleaned = cleaned[2:]
        addr = int(cleaned, 16)
        if not (0 <= addr < 0x800):
            raise ValueError(f"watch address {p!r} out of 2 KiB RAM range (0000..07FF)")
        addrs.append(addr)
    return RamWatch(label=label, addrs=tuple(addrs))


def parse_hud_items(raw: Optional[str]) -> Tuple[str, ...]:
    """Parse comma-separated HUD item list (frame, time, pad1, pad2, ratnes)."""
    if not raw:
        return ()
    valid = {"frame", "time", "pad1", "pad2", "ratnes"}
    items: List[str] = []
    for tok in raw.split(","):
        t = tok.strip().lower()
        if not t:
            continue
        if t == "pad":
            t = "pad1"
        if t not in valid:
            raise ValueError(f"unknown HUD item {tok!r} (choose from: frame, time, pad1, pad2, ratnes)")
        if t not in items:
            items.append(t)
    return tuple(items)


def _fill_rect(
    buf: bytearray,
    width: int,
    height: int,
    x: int,
    y: int,
    w: int,
    h: int,
    color: Tuple[int, int, int],
) -> None:
    x0 = max(0, x)
    y0 = max(0, y)
    x1 = min(width, x + w)
    y1 = min(height, y + h)
    if x0 >= x1 or y0 >= y1:
        return
    row_bytes = bytes(color) * (x1 - x0)
    stride = width * 3
    for row in range(y0, y1):
        off = row * stride + x0 * 3
        buf[off:off + len(row_bytes)] = row_bytes


def draw_text(
    buf: bytearray,
    width: int,
    height: int,
    x: int,
    y: int,
    text: str,
    color: Tuple[int, int, int],
) -> int:
    """Render ASCII text in 5x7 pixel font (uppercase normalized). Returns final x."""
    r, g, b = color
    stride = width * 3
    cx = x
    for ch in text.upper():
        glyph = _FONT_5X7.get(ch, _FONT_5X7["?"])
        if cx >= width:
            break
        if cx + 5 > 0:
            for gy, row_mask in enumerate(glyph):
                py = y + gy
                if py < 0 or py >= height:
                    continue
                row_off = py * stride
                for gx in range(5):
                    if row_mask & (1 << (4 - gx)):
                        px = cx + gx
                        if 0 <= px < width:
                            o = row_off + px * 3
                            buf[o] = r
                            buf[o + 1] = g
                            buf[o + 2] = b
        cx += 6
    return cx


def draw_nes_pad(
    buf: bytearray,
    width: int,
    height: int,
    x: int,
    y: int,
    pad: int,
) -> int:
    """Draw a compact 31x11 NES controller widget showing live button presses. Returns right x."""
    # Shell: 31x11
    _fill_rect(buf, width, height, x, y, 31, 11, COL_PAD_SHELL)
    # D-pad cross centered at (x+5, y+5)
    _fill_rect(buf, width, height, x + 4, y + 2, 3, 7, COL_PAD_OFF)
    _fill_rect(buf, width, height, x + 2, y + 4, 7, 3, COL_PAD_OFF)
    if pad & BTN_UP:
        _fill_rect(buf, width, height, x + 4, y + 2, 3, 3, COL_PAD_DPAD_ON)
    if pad & BTN_DOWN:
        _fill_rect(buf, width, height, x + 4, y + 6, 3, 3, COL_PAD_DPAD_ON)
    if pad & BTN_LEFT:
        _fill_rect(buf, width, height, x + 2, y + 4, 3, 3, COL_PAD_DPAD_ON)
    if pad & BTN_RIGHT:
        _fill_rect(buf, width, height, x + 6, y + 4, 3, 3, COL_PAD_DPAD_ON)
    # Select & Start pills
    sel_col = COL_PAD_SEL_ON if (pad & BTN_SELECT) else COL_PAD_OFF
    sta_col = COL_PAD_SEL_ON if (pad & BTN_START) else COL_PAD_OFF
    _fill_rect(buf, width, height, x + 11, y + 6, 4, 2, sel_col)
    _fill_rect(buf, width, height, x + 16, y + 6, 4, 2, sta_col)
    # B and A buttons
    b_col = COL_PAD_BTN_ON if (pad & BTN_B) else COL_PAD_OFF
    a_col = COL_PAD_BTN_ON if (pad & BTN_A) else COL_PAD_OFF
    _fill_rect(buf, width, height, x + 22, y + 5, 3, 3, b_col)
    _fill_rect(buf, width, height, x + 26, y + 5, 3, 3, a_col)
    return x + 31


def compose_frame(
    rgb: bytes,
    width: int,
    height: int,
    hud: HudConfig,
    *,
    frame_num: int = 0,
    time_str: str = "",
    pad0: int = 0,
    pad1: int = 0,
    watch_values: Optional[Dict[str, str]] = None,
) -> bytes:
    """Attach optional top title strip and bottom telemetry HUD bar onto an RGB24 frame."""
    if not hud.has_top_bar and not hud.has_bottom_bar:
        return rgb

    top_h = hud.top_height
    bot_h = hud.bottom_height
    out_h = height + top_h + bot_h
    stride = width * 3
    out = bytearray(out_h * stride)

    # Top title bar
    if top_h > 0:
        _fill_rect(out, width, out_h, 0, 0, width, top_h, COL_TITLE_BG)
        _fill_rect(out, width, out_h, 0, top_h - 1, width, 1, COL_BAR_BORDER)
        title = hud.title or ""
        max_chars = (width - 8) // 6
        if len(title) > max_chars:
            title = title[:max_chars - 1] + "."
        tx = max(4, (width - len(title) * 6) // 2)
        draw_text(out, width, out_h, tx, 3, title, COL_TEXT)

    # Blit original NES frame verbatim (zero pixels obscured)
    start_off = top_h * stride
    out[start_off:start_off + len(rgb)] = rgb

    # Bottom telemetry bar
    if bot_h > 0:
        by = top_h + height
        _fill_rect(out, width, out_h, 0, by, width, bot_h, COL_BAR_BG)
        _fill_rect(out, width, out_h, 0, by, width, 1, COL_BAR_BORDER)

        cx = 5
        row1_y = by + 4
        if "pad1" in hud.items:
            cx = draw_nes_pad(out, width, out_h, cx, by + 3, pad0) + 5
        if "pad2" in hud.items:
            cx = draw_nes_pad(out, width, out_h, cx, by + 3, pad1) + 5
        if "frame" in hud.items:
            cx = draw_text(out, width, out_h, cx, row1_y, f"F:{frame_num}", COL_TEXT) + 6
        if "time" in hud.items and time_str:
            cx = draw_text(out, width, out_h, cx, row1_y, time_str, COL_ACCENT) + 6

        if hud.watermark or "ratnes" in hud.items:
            tag = "RATNES"
            draw_text(out, width, out_h, width - len(tag) * 6 - 4, row1_y, tag, COL_MUTED)

        if hud.watches and watch_values:
            wy = by + 16 if (hud.items or hud.watermark) else by + 5
            wx = 5
            for w in hud.watches:
                val = watch_values.get(w.label, "??")
                wx = draw_text(out, width, out_h, wx, wy, f"{w.label}:{val}", COL_TEXT) + 6
                if wx >= width - 12:
                    break

    return bytes(out)
