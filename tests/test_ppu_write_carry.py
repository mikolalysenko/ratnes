"""When the CPU and sprite evaluation both load OAMADDR on the same dot.

All 420 programs are from the Visual 2A03 and Visual 2C02G simulation
described in test_clock_edges, without filtering on agreement. Each row
is the next CPU cycle for the store to $2004. The groups in a row are
the four positions of the clocks. Each group gives $2004, $2002, $2004,
$2002 in order. UNPINNED on physical consoles.
https://www.nesdev.org/wiki/PPU_sprite_evaluation
https://www.nesdev.org/wiki/PPU_registers#OAMDATA
https://www.nesdev.org/wiki/Visual_2C02
"""
import concurrent.futures
from pathlib import Path
import subprocess
import tempfile
import unittest

from harness import RATNES, ratnes
from test_clock_edges import image, ram_after


READS = (
    (None, 1884, (
        "f010ef10 f0101414 d010f014 33131e10",
        "0801f010 0808f010 89091410 c810f00f",
        "c8086410 c8086404 0801f010 e101c810",
        "f000f00f 0000f010 f0101410 d010f014",
        "4101c810 73130000 0801f010 08080110",
        "41177702 77177717 c8086410 0108f004",
        "f0105717 10105717 0013f000 f010ef10",
        "020c5700 02025717 73130010 7301f008",
        "ff1fe019 ff1fe000 77107702 41010017",
        "f0013919 f0103919 10105717 ff105717",
        "0310001c 08080000 020c5700 02025717",
        "ff083313 0c0c3313 ff1fe019 0c1fe300",
        "1e103313 01013313 f0083919 f0103919",
        "08088901 f0108909 0810001c f0033900",
        "c810d010 1414d010 0c013313 03106313",
        "0102d000 f010d010 01103313 ff1e3313",
        "01104117 14144101 f0148901 1e010009",
        "14107717 f0107717 1403d010 f008d010",
        "ef10f01f 6404c808 f014d000 c808d010",
        "140fff1f f010ff1f 141e4117 f0017301",
        "c810ff1f 0000ff1f f0047717 01087717",
        "7702ff1f 7717ff1f 6408c81f f00f7710",
        "5717ff1f 5717ff1f f000ff1f ef02ff1f",
        "5700ff1f 5717ff1f 0001ff1f f008ff1f",
        "e019ff1f e000ff1f 7702ff1f 0017ff1f",
    )),
    (0xDC, 1845, (
        "7710f014 ff1ff010 0000ef10 f000f00f",
        "0202ef10 0202ef0f 7301f008 73130010",
        "0c1ff01e 0c0cf010 4101c810 4117f00c",
        "01101010 f010c808 ff10f008 77170c10",
        "f008f001 f010f010 0202ef10 f001f010",
        "080c050c 03030101 0c1ff01e 0c0c0010",
        "f001f003 ff1fff1f f010c810 ff10f008",
        "0810ff10 1e1e0303 f003f001 01101010",
        "03140305 f010f010 03100110 f008f005",
        "02100510 c8081414 ff1eff03 081f051f",
    )),
    (0xE4, 1845, (
        "020cf000 0202f010 4101c810 7301f008",
        "ff1f1e10 ff1f1e1e 7710f014 77170c10",
        "f001f010 f010f010 10101410 ff10f008",
        "03100110 08080101 020cf000 0202ef10",
        "ff08ff05 0c0c0c0c ff1f1e10 0c1ff01e",
        "1e100310 01010303 f008f001 f010c810",
        "0808081f f010f010 08100110 f003f001",
        "c8101410 14140505 0c010c03 03100110",
        "01020105 f010f010 01100310 ff1eff03",
        "01100110 14141010 f014f005 1e010301",
    )),
    (0xE8, 1845, (
        "0c1ff01e 0c0cf010 0c0c0010 020cf000",
        "01101010 f010c808 ff10f008 ff1f1e10",
        "f008f001 f010f010 f010c810 f001f010",
        "080c050c 03030101 f003f001 0c0c0010",
        "f001f003 ff1fff1f 03100110 ff10f008",
        "0810ff10 1e1e0303 ff1eff03 01101010",
        "03140305 f010f010 1e010301 f008f005",
        "02100510 c8081414 f008f014 081f051f",
        "1e141e10 f010f010 c8081408 f008f01f",
        "f010f010 01010101 f001f001 0808ff08",
    )),
    (0xF0, 1845, (
        "ff08ff05 0c0c0c0c f010c810 ff10f008",
        "1e100310 01010303 f008f001 01101010",
        "0808081f f010f010 08100110 f003f001",
        "c8101410 14140505 02010203 03100110",
        "01020105 f010f010 01100310 ff1eff03",
        "01100110 14141010 f014f005 1e010301",
        "14101410 f010f010 14030503 f008f014",
        "ef10ff10 64040202 f014f010 c8081408",
        "140f1410 f010f010 141e101e f001f001",
        "c8101410 00000505 f004f002 01080108",
    )),
    (0xF8, 1845, (
        "011e0103 f010f010 08020102 f008f001",
        "14100510 0808ff1f 02080205 03100110",
        "08080814 f010f010 08080508 ff01ff03",
        "14101010 02020505 0208021f 01100310",
        "08010801 f010f010 0808ff08 f014f005",
        "64100210 f010f010 02020205 14030503",
        "020f021f f010f010 02010501 f014f010",
        "00100510 ef0f1010 02100210 141e101e",
        "f008f014 f010f010 f014f014 f004f002",
        "1410ef10 0c0cf010 020f0210 64080208",
    )),
    (0xFC, 1845, (
        "0808081f f010f010 0303e000 0803e300",
        "c8101410 14140505 0801391e 08083919",
        "01020105 f010f010 01020302 ff1eff03",
        "01100110 14141010 02140205 1e010301",
        "14101410 f010f010 14030503 f008f014",
        "ef10ff10 64040202 02140210 c8081408",
        "140f1410 f010f010 141e101e f001f001",
        "c8101410 00000505 02040202 01080108",
        "640c6410 f010f010 64080208 f00ff01f",
        "ef100810 1414ef0f 02000205 ef02ff02",
    )),
    (0xFE, 1845, (
        "0808081f c101c101 0303e000 0803e300",
        "c8011401 14140505 0801391e 08083919",
        "01020105 c101c101 01000300 ff1eff03",
        "01010101 14141010 a014a005 1e010301",
        "14101410 c101c101 14030503 c108c114",
        "ef01ff01 64040202 a014a010 c8081408",
        "140f1410 c101c101 141e101e c101c101",
        "c8011401 00000505 a004a002 01080108",
        "640c6410 c101c101 64080208 c10fc11f",
        "ef010801 1414ef0f a000a005 ef02ff02",
    )),
    (0xFF, 1845, (
        "0808081f c404c404 0303e000 0803e300",
        "c8041404 14140505 0801391e 08083919",
        "01020105 c404c404 01010301 ff1eff03",
        "01040104 14141010 41144105 1e010301",
        "14101410 c404c404 14030503 c408c414",
        "ef04ff04 64040202 41144110 c8081408",
        "140f1410 c404c404 141e101e c401c401",
        "c8041404 00000505 41044102 01080108",
        "640c6410 c404c404 64080208 c40fc41f",
        "ef040804 1414ef0f 41004105 ef02ff02",
    )),
)


