"""Fast-path vs single-cycle equivalence for mid-line pieces while PPU A12 turns
(`clocks::line_part`, `strip::drawn`, `lag::one_by_one`).

Exercises blocks (`quick`) against single cycles (`--coverage`) over synthetic ROMs covering:
- Mid-line register writes (`$2000` BG pattern-table bit 4 toggles `$0000 <-> $1000`, `$2001`
  emphasis/mask, `$2005` fine-X scroll, CHR bank and mirroring writes) swept across every CPU
  cycle offset so pieces begin and end at every one of the 8 dots of a tile (`phase = 0..7`),
  for both short (`16..79` dots) and long (`80..256` dots) pieces.
- Background in the upper half (`$1000`), in the lower half (`$0000`), and switched between them
  in the middle of a line—including `$0000 -> $1000` right after 14–16 low-A12 CPU cycles at
  tile phases 5, 6, and 7 (where RAMBO-1's M2-sampled filter can see 0 CPU cycles in the first
  high fragment).
- Boards: MMC3 (SharpB and Alt), TxSROM (mapper 118, MMC3 hosting nametables), RAMBO-1 (mapper 64)
  and mapper 158 in both PPU-A12 and CPU-cycle IRQ modes.
- IRQ latch values: 0, 1, and 7 (plus IRQ off and mid-line reload).
- Regions: NTSC, PAL, and Dendy.

Compares every frame's picture hash, canonical console savestate, audio output, and in-RAM IRQ
cycle/count log.

References:
- https://www.nesdev.org/wiki/PPU_rendering#Cycles_1-256
- https://www.nesdev.org/wiki/MMC3#IRQ_Specifics
- https://www.nesdev.org/wiki/INES_Mapper_118
- https://www.nesdev.org/wiki/RAMBO-1
- https://www.nesdev.org/wiki/INES_Mapper_158
"""
import os
import random
import tempfile
import unittest

from cart_helpers import nes2
from harness import ratnes


def _tagged_chr(size, seed):
    """Pattern ROM of `size` bytes where every 1 KiB bank has distinct non-zero patterns and
    tiles 0..1 of every 4 KiB half are solid $FF so sprite 0 reliably hits."""
    rng = random.Random(seed)
    banks = size // 1024
    out = bytearray(size)
    base = rng.getrandbits(8 * 1024).to_bytes(1024, "little")
    for bank in range(banks):
        lo = ((bank * 59 + 23) ^ ((bank >> 3) * 37)) & 0xFF
        hi = ((bank * 101 + 13) ^ ((bank >> 5) * 71)) & 0xFF
        off = bank * 1024
        for i in range(1024):
            val = base[(i + bank * 11) & 1023] ^ (lo if (i & 1) == 0 else hi)
            out[off + i] = val | 0x82
        if (bank & 3) == 0:
            for i in range(32):
                out[off + i] = 0xFF
    return bytes(out)


class Asm:
    """Minimal 6502 assembler with labels and data tables."""

    def __init__(self, base=0xE000):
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
AND_IMM, ORA_IMM, EOR_IMM, CMP_IMM, CPX_IMM = 0x29, 0x09, 0x49, 0xC9, 0xE0
TAX, TXA, TAY, TYA, TXS = 0xAA, 0x8A, 0xA8, 0x98, 0x9A
INX, DEX, DEY, NOP = 0xE8, 0xCA, 0x88, 0xEA
PHA, PLA, SEI, CLI, CLD = 0x48, 0x68, 0x78, 0x58, 0xD8
JMP_ABS, JSR, RTS, RTI = 0x4C, 0x20, 0x60, 0x40
BPL, BNE, BEQ, BCC = 0x10, 0xD0, 0xF0, 0x90


