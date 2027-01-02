"""Letterless 2A03 and clone audio circuits, including optimized playback.

https://www.nesdev.org/wiki/CPU_variants
https://www.nesdev.org/wiki/CPU_power_up_state
https://www.nesdev.org/wiki/APU_Noise
https://www.nesdev.org/wiki/APU_Frame_Counter
https://www.nesdev.org/wiki/APU_Pulse
"""
import hashlib
import itertools
import subprocess
import tempfile
import unittest
from pathlib import Path

from harness import APUCHECK, ratnes
from test_apu import FIRST_NOISE_SHIFT, ON, PULSE_DUTIES, lfsr_step, parse_levels
from test_host import spin
from test_pipe import PipeSession, make_rom


EARLY = "--early-noise"
KEEP = "--keep-frame-phase"
SWAP = "--swap-duty"
FLAGS = (EARLY, KEEP, SWAP)
PERIODS = (4, 8, 16, 32, 64, 96, 128, 160, 202, 254, 380, 508, 762, 1016, 2034, 2046)


def apu(script, *args):
    result = subprocess.run([APUCHECK, *args], text=True, capture_output=True,
                            input="\n".join(script) + "\n", timeout=20)
    if result.returncode:
        raise AssertionError(result.stderr)
    return result.stdout.splitlines()


class Revisions(unittest.TestCase):
    def test_original_period_table_and_first_two_shifts(self):
        # 0002 distinguishes bit 1 from bit 6 on the very first shift.
        for i, period in enumerate(PERIODS):
            for mode in (0, 0x80):
                with self.subTest(rate=i, mode=mode):
                    t = period // 2 - 1
                    script = [f"w 400E {i | mode:02X}", "noise 0002",
                              f"c {FIRST_NOISE_SHIFT - 1}", "lfsr", "c 1", "lfsr",
                              f"c {period - 1}", "lfsr", "c 1", "lfsr"]
                    self.assertEqual(apu(script, EARLY), [
                        f"0002 0 {period}", f"4001 {t} {period}",
                        f"4001 0 {period}", f"6000 {t} {period}"])
        self.assertEqual(apu(["w 400E 8F", "noise 0002", f"c {FIRST_NOISE_SHIFT}", "lfsr"]),
                         ["0001 2033 4068"])

    def test_noise_waveform_ignores_periodic_mode_and_retains_phase_on_reset(self):
        commands = ["w 4015 08", ON, "w 400C 3F", "w 400E 8F", "w 400F 08",
                    f"c {FIRST_NOISE_SHIFT - 1}"] + ["lv", "c 2046"] * 48
        values = apu(commands + ["lfsr", "reset", "lfsr"], EARLY)
        shift = 0x4000
        for line in values[:48]:
            self.assertEqual(parse_levels(line)[3], 0 if shift & 1 else 15)
            shift = lfsr_step(shift, False)
        self.assertEqual([int(v.split()[0], 16) for v in values[48:]], [shift, shift])

    def test_frame_counter_resumes_on_either_parity(self):
        # Set a known origin with a $4017 write, then reset before the
        # frame IRQ. Check both the internal phase and observable $4015.
        for elapsed in (19988, 19989):
            with self.subTest(elapsed=elapsed):
                script = ["w 4017 00", "c 3", f"c {elapsed}", "phase", "reset", "phase",
                          f"c {29827 - elapsed}", "irq", "c 1", "irq", "r"]
                self.assertEqual(apu(script, KEEP), [str(elapsed)] * 2 + ["0", "1", "40"])
                self.assertEqual(apu(script, EARLY)[-3:], ["0", "0", "00"])
                # A new $4017 write still starts a fresh sequence.
                restart = script[:6] + ["w 4017 00", f"c {4 - (elapsed & 1)}", "phase"]
                self.assertEqual(apu(restart, KEEP)[-1], "0")

    def test_clone_duty_mapping_on_both_pulses(self):
        for duty, source in enumerate((0, 2, 1, 3)):
            control = (duty << 6) | 0x3F
            script = ["w 4015 03", ON]
            for base in (0x4000, 0x4004):
                script += [f"w {base:04X} {control:02X}", f"w {base+2:04X} 08", f"w {base+3:04X} 08"]
            levels = apu(script + ["c 1", "lv"] + ["c 18", "lv"] * 7, SWAP)
            self.assertEqual([parse_levels(v)[:2] for v in levels], [(bit * 15,) * 2 for bit in PULSE_DUTIES[source]])

    def test_batch_audio_and_state_at_divider_boundaries(self):
        for wiring in itertools.product((False, True), repeat=3):
            flags = [f for f, enabled in zip(FLAGS, wiring) if enabled]
            with self.subTest(flags=flags):
                commands = ["w 4015 0B", ON, "w 4000 7C", "w 4002 18", "w 4003 08",
                            "w 4004 BF", "w 4006 47", "w 4007 08",
                            "w 400C 3F", "w 400E 8F", "w 400F 08", "w 4017 80"]
                counts = [0, 1, 4092, 1, 2045, 1, 30201, 65536]
                commands += [f"batch {n}" for n in counts]
                commands += ["reset", "w 400E 80", "batch 30001"]
                self.assertEqual(apu(commands, *flags), [f"ok {n}" for n in counts + [30001]])


