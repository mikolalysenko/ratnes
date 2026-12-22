#!/usr/bin/env python3
"""Checks that the printed equations are the Lean model.

    python3 tools/poster/verify.py [ROUNDS]

Evaluates every formula of model.py and the Lean definition it stands for on random inputs (bytes,
and numbers outside the range of a byte, because Lean's functions are total) and compares them.
The propositions (Impl..., BusInstrOk and so on) are statements, not functions: compare those by eye.
"""
import random
import sys

import leanpy
import model as P
from chip import FAM, F, LAT, SPEC, at, env, imp_op, names, pins, read_op, rmw_op, store_val, tables, tag

L = leanpy.load()
R = random.Random(6502)
N = int(sys.argv[1]) if len(sys.argv) > 1 else 300
USED = set()


def lean(n, *a):
    USED.add(n)
    return L[n](*a)


def same(what, got, want, ctx=None):
    if got != want:
        sys.exit(f"DIFFERENT {what}\n poster {got}\n lean   {want}\n for {ctx}")


num = lambda: R.choice([R.randrange(256), R.randrange(256), R.randrange(256), R.choice([0, 1, 127, 128, 254, 255]), R.randrange(70000)])
adr = lambda: R.choice([R.randrange(65536), R.randrange(65536), R.randrange(256) * 256 + R.choice([0, 1, 253, 254, 255]), 65535, 65534, R.randrange(140000)])
regs = lambda: dict(a=num(), x=num(), y=num(), s=num(), p=num(), pc=adr())


def memory():
    k, big = R.randrange(1 << 30), R.random() < .3
    return lambda a: (hash((a * 2654435761 ^ k) % 1000003 * 7919) >> 3) % (70000 if big else 256)


pick = lambda T, un: [(t, n) for t, n, *_ in T if (n in P.UNOFFICIAL) == un]
ctor = lambda n: ("U" if n in P.UNOFFICIAL else "O") + n.capitalize()


rs = lambda E: {k: E[k] for k in ("a", "x", "y", "s", "p", "pc")}

# ---- arithmetic and operations
for _ in range(N * 4):
    r, v = regs(), num()
    c = R.random() < .5
    f = R.choice(list(P.FLAG))
    same("flag", P.flag(v, f), lean("flag_bit", v, lean_mask := P.FLAG[f]))
    if f"flag_{f.lower()}" in L:
        same("flag_", P.flag(v, f), lean(f"flag_{f.lower()}", v))
    same("mask", L["FLAG_" + f], P.FLAG[f])
    USED.add("FLAG_" + f)
    same("put", P.put(r["p"], f, c), lean("with_flag", r["p"], P.FLAG[f], c))
    same("nz", P.nz(r["p"], v), lean("set_nz_p", r["p"], v))
    same("norm", P.FN["norm"](v), lean("norm_p", v))
    same("sg", P.FN["sg"](v), lean("signed8", v))
    for un, rd, wr, rw, mode in ((False, "apply_read", "store_byte", "apply_rmw", 0), (True, "apply_unoff_read", "unoff_store_byte", "apply_unoff_rmw", 0)):
        allops = [c for c, e in leanpy.ENUMS.items() if e == ("UnoffOp" if un else "Op")]
        for o in allops:
            n = o[1:].upper()
            E = dict(r)
            read_op(E, n, v)
            same(rd + " " + n, rs(E), lean(rd, r, o, v), (r, v))
            E = dict(r)
            w = rmw_op(E, n, v)
            same(rw + " " + n, (rs(E), w), lean(rw, r, o, v), (r, v))
            same(wr + " " + n, store_val(r, n), lean(wr, r, o))
            if not un:
                E = dict(r)
                imp_op(E, n)
                same("apply_imp " + n, rs(E), lean("apply_imp", r, o), r)
                same("op_tag", tag[n], lean("op_tag", o))
                b = next((P.ev(q, r) for _, k, q in P.BRANCH if k == n), False)
                same("branch " + n, b, lean("branch_cond", lean("branch_tag", o), r["p"]))
            else:
                same("unoff_op_tag", tag[n], lean("unoff_op_tag", o))

