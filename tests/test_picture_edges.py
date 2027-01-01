"""Fast-path vs single-cycle equivalence around the edges of each NES picture:
1. Pre-render line (normal and NTSC odd-frame skipped dot, NROM / MMC1 / MMC3,
   NTSC / PAL / Dendy, with rendering switched on and off around the pre-render line).
2. Line 0 after an odd NTSC frame with rendering on (`counting_reset_pending = true` at
   dots 0 and 1, with active and counting sprites at X = 0, 1, 7, 8, 254, 255, left-8
   clipping, greyscale/emphasis, rendering toggled around line 239 / pre-render / line 0,
   and MMC3 A12 low on dot 0).
3. Reads and writes of `$2007` (PPUDATA) in vertical blank and post-render lines
   (`ppudata_read_pending > 0`, spaced and back-to-back, `+1` and `+32`, nametable /
   CHR-RAM / CHR-ROM / palette, rendering toggled on and off, PAL forced OAM refresh
   lines 265..=310, crossing line 240 / VBlank start / pre-render, and 2C02E).

https://www.nesdev.org/wiki/PPU_rendering#Pre-render_scanline_(-1_or_261)
https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames
https://www.nesdev.org/wiki/PPU_scrolling#$2007_(PPUDATA)_reads_and_writes
https://www.nesdev.org/wiki/MMC3#IRQ_Specifics"""
import os
import random
import tempfile
import unittest

from harness import ines, ratnes


def _noise(size, seed):
    return random.Random(seed).getrandbits(8 * size).to_bytes(size, "little")


class Asm:
    """Minimal 6502 assembler with labels for synthetic test ROMs."""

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
        self.buf.extend(bs)

    def imm(self, op, v):
        self.emit(op, v & 0xFF)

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


# 6502 opcodes used below.
LDA_IMM, LDX_IMM, LDY_IMM = 0xA9, 0xA2, 0xA0
LDA_ZP, LDX_ZP, STA_ZP, STX_ZP, INC_ZP, DEC_ZP = 0xA5, 0xA6, 0x85, 0x86, 0xE6, 0xC6
LDA_ABS, STA_ABS, STX_ABS, STY_ABS, BIT_ABS, INC_ABS = 0xAD, 0x8D, 0x8E, 0x8C, 0x2C, 0xEE
STA_ABSX, LDA_ABSX = 0x9D, 0xBD
AND_IMM, ORA_IMM, EOR_IMM, CMP_IMM, ADC_IMM = 0x29, 0x09, 0x49, 0xC9, 0x69
LSR_A, ASL_A, TAX, TXA, TAY, TYA, INX, DEX, DEY, NOP = 0x4A, 0x0A, 0xAA, 0x8A, 0xA8, 0x98, 0xE8, 0xCA, 0x88, 0xEA
PHA, PLA, SEI, CLI, CLD, CLC, TXS = 0x48, 0x68, 0x78, 0x58, 0xD8, 0x18, 0x9A
JMP_ABS, JSR, RTS, RTI = 0x4C, 0x20, 0x60, 0x40
BPL, BMI, BVC, BVS, BNE, BEQ = 0x10, 0x30, 0x50, 0x70, 0xD0, 0xF0


def _opaque_chr(size, seed):
    """Random CHR pattern tables where every tile has opaque pixels on every row and tiles 0..1
    in every 4 KiB bank are solid $FF so sprite 0 at (8, 8) reliably hits regardless of scroll."""
    buf = bytearray(_noise(size, seed))
    for i in range(len(buf)):
        buf[i] |= 0xAA
    for bank in range(0, len(buf), 4096):
        for i in range(32):
            buf[bank + i] = 0xFF
    return bytes(buf)


