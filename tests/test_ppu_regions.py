"""Per-region PPU behaviour tests (PAL 2C07 and Dendy UA6538).

Uses `tools/ppucheck --region pal|dendy` (and `ratnes --region` where full-machine
behaviour matters) with synthetic iNES images from `tests/harness.py`.
Each test class corresponds to one region behaviour documented in
docs/semantics-ppu.md ("PAL and Dendy").
"""
import os
import subprocess
import tempfile
import unittest

from harness import PPUCHECK, ines

PAL_FRAME_DOTS = 312 * 341  # 106,392
VBL_LINE = {"ntsc": 241, "pal": 241, "dendy": 291}
PRE_RENDER_LINE = {"ntsc": 261, "pal": 311, "dendy": 311}
REFRESH_LINE = 265      # the first on which the PAL PPU refreshes OAM by itself


def run_ppucheck(region, *cmds, chr_data=b""):
    rom_bytes = ines(b"\xEA", chr_data=chr_data)
    with tempfile.TemporaryDirectory() as tmp:
        rom_path = os.path.join(tmp, "test.nes")
        with open(rom_path, "wb") as f:
            f.write(rom_bytes)
        script = "\n".join(cmds) + "\n"
        res = subprocess.run(
            [PPUCHECK, rom_path, "--region", region],
            input=script.encode(),
            capture_output=True,
            timeout=30,
        )
        if res.returncode != 0:
            raise AssertionError(
                f"ppucheck ({region}) failed rc={res.returncode}: "
                f"{res.stderr.decode(errors='replace')}"
            )
        return res.stdout.decode(errors="replace").strip().splitlines()


def parse_state(line):
    out = {}
    for tok in line.split():
        k, v = tok.split("=", 1)
        out[k] = v
    return out


