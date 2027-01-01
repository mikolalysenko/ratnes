"""Fast-path (`falls_amid`) vs single-cycle (`--coverage`) equivalence for Taito TC0690 (mapper 48)
when CPU stops fall in the midst of visible scanlines.

Exercises:
- Counter set to small and large values (`$FF`, `$FE`, `$FD`, `$F8`, `$E0`, `$80`, `$10`, `$00`),
  crossing both `room == 0`, `rem < after`, and `rem >= after` boundaries.
- Tight loops reading/writing `$4015`, `$4016`, and `$4000` (non-`$2007` registers) with period
  coprime to 341 dots so stops land on every dot `0..=340` of a scanline, including line 239 and
  the pre-render line.
- 8x8 sprites in the same pattern half as background and in the other half, and 8x16 sprites with
  both all-odd and mixed even/odd tiles.
- Mid-line `$2000` writes that swap background/sprite halves or toggle 8x8/8x16 right before a
  stop.
- Mid-line `$2003`/`$2004` OAM writes right before dots `257..=320` and during `321..=340`,
  testing stale secondary OAM and shifted OAMADDR evaluation.
- Interrupts enabled (`$C002` + `CLI`), enabled but masked (`$C002` + `SEI`), and disabled
  (`$C003`).

References:
- https://www.nesdev.org/wiki/INES_Mapper_048
- https://www.nesdev.org/wiki/PPU_rendering#Line-by-line_timing
"""
import os
import random
import tempfile
import unittest

from cart_helpers import nes2
from harness import ratnes


def _noise(size, seed):
    return random.Random(seed).getrandbits(8 * size).to_bytes(size, "little")


def _tagged_chr(size, seed):
    """Pattern ROM where every 1 KiB bank carries distinct non-zero patterns."""
    rng = random.Random(seed)
    banks = size // 1024
    out = bytearray(size)
    base = rng.getrandbits(8 * 1024).to_bytes(1024, "little")
    for bank in range(banks):
        lo = ((bank * 53 + 17) ^ ((bank >> 3) * 29)) & 0xFF
        hi = ((bank * 97 + 11) ^ ((bank >> 5) * 67)) & 0xFF
        off = bank * 1024
        for i in range(1024):
            out[off + i] = (base[(i + bank * 9) & 1023] ^ (lo if (i & 1) == 0 else hi)) | 0x82
        for i in range(32):
            out[off + i] = 0xFF
    return bytes(out)


class Asm:
    """Minimal 6502 assembler with labels and data tables."""

    def __init__(self, base=0xC000):
        self.base = base
        self.buf = bytearray()
        self.labels = {}
        self.fixups = []

    @property
    def pc(self):
        return self.base + len(self.buf)

    def label(self, name):
        self.labels[name] = self.pc

    def emit(self, *bs):
        self.buf.extend(b & 0xFF for b in bs)

    def data(self, name, bs):
        self.label(name)
        self.buf.extend(b & 0xFF for b in bs)

    def imm(self, op, v):
        self.emit(op, v)

    def abs(self, op, addr):
        self.emit(op, addr & 0xFF, (addr >> 8) & 0xFF)

    def abs_label(self, op, name):
        self.emit(op)
        self.fixups.append(("abs", len(self.buf), name))
        self.emit(0, 0)

    def br(self, op, name):
        self.emit(op)
        self.fixups.append(("rel", len(self.buf), name))
        self.emit(0)

    def finish(self, size, nmi_label, reset_label, irq_label):
        for kind, pos, name in self.fixups:
            target = self.labels[name]
            if kind == "abs":
                self.buf[pos] = target & 0xFF
                self.buf[pos + 1] = (target >> 8) & 0xFF
            else:
                delta = target - (self.base + pos + 1)
                assert -128 <= delta <= 127, f"branch to {name} out of range: {delta}"
                self.buf[pos] = delta & 0xFF
        assert len(self.buf) <= size - 6, f"code too large: {len(self.buf)}"
        self.buf.extend(b"\xEA" * (size - 6 - len(self.buf)))
        for name in (nmi_label, reset_label, irq_label):
            addr = self.labels[name]
            self.buf.extend((addr & 0xFF, (addr >> 8) & 0xFF))
        return bytes(self.buf)


