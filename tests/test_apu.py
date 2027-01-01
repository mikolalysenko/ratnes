"""Unit tests for the 2A03 APU, driven through tools/apucheck."""
import subprocess
import unittest

from harness import APUCHECK

# https://www.nesdev.org/wiki/APU_Length_Counter
LENGTH_TABLE = [
    10, 254, 20,  2, 40,  4, 80,  6, 160,  8, 60, 10, 14, 12, 26, 14,
    12,  16, 24, 18, 48, 20, 96, 22, 192, 24, 72, 26, 16, 28, 32, 30,
]

# https://www.nesdev.org/wiki/APU_Pulse
PULSE_DUTIES = [
    [0, 1, 0, 0, 0, 0, 0, 0],  # 12.5%
    [0, 1, 1, 0, 0, 0, 0, 0],  # 25.0%
    [0, 1, 1, 1, 1, 0, 0, 0],  # 50.0%
    [1, 0, 0, 1, 1, 1, 1, 1],  # 25.0% negated
]

# https://www.nesdev.org/wiki/APU_Triangle
TRIANGLE_SEQ = [
    15, 14, 13, 12, 11, 10,  9,  8,  7,  6,  5,  4,  3,  2,  1,  0,
     0,  1,  2,  3,  4,  5,  6,  7,  8,  9, 10, 11, 12, 13, 14, 15,
]


# The steps of the frame counter in CPU cycles, by whether the console is a PAL one: four steps, or the first three and the fifth.
# https://www.nesdev.org/wiki/APU_Frame_Counter and tests/test_chip_tables.py
FRAME_STEPS = {False: (7457, 14913, 22371, 29829, 37281), True: (8313, 16627, 24939, 33253, 41565)}

# Reset leaves the DMC timer 1023 cycles from its first tick (crates/apu/src/dmc.rt).
# After this many the tick is on the next GET cycle and the output unit is untouched.
TO_FIRST_DMC_TICK = "c 1022"


def run_apu(commands, pal=False):
    args = [APUCHECK]
    if pal:
        args.append("pal")
    script = "\n".join(commands) + "\n"
    done = subprocess.run(
        args, input=script.encode(), capture_output=True, timeout=30
    )
    if done.returncode != 0:
        raise AssertionError(
            f"apucheck exited {done.returncode}: {done.stderr.decode()}"
        )
    return done.stdout.decode().splitlines()


def parse_levels(line):
    return tuple(int(x) for x in line.split())


def parse_trace(lines):
    out = []
    for line in lines:
        parts = line.split()
        out.append((int(parts[0]), tuple(int(x) for x in parts[1:])))
    return out


def lfsr_step(shift, mode):
    tap = (shift >> 6) & 1 if mode else (shift >> 1) & 1
    feedback = (shift & 1) ^ tap
    return (shift >> 1) | (feedback << 14)


# The noise's first shift comes with this cycle, 2,048 APU cycles after power-on or a reset.
FIRST_NOISE_SHIFT = 4096

# A channel's bit of $4015 reaches the chip's latch with the next PUT cycle, and a load before that is lost
# (docs/pinning.md, "When a channel starts and stops"). Two cycles keep the APU's parity.
ON = "c 2"
# The pulses' and the noise's output latch shows a step one cycle after it.
SEEN = 1


def trigger_half_frame(cmds):
    """A quarter and half frame clock by $4017 = $80, on the second cycle after it at even parity;
    the counter's reset is on the third."""
    cmds.extend(["w 4017 80", "c 3"])


class ApuPowerAndStatusTests(unittest.TestCase):
    def test_power_on_state(self):
        out = run_apu(["r", "irq", "lv", "dmc"])
        self.assertEqual(out, ["00", "0", "0 0 15 0 0", "-"])

    def test_bad_arguments_fail(self):
        done = subprocess.run(
            [APUCHECK, "bogus"], input=b"", capture_output=True, timeout=10
        )
        self.assertNotEqual(done.returncode, 0)

    def test_status_enable_disable_and_disabled_load(self):
        # A load while the channel is off is lost.
        out = run_apu([
            "w 4003 08",
            "c 2",
            "w 4015 01", ON,
            "r",
            # Now load while enabled (index 1 -> length 254).
            "w 4003 08",
            "c 1",
            "r",
        ])
        self.assertEqual(out, ["00", "01"])

    def test_a_channel_goes_on_for_a_moment_when_it_is_switched_off(self):
        """It ends with the next GET cycle after the one of the write, for all four length counters; and a load of a
        channel that is off plays until then. Read off the 2A03's transistor netlist (docs/pinning.md, "When a channel
        starts and stops"). **Not checked on a console.**"""
        # A PUT write is in the latch before the GET cycle next to it.
        for wait, left in ((2, 1), (3, 2)):
            for bit, load in enumerate(("4003", "4007", "400B", "400F")):
                with self.subTest(wait=wait, load=load):
                    out = run_apu([f"w 4015 {1 << bit:02X}", ON, f"w {load} 08", f"c {wait}", "w 4015 00"] + ["c 1", "r"] * 3)
                    self.assertEqual([int(v, 16) >> bit & 1 for v in out], [1] * left + [0] * (3 - left))
        for wait, left in ((2, 1), (3, 0)):
            with self.subTest(load_while_off=wait):
                out = run_apu([f"c {wait}", "w 400B 08"] + ["c 1", "r"] * 3)
                self.assertEqual([int(v, 16) >> 2 & 1 for v in out], [1] * left + [0] * (3 - left))

    def test_reset_preserves_noise_lfsr_and_clears_channels(self):
        # Advance noise several shifts, verify $4015 clears on reset, triangle
        # resets to 15, DMC level keeps only bit 0, and noise LFSR stays put.
        cmds = [
            "w 4015 0F", ON,
            "w 4000 3F",
            "w 4002 10",
            "w 4003 18",  # pulse1 len=2, period=16
            "w 4008 81",
            "w 400A 01",
            "w 400B 18",  # triangle active
            "w 400C 3F",
            "w 400E 00",  # noise rate 0 (4 cycles)
            "w 400F 18",
            "w 4011 55",  # DMC level = 0x55 (85), bit 0 = 1
            "w 4017 80",  # load triangle linear counter in 3 cycles
            "c 12",
            "lv",
            "reset",
            "r",
            "lv",
        ]
        out = run_apu(cmds)
        before_reset = parse_levels(out[0])
        status_after = out[1]
        after_reset = parse_levels(out[2])
        self.assertNotEqual(before_reset[2], 15)
        self.assertEqual(before_reset[4], 85)
        self.assertEqual(status_after, "00")
        self.assertEqual(after_reset, (0, 0, 15, 0, 1))

        # The noise's shift register is not reset, but its timer is: the next shift
        # comes a whole timer run after the reset, and goes on from the state before.
        on = ["w 4015 08", ON, "w 400C 3F", "w 400E 00", "w 400F 18"]
        read = ["lv", "c 4"] * 40
        out_cont = run_apu(on + [f"c {FIRST_NOISE_SHIFT + 4 * 59}", "reset"] + on
                           + [f"c {FIRST_NOISE_SHIFT}"] + read)
        out_fresh = run_apu(on + [f"c {FIRST_NOISE_SHIFT + 4 * 60}"] + read)
        self.assertEqual(len(set(out_fresh)), 2)
        self.assertEqual(out_cont, out_fresh)


