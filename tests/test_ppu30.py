"""Tests for PPU review findings (GitHub issue #30).

Pins each PPU review item in lane `ppu30` against NESdev documentation:
- Finding 1: Eighth sprite on a scanline (8x16 mode and full-console OAM DMA).
- Finding 9: `$2004` writes during rendering clear low 2 bits of `OAMADDR`
  (confirmed by AccuracyCoin `Address $2004 behavior` subtest A).
- Finding 8: `$2004` reads on pre-render dots 257..=340 and scanline 0 dot 0.
- Finding 6: Pre-render dot-0 OAM row-0 copy when `OAMADDR >= 8` (all 9 DRAM
  bytes: 8 primary OAM bytes and 1 secondary OAM byte, NTSC/Dendy vs PAL).
- Finding 12: Odd-frame skip executes the RD half of the 2nd unused nametable
  fetch at `(0, 0)` and updates `bg.latch_nt`.
- Finding 5: Disabling rendering while a `$2007` read is pending preserves
  the pixels on their way to the screen.
- Verification checks for already-fixed Findings 4, 7, and 13.
"""
import os
import subprocess
import tempfile
import unittest

from harness import PPUCHECK, ines, ratnes
from ppu_ref import (
    PpuSession,
    encode_tile,
    parse_dump,
    reference_frame,
    setup_oam_cmds,
    setup_vram_cmds,
)
from screen_pictures import decode_png

FRAME_DOTS = 262 * 341  # 89,342
ODD_FRAME_DOTS = FRAME_DOTS - 1  # 89,341
PAL_FRAME_DOTS = 312 * 341  # 106,392


def _parse_state(line):
    out = {}
    for tok in line.split():
        k, v = tok.split("=", 1)
        out[k] = v
    return out


def _make_chr():
    """Creates an 8 KiB CHR ROM with distinct asymmetric and solid tiles."""
    chr_buf = bytearray(8192)
    # Tile 0: transparent.
    # Tile 1: solid color 1 (plane 0 = FF, plane 1 = 00).
    chr_buf[16:24] = b"\xFF" * 8
    # Tile 2: solid color 3 (plane 0 = FF, plane 1 = FF).
    chr_buf[32:40] = b"\xFF" * 8
    chr_buf[40:48] = b"\xFF" * 8
    # Asymmetric pair for 8x16 sprites (tiles 4 & 5 in table 0 and table 1).
    asym_top = encode_tile([
        "11223300",
        "12233000",
        "11230000",
        "01230000",
        "00123000",
        "00012300",
        "00001230",
        "00000123",
    ])
    asym_bot = encode_tile([
        "33330000",
        "30000001",
        "30220001",
        "30210001",
        "30210001",
        "30220001",
        "30000001",
        "32222221",
    ])
    chr_buf[4 * 16 : 5 * 16] = asym_top
    chr_buf[5 * 16 : 6 * 16] = asym_bot
    chr_buf[0x1000 + 4 * 16 : 0x1000 + 5 * 16] = asym_bot
    chr_buf[0x1000 + 5 * 16 : 0x1000 + 6 * 16] = asym_top
    return bytes(chr_buf)