def _compare(rom, frames, region="ntsc", min_distinct=3):
    """Runs `rom` with blocks and `--coverage` (single cycles) and asserts identical frame hashes,
    canonical savestates, and audio."""
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "test.nes")
        with open(path, "wb") as f:
            f.write(rom)
        fast_state = os.path.join(tmp, "fast.state")
        slow_state = os.path.join(tmp, "slow.state")
        fast_wav = os.path.join(tmp, "fast.wav")
        slow_wav = os.path.join(tmp, "slow.wav")
        cov_file = os.path.join(tmp, "cov.txt")
        fast = ratnes(
            "run", path, "--frames", str(frames), "--region", region,
            "--hash-every", "1", "--save-state", fast_state, "--wav", fast_wav,
        )
        if fast.returncode != 0:
            raise AssertionError(f"fast run failed ({region}, rc={fast.returncode}): {fast.stderr}")
        slow = ratnes(
            "run", path, "--frames", str(frames), "--region", region,
            "--coverage", cov_file, "--hash-every", "1",
            "--save-state", slow_state, "--wav", slow_wav,
        )
        if slow.returncode != 0:
            raise AssertionError(f"slow run failed ({region}, rc={slow.returncode}): {slow.stderr}")
        if fast.stdout != slow.stdout:
            fl = fast.stdout.splitlines()
            sl = slow.stdout.splitlines()
            first = next((i for i, (a, b) in enumerate(zip(fl, sl)) if a != b), min(len(fl), len(sl)))
            raise AssertionError(
                f"frame hashes differ ({region}, first diff line {first}):\n"
                f"fast: {fl[first] if first < len(fl) else '<eof>'}\n"
                f"slow: {sl[first] if first < len(sl) else '<eof>'}"
            )
        with open(fast_state, "rb") as f:
            fs = f.read()
        with open(slow_state, "rb") as f:
            ss = f.read()
        if fs != ss:
            raise AssertionError(f"final savestates differ ({region}, fast={len(fs)}B slow={len(ss)}B)")
        with open(fast_wav, "rb") as f:
            fw = f.read()
        with open(slow_wav, "rb") as f:
            sw = f.read()
        if fw != sw:
            raise AssertionError(f"audio differs ({region}, fast={len(fw)}B slow={len(sw)}B)")
        pictures = {part for part in fast.stdout.split() if part.startswith(b"sha256=")}
        if len(pictures) < min_distinct:
            raise AssertionError(
                f"expected at least {min_distinct} distinct frames, got {len(pictures)} ({region})"
            )


