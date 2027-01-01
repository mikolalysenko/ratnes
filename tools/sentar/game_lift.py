"""ROM-bound suggestions for sharing the next frame of an exhaustive search.

These files have no executable expressions. Even an overly broad profile
must pass the observer's RAM guard for each concrete continuation.
"""
from __future__ import annotations

from hashlib import sha256
import json
from pathlib import Path
import re


def profile(name):
    path = Path(name)
    if name in ("smb", "smb-combo"):
        path = Path(__file__).with_name("lifts") / (name + ".json")
    with path.open("rb") as file:
        data = file.read(16385)
    if len(data) > 16384:
        raise ValueError("game lift profile exceeds 16 KiB")
    config = json.loads(data)
    validate(config)
    config["sha256"] = sha256(data).hexdigest()
    return config


def validate(config):
    if (not isinstance(config, dict) or set(config) != {"version", "name", "rom_sha256", "ram"}
            or type(config["version"]) is not int or config["version"] != 1):
        raise ValueError("expected a version 1 game lift profile with name, rom_sha256 and ram")
    if not isinstance(config["name"], str) or not re.fullmatch("[A-Za-z0-9_-]{1,64}", config["name"]):
        raise ValueError("invalid game lift name")
    if not isinstance(config["rom_sha256"], str) or not re.fullmatch("[0-9a-f]{64}", config["rom_sha256"]):
        raise ValueError("expected a lowercase cartridge SHA-256 in game lift")
    if not isinstance(config["ram"], list) or not 1 <= len(config["ram"]) <= 32:
        raise ValueError("game lift requires 1 to 32 RAM cells")
    seen = set()
    for item in config["ram"]:
        if (not isinstance(item, dict) or set(item) != {"address", "keep"}
                or not isinstance(item["address"], str) or not re.fullmatch("0[0-7][0-9a-fA-F]{2}", item["address"])
                or not isinstance(item["keep"], str) or not re.fullmatch("[0-9a-fA-F]{2}", item["keep"])):
            raise ValueError("game lift needs address 0000..07ff and keep 00..fe in hex")
        address = int(item["address"], 16)
        if address in seen or int(item["keep"], 16) == 255:
            raise ValueError("duplicate address or empty game lift mask")
        seen.add(address)


# docs/savestate-format.md, canonical full save of VERSION only. CONS starts
# after the header + section tag/length. Region, PPU wait and counters
# precede the 2 KiB RAM. Never project another format or the search key.
VERSION = 27  # nes::FORMAT_VERSION
MAGIC = b"RNST" + VERSION.to_bytes(2, "little") + b"CONS"
RAM = 6 + 8 + 1 + 8 + 4 * 8  # header, section tag and length, region, PPU wait, four counters


def carry(retained, origin, other, state):
    """A cell never overwritten during the trace keeps that parent's exact byte."""
    if not retained:
        return state
    result = bytearray(state)
    for addr in retained:
        i = RAM + addr
        if state[i] != origin[i]:
            raise ValueError("RAM observer reported an untouched cell whose value changed")
        result[i] = other[i]
    return bytes(result)


def key(state, cells):
    if not state.startswith(MAGIC) or len(state) < RAM + 2048:
        raise ValueError(f"game lift requires a version {VERSION} ratnes savestate")
    data = bytearray(state)
    for index, keep in cells:
        data[RAM + index] &= keep
    return bytes(data)


def families(frontier, config, stats):
    """Compare complete bytes outside the nominated bits. Keep all parents."""
    if not config or len(frontier) < 2:
        for node in frontier:
            yield [node], ()
        return
    cells = [(int(item["address"], 16), int(item["keep"], 16)) for item in config["ram"]]
    groups = {}
    for node in frontier:
        groups.setdefault(key(node.state, cells), []).append(node)
    for parents in groups.values():
        if len(parents) == 1:
            yield parents, ()
            continue
        changed = []
        for index, _ in cells:
            diff = 0
            origin = parents[0].state[RAM + index]
            for other in parents[1:]:
                diff |= origin ^ other.state[RAM + index]
            if diff:
                changed.append((index, diff))
        stats["groups"] += 1
        stats["largest_group"] = max(stats["largest_group"], len(parents))
        yield parents, changed