class LengthCounterTests(unittest.TestCase):
    def test_all_32_length_table_entries(self):
        # For each entry L, enable pulse1 with halt=0, load L, then clock
        # half-frames via $4017=$80 (its clock is on cycle 2).
        # After L clocks the counter reaches 0.
        for idx, expected in enumerate(LENGTH_TABLE):
            cmds = [
                "w 4015 01", ON,
                "w 4000 10",  # halt=0
                f"w 4003 {(idx << 3):02X}",
                "c 1",
                "r",
            ]
            # Wait to align to even parity before writing $4017 (currently odd).
            cmds.append("c 1")
            for _ in range(expected - 1):
                cmds.extend(["w 4017 80", "c 4"])  # 3 to the reset + 1 for even parity
            cmds.append("r")
            cmds.extend(["w 4017 80", "c 3", "r"])
            out = run_apu(cmds)
            self.assertEqual(
                out, ["01", "01", "00"], f"index {idx} expected {expected}"
            )

    def test_halt_flag_stops_decrement(self):
        cmds = [
            "w 4015 01", ON,
            "w 4000 30",  # halt=1
            "w 4003 18",  # index 3 -> length 2
            "c 2",        # flush reload+halt and align even
        ]
        for _ in range(5):
            cmds.extend(["w 4017 80", "c 4"])
        cmds.append("r")
        self.assertEqual(run_apu(cmds), ["01"])

    def test_reload_race_with_half_frame_clock(self):
        # Case A: counter is 0 when reload races a half-frame clock -> loads 2, NOT decremented.
        cmds_zero = [
            "w 4015 01", ON,
            "w 4000 10",  # halt=0
            "w 4017 80",  # its clock is in 2 cycles
            "c 1",
            "w 4003 18",  # index 3 -> length 2; races cycle 2's half-frame clock
            "c 2",
            "r",
            "c 1",        # align even (total cycles = 4)
            "w 4017 80",
            "c 3",        # 1st clock after load: 2 -> 1
            "r",
            "c 1",
            "w 4017 80",
            "c 3",        # 2nd clock after load: 1 -> 0
            "r",
        ]
        self.assertEqual(run_apu(cmds_zero), ["01", "01", "00"])

        # Case B: counter is non-zero (1) when reload races half-frame -> reload ignored, 1 -> 0.
        cmds_nonzero = [
            "w 4015 01", ON,
            "w 4000 10",  # halt=0
            "w 4003 18",  # length 2
            "c 2",        # flush + align even
            "w 4017 80",
            "c 3",        # 2 -> 1
            "c 1",        # align even
            "w 4017 80",  # clock in 2 cycles
            "c 1",
            "w 4003 08",  # try reload 254 on exact same cycle as half-frame
            "c 1",
            "r",
        ]
        self.assertEqual(run_apu(cmds_nonzero), ["00"])


