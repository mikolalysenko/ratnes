"""Blocks vs single-cycle equivalence (`--coverage`) for the VRC5 (NES 2.0 Mapper 547)
program-block pages (`crates/quick/src/pages.rt`) and tile/sprite-row fast path
(`crates/quick/src/tiles547.rt`, `crates/quick/src/reads.rt`).

Covers:
- Three 8 KiB PRG banks (`$D200`, `$D300`, `$D400`) at values below and above `$40`.
- Execution and reads across `$CFFF -> $D000`, `$DC00`, `$DD00`, and `$DFFF -> $E000`,
  plus character-code lookups via `$DB00`/`$DC00`/`$DD00`.
- Both 4 KiB PRG-RAM windows (`$6000` via `$D000`, `$7000` via `$D100`) with equal and
  different banks, and executing code stored in RAM across the `$6FFF -> $7000` border.
- CPU-cycle IRQ timer (`$D600`..`$D900`) with short latches, on/off and repeat/one-shot,
  firing in the midst of ROM and RAM blocks.
- Background and sprite pictures with QTRAM bits 6 and 7 and CHR-RAM bank bit 0, scrolled
  through all 8 fine Y rows and nametable rows 29, 30, and 31 (via `$2006`), both
  mirrorings (`$DA00` bit 1), `$2007` writes to nametables with QTRAM chosen (`$DA00` bit 0),
  and sprites in both pattern halves (8x8 at `$0000`/`$1000` and 8x16 mixing both halves).
- NTSC, PAL, and Dendy regions.

References:
- https://www.nesdev.org/wiki/NES_2.0_Mapper_547
- https://www.nesdev.org/wiki/PPU_scrolling
- https://www.nesdev.org/wiki/PPU_rendering
"""
import os
import random
import tempfile
import unittest

from cart_helpers import nes2
from harness import ratnes


class Asm:
    """Minimal 6502 assembler for synthetic VRC5 ROMs."""

    def __init__(self, org):
        self.org = org
        self.code = bytearray()
        self.labels = {}
        self.fixups = []

    def pc(self):
        return self.org + len(self.code)

    def label(self, name):
        self.labels[name] = self.pc()

    def emit(self, *bs):
        self.code.extend(bs)

    def imm(self, op, val):
        self.emit(op, val & 0xFF)

    def abs(self, op, addr):
        self.emit(op, addr & 0xFF, (addr >> 8) & 0xFF)

    def abs_label(self, op, name):
        self.emit(op)
        self.fixups.append(("abs", len(self.code), name))
        self.emit(0, 0)

    def br(self, op, name):
        self.emit(op)
        self.fixups.append(("rel", len(self.code), name))
        self.emit(0)

    def pad_to(self, addr, fill=0xEA):
        assert addr >= self.pc(), f"already past ${addr:04X} (at ${self.pc():04X})"
        self.code.extend([fill] * (addr - self.pc()))

    def link(self):
        for kind, pos, name in self.fixups:
            target = self.labels[name]
            if kind == "abs":
                self.code[pos] = target & 0xFF
                self.code[pos + 1] = (target >> 8) & 0xFF
            else:
                rel = target - (self.org + pos + 1)
                assert -128 <= rel <= 127, f"branch out of range to {name}: {rel}"
                self.code[pos] = rel & 0xFF
        return bytes(self.code)


# 6502 opcodes
LDA_IMM, LDA_ZP, LDA_ABS, LDA_ABSX, LDA_ABSY = 0xA9, 0xA5, 0xAD, 0xBD, 0xB9
LDX_IMM, LDX_ZP, LDY_IMM, LDY_ZP = 0xA2, 0xA6, 0xA0, 0xA4
STA_ZP, STA_ABS, STA_ABSX = 0x85, 0x8D, 0x9D
STX_ZP, STY_ZP = 0x86, 0x84
INC_ZP, DEC_ZP = 0xE6, 0xC6
AND_IMM, ORA_IMM, EOR_IMM, EOR_ZP, EOR_ABS, EOR_ABSX = 0x29, 0x09, 0x49, 0x45, 0x4D, 0x5D
ADC_IMM, CMP_IMM, CPX_IMM, CPY_IMM = 0x69, 0xC9, 0xE0, 0xC0
ASL_A, LSR_A = 0x0A, 0x4A
BIT_ABS = 0x2C
JMP_ABS, JSR, RTS, RTI = 0x4C, 0x20, 0x60, 0x40
BPL, BEQ, BNE, BCS, BCC = 0x10, 0xF0, 0xD0, 0xB0, 0x90
PHA, PLA, TXA, TYA, TAX, TAY, TXS = 0x48, 0x68, 0x8A, 0x98, 0xAA, 0xA8, 0x9A
INX, DEX, INY, DEY = 0xE8, 0xCA, 0xC8, 0x88
SEI, CLI, CLD, CLC, NOP = 0x78, 0x58, 0xD8, 0x18, 0xEA

# PPUCTRL ($2000) flags
CTRL_NMI = 0x80
CTRL_TALL = 0x20    # 8x16 sprites
CTRL_BG_HI = 0x10   # background patterns at $1000
CTRL_SPR_HI = 0x08  # 8x8 sprite patterns at $1000


