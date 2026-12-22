"""Tests for the multicarts around an MMC3 with outer registers at $4100, at $5000-$5FFF or among
the MMC3's own, or with a counter that a reset moves (`crates/cart/src/board/mmc3port.rt`).

Each row gives register writes and what they must select, worked out from the register tables of
the wiki pages listed in `mmc3port.rt`. They pin the wiki's text, not a console.
"""
import subprocess
import unittest

from cart_helpers import BoardCase
from harness import STATECHECK
from test_board_mmc3multi import HC, HIGH, P128, P256, board_image, commands, pair, quad, up
from test_board_mmc3x import C, PLAIN, READ_CHR, READ_PRG, plus


def eight(page):
    """The 8 KiB of CHR that begin at a 1 KiB page."""
    return list(range(page, page + 8))


# The set-up through 467's wiring: 8 KiB from the MMC3's page, or 2 KiB pages in the upper half.
S467 = [8, 9, 10, 11, 0x24, 0x25, 0x26, 0x27]
W467 = [0x208, 0x209, 0x20A, 0x20B, 0x220, 0x221, 0x222, 0x223]
BASES = "w 5001 2B;w 5002 35;"

# (mapper, submapper, set-up, writes, PRG pages seen, CHR pages seen) with 1 MiB of each ROM.
ROWS = [
    # MMC3 games of either size, then those of other boards by base registers and a latch.
    (260, 0, HIGH, "", P256, HC),
    (260, 0, HIGH, BASES, up(0x40, P256), up(0x100, HC)),
    (260, 0, HIGH, BASES + "w 5000 01", up(0x40, P256), plus(0x180)),
    (260, 0, HIGH, BASES + "w 5000 02", up(0x50, P128), up(0x100, HC)),
    (260, 0, HIGH, BASES + "w 5000 03", up(0x50, P128), plus(0x180)),
    (260, 0, PLAIN, BASES + "w 5000 04", pair(0x56), eight(0x1A8)),
    (260, 0, PLAIN, BASES + "w 5000 05", quad(0x54), eight(0x1A8)),
    (260, 0, PLAIN, BASES + "w 5000 06;w C000 02", quad(0x54), eight(0x1A0)),
    (260, 0, PLAIN, BASES + "w 5000 07;w C000 02", quad(0x54), eight(0x1B0)),
    (260, 0, PLAIN, "w 5FFC 03;w 5003 04", P128, C),
    (260, 0, PLAIN, "w 5000 83;w 5001 2B;w 5000 04", P128, C),
    # The counter that a reset moves, and the sizes of the games that it steps through.
    (313, 0, PLAIN, "", P128, C),
    (313, 0, HIGH, "rst 0", up(0x10, P128), plus(0x80)),
    (313, 0, PLAIN, "rst 0;rst 0;rst 0", up(0x30, P128), plus(0x180)),
    (313, 0, PLAIN, "rst 0;rst 0;rst 0;rst 0", P128, C),
    (313, 1, HIGH, "rst 0", up(0x20, P256), plus(0x80)),
    (313, 2, HIGH, "rst 0", up(0x10, P128), up(0x100, HC)),
    (313, 3, HIGH, "rst 0;rst 0", up(0x40, P256), up(0x200, HC)),
    (313, 4, PLAIN, "", P256, C),
    (313, 4, HIGH, "rst 0", up(0x20, P128), plus(0x80)),
    (313, 4, PLAIN, "rst 0;rst 0;rst 0", up(0x40, P128), plus(0x180)),
    # $9000 and its like at every address with A12, which the MMC3 doesn't see.
    (333, 0, PLAIN, "", quad(0), C),
    (333, 0, PLAIN, "w 9000 06", quad(0x18), plus(0x80)),
    (333, 0, HIGH, "w F000 1D", up(0x30, P128), plus(0x180)),
    (333, 0, PLAIN, "w 9000 16;w 8001 05", up(0x10, [3, 5, 14, 15]), plus(0x80)),
    (333, 0, PLAIN, "w 9000 10;w E000 06", P128, C),
    # 353's four outer banks: the last two put PRG A17 on CHR A17 or CPU A14.
    (353, 0, HIGH, "", P256, C),
    (353, 0, HIGH, "w A080 00", up(0x20, P256), plus(0x80)),
    (353, 0, PLAIN, "w A000 00;w A081 00;w B080 00", P256, C),
    (353, 0, PLAIN, "w C080 00", up(0x40, P128), plus(0x100)),
    (353, 0, PLAIN, "w E080 00", [0x63, 0x64, 0x7E, 0x7F], plus(0x180)),
    (353, 0, HIGH, "w E080 00;pa 0000", [0x63, 0x64, 0x7E, 0x7F], plus(0x180)),
    (353, 0, HIGH, "w E080 00;pa 1000", up(0x60, P256), plus(0x180)),
    (370, 0, HIGH, "", P128, C),
    (370, 0, HIGH, "w 5029 00", up(0x40, P256), plus(0x80)),
    (370, 0, HIGH, "w 5F16 00", up(0x20, P128), up(0x300, HC)),
    # 383: PRG A16 is what the MMC3 had there when the CPU last read $8000-$BFFF.
    (383, 0, PLAIN, "", [3, 0, 2, 3], C),
    (383, 0, PLAIN, "w A100 00", [7, 4, 6, 7], C),
    (383, 0, PLAIN, "w 8001 0D", [3, 13, 14, 15], C),
    (383, 0, HIGH, "w 8110 00", up(0x10, P128), plus(0x80)),
    (383, 0, PLAIN, "w C120 00", up(0x20, P128), plus(0x100)),
    (383, 0, PLAIN, "w C130 00", [0x3E, 0x3F, 0x33, 0x34], plus(0x180)),
    (383, 0, PLAIN, "w C030 00", [3, 0, 2, 3], C),
    # 411: PRG A15 and A16 are swapped in the NROM modes, and A17 is chosen apart.
    (411, 0, HIGH, "", P256, HC),
    (411, 0, HIGH, "w 5FF1 8C", up(0x10, P128), plus(0x80)),
    (411, 0, PLAIN, "w 5FF1 C2", up(0x20, P256), C),
    (411, 0, HIGH, "w 5FF0 90", P256, up(0x100, HC)),
    (411, 0, PLAIN, "w 5FF1 80;w 5FF0 C9", pair(6), C),
    (411, 0, PLAIN, "w 5001 88;w 5000 C6", quad(0x18), C),
    (411, 0, PLAIN, "w 5FF0 C9", [6, 0x17, 0x16, 0x17], C),
    (445, 0, HIGH, "", P256, HC),
    (445, 0, HIGH, "w 5000 30;w 5001 50", up(0x20, P256), up(0x200, HC)),
    (445, 0, HIGH, "w 5000 30;w 5001 50;w 5002 01", up(0x30, P128), up(0x200, HC)),
    (445, 0, HIGH, "w 5000 30;w 5001 50;w 5FFE 08", up(0x20, P256), plus(0x280)),
    (445, 0, PLAIN, "w 5002 01;w 5000 10;w 5003 20;w 5000 20", up(0x10, P128), C),
    # 455 takes both the address and the byte.
    (455, 0, HIGH, "", P128, C),
    (455, 0, HIGH, "w 4101 00", P256, C),
    (455, 0, HIGH, "w 5126 00", up(0x30, P128), up(0x100, HC)),
    (455, 0, PLAIN, "w 4104 0D", pair(0x16), plus(0x80)),
    (455, 0, PLAIN, "w 4120 1F", quad(0x2C), plus(0x100)),
    (455, 0, PLAIN, "w 4226 1F", P128, C),
    (456, 0, HIGH, "", P128, C),
    (456, 0, HIGH, "w 4100 02", up(0x20, P128), plus(0x100)),
    (456, 0, PLAIN, "w 5F00 FF;w 4200 00", up(0x30, P128), plus(0x180)),
    # 467: the MMC3 sees neither $9000 nor the two bits of $8000 that turn its banks round.
    (467, 0, PLAIN, "", pair(0), S467),
    (467, 0, PLAIN, "w 9000 1B", pair(0x36), S467),
    (467, 0, PLAIN, "w 9000 2D", [0x5B, 0x58, 0x5A, 0x5B], S467),
    (467, 0, PLAIN, "w 9000 78", up(0x70, P128), W467),
    (467, 0, PLAIN, "w 9000 66;w 8001 05", up(0x40, [3, 5, 14, 15]), W467),
    (467, 0, PLAIN, "w 9000 60;w 8000 C7", up(0x40, P128), W467),
    # 516: address line A4 tells the outer register from the MMC3's.
    (516, 0, HIGH, "", P128, C),
    (516, 0, PLAIN, "w 801B 00", up(0x30, P128), plus(0x100)),
    (516, 0, PLAIN, "w F014 07", P128, plus(0x80)),
    (516, 0, PLAIN, "w 8010 06;w 8001 05", [3, 5, 14, 15], C),
    # 545: until its bit 2 is set, the menu's CHR A16 is high.
    (545, 0, HIGH, "", P128, plus(0x40)),
    (545, 0, HIGH, "w F120 06", up(0x20, P128), plus(0x100)),
    (545, 0, PLAIN, "w FF3F 0D", [0x43, 0x14, 0x1E, 0x1F], plus(0x80)),
    (545, 0, PLAIN, "w F020 06;w F100 06", P128, plus(0x40)),
]
MAPPERS = sorted({row[:2] for row in ROWS})


