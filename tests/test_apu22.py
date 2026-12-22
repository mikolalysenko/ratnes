"""Tests for the APU specification review findings (issue #22)."""
import subprocess
import unittest

from harness import APUCHECK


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


def parse_trace(lines):
    out = []
    for line in lines:
        parts = line.split()
        out.append((int(parts[0]), tuple(int(x) for x in parts[1:])))
    return out


class Apu22Tests(unittest.TestCase):
    def test_pal_4017_inhibit_sets_status_flag_on_33252_33253_without_irq(self):
        # Difference 1 (PAL mirror of NTSC AccuracyCoin Frame Counter IRQ J-M).
        # UNPINNED on PAL hardware (`pal_apu_tests/07.irq_flag_timing.a` only
        # tests `$4017 = $00`; `03.irq_flag.a` does not probe 33252/33253).
        # https://www.nesdev.org/wiki/APU_Frame_Counter
        out = run_apu(
            [
                "w 4017 40",
                "c 3",
                "c 33251",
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
            ],
            pal=True,
        )
        self.assertEqual(
            out,
            ["00", "0", "40", "0", "40", "0", "00", "0"],
        )

    def test_dmc_4011_write_coinciding_with_output_clock_applies_directly(self):
        # Difference 2 (UNPINNED, not modeled): NESdev notes that if the DMC
        # output unit clocks the counter on the same cycle as a `$4011` write,
        # the output level is occasionally not changed properly. ratnes applies
        # `$4011` unconditionally before `apu.clock()` steps the output unit.
        # https://www.nesdev.org/wiki/APU_DMC
        out = run_apu([
            TO_FIRST_DMC_TICK,
            "w 4011 40",  # level = 64
            "w 4010 0F",  # rate $F = 54 CPU cycles
            "w 4012 00",
            "w 4013 00",  # 1 byte
            "w 4015 10",
            "supply FF",  # bit 0 = 1 (+2)
            # Load buffer on first output-unit rollover (8 ticks, GET parity:
            # counting from here, tick 8 is at cycle 1 + 7*54 = 379; first data
            # bit shifts at cycle 379 + 54 = 433, which is an odd/GET cycle).
            "c 433",      # next cycle (433 from here, odd = GET) clocks output unit
            "w 4011 20",  # level = 32 on same cycle as +2 output-unit clock
            "c 1",
            "lv",
        ])
        # Direct load 32 is applied, then the same-cycle output clock adds 2 -> 34.
        self.assertEqual(int(out[0].split()[4]), 34)

    def test_dmc_timer_reloads_on_get_cycles_matching_pulse(self):
        # Difference 3: pulse timers and DMC both tick/reload on GET cycles
        # (`odd_cycle == true`). With power-on `odd_cycle == false` (PUT),
        # an odd `dmc.timer_counter` puts every reload on an odd 0-based cycle
        # (even 1-based `trace` cycle number). The first is cycle 1023, when the
        # LFSR that reset emptied reaches its reload state (UNPINNED on hardware
        # but for its parity).
        # https://github.com/emu-russia/breaks/blob/master/HDL/APU/dpcm.v
        # Pinned by AccuracyCoin (`Explicit DMA Abort`, `Implicit DMA Abort`,
        # `DMC Reload Timing` all fail if `dmc.timer_counter` starts at 0).
        # https://www.nesdev.org/wiki/APU_DMC
        cmds = [
            "w 4011 40",  # output_level = 64
            "w 4010 0F",  # rate $F = 54 CPU cycles
            "w 4012 00",
            "w 4013 00",
            "w 4015 10",
            "supply 55",  # alternating bits (1,0,1,0,...)
            "trace 1900",
        ]
        events = parse_trace(run_apu(cmds))
        dmc_events = [(cyc, lv[4]) for cyc, lv in events]
        self.assertEqual(len(dmc_events), 8)
        # First tick from timer_counter=1023 happens at 0-based cycle 1023 (`trace` cyc 1024).
        # 8 silence ticks + 1st data bit = 1024 + 8*54 = 1456 (even 1-based => odd 0-based GET).
        self.assertEqual(dmc_events[0], (1456, 66))
        for cyc, _ in dmc_events:
            self.assertEqual(cyc % 2, 0, f"expected GET reload (even 1-based trace cycle), got {cyc}")

    def test_reset_restarts_the_dmc_timer_and_output_unit(self):
        # Reset empties the timer's LFSR, the bit counter, the shift register and
        # the "buffer is full" flip-flop, and keeps the rate and bit 0 of $4011.
        # https://github.com/emu-russia/breaks/blob/master/HDL/APU/dpcm.v
        # https://www.nesdev.org/wiki/CPU_power_up_state
        setup = [
            "w 4010 0F",  # rate $F = 54 CPU cycles
            "w 4012 00",
            "w 4013 00",
            "w 4015 10",
            "supply FF",
        ]
        # 1023 + 8*54 cycles in, the first $FF is in the shift register. A second
        # byte fills the buffer, some of the first is played, and reset arrives
        # after an even (PUT next) or odd (GET next) number of cycles.
        for extra in (0, 1):
            playing = ["w 4011 41", *setup, "c 1500", "w 4015 10", "supply FF", f"c {200 + extra}"]
            out = run_apu([*playing, "lv", "reset", "lv", *setup, "trace 1900"])
            before, after = (int(line.split()[4]) for line in out[:2])
            self.assertGreater(before, 0x41)
            self.assertEqual(after, 1)
            cycle, levels = parse_trace(out[2:])[0]
            # The next bit played is the new byte's, a whole timer run and eight
            # empty ticks after the reset, on a GET cycle again.
            self.assertEqual((cycle, levels[4]), (1700 + extra + 1024 + extra + 8 * 54, 3))
            self.assertEqual(cycle % 2, 0)

    def test_noise_first_shift_and_its_parity(self):
        # Read off the 2A03's transistor netlist: reset empties the timer's 11-bit
        # LFSR, the first shift comes with the 4,096th cycle after it, and every shift
        # falls on a GET cycle (an even 1-based `trace` number), as the pulses' steps do.
        # The shift register starts at 0, and its first clock shifts in a 1, which
        # reaches the output 14 shifts later.
        # https://www.nesdev.org/wiki/Visual_2A03
        # https://www.nesdev.org/wiki/CPU_power_up_state
        cmds = [
            "w 4015 08",
            "w 400C 3F",  # halt=1, const=1, vol=15
            "w 400E 00",  # rate 0 = 4 CPU cycles
            "w 400F 08",
            "c 2", "lv",
            "trace 4500",
        ]
        out = run_apu(cmds)
        self.assertEqual(int(out[0].split()[3]), 15)
        events = [(cycle, levels[3]) for cycle, levels in parse_trace(out[1:])]
        self.assertEqual(events[0], (4096 + 14 * 4, 0))
        self.assertEqual({cycle % 2 for cycle, _ in events}, {0})


if __name__ == "__main__":
    unittest.main()
