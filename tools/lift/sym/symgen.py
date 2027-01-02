#!/usr/bin/env python3
"""Symbolic certificate generator for liftcheck (RLFT v1 / v3).

Generic: it reads the cartridge image at run time and takes every
program-specific choice from a JSON parameter file. It never decides a bound;
only liftcheck does.

Method (abstract closure over classes):

1. The init member is the power-on state, read off the image's reset vector.
2. A member is the known-bits hull of a *class*. A class is identified by
   `(started, pc, key)`, where `key` is the (val, mask) of each byte listed in
   the parameter file's "key". Before a state joins its class, the bytes in
   "forget" lose all their bits, and "keep_bits" masks are applied.
3. An oracle (any program that, given ROM and certificate, writes the abstract
   successors of every stepped member at its stopping boundary; see
   `rlft.parse_dump`) is run on the current members. Every successor is
   classified and joined into its class. This repeats until no hull changes.
4. Prices: classes reached only with Start not yet held get the constant
   "prestart_h" (frames before Start cost nothing on the from-start clock).
   Successor paths on which Start may be held either join "started" classes
   (when "explore_started" is set) or are sent to the AllStates member, which
   is sound only when the claim T is at most their cost. With started classes,
   prices are the shortest costs to the zero set, capped at the claim.

Parameter file (JSON):
  goals          [[addr, mask, val], ...]         end condition
  bound          claimed T (from-start clock)
  key            [addr, ...]                      class key bytes
  key_regs       ["s", ...]                       registers in the class key
  key_stack      n                                bytes above S in the key
  key_all        bool: the whole abstracted state is the key (no joins;
                 members are exact apart from the forgotten bytes)
  forget         [[lo, hi], ...]                  RAM ranges forgotten in hulls
  forget_regs    ["a", "x", "y", ...]             registers forgotten in hulls
  keep_bits      {"addr": mask, ...}              bits kept of other bytes
  cuts           {"pc": stop_pc, ...}             KIND_UNTIL_PC instead of NMI
  forget_at      {"pc": {"ram": [[lo, hi]], "regs": ["a"], "p_keep": mask}}
                 extra forgetting for classes at that PC (dead values at a cut)
  input_bits     [3, 11]                          controller bits split at the latch
  explore_started  bool
  mut_levels     [n, ...]                         round min_until_tick down to one of
                 these (0 is always a level); lowering it only widens a member
  zero_pcs       [pc, ...]                        classes priced 0 (boundary)
  zero_when      [[[addr, mask, val], ...], ...]  started states matching any
                 conjunction (bits known and equal) go to AllStates, price 0
  max_classes, max_rounds, max_nodes

Suffix mode (the parameter file names "roots_file"): the table is rooted at given
entry guards instead of the power-on state. "roots_file" is a JSON object whose
"entries" each hold a 56-byte "member_hex" record and its "ram" slice as
[addr, val, mask] triples; "root_h" is the constant price the roots must carry.
Member 0 is AllStates (and the init member, bound 0), the roots follow in file
order, then the classes. Every stepped member gets its own target list (the
classes its successors joined), so no shared slice is needed. With
"max_depth" = d, successors of classes first reached d frames after a root go to
AllStates; the prices then show whether "root_h" holds.
"""
import argparse
import hashlib
import json
import os
from heapq import heappop, heappush
from pathlib import Path
import shlex
import tempfile
import subprocess
import sys
import time

if __package__ in ("", None):
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))
from tools.lift.sym import rlft
from tools.lift.sym.rlft import TB_ANY, TB_FALSE, TB_TRUE

BIG_H = 1_000_000


def parse_int(v):
    return int(v, 0) if isinstance(v, str) else int(v)


