"""Fast tile-band rendering (`crates/quick/src/band.rt`, `draw::{both,alone,plain}`,
`jump::{one,later}`) matches cycle-by-cycle execution across:
1. All fine_x (0..7) and coarse X/Y scrolls in both directions, starting tile rows at
   each of their 8 fine_y lines (0..7), wrapping horizontally across nametables, and
   passing tile rows 29, 30, and 31 (including attribute-table rows 30 and 31),
2. Background on, off, and left-8 clipped; sprites on, off, and left-8 clipped; and
   adjacent scanline bands with 0, 1, 8, and 9 sprites (in 8x8 and 8x16 modes),
3. Greyscale and all emphasis bit combinations,
4. NTSC, PAL, and Dendy regions (including PAL/Dendy border lines and columns),
5. NROM with CHR ROM, NROM with CHR RAM, and four-screen mirroring,
6. MMC1 with 4 KiB CHR banks,
7. MMC3 with distinct 1 KiB CHR banks inside one 4 KiB pattern table half,
8. Mapper 119 (TQROM) mixing CHR ROM and CHR RAM banks in one pattern table half,
9. VRC6 and Sunsoft 4 with nametables mapped in CHR ROM.

https://www.nesdev.org/wiki/PPU_scrolling
https://www.nesdev.org/wiki/PPU_registers#PPUMASK
https://www.nesdev.org/wiki/MMC1#CHR_banks
https://www.nesdev.org/wiki/MMC3#CHR_Banks
https://www.nesdev.org/wiki/INES_Mapper_119
https://www.nesdev.org/wiki/VRC6#PPU_Banking_Style_($B003)
https://www.nesdev.org/wiki/Sunsoft_4
"""

import os
import random
import tempfile
import unittest

from cart_helpers import nes2
from harness import ratnes


class Asm:
    """Small two-pass 6502 assembler targeting an 8 KiB bank at $E000..$FFFF."""

    def __init__(self, origin=0xE000):
        self.origin = origin
        self.buf = bytearray()
        self.labels = {}
        self.fixups = []

    def pc(self):
        return self.origin + len(self.buf)

    def label(self, name):
        assert name not in self.labels, f"duplicate label {name}"
        self.labels[name] = self.pc()

    def emit(self, *bs):
        for b in bs:
            self.buf.append(b & 0xFF)

    def data(self, bs):
        self.buf.extend(bytes(bs))

    def branch(self, op, target):
        self.emit(op)
        self.fixups.append(("rel", len(self.buf), target))
        self.emit(0)

    def abs_op(self, op, target):
        self.emit(op)
        self.fixups.append(("abs", len(self.buf), target))
        self.emit(0, 0)

    def jmp(self, target):
        self.abs_op(0x4C, target)

    def jsr(self, target):
        self.abs_op(0x20, target)

    def build_8k(self, nmi_label="nmi", irq_label="irq"):
        for kind, pos, target in self.fixups:
            addr = self.labels[target]
            if kind == "rel":
                delta = addr - (self.origin + pos + 1)
                assert -128 <= delta <= 127, f"branch to {target} out of range: {delta}"
                self.buf[pos] = delta & 0xFF
            else:
                self.buf[pos] = addr & 0xFF
                self.buf[pos + 1] = (addr >> 8) & 0xFF
        size = 8192
        assert len(self.buf) <= size - 6, f"code too large: {len(self.buf)} > {size - 6}"
        bank = bytearray(b"\xEA" * size)
        bank[: len(self.buf)] = self.buf
        nmi_addr = self.labels[nmi_label]
        irq_addr = self.labels[irq_label]
        bank[size - 6] = nmi_addr & 0xFF
        bank[size - 5] = (nmi_addr >> 8) & 0xFF
        bank[size - 4] = self.origin & 0xFF
        bank[size - 3] = (self.origin >> 8) & 0xFF
        bank[size - 2] = irq_addr & 0xFF
        bank[size - 1] = (irq_addr >> 8) & 0xFF
        return bytes(bank)


def patterned_chr(num_1k_banks, seed=100):
    """Distinct asymmetric 1 KiB CHR banks. Every row (0..7) and column (0..7) of
    every tile differs, while keeping some transparent pixels (color 0) so sprite
    priority and universal background color are exercised."""
    out = bytearray()
    for b in range(num_1k_banks):
        rng = random.Random(seed + b * 997)
        bank = bytearray(1024)
        for tile in range(64):
            base = tile * 16
            if tile == 0 and (b & 3) == 0:
                # Tile 0 in bank 0 mod 4: sparse dots so universal BG color shows
                for r in range(8):
                    bank[base + r] = (1 << (r & 7)) & 0x55
                    bank[base + 8 + r] = (1 << ((r + 3) & 7)) & 0xAA
            else:
                for r in range(8):
                    lo = rng.randrange(256)
                    hi = rng.randrange(256)
                    # Mix bank index, tile, and row so no two rows or banks match
                    lo ^= ((b * 29 + tile * 7 + r * 19) & 0xFF)
                    hi ^= ((b * 53 + tile * 13 + r * 37) & 0xFF)
                    # Keep ~1/4 of tiles partly transparent
                    if (tile & 3) == 1:
                        lo &= 0xDB
                        hi &= 0x6D
                    bank[base + r] = lo & 0xFF
                    bank[base + 8 + r] = hi & 0xFF
        out.extend(bank)
    return bytes(out)