def _vrc5_image(prg, pictures):
    """Wrap PRG + 128 KiB character ROM in an NES 2.0 Mapper 547 image:
    16 KiB PRG RAM (8 KiB battery + 8 KiB volatile) and 8 KiB CHR RAM."""
    return nes2(
        prg,
        chr_data=pictures,
        mapper=547,
        battery=True,
        prg_ram_shift=7,
        prg_nvram_shift=7,
        chr_ram_shift=7,
    )


def _extract_ram(state_bytes):
    """Extract the 2048-byte NES CPU RAM slice from a canonical `RNST` savestate."""
    assert state_bytes[0:4] == b"RNST", f"bad savestate magic: {state_bytes[0:4]!r}"
    assert state_bytes[6:10] == b"CONS", f"expected CONS section, got {state_bytes[6:10]!r}"
    return state_bytes[55 : 55 + 2048]


def _bank_stub(bank_idx, extra_tag):
    """Small subroutine placed at offset $0000 of a switchable 8 KiB bank:
    mixes `bank_idx` and `extra_tag` into ZP $20 and returns."""
    tag = ((bank_idx * 37) ^ extra_tag) & 0xFF
    return bytes([
        LDA_ZP, 0x20,
        EOR_IMM, tag,
        CLC,
        ADC_IMM, (bank_idx & 0x1F) | 1,
        STA_ZP, 0x20,
        RTS,
    ])


def _border_cfff_d000_stub(bank_idx):
    """Placed at offset $0FF8..$1030 in an 8 KiB bank (CPU $CFF8..$D030 when mapped to slot 2).
    Executes instructions straight across the $CFFF -> $D000 page border, reads $CFFF, $D000,
    $DC00, $DD00, $DFFF, $E000 (and page-crossing indexed reads), then returns."""
    a = Asm(0xCFF8)
    # 8 NOPs fill $CFF8..$CFFF so execution walks directly from $CFFF into $D000!
    for _ in range(8):
        a.emit(NOP)
    assert a.pc() == 0xD000
    a.emit(NOP, NOP)
    a.imm(LDA_ZP, 0x20)
    a.abs(EOR_ABS, 0xCFFF)
    a.abs(EOR_ABS, 0xD000)
    a.abs(EOR_ABS, 0xDC00)
    a.abs(EOR_ABS, 0xDD00)
    a.abs(EOR_ABS, 0xDFFF)
    a.abs(EOR_ABS, 0xE000)
    # Indexed reads crossing $CFFF -> $D000, $DBFF -> $DC00, $DCFF -> $DD00, $DFFF -> $E000.
    a.imm(LDX_IMM, 0x05)
    a.abs(EOR_ABSX, 0xCFFD)
    a.abs(EOR_ABSX, 0xDBFB)
    a.abs(EOR_ABSX, 0xDCFB)
    a.abs(EOR_ABSX, 0xDFFD)
    a.imm(EOR_IMM, bank_idx & 0xFF)
    a.imm(STA_ZP, 0x20)
    a.emit(RTS)
    return a.link()


