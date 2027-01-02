"""tools/clocked: the step machine that counts every cycle, against `ratnes`, on images made here.

The program is of the kind that the tool is for. A loop that waits for the next vertical blank stirs a
number, so every cycle that a frame takes shows in RAM. NMI stays on while the handler works, and some
handlers are longer than a frame. Sprite DMA, the sample channel at every rate, reads of both
controllers while a sample plays, and switches of the picture come at changing moments.

A second program is for AxROM with character RAM: it draws tiles and names of its own, blanks the top of
the picture, waits for sprite 0 and then moves the picture, runs a routine in RAM that switches banks
and the nametable, and reads video memory back.

A third is for the MMC5: its line counter interrupts the program at moments that move, also while it holds
interrupts back, and the picture goes off and on again in the middle of a frame.

The other two are for unofficial opcodes, and for code at addresses where nothing is connected.
"""
import os
import random
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [ROOT, os.path.dirname(os.path.abspath(__file__))]
import harness
from tools.kit import boards, image, listing
FRAMES = 400


def asm(org, items):
    """Bytes as they are; ("name",) is a label; (opcode, "name") an instruction with its address, or
    with the distance to it if it is a branch."""
    places, at = {}, org
    for it in items:
        if isinstance(it, bytes):
            at += len(it)
        elif len(it) == 1:
            places[it[0]] = at
        else:
            at += 2 if it[0] & 0x1F == 0x10 else 3
    out = b""
    for it in items:
        if isinstance(it, bytes):
            out += it
        elif len(it) == 2:
            to = places[it[1]]
            if it[0] & 0x1F == 0x10:
                far = to - org - len(out) - 2
                assert -128 <= far < 128, it
                out += bytes([it[0], far & 0xFF])
            else:
                out += bytes([it[0], to & 0xFF, to >> 8])
    return out


def h(text):
    return bytes.fromhex(text)


def game(seed):
    rnd = random.Random(seed)
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    reset = asm(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20"),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        lda_sta(0x1E, 0x2001), lda_sta(0x40, 0x4017), lda_sta(0x90, 0x2000),
        ("idle",), h("A5 1A 65 34 85 34"), (0x4C, "idle")])
    # $1A counts frames, $1B says that a handler is at work, $34 is stirred, $50 counts nested handlers,
    # $04/$05 are the pads and $06/$07 what they were
    busy = []
    for i in range(5):  # LDX $34 or a pad; count down; then something that depends on the time
        busy += [bytes([0xA6, rnd.choice([0x34, 0x34, 0x04, 0x1A])]), ("b%d" % i,), h("CA"), (0xD0, "b%d" % i),
                 h("A5 34 69") + bytes([rnd.randrange(256)]) + h("85 34")]
    nmi = asm(0xD000, [
        h("08 48 8A 48 98 48 AD 02 20 A4 1B"), (0xF0, "first"), (0x4C, "nested"), ("first",),
        h("E6 1B E6 1A"), lda_sta(0, 0x2003), lda_sta(2, 0x4014),
        lda_sta(0x10, 0x2000), lda_sta(0x90, 0x2000),
        # both controllers, as they are read while a sample may stop the processor
        h("A2 01 8E 16 40 CA 8E 16 40 A0 08"),
        ("pad",), h("AD 16 40 4A 26 04 AD 17 40 4A 26 05 88" if seed % 2 else "BD 16 40 4A 26 04 E8 BD 16 40 4A 26 05 CA 88"), (0xD0, "pad")]
        + busy + [
        # A starts a sample whose place, length and rate depend on $34; B ends it
        h("A5 04 29 80"), (0xF0, "no_a"),
        h("A5 34 29 4F 8D 10 40 A5 34 8D 12 40 29 03 8D 13 40"),
        lda_sta(0x0F, 0x4015), lda_sta(0x1F, 0x4015), ("no_a",),
        h("A5 04 29 40"), (0xF0, "no_b"), lda_sta(0x0F, 0x4015), ("no_b",),
        # Down switches the picture off, Up on
        h("A5 04 29 04"), (0xF0, "no_d"), lda_sta(0, 0x2001), ("no_d",),
        h("A5 04 29 08"), (0xF0, "no_u"), lda_sta(0x1E, 0x2001), ("no_u",),
        # Start: a handler longer than a frame. LDY #30; LDX #0; DEX; BNE; DEY; BNE
        h("A5 04 29 10"), (0xF0, "short"),
        h("A0") + bytes([rnd.randrange(20, 50)]) + h("A2 00"), ("long",), h("CA"), (0xD0, "long"), h("88"), (0xD0, "long"), ("short",),
        # a bank by the low bits of $34, through a table: the board sees both values
        h("A5 34 29 03 A8 B9 00 FF 99 00 FF 20 00 80"),
        h("A9 00 85 1B"), (0x4C, "out"),
        ("nested",), h("E6 50 A5 34 65 1A 85 51 A0 01 B9 00 FF 99 00 FF 20 00 80"),
        ("out",), h("68 A8 68 AA 68 28 40")])
    banks = b"".join((bytes([0xA5, 0x34, 0x69, 17 * n + 1, 0x9D, 0x00, 0x03, 0xE6, 0x60 + n, 0x60])).ljust(0x4000, bytes([n])) for n in range(3))
    last = bytearray(rnd.randrange(256) for _ in range(0x4000))
    for at, code in ((0xC000, reset), (0xD000, nmi), (0xFF00, bytes([0, 1, 2, 1])), (0xFFFA, h("00 D0 00 C0 00 C0"))):
        last[at - 0xC000:at - 0xC000 + len(code)] = code
    return harness.ines(banks + bytes(last), mapper=2)


