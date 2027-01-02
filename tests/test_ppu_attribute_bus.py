"""PPUDATA writes through the attribute address multiplexer.

The original rr fixtures and the more recent coupled Visual 2A03/2C02G
simulator disagree on six of 804 runs. The latter assumes a low driver
wins over stored charge. Keep both answers until measured on hardware.
https://www.nesdev.org/wiki/Visual_2C02
https://www.nesdev.org/wiki/PPU_rendering#PPU_address_bus_contents
https://www.nesdev.org/wiki/PPU_glitches#PPU-internal_bus_conflicts
"""
import subprocess
import tempfile
import unittest
from pathlib import Path

from harness import RATNES, ratnes
from test_clock_edges import RESULTS, ROWS, image, memories, ram_after
from test_ppu_crossing import finish, store_read


def transfer(opcode, value=None, cycle=1708):
    """Prime the read buffer from CHR. The two CPU writes are the original
    byte and the ALU's answer. Read the buffer and three more bytes after
    switching off rendering, then rewind to $2185 and check two CIRAM cells.
    """
    code = bytearray()

    def address(v):
        code.extend((0xA9, v >> 8, 0x8D, 6, 0x20, 0xA9, v & 255, 0x8D, 6, 0x20))

    delay = cycle - 31
    if value is not None:
        address(memories()[0].index(value))
        code += bytes.fromhex("AD0720")
        delay -= 16
    code += bytes.fromhex("A900 8D0020")
    address(0x2185 if value is None else 0x23FD)
    code += bytes.fromhex("A918 8D0120")
    if delay % 2:
        code += bytes.fromhex("2400")
        delay -= 3
    code += b"\xea" * (delay // 2)
    code += bytes.fromhex("A200 A9BF")
    code.extend((opcode, 7, 0x20))
    code += bytes.fromhex("8C0120 8D0003")
    for i in range(1, 5):
        store_read(code, 7, i)
    address(0x2185)
    for i in range(5, 8):
        store_read(code, 7, i)
    return finish(code)


# Three reads beyond the buffer at $0302..$0304. All six lines,
# both polarities and the two bits not connected to v. The simulator
# gives the same three bytes at dots 3 and 4, but different buffers.
PROBES = (
    (0xEE, "00 01 02 03 06 07 08 0f 10 14 1f 20 30 3e 3f 40 7f 80 aa fe ff",
     "006500 0000ee f47e19 bd314e 199abd ca0000 ca0051 6d00d9 c500bd 6500e7 96f823 "
     "00434b db08de 00e200 9b396a 006500 9b396a 006500 2817e6 00e200 9b396a"),
    (0x0E, "00 01 37 aa ff", "9b396a 0000ee 00c900 2bf4b5 83ee00"),
    (0x4E, "00 01 37 aa ff", "9b396a 9b396a 00000a 6500e7 00e200"),
    (0xCE, "00 01 37 aa ff", "00e200 9b396a 270000 38001b 83ee00"),
)


class AttributeBus(unittest.TestCase):
    def test_second_byte_reaches_scroll_counters(self):
        with tempfile.TemporaryDirectory() as tmp:
            for opcode, values, answers in PROBES:
                self.assertEqual(len(bytes.fromhex(values)), len(answers.split()))
                for data, want in zip(bytes.fromhex(values), answers.split()):
                    code = transfer(opcode, data)
                    for pos, first in enumerate(("bf33", "bf52")):
                        with self.subTest(op=hex(opcode), data=hex(data), position=pos):
                            ram = ram_after(tmp, "attr", code, 1853, pos, "--attribute-feedback", "on")
                            self.assertEqual(ram[RESULTS:RESULTS + 5].hex(), first + want)

    def test_two_interleaved_streams(self):
        # Each line contains several other $2007 accesses between collisions.
        # test_clock_edges still checks all eight with the default setting.
        answers = {
            "6": ("9ae08199bb0dcb1dc14969", "6100dd08feb422d3d0f171",
                  "66c802e800c8ec09e2d373", "c4616b4ba615ee00279878"),
            "12": ("00a72b5676ed7c2262", "7200059371ed7c2262",
                   "b5a734560271ed7c7c", "0054d6236dc3826666"),
        }
        rows = [row.split() for row in Path(ROWS).read_text().splitlines() if row.startswith("rr ")]
        with tempfile.TemporaryDirectory() as tmp:
            for number, values in answers.items():
                cycles, program = next(r[2:4] for r in rows if r[1] == number)
                for pos, want in enumerate(values):
                    with self.subTest(program=number, position=pos):
                        ram = ram_after(tmp, "rr", bytes.fromhex(program), int(cycles), pos,
                                        "--attribute-feedback", "on")
                        self.assertEqual(ram[RESULTS:RESULTS + len(want) // 2].hex(), want)

    def test_cpu_address_before_the_first_fetch(self):
        # At 1706 the digital latch stores $01 at $2186. A real board can
        # leave the low address or the AND instead. At 1707 the CPU advances
        # the write to dot zero and $01 reaches $2186 in all three models.
        rows = (
            ("data", "bf86b859a2098601"),
            ("address", "bf86b859a2098686"),
            ("and", "bf86b859a2098600"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            for latch, start in rows:
                for cycle, want in enumerate((start, "bf86b859a2098601", "bf6221aac1278662"), 1706):
                    code = transfer(0xEE, cycle=cycle)
                    ram = ram_after(tmp, "inc", code, cycle + 145, 1,
                                    "--ppudata-latch", latch, "--attribute-feedback", "on")
                    self.assertEqual(ram[RESULTS:RESULTS + 8].hex(), want, (latch, cycle))

    def test_save_key_and_load(self):
        with tempfile.TemporaryDirectory() as tmp:
            rom, state, key, again = [Path(tmp) / f for f in ("t.nes", "s", "k", "r")]
            rom.write_bytes(image(transfer(0xEE, 0)))
            states, keys = [], []
            for setting in ((), ("--attribute-feedback", "off"), ("--attribute-feedback", "on")):
                done = ratnes("run", rom, "--cycles", 60, *setting, "--save-state", state, "--save-key", key)
                self.assertEqual(done.returncode, 0, done.stderr)
                states.append(state.read_bytes())
                keys.append(key.read_bytes())
                load = subprocess.run([RATNES, "pipe", rom], text=True, capture_output=True,
                                      input=f"load {state}\nsave {again}\nquit\n", timeout=30)
                self.assertIn("ok loaded", load.stdout, load.stderr)
                self.assertEqual(again.read_bytes(), states[-1])
            for versions in (states, keys):
                self.assertEqual(versions[0], versions[1])
                self.assertEqual(len(versions[1]), len(versions[2]))
                self.assertEqual([a ^ b for a, b in zip(*versions[1:]) if a != b], [128])
            for verb in ("run", "pipe"):
                timing = ("--cycles", "1") if verb == "run" else ()
                bad = ratnes(verb, rom, *timing, "--attribute-feedback", "maybe")
                self.assertNotEqual(bad.returncode, 0)
                self.assertIn(b"--attribute-feedback", bad.stderr)
