"""The keyboard of Family BASIC on the expansion port (`--keyboard`, `src/keyboard.rt`).

The program scans it as https://www.nesdev.org/wiki/Family_BASIC_Keyboard says Family BASIC does; `MATRIX` is that
page's table, written down here apart from the one in the emulator.
"""
import os
import re
import subprocess
import tempfile
import unittest

from harness import RATNES, ines, ratnes

# Row by row: the keys on D4, D3, D2 and D1 of the first column, then of the second.
MATRIX = [
    ("] [ RETURN F8", "STOP YEN RSHIFT KANA"),
    ("; : @ F7", "^ - / _"),
    ("K L O F6", "0 P COMMA ."),
    ("J U I F5", "8 9 N M"),
    ("H G Y F4", "6 7 V B"),
    ("D R T F3", "4 5 C F"),
    ("A S W F2", "3 E Z X"),
    ("CTR Q ESC F1", "2 1 GRPH LSHIFT"),
    ("LEFT RIGHT UP HOME", "INS DEL SPACE DOWN"),
]
KEYS = [(key, 2 * row + column, 0x10 >> place)
        for row, columns in enumerate(MATRIX) for column, keys in enumerate(columns)
        for place, key in enumerate(keys.split())]
# Eleven rows of two columns are read, so the last one is the first again; then once with the matrix switched off.
ROWS, OFF = 11, 22
UP = [0x1E] * OFF + [0]


def scanner():
    """Scans for ever, with what $4017 gave at $0300 on."""
    def column(value):
        # LDA #value; STA $4016; LDY #12; DEY; BNE; LDA $4017; AND #$1E; STA $0300,X; INX
        return bytes([0xA9, value, 0x8D, 0x16, 0x40, 0xA0, 12, 0x88, 0xD0, 0xFD,
                      0xAD, 0x17, 0x40, 0x29, 0x1E, 0x9D, 0x00, 0x03, 0xE8])
    code = bytes([0x78, 0xD8, 0xA2, 0xFF, 0x9A])
    code += bytes([0xA9, 5, 0x8D, 0x16, 0x40]) + b"\xEA" * 6 + bytes([0xA2, 0])
    row = column(4) + column(6) + bytes([0xE0, 2 * ROWS])
    code += row + bytes([0xD0, -(len(row) + 2) & 0xFF])
    code += bytes([0xA9, 0, 0x8D, 0x16, 0x40]) + b"\xEA" * 6
    code += bytes([0xAD, 0x17, 0x40, 0x29, 0x1E, 0x8D, OFF, 0x03, 0x4C, 0x05, 0x80])
    prg = bytearray(code + b"\xEA" * (32768 - len(code)))
    prg[0x7FFA:0x8000] = bytes([0x00, 0x80] * 3)
    return ines(bytes(prg))


def sold_with_a_keyboard(image):
    """The same with an NES 2.0 header whose default expansion device is $23."""
    image = bytearray(image)
    image[7], image[15] = 0x08, 0x23
    return bytes(image)


def hurried():
    """Writes to $4016 and reads of $4017 as close to each other as they can be, in get and in put cycles, with a tone
    on. What was read goes to $0300 on, over and over."""
    def keep(read):
        return read + bytes([0x29, 0x1E, 0x9D, 0x00, 0x03, 0xE8])                       # AND #$1E; STA $0300,X; INX
    take = bytes([0xAD, 0x17, 0x40])                                                    # LDA $4017
    code = bytes([0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0xA9, 0x0F, 0x8D, 0x15, 0x40, 0xA9, 0xBF, 0x8D, 0x00, 0x40,
                  0xA9, 0x40, 0x8D, 0x02, 0x40, 0xA9, 0x08, 0x8D, 0x03, 0x40, 0xA2, 0x00])
    start = len(code)
    for value in (5, 4, 6, 4, 6, 7, 4, 0, 6, 4, 2, 6, 4):
        code += bytes([0xA9, value, 0x8D, 0x16, 0x40]) + keep(take)                     # LDA #value; STA $4016
        code += bytes([0x24, 0x00])                                                     # BIT $00: the other half
        code += bytes([0xA9, value ^ 2, 0xA0, value, 0x8D, 0x16, 0x40, 0x8C, 0x16, 0x40]) + keep(take + take)
    code += bytes([0xA9, 4, 0x8D, 0x16, 0x40])
    for _ in range(5):
        code += bytes([0xEE, 0x16, 0x40]) + keep(take) + bytes([0xCE, 0x16, 0x40]) + keep(take) + bytes([0x24, 0x00])
    code += bytes([0xE6, 0x10, 0xA5, 0x10, 0x8D, 0x02, 0x40])                           # INC $10; another pitch
    code += bytes([0x4C, start & 0xFF, 0x80 | start >> 8])
    prg = bytearray(code + b"\xEA" * (32768 - len(code)))
    prg[0x7FFA:0x8000] = bytes([0x00, 0x80] * 3)
    return ines(bytes(prg))


