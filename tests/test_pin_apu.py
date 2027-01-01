"""Synthetic tests pinning exact NESdev-specified APU table and reset values.

Complements tests/test_apu.py and docs/pinning.md for constants that no
hardware test ROM in the suite exercises:
- NOISE_PERIOD_PAL (all 16 entries): https://www.nesdev.org/wiki/APU_Noise
- DMC_RATE_PAL (all 16 entries): https://www.nesdev.org/wiki/APU_DMC
- what a reset leaves of the chip: https://www.nesdev.org/wiki/CPU_power_up_state
"""
import os
import subprocess
import tempfile
import unittest

from harness import APUCHECK, ines, ratnes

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

# A channel's bit of $4015 reaches the chip's latch with the next PUT cycle, and a load before that is lost
# (docs/pinning.md, "When a channel starts and stops"). Two cycles keep the APU's parity.
ON = "c 2"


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
                    "w 4015 08", ON,
                    "w 400C 3F",  # halt=1, const=1, vol=15
                    f"w 400E {idx:02X}",
                    "w 400F 08",
                    "c 4095",     # to the first shift, 2,048 APU cycles after power-on, and its way to the output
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
                        expected_events.append((4097 + step * period, vol))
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


class FrameCounterWrapPinTests(unittest.TestCase):
    def _check_5step_wrap(self, pal, q5, wrap):
        # https://www.nesdev.org/wiki/APU_Frame_Counter
        # After a full 5-step sequence wraps at `wrap` (37282 NTSC / 41566 PAL),
        # load length=2 right before the wrap and verify the second sequence's
        # half-frame tick expires it on exact cycle `wrap + q5` (not ±1 or ±2).
        cmds = [
            "w 4015 01", ON,
            "w 4017 80",
            "c 3",              # enter 5-step mode at cycle 0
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


class ResetTests(unittest.TestCase):
    """What a reset leaves of the sound chip, read off the 2A03's transistor netlist (docs/pinning.md, "What a reset
    leaves of the APU"). https://www.nesdev.org/wiki/CPU_power_up_state"""

    # The frame counter's place in the first cycle of the CPU's reset sequence, by whether that is a GET cycle.
    START = (-1, 2)
    # A length of 2, which the second half-frame clock ends.
    TWO = ["w 4015 01", ON, "w 4000 10", "w 4003 18"]

    def _ends_after(self, before, cycles):
        out = _run_apu(before + self.TWO + [f"c {cycles - 3}", "r", "c 1", "r"])
        self.assertEqual([int(x, 16) & 1 for x in out], [1, 0])

    def test_the_frame_counter_at_power_on(self):
        """The first cycle is a PUT cycle here."""
        self._ends_after([], 29829 - self.START[0])

    def test_the_frame_counter_starts_again(self):
        """The mode stays, and no clock comes with it, whatever the counter was doing."""
        for mode, second_half in (("00", 29829), ("80", 37281)):
            for cycles in (5000, 5001, 14910, 29826, 29827):
                with self.subTest(mode=mode, cycles=cycles):
                    before = [f"w 4017 {mode}", f"c {cycles}", "reset"]
                    self._ends_after(before, second_half - self.START[cycles & 1])

    def test_no_interrupt_is_left_over(self):
        """Neither one that was there nor one that was about to come, inhibited or not."""
        for control in ("00", "40"):
            for cycles in range(29822, 29836):
                with self.subTest(control=control, cycles=cycles):
                    out = _run_apu([f"w 4017 {control}", f"c {cycles}", "reset", "r", "c 5", "r", "c 5000", "r"])
                    self.assertEqual(out, ["00", "00", "00"])

    def test_the_pulses_periods_are_empty_and_their_settings_stay(self):
        for base, status in ((0x4000, 1), (0x4004, 2)):
            before = [f"w {base:04X} BF", f"w {base + 2:04X} FF", "reset", f"w 4015 {status:02X}", ON]
            for low, heard in (([], set()), ([f"w {base + 2:04X} FF"], {0, 15})):
                with self.subTest(channel=status, low=low):
                    out = _run_apu(before + low + [f"w {base + 3:04X} 08", "trace 5000"])
                    # A line for each change, so none from a channel that stays silent.
                    self.assertEqual({levels[status - 1] for _, levels in _parse_trace(out)}, heard)

    def test_the_triangles_period_is_empty_and_its_reload_value_stays(self):
        out = _run_apu(["w 4008 FF", "w 400A 80", "reset", "w 4015 04", ON, "w 400B 08", "c 7458", "lv", "c 1", "lv", "c 1", "lv"])
        steps = [int(line.split()[2]) for line in out]
        self.assertEqual([abs(a - b) for a, b in zip(steps, steps[1:])], [1, 1])

    def test_the_noise_goes_on_at_the_shortest_period(self):
        out = _run_apu(["w 400C 3F", "w 400E 0F", "reset", "w 4015 08", ON, "w 400F 08", "trace 5000"])
        self.assertEqual({levels[3] for _, levels in _parse_trace(out)}, {0, 15})


class FlagAfterResetTests(unittest.TestCase):
    """In which cycle after the first instruction's fetch a read of $4015 first sees the frame counter's interrupt flag.
    "An extra delay of 1-3 causes failure sometimes, 4 always": 29,819 to 29,822 on blargg's console, and those two
    on the 2A03's netlist, by the APU's phase.
    https://github.com/christopherpow/nes-test-roms/blob/master/blargg_apu_2005.07.30/source/09.reset_timing.asm"""

    @staticmethod
    def wait(cycles):
        code = b""
        while cycles >= 30:
            turns = min(255, (cycles - 12) // 5)
            code += bytes([0xA2, turns, 0xCA, 0xD0, 0xFD])  # LDX #turns; DEX; BNE
            cycles -= 1 + 5 * turns
        if cycles % 2:
            code += bytes([0xA5, 0x00])  # LDA $00
            cycles -= 3
        return code + b"\xEA" * (cycles // 2)

    def flags(self, cycle, *options, movie=None):
        """Bit 6 of $4015 in that cycle, for each time that the program started."""
        # The read is LDA $4015's fourth cycle. INC $10; LDX $10; STA $10,X; JMP to itself.
        code = self.wait(cycle - 3) + bytes([0xAD, 0x15, 0x40, 0xE6, 0x10, 0xA6, 0x10, 0x95, 0x10])
        end = 0xC000 + len(code)
        prg = bytearray(b"\xEA" * 0x4000)
        prg[:len(code) + 3] = code + bytes([0x4C, end & 255, end >> 8])
        prg[0x3FFA:] = bytes([0x00, 0xC0] * 3)
        with tempfile.TemporaryDirectory() as folder:
            rom = os.path.join(folder, "flag.nes")
            with open(rom, "wb") as f:
                f.write(ines(bytes(prg), bytes(8192)))
            if movie:
                path = os.path.join(folder, "reset.fm2")
                with open(path, "w") as f:
                    f.write("version 3\nport0 1\nport1 0\nport2 0\n" + "".join("|%d|........|||\n" % line for line in movie))
                options += ("--movie", path, "--force")
            else:
                options += ("--frames", 3)
            done = ratnes("run", rom, "--peek", "10,11,12", *options)
        self.assertEqual(done.returncode, 0, done.stderr)
        peeks = [line for line in done.stdout.decode().splitlines() if line.startswith("peek ")]
        count, *seen = [int(line.split("=")[1], 16) for line in peeks]
        return [flag & 0x40 for flag in seen[:count]]

    def test_at_power_on(self):
        for get_first, first in ((0, 29_822), (1, 29_819)):
            for cycle in range(29_816, 29_826):
                with self.subTest(get_first=get_first, cycle=cycle):
                    self.assertEqual(self.flags(cycle, "--power-on-get-first", get_first), [0x40 if cycle >= first else 0])

    def test_after_the_reset_button(self):
        """The button comes at both phases, as a frame has 29,780 or 29,781 cycles."""
        found = set()
        # The first line of such a movie has no frame here (crates/movie/src/fm2.rt), and the first run takes two.
        for wait in range(3, 9):
            movie = [0] * wait + [1] + [0] * 3
            seen = [self.flags(cycle, movie=movie)[1] for cycle in range(29_816, 29_826)]
            self.assertEqual(sorted(seen), seen)
            found.add(29_816 + seen.count(0))
        self.assertEqual(found, {29_819, 29_822})


if __name__ == "__main__":
    unittest.main()