def rom_nametable_page(page_id):
    """A 1 KiB nametable + attribute page with distinct tile indices covering all
    four 64-tile quadrants ($00..$3F, $40..$7F, $80..$BF, $C0..$FF) on every row,
    plus varied attribute bytes (also visible when scrolling rows 30 and 31)."""
    page = bytearray(1024)
    for row in range(30):
        for col in range(32):
            # Spread across all 4 1-KiB pattern slots inside every single tile row
            quad = ((col + row + page_id) & 3) << 6
            tile = quad | ((row * 5 + col * 3 + page_id * 11) & 0x3F)
            page[row * 32 + col] = tile & 0xFF
    for i in range(64):
        # Distinct non-zero attribute bytes exercising all 4 palettes and rows 30..31
        page[960 + i] = ((i * 29 + page_id * 71 + 0x1B) & 0xFF)
    return bytes(page)


def emit_wait_vblanks(a):
    """Standard reset prologue + two-VBlank PPU warmup."""
    a.emit(0x78, 0xD8, 0xA2, 0xFF, 0x9A)          # SEI; CLD; LDX #$FF; TXS
    a.emit(0xA9, 0x00, 0x8D, 0x00, 0x20)          # STA $2000 (NMI off)
    a.emit(0x8D, 0x01, 0x20)                      # STA $2001 (rendering off)
    a.emit(0xA9, 0x40, 0x8D, 0x17, 0x40)          # disable APU frame IRQ
    a.emit(0xA9, 0x00, 0x8D, 0x15, 0x40)          # silence APU channels
    a.emit(0x85, 0x00, 0x85, 0x01, 0x85, 0x02)    # clear zero-page frame counters
    for lbl in ("vbl1", "vbl2"):
        a.label(lbl)
        a.emit(0x2C, 0x02, 0x20)                  # BIT $2002
        a.branch(0x10, lbl)                       # BPL lbl


def emit_load_palettes(a):
    """Writes 32 distinct palette entries to $3F00..$3F1F."""
    a.emit(0x2C, 0x02, 0x20)
    a.emit(0xA9, 0x3F, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20)
    palette = [
        # Background palettes 0..3 (distinct colors in every slot)
        0x0F, 0x16, 0x26, 0x36,
        0x0F, 0x1A, 0x2A, 0x3A,
        0x0F, 0x12, 0x22, 0x32,
        0x0F, 0x14, 0x24, 0x34,
        # Sprite palettes 0..3
        0x0F, 0x11, 0x21, 0x31,
        0x0F, 0x15, 0x25, 0x35,
        0x0F, 0x19, 0x29, 0x39,
        0x0F, 0x1C, 0x2C, 0x30,
    ]
    for c in palette:
        a.emit(0xA9, c, 0x8D, 0x07, 0x20)


def emit_fill_nametables(a, count=2):
    """Fills `count` (2 or 4) nametables starting at $2000 with distinct tile patterns
    spanning all four 64-tile quadrants and varied attributes (also filling rows 30..31)."""
    a.emit(0x2C, 0x02, 0x20)
    a.emit(0xA9, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20)
    # Use a simple non-repeating generator across count * 4 pages of 256 bytes:
    # val = (page * 73 + Y * 67 + 0x1D) & 0xFF -> spans all 4 quadrants ($00..$FF) every 4 tiles!
    a.emit(0xA2, 0x00)                            # LDX #0 (page 0..count*4-1)
    a.label("nt_page")
    a.emit(0xA0, 0x00)                            # LDY #0
    a.emit(0x8A, 0x0A, 0x0A, 0x18, 0x69, 0x1D, 0x85, 0x10)  # seed = X*4 + $1D
    a.label("nt_byte")
    a.emit(0xA5, 0x10, 0x18, 0x69, 0x43, 0x85, 0x10)        # seed += $43 (cycles all 4 quadrants!)
    a.emit(0x8D, 0x07, 0x20)                                # STA $2007
    a.emit(0xC8)                                            # INY
    a.branch(0xD0, "nt_byte")
    a.emit(0xE8, 0xE0, count * 4)
    a.branch(0xD0, "nt_page")


def emit_fill_chr_ram(a, seed_add=0x2B):
    """Fills all 8 KiB of CHR RAM at $0000..$1FFF with asymmetric patterns via $2006/$2007."""
    a.emit(0x2C, 0x02, 0x20)
    a.emit(0xA9, 0x00, 0x8D, 0x06, 0x20, 0x8D, 0x06, 0x20)
    a.emit(0xA2, 0x00)                            # 32 pages of 256 bytes = 8 KiB
    a.label("chr_page")
    a.emit(0xA0, 0x00)
    a.emit(0x8A, 0x0A, 0x49, 0xA5, 0x85, 0x11)
    a.label("chr_byte")
    a.emit(0xA5, 0x11, 0x18, 0x69, seed_add, 0x45, 0x11, 0x18, 0x69, 0x17, 0x85, 0x11)
    a.emit(0x8D, 0x07, 0x20)
    a.emit(0xC8)
    a.branch(0xD0, "chr_byte")
    a.emit(0xE8, 0xE0, 0x20)
    a.branch(0xD0, "chr_page")