class EnvelopeTests(unittest.TestCase):
    def test_constant_volume(self):
        out = run_apu([
            "w 4015 01", ON,
            "w 4000 F9",  # duty 3 (step 0 outputs 1), halt=1, const=1, vol=9
            "w 4002 10",  # period >= 8 so not muted
            "w 4003 08",  # load length, reset duty_pos=0
            "c 1",
            "lv",
        ])
        self.assertEqual(parse_levels(out[0])[0], 9)

    def test_decay_with_loop(self):
        # vol/divider period = 1 (so divider counts 1 -> 0 -> reload 1, decaying every 2 clocks).
        # Start flag triggers on first clock: decay = 15, divider = 1.
        # Use duty 2 (steps 1..4 are 1) and sweep negate=1 so period $7FF is never muted.
        cmds = [
            "w 4015 01", ON,
            "w 4000 A1",  # duty 2, halt/loop=1, const=0, period=1
            "w 4001 08",  # negate=1 so target period never overflows $7FF
            "w 4002 FF",
            "w 4003 0F",  # timer period = 0x7FF -> 4096 cycles per duty step
            "c 2",        # enters duty step 1 (output=1)
        ]
        for _ in range(35):
            cmds.extend(["w 4017 80", "c 3", "lv", "c 1"])
        out = run_apu(cmds)
        got = [parse_levels(line)[0] for line in out]
        # Clock 1: start -> 15 (divider=1)
        # Clock 2: divider 1->0 (15)
        # Clock 3: divider 0->1, decay 15->14
        # ...
        # After 0 is reached on clock 31, loop flag is 1 so clock 33 wraps back to 15.
        expected = [15]
        for d in range(15, 0, -1):
            expected.extend([d, d - 1])
        expected.extend([0, 15, 15, 14])
        self.assertEqual(got, expected)

    def test_decay_stops_at_zero_when_no_loop(self):
        # With period=0 and loop=0, decay goes 15,14,...,0 in 16 clocks.
        # Length counter 254 stays > 0 throughout 19 clocks.
        cmds = [
            "w 4015 01", ON,
            "w 4000 80",  # duty 2 (steps 1..4 are 1), halt/loop=0, const=0, period=0
            "w 4001 08",  # negate=1 so period $7FF is not sweep-muted
            "w 4002 FF",
            "w 4003 0F",  # length index 1 = 254, timer period = 0x7FF
            "c 2",
        ]
        for _ in range(19):
            cmds.extend(["w 4017 80", "c 3", "lv", "c 1"])
        got = [parse_levels(line)[0] for line in run_apu(cmds)]
        expected = list(range(15, -1, -1)) + [0, 0, 0]
        self.assertEqual(got, expected)


