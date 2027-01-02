#!/usr/bin/env python3
"""Recover a tick at one-row idle loops in compact RLTJ candidates.

The cartridge must contain a JMP to its own address at the requested PC.
Only a tick can make the pending bit true in this row. typed_edge::tick_ok
therefore has the row's price plus one frame available. The original writer
may have used a lower price shared with some other path through the book.

Recompute joins and replay the complete candidate with liftcheck after use.
"""
import argparse
import hashlib
import json
import mmap
import os
from pathlib import Path
import struct
import sys

if __package__:
    from . import fold
    from .bookstats import Reader
else:
    import fold
    from bookstats import Reader


def check_jump(rom, pc):
    """Check the proposed idle instruction in an iNES NROM cartridge."""
    if not 0x8000 <= pc <= 0xfffd:
        raise ValueError("expected a three-byte instruction in PRG ROM")
    header = rom.read(16)
    if len(header) != 16 or header[:4] != b"NES\x1a":
        raise ValueError("expected an iNES image")
    # https://www.nesdev.org/wiki/NES_2.0 and https://www.nesdev.org/wiki/NROM
    # In NES 2.0 the low nibbles of bytes 8 and 9 extend the mapper and
    # PRG size. This helper supports the linear 16 and 32 KiB encodings.
    version = header[7] & 0x0c
    if version not in (0, 8) or header[4] not in (1, 2) or (header[6] | header[7]) & 0xf0:
        raise ValueError("expected iNES NROM")
    if version == 8 and (header[8] | header[9]) & 0x0f:
        raise ValueError("expected NES 2.0 NROM with a 16 or 32 KiB program")
    offset = 16 + (512 if header[6] & 4 else 0)
    rom.seek(offset + (pc - 0x8000) % (0x4000 * header[4]))
    if rom.read(3) != struct.pack("<BH", 0x4c, pc):
        raise ValueError("expected an idle JMP to the same address")


def single_rows(reader, pairs, summed):
    """Locate one-row gate contracts without retaining their exits."""
    counts = []
    total, _ = reader.contracts(summed, pairs, counts)
    bound = set()
    for _ in range(reader.word()):
        tag, root, n = reader.word(), reader.word(), reader.short()
        if root >= total or n != counts[root]:
            raise ValueError("binding and contract disagree")
        reader.skip(4 * n)
        if tag >> 31:
            bound.add(root)
    single = {}
    for i in range(total):
        n, size = reader.word(), reader.word()
        if n * 3 > size:
            raise ValueError("invalid listing size")
        start = reader.skip(size)
        if n == 1 and i in bound:
            single[i] = (start, reader.pos)
    if reader.pos != len(reader.data):
        raise ValueError("trailing bytes after compact listings")
    return single


def at_pc(row, pc):
    return row.state[12] == 1 and struct.unpack_from("<H", row.state, 10)[0] == pc


def idle(data, bounds, entry, pc, summed):
    reader = Reader(data)
    reader.pos, end = bounds
    row = fold.decode(reader, entry, summed)
    call = reader.number()
    for _ in range(reader.number()):
        reader.number()
    if reader.pos != end:
        raise ValueError("listing size differs from row data")
    return (call == 0 and row.price == entry.price and at_pc(row, pc)
            and row.state[13] == 1 and row.state[15] == 0
            and row.state[23:27] == bytes(4))


def improve(reader, entry, count, pc, summed, paid):
    """Rebase all price deltas following a changed exit, including decreases."""
    source = target = entry
    payload = bytearray()
    raised = largest = 0
    for _ in range(count):
        start = reader.pos
        row = fold.decode(reader, source, summed)
        if fold.encode(source, row) != reader.data[start:reader.pos]:
            raise ValueError("expected canonical compact exits")
        new = row
        if at_pc(row, pc) and row.state[15] == 1 and row.price < paid:
            if paid > fold.U32:
                raise ValueError("tick price out of range")
            raised += 1
            largest = max(largest, paid - row.price)
            new = row._replace(price=paid)
        payload += fold.encode(target, new)
        source, target = row, new
    return payload, raised, largest


def copy_span(data, out, start, end):
    while start < end:
        stop = min(end, start + (1 << 20))
        out.write(data[start:stop])
        start = stop


def changes(data, pc):
    reader = Reader(data)
    version, scale, pairs, sides = reader.tables()
    if version not in (6, 7) or sides != 1 or scale == 0:
        raise ValueError("expected a compact single-sided book with positive price scale")
    summed = version == 7
    start = reader.pos
    single = single_rows(reader, pairs, summed)
    reader.pos = start
    entry = fold.START
    patches = []
    raised = largest = 0
    for i in range(reader.book(pairs)):
        entry = fold.decode(reader, entry, summed)
        reader.writes()
        count = reader.number()
        if i not in single or not at_pc(entry, pc) or not idle(data, single[i], entry, pc, summed):
            for _ in range(count):
                reader.row(summed)
            continue
        start = reader.pos
        payload, n, gain = improve(reader, entry, count, pc, summed, entry.price + scale)
        if n:
            patches.append((start, reader.pos, payload))
            raised += n
            largest = max(largest, gain)
    return patches, dict(changed_contracts=len(patches), raised_exits=raised, max_increase=largest)


def emit(data, out, patches):
    start = 0
    for before, end, payload in patches:
        copy_span(data, out, start, before)
        out.write(payload)
        start = end
    copy_span(data, out, start, len(data))


def run(args):
    with args.rom.open("rb") as rom:
        check_jump(rom, args.pc)
    if args.book.is_symlink() or not args.book.is_file():
        raise ValueError("expected a regular input book")
    if os.path.lexists(args.output):
        raise ValueError("output already exists")
    with args.book.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        if hashlib.sha256(data).hexdigest() != args.expect:
            raise ValueError("unexpected input digest")
        patches, report = changes(data, args.pc)
        with args.output.open("xb") as out:
            emit(data, out, patches)
    digest = hashlib.sha256()
    with args.output.open("rb") as out:
        for block in iter(lambda: out.read(1 << 20), b""):
            digest.update(block)
    report.update(input_sha256=args.expect, candidate_sha256=digest.hexdigest(), requires_replay=True)
    print(json.dumps(report, sort_keys=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("book", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--expect", required=True, help="expected input SHA-256")
    parser.add_argument("--rom", required=True, type=Path, help="iNES NROM image for the idle JMP check")
    parser.add_argument("--pc", required=True, type=fold.integer, help="address of the idle JMP")
    try:
        run(parser.parse_args())
    except (OSError, ValueError, OverflowError, struct.error) as exc:
        print("idle: %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