# 6502 opcodes.
LDA_IMM, LDX_IMM, LDY_IMM = 0xA9, 0xA2, 0xA0
LDA_ZP, LDX_ZP, LDY_ZP = 0xA5, 0xA6, 0xA4
STA_ZP, STX_ZP, STY_ZP = 0x85, 0x86, 0x84
INC_ZP = 0xE6
LDA_ABS, STA_ABS, BIT_ABS = 0xAD, 0x8D, 0x2C
LDA_ABSX, STA_ABSX = 0xBD, 0x9D
AND_IMM, EOR_IMM, ORA_IMM, CMP_IMM, ADC_IMM = 0x29, 0x49, 0x09, 0xC9, 0x69
TAX, TXA, TAY, TYA, TXS, TSX = 0xAA, 0x8A, 0xA8, 0x98, 0x9A, 0xBA
INX, INY, DEX, DEY, NOP = 0xE8, 0xC8, 0xCA, 0x88, 0xEA
PHA, PLA, SEI, CLI, CLD, CLC = 0x48, 0x68, 0x78, 0x58, 0xD8, 0x18
JMP_ABS, JSR, RTS, RTI = 0x4C, 0x20, 0x60, 0x40
BPL, BNE, BEQ, BCC = 0x10, 0xD0, 0xF0, 0x90

CTRL_NMI = 0x80
CTRL_SPR_HI = 0x08
CTRL_BG_HI = 0x10
CTRL_TALL = 0x20


def _extract_ram(state_bytes):
    """Extracts the 2048-byte NES CPU RAM slice from a canonical `RNST` savestate."""
    assert state_bytes[0:4] == b"RNST", f"bad savestate magic: {state_bytes[0:4]!r}"
    assert state_bytes[6:10] == b"CONS", f"expected CONS section, got {state_bytes[6:10]!r}"
    return state_bytes[55 : 55 + 2048]


def _emit_ppu_init(a, sprites_page2, sprites_page3):
    """Warm-up, CIRAM fill, palette fill, and two OAM shadow pages ($0200 and $0300)."""
    for w in ("vbl1", "vbl2"):
        a.label(w)
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, w)

    # Nametables $2000..$27FF.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x08)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_nt")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x35)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_nt")
    a.emit(DEY)
    a.br(BNE, "fill_nt")

    # Palettes $3F00..$3F1F.
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    for i in range(32):
        a.imm(LDA_IMM, (i * 5 + 3) & 0x3F)
        a.abs(STA_ABS, 0x2007)

    # Populate OAM shadow pages $0200 and $0300.
    for page, sprites in ((0x0200, sprites_page2), (0x0300, sprites_page3)):
        a.imm(LDA_IMM, 0xFF)
        a.imm(LDX_IMM, 0x00)
        lbl = f"clr_{page:04x}"
        a.label(lbl)
        a.abs(STA_ABSX, page)
        a.emit(INX)
        a.br(BNE, lbl)
        for idx, (y, tile, attr, x) in enumerate(sprites):
            base = page + idx * 4
            for off, val in enumerate((y, tile, attr, x)):
                a.imm(LDA_IMM, val)
                a.abs(STA_ABS, base + off)


