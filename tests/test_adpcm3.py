"""Three-bit speech on Nanjing / Taikee boards. Synthetic data only.
https://www.nesdev.org/wiki/INES_Mapper_163
https://www.nesdev.org/wiki/NES_2.0_Mapper_419
https://www.nesdev.org/wiki/Clock_rate
"""
import math
import random
import struct
import subprocess
from fractions import Fraction
from pathlib import Path

from cart_helpers import BoardCase, nes2
from harness import RATNES, ratnes
from test_cart_pins import BusProbe
from test_board_exp_onebus import image as onebus, writes, PAGES

PORTS = {163: ("5000", "5200"), 419: ("410F", "4016")}
CPUS = {0: Fraction(236250000, 11 * 12), 1: Fraction(212813700, 8 * 16),
        3: Fraction(212813700, 8 * 15)}
HZ = Fraction(45000000, 11)
DELTAS = (
    (0, 1, 3, 4), (1, 3, 5, 7), (1, 3, 5, 7), (1, 3, 6, 8),
    (1, 4, 7, 10), (1, 4, 8, 11), (2, 6, 10, 14), (2, 6, 11, 15),
    (2, 7, 13, 18), (3, 9, 16, 22), (3, 10, 18, 25), (4, 12, 21, 29),
    (5, 15, 25, 35), (5, 16, 28, 39), (6, 19, 32, 45), (7, 22, 38, 53),
    (8, 25, 43, 60), (10, 30, 51, 71), (11, 34, 58, 81), (13, 40, 68, 95),
    (15, 46, 78, 109),
)


def frame(codes):
    assert len(codes) == 21
    return sum(c << (3 * i) for i, c in enumerate(codes)).to_bytes(8, "little")


def signal(frames):
    """Consume whole little-endian integers, tracking signed output."""
    predictor = index = 0
    size = len(frames)
    for (bits,) in struct.iter_unpack("<Q", frames):
        for i in range(21):
            if i == 20:
                size -= 8
            if bits >> 63:
                yield 128, index, size
                continue
            code = (bits >> (i * 3)) % 8
            step = DELTAS[index][code % 4]
            predictor = min(127, max(-128, predictor + (-step if code >= 4 else step)))
            index = min(20, max(0, index + (-1, -1, 2, 4)[code % 4]))
            yield predictor + 128, index, size


def fixture():
    r = random.Random(163419)
    voice = frame([3] * 7 + [7] * 7 + [0] * 7)
    voice += b"\xff" * 8  # Lower bits must all be ignored.
    voice += frame([1, 5, 6, 2, 3, 7, 4] * 3)
    voice += b"".join(frame([r.randrange(8) for _ in range(21)]) for _ in range(9))
    assert b"\x55\xaa" not in voice
    return voice


def cart(mapper, timing=0, body=b""):
    # The data nibbles on 163 also change PRG pages. Populate each identically.
    end = 0xE000 + len(body)
    code = body + bytes((0x4C, end & 255, end >> 8))
    page = code.ljust(8192 - 6, b"\xea") + b"\x00\xe0" * 3
    return nes2(page * 64, mapper=mapper, submapper=int(mapper == 163), timing=timing,
                chr_ram_shift=7, prg_ram_shift=7)


def send(mapper, stream):
    data, clk = PORTS[mapper]
    return [f"w {data} {b >> 4:02X};w {clk} 04;w {data} {b & 15:02X};w {clk} 00" for b in stream]


def load(mapper, period, mode=4, stream=None):
    if stream is None:
        stream = fixture()
    setup = ["w 410D 30"] if mapper == 419 else []
    return setup + send(mapper, bytes([3, period & 255, period >> 8, mode]) + stream)