def branch_game(seed):
    """Waits in a taken branch, which looks for interrupts before its last cycle, while a sample that loops stops the
    processor every 432 cycles. What the stack still holds tells after which instruction the interrupt was taken.
    https://www.nesdev.org/wiki/CPU_interrupts#Branch_instructions_and_interrupts"""
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    reset = asm(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20"),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        lda_sta(0x40, 0x4017), lda_sta(0x4F, 0x4010), lda_sta(seed, 0x4012), lda_sta(0xFF, 0x4013), lda_sta(0x10, 0x4015),
        lda_sta(0x90, 0x2000), ("idle",), h("B8"), (0x50, "idle")])
    nmi = asm(0xD000, [h("E6 1A A6 1A"), ("b",), h("CA"), (0xD0, "b"), h("40")])
    last = bytearray(0x4000)
    for at, code in ((0xC000, reset), (0xD000, nmi), (0xFFFA, h("00 D0 00 C0 00 C0"))):
        last[at - 0xC000:at - 0xC000 + len(code)] = code
    return harness.ines(bytes(0x4000) + bytes(last), mapper=2)


def twice_game(seed):
    """Starts a sample of 17 bytes again and again, at ever other moments of the channel's 432 cycles for a byte. When the
    first byte comes just before it is needed, the second one stops the same instruction once more.
    https://www.nesdev.org/wiki/DMA#DMC_DMA"""
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    reset = asm(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20"),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        lda_sta(0x40, 0x4017), lda_sta(0x0F, 0x4010), lda_sta(seed, 0x4012), lda_sta(0x01, 0x4013), lda_sta(0x90, 0x2000),
        ("again",), lda_sta(0x00, 0x4015), h("E6 30 A5 30 09 80 AA"), ("wait",), h("CA"), (0xD0, "wait"),
        lda_sta(0x10, 0x4015), h("20 00 D1 20 00 D1 20 00 D1 E6 31 B8"), (0x50, "again")])
    last = bytearray(0x4000)
    for at, code in ((0xC000, reset), (0xD000, h("E6 1A 40")), (0xD100, h("60")), (0xFFFA, h("00 D0 00 C0 00 C0"))):
        last[at - 0xC000:at - 0xC000 + len(code)] = code
    return harness.ines(bytes(0x4000) + bytes(last), mapper=2)


def chr_game(seed):
    """The same as a CNROM game: four banks of patterns in ROM, by which the hits differ, and both nametables."""
    return split_game(seed, 3)


def latch_game(seed):
    """The same on an MMC2: 16 banks of 8 KiB, and 32 of patterns, which tiles FD and FE of the picture and of nine
    sprites switch while it is drawn. $34 sets all six registers in the middle of the picture."""
    return split_game(seed, 9)