def build_midline_sweep_rom(schedule, seed=480):
    """Builds a mapper 48 ROM whose main loop continuously reads `$4015`/`$4016` and writes
    `$4000` (all `$2007`-free registers) at a 17-cycle cadence (51 NTSC dots, coprime to 341)
    so CPU stops hit every dot `0..=340` across the active picture, line 239, and pre-render.

    Schedule rows: `(ctrl, latch, cfg, oam_page, mid_ctrl, mid_delay)`
    - `cfg` bits:
      - `0x01`: enable IRQ (`$C002`); else disable (`$C003`)
      - `0x02`: CPU `CLI`; else `SEI` (unanswered IRQ)
      - `0x04`: reload counter (`$C001`) in NMI
      - `0x08`: re-arm in IRQ handler with small latch (`$FC`)
      - `0x10`: write `mid_ctrl` to `$2000` mid-picture to swap pattern halves / sprite size
      - `0x20`: write `$2003`/`$2004` (OAMADDR + OAMDATA) mid-picture right before a stop loop
      - `0x40`: write `$2003` non-zero (odd offset) mid-picture before a stop loop
    """
    n = len(schedule)
    a = Asm(0xC000)

    # Page $0200: mixed even & odd tiles (4 A12 falls per line in 8x16 mode!) across many lines,
    # including 9 sprites on line 96 to trigger sprite overflow.
    mixed_sprites = [
        (16, 0x02, 0x00, 16), (16, 0x03, 0x01, 32), (16, 0x04, 0x02, 48), (16, 0x05, 0x03, 64),
        (16, 0x06, 0x00, 80), (16, 0x07, 0x01, 96), (16, 0x08, 0x02, 112), (16, 0x09, 0x03, 128),
        (48, 0x10, 0x00, 16), (48, 0x11, 0x01, 32), (48, 0x12, 0x02, 48), (48, 0x13, 0x03, 64),
        (48, 0x14, 0x40, 80), (48, 0x15, 0x81, 96), (48, 0x16, 0xC2, 112), (48, 0x17, 0x03, 128),
        (96, 0x20, 0x00, 8), (96, 0x21, 0x01, 24), (96, 0x22, 0x02, 40), (96, 0x23, 0x03, 56),
        (96, 0x24, 0x00, 72), (96, 0x25, 0x01, 88), (96, 0x26, 0x02, 104), (96, 0x27, 0x03, 120),
        (96, 0x28, 0x00, 136),
        (228, 0x30, 0x00, 20), (228, 0x31, 0x01, 44), (228, 0x32, 0x02, 68), (228, 0x33, 0x03, 92),
    ]
    # Page $0300: all-odd tiles (`tile & 1 == 1`) with even X/attr bytes (shifted OAMADDR sees even!).
    odd_sprites = [
        (16, 0x03, 0x00, 16), (16, 0x05, 0x00, 32), (16, 0x07, 0x00, 48), (16, 0x09, 0x00, 64),
        (48, 0x13, 0x02, 24), (48, 0x15, 0x02, 48), (48, 0x17, 0x02, 72), (48, 0x19, 0x02, 96),
        (96, 0x23, 0x00, 16), (96, 0x25, 0x00, 40), (96, 0x27, 0x00, 64), (96, 0x29, 0x00, 88),
        (228, 0x33, 0x00, 20), (228, 0x35, 0x00, 52), (228, 0x37, 0x00, 84), (228, 0x39, 0x00, 116),
    ]

    a.label("delay_x")
    a.emit(DEX)
    a.br(BNE, "delay_x")
    a.emit(RTS)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.abs(STA_ABS, 0x4010)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)
    a.imm(LDA_IMM, 0x00)
    for zp in range(0x14):
        a.imm(STA_ZP, zp)
    # Init TC0690 banks, mirroring, and IRQ off.
    a.abs(STA_ABS, 0xC003)
    a.abs(STA_ABS, 0xC000)
    a.abs(STA_ABS, 0xC001)
    a.abs(STA_ABS, 0xE000)
    a.abs(STA_ABS, 0x8000)
    a.imm(LDA_IMM, 0x01)
    a.abs(STA_ABS, 0x8001)
    for reg, bank in ((0x8002, 2), (0x8003, 6), (0xA000, 12), (0xA001, 13), (0xA002, 14), (0xA003, 15)):
        a.imm(LDA_IMM, bank)
        a.abs(STA_ABS, reg)

    _emit_ppu_init(a, mixed_sprites, odd_sprites)

    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, CTRL_NMI | CTRL_SPR_HI)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Main loop: wait for NMI flag in $01, run optional mid-line $2000 / OAM perturbation,
    # then run a 17-cycle $4015/$4016/$4000 stop loop across the whole visible picture.
    a.label("main_wait")
    a.imm(LDA_ZP, 0x01)
    a.br(BEQ, "main_wait")
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x01)

    # Short variable phase delay so consecutive frames start at different sub-tile dots.
    a.imm(LDX_ZP, 0x06)
    a.br(BEQ, "after_phase")
    a.abs_label(JSR, "delay_x")
    a.label("after_phase")

    # Optional mid-line OAM write ($2003 / $2004) right before the stop loop.
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x20)
    a.br(BEQ, "no_oam_write")
    # Brief rendering off/on around sprite evaluation so secondary OAM retains mixed even/odd
    # tiles while primary OAM is overwritten to all-odd tiles, then immediately poll $4015.
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    for oam_off in (0x01, 0x09, 0x11, 0x19):
        a.imm(LDA_IMM, oam_off)
        a.abs(STA_ABS, 0x2003)
        a.imm(LDA_IMM, 0x03)
        a.abs(STA_ABS, 0x2004)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.abs(LDA_ABS, 0x4015)
    a.abs(LDA_ABS, 0x4016)
    a.label("no_oam_write")

    # Optional non-zero OAMADDR ($2003) write before a stop loop.
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x40)
    a.br(BEQ, "no_oam_addr")
    a.imm(LDA_IMM, 0x07)
    a.abs(STA_ABS, 0x2003)
    a.label("no_oam_addr")

    # First stop sweep: 17 cycles/iter = 51 NTSC dots (gcd(51, 341) = 1), 64 iters -> ~10 lines.
    a.imm(LDX_IMM, 64)
    a.label("sweep1")
    a.abs(LDA_ABS, 0x4015)   # 4 cycles (APU status read, $2007-free stop)
    a.imm(ORA_IMM, 0x30)     # 2 cycles (constant volume)
    a.abs(STA_ABS, 0x4000)   # 4 cycles (APU pulse 1 write, $2007-free stop)
    a.abs(LDA_ABS, 0x4016)   # 4 cycles (controller read, $2007-free stop)
    a.emit(DEX)              # 2 cycles
    a.br(BNE, "sweep1")      # 3 cycles -> 19 cycles (57 NTSC dots, gcd(57, 341) = 1!)

    # Optional mid-line $2000 write swapping pattern halves / sprite size, immediately followed
    # by a second stop sweep that lands on every dot of the remaining lines (incl. line 239!).
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x10)
    a.br(BEQ, "no_mid_ctrl")
    a.imm(LDA_ZP, 0x05)
    a.abs(STA_ABS, 0x2000)
    a.label("no_mid_ctrl")

    # Second long stop sweep: 17 cycles/iter (LDA $4015 [4] + STA $4000 [4] + LDA $4016 [4] +
    # DEX [2] + BNE [3] = 17 cycles; gcd(51, 341) = 1), runs until next NMI sets $01 != 0!
    a.imm(LDY_IMM, 0x00)
    a.label("sweep2")
    a.abs(LDA_ABS, 0x4015)
    a.abs(STA_ABS, 0x4000)
    a.abs(LDA_ABS, 0x4016)
    a.imm(LDA_ZP, 0x01)
    a.br(BEQ, "sweep2_go")
    a.abs_label(JMP_ABS, "main_wait")
    a.label("sweep2_go")
    a.emit(INY)
    a.abs_label(JMP_ABS, "sweep2")

    # NMI handler: OAM DMA from selected shadow page, configure TC0690 IRQ and PPUCTRL.
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.imm(INC_ZP, 0x00)
    a.imm(LDX_ZP, 0x00)
    a.imm(LDA_ZP, 0x08)      # per-frame IRQ count
    a.abs(STA_ABSX, 0x0780)
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x08)

    a.imm(LDX_ZP, 0x02)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2003)
    a.abs_label(LDA_ABSX, "tbl_oam")
    a.abs(STA_ABS, 0x4014)

    a.abs_label(LDA_ABSX, "tbl_cfg")
    a.imm(STA_ZP, 0x04)
    a.abs_label(LDA_ABSX, "tbl_mid_ctrl")
    a.imm(STA_ZP, 0x05)
    a.abs_label(LDA_ABSX, "tbl_delay")
    a.imm(STA_ZP, 0x06)

    # Rotate CHR banks each frame so picture hashes differ on every frame.
    a.emit(TXA)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x02)
    a.abs(STA_ABS, 0x8002)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x05)
    a.abs(STA_ABS, 0xA000)

    # Configure TC0690 latch, optional reload, enable/disable.
    a.abs_label(LDA_ABSX, "tbl_latch")
    a.abs(STA_ABS, 0xC000)
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x04)
    a.br(BEQ, "skip_rel")
    a.abs(STA_ABS, 0xC001)
    a.label("skip_rel")
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x01)
    a.br(BEQ, "irq_dis")
    a.abs(STA_ABS, 0xC002)
    a.br(BNE, "irq_cfg_done")
    a.label("irq_dis")
    a.abs(STA_ABS, 0xC003)
    a.label("irq_cfg_done")

    a.abs(BIT_ABS, 0x2002)
    a.emit(TXA)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_ctrl")
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Advance schedule index modulo n.
    a.emit(INX)
    a.emit(TXA)
    a.imm(CMP_IMM, n)
    a.br(BCC, "idx_ok")
    a.imm(LDA_IMM, 0x00)
    a.label("idx_ok")
    a.imm(STA_ZP, 0x02)

    # Set I bit of saved P according to cfg bit 1 (CLI vs SEI on RTI).
    a.emit(TSX)
    a.imm(LDY_ZP, 0x04)
    a.emit(TYA)
    a.imm(AND_IMM, 0x02)
    a.br(BNE, "do_cli")
    a.abs(LDA_ABSX, 0x0104)
    a.imm(ORA_IMM, 0x04)
    a.br(BNE, "put_p")
    a.label("do_cli")
    a.abs(LDA_ABSX, 0x0104)
    a.imm(AND_IMM, 0xFB)
    a.label("put_p")
    a.abs(STA_ABSX, 0x0104)

    a.imm(LDA_IMM, 0x01)
    a.imm(STA_ZP, 0x01)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # IRQ handler: log total IRQ count ($03), per-frame IRQ count ($08), and Y phase ($0700+n)
    # so any off-by-1-cycle IRQ timing difference mutates RAM and fails the savestate check!
    a.label("irq")
    a.emit(PHA, TXA, PHA)
    a.imm(INC_ZP, 0x03)
    a.imm(INC_ZP, 0x08)
    a.imm(LDX_ZP, 0x03)
    a.emit(TYA)
    a.abs(STA_ABSX, 0x0680)
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABSX, 0x0700)
    # Switch CHR bank + mirroring visibly on IRQ.
    a.imm(LDA_IMM, 0x10)
    a.abs(STA_ABS, 0x8002)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0xE000)
    # Optionally re-arm once (cfg bit 3); else ack & disable.
    a.imm(LDA_ZP, 0x04)
    a.imm(AND_IMM, 0x08)
    a.br(BEQ, "irq_off")
    a.imm(LDA_ZP, 0x08)
    a.imm(CMP_IMM, 0x02)
    a.br(BCC, "irq_rearm")
    a.label("irq_off")
    a.abs(STA_ABS, 0xC003)
    a.abs(STA_ABS, 0xC001)
    a.abs_label(JMP_ABS, "irq_ret")
    a.label("irq_rearm")
    a.imm(LDA_IMM, 0xFC)
    a.abs(STA_ABS, 0xC000)
    a.abs(STA_ABS, 0xC001)
    a.abs(STA_ABS, 0xC002)
    a.label("irq_ret")
    a.emit(PLA, TAX, PLA, RTI)

    cols = ("tbl_ctrl", "tbl_latch", "tbl_cfg", "tbl_oam", "tbl_mid_ctrl", "tbl_delay")
    for ci, name in enumerate(cols):
        a.data(name, [row[ci] for row in schedule])

    code = a.finish(16384, "nmi", "reset", "irq")
    prg = _noise(16384, seed) + code
    chr_data = _tagged_chr(65536, seed + 17)
    return nes2(prg, chr_data, mapper=48, submapper=0)


