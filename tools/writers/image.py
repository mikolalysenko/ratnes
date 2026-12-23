"""The image: PRG ROM, the MMC1's mapping, copies of code in cartridge RAM, and the opcode table.

A place is an offset: into PRG ROM, or WRAM + offset for code that runs from cartridge RAM. It is
written BB:AAAA, with $C000-$FFFF for the last 16 KiB bank and $8000-$BFFF for the others, or
wram:AAAA; tools/banked writes places the same way.

https://www.nesdev.org/wiki/MMC1
https://www.nesdev.org/wiki/INES
"""

WRAM = 512 * 1024
BANK = 0x4000

# opcode -> (name, mode, length), the 151 official ones.
OPS = {}


def _table():
    modes = {"imp": 1, "acc": 1, "imm": 2, "zp": 2, "zpx": 2, "zpy": 2, "izx": 2, "izy": 2,
             "rel": 2, "abs": 3, "abx": 3, "aby": 3, "ind": 3}
    alu = {1: "izx", 5: "zp", 9: "imm", 0xD: "abs", 0x11: "izy", 0x15: "zpx", 0x19: "aby", 0x1D: "abx"}
    rmw = {6: "zp", 0xE: "abs", 0x16: "zpx", 0x1E: "abx"}

    def put(op, name, mode):
        OPS[op] = (name, mode, modes[mode])

    for i, name in enumerate("ORA AND EOR ADC STA LDA CMP SBC".split()):
        for low, mode in alu.items():
            if (name, mode) != ("STA", "imm"):
                put(i << 5 | low, name, mode)
    for i, name in enumerate("ASL ROL LSR ROR . . DEC INC".split()):
        if name != ".":
            for low, mode in rmw.items():
                put(i << 5 | low, name, mode)
    for op, name in ((0x0A, "ASL"), (0x2A, "ROL"), (0x4A, "LSR"), (0x6A, "ROR")):
        put(op, name, "acc")
    for i, name in enumerate("BPL BMI BVC BVS BCC BCS BNE BEQ".split()):
        put(i << 5 | 0x10, name, "rel")
    single = {0x00: "BRK", 0x08: "PHP", 0x18: "CLC", 0x28: "PLP", 0x38: "SEC", 0x40: "RTI", 0x48: "PHA",
              0x58: "CLI", 0x60: "RTS", 0x68: "PLA", 0x78: "SEI", 0x88: "DEY", 0x8A: "TXA", 0x98: "TYA",
              0x9A: "TXS", 0xA8: "TAY", 0xAA: "TAX", 0xB8: "CLV", 0xBA: "TSX", 0xC8: "INY", 0xCA: "DEX",
              0xD8: "CLD", 0xE8: "INX", 0xEA: "NOP", 0xF8: "SED"}
    for op, name in single.items():
        put(op, name, "imp")
    for op, name, mode in (
            (0x20, "JSR", "abs"), (0x4C, "JMP", "abs"), (0x6C, "JMP", "ind"), (0x24, "BIT", "zp"), (0x2C, "BIT", "abs"),
            (0x84, "STY", "zp"), (0x94, "STY", "zpx"), (0x8C, "STY", "abs"),
            (0x86, "STX", "zp"), (0x96, "STX", "zpy"), (0x8E, "STX", "abs"),
            (0xA0, "LDY", "imm"), (0xA4, "LDY", "zp"), (0xB4, "LDY", "zpx"), (0xAC, "LDY", "abs"), (0xBC, "LDY", "abx"),
            (0xA2, "LDX", "imm"), (0xA6, "LDX", "zp"), (0xB6, "LDX", "zpy"), (0xAE, "LDX", "abs"), (0xBE, "LDX", "aby"),
            (0xC0, "CPY", "imm"), (0xC4, "CPY", "zp"), (0xCC, "CPY", "abs"),
            (0xE0, "CPX", "imm"), (0xE4, "CPX", "zp"), (0xEC, "CPX", "abs")):
        put(op, name, mode)


_table()
assert len(OPS) == 151

STORES = {"STA", "STX", "STY"}
MODIFY = {"ASL", "LSR", "ROL", "ROR", "INC", "DEC"}
FORMAT = {"imm": "#$%02X", "zp": "$%02X", "zpx": "$%02X,X", "zpy": "$%02X,Y", "izx": "($%02X,X)", "izy": "($%02X),Y",
          "abs": "$%04X", "abx": "$%04X,X", "aby": "$%04X,Y", "ind": "($%04X)", "rel": "$%04X", "acc": "A", "imp": ""}


