"""The sound chips in cartridges: what they put out, against models written from the wiki's pages,
and how loud `run --wav` makes them beside the console's own channels.

Sources: https://www.nesdev.org/wiki/Namco_163_audio, https://www.nesdev.org/wiki/VRC6_audio,
https://www.nesdev.org/wiki/Sunsoft_5B_audio, https://www.nesdev.org/wiki/MMC5_audio,
https://www.nesdev.org/wiki/APU_Pulse and https://www.nesdev.org/wiki/NSFe#mixe.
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


class Sunsoft5b:
    """Counters that go up on every sixteenth clock until they are at or over their period."""

    SHAPES = {0: "\\_", 4: "/_", 8: "\\\\", 9: "\\_", 10: "\\/", 11: "\\-", 12: "//", 13: "/-", 14: "/\\", 15: "/_"}

    def __init__(self):
        self.reg = [0] * 16
        self.cycle = self.noise_half = self.ramp = 0
        self.count = [0] * 5
        self.tone = [0, 0, 0]
        self.lfsr = 0x1FFFF

    def write(self, register, byte):
        self.reg[register] = byte
        if register == 13:
            self.ramp = self.count[4] = 0

    def due(self, which, period):
        self.count[which] += 1
        if self.count[which] >= period:
            self.count[which] = 0
            return True
        return False

    def clock(self):
        self.cycle += 1
        if self.cycle % 16:
            return
        for channel in range(3):
            if self.due(channel, self.reg[channel * 2] + (self.reg[channel * 2 + 1] & 15) * 256):
                self.tone[channel] ^= 1
        if self.due(3, self.reg[6] & 31):
            self.noise_half ^= 1
            if not self.noise_half:
                self.lfsr = (self.lfsr << 1 | (self.lfsr >> 16 ^ self.lfsr >> 13) & 1) & 0x1FFFF
        if self.due(4, self.reg[11] + self.reg[12] * 256):
            self.ramp += 1

    def envelope(self):
        shape = self.reg[13] & 15
        shape = shape if shape & 8 else shape & 4
        ramps, at = divmod(self.ramp, 32)
        drawn = self.SHAPES[shape]
        # A shape that goes on repeats what is drawn, another stays where it got to.
        part = drawn[ramps % 2] if shape in (8, 10, 12, 14) else drawn[min(ramps, 1)]
        return {"/": at, "\\": 31 - at, "_": 0, "-": 31}[part]

    def out(self):
        levels = []
        for channel in range(3):
            tone = self.tone[channel] or self.reg[7] >> channel & 1
            noise = self.lfsr >> 16 or self.reg[7] >> channel >> 3 & 1
            byte = self.reg[8 + channel]
            volume = self.envelope() if byte & 16 else (byte & 15) * 2 + 1 if byte & 15 else 0
            levels.append(volume if tone and noise else 0)
        return levels


class Mmc5:
    """The console's pulse channels without their sweep, clocked by a counter of 7,424 CPU cycles."""

    WAVES = ("01000000", "01100000", "01111000", "10011111")
    LENGTHS = (0x0A, 0xFE, 0x14, 0x02, 0x28, 0x04, 0x50, 0x06, 0xA0, 0x08, 0x3C, 0x0A, 0x0E, 0x0C, 0x1A, 0x0E,
               0x0C, 0x10, 0x18, 0x12, 0x30, 0x14, 0x60, 0x16, 0xC0, 0x18, 0x48, 0x1A, 0x10, 0x1C, 0x20, 0x1E)

    def __init__(self):
        self.cycle = 0
        self.enabled = 0
        self.pulses = [dict(control=0, period=0, timer=0, place=0, length=0, start=False, divider=0, decay=0)
                       for _ in range(2)]
        self.pcm = 0

    def write(self, addr, byte):
        if addr == 0x5015:
            self.enabled = byte & 3
            for i, p in enumerate(self.pulses):
                if not byte >> i & 1:
                    p["length"] = 0
        elif addr == 0x5011:
            self.pcm = byte or self.pcm
        elif addr < 0x5008:
            which, register = divmod(addr - 0x5000, 4)
            p = self.pulses[which]
            if register == 0:
                p["control"] = byte
            elif register == 2:
                p["period"] = p["period"] & 0x700 | byte
            elif register == 3:
                p["period"] = p["period"] & 0xFF | (byte & 7) << 8
                p["place"], p["start"] = 0, True
                if self.enabled >> which & 1:
                    p["length"] = self.LENGTHS[byte >> 3]

    def clock(self):
        self.cycle += 1
        if self.cycle % 2 == 0:
            for p in self.pulses:
                if p["timer"]:
                    p["timer"] -= 1
                else:
                    p["timer"] = p["period"]
                    p["place"] = (p["place"] + 1) % 8
        if self.cycle % 7424 == 0:
            for p in self.pulses:
                volume = p["control"] & 15
                if p["start"]:
                    p["start"], p["decay"], p["divider"] = False, 15, volume
                elif p["divider"]:
                    p["divider"] -= 1
                else:
                    p["divider"] = volume
                    p["decay"] = p["decay"] - 1 if p["decay"] else 15 if p["control"] & 32 else 0
                if p["length"] and not p["control"] & 32:
                    p["length"] -= 1

    def out(self):
        levels = []
        for p in self.pulses:
            high = p["length"] and self.WAVES[p["control"] >> 6][p["place"]] == "1"
            levels.append((p["control"] & 15 if p["control"] & 16 else p["decay"]) if high else 0)
        return levels + [self.pcm]