def build_prg_ram_timer_rom(seed=5471):
    """Build a 640 KiB (80 x 8 KiB) Mapper 547 ROM exercising:
    - PRG banks below $40 (adapter pages 0..15) and above $40 (game pages 16..79).
    - Execution & reads crossing $CFFF->$D000, $DC00, $DD00, and $DFFF->$E000.
    - Both 4 KiB PRG-RAM windows ($6000/$7000) with equal & distinct banks, plus RAM code
      walking across $6FFF->$7000.
    - Short-latch CPU-cycle IRQ timer, on/off and repeat/one-shot, mid-blocks in ROM and RAM.
    """
    rng = random.Random(seed)
    # 80 banks of 8 KiB: banks 0..15 = adapter (< $40), banks 16..78 = game (>= $40), bank 79 = fixed $E000.
    prg = bytearray(rng.getrandbits(8) for _ in range(80 * 8192))

    # Populate every switchable bank 0..78 with:
    # - offset $0000: bank stub callable at $8000, $A000, or $C000
    # - offset $0FF8: border runner walking across $CFFF -> $D000 (when mapped to slot 2)
    # - offset $1FFC..$1FFF: 4 NOPs so JSR $DFFC walks straight across $DFFF -> $E000!
    for b in range(79):
        base = b * 8192
        stub = _bank_stub(b, 0xA5)
        prg[base : base + len(stub)] = stub
        border = _border_cfff_d000_stub(b)
        prg[base + 0x0FF8 : base + 0x0FF8 + len(border)] = border
        prg[base + 0x1FFC : base + 0x2000] = bytes([NOP, NOP, NOP, NOP])

    # Fixed bank 79 at $E000-$FFFF:
    # $E000 MUST be a valid landing pad for execution falling through from $DFFF!
    a = Asm(0xE000)
    # Landing pad at $E000: mix $20 and return to the caller of `JSR $DFFC`.
    a.label("e000_land")
    a.imm(LDA_ZP, 0x20)
    a.imm(EOR_IMM, 0x5E)
    a.imm(STA_ZP, 0x20)
    a.emit(RTS)

    # Zero-page variables:
    # $10 = frame counter (incremented in NMI)
    # $11 = NMI flag
    # $20 = accumulated checksum from all PRG/RAM/register/border probes
    # $21 = total IRQ count
    # $22 = expected next IRQ mode (toggles repeat vs one-shot)
    # $23 = temp

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)  # inhibit APU frame IRQ so only VRC5 timer fires IRQ
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x4015)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.abs(STA_ABS, 0xD900)  # timer off
    a.abs(STA_ABS, 0xD800)  # ack IRQ
    # Clear ZP $00..$3F
    a.imm(LDX_IMM, 0x3F)
    a.label("clr_zp")
    a.emit(0x95, 0x00)  # STA $00,X
    a.emit(DEX)
    a.br(BPL, "clr_zp")

    # Wait 2 VBlanks
    for i in range(2):
        a.abs(BIT_ABS, 0x2002)
        a.label(f"vbl_{i}")
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, f"vbl_{i}")

    # Load a simple visible palette and a few tiles into CHR-RAM + nametable so pictures vary too.
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    for col in (0x0F, 0x16, 0x2A, 0x12, 0x0F, 0x21, 0x37, 0x15):
        a.imm(LDA_IMM, col)
        a.abs(STA_ABS, 0x2007)

    # Write solid tiles 1..3 in CHR-RAM bank 0 so background is non-blank.
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0xD500)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x10)
    a.abs(STA_ABS, 0x2006)
    for b in ([0xAA] * 8 + [0x55] * 8 + [0xFF] * 8 + [0x0F] * 8):
        a.imm(LDA_IMM, b)
        a.abs(STA_ABS, 0x2007)

    # Fill a row of nametable $2000 with tile 1 and 2, and QTRAM with 0x40/0xC0/0x00/0x01.
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0xDA00)
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDX_IMM, 0x40)
    a.label("fill_nt")
    a.emit(TXA)
    a.imm(AND_IMM, 0x03)
    a.abs(STA_ABS, 0x2007)
    a.emit(DEX)
    a.br(BNE, "fill_nt")

    # Copy RAM test routines into all 4 PRG-RAM banks (banks 0, 1, 8, 9):
    # - In banks 0 & 8 at offset $0FF0..$0FFF ($6FF0..$6FFF when mapped to $6000):
    #   runs a loop + writes RAM + walks straight across $6FFF -> $7000!
    # - In banks 1 & 9 (and 0 & 8!) at offset $0000..$0020 ($7000..$7020 when mapped to $7000):
    #   mixes bank tag into $20, writes $6010 and $7010, and executes RTS.
    # Also note when bank0 == bank1 (equal banks!), $6FF0 walks into $7000 of the SAME bank!
    a.abs_label(JSR, "install_ram_code")

    # Enable NMI + rendering + CPU IRQs.
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_IMM, CTRL_NMI)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(CLI)

    # ---- Main loop: runs once per NMI frame ----
    a.label("main_loop")
    a.imm(LDA_ZP, 0x11)
    a.br(BEQ, "main_loop")
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x11)
    a.imm(INC_ZP, 0x23)

    # 1. Switch all three PRG banks ($D200, $D300, $D400) using values both < $40 and >= $40.
    a.imm(LDA_ZP, 0x10)
    a.imm(AND_IMM, 0x07)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "prg_slot0_tbl")
    a.abs(STA_ABS, 0xD200)
    a.abs_label(LDA_ABSX, "prg_slot1_tbl")
    a.abs(STA_ABS, 0xD300)
    a.abs_label(LDA_ABSX, "prg_slot2_tbl")
    a.abs(STA_ABS, 0xD400)

    # Set character generator registers ($DB00/$DC00/$DD00) so $DC00/$DD00 vary each frame.
    a.imm(LDA_ZP, 0x10)
    a.imm(AND_IMM, 0x07)
    a.abs(STA_ABS, 0xDB00)
    a.imm(LDA_ZP, 0x10)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x22)
    a.abs(STA_ABS, 0xDC00)
    a.imm(LDA_ZP, 0x10)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x24)
    a.abs(STA_ABS, 0xDD00)

    # Call switchable bank stubs at $8000, $A000, $C000.
    a.abs(JSR, 0x8000)
    a.abs(JSR, 0xA000)
    a.abs(JSR, 0xC000)

    # 2. Walk across $CFFF -> $D000 and read $CFFF/$D000/$DC00/$DD00/$DFFF/$E000!
    a.abs(JSR, 0xCFF8)

    # 3. Walk straight across $DFFF -> $E000 (`JSR $DFFC` -> 4 NOPs -> `e000_land` -> RTS)!
    a.abs(JSR, 0xDFFC)

    # 4. Arm the VRC5 timer with short latches in the midst of blocks!
    #    Alternate between: repeat-on ($03), one-shot ($02), off ($00), ack-restart ($01).
    a.imm(LDA_ZP, 0x10)
    a.imm(AND_IMM, 0x07)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "irq_latch_lo_tbl")
    a.abs(STA_ABS, 0xD600)
    a.imm(LDA_IMM, 0xFF)
    a.abs(STA_ABS, 0xD700)
    a.abs_label(LDA_ABSX, "irq_ctl_tbl")
    a.imm(STA_ZP, 0x22)
    a.abs(STA_ABS, 0xD900)

    # Run a ROM block loop while short-latch timer ticks & fires IRQs mid-block!
    a.imm(LDY_IMM, 0x29)
    a.label("rom_busy")
    a.imm(LDA_ZP, 0x20)
    a.abs(EOR_ABS, 0x8123)
    a.abs(EOR_ABS, 0xA234)
    a.abs(EOR_ABS, 0xC345)
    a.imm(STA_ZP, 0x20)
    a.emit(DEY)
    a.br(BNE, "rom_busy")

    # 5. Exercise both 4 KiB PRG-RAM windows ($6000 via $D000, $7000 via $D100):
    #    Equal banks (0,0), (1,1), (8,8), (9,9) and different banks (0,1), (1,8), (8,9), (9,0).
    a.imm(LDA_ZP, 0x10)
    a.imm(AND_IMM, 0x07)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "ram_lo_tbl")
    a.abs(STA_ABS, 0xD000)
    a.abs_label(LDA_ABSX, "ram_hi_tbl")
    a.abs(STA_ABS, 0xD100)

    # Write distinct bytes to $6020 and $7020, then read both back and mix into $20.
    a.imm(LDA_ZP, 0x10)
    a.imm(EOR_IMM, 0x33)
    a.abs(STA_ABS, 0x6020)
    a.imm(EOR_IMM, 0xC5)
    a.abs(STA_ABS, 0x7020)
    a.imm(LDA_ZP, 0x20)
    a.abs(EOR_ABS, 0x6020)
    a.abs(EOR_ABS, 0x7020)
    a.imm(STA_ZP, 0x20)

    # Execute code in PRG-RAM walking across the $6FFF -> $7000 border (with IRQs still active)!
    a.abs(JSR, 0x6FF0)

    # Also turn timer off mid-frame on odd frames, and re-arm briefly on even frames.
    a.imm(LDA_ZP, 0x10)
    a.imm(AND_IMM, 0x01)
    a.br(BNE, "timer_off_now")
    a.imm(LDA_IMM, 0xE8)
    a.abs(STA_ABS, 0xD600)
    a.imm(LDA_IMM, 0x02)  # one-shot 24 cycles
    a.abs(STA_ABS, 0xD900)
    a.imm(LDY_IMM, 0x11)
    a.label("ram_wait_irq")
    a.abs(LDA_ABS, 0x6020)
    a.abs(EOR_ABS, 0x7020)
    a.imm(EOR_ZP, 0x20)
    a.imm(STA_ZP, 0x20)
    a.emit(DEY)
    a.br(BNE, "ram_wait_irq")
    a.abs_label(JMP_ABS, "main_loop")

    a.label("timer_off_now")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0xD900)
    a.abs(STA_ABS, 0xD800)
    a.abs_label(JMP_ABS, "main_loop")

    # ---- Install RAM code into all 4 banks (0, 1, 8, 9) ----
    # At offset $0FF0..$0FFF (mapped at $6FF0..$6FFF):
    #   LDY #$06; loop: INC $6030; DEY; BNE loop; NOPs to $7000!
    # At offset $0000..$0011 (mapped at $7000..$7011):
    #   LDA $20; EOR #<bank_tag>; EOR $6030; STA $7030; STA $20; RTS
    ram_low_stub = bytes([
        LDY_IMM, 0x06,          # $6FF0..$6FF1
        0xEE, 0x30, 0x60,       # $6FF2..$6FF4: INC $6030
        DEY,                    # $6FF5
        BNE, 0xFA,              # $6FF6..$6FF7: back -6 to $6FF2
        NOP, NOP, NOP, NOP,     # $6FF8..$6FFB
        NOP, NOP, NOP, NOP,     # $6FFC..$6FFF -> walks directly into $7000!
    ])
    assert len(ram_low_stub) == 16

    a.label("install_ram_code")
    for bank, tag in ((0x00, 0x11), (0x01, 0x22), (0x08, 0x44), (0x09, 0x88)):
        a.imm(LDA_IMM, bank)
        a.abs(STA_ABS, 0xD000)
        a.abs(STA_ABS, 0xD100)
        # Copy 16-byte $6FF0 stub
        a.imm(LDX_IMM, 0x00)
        a.label(f"cp_lo_{bank}")
        a.abs_label(LDA_ABSX, "ram_low_bytes")
        a.abs(STA_ABSX, 0x6FF0)
        a.emit(INX)
        a.imm(CPX_IMM, 16)
        a.br(BNE, f"cp_lo_{bank}")
        # Emit $7000 landing stub with unique bank tag
        hi_stub = bytes([
            LDA_ZP, 0x20,
            EOR_IMM, tag,
            EOR_ABS, 0x30, 0x60,
            STA_ABS, 0x30, 0x70,
            STA_ZP, 0x20,
            RTS,
        ])
        for i, b in enumerate(hi_stub):
            a.imm(LDA_IMM, b)
            a.abs(STA_ABS, 0x7000 + i)
    a.emit(RTS)

    # ---- NMI handler ----
    a.label("nmi")
    a.emit(PHA)
    a.imm(INC_ZP, 0x10)
    a.imm(LDA_IMM, 0x01)
    a.imm(STA_ZP, 0x11)
    # Slightly change fine scroll each frame so picture hashes differ across frames.
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_ZP, 0x10)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.emit(PLA)
    a.emit(RTI)

    # ---- IRQ handler ----
    a.label("irq")
    a.emit(PHA)
    a.imm(INC_ZP, 0x21)
    # Acknowledge via $D800 (keeps running iff bit 0 of $D900 was set).
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0xD800)
    # After 4 IRQs in a burst, stop repeat mode so the main loop makes progress.
    a.imm(LDA_ZP, 0x21)
    a.imm(AND_IMM, 0x03)
    a.br(BNE, "irq_done")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0xD900)
    a.label("irq_done")
    a.emit(PLA)
    a.emit(RTI)

    # ---- Data tables ----
    a.label("ram_low_bytes")
    a.emit(*ram_low_stub)
    # Mix values < $40 (adapter 0..15) and >= $40 (game 16..79) across all 3 slots!
    a.label("prg_slot0_tbl")
    a.emit(0x00, 0x40, 0x05, 0x45, 0x0F, 0x7E, 0x3F, 0xC1)
    a.label("prg_slot1_tbl")
    a.emit(0x41, 0x01, 0x4A, 0x0A, 0x7D, 0x0E, 0x80, 0x3E)
    a.label("prg_slot2_tbl")
    a.emit(0x02, 0x42, 0x0B, 0x55, 0x3C, 0x7C, 0x00, 0x60)
    # RAM banks: equal pairs (0,0), (1,1), (8,8), (9,9) and distinct pairs (0,1), (1,8), (8,9), (9,0).
    a.label("ram_lo_tbl")
    a.emit(0x00, 0x01, 0x08, 0x09, 0x00, 0x01, 0x08, 0x09)
    a.label("ram_hi_tbl")
    a.emit(0x00, 0x01, 0x08, 0x09, 0x01, 0x08, 0x09, 0x00)
    # Short IRQ latches (from $FFF4 = 12 cycles up to $FF80 = 128 cycles) and control bytes.
    a.label("irq_latch_lo_tbl")
    a.emit(0xF4, 0xE0, 0xD0, 0xF0, 0xC0, 0xE8, 0x80, 0xF8)
    a.label("irq_ctl_tbl")
    a.emit(0x03, 0x02, 0x00, 0x03, 0x01, 0x02, 0x03, 0x00)

    linked = a.link()
    assert len(linked) <= 0x1FFA, f"fixed bank code too large: {len(linked)}"
    fixed = 79 * 8192
    prg[fixed : fixed + len(linked)] = linked
    nmi_addr = a.labels["nmi"]
    reset_addr = a.labels["reset"]
    irq_addr = a.labels["irq"]
    prg[fixed + 0x1FFA : fixed + 0x2000] = bytes([
        nmi_addr & 0xFF, nmi_addr >> 8,
        reset_addr & 0xFF, reset_addr >> 8,
        irq_addr & 0xFF, irq_addr >> 8,
    ])
    pictures = rng.randbytes(0x20000)
    return _vrc5_image(bytes(prg), pictures)


