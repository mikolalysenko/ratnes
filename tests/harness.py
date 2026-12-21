"""Shared helpers for the test suite: where the executable is, and how to
make small ROM images without any file from outside this repository."""
import os
import subprocess

RATNES = os.environ.get("RATNES", "build/ratnes-dev")
CPUCHECK = os.environ.get("CPUCHECK", "build/cpucheck")
CARTCHECK = os.environ.get("CARTCHECK", "build/cartcheck")
PPUCHECK = os.environ.get("PPUCHECK", "build/ppucheck")
APUCHECK = os.environ.get("APUCHECK", "build/apucheck")
STATECHECK = os.environ.get("STATECHECK", "build/statecheck")
# Where tools/fetch-test-roms.sh put the test ROMs, if it has run.
ROMS = os.environ.get("RATNES_ROMS", "roms")
# Set where a missing test ROM must fail the run instead of skipping a test.
REQUIRE_ROMS = bool(os.environ.get("RATNES_REQUIRE_ROMS"))


# 1,022 CPU cycles: LDX #203; DEX; BNE -3; NOP; NOP; NOP. Reset leaves the DMC's
# timer 1,023 cycles from its first tick (crates/apu/src/dmc.rt), so a program that
# opens with this has that tick on its second cycle, whatever it does next.
DMC_PHASE_DELAY = bytes([0xA2, 203, 0xCA, 0xD0, 0xFD, 0xEA, 0xEA, 0xEA])


def need(case, *parts):
    """The path of a fetched test file under ROMS. Skips the test if it is
    absent, or fails it where REQUIRE_ROMS is set."""
    path = os.path.join(ROMS, *parts)
    if not os.path.exists(path):
        if REQUIRE_ROMS:
            case.fail("missing test file: " + path)
        case.skipTest("no " + path + " (run tools/fetch-test-roms.sh)")
    return path


def need_c(*headers):
    """Skips a test class whose C tool cannot be built on this host.

    The tools under `tools/` are plain C; some need a library's headers (zlib).
    A host without the compiler or a header skips, with the reason; where
    REQUIRE_ROMS is set (the hosted job, which must run everything) it fails.
    """
    import shutil
    import tempfile
    import unittest

    def missing(reason):
        if REQUIRE_ROMS:
            raise AssertionError(reason)
        raise unittest.SkipTest(reason)

    if not shutil.which("cc") or not shutil.which("make"):
        missing("no C compiler (cc) or make on this host")
    for header in headers:
        with tempfile.TemporaryDirectory(prefix="ratnes_cc_") as tmp:
            src = os.path.join(tmp, "probe.c")
            with open(src, "w") as f:
                f.write(f"#include <{header}>\nint main(void) {{ return 0; }}\n")
            res = subprocess.run(
                ["cc", "-fsyntax-only", src], capture_output=True, text=True
            )
            if res.returncode != 0:
                missing(f"C header <{header}> is not installed on this host")


def ines(prg, chr_data=b"", mapper=0, flags6=0):
    """An iNES image. `prg` is padded with $EA (NOP) to a multiple of 16 KiB,
    and to at least one such bank."""
    prg = bytes(prg) or b"\xEA"
    prg += b"\xEA" * (-len(prg) % 16384)
    chr_data = bytes(chr_data)
    chr_data += b"\x00" * (-len(chr_data) % 8192)
    header = bytes([
        0x4E, 0x45, 0x53, 0x1A,
        len(prg) // 16384,
        len(chr_data) // 8192,
        ((mapper & 0x0F) << 4) | flags6,
        mapper & 0xF0,
    ]) + bytes(8)
    return header + prg + chr_data


def ratnes(*args, timeout=120):
    """Runs the executable and returns the completed process."""
    return subprocess.run([RATNES, *map(str, args)], capture_output=True, timeout=timeout)