def split_game(seed, mapper=7):
    """Four banks of 32 KiB that agree in the upper half. $10 is the scroll x, $11 the scroll y, $12/$13 the
    place of sprite 0, $14 how long the top stays dark, $20 counts hits, $21 frames without one."""
    rnd = random.Random(seed)
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    tiles = bytes(8) + bytes(8) + bytes(rnd.choice([0, 0, 0x10, 0x81, 0xFF]) for _ in range(48 + 64))
    stub = h("99 00 A0 60" if mapper == 9 else "99 00 FF 60")  # STA $FF00,Y; RTS
    more, chips = [], []
    if mapper == 9:     # eight sprites more, and the other registers
        more = [h("A2 1F"), ("more",), h("BD 20 C8 9D 04 02 CA"), (0x10, "more")]
        chips = [h("A5 34 8D 00 B0 4A 8D 00 D0 65 1A 8D 00 C0 2A 8D 00 E0 8D 00 F0")]
    copy = lambda src, page: [h("A2 00"), ("c%d" % page,), bytes([0xBD, src & 0xFF, src >> 8, 0x8D, 0x07, 0x20, 0xE8]), (0xD0, "c%d" % page)]
    reset = asm(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20"),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        h("A2 03"), ("st",), h("BD 00 C8 95 40 CA"), (0x10, "st"),  # the routine goes to $0040
        lda_sta(0, 0x2006), lda_sta(0, 0x2006)] + copy(0xC900, 1) + [
        # both nametables, 1 KiB each, the board's bit first
        h("A9 10 A0 10 20 40 00"), lda_sta(0x20 if mapper == 7 else 0x2C, 0x2006), lda_sta(0, 0x2006)] + copy(0xCA00, 2) + copy(0xCB00, 3) + copy(0xCC00, 4) + copy(0xCD00, 5) + [
        h("A9 00 A0 00 20 40 00"), lda_sta(0x20, 0x2006), lda_sta(0, 0x2006)] + copy(0xCD00, 6) + copy(0xCC00, 7) + copy(0xCB00, 8) + copy(0xCA00, 9) + [
        h("A2 00 A9 F8"), ("oam",), h("9D 00 02 E8"), (0xD0, "oam")] + more + [
        bytes([0xA9, 0x20 + rnd.randrange(16), 0x85, 0x12, 0xA9, rnd.randrange(256), 0x85, 0x13, 0xA9, 4, 0x85, 0x14]),
        bytes([0xA9, rnd.randrange(4), 0x8D, 0x01, 0x02, 0xA9, rnd.choice([0, 0x40, 0x80, 0xC0]), 0x8D, 0x02, 0x02]),
        lda_sta(0x40, 0x4017), h("2C 02 20"), lda_sta(0x90, 0x2000),
        ("idle",), h("A5 1A 65 34 85 34"), (0x4C, "idle")])
    ctrl = 0x80 | rnd.choice([0, 0, 0x08, 0x10, 0x20])
    if ctrl & 0x10:
        tiles = tiles + bytes(256 - len(tiles))
    nmi = asm(0xD000, [
        h("48 8A 48 98 48 E6 1A"), lda_sta(0, 0x2001),
        # video memory read back into $30: an address that moves with $34
        h("AD 02 20 A9 00 8D 06 20 A5 34 29 7F 8D 06 20 AD 07 20 AD 07 20 85 30"),
        h("A5 12 8D 00 02 A5 13 8D 03 02"), lda_sta(0, 0x2003), lda_sta(2, 0x4014),
        h("A2 01 8E 16 40 CA 8E 16 40 A0 08"),
        ("pad",), h("AD 16 40 4A 26 04 AD 17 40 4A 26 05 88"), (0xD0, "pad"),
        # pad 1 moves the picture, pad 2 the sprite
        h("A5 04 18 65 10 85 10 A5 04 4A 4A 4A 65 11 85 11 A5 05 18 65 13 85 13 A5 05 29 03 18 69 20 85 12"),
        # the top stays dark for $14 times some lines
        h("A6 14"), ("o",), h("A0 60"), ("i",), h("88"), (0xD0, "i"), h("CA"), (0xD0, "o"),
        h("AD 02 20 A5 10 8D 05 20 A5 11 8D 05 20"), lda_sta(ctrl, 0x2000), h("A5 11 29 1F 09 20 8D 06 20 A5 10 8D 06 20"), lda_sta(0x1E, 0x2001),
        h("A2 00 A0 06"), ("hit",), h("2C 02 20"), (0x70, "yes"), h("CA"), (0xD0, "hit"), h("88"), (0xD0, "hit"), h("E6 21"), (0x4C, "on"),
        ("yes",), h("E6 20 A5 34 69 05 85 34"),
        ("on",)] + chips + [h("A5 34 29 13 A8 20 40 00 20 00 80"),  # a bank and a nametable by $34, by the routine in RAM
        h("AD F3 AF 45 31 85 31" if mapper == 9 else "A5 34 8D 06 20 8D 06 20 AD F3 7F 45 31 85 31"),   # nothing is at $7FF3
        h("68 A8 68 AA 68 40")])
    bank = lambda n: bytes([0xA5, 0x34, 0x69, 17 * n + 1, 0x9D, 0x00, 0x03, 0xE6, 0x60 + n, 0x60]).ljust(0x4000, bytes([n]))
    top = bytearray(rnd.randrange(256) for _ in range(0x4000))
    names = bytes(rnd.choice([0, 0, 1, 2, 3, 4, 5, 6, 7] + [0xFD, 0xFE] * (mapper == 9)) for _ in range(0x400))
    table = bytes(k & 0x13 for k in range(0x20))
    for at, code in ((0xC000, reset), (0xC800, stub), (0xC900, tiles.ljust(256, bytes(1))), (0xCA00, names), (0xD000, nmi), (0xFF00, table), (0xFFFA, h("00 D0 00 C0 00 C0"))):
        top[at - 0xC000:at - 0xC000 + len(code)] = code
    if mapper == 3:
        chars = [tiles[:16] + bytes(rnd.choice([0, 0, 0x10, 0x81, 0xFF]) for _ in range(112)) for _ in range(4)]
        image = bytearray(harness.ines(bank(0) + bytes(top), b"".join(c.ljust(0x1000, bytes(1)) * 2 for c in chars), 3, seed & 1))
        image[7] |= 8
        return bytes(image)
    if mapper == 9:
        sprites = b"".join(bytes([rnd.randrange(0x18, 0xC0), rnd.choice([0xFD, 0xFE, 1, 2]), rnd.randrange(4) | rnd.choice([0, 0x40, 0x80]), rnd.randrange(256)]) for _ in range(8))
        top[0x820:0x840] = sprites
        chars = b"".join(bytes(rnd.choice([0, 0, 0x10, 0x81, 0xFF]) for _ in range(0x1000)) for _ in range(32))
        return harness.ines(b"".join(bank(n & 3)[:0x2000] for n in range(14)) + bytes(top), chars, 9, seed & 1)
    image = bytearray(harness.ines(b"".join(bank(n) + bytes(top) for n in range(4)), mapper=7))
    image[7] |= 8   # NES 2.0: 8 KiB of character RAM and nothing at $6000
    image[11] = 7
    return bytes(image)


