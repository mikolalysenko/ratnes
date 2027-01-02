"""Search frame inputs. Merge equal saved bytes, optionally group equivalent inputs before expanding."""
from __future__ import annotations

from bisect import insort
from dataclasses import dataclass, field
from hashlib import sha256
import sys
from typing import Optional

from tools.video.movie_util import parse_pad_str

# About the loss from ten entirely different pixels. Charge both insertions and
# deletions, even a pair that cancels out before the end of the recording.
SLIP_COST = 1680

HORIZONTAL = parse_pad_str("RL")
VERTICAL = parse_pad_str("UD")


def opposing(pad):
    for player in (pad & 255, pad >> 8):
        if player & HORIZONTAL == HORIZONTAL or player & VERTICAL == VERTICAL:
            return True
    return False


@dataclass(frozen=True)
class Directions:
    """Exact statistics over a set of complete input histories up to a given step."""
    minimum: int = 0
    maximum: int = 0
    without: int = 1
    budget_without: Optional[int] = 0

    def append(self, pad, outliers):
        if opposing(pad):
            return Directions(self.minimum + 1, self.maximum + 1, 0, None)
        if not self.without:
            return self
        return Directions(self.minimum, self.maximum, self.without, max(self.budget_without, outliers))

    def union(self, other):
        budgets = [d.budget_without for d in (self, other) if d.without]
        return Directions(min(self.minimum, other.minimum), max(self.maximum, other.maximum),
                          self.without + other.without, min(budgets, default=None))

    def append_group(self, pads, outliers):
        ordinary = sum(not opposing(pad) for pad in pads)
        ways = self.without * ordinary
        return Directions(self.minimum + (ordinary == 0), self.maximum + (ordinary < len(pads)),
                          ways, max(self.budget_without, outliers) if ways else None)


@dataclass(eq=False)
class Trace:
    end: int
    # (previous trace, pad). A difference in end of 0/1/2 means repeat picture,
    # ordinary step, or the same pad held across a missing picture, respectively.
    parents: list = field(default_factory=list)
    # Additional incoming labels grouped by the port observer. The best
    # predecessor always stays at parents[0], including folded leaves.
    aliases: list = field(default_factory=list)


@dataclass
class Node:
    state: bytes
    trace: Trace
    video: bytes = b""
    chain: bytes = b""
    pad: int = 0
    loss: int = 0
    slips: int = 0
    changes: int = 0
    pressed: int = 0
    ways: int = 1
    forecast: float = 0
    directions: Optional[Directions] = None
    opposed: int = 0

    def rank(self):
        return (self.loss + self.slips * SLIP_COST + self.forecast,
                self.slips, self.opposed, self.changes, self.pressed, self.pad)


def extend(chain, video):
    return sha256(chain + sha256(video).digest()).digest()


def merge(table, node):
    # In jitter mode even the *previous output* may be compared again.
    key = (node.state, node.video, node.trace.end)
    old = table.get(key)
    if old is None:
        table[key] = node
        return
    if old.rank() <= node.rank():
        node, old = old, node
    # In exhaustive mode every survivor qualifies, including histories that
    # reach these same bytes needing more outliers than the representative.
    if node.directions is not None or (node.loss, node.slips) == (old.loss, old.slips):
        node.trace.parents.extend(old.trace.parents)
        node.trace.aliases.extend(old.trace.aliases)
        node.ways += old.ways
        if node.directions is not None:
            node.directions = node.directions.union(old.directions)
    table[key] = node


def witness(winner):
    """Follow the representative incoming edge and recover its observation alignment."""
    trace = winner.trace
    pads, alignment = [], []
    while trace.parents:
        parent, pad = trace.parents[0]
        pads.extend([pad] * (trace.end - parent.end))
        alignment.append(trace.end - 1)
        trace = parent
    return pads[::-1], alignment[::-1]


def support(tails, length):
    """Project complete surviving paths, excluding alternatives that later failed."""
    layer = {n.trace for n in tails}
    possible = [set() for _ in range(length)]
    while layer:
        earlier = set()
        for trace in layer:
            for prev, labels in trace.aliases:
                possible[prev.end].update(labels)
                earlier.add(prev)
            for prev, pad in trace.parents:
                for i in range(prev.end, trace.end):
                    possible[i].add(pad)
                earlier.add(prev)
        layer = earlier
    return possible, sum(n.ways for n in tails)


