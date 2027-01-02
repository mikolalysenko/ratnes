"""Speech pins, message streams and cartridge state on Jaleco boards.

https://www.nesdev.org/wiki/INES_Mapper_018
https://www.nesdev.org/wiki/INES_Mapper_072
https://www.nesdev.org/wiki/INES_Mapper_086
https://www.nesdev.org/wiki/INES_Mapper_092
https://bitsavers.trailing-edge.com/components/nec/speech/uPD7755_uPD7756_Users_Manual.pdf
https://github.com/mamedev/mame/blob/master/src/devices/sound/upd7759.cpp
https://datasheet.octopart.com/UM5100-United-Microelectronics-Corp-datasheet-181464117.pdf
"""
import math
from pathlib import Path
import struct
import subprocess

from cart_helpers import BoardCase, nes2
from harness import RATNES, ratnes


def message(stream, track=0, size=32768, word=False, address=512):
    """The directory points one byte before the first header."""
    rom = bytearray(size)
    rom[:5] = bytes((track, 0x5A, 0xA5, 0x69, 0x55))
    offset = address // 2 if word else address
    struct.pack_into(">H", rom, 5 + 2 * track, offset)
    if address < size:
        rom[address] = 0xFF
        assert address + 1 + len(stream) <= size
        rom[address + 1:address + 1 + len(stream)] = stream
    return rom


def image(rom, mapper=86, sub=0, prg=None):
    if prg is None:
        prg = b"\xff" * 131072
    return nes2(prg, bytes(65536), mapper=mapper, submapper=sub, misc=rom)


def at(tick):
    """First CPU cycle at or after the given 640 kHz oscillator tick."""
    return (tick * 1789773 + 639999) // 640000


def play(config=2):
    return [f"upd7756 {config}", "w 7000 20", "clk 1", "w 7000 30"]