class Finding1EighthSpriteTests(unittest.TestCase):
    """Finding 1: the eighth sprite on a scanline must not be dropped or
    loaded with wrong attributes when `oam2_addr` wraps 31 -> 0 on step 7.

    https://www.nesdev.org/wiki/PPU_sprite_evaluation
    https://www.nesdev.org/wiki/PPU_rendering
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.chr = _make_chr()
        self.ppu = PpuSession(self.tmp.name, chr_data=self.chr, flags6=1)

    def test_eight_8x16_sprites_on_one_line_with_flips_priority_and_palettes(self):
        nt0 = [0] * 1024
        nt1 = [0] * 1024
        # Place opaque BG strip on tile rows 12..15 (y = 96..127) to check priority.
        for ty in range(12, 16):
            for tx in range(32):
                nt0[ty * 32 + tx] = 1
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
        # Band 1 (lines 40..55, Y=39): 8 sprites in 8x16 mode; 8th has X=140
        # (out of range as a Y coordinate) and HV-flip + palette 3.
        for i in range(7):
            oam.append((39, 0x04 | (i & 1), i & 3, 8 + 16 * i))
        oam.append((39, 0x05, 0xC3, 140))
        # Band 2 (lines 101..116, Y=100): 8 sprites in 8x16 mode over opaque BG;
        # 8th has X=105 (in range as Y; 105 & 0xE3 = 0x61 = behind-BG + H-flip + pal 1),
        # while its real attr is 0x02 (in front of BG, no flip, palette 2).
        for i in range(7):
            oam.append((100, 0x04, 0x20 | (i & 3), 8 + 12 * i))
        oam.append((100, 0x04, 0x02, 105))

        cmds = ["warmup 0"]
        cmds.extend(setup_vram_cmds(0x2000, nt0))
        cmds.extend(setup_vram_cmds(0x2400, nt1))
        cmds.extend(setup_vram_cmds(0x3F00, pal))
        cmds.extend(setup_oam_cmds(oam))
        cmds.extend([
            "w 0 0x20",  # 8x16 sprites
            "w 5 0x00",
            "w 5 0x00",
            "w 1 0x1E",
            f"t {FRAME_DOTS}",
            f"t {ODD_FRAME_DOTS}",
            "dump",
        ])
        actual = parse_dump(self.ppu.run(*cmds))
        expected = reference_frame(
            self.chr, [nt0, nt1], pal, oam, ctrl=0x20, mask=0x1E, mirroring="vertical"
        )
        for y in range(240):
            if actual[y] != expected[y]:
                for x in range(256):
                    if actual[y][x] != expected[y][x]:
                        self.fail(
                            f"8x16 mismatch at ({x}, {y}): got {actual[y][x]:03X}, expected {expected[y][x]:03X}"
                        )

    def test_eight_sprites_full_console_oam_dma_png(self):
        # Full-console NROM image using OAM DMA ($4014) to place 8 sprites on
        # line 50 (slot 7 X=120: dropped under old bug) and 8 sprites on line
        # 101 (slot 7 X=105, attr=$02 blue vs 105 & 3 = 1 green under old bug).
        code = bytearray()
        def emit(*bs):
            code.extend(bs)

        emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)          # SEI; CLD; LDX #$FF; TXS
        emit(0xA9, 0x00, 0x8D, 0x00, 0x20)          # PPUCTRL = 0
        emit(0x8D, 0x01, 0x20)                      # PPUMASK = 0
        for _ in range(2):
            emit(0x2C, 0x02, 0x20, 0x10, 0xFB)      # Wait 2 VBlanks
        # Load palette: $3F00 = $0F (black), sprite pal 0..3 color 1 = $16, $2A, $12, $28.
        emit(0xA9, 0x3F, 0x8D, 0x06, 0x20)
        emit(0xA9, 0x00, 0x8D, 0x06, 0x20)
        emit(0xA9, 0x0F, 0x8D, 0x07, 0x20)          # $3F00 = $0F
        emit(0xA9, 0x3F, 0x8D, 0x06, 0x20)
        emit(0xA9, 0x11, 0x8D, 0x06, 0x20)
        for c in (
            0x16, 0x16, 0x16, 0x0F,  # pal 0: red (0xC7, 0x2E, 0x00)
            0x2A, 0x2A, 0x2A, 0x0F,  # pal 1: green (0x2D, 0xEB, 0x46)
            0x12, 0x12, 0x12, 0x0F,  # pal 2: blue (0x4B, 0x30, 0xFF)
            0x28, 0x28, 0x28,        # pal 3: yellow (0xC6, 0xCC, 0x00)
        ):
            emit(0xA9, c, 0x8D, 0x07, 0x20)
        # Fill page $0200 with $FF (all sprites off-screen).
        emit(0xA2, 0x00, 0xA9, 0xFF)
        fill = len(code)
        emit(0x9D, 0x00, 0x02, 0xE8)                # STA $0200,X; INX
        emit(0xD0, (fill - (len(code) + 2)) & 0xFF)
        # Band 1: 8 red sprites at Y=49 (drawn at y=50..57), X = 8 + 16*i.
        sprites = [(49, 1, 0x00, 8 + 16 * i) for i in range(8)]
        # Band 2: 7 green sprites + 8th blue sprite at Y=100 (y=101..108), X=105.
        for i in range(7):
            sprites.append((100, 1, 0x01, 8 + 12 * i))
        sprites.append((100, 1, 0x02, 105))
        for idx, (sy, tile, attr, sx) in enumerate(sprites):
            base = idx * 4
            for off, b in enumerate((sy, tile, attr, sx)):
                emit(0xA9, b, 0x8D, (base + off) & 0xFF, 0x02)
        # OAM DMA + enable sprites ($14).
        emit(0x2C, 0x02, 0x20, 0x10, 0xFB)
        emit(0xA9, 0x00, 0x8D, 0x03, 0x20)          # OAMADDR = 0
        emit(0xA9, 0x02, 0x8D, 0x14, 0x40)          # OAMDMA from $0200
        emit(0xA9, 0x14, 0x8D, 0x01, 0x20)          # PPUMASK = sprites + left 8
        spin = 0xC000 + len(code)
        emit(0x4C, spin & 0xFF, (spin >> 8) & 0xFF)

        prg = bytearray([0xEA] * 16384)
        prg[0 : len(code)] = code
        prg[0x3FFC:0x3FFE] = bytes([0x00, 0xC0])
        rom = ines(prg, chr_data=self.chr, mapper=0)

        rom_path = os.path.join(self.tmp.name, "eight_sprites.nes")
        png_path = os.path.join(self.tmp.name, "frame.png")
        with open(rom_path, "wb") as f:
            f.write(rom)
        res = ratnes("run", rom_path, "--frames", 5, "--png", png_path)
        self.assertEqual(res.returncode, 0, res.stderr.decode(errors="replace"))
        with open(png_path, "rb") as f:
            w, h, rows = decode_png(f.read())
        self.assertEqual((w, h), (256, 240))

        red = (0xC7, 0x2E, 0x00)
        green = (0x2D, 0xEB, 0x46)
        blue = (0x4B, 0x30, 0xFF)
        for i in range(8):
            self.assertEqual(rows[52][8 + 16 * i + 2], red, f"band 1 sprite {i} must be red")
        for i in range(7):
            self.assertEqual(rows[103][8 + 12 * i + 2], green, f"band 2 sprite {i} must be green")
        self.assertEqual(rows[103][105 + 2], blue, "band 2 8th sprite (X=105) must be blue (pal 2), not green (pal 1)")


class Finding9OamdataWriteRenderingTests(unittest.TestCase):
    """Finding 9: `$2004` writes during rendering do not write the CPU's byte to OAM and compute
    `(OAMADDR + 4) & $FC` (clearing low 2 bits), pinned on real 2C02G hardware
    by AccuracyCoin `PPU Misc. / Address $2004 behavior` subtest A.

    That happens in the dot in which a pulse comes, which is the third after a write to `ppucheck`. The pulse
    puts the byte that OAM showed last into the cell that it shows then, and what the write does at the ends of the
    picture depends on the pulse's dot as well. This is read from the 2C02's netlist (docs/semantics-ppu.md).

    https://www.nesdev.org/wiki/PPU_registers#OAMDATA
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ppu = PpuSession(self.tmp.name)

    def test_2004_write_during_rendering_clears_low_bits_visible_and_prerender(self):
        for dot_offset, label in ((11, "visible line 0"), (261 * 341 + 321, "pre-render dot 321")):
            for start_addr, expected in (
                (0x00, "04"),
                (0x01, "04"),
                (0x02, "04"),
                (0x03, "04"),
                (0xFD, "00"),
            ):
                with self.subTest(phase=label, start=hex(start_addr)):
                    out = self.ppu.run(
                        "warmup 0",
                        f"w 3 0x{start_addr:02X}",
                        "w 4 0x42",  # store marker while rendering off (masked if byte 2)
                        "w 1 0x18",  # enable rendering
                        f"t {dot_offset}",
                        f"w 3 0x{start_addr:02X}",
                        "w 4 0x99",  # write during rendering: no OAM write, addr = (start + 4) & FC
                        "t 4",
                        "state",
                        f"oam 0x{start_addr:02X}",
                    )
                    self.assertEqual(_parse_state(out[0])["oam"], expected)
                    expected_byte = "42" if (start_addr & 3) != 2 else "42"
                    self.assertEqual(out[1], f"{0x42 & (0xE3 if (start_addr & 3) == 2 else 0xFF):02X}")

    def write_at(self, line, dot, addr, *after):
        """Fills OAM with i ^ $A5, turns rendering on, sets OAMADDR and writes $99 before dot `dot` of line `line`."""
        return self.ppu.run(
            "warmup 0", "w 3 0x00", *(f"w 4 0x{i ^ 0xA5:02X}" for i in range(256)), "w 1 0x18",
            f"t {line * 341 + dot}", f"w 3 0x{addr:02X}", "w 4 0x99", *after)

    @staticmethod
    def before(i):
        return (i ^ 0xA5) & (0xE3 if i & 3 == 2 else 0xFF)

    def test_an_odd_dot_of_the_clear_stores_ff(self):
        for addr in (0x20, 0x21, 0x22, 0x23):
            out = self.write_at(5, 10, addr, "t 4", "state", f"oam 0x{addr:02X}")
            self.assertEqual(_parse_state(out[0])["oam"], "24")
            self.assertEqual(out[1], "E3" if addr & 3 == 2 else "FF")

    def test_the_end_of_the_picture(self):
        # The pulse comes in dot 340, in the last line of the picture, and from dot 0 on in the line after it, where the byte is
        # stored. That is after the copy of row 0 over the row at OAMADDR, also if the write itself ends in line 240.
        for line, dot, stores in ((239, 337, False), (239, 338, True), (239, 339, True), (239, 340, True), (240, 0, True)):
            with self.subTest(line=line, dot=dot):
                out = self.write_at(line, dot, 0x0D, "t 6", "state", *(f"oam 0x{i:02X}" for i in range(24)))
                self.assertEqual(_parse_state(out[0])["oam"], "0E" if stores else "10")
                row = 1 if stores else 2                                  # the copy goes to the row at OAMADDR
                want = [self.before(i % 8 if i // 8 == row else i) for i in range(24)]
                if stores:
                    want[0x0D] = 0x99
                self.assertEqual([int(x, 16) for x in out[1:]], want)

    def test_the_start_of_the_pre_render_line(self):
        # In dot 340 of the line before, the byte is stored as ever. In dot 0 it gets in, and OAMADDR moves on by four. From dot 1
        # on it goes nowhere. Row 1 goes over row 0 in dot 0.
        for dot, stores, moved in ((337, True, "0E"), (338, True, "10"), (339, False, "10"), (340, False, "10")):
            with self.subTest(dot=dot):
                out = self.write_at(260, dot, 0x0D, "t 6", "state", *(f"oam 0x{i:02X}" for i in range(16)))
                self.assertEqual(_parse_state(out[0])["oam"], moved)
                row = [self.before(i) for i in range(8, 16)]
                if stores:
                    row[5] = 0x99
                self.assertEqual([int(x, 16) for x in out[1:]], row * 2)

    def sprites(self, *lines):
        """The first sprites get these Y, the others are below the picture. The last store is that of byte $FF."""
        ys = list(lines) + [0xF8] * (64 - len(lines))
        return ["warmup 0", "w 3 0x00", *(f"w 4 0x{0x11 if i & 3 else ys[i // 4]:02X}" for i in range(256))]

    def test_a_store_in_the_last_byte_ends_the_search(self):
        # The sprite unit has then seen all of OAM, and only the clear at the start of a line takes that back. So if rendering comes
        # on behind the clear, that line finds no sprite, and the next one does.
        for dot, first in ((30, "03"), (50, "03"), (70, "FF"), (100, "FF"), (200, "FF")):
            with self.subTest(dot=dot):
                out = self.ppu.run(*self.sprites(3, 3, 3), f"t {5 * 341 + dot}", "w 1 0x18", f"t {258 - dot}", "r 4", "t 341", "r 4")
                self.assertEqual(out, [first, "03"])

    def test_a_write_in_the_search_can_end_it(self):
        # The search's own steps take OAMADDR to $FC, and then the pulse takes it to 0. That ends the search. It doesn't start again
        # with sprite 0, though that one is on this line.
        for dot, addr in ((64, 0xF8), (66, 0xF4)):
            with self.subTest(dot=dot):
                out = self.ppu.run(*self.sprites(3, 3, 3), "w 1 0x18", f"t {5 * 341 + dot}", f"w 3 0x{addr:02X}", "w 4 0x99", "t 4", "state",
                                   f"t {254 - dot}", "r 4")
                self.assertEqual([_parse_state(out[0])["oam"], out[1]], ["00", "F8"])

    def test_a_write_behind_a_copied_sprite_steps_by_one_if_x_could_be_a_y(self):
        # Sprite 0 has just been copied, and its X is on the sprite unit's bus. In line 5 the chip takes an X of 4 for the Y of a sprite
        # to copy, and so OAMADDR's counter has the next byte ready and not the next sprite.
        for x, moved in ((0x04, "05"), (0x05, "05"), (0x06, "08"), (0x80, "08")):
            with self.subTest(x=x):
                fill = ["w 4 0x03", "w 4 0x11", "w 4 0x22", f"w 4 0x{x:02X}", *["w 4 0xF8"] * 252]
                out = self.ppu.run("warmup 0", "w 3 0x00", *fill, "w 1 0x18", f"t {5 * 341 + 70}", "w 4 0x99", "t 4", "state")
                self.assertEqual(_parse_state(out[0])["oam"], moved)

    def test_a_write_behind_the_fetches_steps_by_four(self):
        # The first sprite's Y is on the bus there and it is on this line, but nobody looks for sprites.
        for dot in (322, 325, 337):
            with self.subTest(dot=dot):
                out = self.ppu.run(*self.sprites(3, 3, 3), "w 1 0x18", f"t {5 * 341 + dot}", "r 4", "w 4 0x99", "t 4", "state")
                self.assertEqual([out[0], _parse_state(out[1])["oam"]], ["03", "04"])

    def test_in_the_sprite_fetches_a_tile_becomes_its_y(self):
        for write, shown in (((), "31"), (("w 4 0x99",), "05")):
            out = self.ppu.run(
                "warmup 0", "w 3 0x00", "w 4 0x05", "w 4 0x31", "w 4 0x01", "w 4 0x50",
                *("w 4 0xF0" for _ in range(252)), "w 1 0x18", f"t {6 * 341 + 255}", *write, "t 4", "r 4")
            self.assertEqual(out[0], shown)


class Finding8PrerenderOamdataReadTests(unittest.TestCase):
    """Finding 8: `$2004` reads on pre-render dots 257..=340 read secondary OAM
    and dots 321..=340 refresh `oam_read_latch` for scanline 0 dot 0.

    https://www.nesdev.org/wiki/PPU_rendering#Pre-render_scanline_(-1_or_261)
    https://www.nesdev.org/wiki/PPU_sprite_evaluation
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ppu = PpuSession(self.tmp.name)

    def test_2004_prerender_sprite_fetch_dots_257_to_340_and_line0_dot0(self):
        # Sprite 0 is off-screen on line 239 (oam[0] = 0x11).
        # Sprite 1 is in range on line 239 -> secondary_oam[0..4] = [EE, 33, 01, 77],
        # secondary_oam[4..32] = FF.
        oam = [(0x11, 0x22, 0x00, 0x44), (0xEE, 0x33, 0x01, 0x77)] + [
            (0xFF, 0xFF, 0xFF, 0xFF)
        ] * 62
        # Each dot shows the byte it reads, "1-4: Read the Y-coordinate, tile number, attributes, and
        # X-coordinate of the selected sprite from secondary OAM":
        # https://www.nesdev.org/wiki/PPU_sprite_evaluation. Until 2026-12-23 ratnes showed them a
        # dot early; the rows r4 of tests/expected/clock_edges.txt are the netlist's.
        out = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",
            f"t {261 * 341 + 258}",  # dot 257 of the pre-render line has run: Y
            "r 4",
            "t 1",  # dot 258: tile
            "r 4",
            "t 1",  # dot 259: attributes
            "r 4",
            "t 1",  # dot 260: X
            "r 4",
            "t 60",  # dot 320 (the last byte of the eighth sprite)
            "r 4",
            "t 1",  # dot 321 (back at the first byte)
            "r 4",
            "t 18",  # dot 339
            "r 4",
            "t 1",  # scanline 0 dot 0 (reads oam_read_latch refreshed on 321..=340)
            "pos",
            "r 4",
        )
        self.assertEqual(out[0], "EE", "dot 257 must read secondary_oam[0], not primary oam[0]")
        self.assertEqual(out[1], "33", "dot 258 must read secondary_oam[1]")
        self.assertEqual(out[2], "01", "dot 259 must read secondary_oam[2]")
        self.assertEqual(out[3], "77", "dot 260 must read secondary_oam[3]")
        self.assertEqual(out[4], "FF", "dot 320 must read secondary_oam[31]")
        self.assertEqual(out[5], "EE", "dot 321 must read secondary_oam[0]")
        self.assertEqual(out[6], "EE", "dot 339 must read secondary_oam[0]")
        self.assertEqual(out[7], "0 0 1")
        self.assertEqual(out[8], "EE", "scanline 0 dot 0 must see oam_read_latch = secondary_oam[0]")

        # Odd-frame skip: (261, 339) jumps to (0, 0); scanline 0 dot 0 still sees EE.
        out_odd = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",
            f"t {FRAME_DOTS + ODD_FRAME_DOTS}",  # end of odd frame 1 -> (0, 0) frame 2
            "pos",
            "r 4",
        )
        self.assertEqual(out_odd, ["0 0 2", "EE"])

    def test_2004_prerender_rendering_off_reads_primary_oam(self):
        oam = [(0x11, 0x22, 0x00, 0x44), (0xEE, 0x33, 0x01, 0x77)] + [
            (0xFF, 0xFF, 0xFF, 0xFF)
        ] * 62
        out = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",
            f"t {261 * 341 + 200}",  # pre-render dot 200 (secondary_oam populated from line 239)
            "w 1 0x00",              # disable rendering
            "t 57",                  # pre-render dot 257 with rendering off
            "w 3 0x00",
            "r 4",
            "t 67",                  # pre-render dot 324 with rendering off
            "r 4",
        )
        self.assertEqual(out, ["11", "11"])

    def test_2004_prerender_pal_and_dendy(self):
        oam = [(0x11, 0x22, 0x00, 0x44), (0xEE, 0x33, 0x01, 0x77)] + [
            (0xFF, 0xFF, 0xFF, 0xFF)
        ] * 62
        for region in ("pal", "dendy"):
            with self.subTest(region=region):
                sess = PpuSession(self.tmp.name, region=region)
                out = sess.run(
                    "warmup 0",
                    *setup_oam_cmds(oam),
                    "w 1 0x10",
                    f"t {311 * 341 + 257}",  # pre-render line 311 dot 257
                    "r 4",
                    "t 67",                  # dot 324
                    "r 4",
                    "t 17",                  # wrap to (0, 0)
                    "pos",
                    "r 4",
                )
                self.assertEqual(out, ["EE", "EE", "0 0 1", "EE"])


class Finding6OamPrerenderCopyTests(unittest.TestCase):
    """Finding 6: On 2C02C/E/G/H (NTSC) and UA6538 (Dendy), starting rendering
    at pre-render dot 0 with `OAMADDR >= 8` copies the 9-byte DRAM row at
    `OAMADDR >> 3` (primary OAM bytes `OAMADDR & $F8 .. +8` AND secondary OAM
    byte `secondary_oam[OAMADDR >> 3]`) over row 0 (`OAM[0..8]` and
    `secondary_oam[0]`). Does not occur on PAL 2C07, when `OAMADDR < 8`, or
    when rendering is disabled.

    https://www.nesdev.org/wiki/PPU_OAM
    https://www.nesdev.org/wiki/PPU_registers#OAMADDR_precautions
    https://www.nesdev.org/wiki/Errata#Video
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ppu = PpuSession(self.tmp.name)

    def test_prerender_dot0_oamaddr_ge_8_copies_all_8_primary_bytes_and_boundaries(self):
        # Populate distinct markers in rows 0, 1 ($08), 2 ($10), and 31 ($F8).
        oam = [(0xFF, 0xFF, 0x00, 0xFF)] * 64
        oam[0] = (0xA0, 0xA1, 0x02, 0xA3)
        oam[1] = (0xA4, 0xA5, 0x03, 0xA7)
        oam[2] = (0xB0, 0xB1, 0x20, 0xB3)  # row 1 ($08..$0F)
        oam[3] = (0xB4, 0xB5, 0x41, 0xB7)
        oam[4] = (0xC0, 0xC1, 0x82, 0xC3)  # row 2 ($10..$17)
        oam[5] = (0xC4, 0xC5, 0xC3, 0xC7)
        oam[62] = (0xD0, 0xD1, 0x60, 0xD3)  # row 31 ($F8..$FF)
        oam[63] = (0xD4, 0xD5, 0xE1, 0xD7)

        # 1) Misaligned OAMADDR = $13 -> row 2 ($10..$17) copied to all 8 bytes $00..$07.
        out13 = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",
            f"t {261 * 341 - 1}",
            "w 3 0x13",
            "t 2",
            *[f"oam {i}" for i in range(8)],
        )
        self.assertEqual(out13, ["C0", "C1", "82", "C3", "C4", "C5", "C3", "C7"])

        # 2) Boundary OAMADDR = 8 -> row 1 copied.
        out08 = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",
            f"t {261 * 341 - 1}",
            "w 3 0x08",
            "t 2",
            *[f"oam {i}" for i in range(8)],
        )
        self.assertEqual(out08, ["B0", "B1", "20", "B3", "B4", "B5", "41", "B7"])

        # 3) Max OAMADDR = $FF -> row 31 ($F8..$FF) copied.
        outff = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",
            f"t {261 * 341 - 1}",
            "w 3 0xFF",
            "t 2",
            *[f"oam {i}" for i in range(8)],
        )
        self.assertEqual(outff, ["D0", "D1", "60", "D3", "D4", "D5", "E1", "D7"])

        # 4) Boundary OAMADDR = 7 (< 8) -> row 0 must NOT be overwritten.
        out07 = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",
            f"t {261 * 341 - 1}",
            "w 3 0x07",
            "t 2",
            *[f"oam {i}" for i in range(8)],
        )
        self.assertEqual(out07, ["A0", "A1", "02", "A3", "A4", "A5", "03", "A7"])

        # 5) Rendering disabled at pre-render dot 0 with OAMADDR = $10 -> no copy.
        out_off = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x00",
            f"t {261 * 341 - 1}",
            "w 3 0x10",
            "t 2",
            *[f"oam {i}" for i in range(8)],
        )
        self.assertEqual(out_off, ["A0", "A1", "02", "A3", "A4", "A5", "03", "A7"])

    def test_prerender_dot0_oamaddr_ge_8_copies_9th_byte_secondary_oam(self):
        # On scanline 239, sprite 1 (Y=0xEE, tile=0x55, attr=0x63, X=0x77) is in
        # range, populating secondary_oam[0..4] = [0xEE, 0x55, 0x63, 0x77].
        # Leaving OAMADDR = $10 (row 2) at pre-render dot 0 copies all 9 bytes of
        # row 2 into row 0, overwriting secondary_oam[0] with secondary_oam[2] = 0x63.
        oam = [
            (0x11, 0x22, 0x00, 0x44),  # sprite 0: off-screen on line 239
            (0xEE, 0x55, 0x63, 0x77),  # sprite 1: in range on line 239
        ] + [(0xFF, 0xFF, 0x00, 0xFF)] * 62

        # NTSC (2C02C/E/G/H): secondary_oam[0] becomes secondary_oam[2] = 0x63.
        out_ntsc = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",
            f"t {261 * 341 - 1}",  # (260, 340), just before pre-render dot 0
            "w 3 0x10",            # row 2 -> src_row = 2
            "t 258",               # pre-render dot 257 (oam2_addr = 0)
            "r 4",
            "t 67",                # pre-render dot 324 (oam2_addr = 0)
            "r 4",
        )
        self.assertEqual(out_ntsc, ["63", "63"])

        # NTSC with OAMADDR = 7 (< 8): secondary_oam[0] stays 0xEE.
        out_lt8 = self.ppu.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",
            f"t {261 * 341 - 1}",
            "w 3 0x07",
            "t 258",
            "r 4",
        )
        self.assertEqual(out_lt8, ["EE"])

        # Dendy (UA6538, oam_prerender_copy = true): copies row 2's 9th byte too.
        dendy = PpuSession(self.tmp.name, region="dendy")
        out_dendy = dendy.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",
            f"t {311 * 341 - 1}",
            "w 3 0x10",
            "t 258",
            "r 4",
        )
        self.assertEqual(out_dendy, ["63"])

        # PAL (2C07, oam_prerender_copy = false): secondary_oam[0] stays 0xEE.
        pal = PpuSession(self.tmp.name, region="pal")
        out_pal = pal.run(
            "warmup 0",
            *setup_oam_cmds(oam),
            "w 1 0x10",
            f"t {311 * 341 - 1}",
            "w 3 0x10",
            "t 258",
            "r 4",
        )
        self.assertEqual(out_pal, ["EE"])


