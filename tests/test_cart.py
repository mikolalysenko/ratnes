"""Tests for iNES/NES 2.0 parsing, `ratnes info`, all six boards, and fuzz robustness."""
import os
import random
import tempfile
import unittest

from cart_helpers import byte_at, info_cmd, nes2, parse_info, run_cartcheck, tagged_banks
from harness import ines

INFO_KEYS = [
    "format",
    "mapper",
    "submapper",
    "board",
    "prg_rom",
    "chr_rom",
    "prg_ram",
    "prg_nvram",
    "chr_ram",
    "chr_nvram",
    "mirroring",
    "battery",
    "trainer",
    "region",
]


def mmc1_write_cmds(addr, value):
    """Generate cartcheck commands to shift a 5-bit `value` into MMC1 at `addr`,
    spacing writes by 2 CPU cycles so the consecutive-write filter accepts all 5."""
    lines = []
    for bit in range(5):
        lines.append(f"w {addr:04X} {(value >> bit) & 1:02X}")
        lines.append("clk 2")
    return lines


def mmc3_pulse_cmds(low_cycles=3):
    """Generate a single MMC3 A12 rising edge after `low_cycles` low M2 cycles."""
    return [
        "pa 0000",
        f"clk {low_cycles}",
        "pa 1000",
        "pa 0000",
    ]


