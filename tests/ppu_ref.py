"""Helper module for tests/test_ppu.py: drives ppucheck and provides a
simple, obviously correct Python reference renderer for static scenes."""
import os
import subprocess

from harness import PPUCHECK, ines

WIDTH = 256
HEIGHT = 240


class PpuSession:
    """Runs a batch of commands through ppucheck against a synthetic ROM."""

    def __init__(self, tmpdir, chr_data=b"", flags6=0, region="ntsc"):
        self.rom_path = os.path.join(tmpdir, "ppu_test.nes")
        image = ines(b"", chr_data=chr_data, mapper=0, flags6=flags6)
        with open(self.rom_path, "wb") as f:
            f.write(image)
        self.region = region

    def run(self, *commands):
        script = "\n".join(commands) + "\n"
        done = subprocess.run(
            [PPUCHECK, self.rom_path, "--region", self.region],
            input=script.encode("ascii"),
            capture_output=True,
            timeout=60,
        )
        if done.returncode != 0:
            raise AssertionError(
                f"ppucheck failed ({done.returncode}): {done.stderr.decode(errors='replace')}"
            )
        return done.stdout.decode("ascii").splitlines()


def encode_tile(rows):
    """Encodes an 8x8 tile (list of 8 strings/iterables of ints 0..3) into 16 CHR bytes."""
    assert len(rows) == 8
    lo = bytearray(8)
    hi = bytearray(8)
    for y, row in enumerate(rows):
        assert len(row) == 8
        for x, px in enumerate(row):
            px = int(px)
            bit = 7 - x
            if px & 1:
                lo[y] |= 1 << bit
            if px & 2:
                hi[y] |= 1 << bit
    return bytes(lo) + bytes(hi)


def mirror_palette_addr(addr):
    idx = addr & 0x1F
    if idx in (0x10, 0x14, 0x18, 0x1C):
        return idx - 0x10
    return idx


def parse_dump(lines):
    """Parses `dump` output lines into a list of rows of 9-bit ints."""
    grid = []
    for line in lines:
        assert len(line) == WIDTH * 3
        grid.append([int(line[i : i + 3], 16) for i in range(0, len(line), 3)])
    return grid


def setup_vram_cmds(addr, data):
    """Returns ppucheck commands to write bytes `data` starting at PPU `addr`."""
    cmds = [f"w 6 0x{(addr >> 8) & 0x3F:02X}", f"w 6 0x{addr & 0xFF:02X}"]
    for b in data:
        cmds.append(f"w 7 0x{b & 0xFF:02X}")
    return cmds


def setup_oam_cmds(sprites):
    """Returns ppucheck commands to fill OAM from a list of (y, tile, attr, x) tuples."""
    cmds = ["w 3 0"]
    for y, tile, attr, x in sprites:
        cmds.extend([f"w 4 0x{y:02X}", f"w 4 0x{tile:02X}", f"w 4 0x{attr:02X}", f"w 4 0x{x:02X}"])
    for _ in range(len(sprites), 64):
        cmds.extend(["w 4 0xFF", "w 4 0xFF", "w 4 0xFF", "w 4 0xFF"])
    return cmds


def reference_frame(
    chr_data,
    nametables,
    palette,
    oam,
    ctrl=0,
    mask=0x1E,
    scroll_x=0,
    scroll_y=0,
    base_nt=0,
    mirroring="horizontal",
):
    """Computes a full 256x240 frame of 9-bit pixels straight from NES rules.

    `nametables` is a dict/list of two 1024-byte nametables (CIRAM bank 0 and 1).
    `palette` is a 32-byte list. `oam` is a list of (y, tile, attr, x) tuples.
    """
    bg_table = 0x1000 if (ctrl & 0x10) else 0x0000
    spr_table_8x8 = 0x1000 if (ctrl & 0x08) else 0x0000
    spr_height = 16 if (ctrl & 0x20) else 8
    greyscale = bool(mask & 0x01)
    bg_left = bool(mask & 0x02)
    spr_left = bool(mask & 0x04)
    show_bg = bool(mask & 0x08)
    show_spr = bool(mask & 0x10)
    emphasis = (mask & 0xE0) << 1

    def nt_read(nt_idx, offset):
        if mirroring == "horizontal":
            bank = (nt_idx >> 1) & 1
        else:
            bank = nt_idx & 1
        return nametables[bank][offset]

    def color_of(pal_addr):
        c = palette[mirror_palette_addr(pal_addr)] & 0x3F
        if greyscale:
            c &= 0x30
        return emphasis | c

    nt_origin_x = (base_nt & 1) * 256
    nt_origin_y = ((base_nt >> 1) & 1) * 240

    frame = []
    for y in range(HEIGHT):
        row = []
        for x in range(WIDTH):
            # Background sample.
            bg_pix = 0
            bg_pal = 0
            if show_bg and (x >= 8 or bg_left):
                wx = (nt_origin_x + scroll_x + x) % 512
                wy = (nt_origin_y + scroll_y + y) % 480
                nt_idx = (1 if wx >= 256 else 0) | (2 if wy >= 240 else 0)
                lx = wx % 256
                ly = wy % 240
                tx = lx // 8
                ty = ly // 8
                fx = lx % 8
                fy = ly % 8
                tile = nt_read(nt_idx, ty * 32 + tx)
                attr_byte = nt_read(nt_idx, 0x3C0 + (ty // 4) * 8 + (tx // 4))
                shift = ((ty & 2) << 1) | (tx & 2)
                bg_pal = (attr_byte >> shift) & 3
                p_addr = bg_table + tile * 16 + fy
                lo = chr_data[p_addr]
                hi = chr_data[p_addr + 8]
                bit = 7 - fx
                bg_pix = (((hi >> bit) & 1) << 1) | ((lo >> bit) & 1)

            # Sprite sample (first 8 in-range sprites in OAM order; no sprites on line 0).
            spr_pix = 0
            spr_pal = 0
            spr_behind = False
            if show_spr and y > 0 and (x >= 8 or spr_left):
                found = []
                for sy, tile, attr, sx in oam:
                    dy = y - (sy + 1)
                    if 0 <= dy < spr_height:
                        found.append((dy, tile, attr & 0xE3, sx))
                        if len(found) == 8:
                            break
                for dy, tile, attr, sx in found:
                    dx = x - sx
                    if 0 <= dx < 8:
                        ry = (spr_height - 1 - dy) if (attr & 0x80) else dy
                        rx = (7 - dx) if (attr & 0x40) else dx
                        if spr_height == 16:
                            tbl = 0x1000 if (tile & 1) else 0x0000
                            tidx = (tile & 0xFE) + (1 if ry >= 8 else 0)
                            p_addr = tbl + tidx * 16 + (ry & 7)
                        else:
                            p_addr = spr_table_8x8 + tile * 16 + ry
                        lo = chr_data[p_addr]
                        hi = chr_data[p_addr + 8]
                        bit = 7 - rx
                        pix = (((hi >> bit) & 1) << 1) | ((lo >> bit) & 1)
                        if pix != 0:
                            spr_pix = pix
                            spr_pal = attr & 3
                            spr_behind = bool(attr & 0x20)
                            break

            if bg_pix == 0 and spr_pix == 0:
                pal_addr = 0
            elif bg_pix != 0 and (spr_pix == 0 or spr_behind):
                pal_addr = (bg_pal << 2) | bg_pix
            else:
                pal_addr = 0x10 | (spr_pal << 2) | spr_pix
            row.append(color_of(pal_addr))
        frame.append(row)
    return frame
