"""Tests of sound from outside nes-test-roms, judged by what their authors say must be heard.

The programs are Brad Smith's nes-audio-tests (https://github.com/bbbradsmith/nes-audio-tests) and
one from the forum. `tests/expected/suites_audio.txt` has a line for each, in the form that
`tests/test_suites.py` explains. His programs are lists of commands for a small player: a buzz
marks the start, and then every tone lasts a number of DELAYs of 29,780 CPU cycles each. The times
below are in those units, counted from the first command after the DELAY 60 that follows the buzz.
"""
import math
import os
import unittest

import audio_checks
from audio_checks import NTSC_CPU_HZ, SAMPLE_RATE
from test_suites import SuiteMatrix, load_expected

EXPECTED_PATH = os.path.join(os.path.dirname(audio_checks.EXPECTED_PATH), "suites_audio.txt")
UNIT = 29_780 * SAMPLE_RATE / NTSC_CPU_HZ
SILENT = 40  # peak to peak, of 65,535
A440 = NTSC_CPU_HZ / 4_064


def span(samples):
    return max(samples) - min(samples)


def level(samples):
    """The loudness in dB, of what is left without the constant part."""
    mean = sum(samples) / len(samples)
    return 10 * math.log10(max(1e-9, sum((s - mean) ** 2 for s in samples) / len(samples)))


def brightness(samples):
    """How strong the high overtones are, in dB: the change over 12 samples against the whole."""
    return level([b - a for a, b in zip(samples, samples[12:])]) - level(samples)


def rises(samples):
    """Where the wave goes up through its middle, after it was in its lowest quarter."""
    low, high = min(samples), max(samples)
    found, down = [], False
    for n, s in enumerate(samples):
        if s < low + (high - low) / 4:
            down = True
        elif down and s > (low + high) / 2:
            found.append(n)
            down = False
    return found


def pitch(samples):
    at = rises(samples)
    return (len(at) - 1) * SAMPLE_RATE / (at[-1] - at[0]) if len(at) > 2 and span(samples) >= SILENT else 0.0


def repeats(samples, hz):
    """Whether the wave comes back after one period of `hz`, and not after half of it."""
    def change(lag):
        return sum(abs(samples[n + lag] - samples[n]) for n in range(len(samples) - lag)) / (len(samples) - lag)
    whole, half = change(round(SAMPLE_RATE / hz)), change(round(SAMPLE_RATE / hz / 2))
    return whole < half / 10 and half > span(samples) / 50


class Take:
    """The sound of a program, from the first command after the buzz and its DELAY 60."""

    def __init__(self, samples, swap=True):
        self.samples = samples
        step = 100
        busy = [span(samples[n:n + step]) >= SILENT for n in range(0, len(samples) - step, step)]
        quiet = int(55 * UNIT / step)
        # Not the first quiet stretch in programs that wait for the cartridge to be swapped (`swap`):
        # that one lasts 256 units and has another buzz after it.
        n = busy.index(True)
        while True:
            end = busy.index(False, n)
            while any(busy[end:end + quiet]):
                end = busy.index(False, busy.index(True, end))
            if not swap or any(busy[end:end + int(200 * UNIT / step)]):
                break
            n = busy.index(True, end)
        self.zero = end * step + 60 * UNIT

    def cut(self, start, end):
        return self.samples[round(self.zero + start * UNIT):round(self.zero + end * UNIT)]


def record(path, frames):
    done, error = audio_checks.render_wav(path, frames, wall_timeout=900)
    if error:
        raise RuntimeError(error)
    return done[1]


def near(name, got, want, ratio=0.002):
    return [] if abs(got - want) <= ratio * want else ["%s %.2f Hz, want %.2f" % (name, got, want)]


# --- How loud the chips are beside the console ---

# The tone of the chip (or of the triangle) over that of the console's pulse in dB: the least and the
# most that people measured on consoles, https://forums.nesdev.org/viewtopic.php?t=17741.
MEASURED = {
    "db_apu": (-0.43, 0.3), "db_vrc6a": (-1.11, 0.2), "db_vrc6b": (-1.11, 0.2), "db_mmc5": (0.05, 1.0),
    "db_vrc7": (10.88, 11.3), "db_5b": (-1.3, -1.3), "db_n163": (11.2, 19.5),
}


def loudness_problems(take, name):
    """Each tone lasts 120 units and has 60 of silence after it. James-F's result in the same thread is
    that measurements of one chip agree within 0.5 to 1 dB."""
    first, second = take.cut(5, 115), take.cut(185, 295)
    problems = near("pulse", pitch(first), A440) + near("chip", pitch(second), A440)
    low, high = MEASURED[name]
    got = level(second) - level(first)
    if not low - 0.5 <= got <= high + 0.5:
        problems.append("%.2f dB, measured %.2f to %.2f" % (got, low, high))
    if max(span(take.cut(122, 178)), span(take.cut(302, 358))) >= SILENT:
        problems.append("the pauses are not silent")
    return problems


