"""The 2C02's composite signal and its decoding, in floating point from the wiki's text.

https://www.nesdev.org/wiki/NTSC_video: the levels, the twelve phases, the emphasis bits and the
matrix. It shares nothing with src/ntsc.rt, which the tests compare with it.
"""
import math

LOW = (0.228, 0.312, 0.552, 0.880)
HIGH = (0.616, 0.840, 1.100, 1.100)
LOW_DIM = (0.192, 0.256, 0.448, 0.712)
HIGH_DIM = (0.500, 0.676, 0.896, 0.896)


def level(color, emphasis, phase):
    """The signal, 0 at $0F and 1 at $20, for one sample."""
    hue, row = color & 15, color >> 4
    if hue > 13:
        row = 1
    wave = lambda n: (n + phase) % 12 < 6
    dim = hue < 14 and any(emphasis >> bit & 1 and wave(n) for bit, n in enumerate((12, 4, 8)))
    up = hue == 0 or (hue < 13 and wave(hue))
    volts = ((HIGH_DIM if up else LOW_DIM) if dim else (HIGH if up else LOW))[row]
    return (volts - 0.312) / (1.100 - 0.312)


def decoded(samples):
    """RGB of twelve (phase, level) pairs: burst on -U, V a quarter of a cycle after U."""
    y = sum(v for _, v in samples) / 12
    u = sum(v * math.sin(math.pi * (p + 2.5) / 6) for p, v in samples) / 6
    v = sum(v * math.cos(math.pi * (p + 2.5) / 6) for p, v in samples) / 6
    rgb = (y + 1.139883 * v, y - 0.394642 * u - 0.580622 * v, y + 2.032062 * u)
    return [255 * min(1.0, max(0.0, c)) for c in rgb]


def flat(color, emphasis):
    """RGB of a wide patch of one colour, which no phase changes."""
    return decoded([(p, level(color, emphasis, p)) for p in range(12)])
