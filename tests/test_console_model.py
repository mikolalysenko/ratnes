"""What `--console` changes: the pads of the first Famicoms, the open lines of the ports, and what the reset
button reaches.

"On the RF Famicom, additional hardware outside the 2A03 only passes joypad 1 /OE and joypad 2 /OE through
during one half of the clock cycle, meaning the joypad sees a clock on every single CPU read cycle rather
than just every contiguous set." https://www.nesdev.org/wiki/DMA#Register_conflicts
The same measured by its author: https://forums.nesdev.org/viewtopic.php?p=275468#p275468
"""
import hashlib
import os
import subprocess
import tempfile
import unittest

from harness import RATNES, ines, ratnes

# A pad sends its buttons in this order.
SELECT, START, RIGHT = 0x04, 0x08, 0x80
MODELS = ("nes-001", "nes-101", "av-famicom", "famicom")


def piped(path, commands, *options):
    return subprocess.run([RATNES, "pipe", path, *options], input="\n".join([*commands, "quit"]).encode() + b"\n",
                          capture_output=True, timeout=120)


def reads_rom(nops, more):
    """Strobes the pads, starts a DMC transfer, waits `nops`, and reads both pads eight times: the bits go to
    $00-$07 and $08-$0F. `more` puts the transfer into the other half of the APU's cycle."""
    code = bytearray(b"\x78\xA9\x40\x8D\x17\x40\xA9\x0F\x8D\x10\x40\xA9\x00\x8D\x12\x40\x8D\x13\x40")
    code += b"\xA9\x01\x8D\x16\x40\xA9\x00\x8D\x16\x40\xA9\x10"
    code += b"\x24\x00" * more + b"\x8D\x15\x40" + b"\xEA" * nops
    for port in (0, 1):
        for i in range(8):
            code += bytes([0xAD, 0x16 + port, 0x40, 0x29, 0x01, 0x85, 8 * port + i])
    end = 0xC000 + len(code)
    prg = bytearray(b"\xEA" * 16384)
    prg[:len(code) + 3] = code + bytes([0x4C, end & 0xFF, end >> 8])
    prg[0x3FFA:0x4000] = b"\x00\xC0" * 3
    return ines(prg)


def looping(code):
    """A ROM that runs `code` and stops, or goes round if it has a jump of its own."""
    prg = bytearray(b"\xEA" * 16384)
    end = 0xC000 + len(code)
    prg[:len(code) + 3] = code + bytes([0x4C, end & 0xFF, end >> 8])
    prg[0x3FFA:0x4000] = b"\x00\xC0" * 3
    return ines(prg)


def open_lines_rom(byte):
    """Reads $4016 and $4017 into $00 and $01 with `byte` on the bus. LDA $3F17,X passes $3F16 on its way, which gives
    what was last written to the PPU, and LDA $3F18,X passes $3F17, the video memory's byte that waits in the PPU."""
    code = b"\x78\xA2\xFF\xA9" + bytes([byte]) + b"\x8D\x02\x20\xBD\x17\x3F\x85\x00"
    to_2000 = b"\xA9\x20\x8D\x06\x20\xA9\x00\x8D\x06\x20"
    code += to_2000 + b"\xA9" + bytes([byte]) + b"\x8D\x07\x20" + to_2000 + b"\xAD\x07\x20"
    return looping(code + b"\xBD\x18\x3F\x85\x01")


def early_rom():
    """Writes $5A to the video memory at $2000 at once after power-on, and reads it back into $00."""
    to_2000 = b"\xA9\x20\x8D\x06\x20\xA9\x00\x8D\x06\x20"
    return looping(b"\x78" + to_2000 + b"\xA9\x5A\x8D\x07\x20" + to_2000 + b"\xAD\x07\x20\xAD\x07\x20\x85\x00")


def listening_rom():
    """Puts what $4016 gives into $0300-$03FF, once in about 29,780 cycles, and the second pad's buttons into $10."""
    code = bytearray(b"\x78\xA2\x00\x9A")
    loop = 0xC000 + len(code)
    code += b"\xAD\x16\x40\x9D\x00\x03\xE8"
    code += b"\xA9\x01\x8D\x16\x40\xA9\x00\x8D\x16\x40\xA0\x08\xAD\x17\x40\x4A\x26\x10\x88\xD0\xF7"
    code += b"\xA0\x17\xA9\x00\x38\xE9\x01\xD0\xFC\x88\xD0\xF9"  # 23 times 256 * 5 + 4 cycles
    return looping(code + bytes([0x4C, loop & 0xFF, loop >> 8]))


class ConsoleModelTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def rom(self, image):
        path = os.path.join(self.dir.name, "model.nes")
        with open(path, "wb") as out:
            out.write(image)
        return path

    def pipe(self, path, commands, *options):
        done = piped(path, commands, *options)
        self.assertEqual(done.returncode, 0, done.stderr)
        return [line for line in done.stdout.split(b"\n") if line.startswith(b"ok peek")]

    def lost(self, console):
        """How many bits of the first pad a transfer costs that falls near its first read, for each place."""
        found = []
        for more in (0, 1):
            for nops in range(5):
                path = self.rom(reads_rom(nops, more))
                peek = self.pipe(path, ["step_cycles 400 00 00", "peek 0000 16"], "--console", console)[0]
                # No button is down, so that every 1 has come after the eighth bit.
                bits = bytes.fromhex(peek.split()[-1].decode())
                self.assertEqual(sorted(bits[:8]), list(bits[:8]))
                self.assertEqual(sum(bits[8:]), 0)
                found.append(sum(bits[:8]))
        return found

    def test_a_famicoms_pad_sees_a_clock_in_every_cycle(self):
        # A load transfer that halts the first read of $4016 repeats it on the two cycles before the DMC's own
        # read, or on three. A front loader's pad sees one long read there and one short after it.
        ports = self.lost("nes-001")
        self.assertEqual(self.lost("av-famicom"), ports)
        self.assertEqual(self.lost("nes-101"), ports)
        wired = self.lost("famicom")
        self.assertEqual(set(ports), {0, 1}, ports)
        self.assertEqual([n > 0 for n in wired], [n > 0 for n in ports], wired)
        self.assertEqual({n for n in wired if n}, {2}, wired)

    def test_a_famicoms_second_pad_has_no_select_and_no_start(self):
        # https://www.nesdev.org/wiki/Standard_controller#Famicom
        path = self.rom(reads_rom(5, 0))
        pressed = SELECT | START | RIGHT
        for console, second in (("nes-001", pressed), ("av-famicom", pressed), ("famicom", RIGHT)):
            peek = self.pipe(path, [f"step_cycles 400 {pressed:02x} {pressed:02x}", "peek 0000 16"], "--console", console)[0]
            bits = bytes.fromhex(peek.split()[-1].decode())
            for port, want in ((0, pressed), (1, second)):
                got = sum(bit << i for i, bit in enumerate(bits[8 * port:8 * port + 8]))
                self.assertEqual(got, want, (console, port))

    def test_run_has_the_same_console(self):
        path = self.rom(reads_rom(0, 0))
        for console in ("nes-001", "famicom"):
            piped_bits = self.pipe(path, ["step_n 2 00 00", "peek 0000 16"], "--console", console)[0].split()[-1]
            done = ratnes("run", path, "--console", console, "--frames", "2", "--peek", ",".join("%04X" % n for n in range(16)))
            self.assertEqual(done.returncode, 0, done.stderr)
            bits = [line.split(b"=")[1] for line in done.stdout.split() if b"=" in line]
            self.assertEqual(b"".join(bits), piped_bits, console)

    def test_open_lines_keep_what_the_bus_had(self):
        # https://www.nesdev.org/wiki/Controller_reading#Unconnected_data_lines_and_open_bus has the table, and
        # https://forums.nesdev.org/viewtopic.php?p=143756#p143756 the values read from both NES models.
        want = {"nes-001": 0, "nes-101": 0x04, "av-famicom": 0x18, "famicom": 0x18}
        for byte in (0x00, 0x3F, 0xFF, 0x54):
            path = self.rom(open_lines_rom(byte))
            for console in MODELS:
                peek = self.pipe(path, ["step_cycles 200 00 00", "peek 0000 2"], "--console", console, "--ppu-warmup", "off")[0]
                first, second = bytes.fromhex(peek.split()[-1].decode())
                self.assertEqual(first & 0xFE, byte & (0xE0 | want[console]), (console, byte))
                self.assertEqual(second & 0xFE, byte & 0xE0, (console, byte))

    def heard(self, done):
        self.assertEqual(done.returncode, 0, done.stderr)
        cells = dict(cell.split(b"=") for cell in done.stdout.split() if b"=" in cell)
        levels = [int(cells[b"%04X" % (0x0300 + n)], 16) >> 2 & 1 for n in range(60)]
        return levels, int(cells[b"0010"], 16)

    def test_the_microphone(self):
        """The second pad's Start stands for somebody who blows into it. On its line there is a noise then, and the
        button itself isn't there."""
        path = self.rom(listening_rom())
        with open(path, "rb") as rom:
            header = ["rnm 1", "rom-sha256 " + hashlib.sha256(rom.read()).hexdigest(), "region ntsc", "power-on.ram fill:00",
                      "power-on.alignment 0", "port0 gamepad", "port1 gamepad", "port2 none"]
        movie, again = (os.path.join(self.dir.name, name) for name in ("a.rnm", "b.rnm"))
        peek = ("--peek", ",".join("%04X" % n for n in [0x10, *range(0x300, 0x33C)]))
        for blows, buttons in ((False, "R......."), (True, "R...T...")):
            with open(movie, "w", encoding="ascii") as out:
                out.write("\n".join([*header, "microphone 1"] + ["f . ........ " + buttons] * 70) + "\n")
            levels, pad = self.heard(ratnes("run", path, "--movie", movie, "--record", again, *peek))
            self.assertEqual(pad, 0x01, "the bits come out in the order in which the pad sends them: only Right")
            changes = sum(a != b for a, b in zip(levels[2:], levels[3:]))
            self.assertTrue(changes > 20 if blows else levels == [0] * 60, levels)
            # A recording says that it was a Famicom, by its microphone.
            with open(again, encoding="ascii") as text:
                self.assertIn("microphone 1\n", text.read())
            self.assertEqual(self.heard(ratnes("run", path, "--movie", again, *peek)), (levels, pad))
            self.assertEqual(self.heard(ratnes("run", path, "--movie", movie, "--console", "famicom", *peek)), (levels, pad))
        bad = ratnes("run", path, "--movie", movie, "--console", "av-famicom")
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn(b"the movie uses the microphone, which only --console famicom has", bad.stderr)

    def test_what_a_movie_cannot_say_is_not_recorded(self):
        path = self.rom(reads_rom(0, 0))
        record = ("--record", os.path.join(self.dir.name, "x.rnm"))
        both = (("--ppu-warmup", "off"), ("--ppu", "2c02e"), ("--oam-addr-copies", "on"), ("--slow-rise", "on"),
                ("--oam-carry", "ideal"), ("--attribute-feedback", "on"),
                ("--ppudata-latch", "and"), ("--ppudata-latch", "data"),
                ("--reset-wiring", "ignored"), ("--reset-dot-offset", "1"), ("--console", "nes-101"), ("--console", "av-famicom"),
                ("--console", "famicom", "--reset-wiring", "front-loader"), ("--console", "famicom", "--ppu-warmup", "on"))
        cases = [(("run", path, "--frames", "1"), options) for options in (*both, ("--reset-hold", "9"), ("--board-revision", "alt"),
                                                                    ("--pc", "8000"))]
        cases += [(("pipe", path), options) for options in both]
        for command, options in cases:
            done = ratnes(*command, *options, *record)
            self.assertNotEqual(done.returncode, 0, (command[0], options))
            self.assertIn(b"--record cannot be used with ", done.stderr, (command[0], options))
        for command in (("run", path, "--frames", "1"), ("pipe", path)):
            for options in (("--ppu-warmup", "on"), ("--reset-wiring", "front-loader"), ("--console", "nes-001"), ("--console", "famicom"),
                            ("--console", "famicom", "--ppu-warmup", "off")):
                done = subprocess.run([RATNES, *command, *options, *record], input=b"quit\n", capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, (command[0], options, done.stderr))

    def test_a_famicoms_picture_chip_is_ready_for_the_first_writes(self):
        """It starts about a frame before the processor (https://www.nesdev.org/wiki/PPU_power_up_state). A game
        that checks its cartridge at once by way of $2006 and $2007 stops for good where the writes are ignored."""
        path = self.rom(early_rom())
        movie = os.path.join(self.dir.name, "early.rnm")
        for options, want in (((), 0), (("--console", "nes-001"), 0), (("--console", "nes-101"), 0),
                              (("--console", "av-famicom"), 0), (("--console", "famicom"), 0x5A),
                              (("--console", "famicom", "--ppu-warmup", "on"), 0),
                              (("--console", "nes-001", "--ppu-warmup", "off"), 0x5A)):
            peek = self.pipe(path, ["step_cycles 400 00 00", "peek 0000 1"], *options)[0]
            self.assertEqual(int(peek.split()[-1], 16), want, options)
            done = ratnes("run", path, "--frames", "2", "--peek", "0000", *options)
            self.assertIn(b"0000=%02X" % want, done.stdout.upper(), options)
        # A recording that says Famicom plays on one.
        for command in (("run", path, "--frames", "2"), ("pipe", path)):
            done = subprocess.run([RATNES, *command, "--console", "famicom", "--record", movie],
                                  input=b"step_n 2 00 00\nquit\n", capture_output=True, timeout=60)
            self.assertEqual(done.returncode, 0, done.stderr)
            again = ratnes("run", path, "--movie", movie, "--peek", "0000")
            self.assertIn(b"0000=5A", again.stdout.upper(), command[0])

    def test_what_the_reset_reaches(self):
        # https://www.nesdev.org/wiki/PPU_power_up_state
        path = self.rom(reads_rom(0, 0))
        for options, wired in ((("nes-001",), True), (("nes-101",), False), (("famicom",), False), (("av-famicom",), False),
                               (("famicom", "--reset-wiring", "front-loader"), True)):
            done = piped(path, ["step_n 3 00 00", "step_cycles 9000 00 00", "step_cycles 1 00 00 reset"],
                         "--console", *options)
            self.assertEqual(done.returncode, 0, done.stderr)
            line = [x.split() for x in done.stdout.split(b"\n") if x.startswith(b"ok cycles")][-1]
            self.assertEqual(int(line[-2]) == 0, wired, (options, line))

    def test_refusals(self):
        path = self.rom(reads_rom(0, 0))
        for command, message in ((("run", path, "--frames", "1", "--console", "pc-10"), b"unknown --console"),
                                 (("pipe", path, "--console", "pc-10"), b"unknown --console"),
                                 (("run", path, "--frames", "1", "--console", "famicom", "--vaus", "1:5"),
                                  b"only as --vaus expansion:")):
            done = ratnes(*command)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn(message, done.stderr)


if __name__ == "__main__":
    unittest.main()
