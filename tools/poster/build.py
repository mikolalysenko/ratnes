#!/usr/bin/env python3
"""Builds the poster "How the NES works": 36 x 24 in, landscape, 1/8 in bleed.

    python3 tools/poster/build.py FONT_DIR OUT_DIR

writes OUT_DIR/poster.html, self-contained. `render.py` checks it and makes the print files.
The processor's equations come from model.py, which verify.py compares with the Lean files; the opcode
grid comes from facts.py, the example screen from screen.py. `coverage` stops the build if a Lean
definition is named nowhere on the sheet. Prose and the statements in `meaning` are by hand.
"""
import ast
import base64
import contextlib
import io
import re
import sys
from pathlib import Path

from latex2mathml.converter import convert

import art
import chip
import console as C
import facts
import leanpy
import model as CPU
from screen import RGB, Screen

FONTS, OUT = Path(sys.argv[1]), Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
SCR = Screen()

# Black on cream. Red is the CPU's bus and blue the PPU's. The five stripes are the five kinds of
# instruction: store, change, registers, read, branch.
PAPER, FACE, INK = "#F5EAD0", "#FCF6E6", "#1A1816"
RED, BLUE, GREY, TINT, HAIR = "#C8102E", "#00608C", "#5F574A", "#E9DBBA", "#CDBE9B"
STRIPE = dict(store="#E4132B", change="#F47B20", registers="#FBB816", read="#0E9C94", branch="#0A5F8F")