class VblankSuppressionTests(unittest.TestCase):
    """Step 1: `$2002` read race suppresses VBL and NMI on PAL and Dendy.

    Window width (dots 1..=3) is kept from NTSC and marked UNPINNED for PAL/Dendy.
    https://www.nesdev.org/wiki/PPU_registers#Vblank_flag
    https://www.nesdev.org/wiki/PPU_frame_timing
    """

    def _check_region(self, region):
        vbl_line = VBL_LINE[region]
        vbl_dot = vbl_line * 341 + 1

        # Dot 1: reading $2002 returns VBL=0, suppresses VBL set on the tick at
        # (vbl_line, 1), and suppresses NMI.
        out = run_ppucheck(
            region,
            "warmup 0",
            "w 0 0x80",
            f"t {vbl_dot}",      # now at (vbl_line, 1), before tick runs
            "pos",
            "r 2",               # read $2002 at (vbl_line, 1)
            "t 1",               # run tick at (vbl_line, 1)
            "nmi",
            "state",
        )
        self.assertEqual(out[0], f"{vbl_line} 1 0")
        self.assertEqual(int(out[1], 16) & 0x80, 0, f"{region} dot 1 should read VBL=0")
        self.assertEqual(out[2], "0", f"{region} dot 1 should keep NMI=0")
        st = parse_state(out[3])
        self.assertEqual(st["vbl"], "0", f"{region} dot 1 should suppress vblank set")
        self.assertEqual(st["snmi"], "1", f"{region} dot 1 should set suppress_nmi")

        # Dot 2: reading $2002 returns VBL=1, clears VBL, and sets suppress_nmi.
        out2 = run_ppucheck(
            region,
            "warmup 0",
            "w 0 0x80",
            f"t {vbl_dot + 1}",  # now at (vbl_line, 2)
            "r 2",
            "nmi",
            "state",
        )
        self.assertEqual(int(out2[0], 16) & 0x80, 0x80, f"{region} dot 2 should read VBL=1")
        self.assertEqual(out2[1], "0", f"{region} dot 2 should clear NMI")
        self.assertEqual(parse_state(out2[2])["snmi"], "1", f"{region} dot 2 should set suppress_nmi")

        # Dot 3: reading $2002 also sets suppress_nmi.
        out3 = run_ppucheck(
            region,
            "warmup 0",
            "w 0 0x80",
            f"t {vbl_dot + 2}",  # now at (vbl_line, 3)
            "r 2",
            "state",
        )
        self.assertEqual(int(out3[0], 16) & 0x80, 0x80, f"{region} dot 3 should read VBL=1")
        self.assertEqual(parse_state(out3[1])["snmi"], "1", f"{region} dot 3 should set suppress_nmi")

    def test_pal_vblank_and_nmi_suppression(self):
        self._check_region("pal")

    def test_dendy_vblank_and_nmi_suppression(self):
        self._check_region("dendy")

    def test_dendy_vblank_starts_on_line_291_not_241(self):
        # Dendy has 51 post-render lines (240..=290) and 20 vblank lines (291..=310).
        # https://www.nesdev.org/wiki/Cycle_reference_chart
        out = run_ppucheck(
            "dendy",
            "warmup 0",
            "w 0 0x80",
            f"t {241 * 341 + 2}",  # past (241, 1)
            "state",
            "nmi",
            f"t {50 * 341 - 1}",   # now at (291, 1), before tick
            "pos",
            "state",
            "t 1",                 # tick (291, 1)
            "state",
            "nmi",
        )
        self.assertEqual(parse_state(out[0])["vbl"], "0", "Dendy must not set VBL at line 241")
        self.assertEqual(out[1], "0", "Dendy must not assert NMI at line 241")
        self.assertEqual(out[2], "291 1 0")
        self.assertEqual(parse_state(out[3])["vbl"], "0", "Dendy VBL must stay 0 before (291, 1)")
        self.assertEqual(parse_state(out[4])["vbl"], "1", "Dendy must set VBL at (291, 1)")
        self.assertEqual(out[5], "1", "Dendy must assert NMI at (291, 1)")

    def test_vblank_length_in_dots_per_region(self):
        # VBL rises at (vbl_line, 1) and clears at (pre_render_line, 1):
        # 20 lines (6,820 dots) on NTSC and Dendy; 70 lines (23,870 dots) on PAL.
        # https://www.nesdev.org/wiki/Cycle_reference_chart
        # https://www.nesdev.org/wiki/PPU_frame_timing
        for region, expected_lines in (("ntsc", 20), ("pal", 70), ("dendy", 20)):
            vbl_line = VBL_LINE[region]
            pre_line = PRE_RENDER_LINE[region]
            self.assertEqual(pre_line - vbl_line, expected_lines)
            duration_dots = expected_lines * 341
            out = run_ppucheck(
                region,
                f"t {vbl_line * 341 + 2}",  # just after (vbl_line, 1)
                "state",
                f"t {duration_dots - 1}",   # at (pre_render_line, 1), before tick
                "pos",
                "state",
                "t 1",                      # tick (pre_render_line, 1) clears VBL
                "state",
            )
            self.assertEqual(parse_state(out[0])["vbl"], "1", f"{region} VBL should be 1 after ({vbl_line}, 1)")
            self.assertEqual(out[1], f"{pre_line} 1 0")
            self.assertEqual(parse_state(out[2])["vbl"], "1", f"{region} VBL should stay 1 until ({pre_line}, 1)")
            self.assertEqual(parse_state(out[3])["vbl"], "0", f"{region} VBL should clear at ({pre_line}, 1)")

    def test_only_ntsc_leaves_out_a_dot(self):
        """Three frames with the background on. https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames"""
        for region in ("ntsc", "pal", "dendy"):
            frame = (PRE_RENDER_LINE[region] + 1) * 341
            for frames in (1, 2, 3):
                with self.subTest(region=region, frames=frames):
                    out = run_ppucheck(region, "warmup 0", "w 1 0x08", f"t {frames * frame}", "pos")
                    left_out = frames // 2 if region == "ntsc" else 0
                    self.assertEqual(out[-1], f"0 {left_out} {frames}")


