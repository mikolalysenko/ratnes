"""Taito's Arkanoid controller, plugged in with `--vaus`.

The programs strobe OUT0, wait for the conversion and read the port; what they
must see is what https://www.nesdev.org/wiki/Arkanoid_controller says.
"""
import os
import re
import tempfile
import unittest

from harness import ines, ratnes
from screen_pictures import PADDLE_BUTTON, PADDLE_POLL, paddletest_value

LDA, STA_ABS, STA_ABX, INX = 0xA9, 0x8D, 0x9D, 0xE8


def strobe():
    """LDA #1; STA $4016; LDA #0; STA $4016."""
    return bytes([LDA, 1, STA_ABS, 0x16, 0x40, LDA, 0, STA_ABS, 0x16, 0x40])


def wait(loops):
    """About `loops` times 1,280 cycles: LDY #n; LDX #0; DEX; BNE; DEY; BNE."""
    return bytes([0xA0, loops, 0xA2, 0x00, 0xCA, 0xD0, 0xFD, 0x88, 0xD0, 0xF8])


def read(port, count, to):
    """`count` reads of $4016 or $4017 to `to`, to+1, ... in RAM."""
    code = bytes([0xA2, 0x00])
    loop = bytes([0xAD, 0x16 + port, 0x40, STA_ABX, to & 0xFF, to >> 8, INX, 0xE0, count])
    return code + loop + bytes([0xD0, (-(len(loop) + 2)) & 0xFF])


def program(body):
    code = bytes([0x78, 0xD8, 0xA2, 0xFF, 0x9A]) + body
    code += bytes([0x4C, (0x8000 + len(code)) & 0xFF, 0x80 + (len(code) >> 8)])
    prg = bytearray(code + b"\xEA" * (32768 - len(code)))
    prg[0x7FFA:0x8000] = bytes([0x00, 0x80] * 3)
    return ines(bytes(prg))