def emit_setup_oam_bands(a, mode="standard"):
    """Populates OAM shadow page $0200..$02FF with adjacent bands of 0, 1, 8, and 9 sprites:
    - Scanlines 0..31:   0 sprites (draw::alone)
    - Scanlines 32..39:  1 sprite  (draw::both, sprite 0 at Y=31, X=20)
    - Scanlines 40..47:  8 sprites (Y=39, spanning left-8 clipped X=2, mid-screen, behind-BG, H/V-flip, X=251)
    - Scanlines 48..55:  9 sprites (Y=47, triggers sprite overflow + 8-sprite cap)
    - Scanlines 56..119: 0 sprites (draw::alone across many tile rows)
    - Scanlines 120..127: 1 sprite (Y=119, X=0 and behind-BG in another band)
    - Scanlines 128..135: 8 sprites (Y=127, including X=255)
    - Scanlines 136..239: 0 sprites (draw::alone to bottom of frame)
    """
    a.emit(0xA2, 0x00, 0xA9, 0xFF)
    a.label("clr_oam")
    a.emit(0x9D, 0x00, 0x02, 0xE8)
    a.branch(0xD0, "clr_oam")

    sprites = []
    if mode == "none":
        sprites = []
    else:
        # Band of 1 sprite (scanlines 32..39 in 8x8, 32..47 in 8x16)
        sprites.append((31, 0x05, 0x01, 20))
        # Band of 8 sprites (scanlines 40..47): includes left-8 X=2, behind-BG ($20), H/V-flip ($40/$80/$C0), X=250
        xs8 = (2, 16, 48, 88, 128, 168, 208, 250)
        attrs8 = (0x00, 0x21, 0x42, 0x83, 0xC0, 0x22, 0x63, 0x01)
        for i in range(8):
            sprites.append((39, 0x12 + i * 3, attrs8[i], xs8[i]))
        # Band of 9 sprites right next to the 8-sprite band (scanlines 48..55): triggers overflow!
        for i in range(9):
            sprites.append((47, 0x44 + i * 5, (i & 3) | (0x20 if (i & 1) else 0x00), 4 + i * 27))
        # Second 1-sprite band at column 0 (left-8 clipped when mask & 4 == 0)
        sprites.append((119, 0x82, 0x23, 0))
        # Second 8-sprite band including column 255 edge
        for i in range(8):
            x = 255 if i == 7 else 10 + i * 32
            sprites.append((127, 0xC1 + i * 4, (i & 3) | (0x40 if (i & 2) else 0x00), x))

    for idx, (y, tile, attr, x) in enumerate(sprites):
        base = idx * 4
        a.emit(0xA9, y, 0x8D, base + 0, 0x02)
        a.emit(0xA9, tile, 0x8D, base + 1, 0x02)
        a.emit(0xA9, attr, 0x8D, base + 2, 0x02)
        a.emit(0xA9, x, 0x8D, base + 3, 0x02)


def emit_idle_main_loop(a, enable_irq=False):
    """Enables NMI (and optionally CPU IRQ) and enters a quiet main loop that never
    touches PPU/IO registers during active rendering so `jump::lines` -> `jump::later`
    -> `Band` runs across entire visible frames."""
    a.emit(0x2C, 0x02, 0x20)                      # clear VBlank latch before enabling NMI
    a.emit(0xA9, 0x80, 0x8D, 0x00, 0x20)          # NMI on
    a.emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)          # rendering on
    if enable_irq:
        a.emit(0x58)                              # CLI
    a.label("idle")
    a.emit(0xA5, 0x00, 0xC5, 0x01)                # LDA $00; CMP $01
    a.branch(0xF0, "idle")                        # BEQ idle
    a.emit(0x85, 0x01)                            # STA $01
    a.jmp("idle")


