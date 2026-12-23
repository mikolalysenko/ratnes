"""Console-level tests for DMA, interrupts, and CPU/APU/bus interactions."""
import itertools
import os
import re
import tempfile
import unittest

from harness import DMC_PHASE_DELAY, ines, ratnes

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

    def _run_movie_trace(self, rom_bytes, movie_extra, cycles):
        rom_path = self.rom(rom_bytes)
        movie_lines = [
            "rnm 1",
            "region ntsc",
            "power-on.ram fill:00",
            "power-on.alignment 0",
            *movie_extra,
            "port0 gamepad",
            "port1 none",
            "port2 none",
            "f . ........ -",
        ]
        movie_path = os.path.join(self.dir.name, "test.rnm")
        with open(movie_path, "w", encoding="ascii") as out:
            out.write("\n".join(movie_lines) + "\n")
        done = ratnes(
            "run", rom_path, "--movie", movie_path, "--trace", "--cycles", cycles,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        return _parse_trace(done.stdout)

    def test_implicit_stop_unexpected_reload_parameter(self):
        # https://www.nesdev.org/wiki/DMA
        # https://www.nesdev.org/wiki/APU_DMC
        # When a 1-byte non-looping sample's output unit empties in the same
        # APU cycle as a load DMA, post-mid-1990 RP2A03G/H (unexpected-dmc-reload 1)
        # performs an extra 4-cycle reload DMA; earlier chips (0) perform none.
        def build_rom(nops_before):
            code = bytearray(DMC_PHASE_DELAY)
            code.extend([
                0xA9, 0x0F,          # LDA #$0F (rate 54, non-looping)
                0x8D, 0x10, 0x40,    # STA $4010
                0xA9, 0x00,          # LDA #$00 ($C000, 1 byte)
                0x8D, 0x12, 0x40,    # STA $4012
                0x8D, 0x13, 0x40,    # STA $4013
                0xA9, 0x10,          # LDA #$10 (start 1st 1-byte sample)
                0x8D, 0x15, 0x40,    # STA $4015
                0xA2, 0xC8,          # LDX #$C8 (~1000 cycles, past 1st rollover)
                0xCA,                # DEX
                0xD0, 0xFD,          # BNE -3
            ])
            code.extend([0xEA] * nops_before)
            sta2_pc = 0x8000 + len(code)
            code.extend([0x8D, 0x15, 0x40])  # STA $4015 (2nd load DMA)
            code.extend([0xEA] * 10)
            end_pc = 0x8000 + len(code)
            code.extend([0xEA])
            return _stub_rom(code), sta2_pc, end_pc

        # Scan a few 2-cycle NOP steps to find the exact rollover window where
        # DmcRead lands on the same APU cycle as output-unit rollover.
        deltas_on = {}
        deltas_off = {}
        for nops in range(70, 96):
            rom_bytes, sta2_pc, end_pc = build_rom(nops)
            on_rows = {r["pc"]: r["cyc"] for r in self._run_movie_trace(rom_bytes, [], 2522)}
            off_rows = {
                r["pc"]: r["cyc"]
                for r in self._run_movie_trace(
                    rom_bytes, ["power-on.unexpected-dmc-reload 0"], 2522,
                )
            }
            deltas_on[nops] = on_rows[end_pc] - on_rows[sta2_pc]
            deltas_off[nops] = off_rows[end_pc] - off_rows[sta2_pc]

        diffs = {n: deltas_on[n] - deltas_off[n] for n in deltas_on}
        # At the same-APU-cycle rollover (dmc_after_load == 3), post-1990 steals
        # 4 extra cycles compared to pre-1990.
        self.assertIn(4, diffs.values(), f"expected +4 diff in {diffs}")
        # At the previous-APU-cycle rollover (dmc_after_load == 1), both chips
        # perform the 1-cycle implicit-stop abort (+1 above baseline load cost).
        base = min(deltas_off.values())
        self.assertIn(base + 1, deltas_off.values(), f"expected +1 abort in {deltas_off}")

    def test_implicit_stop_abort_dropped_on_write_cycle(self):
        # https://www.nesdev.org/wiki/DMA
        # Unlike a regular DMA, a 1-cycle implicit-stop abort that falls on a
        # CPU write cycle (JSR stack push) is dropped instead of delayed.
        def measure(use_jsr):
            results = []
            for nops in range(70, 96):
                code = bytearray(DMC_PHASE_DELAY)
                code.extend([
                    0xA9, 0x0F,          # LDA #$0F
                    0x8D, 0x10, 0x40,    # STA $4010
                    0xA9, 0x00,          # LDA #$00
                    0x8D, 0x12, 0x40,    # STA $4012
                    0x8D, 0x13, 0x40,    # STA $4013
                    0xA9, 0x10,          # LDA #$10
                    0x8D, 0x15, 0x40,    # STA $4015
                    0xA2, 0xC8,          # LDX #$C8
                    0xCA,                # DEX
                    0xD0, 0xFD,          # BNE -3
                ])
                code.extend([0xEA] * nops)
                sta2_pc = 0x8000 + len(code)
                code.extend([0x8D, 0x15, 0x40])  # STA $4015
                if use_jsr:
                    target = 0x8000 + len(code) + 4
                    code.extend([0x20, target & 0xFF, (target >> 8) & 0xFF, 0xEA])
                    end_pc = target
                else:
                    code.extend([0xEA, 0xEA, 0xEA])
                    end_pc = 0x8000 + len(code)
                code.extend([0xEA])
                rows = {r["pc"]: r["cyc"] for r in self._run_movie_trace(_stub_rom(code), [], 2522)}
                results.append(rows[end_pc] - rows[sta2_pc])
            return results

        nop_deltas = measure(False)
        jsr_deltas = measure(True)
        self.assertIn(min(nop_deltas) + 1, nop_deltas, f"expected +1 abort in {nop_deltas}")
        self.assertNotIn(min(jsr_deltas) + 1, jsr_deltas, f"abort should drop on JSR write in {jsr_deltas}")

    def test_dmc_disable_on_delayed_load_halt_does_not_cancel(self):
        # https://www.nesdev.org/wiki/DMA
        # STX $4015 (X=$10) followed immediately by STA $4015 (A=$00) lands the
        # disable write on the pending load DMA's halt cycle (GET+4), delaying
        # the halt by 1 cycle without cancelling the load DMA.
        def run_case(flip_parity, disable_after):
            code = bytearray([
                0xA9, 0x0F,          # LDA #$0F
                0x8D, 0x10, 0x40,    # STA $4010
                0xA9, 0x00,          # LDA #$00
                0x8D, 0x12, 0x40,    # STA $4012
                0x8D, 0x13, 0x40,    # STA $4013
                0xA2, 0x10,          # LDX #$10
            ])
            if flip_parity:
                code.extend([0xA5, 0x00])  # LDA $00 (3 cycles -> flips parity)
            stx_pc = 0x8000 + len(code)
            code.extend([0x8E, 0x15, 0x40])  # STX $4015 (enable DMC load DMA)
            if disable_after:
                code.extend([0x8D, 0x15, 0x40])  # STA $4015 (disable DMC 4 cycles later)
            else:
                code.extend([0xEA, 0xEA])        # NOP; NOP (4 cycles, no disable)
            code.extend([0xEA] * 6)
            end_pc = 0x8000 + len(code)
            code.extend([0xEA])
            done = ratnes("run", self.rom(_stub_rom(code)), "--trace", "--cycles", 500)
            self.assertEqual(done.returncode, 0, done.stderr)
            by_pc = {r["pc"]: r["cyc"] for r in _parse_trace(done.stdout)}
            return by_pc[end_pc] - by_pc[stx_pc]

        # Expected instruction time without DMA is 4 + 4 + 12 = 20 cycles.
        # Even with STA $4015 = $00 right after STX $4015 = $10, the load DMA
        # still runs (stealing 3 or 4 cycles -> 23 or 24 total).
        for flip in (False, True):
            with_disable = run_case(flip, True)
            without_disable = run_case(flip, False)
            self.assertIn(with_disable, (23, 24), f"flip={flip} with_disable={with_disable}")
            self.assertIn(without_disable, (23, 24), f"flip={flip} without_disable={without_disable}")


class TakenBranchInterruptTests(unittest.TestCase):
    """A taken branch that crosses no page looks for interrupts before its second cycle only.

    https://www.nesdev.org/wiki/CPU_interrupts#Branch_instructions_and_interrupts. blargg's
    `5-branch_delays_irq` pins it for IRQ. For NMI, where emulators differ, a switch-level simulation
    of the Visual 2A03 netlist gave the figures below (docs/compare-sweep.md, N1).
    """

    def latencies(self, loop):
        """The dots from the start of vertical blank to the first instruction of the NMI's handler, over
        40 frames. Each frame moves a 3-cycle loop by a dot, so they cover all of its 9 positions."""
        code = bytearray(b"\x78\xA2\xFF\x9A\x2C\x02\x20\x10\xFB\x2C\x02\x20\x10\xFB")  # two vblanks
        code += b"\xA9\x80\x8D\x00\x20\x38"  # NMI on; SEC
        code += loop(0x8000 + len(code))
        image = _stub_rom(code, {0x1000: b"\x40", 0x3FFA: b"\x00\x90"})  # RTI
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "loop.nes")
            with open(path, "wb") as out:
                out.write(image)
            done = ratnes("run", path, "--trace", "--frames", 45)
        self.assertEqual(done.returncode, 0, done.stderr)
        at = re.findall(rb"^9000 .*PPU:\s*(\d+),\s*(\d+)", done.stdout, re.M)
        self.assertGreater(len(at), 38)
        # The trace gives the dot that comes next, so dot 1, which raises the NMI, has run at 2.
        return sorted({(int(line) - 241) * 341 + int(dot) - 2 for line, dot in at[1:]})

    def test_nmi_waits_a_cycle_longer(self):
        jump = self.latencies(lambda at: bytes([0x4C, at & 0xFF, at >> 8]))
        branch = self.latencies(lambda at: b"\xB0\xFE")
        # The netlist: 202 to 273 half clocks for JMP to itself and 226 to 297 for BCS, to the rise
        # of M2 in the handler's first cycle, which is 9 half clocks into it. A dot is 8. There the
        # chips are joined by bare wires, and the CPU sees a dot that begins up to the end of its
        # cycle, master clock 12. On a console it is 7 (`Timing::lines_at`): 10 half clocks more.
        self.assertEqual((len(jump), jump[-1] - jump[0]), (9, 8), jump)
        self.assertEqual(branch, [dots + 3 for dots in jump])
        self.assertLessEqual(abs(jump[0] - (202 - 9 + 10) / 8), 1, jump)