class Finding12OddFrameDummyNtTests(unittest.TestCase):
    """Finding 12: On an NTSC odd frame with rendering enabled, jumping from
    `(261, 339)` to `(0, 0)` runs the RD half of the 2nd unused nametable fetch
    at `(0, 0)`, reading from the PPU bus but not updating `bg.latch_nt`.

    https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames
    https://www.nesdev.org/wiki/PPU_rendering
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ppu = PpuSession(self.tmp.name, chr_data=_make_chr())

    def test_odd_frame_skip_keeps_latch_nt_at_0_0(self):
        # Put tile 1 (color 1 -> 0x011) at $2002 and tile 2 (color 3 -> 0x031)
        # at $2102. Arm a 3-dot delayed $2006 write to $2102 at (261, 337):
        #   dot 338: 1st unused NT RD reads $2002 -> latch_nt = 1
        #   dot 339: v becomes $2102; 2nd unused NT ALE; odd skip -> (0, 0)
        #   (0, 0):  2nd unused NT RD reads another byte, which the tile latch doesn't take
        # Suppressing scanline 0 dot 2's NT RD lets dots 5..8 fetch tile 1 (0x011).
        # In a simulation of the 2C02's netlist only the first of the two unused fetches loads the
        # tile latch (docs/semantics-ppu.md). This test expected the second one's tile before the
        # netlist was consulted; no source said so.
        out = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2002, [0x01]),
            *setup_vram_cmds(0x2102, [0x02]),
            *setup_vram_cmds(0x3F00, [0x0F, 0x11, 0x21, 0x31]),
            "w 6 0x20",
            "w 6 0x00",
            "w 1 0x0A",
            f"t {FRAME_DOTS}",           # Frame 0 (even) -> (0, 0) frame 1 (odd)
            f"t {261 * 341 + 337}",      # (261, 337) on odd frame
            "w 6 0x21",
            "w 6 0x02",                  # v_copy_delay = 3 -> fires at dot 339
            "t 3",                       # dots 337, 338 (RD $2002=1), 339 (v=$2102, ALE, skip!)
            "pos",                       # now at (0, 0) frame 2
            "w 1 0x00",                  # disable rendering after dot 1 -> skips dot 2 NT RD
            "t 2",                       # (0, 0) runs RD $2102=2, (0, 1) turns rendering off
            "w 1 0x0A",                  # re-enable after dot 3 -> dots 5..8 fetch PT for latch_nt
            "t 25",                      # emit the latched tile at x=16..23 on scanline 0
            "px 18 0",
        )
        self.assertEqual(out[0], "0 0 2")
        self.assertEqual(out[1], "011")


class Finding5Pending2007OnRenderDisableTests(unittest.TestCase):
    """Finding 5: Turning rendering off while a `$2007` read is pending must
    NOT clear the pixels on their way to the screen.

    https://www.nesdev.org/wiki/PPU_registers#PPUDATA
    https://www.nesdev.org/wiki/PPU_rendering
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ppu = PpuSession(self.tmp.name, chr_data=_make_chr())

    def test_render_disable_with_pending_2007_preserves_out_pipe(self):
        # Solid tile 1 (color 1 -> $3F01 = 0x16) over nametable 0, backdrop $3F00 = 0x0F.
        # Before scanline 1 dot 10 the pixels x=5..8 are on their way to the screen
        # (crates/ppu/src/pixel.rt). `r 7` (pending=6) and `w 1 0x00` come there. Dot 10 still
        # shows x=9 from the shift registers, and dot 11, in whose middle the background's
        # enable bit counts, lets it through. x=10 is the first pixel without it (0x00F). The
        # pixels before must appear as 0x016 rather than being wiped to the backdrop, though
        # `rendering_active` is off and `ppudata_read_pending > 0` as they reach the screen.
        # The order of the latches is the 2C02's netlist's (docs/semantics-ppu.md).
        nt = [1] * 960 + [0] * 64
        out = self.ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2000, nt),
            *setup_vram_cmds(0x3F00, [0x0F, 0x16, 0x26, 0x36]),
            "w 6 0x20",
            "w 6 0x00",
            "w 1 0x0A",
            f"t {341 + 10}",  # scanline 1 dot 10 (x=0..4 already emitted)
            "r 7",            # arms ppudata_read_pending = 6
            "w 1 0x00",
            "t 8",            # dots 10..17 emit x=5..12
            "px 6 1",
            "px 9 1",
            "px 10 1",
            "px 11 1",
        )
        self.assertEqual(out[1:], ["016", "016", "00F", "00F"])

    def test_read_of_2007_that_ends_after_the_picture(self):
        # A read that starts while the PPU renders and ends in line 240, where it doesn't. (No
        # program can turn rendering off so soon after a read: the CPU needs four cycles from one
        # access to the next write. The test that stood here did it in one dot, so that nothing
        # could say whether its bytes were right.) The PPU's last address of the frame goes out in
        # dot 0 of line 240: the pattern address of the tile that dots 337 and 338 of line 239
        # fetched. From dot 1 the bus shows v, but the latch on the board keeps the low byte from
        # dot 0 until something raises ALE. A read that ends in dot 1 gets the byte at v's high
        # half ($08: outside rendering v is the address, here in the pattern tables) and that low
        # byte, and steps v by one. Read from the 2C02's netlist
        # (docs/semantics-ppu.md); tests/test_clock_edges.py has the four positions of the clocks.
        # https://www.nesdev.org/wiki/PPU_pinout
        # https://www.nesdev.org/wiki/PPU_scrolling#$2007_(PPUDATA)_reads_and_writes
        # The tile that v = $0802 names at the end of line 239; its row 0 is at $0330.
        chr_buf = bytearray(8192)
        chr_buf[0x0330], chr_buf[0x0802], chr_buf[0x0830] = 0xDD, 0xCC, 0xBB
        ppu = PpuSession(self.tmp.name, chr_data=bytes(chr_buf))
        out = ppu.run(
            "warmup 0",
            *setup_vram_cmds(0x2802, [0x33]),
            "w 6 0x00",
            "w 6 0x00",
            "w 1 0x0A",
            f"t {341 * 239 + 337}",
            "r 7",                  # counts six dots: 337 to 340, then 0 and 1 of line 240
            "t 12",                 # four CPU cycles, the least from one LDA $2007 to the next
            "pos",
            "state",
            "r 7",
        )
        self.assertEqual(out[1], "240 8 0")
        self.assertIn("v=0803", out[2])
        self.assertEqual(out[3], "BB")


