"""Tests for mapper 355 (`crates/cart/src/board/pic.rt`): a PIC16C54 that watches the CPU's
address lines and pulls /IRQ.

The programs here are made up. They put what they computed on /IRQ one bit at a time, and the
expected values come from Microchip's data sheet DS30453B, *PIC16C5X*
(https://trackballs.eu/media/MicroSpeed/FastTRAP/PIC16C5X.pdf): the encodings and the flags from
its table 8-2 and section 8, the clocks from sections 3.1 and 5.6.2. The pins are those of
https://www.nesdev.org/wiki/NES_2.0_Mapper_355.
"""
import random
import subprocess

from cart_helpers import BoardCase, nes2
from harness import STATECHECK, ratnes
from test_board_mmc5 import _Asm

Z, DC, C = 4, 2, 1
# The first bits of the instructions that have a register in their last five, and where the
# result goes in the bit before.
ON_FILE = {
    "ADDWF": "000111", "ANDWF": "000101", "COMF": "001001", "DECF": "000011", "DECFSZ": "001011",
    "INCF": "001010", "INCFSZ": "001111", "IORWF": "000100", "MOVF": "001000", "RLF": "001101",
    "RRF": "001100", "SUBWF": "000010", "SWAPF": "001110", "XORWF": "000110",
}
ON_BIT = {"BCF": "0100", "BSF": "0101", "BTFSC": "0110", "BTFSS": "0111"}
ON_LITERAL = {"RETLW": "1000", "CALL": "1001", "MOVLW": "1100", "IORLW": "1101", "ANDLW": "1110", "XORLW": "1111"}
NOP, CLRW = 0x000, 0x040
PCL, STATUS, FSR, PORTA, PORTB = 2, 3, 4, 5, 6


def op(name, *args):
    """One word: `f, d`, `f, b`, `f`, `k`."""
    if name in ON_FILE:
        f, d = args
        return int(ON_FILE[name], 2) << 6 | d << 5 | f
    if name in ON_BIT:
        f, b = args
        return int(ON_BIT[name], 2) << 8 | b << 5 | f
    if name in ON_LITERAL:
        return int(ON_LITERAL[name], 2) << 8 | args[0]
    return {"MOVWF": 0x020, "CLRF": 0x060, "TRIS": 0x000, "GOTO": 0xA00}[name] | args[0]


def after(name, args, x, w, status):
    """The register, W and STATUS after an instruction, and whether it skips the next."""
    flags, skip = {}, False
    if name in ON_BIT:
        b = 1 << args[1]
        if name == "BCF":
            return x & ~b, w, status, False
        if name == "BSF":
            return x | b, w, status, False
        return x, w, status, bool(x & b) == (name == "BTFSS")
    if name in ("IORLW", "ANDLW", "XORLW", "MOVLW"):
        w = {"IORLW": w | args[0], "ANDLW": w & args[0], "XORLW": w ^ args[0], "MOVLW": args[0]}[name]
        return x, w, status if name == "MOVLW" else (status & ~Z | Z * (w == 0)), False
    c = status & C
    if name == "ADDWF":
        y = x + w
        flags = {Z: y % 256 == 0, C: y > 255, DC: x % 16 + w % 16 > 15}
    elif name == "SUBWF":
        y = x - w
        flags = {Z: y % 256 == 0, C: y >= 0, DC: x % 16 - w % 16 >= 0}
    elif name == "RLF":
        y, flags = x << 1 | c, {C: x >> 7}
    elif name == "RRF":
        y, flags = x >> 1 | c << 7, {C: x & 1}
    elif name == "SWAPF":
        y = x % 16 * 16 + x // 16
    elif name in ("DECFSZ", "INCFSZ"):
        y = x + (1 if name == "INCFSZ" else -1)
        skip = y % 256 == 0
    else:
        y = {"ANDWF": x & w, "IORWF": x | w, "XORWF": x ^ w, "MOVF": x, "COMF": 255 - x, "INCF": x + 1,
             "DECF": x - 1}[name]
        flags = {Z: y % 256 == 0}
    for flag, on in flags.items():
        status = status & ~flag | flag * bool(on)
    return (y % 256, w, status, skip) if args[1] else (x, y % 256, status, skip)


# Where a case leaves what it has: the register that it worked on, W, STATUS with its halves
# exchanged, and 1 unless the instruction behind the one under test was skipped.
SHOWN = (12, 11, 10, 13)


