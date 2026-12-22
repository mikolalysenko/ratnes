"""The sound chips in cartridges: what they put out, against models written from the wiki's pages,
and how loud `run --wav` makes them beside the console's own channels.

Sources: https://www.nesdev.org/wiki/Namco_163_audio, https://www.nesdev.org/wiki/VRC6_audio and
https://www.nesdev.org/wiki/NSFe#mixe.
"""

import math
import os
import random
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audio_checks  # noqa: E402
from cart_helpers import BoardCase, nes2  # noqa: E402

PRG = b"\xEA" * 0x8000
CHR = bytes(0x2000)


class Namco163:
    """The page's "speculative version of a single channel update", as it is written there."""

    def __init__(self, ram):
        self.w = list(ram)
        self.turn = 0

    def update(self):
        w, base = self.w, 0x78 - 8 * self.turn
        phase = (w[base + 5] << 16) + (w[base + 3] << 8) + w[base + 1]
        freq = ((w[base + 4] & 3) << 16) + (w[base + 2] << 8) + w[base]
        length = 256 - (w[base + 4] & 0xFC)
        phase = (phase + freq) % (length << 16)
        x = ((phase >> 16) + w[base + 6]) & 0xFF
        sample = (w[x // 2] >> ((x & 1) * 4)) & 15
        out = (sample - 8) * (w[base + 7] & 15)
        w[base + 5], w[base + 3], w[base + 1] = phase >> 16, (phase >> 8) & 255, phase & 255
        self.turn = 0 if self.turn >= ((w[0x7F] >> 4) & 7) else self.turn + 1
        return out


class Vrc6:
    """Three dividers and what they clock, one CPU cycle at a time."""

    def __init__(self):
        self.reg = {}
        self.div = [0, 0, 0]
        self.duty = [15, 15]
        self.step = self.acc = 0

    def write(self, channel, low, byte):
        self.reg[channel, low] = byte
        if low == 2 and channel < 3 and not byte & 0x80:
            if channel == 2:
                self.step = self.acc = 0
            else:
                self.duty[channel] = 15

    def get(self, channel, low):
        return self.reg.get((channel, low), 0)

    def clock(self):
        speed = self.get(0, 3)
        if speed & 1:
            return
        for channel in range(3):
            if self.div[channel]:
                self.div[channel] -= 1
                continue
            period = self.get(channel, 1) + (self.get(channel, 2) & 15) * 256
            self.div[channel] = period >> (8 if speed & 4 else 4 if speed & 2 else 0)
            if not self.get(channel, 2) & 0x80:
                continue
            if channel < 2:
                self.duty[channel] = (self.duty[channel] - 1) % 16
            else:
                self.step = (self.step + 1) % 14
                if self.step == 0:
                    self.acc = 0
                elif self.step % 2 == 0:
                    self.acc = (self.acc + (self.get(2, 0) & 0x3F)) & 0xFF

    def out(self):
        total = self.acc >> 3
        for channel in range(2):
            byte = self.get(channel, 0)
            if self.get(channel, 2) & 0x80 and (byte & 0x80 or self.duty[channel] <= (byte >> 4) & 7):
                total += byte & 15
        return total


class ChipTests(BoardCase):
    def levels(self, image, commands):
        """The levels that the `snd`s among the commands print, and the chip's name."""
        got = self.run_cmds(image, commands)
        self.assertEqual(len(set(got[::2])), 1, got[:8])
        return got[0], [int(x) for x in got[1::2]]

    def test_other_boards_are_silent(self):
        for mapper in (0, 4, 210):
            self.assertEqual(self.levels(nes2(PRG, CHR, mapper=mapper), ["clk 100", "snd"]), ("silent", [0]))

    def namco(self, ram, updates):
        commands = ["w E000 40", "w F800 80"] + ["w 4800 %02X" % b for b in ram] + ["w E000 00"]
        for _ in range(updates):
            commands += ["clk 14", "snd", "clk 1", "snd"]
        return self.levels(nes2(PRG, CHR, mapper=19), commands)

    def test_namco_163_against_the_page(self):
        pick = random.Random(163)
        for channels in (0, 1, 3, 7):
            ram = [pick.randrange(256) for _ in range(128)]
            ram[0x7F] = channels << 4 | 0x0C
            chip, got = self.namco(ram, 200)
            model, want, held = Namco163(ram), [], 0
            for _ in range(200):
                want.append(held + 120)
                held = model.update()
                want.append(held + 120)
            self.assertEqual((chip, got), ("n163", want), channels)

    def test_namco_163_loudest(self):
        # A wave of 15s and 0s at volume 15: 225 steps from top to bottom.
        ram = [0xFF, 0x00] + [0] * 0x76 + [0, 0, 0, 0, 0xFD, 0, 0, 0x0F]
        self.assertEqual(sorted(set(self.namco(ram, 40)[1])), [0, 120, 225])

    def test_namco_163_off(self):
        # Bit 6 of $E000 stops the channels and what they put out.
        ram = [0xFF] * 0x78 + [0, 0, 0, 0, 0, 0, 0, 0x0F]
        commands = ["w E000 40", "w F800 80"] + ["w 4800 %02X" % b for b in ram]
        commands += ["clk 100", "snd", "w E000 00", "clk 15", "snd", "w E000 40", "snd"]
        self.assertEqual(self.levels(nes2(PRG, CHR, mapper=19), commands), ("n163", [120, 225, 120]))

    def vrc6(self, writes, mapper=24):
        """`writes`: (cycles to wait first, channel, register, byte). Compares after every cycle."""
        model, commands, want = Vrc6(), [], []
        for wait, channel, low, byte in writes:
            for _ in range(wait):
                model.clock()
                commands += ["clk 1", "snd"]
                want.append(model.out())
            model.write(channel, low, byte)
            line = low if mapper == 24 else (0, 2, 1, 3)[low]
            commands += ["w %X %02X" % (0x9000 + channel * 0x1000 + line, byte), "snd"]
            want.append(model.out())
        self.assertEqual(self.levels(nes2(PRG, CHR, mapper=mapper), commands), ("vrc6", want))
        return want

    def test_vrc6_pulse_duties(self):
        for duty in range(8):
            want = self.vrc6([(0, 0, 0, duty << 4 | 9), (0, 0, 1, 2), (0, 0, 2, 0x80), (3 * 16 * 2, 0, 0, 0)])
            wave = want[3:-1]
            self.assertEqual(wave.count(9), (duty + 1) * 3 * 2)
        # Mode: the volume all the time.
        self.assertEqual(set(self.vrc6([(0, 1, 0, 0x8B), (0, 1, 2, 0x80), (40, 1, 0, 0)])[2:-1]), {11})

    def test_vrc6_sawtooth(self):
        # The page's own example, a step in each cycle.
        want = self.vrc6([(0, 2, 0, 8), (0, 2, 2, 0x80), (28, 2, 0, 8)])
        self.assertEqual(want[1:15], [0, 0, 1, 1, 2, 2, 3, 3, 4, 4, 5, 5, 6, 6])
        # A rate over 42 wraps.
        self.assertGreater(max(self.vrc6([(0, 2, 0, 42), (0, 2, 2, 0x80), (28, 2, 0, 0)])), 30)
        self.vrc6([(0, 2, 0, 63), (0, 2, 2, 0x80), (56, 2, 0, 0)])

    def test_vrc6_off_begins_again(self):
        # Turned off and on in the middle of the wave, a pulse and the sawtooth begin it again.
        for channel in (0, 2):
            self.vrc6([(0, channel, 0, 0x2F), (0, channel, 1, 1), (0, channel, 2, 0x80), (17, channel, 2, 0),
                       (5, channel, 2, 0x80), (70, channel, 0, 0)])

    def test_vrc6_speed(self):
        # $9003 stops all three, or makes them 16 or 256 times faster; bit 2 goes before bit 1.
        for speed in (1, 2, 4, 6, 7):
            self.vrc6([(0, 0, 0, 0x3F), (0, 0, 1, 0x40), (0, 0, 2, 0x82), (0, 2, 0, 20), (0, 2, 1, 0x30),
                       (0, 2, 2, 0x81), (50, 0, 3, speed), (400, 0, 3, 0), (60, 0, 0, 0)])

    def test_vrc6_anything(self):
        for seed, mapper in ((1, 24), (2, 24), (3, 26), (4, 26)):
            pick = random.Random(seed)
            writes = []
            for _ in range(120):
                channel, low = pick.randrange(3), pick.randrange(3)
                byte = pick.randrange(256)
                if low == 2:
                    byte &= 0x80 if pick.randrange(4) else 0x81
                writes.append((pick.randrange(60), channel, low, byte))
            self.vrc6(writes, mapper)

    def test_vrc6_mirroring_register_is_not_sound(self):
        self.vrc6([(0, 2, 0, 30), (0, 2, 2, 0x80), (9, 2, 3, 0x20), (30, 2, 0, 0)])


class LoudnessTests(unittest.TestCase):
    """The RMS of a square wave in the WAV, against the same from a pulse channel of the console."""

    def rms(self, mapper, submapper, code):
        code = bytes([0x78, 0xD8]) + code
        prg = bytearray(b"\xEA" * 0x8000)
        prg[0x6000:0x6000 + len(code)] = code
        loop = 0xE000 + len(code)
        prg[0x6000 + len(code):0x6003 + len(code)] = bytes([0x4C, loop & 255, loop >> 8])
        prg[0x7FFA:0x8000] = bytes([0x00, 0xE0] * 3)
        with tempfile.TemporaryDirectory() as where:
            path = os.path.join(where, "tone.nes")
            with open(path, "wb") as out:
                out.write(nes2(bytes(prg), CHR, mapper=mapper, submapper=submapper))
            wav, error = audio_checks.render_wav(path, frames=40)
        self.assertIsNone(error)
        samples = wav[1]
        part = samples[len(samples) // 2:]
        mean = sum(part) / len(part)
        return math.sqrt(sum((x - mean) ** 2 for x in part) / len(part))

    @staticmethod
    def store(*pairs):
        return b"".join(bytes([0xA9, byte, 0x8D, address & 255, address >> 8]) for address, byte in pairs)

    def console(self):
        # Half duty at volume 15, 440 Hz.
        return self.rms(0, 0, self.store((0x4015, 1), (0x4000, 0xBF), (0x4001, 0), (0x4002, 0xFD), (0x4003, 0)))

    def decibels(self, mapper, submapper, pairs):
        return 20 * math.log10(self.rms(mapper, submapper, self.store(*pairs)) / self.console())

    def test_vrc6_is_as_loud_as_the_console(self):
        for mapper, low, high in ((24, 0x9001, 0x9002), (26, 0x9002, 0x9001)):
            got = self.decibels(mapper, 0, ((0x9000, 0x7F), (low, 0xFD), (high, 0x80)))
            self.assertAlmostEqual(got, 0, delta=0.1)

    def test_namco_163_by_submapper(self):
        # One channel, 32 samples, 16 of them 15 and 16 of them 0, 440 Hz.
        wave = [0xFF] * 8 + [0] * 8
        step = round(440 * 15 * 65536 * 32 / 1789773)
        tail = [step & 255, 0, step >> 8 & 255, 0, 0xE0 | step >> 16, 0, 0, 0x0F]
        pairs = [(0xE000, 0x00), (0xF800, 0x80)] + [(0x4800, b) for b in wave]
        pairs += [(0xF800, 0xF8)] + [(0x4800, b) for b in tail]
        for submapper, low, high in ((3, 11, 13), (4, 16, 17), (5, 18, 19.5)):
            got = self.decibels(19, submapper, pairs)
            self.assertTrue(low <= got <= high, (submapper, got))
        self.assertLess(self.rms(19, 2, self.store(*pairs)), 1)


if __name__ == "__main__":
    unittest.main()
