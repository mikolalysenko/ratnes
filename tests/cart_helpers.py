"""Helpers for cartridge tests: NES 2.0 image builder, banked byte patterns,
and driving `cartcheck` and `ratnes info`."""
import os
import subprocess
import tempfile
import unittest

from harness import CARTCHECK, ratnes


def tagged_banks(count, bank_size, seed=0):
    """Build `count` banks of `bank_size` bytes where each byte encodes the bank
    number, offset, and `seed` so bank switches are easy to check by reading back."""
    out = bytearray()
    for bank in range(count):
        for off in range(bank_size):
            out.append(((bank * 37) ^ (off & 0xFF) ^ ((off >> 8) * 13) ^ seed) & 0xFF)
    return bytes(out)


def byte_at(bank, off, seed=0):
    return ((bank * 37) ^ (off & 0xFF) ^ ((off >> 8) * 13) ^ seed) & 0xFF


def nes2(
    prg,
    chr_data=b"",
    mapper=0,
    submapper=0,
    mirroring=0,
    battery=False,
    trainer=None,
    prg_ram_shift=0,
    prg_nvram_shift=0,
    chr_ram_shift=0,
    chr_nvram_shift=0,
    timing=0,
    prg_exp=None,
    chr_exp=None,
    four_screen=False,
    misc=b"",
):
    """Build a NES 2.0 image.

    If `prg_exp` is `(exp, mult_idx)`, byte 4 and byte 9's low nibble encode
    exponent-multiplier notation and `prg` is used verbatim (no padding).
    Same for `chr_exp`. `misc` is a miscellaneous ROM, which goes behind the others.
    """
    prg = bytes(prg)
    chr_data = bytes(chr_data)
    if prg_exp is not None:
        exp, mult = prg_exp
        prg_lsb = ((exp & 0x3F) << 2) | (mult & 0x03)
        prg_msb = 0x0F
    else:
        prg_units = len(prg) // 16384
        if len(prg) % 16384 != 0:
            raise ValueError("linear PRG size must be a multiple of 16 KiB")
        prg_lsb = prg_units & 0xFF
        prg_msb = (prg_units >> 8) & 0x0F

    if chr_exp is not None:
        exp, mult = chr_exp
        chr_lsb = ((exp & 0x3F) << 2) | (mult & 0x03)
        chr_msb = 0x0F
    else:
        chr_units = len(chr_data) // 8192
        if len(chr_data) % 8192 != 0:
            raise ValueError("linear CHR size must be a multiple of 8 KiB")
        chr_lsb = chr_units & 0xFF
        chr_msb = (chr_units >> 8) & 0x0F

    flags6 = ((mapper & 0x0F) << 4) | (mirroring & 0x01)
    if battery:
        flags6 |= 0x02
    if trainer is not None:
        flags6 |= 0x04
    if four_screen:
        flags6 |= 0x08

    flags7 = (mapper & 0xF0) | 0x08
    byte8 = ((submapper & 0x0F) << 4) | ((mapper >> 8) & 0x0F)
    byte9 = ((chr_msb & 0x0F) << 4) | (prg_msb & 0x0F)
    byte10 = ((prg_nvram_shift & 0x0F) << 4) | (prg_ram_shift & 0x0F)
    byte11 = ((chr_nvram_shift & 0x0F) << 4) | (chr_ram_shift & 0x0F)
    byte12 = timing & 0x03

    header = bytes([
        0x4E, 0x45, 0x53, 0x1A,
        prg_lsb,
        chr_lsb,
        flags6,
        flags7,
        byte8,
        byte9,
        byte10,
        byte11,
        byte12,
        0, 1 if misc else 0, 0,
    ])
    body = (bytes(trainer) if trainer is not None else b"") + prg + chr_data + bytes(misc)
    return header + body


def run_cartcheck(rom_path, commands, timeout=30):
    """Run `cartcheck` on `rom_path` with `commands` (str or bytes) on stdin."""
    data = commands.encode("ascii") if isinstance(commands, str) else commands
    return subprocess.run(
        [CARTCHECK, rom_path],
        input=data,
        capture_output=True,
        timeout=timeout,
    )


def parse_info(stdout_bytes):
    """Parse `ratnes info` output into a list of (key, value) pairs."""
    pairs = []
    for line in stdout_bytes.decode("utf-8").splitlines():
        key, value = line.split(": ", 1)
        pairs.append((key, value))
    return pairs


def info_cmd(rom_path, timeout=30):
    return ratnes("info", rom_path, timeout=timeout)


class BoardCase(unittest.TestCase):
    """A test that runs `cartcheck` commands on images it builds."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def rom(self, image):
        path = os.path.join(self.dir.name, "board.nes")
        with open(path, "wb") as out:
            out.write(image)
        return path

    def run_cmds(self, image, cmds):
        """What the commands print. One string may hold several, with semicolons between them."""
        cmds = [one for cmd in cmds for one in cmd.split(";") if one]
        done = run_cartcheck(self.rom(image), "\n".join(cmds) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").split()
