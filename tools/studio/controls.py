"""Validate live controls and the switches offered by ratnes pipe."""
import re

from .bridge import Problem
from .files import choose, integer

DEVICES = {
    "pads": "Two gamepads",
    "four-score": "Four Score", "hori": "Hori 4 Players", "simple": "Famicom 4-player",
    "zapper2": "Zapper · port 2", "zapper1": "Zapper · port 1", "zapper-exp": "Zapper · expansion",
    "vaus2": "Arkanoid paddle · port 2", "vaus1": "Arkanoid paddle · port 1",
    "vaus-exp": "Arkanoid paddle · expansion", "keyboard": "Family BASIC keyboard",
    "power-pad2": "Power Pad · port 2", "power-pad1": "Power Pad · port 1",
    "family-trainer": "Family Trainer", "hyper-shot": "Hyper Shot", "boxing": "Exciting Boxing",
    "mahjong": "Mahjong", "party-tap": "Party Tap", "top-rider": "Top Rider",
    "network": "Network controller", "snes1": "SNES · port 1", "snes2": "SNES · port 2",
    "vb1": "Virtual Boy · port 1", "vb2": "Virtual Boy · port 2",
    "empty1": "Disconnect port 1", "empty2": "Disconnect port 2",
}
ADAPTERS = ("four-score", "hori", "simple")
CONFIG = {
    "region": ("ntsc", "pal", "dendy"),
    "console": ("nes-001", "nes-101", "famicom", "av-famicom"),
    "ppu": ("2c02g", "2c02e", "2c03"),
    "power-on-palette": ("zero", "blargg-nes"),
    "ppu-warmup": ("on", "off"),
    "power-on-get-first": ("0", "1"),
    "power-on-dot-offset": ("0", "1", "2"),
    "reset-wiring": ("front-loader", "ignored"),
}
# Bound a single host input before it ever becomes a line of the protocol.
SWITCHES = re.compile(r"[A-Za-z0-9*#.;:@^/_+\[\]\-]{1,512}\Z")


def settings(source):
    if not isinstance(source, dict):
        raise Problem("Invalid console preferences.")
    result = {}
    for key, value in source.items():
        choose(key, CONFIG, "console option")
        if value != "auto":
            result[key] = choose(value, CONFIG[key], key)
    return result


def inputs(values, device):
    if not isinstance(values, (list, tuple)) or len(values) != 4:
        raise Problem("Expected two controller bytes, commands and accessory switches.")
    one, two, flags, switches = values
    integer(one, 0, 255, "Pad 1")
    integer(two, 0, 255, "Pad 2")
    integer(flags, 0, 13, "Frame flags")
    if flags & 2 or not isinstance(switches, str) or not SWITCHES.fullmatch(switches):
        raise Problem("Invalid frame commands.")
    if device == "pads" and switches != "none":
        raise Problem("Unexpected accessory switches.")
    return one, two, flags, switches


def idle(device):
    extra = "none"
    if device in ADAPTERS:
        extra = "0000"
    elif device.startswith("zapper"):
        extra = "away"
    elif device.startswith("vaus"):
        extra = "256"
    return 0, 0, 0, extra


def pad_view(values, device):
    one, two, _, extra = values
    if device in ADAPTERS:
        return [one, two, int(extra[:2], 16), int(extra[2:], 16)]
    return [one, two, 0, 0]


def line(values, device):
    one, two, flags, extra = values
    if device == "pads" and flags == 0:
        return f"step {one:02x} {two:02x}"
    return f"input {one:02x} {two:02x} {flags:02x} {device} {extra}"