# --- The triangle's linear counter ---

# tri_silence.s, line by line: t is a tone, s silence, h a tone that the linear counter ends after 31
# frames, and u the tone of 55.9 kHz that nobody hears.
TRIANGLE_LINES = (
    "t60 s60", "t60 s60", "t60 s60", "t60 s60", "t69 s60", "t60 s60", "t60 s60 s60 t60 s60", "t60 u60 t60 s60",
    "t60 s60 t60 s60", "h120 h120", "h120 h120 s60 t60 s60 h120 h120",
)


def triangle_problems(take):
    problems, at = [], 0
    for number, line in enumerate(TRIANGLE_LINES, 1):
        for part in line.split():
            kind, length = part[0], int(part[1:])
            sounding = {"t": length, "h": 31}.get(kind, 0)
            where = "line %d at %d" % (number, at)
            if sounding and abs(pitch(take.cut(at + 1, at + sounding - 1)) - A440) > 1:
                problems.append(where + ": no tone")
            if kind != "u" and sounding < length and span(take.cut(at + sounding + 1, at + length - 0.5)) >= SILENT:
                problems.append(where + ": not silent")
            at += length
    return problems


# --- Namco 163: waves of more than 64 samples ---

LONG_WAVES = (16, 32, 48, 64, 96, 128, 192, 224, 240, 248, 252, 256)


def long_wave_problems(take):
    """test_n163_longwave.s: the same step of the phase for each, so that 16 samples give 440 Hz and L
    samples 440 * 16 / L. The last three take the channel's own registers for samples, too."""
    problems = near("pulse", pitch(take.cut(5, 115)), A440)
    for n, length in enumerate(LONG_WAVES):
        if not repeats(take.cut(180 + 60 * n + 3, 180 + 60 * n + 57), 440.0 * 16 / length):
            problems.append("%d samples: not %.1f Hz" % (length, 440.0 * 16 / length))
    return problems


# --- Sunsoft 5B ---

def envelope_problems(take):
    """envelope_5b.s: tones and envelopes against a pulse of the console with the same number of cycles."""
    problems, at = [], 60
    for kind, cycles in (("tone", 800), ("tone", 832), ("tone", 864), ("saw", 2_048), ("saw", 2_560), ("saw", 3_072)):
        problems += near("%s of %d cycles" % (kind, cycles), pitch(take.cut(at + 3, at + 117)), NTSC_CPU_HZ / cycles)
        if span(take.cut(at + 242, at + 298)) >= SILENT:
            problems.append("sound after the %s of %d cycles" % (kind, cycles))
        at += 300
    # A triangle is 64 steps of 16 cycles times the period, and period 0 counts as 1.
    for period in (0, 1, 2):
        hz = NTSC_CPU_HZ / (1_024 * max(1, period))
        problems += near("triangle %d" % period, pitch(take.cut(at + 3, at + 117)), hz)
        at += 180
    # Ten ramps down, 50 steps a second, each begun again from the top by the write to $0D.
    step = 1_789_772 // 800 * 16 / 29_780
    ramps = []
    for n in range(10):
        ramps.append([sorted(take.cut(at + 60 * n + k * step + 0.4, at + 60 * n + (k + 1) * step - 0.4))[200]
                      for k in range(48)])
    top = max(max(ramp) for ramp in ramps)
    for n, ramp in enumerate(ramps):
        floor = min(ramp)
        if ramp[0] < top - SILENT or any(b > a + 2 for a, b in zip(ramp, ramp[1:])) or ramp[31] > floor + 2:
            problems.append("ramp %d does not run once from the top" % (n + 1))
    return problems


def bursts_problems(take, name, at, hz, count=5):
    """Bursts of 30 units with 30 of silence between, whose wave has gone on meanwhile."""
    problems, places = [], []
    for n in range(count):
        start = at + 60 * n
        wave = take.cut(start + 1, start + 29)
        problems += near("%s %d" % (name, n + 1), pitch(wave), hz, 0.01)
        if span(take.cut(start + 31, start + 59)) >= SILENT:
            problems.append("%s %d does not stop" % (name, n + 1))
        # The place of the edges in the period, over the whole recording.
        begin = round(take.zero + (start + 1) * UNIT)
        places.append(sum((begin + n) * hz / SAMPLE_RATE % 1 for n in rises(wave)[1:2]))
    off = [abs((p - places[0] + 0.5) % 1 - 0.5) for p in places]
    if max(off) > 0.03:
        problems.append("%s stops while it is not heard" % name)
    return problems


