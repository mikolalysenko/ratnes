"""APU frame counter and length counter timing probes (probes 7, 8, 13, 15).

All probes execute a fixed reset preamble and ensure exact cycle-counted
distances between `$4017` writes and `$4015` reads. Because power-on APU
parity can differ between emulators, probes 7, 8, and 15 test BOTH parities
(labelled A = initial parity, B = opposite parity via an odd-cycle shift).
"""

from .asm6502 import Asm
from .common import (
    APUSTATUS,
    JOY2,
    OUT_BASE,
    emit_done,
    emit_reset_preamble,
)


def _emit_pad_to_parity(a, odd_flip):
    """Emits 0 cycles (even) or 3 cycles (odd flip) using JMP next (clobbers nothing)."""
    if odd_flip:
        a.delay_small(3)


def build_p07_frame_irq_inhibit():
    """Probe 7: $4015 bit 6 around step 4 of 4-step mode with inhibit set vs clear.

    First finding of issue #22 (https://www.nesdev.org/wiki/APU_Frame_Counter).

    Output:
      $0300..$030B (12 bytes): $4017=$40, parity A, $4015 & $40 at t0 + 29828 + i (i=0..11)
      $0310..$031B (12 bytes): $4017=$40, parity B, $4015 & $40 at t0 + 29828 + i (i=0..11)
      $0320..$032B (12 bytes): $4017=$00, parity A, $4015 & $40 at t0 + 29828 + i (i=0..11)
      $0330: 1 if CPU IRQ fired during $4017=$40 step-4 window (parity A), else 0
      $0331: 1 if CPU IRQ fired during $4017=$40 step-4 window (parity B), else 0
      $0332: 1 if CPU IRQ fired during $4017=$00 step-4 window (parity A), else 0
    """
    a = Asm(0xC000)
    a.label("irq")
    a.pha()
    a.lda_imm(0x01)
    a.sta_zp(0x00)
    a.lda_abs(APUSTATUS)  # acknowledge frame IRQ
    a.pla()
    a.rti()

    a.label("reset")
    emit_reset_preamble(a, skip_warmup=False)
    # Wait past any initial reset jitter with fixed even cycles.
    a.delay_y(100, "p07_boot")

    def sweep(val, out_off, flip_parity, tag):
        for i in range(12):
            # Make each trial start on the same parity (every trial body is an even
            # number of cycles total!).
            start_pc = len(a.buf)
            a.sei()
            a.lda_imm(0x40)
            a.sta_abs(JOY2)     # clear any lingering IRQ flag
            a.lda_abs(APUSTATUS)
            _emit_pad_to_parity(a, flip_parity)
            a.lda_imm(val)
            a.sta_abs(JOY2)     # t0 = write cycle (last cycle of STA $4017)
            # We want LDA $4015 read cycle t1 = t0 + 29828 + i.
            # t1 - t0 = delay + 4 (for LDA $4015) => delay = 29824 + i.
            a.delay_xy(29824 + i, f"{tag}_{i}")
            a.lda_abs(APUSTATUS)
            a.and_imm(0x40)
            a.sta_abs(OUT_BASE + out_off + i)
            # Keep exact parity between iterations!
            if flip_parity:
                a.delay_small(3)
            # Force parity to stay fixed even as i increments by 1:
            if i % 2 == 1:
                a.delay_small(3)
            # Note: `delay_xy` used 29824+i (which varies parity with i),
            # so adding 3 when i is odd makes EVERY iteration total even!
            # Wait: let's double check! `STA $4017` -> `delay(29824+i)` -> `LDA` (4)
            # -> `AND` (2) -> `STA` (4) -> (3 if flip) -> (3 if i odd).
            # Non-varying parts sum to even; varying part is `i + (3 if i%2 else 0)` which is ALWAYS even!

    # Wait: the `flip_parity` pad BEFORE `STA $4017` adds 3, and AFTER adds 3 (total 6 = even).
    # So parity A always writes `$4017` on the same parity, and parity B always writes on the opposite parity!
    sweep(0x40, 0x00, False, "p07a")
    sweep(0x40, 0x10, True, "p07b")
    sweep(0x00, 0x20, False, "p07c")

    # Test actual CPU IRQ firing with CLI during the step-4 window.
    def test_irq(val, out_addr, flip_parity, tag):
        a.sei()
        a.lda_imm(0x00)
        a.sta_zp(0x00)
        a.lda_imm(0x40)
        a.sta_abs(JOY2)
        a.lda_abs(APUSTATUS)
        _emit_pad_to_parity(a, flip_parity)
        a.lda_imm(val)
        a.sta_abs(JOY2)
        a.delay_xy(29820, f"{tag}_w")
        a.cli()
        a.delay_y(40, f"{tag}_cli")
        a.sei()
        a.lda_zp(0x00)
        a.sta_abs(out_addr)
        if flip_parity:
            a.delay_small(3)

    test_irq(0x40, OUT_BASE + 0x30, False, "p07i0")
    test_irq(0x40, OUT_BASE + 0x31, True, "p07i1")
    test_irq(0x00, OUT_BASE + 0x32, False, "p07i2")

    emit_done(a)
    return a.build_nrom(reset_label="reset", irq_label="irq")