class Keyboard(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.rom = os.path.join(folder.name, "t.nes")
        self.save(scanner())

    def save(self, image):
        with open(self.rom, "wb") as f:
            f.write(image)

    def scan(self, *args, frames=4):
        peek = ",".join("%04X" % (0x300 + i) for i in range(OFF + 1))
        res = ratnes("run", self.rom, "--frames", frames, "--peek", peek, *args)
        self.assertEqual(res.returncode, 0, res.stderr)
        found = dict(re.findall(r"([0-9A-F]{4})[:=] ?\$?([0-9A-F]{2})", res.stdout.decode()))
        return [int(found["%04X" % (0x300 + i)], 16) for i in range(OFF + 1)]

    def down(self, *names):
        """What a scan finds with these keys down. The eleventh row is the first."""
        want = list(UP)
        for name, at, line in KEYS:
            if name in names:
                want[at] &= ~line
                if at < 2:
                    want[at + 20] &= ~line
        return want

    def test_nothing_is_there_without_it(self):
        self.assertEqual(self.scan(), [0] * (OFF + 1))

    def test_no_key_is_down(self):
        self.assertEqual(self.scan("--keyboard", "none"), UP)

    def test_seven_bit_device_number(self):
        # https://www.nesdev.org/wiki/NES_2.0#Default_Expansion_Device
        image = bytearray(sold_with_a_keyboard(scanner()))
        for number, expected in ((0x23, UP), (0xA3, UP), (0x63, [0] * (OFF + 1)), (0xE3, [0] * (OFF + 1))):
            with self.subTest(number=number):
                image[15] = number
                self.save(image)
                self.assertEqual(self.scan(), expected)

    def test_every_key(self):
        self.assertEqual(len(KEYS), 72)
        for name, _, _ in KEYS:
            with self.subTest(key=name):
                self.assertEqual(self.scan("--keyboard", name), self.down(name))

    def test_several_keys_and_turns(self):
        script = "RETURN+LSHIFT,6=A+S+1,9=none"
        self.assertEqual(self.scan("--keyboard", script, frames=5), self.down("RETURN", "LSHIFT"))
        self.assertEqual(self.scan("--keyboard", script, frames=8), self.down("A", "S", "1"))
        self.assertEqual(self.scan("--keyboard", script, frames=12), UP)

    def test_a_cartridge_that_came_with_it(self):
        self.save(sold_with_a_keyboard(scanner()))
        self.assertEqual(self.scan(), UP)
        # Another device on the ports leaves no doubt that somebody chose what to plug in.
        self.assertEqual(self.scan("--vaus", "1:0")[:OFF], [0] * OFF)

    def test_pipe_plugs_it_in_too(self):
        for image, want in ((scanner(), [0] * (OFF + 1)), (sold_with_a_keyboard(scanner()), UP)):
            self.save(image)
            asked = b"step 00 00\n" * 4 + b"peek 0300 %d\nquit\n" % (OFF + 1)
            res = subprocess.run([RATNES, "pipe", self.rom], input=asked, capture_output=True, timeout=120)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("".join("%02X" % b for b in want).encode(), res.stdout.upper().replace(b" ", b""))

    def run_whole(self, *args):
        """What the program has read, the hash of every picture, and the sound."""
        sound = self.rom + ".wav"
        peek = ",".join("%04X" % at for at in range(0x300, 0x400))
        res = ratnes("run", self.rom, "--peek", peek, "--wav", sound, *args)
        self.assertEqual(res.returncode, 0, res.stderr)
        res = res.stdout + ratnes("run", self.rom, "--hash-every", 1, *args).stdout
        with open(sound, "rb") as f:
            return res, f.read()

    def test_blocks_are_as_single_cycles(self):
        """`--coverage` goes cycle by cycle, and without it a frame is run by blocks of instructions."""
        turns = "1=RETURN,2=F8+KANA,3=none,4=Q+ESC+SPACE,6=LSHIFT+1"
        for name, image in (("scan", scanner()), ("hurried", hurried())):
            self.save(image)
            for region in ("ntsc", "pal", "dendy"):
                for frames in (3, 8):
                    with self.subTest(program=name, region=region, frames=frames):
                        args = ["--keyboard", turns, "--frames", frames, "--region", region]
                        blocks = self.run_whole(*args)
                        single = self.run_whole(*args, "--coverage", self.rom + ".coverage")
                        self.assertEqual(blocks[0], single[0])
                        self.assertEqual(blocks[1], single[1])
                        self.assertGreater(len(blocks[1]), 1000)

    def test_what_is_refused(self):
        for args in (["--keyboard", "Q+"], ["--keyboard", "QQ"], ["--keyboard", "5=Q,5=W"],
                     ["--keyboard", "none", "--vaus", "expansion:3"], ["--keyboard", "none", "--record", "x.rnm"],
                     ["--keyboard", "none", "--zapper", "expansion:away"]):
            with self.subTest(args=args):
                self.assertNotEqual(ratnes("run", self.rom, "--frames", 1, *args).returncode, 0)


if __name__ == "__main__":
    unittest.main()
