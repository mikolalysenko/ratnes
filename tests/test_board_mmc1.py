"""Tests for MMC1 (mapper 1) review findings (issue #23):
- item 9: consecutive-cycle write filter triggered by prior cartridge writes
  outside $8000-$FFFF ($6000-$7FFF PRG RAM, even when disabled, and $4020-$5FFF)
  https://www.nesdev.org/wiki/MMC1#Consecutive-cycle_writes
- item 1: SOROM (16 KiB PRG RAM, bit 3), SZROM (16 KiB PRG RAM + large CHR, bit 4),
  SUROM (512 KiB PRG ROM, bit 4 as A18), and SXROM (32 KiB PRG RAM, bits 2-3 +
  512 KiB PRG ROM, bit 4 as A18)
  https://www.nesdev.org/wiki/MMC1#SOROM,_SUROM_and_SXROM
  https://www.nesdev.org/wiki/MMC1#SZROM
"""
import os
import tempfile
import unittest

from cart_helpers import byte_at, nes2, run_cartcheck, tagged_banks


def mmc1_write_cmds(addr, value):
    """Shift a 5-bit `value` into MMC1 at `addr`, spaced by 2 CPU cycles."""
    lines = []
    for bit in range(5):
        lines.append(f"w {addr:04X} {(value >> bit) & 1:02X}")
        lines.append("clk 2")
    return lines


