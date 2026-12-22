#!/usr/bin/env python3
"""Checks the poster's picture, sound, bus, DMA, controllers and cartridges against the AnTT specifications.

    python3 tools/poster/verify_console.py [SEED]

Runs the specifications themselves (anttpy.py) and the printed formulas (console.py) side by side:
a whole frame of the PPU dot by dot, then the printed picture at all 61,440 dots; the sound chip in
lockstep for many cycles under random writes, and from chosen states; the other parts on random states.
What the sheet says it leaves out (registers used while the picture is drawn, and so on) is not compared.
"""
import ast
import functools
import random
import sys

import anttpy
import console as C
import model as M

G, _, _ = anttpy.load()
Con = anttpy.Con
R = random.Random(int(sys.argv[1]) if len(sys.argv) > 1 else 2002)
B = lambda: R.randrange(2)
byte = lambda: R.randrange(256)
bytes_ = lambda n, m=256: tuple(R.randrange(m) for _ in range(n))
parse = functools.lru_cache(None)(lambda s: ast.parse(s).body)
expr = functools.lru_cache(None)(lambda s: ast.parse(s.strip(), mode="eval").body)
run = lambda s, E: M.run(parse(s), E)
ev = lambda s, E: M.ev(expr(s), E)
COUNT = {}


def same(what, got, want, ctx=None):
    COUNT[what] = COUNT.get(what, 0) + 1
    if got != want:
        sys.exit(f"DIFFERENT {what}\n poster {got}\n spec   {want}\n for {ctx}")


NTSC = Con("Ntsc", ())
HDR = dict(mapper=0, submapper=0, nes2=False, mirroring=Con("FourScreen", ()), prg_ram=0, prg_nvram=0, chr_ram=0, chr_nvram=0)


class Screen(list):
    """The specification writes pixels with `set`; copying 61,440 of them each time would take hours."""


_set = G["set"].f
G["set"].f = lambda xs, i, v: (xs.__setitem__(i, v), xs)[1] if isinstance(xs, Screen) else _set(xs, i, v)


# ================================================================ the picture
def new_ppu(**k):
    p = G["ppu_power_on"](NTSC)
    return {**p, "warming_up": False, "io_latch": 0, **k}


def scroll(f, n, y, x):
    return 4096 * f + 1024 * n + 32 * y + x


