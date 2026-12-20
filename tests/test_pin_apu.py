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
NOISE_PERIOD_PAL = [
    4, 8, 14, 30, 60, 88, 118, 148, 188, 236, 354, 472, 708, 944, 1890, 3778,
]

# https://www.nesdev.org/wiki/APU_DMC
DMC_RATE_PAL = [
    398, 354, 316, 298, 276, 236, 210, 198, 176, 148, 132, 118, 98, 78, 66, 50,
]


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
    def test_noise_period_table_pal_all_16(self):
        # Verify every PAL noise rate index $0..$F produces LFSR shifts at the
        # exact CPU-cycle period listed on https://www.nesdev.org/wiki/APU_Noise.
        # On each rate index, checking 20 full periods and also checking one
        # cycle before the first shift catches both -1 and +1 errors.
        for idx, period in enumerate(NOISE_PERIOD_PAL):
            with self.subTest(index=idx, period=period):
                cmds = [
                    "w 4015 08",
                    "w 400C 3F",  # halt=1, const=1, vol=15
                    f"w 400E {idx:02X}",
                    "w 400F 08",
                    "c 1",        # flush length; shifts LFSR once since timer starts at 0
                ]
                # Check just before each shift (period - 1) and right at each shift.
                # LFSR after 1 step from 1 is 0x4000 (bit 0 = 0 -> vol 15).
                # Step 15 -> first transition where bit 0 becomes 1? Simpler: check
                # exact transitions via trace over 20 * period cycles.
                cmds.append(f"trace {20 * period}")
                out = _run_apu(cmds, pal=True)
                events = _parse_trace(out)
                # Verify every observed transition aligns to an exact multiple of `period`
                # and matches the expected 15-bit LFSR sequence (mode 0).
                shift = _lfsr_step(1, mode=False)  # after initial `c 1`
                prev_vol = 0 if (shift & 1) else 15
                expected_events = []
                for step in range(1, 21):
                    shift = _lfsr_step(shift, mode=False)
                    vol = 0 if (shift & 1) else 15
                    if vol != prev_vol:
                        # Cycle count is 1 (initial `c 1`) + step * period
                        expected_events.append((1 + step * period, vol))
                        prev_vol = vol
                got_events = [(cyc, lv[3]) for cyc, lv in events]
                self.assertEqual(got_events, expected_events)

    def test_dmc_rate_table_pal_all_16(self):
        # Verify every PAL DMC rate index $0..$F shifts sample bits at the exact
        # CPU-cycle period listed on https://www.nesdev.org/wiki/APU_DMC.
        # Byte $55 alternates bits (1, 0, 1, 0, 1, 0, 1, 0) so every single
        # bit shift changes output_level by +/-2.
        for idx, period in enumerate(DMC_RATE_PAL):
            with self.subTest(index=idx, period=period):
                cmds = [
                    "w 4011 40",  # output_level = 64
                    f"w 4010 {idx:02X}",
                    "w 4012 00",
                    "w 4013 00",  # 1-byte sample
                    "w 4015 10",
                    "supply 55",
                    f"trace {17 * period}",
                ]
                out = _run_apu(cmds, pal=True)
                events = _parse_trace(out)
                levels = [lv[4] for _, lv in events]
                self.assertEqual(levels, [66, 64, 66, 64, 66, 64, 66, 64])
                for i in range(1, len(events)):
                    self.assertEqual(events[i][0] - events[i - 1][0], period)


class FrameCounterResetDelayPinTests(unittest.TestCase):
    def test_frame_counter_reset_delay_both_parities(self):
        # https://www.nesdev.org/wiki/APU_Frame_Counter
        # On reset in 5-step mode, the pending rewrite takes effect 3 CPU cycles
        # later on even parity and 4 CPU cycles later on odd parity, emitting an
        # immediate quarter+half frame clock that loads pulse1's envelope to 15.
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
                    f"c {expected_delay - 1}",
                    "lv",
                    "c 1",
                    "lv",
                ])
                out = _run_apu(cmds)
                self.assertEqual(_pulse1(out[0]), 0)
                self.assertEqual(_pulse1(out[1]), 15)


if __name__ == "__main__":
    unittest.main()
