#!/usr/bin/env python3
"""Drop unused definitions from RLTG v1 gates. Only liftcheck can verify the result.

Each gate has its own dictionaries. Keep their order and never change row
numbers, state deltas, prices, or the entrance list. See docs/semantics-lift.md.
"""
import argparse
import io
import mmap
from pathlib import Path
import struct
import sys
from array import array


SHORT = struct.Struct("<H")
WORD = struct.Struct("<I")


class Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def skip(self, size):
        at = self.pos
        if size > len(self.data) - at:
            raise ValueError("truncated gate file at byte %d" % at)
        self.pos += size
        return at

    def short(self):
        return SHORT.unpack_from(self.data, self.skip(2))[0]

    def word(self):
        return WORD.unpack_from(self.data, self.skip(4))[0]

    def pool(self, width):
        count = self.word()
        return self.skip(width * count), count, width


class References:
    """Positions of the dictionary indices, relative to one block of bytes."""
    def __init__(self):
        self.positions = array("Q")
        self.live = set()

    def add(self, reader, base, count, stride, offset):
        pos = reader.skip(count * stride) + offset
        end = pos + count * stride
        self.positions.extend(range(pos - base, end - base, stride))
        self.live.update(WORD.unpack_from(reader.data, i)[0] for i in range(pos, end, stride))

    def rewrite(self, buf, ids):
        for pos in self.positions:
            old = WORD.unpack_from(buf, pos)[0]
            if ids[old] != old:
                WORD.pack_into(buf, pos, ids[old])


def index(live, count, kind):
    if live and max(live) >= count:
        raise ValueError("out-of-range %s reference" % kind)
    return {old: i for i, old in enumerate(sorted(live))}


def emit_pool(out, data, pool, ids):
    start, _, width = pool
    out.write(WORD.pack(len(ids)))
    for i in ids:
        pos = start + i * width
        out.write(data[pos:pos + width])


def read_sums(r, weights):
    # The limits on term counts are those of typed_joint.rt.
    sums = []
    for _ in range(r.word()):
        start = r.pos
        n = r.short()
        if n > 16:
            raise ValueError("too many terms in a gate sum")
        r.skip(n * 6)
        for pos in range(start + 4, r.pos, 6):
            if WORD.unpack_from(r.data, pos)[0] >= weights:
                raise ValueError("out-of-range weight reference")
        sums.append((start, r.pos))
    return sums


def emit_sums(out, r, pool, sums, cap_ids):
    # Only weights mentioned by a surviving sum are needed.
    used = set()
    for i in cap_ids:
        start, end = sums[i]
        used.update(WORD.unpack_from(r.data, p)[0] for p in range(start + 4, end, 6))
    ids = index(used, pool[1], "weight")
    emit_pool(out, r.data, pool, ids)
    out.write(WORD.pack(len(cap_ids)))
    for i in cap_ids:
        start, end = sums[i]
        buf = bytearray(r.data[start:end])
        for p in range(4, len(buf), 6):
            WORD.pack_into(buf, p, ids[WORD.unpack_from(buf, p)[0]])
        out.write(buf)


def emit_gate(r, out):
    start = r.pos
    terms = r.short()
    if terms > 16:
        raise ValueError("too many price terms in a gate")
    r.skip(1026 * terms + 12)
    out.write(r.data[start:r.pos])
    sets, rels = r.pool(32), r.pool(8192)
    shared = r.pos
    kinds, pairs = References(), References()
    kinds.add(r, shared, 2048, 4, 0)
    pairs.add(r, shared, r.short(), 8, 4)
    common = bytearray(r.data[shared:r.pos])
    weights = r.pool(1024)
    sums = read_sums(r, weights[1])
    start = r.pos
    ones, twos, caps = References(), References(), References()
    for _ in range(r.word()):
        # Fixed state, changes to RAM, price, then sets, pairs and limits.
        r.skip(27)
        r.skip(4 * r.short() + 4)
        ones.add(r, start, r.short(), 6, 2)
        twos.add(r, start, r.short(), 8, 4)
        caps.add(r, start, r.short(), 8, 0)
    rows = bytearray(r.data[start:r.pos])
    set_ids = index(kinds.live | ones.live, sets[1], "set")
    rel_ids = index(pairs.live | twos.live, rels[1], "relation")
    cap_ids = index(caps.live, len(sums), "sum")
    kinds.rewrite(common, set_ids)
    pairs.rewrite(common, rel_ids)
    ones.rewrite(rows, set_ids)
    twos.rewrite(rows, rel_ids)
    caps.rewrite(rows, cap_ids)
    emit_pool(out, r.data, sets, set_ids)
    emit_pool(out, r.data, rels, rel_ids)
    out.write(common)
    emit_sums(out, r, weights, sums, cap_ids)
    out.write(rows)


def rewrite(data, out):
    r = Reader(data)
    r.skip(8)
    if data[:8] != b"RLTG\x01\0\0\0":
        raise ValueError("expected RLTG v1")
    count = r.word()
    out.write(data[:r.pos])
    for _ in range(count):
        emit_gate(r, out)
    start = r.pos
    r.skip(8 * r.word())
    if r.pos != len(data):
        raise ValueError("trailing bytes in gate file")
    out.write(data[start:r.pos])


def compact(data):
    out = io.BytesIO()
    rewrite(data, out)
    return out.getvalue()


def convert(source, destination):
    with source.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        out = destination.open("xb")
        try:
            with out:
                rewrite(data, out)
                return len(data), out.tell()
        except BaseException:
            destination.unlink()
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    try:
        before, after = convert(args.source, args.destination)
    except (OSError, ValueError, OverflowError) as exc:
        parser.error(str(exc))
    print("RLTG bytes %d -> %d" % (before, after))


if __name__ == "__main__":
    main()
