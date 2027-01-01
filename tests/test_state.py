"""Tests for savestates, search keys, cheap forks, and MurmurHash3_x64_128.

Uses synthetic ROM images built in memory so no external ROM files are needed.
"""
import os
import struct
import subprocess
import sys
import tempfile
import time
import unittest

import harness

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tools.compare.subframe import bk2
from tools.sentar import game_lift
from tools.speedrun import snapshots


def statecheck(*args, timeout=120):
    return subprocess.run([harness.STATECHECK, *map(str, args)], capture_output=True, text=True, timeout=timeout)


def build_active_nrom():
    """An NROM-128 ROM that enables rendering, sprites, all APU channels,
    frame IRQ, NMI, and polls controller port $4016 into RAM."""
    prg = bytearray([0xEA] * 16384)
    chr_data = bytearray(8192)
    # Non-zero tile 1 in CHR so background and sprite rendering produce real pixels.
    for row in range(8):
        chr_data[16 + row] = 0xAA
        chr_data[16 + 8 + row] = 0x55

    code = bytearray()

    def emit(*bs):
        code.extend(bs)

    # Reset handler at $C000
    emit(0x78)                          # SEI
    emit(0xD8)                          # CLD
    emit(0xA2, 0xFF, 0x9A)              # LDX #$FF; TXS
    emit(0xA9, 0x00, 0x8D, 0x00, 0x20)  # PPUCTRL = 0
    emit(0x8D, 0x01, 0x20)              # PPUMASK = 0

    # Wait past PPU warm-up (2 vblanks)
    for _ in range(2):
        # BIT $2002; BPL -5
        emit(0x2C, 0x02, 0x20, 0x10, 0xFB)

    # Load palette RAM ($3F00..$3F1F)
    emit(0xA9, 0x3F, 0x8D, 0x06, 0x20)
    emit(0xA9, 0x00, 0x8D, 0x06, 0x20)
    for idx in range(16):
        emit(0xA9, (idx * 3 + 1) & 0x3F, 0x8D, 0x07, 0x20)

    # Write a few nametable tiles at $2021
    emit(0xA9, 0x20, 0x8D, 0x06, 0x20)
    emit(0xA9, 0x21, 0x8D, 0x06, 0x20)
    for _ in range(8):
        emit(0xA9, 0x01, 0x8D, 0x07, 0x20)

    # Populate page $0200 for OAM DMA (sprites 0..1)
    emit(0xA9, 0x20, 0x8D, 0x00, 0x02)  # sprite 0 Y
    emit(0xA9, 0x01, 0x8D, 0x01, 0x02)  # sprite 0 tile
    emit(0xA9, 0x00, 0x8D, 0x02, 0x02)  # sprite 0 attr
    emit(0xA9, 0x10, 0x8D, 0x03, 0x02)  # sprite 0 X
    emit(0xA9, 0x02, 0x8D, 0x14, 0x40)  # OAMDMA from $0200

    # Configure APU: all channels + 4-step frame IRQ enabled
    emit(0xA9, 0x00, 0x8D, 0x17, 0x40)  # $4017 = 4-step, IRQ enabled
    emit(0xA9, 0x1F, 0x8D, 0x15, 0x40)  # $4015 = enable all 5 channels
    emit(0xA9, 0x8F, 0x8D, 0x00, 0x40)  # Pulse 1 ctrl
    emit(0xA9, 0x89, 0x8D, 0x01, 0x40)  # Pulse 1 sweep
    emit(0xA9, 0x55, 0x8D, 0x02, 0x40)  # Pulse 1 timer lo
    emit(0xA9, 0x09, 0x8D, 0x03, 0x40)  # Pulse 1 length + hi
    emit(0xA9, 0x4F, 0x8D, 0x04, 0x40)  # Pulse 2 ctrl
    emit(0xA9, 0x91, 0x8D, 0x05, 0x40)  # Pulse 2 sweep
    emit(0xA9, 0x77, 0x8D, 0x06, 0x40)  # Pulse 2 timer lo
    emit(0xA9, 0x09, 0x8D, 0x07, 0x40)  # Pulse 2 length + hi
    emit(0xA9, 0x7F, 0x8D, 0x08, 0x40)  # Triangle linear
    emit(0xA9, 0x33, 0x8D, 0x0A, 0x40)  # Triangle timer lo
    emit(0xA9, 0x11, 0x8D, 0x0B, 0x40)  # Triangle length + hi
    emit(0xA9, 0x0F, 0x8D, 0x0C, 0x40)  # Noise env
    emit(0xA9, 0x04, 0x8D, 0x0E, 0x40)  # Noise period
    emit(0xA9, 0x10, 0x8D, 0x0F, 0x40)  # Noise length
    emit(0xA9, 0x42, 0x8D, 0x10, 0x40)  # DMC loop + rate
    emit(0xA9, 0x40, 0x8D, 0x11, 0x40)  # DMC level
    emit(0xA9, 0x00, 0x8D, 0x12, 0x40)  # DMC sample addr $C000
    emit(0xA9, 0x02, 0x8D, 0x13, 0x40)  # DMC length

    # Reset scroll, enable NMI + BG + sprites, enable IRQs
    emit(0xA9, 0x00, 0x8D, 0x05, 0x20, 0x8D, 0x05, 0x20)
    emit(0xA9, 0x80, 0x8D, 0x00, 0x20)  # PPUCTRL: NMI on
    emit(0xA9, 0x1E, 0x8D, 0x01, 0x20)  # PPUMASK: BG + sprites on
    emit(0x58)                          # CLI

    # Main loop: strobe and read pad 1, fold into zero page $10/$11
    loop_addr = 0xC000 + len(code)
    emit(0xA9, 0x01, 0x8D, 0x16, 0x40)  # strobe high
    emit(0xA9, 0x00, 0x8D, 0x16, 0x40)  # strobe low
    emit(0xAD, 0x16, 0x40)              # LDA $4016
    emit(0x18, 0x65, 0x10, 0x85, 0x10)  # CLC; ADC $10; STA $10
    emit(0xE6, 0x11)                    # INC $11
    emit(0x4C, loop_addr & 0xFF, (loop_addr >> 8) & 0xFF)  # JMP loop

    prg[0:len(code)] = code

    # NMI handler at $C200: increment $12 and update scroll X
    nmi = bytes([
        0x48,                   # PHA
        0xE6, 0x12,             # INC $12
        0xA5, 0x12,             # LDA $12
        0x8D, 0x05, 0x20,       # STA $2005
        0xA9, 0x00,
        0x8D, 0x05, 0x20,       # STA $2005
        0x68,                   # PLA
        0x40,                   # RTI
    ])
    prg[0x0200:0x0200 + len(nmi)] = nmi

    # IRQ handler at $C240: increment $13 and acknowledge $4015
    irq = bytes([
        0x48,                   # PHA
        0xE6, 0x13,             # INC $13
        0xAD, 0x15, 0x40,       # LDA $4015
        0x68,                   # PLA
        0x40,                   # RTI
    ])
    prg[0x0240:0x0240 + len(irq)] = irq

    # Vectors (NROM-128 mirrors $C000-$FFFF)
    prg[0x3FFA:0x3FFC] = (0xC200).to_bytes(2, "little")  # NMI
    prg[0x3FFC:0x3FFE] = (0xC000).to_bytes(2, "little")  # RESET
    prg[0x3FFE:0x4000] = (0xC240).to_bytes(2, "little")  # IRQ/BRK

    return harness.ines(prg, chr_data, mapper=0)