class PulseAndSweepTests(unittest.TestCase):
    def test_all_four_duty_patterns_exact_timing(self):
        # Timer period = 8 -> each step is 9 APU cycles = 18 CPU cycles.
        for duty in range(4):
            ctrl = (duty << 6) | 0x3F  # halt=1, const=1, vol=15
            cmds = [
                "w 4015 01", ON,
                f"w 4000 {ctrl:02X}",
                "w 4002 08",
                "w 4003 08",  # timer=8, duty_pos=0, length=254
                # Pulse timer ticks on odd cycles; initial counter is 0, so the
                # first odd cycle advances duty_pos 0 -> 1. Sample 8 full steps.
                "c 1",
                "lv",
            ]
            for _ in range(7):
                cmds.extend(["c 18", "lv"])
            out = run_apu(cmds)
            got = [1 if parse_levels(line)[0] > 0 else 0 for line in out]
            self.assertEqual(got, PULSE_DUTIES[duty], f"duty {duty}")

    def test_pulse_muted_when_period_below_8(self):
        out = run_apu([
            "w 4015 01", ON,
            "w 4000 BF",  # duty 2 (steps 1 to 4 are 1), vol=15
            "w 4002 07",  # period 7 -> muted
            "w 4003 08",
            "c 3",        # step 1 is at the output's latch
            "lv",
            "w 4002 08",  # period 8 -> audible
            "c 2",        # the latch is open again
            "lv",
        ])
        self.assertEqual(parse_levels(out[0])[0], 0)
        self.assertEqual(parse_levels(out[1])[0], 15)

    def test_sweep_negation_difference_and_period_update(self):
        # Start both pulse1 and pulse2 at period = 0x20 (32), shift = 1 (change = 16),
        # negate = 1, enable = 1, sweep period = 1 (updates every 2 half-frame clocks
        # after reload).
        # Pulse 1 (ones' comp): 32 - 16 - 1 = 15 (step = 32 CPU cycles).
        # Pulse 2 (two's comp): 32 - 16 = 16 (step = 34 CPU cycles).
        cmds = [
            "w 4015 03", ON,
            "w 4000 FF",  # duty 3, halt, const vol 15
            "w 4001 99",  # enable=1, period=1, negate=1, shift=1
            "w 4002 20",
            "w 4003 08",
            "w 4004 FF",
            "w 4005 99",
            "w 4006 20",
            "w 4007 08",
            "c 2",        # flush + align even
            # 1st half-frame: divider=0 updates period, AND reload=true reloads divider to 1!
            "w 4017 80",
            "c 3",
            # Reset duty_pos to 0? No, just load timer? Writing $4003 sets duty_pos=0 without touching timer low byte.
            "w 4003 08",
            "w 4007 08",
            "trace 200",
        ]
        # Note: after 1st clock, pulse1 period=15 (32 cycles/step), pulse2 period=16 (34 cycles/step).
        # Duty 3 is [1, 0, 0, 1, 1, 1, 1, 1], so the 1 -> 0 drop happens after 1 step,
        # and the 0 -> 1 rise happens after 3 steps!
        lines = run_apu(cmds)
        events = parse_trace(lines)
        p1_drop = next(c for c, lv in events if lv[0] == 0)
        p2_drop = next(c for c, lv in events if lv[1] == 0)
        p1_rise = next(c for c, lv in events if c > p1_drop and lv[0] == 15)
        p2_rise = next(c for c, lv in events if c > p2_drop and lv[1] == 15)
        self.assertEqual(p1_rise - p1_drop, 2 * 32)  # 2 steps * 32 cycles (period=15)
        self.assertEqual(p2_rise - p2_drop, 2 * 34)  # 2 steps * 34 cycles (period=16)

    def test_sweep_overflow_mutes_channel(self):
        # Period = $600, shift = 1, negate = 0 -> target = $900 > $7FF -> muted!
        out = run_apu([
            "w 4015 01", ON,
            "w 4000 FF",  # duty 3, const vol 15
            "w 4001 01",  # negate=0, shift=1 (enable=0 still mutes on overflow!)
            "w 4002 00",
            "w 4003 0E",  # high=6 -> period=$600
            "c 2",        # the timer has taken it, and no step comes any more
            "w 4003 0E",  # step 0, which is 1
            "c 1",
            "lv",
            # Flip negate=1 -> target = $300 <= $7FF -> audible!
            "w 4001 09",
            "c 2",
            "lv",
            # Shift=0, negate=0, enable=0 still mutes when period >= $400 (target = 2*period > $7FF).
            "w 4001 00",
            "w 4002 00",
            "w 4003 0C",  # period = $400 -> muted
            "c 2",
            "lv",
            "w 4002 FF",
            "w 4003 0B",  # period = $3FF -> audible
            "c 2",
            "lv",
        ])
        self.assertEqual([parse_levels(line)[0] for line in out], [0, 15, 0, 15])

    def test_the_sweep_leaves_the_period_of_a_silent_channel_alone(self):
        """A half-frame clock sweeps the period only if the length counter isn't empty. Read off the 2A03's transistor
        netlist (docs/pinning.md, "When a channel starts and stops"). **Not checked on a console.**"""
        for status, period in (("01", 0x30), ("00", 0x20)):
            cmds = ["w 4015 01", ON, "w 4000 BF", "w 4001 81", "w 4002 20", "w 4003 08", "c 2", f"w 4015 {status}", "c 4",
                    "w 4017 80", "c 4", "w 4001 00", "w 4015 01", ON, "w 4003 08", "trace 2000"]
            changes = [c for c, _ in parse_trace(run_apu(cmds))][-4:]
            with self.subTest(status=status):
                self.assertEqual(changes[2] - changes[0], 16 * (period + 1))

    def test_a_step_reaches_the_output_one_cycle_later(self):
        """The output's latch opens on PUT cycles, and the envelope's level doesn't wait for it. Read off the 2A03's
        transistor netlist. **Not checked on a console.**"""
        # Duty 2, period 8: step 1 comes with the GET cycle 4, and its level with cycle 5.
        out = run_apu(["w 4015 01", ON, "w 4000 BF", "w 4002 08", "w 4003 08"] + ["c 1", "lv"] * 3 + ["w 4000 B5", "lv"])
        self.assertEqual([parse_levels(line)[0] for line in out], [0, 0, 15, 5])

    def test_sweep_divider_period_and_shift_zero(self):
        # Period = $20, shift = 1, negate = 0, sweep period = 1, enable = 1.
        # On write, divider starts at 0 and reload = true:
        #   clock 1: updates period $20->$30 (divider was 0), reloads divider=1, clears reload
        #   clock 2: divider is 1 -> no update, decrements divider 1->0
        #   clock 3: divider is 0 -> updates period $30->$48!
        cmds = [
            "w 4015 01", ON,
            "w 4000 FF",
            "w 4001 91",  # enable=1, period=1, negate=0, shift=1
            "w 4002 20",
            "w 4003 08",
            "c 2",
            # Clock 1: $20 -> $30 (period 48 -> 98 CPU cycles/step)
            "w 4017 80",
            "c 3",
            "w 4003 08",
            "c 1",
            "trace 400",
        ]
        events = parse_trace(run_apu(cmds))
        p1_drop = next(c for c, lv in events if lv[0] == 0)
        p1_rise = next(c for c, lv in events if c > p1_drop and lv[0] == 15)
        self.assertEqual(p1_rise - p1_drop, 2 * 98)

        # Clock 2 does NOT update (divider 1->0); clock 3 updates $30->$48 (period 72 -> 146 cycles/step).
        cmds_div = [
            "w 4015 01", ON,
            "w 4000 FF",
            "w 4001 91",
            "w 4002 20",
            "w 4003 08",
            "c 2",
            "w 4017 80",  # clock 1: $20->$30, divider reloaded to 1
            "c 4",
            "w 4017 80",  # clock 2: stays $30, divider 1->0
            "c 3",
            "w 4003 08",
            "c 1",
            "trace 400",
        ]
        events_div = parse_trace(run_apu(cmds_div))
        d_drop = next(c for c, lv in events_div if lv[0] == 0)
        d_rise = next(c for c, lv in events_div if c > d_drop and lv[0] == 15)
        self.assertEqual(d_rise - d_drop, 2 * 98)

        cmds_div3 = [
            "w 4015 01", ON,
            "w 4000 FF",
            "w 4001 91",
            "w 4002 20",
            "w 4003 08",
            "c 2",
            "w 4017 80",  # clock 1: $20->$30
            "c 4",
            "w 4017 80",  # clock 2: stays $30
            "c 4",
            "w 4017 80",  # clock 3: $30->$48 (period 72 -> 146 cycles/step)
            "c 3",
            "w 4003 08",
            "c 1",
            "trace 600",
        ]
        events_div3 = parse_trace(run_apu(cmds_div3))
        d3_drop = next(c for c, lv in events_div3 if lv[0] == 0)
        d3_rise = next(c for c, lv in events_div3 if c > d3_drop and lv[0] == 15)
        self.assertEqual(d3_rise - d3_drop, 2 * 146)

        # shift=0 never updates the period even when enabled and divider=0.
        cmds_s0 = [
            "w 4015 01", ON,
            "w 4000 FF",
            "w 4001 80",  # enable=1, period=0, negate=0, shift=0
            "w 4002 20",  # period 32 -> 66 cycles/step
            "w 4003 08",
            "c 2",
            "w 4017 80",
            "c 3",
            "w 4003 08",
            "c 1",
            "trace 300",
        ]
        events_s0 = parse_trace(run_apu(cmds_s0))
        s0_drop = next(c for c, lv in events_s0 if lv[0] == 0)
        s0_rise = next(c for c, lv in events_s0 if c > s0_drop and lv[0] == 15)
        self.assertEqual(s0_rise - s0_drop, 2 * 66)