class AudioHost(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.rom = Path(folder.name) / "noise.nes"
        code = bytearray.fromhex("78 A909 8D1540 A97F 8D0040 A950 8D0240 A908 8D0340 "
                                 "A93F 8D0C40 A980 8D0E40 A908 8D0F40")
        spin(code)
        self.rom.write_bytes(make_rom(code))

    def test_wav_and_pipe_audio(self):
        for flags in ((), (EARLY,), (SWAP,), FLAGS):
            p = PipeSession(str(self.rom), flags)
            self.addCleanup(p.close)
            path = self.rom.with_suffix(".wav")
            done = ratnes("run", self.rom, *flags, "--frames", 3, "--wav", path)
            self.assertEqual(done.returncode, 0, done.stderr)
            samples = b"".join(p.step()[3] for _ in range(3))
            pcm = path.read_bytes()[44:]
            self.assertEqual(len(samples), len(pcm))
            self.assertEqual(hashlib.sha256(samples).digest(), hashlib.sha256(pcm).digest())
            if not flags:
                original = samples
            else:
                self.assertNotEqual(samples, original)

    def test_snapshot_marks_each_configuration_and_rejects_reserved_bits(self):
        def start(*flags):
            p = PipeSession(str(self.rom), flags)
            self.addCleanup(p.close)
            return p, p.binary("snapshot 0")

        normal, base = start()
        seen = set()
        for flag in FLAGS:
            p, raw = start(flag)
            self.assertEqual(len(raw), len(base))
            changed = [i for i, (x, y) in enumerate(zip(base, raw)) if x != y]
            self.assertEqual(len(changed), 1)
            i = changed[0]
            seen.add(i)
            self.assertEqual(raw[i] ^ base[i], 1 if flag == SWAP else 128)
            path = self.rom.with_suffix(".state")
            path.write_bytes(raw)
            self.assertTrue(normal.cmd(f"load {path}").startswith("ok"))
            self.assertEqual(normal.binary("snapshot 1"), raw)
            bad = bytearray(raw)
            bad[i] |= 2
            path.write_bytes(bad)
            self.assertTrue(normal.cmd(f"load {path}").startswith("err"))
            self.assertEqual(normal.binary("snapshot 2"), raw)
            p.quit()
        self.assertEqual(len(seen), 3)

    def test_recording_refuses_audio_wiring(self):
        dest = self.rom.with_suffix(".rnm")
        for flag in FLAGS:
            for command, args in [("run", ["--cycles", 1]), ("pipe", [])]:
                result = ratnes(command, self.rom, *args, flag, "--record", dest)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(flag.encode(), result.stderr)
                self.assertFalse(dest.exists())
