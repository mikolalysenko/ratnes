"""Minimal 6502 opcode table and effective-address helpers (stdlib only)."""
from __future__ import annotations

from typing import Dict, NamedTuple, Optional, Tuple


class OpcodeInfo(NamedTuple):
    mnemonic: str
    mode: str
    length: int
    reads: bool
    writes: bool
    rmw: bool
    is_branch: bool


# Addressing modes:
#   imp, acc, imm, zp, zpx, zpy, abs, abx, aby, ind, izx, izy, rel
_MODE_LEN: Dict[str, int] = {
    "imp": 1,
    "acc": 1,
    "imm": 2,
    "zp": 2,
    "zpx": 2,
    "zpy": 2,
    "rel": 2,
    "izx": 2,
    "izy": 2,
    "abs": 3,
    "abx": 3,
    "aby": 3,
    "ind": 3,
}

# Exact category flags derived from mnemonic.
_LOAD_READ = {
    "LDA", "LDX", "LDY", "BIT", "CMP", "CPX", "CPY",
    "AND", "ORA", "EOR", "ADC", "SBC", "NOP",
    "LAX", "ANC", "ALR", "ARR", "AXS", "LAS", "ANE", "LXA",
}
_STORE_WRITE = {"STA", "STX", "STY", "SAX", "SHA", "SHX", "SHY", "SHS"}
_RMW = {
    "ASL", "LSR", "ROL", "ROR", "INC", "DEC",
    "SLO", "RLA", "SRE", "RRA", "DCP", "ISC",
}
_BRANCH = {"BPL", "BMI", "BVC", "BVS", "BCC", "BCS", "BNE", "BEQ"}