def build_p08_4017_parity():
    """Probe 8: $4017 write delay on even vs odd CPU cycle (3 vs 4 cycles).

    Measures both:
      (a) Immediate length-counter clock in 5-step mode ($4017=$80) via $4015 read
          at t0 + 4, 6, 7, 8 cycles (with length counter pre-decremented to 1).
      (b) First half-frame clock of 4-step mode ($4017=$40, at cycle 14913) via
          $4015 read at t0 + 14914..14921 (1-cycle resolution, distinguishing
          delay 3 from delay 4 unambiguously!).

    Output:
      $0300..$0303: 5-step immediate, parity A: $4015 & 1 at t0 + (4, 6, 7, 8)
      $0304..$0307: 5-step immediate, parity B: $4015 & 1 at t0 + (4, 6, 7, 8)
      $0310..$0317: 4-step half-frame, parity A: $4015 & 1 at t0 + 14914..14921
      $0320..$0327: 4-step half-frame, parity B: $4015 & 1 at t0 + 14914..14921
    """
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a, skip_warmup=False)
    a.delay_y(100, "p08_boot")

    def prep_len_1(uid):
        """Sets pulse 1 length counter to 1 with halt=0. Always even total cycles."""
        a.lda_imm(0x01)      # 2
        a.sta_abs(APUSTATUS) # 4
        a.lda_imm(0x10)      # 2  halt=0
        a.sta_abs(0x4000)    # 4
        a.lda_imm(0x18)      # 2  index 3 -> length 2
        a.sta_abs(0x4003)    # 4
        a.delay_small(2)     # 2  flush reload
        # Clock once via $4017=$80 (2 -> 1).
        a.lda_imm(0x80)      # 2
        a.sta_abs(JOY2)      # 4
        a.delay_small(8)     # 8  (well past both 3- and 4-cycle delay)
        # Sum: 2+4+2+4+2+4+2+2+4+8 = 34 (even!)

    # Part A: immediate 5-step clock read at t0 + 4, 6, 7, 8
    for p_idx, flip in enumerate((False, True)):
        for o_idx, extra_dly in enumerate((0, 2, 3, 4)):
            prep_len_1(f"p8a_{p_idx}_{o_idx}")
            _emit_pad_to_parity(a, flip)
            a.lda_imm(0x80)      # 2
            a.sta_abs(JOY2)      # 4  (t0)
            a.delay_small(extra_dly)
            a.lda_abs(APUSTATUS) # 4  (t1 = t0 + 4 + extra_dly)
            a.and_imm(0x01)      # 2
            a.sta_abs(OUT_BASE + p_idx * 4 + o_idx)  # 4
            if flip:
                a.delay_small(3)
            if extra_dly % 2 == 1:
                a.delay_small(3)

    # Part B: 4-step mode half-frame clock (cycle 14913) at t0 + 14914..14921
    for p_idx, flip in enumerate((False, True)):
        out_off = 0x10 + p_idx * 0x10
        for i in range(8):
            prep_len_1(f"p8b_{p_idx}_{i}")
            _emit_pad_to_parity(a, flip)
            a.lda_imm(0x40)      # 2  4-step, inhibit=1
            a.sta_abs(JOY2)      # 4  (t0)
            # t1 = t0 + delay + 4. Target t1 - t0 = 14914 + i => delay = 14910 + i.
            a.delay_xy(14910 + i, f"p8b_{p_idx}_{i}")
            a.lda_abs(APUSTATUS) # 4
            a.and_imm(0x01)      # 2
            a.sta_abs(OUT_BASE + out_off + i)  # 4
            if flip:
                a.delay_small(3)
            if i % 2 == 1:
                a.delay_small(3)

    emit_done(a)
    return a.build_nrom(reset_label="reset")


