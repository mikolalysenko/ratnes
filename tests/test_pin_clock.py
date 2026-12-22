"""Synthetic tests pinning NTSC console clock offsets and the SMB boot $2002 race.

Hardware references:
- https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing
- https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames
- https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS
- https://www.nesdev.org/wiki/CPU_interrupts

At power-on alignment 0 on NTSC (cpu_div=12, ppu_div=4, PPU dots at master
clocks {4, 8, 12}), hardware test ROMs (`ppu_vbl_nmi/02,03,05,06,07,08,10`,
`vbl_nmi_timing/5,6,7`, `cpu_interrupts_v2/2`, AccuracyCoin `NMI at VBlank end`)
pin:
- `read_at` to [4, 7] (between dot 1 and dot 2);
- `write_at` to [4, 7] (between dot 1 and dot 2);
- `lines_at` to [8, 11] (between dot 2 and dot 3).

These synthetic NROM ROMs pin all six boundaries directly in `tests/` (closing
the Round 2 gap in docs/pinning.md where `clock.rt` mutations survived every
synthetic test) and reproduce the exact `$2002` `(241, 1)` VBL-suppression boot
loop delay observed on Super Mario Bros. (a `LDA $2002; BPL` vblank-wait loop).
"""
import os
import tempfile
import unittest

from harness import ines, ratnes