def phase_problems(take):
    """phase_5b.s, its parts 3 to 5; the other two only show that a phase is left to chance."""
    hz = NTSC_CPU_HZ / 16_384
    problems = bursts_problems(take, "tone by volume", 840, hz)
    problems += bursts_problems(take, "tone by its bit", 1_140, hz)
    problems += bursts_problems(take, "envelope", 1_440, hz)
    for n in range(4):
        noise, pause = take.cut(1_742 + 210 * n, 1_918 + 210 * n), take.cut(1_921 + 210 * n, 1_949 + 210 * n)
        if span(noise) < SILENT or span(pause) >= SILENT:
            problems.append("noise %d" % (n + 1))
    spans = {}
    for n, volume in enumerate((2, 1, 0, 3)):
        for k, period in enumerate((250, 200, 150)):
            tone = take.cut(2_641 + 120 * n + 40 * k, 2_679 + 120 * n + 40 * k)
            spans[volume] = span(tone)
            if volume:
                problems += near("volume %d" % volume, pitch(tone), NTSC_CPU_HZ / (32 * period), 0.01)
    if spans[0] >= SILENT:
        problems.append("volume 0 is heard")
    return problems + phase_volume_problems(take, spans)


def phase_volume_problems(take, spans):
    """Part 5: volumes beside the steps of the envelope, which are half as large as those of the volume
    (https://www.nesdev.org/wiki/Sunsoft_5B_audio: volume V is as loud as step 2V + 1)."""
    problems, at = [], 3_180
    step = 53_267 * 16 / 29_780
    if span(take.cut(at + 1, at + 59)) >= SILENT or span(take.cut(at + 62, at + 60 + step - 2)) >= SILENT:
        problems.append("volume 0 or step 0 is heard")
    loud = {}
    for name, start, end in (("volume 1", 360, 390), ("volume 2", 390, 420), ("volume 15", 480, 540),
                             ("volume 14", 870, 900), ("volume 13", 900, 930)):
        loud[name] = span(take.cut(at + start + 2, at + end - 2))
    for name, begin, number in (("step 3", 60, 3), ("step 31", 540, 0), ("step 29", 540, 2)):
        loud[name] = span(take.cut(at + begin + number * step + 2, at + begin + min(120, (number + 1) * step) - 2))
    pairs = [("volume 1", "step 3", 0), ("volume 2", "volume 1", 3), ("volume 15", "step 31", 0),
             ("volume 14", "step 29", 0), ("volume 15", "volume 14", 3), ("volume 14", "volume 13", 3)]
    for one, other, want in pairs:
        got = 20 * math.log10(max(1, loud[one]) / max(1, loud[other]))
        if abs(got - want) > 0.8:
            problems.append("%s is %.1f dB over %s, want %d" % (one, got, other, want))
    if not 0.65 < spans[2] / max(1, spans[3]) < 0.76:
        problems.append("volumes 2 and 3 are not 3 dB apart")
    return problems


# --- Konami VRC7 ---

def clip_problems(take):
    """One to six channels with the same sine, 20 units each with 10 of silence after it. The amplifier
    cuts the sum off at slightly less than twice the loudest channel."""
    one, two, six = (span(take.cut(30 * n + 3, 30 * n + 18)) for n in (0, 1, 5))
    if two < 2 * one * 0.995 and six < 2 * one:
        return []
    return ["two channels %.2f and six %.2f times as high as one, want less than 2" % (two / one, six / one)]


def test_register_problems(take):
    """test_vrc7.s, with instrument 10, whose tremolo moves the level by up to 4.9 dB. After a tone of
    three seconds come eight more, each with one bit of $0F set in its middle second."""
    def loud(start, end):
        return level(take.cut(start, end))
    problems = []
    for bit in range(8):
        at = 240 + 240 * bit
        before, first, last, after = (loud(at + a, at + a + 2) for a in (57, 61, 117, 122))
        plain = loud(117, 119)
        if bit == 0 and (abs(last - first) > 0.5 or last < plain + 5 or after > loud(122, 124) + 5.5):
            problems.append("bit 0: not at full volume, or the envelope waits")
        if bit == 2 and (span(take.cut(at + 62, at + 118)) >= SILENT or span(take.cut(at + 122, at + 140)) < SILENT):
            problems.append("bit 2: not silent only while it is set")
        if bit == 3 and abs(last - first) > 1.5:
            problems.append("bit 3: the envelope goes on, %.1f dB in the second in which it must wait" % (last - first))
        if bit > 3 and (abs(first - before) > 2.5 or abs(last - plain) > 5.5):
            problems.append("bit %d has an effect" % bit)
    # Bit 1 takes the tremolo back to its beginning: tones begun after that are all alike. The tremolo
    # is that of the modulator, so it is heard in how bright the tone is.
    curves = [[brightness(take.cut(at + k, at + k + 4)) for k in range(2, 54, 4)] for at in range(2_160, 2_880, 120)]
    def apart(group):
        return max(max(values) - min(values) for values in zip(*group))
    if apart(curves[:3]) > 0.5 or apart(curves[3:]) < 1:
        problems.append("bit 1: tones differ by %.1f dB with it, %.1f without" % (apart(curves[:3]), apart(curves[3:])))
    return problems


