"""Early and late PPUMASK stops during the clear and evaluation of OAM.

Run from test_clock_edges' filled memories in the four same clock positions.
The samples are from the Visual 2A03 and 2C02G netlists, including the
CPU-to-PPU and memory delays described in docs/semantics-ppu.md.
One column per stop cycle. No recording from a console is available.
https://www.nesdev.org/wiki/Visual_2C02
https://www.nesdev.org/wiki/PPU_sprite_evaluation
"""
import concurrent.futures
from pathlib import Path
import subprocess
import tempfile
import unittest

from harness import RATNES
from test_clock_edges import image, movie, POSITIONS, ram_after, STARTS
from test_pieces import _ppu_section_bounds


# Cleared prefix lengths of secondary OAM after PPUMASK goes to zero.
# The first line still has the previous picture's last set of sprites.
# The second starts with the result of scanning the first.
CLEAR = (
    ("efc86011ef7003edef8962eeef87635ff0", (
        (1823, [1, 2, 4, 5, 7, 8, 10, 11, 13, 14, 16, 32, 32]),
        (1823, [0, 2, 3, 5, 6, 8, 9, 11, 12, 14, 15, 32, 32]),
        (1826, [0, 2, 3, 5, 6, 8, 9, 11, 12, 14, 15, 32, 32]),
        (1826, [0, 1, 3, 4, 6, 7, 9, 10, 12, 13, 15, 16, 32]),
    )),
    ("0077825700e3e039005c63330089e1d000734177f0", (
        (1937, [1, 3, 4, 6, 7, 9, 10, 12, 13, 15, 16, 18, 19, 32, 32]),
        (1937, [1, 2, 4, 5, 7, 8, 10, 11, 13, 14, 16, 17, 19, 20, 32]),
        (1940, [1, 2, 4, 5, 7, 8, 10, 11, 13, 14, 16, 17, 19, 20, 32]),
        (1940, [0, 2, 3, 5, 6, 8, 9, 11, 12, 14, 15, 17, 18, 20, 32]),
    )),
)


# The $2004 byte with rendering resumed after the stop. In positions
# 2 and 3 a stop can keep the previous byte in the selected cell.
READBACK = (
    (1929, 0, bytes.fromhex(
        "ffff08ff01ff14ff14ff64ff00ff57ff14ffe3ff1eff01ff03ff05ff10ff02ff05ffefff"
        "10ff09ff5cff00ffd0ff01ff00ff77ff0cfff077f082f000f0e3f039f0005757e3393963")),
    (1929, 1, bytes.fromhex(
        "ffffff03ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"
        "ffffffffffffffffffffffffffffffffffffffffffffffffffffffffff770000e0000033")),
    (1929, 2, b"\xff" * 68 + bytes.fromhex("e0000033")),
    (1929, 3, b"\xff" * 68 + bytes.fromhex("0039395c")),
    (1933, 0, b"\xff" * 72),
    (1933, 1, b"\xff" * 72),
    (1933, 2, bytes.fromhex(
        "ffffffffff0103081e08c80201f0efffffffc80cefffffffc810010503ff140501f0ff10"
        "14f008143c0564fffffffffff008c8ffffff1002fff0f0f0f0f0f0f0f0f0f0f0775757e0")),
    (1933, 3, bytes.fromhex(
        "ffffffffff0108080108140214f064efffffff0c14ffffff1e10010503ff050510f00210"
        "05f0ef14100509ffffffffffff0801f0ffffff020cf0f0f0f0f0f0f0f0f0f0f0005757e3")),
)


def program(stop, resume=None):
    code = bytearray.fromhex("A9 00 8D 00 20 A9 1E 8D 01 20")
    now = 12

    def store(cycle, mask):
        nonlocal now
        delay = cycle - now - 5
        if delay & 1:
            code.extend([0x24, 0])
            delay -= 3
        assert delay >= 0
        code.extend([0xEA] * (delay // 2))
        code.extend([0xA9, mask, 0x8D, 1, 0x20])
        now = cycle + 1

    store(stop, 0)
    if resume is not None:
        store(resume, 24)
        for i, reg in enumerate((4, 2, 4, 2)):
            code.extend([0xAD, reg, 0x20, 0x8D, i, 3])
            now += 8
    code.extend([0x4C, len(code) & 255, 0xC0 + (len(code) >> 8)])
    return bytes(code), now + 7


def cells(tmp, stop, position):
    code, cycles = program(stop)
    path = Path(tmp) / f"secondary-{stop}-{position}"
    rom, mov, state = (path.with_suffix(ext) for ext in (".nes", ".rnm", ".rnst"))
    rom.write_bytes(image(code))
    mov.write_text(movie(POSITIONS[position], 12), encoding="ascii")
    script = f"step_cycles {STARTS[position] + cycles} 00 00\nsave {state}\nquit\n"
    done = subprocess.run([RATNES, "pipe", rom, "--movie", mov, "--oam-addr-copies", "on"],
                          text=True, input=script, capture_output=True, timeout=30)
    if done.returncode or "ok saved " not in done.stdout:
        raise AssertionError(done.stdout[-300:] + done.stderr[-300:])
    saved = state.read_bytes()
    _, end = _ppu_section_bounds(saved)
    # save_spr occupies 96 bytes followed by save_pixel's 11. The
    # secondary OAM is the first 32 bytes of save_spr.
    return saved[end - 107:end - 75]


class SecondaryWrite(unittest.TestCase):
    def test_stop_during_clear(self):
        jobs = []
        with tempfile.TemporaryDirectory() as tmp, concurrent.futures.ThreadPoolExecutor(2) as pool:
            for old, phases in CLEAR:
                original = bytes.fromhex(old).ljust(32, b"\xff")
                for pos, (first, row) in enumerate(phases):
                    for t, count in enumerate(row, first):
                        wanted = b"\xff" * count + original[count:]
                        jobs.append((t, pos, wanted, pool.submit(cells, tmp, t, pos)))
            for t, pos, expected, result in jobs:
                with self.subTest(stop=t, position=pos):
                    self.assertEqual(result.result(), expected)

    def test_stop_during_evaluation(self):
        jobs = []
        with tempfile.TemporaryDirectory() as tmp, concurrent.futures.ThreadPoolExecutor(2) as pool:
            for resume, pos, row in READBACK:
                self.assertEqual(len(row), 72)
                for t, value in enumerate(row, 1843):
                    code, cycles = program(t, resume)
                    result = pool.submit(ram_after, tmp, f"eval-{resume}-{pos}-{t}", code, cycles, pos)
                    # In position 3 the PPU latch follows the OAM bus
                    # after the CPU has sampled it. These four stops
                    # expose a difference on the next $2002 read.
                    low = value & 31
                    if resume == 1929 and pos == 3 and t >= 1911:
                        low = (3, 0, 0, 3)[t - 1911]
                    jobs.append((t, resume, pos, bytes([value, low, 255, 31]), result))
            for t, resume, pos, expected, result in jobs:
                with self.subTest(stop=t, resume=resume, position=pos):
                    self.assertEqual(result.result()[0x300:0x304], expected)
