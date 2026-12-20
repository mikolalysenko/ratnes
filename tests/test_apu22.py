"""Tests for the APU specification review findings (issue #22)."""
import subprocess
import unittest

from harness import APUCHECK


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
            "w 4011 40",  # level = 64
            "w 4010 0F",  # rate $F = 54 CPU cycles
            "w 4012 00",
            "w 4013 00",  # 1 byte
            "w 4015 10",
            "supply FF",  # bit 0 = 1 (+2)
            # Load buffer on first output-unit rollover (8 ticks from power-on
            # GET parity: 0-based tick 8 is at cycle 1 + 7*54 = 379; first data
            # bit shifts at cycle 379 + 54 = 433, which is an odd/GET cycle).
            "c 433",      # next cycle (0-based 433, odd = GET) clocks output unit
            "w 4011 20",  # level = 32 on same cycle as +2 output-unit clock
            "c 1",
            "lv",
        ])
        # Direct load 32 is applied, then the same-cycle output clock adds 2 -> 34.
        self.assertEqual(int(out[0].split()[4]), 34)

    def test_dmc_timer_reloads_on_get_cycles_matching_pulse(self):
        # Difference 3: pulse timers and DMC both tick/reload on GET cycles
        # (`odd_cycle == true`). With power-on `odd_cycle == false` (PUT),
        # `dmc.timer_counter == 1` puts every reload on an odd 0-based cycle
        # (even 1-based `trace` cycle number).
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
            "trace 900",
        ]
        events = parse_trace(run_apu(cmds))
        dmc_events = [(cyc, lv[4]) for cyc, lv in events]
        self.assertEqual(len(dmc_events), 8)
        # First tick from timer_counter=1 happens at 0-based cycle 1 (`trace` cyc 2).
        # 8 silence ticks + 1st data bit = 2 + 8*54 = 434 (even 1-based => odd 0-based GET).
        self.assertEqual(dmc_events[0], (434, 66))
        for cyc, _ in dmc_events:
            self.assertEqual(cyc % 2, 0, f"expected GET reload (even 1-based trace cycle), got {cyc}")

    def test_noise_timer_reloads_on_put_cycles(self):
        # Difference 3 (UNPINNED on hardware): noise starts at timer_counter = 0
        # so its reloads currently occur on PUT cycles (`odd_cycle == false`,
        # odd 1-based `trace` cycle number), opposite parity from pulse and DMC.
        # Kept at 0 because `tests/test_pin_apu.py` assumes first shift at cycle 0.
        # https://www.nesdev.org/wiki/APU_Noise
        cmds = [
            "w 4015 08",
            "w 400C 3F",  # halt=1, const=1, vol=15
            "w 400E 00",  # rate 0 = 4 CPU cycles
            "w 400F 08",
            "c 1",        # cycle 0 (PUT): reloads and shifts LFSR 1 -> 0x4000 (output 15)
            "lv",
        ]
        out = run_apu(cmds)
        self.assertEqual(int(out[0].split()[3]), 15)


if __name__ == "__main__":
    unittest.main()