def build_p13_len_halt_reload():
    """Probe 13: Length counter halt/reload races with a half-frame clock.

    Covers the UNPINNED comments at crates/apu/src/length.rt:24 and :86.
    https://www.nesdev.org/wiki/APU_Length_Counter

    For each test, aligns a $4017=$80 write on fixed parity, then writes
    $4003 (reload) or $4000 (halt) at offset d = -2..+3 relative to the
    clock cycle (using parity A; if parity A has delay 3, then d=0 is
    t0+3, and if parity A has delay 4, the peak shifts by +1!).
    To keep timing exact across all offsets, we sweep the clock trigger
    around the *fixed* $4003/$4000 write using the 14913 half-frame clock!

    Output:
      $0300..$0307 (8 bytes): reload 2 when counter==0 (r0 | r1<<1 | r2<<2 after 0,1,2 more clocks)
      $0310..$0317 (8 bytes): reload 254 when counter==1 (0=decremented/ignored, 1=reloaded)
      $0320..$0327 (8 bytes): halt=1 when counter==1, halt=0 (0=decremented, 1=halted)
      $0330..$0337 (8 bytes): halt=0 when counter==1, halt=1 (0=decremented, 1=stayed halted)
    """
    a = Asm(0xC000)
    a.label("reset")
    emit_reset_preamble(a, skip_warmup=False)
    a.delay_y(100, "p13_boot")

    def start_4step(uid):
        a.lda_imm(0x01)      # 2
        a.sta_abs(APUSTATUS) # 4
        a.lda_imm(0x40)      # 2  4-step, inhibit=1 (first half-frame at cycle 14913)
        a.sta_abs(JOY2)      # 4  (t0)

    def read_clocks(out_addr, uid):
        """Stores r0 | (r1<<1) | (r2<<2) from $4015 & 1 immediately and after 1, 2 clocks."""
        a.lda_abs(APUSTATUS)
        a.and_imm(0x01)
        a.sta_zp(0x00)
        a.lda_imm(0x80)
        a.sta_abs(JOY2)
        a.delay_small(10)
        a.lda_abs(APUSTATUS)
        a.and_imm(0x01)
        a.asl_a()
        a.ora_zp(0x00)
        a.sta_zp(0x00)
        a.lda_imm(0x80)
        a.sta_abs(JOY2)
        a.delay_small(10)
        a.lda_abs(APUSTATUS)
        a.and_imm(0x01)
        a.asl_a()
        a.asl_a()
        a.ora_zp(0x00)
        a.sta_abs(out_addr)

    # Case A: counter==0, write $4003=$18 (length 2) at t0 + 14913 + i (i = 0..7)
    # (Covers delay 3 -> clk at 14916, and delay 4 -> clk at 14917!)
    for i in range(8):
        a.lda_imm(0x00)      # 2
        a.sta_abs(APUSTATUS) # 4  clear length counter to 0
        a.lda_imm(0x10)      # 2  halt=0
        a.sta_abs(0x4000)    # 4
        start_4step(f"p13a_{i}")
        # Write cycle of STA $4003 is t0 + delay + 2 + 4. Target = t0 + 14913 + i => delay = 14907 + i.
        a.delay_xy(14907 + i, f"p13a_{i}")
        a.lda_imm(0x18)      # 2
        a.sta_abs(0x4003)    # 4
        a.delay_small(10)    # let both clock and reload settle
        read_clocks(OUT_BASE + 0x00 + i, f"p13ar_{i}")
        if i % 2 == 1:
            a.delay_small(3)

    # Helper to load length=1, halt=initial_halt before starting 4-step (at t0).
    # First 4-step half-frame is at t0 + 14913 + delay(3 or 4).
    # Note: we must keep halt=1 during the wait if we want counter to stay 1 until the test!
    for case_idx, (out_off, init_halt, race_reg, race_val) in enumerate([
        (0x10, 0x10, 0x4003, 0x08),  # Case B: counter=1, halt=0, race reload 254
        (0x20, 0x10, 0x4000, 0x30),  # Case C: counter=1, halt=0, race halt=1
        (0x30, 0x30, 0x4000, 0x10),  # Case D: counter=1, halt=1, race halt=0
    ]):
        for i in range(8):
            a.lda_imm(0x01)      # 2
            a.sta_abs(APUSTATUS) # 4
            a.lda_imm(0x10)      # 2  halt=0 for setup decrement
            a.sta_abs(0x4000)    # 4
            a.lda_imm(0x18)      # 2  length 2
            a.sta_abs(0x4003)    # 4
            a.delay_small(2)     # flush
            a.lda_imm(0x80)      # 2  clock 2 -> 1
            a.sta_abs(JOY2)      # 4
            a.delay_small(10)
            if init_halt != 0x10:
                a.lda_imm(init_halt)
                a.sta_abs(0x4000)
                a.delay_small(2)
            a.lda_imm(0x40)      # 2  4-step, inhibit=1
            a.sta_abs(JOY2)      # 4  (t0)
            # Write cycle of race STA is t0 + delay + 2 + 4 = t0 + delay + 6.
            # Target = t0 + 14913 + i => delay = 14907 + i.
            a.delay_xy(14907 + i, f"p13_{case_idx}_{i}")
            a.lda_imm(race_val)  # 2
            a.sta_abs(race_reg)  # 4
            a.delay_small(10)
            a.lda_abs(APUSTATUS)
            a.and_imm(0x01)
            a.sta_abs(OUT_BASE + out_off + i)
            # Force even parity across iterations (sum of variable terms: i + 3*(i&1)).
            if i % 2 == 1:
                a.delay_small(3)

    emit_done(a)
    return a.build_nrom(reset_label="reset")