def build_pre_render_rom(mapper=0):
    """Builds a synthetic ROM exercising the pre-render line with rendering toggled on and off
    across even and odd frames, varying entry dots (0..1, 2..64, 65..249, >249), pattern-table
    halves, and (for MMC1/MMC3) mapper-specific bus watching and scanline IRQs."""
    a = Asm(0xE000)

    # Zero-page layout:
    # $00: frame counter
    # $01: mode (frame & 7)
    # $02: temp / scroll X
    # $03: current PPUCTRL value
    # $04: IRQ counter (MMC3)
    # $05: sweeping delay parameter

    # Helper: delay_x (delays ~5*X + 12 cycles).
    a.label("delay_x")
    a.emit(DEX)
    a.br(BNE, "delay_x")
    a.emit(RTS)

    if mapper == 1:
        # MMC1 serial write: A = 5-bit value, writes to $8000 (control) or $A000 (CHR0).
        for label, reg in (("mmc1_ctrl", 0x8000), ("mmc1_chr0", 0xA000)):
            a.label(label)
            for _ in range(4):
                a.abs(STA_ABS, reg)
                a.emit(LSR_A)
            a.abs(STA_ABS, reg)
            a.emit(RTS)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(STA_ZP, 0x00)
    a.imm(STA_ZP, 0x04)
    a.imm(STA_ZP, 0x05)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)  # inhibit APU frame IRQ

    if mapper == 1:
        # Reset MMC1 shift register, set 4 KiB CHR + fix last PRG bank at $C000.
        a.imm(LDA_IMM, 0x80)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_IMM, 0x1E)
        a.abs_label(JSR, "mmc1_ctrl")
        a.imm(LDA_IMM, 0x00)
        a.abs_label(JSR, "mmc1_chr0")
    elif mapper == 4:
        # Disable MMC3 IRQ initially and set distinct CHR banks.
        a.abs(STA_ABS, 0xE000)
        for reg, bank in ((0, 0), (1, 2), (2, 4), (3, 5), (4, 6), (5, 7)):
            a.imm(LDA_IMM, reg)
            a.abs(STA_ABS, 0x8000)
            a.imm(LDA_IMM, bank)
            a.abs(STA_ABS, 0x8001)

    # Wait 2 vblanks for PPU warm-up.
    for w in ("wait_vbl1", "wait_vbl2"):
        a.label(w)
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, w)

    # Fill nametable 0 ($2000..$23FF) and nametable 1 ($2400..$27FF) with non-zero pattern.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x08)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_nt")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x5A)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_nt")
    a.emit(DEY)
    a.br(BNE, "fill_nt")

    # Fill palettes ($3F00..$3F1F) with distinct colors.
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_pal")
    a.emit(TXA, CLC)
    a.imm(ADC_IMM, 0x01)
    a.imm(AND_IMM, 0x3F)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.imm(CMP_IMM, 0x20)
    a.br(BNE, "fill_pal")

    # Populate OAM buffer at $0200..$02FF with sprites across Y=0..200 and X=0,1,7,8,128,248,255.
    a.imm(LDX_IMM, 0x00)
    a.label("fill_oam")
    a.emit(TXA)
    a.abs(STA_ABSX, 0x0200)
    a.emit(INX)
    a.br(BNE, "fill_oam")
    # Put sprite 0 at Y=8, tile=1, attr=0, X=8 (guaranteed sprite 0 hit for pre-render sync),
    # sprite 1 at Y=0, tile=2, attr=0, X=8, sprite 2 at Y=0, tile=3, attr=1, X=0, etc.
    for i, b in enumerate((8, 1, 0, 8, 0, 2, 0, 8, 0, 3, 1, 0, 16, 4, 2, 248, 24, 5, 3, 255)):
        a.imm(LDA_IMM, b)
        a.abs(STA_ABS, 0x0200 + i)

    # Initial OAM DMA, scroll, PPUCTRL ($80), PPUMASK ($1E).
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.imm(STA_ZP, 0x03)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(CLI)

    # Main loop: stays completely idle so quick runs through VBlank -> pre-render -> visible lines
    # in blocks whenever NMI returns early.
    a.label("idle")
    a.emit(NOP, NOP)
    a.abs_label(JMP_ABS, "idle")

    # ---- NMI handler ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.imm(INC_ZP, 0x00)

    # Mutate sprite 1 X and sprite 2 Y every frame (leaving sprite 0 fixed at (8, 8) to hit).
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x0207)  # sprite 1 X = frame
    a.emit(ASL_A)
    a.abs(STA_ABS, 0x0208)  # sprite 2 Y
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)  # OAM DMA

    # Update scroll + PPUCTRL: cycle mode every 2 frames so every mode runs on both even & odd frames.
    a.imm(LDA_ZP, 0x00)
    a.emit(LSR_A)
    a.imm(AND_IMM, 0x07)
    a.imm(STA_ZP, 0x01)
    # Build PPUCTRL = $80 | ((frame & 7) << 3) | (frame & 3) -> toggles bits 3 (SPR), 4 (BG), 5 (8x16).
    a.imm(LDA_ZP, 0x00)
    a.emit(ASL_A, ASL_A, ASL_A)
    a.imm(AND_IMM, 0x38)
    a.imm(ORA_IMM, 0x80)
    a.imm(STA_ZP, 0x03)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x04)
    a.abs(STA_ABS, 0x2005)

    if mapper == 1:
        # Toggle MMC1 CHR bank 0 every frame.
        a.imm(LDA_ZP, 0x00)
        a.imm(AND_IMM, 0x03)
        a.abs_label(JSR, "mmc1_chr0")
    elif mapper == 4:
        # Arm MMC3 scanline IRQ with varying latch (1..16) so any A12 miscount on pre-render
        # immediately shifts the IRQ scanline.
        a.abs(STA_ABS, 0xE000)  # ack & disable
        a.imm(LDA_ZP, 0x00)
        a.imm(AND_IMM, 0x0F)
        a.imm(ORA_IMM, 0x01)
        a.abs(STA_ABS, 0xC000)  # latch
        a.abs(STA_ABS, 0xC001)  # reload
        a.abs(STA_ABS, 0xE001)  # enable

    # Ensure rendering is ON by default before mode dispatch.
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Mode dispatch on $01 = frame & 7:
    # 0, 1: Return immediately in VBlank (rendering ON steadily across pre-render line).
    a.imm(LDA_ZP, 0x01)
    a.imm(CMP_IMM, 0x02)
    a.br(BPL, "mode_2_up")
    a.abs_label(JMP_ABS, "nmi_done")

    a.label("mode_2_up")
    # Wait for pre-render dot 1 to clear sprite 0 hit (BIT $2002; BVS) -> lands at dot 2..15!
    # https://www.nesdev.org/wiki/PPU_rendering#Pre-render_scanline_(-1_or_261)
    a.label("wait_prerender")
    a.abs(BIT_ABS, 0x2002)
    a.br(BVS, "wait_prerender")

    # Mode 2: return immediately right after pre-render dot 1 (hits dot 2..15 on pre-render!).
    a.imm(LDA_ZP, 0x01)
    a.imm(CMP_IMM, 0x02)
    a.br(BNE, "mode_3")
    a.abs_label(JMP_ABS, "nmi_done")

    # Mode 3: delay into pre-render dots 70..220, then return (exercises dots 65..249 fast path!).
    a.label("mode_3")
    a.imm(CMP_IMM, 0x03)
    a.br(BNE, "mode_4")
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x0F)
    a.imm(ORA_IMM, 0x05)  # 5..15 -> ~37..87 cycles (~111..261 dots)
    a.emit(TAX)
    a.abs_label(JSR, "delay_x")
    a.abs_label(JMP_ABS, "nmi_done")

    # Mode 4: turn rendering OFF right after dot 1, wait a sweeping number of cycles, turn ON!
    a.label("mode_4")
    a.imm(CMP_IMM, 0x04)
    a.br(BNE, "mode_5")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.imm(INC_ZP, 0x05)
    a.imm(LDA_ZP, 0x05)
    a.imm(AND_IMM, 0x0F)
    a.imm(ORA_IMM, 0x01)
    a.emit(TAX)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.abs_label(JMP_ABS, "nmi_done")

    # Mode 5: delay into pre-render line with rendering ON, toggle rendering OFF then back ON
    # across the end of pre-render / start of line 0.
    a.label("mode_5")
    a.imm(CMP_IMM, 0x05)
    a.br(BNE, "mode_6")
    a.imm(INC_ZP, 0x05)
    a.imm(LDA_ZP, 0x05)
    a.imm(AND_IMM, 0x07)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x12)  # ~18..25 -> ~102..137 cycles (~306..411 dots: sweeps across dots 310..340 and line 0!)
    a.emit(TAX)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDX_IMM, 0x04)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.abs_label(JMP_ABS, "nmi_done")

    # Mode 6: rendering OFF across the whole pre-render line, turned ON shortly into line 0.
    a.label("mode_6")
    a.imm(CMP_IMM, 0x06)
    a.br(BNE, "mode_7")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDX_IMM, 0x18)  # ~132 cycles (~396 dots, past pre-render into line 0)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.abs_label(JMP_ABS, "nmi_done")

    # Mode 7: rendering ON into pre-render, turned OFF right near dot 339/340 (sweeping),
    # then turned back ON in visible lines.
    a.label("mode_7")
    a.imm(INC_ZP, 0x05)
    a.imm(LDA_ZP, 0x05)
    a.imm(AND_IMM, 0x07)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x14)  # ~112..147 cycles -> sweeps dot 336..340 + line 0
    a.emit(TAX)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.emit(NOP, NOP, NOP)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.label("nmi_done")
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # ---- IRQ handler (for MMC3) ----
    a.label("irq")
    a.emit(PHA)
    a.imm(INC_ZP, 0x04)
    if mapper == 4:
        a.abs(STA_ABS, 0xE000)  # acknowledge MMC3 IRQ
        # Change background scroll mid-frame so IRQ timing visibly affects the picture hash!
        a.imm(LDA_ZP, 0x04)
        a.emit(ASL_A)
        a.abs(STA_ABS, 0x2005)
        a.abs(STA_ABS, 0x2005)
    a.emit(PLA, RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    if mapper == 0:
        return ines(_noise(8192, 100) + bank, _opaque_chr(8192, 101), mapper=0, flags6=1)
    if mapper == 1:
        prg = _noise(24576, 102) + bank
        return ines(prg, _opaque_chr(16384, 103), mapper=1, flags6=0)
    if mapper == 4:
        # 32 KiB PRG (fixed last 8 KiB at $E000-$FFFF), 16 KiB CHR.
        prg = _noise(24576, 104) + bank
        return ines(prg, _opaque_chr(16384, 105), mapper=4, flags6=0)
    raise ValueError(mapper)


class PictureEdges(unittest.TestCase):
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

    def _compare(self, rom, frames, *options):
        rom_path = self._path("test.nes")
        with open(rom_path, "wb") as f:
            f.write(rom)
        opts = ("--frames", str(frames), *options)
        blocks = self._run_it(rom_path, "blocks", *opts)
        cycles = self._run_it(
            rom_path, "cycles", "--coverage", self._path("coverage.txt"), *opts,
        )
        self.assertEqual(blocks[1], cycles[1], "console state differs")
        self.assertEqual(blocks[2], cycles[2], "audio differs")
        self.assertEqual(blocks[0], cycles[0], "frame hashes differ")
        pictures = {part for part in blocks[0].split() if part.startswith(b"sha256=")}
        self.assertGreater(len(pictures), frames // 3)

    def test_pre_render_all_regions_and_boards(self):
        for mapper, name in ((0, "NROM"), (1, "MMC1"), (4, "MMC3")):
            rom = build_pre_render_rom(mapper)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(board=name, region=region):
                    self._compare(rom, 40, "--region", region)

    def test_deferred_line0_all_regions_and_boards(self):
        for mapper, name in ((0, "NROM"), (1, "MMC1"), (4, "MMC3")):
            rom = build_line0_rom(mapper)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(board=name, region=region):
                    self._compare(rom, 48, "--region", region)

    def test_vblank_2007_all_regions_and_boards(self):
        for mapper, name in ((0, "NROM-CHRRAM"), (1, "MMC1"), (4, "MMC3")):
            rom = build_vblank_2007_rom(mapper)
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(board=name, region=region):
                    self._compare(rom, 48, "--region", region)
        with self.subTest(board="NROM-CHRRAM", region="ntsc", ppu="2c02e"):
            self._compare(build_vblank_2007_rom(0), 32, "--region", "ntsc", "--ppu", "2c02e")

    def test_dark_lines_all_regions_and_boards(self):
        """Multi-line dark stretches (`many::dark_lines`, `dots::stretch`): rendering switched off
        at every position across a line and back on later, sprites with varied X (including X=0),
        8x8 and 8x16 sprites, palette address in `v` while off, greyscale/emphasis while off,
        whole dark pictures, switch-on in line 239, and boards NROM / MMC3 / FME-7 across
        NTSC, PAL, and Dendy."""
        for mapper, name in ((0, "NROM"), (4, "MMC3"), (69, "FME-7")):
            for region in ("ntsc", "pal", "dendy"):
                with self.subTest(board=name, region=region):
                    rom = build_dark_lines_rom(mapper, region)
                    self._compare(rom, 48, "--region", region)


def build_line0_rom(mapper=0):
    """Builds a synthetic ROM that exercises line 0 after a skipped pre-render dot
    (`counting_reset_pending = true` at both dot 0 and dot 1), with real sprites at
    X = 0, 1, 7, 8, 254, 255 (including active carry-over and tile $FF row 6 from cleared
    secondary OAM slots), varying PPUMASK bits (left-8 clip, BG/SPR enable, greyscale,
    emphasis), rendering toggled around pre-render / line 0, and MMC3 scanline IRQs."""
    a = Asm(0xE000)

    # Zero-page layout:
    # $00: frame counter
    # $01: mode ((frame >> 1) & 7) so every mode runs on both even and odd frames
    # $02: PPUMASK value for this frame
    # $03: PPUCTRL value for this frame
    # $04: IRQ counter (MMC3)
    # $05: sweeping fine delay counter

    a.label("delay_x")
    a.emit(DEX)
    a.br(BNE, "delay_x")
    a.emit(RTS)

    if mapper == 1:
        for label, reg in (("mmc1_ctrl", 0x8000), ("mmc1_chr0", 0xA000)):
            a.label(label)
            for _ in range(4):
                a.abs(STA_ABS, reg)
                a.emit(LSR_A)
            a.abs(STA_ABS, reg)
            a.emit(RTS)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(STA_ZP, 0x00)
    a.imm(STA_ZP, 0x04)
    a.imm(STA_ZP, 0x05)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    if mapper == 1:
        a.imm(LDA_IMM, 0x80)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_IMM, 0x1E)
        a.abs_label(JSR, "mmc1_ctrl")
        a.imm(LDA_IMM, 0x00)
        a.abs_label(JSR, "mmc1_chr0")
    elif mapper == 4:
        a.abs(STA_ABS, 0xE000)
        for reg, bank in ((0, 0), (1, 2), (2, 4), (3, 5), (4, 6), (5, 7)):
            a.imm(LDA_IMM, reg)
            a.abs(STA_ABS, 0x8000)
            a.imm(LDA_IMM, bank)
            a.abs(STA_ABS, 0x8001)

    for w in ("wait_vbl1", "wait_vbl2"):
        a.label(w)
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, w)

    # Fill nametables 0 and 1 with non-zero tiles.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x08)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_nt")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x3C)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_nt")
    a.emit(DEY)
    a.br(BNE, "fill_nt")

    # Fill palettes with distinct non-zero colors.
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_pal")
    a.emit(TXA, CLC)
    a.imm(ADC_IMM, 0x05)
    a.imm(AND_IMM, 0x3F)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.imm(CMP_IMM, 0x20)
    a.br(BNE, "fill_pal")

    # Populate OAM at $0200..$02FF:
    # Fill with $F0 (off-screen) first so secondary OAM on line 239 keeps $FF in unused slots
    # (which have Y=255 -> 261-255=6 < 8, fetching tile $FF row 6 at X=255 on line 0!).
    a.imm(LDA_IMM, 0xF0)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_oam")
    a.abs(STA_ABSX, 0x0200)
    a.emit(INX)
    a.br(BNE, "fill_oam")

    # Sprite 0 at Y=8, tile=1, attr=0, X=8 (reliable sprite-0 hit for pre-render sync).
    # Sprites 1..6 on line 239 (Y=239) at X=0, 1, 7, 8, 254, 255 -> active carry-over
    # and boundary X values at (0, 0) / (0, 1)!
    sprites = (
        (8, 1, 0x00, 8),
        (239, 0xFF, 0x00, 0),
        (239, 0xFF, 0x21, 1),
        (239, 0xFF, 0x02, 7),
        (239, 0xFF, 0x23, 8),
        (239, 0xFF, 0x01, 254),
        (239, 0xFF, 0x02, 255),
        (0, 2, 0x00, 0),
    )
    for idx, entry in enumerate(sprites):
        for off, val in enumerate(entry):
            a.imm(LDA_IMM, val)
            a.abs(STA_ABS, 0x0200 + idx * 4 + off)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.imm(STA_ZP, 0x03)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(CLI)

    a.label("idle")
    a.emit(NOP, NOP)
    a.abs_label(JMP_ABS, "idle")

    # ---- NMI handler ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.imm(INC_ZP, 0x00)

    # Rotate sprite 1..3 X slightly and keep sprite 0 at (8, 8) for BVS sync,
    # except in mode 1 where sprite 0 itself is placed at Y=239, X=0!
    a.imm(LDA_ZP, 0x00)
    a.emit(LSR_A)
    a.imm(AND_IMM, 0x07)
    a.imm(STA_ZP, 0x01)

    a.imm(LDA_IMM, 0x08)
    a.abs(STA_ABS, 0x0200)  # sprite 0 Y = 8
    a.abs(STA_ABS, 0x0203)  # sprite 0 X = 8
    a.imm(LDA_ZP, 0x01)
    a.imm(CMP_IMM, 0x01)
    a.br(BNE, "spr0_normal")
    # Mode 1: sprite 0 at Y=239, X=0 (or X=1 on odd frames) so is_zero[0]=true at (0, 0)!
    a.imm(LDA_IMM, 239)
    a.abs(STA_ABS, 0x0200)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x01)
    a.abs(STA_ABS, 0x0203)
    a.label("spr0_normal")

    # Vary fine scroll X (0..7) and Y every frame, plus PPUCTRL BG/SPR pattern table halves & 8x16.
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_ZP, 0x00)
    a.emit(ASL_A, ASL_A, ASL_A)
    a.imm(AND_IMM, 0x38)
    a.imm(ORA_IMM, 0x80)
    a.imm(STA_ZP, 0x03)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x04)
    a.abs(STA_ABS, 0x2005)

    # Choose PPUMASK varying left-8 clip (bits 1,2), BG/SPR enable (bits 3,4), greyscale (bit 0),
    # and emphasis (bits 5..7) while keeping rendering enabled (at least one of BG/SPR on).
    a.imm(LDA_ZP, 0x00)
    a.emit(ASL_A, ASL_A, ASL_A, ASL_A, ASL_A)  # emphasis bits in 5..7
    a.imm(ORA_IMM, 0x1E)
    a.imm(STA_ZP, 0x02)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x01)
    a.imm(ORA_IMM, 0x00)
    a.br(BEQ, "mask_ready")
    # On odd frames toggle greyscale (bit 0) and left-8 clip bits depending on mode.
    a.imm(LDA_ZP, 0x02)
    a.imm(EOR_IMM, 0x07)  # flips greyscale + left-8 bg/spr clip
    a.imm(STA_ZP, 0x02)
    a.label("mask_ready")
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2001)

    if mapper == 1:
        a.imm(LDA_ZP, 0x00)
        a.imm(AND_IMM, 0x03)
        a.abs_label(JSR, "mmc1_chr0")
    elif mapper == 4:
        # Arm MMC3 IRQ with small latch (1..4) so line 0 dot 0 A12 level directly affects IRQ!
        a.abs(STA_ABS, 0xE000)
        a.imm(LDA_ZP, 0x00)
        a.imm(AND_IMM, 0x03)
        a.imm(ORA_IMM, 0x01)
        a.abs(STA_ABS, 0xC000)
        a.abs(STA_ABS, 0xC001)
        a.abs(STA_ABS, 0xE001)

    # Modes 0, 1, 2: return immediately in VBlank so pre-render -> (0, 0) deferred_line0 runs at full speed!
    # Mode 2 also tests BG-only (0x0A) or SPR-only (0x14) rendering on line 0.
    a.imm(LDA_ZP, 0x01)
    a.imm(CMP_IMM, 0x02)
    a.br(BNE, "check_modes_3_up")
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x01)
    a.br(BEQ, "m2_bg_only")
    a.imm(LDA_IMM, 0x14)  # sprites only
    a.abs(STA_ABS, 0x2001)
    a.abs_label(JMP_ABS, "nmi_done")
    a.label("m2_bg_only")
    a.imm(LDA_IMM, 0x0A)  # background only
    a.abs(STA_ABS, 0x2001)
    a.abs_label(JMP_ABS, "nmi_done")

    a.label("check_modes_3_up")
    a.imm(LDA_ZP, 0x01)
    a.imm(CMP_IMM, 0x03)
    a.br(BPL, "mode_3_up")
    a.abs_label(JMP_ABS, "nmi_done")

    a.label("mode_3_up")
    # Sync to pre-render dot 1 via BVS (sprite 0 hit cleared).
    a.label("wait_prerender")
    a.abs(BIT_ABS, 0x2002)
    a.br(BVS, "wait_prerender")

    # Mode 3: return right around (0, 0) / (0, 1) by delaying ~106..113 cycles (~318..339 dots)
    # and reading $2002 right on dot 339 / (0, 0) / (0, 1) so deferred_line0 enters at dot 0 AND dot 1!
    a.imm(LDA_ZP, 0x01)
    a.imm(CMP_IMM, 0x03)
    a.br(BNE, "mode_4")
    a.imm(INC_ZP, 0x05)
    a.imm(LDA_ZP, 0x05)
    a.imm(AND_IMM, 0x03)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x13)  # 19..22 -> 107..122 cycles (~321..366 dots, sweeps dot 339, (0,0), (0,1)!)
    a.emit(TAX)
    a.abs_label(JSR, "delay_x")
    a.abs(BIT_ABS, 0x2002)  # CPU bus break right near (0, 0)/(0, 1)
    a.abs_label(JMP_ABS, "nmi_done")

    # Mode 4: turn rendering OFF during pre-render, then back ON at dot ~260..300 so one_by_one
    # finishes pre-render and enters line 0 at (0, 1) with counting_reset_pending = true!
    a.label("mode_4")
    a.imm(CMP_IMM, 0x04)
    a.br(BNE, "mode_5")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDX_IMM, 0x0F)  # ~87 cycles (~261 dots)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2001)
    a.abs_label(JMP_ABS, "nmi_done")

    # Mode 5: keep rendering ON across pre-render, toggle rendering OFF right at start of line 0
    # then back ON mid-line 0.
    a.label("mode_5")
    a.imm(CMP_IMM, 0x05)
    a.br(BNE, "mode_6")
    a.imm(INC_ZP, 0x05)
    a.imm(LDA_ZP, 0x05)
    a.imm(AND_IMM, 0x03)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x14)  # sweeps across (0, 0)..(0, 30)
    a.emit(TAX)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.emit(NOP, NOP, NOP, NOP)
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2001)
    a.abs_label(JMP_ABS, "nmi_done")

    # Mode 6: change PPUMASK (emphasis/greyscale/clip) right near (0, 0)..(0, 10) without turning rendering off.
    a.label("mode_6")
    a.imm(CMP_IMM, 0x06)
    a.br(BNE, "mode_7")
    a.imm(LDX_IMM, 0x14)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0xFF)
    a.abs(STA_ABS, 0x2001)
    a.abs_label(JMP_ABS, "nmi_done")

    # Mode 7: rendering OFF across pre-render end (dot ~330..340) so dot 340 is NOT skipped,
    # then back ON on line 0.
    a.label("mode_7")
    a.imm(LDX_IMM, 0x13)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDX_IMM, 0x04)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    a.label("nmi_done")
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # ---- IRQ handler (MMC3) ----
    a.label("irq")
    a.emit(PHA)
    a.imm(INC_ZP, 0x04)
    if mapper == 4:
        a.abs(STA_ABS, 0xE000)
        a.imm(LDA_ZP, 0x04)
        a.emit(ASL_A, ASL_A)
        a.abs(STA_ABS, 0x2005)
        a.abs(STA_ABS, 0x2005)
    a.emit(PLA, RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    if mapper == 0:
        return ines(_noise(8192, 200) + bank, _opaque_chr(8192, 201), mapper=0, flags6=1)
    if mapper == 1:
        prg = _noise(24576, 202) + bank
        return ines(prg, _opaque_chr(16384, 203), mapper=1, flags6=0)
    if mapper == 4:
        prg = _noise(24576, 204) + bank
        return ines(prg, _opaque_chr(16384, 205), mapper=4, flags6=0)
    raise ValueError(mapper)


def build_vblank_2007_rom(mapper=0):
    """Builds a synthetic ROM exercising `$2007` reads and writes during vertical blank and
    post-render lines: spaced writes/reads (`blank_wait` + `blank_finish` + `many::blank`),
    tight back-to-back accesses and `INC $2007` RMW (`next_access > 0`), `+1` and `+32`
    increments, nametable / CHR / palette addresses including `$3F00..$3FFF` and `$7FFF` wrap,
    rendering toggled on and off around `$2007` accesses, PAL forced OAM refresh lines
    265..=310, and sweeps crossing line 240 / VBlank start / pre-render."""
    a = Asm(0xE000)

    # Zero-page layout:
    # $00: frame counter
    # $01: mode ((frame >> 1) & 7) so every mode runs on both even and odd frames
    # $02: accumulated checksum of bytes read from $2007 (written back to nametable!)
    # $03: loop counter / temp
    # $04: IRQ counter (MMC3)
    # $05: flag: run post-render/vblank-start sweep from idle loop

    a.label("delay_x")
    a.emit(DEX)
    a.br(BNE, "delay_x")
    a.emit(RTS)

    if mapper == 1:
        for label, reg in (("mmc1_ctrl", 0x8000), ("mmc1_chr0", 0xA000)):
            a.label(label)
            for _ in range(4):
                a.abs(STA_ABS, reg)
                a.emit(LSR_A)
            a.abs(STA_ABS, reg)
            a.emit(RTS)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    for zp in range(6):
        a.imm(STA_ZP, zp)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)

    if mapper == 1:
        a.imm(LDA_IMM, 0x80)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_IMM, 0x1E)
        a.abs_label(JSR, "mmc1_ctrl")
        a.imm(LDA_IMM, 0x00)
        a.abs_label(JSR, "mmc1_chr0")
    elif mapper == 4:
        a.abs(STA_ABS, 0xE000)
        for reg, bank in ((0, 0), (1, 2), (2, 4), (3, 5), (4, 6), (5, 7)):
            a.imm(LDA_IMM, reg)
            a.abs(STA_ABS, 0x8000)
            a.imm(LDA_IMM, bank)
            a.abs(STA_ABS, 0x8001)

    for w in ("wait_vbl1", "wait_vbl2"):
        a.label(w)
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, w)

    if mapper == 0:
        # Fill 8 KiB CHR-RAM ($0000..$1FFF) with opaque tile patterns (tiles 0..1 solid $FF).
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2006)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDY_IMM, 0x20)
        a.imm(LDX_IMM, 0x00)
        a.label("fill_chr")
        a.emit(TXA)
        a.imm(ORA_IMM, 0xAA)
        a.abs(STA_ABS, 0x2007)
        a.emit(INX)
        a.br(BNE, "fill_chr")
        a.emit(DEY)
        a.br(BNE, "fill_chr")
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0x2006)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDA_IMM, 0xFF)
        a.imm(LDX_IMM, 0x20)
        a.label("fill_chr_solid")
        a.abs(STA_ABS, 0x2007)
        a.emit(DEX)
        a.br(BNE, "fill_chr_solid")

    # Fill nametables 0 and 1.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x08)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_nt")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x69)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_nt")
    a.emit(DEY)
    a.br(BNE, "fill_nt")

    # Fill palettes ($3F00..$3F1F).
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_pal")
    a.emit(TXA, CLC)
    a.imm(ADC_IMM, 0x03)
    a.imm(AND_IMM, 0x3F)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.imm(CMP_IMM, 0x20)
    a.br(BNE, "fill_pal")

    # Populate OAM with sprite 0 at (8, 8) for BVS/BVC sync and several visible sprites.
    a.imm(LDA_IMM, 0xF0)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_oam")
    a.abs(STA_ABSX, 0x0200)
    a.emit(INX)
    a.br(BNE, "fill_oam")
    for i, b in enumerate((8, 1, 0, 8, 24, 2, 1, 40, 48, 3, 2, 120)):
        a.imm(LDA_IMM, b)
        a.abs(STA_ABS, 0x0200 + i)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(CLI)

    # Idle loop: if $05 != 0 (armed by mode 7), spray $2007 writes/reads across post-render line 240
    # and VBlank start dot (241, 1) / (291, 1) with rendering ON (even frames) or OFF (odd frames).
    a.label("idle")
    a.imm(LDA_ZP, 0x05)
    a.br(BEQ, "idle")
    a.imm(LDA_IMM, 0x00)
    a.imm(STA_ZP, 0x05)
    a.abs(STA_ABS, 0x2000)  # disable NMI during cross-240/vblank-start sweep
    a.label("m7_wait_clear")
    a.abs(BIT_ABS, 0x2002)
    a.br(BVS, "m7_wait_clear")
    a.label("m7_wait_hit")
    a.abs(BIT_ABS, 0x2002)
    a.br(BVC, "m7_wait_hit")
    # Delay ~230 lines (~24,380 cycles -> lands near line 222..237 before post-render line 240).
    a.imm(LDY_IMM, 0x13)  # 19 * ~1290 = ~24,510 cycles
    a.label("m7_delay_y")
    a.imm(LDX_IMM, 0x00)  # 256 * 5 = 1280 cycles
    a.abs_label(JSR, "delay_x")
    a.emit(DEY)
    a.br(BNE, "m7_delay_y")
    # On odd frames turn rendering OFF right before crossing line 240..vblank; on even frames keep ON.
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x01)
    a.br(BEQ, "m7_keep_on")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.label("m7_keep_on")
    a.imm(LDA_IMM, 0x21)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0xFF)
    a.label("m7_spray")
    a.emit(TYA)
    a.abs(STA_ABS, 0x2007)
    a.imm(LDX_IMM, 0x03)  # ~27 cycles (~81 dots) -> blank_wait + blank_finish + many::blank!
    a.abs_label(JSR, "delay_x")
    a.abs(LDA_ABS, 0x2007)
    a.imm(EOR_IMM, 0x55)
    a.imm(STA_ZP, 0x02)
    a.abs(BIT_ABS, 0x2002)
    a.br(BMI, "m7_done")
    a.emit(DEY)
    a.br(BNE, "m7_spray")
    a.label("m7_done")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.abs_label(JMP_ABS, "idle")

    # ---- NMI handler ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.imm(INC_ZP, 0x00)
    a.imm(LDA_ZP, 0x00)
    a.emit(LSR_A)
    a.imm(AND_IMM, 0x07)
    a.imm(STA_ZP, 0x01)

    if mapper == 4:
        a.abs(STA_ABS, 0xE000)
        a.imm(LDA_ZP, 0x00)
        a.imm(AND_IMM, 0x07)
        a.imm(ORA_IMM, 0x02)
        a.abs(STA_ABS, 0xC000)
        a.abs(STA_ABS, 0xC001)
        a.abs(STA_ABS, 0xE001)

    # Mode 0: Spaced $2007 writes to nametable (and CHR-RAM on NROM) with rendering ON, +1 inc.
    a.imm(LDA_ZP, 0x01)
    a.br(BEQ, "m0_go")
    a.abs_label(JMP_ABS, "m1")
    a.label("m0_go")
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x18)
    a.label("m0_loop")
    a.emit(TYA, CLC)
    a.imm(ADC_IMM, 0x11)
    a.abs(STA_ABS, 0x2007)
    a.imm(LDX_IMM, 0x03)  # ~27 cycles (~81 dots) between writes
    a.abs_label(JSR, "delay_x")
    a.emit(DEY)
    a.br(BNE, "m0_loop")
    if mapper == 0:
        a.imm(LDA_IMM, 0x01)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDA_ZP, 0x00)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDY_IMM, 0x08)
        a.label("m0_chr")
        a.emit(TYA)
        a.imm(ORA_IMM, 0x81)
        a.abs(STA_ABS, 0x2007)
        a.imm(LDX_IMM, 0x02)
        a.abs_label(JSR, "delay_x")
        a.emit(DEY)
        a.br(BNE, "m0_chr")
    a.abs_label(JMP_ABS, "nmi_finish")

    # Mode 1: Spaced $2007 reads from $0000 (A12=0), $1000 (A12=1), $2000 (NT), $3F00 (palette)
    # with rendering ON, folding every read byte into $02 and writing $02 to nametable.
    a.label("m1")
    a.imm(CMP_IMM, 0x01)
    a.br(BEQ, "m1_go")
    a.abs_label(JMP_ABS, "m2")
    a.label("m1_go")
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    for tag, hi in (("r0", 0x00), ("r1", 0x10), ("r2", 0x20), ("r3", 0x3F)):
        a.imm(LDA_IMM, hi)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDA_ZP, 0x00)
        a.imm(AND_IMM, 0x1F)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDY_IMM, 0x06)
        a.label("m1_" + tag)
        a.abs(LDA_ABS, 0x2007)
        a.emit(CLC)
        a.imm(ADC_IMM, 0x07)
        a.abs(STA_ABSX, 0x0300)
        a.imm(STA_ZP, 0x02)
        a.imm(LDX_IMM, 0x02)
        a.abs_label(JSR, "delay_x")
        a.emit(DEY)
        a.br(BNE, "m1_" + tag)
    a.abs_label(JMP_ABS, "nmi_finish")

    # Mode 2: Rendering OFF during VBlank, +32 increment ($84), spaced palette & nametable writes+reads,
    # then rendering ON before pre-render.
    a.label("m2")
    a.imm(CMP_IMM, 0x02)
    a.br(BEQ, "m2_go")
    a.abs_label(JMP_ABS, "m3")
    a.label("m2_go")
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)  # rendering OFF
    a.imm(LDA_IMM, 0x84)  # +32 increment
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x01)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x08)
    a.label("m2_pal")
    a.imm(LDA_ZP, 0x00)
    a.emit(CLC)
    a.imm(ADC_IMM, 0x05)
    a.imm(AND_IMM, 0x3F)
    a.abs(STA_ABS, 0x2007)
    a.imm(LDX_IMM, 0x03)
    a.abs_label(JSR, "delay_x")
    a.abs(LDA_ABS, 0x2007)
    a.imm(STA_ZP, 0x02)
    a.imm(LDX_IMM, 0x03)
    a.abs_label(JSR, "delay_x")
    a.emit(DEY)
    a.br(BNE, "m2_pal")
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x0A)
    a.label("m2_nt")
    a.emit(TYA)
    a.abs(STA_ABS, 0x2007)
    a.imm(LDX_IMM, 0x02)
    a.abs_label(JSR, "delay_x")
    a.emit(DEY)
    a.br(BNE, "m2_nt")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)  # rendering back ON
    a.abs_label(JMP_ABS, "nmi_finish")

    # Mode 3: Tight back-to-back $2007 writes/reads, INC $2007 (RMW -> next_access > 0), and
    # toggling rendering OFF/ON right beside $2007 writes (mask_delay overlapping ppudata_read_pending).
    a.label("m3")
    a.imm(CMP_IMM, 0x03)
    a.br(BEQ, "m3_go")
    a.abs_label(JMP_ABS, "m4")
    a.label("m3_go")
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x22)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0xA5)
    a.abs(STA_ABS, 0x2007)
    a.abs(STA_ABS, 0x2007)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)  # toggle OFF immediately after $2007 write
    a.abs(LDA_ABS, 0x2007)
    a.abs(LDA_ABS, 0x2007)
    a.imm(STA_ZP, 0x02)
    a.abs(INC_ABS, 0x2007)  # RMW: writes $2007 on two consecutive CPU cycles (next_access > 0!)
    a.imm(LDX_IMM, 0x04)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)  # toggle ON immediately before $2007 write
    a.abs(STA_ABS, 0x2007)
    a.imm(LDX_IMM, 0x04)
    a.abs_label(JSR, "delay_x")
    a.abs(INC_ABS, 0x2007)
    a.abs_label(JMP_ABS, "nmi_finish")

    # Mode 4: Address wrap around $3FE0 -> $4000 and $7FE0 -> $0000 (+32 increment),
    # alternating rendering OFF and ON.
    a.label("m4")
    a.imm(CMP_IMM, 0x04)
    a.br(BEQ, "m4_go")
    a.abs_label(JMP_ABS, "m5")
    a.label("m4_go")
    a.imm(LDA_IMM, 0x84)  # +32 increment
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0xC0)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x06)
    a.label("m4_w")
    a.emit(TYA)
    a.abs(STA_ABS, 0x2007)
    a.imm(LDX_IMM, 0x03)
    a.abs_label(JSR, "delay_x")
    a.emit(DEY)
    a.br(BNE, "m4_w")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDA_IMM, 0x7F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0xC0)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x06)
    a.label("m4_r")
    a.abs(LDA_ABS, 0x2007)
    a.imm(STA_ZP, 0x02)
    a.imm(LDX_IMM, 0x03)
    a.abs_label(JSR, "delay_x")
    a.emit(DEY)
    a.br(BNE, "m4_r")
    a.abs_label(JMP_ABS, "nmi_finish")

    # Mode 5: Long sweep ~1,800..3,400 cycles into VBlank with rendering ON:
    # - PAL: crosses line 265 into forced OAM refresh (265..=310) during $2007 writes/reads!
    # - NTSC: crosses end of VBlank into pre-render line 261 & line 0!
    # - Dendy: crosses end of VBlank into pre-render line 311!
    a.label("m5")
    a.imm(CMP_IMM, 0x05)
    a.br(BEQ, "m5_go")
    a.abs_label(JMP_ABS, "m6")
    a.label("m5_go")
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.imm(LDX_IMM, 0x00)  # 1,280 cycles
    a.abs_label(JSR, "delay_x")
    a.imm(LDX_IMM, 0x68)  # +520 = ~1,800 cycles (~17 lines into VBlank)
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x20)
    a.label("m5_loop")
    a.emit(TYA)
    a.abs(STA_ABS, 0x2007)
    a.imm(LDX_IMM, 0x04)  # ~32 cycles
    a.abs_label(JSR, "delay_x")
    a.abs(LDA_ABS, 0x2007)
    a.imm(STA_ZP, 0x02)
    a.imm(LDX_IMM, 0x03)
    a.abs_label(JSR, "delay_x")
    a.emit(DEY)
    a.br(BNE, "m5_loop")
    a.abs_label(JMP_ABS, "nmi_finish")

    # Mode 6: Same long sweep into PAL lines 265..=310 / NTSC pre-render, with rendering OFF
    # throughout the $2007 accesses, then switched back ON afterward.
    a.label("m6")
    a.imm(CMP_IMM, 0x06)
    a.br(BEQ, "m6_go")
    a.abs_label(JMP_ABS, "m7")
    a.label("m6_go")
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2001)  # rendering OFF
    a.imm(LDX_IMM, 0x00)
    a.abs_label(JSR, "delay_x")
    a.imm(LDX_IMM, 0x80)  # ~1,920 cycles
    a.abs_label(JSR, "delay_x")
    a.imm(LDA_IMM, 0x21)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x1E)
    a.label("m6_loop")
    a.emit(TYA)
    a.imm(EOR_IMM, 0x33)
    a.abs(STA_ABS, 0x2007)
    a.imm(LDX_IMM, 0x04)
    a.abs_label(JSR, "delay_x")
    a.abs(LDA_ABS, 0x2007)
    a.imm(STA_ZP, 0x02)
    a.imm(LDX_IMM, 0x03)
    a.abs_label(JSR, "delay_x")
    a.emit(DEY)
    a.br(BNE, "m6_loop")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.abs_label(JMP_ABS, "nmi_finish")

    # Mode 7: Do an immediate $2007 write+read right at the start of NMI, and arm $05 = 1
    # so the idle loop sweeps $2007 across line 240 and VBlank start dot (241, 1)/(291, 1).
    a.label("m7")
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2007)
    a.imm(LDX_IMM, 0x02)
    a.abs_label(JSR, "delay_x")
    a.abs(LDA_ABS, 0x2007)
    a.imm(STA_ZP, 0x02)
    a.imm(LDA_IMM, 0x01)
    a.imm(STA_ZP, 0x05)

    # Common NMI tail: write checksum $02 into nametable $2000+frame, reset scroll and PPUCTRL/PPUMASK.
    a.label("nmi_finish")
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2007)
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)  # OAM DMA
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x04)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # ---- IRQ handler (MMC3) ----
    a.label("irq")
    a.emit(PHA)
    a.imm(INC_ZP, 0x04)
    if mapper == 4:
        a.abs(STA_ABS, 0xE000)
        a.imm(LDA_ZP, 0x04)
        a.emit(ASL_A)
        a.abs(STA_ABS, 0x2005)
        a.abs(STA_ABS, 0x2005)
    a.emit(PLA, RTI)

    bank = a.finish(8192, "nmi", "reset", "irq")
    if mapper == 0:
        # 16 KiB PRG + 8 KiB CHR-RAM (chr_data=b"").
        return ines(_noise(8192, 300) + bank, b"", mapper=0, flags6=1)
    if mapper == 1:
        prg = _noise(24576, 302) + bank
        return ines(prg, _opaque_chr(16384, 303), mapper=1, flags6=0)
    if mapper == 4:
        prg = _noise(24576, 304) + bank
        return ines(prg, _opaque_chr(16384, 305), mapper=4, flags6=0)
    raise ValueError(mapper)


