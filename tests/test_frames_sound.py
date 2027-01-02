"""A frame with sound runs by blocks of instructions (crates/quick), a frame that is watched runs cycle by
cycle. Both have to give the same sound file and leave the same console."""
import os
import subprocess
import tempfile
import unittest

import fds_helpers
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


# The registers of each chip that a cartridge brings, and some of the console's own that make it read samples and
# copy sprites, which an MMC5's converter hears.
OWN = [0x4014, 0x4002, 0x4010, 0x4012, 0x4013, 0x4015]
CHIPS = {
    # https://www.nesdev.org/wiki/MMC5_audio with the converter's two ways, and its list of banks
    "MMC5": (5, [0x5000, 0x5002, 0x5003, 0x5004, 0x5006, 0x5007, 0x5010, 0x5011, 0x5015, 0x5015] + OWN),
    # https://www.nesdev.org/wiki/Namco_163_audio
    "163": (19, [0x4800, 0x4800, 0x4800, 0x4800, 0x4800, 0xF800, 0xF800, 0xE000, 0x4800, 0xC000] + OWN),
    # https://www.nesdev.org/wiki/VRC6_audio
    "VRC6": (24, [0x9000, 0x9001, 0x9002, 0x9003, 0xA000, 0xA001, 0xA002, 0xB000, 0xB001, 0xB002] + OWN),
    "VRC6b": (26, [0x9000, 0x9001, 0x9002, 0x9003, 0xA000, 0xA001, 0xA002, 0xB000, 0xB001, 0xB002] + OWN),
    # https://www.nesdev.org/wiki/Sunsoft_5B_audio
    "5B": (69, [0xC000, 0xE000] * 5 + OWN),
    # https://www.nesdev.org/wiki/VRC7_audio
    "VRC7": (85, [0x9010, 0x9030] * 5 + OWN),
    # https://www.nesdev.org/wiki/FDS_audio
    "disk system": (20, [0x4080, 0x4082, 0x4083, 0x4084, 0x4085, 0x4086, 0x4087, 0x4088, 0x4089, 0x408A, 0x4040,
                         0x4052, 0x407F, 0x4023, 0x4015, 0x4011]),
}


def chip_code(registers):
    """The program of `restless_rom` for 16 registers in a list, at $E000: a byte without a plan goes to one of
    them without a plan. Before it, a byte is read from $8000-$80FF."""
    code = bytes([
        0x78, 0xD8,                   # SEI; CLD
        0xA2, 0xFF, 0x9A,             # LDX #$FF; TXS
        0xA9, 0x5D, 0x85, 0x10,       # $10 = $5D
        0xA9, 0xC3, 0x85, 0x11,       # $11 = $C3
        0xA9, 0x1F, 0x8D, 0x15, 0x40, # all five channels on
        0xEA,                         # NOP
        # $E013, the next number.
        0x46, 0x11, 0x66, 0x10,       # LSR $11; ROR $10
        0x90, 0x06,                   # BCC $E01F
        0xA5, 0x11, 0x49, 0xB4, 0x85, 0x11,  # $11 ^= $B4
        # $E01F, a wait of 1 to 128 rounds.
        0xA5, 0x10, 0x29, 0x7F, 0xAA, # LDA $10; AND #$7F; TAX
        0xCA, 0x10, 0xFD,             # DEX; BPL
        0xA6, 0x10, 0xBD, 0x00, 0x80, # LDX $10; LDA $8000,X
        # The byte.
        0xA5, 0x11, 0x29, 0x0F, 0x0A, 0xAA,  # LDA $11; AND #$0F; ASL; TAX
        0xBD, 0x00, 0xE1, 0x85, 0x12, # LDA $E100,X; STA $12
        0xBD, 0x01, 0xE1, 0x85, 0x13, # LDA $E101,X; STA $13
        0xA0, 0x00,                   # LDY #$00
        0xA5, 0x10, 0x4A, 0x45, 0x11, # LDA $10; LSR; EOR $11
        0x91, 0x12,                   # STA ($12),Y
        0x4C, 0x13, 0xE0,             # JMP $E013
    ])
    assert code[0x13] == 0x46 and code[0x1F] == 0xA5 and len(registers) == 16
    prg = bytearray((37 * i + (i >> 5)) & 0xFF for i in range(8192))
    prg[0:len(code)] = code
    prg[0x100:0x120] = b"".join(bytes([r & 0xFF, r >> 8]) for r in registers)
    prg[0x180] = 0x40                 # RTI
    prg[0x1FFA:0x2000] = bytes([0x80, 0xE1, 0x00, 0xE0, 0x80, 0xE1])
    return bytes(prg)


def chip_rom(mapper, registers):
    code = chip_code(registers)
    if mapper == 20:
        disk = fds_helpers.misc([fds_helpers.track(fds_helpers.side_blocks(0))])
        return fds_helpers.image(code, disk)
    return ines(bytes((11 * i + (i >> 7)) & 0xFF for i in range(24576)) + code, bytes(8192), mapper)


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

    def test_noise_groups_without_sound(self):
        # Cycle through every period in each mode. The timer keeps running
        # across writes, giving full groups and partial groups of shifts.
        # https://www.nesdev.org/wiki/APU_Noise
        code = bytearray([0x78])
        for addr, value in ((0x4015, 8), (0x400C, 0x3F), (0x400F, 8)):
            code.extend([0xA9, value, 0x8D, addr & 255, addr >> 8])
        code.extend([0xA0, 0])
        again = len(code)
        code.extend([0x98, 0x29, 0x8F, 0x8D, 0x0E, 0x40,   # $400E = Y & $8F
                     0xA2, 0, 0xCA, 0xD0, 0xFD, 0xC8,       # wait, INY
                     0x4C, again, 0xC0])
        prg = bytearray([0xEA] * 16384)
        prg[:len(code)] = code
        prg[-6:] = bytes([0, 0xC0] * 3)
        with open(self.rom, "wb") as f:
            f.write(ines(prg))
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region):
                options = ["--region", region, "--frames", 23]
                reference = self.run_it("cycles", "--coverage", self.path("coverage.txt"), *options)
                self.assertEqual(self.run_it("blocks", *options), reference)
                run = ratnes("run", self.rom, *options, "--save-state", self.path("silent.state"))
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(self.read("silent.state"), reference[1])

    def test_other_pads_do_not_change_the_sound(self):
        # These consoles' pads are wired in another way, and their frames go cycle by cycle. A Famicom's sound goes
        # through other parts on its way out, so this is the sound before them.
        standard = self.both("--frames", "25", "--sound-filter", "none")
        for console in ("famicom", "nes-101"):
            with self.subTest(console):
                self.assertEqual(self.both("--console", console, "--frames", "25", "--sound-filter", "none"), standard)

    def test_with_the_reset_button(self):
        lines = ["version 3", "port0 1", "port1 0", "port2 0"]
        lines += ["|%d|........|||" % (i in (7, 8, 16)) for i in range(25)]
        with open(self.path("resets.fm2"), "w") as f:
            f.write("\n".join(lines) + "\n")
        self.both("--movie", self.path("resets.fm2"), "--force")

    def test_sound_chips_in_cartridges(self):
        for name, (mapper, registers) in CHIPS.items():
            with open(self.rom, "wb") as f:
                f.write(chip_rom(mapper, registers))
            for region in ("ntsc", "pal"):
                with self.subTest(name, region=region):
                    self.both("--region", region, "--frames", "40")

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
