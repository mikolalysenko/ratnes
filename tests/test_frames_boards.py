"""Boards with their registers at odd moments. A frame that nobody watches runs in blocks, on maps of where the
board puts its memory (crates/quick/src/pages.rt, look.rt) and past the board's own counter, for as long as that
certainly leaves the interrupt line alone. A frame that is watched runs cycle by cycle. Both have to give the
same pictures and the same sound, and leave the same console.

One program goes with all the boards. It is in every bank of 8 KiB, at $FC00 while the bank is the last of the
four, so that it doesn't matter which one is there. The rest of a bank is noise, and so is pattern memory: a page
in the wrong place gives other numbers and another picture.
https://www.nesdev.org/wiki/Mapper"""
import os
import random
import tempfile
import unittest

from harness import ratnes

BNE, BEQ, BPL = 0xD0, 0xF0, 0x10
CODE = 0x1C00                             # where the program begins in a bank
NUMBER = [0x20, 0x00, 0xFC]               # JSR $FC00: A = the next number
ANYTHING = (0x00, 0xFF, 0x00)
BANK_CALLS = 0x1BF0                       # there each bank has LDA #its number; RTS


def skip(branch, code):
    """The code, or the branch over it."""
    assert len(code) < 128
    return [branch, len(code)] + code


def again(branch, code):
    """The code, for as long as the branch goes back."""
    assert len(code) < 126
    return code + [branch, 0xFE - len(code)]


def one_in(count, code):
    """The code once in `count` times, a power of two."""
    return NUMBER + [0x29, count - 1] + skip(BNE, code)   # AND #count-1


def store(value, address):
    return [0xA9, value, 0x8D, address & 0xFF, address >> 8]


# A = A EOR $10; $10 = A, but never 0: what was read decides about everything after it.
MIX = [0x45, 0x10] + skip(BNE, [0xA9, 0x5D]) + [0x85, 0x10]


def number_code():
    """Five steps of a shift register of 16 bits."""
    return [
        0xA0, 0x05,                          # LDY #5
        0x46, 0x11, 0x66, 0x10,              # LSR $11; ROR $10
        0x90, 0x06,                          # BCC
        0xA5, 0x11, 0x49, 0xB4, 0x85, 0x11,  # $11 ^= $B4
        0x88, 0xD0, 0xF1,                    # DEY; BNE
        0xA5, 0x10, 0x60,                    # LDA $10; RTS
    ]


# Some cycles, by X. The second time it runs in RAM. There a block ends eight cycles or more before the board's
# counter does, and the cycles after it go one by one, with the picture chip left behind, for as long as the line
# is certain (crates/quick/src/apart.rt). One that is taken for certain too long is seen by the instruction that
# it is the last but one of. (The processor sees the line as it was before the board's clock of the same cycle, so
# that the first cycle after the certain ones is right too.)
# https://www.nesdev.org/wiki/CPU_interrupts
IN_RAM = 0x0500
WAIT = again(BNE, [0xE6, 0x12, 0xBD, 0x80, 0x03, 0xEA, 0x1E, 0x00, 0x04, 0xCA])


def start_code(loop, wait, first=()):
    """`first` is what a board needs before anything else."""
    fill = NUMBER + [0x9D, 0x00, 0x02]       # STA $0200,X
    return (
        [0x78, 0xD8, 0xA2, 0xFF, 0x9A]       # SEI; CLD; LDX #$FF; TXS
        + list(first)
        + [0xA9, 0x5D, 0x85, 0x10, 0xA9, 0xC3, 0x85, 0x11]        # the first number
        + [0xA9, 0x00, 0x85, 0x13, 0x85, 0x14, 0x85, 0x15, 0x85, 0x16, 0x85, 0x02]
        + store(0x40, 0x4017) + store(0x0F, 0x4015)               # no interrupts from the frame counter
        + [0xA2, 0x00] + again(BNE, fill + [0xE8])                # page 2, for the sprites
        + [0xA2, len(WAIT)] + again(BPL, [0xBD, wait & 0xFF, wait >> 8, 0x9D, IN_RAM & 0xFF, IN_RAM >> 8, 0xCA])
        # 12 KiB at $0000: pattern RAM if there is some, and tiles.
        + [0xA9, 0x80, 0x85, 0x03, 0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20, 0xA8, 0xA2, 0x30]
        + again(BNE, again(BNE, [0xB1, 0x02, 0x8D, 0x07, 0x20, 0xC8])   # LDA ($02),Y; STA $2007; INY
            + [0xE6, 0x03] + [0xA5, 0x03, 0x09, 0x80, 0x85, 0x03, 0xCA])
        + store(0x3F, 0x2006) + store(0x00, 0x2006) + [0xA2, 0x20]      # colours
        + again(BNE, NUMBER + [0x8D, 0x07, 0x20, 0xCA])
        + store(0x80, 0x2000) + store(0x1E, 0x2001)
        + [0x58, 0x4C, loop & 0xFF, loop >> 8]                    # CLI; JMP
    )


def loop_code(loop, tables, jump, calls=(0x60, 0x80), more=()):
    """`calls` are the free bits and the others of the page with the bank that code is run in. `more` is what
    one board needs besides."""
    def table(n, op):
        at = tables + 32 * n
        return [op, at & 0xFF, at >> 8]      # one of the five tables, by X
    LDA, AND, ORA = 0xBD, 0x3D, 0x1D
    return (
        # What came before counts too, or the numbers would soon come round again: INC $16, and with it and the
        # number of frames into $10 and $11.
        [0xE6, 0x16, 0xA5, 0x16] + MIX + [0xA5, 0x14, 0x45, 0x11, 0x85, 0x11]
        # A register of the board, by one of 32 lines of the table: its address, which of the address's low
        # bits are free, and which of the value's are, and the others.
        + NUMBER + [0x29, 0x1F, 0xAA]          # TAX
        + table(1, LDA) + [0x85, 0x01]
        + NUMBER + table(2, AND) + table(0, ORA) + [0x85, 0x00]
        + NUMBER + table(3, AND) + table(4, ORA)
        + [0xA0, 0x00, 0x91, 0x00]           # LDY #0; STA ($00),Y
        # A byte of the program's memory.
        + NUMBER + [0x85, 0x02] + NUMBER + [0x09, 0x80, 0x85, 0x03, 0xA0, 0x00, 0xB1, 0x02] + MIX
        # Code in one of the four banks.
        + NUMBER + [0x29, calls[0], 0x09, calls[1] | BANK_CALLS >> 8, 0x85, 0x03, 0xA9, BANK_CALLS & 0xFF, 0x85, 0x02]
        + [0x20, jump & 0xFF, jump >> 8] + MIX
        # A byte at $6000 to $7FFF, and another one there.
        + NUMBER + [0x85, 0x02] + NUMBER + [0x29, 0x1F, 0x09, 0x60, 0x85, 0x03, 0xA0, 0x00, 0xB1, 0x02] + MIX
        + one_in(2, NUMBER + [0xA0, 0x00, 0x91, 0x02])
        # A byte at $5000 to $5FFF.
        + one_in(4, NUMBER + [0x29, 0x0F, 0x09, 0x50, 0x85, 0x03, 0xA0, 0x00, 0xB1, 0x02] + MIX)
        # A byte at $4800 to $4FFF, $5000, $5800 or $6000, where the Namco 163 has a port that a read moves on.
        + one_in(4, NUMBER + [0x29, 0x18, 0x18, 0x69, 0x48, 0x85, 0x03, 0xA0, 0x00, 0xB1, 0x02] + MIX)
        + list(more)
        # The picture: which tables, where from, and what is shown of it.
        + one_in(4, NUMBER + [0x29, 0x3B, 0x09, 0x80, 0x8D, 0x00, 0x20])
        + one_in(4, NUMBER + [0x8D, 0x05, 0x20] + NUMBER + [0x8D, 0x05, 0x20])
        + [0xA9, 0x1E] + one_in(8, NUMBER + [0x29, 0x1E]) + [0x8D, 0x01, 0x20]
        + one_in(16, NUMBER + [0x8D, 0x06, 0x20] + NUMBER + [0x8D, 0x06, 0x20])
        + one_in(8, NUMBER + [0x8D, 0x07, 0x20])
        + one_in(8, store(0x02, 0x4014))
        + NUMBER + [0x29, 0x0F, 0xAA] + NUMBER + [0x9D, 0x00, 0x40]     # $4000-$400F
        + NUMBER + [0x29, 0x3F, 0xAA] + WAIT
        + NUMBER + [0x29, 0x3F, 0xAA, 0x20, IN_RAM & 0xFF, IN_RAM >> 8]
        + [0x4C, loop & 0xFF, loop >> 8]
    )


