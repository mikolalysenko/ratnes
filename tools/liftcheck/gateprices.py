#!/usr/bin/env python3
"""Search the integer prices of a fixed gate assignment.

The inputs are arithmetic constraints, not evidence of machine behaviour.
A proposed change must still pass liftcheck on the full certificate.
"""
import argparse
from collections import defaultdict
from dataclasses import dataclass
from heapq import heappop, heappush
import json
from pathlib import Path
import struct

GATE = 1 << 31


def effective(units, step):
    """Least positive claim answering the same strict whole-frame requests."""
    return units - (units - 1) % step if units > 0 else units


def available(units, step):
    """Largest claim at this step whose effective cost is at most units."""
    return units + (-units) % step if units > 0 else units


@dataclass
class Solution:
    extra: dict
    parent: dict

    def path(self, label):
        """A tight walk up to a member, a capped row or a repeated row."""
        seen = set()
        while label in self.parent and label not in seen:
            seen.add(label)
            other, way, slack = self.parent[label]
            yield label, way, slack, self.extra[label], other
            label = other


class Prices:
    """Constraints on U = gate claim minus the row's fixed charge.

    Each exit x from i to j supplies a constraint
        effective(U[i] + extra[i]) <= U[i] + slack[x] + extra[j].
    The step is one for rows with price terms. A member is a fixed sink.
    Only the least slack to the same destination can bind.
    """

    def __init__(self):
        self.units = {}
        self.step = {}
        self.back = defaultdict(list)
        self.exits = 0
        self.seeds = set()
        self._front = None

    def row(self, label, units, step, offers):
        """offers yields (destination, spare units) in exit order."""
        least = {}
        count = 0
        for way, (other, spare) in enumerate(offers):
            if other not in least or spare < least[other][0]:
                least[other] = spare, way
            count += 1
        self.install(label, units, step, count, least)
        return least

    def install(self, label, units, step, count, least):
        """Install the tightest offer per target after checking the new prices."""
        if not GATE <= label < 2 * GATE or label in self.units or not 1 <= step < 1 << 32:
            raise ValueError("invalid or repeated gate row %d" % label)
        minimum = effective(units, step) - units
        for other, (spare, way) in least.items():
            if not 0 <= other < 2 * GATE or spare < minimum or not 0 <= way < count:
                raise ValueError("infeasible price at row %d exit %d" % (label, way))
        self.exits += count
        self._front = None
        self.units[label] = units
        self.step[label] = step
        for other, (spare, way) in least.items():
            self.edge(label, other, spare, way)

    def edge(self, label, other, spare, way):
        self.back[other].append((label, spare, way))
        if spare < 0 and other >= GATE:
            self.seeds.add(other)

    def solve(self, limit, gains=None):
        """Greatest simultaneous increases up to limit, with fixed destinations.

        Gains are hypothetical improvements to the offers of particular
        members. A label with no path to a cheaper sink keeps the cap.
        """
        gains = gains or {}
        if limit < 0 or any(i not in self.back or i >= GATE or v < 0 for i, v in gains.items()):
            raise ValueError("expected nonnegative limits and known member gains")
        queue = []
        extra = {}
        parent = {}
        for i in self.back:
            if i < GATE:
                extra[i] = gains.get(i, 0)
                heappush(queue, (extra[i], i))
            elif i not in self.units:
                raise ValueError("unserved gate row %d" % i)
        # Nonnegative spare makes each relaxation at least its argument.
        # A negative spare can tighten even a capped predecessor. Seed the
        # corresponding targets and allow a popped row to improve again.
        for i in self.seeds:
            extra[i] = limit
            heappush(queue, (limit, i))
        while queue:
            value, other = heappop(queue)
            if value != extra[other]:
                continue
            for i, spare, way in self.back.get(other, ()):
                old = extra.get(i, limit)
                if value + spare >= old:
                    continue
                base = self.units[i]
                new = available(base + value + spare, self.step[i]) - base
                if new < old:
                    extra[i] = new
                    parent[i] = (other, way, spare)
                    heappush(queue, (new, i))
        return Solution({i: extra.get(i, limit) for i in self.units}, parent)

    def outgoing(self):
        if self._front is None:
            front = defaultdict(list)
            for other, edges in self.back.items():
                if other >= GATE and other not in self.units:
                    raise ValueError("unserved gate row %d" % other)
                for i, spare, way in edges:
                    front[i].append((other, spare, way))
            self._front = front
        return self._front

    def demands(self, requests):
        """Least increases forced by a set of requests, including at members.

        Visit only the rows with unpaid obligations. If an increase gets
        absorbed by the local slack or the integer step it stops here.
        """
        if any(i not in self.units or v < 0 for i, v in requests.items()):
            raise ValueError("expected nonnegative requests at known rows")
        front = self.outgoing()
        wanted = {}
        queue = []
        for i, x in requests.items():
            if x:
                wanted[i] = x
                heappush(queue, (-x, i))
        while queue:
            neg, i = heappop(queue)
            if -neg != wanted[i] or i < GATE:
                continue
            base = self.units[i]
            due = effective(base - neg, self.step[i]) - base
            for other, spare, _ in front[i]:
                amount = due - spare
                if amount > wanted.get(other, 0):
                    wanted[other] = amount
                    heappush(queue, (-amount, other))
        return wanted


