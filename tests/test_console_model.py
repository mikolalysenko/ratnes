"""What `--console` changes: the pads of the first Famicoms, and what the reset button reaches.

"On the RF Famicom, additional hardware outside the 2A03 only passes joypad 1 /OE and joypad 2 /OE through
during one half of the clock cycle, meaning the joypad sees a clock on every single CPU read cycle rather
than just every contiguous set." https://www.nesdev.org/wiki/DMA#Register_conflicts
The same measured by its author: https://forums.nesdev.org/viewtopic.php?p=275468#p275468
"""
import os
import subprocess
import tempfile
import unittest

from harness import RATNES, ines, ratnes

# A pad sends its buttons in this order.
SELECT, START, RIGHT = 0x04, 0x08, 0x80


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
                                 (("run", path, "--frames", "1", "--console", "famicom", "--vaus", "1:5"), b"--console famicom cannot"),
                                 (("pipe", path, "--console", "famicom", "--record", os.path.join(self.dir.name, "x.rnm")),
                                  b"cannot be used with --console famicom")):
            done = ratnes(*command)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn(message, done.stderr)


if __name__ == "__main__":
    unittest.main()