def readings(case, cart, cmds, chip="upd7756"):
    tokens = case.run_cmds(cart, cmds)
    case.assertEqual(len(tokens) % 4, 0)
    case.assertEqual(tokens[::4], [chip] * (len(tokens) // 4))
    return [tuple(map(int, tokens[i+1:i+4])) for i in range(0, len(tokens), 4)]


def transitions(case, cart, events, config=2):
    """Check the two CPU cycles bracketing each change in the DAC or BUSY pin."""
    cmds = play(config)
    expected = []
    last, previous = 1, (256, 1, 0)
    for tick, signed in events:
        new = (256, 0, 0) if signed is None else ((signed + 256) % 512, 1, 0)
        cmds += [f"clk {at(tick) - last - 1}", "snd", "clk 1", "snd"]
        expected += [previous, new]
        last, previous = at(tick), new
    case.assertEqual(readings(case, cart, cmds), expected)


class NecSpeech(BoardCase):
    def test_population(self):
        for m in (18, 72, 86, 92):
            for size in (0, 1, 12288, 32767, 32768, 32769):
                with self.subTest(mapper=m, size=size):
                    present = size == 32768 or (m == 18 and size == 12288)
                    expected = "upd7756 256 0 0" if present else "silent 0 0 0"
                    self.assertEqual(self.run_cmds(image(bytes(size), m), ["snd"]), expected.split())
        for m in (0, 70, 87, 140):
            self.assertEqual(self.run_cmds(image(bytes(32768), m), ["snd"]), "silent 0 0 0".split())

    def test_registers_and_aliases(self):
        for m, addr, value, track, size in (
            (86, 0x7000, 0x2F, 15, 32768), (86, 0xFFFF, 0xE9, 9, 32768),
            (72, 0x801F, 0x20, 31, 32768), (92, 0xFFFB, 0x20, 27, 32768),
            (18, 0xF003, 0xFE, 63, 32768), (18, 0xFFFF, 0x3A, 14, 12288),
        ):
            with self.subTest(mapper=m, addr=addr):
                cart = image(message([0x8F, 0, 0x70, 0], track, size), m)
                cmds = ["upd7756 02", f"w {addr:04X} {value:02X}", f"clk {at(1380)}", "snd"]
                self.assertEqual(readings(self, cart, cmds), [(266, 1, track)])

    def test_speech_uses_conflicted_control_bits(self):
        for m in (72, 92):
            prg = bytearray(b"\xff" * 131072)
            prg[0x1D] = 0xEF  # ROM pulls /START low, leaving /RESET high
            cart = image(message([0x8F, 0, 0x70, 0], 29), m, prg=prg)
            cmds = ["w 801C 30", "clk 10", "snd", "w 801D 30", "clk 1", "snd"]
            self.assertEqual(readings(self, cart, cmds), [(256, 0, 0), (256, 1, 29)])

    def test_irq_counts_during_speech(self):
        cart = image(message([0x7F]), 18)
        cmds = ["w E000 03;w F000 00;w F001 01", "w F003 02", "clk 3;irq;clk 1;irq;snd"]
        self.assertEqual(self.run_cmds(cart, cmds), "0 1 upd7756 256 1 0".split())

    def test_pointer_units_and_power_ramp(self):
        for word in (True, False):
            cart = image(message([0x50, 0xF7], word=word))
            for awake in (True, False):
                delay = 0 if awake else 29760
                events = [(1344 + delay, -10), (1344 + delay + 68, 9)]
                transitions(self, cart, events, int(word) + 2 * int(awake))

    def test_bad_directory_or_short_payload(self):
        for rom, start in ((message([0x41]), 0x21), (message([], address=0xFFFF), 0x20)):
            self.assertEqual(readings(self, image(rom), [f"w 7000 {start:02X}", "clk 1", "snd"]),
                             [(256, 0, 0)])
        rom = message([0x7F, 0x77], address=32765)
        transitions(self, image(rom), [(1344, 10), (1600, 29), (1856, None)])

    def test_repeat_odd_count_silence_and_end(self):
        # Repeat one nibble three times, ignoring each unused low nibble.
        stream = [0xC2, 0x8F, 0, 0x7F, 1, 0x8F, 1, 0xF7, 0]
        tick = 1308 + 36 + 72
        events = [(tick, 10), (tick + 136, 29), (tick + 272, 62), (tick + 336, 0)]
        tick += 336 + 2048 + 72
        events += [(tick, -10), (tick + 64, 9), (tick + 128, None)]
        transitions(self, image(message(stream)), events)

    def test_all_dividers_and_leading_zero(self):
        stream, events = [0], []
        tick = 1308 + 1024
        for div in range(1, 65):
            stream += [0x7F + div, 0, 0x20]
            tick += 72
            events.append((tick, div))
            tick += 4 * div
        transitions(self, image(message(stream + [0])), events + [(tick, None)])

    def test_fixed_length_and_clamped_step_index(self):
        # Codes 7 climb three rows each. Codes 0 take one row back down.
        changes = [10, 19, 33, 64, 117, 214, 214, 214, -214, -214, -214, -214]
        changes += [6, 4, 4, 3, 2, 2, 1, 1, 1] + [0] * (256 - 21)
        value, events = 0, []
        for i, delta in enumerate(changes):
            value += delta
            events.append((1344 + i * 64, value))
        stream = [0x4F] + [0x77] * 4 + [0xFF] * 2 + [0] * 122 + [0]
        transitions(self, image(message(stream)), events + [(1344 + 256 * 64, None)])

    def test_busy_start_retrigger_and_reset_window(self):
        cart = image(message([0x8F, 0, 0x70, 0], 1))
        cmds = ["upd7756 02", "w 7000 21", "clk 10", "w 7000 20", "clk 1", "snd",
                "w 7000 21", f"clk {at(1444) - 11}", "snd", "clk 1", "snd",
                "w 7000 10", "clk 33", "snd", "clk 1", "snd",
                "w 7000 21", "clk 23", "snd", "clk 1", "snd"]
        on, off = (256, 1, 1), (256, 0, 1)
        self.assertEqual(readings(self, cart, cmds), [on, off, on, on, off, off, on])


def cvsd(bits, cycles):
    """Envelope and leaky integrator in signed coordinates, periods in seconds."""
    dt = cycles / 1789773
    leak, decay = (round(65536 * math.exp(-dt / t)) for t in (0.001, 0.004))
    history, step, signal = "00", 85, 0
    for bit in bits:
        history = history[-2:] + bit
        signal = math.trunc((signal + (step if bit == "1" else -step)) * leak / 65536)
        signal = max(-32768, min(32767, signal))
        if history in ("111", "000"):
            step = 2243 - (2243 - step) * decay // 65536
        else:
            step = max(85, step * decay // 65536)
        yield signal + 32768


class BootlegSpeech(BoardCase):
    def test_cvsd_messages_rates_and_bias(self):
        for track, cycles in ((0, 88), (15, 176)):
            rom = bytearray(32768)
            seq = bytes.fromhex("ef 22 4b 10 00 ff") + bytes([255] * 26 + [0] * 26)
            rom[track * 2048:track * 2048 + len(seq)] = seq
            cmds = ["snd", f"w 5fff {cycles // 176 * 128:02x}", f"w 7fff {track + 32:02x}"]
            expected = [(32768, 0, 0)]
            for value in cvsd("".join(f"{b:08b}" for b in seq), cycles):
                cmds += ["clk 1", "snd", f"clk {cycles - 1}", "snd"]
                expected.extend([(value, 1, track)] * 2)
            self.assertEqual(readings(self, image(rom, sub=1), cmds, "um5100"), expected)

    def test_duration_restart_and_divider_latch(self):
        rom = bytes([0xff]) * 32768
        cmds = ["w 7000 10", "clk 1", "snd", "w 7000 00", "clk 1", "snd", "w 5000 80",
                "clk 87", "snd", "clk 1", "snd", "w 7000 21", "snd", "clk 1000000",
                "clk 1000000", f"clk {16384 * 176 - 2000000}", "snd", "clk 1", "snd"]
        v1 = next(cvsd("1", 88))
        v2 = math.trunc((v1 - 32768 + 85) * math.exp(-176 / 1789773 / 0.001)) + 32768
        # At the slow rate the integrator loses enough charge between
        # bits to reach a stable value below the positive supply rail.
        end = list(cvsd("1" * 16384, 176))[-1]
        self.assertEqual(readings(self, image(rom, sub=1), cmds, "um5100"),
                         [(32768, 0, 0), (v1, 1, 0), (v1, 1, 0), (v2, 1, 0),
                          (32768, 1, 1), (end, 1, 1), (32768, 0, 1)])


class VoiceState(BoardCase):
    def test_live_message_save_load_and_wave(self):
        for m, sub, addr, value in ((18, 0, 0xF003, 2), (86, 0, 0x7000, 32), (86, 1, 0x7000, 32)):
            with self.subTest(mapper=m, submapper=sub):
                # Run entirely in the fixed upper page. Loop after releasing START.
                prg = bytearray(b"\xff" * 131072)
                code = bytes([0xA9, value, 0x8D, addr & 255, addr >> 8,
                              0xA9, 0 if m == 18 else 48, 0x8D, addr & 255, addr >> 8,
                              0x4C, 0x0A, 0xE0])
                for bank in range(0, len(prg), 8192):
                    prg[bank:bank + len(code)] = code
                    prg[bank + 8192 - 6:bank + 8192] = b"\x00\xe0" * 3
                rom = bytes([0xF0]) * 32768 if sub else message([0x7F] + [0x7F] * 128 + [0], word=True)
                path = Path(self.rom(image(rom, m, sub, prg)))
                state, wav = path.with_suffix(".sav"), path.with_suffix(".wav")
                reload = path.with_suffix(".again")
                args = [] if sub else ["--board-revision", "upd7756-word-awake"]
                out = []
                for extra in ([], ["--coverage", path.with_suffix(".log")]):
                    done = ratnes("run", path, "--frames", 1, "--save-state", state, "--wav", wav,
                                  "--sound-filter", "none", *args, *extra)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    out.append((state.read_bytes(), wav.read_bytes()))
                self.assertEqual(out[0], out[1])
                samples = [x for x, in struct.iter_unpack("<h", out[0][1][44:])]
                self.assertGreater(len(set(samples)), 8)
                done = subprocess.run([RATNES, "pipe", path], text=True, capture_output=True,
                                      input=f"load {state}\nsave {reload}\nquit\n", timeout=30)
                self.assertIn("ok loaded", done.stdout, done.stderr)
                self.assertEqual(state.read_bytes(), reload.read_bytes())