def mix(c, k):
    """k of colour c on paper."""
    h = lambda z: [int(z[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(round(x * k + y * (1 - k)) for x, y in zip(h(c), h(PAPER)))


def m(tex, display=False):
    """LaTeX to MathML. `$2000` is a hexadecimal number."""
    tex = re.sub(r"\$([0-9A-F]{2,4})", r"\\text{@\1}", tex)
    x = convert(tex.replace(":=", "≔"), display="block" if display else "inline").replace("@", "$")
    # primes: the font's glyph is already raised
    x = re.sub(r"<msup>(<mi>[^<]*</mi>)<mi>&#x0203([23]);</mi></msup>", lambda k: k[1] + PRIME * (int(k[2]) - 1), x)
    x = re.sub(r'<mo stretchy="false">&#x0007C;</mo>', '<mo stretchy="false" lspace="0" rspace="0">|</mo>', x)
    x = re.sub(r"<m([io])[^>]*>(?:≔|&#x0?2254;)</m\1>", "<mo>≔</mo>", x).replace("<mo>&#x02205;</mo>", "<mi>∅</mi>")
    x = re.sub(r"<mi>a</mi><mo[^>]*>(?:\?|&#x0003F;)</mo>", CPU.math(CPU.tx("rd(a)"))[6:-7], x)
    return re.sub(r"<mi>a</mi><mo[^>]*>(?:!|&#x00021;)</mo><mi>v</mi>", CPU.math(CPU.tx("wr(a, v)"))[6:-7], x)


PRIME = '<mo lspace="0" rspace="0">′</mo>'


def eq(tex, cls=""):
    return f'<div class="eq {cls}">{m(tex, True)}</div>'


def T(x, y, s, size=16, fill=INK, w=400, a="start", f="Plex", extra=""):
    it = ' font-style="italic"' if f == "SerifI" else ""
    return (f'<text x="{x:.2f}" y="{y:.2f}" font-family="{f.replace("SerifI", "Lib")},Mathf" font-size="{size}" fill="{fill}" '
            f'font-weight="{w}" text-anchor="{a}"{it} {extra}>{s}</text>')


def R(x, y, w, h, fill="none", st="none", sw=1.0, extra=""):
    return f'<rect x="{x:.2f}" y="{y:.2f}" width="{w:.2f}" height="{h:.2f}" fill="{fill}" stroke="{st}" stroke-width="{sw}" {extra}/>'


def P(d, st=INK, sw=1.5, extra="", fill="none"):
    return f'<path d="{d}" fill="{fill}" stroke="{st}" stroke-width="{sw}" {extra}/>'


def head_(x, y, way, c=INK, q=11):
    dx, dy = {"r": (-1, 0), "l": (1, 0), "u": (0, 1), "d": (0, -1)}[way]
    k = q * .42
    return f'<polygon points="{x},{y} {x + dx * q + dy * k},{y + dy * q + dx * k} {x + dx * q - dy * k},{y + dy * q - dx * k}" fill="{c}"/>'


def svg(w, h, *b):
    return f'<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}">{"".join(b)}</svg>'


def png(w, h, fn, scale=1):
    from PIL import Image
    im = Image.new("RGB", (w, h))
    im.putdata([fn(x, y) for y in range(h) for x in range(w)])
    buf = io.BytesIO()
    im.resize((w * scale, h * scale), 0).save(buf, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


SCREEN = png(256, 240, lambda x, y: RGB[SCR.pixel(x, y)], 10)
img = lambda x, y, w, h: f'<image href="{SCREEN}" x="{x}" y="{y}" width="{w}" height="{h}" preserveAspectRatio="none"/>'


# ------------------------------------------------------------------------------ the console
def console():
    b = []

    def box(x, y, w, h, name, sub="", fill=FACE, sw=1.6):
        return R(x, y, w, h, fill, INK, sw) + T(x + w / 2, y + (h / 2 + 5.5 if not sub else h / 2 - 2), name, 17, INK, 600, "middle") + \
            (T(x + w / 2, y + h / 2 + 15, sub, 14, INK, 400, "middle") if sub else "")

    b += [box(0, 4, 112, 36, "controllers"), P("M112,22H186"), head_(188, 22, "r"), T(149, 16, "$4016–17", 14, RED, 500, "middle"),
          box(0, 62, 112, 36, "speaker"), P("M188,80H114"), head_(112, 80, "l"),
          box(188, 0, 176, 102, "CPU: a 6502", "with sound and sprite copying", TINT, 2.4), box(480, 0, 168, 102, "PPU", "draws the picture", FACE, 2.4),
          P("M480,26H368"), head_(366, 26, "l"), T(423, 20, "NMI", 14, INK, 500, "middle"), P("M423,196V76H368"), head_(366, 76, "l"), T(430, 94, "IRQ", 14, INK, 500),
          R(696, 0, 104, 98, FACE, INK, 2), img(701, 5, 94, 88), P("M648,50H694"), head_(696, 50, "r")]
    yb = 148
    b += [R(0, yb - 5, 524, 10, RED), R(576, yb - 5, 224, 10, BLUE), P(f"M423,{yb - 12}V{yb + 12}", PAPER, 8), P(f"M423,{yb - 14}V{yb + 14}", INK, 1.5),
          T(0, yb - 11, "CPU bus: 16 address wires, 8 data", 14, RED, 600), T(800, yb - 11, "PPU bus", 14, BLUE, 600, "end")]
    st = lambda x, y0, y1, c: P(f"M{x},{y0}V{y1}", c, 4.5)
    b += [st(276, 102, yb, RED), st(504, 102, yb, RED), st(610, 102, yb, BLUE), T(497, 124, "$2000–07", 14, RED, 600, "end"),
          st(56, yb, 200, RED), box(0, 200, 112, 48, "RAM", "2,048 bytes"), T(63, 180, "$0000–07FF", 14, RED, 600),
          R(150, 188, 508, 72, TINT, INK, 2), T(160, 206, "cartridge", 14, INK, 600),
          st(276, yb, 200, RED), box(226, 200, 142, 48, "program ROM", "the game’s code"), T(283, 176, "$8000–FFFF", 14, RED, 600),
          box(392, 200, 90, 48, "mapper"), P("M392,224H372"), head_(369, 224, "l"), P("M482,224H502"), head_(505, 224, "r"),
          st(610, yb, 200, BLUE), box(506, 200, 142, 48, "character ROM", "tile shapes"), st(744, yb, 200, BLUE), box(690, 200, 110, 48, "video RAM", "2,048 bytes")]
    return (svg(800, 264, *b) + '<p style="margin-top:7px">The CPU runs the game from the cartridge, 1,789,773 cycles a second, and touches everything else through its bus. '
            f'Take <b>STA $2007</b>, bytes 8D 07 20. By the tables on this sheet it does {M_(CPU.tx("(rd(pc), rd(pc @ 1), rd(pc @ 2))") + CPU.sp(.55) + BUS(CPU.txt("$2007") + CPU.mo("!") + CPU.mi("a")))}, '
            'and the fourth cycle hands the byte in register ' + m("a") + ' to the PPU, which can put it in video RAM for the next picture. After every picture, 60 times a second, the PPU raises NMI so the game can do this safely.</p>')


# ------------------------------------------------------------------------------ the processor's equations
M_ = lambda s: CPU.math(s)
E_ = lambda s: M_(CPU.tx(s))            # an expression of model.py
A_ = lambda s: M_(CPU.sts(s)) if s else ""  # statements of model.py
LEAN = []


def ln(*names):
    """The Lean names of what stands above, for the index. {a,b}_c means a_c and b_c."""
    LEAN.append(names)
    return ""


def expand(n):
    k = re.search(r"\{([^{}]*)\}", n)
    return [y for x in k.group(1).split(",") for y in expand(n[:k.start()] + x + n[k.end():])] if k else [n]


def coverage():
    leanpy.load()
    want = {n for _, n in leanpy.DEFS} | set(leanpy.STRUCTS) | set(leanpy.ENUMS.values()) | {"BusOp", "Mem"}
    want |= {"UnoffBusInstrOk"} | set(re.findall(r"^(?:def|abbrev) ([\w?]+)", (leanpy.DIR / "Prelude.lean").read_text(), re.M))
    have = {x for g in LEAN for n in g for x in expand(n)}
    assert not want - have, f"Lean definitions named nowhere: {sorted(want - have)}"
    assert not have - want, f"named but not in Lean: {sorted(have - want)}"
    print(len(want), "Lean definitions, each named on the sheet")


def tab(rows, cls="", head=()):
    h = "<tr>" + "".join(f"<th>{c}</th>" for c in head) + "</tr>" if head else ""
    return f'<table class="t {cls}">{h}' + "".join("<tr>" + "".join(c if c.startswith("<td") else f"<td>{c}</td>" for c in r) + "</tr>" for r in rows) + "</table>"


def notation():
    d = lambda *x: tab([(m(a) if isinstance(a, str) else a[0], b) for a, b in x], "def")
    return ('<div class="two nota"><div><p>Numbers are natural numbers and nothing overflows by itself: where the machine wraps, the formula says so. Only a difference may be negative. True counts as 1, false as 0. '
            + m(r"\wedge,\vee,\oplus") + ' on numbers work bit by bit. Changes are carried out from left to right, each seeing those before it.</p>' +
            d(((M_(CPU.bar(CPU.mi("n"))),), m(r"n\bmod 256") + ", one byte"), (r"a\boxplus b", m(r"(a+b)\bmod 65536") + ", an address"),
              (r"h:\ell", M_(CPU.tx("l % 256") + CPU.mo("+") + CPU.num(256) + CPU.sp(.12) + CPU.tx("h % 256")) + ", from two bytes"),
              ((M_(CPU.tx("lo(a)") + CPU.mo(",") + CPU.sp(.3) + CPU.tx("hi(a)")),), M_(CPU.tx("a % 256") + CPU.mo(",") + CPU.sp(.3) + CPU.tx("a // 256 % 256"))),
              ((E_("sg(b)"),), E_("b if b < 128 else b - 256") + ", signed")) +
            '<p class="small">In the Lean prelude Div and Rem round toward zero, FloorDiv and Modulo down; ' + m("n/0=0") + ", " + m(r"n\bmod 0=n") + '.</p>' +
            ln("AnTT{Eq,Lt,Le,Not}", "anttCond", "listGetElem?", "int{Negative,Difference,PositivePart,NegativePart,Magnitude,Neg,Add,Sub,Mul,Div,Rem,FloorDiv,Modulo,Eqb,Leb,Ltb}", "wrap8_{add,sub}", "wrap16_{add,sub}", "u16_of", "lo8", "hi8", "signed8", "bool_to_nat") +
            '</div><div><h3>State</h3>' +
            d((r"r", m(r"(a,x,y,s,p,\mathrm{pc})") + ", the six registers"), (r"m", m(r"\mathbb{N}\to\mathbb{N}") + ", the memory; " + m("m[a]") + " is the byte at " + m("a")), (r"\sigma", m("(r,m)") + ", the whole state"),
              ((M_(CPU.mi("m") + CPU.fence("[", CPU.mi("a"), "]") + CPU.GETS + CPU.mi("v")),), "from now on " + M_(CPU.mi("m") + CPU.fence("[", CPU.mi("a"), "]") + CPU.mo("=") + CPU.bar(CPU.mi("v"))) + ", the rest as before"),
              ((M_(CPU.sub(CPU.mi("s"), CPU.mi("k"))),), M_(CPU.sub(CPU.mi("s"), CPU.num(0)) + CPU.mo("=") + CPU.mi("s") + CPU.mo(",") + CPU.sp(.5) + CPU.sub(CPU.mi("s"), CPU.row(CPU.mi("k") + CPU.mo("+") + CPU.num(1))) + CPU.mo("=") + CPU.bar(CPU.sub(CPU.mi("s"), CPU.mi("k")) + CPU.mo("+") + CPU.num(1)) +
                                                          CPU.mo(",") + CPU.sp(.5) + CPU.sub(CPU.mi("s"), CPU.row(CPU.mi("k") + CPU.mo("−") + CPU.num(1))) + CPU.mo("=") + CPU.bar(CPU.sub(CPU.mi("s"), CPU.mi("k")) + CPU.mo("+") + CPU.num(255)))),
              ((M_(CPU.sub(CPU.mi("S"), CPU.mi("k"))),), M_(CPU.num(256) + CPU.mo("+") + CPU.bar(CPU.sub(CPU.mi("s"), CPU.mi("k")))) + ", the stack’s addresses")) +

            ln("Regs", "Mem", "State", "mem_write", "stack_addr", "push_s", "pull_s") +
            '<h3>Flags</h3>' +
            f'<p class="fl">{m("p")} holds eight flags: ' + " ".join(M_(CPU.mi(f) + CPU.mo("=") + CPU.num(v)) + ("," if f != "N" else ".") for f, v in CPU.FLAG.items()) + "</p>" +
            d((r"p_F", m(r"\left\lfloor p/F\right\rfloor\bmod 2=1")),
              ((M_(CPU.mi("p") + CPU.fence("[", CPU.mi("F") + CPU.GETS + CPU.num(1), "]") + CPU.mo(",") + CPU.sp(.3) + CPU.mi("p") + CPU.fence("[", CPU.mi("F") + CPU.GETS + CPU.num(0), "]")),), m(r"p\vee F,\quad p\wedge(255-F)")),
              ((M_(CPU.tx("norm(p)")),), E_("p.set(U=1, B=0)")),
              ((M_(CPU.mi("z") + CPU.mo("⇐") + CPU.mi("w")),), M_(CPU.sts("z = w; p = p.set(Z=w % 256 == 0, N=w % 256 >= 128)"))),
              ((M_(CPU.mi("z") + CPU.mo("⇐") + CPU.mi("w") + CPU.sp(.3) + CPU.fence("[", CPU.mi("F") + CPU.GETS + CPU.mi("f"), "]")),), "the same, after " + M_(CPU.mi("p") + CPU.GETS + CPU.mi("p") + CPU.fence("[", CPU.mi("F") + CPU.GETS + CPU.mi("f"), "]"))),
              ((M_(CPU.mo("·") + CPU.mo("⇐") + CPU.mi("w")),), "only the flags")) + "</div></div>" +
            ln("FLAG_{C,Z,I,D,B,U,V,N}", "is_{zero,neg}", "flag_bit", "flag_{c,z,i,d,v,n}", "with_flag", "norm_p", "set_nz_p"))


swatch = lambda k: f'<i class="sw" style="background:{STRIPE[k]}"></i>'


HOLLOW = f'<svg class="hc" viewBox="0 0 9 9" width="9" height="9"><path d="M1.2,.8H8.2V7.8Z" fill="none" stroke="{INK}" stroke-width="1.3"/></svg>'  # not in the Lean files


def ops_():
    row = lambda t, n, b: (f'<td class="tag">{t}</td>', f'<td class="nm">{n}{HOLLOW if n in chip.EXTRA else ""}</td>', b)
    line = lambda T: tab([x for t, n, b in T for x in ([row(t, n, A_(b))] if n != "ARR" else [row(t, n, A_(b.split("; ")[0]) + ","), ("<td></td>", "<td></td>", A_(b.split("; ")[1]))])], "ops")
    mac = tab([(M_(CPU.op_name({"ADD": "add", "SUB": "sub", "CMPR": "cmp"}[k]) + CPU.fence("(", CPU.mo(",").join(CPU.name(a) for a in ar), ")")),
                M_(CPU.sts(b.split(", C=")[0] + ")")) + "&ensp;" + M_(CPU.flags(ast.parse(b).body[0].value.keywords))) for k, (ar, b) in CPU.MACRO.items()], "def mac")
    acc = tab([('<td colspan="3">For ASL, ROL, LSR, ROR,<br>' + M_(CPU.sts("v = a")) + ", then " + m("ℳ") + ", then " + M_(CPU.sts("a = v1")) + ".</td>",)], "ops")
    st = tab([row(t, n, E_(b) + (", and " + A_(CPU.TAS) if n == "TAS" else "")) for t, n, b in CPU.STORE + CPU.STORE_X], "ops")
    br = tab([row(t, n, E_(b)) for t, n, b in CPU.BRANCH], "ops")
    imp = CPU.IMP
    H = lambda f, t, k: f"<h4>{swatch(k)}{m(f)}&ensp;{t}</h4>"
    return (mac + '<div class="two opl"><div>' + H("ℛ(r,v)", "uses the byte " + m("v"), "read") + line(CPU.READ + CPU.READ_X) + '</div><div>' +
            H("ℳ(r,v)=(r,v′)", "changes a byte", "change") + line(CPU.RMW) + H("𝒲(r)", "gives the byte to store", "store") + st + '</div></div>'
            '<div class="regb"><div>' + H("ℐ(r)", "uses only registers", "registers") +
            '<div class="two tri"><div>' + line(imp[:7]) + "</div><div>" + line(imp[7:11]) + acc + "</div><div>" + line(imp[11:]) + "</div></div></div><div>" + H("β", "is it taken?", "branch") + br + "</div></div>" +
            f'<p>An operation missing from a list changes nothing there: {m("v′=v")} for {m("ℳ")}, and {m("𝒲=0")}, {m("β=0")}. The small numbers are the codes {m("ω")}; the rest are ' +
            ", ".join(f"{t} {n}" for t, n in CPU.CONTROL) + f' and 75 JAM. {HOLLOW} is not in Lean. {m("k")} differs from chip to chip and with heat; $EE and $FF are seen. {m("w_6")} is bit 6 of {m("w")}. Operations 37 to 40 store {m("𝒲(r)")} only after the address has cut it: see section 7.</p>' +
            ln("{adc,sbc}_{value,carry,overflow,p}", "overflows_s8", "cmp_{value,carry,p}", "bit_{z,v,n,p}", "{ora,and,eor,inc,dec}_value", "{asl,lsr,rol,ror}_{value,carry,p}", "branch_cond", "branch_tag", "lax_p", "sax_value", "{slo,rla,sre,rra,isc}_{value,a,p}", "dcp_{value,p}",
               "Op", "UnoffOp", "{,unoff_}op_tag", "apply_{,unoff_}{read,rmw}", "apply_imp", "store_byte", "unoff_store_byte", "is_{store,rmw}", "is_unoff_{store,rmw}", "exec_{read,rmw}_{tag,spec,unoff_spec}", "exec_imp_{tag,spec}", "store_val_{tag,spec}"))


txt_ = lambda s: f'<mtext class="op">{s}</mtext>'
W3 = 980


def grid():
    ops = facts.opcodes()
    lx, cw, ch, ty = 24, (W3 - 24) / 16, 28.4, 18
    b, kind = [], {n: k for k, L in (("read", CPU.READ + CPU.READ_X), ("store", CPU.STORE + CPU.STORE_X), ("change", CPU.RMW), ("registers", CPU.IMP), ("branch", CPU.BRANCH)) for _, n, _ in L}
    for k in range(16):
        b += [T(lx + cw * (k + .5), 13, f"{k:X}", 15, GREY, 500, "middle"), T(6, ty + ch * k + 20, f"{k:X}", 15, GREY, 500)]
    for i, (name, mode, cyc, cls) in enumerate(ops):
        x, y = lx + cw * (i % 16), ty + ch * (i // 16)
        if cls == "jam":
            b += [R(x, y, cw, ch, INK, PAPER, 1.6), T(x + 5, y + 14, name, 15.5, PAPER, 600), T(x + cw - 5, y + 25.3, cyc, 15, PAPER, 500, "end")]
            continue
        k = "read" if name == "NOP" and mode != "imp" else kind.get(name)
        b += [R(x, y, cw, ch, mix(STRIPE[k], {"registers": .55, "change": .45}.get(k, .36)) if k else FACE, PAPER, 1.6), T(x + 5, y + 14, name, 15.5, INK, 600), T(x + 5, y + 25.3, mode, 13, INK, 400), T(x + cw - 5, y + 25.3, cyc, 13, INK, 500, "end")]
        b += [P(f"M{x + cw - 11:.1f},{y + .8}H{x + cw - .8:.1f}V{y + 11}Z", "none", 0, "", INK)] if cls == "comb" else [P(f"M{x + cw - 10.5:.1f},{y + 2.3}H{x + cw - 2.3:.1f}V{y + 10.5}Z", INK, 1.2)] if cls == "out" else []
    b += [R(lx, ty, cw * 16, ch * 16, "none", INK, 1.6)]
    return ('<div class="ops2"><div>' + svg(W3, ty + ch * 16 + 1, *b) + '</div><div class="side">'
            f'<p>The instruction {m("i")} at {m(r"\mathrm{pc}")} is found by its first byte {m("d=m[\\mathrm{pc}]")}, in row {E_("d // 16")} and column {m(r"d\bmod 16")}. Each cell gives operation, mode and number of cycles; + is one more for a crossed page, and one for a taken branch.</p>'
            '<p class="key">' + "".join(f"<span>{swatch(k)}{k}</span>" for k in ("store", "change", "registers", "read", "branch")) + f'<span><i class="sw" style="background:{FACE};box-shadow:inset 0 0 0 1.5px {INK}"></i>jumps and stack</span></p>'
            f'<p>{m(r"\mathrm{decode}")} gives the 151 official instructions, and {m(r"\mathrm{decode}_u")} 52 undocumented ones, marked by a black corner. A hollow corner marks what Lean leaves out: 27 NOP, a second SBC and 13 opcodes for operations 14 to 20 and 37 to 40. The 12 black cells, JAM, stop the chip until it is reset.</p>' +
            f'<p>A mode’s code {m("μ")} is the number in its table; for the eight memory modes add 1 if the operation stores (33–40) and 2 if it changes a byte (21–32). These lists say which codes go together:</p>' +
            tab([("read", nums(CPU.SETS["is_read_mode"]), "0–12", nums(CPU.SETS["is_unoff_read_mode"]), "13"), ("store", nums(CPU.SETS["is_store_mode"]), "33–35", nums(CPU.SETS["is_unoff_store_mode"]), "36"),
                 ("change", nums(CPU.SETS["is_rmw_mode"]), "21–26", "the same", "27–32"), ("registers", "0", "0, 21–24, 41–57", "", ""), ("branch", "25", "62–69", "", ""), ("others", "26–32", "any", "", "")], "sets",
                ("", m("μ") + ", official", m("ω"), m("μ") + ", undocumented", m("ω"))) +
            f'<p>{m(r"\mathrm{ok}(μ,ω)")} holds if a row has both, {m(r"\mathrm{ok}_{\mathrm{pins}}(μ,ω)")} if {m("μ")} is not a store code or {m("ω")} is 33–35.</p></div></div>' +
            ln("Mode", "Instr", "UnoffInstr", "mk", "mk_u", "decode_row{0,1,2,3,4,5,6,7,8,9,A,B,C,D,E,F}", "decode_{official,unofficial}", "decode_rmw_{even,odd}", "decode_unoff_row{8,9,A,B}", "{,unoff_}rwm_offset", "{,unoff_}mode_tag", "{official,unoff}_{mode,op}_ok",
               "is_{official,unoff}_{opcode,exec}", "is_official_{read,store,rmw,imp,branch}", "is_{read,store,rmw}_mode", "is_unoff_{read,store,rmw}_{op,mode}", "official_pins_ok"))


def nums(s):
    return ", ".join(map(str, sorted(s)))


def memory_rows():
    """zx with zy and ax with ay, which differ only in the index register."""
    R_ = {x[0]: x for x in CPU.MEMORY}
    out = []
    for a, _, t, lets, tr, e, k, n in CPU.MEMORY:
        if a in ("zx", "ax"):
            o = R_[a[0] + "y"]
            sw = lambda z: z.replace("+ x)", "+ i)").replace("i = x", "").rstrip("; ")
            assert sw(e) == o[5].replace("+ y)", "+ i)") and sw(lets) == o[3].replace("i = y", "").rstrip("; ") and tr == o[4]
            out.append((f"{a}, {o[0]}", f"{t}, {o[2]}", sw(lets), tr, sw(e)))
        elif a not in ("zy", "ay"):
            out.append((a, t, lets.replace("; i = y", ""), tr, e))
    return out


def instructions():
    mem = [(f'<td class="nm">{a}</td>', f'<td class="tag">{t}</td>', A_(lets), M_(CPU.tx("(" + tr + ",)") + CPU.sp(.55) + CPU.mi("τ")), E_(e)) for a, t, lets, tr, e in memory_rows()]
    oth = [(f'<td class="nm">{a}</td>', f'<td class="tag">{"" if t is None else t}</td>', A_(lets), M_(CPU.tx("(" + tr + ",)")), A_(b)) for a, _, t, lets, tr, b in [("imp, acc", *CPU.OTHER[0][1:])] + CPU.OTHER[2:] + CPU.INTERRUPT]
    C_ = CPU.CROSS
    tau = tab([("ℛ", M_(CPU.tx("rd(e)")), M_(CPU.mi("r") + CPU.GETS + CPU.mi("ℛ") + CPU.fence("(", CPU.mi("r") + CPU.mo(",") + VK, ")")), swatch("read") + "read"),
               ("𝒲", M_(CPU.tx("wr(e, APPLY_W)")), M_(CPU.mi("m") + CPU.fence("[", CPU.mi("e"), "]") + CPU.GETS + CPU.name("APPLY_W")), swatch("store") + "store"),
               ("ℳ", M_(CPU.tx("rd(e)") + CPU.sp(.55) + BUS(CPU.mi("e") + CPU.mo("!") + VK) + CPU.sp(.55) + CPU.tx("wr(e, v1)")), M_(CPU.fence("(", CPU.mi("r") + CPU.mo(",") + CPU.name("v1"), ")") + CPU.GETS + CPU.mi("ℳ") + CPU.fence("(", CPU.mi("r") + CPU.mo(",") + VK, ")") + CPU.mo(",") + CPU.sp(.3) + CPU.mi("m") + CPU.fence("[", CPU.mi("e"), "]") + CPU.GETS + CPU.name("v1")), swatch("change") + "change")],
              "tau", ("operation in", "last accesses " + m("τ"), "effect", ""))
    first = f'<p>Every cycle the processor uses its bus once. It reads address {m("a")}, written {M_(CPU.tx("rd(a)"))}, or writes {m("v")} there, written {M_(CPU.tx("wr(a, v)"))}. A row gives an instruction’s accesses in order, so their count is its length in cycles, and what it does to {m("r")} and {m("m")}.</p>' + tau
    index_ = f"<p>The first eight modes find an address {m('e')}; then the operation decides the last accesses, {m('τ')}. {m(chr(92) + 'mathrm{pc}')} moves by 2, or by 3 in abs, ax and ay.</p>"
    last = (f"<p>{m('b_1=m_1[')}{E_('pc @ 1')}{m(']')} and {m('b_2=m_2[')}{E_('pc @ 2')}{m(']')} follow the opcode. In {m('m_k[a]')} the {m('k')} only records that this read is access {m('k')}, counting from 0. {M_(CPU.sup(CPU.row(CPU.fence('(', BUS(CPU.mi('a') + CPU.mo('?')), ')')), CPU.mi('κ')))} happens only if {m('κ')} holds.</p>" + f'<p>{m("v=m_k[e]")}, where {m("k")} counts the accesses before {m("τ")}. The index {m("ξ")} is {m("x")} in zx and ax, {m("y")} in zy, ay and iy. The chip adds it to the low byte first, and reads that address {m("j")} if it needs time to correct the high byte: {m("j")} is {E_(C_["j"])}, {m("χ")} is {E_(C_["X"])}, and {m("κ")} is store, change, or {m("χ")}.</p>' +
            f'<p>The last two rows happen instead of an instruction: {m("V=65530")} for NMI, 65534 for IRQ and 65532 for reset. {m("β")} is the branch test of {m("ω")}.</p>'
            f'<p>Together the tables are {m(r"\mathrm{exec}(\sigma,i)")} and {m(r"\mathrm{trace}(\sigma,i)")}; {m(r"\mathrm{step}(\sigma)=\mathrm{exec}(\sigma,\mathrm{decode}(m[\mathrm{pc}]))")}, or {m(r"\varnothing")} if there is none. In Lean, undocumented instructions have only the first table: on the second they do nothing, with an empty trace and code 0. Operations 37 to 40 store as in section 7.</p>')
    return ('<div class="memt"><div>' + tab(mem, "mode", ("mode", m("μ"), "where", "bus accesses", m("e"))) + f'<div class="how">{index_}</div></div><div>{first}</div></div>' +
            '<div class="otht">' + tab(oth, "mode oth", ("mode", m("μ"), "where", "bus accesses", "effect")) + f"<div>{last}</div></div>" +
            ln("page_crossed", "branch_target", "branch_page_crossed", "{zp,zpx,zpy,abs,abx,aby,izx,izy}_addr", "izx_ptr", "izy_base", "jmp_ind_target", "unfixed_addr", "apply_{,unoff_}mem_op", "BusOp", "{,unoff_}access_tail", "exec_{,unoff_}instr", "step_{official,unofficial}", "trace_{,unoff_}instr", "trace_{official,unofficial}",
               "cycles_{,unoff_}instr", "exec_{irq,nmi,reset}", "trace_{irq,nmi,reset}"))


BUS = lambda s: f'<mrow class="bus">{s}</mrow>'
VK = CPU.mi("v")


def chain(steps, first=1, star=None, end=True, hollow=False):
    """Steps as arrows: the bus access above, what changes below."""
    CPU.SHORT[0] = True
    out = []
    for i, (p, a) in enumerate(steps):
        done = a.rstrip().endswith("fin") and "else" not in a and "if h" not in a
        a = re.sub(r"[;\n]?\s*fin$", "", a) if done else a
        out.append(f'<span class="st">{"" if hollow else first + i}</span><span class="ar"><span class="top">{E_(p)}{"<sup>*</sup>" if star == i else ""}</span><span class="bot">{A_(a) or "&nbsp;"}</span></span>')
    CPU.SHORT[0] = False
    return '<div class="chain">' + "".join(out) + ('<span class="st end"></span>' if end else '<span class="tau">τ</span>') + "</div>"


def seq(pins, clk, first=1):
    """A chain out of (step, body) lists in which * is every step not listed."""
    n = len(clk) + first - 1
    P_, C_ = {}, dict(clk)
    for k, b in pins:
        P_.update({j: b for j in range(3)} if k == "0..2" else {k: b})
    at = lambda D, t: D.get(t, D["*"])
    star = next(i for i in reversed(range(len(clk))) if first + i not in P_)
    return chain([(at(P_, first + i), at(C_, first + i) if i < len(clk) - 1 else C_["*"]) for i in range(len(clk))], first, star if len(clk) > 1 else None)


def cycles():
    core = [("φ", "phase"), ("μ", "mode"), ("ω", "op"), ("t", "step"), (r"\ell,h", "addr_lo, addr_hi"), ("π", "ptr"), ("q", "bus_data"), ("χ", "crossed"), ("ι", "int_kind"), ("ν", "vec_nmi")]
    rowc = lambda n, tag, c: f'<div class="cr"><b>{n}</b>' + ("" if tag is None else f"<i>{tag}</i>") + f"{c}</div>"
    tg = lambda T_: " ".join("/".join(map(str, x)) if isinstance(x, tuple) else str(x) for x in T_)
    F = {f: rowc(f.replace(", ", " "), tg(tags), chain(st, end=False)) for f, (tags, st) in CPU.ADDRESS.items()}
    AC = {n: rowc(swatch(n) + n, None, chain(CPU.ACCESS[k], hollow=True)) for n, k in (("read", "read"), ("store", "store"), ("change", "rmw"))}
    sp = {n: rowc(n, t, seq(p_, c_)) for n, (t, p_, c_) in CPU.SPECIAL.items()}
    intr = rowc("interrupt", "", seq(*CPU.INT, first=0))
    jam = rowc("jam", 34, chain([(dict(CPU.JAM).get(t, dict(CPU.JAM)["*"]), "") for t in range(1, 6)], end=False).replace('<span class="tau">τ</span>', '<span class="stay">for good</span>'))
    get = rowc("fetch", None, chain([("rd(pc)", "")], first=0, end=False).replace('<span class="bot">&nbsp;', f'<span class="bot">{M_(CPU.fence("(", CPU.mi("μ") + CPU.mo(",") + CPU.mi("ω"), ")") + CPU.GETS + CPU.mi("decode") + CPU.sp(.16) + CPU.mi("d") + CPU.mo(",") + CPU.sp(.4) + CPU.sup(CPU.mi("pc"), CPU.mo("+", ' lspace="0" rspace="0"')) + CPU.mo(",") + CPU.sp(.4) + CPU.mi("φ") + CPU.GETS + CPU.op_name("exec"))}').replace('<span class="tau">τ</span>', '<span class="st">1</span>'))
    sh = rowc("SHA SHY SHX TAS", None, chain([("rd(e)", CPU.FIX_SH), ("wr(e, q)", "")], hollow=True))
    return ('<div class="three"><p>The chip never sees a whole instruction. It is an automaton with a little more state than ' + m("r") + ", its core " + m("c") + ": " + ", ".join(f"{m(a_)} <code>{b_}</code>" for a_, b_ in core) + " and the opcode.</p>"
            f'<p>Each arrow is one cycle. Above it is the bus access, <b>pins</b>. Below it is what <b>clock</b> then changes, where {m("d")} is the byte read or written, {CPU.math(CPU.sup(CPU.mi("pc"), CPU.mo("+")))} is {A_("pc = pc @ 1")}, and {CPU.math(CPU.sup(CPU.mi("s"), CPU.mo("±")))} is {m("s:=")}{CPU.math(CPU.sub(CPU.mi("s"), CPU.mo("±") + CPU.num(1)))}.</p>'
            f'<p>The numbers are {m("t")}. The square {CPU.math(CPU.END)} is the end: {m("t:=0")}, {m("φ:=")} fetch. {m(r"e=\\ell".replace(chr(92) * 2, chr(92)))} in zp, zx and zy, and {m(r"h:\\ell".replace(chr(92) * 2, chr(92)))} elsewhere; {m("ξ=y")} in zy, ay and iy, else {m("x")}. A memory mode first finds {m("e")}, then does {m("τ")}, which is a read, a store or a change.</p></div>' +
            "".join(f'<div class="crs">{"".join(q)}</div>' for q in (
                (F["zp"], F["zx, zy"], F["abs"], AC["read"], AC["store"], AC["change"]), (F["ax, ay"], F["iy"], sp["#"]), (F["ix"], sp["rel"], sp["imp, acc"]),
                (sp["ind"], sp["pull"], sp["jmp"]), (sp["jsr"], sp["rts"], sp["push"]), (intr, sp["rti"]), (get, jam, sh))) +
            f'<div class="twop"><p>In ax, ay and iy the last step before {m("τ")} does more. A read with {m("¬χ")} is already complete there: it does {A_("APPLY_Rd")} and ends. A store sets {A_("q = APPLY_W")} there first, and then writes {m("q")}. The four in the last row do as shown instead, TAS after {A_(CPU.TAS)}; but if the chip was held on that read, they too are ordinary stores.</p>'
            f'<p>At a step not shown, clock does what its last arrow does. The pins do {E_("wr(e, q)")} in the memory modes, and in the others what the arrow marked * does, but ind reads {m(chr(92) + "mathrm{pc}")} at {m("t=0")}. Lean’s clock knows the official instructions and memory modes, its {m(r"\mathrm{clock}_u")} the undocumented ones of {m(r"\mathrm{decode}_u")}; each leaves {m("c")} alone at the rest, and when jammed.</p></div>'
            '<div class="three"><p>' + f"<b>Fetch</b> also sets the opcode to {m('d')}, and {m('μ')} and {m('ω')} are codes. For brk (33) it has {m('φ:=')} interrupt, {m('ι:=')} brk and {m('ν:=0')} instead, and for JAM (34) {m('φ:=')} jammed.</p>"
            f"<p><b>Interrupt.</b> {m('ι')} is reset, nmi, irq or brk; {m('V')} is 65532 for reset, else 65530 if {m('ν')}, else 65534. In a reset each {E_('wr(a, v)')} becomes {E_('rd(a)')}, though the data pins show {m('v')}.</p>"
            f"<p><b>In Lean</b> a core that starts to fetch or to interrupt is all 0 but {m('r')}, {m('φ')}, {m('ι')} and {m('ν')}; {m('ι')} is reset unless given. A code {m('μ')} above 32 acts like pull. {m('𝒲')} and pins are shared.</p></div>" +
            ln("CpuPhase", "CpuIntKind", "Core", "core_regs", "{fetch,int,mk}_core", "core_matches", "eff_of", "sp_of", "finish{,_spec}", "eq_int_kind{,_spec}", "vector_low_{of,spec}", "{zp,zpi,abs,abi,izx,izy,special,jam}_pins{,_spec}", "{exec,int,core}_pins", "core_pins_data_exact", "zpi_idx{,_u}", "abi_idx{,_u}",
               "exec_clock_{zp,zpi,abs,abi,izx,izy}{,_spec,_unoff}", "exec_clock_special{,_spec}", "exec_clock{,_unoff}", "int_clock{,_spec}", "core_clock_{official,unoff}", "rel_target"))


def lines():
    fin = [((m(r"\text{otherwise}") if w is None else E_(w)), A_(b), {"PhInterrupt": "interrupt", "PhFetch": "fetch"}[ph], {"IKNmi": "nmi", "IKIrq": "irq", None: m("ι")}[k], m("ν") if v is None else m(str(int(v)))) for w, b, ph, k, v in CPU.FINISH]
    st = lambda k: f'<td><span class="st">{k}</span></td>' if k else "<td></td>"
    five = " Go to 5."
    return ('<div class="ints"><div><p>Inputs: rdy, reset, irq, nmi. Remembered: prev, pending, line, run_nmi, run_irq, prev_reset. Each cycle does this, in order:</p>' +
            tab([(st(1), "if " + E_(CPU.EDGE), A_(CPU.EDGE_DO) + "." + five), (st(2), "if " + E_(CPU.RDY), "Nothing: the chip is held." + five),
                 (st(3), "last arrow of an instruction", "<b>Poll:</b> " + A_(CPU.POLL)), (st(0), "but a branch, when " + E_(CPU.RELPOLL), "at " + m("t=3") + ": " + A_(CPU.POLL_OR)),
                 (st(4), "always", "The arrow of section 7, with □ as on the right"), (st(5), "always", A_(CPU.SAMPLE + "; " + CPU.LAST)),
                 (st(6), "after arrow 3 of an interrupt, if " + E_(CPU.HIJACK), A_(CPU.HIJACK_DO) + ": NMI takes over")], "sets ord", ("", "when", "what happens")) +
            "</div><div><p>At the □ of an instruction, the first line that applies chooses what comes next:</p>" + tab(fin, "sets fin", ("if", "changes", m("φ"), m("ι"), m("ν"))) +
            f"<p>At the □ of an interrupt, {A_(CPU.INT_END)}, so at least one instruction follows.</p>"
            f"<p>A poll sees {m('p')} as it was before the cycle: CLI, SEI and PLP work one instruction late, RTI at once.</p>"
            f"<p><b>Power on.</b> All is 0, but {A_(CPU.POWER)}: seven cycles later {m('s=253')} and the game starts.</p></div></div>" + timing() +
            ln("LinesState", "IntLatches", "sample_lines_spec", "poll_spec", "poll_or_spec", "FinishOutcome", "finish_decision_spec", "HijackOutcome", "hijack_spec", "rdy_halts_cycle", "rel_poll_on_step", "poll_{before,after}_p_update"))


def timing():
    """An NMI that comes in the last cycle of an instruction, as the printed chip carries it out."""
    mem = {0x8000: 0xAD, 0x8001: 0x02, 0x8002: 0x20, 0x2002: 0x40, 0x8003: 0xE8, 0x8004: 0xCA, 0xFFFA: 0x00, 0xFFFB: 0x90, 0x9000: 0x40}
    c, rise, n = dict(chip.power_on(), phase="PhFetch", pc=0x8000, s=0xFD, p=0x20), 3, 14
    L0, W, y0 = 66, 1656, 1
    cw, rows, b = (W - L0) / n, [], []
    X = lambda k: L0 + cw * k
    for k in range(n):
        o = chip.pins(c)
        new = chip.cycle(c, mem.get(o[1], 0), nmi=k >= rise)
        rows.append((c, o, new))
        mem.update({o[1]: o[2]} if o[0] == "Write" else {})
        c = new
    starts = [k for k in range(n) if rows[k][0]["step"] == 0] + [n]
    for k, j in zip(starts, starts[1:]):  # what runs
        c = rows[k][0]
        name, mode = chip.GRID[mem[c["pc"]]][:2]
        nmi = c["phase"] == "PhInterrupt"
        fill = TINT if nmi else {"LDA": mix(STRIPE["read"], .36), "INX": mix(STRIPE["registers"], .55)}.get(name, FACE)
        b += [R(X(k), y0, (j - k) * cw, 23, fill, INK, 1.4), T(X(k) + 27, y0 + 17, "NMI" if nmi else f"{name} {mode}" if name == "LDA" else name, 15.5, INK, 600)]
        b += [R(X(i) + 5, y0 + 4, 15, 15, INK) + T(X(i) + 12.5, y0 + 16, rows[i][0]["step"], 12.7, PAPER, 600, "middle") for i in range(k, j)]
    b += [T(X(i) + cw / 2, y0 + 39, f"${o[1]:04X}?" if o[0] == "Read" else f"${o[1]:04X}!{o[2]:02X}", 15, RED, 500, "middle") for i, (_, o, _) in enumerate(rows)]
    b += [T(0, y0 + 16.5, "runs", 14, GREY, 500), T(0, y0 + 39, "bus", 14, GREY, 500)]
    # an input holds through its cycle, a remembered bit changes at the end of one
    waves = [("nmi", [i >= rise for i in range(n)]), ("pending", [q[0]["nmi_pending"] for q in rows]), ("flag I", [bool(q[0]["p"] & 4) for q in rows])]
    for q, (name, v) in enumerate(waves):
        y = y0 + 61 + q * 19.5
        d = f"V{y - 13 if v[0] else y}" + "".join((f"V{y - 13 if v[i] else y}" if i and v[i] != v[i - 1] else "") + f"H{X(i + 1):.1f}" for i in range(n))
        b += [P(f"M{X(0)},{y}{d}V{y}Z", "none", 0, "", TINT), P(f"M{X(0)},{y}{d}", INK, 1.7), T(0, y, name, 14, GREY, 500)]
    for i, (c, _, new) in enumerate(rows):
        if c["phase"] == "PhExec" and new["step"] == 0:
            y = y0 + 61 + 19.5 - 6.5
            b += [f'<circle cx="{X(i + 1) - 12:.1f}" cy="{y}" r="5" fill="{RED if c["nmi_pending"] else PAPER}" stroke="{RED}" stroke-width="2"/>', T(X(i + 1) - 23, y + 4.5, "poll", 14, RED, 600, "end")]
    b = [P(f"M{X(i):.1f},{y0 + 23}V{y0 + 100}", HAIR, 1) for i in range(n + 1)] + b
    return ('<div class="wave">' + svg(W, y0 + 101, *b) + f'<p>NMI rises in the last cycle of LDA. The poll there came first and saw nothing, so INX still runs, and its poll sees {m(chr(92) + "mathrm{pending}")}. Seven cycles later the handler starts. The equations on this sheet drew this chart.</p></div>')


def diagram(w, h, nodes, arrows):
    """Objects centred at (x, y); arrows (x0, y0, x1, y1, label, label x, label y)."""
    import math
    d = []
    for x0, y0, x1, y1, *_ in arrows:
        t = math.atan2(y1 - y0, x1 - x0)
        d.append(P(f"M{x0},{y0}L{x1},{y1}", INK, 1.5))
        for k in (.42, -.42):
            d.append(P(f"M{x1},{y1}L{x1 - 13 * math.cos(t + k):.1f},{y1 - 13 * math.sin(t + k):.1f}", INK, 1.5, 'stroke-linecap="round"'))
    lab = [(x, y, s_, "node") for x, y, s_ in nodes] + [(a[5], a[6], a[4], "lab") for a in arrows if len(a) > 4]
    return f'<div class="diag" style="width:{w}px;height:{h}px">{svg(w, h, *d)}' + "".join(f'<span class="{c}" style="left:{x}px;top:{y}px">{s_}</span>' for x, y, s_, c in lab) + "</div>"


def meaning():
    e = lambda *x: "".join(eq(t) for t in x)
    sq = lambda a_, b_, c_, d_, top, bot, le, ri, w, x0: diagram(w, 142, [(x0, 24, a_), (w - x0, 24, b_), (x0, 118, c_), (w - x0, 118, d_)],
        [(x0 + 44, 24, w - x0 - 44, 24, top, w / 2, 9), (x0 + 36, 118, w - x0 - 36, 118, bot, w / 2, 134), (x0, 40, x0, 101, le, x0 - 20, 70), (w - x0, 40, w - x0, 101, ri, w - x0 + 20, 70)])
    one = sq(m("S"), m("S"), m(r"\mathrm{Core}"), m(r"\mathrm{Core}"), m(r"K(\cdot,d)"), m(r"\mathrm{clock}(\cdot,d)"), m(r"\alpha"), m(r"\alpha"), 246, 46)
    two = sq(m(r"S\times\mathrm{Mem}"), m(r"S\times\mathrm{Mem}"), m(r"\mathrm{State}"), m(r"\mathrm{State}"), m(r"\mathrm{run}_n"), m(r"\mathrm{exec}(\cdot,i)"), m(r"\rho"), m(r"\rho"), 270, 46)
    return ('<div class="tri3"><div>' + f'<p>The pins (address, data, write) are {m("(a,0,0)")} for {m("a?")} and {m("(a,v,1)")} for {m("a!v")}.</p>' +
            e(r"\mathrm{step}(c,m)=\begin{cases}(a?,\;\mathrm{clock}(c,m[a]),\;m) & \mathrm{pins}(c)=a?\\ (a!v,\;\mathrm{clock}(c,v),\;m[a:=v]) & \mathrm{pins}(c)=a!v\end{cases}",
              r"\mathrm{run}_0(c,m)=(\varepsilon,c,m),\quad \mathrm{run}_{n+1}(c,m)=(o\,O,\;c'',m'')\text{ where}",
              r"(o,c',m')=\mathrm{step}(c,m),\quad (O,c'',m'')=\mathrm{run}_n(c',m').") +
            f'<p>On real hardware a read can change things, so there is no {m("m")}. Then take a list {m(r"\delta")} of what the reads return: {m(r"m_k[a]")} becomes {m(r"\delta(k)")} everywhere, giving {m(r"\mathrm{exec}_\delta(r,i)")} and {m(r"\mathrm{trace}_\delta(r,i)")}, and cycle {m("k")} uses {m(r"\delta(k)")} for {m("m[a]")}.</p>' +
            e(r"\mathrm{legal}_{n+1}(c,m)=(\varphi=\mathrm{fetch}\Rightarrow m[\mathrm{pc}]\text{ decodes})\wedge\mathrm{legal}_n(c',m')", r"\mathrm{tail}_{n+1}(c,m)=(\varphi\neq\mathrm{fetch})\wedge\mathrm{tail}_n(c',m'),\quad \mathrm{legal}_0,\mathrm{tail}_0\text{ true}") +
            ln("bus_{addr,data,write}", "step_sys{,_unoff}", "run_cycles{,_unoff}", "{official,unoff}_for_n{,_oracle}", "no_fetch_in_tail{,_oracle,_unoff,_unoff_oracle}", "step_core_oracle{,_unoff}", "run_core_oracle{,_unoff}", "unfixed_addr_bus", "{,unoff_}{access,exec}_tail_bus", "{trace,exec,cycles}_{,unoff_}instr_bus", "exec_{nmi,irq,reset}_bus") +
            '</div><div><h3>When is a machine a 6502?</h3>' +
            f'<p>Let a machine have states {m("S")}, pins {m(r"P(s)=(a,d,w)")} for address, data and writing, and clock {m("K(s,d)")}. Let {m(r"\alpha")} find a core in each state, and let {m("Q(s)")} say its other latches are quiet. It is a 6502 if these commute:</p>'
            f'<div class="squares">{one}{two}</div>' +
            f'<p>Left, for all {m("s")} with {m("Q(s)")} and all {m("d")}, if {m("φ")} is not jammed, {m("φ=")} exec gives {m(r"\mathrm{ok}(\alpha s)")}, and {m("φ=")} fetch gives that {m("d")} decodes. Then {m("Q")} still holds, and so does ok if the new {m("φ")} is exec.</p></div><div>'
            f'<p>The pins agree too: for {m(r"o=\mathrm{pins}(\alpha s)")},</p>' + e(r"\mathrm{ok}_{\mathrm{pins}}(\alpha s)\Rightarrow a=\mathrm{addr}\,o\wedge w=\mathrm{write}\,o\wedge(w\Rightarrow d=\mathrm{data}\,o).") +
            f'<p>The exact form drops {m(r"\mathrm{ok}_{\mathrm{pins}}")}; undocumented instructions use {m(r"\mathrm{clock}_u")} and their own rows of ok. Right, {m(r"\rho(s,m)=(\mathrm{regs}(\alpha s),m)")}, {m("n=|" + chr(92) + "mathrm{trace}(" + chr(92) + "sigma,i)|")}, and run uses {m("P")} and {m("K")}. Its accesses are {m(r"\mathrm{trace}(\sigma,i)")}, and it ends quiet, in phase fetch.</p>'
            f'<p>On a bus with states {m("b")}, {m(r"\mathrm{read}(b,a)=(v,b')")} with {m("v<256")} (a bounded {m("m")} has {m("m[a]<256")} too), and {m(r"\mathrm{write}(b,a,v)=b'")}. If {m("(s_k,b_k)")} is the state after {m("k")} cycles, {m(r"\delta(k)=0")} when {m("P(s_k)")} writes, else {m(r"\mathrm{read}(b_k,a)_1")}. The same must hold with {m(r"\mathrm{trace}_\delta,\mathrm{exec}_\delta")}, without {m("m")}. A write before the last cycle is harmless, {m("H")}: it goes to the stack or puts back what was just read.</p>' +
            e(r"H(u,k,o)=H(u,k,\varepsilon)=\text{true},\quad H(u,k,a?\,O)=H((a,\delta(k)),k+1,O)",
              r"H(u,k,a!v\,O)=(256\leq a<512\vee u=(a,v))\wedge H(\varnothing,k+1,O),\quad O\neq\varepsilon") + "</div></div>" +
            ln("PinOut", "ImplRefines{Pins,Clock,Instr,PinsExact,ClockUnoff,UnoffInstr}", "step_impl{,_bus}", "run_impl_{cycles,bus}", "BusModel", "BoundedMem", "bus_after", "oracle_of_impl", "{,Unoff}BusInstrOk", "is_stack_addr", "nonfinal_writes_transient"))


# ------------------------------------------------------------------------------ the picture, the sound, the cartridge
H35 = {"0": "111101101101111", "1": "010110010010111", "2": "111001111100111", "3": "111001111001111", "4": "101101111001001", "5": "111100111001111", "6": "111100111101111", "7": "111001001001001",
       "8": "111101111101111", "9": "111101111001111", "A": "111101111101101", "B": "110101110101110", "C": "111100100100111", "D": "110101101101110", "E": "111100111100111", "F": "111100111100100"}


PPU_ = dict(vv="v", tt="t", z="z", T="T", X="X", Y="Y", n="n", u="u", w="w", x="x", y="y", c="c", s="s", a="a", b="b", d="d", o="o", r="r", q="q", i="i", H="h", ctrl="ctrl", mask="mask", io="io", buf="buf",
            VRAM="M", CHR="M", BUS="M", PAL="PAL", OAM="OAM", ww="first", VB="vbl", S0="hit", OV="over", lo="lo", hi="hi", NT="nt", AT="at", PT="pt",
            **{k + str(j): CPU.sub(CPU.mi(k.upper()), CPU.num(j)) for k in "pa" for j in (0, 1)}, SX=CPU.sub(CPU.mi("s"), CPU.mi("x")), SY=CPU.sub(CPU.mi("s"), CPU.mi("y")),
            **{k + "i": CPU.sub(CPU.mi(k), CPU.mi("i")) for k in "YTAXb"})
SND_ = dict(e="on", h="halt", h1="halt′", k="k", n0=CPU.sub(CPU.mi("n"), CPU.num(0)), half="half", start="start", g="g", D="D", V="V", loop="loop", const="const", one="one", neg="neg", P="P", R="R", on="on", mute="mute", reload="reload",
            C="C", j="j", LEN="len", NOISE="noise", RATE="rate", DUTY="duty", duty="w", E="E", s="s", p="p", l="ℓ", r="r", mode="mode", c="c", quiet="quiet", b="b", d="d", A="A", A0=CPU.sub(CPU.mi("A"), CPU.num(0)), L="L", ien="irq_on", irq="irq",
            firq="irq", inh="off", i="i", n="n", odd="odd")
BRD_ = dict(b="b", c="c", d="d", a="a", g="g", s="s", k="k", LAST="last", f0=CPU.sub(CPU.mi("f"), CPU.num(0)), sel="sel", mir="mir", ram="ram", prot="lock", latch="latch", cnt="count", reload="reload", on="on", irq="irq", ROM="ROM", SIZE="L", K="k")


@contextlib.contextmanager
def using(names):
    CPU.ALIAS.update(names)
    yield
    CPU.ALIAS.clear()


def ln_(body, per=9):
    """Statements one under the other: an `if` gets a line for each case, assignments go `per` to a line."""
    out = []

    def block(sts, ind, head=""):
        run = []

        def flush():
            nonlocal head
            for k in range(0, len(run), per):
                out.append((CPU.sp(ind) if ind else "") + head + CPU.sts(run[k:k + per]))
                head = CPU.sp(1.5) if head else ""
            run.clear()
        for st in sts:
            if type(st) is not ast.If:
                run.append(st)
                continue
            flush()
            pre = head = ""
            while True:
                block(st.body, ind, CPU.txt(pre + "if ") + CPU.tx(st.test) + CPU.txt(": "))
                if len(st.orelse) == 1 and type(st.orelse[0]) is ast.If:
                    st, pre = st.orelse[0], "else "
                    continue
                if st.orelse:
                    k = next((i for i, x in enumerate(st.orelse) if type(x) is ast.If), len(st.orelse))
                    block(st.orelse[:k], ind, CPU.txt("else "))
                    block(st.orelse[k:], ind + 1.5)
                break
        flush()
    block(ast.parse(body).body, 0)
    return "".join(f'<div class="ln">{M_(x)}</div>' for x in out)


is_ = lambda a, e: M_(CPU.tx(a) + CPU.mo("=") + CPU.tx(e))


def cases(left, rows):
    """left = { value  if condition"""
    r_ = "".join(f"<mtr><mtd>{CPU.tx(v)}</mtd><mtd>{CPU.txt('if ') + CPU.tx(w) if w else CPU.txt('otherwise')}</mtd></mtr>" for v, w in rows)
    return M_(left + CPU.mo("=") + f'<mrow><mo stretchy="true" form="prefix">{{</mo><mtable columnalign="left left">{r_}</mtable></mrow>')


def beam(W, H):
    """The 341 dots by 262 lines of a frame, to scale."""
    k, l = W / 341, H / 262
    x, y = (lambda d: d * k), (lambda n: n * l)
    z = lambda d0, d1, l0, l1, c, e="": R(x(d0), y(l0), x(d1) - x(d0), y(l1) - y(l0), c, "none", 0, e)
    b = [z(0, 341, 0, 262, FACE), z(1, 257, 0, 240, mix(STRIPE["read"], .28)), z(257, 321, 0, 240, mix(STRIPE["change"], .42)), z(321, 337, 0, 240, mix(STRIPE["read"], .28)), z(337, 341, 0, 240, TINT),
         z(0, 341, 240, 261, mix(STRIPE["registers"], .5)), z(0, 341, 261, 262, INK)]
    b += [P(f"M{x(1 + 8 * i):.2f},0V{y(240)}", PAPER, .7) for i in range(1, 32)] + [P(f"M{x(1):.2f},{y(8 * i):.2f}H{x(257):.2f}", PAPER, .7) for i in range(1, 30)]
    b += [P(f"M{x(257 + 8 * i):.2f},0V{y(240)}", PAPER, .9) for i in range(1, 8)] + [P(f"M{x(329):.2f},0V{y(240)}", PAPER, .9)]
    b += [R(0, 0, W, H, "none", INK, 1.8)]
    mid = lambda d, n, s, q=16, w=500, e="": T(x(d), y(n), s, q, INK, w, "middle", extra=e)
    plate = lambda d, n, w, h: R(x(d) - w / 2, y(n) - h / 2, w, h, PAPER, "none", 0, 'rx="4"')
    b += [plate(129, 104, 316, 132), mid(129, 82, "THE VISIBLE PICTURE", 17, 600), mid(129, 95, "256 dots on each of 240 lines", 16, 400), mid(129, 111, "every 8 dots: T, a, lo, hi", 16, 400), mid(129, 124, "of the tile after next", 16, 400)]
    b += [mid(289, 118, "sprites of the next line", 16, 500, f'transform="rotate(-90 {x(289):.1f} {y(118):.1f})"'), mid(331.5, 118, "its first two tiles", 15, 500, f'transform="rotate(-90 {x(331.5):.1f} {y(118):.1f})"')]
    b += [mid(170, 254, "VERTICAL BLANK: 20 lines in which the game may change the picture", 16, 600)]
    b += [f'<circle cx="{x(1):.1f}" cy="{y(241.5):.1f}" r="6" fill="{RED}"/>']
    for d in (1, 65, 129, 193, 257, 321, 340):
        b += [P(f"M{x(d):.1f},0v-6", INK, 1.2), T(x(d), -10, d, 13, GREY, 500, "middle")]
    for n in (0, 60, 120, 180, 240, 261):
        b += [P(f"M0,{y(n + .5):.1f}h-6", INK, 1.2), T(-9, y(n + .5) + 4.5, n, 13, GREY, 500, "end")]
    return f'<svg viewBox="-34 -24 {W + 38} {H + 26}" width="{W + 38}" height="{H + 26}">{"".join(b)}</svg>'


def picture():
    from screen import BG
    v = [[SCR.background(x, y) for x in range(256)] for y in range(240)]
    black, dim, white = (21, 21, 21), (92, 89, 85), (255, 255, 255)

    def tiles(x, y):  # each tile shows its own number, in digits 3 pixels wide
        n, i, j = f'{v[y][x]["T"]:02X}', x % 8, y % 8
        on = j in range(1, 6) and i not in (3, 7) and H35[n[i // 4]][3 * (j - 1) + i % 4] == "1"
        return (white if n != "00" else dim) if on else black

    def attr(x, y):  # each 16 x 16 area shows its palette's four colours
        return RGB[BG[4 * v[y][x]["a"] + x // 8 % 2 + 2 * (y // 8 % 2)]]
    shape = lambda x, y: ((21, 21, 21), (92, 89, 85), (170, 166, 160), (255, 255, 255))[v[y][x]["c"]]
    spr = lambda x, y: RGB[SCR.pixel(x, y)] if SCR.sprite(x, y) else black
    im = lambda w, h, u, t: f'<figure><img src="{u}" style="width:{w}px;height:{h}px"><figcaption>{t}</figcaption></figure>'
    w, h = 240, 225
    four = im(w, h, png(256, 240, tiles, 5), m("T") + "&ensp;the tile numbers") + im(w, h, png(256, 240, shape, 5), m("c") + "&ensp;the tiles’ shapes") + \
        im(w, h, png(256, 240, attr, 5), m("a") + "&ensp;a palette for every 16 × 16 dots") + im(w, h, png(48, 45, lambda x, y: spr(x + 80, y + 172), 10), m("s") + "&ensp;the sprites, enlarged")
    tv = f'<div class="tv"><img src="{SCREEN}"></div>'
    u, q_ = 34, 30.25
    pal = svg(4 * u, 16 * q_, *(R(i // 16 * u, i % 16 * q_, u, q_, "#%02x%02x%02x" % tuple(RGB[i]), PAPER, 2) for i in range(64)),
              *(T(i // 16 * u + u / 2, i % 16 * q_ + 20, f"{i:02X}", 13, "#fff" if sum(RGB[i]) < 330 else INK, 500, "middle") for i in range(64)))
    L_ = lambda *r: tab(r, "def pq")
    N_ = CPU.name
    with using(PPU_):
        xy = lambda t: M_(CPU.mo(",", ' rspace=".6em"').join(CPU.tx(q.split(" = ")[0]) + CPU.mo("=") + CPU.tx(q.split(" = ")[1]) for q in t.split("; ")))
        col1 = (f'<p>The console keeps no picture. It works out the colour of dot {m("(x,y)")} just before the beam draws it, from the PPU’s memory {m("M")}, which it reads through the cartridge.</p>' +
                L_((M_(N_("SX") + CPU.mo(",") + N_("SY")), M_(CPU.tx(C.SCROLLED[0]) + CPU.mo(",", ' rspace=".6em"') + CPU.tx(C.SCROLLED[1])) + "&ensp;scroll"),
                   (M_(CPU.mi("u") + CPU.mo(",") + CPU.mi("w")), M_(CPU.tx("(x + SX) % 512") + CPU.mo(",", ' rspace=".6em"') + CPU.tx("(y + SY) % 480"))),
                   (M_(CPU.mo(",").join(map(CPU.mi, "XYn"))), M_(CPU.mo(",", ' rspace=".6em"').join(CPU.tx(q.split(" = ")[1]) for q in C.TILE.split("; ")))),
                   (m("T"), E_(C.NAME)), (m("a"), E_(C.ATTR)), (m("b"), E_(C.PATT)), (m("c"), E_(C.SHAPE))) +
                f'<p>{m("x_k")} is bit {m("k")} of {m("x")}. Below $2000, {m("M")} is the cartridge’s tiles, and above it four screens of 32 × 30 tiles, two by two. The 2 KB of video RAM hold only two, which the cartridge’s wiring repeats.</p>')
        col2 = (f'<p>Sprite {m("i")} is four bytes of OAM: {m("Y_i,T_i,A_i,X_i")}. With {M_(CPU.mi("h") + CPU.mo("=") + CPU.tx(C.HEIGHT))}, line {m("y")} shows the first eight with {M_(CPU.num(0) + CPU.mo("≤") + CPU.tx(C.ROW) + CPU.mo("&lt;") + CPU.mi("h"))}, each at the dots {m("0\\le x-X_i<8")}.</p>' +
                L_((m("r"), E_(C.FLIP_R)), (m("q"), E_(C.FLIP_Q)), (m("b_i"), E_(C.SPR8) + "&ensp;if " + m("h=8")), ("", E_(C.SPR16) + "&ensp;if not"), (m("s_i"), E_(C.SPRITE))) +
                f'<p>Let {m("s")} be the first {m("s_i")} that is not 0, with its {m("A_i")}. Then the colour number is</p><div class="eq big">' + cases(CPU.mi("colour") + CPU.fence("(", CPU.mi("x") + CPU.mo(",") + CPU.mi("y"), ")"), C.MUX) + f'</div><p>{m(r"\mathrm{hit}")} is set where sprite 0 meets the tiles, {m(r"s_0\ne 0")}, {m(r"c\ne 0")}, {m(r"x\ne 255")}, and {m(r"\mathrm{over}")} when a line has a ninth sprite, though a fault in the chip’s search misses some and miscounts others.</p>')
        dots = [("1–256, 321–336", A_(C.SHIFT.split("; a0")[0])), ("", A_("a0" + C.SHIFT.split("; a0")[1])), ("then, " + M_(CPU.mi("dot") + CPU.mo("mod", ' lspace=".25em" rspace=".25em"') + CPU.num(8) + CPU.mo("=") + CPU.num(2)), A_(C.FETCH[0][1])), ("4", A_(C.FETCH[1][1])), ("6", A_(C.FETCH[2][1])), ("0", A_(C.FETCH[3][1])),
                ("load", A_(C.LOAD.split("; a0")[0])), ("", A_("a0" + C.LOAD.split("; a0")[1])), ("256", A_("down")), ("257", A_(C.COPYX)), ("280–304, line 261", A_(C.COPYY)), ("1, line 241", A_(C.BLANK)), ("1, line 261", A_(C.PRE))]
        half = lambda q: tab([(f'<td class="nm">{a}</td>', b) for a, b in q], "mode dot", ("at dot", "changes"))
        dot = half(dots[:6]) + half(dots[6:])
        aux = L_((m(r"\mathrm{nt}"), E_(C.NTA)), (m(r"\mathrm{at}"), E_(C.ATA)), (m(r"\mathrm{pt}"), E_(C.PTA)), (m("c"), E_(C.DOTC)), (m("a"), E_(C.DOTA)), (m(r"\mathrm{NMI}"), E_(C.NMI))) + \
            f'<div class="fn"><b>right</b><div>{ln_(C.RIGHT)}</div></div><div class="fn"><b>down</b><div>{ln_(C.DOWN)}</div></div>'
    return (f'<div class="show"><div class="four">{four}</div>{tv}<div class="pal">{pal}<p>the 64 colours</p></div><div class="beam">{beam(522, 430)}<p>One frame to scale: 341 × 262 dots, left to right, top to bottom, three in every CPU cycle. The red point is NMI.</p></div></div>'
            f'<div class="three pt3"><div>{col1}</div><div>{col2}</div><div><p>The PPU does this with two 15-bit numbers, {m("v")} and {m("t")}. Their fields are {m("X")} and {m("Y")}, 5 bits each, {m("N")}, 2 bits, and {m("y")}, 3; {m("N_0")} is across and {m("N_1")} down. {m("z")} is the fine {m("x")}.</p>{aux}</div></div>'
            f'<h3>One dot</h3><div class="two dots">{dot}</div>')


def registers():
    """The PPU's registers, as the CPU uses them while the picture is blank."""
    P5, P6 = C.PREG[5], C.PREG[6]
    a = lambda n: f'<td class="nm">{n}</td>'
    with using(PPU_):
        rows = [(a("$2000"), "ctrl", A_(C.PREG[0])), (a("$2001"), "mask", A_(C.PREG[1])), (a("$2002"), "status, read", E_(C.STATUS[0]) + "; then " + A_("VB = 0") + ", next write first"),
                (a("$2003"), "sprite address", A_(C.PREG[3])), (a("$2004"), "sprite byte", A_(C.PREG[4]) + "; read: " + E_("OAM[o]")),
                (a("$2005"), "scroll, first write", A_(P5[0].replace("; ww = 1", ""))), (a(""), "second write", A_(P5[1].replace("; ww = 0", ""))),
                (a("$2006"), "address, first write", A_(P6[0].replace("; ww = 1", ""))), (a(""), "second write", A_(P6[1].replace("; ww = 0", ""))),
                (a("$2007"), "memory", A_(C.PREG[7])), (a(""), "read", E_("buf") + "; then " + A_(C.READ7))]
        return (tab(rows, "mode reg", ("", "", "a write of " + m("d") + " changes, or a read gives")) +
                f'<p>{m(r"\mathrm{PAL}")} holds 32 of the 64 colours, four palettes for tiles and four for sprites; read through $2007 it does not wait in {m(r"\mathrm{buf}")}. '
                f'Bits 3 and 4 of mask show tiles and sprites, 1 and 2 also in the left 8 dots; bit 0 is for grey, 5 to 7 tint. The table is for a blank picture: while it is drawn, $2004 to $2007 disturb it in ways that only ratnes’ full specification gives. {m(r"\mathrm{io}")} is the last byte a register gave or got.</p>')


def sound():
    tables = lambda q: ", ".join(map(str, q))
    b = []
    for k_ in range(4):
        y, d = 17 + k_ * 17, f"M0,{17 + k_ * 17}"
        for k in range(16):
            d += f"V{y - 11 * C.DUTY[k_ * 8 + k % 8]}H{(k + 1) * 12.5}"
        b += [P(d, INK, 1.8)]
    pulse = svg(200, 72, *b)
    d = "M0,4"
    for k in range(64):
        d += f"V{67 - facts.TRI[k % 32] * 4.2:.1f}H{(k + 1) * 3.1:.1f}"
    tri = svg(200, 72, P(d, INK, 1.8))
    s_ = 1
    for _ in range(300):
        s_ = s_ >> 1 | ((s_ ^ s_ >> 1) & 1) << 14
    d = "M0,36"
    for k in range(120):
        d += f"V{4 if not s_ & 1 else 112}H{(k + 1) * 4}"
        s_ = s_ >> 1 | ((s_ ^ s_ >> 1) & 1) << 14
    noise = svg(480, 116, P(d, INK, 1.8))
    dm = svg(200, 72, P("M0,45" + "".join(f"V{45 - v_ * 1.1:.1f}H{(i + 1) * 5}" for i, v_ in enumerate((6, 12, 18, 24, 30, 24, 30, 24, 18, 12, 6, 0, -6, -12, -18, -12, -18, -12, -6, 0, 6, 0, 6, 12, 18, 24, 18, 24, 30, 24, 18, 12, 6, 0, -6, -12, -6, -12, -18, -12))), INK, 1.8))
    box = lambda t, body, pic="": f'<div class="unit"><div class="ut"><h3>{t}</h3>{pic}</div>{body}</div>'
    with using(SND_):
        out = lambda e: f'<div class="ln">{M_(CPU.mi("out") + CPU.mo("=") + CPU.tx(e))}</div>'
        list_ = lambda n, q: f'<p class="nums">{m(chr(92) + "mathrm{" + n + "}")}&ensp;{tables(q)}</p>'
        when = lambda t, x: f'<div class="wh"><i>{t}</i><div>{x}</div></div>'
        env = box("Envelope", when("quarter", ln_(C.ENV_Q)) + f'<div class="ln">{is_("E", C.ENV_OUT)}</div>')
        length = box("Length counter", when("half", ln_(C.LENGTH_H)) + when("then", ln_(C.LENGTH_END) + ln_(C.LENGTH_END2)) + when("load", ln_(C.LENGTH_LOAD)) + list_("len", C.LEN))
        sweep = box("Sweep", f'<div class="ln">{is_("R", C.SWEEP_T)}</div><div class="ln">{M_(CPU.mi("mute") + CPU.mo("=") + CPU.fence("(", CPU.tx(C.SWEEP_M), ")"))}</div>' + when("half", ln_(C.SWEEP_H[0]) + ln_(C.SWEEP_H[1])))
        pul = box("Two pulse waves", when("odd cycle", ln_(C.PULSE)) + out(C.PULSE_OUT) + f'<p class="nums">{m(chr(92) + "mathrm{duty}")}&ensp;' + " ".join("".join(map(str, C.DUTY[8 * k:8 * k + 8])) for k in range(4)) + "</p>", pulse)
        tr = box("Triangle", when("cycle", ln_(C.TRI, 1)) + when("quarter", ln_(C.TRI_Q, 1)) + out(C.TRI_OUT), tri)
        noi = box("Noise", when("cycle", ln_(C.NOISE_C, 1)) + out(C.NOISE_OUT) + list_("noise", C.NOISE), noise)
        dmc = box("Samples", when("cycle", ln_(C.DMC_C)) + when("output", ln_(C.DMC_OUT[0]) + ln_(C.DMC_OUT[1]) + ln_(C.DMC_OUT[2], 2)) + when("gets " + m("d"), "".join(map(ln_, C.DMC_GOT))) + list_("rate", C.RATE), dm)
        fr = box("Frame counter " + m("c"), tab([("7457, 22371", "quarter", "quarter"), ("14913", "quarter, half", "quarter, half"), ("29828", A_("firq = 1"), ""), ("29829", "quarter, half, " + A_("firq = 1"), ""), ("29830", A_("firq = 1 - inh; c = 0"), ""), ("37281", "", "quarter, half"), ("37282", "", A_("c = 0")), ("$4017", "", "quarter, half")], "sets", ("cycle", "4 steps", "5 steps")))
        hexr = lambda k: f'<td class="nm">{k}</td>'
        ch = [("$4000, 4", "pulse", 0), ("$4001, 5", "pulse", 1), ("$4002, 6", "pulse", 2), ("$4003, 7", "pulse", 3), ("$4008", "tri", 0), ("$400A", "tri", 2), ("$400B", "tri", 3), ("$400C", "noise", 0), ("$400E", "noise", 2), ("$400F", "noise", 3)]
        cd = [("$4010", C.AREG["dmc"][0]), ("$4011", C.AREG["dmc"][1]), ("$4012", C.AREG["dmc"][2]), ("$4013", C.AREG["dmc"][3])]
        rows = [(hexr(a), A_(C.AREG[u][k])) for a, u, k in ch] + [(hexr(a), A_(x)) for a, x in cd]
        rows += [(hexr("$4015"), "for each length counter " + m("i") + ": " + A_(C.LENGTH_ON.split("; ")[0]) + f", and if not, {m('n:=0')}, {m('k:=0')}"), (hexr("samples"), M_(CPU.mi("on") + CPU.GETS + CPU.sub(CPU.mi("d"), CPU.num(4))) + ", " + A_(C.DMC_ON.split("; R")[0])), (hexr(""), A_("R" + C.DMC_ON.split("; R")[1])),
                 (hexr("$4017"), A_(C.FRAME_W) + f"; in 3 cycles, or 4 if odd, {m('c:=0')} and 5 steps if {m('d_7')}")]
        irq_ = lambda u: CPU.sub(CPU.mi("irq"), CPU.mi(u))
        with using(dict(firq=irq_("c"), irq=irq_("d"))):
            stat = CPU.tx(C.STATUS15)
        CPU.ALIAS.update(SND_)
        rows.insert(15, (hexr("read"), M_(CPU.sub(CPU.mo("∑"), CPU.mi("i")) + CPU.sup(CPU.num(2), CPU.mi("i")) + CPU.fence("(", CPU.sub(CPU.mi("n"), CPU.mi("i")) + CPU.mo("&gt;") + CPU.num(0), ")") + CPU.mo("+") + stat) + "; then " + M_(irq_("c") + CPU.GETS + CPU.num(0))))
        regs = tab(rows[:10], "mode", ("write " + m("d") + " to", "changes")) + tab(rows[10:], "mode", ("write " + m("d") + " to", "changes"))
    say = (f'<p>Five channels each give a level, {m("p_1,p_2")} for the pulses, {m("t")} the triangle, {m("n")} noise and {m("d")} samples, and the speaker gets</p>{eq(C.MIX)}<p>Every CPU cycle moves the timers {m("C")}, then the frame counter, which now and then calls for a quarter step or a half step of the slower parts. '
           f'A timer period {m("P")} makes a pulse of {m(r"f/16(P+1)")} Hz and a triangle of {m(r"f/32(P+1)")} Hz, with {m("f")} = 1,789,773: {m("P=253")} is concert A.</p>')
    return (f'<div class="units"><div class="lead">{say}<div class="duo"><div>{pul}{sweep}</div><div>{tr}{env}</div></div></div><div>{noi.replace('"unit"', '"unit nz"', 1)}{length}</div>{dmc.replace('"unit"', '"unit dm"', 1)}</div><div class="regs">{regs}{fr}</div>')


def cart():
    with using(BRD_):
        pick = M_(CPU.sub(CPU.mi("ROM"), CPU.mi("k")) + CPU.fence("[", CPU.mi("b") + CPU.mo(",") + CPU.mi("a"), "]") + CPU.mo("=") + CPU.tx(C.PICK))
        kb = lambda n: f"{n // 1024} KB"
        rows = [(f'<td class="nm">{n} <i>{q[0]}</i></td>', A_(q[1]) or "nothing", kb(q[2]), E_(q[3]), E_(q[5])) for n, q in C.SIMPLE.items() if q[1] is not None]
        simple = tab(rows, "mode brd", ("board", "a write of " + m("d"), "size", "program bank", "tile bank"))
        c_ = lambda rows_: tab([(E_(v), "if " + E_(w) if w else "otherwise") for v, w in rows_], "def")
        one = (f"<h3>MMC1 <i>1</i></h3><p>Five writes send one number, lowest bit first. Of two in a row the second is ignored.</p>{ln_(C.MMC1_W)}{ln_(C.MMC1_5)}<p>Program bank, 16 KB, and tile bank, 4 KB:</p>" + c_(C.MMC1_PRG) + c_(C.MMC1_CHR) +
               f'<p>{m("f_0" + chr(92) + "bmod 4")} picks the screens: lower, upper, side by side, stacked.</p>')
        W = C.MMC3_W
        w3 = tab([(f'<td class="nm">{n}</td>', A_(W[k, 0]), A_(W[k, 1])) for k, n in enumerate(("$8000", "$A000", "$C000", "$E000"))], "mode", ("write at", "even address", "odd address"))
        j = lambda q: M_(CPU.mo(",", ' rspace=".5em"').join(CPU.tx(x) for x in q))
        three = (f"<h3>MMC3 <i>4</i></h3>{w3}<p>Program banks, 8 KB: {j(C.MMC3_PRG)}, the first and third exchanged if {m('sel_6')}. Tile banks, 1 KB: {j(C.MMC3_CHR[:2])}, {j(C.MMC3_CHR[2:4])}, {j(C.MMC3_CHR[4:])}, the halves exchanged if {m('sel_7')}. "
                 f"When PPU address wire 12 rises after four cycles low, about once a line:</p>{ln_(C.MMC3_IRQ[0])}{ln_(C.MMC3_IRQ[1])}")
    return (f'<div class="carts"><div><p>The CPU sees 32 KB of program and the PPU 8 KB of tiles. A cartridge has more, in banks: {pick}, for a ROM of {m("L")} bytes. Every write above $8000 goes to the mapper, which keeps bank numbers. On UxROM, CNROM and GxROM the ROM answers a write too, and {m("d")} is the ∧ of both bytes.</p>'
            f'{simple}<p>The grey number is the mapper’s, and last is the last bank’s. A tile bank has 8 KB. AxROM shows screen {m("g")} in all four places; the others are soldered to show two screens side by side, or stacked. On MMC3 {m(r"\mathrm{mir}")} is 0 for side by side and 1 for stacked; {m(r"\mathrm{ram}")} and {m(r"\mathrm{lock}")} guard extra RAM. ratnes has specifications for 19 boards, and these are seven of them.</p></div><div>{one}</div><div>{three}</div></div>')


def bus():
    t = facts.timing()
    hz = {"Ntsc": 236250000 / 11, "Pal": 212813700 / 8, "Dendy": 212813700 / 8}
    ln_n = dict(Ntsc=262, Pal=312, Dendy=312)
    fps = lambda r: hz[r] / (t[r]["ppu_div"] * (341 * ln_n[r] - (.5 if r == "Ntsc" else 0)))
    reg = tab([(f'<td class="nm">{n}</td>', f"{hz[r] / 1e6:.3f} MHz", str(t[r]["cpu_div"]), str(t[r]["ppu_div"]), str(ln_n[r]), str({"Dendy": 291}.get(r, 241)), f"{fps(r):.2f}") for n, r in (("NTSC", "Ntsc"), ("PAL", "Pal"), ("Dendy", "Dendy"))], "sets clk",
              ("", "master clock", "ticks a cycle", "a dot", "lines", "blank from", "pictures a second"))
    row = lambda a, r, w: (f'<td class="nm">{a}</td>', r, w)
    mp = tab([row("$0000–1FFF", E_("m[a]").replace("<mi>m</mi>", "<mi>RAM</mi>").replace("<mi>a</mi>", CPU.tx("a % 2048")), "the same"), row("$2000–3FFF", "PPU register " + m(r"a\bmod 8"), "the same"), row("$4000–4013", "nothing", "sound"), row("$4014", "nothing", "sprite copying"),
              row("$4015", "sound status", "sound on and off"), row("$4016–4017", "controllers 1 and 2", "strobe; frame counter"), row("$4020–FFFF", "cartridge", "cartridge")], "sets map", ("address " + m("a"), "read", "write"))
    return ('<div class="busy"><div>' + mp + f'</div><div>'
            f'<p><b>Sprite copying.</b> Writing {m("d")} to $4014 stops the CPU while bytes {m("256d+i")}, for {m("i")} from 0 to 255, go to OAM, a read and a write each: 513 cycles, or 514 if it stops on an odd one.</p>'
            f'<p><b>Controllers.</b> Writing 1, then 0, to $4016 copies the buttons into {m("s")}, lowest bit first: A, B, Select, Start, up, down, left, right. Each read gives {m("s" + chr(92) + "bmod 2")}, then {A_(C.PAD)}. Where nothing answers, a read gives the last byte on the bus.</p></div></div>' + reg + "<h3>The PPU’s registers</h3>" + registers())


def about():
    return ('<p>This is the mathematics of <b>ratnes</b>, an NES emulator with most of its parts proved in AnTT, a proof language. A program checked the formulas here: 203 opcodes against a model in Lean 4; all 256 against 936,000 published test cases and, with interrupts and reset, against ratnes’ source; picture, sound and cartridges against the AnTT, dot by dot. '
            'The definition of a correct 6502 and the speaker’s formula were set by hand. ratnes passes all 197 test programs that give a verdict on its boards.</p>')


# ------------------------------------------------------------------------------ page
def quadratic(f):
    """CFF outlines to TrueType ones: Chrome writes web fonts with CFF outlines into PDFs as Type 3."""
    from fontTools.pens.cu2quPen import Cu2QuPen
    from fontTools.pens.ttGlyphPen import TTGlyphPen
    from fontTools.ttLib import newTable
    gs, order, glyphs = f.getGlyphSet(), f.getGlyphOrder(), {}
    for n in order:
        pen = TTGlyphPen(None)
        gs[n].draw(Cu2QuPen(pen, .5, reverse_direction=True))
        glyphs[n] = pen.glyph()
    f["loca"], f["glyf"] = newTable("loca"), newTable("glyf")
    f["glyf"].glyphOrder, f["glyf"].glyphs = order, glyphs
    f["maxp"].tableVersion = 0x10000
    for k in ("maxZones", "maxTwilightPoints", "maxStorage", "maxFunctionDefs", "maxInstructionDefs", "maxStackElements", "maxSizeOfInstructions", "maxComponentElements"):
        setattr(f["maxp"], k, int(k == "maxZones"))
    f["post"].formatType, f["post"].extraNames, f["post"].mapping = 2.0, [], {}
    del f["CFF "]
    if "VORG" in f:
        del f["VORG"]
    f.sfntVersion = "\0\1\0\0"


def fonts():
    from fontTools import subset
    from fontTools.ttLib import TTFont
    faces = [("Lib", "LibertinusSerif-Regular.ttf", "normal", 400), ("Lib", "LibertinusSerif-Italic.ttf", "italic", 400),
             ("Lib", "LibertinusSerif-Bold.ttf", "normal", 700), ("Mathf", "LibertinusMath-Regular.otf", "normal", 400), ("Plex", "IBMPlexSansCondensed-Regular.ttf", "normal", 400),
             ("Plex", "IBMPlexSansCondensed-Medium.ttf", "normal", 500), ("Plex", "IBMPlexSansCondensed-SemiBold.ttf", "normal", 600), ("Any", "Anybody-ExtraExpandedBlack.ttf", "normal", 900), ("Any", "Anybody-ExpandedExtraBold.ttf", "normal", 800)]
    import html
    chars = set(html.unescape(re.sub(r"base64,[^\"']+", "", BODY))) | set(map(chr, range(32, 127)))
    chars |= {chr(k) for k in range(0x1D434, 0x1D468)} | {chr(k) for k in range(0x1D6FC, 0x1D716)} | set("ℎ′ℛℳℐ𝒲ℕℤ")  # MathML draws single letters in the math italic alphabet
    out, covered = [], set()
    for fam, fn, style, w in faces:
        f = TTFont(FONTS / fn)
        covered |= {chr(k) for k in f.getBestCmap()}
        if "CFF " in f:
            quadratic(f)
        opt = subset.Options()
        opt.layout_features = ["*"] if fam == "Mathf" else ["kern", "liga", "mark", "ccmp"]
        opt.flavor = "woff2"
        s = subset.Subsetter(opt)
        s.populate(unicodes=[ord(ch) for ch in chars])
        s.subset(f)
        f.flavor = "woff2"
        buf = io.BytesIO()
        f.save(buf)
        out.append(f"@font-face{{font-family:{fam};font-style:{style};font-weight:{w};src:url(data:font/woff2;base64,{base64.b64encode(buf.getvalue()).decode()})}}")
    missing = {ch for ch in chars - covered if ch.isprintable()}
    assert not missing, f"no font has {missing}"
    return "\n".join(out)


# The page is 36.25 x 24.25 in at 96 px: 12 px of bleed all round, cut off after printing. The border line stands
# half an inch inside the cut, so that a cut 1/4 in off, or the lip of a picture frame, does not reach it.
BLEED = 12
LINE = BLEED + 48

CSS = f"""
@page{{size:3480px 2328px;margin:0}}
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{width:3480px;height:2328px;overflow:hidden;background:{PAPER};color:{INK};-webkit-print-color-adjust:exact;print-color-adjust:exact;font-synthesis:none}}
body{{font:400 17px/1.28 Lib,Mathf;position:relative}}
svg{{display:block;overflow:visible}} math{{font-family:Mathf;font-size:1.05em}}
.box{{position:absolute;display:flex;flex-direction:column;justify-content:space-between}}
section{{flex:0 0 auto}} p{{text-wrap:pretty}}
h2{{font:900 19px/1 Any;text-transform:uppercase;display:flex;align-items:center;gap:12px;margin-bottom:10px;letter-spacing:.2px;white-space:nowrap}} h2 b{{background:{INK};color:{PAPER};min-width:29px;height:25px;padding:0 6px;display:flex;align-items:center;justify-content:center;font:900 16px/1 Any;border-radius:3px;letter-spacing:0}}
h2 s{{text-decoration:none;position:relative;top:2.2px}}
.rib{{flex:1;height:25px;display:flex;flex-direction:column;justify-content:space-between;margin-left:4px}} .rib u{{height:2.5px;background:{INK};border-radius:2px}}
#frame{{position:absolute;left:{LINE}px;top:{LINE}px;width:{3480 - 2 * LINE}px;height:{2328 - 2 * LINE}px;border:3.5px solid {INK};border-radius:26px}}
.sw{{display:inline-block;width:15px;height:15px;margin-right:8px;vertical-align:-1.5px}} .key{{display:flex;gap:26px;margin:5px 0 3px;font:500 15px Plex}}
h3{{font:800 14.5px/1.2 Any;margin:9px 0 4px}} h4{{font:400 17px/1.2 Lib;margin:7px 0 2px}} h4 math{{font-size:20px}}
.bar{{border-top:1.25px solid currentColor;padding-top:1.5px;margin:0 .06em}} .bus{{color:{RED}}} .op,mn.hex{{font-family:Plex;font-weight:500;font-size:.9em}} .end{{font-size:1.45em;line-height:0}}
.eq math{{font-size:20px}} .eq{{margin:3.5px 0}} .eq math[display=block]{{text-align:left;width:fit-content;margin:0}} mtable{{border-spacing:0}} mtd{{text-align:left!important;padding:.12em .7em .12em 0!important}}
.nb{{white-space:nowrap}} .small{{font-size:14px;line-height:1.25;margin-top:4px}} code{{font:500 .84em Plex}} a{{color:inherit;text-decoration:none}}
table{{border-collapse:collapse;width:100%}} .t td{{padding:2px 12px 2px 0;vertical-align:baseline;white-space:nowrap}} .t math{{font-size:18.5px}} .t th{{font:500 14px Plex;color:{GREY};text-align:left;padding-right:12px;white-space:nowrap}} .t th math{{font-size:15px}}
.t .nm{{font:600 16px Plex;width:1px}} .t .tag{{font:400 12.7px Plex;color:{GREY};width:1px}} sup{{font:600 14px Plex;vertical-align:super;line-height:0}}
.def td{{padding:1px 12px 1px 0}} .def td:first-child{{width:1px;padding-right:20px}}
.ops td{{padding:0 9px 0 0;line-height:20px}} .ops .tag{{width:22px;text-align:right}} .ops .nm{{width:42px}} .two{{display:grid;grid-template-columns:1fr 1fr;gap:18px}} .tri{{grid-template-columns:1fr 1.15fr 1fr!important}}
.three{{display:grid;grid-template-columns:1fr 1fr 1fr;gap:32px;margin-bottom:5px}}
.mode,.sets{{border-bottom:1.8px solid {INK}}} .mode tr,.sets tr{{border-bottom:1px solid {HAIR}}} .mode tr:first-child,.sets tr:first-child,.mode tr:last-child,.sets tr:last-child{{border-bottom:1.8px solid {INK}}} .mode td{{padding:1.2px 16px 1.2px 0}} .memt{{display:grid;grid-template-columns:1fr 540px;gap:40px;margin-bottom:4px}} .tau{{margin-bottom:3px}} table.tau td{{padding:1px 12px 1px 0}}
.sets{{margin:3px 0}} .sets td{{font:400 15px Plex;padding:.5px 10px .5px 0}} .lin math{{font-size:17.5px}} .lin td:first-child{{padding-right:12px}}
.chain{{display:inline-flex;align-items:center;white-space:nowrap}} .st{{font:600 14px/19px Plex;background:{INK};color:#fff;width:19px;height:19px;text-align:center;flex:none}} .st.end{{background:none;border:2.5px solid {INK}}} span.tau{{font:400 22px/19px Mathf;margin:0 6px}}
.ar{{display:inline-flex;flex-direction:column;align-items:center;position:relative;min-width:52px;padding:0 15px 0 9px;margin:0 3px}} .ar math{{font-size:16.5px}} .ar .top,.ar .bot{{height:22px;line-height:21px}} .ar .top{{border-bottom:1.6px solid {INK};align-self:stretch;margin:0 -15px 0 -9px;padding:0 14px 0 8px;text-align:center}} .ar::after{{content:"";position:absolute;right:1px;top:16.9px;width:8px;height:8px;border-top:1.6px solid {INK};border-right:1.6px solid {INK};transform:rotate(45deg)}}
.cr{{display:flex;align-items:center;margin:0}} .cr>b{{font:600 16px Plex;width:66px;flex:none}} .cr>i{{font:400 12.7px/1.1 Plex;color:{GREY};width:36px;flex:none}} .autom>div:first-child>.cr>i{{width:98px}} .autom{{display:grid;grid-template-columns:845px 1fr;gap:34px;margin-bottom:3px}} .accs{{display:flex;justify-content:space-between}} .accs .cr>b{{width:auto;padding-right:12px}} .accs .cr:first-child>b{{min-width:66px}} .accs .cr>i{{width:auto;padding-right:9px}} .twop{{display:grid;grid-template-columns:1fr 1fr;gap:32px;margin:3px 0 5px}} .pair{{display:flex;gap:40px;align-items:center}} .pic{{display:grid;grid-template-columns:1440px 336px;gap:30px}} .pt{{display:flex;flex-direction:column;justify-content:space-between}} 
.diag{{position:relative}} .diag span{{position:absolute;transform:translate(-50%,-50%);white-space:nowrap}} .diag .node math{{font-size:22px}} .diag .lab math{{font-size:18px}} .squares{{display:flex;justify-content:space-between;margin:2px 0}}
.show{{display:flex;justify-content:space-between;margin:4px 0 12px}} .show{{height:505px}} .four{{display:grid;grid-template-columns:240px 240px;gap:8px 13px;align-content:space-between}} figure img{{display:block;image-rendering:pixelated;outline:1.6px solid {INK};outline-offset:-1px}} figcaption{{font:400 16px/1 Lib;margin-top:5px;white-space:nowrap}} .tv{{width:546px;height:505px;background:{INK};border-radius:22px;padding:11px;align-self:start}} .tv img{{width:524px;height:483px;border-radius:12px;display:block;image-rendering:pixelated}}
.pal p{{text-align:center;font-size:16px;line-height:1;margin-top:5px}} .beam{{width:560px}} .beam p{{padding-left:34px;margin-top:5px}} .beam svg{{margin-top:0}}
.pt3{{gap:32px;grid-template-columns:612px 600px 530px;justify-content:space-between}} .pq td:first-child{{padding-right:14px}} .pq td{{padding:2px 0}} .big math{{font-size:21px}} .dots{{gap:34px}} .dots h3{{margin-top:3px}}
.fn{{display:flex;gap:12px;margin-top:3px}} .fn b{{font:500 16px/1.5 Plex;width:44px}} .ln{{margin:1.5px 0;white-space:nowrap}} .ln math{{font-size:18px}}
.units{{display:grid;grid-template-columns:800px 384px 380px;justify-content:space-between;margin:4px 0 8px}} .units>div{{display:flex;flex-direction:column;justify-content:space-between}} .units .eq{{margin:7px 0 5px}} .duo{{display:grid;grid-template-columns:388px 376px;justify-content:space-between;flex:1}} .duo>div{{display:flex;flex-direction:column;justify-content:space-between}} .nums{{font-size:15.5px;line-height:1.25;margin-top:2px}} .unit h3{{margin-top:3px}} h3 i,.nm i{{font:400 14px Plex;color:{GREY};margin-left:4px}} .ut svg{{width:158px;height:57px}} .ut{{display:flex;justify-content:space-between;align-items:center;margin-bottom:3px}} .wh{{display:flex}} .wh i{{font:400 14px/1.75 Plex;color:{GREY};width:64px;flex:none}} .nz .ut{{display:block}} .nz .ut svg{{width:384px;height:84px;margin:4px 0 6px}} .regs .unit td{{padding:2.4px 6px 2.4px 0}} .regs .mode td{{padding-top:.4px;padding-bottom:.4px}} .tri3{{display:grid;grid-template-columns:514px 528px 540px;justify-content:space-between}} .tri3>div{{display:flex;flex-direction:column;justify-content:space-between}} .tri3 h3{{margin-top:0}} .tri3 .eq math{{font-size:19px}} .tri3 .eq{{margin:2px 0}} .clk+h3{{margin-top:12px}} .regs{{display:grid;grid-template-columns:auto auto 330px;gap:28px;margin-bottom:6px}} .carts{{display:grid;grid-template-columns:640px 436px 510px;justify-content:space-between}} .carts h3{{margin-top:0}} .nota{{gap:24px;grid-template-columns:322px 454px!important}} .nota td:first-child{{padding-right:11px}} .nota td{{padding-right:0}} .nota>div:first-child td{{padding-top:4px;padding-bottom:4px}} .nota h3{{margin-top:0}} .nota table+h3{{margin-top:8px}}
.ops2{{display:grid;grid-template-columns:980px 1fr;gap:28px;margin-top:4px}} .side{{display:flex;flex-direction:column;justify-content:space-between}} .cr>b:has(.sw){{width:auto!important;padding-right:10px;white-space:nowrap}} .crs{{display:flex;justify-content:space-between;border-bottom:1px solid {HAIR};padding:5px 0}} .busy{{display:grid;grid-template-columns:390px 1fr;gap:22px}}
.otht{{display:grid;grid-template-columns:1452px 1fr;gap:28px;margin-top:6px}} .otht>div,.nota>div:first-child,.carts>div,.dm{{display:flex;flex-direction:column;justify-content:space-between}} .oth math{{font-size:17.5px!important}} .oth td{{padding-right:11px!important}} .how{{gap:30px;margin-top:6px}} .ints{{display:grid;grid-template-columns:1fr 600px;gap:34px}} .ints>div{{display:flex;flex-direction:column;justify-content:space-between}} .ord td{{font:400 17px Lib;padding:3.6px 14px 3.6px 0}} .ord td:first-child{{padding-right:8px;width:1px}} .ord math,.fin math{{font-size:17.5px}} .ord .st{{display:block}} .wave{{margin-top:8px}} .wave p{{margin-top:4px}} .stay{{font:400 17px Lib;margin-left:4px}} .hc{{display:inline-block;vertical-align:5px;margin-left:2px}} .opl{{grid-template-columns:1.09fr 1fr}} .opl .nm{{width:50px}} .regb{{display:grid;grid-template-columns:1fr 150px;gap:18px}} .flow{{display:grid;grid-template-columns:1fr 1fr;gap:34px}}
#head h1{{font:900 106px/.8 Any;text-transform:uppercase;letter-spacing:-3px;white-space:nowrap;margin-left:-5px}} .say{{display:grid;margin-top:24px}} .say p{{font-size:20px;line-height:1.28}}
#spec b{{display:block;font:900 60px/.8 Any;letter-spacing:-1.5px;margin-bottom:15px}} #spec table{{border-top:3px solid {INK}}} #spec td{{font:500 16px/1.2 Plex;padding:3.6px 0;border-bottom:1px solid {HAIR}}} #spec td+td{{text-align:right;font-weight:600}}
#plates{{transform-origin:0 0}} .idx{{font:500 12.5px/1.22 Plex;column-gap:30px}} .sign{{display:flex;justify-content:space-between}} .idx b{{font-weight:600;color:{RED}}} .idx p:not(.sign){{display:inline}}
"""
TOP, BOT = 331, 2145
X0, X1, Z = LINE + 40, 3480 - LINE - 40, .74
WL, WM, WR, GAP, SB = 812, 1826, 1658, 34, 11  # columns, and the width of one stripe
XM = X0 + WL * Z + GAP
XR = X1 - WR * Z
XS = (XM + WM * Z + XR) / 2
NUM = iter(range(1, 20))
SECT = []


RIB = '<i class="rib"><u></u><u></u><u></u><u></u></i>'  # the grooves of the console's lid


def sec(t, fn):
    """A faceplate. The Lean names met while it is made go to the index under its number."""
    k, n = len(LEAN), next(NUM)
    body = fn()
    SECT.append((n, [x for g in LEAN[k:] for x in g]))
    return f"<section><h2><b><s>{n}</s></b><s>{t}</s>{RIB}</h2>{body}</section>"


L_ = sec("The console", console) + sec("Bus, clock and registers", bus) + sec("Notation", notation) + sec("Operations", ops_)
M__ = sec("The picture", picture) + sec("One instruction", instructions) + sec("One cycle", cycles)
R_ = sec("The opcodes", grid) + sec("Interrupts and reset", lines) + sec("A correct 6502", meaning) + sec("Sound", sound) + sec("Cartridges", cart)
HH_ = (BOT - TOP) / Z
index = lambda *w: " ".join(f"<p><b>{n}</b>&nbsp;" + " ".join(re.sub(r"_(?![^{]*\})", "_<wbr>", x if len(x) < 60 else x.replace(",", ",<wbr>")) for x in ns) + "</p>" for n, ns in SECT if n in w)
IDX = index(3, 4, 6, 7).split("{asl,", 1)  # the list goes on in the next column here
IDX = IDX[0] + "</p>", "{asl," + IDX[1]
INTRO = "<p>The Nintendo Entertainment System is a processor, a picture chip, a sound generator and a cartridge, sharing one clock. This sheet is its mathematics. The processor is complete: all 256 opcodes, interrupts and reset, and its whole model in Lean, in sections 3, 4 and 6 to 10.</p>"
stripes = "".join(f'<div style="position:absolute;left:{XS + (i - 2.5) * SB:.2f}px;top:240px;width:{SB + (.3 if i < 4 else 0)}px;height:2088px;background:{c}"></div>' for i, c in enumerate(STRIPE.values()))
col_ = lambda i, x, w, b: f'<div style="position:absolute;left:{x:.1f}px;top:{TOP}px"><div class="box" id="{i}" style="position:relative;zoom:{Z};width:{w}px;height:{HH_:.1f}px">{b}</div></div>'
SPEC = [("Processor", "8-bit, 1.79 MHz"), ("Memory", "2 KB, and 2 KB for video"), ("Picture", "256 × 240 dots, 60 a second"), ("Colours", "64 numbers, 25 at once"), ("Sound", "5 channels")]
spec = "<b>1985</b><table>" + "".join(f"<tr><td>{x}</td><td>{y}</td></tr>" for x, y in SPEC) + "</table>"
BODY = f"""<div id="frame"></div>{stripes}<div style="position:absolute;left:{XS - 208:.0f}px;top:57px"><div style="zoom:.935">{art.scene(900, 340)}</div></div>
<div id="head" style="position:absolute;left:{X0}px;top:{LINE + 33}px;width:{XS - 270 - X0:.0f}px"><h1>How the NES works</h1><div class="say" style="grid-template-columns:{WL * Z:.0f}px 1fr;gap:{GAP}px">{INTRO}{about()}</div></div>
<div id="spec" style="position:absolute;left:{X1 - 400}px;top:{LINE + 34}px;width:400px">{spec}</div>
{col_("left", X0, WL, L_)}{col_("mid", XM, WM, M__)}{col_("right", XR, WR, R_)}
<div class="idx" id="index" style="position:absolute;left:{X0}px;top:{BOT + 9}px;width:{WL * Z:.0f}px"><p><b>Lean names</b> by section. Lean writes O or U, M, Ph and IK before operations, modes, phases and interrupts.</p> {IDX[0]}</div>
<div class="idx" id="index2" style="position:absolute;left:{XM:.0f}px;top:{BOT + 9}px;width:{WM * Z:.0f}px;columns:2;column-gap:{GAP}px"><p>{IDX[1]}</div>
<div class="idx" id="legal" style="position:absolute;left:{XR:.0f}px;top:{BOT + 9}px;width:{X1 - XR:.0f}px">{index(8, 9, 10)}<p class="sign"><span>NES and Nintendo Entertainment System are trademarks of Nintendo, which did not make or endorse this poster. Hardware facts: nesdev.org.</span><span>Mikola Lysenko, <a href="https://github.com/mikolalysenko/ratnes">github.com/mikolalysenko/ratnes</a></span></p></div>
"""
BODY = re.sub(r'(<mo[^>]*>(?:=|&#x0003D;|≔)</mo>(?:</mrow>)*</math>) ', r'\1', BODY)
BODY = re.sub(r'(<math(?:(?!</math>).)*</math>)([,.;:)’]+)', r'<span class="nb">\1\2</span>', BODY, flags=re.S)
coverage()
html_ = f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><title>How the NES works</title><style>{fonts()}{CSS}</style></head><body>{BODY}</body></html>'
(OUT / "poster.html").write_text(html_)
print("wrote", OUT / "poster.html", len(html_) // 1024, "KiB")