class PalForcedOamRefreshTests(unittest.TestCase):
    """Step 2: Forced OAM refresh on PAL 2C07 (scanlines 265..=310), not Dendy.

    https://www.nesdev.org/wiki/PPU_OAM#Dynamic_RAM_decay
    https://www.nesdev.org/wiki/Cycle_reference_chart
    """

    def test_pal_oam_addr_refreshes_lines_265_to_310(self):
        out = run_ppucheck(
            "pal",
            "warmup 0",
            "w 3 0x10",            # oam_addr = 0x10
            f"t {264 * 341}",      # at (264, 0): last writable vblank line (241..=264)
            "state",
            "t 341",               # at (265, 0)
            "state",
            "t 1",                 # after dot 0 of line 265 (pixel 0 excluded)
            "state",
            "t 340",               # finish line 265 -> (266, 0): 170 increments (0xAA)
            "state",
            f"t {45 * 341}",       # lines 266..=310 -> (311, 0)
            "state",
            "t 341",               # pre-render line 311 with rendering off: no refresh
            "state",
        )
        self.assertEqual(parse_state(out[0])["oam"], "10", "line 264 should not refresh OAM")
        self.assertEqual(parse_state(out[1])["oam"], "10", "line 264 full line should not refresh OAM")
        self.assertEqual(parse_state(out[2])["oam"], "10", "pixel 0 of line 265 should not increment OAMADDR")
        self.assertEqual(parse_state(out[3])["oam"], "BA", "line 265 should increment OAMADDR 170 times (0x10 + 0xAA = 0xBA)")
        self.assertEqual(parse_state(out[4])["oam"], format((0x10 + 46 * 170) & 0xFF, "02X"))
        self.assertEqual(parse_state(out[5])["oam"], format((0x10 + 46 * 170) & 0xFF, "02X"), "pre-render line off should not refresh")

    def test_pal_oam_write_locked_on_lines_265_to_310(self):
        # Line 264 (within 24 lines after NMI at 241): normal write succeeds.
        out_ok = run_ppucheck(
            "pal",
            "warmup 0",
            f"t {264 * 341 + 10}",
            "w 3 0x20",
            "w 4 0x55",
            "oam 0x20",
            "state",
        )
        self.assertEqual(out_ok[0], "55")
        self.assertEqual(parse_state(out_ok[1])["oam"], "21")

        # Line 265 (forced refresh): write does not store byte; coarse +4 & 0xFC.
        out_locked = run_ppucheck(
            "pal",
            "warmup 0",
            f"t {265 * 341 + 11}",  # odd dot so no refresh tick races with readback
            "w 3 0x20",
            "w 4 0xAA",
            "t 4",  # OAMADDR moves on in the third dot after the write; the refresh counts twice before that
            "oam 0x20",
            "state",
        )
        self.assertEqual(out_locked[0], "00", "PAL OAM write on line 265 must not write OAM")
        self.assertEqual(parse_state(out_locked[1])["oam"], "24", "PAL OAM write on line 265 does coarse +4 & 0xFC")

    def test_dendy_no_forced_oam_refresh(self):
        out = run_ppucheck(
            "dendy",
            "warmup 0",
            f"t {265 * 341}",
            "w 3 0x10",
            "t 341",
            "state",
            "w 4 0x77",
            "oam 0x10",
        )
        self.assertEqual(parse_state(out[0])["oam"], "10", "Dendy must not run forced OAM refresh")
        self.assertEqual(out[1], "77", "Dendy must allow OAM write on line 265")


