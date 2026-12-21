"""Synthetic test pinning the DMA abort + pending OAM DMA overlap behaviour.

Reference: https://www.nesdev.org/wiki/DMA
When a 1-cycle implicit DMC stop abort halts the CPU on a PUT cycle while a
pending `$4014` OAM DMA is waiting to start, activating OAM on the same halt
cycle avoids an extra 2-cycle halt/alignment penalty (513 cycles instead of 515).
"""
import os
import re
import tempfile
import unittest

from harness import DMC_PHASE_DELAY, ines, ratnes

TRACE_RE = re.compile(r"^([0-9A-F]{4})\s.*\bCYC:(\d+)")


def _stub_rom(code):
    prg = bytearray(b"\xEA" * 16384)
    prg[:len(code)] = code
    prg[0x3FFC] = 0x00
    prg[0x3FFD] = 0x80
    return ines(prg)


def _parse_trace(stdout):
    rows = []
    for line in stdout.decode("utf-8", errors="replace").splitlines():
        m = TRACE_RE.match(line)
        if m:
            rows.append((int(m.group(1), 16), int(m.group(2))))
    return rows


class DmaAbortOamOverlapPinTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def _run_trace(self, image, cycles=2000):
        path = os.path.join(self.dir.name, "test.nes")
        with open(path, "wb") as f:
            f.write(image)
        done = ratnes("run", path, "--trace", "--cycles", cycles)
        self.assertEqual(done.returncode, 0, done.stderr)
        return dict(_parse_trace(done.stdout))

    def test_abort_activates_pending_oam_without_extra_delay(self):
        # Sweep the 1-byte DMC rollover window so the 1-cycle implicit-stop
        # abort lands on the PUT cycle immediately after STY $4014 queues
        # oam_pending. With the overlap activation enabled (dma.rt:339), the
        # OAM DMA takes 513 cycles (shared halt); without it, OAM waits for
        # the next GET cycle and re-aligns (515 cycles).
        gaps = (
            [],
            [0xEA],             # NOP (2)
            [0x24, 0x00],       # BIT $00 (3)
            [0xEA, 0xEA],       # 2x NOP (4)
        )
        observed = []
        for gap in gaps:
            for nops in range(70, 96):
                code = bytearray(DMC_PHASE_DELAY)
                code.extend([
                    0xA0, 0x02,          # LDY #$02 (OAM page)
                    0xA9, 0x0F,          # LDA #$0F (rate 54, non-looping)
                    0x8D, 0x10, 0x40,    # STA $4010
                    0xA9, 0x00,          # LDA #$00 ($C000, 1 byte)
                    0x8D, 0x12, 0x40,    # STA $4012
                    0x8D, 0x13, 0x40,    # STA $4013
                    0xA9, 0x10,          # LDA #$10 (start 1st 1-byte sample)
                    0x8D, 0x15, 0x40,    # STA $4015
                    0xA2, 0xC8,          # LDX #$C8 (~1000 cycles)
                    0xCA,                # DEX
                    0xD0, 0xFD,          # BNE -3
                ])
                code.extend([0xEA] * nops)
                code.extend([0x8D, 0x15, 0x40])  # STA $4015 (2nd load DMA)
                code.extend(gap)
                code.extend([0x8C, 0x14, 0x40])  # STY $4014 (queue OAM DMA)
                nop_pc = 0x8000 + len(code)
                code.append(0xEA)                # NOP (fetch held by OAM DMA)
                end_pc = 0x8000 + len(code)
                code.append(0xEA)
                by_pc = self._run_trace(_stub_rom(code), cycles=3222)
                oam_cycles = (by_pc[end_pc] - by_pc[nop_pc]) - 2
                observed.append(oam_cycles)

        # Normal OAM DMA takes 513 or 514 cycles (never 515). A 515-cycle DMA
        # indicates the abort failed to activate the pending OAM DMA.
        self.assertIn(513, observed, f"expected 513-cycle OAM DMA in {sorted(set(observed))}")
        self.assertNotIn(515, observed, f"unexpected 515-cycle OAM DMA delay in {sorted(set(observed))}")


if __name__ == "__main__":
    unittest.main()
