"""PPU and NMI timing probes (probes 1-6, 9, 14).

Every probe synchronizes to VBL using blargg's 1-PPU-dot `sync_vbl` routine so
that the output table is anchored to the earliest dot at which `$2002` returns
bit 7 = 1, independent of CPU/PPU power-on alignment.
"""

from .asm6502 import Asm
from .common import (
    NTSC_FRAME_DOTS,
    OAMADDR,
    OAMDATA,
    OAMDMA,
    OUT_BASE,
    PPUADDR,
    PPUCTRL,
    PPUDATA,
    PPUMASK,
    PPUSCROLL,
    PPUSTATUS,
    emit_done,
    emit_fill_palette_and_nt,
    emit_fill_row,
    emit_reset_preamble,
    emit_sync_vbl_sub,
    make_solid_chr,
)


def _make_probe_chr():
    """Extends make_solid_chr with tile 7: only row 0 has opaque pixels (all 8 px)."""
    buf = bytearray(make_solid_chr())
    for base in (0x0000, 0x1000):
        # tile 7: row 0 = FF (lo), rows 1-7 = 00
        off = base + 7 * 16
        buf[off] = 0xFF
        # tile 8: row 0 pixel 0 only (80), rows 1-7 = 00
        off8 = base + 8 * 16
        buf[off8] = 0x80
    return bytes(buf)


def build_p01_vbl_set():
    """Probe 1: $2002 read around VBL set (scanline 241, dot 1) and NMI suppression.

    Output:
      $0300..$030D (14 bytes): raw $2002 value read at T_sync - 6 + i dots.
      $0310..$031D (14 bytes): 1 if NMI fired on step i, else 0.
    """
    a = Asm(0xC000)
    a.label("nmi")
    a.inc_zp(0x00)   # 5 cycles
    a.rti()          # 6 cycles (total NMI = 7 + 5 + 6 = 18 cycles)

    a.label("reset")
    emit_reset_preamble(a)
    a.jsr("sync_vbl")
    # On RTS, we are 8 cycles after T_sync (2nd BIT $2002 inside sync_vbl).
    # First step target: T_sync + 29781 - 2 cycles (= next frame, T_sync - 5 dots).
    # Actually start at T_sync - 6 dots -> 29780 - 2 = 29778?
    # Let's check:
    #   29780 cycles = 89340 dots = 1 frame - 2 dots
    #   29779 cycles = 89337 dots = 1 frame - 5 dots
    #   29778 cycles = 89334 dots = 1 frame - 8 dots
    # Starting at -5 dots relative to T_sync: 29779 cycles from T_sync to read.
    # Overhead before first LDA $2002:
    #   RTS already elapsed 8 cycles from T_sync.
    #   LDX #0 (2) + setup loop entry:
    #   If we enable NMI right before delay, ensure VBL is clear (it is!).
    a.ldx_imm(0x00)          # 2
    a.lda_imm(0x00)          # 2
    a.sta_zp(0x00)           # 3
    a.lda_imm(0x80)          # 2
    a.sta_abs(PPUCTRL)       # 4 (NMI enabled while VBL clear)
    # Wait: elapsed since T_sync = 8 + 13 = 21 cycles.
    # Need 29779 - 21 - 4 (for LDA $2002 itself) = 29754 cycles until LDA $2002!
    a.delay_y(29754, "p01_init")

    a.label("p01_loop")
    a.lda_abs(PPUSTATUS)     # 4 (read on cycle 4!)
    a.sta_abx(OUT_BASE)      # 5 (abs,X store is always 5 cycles)
    # Allow time for NMI to fire if it wasn't suppressed (and after 1-instr delay).
    a.delay_small(20)        # 20
    # Equalize whether NMI fired (18 cycles) or not.
    a.lda_zp(0x00)           # 3
    a.beq("p01_no_nmi")      # 2 (not taken) / 3 (taken)
    a.nop()                  # 2
    a.jmp("p01_after_nmi")   # 3  (total taken path with NMI = 18+3+2+2+3 = 28)
    a.label("p01_no_nmi")
    a.delay_small(22)        # 22 (total no-NMI path = 3+3+22 = 28)
    a.label("p01_after_nmi")
    a.sta_abx(OUT_BASE + 0x10)  # 5
    a.lda_imm(0x00)          # 2
    a.sta_zp(0x00)           # 3
    a.inx()                  # 2
    a.cpx_imm(14)            # 2
    a.beq("p01_done")        # 2 (not taken)
    # Loop body elapsed from end of LDA $2002 to end of BEQ:
    #   5 + 20 + 10 (no_nmi path is 28, minus 18 if NMI ran = 10) + 5 + 2 + 3 + 2 + 2 + 2 = 51 cycles.
    # Plus delay_y + JMP (3) + LDA $2002 (4) must equal 29781 cycles (1 frame + 1 dot).
    # Wait: verify NMI path:
    #   LDA $2002 (4, ends at t0)
    #   STA $0300,X (5)
    #   delay_small(20) (20)
    #   If NMI ran: +18, then LDA $00 (3), BEQ nt (2), NOP (2), JMP (3) => 28
    #   If no NMI:      LDA $00 (3), BEQ tk (3), delay_small(22) (22) => 28
    #   So from t0 to p01_after_nmi is ALWAYS 5 + 20 + 28 = 53 cycles!
    #   Then STA $0310,X (5) + LDA #0 (2) + STA $00 (3) + INX (2) + CPX #14 (2) + BEQ nt (2) = 16 cycles.
    #   Total = 53 + 16 = 69 cycles.
    #   Need 29781 - 69 - 3 (JMP) - 4 (LDA $2002) = 29705 cycles!
    a.delay_y(29705, "p01_step")
    a.jmp("p01_loop")        # 3

    a.label("p01_done")
    a.lda_imm(0x00)
    a.sta_abs(PPUCTRL)
    emit_done(a)
    emit_sync_vbl_sub(a)
    return a.build_nrom(reset_label="reset", nmi_label="nmi", chr_data=_make_probe_chr())


def build_p02_vbl_clear():
    """Probe 2: $2002 read around end of VBL (pre-render line 261, dot 1).

    Each step turns rendering ON during scanlines ~1..40 so sprite 0 hit and
    sprite overflow are both set, then turns rendering OFF before pre-render
    line 261 dot 338 (avoiding odd-frame dot skip). Sweeps 14 dots starting
    at pre-render dot (T_sync_pre - 5).

    Output:
      $0300..$030D (14 bytes): raw $2002 value read at each step (bits 7/6/5 = VBL/S0/OVF).
    """
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a)

    def bg_fn(asm):
        # Solid tile 1 across row 5 (scanlines 40..47)
        emit_fill_row(asm, 5, 0, 32, 1)

    emit_fill_palette_and_nt(a, bg_tiles_fn=bg_fn, sprite0=(39, 1, 0x00, 40))
    # Add 8 more sprites at Y=39 (total 9 sprites on scanline 40 -> overflow!).
    for i in range(1, 9):
        a.lda_imm(39)
        a.sta_abs(0x0200 + i * 4)
        a.lda_imm(1)
        a.sta_abs(0x0200 + i * 4 + 1)
        a.lda_imm(0)
        a.sta_abs(0x0200 + i * 4 + 2)
        a.lda_imm(40 + i * 16)
        a.sta_abs(0x0200 + i * 4 + 3)
    a.lda_imm(0x00)
    a.sta_abs(OAMADDR)
    a.lda_imm(0x02)
    a.sta_abs(OAMDMA)

    a.jsr("sync_vbl")
    # Now 8 cycles after T_sync = (241, 2).
    # One full frame + pre-render dot 1:
    #   From (241, 2) to (261, 2) = 20 * 341 = 6820 dots = 2273.33 cycles.
    #   Turn rendering ON at +2500 cycles (scanline ~2), OFF at +10000 cycles (scanline ~68).
    #   Then read $2002 at (241, 2) + 29780 + 2273 - 5 dots:
    #     29780 = 1 frame - 2 dots; 2273 cycles = 6819 dots = (261, 1) - (241, 2).
    #     So T_sync + 29779 + 2273 = 32052 cycles -> (261, 1) - 5 dots = (260, 337)!
    a.ldx_imm(0x00)          # 2
    a.delay_y(2500 - 10, "p02_pre_on")
    a.label("p02_loop")
    # Enable rendering (BG + sprites + left edge) during visible lines.
    # Reset scroll to (0, 0) via $2005/$2006?
    # Note: rendering off skips t->v copy on pre-render line, so set v=0 before turning on!
    a.lda_imm(0x00)          # 2
    a.sta_abs(PPUADDR)       # 4
    a.sta_abs(PPUADDR)       # 4
    a.lda_imm(0x1E)          # 2
    a.sta_abs(PPUMASK)       # 4
    a.delay_y(7500, "p02_vis")
    a.lda_imm(0x00)          # 2
    a.sta_abs(PPUMASK)       # 4
    # Wait until pre-render read point.
    # From start of p02_loop to here: 2+4+4+2+4+7500+2+4 = 7522 cycles.
    # On iteration 0, loop started at T_sync + 2500.
    # Target read for iteration 0: T_sync + 32052 (261, 1 - 5 dots = 260, 337).
    # Wait: 32052 - (2500 + 7522) - 4 (LDA $2002) = 22026 cycles!
    a.delay_y(22026, "p02_to_pre")
    a.lda_abs(PPUSTATUS)     # 4
    a.sta_abx(OUT_BASE)      # 5
    a.inx()                  # 2
    a.cpx_imm(14)            # 2
    a.beq("p02_done")        # 2 (not taken)
    # Next iteration must start 29781 cycles after this iteration started.
    # From start of p02_loop to end of BEQ:
    #   7522 + 22026 + 4 + 5 + 2 + 2 + 2 = 29563 cycles.
    # Need 29781 - 29563 - 3 (JMP) = 215 cycles!
    a.delay_y(215, "p02_step")
    a.jmp("p02_loop")        # 3

    a.label("p02_done")
    emit_done(a)
    emit_sync_vbl_sub(a)
    return a.build_nrom(reset_label="reset", chr_data=_make_probe_chr())


