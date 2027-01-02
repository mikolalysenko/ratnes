"""Compare prices with all assignments on small cyclic graphs and with liftcheck."""
import copy
import io
import itertools
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

from tests import test_lift_gate as gate
from tests.compact_book import compact
from tools.liftcheck import gateprices as search, pricegraph

A, B, C = [gate.name(i) for i in range(3)]
SCRIPT = Path(search.__file__)


class PriceTests(unittest.TestCase):
    def test_rounding(self):
        for d in range(1, 10):
            for price in range(-12, 45):
                exact = search.effective(price, d)
                self.assertLessEqual(exact, price)
                for h in range(50):
                    self.assertEqual(d * h < exact, d * h < price)
                for offer in range(-5, 28):
                    self.assertEqual(exact <= offer, price <= search.available(offer, d))

    def test_all_small_assignments(self):
        randomizer = random.Random(79)
        for _ in range(100):
            graph = search.Prices()
            rows = [A, B, C]
            arcs = {}
            for i in rows:
                arcs[i] = [(randomizer.choice([*rows, 3, 5]), randomizer.randrange(4))
                           for _ in range(randomizer.randrange(6))]
                graph.row(i, randomizer.randrange(-2, 6), randomizer.randrange(1, 6), arcs[i])
            fixed = {x: randomizer.randrange(3) for x in graph.back if x < A}
            limit = 5
            requests = {i: randomizer.randrange(6) for i in rows}
            best, least = {}, {}
            feasible = False
            for amounts in itertools.product(range(limit + 1), repeat=3):
                extra = dict(zip(rows, amounts))
                required = {i: 0 for i in fixed}
                for i in rows:
                    u, d = graph.units[i], graph.step[i]
                    after = u + extra[i]
                    due = after if after <= 0 else ((after - 1) // d) * d + 1
                    for dest, slack in arcs[i]:
                        if dest < A:
                            required[dest] = max(required[dest], due - u - slack)
                        elif due > u + slack + extra[dest]:
                            break
                    else:
                        continue
                    break
                else:
                    if all(fixed[x] >= y for x, y in required.items()):
                        for i, x in extra.items():
                            best[i] = max(best.get(i, 0), x)
                    if all(extra[x] >= y for x, y in requests.items()):
                        feasible = True
                        for i, x in {**extra, **required}.items():
                            least[i] = min(least.get(i, limit), x)
            self.assertTrue(feasible)
            solution = graph.solve(limit, fixed)
            self.assertEqual(best, solution.extra)
            self.assertEqual({k: v for k, v in least.items() if v}, graph.demands(requests))
            for i in rows:
                self.assertLessEqual(len(list(solution.path(i))), len(rows))

    def test_tight_cycles_with_rounding(self):
        # The ceilings are 3*floor(x/3) and 2*floor(x/2). The largest
        # feasible common increase is the cap rounded down to six.
        graph = search.Prices()
        graph.row(A, 3, 3, [(B, -2)])
        graph.row(B, 2, 2, [(A, -1)])
        for limit in range(25):
            best = limit - limit % 6
            solution = graph.solve(limit)
            self.assertEqual(solution.extra, {A: best, B: best})
            self.assertLessEqual(len(list(solution.path(A))), 2)
            need = limit + (-limit) % 6
            self.assertEqual(graph.demands({A: limit}), {A: need, B: need} if need else {})
        buffer = io.BytesIO()
        search.save(graph, buffer)
        self.assertEqual(search.load(io.BytesIO(buffer.getvalue())).solve(11), graph.solve(11))
        with self.assertRaises(ValueError):
            graph.row(C, 6, 3, [(A, -3)])

    def test_all_rounded_assignments(self):
        rng = random.Random(127)
        for _ in range(100):
            graph = search.Prices()
            rows = [A, B, C]
            choices = {}
            for i in rows:
                u = rng.randrange(-2, 12)
                d = rng.choice((1, 2, 3, 6))
                minimum = search.effective(u, d) - u
                choices[i] = [(rng.choice(rows + [5]), rng.randrange(minimum, 3))
                              for _ in range(rng.randrange(5))]
                graph.row(i, u, d, choices[i])
            request = {i: rng.randrange(7) for i in rows}
            best = {i: 0 for i in rows}
            least = {i: 6 for i in rows + [5]}
            cap = rng.randrange(7)
            gain = rng.randrange(7)
            for values in itertools.product(range(7), repeat=3):
                extra = dict(zip(rows, values))
                required = 0
                for i in rows:
                    u, d = graph.units[i], graph.step[i]
                    price = u + extra[i]
                    due = (1 + (price - 1) // d * d if price > 0 else price) - u
                    for j, s in choices[i]:
                        if j == 5:
                            required = max(required, due - s)
                        elif due > s + extra[j]:
                            break
                    else:
                        continue
                    break
                else:
                    if max(values) <= cap and required <= gain:
                        for i in rows:
                            best[i] = max(best[i], extra[i])
                    if all(extra[i] >= request[i] for i in rows):
                        for i in rows:
                            least[i] = min(least[i], extra[i])
                        least[5] = min(least[5], required)
            self.assertEqual(graph.solve(cap, {5: gain} if 5 in graph.back else {}).extra, best)
            self.assertEqual(graph.demands(request), {i: x for i, x in least.items() if x})

    def test_original_index(self):
        data = (search.HEADER.pack(b"RGP1", 1, 1) + search.ROW.pack(A, 6, 3, 1)
                + search.EDGE.pack(0, 1, 0))
        graph = search.load(io.BytesIO(data))
        self.assertEqual(graph.solve(10).extra[A], 3)
        self.assertEqual(graph.demands({A: 4}), {A: 4, 0: 3})

    def test_bottleneck_and_duplicate_exits(self):
        graph = search.Prices()
        graph.row(A, 5, 3, [(B, 8), (B, 1), (B, 1)])
        graph.row(B, 2, 1, [(5, 2), (A, 0)])
        self.assertEqual(graph.exits, 5)
        self.assertEqual(graph.back[B], [(A, 1, 1)])
        result = graph.solve(20)
        self.assertEqual(result.extra, {A: 4, B: 2})
        self.assertEqual(list(result.path(A)), [(A, 1, 1, 4, B), (B, 0, 2, 2, 5)])
        self.assertEqual(graph.demands({A: 4}), {A: 4, B: 1})
        self.assertEqual(graph.demands({A: 5}), {A: 5, B: 4, 5: 2})
        self.assertEqual(graph.solve(20, {5: 2}).extra[A], 7)
        graph.row(C, 9, 1, [(B, 0)])
        self.assertEqual(graph.demands({C: 5})[5], 3)

    def test_unserved_or_infeasible(self):
        g = search.Prices()
        with self.assertRaises(ValueError):
            g.row(A, 2, 1, [(4, 0), (5, -1)])
        self.assertEqual(g.exits, 0)
        g.row(A, 2, 1, [(B, 0)])
        with self.assertRaises(ValueError):
            g.solve(100)
        with self.assertRaises(ValueError):
            g.demands({A: 5})
        with self.assertRaises(ValueError):
            g.row(A, 2, 1, [])
        g.row(B, 5, 3, [(A, 0)])
        self.assertEqual(g.solve(100).extra, {A: 100, B: 100})
        self.assertEqual(g.demands({A: 7}), {A: 7, B: 7})
        for invalid in ({A: 0}, {0: 2}):
            with self.assertRaises(ValueError):
                g.solve(100, invalid)

    def test_index(self):
        g = search.Prices()
        g.row(A, 8, 1, [(B, 2), (B, 1)])
        g.row(B, 1, 4, [(C, 0), (0, 1)])
        g.row(C, -1, 1, [(A, 0)])
        f = io.BytesIO()
        search.save(g, f)
        data = f.getvalue()
        restored = search.load(io.BytesIO(data))
        self.assertEqual(restored.exits, 5)
        self.assertEqual(restored.solve(50), g.solve(50))
        self.assertEqual(restored.demands({A: 5}), g.demands({A: 5}))
        for bad in [b"oops" + data[4:], data[:-1], data + b"?"]:
            with self.assertRaises(ValueError):
                search.load(io.BytesIO(bad))


class PriceBookTests(gate.ThreeBooks):
    def setUp(self):
        super().setUp()
        self.table = gate.table(gate.member(1, 3), gate.goal_member())
        self.bounds = pricegraph.members(self.table)
        self.assertEqual(self.bounds, [0, 3, 0])

    def prepare(self):
        # Claims 10, 7 and 4, in units of 1/3 frame. Each can grow by 2.
        gate.ChainTests.scaled(self, 3)
        for g in self.gates:
            g.claim -= 2
        self.books[2].sides[0].contracts[0].exits[0].g -= 2

    def test_layouts(self):
        self.prepare()
        gates = pricegraph.Gates(gate.pack_gates(self.gates))
        self.assertEqual(gates.units, {A: 10, B: 7, C: 4})
        for summed in (True, False):
            if not summed:
                for book in self.books:
                    book.weights = book.sums = None
            for transform in (bytes, compact):
                g = search.Prices()
                for b in reversed(self.books):
                    pricegraph.add_book(g, gates, self.bounds, transform(gate.pack_joint(b)))
                self.assertEqual(g.solve(9).extra, {A: 2, B: 2, C: 2})
                self.assertEqual(g.demands({A: 3})[gate.END], 3)
                self.assertEqual(gates.change({A: 0, B: 0, C: 0}), gates.data)

    def test_reuse_exit_prices(self):
        self.prepare()
        book = self.books[0]
        first = book.sides[0].contracts[0].exits[0]
        exits = [copy.deepcopy(first) for _ in range(5)]
        for price, row in zip((700, 0, 1, 0xffff, 44), exits):
            row.g = price
        book.sides[0].contracts[0].exits = exits
        # Bond A cancels every price term. Bond C needs the first two exits
        # and the second is relative to the first. Reuse the final three.
        book.bonds = [(A, [0], [B] * 5), (C, [0], [B, C, B, B, B])]
        packed = compact(gate.pack_joint(book))
        gates = pricegraph.Gates(gate.pack_gates(self.gates))
        gates.gates[1].terms = pricegraph.header(pricegraph.bookstats.Reader(packed))[0]
        gates.gates[2].terms = ((17, tuple(range(256))),)

        def read(tables):
            return list(pricegraph.header(pricegraph.bookstats.Reader(packed), tables)[2])
        full = read(None)
        quick = read(gates)
        self.assertEqual(len(full), 2)
        for original, fast in zip(full, quick):
            self.assertEqual(original[:3], fast[:3])
            self.assertEqual(original[3][:2], fast[3][:2])
            self.assertEqual([r.price for r in original[3]], [r.price for r in fast[3]])
            self.assertTrue(all(isinstance(x, pricegraph.Price) for x in fast[3][2:]))

    def test_previously_rounded_gate(self):
        # Already admitted by the whole-frame rule in the gate checker.
        gate.ChainTests.scaled(self, 3)
        self.gates[2].claim -= 2
        gates = pricegraph.Gates(gate.pack_gates(self.gates))
        graph = search.Prices()
        for b in self.books:
            pricegraph.add_book(graph, gates, self.bounds, compact(gate.pack_joint(b)))
        self.assertEqual(graph.solve(10).extra, {A: 0, B: 0, C: 2})
        self.gates[2].claim -= 1
        with self.assertRaises(ValueError):
            pricegraph.add_book(search.Prices(), pricegraph.Gates(gate.pack_gates(self.gates)),
                                self.bounds, compact(gate.pack_joint(self.books[1])))

    def test_projected_edits(self):
        # Patch the full list and a sparse projection independently. Mix
        # unsorted and repeated cells with both long number encodings.
        fold = pricegraph.fold
        reader = pricegraph.bookstats.Reader
        rng = random.Random(8017)
        cells = {0, 3, 2048}
        items = [(3, 7), (8, 11), (3, 9)]
        subset = pricegraph.project_sets(items, cells)
        for _ in range(600):
            count = rng.randrange(1, 15)
            data = bytearray(fold.number(count))
            pos = 0
            for _ in range(count):
                at = rng.randint(pos, len(items))
                kind = rng.randrange(3) if at < len(items) else 2
                data.extend(fold.number(4 * (at - pos) + kind))
                if kind == 2:
                    data.extend(fold.number(rng.choice((0, 2, 2, 3, 7, 2048))))
                if kind != 1:
                    data.extend(fold.number(rng.randrange(100000)))
                pos = at + int(kind != 2)
            items = fold.patch(reader(data), items, 1)
            r = reader(data)
            subset = pricegraph.patch_sets(r, subset, cells)
            self.assertEqual(r.pos, len(data))
            self.assertEqual(subset, pricegraph.project_sets(items, cells))
        for invalid in (b"\x01\x03", b"\x01\x01", b"\x01\x06\0\0", b"\x01\x02"):
            with self.assertRaises(ValueError):
                pricegraph.patch_sets(reader(invalid), (0, []), cells)

    def test_projected_domains(self):
        self.prepare()
        book = self.books[0]
        contract = book.sides[0].contracts[0]
        exits = [copy.deepcopy(contract.exits[0]) for _ in range(3)]
        for row, g in zip(exits, (400, 1, 6)):
            row.g = g
        contract.exits = exits
        book.bonds = [(A, [0], [B, B, B])]
        gates = pricegraph.Gates(gate.pack_gates(self.gates))
        data = compact(gate.pack_joint(book))
        read = pricegraph.bookstats.Reader
        terms, _, raw = pricegraph.header(read(data))
        _, _, slim = pricegraph.header(read(data), gates, project=True)
        cells = {c for c, _ in terms}
        before, after = list(raw), list(slim)
        self.assertEqual(len(before), len(after))
        for original, fast in zip(before, after):
            self.assertEqual(original[:3], fast[:3])
            for r, q in zip(original[3], fast[3]):
                self.assertEqual((r.state, r.ram, r.price), (q.state, q.ram, q.price))
                self.assertEqual([x for x in r.sets if x[0] in cells], q.sets)

    def test_differences(self):
        # Two opposite tables of the same cell add to a constant.
        terms = [(1, tuple(range(256))), (1, tuple(reversed(range(256))))]
        ((c, score),) = pricegraph.differences((), terms)
        self.assertEqual(c, 1)
        self.assertEqual(score(1 | 1 << 255), 255)
        self.assertEqual(pricegraph.differences(terms, list(reversed(terms))), ())

    def test_reprice_cached_books(self):
        self.prepare()
        raw = gate.pack_gates(self.gates)
        sources = [compact(gate.pack_joint(b)) for b in self.books]

        with tempfile.TemporaryDirectory() as folder:
            def pair(data, bounds):
                gates = pricegraph.Gates(data)
                saved = pricegraph.pricecache.Books(folder, gates, bounds)
                warm, direct = search.Prices(), search.Prices()
                for source in sources:
                    saved.add(warm, source, pricegraph.add_book)
                    pricegraph.add_book(direct, gates, bounds, source)
                self.assertEqual(saved.hits + saved.misses, len(sources))
                a, b = io.BytesIO(), io.BytesIO()
                search.save(warm, a)
                search.save(direct, b)
                self.assertEqual(a.getvalue(), b.getvalue())
                return saved.hits, warm.solve(9).extra[A]

            self.assertEqual(pair(raw, self.bounds), (0, 2))
            updated = pricegraph.Gates(raw).change({A: 2, B: 2, C: 2})
            self.assertEqual(pair(updated, self.bounds), (3, 0))
            # A higher fixed member contributes its step times the difference.
            higher = list(self.bounds)
            higher[gate.END] += 1
            self.assertEqual(pair(updated, higher), (3, 3))
            # Change the charges independently of the advertised claims.
            for g in self.gates:
                g.rows[0].g += 1
            self.assertEqual(pair(gate.pack_gates(self.gates), self.bounds), (3, 3))
            # Endpoints of the changed gate must miss. A remains reusable.
            self.gates[2].rows[0].caps = []
            self.assertEqual(pair(gate.pack_gates(self.gates), self.bounds), (1, 3))

    def test_cache_damage_and_price_refusal(self):
        self.prepare()
        data = [gate.pack_joint(b) for b in self.books]
        raw = gate.pack_gates(self.gates)
        gates = pricegraph.Gates(raw)
        with tempfile.TemporaryDirectory() as folder:
            saved = pricegraph.pricecache.Books(folder, gates, self.bounds)
            saved.add(search.Prices(), data[0], pricegraph.add_book)
            path, = Path(folder).glob("*.rbc")
            for bad in [b"", path.read_bytes()[:-1], b"?" + path.read_bytes()[1:]]:
                path.write_bytes(bad)
                saved.add(search.Prices(), data[0], pricegraph.add_book)
            self.assertEqual((saved.hits, saved.misses), (0, 4))
            with self.assertRaises(ValueError):
                saved.add(search.Prices(), data[0][:-1], pricegraph.add_book)
            saved.add(search.Prices(), data[0], pricegraph.add_book)
            self.assertEqual(saved.hits, 1)
            price = gates.change({A: 3, B: 0, C: 0})
            updated = pricegraph.pricecache.Books(folder, pricegraph.Gates(price), self.bounds)
            with self.assertRaisesRegex(ValueError, "infeasible price"):
                updated.add(search.Prices(), data[0], self.fail)

    def test_bad_files(self):
        raw = gate.pack_gates(self.gates)
        for bad in (b"", raw + b"?", raw[:-1]):
            with self.assertRaises(ValueError):
                pricegraph.Gates(bad)
        gates = pricegraph.Gates(raw)
        for data in (gate.pack_joint(self.books[0]), compact(gate.pack_joint(self.books[0]))):
            for bad in (data[:-1], data + b"?", b"bad!" + data[4:]):
                with self.assertRaises(ValueError):
                    pricegraph.add_book(search.Prices(), gates, self.bounds, bad)
        for bad in ({}, {A: 2, B: 1, C: -1}, {A: 1 << 48, B: 0, C: 0}):
            with self.assertRaises(ValueError):
                gates.change(bad)

    def test_replay_candidate(self):
        self.prepare()
        books = [compact(gate.pack_joint(b)) for b in self.books]
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "g").write_bytes(gate.pack_gates(self.gates))
            (root / "t").write_bytes(self.table)
            for i, book in enumerate(books):
                (root / str(i)).write_bytes(book)

            def cli(*args, ok=True):
                cmd = [sys.executable, "-B", str(SCRIPT), "--limit", "12", "--request", "0:0=3", *args]
                p = subprocess.run(cmd, cwd=root, capture_output=True, text=True)
                self.assertEqual(p.returncode, 0 if ok else 2, p.stderr)
                if ok:
                    return json.loads(p.stdout)

            files = ["--members", "t", "--gates", "g", "2", "0", "1"]
            fresh = cli(*files, "--write-gates", "new", "--save", "index")
            self.assertEqual(fresh["requests"]["0:0"]["available"], 2)
            for hits in (0, 3):
                cached = cli(*files, "--cache", "cache")
                self.assertEqual(cached.pop("cache"), {"hits": hits, "misses": 3 - hits})
                self.assertEqual(cached, fresh)
            cli("--index", "index", "--cache", "cache", ok=False)
            self.assertEqual(cli("--index", "index"), fresh)
            self.assertEqual(cli("--index", "index", "--gain", "2=3")["requests"]["0:0"]["available"], 5)
            cli("--index", "index", "--write-gates", "fake", ok=False)
            cli(*files, "--gain", "2=3", "--write-gates", "fake", ok=False)
            cli(*files[:-1], ok=False)
            cli(*files, "2", ok=False)
            cli(*files, "--write-gates", "g", ok=False)
            self.assertFalse((root / "fake").exists())
            candidate = (root / "new").read_bytes()
        self.accepts(self.run_gates(candidate, books))
        gates = pricegraph.Gates(candidate)
        high = gates.change({A: 1, B: 0, C: 0})
        self.rejects(self.run_gates(bytes(high), books), f"gate=0 row=0 exit=0: {gate.PRICE} [b0]")