def odd_game(seed):
    """The handler is a row of unofficial opcodes. All that they leave behind, flags too, goes into $34, and
    the loop that waits stirs that number, so a wrong cycle shows as well."""
    rnd = random.Random(seed)
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    reset = asm(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20"),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        h("A2 3F A9 03"), ("ptr",), h("95 80 CA"), (0x10, "ptr"),   # every pointer at $80 to $BF is $0303
        lda_sta(0x40, 0x4017), lda_sta(0x90, 0x2000),
        ("idle",), h("A5 1A 65 34 85 34"), (0x4C, "idle")])
    rows = [(c, m) for c in (0x00, 0x20, 0x40, 0x60, 0xC0, 0xE0) for m in (0x07, 0x17, 0x0F, 0x1F, 0x1B, 0x03, 0x13)]
    zp = lambda: rnd.randrange(0x40, 0x60)
    some = [0xA7, 0xB7, 0xAF, 0xBF, 0xA3, 0xB3, 0x87, 0x97, 0x8F, 0x83, 0x0B, 0x2B, 0x4B, 0x6B, 0xCB, 0xEB, 0x80, 0x82, 0x89, 0xC2, 0xE2,
            0x1A, 0x3A, 0x5A, 0x7A, 0xDA, 0xFA, 0x04, 0x44, 0x64, 0x14, 0x34, 0x54, 0x74, 0xD4, 0xF4, 0x0C, 0x1C, 0x3C, 0x5C, 0x7C, 0xDC, 0xFC]
    ops = [c + m for c, m in rows] + some
    rnd.shuffle(ops)
    body = []
    for op in ops:
        low = op & 0x1F
        if low in (0x1A,):
            arg = b""
        elif low in (0x00, 0x02, 0x09, 0x0B):
            arg = bytes([rnd.randrange(256)])
        elif low in (0x03, 0x13):
            arg = bytes([0x80 + rnd.randrange(0x1F)])
        elif low in (0x04, 0x07, 0x14, 0x17):
            arg = bytes([zp()])
        else:
            arg = bytes([rnd.randrange(256), rnd.choice([3, 4])])
        # A, X below 32, Y below 32 and the carry from $34; the opcode; then P + A + X + Y into $34
        body += [h("A5 34 29 1F AA 49 15 A8 A5 34 0A 69") + bytes([rnd.randrange(256)]), bytes([op]) + arg,
                 h("85 35 08 68 65 35 86 35 65 35 84 35 65 35 65 34 85 34")]
    nmi = asm(0xD000, [h("08 48 8A 48 98 48 AD 02 20 E6 1A")] + body + [h("68 A8 68 AA 68 28 40")])
    last = bytearray(0x4000)
    for at, code in ((0xC000, reset), (0xD000, nmi), (0xFFFA, h("00 D0 00 C0 00 C0"))):
        last[at - 0xC000:at - 0xC000 + len(code)] = code
    return harness.ines(bytes(0x4000) + bytes(last), mapper=2)