def build_p03_sprite0_hit():
    """Probe 3: First cycle/dot at which sprite 0 hit ($2002 bit 6) reads as set.

    Sprite 0 is a single opaque pixel at (x=40, y=40), i.e., scanline 40, dot 41.
    Background row 5 (scanlines 40..47) is solid opaque tile 1.
    Rendering is turned ON at scanline ~2 and OFF at scanline ~60 (avoiding
    odd-frame skip). Sweeps 18 steps of +1 PPU dot each across scanline 40 dot 41.

    Output:
      $0300..$0311 (18 bytes): raw $2002 value read at each step (bit 6 = sprite 0 hit).
    """
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a)

    def bg_fn(asm):
        emit_fill_row(asm, 5, 0, 32, 1)

    # Note: rendering turns ON at scanline 1 dot 0 (avoiding pre-render dot 338
    # odd-frame skip) with v=0, so BG row 5 appears on scanlines 41..48.
    emit_fill_palette_and_nt(a, bg_tiles_fn=bg_fn, sprite0=(40, 8, 0x00, 40))
    a.jsr("sync_vbl")
    # T_sync = (241, 2). Next frame (241, 2) -> (0, 0) = 7159 dots.
    # (0, 0) -> (41, 41) = 41*341 + 41 = 14022 dots.
    # Total = 21181 dots = 7060.33 cycles.
    # Start sweep 8 dots earlier: 21173 dots = 7057.67 cycles -> T_sync + 7058.
    a.ldx_imm(0x00)          # 2
    a.delay_y(2500 - 10, "p03_init")
    a.label("p03_loop")
    a.lda_imm(0x00)          # 2
    a.sta_abs(PPUADDR)       # 4
    a.sta_abs(PPUADDR)       # 4
    a.lda_imm(0x1E)          # 2
    a.sta_abs(PPUMASK)       # 4
    # Loop started at T_sync + 2500. Target read = T_sync + 7058.
    # Elapsed so far: 16. Delay = 7058 - 2500 - 16 - 4 = 4538 cycles.
    a.delay_y(4538, "p03_to_hit")
    a.lda_abs(PPUSTATUS)     # 4
    a.sta_abx(OUT_BASE)      # 5
    # Turn rendering OFF safely past scanline 41 (well before pre-render line).
    a.delay_y(500, "p03_after")
    a.lda_imm(0x00)          # 2
    a.sta_abs(PPUMASK)       # 4
    a.inx()                  # 2
    a.cpx_imm(24)            # 2
    a.beq("p03_done")        # 2 (not taken)
    # Total loop body so far: 16 + 4538 + 4 + 5 + 500 + 2 + 4 + 2 + 2 + 2 = 5075 cycles.
    # Need 29781 - 5075 - 3 (JMP) = 24703 cycles.
    a.delay_y(24703, "p03_step")
    a.jmp("p03_loop")        # 3

    a.label("p03_done")
    emit_done(a)
    emit_sync_vbl_sub(a)
    return a.build_nrom(reset_label="reset", chr_data=_make_probe_chr())


def _build_ppumask_probe(enable_mid_line):
    """Helper for Probe 4: mid-line $2001 enable or disable around sprite 0 pixel (120, 40)."""
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a)

    def bg_fn(asm):
        emit_fill_row(asm, 5, 0, 32, 1)

    # Rendering turns ON at scanline 1 dot 0 with v=0, so BG row 5 is on scanlines 41..48.
    emit_fill_palette_and_nt(a, bg_tiles_fn=bg_fn, sprite0=(40, 8, 0x00, 120))
    a.jsr("sync_vbl")
    # T_sync = (241, 2).
    # (241, 2) -> (41, 121) = 7159 + 41*341 + 121 = 21261 dots = 7087.00 cycles.
    # Start write sweep 14 dots before (41, 121): 21247 dots = 7082.33 cycles -> T_sync + 7082.
    a.ldx_imm(0x00)          # 2
    a.delay_y(2500 - 10, "p04_init")
    a.label("p04_loop")
    a.lda_imm(0x00)          # 2
    a.sta_abs(PPUADDR)       # 4
    a.sta_abs(PPUADDR)       # 4
    a.lda_imm(0x1E)          # 2
    a.sta_abs(PPUMASK)       # 4  (ON so scanline 40 evaluates sprite 0!)
    if enable_mid_line:
        # Turn rendering OFF briefly at scanline 41 dot ~20, then sweep turning it ON.
        # (241, 2) -> (41, 20) = 7159 + 41*341 + 20 = 21160 dots = 7053.33 cycles.
        a.delay_y(7053 - 2500 - 16 - 6, "p04_to_off")
        a.lda_imm(0x00)      # 2
        a.sta_abs(PPUMASK)   # 4  (OFF at T_sync + 7053)
        # Wait until T_sync + 7082 for the swept ON write: 29 - 6 = 23 cycles.
        a.delay_y(23, "p04_to_w")
        a.lda_imm(0x1E)      # 2
        a.sta_abs(PPUMASK)   # 4  (ON write completes at T_sync + 7082)
        elapsed_to_w = 7082 - 2500
    else:
        # Keep ON, sweep turning OFF around T_sync + 7082.
        a.delay_y(7082 - 2500 - 16 - 6, "p04_to_w")
        a.lda_imm(0x00)      # 2
        a.sta_abs(PPUMASK)   # 4  (OFF write completes at T_sync + 7082)
        elapsed_to_w = 7082 - 2500
    # Wait past scanline 40 dot 121 (say +60 cycles = +180 dots -> dot ~300), read $2002.
    a.delay_y(60, "p04_wait")
    a.lda_abs(PPUSTATUS)     # 4
    a.sta_abx(OUT_BASE)      # 5
    a.lda_imm(0x00)          # 2
    a.sta_abs(PPUMASK)       # 4
    a.inx()                  # 2
    a.cpx_imm(24)            # 2
    a.beq("p04_done")        # 2 (not taken)
    used = elapsed_to_w + 60 + 4 + 5 + 2 + 4 + 2 + 2 + 2
    a.delay_y(29781 - used - 3, "p04_step")
    a.jmp("p04_loop")        # 3

    a.label("p04_done")
    emit_done(a)
    emit_sync_vbl_sub(a)
    return a.build_nrom(reset_label="reset", chr_data=_make_probe_chr())


