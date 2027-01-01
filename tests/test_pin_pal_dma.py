"""On a PAL console DMA never repeats a program's read of a register.

Reference: https://www.nesdev.org/wiki/DMA#Register_conflicts
The 2A07 (PAL) halts for DMA at the fetch of an opcode only (test_pal_dma_traces.py), so the
halted cycles never read `$2000-$3FFF`, `$4015`, `$4016` or `$4017` again, unless the program
itself runs from there. On the 2A03 (NTSC) they do.
"""
import os
import re
import tempfile
import unittest

from harness import ines, ratnes

PEEK_RE = re.compile(r"^peek ([0-9A-F]{4})=([0-9A-F]{2})$")


def _stub_rom(code):
    prg = bytearray(b"\xEA" * 16384)
    prg[:len(code)] = code
    prg[0x3FFC] = 0x00
    prg[0x3FFD] = 0x80
    return ines(prg)


class PalDmaSuppressionPinTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def _run_peek(self, region, image, addrs, cycles):
        rom_path = os.path.join(self.dir.name, "test.nes")
        with open(rom_path, "wb") as f:
            f.write(image)
        done = ratnes(
            "run", rom_path, "--region", region, "--cycles", cycles,
            "--peek", ",".join(f"{a:04X}" for a in addrs),
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        out = {}
        for line in done.stdout.decode("utf-8", errors="replace").splitlines():
            m = PEEK_RE.match(line.strip())
            if m:
                out[int(m.group(1), 16)] = int(m.group(2), 16)
        return out

    def test_dmc_halt_repeat_does_not_clear_2002_vbl_on_pal(self):
        # Delay ~28,160 CPU cycles (22 * 256 * 5), which lands inside VBlank on
        # both NTSC (27,394..29,667) and PAL (25,682..33,141). Trigger a DMC load
        # DMA and sweep NOPs so the halt/dummy repeats overlap `LDA $2002`.
        # On NTSC (2A03), HaltRepeat clears VBL so the final CPU read sees 0.
        # On PAL (2A07) the halt waits for the next opcode, so the read sees $80.
        def check(region):
            seen_vbl_bits = []
            for parity in ([], [0x24, 0x00]):
                for nops in range(0, 4):
                    code = bytearray([
                        0xA9, 0x0F,          # LDA #$0F (rate 54/50, non-looping)
                        0x8D, 0x10, 0x40,    # STA $4010
                        0xA9, 0x00,          # LDA #$00 ($C000, 1 byte)
                        0x8D, 0x12, 0x40,    # STA $4012
                        0x8D, 0x13, 0x40,    # STA $4013
                        0xA2, 0x00,          # LDX #$00
                        0xA0, 0x16,          # LDY #$16 (22 * 256 * 5 = 28,160 cycles)
                        0xCA,                # DEX
                        0xD0, 0xFD,          # BNE -3
                        0x88,                # DEY
                        0xD0, 0xFA,          # BNE -6
                        0xA9, 0x10,          # LDA #$10 (start DMC load DMA)
                        0x8D, 0x15, 0x40,    # STA $4015
                    ])
                    code.extend(parity)
                    code.extend([0xEA] * nops)
                    code.extend([
                        0xAD, 0x02, 0x20,    # LDA $2002 (target of HaltRepeat)
                        0x85, 0x00,          # STA $00
                    ])
                    loop_pc = 0x8000 + len(code)
                    code.extend([0x4C, loop_pc & 0xFF, (loop_pc >> 8) & 0xFF])
                    vals = self._run_peek(region, _stub_rom(code), [0x0000], cycles=30000)
                    seen_vbl_bits.append(vals[0x0000] & 0x80)
            return seen_vbl_bits

        ntsc_bits = check("ntsc")
        pal_bits = check("pal")
        self.assertIn(0x00, ntsc_bits, f"NTSC should lose VBL on HaltRepeat: {ntsc_bits}")
        self.assertIn(0x80, ntsc_bits, f"NTSC baseline should see VBL=1: {ntsc_bits}")
        self.assertTrue(all(b == 0x80 for b in pal_bits), f"PAL must never clear VBL on HaltRepeat: {pal_bits}")

    def test_dmc_dma_does_not_double_clock_4016_on_pal(self):
        # With no buttons held, strobe $4016 and perform 8 reads ($00..$07).
        # Without extra /OE clocks, all 8 reads return bit 0 = 0 (read 9+ is 1).
        # On NTSC (2A03), DMC DMA interrupting the 1st `LDA $4016` introduces an
        # extra /OE pulse (separated by the DmcRead bus address), so the 8th
        # read shifts into bit 9 and returns 1.
        # On PAL (2A07) the halt waits for the next opcode, so the 8th read is
        # always 0.
        def check(region):
            eighth = []
            for parity in ([], [0x24, 0x00]):
                for nops in range(0, 4):
                    code = bytearray([
                        0xA9, 0x0F,          # LDA #$0F (rate 54/50, non-looping)
                        0x8D, 0x10, 0x40,    # STA $4010
                        0xA9, 0x00,          # LDA #$00 ($C000, 1 byte)
                        0x8D, 0x12, 0x40,    # STA $4012
                        0x8D, 0x13, 0x40,    # STA $4013
                        0xA9, 0x01,          # strobe high
                        0x8D, 0x16, 0x40,
                        0xA9, 0x00,          # strobe low (latch 0x00)
                        0x8D, 0x16, 0x40,
                        0xA9, 0x10,          # A = $10 (start DMC load DMA)
                    ])
                    code.extend(parity)      # flip STA $4015 GET/PUT parity
                    code.extend([0x8D, 0x15, 0x40])  # STA $4015
                    code.extend([0xEA] * nops)
                    for i in range(8):
                        code.extend([0xAD, 0x16, 0x40, 0x85, i])
                    loop_pc = 0x8000 + len(code)
                    code.extend([0x4C, loop_pc & 0xFF, (loop_pc >> 8) & 0xFF])
                    vals = self._run_peek(region, _stub_rom(code), [0x0007], cycles=500)
                    eighth.append(vals[0x0007] & 1)
            return eighth

        ntsc_eighth = check("ntsc")
        pal_eighth = check("pal")
        self.assertIn(1, ntsc_eighth, f"NTSC should observe extra /OE clock: {ntsc_eighth}")
        self.assertTrue(all(b == 0 for b in pal_eighth), f"PAL must not double-clock $4016: {pal_eighth}")


if __name__ == "__main__":
    unittest.main()
