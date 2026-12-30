"""Reads a cartridge image: iNES and NES 2.0, from a file, a zip with one image in it, or ZIP:MEMBER.

The rules are those of crates/cart/src/ines.rt, field by field, and for old headers that can't name their board those of
src/image.rt; tests/test_kit.py compares them.

https://www.nesdev.org/wiki/INES
https://www.nesdev.org/wiki/NES_2.0
"""
import hashlib
import os
import re
import zipfile
import zlib
from functools import lru_cache
from typing import NamedTuple

PRG_UNIT, CHR_UNIT, TRAINER = 0x4000, 0x2000, 512


class ImageError(ValueError):
    """The file is no image that `ratnes` would load."""


class Image(NamedTuple):
    mapper: int
    submapper: int
    prg: bytes
    chr: bytes          # CHR ROM; empty if the board has RAM there
    mirroring: str      # "horizontal", "vertical" or "four"
    battery: bool
    region: str         # "ntsc", "pal" or "dendy"
    prg_ram: int        # bytes, as the header says or implies
    prg_nvram: int
    chr_ram: int
    chr_nvram: int
    trainer: bytes
    nes2: bool
    sha256: str         # of the whole file, header included, as in an .rnm movie
    name: str
    named_by: str = ""  # "checksum" or "flag" if the board isn't what the header says, but what it stands for
    data: bytes = b""   # the file as it is


def _rom_size(low, high, unit):
    if high != 0x0F:
        return (high << 8 | low) * unit
    return (1 << (low >> 2)) * ((low & 3) * 2 + 1)


def _ram_size(nibble):
    return 64 << nibble if nibble else 0


def _nes2(d):
    return dict(
        mapper=d[6] >> 4 | d[7] & 0xF0 | (d[8] & 15) << 8, submapper=d[8] >> 4,
        region={1: "pal", 3: "dendy"}.get(d[12] & 3, "ntsc"),
        prg_ram=_ram_size(d[10] & 15), prg_nvram=_ram_size(d[10] >> 4),
        chr_ram=_ram_size(d[11] & 15), chr_nvram=_ram_size(d[11] >> 4), nes2=True,
    ), _rom_size(d[4], d[9] & 15, PRG_UNIT), _rom_size(d[5], d[9] >> 4, CHR_UNIT)


def _ines(d):
    # Old tools wrote text over the end of the header: then only the low half of the mapper counts.
    clean = not d[7] & 0x0C and not any(d[12:16])
    ram = (d[8] or 1) * 0x2000 if clean else 0x2000
    battery = bool(d[6] & 2)
    return dict(
        mapper=d[6] >> 4 | (d[7] & 0xF0 if clean else 0), submapper=0,
        region="pal" if clean and d[9] & 1 else "ntsc",
        prg_ram=0 if battery else ram, prg_nvram=ram if battery else 0,
        chr_ram=0 if d[5] else 0x2000, chr_nvram=0, nes2=False,
    ), d[4] * PRG_UNIT, d[5] * CHR_UNIT


@lru_cache(None)
def known():
    """{CRC-32 of the ROMs: bytes 6 to 12 of the header} for the games of src/known.rt."""
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "src", "known.rt"), encoding="utf-8") as f:
        rows = re.findall(r"^    0x(\w{8}), 0x(\w{6})(\w\w), 0x(\w{4}),", f.read(), re.M)
    return {int(crc, 16): bytes.fromhex(a + "00" + b + c) for crc, a, b, c in rows}


def _by_checksum(data):
    """The header of a game whose old one can't name its board, or None."""
    if data[7] & 0x0C == 8 or data[6] & 4 or not data[4] or len(data) != 16 + data[4] * PRG_UNIT + data[5] * CHR_UNIT:
        return None
    row = known().get(zlib.crc32(data[16:]))
    return row and data[:6] + row + bytes(3)


