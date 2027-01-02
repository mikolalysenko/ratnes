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
import sys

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
        """One limiting chain, in the forward direction."""
        while label in self.parent:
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

    def row(self, label, units, step, offers):
        """offers yields (destination, spare units) in exit order."""
        if label < GATE or label in self.units or step < 1:
            raise ValueError("invalid or repeated gate row %d" % label)
        least = {}
        for way, (other, spare) in enumerate(offers):
            if other < 0 or spare < 0:
                raise ValueError("need a feasible unrounded price at row %d exit %d" % (label, way))
            if other not in least or spare < least[other][0]:
                least[other] = spare, way
            self.exits += 1
        self.units[label] = units
        self.step[label] = step
        for other, (spare, way) in least.items():
            self.back[other].append((label, spare, way))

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
        # Label setting is possible even though edge lengths depend on the
        # arriving price. Each relaxation is monotone and cannot go back in
        # time, since the original slack and the rounding gain are nonnegative.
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

    def demands(self, requests):
        """Least increases forced by a set of requests, including at members.

        Visit only the rows with unpaid obligations. If an increase gets
        absorbed by the local slack or the integer step it stops here.
        """
        if any(i not in self.units or v < 0 for i, v in requests.items()):
            raise ValueError("expected nonnegative requests at known rows")
        front = defaultdict(list)
        for other, edges in self.back.items():
            if other >= GATE and other not in self.units:
                raise ValueError("unserved gate row %d" % other)
            for i, spare, way in edges:
                front[i].append((other, spare, way))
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
