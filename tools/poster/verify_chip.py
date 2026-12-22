#!/usr/bin/env python3
"""Checks the printed processor as a whole: all 256 opcodes, interrupts, holding, reset and power-on.

    python3 tools/poster/verify_chip.py [TRACES] [CASES] [SEED]

TRACES is the folder `65x02/nes6502/v1` of SingleStepTests (tools/fetch-test-roms.sh gets it): for each opcode
10,000 cases with every bus cycle. CASES of them are used for the 53 opcodes that the Lean files leave out,
and a fifth of that for the rest. Without a folder only the second part runs: the printed chip in lockstep
with ratnes' source, crates/cpu/src, which rtpy.py runs as Python, on random programs with random lines.
"""
import json
import os
import random
import sys
from multiprocessing import Pool
from pathlib import Path
from types import SimpleNamespace

import chip
import rtpy

IN_LEAN = {i for i, g in enumerate(chip.GRID) if g[3] in ("off", "comb")}
ARCH = ("pc", "s", "a", "x", "y", "p")


def trace_file(job):
    folder, op, n = job
    cases = json.loads((folder / f"{op:02x}.json").read_text())[:n]
    lens = {len(t["cycles"]) for t in cases}
    name, mode, cyc, _ = chip.GRID[op]
    base = int(cyc.rstrip("+")) if name != "JAM" else 11  # a jam is recorded for 11 cycles
    want = {base} | ({base + 1} | ({base + 2} if mode == "rel" else set()) if "+" in cyc else set())
    if lens - want or n >= 1000 and lens != want:
        return f"{op:02X} {name}: the grid says {cyc} cycles, the traces {lens}"
    for t in cases:
        i, ram = t["initial"], {}
        ram.update(map(tuple, i["ram"]))
        c = dict(chip.power_on(), phase="PhFetch", **{k: i[k] for k in ARCH})
        for k, (addr, data, way) in enumerate(t["cycles"]):
            o = chip.pins(c)
            v = o[2] if o[0] == "Write" else ram.get(o[1])
            if (o[0].lower(), o[1], v) != (way, addr, data):
                return f"{t['name']} cycle {k}: poster {o} {v}, trace {way} {addr} {data}"
            if o[0] == "Write":
                ram[addr] = data
            c = chip.cycle(c, v)
        got = {k: c[k] for k in ARCH}, c["phase"], ram
        want = {k: t["final"][k] for k in ARCH}, "PhJammed" if chip.GRID[op][0] == "JAM" else "PhFetch", dict(map(tuple, t["final"]["ram"]))
        if got != want:
            return f"{t['name']}: poster {got}, trace {want}"
    return len(cases)


SAME = dict(a="a", x="x", y="y", s="s", p="p", pc="pc", phase="phase", opcode="opcode", ptr="ptr", addr_lo="addr_lo", addr_hi="addr_hi", bus_data="data", crossed="crossed",
            int_kind="int_kind", vec_nmi="vec_nmi", **{v: v for v in chip.LAT.values()})


BRANCHY = (0x10, 0x30, 0x50, 0x70, 0x90, 0xB0, 0xD0, 0xF0, 0x58, 0x58)


def lockstep(job):
    """Random programs. Each line stays up or down for a while, and now and then something is reset.
    Half of the programs are mostly branches and CLI: a branch that crosses a page polls twice, and that shows
    only when a line changes between the two polls with I clear, which random opcodes hardly ever do."""
    seed, n = job
    R, G = random.Random(seed), rtpy.load()
    seen = set()
    for _ in range(n):
        real, c = G["power_on"](), chip.power_on()
        k = R.randrange(256), R.randrange(256)
        real.ane_const, real.lxa_const = k
        for r in "axysp":
            v = R.randrange(256)
            setattr(real, r, v)
            c[r] = v
        rate = {l: R.choice((0, .03, .2, .5)) for l in ("rdy", "irq", "nmi")}
        ln = dict(rdy=True, reset=False, irq=False, nmi=False)
        branchy, resets = R.random() < .5, R.choice((.002, .02))
        for _t in range(400):
            for l, q in rate.items():
                if R.random() < q:
                    ln[l] = not ln[l]
            ln["reset"] = R.random() < (resets if c["phase"] != "PhJammed" else .1) or ln["reset"] and R.random() < .5
            d = R.choice((R.randrange(256), R.randrange(256), 0, 255))
            if branchy and c["phase"] == "PhFetch" and R.random() < .8:
                d = R.choice(BRANCHY)
            p, o = G["pins"](real), chip.pins(c)
            if (p.write, p.addr) != (o[0] == "Write", o[1]) or p.write and p.data != o[2]:
                return f"pins: poster {o}, source {p} in {c}"
            old = c
            G["clock"](real, d, SimpleNamespace(**ln))
            c = chip.cycle(c, d, k=k, **ln)
            a = {x: c[x] for x in SAME} | dict(mode=c["mode"], op=c["op"], step=c["step"])
            b = {x: getattr(real, y) for x, y in SAME.items()} | dict(mode=real.seq.mode, op=real.seq.op, step=real.seq.step)
            if a != b:
                return "clock: " + ", ".join(f"{x} poster {a[x]} source {b[x]}" for x in a if a[x] != b[x]) + f"\n from {old}\n with {d} {ln}"
            seen.add((c["phase"], c["int_kind"] if c["phase"] == "PhInterrupt" else c["mode"], c["step"], c["held"], c["vec_nmi"], *ln.values()))
            seen.add(("op", c["opcode"]))
    return seen


def main():
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1] != "-" else None
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 1000
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    # what the opcode grid prints, and the state at power-on
    g, c = rtpy.load(), chip.power_on()
    assert chip.CODE == list(zip(g["ADDR_MODE"], g["OPCODE_OP"]))
    real = g["power_on"]()
    assert {x: c[x] for x in SAME} == {x: getattr(real, y) for x, y in SAME.items()}, "power-on"
    jobs = [(folder, op, n if op not in IN_LEAN else max(1, n // 5)) for op in range(256)] if folder else []
    with Pool(max(1, min(8, os.cpu_count() - 2))) as pool:
        a = pool.map_async(trace_file, jobs, 4)
        b = pool.map(lockstep, [(seed * 1000 + i, 40) for i in range(48)])
        a = a.get()
    bad = [x for x in [*a, *b] if isinstance(x, str)]
    if bad:
        sys.exit("DIFFERENT " + "\n".join(bad[:4]))
    seen = set().union(*b)
    print(f"the printed chip agrees with ratnes' source for {48 * 40 * 400:,} cycles, {len([x for x in seen if x[0] == 'op'])} opcodes, {len(seen):,} situations"
          + (f", and with {sum(a):,} recorded cases of 256 opcodes, {sum(x for x, j in zip(a, jobs) if j[1] not in IN_LEAN):,} of them for the 53" if folder else ""))


if __name__ == "__main__":
    main()