def find_start(machine, matcher, maximum):
    """Rank offsets under an explicit no-input assumption over the first few pictures."""
    window = min(8, len(matcher.groups))
    costs = [0] * (maximum + 1)
    initial = machine.save()
    for i in range(maximum + window):
        video = machine.step()[0]
        for offset in range(max(0, i + 1 - window), min(i, maximum) + 1):
            costs[offset] += matcher.compare(i - offset, video)
    best = costs.index(min(costs))
    machine.restore(initial)
    machine.step_n(best)
    return dict(idle=best, window=window, ties=costs.count(costs[best]))


class Search:
    def __init__(self, machine, matcher, options):
        self.machine = machine
        self.matcher = matcher
        self.options = options
        self.exhaustive = options.exhaustive is not None
        self.stats = dict(trials=0, forecast_steps=0, peak_states=1, pruned=0, batch_prunes=0)
        self.failure = None
        self.terminal = False
        self.schedule = None
        self.probe = None

    def finish_leaf(self, table, node):
        """Count a complete history. No successor will ever read its savestate."""
        prior = table.get(None)
        if prior is None or node.rank() < prior.rank():
            # Batched and lifted branches already provide the exact state.
            if node.state is None:
                node.state = self.machine.save()
            table[None] = node
            if prior is None:
                return
            # Preserve the first incoming edge of the preferred witness.
            edges = prior.trace.parents
            edges.append(node.trace.parents[0])
            edges[0], edges[-1] = edges[-1], edges[0]
            node.trace.parents = edges
            node, prior = prior, node
        else:
            prior.trace.parents.extend(node.trace.parents)
        prior.trace.aliases.extend(node.trace.aliases)
        prior.ways += node.ways
        prior.directions = prior.directions.union(node.directions)

    def insert(self, table, parent, i, pad, count, video, chain, state=None):
        value = self.matcher.compare(i, video)
        self.stats["trials"] += 1
        if value is None:
            return chain
        if chain is None:
            chain = extend(parent.chain, video)
        if not count:
            state = parent.state
        elif state is None and not self.terminal:
            state = self.machine.save()
        self.accept(table, parent, (pad,), count, video, chain, state, value)
        return chain

    def accept(self, table, parent, pads, count, video, chain, state, value):
        pad = pads[0]
        trace = Trace(parent.trace.end + count, [(parent.trace, pad)])
        if len(pads) > 1:
            trace.aliases.append((parent.trace, pads[1:]))
        # In exhaustive mode rank representatives by the smallest sufficient
        # per-picture budget. Every continuation takes max(prefix, suffix).
        loss = max(parent.loss, value) if self.exhaustive else parent.loss + value
        node = Node(state, trace, video if self.options.jitter else b"", chain, pad,
                    loss, parent.slips + abs(count - 1),
                    parent.changes + bin(parent.pad ^ pad).count("1"),
                    parent.pressed + count * bin(pad).count("1"), parent.ways * len(pads),
                    opposed=parent.opposed + count * opposing(pad))
        if self.exhaustive:
            node.directions = (parent.directions.append(pad, value) if len(pads) == 1
                               else parent.directions.append_group(pads, value))
        if self.terminal:
            self.finish_leaf(table, node)
        else:
            merge(table, node)

    def lifted(self, table, frontier, i):
        from .lift import successors
        for parent, pads, video, state, score in successors(self, frontier, i):
            self.accept(table, parent, pads, 1, video, extend(parent.chain, video), state, score)
            if len(table) > self.options.max_states:
                self.stats["peak_states"] = len(table)
                self.failure = "state_limit"
                return []
        return list(table.values())

    def trials(self, state, choices, slack):
        workers = getattr(self.options, "threads", 1)
        # A possible two-frame step needs the live machine at the end of
        # the first frame. Keep such steps on the single-input protocol.
        if not slack and workers > 1 and len(choices) >= 16 and hasattr(self.machine, "branches"):
            yield from self.machine.branches(state, choices, workers)
        else:
            for pad in choices:
                yield pad, self.machine.branch(state, pad), None

    def expand(self, frontier, i):
        table = {}
        self.terminal = (self.exhaustive and self.options.fold_final and
                         i == len(self.matcher.groups) - 1)
        if self.probe:
            return self.lifted(table, frontier, i)
        batch = max(self.options.max_states, 2 * self.options.beam)
        for parent in frontier:
            drift = parent.trace.end - i
            slack = self.options.jitter if i > getattr(self.options, "lead", 0) and self.matcher.groups[i] else 0
            if slack and drift > -slack:
                self.insert(table, parent, i, parent.pad, 0, parent.video, parent.chain)
            previous = chain = None
            choices = self.schedule[i] if self.schedule else self.options.pads
            for pad, video, state in self.trials(parent.state, choices, slack):
                # Sibling inputs can give exactly the same picture. Reuse
                # its digest only with the same parent and immutable bytes.
                if video is not previous or not isinstance(video, bytes):
                    chain = None
                previous = video
                chain = self.insert(table, parent, i, pad, 1, video, chain, state)
                if slack and drift < slack:
                    if chain is None:
                        chain = extend(parent.chain, video)
                    video = self.machine.play(pad)
                    self.insert(table, parent, i, pad, 2, video, extend(chain, video))
                if self.exhaustive and len(table) > self.options.max_states:
                    self.stats["peak_states"] = len(table)
                    self.failure = "state_limit"
                    return []
                if not self.exhaustive and len(table) >= batch:
                    # A joint alphabet can contain 65,536 actions. Rank a
                    # batch now rather than retain every child's savestate.
                    self.stats["batch_prunes"] += 1
                    self.stats["peak_states"] = max(self.stats["peak_states"], len(table))
                    survivors = self.prune(list(table.values()), i)
                    table.clear()
                    for child in survivors:
                        merge(table, child)
        return list(table.values())

    def prune(self, frontier, i):
        width = self.options.beam
        if self.exhaustive or len(frontier) <= width:
            return frontier
        end = min(i + 1 + self.options.lookahead, len(self.matcher.groups))
        self.stats["pruned"] += len(frontier) - width
        if i + 1 == end:
            return sorted(frontier, key=Node.rank)[:width]
        # Forecasts only add loss. Visit the lowest bounds first, skipping
        # trials that cannot make the beam even with a perfect future. Break
        # ties by expansion order, as in a stable sort on the complete ranks.
        finalists = []
        for ordinal, node in sorted(enumerate(frontier), key=lambda pair: pair[1].rank()):
            if len(finalists) == width and (node.rank(), ordinal) >= finalists[-1][:2]:
                break
            self.machine.restore(node.state)
            for step in range(i + 1, end):
                forced = self.schedule and len(self.schedule[step]) == 1
                video = self.machine.play(self.schedule[step][0] if forced else node.pad)
                self.stats["forecast_steps"] += 1
                node.forecast += self.matcher.compare(step, video) / (2 ** (step - i))
                if len(finalists) == width and (node.rank(), ordinal) >= finalists[-1][:2]:
                    break
            insort(finalists, (node.rank(), ordinal, node))
            if len(finalists) > width:
                finalists.pop()
            node.forecast = 0
        return [node for _, _, node in finalists]

    def run(self):
        directions = Directions() if self.exhaustive else None
        frontier = [Node(self.machine.save(), Trace(0), directions=directions)]
        total = len(self.matcher.groups)
        for i in range(total):
            children = self.expand(frontier, i)
            if not children:
                self.failure = self.failure or "no_match"
                self.stats["stopped_at_step"] = i
                self.stats["video_frames"] = [n + self.options.skip for n in self.matcher.groups[i]]
                return []
            self.stats["peak_states"] = max(self.stats["peak_states"], len(children))
            frontier = self.prune(children, i)
            if self.options.progress and (i + 1) % self.options.progress == 0:
                print(f"sentar {i + 1}/{total} steps, {len(frontier)} states, "
                      f"{self.stats['trials']} trials", file=sys.stderr, flush=True)
        return sorted(frontier, key=Node.rank)


@dataclass
class Solution:
    pads: list
    alignment: list
    possible: list
    histories: int
    state: bytes
    chain: bytes
    loss: int
    slips: int
    scope: str
    directions: Optional[Directions]
    raw_possible: Optional[list] = None
    flips: Optional[list] = None

    @classmethod
    def extract(cls, frontier, exhaustive):
        winner = frontier[0]
        pads, alignment = witness(winner)
        directions = winner.directions
        if exhaustive:
            for node in frontier[1:]:
                directions = directions.union(node.directions)
            tails = frontier
        else:
            tails = [n for n in frontier if (n.loss, n.slips, n.trace.end) ==
                     (winner.loss, winner.slips, winner.trace.end)]
        possible, ways = support(tails, winner.trace.end)
        return cls(pads, alignment, possible, ways, winner.state, winner.chain, winner.loss,
                   winner.slips, "all_matches" if exhaustive else "retained_ties", directions)
