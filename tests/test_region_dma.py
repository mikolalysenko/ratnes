"""Per-region DMC DMA register conflict tests (issue #28 item 5).

On the NTSC 2A03 and Dendy UA6527P, DMA no-operation halt cycles repeat the
CPU's pending read of $4016/$4017, $2007, $2002, and $4015, and DMA reads
matching $4015/$4016/$4017 in their low 5 bits while the 6502 holds an address
in $4000-$401F trigger those internal registers. On the PAL 2A07 these extra
reads and cross-joypad conflicts do not occur, because DMA halts it only in a
cycle that fetches an opcode (tests/test_pal_dma_traces.py has the traces).

References: https://www.nesdev.org/wiki/DMA#Register_conflicts
https://forums.nesdev.org/viewtopic.php?p=300927
"""
import hashlib
import os
import tempfile
import unittest

from harness import DMC_PHASE_DELAY, ines, ratnes

REGIONS = ("ntsc", "pal", "dendy")


def _rom(code, nmi_code=None):
    prg = bytearray(b"\xEA" * 16384)
    prg[:len(code)] = code
    prg[0x3FFC] = 0x00
    prg[0x3FFD] = 0x80
    if nmi_code is not None:
        nmi_off = 0x1000
        prg[nmi_off:nmi_off + len(nmi_code)] = nmi_code
        nmi_addr = 0x8000 + nmi_off
        prg[0x3FFA] = nmi_addr & 0xFF
        prg[0x3FFB] = (nmi_addr >> 8) & 0xFF
    return ines(prg)


def _rnm_movie(rom_bytes, region, pad1="........", pad2="........", frames=20):
    sha_hex = hashlib.sha256(rom_bytes).hexdigest()
    lines = [
        "rnm 1",
        f"rom-sha256 {sha_hex}",
        f"region {region}",
        "power-on.ram fill:00",
        "power-on.alignment 0",
        "port0 gamepad",
        "port1 gamepad",
        "port2 none",
    ]
    lines.extend(f"f . {pad1} {pad2}" for _ in range(frames))
    return ("\n".join(lines) + "\n").encode("utf-8")


def _peek(stdout):
    out = {}
    for line in stdout.decode("utf-8", errors="replace").splitlines():
        if line.startswith("peek "):
            addr, val = line[5:].split("=", 1)
            out[addr] = int(val, 16)
    return out


def _spin_here(code, base=0x8000):
    pc = base + len(code)
    code.extend((0x4C, pc & 0xFF, (pc >> 8) & 0xFF))


def _wait_vbl_poll(code, base=0x8000):
    """BIT $2002; BPL -5."""
    code.extend((0x2C, 0x02, 0x20, 0x10, 0xFB))


def _strobe_pads(code):
    """Strobe $4016 high then low, latching both controllers."""
    code.extend((
        0xA9, 0x01, 0x8D, 0x16, 0x40,  # LDA #$01; STA $4016
        0xA9, 0x00, 0x8D, 0x16, 0x40,  # LDA #$00; STA $4016
    ))


def _dmc_setup(code, rate=0x0F, addr=0x00, length=0x00):
    code.extend((
        0xA9, rate, 0x8D, 0x10, 0x40,    # STA $4010
        0xA9, addr, 0x8D, 0x12, 0x40,    # STA $4012
        0xA9, length, 0x8D, 0x13, 0x40,  # STA $4013
    ))


def _sync_get_and_start_dmc(code, oam_page=0x02):
    """Synchronize CPU/APU cycle parity via OAM DMA (ends on PUT -> next is GET),
    then issue STA $4015 (#$10) on a GET cycle so the DMC load DMA's HaltRepeat
    lands on cycle 4 (the register read cycle) of an immediately following 4-cycle
    `LDA abs` instruction.
    """
    code.extend((
        0xA9, oam_page, 0x8D, 0x14, 0x40,  # STA $4014 -> next cycle is GET
        0x24, 0x00,                        # BIT $00 (3: GET, PUT, GET)
        0xA9, 0x10,                        # LDA #$10 (2: PUT, GET)
        0x8D, 0x15, 0x40,                  # STA $4015 (4: PUT, GET, PUT, GET write!)
    ))


def _delay_nested(code, outer_n, inner_m):
    """Nested delay taking `outer_n * (5 * inner_m + 6) + 1` cycles (when no
    branch crosses a page boundary). Clobbers X and Y."""
    code.extend((
        0xA0, outer_n,          # LDY #outer_n
        0xA2, inner_m,          # outer: LDX #inner_m
        0xCA,                   # inner: DEX
        0xD0, 0xFD,             # BNE inner (-3)
        0x88,                   # DEY
        0xD0, 0xF8,             # BNE outer (-8)
    ))