def _delay(cycles):
    """Code that takes `cycles` cycles, 20 or more, and leaves A as it was."""
    out = b""
    while cycles > 1280:
        out += b"\xA2\xFF\xCA\xD0\xFD"
        cycles -= 2 + 255 * 5 - 1
    if cycles > 20:
        turns = (cycles - 8) // 5
        out += bytes([0xA2, turns, 0xCA, 0xD0, 0xFD])
        cycles -= 1 + 5 * turns
    if cycles % 2:
        out += b"\x24\x00"
        cycles -= 3
    return out + b"\xEA" * (cycles // 2)


class DmcTieTests(unittest.TestCase):
    """Two events on one cycle, where emulators differ. The expected figures are measurements on a
    switch-level simulation of the Visual 2A03 netlist (docs/compare-sweep.md, 0.8)."""

    def trace(self, image, cycles):
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "tie.nes")
            with open(path, "wb") as out:
                out.write(image)
            done = ratnes("run", path, "--trace", "--cycles", cycles)
        self.assertEqual(done.returncode, 0, done.stderr)
        return [(row["pc"], row["cyc"]) for row in _parse_trace(done.stdout)]

    def fetches(self, wait):
        """A sample at rate 14, and $4010 written with rate 12 `wait` cycles into it. Which of the 4-cycle
        LDAs after that a fetch lengthens: (cycles from the first LDA, how much longer)."""
        code = bytearray(b"\x78\xD8\xA2\xFF\x9A\xA9\x40\x8D\x17\x40\xA9\x0E\x8D\x10\x40")
        code += b"\xA9\x00\x8D\x12\x40\xA9\x01\x8D\x13\x40" + _delay(1400) + b"\xA9\x10\x8D\x15\x40"
        code += _delay(600 + wait) + b"\xA9\x0C\x8D\x10\x40"
        first = 0x8000 + len(code)
        rows = self.trace(_stub_rom(code + b"\xAD\x00\x02" * 600), 3800 + wait)
        rows = [row for row in rows if first <= row[0] < first + 1800]
        return [(at - rows[0][1], after - at - 4)
                for (_, at), (_, after) in zip(rows, rows[1:]) if after - at != 4][:2]

    def test_rate_written_as_the_timer_reloads(self):
        """Up to the tie and on it the timer reloads with the new period: the next fetch but one is 848
        cycles, 8 times 106, after the last. A cycle later one bit has the old one: 34 cycles less."""
        # (first and last wait on the netlist, fetches). ratnes reaches its first instruction two cycles
        # sooner after a reset, so it waits two more.
        for low, high, wanted in (
            (33, 36, [(8, 4), (856, 4)]), (37, 40, [(4, 4), (852, 4)]), (41, 44, [(0, 4), (848, 4)]),
            (45, 45, [(0, 3), (811, 4)]), (46, 46, [(808, 4), (1656, 4)]), (47, 50, [(804, 4), (1652, 4)]),
            (51, 54, [(800, 4), (1648, 4)]),
        ):
            for wait in range(low, high + 1):
                self.assertEqual(self.fetches(wait + 2), wanted, wait)

    def loop(self, count):
        """A looping sample at rate 15 beside LDA $10; BNE back to it, and the FME-7's interrupt
        `count` cycles after its counter starts (https://www.nesdev.org/wiki/Sunsoft_FME-7)."""
        code = bytearray(b"\x78\xD8\xA2\xFF\x9A\xA9\x40\x8D\x17\x40\xA9\x4F\x8D\x10\x40\xA9\x00\x8D\x12\x40")
        code += b"\xA9\x0F\x8D\x13\x40\xA9\x10\x8D\x15\x40\xA9\x01\x85\x10"
        for register, value in ((0x0E, count & 0xFF), (0x0F, count >> 8), (0x0D, 0x81)):
            code += bytes([0xA9, register, 0x8D, 0x00, 0x80, 0xA9, value, 0x8D, 0x00, 0xA0])
        load = 0xE000 + len(code) + 1
        code += b"\x58\xA5\x10\xD0\xFC"
        prg = bytearray(b"\xEA" * 32768)
        prg[0x6000:0x6000 + len(code)] = code
        prg[0x7F00:0x7F03] = b"\x4C\x00\xFF"
        prg[0x7FFA:] = b"\x00\xFF\x00\xE0\x00\xFF"
        return ines(prg, mapper=69), load

    def test_interrupt_while_a_fetch_stalls_the_loop(self):
        """Where the interrupt's line falls, cycle by cycle, against the instruction it follows. In the
        third cycle of the taken branch it is too late for the branch, however long a fetch holds it."""
        image, load = self.loop(6000)
        rows = self.trace(image, 3500)
        start = next(k for k, row in enumerate(rows) if row[0] == load)
        stalls = [("LDA" if pc == load else "BNE", at) for (pc, at), (_, after) in zip(rows[start:], rows[start + 1:])
                  if after - at > 3]
        found = set()
        for name, at in stalls[1:4]:
            entries = []
            for count in range(at - rows[start][1] - 12, at - rows[start][1] + 36):
                image, _ = self.loop(count)
                rows_now = self.trace(image, 3500)
                entry = next(k for k, row in enumerate(rows_now) if row[0] == 0xFF00)
                entries.append(("L" if rows_now[entry - 1][0] == load else "B", rows_now[entry][1]))
            runs = [(last, len(list(same))) for (last, _), same in itertools.groupby(entries)]
            longest = max(range(1, len(runs) - 1), key=lambda k: runs[k][1])
            found.add((name, " ".join("%s%d" % run for run in runs[longest - 2:longest + 3])))
        # The instruction that finished before the interrupt was taken, and for how many cycles of the line.
        self.assertEqual(found, {
            ("LDA", "L4 B2 L8 B2 L4"),  # the fetch holds the LDA
            ("BNE", "B2 L4 B6 L4 B2"),  # the BNE's opcode
            ("BNE", "L4 B2 L8 B2 L4"),  # the BNE's third cycle: the next LDA goes first
        })


if __name__ == "__main__":
    unittest.main()