class Params:
    def __init__(self, d):
        self.goals = [tuple(parse_int(x) for x in g) for g in d["goals"]]
        self.bound = parse_int(d.get("bound", 1))
        self.key = [parse_int(a) for a in d.get("key", [])]
        self.forget = [(parse_int(a), parse_int(b)) for a, b in d.get("forget", [])]
        self.forget_regs = list(d.get("forget_regs", []))
        self.key_regs = list(d.get("key_regs", []))
        self.key_stack = int(d.get("key_stack", 0))
        self.key_all = bool(d.get("key_all", False))
        self.mut_levels = sorted({0, *(int(x) for x in d.get("mut_levels", []))}) if "mut_levels" in d else []
        self.forget_at = {}
        for pc, spec in d.get("forget_at", {}).items():
            self.forget_at[parse_int(pc)] = (
                [(parse_int(a), parse_int(b)) for a, b in spec.get("ram", [])],
                list(spec.get("regs", [])),
                parse_int(spec.get("p_keep", 0xFF)),
            )
        self.zero_when = [[tuple(parse_int(x) for x in c) for c in conj] for conj in d.get("zero_when", [])]
        self.keep_bits = {parse_int(a): parse_int(m) for a, m in d.get("keep_bits", {}).items()}
        self.cuts = {parse_int(a): parse_int(b) for a, b in d.get("cuts", {}).items()}
        self.explore_started = bool(d.get("explore_started", False))
        self.zero_pcs = {parse_int(p) for p in d.get("zero_pcs", [])}
        self.max_classes = int(d.get("max_classes", 60000))
        self.max_rounds = int(d.get("max_rounds", 100000))
        self.max_nodes = int(d.get("max_nodes", 200000))
        self.wait_for_start = bool(d.get("wait_for_start", True))
        self.require_dmc_silent = bool(d.get("require_dmc_silent", True))
        self.input_bits = [int(b) for b in d.get("input_bits", [3, 11])]
        self.roots_file = d.get("roots_file")
        self.root_h = int(d.get("root_h", 0))
        self.max_depth = int(d.get("max_depth", 0))
        self.root_split = [(parse_int(a), int(b)) for a, b in d.get("root_split", [])]


def abstract(st, params):
    """Applies the forget set and kept bits to a copy of `st`."""
    s = st.copy()
    for lo, hi in params.forget:
        for a in range(lo, hi + 1):
            s.ram_mask[a & 0x7FF] = 0
            s.ram_val[a & 0x7FF] = 0
    for a, m in params.keep_bits.items():
        v, mk = s.ram(a)
        s.set_ram(a, (v, mk & m))
    for r in params.forget_regs:
        s.regs[r] = (0, 0)
    if params.mut_levels:
        s.min_until_tick = max(l for l in params.mut_levels if l <= s.min_until_tick)
        if s.min_until_tick == 0:
            # A tick may come at any instruction; with vblank already "any" the
            # tick changes nothing the member does not already allow, so the
            # stepper can skip it instead of forking at every instruction.
            s.flags["vblank"] = TB_ANY
    if s.pc_known and s.pc in params.forget_at:
        ram, regs, p_keep = params.forget_at[s.pc]
        for lo, hi in ram:
            for a in range(lo, hi + 1):
                s.ram_mask[a & 0x7FF] = 0
                s.ram_val[a & 0x7FF] = 0
        for r in regs:
            s.regs[r] = (0, 0)
        pv, pm = s.regs["p"]
        s.regs["p"] = (pv & pm & p_keep, pm & p_keep)
    return s


def class_key(st, started, params):
    if params.key_all:
        return (started, st.key_bytes())
    regs = tuple(st.regs[r] for r in params.key_regs)
    stack = ()
    sv, sm = st.regs["s"]
    if params.key_stack and sm == 0xFF:
        stack = tuple(st.ram(0x100 + ((sv + 1 + i) & 0xFF)) for i in range(params.key_stack))
    return (started, st.pc_known, st.pc, regs, stack, tuple(st.ram(a) for a in params.key))


