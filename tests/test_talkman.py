"""Rinco Talkman FIFO, OKI ADPCM and the D6 driver at $5001.

https://www.nesdev.org/wiki/NES_2.0_Mapper_594
https://rocelec.widen.net/content/fpsxe16aba/original/AMDIS02260-1.pdf?u=5oefqw&download=true#page=7
https://datasheet.datasheetarchive.com/originals/library/Datasheet-027/DSA00482771.pdf#page=7
"""
import math
import struct
import subprocess

from cart_helpers import BoardCase
from harness import RATNES, ratnes
from test_cart_pins import BusProbe, cartridge


def edge(n, mode=3):
    """CPU cycle of the nth VCK edge, counting from $5001."""
    rate = 4000 << mode
    return (n * 1789773 + rate - 1) // rate


def decode(codes, rate=3):
    """Signed predictor, exact rational powers and independent bit weights."""
    signal, index = 0, 0
    for code in codes:
        size = 16 * 11 ** index // 10 ** index
        change = size // 8
        for bit in range(3):
            if code & (1 << bit):
                change += size >> (2 - bit)
        signal = min(2047, max(-2048, signal + (-change if code & 8 else change)))
        index = min(48, max(0, index + (-1, -1, -1, -1, 2, 4, 6, 8)[code % 8]))
        yield f"msm6585 {signal + 2048} {index} {rate}"


