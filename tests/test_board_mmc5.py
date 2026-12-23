"""Tests for Nintendo MMC5 / ExROM (iNES mapper 5).

Tests cover PRG banking modes, PRG RAM write protection, CHR banking modes,
10-bit `$5130` upper CHR bits, 8x16 sprite/BG CHR split (`$5120-$5127` vs
`$5128-$512B`), `$2000`/`$2001` exact-address bus snooping, ExRAM modes 0–3
(including mode 1 ExGrafix per-tile palettes and 4 KiB CHR banks, and mode 0/1
in-frame CPU write gating), nametable mapping (`$5105`), fill mode (`$5106-$5107`),
8x8->16 multiplier (`$5205-$5206`), scanline IRQ & in-frame detection
(`$5203-$5204` read-clear, `$FFFA`/`$FFFB` clear, M2 idle clear), and savestate
round-trips.

Hardware reference: https://www.nesdev.org/wiki/MMC5
"""
import hashlib
import os
import re
import subprocess
import tempfile
import unittest

from cart_helpers import byte_at, info_cmd, nes2, parse_info, run_cartcheck, tagged_banks
from harness import STATECHECK, ratnes
from screen_pictures import decode_png

# 2C02G_wiki.pal RGB tuples matching `src/png.rt`.
RGB_RED = (0xC7, 0x2E, 0x00)     # $16
RGB_GREEN = (0x2D, 0xEB, 0x46)   # $2A
RGB_BLUE = (0x4B, 0x30, 0xFF)    # $12
RGB_YELLOW = (0xC6, 0xCC, 0x00)  # $28
RGB_CYAN = (0x55, 0xBF, 0xFF)    # $21
RGB_WHITE = (0xFF, 0xFF, 0xFF)   # $30


def _parse_peeks(stdout_bytes):
    out = {}
    for line in stdout_bytes.decode("utf-8", errors="replace").splitlines():
        if line.startswith("peek "):
            k, v = line[5:].split("=", 1)
            out[k.upper()] = int(v, 16)
    return out


class _Asm:
    """Minimal 6502 emitter for synthetic MMC5 test ROMs."""

    def __init__(self, origin=0xE000):
        self.origin = origin
        self.buf = bytearray()
        self.labels = {}
        self.fixups = []

    @property
    def pc(self):
        return self.origin + len(self.buf)

    def label(self, name):
        self.labels[name] = self.pc

    def emit(self, *bs):
        self.buf.extend(bs)

    def op_abs(self, opcode, addr):
        self.emit(opcode, addr & 0xFF, (addr >> 8) & 0xFF)

    def lda_imm(self, v): self.emit(0xA9, v & 0xFF)
    def ldx_imm(self, v): self.emit(0xA2, v & 0xFF)
    def ldy_imm(self, v): self.emit(0xA0, v & 0xFF)
    def lda_zp(self, a): self.emit(0xA5, a & 0xFF)
    def sta_zp(self, a): self.emit(0x85, a & 0xFF)
    def inc_zp(self, a): self.emit(0xE6, a & 0xFF)
    def lda_abs(self, a): self.op_abs(0xAD, a)
    def sta_abs(self, a): self.op_abs(0x8D, a)
    def stx_abs(self, a): self.op_abs(0x8E, a)
    def sty_abs(self, a): self.op_abs(0x8C, a)
    def sta_abs_x(self, a): self.op_abs(0x9D, a)
    def bit_abs(self, a): self.op_abs(0x2C, a)
    def inx(self): self.emit(0xE8)
    def dex(self): self.emit(0xCA)
    def sei(self): self.emit(0x78)
    def cli(self): self.emit(0x58)
    def cld(self): self.emit(0xD8)
    def txs(self): self.emit(0x9A)
    def pha(self): self.emit(0x48)
    def pla(self): self.emit(0x68)
    def nop(self): self.emit(0xEA)
    def rti(self): self.emit(0x40)

    def branch(self, opcode, target):
        self.emit(opcode, 0)
        self.fixups.append(("rel", len(self.buf) - 1, target))

    def bpl(self, target): self.branch(0x10, target)
    def bne(self, target): self.branch(0xD0, target)
    def beq(self, target): self.branch(0xF0, target)

    def jmp(self, target):
        self.emit(0x4C, 0, 0)
        self.fixups.append(("abs", len(self.buf) - 2, target))

    def finish(self):
        for kind, pos, target in self.fixups:
            addr = self.labels[target]
            if kind == "rel":
                rel = addr - (self.origin + pos + 1)
                assert -128 <= rel <= 127, f"branch out of range: {target} ({rel})"
                self.buf[pos] = rel & 0xFF
            else:
                self.buf[pos] = addr & 0xFF
                self.buf[pos + 1] = (addr >> 8) & 0xFF
        return bytes(self.buf)


def _emit_wait_vblanks(a, count=2, prefix="vbl"):
    """Wait `count` VBlanks via $2002 bit 7 so PPU warm-up finishes."""
    a.bit_abs(0x2002)
    for i in range(count):
        lbl = f"{prefix}_{i}"
        a.label(lbl)
        a.bit_abs(0x2002)
        a.bpl(lbl)


def _emit_load_palette(a, entries):
    """Write `entries` bytes starting at PPU $3F00."""
    a.bit_abs(0x2002)
    a.lda_imm(0x3F)
    a.sta_abs(0x2006)
    a.lda_imm(0x00)
    a.sta_abs(0x2006)
    for val in entries:
        a.lda_imm(val)
        a.sta_abs(0x2007)