class Mmc3PortBoard(BoardCase):
    def seen(self, image, cmds):
        """The PRG and CHR pages after `cmds`, which may read something themselves."""
        got = self.run_cmds(image, cmds + READ_PRG + READ_CHR)
        self.assertNotIn("err", got)
        got = [int(v, 16) for v in got[-20:]]
        return got[:4], [lo | hi << 8 for lo, hi in zip(got[4::2], got[5::2])]

    def test_pages(self):
        for mapper, submapper, first, writes, wanted_prg, wanted_chr in ROWS:
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                got = self.seen(board_image(mapper, submapper), first + commands(writes))
                self.assertEqual(got, (wanted_prg, wanted_chr))

    def test_353_prg_follows_the_ppu(self):
        """In the third outer bank CHR A17 is PRG A17, for whichever address the PPU last put out."""
        image = board_image(353, 0, chr_ram_shift=7)
        for addr, wanted in (("0000", 0x43), ("1000", 0x53), ("2C00", 0x43), ("1FFF", 0x53)):
            with self.subTest(addr=addr):
                self.assertEqual(self.run_cmds(image, HIGH + ["w C080 00", "pa " + addr, "r 8100"]), ["%02X" % wanted])

    def test_353_chr_ram(self):
        """There a high CHR A17 brings in 8 KiB of RAM on the PPU's own lines."""
        image = board_image(353, 0, chr_ram_shift=7)
        got = self.run_cmds(image, HIGH + ["w C080 00", "pw 1000 A5", "pr 1000", "w 8000 02", "w 8001 10", "pr 1000",
                                           "w 8001 FF", "pr 1000", "w 8000 80", "w 8001 80", "pr 1000", "w A080 00",
                                           "w 8001 90", "pr 1000"])
        self.assertEqual(got, ["A5", "10", "A5", "A5", "90"])

    def test_383_keeps_a16(self):
        """Reads of $8000-$BFFF bring the MMC3's PRG A16 in; those of $C000-$FFFF use what is kept."""
        got = self.run_cmds(board_image(383, 0), PLAIN + [
            "w 8001 0D", "r C100", "r A100", "w 8001 14", "r C100", "r 8100", "r C100",
            "w 8001 0D", "r A100", "w A110 00", "w 8001 14", "r A100", "w A000 00", "r C100", "w A100 00", "r E100"])
        self.assertEqual(got, ["02", "0D", "0E", "03", "02", "0D", "14", "1E", "0F"])

    def test_383_rom_at_6000(self):
        image = board_image(383, 0, prg_ram_shift=7)
        got = self.run_cmds(image, PLAIN + ["w 6100 5A", "r 6100", "w C130 00", "r 6100", "w C120 00", "r 6100"])
        self.assertEqual(got, ["5A", "3B", "5A"])

    def test_tlsrom_nametables(self):
        """CIRAM A10 is the MMC3's CHR A17 in one outer bank of 353 and one of 370."""
        for mapper, on, off in ((353, "w 8080 00", "w A080 00"), (370, "w 5001 00", "w 5003 00")):
            with self.subTest(mapper=mapper):
                got = self.run_cmds(board_image(mapper, 0), [
                    "w A000 01", on, "w 8000 00", "w 8001 84", "pw 2000 11", "pw 2800 22", "pr 2400", "pr 2C00",
                    "w 8001 04", "w 8000 01", "w 8001 8A", "pr 2000", "pr 2800", off, "w A000 00", "pr 2800", "pr 2400"])
                self.assertEqual(got, ["11", "22", "22", "11", "22", "11"])

    def test_own_nametables(self):
        """260's latch and 467's register pick the arrangement in the MMC3's place."""
        for mapper, on, vertical, horizontal in ((260, "w 5000 04", "w C000 00", "w C000 04"),
                                                 (467, "w 9000 00", "w 9000 00", "w 9000 80")):
            with self.subTest(mapper=mapper):
                got = self.run_cmds(board_image(mapper, 0), [
                    on, vertical, "w A000 01", vertical, "pw 2000 11", "pw 2400 22", "pr 2800", "pr 2C00",
                    horizontal, "pr 2400", "w A000 00", horizontal, "pr 2400"])
                self.assertEqual(got, ["11", "22", "11", "11"])

    def test_mmc3_nametables(self):
        for mapper, submapper in MAPPERS:
            if mapper in (353, 467):
                continue
            with self.subTest(mapper=mapper, submapper=submapper):
                got = self.run_cmds(board_image(mapper, submapper), [
                    "w A000 00", "pw 2000 11", "pw 2400 22", "pr 2400", "w A000 01", "pr 2400"])
                self.assertEqual(got, ["22", "11"])

    def test_pads(self):
        for mapper, writes, wanted in ((260, "r 5000;r 5001;r 5FFC", "50 -- 5C"), (370, "r 5000;r 5F23;r 6000", "50 5F --"),
                                       (445, "r 5000", "--"), (456, "r 4100", "--")):
            with self.subTest(mapper=mapper):
                self.assertEqual(self.run_cmds(board_image(mapper, 0), commands(writes)), wanted.split())

    def test_ram(self):
        """$6000-$7FFF is the MMC3's RAM, which $A001 turns off."""
        for mapper, submapper in MAPPERS:
            with self.subTest(mapper=mapper):
                got = self.run_cmds(board_image(mapper, submapper, prg_ram_shift=7),
                                    ["w A001 80", "w 6104 5A", "r 6104", "w A001 00", "r 6104"])
                self.assertEqual(got, ["5A", "--"])

    def test_irq(self):
        rise = ["pa 0000", "clk 20", "pa 1000"]
        for mapper, submapper in MAPPERS:
            for latch, wanted in ((2, "1"), (3, "0")):
                with self.subTest(mapper=mapper, latch=latch):
                    cmds = ["w C000 %02X" % latch, "w C001 00", "w E001 00"] + rise * 3 + ["irq"]
                    self.assertEqual(self.run_cmds(board_image(mapper, submapper), cmds), [wanted])

    def test_reset(self):
        """A reset clears the registers of the boards whose pages say so, and of no other."""
        for mapper, submapper, first, writes, _, _ in ROWS:
            if mapper == 313 or "w 8" in writes:
                continue
            with self.subTest(mapper=mapper, submapper=submapper, writes=writes):
                image = board_image(mapper, submapper)
                kept = [] if mapper in (353, 456) else commands(writes)
                wanted = self.seen(image, first + kept)
                self.assertEqual(self.seen(image, first + commands(writes) + ["rst 0"]), wanted)

    def test_state_round_trip(self):
        for mapper, submapper in MAPPERS:
            with self.subTest(mapper=mapper, submapper=submapper):
                path = self.rom(board_image(mapper, submapper, 64, 256))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


if __name__ == "__main__":
    unittest.main()
