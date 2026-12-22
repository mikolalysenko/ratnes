"""Reads every table the poster prints out of the repository's own sources.

Nothing here is typed from memory: if a spec changes, the poster changes, and if the
sources stop agreeing with each other the build stops.
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def read(p):
    return (ROOT / p).read_text()


def antt_list(path, name):
    m = re.search(rf"^{name} = \[(.*?)\]", read(path), re.S | re.M)
    return [int(x) for x in re.findall(r"\d+", m.group(1))]


# ---- CPU ----------------------------------------------------------------------------------
def rows(name):
    src = read("crates/cpu/src/decode.rt")
    body = re.search(rf"pub const {name}: \[u8; 256\] = \[(.*?)\n\];", src, re.S).group(1)
    body = re.sub(r"//.*", "", body)
    out = re.findall(r"\w+", body)
    assert len(out) == 256, (name, len(out))
    return out


def lean_official():
    """opcode -> (Op, Mode) from the decode_row functions of Instructions.lean."""
    src = read("lean/RatnesModel/Cpu/Instructions.lean")
    out = {}
    for m in re.finditer(r"def decode_row([0-9A-F]) : Nat → Option Instr\n(.*?)\n\n(?=def)", src, re.S):
        for lo, op, mode in re.findall(r"Nat\.beq lo (\d+) with \| true => mk (\w+) (\w+)", m.group(2)):
            out[int(m.group(1), 16) * 16 + int(lo)] = (op[1:].upper(), mode)
    return out


def lean_unofficial():
    src = read("lean/RatnesModel/Cpu/Unofficial.lean")

    def table(name):
        body = re.search(rf"def {name} :.*?\n(.*?)\n\ndef", src, re.S).group(1)
        return body

    out = {}
    disp = table("decode_unofficial")
    for hi, call in re.findall(r"Nat\.beq hi (\d+) with \| true => (decode_\w+(?: U\w+)?) lo", disp):
        fn, *arg = call.split()
        for lo, op, mode in re.findall(r"Nat\.beq lo (\d+) with \| true => mk_u (\w+) (\w+)", table(fn)):
            op = arg[0] if arg else op
            out[int(hi) * 16 + int(lo)] = (op[1:].upper(), mode)
    return out


MODE = {  # decode.rt short name -> (label, cycles)
    "IMP": ("imp", "2"), "IMM": ("#", "2"),
    "ZPR": ("zp", "3"), "ZPW": ("zp", "3"), "ZPM": ("zp", "5"),
    "ZXR": ("zx", "4"), "ZXW": ("zx", "4"), "ZXM": ("zx", "6"),
    "ZYR": ("zy", "4"), "ZYW": ("zy", "4"),
    "ABR": ("abs", "4"), "ABW": ("abs", "4"), "ABM": ("abs", "6"),
    "AXR": ("ax", "4+"), "AXW": ("ax", "5"), "AXM": ("ax", "7"),
    "AYR": ("ay", "4+"), "AYW": ("ay", "5"), "AYM": ("ay", "7"),
    "IXR": ("ix", "6"), "IXW": ("ix", "6"), "IXM": ("ix", "8"),
    "IYR": ("iy", "5+"), "IYW": ("iy", "6"), "IYM": ("iy", "8"),
    "REL": ("rel", "2+"), "JMA": ("abs", "3"), "JMI": ("ind", "5"), "JSR": ("abs", "6"),
    "RTS": ("imp", "6"), "RTI": ("imp", "6"), "PSH": ("imp", "3"), "PLL": ("imp", "4"),
    "BRK": ("imp", "7"), "JAM": ("", "∞"),
}
LEANMODE = {"MImp": "imp", "MAcc": "imp", "MImm": "#", "MZp": "zp", "MZpx": "zx", "MZpy": "zy",
            "MAbs": "abs", "MAbx": "ax", "MAby": "ay", "MIzx": "ix", "MIzy": "iy", "MRel": "rel",
            "MJmpAbs": "abs", "MJmpInd": "ind", "MJsr": "abs", "MRts": "imp", "MRti": "imp",
            "MPush": "imp", "MPull": "imp", "MBrk": "imp"}


EXACT = {"MAcc": "acc", "MJmpAbs": "jmp", "MJmpInd": "ind", "MJsr": "jsr", "MRts": "rts", "MRti": "rti", "MPush": "push", "MPull": "pull", "MBrk": "brk"}


def opcodes():
    ops, modes = rows("OPCODE_OP"), rows("ADDR_MODE")
    off, un = lean_official(), lean_unofficial()
    assert (len(off), len(un), len(set(off) & set(un))) == (151, 52, 0), (len(off), len(un))
    out = []
    for i in range(256):
        name = ops[i][3:]
        label, cyc = MODE[modes[i]]
        spec = off.get(i) or un.get(i)
        if spec:  # the Lean model and the implementation must agree
            assert spec[0] == name and LEANMODE[spec[1]] == label, (hex(i), spec, name, label)
        cls = "off" if i in off else "comb" if i in un else "jam" if name == "JAM" else "out"
        out.append((name, EXACT.get(spec[1], label) if spec else label, cyc, cls))
    return out


# ---- APU ----------------------------------------------------------------------------------
DUTY = antt_list("crates/apu/specs/Pulse.antt", "duty_table")
TRI = antt_list("crates/apu/specs/Triangle.antt", "triangle_table")
assert (len(DUTY), len(TRI)) == (32, 32)


# ---- Clock, boards, palette ---------------------------------------------------------------
def timing():
    src, out = read("crates/nes/specs/Clock.antt"), {}
    for r in ("Ntsc", "Pal", "Dendy"):
        out[r] = {k: int(v) for k, v in re.findall(
            r"(\w+) = (\d+);", re.search(rf"^timing_spec {r} = record \{{(.*?)\}}", src, re.S | re.M).group(1))}
    return out


def boards():
    body = re.search(r"pub enum Board \{(.*?)\n\}", read("crates/cart/src/lib.rt"), re.S).group(1)
    return re.findall(r"^    ([A-Z]\w+)[(,]", body, re.M)


def palette():
    body = re.search(r"PALETTE_2C02: \[u32; 64\] = \[(.*?)\];", read("src/png.rt"), re.S).group(1)
    return [((v >> 16) & 255, (v >> 8) & 255, v & 255) for v in (int(x, 16) for x in re.findall(r"0x(\w{6})", body))]