def _emit_exact_delay(code, cycles):
    """Appends 6502 instructions executing exactly `cycles` CPU cycles
    (for cycles >= 20), guarding every BNE against page crossings.
    Clobbers A, X, Y."""
    assert cycles >= 20, f"delay too small: {cycles}"
    rem = cycles
    while rem >= 1050:
        # Ensure the 10-byte nested loop stays inside a single 256-byte page.
        while ((0xC000 + len(code)) & 0xFF) > 0xF4:
            code.append(0xEA)  # NOP (2 cycles)
            rem -= 2
        n = min(250, (rem - 30) // 1001)
        assert 1 <= n <= 250
        loop_start = 0xC000 + len(code)
        code.extend((
            0xA0, n,      # LDY #n         (2)
            0xA2, 199,    # outer: LDX #199 (2)
            0xCA,         # inner: DEX     (2)
            0xD0, 0xFD,   # BNE inner      (3 taken, 2 last -> 199*5 - 1 = 994)
            0x88,         # DEY            (2)
            0xD0, 0xF8,   # BNE outer      (3 taken, 2 last -> per iter 2+994+2+3=1001)
        ))
        assert (loop_start & 0xFF00) == ((0xC000 + len(code)) & 0xFF00)
        rem -= 1001 * n + 1
    if rem >= 30:
        while ((0xC000 + len(code)) & 0xFF) > 0xF8:
            code.append(0xEA)  # NOP (2 cycles)
            rem -= 2
        k = (rem - 6) // 5
        assert 1 <= k <= 255
        loop_start = 0xC000 + len(code)
        code.extend((
            0xA2, k,      # LDX #k         (2)
            0xCA,         # loop: DEX      (2)
            0xD0, 0xFD,   # BNE loop       (5*k - 1)
        ))
        assert (loop_start & 0xFF00) == ((0xC000 + len(code)) & 0xFF00)
        rem -= 5 * k + 1
    assert 2 <= rem <= 29, f"unexpected tail {rem}"
    while rem >= 5:
        code.extend((0x24, 0x00))  # BIT $00 (3)
        rem -= 3
    if rem == 3:
        code.extend((0x24, 0x00))  # BIT $00 (3)
        rem -= 3
    elif rem == 4:
        code.extend((0xEA, 0xEA))  # 2x NOP (4)
        rem -= 4
    elif rem == 2:
        code.append(0xEA)          # NOP (2)
        rem -= 2
    assert rem == 0, f"leftover {rem}"


def _build_rom(reset_code, nmi_code=b"\x40"):
    prg = bytearray(b"\xEA" * 16384)
    assert len(reset_code) <= 0x0F00
    prg[0x0000:len(reset_code)] = reset_code
    prg[0x1000:0x1000 + len(nmi_code)] = nmi_code
    # NMI -> $D000, RESET -> $C000, IRQ -> $D000
    prg[0x3FFA:0x4000] = bytes([0x00, 0xD0, 0x00, 0xC0, 0x00, 0xD0])
    return ines(prg, mapper=0)


def _parse_peeks(stdout_bytes):
    out = {}
    for line in stdout_bytes.decode("utf-8", errors="replace").splitlines():
        if line.startswith("peek "):
            k, v = line[5:].split("=", 1)
            out[k] = int(v, 16)
    return out


# The linear ticks below count the dots that the PPU runs from the CPU's first cycle. The picture is on
# dot 6 of line 0 by then (`clock::RELEASE_LEAD`, https://www.nesdev.org/wiki/PPU_power_up_state), so dot
# (line, dot) of frame 0 is tick line*341 + dot + 1 - 6.
class NtscClockPinTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def _run_peeks(self, rom_bytes, cycles, addrs):
        path = os.path.join(self.dir.name, "test.nes")
        with open(path, "wb") as f:
            f.write(rom_bytes)
        done = ratnes(
            "run", path,
            "--region", "ntsc",
            "--cycles", cycles,
            "--peek", ",".join(addrs),
        )
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        return _parse_peeks(done.stdout)

    def test_ntsc_read_at_dot_interval_4_to_7(self):
        # https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing
        # https://www.nesdev.org/wiki/PPU_registers#PPUSTATUS
        #
        # 1) Lower bound (`read_at >= 4`, kills `read_at <= 3`):
        #    Frame 0 VBL set dot (241, 1) is linear tick 82,177 = 3*27,392 + 1.
        #    On CPU cycle 27,393 (reset takes 7 cycles, LDA $2002 reads on its
        #    4th cycle, so delay = 27,393 - 7 - 4 = 27,382 cycles):
        #    - For read_at in [4, 7]: 82,177 ticks have elapsed -> dot (241, 2),
        #      so $2002 returns bit 7 = 1.
        #    - For read_at <= 3: 82,176 ticks have elapsed -> dot (241, 1),
        #      suppressing VBL and returning bit 7 = 0.
        code_lo = bytearray()
        _emit_exact_delay(code_lo, 27393 - 7 - 4)
        code_lo.extend((
            0xAD, 0x02, 0x20,  # LDA $2002 (read on cycle 27,393)
            0x85, 0x10,        # STA $10
            0x4C, 0x00, 0xC0,  # spin (re-enter; we stop before looping)
        ))
        peeks_lo = self._run_peeks(_build_rom(code_lo), 27420, ("0010",))
        self.assertEqual(
            peeks_lo["0010"] & 0x80, 0x80,
            f"expected VBL=1 at cycle 27,393 (dot 241,2), got $2002=${peeks_lo['0010']:02X}",
        )

        # 2) Upper bound (`read_at <= 7`, kills `read_at >= 8`):
        #    Frame 2 VBL set dot (241, 1) with rendering off is linear tick
        #    2*89,342 + 82,177 = 260,861 = 3*86,953 + 2 (2nd dot of cycle
        #    86,954, at master clock 8). Reading $2002 on cycle 86,954:
        #    - For read_at in [4, 7]: 260,860 ticks elapsed -> ppu.dot=1
        #      (suppresses VBL and returns bit 7 = 0).
        #    - For read_at >= 8: 260,861 ticks elapsed -> ppu.dot=2
        #      (VBL already set -> returns bit 7 = 1).
        code_hi = bytearray()
        _emit_exact_delay(code_hi, 60000)
        code_hi.extend((0xAD, 0x02, 0x20))  # LDA $2002 (4 -> clear frame 1 VBL)
        used = 7 + 60000 + 4
        _emit_exact_delay(code_hi, 86954 - used - 4)
        code_hi.extend((
            0xAD, 0x02, 0x20,  # LDA $2002 (read on cycle 86,954)
            0x85, 0x10,        # STA $10
        ))
        spin_pc = 0xC000 + len(code_hi)
        code_hi.extend((0x4C, spin_pc & 0xFF, (spin_pc >> 8) & 0xFF))
        peeks_hi = self._run_peeks(_build_rom(code_hi), 86980, ("0010",))
        self.assertEqual(
            peeks_hi["0010"] & 0x80, 0x00,
            f"expected VBL=0 (suppressed) at cycle 86,954 (dot 241,1), got $2002=${peeks_hi['0010']:02X}",
        )

    def test_ntsc_write_at_dot_interval_4_to_7(self):
        # https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames
        #
        # `odd_skip_latched` samples live PPUMASK bits 3-4 on dot (261, 338) of
        # an odd frame. Measuring total dots to the following frame's VBL via a
        # $2002 read exposes whether the 1-dot odd-frame skip occurred.
        #
        # 1) Upper bound (`write_at <= 7`, kills `write_at >= 8`):
        #    On odd frame 1 (frame 0 rendering off = 89,342 dots), dot (261, 338)
        #    is linear tick 89,342 + 261*341 + 338 + 1 - 6 = 178,676 = 3*59,558 + 2.
        #    Writing $2001 = $08 on cycle 59,559 (4th cycle of STA $2001):
        #    - For write_at in [4, 7]: 178,675 ticks elapsed -> BEFORE (261, 338),
        #      so odd_skip_latched = true -> frame 1 skips 1 dot (89,341 dots).
        #      Then frame 2 VBL set (241, 1) is tick 89,342 + 89,341 + 82,177
        #      = 260,860 = 3*86,953 + 1 -> read on cycle 86,954 sees (241, 2) (VBL=1).
        #    - For write_at >= 8: 178,676 ticks elapsed -> AFTER (261, 338),
        #      so NO skip (89,342 dots). Frame 2 VBL set is tick 260,861, so
        #      cycle 86,954 reads (241, 1) (VBL=0).
        code_hi = bytearray()
        _emit_exact_delay(code_hi, 59559 - 7 - 2 - 4)
        code_hi.extend((
            0xA9, 0x08,        # LDA #$08  (2)
            0x8D, 0x01, 0x20,  # STA $2001 (4 -> write on cycle 59,559)
        ))
        _emit_exact_delay(code_hi, 86954 - 59559 - 4)
        code_hi.extend((
            0xAD, 0x02, 0x20,  # LDA $2002 (read on cycle 86,954)
            0x85, 0x10,        # STA $10
        ))
        spin = 0xC000 + len(code_hi)
        code_hi.extend((0x4C, spin & 0xFF, (spin >> 8) & 0xFF))
        peeks_hi = self._run_peeks(_build_rom(code_hi), 86980, ("0010",))
        self.assertEqual(
            peeks_hi["0010"] & 0x80, 0x80,
            "expected odd-frame skip when STA $2001 runs on cycle 59,559 (write_at <= 7)",
        )

        # 2) Lower bound (`write_at >= 4`, kills `write_at <= 3`):
        #    On odd frame 5 (frames 0..4 rendering off = 5*89,342 = 446,710 dots),
        #    dot (261, 338) is linear tick 446,710 + 89,340 - 6 = 536,044 = 3*178,681 + 1.
        #    Writing $2001 = $08 on cycle 178,682:
        #    - For write_at in [4, 7]: 536,044 ticks elapsed -> AFTER (261, 338),
        #      so NO skip -> frame 6 VBL set (241, 1) is tick 6*89,342 + 82,177
        #      = 618,229 = 3*206,076 + 1 -> reading $2002 on cycle 206,076
        #      (tick 618,226 -> (240, 339))? Better: read on cycle 206,077
        #      (tick 618,229 -> (241, 2) if NO skip, (241, 3) if skip).
        #      To distinguish skip vs no-skip cleanly via VBL bit 7 alone:
        #      with skip, frame 6 VBL set is tick 618,228 (3*206,076 + 0);
        #      on cycle 206,076 (`read_at` after tick 618,226? No: 3*206,075+1 = 618,226).
        #      Instead, wait 1 more frame (frame 6 rendering off -> skip shifts
        #      by 1 dot): frame 7 VBL set is:
        #        no skip: 7*89,342 + 82,177 = 707,571 = 3*235,857 + 0
        #        skip:    707,570 = 3*235,856 + 2
        #      And frame 8 VBL set is:
        #        no skip: 8*89,342 + 82,177 = 796,913 = 3*265,637 + 2
        #        skip:    796,912 = 3*265,637 + 1 -> cycle 265,638 reads
        #        tick 3*265,637 + 1 = 796,912!
        #      CHECK: on cycle 265,638:
        #      - NO skip (VBL set at 796,913): tick 796,912 is (241, 1) -> VBL=0!
        #      - SKIP    (VBL set at 796,912): tick 796,912 is (241, 2) -> VBL=1!
        code_lo = bytearray()
        _emit_exact_delay(code_lo, 178682 - 7 - 2 - 4)
        code_lo.extend((
            0xA9, 0x08,        # LDA #$08  (2)
            0x8D, 0x01, 0x20,  # STA $2001 (4 -> write on cycle 178,682)
            0xA9, 0x00,        # LDA #$00  (2)
            0x8D, 0x01, 0x20,  # STA $2001 (4 -> disable rendering before frame 7)
        ))
        _emit_exact_delay(code_lo, 265638 - (178682 + 6) - 4)
        code_lo.extend((
            0xAD, 0x02, 0x20,  # LDA $2002 (read on cycle 265,638)
            0x85, 0x10,        # STA $10
        ))
        spin2 = 0xC000 + len(code_lo)
        code_lo.extend((0x4C, spin2 & 0xFF, (spin2 >> 8) & 0xFF))
        peeks_lo = self._run_peeks(_build_rom(code_lo), 265660, ("0010",))
        self.assertEqual(
            peeks_lo["0010"] & 0x80, 0x00,
            "expected NO odd-frame skip when STA $2001 runs on cycle 178,682 (write_at >= 4)",
        )

    def test_ntsc_lines_at_dot_interval_8_to_11(self):
        # https://www.nesdev.org/wiki/CPU_interrupts
        # https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing
        #
        # With NMI enabled ($2000 = $80) and rendering off, each `INX` takes 2
        # CPU cycles: cycle 1 (Fetch) latches `/NMI` via `sample_lines` at
        # `lines_at`, and cycle 2 (Exec) polls `nmi_pending` before the next
        # opcode fetch. Recording `X` in the NMI handler reveals whether the
        # CPU observed `/NMI` on the 1st `INX`'s fetch cycle.
        #
        # 1) Upper bound (`lines_at <= 11`, kills `lines_at >= 12`):
        #    Frame 1 VBL set (241, 1) is linear tick 171,519 = 3*57,173 + 0
        #    (3rd PPU dot of cycle 57,173, at master clock 12).
        #    Arrange `INX` #1 to fetch on cycle 57,173 and execute/poll on
        #    cycle 57,174:
        #    - For lines_at in [8, 11]: cycle 57,173 samples BEFORE master 12,
        #      so NMI is NOT yet latched -> 2nd INX runs -> NMI sees X == 2.
        #    - For lines_at >= 12: cycle 57,173 samples AFTER master 12,
        #      so NMI IS latched -> 1st INX takes NMI -> NMI sees X == 1.
        code_hi = bytearray()
        _emit_exact_delay(code_hi, 30000)
        code_hi.extend((
            0xA9, 0x80,        # LDA #$80  (2)
            0x8D, 0x00, 0x20,  # STA $2000 (4)
        ))
        used = 7 + 30000 + 6
        # Leave 2 cycles for `LDX #$00` + 1 cycle so `INX` #1 fetches on 57,173.
        _emit_exact_delay(code_hi, 57173 - used - 3)
        code_hi.extend((
            0xA2, 0x00,        # LDX #$00  (2 -> ends 57,172)
            0xE8,              # INX       (2 -> fetch 57,173, exec 57,174; X=1)
            0xE8,              # INX       (2 -> fetch 57,175, exec 57,176; X=2)
            0xE8,              # INX       (2 -> fetch 57,177, exec 57,178; X=3)
        ))
        spin = 0xC000 + len(code_hi)
        code_hi.extend((0x4C, spin & 0xFF, (spin >> 8) & 0xFF))
        nmi = bytes((0x86, 0x10, 0x40))  # STX $10; RTI
        peeks_hi = self._run_peeks(_build_rom(code_hi, nmi), 57220, ("0010",))
        self.assertEqual(
            peeks_hi["0010"], 2,
            f"expected NMI after 2nd INX (lines_at <= 11), got X={peeks_hi['0010']}",
        )

        # 2) Lower bound (`lines_at >= 8`, kills `lines_at <= 7`):
        #    Frame 2 VBL set (241, 1) with rendering off is linear tick
        #    2*89,342 + 82,177 = 260,861 = 3*86,953 + 2 (2nd PPU dot of cycle
        #    86,954, at master clock 8).
        #    Arrange `INX` #1 to fetch on cycle 86,954 and execute/poll on
        #    cycle 86,955:
        #    - For lines_at in [8, 11]: cycle 86,954 samples AFTER master 8 ->
        #      NMI fires right after 1st INX -> NMI sees X == 1.
        #    - For lines_at <= 7: cycle 86,954 samples BEFORE master 8 ->
        #      2nd INX runs first -> NMI sees X == 2.
        code_lo = bytearray()
        _emit_exact_delay(code_lo, 60000)
        code_lo.extend((
            0xAD, 0x02, 0x20,  # LDA $2002 (4 -> clear frame 1 VBL flag)
            0xA9, 0x80,        # LDA #$80  (2)
            0x8D, 0x00, 0x20,  # STA $2000 (4 -> enable NMI for frame 2)
        ))
        used2 = 7 + 60000 + 10
        _emit_exact_delay(code_lo, 86954 - used2 - 3)
        code_lo.extend((
            0xA2, 0x00,        # LDX #$00  (2 -> ends 86,953)
            0xE8,              # INX       (2 -> fetch 86,954, exec 86,955; X=1)
            0xE8,              # INX       (2 -> fetch 86,956, exec 86,957; X=2)
            0xE8,              # INX       (2 -> fetch 86,958, exec 86,959; X=3)
        ))
        spin2 = 0xC000 + len(code_lo)
        code_lo.extend((0x4C, spin2 & 0xFF, (spin2 >> 8) & 0xFF))
        peeks_lo = self._run_peeks(_build_rom(code_lo, nmi), 87000, ("0010",))
        self.assertEqual(
            peeks_lo["0010"], 1,
            f"expected NMI after 1st INX (lines_at >= 8), got X={peeks_lo['0010']}",
        )

    def test_boot_vblank_wait_241_1_suppression_adds_one_frame(self):
        # https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing
        # Reproduces a 7-cycle `LDA $2002; BPL -5` vblank-wait boot loop, as in Super Mario Bros.:
        # - When the 7-cycle loop lands its $2002 read on dot (241, 2) (cycle
        #   27,393), VBL reads 1 and the loop exits on frame 0 (~27,400 cycles).
        # - When shifted 1 cycle earlier? Note 1 CPU cycle = 3 dots, so to hit
        #   exact dot (241, 1) at alignment 0 we test frame 1 where (241, 1)
        #   falls 1 dot earlier in the 3-dot cycle? Even simpler: frame 2 VBL
        #   (241, 1) is tick 260,861 (3*86,953+2), and frame 1 VBL (241, 1) is
        #   tick 171,519 (3*57,173+0). Look at tick 82,176 (frame 0 (241, 1))
        #   vs frame 2 (241, 1) = tick 260,861:
        #   At alignment 0, a read on cycle C runs after tick 3*(C-1)+1:
        #   - Frame 0 (241, 1) = tick 82,177 -> read on cycle 27,393 is (241, 2).
        #   - Frame 1 (241, 1) = tick 171,519 -> read on cycle 57,173 is
        #     after tick 171,517 = (240, 340); cycle 57,174 is (241, 3).
        #   - Frame 2 (241, 1) = tick 260,861 -> read on cycle 86,954 is
        #     after tick 260,860 = (241, 1)!!
        #   So on frame 2, a 7-cycle `LDA $2002; BPL` loop whose read lands on
        #   cycle 86,954 hits exact dot (241, 1), suppresses VBL, and misses
        #   frame 2 entirely (staying in the loop past cycle 87,100), whereas
        #   the same loop starting 1 cycle later (read on cycle 86,955 = dot
        #   (241, 4)) exits immediately!
        def run_vwait_at(target_read_cycle):
            code = bytearray()
            _emit_exact_delay(code, 60000)
            code.extend((0xAD, 0x02, 0x20))  # LDA $2002 (4 -> clear frame 1 VBL)
            used = 7 + 60000 + 4
            # Enter loop 1 iteration before target_read_cycle (7 cycles earlier).
            _emit_exact_delay(code, target_read_cycle - 7 - used - 4)
            loop_pc = 0xC000 + len(code)
            code.extend((
                0xAD, 0x02, 0x20,  # LDA $2002 (4)
                0x10, 0xFB,        # BPL loop  (3 taken, 2 not taken)
                0xA9, 0x01,        # LDA #$01
                0x85, 0x10,        # STA $10   (marks loop exited)
            ))
            spin = 0xC000 + len(code)
            code.extend((0x4C, spin & 0xFF, (spin >> 8) & 0xFF))
            self.assertEqual(loop_pc & 0xFF00, (loop_pc + 5) & 0xFF00)
            return self._run_peeks(_build_rom(code), 87100, ("0010",))["0010"]

        self.assertEqual(run_vwait_at(86954), 0, "read at (241,1) must suppress VBL and stay in loop")
        self.assertEqual(run_vwait_at(86955), 1, "read at (241,4) must see VBL and exit loop")


if __name__ == "__main__":
    unittest.main()