def _emit_clear_oam_and_sprite0(a, y, tile, attr, x):
    """Fill $0200..$02FF with $EF (off-screen), place sprite 0, and OAM DMA."""
    a.ldx_imm(0x00)
    a.lda_imm(0xEF)
    a.label("oam_clr")
    a.sta_abs_x(0x0200)
    a.inx()
    a.bne("oam_clr")
    for off, val in enumerate((y, tile, attr, x)):
        a.lda_imm(val)
        a.sta_abs(0x0200 + off)
    a.lda_imm(0x00)
    a.sta_abs(0x2003)
    a.lda_imm(0x02)
    a.sta_abs(0x4014)


def _solid_tile(color):
    """Return a 16-byte 2bpp NES tile filled with color index `color` (0..3)."""
    lo = 0xFF if (color & 1) else 0x00
    hi = 0xFF if (color & 2) else 0x00
    return bytes([lo] * 8 + [hi] * 8)


def _build_mmc5_rom(asm, chr_data, nmi_label=None, irq_label=None):
    """Place assembled code at $E000 in a 32 KiB PRG MMC5 NES 2.0 ROM."""
    code = asm.finish()
    assert len(code) <= 0x1FF0
    prg = bytearray(4 * 8192)
    last = 3 * 8192
    prg[last:last + len(code)] = code
    nmi_addr = asm.labels[nmi_label] if nmi_label else asm.origin
    irq_addr = asm.labels[irq_label] if irq_label else asm.origin
    prg[last + 0x1FFA:last + 0x1FFC] = nmi_addr.to_bytes(2, "little")
    prg[last + 0x1FFC:last + 0x1FFE] = asm.origin.to_bytes(2, "little")
    prg[last + 0x1FFE:last + 0x2000] = irq_addr.to_bytes(2, "little")
    return nes2(bytes(prg), chr_data=bytes(chr_data), mapper=5, prg_ram_shift=7)


def _make_mmc5_prg(num_8k_banks):
    """Build `num_8k_banks` 8 KiB PRG ROM banks with tag `0xA0 + bank` at offset 0x0100."""
    out = bytearray()
    for bank in range(num_8k_banks):
        buf = bytearray(tagged_banks(1, 8192, seed=bank + 1))
        buf[0x0000:0x0003] = bytes([0x4C, 0x00, 0xE0])
        buf[0x0100] = (0xA0 + bank) & 0xFF
        if bank == num_8k_banks - 1:
            buf[0x1FFC] = 0x00
            buf[0x1FFD] = 0xE0
        out.extend(buf)
    return bytes(out)


