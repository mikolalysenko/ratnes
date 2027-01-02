#!/usr/bin/env python3
"""Find a cheapest bundle of proposed exit credits for fixed gate routes.

Costs model work. Credits model proposed increases in price units. This
program does not validate a proposal or produce a lower-bound certificate.
"""
import argparse
from collections import defaultdict
from dataclasses import dataclass
from heapq import heappush, heappop
import json
from pathlib import Path
import struct

if __package__:
    from . import gateprices as gp
else:
    import gateprices as gp


@dataclass(frozen=True)
class Edit:
    name: str
    cost: int
    # Disjoint sets of transfers within each edit, with additive effects across edits.
    credits: tuple


def number(x):
    if type(x) is not int or x < 1:
        raise ValueError("expected a positive integer")
    return x


def endpoint(x, source=False):
    """Encode a wildcard gate as its negative first row."""
    if type(x) is not str:
        raise ValueError("expected GATE:ROW, GATE:* or m:MEMBER")
    if not source and x.startswith("m:"):
        key = int(x[2:])
        if 0 <= key < gp.GATE:
            return key
        raise ValueError("invalid member number")
    if x.endswith(":*"):
        return -gp.label(x[:-1] + "0")
    return gp.label(x)


def parse(data):
    if type(data) is not list:
        raise ValueError("expected a list of edits")
    edits = []
    seen = set()
    for item in data:
        if type(item) is not dict or set(item) != {"name", "cost", "credits"}:
            raise ValueError("each edit needs name, cost and credits")
        name = item["name"]
        if type(name) is not str or not name.strip() or name in seen:
            raise ValueError("expected distinct nonempty edit names")
        seen.add(name)
        rules = item["credits"]
        if not rules or type(rules) is not list:
            raise ValueError("expected at least one credit")
        triples = []
        for rule in rules:
            if type(rule) is not list or len(rule) != 3:
                raise ValueError("expected [source, target, units]")
            u, v, amount = rule
            triples.append((endpoint(u, True), endpoint(v), number(amount)))
        edits.append(Edit(name, number(item["cost"]), tuple(triples)))
    return sorted(edits, key=lambda e: e.name)


def bits(mask):
    while mask:
        bit = mask & -mask
        yield bit
        mask -= bit


def reduce_cores(cores):
    """A subset already forces the choice of an edit from its supersets."""
    kept = []
    for mask in sorted(set(cores), key=lambda x: (bin(x).count("1"), x)):
        if not any(mask & c == c for c in kept):
            kept.append(mask)
    return kept


def minimum(cores, costs, budget):
    """A* over sets of unhit cores. All edits have a positive, one-time cost."""
    if not cores:
        return 0
    if not all(cores):
        return None
    hits = defaultdict(int)
    cheapest = []
    for k, c in enumerate(cores):
        cheapest.append(min(costs[b] for b in bits(c)))
        for bit in bits(c):
            hits[bit] |= 1 << k

    def floor(todo):
        # Pairwise disjoint cores require separate purchases.
        used = value = 0
        for b in bits(todo):
            k = b.bit_length() - 1
            if not used & cores[k]:
                value += cheapest[k]
                used |= cores[k]
        return value

    todo = (1 << len(cores)) - 1
    queue = [(floor(todo), 0, todo, 0)]
    best = {todo: 0}
    while queue:
        _, paid, todo, chosen = heappop(queue)
        if not todo:
            return chosen
        if best[todo] != paid:
            continue
        budget.take()
        first = cores[(todo & -todo).bit_length() - 1]
        for b in bits(first):
            rest = todo & ~hits[b]
            new = paid + costs[b]
            if rest not in best or new < best[rest]:
                best[rest] = new
                heappush(queue, (new + floor(rest), new, rest, chosen | b))
    raise AssertionError("unreachable with nonempty cores")


class Budget:
    def __init__(self, count):
        self.remaining = number(count)

    def take(self):
        if self.remaining == 0:
            raise ValueError("planning budget exhausted, optimum unknown")
        self.remaining -= 1

def selectors(label):
    if label < gp.GATE:
        return (label,)
    return (label, -(label & ~65535))