def build_p04_ppumask_on():
    """Probe 4a: mid-line $2001 write turning rendering ON near sprite 0 pixel (120, 40).

    Output:
      $0300..$0311 (18 bytes): $2002 read after scanline 40 pixel 120 (bit 6 = hit).
    """
    return _build_ppumask_probe(enable_mid_line=True)


def build_p04_ppumask_off():
    """Probe 4b: mid-line $2001 write turning rendering OFF near sprite 0 pixel (120, 40).

    Output:
      $0300..$0311 (18 bytes): $2002 read after scanline 40 pixel 120 (bit 6 = hit).
    """
    return _build_ppumask_probe(enable_mid_line=False)


def build_p05_nmi_enable_delay():
    """Probe 5: $2000 NMI enable/disable while VBL is set, and 1-instruction delay.

    Output:
      $0300: X value seen by NMI after `STA $2000 ($80); LDX #1; LDX #2; ...`
      $0301: NMI count for test 1
      $0302: NMI count for `$80 -> $00` immediately (0 gap)
      $0303: NMI count for `$80 -> NOP -> $00`
      $0304: NMI count for `$80 -> NOP -> NOP -> $00`
      $0305: NMI count for `$80 -> $00 -> $80 -> $00`
      $0310..$031D (14 bytes): NMI fired (0/1) when writing $2000=$80 near pre-render (261, 1).
      $0320..$032D (14 bytes): NMI fired (0/1) when writing $2000=$00 near VBL set (241, 1).
    """
    a = Asm(0xC000)
    a.label("nmi")
    a.stx_zp(0x00)   # 3 cycles
    a.inc_zp(0x01)   # 5 cycles
    a.rti()          # 6 cycles (total = 7 + 14 = 21 cycles)

    a.label("reset")
    emit_reset_preamble(a)

    # Helper macro: wait until VBL flag is reliably SET (well inside VBL) WITHOUT
    # clearing it with a $2002 read!
    # Sync once via $2002 (clears VBL), then delay 29,795 cycles (> 29,780.67)
    # so VBL is freshly set and still ~2,250 cycles from ending.
    def wait_mid_vbl(tag):
        a.bit_abs(PPUSTATUS)
        a.label(f"w_{tag}")
        a.bit_abs(PPUSTATUS)
        a.bpl(f"w_{tag}")
        a.delay_y(29795, f"d_{tag}")
        a.lda_imm(0x00)
        a.sta_zp(0x00)
        a.sta_zp(0x01)

    # Test 1: which LDX executes before NMI is taken?
    wait_mid_vbl("t1")
    a.ldx_imm(0x00)
    a.lda_imm(0x80)
    a.sta_abs(PPUCTRL)
    a.ldx_imm(0x01)
    a.ldx_imm(0x02)
    a.ldx_imm(0x03)
    a.ldx_imm(0x04)
    a.ldx_imm(0x05)
    a.lda_imm(0x00)
    a.sta_abs(PPUCTRL)
    a.lda_zp(0x00)
    a.sta_abs(OUT_BASE + 0)
    a.lda_zp(0x01)
    a.sta_abs(OUT_BASE + 1)

    # Test 2: $80 then $00 back-to-back (0 NOP gap)
    wait_mid_vbl("t2")
    a.ldx_imm(0x80)
    a.lda_imm(0x00)
    a.stx_abs(PPUCTRL)
    a.sta_abs(PPUCTRL)
    a.delay_small(10)
    a.lda_zp(0x01)
    a.sta_abs(OUT_BASE + 2)

    # Test 3: $80, NOP, $00
    wait_mid_vbl("t3")
    a.ldx_imm(0x80)
    a.lda_imm(0x00)
    a.stx_abs(PPUCTRL)
    a.nop()
    a.sta_abs(PPUCTRL)
    a.delay_small(10)
    a.lda_zp(0x01)
    a.sta_abs(OUT_BASE + 3)

    # Test 4: $80, NOP, NOP, $00
    wait_mid_vbl("t4")
    a.ldx_imm(0x80)
    a.lda_imm(0x00)
    a.stx_abs(PPUCTRL)
    a.nop()
    a.nop()
    a.sta_abs(PPUCTRL)
    a.delay_small(10)
    a.lda_zp(0x01)
    a.sta_abs(OUT_BASE + 4)

    # Test 5: $80, $00, $80, $00
    wait_mid_vbl("t5")
    a.ldx_imm(0x80)
    a.lda_imm(0x00)
    a.stx_abs(PPUCTRL)
    a.sta_abs(PPUCTRL)
    a.stx_abs(PPUCTRL)
    a.sta_abs(PPUCTRL)
    a.delay_small(10)
    a.lda_zp(0x01)
    a.sta_abs(OUT_BASE + 5)

    # Part B: sweep writing $2000 = $80 near pre-render (261, 1)
    a.jsr("sync_vbl")
    # T_sync = (241, 2). Next (261, 1) is 29780 + 2273 = 32053 cycles away (Wait:
    #   next VBL set is 29780.67 cycles away; wait until next VBL is active at
    #   +29790, then wait until pre-render (261, 1) - 8 dots = 32050 cycles!).
    a.ldx_imm(0x00)
    a.delay_y(29790 - 10, "p05b_init")
    a.label("p05b_loop")
    a.lda_imm(0x00)          # 2
    a.sta_zp(0x01)           # 3
    # Target write at 32050 - 29790 = 2260 cycles after p05b_loop start.
    a.delay_y(2260 - 11, "p05b_w")
    a.lda_imm(0x80)          # 2
    a.sta_abs(PPUCTRL)       # 4
    a.delay_small(24)        # 24
    # Equalize NMI (21 cycles)
    a.lda_zp(0x01)           # 3
    a.beq("p05b_no")         # 2 / 3
    a.nop()                  # 2
    a.jmp("p05b_eq")         # 3  (21+3+2+2+3 = 31)
    a.label("p05b_no")
    a.delay_small(25)        # 25 (3+3+25 = 31)
    a.label("p05b_eq")
    a.sta_abx(OUT_BASE + 0x10)  # 5
    a.lda_imm(0x00)          # 2
    a.sta_abs(PPUCTRL)       # 4
    a.inx()                  # 2
    a.cpx_imm(14)            # 2
    a.beq("p05b_done")       # 2 (not taken)
    used_b = 5 + 2249 + 6 + 24 + 31 + 5 + 6 + 2 + 2 + 2
    a.delay_y(29781 - used_b - 3, "p05b_step")
    a.jmp("p05b_loop")       # 3
    a.label("p05b_done")

    # Part C: sweep writing $2000 = $00 near VBL set (241, 1) while NMI enabled
    a.jsr("sync_vbl")
    # Start sweep at T_sync + 29780 - 2 = 29778 (~(241, 2) - 8 dots)
    a.ldx_imm(0x00)          # 2
    a.delay_y(29700 - 10, "p05c_init")
    a.label("p05c_loop")
    a.lda_imm(0x00)          # 2
    a.sta_zp(0x01)           # 3
    a.lda_imm(0x80)          # 2
    a.sta_abs(PPUCTRL)       # 4  (enable NMI 78 cycles before VBL window)
    a.delay_y(78 - 17, "p05c_w")
    a.lda_imm(0x00)          # 2
    a.sta_abs(PPUCTRL)       # 4  (disable NMI right at target dot)
    a.delay_small(24)        # 24
    a.lda_zp(0x01)           # 3
    a.beq("p05c_no")         # 2 / 3
    a.nop()                  # 2
    a.jmp("p05c_eq")         # 3
    a.label("p05c_no")
    a.delay_small(25)        # 25
    a.label("p05c_eq")
    a.sta_abx(OUT_BASE + 0x20)  # 5
    a.bit_abs(PPUSTATUS)     # 4 (clear VBL cleanly)
    a.inx()                  # 2
    a.cpx_imm(14)            # 2
    a.beq("p05c_done")       # 2 (not taken)
    used_c = 5 + 6 + 61 + 6 + 24 + 31 + 5 + 4 + 2 + 2 + 2
    a.delay_y(29781 - used_c - 3, "p05c_step")
    a.jmp("p05c_loop")       # 3
    a.label("p05c_done")

    emit_done(a)
    emit_sync_vbl_sub(a)
    return a.build_nrom(reset_label="reset", nmi_label="nmi", chr_data=_make_probe_chr())


