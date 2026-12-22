"""What the tools need to know about each region's clocks.

The numbers are the ones in `crates/nes/src/clock.rt` and
`crates/ppu/src/timing.rt`, which give their sources. A replay's own times never
come from here: `ratnes` prints them, and `emulator.py` checks that they agree
with `HZ`. These serve to turn a tolerance in frames into seconds, to say how
many frames fit in a second, and to list the power-on phases.
"""
from fractions import Fraction

REGIONS = ("ntsc", "pal", "dendy")

# Master clocks per second.
HZ = {
    "ntsc": Fraction(236_250_000, 11),
    "pal": Fraction(212_813_700, 8),
    "dendy": Fraction(212_813_700, 8),
}
# Master clocks per CPU cycle and per PPU dot.
CPU_DIV = {"ntsc": 12, "pal": 16, "dendy": 15}
PPU_DIV = {"ntsc": 4, "pal": 5, "dendy": 5}
DOTS = 341
LINES = {"ntsc": 262, "pal": 312, "dendy": 312}
VBLANK_LINE = {"ntsc": 241, "pal": 241, "dendy": 291}


def frame_master(region):
    """Master clocks in a whole frame. An NTSC frame may be one dot shorter."""
    return DOTS * LINES[region] * PPU_DIV[region]


def frame_seconds(region):
    return frame_master(region) / HZ[region]


def frames_per_second(region):
    """How many whole frames fit in one second: 60, or 50 on PAL and Dendy."""
    return int(HZ[region] / frame_master(region))


def alignments(region):
    """The values of `power-on.alignment` that differ (docs/nondeterminism.md)."""
    return range(PPU_DIV[region])


def dot_offsets(region):
    """The values of `power-on.dot-offset` that differ: the dots of a CPU cycle, rounded up."""
    return range(-(-CPU_DIV[region] // PPU_DIV[region]))


def guessed_frame_start(region, frame):
    """About which CPU cycle a frame begins on, for a movie that is not being replayed."""
    if frame == 0:
        return 0
    first = (VBLANK_LINE[region] * DOTS + 1) * PPU_DIV[region]
    return (first + (frame - 1) * frame_master(region)) // CPU_DIV[region]