def build_mapper_rom(mapper):
    """Minimal synthetic ROM for testing mapper state serialization."""
    prg = bytearray([0xEA] * 32768)
    # Write a couple of mapper registers then loop forever
    if mapper == 1:
        # Write serial bits to $8000 (MMC1) and store into $6000 PRG RAM
        code = bytes([
            0xA9, 0x80, 0x8D, 0x00, 0x80,  # reset shift
            0xA9, 0x01, 0x8D, 0x00, 0x80,  # shift bit 1
            0xEA, 0xEA,
            0xA9, 0x00, 0x8D, 0x00, 0x80,  # shift bit 0 (non-consecutive)
            0xA9, 0x5A, 0x8D, 0x00, 0x60,  # PRG RAM write
            0x4C, 0x15, 0x80,              # JMP self
        ])
    elif mapper == 4:
        # Configure MMC3 bank select, regs, mirroring, IRQ latch
        code = bytes([
            0xA9, 0x06, 0x8D, 0x00, 0x80,
            0xA9, 0x01, 0x8D, 0x01, 0x80,
            0xA9, 0x01, 0x8D, 0x00, 0xA0,
            0xA9, 0x05, 0x8D, 0x00, 0xC0,
            0x8D, 0x01, 0xC0,
            0x8D, 0x01, 0xE0,
            0x4C, 0x1A, 0x80,
        ])
    elif mapper == 2:
        # UxROM: switch PRG bank at $8000 and write PRG RAM at $6000
        code = bytes([
            0xA9, 0x01, 0x8D, 0x00, 0x80,
            0xA9, 0x3C, 0x8D, 0x00, 0x60,
            0x4C, 0x0A, 0x80,
        ])
    elif mapper == 3:
        # CNROM: switch CHR bank at $8000 and write PRG RAM at $6000
        code = bytes([
            0xA9, 0x02, 0x8D, 0x00, 0x80,
            0xA9, 0x7E, 0x8D, 0x00, 0x60,
            0x4C, 0x0A, 0x80,
        ])
    elif mapper == 7:
        # AxROM: select PRG bank 1 and upper single-screen nametable (bit 4)
        code = bytes([
            0xA9, 0x11, 0x8D, 0x00, 0x80,
            0x4C, 0x05, 0x80,
        ])
    else:
        code = bytes([
            0xA9, 0x01, 0x8D, 0x00, 0x80,
            0x4C, 0x05, 0x80,
        ])
    prg[0:len(code)] = code
    prg[0x7FFC:0x7FFE] = (0x8000).to_bytes(2, "little")
    chr_data = bytes(8192)
    return harness.ines(prg, chr_data, mapper=mapper)


class StateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.nrom_path = os.path.join(cls.tmpdir.name, "active_nrom.nes")
        with open(cls.nrom_path, "wb") as f:
            f.write(build_active_nrom())
        cls.mmc1_path = os.path.join(cls.tmpdir.name, "mmc1.nes")
        with open(cls.mmc1_path, "wb") as f:
            f.write(build_mapper_rom(1))
        cls.mmc3_path = os.path.join(cls.tmpdir.name, "mmc3.nes")
        with open(cls.mmc3_path, "wb") as f:
            f.write(build_mapper_rom(4))
        cls.uxrom_path = os.path.join(cls.tmpdir.name, "uxrom.nes")
        with open(cls.uxrom_path, "wb") as f:
            f.write(build_mapper_rom(2))
        cls.cnrom_path = os.path.join(cls.tmpdir.name, "cnrom.nes")
        with open(cls.cnrom_path, "wb") as f:
            f.write(build_mapper_rom(3))
        cls.axrom_path = os.path.join(cls.tmpdir.name, "axrom.nes")
        with open(cls.axrom_path, "wb") as f:
            f.write(build_mapper_rom(7))

    @classmethod
    def tearDownClass(cls):
        cls.tmpdir.cleanup()

    def test_murmurhash3_vectors(self):
        """That the hash is MurmurHash3 for every input is proved (crates/search). This runs the
        compiled program."""
        proc = statecheck("hash")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("smhasher=6384ba69", proc.stdout)
        self.assertIn("empty=00000000000000000000000000000000", proc.stdout)
        self.assertIn("hello=cbd8a7b341bd9b025b1e906a48ae1d19", proc.stdout)

    def test_run_writes_state_and_key(self):
        """`run --save-state` and `--save-key` write the documented containers,
        the same bytes for the same run and a different key one frame later."""
        def files(tag, frames):
            state = os.path.join(self.tmpdir.name, "s%s.rnst" % tag)
            key = os.path.join(self.tmpdir.name, "k%s.rnky" % tag)
            proc = harness.ratnes("run", self.nrom_path, "--frames", str(frames),
                                  "--save-state", state, "--save-key", key)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            with open(state, "rb") as f:
                state_bytes = f.read()
            with open(key, "rb") as f:
                key_bytes = f.read()
            return state_bytes, key_bytes
        state_a, key_a = files("a", 5)
        state_b, key_b = files("b", 5)
        state_c, key_c = files("c", 6)
        self.assertEqual(state_a[:4], b"RNST")
        self.assertEqual(key_a[:4], b"RNKY")
        self.assertEqual(state_a, state_b)
        self.assertEqual(key_a, key_b)
        self.assertNotEqual(key_a, key_c)
        # Only the length of `dma.last_access` can differ here: nothing, an address or a byte.
        self.assertLessEqual(abs(len(key_c) - len(key_a)), 2)

    def test_the_tools_that_read_states_know_this_version(self):
        state = os.path.join(self.tmpdir.name, "tools.rnst")
        proc = harness.ratnes("run", self.nrom_path, "--frames", "3", "--save-state", state)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        with open(state, "rb") as f:
            data = f.read()
        version = int.from_bytes(data[4:6], "little")
        self.assertEqual((bk2.RNST_VERSION, game_lift.VERSION), (version, version))
        master, cycles = struct.unpack_from("<QQ", data, 6 + 8 + 9)
        self.assertEqual(len(snapshots.decode(data, 3, {"master": master, "cycles": cycles}).ram), 2048)

    def test_roundtrip_into_dirty_machine(self):
        # 400 checkpoints * 300 cycles = 120,000 cycles (~4 NTSC frames, covering
        # warm-up, rendering, sprites, all APU channels, NMI, IRQ, and DMA).
        proc = statecheck("roundtrip", self.nrom_path, 300, 400)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("ok points=400", proc.stdout)

    def test_roundtrip_other_mappers(self):
        for path in (self.mmc1_path, self.uxrom_path, self.cnrom_path, self.mmc3_path, self.axrom_path):
            with self.subTest(rom=os.path.basename(path)):
                proc = statecheck("roundtrip", path, 100, 20)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                self.assertIn("ok points=20", proc.stdout)

    def test_same_key_same_future(self):
        proc = statecheck("samekey", self.nrom_path, 70000, 5)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("ok frames=5", proc.stdout)

    def test_forks_are_independent(self):
        proc = statecheck("fork", self.nrom_path, 65000, 10000)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("ok", proc.stdout)

    def test_refusals_truncations_and_corruptions(self):
        proc = statecheck("refusals", self.nrom_path, 75000)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("ok truncations=", proc.stdout)

    def test_sizes_and_timings(self):
        sizes = statecheck("bench", self.nrom_path, 70000, "sizes", 1)
        self.assertEqual(sizes.returncode, 0, sizes.stderr)
        iters = 10000
        # Measure process startup + warmup baseline (0 iterations).
        t0 = time.perf_counter()
        base = statecheck("bench", self.nrom_path, 70000, "clone", 0)
        base_dt = time.perf_counter() - t0
        self.assertEqual(base.returncode, 0, base.stderr)
        results = {}
        for op in ("clone", "save", "key", "hash128", "load", "restore"):
            t0 = time.perf_counter()
            proc = statecheck("bench", self.nrom_path, 70000, op, iters)
            dt = max(0.0, (time.perf_counter() - t0) - base_dt)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            results[op] = dt
        summary = " ".join(f"{op}={dt:.4f}s({dt/iters*1e6:.2f}us/op)" for op, dt in results.items())
        print(f"\n[statecheck NROM] {sizes.stdout.strip()} iters={iters} base={base_dt:.4f}s {summary}")


if __name__ == "__main__":
    unittest.main()
