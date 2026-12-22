"""The printed processor as a machine: carries out model.py's formulas a cycle at a time.

`pins` and `clock` follow the chains of "One cycle"; `cycle` is the numbered list of "Interrupts and
reset". verify.py compares them with the Lean files, verify_chip.py with recorded traces and with
ratnes' source, and build.py draws its timing diagram with them.
"""
import facts
import model as P

LISTS = (P.READ, P.READ_X, P.RMW, P.IMP, P.STORE, P.STORE_X, P.BRANCH, P.CONTROL)
bodies = {n: b for t in (P.READ, P.READ_X, P.RMW, P.IMP) for _, n, b in t}
tag = {n: t for T in LISTS for t, n, *_ in T}
names = {t: n for n, t in tag.items()}
READS, RMWS, IMPS = ({n for _, n, _ in t} for t in (P.READ + P.READ_X, P.RMW, P.IMP))
EXTRA = {n for t in (P.READ_X, P.STORE_X) for _, n, _ in t}  # not in the Lean files
STORES = {n: b for _, n, b in P.STORE + P.STORE_X}


class dict_v(dict):
    """E with v bound, writing registers through."""
    def __init__(self, E, v):
        super().__init__(E, v=v)
        self.E = E

    def __setitem__(self, k, x):
        super().__setitem__(k, x)
        if k in "axysp":
            self.E[k] = x


def read_op(E, name, v):
    if name in READS:
        P.run(bodies[name], dict_v(E, v))


def rmw_op(E, name, v):
    if name not in RMWS:
        return v
    D = dict_v(E, v)
    P.run(bodies[name], D)
    return D["v1"]


def imp_op(E, name):
    if name in ("ASL", "ROL", "LSR", "ROR"):
        E["a"] = rmw_op(E, name, E["a"])
    elif name in IMPS:
        P.run(bodies[name], E)


store_val = lambda E, name: P.ev(STORES[name], E) if name in STORES else 0

F = dict(a="a", x="x", y="y", s="s", p="p", pc="pc", l="addr_lo", h="addr_hi", q="bus_data", ptr="ptr", X="crossed", t="step")
FAM = {}
for f, (tags, _) in P.ADDRESS.items():
    for k, c in zip(tags, P.ACCESS):
        ch = P.chains(f, c)
        for t in k if isinstance(k, tuple) else (k,):
            FAM[t] = ([*enumerate([p for p, _ in ch], 1), ("*", P.OTHER_PINS)], [*enumerate([a for _, a in ch], 1), ("*", ch[-1][1])])
SPEC = {t: (a, b) for t, a, b in P.SPECIAL.values()}


def at(rows, t):
    for k, b in rows:
        if k == t or k == "0..2" and t <= 2:
            return b
    return dict(rows)["*"]


def tables(t):
    return FAM[t] if t in FAM else SPEC.get(t, SPEC[32])


def env(c, d, un=None, k=0):
    """What the formulas may name. `un`: only the official (False) or the undocumented (True) operations of the Lean files."""
    E = {k_: c[v] for k_, v in F.items()}
    n = names.get(c["op"], "")
    if un is not None and n in EXTRA:
        n = ""
    E.update(d=d, k=k, i=c["y"] if c["mode"] in (8, 9, 16, 17, 18, 22, 23, 24) else c["x"], e=c["addr_lo"] if 2 <= c["mode"] <= 9 else c["addr_lo"] % 256 + 256 * (c["addr_hi"] % 256))
    E["isbrk"] = c["int_kind"] == "IKBrk"
    E["V"] = 65532 if c["int_kind"] == "IKReset" else 65530 if c["vec_nmi"] else 65534
    E["PHP"], E["PLP"] = n == "PHP", n == "PLP"
    E["beta"] = next((P.ev(q, c) for _, b, q in P.BRANCH if b == n), False)
    mine = un is None or (n in P.UNOFFICIAL) == un
    E["APPLY_W"] = lambda e: store_val(e, n)
    E["APPLY_I"] = lambda e: imp_op(e, n) if mine else None
    E["APPLY_Rd"] = lambda e: read_op(e, n, d) if mine else None
    E["done"] = False

    def rmw(e):
        if mine:
            e["q"] = rmw_op(e, n, e["q"])
    E["APPLY_M"] = rmw
    E["fin"] = lambda e: e.__setitem__("done", True)
    return E


def pins(c, un=None):
    E = env(c, 0, un)
    if c["phase"] == "PhFetch":
        return ("Read", c["pc"])
    if c["phase"] == "PhJammed":
        return P.ev(at(P.JAM, c["step"]), E)
    if c["phase"] == "PhInterrupt":
        o = P.ev(at(P.INT[0], c["step"]), E)
        return ("Read", o[1]) if c["int_kind"] == "IKReset" else o
    return P.ev(at(tables(c["mode"])[0], c["step"]), E)