class RegionDmaConflictTests(unittest.TestCase):
    """Verify PAL 2A07 omits 2A03 DMC DMA register conflicts while NTSC and Dendy
    retain them (https://www.nesdev.org/wiki/DMA#Register_conflicts)."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def _run(self, rom_bytes, region, cycles, peek_addrs, pad1=None, pad2=None):
        rom_path = os.path.join(self.dir.name, f"test_{region}.nes")
        with open(rom_path, "wb") as f:
            f.write(rom_bytes)
        args = [
            "run", rom_path,
            "--region", region,
            "--cycles", str(cycles),
            "--peek", ",".join(peek_addrs),
        ]
        if pad1 is not None or pad2 is not None:
            rnm_path = os.path.join(self.dir.name, f"test_{region}.rnm")
            with open(rnm_path, "wb") as f:
                f.write(_rnm_movie(
                    rom_bytes, region,
                    pad1=pad1 or "........",
                    pad2=pad2 or "........",
                ))
            args.extend(["--movie", rnm_path])
        done = ratnes(*args)
        self.assertEqual(
            done.returncode, 0,
            f"ratnes ({region}) failed: {done.stderr.decode(errors='replace')}",
        )
        return _peek(done.stdout)

    def _joypad_conflict_rom(self, port_addr):
        # Strobe both controllers, start a DMC load DMA aligned to the first
        # `LDA $4016/$4017` read, then shift all 8 bits (LSB first) into $00.
        lo = port_addr & 0xFF
        hi = (port_addr >> 8) & 0xFF
        code = bytearray()
        _dmc_setup(code)
        _strobe_pads(code)
        _sync_get_and_start_dmc(code)
        # First read collides with DMC load DMA (HaltRepeat x2, DmcRead, Cpu).
        code.extend((
            0xAD, lo, hi,       # LDA $4016/$4017
            0x4A,               # LSR A
            0x66, 0x00,         # ROR $00
        ))
        # Remaining 7 reads without DMA interference.
        for _ in range(7):
            code.extend((
                0xAD, lo, hi,
                0x4A,
                0x66, 0x00,
            ))
        _spin_here(code)
        return _rom(code)

    def test_dmc_dma_4016_controller_conflict(self):
        # Pad 1 = R.D..S.A = 0xA5 (bits: A=1, B=0, Sel=1, Sta=0, U=0, D=1, L=0, R=1).
        # On NTSC/Dendy, the extra /OE release drops bit 0 -> (0xA5 >> 1) | 0x80 = 0xD2.
        # On PAL, no extra read occurs -> 0xA5 intact.
        rom = self._joypad_conflict_rom(0x4016)
        for region in REGIONS:
            vals = self._run(rom, region, 5_000, ("0000",), pad1="R.D..S.A")
            expected = 0xA5 if region == "pal" else 0xD2
            self.assertEqual(
                vals["0000"], expected,
                f"{region} $4016 read during DMC DMA: got {vals['0000']:02X}, want {expected:02X}",
            )

    def test_dmc_dma_4017_controller_conflict(self):
        # Pad 2 = RL...S.A = 0xC5 -> NTSC/Dendy drops bit 0 -> 0xE2; PAL keeps 0xC5.
        rom = self._joypad_conflict_rom(0x4017)
        for region in REGIONS:
            vals = self._run(rom, region, 5_000, ("0000",), pad2="RL...S.A")
            expected = 0xC5 if region == "pal" else 0xE2
            self.assertEqual(
                vals["0000"], expected,
                f"{region} $4017 read during DMC DMA: got {vals['0000']:02X}, want {expected:02X}",
            )

    def test_dmc_dma_other_joypad_low5_conflict(self):
        # Reading $4016 while DMC reads $C017 (low 5 bits == 0x17) clocks $4017
        # on NTSC/Dendy, but must NOT clock $4017 on PAL.
        # Sample length 33 ($4013 = 2) covers $C000..$C020, hitting $C017 at byte 23.
        # Four passes of odd total length (even CPU cycles + 1 load DMA [3] +
        # 32 reload DMAs [128] = odd) visit all 4 residues mod 4 against the
        # free-running DMC timer (432 or 400 cycles/byte, both 0 mod 4), so
        # exactly one pass collides DmcRead($C017) with `LDA $4016` on every region.
        code = bytearray(DMC_PHASE_DELAY)
        _dmc_setup(code, rate=0x0F, addr=0x00, length=0x02)
        # Wait ~500 cycles so DMC timer reloads at rate $0F (not power-on rate 0).
        _delay_nested(code, 2, 48)
        _strobe_pads(code)
        code.extend((0xA9, 0x04, 0x85, 0x10))  # LDA #$04; STA $10 (4 passes)

        pass_pc = 0x8000 + len(code)
        # Start 33-byte DMC sample (6 cycles).
        code.extend((0xA9, 0x10, 0x8D, 0x15, 0x40))
        # Wait 8,411 cycles (odd; inner/outer stay within page $80xx).
        _delay_nested(code, 10, 167)
        # 450 back-to-back `LDA $4016` (1,800 cycles: brackets PAL ~8,800-9,200
        # and NTSC/Dendy ~9,504-9,936 for byte 23 = $C017).
        for _ in range(450):
            code.extend((0xAD, 0x16, 0x40))
        # Wait 5,511 cycles (odd) so all 33 bytes finish naturally (no abort).
        # Place this nested loop with explicit non-page-crossing alignment.
        while (len(code) & 0xFF) > 0xF0:
            code.append(0xEA)
        _delay_nested(code, 10, 109)
        # Decrement pass counter and loop (5 + 2 + 3 = 10 cycles when taken).
        code.extend((
            0xC6, 0x10,                    # DEC $10
            0xF0, 0x03,                    # BEQ +3 (done)
            0x4C, pass_pc & 0xFF, (pass_pc >> 8) & 0xFF,
        ))
        # Read all 8 bits of pad 2 ($4017) into $01.
        for _ in range(8):
            code.extend((
                0xAD, 0x17, 0x40,          # LDA $4017
                0x4A,                      # LSR A
                0x66, 0x01,                # ROR $01
            ))
        _spin_here(code)
        rom = _rom(code)

        for region in REGIONS:
            vals = self._run(rom, region, 85_000, ("0001",), pad2="RL...S.A")
            expected = 0xC5 if region == "pal" else 0xE2
            self.assertEqual(
                vals["0001"], expected,
                f"{region} $4017 after $4016/DmcRead($C017): got {vals['0001']:02X}, want {expected:02X}",
            )

    def test_dmc_dma_2007_ppudata_conflict(self):
        # Write $11..$66 to nametable $2000..$2005, prime read_buffer with $11,
        # then read $2007 during a DMC load DMA and read $2007 again.
        # NTSC/Dendy: the halted CPU repeats its read in the halt cycle and in the dummy cycle, and
        # both count, so $11 and $22 are passed over -> CPU sees ($33, $44). Consoles print it so in
        # three positions of the clocks out of four, this one among them (blargg's
        # dma_2007_read.nes, CRC 5E3DF9C4, which test_clock_edges.py runs in all four; there the
        # DMA has one more repeat); in the fourth, the second of two reads in neighbouring cycles
        # is lost. This test expected ($22, $33) before, as if that held in every position.
        # PAL: the CPU doesn't repeat its read -> CPU sees ($11, $22).
        # https://www.nesdev.org/wiki/DMA#Register_conflicts
        code = bytearray()
        # Wait past PPU warmup (2 VBL polls).
        _wait_vbl_poll(code)
        _wait_vbl_poll(code)
        # Write $11..$66 to $2000..$2005.
        code.extend((
            0xA9, 0x20, 0x8D, 0x06, 0x20,  # PPUADDR = $2000
            0xA9, 0x00, 0x8D, 0x06, 0x20,
        ))
        for b in (0x11, 0x22, 0x33, 0x44, 0x55, 0x66):
            code.extend((0xA9, b, 0x8D, 0x07, 0x20))
        # Reset PPUADDR to $2000 and prime read_buffer = $11.
        code.extend((
            0xA9, 0x20, 0x8D, 0x06, 0x20,
            0xA9, 0x00, 0x8D, 0x06, 0x20,
            0xAD, 0x07, 0x20,              # prime read_buffer = $11, v = $2001
        ))
        _dmc_setup(code)
        _sync_get_and_start_dmc(code)
        code.extend((
            0xAD, 0x07, 0x20,              # colliding read -> $00
            0x85, 0x00,
            0xEA, 0xEA,                    # wait past 6-dot $2007 read cooldown
            0xAD, 0x07, 0x20,              # next read -> $01
            0x85, 0x01,
        ))
        _spin_here(code)
        rom = _rom(code)

        for region in REGIONS:
            # Three Dendy frames and more: a poll that reads on the flag's own dot loses a frame.
            vals = self._run(rom, region, 150_000, ("0000", "0001"))
            expected = (0x11, 0x22) if region == "pal" else (0x33, 0x44)
            self.assertEqual(
                (vals["0000"], vals["0001"]), expected,
                f"{region} $2007 reads during DMC DMA: got ({vals['0000']:02X}, {vals['0001']:02X}), "
                f"want ({expected[0]:02X}, {expected[1]:02X})",
            )

    def test_dmc_dma_2002_ppustatus_conflict(self):
        # Enable NMI after warmup; inside NMI (while VBL flag is set and unread),
        # read $2002 during a DMC load DMA.
        # NTSC/Dendy: HaltRepeat clears VBL -> CPU reads bit 7 == 0.
        # PAL: HaltRepeat suppressed -> CPU reads bit 7 == 1 ($80).
        main = bytearray()
        _wait_vbl_poll(main)
        _wait_vbl_poll(main)
        _dmc_setup(main)
        main.extend((
            0xA9, 0x80, 0x8D, 0x00, 0x20,  # enable NMI ($2000 = $80)
        ))
        _spin_here(main)

        nmi = bytearray()
        nmi.extend((
            0xA9, 0x00, 0x8D, 0x00, 0x20,  # disable further NMIs
        ))
        _sync_get_and_start_dmc(nmi)
        nmi.extend((
            0xAD, 0x02, 0x20,              # colliding read of $2002
            0x85, 0x00,                    # save PPUSTATUS in $00
            0xA9, 0x01, 0x85, 0x01,        # mark NMI ran ($01 = 1)
        ))
        _spin_here(nmi, base=0x9000)
        rom = _rom(main, nmi_code=nmi)

        for region in REGIONS:
            vals = self._run(rom, region, 150_000, ("0000", "0001"))
            self.assertEqual(vals["0001"], 1, f"{region} NMI handler did not run")
            expected = 0x80 if region == "pal" else 0x00
            self.assertEqual(
                vals["0000"] & 0x80, expected,
                f"{region} $2002 bit 7 during DMC DMA: got {vals['0000']:02X}, want bit7={expected:02X}",
            )

    def test_dmc_dma_4015_apu_status_conflict(self):
        # Let the 4-step APU frame IRQ flag rise (cycle 29,829 NTSC/Dendy, 33,253 PAL)
        # with CPU IRQs masked (SEI), then read $4015 during a DMC load DMA.
        # NTSC/Dendy: HaltRepeat clears bit 6 -> CPU reads bit 6 == 0.
        # PAL: HaltRepeat suppressed -> CPU reads bit 6 == 1 ($40).
        code = bytearray()
        code.extend((
            0x78,                          # SEI
            0xA9, 0x00, 0x8D, 0x17, 0x40,  # 4-step mode, frame IRQ enabled
        ))
        _dmc_setup(code)
        # Wait ~36,000 cycles (36 * (5*199 + 6) + 1 = 36,037 cycles).
        _delay_nested(code, 36, 199)
        _sync_get_and_start_dmc(code)
        code.extend((
            0xAD, 0x15, 0x40,              # colliding read of $4015
            0x85, 0x00,                    # save APU status in $00
        ))
        _spin_here(code)
        rom = _rom(code)

        for region in REGIONS:
            vals = self._run(rom, region, 50_000, ("0000",))
            expected = 0x40 if region == "pal" else 0x00
            self.assertEqual(
                vals["0000"] & 0x40, expected,
                f"{region} $4015 bit 6 during DMC DMA: got {vals['0000']:02X}, want bit6={expected:02X}",
            )

    def test_4000_page_oam_dma_preserves_halted_opcode_open_bus(self):
        # Experimental 2A07 fact from https://www.nesdev.org/wiki/DMA#Register_conflicts:
        # OAM DMA from page $4000 still sees the opcode of the instruction
        # following `STA $4014` ($EA = NOP) on the external open bus on all regions.
        code = bytearray()
        _wait_vbl_poll(code)
        _wait_vbl_poll(code)
        code.extend((
            0xA9, 0x00, 0x8D, 0x03, 0x20,  # OAMADDR = 0
            0xA9, 0x40, 0x8D, 0x14, 0x40,  # OAM DMA from page $4000
            0xEA,                          # NOP ($EA) - halted opcode on bus
            0xA9, 0x00, 0x8D, 0x03, 0x20,  # OAMADDR = 0
            0xAD, 0x04, 0x20,              # read OAM[0]
            0x85, 0x00,
        ))
        _spin_here(code)
        rom = _rom(code)

        for region in REGIONS:
            # Three Dendy frames and more: a poll that reads on the flag's own dot loses a frame.
            vals = self._run(rom, region, 150_000, ("0000",))
            self.assertEqual(
                vals["0000"], 0xEA,
                f"{region} OAM DMA from $4000 page should latch $EA open bus, got {vals['0000']:02X}",
            )


if __name__ == "__main__":
    unittest.main()
