"""A 6502 writes the tape and reads it at known CPU cycles.

https://www.nesdev.org/wiki/Family_BASIC_Data_Recorder
http://cmpslv3.stars.ne.jp/Famic/Fcbio.png
https://hvc7.dev/notes/famicom-emulator-tape-formats.html
"""
import struct
import unittest
import wave

from harness import ratnes
from test_barcode import wait
from test_cart_pins import BusProbe, cartridge
from test_devices import store


CLOCKS = (("ntsc", 236250000, 132), ("pal", 212813700, 128), ("dendy", 212813700, 120))


def program(times):
    body = bytearray(store(4))
    now = 7 + 6
    for i, t in enumerate(times):
        wait(body, t - now - 3)
        body.extend([0xAD, 0x16, 0x40, 0x85, i])
        now = t + 4
    return cartridge(0, body, False)


def pack(bits, width):
    return b"".join(sum(b << i for i, b in enumerate(bits[base:base + width])).to_bytes(width // 8, "big")
                    for base in range(0, len(bits), width))


def chunk(name, payload):
    return name + struct.pack("<I", len(payload)) + payload + bytes(len(payload) % 2)


def waveform(levels, channels=1, width=2, hz=48000):
    stride = channels * width
    header = struct.pack("<HHIIHH", 1, channels, hz, hz * stride, stride, width * 8)
    samples = b"".join((n + (128 if width == 1 else 0)).to_bytes(width, "little", signed=width != 1)
                       for n in levels)
    return chunk(b"RIFF", b"WAVE" + chunk(b"JUNK", b"odd") + chunk(b"fmt ", header) + chunk(b"data", samples))


class Tape(BusProbe):
    def play(self, ext, data, times, *args):
        tape = self.path.with_suffix(ext)
        tape.write_bytes(data)
        got = self.sample(program(times), len(times), "--tape-in", tape, *args, cycles=times[-1] + 12)
        return [b >> 1 & 1 for b in got]

    def record(self, ext, body, cycles, *args):
        tape = self.path.with_suffix(ext)
        self.path.write_bytes(cartridge(0, body, False))
        run = ratnes("run", self.path, "--cycles", cycles, "--tape-out", tape, *args)
        self.assertEqual(run.returncode, 0, run.stderr)
        return tape.read_bytes()

    def test_matrix_and_tape(self):
        # A READ level on D1 and an F8 key on the other port. OUT0
        # holds row zero, OUT1 selects the column, OUT2 enables both.
        tape = self.path.with_suffix(".fbt")
        tape.write_bytes(b"\xff" * 8)
        body = bytearray()
        for pins in (1, 3, 5, 7, 4, 0, 2, 6):
            body.extend(store(pins))
            for port in (0x16, 0x17):
                body.extend([0xAD, port, 0x40, 0x85, len(body) // 15 * 2 + port - 0x16])
        rom = cartridge(0, body, False)
        for extra, matrix in (((), [30, 30, 30, 30]), (("--keyboard", "F8"), [28, 30, 30, 30]),
                              (("--tape-jack",), [0, 0, 0, 0])):
            got = self.sample(rom, 16, "--tape-in", tape, "--console", "famicom", *extra)
            self.assertEqual([b & 2 for b in got[::2]], [2] * 8 if "--tape-jack" in extra
                             else [0, 0, 2, 2, 2, 0, 0, 2])
            self.assertEqual([b & 30 for b in got[1::2]], [0, 0] + matrix[:3] + [0, 0, matrix[3]])

    def test_get_latch_at_every_cycle(self):
        # A PUT followed immediately by a GET write can suppress a
        # transition. INC $4016 writes its unmodified low bit first.
        body = store(5) + bytes.fromhex("EE 16 40") + b"".join(store(i) for i in range(8))
        for first in (0, 1):
            writes = {12: 5, 17: 0, 18: 1, **{24 + 6*i: i for i in range(8)}}
            bits = []
            latch = pins = 0
            for cycle in range(75):
                bits.append(pins & 1)
                latch = writes.get(cycle, latch)
                if (cycle + first) & 1:
                    pins = latch
            got = self.record(".fbt", body, 75, "--power-on-get-first", first, "--tape-period", 1)
            self.assertEqual(got, pack(bits, 8))

    def test_packed_tapes(self):
        bits = [int(b) for b in "10110101001110010011000101000111100011"]
        for ext, width in ((".fbt", 8), (".tape", 32)):
            header = b"" if width == 8 else struct.pack(">III", 65536, len(bits), 2)
            data = header + pack(bits, width)
            for offset in (-1, 0):
                times = [i * 88 + offset for i in range(1, len(bits) + 2)]
                expected = [(bits + [0, 0])[n // 88] for n in times]
                self.assertEqual(self.play(ext, data, times), expected)
            body = b"".join(store(b ^ 1) + b"\xea" * 41 for b in bits[1:])
            recorded = self.record(ext, body, len(bits) * 88, "--tape-invert")
            self.assertEqual(recorded, data)

    def test_nintaco_partial_word_and_idle(self):
        data = struct.pack(">IIII", 32, 3, 1, 0xFFFFFFFA)
        # Invert only valid samples. Neither word padding nor idle is audible.
        self.assertEqual(self.play(".tape", data, [24, 41, 81, 121, 181],
                                   "--tape-period", 40, "--tape-invert"), [1, 0, 1, 0, 0])

    def test_amplifier_does_not_pause_motor(self):
        tape = self.path.with_suffix(".fbt")
        tape.write_bytes(bytes([0b1010]))
        rom = cartridge(0, bytes(100 * [0xEA]) + store(4) + bytes.fromhex("AD 16 40 85 00"), False)
        self.assertEqual(self.sample(rom, 1, "--tape-in", tape, "--tape-period", 64)[0] & 2, 2)

    def test_hysteresis(self):
        data = bytes([128, 139, 140, 139, 117, 116, 117, 255, 0])
        times = [28 + (i * 236250000 // (32000 * 132)) for i in range(10)]
        for ext in (".tp", ".vtp"):
            self.assertEqual(self.play(ext, data, times), [0, 0, 1, 1, 1, 0, 0, 1, 0, 0])

    def test_wave_levels(self):
        for width in range(1, 5):
            for channels in (1, 2):
                levels = [-1, 1, 0, 2] if channels == 1 else [-1, -1, -1, 2, 1, -1, 1, 0]
                data = waveform(levels, channels, width)
                got = self.play(".wav", data, [20, 45, 81, 119, 159])
                self.assertEqual(got, [0, 1, 0, 1, 0], (width, channels))

    def test_fractional_time(self):
        bits = [i & 1 for i in range(201)]
        for region, hz, divisor in CLOCKS:
            for ext, rate, data in ((".tp", 32000, bytes(112 + b * 32 for b in bits)),
                                    (".wav", 44100, waveform(bits, hz=44100))):
                step = rate * divisor
                for offset in (-1, 0):
                    times = [(i * hz + step - 1) // step + offset for i in range(1, 201)]
                    got = self.play(ext, data, times, "--region", region)
                    self.assertEqual(got, bits[:-1] if offset < 0 else bits[1:], (ext, region, offset))

    def test_pcm_record_and_replay(self):
        body = store(1) + b"\xea" * 222 + store(0)
        for region, hz, divisor in CLOCKS:
            for ext, rate in ((".wav", 48000), (".tp", 32000), (".vtp", 32000)):
                step = rate * divisor
                times = [(i * hz + step - 1) // step for i in range(1, 31)]
                last = times[-1]
                data = self.record(ext, body, last + 1, "--region", region, "--power-on-get-first", "0")
                bits = [int(14 <= t < 464) for t in [0] + times]
                if ext == ".wav":
                    with wave.open(str(self.path.with_suffix(ext)), "rb") as source:
                        self.assertEqual(source.getparams()[:4], (1, 2, 48000, 31))
                        samples = source.readframes(31)
                        self.assertEqual(samples, struct.pack("<31h", *(b * 32768 - 16384 for b in bits)))
                else:
                    self.assertEqual(data, bytes(112 + b * 32 for b in bits))
                self.assertEqual(self.play(ext, data, times, "--region", region), bits[1:])

    def test_start_stop(self):
        data = self.record(".tape", store(1), 96000, "--tape-start", 1, "--tape-stop", 2)
        count = struct.unpack_from(">I", data, 4)[0]
        self.assertEqual(count, 339)
        self.assertEqual(data[12:], pack([1] * 339, 32))
        self.assertEqual(self.play(".fbt", b"\xff" * 128, [5000, 42000, 79000],
                                   "--tape-start", 1, "--tape-stop", 2), [0, 1, 0])

    def test_invalid_data_and_conflicts(self):
        self.path.write_bytes(cartridge(0, b"", False))
        wave_file = waveform([0, 1, 0])
        for ext, data in ((".tape", b""), (".tape", struct.pack(">III", 1, 1, 1)),
                          (".tape", struct.pack(">III", 32, 33, 2) + bytes(8)),
                          (".tape", struct.pack(">III", 0x80000000, 1, 1) + bytes(4)),
                          (".wav", wave_file[:-1]), (".wav", waveform([1], channels=2)),
                          (".wav", waveform([], channels=0)), (".wav", waveform([0], hz=0)),
                          (".wav", wave_file[:16] + b"\xff" * 4 + wave_file[20:])):
            tape = self.path.with_suffix(ext)
            tape.write_bytes(data)
            r = ratnes("run", self.path, "--cycles", 20, "--tape-in", tape)
            self.assertGreater(r.returncode, 0, (ext, r.stderr))
            self.assertIn(b"malformed tape", r.stderr)
        dest = self.path.with_suffix(".wav")
        dest.write_bytes(b"keep")
        for opts in (("--tape-in", dest), ("--keyboard", "none", "--tape-jack"),
                     ("--device", "tablet:none"), ("--wav", dest), ("--tape-period", 4),
                     ("--tape-start", 2, "--tape-stop", 2), ("--record", "x.rnm")):
            r = ratnes("run", self.path, "--cycles", 20, "--tape-out", dest, *opts)
            self.assertGreater(r.returncode, 0, opts)
            self.assertEqual(dest.read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