def _emit_sync_vbl_odd_sub(a):
    """Adapted from blargg's ppu_vbl_nmi/source/common/sync_vbl.s `sync_vbl_odd`.

    On RTS, we are synchronized to VBL (rendering off) and the next frame will
    skip dot 340 on the pre-render line if rendering is enabled at dot 338.
    """
    a.label("render_frame")
    a.lda_imm(0x08)
    a.sta_abs(PPUMASK)
    a.delay_y(29781 - 24 + 1, "rf_d")
    a.lda_imm(0x00)
    a.sta_abs(PPUMASK)
    a.rts()

    a.label("sync_vbl_odd")
    a.pha()
    a.lda_imm(0x00)
    a.sta_abs(PPUMASK)
    a.jsr("sync_vbl")
    a.jsr("render_frame")
    a.delay_y(29781 - 18, "svo_d1")
    a.lda_abs(PPUSTATUS)
    a.bmi("svo_end")
    a.jmp("svo_done")
    a.label("svo_end")
    a.jsr("render_frame")
    a.label("svo_done")
    a.delay_y(29781 - 7, "svo_d2")
    a.bit_abs(PPUSTATUS)
    a.pla()
    a.rts()


def build_p06_odd_frame():
    """Probe 6: Odd-frame skipped dot (rendering off, on, and toggled near dot 338).

    For each case, runs one synchronized frame and reads $2002 bit 7 at the
    earliest expected dot where a SHORT (89341-dot) frame sets VBL (so bit 7=1
    means the frame was short; bit 7=0 means normal 89342-dot frame).

    Output:
      $0300: rendering OFF (odd frame) -> $2002 & $80 at normal-minus-1 dot
      $0301: rendering ON  (odd frame) -> $2002 & $80 at normal-minus-1 dot
      $0302: rendering ON  (even frame) -> $2002 & $80 at normal-minus-1 dot
      $0303: rendering ON  (odd frame, read 1 dot later = normal dot)
      $0304: rendering OFF (odd frame, read 1 dot later = normal dot)
      $0305: rendering ON  (even frame, read 1 dot later = normal dot)
      $0310..$0319 (10 bytes): turn ON ($2001=$08) near pre-render dot 338 (odd frame)
      $0320..$0329 (10 bytes): turn OFF ($2001=$00) near pre-render dot 338 (odd frame)
    """
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a)

    # First check: using sync_vbl_odd, measure frame length directly with a
    # tight polling loop for 3 consecutive frames after sync_vbl_odd!
    # Wait: after sync_vbl_odd, we know exact phase relative to VBL:
    # From `bit $2002` at the end of `sync_vbl_odd`, we are at `T_sync + 2` frames?
    # Better: just call `sync_vbl_odd` and then wait 29780 cycles (= 1 frame - 2 dots):
    #   WAIT! In `sync_vbl_odd`:
    #   Let's check whether the frame AFTER `sync_vbl_odd` returns is odd!
    #   On `sync_vbl_odd` RTS:
    #     normal frame VBL arrives at `29781` cycles after `sync_vbl_odd`?
    #     No: exact `29780` + check inside `render_frame` + `svo_d2`!
    #   So to be 100% immune to any constant offset, measure using a 2-step
    #   reference: first record `$2002 & $80` at each of 5 offsets (delta = 1 cycle?
    #   No, 1 dot!) using a clean `sync_vbl_odd` -> wait `29780` -> read `$2002`!
    #   Let's just use `sync_vbl_odd` and check BOTH `frame_len_cycles` AND dot offset!
    #
    # Actually, let's check our helper carefully!
    # After `sync_vbl_odd` returns:
    #   It called `sync_vbl` (phase = T_sync), then 2 or 3 frames totaling
    #   `89341` or `178683` dots (Wait: 1 odd + 1 even = 2*89342 - 1 dots,
    #   so after `sync_vbl_odd` the odd_frame flag is toggled so NEXT frame is ODD,
    #   AND the phase is T_sync + 0..1 dots!).
    #   We'll test it in Mesen & ratnes and see directly!
    def measure_case(out_addr, on_full, extra_even_frame, delay_cycles, uid):
        a.jsr("sync_vbl_odd")
        if extra_even_frame:
            # Run one full odd frame with rendering ON to advance to the even frame.
            a.lda_imm(0x08)
            a.sta_abs(PPUMASK)
            a.delay_y(29780 - 12, f"{uid}_adv")
            a.lda_imm(0x00)
            a.sta_abs(PPUMASK)
            a.bit_abs(PPUSTATUS)
        if on_full:
            a.lda_imm(0x08)
            a.sta_abs(PPUMASK)
        a.delay_y(delay_cycles, f"{uid}_d")
        a.lda_abs(PPUSTATUS)
        a.and_imm(0x80)
        a.sta_abs(out_addr)
        a.lda_imm(0x00)
        a.sta_abs(PPUMASK)

    # First, measure exact cycle where VBL appears for OFF (odd), ON (odd), ON (even).
    # Delay around 29780 cycles: record $0300..$0305.
    measure_case(OUT_BASE + 0, False, False, 29770, "c0")
    measure_case(OUT_BASE + 1, True, False, 29770, "c1")
    measure_case(OUT_BASE + 2, True, True, 29770, "c2")
    # Also scan 1 CPU cycle at a time for OFF (odd) and ON (odd) starting at 29760
    # Wait: even better! Use a loop that calls sync_vbl_odd ONCE, then uses
    # a 1-dot-shift loop? No, just record the exact cycle count of VBL using
    # a tight frame-length counter!
    # Wait: after sync_vbl (NOT odd), if we enable rendering for 4 consecutive
    # frames and record `cycles` between consecutive VBLs using a 4-cycle BIT loop?
    # Even simpler: 4 cycles is 12 dots, too coarse to see 1 dot!
    # Instead, after `sync_vbl_odd`, run 10 steps where step `i` shifts the
    # `STA $2001` write by **1 CPU cycle** around pre-render dot 338 (and checks
    # if VBL arrived 1 dot early by running a second check frame — OR running
    # 10 consecutive odd frames so 10 * 1 dot = 10 dots = 3.33 CPU cycles!!).
    #
    # WHOA!! Running N frames accumulates the 1-dot skip into whole CPU cycles!
    # With N = 12 frames (6 odd + 6 even):
    #   - rendering OFF: 12 * 89342 = 1,072,104 dots = 357,368.00 CPU cycles
    #   - rendering ON:   6 * 89341 + 6 * 89342 = 1,072,098 dots = 357,366.00 CPU cycles (EXACTLY 2 CPU cycles shorter!)
    # That requires ZERO fragile alignment assumptions and works in ANY emulator!
    #
    # Let's store:
    #   $0300..$0305: CPU-cycle loop count until VBL after 12 frames (OFF vs ON)
    #   $0310..$0319: 10-step sweep turning ON near pre-render dot 338 (repeated 6x odd frames -> 6 dots = 2 cycles!)
    #   $0320..$0329: 10-step sweep turning OFF near pre-render dot 338 (repeated 6x odd frames -> 6 dots = 2 cycles!)

    # Clear $0300..$0305 first (we'll overwrite cleanly).
    # Actually let's measure using `sync_vbl` (1-dot precision!) + 3 pairs of (ON,OFF)
    # Wait: if we just count `6` odd frames (3 dots? No, 12 frames = 6 odd = 6 dots = 2 cycles!).
    # Better: use `sync_vbl` ONCE before each case, then wait `357360` cycles and read
    # `$2002` at 12 consecutive offsets of 1 CPU cycle? NO, wait 357364 cycles and read
    # `$2002` at offset +0, +1, +2, +3, +4, +5, +6, +7!
    # Even simpler: `sync_vbl` -> run 12 frames -> measure 1-cycle-resolution VBL time!
    # To get 1-CPU-cycle resolution: read `$2002` with `delay(base + i)` where `i` = 0..7!
    # (Or do a `base + 0..1`? A single `STA` / `LDA $2002` sequence is 4 cycles, so just
    # measure `i = 0..7` cycles by starting `sync_vbl` once per case and running 12 frames!)
    a.label("p06_main")
    # Reset output bytes
    a.ldx_imm(0)
    a.lda_imm(0)
    a.label("p06_clr")
    a.sta_abx(OUT_BASE)
    a.inx()
    a.cpx_imm(0x30)
    a.bne("p06_clr")

    # Helper: count how many `BIT $2002` iterations (4? No, 1-cycle sweep via 8 trials)
    # Actually, let's test the SINGLE-FRAME odd/even length using 1-dot shift!
    # After `sync_vbl` (which leaves `T_sync = (241, 2)`):
    #   Run 6 frames with rendering OFF, wait `178684` cycles = 6 * 29780.667 cycles!
    #   Since `6 * 29780.667 = 178684.000` EXACTLY:
    #     - With rendering OFF (6 normal frames): next VBL is at `T_sync + 178684`!
    #     - With rendering ON  (3 odd + 3 even = -3 dots = -1 CPU cycle!): next VBL is at `T_sync + 178683`!
    # WHOA! 6 frames is EXACTLY an integer number of CPU cycles (`178684` OFF, `178683` ON)!
    # Let's check for 12 frames (12 = 6 odd + 6 even):
    #   - OFF: `357,368` cycles (exact!)
    #   - ON:  `357,366` cycles (exact, -2 CPU cycles!)
    # Even better: 6 frames gives `-1` cycle, 12 frames gives `-2` cycles, and we can
    # sweep reading `$2002` at `357364 + k` cycles for `k = 0..7` (8 steps, 1 CPU cycle each!)
    # Wait: even just running ONE frame with `sync_vbl` and reading `$2002` at `6` dots
    # takes way fewer frames. Actually 12 frames in an emulator is only 0.2s!
    # Doing `12` frames with `rendering OFF` and `12` frames with `rendering ON` gives
    # an UNAMBIGUOUS 2-cycle difference in `$0300..$0307` (OFF) and `$0308..$030F` (ON)!
    #
    # And for the pre-render dot 338 ON/OFF sweep:
    # Using `sync_vbl_odd`, the pre-render line of frame 0 ends at `29780.67 - 2273 = 27507.67`
    # cycles after `(241, 2)`! Wait: `(241, 2)` to `(261, 338)` is `20 * 341 + 336 = 7156` dots
    # = `2385.33` cycles!
    # WAIT: Look at that! `(241, 2)` to `(261, 338)` is ONLY **`2385` CPU cycles**!
    # You don't even have to wait a whole frame! After `sync_vbl`, wait `2385` cycles (or
    # `2385 + 29781` cycles for the next frame!), toggle `$2001` around dot 338, and then
    # measure the frame length over 6 frames (just that 1 test frame + 5 normal OFF frames?
    # Wait: 1 short frame shifts VBL by `-1` dot! To turn `-1` dot into `-1` CPU cycle,
    # repeat the exact same write on 3 consecutive odd frames!).
    #
    # Even simpler: use 1-dot shift via `sync_vbl`!
    # Look: if you wait `29780` cycles after `sync_vbl` (`T_sync = (241, 2)`):
    #   - Normal frame: `T_sync + 29781` = `(241, 3)` -> `$2002` is `$80`!
    #   - Normal frame: `T_sync + 29780` = `(241, 0)` -> `$2002` is `$00`!
    #   - Short frame:  `T_sync + 29780` = `(241, 1)` -> `$2002` is `$00` (suppresses!)
    #   Wait: if you add +1 dot (by running 1 more frame before the test, OR just reading
    #   at `29780` cycles after `T_sync + 1 dot`):
    #     - Normal frame reads `(241, 1)` -> `$2002` is `$00` (suppressed)!
    #     - Short frame reads  `(241, 2)` -> `$2002` is `$80`!
    #   WHOA! Reading at `(241, 1)` relative to a normal frame IMMEDIATELY distinguishes
    #   a normal frame (`$00`) from a 1-dot-shorter frame (`$80`) in ONE single read!
    #
    # Let's check that math with 100% precision:
    # Suppose `sync_vbl` ends at `T_sync = (241, 2)`.
    # Frame 0 (rendering OFF): wait `29781` cycles -> lands at `(241, 3)`.
    # Wait `29781` cycles + `29780` cycles = `59561` cycles -> `178683` dots:
    #   - From `(241, 2)`:
    #     - If 2 normal frames (`178684` dots): lands at `(241, 1)` -> `$2002` = `$00`!
    #     - If 1 short + 1 normal (`178683` dots): lands at `(241, 2)` -> `$2002` = `$80`!
    # THAT'S EXACTLY WHAT `sync_vbl_odd` DOES IN BLARGG'S `sync_vbl.s`!
    # Look back at `sync_vbl.s` lines 65-67:
    #   ```
    #   delay 29781-17-1
    #   lda PPUSTATUS
    #   bmi :+
    #   ```
    # In `p06_odd_frame`:
    #   1. Record 6-frame (exact integer cycles) sweep for rendering OFF (`$0300..$0307`, 1 CPU cycle/step)
    #   2. Record 6-frame (exact integer cycles) sweep for rendering ON (`$0308..$030F`, 1 CPU cycle/step)
    #      Wait: 6 frames ON is 3 odd + 3 even = -3 dots = -1 CPU cycle!
    #      12 frames ON is 6 odd + 6 even = -6 dots = -2 CPU cycles!
    #      Let's use **12 frames** for OFF vs ON so the difference is a huge, unmistakable 2 CPU cycles!
    #   3. For the dot-338 ON sweep (`$0310..$031B`, 12 steps, 1 PPU dot/step):
    #      Start each step with `sync_vbl_odd`, turn rendering ON at dot `338 - 6 + i`,
    #      turn rendering OFF right after `(0, 10)`, wait to next frame + 1 dot (`29781 + 29780` total!),
    #      and read `$2002`! (Wait: remember to keep `T_sync` shifted by `-1` dot so normal=`$00`, short=`$80`!)
    #      We verify this directly against Mesen and ratnes!
    #   4. Same for dot-338 OFF sweep (`$0320..$032B`, 12 steps, 1 PPU dot/step).

    # Part 1: 12 frames OFF, read $2002 at T_sync + 357364 + i (i = 0..7)
    # T_sync -> RTS (8) + TXA (2) + PHA (3) + JSR/var_dly/RTS (40+A) + PLA (4) + TAX (2) + LDA $2002 (4) = 63 + A.
    # 357364 - 63 = 357301 => VBL (at 357368) lands at i = 4!
    a.ldx_imm(0)
    a.label("p06_off_loop")
    a.jsr("sync_vbl")
    a.txa()
    a.pha()                  # preserve X across delay_xy!
    a.jsr("p06_var_dly")     # delays 28 + A cycles (plus JSR/RTS 12 = 40 + A)
    a.delay_xy(357301, "p06_off_d")
    a.pla()
    a.tax()
    a.lda_abs(PPUSTATUS)
    a.and_imm(0x80)
    a.sta_abx(OUT_BASE)
    a.inx()
    a.cpx_imm(8)
    a.bne("p06_off_loop")

    # Part 2: 12 frames ON, read $2002 at T_sync + 357364 + i (i = 0..7)
    # Extra LDA #$08; STA $2001 = 6 cycles => 357301 - 6 = 357295!
    # VBL (at 357366, -2 cycles from 6 odd-frame skips!) lands at i = 2!
    a.ldx_imm(0)
    a.label("p06_on_loop")
    a.jsr("sync_vbl")
    a.lda_imm(0x08)
    a.sta_abs(PPUMASK)
    a.txa()
    a.pha()                  # preserve X across delay_xy!
    a.jsr("p06_var_dly")
    a.delay_xy(357295, "p06_on_d")
    a.pla()
    a.tax()
    a.lda_abs(PPUSTATUS)
    a.and_imm(0x80)
    a.sta_abx(OUT_BASE + 8)
    a.lda_imm(0x00)
    a.sta_abs(PPUMASK)
    a.inx()
    a.cpx_imm(8)
    a.bne("p06_on_loop")

    # Part 3: sweep turning rendering ON near pre-render dot 338 of an odd frame.
    # We shift by 1 dot per step using `i` extra OFF frames before testing!
    # Wait: 1 extra frame (rendering off) adds +29781 cycles? No, wait 29781*i shifts phase by +i dots!
    # Let's emit a tiny sub `delay_i_dots` (loops A times, each iteration = 29781 cycles!).
    # Wait: if we call `sync_vbl_odd`, then call `delay_i_dots` with an EVEN number of frames,
    # oddness is preserved! Each iteration of 2 frames = +2 dots!
    # Even simpler: emit `unrolled` 12 steps (it's only ~150 bytes!) so we can delay by
    # exact `1-dot` increments!
    for i in range(12):
        # For each step i = 0..11, we want to toggle $2001 at dot 338 - 6 + i
        # of an odd frame, and read $2002 at the next VBL at `(241, 1)` (relative
        # to normal frame) so short frame returns $80 and normal returns $00.
        # Note: after `sync_vbl_odd`, the frame we are IN is odd! Wait: we'll double
        # check against Mesen and ratnes immediately.
        # Distance from T_sync (241, 2) to (261, 338) = 20*341 + 336 = 7156 dots = 2385.33 cycles.
        # Use 29781 * i delay? NO: waiting 1 frame toggles oddness! Wait 29781 * (2*k) toggles? No, preserves oddness!
        # To get exact 1-dot steps while staying odd:
        #   - If i is even (0, 2, 4, 6, 8, 10): wait `i` frames * 29781 cycles (0, 2, 4...) -> +i dots, STILL odd!
        #   - If i is odd (1, 3, 5, 7, 9, 11): wait `i + 1` frames? No, wait `i` frames after `sync_vbl_even`?
        #   Wait: `sync_vbl_odd` leaves next frame odd.
        #   After `i` cycles of rendering-OFF frames (1 frame = 29780.67 cycles):
        #     Wait `i` CPU cycles shifts by `+3` dots; wait `i` frames of `29781` cycles shifts by `+i` dots!
        #   And remember: `29781 * 2` = `2` frames + `2` dots (preserves oddness!).
        #   So just shift by `+3` dots with `+1` CPU cycle, and `+2` dots with `2` frames of `29781`!
        #   Every integer `d` can be written as `d = 3*c + 2*f` with `c >= 0` and `f in {0, 1, 2}`!!
        #     d=0: c=0, f=0    d=1: c=-1, f=2   d=2: c=0, f=1    d=3: c=1, f=0
        #     d=4: c=0, f=2    d=5: c=1, f=1    d=6: c=2, f=0    d=7: c=1, f=2
        #     d=8: c=2, f=1    d=9: c=3, f=0   d=10: c=2, f=2   d=11: c=3, f=1
        #   OH THAT'S SO CLEAN! Every single step keeps exact oddness AND shifts by +1 dot!
        # Offset `d = i - 5` relative to 2385: let's shift by `d2 = i` starting from `2385 - 2 = 2383` (i.e. -6 dots)!
        f_pairs = (i * 2) % 3  # 2*f_pairs == i (mod 3)
        c_off = (i - 2 * f_pairs) // 3
        a.jsr("sync_vbl_odd")
        for p in range(f_pairs):
            a.jsr("dly_2_frames")
        a.delay_y(2382 + c_off - 12, f"p06_on_w_{i}")
        a.lda_imm(0x08)
        a.sta_abs(PPUMASK)
        a.delay_small(20)
        a.lda_imm(0x00)
        a.sta_abs(PPUMASK)
        a.delay_y(27378 - c_off - 4 - 9, f"p06_on_r_{i}")
        for p in range(2 - f_pairs):
            a.jsr("dly_2_frames")
        a.lda_abs(PPUSTATUS)
        a.and_imm(0x80)
        a.sta_abs(OUT_BASE + 0x10 + i)

    for i in range(12):
        f_pairs = (i * 2) % 3
        c_off = (i - 2 * f_pairs) // 3
        a.jsr("sync_vbl_odd")
        for p in range(f_pairs):
            a.jsr("dly_2_frames")
        a.delay_y(2382 + c_off - 60, f"p06_off_pre_{i}")
        a.lda_imm(0x08)
        a.sta_abs(PPUMASK)
        a.delay_y(60 - 18, f"p06_off_w_{i}")
        a.lda_imm(0x00)
        a.sta_abs(PPUMASK)
        a.delay_y(27404 - c_off - 4 - 9, f"p06_off_r_{i}")
        for p in range(2 - f_pairs):
            a.jsr("dly_2_frames")
        a.lda_abs(PPUSTATUS)
        a.and_imm(0x80)
        a.sta_abs(OUT_BASE + 0x20 + i)

    emit_done(a)

    # Exact 2 * 29781 = 59,562 CPU cycles (including JSR 6 + RTS 6), preserves X!
    a.label("dly_2_frames")
    a.delay_xy(59562 - 12, "d2f")
    a.rts()

    # Variable delay: delays (base + A) CPU cycles for A in 0..7.
    # Unrolled jump/branch ladder, clobbers A, flags.
    a.label("p06_var_dly")
    a.cmp_imm(0)
    a.beq("vd_0")
    a.cmp_imm(1)
    a.beq("vd_1")
    a.cmp_imm(2)
    a.beq("vd_2")
    a.cmp_imm(3)
    a.beq("vd_3")
    a.cmp_imm(4)
    a.beq("vd_4")
    a.cmp_imm(5)
    a.beq("vd_5")
    a.cmp_imm(6)
    a.beq("vd_6")
    # A == 7: 7*(2+2)=28 cycles so far -> 28 + 7 = 35
    a.delay_small(7)
    a.rts()
    # Target total from entry to RTS (excluding JSR/RTS) = 28 + A cycles:
    # A=0: CMP(2)+BEQ(3)=5 -> need 23
    a.label("vd_0"); a.delay_small(23); a.rts()
    # A=1: 4+5=9 -> need 20
    a.label("vd_1"); a.delay_small(20); a.rts()
    # A=2: 8+5=13 -> need 17
    a.label("vd_2"); a.delay_small(17); a.rts()
    # A=3: 12+5=17 -> need 14
    a.label("vd_3"); a.delay_small(14); a.rts()
    # A=4: 16+5=21 -> need 11
    a.label("vd_4"); a.delay_small(11); a.rts()
    # A=5: 20+5=25 -> need 8
    a.label("vd_5"); a.delay_small(8); a.rts()
    # A=6: 24+5=29 -> need 5
    a.label("vd_6"); a.delay_small(5); a.rts()

    emit_sync_vbl_sub(a)
    _emit_sync_vbl_odd_sub(a)
    return a.build_nrom(reset_label="reset", chr_data=_make_probe_chr())