# ---- decoding: the grid is read from the Lean source by facts.py; here the mode numbers
import facts
GRID = facts.opcodes()
MODES = {M[1]: M for M in P.MEMORY + P.OTHER}
cls = lambda n: (1 if n in [k for _, k, _ in P.STORE] else 2 if n in [k for _, k, _ in P.RMW] else 0)
INSTR = []
for op in range(256):
    off, un = lean("decode_official", op), lean("decode_unofficial", op)
    same("decode overlap", bool(off and un), False)
    name, label, cyc, kind = GRID[op]
    same("grid class", kind in ("off", "comb"), bool(off or un))
    d = off or un
    if d:
        i = d[1]
        n = i["op"][1:].upper()
        same("grid name", name, n)
        M_ = MODES[i["mode"]]
        same("grid mode", label, M_[0], op)
        t = M_[2] + (cls(n) if M_ in P.MEMORY else 0)
        same("mode_tag", t, lean("mode_tag" if off else "unoff_mode_tag", i["mode"], i["op"]))
        INSTR.append((op, i, n, M_, t, bool(un)))
        if un:
            assert (cls(n), M_[0]) and lean("is_unoff_exec", t, tag[n])
        elif t != 33:
            assert lean("is_official_exec", t, tag[n]) and lean("official_pins_ok", t, tag[n])
    same("is_official_opcode", off is not None, lean("is_official_opcode", op))
    same("is_unoff_opcode", un is not None, lean("is_unoff_opcode", op))
for n, s in P.SETS.items():
    for k in range(120):
        same(n, k in s, lean(n, k), k)


# ---- whole instructions, over a memory and over a list of read results
def whole(i, n, M_, un, r, mem):
    E = dict(r, m=mem, store=cls(n) == 1, rmw=cls(n) == 2, PHP=n == "PHP", PLP=n == "PLP")
    E["b1"], E["b2"] = P.ev(P.B1, E), P.ev(P.B2, E)
    E["beta"] = next((P.ev(q, r) for _, k, q in P.BRANCH if k == n), False)
    E["APPLY_I"], E["APPLY_R"] = lambda e: imp_op(e, n), lambda e: read_op(e, n, e["b1"])
    P.run(M_[3], E)
    if M_ in P.MEMORY:
        if "g" in E:
            for k in ("j", "X", "K"):
                E[k] = P.ev(P.CROSS[k], E)
        tr = P.ev(M_[4], E)
        tr = tr if isinstance(tr, list) else [tr]
        e, k = P.ev(M_[5], E), P.ev(M_[6], E)
        E["pc"] = (r["pc"] + M_[7]) % 65536
        same("operand is access k", k, len(tr))
        if E["store"]:
            w = store_val(r, n)
            tr.append(("Write", e, w))
            mem.put(e, w)
        elif E["rmw"]:
            v = mem.get(e, k)
            w = rmw_op(E, n, v)
            tr += [("Read", e), ("Write", e, v), ("Write", e, w)]
            mem.put(e, w)
        else:
            tr.append(("Read", e))
            read_op(E, n, mem.get(e, k))
    else:
        tr = P.ev(M_[4], E)
        P.run(M_[5], E)
    return rs(E), tr


def probe(mem, f, m0, extra=()):
    for a in {*mem.wr, *extra, *(R.randrange(65536) for _ in range(6))}:
        same("memory", mem.get(a), f(a), a)