def open_game(seed):
    """Every frame the handler jumps to an address between $5000 and $7FFF, where an AxROM board has nothing,
    with registers and memory that depend on $34. The CPU then runs what is left on the bus, starting with the
    upper byte of the address, until it gets to $8000 or BRK takes it out. $41 to $44 count how it came back."""
    rnd = random.Random(seed)
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    reset = asm(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20"),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        h("A2 00"), ("mem",), h("BD 00 C8 95 00 9D 00 03 A9 F8 9D 00 02 CA"), (0xD0, "mem"),
        lda_sta(0, 0x2003), lda_sta(2, 0x4014),   # no sprite is on the picture, if a stray write shows it
        lda_sta(0x40, 0x4017), lda_sta(0x90, 0x2000),
        ("idle",), h("A5 1A 65 34 85 34"), (0x4C, "idle")])
    nmi = asm(0xD000, [
        h("48 E6 1A A2 FF 9A"), lda_sta(0x90, 0x2000), h("2C 02 20 A5 34"),
        # the page: a table by the frame; the rest of the address and the registers: $34
        h("A5 1A 29 3F A8 B9 00 CA 85 11 A5 34 85 10 0A 85 75 49 5A 29 1F AA A5 34 4A A8 A5 34 6C 10 00")])
    back = lambda n: bytes([0xE6, 0x40 + n]) + h("A2 FF 9A 4C") + bytes([len(reset) - 9 & 0xFF, 0xC0])
    pages = bytes(rnd.choice([p for p in range(0x50, 0x80) if p not in (0x52, 0x58, 0x5A, 0x5E, 0x5F, 0x62, 0x72)]) for _ in range(64))
    low = bytearray(b"\xEA" * 0x4000)
    low[0x20:0x20 + 8] = back(1)
    high = bytearray(b"\xEA" * 0x4000)
    fill = bytes(rnd.choice([0x75, 0x65, 0x6D, 0x4A, 0xE5, 0xC5, 0xD5, 0x29, 0x09, 0x35, 0x18, 0xA5, 0xB5, 0x95, 0x85, 0xF6, 0xE6, 0x06, 0x24, 0x2A, 0x90, 0x70, 0x05, 0x7D, 0x71, 0x08, 0x68, 0x48]) for _ in range(256))
    for at, code in ((0xC000, reset), (0xC800, fill), (0xCA00, pages), (0xD000, nmi), (0xE000, back(2)), (0xE100, b"\x40"),
                     (0xFFFA, h("00 D0 00 C0") + (h("00 E0") if seed % 2 else h("00 E1")))):
        high[at - 0xC000:at - 0xC000 + len(code)] = code
    image = bytearray(harness.ines(bytes(low + high), mapper=7))
    image[7] |= 8   # NES 2.0: 8 KiB of character RAM and nothing at $6000
    image[11] = 7
    return bytes(image)


