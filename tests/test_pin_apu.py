"""Synthetic tests pinning exact NESdev-specified APU table and reset values.

Complements tests/test_apu.py and docs/pinning.md for constants that no
hardware test ROM in the suite exercises:
- NOISE_PERIOD_PAL (all 16 entries): https://www.nesdev.org/wiki/APU_Noise
- DMC_RATE_PAL (all 16 entries): https://www.nesdev.org/wiki/APU_DMC
- FrameCounter::reset delay (3 even / 4 odd): https://www.nesdev.org/wiki/APU_Frame_Counter
"""
import subprocess
import unittest

from harness import APUCHECK

# https://www.nesdev.org/wiki/APU_Noise
NOISE_PERIOD_NTSC = [
    4, 8, 16, 32, 64, 96, 128, 160, 202, 254, 380, 508, 762, 1016, 2034, 4068,
]
NOISE_PERIOD_PAL = [
    4, 8, 14, 30, 60, 88, 118, 148, 188, 236, 354, 472, 708, 944, 1890, 3778,
]

# https://www.nesdev.org/wiki/APU_DMC
DMC_RATE_NTSC = [
    428, 380, 340, 320, 286, 254, 226, 214, 190, 160, 142, 128, 106, 84, 72, 54,
]
DMC_RATE_PAL = [
    398, 354, 316, 298, 276, 236, 210, 198, 176, 148, 132, 118, 98, 78, 66, 50,
]


# Reset leaves the DMC timer 1023 cycles from its first tick (crates/apu/src/dmc.rt).
# After this many the tick is on the next GET cycle and the output unit is untouched.
TO_FIRST_DMC_TICK = "c 1022"


def _run_apu(commands, pal=False):
    args = [APUCHECK]
    if pal:
        args.append("pal")
    done = subprocess.run(
        args, input=("\n".join(commands) + "\n").encode(), capture_output=True, timeout=30
    )
    if done.returncode != 0:
        raise AssertionError(
            f"apucheck exited {done.returncode}: {done.stderr.decode(errors='replace')}"
        )
    return done.stdout.decode().splitlines()


def _lfsr_step(shift, mode=False):
    tap = (shift >> 6) & 1 if mode else (shift >> 1) & 1
    feedback = (shift & 1) ^ tap
    return (shift >> 1) | (feedback << 14)


def _pulse1(line):
    return int(line.split()[0])


def _noise(line):
    return int(line.split()[3])


def _parse_trace(lines):
    out = []
    for line in lines:
        parts = line.split()
        out.append((int(parts[0]), tuple(int(x) for x in parts[1:])))
    return out


class PalTablePinTests(unittest.TestCase):
    def _check_noise_table(self, table, pal):
        # Verify every noise rate index $0..$F produces LFSR shifts at the exact
        # CPU-cycle period listed on https://www.nesdev.org/wiki/APU_Noise.
        for idx, period in enumerate(table):
            with self.subTest(index=idx, period=period):
                cmds = [
                    "w 4015 08",
                    "w 400C 3F",  # halt=1, const=1, vol=15
                    f"w 400E {idx:02X}",
                    "w 400F 08",
                    "c 4096",     # to the first shift, 2,048 APU cycles after power-on
                    f"trace {20 * period}",
                ]
                out = _run_apu(cmds, pal=pal)
                events = _parse_trace(out)
                shift = 0x4000  # that shift takes a 1 into the zeros of power-on
                prev_vol = 0 if (shift & 1) else 15
                expected_events = []
                for step in range(1, 21):
                    shift = _lfsr_step(shift, mode=False)
                    vol = 0 if (shift & 1) else 15
                    if vol != prev_vol:
                        expected_events.append((4096 + step * period, vol))
                        prev_vol = vol
                got_events = [(cyc, lv[3]) for cyc, lv in events]
                self.assertEqual(got_events, expected_events)

    def _check_dmc_table(self, table, pal):
        # Verify every DMC rate index $0..$F shifts sample bits at the exact
        # CPU-cycle period listed on https://www.nesdev.org/wiki/APU_DMC.
        for idx, period in enumerate(table):
            with self.subTest(index=idx, period=period):
                cmds = [
                    TO_FIRST_DMC_TICK,
                    "w 4011 40",  # output_level = 64
                    f"w 4010 {idx:02X}",
                    "w 4012 00",
                    "w 4013 00",  # 1-byte sample
                    "w 4015 10",
                    "supply 55",
                    f"trace {17 * period}",
                ]
                out = _run_apu(cmds, pal=pal)
                events = _parse_trace(out)
                levels = [lv[4] for _, lv in events]
                self.assertEqual(levels, [66, 64, 66, 64, 66, 64, 66, 64])
                for i in range(1, len(events)):
                    self.assertEqual(events[i][0] - events[i - 1][0], period)

    def test_noise_period_table_pal_all_16(self):
        self._check_noise_table(NOISE_PERIOD_PAL, pal=True)

    def test_noise_period_table_ntsc_all_16(self):
        self._check_noise_table(NOISE_PERIOD_NTSC, pal=False)

    def test_dmc_rate_table_pal_all_16(self):
        self._check_dmc_table(DMC_RATE_PAL, pal=True)

    def test_dmc_rate_table_ntsc_all_16(self):
        self._check_dmc_table(DMC_RATE_NTSC, pal=False)