def build_high_pieces_rom(
    *,
    mapper,
    submapper=0,
    rambo=False,
    cycle_mode=False,
    schedule=None,
    seed=901,
):
    """Builds a synthetic MMC3/TxSROM (mappers 4, 118) or RAMBO-1 (mappers 64, 158) ROM that
    performs dense mid-line register writes across many scanlines per frame, sweeping start and
    end delays over all 8 tile phases (`0..7`) and toggling BG pattern table `$0000 <-> $1000`.

    `schedule` is a list of tuples:
      (ctrl_start, latch, irq_on, bg_mid_xor, fine_delay_mod, piece_gap, chr_bank_a, chr_bank_b)
    - `ctrl_start`: initial PPUCTRL value (bit 4 selects `$0000` vs `$1000` BG, bit 3 sprites,
      bit 5 8x8 vs 8x16).
    - `latch`: IRQ latch value (0, 1, 7, ...).
    - `irq_on`: 1 to enable IRQs (`$E001` + `CLI`), 0 to disable (`$E000`).
    - `bg_mid_xor`: XOR mask applied to `$2000` mid-line (e.g. `0x10` toggles BG half mid-line,
      `0x00` keeps BG half fixed).
    - `fine_delay_mod`: 0..15 additional CPU cycles before the first mid-line write (hits every
      tile phase `0..7` across frames and regions).
    - `piece_gap`: 0 = short gap (~24 dots), 1 = medium gap (~54 dots), 2 = long gap (~114 dots),
      3 = phase-5/6/7 stress (~14-16 low-A12 CPU cycles then `$0000 -> $1000` switch).
    - `chr_bank_a`, `chr_bank_b`: CHR bank values swapped mid-line (bit 7 also toggles TxSROM /
      mapper 158 CIRAM A10 nametable mirroring).
    """
    if schedule is None:
        schedule = []

    a = Asm(0xE000)

    # Zero-page variables.
    ZP_NMI = 0x00
    ZP_IDX = 0x01
    ZP_CTRL = 0x02
    ZP_XOR = 0x03
    ZP_DELAY = 0x04
    ZP_GAP = 0x05
    ZP_BANK_A = 0x06
    ZP_BANK_B = 0x07
    ZP_IRQ_CNT = 0x08
    ZP_LINE_CNT = 0x09
    ZP_TMP = 0x0A
    ZP_LOG_PTR = 0x0B

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.abs(STA_ABS, 0xE000)  # disable IRQ

    # Clear zero page and log area $0300..$03FF.
    a.imm(LDX_IMM, 0x00)
    a.label("clr")
    a.emit(0x95, 0x00)  # STA $00,X
    a.abs(STA_ABSX, 0x0300)
    a.emit(INX)
    a.br(BNE, "clr")

    # Wait two vblanks.
    for lbl in ("vb1", "vb2"):
        a.label(lbl)
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, lbl)

    # Configure initial CHR banks across all 6 registers.
    for reg, val in ((0, 0x00), (1, 0x04), (2, 0x08), (3, 0x09), (4, 0x0A), (5, 0x0B)):
        a.imm(LDA_IMM, reg)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_IMM, val)
        a.abs(STA_ABS, 0x8001)
    if rambo:
        # Also set R8/R9 (extra 1 KiB regs in K=1 mode) for completeness.
        for reg, val in ((8, 0x02), (9, 0x06)):
            a.imm(LDA_IMM, reg)
            a.abs(STA_ABS, 0x8000)
            a.imm(LDA_IMM, val)
            a.abs(STA_ABS, 0x8001)

    # Palette.
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    pal = [
        0x0F, 0x01, 0x11, 0x21, 0x0F, 0x06, 0x16, 0x26,
        0x0F, 0x0A, 0x1A, 0x2A, 0x0F, 0x04, 0x14, 0x24,
        0x0F, 0x12, 0x22, 0x30, 0x0F, 0x15, 0x25, 0x35,
        0x0F, 0x19, 0x29, 0x39, 0x0F, 0x1C, 0x2C, 0x3C,
    ]
    for c in pal:
        a.imm(LDA_IMM, c)
        a.abs(STA_ABS, 0x2007)

    # Fill both nametables ($2000..$27FF) with varied tiles & attributes; top 4 rows use tile 0
    # (solid $FF) so sprite 0 at Y=16 always hits reliably.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x08)  # 8 pages = 2048 bytes
    a.imm(LDX_IMM, 0x00)
    a.label("nt_loop")
    a.emit(TYA)
    a.imm(CMP_IMM, 0x08)
    a.br(BNE, "nt_varied")
    a.imm(LDA_IMM, 0x00)  # solid tile 0 on first 8 rows of NT0
    a.br(BEQ, "nt_store")
    a.label("nt_varied")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x5A)
    a.label("nt_store")
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "nt_loop")
    a.emit(DEY)
    a.br(BNE, "nt_loop")

    # Populate OAM in $0200: sprite 0 at (16, 15) tile 0 (hits at scanline 16), plus 10 more
    # sprites distributed across scanlines 30..180 with mixed odd/even tiles.
    a.imm(LDX_IMM, 0x00)
    a.imm(LDA_IMM, 0xF8)
    a.label("oam_clr")
    a.abs(STA_ABSX, 0x0200)
    a.emit(INX)
    a.br(BNE, "oam_clr")
    sprites = [
        (15, 0x00, 0x00, 16),   # sprite 0: hits on scanline 16
        (40, 0x01, 0x01, 32),
        (40, 0x02, 0x02, 64),
        (72, 0x03, 0x03, 48),
        (72, 0x04, 0x00, 96),
        (104, 0x05, 0x01, 80),
        (104, 0x06, 0x02, 128),
        (136, 0x07, 0x03, 112),
        (168, 0x09, 0x00, 144),
    ]
    for i, (sy, st, sa, sx) in enumerate(sprites):
        for off, val in enumerate((sy, st, sa, sx)):
            a.imm(LDA_IMM, val)
            a.abs(STA_ABS, 0x0200 + i * 4 + off)

    # Enable NMI and rendering; start main loop.
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.label("main")
    a.emit(LDA_ZP, ZP_NMI)
    a.label("wait_nmi")
    a.emit(0xC5, ZP_NMI)  # CMP ZP_NMI
    a.br(BEQ, "wait_nmi")

    # Wait for sprite 0 clear (end of VBlank) then sprite 0 hit (scanline 16, around dot ~24).
    a.label("wait_s0_clr")
    a.abs(BIT_ABS, 0x2002)
    a.emit(0x70, 0xFB)  # BVS wait_s0_clr (-5)
    a.label("wait_s0_set")
    a.abs(BIT_ABS, 0x2002)
    a.emit(0x50, 0xFB)  # BVC wait_s0_set (-5)

    # Fine variable delay (0..15 extra CPU cycles) so mid-line writes land on every tile phase!
    a.emit(LDX_ZP, ZP_DELAY)
    a.br(BEQ, "delay_done")
    a.label("delay_loop")
    a.emit(DEX)
    a.br(BNE, "delay_loop")  # 5 cycles per step (or 4 last) -> sweeps mod-8 dots cleanly!
    a.label("delay_done")

    # Perform 10 rounds of mid-line register writes across visible scanlines.
    a.imm(LDA_IMM, 10)
    a.emit(STA_ZP, ZP_LINE_CNT)

    a.label("line_loop")
    # Toggle BG pattern half (`ZP_XOR`) and write `$2000`.
    a.emit(LDA_ZP, ZP_CTRL)
    a.emit(0x45, ZP_XOR)  # EOR ZP_XOR
    a.emit(STA_ZP, ZP_CTRL)
    a.abs(STA_ABS, 0x2000)

    # Branch by gap mode (`ZP_GAP`):
    # 0 = short (~12 CPU cycles = ~36 PPU dots -> piece of ~36 dots, < LOOKS)
    # 1 = medium (~20 CPU cycles = ~60 PPU dots -> piece of ~60 dots, < LOOKS)
    # 2 = long (~38 CPU cycles = ~114 PPU dots -> piece of ~114 dots, >= LOOKS)
    # 3 = phase-5/6/7 stress: stay in current half for 16 CPU cycles (48 dots), then toggle `$2000`
    #     back and forth with 1-cycle-varying delays!
    a.emit(LDA_ZP, ZP_GAP)
    a.br(BEQ, "gap_short")
    a.imm(CMP_IMM, 1)
    a.br(BEQ, "gap_med")
    a.imm(CMP_IMM, 2)
    a.br(BEQ, "gap_long")

    # Gap 3: low-to-high stress (force BG=$0000 for 18 CPU cycles so RAMBO-1 filter hits 15..16,
    # then switch BG to $1000 and run 24 CPU cycles = 72 dots!).
    a.emit(LDA_ZP, ZP_CTRL)
    a.imm(AND_IMM, 0xEF)  # BG = $0000
    a.abs(STA_ABS, 0x2000)
    for _ in range(9):
        a.emit(NOP)  # 18 CPU cycles with BG=$0000 (54 dots -> >=16 low cycles on NTSC/PAL/Dendy)
    a.emit(LDA_ZP, ZP_CTRL)
    a.imm(ORA_IMM, 0x10)  # BG = $1000
    a.abs(STA_ABS, 0x2000)
    for _ in range(12):
        a.emit(NOP)  # 24 CPU cycles = 72 dots in $1000
    a.abs_label(JMP_ABS, "after_gap")

    a.label("gap_short")
    for _ in range(5):
        a.emit(NOP)  # 10 CPU cycles -> ~30-36 dot piece
    a.abs_label(JMP_ABS, "after_gap")

    a.label("gap_med")
    for _ in range(9):
        a.emit(NOP)  # 18 CPU cycles -> ~54-60 dot piece
    a.abs_label(JMP_ABS, "after_gap")

    a.label("gap_long")
    for _ in range(19):
        a.emit(NOP)  # 38 CPU cycles -> ~114 dot piece (>= LOOKS)

    a.label("after_gap")
    # Write mid-line `$2001` emphasis/mask (keeping rendering on), `$2005` fine-X, and CHR bank.
    a.emit(LDA_ZP, ZP_LINE_CNT)
    a.imm(AND_IMM, 0x01)
    a.br(BEQ, "use_bank_b")
    a.imm(LDA_IMM, 0x3E)  # red emphasis + BG/SPR on
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x8000)
    a.emit(LDA_ZP, ZP_BANK_A)
    a.abs(STA_ABS, 0x8001)
    a.imm(LDA_IMM, 0x03)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs_label(JMP_ABS, "bank_done")

    a.label("use_bank_b")
    a.imm(LDA_IMM, 0x5E)  # green emphasis + BG/SPR on
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x8000)
    a.emit(LDA_ZP, ZP_BANK_B)
    a.abs(STA_ABS, 0x8001)
    a.imm(LDA_IMM, 0x05)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)

    a.label("bank_done")
    # Add 1 extra NOP per iteration so successive scanlines drift by +1 CPU cycle (+3/+3.2 dots),
    # hitting every phase modulo 8 inside a single frame too!
    a.emit(NOP)
    a.emit(0xC6, ZP_LINE_CNT)  # DEC ZP_LINE_CNT
    a.br(BEQ, "lines_done")
    a.abs_label(JMP_ABS, "line_loop")
    a.label("lines_done")

    # Restore clean PPUMASK after mid-line splits.
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.abs_label(JMP_ABS, "main")

    # NMI handler: OAM DMA, load next schedule entry, arm IRQ, reset scroll.
    a.label("nmi")
    a.emit(PHA, TXA, PHA)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2003)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)

    a.emit(LDX_ZP, ZP_IDX)
    a.abs_label(LDA_ABSX, "tbl_ctrl")
    a.emit(STA_ZP, ZP_CTRL)
    a.abs_label(LDA_ABSX, "tbl_xor")
    a.emit(STA_ZP, ZP_XOR)
    a.abs_label(LDA_ABSX, "tbl_delay")
    a.emit(STA_ZP, ZP_DELAY)
    a.abs_label(LDA_ABSX, "tbl_gap")
    a.emit(STA_ZP, ZP_GAP)
    a.abs_label(LDA_ABSX, "tbl_ba")
    a.emit(STA_ZP, ZP_BANK_A)
    a.abs_label(LDA_ABSX, "tbl_bb")
    a.emit(STA_ZP, ZP_BANK_B)

    # Set up IRQ latch / reload / enable from table.
    a.abs(STA_ABS, 0xE000)  # acknowledge / disable first
    a.abs_label(LDA_ABSX, "tbl_latch")
    a.abs(STA_ABS, 0xC000)
    if rambo:
        a.imm(LDA_IMM, 0x01 if cycle_mode else 0x00)
        a.abs(STA_ABS, 0xC001)
    else:
        a.abs(STA_ABS, 0xC001)

    a.abs_label(LDA_ABSX, "tbl_irq")
    a.br(BEQ, "nmi_irq_off")
    a.abs(STA_ABS, 0xE001)
    a.emit(CLI)
    a.br(BNE, "nmi_irq_done")
    a.label("nmi_irq_off")
    a.emit(SEI)
    a.label("nmi_irq_done")

    # Advance schedule index (wrap at len(schedule)).
    a.emit(INX)
    a.imm(CPX_IMM, len(schedule))  # CPX #len
    a.br(BCC, "idx_ok")
    a.imm(LDX_IMM, 0x00)
    a.label("idx_ok")
    a.emit(STX_ZP, ZP_IDX)

    # Reset scroll and write initial PPUCTRL.
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.emit(LDA_ZP, ZP_CTRL)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(INC_ZP, ZP_NMI)
    a.emit(PLA, TAX, PLA, RTI)

    # IRQ handler: acknowledge, log line_cnt + ctrl into $0300, toggle bank + scroll, re-enable.
    a.label("irq")
    a.emit(PHA, TXA, PHA)
    a.abs(STA_ABS, 0xE000)  # ack IRQ
    a.emit(INC_ZP, ZP_IRQ_CNT)
    a.emit(LDX_ZP, ZP_LOG_PTR)
    a.emit(LDA_ZP, ZP_LINE_CNT)
    a.abs(STA_ABSX, 0x0300)
    a.emit(INX)
    a.emit(LDA_ZP, ZP_CTRL)
    a.abs(STA_ABSX, 0x0300)
    a.emit(INX)
    a.emit(STX_ZP, ZP_LOG_PTR)
    # Swap CHR bank R0 and re-arm IRQ so multiple IRQs can fire per frame at latch 0/1/7.
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x8000)
    a.emit(LDA_ZP, ZP_IRQ_CNT)
    a.imm(AND_IMM, 0x06)
    a.abs(STA_ABS, 0x8001)
    a.imm(LDA_IMM, 0x9E)  # blue emphasis to make IRQ timing visible in pixels
    a.abs(STA_ABS, 0x2001)
    a.abs(STA_ABS, 0xE001)
    a.emit(PLA, TAX, PLA, RTI)

    # Schedule tables.
    a.data("tbl_ctrl", [e[0] for e in schedule])
    a.data("tbl_latch", [e[1] for e in schedule])
    a.data("tbl_irq", [e[2] for e in schedule])
    a.data("tbl_xor", [e[3] for e in schedule])
    a.data("tbl_delay", [e[4] for e in schedule])
    a.data("tbl_gap", [e[5] for e in schedule])
    a.data("tbl_ba", [e[6] for e in schedule])
    a.data("tbl_bb", [e[7] for e in schedule])

    fixed = a.finish(8192, "nmi", "reset", "irq")
    prg = bytes(8192 * 3) + fixed  # 32 KiB PRG (last 8 KiB fixed at $E000)
    chr_rom = _tagged_chr(64 * 1024, seed)
    return nes2(prg, chr_rom, mapper=mapper, submapper=submapper)


