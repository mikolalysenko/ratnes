"""Tests for Konami VRC2 and VRC4 (mappers 21, 22, 23, 25 and their submappers).

Hardware references:
- https://www.nesdev.org/wiki/VRC2_and_VRC4
- https://www.nesdev.org/wiki/VRC_IRQ
- https://www.nesdev.org/wiki/NES_2.0_submappers
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import byte_at, info_cmd, nes2, parse_info, run_cartcheck, tagged_banks
from harness import STATECHECK, ines


def _make_vrc24_prg(num_8k_banks):
    """Build `num_8k_banks` 8 KiB PRG banks with a tag at offset 0x0100 and reset
    vector pointing to a `JMP $8000` loop in the last bank for `statecheck`."""
    out = bytearray()
    for bank in range(num_8k_banks):
        buf = bytearray(tagged_banks(1, 8192, seed=bank + 1))
        buf[0x0000:0x0003] = bytes([0x4C, 0x00, 0x80])
        buf[0x0100] = (0xA0 + bank) & 0xFF
        if bank == num_8k_banks - 1:
            buf[0x1FFC] = 0x00
            buf[0x1FFD] = 0x80
        out.extend(buf)
    return bytes(out)


class Vrc24Tests(unittest.TestCase):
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

    def test_info_board_names(self):
        prg = _make_vrc24_prg(4)
        for mapper, expected in ((21, "VRC2/VRC4"), (22, "VRC2a"), (23, "VRC2/VRC4"), (25, "VRC2/VRC4")):
            with self.subTest(mapper=mapper):
                img = nes2(prg, mapper=mapper)
                info = dict(parse_info(info_cmd(self.write_rom(img, f"m{mapper}.nes")).stdout))
                self.assertEqual(info["mapper"], str(mapper))
                self.assertEqual(info["board"], expected)

    def test_vrc2a_chr_right_shift_prg_mirroring_and_microwire(self):
        # Mapper 22 = VRC2a: A0=A1, A1=A0, CHR bank right-shifted by 1.
        # 8 x 8 KiB PRG, 128 x 1 KiB CHR, 0 PRG RAM (exercises microwire latch).
        prg = _make_vrc24_prg(8)
        chr_data = tagged_banks(128, 1024, seed=3)
        img = nes2(prg, chr_data=chr_data, mapper=22, prg_ram_shift=0)

        # For VRC2a: offset 0 = $B000, offset 1 = $B002 (A0=A1), offset 2 = $B001 (A1=A0),
        # offset 3 = $B003. CHR bank 1 uses offset 2 (lo) and offset 3 (hi).
        # Writing lo = 0x0A, hi = 0x05 -> raw = 0x5A = 90 -> shifted >> 1 = 45.
        # Writing lo = 0x0B, hi = 0x05 -> raw = 0x5B = 91 -> shifted >> 1 = 45 (LSB ignored).
        out = self.check_cmds(img, [
            # Fixed last two PRG banks at $C000 (bank 6) and $E000 (bank 7).
            "r C100", "r E100",
            # Switch PRG0 ($8000) to 3, PRG1 ($A000) to 5.
            "w 8000 03", "w A000 05",
            "r 8100", "r A100",
            # CHR bank 0 ($0000): lo at $B000 = 0x06, hi at $B002 = 0x02 -> raw 0x26 -> bank 19.
            "w B000 06", "w B002 02", "pr 0000",
            # CHR bank 1 ($0400): lo at $B001 = 0x0A, hi at $B003 = 0x05 -> raw 0x5A -> bank 45.
            "w B001 0A", "w B003 05", "pr 0400",
            # LSB ignored on VRC2a: raw 0x5B -> still bank 45.
            "w B001 0B", "pr 0400",
            # VRC2 ignores bit 1 of mirroring ($9000): value 2 -> 2 & 1 = 0 (Vertical: $2000==$2800).
            "w 9000 02", "pw 2000 11", "pw 2400 22", "pr 2800", "pr 2C00",
            # Value 3 -> 3 & 1 = 1 (Horizontal: $2000==$2400).
            "w 9000 03", "pw 2000 33", "pw 2800 44", "pr 2400", "pr 2C00",
            # VRC2 has no IRQ and no PRG swap ($9002 ignored).
            "w 9001 02", "r 8100", "r C100",
            "w F000 0F", "w F002 0F", "w F001 06", "clk 5", "irq",
            # Board 351618 has the pin that would read an EEPROM at ground, so the latch behind
            # $6000-$6FFF shows 0, with open bus on the other seven lines: the high byte of the
            # address, which an instruction fetches last. $7000-$7FFF is open bus.
            # https://www.nesdev.org/wiki/VRC2_and_VRC4
            "r 6000", "w 6000 01", "r 6000", "r 6FFF", "w 6123 FE", "r 6000", "r 6FFF", "r 7000",
        ])
        self.assertEqual(out, [
            "A6", "A7",
            "A3", "A5",
            f"{byte_at(19, 0, seed=3):02X}",
            f"{byte_at(45, 0, seed=3):02X}",
            f"{byte_at(45, 0, seed=3):02X}",
            "11", "22",
            "33", "44",
            "A3", "A6",
            "0",
            "60", "60", "6E", "60", "6E", "--",
        ])

    def test_vrc2_microwire_latch_by_board(self):
        """Contra (Japan) and Ganbare Goemon 2 read back what they wrote: "both LDA $6100 and LDA $6000
        will return $60|latch". On 351948, which is mapper 25, the chip doesn't answer at $6000.
        https://www.nesdev.org/wiki/VRC2_and_VRC4"""
        prg = _make_vrc24_prg(8)
        cmds = ["r 6000", "w 6000 01", "r 6000", "r 6100", "r 6FFF", "w 6123 FE", "r 6000", "r 6FFF", "r 7000"]
        for mapper, want in ((23, ["60", "61", "61", "6F", "60", "6E", "--"]), (25, ["--"] * 7)):
            with self.subTest(mapper=mapper):
                img = nes2(prg, chr_data=bytes(8192), mapper=mapper, submapper=3)
                self.assertEqual(self.check_cmds(img, cmds), want)

    def test_vrc4_prg_swap_wram_mirroring_and_9bit_chr(self):
        # Mapper 23 submapper 1 = VRC4f (A0=A0, A1=A1).
        # 16 x 8 KiB PRG, 304 x 1 KiB CHR (>256 to pin 9-bit CHR; multiple of 8 KiB), 2 KiB PRG RAM,
        # which is the size that the enable bit works on.
        prg = _make_vrc24_prg(16)
        chr_data = tagged_banks(304, 1024, seed=7)
        img = nes2(prg, chr_data=chr_data, mapper=23, submapper=1, prg_ram_shift=5)

        out = self.check_cmds(img, [
            # NES 2.0 VRC4 starts with PRG RAM disabled -> open bus.
            "r 6000", "w 6000 5A", "r 6000",
            # Enable PRG RAM ($9002 bit 0) and PRG swap ($9002 bit 1).
            "w 8000 04", "w A000 09",
            "r 8100", "r A100", "r C100", "r E100",
            "w 9002 03",
            "r 8100", "r A100", "r C100", "r E100",
            # PRG RAM now readable/writable.
            "w 6000 5A", "r 6000",
            # Disable PRG RAM while keeping swap=0.
            "w 9002 00", "r 6000", "r 8100", "r C100",
            # 9-bit CHR bank 7 ($1C00) via $E002 (lo) and $E003 (hi):
            # lo = 0x05, hi = 0x11 -> bank = (0x11 << 4) | 0x05 = 277.
            "w E002 05", "w E003 11", "pr 1C00",
            # VRC4 4-way mirroring: 2 = SingleLower, 3 = SingleUpper.
            "pw 2000 AA", "pw 2400 BB",
            "w 9000 02", "pr 2000", "pr 2400", "pr 2800", "pr 2C00",
            "w 9000 03", "pr 2000", "pr 2400", "pr 2800", "pr 2C00",
        ])
        self.assertEqual(out, [
            "--", "--",
            "A4", "A9", "AE", "AF",
            "AE", "A9", "A4", "AF",
            "5A",
            "--", "A4", "AE",
            f"{byte_at(277, 0, seed=7):02X}",
            "AA", "AA", "AA", "AA",
            "BB", "BB", "BB", "BB",
        ])

    def test_vrc4_irq_cycle_and_scanline_modes(self):
        # Mapper 23 submapper 1 = VRC4f (offset 0=$F000, 1=$F001, 2=$F002, 3=$F003).
        prg = _make_vrc24_prg(4)
        img = nes2(prg, mapper=23, submapper=1)

        # Cycle mode (M=1): latch = 0xFD -> counts FD -> FE -> FF -> reload FD + IRQ (3 clocks).
        # With A=1, E=1 (0x07), acknowledging via $F003 clears IRQ and keeps it enabled.
        # Then set A=0, E=1 (0x06): after firing and acking, IRQ stops.
        out_cycle = self.check_cmds(img, [
            "w F000 0D", "w F001 0F",   # latch = 0xFD
            "w F002 07",                # M=1, E=1, A=1 -> counter = 0xFD
            "clk 2", "irq",             # counter = 0xFF, no IRQ yet
            "clk 1", "irq",             # FF -> reload FD, IRQ asserted
            "w F003 00", "irq",         # ack clears IRQ, A=1 keeps enabled
            "clk 2", "irq",
            "clk 1", "irq",             # fires again after 3 cycles
            # One-shot: M=1, E=1, A=0 (0x06), latch = 0xFE (2 cycles to fire).
            "w F000 0E", "w F001 0F",
            "w F002 06",
            "clk 2", "irq",             # fires
            "w F003 00", "irq",         # ack clears IRQ and disables (A=0)
            "clk 10", "irq",            # stays 0
        ])
        self.assertEqual(out_cycle, ["0", "1", "0", "0", "1", "1", "0", "0"])

        # Scanline prescaler mode (M=0): exact 114, 114, 113 CPU-cycle sequence.
        # Latch = 0xFD (3 scanline clocks to fire = 114 + 114 + 113 = 341 cycles!).
        # First check 1 scanline (latch 0xFF): 113 cycles -> 0, +1 (114) -> 1.
        # Then check 3 scanlines (latch 0xFD): 340 cycles -> 0, +1 (341) -> 1.
        out_scan = self.check_cmds(img, [
            "w F000 0F", "w F001 0F",   # latch = 0xFF (1 prescaler tick to fire)
            "w F002 02",                # M=0, E=1, A=0
            "clk 113", "irq",
            "clk 1", "irq",             # fires on cycle 114
            "w F000 0D", "w F001 0F",   # latch = 0xFD (3 ticks: 114 + 114 + 113 = 341)
            "w F002 02",
            "clk 340", "irq",
            "clk 1", "irq",             # fires on exact cycle 341
        ])
        self.assertEqual(out_scan, ["0", "1", "0", "1"])

    def test_all_vrc24_submapper_address_wirings(self):
        # Verify each submapper decodes CHR bank 0 hi (offset 1) and bank 1 lo (offset 2)
        # at its exact PCB address lines, and VRC4 variants support IRQ while VRC2 does not.
        prg = _make_vrc24_prg(4)
        chr_data = tagged_banks(64, 1024, seed=11)

        # (mapper, submapper, addr_off1, addr_off2, is_vrc4)
        cases = [
            (21, 1, 0xB002, 0xB004, True),    # VRC4a: A0=A1, A1=A2
            (21, 2, 0xB040, 0xB080, True),    # VRC4c: A0=A6, A1=A7
            (21, 0, 0xB040, 0xB004, True),    # M21Compat: VRC4a | VRC4c
            (23, 1, 0xB001, 0xB002, True),    # VRC4f: A0=A0, A1=A1
            (23, 2, 0xB004, 0xB008, True),    # VRC4e: A0=A2, A1=A3
            (23, 3, 0xB001, 0xB002, False),   # VRC2b: A0=A0, A1=A1
            (23, 0, 0xB004, 0xB002, True),    # M23Compat: VRC4f | VRC4e
            (25, 1, 0xB002, 0xB001, True),    # VRC4b: A0=A1, A1=A0
            (25, 2, 0xB008, 0xB004, True),    # VRC4d: A0=A3, A1=A2
            (25, 3, 0xB002, 0xB001, False),   # VRC2c: A0=A1, A1=A0
            (25, 0, 0xB008, 0xB001, True),    # M25Compat: VRC4b | VRC4d
        ]
        for mapper, sub, off1, off2, is_vrc4 in cases:
            with self.subTest(mapper=mapper, submapper=sub):
                img = nes2(prg, chr_data=chr_data, mapper=mapper, submapper=sub)
                # Write CHR0 lo=3 at $B000, CHR0 hi=2 at off1 -> bank 0x23 = 35.
                # Write CHR1 lo=7 at off2 -> bank 7.
                # Test IRQ at $F000 | (off2 & 0xFF): offset 2 is IRQ control.
                irq_ctrl = 0xF000 | (off2 & 0xFF)
                irq_lo = 0xF000
                irq_hi = 0xF000 | (off1 & 0xFF)
                out = self.check_cmds(img, [
                    "w B000 03",
                    f"w {off1:04X} 02",
                    f"w {off2:04X} 07",
                    "pr 0000",
                    "pr 0400",
                    f"w {irq_lo:04X} 0F",
                    f"w {irq_hi:04X} 0F",
                    f"w {irq_ctrl:04X} 06",
                    "clk 1",
                    "irq",
                ])
                self.assertEqual(out, [
                    f"{byte_at(35, 0, seed=11):02X}",
                    f"{byte_at(7, 0, seed=11):02X}",
                    "1" if is_vrc4 else "0",
                ])

    def test_vrc24_ines_default_prg_ram_enabled_and_savestate_roundtrip(self):
        prg = _make_vrc24_prg(4)
        chr_data = tagged_banks(16, 1024, seed=13)
        # Plain iNES 1.0 mapper 23 defaults PRG RAM enabled so VRC2 games work.
        img_ines = ines(prg, chr_data=chr_data, mapper=23)
        out = self.check_cmds(img_ines, ["w 6000 77", "r 6000"])
        self.assertEqual(out, ["77"])

        for name, img in (
            ("vrc2a.nes", nes2(prg, chr_data=chr_data, mapper=22)),
            ("vrc4f.nes", nes2(prg, chr_data=chr_data, mapper=23, submapper=1, prg_ram_shift=7)),
        ):
            with self.subTest(rom=name):
                path = self.write_rom(img, name)
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, text=True)
                self.assertEqual(done.returncode, 0, done.stderr)

    def test_vrc4_prg_ram_of_2k_is_switched_and_of_8k_is_not(self):
        """The VRC4 decodes $6000-$6FFF for its RAM, with an enable bit in $9002. "Boards that bypass the VRC4's own
        signal and map the 8 KiB PRG RAM by its own have the bit nonfunctional."
        https://www.nesdev.org/wiki/VRC2_and_VRC4"""
        prg = _make_vrc24_prg(4)
        cmds = [
            "w 9008 01", "w 6123 5A", "r 6123", "r 6923", "r 7123",
            "w 7123 A5", "r 6123",
            "w 9008 00", "r 6123", "w 6123 11",
            "w 9008 01", "r 6123",
        ]
        # Mapper 23, submapper 2 (VRC4e): its A2 and A3 are the chip's two register lines.
        for shift, expected in (
            (5, ["5A", "5A", "--", "5A", "--", "5A"]),
            (7, ["5A", "00", "00", "5A", "5A", "11"]),
        ):
            with self.subTest(size=64 << shift):
                img = nes2(prg, mapper=23, submapper=2, prg_ram_shift=shift)
                self.assertEqual(self.check_cmds(img, cmds), expected)


if __name__ == "__main__":
    unittest.main()