class LayerOffInOutputPipeTests(unittest.TestCase):
    """A layer turned off while its pixel is on its way to the screen uncovers the other one.

    The write comes after dot 104, which showed x=103 from the shift registers, and counts from the
    middle of dot 105 on. A sprite's pixel passes its enable bit at the end of its dot, so x=104
    is the last. The background's passes in the middle of the next one: again x=104 is the last.
    Until 2026-12-23 ratnes looked at both bits as the pixel left for the screen, three dots later;
    the dots here are the 2C02's netlist's (docs/semantics-ppu.md).

    https://www.nesdev.org/wiki/PPU_registers#PPUMASK
    https://www.nesdev.org/wiki/PPU_rendering#Preface
    """

    def _row(self, attr, mask):
        with tempfile.TemporaryDirectory() as tmp:
            ppu = PpuSession(tmp, chr_data=_make_chr())
            out = ppu.run(
                "warmup 0",
                *setup_vram_cmds(0x2000, [1] * 960 + [0] * 64),
                *setup_vram_cmds(0x3F00, [0x0F, 0x16, 0x26, 0x36]),
                *setup_vram_cmds(0x3F10, [0x0F, 0x2A, 0x2B, 0x2C]),
                *setup_oam_cmds([(9, 1, attr, 100)]),
                "w 6 0x20",
                "w 6 0x00",
                "w 1 0x1E",
                f"t {341 * 10 + 105}",  # ran line 10 to dot 104
                f"w 1 0x{mask:02X}",
                "t 8",
                *(f"px {x} 10" for x in range(100, 107)),
            )
            return out[-7:]

    def test_sprite_in_front_turned_off(self):
        self.assertEqual(self._row(0x00, 0x0A), ["02A"] * 5 + ["016"] * 2)

    def test_background_in_front_turned_off(self):
        self.assertEqual(self._row(0x20, 0x14), ["016"] * 5 + ["02A"] * 2)