class Image:
    def __init__(self, data, copies=()):
        if data[:4] != b"NES\x1a":
            raise ValueError("not an iNES image")
        self.mapper = data[6] >> 4 | data[7] & 0xF0
        if data[7] & 0x0C == 0x08:
            self.mapper |= (data[8] & 0x0F) << 8
        size = data[4] * BANK
        start = 16 + (512 if data[6] & 4 else 0)
        self.prg = data[start:start + size]
        limit = {0: 0x8000, 1: 0x40000}.get(self.mapper)
        if limit is None or not size or size > limit or size & size - 1 or len(self.prg) != size:
            raise ValueError("mapper %d with %d bytes of PRG ROM is not supported" % (self.mapper, size))
        self.banks = size // BANK
        self.copies = []
        for bank, frm, to, length in copies:
            base = bank * BANK + (frm & 0x3FFF)
            if not (0 <= bank < self.banks and base + length <= size and 0x6000 <= to and to + length <= 0x8000):
                raise ValueError("a copy lies outside PRG ROM or cartridge RAM")
            self.copies.append((to, to + length, base))

    # A mapping is (mode, bank, ram): the PRG mode 0, 2 or 3, the PRG register's bank, and whether the
    # cartridge RAM answers. None in a field means that it isn't known.
    def maps(self):
        """Every mapping that an MMC1 can have at power-on; NROM has one."""
        if self.mapper == 0:
            return [(3, 0, False)]
        return [(mode, bank, None) for mode in (3, 2, 0) for bank in range(self.banks)]

    def rom(self, m, addr):
        """The PRG offset that a CPU address from $8000 on names, or None."""
        if self.mapper == 0:
            return (addr - 0x8000) % len(self.prg)
        mode, bank, _ = m
        high = addr >= 0xC000
        if mode == 3:
            b = self.banks - 1 if high else bank
        elif mode == 2:
            b = bank if high else 0
        elif mode == 0 and bank is not None:
            b = bank & 0xE | high
        else:
            b = None
        return None if b is None else (b % self.banks) * BANK + (addr & 0x3FFF)

    def copy(self, addr):
        for lo, hi, base in self.copies:
            if lo <= addr < hi:
                return base + addr - lo
        return None

    def byte(self, m, addr):
        """The byte at a CPU address if it is in PRG ROM or in a stated copy, else None."""
        if addr >= 0x8000:
            p = self.rom(m, addr)
        else:
            p = self.copy(addr) if addr >= 0x6000 else None
        return None if p is None else self.prg[p]

    def place(self, m, addr):
        """The place of an instruction at a CPU address, or None if no known code is there."""
        if addr >= 0x8000:
            return self.rom(m, addr)
        return WRAM + addr - 0x6000 if addr >= 0x6000 and self.copy(addr) is not None else None

    def name(self, p):
        if p >= WRAM:
            return "wram:%04X" % (p - WRAM + 0x6000)
        b = p // BANK
        return "%02X:%04X" % (b, (0xC000 if b == self.banks - 1 else 0x8000) + p % BANK)

    def parse(self, text):
        """The place that BB:AAAA or wram:AAAA names."""
        b, a = text.split(":")
        a = int(a, 16)
        return WRAM + a - 0x6000 if b == "wram" else int(b, 16) * BANK + (a & 0x3FFF)

    def decode(self, m, addr):
        """(name, mode, operand, length, op) at a CPU address, or None. A branch's operand is its target."""
        op = self.byte(m, addr)
        if op is None or op not in OPS:
            return None
        name, mode, n = OPS[op]
        rest = [self.byte(m, addr + i & 0xFFFF) for i in range(1, n)]
        if None in rest:
            return None
        x = rest[0] if n == 2 else rest[0] | rest[1] << 8 if n == 3 else None
        if mode == "rel":
            x = addr + 2 + (x - 256 if x > 127 else x) & 0xFFFF
        return name, mode, x, n, op


def text(ins):
    """An instruction as an assembler writes it."""
    name, mode, x = ins[:3]
    return (name + " " + (FORMAT[mode] % x if "%" in FORMAT[mode] else FORMAT[mode])).strip()
