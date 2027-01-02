"""The value that the first PPUDATA write leaves at the original address.

Use the alignment numbering of test_clock_edges. The first four probes
read all three locations tested in the assembly, including the alias.
In the A10 source TestAlt_A2 and TestAlt_A3 load Y with ExpectedTest_A2_6
and ExpectedTest_A3_6, so they read $2111 and $2101 (the readme table
says $2156 for both). The two variants A and A10 differ only on test 4
in alignment 0. The AND model implements A10.

For B the data capture at the first address and at the alias is known.
The final indexed write at $2113 remains unresolved in two alignments.
https://github.com/100thCoin/NES-INC2007Alignment/blob/main/source/INC2007Alignment_A10.asm
https://github.com/100thCoin/NES-INC2007Alignment/blob/main/source/INC2007Alignment_B.asm
https://www.nesdev.org/wiki/PPU_pinout
"""
import subprocess
import tempfile
import unittest
from pathlib import Path

from harness import RATNES, ratnes
from test_clock_edges import RESULTS, at, image, ram_after
from test_ppu_crossing import finish
from test_ppu_rmw_addresses import read


def probe(indexed, targets):
    code = bytearray(at(0x2100) + bytes.fromhex("A900 A260 8D0720 CA D0FA"))
    code += at(0x2200) + bytes.fromhex("A955 8D0720") + at(0x2200)
    code += bytes.fromhex("AD0720") + at(0x2110)
    code += bytes.fromhex("A200 FE0720" if indexed else "EE0720")
    for i, addr in enumerate(targets):
        code += read(addr, i)
    return finish(code)


# The effective read in the indexed case can see $55, $10 or $00.
# First and displaced location for each of the two increment instructions.
INDEXED = (
    (0x2112, 0x2156, "125656", "5656"),
    (0x2112, 0x2111, "101111", "1111"),
    (0x2112, 0x2101, "000101", "0101"),
    (0x2111, 0x2156, "100056", "5656"),
)


class WriteLatch(unittest.TestCase):
    def test_first_and_displaced_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            for pos, (first, displaced, both, data) in enumerate(INDEXED):
                for mode in ("and", "data"):
                    with self.subTest(mode=mode, position=pos):
                        code = probe(False, (0x2111, 0x2112, 0x2156))
                        ram = ram_after(tmp, "abs", code, 1600, pos, "--ppudata-latch", mode)
                        want = ("10" if mode == "and" else "56") + ("00" if pos == 3 else "56") + "56"
                        self.assertEqual(ram[RESULTS:RESULTS + 3].hex(), want)
                        if mode == "and":
                            code = probe(True, (first, first + 1, displaced))
                            want = both
                        else:
                            code = probe(True, (first, displaced))
                            want = data
                        ram = ram_after(tmp, "index", code, 1600, pos, "--ppudata-latch", mode)
                        self.assertEqual(ram[RESULTS:RESULTS + len(want) // 2].hex(), want)

    def test_latch_in_key_and_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            rom, state, key, again = [Path(tmp) / n for n in ("game.nes", "s", "k", "r")]
            rom.write_bytes(image(probe(False, (0x2111,))))
            states, keys = [], []
            for mode in ("address", "and", "data"):
                done = ratnes("run", rom, "--cycles", 60, "--ppudata-latch", mode,
                              "--save-state", state, "--save-key", key)
                self.assertEqual(done.returncode, 0, done.stderr)
                states.append(state.read_bytes())
                keys.append(key.read_bytes())
                load = subprocess.run([RATNES, "pipe", rom], text=True, capture_output=True,
                                      input=f"load {state}\nsave {again}\nquit\n", timeout=30)
                self.assertIn("ok loaded", load.stdout, load.stderr)
                self.assertEqual(again.read_bytes(), states[-1])
            for versions in (states, keys):
                self.assertEqual(len(set(map(len, versions))), 1)
                changes = [row for row in zip(*versions) if len(set(row)) > 1]
                self.assertEqual(changes, [(0, 64, 128)])
            for cmd in (("run", rom, "--cycles", 1), ("pipe", rom)):
                bad = ratnes(*cmd, "--ppudata-latch", "bad")
                self.assertNotEqual(bad.returncode, 0)
                self.assertIn(b"--ppudata-latch", bad.stderr)