class AlreadyFixedFindingsCheckTests(unittest.TestCase):
    """Supplementary verification checks for Findings 4, 7, and 13 (already in tree)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ppu = PpuSession(self.tmp.name, chr_data=_make_chr())

    def test_finding4_2007_palette_read_keeps_a12_high_on_mmc3(self):
        # Reading $3F00..$3F03 via $2007 outside rendering must keep A12 high on
        # the external bus (not mask to $2F00 and falsely re-clock MMC3 IRQ).
        # https://www.nesdev.org/wiki/PPU_registers#Reading_palette_RAM
        # https://www.nesdev.org/wiki/PPU_rendering#PPU_address_bus_contents
        code = bytearray()
        def emit(*bs):
            code.extend(bs)

        emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)          # SEI; CLD; LDX #$FF; TXS
        emit(0xA9, 0x40, 0x8D, 0x17, 0x40)          # Disable APU frame IRQ
        for _ in range(2):
            emit(0x2C, 0x02, 0x20, 0x10, 0xFB)      # Wait 2 VBlanks
        emit(0xA9, 0x80, 0x8D, 0x01, 0xA0)          # Enable PRG RAM
        emit(0x8D, 0x00, 0x60)                      # $6000 = running
        emit(0xA9, 0xDE, 0x8D, 0x01, 0x60)
        emit(0xA9, 0xB0, 0x8D, 0x02, 0x60)
        emit(0xA9, 0x61, 0x8D, 0x03, 0x60)
        emit(0xA9, 0x00, 0x85, 0x00)                # irq_count = 0
        # Put A12 high at $3F00 FIRST, before arming MMC3 IRQ.
        emit(0xA9, 0x3F, 0x8D, 0x06, 0x20)
        emit(0xA9, 0x00, 0x8D, 0x06, 0x20)
        emit(0xA9, 0x00)
        emit(0x8D, 0x00, 0xC0)                      # IRQ latch = 0
        emit(0x8D, 0x01, 0xC0)                      # IRQ reload
        emit(0x8D, 0x01, 0xE0)                      # Enable IRQ
        emit(0x58)                                  # CLI
        # Perform repeated $2007 reads across $3F00..$3F03 with > 3 M2 gaps.
        # If $2007 masked the shadowed read to $2F00, A12 would drop and rise
        # again on $3F01/$3F02, falsely clocking MMC3!
        for _ in range(4):
            emit(0xAD, 0x07, 0x20)                  # LDA $2007
            emit(*([0xEA] * 8))                     # 16 CPU cycles
        # Must still have irq_count == 0 -> report pass (0x00) at $6000.
        emit(0xA5, 0x00, 0xD0, 0x04)                # LDA $00; BNE fail
        emit(0xA9, 0x00, 0xF0, 0x02)                # LDA #$00; BEQ store
        emit(0xA9, 0x01)                            # fail: LDA #$01
        emit(0x8D, 0x00, 0x60)                      # store: STA $6000
        spin = 0xE000 + len(code)
        emit(0x4C, spin & 0xFF, (spin >> 8) & 0xFF)

        irq_addr = 0xE000 + len(code)
        emit(0x48, 0xA9, 0x00, 0x8D, 0x00, 0xE0)
        emit(0xE6, 0x00, 0x68, 0x40)

        prg = bytearray([0xEA] * 32768)
        prg[0x6000 : 0x6000 + len(code)] = code
        prg[0x7FFC:0x7FFE] = bytes([0x00, 0xE0])
        prg[0x7FFE:0x8000] = bytes([irq_addr & 0xFF, (irq_addr >> 8) & 0xFF])
        rom = ines(prg, mapper=4)
        path = os.path.join(self.tmp.name, "mmc3_2007_pal_a12.nes")
        with open(path, "wb") as f:
            f.write(rom)
        res = ratnes("run", path, "--blargg", "--cycles", 200000)
        self.assertEqual(res.returncode, 0, res.stdout.decode(errors="replace") + res.stderr.decode(errors="replace"))

    def test_finding7_2007_prerender_dot256_and_dot328_no_double_increment(self):
        # https://www.nesdev.org/wiki/PPU_scrolling#$2007_reads_and_writes
        # Pre-render dot 256: coarse X and fine Y each increment once, not twice.
        out256 = self.ppu.run(
            "warmup 0",
            "w 6 0x20",
            "w 6 0x00",
            "w 1 0x08",
            f"t {261 * 341 + 251}",
            "state",
            "r 7",
            "t 6",
            "state",
        )
        v0 = int(_parse_state(out256[0])["v"], 16)
        v1 = int(_parse_state(out256[2])["v"], 16)
        self.assertEqual(v1 & 0x1F, ((v0 & 0x1F) + 1) & 0x1F)
        self.assertEqual((v1 >> 12) & 7, ((v0 >> 12) & 7) + 1)

        # Pre-render dot 328: coarse X increments once, fine Y increments once.
        out328 = self.ppu.run(
            "warmup 0",
            "w 6 0x20",
            "w 6 0x00",
            "w 1 0x08",
            f"t {261 * 341 + 323}",
            "state",
            "r 7",
            "t 6",
            "state",
        )
        va = int(_parse_state(out328[0])["v"], 16)
        vb = int(_parse_state(out328[2])["v"], 16)
        self.assertEqual(vb & 0x1F, ((va & 0x1F) + 1) & 0x1F)
        self.assertEqual((vb >> 12) & 7, ((va >> 12) & 7) + 1)

    def test_finding13_attribute_shifter_repeats_all_four_palettes(self):
        # https://www.nesdev.org/wiki/PPU_rendering#Picture_region
        # Check all four palette indices (0, 1, 2, 3) when dot-16 reload is skipped.
        pal = [
            0x0F, 0x11, 0x21, 0x31,  # pal 0 color 2 = 0x21
            0x0F, 0x12, 0x22, 0x32,  # pal 1 color 2 = 0x22
            0x0F, 0x13, 0x23, 0x33,  # pal 2 color 2 = 0x23
            0x0F, 0x1A, 0x2A, 0x3A,  # pal 3 color 2 = 0x2A
        ]
        blank_ppu = PpuSession(self.tmp.name, chr_data=bytes(8192))
        for pal_idx, attr_byte, expected_c2 in (
            (0, 0x00, 0x021),
            (1, 0x55, 0x022),
            (2, 0xAA, 0x023),
            (3, 0xFF, 0x02A),
        ):
            with self.subTest(pal=pal_idx):
                out = blank_ppu.run(
                    "warmup 0",
                    *setup_vram_cmds(0x23C0, [attr_byte] * 64),
                    *setup_vram_cmds(0x3F00, pal),
                    "w 6 0x20",
                    "w 6 0x00",
                    "w 1 0x0A",
                    "t 341",
                    "t 13",
                    "w 1 0x00",
                    "t 14",
                    "w 1 0x0A",
                    "t 30",
                    "dump 1 2",
                )
                row = [int(out[0][i : i + 3], 16) for i in range(0, len(out[0]), 3)]
                self.assertIn(expected_c2, row)


if __name__ == "__main__":
    unittest.main()
