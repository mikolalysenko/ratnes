"""Reuse compact transfer costs across price plans.

Only the prices of a book's endpoints can move. Fingerprint the book bytes
and every referenced gate except its claim and row charges. A fixed member
contributes only its current frame bound. Neither this directory nor an
arithmetic index is ever an input to liftcheck.
"""
from hashlib import sha256
from pathlib import Path
import os
from struct import Struct
from tempfile import NamedTemporaryFile

if __package__:
    from .gateprices import GATE
else:
    from gateprices import GATE


HEADER = Struct("<4sI")
DEPENDENCY = Struct("<H32s")
ROW = Struct("<III")
EDGE = Struct("<IqI")
VERSION = b"RBC1"


def fingerprint(gates, k):
    """Include the step, terms, and the full domain used for alignment."""
    g = gates.gates[k]
    data = memoryview(gates.data)
    if k + 1 < len(gates.gates):
        following = gates.gates[k + 1]
        end = following.position - 6 - 1026 * len(following.terms)
    else:
        end = len(data) - 4 - 8 * len(gates.entrances)
    start = g.position - 6 - 1026 * len(g.terms)
    h = sha256(data[start:g.position])
    pos = g.position + 8
    for offset, _ in g.charges:
        h.update(data[pos:offset])
        pos = offset + 4
    h.update(data[pos:end])
    return h.digest()


class Books:
    """Private, replaceable files, one per book digest."""

    def __init__(self, directory, gates, bounds):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.gates = gates
        self.bounds = bounds
        self.fingerprints = {}
        self.hits = self.misses = 0

    def identity(self, k):
        if k not in self.fingerprints:
            self.fingerprints[k] = fingerprint(self.gates, k)
        return self.fingerprints[k]

    def price(self, target, step):
        if target < GATE:
            return (self.bounds[target] + 1) * step
        return self.gates.units[target]

    def lookup(self, path, key):
        try:
            raw = path.read_bytes()
        except FileNotFoundError:
            return None
        if len(raw) < 32 + HEADER.size:
            return None
        payload = memoryview(raw)[32:]
        h = sha256(key)
        h.update(payload)
        if raw[:32] != h.digest():
            return None
        version, count = HEADER.unpack_from(payload)
        pos = HEADER.size
        if version != VERSION or count > len(self.gates.gates):
            return None
        for _ in range(count):
            k, want = DEPENDENCY.unpack_from(payload, pos)
            if k >= len(self.gates.gates) or self.identity(k) != want:
                return None
            pos += DEPENDENCY.size
        return payload[pos:]

    def restore(self, graph, data):
        pos = 0
        while pos < len(data):
            label, count, n = ROW.unpack_from(data, pos)
            pos += ROW.size
            g = self.gates.gates[(label - GATE) >> 16]
            units = self.gates.units[label]
            end = pos + n * EDGE.size
            if end > len(data):
                raise ValueError("truncated cached transfers")
            least = {j: (w + self.price(j, g.step) - units, way)
                     for j, w, way in EDGE.iter_unpack(data[pos:end])}
            graph.install(label, units, 1 if g.terms else g.step, count, least)
            pos = end

    def add(self, graph, data, parse):
        key = sha256(data).digest()
        path = self.directory / (key.hex() + ".rbc")
        saved = self.lookup(path, key)
        if saved is not None:
            self.restore(graph, saved)
            self.hits += 1
            return
        self.misses += 1
        record = Record(graph, self)
        parse(record, self.gates, self.bounds, data)
        record.write(path, key)


class Record:
    """Keep the first tightest exit per target, exactly as in Prices.row."""

    def __init__(self, graph, books):
        self.graph = graph
        self.books = books
        self.dependencies = set()
        self.rows = bytearray()

    def row(self, label, units, step, offers):
        before = self.graph.exits
        least = self.graph.row(label, units, step, offers)
        k = (label - GATE) >> 16
        scale = self.books.gates.gates[k].step
        self.dependencies.add(k)
        self.rows.extend(ROW.pack(label, self.graph.exits - before, len(least)))
        for j, (spare, way) in least.items():
            if j >= GATE:
                self.dependencies.add((j - GATE) >> 16)
            offset = units + spare - self.books.price(j, scale)
            self.rows.extend(EDGE.pack(j, offset, way))

    def write(self, path, key):
        meta = bytearray(HEADER.pack(VERSION, len(self.dependencies)))
        for k in sorted(self.dependencies):
            meta.extend(DEPENDENCY.pack(k, self.books.identity(k)))
        h = sha256(key)
        h.update(meta)
        h.update(self.rows)
        # Readers should see either a complete file or a miss.
        with NamedTemporaryFile(dir=path.parent, delete=False) as f:
            temp = Path(f.name)
            try:
                f.write(h.digest())
                f.write(meta)
                f.write(self.rows)
                f.close()
                os.replace(temp, path)
            finally:
                temp.unlink(missing_ok=True)