def build_picture_rom(seed=5472):
    """Build a Mapper 547 ROM exercising `tiles547` and PPU/QTRAM rendering:
    - QTRAM bits 6 and 7 (CHR-RAM bank 0/1, character ROM plane1=0x00 and plane1=0xFF).
    - All 8 fine Y scroll rows (0..7) and coarse Y rows 29, 30, and 31 (via `$2006` v writes).
    - Both mirrorings (`$DA00` bit 1 = 0 vertical, 1 horizontal).
    - `$2007` writes to nametables with QTRAM selected (`$DA00` bit 0 = 1) in VBlank.
    - Sprites in both pattern halves (8x8 `$0000`/`$1000`, and 8x16 mixing even & odd tiles),
      with `$D500` plain CHR-RAM bank switched between 0 and 1.
    """
    rng = random.Random(seed)
    # 80 banks of 8 KiB (standard Q-Ta PRG layout).
    prg = bytearray(rng.getrandbits(8) for _ in range(80 * 8192))

    # Schedule of 16 frames: (ctrl, da00_mirror, d500_bank, v_hi, v_lo, fine_x, qtram_delta)
    # v layout (15-bit PPU address): yyy NN YYYYY XXXXX
    #   v_hi = (fine_y << 4) | (nt << 2) | (coarse_y >> 3)
    #   v_lo = ((coarse_y & 7) << 5) | coarse_x
    def v_pair(nt, coarse_y, coarse_x, fine_y):
        v = ((fine_y & 7) << 12) | ((nt & 3) << 10) | ((coarse_y & 31) << 5) | (coarse_x & 31)
        return (v >> 8) & 0xFF, v & 0xFF

    schedule = [
        # Fine Y = 0..7 across coarse Y = 0, 14, 28, 29, 30, 31, both mirrorings, all sprite modes!
        (CTRL_NMI,                         0x00, 0, *v_pair(0, 29, 0,  0), 0, 0x00),  # row 29, fine 0, V, 8x8 spr $0000
        (CTRL_NMI | CTRL_SPR_HI,           0x00, 1, *v_pair(0, 30, 1,  1), 1, 0x01),  # row 30, fine 1, V, 8x8 spr $1000
        (CTRL_NMI | CTRL_BG_HI,            0x02, 0, *v_pair(1, 31, 2,  2), 2, 0x40),  # row 31, fine 2, H, BG $1000
        (CTRL_NMI | CTRL_TALL,             0x02, 1, *v_pair(2, 29, 3,  3), 3, 0xC0),  # row 29, fine 3, H, 8x16 sprites
        (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 0x00, 0, *v_pair(3, 30, 7, 4), 4, 0x41),  # row 30, fine 4, V, 8x16 + BG $1000
        (CTRL_NMI | CTRL_SPR_HI | CTRL_BG_HI, 0x02, 1, *v_pair(0, 31, 15, 5), 5, 0xC1),  # row 31, fine 5, H, both hi
        (CTRL_NMI,                         0x02, 1, *v_pair(1, 29, 31, 6), 6, 0x00),  # row 29, fine 6, H, coarse_x=31 wrap
        (CTRL_NMI | CTRL_TALL,             0x00, 0, *v_pair(2, 30, 16, 7), 7, 0x81),  # row 30, fine 7, V, 8x16
        # Second sweep covering row 31 at fine 0/7, row 0/28 at fine 3/6, both mirrorings & CHR banks.
        (CTRL_NMI | CTRL_SPR_HI,           0x02, 0, *v_pair(3, 31, 0,  0), 0, 0x42),
        (CTRL_NMI | CTRL_TALL | CTRL_BG_HI, 0x00, 1, *v_pair(0, 31, 5, 7), 3, 0xC2),
        (CTRL_NMI,                         0x00, 1, *v_pair(1, 28, 4,  2), 5, 0x01),
        (CTRL_NMI | CTRL_TALL,             0x02, 0, *v_pair(2, 29, 12, 5), 1, 0x43),
        (CTRL_NMI | CTRL_BG_HI | CTRL_SPR_HI, 0x00, 0, *v_pair(0, 0, 8, 1), 2, 0xC3),
        (CTRL_NMI | CTRL_TALL,             0x02, 1, *v_pair(3, 30, 20, 4), 6, 0x00),
        (CTRL_NMI | CTRL_SPR_HI,           0x00, 1, *v_pair(1, 31, 25, 6), 4, 0x44),
        (CTRL_NMI | CTRL_BG_HI,            0x02, 0, *v_pair(2, 29, 30, 3), 7, 0xC4),
    ]
    n_sched = len(schedule)

    # Build 256-byte OAM page with 20 sprites mixing even & odd tile numbers across scanlines 8..216
    # so 8x16 sprites fetch from BOTH $0000 and $1000 halves and 8x8 sprites test both halves too.
    oam = bytearray([0xFF] * 256)
    for i in range(20):
        y = 8 + (i // 4) * 40 + (i % 4) * 4
        tile = (i * 3) & 0x3F  # mixes even and odd tiles!
        attr = (i & 0x03) | (0x40 if i % 3 == 0 else 0) | (0x80 if i % 5 == 0 else 0)
        x = 12 + (i % 4) * 56 + (i // 4) * 6
        oam[4 * i : 4 * i + 4] = bytes([y, tile, attr, x])

    a = Asm(0xE000)
    # ZP: $00 = frame count, $01 = schedule index, $02 = temp, $03 = temp2

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.abs(STA_ABS, 0xD900)
    a.imm(STA_ZP, 0x00)
    a.imm(STA_ZP, 0x01)

    for i in range(2):
        a.abs(BIT_ABS, 0x2002)
        a.label(f"vbl_{i}")
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, f"vbl_{i}")

    # Load palettes (background + sprites, 32 distinct colors).
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    pal = [
        0x0F, 0x16, 0x2A, 0x12,  0x0F, 0x21, 0x37, 0x15,
        0x0F, 0x19, 0x28, 0x30,  0x0F, 0x14, 0x24, 0x34,
        0x0F, 0x26, 0x1A, 0x31,  0x0F, 0x11, 0x2C, 0x38,
        0x0F, 0x17, 0x27, 0x3C,  0x0F, 0x13, 0x23, 0x33,
    ]
    for col in pal:
        a.imm(LDA_IMM, col)
        a.abs(STA_ABS, 0x2007)

    # Populate both 4 KiB banks of CHR-RAM ($0000-$0FFF via $D500=0 and $D500=1; $1000-$1FFF is bank 1).
    # Fill 64 tiles (1 KiB) in bank 0 and 64 tiles in bank 1 with distinct patterns so every bank/half differs.
    for bank, xor_mask in ((0, 0x33), (1, 0xC5)):
        a.imm(LDA_IMM, bank)
        a.abs(STA_ABS, 0xD500)
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDY_IMM, 0x04)  # 4 x 256 = 1024 bytes (64 tiles)
        a.label(f"chr_outer_{bank}")
        a.imm(LDX_IMM, 0x00)
        a.label(f"chr_inner_{bank}")
        a.emit(TXA)
        a.imm(EOR_IMM, xor_mask)
        a.abs(STA_ABS, 0x2007)
        a.emit(INX)
        a.br(BNE, f"chr_inner_{bank}")
        a.emit(DEY)
        a.br(BNE, f"chr_outer_{bank}")

    # Fill 2048 bytes of CIRAM ($2000-$27FF) with tile numbers + attributes.
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0xDA00)
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x08)
    a.label("nt_outer")
    a.imm(LDX_IMM, 0x00)
    a.label("nt_inner")
    a.emit(TXA)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x07)
    a.imm(AND_IMM, 0x3F)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "nt_inner")
    a.emit(DEY)
    a.br(BNE, "nt_outer")

    # Fill 2048 bytes of QTRAM ($2000-$27FF with $DA00 = 0x01) cycling bits 6, 7, and 0.
    a.imm(LDA_IMM, 0x01)
    a.abs(STA_ABS, 0xDA00)
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x08)
    a.imm(STA_ZP, 0x02)
    a.label("qt_outer")
    a.imm(LDX_IMM, 0x00)
    a.label("qt_inner")
    a.emit(TXA)
    a.imm(AND_IMM, 0x07)
    a.emit(TAY)
    a.abs_label(LDA_ABSY, "qt_pattern_tbl")
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "qt_inner")
    a.imm(DEC_ZP, 0x02)
    a.br(BNE, "qt_outer")

    # Copy OAM page to $0200 and upload via OAM DMA.
    a.imm(LDX_IMM, 0x00)
    a.label("cp_oam")
    a.abs_label(LDA_ABSX, "oam_data")
    a.abs(STA_ABSX, 0x0200)
    a.emit(INX)
    a.br(BNE, "cp_oam")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2003)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    # Turn on NMI & rendering.
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_IMM, CTRL_NMI)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.label("idle")
    a.abs_label(JMP_ABS, "idle")

    # ---- NMI handler: applies each scheduled frame configuration cleanly in VBlank ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.imm(INC_ZP, 0x00)
    a.imm(LDX_ZP, 0x01)

    # Write $2007 into nametable with QTRAM selected (`$DA00` = mirror | 1) to update 4 QTRAM bytes each frame!
    a.abs_label(LDA_ABSX, "tbl_mirror")
    a.imm(ORA_IMM, 0x01)
    a.abs(STA_ABS, 0xDA00)
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_IMM, 0x23)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0xA0)  # row 29 ($23A0)
    a.abs(STA_ABS, 0x2006)
    a.abs_label(LDA_ABSX, "tbl_qt")
    a.abs(STA_ABS, 0x2007)
    a.imm(EOR_IMM, 0xC1)
    a.abs(STA_ABS, 0x2007)
    a.imm(EOR_IMM, 0x41)
    a.abs(STA_ABS, 0x2007)
    a.imm(EOR_IMM, 0x80)
    a.abs(STA_ABS, 0x2007)

    # Also update 2 bytes of CIRAM (`$DA00` = mirror) at row 30 ($23C0) to exercise attribute-range reads.
    a.abs_label(LDA_ABSX, "tbl_mirror")
    a.abs(STA_ABS, 0xDA00)
    a.imm(LDA_IMM, 0x23)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0xC0)
    a.abs(STA_ABS, 0x2006)
    a.emit(TXA)
    a.imm(ORA_IMM, 0x10)
    a.abs(STA_ABS, 0x2007)
    a.imm(EOR_IMM, 0x25)
    a.abs(STA_ABS, 0x2007)

    # Set sprite CHR-RAM bank ($D500).
    a.abs_label(LDA_ABSX, "tbl_d500")
    a.abs(STA_ABS, 0xD500)

    # Set PPUCTRL ($2000) and full 15-bit `v` / `t` + fine X via the 4-write `$2006/$2005/$2005/$2006`
    # sequence so all 8 fine Y rows (0..7) and coarse Y rows 29, 30, 31 are all reached cleanly.
    a.abs_label(LDA_ABSX, "tbl_ctrl")
    a.abs(STA_ABS, 0x2000)
    a.abs(BIT_ABS, 0x2002)
    a.abs_label(LDA_ABSX, "tbl_w1")
    a.abs(STA_ABS, 0x2006)
    a.abs_label(LDA_ABSX, "tbl_w2")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_w3")
    a.abs(STA_ABS, 0x2005)
    a.abs_label(LDA_ABSX, "tbl_w4")
    a.abs(STA_ABS, 0x2006)

    # Advance schedule index mod n_sched.
    a.emit(INX)
    a.imm(CPX_IMM, n_sched)
    a.br(BCC, "idx_ok")
    a.imm(LDX_IMM, 0x00)
    a.label("idx_ok")
    a.imm(STX_ZP, 0x01)

    a.emit(PLA, TAY, PLA, TAX, PLA)
    a.emit(RTI)

    a.label("irq")
    a.emit(RTI)

    # ---- Tables ----
    a.label("qt_pattern_tbl")
    a.emit(0x00, 0x01, 0x45, 0xCA, 0x40, 0xC1, 0x01, 0x00)
    a.label("oam_data")
    a.emit(*oam)

    a.label("tbl_ctrl")
    for row in schedule:
        a.emit(row[0])
    a.label("tbl_mirror")
    for row in schedule:
        a.emit(row[1])
    a.label("tbl_d500")
    for row in schedule:
        a.emit(row[2])
    a.label("tbl_qt")
    for row in schedule:
        a.emit(row[6])

    # Precompute the 4-write `$2006/$2005/$2005/$2006` values for exact (nt, coarse_y, coarse_x, fine_y, fine_x)!
    w1, w2, w3, w4 = [], [], [], []
    for row in schedule:
        v = (row[3] << 8) | row[4]
        nt = (v >> 10) & 3
        coarse_y = (v >> 5) & 31
        coarse_x = v & 31
        fine_y = (v >> 12) & 7
        fine_x = row[5] & 7
        w1.append(nt << 2)
        w2.append(((coarse_y << 3) | fine_y) & 0xFF)
        w3.append(((coarse_x << 3) | fine_x) & 0xFF)
        w4.append(((coarse_y & 7) << 5) | coarse_x)

    for name, vals in (("tbl_w1", w1), ("tbl_w2", w2), ("tbl_w3", w3), ("tbl_w4", w4)):
        a.label(name)
        a.emit(*vals)

    linked = a.link()
    assert len(linked) <= 0x1FFA, f"picture ROM code too large: {len(linked)}"
    fixed = 79 * 8192
    prg[fixed : fixed + len(linked)] = linked
    nmi_addr = a.labels["nmi"]
    reset_addr = a.labels["reset"]
    irq_addr = a.labels["irq"]
    prg[fixed + 0x1FFA : fixed + 0x2000] = bytes([
        nmi_addr & 0xFF, nmi_addr >> 8,
        reset_addr & 0xFF, reset_addr >> 8,
        irq_addr & 0xFF, irq_addr >> 8,
    ])
    pictures = rng.randbytes(0x20000)
    return _vrc5_image(bytes(prg), pictures)


