#!/usr/bin/env python3
"""Reduce one RLTG table and its auxiliary compact books to reachable rows.

Only for a complete gate group with no outside references to its row or
contract numbers. Supply its original, pinned impact.py index. The output
needs a new check of the entire proof.
"""
import argparse
from collections import deque
from contextlib import contextmanager
import hashlib
import json
import mmap
import os
from pathlib import Path
import struct
import sys
import tempfile

if __package__:
    from . import frontier, gatepack, impact, prune
else:
    import frontier
    import gatepack
    import impact
    import prune


GATE = impact.GATE
WORD = struct.Struct("<I")
PAIR = struct.Struct("<II")
BOND = struct.Struct("<IIH")


def _table(r):
    terms = r.short()
    if terms > 16:
        raise ValueError("too many gate price terms")
    r.skip(1026 * terms + 12)
    r.pool(32)
    r.pool(8192)
    r.skip(2048 * 4)
    r.skip(8 * r.short())
    weights = r.pool(1024)
    gatepack.read_sums(r, weights[1])
    n = r.word()
    if n > 65536:
        raise ValueError("too many rows in gate")
    return n


def _row(r):
    r.skip(27)
    r.skip(4 * r.short())
    tail = r.pos
    r.skip(4)
    for size in (6, 8, 8):
        r.skip(size * r.short())
    return tail


def _header(data):
    r = gatepack.Reader(data)
    if data[:8] != b"RLTG\x01\0\0\0":
        raise ValueError("expected RLTG v1")
    r.skip(8)
    count = r.word()
    if count > 32768:
        raise ValueError("too many gates")
    return r, count


def layout(data, graph):
    """Check that the index serves exactly these rows. Read all entrances."""
    r, count = _header(data)
    rows = 0
    for gate in range(count):
        n = _table(r)
        rows += n
        base = GATE + (gate << 16)
        for j in range(n):
            if base + j not in graph:
                raise ValueError("gate row missing from index")
            _row(r)
    if rows != len(graph):
        raise ValueError("unexpected row in index")
    entries = [PAIR.unpack_from(data, r.skip(8)) for _ in range(r.word())]
    if r.pos != len(data) or not entries:
        raise ValueError("expected entrances and no trailing bytes")
    return entries


def renumber(graph, entries):
    """Follow all exits of every reachable row. Retain order within each gate."""
    live = {v for _, v in entries}
    queue = deque(live)
    while queue:
        u = queue.popleft()
        if u not in graph:
            raise ValueError("unknown entrance or destination")
        for v in graph[u]:
            if v >= GATE and v not in live:
                live.add(v)
                queue.append(v)
    labels = {}
    last = -1
    for u in sorted(live):
        base = u & ~65535
        last = max(last + 1, base)
        labels[u] = last
    return labels


def _rows(r, out, base, n, labels):
    # A retained row normally sees the state of the previous retained row.
    # Across a gap only the RAM changes are relative. Compose the skipped
    # writes, keeping the last value and mask for each affected address.
    pending = {}
    for j in range(n):
        start = r.pos
        tail = _row(r)
        if base + j in labels and not pending:
            out.write(r.data[start:r.pos])
            continue
        for k in range(start + 29, tail, 4):
            address = gatepack.SHORT.unpack_from(r.data, k)[0] & 2047
            pending[address] = r.data[k + 2:k + 4]
        if base + j in labels:
            out.write(r.data[start:start + 27])
            out.write(gatepack.SHORT.pack(len(pending)))
            for address, pair in sorted(pending.items()):
                out.write(gatepack.SHORT.pack(address) + pair)
            out.write(r.data[tail:r.pos])
            pending.clear()


def gates(data, labels, out):
    """Keep gate numbers and dictionaries. Rewrite rows and entrance words."""
    r, count = _header(data)
    out.write(data[:r.pos])
    for gate in range(count):
        start = r.pos
        n = _table(r)
        base = GATE + (gate << 16)
        out.write(data[start:r.pos - 4])
        out.write(WORD.pack(sum(base + j in labels for j in range(n))))
        _rows(r, out, base, n, labels)
    count = r.word()
    out.write(WORD.pack(count))
    for _ in range(count):
        member, row = PAIR.unpack_from(data, r.skip(8))
        out.write(PAIR.pack(member, labels[row]))


