"""tools/banked: the step interpreter for NROM and MMC1 games, on images made here.

The game switches banks, copies a routine to cartridge RAM and runs it there, and reads a controller.
A second image has a handler of adjustable length, to put the next NMI into the few instructions
between switching NMI on and the RTI, where the handlers nest; `ratnes` says what a console does.
"""
import os
import re
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SWITCH = 0xFF00  # A = bank: five writes to the MMC1's last register


def mmc1_write(addr):
    """STA addr; LSR A; four times more; RTS."""
    out = b""
    for i in range(5):
        out += bytes([0x8D, addr & 0xFF, addr >> 8]) + (b"\x4A" if i < 4 else b"\x60")
    return out


def image(banks, fixed, nmi, reset=0xC000):
    """`banks`: code at $8000 of each switched bank. `fixed`: {address: bytes} in the last one."""
    prg = bytearray()
    for code in banks:
        prg += bytes(code) + b"\xEA" * (0x4000 - len(code))
    last = bytearray(b"\xEA" * 0x4000)
    fixed = dict(fixed)
    fixed[SWITCH] = mmc1_write(0xE000)
    fixed[0xFFFA] = bytes([nmi & 0xFF, nmi >> 8, reset & 0xFF, reset >> 8, reset & 0xFF, reset >> 8])
    for at, code in fixed.items():
        last[at - 0xC000:at - 0xC000 + len(code)] = code
    return harness.ines(bytes(prg) + bytes(last), mapper=1, flags6=2)


WAIT = bytes([0x2C, 0x02, 0x20, 0x10, 0xFB])  # BIT $2002; BPL back
START = bytes([0x78, 0xD8, 0xA2, 0xFF, 0x9A, 0xA9, 0x00, 0x8D, 0x00, 0x20]) + WAIT + WAIT


def bank_game():
    # Bank n: LDA #n; STA $20,X with X = n; JSR $6100; RTS
    banks = [bytes([0xA9, 0x10 + n, 0x95, 0x20, 0x20, 0x00, 0x61, 0x60]) for n in range(3)]
    ram_code = bytes([0xE6, 0x30, 0xEE, 0x00, 0x62, 0x60])  # INC $30; INC $6200; RTS
    reset = START
    for i, b in enumerate(ram_code):
        reset += bytes([0xA9, b, 0x8D, i, 0x61])
    reset += bytes([0xA9, 0x80, 0x8D, 0x00, 0x20])
    idle = 0xC000 + len(reset)
    reset += bytes([0x4C, idle & 0xFF, idle >> 8])
    nmi = bytes([0xA9, 0x00, 0x8D, 0x00, 0x20])               # NMI off
    nmi += bytes([0xA2, 0x01, 0x8E, 0x16, 0x40, 0xCA, 0x8E, 0x16, 0x40])  # strobe
    nmi += bytes([0xA0, 0x08, 0xAD, 0x16, 0x40, 0x4A, 0x26, 0x31, 0x88, 0xD0, 0xF7])  # 8 bits to $31
    for n in range(3):
        nmi += bytes([0xA9, n, 0x20, 0x00, 0xFF, 0xA2, n, 0x20, 0x00, 0x80])
    nmi += bytes([0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x40])
    return image(banks, {0xC000: reset, 0xD000: nmi}, nmi=0xD000)