def _cycles_for_lines(region, lines):
    """Whole CPU cycles spanning `lines` scanlines in `region`."""
    if region == "pal":
        return (lines * 341 * 5) // 16
    return (lines * 341) // 3


def _emit_fine_delay_table(a):
    """Emit a subroutine `delay_a` that waits `27 + A` cycles for `A in 0..127` (plus JSR 6):
    splits `A` into `2*(A>>1)` via a NOP sled plus a 1-cycle branch on bit 0."""
    # `delay_a`: A = 0..127. Uses X.
    # If bit 0 set: 3 cycles (BNE taken) vs 2 cycles (not taken) -> +1 cycle!
    # Then `X = A >> 1`: loop `DEX; BNE` takes `5*X - 1` cycles? Wait: even simpler,
    # an exact 1-cycle-resolution delay via `delay_a`:
    #   AND #$7F -> LSR A -> BCC even (2/3 cyc) -> NOP (2) =>Wait:
    #   If bit 0 == 0: BCC taken = 3 cycles.
    #   If bit 0 == 1: BCC not taken (2) + BIT $00 (3) = 5 cycles -> diff 2! Not 1!
    # Exact 1-cycle parity trick on 6502:
    #   `LSR A` puts bit 0 in C. `BCS +0` (2 cycles if C=0, 3 cycles if C=1!!)!
    # Exact 2-cycle step: `LSR A` puts bit 1 in C: `BCC +2; NOP` (3 cycles if C=0, 4 cycles if C=1 -> +1!)
    # Better: use 7 bits of A directly via `LSR A` + binary-weighted delays!
    #   bit 0 (weight 1): LSR A; BCS +0        (C=0: 2 cyc, C=1: 3 cyc -> +1)
    #   bit 1 (weight 2): LSR A; BCC +2; NOP   (Wait: C=0 -> 3 cyc, C=1 -> 2+2=4 -> +1; use BCS +2; NOP; BCC +2; ...
    # Even simpler:
    #   bit 0 (+1): LSR A; BCS +0                  (0: 2, 1: 3 -> +1)
    #   bit 1 (+2): LSR A; BCC +3; JMP next        (0: 3, 1: 2+3=5 -> +2!)
    #   bit 2 (+4): LSR A; BCC +4; NOP; NOP        (0: 3, 1: 2+2+2=6 -> +3; add BIT $00 -> +4!)
    #   rest (A>>3, weight 8): TAX; BEQ done; loop: NOP (2)+BIT $00 (3)? No, DEX(2)+BNE(3)+BIT $00(3) = 8 cyc/iter!
    a.label("delay_a")
    # Bit 0: +1 cycle when set.
    a.emit(LSR_A)
    a.emit(0xB0, 0x00)  # BCS +0 (2 if C=0, 3 if C=1)
    # Bit 1: +2 cycles when set.
    a.emit(LSR_A)
    a.br(0x90, "da_b2")  # BCC (3 if C=0, 2 if C=1)
    a.abs_label(JMP_ABS, "da_b2")  # 3 cycles -> total 5 vs 3 (+2)
    a.label("da_b2")
    # Bit 2: +4 cycles when set.
    a.emit(LSR_A)
    a.br(0x90, "da_b3")  # BCC (3 if C=0, 2 if C=1)
    a.emit(0x24, 0x00)   # BIT $00 (3 cycles)
    a.emit(NOP)          # 2 cycles -> total 7 vs 3 (+4)
    a.label("da_b3")
    # Remaining bits (A >> 3), each unit = +8 cycles.
    a.emit(TAX)
    a.br(BEQ, "da_done")
    a.label("da_loop")
    a.emit(0x24, 0x00)   # BIT $00 (3)
    a.emit(DEX)          # (2)
    a.br(BNE, "da_loop") # (3 taken -> 8/iter)
    a.label("da_done")
    a.emit(RTS)


