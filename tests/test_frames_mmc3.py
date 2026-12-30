"""An MMC3's interrupts at odd moments. A frame that nobody watches runs in blocks, for as long as the board
certainly leaves its interrupt line alone (crates/quick/src/rises.rt), and a frame that is watched runs cycle by
cycle. Both have to give the same pictures and the same sound, and leave the same console. A bound that is too
long lets an interrupt come late, and everything that the program does depends on when they come.
https://www.nesdev.org/wiki/MMC3#IRQ_Specifics"""
import os
import tempfile
import unittest

from harness import ines, ratnes

JSR_NUMBER = [0x20, 0x00, 0xC1]           # A = the next number
BNE, BEQ, BPL = 0xD0, 0xF0, 0x10


def skip(branch, code):
    """The code, or the branch over it."""
    return [branch, len(code)] + code


def again(branch, code):
    """The code, for as long as the branch goes back."""
    return code + [branch, 0xFE - len(code)]


def one_in(count, code):
    """The code once in `count` times, a power of two."""
    return JSR_NUMBER + [0x29, count - 1] + skip(BNE, code)   # AND #count-1


def counting_rom(keep, fixed):
    """Writes to $C000, $C001, $E000, $E001, $2000, $2001, $2006 and $4000-$400F and sprite DMAs, in an order
    without a plan. `keep` says which bits of $2000 change in that, and `fixed` how the others are: $08 and $10
    pick the halves of the pattern tables that the sprites and the tiles come from, and $20 sprites of 16 rows.
    Rendering is on most of the time. One time in four it goes off and on again 192 times in a row, 17 cycles
    apart, so in all parts of a line. Between the writes it waits for up to half a frame, in a loop whose
    instructions take from 2 to 7 cycles.

    An interrupt changes the next number by the place in the program and the register X that it finds, so that
    one that comes an instruction late makes everything after it different. $13 and $15 count them."""
    start = bytes(
        [0x78, 0xD8, 0xA2, 0xFF, 0x9A]            # SEI; CLD; LDX #$FF; TXS
        + [0xA9, 0x5D, 0x85, 0x10, 0xA9, 0xC3, 0x85, 0x11]    # the first number
        + [0xA9, 0x00, 0x85, 0x13, 0x85, 0x15]
        + [0xA9, 0x40, 0x8D, 0x17, 0x40]          # $4017 = $40: no interrupts from the frame counter
        + [0xA9, 0x0F, 0x8D, 0x15, 0x40]          # $4015 = $0F
        + [0xA2, 0x07]                            # the board's banks: LDX #7
        + again(BPL, [0x8E, 0x00, 0x80, 0xBD, 0x00, 0xC4, 0x8D, 0x01, 0x80, 0xCA])
        + [0xA2, 0x00]                            # pages 2 and 3 for the sprites: LDX #0
        + again(BNE, JSR_NUMBER + [0x9D, 0x00, 0x03, 0x9D, 0x00, 0x02]
            + [0x8A, 0x29, 0x03, 0xC9, 0x01]      # TXA; AND #3; CMP #1: a tile number,
            + skip(BNE, [0x1E, 0x00, 0x02, 0xFE, 0x00, 0x02])   # and page 2 has an odd one: ASL; INC
            + [0xE8])                             # INX
        + [0xA9, 0x20, 0x8D, 0x06, 0x20, 0xA2, 0x00, 0x8E, 0x06, 0x20]   # $2000-$23FF: tiles, LDX #0
        + again(BNE, JSR_NUMBER + [0x8D, 0x07, 0x20] * 4 + [0xCA])
        + [0xA9, 0x3F, 0x8D, 0x06, 0x20, 0x8E, 0x06, 0x20, 0xA2, 0x20]   # $3F00-$3F1F: colours, LDX #32
        + again(BNE, JSR_NUMBER + [0x8D, 0x07, 0x20, 0xCA])
        + [0xA9, 0x02, 0x8D, 0x14, 0x40]          # the sprites are those of page 2
        + [0xA9, fixed, 0x8D, 0x00, 0x20, 0xA9, 0x1E, 0x8D, 0x01, 0x20]
        + [0x58, 0x4C, 0x00, 0xC2]                # CLI; JMP $C200
    )
    # $C100, the next number: five steps of a shift register of 16 bits.
    number = bytes([
        0xA0, 0x05,                   # LDY #5
        0x46, 0x11, 0x66, 0x10,       # LSR $11; ROR $10
        0x90, 0x06,                   # BCC
        0xA5, 0x11, 0x49, 0xB4, 0x85, 0x11,  # $11 ^= $B4
        0x88, 0xD0, 0xF1,             # DEY; BNE
        0xA5, 0x10, 0x60,             # LDA $10; RTS
    ])
    wait = [0xE6, 0x12,               # INC $12
            0xBD, 0x80, 0x03,         # LDA $0380,X
            0xEA,                     # NOP
            0x1E, 0x00, 0x04,         # ASL $0400,X
            0xCA]                     # DEX
    loop = bytes(
        JSR_NUMBER + [0x29, 0x1F, 0x8D, 0x00, 0xC0]           # $C000, below 32
        + one_in(2, [0x8D, 0x01, 0xC0])                       # $C001
        + one_in(8, [0x8D, 0x00, 0xE0])                       # $E000
        + one_in(2, [0x8D, 0x01, 0xE0])                       # $E001
        + one_in(4, JSR_NUMBER + [0x29, keep, 0x09, fixed, 0x8D, 0x00, 0x20])
        + [0xA9, 0x1E]                                        # rendering on, but for one time in eight
        + one_in(8, JSR_NUMBER + [0x29, 0x1E, 0x8D, 0x01, 0x20])
        + one_in(4, [0xA2, 0xC0] + again(BNE, [0xA9, 0x00, 0x8D, 0x01, 0x20, 0xA9, 0x1E, 0x8D, 0x01, 0x20, 0xCA]))
        + one_in(16, JSR_NUMBER + [0x8D, 0x06, 0x20] + JSR_NUMBER + [0x8D, 0x06, 0x20])
        + one_in(8, JSR_NUMBER + [0x29, 0x01, 0x09, 0x02, 0x8D, 0x14, 0x40])
        + JSR_NUMBER + [0x29, 0x0F, 0xAA] + JSR_NUMBER + [0x9D, 0x00, 0x40]  # $4000-$400F
        + JSR_NUMBER + [0x29, 0x03, 0x85, 0x16]               # how often it waits
        + JSR_NUMBER + [0xAA]                                 # TAX
        + again(BPL, again(BNE, wait) + [0xC6, 0x16])         # DEC $16
        + [0x4C, 0x00, 0xC2]
    )
    interrupt = bytes(
        [0x48, 0x8A, 0x48, 0x98, 0x48, 0xBA]      # PHA; TXA; PHA; TYA; PHA; TSX
        + [0xBD, 0x05, 0x01]                      # LDA $0105,X: where the program was
        + [0x5D, 0x02, 0x01, 0x45, 0x10]          # EOR $0102,X; EOR $10: and its X
        + skip(BNE, [0xA9, 0x5D]) + [0x85, 0x10]  # never 0
        + [0xE6, 0x13] + skip(BNE, [0xE6, 0x15])  # one more
        + [0x8D, 0x00, 0xE0]                      # $E000, which ends it
        + [0x29, 0x07] + skip(BEQ, [0x8D, 0x01, 0xE0])        # $E001, seven times in eight
        + [0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40]    # PLA; TAY; PLA; TAX; PLA; RTI
    )
    blank = bytes([0xE6, 0x14, 0x40]) # INC $14; RTI
    banks = bytes([0, 2, 4, 5, 6, 7, 0, 1])
    assert len(start) <= 0x100 and len(loop) <= 0x100 and len(interrupt) <= 0x80
    prg = bytearray((i * 37 + (i >> 8) * 11) & 0xFF for i in range(32768))
    code = {0x4000: start, 0x4100: number, 0x4200: loop, 0x4300: interrupt, 0x4380: blank, 0x4400: banks}
    # The program is in the last 16 KiB, and reset finds it in the last 8 KiB, which no register moves.
    for at, part in code.items():
        prg[at:at + len(part)] = part
    prg[0x7FFA:0x8000] = bytes([0x80, 0xC3, 0x00, 0xC0, 0x00, 0xC3])
    return ines(prg, bytes((i * 73 ^ (i >> 4) * 29) & 0xFF for i in range(8192)), mapper=4)


