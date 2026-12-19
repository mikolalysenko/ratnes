"""Synthetic ROM tests for `ratnes run --coverage FILE`."""
import os
import struct
import tempfile
import unittest

from harness import ines, ratnes


def parse_coverage(path):
    """Return (header_lines, data_lines, dict_of_kv)."""
    header = []
    data = []
    kv = {}
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.rstrip("\n")
            if not line:
                continue
            if line.startswith("#"):
                header.append(line)
            else:
                key, val = line.split(" ", 1)
                data.append((key, val))
                kv[key] = int(val, 0)
    return header, data, kv


def rom_with_vectors(code, reset=0x8000, nmi=0x8100, irq=0x8200, nmi_code=b"\x40", irq_code=b"\x40", chr_data=b""):
    prg = bytearray(b"\xEA" * 32768)
    prg[reset - 0x8000 : reset - 0x8000 + len(code)] = code
    prg[nmi - 0x8000 : nmi - 0x8000 + len(nmi_code)] = nmi_code
    prg[irq - 0x8000 : irq - 0x8000 + len(irq_code)] = irq_code
    struct.pack_into("<HHH", prg, 0xFFFA - 0x8000, nmi, reset, irq)
    return ines(prg, chr_data=chr_data, mapper=0)


class CoverageTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def run_cov(self, image, *extra, name="test.nes"):
        rom_path = os.path.join(self.dir.name, name)
        cov_path = os.path.join(self.dir.name, name + ".cov")
        with open(rom_path, "wb") as f:
            f.write(image)
        done = ratnes("run", rom_path, *extra, "--coverage", cov_path)
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        return parse_coverage(cov_path)

    def test_opcodes_mirrors_unmapped_and_sorted_format(self):
        # Reset executes a fixed sequence of memory accesses then loops on JMP.
        code = bytes([
            0xA9, 0x42,             # LDA #$42
            0x8D, 0x00, 0x08,       # STA $0800 (RAM mirror write)
            0xAD, 0x00, 0x08,       # LDA $0800 (RAM mirror read)
            0x8D, 0x08, 0x20,       # STA $2008 (PPU $2000 mirror write; ignored by warmup)
            0xAD, 0x0A, 0x20,       # LDA $200A (PPU $2002 mirror read)
            0xAD, 0x00, 0x40,       # LDA $4000 (write-only APU read -> open bus)
            0xAD, 0x18, 0x40,       # LDA $4018 (unmapped)
            0x8D, 0x19, 0x40,       # STA $4019 (unmapped)
            0xAD, 0x00, 0x50,       # LDA $5000 (unmapped)
            0x8D, 0x00, 0x60,       # STA $6000 (no PRG RAM -> unmapped)
            0x8D, 0x00, 0x80,       # STA $8000 (ROM write on NROM)
            0x4C, 0x20, 0x80,       # JMP $8020 (self-loop at offset 0x20)
        ])
        self.assertEqual(len(code), 35)
        # Fix loop target to $8020 = 0x8000 + 32.
        header, data, kv = self.run_cov(rom_with_vectors(code), "--cycles", 80)

        self.assertTrue(any("opcode" in line for line in header))
        keys = [k for k, _ in data]
        self.assertEqual(keys, sorted(keys))

        self.assertEqual(kv["bus.total_cycles"], 80)
        self.assertEqual(kv["int.reset"], 1)
        self.assertEqual(kv["opcode.A9"], 1)
        self.assertEqual(kv["opcode.8D"], 5)
        self.assertEqual(kv["opcode.AD"], 5)
        self.assertGreaterEqual(kv["opcode.4C"], 1)
        self.assertEqual(kv["mirror.ram.write"], 1)
        self.assertEqual(kv["mirror.ram.read"], 1)
        self.assertEqual(kv["mirror.ppu.write"], 1)
        self.assertEqual(kv["mirror.ppu.read"], 1)
        self.assertEqual(kv["reg.2000.mirror_write"], 1)
        self.assertEqual(kv["reg.2002.mirror_read"], 1)
        self.assertEqual(kv["ppu.warmup_ignored"], 1)
        self.assertEqual(kv["reg.4000.read"], 1)
        self.assertEqual(kv["unmapped.4000_4014.read"], 1)
        self.assertEqual(kv["unmapped.4018_401f.read"], 1)
        self.assertEqual(kv["unmapped.4018_401f.write"], 1)
        self.assertEqual(kv["unmapped.4020_5fff.read"], 1)
        self.assertEqual(kv["bus.6000_7fff.write"], 1)
        # harness.ines uses iNES 1.0 (byte 8 = 0), which infers 8 KiB PRG RAM.
        self.assertEqual(kv["unmapped.6000_7fff.write"], 0)
        self.assertEqual(kv["unmapped.rom.write"], 1)

        # With a NES 2.0 header declaring 0 bytes of PRG RAM, $6000 is unmapped.
        nes2 = bytearray(rom_with_vectors(code))
        nes2[7] = 0x08
        nes2[10] = 0x00
        _, _, kv2 = self.run_cov(bytes(nes2), "--cycles", 80, name="nes2.nes")
        self.assertEqual(kv2["bus.6000_7fff.write"], 1)
        self.assertEqual(kv2["unmapped.6000_7fff.write"], 1)

    def test_brk_nmi_irq_and_r2002_histogram(self):
        # BRK test: LDA #$01; BRK; IRQ handler loops.
        brk_code = bytes([
            0xA9, 0x01,             # LDA #$01
            0x00, 0xEA,             # BRK (sig $EA)
        ])
        irq_loop = bytes([0x4C, 0x00, 0x82])
        _, _, kv = self.run_cov(
            rom_with_vectors(brk_code, irq_code=irq_loop), "--cycles", 40, name="brk.nes"
        )
        self.assertEqual(kv["opcode.00"], 1)
        self.assertEqual(kv["int.brk"], 1)
        self.assertEqual(kv["int.brk.after_op.A9"], 1)
        self.assertEqual(kv["int.nmi"], 0)
        self.assertEqual(kv["int.irq"], 0)

        # NMI test: wait 2 vblanks via $2002 polling (past warmup), enable NMI, loop.
        nmi_code = bytes([
            0x2C, 0x02, 0x20,       # bit $2002 (clear vbl)
            0x2C, 0x02, 0x20,       # wait1: bit $2002
            0x10, 0xFB,             # bpl wait1
            0x2C, 0x02, 0x20,       # wait2: bit $2002
            0x10, 0xFB,             # bpl wait2
            0xA9, 0x80,             # lda #$80
            0x8D, 0x00, 0x20,       # sta $2000 (enable NMI)
            0xEA,                   # nop
            0x4C, 0x13, 0x80,       # loop: jmp loop
        ])
        nmi_handler = bytes([
            0xAD, 0x02, 0x20,       # lda $2002
            0x40,                   # rti
        ])
        _, _, kv = self.run_cov(
            rom_with_vectors(nmi_code, nmi_code=nmi_handler), "--frames", 5, name="nmi.nes"
        )
        self.assertGreaterEqual(kv["int.nmi"], 2)
        hist_sum = sum(v for k, v in kv.items() if k.startswith("ppu.r2002.s"))
        self.assertEqual(hist_sum, kv["ppu.r2002.total"])
        self.assertEqual(kv["reg.2002.read"] + kv["ppu.r2002.halt_repeat"], kv["ppu.r2002.total"])

        # Frame IRQ test: 4-step mode with IRQ enabled ($4017 = $00), CLI, loop.
        irq_test = bytes([
            0xA9, 0x00,             # lda #$00
            0x8D, 0x17, 0x40,       # sta $4017 (4-step, IRQ on)
            0x58,                   # cli
            0xEA,                   # nop
            0x4C, 0x07, 0x80,       # jmp loop
        ])
        irq_ack = bytes([
            0xAD, 0x15, 0x40,       # lda $4015 (acknowledge frame IRQ)
            0x40,                   # rti
        ])
        _, _, kv = self.run_cov(
            rom_with_vectors(irq_test, irq_code=irq_ack), "--frames", 3, name="irq.nes"
        )
        self.assertEqual(kv["apu.w4017.4step_irq_on"], 1)
        self.assertEqual(kv["apu.frame_irq_enabled_writes"], 1)
        self.assertGreaterEqual(kv["apu.frame_irq_flag_sets"], 1)
        self.assertGreaterEqual(kv["apu.frame_irq_asserted"], 1)
        self.assertGreaterEqual(kv["int.irq"], 1)
        self.assertGreaterEqual(kv["reg.4015.read"], 1)

    def test_oam_dma_odd_even_and_dmc_dma(self):
        # Two $4014 writes separated by an odd number of cycles (7):
        # STA $4014 (4) + LDA $00 (3) = 7 cycles -> opposite apu.odd_cycle parity!
        dma_code = bytes([
            0xA9, 0x02,             # lda #$02
            0x8D, 0x14, 0x40,       # sta $4014 (write 1)
            0xA5, 0x00,             # lda $00   (3 cycles, flips parity)
            0x8D, 0x14, 0x40,       # sta $4014 (write 2, opposite parity)
            0x4C, 0x0A, 0x80,       # jmp self
        ])
        _, _, kv = self.run_cov(rom_with_vectors(dma_code), "--cycles", 2000, name="oam.nes")
        self.assertEqual(kv["dma.oam.total"], 2)
        self.assertEqual(kv["dma.oam.start_odd"], 1)
        self.assertEqual(kv["dma.oam.start_even"], 1)
        self.assertEqual(kv["dma.oam.read_cycles"], 512)
        self.assertEqual(kv["dma.oam.write_cycles"], 512)
        self.assertEqual(kv["dma.dmc.read_cycles"], 0)

        # DMC + all channels + 5-step IRQ-off test.
        apu_code = bytes([
            0xA9, 0xC0,             # lda #$C0 (5-step, IRQ inhibited)
            0x8D, 0x17, 0x40,       # sta $4017
            0xA9, 0x8F,             # lda #$8F (DMC IRQ enable + fastest rate)
            0x8D, 0x10, 0x40,       # sta $4010
            0xA9, 0x00,             # lda #$00
            0x8D, 0x12, 0x40,       # sta $4012 (sample addr $C000)
            0x8D, 0x13, 0x40,       # sta $4013 (1-byte sample)
            0xA9, 0x1F,             # lda #$1F (enable all 5 channels)
            0x8D, 0x15, 0x40,       # sta $4015
            0xAD, 0x15, 0x40,       # lda $4015
            0x4C, 0x1A, 0x80,       # jmp self
        ])
        _, _, kv = self.run_cov(rom_with_vectors(apu_code), "--cycles", 1000, name="apu.nes")
        self.assertEqual(kv["apu.enable.pulse1"], 1)
        self.assertEqual(kv["apu.enable.pulse2"], 1)
        self.assertEqual(kv["apu.enable.triangle"], 1)
        self.assertEqual(kv["apu.enable.noise"], 1)
        self.assertEqual(kv["apu.enable.dmc"], 1)
        self.assertEqual(kv["apu.w4017.5step_irq_off"], 1)
        self.assertEqual(kv["apu.frame_irq_inhibited_writes"], 1)
        self.assertEqual(kv["apu.dmc_irq_enabled_writes"], 1)
        self.assertEqual(kv["reg.4015.read"], 1)
        self.assertGreaterEqual(kv["dma.dmc.read_cycles"], 1)

    def test_ppu_rendering_scroll_8x16_odd_skip_and_controllers(self):
        # Wait 2 vblanks, turn on 8x16 sprites ($2000=$A0) and rendering ($2001=$1E).
        # NMI #1 writes $2005 x2, $2006 x2, and turns rendering off then back on
        # during visible scanline after delaying with a loop.
        main_code = bytes([
            0x2C, 0x02, 0x20,       # bit $2002
            0x2C, 0x02, 0x20,       # wait1: bit $2002
            0x10, 0xFB,             # bpl wait1
            0x2C, 0x02, 0x20,       # wait2: bit $2002
            0x10, 0xFB,             # bpl wait2
            0xA9, 0xA0,             # lda #$A0 (NMI on + 8x16 sprites)
            0x8D, 0x00, 0x20,       # sta $2000
            0xA9, 0x1E,             # lda #$1E (bg + sprites on)
            0x8D, 0x01, 0x20,       # sta $2001
            0xEA,                   # nop
            0x4C, 0x18, 0x80,       # jmp loop
        ])
        nmi_handler = bytearray([
            0xAD, 0x02, 0x20,       # lda $2002
            # Delay past vblank into visible scanlines (21 lines ~ 2400 cyc).
            0xA2, 0x02,             # ldx #$02
            0xA0, 0x00,             # outer: ldy #$00
            0x88,                   # inner: dey
            0xD0, 0xFD,             # bne inner (~1280 cyc)
            0xCA,                   # dex
            0xD0, 0xF8,             # bne outer
            # Now inside visible rendering: write $2005 x2 and $2006 x2.
            0xA9, 0x00,             # lda #$00
            0x8D, 0x05, 0x20,       # sta $2005 (w0)
            0x8D, 0x05, 0x20,       # sta $2005 (w1)
            0x8D, 0x06, 0x20,       # sta $2006 (w0)
            0x8D, 0x06, 0x20,       # sta $2006 (w1)
            # Toggle rendering off then back on mid-frame.
            0x8D, 0x01, 0x20,       # sta $2001 ($00 -> off)
            0xA9, 0x1E,             # lda #$1E
            0x8D, 0x01, 0x20,       # sta $2001 ($1E -> on)
            # Poll controller once on the first NMI only (use $00 as flag).
            0xA5, 0x00,             # lda $00
            0xD0, 0x14,             # bne done
            0xE6, 0x00,             # inc $00
            0xA9, 0x01,             # lda #$01
            0x8D, 0x16, 0x40,       # sta $4016 (strobe 1)
            0xA9, 0x00,             # lda #$00
            0x8D, 0x16, 0x40,       # sta $4016 (strobe 0)
            0xA2, 0x08,             # ldx #$08
            0xAD, 0x16, 0x40,       # poll: lda $4016
            0xCA,                   # dex
            0xD0, 0xFA,             # bne poll
            0x40,                   # done: rti
        ])
        _, _, kv = self.run_cov(
            rom_with_vectors(main_code, nmi_code=nmi_handler), "--frames", 7, name="ppu.nes"
        )
        self.assertGreater(kv["ppu.sprite_8x16_cycles"], 0)
        self.assertGreaterEqual(kv["ppu.w2005_rendering.w0"], 1)
        self.assertGreaterEqual(kv["ppu.w2005_rendering.w1"], 1)
        self.assertGreaterEqual(kv["ppu.w2006_rendering.w0"], 1)
        self.assertGreaterEqual(kv["ppu.w2006_rendering.w1"], 1)
        self.assertGreaterEqual(kv["ppu.render_off.visible"], 1)
        self.assertGreaterEqual(kv["ppu.render_on.visible"], 1)
        self.assertGreaterEqual(kv["ppu.odd_frame_skips"], 1)
        self.assertEqual(kv["ports.frames.total"], 7)
        self.assertEqual(kv["ports.reads_4016_per_frame.8"], 1)
        self.assertEqual(kv["ports.strobe_writes_per_frame.2"], 1)
        self.assertGreaterEqual(kv["ports.lag_frames"], 5)


if __name__ == "__main__":
    unittest.main()
