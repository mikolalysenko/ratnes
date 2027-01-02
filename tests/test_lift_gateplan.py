"""Cross-check credit planning against every purchase and row price on small graphs."""
import itertools
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

from tools.liftcheck import gateplan as plan, gateprices as gp


A, B, C = (gp.GATE + (k << 16) for k in range(3))


def purchase(name, cost, *rules):
    return {"name": name, "cost": cost, "credits": list(map(list, rules))}


def brute(graph, requests, edits, limit, gains):
    # No wildcard selectors in the generated instances.
    possible = {}
    nodes = list(graph.units)
    prices = [range(requests.get(u, 0), limit + 1) for u in nodes]
    for active in itertools.product((False, True), repeat=len(edits)):
        paid = 0
        credits = {}
        names = []
        for edit, take in zip(edits, active):
            if take:
                names.append(edit.name)
                paid += edit.cost
                for u, v, amount in edit.credits:
                    credits[u, v] = credits.get((u, v), 0) + amount
        for trial in itertools.product(*prices):
            inc = dict(zip(nodes, trial))
            inc.update(gains)
            if all(gp.effective(graph.units[u] + inc[u], graph.step[u]) <=
                   graph.units[u] + spare + inc.get(v, 0) + credits.get((u, v), 0)
                   for v, entries in graph.back.items() for u, spare, _ in entries):
                possible[tuple(names)] = paid
                break
    return possible


class CreditPlan(unittest.TestCase):
    def test_all_assignments_and_edit_subsets(self):
        rng = random.Random(601)
        for case in range(240):
            graph = gp.Prices()
            nodes = [A, B, C]
            edges = set()
            for u in nodes:
                units = rng.randint(-2, 7)
                step = rng.randint(1, 4)
                minimum = gp.effective(units, step) - units
                offers = []
                for _ in range(rng.randint(1, 4)):
                    v = rng.choice(nodes + [1, 2])
                    offers.append((v, minimum + rng.randint(0, 3)))
                    edges.add((u, v))
                graph.row(u, units, step, offers)
            edits = []
            for n in range(rng.randint(1, 5)):
                chosen = rng.sample(sorted(edges), rng.randint(1, min(len(edges), 4)))
                rules = tuple((u, v, rng.randint(1, 4)) for u, v in chosen)
                edits.append(plan.Edit(str(n), rng.randint(1, 6), rules))
            gains = {i: rng.randrange(3) for i in (1, 2) if i in graph.back}
            requests = {A: rng.randrange(4), B: rng.randrange(4)}
            oracle = brute(graph, requests, edits, 3, gains)
            answer = plan.plan(graph, requests, edits, 3, gains)
            with self.subTest(case=case):
                self.assertEqual(answer["feasible"], bool(oracle))
                if oracle:
                    self.assertEqual(answer["cost"], min(oracle.values()))
                    self.assertEqual(oracle[tuple(answer["edits"])], answer["cost"])

    def test_shared_edit_or_separate_credits(self):
        graph = gp.Prices()
        for x in [A, A + 1]:
            graph.row(x, 1, 1, [(B, 1), (B, 0), (C, 0)])
        graph.row(B, 1, 1, [(1, 0)])
        graph.row(C, 1, 1, [(2, 0)])
        menu = [purchase("both", 5, ("0:*", "1:*", 2), ("0:*", "2:*", 2)),
                purchase("exit1", 3, ("1:0", "m:1", 3)),
                purchase("exit2", 3, ("2:0", "m:2", 3))]
        edits = plan.parse(menu)
        ans = plan.plan(graph, {A: 2, A + 1: 2}, edits, 4)
        self.assertEqual(ans["edits"], ["both"])
        self.assertEqual(ans["cost"], 5)
        self.assertGreaterEqual(ans["cores"], 2)
        ans = plan.plan(graph, {A: 3}, edits, 4)
        self.assertEqual(ans["edits"], ["exit1", "exit2"])
        # The request at B is covered by the fixed gain.
        ans = plan.plan(graph, {A: 3}, edits, 4, {1: 3})
        self.assertEqual(ans["edits"], ["exit2"])
        with self.assertRaisesRegex(ValueError, "budget exhausted"):
            plan.plan(graph, {A: 2}, edits, 4, budget=1)

    def test_repeated_walk_through_signed_cycle(self):
        graph = gp.Prices()
        graph.row(A, 2, 2, [(B, -1)])
        graph.row(B, 3, 3, [(A, -2)])
        # With cap 5 there is no positive common multiple of two and three.
        edits = plan.parse([purchase("cut", 4, ("1:0", "0:0", 1))])
        ans = plan.plan(graph, {A: 1}, edits, 5)
        self.assertEqual(ans["edits"], ["cut"])
        self.assertEqual(plan.plan(graph, {A: 1}, edits, 6)["edits"], [])
        self.assertFalse(plan.plan(graph, {A: 1}, [], 5)["feasible"])
        self.assertFalse(plan.plan(graph, {A: 2}, edits, 1)["feasible"])

    def test_credits_add_once_per_selected_edit(self):
        graph = gp.Prices()
        graph.row(A, 4, 1, [(9, 0)])
        edits = plan.parse([purchase(k, 2, ("0:0", "m:9", v))
                            for k, v in [("a", 2), ("b", 3)]])
        self.assertEqual(plan.plan(graph, {A: 5}, edits, 8)["edits"], ["a", "b"])
        self.assertFalse(plan.plan(graph, {A: 6}, edits, 8)["feasible"])
        self.assertEqual(plan.plan(graph, {A: 0}, [], 0)["cost"], 0)

    def test_bad_selectors_and_prices(self):
        graph = gp.Prices()
        graph.row(A, 2, 1, [(1, 0)])
        rule = ("0:0", "m:1", 1)
        valid = purchase("ok", 1, rule)
        for data in [
            {}, [valid, valid], [purchase("empty", 1)], [purchase("", 2, rule)],
            [purchase("special", True, rule)], [purchase("cost", 0, rule)],
            [purchase("bad", 1, ("m:2", "m:1", 1))],
            [purchase("bad", 1, ("0:*", "m:-1", 1))],
            [purchase("bad", 1, ("0:0", "m:1", 0))],
            [purchase("bad", 1, ("0:0", "m:2", 1))],
            [purchase("bad", 1, rule, ("0:*", "m:1", 1))],
        ]:
            with self.subTest(data=data), self.assertRaises(ValueError):
                plan.plan(graph, {A: 1}, plan.parse(data), 2)
        for requests in [{A: -1}, {B: 1}, {}]:
            with self.assertRaises(ValueError):
                plan.plan(graph, requests, [], 2)

    def test_index_command(self):
        graph = gp.Prices()
        graph.row(A, 2, 2, [(B, -1)])
        graph.row(B, 5, 1, [(3, 0)])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            index = root / "route.rgp"
            with index.open("wb") as f:
                gp.save(graph, f)
            menu = root / "menu.json"
            menu.write_text(json.dumps([purchase("tail", 8, ("1:*", "m:3", 2))]))
            command = [sys.executable, "-B", plan.__file__, "--index", str(index),
                       "--menu", str(menu), "--limit", "3", "--request", "0:0=1"]
            result = json.loads(subprocess.check_output(command))
            self.assertEqual(result["edits"], ["tail"])
            with self.assertRaisesRegex(ValueError, "no transfer"):
                plan.plan(graph, {A: 1}, plan.parse([purchase("x", 2, ("1:*", "0:*", 1))]), 3)


if __name__ == "__main__":
    unittest.main()
