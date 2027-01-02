"""Drive both readers from the CPU, sample single-cycle edges and decode complete packets.

https://www.nesdev.org/wiki/Barcode_Battler
https://www.nesdev.org/wiki/INES_Mapper_157
https://ref.gs1.org/standards/genspecs/24.0.0/#page=259
"""
import unittest

from harness import ratnes
from test_board_fcg import Wire
from test_cart_pins import BusProbe, cartridge


def wait(body, cycles):
    """LDX, DEX, BNE. A taken crossing costs an extra cycle."""
    while cycles >= 20:
        cost = 6 if (len(body) + 2) // 256 != (len(body) + 5) // 256 else 5
        n = min(255, (cycles - 4) // cost)
        body.extend([0xA2, n, 0xCA, 0xD0, 0xFD])
        cycles -= 6 + (n - 1) * cost
    assert cycles >= 0 and cycles != 1
    if cycles & 1:
        body.extend([0x24, 0xFF])
        cycles -= 3
    body.extend([0xEA] * (cycles // 2))


def sampler(address, times):
    # First opcode fetch after seven reset cycles. LDA's fourth cycle
    # reads the device, then STA zp takes three more cycles.
    body = bytearray()
    now = 7
    for i, t in enumerate(times):
        wait(body, t - now - 3)
        body.extend([0xAD, address & 255, address >> 8, 0x85, i])
        now = t + 4
    return cartridge(157, body)


def uart(text):
    # Invert at the line. Decode with start and stop at the same time
    # as the payload so an omitted stop bit cannot go unnoticed.
    return [int(b) for c in text for b in "1" + f"{255 - ord(c):08b}"[::-1] + "0"]


# Number set A, B and C, written in the order encountered by the reader.
LEFT = "0001101 0011001 0010011 0111101 0100011 0110001 0101111 0111011 0110111 0001011".split()
EVEN = "0100111 0110011 0011011 0100001 0011101 0111001 0000101 0010001 0001001 0010111".split()
RIGHT = "1110010 1100110 1101100 1000010 1011100 1001110 1010000 1000100 1001000 1110100".split()
ROWS = "AAAAAA AABABB AABBAB AABBBA ABAABB ABBAAB ABBBAA ABABAB ABABBA ABBABA".split()


def symbol(code):
    half = len(code) // 2
    row = "AAAA" if half == 4 else ROWS[int(code[0])]
    left = "".join((LEFT if side == "A" else EVEN)[int(d)] for d, side in zip(code[-2*half:], row))
    right = "".join(RIGHT[int(d)] for d in code[-half:])
    return [1 - int(c) for c in "101" + left + "01010" + right + "101"]


class Barcode(BusProbe):
    def optical(self, code, levels, period=64, quiet=5, args=()):
        times = [period * i + period // 2 for i in range(len(levels))]
        got = self.sample(sampler(0x6000, times), len(times), "--device",
                          f"datach@{period}/{quiet}:{code}", *args, cycles=times[-1] + 20)
        self.assertEqual(got, [0x70 + 8 * bit for bit in levels])

    def test_ean8_and_13(self):
        for code in ("96385074", "4006381333931", "0036000291452"):
            self.assertEqual(len(symbol(code)), 67 if len(code) == 8 else 95)
            for input_code in (code, code[:-1]):
                with self.subTest(code=input_code):
                    self.optical(input_code, [1] * 5 + symbol(code) + [1] * 5 + [0, 0])

    def test_all_parity_rows(self):
        for n in range(10):
            # Rotate the other eleven digits to exercise every symbol.
            payload = str(n) + ("1234567890" * 3)[n:n + 11]
            check = -sum(int(c) * weight for c, weight in zip(payload, [1, 3] * 6)) % 10
            with self.subTest(payload=payload):
                self.optical(payload, symbol(payload + str(check)) + [0], quiet=0)

    def test_bit_edges_and_new_card(self):
        for offset in (-1, 0):
            times = [64 * i + offset for i in range(1, 7)]
            got = self.sample(sampler(0x7FFF, times), len(times), "--device", "datach@64/0:bits-101011")
            self.assertEqual(got, [0x77 + 8 * int(bit) for bit in ("101011" if offset < 0 else "010110")])
        times = [100, 10000, 32000, 50000, 62000, 80000, 93000]
        got = self.sample(sampler(0x6000, times), len(times), "--device",
                          "datach@25000/0:1=bits-110,2=bits-01", cycles=94000)
        self.assertEqual(got, [0x70, 0x70, 0x78, 0x78, 0x70, 0x70, 0x78])

    def test_datach_defaults(self):
        times = [100, 127999, 128999, 129999, 130999, 194999, 195999, 322999, 323999]
        got = self.sample(sampler(0x6000, times), len(times), "--device", "datach:96385074", cycles=325000)
        self.assertEqual(got, [0x78, 0x78, 0x70, 0x78, 0x70, 0x70, 0x78, 0x78, 0x70])

    def test_both_eeprom_acks_and_scanner(self):
        for external in (False, True):
            wire = Wire(external=external)
            wire.start()
            wire.send(0 if external else 0xA0)
            body = bytearray.fromhex("A9 00 8D 0F 80 AD 00 60 85 00")
            for command in wire.commands:
                if command.startswith("r "):
                    body.extend(bytes.fromhex("AD 00 60 85 01"))
                else:
                    _, addr, value = command.split()
                    body.extend([0xA9, int(value, 16), 0x8D, int(addr, 16) & 255, 0x80])
            body.extend(bytes.fromhex("AD 00 60 85 02 AD 17 40 85 03"))
            got = self.sample(cartridge(157, body, external), 4, "--device", "datach:bits-1",
                              "--device", "barcode-battler:32", "--console", "famicom")
            self.assertEqual(got, [0x78, 0x68, 0x78, 0x44])
        # Even with no reader script, writing an unused register cannot
        # fake a card on the bus.
        off = bytes.fromhex("A9 FF 8D 0F F0 AD 00 60 85 00")
        self.assertEqual(self.sample(cartridge(157, off), 1), [0x70])

    def test_battler_complete_serial_packets(self):
        for name, code, text in (
            ("barcode-battler", "4006381333931", "4006381333931EPOCH\r\n"),
            ("barcode-battler", "1234", "     00001234EPOCH\r\n"),
            ("barcode-battler@sunsoft", "123456789012", "0123456789012SUNSOFT"),
            ("barcode-battler", "ERROR", "ERROR        EPOCH\r\n"),
        ):
            times = [((2*i + 1) * 236250000) // (2 * 1200 * 132) for i in range(203)]
            got = self.sample(sampler(0x4017, times), len(times), "--device", f"{name}:{code}",
                              cycles=times[-1] + 16)
            with self.subTest(code=code):
                self.assertEqual([(b >> 2) & 1 for b in got], uart(text) + [0, 0, 0])

    def test_battler_bit_boundaries_all_clocks(self):
        code = "96385074"
        levels = uart("     " + code + "EPOCH\r\n") + [0]
        for region, hz, divisor in (("ntsc", 236250000, 132), ("pal", 212813700, 128),
                                    ("dendy", 212813700, 120)):
            step = 1200 * divisor
            for offset in (-1, 0):
                times = [(i * hz + step - 1) // step + offset for i in range(1, 201)]
                got = self.sample(sampler(0x4017, times), len(times), "--device", "barcode-battler:" + code,
                                  "--region", region, cycles=times[-1] + 20)
                with self.subTest(region=region, offset=offset):
                    self.assertEqual([(b >> 2) & 1 for b in got], levels[:-1] if offset < 0 else levels[1:])

    def test_reject_invalid_or_conflicting_readers(self):
        self.path.write_bytes(cartridge(157, b""))
        for spec in ("datach:96385075", "datach:4006381333932", "datach:123", "datach:bits-",
                     "datach@0/1:96385074", "datach:bits-12", "datach:2=bits-11,1=bits-0",
                     "barcode-battler:12345678901234", "barcode-battler:XX", "barcode-battler:"):
            with self.subTest(spec=spec):
                self.assertNotEqual(ratnes("run", self.path, "--cycles", 100, "--device", spec).returncode, 0)
        for left, right in (("datach:bits-0", "datach:bits-1"), ("barcode-battler:1", "mahjong:M")):
            r = ratnes("run", self.path, "--cycles", 100, "--device", left, "--device", right)
            self.assertNotEqual(r.returncode, 0)
        self.path.write_bytes(cartridge(159, b""))
        r = ratnes("run", self.path, "--cycles", 100, "--device", "datach:96385074")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(b"mapper 157", r.stderr)