def line_game(seed):
    """An MMC5 game with eight pages of 8 KiB in one of the four modes. $34 is stirred by the waiting loop, by both
    handlers and by a routine in every page. It decides the line of the next interrupt and what that does: ask for
    another one, ask for none, switch the picture off and on again, or multiply. $61 counts interrupts, $62 the times
    that the picture went off, and $68 to $6F how often the routine of each page ran."""
    rnd = random.Random(seed)
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    mode = seed % 4
    reset = asm(0xE100, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20"), lda_sta(mode, 0x5100),
        lda_sta(0x80, 0x5114), lda_sta(0x81, 0x5115), lda_sta(0x82, 0x5116), lda_sta(0xFF, 0x5117),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        lda_sta(0x40, 0x4017), lda_sta(0x90, 0x2000), h("58"),
        ("idle",), h("E6 34 18 A5 34 65 1A 85 34"), (0x4C, "idle")])
    wait = lambda n: [bytes([0xA6, rnd.choice([0x34, 0x34, 0x04, 0x1A])]), ("d%d" % n,), h("CA"), (0xD0, "d%d" % n)]
    nmi = asm(0xE200, [
        h("48 8A 48 98 48 E6 1A AD 02 20"), lda_sta(rnd.choice([0x1E, 0x08, 0x10]), 0x2001),
        lda_sta(0, 0x2003), lda_sta(2, 0x4014),
        h("A5 34 29 7F 8D 03 52"), lda_sta(0x80, 0x5204), h("58"),
        h("A2 01 8E 16 40 CA 8E 16 40 A0 08"),
        ("pad",), h("AD 16 40 4A 26 04 AD 17 40 4A 26 05 88"), (0xD0, "pad")] + wait(0) + [
        # A starts a sample, which may loop; whether one plays is all that $4015 is asked for
        h("A5 04 10"), bytes([22]), h("A5 34 29 4F 8D 10 40 A9 00 8D 12 40 A9 01 8D 13 40"), lda_sta(0x10, 0x4015),
        h("AD 15 40 29 10 18 65 35 85 35"),
        h("08 78")] + wait(1) + [h("28")] + wait(2) + [     # interrupts are held back for a while
        # every page in turn, in each window that the mode has
        h("A5 34 29 07 09 80 8D 14 51 20 00 80 A5 34 4A 29 07 09 80 8D 15 51 20 00 A0"),
        h("A5 34 29 07 09 80 8D 16 51 20 00 C0"),
        h("68 A8 68 AA 68 40")])
    irq = asm(0xE400, [
        h("48 8A 48 E6 61 AD 04 52 65 34 85 34 29 03 AA CA"), (0x30, "more"), (0xF0, "none"), h("CA"), (0xF0, "dark"),
        h("A5 34 8D 05 52 A5 1A 8D 06 52 AD 05 52 6D 06 52 65 34 85 34"), (0x4C, "out"),
        ("more",), h("A5 34 4A 69 10 8D 03 52"), (0x4C, "out"),
        ("none",), lda_sta(0, 0x5204), (0x4C, "out"),
        ("dark",), h("E6 62"), lda_sta(0, 0x2001), h("A5 34 29 3F AA"), ("d",), h("CA"), (0x10, "d"), lda_sta(0x1E, 0x2001), h("A5 34 29 0F 69 01 8D 03 52"),
        ("out",), h("68 AA 68 40")])
    pages = [bytearray((bytes([0xA5, 0x34, 0x69, 17 * n + 1, 0x85, 0x34, 0xE6, 0x68 + n, 0x60])).ljust(0x2000, bytes([n]))) for n in range(8)]
    for at, code in ((0xE100, reset), (0xE200, nmi), (0xE400, irq), (0xFFFA, h("00 E2 00 E1 00 E4"))):
        pages[7][at - 0xE000:at - 0xE000 + len(code)] = code
    out = bytearray(harness.ines(b"".join(bytes(p) for p in pages), bytes(0x2000), mapper=5))
    out[7] |= 8   # NES 2.0: no RAM on the cartridge
    return bytes(out)


def poll_game(seed):
    """Starts a short sample in every frame and asks $4015 until it has ended. The last byte often comes in the very
    cycle of such a read, which the processor then repeats: https://www.nesdev.org/wiki/DMA#Register_conflicts"""
    rnd = random.Random(seed)
    lda_sta = lambda v, reg: bytes([0xA9, v, 0x8D, reg & 0xFF, reg >> 8])
    reset = asm(0xC000, [
        h("78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20"),
        ("w1",), h("2C 02 20"), (0x10, "w1"), ("w2",), h("2C 02 20"), (0x10, "w2"),
        lda_sta(0x40, 0x4017), lda_sta(0x90, 0x2000), ("idle",), h("E6 36"), (0x4C, "idle")])
    # $34 depends on how often each frame had to ask, and decides when the next sample starts
    nmi = asm(0xD000, [
        h("E6 1A A5 34 4A AA"), ("d",), h("CA"), (0x10, "d"), h("A5 34 29 01 F0 00"),
        lda_sta(rnd.choice([0x0D, 0x0E, 0x0F]), 0x4010), lda_sta(0, 0x4012), lda_sta(seed % 2, 0x4013), lda_sta(0x10, 0x4015),
        ("ask",), h("E6 35")] + [h("EA")] * (seed % 5) + [h("AD 15 40 29 10"), (0xD0, "ask"),
        h("A5 34 0A 65 35 85 34 40")])
    high = bytearray(b"\xEA" * 0x8000)
    for at, code in ((0xC000, reset), (0xD000, nmi), (0xFFFA, h("00 D0 00 C0 00 C0"))):
        high[at - 0x8000:at - 0x8000 + len(code)] = code
    return harness.ines(bytes(high), bytes(0x2000))


def inputs(seed):
    """Buttons held for some frames; seldom Start, which makes long handlers."""
    rnd, out, now = random.Random(seed), [], [0, 0]
    for _ in range(FRAMES):
        for k in (0, 1):
            if rnd.random() < 0.3:
                now[k] = rnd.choice([0, 1, 2, 0x10, 0x20, 0x40, 0x80, 0x81, 0xFF if k else 0x82, 8 if rnd.random() < 0.3 else 1])
        out.append(tuple(now))
    return out


class ClockedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness.need_c()
        cls.dir = tempfile.TemporaryDirectory()
        cls.tool = os.path.join(cls.dir.name, "ckrun")
        subprocess.run(["make", "-s", "-C", os.path.join(ROOT, "tools", "clocked"), "OUT=" + cls.dir.name], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def path(self, name):
        return os.path.join(self.dir.name, name)

    def theirs(self, rom, pads, dot, get):
        """RAM at the start of every vertical blank, from `ratnes pipe`."""
        cmds = "".join("step_n 1 %02x %02x\npeek 0000 2048\n" % p for p in pads) + "quit\n"
        res = subprocess.run([harness.RATNES, "pipe", rom, "--power-on-dot-offset", str(dot), "--power-on-get-first", str(get)],
                             input=cmds.encode(), capture_output=True, timeout=300)
        lines = [l for l in res.stdout.decode().splitlines() if l.startswith("ok peek")]
        self.assertEqual(len(lines), len(pads), res.stdout[-300:])
        return b"".join(bytes.fromhex(l.split()[3]) for l in lines)

    def compare(self, seed, dot, get, make=game, more=()):
        rom, pads, trace = self.path("g.nes"), self.path("g.pads"), self.path("g.ram")
        with open(rom, "wb") as f:
            f.write(make(seed))
        given = inputs(seed)
        with open(pads, "w") as f:
            f.write("".join("%02X %02X\n" % p for p in given))
        want = self.theirs(rom, given, dot, get)
        with open(trace, "wb") as f:
            f.write(want)
        res = subprocess.run([self.tool, rom, pads, "--dot-offset", str(dot), "--get-first", str(get), "--compare", trace, *more], capture_output=True, text=True, timeout=120)
        self.assertEqual(res.returncode, 0, "seed %d, dot offset %d, get first %d: %s" % (seed, dot, get, res.stdout + res.stderr))
        self.assertIn("%d frames equal" % FRAMES, res.stdout)
        self.last, self.want, self.out = want[-2048:], want, res.stdout
        return self.last[0x50], sum(self.last[0x60:0x64])

    def test_equal_to_ratnes_in_every_frame(self):
        nested = switched = 0
        for seed in range(12):
            a, b = self.compare(seed, seed % 3, seed // 3 % 2)
            nested, switched = nested + a, switched + b
        self.assertGreater(nested, 0)      # the games did what they are here for
        self.assertGreater(switched, 0)

    def test_reads_of_4015_while_the_last_byte_comes(self):
        ends = set()
        for seed in range(6):
            self.compare(seed, seed % 3, seed % 2, poll_game)
            ends |= {self.want[f * 2048 + 0x34] for f in range(FRAMES)}
        self.assertGreater(len(ends), 100)

    def test_reports_who_writes_and_what_runs(self):
        self.compare(3, 0, 0, split_game, ["--ram-code", "--watch", "1A-1A", "--reach", "0:C000,1:8000,3:FFF0"])
        lines = [l.split() for l in self.out.splitlines()]
        now, changes = 0, {}
        for l in lines:
            if len(l) == 5 and l[3] == "001A":      # frame N B:AAAA 001A old>new
                old, new = (int(x, 16) for x in l[4].split(">"))
                self.assertEqual(old, now)
                changes[int(l[1])] = now = new
        now = 0
        for f in range(FRAMES):
            now = changes.get(f, now)
            self.assertEqual(self.want[f * 2048 + 0x1A], now, "frame %d" % f)
        self.assertGreater(len(changes), FRAMES // 2)
        runs = {l[3]: int(l[1]) for l in lines if len(l) == 4 and l[2] == "runs"}
        self.assertEqual(runs["0:C000"], 0)
        self.assertIn("1:8000", runs)
        self.assertNotIn("3:FFF0", runs)            # there is no code

    def test_the_places_that_run(self):
        """Every instruction in ROM is counted once, under the name that tools/kit gives its place."""
        for make, mapper in ((game, 2), (chr_game, 3), (split_game, 7), (line_game, 5), (latch_game, 9)):
            cover = self.path("cover.txt")
            self.compare(1, 0, 0, make, ["--ram-code", "--cover", cover])
            with open(self.path("g.nes"), "rb") as f:
                im = image.parse(f.read())
            self.assertEqual(im.mapper, mapper)
            board = boards.board(im)
            with open(cover) as f:
                rows = [line.split() for line in f]
            ran, every = sum(int(n) for _, n in rows), int(self.out.split(" instructions")[0].split()[-1])
            self.assertTrue(ran == every if make in (game, line_game) else every * 0.99 < ran < every, (ran, every))     # the others run a routine in RAM
            names = [board.name(board.parse(p)) for p, _ in rows]
            if make is line_game:       # a page can stand in any window: the tool names the one in which it ran, the kit its usual one
                names = [p[:3] + "%04X" % (int(p[3:], 16) & 0xE000 | int(n[3:], 16) & 0x1FFF) if p[:3] == n[:3] else n for n, (p, _) in zip(names, rows)]
            self.assertEqual(names, [p for p, _ in rows])
            it = listing.Listing(im, [(board.parse(p), int(p.split(":")[1], 16)) for p, _ in rows])
            self.assertLessEqual({board.parse(p) for p, _ in rows}, set(it.code))

    def test_axrom_with_sprite_0_and_code_in_ram(self):
        hits = misses = switched = 0
        for seed in range(12):
            switched += self.compare(seed, seed % 3, seed // 3 % 2, split_game, ["--ram-code"])[1]
            hits, misses = hits + self.last[0x20], misses + self.last[0x21]
        self.assertGreater(hits, 300)
        self.assertGreater(misses, 100)
        self.assertGreater(switched, 0)

    def test_cnrom_with_sprite_0_and_both_nametables(self):
        hits = misses = 0
        for seed in range(12):
            self.compare(seed, seed % 3, seed // 3 % 2, chr_game, ["--ram-code"])
            hits, misses = hits + self.last[0x20], misses + self.last[0x21]
        self.assertGreater(hits, 300)
        self.assertGreater(misses, 100)

    def test_branch_that_waits_for_a_sample(self):
        for seed in range(6):
            self.compare(seed, seed % 3, seed // 3, branch_game)

    def test_instruction_that_waits_for_two_samples(self):
        for seed in range(6):
            self.compare(seed, seed % 3, seed // 3, twice_game)

    def test_mmc2_whose_tiles_switch_the_patterns(self):
        hits = misses = switched = 0
        for seed in range(12):
            switched += self.compare(seed, seed % 3, seed // 3 % 2, latch_game, ["--ram-code"])[1]
            hits, misses = hits + self.last[0x20], misses + self.last[0x21]
        self.assertGreater(hits, 300)
        self.assertGreater(misses, 10)      # the sprite is seldom empty here
        self.assertGreater(switched, 0)

    def test_mmc5_with_interrupts_by_line(self):
        ran, dark, pages = 0, 0, [0] * 8
        for seed in range(24):
            self.compare(seed, seed % 3, seed // 4 % 2, line_game)
            ran, dark = ran + self.last[0x61], dark + self.last[0x62]
            pages = [a + b for a, b in zip(pages, self.last[0x68:0x70])]
        self.assertGreater(ran, 1000)      # the counters wrap, so these are the least that ran
        self.assertGreater(dark, 200)
        self.assertGreater(min(pages), 0)

    def test_unofficial_opcodes(self):
        ends = set()
        for seed in range(6):
            self.compare(seed, seed % 3, seed % 2, odd_game, ["--unofficial"])
            ends.add(self.last[0x34])
        self.assertGreater(len(ends), 1)

    def test_code_where_nothing_is_connected(self):
        """Such a program often ends in an opcode that stops the processor, or in something the tool doesn't model.
        So each one is compared up to the frame before."""
        frames = opened = 0
        rom, pads, trace = self.path("o.nes"), self.path("o.pads"), self.path("o.ram")
        for seed in range(60):
            with open(rom, "wb") as f:
                f.write(open_game(seed))
            phase = ["--dot-offset", str(seed % 3), "--get-first", str(seed // 3 % 2), "--ram-code", "--unofficial", "--open-bus"]
            given = inputs(seed)[:60]
            for attempt in range(2):
                with open(pads, "w") as f:
                    f.write("".join("%02X %02X\n" % p for p in given))
                res = subprocess.run([self.tool, rom, pads, *phase], capture_output=True, text=True, timeout=120)
                if res.stdout.startswith("frame "):
                    given = given[:int(res.stdout.split()[1].rstrip(":"))]
            with open(trace, "wb") as f:
                f.write(self.theirs(rom, given, seed % 3, seed // 3 % 2))
            res = subprocess.run([self.tool, rom, pads, *phase, "--compare", trace], capture_output=True, text=True, timeout=120)
            self.assertEqual(res.returncode, 0, "seed %d: %s" % (seed, res.stdout + res.stderr))
            self.assertIn("%d frames equal" % len(given), res.stdout)
            frames += len(given)
            if "nothing is connected" in res.stdout:
                opened += int(res.stdout.split(" of them")[0].split()[-1])
        self.assertGreater(frames, 400)
        self.assertGreater(opened, 100000)


if __name__ == "__main__":
    unittest.main()
