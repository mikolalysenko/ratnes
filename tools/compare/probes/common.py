"""Shared 6502 routines and constants for hardware probe ROMs."""

# Output table starts at $0300; completion marker is written to $03FE..$03FF.
OUT_BASE = 0x0300
DONE_LO = 0x03FE
DONE_HI = 0x03FF
DONE_MAGIC = (0xD0, 0x0D)

# PPU / APU / IO registers
PPUCTRL = 0x2000
PPUMASK = 0x2001
PPUSTATUS = 0x2002
OAMADDR = 0x2003
OAMDATA = 0x2004
PPUSCROLL = 0x2005
PPUADDR = 0x2006
PPUDATA = 0x2007
OAMDMA = 0x4014
APUSTATUS = 0x4015
JOY1 = 0x4016
JOY2 = 0x4017

# NTSC frame length with rendering off: 262 * 341 = 89,342 dots = 29,780 + 2/3 CPU cycles.
# Delaying 29,781 CPU cycles advances the phase by +1 PPU dot per frame.
NTSC_FRAME_DOTS = 89342
NTSC_ODD_FRAME_DOTS = 89341


def emit_reset_preamble(a, skip_warmup=True):
    """Standard 6502 reset initialization. Leaves rendering off and NMI disabled.
    If skip_warmup is True, waits 2 vblanks so PPU warm-up locking is cleared."""
    a.sei()
    a.cld()
    a.ldx_imm(0x40)
    a.stx_abs(JOY2)     # disable frame counter IRQ
    a.ldx_imm(0xFF)
    a.txs()
    a.inx()             # X = 0
    a.stx_abs(PPUCTRL)
    a.stx_abs(PPUMASK)
    a.stx_abs(0x4010)   # disable DMC IRQ
    # Clear $0300-$03FF so output starts clean.
    a.lda_imm(0x00)
    a.label("__clr_out")
    a.sta_abx(OUT_BASE)
    a.inx()
    a.bne("__clr_out")
    if skip_warmup:
        a.bit_abs(PPUSTATUS)
        a.label("__wvb1")
        a.bit_abs(PPUSTATUS)
        a.bpl("__wvb1")
        a.label("__wvb2")
        a.bit_abs(PPUSTATUS)
        a.bpl("__wvb2")


def emit_done(a):
    """Writes the completion marker at $03FE..$03FF and spins forever."""
    a.lda_imm(DONE_MAGIC[0])
    a.sta_abs(DONE_LO)
    a.lda_imm(DONE_MAGIC[1])
    a.sta_abs(DONE_HI)
    a.label("__done")
    a.jmp("__done")


def emit_sync_vbl_sub(a, name="sync_vbl"):
    """Emits blargg's exact-to-1-PPU-dot VBL synchronization routine (rendering off).

    https://www.nesdev.org/wiki/PPU_frame_timing
    Adapted from blargg's ppu_vbl_nmi/source/common/sync_vbl.s.
    On RTS, the second BIT $2002 inside the fine loop has just read bit 7 = 1
    (clearing VBL) at the earliest dot where $2002 returns bit 7 = 1.
    Clobbers A, Y, flags. Preserves X.
    """
    a.align(128)
    a.label(name)
    a.sei()
    a.lda_imm(0x00)
    a.sta_abs(PPUCTRL)
    a.sta_abs(PPUMASK)
    a.bit_abs(PPUSTATUS)
    a.label(f"{name}_w1")
    a.bit_abs(PPUSTATUS)
    a.bpl(f"{name}_w1")
    a.delay_y(29771, f"{name}_d1")
    a.bit_abs(PPUSTATUS)
    a.bmi(f"{name}_s")
    a.delay_small(4)
    a.label(f"{name}_s")
    a.delay_y(24, f"{name}_d2")
    # Fine loop: EXACTLY 27 CPU cycles per iteration (1103 * 27 = 29781 = 1 frame + 1 dot).
    a.align(32)
    a.label(f"{name}_fine")
    a.delay_y(16, f"{name}_d3")   # 16
    a.bit_abs(PPUSTATUS)          # 4
    a.bit_abs(PPUSTATUS)          # 4
    a.bpl(f"{name}_fine", same_page=True)  # 3 (taken)
    a.rts()