def compile_edits(graph, edits):
    """Index the named credits while checking them against actual transfers."""
    table = defaultdict(list)
    for k, edit in enumerate(edits):
        for src, dst, delta in edit.credits:
            table[src, dst].append((1 << k, delta))
    matched = set()
    sources = {u for u, v in table}
    effects = {}
    for u, ways in graph.outgoing().items():
        keys = [a for a in selectors(u) if a in sources]
        if not keys:
            continue
        row = {}
        for v, _, _ in ways:
            values = []
            mask = 0
            for a in keys:
                for b in selectors(v):
                    if (a, b) not in table:
                        continue
                    matched.add((a, b))
                    for bit, delta in table[a, b]:
                        if bit & mask:
                            raise ValueError("overlapping credits in " + edits[bit.bit_length() - 1].name)
                        mask |= bit
                        values.append((bit, delta))
            if values:
                row[v] = (mask, tuple(values))
        if row:
            effects[u] = row
    if len(matched) != len(table):
        raise ValueError("credit matches no transfer")
    return effects


def conflicts(graph, requests, limit, baseline, effects, chosen):
    """Carry one witness for each unpaid demand, including paths through cycles.

    If a path already asks too much at a fixed member or a row cap, every
    feasible selection must include a previously unchosen edit on that path.
    A saved mask belongs to the actual walk at update time. Walking a mutable
    predecessor table afterwards could lose part of a repeated walk.
    """
    queue = []
    need = {}
    masks = {}
    failures = set()

    def ask(u, amount, mask):
        if amount <= baseline.get(u, 0) or amount <= need.get(u, 0):
            return
        if u < gp.GATE or amount > limit:
            failures.add(mask)
        else:
            need[u] = amount
            masks[u] = mask
            heappush(queue, (-amount, u))

    for u, amount in requests.items():
        ask(u, amount, 0)
    front = graph.outgoing()
    while queue and 0 not in failures:
        neg, u = heappop(queue)
        if need[u] != -neg:
            continue
        units = graph.units[u]
        due = gp.effective(units - neg, graph.step[u]) - units
        row = effects.get(u)
        seen = masks[u]
        for v, spare, _ in front[u]:
            amount = due - spare
            if amount <= 0:
                continue
            mask = seen
            if row and v in row:
                bits_here, changes = row[v]
                mask |= bits_here & ~chosen
                if bits_here & chosen:
                    amount -= sum(d for b, d in changes if b & chosen)
            ask(v, amount, mask)
    return failures


def plan(graph, requests, edits, limit, gains=None, budget=100000):
    """Return an exact optimum in the menu, or establish that none fits."""
    if not requests or any(i not in graph.units or x < 0 for i, x in requests.items()):
        raise ValueError("expected nonnegative requests at known gate rows")
    if limit < 0:
        raise ValueError("expected a nonnegative cap")
    costs = {1 << k: number(e.cost) for k, e in enumerate(edits)}
    effects = compile_edits(graph, edits)
    baseline = graph.solve(limit, gains).extra
    baseline.update(gains or {})
    cores = []
    calls = 0
    left = Budget(budget)
    while True:
        chosen = minimum(cores, costs, left)
        if chosen is None:
            return {"feasible": False, "searches": calls, "states": budget - left.remaining}
        left.take()
        calls += 1
        new = conflicts(graph, requests, limit, baseline, effects, chosen)
        if not new:
            return {"feasible": True, "cost": sum(costs[b] for b in bits(chosen)),
                    "edits": [e.name for k, e in enumerate(edits) if chosen & (1 << k)],
                    "searches": calls, "cores": len(cores), "states": budget - left.remaining}
        cores = reduce_cores([*cores, *new])

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, required=True, help="gateprices.py index")
    parser.add_argument("--menu", type=Path, required=True, help="JSON list of proposed credits")
    parser.add_argument("--limit", type=int, required=True, help="cap on each gate increase")
    parser.add_argument("--budget", type=int, default=100000, help="limit on search states")
    parser.add_argument("--request", action="append", default=[], required=True, metavar="GATE:ROW=INCREASE")
    parser.add_argument("--gain", action="append", default=[], metavar="MEMBER=INCREASE")
    args = parser.parse_args()
    try:
        edits = parse(json.loads(args.menu.read_text()))
        requests = gp.amounts(args.request, gp.label)
        gains = gp.amounts(args.gain, int)
        with args.index.open("rb") as f:
            graph = gp.load(f)
        result = plan(graph, requests, edits, args.limit, gains, args.budget)
    except (OSError, ValueError, struct.error) as exc:
        parser.error(str(exc))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