class Generator:
    def __init__(self, prg, params, oracle, work, log=print):
        self.prg = prg
        self.params = params
        self.oracle = oracle
        self.work = work
        self.log = log
        self.init_state = rlft.power_on_state(prg)
        self.keys = []          # class index -> key
        self.hulls = []         # class index -> AbsState
        self.index = {}         # key -> class index
        self.edges = set()      # (src member, dst class or -1, cost)
        self.errors = {}
        self.keep = False

    # Member layout: 0 = init, 1..C = classes, C+1 = AllStates.
    def member_of_class(self, ci):
        return 1 + ci

    def all_states_index(self):
        return 1 + len(self.hulls)

    def kind_for(self, st):
        if st.pc_known and st.pc in self.params.cuts:
            return rlft.KIND_UNTIL_PC, self.params.cuts[st.pc]
        return rlft.KIND_UNTIL_NMI, 0

    def build(self, prices=None, bound=0, init_h=BIG_H, dirty=None):
        """The certificate for the current classes. Without prices every
        stepped member gets BIG_H, which is what an oracle run needs; `dirty`
        (a set of class indices, and -1 for init) restricts stepping to those
        members, the others become KIND_ZERO placeholders."""
        n = len(self.hulls)
        members = []
        k, stop = self.kind_for(self.init_state)
        if dirty is None or -1 in dirty:
            members.append(rlft.Member(init_h, k, self.init_state, started=TB_FALSE, stop_pc=stop))
        else:
            members.append(rlft.Member(0, rlft.KIND_ZERO, None, started=TB_ANY))
        for ci in range(n):
            st = self.hulls[ci]
            started = self.keys[ci][0]
            h = BIG_H if prices is None else prices[ci]
            if (prices is not None and h == 0) or (dirty is not None and ci not in dirty):
                members.append(rlft.Member(0, rlft.KIND_ZERO, None, started=TB_ANY))
                continue
            k, stop = self.kind_for(st)
            members.append(rlft.Member(h, k, st, started=started, stop_pc=stop))
        members.append(rlft.Member(0, rlft.KIND_ZERO, None, started=TB_ANY))
        shared = [self.member_of_class(ci) for ci in range(n)] + [self.all_states_index()]
        return rlft.pack(members, self.params.goals, bound, 0, self.all_states_index(),
                         shared_targets=shared, wait_for_start=self.params.wait_for_start,
                         require_dmc_silent=self.params.require_dmc_silent,
                         max_nodes=self.params.max_nodes, prg_len=len(self.prg),
                         input_bits=self.params.input_bits)

    def run_oracle(self, rom_path, cert, tag):
        # Each run owns its round files. An old .succ file cannot supply
        # missing edges, even after an interrupted run or a failed oracle.
        if self.keep:
            folder = tempfile.mkdtemp(prefix="sym-", dir=self.work)
            self.log(f"round {tag} files in {folder}")
            return self._step(rom_path, cert, tag, folder)
        with tempfile.TemporaryDirectory(prefix="sym-", dir=self.work) as folder:
            return self._step(rom_path, cert, tag, folder)

    def _step(self, rom_path, cert, tag, folder):
        cert_path = os.path.join(folder, f"round_{tag}.rlft")
        dump_path = os.path.join(folder, f"round_{tag}.succ")
        with open(cert_path, "wb") as f:
            f.write(cert)
        cmd = [*self.oracle, rom_path, cert_path, "--dump", dump_path]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode or not os.path.isfile(dump_path):
            raise RuntimeError(f"oracle failed (exit {res.returncode}) or wrote no dump: " + res.stderr.strip()[-500:])
        errors = {}
        for line in res.stderr.splitlines():
            if line.startswith("memberr "):
                _, idx, msg = line.split(" ", 2)
                errors[int(idx)] = msg
        return rlft.parse_dump(Path(dump_path).read_bytes()), errors, res

    def is_zero(self, st, started):
        if started != TB_TRUE:
            return False
        for conj in self.params.zero_when:
            ok = True
            for (a, m, v) in conj:
                sv, sm = st.ram(a)
                if (sm & m) != m or (sv & m) != (v & m):
                    ok = False
                    break
            if ok:
                return True
        return False

    def add(self, st, started):
        """Joins an abstracted successor into its class. Returns (class, changed);
        class -1 is the zero set (AllStates)."""
        if self.is_zero(st, started):
            return -1, False
        s = abstract(st, self.params)
        key = class_key(s, started, self.params)
        ci = self.index.get(key)
        if ci is None:
            if len(self.hulls) >= self.params.max_classes:
                raise RuntimeError("too many classes")
            ci = len(self.hulls)
            self.index[key] = ci
            self.keys.append(key)
            self.hulls.append(s)
            return ci, True
        return ci, self.hulls[ci].join_into(s)

    def class_of(self, st, started):
        if self.is_zero(st, started):
            return -1
        return self.index[class_key(abstract(st, self.params), started, self.params)]

    def close(self, rom_path):
        """Abstract closure. Successors of a member depend only on its own
        state, so only new or widened classes are stepped again."""
        cache = {}              # member index -> list of (hcf, cf, hct, ct, state)
        dirty = {-1}
        for rnd in range(self.params.max_rounds):
            t0 = time.time()
            n_before = len(self.hulls)
            succ, errors, res = self.run_oracle(rom_path, self.build(dirty=dirty), rnd)
            self.errors = errors
            if errors:
                for idx, msg in sorted(errors.items())[:10]:
                    self.log(f"  member {idx}: {msg}")
                return False
            for ci in dirty:
                cache[0 if ci == -1 else self.member_of_class(ci)] = []
            for (mi, hcf, cf, hct, ct, st) in succ:
                cache[mi].append((hcf, cf, hct, ct, st))
            new_dirty = set()
            for ci in sorted(dirty):
                mi = 0 if ci == -1 else self.member_of_class(ci)
                for (hcf, cf, hct, ct, st) in cache[mi]:
                    if hcf:
                        c, ch = self.add(st, TB_FALSE)
                        if ch and c >= 0:
                            new_dirty.add(c)
                    if hct and self.params.explore_started:
                        c, ch = self.add(st, TB_TRUE)
                        if ch and c >= 0:
                            new_dirty.add(c)
            self.log(f"round {rnd}: stepped {len(dirty)}, classes {n_before} -> {len(self.hulls)}, "
                     f"successors {len(succ)}, dirty {len(new_dirty)}, {time.time() - t0:.1f}s")
            dirty = new_dirty
            if not dirty:
                self.edges = set()
                for mi, outs in cache.items():
                    for (hcf, cf, hct, ct, st) in outs:
                        if hcf:
                            self.edges.add((mi, self.class_of(st, TB_FALSE), cf))
                        if hct:
                            if self.params.explore_started:
                                self.edges.add((mi, self.class_of(st, TB_TRUE), ct))
                            else:
                                self.edges.add((mi, -1, ct))
                return True
        return False

    def prices(self, cap):
        """Largest constant prices with price(src) <= price(dst) + cost on every
        edge, 0 at the zero set (AllStates and `zero_pcs`), capped at `cap`.
        Classes before Start all get `cap` when Start-paths go to AllStates."""
        zeros = [i for i, st in enumerate(self.hulls) if st.pc_known and st.pc in self.params.zero_pcs]
        prices = class_prices(len(self.hulls), 1, self.edges, cap, zeros)
        init = cap
        for mi, dst, cost in self.edges:
            if mi == 0:
                init = min(init, (0 if dst == -1 else prices[dst]) + cost)
        return prices, init