def emit_wait_vbl_dot_shift(a, uid):
    """Given sync just finished on VBL clear, delays 29,781 cycles (1 frame + 1 dot).
    Clobbers Y and flags. Actually accounts for loop overhead outside!"""
    a.delay_y(29781, uid)


def make_solid_chr():
    """Creates an 8 KiB CHR ROM with useful test tiles:
      tile 0: transparent (all color 0)
      tile 1: solid opaque (all color 1: lo=FF, hi=00)
      tile 2: solid opaque (all color 3: lo=FF, hi=FF)
      tile 3: single pixel at x=0 (all rows: lo=80, hi=00)
      tile 4: single pixel at x=7 (all rows: lo=01, hi=00)
      tile 5: right half opaque (x=4..7: lo=0F, hi=00)
      tile 6: left half opaque (x=0..3: lo=F0, hi=00)
    Same tiles in both pattern tables ($0000 and $1000)."""
    buf = bytearray(8192)
    def put(base, idx, lo, hi):
        off = base + idx * 16
        buf[off:off + 8] = bytes([lo] * 8)
        buf[off + 8:off + 16] = bytes([hi] * 8)

    for base in (0x0000, 0x1000):
        put(base, 0, 0x00, 0x00)
        put(base, 1, 0xFF, 0x00)
        put(base, 2, 0xFF, 0xFF)
        put(base, 3, 0x80, 0x00)
        put(base, 4, 0x01, 0x00)
        put(base, 5, 0x0F, 0x00)
        put(base, 6, 0xF0, 0x00)
    return bytes(buf)


def emit_fill_palette_and_nt(a, bg_tiles_fn=None, sprite0=None):
    """Writes a clean palette ($3F00 = $0F, colors 1-3 = $30, $16, $21;
    sprite 0 palette = $0F, $30, $16, $21), clears nametable $2000 (32x30),
    optionally fills nametable with bg_tiles_fn(a), clears OAM, and
    optionally writes sprite 0 tuple (y, tile, attr, x)."""
    # Clear palette
    a.bit_abs(PPUSTATUS)
    a.lda_imm(0x3F)
    a.sta_abs(PPUADDR)
    a.lda_imm(0x00)
    a.sta_abs(PPUADDR)
    for _ in range(8):
        for c in (0x0F, 0x30, 0x16, 0x21):
            a.lda_imm(c)
            a.sta_abs(PPUDATA)

    # Clear nametable $2000 (1024 bytes)
    a.lda_imm(0x20)
    a.sta_abs(PPUADDR)
    a.lda_imm(0x00)
    a.sta_abs(PPUADDR)
    a.ldx_imm(0x04)
    a.ldy_imm(0x00)
    a.lda_imm(0x00)
    a.label("__clr_nt")
    a.sta_abs(PPUDATA)
    a.iny()
    a.bne("__clr_nt")
    a.dex()
    a.bne("__clr_nt")

    if bg_tiles_fn is not None:
        bg_tiles_fn(a)

    # Clear OAM via $0200 page + OAMDMA ($4014)
    a.lda_imm(0xFF)
    a.ldx_imm(0x00)
    a.label("__clr_oam")
    a.sta_abx(0x0200)
    a.inx()
    a.bne("__clr_oam")

    if sprite0 is not None:
        sy, stile, sattr, sx = sprite0
        for i, val in enumerate((sy, stile, sattr, sx)):
            a.lda_imm(val)
            a.sta_abs(0x0200 + i)

    a.lda_imm(0x00)
    a.sta_abs(OAMADDR)
    a.lda_imm(0x02)
    a.sta_abs(OAMDMA)
    # Reset scroll to (0, 0)
    a.bit_abs(PPUSTATUS)
    a.lda_imm(0x00)
    a.sta_abs(PPUSCROLL)
    a.sta_abs(PPUSCROLL)


def emit_fill_row(a, row, col_start, count, tile_idx):
    """Fills `count` tiles in nametable $2000 starting at (row, col_start)."""
    addr = 0x2000 + row * 32 + col_start
    a.lda_imm((addr >> 8) & 0xFF)
    a.sta_abs(PPUADDR)
    a.lda_imm(addr & 0xFF)
    a.sta_abs(PPUADDR)
    a.lda_imm(tile_idx)
    for _ in range(count):
        a.sta_abs(PPUDATA)
