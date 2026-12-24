"""Isolated unit and rendering tests for the 2C02 PPU via tools/ppucheck."""
import tempfile
import unittest

from ppu_ref import (
    PpuSession,
    encode_tile,
    parse_dump,
    reference_frame,
    setup_oam_cmds,
    setup_vram_cmds,
)

FRAME_DOTS = 262 * 341  # 89,342
ODD_FRAME_DOTS = FRAME_DOTS - 1  # 89,341


def make_test_chr():
    """Creates an 8 KiB CHR ROM with distinct asymmetric tiles for visual tests."""
    chr_buf = bytearray(8192)
    tiles = {
        0: ["00000000"] * 8,
        1: ["11111111"] * 8,
        2: [
            "12300000",
            "12330000",
            "11233000",
            "01123300",
            "00112330",
            "00011233",
            "00001123",
            "00000112",
        ],
        3: [
            "33333333",
            "30000001",
            "30222201",
            "30211201",
            "30211201",
            "30222201",
            "30000001",
            "32222221",
        ],
        4: [
            "20000003",
            "02000030",
            "00200300",
            "00023000",
            "00032000",
            "00300200",
            "03000020",
            "30000002",
        ],
    }
    for idx, rows in tiles.items():
        data = encode_tile(rows)
        # Put in both pattern tables ($0000 and $1000) with distinct offset on table 1.
        chr_buf[idx * 16 : idx * 16 + 16] = data
    # Table 1 ($1000) gets distinct patterns for 8x8 sprite table & 8x16 tests.
    t1_a = encode_tile([
        "10000002",
        "11000022",
        "11100222",
        "11112222",
        "33330000",
        "03330000",
        "00330000",
        "00030000",
    ])
    t1_b = encode_tile([
        "22223333",
        "20000003",
        "20111103",
        "20100103",
        "20100103",
        "20111103",
        "20000003",
        "22223333",
    ])
    chr_buf[0x1000 + 0x02 * 16 : 0x1000 + 0x03 * 16] = t1_a
    chr_buf[0x1000 + 0x03 * 16 : 0x1000 + 0x04 * 16] = t1_b
    chr_buf[0x1000 + 0x04 * 16 : 0x1000 + 0x05 * 16] = encode_tile(tiles[2])
    chr_buf[0x1000 + 0x05 * 16 : 0x1000 + 0x06 * 16] = encode_tile(tiles[4])
    return bytes(chr_buf)


class PpuTimingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ppu = PpuSession(self.tmp.name)

    def test_power_on_position_and_frames_rendering_off(self):
        out = self.ppu.run(
            "pos",
            f"t {FRAME_DOTS - 1}",
            "pos",
            "frame",
            "t 1",
            "pos",
            "frame",
            f"t {FRAME_DOTS}",
            "pos",
            "frame",
        )
        self.assertEqual(out[0], "0 0 0")
        self.assertEqual(out[1], "261 340 0")
        self.assertTrue(out[2].endswith(" 0"))
        self.assertEqual(out[3], "0 0 1")
        self.assertTrue(out[4].endswith(" 1"))
        self.assertEqual(out[5], "0 0 2")
        self.assertTrue(out[6].endswith(" 2"))

    def test_odd_frame_skip_when_rendering_on(self):
        out = self.ppu.run(
            "warmup 0",
            "w 1 0x08",  # Enable background rendering
            f"t {FRAME_DOTS}",  # Frame 0 (even): 89,342
            "pos",
            f"t {ODD_FRAME_DOTS - 1}",  # Frame 1 (odd): stops at (261, 339)
            "pos",
            "t 1",  # Skips dot 340 -> (0, 0) frame 2
            "pos",
            f"t {FRAME_DOTS}",  # Frame 2 (even): 89,342
            "pos",
            f"t {ODD_FRAME_DOTS}",  # Frame 3 (odd): 89,341
            "pos",
        )
        self.assertEqual(out, ["0 0 1", "261 339 1", "0 0 2", "0 0 3", "0 0 4"])

    def test_odd_frame_skip_latched_at_dot_338(self):
        # Enable rendering at dot 339 of an odd frame (after dot 338 latch):
        # dot 340 must NOT be skipped.
        out_en = self.ppu.run(
            "warmup 0",
            f"t {FRAME_DOTS}",  # Advance to odd frame (frame 1)
            f"t {261 * 341 + 339}",  # After dot 338 ran with rendering off
            "w 1 0x08",  # Enable BG at dot 339
            "t 1",  # Runs dot 339 -> must advance to dot 340, not skip
            "pos",
        )
        self.assertEqual(out_en, ["261 340 1"])

        # Disable rendering at dot 339 of an odd frame (after dot 338 latch):
        # dot 340 MUST be skipped.
        out_dis = self.ppu.run(
            "warmup 0",
            f"t {FRAME_DOTS}",  # Advance to odd frame (frame 1)
            "w 1 0x08",  # Rendering enabled before dot 338
            f"t {261 * 341 + 339}",  # After dot 338 ran with rendering on
            "w 1 0x00",  # Disable BG at dot 339
            "t 1",  # Runs dot 339 -> must skip dot 340 to (0, 0) frame 2
            "pos",
        )
        self.assertEqual(out_dis, ["0 0 2"])

    def test_reset_clears_odd_frame_flag(self):
        out = self.ppu.run(
            "warmup 0",
            f"t {FRAME_DOTS}",  # Now on odd frame (frame 1)
            "state",
            "reset",
            "warmup 0",
            "w 1 0x08",
            "state",
            f"t {FRAME_DOTS}",  # Should take full 89,342 dots because odd_frame was cleared
            "pos",
        )
        self.assertIn("odd=1", out[0])
        self.assertIn("odd=0", out[1])
        # The reset leaves the picture on dot 6 (https://www.nesdev.org/wiki/PPU_power_up_state).
        self.assertEqual(out[2], "0 6 2")

    def test_vblank_and_nmi_exact_dots(self):
        to_vbl = 241 * 341
        out = self.ppu.run(
            "warmup 0",
            "w 0 0x80",  # Enable NMI
            f"t {to_vbl + 1}",  # Next tick is (241, 1)
            "pos",
            "state",
            "nmi",
            "t 1",  # Runs (241, 1): sets vblank
            "pos",
            "state",
            "nmi",
            # Toggling NMI enable off and on during vblank toggles NMI line.
            "w 0 0x00",
            "nmi",
            "w 0 0x80",
            "nmi",
            # Advance to pre-render dot 1.
            f"t {20 * 341 - 1}",  # Next tick is (261, 1)
            "pos",
            "state",
            "nmi",
            "t 1",  # Runs (261, 1): clears vblank
            "pos",
            "state",
            "nmi",
        )
        self.assertEqual(out[0], "241 1 0")
        self.assertIn("vbl=0", out[1])
        self.assertEqual(out[2], "0")
        self.assertEqual(out[3], "241 2 0")
        self.assertIn("vbl=1", out[4])
        self.assertEqual(out[5], "1")
        self.assertEqual(out[6], "0")
        self.assertEqual(out[7], "1")
        self.assertEqual(out[8], "261 1 0")
        self.assertIn("vbl=1", out[9])
        self.assertEqual(out[10], "1")
        self.assertEqual(out[11], "261 2 0")
        self.assertIn("vbl=0", out[12])
        self.assertEqual(out[13], "0")

    def test_2002_vblank_race_conditions(self):
        to_vbl = 241 * 341
        # 1) Read at (241, 0): too early, vblank sets normally on dot 1.
        out0 = self.ppu.run(
            "warmup 0", "w 0 0x80", f"t {to_vbl}", "r 2", "t 2", "state", "nmi"
        )
        self.assertEqual(out0[0], "00")
        self.assertIn("vbl=1", out0[1])
        self.assertEqual(out0[2], "1")

        # 2) Read at (241, 1): returns 0, suppresses VBL set and NMI.
        out1 = self.ppu.run(
            "warmup 0", "w 0 0x80", f"t {to_vbl + 1}", "r 2", "t 1", "state", "nmi"
        )
        self.assertEqual(out1[0], "00")
        self.assertIn("vbl=0", out1[1])
        self.assertIn("snmi=1", out1[1])
        self.assertEqual(out1[2], "0")

        # 3) Read at (241, 2): returns 80, clears VBL, sets snmi=1.
        out2 = self.ppu.run(
            "warmup 0", "w 0 0x80", f"t {to_vbl + 2}", "r 2", "state", "nmi"
        )
        self.assertEqual(out2[0], "80")
        self.assertIn("vbl=0", out2[1])
        self.assertIn("snmi=1", out2[1])
        self.assertEqual(out2[2], "0")

        # 4) Read at (241, 3): returns 80, clears VBL, sets snmi=1.
        out3 = self.ppu.run(
            "warmup 0", "w 0 0x80", f"t {to_vbl + 3}", "r 2", "state", "nmi"
        )
        self.assertEqual(out3[0], "80")
        self.assertIn("vbl=0", out3[1])
        self.assertIn("snmi=1", out3[1])
        self.assertEqual(out3[2], "0")

        # 5) Read at (241, 4): returns 80, clears VBL, snmi=0 (normal clear).
        out4 = self.ppu.run(
            "warmup 0", "w 0 0x80", f"t {to_vbl + 4}", "r 2", "state", "nmi"
        )
        self.assertEqual(out4[0], "80")
        self.assertIn("vbl=0", out4[1])
        self.assertIn("snmi=0", out4[1])
        self.assertEqual(out4[2], "0")


class PpuRegisterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ppu = PpuSession(self.tmp.name)

    def test_warmup_ignores_ctrl_mask_scroll_addr_until_frame_end(self):
        out = self.ppu.run(
            # During warm-up: writes to 0, 1, 5, 6 are ignored (w stays 0).
            "w 0 0xFF",
            "w 1 0xFF",
            "w 5 0x12",
            "w 6 0x20",
            "state",
            # OAM registers ($2003/$2004) work immediately during warm-up.
            "w 3 0x00",
            "w 4 0x42",
            "oam 0",
            # End of first frame clears warming_up.
            f"t {FRAME_DOTS}",
            "w 5 0x12",
            "w 6 0x20",
            "state",
            # Reset re-enables warm-up locking.
            "reset",
            "w 5 0x77",
            "state",
        )
        self.assertIn("t=0000", out[0])
        self.assertIn("w=0", out[0])
        self.assertIn("warm=1", out[0])
        self.assertEqual(out[1], "42")
        self.assertIn("warm=0", out[2])
        self.assertIn("t=0020", out[2])  # $2005 set coarse X=2; $2006 (2nd write, w=1) overwrote low byte to 0x20
        self.assertIn("v=0020", out[2])
        self.assertIn("w=0", out[2])
        self.assertIn("warm=1", out[3])
        self.assertIn("t=0000", out[3])

    def test_io_latch_and_decay(self):
        out = self.ppu.run(
            "decay 10",
            "w 3 0x5A",
            "r 0",  # write-only returns latch without refreshing
            "r 1",
            "r 5",
            "r 6",
            "r 2",  # lower 5 bits come from latch (0x5A & 0x1F = 0x1A)
            "t 9",
            "r 0",  # still alive before dot 10
            "t 1",
            "r 0",  # decayed to 0 at dot 10
        )
        self.assertEqual(out, ["5A", "5A", "5A", "5A", "1A", "1A", "00"])

    def test_io_latch_per_bit_decay_2002_and_palette_2007(self):
        # Reading $2002 must not refresh low 5 open-bus bits.
        out_2002 = self.ppu.run(
            "decay 10",
            "w 2 0xFF",
            "t 5",
            "r 2",  # returns 0x1F; refreshes only bits 7-5 (to 0)
            "t 4",  # bits 4-0 at age 9 -> still alive
            "r 0",
            "t 1",  # bits 4-0 at age 10 -> decayed to 0
            "r 2",
        )
        self.assertEqual(out_2002, ["1F", "1F", "00"])

        # Reading palette via $2007 must not refresh high 2 open-bus bits.
        out_2007 = self.ppu.run(
            "warmup 0",
            "decay 10",
            *setup_vram_cmds(0x3F00, [0x2A]),
            "w 6 0x3F",
            "w 6 0x00",
            "w 2 0xFF",
            "t 5",
            "r 7",  # returns 0xC0 | 0x2A = 0xEA; refreshes only bits 5-0
            "t 4",  # bits 7-6 at age 9 -> still alive
            "r 0",
            "t 1",  # bits 7-6 at age 10 -> decayed to 0
            "r 0",
        )
        self.assertEqual(out_2007, ["EA", "EA", "2A"])

        # Reading OAM byte 2 ($2004) clears and refreshes bits 2-4 in io_latch.
        out_2004 = self.ppu.run(
            "w 3 0x02",
            "w 2 0xFF",
            "r 4",  # returns 0x00 (masked with 0xE3); refreshes all 8 bits
            "r 0",
        )
        self.assertEqual(out_2004, ["00", "00"])

    def test_scroll_and_addr_latch_t_v_x_w(self):
        out = self.ppu.run(
            "warmup 0",
            "w 0 0x03",  # nametable = 3 -> t bits 10-11 = 0x0C00
            "w 5 0x7D",  # X scroll: coarse=15 (0x0F), fine=5
            "state",
            "w 5 0x5E",  # Y scroll: coarse=11 (0x0B), fine=6
            "state",
            "r 2",  # clears w
            "state",
            "w 6 0x3D",  # addr high -> sets bits 8-13 = 0x3D (clears bit 14)
            "w 6 0xF0",  # addr low -> t=0x3DF0, v=0x3DF0
            "state",
        )
        self.assertIn("t=0C0F", out[0])
        self.assertIn("x=5", out[0])
        self.assertIn("w=1", out[0])
        self.assertIn("t=6D6F", out[1])
        self.assertIn("w=0", out[1])
        self.assertEqual(out[2], "1E")  # r 2 returns status | (io_latch & 0x1F)
        self.assertIn("w=0", out[3])
        self.assertIn("v=3DF0", out[4])
        self.assertIn("t=3DF0", out[4])
        self.assertIn("w=0", out[4])

    def test_2007_buffer_increment_and_palette_special_case(self):
        out = self.ppu.run(
            "warmup 0",
            # Write AB, CD to nametable $2000 and EF to $2020 (stride 32 test).
            *setup_vram_cmds(0x2000, [0xAB, 0xCD]),
            "w 0 0x04",  # +32 increment
            *setup_vram_cmds(0x2000, [0xAB]),
            "w 7 0xEF",  # lands at $2020
            "w 0 0x00",  # back to +1
            "w 6 0x20",
            "w 6 0x00",
            "r 7",  # stale buffer (00), fills AB
            "t 6",
            "r 7",  # AB, fills CD
            "t 6",
            "r 7",  # CD
            "w 0 0x04",
            "w 6 0x20",
            "w 6 0x00",
            "t 6",
            "r 7",  # fills AB
            "t 6",
            "r 7",  # AB, fills EF from $2020
            "t 6",
            "r 7",  # EF
            # Palette special case: writes mirrored byte beneath $3F00 at $2F00.
            "w 0 0x00",
            *setup_vram_cmds(0x2F00, [0x99]),
            *setup_vram_cmds(0x3F00, [0x1A]),
            "w 6 0x3F",
            "w 6 0x00",
            "w 3 0xC0",  # set io_latch top 2 bits = 11 after $2006 writes
            "r 7",  # returns (0xC0 | 0x1A) = 0xDA immediately, buffers 0x99 from $2F00
            "w 6 0x20",
            "w 6 0x00",
            "t 6",
            "r 7",  # returns buffered 0x99!
        )
        self.assertEqual(out, ["00", "AB", "CD", "00", "AB", "EF", "DA", "99"])

    def test_2007_during_rendering_increments_coarse_x_and_y(self):
        out = self.ppu.run(
            "warmup 0",
            "w 1 0x08",  # rendering on
            "w 6 0x20",
            "w 6 0x00",
            "t 10",  # inside visible scanline 0
            "state",
            "r 7",
            "t 6",   # finish 6-dot $2007 read state machine (which increments v)
            "state",
        )
        # Before: v has coarse X = 1, fine Y = 0.
        self.assertIn("v=2001", out[0])
        # After $2007 read during rendering: coarse X -> 2, fine Y -> 1 (v=3002).
        self.assertIn("v=3002", out[2])

    def test_2004_oam_mask_and_during_rendering(self):
        out = self.ppu.run(
            "warmup 0",
            "w 3 0x00",
            "w 4 0x11",
            "w 4 0x22",
            "w 4 0xFF",  # byte 2: bits 2-4 unimplemented -> masked to E3
            "w 4 0x44",
            "w 3 0x02",
            "r 4",
            "oam 2",
            # Enable rendering and advance into dots 1..64 of scanline 0.
            "w 1 0x18",
            "w 3 0x02",
            "t 10",
            "r 4",  # secondary OAM clear phase -> FF
            "w 4 0x99",  # ignored, bumps oam_addr = (2 + 4) & FC = 04
            "state",
            "oam 2",
        )
        self.assertEqual(out[0], "E3")
        self.assertEqual(out[1], "E3")
        self.assertEqual(out[2], "FF")
        self.assertIn("oam=04", out[3])
        self.assertEqual(out[4], "E3")


class PpuPaletteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ppu = PpuSession(self.tmp.name)

    def test_palette_mirroring(self):
        out = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x3F10, [0x0F]),
            *setup_vram_cmds(0x3F14, [0x11]),
            *setup_vram_cmds(0x3F18, [0x22]),
            *setup_vram_cmds(0x3F1C, [0x33]),
            "pal 0x00",
            "pal 0x04",
            "pal 0x08",
            "pal 0x0C",
            *setup_vram_cmds(0x3F00, [0x2A]),
            "w 6 0x3F",
            "w 6 0x10",
            "r 7",
        )
        self.assertEqual(out, ["0F", "11", "22", "33", "2A"])

    def test_greyscale_emphasis_and_backdrop_hack(self):
        out = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x3F00, [0x16, 0x27, 0x38, 0x0D]),
            "w 1 0x00",  # rendering off
            "w 6 0x3F",
            "w 6 0x02",  # v points at $3F02 (0x38)
            "t 6",  # dot 5 emits pixel (0, 0)
            "px 0 0",
            # Enable greyscale (bit 0) + red & blue emphasis (0xA0)
            "w 1 0xA1",
            "t 3",  # emits pixels 1 to 3: greyscale is new for x=2 on, whose colour comes next
            "px 1 0",
            "px 2 0",
            "px 3 0",
            # Point v outside palette -> backdrop $3F00 (0x16 & 0x30 = 0x10, emphasis 0x140 -> 0x150)
            "w 6 0x20",
            "W 6 0x00",
            "t 8",  # the colour of x=5 is read next, and the new `v` counts from the fifth dot on
            "px 8 0",
            "px 9 0",
            # Greyscale also masks $2007 palette reads.
            "w 6 0x3F",
            "w 6 0x02",
            "r 7",
        )
        self.assertEqual(out[0], "038")
        self.assertEqual(out[1:3], ["038", "030"])  # the emphasis counts when M2 falls, two dots on
        self.assertEqual(out[3], "170")  # (0xA0 << 1) | (0x38 & 0x30) = 0x140 | 0x30
        self.assertEqual(out[4:6], ["170", "150"])  # 0x140 | 0x10
        self.assertEqual(out[6], "30")  # top 2 bits from io_latch 0x00 + (0x38 & 0x30)

    def test_ppudata_back_to_back_read_cooldown(self):
        # https://www.nesdev.org/wiki/PPU_registers#PPUDATA
        # Two $2007 reads in neighbouring CPU cycles (e.g. an indexed read's dummy and its
        # real read) both count in this position of the clocks: the first ends a dot early, and
        # the CPU sees its address's low byte on the PPU's bus. blargg's double_2007_read.nes,
        # whose readme lists what consoles print, has "02 44 55 66 77" for it: a second read of
        # $02 (the low byte of $2002), and then the byte after the one that was passed over
        # (tests/test_clock_edges.py runs it in all four positions). This test said before that
        # the second read is lost, which is what happens in one of the other positions.
        # https://github.com/christopherpow/nes-test-roms/tree/master/dmc_dma_during_read4
        out = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2000, [0x11, 0x22, 0x33, 0x44, 0x55]),
            "w 6 0x20",
            "w 6 0x01",
            "r 7",  # buffers 0x22, v -> $2002
            "t 6",
            "R 7",  # returns 0x22; the PPU's own half is under way
            "t 3",  # only 1 CPU cycle later
            "R 7",  # the buffer still has 0x22 as the PPU is selected,
            "t 1",  # but the first read ends in the dot that begins before the CPU takes the byte
            "pins 0",  # and the CPU gets the address on the bus
            "t 8",
            "r 7",  # returns 0x44, so v had come to $2003 and $2004; buffers 0x55
            "t 6",
            "r 7",  # returns 0x55
        )
        self.assertEqual(out, ["00", "22", "22", "02", "44", "55"])

    def test_greyscale_counts_as_the_colour_is_read(self):
        # https://www.nesdev.org/wiki/PPU_rendering
        # Dot x + 3 reads the colour of column x, with greyscale as it is at the dot's end, and dot
        # x + 5 puts it on the screen: the last two columns come in dots 259 and 260. Read from
        # the 2C02's netlist (docs/semantics-ppu.md).
        out = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x3F00, [0x16]),  # backdrop 0x16; greyscale -> 0x10
            "w 6 0x20",
            "w 6 0x00",  # point v outside palette so backdrop $3F00 is shown
            "w 1 0x00",
            "t 10",      # dots 0 to 9 have run: the colours of x=0..5 are read
            "w 1 0x01",  # greyscale on, as dot 9 ends
            "t 4",
            "px 5 0",
            "px 6 0",
            "t 247",     # through dot 260
            "px 254 0",
            "px 255 0",
        )
        self.assertEqual(out, ["016", "010", "010", "010"])


class PpuRenderingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.chr = make_test_chr()
        self.ppu = PpuSession(self.tmp.name, chr_data=self.chr, flags6=1)  # vertical mirroring

    def _compare_scene(
        self, nt0, nt1, pal, oam, ctrl=0, mask=0x1E, scroll_x=0, scroll_y=0, base_nt=0
    ):
        cmds = ["warmup 0"]
        cmds.extend(setup_vram_cmds(0x2000, nt0))
        cmds.extend(setup_vram_cmds(0x2400, nt1))
        cmds.extend(setup_vram_cmds(0x3F00, pal))
        cmds.extend(setup_oam_cmds(oam))
        cmds.extend([
            f"w 0 0x{ctrl | base_nt:02X}",
            f"w 5 0x{scroll_x:02X}",
            f"w 5 0x{scroll_y:02X}",
            f"w 1 0x{mask:02X}",
            # Frame 0's pre-render line copies t->v and prefetches tiles 0-1;
            # frame 1 (odd, rendering on) is then rendered cleanly from (0, 0).
            f"t {FRAME_DOTS}",
            f"t {ODD_FRAME_DOTS}",
            "dump",
        ])
        actual = parse_dump(self.ppu.run(*cmds))
        expected = reference_frame(
            self.chr,
            [nt0, nt1],
            pal,
            oam,
            ctrl=ctrl,
            mask=mask,
            scroll_x=scroll_x,
            scroll_y=scroll_y,
            base_nt=base_nt,
            mirroring="vertical",
        )
        for y in range(240):
            if actual[y] != expected[y]:
                for x in range(256):
                    if actual[y][x] != expected[y][x]:
                        self.fail(
                            f"pixel mismatch at ({x}, {y}): got {actual[y][x]:03X}, expected {expected[y][x]:03X}"
                        )

    def test_static_background_and_attributes(self):
        nt0 = [0] * 1024
        nt1 = [0] * 1024
        for ty in range(30):
            for tx in range(32):
                nt0[ty * 32 + tx] = ((tx + ty) % 4) + 1
        for i in range(64):
            nt0[0x3C0 + i] = 0xE4  # distinct palette (0,1,2,3) in each quadrant
        pal = [
            0x0F, 0x01, 0x11, 0x21,
            0x0F, 0x06, 0x16, 0x26,
            0x0F, 0x09, 0x19, 0x29,
            0x0F, 0x0C, 0x1C, 0x2C,
            0x0F, 0x02, 0x12, 0x22,
            0x0F, 0x04, 0x14, 0x24,
            0x0F, 0x07, 0x17, 0x27,
            0x0F, 0x0A, 0x1A, 0x2A,
        ]
        self._compare_scene(nt0, nt1, pal, [], ctrl=0, mask=0x0A)

    def test_hidden_layer_does_not_cover_the_other(self):
        # A layer that $2001 has off is transparent: it leaves no hole in the
        # layer that is on, in front or behind.
        # https://www.nesdev.org/wiki/PPU_registers#PPUMASK
        # https://www.nesdev.org/wiki/PPU_rendering#Preface
        nt0 = [2 + (i % 2) for i in range(960)] + [0xE4] * 64
        nt1 = [0] * 1024
        pal = [
            0x0F, 0x01, 0x11, 0x21, 0x00, 0x06, 0x16, 0x26,
            0x00, 0x09, 0x19, 0x29, 0x00, 0x0C, 0x1C, 0x2C,
            0x0F, 0x02, 0x12, 0x22, 0x00, 0x04, 0x14, 0x24,
            0x00, 0x07, 0x17, 0x27, 0x00, 0x0A, 0x1A, 0x2A,
        ]
        oam = [(40, 1, i % 4 | (0x20 if i % 2 else 0), 3 + i * 21) for i in range(8)]
        oam += [(90, 3, i % 4 | (0x00 if i % 2 else 0x20), 9 + i * 13) for i in range(8)]
        for mask in (0x0A, 0x0E, 0x08, 0x14, 0x16, 0x10, 0x1E):
            with self.subTest(mask=f"{mask:02X}"):
                self.setUp()
                self._compare_scene(nt0, nt1, pal, oam, mask=mask)

    def test_scrolled_background_crossing_nametables(self):
        nt0 = [0] * 1024
        nt1 = [0] * 1024
        for ty in range(30):
            for tx in range(32):
                nt0[ty * 32 + tx] = 2 if (tx + ty) % 2 == 0 else 3
                nt1[ty * 32 + tx] = 4 if (tx ^ ty) & 1 else 1
        for i in range(64):
            nt0[0x3C0 + i] = 0x1B
            nt1[0x3C0 + i] = 0xB1
        pal = [0x0D] + [i & 0x3F for i in range(1, 32)]
        pal[0x10], pal[0x14], pal[0x18], pal[0x1C] = pal[0x00], pal[0x04], pal[0x08], pal[0x0C]
        self._compare_scene(
            nt0, nt1, pal, [], ctrl=0, mask=0x0A, scroll_x=133, scroll_y=77, base_nt=1
        )

    def test_8x8_sprites_flips_priority_and_clipping(self):
        nt0 = [0] * 1024
        nt1 = [0] * 1024
        for ty in range(30):
            for tx in range(32):
                nt0[ty * 32 + tx] = 2 if (tx % 3 == 0) else 0
        pal = [
            0x0F, 0x01, 0x11, 0x21,
            0x0F, 0x06, 0x16, 0x26,
            0x0F, 0x09, 0x19, 0x29,
            0x0F, 0x0C, 0x1C, 0x2C,
            0x0F, 0x15, 0x25, 0x35,
            0x0F, 0x17, 0x27, 0x37,
            0x0F, 0x19, 0x29, 0x39,
            0x0F, 0x1B, 0x2B, 0x3B,
        ]
        oam = [
            # Behind BG sprite overlapping BG and front sprite 1 (tests masking quirk!).
            (20, 3, 0x20, 24),
            # Front sprite overlapping sprite 0.
            (20, 4, 0x01, 26),
            # Normal, H-flip, V-flip, HV-flip
            (50, 2, 0x00, 10),
            (50, 2, 0x41, 30),
            (50, 2, 0x82, 50),
            (50, 2, 0xC3, 70),
            # Left-edge sprite to test clipping (x = 4).
            (80, 3, 0x02, 4),
        ]
        # Left clipping enabled for BG & sprites (mask = 0x18).
        self._compare_scene(nt0, nt1, pal, oam, ctrl=0x08, mask=0x18)

    def test_eight_sprites_on_one_line_are_all_drawn(self):
        # https://www.nesdev.org/wiki/PPU_sprite_evaluation ("Cycles 257-320: Sprite
        # fetches (8 sprites total, 8 cycles per sprite)"): each of the eight sprites of
        # a line is loaded from its own four bytes of secondary OAM. The eighth used to
        # be loaded from its X byte alone, because the secondary-OAM address wraps from
        # 31 to 0 on that sprite's last fetch step (issue #30).
        nt0 = [0] * 1024
        nt1 = [0] * 1024
        pal = [
            0x0F, 0x01, 0x11, 0x21,
            0x0F, 0x06, 0x16, 0x26,
            0x0F, 0x09, 0x19, 0x29,
            0x0F, 0x0C, 0x1C, 0x2C,
            0x0F, 0x15, 0x25, 0x35,
            0x0F, 0x17, 0x27, 0x37,
            0x0F, 0x19, 0x29, 0x39,
            0x0F, 0x1B, 0x2B, 0x3B,
        ]
        oam = []
        # Eight on lines 50..57. The eighth's X (120) is not one of those rows, so the
        # old code dropped it.
        for i in range(8):
            oam.append((49, 2, i & 3, 8 + 16 * i))
        # Eight on lines 101..108. The eighth's X (104) is one of those rows, so the old
        # code kept it on some lines but took its palette, priority and flip from X.
        for i in range(7):
            oam.append((100, 2, 0x40 | (i & 3), 8 + 12 * i))
        oam.append((100, 2, 0x03, 104))
        self._compare_scene(nt0, nt1, pal, oam, ctrl=0x08, mask=0x18)

    def test_8x16_sprites(self):
        nt0 = [0] * 1024
        nt1 = [0] * 1024
        pal = [0x0F] + [(i * 3) & 0x3F for i in range(1, 32)]
        pal[0x10], pal[0x14], pal[0x18], pal[0x1C] = pal[0x00], pal[0x04], pal[0x08], pal[0x0C]
        oam = [
            (10, 0x02, 0x00, 20),  # table 0, tiles 2 & 3
            (10, 0x03, 0x81, 40),  # table 1, tiles 2 & 3, v-flipped
            (40, 0x05, 0xC2, 60),  # table 1, tiles 4 & 5, hv-flipped
        ]
        self._compare_scene(nt0, nt1, pal, oam, ctrl=0x20, mask=0x1E)


class PpuSpriteFlagTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        # Tile 1 is solid opaque pixel 1 (all 0xFF/0x00).
        chr_buf = bytearray(8192)
        chr_buf[16:24] = b"\xFF" * 8
        # Tile 2 has only its rightmost pixel (x=7) opaque.
        chr_buf[32:40] = b"\x01" * 8
        self.ppu = PpuSession(self.tmp.name, chr_data=bytes(chr_buf))

    def test_sprite0_hit_exact_dot_and_behind_bg(self):
        nt0 = [1] * 960 + [0] * 64  # solid opaque BG everywhere
        oam = [(10, 1, 0x20, 40)]  # sprite 0 at y=11, x=40, behind BG
        out = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2000, nt0),
            *setup_oam_cmds(oam),
            "w 1 0x1E",
            # Advance to scanline 11, dot 41 (just before pixel x=40 runs).
            f"t {11 * 341 + 41}",
            "state",
            "t 1",  # runs dot 41 (pixel x=40) -> latches sprite0_hit_pending
            "state",
            "t 1",  # runs dot 42 -> sprite0_hit visible (1-dot pipeline delay)
            "state",
        )
        self.assertIn("s0=0", out[0])
        self.assertIn("s0=0", out[1])
        self.assertIn("s0=1", out[2])

    def test_sprite0_hit_suppressed_at_x255_and_left_edge(self):
        nt0 = [1] * 960 + [0] * 64
        # Case 1: only pixel x=255 overlaps (tile 2 at x=248).
        out1 = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2000, nt0),
            *setup_oam_cmds([(10, 2, 0x00, 248)]),
            "w 1 0x1E",
            f"t {12 * 341}",
            "state",
        )
        self.assertIn("s0=0", out1[0])

        # Case 2: x=0..7 with bg left clip disabled -> no hit.
        out2 = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2000, nt0),
            *setup_oam_cmds([(10, 1, 0x00, 0)]),
            "w 1 0x1C",  # bg left clip off, spr left clip on
            f"t {11 * 341 + 9}",  # past x=7
            "state",
            "t 1",  # x=8 hits? Sprite ends at x=7, so still 0!
            "state",
        )
        self.assertIn("s0=0", out2[0])
        self.assertIn("s0=0", out2[1])

        # Case 3: x=0..7 with both left enables on -> hit at x=0 (visible 1 dot later)!
        out3 = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2000, nt0),
            *setup_oam_cmds([(10, 1, 0x00, 0)]),
            "w 1 0x1E",
            f"t {11 * 341 + 3}",  # ran dot 1 (x=0) and dot 2 (pipeline delay)
            "state",
        )
        self.assertIn("s0=1", out3[0])

    def test_sprite_overflow_and_diagonal_bug(self):
        # 9 sprites on scanline 11 (Y=10).
        oam_normal = [(10, 1, 0x00, i * 16) for i in range(9)]
        out = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam_normal),
            "w 1 0x10",
            f"t {11 * 341}",
            "state",
            f"t {(261 - 11) * 341 + 2}",  # past pre-render dot 1 -> clears ovf
            "state",
        )
        self.assertIn("ovf=1", out[0])
        self.assertIn("ovf=0", out[1])

        # Diagonal bug: 8 sprites at Y=10 (n=0..7).
        # Sprite 8 (n=8) has Y=200 (not in range), m=0 -> bug increments n=9, m=1!
        # Sprite 9 (n=9) has Y=200, tile=10 (in range at scanline 10, evaluated as Y)!
        oam_bug = [(10, 1, 0x00, i * 16) for i in range(8)]
        oam_bug.append((200, 0x00, 0x00, 0))
        oam_bug.append((200, 10, 0x00, 0))
        out_bug = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam_bug),
            "w 1 0x10",
            f"t {11 * 341}",
            "state",
        )
        self.assertIn("ovf=1", out_bug[0])


class PpuAccuracyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        chr_buf = bytearray(8192)
        # Tile 1: solid color 1 (lo=FF, hi=00).
        chr_buf[16:24] = b"\xFF" * 8
        # Tile 2: solid color 3 (lo=FF, hi=FF) — used for sprite 0 and hybrid NT.
        chr_buf[32:40] = b"\xFF" * 8
        chr_buf[40:48] = b"\xFF" * 8
        # Tile 3: single pixel at (0, 0) color 3.
        chr_buf[48:49] = b"\x80"
        chr_buf[56:57] = b"\x80"
        # Tile 4: single pixel at (0, 5) color 3 (for pre-render 261 & 0xFF == 5 fetch).
        chr_buf[64 + 5] = 0x80
        chr_buf[72 + 5] = 0x80
        # Tile 5: all zero except row 0x0F? Put 0xFF at $0FF0..$0FFF for ALE+Read.
        chr_buf[0x0FF0:0x1000] = b"\xFF" * 16
        # Tile $E3: solid color 3 (for misaligned OAM where attr bits 2-4 are masked).
        chr_buf[0xE3 * 16 : 0xE3 * 16 + 16] = b"\xFF" * 16
        self.ppu = PpuSession(self.tmp.name, chr_data=bytes(chr_buf))

    def test_bg_serial_in_shifts_ones_into_high_bitplane(self):
        # Empty nametable with palette color 2 = 0x30 (white), color 0 = 0x0F (black).
        # Skip load_shifters at dot 8 by disabling rendering across dot 8, leaving
        # serial-in 1 bits in shift_pat_hi to emit pixel color 2.
        out = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x3F00, [0x0F, 0x11, 0x30, 0x26]),
            "w 6 0x20",
            "w 6 0x00",
            "w 1 0x0A",  # BG on (takes effect after 5 dots)
            "t 262",     # Advance past frame 0 dots? Stay on line 0: t 10 -> dot 10
            "pos",
        )
        self.assertEqual(out[0], "0 262 0")
        # Run a fresh session on scanline 1 with clean prefetch of tile 0.
        ppu = PpuSession(self.tmp.name, chr_data=bytes(8192))
        out2 = ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x3F00, [0x0F, 0x11, 0x30, 0x26]),
            "w 6 0x20",
            "w 6 0x00",
            "w 1 0x0A",
            "t 341",     # Scanline 1, dot 0 (rendering active)
            "t 13",      # Scanline 1, dot 13 -> write disable at dot 13, effective after dot 14 (skips dot 16 load!)
            "w 1 0x00",
            "t 14",      # Scanline 1, dot 27 -> write enable at dot 27, effective after dot 28
            "w 1 0x0A",
            "t 30",      # Emit past dots 29..40; shifted-in 1s from shift_pat_hi emit palette color 2 (0x30)
            "dump 1 2",
        )
        row = [int(out2[0][i : i + 3], 16) for i in range(0, len(out2[0]), 3)]
        self.assertIn(0x030, row, "expected serial-in color 2 (0x030) pixel from shift_pat_hi")

    def test_hybrid_address_nt_fetch_uses_new_high_and_old_low(self):
        # Put tile 2 (solid color 3) at $2319; nametable $2000 is all tile 0.
        # Write $2300 via $2006 so that v takes it at the end of dot 185 of scanline 1,
        # between the fetch's ALE and its RD, which gets ($2300 & $3F00) | 0x19 = $2319.
        out = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2319, [0x02]),
            *setup_vram_cmds(0x3F00, [0x0F, 0x11, 0x21, 0x31]),
            "w 6 0x20",
            "w 6 0x00",
            "w 1 0x0A",
            f"t {341 + 183}",  # Scanline 1, dot 182 has run
            "w 6 0x23",
            "w 6 0x00",        # v_copy_delay = 3 -> v follows as dot 185 ends
            "t 30",            # Tile 25 emits at x=200..207 on scanline 1
            "px 200 1",
        )
        self.assertEqual(out[0], "031")

    def test_arbitrary_sprite_zero_and_misaligned_oam_realign(self):
        # Solid BG at $2000; sprite 32 (OAM $80) at (y=0, tile=2, attr=0, x=8).
        # Setting $2003 = $80 before dot 65 of scanline 0 makes sprite 32 be
        # evaluated at dot 66 and trigger sprite 0 hit on scanline 1.
        nt = [1] * 960 + [0] * 64
        oam = [(0xFF, 0xFF, 0xFF, 0xFF)] * 64
        oam[32] = (0x00, 0x02, 0x00, 0x08)
        out = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2000, nt),
            *setup_oam_cmds(oam),
            "w 1 0x1E",
            "t 10",      # Scanline 0, dot 10 (rendering active, before dot 65)
            "w 3 0x80",
            f"t {341 + 20}",  # Scanline 1, dot 30 (past x=8)
            "state",
        )
        self.assertIn("s0=1", out[0])

        # Misaligned OAM realignment on out-of-range Y: start at OAM $01.
        # $01..$18 = 6 in-range sprites, $19 = $80 (out of range -> (0x19+4)&0xFC = $1C),
        # $1C, $20, $24 = 3 more in-range sprites -> overflow flag set!
        cmds = ["warmup 0", "w 3 0x00"]
        buf = [0xFF] * 256
        for i in range(6):
            base = 1 + i * 4
            buf[base : base + 4] = [0x00, 0xE3, 0x00, 0x00]
        buf[0x19] = 0x80
        for base in (0x1C, 0x20, 0x24):
            buf[base : base + 4] = [0x00, 0xE3, 0x00, 0x00]
        for b in buf:
            cmds.append(f"w 4 0x{b:02X}")
        cmds.extend([
            "w 1 0x10",
            "t 10",
            "w 3 0x01",
            "t 331",  # Finish scanline 0
            "state",
        ])
        out2 = self.ppu.run(*cmds)
        self.assertIn("ovf=1", out2[0])

    def test_misaligned_oam2_address_and_frozen_overflow(self):
        # Fill OAM with 8 distinct sprites on scanline 0..7 so secondary OAM is full.
        oam = [(i, 0x21 + i * 0x20, 0x22 + i * 0x20, 0x23 + i * 0x20) for i in range(8)]
        # Wait to scanline 7 (all 8 sprites in range on scanline 7).
        # Under normal operation, $2004 during dots 321..340 reads secondary_oam[0] (0x00).
        out_norm = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x18",
            f"t {7 * 341 + 324}",
            "r 4",
        )
        self.assertEqual(out_norm[0], "00")

        # Disable rendering briefly during sprite fetch (effective dots 269..286),
        # pausing oam2_addr at 7 so by dot 324 it reads secondary_oam[0x18] = 0x06.
        out_mis = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x18",
            f"t {7 * 341 + 267}",  # write disable at dot 267 -> takes effect after dot 268 (2-dot delay)
            "w 1 0x00",
            "t 18",                # dot 285 -> write enable takes effect after dot 286
            "w 1 0x18",
            "t 39",                # dot 324
            "r 4",
        )
        self.assertEqual(out_mis[0], "06")

    def test_oam_row_corruption_deferred_until_dot_1(self):
        # Row 0 holds marker 0x00; other bytes hold 0xFF.
        # Disable rendering at dot 3 (effective after dot 7, when oam2_addr = 3).
        # Row 3 must NOT be corrupted immediately, and MUST equal row 0 after dot 1
        # of the pre-render line with rendering enabled.
        oam = [(0x00, 0xFF, 0xFF, 0xFF)] + [(0xFF, 0xFF, 0xFF, 0xFF)] * 63
        out = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",
            "t 10",      # rendering becomes active after dot 1 (oam2_addr increments on dots 2, 4, 6, 8, 10 -> 5)
            "w 1 0x00",  # effective after dot 11 (2-dot delay)
            "t 10",
            "oam 40",    # row 5 byte 0 before re-enable: still FF
            f"t {260 * 341}",
            "w 1 0x10",  # re-enable before pre-render dot 1
            f"t {341}",
            "oam 40",    # row 5 byte 0 after pre-render dot 1: copied from row 0 (00)
        )
        self.assertEqual(out, ["FF", "00"])

    def test_stale_sprite_counters_tick_during_fblank_and_dot339_reset(self):
        # Solid BG everywhere; sprite 0 at y=4 (scanline 5), tile=2, x=0xFE.
        # Disable rendering briefly during scanline 5 dots 15..33; sprite counter
        # still decrements so sprite 0 hit still occurs at x=0xFE.
        nt = [1] * 960 + [0] * 64
        oam = [(4, 2, 0x00, 0xFE)]
        out = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2000, nt),
            *setup_oam_cmds(oam),
            "w 1 0x1E",
            f"t {5 * 341 + 10}",
            "w 1 0x00",
            "t 18",
            "w 1 0x1E",
            "t 260",
            "state",
        )
        self.assertIn("s0=1", out[0])

    def test_ale_read_conflict_fills_buffer_and_holds_latch(self):
        # Fill nametable with $F0 (transparent) and attribute table with $FF.
        # Time $2007 read on dot 224 so the 6-dot state machine asserts RD on
        # dot 229 (BG PT0 ALE), causing ALE+RD conflict: octal latch holds $FF,
        # read buffer gets $FF from $0FFF, and dot 230 reads $FF into tile 30.
        nt = [0xF0] * 960 + [0xFF] * 64
        out = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2000, nt),
            *setup_vram_cmds(0x3F00, [0x0F, 0x21, 0x22, 0x23, 0x0F, 0x21, 0x22, 0x23, 0x0F, 0x21, 0x22, 0x23, 0x0F, 0x21, 0x22, 0x23]),
            "w 6 0x20",
            "w 6 0x00",
            "w 1 0x0A",
            f"t {341 + 224}",  # Scanline 1, dot 224
            "r 7",             # Triggers 6-dot state machine -> conflict at dot 229
            "t 40",            # Tile 30 renders at x=240..247 with color 1 (0x21)
            "px 244 1",
        )
        self.assertEqual(out[1], "021")

    def test_prerender_dot0_oamaddr_ge_8_copies_row0(self):
        # On NTSC 2C02C/E/G/H, leaving OAMADDR >= 8 when rendering starts at
        # pre-render dot 0 copies the 8 bytes at OAMADDR & $F8 to row 0 (OAM 0..7).
        # https://www.nesdev.org/wiki/PPU_registers#OAMADDR_precautions
        oam = [
            (0xAA, 0xBB, 0x00, 0xDD),
            (0x11, 0x22, 0x00, 0x33),
            (0x44, 0x55, 0x00, 0x66),
            (0x77, 0x88, 0x00, 0x99),
            (0x42, 0x53, 0x01, 0x77),  # offset 0x10 (row 2)
        ]
        out = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",             # rendering enabled
            f"t {261 * 341 - 1}",   # just before pre-render dot 0
            "w 3 0x10",             # OAMADDR = $10 (row 2)
            "t 2",                  # run pre-render dot 0 and dot 1
            "oam 0",
            "oam 1",
            "oam 2",
            "oam 3",
        )
        self.assertEqual(out, ["42", "53", "01", "77"])

    def test_2004_prerender_fetch_and_scanline0_dot0_latch(self):
        # Pre-render dots 257..=340 read secondary_oam[oam2_addr & 31], and
        # dots 321..=340 refresh oam_read_latch so scanline 0 dot 0 sees
        # secondary_oam[0] rather than slot 7's X byte from dot 320.
        # https://www.nesdev.org/wiki/PPU_sprite_evaluation
        # https://www.nesdev.org/wiki/PPU_rendering#Pre-render_scanline_(-1_or_261)
        # Sprite 0 is off-screen on line 239 (oam[0] = 0x11), while sprite 1 is
        # in range on line 239 (secondary_oam[0] = 0xEE, secondary_oam[31] = 0xFF).
        oam = [(0x11, 0x34, 0x00, 0x56), (0xEE, 0x78, 0x00, 0x9A)] + [(0xFF, 0xFF, 0xFF, 0xFF)] * 62
        out = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",             # rendering enabled
            f"t {261 * 341}",       # run through frame 0 into pre-render line 261
            "t 324",                # pre-render dot 324 (secondary_oam[0] = 0xEE)
            "r 4",
            "t 17",                 # wrap to scanline 0 dot 0
            "r 4",
        )
        self.assertEqual(out, ["EE", "EE"])

    def test_odd_frame_skip_runs_last_dummy_nt_read_at_0_0(self):
        # On an NTSC odd frame with rendering enabled, jumping from (261, 339) to
        # (0, 0) executes the RD half of the 2nd unused nametable fetch at (0, 0)
        # instead of leaving dot 0 idle.
        # https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames
        chr_buf = bytearray(8192)
        for i in range(16):
            chr_buf[i] = 0x11  # CHR $0000..$000F = 0x11
        chr_buf[0x770] = 0x98  # row 0 of tile $77
        chr_buf[0x777] = 0x99
        ppu = PpuSession(self.tmp.name, chr_data=bytes(chr_buf))

        # Odd frame (frame 1): r 7 at (261, 335) completes at (0, 0) after skip.
        # Because (0, 0) performs the dummy NT RD, read_buffer gets NT $2002 (0x77)
        # rather than v & $3FFF = CHR $0002 (0x11).
        out_odd = ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2000, [0x77] * 16),
            "w 6 0x00",
            "w 6 0x00",
            "w 1 0x08",
            f"t {FRAME_DOTS}",           # Frame 0 (even) -> (0, 0) frame 1 (odd)
            f"t {261 * 341 + 335}",      # (261, 335) on odd frame
            "r 7",                       # ppudata_read_pending = 6 -> finishes at (0, 0)
            "t 6",                       # 335, 336, 337, 338, 339 (skip!), (0, 0)
            "pos",
            "w 1 0x00",
            "t 6",                       # rendering off, four CPU cycles after the read
            "r 7",                       # returns read_buffer filled at (0, 0)
        )
        self.assertEqual(out_odd[1], "0 1 2")
        self.assertEqual(out_odd[2], "77")

        # Even frame (frame 2): dot 340 is NOT skipped. The PPU then reads nothing for itself in
        # (0, 0), but "the value on the PPU address bus during this cycle appears to be the same
        # CHR address that is later used to fetch the low background tile byte starting at dot 5",
        # and so it is in a simulation of the 2C02's netlist (docs/semantics-ppu.md). A pending
        # $2007 read completing at (0, 0) holds /RD low while the PPU's ALE is open for that
        # address, so the latch takes the byte on the pins, the 0x77 of the fetch in dot 340, as
        # the address's low half: the read gets the byte at $0777. This test expected the byte at
        # v, 0x11, before the netlist was consulted.
        # https://www.nesdev.org/wiki/PPU_rendering#Cycle_0
        out_even = ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2000, [0x77] * 16),
            "w 6 0x00",
            "w 6 0x00",
            "w 1 0x08",
            f"t {FRAME_DOTS + ODD_FRAME_DOTS}",  # Frame 0 + Frame 1 -> (0, 0) frame 2 (even)
            f"t {261 * 341 + 336}",              # (261, 336) on even frame
            "r 7",                               # finishes at (0, 0) after dot 340 runs
            "t 6",                               # 336, 337, 338, 339, 340, (0, 0)
            "pos",
            "w 1 0x00",
            "t 6",
            "r 7",
        )
        self.assertEqual(out_even[1], "0 1 3")
        self.assertEqual(out_even[2], "99")

    def test_2007_during_rendering_no_double_increment_dot16_and_dot256(self):
        # When a deferred $2007 read completes on dot & 7 == 0 (or dot 256),
        # the relevant X / Y counter must not be double-incremented.
        # https://www.nesdev.org/wiki/PPU_scrolling#$2007_reads_and_writes
        def parse_v(line):
            for tok in line.split():
                if tok.startswith("v="):
                    return int(tok[2:], 16)
            raise AssertionError(f"missing v= in {line}")

        # Dot 16: horizontal increment coincides with $2007 read completion.
        out16 = self.ppu.run(
            "warmup 0",
            "w 6 0x20",
            "w 6 0x00",
            "w 1 0x08",
            f"t {341 + 11}",  # (1, 11): coarse_x=3, fine_y=1
            "state",
            "r 7",            # pending=6: finishes on dot 16 (step 0)
            "t 6",            # dots 11..16
            "state",
        )
        v0 = parse_v(out16[0])
        v1 = parse_v(out16[2])
        self.assertEqual((v1 & 0x001F), (v0 & 0x001F) + 1, "coarse X must increment once, not twice")
        self.assertEqual((v1 >> 12) & 7, ((v0 >> 12) & 7) + 1, "fine Y must increment once")

        # Dot 256: both horizontal and vertical increments coincide with $2007 read.
        out256 = self.ppu.run(
            "warmup 0",
            "w 6 0x20",
            "w 6 0x00",
            "w 1 0x08",
            f"t {341 + 251}",  # (1, 251)
            "state",
            "r 7",             # pending=6: finishes on dot 256
            "t 6",             # dots 251..256
            "state",
        )
        vb = parse_v(out256[0])
        va = parse_v(out256[2])
        # Coarse X wraps 31 -> 0 with bit 10 flip if needed; check +1 mod 32.
        self.assertEqual(va & 0x001F, ((vb & 0x001F) + 1) & 0x1F, "dot 256 coarse X must increment once")
        self.assertEqual((va >> 12) & 7, ((vb >> 12) & 7) + 1, "dot 256 fine Y must increment once")

    def test_tv_bitwise_and_conflict_2007_and_2006(self):
        # Simultaneous increment of v and copy from t bitwise-ANDs the conflicting
        # component(s) into BOTH t and v.
        # https://www.nesdev.org/wiki/Errata#Video
        def parse_vt(line):
            vals = {}
            for tok in line.split():
                if "=" in tok:
                    k, v = tok.split("=", 1)
                    vals[k] = v
            return int(vals["v"], 16), int(vals["t"], 16)

        def inc_x(v):
            if (v & 0x001F) == 31:
                return (v & ~0x001F) ^ 0x0400
            return (v + 1) & 0x7FFF

        def inc_y(v):
            if (v & 0x7000) != 0x7000:
                return (v + 0x1000) & 0x7FFF
            v &= ~0x7000
            y = (v & 0x03E0) >> 5
            if y == 29:
                y = 0
                v ^= 0x0800
            elif y == 31:
                y = 0
            else:
                y += 1
            return (v & ~0x03E0) | (y << 5)

        # 1) $2007 read completing on dot 257 (copy_horizontal): horizontal bits $041F conflict.
        out257 = self.ppu.run(
            "warmup 0",
            "w 6 0x20",
            "w 6 0x00",
            "w 1 0x08",
            f"t {341 + 252}",  # (1, 252)
            "w 0 0x01",        # t.nt_x = 1 ($0400)
            "w 5 0x50",        # t.coarse_x = 0x0A (first scroll write)
            "w 5 0x00",        # reset w=0
            "state",
            "r 7",             # pending=6: finishes on dot 257 (copy_horizontal!)
            "t 6",             # dots 252..257
            "state",
        )
        v_pre, t_pre = parse_vt(out257[0])
        v_post, t_post = parse_vt(out257[2])
        # Dot 256 increments X and Y once; dot 257's $2007 increments X and Y again, conflicting on $041F with t_pre.
        v_after_256 = inc_y(inc_x(v_pre))
        v_inc_257 = inc_y(inc_x(v_after_256))
        exp_h = v_inc_257 & t_pre & 0x041F
        self.assertEqual(v_post & 0x041F, exp_h)
        self.assertEqual(t_post & 0x041F, exp_h)
        self.assertNotEqual(t_post & 0x041F, t_pre & 0x041F, "t horizontal bits must be corrupted by bitwise AND")

        # 2) $2007 read completing on pre-render dot 280 (copy_vertical): vertical bits $7BE0 conflict.
        out280 = self.ppu.run(
            "warmup 0",
            "w 6 0x20",
            "w 6 0x00",
            "w 1 0x08",
            f"t {261 * 341 + 275}",  # (261, 275)
            "w 5 0x00",              # X scroll = 0
            "w 5 0xAD",              # Y scroll: coarse_y = 0x15, fine_y = 5 -> t vertical = $52A0
            "state",
            "r 7",                   # pending=6: finishes on dot 280 (copy_vertical!)
            "t 6",                   # dots 275..280
            "state",
        )
        v_pre2, t_pre2 = parse_vt(out280[0])
        v_post2, t_post2 = parse_vt(out280[2])
        exp_v = inc_y(v_pre2) & t_pre2 & 0x7BE0
        self.assertEqual(v_post2 & 0x7BE0, exp_v)
        self.assertEqual(t_post2 & 0x7BE0, exp_v)
        self.assertNotEqual(t_post2 & 0x7BE0, t_pre2 & 0x7BE0, "t vertical bits must be corrupted by bitwise AND")

    def test_2006_3f00_clocks_mmc3_a12(self):
        # With rendering disabled, writing $3F00 to $2006 must drive A12 high on
        # the external PPU address bus, clocking MMC3's IRQ counter when A12 was
        # previously low.
        # https://www.nesdev.org/wiki/PPU_rendering#PPU_address_bus_contents
        import os
        import tempfile
        from harness import ines, ratnes

        code = bytearray()
        def emit(*bs):
            code.extend(bs)

        emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)          # SEI; CLD; LDX #$FF; TXS
        emit(0xA9, 0x40, 0x8D, 0x17, 0x40)          # Disable APU frame IRQ
        # Two VBL waits so warm-up ends before writing $2006.
        for _ in range(2):
            emit(0x2C, 0x02, 0x20, 0x10, 0xFB)      # BIT $2002; BPL -5
        emit(0xA9, 0x80, 0x8D, 0x01, 0xA0)          # LDA #$80; STA $A001 (enable PRG RAM)
        emit(0x8D, 0x00, 0x60)                      # STA $6000 (running)
        emit(0xA9, 0xDE, 0x8D, 0x01, 0x60)          # Blargg signature $DE $B0 $61 at $6001..$6003
        emit(0xA9, 0xB0, 0x8D, 0x02, 0x60)
        emit(0xA9, 0x61, 0x8D, 0x03, 0x60)
        emit(0xA9, 0x00, 0x85, 0x00)                # LDA #$00; STA $00 (irq count)
        emit(0x8D, 0x00, 0xC0)                      # STA $C000 (IRQ latch = 0)
        emit(0x8D, 0x01, 0xC0)                      # STA $C001 (IRQ reload)
        emit(0x8D, 0x01, 0xE0)                      # STA $E001 (enable IRQ)
        # Drive A12 low ($0000) and wait > 3 M2 cycles.
        emit(0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)    # STA $2006; STA $2006 ($0000)
        emit(*([0xEA] * 12))                        # 12 NOPs (24 CPU cycles)
        emit(0x58)                                  # CLI
        # Drive A12 high via palette address $3F00.
        emit(0xA9, 0x3F, 0x8D, 0x06, 0x20)          # LDA #$3F; STA $2006
        emit(0xA9, 0x00, 0x8D, 0x06, 0x20)          # LDA #$00; STA $2006
        emit(*([0xEA] * 6))                         # wait for IRQ delivery
        # $00 is nonzero iff IRQ fired; report 0x00 (pass) or 0x01 (fail) at $6000.
        emit(0xA5, 0x00, 0xF0, 0x04)                # LDA $00; BEQ fail
        emit(0xA9, 0x00, 0xF0, 0x02)                # LDA #$00; BEQ store
        emit(0xA9, 0x01)                            # fail: LDA #$01
        emit(0x8D, 0x00, 0x60)                      # store: STA $6000
        emit(0x4C, 0x00, 0xE0)                      # spin (patched below)
        spin_addr = 0xE000 + len(code) - 3
        code[-2] = spin_addr & 0xFF
        code[-1] = (spin_addr >> 8) & 0xFF

        irq_addr = 0xE000 + len(code)
        emit(0x48, 0xA9, 0x00, 0x8D, 0x00, 0xE0)    # PHA; LDA #$00; STA $E000 (ack)
        emit(0xE6, 0x00, 0x68, 0x40)                # INC $00; PLA; RTI

        prg = bytearray([0xEA] * 32768)
        prg[0x6000:0x6000 + len(code)] = code
        prg[0x7FFC:0x7FFE] = bytes([0x00, 0xE0])
        prg[0x7FFE:0x8000] = bytes([irq_addr & 0xFF, (irq_addr >> 8) & 0xFF])
        rom = ines(prg, mapper=4)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "mmc3_3f00.nes")
            with open(path, "wb") as f:
                f.write(rom)
            res = ratnes("run", path, "--blargg", "--cycles", 200000)
        self.assertEqual(res.returncode, 0, res.stdout.decode(errors="replace") + res.stderr.decode(errors="replace"))

    def test_end_of_picture_drives_v_to_mmc3_a12(self):
        # "During VBlank and when rendering is disabled, the value on the PPU address bus is the
        # current value of the v register", and bit 12 of `v` is the lowest bit of fine Y. With
        # both pattern tables at $0000 A12 stays low in the picture. After it A12 rises when the
        # vertical scroll is odd, and an MMC3 counts once a frame; when it is even, never.
        # https://www.nesdev.org/wiki/PPU_rendering#PPU_address_bus_contents
        # https://www.nesdev.org/wiki/PPU_scrolling#PPU_internal_registers
        import os
        import tempfile
        from harness import ines, ratnes

        def count(scroll_y):
            code = bytearray()
            code += bytes.fromhex("78 D8 A2 FF 9A A9 40 8D 17 40")      # SEI; CLD; no frame interrupts
            code += bytes.fromhex("2C 02 20 10 FB 2C 02 20 10 FB")      # two vertical blanks
            code += bytes.fromhex("A9 00 85 00 85 01 8D 05 20")         # both counts 0; X scroll 0
            code += bytes.fromhex("8D 00 C0 8D 01 C0 8D 01 E0 58")      # an interrupt at every clock; CLI
            code += bytes([0xA9, scroll_y, 0x8D, 0x05, 0x20])           # Y scroll
            code += bytes.fromhex("A9 18 8D 01 20 A9 80 8D 00 20")      # rendering on; NMI on
            spin = 0xE000 + len(code)
            code += bytes([0x4C, spin & 0xFF, spin >> 8])
            irq = 0xE000 + len(code)
            code += bytes.fromhex("48 A9 00 8D 00 E0 8D 01 E0 E6 00 68 40")       # acknowledge; INC $00
            nmi = 0xE000 + len(code)
            code += bytes.fromhex("E6 01 40")                           # INC $01
            prg = bytearray([0xEA] * 32768)
            prg[0x6000:0x6000 + len(code)] = code
            prg[0x7FFA:0x8000] = bytes([nmi & 0xFF, nmi >> 8, 0x00, 0xE0, irq & 0xFF, irq >> 8])
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "mmc3_v.nes")
                with open(path, "wb") as f:
                    f.write(ines(prg, mapper=4))
                res = ratnes("run", path, "--frames", 20, "--peek", "0000,0001")
            out = (res.stdout + res.stderr).decode(errors="replace")
            self.assertEqual(res.returncode, 0, out)
            values = dict(line.split()[1].split("=") for line in out.splitlines() if line.startswith("peek "))
            return int(values["0000"], 16), int(values["0001"], 16)

        for scroll_y in (0, 1, 2, 7):
            clocks, frames = count(scroll_y)
            self.assertGreater(frames, 10)
            # The run ends on line 240, between the last rise and its frame's NMI.
            self.assertEqual(clocks, frames + 1 if scroll_y & 1 else 0, f"vertical scroll {scroll_y}")

    def test_render_disable_drives_3f00_to_mmc3_a12(self):
        # Turning rendering off while `v` holds $3F00 must drive $3F00 (A12=1)
        # onto the external PPU address bus, clocking MMC3's IRQ counter.
        # https://www.nesdev.org/wiki/PPU_rendering#PPU_address_bus_contents
        import os
        import tempfile
        from harness import ines, ratnes

        code = bytearray()
        def emit(*bs):
            code.extend(bs)

        emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)          # SEI; CLD; LDX #$FF; TXS
        emit(0xA9, 0x40, 0x8D, 0x17, 0x40)          # Disable APU frame IRQ
        for _ in range(2):
            emit(0x2C, 0x02, 0x20, 0x10, 0xFB)      # BIT $2002; BPL -5
        emit(0xA9, 0x80, 0x8D, 0x01, 0xA0)          # Enable PRG RAM
        emit(0x8D, 0x00, 0x60)                      # $6000 = 0x80 (running)
        emit(0xA9, 0xDE, 0x8D, 0x01, 0x60)
        emit(0xA9, 0xB0, 0x8D, 0x02, 0x60)
        emit(0xA9, 0x61, 0x8D, 0x03, 0x60)
        emit(0xA9, 0x00, 0x85, 0x00)                # irq_count = 0
        # BG at $0000, sprites off: A12 stays low throughout rendering.
        emit(0x8D, 0x00, 0x20)                      # PPUCTRL = $00
        emit(0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)    # PPUADDR = $0000
        emit(0xA9, 0x08, 0x8D, 0x01, 0x20)          # PPUMASK = $08 (BG on)
        # Wait ~2710 CPU cycles (~8130 PPU dots from VBL -> ~scanline 3 dot 80).
        # Outer loop: Y=9, inner loop: X=59 -> 9 * (59 * 5 + 6) = 2709 cycles.
        emit(0xA0, 0x09)                            # LDY #$09
        outer = len(code)
        emit(0xA2, 0x3B)                            # LDX #$3B
        inner = len(code)
        emit(0xCA)                                  # DEX
        emit(0xD0, (inner - (len(code) + 2)) & 0xFF)  # BNE inner
        emit(0x88)                                  # DEY
        emit(0xD0, (outer - (len(code) + 2)) & 0xFF)  # BNE outer
        # Arm MMC3 IRQ after A12 has been continuously low for many M2 cycles.
        emit(0xA9, 0x00)
        emit(0x8D, 0x00, 0xC0)                      # IRQ latch = 0
        emit(0x8D, 0x01, 0xC0)                      # IRQ reload
        emit(0x8D, 0x01, 0xE0)                      # Enable IRQ
        emit(0x58)                                  # CLI
        # Set v = $3F00 during rendering (delayed t->v; bus stays on NT/AT/$0xxx fetches).
        emit(0xA9, 0x3F, 0x8D, 0x06, 0x20)          # PPUADDR hi = $3F
        emit(0xA9, 0x00, 0x8D, 0x06, 0x20)          # PPUADDR lo = $00
        # Disable rendering: external bus must now expose v ($3Fxx -> A12=1).
        emit(0x8D, 0x01, 0x20)                      # PPUMASK = $00
        emit(*([0xEA] * 12))
        emit(0xA5, 0x00, 0xF0, 0x04)                # LDA $00; BEQ fail
        emit(0xA9, 0x00, 0xF0, 0x02)                # pass: LDA #$00; BEQ store
        emit(0xA9, 0x01)                            # fail: LDA #$01
        emit(0x8D, 0x00, 0x60)                      # store: STA $6000
        emit(0x4C, 0x00, 0xE0)
        spin_addr = 0xE000 + len(code) - 3
        code[-2] = spin_addr & 0xFF
        code[-1] = (spin_addr >> 8) & 0xFF

        irq_addr = 0xE000 + len(code)
        emit(0x48, 0xA9, 0x00, 0x8D, 0x00, 0xE0)
        emit(0xE6, 0x00, 0x68, 0x40)

        prg = bytearray([0xEA] * 32768)
        prg[0x6000:0x6000 + len(code)] = code
        prg[0x7FFC:0x7FFE] = bytes([0x00, 0xE0])
        prg[0x7FFE:0x8000] = bytes([irq_addr & 0xFF, (irq_addr >> 8) & 0xFF])
        rom = ines(prg, mapper=4)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "mmc3_render_disable_3f00.nes")
            with open(path, "wb") as f:
                f.write(rom)
            res = ratnes("run", path, "--blargg", "--cycles", 200000)
        self.assertEqual(res.returncode, 0, res.stdout.decode(errors="replace") + res.stderr.decode(errors="replace"))

    def test_bg_attribute_shifters_repeat_latch_bits(self):
        # The two 8-bit attribute shift registers shift in their 1-bit latches
        # (not 0) on every dot. With attribute byte $FF (palette 3), skipping
        # the dot-16 shifter reload lets shift_pat_hi's serial-in 1s emit
        # palette 3 color 2 (0x2A), not palette 0 color 2 (0x30).
        # https://www.nesdev.org/wiki/PPU_rendering#Picture_region
        ppu = PpuSession(self.tmp.name, chr_data=bytes(8192))
        out = ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x23C0, [0xFF] * 64),
            *setup_vram_cmds(0x3F00, [
                0x0F, 0x11, 0x30, 0x26,
                0x0F, 0x12, 0x22, 0x32,
                0x0F, 0x13, 0x23, 0x33,
                0x0F, 0x1A, 0x2A, 0x3A,
            ]),
            "w 6 0x20",
            "w 6 0x00",
            "w 1 0x0A",
            "t 341",     # Scanline 1, dot 0
            "t 13",      # Disable across dot 16 load_shifters
            "w 1 0x00",
            "t 14",      # Re-enable at dot 27
            "w 1 0x0A",
            "t 30",      # Emit past dots 29..40
            "dump 1 2",
        )
        row = [int(out[0][i : i + 3], 16) for i in range(0, len(out[0]), 3)]
        self.assertIn(0x02A, row, "expected serial-in palette 3 color 2 (0x02A) from repeated attribute latches")
        self.assertNotIn(0x030, row, "attribute shifters must not shift in 0 (palette 0)")

    def test_unused_nt_fetch_updates_latch_nt(self):
        # The unused nametable fetches at dots 337..=340 load `bg.latch_nt`.
        # On scanline 0, dots 329..336 fetch tile 1 from $2001, then dots 337..340
        # fetch tile 2 from $2002. Suppressing dot 2's NT RD on scanline 1 leaves
        # pattern fetches at dots 5..8 using the `latch_nt` loaded at dots 337..340.
        # https://www.nesdev.org/wiki/PPU_rendering
        out = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2001, [0x01, 0x02]),
            *setup_vram_cmds(0x3F00, [0x0F, 0x11, 0x21, 0x31]),
            "w 6 0x20",
            "w 6 0x00",
            "w 1 0x0A",
            "t 341",     # (1, 0): scanline 0 dots 337..340 fetched $2002 (tile 2)
            "w 1 0x00",  # takes effect after dot 1 -> dot 2 NT RD skipped
            "t 2",       # (1, 2)
            "w 1 0x0A",  # takes effect after dot 3 -> dots 5..8 fetch PT using latch_nt
            "t 25",      # emit tile 2 at x=16..23
            "px 18 1",
        )
        self.assertEqual(out[0], "031")

    def _run_ppucheck_args(self, extra_args, *commands):
        import subprocess
        from harness import PPUCHECK

        script = "\n".join(commands) + "\n"
        done = subprocess.run(
            [PPUCHECK, self.ppu.rom_path, "--region", "ntsc", *extra_args],
            input=script.encode("ascii"),
            capture_output=True,
            timeout=60,
        )
        if done.returncode != 0:
            raise AssertionError(
                f"ppucheck failed ({done.returncode}): {done.stderr.decode(errors='replace')}"
            )
        return done.stdout.decode("ascii").splitlines()

    def test_chips_whose_memories_cannot_be_read(self):
        """Up to the 2C02E, and on the RGB PPUs, `$2004` is as a register that can only be written,
        and `$2007` reads the memory outside also at the palette's addresses.
        https://www.nesdev.org/wiki/PPU_variants
        https://www.nesdev.org/wiki/PPU_registers#Reading_palette_RAM
        """
        script = ["warmup 0", "w 3 5", "w 4 0xA9", "w 3 5", "r 4", "w 6 0x2F", "w 6 0x01", "w 7 0xB1", "t 20",
                  "w 7 0xB2", "t 20", "w 6 0x3F", "w 6 0x01", "w 7 0x16", "t 20", "w 7 0x27", "t 20",
                  "w 6 0x3F", "w 6 0x01", "r 7", "t 20", "r 7", "t 20", "r 7"]
        # The latch still has $01 of the address in it, whose two high bits a palette read shows.
        self.assertEqual(self.ppu.run("chip late", *script)[:3], ["A9", "16", "27"])
        for chip in ("early", "rgb"):
            self.assertEqual(self.ppu.run("chip " + chip, *script), ["05", "00", "B1", "B2"], chip)

    def test_chips_that_leave_out_a_dot(self):
        """An RGB PPU's frames are all 341 x 262 dots. https://www.nesdev.org/wiki/PPU_variants#RGB"""
        for chip, want in (("late", "0 1 2"), ("early", "0 1 2"), ("rgb", "0 0 2")):
            out = self.ppu.run("chip " + chip, "warmup 0", "w 1 0x08", f"t {2 * FRAME_DOTS}", "pos")
            self.assertEqual(out, [want], chip)

    def test_chips_that_copy_a_row_before_the_picture(self):
        """The 2C02E copies the row at OAMADDR over the first, and the RGB PPUs don't.
        https://www.nesdev.org/wiki/PPU_registers#OAMADDR_precautions
        """
        oam = [(0xAA, 0xBB, 0x00, 0xDD), (0, 0, 0, 0), (0, 0, 0, 0), (0, 0, 0, 0), (0x42, 0x53, 0x01, 0x77)]
        script = ["warmup 0", *setup_oam_cmds(oam), "w 1 0x10", f"t {261 * 341 - 1}", "w 3 0x10", "t 2", "oam 0", "oam 1"]
        for chip, want in (("late", ["42", "53"]), ("early", ["42", "53"]), ("rgb", ["AA", "BB"])):
            self.assertEqual(self.ppu.run("chip " + chip, *script), want, chip)

    def test_power_on_with_flags_and_2002_read_on_vbl_set_dot(self):
        # PPUSTATUS bit 7 (vblank) and bit 5 (sprite overflow) are undefined at
        # power-on and often set. Reading $2002 on the VBL set dot (241, 1)
        # suppresses the upcoming VBL set and NMI, but still returns bit 7 set
        # when vblank was already true from power-on.
        # https://www.nesdev.org/wiki/PPU_power_up_state
        # https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing
        out_both = self._run_ppucheck_args(
            ["--power-on-vblank", "--power-on-sprite-overflow"],
            "state",
            "r 2",
            "state",
        )
        self.assertIn("vbl=1", out_both[0])
        self.assertIn("ovf=1", out_both[0])
        self.assertEqual(out_both[1], "A0")
        self.assertIn("vbl=0", out_both[2])
        self.assertIn("ovf=1", out_both[2])

        # With power_on_vblank=true and NMI enabled, reading $2002 at (241, 1)
        # before the tick runs returns bit 7 set (0x80), clears vblank, and
        # suppresses the dot-1 VBL set and NMI.
        out_vbl_dot = self._run_ppucheck_args(
            ["--power-on-vblank"],
            "warmup 0",
            "w 0 0x80",
            f"t {241 * 341 + 1}",  # now at (241, 1), before tick runs
            "pos",
            "state",
            "nmi",
            "r 2",                 # returns 80 (pre-existing vblank), arms suppress_vbl & suppress_nmi
            "state",
            "t 1",                 # runs (241, 1): suppress_vbl prevents re-setting vblank
            "state",
            "nmi",
        )
        self.assertEqual(out_vbl_dot[0], "241 1 0")
        self.assertIn("vbl=1", out_vbl_dot[1])
        self.assertEqual(out_vbl_dot[2], "1")
        self.assertEqual(out_vbl_dot[3], "80")
        self.assertIn("vbl=0", out_vbl_dot[4])
        self.assertIn("svbl=1", out_vbl_dot[4])
        self.assertIn("snmi=1", out_vbl_dot[4])
        self.assertIn("vbl=0", out_vbl_dot[5])
        self.assertIn("svbl=0", out_vbl_dot[5])
        self.assertIn("snmi=1", out_vbl_dot[5])
        self.assertEqual(out_vbl_dot[6], "0")

        # Stdin `power_on VBL OVF` command exercises the same constructor.
        out_cmd = self.ppu.run("power_on 1 1", "state", "r 2")
        self.assertIn("vbl=1", out_cmd[0])
        self.assertIn("ovf=1", out_cmd[0])
        self.assertEqual(out_cmd[1], "A0")

    def test_reset_follows_the_consoles_wiring(self):
        # On a front-loading NES-001 (`reset_wired`), reset restarts the PPU at
        # (0, 0), clears registers/scroll/odd_frame, re-arms warm-up, and keeps
        # vblank unchanged. On a Famicom / NES-101 top-loader, reset does not
        # reach the PPU at all.
        # https://www.nesdev.org/wiki/PPU_power_up_state
        setup = [
            f"t {FRAME_DOTS}",        # complete frame 0 warm-up -> (0, 0) frame 1 (odd), warm=0
            "w 0 0x83",               # NMI on, NT 3
            "w 6 0x23",
            "w 6 0x45",               # v = 0x2345, t = 0x2345, w = 0
            "w 5 0x7D",               # fine_x = 5, w = 1, t = 0x234F
            f"t {245 * 341 + 100}",   # inside vblank on odd frame 1: (245, 100)
            "pos",
            "state",
            "nmi",
        ]

        out_front = self.ppu.run(
            *setup,
            "reset",
            "pos",
            "state",
            "nmi",
            "w 5 0x77",               # ignored because warm-up was re-armed
            "state",
        )
        self.assertEqual(out_front[0], "245 100 1")
        self.assertIn("v=2345", out_front[1])
        self.assertIn("t=234F", out_front[1])
        self.assertIn("x=5 w=1", out_front[1])
        self.assertIn("vbl=1", out_front[1])
        self.assertIn("odd=1", out_front[1])
        self.assertIn("warm=0", out_front[1])
        self.assertEqual(out_front[2], "1")
        # After the reset: beam at (0, 6), vbl and v preserved, regs/t/x/w/odd cleared, warm=1.
        self.assertEqual(out_front[3], "0 6 1")
        self.assertIn("v=2345", out_front[4])
        self.assertIn("t=0000", out_front[4])
        self.assertIn("x=0 w=0", out_front[4])
        self.assertIn("vbl=1", out_front[4])
        self.assertIn("odd=0", out_front[4])
        self.assertIn("warm=1", out_front[4])
        self.assertEqual(out_front[5], "0")
        self.assertIn("t=0000", out_front[6])
        self.assertIn("w=0", out_front[6])

        out_ignored = self.ppu.run(
            *setup,
            "reset_wired 0",
            "reset",
            "pos",
            "state",
            "nmi",
            "w 5 0x5E",               # still accepts writes with w=1 (Y scroll)
            "state",
        )
        self.assertEqual(out_ignored[3], out_ignored[0])
        self.assertEqual(out_ignored[4], out_ignored[1])
        self.assertEqual(out_ignored[5], "1")
        self.assertIn("w=0", out_ignored[6])
        self.assertIn("warm=0", out_ignored[6])

    def test_oam_prerender_copy_disabled_via_flag_and_command(self):
        # On early 2C02 revisions (letterless/A/B/D) and RGB PPUs, leaving
        # OAMADDR >= 8 at pre-render dot 0 does not copy row (OAMADDR & $F8)
        # over row 0 (`oam_prerender_copy = false`).
        # https://www.nesdev.org/wiki/PPU_registers#OAMADDR_precautions
        # https://www.nesdev.org/wiki/Errata#Video
        oam = [
            (0xAA, 0xBB, 0x00, 0xDD),
            (0x11, 0x22, 0x00, 0x33),
            (0x44, 0x55, 0x00, 0x66),
            (0x77, 0x88, 0x00, 0x99),
            (0x42, 0x53, 0x01, 0x77),  # offset 0x10 (row 2)
        ]
        cmds = [
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",
            f"t {261 * 341 - 1}",
            "w 3 0x10",
            "t 2",
            "oam 0",
            "oam 1",
            "oam 2",
            "oam 3",
        ]

        # CLI flag `--oam-prerender-copy 0` disables the copy on NTSC.
        out_flag = self._run_ppucheck_args(["--oam-prerender-copy", "0"], *cmds)
        self.assertEqual(out_flag, ["AA", "BB", "00", "DD"])

        # Stdin command `oam_prerender_copy 0` disables the copy on NTSC.
        out_cmd = self.ppu.run("oam_prerender_copy 0", *cmds)
        self.assertEqual(out_cmd, ["AA", "BB", "00", "DD"])

        # Conversely, enabling `oam_prerender_copy 1` on PAL performs the copy.
        import subprocess
        from harness import PPUCHECK

        pal_cmds = [
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",
            f"t {311 * 341 - 1}",
            "w 3 0x10",
            "t 2",
            "oam 0",
            "oam 1",
            "oam 2",
            "oam 3",
        ]
        done = subprocess.run(
            [PPUCHECK, self.ppu.rom_path, "--region", "pal", "--oam-prerender-copy", "1"],
            input=("\n".join(pal_cmds) + "\n").encode("ascii"),
            capture_output=True,
            timeout=60,
        )
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        self.assertEqual(done.stdout.decode("ascii").splitlines(), ["42", "53", "01", "77"])


if __name__ == "__main__":
    unittest.main()