def build_p15_irq_clear_parity():
    """Probe 15: Deferred $4015 IRQ flag clear on PUT vs GET cycles (issue #22).

    After triggering frame IRQ ($4017=$00, wait 29840 cycles past step 4),
    reads $4015 once to schedule the clear, then checks the IRQ line via CLI
    after 0, 2, 4, 6 cycles (Wait: `CLI; NOP; SEI` tests whether IRQ fires
    immediately vs 1 cycle later!). Also reads $4015 a second time right away.

    Output:
      $0300..$0303 (4 bytes): parity A, 1st read ($4015 & $40), then 2nd read at +4, +6, +7
      $0304..$0307 (4 bytes): parity B, 1st read ($4015 & $40), then 2nd read at +4, +6, +7
      $0310..$0313 (4 bytes): parity A, IRQ fired (0/1) when CLI runs at +2, +4, +5, +6 after $4015 read
      $0314..$0317 (4 bytes): parity B, IRQ fired (0/1) when CLI runs at +2, +4, +5, +6 after $4015 read
    """
    a = Asm(0xC000)
    a.label("irq")
    a.pha()
    a.lda_imm(0x01)
    a.sta_zp(0x00)
    a.lda_abs(APUSTATUS)
    a.pla()
    a.rti()

    a.label("reset")
    emit_reset_preamble(a, skip_warmup=False)
    a.delay_y(100, "p15_boot")

    def trigger_irq(flip, tag):
        a.sei()
        a.lda_imm(0x40)
        a.sta_abs(JOY2)
        a.lda_abs(APUSTATUS)
        _emit_pad_to_parity(a, flip)
        a.lda_imm(0x00)
        a.sta_abs(JOY2)
        a.delay_xy(29840, f"{tag}_w")

    for p_idx, flip in enumerate((False, True)):
        trigger_irq(flip, f"p15r0_{p_idx}")
        a.lda_abs(APUSTATUS)  # 1st read (clears IRQ)
        a.and_imm(0x40)
        a.sta_abs(OUT_BASE + p_idx * 4 + 0)
        for i, dly in enumerate((0, 2, 3)):
            trigger_irq(flip, f"p15r2_{p_idx}_{i}")
            a.lda_abs(APUSTATUS)  # t0 = 1st read cycle
            a.delay_small(dly)
            a.lda_abs(APUSTATUS)  # t1 = t0 + 4 + dly
            a.and_imm(0x40)
            a.sta_abs(OUT_BASE + p_idx * 4 + 1 + i)
            if flip:
                a.delay_small(3)
            if dly % 2 == 1:
                a.delay_small(3)

    # Check deferred clear using CLI latency:
    # `CLI` defers IRQ polling until the end of the NEXT instruction (`LDA $4015`)!
    # On PUT cycle: $4015 read schedules clear which fires at end of PUT (before poll?) -> 0 or 1.
    # On GET cycle: clear is deferred until the FOLLOWING PUT->GET -> IRQ still asserted!
    for p_idx, flip in enumerate((False, True)):
        for i in range(4):
            trigger_irq(flip, f"p15i_{p_idx}_{i}")
            a.lda_imm(0x00)
            a.sta_zp(0x00)
            a.delay_small(i * 2)  # test 0, 2, 4, 6 cycles after trigger (all same parity!)
            a.cli()
            a.lda_abs(APUSTATUS)  # read happens on cycle 4; poll at end of this instr
            a.sei()
            a.lda_zp(0x00)
            a.sta_abs(OUT_BASE + 0x10 + p_idx * 4 + i)
            if flip:
                a.delay_small(3)

    emit_done(a)
    return a.build_nrom(reset_label="reset", irq_label="irq")