def _build_scroll_write_probe(start_fx, target_fx, out_offset=0):
    """Helper for Probe 9: sweeps 1st $2005 write across scanline 40 dot 64."""
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a)

    def bg_fn(asm):
        # Row 5: cols 0..7 transparent (tile 0), cols 8..31 solid opaque (tile 1).
        emit_fill_row(asm, 5, 8, 24, 1)

    # Sprite 0: single pixel at (x=63, y=41) (rendering starts scanline 1 with v=0).
    # With fine_x=0: pixel 63 is transparent -> NO HIT.
    # With fine_x=1: BG shifts left by 1 pixel -> pixel 63 shows tile 8 pixel 0 (opaque) -> HIT!
    emit_fill_palette_and_nt(a, bg_tiles_fn=bg_fn, sprite0=(40, 8, 0x00, 63))
    a.jsr("sync_vbl")
    # T_sync = (241, 2).
    # (241, 2) -> (41, 64) = 7159 + 41*341 + 64 = 21204 dots = 7068.00 cycles.
    # Start sweep 10 dots earlier: 21194 dots = 7064.67 cycles -> T_sync + 7065.
    a.ldx_imm(0x00)
    a.delay_y(2500 - 10, "p09_init")
    a.label("p09_loop")
    a.bit_abs(PPUSTATUS)     # 4 (clear w latch)
    a.lda_imm(0x00)          # 2
    a.sta_abs(PPUADDR)       # 4
    a.sta_abs(PPUADDR)       # 4
    a.lda_imm(start_fx)      # 2
    a.sta_abs(PPUSCROLL)     # 4
    a.lda_imm(0x00)          # 2
    a.sta_abs(PPUSCROLL)     # 4 (w back to 0)
    a.lda_imm(0x1E)          # 2
    a.sta_abs(PPUMASK)       # 4
    # Elapsed in loop = 32 cycles.
    # Target write completes at T_sync + 7065.
    a.delay_y(7065 - 2500 - 32 - 6, "p09_to_w")
    a.lda_imm(target_fx)     # 2
    a.sta_abs(PPUSCROLL)     # 4 (1st write changes fine_x immediately!)
    a.delay_y(60, "p09_wait")
    a.lda_abs(PPUSTATUS)     # 4
    a.and_imm(0x40)          # 2
    a.sta_abx(OUT_BASE + out_offset)  # 5
    a.lda_imm(0x00)          # 2
    a.sta_abs(PPUMASK)       # 4
    a.inx()                  # 2
    a.cpx_imm(20)            # 2
    a.beq("p09_done")        # 2 (not taken)
    used = 32 + (7065 - 2500 - 38) + 6 + 60 + 4 + 2 + 5 + 2 + 4 + 2 + 2 + 2
    a.delay_y(29781 - used - 3, "p09_step")
    a.jmp("p09_loop")        # 3

    a.label("p09_done")
    emit_done(a)
    emit_sync_vbl_sub(a)
    return a.build_nrom(reset_label="reset", chr_data=_make_probe_chr())


