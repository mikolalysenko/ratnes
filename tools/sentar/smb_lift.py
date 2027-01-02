"""Bridge to the existing machine-L interpreter, checked against full Ratnes RAM.

This optimization is only for the SMB cartridge in lifts/smb.json. The C model
does not render anything or model the APU. A fast step is one completed NMI,
which is NOT necessarily one displayed frame.
"""
from __future__ import annotations

import ctypes as ct
from hashlib import sha256
from pathlib import Path
import subprocess
import sys

from .capture import digest
from .game_lift import profile

RAM = 2048
SIZES = b"""
#include "lift.h"
_Static_assert(offsetof(LiftState, ram) == 0 && LIFT_RAM_SIZE == 2048, "RAM layout");
int state_size(void) { return sizeof(LiftState); }
int rom_size(void) { return sizeof(LiftRom); }
"""


def check_rom(rom):
    if digest(rom) != profile("smb")["rom_sha256"]:
        raise ValueError("SMB recovery requires the exact ROM in tools/sentar/lifts/smb.json")


def library(folder):
    """Use the release's shared library or build a temporary one in a checkout."""
    suffix = {"win32": ".dll", "darwin": ".dylib"}.get(sys.platform, ".so")
    tools = Path(__file__).resolve().parents[1]
    bundled = tools.parent / ("sentar-lift" + suffix)
    if tools.parent.name == "app" and bundled.is_file():
        return bundled
    root = tools / "lift" / "exact"
    so = Path(folder, "sentar-lift" + suffix).resolve()
    subprocess.run(["cc", "-std=gnu11", "-O3", "-shared", "-fPIC", "-I", str(root),
                    "-o", str(so), str(root / "lift.c"), "-x", "c", "-"], input=SIZES, check=True)
    return so


class Lift:
    def __init__(self, rom, folder):
        check_rom(rom)
        lib = self.lib = ct.CDLL(str(library(folder)))
        self.rom = ct.create_string_buffer(lib.rom_size())
        self.state = ct.create_string_buffer(lib.state_size())
        error = ct.create_string_buffer(1024)
        data = Path(rom).read_bytes()
        if lib.lift_load_rom_mem(data, ct.c_size_t(len(data)), self.rom, error, ct.c_size_t(len(error))):
            raise ValueError(error.value.decode("utf-8", "replace"))
        if lib.lift_init(self.rom, None, self.state, None):
            raise ValueError("SMB lift failed to reach its reset boundary")
        self.reset = self.state.raw

    def step(self, previous, pad):
        self.state.raw = previous
        rc = self.lib.lift_step_fast(self.rom, self.state, pad & 255, pad >> 8)
        if rc:
            raise ValueError(f"SMB lift stopped with error {rc}")
        return self.state.raw

    def advance(self, previous, pads):
        """Keep intermediate states in the lift during long phase probes."""
        self.state.raw = previous
        step = self.lib.lift_step_fast
        rom, state = self.rom, self.state
        for pad in pads:
            rc = step(rom, state, pad & 255, pad >> 8)
            if rc:
                raise ValueError(f"SMB lift stopped with error {rc}")
        return state.raw


def calibrate(lift, pads, ram):
    """Infer lag rows by exact equality with all 2 KiB after each completed step.

    Some frames land inside a long NMI. Defer comparison up to eight frames,
    without consuming another pad. Never anchor on a partial handler.
    """
    state = lift.reset
    at = next((i for i in range(min(len(ram), 16)) if ram[i] == state[:RAM]), None)
    if at is None:
        raise ValueError("no exact power-on RAM match with the SMB lift")
    first = at
    lag = []
    while at + 1 < len(ram):
        state = lift.step(state, pads[at + 1])
        end = min(len(ram), at + 10)
        match = next((i for i in range(at + 1, end) if ram[i] == state[:RAM]), None)
        if match is None:
            if end == len(ram):
                break
            raise ValueError(f"SMB lift and reference RAM diverge after row {at}")
        lag.extend(range(at + 1, match))
        at = match
    return dict(first=first, through=at, lag=lag, checked=at - first + 1 - len(lag))


def anchors(lift, clock, pads, wanted):
    """Recreate full lifted states at the requested *reference* rows."""
    result = {}
    lag = set(clock["lag"])
    if any(i in lag or not clock["first"] <= i <= clock["through"] for i in wanted):
        raise ValueError("unverified SMB search anchor")
    state = lift.reset
    for i in range(clock["first"], max(wanted) + 1):
        if i > clock["first"] and i - 1 not in lag:
            state = lift.step(state, pads[i])
        if i in wanted:
            if sha256(state[:RAM]).hexdigest() != wanted[i]:
                raise ValueError(f"SMB search state changed at reference row {i}")
            result[i] = state
    return result