# --- The console's own pulses ---

def dac_problems(samples):
    """The first 17 of dac_square.s's 256 pairs of volumes, 150 units each. Its author measured his
    console against the formula of https://www.nesdev.org/wiki/APU_Mixer and kept to it
    (https://forums.nesdev.org/viewtopic.php?t=24288); its rounding is a unit or two here."""
    take, problems = Take(samples, swap=False), []
    full = audio_checks.mix_pcm(15, 0, 0, 0, 0)
    got = [span(take.cut(150 * n + 5, 150 * n + 115)) for n in range(18)]
    for n in range(1, 18):
        want = audio_checks.mix_pcm(n & 15, n >> 4, 0, 0, 0) / full
        if abs(got[n] / got[15] - want) > 0.004:
            problems.append("volumes %d and %d: %.3f, want %.3f" % (n & 15, n >> 4, got[n] / got[15], want))
    return problems


def click_problems(samples):
    """https://forums.nesdev.org/viewtopic.php?t=15346: a click and then silence; a tone is wrong. The
    pulses are both on, at full volume and half a period apart."""
    return ["a tone of %d" % span(samples[4_800:])] if span(samples[4_800:]) >= SILENT else []


CHECKS = {"nes-audio-tests/build/%s.nes" % name:
          (lambda path, name=name: loudness_problems(Take(record(path, 700)), name)) for name in MEASURED}
CHECKS.update({
    "nes-audio-tests/build/tri_silence.nes": lambda path: triangle_problems(Take(record(path, 2_500))),
    "nes-audio-tests/build/test_n163_longwave.nes": lambda path: long_wave_problems(Take(record(path, 1_250))),
    "nes-audio-tests/build/envelope_5b.nes": lambda path: envelope_problems(Take(record(path, 3_600))),
    "nes-audio-tests/build/phase_5b.nes": lambda path: phase_problems(Take(record(path, 4_500))),
    "nes-audio-tests/build/clip_vrc7.nes": lambda path: clip_problems(Take(record(path, 620))),
    "nes-audio-tests/build/test_vrc7.nes": lambda path: test_register_problems(Take(record(path, 3_250))),
    "nes-audio-tests/build/dac_square.nes": lambda path: dac_problems(record(path, 2_800)),
    "nesdev-forum/apu_phase_reset/apu_phase_reset.nes": lambda path: click_problems(record(path, 120)),
})


class Matrix(SuiteMatrix, unittest.TestCase):
    expected, checks = EXPECTED_PATH, CHECKS


class Forms(unittest.TestCase):
    """The judges themselves, with made-up sound."""

    @staticmethod
    def square(hz, units, height=10_000):
        return [height if n * hz / SAMPLE_RATE % 1 < 0.5 else 0 for n in range(round(units * UNIT))]

    def recording(self, hz, height):
        """The form of db_mmc5: two buzzes, then the console's pulse and the chip's."""
        square, silence = self.square, [0] * round(60 * UNIT)
        return (square(100, 100) + [0] * round(256 * UNIT) + square(100, 50) + silence + square(A440, 120) + silence
                + square(hz, 120, height) + silence + square(100, 50))

    def test_loudness_and_pitch(self):
        self.assertEqual(loudness_problems(Take(self.recording(A440, 10_000)), "db_mmc5"), [])
        self.assertIn("-6.02 dB", loudness_problems(Take(self.recording(A440, 5_000)), "db_mmc5")[0])
        self.assertIn("chip 450.00 Hz", loudness_problems(Take(self.recording(450, 10_000)), "db_mmc5")[0])

    def test_period(self):
        self.assertTrue(repeats(self.square(110, 50), 110))
        self.assertFalse(repeats(self.square(110, 50), 100))
        self.assertFalse(repeats(self.square(220, 50), 110))

    def test_click(self):
        self.assertEqual(click_problems(self.square(100, 2) + [0] * SAMPLE_RATE), [])
        self.assertEqual(click_problems(self.square(100, 60)), ["a tone of 10000"])


if __name__ == "__main__":
    unittest.main()