def build_table_rom(
    frames_cfg,
    *,
    mapper=0,
    mirroring=1,
    four_screen=False,
    chr_rom_1k=8,
    chr_ram_shift=0,
    chr_data=None,
    fill_chr_ram=False,
    mutate_chr_ram=False,
    oam_mode="standard",
    pre_init_cb=None,
    nmi_extra_cb=None,
    irq_cb=None,
    enable_irq=False,
    extra_data_cb=None,
    prg_8k_copies=2,
):
    """Builds a synthetic NES 2.0 ROM driven by a per-frame `(ctrl, mask, scroll_x, scroll_y)`
    table applied inside NMI, with a completely quiet main loop during active rendering."""
    a = Asm(0xE000)
    emit_wait_vblanks(a)
    if pre_init_cb is not None:
        pre_init_cb(a)
    if fill_chr_ram:
        emit_fill_chr_ram(a)
    emit_load_palettes(a)
    emit_fill_nametables(a, count=4 if four_screen else 2)
    emit_setup_oam_bands(a, mode=oam_mode)

    # Initial OAM DMA
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)
    emit_idle_main_loop(a, enable_irq=enable_irq)

    # NMI handler: runs strictly during VBlank
    a.label("nmi")
    a.emit(0x48, 0x8A, 0x48, 0x98, 0x48)          # PHA; TXA; PHA; TYA; PHA

    # OAM DMA (first, while in VBlank)
    a.emit(0xA9, 0x00, 0x8D, 0x03, 0x20)
    a.emit(0xA9, 0x02, 0x8D, 0x14, 0x40)

    # Slightly nudge sprite 0 X so even static-scroll frames stay lively
    a.emit(0xAD, 0x03, 0x02, 0x18, 0x69, 0x05, 0x8D, 0x03, 0x02)

    a.emit(0xA6, 0x02)                            # LDX $02 (table index)
    if nmi_extra_cb is not None:
        nmi_extra_cb(a)

    if mutate_chr_ram:
        # Mutate 16 bytes (one tile) of CHR RAM every frame during VBlank
        a.emit(0x2C, 0x02, 0x20)
        a.emit(0xA9, 0x01, 0x8D, 0x06, 0x20)
        a.emit(0x8A, 0x0A, 0x0A, 0x0A, 0x0A, 0x8D, 0x06, 0x20)
        a.emit(0xA0, 0x10)
        a.label("mut_chr")
        a.emit(0x98, 0x45, 0x00, 0x18, 0x69, 0x5A, 0x8D, 0x07, 0x20)
        a.emit(0x88)
        a.branch(0xD0, "mut_chr")

    # Apply (ctrl, mask, scroll_x, scroll_y) from tables indexed by X
    a.emit(0x2C, 0x02, 0x20)                      # BIT $2002 (reset write toggle w)
    a.abs_op(0xBD, "tbl_sx")                      # LDA tbl_sx,X
    a.emit(0x8D, 0x05, 0x20)                      # STA $2005 (X scroll: coarse_x + fine_x)
    a.abs_op(0xBD, "tbl_sy")                      # LDA tbl_sy,X
    a.emit(0x8D, 0x05, 0x20)                      # STA $2005 (Y scroll: coarse_y 0..31 + fine_y 0..7)
    a.abs_op(0xBD, "tbl_ctrl")                    # LDA tbl_ctrl,X
    a.emit(0x09, 0x80, 0x8D, 0x00, 0x20)          # ORA #$80 (keep NMI on); STA $2000
    a.abs_op(0xBD, "tbl_mask")                    # LDA tbl_mask,X
    a.emit(0x8D, 0x01, 0x20)                      # STA $2001

    # Advance frame index modulo len(frames_cfg)
    a.emit(0xE8, 0xE0, len(frames_cfg))
    a.branch(0xD0, "nmi_keep")
    a.emit(0xA2, 0x00)
    a.label("nmi_keep")
    a.emit(0x86, 0x02)
    a.emit(0xE6, 0x00)                            # INC $00 (signal main loop)
    a.emit(0x68, 0xA8, 0x68, 0xAA, 0x68, 0x40)    # PLA; TAY; PLA; TAX; PLA; RTI

    a.label("irq")
    if irq_cb is not None:
        irq_cb(a)
    a.emit(0x40)                                  # RTI

    # Frame parameter tables
    a.label("tbl_ctrl")
    a.data([c & 0xFF for c, _, _, _ in frames_cfg])
    a.label("tbl_mask")
    a.data([m & 0xFF for _, m, _, _ in frames_cfg])
    a.label("tbl_sx")
    a.data([sx & 0xFF for _, _, sx, _ in frames_cfg])
    a.label("tbl_sy")
    a.data([sy & 0xFF for _, _, _, sy in frames_cfg])
    if extra_data_cb is not None:
        extra_data_cb(a)

    prg = a.build_8k() * prg_8k_copies
    if chr_data is None:
        chr_data = patterned_chr(chr_rom_1k) if chr_rom_1k > 0 else b""
    return nes2(
        prg,
        chr_data,
        mapper=mapper,
        mirroring=mirroring,
        four_screen=four_screen,
        chr_ram_shift=chr_ram_shift,
    )


def scroll_frames():
    """24 frames covering:
    - all fine_x (0..7) and all fine_y (0..7),
    - coarse X wrapping across the horizontal nametable boundary in both directions
      (NT 0 -> NT 1 and NT 1 -> NT 0, coarse_x = 0, 1, 15, 29, 30, 31),
    - coarse Y passing rows 29, 30, and 31 (Y scroll 232..255) in both vertical
      nametables, plus normal rows 0..28,
    - toggling BG/sprite pattern halves and both sprite-free (0x0E) and full (0x1E) masks."""
    cfgs = []
    # 1. All 8 fine_x (0..7) and all 8 fine_y (0..7) with coarse X near wrap and varied NT
    for i in range(8):
        nt = i & 3
        ctrl = nt | ((i & 1) << 4)
        mask = 0x0E if (i % 3 == 0) else 0x1E
        sx = (((28 + i) & 31) << 3) | i           # coarse_x wraps 28..31, 0..3; fine_x = 0..7
        sy = ((i * 3) << 3) | i                   # fine_y = 0..7
        cfgs.append((ctrl, mask, sx, sy))
    # 2. Row 29 (Y=232..239, fine_y = 0..7) wrapping to row 0 with vertical NT flip
    for i in range(8):
        nt = (i + 1) & 3
        ctrl = nt | (((i >> 1) & 1) << 4)
        mask = 0x1E if (i & 1) else 0x0E
        sx = (((31 - i) & 31) << 3) | (7 - i)     # reverse coarse_x and fine_x
        sy = 232 + i                              # row 29, fine_y = 0..7
        cfgs.append((ctrl, mask, sx, sy))
    # 3. Rows 30 and 31 (Y=240..255, attribute table fetched as tiles, wraps 31->0 without NT flip)
    for i in range(8):
        nt = (i + 2) & 3
        ctrl = nt | ((i & 1) << 4)
        mask = 0x1E if (i % 2 == 0) else 0x08     # includes left-8 clipped BG without sprites
        sx = (((15 + i * 5) & 31) << 3) | ((i * 3) & 7)
        sy = 240 + i * 2 + (i & 1)                # spans 240..255 (rows 30 and 31, varied fine_y)
        cfgs.append((ctrl, mask, sx, sy))
    return cfgs


