"""A small 6502 assembler for the test programs in this folder: the official instructions, the unofficial
ones by the names that https://www.nesdev.org/wiki/CPU_unofficial_opcodes uses, labels, and data.

    label:  lda #<expression ; comment
            sta zp / abs / abs,x / (zp),y ...
            name = expression
            .byte 1,"AB",$FF    .word label    .fill count,value    .org address    .align 256

An operand below $100 is a zero page address if its value is known when the line is read, and the instruction
has that mode. `a:` in front forces an absolute one. Expressions are Python's, with $ for hexadecimal, % for
binary at the start of a number, `<` and `>` in front for the low and high byte, and * alone for the address of
the line.
"""
import re

MODES = "imp imm zp zpx zpy abs abx aby inx iny ind rel".split()
SIZE = dict(imp=1, imm=2, zp=2, zpx=2, zpy=2, abs=3, abx=3, aby=3, inx=2, iny=2, ind=3, rel=2)


def table():
    """{name: {mode: opcode}} for all the opcodes but the twelve that stop the CPU."""
    ops = {}

    def put(name, **modes):
        ops.setdefault(name, {}).update(modes)

    for n, name in enumerate("ora and eor adc sta lda cmp sbc".split()):
        b = n << 5
        put(name, inx=b | 0x01, zp=b | 0x05, abs=b | 0x0D, iny=b | 0x11, zpx=b | 0x15, aby=b | 0x19, abx=b | 0x1D)
        if name != "sta":
            put(name, imm=b | 0x09)
    for n, name in enumerate("asl rol lsr ror".split()):
        b = n << 5
        put(name, zp=b | 0x06, imp=b | 0x0A, abs=b | 0x0E, zpx=b | 0x16, abx=b | 0x1E)
    for name, b in (("dec", 0xC0), ("inc", 0xE0)):
        put(name, zp=b | 0x06, abs=b | 0x0E, zpx=b | 0x16, abx=b | 0x1E)
    for n, name in enumerate("slo rla sre rra".split()):
        b = n << 5
        put(name, inx=b | 3, zp=b | 7, abs=b | 0xF, iny=b | 0x13, zpx=b | 0x17, aby=b | 0x1B, abx=b | 0x1F)
    for name, b in (("dcp", 0xC0), ("isc", 0xE0)):
        put(name, inx=b | 3, zp=b | 7, abs=b | 0xF, iny=b | 0x13, zpx=b | 0x17, aby=b | 0x1B, abx=b | 0x1F)
    put("stx", zp=0x86, abs=0x8E, zpy=0x96)
    put("ldx", imm=0xA2, zp=0xA6, abs=0xAE, zpy=0xB6, aby=0xBE)
    put("sty", zp=0x84, abs=0x8C, zpx=0x94)
    put("ldy", imm=0xA0, zp=0xA4, abs=0xAC, zpx=0xB4, abx=0xBC)
    put("cpy", imm=0xC0, zp=0xC4, abs=0xCC)
    put("cpx", imm=0xE0, zp=0xE4, abs=0xEC)
    put("bit", zp=0x24, abs=0x2C)
    put("jmp", abs=0x4C, ind=0x6C)
    put("jsr", abs=0x20)
    put("sax", inx=0x83, zp=0x87, abs=0x8F, zpy=0x97)
    put("lax", inx=0xA3, zp=0xA7, abs=0xAF, iny=0xB3, zpy=0xB7, aby=0xBF)
    put("sha", iny=0x93, aby=0x9F)
    put("shx", aby=0x9E)
    put("shy", abx=0x9C)
    put("shs", aby=0x9B)
    put("lae", aby=0xBB)
    for name, op in (("anc", 0x0B), ("asr", 0x4B), ("arr", 0x6B), ("ane", 0x8B), ("lxa", 0xAB), ("axs", 0xCB)):
        put(name, imm=op)
    put("nop", imp=0xEA, imm=0x80, zp=0x04, zpx=0x14, abs=0x0C, abx=0x1C)
    for name, op in zip("bpl bmi bvc bvs bcc bcs bne beq".split(), range(0x10, 0x100, 0x20)):
        put(name, rel=op)
    for item in ("brk:00 php:08 clc:18 plp:28 sec:38 rti:40 pha:48 cli:58 rts:60 pla:68 sei:78 dey:88 txa:8A tya:98"
                 " txs:9A tay:A8 tax:AA clv:B8 tsx:BA iny:C8 dex:CA cld:D8 inx:E8 sed:F8").split():
        name, op = item.split(":")
        put(name, imp=int(op, 16))
    return ops


OPS = table()


class Unknown(Exception):
    pass


class Names(dict):
    def __missing__(self, name):
        raise Unknown(name)