def build_dark_lines_rom(mapper=0, region="ntsc"):
    """Builds a synthetic ROM exercising multi-line dark stretches (`many::dark_lines` and
    `dots::stretch`) across NROM (0), MMC3 (4), and FME-7 (69) on NTSC, PAL, and Dendy:
    - Rendering switched off mid-picture across every cycle/dot position of a line (sweeping
      0..127 CPU cycles via exact 1-cycle-resolution `delay_a` across 3 stretches per frame),
      then switched back on several lines later.
    - Varied sprite X positions on the last drawn line (including X=0, 1, 5, 8, 128, 250, 255)
      and both 8x8 and 8x16 sprite sizes (`PPUCTRL` bit 5).
    - Short 1..6 dot dark stretches starting around dots 256..340/0..5 with X=0 sprite latched
      (pinning `shown_before(to) - shown_before(from) == 0`).
    - Palette address in `v` (`$3F01..$3F1F`) while off, and greyscale + emphasis bits set
      while off (`$01`, `$21`, `$61`, `$A1`, `$E1`), both separately and combined.
    - Whole dark pictures (line 0 through line 240 dot 0, covering PAL/Dendy line 0 border
      and exact handoff to `many::blank` at `(240, 0)`).
    - Rendering switched back on in the last picture line (line 239).
    - Cycle-counting IRQs on MMC3 and FME-7 firing in and around dark stretches.
    https://www.nesdev.org/wiki/PPU_rendering#Line-by-line_timing
    https://www.nesdev.org/wiki/PPU_palettes#The_background_palette_hack
    https://www.nesdev.org/wiki/Sunsoft_FME-7"""
    a = Asm(0xE000)

    # Zero-page layout:
    # $00: frame counter
    # $01: mode (frame & 7)
    # $02: PPUCTRL base for this frame (toggles 8x8 / 8x16 sprites)
    # $03: dark PPUMASK value (0x00, 0x01, 0x21, 0x61, 0xA1, 0xE1)
    # $04: IRQ counter
    # $05: sweeping fine offset (0..127, advances by 3 each frame -> covers all 114 cycles in 48 frames!)
    # $06: temp loop counter

    _emit_fine_delay_table(a)

    # Medium delay: delays 5*X + 12 cycles (X = 1..255).
    a.label("delay_x")
    a.emit(DEX)
    a.br(BNE, "delay_x")
    a.emit(RTS)

    # Long delay: delays ~Y * (5*256 + 17) cycles (~1297 * Y cycles).
    a.label("delay_long_y")
    a.imm(LDX_IMM, 0x00)
    a.label("dly_inner")
    a.emit(DEX)
    a.br(BNE, "dly_inner")
    a.emit(DEY)
    a.br(BNE, "delay_long_y")
    a.emit(RTS)

    a.label("reset")
    a.emit(SEI, CLD)
    a.imm(LDX_IMM, 0xFF)
    a.emit(TXS)
    a.imm(LDA_IMM, 0x40)
    a.abs(STA_ABS, 0x4017)  # inhibit APU frame IRQ
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x4015)
    a.abs(STA_ABS, 0x2000)
    a.abs(STA_ABS, 0x2001)
    a.imm(STA_ZP, 0x00)
    a.imm(STA_ZP, 0x04)
    a.imm(STA_ZP, 0x05)

    if mapper == 4:
        a.abs(STA_ABS, 0xE000)  # MMC3 IRQ off
        for reg, bank in ((0, 0), (1, 2), (2, 4), (3, 5), (4, 6), (5, 7)):
            a.imm(LDA_IMM, reg)
            a.abs(STA_ABS, 0x8000)
            a.imm(LDA_IMM, bank)
            a.abs(STA_ABS, 0x8001)
    elif mapper == 69:
        # FME-7: map CHR banks 0..7, vertical mirroring, IRQ off.
        for cmd in range(8):
            a.imm(LDA_IMM, cmd)
            a.abs(STA_ABS, 0x8000)
            a.imm(LDA_IMM, cmd)
            a.abs(STA_ABS, 0xA000)
        a.imm(LDA_IMM, 0x0C)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0xA000)
        a.imm(LDA_IMM, 0x0D)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0xA000)

    # Wait 2 VBlanks for PPU warmup.
    for w in ("wait_vbl1", "wait_vbl2"):
        a.label(w)
        a.abs(BIT_ABS, 0x2002)
        a.br(BPL, w)

    # Fill nametable 0 ($2000..$23FF) with varied tiles.
    a.imm(LDA_IMM, 0x20)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDY_IMM, 0x04)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_nt")
    a.emit(TXA)
    a.imm(EOR_IMM, 0x3C)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.br(BNE, "fill_nt")
    a.emit(DEY)
    a.br(BNE, "fill_nt")

    # Fill palettes ($3F00..$3F1F) with 32 distinct non-black colors so palette-in-v stands out.
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDX_IMM, 0x00)
    a.label("fill_pal")
    a.emit(TXA, CLC)
    a.imm(ADC_IMM, 0x11)
    a.imm(AND_IMM, 0x3F)
    a.abs(STA_ABS, 0x2007)
    a.emit(INX)
    a.imm(CMP_IMM, 0x20)
    a.br(BNE, "fill_pal")

    # Populate OAM at $0200..$02FF:
    # - Sprite 0 at Y=8, tile=1, attr=0, X=8 (reliable sprite 0 hit sync).
    # - Sprites 1..7 at Y=23 (drawn on line 24!) with X=0, 1, 5, 8, 128, 250, 255!
    # - Sprites 8..14 at Y=71 (drawn on line 72!) with X=0, 2, 7, 16, 80, 248, 254!
    # - Sprites 15..21 at Y=127 (drawn on line 128!) with X=0, 3, 9, 32, 160, 251, 255!
    # - Sprites 22..25 at Y=238 (drawn on line 239!) with X=0, 4, 100, 255!
    a.imm(LDA_IMM, 0xFF)
    a.imm(LDX_IMM, 0x00)
    a.label("clr_oam")
    a.abs(STA_ABSX, 0x0200)
    a.emit(INX)
    a.br(BNE, "clr_oam")

    oam_entries = [
        (8, 1, 0, 8),
        (23, 2, 0, 0), (23, 3, 1, 1), (23, 4, 2, 5), (23, 5, 3, 8),
        (23, 6, 0, 128), (23, 7, 1, 250), (23, 8, 2, 255),
        (51, 2, 1, 0), (51, 3, 2, 2), (51, 4, 3, 7), (51, 5, 0, 16),
        (51, 6, 1, 80), (51, 7, 2, 248), (51, 8, 3, 254),
        (79, 2, 2, 0), (79, 3, 3, 3), (79, 4, 0, 9), (79, 5, 1, 32),
        (79, 6, 2, 160), (79, 7, 3, 251), (79, 8, 0, 255),
        (238, 2, 0, 0), (238, 3, 1, 4), (238, 4, 2, 100), (238, 5, 3, 255),
    ]
    for idx, (y, tile, attr, x) in enumerate(oam_entries):
        for off, val in enumerate((y, tile, attr, x)):
            a.imm(LDA_IMM, val)
            a.abs(STA_ABS, 0x0200 + 4 * idx + off)

    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x80)
    a.abs(STA_ABS, 0x2000)
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)
    a.emit(CLI)

    a.label("idle")
    a.abs_label(JMP_ABS, "idle")

    # ---- NMI handler: drives every dark-lines test mode ----
    a.label("nmi")
    a.emit(PHA, TXA, PHA, TYA, PHA)
    a.imm(INC_ZP, 0x00)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x07)
    a.imm(STA_ZP, 0x01)

    # Toggle 8x8 vs 8x16 sprites (`PPUCTRL` bit 5) every other frame!
    # Keep BG=$0000, SPR=$1000 (`$08`) so MMC3 clocks A12 on lit lines.
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x01)
    a.br(BEQ, "spr_8x8")
    a.imm(LDA_IMM, 0xA8)  # NMI + 8x16 + SPR $1000
    a.br(BNE, "set_ctrl")
    a.label("spr_8x8")
    a.imm(LDA_IMM, 0x88)  # NMI + 8x8 + SPR $1000
    a.label("set_ctrl")
    a.imm(STA_ZP, 0x02)

    # Pick dark PPUMASK (bits 3 & 4 = 0, varying greyscale & emphasis bits).
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x07)
    a.emit(TAX)
    a.abs_label(LDA_ABSX, "dark_mask_tbl")
    a.imm(STA_ZP, 0x03)

    # Upload OAM DMA, set scroll & PPUCTRL.
    a.imm(LDA_IMM, 0x02)
    a.abs(STA_ABS, 0x4014)
    a.abs(BIT_ABS, 0x2002)
    a.imm(LDA_ZP, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_IMM, 0x00)
    a.abs(STA_ABS, 0x2005)
    a.imm(LDA_ZP, 0x02)
    a.abs(STA_ABS, 0x2000)

    # Arm board IRQ for this frame (MMC3 or FME-7).
    if mapper == 4:
        a.abs(STA_ABS, 0xE000)
        a.imm(LDA_ZP, 0x00)
        a.imm(AND_IMM, 0x07)
        a.emit(CLC)
        a.imm(ADC_IMM, 0x02)
        a.abs(STA_ABS, 0xC000)
        a.abs(STA_ABS, 0xC001)
        a.abs(STA_ABS, 0xE001)
    elif mapper == 69:
        # FME-7 CPU-cycle down-counter: arm to fire mid-picture (~3000..8000 cycles after NMI).
        a.imm(LDA_IMM, 0x0E)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_ZP, 0x05)
        a.emit(ASL_A)
        a.abs(STA_ABS, 0xA000)
        a.imm(LDA_IMM, 0x0F)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_ZP, 0x00)
        a.imm(AND_IMM, 0x03)
        a.emit(CLC)
        a.imm(ADC_IMM, 0x10)  # $1000..$13FF (~4096..5120 cycles -> fires right in dark stretches!)
        a.abs(STA_ABS, 0xA000)
        a.imm(LDA_IMM, 0x0D)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_IMM, 0x81)  # counter enable + IRQ enable
        a.abs(STA_ABS, 0xA000)

    # Advance sweeping fine delay `$05` by 1 each frame (and use `$05`, `$05+38`, `$05+76`!).
    a.imm(INC_ZP, 0x05)
    a.imm(LDA_ZP, 0x05)
    a.imm(AND_IMM, 0x7F)
    a.imm(STA_ZP, 0x05)

    # ---- Mode 5: Whole dark picture (rendering OFF for ALL 240 lines, line 0 to line 240 dot 0!) ----
    a.imm(LDA_ZP, 0x01)
    a.imm(CMP_IMM, 0x05)
    a.br(BNE, "not_mode5")
    # Point `v` at a palette entry on half of mode-5 frames, keep nametable on the other half.
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x08)
    a.br(BEQ, "m5_nop")
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.imm(ORA_IMM, 0x01)
    a.abs(STA_ABS, 0x2006)
    a.label("m5_nop")
    a.imm(LDA_ZP, 0x03)  # dark PPUMASK (with greyscale/emphasis bits varying!)
    a.abs(STA_ABS, 0x2001)
    a.abs_label(JMP_ABS, "nmi_done")

    # All other modes start the frame with rendering ON so sprite 0 at (8, 8) gives exact sync!
    a.label("not_mode5")
    a.imm(LDA_IMM, 0x1E)
    a.abs(STA_ABS, 0x2001)

    # Wait for sprite 0 hit clear (pre-render dot 1) then sprite 0 hit set (line 8).
    a.label("wait_s0_clr")
    a.abs(BIT_ABS, 0x2002)
    a.br(BVS, "wait_s0_clr")
    a.label("wait_s0_set")
    a.abs(BIT_ABS, 0x2002)
    a.br(BVC, "wait_s0_set")

    # Delay ~15 lines to reach line 24 (where sprites 1..7 with X=0,1,5,8,128,250,255 are latched!).
    # 15 lines: NTSC/Dendy = 1705 cycles (338*5), PAL = 1598 cycles (317*5).
    # Split into 2 `delay_x` calls so X stays <= 255.
    line15_x = (_cycles_for_lines(region, 15) - 40) // 10
    a.imm(LDX_IMM, line15_x)
    a.abs_label(JSR, "delay_x")
    a.imm(LDX_IMM, line15_x)
    a.abs_label(JSR, "delay_x")

    # ---- Mode 6: Dark from line 24 all the way to line 239, then switch ON IN LINE 239! ----
    a.imm(LDA_ZP, 0x01)
    a.imm(CMP_IMM, 0x06)
    a.br(BNE, "not_mode6")
    a.imm(LDA_ZP, 0x05)
    a.abs_label(JSR, "delay_a")
    a.imm(LDA_ZP, 0x03)  # turn rendering OFF (with dark mask bits)
    a.abs(STA_ABS, 0x2001)
    # Wait ~214 lines to land inside line 239!
    c214 = _cycles_for_lines(region, 214)
    y214 = max(1, (c214 - 400) // 1297)
    a.imm(LDY_IMM, y214)
    a.abs_label(JSR, "delay_long_y")
    a.imm(LDA_IMM, 0x1E)  # switch back ON in the last picture line (line 239)!
    a.abs(STA_ABS, 0x2001)
    a.abs_label(JMP_ABS, "nmi_done")

    # ---- Mode 7: Switch OFF mid-picture (line 24 + sweep) and stay OFF to (240, 0) & blank! ----
    a.label("not_mode6")
    a.imm(CMP_IMM, 0x07)
    a.br(BNE, "mid_stretches")
    a.imm(LDA_ZP, 0x05)
    a.abs_label(JSR, "delay_a")
    a.imm(LDA_ZP, 0x03)
    a.abs(STA_ABS, 0x2001)
    # Set palette address in `v` on half of mode-7 frames.
    a.imm(LDA_IMM, 0x3F)
    a.abs(STA_ABS, 0x2006)
    a.imm(LDA_ZP, 0x00)
    a.imm(AND_IMM, 0x1F)
    a.abs(STA_ABS, 0x2006)
    a.abs_label(JMP_ABS, "nmi_done")

    # ---- Modes 0..4: Three off/on stretches per frame covering ALL 114 cycles of a line! ----
    # Offsets `$05`, `($05 + 38) & 127`, `($05 + 76) & 127` cover every cycle of the scanline
    # across 48 frames, hitting dots 0, 1..5, 6..255, 256..261, 262..338, 339, 340!
    a.label("mid_stretches")
    for s_idx, (off_add, gap_lines) in enumerate(((0, 0), (38, 19), (76, 19))):
        if gap_lines:
            gx = (_cycles_for_lines(region, gap_lines) - 40) // 10
            assert 1 <= gx <= 255, gx
            a.imm(LDX_IMM, gx)
            a.abs_label(JSR, "delay_x")
            a.imm(LDX_IMM, gx)
            a.abs_label(JSR, "delay_x")
        a.imm(LDA_ZP, 0x05)
        if off_add:
            a.emit(CLC)
            a.imm(ADC_IMM, off_add)
            a.imm(AND_IMM, 0x7F)
        a.abs_label(JSR, "delay_a")

        # Turn rendering OFF with `dark_mask` (greyscale/emphasis bits in modes 2/3, $00 in 0/1/4).
        a.imm(LDA_ZP, 0x03)
        a.abs(STA_ABS, 0x2001)

        # In modes 1 and 3: point `v` into palette RAM (`$3F01..$3F1F`) while dark!
        a.imm(LDA_ZP, 0x01)
        a.imm(AND_IMM, 0x01)
        a.br(BEQ, f"s{s_idx}_nov")
        a.imm(LDA_IMM, 0x3F)
        a.abs(STA_ABS, 0x2006)
        a.imm(LDA_ZP, 0x00)
        a.emit(CLC)
        a.imm(ADC_IMM, 3 + s_idx * 5)
        a.imm(AND_IMM, 0x1F)
        a.abs(STA_ABS, 0x2006)
        a.label(f"s{s_idx}_nov")

        # In mode 4: short dark stretch (~10 CPU cycles = ~30 dots) so stretches starting in
        # dots 257..340 stay inside the non-counting tail (`shown_before` diff == 0 with X=0)!
        # In modes 0..3: multi-line dark stretch (~8..10 scanlines -> `many::dark_lines` crosses lines!).
        a.imm(LDA_ZP, 0x01)
        a.imm(CMP_IMM, 0x04)
        a.br(BNE, f"s{s_idx}_long")
        a.emit(NOP, NOP)
        a.imm(LDA_IMM, 0x1E)
        a.abs(STA_ABS, 0x2001)
        a.br(BNE, f"s{s_idx}_after")
        a.label(f"s{s_idx}_long")
        # Multi-line dark delay: ~8..10 lines (sweeping end dot too via `$05`!).
        d8 = (_cycles_for_lines(region, 8 + s_idx) - 30) // 10
        assert 1 <= d8 <= 255, d8
        a.imm(LDX_IMM, d8)
        a.abs_label(JSR, "delay_x")
        a.imm(LDX_IMM, d8)
        a.abs_label(JSR, "delay_x")
        a.imm(LDA_ZP, 0x05)
        a.imm(AND_IMM, 0x1F)
        a.abs_label(JSR, "delay_a")

        # Restore scroll and turn rendering back ON!
        a.abs(BIT_ABS, 0x2002)
        a.imm(LDA_ZP, 0x00)
        a.abs(STA_ABS, 0x2005)
        a.imm(LDA_IMM, 0x20 + s_idx * 0x30)
        a.abs(STA_ABS, 0x2005)
        a.imm(LDA_IMM, 0x1E)
        a.abs(STA_ABS, 0x2001)
        a.label(f"s{s_idx}_after")

    a.label("nmi_done")
    a.emit(PLA, TAY, PLA, TAX, PLA, RTI)

    # ---- IRQ handler (MMC3 / FME-7) ----
    a.label("irq")
    a.emit(PHA)
    a.imm(INC_ZP, 0x04)
    if mapper == 4:
        a.abs(STA_ABS, 0xE000)  # ack & stop MMC3 IRQ
    elif mapper == 69:
        # Ack FME-7 IRQ and stop counter.
        a.imm(LDA_IMM, 0x0D)
        a.abs(STA_ABS, 0x8000)
        a.imm(LDA_IMM, 0x00)
        a.abs(STA_ABS, 0xA000)
    a.emit(PLA, RTI)

    # Dark PPUMASK table: 0x00 (plain), 0x01 (grey), 0x20/0x40/0x80/0xE1 (emphasis + grey),
    # all with bits 3 & 4 clear so rendering stays OFF.
    a.label("dark_mask_tbl")
    a.emit(0x00, 0x00, 0xE1, 0x61, 0x00, 0xA1, 0x21, 0x41)

    bank = a.finish(8192, "nmi", "reset", "irq")
    if mapper == 0:
        return ines(_noise(8192, 400) + bank, _opaque_chr(8192, 401), mapper=0, flags6=1)
    if mapper == 4:
        prg = _noise(24576, 402) + bank
        return ines(prg, _opaque_chr(16384, 403), mapper=4, flags6=0)
    if mapper == 69:
        prg = _noise(24576, 404) + bank
        return ines(prg, _opaque_chr(16384, 405), mapper=69, flags6=0)
    raise ValueError(mapper)


if __name__ == "__main__":
    unittest.main()