def visibility_frames():
    """16 frames sweeping every BG/sprite enable & left-8 clipping combination,
    both 8x8 and 8x16 sprite heights, with varied scrolls."""
    masks = [
        0x0E,  # BG on unclipped, sprites off -> draw::alone + plain
        0x08,  # BG on clipped,   sprites off -> draw::alone + hide + plain
        0x16,  # BG off,          sprites on unclipped -> draw::both + hide
        0x10,  # BG off,          sprites on clipped   -> draw::both + hide
        0x1E,  # BG on unclipped, sprites on unclipped -> draw::alone + draw::both
        0x18,  # BG on clipped,   sprites on clipped
        0x1A,  # BG on unclipped, sprites on clipped
        0x1C,  # BG on clipped,   sprites on unclipped
    ]
    cfgs = []
    for half_idx, tall in enumerate((0x00, 0x20)):
        for i, mask in enumerate(masks):
            ctrl = tall | ((i & 1) << 4) | (((i >> 1) & 1) << 3) | (i & 3)
            sx = ((i * 7 + half_idx * 13) & 0xF8) | ((i + half_idx * 3) & 7)
            sy = (i * 29 + half_idx * 5) & 0xFF
            cfgs.append((ctrl, mask, sx, sy))
    return cfgs


def greyscale_emphasis_frames():
    """16 frames sweeping greyscale (0, 1) x all 8 emphasis bits ($00..$E0), mixing
    unclipped, clipped, and sprite-free masks."""
    base_masks = (0x1E, 0x0E, 0x18, 0x08)
    cfgs = []
    for i in range(16):
        emph = (i & 7) << 5
        grey = 1 if (i & 8) else 0
        mask = emph | base_masks[i & 3] | grey
        ctrl = (i & 3) | ((i & 1) << 4)
        sx = (i * 19 + 3) & 0xFF
        sy = (i * 13 + (i & 7)) & 0xFF
        cfgs.append((ctrl, mask, sx, sy))
    return cfgs


def emit_mmc1_write(a, addr):
    """Writes the 5-bit value in A (LSB first) to an MMC1 register at `addr`."""
    for bit in range(5):
        a.emit(0x8D, addr & 0xFF, (addr >> 8) & 0xFF)  # STA addr
        if bit < 4:
            a.emit(0x4A)                                # LSR A


def mmc1_4kib_rom():
    """Mapper 1 (MMC1) with 32 KiB CHR ROM (eight 4 KiB banks), 4 KiB CHR banking
    enabled, rotating CHR bank 0, CHR bank 1, and mirroring across 16 frames."""
    cfgs = []
    for i in range(16):
        ctrl = (i & 3) | ((i & 1) << 4)
        mask = 0x0E if (i % 4 == 0) else 0x1E
        sx = ((i * 11) & 0xF8) | (i & 7)
        sy = ((28 + (i & 3)) << 3) | ((i * 3) & 7)
        cfgs.append((ctrl, mask, sx, sy))

    def pre_init(a):
        a.emit(0xA9, 0x80, 0x8D, 0x00, 0x80)            # reset MMC1 shift register
        a.emit(0xA9, 0x1E)                              # 4 KiB CHR mode, PRG fix last, V mirroring
        emit_mmc1_write(a, 0x8000)
        a.emit(0xA9, 0x01)
        emit_mmc1_write(a, 0xA000)
        a.emit(0xA9, 0x05)
        emit_mmc1_write(a, 0xC000)

    def nmi_extra(a):
        # Rotate mirroring (bits 1..0) while keeping 4 KiB CHR mode ($1C | (X & 3))
        a.emit(0x8A, 0x29, 0x03, 0x09, 0x1C)
        emit_mmc1_write(a, 0x8000)
        # Rotate CHR bank 0 ($A000) and CHR bank 1 ($C000) across the eight 4 KiB banks
        a.emit(0x8A, 0x29, 0x07)
        emit_mmc1_write(a, 0xA000)
        a.emit(0x8A, 0x49, 0x05, 0x29, 0x07)
        emit_mmc1_write(a, 0xC000)

    return build_table_rom(
        cfgs,
        mapper=1,
        mirroring=1,
        chr_rom_1k=32,
        pre_init_cb=pre_init,
        nmi_extra_cb=nmi_extra,
        prg_8k_copies=4,
    )


