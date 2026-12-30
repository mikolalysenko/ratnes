"""Ways to follow all paths of a machine of lift.py. None of them drops a path: each ends at a place that the
caller names, or the whole search is `Rejected`.

    paths     every way from some states to `stops`, one by one
    sweep     the same with ways that meet at `joins` made one state, which covers them all
    cheapest  the least cost at which each state can be reached: for bounds in frames
    settle    a set of states that is closed under a step: for loops that may turn any number of times
    through   the one way through a loop whose branches only skip an instruction, as one that reads a controller
    apart     the same work for each of several starts, in processes of their own

Joins and groups only decide how much is known and how long it takes, never whether the result is right.
"""
import heapq
import multiprocessing
import os

from tools.kit import sets
from tools.kit.lift import Rejected, Unknown, marked, require

BUDGET = 1 << 22        # instructions between two stops


def split(m, what):
    """One state for each value that a register ("a", "x", "y") or a cell of RAM can have in this one."""
    for v in sets.bits(getattr(m, what) if isinstance(what, str) else m.ram[m.cell(what)]):
        t = m.copy()
        if isinstance(what, str):
            setattr(t, what, 1 << v)
        else:
            t.ram[t.cell(what)] = 1 << v
        yield t


def _go(m, stops, todo, splits):
    """Follows one state to a stop, putting the other sides of branches on the list. None: it was split up."""
    while True:
        try:
            other = m.run(stops, BUDGET)
        except Unknown as e:
            if e.before is None or sets.count(e.value) > splits:
                raise
            todo += split(e.before, e.what)
            return None
        if other is None:
            return m
        todo.append(other)
        if marked(stops, m.pc):
            return m


def paths(states, stops, splits=0, most=1 << 20):
    """The end of every way from the states to `stops`. With `splits`, a value that must be known and has at most
    that many possibilities makes as many states, instead of an error. A state that is at a stop goes on from it."""
    todo, fresh = [], list(states)
    for m in fresh:
        m.careful = splits > 0
    while todo or fresh:
        if fresh:
            m = fresh.pop()
        else:
            m = todo.pop()
            if marked(stops, m.pc):     # the other side of a branch that led straight to one
                yield m
                continue
        most -= 1
        require(most > 0, "too many ways")
        m = _go(m, stops, todo, splits)
        if m is not None:
            yield m


def sweep(states, stops, joins=(), group=None, splits=0, most=1 << 20, tidy=None):
    """Like `paths`, but at each address of `joins`, and at the stops, states of the same group become one.

    The joins are in the order in which the program comes to them, and a way that goes back from one to an
    earlier one is an error: that would be a loop, for `settle`. `group` gives what must agree beside `Machine.group`.
    `tidy(m)` is called for each state at a stop before it is joined, to forget or check what matters there."""
    from tools.kit.lift import mark
    rank = {pc: i for i, pc in enumerate(joins)}
    halt = bytes(a | b for a, b in zip(stops, mark(joins)))
    waiting, ends = [{} for _ in joins], {}

    def put(rows, m):
        key = m.group(), group(m) if group else None
        if key in rows:
            rows[key].join(m)
        else:
            rows[key] = m

    batch = list(states)
    for at in range(-1, len(joins)):
        if at >= 0:
            batch = list(waiting[at].values())
            waiting[at].clear()
        for m in paths(batch, halt, splits, most):
            if marked(stops, m.pc):
                if tidy:
                    tidy(m)
                put(ends, m)
            else:
                require(rank[m.pc] > at, "a way back across a join, to $%04X" % m.pc)
                put(waiting[rank[m.pc]], m)
    return list(ends.values())


def through(m, stops):
    """Follows m to one of the stops. Where a branch only skips the next instruction, both sides are one state again
    behind it, so a loop over eight buttons doesn't make 256 ways. Any other branch that can go both ways is an error."""
    while True:
        other = m.run(stops, BUDGET)
        if other is None:
            return m
        at = m.at
        require(other.instruction() is None and other.pc == m.pc, "a branch at $%04X that does more than skip an instruction" % at)
        m.join(other)
        if marked(stops, m.pc):
            return m


def cheapest(states, step, bound, done=None):
    """The least cost of every state that can be reached for less than `bound`: {key: cost}, and the least cost of
    one that is `done`, or None. `step(m)` yields (cost of the way there, state) for each way on; costs are never
    negative. `step` gets a copy, which it may use up. `states` are such pairs too. A state that comes back at a higher cost is covered already."""
    heap, known, tie = [], {}, 0
    def put(cost, m):
        nonlocal tie
        key = m.key()
        if cost < bound and known.get(key, bound) > cost:
            known[key] = cost
            tie += 1
            heapq.heappush(heap, (cost, tie, key, m))
    for cost, m in states:
        put(cost, m)
    while heap:
        cost, _, key, m = heapq.heappop(heap)
        if known[key] < cost:
            continue
        if done and done(m):
            return known, cost
        for more, t in step(m.copy()):
            require(more >= 0, "a step with a negative cost")
            put(cost + more, t)
    return known, None


def settle(states, step, group=None, turns=1000):
    """States that cover the given ones and everything that `step(m)` makes of them, however often: an invariant.
    States of one group are joined, so there is an end; it is found when a step adds nothing."""
    rows, todo = {}, list(states)
    while todo:
        turns -= 1
        require(turns > 0, "the loop doesn't settle")
        m = todo.pop()
        key = m.group(), group(m) if group else None
        was = rows.get(key)
        if was is not None:
            if was.covers(m):
                continue
            was.join(m)
            m = was
        else:
            rows[key] = m
        todo += step(m.copy())
    return list(rows.values())


_work = None        # for the processes that `apart` starts: they are copies of this one


def _one(i):
    work, items = _work
    try:
        return True, work(items[i])
    except Rejected as e:
        return False, str(e)


def apart(work, items, jobs=None):
    """[work(item) for each item], some at a time, each in a copy of this process. The items can be machines, which stay
    as they are here; what `work` gives back has to be plain data. If one is `Rejected`, so is the whole. By
    default there are at most 4 at a time, and no more than half of the processors; KIT_JOBS is another number."""
    global _work
    items = list(items)
    jobs = min(len(items), jobs or int(os.environ.get("KIT_JOBS", 0)) or max(1, min(4, (os.cpu_count() or 1) // 2)))
    if jobs <= 1:
        return [work(item) for item in items]
    out, _work = [], (work, items)
    try:
        with multiprocessing.get_context("fork").Pool(jobs) as pool:
            for fine, got in pool.imap(_one, range(len(items))):
                require(fine, got)
                out.append(got)
    finally:
        _work = None
    return out