def pairs(data, low=False):
    for byte in data:
        pair = (byte // 16, byte % 16)
        yield from reversed(pair) if low else pair


def push(data):
    return [f"w 5FFE {v:02X}" for v in data]


def filtered(mode, data, cycles):
    """Direct-form floating-point reference for the host's fixed-point integrators."""
    # STA $5001 is the 13th cycle, including the 7 reset cycles.
    dac = [0.0] * cycles
    for i, reading in enumerate(decode(pairs(data)), 1):
        start = 12 + edge(i, mode) - 1
        signal = int(reading.split()[1]) - 2048
        dac[start:] = [signal * 0.149375 / 4095] * (cycles - start)
    g = math.tan(math.pi * (1600 << mode) / 1789773)
    for k in range(4):
        if k == 0:
            norm = 1 + g
            b0, b1, b2 = g / norm, g / norm, 0
            a1, a2 = (g - 1) / norm, 0
        else:
            t = 2 * g * math.cos(math.pi * k / 7)
            norm = 1 + t + g*g
            b0, b1, b2 = g*g / norm, 2*g*g / norm, g*g / norm
            a1, a2 = 2 * (g*g - 1) / norm, (1 - t + g*g) / norm
        x1 = x2 = y1 = y2 = 0
        for i, x in enumerate(dac):
            y = b0*x + b1*x1 + b2*x2 - a1*y1 - a2*y2
            x1, x2, y1, y2 = x, x1, y, y1
            dac[i] = y
    previous = 0
    idle_triangle = 159.79 / (8227 / 15 + 100)
    for n in range(1, cycles * 48000 * 11 // 19687500 + 1):
        end = math.ceil(n * 19687500 / (11 * 48000))
        yield int(32767 * (idle_triangle + sum(dac[previous:end]) / (end - previous)))
        previous = end


class Talkman(BoardCase):
    image = cartridge(594, b"", False)

    def read(self, commands):
        return self.run_cmds(self.image, commands)

    def samples(self, commands, wanted):
        got = self.read(commands)
        self.assertEqual(len(got), 4 * len(wanted))
        for n, sample in enumerate(wanted):
            self.assertEqual(" ".join(got[4*n:4*n+4]), sample, n)

    def test_half_flag_and_fifo_reset(self):
        for flags, n in [(0, 512), (1, 513), (2, 512), (3, 513)]:
            start = [f"talkman {flags:02X}", "w 5001 C0"] + push([0x18] * (n - 1))
            got = self.read(start + ["r 5001", "w 5000 27", "r 5001", f"clk {edge(2) - 1}",
                                     "r 5FFF", "clk 1", "r 5FFF", "w 5000 90", "r 5001",
                                     "w 5FFF FF", "r 5001", "r 5000"])
            self.assertEqual(got, ["50", "10", "1F", "5F", "10", "50", "--"], flags)

    def test_all_rates_and_nibble_orders(self):
        data = bytes.fromhex("17 8B C0 43 2A 95 ED F6")
        for rate in range(4):
            for flags in (0, 2):
                with self.subTest(mode=rate, flags=flags):
                    commands = [f"talkman {flags:02X}", f"w 5FFF {rate * 64 + 63:02X}"] + push(data)
                    wanted = [f"msm6585 2048 0 {rate}"]
                    commands.append("snd")
                    for i, sample in enumerate(decode(pairs(data, flags), rate), 1):
                        commands += [f"clk {edge(i, rate) - edge(i - 1, rate) - 1}", "snd", "clk 1", "snd"]
                        wanted.extend([wanted[-1], sample])
                    # Empty. No synthetic zero code, which would move the predictor.
                    commands += ["clk 5000", "snd"]
                    self.samples(commands, wanted + [wanted[-1]])

    def test_every_step_and_code(self):
        codes, seen = [], set()
        index = 0

        def emit(code):
            nonlocal index
            codes.append(code)
            seen.add((index, code))
            jump = (code % 8 - 3) * 2
            index = min(48, max(0, index + (jump if jump > 0 else -1)))

        for target in range(49):
            for code in range(16):
                if (target, code) in seen:
                    continue
                while index < target:
                    emit(7)
                while index > target:
                    emit(0)
                emit(code)
        self.assertEqual(len(seen), 49 * 16)
        if len(codes) % 2:
            emit(0)
        wanted = list(decode(codes))
        self.assertTrue(any(x.startswith("msm6585 4095 ") for x in wanted))
        self.assertTrue(any(x.startswith("msm6585 0 ") for x in wanted))
        commands = ["w 5001 C0"]
        for i in range(0, len(codes), 2):
            commands.append(f"w 5000 {codes[i]:X}{codes[i+1]:X}")
            for n in (i, i+1):
                commands.extend((f"clk {edge(n+1) - edge(n)}", "snd"))
        self.samples(commands, wanted)

    def test_full_overrun_and_both_pointer_wraps(self):
        # With only two 10-bit pointers, equal can mean full or empty.
        # The 1025th write must leave the first byte intact.
        data = [(i * 157 + 0xAD) & 255 for i in range(2048)]
        commands = ["w 5001 C0"] + push(data[:1024] + [0xBE])
        for i in range(4096):
            commands.extend((f"clk {edge(i+1) - edge(i)}", "snd"))
            if i % 2 and i < 2048:
                commands.extend(push([data[1024 + i // 2], 0x00]))
        self.samples(commands, list(decode(pairs(data))))

    def test_reset_between_nibbles(self):
        commands = ["w 5001 C0", "w 5000 7F", "w 5000 FF", f"clk {edge(1)}", "snd",
                    "w 5001 40", "w 5000 2B", f"clk {edge(1, 1)}", "snd",
                    f"clk {edge(2, 1) - edge(1, 1)}", "snd", "clk 5000", "snd"]
        wanted = list(decode([7, 2, 11], 1))
        self.samples(commands, ["msm6585 2078 8 3", *wanted[1:], wanted[-1]])

    def test_other_boards(self):
        # Only Talkman's copy of register 4 selects the FIFO wiring.
        for m in (292, 406, 451):
            got = self.run_cmds(cartridge(m, b"", False), ["talkman 01", "snd"])
            self.assertEqual(got, ["err", "silent", "0", "0", "0"])


class TalkmanCPU(BusProbe):
    def test_indexed_reads(self):
        # LDA $4FFF,X crosses a page via $4F01. The operand high byte
        # would be $50 in a direct read of $5001. Only D6 is driven.
        reads = bytes.fromhex("A2 02 BD FF 4F 85 00 AD 01 50 85 01")
        body = reads + bytes.fromhex("A9 00 8D 01 50") + bytes.fromhex("8D 00 50") * 530
        body += bytes.fromhex("BD FF 4F 85 02 AD 01 50 85 03")
        self.assertEqual(self.sample(cartridge(594, body, False), 4), [0x4F, 0x50, 0x0F, 0x10])

    def test_cli_threshold(self):
        # 512 four-cycle stores release two bytes at 4 kHz.
        body = bytes.fromhex("A9 00 8D 01 50") + bytes.fromhex("8D 00 50") * 514
        image = cartridge(594, body + bytes.fromhex("AD 01 50 85 00"), False)
        for name, want in [("talkman-low", 0x10), ("am7202a", 0x50), ("am7202a-low", 0x50)]:
            self.assertEqual(self.sample(image, 1, "--board-revision", name), [want], name)

    def test_same_console_and_sound(self):
        body = bytes.fromhex("A9 C0 8D 01 50 A2 00 8A 8D 00 50 E8 D0 F9")
        self.path.write_bytes(cartridge(594, body, False))
        state = self.path.with_suffix(".sav")
        wav = self.path.with_suffix(".wav")
        reload = self.path.with_suffix(".again")
        snapshots = []
        for more in ([], ["--coverage", self.path.with_suffix(".log")]):
            result = ratnes("run", self.path, "--frames", 1, "--save-state", state, "--wav", wav, *more)
            self.assertEqual(result.returncode, 0, result.stderr)
            snapshots.append((state.read_bytes(), wav.read_bytes()))
        self.assertEqual(snapshots[0], snapshots[1])
        pcm = [s for s, in struct.iter_unpack("<h", snapshots[0][1][44:])]
        self.assertGreater(len(set(pcm)), 100)
        result = subprocess.run([RATNES, "pipe", self.path], text=True, capture_output=True,
                                input=f"load {state}\nsave {reload}\nquit\n", timeout=30)
        self.assertIn("ok loaded", result.stdout, result.stderr)
        self.assertEqual(reload.read_bytes(), snapshots[0][0])

    def test_dac_and_low_pass_filter(self):
        data = bytes.fromhex("77 77 77 77 FF FF FF FF")
        wav = self.path.with_suffix(".wav")
        for mode in range(4):
            body = bytes.fromhex(f"A9 {mode * 64:02X} 8D 01 50")
            for v in data:
                body += bytes.fromhex(f"A9 {v:02X} 8D 00 50")
            self.path.write_bytes(cartridge(594, body, False))
            result = ratnes("run", self.path, "--cycles", 12000, "--wav", wav, "--sound-filter", "none")
            self.assertEqual(result.returncode, 0, result.stderr)
            pcm = [s for s, in struct.iter_unpack("<h", wav.read_bytes()[44:])]
            expected = list(filtered(mode, data, 12000))
            self.assertEqual(len(pcm), len(expected))
            for i, (x, y) in enumerate(zip(pcm, expected)):
                self.assertAlmostEqual(x, y, delta=2, msg=(mode, i))
