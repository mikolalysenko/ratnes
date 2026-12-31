"""Tests for iNES/NES 2.0 parsing, `ratnes info`, all six boards, and fuzz robustness."""
import os
import random
import tempfile
import unittest

from cart_helpers import byte_at, info_cmd, nes2, parse_info, run_cartcheck, tagged_banks
from harness import ines, ratnes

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
    "experimental",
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

    def test_nes2_size_check_falls_back_to_ines(self):
        # https://www.nesdev.org/wiki/INES#Variant_comparison
        # If byte 7 & $0C == $08, but the NES 2.0 size including byte 9 exceeds
        # the actual image length, treat the image as archaic iNES instead of
        # failing with Truncated.
        prg = tagged_banks(1, 16384)
        header = bytes([
            0x4E, 0x45, 0x53, 0x1A,
            1, 0,
            0x10,  # mapper 1 low nibble, horizontal
            0x28,  # & 0x0C == 0x08 (looks like NES 2.0), upper nibble 2 ignored on fallback
            0,
            0x01,  # NES 2.0 PRG MSB = 1 -> 257 * 16 KiB > image length
            0, 0, 0, 0, 0, 0,
        ])
        done = info_cmd(self.write_rom(header + prg, "ines_fallback.nes"))
        self.assertEqual(done.returncode, 0, done.stderr)
        info = dict(parse_info(done.stdout))
        self.assertEqual(info["format"], "ines")
        self.assertEqual(info["mapper"], "1")
        self.assertEqual(info["prg_rom"], "16384")
        self.assertEqual(info["chr_rom"], "0")

    def test_ines_without_prg_whose_length_leaves_8_kib(self):
        # iNES 1.0 can't say 8 KiB, so such a file has 0 units of PRG ROM:
        # https://www.nesdev.org/wiki/NROM (Galaxian)
        prg = bytearray(b"\xEA" * 8192)
        # LDA #$5A; STA $00; JMP $E004
        prg[:7] = bytes([0xA9, 0x5A, 0x85, 0x00, 0x4C, 0x04, 0xE0])
        prg[0x1FFA:] = bytes([0x00, 0xE0] * 3)
        for flags6, chr_units, sizes in (
            (0x01, 1, ("8192", "0", "0")),
            (0x02, 2, ("0", "8192", "0")),
            (0x00, 0, ("8192", "0", "8192")),
        ):
            header = bytes([0x4E, 0x45, 0x53, 0x1A, 0, chr_units, flags6]) + bytes(9)
            path = self.write_rom(header + bytes(prg) + bytes(chr_units * 8192), "small.nes")
            done = info_cmd(path)
            self.assertEqual(done.returncode, 0, done.stderr)
            info = dict(parse_info(done.stdout))
            self.assertEqual(info["format"], "ines")
            self.assertEqual(info["prg_rom"], "8192")
            self.assertEqual(info["chr_rom"], str(chr_units * 8192))
            self.assertEqual((info["prg_ram"], info["prg_nvram"], info["chr_ram"]), sizes)
            # The CPU sees the 8 KiB four times, the vectors at the end of each.
            done = ratnes("run", path, "--cycles", "1000", "--peek", "0000")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertIn(b"5A", done.stdout)

    def test_ines_without_prg_of_another_length_is_refused(self):
        plain = [0x4E, 0x45, 0x53, 0x1A, 0, 1, 0, 0]
        rest = bytes(16384)
        for name, data in (
            ("short", bytes(plain) + bytes(8) + rest[:-1]),
            ("long", bytes(plain) + bytes(8) + rest + b"\x00"),
            ("trainer", bytes(plain[:6] + [0x04, 0]) + bytes(8) + bytes(512) + rest),
            ("byte_15", bytes(plain) + bytes(7) + b"\x01" + rest),
            ("nes2", bytes(plain[:7] + [0x08]) + bytes(8) + rest),
        ):
            done = info_cmd(self.write_rom(data, "refused.nes"))
            self.assertNotEqual(done.returncode, 0, name)
            self.assertIn(b"no PRG", done.stderr, name)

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

    def test_every_ram_shift_count_is_a_size(self):
        # "If the shift count is non-zero, the actual size is 64 << shift count": the page keeps no
        # value back, so 15 is 2 MiB. https://www.nesdev.org/wiki/NES_2.0#Header
        prg = tagged_banks(1, 16384)
        for field in ("prg_ram", "prg_nvram", "chr_ram", "chr_nvram"):
            for shift in range(16):
                with self.subTest(field=field, shift=shift):
                    done = info_cmd(self.write_rom(nes2(prg, **{field + "_shift": shift})))
                    self.assertEqual(done.returncode, 0, done.stderr)
                    info = dict(parse_info(done.stdout))
                    self.assertEqual(info[field], str(64 << shift if shift else 0))
        # A board that wires 8 KiB of it, the first of 256 such pages.
        out = self.check_cmds(nes2(prg, prg_ram_shift=15), ["w 6000 12", "w 7FFF 34", "r 6000", "r 7FFF"])
        self.assertEqual(out, ["12", "34"])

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
                "nes2_size_overflow_then_ines",       # 253 banks of 16 KiB
                bytes([0x4E, 0x45, 0x53, 0x1A, (63 << 2) | 1, 0, 0, 0x08, 0, 0x0F, 0, 0, 0, 0, 0, 0]),
                b"truncated",
            ),
        ]
        for label, image, expected in cases:
            with self.subTest(label=label):
                done = info_cmd(self.write_rom(image, f"{label}.nes"))
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(expected, done.stderr)

    def test_nes2_size_that_no_number_holds(self):
        """2^63 * 3 bytes exceed the image as well, so the header is an iNES one, and what follows the ROM nobody's.
        https://www.nesdev.org/wiki/INES#Variant_comparison"""
        header = bytes([0x4E, 0x45, 0x53, 0x1A, (63 << 2) | 1, 0, 0x10, 0x28, 0, 0x0F, 0, 0, 0, 0, 3, 0])
        image = header + bytes(range(256)) * (253 * 64)
        done = info_cmd(self.write_rom(image + b"more", "overflow.nes"))
        self.assertEqual(done.returncode, 0, done.stderr)
        info = dict(parse_info(done.stdout))
        self.assertEqual((info["format"], info["mapper"], info["prg_rom"]), ("ines", "1", str(253 * 16384)))

    def test_a_low_trainer_is_not_at_7000_too(self):
        """https://www.nesdev.org/wiki/INES_Mapper_017"""
        trainer = bytes(range(1, 256)) * 3
        for submapper, at in ((0, 0x7000), (1, 0x5D00), (2, 0x5E00), (3, 0x5F00)):
            img = nes2(tagged_banks(8, 16384), mapper=17, submapper=submapper, trainer=trainer[:512], prg_ram_shift=9)
            out = self.check_cmds(img, [f"r {at + 0x120:04X}", "r 7120"])
            self.assertEqual(out, [f"{trainer[0x120]:02X}", f"{trainer[0x120]:02X}" if at == 0x7000 else "00"], submapper)

    def test_trainer_loads_at_7000(self):
        trainer = bytes([(i * 7 + 3) & 0xFF for i in range(512)])
        # Even with prg_ram=0 in NES 2.0, trainer must be readable at $7000-$71FF.
        img = nes2(tagged_banks(1, 16384), mapper=0, trainer=trainer)
        out = self.check_cmds(img, ["r 7000", "r 7001", "r 71FF", "r 6FFF"])
        self.assertEqual(out, [f"{trainer[0]:02X}", f"{trainer[1]:02X}", f"{trainer[511]:02X}", "00"])

    def test_trainer_fallback_expands_prg_ram_to_8k(self):
        trainer = bytes([(i * 11 + 5) & 0xFF for i in range(512)])
        prg = tagged_banks(1, 16384)
        # prg_ram_shift=0 (0 bytes) and prg_ram_shift=6 (4096 bytes, < 0x1200)
        # both trigger the 8 KiB fallback.
        for shift in (0, 6, 7):
            with self.subTest(prg_ram_shift=shift):
                img = nes2(prg, mapper=0, trainer=trainer, prg_ram_shift=shift)
                out = self.check_cmds(img, [
                    "r 6000", "r 6FFF", "r 7000", "r 7001", "r 71FF", "r 7200", "r 7FFF",
                    # Prove PRG RAM does not wrap at 4 KiB (0x1000).
                    "w 6000 AA", "w 61FF BB", "w 6200 CC",
                    "r 6000", "r 7000", "r 71FF", "r 7200",
                ])
                self.assertEqual(out, [
                    "00", "00",
                    f"{trainer[0]:02X}", f"{trainer[1]:02X}", f"{trainer[511]:02X}",
                    "00", "00",
                    "AA", f"{trainer[0]:02X}", f"{trainer[511]:02X}", "00",
                ])

    def test_ines_default_prg_ram_present_and_zero_init(self):
        img = ines(tagged_banks(1, 16384), mapper=0, flags6=0x00)
        out = self.check_cmds(img, [
            "r 6000", "r 7FFF",
            "w 6000 5A", "w 7FFF A5",
            "r 6000", "r 7FFF",
        ])
        self.assertEqual(out, ["00", "00", "5A", "A5"])

    def test_four_screen_vram_zero_init_mirror_and_override(self):
        prg = tagged_banks(2, 16384)
        # mirroring=1 with four_screen=True: four-screen must win and start zeroed.
        img = nes2(prg, mapper=0, mirroring=1, prg_ram_shift=7, chr_ram_shift=7, four_screen=True)
        out = self.check_cmds(img, [
            "r 6000", "pr 0000",
            "pr 2000", "pr 2400", "pr 2800", "pr 2C00",
            "pw 2000 11", "pw 2400 22", "pw 2800 33", "pw 2C00 44",
            "pr 2000", "pr 2400", "pr 2800", "pr 2C00",
            # $3000-$3EFF mirrors $2000-$2EFF via `addr & 0x0FFF`.
            "pr 3000", "pr 3400", "pr 3800", "pr 3C00",
        ])
        self.assertEqual(out, [
            "00", "00",
            "00", "00", "00", "00",
            "11", "22", "33", "44",
            "11", "22", "33", "44",
        ])

        # AxROM single-screen register writes must not override four-screen VRAM.
        ax_img = nes2(tagged_banks(2, 32768), mapper=7, chr_ram_shift=7, four_screen=True)
        ax_out = self.check_cmds(ax_img, [
            "pw 2000 1A", "pw 2400 2B", "pw 2800 3C", "pw 2C00 4D",
            "w 8000 10",
            "pr 2000", "pr 2400", "pr 2800", "pr 2C00",
        ])
        self.assertEqual(ax_out, ["1A", "2B", "3C", "4D"])

    def test_unsupported_and_supported_mappers(self):
        prg = tagged_banks(1, 16384)
        for mapper in (98, 124, 247):
            with self.subTest(fmt="ines", mapper=mapper):
                flags6 = (mapper & 0x0F) << 4
                header = bytes([0x4E, 0x45, 0x53, 0x1A, 1, 0, flags6, mapper & 0xF0]) + bytes(8)
                done = run_cartcheck(self.write_rom(header + prg, f"ines_m{mapper}.nes"), "r 8000\n")
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(f"unsupported mapper {mapper}".encode("ascii"), done.stderr)
        for mapper in (98, 247, 0x5AB):
            with self.subTest(fmt="nes2", mapper=mapper):
                img = nes2(prg, mapper=mapper)
                done = run_cartcheck(self.write_rom(img, f"nes2_m{mapper}.nes"), "r 8000\n")
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(f"unsupported mapper {mapper}".encode("ascii"), done.stderr)
        for mapper in (0, 1, 2, 3, 4, 5, 7, 9, 10, 11, 13, 21, 22, 23, 25, 34, 66, 69, 71):
            with self.subTest(supported=mapper):
                img = nes2(tagged_banks(2, 16384), mapper=mapper)
                done = run_cartcheck(self.write_rom(img, f"ok_m{mapper}.nes"), "irq\n")
                self.assertEqual(done.returncode, 0, done.stderr)

    # ------------------------------------------------------------------
    # NROM (mapper 0)
    # ------------------------------------------------------------------

    def test_nrom_16k_mirroring_ram_chr_and_zero_chr(self):
        prg = tagged_banks(1, 16384)
        # No CHR ROM and no CHR RAM (NES 2.0): the data pins keep the low byte of the address.
        # https://www.nesdev.org/wiki/Open_bus_behavior#PPU_open_bus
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
            "pr 1234",
            "pr 0FFF",
        ])
        self.assertEqual(out, [
            "--",
            f"{byte_at(0, 0):02X}",
            f"{byte_at(0, 0):02X}",
            f"{byte_at(0, 0x3FFF):02X}",
            f"{byte_at(0, 0x3FFF):02X}",
            "00",
            "00",
            "34",
            "FF",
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

        # Bit 3 only counts on a cartridge with 512 KiB. https://www.nesdev.org/wiki/AxROM#Variants
        for banks, bank in ((16, 10), (8, 2), (4, 2)):
            with self.subTest(banks=banks):
                img = nes2(tagged_banks(banks, 32768), mapper=7, chr_ram_shift=7)
                self.assertEqual(self.check_cmds(img, ["w 8000 0A", "r 8001"]), [f"{byte_at(bank, 1):02X}"])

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
        # Disable PRG RAM (bit 4 of PRG bank register). Advance 2 cycles after
        # PRG RAM writes because `cartcheck`'s `r` does not clock M2 and MMC1
        # filters consecutive writes after any cartridge write (issue #23 #9).
        cmds += ["w 6000 77", "r 6000", "clk 2"]
        cmds += mmc1_write_cmds(0xE000, 0x10)
        cmds += ["r 6000", "w 6000 88", "clk 2"]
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

    def test_mmc1_surom_512k_outer_bank(self):
        # 512 KiB PRG (SUROM / SXROM): chr_bank0 bit 4 ($A000-$BFFF) drives PRG A18
        # across all PRG banking modes, including the fixed bank.
        # https://www.nesdev.org/wiki/MMC1
        # https://www.nesdev.org/wiki/SxROM
        prg = tagged_banks(32, 16384)
        img = nes2(prg, mapper=1, chr_ram_shift=7)
        cmds = []
        # Default power-on control 0x0C (PRG mode 3), chr_bank0 = 0 (lower 256 KiB half).
        cmds += mmc1_write_cmds(0xE000, 3)
        cmds += ["r 8000", "r C000"]  # banks 3, 15
        # Set chr_bank0 bit 4 (0x10): switches outer bank to upper 256 KiB half.
        cmds += mmc1_write_cmds(0xA000, 0x10)
        cmds += ["r 8000", "r C000"]  # banks 19, 31
        # PRG mode 2 (fix first 16 KiB of active 256 KiB half at $8000, switch $C000).
        cmds += mmc1_write_cmds(0x8000, 0x08)
        cmds += ["r 8000", "r C000"]  # banks 16, 19
        cmds += mmc1_write_cmds(0xA000, 0x00)
        cmds += ["r 8000", "r C000"]  # banks 0, 3
        # PRG mode 0 (32 KiB switching) with prg_bank = 4 (32 KiB bank 2 -> 16K 4/5 or 20/21).
        cmds += mmc1_write_cmds(0x8000, 0x00)
        cmds += mmc1_write_cmds(0xE000, 4)
        cmds += ["r 8000", "r C000"]  # banks 4, 5
        cmds += mmc1_write_cmds(0xA000, 0x10)
        cmds += ["r 8000", "r C000"]  # banks 20, 21

        out = self.check_cmds(img, cmds)
        self.assertEqual(out, [
            f"{byte_at(3, 0):02X}",
            f"{byte_at(15, 0):02X}",
            f"{byte_at(19, 0):02X}",
            f"{byte_at(31, 0):02X}",
            f"{byte_at(16, 0):02X}",
            f"{byte_at(19, 0):02X}",
            f"{byte_at(0, 0):02X}",
            f"{byte_at(3, 0):02X}",
            f"{byte_at(4, 0):02X}",
            f"{byte_at(5, 0):02X}",
            f"{byte_at(20, 0):02X}",
            f"{byte_at(21, 0):02X}",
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
            # A12 low for fewer than three falls of M2 must NOT clock the counter:
            # https://www.nesdev.org/wiki/MMC3#IRQ_Specifics
            *mmc3_pulse_cmds(low_cycles=1), "irq",
            *mmc3_pulse_cmds(low_cycles=2), "irq",
            *mmc3_pulse_cmds(low_cycles=2), "irq",
            # Pulse 1, after three: reloads counter to 2
            *mmc3_pulse_cmds(low_cycles=3), "irq",
            # Pulse 2: decrements to 1
            *mmc3_pulse_cmds(low_cycles=4), "irq",
            # Pulse 3: decrements to 0 -> IRQ asserted!
            *mmc3_pulse_cmds(low_cycles=4), "irq",
            # Acknowledge & disable via $E000
            "w E000 00", "irq",
            # Latch = 0 on default SharpB revision fires on every clock.
            "w C000 00", "w C001 00", "w E001 00",
            *mmc3_pulse_cmds(low_cycles=4), "irq",
            "w E000 00", "w E001 00",
            *mmc3_pulse_cmds(low_cycles=4), "irq",
        ]
        out = self.check_cmds(img, cmds)
        self.assertEqual(out, ["0", "0", "0", "0", "0", "0", "1", "0", "1", "1"])

    def test_mmc3_alt_revision_zero_reload(self):
        # NES 2.0 mapper 4 submapper 4 selects Sharp MMC3A / NEC MMC3 ("alt").
        img = nes2(tagged_banks(4, 8192), mapper=4, submapper=4)
        cmds = [
            "w C000 00", "w C001 00", "w E001 00",
            # Reload to 0 after explicit $C001 clear MUST fire IRQ.
            *mmc3_pulse_cmds(low_cycles=4), "irq",
            # Natural reload from counter 0 -> 0 MUST NOT fire IRQ.
            "w E000 00", "w E001 00",
            *mmc3_pulse_cmds(low_cycles=4), "irq",
            # Explicit $C001 followed by clock reloading 0 MUST fire IRQ again.
            "w C001 00",
            *mmc3_pulse_cmds(low_cycles=4), "irq",
        ]
        out = self.check_cmds(img, cmds)
        self.assertEqual(out, ["1", "0", "1"])

    def test_mmc6_ram_protection_and_irq(self):
        # NES 2.0 mapper 4 submapper 1 selects MMC6 with 1 KiB internal RAM
        # (shift count 5 = 1024 bytes).
        img = nes2(tagged_banks(4, 8192), mapper=4, submapper=1, prg_ram_shift=5)
        cmds = [
            # Power-on: PRG RAM disabled -> $6000 and $7000-$7FFF are open bus.
            "r 6000", "r 7000", "r 7200",
            # $A001 writes are ignored while $8000 bit 5 is 0.
            "w A001 F0", "r 7000", "r 7200",
            # Enable PRG RAM via $8000 bit 5; $A001 is still 0 -> open bus.
            "w 8000 20", "r 7000", "r 7200",
            # Enable lower half read+write ($30): $7000 writable, $7200 reads 00, $6000 open bus.
            "w A001 30", "w 7000 5A", "w 7200 A5", "r 6000", "r 7000", "r 7200", "r 7400",
            # Switch to lower read-only ($20): writes ignored.
            "w A001 20", "w 7000 99", "r 7000",
            # Enable upper half read+write ($C0): $7200 writable, $7000 reads 00.
            "w A001 C0", "w 7200 3C", "r 7000", "r 7200", "r 7600",
            # Enable both halves read-only ($A0): both retain their values.
            "w A001 A0", "w 7000 11", "w 7200 22", "r 7000", "r 7200",
            # Disabling via $8000 clears $A001 to 0.
            "w 8000 00", "r 7000", "w 8000 20", "r 7000",
            # MMC6 uses SharpB IRQ behaviour: latch 0 fires on every clock.
            "w C000 00", "w C001 00", "w E001 00",
            *mmc3_pulse_cmds(low_cycles=4), "irq",
            "w E000 00", "w E001 00",
            *mmc3_pulse_cmds(low_cycles=4), "irq",
        ]
        out = self.check_cmds(img, cmds)
        self.assertEqual(out, [
            "--", "--", "--",
            "--", "--",
            "--", "--",
            "--", "5A", "00", "5A",
            "5A",
            "00", "3C", "3C",
            "5A", "3C",
            "--", "--",
            "1", "1",
        ])

    def test_mmc3_cli_board_revision_override_and_submapper_precedence(self):
        # Small mapper 4 ROM that toggles A12 via $2006 to test zero-reload IRQ:
        # writes 0 to $0000 after $C001 reload and 0/1 to $0001 after a natural
        # zero reload (0 = no IRQ, 1 = IRQ), then reports status $00 via --blargg.
        def build_mmc3_zero_reload_rom(use_nes2=False, submapper=0):
            code = bytearray()
            def sta(addr, val):
                code.extend((0xA9, val, 0x8D, addr & 0xFF, (addr >> 8) & 0xFF))
            def wait_vbl():
                # BIT $2002; BPL -5
                code.extend((0x2C, 0x02, 0x20, 0x10, 0xFB))
            def toggle_a12():
                sta(0x2006, 0x00)
                sta(0x2006, 0x00)
                sta(0x2006, 0x10)
                sta(0x2006, 0x00)
            def irq_flag_to_a():
                # Clears I with CLI, waits three NOPs, returns 1 if IRQ ran else 0.
                code.extend((0xA9, 0x00, 0x85, 0x10))        # $10 = 0
                code.extend((0x58, 0xEA, 0xEA, 0xEA, 0x78))  # CLI; NOP; NOP; NOP; SEI
                code.extend((0xA5, 0x10))                    # LDA $10

            code.extend((0x78, 0xD8, 0xA2, 0xFF, 0x9A))  # SEI; CLD; LDX #$FF; TXS
            sta(0x4017, 0x40)                            # disable APU frame IRQ
            # Wait past PPU warmup so $2006 writes are not ignored.
            code.extend((0x2C, 0x02, 0x20))              # BIT $2002 (clear stale VBL)
            wait_vbl()
            wait_vbl()
            code.extend((0x2C, 0x02, 0x20))              # reset PPU address latch
            sta(0xA001, 0x80)                            # enable PRG RAM
            sta(0x6000, 0x80)
            sta(0x6001, 0xDE); sta(0x6002, 0xB0); sta(0x6003, 0x61)
            # Test 1: reload counter to 1, set latch = 0, clock to 0 (IRQ must fire).
            sta(0xC000, 0x01); sta(0xC001, 0x00); sta(0xE001, 0x00)
            toggle_a12()                                 # reload to 1
            sta(0xC000, 0x00)
            toggle_a12()                                 # dec 1 -> 0 (fires)
            irq_flag_to_a()
            code.extend((0xD0, 0x08))                    # BNE +8 (to Test 2)
            sta(0x6000, 0x03)                            # 5 bytes: fail 03 if Test 1 missed
            spin1 = 0x8000 + len(code)
            code.extend((0x4C, spin1 & 0xFF, (spin1 >> 8) & 0xFF))  # 3 bytes
            # Test 2: natural reload 0 -> 0. SharpB fires (1), Alt does not (0).
            sta(0xE001, 0x00)
            toggle_a12()
            irq_flag_to_a()
            # Return status 0x02 if natural reload fired (SharpB), 0x01 if clear (Alt).
            code.extend((0x18, 0x69, 0x01))              # CLC; ADC #1
            code.extend((0x8D, 0x00, 0x60))              # STA $6000
            spin = 0x8000 + len(code)
            code.extend((0x4C, spin & 0xFF, (spin >> 8) & 0xFF))

            # IRQ handler at $8200: set $10 = 1 and disable/ack MMC3 IRQ.
            irq_addr = 0x8200
            irq_code = bytes([
                0x48,                   # PHA
                0xA9, 0x01, 0x85, 0x10, # $10 = 1
                0x8D, 0x00, 0xE0,       # STA $E000 (ack + disable)
                0x68,                   # PLA
                0x40,                   # RTI
            ])
            prg = bytearray(b"\xEA" * 16384)
            prg[:len(code)] = code
            prg[0x0200:0x0200 + len(irq_code)] = irq_code
            prg[0x3FFA] = 0x00; prg[0x3FFB] = 0x80     # NMI
            prg[0x3FFC] = 0x00; prg[0x3FFD] = 0x80     # RESET
            prg[0x3FFE] = irq_addr & 0xFF; prg[0x3FFF] = (irq_addr >> 8) & 0xFF
            if use_nes2:
                return nes2(prg, mapper=4, submapper=submapper, prg_ram_shift=7)
            return ines(prg, mapper=4)

        from harness import ratnes
        ines_path = self.write_rom(build_mmc3_zero_reload_rom(use_nes2=False), "zr_ines.nes")
        # Default (SharpB) -> status 02
        d_def = ratnes("run", ines_path, "--blargg", "--cycles", 200000)
        self.assertTrue(d_def.stdout.startswith(b"status: 02\n"), d_def.stdout)
        # Explicit sharp-b -> status 02
        d_b = ratnes("run", ines_path, "--blargg", "--board-revision", "sharp-b", "--cycles", 200000)
        self.assertTrue(d_b.stdout.startswith(b"status: 02\n"), d_b.stdout)
        # Explicit alt -> status 01
        d_alt = ratnes("run", ines_path, "--blargg", "--board-revision", "alt", "--cycles", 200000)
        self.assertTrue(d_alt.stdout.startswith(b"status: 01\n"), d_alt.stdout)
        # Invalid revision refused
        d_bad = ratnes("run", ines_path, "--blargg", "--board-revision", "bogus", "--cycles", 200000)
        self.assertNotEqual(d_bad.returncode, 0)
        # NES 2.0 submapper 4 wins over --board-revision sharp-b
        sub4_path = self.write_rom(build_mmc3_zero_reload_rom(use_nes2=True, submapper=4), "zr_sub4.nes")
        d_sub4 = ratnes("run", sub4_path, "--blargg", "--board-revision", "sharp-b", "--cycles", 200000)
        self.assertTrue(d_sub4.stdout.startswith(b"status: 01\n"), d_sub4.stdout)

    # ------------------------------------------------------------------
    # Non-power-of-two bank counts and ROMs shorter than one bank
    # ------------------------------------------------------------------

    def test_bank_offset_non_power_of_two_and_short_rom(self):
        # 1. Non-power-of-two bank counts with bank numbers above the number of banks.
        # UxROM (16 KiB PRG banks): 3 banks (48 KiB), banks 3, 5, 7 wrap mod 3.
        ux_prg = tagged_banks(3, 16384)
        ux_img = nes2(ux_prg, mapper=2, submapper=1)
        ux_out = self.check_cmds(ux_img, [
            "r 8000", "r BFFF", "r C000", "r FFFF",
            "w 8000 02", "r 8000", "r BFFF",
            "w 8000 03", "r 8000", "r BFFF",
            "w 8000 05", "r 8000", "r 9234",
            "w 8000 07", "r 8000", "r BFFF",
        ], "uxrom_3banks.nes")
        self.assertEqual(ux_out, [
            f"{byte_at(0, 0):02X}", f"{byte_at(0, 0x3FFF):02X}",
            f"{byte_at(2, 0):02X}", f"{byte_at(2, 0x3FFF):02X}",
            f"{byte_at(2, 0):02X}", f"{byte_at(2, 0x3FFF):02X}",
            f"{byte_at(0, 0):02X}", f"{byte_at(0, 0x3FFF):02X}",
            f"{byte_at(2, 0):02X}", f"{byte_at(2, 0x1234):02X}",
            f"{byte_at(1, 0):02X}", f"{byte_at(1, 0x3FFF):02X}",
        ])

        # CNROM (8 KiB CHR banks): 3 CHR banks (24 KiB), banks 3, 4, 5 wrap mod 3.
        cn_chr = tagged_banks(3, 8192, seed=17)
        cn_img = nes2(tagged_banks(1, 16384), cn_chr, mapper=3, submapper=1)
        cn_out = self.check_cmds(cn_img, [
            "pr 0000", "pr 1FFF",
            "w 8000 02", "pr 0000", "pr 1FFF",
            "w 8000 03", "pr 0000", "pr 1FFF",
            "w 8000 04", "pr 0000", "pr 1234",
            "w 8000 05", "pr 0000", "pr 1FFF",
        ], "cnrom_3banks.nes")
        self.assertEqual(cn_out, [
            f"{byte_at(0, 0, seed=17):02X}", f"{byte_at(0, 0x1FFF, seed=17):02X}",
            f"{byte_at(2, 0, seed=17):02X}", f"{byte_at(2, 0x1FFF, seed=17):02X}",
            f"{byte_at(0, 0, seed=17):02X}", f"{byte_at(0, 0x1FFF, seed=17):02X}",
            f"{byte_at(1, 0, seed=17):02X}", f"{byte_at(1, 0x1234, seed=17):02X}",
            f"{byte_at(2, 0, seed=17):02X}", f"{byte_at(2, 0x1FFF, seed=17):02X}",
        ])

        # MMC3 (8 KiB PRG, 1 KiB CHR): 3 PRG banks (24 KiB) and 5 CHR banks (5 KiB).
        m3_prg = tagged_banks(3, 8192)
        m3_chr = tagged_banks(5, 1024, seed=23)
        m3_img = nes2(m3_prg, m3_chr, mapper=4, prg_exp=(13, 1), chr_exp=(10, 2))
        m3_out = self.check_cmds(m3_img, [
            "w 8000 06", "w 8001 03",  # R6 = 3 -> 3 % 3 == 0
            "w 8000 07", "w 8001 05",  # R7 = 5 -> 5 % 3 == 2
            "r 8000", "r 9FFF", "r A000", "r BFFF", "r C000", "r E000",
            "w 8000 06", "w 8001 07",  # R6 = 7 -> 7 % 3 == 1
            "r 8000",
            "w 8000 02", "w 8001 05",  # R2 = 5 -> 5 % 5 == 0
            "w 8000 03", "w 8001 07",  # R3 = 7 -> 7 % 5 == 2
            "w 8000 04", "w 8001 09",  # R4 = 9 -> 9 % 5 == 4
            "pr 1000", "pr 13FF", "pr 1400", "pr 1800", "pr 1BFF",
        ], "mmc3_3x5.nes")
        self.assertEqual(m3_out, [
            f"{byte_at(0, 0):02X}", f"{byte_at(0, 0x1FFF):02X}",
            f"{byte_at(2, 0):02X}", f"{byte_at(2, 0x1FFF):02X}",
            f"{byte_at(1, 0):02X}", f"{byte_at(2, 0):02X}",
            f"{byte_at(1, 0):02X}",
            f"{byte_at(0, 0, seed=23):02X}", f"{byte_at(0, 0x3FF, seed=23):02X}",
            f"{byte_at(2, 0, seed=23):02X}",
            f"{byte_at(4, 0, seed=23):02X}", f"{byte_at(4, 0x3FF, seed=23):02X}",
        ])

        # 2. ROM shorter than one bank (`len / bank_size == 0` -> `addr % len`).
        # AxROM (32 KiB PRG bank) with 16 KiB PRG.
        short16 = tagged_banks(1, 16384, seed=3)
        ax_short = nes2(short16, mapper=7, submapper=1, chr_ram_shift=7)
        ax_out = self.check_cmds(ax_short, [
            "r 8000", "r BFFF", "r C000", "r FFFF",
            "w 8000 03", "r 8000", "r 9234", "r C000", "r D234",
        ], "axrom_16k.nes")
        self.assertEqual(ax_out, [
            f"{short16[0]:02X}", f"{short16[0x3FFF]:02X}",
            f"{short16[0]:02X}", f"{short16[0x3FFF]:02X}",
            f"{short16[0]:02X}", f"{short16[0x1234]:02X}",
            f"{short16[0]:02X}", f"{short16[0x1234]:02X}",
        ])

        # UxROM (16 KiB PRG bank) with 4 KiB PRG.
        short4 = tagged_banks(1, 4096, seed=7)
        ux_short = nes2(short4, mapper=2, submapper=1, prg_exp=(12, 0))
        ux_short_out = self.check_cmds(ux_short, [
            "w 8000 05", "r 8000", "r 8FFF", "r 9000", "r C123", "r FFFF",
        ], "uxrom_4k.nes")
        self.assertEqual(ux_short_out, [
            f"{short4[0]:02X}", f"{short4[0xFFF]:02X}", f"{short4[0]:02X}",
            f"{short4[0x123]:02X}", f"{short4[0xFFF]:02X}",
        ])

        # MMC3 (8 KiB PRG bank, 1 KiB CHR bank) with 4 KiB PRG and 512 B CHR.
        short512 = tagged_banks(1, 512, seed=13)
        m3_short = nes2(short4, short512, mapper=4, prg_exp=(12, 0), chr_exp=(9, 0))
        m3_short_out = self.check_cmds(m3_short, [
            "w 8000 06", "w 8001 03",
            "w 8000 07", "w 8001 05",
            "w 8000 02", "w 8001 07",
            "r 8000", "r 9123", "r AFFF", "r E456",
            "pr 1000", "pr 11FF", "pr 1200", "pr 13AB",
        ], "mmc3_4k_512b.nes")
        self.assertEqual(m3_short_out, [
            f"{short4[0]:02X}", f"{short4[0x123]:02X}", f"{short4[0xFFF]:02X}", f"{short4[0x456]:02X}",
            f"{short512[0]:02X}", f"{short512[0x1FF]:02X}", f"{short512[0]:02X}", f"{short512[0x1AB]:02X}",
        ])

        # CNROM (8 KiB CHR bank) with 4 KiB CHR.
        cn_short = nes2(short16, short4, mapper=3, submapper=1, chr_exp=(12, 0))
        cn_short_out = self.check_cmds(cn_short, [
            "w 8000 02", "pr 0000", "pr 0FFF", "pr 1000", "pr 1234",
        ], "cnrom_4k.nes")
        self.assertEqual(cn_short_out, [
            f"{short4[0]:02X}", f"{short4[0xFFF]:02X}", f"{short4[0]:02X}", f"{short4[0x234]:02X}",
        ])

    def test_bank_offset_blocks_match_cycles(self):
        """Compare blocks against single cycles (--coverage) on a 3-bank UxROM with 4 KiB
        PRG RAM and on a 4 KiB PRG / 4 KiB CHR UxROM, covering non-power-of-two bank wraps,
        banks == 0, and both the 8 KiB fast path and 4 KiB fallback of quick::pages::find."""
        def parse_peeks(stdout):
            peeks = {}
            for line in stdout.decode("utf-8", errors="replace").splitlines():
                if line.startswith("peek "):
                    addr, val = line[5:].split("=", 1)
                    peeks[addr] = int(val, 16)
            return peeks

        def check_both(image, name, peek_addrs, expected):
            rom_path = self.write_rom(image, name)
            blk_state = os.path.join(self.dir.name, name + ".blk.state")
            cyc_state = os.path.join(self.dir.name, name + ".cyc.state")
            cov_path = os.path.join(self.dir.name, name + ".cov")
            common = ["--frames", "4", "--hash-every", "1", "--peek", ",".join(peek_addrs)]
            blk = ratnes("run", rom_path, "--save-state", blk_state, *common)
            self.assertEqual(blk.returncode, 0, blk.stderr)
            cyc = ratnes("run", rom_path, "--save-state", cyc_state, "--coverage", cov_path, *common)
            self.assertEqual(cyc.returncode, 0, cyc.stderr)
            self.assertEqual(blk.stdout, cyc.stdout, name)
            with open(blk_state, "rb") as f1, open(cyc_state, "rb") as f2:
                self.assertEqual(f1.read(), f2.read(), name)
            peeks = parse_peeks(blk.stdout)
            self.assertEqual([peeks[a] for a in peek_addrs], expected, name)

        # Case 1: 3-bank (48 KiB) UxROM + 4 KiB PRG RAM (prg_ram_shift=6).
        prg3 = bytearray(b"\xEA" * (3 * 16384))
        prg3[0x0000] = 0x11; prg3[0x1000] = 0x12
        prg3[0x4000] = 0x21; prg3[0x5000] = 0x22
        prg3[0x8000] = 0x31; prg3[0x9000] = 0x32
        code3 = bytearray()
        code3.extend((0x78, 0xD8, 0xA2, 0xFF, 0x9A))        # SEI; CLD; LDX #$FF; TXS
        code3.extend((0xA9, 0x40, 0x8D, 0x17, 0x40))        # LDA #$40; STA $4017
        code3.extend((0xA9, 0xA5, 0x8D, 0x00, 0x60))        # LDA #$A5; STA $6000
        code3.extend((0xAD, 0x00, 0x70, 0x85, 0x00))        # LDA $7000; STA $00 (4K RAM mirror)
        code3.extend((0xA2, 0x00))                          # LDX #$00
        loop3 = 0xC010 + len(code3)
        code3.extend((0x8E, 0x00, 0xC0))                    # STX $C000 (bank = X)
        code3.extend((0xAD, 0x00, 0x80, 0x95, 0x01))        # LDA $8000; STA $01,X
        code3.extend((0xAD, 0x00, 0x90, 0x95, 0x07))        # LDA $9000; STA $07,X
        code3.extend((0xE8, 0xE0, 0x06))                    # INX; CPX #$06
        rel3 = loop3 - (0xC010 + len(code3) + 2)
        code3.extend((0xD0, rel3 & 0xFF))                   # BNE loop3
        code3.extend((0x2C, 0x02, 0x20))                    # BIT $2002
        code3.extend((0x2C, 0x02, 0x20, 0x10, 0xFB))        # wait VBL 1
        code3.extend((0x2C, 0x02, 0x20, 0x10, 0xFB))        # wait VBL 2
        code3.extend((0xA9, 0x08, 0x8D, 0x01, 0x20))        # LDA #$08; STA $2001
        spin3 = 0xC010 + len(code3)
        code3.extend((0x4C, spin3 & 0xFF, (spin3 >> 8) & 0xFF))
        prg3[0x8010:0x8010 + len(code3)] = code3
        prg3[0xBFFA:0xC000] = bytes([0x10, 0xC0] * 3)
        img3 = nes2(bytes(prg3), mapper=2, submapper=1, prg_ram_shift=6, chr_ram_shift=7)
        check_both(
            img3,
            "uxrom_3banks_run.nes",
            [f"{i:04X}" for i in range(13)],
            [0xA5, 0x11, 0x21, 0x31, 0x11, 0x21, 0x31, 0x12, 0x22, 0x32, 0x12, 0x22, 0x32],
        )

        # Case 2: 4 KiB PRG + 4 KiB CHR UxROM (shorter than one bank on both PRG and CHR).
        prg4 = bytearray(b"\xEA" * 4096)
        prg4[0x0000] = 0x5C
        prg4[0x0123] = 0x7E
        code4 = bytearray()
        code4.extend((0x78, 0xD8, 0xA2, 0xFF, 0x9A))        # SEI; CLD; LDX #$FF; TXS
        code4.extend((0xA9, 0x40, 0x8D, 0x17, 0x40))        # LDA #$40; STA $4017
        code4.extend((0xA9, 0x05, 0x8D, 0x00, 0x80))        # LDA #$05; STA $8000 (bank 5, banks == 0)
        code4.extend((0xAD, 0x00, 0x80, 0x85, 0x00))        # LDA $8000; STA $00 -> 0x5C
        code4.extend((0xAD, 0x00, 0x90, 0x85, 0x01))        # LDA $9000; STA $01 -> 0x5C
        code4.extend((0xAD, 0x23, 0xB1, 0x85, 0x02))        # LDA $B123; STA $02 -> 0x7E
        code4.extend((0x2C, 0x02, 0x20))                    # BIT $2002
        code4.extend((0x2C, 0x02, 0x20, 0x10, 0xFB))        # wait VBL 1
        code4.extend((0x2C, 0x02, 0x20, 0x10, 0xFB))        # wait VBL 2
        code4.extend((0xA9, 0x08, 0x8D, 0x01, 0x20))        # LDA #$08; STA $2001
        spin4 = 0xF010 + len(code4)
        code4.extend((0x4C, spin4 & 0xFF, (spin4 >> 8) & 0xFF))
        prg4[0x0010:0x0010 + len(code4)] = code4
        prg4[0x0FFA:0x1000] = bytes([0x10, 0xF0] * 3)
        chr4 = tagged_banks(1, 4096, seed=31)
        img4 = nes2(bytes(prg4), chr4, mapper=2, submapper=1, prg_exp=(12, 0), chr_exp=(12, 0))
        check_both(
            img4,
            "uxrom_4k_run.nes",
            ["0000", "0001", "0002"],
            [0x5C, 0x5C, 0x7E],
        )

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