def value(text, names, here):
    text = text.strip()
    if text[:1] in "<>":
        v = value(text[1:], names, here)
        return v & 0xFF if text[0] == "<" else v >> 8 & 0xFF
    code = re.sub(r"\$([0-9A-Fa-f]+)", r"0x\1", text)
    code = re.sub(r"(?<![\w)])%([01]+)", r"0b\1", code)
    code = re.sub(r"(^|[-+(,])\s*\*", r"\1 here_", code)
    names["here_"] = here
    try:
        return eval(code, {"__builtins__": {}}, names)
    except Unknown:
        raise
    except Exception as error:
        raise ValueError("can't read %r: %s" % (text, error))


def operand(text):
    """The modes that an operand's shape allows, the smaller one first, and its expression."""
    t = text.strip()
    low = t.lower().replace(" ", "")
    if not t or low == "a":
        return ["imp"], ""
    if t[0] == "#":
        return ["imm"], t[1:]
    if low.startswith("(") and low.endswith(",x)"):
        return ["inx"], t[1:t.rindex(",")]
    if low.startswith("(") and low.endswith("),y"):
        return ["iny"], t[1:t.rindex(")")]
    if low.startswith("(") and low.endswith(")"):
        return ["ind"], t[1:-1]
    wide = low.startswith("a:")
    if wide:
        t = t.strip()[2:]
    for end, modes in ((",x", ["zpx", "abx"]), (",y", ["zpy", "aby"])):
        if low.endswith(end):
            return modes[1:] if wide else modes, t[: t.rindex(",")]
    return (["abs"] if wide else ["zp", "abs"]), t


def assemble(source, origin=0x8000, names=None):
    """The bytes from `origin` on, and the names. Two passes, so a label may be used before its line."""
    names = Names(names or {})
    sizes = {}
    for last in (False, True):
        out, at = bytearray(), origin

        def know(text):
            try:
                return value(text, names, at)
            except Unknown:
                if last:
                    raise ValueError("line %d: unknown name in %r" % (number, text))
                return None

        for number, line in enumerate(source.split("\n"), 1):
            line = line.split(";")[0].rstrip()
            m = re.match(r"\s*([A-Za-z_]\w*)\s*=\s*(.+)", line)
            if m:
                got = know(m[2])
                if got is not None:
                    names[m[1]] = got
                continue
            m = re.match(r"\s*([A-Za-z_]\w*):(?!\S*,)(.*)", line)
            if m:
                if last and names.get(m[1]) != at:
                    raise ValueError("line %d: %s moved" % (number, m[1]))
                if not last and m[1] in names:
                    raise ValueError("line %d: %s is there twice" % (number, m[1]))
                names[m[1]] = at
                line = m[2]
            words = line.split(None, 1)
            if not words:
                continue
            op, rest = words[0].lower(), words[1] if len(words) > 1 else ""
            made = b""
            if op == ".byte":
                for v in re.findall(r'"[^"]*"|[^",][^,]*', rest):
                    made += v[1:-1].encode("ascii") if v[0] == '"' else bytes([(know(v) or 0) & 0xFF])
            elif op == ".word":
                made = b"".join(((know(v) or 0) & 0xFFFF).to_bytes(2, "little") for v in rest.split(","))
            elif op in (".fill", ".org", ".align"):
                args = [value(v, names, at) for v in rest.split(",")]
                count = args[0] if op == ".fill" else args[0] - at if op == ".org" else -at % args[0]
                if count < 0:
                    raise ValueError("line %d: %s is %d bytes too late" % (number, line.strip(), -count))
                made = bytes([args[1] if len(args) > 1 else 0xEA]) * count
            elif op in OPS:
                modes, text = operand(rest)
                have = OPS[op]
                if "rel" in have:
                    v = know(text)
                    v = 0 if v is None else v - at - 2
                    if not -128 <= v <= 127:
                        raise ValueError("line %d: %s is %d bytes away" % (number, text, v))
                    made = bytes([have["rel"], v & 0xFF])
                else:
                    v = know(text) if text else 0
                    fit = [m for m in modes if m in have]
                    if not fit:
                        raise ValueError("line %d: %s has no such mode: %s" % (number, op, rest))
                    small = v is not None and v < 0x100
                    mode = sizes.setdefault(number, fit[0] if len(fit) == 1 or small else fit[1])
                    size = SIZE[mode]
                    if last and not -128 <= v < 1 << 8 * (size - 1) and size > 1:
                        raise ValueError("line %d: %s doesn't fit" % (number, rest))
                    made = bytes([have[mode]]) + ((v or 0) & (1 << 8 * (size - 1)) - 1).to_bytes(size - 1, "little")
            else:
                raise ValueError("line %d: what is %r?" % (number, line))
            out += made
            at += len(made)
    return bytes(out), names


def rom(prg, chr_rom=bytes(8192), vertical=True):
    """An NROM image. Such a board has no RAM of its own, and its header says so."""
    assert len(prg) in (16384, 32768) and len(chr_rom) == 8192
    head = bytes([0x4E, 0x45, 0x53, 0x1A, len(prg) >> 14, 1, int(vertical), 0x08]) + bytes(8)
    return head + prg + chr_rom