# ---------------------------------------------------------------- all 256 opcodes, with the lines
GRID = facts.opcodes()
LABEL = {x[0]: x[2] for x in P.MEMORY + P.OTHER}
CODE = []  # opcode -> (mode, op)
for name, label, _, cls in GRID:
    if name == "JAM":
        CODE.append((34, 75))
        continue
    t = LABEL[label]
    if 2 <= t <= 24:
        t += 1 if name in STORES else 2 if name in RMWS else 0
    CODE.append((t, tag[name]))

PH, IK = dict(INTERRUPT="PhInterrupt", FETCH="PhFetch"), dict(RESET="IKReset")
LAT = dict(prev="nmi_prev", pend="nmi_pending", line="irq_line", gonmi="run_nmi", goirq="run_irq", rprev="reset_prev")
CORE = dict(a=0, x=0, y=0, s=0, p=0, pc=0, phase="PhFetch", opcode=0, mode=0, op=0, step=0, ptr=0, addr_lo=0, addr_hi=0, bus_data=0, crossed=False, int_kind="IKReset", vec_nmi=False)


def lines_env(c, **more):
    return {k: c[v] for k, v in {**F, **LAT}.items()} | dict(ph=c["phase"], ik=c["int_kind"], vec=c["vec_nmi"], notreset=c["int_kind"] != "IKReset") | PH | IK | more


def back(c, E):
    return dict(c, **{v: E[k] for k, v in {**F, **LAT}.items()}, phase=E["ph"], int_kind=E["ik"], vec_nmi=E["vec"])


def power_on():
    c = dict(CORE, held=False, **dict.fromkeys(LAT.values(), False))
    E = lines_env(c)
    P.run(P.POWER, E)
    return back(c, E)


def cycle(c, d, rdy=True, reset=False, irq=False, nmi=False, k=(0xEE, 0xEE)):
    """One cycle: the state, the byte read (or anything, if the pins write) and the four lines. k is ANE's and LXA's constant."""
    write = pins(c)[0] == "Write"
    ln = dict(rdy=rdy, reset=reset, irq=irq, nmi=nmi, write=write)
    E = lines_env(c, **ln)
    arrow = None
    if P.ev(P.EDGE, E):                                                    # 1
        P.run(P.EDGE_DO, E)
        c = dict(back(c, E), held=False)
    elif P.ev(P.RDY, E):                                                   # 2
        c = dict(c, held=True)
    else:                                                                  # 3 and 4
        arrow = (c["phase"], c["step"])
        if write:
            d = pins(c)[2]
        c = dict(arrow_(c, d, k), held=False)
    E = lines_env(c, **ln)                                                 # 5
    P.run(P.SAMPLE, E)
    P.run(P.LAST, E)
    if arrow == ("PhInterrupt", 3) and P.ev(P.HIJACK, E):                  # 6
        P.run(P.HIJACK_DO, E)
    return back(c, E)


def arrow_(c, d, k):
    if c["phase"] == "PhFetch":
        mode, op = CODE[d]
        c = dict(c, opcode=d, mode=mode, op=op, pc=(c["pc"] + 1) % 65536, step=1, phase="PhExec")
        return dict(c, phase="PhInterrupt", int_kind="IKBrk", vec_nmi=False) if mode == 33 else dict(c, phase="PhJammed") if mode == 34 else c
    if c["phase"] == "PhJammed":
        E = lines_env(c)
        P.run(P.JAM_UP, E)
        return back(c, E)
    E = env(c, d, None, k[c["op"] == tag["LXA"]])
    if c["phase"] == "PhInterrupt":
        P.run(at(P.INT[1], c["step"]), E)
    else:
        body = at(tables(c["mode"])[1], c["step"])
        if P._fix in body and names[c["op"]] in {n for _, n, _ in P.STORE_X}:
            if names[c["op"]] == "TAS":
                P.run(P.TAS, E)
            body = P.FIX_STORE + P._fix if c["held"] else P.FIX_SH
        P.run(body, E)
    E["t"] += 1
    new = dict(c, **{v: E[k_] for k_, v in F.items()})
    if c["phase"] == "PhInterrupt":
        if E["done"]:
            L = lines_env(new)
            P.run(P.INT_END, L)
            new = dict(back(new, L), step=0)
        return new
    L = lines_env(c, taken=True, crossed=True)  # the poll sees p as it was; at t = 3 a branch is taken and crossed
    if c["mode"] == 25:
        if P.ev(P.RELPOLL, L):
            P.run(P.POLL if c["step"] == 1 else P.POLL_OR, L)
    elif E["done"]:
        P.run(P.POLL, L)
    new.update({v: L[k_] for k_, v in LAT.items()})
    if E["done"]:
        L = lines_env(new)
        when, body, ph, ik, vec = next(f for f in P.FINISH if f[0] is None or P.ev(f[0], L))
        P.run(body, L)
        new = dict(back(new, L), phase=ph, step=0, int_kind=ik or new["int_kind"], vec_nmi=new["vec_nmi"] if vec is None else vec)
    return new