# Complete 256-opcode table (official + unofficial 6502 mnemonics and modes).
_RAW: Tuple[Tuple[str, str], ...] = (
    # 0x00..0x0F
    ("BRK", "imp"), ("ORA", "izx"), ("KIL", "imp"), ("SLO", "izx"),
    ("NOP", "zp"),  ("ORA", "zp"),  ("ASL", "zp"),  ("SLO", "zp"),
    ("PHP", "imp"), ("ORA", "imm"), ("ASL", "acc"), ("ANC", "imm"),
    ("NOP", "abs"), ("ORA", "abs"), ("ASL", "abs"), ("SLO", "abs"),
    # 0x10..0x1F
    ("BPL", "rel"), ("ORA", "izy"), ("KIL", "imp"), ("SLO", "izy"),
    ("NOP", "zpx"), ("ORA", "zpx"), ("ASL", "zpx"), ("SLO", "zpx"),
    ("CLC", "imp"), ("ORA", "aby"), ("NOP", "imp"), ("SLO", "aby"),
    ("NOP", "abx"), ("ORA", "abx"), ("ASL", "abx"), ("SLO", "abx"),
    # 0x20..0x2F
    ("JSR", "abs"), ("AND", "izx"), ("KIL", "imp"), ("RLA", "izx"),
    ("BIT", "zp"),  ("AND", "zp"),  ("ROL", "zp"),  ("RLA", "zp"),
    ("PLP", "imp"), ("AND", "imm"), ("ROL", "acc"), ("ANC", "imm"),
    ("BIT", "abs"), ("AND", "abs"), ("ROL", "abs"), ("RLA", "abs"),
    # 0x30..0x3F
    ("BMI", "rel"), ("AND", "izy"), ("KIL", "imp"), ("RLA", "izy"),
    ("NOP", "zpx"), ("AND", "zpx"), ("ROL", "zpx"), ("RLA", "zpx"),
    ("SEC", "imp"), ("AND", "aby"), ("NOP", "imp"), ("RLA", "aby"),
    ("NOP", "abx"), ("AND", "abx"), ("ROL", "abx"), ("RLA", "abx"),
    # 0x40..0x4F
    ("RTI", "imp"), ("EOR", "izx"), ("KIL", "imp"), ("SRE", "izx"),
    ("NOP", "zp"),  ("EOR", "zp"),  ("LSR", "zp"),  ("SRE", "zp"),
    ("PHA", "imp"), ("EOR", "imm"), ("LSR", "acc"), ("ALR", "imm"),
    ("JMP", "abs"), ("EOR", "abs"), ("LSR", "abs"), ("SRE", "abs"),
    # 0x50..0x5F
    ("BVC", "rel"), ("EOR", "izy"), ("KIL", "imp"), ("SRE", "izy"),
    ("NOP", "zpx"), ("EOR", "zpx"), ("LSR", "zpx"), ("SRE", "zpx"),
    ("CLI", "imp"), ("EOR", "aby"), ("NOP", "imp"), ("SRE", "aby"),
    ("NOP", "abx"), ("EOR", "abx"), ("LSR", "abx"), ("SRE", "abx"),
    # 0x60..0x6F
    ("RTS", "imp"), ("ADC", "izx"), ("KIL", "imp"), ("RRA", "izx"),
    ("NOP", "zp"),  ("ADC", "zp"),  ("ROR", "zp"),  ("RRA", "zp"),
    ("PLA", "imp"), ("ADC", "imm"), ("ROR", "acc"), ("ARR", "imm"),
    ("JMP", "ind"), ("ADC", "abs"), ("ROR", "abs"), ("RRA", "abs"),
    # 0x70..0x7F
    ("BVS", "rel"), ("ADC", "izy"), ("KIL", "imp"), ("RRA", "izy"),
    ("NOP", "zpx"), ("ADC", "zpx"), ("ROR", "zpx"), ("RRA", "zpx"),
    ("SEI", "imp"), ("ADC", "aby"), ("NOP", "imp"), ("RRA", "aby"),
    ("NOP", "abx"), ("ADC", "abx"), ("ROR", "abx"), ("RRA", "abx"),
    # 0x80..0x8F
    ("NOP", "imm"), ("STA", "izx"), ("NOP", "imm"), ("SAX", "izx"),
    ("STY", "zp"),  ("STA", "zp"),  ("STX", "zp"),  ("SAX", "zp"),
    ("DEY", "imp"), ("NOP", "imm"), ("TXA", "imp"), ("ANE", "imm"),
    ("STY", "abs"), ("STA", "abs"), ("STX", "abs"), ("SAX", "abs"),
    # 0x90..0x9F
    ("BCC", "rel"), ("STA", "izy"), ("KIL", "imp"), ("SHA", "izy"),
    ("STY", "zpx"), ("STA", "zpx"), ("STX", "zpy"), ("SAX", "zpy"),
    ("TYA", "imp"), ("STA", "aby"), ("TXS", "imp"), ("SHS", "aby"),
    ("SHY", "abx"), ("STA", "abx"), ("SHX", "aby"), ("SHA", "aby"),
    # 0xA0..0xAF
    ("LDY", "imm"), ("LDA", "izx"), ("LDX", "imm"), ("LAX", "izx"),
    ("LDY", "zp"),  ("LDA", "zp"),  ("LDX", "zp"),  ("LAX", "zp"),
    ("TAY", "imp"), ("LDA", "imm"), ("TAX", "imp"), ("LXA", "imm"),
    ("LDY", "abs"), ("LDA", "abs"), ("LDX", "abs"), ("LAX", "abs"),
    # 0xB0..0xBF
    ("BCS", "rel"), ("LDA", "izy"), ("KIL", "imp"), ("LAX", "izy"),
    ("LDY", "zpx"), ("LDA", "zpx"), ("LDX", "zpy"), ("LAX", "zpy"),
    ("CLV", "imp"), ("LDA", "aby"), ("TSX", "imp"), ("LAS", "aby"),
    ("LDY", "abx"), ("LDA", "abx"), ("LDX", "aby"), ("LAX", "aby"),
    # 0xC0..0xCF
    ("CPY", "imm"), ("CMP", "izx"), ("NOP", "imm"), ("DCP", "izx"),
    ("CPY", "zp"),  ("CMP", "zp"),  ("DEC", "zp"),  ("DCP", "zp"),
    ("INY", "imp"), ("CMP", "imm"), ("DEX", "imp"), ("AXS", "imm"),
    ("CPY", "abs"), ("CMP", "abs"), ("DEC", "abs"), ("DCP", "abs"),
    # 0xD0..0xDF
    ("BNE", "rel"), ("CMP", "izy"), ("KIL", "imp"), ("DCP", "izy"),
    ("NOP", "zpx"), ("CMP", "zpx"), ("DEC", "zpx"), ("DCP", "zpx"),
    ("CLD", "imp"), ("CMP", "aby"), ("NOP", "imp"), ("DCP", "aby"),
    ("NOP", "abx"), ("CMP", "abx"), ("DEC", "abx"), ("DCP", "abx"),
    # 0xE0..0xEF
    ("CPX", "imm"), ("SBC", "izx"), ("NOP", "imm"), ("ISC", "izx"),
    ("CPX", "zp"),  ("SBC", "zp"),  ("INC", "zp"),  ("ISC", "zp"),
    ("INX", "imp"), ("SBC", "imm"), ("NOP", "imp"), ("SBC", "imm"),
    ("CPX", "abs"), ("SBC", "abs"), ("INC", "abs"), ("ISC", "abs"),
    # 0xF0..0xFF
    ("BEQ", "rel"), ("SBC", "izy"), ("KIL", "imp"), ("ISC", "izy"),
    ("NOP", "zpx"), ("SBC", "zpx"), ("INC", "zpx"), ("ISC", "zpx"),
    ("SED", "imp"), ("SBC", "aby"), ("NOP", "imp"), ("ISC", "aby"),
    ("NOP", "abx"), ("SBC", "abx"), ("INC", "abx"), ("ISC", "abx"),
)