def mmc3_1kib_rom(with_irq=False):
    """Mapper 4 (MMC3) with 32 KiB CHR ROM (thirty-two 1 KiB banks), setting four
    distinct 1 KiB banks inside the active 4 KiB background half and toggling CHR
    A12 inversion across 16 frames."""
    cfgs = []
    for i in range(16):
        # Alternate BG between $1000 (when $8000 bit7=0) and $0000 (when $8000 bit7=1)
        # with sprites on the opposite half so BG always uses the four 1 KiB banks R2..R5
        # and A12 rises every scanline.
        ctrl = (0x10 if (i & 1) == 0 else 0x08) | (i & 3)
        mask = 0x0E if (i % 4 == 0) else 0x1E
        sx = ((29 + (i & 3)) << 3) | (i & 7)
        sy = ((28 + (i & 3)) << 3) | (i & 7)
        cfgs.append((ctrl, mask, sx, sy))

    def emit_mmc3_banks(a, r_base_from_x=False):
        if not r_base_from_x:
            # Initial distinct 1 KiB banks: R0=0, R1=4, R2=9, R3=14, R4=21, R5=27
            for reg, val in ((0, 0), (1, 4), (2, 9), (3, 14), (4, 21), (5, 27)):
                a.emit(0xA9, reg, 0x8D, 0x00, 0x80)
                a.emit(0xA9, val, 0x8D, 0x01, 0x80)
            a.emit(0xA9, 0x00, 0x8D, 0x00, 0xA0)        # vertical mirroring
            a.emit(0x8D, 0x00, 0xE0)                    # disable IRQ
        else:
            # Compute $8000 CHR inversion bit = 0x80 if (X & 1) else 0x00 -> store in $12
            a.emit(0x8A, 0x29, 0x01, 0xF0, 0x04, 0xA9, 0x80, 0xD0, 0x02, 0xA9, 0x00)
            a.emit(0x85, 0x12)
            # Four distinct 1 KiB banks in R2..R5 (and 2 KiB banks in R0..R1), rotated by X
            for reg, off in ((0, 0), (1, 6), (2, 3), (3, 11), (4, 19), (5, 26)):
                a.emit(0xA5, 0x12, 0x09, reg, 0x8D, 0x00, 0x80)
                a.emit(0x8A, 0x18, 0x69, off, 0x29, 0x1F, 0x8D, 0x01, 0x80)
            a.emit(0x8A, 0x29, 0x01, 0x8D, 0x00, 0xA0)  # toggle mirroring
            if with_irq:
                a.emit(0x8D, 0x00, 0xE0)                # ack/disable
                a.emit(0xA9, 40, 0x8D, 0x00, 0xC0)      # latch = 40 scanlines
                a.emit(0x8D, 0x01, 0xC0)                # reload
                a.emit(0x8D, 0x01, 0xE0)                # enable IRQ

    def irq_handler(a):
        a.emit(0x48, 0x8D, 0x00, 0xE0, 0x68)            # PHA; STA $E000 (ack); PLA

    return build_table_rom(
        cfgs,
        mapper=4,
        mirroring=1,
        chr_rom_1k=32,
        pre_init_cb=lambda a: emit_mmc3_banks(a, False),
        nmi_extra_cb=lambda a: emit_mmc3_banks(a, True),
        irq_cb=irq_handler if with_irq else None,
        enable_irq=with_irq,
        prg_8k_copies=4,
    )


def mapper_119_tqrom_rom():
    """Mapper 119 (TQROM): 64 KiB CHR ROM + 8 KiB CHR RAM with bit 6 ($40) selecting
    CHR RAM per 1 KiB slot. Maps mixed ROM and RAM 1 KiB banks inside the SAME 4 KiB
    background half (R2..R5) and rotates ROM/RAM assignments across 16 frames."""
    cfgs = []
    for i in range(16):
        ctrl = (0x10 if (i & 1) == 0 else 0x08) | (i & 3)
        mask = 0x0E if (i % 4 == 0) else 0x1E
        sx = ((28 + (i & 3)) << 3) | (i & 7)
        sy = ((28 + (i & 3)) << 3) | ((i * 5) & 7)
        cfgs.append((ctrl, mask, sx, sy))

    def pre_init(a):
        # Map all 8 KiB of CHR RAM ($40..$47) into $0000..$1FFF so fill_chr_ram populates it
        for reg, val in ((0, 0x40), (1, 0x42), (2, 0x44), (3, 0x45), (4, 0x46), (5, 0x47)):
            a.emit(0xA9, reg, 0x8D, 0x00, 0x80)
            a.emit(0xA9, val, 0x8D, 0x01, 0x80)
        a.emit(0xA9, 0x00, 0x8D, 0x00, 0xA0)
        a.emit(0x8D, 0x00, 0xE0)

    def nmi_extra(a):
        # Alternate CHR inversion bit 7 ($00 / $80) in $12
        a.emit(0x8A, 0x29, 0x01, 0xF0, 0x04, 0xA9, 0x80, 0xD0, 0x02, 0xA9, 0x00)
        a.emit(0x85, 0x12)
        # Mix ROM (< $40) and RAM ($40..$47) inside the SAME 4 KiB half:
        # R0 = RAM ($40 | ((X*2) & 6)), R1 = ROM ((X*2 + 4) & $3E),
        # R2 = ROM ((X + 3) & $3F),     R3 = RAM ($40 | ((X + 1) & 7)),
        # R4 = ROM ((X + 17) & $3F),    R5 = RAM ($40 | ((X + 5) & 7))
        specs = [
            (0, True, 0, 0x06),
            (1, False, 4, 0x3E),
            (2, False, 3, 0x3F),
            (3, True, 1, 0x07),
            (4, False, 17, 0x3F),
            (5, True, 5, 0x07),
        ]
        for reg, is_ram, off, mask in specs:
            a.emit(0xA5, 0x12, 0x09, reg, 0x8D, 0x00, 0x80)
            a.emit(0x8A, 0x18, 0x69, off, 0x29, mask)
            if is_ram:
                a.emit(0x09, 0x40)
            a.emit(0x8D, 0x01, 0x80)
        a.emit(0x8A, 0x29, 0x01, 0x8D, 0x00, 0xA0)

    return build_table_rom(
        cfgs,
        mapper=119,
        mirroring=1,
        chr_rom_1k=64,
        chr_ram_shift=7,
        fill_chr_ram=True,
        pre_init_cb=pre_init,
        nmi_extra_cb=nmi_extra,
        prg_8k_copies=4,
    )


