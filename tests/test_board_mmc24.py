"""Tests for Nintendo MMC2 (mapper 9, PxROM) and MMC4 (mapper 10, FxROM).

Hardware references:
- https://www.nesdev.org/wiki/MMC2
- https://www.nesdev.org/wiki/MMC4
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import byte_at, info_cmd, nes2, parse_info, run_cartcheck, tagged_banks
from harness import STATECHECK


def _make_prg(num_8k_banks):
    """Build `num_8k_banks` 8 KiB PRG banks with a tag byte at offset 0x0100 and a
    reset loop in the last bank for `statecheck`."""
    out = bytearray()
    for bank in range(num_8k_banks):
        buf = bytearray(tagged_banks(1, 8192, seed=bank + 1))
        buf[0x0000:0x0003] = bytes([0x4C, 0x00, 0x80])
        buf[0x0100] = (0xD0 + bank) & 0xFF
        if bank == num_8k_banks - 1:
            buf[0x1FFC] = 0x00
            buf[0x1FFD] = 0x80
        out.extend(buf)
    return bytes(out)


class Mmc24Tests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write_rom(self, image, name="test.nes"):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as out:
            out.write(image)
        return path

    def check_cmds(self, image, cmds, name="test.nes"):
        path = self.write_rom(image, name)
        done = run_cartcheck(path, "\n".join(cmds) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").splitlines()

    def test_mmc2_prg_chr_latches_post_read_and_mirroring(self):
        # 16 x 8 KiB PRG (128 KiB), 32 x 4 KiB CHR (128 KiB).
        prg = _make_prg(16)
        chr_data = tagged_banks(32, 4096, seed=4)
        img = nes2(prg, chr_data=chr_data, mapper=9)

        info = dict(parse_info(info_cmd(self.write_rom(img, "mmc2_info.nes")).stdout))
        self.assertEqual(info["mapper"], "9")
        self.assertEqual(info["board"], "MMC2")

        # Bank values: chr0_fd=2, chr0_fe=5, chr1_fd=9, chr1_fe=14.
        b0_fd = f"{byte_at(2, 0, seed=4):02X}"
        b0_fe = f"{byte_at(5, 0, seed=4):02X}"
        b1_fd = f"{byte_at(9, 0, seed=4):02X}"
        b1_fe = f"{byte_at(14, 0, seed=4):02X}"
        # Byte at offset 0x0FE8 in banks 2 and 5 (for checking post-read flip).
        b0_fd_fe8 = f"{byte_at(2, 0x0FE8, seed=4):02X}"
        b0_fe_fd8 = f"{byte_at(5, 0x0FD8, seed=4):02X}"
        # Byte at offset 0x0FE9 in bank 2 (must NOT trigger latch 0 on MMC2).
        b0_fd_fe9 = f"{byte_at(2, 0x0FE9, seed=4):02X}"
        # Byte at offset 0x0FD9 in bank 5 (must NOT trigger latch 0 on MMC2).
        b0_fe_fd9 = f"{byte_at(5, 0x0FD9, seed=4):02X}"
        # Byte at offset 0x0FE9 in bank 9 / 14 (0x1FE9 masked mod 4096 = 0x0FE9).
        b1_fd_fe9 = f"{byte_at(9, 0x0FE9, seed=4):02X}"
        b1_fe_fdf = f"{byte_at(14, 0x0FDF, seed=4):02X}"

        out = self.check_cmds(img, [
            # Fixed last three 8 KiB PRG banks at $A000 (13), $C000 (14), $E000 (15).
            "r A100", "r C100", "r E100",
            # Switch $8000-$9FFF to bank 4.
            "w A000 04", "r 8100",
            # Program CHR latch banks.
            "w B000 02", "w C000 05", "w D000 09", "w E000 0E",
            # Initial latches are $FD -> bank 2 at $0000, bank 9 at $1000.
            "pr 0000", "pr 1000",
            # ALE (ppu_addr) alone must NOT flip latch 0 on $0FE8.
            "pa 0FE8", "pr 0000",
            # $0FE9 must NOT flip latch 0 on MMC2 (only exact $0FE8).
            "pr 0FE9", "pr 0000",
            # Reading $0FE8 returns OLD bank (2) and THEN flips latch 0 to $FE (5).
            "pr 0FE8", "pr 0000",
            # $0FD9 must NOT flip latch 0 back on MMC2 (only exact $0FD8).
            "pr 0FD9", "pr 0000",
            # Reading $0FD8 returns OLD bank (5) and THEN flips latch 0 back to $FD (2).
            "pr 0FD8", "pr 0000",
            # Latch 1 responds to the full ranges $1FD8-$1FDF and $1FE8-$1FEF (post-read).
            "pr 1FE9", "pr 1000",
            "pr 1FDF", "pr 1000",
            # Mirroring: $F000 bit 0 -> 0 = Vertical ($2000==$2800), 1 = Horizontal ($2000==$2400).
            "w F000 00", "pw 2000 11", "pw 2400 22", "pr 2800", "pr 2C00",
            "w F000 01", "pw 2000 33", "pw 2800 44", "pr 2400", "pr 2C00",
        ])
        self.assertEqual(out, [
            "DD", "DE", "DF",
            "D4",
            b0_fd, b1_fd,
            b0_fd,
            b0_fd_fe9, b0_fd,
            b0_fd_fe8, b0_fe,
            b0_fe_fd9, b0_fe,
            b0_fe_fd8, b0_fd,
            b1_fd_fe9, b1_fe,
            b1_fe_fdf, b1_fd,
            "11", "22",
            "33", "44",
        ])

        path = self.write_rom(img, "mmc2_state.nes")
        done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_mmc4_16k_prg_full_latch0_range_wram_and_state(self):
        # 16 x 8 KiB = 8 x 16 KiB PRG (128 KiB), 32 x 4 KiB CHR (128 KiB), 8 KiB PRG RAM.
        prg = _make_prg(16)
        chr_data = tagged_banks(32, 4096, seed=8)
        img = nes2(prg, chr_data=chr_data, mapper=10, prg_ram_shift=7)

        info = dict(parse_info(info_cmd(self.write_rom(img, "mmc4_info.nes")).stdout))
        self.assertEqual(info["mapper"], "10")
        self.assertEqual(info["board"], "MMC4")

        b0_fd = f"{byte_at(3, 0, seed=8):02X}"
        b0_fe = f"{byte_at(7, 0, seed=8):02X}"
        b0_fd_fef = f"{byte_at(3, 0x0FEF, seed=8):02X}"
        b0_fe_fdf = f"{byte_at(7, 0x0FDF, seed=8):02X}"

        out = self.check_cmds(img, [
            # Fixed last 16 KiB PRG bank (8 KiB banks 14=0xDE, 15=0xDF).
            "r C100", "r E100",
            # Switch 16 KiB PRG bank at $8000-$BFFF to bank 2 (8 KiB banks 4=0xD4, 5=0xD5).
            "w A000 02", "r 8100", "r A100",
            # 8 KiB PRG RAM at $6000-$7FFF.
            "w 6000 5A", "r 6000",
            # Latch 0 on MMC4 responds to the FULL ranges $0FD8-$0FDF and $0FE8-$0FEF (post-read).
            "w B000 03", "w C000 07",
            "pr 0000",
            "pr 0FEF", "pr 0000",
            "pr 0FDF", "pr 0000",
        ])
        self.assertEqual(out, [
            "DE", "DF",
            "D4", "D5",
            "5A",
            b0_fd,
            b0_fd_fef, b0_fe,
            b0_fe_fdf, b0_fd,
        ])

        path = self.write_rom(img, "mmc4_state.nes")
        done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