class FrameCounterResetDelayPinTests(unittest.TestCase):
    def _check_5step_wrap(self, pal, q5, wrap):
        # https://www.nesdev.org/wiki/APU_Frame_Counter
        # After a full 5-step sequence wraps at `wrap` (37282 NTSC / 41566 PAL),
        # load length=2 right before the wrap and verify the second sequence's
        # half-frame tick expires it on exact cycle `wrap + q5` (not ±1 or ±2).
        cmds = [
            "w 4017 80",
            "c 3",              # enter 5-step mode at cycle 0
            "w 4015 01",
            "w 4000 10",        # halt=0
            f"c {q5}",          # first sequence q5 just fired
            "w 4003 18",        # reload length=2 (flushed on next cycle)
            f"c {wrap - q5}",   # reach wrap boundary (cycle -> 0)
            f"c {q5 - 1}",      # 1 cycle before 2nd q5 (length 1)
            "r",
            "c 1",              # exact 2nd q5 (length 1 -> 0)
            "r",
        ]
        out = _run_apu(cmds, pal=pal)
        self.assertEqual(out[0], "01")
        self.assertEqual(out[1], "00")

    def test_ntsc_5step_wrap_at_37282(self):
        self._check_5step_wrap(pal=False, q5=37281, wrap=37282)

    def test_pal_5step_wrap_at_41566(self):
        self._check_5step_wrap(pal=True, q5=41565, wrap=41566)

    def test_frame_counter_reset_delay_both_parities(self):
        # https://www.nesdev.org/wiki/APU_Frame_Counter
        # On reset in 5-step mode, the pending rewrite takes effect 3 CPU cycles
        # later on even parity and 4 CPU cycles later on odd parity, and one cycle before
        # that come the quarter and half frame clocks that load pulse1's envelope to 15.
        for extra_cyc, expected_delay in ((1, 3), (0, 4)):
            with self.subTest(parity="even" if expected_delay == 3 else "odd"):
                cmds = [
                    "w 4017 80",
                    "c 3",  # enter 5-step mode (now odd parity)
                ]
                if extra_cyc:
                    cmds.append(f"c {extra_cyc}")  # advance to even parity
                cmds.extend([
                    "reset",
                    "w 4015 01",
                    "w 4000 80",  # duty 2 (step 1 = 1 after first odd-cycle tick), const=0
                    "w 4001 08",  # sweep negate=1
                    "w 4002 FF",
                    "w 4003 0F",  # start=1, length=254
                    f"c {expected_delay - 2}",
                    "lv",
                    "c 1",
                    "lv",
                ])
                out = _run_apu(cmds)
                self.assertEqual(_pulse1(out[0]), 0)
                self.assertEqual(_pulse1(out[1]), 15)


if __name__ == "__main__":
    unittest.main()