def vrc6_rom_nametables_rom():
    """Mapper 24 (VRC6a): 16 KiB CHR ROM where banks 0..7 are distinct 1 KiB pattern
    banks (exercising Band with 4 different 1 KiB banks in one 4 KiB half) and banks
    8..15 are valid distinct nametable + attribute pages mapped directly from CHR ROM."""
    patterns = patterned_chr(8, seed=2400)
    nametables = b"".join(rom_nametable_page(p) for p in range(8))
    chr_data = patterns + nametables  # 16 KiB total

    # B003 modes cycling: $30 (1K CHR + ROM NT V), $34 (1K CHR + ROM NT H),
    # $31 (2K CHR + 4 distinct ROM NTs R4..R7), $20 (CIRAM NTs)
    modes = (0x30, 0x34, 0x31, 0x30, 0x38, 0x3C, 0x31, 0x20)
    cfgs = []
    for i in range(16):
        ctrl = (i & 3) | ((i & 1) << 4)
        mask = 0x0E if (i % 3 == 0) else 0x1E
        sx = ((29 + (i & 3)) << 3) | (i & 7)
        sy = ((28 + (i & 3)) << 3) | ((i * 3) & 7)
        cfgs.append((ctrl, mask, sx, sy))

    def pre_init(a):
        a.emit(0xA9, 0x00, 0x8D, 0x01, 0xF0)            # disable VRC6 IRQ
        a.emit(0xA9, 0x20, 0x8D, 0x03, 0xB0)            # start in CIRAM mode while init runs
        for i, val in enumerate((0, 1, 2, 3)):
            a.emit(0xA9, val, 0x8D, i, 0xD0)
        for i, val in enumerate((4, 5, 8, 9)):
            a.emit(0xA9, val, 0x8D, i, 0xE0)

    def nmi_extra(a):
        # Rotate 1 KiB pattern banks R0..R3 ($D000..$D003) and ROM nametable banks R4..R7 ($E000..$E003).
        for i in range(4):
            a.emit(0x8A, 0x18, 0x69, i * 2, 0x29, 0x07, 0x8D, i, 0xD0)
        for i, base in ((0, 8), (1, 10), (2, 12), (3, 14)):
            a.emit(0x8A, 0x29, 0x01, 0x18, 0x69, base, 0x8D, i, 0xE0)
        a.emit(0x8A, 0x29, 0x07, 0xA8)                  # TAY (0..7)
        a.abs_op(0xB9, "vrc6_modes")                    # LDA vrc6_modes,Y
        a.emit(0x8D, 0x03, 0xB0)                        # STA $B003

    def extra_data(a):
        a.label("vrc6_modes")
        a.data(modes)

    return build_table_rom(
        cfgs,
        mapper=24,
        mirroring=1,
        chr_data=chr_data,
        pre_init_cb=pre_init,
        nmi_extra_cb=nmi_extra,
        extra_data_cb=extra_data,
        prg_8k_copies=4,
    )


def sunsoft4_rom_nametables_rom():
    """Mapper 68 (Sunsoft 4): 256 KiB CHR ROM where pages 0..15 are pattern tables
    and pages $80..$87 are distinct nametable + attribute pages in CHR ROM."""
    # Only pages 0..15 and $80..$87 are mapped; fill 256 KiB cleanly
    chr_buf = bytearray(256 * 1024)
    chr_buf[0 : 16 * 1024] = patterned_chr(16, seed=6800)
    for p in range(8):
        off = (0x80 + p) * 1024
        chr_buf[off : off + 1024] = rom_nametable_page(p + 16)

    cfgs = []
    for i in range(12):
        ctrl = (i & 3) | ((i & 1) << 4)
        mask = 0x0E if (i % 3 == 0) else 0x1E
        sx = ((29 + (i & 3)) << 3) | (i & 7)
        sy = ((28 + (i & 3)) << 3) | ((i * 3) & 7)
        cfgs.append((ctrl, mask, sx, sy))

    def pre_init(a):
        for reg, val in ((0x8000, 0), (0x9000, 2), (0xA000, 4), (0xB000, 6)):
            a.emit(0xA9, val, 0x8D, reg & 0xFF, reg >> 8)
        a.emit(0xA9, 0x00, 0x8D, 0x00, 0xC0)            # NT0 = ROM page $80
        a.emit(0xA9, 0x01, 0x8D, 0x00, 0xD0)            # NT1 = ROM page $81
        a.emit(0xA9, 0x00, 0x8D, 0x00, 0xE0)            # CIRAM while init runs

    def nmi_extra(a):
        # Rotate 2 KiB CHR banks ($8000..$B000), ROM NT banks ($C000/$D000), and $E000 ($10..$13)
        for idx, reg in enumerate((0x8000, 0x9000, 0xA000, 0xB000)):
            a.emit(0x8A, 0x18, 0x69, idx * 2, 0x29, 0x07, 0x8D, reg & 0xFF, reg >> 8)
        a.emit(0x8A, 0x29, 0x07, 0x8D, 0x00, 0xC0)      # NT0 = $80 | (X & 7)
        a.emit(0x8A, 0x18, 0x69, 0x03, 0x29, 0x07, 0x8D, 0x00, 0xD0)  # NT1 = $80 | ((X+3) & 7)
        a.emit(0x8A, 0x29, 0x03, 0x09, 0x10, 0x8D, 0x00, 0xE0)        # ROM nametables, mirroring 0..3

    return build_table_rom(
        cfgs,
        mapper=68,
        mirroring=1,
        chr_data=bytes(chr_buf),
        pre_init_cb=pre_init,
        nmi_extra_cb=nmi_extra,
        prg_8k_copies=4,
    )


def parse_coverage(path):
    counts = {}
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split(None, 1)
            if len(parts) == 2 and parts[1].isdigit():
                counts[parts[0]] = int(parts[1])
    return counts


