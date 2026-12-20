#!/usr/bin/env python3
"""Pack RLFT v1 RAM slices for liftcheck --blocks. This tool proves nothing.

Member references are translated to virtual offsets in a shared block
dictionary. Unreferenced input records may disappear. Trust only the
checker's verdict on the resulting pair, the program and the expected claim.
"""
import argparse
import mmap
import struct
import sys
from array import array
from pathlib import Path

PAGE = 32
WIDTH = 4 * PAGE
LIMIT = (1 << 32) // PAGE


def _layout(blob):
    if len(blob) < 64 or struct.unpack_from("<4sH", blob) != (b"RLFT", 1):
        raise ValueError("expected RLFT v1")
    g, m, r, a, b = struct.unpack_from("<5I", blob, 24)
    members = 64 + 4 * g
    ram = members + 56 * m
    rest = ram + 4 * r
    if rest + 16 * a + 4 * b != len(blob):
        raise ValueError("RLFT length mismatch")
    refs = {}
    for p in range(members + 36, ram, 56):
        i, n = struct.unpack_from("<IH", blob, p)
        if i + n > r or n > 2048:
            raise ValueError("invalid member RAM slice")
        refs.setdefault((i, n), []).append(p)
    return ram, rest, refs


def pack(blob):
    ram, rest, refs = _layout(blob)
    meta = bytearray(blob[:ram])
    meta.extend(blob[rest:])
    struct.pack_into("<I", meta, 32, 0)
    directory = array("I")
    if directory.itemsize != 4:
        raise ValueError("need 32-bit unsigned int")
    ids = {}
    for i, n in sorted(refs):
        if not n:
            continue
        if len(directory) + (n + PAGE - 1) // PAGE > LIMIT:
            raise ValueError("virtual RAM indices exceed 32 bits")
        for p in refs[i, n]:
            struct.pack_into("<I", meta, p, PAGE * len(directory))
        lo, hi = ram + 4 * i, ram + 4 * (i + n)
        for p in range(lo, hi, WIDTH):
            data = blob[p:min(p + WIDTH, hi)].ljust(WIDTH, b"\0")
            directory.append(ids.setdefault(data, len(ids)))
    if not directory:
        ids[bytes(WIDTH)] = 0
        directory.append(0)
    for (i, n), offsets in refs.items():
        if n == 0 and i > PAGE * len(directory):
            for p in offsets:
                struct.pack_into("<I", meta, p, 0)
    if sys.byteorder != "little":
        directory.byteswap()
    header = struct.pack("<4sHBBII", b"RBLK", 1, 5, 0, len(directory), len(ids))
    return meta, header + directory.tobytes() + b"".join(ids)


def convert(source, metadata, blocks):
    with source.open("rb") as stream:
        with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as buf:
            original = len(buf)
            meta, pages = pack(buf)
    created = []
    try:
        for path, data in ((metadata, meta), (blocks, pages)):
            with path.open("xb") as out:
                created.append(path)
                out.write(data)
    except BaseException:
        for path in created:
            path.unlink()
        raise
    print(f"{original} bytes -> {len(meta)} metadata + {len(pages)} blocks")
    print("Unverified. Run liftcheck with both files and the expected claim.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "metadata", "blocks"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        convert(args.source, args.metadata, args.blocks)
    except (OSError, ValueError) as e:
        parser.error(str(e))


if __name__ == "__main__":
    main()