def build_p09_scroll_write_at():
    """Probe 9: When a $2005 (fine_x) write takes effect relative to PPU dot (and sprite 0 hit).

    Sprite 0 is a single pixel at (x=63, y=40). BG row 5 is transparent at x=0..63
    and opaque at x=64..255. Writing $2005 = $01 shifts BG left by 1 pixel so
    sprite 0 hits if and only if the write takes effect before pixel 63 renders.

    Output:
      $0300..$0313 (20 bytes): $2002 & $40 for fine_x 0->1 across 20 dots (1 dot/step).
    """
    return _build_scroll_write_probe(start_fx=0, target_fx=1, out_offset=0)


def build_p09b_scroll_write_off():
    """Probe 9b: Companion sweep for $2005 fine_x 1->0 across scanline 40 dot 64.

    Output:
      $0300..$0313 (20 bytes): $2002 & $40 for fine_x 1->0 across 20 dots (1 dot/step).
    """
    return _build_scroll_write_probe(start_fx=1, target_fx=0, out_offset=0)


def build_p14_v_copy_delay():
    """Probe 14: Second $2006 write t->v copy delay during rendering (tests/test_clock_edges.py pins it).

    BG row 5 ($20A0) is all transparent; BG row 7 ($20E0) is all solid opaque.
    Sprite 0 is a single opaque row (tile 7) at x=120..127, scanline 40.
    The 1st $2006 write ($20) is done early; the 2nd $2006 write ($E0) is swept
    1 PPU dot at a time across dots 92..115 of scanline 40 (covering the tile 15
    fetch window).

    Output:
      $0300..$0317 (24 bytes): $2002 & $40 read after scanline 40 (bit 6 = hit).
    """
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a)

    def bg_fn(asm):
        emit_fill_row(asm, 7, 0, 32, 1)

    emit_fill_palette_and_nt(a, bg_tiles_fn=bg_fn, sprite0=(40, 7, 0x00, 120))
    a.jsr("sync_vbl")
    # T_sync = (241, 2).
    # (241, 2) -> (41, 92) = 7159 + 41*341 + 92 = 21232 dots = 7077.33 cycles.
    a.ldx_imm(0x00)
    a.delay_y(2500 - 10, "p14_init")
    a.label("p14_loop")
    a.bit_abs(PPUSTATUS)     # 4
    a.lda_imm(0x00)          # 2
    a.sta_abs(PPUADDR)       # 4
    a.sta_abs(PPUADDR)       # 4  (v = 0, w = 0)
    a.lda_imm(0x1E)          # 2
    a.sta_abs(PPUMASK)       # 4
    # Pre-load 1st $2006 write ($20) well before the sweep point (sets t high, w=1).
    a.lda_imm(0x20)          # 2
    a.sta_abs(PPUADDR)       # 4
    # Elapsed = 26 cycles. Target 2nd $2006 write completes at T_sync + 7077.
    a.delay_y(7077 - 2500 - 26 - 6, "p14_to_w")
    a.lda_imm(0xE0)          # 2
    a.sta_abs(PPUADDR)       # 4  (2nd write: schedules t->v copy!)
    a.delay_y(80, "p14_wait")
    a.lda_abs(PPUSTATUS)     # 4
    a.and_imm(0x40)          # 2
    a.sta_abx(OUT_BASE)      # 5
    a.lda_imm(0x00)          # 2
    a.sta_abs(PPUMASK)       # 4
    a.inx()                  # 2
    a.cpx_imm(24)            # 2
    a.beq("p14_done")        # 2 (not taken)
    used = 26 + (7077 - 2500 - 32) + 6 + 80 + 4 + 2 + 5 + 2 + 4 + 2 + 2 + 2
    a.delay_y(29781 - used - 3, "p14_step")
    a.jmp("p14_loop")        # 3

    a.label("p14_done")
    emit_done(a)
    emit_sync_vbl_sub(a)
    return a.build_nrom(reset_label="reset", chr_data=_make_probe_chr())