class BandTests(unittest.TestCase):
    """Compares fast block execution (`Band`, `draw::alone`/`plain`/`both`) against
    cycle-by-cycle execution across scrolls, visibility, sprites, regions, and boards."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ratnes_bands_")
        self.addCleanup(self.tmp.cleanup)

    def path(self, name):
        return os.path.join(self.tmp.name, name)

    def run_mode(self, rom_path, name, *options):
        state = self.path(name + ".state")
        wav = self.path(name + ".wav")
        done = ratnes(
            "run",
            rom_path,
            "--hash-every",
            "1",
            "--save-state",
            state,
            "--wav",
            wav,
            *options,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(state, "rb") as f:
            st = f.read()
        with open(wav, "rb") as f:
            au = f.read()
        return done.stdout, st, au

    def check_both(self, rom_bytes, tag, frames, *extra, min_pictures=4):
        rom_path = self.path(tag + ".nes")
        with open(rom_path, "wb") as f:
            f.write(rom_bytes)
        cov_path = self.path(tag + ".cov")
        args = ("--frames", str(frames), *extra)
        fast = self.run_mode(rom_path, tag + "_fast", *args)
        slow = self.run_mode(rom_path, tag + "_slow", "--coverage", cov_path, *args)
        self.assertEqual(fast[1], slow[1], f"console state diverged ({tag}, {extra})")
        self.assertEqual(fast[2], slow[2], f"audio diverged ({tag}, {extra})")
        self.assertEqual(fast[0], slow[0], f"video hashes diverged ({tag}, {extra})")
        pictures = {part for part in fast[0].split() if part.startswith(b"sha256=")}
        self.assertGreaterEqual(len(pictures), min_pictures, f"pictures did not vary ({tag})")
        return parse_coverage(cov_path)

    def test_scrolls_and_fine_x(self):
        cfgs = scroll_frames()
        for name, mirroring in (("vertical", 1), ("horizontal", 0)):
            with self.subTest(mirroring=name):
                rom = build_table_rom(cfgs, mapper=0, mirroring=mirroring, chr_rom_1k=8)
                self.check_both(rom, f"scroll_{name}", len(cfgs) + 4, min_pictures=12)

    def test_visibility_clipping_and_sprite_counts(self):
        cfgs = visibility_frames()
        with self.subTest(sprites="0_1_8_9_adjacent"):
            rom = build_table_rom(cfgs, mapper=0, mirroring=1, chr_rom_1k=8, oam_mode="standard")
            cov = self.check_both(rom, "vis_sprites", len(cfgs) + 4, min_pictures=10)
            self.assertGreater(cov.get("ppu.sprite_overflow.sets", 0), 5)
        with self.subTest(sprites="none_all_alone"):
            rom = build_table_rom(cfgs, mapper=0, mirroring=1, chr_rom_1k=8, oam_mode="none")
            cov = self.check_both(rom, "vis_no_sprites", len(cfgs) + 4, min_pictures=8)
            self.assertEqual(cov.get("ppu.sprite_overflow.sets", 0), 0)

    def test_greyscale_and_emphasis(self):
        cfgs = greyscale_emphasis_frames()
        rom = build_table_rom(cfgs, mapper=0, mirroring=1, chr_rom_1k=8)
        self.check_both(rom, "grey_emph", len(cfgs) + 4, min_pictures=12)

    def test_regions_ntsc_pal_dendy(self):
        cfgs = scroll_frames()[:12]
        rom = build_table_rom(cfgs, mapper=0, mirroring=1, chr_rom_1k=8)
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self.check_both(rom, f"region_{region}", 14, "--region", region, min_pictures=8)

    def test_nrom_rom_ram_and_four_screen(self):
        cfgs = scroll_frames()[:14]
        with self.subTest(kind="chr_rom"):
            rom = build_table_rom(cfgs, mapper=0, mirroring=1, chr_rom_1k=8)
            self.check_both(rom, "nrom_rom", 16, min_pictures=8)
        with self.subTest(kind="chr_ram"):
            rom = build_table_rom(
                cfgs,
                mapper=0,
                mirroring=0,
                chr_rom_1k=0,
                chr_ram_shift=7,
                fill_chr_ram=True,
                mutate_chr_ram=True,
            )
            self.check_both(rom, "nrom_ram", 16, min_pictures=8)
        with self.subTest(kind="four_screen"):
            rom = build_table_rom(cfgs, mapper=0, four_screen=True, chr_rom_1k=8)
            self.check_both(rom, "four_screen", 16, min_pictures=8)

    def test_mmc1_4kib_banks(self):
        self.check_both(mmc1_4kib_rom(), "mmc1_4k", 18, min_pictures=8)

    def test_mmc3_1kib_banks(self):
        for with_irq in (False, True):
            with self.subTest(with_irq=with_irq):
                cov = self.check_both(
                    mmc3_1kib_rom(with_irq=with_irq), f"mmc3_irq_{int(with_irq)}", 18, min_pictures=8
                )
                if with_irq:
                    self.assertGreater(cov.get("int.irq", 0), 5)
                else:
                    self.assertEqual(cov.get("int.irq", 0), 0)

    def test_mapper_119_tqrom_mixed_rom_and_ram(self):
        self.check_both(mapper_119_tqrom_rom(), "m119_tqrom", 18, min_pictures=8)

    def test_rom_nametables_vrc6_and_sunsoft4(self):
        with self.subTest(board="vrc6"):
            self.check_both(vrc6_rom_nametables_rom(), "vrc6_rom_nt", 18, min_pictures=8)
        with self.subTest(board="sunsoft4"):
            self.check_both(sunsoft4_rom_nametables_rom(), "sunsoft4_rom_nt", 14, min_pictures=8)


if __name__ == "__main__":
    unittest.main()