class TriangleTests(unittest.TestCase):
    def test_32_steps_at_exact_period(self):
        # Timer period = 3 -> 4 CPU cycles per step.
        # Control flag = 1, linear reload = 10, enable triangle.
        cmds = [
            "w 4015 04", ON,
            "w 4008 8A",  # control=1 (halt=1), linear reload=10
            "w 400A 03",  # timer period = 3
            "w 400B 08",  # load length, set linear reload flag
            "c 1",        # flush length
            "c 1",        # align even
            "w 4017 80",  # load linear counter on cycle 2
            "c 2",
            "trace 128",  # 32 steps * 4 cycles
        ]
        events = parse_trace(run_apu(cmds))
        # First event occurs at the first step transition (15 -> 14).
        got_vals = [lv[2] for _, lv in events]
        # Verify the step spacing is strictly 4 CPU cycles (skipping the 0->0 step!).
        self.assertEqual(got_vals, TRIANGLE_SEQ[1:16] + TRIANGLE_SEQ[17:])
        # Check exact cycle gaps between consecutive non-equal transitions.
        for i in range(1, len(events)):
            prev_c, prev_lv = events[i - 1]
            cur_c, cur_lv = events[i]
            expected_gap = 8 if (prev_lv[2] == 0 and cur_lv[2] == 1) else 4
            self.assertEqual(cur_c - prev_c, expected_gap)

    def test_linear_counter_and_holds_position_when_silenced(self):
        # control=0, linear reload=2 -> clears reload flag on clock 1 (loads 2),
        # clock 2 -> 1, clock 3 -> 0, then triangle stops advancing and holds its step!
        cmds = [
            "w 4015 04", ON,
            "w 4008 02",  # control=0, linear reload=2
            "w 400A 00",  # period=0 (step every CPU cycle)
            "w 400B 08",  # load length, set reload flag
            "c 2",
            "w 4017 80",  # clock 1: linear = 2, reload_flag = false
            "c 3",
            "c 1",        # align even (triangle ran 4 steps: 15->14->13->12->11)
            "w 4017 80",  # clock 2: linear = 1
            "c 4",
            "w 4017 80",  # clock 3: linear = 0
            "c 3",
            "lv",
            "c 20",
            "lv",
        ]
        out = run_apu(cmds)
        lv_stop = parse_levels(out[0])[2]
        lv_later = parse_levels(out[1])[2]
        self.assertEqual(lv_stop, lv_later)
        self.assertNotEqual(lv_stop, 0)
        self.assertNotEqual(lv_stop, 15)


class NoiseTests(unittest.TestCase):
    def _check_noise_mode(self, mode, rate_idx, period, pal=False):
        mode_byte = (0x80 if mode else 0x00) | rate_idx
        cmds = [
            "w 4015 08", ON,
            "w 400C 3F",  # halt=1, const=1, vol=15
            f"w 400E {mode_byte:02X}",
            "w 400F 08",
            f"c {FIRST_NOISE_SHIFT - 2 + SEEN}",  # 2 of them are in ON
        ]
        for _ in range(40):
            cmds.extend(["lv", f"c {period}"])
        out = run_apu(cmds, pal=pal)
        got = [parse_levels(line)[3] for line in out]

        shift = 0x4000  # the first clock shifts a 1 into the zeros of power-on
        expected = []
        for _ in range(40):
            expected.append(0 if (shift & 1) else 15)
            shift = lfsr_step(shift, mode)
        self.assertEqual(got, expected)

    def test_noise_mode0_and_mode1_sequences_ntsc(self):
        self._check_noise_mode(mode=False, rate_idx=0, period=4, pal=False)
        self._check_noise_mode(mode=True, rate_idx=0, period=4, pal=False)

    def test_noise_period_tables_ntsc_and_pal(self):
        # Rate 2: NTSC=16, PAL=14. Rate 9: NTSC=254, PAL=236.
        self._check_noise_mode(mode=False, rate_idx=2, period=16, pal=False)
        self._check_noise_mode(mode=False, rate_idx=2, period=14, pal=True)
        self._check_noise_mode(mode=True, rate_idx=9, period=254, pal=False)
        self._check_noise_mode(mode=True, rate_idx=9, period=236, pal=True)