def frame(ctrl, sprite0):
    """The scroll makes both edges of the four screens cross the picture. Sprite 0 begins at `sprite0`."""
    x_, y_, f, n, z = R.randrange(1, 32), R.randrange(1, 30), R.randrange(8), 3, R.randrange(8)
    cart = dict(rom=dict(header=HDR, trainer=(), prg=bytes_(64), chr=bytes_(8192)), board=Con("Nrom", ()), prg_ram=(), chr_ram=(), vram=bytes_(4096))
    oam = (sprite0[1], byte(), byte(), sprite0[0], *bytes_(252))
    v = scroll(f, n, y_, x_)
    p = new_ppu(ctrl=ctrl, mask=30, rendering_active=True, mask_next_active=True, palette=bytes_(32, 64), oam=oam, t=v, v=R.randrange(32768), fine_x=z, scanline=261, vblank=True, sprite0_hit=True, sprite_overflow=True, odd_frame=False)
    screen = Screen([0] * 61440)
    vid, tick = dict(pixels=screen, frames=0), G["ppu_tick"]
    bus = lambda a: cart["rom"]["chr"][a] if a < 8192 else cart["vram"][a % 4096]
    # the printed machine
    E = dict(vv=p["v"], tt=p["t"], z=z, p0=0, p1=0, a0=0, a1=0, T=0, a=0, lo=0, hi=0, ctrl=ctrl, VB=1, S0=1, OV=1, BUS=bus,
             NT=lambda e: ev(C.NTA, e), AT=lambda e: ev(C.ATA, e), PT=lambda e: ev(C.PTA, e), load=lambda e: run(C.LOAD, e), right=lambda e: run(C.RIGHT, e))
    pairs = dict(v="vv", t="tt")
    regs_ = dict(latch_nt="T", latch_at="a", latch_lo="lo", latch_hi="hi", shift_pat_lo="p0", shift_pat_hi="p1", shift_at_lo="a0", shift_at_hi="a1")
    dots, c, hit_at = 0, cart, None
    while p["scanline"] != 242:
        line, d = p["scanline"], p["dot"]
        draws = line < 240 or line == 261
        if draws and 1 <= d <= 256 and line < 240 and line % 7 == 0:
            got = G["bg_sample_pixel"](p, d - 1)
            same("the dot's c and a", (ev(C.DOTC, E), ev(C.DOTA, E)), got)
        p, c, vid = tick(p, c, vid)
        dots += 1
        if draws:
            if 1 <= d <= 256 or 321 <= d <= 336:
                run(C.SHIFT, E)
                for k, s in C.FETCH:
                    if d % 8 == k:
                        run(s, E)
            if d in (338, 340):
                run(C.FETCH[0][1], E)
            if d == 256:
                run(C.DOWN, E)
            if d == 257:
                run(C.COPYX, E)
            if line == 261 and 280 <= d <= 304:
                run(C.COPYY, E)
        if (line, d) == (261, 1):
            run(C.PRE, E)
        if (line, d) == (241, 1):
            run(C.BLANK, E)
        same("one dot", {k: E[k] for k in pairs.values()} | {k: E[k] for k in regs_.values()}, {q: p[k] for k, q in pairs.items()} | {q: p["bg"][k] for k, q in regs_.items()}, (line, d))
        same("vertical blank", E["VB"], int(p["vblank"]), (line, d))
        same("NMI", ev(C.NMI, E), G["ppu_nmi"](p))
        if line == 261:
            same("the flags before the picture", (E["S0"], E["OV"]), (int(p["sprite0_hit"]), int(p["sprite_overflow"])), d)
        elif p["sprite0_hit"] and not hit_at:
            hit_at = d - 2, line  # the dot is drawn at x + 1, and the flag is up one later
    # the closed form
    V = dict(VRAM=lambda a: cart["vram"][a - 0x2000], CHR=cart["rom"]["chr"], PAL=p["palette"], ctrl=ctrl)
    V.update(zip(("SX", "SY"), (ev(q, dict(tt=v, z=z)) for q in C.SCROLLED)))
    code = lambda s: compile(s.strip().replace("; ", "\n"), s, "exec" if " = " in s else "eval")
    scr, til, nam, att, pat, sha, hei = map(code, (C.SCROLL, C.TILE, C.NAME, C.ATTR, C.PATT, C.SHAPE, C.HEIGHT))
    row, fr, fq, ad, sp = map(code, (C.ROW, C.FLIP_R, C.FLIP_Q, C.SPR16 if ctrl & 32 else C.SPR8, C.SPRITE))
    mux, hit = [(code(a), code(b) if b else None) for a, b in C.MUX], code(C.HIT)
    V.update(bit=M.FN["bit"], __builtins__={})
    V["VRAM"], V["CHR"] = {0x2000 + i: b for i, b in enumerate(cart["vram"])}, cart["rom"]["chr"]
    H = V["H"] = eval(hei, V)
    zero_hit = None
    for y in range(240):
        rows = []
        for i in range(64):
            V.update(zip(("Yi", "Ti", "Ai", "Xi"), oam[4 * i:4 * i + 4]), y=y)
            if 0 <= eval(row, V) < H:
                rows.append((i, *oam[4 * i:4 * i + 4]))
        for x in range(256):
            V.update(x=x, y=y)
            exec(scr, V)
            exec(til, V)
            V["T"] = eval(nam, V)
            V["a"] = eval(att, V)
            V["b"] = eval(pat, V)
            V["c"] = eval(sha, V)
            V["s"] = 0
            for i, *q in rows[:8]:
                if 0 <= x - q[3] < 8:
                    V.update(zip(("Yi", "Ti", "Ai", "Xi"), q))
                    V["r"], V["q"] = eval(fr, V), eval(fq, V)
                    V["bi"] = eval(ad, V)
                    V["s"] = eval(sp, V)
                    if V["s"]:
                        zero_hit = zero_hit or (i == 0 and eval(hit, V) and (x, y)) or None
                        break
            got = next(eval(a, V) for a, w in mux if w is None or eval(w, V))
            same("the picture", got, screen[256 * y + x], (x, y))
    same("where sprite 0 hits", zero_hit, hit_at)
    return dots


def picture8():
    frame(R.choice([0, 16]) | R.choice([0, 8]) | 128, (R.randrange(200), R.randrange(200)))


def picture16():
    frame(R.choice([0, 16]) | 32, (255, R.randrange(200)))  # only the last dot of the line, where there is no hit