lens = {}
for _ in range(N):
    for op, i, n, M_, t, un in INSTR:
        r, m0 = regs(), memory()
        ex, trc, cy, exb, trb, cyb = ("exec_unoff_instr", "trace_unoff_instr", "cycles_unoff_instr", "exec_unoff_instr_bus", "trace_unoff_instr_bus", "cycles_unoff_instr_bus") if un else \
            ("exec_instr", "trace_instr", "cycles_instr", "exec_instr_bus", "trace_instr_bus", "cycles_instr_bus")
        mem = P.M(m0)
        got, tr = whole(i, n, M_, un, r, mem)
        st = dict(regs=r, mem=m0)
        want = lean(ex, st, i)
        same(ex + f" {n} {M_[0]}", got, want["regs"], r)
        same(trc + f" {n} {M_[0]}", tr, lean(trc, st, i), r)
        same(cy, len(tr), lean(cy, st, i))
        probe(mem, want["mem"], m0)
        lens.setdefault(op, set()).add(len(tr))
        got, tr = whole(i, n, M_, un, r, P.M(rd=m0))
        same(exb + f" {n} {M_[0]}", got, lean(exb, r, i, m0), r)
        same(trb + f" {n} {M_[0]}", tr, lean(trb, r, i, m0), r)
        same(cyb, len(tr), lean(cyb, r, i, m0))
    for what, V, row_ in (("nmi", 65530, 0), ("irq", 65534, 0), ("reset", 65532, 1)):
        r, m0 = regs(), memory()
        for bus in (0, 1):
            mem = P.M(rd=m0) if bus else P.M(m0)
            E = dict(r, m=mem, V=V)
            _, _, _, lets, tr, body = P.INTERRUPT[row_]
            P.run(lets, E)
            tr = P.ev(tr, E)
            same("trace_" + what, tr, lean("trace_" + what, r))
            P.run(body, E)
            if bus:
                same("exec_bus " + what, rs(E), lean(f"exec_{what}_bus", r, m0))
            else:
                w = lean("exec_" + what, dict(regs=r, mem=m0))
                same("exec " + what, rs(E), w["regs"])
                probe(mem, w["mem"], m0)
for op, ls in lens.items() if N >= 100 else ():  # fewer rounds may miss a page crossing
    c = GRID[op][2]
    same(f"cycles printed for {op:02X}", ls, {int(c[0]), int(c[0]) + 1, *([4] if GRID[op][1] == "rel" else [])} if "+" in c else {int(c)})

# ---- one cycle at a time
def core():
    c = dict(regs(), phase=R.choice(["PhFetch", "PhExec", "PhExec", "PhExec", "PhInterrupt", "PhJammed"]), opcode=num(), mode=R.randrange(36), op=R.randrange(76), step=R.randrange(9), ptr=num(),
             addr_lo=num(), addr_hi=num(), bus_data=num(), crossed=R.random() < .5, int_kind=R.choice(["IKReset", "IKNmi", "IKIrq", "IKBrk"]), vec_nmi=R.random() < .5)
    return c


def clock(c, d, un):
    if c["phase"] == "PhJammed":
        return c
    if c["phase"] == "PhFetch":
        k = next((x for x in INSTR if x[0] == d % 256 and x[5] == un), None)
        if not k:
            return c
        c = dict(c, opcode=d, mode=k[4], op=tag[k[2]], pc=(c["pc"] + 1) % 65536, step=1, phase="PhExec")
        return dict(c, phase="PhInterrupt", int_kind="IKBrk", vec_nmi=False) if k[4] == 33 else c
    E = env(c, d, un)
    if c["phase"] == "PhInterrupt":
        body = at(P.INT[1], c["step"])
    elif un and c["mode"] not in FAM:
        return c
    else:
        body = at(tables(c["mode"])[1], c["step"])
    P.run(body, E)
    E["t"] += 1
    c = dict(c, **{v: E[k] for k, v in F.items()})
    return dict(c, step=0, phase="PhFetch") if E["done"] else c


for _ in range(N * 250):
    c, d = core(), num()
    if R.random() < .5:
        k = R.choice(INSTR)
        c.update(mode=k[4], op=tag[k[2]])
    same("core_pins", pins(c, False), lean("core_pins", c), c)
    same("core_clock_official", clock(c, d, False), lean("core_clock_official", c, d), (c, d))
    same("core_clock_unoff", clock(c, d, True), lean("core_clock_unoff", c, d), (c, d))
    o = pins(c, False)
    x = o[2] if o[0] == "Write" else 0
    if c["phase"] == "PhInterrupt" and c["int_kind"] == "IKReset" and c["step"] in (2, 3, 4):
        x = P.ev(at(P.INT[0], c["step"]), env(c, 0, False))[2]
    same("core_pins_data_exact", x, lean("core_pins_data_exact", c), c)