def class_prices(count, first, edges, cap, zeros=()):
    """Shortest costs to the zero set. Traverse incoming edges once a
    destination has its final cost. All step costs are nonnegative.
    Member indices below first are the initial state or the suffix roots.
    They depend on classes but can never be destinations themselves.
    """
    queue = []
    prices = [cap] * count
    incoming = [[] for _ in range(count)]

    def lower(src, cost):
        if cost < prices[src]:
            prices[src] = cost
            heappush(queue, (cost, src))

    for i in zeros:
        lower(i, 0)
    for mi, dst, cost in edges:
        if cost < 0:
            raise ValueError("negative edge cost")
        if mi < first:
            continue
        if dst == -1:
            lower(mi - first, cost)
        else:
            incoming[dst].append((mi - first, cost))
    while queue:
        distance, dst = heappop(queue)
        if distance == prices[dst]:
            for src, cost in incoming[dst]:
                lower(src, distance + cost)
    return prices


def load_roots(path):
    """Entry guards from a JSON file: [(h, started, kind, stop_pc, AbsState)]."""
    d = json.loads(Path(path).read_bytes())
    out = []
    for e in d["entries"]:
        out.append(rlft.member_from_record(bytes.fromhex(e["member_hex"]), [tuple(t) for t in e["ram"]]))
    return out


