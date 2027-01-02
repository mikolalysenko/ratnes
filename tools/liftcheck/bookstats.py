#!/usr/bin/env python3
"""Count declared listings of a compact RLTJ file without expanding machine states.

Use the concurrent row count to plan diagnostics. It cannot verify a proof
or predict how much memory each row requires.
See the compact file layout in docs/semantics-lift.md.
"""
import argparse
import hashlib
import heapq
import json
import mmap
from pathlib import Path
import re
import struct
import sys


# Compact integers use one byte below 192, two up to prefix 254, or
# prefix 255 and a little-endian word. Large changes often contain long
# runs of single-byte deletes. These have no payload after the tag.
SIZE = bytes([1] * 192 + [2] * 63 + [5])
DELETES = re.compile(b"[" + re.escape(bytes(range(1, 192, 4))) + b"]+")


class Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def skip(self, size):
        start = self.pos
        self.pos += size
        if self.pos > len(self.data):
            raise ValueError("truncated compact book at byte %d" % start)
        return start

    def byte(self):
        return self.data[self.skip(1)]

    def short(self):
        return struct.unpack_from("<H", self.data, self.skip(2))[0]

    def word(self):
        return struct.unpack_from("<I", self.data, self.skip(4))[0]

    def number(self):
        first = self.byte()
        if first < 192:
            return first
        if first == 255:
            return self.word()
        return 192 + 256 * (first - 192) + self.byte()

    def changes(self, width):
        left = self.number()
        data, pos = self.data, self.pos
        try:
            while left:
                first = data[pos]
                if left >= 8 and first < 192 and first & 3 == 1:
                    # Bound the run by the count, even if the next field
                    # happens to look like another delete.
                    end = DELETES.match(data, pos, pos + left).end()
                    left -= end - pos
                    pos = end
                    continue
                # Both longer encodings store the low bits in byte two.
                edit = (first if first < 192 else data[pos + 1]) & 3
                pos += SIZE[first]
                left -= 1
                if edit != 1:
                    pos += SIZE[data[pos]]
                if edit >= 2:
                    pos += SIZE[data[pos]]
                    if width == 2:
                        pos += SIZE[data[pos]]
        except IndexError:
            raise ValueError("truncated compact change at byte %d" % pos) from None
        self.skip(pos - self.pos)

    def row(self, summed):
        """Skip a compact row, returning its signed price change."""
        flags = self.byte()
        if flags & (128 if summed else 192) or flags & 12 == 12:
            raise ValueError("invalid compact row flags")
        if flags & 1:
            fields = self.byte()
            self.skip(2 * bin(fields & 63).count("1") + (11 if fields & 64 else 0))
            if fields & 128:
                self.number()
        if flags & 2:
            self.skip(4 * self.number())
        change = 0
        if flags & 12:
            change = self.number() * (1 if flags & 4 else -1)
        if flags & 16:
            self.changes(1)
        if flags & 32:
            self.changes(2)
        if summed and flags & 64:
            self.changes(1)
        return change

    def book(self, pairs):
        self.skip(256 + (pairs + 7) // 8)
        return self.word()

    def writes(self):
        count = self.number()
        data, pos = self.data, self.pos
        try:
            for _ in range(count):
                pos += SIZE[data[pos]]
                pos += SIZE[data[pos]]
        except IndexError:
            raise ValueError("truncated compact writes at byte %d" % pos) from None
        self.skip(pos - self.pos)
        self.changes(1)

    def contracts(self, summed, pairs, exit_counts=None):
        contracts = self.book(pairs)
        exits = 0
        for _ in range(contracts):
            self.row(summed)
            self.writes()
            count = self.number()
            exits += count
            if exit_counts is not None:
                exit_counts.append(count)
            for _ in range(count):
                self.row(summed)
        return contracts, exits

    def tables(self):
        self.skip(4)
        magic = self.data[:4]
        version = self.word()
        if magic != b"RLTJ" or version not in (5, 6, 7):
            raise ValueError("expected RLTJ compact format 5, 6 or 7")
        self.skip(2 if version == 5 else 1026 * self.short())
        scale = self.word()
        self.set_count = self.word()
        self.sets_at = self.skip(32 * self.set_count)
        self.skip(8192 * self.word())
        self.kinds_at = self.skip(8192)
        pairs = self.short()
        self.skip(8 * pairs)
        if version == 7:
            self.skip(1024 * self.word())
            for _ in range(self.word()):
                self.skip(6 * self.short())
        sides = self.short()
        return version, scale, pairs, sides

    def header(self):
        version, _, pairs, sides = self.tables()
        counts = [self.contracts(version == 7, pairs) for _ in range(sides)]
        bonds = self.word()
        for _ in range(bonds):
            self.skip(4 + 4 * sides)
            self.skip(4 * self.short())
        return version, counts, bonds

    def listings(self, counts):
        """Visit listing sizes in file order, without decoding the rows."""
        for side, (count, _) in enumerate(counts):
            for contract in range(count):
                rows = self.word()
                size = self.word()
                if rows * 3 > size:
                    raise ValueError("too few bytes for declared row count")
                self.skip(size)
                yield side, contract, rows
        if self.pos != len(self.data):
            raise ValueError("trailing bytes after compact listings")


def measure(data, threads, budget):
    """The T largest listings bound the rows loaded by T concurrent checks."""
    reader = Reader(data)
    version, counts, bonds = reader.header()
    start = reader.pos
    largest = []
    total = 0
    for side, contract, rows in reader.listings(counts):
        total += rows
        item = (rows, -side, -contract)
        if len(largest) < threads:
            heapq.heappush(largest, item)
        else:
            heapq.heappushpop(largest, item)
    peak = allowed = 0
    heavy = []
    for rows, side, contract in sorted(largest, reverse=True):
        peak += rows
        if budget is None or peak <= budget:
            allowed += 1
        heavy.append(dict(side=-side, contract=-contract, rows=rows, concurrent_rows=peak))
    return dict(format=version, sides=len(counts), bonds=bonds, contracts=sum(n for n, _ in counts),
                exits=sum(n for _, n in counts), rows=total, header_bytes=start, file_bytes=len(data),
                threads=threads, row_budget=budget, fitting_threads=allowed, largest=heavy)


def profile(path, threads, budget=None):
    if not 1 <= threads <= 16:
        raise ValueError("expected 1 to 16 checker threads")
    if budget is not None and budget <= 0:
        raise ValueError("row budget must be positive")
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular compact book")
    with path.open("rb") as stream, mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as data:
        report = measure(data, threads, budget)
        report.update(file=str(path), sha256=hashlib.sha256(data).hexdigest())
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("book", nargs="+", type=Path)
    parser.add_argument("--threads", type=int, default=1, help="maximum simultaneous listings")
    parser.add_argument("--row-budget", type=int, metavar="N",
                        help="total allowed rows across simultaneous listings")
    args = parser.parse_args()
    try:
        reports = [profile(path, args.threads, args.row_budget) for path in args.book]
    except (OSError, ValueError, OverflowError) as exc:
        print("bookstats: %s" % exc, file=sys.stderr)
        return 2
    for report in reports:
        print(json.dumps(report, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