def interrupt_code(ends):
    """It changes the next number by the place in the program and the register X that it finds, so that one
    that comes an instruction late makes everything after it different. `ends` are the writes that end it, or
    the reads, without a value."""
    writes = []
    for address, value in ends:
        writes += [0xAD, address & 0xFF, address >> 8] + MIX if value is None else store(value, address)
    return (
        [0x48, 0x8A, 0x48, 0x98, 0x48, 0xBA]      # PHA; TXA; PHA; TYA; PHA; TSX
        + [0xBD, 0x05, 0x01, 0x5D, 0x02, 0x01]    # LDA $0105,X; EOR $0102,X
        + MIX + [0xE6, 0x13] + skip(BNE, [0xE6, 0x15])
        + writes
        + [0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40]    # PLA; TAY; PLA; TAX; PLA; RTI
    )


def noise(size, seed):
    return random.Random(seed).getrandbits(8 * size).to_bytes(size, "little")


def board_rom(mapper, submapper, prg_kib, chr_kib, registers, ends=(), ram=7, first=(), program=loop_code,
              chr_ram=None, **other):
    """`registers` are up to 32 of (address, free bits of it, free bits of the value, others of the value). `ram`
    is the header's number for the program's RAM: 7 for 8 KiB, 9 for 32. `first` is for `start_code`, and the
    rest for `program`, which goes round and round."""
    lines = [tuple(r) for r in registers]
    assert 0 < len(lines) <= 32
    lines = (lines * 32)[:32]
    tables = bytes(line[0] & 0xFF for line in lines) + bytes(line[0] >> 8 for line in lines)
    for part in (1, 2, 3):
        tables += bytes(line[part] for line in lines)
    code = bytearray(0x400)
    # JMP ($0002); INC $14
    parts = [number_code(), [0x6C, 0x02, 0x00], [0xE6, 0x14, 0x40], interrupt_code(ends), WAIT + [0x60]]
    places, at = [], 0
    for part in parts:
        places.append(0xFC00 + at)
        code[at:at + len(part)] = bytes(part)
        at += len(part)
    table_at, at = 0xFC00 + at, at + len(tables)
    code[table_at - 0xFC00:at] = tables
    loop = 0xFC00 + at
    part = program(loop, table_at, places[1], **other)
    code[at:at + len(part)] = bytes(part)
    at += len(part)
    start = 0xFC00 + at
    part = start_code(loop, places[4], first)
    code[at:at + len(part)] = bytes(part)
    at += len(part)
    assert len(code) == 0x400 and at <= 0x3FA, at
    code[0x3FA:] = bytes(b for v in (places[2], start, places[3]) for b in (v & 0xFF, v >> 8))
    prg = bytearray(noise(prg_kib * 1024, mapper))
    for bank in range(prg_kib // 8):
        prg[bank * 8192 + BANK_CALLS:bank * 8192 + BANK_CALLS + 3] = bytes([0xA9, bank & 0xFF, 0x60])
        prg[bank * 8192 + CODE:(bank + 1) * 8192] = code
    # NES 2.0, with 8 KiB of RAM for the patterns if they have no ROM.
    # https://www.nesdev.org/wiki/NES_2.0
    chr_ram_shift = (0 if chr_kib else 7) if chr_ram is None else chr_ram
    header = bytes([
        0x4E, 0x45, 0x53, 0x1A, prg_kib // 16, chr_kib // 8, (mapper & 0x0F) << 4, (mapper & 0xF0) | 0x08,
        submapper << 4 | mapper >> 8, 0, ram, chr_ram_shift, 0, 0, 0, 0,
    ])
    return header + bytes(prg) + noise(chr_kib * 1024, mapper + 1)


def anywhere(first=0x80, last=0xFF, step=0x10, free=0x07):
    """Any value, to registers that are told apart by the address's upper bits and by the lowest."""
    return [(page << 8, free, 0xFF, 0x00) for page in range(first, last + 1, step)]


# Name: mapper, submapper, KiB of program, KiB of patterns, registers, writes that end an interrupt.
SINGLE = {
    "Irem 78, one screen": (78, 1, 128, 128, anywhere()),
    "Irem 78, two screens": (78, 3, 128, 128, anywhere()),
    "UNROM 180": (180, 0, 128, 0, anywhere()),
}
LATCHES = {f"mapper {mapper}": (mapper, 0, prg, chr_, registers) for mapper, prg, chr_, registers in (
    (38, 128, 32, [(0x7000, 0xFF, 0xFF, 0)]),
    (70, 256, 128, anywhere()),
    (72, 256, 128, anywhere()),
    (77, 128, 32, anywhere()),
    (79, 64, 64, [(0x4100, 0xFF, 0xFF, 0), (0x6100, 0xFF, 0xFF, 0)]),
    (86, 128, 64, [(0x6000, 0xFF, 0xFF, 0), (0x7000, 0xFF, 0xFF, 0)]),
    (87, 32, 32, [(0x6000, 0xFF, 0xFF, 0)]),
    (89, 128, 128, anywhere()),
    (92, 256, 128, anywhere()),
    (93, 128, 0, anywhere() + [(0x8000, 0xFF, 0xFE, 1)] * 8),
    (94, 128, 0, anywhere()),
    (96, 128, 0, anywhere()),
    (97, 256, 0, anywhere()),
    (101, 32, 128, [(0x6000, 0xFF, 0xFF, 0)]),
    (107, 128, 64, anywhere()),
    (113, 256, 128, [(0x4100, 0xFF, 0xFF, 0)]),
    (133, 64, 32, [(0x4120, 0xDF, 0xFF, 0)]),
    (140, 128, 128, [(0x6000, 0xFF, 0xFF, 0)]),
    (144, 128, 128, anywhere()),
    (145, 32, 16, [(0x4100, 0xFF, 0xFF, 0)]),
    (148, 64, 64, anywhere()),
    (149, 32, 16, anywhere()),
    (152, 128, 128, anywhere()),
    (184, 32, 32, [(0x6000, 0xFF, 0xFF, 0)]),
    (185, 32, 8, anywhere()),
    (232, 256, 0, anywhere()),
    (240, 256, 128, [(0x4020, 0xDF, 0xFF, 0), (0x5000, 0xFF, 0xFF, 0)]),
    (241, 256, 0, anywhere()),
)}


def konami(low, high):
    """The registers of a VRC2 or VRC4 that has its two lines at the bits `low` and `high` of the address."""
    either = low | high
    return ([(0x8000, either, 0xFF, 0), (0x9000, 0, 0xFF, 0), (0x9000 | high, 0, 0x03, 0), (0xA000, either, 0xFF, 0)]
            + [(page, either, 0xFF, 0) for page in (0xB000, 0xC000, 0xD000, 0xE000)] * 3
            + [(0xF000, low, 0xFF, 0), (0xF000 | high, 0, 0x05, 0x02), (0xF000 | high, 0, 0x01, 0x02),
               (0xF000 | either, 0, 0xFF, 0)])


# After an interrupt the next one comes in some 200 cycles or more, or the program would have no time.
KONAMI = {name: (mapper, submapper, 256, 256, konami(low, high), [(0xF000 | low, 2), (0xF000 | low | high, 0)])
          for name, mapper, submapper, low, high in (
              ("VRC4, either wiring of mapper 21", 21, 0, 0x02, 0x04),
              ("VRC4c", 21, 2, 0x40, 0x80),
              ("VRC2a", 22, 0, 0x02, 0x01),
              ("VRC2b", 23, 3, 0x01, 0x02),
              ("VRC4e", 23, 2, 0x04, 0x08),
              ("VRC4b", 25, 1, 0x02, 0x01),
              ("VRC2c", 25, 3, 0x02, 0x01),
          )}


def bandai(page):
    """The sixteen registers at `page`. The counter gets a high byte of 2 to 15, so an interrupt comes after
    at most two fifths of a frame."""
    return ([(page, 0x07, 0xFF, 0)] * 6 + [(page | 8, 0, 0xFF, 0), (page | 9, 0, 0xFF, 0), (page | 10, 0, 1, 1),
            (page | 11, 0, 0xFF, 0), (page | 12, 0, 0x0D, 2), (page | 13, 0, 0xFF, 0), (page | 13, 0, 0xDF, 0x20)])


# After an interrupt the next one comes in 768 cycles or more. The counter starts at 0, and a latch of 0 would
# leave the program no time.
LATCHED = [(0x800C, 3), (0x800A, 1)]
BANDAI = {
    "FCG-1 and FCG-2": (16, 4, 256, 256, bandai(0x6000), [(0x600C, 3), (0x600A, 1)]),
    "LZ93D50": (16, 5, 256, 256, bandai(0x8000), LATCHED),
    "FCG or LZ93D50": (16, 0, 256, 256, bandai(0x8000) + bandai(0x6000), LATCHED),
    "LZ93D50 with RAM": (153, 0, 512, 0, bandai(0x8000), LATCHED),
    "LZ93D50 with a reader": (157, 0, 256, 0, bandai(0x8000), LATCHED),
    "LZ93D50 with a small EEPROM": (159, 0, 256, 256, bandai(0x8000), LATCHED),
}
TAITO_KEYS = [(0x7EF8, 1, 0, 0xA3)] * 3
FILES = {f"mapper {mapper}, submapper {submapper}": (mapper, submapper, prg, chr_, *rest)
         for mapper, submapper, prg, chr_, *rest in (
    (18, 0, 256, 256, anywhere(free=3) + [(0x9002, 0, 3, 3), (0x9002, 0, 0, 1), (0xE003, 0, 0, 0), (0xF000, 0, 0xFF, 0),
                                          (0xF001, 0, 0x0E, 1), (0xF001, 0, 0, 1)],
     [(0xE002, 2), (0xF000, 0), (0xF001, 1)]),
    (32, 0, 256, 128, anywhere()),
    (32, 1, 128, 128, anywhere()),
    (33, 0, 256, 256, anywhere(last=0xBF, free=3)),
    (36, 0, 128, 128, [(0x4100, 3, 0xFF, 0), (0x4200, 0xFF, 0xFF, 0), (0x8000, 0xFF, 0xFF, 0)]),
    (48, 0, 256, 256, anywhere(free=3), [(0xC001, 0), (0xC002, 0)]),
    (65, 0, 256, 256, anywhere() + [(0x9003, 0, 0x7F, 0x80), (0x9004, 0, 0xFF, 0), (0x9005, 0, 0x0F, 1),
                                    (0x9006, 0, 0xFF, 0)] * 3, [(0x9004, 0), (0x9003, 0x80)]),
    (67, 0, 256, 128, [(page | 0x800, 0xFF, 0xFF, 0) for page in range(0x8000, 0x10000, 0x1000)]
     + [(0xC800, 0, 0x1F, 0)] * 3 + [(0xD800, 0, 0xFF, 0x10)] * 2, [(0x8000, 0)]),
    (68, 0, 256, 256, [(page, 0xFF, 0xFF, 0) for page in range(0x8000, 0xE000, 0x1000)]
     + [(0xE000, 0xFF, 0xEF, 0)] * 2 + [(0xE000, 0xFF, 0xFF, 0)] * 2 + [(0xF000, 0xFF, 0xFF, 0)] * 2),
    (73, 0, 128, 0, [(0x8000, 0, 0xFF, 0), (0x9000, 0, 3, 0), (0xA000, 0, 0xFF, 0), (0xD000, 0, 0xFF, 0)]
     + [(0xF000, 0, 0xFF, 0), (0xB000, 0, 3, 0x0C)] * 2 + [(0xC000, 0, 5, 2)] + [(0xC000, 0, 1, 2)] * 3, [(0xD000, 0)]),
    (75, 0, 128, 128, anywhere()),
    (76, 0, 128, 128, anywhere(free=1)),
    (80, 0, 256, 256, [(0x7EF0, 0x0F, 0xFF, 0)] * 4 + TAITO_KEYS),
    (82, 0, 256, 256, [(0x7EF0, 0x0F, 0xFF, 0)] * 6 + [(0x7EF7, 0, 0, 0xCA), (0x7EF8, 0, 0, 0x69),
                       (0x7EF9, 0, 0, 0x84), (0x7EFD, 0, 0x7F, 0x80), (0x7EFE, 0, 1, 2), (0x7EFE, 0, 0, 3)],
     [(0x7EFD, 0x40), (0x7EFF, 0)]),
    (88, 0, 128, 128, anywhere(free=1)),
    (95, 0, 128, 64, anywhere(free=1)),
    (112, 0, 128, 256, anywhere(free=1)),
    (132, 0, 64, 32, [(0x4100, 3, 0xFF, 0), (0x8000, 0xFF, 0xFF, 0)]),
    (136, 0, 64, 64, [(0x4100, 3, 0xFF, 0), (0x8000, 0xFF, 0xFF, 0)]),
    (137, 0, 256, 32, [(0x4100, 1, 0xFF, 0), (0x6100, 1, 0xFF, 0)]),
    (138, 0, 256, 128, [(0x4100, 1, 0xFF, 0)]),
    (147, 0, 128, 128, [(0x4100, 3, 0xFF, 0), (0x8000, 0xFF, 0xFF, 0)]),
    (150, 0, 128, 128, [(0x4100, 1, 0xFF, 0)]),
    (154, 0, 128, 128, anywhere(free=1)),
    (156, 0, 256, 256, anywhere(0xC0, 0xC0, free=0x1F)),
    (172, 0, 32, 32, [(0x4100, 3, 0xFF, 0), (0x8000, 0xFF, 0xFF, 0)]),
    (173, 0, 32, 32, [(0x4100, 3, 0xFF, 0), (0x8000, 0xFF, 0xFF, 0)]),
    (190, 0, 256, 128, anywhere(free=3)),
    (193, 0, 128, 256, [(0x6000, 7, 0xFF, 0)]),
    (206, 0, 128, 64, anywhere(free=1)),
    (206, 1, 32, 64, anywhere(free=1)),
    (207, 0, 256, 128, [(0x7EF0, 0x0F, 0xFF, 0)] * 4 + TAITO_KEYS),
    (210, 1, 256, 256, anywhere(step=8) + [(0xC000, 0, 0, 1)] * 4),
    (210, 2, 256, 256, anywhere(step=8)),
    (243, 0, 64, 128, [(0x4100, 1, 0xFF, 0)]),
    (246, 0, 256, 128, [(0x6000, 7, 0xFF, 0)]),
    (365, 0, 256, 256, anywhere()),
    (64, 0, 256, 256, anywhere(free=1), [(0xC000, 0x60), (0xE000, 0), (0xE001, 0)]),
)}


def six(one, two):
    """The registers of a VRC6 with its two lines at the bits `one` and `two` of the address. $B003 can put pattern
    ROM in the nametables."""
    return ([(page, 3, 0xFF, 0) for page in (0x8000, 0x9000, 0xA000, 0xC000)]
            + [(0xB000, 3, 0xEF, 0), (0xB003, 0, 0xEF, 0), (0xB003, 0, 0x7F, 0x80), (0xB003, 0, 0xFF, 0)]
            + [(0xD000, 3, 0xFF, 0), (0xE000, 3, 0xFF, 0)] * 3
            + [(0xF000, 0, 0xFF, 0), (0xF000 | one, 0, 0x05, 0x02), (0xF000 | one, 0, 0x01, 0x02),
               (0xF000 | two, 0, 0xFF, 0)])


def seven(line):
    return ([(0x8000, line, 0xFF, 0), (0x9000, 0, 0xFF, 0), (0xE000, 0, 0xFF, 0), (0xE000, 0, 0x3F, 0x80)]
            + [(0x9010, 0x20, 0xFF, 0)] * 4 + [(page, line, 0xFF, 0) for page in (0xA000, 0xB000, 0xC000, 0xD000)] * 2
            + [(0xE000 | line, 0, 0xFF, 0), (0xF000, 0, 0x05, 0x02), (0xF000, 0, 0x01, 0x02),
               (0xF000 | line, 0, 0xFF, 0)])


# A Namco 163. The maps leave out the console's own memory in the pattern tables, so most writes there don't
# ask for it. $F800 is the port's address, and guards the RAM.
# https://www.nesdev.org/wiki/INES_Mapper_019
# https://www.nesdev.org/wiki/Namco_163_audio
NAMCO = ([(page, 0xFF, 0x7F, 0) for page in range(0x8000, 0xC000, 0x800)]
         + [(page, 0xFF, 0x1F, 0xE0) for page in range(0xC000, 0xE000, 0x800)]
         + [(0x9000, 0xFF, 0xFF, 0), (0xC800, 0xFF, 0xFF, 0)]
         + [(0xE000, 0xFF, 0x3F, 0), (0xE000, 0xFF, 0x7F, 0), (0xE800, 0xFF, 0xFF, 0), (0xF000, 0xFF, 0xFF, 0)]
         + [(0xF800, 0xFF, 0, 0x40)] * 2 + [(0xF800, 0xFF, 0xFF, 0), (0xF800, 0xFF, 0x7F, 0x80)]
         + [(0x4800, 0xFF, 0xFF, 0)] * 4 + [(0x5000, 0xFF, 0xFF, 0), (0x5800, 0xFF, 0x03, 0xFC)] * 2)
# Here each nametable is in the console's memory or in pattern ROM, and a register stays for a while.
NAMCO_NAMES = ([(page, 0xFF, 0x7F, 0) for page in range(0x8000, 0xC000, 0x800)]
               + [(page, 0xFF, 0xFF, 0) for page in range(0xC000, 0xE000, 0x800)]
               + [(page, 0xFF, 0x1F, 0xE0) for page in range(0xC000, 0xE000, 0x800)]
               + [(0xE000, 0xFF, 0x3F, 0), (0xE800, 0xFF, 0xFF, 0), (0xF000, 0xFF, 0xFF, 0)])
# The console's memory comes and goes in the pattern tables here, and the nametables are always in it.
NAMCO_TILES = ([(page, 0xFF, 0xFF, 0) for page in range(0x8000, 0xC000, 0x800)]
               + [(page, 0xFF, 0x1F, 0xE0) for page in range(0x8000, 0xE000, 0x800)]
               + [(0xE800, 0xFF, 0x3F, 0), (0xE800, 0xFF, 0xFF, 0), (0xF000, 0xFF, 0xFF, 0)]
               + [(page, 0xFF, 0x7F, 0) for page in range(0x8000, 0xC000, 0x800)])


# Boards with a sound chip of their own, whose registers are among the others. While the chip is listened to
# everything goes cycle by cycle, so these run without sound; what the chip would play next is in the saved
# console. After an interrupt the next one is some 200 cycles away here too.
# https://www.nesdev.org/wiki/Sunsoft_FME-7
# https://www.nesdev.org/wiki/VRC6
# https://www.nesdev.org/wiki/VRC7
SUNSOFT = [(0x8000, 0xFF, 0xFF, 0), (0xA000, 0xFF, 0xFF, 0)] * 10
CHIPS = {
    "FME-7": (69, 0, 256, 256, SUNSOFT, [(0x8000, 13), (0xA000, 0x81)], 9),
    "FME-7 with the 5B's sound": (69, 0, 256, 256, SUNSOFT + [(0xC000, 0xFF, 0xFF, 0), (0xE000, 0xFF, 0xFF, 0)] * 4,
                                  [(0x8000, 13), (0xA000, 0x81)]),
    "Namco 163": (19, 0, 256, 256, NAMCO, [(0x5800, 0xF8)]),
    "Namco 163, nametables in pattern ROM": (19, 0, 256, 256, NAMCO_NAMES),
    "Namco 163, tiles in the console's memory": (19, 0, 256, 256, NAMCO_TILES),
    "VRC6a": (24, 0, 256, 256, six(1, 2), [(0xF000, 0x20), (0xF002, 0)]),
    "VRC6b": (26, 0, 256, 256, six(2, 1), [(0xF000, 0x20), (0xF001, 0)]),
    "VRC7, either wiring": (85, 0, 256, 256, seven(0x10), [(0xE010, 0x20), (0xF010, 0)]),
    "VRC7b": (85, 1, 256, 256, seven(0x08), [(0xE008, 0x20), (0xF008, 0)]),
    "VRC7a, without pattern ROM": (85, 2, 512, 0, seven(0x10), [(0xE010, 0x20), (0xF010, 0)]),
}

# Sunsoft 4 with a second cartridge (mapper 68, submapper 1): $8000-$DFFF are CHR and nametable banks,
# $E000 sets mirroring and CHR-ROM nametables (bit 4), and $F000 picks the PRG bank (bits 0-2), main
# vs second cartridge (bit 3) and PRG RAM enable (bit 4). A write to $6000-$7FFF with RAM off licenses
# the second cartridge for 105 * 1,024 = 107,520 cycles.
# https://www.nesdev.org/wiki/INES_Mapper_068
DUAL_SUNSOFT4_CHR = (
    [(page, 0xFF, 0xFF, 0) for page in range(0x8000, 0xE000, 0x1000)]
    + [(0xE000, 0xFF, 0xEF, 0)] * 2
    + [(0xE000, 0xFF, 0xFF, 0)] * 2
)
DUAL_SUNSOFT4 = (
    DUAL_SUNSOFT4_CHR
    + [(0xF000, 0xFF, 0x1F, 0)] * 4
    + [(0xF000, 0xFF, 0x07, 0x00)] * 2
    + [(0x6000, 0xFF, 0xFF, 0)] * 2
)


def licence_code(loop, tables, jump):
    """Starts the dual Sunsoft 4's 107,520-cycle licence, runs code and reads in the second cartridge,
    waits close to the end of the licence, and polls $8100 and $A100 across the moment it runs out."""
    def table(n, op):
        at = tables + 32 * n
        return [op, at & 0xFF, at >> 8]
    LDA, AND, ORA = 0xBD, 0x3D, 0x1D
    def call_bank(hi):
        return ([0xA9, hi, 0x85, 0x03, 0xA9, BANK_CALLS & 0xFF, 0x85, 0x02,
                 0x20, jump & 0xFF, jump >> 8] + MIX)
    nmi_scroll = [0xA5, 0x14, 0xC5, 0x17] + skip(BEQ, [0x85, 0x17, 0x8D, 0x05, 0x20, 0x0A, 0x8D, 0x05, 0x20])
    wait_near = ([0xA9, 45, 0x85, 0x1B]
                 + again(BNE, [0xA2, 100, 0x20, IN_RAM & 0xFF, IN_RAM >> 8] + nmi_scroll + [0xC6, 0x1B]))
    poll = ([0xA9, 0x00, 0x85, 0x18, 0x85, 0x19, 0xA0, 180]
            + again(BNE, [0xAD, 0x00, 0x81, 0x65, 0x18, 0x85, 0x18,
                          0xAD, 0x00, 0xA1, 0x65, 0x19, 0x85, 0x19, 0x88]))
    # 7 cycles per step (coprime to poll's 25) so successive expiries land at every offset in poll.
    jitter = NUMBER + [0x29, 0x1F, 0xAA, 0xE8] + again(BNE, [0xCA, 0xEA])
    return (
        [0xE6, 0x16, 0xA5, 0x16] + MIX + [0xA5, 0x14, 0x45, 0x11, 0x85, 0x11]
        # Switch a CHR/nametable/mirroring register, sprites and sound so frames differ.
        + NUMBER + [0x29, 0x1F, 0xAA]
        + table(1, LDA) + [0x85, 0x01]
        + NUMBER + table(2, AND) + table(0, ORA) + [0x85, 0x00]
        + NUMBER + table(3, AND) + table(4, ORA) + [0xA0, 0x00, 0x91, 0x00]
        + one_in(2, NUMBER + [0x29, 0x3B, 0x09, 0x80, 0x8D, 0x00, 0x20])
        + one_in(2, store(0x02, 0x4014))
        + NUMBER + [0x29, 0x0F, 0xAA] + NUMBER + [0x9D, 0x00, 0x40]
        # Pick a bank (0..7) on the second cartridge. Check unlicensed reads and RAM-on $6000 write.
        + NUMBER + [0x29, 0x07, 0x85, 0x1A]
        + [0x8D, 0x00, 0xF0, 0xAD, 0x00, 0x81] + MIX + [0xAD, 0x00, 0xA1] + MIX
        + [0xA5, 0x1A, 0x09, 0x10, 0x8D, 0x00, 0xF0]
        + NUMBER + [0x8D, 0x00, 0x60, 0xAD, 0x00, 0x60] + MIX + [0xAD, 0x00, 0x81] + MIX
        # RAM off: write $6000 to start the licence, run code in both slots, then cross expiry.
        + [0xA5, 0x1A, 0x8D, 0x00, 0xF0, 0x8D, 0x00, 0x60]
        + call_bank(0x80 | BANK_CALLS >> 8) + call_bank(0xA0 | BANK_CALLS >> 8)
        + [0xAD, 0x00, 0x81] + MIX + [0xAD, 0x00, 0xA1] + MIX
        + jitter + wait_near + poll
        + [0xA5, 0x18] + MIX + [0xA5, 0x19] + MIX
        # After expiry: RAM-on write still leaves it unlicensed; bit 3 on selects the main cartridge.
        + [0xA5, 0x1A, 0x09, 0x10, 0x8D, 0x00, 0xF0, 0x8D, 0x00, 0x60, 0xAD, 0x00, 0x81] + MIX
        + [0xA5, 0x1A, 0x09, 0x08, 0x8D, 0x00, 0xF0]
        + call_bank(0x80 | BANK_CALLS >> 8) + [0xAD, 0x00, 0x81] + MIX
        + [0x4C, loop & 0xFF, loop >> 8]
    )


# Multicarts and alternate wirings around an MMC1 (Board::Mmc1Multi): serial port at $8000-$FFFF
# (bit 7 resets, bit 0 shifts in), plus outer registers where the board has them.
# https://www.nesdev.org/wiki/NES_2.0_submappers#001:_5_Fixed_PRG
# https://www.nesdev.org/wiki/INES_Mapper_171
# https://www.nesdev.org/wiki/NES_2.0_Mapper_323
# https://www.nesdev.org/wiki/NES_2.0_Mapper_543
MMC1_SERIAL = (
    [(page, 0xFF, 0x01, 0) for page in (0x8000, 0xA000, 0xC000, 0xE000)] * 6
    + [(0x8000, 0xFF, 0x81, 0)] * 2
)
MMC1_MULTI = {
    "SEROM/SHROM (mapper 1, submapper 5)": (1, 5, 32, 64, MMC1_SERIAL),
    "SHROM with CHR RAM (mapper 1, submapper 5)": (1, 5, 32, 0, MMC1_SERIAL),
    "Kaiser KS-7058 (mapper 1, submapper 7)": (1, 7, 128, 64, MMC1_SERIAL),
    "mapper 323 (outer reg at $6000)": (323, 0, 256, 128, MMC1_SERIAL[:26] + [(0x6000, 0xFF, 0x77, 0)] * 6),
    "mapper 543 (64 KiB banked RAM)": (543, 0, 256, 0, MMC1_SERIAL[:24] + [(0x5000, 0xFF, 0x08, 0)] * 8, (), 10),
}
# Consecutive writes via RMW instructions exercise MMC1 write_cooldown both in WRAM blocks and at $8000.
MMC1_RMW = one_in(4, [0xEE, 0x00, 0x60]) + one_in(4, [0xEE, 0x00, 0x80])

# TxSROM / TKSROM / TLSROM (mapper 118): MMC3 where bit 7 of R0-R5 drives CIRAM A10,
# $A000 is ignored, $A001 controls WRAM, and $C000/$C001/$E000/$E001 drive the scanline IRQ.
# https://www.nesdev.org/wiki/INES_Mapper_118
# https://www.nesdev.org/wiki/MMC3
TXSROM = (
    [(0x8000, 0x00, 0xC7, 0x00), (0x8001, 0x00, 0xFF, 0x00)] * 8
    + [(0xA000, 0x00, 0xFF, 0x00)] * 2
    + [(0xA001, 0x00, 0x40, 0x80)] * 3
    + [(0xA001, 0x00, 0xC0, 0x00)]
    + [(0xC000, 0x00, 0x1F, 0x04), (0xC001, 0x00, 0xFF, 0x00)] * 3
    + [(0xE000, 0x00, 0xFF, 0x00), (0xE001, 0x00, 0xFF, 0x00)] * 2
)
TXSROM_FIRST = store(0x80, 0xA001) + store(0x0C, 0xC000) + store(0x00, 0xC001) + store(0x00, 0xE001)
TXSROM_ENDS = [(0xE000, 0), (0xC000, 16), (0xC001, 0), (0xE001, 0)]
TXSROM_BOARDS = {
    "TxSROM with CHR ROM (mapper 118)": (118, 0, 256, 128, TXSROM, TXSROM_ENDS),
    "TxSROM with CHR RAM (mapper 118)": (118, 0, 256, 0, TXSROM, TXSROM_ENDS),
}

# Boards around an MMC3 (Board::Mmc3x): TQROM (mapper 119, 64 KiB CHR ROM + 8 KiB CHR RAM with bit 6
# selecting CHR RAM per 1 KiB slot), mappers 37 and 47 (outer bank at $6000-$7FFF gated by $A001),
# plus non-tabled MMC3x boards exercising PRG/WRAM/port edge cases (52, 115, 254).
# https://www.nesdev.org/wiki/INES_Mapper_119
# https://www.nesdev.org/wiki/INES_Mapper_037
# https://www.nesdev.org/wiki/INES_Mapper_047
# https://www.nesdev.org/wiki/INES_Mapper_052
# https://www.nesdev.org/wiki/INES_Mapper_115
# https://www.nesdev.org/wiki/INES_Mapper_254
TQROM_REGS = (
    [(0x8000, 0x00, 0xC7, 0x00), (0x8001, 0x00, 0x7F, 0x00)] * 6
    + [(0x8000, 0x00, 0xC7, 0x00), (0x8001, 0x00, 0x3F, 0x00)] * 2
    + [(0x8000, 0x00, 0xC7, 0x00), (0x8001, 0x00, 0xFF, 0x00)] * 2
    + [(0xA000, 0x00, 0x01, 0x00)] * 2
    + [(0xA001, 0x00, 0x40, 0x80)] * 2
    + [(0xA001, 0x00, 0xC0, 0x00)]
    + [(0xC000, 0x00, 0x1F, 0x04), (0xC001, 0x00, 0xFF, 0x00)] * 2
    + [(0xE000, 0x00, 0xFF, 0x00), (0xE001, 0x00, 0xFF, 0x00)]
    + [(0x8000, 0x00, 0x07, 0x00)]
)
# Map all 8 KiB of TQROM CHR RAM into $0000-$1FFF before start_code fills $0000-$2FFF with noise.
TQROM_FIRST = (
    store(0x00, 0x8000) + store(0x40, 0x8001)
    + store(0x01, 0x8000) + store(0x42, 0x8001)
    + store(0x02, 0x8000) + store(0x44, 0x8001)
    + store(0x03, 0x8000) + store(0x45, 0x8001)
    + store(0x04, 0x8000) + store(0x46, 0x8001)
    + store(0x05, 0x8000) + store(0x47, 0x8001)
    + TXSROM_FIRST
)


def mmc3x_regs(outer_addr, outer_mask):
    return (
        [(0x8000, 0x00, 0xC7, 0x00), (0x8001, 0x00, 0xFF, 0x00)] * 7
        + [(outer_addr, 0x00, outer_mask, 0x00)] * 4
        + [(0xA000, 0x00, 0x01, 0x00)] * 2
        + [(0xA001, 0x00, 0x40, 0x80)] * 3
        + [(0xA001, 0x00, 0xC0, 0x00)]
        + [(0xC000, 0x00, 0x1F, 0x04), (0xC001, 0x00, 0xFF, 0x00)] * 2
        + [(0xE000, 0x00, 0xFF, 0x00), (0xE001, 0x00, 0xFF, 0x00)] * 2
    )


MMC3X_BOARDS = {
    "TQROM (mapper 119)": (119, 0, 256, 64, TQROM_REGS, TXSROM_ENDS, 7, TQROM_FIRST, 7),
    "mapper 37 (outer bank at $6000)": (37, 0, 256, 256, mmc3x_regs(0x6000, 0x07), TXSROM_ENDS, 0, TXSROM_FIRST, None),
    "mapper 47 (outer bank at $6000)": (47, 0, 256, 256, mmc3x_regs(0x6000, 0x01), TXSROM_ENDS, 0, TXSROM_FIRST, None),
    "mapper 52 (locked outer bank + WRAM)": (52, 0, 256, 256, mmc3x_regs(0x6000, 0x7F), TXSROM_ENDS, 7, TXSROM_FIRST, None),
    "mapper 115 (port at $6002)": (115, 0, 256, 256, mmc3x_regs(0x6000, 0xFF), TXSROM_ENDS, 0, TXSROM_FIRST, None),
    "mapper 254 (masked WRAM)": (254, 0, 256, 128, mmc3x_regs(0xA001, 0xFF), TXSROM_ENDS, 7, TXSROM_FIRST, None),
}

# Mapper 188 (Karaoke Studio): writes at $8000-$FFFF with bus conflicts, toggling bit 4 (internal
# ROM vs open bus / expansion) and bit 5 (mirroring); $6000-$7FFF reads microphone buttons.
# https://www.nesdev.org/wiki/INES_Mapper_188
KARAOKE_REGS = [
    (page, 0xFF, 0xFF, bit4)
    for page in (0x8000, 0xA000, 0xC000, 0xE000)
    for bit4 in (0x10, 0x00)
]


class Compared(unittest.TestCase):
    """One image in blocks and cycle by cycle."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def path(self, name):
        return os.path.join(self.folder, name)

    def run_it(self, name, listens, *options):
        files = [self.path(name + ".state")]
        options = ("--save-state", files[0], *options)
        if listens:
            files.append(self.path(name + ".wav"))
            options = ("--wav", files[1], *options)
        done = ratnes("run", self.path("board.nes"), "--hash-every", "1", *options)
        self.assertEqual(done.returncode, 0, done.stderr)
        read = [done.stdout]
        for path in files:
            with open(path, "rb") as f:
                read.append(f.read())
        return read + [b""] * (not listens)

    def both(self, rom, *options, listens=True, headless=False):
        frames = 90
        with open(self.path("board.nes"), "wb") as f:
            f.write(rom)
        options = ("--frames", str(frames), *options)
        blocks = self.run_it("blocks", listens, *options)
        cycles = self.run_it("cycles", listens, "--coverage", self.path("coverage.txt"), *options)
        self.assertEqual(blocks[1], cycles[1], "the console")
        self.assertEqual(blocks[2], cycles[2], "the sound")
        self.assertEqual(blocks[0], cycles[0], "the pictures")
        if headless:
            done = ratnes("run", self.path("board.nes"), "--save-state", self.path("silent.state"), *options)
            self.assertEqual(done.returncode, 0, done.stderr)
            with open(self.path("silent.state"), "rb") as silent:
                self.assertEqual(silent.read(), cycles[1], "headless replay")
        # They are not all the same picture. Each line has the number of its frame too.
        pictures = {part for part in blocks[0].split() if part.startswith(b"sha256=")}
        self.assertGreater(len(pictures), frames // 2)


class Boards(Compared):
    def each(self, boards, *options, listens=True):
        for name, board in boards.items():
            with self.subTest(name):
                self.both(board_rom(*board), *options, listens=listens)

    def test_single_boards(self):
        self.each(SINGLE)

    def test_standalone_pages(self):
        # The low two slots on 553 return $3A. Read them as data, but
        # call the test subroutines only in the upper two slots.
        # https://www.nesdev.org/wiki/NES_2.0_Mapper_553
        # https://www.nesdev.org/wiki/INES_Mapper_233
        boards = (51, 53, 55, 170, 204, 233, 283, 329, 352, 354, 360, 400, 418,
                  428, 433, 474, 500, 501, 502, 517, 551, 553)
        writes = anywhere(0x80, 0xFF, 8, 0xFF) + anywhere(0x44, 0x7F, 4, 0xFF)
        for mapper in boards:
            for sub in ((0, 1) if mapper in (51, 354, 474) else (0,)):
                with self.subTest(mapper=mapper, submapper=sub):
                    calls = (0x20, 0xC0) if mapper == 553 else (0x60, 0x80)
                    rom = board_rom(mapper, sub, 128, 64, writes, calls=calls)
                    self.both(rom, headless=True)

    def test_karaoke_pages(self):
        # With and without the expansion, including a write selecting
        # an unpopulated socket. https://www.nesdev.org/wiki/NES_2.0_Mapper_515
        for size, region in ((1024, "ntsc"), (1152, "pal"), (1056, "dendy")):
            with self.subTest(size=size, region=region):
                rom = board_rom(515, 0, size, 0, anywhere(), calls=(0x20, 0xC0))
                self.both(rom, "--region", region, headless=True)

    def test_outer_pages(self):
        # Reads at either edge of the latch on 533 feed the next iteration.
        # 521 has a separate fixed bank and can have a non-power-of-two size.
        # https://www.nesdev.org/wiki/NES_2.0_Mapper_533
        # https://www.nesdev.org/wiki/NES_2.0_Mapper_521
        # https://www.nesdev.org/wiki/NES_2.0_Mapper_389
        boards = (122, 166, 167, 274, 286, 289, 293, 294, 310, 314, 319, 320, 324,
                  335, 336, 337, 350, 389, 396, 403, 434, 437, 439, 470, 487, 493, 521, 533)
        writes = anywhere(0x80, 0xFF, 8, 0xFF) + anywhere(0x60, 0x7F, 4, 0xFF)
        writes += [(0x5020, *ANYTHING), (0x5030, *ANYTHING)]
        edges = []
        for addr in (0xDFFF, 0xE000, 0xEFFF, 0xF000):
            edges += [0xAD, addr & 0xFF, addr >> 8] + MIX
        for mapper in boards:
            for sub in range({336: 3, 396: 4}.get(mapper, 1)):
                with self.subTest(mapper=mapper, submapper=sub):
                    prg, chr_ = (144, 0) if mapper == 521 else (128, 64)
                    rom = board_rom(mapper, sub, prg, chr_, writes, more=edges if mapper == 533 else ())
                    self.both(rom, headless=True)

    def test_latches(self):
        self.each(LATCHES)

    def test_konami(self):
        self.each(KONAMI)

    def test_bandai(self):
        self.each(BANDAI)

    def test_register_files(self):
        self.each(FILES)

    def test_sound_chips(self):
        self.each(CHIPS, listens=False)

    def test_dual_sunsoft4(self):
        """Mapper 68 submapper 1 (dual Sunsoft 4): random register traffic and around licence expiry."""
        images = {
            "registers": board_rom(68, 1, 144, 256, DUAL_SUNSOFT4, first=store(0x08, 0xF000), calls=(0x20, 0xC0)),
            "licence expiry": board_rom(68, 1, 144, 256, DUAL_SUNSOFT4_CHR, first=store(0x08, 0xF000),
                                        program=licence_code),
        }
        for region in ((), ("--region", "pal")):
            for name, rom in images.items():
                with self.subTest(name=name, region=region):
                    self.both(rom, *region)

    def test_mmc1_multi(self):
        """Board::Mmc1Multi: fixed-PRG MMC1 (submapper 5) and multicarts around an MMC1."""
        for name, board in MMC1_MULTI.items():
            for region in ((), ("--region", "pal")):
                with self.subTest(name=name, region=region):
                    self.both(board_rom(*board, more=MMC1_RMW), *region)

    def test_mmc1_halves(self):
        """The large MMC1 boards, whose banks of program and RAM go by the half of the pattern tables that the PPU is
        at if the two registers differ. One bit of a value counts, and none of these writes clears the register.
        https://www.nesdev.org/wiki/MMC1#SOROM,_SUROM_and_SXROM"""
        registers = [(page << 8, 7, 0x01, 0) for page in (0x80, 0xA0, 0xA0, 0xC0, 0xC0, 0xE0)]
        for name, prg, chr_, ram in (("SUROM", 512, 0, 7), ("SXROM", 512, 0, 9), ("SOROM", 256, 0, 8), ("SZROM", 256, 64, 8)):
            for region in ((), ("--region", "pal")):
                with self.subTest(name=name, region=region):
                    self.both(board_rom(1, 0, prg, chr_, registers, ram=ram), *region)

    def test_txsrom(self):
        """Board::Txsrom (mapper 118): MMC3 banking, per-slot CIRAM A10 nametables, and scanline IRQs."""
        for name, board in TXSROM_BOARDS.items():
            for region in ((), ("--region", "pal")):
                with self.subTest(name=name, region=region):
                    self.both(board_rom(*board, first=TXSROM_FIRST), *region)

    def test_cpu_counter_pages(self):
        """A12 changes between IRQ edges on a free-running processor counter."""
        # https://www.nesdev.org/wiki/INES_Mapper_168
        # https://www.nesdev.org/wiki/NES_2.0_Mapper_526
        for mapper, image in (
            (168, board_rom(168, 0, 64, 0, [(0x8000, 0, 0xCF, 0)] * 3 + [(0xC000, 0, 4, 0)],
                            [(0xC000, 4), (0xC000, 0)], ram=0, chr_ram=10)),
            # Exercise all eight CHR bank lines, including on turns with a PRG or timer write.
            (526, board_rom(526, 0, 256, 128, [(0x8000, 15, 0xFF, 0)], [(0x800D, 0), (0x800F, 0)],
                            more=NUMBER + [0x29, 7, 0xAA] + NUMBER + [0x9D, 0x00, 0x80])),
        ):
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(mapper=mapper, region=region):
                    self.both(image, "--region", region, headless=True)

    def test_multichip_pages(self):
        """Switch away from the MMC3 and back while rendering, banking and counting interrupts."""
        # https://www.nesdev.org/wiki/INES_Mapper_014
        # https://www.nesdev.org/wiki/INES_Mapper_116
        # https://www.nesdev.org/wiki/NES_2.0_Mapper_351
        # https://www.nesdev.org/wiki/NES_2.0_Mapper_556
        for mapper, sub, switch, mask, start in (
            (14, 0, 0xA131, 0xAA, 2),
            (116, 0, 0x4100, 7, 1),
            (116, 2, 0x4100, 7, 5),
            (351, 0, 0x5000, 0xFF, 0),
            (351, 0, 0x5002, 0x7F, 0),  # Includes joined memory, with PRG large enough for every bank.
            (556, 0, 0x5000, 0xFF, 0),
        ):
            first = (store(start, switch) if start else []) + TXSROM_FIRST
            rom = board_rom(mapper, sub, 256, 256, mmc3x_regs(switch, mask), TXSROM_ENDS,
                            first=first, chr_ram=7 if mapper == 351 else None)
            for region in ("ntsc", "pal"):
                with self.subTest(mapper=mapper, sub=sub, switch=switch, region=region):
                    self.both(rom, "--region", region, headless=True)

    def test_vram_pages(self):
        """Change the pattern RAM and nametable selection with MMC3 IRQs active."""
        for mapper, switch, mask in (
            (269, 0x5000, 0xFF), (356, 0x6000, 0x7F), (512, 0x4100, 3), (555, 0x5800, 15),
        ):
            rom = board_rom(mapper, 0, 256, 256, mmc3x_regs(switch, mask), TXSROM_ENDS,
                            first=TXSROM_FIRST, chr_ram=7)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(mapper=mapper, region=region):
                    self.both(rom, "--region", region, headless=True)

    def test_ppu_slot_pages(self):
        """Keep the last PPU slot, including switches into CPU modes that depend on it."""
        for mapper, sub, prg, switch, mask in (
            (176, 0, 256, 0x5010, 0xFF),
            (523, 0, 256, 0x5011, 0xFF),
            (268, 0, 256, 0x6001, 0xFF),
            (268, 0, 384, 0x6001, 0xFF),  # A25 does not wrap to the same page.
            (268, 0, 256, 0x6003, 0x7F),  # Small-game mode masks IRQ.
            (268, 0, 256, 0x6005, 0x10),  # PRG follows the PPU.
            (268, 6, 256, 0x6000, 0xFF),  # Separate PRG chips.
            (516, 0, 256, 0x801A, 0xFF),
        ):
            regs = mmc3x_regs(switch, mask)
            if mapper == 516:
                regs = [(0x8010, 15, 255, 0) if r[0] == switch else r for r in regs]
            rom = board_rom(mapper, sub, prg, 256, regs, TXSROM_ENDS, first=TXSROM_FIRST, chr_ram=7)
            for region in ("ntsc", "pal"):
                with self.subTest(mapper=mapper, sub=sub, prg=prg, switch=switch, region=region):
                    self.both(rom, "--region", region, headless=True)

    def test_slot_ram(self):
        """Read both 4 KiB pages with the work RAM enabled, disabled, protected or banked."""
        # https://www.nesdev.org/wiki/INES_Mapper_176
        # https://www.nesdev.org/wiki/NES_2.0_Mapper_268
        regs = [(0xA001, 0, 0xE3, 0), (0xA001, 0, 0, 0x80), (0xA001, 0, 3, 0xA0)]
        # Change both ends and bytes either side of the boundary, and mix in what is
        # actually read back. Some writes overlap the AA6023's registers.
        memory = []
        for addr in (0x6000, 0x6FFF, 0x7000, 0x70DC, 0x7FFF):
            lo, hi = addr & 255, addr >> 8
            # Add a different byte before XOR. Successful readback alone
            # would always cancel the seed and make the same picture.
            memory += NUMBER + [0x8D, lo, hi, 0xAD, lo, hi, 0x65, 0x11] + MIX
        for mapper, sub, shift in ((176, 0, 7), (176, 2, 9), (523, 0, 9), (268, 0, 7), (268, 2, 7)):
            rom = board_rom(mapper, sub, 256, 256, regs, TXSROM_ENDS, ram=shift, first=TXSROM_FIRST, more=memory)
            with self.subTest(mapper=mapper, sub=sub):
                self.both(rom, headless=True)

    def test_ppu_pic_lines(self):
        """Accumulate live bus addresses and pulse /IRQ while the picture chip can run behind."""
        # https://www.nesdev.org/wiki/NES_2.0_Mapper_355
        from test_board_pic import PORTA, PORTB, op, rom_of

        program = rom_of([], [
            op("MOVLW", 0x0E), op("TRIS", PORTA), op("BSF", PORTA, 0),
            op("MOVF", PORTB, 0), op("XORWF", 12, 1), op("MOVF", PORTA, 0), op("ADDWF", 13, 1),
            op("INCFSZ", 14, 1), op("GOTO", 0x103), op("BCF", PORTA, 0), op("GOTO", 0x102),
        ])
        rom = bytearray(board_rom(355, 0, 32, 0, anywhere(), ram=0))
        rom[14] = 1  # one miscellaneous ROM
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self.both(rom + program, "--region", region, headless=True)

    def test_pic_bus(self):
        """Use RAM mirrors, live I/O, open bus and PRG in the same inner loop."""
        # https://www.nesdev.org/wiki/CPU_memory_map
        # https://www.nesdev.org/wiki/NES_2.0_Mapper_355
        from test_board_pic import PORTB, op, rom_of

        program = rom_of([], [op("MOVF", PORTB, 0), op("XORWF", 12, 1), op("GOTO", 0x100)])
        # STA $1FFF, then EOR each read into a byte that changes the next iteration.
        accesses = NUMBER + [0x8D, 0xFF, 0x1F]
        for addr in (0x07FF, 0x0FFF, 0x17FF, 0x1FFF, 0x4017, 0x401F, 0x4020, 0x5FFF, 0x6000, 0x7FFF, 0x8000, 0xFFFF):
            accesses += [0x4D, addr & 0xFF, addr >> 8]
        rom = bytearray(board_rom(355, 0, 32, 0, anywhere(), ram=0, more=accesses + MIX))
        rom[14] = 1
        self.both(rom + program, headless=True)

    def test_pic_sample(self):
        """Keep the PIC on the live bus during a repeating DMC sample, including the wrap through $FFFF."""
        # https://www.nesdev.org/wiki/APU_DMC
        # https://www.nesdev.org/wiki/NES_2.0_Mapper_355
        from test_board_pic import PORTB, op, rom_of

        # Accumulate the input values during the sample in a register serialized with the board.
        program = rom_of([], [op("MOVF", PORTB, 0), op("ADDWF", 12, 1), op("GOTO", 0x100)])
        sample = store(0x4F, 0x4010) + store(0xFF, 0x4012) + store(8, 0x4013) + store(0x1F, 0x4015)
        rom = bytearray(board_rom(355, 0, 32, 0, anywhere(), ram=0, more=sample))
        rom[14] = 1
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self.both(rom + program, "--region", region, headless=True)

    def test_ppu_slot_pieces(self):
        """Cross tile boundaries with IRQs active and stop in the middle of fetches."""
        # https://www.nesdev.org/wiki/MMC3#IRQ_Specifics
        # https://www.nesdev.org/wiki/PPU_rendering#Cycles_1-256
        # Change the table used for the background, wait a variable number of CPU
        # cycles, then force the graphics and address latch up to date with $2007.
        reads = (NUMBER + [0x29, 0x10, 0x09, 0x80, 0x8D, 0, 0x20]
                 + NUMBER + [0x29, 0x0F, 0xAA] + again(BNE, [0xCA]) + [0xAD, 7, 0x20] + MIX)
        regs = [(0x8000, 0, 0x87, 0), (0x8001, 0, 0xFF, 0), (0xC000, 0, 15, 2)]
        for mapper in (268, 516):
            rom = board_rom(mapper, 0, 256, 256, regs, TXSROM_ENDS, first=TXSROM_FIRST, more=reads)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(mapper=mapper, region=region):
                    self.both(rom, "--region", region, headless=True)

    def test_ppu_slot_lines(self):
        """Span whole scanlines, then read the board between runs with changing scroll and banks."""
        # The fast path lends the IRQ counter to the scanline code. A long DEX/BNE without
        # cartridge writes or IRQs gives it several complete lines before CPU execution resumes.
        # https://www.nesdev.org/wiki/PPU_rendering#Cycles_337-340
        # https://www.nesdev.org/wiki/MMC3#IRQ_Specifics
        delay = store(0, 0xE000) + [0xA2, 0] + again(BNE, [0xCA])
        regs = [(0x8000, 0, 0x87, 0), (0x8001, 0, 0xFF, 0), (0xA000, 0, 1, 0)]
        for mapper, first, ram in (
            (176, [], 7), (523, [], 7), (268, [], 7), (333, [], 7), (516, [], 7),
            (176, store(0x20, 0x5010), 7),  # CHR RAM
            (268, store(0x03, 0x6004), 7),  # Mixed ROM and RAM
            (176, store(0x60, 0x5010), 0),  # No RAM, despite the board's RAM select
            (268, store(0x03, 0x6004), 0),
        ):
            rom = board_rom(mapper, 0, 256, 256, regs, first=first, chr_ram=ram, more=delay)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(mapper=mapper, first=first, ram=ram, region=region):
                    self.both(rom, "--region", region, headless=True)

    def test_slot_irq_boundaries(self):
        """A late or missing MMC3 IRQ changes subsequent writes and the saved state."""
        from test_frames_mmc3 import counting_rom

        # The handler uses the interrupted PC and X as random input. Keep the
        # background in the low half, then vary the sprite half and height.
        # https://www.nesdev.org/wiki/MMC3#IRQ_Specifics
        for mapper in (268, 516):
            for region, keep, fixed in (("ntsc", 0x80, 8), ("pal", 0x88, 0), ("dendy", 0xB8, 0)):
                with self.subTest(mapper=mapper, region=region):
                    rom = bytearray(counting_rom(keep, fixed))
                    rom[6:9] = bytes([(mapper & 15) << 4, (mapper & 0xF0) | 8, mapper >> 8])
                    self.both(rom, "--region", region, headless=True)

    def test_mmc3x(self):
        """Board::Mmc3x: TQROM (119, mixed CHR ROM/RAM), mappers 37/47, and PRG/WRAM/port variants."""
        for name, (mapper, sub, prg, chr_, regs, ends, ram, first, chr_ram) in MMC3X_BOARDS.items():
            for region in ((), ("--region", "pal")):
                with self.subTest(name=name, region=region):
                    self.both(board_rom(mapper, sub, prg, chr_, regs, ends, ram=ram, first=first, chr_ram=chr_ram),
                              *region)

    def test_oeka_quarters(self):
        """Leave rendering on across every bank transition and the short final quarter."""
        # https://www.nesdev.org/wiki/INES_Mapper_096
        # https://www.nesdev.org/wiki/PPU_scrolling
        def spin(loop, tables, indirect):
            # Wait in RAM reads until the NMI handler increments $14. Change
            # the scroll once per frame and leave each visible run intact.
            return (
                [0xA6, 0x14, 0xE4, 0x14, 0xF0, 0xFC]  # LDX $14, CPX $14, BEQ back
                + [0x8E, 0x05, 0x20, 0x8E, 0x05, 0x20]
                + [0x4C, loop & 0xFF, loop >> 8]
            )

        rom = board_rom(96, 0, 128, 0, anywhere(), ram=7, chr_ram=9, program=spin)
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self.both(rom, "--region", region, headless=True)

    def test_karaoke_and_oeka(self):
        """Mapper 188 (Karaoke Studio, 128/256 KiB) and mapper 96 (Oeka Kids, 32 KiB CHR RAM)."""
        images = {
            "mapper 188 (128 KiB)": board_rom(188, 0, 128, 0, KARAOKE_REGS, ram=0, calls=(0x20, 0xC0)),
            "mapper 188 (256 KiB)": board_rom(188, 0, 256, 0, KARAOKE_REGS, ram=0),
            "mapper 96 (32 KiB CHR RAM)": board_rom(96, 0, 128, 0, anywhere(), ram=7, chr_ram=9),
        }
        for region in ((), ("--region", "pal")):
            for name, rom in images.items():
                with self.subTest(name=name, region=region):
                    self.both(rom, *region)

    def test_counters_on_pal(self):
        """There the picture goes on by 3.2 dots a cycle, so a block ends elsewhere."""
        counting = {name: KONAMI[name] for name in ("VRC4c", "VRC4e")}
        counting["LZ93D50"] = BANDAI["LZ93D50"]
        for mapper in (18, 65, 67, 73):
            counting[f"mapper {mapper}"] = FILES[f"mapper {mapper}, submapper 0"]
        self.each(counting, "--region", "pal")
        self.each(CHIPS, "--region", "pal", listens=False)


if __name__ == "__main__":
    unittest.main()