def scrolling():
    for _ in range(3000):
        v, c_ = R.randrange(32768), byte()
        E = dict(vv=v, ctrl=c_, T=byte())
        p = new_ppu(v=v, ctrl=c_)
        p = {**p, "bg": {**p["bg"], "latch_nt": E["T"]}}
        same("NT", ev(C.NTA, E), G["nt_addr"](v))
        same("AT", ev(C.ATA, E), G["at_addr"](v))
        same("PT", ev(C.PTA, E), G["pt_addr"](p))
        for s, f in ((C.RIGHT, "increment_x_v"), (C.DOWN, "increment_y_v")):
            E = dict(vv=v)
            run(s, E)
            same(f, E["vv"], G[f](v), v)
        i = R.randrange(32)
        same("palette index", ev(C.PALIDX, dict(i=i)), G["mirror_index"](i))
        a = 0x2000 + R.randrange(0xF00)
        for k, n in dict(horizontal="Horizontal", vertical="Vertical", lower="SingleLower", upper="SingleUpper").items():
            same("mirroring", ev(C.MIRROR[k], dict(n=a // 1024 % 4)) + a % 1024, G["ciram_index"](Con(n, ()), a))


# ---- registers, with the picture off
FIELDS = dict(ctrl="ctrl", mask="mask", o="oam_addr", OAM="oam", vv="v", tt="t", z="fine_x", ww="w", VB="vblank", S0="sprite0_hit", OV="sprite_overflow", buf="read_buffer", io="io_latch")
ram_cart = dict(rom=dict(header=HDR, trainer=(), prg=(0,), chr=()), board=Con("Nrom", ()), prg_ram=(), chr_ram=bytes_(8192), vram=bytes_(4096))
def registers():
    for _ in range(6000):
        p = new_ppu(ctrl=byte(), mask=0, oam_addr=byte(), oam=bytes_(256), palette=bytes_(32, 64), v=R.randrange(32768), t=R.randrange(32768), fine_x=R.randrange(8), w=bool(B()), vblank=bool(B()),
                    sprite0_hit=bool(B()), sprite_overflow=bool(B()), read_buffer=byte(), io_latch=byte(), scanline=R.randrange(243, 260), dot=R.randrange(341))
        if R.random() < .2:
            p["v"] |= 0x3F00
        k, d = R.randrange(8), byte()
        E = {q: (int(p[f]) if isinstance(p[f], bool) else p[f]) for q, f in FIELDS.items()} | dict(d=d)
        cart = ram_cart

        class Bus:
            """BUS[a] for the PPU: character memory, name tables, palette."""
            def __init__(s, chr_, vram, pal):
                s.m = list(chr_) + list(vram)
                s.pal = list(pal)

            def __getitem__(s, a):
                return s.pal[ev(C.PALIDX, dict(i=a % 32))] if a >= 0x3F00 else s.m[a if a < 0x3000 else a - 0x1000]

        E["BUS"] = Bus(cart["chr_ram"], cart["vram"], p["palette"])
        look = lambda p: {q: (int(p[f]) if isinstance(p[f], bool) else p[f]) for q, f in FIELDS.items() if q != "io"}
        mine = lambda E: {q: E[q] for q in FIELDS if q != "io"}
        if B():
            w = C.PREG.get(k)
            p2, c2 = G["reg_write"](p, k, d, cart)
            if k == 4 and p["oam_addr"] % 4 == 2:  # the sheet: bits 2 to 4 of byte 2 do not exist
                E["d"] = d & 0xE3
            if k == 7:
                a = p["v"] % 16384
                if a >= 0x3F00:
                    same("palette write", p2["palette"], tuple(d % 64 if j == ev(C.PALIDX, dict(i=a % 32)) else x for j, x in enumerate(p["palette"])))
                else:
                    same("memory write", G["cart_ppu_read_val"](c2, a, p2["ciram"]), d)
                w = w.split("; ")[1]
            if w:
                run(w if isinstance(w, str) else w[p["w"]], E)
            same(f"write $200{k}", mine(E), look(p2), (k, d))
        elif k in (2, 4, 7):
            a = p["v"] % 16384
            p2, _, val = G["reg_read"](p, k, cart)
            if k == 2:
                same("read $2002", ev(C.STATUS[0], E), val)
                run(C.STATUS[1], E)
            elif k == 4:
                same("read $2004", E["OAM"][E["o"]] & (0xE3 if E["o"] % 4 == 2 else 255), val)
            else:
                same("read $2007", E["buf"] if a < 0x3F00 else E["BUS"][a] + E["io"] // 64 * 64, val)
                run(C.READ7, E)
                if a >= 0x3F00:  # the buffer gets the name table behind the palette
                    E["buf"] = E["BUS"].m[a - 0x1000]
            same(f"read $200{k}, after", mine(E), look(p2), k)


# ================================================================ sound
LF = dict(n="counter", e="enabled", h="halt", h1="halt_pending", k="reload_pending", n0="prev_counter")
EF = dict(start="start", loop="loop_flag", const="constant_volume", V="volume", D="divider", g="decay_level")
SF = dict(on="enabled", p="period", neg="negate", s="shift", D="divider", reload="reload", one="ones_complement")
PF = dict(P="timer_period", C="timer_counter", j="duty_pos", duty="duty")
TF = dict(P="timer_period", C="timer_counter", j="step", r="linear_reload_value", l="linear_counter", reload="linear_reload_flag")
NF = dict(C="timer_counter", mode="mode", p="period_index", s="shift")
DF = dict(C="timer_counter", ien="irq_enable", irq="irq_flag", loop="loop_flag", r="rate_index", l="output_level", A0="sample_address", L="sample_length", A="current_address", R="bytes_remaining",
          b="sample_buffer", s="shift_register", c="bits_remaining", quiet="silence")
FF = dict(five="five_step", inh="irq_inhibit", firq="irq_flag", clr="irq_clear_pending", c="cycle", w="pending_delay")
num = lambda v: int(v) if isinstance(v, bool) else (None if v.name == "None" else v.args[0]) if isinstance(v, Con) else v
take = lambda s, F: {q: num(s[f]) for q, f in F.items()}


def state(a):
    """The specification's state in the poster's names: one group of variables for each printed box."""
    out = {}
    for u in ("pulse1", "pulse2"):
        out[u] = dict(main=take(a[u], PF), len=take(a[u]["length"], LF), env=take(a[u]["envelope"], EF), sweep=take(a[u]["sweep"], SF))
    out["tri"] = dict(main=take(a["triangle"], TF), len=take(a["triangle"]["length"], LF))
    same("triangle control flag is the waiting halt flag", num(a["triangle"]["control_flag"]), out["tri"]["len"]["h1"])
    out["noise"] = dict(main=take(a["noise"], NF), len=take(a["noise"]["length"], LF), env=take(a["noise"]["envelope"], EF))
    out["dmc"] = dict(main=take(a["dmc"], DF))
    out["frame"] = dict(main=take(a["frame"], FF) | dict(mode=num(a["frame"]["pending_mode"])))
    out["odd"] = num(a["odd_cycle"])
    return out


TABLES = dict(LEN=C.LEN, NOISE=C.NOISE, RATE=C.RATE, DUTY=C.DUTY)
same("tables", (C.LEN, C.NOISE, C.RATE, C.DUTY), (G["length_table"], G["noise_period_ntsc"], G["dmc_rate_ntsc"], G["duty_table"]))


def do(u, body, *parts, **more):
    """Runs a printed line on the parts of unit u whose variables it uses."""
    E = dict(TABLES, load=lambda e: run(C.LENGTH_LOAD, e), **more)
    for q in parts:
        E.update(u[q])
    run(body, E)
    for q in parts:
        for v in u[q]:
            u[q][v] = num(E[v])


def target(u):
    E = dict(u["main"]) | {k: v for k, v in u["sweep"].items()}
    E["R"] = ev(C.SWEEP_T, E)
    return E["R"], ev(C.SWEEP_M, E)


def write(A, a, d):
    k = a - 0x4000
    if k < 16:
        u, name = A[("pulse1", "pulse2", "tri", "noise")[k // 4]], ("pulse", "pulse", "tri", "noise")[k // 4]
        body = C.AREG[name].get(k % 4)
        if body:
            parts = ["main", "sweep"] if name == "pulse" and k % 4 == 1 else [q for q in u if q != "sweep"]
            do(u, body, *parts, d=d)
    elif k < 20:
        do(A["dmc"], C.AREG["dmc"][k % 4], "main", d=d)
    elif k == 0x15:
        for i, u in enumerate(("pulse1", "pulse2", "tri", "noise")):
            do(A[u], C.LENGTH_ON, "len", d=d, i=i)
        do(A["dmc"], C.DMC_ON, "main", on=d >> 4 & 1)
    elif k == 0x17:
        do(A["frame"], C.FRAME_W, "main", d=d)
        A["frame"]["main"].update(mode=d >> 7, w=4 if A["odd"] else 3)
        if A["frame"]["main"]["inh"]:
            A["frame"]["main"]["clr"] = 0


def cycle(A):
    odd, F = A["odd"], A["frame"]["main"]
    # timers
    for u in ("pulse1", "pulse2"):
        if odd:
            do(A[u], C.PULSE, "main")
    do(A["tri"], C.TRI, "len", "main")
    do(A["noise"], C.NOISE_C, "main")
    out = lambda e: [run(s, e) for s in C.DMC_OUT]
    do(A["dmc"], C.DMC_C, "main", output=out)
    # frame counter
    if not odd and F["clr"]:
        F["firq"] = F["clr"] = 0
    F["c"] += 1
    q = h = 0
    for c, q_, h_ in C.FRAME:
        if F["c"] == c:
            q, h = int(q_), h_
    for c, q_, h_, body in (C.FRAME5 if F["five"] else C.FRAME4):
        if F["c"] == c:
            q, h = q_, h_
            do(A["frame"], body, "main")
            break
    if F["mode"] is not None:
        F["w"] -= 1
        if F["w"] == 0:
            F.update(five=F["mode"], mode=None, c=0)
            if F["five"]:
                q = h = 1
    for u in ("pulse1", "pulse2", "noise"):
        if q:
            do(A[u], C.ENV_Q, "env")
    if q:
        do(A["tri"], C.TRI_Q, "len", "main")
    for u in ("pulse1", "pulse2", "tri", "noise"):
        if h:
            do(A[u], C.LENGTH_H, "len")
            if "sweep" in A[u]:
                R_, mute = target(A[u])
                for s in C.SWEEP_H:
                    do(A[u], s, "main", "sweep", R=R_, mute=mute)
        do(A[u], C.LENGTH_END, "len", half=h)
        do(A[u], C.LENGTH_END2, "len")
    A["odd"] = 1 - odd


def levels(A):
    out = []
    for u in ("pulse1", "pulse2"):
        E = dict(TABLES) | A[u]["len"] | A[u]["main"] | dict(E=ev(C.ENV_OUT, A[u]["env"]), mute=target(A[u])[1])
        out.append(ev(C.PULSE_OUT, E))
    out.append(ev(C.TRI_OUT, A["tri"]["main"]))
    out.append(ev(C.NOISE_OUT, A["noise"]["len"] | A["noise"]["main"] | dict(E=ev(C.ENV_OUT, A["noise"]["env"]))))
    return [*out, A["dmc"]["main"]["l"]]


def read_status(A, a):
    a, val = G["apu_read_status"](a)
    n = [int(A[u]["len"]["n"] > 0) for u in ("pulse1", "pulse2", "tri", "noise")]
    same("read $4015", sum(b << i for i, b in enumerate(n)) + ev(C.STATUS15, dict(R=A["dmc"]["main"]["R"], irq=A["dmc"]["main"]["irq"], firq=A["frame"]["main"]["firq"])), val)
    A["frame"]["main"]["clr"] = 1
    return a


def sound(turns):
    for turn in turns:
        a = G["apu_power_on"](False)
        if turn % 2:  # near the frame counter's events
            a = {**a, "frame": {**a["frame"], "cycle": R.choice([7400, 14900, 22350, 29800, 37250]), "five_step": bool(B())}}
        A = state(a)
        rate = R.choice([.01, .05, .3])
        for step in range(9000 if turn < 2 else 1500):
            if R.random() < rate:
                ad = 0x4000 + R.choice([*range(20), 0x15, 0x15, 0x15, 0x17])
                d = R.choice([byte(), byte(), 0x1F, 0x0F, 0x80, 0x00]) if ad == 0x4015 else byte()
                if ad in (0x4002, 0x4006, 0x400A) or ad in (0x4003, 0x4007, 0x400B):
                    d = R.choice([d, d % 16])
                a = G["apu_write"](a, ad, d)
                write(A, ad, d)
                same("sound register write", A, state(a), (hex(ad), d))
            if R.random() < .02:
                a = read_status(A, a)
            D = A["dmc"]["main"]
            want = G["apu_dmc_request"](a)
            same("sample request", D["A"] if ev(C.DMC_ASK, D) else None, num(want))
            if ev(C.DMC_ASK, D) and R.random() < .3:
                d = byte()
                a = G["apu_dmc_supply"](a, d)
                for s in C.DMC_GOT:
                    do(A["dmc"], s, "main", d=d)
                same("sample fetch", A, state(a))
            same("sound IRQ", bool(ev(C.APU_IRQ, A["frame"]["main"] | dict(irq=D["irq"]))), G["apu_irq"](a))
            a = G["apu_clock"](a)
            cycle(A)
            same("one cycle of sound", A, state(a), step)
            lv = G["apu_levels"](a)
            same("levels", levels(A), [lv[k] for k in ("pulse1", "pulse2", "triangle", "noise", "dmc")])


# ================================================================ bus, DMA, controllers
def bus():
    for a in range(65536):
        t = G["decode_cpu_read"](a)
        k = next((n for lo, hi, n in C.MAP_R if lo <= a <= hi), None)
        want = {"Ram": "RAM[a % 2048]", "PpuReg": "PPU, register a % 8", "ApuStatus": "sound status", "JoyPort": "controllers", "CartSpace": "cartridge", "OpenBus": None}[t.name]
        same("memory map", k, want, hex(a))
        if t.name == "Ram":
            same("RAM index", ev("a % 2048", dict(a=a)), t.args[0])
        if t.name == "PpuReg":
            same("PPU register", a % 8, t.args[0])
    for odd in (0, 1):
        pg = byte()
        d, o, n, out = G["dma_start_oam"](G["dma_power_on"], pg), bool(odd), 0, []
        while True:
            d, who = G["dma_step"](d, False, o)
            if n and not d["oam_active"] and who.name in ("Cpu",):
                break
            if who.name == "OamRead":
                d = G["dma_finish_oam_read"](d, who.args[0] % 251)
            if who.name == "OamWrite":
                out.append(who.args[0])
            o, n = not o, n + 1
            assert n < 600
        same("sprite DMA bytes", out, [(256 * pg + i) % 251 for i in range(256)])
        same("sprite DMA cycles", n, ev(C.DMA_LEN, dict(odd=odd)))
    for _ in range(300):
        pads = (byte(), byte())
        q = {**G["ports_power_on"], "strobe": True}
        q = G["ports_tick"](q, True, pads)
        q = G["ports_write"](q, 0)
        q = G["ports_tick"](q, True, pads)
        E = dict(s=pads[0])
        for _i in range(12):
            q, got = G["ports_read_port"](q, 0, pads)
            same("controller", E["s"] % 2, got)
            q = G["ports_finish_bus"](q, 1, pads)
            q = G["ports_finish_bus"](q, 0, pads)
            run(C.PAD, E)


# ================================================================ cartridges
ROMS = {k: tuple((i // 1024 * 37 + i * 7) % 251 for i in range(k * 1024)) for k in (32, 64, 128, 256)}
CHRS = {k: tuple((i // 1024 * 53 + i * 11) % 249 for i in range(k * 1024)) for k in (32, 128)}


def sound_states():
    """States that random play seldom reaches: the ends of every counter, and the frame counter near its events."""
    near = lambda *k: R.choice([*k, R.randrange(2048)])
    flag = lambda: bool(B())
    for i in range(4000):
        a = G["apu_power_on"](False)
        ln = lambda: dict(enabled=flag(), counter=R.choice([0, 1, 2, byte()]), halt=flag(), halt_pending=flag(), reload_pending=R.choice([0, byte()]), prev_counter=byte())
        en = lambda: dict(start=flag(), loop_flag=flag(), constant_volume=flag(), volume=R.randrange(16), divider=R.choice([0, 1, 15]), decay_level=R.choice([0, 1, 15]))
        for u in ("pulse1", "pulse2"):
            sw = dict(enabled=flag(), period=R.randrange(8), negate=flag(), shift=R.randrange(8), divider=R.choice([0, 1, 7]), reload=flag())
            a[u] = {**a[u], "duty": R.randrange(4), "duty_pos": R.randrange(8), "timer_period": near(0, 7, 8, 1023, 1024, 1365, 1366, 2047), "timer_counter": R.choice([0, 1, 5]), "envelope": en(), "length": ln(), "sweep": {**a[u]["sweep"], **sw}}
        ctl = flag()
        a["triangle"] = {**a["triangle"], "control_flag": ctl, "linear_reload_value": R.randrange(128), "linear_counter": R.choice([0, 1, 127]), "linear_reload_flag": flag(), "timer_period": near(0, 1), "timer_counter": R.choice([0, 1]), "step": R.randrange(32), "length": {**ln(), "halt_pending": ctl}}
        a["noise"] = {**a["noise"], "mode": flag(), "period_index": R.randrange(16), "timer_counter": R.choice([0, 1]), "shift": R.randrange(1, 32768), "envelope": en(), "length": ln()}
        a["dmc"] = {**a["dmc"], "irq_enable": flag(), "irq_flag": flag(), "loop_flag": flag(), "rate_index": R.randrange(16), "timer_counter": R.choice([0, 1]), "output_level": R.choice([0, 1, 2, 125, 126, 127, R.randrange(128)]), "sample_address": 0xC000 + 64 * byte(),
                    "sample_length": R.choice([1, 17, 4081]), "current_address": R.choice([0xFFFF, 0x8000, 0xFFFE]), "bytes_remaining": R.choice([0, 1, 2]), "sample_buffer": Con("Some", (byte(),)) if B() else Con("None", ()), "shift_register": byte(), "bits_remaining": R.choice([1, 2, 8]), "silence": flag()}
        a["frame"] = {**a["frame"], "five_step": flag(), "irq_inhibit": flag(), "irq_flag": flag(), "cycle": [7456, 14912, 22370, 29827, 29828, 29829, 37280, 37281][i % 8] - R.randrange(2)}
        if a["frame"]["cycle"] > 29829:
            a["frame"]["five_step"] = True
        a["odd_cycle"] = flag()
        A = state(a)
        if R.random() < .3:
            ad, d = 0x4000 + R.choice([*range(20), 0x15, 0x17]), byte()
            a = G["apu_write"](a, ad, d)
            write(A, ad, d)
            same("sound register write, chosen state", A, state(a), (hex(ad), d))
        if R.random() < .3:
            a = read_status(A, a)
        if ev(C.DMC_ASK, A["dmc"]["main"]):
            d = byte()
            a = G["apu_dmc_supply"](a, d)
            for s in C.DMC_GOT:
                do(A["dmc"], s, "main", d=d)
            same("sample fetch, chosen state", A, state(a))
        for _ in range(3):
            a = G["apu_clock"](a)
            cycle(A)
            same("one cycle of sound, chosen state", A, state(a), i)
            lv = G["apu_levels"](a)
            same("levels, chosen state", levels(A), [lv[k] for k in ("pulse1", "pulse2", "triangle", "noise", "dmc")])


def address(base, size, k):
    """An address of the ROM, often the first or last of a bank of k bytes."""
    a = R.randrange(size)
    return base + R.choice([a, a // k * k, a // k * k + k - 1])


def pick(rom, k, b, a):
    return ev(C.PICK, dict(ROM=rom, SIZE=len(rom), K=k, b=b, a=a))


def lastp(rom, k):
    return len(rom) // k - 1


def boards():
    for name, (mapper, w, pk, pb, ck, cb, mir) in C.SIMPLE.items():
        if w is None:
            continue
        for _ in range(250):
            prg, chr_ = ROMS[32 if name in ("NROM", "CNROM") else R.choice([64, 128])], CHRS[32]
            hdr = {**HDR, "mapper": mapper, "mirroring": Con("Horizontal", ())}
            c = G["cart_new"](dict(header=hdr, trainer=(), prg=prg, chr=chr_)).args[0]
            E = dict(b=0, c=0, g=0)
            for _i in range(3):
                a, d = 0x8000 + R.randrange(32768), byte()
                old = G["cart_cpu_read"](c, a).args[0]
                c = G["cart_cpu_write"](c, a, d)
                run(w, E := {**E, "d": d if name == "AxROM" else d & old, "a": a})
            a = address(0x8000, 32768, 16384)
            same(name, pick(prg, pk, ev(pb, {**E, "a": a, "LAST": lastp(prg, pk)}), a), G["cart_cpu_read"](c, a).args[0], (a, E))
            a = R.randrange(8192)
            same(name + " CHR", pick(chr_, ck, ev(cb, E), a), G["cart_ppu_read_val"](c, a, ()), a)
            if mir:
                same(name + " mirroring", ("SingleLower", "SingleUpper")[E[mir]], G["cart_arrangement"](c).name)


def mmc1():
    for _ in range(500):
        prg, chr_ = ROMS[R.choice([32, 128, 256])], CHRS[R.choice([32, 128])]
        c = G["cart_new"](dict(header={**HDR, "mapper": 1, "mirroring": Con("Horizontal", ())}, trainer=(), prg=prg, chr=chr_)).args[0]
        E = dict(s=0, k=0, f=(12, 0, 0, 0))
        for _i in range(R.randrange(40)):
            a, d = 0x8000 + R.randrange(32768), byte() % (256 if R.random() < .05 else 128)
            c = G["cart_cpu_write"](c, a, d)
            for _j in range(3):
                c = G["cart_cpu_clock"](c)
            E.update(a=a, d=d)
            run(C.MMC1_W, E)
            run(C.MMC1_5, E)
        f0 = E["f"][0]
        a = address(0x8000, 32768, 16384)
        V = {**E, "f0": f0, "a": a, "LAST": lastp(prg, 16384)}
        b = next(ev(x, V) for x, q in C.MMC1_PRG if q is None or ev(q, V))
        same("MMC1", pick(prg, 16384, b, a), G["cart_cpu_read"](c, a).args[0], (V, len(prg)))
        a = V["a"] = address(0, 8192, 4096)
        b = next(ev(x, V) for x, q in C.MMC1_CHR if q is None or ev(q, V))
        same("MMC1 CHR", pick(chr_, 4096, b, a), G["cart_ppu_read_val"](c, a, ()), a)
        same("MMC1 mirroring", ("SingleLower", "SingleUpper", "Vertical", "Horizontal")[f0 % 4], G["cart_arrangement"](c).name)


def mmc3():
    for _ in range(600):
        prg, chr_ = ROMS[R.choice([32, 128, 256])], CHRS[R.choice([32, 128])]
        c = G["cart_new"](dict(header={**HDR, "mapper": 4, "prg_ram": 8192, "mirroring": Con("Horizontal", ())}, trainer=(), prg=prg, chr=chr_)).args[0]
        E = dict(sel=0, f=(0,) * 8, mir=0, latch=0, cnt=0, reload=0, on=0, irq=0, ram=1, prot=0)
        low = 0
        for _i in range(R.randrange(60)):
            if B():
                a, d = 0x8000 + R.randrange(32768), byte() % R.choice([4, 256])
                c = G["cart_cpu_write"](c, a, d)
                run(C.MMC3_W[a // 8192 % 4, a % 2], E.update(d=d) or E)
            else:  # address wire 12 goes low for some cycles, then high
                c = G["cart_ppu_addr"](c, 0)
                w = R.choice([1, 3, 4, 8, 9])
                for _j in range(w):
                    c = G["cart_cpu_clock"](c)
                c = G["cart_ppu_addr"](c, 0x1000)
                if w >= 4:
                    for s in C.MMC3_IRQ:
                        run(s, E)
            same("MMC3 IRQ", bool(E["irq"]), G["cart_irq"](c))
        a, d = 0x6000 + R.randrange(8192), byte()
        old, c2 = c["prg_ram"][a - 0x6000], G["cart_cpu_write"](c, a, d)
        same("MMC3 RAM, write", d if E["ram"] and not E["prot"] else old, c2["prg_ram"][a - 0x6000], E)
        same("MMC3 RAM, read", c2["prg_ram"][a - 0x6000] if E["ram"] else None, num(G["cart_cpu_read"](c2, a)), E)
        a = address(0x8000, 32768, 8192)
        slot = (a - 0x8000) // 8192
        if E["sel"] >> 6 & 1 and slot % 2 == 0:
            slot = 2 - slot
        V = {**E, "LAST": lastp(prg, 8192)}
        same("MMC3", pick(prg, 8192, ev(C.MMC3_PRG[slot], V), a), G["cart_cpu_read"](c, a).args[0], (V, a))
        a = R.randrange(8192)
        same("MMC3 CHR", pick(chr_, 1024, ev(C.MMC3_CHR[a // 1024 ^ 4 * (E["sel"] >> 7)], V), a), G["cart_ppu_read_val"](c, a, ()), (V, a))
        same("MMC3 mirroring", "Horizontal" if E["mir"] else "Vertical", G["cart_arrangement"](c).name)


PARTS = dict(picture8=picture8, picture16=picture16, scrolling=scrolling, registers=registers, sound0=lambda: sound([0]), sound1=lambda: sound([1]), sound2=lambda: sound(range(2, 14)), sound3=sound_states, bus=bus, boards=boards, mmc1=mmc1, mmc3=mmc3)


def part(a):
    name, seed = a
    R.seed(f"{name} {seed}")
    COUNT.clear()
    try:
        PARTS[name]()
    except SystemExit as e:
        return name, str(e), {}
    return name, None, dict(COUNT)


if __name__ == "__main__":
    import multiprocessing
    seed = sys.argv[1] if len(sys.argv) > 1 else "2002"
    total, kinds, bad = 0, set(), 0
    with multiprocessing.get_context("fork").Pool(4) as pool:
        for name, err, n in pool.imap_unordered(part, [(n, seed) for n in PARTS]):
            print(f"{name:10}", err or f"{sum(n.values()):>9,} comparisons", flush=True)
            total, kinds, bad = total + sum(n.values()), kinds | set(n), bad + bool(err)
    if bad:
        sys.exit(f"{bad} parts DIFFER")
    print(f"the picture, sound, bus, DMA, controllers and cartridges agree with the AnTT specifications: {total:,} comparisons of {len(kinds)} kinds")