def build_stale_oam_8x16_rom(seed=481):
    """Targeted regression ROM for 8x16 stale secondary OAM and mid-line `$2000` half-swaps.

    In 8x16 mode, secondary OAM is filled during dots 65..=256 from primary OAM (which holds
    alternating even/odd tiles, giving 4 A12 falls in dots 257..=320). Right before and during
    dots 257..=320 the CPU writes `$2003`/`$2004` and polls `$4015`/`$4016` with the TC0690
    counter at `$FD` (3 falls to IRQ) and `$FE` (2 falls to IRQ), and also swaps `$2000` halves
    in the middle of a scanline. Any fast-path bug that trusts primary OAM or skips a fall fires
    the IRQ on the wrong cycle or misses it completely.
    """
    # (ctrl, latch, cfg, oam_page, mid_ctrl, mid_delay)
    schedule = [
        # 1. 8x16 mixed OAM, latch $FD (3 falls), IRQ ON + CLI, OAM write mid-line before sprites!
        (CTRL_NMI | CTRL_TALL, 0xFD, 0x27, 0x02, CTRL_NMI | CTRL_TALL, 12),
        # 2. 8x16 mixed OAM, latch $FE (2 falls), IRQ ON + CLI, OAM write mid-line + phase shift.
        (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 0xFE, 0x27, 0x02, CTRL_NMI | CTRL_TALL, 15),
        # 3. 8x16 all-odd OAM, latch $FE (2 falls), IRQ ON + CLI, non-zero $2003 shifts OAM eval!
        (CTRL_NMI | CTRL_TALL, 0xFE, 0x47, 0x03, CTRL_NMI | CTRL_TALL, 18),
        # 4. 8x16 all-odd OAM, latch $FD (3 falls), IRQ ON + CLI, non-zero $2003 + BG high.
        (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 0xFD, 0x47, 0x03, CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 21),
        # 5. 8x8 BG low / spr high -> mid-line $2000 swap to BG high / spr low, latch $FE, IRQ ON.
        (CTRL_NMI | CTRL_SPR_HI, 0xFE, 0x17, 0x02, CTRL_NMI | CTRL_BG_HI, 5),
        # 6. 8x8 same half (both low) -> mid-line $2000 swap to opposite halves, latch $FF, IRQ ON!
        (CTRL_NMI, 0xFF, 0x17, 0x02, CTRL_NMI | CTRL_SPR_HI, 7),
        # 7. 8x8 same half (both high) -> mid-line $2000 swap to 8x16 mixed!, latch $FD, IRQ ON!
        (CTRL_NMI | CTRL_BG_HI | CTRL_SPR_HI, 0xFD, 0x17, 0x02, CTRL_NMI | CTRL_TALL, 9),
        # 8. 8x16 mixed -> mid-line $2000 swap to 8x8 opposite halves, latch $FC, IRQ ON + rearm.
        (CTRL_NMI | CTRL_TALL, 0xFC, 0x1F, 0x02, CTRL_NMI | CTRL_BG_HI, 11),
    ]
    return build_midline_sweep_rom(schedule, seed=seed)


class FallsMidlineTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name

    def _path(self, name):
        return os.path.join(self.folder, name)

    def _run_it(self, rom_path, name, *options):
        state = self._path(name + ".state")
        wav = self._path(name + ".wav")
        done = ratnes(
            "run", rom_path, "--hash-every", "1",
            "--save-state", state, "--wav", wav, *options,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(state, "rb") as f:
            state_bytes = f.read()
        with open(wav, "rb") as f:
            wav_bytes = f.read()
        return done.stdout, state_bytes, wav_bytes

    def _compare(self, rom, frames, *options, min_nmi_frames=1, min_irqs=1):
        rom_path = self._path("m48.nes")
        with open(rom_path, "wb") as f:
            f.write(rom)
        opts = ("--frames", str(frames), *options)
        blocks = self._run_it(rom_path, "blocks", *opts)
        cycles = self._run_it(
            rom_path, "cycles", "--coverage", self._path("coverage.txt"), *opts,
        )
        self.assertEqual(blocks[1], cycles[1], "console state differs")
        self.assertEqual(blocks[2], cycles[2], "audio differs")
        self.assertEqual(blocks[0], cycles[0], "frame picture hashes differ")
        ram = _extract_ram(blocks[1])
        self.assertGreaterEqual(ram[0x00], min_nmi_frames, f"too few NMI frames ({ram[0x00]})")
        self.assertGreaterEqual(ram[0x03], min_irqs, f"too few mapper 48 IRQs ({ram[0x03]})")
        return ram

    def test_midline_every_dot_8x8_and_8x16(self):
        """Sweeps `$4015`/`$4016`/`$4000` stops across every dot `0..=340` of visible lines,
        with small and large counter values, 8x8 same/opposite halves, 8x16 mixed/all-odd sprites,
        and interrupts enabled, masked (`SEI`), and disabled (`$C003`), on NTSC, PAL, and Dendy."""
        # (ctrl, latch, cfg, oam_page, mid_ctrl, mid_delay)
        schedule = [
            # 1. 8x8 opposite (BG low / spr high), latch $FF (room = 0!), IRQ ON + CLI.
            (CTRL_NMI | CTRL_SPR_HI, 0xFF, 0x07, 0x02, 0, 0),
            # 2. 8x8 opposite (BG high / spr low), latch $FE (room = 1!), IRQ ON + CLI + rearm.
            (CTRL_NMI | CTRL_BG_HI, 0xFE, 0x0F, 0x02, 0, 1),
            # 3. 8x8 opposite (BG low / spr high), latch $F8 (small counter = 8 falls), IRQ ON + CLI.
            (CTRL_NMI | CTRL_SPR_HI, 0xF8, 0x0F, 0x02, 0, 2),
            # 4. 8x8 opposite (BG high / spr low), latch $10 (large counter = 240 falls -> line 240!), IRQ ON + CLI.
            (CTRL_NMI | CTRL_BG_HI, 0x10, 0x07, 0x02, 0, 3),
            # 5. 8x8 opposite (BG low / spr high), latch $00 (largest counter = 256 falls), IRQ ON + CLI.
            (CTRL_NMI | CTRL_SPR_HI, 0x00, 0x07, 0x02, 0, 4),
            # 6. 8x8 same half (both low), latch $FF (0 falls/line -> reaches line 240!), IRQ ON + CLI.
            (CTRL_NMI, 0xFF, 0x07, 0x02, 0, 5),
            # 7. 8x8 same half (both high), latch $FE (0 falls/line -> reaches line 240!), IRQ ON + CLI.
            (CTRL_NMI | CTRL_BG_HI | CTRL_SPR_HI, 0xFE, 0x07, 0x02, 0, 6),
            # 8. 8x8 opposite, latch $E0 (32 falls), IRQ ON + SEI (interrupts masked/unanswered!).
            (CTRL_NMI | CTRL_SPR_HI, 0xE0, 0x05, 0x02, 0, 7),
            # 9. 8x8 opposite, latch $F0 (16 falls), IRQ OFF ($C003).
            (CTRL_NMI | CTRL_BG_HI, 0xF0, 0x04, 0x02, 0, 8),
            # 10. 8x16 mixed sprites (BG low), latch $F8, IRQ ON + CLI + rearm.
            (CTRL_NMI | CTRL_TALL, 0xF8, 0x0F, 0x02, 0, 9),
            # 11. 8x16 all-odd sprites (BG high), latch $80 (large counter), IRQ ON + CLI.
            (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 0x80, 0x07, 0x03, 0, 10),
            # 12. 8x16 mixed sprites (BG low), latch $FF, IRQ OFF ($C003).
            (CTRL_NMI | CTRL_TALL, 0xFF, 0x04, 0x02, 0, 11),
        ]
        rom = build_midline_sweep_rom(schedule, seed=480)
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self._compare(
                    rom, len(schedule) + 6, "--region", region,
                    min_nmi_frames=len(schedule) + 1,
                    min_irqs=5,
                )

    def test_midline_ctrl_swap_and_oam_writes(self):
        """Mid-line `$2000` half-swaps, 8x8/8x16 switches, and `$2003`/`$2004` OAM writes right
        before sprite fetches on NTSC, PAL, and Dendy."""
        rom = build_stale_oam_8x16_rom(seed=481)
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                self._compare(
                    rom, 15, "--region", region,
                    min_nmi_frames=9,
                    min_irqs=5,
                )


if __name__ == "__main__":
    unittest.main()
