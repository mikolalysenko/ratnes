"""The MMC5 read by read: a line of the PPU's reads goes in, and each byte that comes back is compared
with what the descriptions and measurements of the chip say, computed here from the tile and the line.

- https://www.nesdev.org/wiki/MMC5
- https://forums.nesdev.org/viewtopic.php?t=17841 (measurements at the chip's pins)
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cart_helpers import BoardCase, nes2
from harness import ines, ratnes

LINE_READS = 170
SET_A, SET_B = 1, 2  # the 1 KiB banks in all registers of a set
FILLER = 0x5A


def image(prg_ram_shift=7, nes2_header=True, **more):
    """Every byte of a 1 KiB CHR bank is the bank's number."""
    chr_data = b"".join(bytes([bank]) * 1024 for bank in range(256))
    prg = b"".join(bytes([0x80 | bank]) * 8192 for bank in range(16))
    return nes2(prg, chr_data=chr_data, mapper=5, prg_ram_shift=prg_ram_shift, **more)


def tile_reads(tile, line):
    """The four reads for tile 0 to 33 of a line, with the picture at the top left of $2000."""
    table, column, row = 0x2000 + (tile >> 5) * 0x400, tile & 31, (line // 8) % 30
    pattern = 0x0400 + line % 8
    return [
        ("nt", tile, line, table + row * 32 + column),
        ("at", tile, line, table + 0x3C0 + (row >> 2) * 8 + (column >> 2)),
        ("lo", tile, line, pattern),
        ("hi", tile, line, pattern + 8),
    ]


def line_reads(line):
    """All of a line's reads; -1 is the line before the picture.
    https://www.nesdev.org/wiki/PPU_rendering"""
    reads = []
    for tile in range(2, 34):
        reads += [(kind, tile, line, addr) for kind, _, _, addr in tile_reads(tile, max(line, 0))]
    after = line + 1
    garbage = tile_reads(0, after)[0][3]
    for _ in range(8):
        reads += [("idle", 0, line, garbage)] * 2 + [("sprite", 0, line, 0x1400), ("sprite", 0, line, 0x1408)]
    reads += tile_reads(0, after) + tile_reads(1, after)
    reads += [("idle", 0, after, tile_reads(2, after)[0][3])] * 2
    assert len(reads) == LINE_READS
    return reads


def commands(reads):
    return ";".join(f"pr {read[3]:04X}" for read in reads)


SETUP = ";".join(
    ["w 5101 03", "w 2000 20", "w 2001 18", "w 5105 44"]
    + [f"w {0x5120 + i:04X} {SET_A:02X}" for i in range(8)]
    + [f"w {0x5128 + i:04X} {SET_B:02X}" for i in range(4)]
)


def exram_byte(at):
    return (at * 7 + (at >> 5) * 3 + 1) & 0xFF


# Mode 2 is the one in which the CPU can fill the ExRAM at any time.
FILL_EXRAM = ";".join(["w 5104 02"] + [f"w {0x5C00 + i:04X} {exram_byte(i):02X}" for i in range(1024)])


class Mmc5PpuTests(BoardCase):
    def picture(self, setup, lines, extra="", rom=None):
        """The bytes that the reads of the lines from -1 on return, with each read. Another frame of two
        lines and a pause come before them."""
        warm = [read for line in range(-1, 2) for read in line_reads(line)]
        reads = [read for line in range(-1, lines) for read in line_reads(line)]
        out = self.run_cmds(rom or image(), [setup, "clk 4", commands(warm), extra or "clk 0", "clk 4", commands(reads)])
        out = out[len(warm):]
        self.assertEqual(len(out), len(reads))
        return [(read, int(byte, 16)) for read, byte in zip(reads, out)]

    def test_reads_that_get_the_sprites_banks(self):
        # https://forums.nesdev.org/viewtopic.php?p=229375#p229375: "During the scanline 0, it uses sprite
        # banks for reads: #2, #3, #4 and #130-#161. For further scanlines - only #130-#161". Read 1 is
        # tile 2's nametable byte. Before the frame the set written last serves for all.
        for last, register in ((SET_A, 0x5120), (SET_B, 0x5128)):
            seen = self.picture(SETUP, 3, extra=f"w {register:04X} {last:02X}")
            for at, (read, byte) in enumerate(seen):
                line, number = at // LINE_READS - 1, at % LINE_READS + 1
                if read[3] >= 0x2000:
                    continue
                sprites = 130 <= number <= 161 or (line == 0 and 2 <= number <= 4)
                bank = last if line < 0 else SET_A if sprites else SET_B
                self.assertEqual(byte, bank, f"line {line} read {number}, set {last} written last")

    def test_small_sprites_use_the_first_set_only(self):
        # https://www.nesdev.org/wiki/MMC5#CHR_Bankswitching_.28.245120-.245130.29: "When using 8x8
        # sprites, only registers $5120-$5127 are used. Registers $5128-$512B are completely ignored."
        seen = self.picture(SETUP, 2, extra="w 2000 00")
        self.assertEqual({byte for read, byte in seen if read[3] < 0x2000}, {SET_A})
        # The second set comes back with 8x16 sprites, for $2007 once it has been written again.
        self.assertEqual(
            self.run_cmds(image(), ["clk 4", SETUP, "pr 0000", "w 2000 00", "pr 0000", "w 5128 02", "pr 0000",
                                    "w 2000 20", "pr 0000", "w 5128 02", "pr 0000", "w 5120 01", "pr 0000"]),
            ["02", "01", "01", "01", "02", "01"])

    def test_nothing_is_replaced_while_2001_is_off(self):
        # https://www.nesdev.org/wiki/MMC5#PPU_Data_Substitution_Enable_.28.242001_.3D_PPUMASK.29
        setup = ";".join([FILL_EXRAM, "w 5104 01", "w 5200 90", "w 5202 09", SETUP, "w 2001 00", "w 5120 01"])
        for read, byte in self.picture(setup, 2):
            self.assertEqual(byte, 0 if read[3] >= 0x2000 else SET_A, read)

    def split_byte(self, kind, tile, line, scroll):
        """What the split shows, from the wiki's "Vertical Behavior" and "Horizontal Behavior"."""
        row, column = (scroll + line) % 240, tile & 31
        if kind == "nt":
            return exram_byte((row >> 3) * 32 + column)
        attribute = exram_byte(0x3C0 + (row >> 5) * 8 + (column >> 2))
        return (attribute >> ((row >> 4 & 1) * 4 + (column >> 1 & 1) * 2) & 3) * 0x55

    def check_split(self, mode, side, tiles, scroll, lines=20):
        bank = 0x09
        setup = ";".join([FILL_EXRAM, f"w 5104 {mode:02X}", f"w 5201 {scroll:02X}", f"w 5202 {bank:02X}", SETUP,
                          f"w 5200 {0x80 | side << 6 | tiles:02X}", "w 5130 00"])
        for (kind, tile, line, addr), byte in self.picture(setup, lines):
            # The line before the picture is no frame to the chip, nor yet the first read after it: the
            # first three tiles are the console's.
            early = line <= 0 and tile <= 2
            split = kind in ("nt", "at", "lo", "hi") and not early and (tile >= tiles if side else tile < tiles)
            what = f"mode {mode} side {side} T {tiles} scroll {scroll}: {kind} {tile} line {line}"
            if kind in ("idle", "sprite") or line < 0:
                continue
            if split:
                expected = bank * 4 + 1 if kind in ("lo", "hi") else self.split_byte(kind, tile, line, scroll)
            elif mode == 1 and not (line == 0 and tile < 2):
                own = exram_byte(tile_reads(tile, line)[0][3] & 0x3FF)
                expected = {"nt": 0, "at": (own >> 6) * 0x55, "lo": (own & 63) * 4 + 1, "hi": (own & 63) * 4 + 1}[kind]
                if line == 0 and tile == 2 and kind in ("lo", "hi"):
                    expected = SET_A
            elif early and kind in ("lo", "hi"):
                expected = SET_A if tile == 2 else SET_B
            else:
                expected = 0 if kind in ("nt", "at") else SET_B
            self.assertEqual(byte, expected, what)

    def test_split_at_the_left(self):
        # https://www.nesdev.org/wiki/MMC5#Method_of_Operation: "Tiles 0 to T-1 are the split region."
        for tiles in (0, 1, 8, 31):
            self.check_split(mode=0, side=0, tiles=tiles, scroll=0)

    def test_split_at_the_right(self):
        # "Tiles T and on are the split region."
        for tiles in (0, 2, 15, 31):
            self.check_split(mode=0, side=1, tiles=tiles, scroll=40)

    def test_split_scroll_and_wrap(self):
        # "The MMC5 does proper vertical mirroring of the split region nametable so that scrolling down
        # properly rolls over to the top of the nametable".
        self.check_split(mode=0, side=1, tiles=12, scroll=0xE0, lines=40)

    def test_split_beside_extended_attributes(self):
        # "the non-split region gains extended attributes, and the split region does not use extended
        # attributes."
        self.check_split(mode=1, side=1, tiles=20, scroll=16)
        self.check_split(mode=1, side=0, tiles=9, scroll=0)

    def test_no_split_in_exram_modes_2_and_3(self):
        # https://www.nesdev.org/wiki/MMC5#Vertical_Split_Mode_.28.245200.29: "RAM modes %10 or %11 disable
        # split mode."
        for mode in ("02", "03"):
            setup = ";".join([FILL_EXRAM, "w 5104 " + mode, SETUP, "w 5200 90", "w 5202 09"])
            for read, byte in self.picture(setup, 2):
                if read[0] in ("nt", "at"):
                    self.assertEqual(byte, 0, read)
                elif read[0] in ("lo", "hi"):
                    self.assertIn(byte, (SET_A, SET_B), read)

    def test_lines_of_a_frame(self):
        # https://forums.nesdev.org/viewtopic.php?p=234700#p234700: the line that would be number 240 is not
        # in the frame, the next one is number 0 again, and so on every 241 lines. A read after three of
        # one nametable address is a line, whatever it is, and so is each one after it:
        # https://forums.nesdev.org/viewtopic.php?p=234130#p234130
        # https://forums.nesdev.org/viewtopic.php?p=234356#p234356
        for mask in ("18", "00"):
            steps = ["w 2001 " + mask, "clk 4", "w 5203 01", "w 5204 80", "pr 2000;pr 2000;pr 2000", "r 5204"]
            steps += ["pr 2000;irq;r 5204"] * 500
            out = self.run_cmds(image(), steps)
            self.assertEqual(out[3], "00", "three equal reads are not a line yet")
            for line in range(500):
                read, irq, status = out[4 + 3 * line:7 + 3 * line]
                number = line % 241
                self.assertEqual((irq, status), ("1" if number == 1 else "0",
                                                 {1: "C0", 240: "00"}.get(number, "40")), f"line {line}")

    def test_line_zero_never_interrupts(self):
        # https://www.nesdev.org/wiki/MMC5#IRQ_Scanline_Compare_Value_.28.245203.29
        out = self.run_cmds(image(), ["clk 4", "w 5203 00", "w 5204 80"] + ["pr 2000"] * 500 + ["irq", "r 5204"])
        self.assertEqual(out[-2:], ["0", "40"])

    def test_what_ends_the_frame_and_what_drops_the_interrupt(self):
        # https://forums.nesdev.org/viewtopic.php?p=234372#p234372: three cycles of M2 without a read end
        # the frame; they drop the interrupt too, but only if the last reads were the three equal ones
        # that end a line. https://forums.nesdev.org/viewtopic.php?p=234452#p234452: $2001 does neither.
        start = ["clk 4", "w 5203 01", "w 5204 80", "pr 2000;pr 2000;pr 2000;pr 2000;pr 2000", "irq"]
        self.assertEqual(self.run_cmds(image(), start + ["clk 2", "irq", "clk 1", "irq", "r 5204"])[-4:],
                         ["1", "1", "0", "00"])
        for other in ("23FF", "0000", "03FF"):
            out = self.run_cmds(image(), start + ["pr " + other, "clk 1000", "irq", "r 5204", "irq"])
            self.assertEqual(out[-3:], ["1", "80", "0"], other)
        self.assertEqual(self.run_cmds(image(), start + ["w 2001 18", "w 2001 00", "irq", "r 5204"])[-2:], ["1", "C0"])
        # https://forums.nesdev.org/viewtopic.php?p=226745#p226745: the NMI's vector ends it as well.
        for vector in ("FFFA", "FFFB"):
            out = self.run_cmds(image(), start + ["pr 0000", "r " + vector, "irq", "r 5204"])
            self.assertEqual(out[-2:], ["1", "80"], vector)
        # So does an OAM DMA, whatever page it takes: the die has $4014 beside $FFFA and $FFFB there.
        # https://github.com/benboldtumd/mmc5-decap. $4013 and $4015 don't.
        for addr, status in (("4014", "80"), ("4013", "C0"), ("4015", "C0")):
            out = self.run_cmds(image(), start + ["pr 0000", f"w {addr} 02", "irq", "r 5204"])
            self.assertEqual(out[-2:], ["1", status], addr)

    def test_chr_registers_keep_the_mode_they_were_written_in(self):
        # https://www.nesdev.org/wiki/MMC5#CHR_Bankswitching_.28.245120-.245130.29: "$5120-512B are 10-bit
        # registers inside the MMC5. When writing to these registers, all 10 bits are written. The source
        # of the bits depends on the active CHR mode."
        read = ["pr 0000", "pr 0400", "pr 1000", "pr 1C00"]
        # An 8 KiB bank 2 is the 1 KiB bank 23 (with ones where the table has no source) in mode 3.
        self.assertEqual(self.run_cmds(image(), ["w 5101 00", "w 5127 02"] + read + ["w 5101 03", "pr 1C00"]),
                         ["10", "11", "14", "17", "16"])
        # A 1 KiB bank 1D is the 4 KiB bank 7 in mode 1, and the 8 KiB bank 3 in mode 0.
        self.assertEqual(self.run_cmds(image(), ["w 5101 03", "w 5127 1D", "w 5101 01"] + read[2:]
                                       + ["w 5101 00"] + read), ["1C", "1F", "18", "19", "1C", "1F"])

    def test_prg_ram_chips(self):
        # https://www.nesdev.org/wiki/MMC5#PRG-RAM_configurations: which page each bank has, by the size.
        layouts = {
            7: [0, 0, 0, 0, None, None, None, None],
            8: [0, 0, 0, 0, 1, 1, 1, 1],
            9: [0, 1, 2, 3, None, None, None, None],
            10: [0, 1, 2, 3, 4, 5, 6, 7],
            11: list(range(16)),
        }
        for shift, pages in layouts.items():
            steps = ["w 5102 02", "w 5103 01"]
            for bank, page in enumerate(pages):
                if page is not None:
                    steps += [f"w 5113 {bank:02X}", f"w 6000 {0x40 + page:02X}"]
            for bank in range(len(pages)):
                steps += [f"w 5113 {bank:02X}", "r 6000", f"w 5114 {bank:02X}", "r 8000"]
            expected = ["--" if page is None else f"{0x40 + page:02X}" for page in pages for _ in range(2)]
            self.assertEqual(self.run_cmds(image(prg_ram_shift=shift), steps), expected, 64 << shift)

    def test_an_old_header_gets_and_saves_all_the_ram(self):
        # https://www.nesdev.org/wiki/MMC5#PRG-RAM_configurations: "emulating the PRG-RAM as 64K at all times
        # can be used as a compatible superset for all games".
        code = bytes([0xA9, 0x02, 0x8D, 0x02, 0x51, 0xA9, 0x01, 0x8D, 0x03, 0x51])  # unlock
        for bank in range(8):
            code += bytes([0xA9, bank, 0x8D, 0x13, 0x51, 0x09, 0x40, 0x8D, 0x00, 0x60])
        code += bytes([0x4C, len(code) & 0xFF, 0xE0 | len(code) >> 8])
        last = (code + b"\xEA" * 8192)[:0x1FFA] + bytes([0x00, 0xE0] * 3)
        path = self.rom(ines(b"\xEA" * 0x6000 + last, bytes(8192), mapper=5, flags6=2))
        save = os.path.join(self.dir.name, "game.sav")
        done = ratnes("run", path, "--frames", 2, "--save-ram", save)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(save, "rb") as f:
            kept = f.read()
        self.assertEqual(len(kept), 65536)
        self.assertEqual([kept[bank * 8192] for bank in range(8)], [0x40 | bank for bank in range(8)])

    def test_what_reset_changes(self):
        # Each register's section in https://www.nesdev.org/wiki/MMC5 says whether reset detection is used.
        before = ["w 5102 02", "w 5103 01", "w 5113 00", "w 6000 77", "w 5100 01", "w 5117 80", "w 5104 02",
                  "w 5C00 99", "w 5205 03", "w 5206 05", "w 5203 01", "w 5204 80", "w 5105 AA", "r E000"]
        after = ["r E000", "r 6000", "w 6000 11", "r 6000", "r 5205", "w 5C00 12", "r 5C00",
                 "pr 2000;pr 2000;pr 2000;pr 2000;pr 2000", "irq", "r 5204"]
        out = self.run_cmds(image(), before + ["rst 0", "clk 4"] + after)
        self.assertEqual(out[0], "81")
        # The last bank is back, RAM is locked, the factors stay, the ExRAM is closed to writes, and the
        # line is found without an interrupt.
        self.assertEqual(out[1:6], ["8F", "77", "77", "0F", "99"])
        self.assertEqual(out[-2:], ["0", "C0"])

    def test_nametables_answer_below_3000_only(self):
        # The chip turns the console's RAM on for $2000-$2FFF only.
        out = self.run_cmds(image(), ["w 5105 FF", "w 5106 66", "w 5107 01", "pr 2000", "pr 23C0", "pr 3012",
                                      "w 5105 00", "pw 2012 5A", "pw 3012 77", "pr 2012", "pr 3012"])
        self.assertEqual(out, ["66", "55", "12", "5A", "12"])


if __name__ == "__main__":
    unittest.main()