class FrameCounterTests(unittest.TestCase):
    def _test_4step_irq_and_clocks(self, pal, q1, q2, q3, irq_start, q4):
        cmds = [
            "w 4015 04", ON,
            "w 4008 7F",  # control=0, linear=127
            "w 400A 00",
            "w 400B 08",  # length=254, linear_reload_flag=1
            "w 4017 00",  # even parity -> reset takes effect on cycle 3
            "c 3",
            # Verify IRQ asserts on irq_start, irq_start+1, irq_start+2 even when cleared each read.
            f"c {irq_start - 1}",
            "irq",
            "c 1",
            "r",          # irq_start: bit 6 set, clears flag
            "c 1",
            "r",          # irq_start+1 (also q4): bit 6 set, clears flag
            "c 1",
            "r",          # irq_start+2 (reset, GET cycle): bit 6 set, clear deferred to next PUT->GET
            "c 1",
            "irq",        # irq_start+3 (PUT cycle): still set until PUT->GET
            "c 1",
            "irq",        # irq_start+4 (GET cycle): cleared
        ]
        out = run_apu(cmds, pal=pal)
        self.assertEqual(out[0], "0")
        self.assertEqual(int(out[1], 16) & 0x40, 0x40)
        self.assertEqual(int(out[2], 16) & 0x40, 0x40)
        self.assertEqual(int(out[3], 16) & 0x40, 0x40)
        self.assertEqual(out[4], "1")
        self.assertEqual(out[5], "0")

        # Verify exact quarter-frame and half-frame clock timings using length counter=2.
        cmds_len = [
            "w 4015 01", ON,
            "w 4017 00",
            "c 3",
            "w 4000 10",  # halt=0
            "w 4003 18",  # length = 2 (takes 2 half-frames to expire)
            f"c {q2 - 1}",
            "r",          # just before first half-frame (q2)
            "c 1",
            "r",          # at q2: 2 -> 1
            f"c {q4 - q2 - 1}",
            "r",          # just before second half-frame (q4)
            "c 1",
            "r",          # at q4: 1 -> 0
        ]
        out_len = run_apu(cmds_len, pal=pal)
        self.assertEqual(int(out_len[0], 16) & 0x01, 0x01)
        self.assertEqual(int(out_len[1], 16) & 0x01, 0x01)
        self.assertEqual(int(out_len[2], 16) & 0x01, 0x01)
        self.assertEqual(int(out_len[3], 16) & 0x01, 0x00)

        # Verify quarter-frame ticks at q1, q2, q3 using pulse envelope (const=0, period=0).
        # Period $7FF (4096 cycles/step) with sweep negate=1 avoids sweep overflow muting.
        # Duty 2 is 1 at steps 2..3 (q1); switch to duty 3 (1 at steps 4..7) for q2 and q3
        # without restarting the envelope.
        cmds_q = [
            "w 4015 01", ON,
            "w 4000 80",  # duty 2, const=0, divider period=0
            "w 4001 08",  # negate=1
            "w 4002 FF",
            "w 4003 0F",  # start=1, decay=0 initially -> 15 on q1, 14 on q2, 13 on q3
            "w 4017 00",
            "c 3",
            f"c {q1 - 1}",
            "lv",
            "c 1",
            "lv",
            "w 4000 C0",  # switch to duty 3 without touching envelope
            f"c {q2 - q1 - 1}",
            "lv",
            "c 1",
            "lv",
            f"c {q3 - q2 - 1}",
            "lv",
            "c 1",
            "lv",
        ]
        got_q = [parse_levels(line)[0] for line in run_apu(cmds_q, pal=pal)]
        self.assertEqual(got_q, [0, 15, 15, 14, 14, 13])

    def test_ntsc_4step_exact_timings(self):
        self._test_4step_irq_and_clocks(
            False, *FRAME_STEPS[False][:3], irq_start=29828, q4=FRAME_STEPS[False][3]
        )

    def test_pal_4step_exact_timings(self):
        self._test_4step_irq_and_clocks(
            True, *FRAME_STEPS[True][:3], irq_start=33252, q4=FRAME_STEPS[True][3]
        )

    def _test_5step_no_irq_and_clocks(self, pal, q2, q5):
        # Write $4017=$80 (resets the counter in 3 cycles and clocks the units in 2).
        # Load length=2 after that, then check q2 (2->1) and q5 (1->0) and no IRQ.
        cmds = [
            "w 4015 01", ON,
            "w 4017 80",
            "c 3",
            "w 4000 10",  # halt=0
            "w 4003 18",  # length=2
            f"c {q2 - 1}",
            "r",
            "c 1",
            "r",
            f"c {q5 - q2 - 1}",
            "irq",
            "r",
            "c 1",
            "irq",
            "r",
        ]
        out = run_apu(cmds, pal=pal)
        self.assertEqual(out[0], "01")
        self.assertEqual(out[1], "01")
        self.assertEqual(out[2], "0")
        self.assertEqual(out[3], "01")
        self.assertEqual(out[4], "0")
        self.assertEqual(out[5], "00")

    def test_ntsc_5step_exact_timings(self):
        self._test_5step_no_irq_and_clocks(False, q2=FRAME_STEPS[False][1], q5=FRAME_STEPS[False][4])

    def test_pal_5step_exact_timings(self):
        self._test_5step_no_irq_and_clocks(True, q2=FRAME_STEPS[True][1], q5=FRAME_STEPS[True][4])

    def test_4017_write_delay_both_parities(self):
        # Even parity (immediately after power-on): the reset is on cycle 3, and the clocks of
        # bit 7 are one cycle before it, on cycle 2. Read off the 2A03's transistor netlist.
        # https://www.nesdev.org/wiki/APU_Frame_Counter
        even_out = run_apu([
            "w 4015 01", ON,
            "w 4000 10",  # halt=0
            "w 4003 18",  # length=2
            "c 2",        # flush length, stay on even parity
            "w 4017 80",  # even parity -> delay 3
            "c 1",
            "r",          # not clocked yet
            "c 1",
            "r",          # clocked (2->1)
        ])
        self.assertEqual(even_out, ["01", "01"])

        # More direct: use envelope start flag (decay 0 -> 15 on exact clock cycle).
        even_env = run_apu([
            "w 4015 01", ON,
            "w 4000 80",  # duty 2 (step 1 = 1), const=0
            "w 4001 08",  # negate=1
            "w 4002 FF",
            "w 4003 0F",  # start=1
            "c 2",        # even parity, enters duty step 1
            "w 4017 80",
            "c 1",
            "lv",
            "c 1",
            "lv",
        ])
        self.assertEqual(parse_levels(even_env[0])[0], 0)
        self.assertEqual(parse_levels(even_env[1])[0], 15)

        odd_env = run_apu([
            "w 4015 01", ON,
            "w 4000 80",  # duty 2 (step 1 = 1), const=0
            "w 4001 08",  # negate=1
            "w 4002 FF",
            "w 4003 0F",
            "c 3",        # odd parity, enters duty step 1
            "w 4017 80",
            "c 2",
            "lv",
            "c 1",
            "lv",
        ])
        self.assertEqual(parse_levels(odd_env[0])[0], 0)
        self.assertEqual(parse_levels(odd_env[1])[0], 15)

    def test_4017_clock_that_meets_a_step_counts_once(self):
        """A write whose clock falls on the sequence's own half-frame step clocks the units once;
        the next one a write can make, two cycles later, counts as well, and one two cycles before
        resets the counter ahead of the step. x0000's test_apu_2 needs the first
        (https://forums.nesdev.org/viewtopic.php?t=11174). Steps at 29829 (NTSC) and 33253 (PAL)."""
        for pal, step in ((False, 29829), (True, 33253)):
            for ahead, left in ((-2, 2), (0, 2), (2, 1)):
                out = run_apu([
                    "w 4017 00", "c 3",        # The counter is at 0, at odd parity.
                    f"c {step + ahead - 42}",
                    "w 4015 01", ON, "w 4000 10",
                    "w 4003 28",               # Length 4.
                    "c 38",
                    "w 4017 80", "c 2", "c 2",  # Its clock is at step + ahead, its reset one later.
                ] + ["r"] + ["c 1", "w 4017 80", "c 4", "r"] * 3, pal=pal)
                with self.subTest(pal=pal, ahead=ahead):
                    # Bit 0: the length is not 0. Bit 6 is the frame interrupt of the first sequence.
                    self.assertEqual([int(v, 16) & 1 for v in out], [1] * (1 + left) + [0] * (3 - left))

    # A second write to $4017 around the last step of the first one's sequence: what $4015 has behind it, and how many
    # half frames a length of 10 lasts from there on. The nine columns are writes a cycle apart, and the two rows are for
    # a first write on either half of the APU's cycle. They are what the 2A03's transistor netlist does (tools/hwtests,
    # "MODE CHANGES"); **not checked on a console**. The ROM that tests/test_hwtests.py runs has the other modes and steps.
    MODE_CHANGES = {
        (0x00, 0x00): ("0109 0109 0109 4108 4108 4108 4108 4108 4108",
                       "0109 0109 0109 0109 4108 4108 4108 4108 4108"),
        (0x00, 0x80): ("0108 0108 0108 0108 0108 4107 4107 4107 4107",
                       "0108 0108 0108 0108 0108 0108 4107 4107 4107"),
        (0x40, 0x00): ("0109 0109 0109 4108 4108 4108 4108 0108 0108",
                       "0109 0109 0109 0109 4108 4108 4108 4108 0108"),
        (0x40, 0x80): ("0108 0108 0108 0108 0108 0107 0107 0107 0107",
                       "0108 0108 0108 0108 0108 0108 0107 0107 0107"),
        (0x80, 0x00): ("0108 0108 0108 4107 4107 0108 0108 0108 0108",
                       "0108 0108 0108 0108 4107 4107 0108 0108 0108"),
        (0x80, 0x80): ("0107 0107 0107 0107 0107 0107 0107 0107 0107",
                       "0107 0107 0107 0107 0107 0107 0107 0107 0107"),
    }

    def test_4017_mode_changes_before_the_reset(self):
        """The old sequence runs on until the reset, two or three cycles after the write, but already in the new mode."""
        for (old, new), rows in self.MODE_CHANGES.items():
            for late, want in enumerate(rows):
                got = []
                for k in range(9):
                    out = run_apu([
                        "w 4015 01", ON, "w 4000 00", "w 4003 00",
                        f"c {2 - late}", f"w 4017 {old:02x}", f"c {29829 - 3 + k}", f"w 4017 {new:02x}", "c 8", "r",
                    ] + ["w 4017 c0", "c 6", "r"] * 12)
                    left = [int(v, 16) & 1 for v in out].index(0)
                    got.append("%s%02X" % (out[0].upper(), left))
                with self.subTest(old=hex(old), new=hex(new), late=late):
                    self.assertEqual(" ".join(got), want)

    def test_4017_written_in_two_neighbouring_cycles(self):
        """INC $4017 and its like. If the first write waits for 3 cycles, its reset stands, and so do its clocks if it has bit 7;
        the second gives only the mode. If the first waits for 4, both have the same reset, and the second decides all."""
        def first_flag(late):
            """How many cycles after the first of two writes the interrupt flag shows."""
            for k in range(29825, 29840):
                if run_apu([f"c {2 + late}", "w 4017 40", "c 1", "w 4017 00", f"c {k - 1}", "r"])[0].upper() == "40":
                    return k

        def clocks(late, one, two):
            """How often the two writes clock a length counter that stands at 10."""
            out = run_apu(["w 4015 01", ON, "w 4000 00", "w 4003 00", f"c {2 + late}", f"w 4017 {one:02x}", "c 1", f"w 4017 {two:02x}",
                           "c 8", "r"] + ["w 4017 c0", "c 6", "r"] * 12)
            return 10 - [int(v, 16) & 1 for v in out].index(0)

        self.assertEqual([first_flag(late) for late in (0, 1)], [3 + 29828, 4 + 29828])
        pairs = [(0x40, 0x40), (0xC0, 0x40), (0x40, 0xC0), (0xC0, 0xC0)]
        self.assertEqual([clocks(0, *p) for p in pairs], [0, 1, 0, 1])
        self.assertEqual([clocks(1, *p) for p in pairs], [0, 0, 1, 1])

    def test_4017_inhibit_clears_irq(self):
        out = run_apu([
            "w 4017 00",
            "c 3",
            "c 29828",
            "irq",
            "w 4017 40",
            "irq",
        ])
        self.assertEqual(out, ["1", "0"])

    def test_4017_inhibit_sets_status_flag_on_29828_29829_without_irq(self):
        # https://www.nesdev.org/wiki/APU_Frame_Counter
        # Even when $4017 bit 6 (inhibit) is set, $4015.6 reads 1 on cycles
        # 29828 and 29829 (then 0 on 29830), while /IRQ stays deasserted.
        out = run_apu([
            "w 4017 40",
            "c 3",
            "c 29827",
            "r",
            "irq",
            "c 1",
            "r",
            "irq",
            "c 1",
            "r",
            "irq",
            "c 1",
            "r",
            "irq",
        ])
        self.assertEqual(
            out,
            ["00", "0", "40", "0", "40", "0", "00", "0"],
        )

    def test_4015_irq_clear_deferred_until_put_to_get(self):
        # https://www.nesdev.org/wiki/APU_Frame_Counter
        # Reading $4015 on a PUT cycle clears bit 6 on the next GET cycle;
        # reading on a GET cycle keeps bit 6 set through the next PUT cycle.
        put_read = run_apu([
            "w 4017 00",
            "c 3",
            "c 29833",   # odd (PUT) cycle, past the 29828-29830 re-assert window
            "r",         # read on PUT: schedules clear for end of this PUT cycle
            "c 1",
            "r",         # next GET cycle: already cleared
        ])
        self.assertEqual(put_read, ["40", "00"])

        get_read = run_apu([
            "w 4017 00",
            "c 3",
            "c 29832",   # even (GET) cycle, past the 29828-29830 re-assert window
            "r",         # read on GET: deferred past the following PUT cycle
            "c 1",
            "r",         # next PUT cycle: still set
            "c 1",
            "r",         # subsequent GET cycle: cleared
        ])
        self.assertEqual(get_read, ["40", "40", "00"])


