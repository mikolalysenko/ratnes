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
        self.assertEqual(out[2], "0 0 2")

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
            "r 7",  # AB, fills CD
            "r 7",  # CD
            "w 0 0x04",
            "w 6 0x20",
            "w 6 0x00",
            "r 7",  # fills AB
            "r 7",  # AB, fills EF from $2020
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
            "t 2",  # pixel (0, 0)
            "px 0 0",
            # Enable greyscale (bit 0) + red & blue emphasis (0xA0)
            "w 1 0xA1",
            "t 1",  # pixel (1, 0)
            "px 1 0",
            # Point v outside palette -> backdrop $3F00 (0x16 & 0x30 = 0x10, emphasis 0x140 -> 0x150)
            "w 6 0x20",
            "w 6 0x00",
            "t 1",  # pixel (2, 0)
            "px 2 0",
            # Greyscale also masks $2007 palette reads.
            "w 6 0x3F",
            "w 6 0x02",
            "r 7",
        )
        self.assertEqual(out[0], "038")
        self.assertEqual(out[1], "170")  # (0xA0 << 1) | (0x38 & 0x30) = 0x140 | 0x30
        self.assertEqual(out[2], "150")  # 0x140 | 0x10
        self.assertEqual(out[3], "30")  # top 2 bits from io_latch 0x00 + (0x38 & 0x30)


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
            "t 1",  # runs dot 41 (pixel x=40) -> sets s0=1
            "state",
        )
        self.assertIn("s0=0", out[0])
        self.assertIn("s0=1", out[1])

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

        # Case 3: x=0..7 with both left enables on -> hit at x=0!
        out3 = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2000, nt0),
            *setup_oam_cmds([(10, 1, 0x00, 0)]),
            "w 1 0x1E",
            f"t {11 * 341 + 2}",  # just ran dot 1 (x=0)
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


if __name__ == "__main__":
    unittest.main()