def build_p16_smb_sprite0_poll():
    """Probe 16: SMB-style sprite 0 split polling loop and alignment sensitivity.

    Sprite 0 is a single opaque pixel at (x=24, y=31) over solid opaque BG row 4
    (enabled from scanline 1 dot 0 with v=0, so row 4 renders on scanlines 33..40;
    use row 3 -> scanlines 25..32, overlapping y=31!).
    Tests:
      $0300..$0306 (7 bytes): `BIT $2002; BVC` loop iteration count starting at
        7 consecutive 1-cycle offsets (0..6) from a fixed post-VBL anchor.
      $0310..$0316 (7 bytes): `BIT $2002; BVS` wait-for-clear iteration count on
        pre-render dot 1 for the same 7 starting phases.
      $0320..$0323 (4 bytes): alignment-sensitive `$2002 & $40` reads at 4
        consecutive 1-cycle offsets after a fixed reset delay (NO sync_vbl).
    """
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a, skip_warmup=True)

    def bg_fn(asm):
        # Row 3 ($2060) renders on scanlines 25..32 when rendering turns on at scanline 1 with v=0.
        emit_fill_row(asm, 3, 0, 32, 1)

    emit_fill_palette_and_nt(a, bg_tiles_fn=bg_fn, sprite0=(30, 8, 0x00, 24))

    # Part D FIRST (no sync_vbl): raw reset-relative alignment probe!
    # Wait one VBL with BIT $2002; BPL, then test 4 consecutive 1-cycle offsets.
    for i in range(4):
        a.bit_abs(PPUSTATUS)
        a.label(f"p16d_vb_{i}")
        a.bit_abs(PPUSTATUS)
        a.bpl(f"p16d_vb_{i}")
        a.delay_y(2500, f"p16d_on_{i}")
        a.lda_imm(0x00)
        a.sta_abs(PPUADDR)
        a.sta_abs(PPUADDR)
        a.lda_imm(0x1E)
        a.sta_abs(PPUMASK)
        # (241,2)->(31,25) = 5918.33 cycles; elapsed ~2516 -> wait 3392 + i cycles
        # (shift earlier so the transition lands inside i = 0..3).
        a.delay_y(3392 + i, f"p16d_w_{i}")
        a.lda_abs(PPUSTATUS)
        a.and_imm(0x40)
        a.sta_abs(OUT_BASE + 0x20 + i)
        a.lda_imm(0x00)
        a.sta_abs(PPUMASK)

    # Parts A & B: call sync_vbl ONCE, then step with EXACT 3-frame strides
    # (3 * 89,342 dots = 89,342 CPU cycles EXACTLY = 0.00 dots drift!).
    # Both poll loops are 9 cycles/iter and padded to exactly 111 cycles total,
    # using a single page-aligned subroutine so no branch can ever cross a page.
    a.jsr("sync_vbl")
    a.delay_y(2500 - 8, "p16a_init")  # RTS of sync_vbl already elapsed 8 cycles
    for phase in range(9):
        a.lda_imm(0x00)
        a.sta_abs(PPUADDR)
        a.sta_abs(PPUADDR)
        a.lda_imm(0x1E)
        a.sta_abs(PPUMASK)
        a.delay_y(5918 - 45 - 2500 - 16 + phase - 8, f"p16a_w_{phase}")
        a.ldx_imm(phase)
        a.jsr("p16a_poll_sub")
        a.lda_imm(0x00)
        a.sta_abs(PPUMASK)
        # Elapsed from T_0: 16 + (3349+phase) + 2 + 127 + 6 = 3500 + phase.
        a.delay_xy(89342 - 3500 - phase, f"p16a_nxt_{phase}")

    for phase in range(7):
        a.lda_imm(0x00)
        a.sta_abs(PPUADDR)
        a.sta_abs(PPUADDR)
        a.lda_imm(0x1E)
        a.sta_abs(PPUMASK)
        a.delay_y(6000, f"p16b_vis_{phase}")
        a.lda_imm(0x00)
        a.sta_abs(PPUMASK)
        a.delay_xy(29509 - 6022 + phase - 8, f"p16b_w_{phase}")
        a.ldx_imm(phase)
        a.jsr("p16b_poll_sub")
        if phase < 6:
            a.delay_xy(89342 - (29509 + phase - 8 + 2 + 127), f"p16b_nxt_{phase}")

    emit_done(a)

    # Page-aligned poll subroutines: input X = output index.
    # Clobbers A, X, Y. Takes EXACTLY 111 cycles from entry to before RTS.
    a.align(64)
    a.label("p16a_poll_sub")
    a.ldy_imm(0x00)                  # 2
    a.label("p16a_s_loop")
    a.iny()                          # 2
    a.bit_abs(PPUSTATUS)             # 4
    a.bvc("p16a_s_loop", same_page=True)  # 3 / 2  -> 9*Y - 1
    a.tya()                          # 2
    a.sta_abx(OUT_BASE)              # 5
    a.label("p16a_s_pad")
    a.nop()                          # 2
    a.iny()                          # 2
    a.cpy_imm(12)                    # 2
    a.bcc("p16a_s_pad", same_page=True)   # 3 / 2  -> 9*(12-Y) - 1
    a.rts()                          # 6  (total inside sub: 2 + 9*12 + 2 + 5 - 2 = 115 -> 111 + 4!)

    a.label("p16b_poll_sub")
    a.ldy_imm(0x00)
    a.label("p16b_s_loop")
    a.iny()
    a.bit_abs(PPUSTATUS)
    a.bvs("p16b_s_loop", same_page=True)
    a.tya()
    a.sta_abx(OUT_BASE + 0x10)
    a.label("p16b_s_pad")
    a.nop()
    a.iny()
    a.cpy_imm(12)
    a.bcc("p16b_s_pad", same_page=True)
    a.rts()

    emit_sync_vbl_sub(a)
    return a.build_nrom(reset_label="reset", chr_data=_make_probe_chr())