class Mmc5Tests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write_rom(self, image, name="mmc5.nes"):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as out:
            out.write(image)
        return path

    def check_cmds(self, image, cmds, name="mmc5.nes"):
        path = self.write_rom(image, name)
        done = run_cartcheck(path, "\n".join(cmds) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").splitlines()

    def test_mmc5_prg_modes_and_ram_protect(self):
        # 16 x 8 KiB PRG ROM (128 KiB), 32 KiB PRG RAM (shift=9 -> 4 x 8 KiB).
        prg = _make_mmc5_prg(16)
        chr_data = tagged_banks(16, 1024, seed=1)
        img = nes2(prg, chr_data=chr_data, mapper=5, prg_ram_shift=9)

        info = dict(parse_info(info_cmd(self.write_rom(img, "mmc5_info.nes")).stdout))
        self.assertEqual(info["mapper"], "5")
        self.assertEqual(info["board"], "MMC5")

        out = self.check_cmds(img, [
            # Power-on: PRG mode 3, $5117 = $FF (last 8 KiB ROM bank 15 = 0xAF).
            "r E100",
            # PRG RAM write protection: locked at power-on.
            "w 6100 11", "r 6100",
            "w 5102 02", "w 6100 22", "r 6100",
            "w 5103 00", "w 6100 33", "r 6100",
            # Unlock writes: $5102 = %10, $5103 = %01.
            "w 5103 01",
            "w 5113 00", "w 6100 12",
            "w 5113 02", "w 6100 34",
            "w 5113 00", "r 6100",
            "w 5113 02", "r 6100",
            # Mode 3: four 8 KiB banks; bit 7=1 ROM, bit 7=0 RAM ($5117 always ROM).
            "w 5100 03",
            "w 5114 81", "w 5115 82", "w 5116 83", "w 5117 04",
            "r 8100", "r A100", "r C100", "r E100",
            # Map PRG RAM bank 2 at $8000 (0x02) and bank 0 at $C000 (0x00).
            "w 5114 02", "w 5116 00",
            "r 8100", "r C100",
            # Write through $8000 while unlocked, then lock and verify write ignored.
            "w 8100 56", "r 8100",
            "w 5102 00", "w 8100 78", "r 8100",
            # Mode 2: 16 KiB ($5115 bit 0 ignored) + 8 KiB ($5116) + 8 KiB ROM ($5117).
            "w 5100 02", "w 5115 87", "w 5116 89", "w 5117 8B",
            "r 8100", "r A100", "r C100", "r E100",
            # Mode 1: 16 KiB ($5115) + 16 KiB ROM ($5117 bit 0 ignored).
            "w 5100 01", "w 5115 85", "w 5117 8D",
            "r 8100", "r A100", "r C100", "r E100",
            # Mode 0: 32 KiB ROM ($5117 bits 1..0 ignored).
            "w 5100 00", "w 5117 8B",
            "r 8100", "r A100", "r C100", "r E100",
        ])
        self.assertEqual(out, [
            "AF",
            "00", "00", "00",
            "12", "34",
            "A1", "A2", "A3", "A4",
            "34", "12",
            "56", "56",
            "A6", "A7", "A9", "AB",
            "A4", "A5", "AC", "AD",
            "A8", "A9", "AA", "AB",
        ])

    def test_mmc5_chr_modes_sets_and_upper_bits(self):
        # 512 x 1 KiB CHR ROM (512 KiB) so $5130 upper bits (bank >= 256) are distinct.
        prg = _make_mmc5_prg(4)
        chr_data = bytearray(512 * 1024)
        for bank in range(512):
            chr_data[bank * 1024] = bank & 0xFF
            chr_data[bank * 1024 + 1] = (bank >> 8) & 0xFF
        img = nes2(prg, chr_data=bytes(chr_data), mapper=5, prg_ram_shift=7)

        out = self.check_cmds(img, [
            # Mode 3 (1 KiB), Set A ($5120-$5127), latch $5130 = 1 into reg $5120 only.
            "w 5101 03",
            "w 5130 01", "w 5120 2A",   # bank 0x12A
            "w 5130 00", "w 5121 05",   # bank 0x005 (does not disturb $5120)
            "w 5127 1F",                # bank 0x01F
            "pr 0000", "pr 0001", "pr 0400", "pr 0401", "pr 1C00",
            # Set B ($5128-$512B) mirrors $0000-$0FFF and $1000-$1FFF in mode 3. Only with 8x16 sprites
            # is it used at all: https://www.nesdev.org/wiki/MMC5#CHR_Bankswitching_.28.245120-.245130.29
            "w 2000 20",
            "w 5130 01", "w 5128 33",   # bank 0x133
            "w 5130 00", "w 512B 0C",   # bank 0x00C
            "pr 0000", "pr 0001", "pr 1000", "pr 0C00", "pr 1C00",
            # Mode 2 (2 KiB): Set A uses $5121, $5123, $5125, $5127.
            "w 5101 02",
            "w 5121 03", "w 5127 07",
            "pr 0000", "pr 0400", "pr 1800", "pr 1C00",
            # Set B mode 2 uses $5129, $512B mirrored.
            "w 5129 04", "w 512B 08",
            "pr 0000", "pr 0C00", "pr 1000", "pr 1C00",
            # Mode 1 (4 KiB): Set A uses $5123, $5127; Set B uses $512B mirrored.
            "w 5101 01",
            "w 5123 02", "w 5127 05",
            "pr 0000", "pr 0C00", "pr 1000", "pr 1C00",
            "w 512B 06",
            "pr 0000", "pr 0C00", "pr 1000", "pr 1C00",
            # Mode 0 (8 KiB): Set A uses $5127; Set B uses $512B.
            "w 5101 00",
            "w 5127 03",
            "pr 0000", "pr 1C00",
            "w 512B 04",
            "pr 0000", "pr 1C00",
        ])
        self.assertEqual(out, [
            "2A", "01", "05", "00", "1F",
            "33", "01", "33", "0C", "0C",
            "06", "07", "0E", "0F",
            "08", "11", "08", "11",
            "08", "0B", "14", "17",
            "18", "1B", "18", "1B",
            "18", "1F",
            "20", "27",
        ])

    def test_mmc5_exram_modes_nt_mapping_fill_multiplier_and_savestate(self):
        prg = _make_mmc5_prg(4)
        chr_data = tagged_banks(16, 1024, seed=3)
        img = nes2(prg, chr_data=chr_data, mapper=5, prg_ram_shift=7)

        out = self.check_cmds(img, [
            # Multiplier power-on: $FF * $FF = $FE01.
            "r 5205", "r 5206",
            # Multiplier: 0x12 * 0x34 = 0x03A8.
            "w 5205 12", "w 5206 34", "r 5205", "r 5206",
            # $5204 status read and IRQ output when idle.
            "r 5204", "irq",
            # ExRAM mode 2 (CPU R/W): write 0xAB at $5C10, read back.
            "w 5104 02", "w 5C10 AB", "r 5C10",
            # ExRAM mode 3 (CPU read-only): write ignored, read still returns 0xAB.
            "w 5104 03", "w 5C10 CD", "r 5C10",
            # ExRAM mode 0: CPU read is open bus; write while not in-frame writes $00.
            "w 5104 00", "r 5C10", "w 5C10 EF",
            "w 5104 02", "r 5C10",
            # Nametable mapping ($5105): NT0=CIRAM0, NT1=CIRAM1, NT2=ExRAM, NT3=Fill.
            # 0b11_10_01_00 = 0xE4.
            "w 5105 E4",
            "w 5104 00",
            "pw 2005 11", "pw 2405 22", "pw 2810 33",
            "w 5106 77", "w 5107 02",   # fill tile 0x77, attr color 2 -> 0xAA
            "pr 2005", "pr 2405", "pr 2810",
            "pr 2C00", "pr 2FBF", "pr 2FC0", "pr 2FFF",
            # PPU write to fill mode is ignored.
            "pw 2C00 99", "pr 2C00",
            # In ExRAM mode 2, PPU reads of ExRAM return 0x00 and writes are ignored.
            "w 5104 02", "pr 2810", "pw 2810 88", "r 5C10",
            # ExRAM mode 1: PPU can still read/write ExRAM, CPU read is open bus.
            "w 5104 01", "r 5C10", "pr 2810",
        ])
        self.assertEqual(out, [
            "01", "FE",
            "A8", "03",
            "00", "0",
            "AB",
            "AB",
            "--", "00",
            "11", "22", "33",
            "77", "77", "AA", "AA",
            "77",
            "00", "33",
            "--", "33",
        ])

        # Build a tiny MMC5 ROM that continuously updates $5205 (multiplier A)
        # from a register loop independent of power-on RAM, so `statecheck roundtrip`
        # sees a dirty-vs-target difference in `cart.board` at every checkpoint
        # (statecheck::scribble only pokes $8000-$FFFF).
        prg_s = bytearray(_make_mmc5_prg(4))
        last = 3 * 8192
        init_code = bytes([
            0xA9, 0x00,                    # E000: LDA #$00
            0x18,                          # E002: CLC
            0x69, 0x01,                    # E003: ADC #$01
            0x8D, 0x05, 0x52,              # E005: STA $5205
            0x4C, 0x02, 0xE0,              # E008: JMP $E002
        ])
        prg_s[last:last + len(init_code)] = init_code
        img_s = nes2(bytes(prg_s), chr_data=chr_data, mapper=5, prg_ram_shift=7)
        path = self.write_rom(img_s, "mmc5_state.nes")
        done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, text=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def _run_png(self, img, frames=6, name="mmc5_vis.nes", peek=None):
        """The picture after `frames` frames. The programs wait for two vertical blanks and then show
        a still picture; a loop that reads $2002 can miss one, so they get some frames more
        (https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing)."""
        rom = self.write_rom(img, name)
        png = os.path.join(self.dir.name, name + ".png")
        args = ["run", rom, "--region", "ntsc", "--frames", frames, "--png", png]
        if peek:
            args.extend(["--peek", peek])
        res = ratnes(*args)
        self.assertEqual(res.returncode, 0, res.stderr.decode(errors="replace"))
        with open(png, "rb") as f:
            w, h, rows = decode_png(f.read())
        self.assertEqual((w, h), (256, 240))
        return rows, _parse_peeks(res.stdout)

    def test_mmc5_scanline_irq_in_frame_and_exram_gating(self):
        # Pins:
        # - 3-match PPU /RD scanline detection on both even and odd NTSC frames;
        # - $5203 target match sets $5204 bit 7 & asserts /IRQ;
        # - reading $5204 returns bit 7 (pending) | bit 6 (in-frame) and clears bit 7;
        # - NMI vector fetch ($FFFA/$FFFB) & VBlank M2 idle clear in-frame/pending;
        # - ExRAM mode 0 CPU write stores real byte while in-frame, $00 outside rendering.
        a = _Asm(0xE000)
        a.sei()
        a.cld()
        a.ldx_imm(0xFF)
        a.txs()
        a.lda_imm(0x40)
        a.sta_abs(0x4017)   # disable APU frame IRQ
        _emit_wait_vblanks(a, 2)
        a.lda_imm(0x00)
        for zp in range(8):
            a.sta_zp(zp)
        # Seed ExRAM $5C05 = $11, $5C06 = $77 via mode 2, then switch to mode 0.
        a.lda_imm(0x02)
        a.sta_abs(0x5104)
        a.lda_imm(0x11)
        a.sta_abs(0x5C05)
        a.lda_imm(0x77)
        a.sta_abs(0x5C06)
        a.lda_imm(0x00)
        a.sta_abs(0x5104)
        # Arm scanline 40 IRQ and turn on NMI + rendering.
        a.lda_imm(40)
        a.sta_abs(0x5203)
        a.lda_imm(0x80)
        a.sta_abs(0x5204)
        a.lda_imm(0x80)
        a.sta_abs(0x2000)
        a.lda_imm(0x1E)
        a.sta_abs(0x2001)
        a.cli()
        a.label("idle")
        a.jmp("idle")

        a.label("nmi")
        a.pha()
        a.inc_zp(0x00)
        a.lda_abs(0x5204)
        a.sta_zp(0x04)
        # Mode 0 write outside rendering must write $00 into $5C06.
        a.lda_imm(0x00)
        a.sta_abs(0x5104)
        a.lda_imm(0x5A)
        a.sta_abs(0x5C06)
        # Inspect $5C05 and $5C06 via mode 2, then restore mode 0.
        a.lda_imm(0x02)
        a.sta_abs(0x5104)
        a.lda_abs(0x5C05)
        a.sta_zp(0x05)
        a.lda_abs(0x5C06)
        a.sta_zp(0x06)
        a.lda_imm(0x00)
        a.sta_abs(0x5104)
        a.pla()
        a.rti()

        a.label("irq")
        a.pha()
        a.inc_zp(0x01)
        a.lda_abs(0x5204)
        a.sta_zp(0x02)
        a.lda_abs(0x5204)
        a.sta_zp(0x03)
        # Mode 0 write while in-frame must write $5A into $5C05.
        a.lda_imm(0x00)
        a.sta_abs(0x5104)
        a.lda_imm(0x5A)
        a.sta_abs(0x5C05)
        a.pla()
        a.rti()

        rom = self.write_rom(
            _build_mmc5_rom(a, bytes(8 * 1024), nmi_label="nmi", irq_label="irq"),
            "mmc5_irq.nes",
        )
        # Verify IRQ fires exactly once per frame across both even and odd NTSC frames.
        nmis, irqs = [], []
        p = {}
        for frames in (5, 6, 7, 8):
            res = ratnes(
                "run", rom, "--region", "ntsc", "--frames", frames,
                "--peek", "0000,0001,0002,0003,0004,0005,0006",
            )
            self.assertEqual(res.returncode, 0, res.stderr.decode(errors="replace"))
            p = _parse_peeks(res.stdout)
            nmis.append(p["0000"])
            irqs.append(p["0001"])
        self.assertEqual(
            [irqs[i + 1] - irqs[i] for i in range(3)], [1, 1, 1],
            f"expected +1 scanline IRQ per frame (even & odd), got irqs={irqs} nmis={nmis}",
        )
        self.assertEqual(
            [nmis[i + 1] - nmis[i] for i in range(3)], [1, 1, 1],
            f"expected +1 NMI per frame, got nmis={nmis}",
        )
        self.assertEqual(p["0002"], 0xC0, "1st $5204 read in IRQ must have pending+in_frame")
        self.assertEqual(p["0003"], 0x40, "2nd $5204 read must clear pending while keeping in_frame")
        self.assertEqual(p["0004"], 0x00, "$5204 during VBlank/NMI must be $00")
        self.assertEqual(p["0005"], 0x5A, "ExRAM mode 0 write while in-frame must store data")
        self.assertEqual(p["0006"], 0x00, "ExRAM mode 0 write outside rendering must store $00")

        # Verify the scanline-40 IRQ handler enters on scanline 40 (no off-by-one).
        irq_pc = f"{a.labels['irq']:04X}"
        tr = ratnes("run", rom, "--region", "ntsc", "--frames", 4, "--trace")
        self.assertEqual(tr.returncode, 0, tr.stderr.decode(errors="replace"))
        m = re.search(
            rf"^{irq_pc}\s+.*PPU:\s*(\d+),\s*(\d+)",
            tr.stdout.decode("utf-8", errors="replace"),
            re.MULTILINE,
        )
        self.assertIsNotNone(m, f"IRQ handler at ${irq_pc} never traced")
        self.assertEqual(int(m.group(1)), 40, f"expected IRQ on scanline 40, got PPU:{m.group(1)},{m.group(2)}")

    def test_mmc5_irq_zero_target_disable_and_ppumask_clear(self):
        # Subtest 1: $5203 = 0 never triggers scanline IRQ even when enabled.
        a = _Asm(0xE000)
        a.sei()
        a.cld()
        a.ldx_imm(0xFF)
        a.txs()
        a.lda_imm(0x40)
        a.sta_abs(0x4017)   # disable APU frame IRQ
        _emit_wait_vblanks(a, 2)
        a.lda_imm(0x00)
        a.sta_zp(0x00)
        a.sta_zp(0x01)
        a.lda_imm(0x00)
        a.sta_abs(0x5203)
        a.lda_imm(0x80)
        a.sta_abs(0x5204)
        a.lda_imm(0x80)
        a.sta_abs(0x2000)
        a.lda_imm(0x1E)
        a.sta_abs(0x2001)
        a.cli()
        a.label("idle")
        a.jmp("idle")
        a.label("nmi")
        a.inc_zp(0x00)
        a.rti()
        a.label("irq")
        a.inc_zp(0x01)
        a.lda_abs(0x5204)
        a.rti()

        rom0 = self.write_rom(
            _build_mmc5_rom(a, bytes(8 * 1024), nmi_label="nmi", irq_label="irq"),
            "mmc5_irq_zero.nes",
        )
        res0 = ratnes("run", rom0, "--region", "ntsc", "--frames", 5, "--peek", "0000,0001")
        self.assertEqual(res0.returncode, 0, res0.stderr.decode(errors="replace"))
        p0 = _parse_peeks(res0.stdout)
        self.assertGreaterEqual(p0["0000"], 2)
        self.assertEqual(p0["0001"], 0, "$5203 = 0 must never fire scanline IRQ")

        # Subtest 2: $5204 = $00 suppresses /IRQ while still setting bit 7 pending,
        # and writing $2001 = $00 immediately clears in_frame via MMC5 bus snooping.
        b = _Asm(0xE000)
        b.sei()
        b.cld()
        b.ldx_imm(0xFF)
        b.txs()
        b.lda_imm(0x40)
        b.sta_abs(0x4017)   # disable APU frame IRQ
        _emit_wait_vblanks(b, 2)
        b.lda_imm(0x00)
        for zp in range(6):
            b.sta_zp(zp)
        b.lda_imm(40)
        b.sta_abs(0x5203)
        b.lda_imm(0x00)
        b.sta_abs(0x5204)   # IRQ disabled
        b.lda_imm(0x00)
        b.sta_abs(0x2000)
        b.lda_imm(0x1E)
        b.sta_abs(0x2001)
        b.cli()
        b.label("poll")
        b.lda_abs(0x5204)
        b.bpl("poll")       # wait until bit 7 (pending) latches without firing IRQ
        b.sta_zp(0x02)      # $C0
        b.lda_abs(0x5204)
        b.sta_zp(0x03)      # $40 (pending cleared, still in-frame)
        b.lda_imm(0x00)
        b.sta_abs(0x2001)   # disable rendering -> immediately clears in_frame
        b.lda_abs(0x5204)
        b.sta_zp(0x04)      # $00
        b.lda_imm(0x01)
        b.sta_zp(0x05)      # done
        b.label("done")
        b.jmp("done")
        b.label("irq")
        b.inc_zp(0x01)
        b.lda_abs(0x5204)
        b.rti()

        rom1 = self.write_rom(
            _build_mmc5_rom(b, bytes(8 * 1024), irq_label="irq"),
            "mmc5_irq_dis.nes",
        )
        res1 = ratnes("run", rom1, "--region", "ntsc", "--frames", 4, "--peek", "0001,0002,0003,0004,0005")
        self.assertEqual(res1.returncode, 0, res1.stderr.decode(errors="replace"))
        p1 = _parse_peeks(res1.stdout)
        self.assertEqual(p1["0005"], 1, "pending bit 7 never latched when $5204=$00")
        self.assertEqual(p1["0001"], 0, "/IRQ must not assert when $5204 bit 7 is 0")
        self.assertEqual(p1["0002"], 0xC0)
        self.assertEqual(p1["0003"], 0x40)
        self.assertEqual(p1["0004"], 0x00, "$2001=$00 must clear in_frame immediately")

    def test_mmc5_8x16_chr_split_and_ppuctrl_mirror_snoop(self):
        # 8 x 1 KiB CHR banks:
        # - Bank 1 (Set A / sprites): tiles 0 & 1 solid color 1 (RED $16).
        # - Bank 2 (Set B / BG in 8x16): tiles 0 & 1 solid color 2 (GREEN $2A).
        chr_data = bytearray(8 * 1024)
        chr_data[1 * 1024:1 * 1024 + 32] = _solid_tile(1) * 2
        chr_data[2 * 1024:2 * 1024 + 32] = _solid_tile(2) * 2

        pal = [0x0F, 0x16, 0x2A, 0x12] * 8  # BG0..3 + SPR0..3

        def build_split_rom(use_mirror_2008=False):
            a = _Asm(0xE000)
            a.sei()
            a.cld()
            a.ldx_imm(0xFF)
            a.txs()
            _emit_wait_vblanks(a, 2)
            _emit_load_palette(a, pal)
            # Fill mode: every BG tile is tile 0, palette 0.
            a.lda_imm(0xFF)
            a.sta_abs(0x5105)
            a.lda_imm(0x00)
            a.sta_abs(0x5106)
            a.sta_abs(0x5107)
            # 1 KiB CHR mode: Set A ($5120) = bank 1 (RED), Set B ($5128) = bank 2 (GREEN).
            a.lda_imm(0x03)
            a.sta_abs(0x5101)
            a.lda_imm(0x01)
            a.sta_abs(0x5120)
            # The second set can only be written to effect while sprites are 8x16.
            a.lda_imm(0x20)
            a.sta_abs(0x2000)
            a.lda_imm(0x02)
            a.sta_abs(0x5128)
            # Verify blanked $2007 read follows last-written register set:
            # Set B was last -> $0000 lo plane is $00, $0008 hi plane is $FF.
            a.lda_imm(0x00)
            a.sta_abs(0x2006)
            a.sta_abs(0x2006)
            a.lda_abs(0x2007)   # dummy
            a.lda_abs(0x2007)   # $0000 (Set B lo = $00)
            a.sta_zp(0x10)
            # Now write Set A last -> $0000 lo plane is $FF.
            a.lda_imm(0x01)
            a.sta_abs(0x5120)
            a.lda_imm(0x00)
            a.sta_abs(0x2006)
            a.sta_abs(0x2006)
            a.lda_abs(0x2007)   # dummy
            a.lda_abs(0x2007)   # $0000 (Set A lo = $FF)
            a.sta_zp(0x11)
            # Place 8x16 sprite 0 at (x=64, y=39 -> scanlines 40..55), tile 0.
            _emit_clear_oam_and_sprite0(a, 39, 0x00, 0x00, 64)
            a.lda_imm(0x00)
            a.sta_abs(0x2005)
            a.sta_abs(0x2005)
            if use_mirror_2008:
                # Write $2000 = $00 (MMC5 sees 8x8), then $2008 = $20 (mirror:
                # PPU switches to 8x16, MMC5 must ignore $2008 and keep Set A for BG).
                a.lda_imm(0x00)
                a.sta_abs(0x2000)
                a.lda_imm(0x20)
                a.sta_abs(0x2008)
            else:
                a.lda_imm(0x20)
                a.sta_abs(0x2000)
            a.lda_imm(0x1E)
            a.sta_abs(0x2001)
            a.label("idle")
            a.jmp("idle")
            return _build_mmc5_rom(a, chr_data)

        # True $2000 = $20: BG uses Set B (GREEN), 8x16 sprite uses Set A (RED).
        rows, p = self._run_png(
            build_split_rom(use_mirror_2008=False), name="mmc5_8x16.nes", peek="0010,0011"
        )
        self.assertEqual(p["0010"], 0x00, "blanked $2007 after Set B write must read Bank 2 lo")
        self.assertEqual(p["0011"], 0xFF, "blanked $2007 after Set A write must read Bank 1 lo")
        self.assertEqual(rows[4][4], RGB_GREEN, "scanline 0..7 tile 0 BG must use Set B (GREEN)")
        self.assertEqual(rows[48][16], RGB_GREEN, "mid-frame BG in 8x16 mode must use Set B (GREEN)")
        self.assertEqual(rows[48][68], RGB_RED, "8x16 sprite 0 must use Set A (RED) on same scanline")

        # Mirror $2008 = $20: MMC5 ignores mirror, so BG stays on Set A (RED).
        rows_m, _ = self._run_png(
            build_split_rom(use_mirror_2008=True), name="mmc5_2008.nes"
        )
        self.assertEqual(rows_m[48][16], RGB_RED, "MMC5 must ignore $2008 mirror of $2000")

    def test_mmc5_exgrafix_per_tile_palette_and_4k_chr_bank(self):
        # 72 x 4 KiB CHR banks (288 KiB) to cover low banks and $5130 upper bits (>= 64).
        chr_data = bytearray(72 * 4096)
        chr_data[1 * 4096:1 * 4096 + 16] = _solid_tile(1)   # 4K bank 1: color 1
        chr_data[2 * 4096:2 * 4096 + 16] = _solid_tile(2)   # 4K bank 2: color 2
        chr_data[3 * 4096:3 * 4096 + 16] = _solid_tile(1)   # 4K bank 3 (Set A sprites): color 1
        chr_data[66 * 4096:66 * 4096 + 16] = _solid_tile(3) # 4K bank 66 ($5130=1, ext=2): color 3

        pal = [
            0x0F, 0x16, 0x2A, 0x12,  # BG0: black, RED, GREEN, BLUE
            0x0F, 0x28, 0x21, 0x30,  # BG1: black, YELLOW, CYAN, WHITE
            0x0F, 0x30, 0x16, 0x2A,  # BG2: black, WHITE, RED, GREEN
            0x0F, 0x12, 0x21, 0x28,  # BG3: black, BLUE, CYAN, YELLOW
            0x0F, 0x30, 0x16, 0x2A,  # SPR0: black, WHITE, RED, GREEN
            0x0F, 0x30, 0x16, 0x2A,
            0x0F, 0x30, 0x16, 0x2A,
            0x0F, 0x30, 0x16, 0x2A,
        ]

        def build_exgrafix_rom(chr_hi):
            a = _Asm(0xE000)
            a.sei()
            a.cld()
            a.ldx_imm(0xFF)
            a.txs()
            _emit_wait_vblanks(a, 2)
            _emit_load_palette(a, pal)
            # Fill mode: tile 0 everywhere, fill palette 0 (overridden by ExGrafix!).
            a.lda_imm(0xFF)
            a.sta_abs(0x5105)
            a.lda_imm(0x00)
            a.sta_abs(0x5106)
            a.sta_abs(0x5107)
            # 4 KiB CHR mode for Set A sprites (bank 3 -> WHITE sprite 0).
            a.lda_imm(0x01)
            a.sta_abs(0x5101)
            a.lda_imm(0x00)
            a.sta_abs(0x5130)
            a.lda_imm(0x03)
            a.sta_abs(0x5123)
            a.sta_abs(0x5127)
            # Populate ExRAM in mode 2, then enable mode 1 (ExGrafix).
            a.lda_imm(0x02)
            a.sta_abs(0x5104)
            # Row 0 (scanlines 0..7): tiles 0..3 test pre-render prefetch + scanline 0.
            for col, ext in enumerate((0x01, 0x41, 0x81, 0xC2)):
                a.lda_imm(ext)
                a.sta_abs(0x5C00 + col)
            # Row 4 (scanlines 32..39): mid-frame per-tile palette + 4 KiB bank.
            for col, ext in enumerate((0x01, 0x41, 0x02, 0xC1)):
                a.lda_imm(ext)
                a.sta_abs(0x5C80 + col)
            a.lda_imm(0x01)
            a.sta_abs(0x5C88)  # BG tile under sprite 0 (RED)
            a.lda_imm(0x01)
            a.sta_abs(0x5104)  # ExRAM mode 1 (ExGrafix)
            a.lda_imm(chr_hi)
            a.sta_abs(0x5130)  # Upper 2 bits for ExGrafix 4 KiB CHR bank
            _emit_clear_oam_and_sprite0(a, 31, 0x00, 0x00, 64)
            a.lda_imm(0x00)
            a.sta_abs(0x2005)
            a.sta_abs(0x2005)
            a.lda_imm(0x00)
            a.sta_abs(0x2000)
            a.lda_imm(0x1E)
            a.sta_abs(0x2001)
            a.label("idle")
            a.jmp("idle")
            return _build_mmc5_rom(a, chr_data)

        rows0, _ = self._run_png(build_exgrafix_rom(0), name="mmc5_exg0.nes")
        # Row 0 (scanline 4): 4 adjacent 8x8 tiles with 4 distinct per-tile palettes/banks.
        self.assertEqual(rows0[4][4], RGB_RED, "ExGrafix row 0 tile 0 (pal 0, bank 1)")
        self.assertEqual(rows0[4][12], RGB_YELLOW, "ExGrafix row 0 tile 1 (pal 1, bank 1)")
        self.assertEqual(rows0[4][20], RGB_WHITE, "ExGrafix row 0 tile 2 (pal 2, bank 1)")
        self.assertEqual(rows0[4][28], RGB_CYAN, "ExGrafix row 0 tile 3 (pal 3, bank 2)")
        # Row 4 (scanline 36): mid-frame per-tile palette & 4K bank + unaffected sprite 0.
        self.assertEqual(rows0[36][4], RGB_RED, "ExGrafix row 4 tile 0 (pal 0, bank 1)")
        self.assertEqual(rows0[36][12], RGB_YELLOW, "ExGrafix row 4 tile 1 (pal 1, bank 1)")
        self.assertEqual(rows0[36][20], RGB_GREEN, "ExGrafix row 4 tile 2 (pal 0, bank 2)")
        self.assertEqual(rows0[36][28], RGB_BLUE, "ExGrafix row 4 tile 3 (pal 3, bank 1)")
        self.assertEqual(rows0[36][68], RGB_WHITE, "Sprite 0 must keep Set A bank 3 (WHITE)")

        # $5130 = 1 shifts ExGrafix 4 KiB bank from 2 to 66 (color 3 -> BLUE in BG0).
        rows1, _ = self._run_png(build_exgrafix_rom(1), name="mmc5_exg1.nes")
        self.assertEqual(rows1[36][20], RGB_BLUE, "ExGrafix must apply $5130 upper bits (bank 66)")

    def test_non_mmc5_nrom_and_mmc1_bus_trace_unchanged(self):
        # Regression guard for the Round 2/3 console contract changes
        # (`cart.cpu_read_ack` and `cart.snoop`): non-MMC5 boards must
        # produce byte-identical full execution traces, frame pixel hashes, and
        # RAM peeks on `$2000`/`$2001`/`$2008`/`$2009` writes and cart-space
        # reads/writes (`$5204`, `$6000-$7FFF`, `$8000-$FFFF`, `$FFFA`/`$FFFB`).
        # Golden digests below were recorded on clean `origin/main` (`ef30112`)
        # before the MMC5 changes were applied.
        def build_nrom_trace_rom():
            a = _Asm(0x8000)
            a.sei(); a.cld(); a.ldx_imm(0xFF); a.txs()
            a.lda_imm(0x40); a.sta_abs(0x4017)
            _emit_wait_vblanks(a, 2)
            a.lda_imm(0x20); a.sta_abs(0x2000)
            a.lda_imm(0x1E); a.sta_abs(0x2001)
            a.lda_imm(0x00); a.sta_abs(0x2008)
            a.lda_imm(0x00); a.sta_abs(0x2009)
            a.lda_imm(0xA5); a.sta_abs(0x6000); a.lda_abs(0x6000); a.sta_zp(0x00)
            a.lda_imm(0x5A); a.sta_abs(0x6123); a.lda_abs(0x6123); a.sta_zp(0x01)
            a.lda_abs(0x5204); a.sta_zp(0x02)
            a.lda_abs(0x8000); a.sta_zp(0x03)
            a.lda_abs(0xFFFA); a.sta_zp(0x04)
            a.lda_abs(0xFFFB); a.sta_zp(0x05)
            a.lda_imm(0x00); a.sta_zp(0x06); a.sta_zp(0x07)
            a.lda_imm(0xA0); a.sta_abs(0x2000)
            a.lda_imm(0x1E); a.sta_abs(0x2001)
            a.label("loop"); a.jmp("loop")
            a.label("nmi")
            a.inc_zp(0x06)
            a.lda_abs(0x5204); a.sta_zp(0x07)
            a.lda_imm(0x00); a.sta_abs(0x2001)
            a.lda_imm(0x1E); a.sta_abs(0x2001)
            a.rti()
            code = a.finish()
            prg = bytearray(32768)
            prg[0:len(code)] = code
            prg[0x7FFA:0x7FFC] = a.labels["nmi"].to_bytes(2, "little")
            prg[0x7FFC:0x7FFE] = (0x8000).to_bytes(2, "little")
            prg[0x7FFE:0x8000] = (0x8000).to_bytes(2, "little")
            return nes2(bytes(prg), chr_data=bytes(8192), mapper=0, prg_ram_shift=7)

        def mmc1_write(a, addr, val):
            for bit in range(5):
                a.lda_imm((val >> bit) & 1)
                a.sta_abs(addr)
                a.nop()

        def build_mmc1_trace_rom():
            a = _Asm(0xC000)
            a.sei(); a.cld(); a.ldx_imm(0xFF); a.txs()
            a.lda_imm(0x40); a.sta_abs(0x4017)
            _emit_wait_vblanks(a, 2)
            a.lda_imm(0x80); a.sta_abs(0x8000); a.nop()
            mmc1_write(a, 0x8000, 0x0C)
            mmc1_write(a, 0xE000, 0x01)
            a.lda_abs(0x8100); a.sta_zp(0x00)
            mmc1_write(a, 0xE000, 0x02)
            a.lda_abs(0x8100); a.sta_zp(0x01)
            a.lda_imm(0xA5); a.sta_abs(0x6000); a.lda_abs(0x6000); a.sta_zp(0x02)
            a.lda_abs(0x5204); a.sta_zp(0x03)
            a.lda_abs(0xFFFA); a.sta_zp(0x04)
            a.lda_abs(0xFFFB); a.sta_zp(0x05)
            a.lda_imm(0x20); a.sta_abs(0x2000)
            a.lda_imm(0x1E); a.sta_abs(0x2001)
            a.lda_imm(0x00); a.sta_abs(0x2008)
            a.lda_imm(0x00); a.sta_abs(0x2009)
            a.lda_imm(0x00); a.sta_zp(0x06); a.sta_zp(0x07)
            a.lda_imm(0xA0); a.sta_abs(0x2000)
            a.lda_imm(0x1E); a.sta_abs(0x2001)
            a.label("loop"); a.jmp("loop")
            a.label("nmi")
            a.inc_zp(0x06)
            a.lda_abs(0x5204); a.sta_zp(0x07)
            a.lda_imm(0x00); a.sta_abs(0x2001)
            a.lda_imm(0x1E); a.sta_abs(0x2001)
            a.rti()
            code = a.finish()
            prg = bytearray(4 * 16384)
            for b in range(3):
                prg[b * 16384 + 0x0100] = 0xB0 + b
            last = 3 * 16384
            prg[last:last + len(code)] = code
            prg[last + 0x3FFA:last + 0x3FFC] = a.labels["nmi"].to_bytes(2, "little")
            prg[last + 0x3FFC:last + 0x3FFE] = (0xC000).to_bytes(2, "little")
            prg[last + 0x3FFE:last + 0x4000] = (0xC000).to_bytes(2, "little")
            return nes2(bytes(prg), chr_data=bytes(8192), mapper=1, prg_ram_shift=7)

        # The traces are those of ef30112 with every position six dots later, by
        # `nes::clock::RELEASE_LEAD`: the same instructions in the same order, but that the first
        # interrupt ends NROM's waiting loop one turn sooner.
        cases = (
            (
                "nrom",
                build_nrom_trace_rom(),
                36192,
                "d16a90f33b17ae49bb69848c6ff08e61e3c4aeeab86f39c50c16a465bff8a253",
                {
                    "0000": 0xA5, "0001": 0x5A, "0002": 0x52, "0003": 0x78,
                    "0004": 0x66, "0005": 0x80, "0006": 0x01, "0007": 0x52,
                },
            ),
            (
                "mmc1",
                build_mmc1_trace_rom(),
                36198,
                "f95f67c6ce300d3ce4a93f71fad93c2c4cd3c6bf48a8abbdd0a14c20578ea364",
                {
                    "0000": 0xB1, "0001": 0xB2, "0002": 0xA5, "0003": 0x52,
                    "0004": 0xC1, "0005": 0xC0, "0006": 0x01, "0007": 0x52,
                },
            ),
        )
        for name, img, want_lines, want_sha, want_peeks in cases:
            with self.subTest(board=name):
                rom = self.write_rom(img, f"{name}_trace.nes")
                res = ratnes(
                    "run", rom, "--region", "ntsc", "--frames", 4,
                    "--trace", "--hash",
                    "--peek", "0000,0001,0002,0003,0004,0005,0006,0007",
                )
                self.assertEqual(res.returncode, 0, res.stderr.decode(errors="replace"))
                lines = res.stdout.decode("utf-8").splitlines()
                self.assertEqual(len(lines), want_lines)
                self.assertEqual(_parse_peeks(res.stdout), want_peeks)
                self.assertEqual(
                    hashlib.sha256(res.stdout).hexdigest(),
                    want_sha,
                    f"{name} full bus/CPU trace diverged from its baseline",
                )


if __name__ == "__main__":
    unittest.main()