def program(address, cycle):
    code = bytearray.fromhex("A9 00 8D 00 20 A9 1E 8D 01 20")
    now = 12
    if address is not None:
        code.extend([0xEA] * 910)
        code.extend([0xA9, address, 0x8D, 3, 0x20])
        now += 1826
    gap = cycle - now - 5
    if gap & 1:
        code.extend([0x24, 0])
        gap -= 3
    assert gap >= 0
    code.extend([0xEA] * (gap // 2))
    code.extend([0xA9, 0x13, 0x8D, 4, 0x20])
    for i, reg in enumerate((4, 2, 4, 2)):
        code.extend([0xAD, reg, 0x20, 0x8D, i, 3])
    code.extend([0x4C, len(code) & 255, 0xC0 + (len(code) >> 8)])
    return bytes(code), cycle + 37


# Repeating the sweep in chips2-1230 with ends=8, the delay of node 460
# used for tools/hwtests/oam_expected.txt, changes exactly these six.
# With ends=0 a short carry during the overlap can also set the latch.
DELAYED = {
    (None, 1895, 0): "f0083313",
    (0xDC, 1854, 3): "08100510",
    (0xE4, 1849, 0): "f008f005",
    (0xE8, 1852, 3): "08100510",
    (0xF0, 1845, 0): "f008f005",
    (0xF8, 1847, 2): "08020502",
}


class WriteCarry(unittest.TestCase):
    def check_carry(self, ideal):
        options = ("--oam-carry", "ideal") if ideal else ()
        jobs = []
        with tempfile.TemporaryDirectory() as tmp, concurrent.futures.ThreadPoolExecutor(2) as pool:
            for addr, first, rows in READS:
                for cycle, row in enumerate(rows, first):
                    code, n = program(addr, cycle)
                    groups = row.split()
                    self.assertEqual(len(groups), 4)
                    for pos, hex_bytes in enumerate(groups):
                        name = f"wrap-{addr}-{cycle}-{pos}"
                        sample = pool.submit(ram_after, tmp, name, code, n, pos, *options)
                        if not ideal:
                            hex_bytes = DELAYED.get((addr, cycle, pos), hex_bytes)
                        jobs.append((addr, cycle, pos, bytes.fromhex(hex_bytes), sample))
            self.assertEqual(len(jobs), 420)
            for addr, cycle, pos, expected, sample in jobs:
                with self.subTest(address=addr, cycle=cycle, position=pos):
                    self.assertEqual(sample.result()[0x300:0x304], expected)

    def test_end_of_primary_oam(self):
        self.check_carry(True)

    def test_latch_delay(self):
        self.check_carry(False)

    def test_key_and_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            rom = Path(tmp) / "test.nes"
            rom.write_bytes(image(program(0xF0, 1846)[0]))
            states, keys = [], []
            for copies in ("off", "on"):
                for setting in ("delayed", "ideal"):
                    state = Path(tmp) / "state"
                    key = Path(tmp) / "key"
                    again = Path(tmp) / "loaded"
                    done = ratnes("run", rom, "--cycles", 60, "--oam-carry", setting,
                                  "--oam-addr-copies", copies, "--save-state", state, "--save-key", key)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    states.append(state.read_bytes())
                    keys.append(key.read_bytes())
                    load = subprocess.run([RATNES, "pipe", rom], text=True, capture_output=True,
                                          input=f"load {state}\nsave {again}\nquit\n", timeout=30)
                    self.assertIn("ok loaded", load.stdout, load.stderr)
                    self.assertEqual(again.read_bytes(), states[-1])
            for versions in (states, keys):
                self.assertEqual(len(set(versions)), 4)
                changes = [v for v in zip(*versions) if len(set(v)) > 1]
                self.assertEqual(changes, [(0, 128, 1, 129)])
            for verb in ("run", "pipe"):
                self.assertGreater(ratnes(verb, rom, "--oam-carry", "unknown").returncode, 0)