OPCODES: Tuple[OpcodeInfo, ...] = tuple(
    OpcodeInfo(
        mnemonic=mnem,
        mode=mode,
        length=_MODE_LEN[mode],
        reads=(mnem in _LOAD_READ and mode not in ("imp", "acc", "imm")) or (mnem in _RMW and mode != "acc"),
        writes=(mnem in _STORE_WRITE) or (mnem in _RMW and mode != "acc"),
        rmw=(mnem in _RMW and mode != "acc"),
        is_branch=(mnem in _BRANCH),
    )
    for mnem, mode in _RAW
)

# Stack-pull instructions also read from the bus ($0100+SP).
STACK_PULL_OPS = {"PLA", "PLP", "RTS", "RTI"}


def format_insn(ops: Tuple[int, ...], pc: int) -> str:
    if not ops:
        return "?"
    info = OPCODES[ops[0]]
    mnem = info.mnemonic
    mode = info.mode
    b1 = ops[1] if len(ops) > 1 else 0
    b2 = ops[2] if len(ops) > 2 else 0
    word = b1 | (b2 << 8)
    if mode == "imp":
        return mnem
    if mode == "acc":
        return f"{mnem} A"
    if mode == "imm":
        return f"{mnem} #${b1:02X}"
    if mode == "zp":
        return f"{mnem} ${b1:02X}"
    if mode == "zpx":
        return f"{mnem} ${b1:02X},X"
    if mode == "zpy":
        return f"{mnem} ${b1:02X},Y"
    if mode == "abs":
        return f"{mnem} ${word:04X}"
    if mode == "abx":
        return f"{mnem} ${word:04X},X"
    if mode == "aby":
        return f"{mnem} ${word:04X},Y"
    if mode == "ind":
        return f"{mnem} (${word:04X})"
    if mode == "izx":
        return f"{mnem} (${b1:02X},X)"
    if mode == "izy":
        return f"{mnem} (${b1:02X}),Y"
    if mode == "rel":
        off = b1 - 256 if b1 >= 128 else b1
        target = (pc + 2 + off) & 0xFFFF
        return f"{mnem} ${target:04X}"
    return mnem


def effective_addr(
    ops: Tuple[int, ...],
    x: int,
    y: int,
    sp: int = 0xFD,
    ind_addr: Optional[int] = None,
) -> Optional[int]:
    """Compute effective bus address when determinable from opcode bytes + registers."""
    if not ops:
        return None
    info = OPCODES[ops[0]]
    mode = info.mode
    b1 = ops[1] if len(ops) > 1 else 0
    b2 = ops[2] if len(ops) > 2 else 0
    word = b1 | (b2 << 8)
    if mode == "zp":
        return b1
    if mode == "zpx":
        return (b1 + x) & 0xFF
    if mode == "zpy":
        return (b1 + y) & 0xFF
    if mode == "abs":
        return word
    if mode == "abx":
        return (word + x) & 0xFFFF
    if mode == "aby":
        return (word + y) & 0xFFFF
    if mode in ("izx", "izy", "ind"):
        return ind_addr
    if info.mnemonic in ("PLA", "PLP"):
        return 0x0100 | ((sp + 1) & 0xFF)
    return None


def classify_bus_region(addr: Optional[int]) -> str:
    """Return a concise hardware label for a CPU bus address."""
    if addr is None:
        return "unknown"
    addr &= 0xFFFF
    if addr < 0x2000:
        return "RAM"
    if addr < 0x4000:
        reg = 0x2000 | (addr & 0x07)
        names = {
            0x2000: "PPUCTRL($2000)",
            0x2001: "PPUMASK($2001)",
            0x2002: "PPUSTATUS($2002)",
            0x2003: "OAMADDR($2003)",
            0x2004: "OAMDATA($2004)",
            0x2005: "PPUSCROLL($2005)",
            0x2006: "PPUADDR($2006)",
            0x2007: "PPUDATA($2007)",
        }
        return names[reg] if addr == reg else f"{names[reg]} mirror"
    if addr == 0x4014:
        return "OAMDMA($4014)"
    if addr == 0x4015:
        return "APU_STATUS($4015)"
    if addr == 0x4016:
        return "JOY1($4016)"
    if addr == 0x4017:
        return "JOY2($4017)"
    if addr < 0x4020:
        return f"APU/IO(${addr:04X})"
    if addr < 0x6000:
        return f"open-bus/exp(${addr:04X})"
    if addr < 0x8000:
        return f"cart-RAM(${addr:04X})"
    return f"PRG-ROM(${addr:04X})"


def read_result_value(
    mnemonic: str,
    before_a: int,
    before_x: int,
    before_y: int,
    after_a: int,
    after_x: int,
    after_y: int,
) -> Optional[int]:
    """Infer the byte read from the bus for pure load instructions."""
    if mnemonic == "LDA":
        return after_a
    if mnemonic == "LDX":
        return after_x
    if mnemonic == "LDY":
        return after_y
    if mnemonic == "LAX":
        return after_a
    return None
