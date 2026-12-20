"""Tests for discrete/simple boards: GxROM (66), Color Dreams (11), CPROM (13),
and Camerica / Codemasters (71).

Hardware references:
- https://www.nesdev.org/wiki/GxROM
- https://www.nesdev.org/wiki/Color_Dreams
- https://www.nesdev.org/wiki/CPROM
- https://www.nesdev.org/wiki/INES_Mapper_071
- https://www.nesdev.org/wiki/NES_2.0_submappers
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import byte_at, info_cmd, nes2, parse_info, run_cartcheck, tagged_banks
from harness import STATECHECK, ines


def _make_conflict_prg(num_banks, bank_size, table_offset=0x0010, table_bytes=None):
    """Build `num_banks` banks of `bank_size` bytes with `JMP $8000` at reset,
    `$E001` set to `$FF` (so `statecheck` scribble is bus-conflict-free),
    a tag byte at offset 0x0100, and optional `table_bytes` at `table_offset`."""
    out = bytearray()
    for bank in range(num_banks):
        buf = bytearray(tagged_banks(1, bank_size, seed=bank + 1))
        buf[0x0000:0x0003] = bytes([0x4C, 0x00, 0x80])
        if table_bytes is not None:
            for i, b in enumerate(table_bytes):
                buf[table_offset + i] = b
        buf[0x0100] = (0xB0 + bank) & 0xFF
        # Make $E001 = 0xFF (for 32 KiB bank: offset 0x6001; for 16 KiB last bank: offset 0x2001).
        if bank_size == 32768:
            buf[0x6001] = 0xFF
            buf[0x7FFC] = 0x00
            buf[0x7FFD] = 0x80
        else:
            buf[0x2001] = 0xFF
            buf[0x3FFC] = 0x00
            buf[0x3FFD] = 0x80
        out.extend(buf)
    return bytes(out)


class DiscreteBoardTests(unittest.TestCase):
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

    # ------------------------------------------------------------------
    # Mapper 66: GxROM (GNROM / MHROM)
    # ------------------------------------------------------------------

    def test_gxrom_prg_chr_switching_bus_conflicts_and_state(self):
        # 4 x 32 KiB PRG, 4 x 8 KiB CHR. Register `xxPP xxCC` at $8000-$FFFF.
        # Put exact match values at $8010..$8013 and a conflict byte 0x12 at $8014.
        tbl = [0x00, 0x12, 0x23, 0x31, 0x12]
        prg = _make_conflict_prg(4, 32768, table_bytes=tbl)
        chr_data = tagged_banks(4, 8192, seed=5)
        img = ines(prg, chr_data=chr_data, mapper=66)

        info = dict(parse_info(info_cmd(self.write_rom(img, "gxinfo.nes")).stdout))
        self.assertEqual(info["mapper"], "66")
        self.assertEqual(info["board"], "GxROM")

        out = self.check_cmds(img, [
            "r 8100", "pr 0000",          # power-on PRG 0, CHR 0
            "w 8012 23",                  # $8012=0x23 -> PRG 2, CHR 3
            "r 8100", "pr 0000",
            "w 8013 31",                  # $8013=0x31 -> PRG 3, CHR 1
            "r 8100", "pr 0000",
            "w 8014 33",                  # $8014=0x12 -> AND conflict: 0x33 & 0x12 = 0x12 -> PRG 1, CHR 2
            "r 8100", "pr 0000",
        ])
        self.assertEqual(out, [
            "B0", f"{byte_at(0, 0, seed=5):02X}",
            "B2", f"{byte_at(3, 0, seed=5):02X}",
            "B3", f"{byte_at(1, 0, seed=5):02X}",
            "B1", f"{byte_at(2, 0, seed=5):02X}",
        ])

        path = self.write_rom(img, "gx_state.nes")
        done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    # ------------------------------------------------------------------
    # Mapper 11: Color Dreams
    # ------------------------------------------------------------------

    def test_colordreams_switching_submappers_and_state(self):
        # 4 x 32 KiB PRG, 16 x 8 KiB CHR. Register `CCCC LLPP` at $8000-$FFFF.
        # Put 0x51 at $8010 (causes conflict when writing 0xA3 under submapper 2: 0xA3 & 0x51 = 0x01).
        prg = _make_conflict_prg(4, 32768, table_bytes=[0x51, 0xD2])
        chr_data = tagged_banks(16, 8192, seed=9)

        # Submapper 0 & 1: no bus conflicts.
        for sub in (0, 1):
            with self.subTest(submapper=sub):
                img = nes2(prg, chr_data=chr_data, mapper=11, submapper=sub)
                out = self.check_cmds(img, [
                    "w 8010 A3",          # PRG 3, CHR 10 (no conflict despite ROM byte 0x51)
                    "r 8100", "pr 0000",
                ])
                self.assertEqual(out, ["B3", f"{byte_at(10, 0, seed=9):02X}"])

        # Submapper 2: AND-type bus conflicts.
        img2 = nes2(prg, chr_data=chr_data, mapper=11, submapper=2)
        info = dict(parse_info(info_cmd(self.write_rom(img2, "cdinfo.nes")).stdout))
        self.assertEqual(info["mapper"], "11")
        self.assertEqual(info["board"], "Color Dreams")

        out2 = self.check_cmds(img2, [
            "w 8011 D2",                  # $8011=0xD2 -> PRG 2, CHR 13
            "r 8100", "pr 0000",
            "w 8010 A3",                  # $8010=0x51 -> 0xA3 & 0x51 = 0x01 -> PRG 1, CHR 0
            "r 8100", "pr 0000",
        ])
        self.assertEqual(out2, [
            "B2", f"{byte_at(13, 0, seed=9):02X}",
            "B1", f"{byte_at(0, 0, seed=9):02X}",
        ])

        path = self.write_rom(img2, "cd_state.nes")
        done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    # ------------------------------------------------------------------
    # Mapper 13: CPROM
    # ------------------------------------------------------------------

    def test_cprom_16k_chr_ram_banking_bus_conflicts_and_state(self):
        # 32 KiB fixed PRG, 16 KiB CHR RAM (fixed bank 0 at $0000-$0FFF, switchable at $1000-$1FFF).
        prg = _make_conflict_prg(1, 32768, table_bytes=[0x00, 0x01, 0x02, 0x03, 0x01])
        # Test BOTH plain iNES 1.0 (implicit 16 KiB CHR RAM) and NES 2.0 (explicit 16 KiB, shift=8).
        for label, img in (
            ("ines", ines(prg, mapper=13)),
            ("nes2", nes2(prg, mapper=13, chr_ram_shift=8)),
        ):
            with self.subTest(fmt=label):
                out = self.check_cmds(img, [
                    "pw 0005 AA",         # bank 0 at $0000-$0FFF
                    "w 8011 01", "pw 1005 11",  # bank 1 at $1000-$1FFF
                    "w 8012 02", "pw 1005 22",  # bank 2 at $1000-$1FFF
                    "w 8013 03", "pw 1005 33",  # bank 3 at $1000-$1FFF
                    # Verify $0000-$0FFF stayed fixed to bank 0 while $1000-$1FFF switched.
                    "pr 0005", "pr 1005",
                    "w 8010 00", "pr 1005",     # bank 0 mirrored at $1000 -> reads AA!
                    "w 8012 02", "pr 1005",     # bank 2 -> reads 22
                    "w 8014 03", "pr 1005",     # $8014=0x01 -> AND conflict: 3 & 1 = 1 -> reads 11
                ])
                self.assertEqual(out, ["AA", "33", "AA", "22", "11"])

        info = dict(parse_info(info_cmd(self.write_rom(ines(prg, mapper=13), "cpinfo.nes")).stdout))
        self.assertEqual(info["mapper"], "13")
        self.assertEqual(info["board"], "CPROM")

        path = self.write_rom(nes2(prg, mapper=13, chr_ram_shift=8), "cp_state.nes")
        done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    # ------------------------------------------------------------------
    # Mapper 71: Camerica / Codemasters (BF9093 / BF9097)
    # ------------------------------------------------------------------

    def test_camerica_prg_switching_no_bus_conflicts_and_mirroring(self):
        # 8 x 16 KiB PRG banks (128 KiB). No bus conflicts (ROM bytes at $C000 are 0x4C, not bank#).
        prg = _make_conflict_prg(8, 16384)

        # NES 2.0 submapper 0 (BF9093): hardwired Vertical mirroring; $8000-$9FFF ignored.
        img_sub0 = nes2(prg, mapper=71, submapper=0, mirroring=1, chr_ram_shift=7)
        info = dict(parse_info(info_cmd(self.write_rom(img_sub0, "caminfo.nes")).stdout))
        self.assertEqual(info["mapper"], "71")
        self.assertEqual(info["board"], "Camerica")

        out0 = self.check_cmds(img_sub0, [
            "r 8100", "r C100",           # bank 0 at $8000, last bank (7) fixed at $C000
            "w C000 03", "r 8100", "r C100",  # bank 3 at $8000 (no bus conflict), bank 7 fixed
            "w FFFF 05", "r 8100",        # bank 5 at $8000
            # Write $9000 must NOT enable single-screen on NES 2.0 submapper 0 (Vertical stays V).
            "w 9000 10",
            "pw 2000 11", "pw 2400 22",
            "pr 2000", "pr 2400", "pr 2800", "pr 2C00",
        ])
        self.assertEqual(out0, ["B0", "B7", "B3", "B7", "B5", "11", "22", "11", "22"])

        # NES 2.0 submapper 1 (BF9097 / Fire Hawk): 1-screen mirroring via $8000-$9FFF bit 4.
        img_sub1 = nes2(prg, mapper=71, submapper=1, mirroring=1, chr_ram_shift=7)
        out1 = self.check_cmds(img_sub1, [
            "pw 2000 11", "pr 2400", "pr 2800", "pr 2C00",  # power-on SingleLower
            "w 8000 10",                  # bit 4 = 1 -> SingleUpper
            "pw 2000 22", "pr 2400", "pr 2800", "pr 2C00",
            "w 9000 00",                  # bit 4 = 0 -> SingleLower (reads 11 back!)
            "pr 2000", "pr 2C00",
        ])
        self.assertEqual(out1, ["11", "11", "11", "22", "22", "22", "11", "11"])

        # Plain iNES 1.0: starts with header mirroring, ignores $8000-$8FFF,
        # activates 1-screen on write to $9000-$9FFF (Fire Hawk compatibility).
        img_ines = ines(prg, mapper=71, flags6=0x01)  # Vertical mirroring in header
        out_ines = self.check_cmds(img_ines, [
            "w 8000 00",                  # ignored (Micro Machines startup write)
            "pw 2000 11", "pw 2400 22",
            "pr 2000", "pr 2400", "pr 2800", "pr 2C00",  # still Vertical
            "w 9000 10",                  # activates SingleUpper
            "pr 2000", "pr 2400", "pr 2800", "pr 2C00",  # all 4 nametables read page 1 (22)
            "w 8000 00",                  # once active, $8000-$9FFF switches page -> SingleLower
            "pr 2000", "pr 2400",         # reads page 0 (11)
        ])
        self.assertEqual(out_ines, [
            "11", "22", "11", "22",
            "22", "22", "22", "22",
            "11", "11",
        ])

        path = self.write_rom(img_sub1, "cam_state.nes")
        done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()