class DmcTests(unittest.TestCase):
    def test_direct_load_masks_to_7_bits(self):
        out = run_apu(["w 4011 FF", "lv"])
        self.assertEqual(parse_levels(out[0])[4], 127)

    def test_short_sample_playback_and_rate_tables(self):
        # Sample byte 0x05 = binary 0000_0101 (LSB first: 1, 0, 1, 0, 0, 0, 0, 0).
        # Start output_level = 64. Rate $F: NTSC=54, PAL=50.
        for pal, rate_cycles in [(False, 54), (True, 50)]:
            cmds = [
                TO_FIRST_DMC_TICK,
                "w 4011 40",  # level = 64
                "w 4010 0F",  # rate $F, no irq, no loop
                "w 4012 00",  # addr = $C000
                "w 4013 00",  # len = 1 byte
                "dmc",
                "w 4015 10",  # enable DMC
                "dmc",
                "r",
                "supply 05",  # loads buffer, bytes_remaining -> 0
                "dmc",
                "r",
                # Run 16 output unit ticks (8 silence ticks to load buffer, then 8 data bits).
                f"trace {17 * rate_cycles}",
            ]
            out = run_apu(cmds, pal=pal)
            self.assertEqual(out[0], "-")
            self.assertEqual(out[1], "C000")
            self.assertEqual(out[2], "10")  # DMC active
            self.assertEqual(out[3], "-")
            self.assertEqual(out[4], "00")  # bytes_remaining now 0
            events = parse_trace(out[5:])
            # Bits of 0x05 LSB-first: 1(+2), 0(-2), 1(+2), 0(-2), 0(-2), 0(-2), 0(-2), 0(-2)
            levels = [lv[4] for _, lv in events]
            self.assertEqual(levels, [66, 64, 66, 64, 62, 60, 58, 56])
            for i in range(1, len(events)):
                self.assertEqual(events[i][0] - events[i - 1][0], rate_cycles)

    def test_dmc_address_wrap_and_loop(self):
        # Address = $C000 + 0xFF * 64 = $FFC0. Length = 16*4 + 1 = 65 bytes.
        # Supplying 64 bytes reaches $FFFF -> wraps to $8000 on 65th byte.
        cmds = [
            TO_FIRST_DMC_TICK,
            "w 4010 4F",  # loop=1, irq=0, rate=$F
            "w 4012 FF",  # $FFC0
            "w 4013 04",  # 65 bytes
            "w 4015 10",
            "dmc",
        ]
        for _ in range(64):
            cmds.extend(["supply 00", "c 432"])  # 8 * 54 = 432 cycles empties buffer
        cmds.extend(["dmc", "supply 00", "c 432", "dmc", "irq"])
        out = run_apu(cmds)
        self.assertEqual(out, ["FFC0", "8000", "FFC0", "0"])

    def test_dmc_irq_cleared_by_4015_write_not_read(self):
        out = run_apu([
            "w 4010 8F",  # irq=1, loop=0, rate=$F
            "w 4012 00",
            "w 4013 00",  # 1 byte
            "w 4015 10",
            "supply AA",  # bytes_remaining -> 0, sets DMC IRQ
            "irq",
            "r",          # bit 7 set, does NOT clear DMC IRQ
            "irq",
            "w 4015 00",  # write to $4015 clears DMC IRQ
            "irq",
            "r",
        ])
        self.assertEqual(out, ["1", "80", "1", "0", "00"])

    def test_dmc_clamping_bounds(self):
        # Level 126 + bit 1 stays 126; level 125 + bit 1 -> 127;
        # level 1 + bit 0 stays 1; level 2 + bit 0 -> 0.
        out = run_apu([
            "w 4011 7E",  # 126
            "w 4010 0F",
            "w 4012 00",
            "w 4013 00",
            "w 4015 10",
            "supply FF",
            "c 900",
            "lv",
            "w 4011 7D",  # 125
            "w 4015 10",
            "supply FF",
            "c 900",
            "lv",
            "w 4011 01",  # 1
            "w 4015 10",
            "supply 00",
            "c 900",
            "lv",
            "w 4011 02",  # 2
            "w 4015 10",
            "supply 00",
            "c 900",
            "lv",
        ])
        self.assertEqual(parse_levels(out[0])[4], 126)
        self.assertEqual(parse_levels(out[1])[4], 127)
        self.assertEqual(parse_levels(out[2])[4], 1)
        self.assertEqual(parse_levels(out[3])[4], 0)


if __name__ == "__main__":
    unittest.main()