class ThreeBit(BoardCase):
    def sounds(self, image, commands):
        raw = self.run_cmds(image, commands)
        self.assertEqual(raw[::4], ["adpcm3"] * (len(raw) // 4))
        return [tuple(map(int, raw[i+1:i+4])) for i in range(0, len(raw), 4)]

    def test_each_sample_and_preceding_cycle(self):
        stream = fixture()
        for mapper in PORTS:
            for timing, clock in CPUS.items():
                with self.subTest(mapper=mapper, region=timing):
                    period = 497
                    cmds = load(mapper, period)
                    prev, want, last = (128, 0, 96), [], 0
                    for i, sample in enumerate(signal(stream), 1):
                        cycle = math.ceil(i * period * clock / HZ)
                        cmds += [f"clk {cycle-last-1}", "snd", "clk 1", "snd"]
                        want.extend((prev, sample))
                        prev, last = sample, cycle
                    cmds += ["clk 300", "snd"]
                    self.assertEqual(self.sounds(cart(mapper, timing), cmds), want + [(128, prev[1], 0)])

    def test_short_period_including_multiple_samples_in_one_cpu_cycle(self):
        expected = list(signal(fixture()))
        for divider in (0, 1, 2, 3, 257):
            cmds = load(163, divider)
            cmds += ["clk 1", "snd"] * 90
            want = []
            for n in range(1, 91):
                i = n * 16 // (7 * max(divider, 1))
                want.append(expected[i-1] if i else (128, 0, 96))
            self.assertEqual(self.sounds(cart(163), cmds), want)

    def test_command_four_replaces_queue_then_seven_aborts(self):
        # 04 consumes all 96 bytes, including bytes that happen to be commands.
        for mapper in PORTS:
            commands = load(mapper, 512) + ["clk 224", "snd"]
            commands += send(mapper, [4, 7, 6, 3, 4]) + ["clk 500", "snd"]
            commands += send(mapper, bytes(92)) + ["clk 224", "snd"]
            commands += send(mapper, [7]) + ["snd"]
            self.assertEqual(self.sounds(cart(mapper), commands),
                             [(132, 4, 96), (128, 0, 4), (124, 4, 96), (128, 0, 0)])

    def test_reset_in_data_and_equal_first_sample_for_fill_or_stream(self):
        # $55 $AA must cancel an incomplete $06 as well. The first low
        # three bits 011 raise the predictor by four at step zero.
        data = bytes([3]) + bytes(95)
        for mapper in PORTS:
            for prefix in (b"\x04", b"\x06", b"\x06\x55\xaa\x06"):
                with self.subTest(mapper=mapper, prefix=prefix):
                    cmds = ["w 410D 30"] if mapper == 419 else []
                    cmds += send(mapper, prefix + data) + ["clk 224", "snd"]
                    self.assertEqual(self.sounds(cart(mapper), cmds), [(132, 4, 96)])

    def test_escape_pair_cancels_a_partly_loaded_message(self):
        cmds = load(419, 7, 4, bytes(31) + b"\x55\xaa") + ["snd"]
        cmds += send(419, b"\x04" + fixture()) + ["clk 223", "snd", "clk 1", "snd"]
        cmds += ["rst 0", "snd", "clk 224", "snd"]
        self.assertEqual(self.sounds(cart(419), cmds),
                         [(128, 0, 0), (128, 0, 96), (132, 4, 96), (128, 0, 0), (128, 0, 0)])

    def test_handshake_hold_and_wrapping_refill(self):
        # After 7168 CPU clocks the hold expires. Two frames are consumed
        # at 9408 clocks. Issue 06, then refill the two vacated slots.
        stream = fixture()
        cmds = load(163, 512, 6) + ["w 5000 00", "w 5200 04", "r 5500",
                                     "clk 7167", "r 5500", "clk 1", "r 5500",
                                     "clk 2240", "w 5000 06", "w 5200 00", "r 5500"]
        cmds += send(163, stream[:16]) + ["snd", f"clk {10*21*224 + 224}", "snd"]
        first = list(signal(stream))[41]
        after = list(signal(stream + stream[:16]))[252]
        out = self.run_cmds(cart(163), cmds)
        self.assertEqual(out[:4], ["00", "00", "04", "00"])
        self.assertEqual(out[4:], ["adpcm3", str(first[0]), str(first[1]), "96",
                                   "adpcm3", str(after[0]), str(after[1]), "16"])

    def test_gpio_direction_and_nibble_edges(self):
        ask = send(419, [6])
        cmds = ask + ["r 410F", "w 410D 30", "w 410F 00", "w 4016 04", "r 410F",
                      "w 410F 0F", "w 4016 04", "w 410F 06", "w 4016 00", "r 410F"]
        cmds += send(419, bytes(88)) + ["r 410F"] + send(419, bytes(8)) + ["r 410F"]
        self.assertEqual(self.run_cmds(cart(419), cmds), ["20", "30", "00", "00", "20"])

    def test_onebus_register_permutations(self):
        for sub in range(10):
            cmds = writes("4107=22 4108=19 2012=23 2016=57 8000=07 8001=13")
            cmds += PAGES + ["pr 0000", "pr 1000", "pr 1400"]
            with self.subTest(submapper=sub):
                self.assertEqual(self.run_cmds(onebus(419, sub), cmds),
                                 self.run_cmds(onebus(256, sub), cmds))


class GamePins(BusProbe):
    def test_cpu_reads_ack_and_ready_while_other_pins_float(self):
        code = bytes.fromhex("AD0055 8500 A904 8D0052 AD0055 8501 A900 8D0052 AD0055 8502")
        self.assertEqual(self.sample(cart(163, body=code), 3), [0x51, 0x55, 0x51])
        code = bytes.fromhex("A930 8D0D41 A900 8D0F41 AD1740 2918 8500 A904 8D1640 "
                             "AD1740 2918 8501 AD0F41 8502 A906 8D0F41 A900 8D1640 "
                             "AD1740 2918 8503 AD0F41 8504")
        self.assertEqual(self.sample(cart(419, body=code), 5), [8, 0, 0x71, 24, 0x41])


class ActiveQueue(BoardCase):
    def test_save_restore_in_a_frame(self):
        for mapper in PORTS:
            code = bytearray()
            for command in load(mapper, 512):
                for w in command.split(";"):
                    _, addr, byte = w.split()
                    code.extend((0xA9, int(byte, 16), 0x8D, int(addr[2:], 16), int(addr[:2], 16)))
            path = Path(self.rom(cart(mapper, body=bytes(code))))
            state, sound = path.with_suffix(".state"), path.with_suffix(".wav")
            again = path.with_suffix(".again")
            snapshots = []
            for extra in ([], ["--coverage", path.with_suffix(".log")]):
                done = ratnes("run", path, "--frames", 1, "--save-state", state,
                              "--sound-filter", "none", "--wav", sound, *extra)
                self.assertEqual(done.returncode, 0, done.stderr)
                snapshots.append((state.read_bytes(), sound.read_bytes()))
            self.assertEqual(snapshots[0], snapshots[1])
            self.assertGreater(len(set(struct.iter_unpack("<h", snapshots[0][1][44:]))), 16)
            proc = subprocess.run([RATNES, "pipe", path], text=True, capture_output=True,
                                  input=f"load {state}\nsave {again}\nquit\n", timeout=30)
            self.assertIn("ok loaded", proc.stdout, proc.stderr)
            self.assertEqual(state.read_bytes(), again.read_bytes())