def build_p17_mid_2000_nt():
    """Probe 17: Mid-rendering $2000 nametable select write near horizontal copy (dot 257).

    Uses vertical mirroring (flags6=1): NT0 ($2000) is transparent, NT1 ($2400)
    has solid opaque tile 1 on row 5 ($24A0). Sprite 0 is a single pixel at
    (x=16, y=41). Sweeps `STA $2000 = $01` one PPU dot at a time across 20 dots
    centered on scanline 40 dot 257 (where horizontal bits copy t -> v), then
    reads `$2002 & $40` on scanline 41 after x=16.

    Output:
      $0300..$0313 (20 bytes): $2002 & $40 (40 = NT1 took effect on line 41; 00 = NT0).
    """
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a)

    def bg_fn(asm):
        # Clear NT1 ($2400) then fill row 5 ($24A0) with solid tile 1.
        asm.lda_imm(0x24)
        asm.sta_abs(PPUADDR)
        asm.lda_imm(0x00)
        asm.sta_abs(PPUADDR)
        asm.ldx_imm(0x04)
        asm.ldy_imm(0x00)
        asm.label("__clr_nt1")
        asm.sta_abs(PPUDATA)
        asm.iny()
        asm.bne("__clr_nt1")
        asm.dex()
        asm.bne("__clr_nt1")
        addr = 0x2400 + 5 * 32
        asm.lda_imm((addr >> 8) & 0xFF)
        asm.sta_abs(PPUADDR)
        asm.lda_imm(addr & 0xFF)
        asm.sta_abs(PPUADDR)
        asm.lda_imm(1)
        for _ in range(32):
            asm.sta_abs(PPUDATA)

    emit_fill_palette_and_nt(a, bg_tiles_fn=bg_fn, sprite0=(40, 8, 0x00, 16))
    a.jsr("sync_vbl")
    # T_sync = (241, 2).
    # (241, 2) -> (40, 257) = 7159 + 40*341 + 257 = 21056 dots = 7018.67 cycles.
    # Start sweep 19 dots earlier (7012 cycles) so the dot-257 transition is centered.
    a.ldx_imm(0x00)
    a.delay_y(2500 - 10, "p17_init")
    a.label("p17_loop")
    a.lda_imm(0x00)
    a.sta_abs(PPUCTRL)       # NT0
    a.sta_abs(PPUADDR)
    a.sta_abs(PPUADDR)
    a.lda_imm(0x1E)
    a.sta_abs(PPUMASK)
    # Elapsed = 18 cycles. Target STA $2000 completes at T_sync + 7012.
    a.delay_y(7012 - 2500 - 18 - 6, "p17_to_w")
    a.lda_imm(0x01)          # select NT1
    a.sta_abs(PPUCTRL)
    # Wait past scanline 41 pixel 16 (~100 dots later -> +60 cycles = 180 dots).
    a.delay_y(60, "p17_wait")
    a.lda_abs(PPUSTATUS)
    a.and_imm(0x40)
    a.sta_abx(OUT_BASE)
    a.lda_imm(0x00)
    a.sta_abs(PPUMASK)
    a.sta_abs(PPUCTRL)
    a.inx()
    a.cpx_imm(20)
    a.beq("p17_done")
    used = 18 + (7012 - 2500 - 24) + 6 + 60 + 4 + 2 + 5 + 2 + 4 + 4 + 2 + 2 + 2
    a.delay_y(29781 - used - 3, "p17_step")
    a.jmp("p17_loop")

    a.label("p17_done")
    emit_done(a)
    emit_sync_vbl_sub(a)
    return a.build_nrom(reset_label="reset", chr_data=_make_probe_chr(), flags6=1)


def build_p18_io_latch_decay():
    """Probe 18: PPU I/O latch decay duration (UNPINNED DEFAULT_LATCH_DECAY_DOTS).

    https://www.nesdev.org/wiki/PPU_registers
    Writes $FF to $2003 (populates io_latch without refreshing again), then
    reads write-only $2000 after 0, 15, 30, 35, 37, 40, and 60 frames (~0, 250,
    500, 583, 617, 667, and 1000 ms on NTSC).

    Output:
      $0300..$0306 (7 bytes): $2000 open-bus value at each cumulative frame mark.
    """
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a, skip_warmup=True)
    # Seed io_latch with $FF via $2003.
    a.lda_imm(0xFF)
    a.sta_abs(OAMADDR)
    # Cumulative frame marks: 0, 3, 6, 10, 14, 18, 24, 30, 36, 42, 60.
    deltas = [0, 3, 3, 4, 4, 4, 6, 6, 6, 6, 18]
    for idx, d in enumerate(deltas):
        if d > 0:
            # 1 NTSC frame (rendering off) = 29,781 cycles (exact wait avoids $2002 reads!).
            a.delay_xy(d * 29781, f"p18_d_{idx}")
        a.lda_abs(PPUCTRL)
        a.sta_abs(OUT_BASE + idx)
    emit_done(a)
    return a.build_nrom(reset_label="reset")
