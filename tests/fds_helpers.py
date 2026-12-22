"""Disks and images of the Famicom Disk System for the tests, all of it made here.

The layout of a disk is that of https://www.nesdev.org/wiki/FDS_disk_format, and the 16 bytes in
front of the disks are those that `crates/cart/src/board/fds.rt` describes.
"""
from cart_helpers import nes2
from test_board_mmc5 import _Asm

SIDE = 98304
LEAD_IN = 28300
GAP = 976


def crc_bits(data, crc=0):
    """CRC-16/KERMIT, a bit at a time, the lowest bit of each byte first."""
    for byte in data:
        for bit in range(8):
            odd = (crc ^ byte >> bit) & 1
            crc = crc >> 1 ^ (0x8408 if odd else 0)
    return crc


def block(data):
    """A block as it is on the disk: its mark, its bytes and its CRC."""
    marked = b"\x80" + bytes(data)
    return marked + crc_bits(marked).to_bytes(2, "little")


def track(blocks, lead_in=LEAD_IN, gap=GAP):
    """The bytes under the head from the first track on. Gaps are whole bytes here."""
    out = bytes(-(-lead_in // 8))
    for data in blocks:
        out += block(data) + bytes(gap // 8)
    return out


def misc(sides, protected=False, stops=True, ready=20, back=40, length=None, first=1):
    """`Rom::misc`: `sides` are bytes under the head. `ready` and `back` count times of eight bits."""
    length = max([len(side) for side in sides] + [16]) if length is None else length
    length = -(-length // 16)
    head = bytes([len(sides), protected + 2 * stops]) + ready.to_bytes(2, "little")
    head += back.to_bytes(2, "little") + length.to_bytes(2, "little") + bytes([first])
    return head.ljust(16, b"\0") + b"".join(side.ljust(SIDE, b"\0") for side in sides)


def image(program, disks, **more):
    """An image of mapper 20: `program` is 8 KiB in the place of Nintendo's."""
    return nes2(program, mapper=20, prg_exp=(13, 0), misc=disks, prg_ram_shift=9, chr_ram_shift=7, **more)


def disk_file(sides, header=True):
    """An `.fds` file whose sides have these blocks."""
    out = b"FDS\x1a" + bytes([len(sides)]) + bytes(11) if header else b""
    return out + b"".join(b"".join(blocks).ljust(65500, b"\0") for blocks in sides)


def side_blocks(number, files=()):
    """The blocks of a side: `files` are contents."""
    info = b"\x01*NINTENDO-HVC*\x00TST \x00" + bytes([number, 0, 0, 0]) + bytes(27 + 4)
    out = [info.ljust(56, b"\xff"), bytes([2, len(files)])]
    for i, content in enumerate(files):
        out += [b"\x03" + bytes([i, i]) + b"FILE%04d" % i + b"\x00\x60" + len(content).to_bytes(2, "little") + b"\0",
                b"\x04" + content]
    return out


def reader():
    """A program for the place of Nintendo's. It waits for a disk, reads the first block and its CRC
    by interrupts to $0300, puts bit 4 of $4030 at $10, counts at $12, and waits until the disk is gone.
    The next goes to $0340."""
    a = _Asm(0xE000)
    a.sei(), a.cld(), a.ldx_imm(0xFF), a.txs()
    # The APU's frame counter interrupts from power-on.
    a.lda_imm(0x40), a.sta_abs(0x4017)
    for value in (0x00, 0x83):
        a.lda_imm(value), a.sta_abs(0x4023)
    a.ldx_imm(0)
    a.label("again")
    a.lda_imm(0x2E), a.sta_abs(0x4025)
    a.label("empty")
    a.lda_abs(0x4032), a.emit(0x29, 0x01), a.bne("empty")
    a.lda_imm(0x2D), a.sta_abs(0x4025)
    a.label("busy")
    a.lda_abs(0x4032), a.emit(0x29, 0x02), a.bne("busy")
    # 256 times 256 times 7 cycles are 256 ms, about as long as Nintendo's program waits.
    a.ldy_imm(0), a.lda_imm(0)
    a.label("wait")
    a.emit(0x38), a.emit(0xE9, 0x01), a.bne("wait")
    a.emit(0x88), a.bne("wait")
    a.lda_imm(0xED), a.sta_abs(0x4025), a.cli()
    a.label("bytes")
    a.emit(0x8A), a.emit(0x29, 0x3F), a.emit(0xC9, 58), a.bne("bytes")
    a.sei(), a.lda_abs(0x4030), a.emit(0x29, 0x10), a.sta_zp(0x10)
    a.lda_imm(0x2E), a.sta_abs(0x4025), a.inc_zp(0x12)
    a.label("full")
    a.lda_abs(0x4032), a.emit(0x29, 0x01), a.beq("full")
    a.ldx_imm(0x40), a.jmp("again")
    a.label("irq")
    a.pha(), a.lda_abs(0x4031), a.sta_abs_x(0x0300), a.inx(), a.pla(), a.rti()
    program = bytearray(a.finish().ljust(8192, b"\xea"))
    program[0x1FFA:] = b"".join(a.labels[n].to_bytes(2, "little") if n else b"\0\xe0" for n in ("irq", "", "irq"))
    return bytes(program)


def player(writes):
    """A program for the place of Nintendo's that writes to registers, one after the other, and stops."""
    a = _Asm(0xE000)
    a.sei(), a.cld(), a.ldx_imm(0xFF), a.txs()
    a.lda_imm(0x40), a.sta_abs(0x4017)
    for addr, value in [(0x4023, 0x00), (0x4023, 0x83)] + writes:
        a.lda_imm(value), a.sta_abs(addr)
    a.label("end")
    a.jmp("end")
    program = bytearray(a.finish().ljust(8192, b"\xea"))
    program[0x1FFA:] = a.labels["end"].to_bytes(2, "little") + b"\0\xe0" + a.labels["end"].to_bytes(2, "little")
    return bytes(program)


def writer(content):
    """A program for the place of Nintendo's that writes `content`, a block of up to 255 bytes, where a disk has its
    first one: from some 400 bits behind the old one's beginning on, and zeros up to there. Then it stops the motor."""
    a = _Asm(0xE000)
    a.sei(), a.cld(), a.ldx_imm(0xFF), a.txs()
    for addr, value in ((0x4017, 0x40), (0x4023, 0x00), (0x4023, 0x83), (0x4025, 0x26), (0x4025, 0x25)):
        a.lda_imm(value), a.sta_abs(addr)
    a.label("busy")
    a.lda_abs(0x4032), a.emit(0x29, 0x02), a.bne("busy")
    a.lda_imm(0x21), a.sta_abs(0x4025)
    # Each count of Y takes 1,796 cycles, which are 96 bits.
    for name in ("one", "two"):
        a.ldy_imm(149), a.lda_imm(0)
        a.label(name)
        a.emit(0x38), a.emit(0xE9, 0x01), a.bne(name)
        a.emit(0x88), a.bne(name)
    # The mark, the bytes, and the chip's CRC for two more. Bit 7 of $4030 asks for the next one.
    a.lda_imm(0x80), a.sta_abs(0x4024), a.lda_imm(0x61), a.sta_abs(0x4025)
    a.ldx_imm(0)
    a.label("next")
    a.lda_abs(0x4030), a.bpl("next")
    a.emit(0xBD, 0x00, 0xE1), a.sta_abs(0x4024), a.inx()
    a.emit(0xE0, len(content)), a.bne("next")
    for name, control in (("last", 0x71), ("low", 0x71), ("high", 0x71), ("over", 0x21)):
        a.label(name)
        a.lda_abs(0x4030), a.bpl(name)
        a.lda_imm(control), a.sta_abs(0x4025), a.sta_abs(0x4024)
    a.lda_imm(0x26), a.sta_abs(0x4025)
    a.label("end")
    a.jmp("end")
    program = bytearray(a.finish().ljust(0x100, b"\xea") + content)
    program = bytearray(program.ljust(8192, b"\xea"))
    program[0x1FFA:] = a.labels["end"].to_bytes(2, "little") + b"\0\xe0" + a.labels["end"].to_bytes(2, "little")
    return bytes(program)
