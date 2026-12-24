"""Sprite DMAs at odd moments. In the vertical blank a frame that nobody watches does them in one piece
(crates/quick/src/copy.rt), and a frame that is watched does them cycle by cycle. Both have to give the
same pictures and the same sound, and leave the same console."""
import os
import tempfile
import unittest

from harness import ines, ratnes


def copying_rom():
    """Starts sprite DMAs in an order without a plan: anywhere in the frame, with rendering on or off, to
    any place in sprite memory, half of them from work RAM and the rest from any page. In between, a byte
    goes to one of $4000-$401F, so that samples are fetched, interrupts come and the controllers are read
    out. The frame counter's and the DMC's interrupts are answered."""
    start = bytes([
        0x78, 0xD8,                   # SEI; CLD
        0xA2, 0xFF, 0x9A,             # LDX #$FF; TXS
        0xA9, 0x5D, 0x85, 0x10,       # $10 = $5D
        0xA9, 0xC3, 0x85, 0x11,       # $11 = $C3
        0xA9, 0x1F, 0x8D, 0x15, 0x40, # all five channels on
        0x58,                         # CLI
        0x4C, 0x00, 0xC2,             # JMP $C200
    ])
    # $C100, the next number: five steps of a shift register of 16 bits.
    number = bytes([
        0xA0, 0x05,                   # LDY #5
        0x46, 0x11, 0x66, 0x10,       # $C102: LSR $11; ROR $10
        0x90, 0x06,                   # BCC $C10E
        0xA5, 0x11, 0x49, 0xB4, 0x85, 0x11,  # $11 ^= $B4
        0x88, 0xD0, 0xF1,             # $C10E: DEY; BNE $C102
        0xA5, 0x10, 0x60,             # LDA $10; RTS
    ])
    assert number[2] == 0x46 and number[14] == 0x88 and 17 - 0x0F == 2
    jsr = [0x20, 0x00, 0xC1]          # A = the next number
    loop = bytes(
        jsr + [0xAA]                              # TAX
        + jsr + [0x9D, 0x00, 0x02]                # STA $0200,X
        + [0x9D, 0x00, 0x05]                      # STA $0500,X
        + jsr + [0x9D, 0x00, 0x06]                # STA $0600,X
        + [0x9D, 0x00, 0x07]                      # STA $0700,X
        + jsr + [0xAA, 0xCA, 0xD0, 0xFD]          # wait: TAX; DEX; BNE
        + jsr + [0x29, 0x1E, 0x8D, 0x01, 0x20]    # $2001: rendering
        + jsr + [0x29, 0xB8, 0x8D, 0x00, 0x20]    # $2000: NMI, 8x16 sprites, pattern tables
        + jsr + [0x8D, 0x03, 0x20]                # $2003: where the bytes go
        + jsr + [0x30, 0x07]                      # BMI: any page
        + jsr + [0x29, 0x1F, 0x10, 0x03]          # a page of work RAM; BPL
        + jsr
        + [0x8D, 0x14, 0x40]                      # STA $4014
        + jsr + [0x29, 0x1F, 0xAA]                # TAX, below $20
        + jsr + [0x9D, 0x00, 0x40]                # STA $4000,X
        + [0x4C, 0x00, 0xC2]                      # JMP $C200
    )
    answer = bytes([
        0x48,                         # PHA
        0xAD, 0x15, 0x40,             # LDA $4015, which ends the frame counter's
        0xA9, 0x1F, 0x8D, 0x15, 0x40, # $4015 = $1F, which ends the DMC's
        0x68, 0x40,                   # PLA; RTI
    ])
    prg = bytearray((i * 37 + (i >> 8) * 11) & 0xFF for i in range(16384))
    for at, code in ((0, start), (0x100, number), (0x200, loop), (0x300, answer)):
        prg[at:at + len(code)] = code
    prg[0x3FFA:0x4000] = bytes([0x0A, 0xC3, 0x00, 0xC0, 0x00, 0xC3])
    return ines(prg, bytes((i * 73 ^ (i >> 4) * 29) & 0xFF for i in range(8192)))


class CopiesAtOddMoments(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.rom = self.path("copying.nes")
        with open(self.rom, "wb") as f:
            f.write(copying_rom())

    def path(self, name):
        return os.path.join(self.folder, name)

    def run_it(self, name, *options):
        files = [self.path(name + end) for end in (".wav", ".state")]
        done = ratnes("run", self.rom, "--hash-every", "1", "--wav", files[0], "--save-state", files[1], *options)
        self.assertEqual(done.returncode, 0, done.stderr)
        read = []
        for path in files:
            with open(path, "rb") as f:
                read.append(f.read())
        return done.stdout, read[0], read[1]

    def both(self, frames, *options):
        pieces = self.run_it("pieces", *options)
        cycles = self.run_it("cycles", "--coverage", self.path("coverage.txt"), *options)
        self.assertEqual(pieces[2], cycles[2], "the console")
        self.assertEqual(pieces[1], cycles[1], "the sound")
        self.assertEqual(pieces[0], cycles[0], "the pictures")
        # They are not all the same picture.
        self.assertGreater(len(set(pieces[0].split())), frames // 2)

    def test_each_region(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region):
                self.both(60, "--region", region, "--frames", "60")

    def test_with_the_reset_button(self):
        lines = ["version 3", "port0 1", "port1 0", "port2 0"]
        lines += ["|%d|........|||" % (i in (7, 8, 16, 29)) for i in range(40)]
        with open(self.path("resets.fm2"), "w") as f:
            f.write("\n".join(lines) + "\n")
        self.both(40, "--movie", self.path("resets.fm2"), "--force")


if __name__ == "__main__":
    unittest.main()
