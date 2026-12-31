"""The five test ROMs by name: `cpu` (build.py), `ppu`, `oam` and `bus` (ppu.py), and `chr` (chars.py)."""
import build
import chars
import ppu

NAMES = ("cpu", "ppu", "oam", "bus", "chr")
FRAMES = {"cpu": 9000, "ppu": 30000, "oam": 20000, "bus": 24000, "chr": 600}      # more than each of them takes


def places(which):
    """The places of the clocks in which the ROM has to be run: `None`, as the machine wakes up, if they make no difference to it."""
    return (None,) if which in ("cpu", "chr") else tuple(range(4))


def cases(which):
    return {"cpu": build.all_cases, "chr": chars.cases}.get(which, lambda: ppu.all_cases(which))()


def expected(which):
    """{key: (checksum, cycles, bytes)}, the bytes for each of the places in turn."""
    return {"cpu": build.read_expected, "chr": chars.expected}.get(which, lambda: ppu.read_expected(which))()


def rom(which, some=None, look=True):
    """The ROM with the cases in `some`, or all; without `look` it has no expected values and only says which tests there are."""
    kind = {"cpu": build.Rom, "chr": chars.Rom}.get(which, ppu.Rom)
    return kind(some or cases(which), build.look_up(expected(which)) if look else None)


def order(which):
    """The tests as the ROM runs them, which is also the order of its results. It hangs on how much room each test takes with its
    expected values, so it must be asked of the ROM that has them."""
    return [c for bank, _ in rom(which).banks() for c in bank]
