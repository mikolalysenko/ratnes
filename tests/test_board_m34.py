"""Tests for iNES mapper 34: BNROM and NINA-001 / NINA-002.

Hardware reference:
- https://www.nesdev.org/wiki/INES_Mapper_034
- https://www.nesdev.org/wiki/NES_2.0_submappers#034:_BNROM_/_NINA-001
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import byte_at, info_cmd, nes2, parse_info, run_cartcheck, tagged_banks
from harness import STATECHECK, ines, need, ratnes


def _conflict_free_bnrom_prg(num_banks):
    """32 KiB PRG banks with a bus-conflict-free lookup table at offset 0x0000..num_banks
    (so byte `i` at `$8000 + i` equals `i`), and a distinct tag at offset 0x0100."""
    out = bytearray()
    for bank in range(num_banks):
        buf = bytearray(tagged_banks(1, 32768, seed=bank + 1))
        for i in range(num_banks):
            buf[i] = i
        buf[0x0080] = 0x01  # forces AND-conflict when writing 0x03 here -> bank 1
        buf[0x0100] = (0xA0 + bank) & 0xFF
        buf[0x6001] = 0xFF  # keep $E001 bus-conflict-free for statecheck scribble
        buf[0x7FFC] = 0x00
        buf[0x7FFD] = 0x80
        buf[0x0000:0x0003] = bytes([0x4C, 0x00, 0x80])  # JMP $8000 (keep reset valid)
        # Put the bus-conflict table at $8010..$8010+num_banks instead of $8000.
        for i in range(num_banks):
            buf[0x0010 + i] = i
        out.extend(buf)
    return bytes(out)


class Mapper34Tests(unittest.TestCase):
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

    def test_info_reports_mapper_34_board_name(self):
        img = ines(_conflict_free_bnrom_prg(4), mapper=34)
        done = info_cmd(self.write_rom(img))
        self.assertEqual(done.returncode, 0, done.stderr)
        info = dict(parse_info(done.stdout))
        self.assertEqual(info["mapper"], "34")
        self.assertEqual(info["board"], "BNROM/NINA-001")

    def test_bnrom_prg_switching_bus_conflicts_and_wrapping(self):
        # 4 x 32 KiB PRG banks (128 KiB), 8 KiB CHR RAM -> BNROM by both iNES and NES 2.0 sub 2.
        prg = _conflict_free_bnrom_prg(4)
        for label, img in (
            ("ines_chr0", ines(prg, mapper=34)),
            ("ines_chr8k", ines(prg, chr_data=tagged_banks(1, 8192), mapper=34)),
            ("nes2_sub2", nes2(prg, chr_data=tagged_banks(2, 8192), mapper=34, submapper=2)),
        ):
            with self.subTest(case=label):
                out = self.check_cmds(img, [
                    "r 8100",           # power-on bank 0
                    "w 8012 02",        # $8012 holds 0x02 -> 0x02 & 0x02 = 2
                    "r 8100",
                    "w 8013 03",        # $8013 holds 0x03 -> bank 3
                    "r 8100",
                    "w 8080 03",        # $8080 holds 0x01 -> AND bus conflict: 0x03 & 0x01 = 1
                    "r 8100",
                    "w 8010 00",        # back to bank 0
                    "r 8100",
                    # Writes to $7FFD-$7FFF must NOT switch PRG on BNROM.
                    "w 7FFD 03",
                    "r 8100",
                ])
                self.assertEqual(out, ["A0", "A2", "A3", "A1", "A0", "A0"])

    def test_nina001_prg_chr_switching_and_ram_overlap(self):
        # 2 x 32 KiB PRG banks (64 KiB), 16 x 4 KiB CHR banks (64 KiB).
        prg = tagged_banks(2, 32768, seed=7)
        chr_data = tagged_banks(16, 4096, seed=11)
        for label, img in (
            ("ines_chr_gt_8k", ines(prg, chr_data=chr_data, mapper=34)),
            ("nes2_sub1", nes2(prg, chr_data=chr_data, mapper=34, submapper=1, prg_ram_shift=7)),
        ):
            with self.subTest(case=label):
                out = self.check_cmds(img, [
                    "r 8000", "r FFFF",
                    "pr 0000", "pr 1000",
                    # $7FFD selects 32 KiB PRG bank and writes through to PRG RAM.
                    "w 7FFD 01",
                    "r 7FFD",
                    "r 8000", "r FFFF",
                    # $7FFE selects 4 KiB CHR bank at $0000-$0FFF and writes PRG RAM.
                    "w 7FFE 05",
                    "r 7FFE",
                    "pr 0000", "pr 0FFF",
                    # $7FFF selects 4 KiB CHR bank at $1000-$1FFF and writes PRG RAM.
                    "w 7FFF 0D",
                    "r 7FFF",
                    "pr 1000", "pr 1FFF",
                    # Writes to $8000-$FFFF must NOT switch PRG on NINA-001.
                    "w 8000 00",
                    "r 8000",
                ])
                self.assertEqual(out, [
                    f"{byte_at(0, 0, seed=7):02X}",
                    f"{byte_at(0, 0x7FFF, seed=7):02X}",
                    f"{byte_at(0, 0, seed=11):02X}",
                    f"{byte_at(0, 0, seed=11):02X}",
                    "01",
                    f"{byte_at(1, 0, seed=7):02X}",
                    f"{byte_at(1, 0x7FFF, seed=7):02X}",
                    "05",
                    f"{byte_at(5, 0, seed=11):02X}",
                    f"{byte_at(5, 0x0FFF, seed=11):02X}",
                    "0D",
                    f"{byte_at(13, 0, seed=11):02X}",
                    f"{byte_at(13, 0x0FFF, seed=11):02X}",
                    f"{byte_at(1, 0, seed=7):02X}",
                ])

    def test_nina001_submapper1_overrides_small_chr(self):
        # NES 2.0 submapper 1 selects NINA-001 even with 8 KiB CHR ROM.
        prg = tagged_banks(2, 32768, seed=3)
        chr_data = tagged_banks(2, 4096, seed=9)
        img = nes2(prg, chr_data=chr_data, mapper=34, submapper=1, prg_ram_shift=7)
        out = self.check_cmds(img, [
            "w 7FFD 01",
            "w 7FFE 01",
            "r 8000",
            "pr 0000",
        ])
        self.assertEqual(out, [
            f"{byte_at(1, 0, seed=3):02X}",
            f"{byte_at(1, 0, seed=9):02X}",
        ])

    def test_state_roundtrip_bnrom_and_nina001(self):
        # Verify savestate codec round-trips for both Mapper 34 boards.
        bn_prg = _conflict_free_bnrom_prg(4)
        bn_path = self.write_rom(nes2(bn_prg, mapper=34, submapper=2, chr_ram_shift=7), "bnrom.nes")
        done = subprocess.run([STATECHECK, "roundtrip", bn_path, "200", "3"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

        # NINA-001 ROM with a counter loop writing $7FFE so nes (200/400/600 cyc)
        # and dirty (137/166/195 cyc) always hold distinct chr_bank0 values.
        nina_prg = bytearray(b"\xEA" * 65536)
        code = bytes([
            0xE6, 0x00,              # INC $00
            0xA5, 0x00,              # LDA $00
            0x8D, 0xFE, 0x7F,        # STA $7FFE
            0x8D, 0xFF, 0x7F,        # STA $7FFF
            0x4C, 0x00, 0x80,        # JMP $8000
        ])
        nina_prg[:len(code)] = code
        nina_prg[0x7FFC] = 0x00; nina_prg[0x7FFD] = 0x80
        nina_prg[0xFFFC] = 0x00; nina_prg[0xFFFD] = 0x80
        nina_path = self.write_rom(
            nes2(bytes(nina_prg), tagged_banks(4, 4096), mapper=34, submapper=1, prg_ram_shift=7),
            "nina001.nes",
        )
        done2 = subprocess.run([STATECHECK, "roundtrip", nina_path, "200", "3"], capture_output=True, text=True)
        self.assertEqual(done2.returncode, 0, done2.stderr)
        done3 = subprocess.run([STATECHECK, "samekey", nina_path, "200", "2"], capture_output=True, text=True)
        self.assertEqual(done3.returncode, 0, done3.stderr)

    def test_240pee_bnrom_boots_without_unsupported(self):
        rom_path = need(self, "nes-test-roms", "240pee", "240pee-bnrom.nes")
        done = ratnes("run", rom_path, "--blargg", "--cycles", 200000)
        self.assertNotEqual(done.returncode, 3, f"240pee-bnrom still unsupported: {done.stdout!r}")
        self.assertTrue(done.stdout.startswith(b"status: no-signature\n"), done.stdout)


if __name__ == "__main__":
    unittest.main()