class Vaus(unittest.TestCase):
    def run_program(self, body, *args, count=10, at=0x300, frames=6):
        with tempfile.TemporaryDirectory() as folder:
            rom = os.path.join(folder, "t.nes")
            with open(rom, "wb") as f:
                f.write(program(body))
            peek = ",".join("%04X" % (at + i) for i in range(count))
            res = ratnes("run", rom, "--frames", frames, "--peek", peek, *args)
        self.assertEqual(res.returncode, 0, res.stderr)
        found = dict(re.findall(r"([0-9A-F]{4})[:=] ?\$?([0-9A-F]{2})", res.stdout.decode()))
        return [int(found["%04X" % (at + i)], 16) for i in range(count)]

    def converted(self, socket, position, port, fire=False, reads=10):
        body = strobe() + wait(12) + read(port, reads, 0x300)
        spec = "%s:%d%s" % (socket, position, "+" if fire else "")
        return self.run_program(body, "--vaus", spec, count=reads)

    def value(self, got, line):
        """The nine bits read on `line`, highest first, turned the right way up."""
        return int("".join("0" if byte >> line & 1 else "1" for byte in got[:9]), 2)

    def test_position_on_each_socket(self):
        for socket, port, line in (("1", 0, 4), ("2", 1, 4), ("expansion", 1, 1)):
            for position in (0, 1, 2, 0x55, 0xC4, 0x100, 0x155, 0x1F8, 511):
                with self.subTest(socket=socket, position=position):
                    got = self.converted(socket, position, port)
                    self.assertEqual(self.value(got, line), position)

    def test_bits_past_the_ninth_repeat_it(self):
        for position in (0x154, 0x155):
            got = self.converted("2", position, 1, reads=20)
            self.assertEqual({byte >> 4 & 1 for byte in got[8:]}, {1 - position % 2})

    def test_button(self):
        for socket, port, line in (("1", 0, 3), ("2", 1, 3), ("expansion", 0, 1)):
            for fire in (False, True):
                with self.subTest(socket=socket, fire=fire):
                    got = self.converted(socket, 200, port, fire=fire)
                    self.assertEqual({byte >> line & 1 for byte in got}, {int(fire)})

    def test_standard_controller_is_unplugged_only_from_its_port(self):
        # A controller's register feeds in ones behind the buttons; an empty D0 reads as 0.
        self.assertEqual({b & 1 for b in self.converted("2", 200, 1, reads=12)}, {0})
        self.assertEqual([b & 1 for b in self.converted("2", 200, 0, reads=12)], [0] * 8 + [1] * 4)
        self.assertEqual([b & 1 for b in self.converted("expansion", 200, 1, reads=12)], [0] * 8 + [1] * 4)

    def test_upper_bits_keep_the_bus(self):
        for byte in self.converted("2", 200, 1, fire=True):
            self.assertEqual(byte & 0xE0, 0x40)

    def test_lines_stay_low_without_the_controller(self):
        body = strobe() + wait(12) + read(1, 12, 0x300)
        self.assertEqual(self.run_program(body, count=12), [0x40] * 8 + [0x41] * 4)

    def test_reading_before_the_conversion_ends_gives_the_last_one(self):
        # Two conversions; the second is read at once, so its eight bits are the first's.
        body = strobe() + wait(12) + strobe() + read(1, 8, 0x300)
        got = self.run_program(body, "--vaus", "2:300", count=8)
        self.assertEqual(int("".join("0" if b >> 4 & 1 else "1" for b in got), 2), 300 >> 1)

    def test_a_strobe_during_a_conversion_only_clears_the_counter(self):
        # 400 counts of 25 cycles; a second strobe some 5,100 cycles in leaves the rest to count.
        body = strobe() + wait(4) + strobe() + wait(12) + read(1, 9, 0x300)
        got = self.run_program(body, "--vaus", "2:400", count=9)
        self.assertAlmostEqual(self.value(got, 4), 400 - 5150 // 25, delta=3)

    def test_the_knob_turns_at_its_frame(self):
        body = wait(60) + strobe() + wait(12) + read(1, 9, 0x300)
        for script, position in (("2:100,2=300", 300), ("2:100,40=300", 100)):
            got = self.run_program(body, "--vaus", script, count=9, frames=10)
            self.assertEqual(self.value(got, 4), position)

    def test_bad_scripts_are_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            rom = os.path.join(folder, "t.nes")
            with open(rom, "wb") as f:
                f.write(program(b""))
            for spec in ("3:1", "2", "2:", "2:512", "2:5=1,5=2", "2:x", "2:1,,2"):
                self.assertNotEqual(ratnes("run", rom, "--frames", 1, "--vaus", spec).returncode, 0, spec)
            state = os.path.join(folder, "s")
            res = ratnes("run", rom, "--frames", 1, "--vaus", "2:1", "--save-state", state)
            self.assertNotEqual(res.returncode, 0)


class PaddleTest(unittest.TestCase):
    """The rule of `screen_pictures.check_paddletest` on made-up traces of PaddleTest.nes."""

    def value(self, events, position):
        lines = {"poll": PADDLE_POLL + "  A:00", "button": PADDLE_BUTTON + "  A:50"}
        return paddletest_value("\n".join(lines[e] for e in events.split()), position)

    def test_one_button_read_drops_the_first_of_nine_bits(self):
        for position in (0x62, 0xF2, 0x162, 0x155):
            self.assertEqual(self.value("poll button poll button", position), position & 0xFF)

    def test_a_missed_frame_shifts_once_more(self):
        self.assertEqual(self.value("poll button button poll button", 0x62), 0xC4)
        self.assertEqual(self.value("poll button button poll button", 0x63), 0xC7)

    def test_the_screen_shows_the_poll_before_the_last_frame(self):
        self.assertIsNone(self.value("poll button poll", 0x62))
        self.assertEqual(self.value("poll button poll button button poll", 0x62), 0x62)


if __name__ == "__main__":
    unittest.main()