# A private arithmetic index for comparing requests without reading the
# instruction listings again. No code in liftcheck accepts these records.
HEADER = struct.Struct("<4sIQ")
ROW = struct.Struct("<IqII")
EDGE = struct.Struct("<IQI")


def save(graph, f):
    front = graph.outgoing()
    # Version 2 stores spare above the effective (rounded) price. Version
    # 1 stored spare above the original price and required it nonnegative.
    f.write(HEADER.pack(b"RGP2", len(graph.units), graph.exits))
    for i, u in graph.units.items():
        edges = front[i]
        f.write(ROW.pack(i, u, graph.step[i], len(edges)))
        rebate = u - effective(u, graph.step[i])
        f.write(b"".join(EDGE.pack(j, s + rebate, w) for j, s, w in edges))


def load(f):
    graph = Prices()
    magic, rows, exits = HEADER.unpack(f.read(HEADER.size))
    if magic not in (b"RGP1", b"RGP2"):
        raise ValueError("unknown price index")
    count = 0
    for _ in range(rows):
        label, units, step, n = ROW.unpack(f.read(ROW.size))
        if n > 65535 or not GATE <= label < 2 * GATE or label in graph.units or not step:
            raise ValueError("invalid row in price index")
        graph.units[label] = units
        graph.step[label] = step
        data = f.read(n * EDGE.size)
        if len(data) != n * EDGE.size:
            raise ValueError("truncated transfers in price index")
        rebate = units - effective(units, step) if magic == b"RGP2" else 0
        for other, spare, way in EDGE.iter_unpack(data):
            graph.edge(label, other, spare - rebate, way)
        count += n
    if count > exits or f.read(1):
        raise ValueError("inconsistent price index")
    graph.exits = exits
    return graph


def label(text):
    gate, row = map(int, text.split(":"))
    if not 0 <= gate < 32768 or not 0 <= row < 65536:
        raise ValueError("expected GATE:ROW")
    return GATE + (gate << 16) + row


def show(i):
    if i < GATE:
        return "member %d" % i
    return "%d:%d" % divmod(i - GATE, 65536)


def amounts(args, parse):
    result = {}
    for x in args:
        name, units = x.split("=")
        key = parse(name)
        if key in result:
            raise ValueError("repeated request for %s" % name)
        result[key] = int(units)
    return result


def inputs(args):
    if args.index:
        if args.gates or args.members or args.books or args.save or args.write_gates or args.cache:
            raise ValueError("an index can only be used to analyze prices")
        with args.index.open("rb") as f:
            return None, load(f)
    if not (args.gates and args.members and args.books):
        raise ValueError("supply --index, or --gates and --members and the gate books")
    if __package__:
        from .pricegraph import read
    else:
        from pricegraph import read
    return read(args.gates, args.members, args.books, args.cache)


def run(args):
    requests = amounts(args.request, label)
    gains = amounts(args.gain, int)
    if args.write_gates and gains:
        raise ValueError("cannot write gates with hypothetical member gains")
    gates, graph = inputs(args)
    solution = graph.solve(args.limit, gains)
    wanted = graph.demands(requests) if requests else {}
    report = {
        "rows": len(graph.units),
        "exits": graph.exits,
        "constraints": sum(map(len, graph.back.values())),
        "increased": sum(x > 0 for x in solution.extra.values()),
        "required_rows": sum(i >= GATE for i in wanted),
        "required_member_gains": {show(i): x for i, x in wanted.items() if i < GATE},
        "requests": {show(i): {"requested": x, "available": solution.extra[i]} for i, x in requests.items()},
        "limit": args.limit,
        "assumed_member_gains": {show(i): x for i, x in gains.items()},
    }
    if args.cache:
        report["cache"] = graph.cache
    if args.trace is not None:
        if args.trace not in graph.units:
            raise ValueError("unknown trace start")
        report["trace"] = [[show(i), way, spare, x, show(j)]
                           for i, way, spare, x, j in solution.path(args.trace)]
    if args.save:
        with args.save.open("xb") as f:
            save(graph, f)
    if args.write_gates:
        data = gates.change(solution.extra)
        with args.write_gates.open("xb") as f:
            f.write(data)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gates", type=Path, help="RLTG v1 gate file")
    parser.add_argument("--members", type=Path, help="RLFT v3 segment")
    parser.add_argument("books", nargs="*", type=Path, help="RLTJ v2, v3, v6 or v7 files")
    parser.add_argument("--cache", type=Path, help="reuse transfer costs for unchanged books and gate domains")
    parser.add_argument("--save", type=Path, help="save arithmetic index for later requests")
    parser.add_argument("--index", type=Path, help="read a previously saved index")
    parser.add_argument("--limit", type=int, required=True, help="cap on each row increase, in price units")
    parser.add_argument("--request", action="append", default=[], metavar="GATE:ROW=INCREASE")
    parser.add_argument("--gain", action="append", default=[], metavar="MEMBER=INCREASE",
                        help="model additional units available at a fixed return")
    parser.add_argument("--trace", type=label, metavar="GATE:ROW", help="follow a limiting path to a member or cap")
    parser.add_argument("--write-gates", type=Path, help="new candidate RLTG with the greatest increases")
    try:
        report = run(parser.parse_args())
    except (OSError, ValueError, struct.error, IndexError, KeyError) as exc:
        parser.error(str(exc))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
