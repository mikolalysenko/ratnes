"""Console-level tests for DMA, interrupts, and CPU/APU/bus interactions."""
import os
import re
import tempfile
import unittest

from harness import ines, ratnes

TRACE_LINE = re.compile(
    r"^([0-9A-F]{4})\s+A:([0-9A-F]{2}) X:([0-9A-F]{2}) Y:([0-9A-F]{2}) "
    r"P:([0-9A-F]{2}) SP:([0-9A-F]{2})\s+PPU:\s*-?\d+,\s*-?\d+\s+CYC:(\d+)$"
)


def _stub_rom(code, extra_data=None):
    prg = bytearray(b"\xEA" * 16384)
    prg[:len(code)] = code
    if extra_data:
        for offset, data in extra_data.items():
            prg[offset:offset + len(data)] = data
    prg[0x3FFC] = 0x00
    prg[0x3FFD] = 0x80
    return ines(prg)


def _blargg_result(code, status=0x00):
    buf = bytearray()
    for addr, byte in [(0x6000, 0x80), (0x6001, 0xDE), (0x6002, 0xB0), (0x6003, 0x61)]:
        buf.extend((0xA9, byte, 0x8D, addr & 0xFF, (addr >> 8) & 0xFF))
    buf.extend(code)
    buf.extend((0xA9, status, 0x8D, 0x00, 0x60))
    spin = 0x8000 + len(buf)
    buf.extend((0x4C, spin & 0xFF, (spin >> 8) & 0xFF))
    return buf


def _parse_trace(stdout):
    rows = []
    for line in stdout.decode("utf-8", errors="replace").splitlines():
        m = TRACE_LINE.match(line.strip())
        if m:
            rows.append({
                "pc": int(m.group(1), 16),
                "a": int(m.group(2), 16),
                "x": int(m.group(3), 16),
                "y": int(m.group(4), 16),
                "p": int(m.group(5), 16),
                "sp": int(m.group(6), 16),
                "cyc": int(m.group(7)),
            })
    return rows


class ConsoleDmaTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def rom(self, image, name="test.nes"):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as out:
            out.write(image)
        return path

    def test_oam_dma_takes_513_or_514_cycles_by_parity(self):
        # Two STA $4014 instructions separated by NOP (2 cycles) and then an
        # extra CLC (2 cycles) + LDA $00 (3 cycles, odd) so the two DMAs hit
        # opposite CPU/APU cycle parities.
        code = bytearray([
            0xA9, 0x02,              # LDA #$02 (2)
            0x8D, 0x14, 0x40,        # STA $4014 (4 + DMA_A) -> next at 0x8005
            0xEA,                    # NOP (2)               -> 0x8006
            0xA5, 0x00,              # LDA $00 (3, flips parity) -> 0x8008
            0x8D, 0x14, 0x40,        # STA $4014 (4 + DMA_B) -> next at 0x800B
            0xEA,                    # NOP                   -> 0x800C
        ])
        done = ratnes("run", self.rom(_stub_rom(code)), "--trace", "--cycles", 1500)
        self.assertEqual(done.returncode, 0, done.stderr)
        rows = _parse_trace(done.stdout)
        by_pc = {row["pc"]: row["cyc"] for row in rows}
        # The trace has one line per instruction, at the cycle its opcode
        # fetch was first attempted. The DMA holds the fetch of the NOP that
        # follows each STA $4014, so it shows as extra cycles between that
        # NOP and the instruction after it: subtract the NOP's own 2.
        self.assertEqual(by_pc[0x8005] - by_pc[0x8002], 4)
        self.assertEqual(by_pc[0x800B] - by_pc[0x8008], 4)
        dma_a = (by_pc[0x8006] - by_pc[0x8005]) - 2
        dma_b = (by_pc[0x800C] - by_pc[0x800B]) - 2
        self.assertEqual(sorted([dma_a, dma_b]), [513, 514])

    def test_oam_dma_transfers_all_256_bytes(self):
        # Fill $0200..$02FF with i ^ 0xA5, run OAM DMA from page $02, then read
        # back every byte via $2003/$2004 (masking unimplemented sprite attribute
        # bits 2-4 on bytes where i & 3 == 2: https://www.nesdev.org/wiki/PPU_registers#OAMDATA).
        preamble = bytearray()
        for addr, byte in [(0x6000, 0x80), (0x6001, 0xDE), (0x6002, 0xB0), (0x6003, 0x61)]:
            preamble.extend((0xA9, byte, 0x8D, addr & 0xFF, (addr >> 8) & 0xFF))

        code = bytearray(preamble)
        code.extend([
            0xA2, 0x00,              # LDX #$00
        ])
        fill_pc = len(code)
        code.extend([
            0x8A,                    # TXA
            0x49, 0xA5,              # EOR #$A5
            0x9D, 0x00, 0x02,        # STA $0200,X
            0xE8,                    # INX
        ])
        code.extend([0xD0, (fill_pc - (len(code) + 2)) & 0xFF])  # BNE fill
        code.extend([
            0xA9, 0x00,              # LDA #$00
            0x8D, 0x03, 0x20,        # STA $2003
            0xA9, 0x02,              # LDA #$02
            0x8D, 0x14, 0x40,        # STA $4014
            0xA2, 0x00,              # LDX #$00
        ])
        loop_pc = len(code)
        code.extend([
            0x8E, 0x03, 0x20,        # STX $2003
            0xAD, 0x04, 0x20,        # LDA $2004
            0x85, 0x00,              # STA $00
            0x8A,                    # TXA
            0x49, 0xA5,              # EOR #$A5
            0x85, 0x01,              # STA $01
            0x8A,                    # TXA
            0x29, 0x03,              # AND #$03
            0xC9, 0x02,              # CMP #$02
            0xD0, 0x06,              # BNE no_mask (+6)
            0xA5, 0x01,              # LDA $01
            0x29, 0xE3,              # AND #$E3
            0x85, 0x01,              # STA $01
            # no_mask:
            0xA5, 0x01,              # LDA $01
            0xC5, 0x00,              # CMP $00
            0xD0, 0x00,              # BNE fail (patched)
        ])
        bne_fail_patch = len(code) - 1
        code.extend([
            0xE8,                    # INX
        ])
        code.extend([0xD0, (loop_pc - (len(code) + 2)) & 0xFF])  # BNE loop
        code.extend([0xA9, 0x00, 0x8D, 0x00, 0x60])              # pass: status=$00
        pass_spin = 0x8000 + len(code)
        code.extend([0x4C, pass_spin & 0xFF, (pass_spin >> 8) & 0xFF])
        fail_pos = len(code)
        code[bne_fail_patch] = (fail_pos - (bne_fail_patch + 1)) & 0xFF
        code.extend([0xA9, 0x01, 0x8D, 0x00, 0x60])              # fail: status=$01
        fail_spin = 0x8000 + len(code)
        code.extend([0x4C, fail_spin & 0xFF, (fail_spin >> 8) & 0xFF])

        done = ratnes("run", self.rom(_stub_rom(code)), "--blargg", "--cycles", 500_000)
        self.assertEqual(done.returncode, 0, done.stdout.decode() + done.stderr.decode())
        self.assertEqual(done.stdout.decode().splitlines()[0], "status: 00")

    def test_dmc_load_dma_fetches_sample_and_raises_irq(self):
        # Start a 1-byte DMC sample with IRQ enabled at $C000 (mirrored to $8000
        # on 16 KiB NROM) and verify $4015 bit 7 becomes set once DMC DMA fetches it.
        code = bytearray([
            0xA9, 0x8F,              # LDA #$8F (IRQ enable, max rate 54)
            0x8D, 0x10, 0x40,        # STA $4010
            0xA9, 0x00,              # LDA #$00 ($C000)
            0x8D, 0x12, 0x40,        # STA $4012
            0xA9, 0x00,              # LDA #$00 (1 byte)
            0x8D, 0x13, 0x40,        # STA $4013
            0xA9, 0x10,              # LDA #$10 (start DMC)
            0x8D, 0x15, 0x40,        # STA $4015
            # Wait long enough for DMC load DMA to complete.
            0xA2, 0x20,              # LDX #$20
            0xCA,                    # DEX
            0xD0, 0xFD,              # BNE -3
            0xAD, 0x15, 0x40,        # LDA $4015
            0x29, 0x80,              # AND #$80
            0xF0, 0x05,              # BEQ fail
            0xA9, 0x00,              # LDA #$00 (pass)
            0x4C, 0x00, 0x00,        # JMP done (patched below)
        ])
        preamble = 20
        done_pc = 0x8000 + preamble + len(code) + 2
        code[-2] = done_pc & 0xFF
        code[-1] = (done_pc >> 8) & 0xFF
        code.extend([0xA9, 0x01])    # fail: LDA #$01
        code.extend([0x8D, 0x00, 0x60])
        spin_pc = 0x8000 + preamble + len(code)
        code.extend([0x4C, spin_pc & 0xFF, (spin_pc >> 8) & 0xFF])

        # Strip the trailing default status write from _blargg_result so the
        # branch's status write is the final one.
        buf = bytearray()
        for addr, byte in [(0x6000, 0x80), (0x6001, 0xDE), (0x6002, 0xB0), (0x6003, 0x61)]:
            buf.extend((0xA9, byte, 0x8D, addr & 0xFF, (addr >> 8) & 0xFF))
        buf.extend(code)
        done = ratnes("run", self.rom(_stub_rom(buf)), "--blargg", "--cycles", 100_000)
        self.assertEqual(done.returncode, 0, done.stdout.decode() + done.stderr.decode())
        self.assertEqual(done.stdout.decode().splitlines()[0], "status: 00")

    def test_dmc_dma_steals_cycles_from_cpu(self):
        # Measure cycles between STA $4015 (start DMC) and a later NOP; with DMC
        # DMA active, the loop must take 3 or 4 extra cycles compared to DMC off.
        def run_with(enable):
            code = bytearray([
                0xA9, 0x0F,          # LDA #$0F
                0x8D, 0x10, 0x40,    # STA $4010
                0xA9, 0x00,          # LDA #$00
                0x8D, 0x12, 0x40,    # STA $4012
                0xA9, 0x00,          # LDA #$00 (1 byte)
                0x8D, 0x13, 0x40,    # STA $4013
                0xA9, enable,        # LDA #$10 or #$00
                0x8D, 0x15, 0x40,    # STA $4015 (0x8011)
                0xEA, 0xEA, 0xEA, 0xEA, 0xEA, 0xEA,
                0xEA,                # 0x801A (after 7 NOPs = 14 cycles)
            ])
            done = ratnes("run", self.rom(_stub_rom(code)), "--trace", "--cycles", 500)
            self.assertEqual(done.returncode, 0, done.stderr)
            by_pc = {r["pc"]: r["cyc"] for r in _parse_trace(done.stdout)}
            return by_pc[0x801A] - by_pc[0x8011]

        delta = run_with(0x10) - run_with(0x00)
        self.assertIn(delta, (3, 4))

    def test_4015_bit5_is_open_bus(self):
        # https://www.nesdev.org/wiki/Open_bus_behavior
        # $4015 bit 5 reflects the internal data bus latch. Use indexed
        # addressing across $3FF0 + $25 = $4015 so the dummy read of PPU open
        # bus ($3F15) immediately precedes the $4015 read (avoiding $40's
        # zero bit 5 from LDA $4015's operand fetch).
        code = bytearray([
            0xA9, 0x20,              # LDA #$20
            0x8D, 0x02, 0x20,        # STA $2002 (sets PPU io_latch = $20)
            0xA2, 0x25,              # LDX #$25
            0xBD, 0xF0, 0x3F,        # LDA $3FF0, X (dummy read $3F15=$20, read $4015)
            0x29, 0x20,              # AND #$20
            0x85, 0x00,              # STA $00
            0xA9, 0x00,              # LDA #$00
            0x8D, 0x02, 0x20,        # STA $2002 (sets PPU io_latch = $00)
            0xBD, 0xF0, 0x3F,        # LDA $3FF0, X (dummy read $3F15=$00, read $4015)
            0x29, 0x20,              # AND #$20
            0x85, 0x01,              # STA $01
        ])
        done = ratnes(
            "run", self.rom(_stub_rom(code)),
            "--cycles", 200, "--peek", "0000,0001",
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = dict(
            line[5:].split("=")
            for line in done.stdout.decode().splitlines()
            if line.startswith("peek ")
        )
        self.assertEqual(lines["0000"], "20")
        self.assertEqual(lines["0001"], "00")

    def test_oam_dma_page_40_does_not_clear_frame_irq(self):
        # https://www.nesdev.org/wiki/DMA#Bus_conflicts
        # Executing STA $4014 from ROM ($8000) with A=$40 must not activate the
        # internal APU registers, so $4015 bit 6 stays set across the DMA.
        code = bytearray([
            0x78,                    # SEI
            0xA9, 0x00,              # LDA #$00 (4-step, IRQ enabled)
            0x8D, 0x17, 0x40,        # STA $4017
            0xA2, 0x00,              # LDX #$00
            0xA0, 0x1E,              # LDY #$1E (wait > 30000 cycles)
            # loop (0x800A):
            0xCA,                    # DEX (2)
            0xD0, 0xFD,              # BNE -3 (~1280 cycles per Y)
            0x88,                    # DEY
            0xD0, 0xFA,              # BNE -6
            0xA9, 0x40,              # LDA #$40
            0x8D, 0x14, 0x40,        # STA $4014 (OAM DMA from $4000..$40FF)
            0xAD, 0x15, 0x40,        # LDA $4015
            0x29, 0x40,              # AND #$40
            0x85, 0x00,              # STA $00
        ])
        done = ratnes(
            "run", self.rom(_stub_rom(code)),
            "--cycles", 60_000, "--peek", "0000",
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("peek 0000=40", done.stdout.decode().splitlines())

    def test_controller_double_read_returns_same_bit(self):
        # https://www.nesdev.org/wiki/Standard_controller
        # SLO $4016,X performs two consecutive reads while /OE stays low;
        # the second read must see bit 8 (0) rather than shifting into bit 9 (1).
        code = bytearray([
            0xA9, 0x01,              # LDA #$01
            0x8D, 0x16, 0x40,        # STA $4016
            0xA9, 0x00,              # LDA #$00
            0x8D, 0x16, 0x40,        # STA $4016 (latch 0x00)
            0xA2, 0x07,              # LDX #$07
            # loop (0x800C):
            0xAD, 0x16, 0x40,        # LDA $4016 (read 7 times)
            0xCA,                    # DEX
            0xD0, 0xFA,              # BNE loop
            0x1F, 0x16, 0x40,        # SLO $4016, X (X=0: reads $4016 twice)
            0x29, 0x02,              # AND #$02 (must be 0; bit 9 would shift to bit 1)
            0x85, 0x00,              # STA $00
        ])
        done = ratnes(
            "run", self.rom(_stub_rom(code)),
            "--cycles", 500, "--peek", "0000",
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("peek 0000=00", done.stdout.decode().splitlines())

    def test_controller_strobe_depends_on_get_put_parity(self):
        # https://www.nesdev.org/wiki/Standard_controller
        # DEC $4016 pulses bit 0 for a single cycle ($40 -> $41 -> $40? Write 1
        # writes the read value back; write $41 to $4016 via open bus so DEC
        # produces a 1-cycle high pulse only on the active GET->PUT phase).
        def run_dec(flip_parity):
            code = bytearray([
                0xA9, 0x01,          # LDA #$01
                0x8D, 0x16, 0x40,    # STA $4016
                0xA9, 0x00,          # LDA #$00
                0x8D, 0x16, 0x40,    # STA $4016 (latch 0x00)
                0xA2, 0x08,          # LDX #$08
                # drain (shift becomes $FF):
                0xAD, 0x16, 0x40,    # LDA $4016
                0xCA,                # DEX
                0xD0, 0xFA,          # BNE drain
                0xA9, 0x02,          # LDA #$02
                0x8D, 0x14, 0x40,    # STA $4014 (sync to GET after OAM DMA)
            ])
            if flip_parity:
                code.extend([0xA5, 0x00])  # LDA $00 (3 cycles -> flips parity)
            code.extend([
                0xCE, 0x16, 0x40,    # DEC $4016 (reads $41, writes $41 then $40)
                0xAD, 0x16, 0x40,    # LDA $4016 (0 if re-strobed, 1 if not)
                0x29, 0x01,          # AND #$01
                0x85, 0x00,          # STA $00
            ])
            done = ratnes(
                "run", self.rom(_stub_rom(code)),
                "--cycles", 2000, "--peek", "0000",
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            for line in done.stdout.decode().splitlines():
                if line.startswith("peek 0000="):
                    return line.split("=")[1]
            self.fail("missing peek 0000")

        self.assertEqual(sorted([run_dec(False), run_dec(True)]), ["00", "01"])


if __name__ == "__main__":
    unittest.main()