class CartTests(unittest.TestCase):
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
        if isinstance(cmds, list):
            cmds = "\n".join(cmds) + "\n"
        done = run_cartcheck(path, cmds)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").splitlines()

    # ------------------------------------------------------------------
    # Header parsing & `ratnes info`
    # ------------------------------------------------------------------

    def test_info_ines_defaults_and_field_order(self):
        img = ines(tagged_banks(1, 16384), mapper=0, flags6=0x01)
        done = info_cmd(self.write_rom(img))
        self.assertEqual(done.returncode, 0, done.stderr)
        pairs = parse_info(done.stdout)
        self.assertEqual([k for k, _ in pairs], INFO_KEYS)
        info = dict(pairs)
        self.assertEqual(info["format"], "ines")
        self.assertEqual(info["mapper"], "0")
        self.assertEqual(info["submapper"], "0")
        self.assertEqual(info["board"], "NROM")
        self.assertEqual(info["prg_rom"], "16384")
        self.assertEqual(info["chr_rom"], "0")
        self.assertEqual(info["prg_ram"], "8192")
        self.assertEqual(info["prg_nvram"], "0")
        self.assertEqual(info["chr_ram"], "8192")
        self.assertEqual(info["chr_nvram"], "0")
        self.assertEqual(info["mirroring"], "vertical")
        self.assertEqual(info["battery"], "no")
        self.assertEqual(info["trainer"], "no")
        self.assertEqual(info["region"], "ntsc")

    def test_info_ines_battery_pal_and_prg_ram_byte8(self):
        prg = tagged_banks(2, 16384)
        chr_data = tagged_banks(1, 8192, seed=5)
        header = bytes([
            0x4E, 0x45, 0x53, 0x1A,
            2, 1,
            (4 << 4) | 0x02,  # mapper 4, horizontal, battery
            0x00,
            3,  # 3 * 8 KiB PRG RAM
            1,  # PAL
            0, 0, 0, 0, 0, 0,
        ])
        done = info_cmd(self.write_rom(header + prg + chr_data))
        self.assertEqual(done.returncode, 0, done.stderr)
        info = dict(parse_info(done.stdout))
        self.assertEqual(info["format"], "ines")
        self.assertEqual(info["mapper"], "4")
        self.assertEqual(info["board"], "MMC3")
        self.assertEqual(info["prg_ram"], "0")
        self.assertEqual(info["prg_nvram"], "24576")
        self.assertEqual(info["chr_ram"], "0")
        self.assertEqual(info["battery"], "yes")
        self.assertEqual(info["region"], "pal")
        self.assertEqual(info["mirroring"], "horizontal")

    def test_ines_diskdude_heuristic_ignores_bytes_7_to_15(self):
        prg = tagged_banks(1, 16384)
        chr_data = tagged_banks(1, 8192)
        header = bytes([0x4E, 0x45, 0x53, 0x1A, 1, 1, 0x10]) + b"DiskDude!"
        self.assertEqual(len(header), 16)
        done = info_cmd(self.write_rom(header + prg + chr_data))
        self.assertEqual(done.returncode, 0, done.stderr)
        info = dict(parse_info(done.stdout))
        self.assertEqual(info["format"], "ines")
        # 'D' (0x44) in byte 7 would have turned mapper 1 into 65 without the heuristic.
        self.assertEqual(info["mapper"], "1")
        self.assertEqual(info["board"], "MMC1")
        self.assertEqual(info["prg_ram"], "8192")
        self.assertEqual(info["region"], "ntsc")

    def test_ines_archaic_flag7_bit2_ignores_bytes_7_to_15(self):
        prg = tagged_banks(1, 16384)
        header = bytes([0x4E, 0x45, 0x53, 0x1A, 1, 0, 0x20, 0x34, 4, 1, 0, 0, 0, 0, 0, 0])
        done = info_cmd(self.write_rom(header + prg))
        self.assertEqual(done.returncode, 0, done.stderr)
        info = dict(parse_info(done.stdout))
        self.assertEqual(info["mapper"], "2")
        self.assertEqual(info["prg_ram"], "8192")
        self.assertEqual(info["region"], "ntsc")

    def test_info_nes2_all_fields(self):
        prg = tagged_banks(1, 16384)
        chr_data = tagged_banks(1, 8192)
        trainer = bytes([i & 0xFF for i in range(512)])
        img = nes2(
            prg,
            chr_data,
            mapper=0x5AB,
            submapper=13,
            battery=True,
            trainer=trainer,
            prg_ram_shift=7,    # 8192
            prg_nvram_shift=10, # 65536
            chr_ram_shift=5,    # 2048
            chr_nvram_shift=6,  # 4096
            timing=3,           # dendy
            four_screen=True,
        )
        done = info_cmd(self.write_rom(img))
        self.assertEqual(done.returncode, 0, done.stderr)
        pairs = parse_info(done.stdout)
        self.assertEqual([k for k, _ in pairs], INFO_KEYS)
        info = dict(pairs)
        self.assertEqual(info["format"], "nes2")
        self.assertEqual(info["mapper"], str(0x5AB))
        self.assertEqual(info["submapper"], "13")
        self.assertEqual(info["board"], "unknown")
        self.assertEqual(info["prg_rom"], "16384")
        self.assertEqual(info["chr_rom"], "8192")
        self.assertEqual(info["prg_ram"], "8192")
        self.assertEqual(info["prg_nvram"], "65536")
        self.assertEqual(info["chr_ram"], "2048")
        self.assertEqual(info["chr_nvram"], "4096")
        self.assertEqual(info["mirroring"], "four-screen")
        self.assertEqual(info["battery"], "yes")
        self.assertEqual(info["trainer"], "yes")
        self.assertEqual(info["region"], "dendy")

    def test_info_nes2_exponent_multiplier_and_regions(self):
        # exp=10, mult=1 (multiplier = 3) -> 1024 * 3 = 3072 bytes PRG
        # exp=9, mult=2 (multiplier = 5) -> 512 * 5 = 2560 bytes CHR
        prg = bytes([i & 0xFF for i in range(3072)])
        chr_data = bytes([(i * 3) & 0xFF for i in range(2560)])
        for timing, expected in [(0, "ntsc"), (1, "pal"), (2, "ntsc"), (3, "dendy")]:
            img = nes2(prg, chr_data, prg_exp=(10, 1), chr_exp=(9, 2), timing=timing)
            done = info_cmd(self.write_rom(img))
            self.assertEqual(done.returncode, 0, done.stderr)
            info = dict(parse_info(done.stdout))
            self.assertEqual(info["prg_rom"], "3072")
            self.assertEqual(info["chr_rom"], "2560")
            self.assertEqual(info["region"], expected)

    def test_refusals(self):
        cases = [
            ("empty", b"", b"16-byte header"),
            ("short", b"NES\x1A\x01\x00", b"16-byte header"),
            ("bad_magic", b"NOPE" + bytes(12), b"not an iNES"),
            ("no_prg", bytes([0x4E, 0x45, 0x53, 0x1A, 0, 0]) + bytes(10), b"no PRG"),
            ("truncated_ines", ines(tagged_banks(1, 16384))[:-1], b"truncated"),
            ("truncated_trainer", bytes([0x4E, 0x45, 0x53, 0x1A, 1, 0, 0x04]) + bytes(9) + bytes(100), b"truncated"),
            (
                "truncated_nes2",
                nes2(tagged_banks(1, 16384), prg_exp=(15, 0))[:-1],
                b"truncated",
            ),
            (
                "nes2_size_overflow",
                bytes([0x4E, 0x45, 0x53, 0x1A, (63 << 2) | 1, 0, 0, 0x08, 0, 0x0F, 0, 0, 0, 0, 0, 0]),
                b"large size",
            ),
            (
                "nes2_invalid_prg_ram_shift",
                nes2(tagged_banks(1, 16384), prg_ram_shift=15),
                b"shift count 15",
            ),
            (
                "nes2_invalid_prg_nvram_shift",
                nes2(tagged_banks(1, 16384), prg_nvram_shift=15),
                b"shift count 15",
            ),
            (
                "nes2_invalid_chr_ram_shift",
                nes2(tagged_banks(1, 16384), chr_ram_shift=15),
                b"shift count 15",
            ),
            (
                "nes2_invalid_chr_nvram_shift",
                nes2(tagged_banks(1, 16384), chr_nvram_shift=15),
                b"shift count 15",
            ),
        ]
        for label, image, expected in cases:
            with self.subTest(label=label):
                done = info_cmd(self.write_rom(image, f"{label}.nes"))
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(expected, done.stderr)

    def test_trainer_loads_at_7000(self):
        trainer = bytes([(i * 7 + 3) & 0xFF for i in range(512)])
        # Even with prg_ram=0 in NES 2.0, trainer must be readable at $7000-$71FF.
        img = nes2(tagged_banks(1, 16384), mapper=0, trainer=trainer)
        out = self.check_cmds(img, ["r 7000", "r 7001", "r 71FF", "r 6FFF"])
        self.assertEqual(out, [f"{trainer[0]:02X}", f"{trainer[1]:02X}", f"{trainer[511]:02X}", "00"])

    # ------------------------------------------------------------------
    # NROM (mapper 0)
    # ------------------------------------------------------------------

    def test_nrom_16k_mirroring_ram_chr_and_zero_chr(self):
        prg = tagged_banks(1, 16384)
        # No CHR ROM and no CHR RAM (NES 2.0) -> reads return 00 without panic.
        img = nes2(prg, mapper=0, prg_ram_shift=0, chr_ram_shift=0)
        out = self.check_cmds(img, [
            "r 6000",
            "r 8000",
            "r C000",
            "r BFFF",
            "r FFFF",
            "pr 0000",
            "pw 0000 55",
            "pr 0000",
        ])
        self.assertEqual(out, [
            "--",
            f"{byte_at(0, 0):02X}",
            f"{byte_at(0, 0):02X}",
            f"{byte_at(0, 0x3FFF):02X}",
            f"{byte_at(0, 0x3FFF):02X}",
            "00",
            "00",
        ])

    def test_nrom_32k_and_four_screen(self):
        prg = tagged_banks(2, 16384)
        img = nes2(prg, mapper=0, prg_ram_shift=7, chr_ram_shift=7, four_screen=True)
        out = self.check_cmds(img, [
            "r 8000",
            "r C000",
            "w 6012 AB",
            "r 6012",
            "pw 0100 42",
            "pr 0100",
            "pw 2000 11",
            "pw 2400 22",
            "pw 2800 33",
            "pw 2C00 44",
            "pr 2000",
            "pr 2400",
            "pr 2800",
            "pr 2C00",
        ])
        self.assertEqual(out, [
            f"{byte_at(0, 0):02X}",
            f"{byte_at(1, 0):02X}",
            "AB",
            "42",
            "11", "22", "33", "44",
        ])

    def test_nametable_horizontal_and_vertical_mirroring(self):
        prg = tagged_banks(1, 16384)
        h_img = nes2(prg, mapper=0, mirroring=0)
        h_out = self.check_cmds(h_img, [
            "pw 2000 AA",
            "pw 2800 BB",
            "pr 2400",
            "pr 2C00",
        ])
        self.assertEqual(h_out, ["AA", "BB"])

        v_img = nes2(prg, mapper=0, mirroring=1)
        v_out = self.check_cmds(v_img, [
            "pw 2000 AA",
            "pw 2400 BB",
            "pr 2800",
            "pr 2C00",
        ])
        self.assertEqual(v_out, ["AA", "BB"])

    # ------------------------------------------------------------------
    # UxROM (mapper 2)
    # ------------------------------------------------------------------

    def test_uxrom_banking_and_bus_conflicts(self):
        prg = bytearray(tagged_banks(4, 16384))
        # At $C000 (last bank, bank 3, offset 0) put 0x01 for bus-conflict testing.
        prg[3 * 16384] = 0x01
        prg = bytes(prg)

        # Submapper 1: no bus conflicts -> writing 0x02 at $C000 selects bank 2.
        img_no_bc = nes2(prg, mapper=2, submapper=1)
        out = self.check_cmds(img_no_bc, [
            "r 8000",
            "r C001",
            "w C000 02",
            "r 8000",
            "w C000 06",  # 6 % 4 == 2
            "r 8010",
        ])
        self.assertEqual(out, [
            f"{byte_at(0, 0):02X}",
            f"{byte_at(3, 1):02X}",
            f"{byte_at(2, 0):02X}",
            f"{byte_at(2, 0x10):02X}",
        ])

        # Submapper 2 (and default 0): AND bus conflicts -> 0x03 & 0x01 = bank 1.
        for sub in (0, 2):
            with self.subTest(submapper=sub):
                img_bc = nes2(prg, mapper=2, submapper=sub)
                out = self.check_cmds(img_bc, [
                    "w C000 03",
                    "r 8000",
                ])
                self.assertEqual(out, [f"{byte_at(1, 0):02X}"])

    # ------------------------------------------------------------------
    # CNROM (mapper 3)
    # ------------------------------------------------------------------

    def test_cnrom_banking_and_bus_conflicts(self):
        prg = bytearray(tagged_banks(2, 16384))
        prg[0] = 0x02  # at $8000
        prg = bytes(prg)
        chr_data = tagged_banks(4, 8192, seed=9)

        img_no_bc = nes2(prg, chr_data, mapper=3, submapper=1)
        out = self.check_cmds(img_no_bc, [
            "pr 0000",
            "w 8000 03",
            "pr 0000",
            "pw 0000 FF",  # CHR ROM is read-only
            "pr 0000",
        ])
        self.assertEqual(out, [
            f"{byte_at(0, 0, seed=9):02X}",
            f"{byte_at(3, 0, seed=9):02X}",
            f"{byte_at(3, 0, seed=9):02X}",
        ])

        # Submapper 0 and 2 both enforce AND bus conflicts: 0x03 & 0x02 = bank 2.
        for sub in (0, 2):
            with self.subTest(submapper=sub):
                img_bc = nes2(prg, chr_data, mapper=3, submapper=sub)
                out = self.check_cmds(img_bc, ["w 8000 03", "pr 0000"])
                self.assertEqual(out, [f"{byte_at(2, 0, seed=9):02X}"])

    # ------------------------------------------------------------------
    # AxROM (mapper 7)
    # ------------------------------------------------------------------

    def test_axrom_banking_mirroring_and_bus_conflicts(self):
        prg = bytearray(tagged_banks(4, 32768))
        prg[0] = 0x01  # at $8000 in bank 0
        prg = bytes(prg)

        # Submapper 0 and 1: no bus conflicts -> 0x12 selects bank 2, upper nametable.
        for sub in (0, 1):
            with self.subTest(submapper=sub):
                img = nes2(prg, mapper=7, submapper=sub, chr_ram_shift=7)
                out = self.check_cmds(img, [
                    "r 8001",
                    "pw 2000 11",
                    "pr 2400",
                    "pr 2C00",
                    "w 8000 12",
                    "r 8001",
                    "pw 2000 22",
                    "pr 2C00",
                    "w 8000 00",
                    "pr 2000",
                ])
                self.assertEqual(out, [
                    f"{byte_at(0, 1):02X}",
                    "11", "11",
                    f"{byte_at(2, 1):02X}",
                    "22",
                    "11",
                ])

        # Submapper 2: AND bus conflicts -> 0x13 & 0x01 = 0x01 (bank 1, lower nametable).
        img_bc = nes2(prg, mapper=7, submapper=2, chr_ram_shift=7)
        out = self.check_cmds(img_bc, [
            "w 8000 13",
            "r 8001",
        ])
        self.assertEqual(out, [f"{byte_at(1, 1):02X}"])

    # ------------------------------------------------------------------
    # MMC1 (mapper 1)
    # ------------------------------------------------------------------

    def test_mmc1_shift_register_modes_mirroring_and_ram(self):
        prg = tagged_banks(8, 16384)
        chr_data = tagged_banks(8, 4096, seed=11)
        img = nes2(prg, chr_data, mapper=1, prg_ram_shift=7)

        cmds = []
        # Default power-on control 0x0C: PRG mode 3 (last bank 7 fixed at $C000).
        cmds.append("r C000")
        # Control = 0x1E (CHR 4K mode=1, PRG mode=3, Vertical mirroring=2)
        cmds += mmc1_write_cmds(0x8000, 0x1E)
        # CHR0 = 3, CHR1 = 5
        cmds += mmc1_write_cmds(0xA000, 3)
        cmds += mmc1_write_cmds(0xC000, 5)
        # PRG = 2 (RAM enabled)
        cmds += mmc1_write_cmds(0xE000, 2)
        cmds += ["r 8000", "r C000", "pr 0000", "pr 1000"]
        # Test vertical mirroring
        cmds += ["pw 2000 AA", "pr 2800"]
        # Switch to PRG mode 2 (0x1B: CHR 4K, PRG mode 2, Horizontal mirroring=3)
        cmds += mmc1_write_cmds(0x8000, 0x1B)
        cmds += ["r 8000", "r C000", "pw 2000 BB", "pr 2400"]
        # Switch to 32K PRG mode 0 and 8K CHR mode 0 (control = 0x00, single-screen lower)
        cmds += mmc1_write_cmds(0x8000, 0x00)
        # PRG = 5 -> ignores bit 0 -> 32K bank 2 (16K banks 4 and 5)
        cmds += mmc1_write_cmds(0xE000, 5)
        # CHR0 = 5 -> ignores bit 0 -> 8K bank 2 (4K banks 4 and 5)
        cmds += mmc1_write_cmds(0xA000, 5)
        cmds += ["r 8000", "r C000", "pr 0000", "pr 1000"]
        # Disable PRG RAM (bit 4 of PRG bank register)
        cmds += ["w 6000 77", "r 6000"]
        cmds += mmc1_write_cmds(0xE000, 0x10)
        cmds += ["r 6000", "w 6000 88"]
        cmds += mmc1_write_cmds(0xE000, 0x00)
        cmds += ["r 6000"]

        out = self.check_cmds(img, cmds)
        self.assertEqual(out, [
            f"{byte_at(7, 0):02X}",
            f"{byte_at(2, 0):02X}",
            f"{byte_at(7, 0):02X}",
            f"{byte_at(3, 0, seed=11):02X}",
            f"{byte_at(5, 0, seed=11):02X}",
            "AA",
            f"{byte_at(0, 0):02X}",
            f"{byte_at(2, 0):02X}",
            "BB",
            f"{byte_at(4, 0):02X}",
            f"{byte_at(5, 0):02X}",
            f"{byte_at(4, 0, seed=11):02X}",
            f"{byte_at(5, 0, seed=11):02X}",
            "77",
            "--",
            "77",
        ])

    def test_mmc1_consecutive_write_and_bit7_reset(self):
        prg = tagged_banks(8, 16384)
        img = nes2(prg, mapper=1)
        cmds = []
        # Write 0b00101 (bank 5) to $E000, but inject a consecutive write of 0 after bit 0.
        # The ignored write must NOT shift in a bit.
        cmds += ["w E000 01", "clk 1", "w E000 00", "clk 2"]  # bit 0 = 1 (0 ignored)
        cmds += ["w E000 00", "clk 2"]                        # bit 1 = 0
        cmds += ["w E000 01", "clk 2"]                        # bit 2 = 1
        cmds += ["w E000 00", "clk 2"]                        # bit 3 = 0
        cmds += ["w E000 00", "clk 2"]                        # bit 4 = 0 -> commits 5
        cmds.append("r 8000")
        # Set control to PRG mode 2 (fixed bank 0 at $8000), then test bit 7 reset
        # on a CONSECUTIVE write (must still reset shift register and force PRG mode 3!).
        cmds += mmc1_write_cmds(0x8000, 0x08)
        cmds.append("r 8000")
        cmds += ["w 8000 00", "clk 1", "w 8000 80", "clk 2"]
        cmds += ["r 8000", "r C000"]

        out = self.check_cmds(img, cmds)
        self.assertEqual(out, [
            f"{byte_at(5, 0):02X}",
            f"{byte_at(0, 0):02X}",
            f"{byte_at(5, 0):02X}",
            f"{byte_at(7, 0):02X}",
        ])

    # ------------------------------------------------------------------
    # MMC3 (mapper 4)
    # ------------------------------------------------------------------

    def test_mmc3_prg_chr_mirroring_and_ram_protect(self):
        prg = tagged_banks(8, 8192)
        chr_data = tagged_banks(16, 1024, seed=21)
        img = nes2(prg, chr_data, mapper=4, prg_ram_shift=7)

        cmds = [
            # R6 = 2, R7 = 5
            "w 8000 06", "w 8001 02",
            "w 8000 07", "w 8001 05",
            # PRG mode 0: $8000=R6(2), $A000=R7(5), $C000=6, $E000=7
            "r 8000", "r A000", "r C000", "r E000",
            # PRG mode 1 ($8000 bit 6): $8000=6, $A000=R7(5), $C000=R6(2), $E000=7
            "w 8000 46",
            "r 8000", "r A000", "r C000", "r E000",
            # CHR: R0=3 (low bit ignored -> 2,3), R1=6 (6,7), R2=8, R3=9, R4=10, R5=11
            "w 8000 00", "w 8001 03",
            "w 8000 01", "w 8001 06",
            "w 8000 02", "w 8001 08",
            "w 8000 03", "w 8001 09",
            "w 8000 04", "w 8001 0A",
            "w 8000 05", "w 8001 0B",
            "pr 0000", "pr 0400", "pr 0800", "pr 0C00",
            "pr 1000", "pr 1400", "pr 1800", "pr 1C00",
            # Invert CHR A12 ($8000 bit 7)
            "w 8000 80",
            "pr 0000", "pr 1000",
            # Dynamic mirroring: vertical (0) then horizontal (1)
            "w A000 00", "pw 2000 12", "pr 2800",
            "w A000 01", "pw 2000 34", "pr 2400",
            # PRG RAM protect: write enabled, write protect, disable
            "w A001 80", "w 6000 AA", "r 6000",
            "w A001 C0", "w 6000 BB", "r 6000",
            "w A001 00", "r 6000",
        ]
        out = self.check_cmds(img, cmds)
        self.assertEqual(out, [
            f"{byte_at(2, 0):02X}", f"{byte_at(5, 0):02X}", f"{byte_at(6, 0):02X}", f"{byte_at(7, 0):02X}",
            f"{byte_at(6, 0):02X}", f"{byte_at(5, 0):02X}", f"{byte_at(2, 0):02X}", f"{byte_at(7, 0):02X}",
            f"{byte_at(2, 0, seed=21):02X}", f"{byte_at(3, 0, seed=21):02X}",
            f"{byte_at(6, 0, seed=21):02X}", f"{byte_at(7, 0, seed=21):02X}",
            f"{byte_at(8, 0, seed=21):02X}", f"{byte_at(9, 0, seed=21):02X}",
            f"{byte_at(10, 0, seed=21):02X}", f"{byte_at(11, 0, seed=21):02X}",
            f"{byte_at(8, 0, seed=21):02X}", f"{byte_at(2, 0, seed=21):02X}",
            "12", "34",
            "AA", "AA", "--",
        ])

    def test_mmc3_irq_counter_and_a12_filter(self):
        img = nes2(tagged_banks(4, 8192), mapper=4)
        cmds = [
            "irq",
            # Latch = 2, reload, enable
            "w C000 02",
            "w C001 00",
            "w E001 00",
            # Filtered pulses (< 3 low cycles) must NOT clock the counter.
            *mmc3_pulse_cmds(low_cycles=1), "irq",
            *mmc3_pulse_cmds(low_cycles=2), "irq",
            # Pulse 1: reloads counter to 2
            *mmc3_pulse_cmds(low_cycles=3), "irq",
            # Pulse 2: decrements to 1
            *mmc3_pulse_cmds(low_cycles=3), "irq",
            # Pulse 3: decrements to 0 -> IRQ asserted!
            *mmc3_pulse_cmds(low_cycles=3), "irq",
            # Acknowledge & disable via $E000
            "w E000 00", "irq",
            # Latch = 0 on default SharpB revision fires on every clock.
            "w C000 00", "w C001 00", "w E001 00",
            *mmc3_pulse_cmds(low_cycles=3), "irq",
            "w E000 00", "w E001 00",
            *mmc3_pulse_cmds(low_cycles=3), "irq",
        ]
        out = self.check_cmds(img, cmds)
        self.assertEqual(out, ["0", "0", "0", "0", "0", "1", "0", "1", "1"])

    # ------------------------------------------------------------------
    # Robustness (no crashes / signals on malformed inputs)
    # ------------------------------------------------------------------

    def test_robustness_truncations_bitflips_and_random_commands(self):
        rng = random.Random(0xC417)
        valid_roms = [
            ines(tagged_banks(1, 16384), mapper=0),
            nes2(tagged_banks(4, 16384), tagged_banks(4, 4096), mapper=1, prg_ram_shift=7),
            nes2(tagged_banks(4, 16384), mapper=2, submapper=2),
            nes2(tagged_banks(2, 16384), tagged_banks(4, 8192), mapper=3, submapper=2),
            nes2(tagged_banks(4, 8192), tagged_banks(8, 1024), mapper=4, prg_ram_shift=7),
            nes2(tagged_banks(2, 32768), mapper=7, submapper=2, chr_ram_shift=7),
        ]

        # Random truncations and bit flips fed to `ratnes info` and `cartcheck`.
        for idx in range(40):
            base = bytearray(rng.choice(valid_roms))
            if idx % 2 == 0:
                cut = rng.randint(0, len(base))
                mutated = bytes(base[:cut])
            else:
                flips = rng.randint(1, 6)
                for _ in range(flips):
                    pos = rng.randint(0, len(base) - 1)
                    base[pos] ^= 1 << rng.randint(0, 7)
                mutated = bytes(base)
            path = self.write_rom(mutated, f"fuzz_{idx}.nes")
            done = info_cmd(path)
            self.assertGreaterEqual(done.returncode, 0, f"info died with signal on fuzz_{idx}")
            done_cc = run_cartcheck(path, "r 8000\npr 0000\nclk 3\nirq\n")
            self.assertGreaterEqual(done_cc.returncode, 0, f"cartcheck died with signal on fuzz_{idx}")

        # Random valid + garbage command streams fed to `cartcheck`.
        tokens = [
            b"r", b"w", b"pr", b"pw", b"pa", b"clk", b"irq",
            b"0000", b"6000", b"7FFF", b"8000", b"FFFF", b"0x1000", b"$C001",
            b"FF", b"00", b"100000000", b"999999999999999999999",
            b"ZZZZ", b"#comment", b"\xff\xfe\x00", b"",
        ]
        stream = bytearray()
        for _ in range(300):
            line_len = rng.randint(0, 6)
            stream += b" ".join(rng.choice(tokens) for _ in range(line_len)) + b"\n"

        for idx, rom in enumerate(valid_roms):
            path = self.write_rom(rom, f"cmdfuzz_{idx}.nes")
            done = run_cartcheck(path, bytes(stream))
            self.assertEqual(done.returncode, 0, f"cartcheck failed on cmdfuzz_{idx}: {done.stderr}")


if __name__ == "__main__":
    unittest.main()