class SuffixGenerator(Generator):
    """Closure from given roots. Layout: 0 = AllStates, 1..R = roots, then the
    inner nodes of the roots' split trees (parameter "root_split": [[addr, bit],
    ...], a complete binary KIND_SPLIT tree per root over bits the root leaves
    unknown), then the classes. The leaves of the trees (the roots themselves
    without "root_split") are the stepped root members."""

    def __init__(self, prg, params, oracle, work, roots, log=print):
        super().__init__(prg, params, oracle, work, log)
        self.roots = roots
        self.depth = []         # class index -> frames after a root when first reached
        self.max_depth = params.max_depth
        self.tree = {}          # member index -> ("leaf", st, root) or ("split", st, root, addr, bit, c0, c1)
        nxt = [1 + len(roots)]
        for r, (_h, _started, _kind, _stop, st) in enumerate(roots):
            self._grow(1 + r, st, r, 0, nxt)
        self.class_base = nxt[0]
        self.leaves = sorted(mi for mi, spec in self.tree.items() if spec[0] == "leaf")

    def _grow(self, mi, st, r, k, nxt):
        bits = self.params.root_split
        if k == len(bits):
            self.tree[mi] = ("leaf", st, r)
            return
        a, b = bits[k]
        v, m = st.ram(a)
        if m & (1 << b):
            raise ValueError("root_split on a bit the root already knows")
        s0 = st.copy()
        s0.set_ram(a, (v & ~(1 << b) & 0xFF, m | (1 << b)))
        s1 = st.copy()
        s1.set_ram(a, (v | (1 << b), m | (1 << b)))
        c0, c1 = nxt[0], nxt[0] + 1
        nxt[0] += 2
        self.tree[mi] = ("split", st, r, a, b, c0, c1)
        self._grow(c0, s0, r, k + 1, nxt)
        self._grow(c1, s1, r, k + 1, nxt)

    def member_of_class(self, ci):
        return self.class_base + ci

    def all_states_index(self):
        return 0

    def class_of_member(self, mi):
        return mi - self.class_base

    def _targets(self):
        by_source = {}
        for src, dst, _cost in self.edges:
            by_source.setdefault(src, set()).add(0 if dst == -1 else self.member_of_class(dst))
        return {src: sorted(destinations) for src, destinations in by_source.items()}

    def targets_of(self, mi):
        return self._targets().get(mi, [0])

    def _tree_members(self, final, root_h, dirty, targets):
        """Members 1 .. class_base-1. In an oracle round only dirty leaves are
        stepped (BIG_H); the others, and the split nodes above clean leaves,
        carry h = 0 so that the round does not check them."""
        live = final or any(mi in dirty for mi in self.leaves)
        out = []
        for mi in range(1, self.class_base):
            spec = self.tree[mi]
            started = self.roots[spec[2]][1]
            st = spec[1]
            if spec[0] == "split":
                _, _, _, a, b, c0, c1 = spec
                h = root_h if final else (BIG_H if live else 0)
                out.append(rlft.Member(h, rlft.KIND_SPLIT, st, started=started, stop_pc=a, split=(a, b, c0, c1)))
                continue
            k, stop = self.kind_for(st)
            if final:
                out.append(rlft.Member(root_h, k, st, started=started, stop_pc=stop, targets=targets.get(mi, [0])))
            elif mi in dirty:
                out.append(rlft.Member(BIG_H, k, st, started=started, stop_pc=stop, targets=[0]))
            else:
                # h = 0: covered at its seed, so an oracle round does not step it.
                out.append(rlft.Member(0, k, st, started=started, stop_pc=stop, targets=[0]))
        return out

    def build(self, prices=None, root_h=BIG_H, dirty=None):
        """Without prices: an oracle round (stepped members priced BIG_H, the
        members outside `dirty` replaced by placeholders). With prices: the
        final table, targets from the closed edge set."""
        final = prices is not None
        dirty = set() if dirty is None else dirty
        targets = self._targets() if final else {}
        tree = self._tree_members(final, root_h, dirty, targets)
        inner = []
        for ci, st in enumerate(self.hulls):
            mi = self.member_of_class(ci)
            started = self.keys[ci][0]
            h = prices[ci] if final else BIG_H
            if (final and h == 0) or (not final and mi not in dirty):
                inner.append(rlft.Member(0, rlft.KIND_ZERO, None, started=TB_ANY))
                continue
            k, stop = self.kind_for(st)
            inner.append(rlft.Member(h, k, st, started=started, stop_pc=stop,
                                     targets=targets.get(mi, [0]) if final else [0]))
        n_roots = len(self.roots)
        return rlft.pack_suffix(tree[:n_roots], tree[n_roots:] + inner, self.params.goals,
                                max_nodes=self.params.max_nodes, prg_len=len(self.prg),
                                wait_for_start=self.params.wait_for_start,
                                require_dmc_silent=self.params.require_dmc_silent)

    def depth_of_member(self, mi):
        return 0 if mi < self.class_base else self.depth[self.class_of_member(mi)]

    def close(self, rom_path):
        cache = {}
        dirty = set(self.leaves)
        for rnd in range(self.params.max_rounds):
            t0 = time.time()
            n_before = len(self.hulls)
            succ, errors, res = self.run_oracle(rom_path, self.build(dirty=dirty), rnd)
            self.errors = errors
            if errors:
                for idx, msg in sorted(errors.items())[:10]:
                    self.log(f"  member {idx}: {msg}")
                return False
            for mi in dirty:
                cache[mi] = []
            for (mi, hcf, cf, hct, ct, st) in succ:
                cache[mi].append((hcf, cf, hct, ct, st))
            new_dirty = set()
            for mi in sorted(dirty):
                d = self.depth_of_member(mi)
                for (hcf, cf, hct, ct, st) in cache[mi]:
                    for (has, started) in ((hcf, TB_FALSE), (hct, TB_TRUE)):
                        if not has or (self.max_depth and d + 1 > self.max_depth):
                            continue
                        c, ch = self.add(st, started)
                        if c >= 0:
                            if c == len(self.depth):
                                self.depth.append(d + 1)
                            if ch:
                                new_dirty.add(self.member_of_class(c))
            self.log(f"round {rnd}: stepped {len(dirty)}, classes {n_before} -> {len(self.hulls)}, "
                     f"successors {len(succ)}, dirty {len(new_dirty)}, {time.time() - t0:.1f}s")
            dirty = new_dirty
            if not dirty:
                self.edges = set()
                for mi, outs in cache.items():
                    d = self.depth_of_member(mi)
                    for (hcf, cf, hct, ct, st) in outs:
                        for (has, cost, started) in ((hcf, cf, TB_FALSE), (hct, ct, TB_TRUE)):
                            if not has:
                                continue
                            if self.max_depth and d + 1 > self.max_depth:
                                self.edges.add((mi, -1, cost))
                            else:
                                self.edges.add((mi, self.class_of(st, started), cost))
                return True
        return False

    def prices(self, cap):
        """Class prices (largest constants with price(src) <= price(dst) + cost,
        0 at AllStates, capped at `cap`) and the largest price each root can carry
        (the least over its tree's leaves)."""
        p = class_prices(len(self.hulls), self.class_base, self.edges, cap)
        root_p = [cap] * len(self.roots)
        for (mi, dst, cost) in self.edges:
            if mi < self.class_base:
                r = self.tree[mi][2]
                root_p[r] = min(root_p[r], (0 if dst == -1 else p[dst]) + cost)
        return p, root_p


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--rom", required=True)
    ap.add_argument("--params", required=True)
    ap.add_argument("--oracle", required=True, help="trusted oracle command, with shell-style quoting")
    ap.add_argument("--work", required=True, help="scratch directory for oracle rounds")
    ap.add_argument("--out", required=True)
    ap.add_argument("--report", help="write a JSON summary here")
    ap.add_argument("--keep", action="store_true", help="keep every oracle round's files")
    a = ap.parse_args(argv)
    a.oracle = shlex.split(a.oracle)
    if not a.oracle:
        ap.error("empty oracle command")
    params = Params(json.loads(Path(a.params).read_bytes()))
    prg = rlft.read_ines_prg(a.rom)
    os.makedirs(a.work, exist_ok=True)
    if params.roots_file:
        return main_suffix(a, params, prg)
    gen = Generator(prg, params, a.oracle, a.work)
    gen.keep = a.keep
    t0 = time.time()
    ok = gen.close(a.rom)
    if not ok:
        print("closure failed", file=sys.stderr)
        return 1
    prices, init_p = gen.prices(params.bound)
    bound = min(params.bound, init_p)
    cert = gen.build(prices=prices, bound=bound, init_h=bound)
    with open(a.out, "wb") as f:
        f.write(cert)
    summary = {
        "status": "unverified", "members": len(gen.hulls) + 2, "classes": len(gen.hulls), "bound": bound,
        "bytes": len(cert), "sha256": hashlib.sha256(cert).hexdigest(),
        "seconds": round(time.time() - t0, 1),
    }
    print(json.dumps(summary))
    if a.report:
        with open(a.report, "w") as f:
            json.dump(summary, f, indent=1)
    return 0


def main_suffix(a, params, prg):
    gen = SuffixGenerator(prg, params, a.oracle, a.work, load_roots(params.roots_file))
    gen.keep = a.keep
    t0 = time.time()
    if not gen.close(a.rom):
        print("closure failed", file=sys.stderr)
        return 1
    prices, root_p = gen.prices(params.root_h)
    summary = {"status": "unverified", "roots": len(gen.roots), "root_leaves": len(gen.leaves), "classes": len(gen.hulls),
               "root_prices": root_p, "root_h": params.root_h}
    if min(root_p) < params.root_h:
        summary["error"] = "a root cannot carry root_h"
        print(json.dumps(summary))
        return 1
    cert = gen.build(prices=prices, root_h=params.root_h)
    with open(a.out, "wb") as f:
        f.write(cert)
    summary.update({"members": gen.class_base + len(gen.hulls), "bytes": len(cert),
                    "sha256": hashlib.sha256(cert).hexdigest(), "seconds": round(time.time() - t0, 1)})
    print(json.dumps(summary))
    if a.report:
        with open(a.report, "w") as f:
            json.dump(summary, f, indent=1)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, KeyError, RuntimeError, ValueError) as error:
        sys.exit(f"symgen: {error}")