class TestVrc5Blocks(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.dir.cleanup()

    def _path(self, name):
        return os.path.join(self.dir.name, name)

    def _check_both(self, rom, name, frames, region):
        rom_path = self._path(f"{name}.nes")
        with open(rom_path, "wb") as f:
            f.write(rom)
        blk_state = self._path(f"{name}.blk.state")
        cyc_state = self._path(f"{name}.cyc.state")
        blk_wav = self._path(f"{name}.blk.wav")
        cyc_wav = self._path(f"{name}.cyc.wav")
        cov_path = self._path(f"{name}.cov")
        common = ["--region", region, "--frames", str(frames), "--hash-every", "1"]
        blk = ratnes("run", rom_path, "--save-state", blk_state, "--wav", blk_wav, *common)
        self.assertEqual(blk.returncode, 0, blk.stderr)
        cyc = ratnes("run", rom_path, "--save-state", cyc_state, "--wav", cyc_wav,
                     "--coverage", cov_path, *common)
        self.assertEqual(cyc.returncode, 0, cyc.stderr)
        self.assertEqual(blk.stdout, cyc.stdout, f"{name} ({region}): frame hashes differ")
        pictures = {part for part in blk.stdout.split() if part.startswith(b"sha256=")}
        self.assertGreater(len(pictures), 3, f"{name} ({region}): picture did not vary")
        with open(blk_state, "rb") as f1, open(cyc_state, "rb") as f2:
            s_blk, s_cyc = f1.read(), f2.read()
        self.assertEqual(s_blk, s_cyc, f"{name} ({region}): savestate differs")
        with open(blk_wav, "rb") as f1, open(cyc_wav, "rb") as f2:
            self.assertEqual(f1.read(), f2.read(), f"{name} ({region}): audio differs")
        return _extract_ram(s_blk)

    def test_prg_ram_borders_and_timer(self):
        """PRG banks below/above $40, $CFFF/$D000/$DC00/$DD00/$E000 borders, equal & distinct
        4 KiB RAM windows, code execution across $6FFF->$7000, and short-latch timer IRQs."""
        rom = build_prg_ram_timer_rom()
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                ram = self._check_both(rom, f"vrc5_prg_ram_{region}", 14, region)
                dump = ram[0x10:0x30].hex()
                self.assertGreaterEqual(ram[0x10], 8, f"{region}: NMI count too low ({ram[0x10]}) [{dump}]")
                self.assertGreaterEqual(ram[0x23], 8, f"{region}: main loop iterations too low ({ram[0x23]}) [{dump}]")
                self.assertNotEqual(ram[0x20], 0, f"{region}: PRG/RAM/border checksum stayed 0 [{dump}]")
                self.assertGreaterEqual(ram[0x21], 8, f"{region}: timer IRQ count too low ({ram[0x21]}) [{dump}]")

    def test_picture_scroll_qtram_and_sprites(self):
        """QTRAM bits 6 & 7 + CHR bank, all 8 fine Y rows, nametable rows 29/30/31,
        both mirrorings, $2007 QTRAM writes, and sprites in both halves & 8x16."""
        rom = build_picture_rom()
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                ram = self._check_both(rom, f"vrc5_pic_{region}", 24, region)
                self.assertGreaterEqual(ram[0x00], 16, f"{region}: NMI count too low ({ram[0x00]})")


if __name__ == "__main__":
    unittest.main()