def _bonds(book, graph, remaining, labels):
    records = bytearray()
    kept = 0
    changed = False
    for u, root, n, start in book.bonds:
        if u not in remaining:
            raise ValueError("duplicate or unexpected bond")
        remaining.remove(u)
        targets = struct.unpack_from("<%dI" % n, book.data, start)
        if tuple(graph[u]) != targets:
            raise ValueError("index and book disagree on destinations")
        if any(v >= GATE and v not in graph for v in targets):
            raise ValueError("missing destination")
        if u not in labels:
            changed = True
            continue
        moved = tuple(labels[v] if v >= GATE else v for v in targets)
        changed |= labels[u] != u or moved != targets
        records.extend(BOND.pack(labels[u], root, n))
        records.extend(struct.pack("<%dI" % n, *moved))
        kept += 1
    return changed, kept, records


def reduce_book(data, graph, remaining, labels, out):
    """Return the action for one book, writing only replacement files.

    Request pruning when removing bonds. A pure renumbering leaves
    the body intact. No book can name a contract number in another book.
    """
    book = prune.Book(data)
    changed, kept, records = _bonds(book, graph, remaining, labels)
    if not changed:
        return "reuse"
    if not kept:
        return "omit"
    prune.copy_range(data, out, 0, book.bonds_at)
    out.write(WORD.pack(kept))
    out.write(records)
    prune.copy_range(data, out, book.start, len(data))
    return "prune" if kept < len(book.bonds) else "replace"


@contextmanager
def _input(path, pin):
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular input file")
    with path.open("rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as data:
        if hashlib.sha256(data).hexdigest() != pin:
            raise ValueError("digest mismatch for " + path.name)
        yield data


def _convert(data, graph, remaining, labels, path):
    count = len(remaining)
    with tempfile.TemporaryFile(dir=path.parent) as buf:
        action = reduce_book(data, graph, remaining, labels, buf)
        info = dict(action=action, name=path.name, served=count - len(remaining))
        if action == "prune":
            buf.flush()
            with mmap.mmap(buf.fileno(), 0, access=mmap.ACCESS_READ) as raw, path.open("xb") as out:
                info["pruning"] = prune.rewrite(raw, out)
            info["action"] = "replace"
        elif action == "replace":
            buf.seek(0)
            with path.open("xb") as out:
                for block in iter(lambda: buf.read(1 << 20), b""):
                    out.write(block)
    if info["action"] == "replace":
        info.update(sha256=frontier.digest(path), size=path.stat().st_size)
    return info


def _emit(args, out):
    graph, files = impact.read_index(args.index, args.index_sha256)
    names = {args.gates.name}
    remaining = set(graph)
    with _input(args.gates, args.expect) as data:
        labels = renumber(graph, layout(data, graph))
        dest = out / args.gates.name
        with dest.open("xb") as f:
            gates(data, labels, f)
    books = []
    for record in files:
        source = Path(record["path"])
        if source.name in names or not source.name or source.name in (".", ".."):
            raise ValueError("expected distinct input filenames")
        names.add(source.name)
        with _input(source, record["sha256"]) as data:
            info = _convert(data, graph, remaining, labels, out / source.name)
        if info["served"] != record["gate_rows"]:
            raise ValueError("index and book disagree on row count")
        books.append(info)
    if remaining:
        raise ValueError("incomplete gate books")
    return dict(rows=len(graph), retained_rows=len(labels), books=books, requires_replay=True,
                gates=dest.name, input_sha256=args.expect, index_sha256=args.index_sha256,
                candidate_sha256=frontier.digest(dest))


def run(args):
    if os.path.lexists(args.output):
        raise ValueError("output already exists")
    with tempfile.TemporaryDirectory(dir=args.output.parent) as stage:
        out = Path(stage) / "sliced"
        out.mkdir()
        result = _emit(args, out)
        out.rename(args.output)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("gates", type=Path, help="original RLTG v1 gate file")
    parser.add_argument("output", type=Path, help="new directory for replacements")
    parser.add_argument("--expect", required=True, help="SHA-256 of the gate file")
    parser.add_argument("--index", required=True, type=Path, help="complete impact.py index")
    parser.add_argument("--index-sha256", required=True, help="SHA-256 of the index")
    args = parser.parse_args()
    try:
        print(json.dumps(run(args), sort_keys=True))
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