def _by_flag(d):
    """The header that bit 3 of byte 6 stands for on mappers 70 and 78, where it never meant four screens, or None.
    https://www.nesdev.org/wiki/INES_Mapper_070, https://www.nesdev.org/wiki/INES_Mapper_078"""
    if d[7] & 0x0C or not d[6] & 8 or any(d[12:16]) or d[6] >> 4 | d[7] & 0xF0 not in (70, 78):
        return None
    six = d[6] & 0xF7
    if d[6] >> 4 == 70 & 15:
        return d[:6] + bytes((six & 15 | 0x80, d[7] & 15 | 0x90)) + d[8:]
    return d[:6] + bytes((six, d[7] | 8, 0x30, 0, 0x70 if d[6] & 2 else 7, 0 if d[5] else 7, d[9] & 1, 0, 0, 0))


def _widened(d, size):
    """The header that says 8 KiB of PRG ROM, for an old one that can't and has 0 there, or None.
    https://www.nesdev.org/wiki/NROM"""
    if d[4] or d[6] & 4 or d[7] & 15 or any(d[8:16]) or size != 16 + 0x2000 + d[5] * CHR_UNIT:
        return None
    return d[:4] + bytes((13 << 2, d[5], d[6], d[7] | 8, 0, 15, 0x70 if d[6] & 2 else 7, 0 if d[5] else 7)) + bytes(4)


def parse(data, name=""):
    """The image in a file's bytes."""
    return _read(bytes(data), name)._replace(data=bytes(data))


def _read(data, name):
    if len(data) < 16:
        raise ImageError("shorter than a header")
    if data[:4] != b"NES\x1a":
        raise ImageError("not an iNES image")
    sha256 = hashlib.sha256(data).hexdigest()
    for how, head in (("checksum", _by_checksum(data)), ("flag", _by_flag(data[:16]))):
        if head:
            return _parse(head + data[16:], name, sha256, how)
    small = _widened(data[:16], len(data))
    return _parse(small + data[16:], name, sha256)._replace(nes2=False) if small else _parse(data, name, sha256)


def _parse(data, name, sha256, named_by=""):
    start = 16 + (TRAINER if data[6] & 4 else 0)
    if data[7] & 0x0C == 8:
        fields, prg, chars = _nes2(data)
        if start + prg + chars > len(data):  # garbage in byte 7 of an older header
            fields, prg, chars = _ines(data)
    else:
        fields, prg, chars = _ines(data)
    if not prg:
        raise ImageError("no PRG ROM")
    if start + prg + chars > len(data):
        raise ImageError("the file ends before its ROM does")
    mirroring = "four" if data[6] & 8 or fields["mapper"] in (99, 186) else "vertical" if data[6] & 1 else "horizontal"
    return Image(prg=bytes(data[start:start + prg]), chr=bytes(data[start + prg:start + prg + chars]),
                 mirroring=mirroring, battery=bool(data[6] & 2), trainer=bytes(data[16:start]),
                 sha256=sha256, name=name, named_by=named_by, **fields)


def known_header():
    """The games of src/known.rt as a C header."""
    rows = ["    {0x%08X, {%s}}," % (crc, ", ".join("0x%02X" % b for b in row)) for crc, row in known().items()]
    return """/* Written by `python3 -m tools.kit header` from src/known.rt, which says what this is: don't edit.
 * The CRC-32 of a game's ROMs, and bytes 6 to 12 of the header that names its board. */
#ifndef KIT_KNOWN_H
#define KIT_KNOWN_H

#include <stdint.h>

static const struct { uint32_t crc; uint8_t head[7]; } KIT_KNOWN[%d] = {
%s
};

#endif
""" % (len(rows), "\n".join(rows))


def load(spec):
    """The bytes and the name of an image: FILE.nes, a zip with exactly one image, or FILE.zip:MEMBER."""
    spec = os.fspath(spec)
    at = spec.lower().rfind(".zip:")
    if at >= 0 and not os.path.exists(spec):
        with zipfile.ZipFile(spec[:at + 4]) as z:
            return z.read(spec[at + 5:]), spec[at + 5:]
    if spec.lower().endswith(".zip"):
        with zipfile.ZipFile(spec) as z:
            names = [n for n in z.namelist() if n.lower().endswith(".nes")]
            if len(names) != 1:
                raise ImageError("%s holds %d images; name one as FILE.zip:MEMBER" % (spec, len(names)))
            return z.read(names[0]), names[0]
    with open(spec, "rb") as f:
        return f.read(), os.path.basename(spec)


def read(spec):
    """The image that a file, a zip or ZIP:MEMBER holds."""
    return parse(*load(spec))