def _standard_schedule(txs_nt=False):
    """Covers BG in $1000, BG in $0000, mid-line $0000<->$1000 switches, latch 0/1/7, IRQ off,
    short/medium/long pieces, phase-5/6/7 stress, and 8x8/8x16 sprites across 20 frames."""
    hi = 0x80 if txs_nt else 0x00
    return [
        # (ctrl_start, latch, irq_on, bg_xor, delay, gap, bank_a, bank_b)
        # BG=$1000, sprites=$0000, sweep delays 0..7 across short/med/long pieces, latches 0/1/7:
        (0x90, 7, 1, 0x00, 0, 0, 0x0C, 0x10 | hi),
        (0x90, 1, 1, 0x00, 1, 1, 0x0D | hi, 0x11),
        (0x90, 0, 1, 0x00, 2, 2, 0x0E, 0x12 | hi),
        (0x90, 7, 0, 0x00, 3, 0, 0x0F | hi, 0x13),
        (0x90, 1, 1, 0x00, 4, 2, 0x14, 0x18 | hi),
        (0x90, 0, 1, 0x00, 5, 1, 0x15 | hi, 0x19),
        (0x90, 7, 1, 0x00, 6, 0, 0x16, 0x1A | hi),
        (0x90, 1, 1, 0x00, 7, 2, 0x17 | hi, 0x1B),
        # BG=$0000, sprites=$1000 (tests low->high and RAMBO-1 low-BG pieces too):
        (0x88, 7, 1, 0x00, 0, 0, 0x1C, 0x20 | hi),
        (0x88, 1, 1, 0x00, 3, 2, 0x1D | hi, 0x21),
        (0x88, 0, 1, 0x00, 6, 1, 0x1E, 0x22 | hi),
        # Mid-line $0000 <-> $1000 switches with 8x8 and 8x16 sprites:
        (0x88, 7, 1, 0x10, 0, 0, 0x24, 0x28 | hi),
        (0x90, 1, 1, 0x10, 1, 1, 0x25 | hi, 0x29),
        (0x88, 0, 1, 0x10, 2, 2, 0x26, 0x2A | hi),
        (0xB8, 7, 1, 0x10, 4, 0, 0x27 | hi, 0x2B),  # 8x16 sprites
        (0xB0, 1, 1, 0x10, 5, 2, 0x2C, 0x30 | hi),  # 8x16 sprites
        # Phase-5/6/7 low-to-high stress (sweeps delays 0..7 with gap=3):
        (0x80, 0, 1, 0x00, 0, 3, 0x31, 0x32 | hi),
        (0x80, 1, 1, 0x00, 1, 3, 0x33 | hi, 0x34),
        (0x80, 7, 1, 0x00, 2, 3, 0x35, 0x36 | hi),
        (0x80, 0, 1, 0x00, 3, 3, 0x37 | hi, 0x38),
    ]


