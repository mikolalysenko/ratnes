"""Tests for Action 53 (28), Irem 74HC161/32 (78), TxSROM (118), and UNROM 180 (180).

Hardware references:
- https://www.nesdev.org/wiki/Action_53
- https://www.nesdev.org/wiki/INES_Mapper_078
- https://www.nesdev.org/wiki/INES_Mapper_118
- https://www.nesdev.org/wiki/INES_Mapper_180
- https://www.nesdev.org/wiki/NES_2.0_submappers
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import byte_at, info_cmd, nes2, parse_info, run_cartcheck, tagged_banks
from harness import STATECHECK


def _make_16k_banks(num_banks, table_bytes=None, table_offset=0x0010, reset_in_bank=None):
    """Build `num_banks` 16 KiB PRG banks with tag `0xA0 + bank` at offset 0x0100,
    optional conflict-table bytes at `table_offset`, and a `JMP $8000` reset loop."""
    out = bytearray()
    for bank in range(num_banks):
        buf = bytearray(tagged_banks(1, 16384, seed=bank + 1))
        buf[0x0000:0x0003] = bytes([0x4C, 0x00, 0x80])
        buf[0x0100] = (0xA0 + bank) & 0xFF
        if table_bytes is not None:
            for i, b in enumerate(table_bytes):
                buf[table_offset + i] = b
        # Make $E001 = 0xFF so `statecheck` scribble avoids bus conflicts.
        buf[0x2001] = 0xFF
        if reset_in_bank is None or bank == reset_in_bank:
            buf[0x3FFC] = 0x00
            buf[0x3FFD] = 0x80
        out.extend(buf)
    return bytes(out)


def _make_8k_banks(num_banks):
    """Build `num_banks` 8 KiB PRG banks with tag `0xC0 + bank` at offset 0x0100."""
    out = bytearray()
    for bank in range(num_banks):
        buf = bytearray(tagged_banks(1, 8192, seed=bank + 1))
        buf[0x0000:0x0003] = bytes([0x4C, 0x00, 0x80])
        buf[0x0100] = (0xC0 + bank) & 0xFF
        if bank == num_banks - 1:
            buf[0x1FFC] = 0x00
            buf[0x1FFD] = 0x80
        out.extend(buf)
    return bytes(out)


class BoardM4Tests(unittest.TestCase):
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

    def check_roundtrip(self, image, name):
        path = self.write_rom(image, name)
        done = subprocess.run(
            [STATECHECK, "roundtrip", path, "200", "3"],
            capture_output=True,
            text=True,
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    # ------------------------------------------------------------------
    # Mapper 28: Action 53
    # ------------------------------------------------------------------

    def test_action53_prg_modes_sizes_outer_chr_mirroring_and_state(self):
        # 32 x 16 KiB PRG (512 KiB = 16 x 32 KiB outer banks), 32 KiB CHR RAM (shift=9).
        prg = _make_16k_banks(32, table_bytes=[0x00])
        img = nes2(prg, chr_data=b"", mapper=28, chr_ram_shift=9)

        info = dict(parse_info(info_cmd(self.write_rom(img, "a53_info.nes")).stdout))
        self.assertEqual(info["mapper"], "28")
        self.assertEqual(info["board"], "Action 53")

        cmds = [
            # Power-on: outer=0xFF, mode=0 -> last 32 KiB (16K banks 30, 31).
            "r 8100", "r C100",
            # No PRG RAM under NES 2.0 default (shift=0).
            "r 6000",
            # No bus conflicts: write to $8010 (ROM byte 0x00) still updates regs.
            # Set outer bank = 4 (16K banks 8, 9), mode = 0x00 (32K, NROM/BNROM, 1scA).
            "w 5000 81", "w 8010 04",
            "w 5555 80", "w 8000 00",
            "r 8100", "r C100",
            # SS=2 (128K), PP=0 (32K), MM=2 (Vertical) -> mode = 0x22.
            # inner=3 with outer=4 (aligned to 4): 32K bank = (4&~3)|3 = 7 -> 16K banks 14, 15.
            "w 5FFF 80", "w 8000 22",
            "w 5001 01", "w 8000 03",
            "r 8100", "r C100",
            # PP=3 (UNROM #2): fixed last 16K of outer 32K slot (outer=5 -> 16K bank 11) at $C000;
            # SS=3 (256K), PP=3, MM=3 (Horizontal) -> mode = 0x3F.
            # outer=5 (16K base 10), inner=13 -> $8000 = (10&~15)|13 = 13; $C000 = 11.
            "w 5000 81", "w 8000 05",
            "w 5000 80", "w 8000 3F",
            "w 5000 01", "w 8000 0D",
            "r 8100", "r C100",
            # PP=2 (UNROM #180): fixed first 16K of outer 32K slot (outer=5 -> 16K bank 10) at $8000;
            # SS=1 (64K), PP=2, MM=0 (1scA) -> mode = 0x18.
            # outer=5 (16K base 10), inner=3 -> $C000 = (10&~3)|3 = 11; $8000 = 10.
            "w 5000 80", "w 8000 18",
            "w 5000 01", "w 8000 03",
            "r 8100", "r C100",
            # Mirroring bit 4 in $01 updates 1-screen page when mode bit 1 is 0.
            "pw 2000 11", "pw 2400 22", "pr 2000", "pr 2400",
            "w 5000 01", "w 8000 13",   # bit 4 = 1 -> SingleUpper
            "pr 2000", "pr 2400",
            # Mirroring bit 4 in $00 clears 1-screen page when mode bit 1 is 0.
            "w 5000 00", "w 8000 01",
            "pr 2000", "pr 2400",
            # CHR RAM banking via $00 (bits 1..0).
            "w 5000 00", "w 8000 01", "pw 0000 AA",
            "w 5000 00", "w 8000 02", "pw 0000 BB",
            "w 5000 00", "w 8000 01", "pr 0000",
            "w 5000 00", "w 8000 02", "pr 0000",
            # Switch back to Vertical (mode = 0x02): $00 bit 4 must NOT alter mirroring.
            "w 5000 80", "w 8000 02",
            "w 5000 00", "w 8000 11",
            "pw 2000 55", "pw 2400 66", "pr 2800", "pr 2C00",
        ]
        out = self.check_cmds(img, cmds, "a53.nes")
        self.assertEqual(out, [
            "BE", "BF",     # power-on 16K banks 30, 31
            "--",           # open bus at $6000
            "A8", "A9",     # outer 4 -> 16K banks 8, 9
            "AE", "AF",     # SS=2 inner=3 -> 16K banks 14, 15
            "AD", "AB",     # UNROM #2: switch 13, fixed 11
            "AA", "AB",     # UNROM #180: fixed 10, switch 11
            "22", "22",     # SingleLower (pw 2400 overwrote page 0 with 22)
            "00", "00",     # SingleUpper (unwritten page 1 = 00)
            "22", "22",     # $00 bit 4 = 0 -> back to SingleLower
            "AA", "BB",     # CHR RAM banks 1 and 2
            "55", "66",     # Vertical preserved despite $00 bit 4 = 1
        ])
        self.check_roundtrip(img, "a53_state.nes")

    # ------------------------------------------------------------------
    # Mapper 78: Irem 74HC161/32
    # ------------------------------------------------------------------

    def test_irem78_submappers_mirroring_and_bus_conflicts(self):
        # 8 x 16 KiB PRG, 16 x 8 KiB CHR. Register `CCCC MPPP`.
        # Put exact bytes plus conflict byte 0x5B at $8010 (0xFF & 0x5B = 0x5B -> CHR 5, M=1, PRG 3).
        tbl = [0x00, 0x22, 0xA8, 0x5B]
        prg = _make_16k_banks(8, table_bytes=tbl)
        chr_data = tagged_banks(16, 8192, seed=7)

        # Submapper 3 (Holy Diver): M=0 Horizontal, M=1 Vertical.
        img3 = nes2(prg, chr_data=chr_data, mapper=78, submapper=3)
        info = dict(parse_info(info_cmd(self.write_rom(img3, "m78_info.nes")).stdout))
        self.assertEqual(info["mapper"], "78")
        self.assertEqual(info["board"], "Irem 74HC161/32")

        out3 = self.check_cmds(img3, [
            "r 8100", "r C100", "pr 0000", "r 6000",
            # Write 0x22 over 0x22 -> PRG 2, M=0 (Horizontal), CHR 2.
            "w 8011 22",
            "r 8100", "r C100", "pr 0000",
            "pw 2000 11", "pw 2800 22", "pr 2400", "pr 2C00",
            # Write 0xFF over 0x5B -> conflict gives 0x5B: PRG 3, M=1 (Vertical), CHR 5.
            "w 8013 FF",
            "r 8100", "pr 0000",
            "pw 2000 33", "pw 2400 44", "pr 2800", "pr 2C00",
        ], "m78_sub3.nes")
        self.assertEqual(out3, [
            "A0", "A7", f"{byte_at(0, 0, seed=7):02X}", "--",
            "A2", "A7", f"{byte_at(2, 0, seed=7):02X}",
            "11", "22",
            "A3", f"{byte_at(5, 0, seed=7):02X}",
            "33", "44",
        ])
        self.check_roundtrip(img3, "m78_state.nes")

        # Submapper 1 (Cosmo Carrier) & submapper 0 default: M=0 SingleLower, M=1 SingleUpper.
        for sub in (0, 1):
            with self.subTest(submapper=sub):
                img = nes2(prg, chr_data=chr_data, mapper=78, submapper=sub)
                out = self.check_cmds(img, [
                    "w 8010 00", "pw 2000 11", "pr 2400", "pr 2800", "pr 2C00",
                    "w 8012 A8", "pw 2000 77", "pr 2400", "pr 2800", "pr 2C00",
                    "w 8010 00", "pr 2000",
                ], f"m78_sub{sub}.nes")
                self.assertEqual(out, [
                    "11", "11", "11",
                    "77", "77", "77",
                    "11",
                ])

    # ------------------------------------------------------------------
    # Mapper 118: TxSROM (MMC3 + CHR bit 7 -> CIRAM A10)
    # ------------------------------------------------------------------

    def test_txsrom_prg_chr_per_slot_mirroring_irq_and_state(self):
        # 8 x 8 KiB PRG, 256 x 1 KiB CHR (to verify bit 7 is masked off CHR fetches).
        prg = _make_8k_banks(8)
        chr_data = tagged_banks(256, 1024, seed=3)
        img = nes2(prg, chr_data=chr_data, mapper=118, prg_ram_shift=7)

        info = dict(parse_info(info_cmd(self.write_rom(img, "m118_info.nes")).stdout))
        self.assertEqual(info["mapper"], "118")
        self.assertEqual(info["board"], "TxSROM")

        cmds = [
            # PRG banking via R6/R7 (same as MMC3).
            "w 8000 06", "w 8001 02",
            "w 8000 07", "w 8001 04",
            "r 8100", "r A100", "r C100", "r E100",
            # Non-inverted CHR ($8000 bit 7 = 0): R0=0x04 (bit7=0), R1=0x86 (bit7=1).
            # CHR read masks off bit 7 (0x86 & 0x7F = 6).
            "w 8000 00", "w 8001 04",
            "w 8000 01", "w 8001 86",
            "pr 0000", "pr 0800",
            # $2000/$2400 -> R0 bit 7 = 0 (page 0); $2800/$2C00 -> R1 bit 7 = 1 (page 1).
            # Writing $A000=0 must NOT switch to vertical mirroring!
            "w A000 00",
            "pw 2000 11", "pw 2800 22", "pr 2400", "pr 2C00",
            # Inverted CHR ($8000 bit 7 = 1): R2..R5 drive $2000, $2400, $2800, $2C00.
            # Set asymmetric layout [0, 1, 0, 0] (impossible with H/V/1scA/1scB).
            "w 8000 82", "w 8001 01",
            "w 8000 83", "w 8001 82",
            "w 8000 84", "w 8001 03",
            "w 8000 85", "w 8001 04",
            "pw 2000 33", "pw 2400 44",
            "pr 2800", "pr 2C00",
            # Verify IRQ counter still clocks on filtered A12 rising edges.
            "w C000 01", "w C001 00", "w E001 00",
            "pa 0000", "clk 4", "pa 1000", "irq",
            "pa 0000", "clk 4", "pa 1000", "irq",
            "w E000 00", "irq",
        ]
        out = self.check_cmds(img, cmds, "m118.nes")
        self.assertEqual(out, [
            "C2", "C4", "C6", "C7",
            f"{byte_at(4, 0, seed=3):02X}",
            f"{byte_at(6, 0, seed=3):02X}",
            "11", "22",
            "33", "33",
            "0", "1", "0",
        ])
        self.check_roundtrip(img, "m118_state.nes")

    # ------------------------------------------------------------------
    # Mapper 180: UNROM variant (Crazy Climber)
    # ------------------------------------------------------------------

    def test_unrom180_fixed_low_switch_high_bus_conflicts_and_state(self):
        # 8 x 16 KiB PRG, 8 KiB CHR. Register `---- -PPP`.
        # Conflict byte at $8010 = 0x05; exact byte at $8011 = 0x03; upper bits at $8012 = 0xFA.
        tbl = [0x05, 0x03, 0xFA]
        prg = _make_16k_banks(8, table_bytes=tbl)
        chr_data = tagged_banks(1, 8192, seed=11)
        img = nes2(prg, chr_data=chr_data, mapper=180)

        info = dict(parse_info(info_cmd(self.write_rom(img, "m180_info.nes")).stdout))
        self.assertEqual(info["mapper"], "180")
        self.assertEqual(info["board"], "UNROM 180")

        out = self.check_cmds(img, [
            "r 8100", "r C100",   # power-on: bank 0 at both windows
            "w 8011 03",          # exact match -> $C000 = bank 3
            "r 8100", "r C100",
            "w 8010 FF",          # conflict: 0xFF & 0x05 = 0x05 -> bank 5
            "r 8100", "r C100",
            "w 8010 06",          # conflict: 0x06 & 0x05 = 0x04 -> bank 4
            "r 8100", "r C100",
            "w 8012 FA",          # upper bits ignored: 0xFA & 0x07 = 2 -> bank 2
            "r 8100", "r C100",
        ], "m180.nes")
        self.assertEqual(out, [
            "A0", "A0",
            "A0", "A3",
            "A0", "A5",
            "A0", "A4",
            "A0", "A2",
        ])
        self.check_roundtrip(img, "m180_state.nes")


if __name__ == "__main__":
    unittest.main()