class ChipTests(BoardCase):
    def all_levels(self, image, commands):
        """The levels that the `snd`s among the commands print, three each, and the chip's name."""
        got = self.run_cmds(image, commands)
        self.assertEqual(len(set(got[::4])), 1, got[:8])
        numbers = [int(x) for i, x in enumerate(got) if i % 4]
        return got[0], [numbers[i:i + 3] for i in range(0, len(numbers), 3)]

    def levels(self, image, commands):
        """The same where only the first is used."""
        chip, got = self.all_levels(image, commands)
        self.assertEqual({(b, c) for _, b, c in got}, {(0, 0)})
        return chip, [a for a, _, _ in got]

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


    def sunsoft(self, writes):
        """`writes`: (sixteenths to wait first, register, byte)."""
        model, commands, want = Sunsoft5b(), [], []
        for wait, register, byte in writes:
            for _ in range(wait):
                for step in (15, 1):
                    for _ in range(step):
                        model.clock()
                    commands += ["clk %d" % step, "snd"]
                    want.append(model.out())
            model.write(register, byte)
            commands += ["w C000 %02X" % register, "w E000 %02X" % byte, "snd"]
            want.append(model.out())
        self.assertEqual(self.all_levels(nes2(PRG, CHR, mapper=69), commands), ("5b", want))
        return want

    def test_sunsoft_5b_tones(self):
        # Each channel's own period, the 12 bits of it, and that 0 is as 1.
        for channel in range(3):
            for low, high in ((0, 0), (1, 0), (5, 0), (0x03, 0xF1)):
                want = self.sunsoft([(0, 7, 0x38), (0, 8 + channel, 12), (0, channel * 2, low), (0, channel * 2 + 1, high),
                                     (600, 7, 0x3F)])
                self.assertEqual({x[channel] for x in want}, {0, 25})
        # Shorter than what the counter is at already: it turns at once.
        self.sunsoft([(0, 7, 0x3E), (0, 8, 15), (0, 0, 200), (100, 0, 50), (120, 0, 0)])

    def test_sunsoft_5b_noise(self):
        for period in (0, 1, 3, 0xE4):
            want = self.sunsoft([(0, 7, 0x07), (0, 8, 15), (0, 9, 1), (0, 6, period), (900, 7, 0)])
            self.assertEqual({x[0] for x in want[4:]}, {0, 31})

    def test_sunsoft_5b_mixer(self):
        # Tone and noise are both let through, one of them, or neither, which is a constant.
        for off in range(64):
            self.sunsoft([(0, 7, off), (0, 8, 9), (0, 9, 0), (0, 10, 14), (0, 0, 3), (0, 4, 7), (0, 6, 2), (60, 7, 0)])

    def test_sunsoft_5b_envelope(self):
        for shape in range(16):
            want = self.sunsoft([(0, 7, 0x3F), (0, 9, 0x10), (0, 11, 2), (0, 13, shape), (2 * 32 * 5, 13, shape), (9, 7, 0)])
            self.assertEqual({x[1] for x in want} >= set(range(32)), True)
        # A 16-bit period.
        self.sunsoft([(0, 7, 0x3F), (0, 9, 0x1F), (0, 11, 4), (0, 12, 1), (0, 13, 14), (900, 7, 0)])

    def test_sunsoft_5b_register_select(self):
        # $C000 with any of the upper four bits keeps $E000 from writing.
        image = nes2(PRG, CHR, mapper=69)
        writes = ["w C000 07", "w E000 3F", "w DFFF 08", "w FFFF 05", "snd", "w C000 18", "w E000 09", "snd"]
        self.assertEqual(self.all_levels(image, writes), ("5b", [[11, 0, 0], [11, 0, 0]]))

    def test_sunsoft_5b_anything(self):
        for seed in range(4):
            pick = random.Random(seed)
            self.sunsoft([(pick.randrange(20), pick.randrange(14), pick.choice((0, 1, 2, 5, 17, 60, 255, pick.randrange(256))))
                          for _ in range(150)])


    def mmc5(self, writes):
        """`writes`: (cycles to wait first, cycles between two looks, address, byte)."""
        model, commands, want = Mmc5(), [], []
        for wait, step, addr, byte in writes:
            for _ in range(wait // step):
                for _ in range(step):
                    model.clock()
                commands += ["clk %d" % step, "snd"]
                want.append(model.out())
            model.write(addr, byte)
            commands += ["w %04X %02X" % (addr, byte), "snd"]
            want.append(model.out())
        self.assertEqual(self.all_levels(nes2(PRG, CHR, mapper=5), commands), ("mmc5", want))
        return want

    def test_mmc5_pulses(self):
        for duty in range(4):
            want = self.mmc5([(0, 1, 0x5015, 3), (0, 1, 0x5000, duty << 6 | 0x3B), (0, 1, 0x5002, 3), (0, 1, 0x5003, 0),
                              (0, 1, 0x5004, duty << 6 | 0x36), (0, 1, 0x5006, 0), (0, 1, 0x5007, 1),
                              (2 * 4 * 8 * 3, 1, 0x5003, 0), (40, 1, 0x5015, 0)])
            self.assertEqual({x[0] for x in want}, {0, 11})

    def test_mmc5_has_no_sweep_and_plays_short_periods(self):
        # $5001 is nothing, and a period under 8 is heard.
        want = self.mmc5([(0, 1, 0x5015, 1), (0, 1, 0x5001, 0xFF), (0, 1, 0x5000, 0xBF), (0, 1, 0x5002, 1), (0, 1, 0x5003, 0),
                          (60000, 97, 0x5015, 0)])
        self.assertEqual(max(x[0] for x in want), 15)

    def test_mmc5_envelope_and_length(self):
        # A wave that is mostly high, looked at in every eighth of a frame.
        for control, load in ((0xC2, 0x18), (0xE1, 0x18), (0xC0, 0x08), (0xD9, 0x18), (0xF9, 0x18)):
            self.mmc5([(0, 1, 0x5015, 1), (0, 1, 0x5000, control), (0, 1, 0x5002, 0), (0, 1, 0x5003, load),
                       (7424 * 40, 928, 0x5000, control), (7424, 1024, 0x5015, 0)])

    def test_mmc5_lengths(self):
        # $5015 says how long each of the 32 lasts: 7,424 cycles to a step, twice the console's rate.
        image = nes2(PRG, CHR, mapper=5)
        for number, length in enumerate(Mmc5.LENGTHS):
            commands = ["w 5015 02", "w 5004 1F", "w 5007 %02X" % (number << 3), "r 5015"]
            commands += ["clk 7424"] * (length - 1) + ["clk 7423", "r 5015", "clk 1", "r 5015"]
            self.assertEqual(self.run_cmds(image, commands), ["02", "02", "00"], number)
        # Bit 5 of $5004 halts it; a channel that $5015 has off isn't loaded, and loses what it has.
        self.assertEqual(self.run_cmds(image, ["w 5015 02", "w 5004 3F", "w 5007 18", "clk 100000", "r 5015"]), ["02"])
        self.assertEqual(self.run_cmds(image, ["w 5007 18", "r 5015", "w 5015 03", "r 5015", "w 5003 18", "w 5007 18",
                                               "r 5015", "w 5015 01", "r 5015"]), ["00", "00", "03", "01"])

    def test_mmc5_converter(self):
        image = nes2(PRG, CHR, mapper=5)
        # Write mode. A 0 leaves the converter as it is and asks for an interrupt, if bit 7 allows it.
        self.assertEqual(self.run_cmds(image, ["w 5011 C8", "snd", "w 5011 00", "snd", "irq", "w 5010 80", "irq", "w 5011 01",
                                               "irq", "w 5011 00", "irq", "r 5010", "irq", "r 5010"]),
                         ["mmc5", "0", "0", "200", "mmc5", "0", "0", "200", "0", "1", "0", "1", "81", "0", "01"])
        # Without the permission $5010 doesn't say so either, and still forgets it.
        self.assertEqual(self.run_cmds(image, ["w 5011 00", "r 5010", "w 5010 80", "irq"]), ["01", "0"])

    def test_mmc5_converter_reads(self):
        # Read mode: bytes from $8000-$BFFF go to the converter, and writes to $5011 don't.
        prg = bytearray(b"\x77" * 0x8000)
        prg[0x6010], prg[0x6011] = 0x99, 0x00
        image = nes2(bytes(prg), CHR, mapper=5)
        begin = ["w 5117 83", "w 5114 83", "w 5115 83", "w 5116 83", "w 5100 03"]
        def look(*commands):
            return self.run_cmds(image, begin + list(commands))
        self.assertEqual(look("w 5010 81", "r 8010", "snd", "r C000", "w 5011 05", "snd"),
                         ["99", "mmc5", "0", "0", "153", "77", "mmc5", "0", "0", "153"])
        self.assertEqual(look("w 5010 81", "r A010", "r A011", "snd", "irq", "r 5010", "irq"),
                         ["99", "00", "mmc5", "0", "0", "153", "1", "81", "0"])
        self.assertEqual(look("w 5010 80", "r A010", "r A011", "snd", "irq"), ["99", "00", "mmc5", "0", "0", "0", "0"])

    def test_mmc5_reset(self):
        # The chip can tell that M2 stopped: $5010 is cleared, with the interrupt.
        got = self.run_cmds(nes2(PRG, CHR, mapper=5), ["w 5010 80", "w 5011 00", "irq", "rst 0", "irq", "w 5010 80", "irq"])
        self.assertEqual(got, ["1", "0", "0"])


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

    def test_sunsoft_5b(self):
        # Volume 12 is 1.3 dB quieter than the console's pulse, and volume 13 is 3 dB louder than that.
        for volume, want in ((12, -1.3), (13, 1.7)):
            pairs = []
            for register, byte in ((7, 0x3E), (8, volume), (0, 127), (1, 0)):
                pairs += [(0xC000, register), (0xE000, byte)]
            self.assertAlmostEqual(self.decibels(69, 0, pairs), want, delta=0.1)

    def test_mmc5_is_as_loud_as_the_console(self):
        pairs = ((0x5015, 1), (0x5000, 0xBF), (0x5002, 0xFD), (0x5003, 0))
        self.assertAlmostEqual(self.decibels(5, 0, pairs), 0, delta=0.1)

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