class Mmc1BoardTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write_rom(self, image, name="mmc1.nes"):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as out:
            out.write(image)
        return path

    def check_cmds(self, image, cmds, name="mmc1.nes"):
        path = self.write_rom(image, name)
        if isinstance(cmds, list):
            cmds = "\n".join(cmds) + "\n"
        done = run_cartcheck(path, cmds)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").splitlines()

    def test_consecutive_write_after_non_rom_write_is_ignored(self):
        # Prior write to $6000 (PRG RAM enabled), $6000 (PRG RAM disabled), or
        # $4020 (expansion area) must trigger the consecutive-cycle write filter
        # on the next cycle's serial write to $8000-$FFFF, while bit 7 reset
        # must still take effect.
        prg = tagged_banks(8, 16384)
        img = nes2(prg, mapper=1, prg_ram_shift=7)  # 8 KiB PRG RAM
        cmds = []
        # 1) Write to $6000 (RAM enabled) -> next cycle write to $E000 ignored.
        #    If ignored properly, the 5 accepted bits shift in bank 5 (0b00101).
        cmds += ["w 6000 AA", "clk 1", "w E000 01", "clk 2"]  # ignored
        cmds += mmc1_write_cmds(0xE000, 0x05)
        cmds.append("r 8000")
        # 2) Write to $4020 -> next cycle write to $E000 ignored.
        cmds += ["w 4020 00", "clk 1", "w E000 01", "clk 2"]  # ignored
        cmds += mmc1_write_cmds(0xE000, 0x03)
        cmds.append("r 8000")
        # 3) Write to $6000 -> next cycle write $80 to $8000 resets shift reg
        #    and sets PRG mode 3 (even though consecutive).
        cmds += mmc1_write_cmds(0x8000, 0x08)  # PRG mode 2 (bank 0 at $8000)
        cmds.append("r 8000")
        cmds += ["w 6000 BB", "clk 1", "w 8000 80", "clk 2"]  # reset still fires
        cmds += ["r 8000", "r C000"]
        # 4) Write to $6000 when PRG RAM is disabled (bit 4 of $E000 = 1) still
        #    filters the following cycle's write to $E000.
        cmds += mmc1_write_cmds(0xE000, 0x12)  # bank 2, RAM disabled
        cmds += ["w 6000 CC", "clk 1", "w E000 01", "clk 2"]  # ignored
        cmds += mmc1_write_cmds(0xE000, 0x04)  # bank 4, RAM enabled
        cmds.append("r 8000")
        # 5) Normal spacing after $6000 (clk 2) is accepted.
        cmds += ["w 6000 DD", "clk 2"]
        cmds += mmc1_write_cmds(0xE000, 0x06)
        cmds.append("r 8000")

        out = self.check_cmds(img, cmds)
        self.assertEqual(out, [
            f"{byte_at(5, 0):02X}",
            f"{byte_at(3, 0):02X}",
            f"{byte_at(0, 0):02X}",
            f"{byte_at(3, 0):02X}",
            f"{byte_at(7, 0):02X}",
            f"{byte_at(4, 0):02X}",
            f"{byte_at(6, 0):02X}",
        ])

    def test_sorom_16k_prg_ram_bit3(self):
        # SOROM: 16 KiB PRG RAM (shift 8), 8 KiB CHR RAM (shift 7).
        # Bit 3 (0x08) of CHR bank 0 selects the 8 KiB PRG RAM bank.
        prg = tagged_banks(16, 16384)
        img = nes2(prg, mapper=1, prg_ram_shift=8, chr_ram_shift=7)
        cmds = []
        cmds += mmc1_write_cmds(0xA000, 0x00)  # RAM bank 0
        cmds += ["w 6000 11", "r 6000", "clk 2"]
        cmds += mmc1_write_cmds(0xA000, 0x08)  # RAM bank 1 (bit 3)
        cmds += ["r 6000", "w 6000 22", "r 6000", "clk 2"]
        cmds += mmc1_write_cmds(0xA000, 0x00)  # back to RAM bank 0
        cmds += ["r 6000"]
        # Other bits (bit 2, bit 4) must not switch banks on SOROM.
        cmds += mmc1_write_cmds(0xA000, 0x04)
        cmds += ["r 6000"]
        cmds += mmc1_write_cmds(0xA000, 0x10)
        cmds += ["r 6000"]
        cmds += mmc1_write_cmds(0xA000, 0x0C)  # bit 3 | bit 2 -> RAM bank 1
        cmds += ["r 6000"]

        out = self.check_cmds(img, cmds)
        self.assertEqual(out, ["11", "00", "22", "11", "11", "11", "22"])

    def test_szrom_16k_prg_ram_bit4_with_large_chr(self):
        # SZROM: 16 KiB PRG RAM (shift 8) + 64 KiB CHR ROM (> 8 KiB).
        # Bit 4 (0x10) of CHR bank 0 selects the 8 KiB PRG RAM bank;
        # bit 3 selects CHR ROM instead.
        prg = tagged_banks(16, 16384)
        chr_data = tagged_banks(16, 4096, seed=31)
        img = nes2(prg, chr_data, mapper=1, prg_ram_shift=8)
        cmds = []
        cmds += mmc1_write_cmds(0x8000, 0x1E)  # 4K CHR, PRG mode 3
        cmds += mmc1_write_cmds(0xA000, 0x00)  # CHR bank 0, RAM bank 0
        cmds += ["w 6000 AA", "pr 0000", "clk 2"]
        cmds += mmc1_write_cmds(0xA000, 0x08)  # CHR bank 8, still RAM bank 0
        cmds += ["r 6000", "pr 0000"]
        cmds += mmc1_write_cmds(0xA000, 0x10)  # CHR bank 0 (wrapped mod 16), RAM bank 1
        cmds += ["r 6000", "w 6000 BB", "pr 0000", "clk 2"]
        cmds += mmc1_write_cmds(0xA000, 0x00)  # back to RAM bank 0
        cmds += ["r 6000"]

        out = self.check_cmds(img, cmds)
        self.assertEqual(out, [
            f"{byte_at(0, 0, seed=31):02X}",
            "AA",
            f"{byte_at(8, 0, seed=31):02X}",
            "00",
            f"{byte_at(0, 0, seed=31):02X}",
            "AA",
        ])

    def test_surom_512k_prg_all_modes(self):
        # SUROM: 512 KiB PRG ROM (32 * 16 KiB banks), 8 KiB PRG RAM, 8 KiB CHR RAM.
        # Bit 4 (0x10) of CHR bank 0 drives PRG-ROM A18 (outer 256 KiB half).
        prg = tagged_banks(32, 16384)
        img = nes2(prg, mapper=1, prg_ram_shift=7, chr_ram_shift=7)
        cmds = []
        # PRG mode 3 (fix last bank of selected 256 KiB half at $C000):
        cmds += mmc1_write_cmds(0x8000, 0x0C)
        cmds += mmc1_write_cmds(0xE000, 0x02)
        cmds += mmc1_write_cmds(0xA000, 0x00)  # outer = 0 -> banks 2, 15
        cmds += ["r 8000", "r C000"]
        cmds += mmc1_write_cmds(0xA000, 0x10)  # outer = 16 -> banks 18, 31
        cmds += ["r 8000", "r C000"]
        # PRG mode 2 (fix first bank of selected 256 KiB half at $8000):
        cmds += mmc1_write_cmds(0x8000, 0x08)
        cmds += mmc1_write_cmds(0xA000, 0x00)  # outer = 0 -> banks 0, 2
        cmds += ["r 8000", "r C000"]
        cmds += mmc1_write_cmds(0xA000, 0x10)  # outer = 16 -> banks 16, 18
        cmds += ["r 8000", "r C000"]
        # PRG mode 0 (32 KiB switching):
        cmds += mmc1_write_cmds(0x8000, 0x00)
        cmds += mmc1_write_cmds(0xE000, 0x05)  # 32K bank 2 within outer half (4, 5 / 20, 21)
        cmds += mmc1_write_cmds(0xA000, 0x00)
        cmds += ["r 8000", "r C000"]
        cmds += mmc1_write_cmds(0xA000, 0x10)
        cmds += ["r 8000", "r C000"]

        out = self.check_cmds(img, cmds)
        self.assertEqual(out, [
            f"{byte_at(2, 0):02X}", f"{byte_at(15, 0):02X}",
            f"{byte_at(18, 0):02X}", f"{byte_at(31, 0):02X}",
            f"{byte_at(0, 0):02X}", f"{byte_at(2, 0):02X}",
            f"{byte_at(16, 0):02X}", f"{byte_at(18, 0):02X}",
            f"{byte_at(4, 0):02X}", f"{byte_at(5, 0):02X}",
            f"{byte_at(20, 0):02X}", f"{byte_at(21, 0):02X}",
        ])

    def test_sxrom_32k_prg_ram_and_512k_prg(self):
        # SXROM: 512 KiB PRG ROM + 32 KiB PRG RAM (shift 9) + 8 KiB CHR RAM.
        # Bit 2 = PRG-RAM A13, Bit 3 = PRG-RAM A14, Bit 4 = PRG-ROM A18.
        prg = tagged_banks(32, 16384)
        img = nes2(prg, mapper=1, prg_ram_shift=9, chr_ram_shift=7)
        cmds = []
        # Write unique bytes to all four 8 KiB PRG RAM banks.
        for ram_bank, val in ((0, 0xA0), (1, 0xB1), (2, 0xC2), (3, 0xD3)):
            cmds += mmc1_write_cmds(0xA000, ram_bank << 2)
            cmds += [f"w 6000 {val:02X}", "clk 2"]
        # Read them back in reverse order.
        for ram_bank in (3, 2, 1, 0):
            cmds += mmc1_write_cmds(0xA000, ram_bank << 2)
            cmds.append("r 6000")
        # Set bit 4 (PRG-ROM A18) together with RAM bank 2 (bit 3): value = 0x18.
        cmds += mmc1_write_cmds(0xE000, 0x03)
        cmds += mmc1_write_cmds(0xA000, 0x18)
        cmds += ["r 6000", "r 8000", "r C000"]

        out = self.check_cmds(img, cmds)
        self.assertEqual(out, [
            "D3", "C2", "B1", "A0",
            "C2", f"{byte_at(19, 0):02X}", f"{byte_at(31, 0):02X}",
        ])

    def test_serial_port_and_bit7(self):
        # https://www.nesdev.org/wiki/MMC1#Load_register_($8000-$FFFF)
        image = nes2(tagged_banks(8, 16384), tagged_banks(8, 4096, seed=11), mapper=1)
        # Of the five addresses only the last one selects the register: bank 5, sent through all four.
        cmds = []
        for addr, bit in ((0x8000, 1), (0xA000, 0), (0xC000, 1), (0x9FFF, 0), (0xE000, 0)):
            cmds += [f"w {addr:04X} {bit:02X}", "clk 2"]
        cmds.append("r 8000")
        # A write with bit 7 set empties the port in the middle of a load: it takes five more for bank 2.
        cmds += ["w E000 01", "clk 2"] * 3 + ["w E000 80", "clk 2"]
        cmds += mmc1_write_cmds(0xE000, 2) + ["r 8000"]
        want = [byte_at(5, 0), byte_at(2, 0)]
        # It selects PRG mode 3, and the CHR mode (bit 4) and the mirroring (bits 0 and 1) stay.
        cmds += mmc1_write_cmds(0xA000, 2) + mmc1_write_cmds(0xC000, 5)
        for control, chr_banks, same, other in ((0x12, (2, 5), "2800", "2400"), (0x03, (2, 3), "2400", "2800")):
            cmds += mmc1_write_cmds(0x8000, control) + ["r C000", "w 8000 80", "clk 2", "r 8000", "r C000"]
            cmds += ["pr 0000", "pr 1000", "pw 2000 AA", f"pw {other} BB", f"pr {same}"]
            want += [byte_at(3, 0), byte_at(2, 0), byte_at(7, 0), *(byte_at(b, 0, seed=11) for b in chr_banks), 0xAA]
        self.assertEqual(self.check_cmds(image, cmds), [f"{b:02X}" for b in want])

    # The banks at $8000 and $C000 for each value 00-1F of $E000, read on an MMC1A devcart with
    # 256 KiB of PRG ROM, for $8000 = 08 and 0C: https://forums.nesdev.org/viewtopic.php?t=23619
    MMC1A_BANKS = {
        0x08: "00 01 02 03 04 05 06 07 08 09 0A 0B 0C 0D 0E 0F "
              "00 01 02 03 04 05 06 07 88 89 8A 8B 8C 8D 8E 8F",
        0x0C: "0F 1F 2F 3F 4F 5F 6F 7F 8F 9F AF BF CF DF EF FF "
              "07 17 27 37 47 57 67 77 8F 9F AF BF CF DF EF FF",
    }

    def test_mmc1a_banks_as_measured(self):
        image = nes2(tagged_banks(16, 16384), mapper=155, prg_ram_shift=7)
        for control, banks in self.MMC1A_BANKS.items():
            cmds = mmc1_write_cmds(0x8000, control)
            want = []
            for value, pair in enumerate(banks.split()):
                cmds += mmc1_write_cmds(0xE000, value) + ["r 8000", "r C000"]
                want += [f"{byte_at(int(nibble, 16), 0):02X}" for nibble in pair]
            self.assertEqual(self.check_cmds(image, cmds), want, f"$8000 = {control:02X}")

    def test_mmc1a_prg_ram_is_always_enabled(self):
        # https://www.nesdev.org/wiki/MMC1#ASIC_Revisions
        cmds = ["w 6000 5A", "clk 2"] + mmc1_write_cmds(0xE000, 0x10)
        cmds += ["r 6000", "w 6000 A5", "clk 2"] + mmc1_write_cmds(0xE000, 0x00) + ["r 6000"]
        for mapper, want in ((155, ["5A", "A5"]), (1, ["--", "5A"])):
            image = nes2(tagged_banks(8, 16384), chr_data=bytes(8192), mapper=mapper, prg_ram_shift=7)
            self.assertEqual(self.check_cmds(image, cmds, f"m{mapper}.nes"), want, mapper)

    def test_the_halves_of_the_pattern_tables_choose_the_banks(self):
        """In 4 KiB CHR mode the register of the half that the PPU is at drives the lines. With other bits in the two,
        "the PRG-ROM and/or RAM will be bankswitched/enabled as the PPU renders".
        https://www.nesdev.org/wiki/MMC1#SOROM,_SUROM_and_SXROM"""
        prg = tagged_banks(32, 16384)
        img = nes2(prg, mapper=1, prg_ram_shift=9, chr_ram_shift=7)
        cmds = []
        for ram_bank, val in ((0, 0xA0), (1, 0xB1), (2, 0xC2), (3, 0xD3)):
            cmds += mmc1_write_cmds(0xA000, ram_bank << 2) + [f"w 6000 {val:02X}", "clk 2"]
        cmds += mmc1_write_cmds(0xE000, 0x02)
        cmds += mmc1_write_cmds(0xA000, 0x04)          # RAM bank 1, the lower 256 KiB
        cmds += mmc1_write_cmds(0xC000, 0x18)          # RAM bank 2, the upper 256 KiB
        looks = ["pa 0000", "r 6000", "r 8000", "r C000", "pa 1000", "r 6000", "r 8000", "r C000"]
        cmds += mmc1_write_cmds(0x8000, 0x0C) + looks  # 8 KiB mode: the first register alone
        cmds += mmc1_write_cmds(0x8000, 0x1C) + looks  # 4 KiB mode
        cmds += ["pa 1FFF", "w 6000 77", "clk 2", "r 6000", "pa 2000", "r 6000"]
        low = ["B1", f"{byte_at(2, 0):02X}", f"{byte_at(15, 0):02X}"]
        high = ["C2", f"{byte_at(18, 0):02X}", f"{byte_at(31, 0):02X}"]
        self.assertEqual(self.check_cmds(img, cmds), low + low + low + high + ["77", "B1"])

    def test_the_halves_choose_the_ram_of_sorom_and_szrom(self):
        """16 KiB of RAM: bit 3 with 8 KiB of patterns, bit 4 with more. https://www.nesdev.org/wiki/MMC1#SZROM"""
        for name, line, more in (("SOROM", 0x08, {"chr_ram_shift": 7}), ("SZROM", 0x10, {"chr": tagged_banks(16, 4096)})):
            with self.subTest(name):
                img = nes2(tagged_banks(8, 16384), more.pop("chr", b""), mapper=1, prg_ram_shift=8, **more)
                cmds = mmc1_write_cmds(0xA000, 0) + ["w 6000 11", "clk 2"]
                cmds += mmc1_write_cmds(0xA000, line) + ["w 6000 22", "clk 2"]
                cmds += mmc1_write_cmds(0x8000, 0x1C) + mmc1_write_cmds(0xC000, 0)
                cmds += ["pa 0000", "r 6000", "pa 1000", "r 6000"]
                cmds += mmc1_write_cmds(0xC000, line ^ 0x18) + ["r 6000"]     # the other bit does nothing
                self.assertEqual(self.check_cmds(img, cmds), ["22", "11", "11"])

    def test_snrom_chr_a16_wram_disable(self):
        # SNROM (128 KiB PRG ROM, 8 KiB CHR RAM, 8 KiB PRG RAM): MMC1 CHR A16
        # (bit 4 of the active CHR bank register selected by PPU A12 in 4 KiB
        # mode, or always CHR bank 0 in 8 KiB mode) disables WRAM when high.
        # https://www.nesdev.org/wiki/MMC1#SNROM
        # https://www.nesdev.org/wiki/SxROM
        prg = tagged_banks(8, 16384)
        snrom = nes2(prg, mapper=1, prg_ram_shift=7, chr_ram_shift=7)
        cmds = []
        # 1) 8 KiB CHR mode ($8000 = $0C, bit 4 = 0): CHR bank 0 bit 4 controls
        #    WRAM regardless of PPU A12 or CHR bank 1 bit 4.
        cmds += mmc1_write_cmds(0x8000, 0x0C)
        cmds += mmc1_write_cmds(0xA000, 0x00)  # CHR0 bit 4 = 0 (WRAM enabled)
        cmds += mmc1_write_cmds(0xC000, 0x10)  # CHR1 bit 4 = 1 (ignored in 8K mode)
        cmds += ["pa 0000", "w 6000 9F", "r 6000", "pa 1000", "r 6000", "clk 2"]
        # Setting CHR0 bit 4 disables WRAM for both reads and writes regardless of A12.
        cmds += mmc1_write_cmds(0xA000, 0x10)
        cmds += mmc1_write_cmds(0xC000, 0x00)
        cmds += ["pa 0000", "r 6000", "w 6000 55", "clk 2", "pa 1000", "r 6000"]
        # Clearing CHR0 bit 4 re-enables WRAM; previous disabled write did not land.
        cmds += mmc1_write_cmds(0xA000, 0x00)
        cmds += ["r 6000"]
        # 2) 4 KiB CHR mode ($8000 = $1E, bit 4 = 1): PPU A12 selects CHR0 (A12=0)
        #    vs CHR1 (A12=1), matching MMC1_A12/mmc1_a12.nes.
        cmds += mmc1_write_cmds(0x8000, 0x1E)
        cmds += mmc1_write_cmds(0xA000, 0x00)  # A12=0 -> WRAM enabled
        cmds += mmc1_write_cmds(0xC000, 0x10)  # A12=1 -> WRAM disabled
        cmds += ["pa 0000", "r 6000"]          # A12=0 ($0xxx): enabled -> 9F
        cmds += ["pa 1000", "r 6000"]          # A12=1 ($1xxx): disabled -> --
        cmds += ["w 6000 77", "clk 2"]         # write while disabled ignored
        cmds += ["pa 2000", "r 6000"]          # A12=0 ($2xxx): enabled -> 9F
        cmds += ["pa 3000", "r 6000"]          # A12=1 ($3xxx): disabled -> --
        cmds += ["pr 0000", "r 6000"]          # PPU read A12=0 -> enabled -> 9F
        cmds += ["pr 1000", "r 6000"]          # PPU read A12=1 -> disabled -> --
        # Swap CHR0/CHR1 bit 4 so A12=0 disables and A12=1 enables.
        cmds += mmc1_write_cmds(0xA000, 0x10)
        cmds += mmc1_write_cmds(0xC000, 0x00)
        cmds += ["pa 0000", "r 6000", "pa 1000", "r 6000"]

        out = self.check_cmds(snrom, cmds, name="snrom.nes")
        self.assertEqual(out, [
            "9F", "9F",
            "--", "--",
            "9F",
            "9F", "--", "9F", "--",
            "00", "9F",
            "00", "--",
            "--", "9F",
        ])

        # Non-SNROM CHR-ROM board (SLROM/SKROM) must NOT disable WRAM on CHR bit 4.
        chr_data = tagged_banks(16, 4096, seed=17)
        skrom = nes2(prg, chr_data, mapper=1, prg_ram_shift=7)
        sk_cmds = []
        sk_cmds += mmc1_write_cmds(0x8000, 0x1E)
        sk_cmds += mmc1_write_cmds(0xA000, 0x10)
        sk_cmds += mmc1_write_cmds(0xC000, 0x10)
        sk_cmds += ["pa 0000", "w 6000 42", "r 6000", "pa 1000", "r 6000"]
        sk_out = self.check_cmds(skrom, sk_cmds, name="skrom.nes")
        self.assertEqual(sk_out, ["42", "42"])


if __name__ == "__main__":
    unittest.main()