class HighPiecesTests(unittest.TestCase):
    def test_mmc3_sharp_and_alt(self):
        """MMC3 (SharpB and Alt): mid-line pieces with BG in $1000, $0000, and toggled mid-line,
        latches 0/1/7, NTSC, PAL, and Dendy."""
        sched = _standard_schedule()
        for submapper, seed in ((0, 101), (4, 102)):
            rom = build_high_pieces_rom(mapper=4, submapper=submapper, schedule=sched, seed=seed)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(submapper=submapper, region=region):
                    _compare(rom, len(sched) + 4, region=region)

    def test_txsrom_118(self):
        """TxSROM (mapper 118, MMC3 hosting nametables via CHR bit 7): mid-line pieces across
        NTSC, PAL, and Dendy."""
        sched = _standard_schedule(txs_nt=True)
        rom = build_high_pieces_rom(mapper=118, schedule=sched, seed=201)
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                _compare(rom, len(sched) + 4, region=region)

    def test_rambo1_64_both_modes(self):
        """RAMBO-1 (mapper 64) in PPU-A12 and CPU-cycle IRQ modes: mid-line pieces at every tile
        phase, latches 0/1/7, NTSC, PAL, and Dendy."""
        sched = _standard_schedule()
        for cycle_mode, seed in ((False, 301), (True, 302)):
            rom = build_high_pieces_rom(
                mapper=64, rambo=True, cycle_mode=cycle_mode, schedule=sched, seed=seed
            )
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(cycle_mode=cycle_mode, region=region):
                    _compare(rom, len(sched) + 4, region=region)

    def test_rambo1_158_both_modes(self):
        """Mapper 158 (RAMBO-1 with CHR-A17 nametable mirroring) in both clock modes across NTSC,
        PAL, and Dendy."""
        sched = _standard_schedule(txs_nt=True)
        for cycle_mode, seed in ((False, 401), (True, 402)):
            rom = build_high_pieces_rom(
                mapper=158, rambo=True, cycle_mode=cycle_mode, schedule=sched, seed=seed
            )
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(cycle_mode=cycle_mode, region=region):
                    _compare(rom, len(sched) + 4, region=region)

    def test_rambo1_phase_567_low_to_high_stress(self):
        """Focused stress test for RAMBO-1 PPU-A12 mode: holds BG in $0000 until the M2 low-A12
        filter nears/reaches 16, then switches BG to $1000 across 16 consecutive CPU-cycle offsets
        to hit tile phases 5, 6, and 7 on NTSC, PAL, and Dendy."""
        sched = [
            (0x80, latch, 1, 0x00, d, 3, 0x0C + (d & 3), 0x10 + (d & 3))
            for latch in (0, 1)
            for d in range(12)
        ]
        rom = build_high_pieces_rom(
            mapper=64, rambo=True, cycle_mode=False, schedule=sched, seed=501
        )
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                _compare(rom, len(sched) + 4, region=region)

    def test_rambo1_filter_15_at_phase_567(self):
        """Switches BG from $0000 to $1000 after 13..16 low-A12 CPU cycles across every tile
        phase (0..7), exercising RAMBO-1's M2-sampled filter (`regs[10] == 15/16`) when a high
        piece starts at tile phase 5, 6, or 7 with 0 CPU cycles before the next tile's fall."""
        # Custom tiny ROM: starts each visible section with BG=$1000 (resets regs[10]=0), switches
        # to BG=$0000 for exactly `low_cycles` (11..18) CPU cycles, then switches back to BG=$1000
        # at every tile phase (`delay` 0..7) and lets a >=24-dot high piece run.
        a = Asm(0xE000)
        ZP_NMI, ZP_IDX, ZP_IRQ_CNT, ZP_LOG = 0x00, 0x01, 0x02, 0x03
        # (delay_nops, low_mode, latch) where low_mode 0..5 produces 12..17 CPU cycles
        # between `STA $2000` ($80 -> $90) so `regs[10]` lands squarely on 14, 15, and 16 right
        # as the piece starts at every tile phase 0..7!
        sched = [
            (d, lm, latch)
            for latch in (0, 1)
            for lm in (0, 1, 2, 3, 4, 5)
            for d in range(8)
        ]
        a.label("reset")
        a.emit(SEI, CLD)
        a.imm(LDX_IMM, 0xFF)
        a.emit(TXS)
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2000)
        a.abs(STA_ABS, 0x2001)
        a.abs(STA_ABS, 0xE000)
        a.imm(LDX_IMM, 0x00)
        a.label("clr")
        a.emit(0x95, 0x00)
        a.abs(STA_ABSX, 0x0300)
        a.emit(INX)
        a.br(BNE, "clr")
        for lbl in ("vb1", "vb2"):
            a.label(lbl)
            a.abs(BIT_ABS, 0x2002)
            a.br(BPL, lbl)
        for reg, val in ((0, 0), (1, 4), (2, 8), (3, 9), (4, 10), (5, 11)):
            a.imm(LDA_IMM, reg)
            a.abs(STA_ABS, 0x8000)
            a.imm(LDA_IMM, val)
            a.abs(STA_ABS, 0x8001)
        a.abs(BIT_ABS, 0x2002)
        a.imm(LDA_IMM, 0x3F)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2006)
        for c in (0x0F, 0x01, 0x11, 0x21, 0x0F, 0x06, 0x16, 0x26) * 4:
            a.imm(LDA_IMM, c)
            a.abs(STA_ABS, 0x2007)
        a.imm(LDA_IMM, 0x20)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDY_IMM, 0x04)
        a.imm(LDX_IMM, 0x00)
        a.label("nt")
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2007)
        a.emit(INX)
        a.br(BNE, "nt")
        a.emit(DEY)
        a.br(BNE, "nt")
        # Sprite 0 at (16, 15).
        a.imm(LDX_IMM, 0x00)
        a.imm(LDA_IMM, 0xF8)
        a.label("oc")
        a.abs(STA_ABSX, 0x0200)
        a.emit(INX)
        a.br(BNE, "oc")
        for off, val in enumerate((15, 0, 0, 16)):
            a.imm(LDA_IMM, val)
            a.abs(STA_ABS, 0x0200 + off)
        a.imm(LDA_IMM, 0x90)
        a.abs(STA_ABS, 0x2000)
        a.imm(LDA_IMM, 0x1E)
        a.abs(STA_ABS, 0x2001)
        a.label("main")
        a.emit(LDA_ZP, ZP_NMI)
        a.label("wn")
        a.emit(0xC5, ZP_NMI)
        a.br(BEQ, "wn")
        a.label("s0c")
        a.abs(BIT_ABS, 0x2002)
        a.emit(0x70, 0xFB)
        a.label("s0s")
        a.abs(BIT_ABS, 0x2002)
        a.emit(0x50, 0xFB)
        # Sweep initial delay by 0..3 * 5 cycles, then run 8 iterations drifting by +1 cycle each.
        a.emit(LDX_ZP, 0x04)
        a.br(BEQ, "d0")
        a.label("dl")
        a.emit(DEX)
        a.br(BNE, "dl")
        a.label("d0")
        a.imm(LDA_IMM, 8)
        a.emit(STA_ZP, 0x06)
        a.label("iter")
        # 1) Keep BG=$1000 for 10 cycles (resets regs[10]=0 cleanly).
        a.imm(LDA_IMM, 0x90)
        a.abs(STA_ABS, 0x2000)
        for _ in range(5):
            a.emit(NOP)
        # 2) Dispatch BEFORE writing `$2000 = $80` so the exact cycle count between the two
        # `$2000` writes is 12..17 CPU cycles (`regs[10]` lands squarely on 14..16).
        a.emit(LDA_ZP, 0x05)
        a.br(BEQ, "lm0")
        a.imm(CMP_IMM, 1)
        a.br(BEQ, "lm1")
        a.imm(CMP_IMM, 2)
        a.br(BEQ, "lm2")
        a.imm(CMP_IMM, 3)
        a.br(BEQ, "lm3")
        a.imm(CMP_IMM, 4)
        a.br(BEQ, "lm4")
        # lm5: 13 CPU cycles low (2*NOP + BIT zp + LDA# + STA)
        a.imm(LDA_IMM, 0x80)
        a.abs(STA_ABS, 0x2000)
        for _ in range(2):
            a.emit(NOP)
        a.emit(0x24, 0x00)  # BIT $00 (3 cyc)
        a.imm(LDA_IMM, 0x90)
        a.abs(STA_ABS, 0x2000)
        a.abs_label(JMP_ABS, "lm_go")
        # lm4: 12 CPU cycles low (3*NOP + LDA# + STA)
        a.label("lm4")
        a.imm(LDA_IMM, 0x80)
        a.abs(STA_ABS, 0x2000)
        for _ in range(3):
            a.emit(NOP)
        a.imm(LDA_IMM, 0x90)
        a.abs(STA_ABS, 0x2000)
        a.abs_label(JMP_ABS, "lm_go")
        # lm3: 17 CPU cycles low (4*NOP + BIT zp + LDA# + STA)
        a.label("lm3")
        a.imm(LDA_IMM, 0x80)
        a.abs(STA_ABS, 0x2000)
        for _ in range(4):
            a.emit(NOP)
        a.emit(0x24, 0x00)  # BIT $00 (3 cyc)
        a.imm(LDA_IMM, 0x90)
        a.abs(STA_ABS, 0x2000)
        a.abs_label(JMP_ABS, "lm_go")
        # lm0: 14 CPU cycles low (4*NOP + LDA# + STA)
        a.label("lm0")
        a.imm(LDA_IMM, 0x80)
        a.abs(STA_ABS, 0x2000)
        for _ in range(4):
            a.emit(NOP)
        a.imm(LDA_IMM, 0x90)
        a.abs(STA_ABS, 0x2000)
        a.abs_label(JMP_ABS, "lm_go")
        # lm1: 15 CPU cycles low (3*NOP + BIT zp + LDA# + STA)
        a.label("lm1")
        a.imm(LDA_IMM, 0x80)
        a.abs(STA_ABS, 0x2000)
        for _ in range(3):
            a.emit(NOP)
        a.emit(0x24, 0x00)  # BIT $00 (3 cyc)
        a.imm(LDA_IMM, 0x90)
        a.abs(STA_ABS, 0x2000)
        a.abs_label(JMP_ABS, "lm_go")
        # lm2: 16 CPU cycles low (5*NOP + LDA# + STA)
        a.label("lm2")
        a.imm(LDA_IMM, 0x80)
        a.abs(STA_ABS, 0x2000)
        for _ in range(5):
            a.emit(NOP)
        a.imm(LDA_IMM, 0x90)
        a.abs(STA_ABS, 0x2000)
        a.label("lm_go")
        for _ in range(10):
            a.emit(NOP)
        a.imm(LDA_IMM, 0x3E)
        a.abs(STA_ABS, 0x2001)
        a.imm(LDA_IMM, 0x1E)
        a.abs(STA_ABS, 0x2001)
        a.emit(0xC6, 0x06)  # DEC 0x06
        a.br(BEQ, "iter_done")
        a.abs_label(JMP_ABS, "iter")
        a.label("iter_done")
        a.abs_label(JMP_ABS, "main")

        a.label("nmi")
        a.emit(PHA, TXA, PHA)
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2003)
        a.imm(LDA_IMM, 0x02)
        a.abs(STA_ABS, 0x4014)
        a.emit(LDX_ZP, ZP_IDX)
        a.abs_label(LDA_ABSX, "td")
        a.emit(STA_ZP, 0x04)
        a.abs_label(LDA_ABSX, "tl")
        a.emit(STA_ZP, 0x05)
        a.abs(STA_ABS, 0xE000)
        a.abs_label(LDA_ABSX, "tq")
        a.abs(STA_ABS, 0xC000)
        a.imm(LDA_IMM, 0x00)  # PPU-A12 mode
        a.abs(STA_ABS, 0xC001)
        a.abs(STA_ABS, 0xE001)
        a.emit(CLI)
        a.emit(INX)
        a.imm(CPX_IMM, len(sched))
        a.br(BCC, "ok")
        a.imm(LDX_IMM, 0x00)
        a.label("ok")
        a.emit(STX_ZP, ZP_IDX)
        a.abs(BIT_ABS, 0x2002)
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2005)
        a.abs(STA_ABS, 0x2005)
        a.imm(LDA_IMM, 0x90)
        a.abs(STA_ABS, 0x2000)
        a.emit(INC_ZP, ZP_NMI)
        a.emit(PLA, TAX, PLA, RTI)

        a.label("irq")
        a.emit(PHA, TXA, PHA)
        a.abs(STA_ABS, 0xE000)
        a.emit(INC_ZP, ZP_IRQ_CNT)
        a.emit(LDX_ZP, ZP_LOG)
        a.emit(LDA_ZP, 0x06)
        a.abs(STA_ABSX, 0x0300)
        a.emit(INX)
        a.emit(STX_ZP, ZP_LOG)
        a.imm(LDA_IMM, 0x9E)
        a.abs(STA_ABS, 0x2001)
        a.abs(STA_ABS, 0xE001)
        a.emit(PLA, TAX, PLA, RTI)

        a.data("td", [s[0] for s in sched])
        a.data("tl", [s[1] for s in sched])
        a.data("tq", [s[2] for s in sched])
        rom = nes2(bytes(8192 * 3) + a.finish(8192, "nmi", "reset", "irq"), _tagged_chr(65536, 601), mapper=64)
        for region in ("ntsc", "pal", "dendy"):
            with self.subTest(region=region):
                _compare(rom, len(sched) + 4, region=region, min_distinct=2)


if __name__ == "__main__":
    unittest.main()
