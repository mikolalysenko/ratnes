#!/usr/bin/env python3
"""Render a raw `ratnes pipe` palette+frame dump (1536 + 122880 bytes) to PNG."""
from __future__ import annotations

import argparse
import struct
import zlib
from typing import Optional, Sequence

WIDTH = 256
HEIGHT = 240
PALETTE_BYTES = 512 * 3
VIDEO_BYTES = WIDTH * HEIGHT * 2


def _png_chunk(tag: bytes, data: bytes) -> bytes:
    crc = zlib.crc32(tag + data) & 0xFFFFFFFF
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)


def raw_frame_to_png(raw: bytes) -> bytes:
    if len(raw) != PALETTE_BYTES + VIDEO_BYTES:
        raise ValueError(f"Expected {PALETTE_BYTES + VIDEO_BYTES} bytes, got {len(raw)}")
    pal = raw[:PALETTE_BYTES]
    vid = raw[PALETTE_BYTES:]
    rows = bytearray()
    for y in range(HEIGHT):
        rows.append(0)  # filter type 0 (None)
        base = y * WIDTH * 2
        for x in range(WIDTH):
            px = (vid[base + x * 2] | (vid[base + x * 2 + 1] << 8)) & 0x1FF
            poff = px * 3
            rows.append(pal[poff])
            rows.append(pal[poff + 1])
            rows.append(pal[poff + 2])
    ihdr = struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0)
    idat = zlib.compress(bytes(rows), 6)
    return (
        b"\x89PNG\r\n\x1a\n"
        + _png_chunk(b"IHDR", ihdr)
        + _png_chunk(b"IDAT", idat)
        + _png_chunk(b"IEND", b"")
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Convert raw ratnes palette+video dump to PNG.")
    p.add_argument("raw", help="Input raw dump (1536-byte palette + 122880-byte pixels)")
    p.add_argument("-o", "--out", required=True, help="Output PNG path")
    args = p.parse_args(argv)
    png = raw_frame_to_png(open(args.raw, "rb").read())
    with open(args.out, "wb") as f:
        f.write(png)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