def nesting_game(delay):
    """$10 counts handlers begun, $13 handlers finished, $11 is the lowest stack pointer at an entry."""
    reset = START + bytes([0xA9, 0xFF, 0x85, 0x11, 0xA9, 0x80, 0x8D, 0x00, 0x20])
    idle = 0xC000 + len(reset)
    reset += bytes([0x4C, idle & 0xFF, idle >> 8])
    nmi = bytes([0xE6, 0x10, 0xBA, 0xE4, 0x11, 0xB0, 0x02, 0x86, 0x11, 0xA9, 0x00, 0x8D, 0x00, 0x20])
    # 22 rounds of 256 * 5 + 4 cycles, then 5 a round, then 0 to 4 with 2- and 3-cycle instructions
    outer, rest = divmod(delay, 1284)
    inner, odd = divmod(rest, 5)
    nmi += bytes([0xA0, outer, 0xA2, 0x00, 0xCA, 0xD0, 0xFD, 0x88, 0xD0, 0xF8])
    nmi += bytes([0xA2, inner, 0xCA, 0x10, 0xFD])
    nmi += {0: b"", 1: b"\xA5\x00\xEA", 2: b"\xEA", 3: b"\xA5\x00", 4: b"\xEA\xEA"}[odd]
    nmi += bytes([0xAD, 0x02, 0x20, 0xA9, 0x80, 0x8D, 0x00, 0x20, 0x85, 0x12, 0xE6, 0x13, 0x40])
    return image([b"\x60"], {0xC000: reset, 0xD000: nmi}, nmi=0xD000)


class Banked(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        harness.need_c()
        cls.dir = tempfile.TemporaryDirectory(prefix="banked_")
        subprocess.run(["make", "-s", "-C", os.path.join(ROOT, "tools", "banked"), "OUT=" + cls.dir.name], check=True)
        cls.tool = os.path.join(cls.dir.name, "banked")

    @classmethod
    def tearDownClass(cls):
        cls.dir.cleanup()

    def path(self, name, data):
        p = os.path.join(self.dir.name, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def run_tool(self, rom, *args):
        r = subprocess.run([self.tool, "run", rom, *args], capture_output=True, text=True, timeout=120)
        return r.returncode, r.stdout

    def test_banks_and_code_in_cartridge_ram(self):
        rom = self.path("banks.nes", bank_game())
        pads = self.path("pads.txt", b"00 00\n" * 20 + b"81 00\n" * 100)
        writers = os.path.join(self.dir.name, "writers.txt")
        rc, out = self.run_tool(rom, "--pads", pads, "--steps", "40", "--peek", "20,21,22,30,31,6200", "--writers", writers)
        self.assertEqual(rc, 0, out)
        self.assertIn("0020=10 0021=11 0022=12 0030=78 0031=81 6200=78", out)
        with open(writers) as f:
            text = f.read()
        self.assertIn("01:8002 0021-0021 40", text)      # the store in bank 1 has a place of its own
        self.assertIn("wram:6102 6200-6200 120", text)   # and so has one that runs from cartridge RAM

    def test_code_below_2000_stops_the_run(self):
        banks = [bytes([0x4C, 0x00, 0x03])]
        fixed = {0xC000: START + bytes([0xA9, 0x80, 0x8D, 0x00, 0x20, 0x4C, 0x19, 0xC0]), 0xD000: bytes([0x4C, 0x00, 0x80])}
        rc, out = self.run_tool(self.path("ram.nes", image(banks, fixed, nmi=0xD000)), "--steps", "3")
        self.assertEqual(rc, 1)
        self.assertIn("code outside ROM and cartridge RAM at step 1", out)

    def counts(self, text):
        return tuple(int(v, 16) for v in re.findall(r"00(?:10|11|13)=([0-9A-Fa-f]{2})", text))

    def test_nested_handlers_happen_only_near_a_whole_frame(self):
        def nested(delay):
            _, out = self.run_tool(self.path("n%d.nes" % delay, nesting_game(delay)), "--steps", "60", "--peek", "10,11,13")
            return int(re.search(r"nested handlers (\d+)", out).group(1)), self.counts(out)
        found = {d: nested(d) for d in list(range(29600, 29800, 1))}
        hits = [d for d, (n, _) in found.items() if n]
        self.assertTrue(hits)
        self.assertLess(max(hits) - min(hits), 40)
        self.assertEqual(nested(20000), (0, (60, 0xFC, 60)))
        n, (begun, lowest, _) = found[hits[len(hits) // 2]]
        self.assertEqual(begun, 60)
        self.assertLess(lowest, 0xFC)


if __name__ == "__main__":
    unittest.main()