def show():
    """A subroutine that puts the four on RA0, the high bits first: 4 instructions to a bit, and
    RA0 is right after the fourth."""
    words = []
    for f in SHOWN:
        for b in range(7, -1, -1):
            words += [op("BTFSC", f, b), op("BSF", PORTA, 0), op("BTFSS", f, b), op("BCF", PORTA, 0)]
    return words + [op("RETLW", 0)]


SAVE = [op("MOVWF", 11), op("SWAPF", STATUS, 0), op("MOVWF", 10), op("CALL", 0)]
# GOTO at the reset vector, and two instructions that make RA0 an output.
START = 2 + 2
# The four, and what CALL and RETLW take.
SHOW = 2 + 32 * 4
BACK = 2


def rom_of(low, high):
    """The 512 words of 12 bits, with `low` at 0, `high` at $100, and a GOTO there at the end."""
    assert len(low) <= 256 and len(high) <= 255
    words = low + [NOP] * (256 - len(low)) + high + [NOP] * (255 - len(high)) + [op("GOTO", 256)]
    return b"".join(w.to_bytes(2, "little") for w in words)


class PicCase(BoardCase):
    def image(self, program, prg=None, **more):
        more = {"mapper": 355, "chr_ram_shift": 7, "misc": program, **more}
        return nes2(prg or bytes(i // 256 for i in range(0x8000)), b"", **more)

    def levels(self, program, cmds):
        """What the `irq` commands find, as the level of the line: 1 is high."""
        return [1 - int(v) for v in self.run_cmds(self.image(program), cmds)]

    def show_after(self, body, spent, before=()):
        """The four registers after `body`, which takes `spent` instruction cycles with its last
        CALL's two. `before` are commands for its first CPU cycles, one to a cycle."""
        program = rom_of(show(), [op("MOVLW", 0x0E), op("TRIS", PORTA)] + body)
        cmds = [one + ";clk 1" if one else "clk 1" for one in before]
        cmds += ["clk %d" % (4 * (START + spent) - len(before))] + ["clk 16;irq"] * 32
        bits = self.levels(program, cmds)
        return [int("".join(map(str, bits[i:i + 8])), 2) for i in (0, 8, 16, 24)]


class TestInstructions(PicCase):
    def check(self, cases):
        """Each case is `(name, args, x, w, status)`; 19 of them fit into a program."""
        for at in range(0, len(cases), 19):
            part, body = cases[at:at + 19], [op("MOVLW", 0x0E), op("TRIS", PORTA)]
            for name, args, x, w, status in part:
                body += [op("MOVLW", x), op("MOVWF", 12), op("CLRF", 13), op("MOVLW", status), op("MOVWF", STATUS),
                         op("MOVLW", w), op(name, *args), op("BSF", 13, 0)] + SAVE
            cmds = ["clk %d" % (4 * START)]
            for _ in part:
                cmds += ["clk %d" % (4 * (11 + 2))] + ["clk 16;irq"] * 32 + ["clk %d" % (4 * BACK)]
            bits = self.levels(rom_of(show(), body), cmds)
            for i, case in enumerate(part):
                name, args, x, w, status = case
                mine = bits[32 * i:32 * i + 32]
                x, w, status, skip = after(name, args, x, w, status & 0xE7 | 0x18)
                want = "".join("%08d" % int(bin(v)[2:]) for v in (x, w, status % 16 * 16 + status // 16, not skip))
                self.assertEqual("".join(map(str, mine)), want, case)

    def test_the_model_gives_the_data_sheets_examples(self):
        for name, args, x, w, status, want in (
                ("ADDWF", (4, 0), 0xC2, 0x17, 0, (0xC2, 0xD9)), ("SUBWF", (9, 1), 3, 2, 0, (1, 2, C)),
                ("SUBWF", (9, 1), 2, 2, 0, (0, 2, C)), ("SUBWF", (9, 1), 1, 2, C, (0xFF, 2, 0)),
                ("COMF", (9, 0), 0x13, 0, 0, (0x13, 0xEC)), ("RLF", (9, 0), 0xE6, 0, 0, (0xE6, 0xCC, C)),
                ("RRF", (9, 0), 0xE6, 0, 0, (0xE6, 0x73, 0)), ("SWAPF", (9, 0), 0xA5, 0, 0, (0xA5, 0x5A)),
                ("XORLW", (0xAF,), 0, 0xB5, 0, (0, 0x1A))):
            got = after(name, args, x, w, status)
            self.assertEqual(got[:2] + ((got[2] & C,) if len(want) == 3 else ()), want, name)

    def test_on_a_register(self):
        rng = random.Random(355)
        values = [(0, 0), (1, 1), (0xFF, 1), (0x0F, 0x01), (0x10, 0x01), (1, 2), (0x80, 0x80)]
        cases = []
        for name in ON_FILE:
            for d in (0, 1):
                for x, w in values + [(rng.randrange(256), rng.randrange(256)) for _ in range(5)]:
                    cases.append((name, (12, d), x, w, rng.randrange(256)))
        self.check(cases)

    def test_on_a_bit(self):
        rng = random.Random(54)
        self.check([(name, (12, b), x, rng.randrange(256), rng.randrange(256))
                    for name in ON_BIT for b in range(8) for x in (1 << b, 0xFF - (1 << b))])

    def test_on_a_literal(self):
        rng = random.Random(16)
        self.check([(name, (k,), 0x5A, w, rng.randrange(256)) for name in ("IORLW", "ANDLW", "XORLW", "MOVLW")
                    for k, w in ((0, 0), (0xFF, 0xFF), (0x0F, 0xF0), (0xA5, 0x3C), (0x81, 0x18))])

    def test_what_clears(self):
        """CLRF and CLRW set Z and leave the rest."""
        for word, want in ((op("CLRF", 12), [0, 0x77]), (CLRW, [0x55, 0])):
            body = [op("MOVLW", 0x55), op("MOVWF", 12), op("MOVLW", 3), op("MOVWF", STATUS), op("MOVLW", 0x77), word]
            self.assertEqual(self.show_after(body + SAVE, 6 + 3 + 2)[:3], want + [0xF1])

    def test_status_that_an_instruction_cannot_write(self):
        """The data sheet's section 4.3: bits 4 and 3 never, and the flags only if the instruction
        doesn't change one by itself. CLRF STATUS gives `000u u1uu`."""
        def status(before, *words):
            body = [op("MOVLW", before), op("MOVWF", STATUS), op("MOVLW", 0x00)] + list(words)
            got = self.show_after(body + SAVE, 3 + len(words) + 3 + 2)[2]
            return got % 16 * 16 + got // 16
        self.assertEqual(status(0xE3, op("CLRF", STATUS)), 0b00011111)
        self.assertEqual(status(0xE0, op("CLRF", STATUS)), 0b00011100)
        self.assertEqual(status(0xE7, op("MOVWF", STATUS)), 0b00011000)
        self.assertEqual(status(0x00, op("COMF", STATUS, 1)), 0b11111000)
        self.assertEqual(status(0x00, op("INCF", STATUS, 1), op("BSF", STATUS, 1)), 0b00011010)
        # SWAPF changes no flag by itself, so it writes all three: 0011 1010 from 1011 1011.
        self.assertEqual(status(0xA3, op("SWAPF", STATUS, 1)), 0b10111011 & 0xE7 | 0x18)
        self.assertEqual(status(0x65, op("SWAPF", STATUS, 1)), 0b11010111 & 0xE7 | 0x18)

    def test_indirect(self):
        """Register 0 is the one whose number is in FSR, whose upper bits read as 1."""
        body = [op("MOVLW", 28), op("MOVWF", FSR), op("MOVLW", 0x9C), op("MOVWF", 0), op("MOVF", 28, 0),
                op("MOVWF", 12), op("MOVF", FSR, 0)]
        self.assertEqual(self.show_after(body + SAVE, 7 + 3 + 2)[:2], [0x9C, 0xFC])
        # FSR has 0: reads as 0, and a write does nothing.
        body = [op("CLRF", FSR), op("MOVLW", 0x9C), op("MOVWF", 0), op("MOVF", 0, 0), op("MOVWF", 12),
                op("MOVF", FSR, 0)]
        self.assertEqual(self.show_after(body + SAVE, 6 + 3 + 2)[:2], [0, 0xE0])

    def test_calls(self):
        """The two newest return addresses are kept, and RETLW fills the upper with the lower. A
        CALL and a write to the counter reach the first 256 words only."""
        table = len(show())
        low = show() + [op("ADDWF", PCL, 1), op("RETLW", 0x31), op("RETLW", 0x32), op("RETLW", 0x33)]
        inner = len(low)
        low += [op("CALL", inner + 3), op("MOVWF", 12), op("RETLW", 0x44), op("RETLW", 0x55)]
        words = [op("MOVLW", 0x0E), op("TRIS", PORTA), op("MOVLW", 2), op("CALL", table), op("MOVWF", 13),
                 op("CALL", inner)] + SAVE
        # MOVLW, CALL + ADDWF + RETLW, MOVWF, CALL + CALL + RETLW + MOVWF + RETLW, and SAVE.
        spent = 1 + 6 + 1 + (2 + 2 + 2 + 1 + 2) + 3 + 2
        bits = self.levels(rom_of(low, words), ["clk %d" % (4 * (START + spent))] + ["clk 16;irq"] * 32)
        got = [int("".join(map(str, bits[i:i + 8])), 2) for i in (0, 8, 24)]
        self.assertEqual(got, [0x55, 0x44, 0x33])

    def test_a_third_call_loses_the_first(self):
        """Three calls and three returns: the third goes where the second went."""
        table = len(show())
        a, b, c = table, table + 3, table + 6
        low = show() + [op("CALL", b), op("INCF", 12, 1), op("RETLW", 1),
                        op("CALL", c), op("INCF", 13, 1), op("RETLW", 2), op("RETLW", 3)]
        # After the third return the chip is at a + 1 again, and so on for ever.
        bits = self.levels(rom_of(low, [op("MOVLW", 0x0E), op("TRIS", PORTA), op("CALL", a), op("BSF", PORTA, 0)]),
                           ["clk 400;irq"] * 4)
        self.assertEqual(bits, [0] * 4)


class TestPins(PicCase):
    def test_high_until_the_program_drives_it(self):
        self.assertEqual(self.levels(rom_of([], [op("BCF", PORTA, 0)] * 20), ["clk 9;irq"] * 10), [1] * 10)
        # No program, and one that the header doesn't count.
        program = rom_of([], [op("MOVLW", 0), op("TRIS", PORTA)])
        self.assertEqual(self.levels(program, ["clk 15;irq;clk 1;irq"]), [1, 0])
        for image in (self.image(b""), self.image(b"") + program):
            self.assertEqual(self.run_cmds(image, ["clk 40;irq"] * 10), ["0"] * 10)

    def test_clocks(self):
        """Four clocks to an instruction, eight to a GOTO."""
        loop = [op("MOVLW", 0x0E), op("TRIS", PORTA), op("BSF", PORTA, 0), op("BCF", PORTA, 0), op("GOTO", 0x102)]
        got = self.levels(rom_of([], loop), ["clk 16"] + ["clk 1;irq"] * 64)
        self.assertEqual(got, ([0] * 3 + [1] * 4 + [0] * 9) * 4)

    # GOTO, two for RA0 and these: the pins are read in the clocks 16 to 19, B, and 24 to 27, A.
    READ = [op("MOVF", PORTB, 0), op("MOVWF", 12), op("MOVF", PORTA, 0), op("MOVWF", 13)]

    def pins(self, before):
        got = self.show_after(self.READ + SAVE, 4 + 3 + 2, before)
        return got[0], got[3] & 0x0E

    def test_which_line_is_where(self):
        """RB0 to RB7 are A12, A7, A10, A11, A9, A8, A13 and A14, and RA1 to RA3 are A6, A5, A4."""
        lines_b, lines_a = (12, 7, 10, 11, 9, 8, 13, 14), (6, 5, 4)
        for command in ("w", "r"):
            for line in range(16):
                address = 1 << line
                if address < 0x4020:
                    address |= 0x8000
                b = sum(1 << i for i, a in enumerate(lines_b) if address >> a & 1)
                a = sum(2 << i for i, a in enumerate(lines_a) if address >> a & 1)
                one = "w %04X 00" % address
                got = self.pins([one] * 28)
                self.assertEqual(got, (b, a), hex(address))
        self.assertEqual(self.pins(["w E1A0 00"] * 28), (0xE2, 0x04))

    def test_reads_are_seen_too(self):
        program = rom_of([], [op("MOVLW", 0x0E), op("TRIS", PORTA), op("MOVF", PORTB, 0), op("MOVWF", 12),
                              op("BTFSC", 12, 7), op("BSF", PORTA, 0), op("GOTO", 0x106)])
        for address, byte, irq in (("C000", "40", "0"), ("8000", "00", "1")):
            got = self.run_cmds(self.image(program), ["r %s;clk 1" % address] * 40 + ["irq"])
            self.assertEqual(got, [byte] * 40 + [irq])

    def test_when_the_pins_are_read(self):
        """The level must hold until the second of an instruction's clocks begins."""
        for at in range(4):
            before = [None] * 16 + ["w FFF0 00" if i == at else None for i in range(4)] + [None] * 8
            self.assertEqual(self.pins(before)[0], 0xFF if at == 1 else 0, at)

    def test_what_an_output_reads_as(self):
        """A pin that is an output reads as what it drives, and a write to one bit writes back
        what the others read as."""
        body = [op("MOVLW", 0xA5), op("MOVWF", PORTB), op("MOVLW", 0x0F), op("TRIS", PORTB), op("MOVF", PORTB, 0),
                op("MOVWF", 12), op("BSF", PORTB, 6), op("MOVLW", 0), op("TRIS", PORTB), op("MOVF", PORTB, 0),
                op("MOVWF", 13)]
        got = self.show_after(body + SAVE, 11 + 3 + 2, [None] * 8 + ["w 8300 00"] * 60)
        # Lines A8 and A9 are RB5 and RB4, both outputs by then; no input is high.
        self.assertEqual((got[0], got[3]), (0xA0, 0xE0))


class TestBoard(PicCase):
    def test_memory(self):
        """NROM with 8 KiB of CHR RAM: nothing else moves."""
        got = self.run_cmds(self.image(b""), ["w 8000 FF;w FFFF 01;r 8000;r BFFF;r C100;r FFFF;r 6000;r 5000",
                                              "pw 0123 5A;pw 1FFF A5;pr 0123;pr 1FFF"])
        self.assertEqual(got, ["00", "3F", "41", "7F", "--", "--", "5A", "A5"])
        for mirroring, want in ((0, ["11", "11", "22", "22"]), (1, ["11", "22", "11", "22"])):
            got = self.run_cmds(self.image(b"", mirroring=mirroring),
                                ["pw 2000 11", "pw 2C00 22", "pr 2000;pr 2400;pr 2800;pr 2C00"])
            self.assertEqual(got, want)

    def test_reset_does_not_reach_the_chip(self):
        program = rom_of([], [op("MOVLW", 0x0E), op("TRIS", PORTA), op("GOTO", 0x102)])
        self.assertEqual(self.levels(program, ["clk 100;irq;rst 1;irq;clk 1;irq;rst 0;irq"]), [0] * 4)

    # The chip waits for an address from $E180 to $E1FF, takes A4 to A6 for a number, and pulls
    # /IRQ that many times.
    WATCH = [
        op("MOVLW", 0x0F), op("TRIS", PORTA),                                             # 100
        op("MOVF", PORTB, 0), op("XORLW", 0xE2), op("BTFSS", STATUS, 2), op("GOTO", 0x102),
        op("MOVF", PORTA, 0), op("MOVWF", 12), op("CLRF", 13),                            # 106
        op("BTFSC", 12, 3), op("BSF", 13, 0), op("BTFSC", 12, 2), op("BSF", 13, 1), op("BTFSC", 12, 1), op("BSF", 13, 2),
        op("BCF", PORTA, 0), op("MOVLW", 0x0E), op("TRIS", PORTA), op("MOVLW", 0x0F), op("TRIS", PORTA),  # 10F
        op("CLRF", 14), op("INCFSZ", 14, 1), op("GOTO", 0x115), op("DECFSZ", 13, 1), op("GOTO", 0x110),   # 114
        op("GOTO", 0x102),
    ]

    def test_interrupts_the_console(self):
        """The CPU runs the loop at $E180 + 16 n, and its handler counts n interrupts."""
        for number in (1, 3, 6, 7):
            a = _Asm(0xE000)
            a.sei()
            a.ldx_imm(0xFF)
            a.txs()
            a.lda_imm(0x40)
            a.sta_abs(0x4017)
            a.lda_imm(0)
            a.sta_zp(0x10)
            a.cli()
            a.ldx_imm(0)
            a.emit(0x20, 0x80 + 16 * number, 0xE1)  # JSR
            a.label("idle")
            a.jmp("idle")
            a.label("irq")
            a.inc_zp(0x10)
            a.rti()
            code = a.finish()
            prg = bytearray(b"\xEA" * 0x8000)
            prg[0x6000:0x6000 + len(code)] = code
            for i in range(8):
                prg[0x6180 + 16 * i:0x6184 + 16 * i] = b"\xE8\xD0\xFD\x60"  # INX, BNE, RTS
            prg[-6:] = b"\x00\xE0\x00\xE0" + a.labels["irq"].to_bytes(2, "little")
            path = self.rom(self.image(rom_of([], self.WATCH), bytes(prg)))
            done = ratnes("run", path, "--region", "ntsc", "--frames", 8, "--peek", "0010")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(int(done.stdout.split(b"peek 0010=")[1][:2], 16), number)

    def test_state_round_trip(self):
        rng = random.Random(5)
        program = b"".join(rng.randrange(4096).to_bytes(2, "little") for _ in range(512))
        done = subprocess.run([STATECHECK, "roundtrip", self.rom(self.image(program)), "200", "3"],
                              capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
