"""A frame with sound runs by blocks of instructions (crates/quick), a frame that is watched runs cycle by
cycle. Both have to give the same sound file and leave the same console."""
import os
import subprocess
import tempfile
import unittest

from harness import RATNES, ines, ratnes


def restless_rom():
    """All that the sound chip can be told, in an order without a plan: every 1,300 to 10,000 cycles a byte
    goes to one of $4000-$401F. The frame counter's and the DMC's interrupts are answered."""
    code = bytes([
        0x78, 0xD8,                   # SEI; CLD
        0xA2, 0xFF, 0x9A,             # LDX #$FF; TXS
        0xA9, 0x5D, 0x85, 0x10,       # $10 = $5D
        0xA9, 0xC3, 0x85, 0x11,       # $11 = $C3
        0xA9, 0x1F, 0x8D, 0x15, 0x40, # all five channels on
        0x58,                         # CLI
        # $C013, the next number: a shift register of 16 bits.
        0x46, 0x11, 0x66, 0x10,       # LSR $11; ROR $10
        0x90, 0x06,                   # BCC $C01F
        0xA5, 0x11, 0x49, 0xB4, 0x85, 0x11,  # $11 ^= $B4
        # $C01F, a wait of 1 to 8 rounds.
        0xA5, 0x10, 0x29, 0x07, 0xA8, # LDA $10; AND #$07; TAY
        0xA2, 0x00,                   # LDX #$00
        0xCA, 0xD0, 0xFD,             # DEX; BNE
        0x88, 0x10, 0xF8,             # DEY; BPL to the LDX
        # The byte.
        0xA5, 0x11, 0x29, 0x1F, 0xAA, # LDA $11; AND #$1F; TAX
        0xA5, 0x10, 0x9D, 0x00, 0x40, # LDA $10; STA $4000,X
        0x4C, 0x13, 0xC0,             # JMP $C013
    ])
    assert code[0x13] == 0x46 and code[0x1F] == 0xA5
    answer = bytes([
        0x48,                         # PHA
        0xAD, 0x15, 0x40,             # LDA $4015, which ends the frame counter's
        0xA9, 0x1F, 0x8D, 0x15, 0x40, # $4015 = $1F, which ends the DMC's
        0x68, 0x40,                   # PLA; RTI
    ])
    prg = bytearray([0x6D] * 16384)
    prg[0:len(code)] = code
    prg[0x100:0x100 + len(answer)] = answer
    prg[0x3FFA:0x4000] = bytes([0x0A, 0xC1, 0x00, 0xC0, 0x00, 0xC1])
    return ines(prg)


def sound_of(wav):
    assert wav[:4] == b"RIFF" and wav[36:40] == b"data"
    return wav[44:]


class FramesWithSound(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.rom = self.path("restless.nes")
        with open(self.rom, "wb") as f:
            f.write(restless_rom())

    def path(self, name):
        return os.path.join(self.folder, name)

    def read(self, name):
        with open(self.path(name), "rb") as f:
            return f.read()

    def run_it(self, name, *options):
        done = ratnes("run", self.rom, "--wav", self.path(name + ".wav"), "--save-state", self.path(name + ".state"),
                      *options)
        self.assertEqual(done.returncode, 0, done.stderr)
        return self.read(name + ".wav"), self.read(name + ".state")

    def both(self, *options):
        blocks = self.run_it("blocks", *options)
        cycles = self.run_it("cycles", "--coverage", self.path("coverage.txt"), *options)
        self.assertEqual(blocks[1], cycles[1], "the console")
        self.assertEqual(blocks[0], cycles[0], "the sound")
        # Enough of it, and not silence.
        self.assertGreater(len(set(sound_of(blocks[0]))), 100)
        return blocks[0]

    def test_each_region(self):
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region):
                self.both("--region", region, "--frames", "25")

    def test_other_pads_do_not_change_the_sound(self):
        # These consoles' pads are wired in another way, and their frames go cycle by cycle.
        standard = self.both("--frames", "25")
        for console in ("famicom", "nes-101"):
            with self.subTest(console):
                self.assertEqual(self.both("--console", console, "--frames", "25"), standard)

    def test_with_the_reset_button(self):
        lines = ["version 3", "port0 1", "port1 0", "port2 0"]
        lines += ["|%d|........|||" % (i in (7, 8, 16)) for i in range(25)]
        with open(self.path("resets.fm2"), "w") as f:
            f.write("\n".join(lines) + "\n")
        self.both("--movie", self.path("resets.fm2"), "--force")

    def test_pipe_gives_the_same_sound(self):
        whole = sound_of(self.run_it("whole", "--frames", "20")[0])
        pipe = subprocess.Popen([RATNES, "pipe", self.rom], stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        try:
            pipe.stdout.readline()
            parts = []
            for _ in range(20):
                pipe.stdin.write(b"step 00 00\n")
                pipe.stdin.flush()
                word, _frames, _cycles, video, sound = pipe.stdout.readline().split()
                self.assertEqual(word, b"frame")
                pipe.stdout.read(int(video))
                parts.append(pipe.stdout.read(int(sound)))
                self.assertEqual(pipe.stdout.readline(), b"end\n")
        finally:
            pipe.stdin.close()
            pipe.wait(timeout=30)
            pipe.stdout.close()
        self.assertEqual(b"".join(parts), whole)


if __name__ == "__main__":
    unittest.main()