class LinesCounted(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def path(self, name):
        return os.path.join(self.folder, name)

    def run_it(self, name, *options):
        files = [self.path(name + end) for end in (".wav", ".state")]
        done = ratnes("run", self.path("counting.nes"), "--hash-every", "1", "--wav", files[0],
                      "--save-state", files[1], *options)
        self.assertEqual(done.returncode, 0, done.stderr)
        read = []
        for path in files:
            with open(path, "rb") as f:
                read.append(f.read())
        return done.stdout, read[0], read[1]

    def both(self, keep, fixed, frames, *options):
        with open(self.path("counting.nes"), "wb") as f:
            f.write(counting_rom(keep, fixed))
        options = ("--frames", str(frames), *options)
        blocks = self.run_it("blocks", *options)
        cycles = self.run_it("cycles", "--coverage", self.path("coverage.txt"), *options)
        self.assertEqual(blocks[2], cycles[2], "the console")
        self.assertEqual(blocks[1], cycles[1], "the sound")
        self.assertEqual(blocks[0], cycles[0], "the pictures")
        # They are not all the same picture. Each line has the number of its frame too.
        pictures = {part for part in blocks[0].split() if part.startswith(b"sha256=")}
        self.assertGreater(len(pictures), frames // 2)

    def test_each_half_and_size(self):
        """The tiles and the sprites from either half, with 8 and with 16 rows."""
        for fixed in range(0x00, 0x40, 0x08):
            with self.subTest(f"$2000 = ${fixed:02X}"):
                self.both(0x80, fixed, 80)

    def test_changes_at_odd_moments(self):
        """All that changes in $2000, in each region."""
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region):
                self.both(0xBF, 0x00, 80, "--region", region)

    def test_each_phase_of_the_clocks(self):
        """How far into a cycle the interrupt line goes up depends on the phase between the two chips. With the
        sprites alone in the upper half the board counts soonest after dot 257, so there a bound that is too
        long shows first: one with two cycles more than ours on PAL, and with three on the others."""
        for region, phases in (("ntsc", (1, 2, 3)), ("pal", (0, 1, 2)), ("dendy", (0, 1, 3))):
            for alignment in phases:
                with self.subTest(region=region, alignment=alignment):
                    lines = ["rnm 1", f"region {region}", "power-on.ram fill:00",
                             f"power-on.alignment {alignment}", "port0 none", "port1 none", "port2 none"]
                    lines += ["f . - -"] * 100
                    with open(self.path("phase.rnm"), "w") as f:
                        f.write("\n".join(lines) + "\n")
                    self.both(0x80, 0x08, 100, "--movie", self.path("phase.rnm"))


if __name__ == "__main__":
    unittest.main()