# ---- whole instructions agree with single cycles, on the poster's side as in Lean
for _ in range(max(1, N // 10)):
    for op, i, n, M_, t, un in INSTR:
        r, m0 = {k: v % 256 for k, v in regs().items()}, memory()
        r["pc"] = R.randrange(1024, 65000)
        small = lambda a, f=m0: f(a) % 256
        base = lambda a, q=r["pc"], o=op, f=small: o if a == q else f(a)
        mem = P.M(base)
        got, tr = whole(i, n, M_, un, r, mem)
        c, w, seen = lean("fetch_core", r), P.M(base), []
        for _k in tr:
            o = pins(c, False)
            seen.append(o)
            if o[0] == "Write":
                w.put(o[1], o[2])
            c = clock(c, o[2] if o[0] == "Write" else w.get(o[1]), un)
        if any(a in range(r["pc"], r["pc"] + 3) for a in mem.wr):
            continue
        run_, orc, nf, nfo = (("run_cycles_unoff", "run_core_oracle_unoff", "no_fetch_in_tail_unoff", "no_fetch_in_tail_unoff_oracle") if un else
                              ("run_cycles", "run_core_oracle", "no_fetch_in_tail", "no_fetch_in_tail_oracle"))
        c0 = lean("fetch_core", r)
        o = lean(run_, len(tr), c0, base)
        same(run_, (seen, c), (o[0], o[1][0]))
        probe(w, o[1][1], base)
        d_ = [x[2] if x[0] == "Write" else 0 for x in seen]
        c2, seen2 = c0, []
        for _k in range(len(tr)):
            x = pins(c2, False)
            seen2.append(x)
            c2 = clock(c2, x[2] if x[0] == "Write" else base(_k), un)
        same(orc, (seen2, c2), lean(orc, len(tr), 0, c0, base))
        same(nf, False, lean(nf, len(tr), c0, base))
        same(f"cycles = instruction {n} {M_[0]}", (seen, rs(c), c["phase"], c["step"]), (tr, got, "PhFetch", 0), r)

# ---- interrupt lines
B = lambda: R.random() < .5
for _ in range(N * 20):
    lat = {v: B() for v in LAT.values()}
    ln = dict(rdy=B(), reset=B(), irq=B(), nmi=B())
    p = num()
    for body, f, a in ((P.SAMPLE, "sample_lines_spec", ln), (P.POLL, "poll_spec", p), (P.POLL_OR, "poll_or_spec", p)):
        E = {k: lat[v] for k, v in LAT.items()} | ln | dict(p=p)
        P.run(body, E)
        same(f, {v: bool(E[k]) for k, v in LAT.items()}, lean(f, lat, a))
    kind, vec, w, t = R.choice(["IKReset", "IKNmi", "IKIrq", "IKBrk"]), B(), B(), R.randrange(6)
    E = {k: lat[v] for k, v in LAT.items()} | ln | dict(notreset=kind != "IKReset", write=w, taken=B(), crossed=B(), t=t)
    same("rdy", bool(P.ev(P.RDY, E)), lean("rdy_halts_cycle", ln, lat["reset_prev"], w))
    same("rel_poll", bool(P.ev(P.RELPOLL, E)), lean("rel_poll_on_step", E["taken"], E["crossed"], t))
    h = P.ev(P.HIJACK, E)
    same("hijack", dict(vec_nmi=h or vec, nmi_pending=not h and lat["nmi_pending"]), lean("hijack_spec", kind, vec, lat["nmi_pending"]))
    when, body, ph, k, v = next(f for f in P.FINISH if f[0] is None or P.ev(f[0], E))
    P.run(body, E)
    same("finish", dict(latches={v_: bool(E[k_]) for k_, v_ in LAT.items()}, phase=ph, int_kind=k or kind, vec_nmi=vec if v is None else v), lean("finish_decision_spec", lat, kind, vec))
    same("poll_before", lean("poll_before_p_update", lat, p, 0), lean("poll_spec", lat, p))
    same("poll_after", lean("poll_after_p_update", lat, 0, p), lean("poll_spec", lat, p))

if __name__ == "__main__":
    print("every printed formula agrees with the Lean definitions;", len(USED), "definitions called directly,", len(INSTR), "opcodes,", N, "rounds")