class PalDendyBorderTests(unittest.TestCase):
    """Step 3: PAL and Dendy 252x239 black border (scanline 0, cols 0-1 and 254-255).

    Rendering and sprite-0 hit remain unaffected inside the border.
    https://www.nesdev.org/wiki/PAL_video
    """

    def _solid_chr(self):
        # Tile 0: all color 1 (plane 0 = 0xFF, plane 1 = 0x00).
        return bytes([0xFF] * 8 + [0x00] * 8) + bytes(8192 - 16)

    def _check_border(self, region):
        out = run_ppucheck(
            region,
            "warmup 0",
            # Set universal backdrop $3F00 = $30 (white) and BG color 1 $3F01 = $30.
            "w 6 0x3F",
            "w 6 0x00",
            "w 7 0x30",
            "w 7 0x30",
            "w 6 0x00",
            "w 6 0x00",
            # Enable BG + emphasis bits 5-7 ($E8): active area emits $1F0, border stays $00F.
            "w 1 0xE8",
            "w 5 0x00",
            "w 5 0x00",
            "t 700",          # past scanlines 0 and 1
            "px 0 0",
            "px 100 0",
            "px 255 0",
            "px 0 1",
            "px 1 1",
            "px 2 1",
            "px 253 1",
            "px 254 1",
            "px 255 1",
            chr_data=self._solid_chr(),
        )
        # Scanline 0 is entirely unemphasized black ($00F).
        self.assertEqual(out[0], "00F", f"{region} (0, 0) must be black border")
        self.assertEqual(out[1], "00F", f"{region} (100, 0) must be black border")
        self.assertEqual(out[2], "00F", f"{region} (255, 0) must be black border")
        # Scanline 1: columns 0-1 and 254-255 are black; columns 2..253 are normal ($1F0).
        self.assertEqual(out[3], "00F", f"{region} (0, 1) must be black border")
        self.assertEqual(out[4], "00F", f"{region} (1, 1) must be black border")
        self.assertEqual(out[5], "1F0", f"{region} (2, 1) must be active picture")
        self.assertEqual(out[6], "1F0", f"{region} (253, 1) must be active picture")
        self.assertEqual(out[7], "00F", f"{region} (254, 1) must be black border")
        self.assertEqual(out[8], "00F", f"{region} (255, 1) must be black border")

    def test_pal_border_crops_to_252x239(self):
        self._check_border("pal")

    def test_dendy_border_crops_to_252x239(self):
        self._check_border("dendy")

    def test_ntsc_has_no_border(self):
        out = run_ppucheck(
            "ntsc",
            "warmup 0",
            "w 6 0x3F",
            "w 6 0x00",
            "w 7 0x30",
            "w 6 0x00",
            "w 6 0x00",
            "w 1 0xE0",  # emphasis on, rendering off -> backdrop $30 with emphasis $E0 = $1F0
            "t 700",
            "px 0 0",
            "px 0 1",
            "px 255 1",
        )
        self.assertEqual(out, ["1F0", "1F0", "1F0"])

    def test_pal_sprite0_hit_works_inside_border(self):
        # Sprite 0 at (x=0, y=0) draws on scanline 1 at x=0..7 (x=0,1 inside left border).
        # Tile 0 is opaque color 1 in both BG and sprite table ($0000).
        out = run_ppucheck(
            "pal",
            "warmup 0",
            "w 6 0x3F",
            "w 6 0x00",
            "w 7 0x30",
            "w 7 0x30",
            "w 6 0x3F",
            "w 6 0x11",
            "w 7 0x16",
            "w 3 0x00",
            "w 4 0x00",  # Y = 0 (appears on scanline 1)
            "w 4 0x00",  # tile 0
            "w 4 0x00",  # attr
            "w 4 0x00",  # X = 0 (inside left border x=0..1)
            "w 1 0x1E",  # BG + sprites + left 8px shown
            "w 5 0x00",
            "w 5 0x00",
            "t 700",     # past scanline 1
            "px 0 1",
            "state",
            chr_data=self._solid_chr(),
        )
        self.assertEqual(out[0], "00F", "PAL (0, 1) must still be black border")
        self.assertEqual(parse_state(out[1])["s0"], "1", "PAL sprite 0 hit must fire inside border")

    def test_pal_prerender_dot0_does_not_copy_oam_row0(self):
        # 2C07 (PAL) does not suffer the 2C02 OAMADDR >= 8 row-0 copy bug.
        # https://www.nesdev.org/wiki/PPU_registers#OAMADDR_precautions
        out = run_ppucheck(
            "pal",
            "warmup 0",
            "w 3 0x00",
            "w 4 0xAA",
            "w 3 0x10",
            "w 4 0x42",
            "w 3 0x00",             # turning rendering on moves OAM's address: keep the row
            "w 1 0x10",
            f"t {311 * 341 - 1}",   # just before PAL pre-render dot 0
            "w 3 0x10",
            "t 2",
            "oam 0",
        )
        self.assertEqual(out, ["AA"])


if __name__ == "__main__":
    unittest.main()
