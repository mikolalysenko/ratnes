"""A pair of synthetic programs in Nintendo's two sets of ROM sockets.

https://www.nesdev.org/wiki/Vs._System
https://www.nesdev.org/wiki/INES_Mapper_099
https://www.nesdev.org/wiki/NES_2.0#PRG-ROM_Area
"""
import os
import re
import tempfile
import unittest
from pathlib import Path

from harness import ratnes
from screen_pictures import decode_png
from test_clock_edges import POSITIONS, movie


def lohi(n):
    return n.to_bytes(2, "little")


def store(addr, value):
    return bytes([0xA9, value, 0x8D]) + lohi(addr)  # LDA #value, STA addr


def copy(addr, dest):
    return b"\xAD" + lohi(addr) + b"\x8D" + lohi(dest)  # LDA addr, STA dest


def pause(cycles):
    return b"\xEA" * (cycles // 2)


def program(code, irq=b"", size=32, fill=0):
    # The reset handler and the IRQ handler run in the last 8 KiB socket,
    # even when the other three ROMs are missing.
    mem = bytearray([fill] * (size * 1024))
    stop = b"\x4C\x00\xE4"
    start = bytes.fromhex("78 D8 A2 FF 9A") + code + stop
    assert len(start) <= 0x200 and len(irq) < 0x1FD
    at = len(mem) - 8192
    mem[at:at + len(start)] = start
    mem[at + 512:at + 515 + len(irq)] = irq + stop
    mem[at + 1024:at + 1027] = stop
    mem[-6:] = lohi(0xE400) + lohi(0xE000) + lohi(0xE200)
    return bytes(mem)


def board(main, sub, hardware=5, chr_pages=(0x15, 0x29, 0x32, 0x46), battery=False):
    size = len(main) + len(sub)
    header = bytearray(b"NES\x1A" + bytes(12))
    if size == 40960:
        header[4], header[9] = 13 * 4 + 2, 0x0F  # 2**13 times five.
    else:
        assert size % 16384 == 0
        header[4] = size // 16384
    header[5] = len(chr_pages)
    header[6], header[7] = 0x32 if battery else 0x30, 0x69
    header[10] = 0x50 if battery else 5
    header[13] = hardware << 4
    return bytes(header) + main + sub + b"".join(bytes([v]) * 8192 for v in chr_pages)


class DualSystem(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.rom = self.folder / "two.nes"

    def play(self, image, *args, cycles=2000):
        self.rom.write_bytes(image)
        return ratnes("run", os.fspath(self.rom), "--cycles", cycles, *args)

    def read(self, image, count, *args, cycles=2000):
        targets = ["%04X" % (0x300 + i) for i in range(count)]
        r = self.play(image, "--peek", ",".join(targets), *args, cycles=cycles)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = dict(re.findall(rb"peek ([0-9A-F]{4})=([0-9A-F]{2})", r.stdout))
        return [int(got[k.encode()], 16) for k in targets]

    def test_switch_and_interrupt_handshake(self):
        # Both programs inhibit APU frame interrupts. Sub deposits $5A at
        # reset, releases main's IRQ, then waits to be interrupted.
        no_apu = store(0x4017, 0x40)
        main = no_apu + copy(0x6000, 0x300) + pause(84)
        main += store(0x4016, 2) + copy(0x7800, 0x301) + store(0x7FFF, 0xA5)
        main += pause(140) + store(0x4016, 0) + b"\x58"  # CLI, then spin
        # Sub's acknowledgement is an interrupt. Take the chip back
        # before reading through a third mirror at $6802.
        main_irq = store(0x4016, 2) + copy(0x6802, 0x302)
        sub = no_apu + store(0x6000, 0x5A) + store(0x4016, 2) + pause(120)
        sub += copy(0x7FFF, 0x300) + store(0x67FF, 0xFF) + b"\x58"
        sub_irq = copy(0x67FF, 0x301) + store(0x7002, 0x3C) + store(0x4016, 0)
        image = board(program(main, main_irq), program(sub, sub_irq))
        # An unmapped read sees the last byte of the LDA instruction.
        for parity in ("0", "1"):
            flags = ("--power-on-get-first", parity)
            self.assertEqual(self.read(image, 3, *flags), [0x60, 0x5A, 0x3C])
            self.assertEqual(self.read(image, 2, "--vs-side", "sub", *flags), [0x7F, 0xA5])

    def test_panel_identity_and_partner_input(self):
        # Put the sub board's two registers into shared RAM. The switches
        # are independent. D7 of the first register identifies the CPU.
        main = store(0x4016, 1) + copy(0x4016, 0x300) + copy(0x4017, 0x301)
        main += pause(120) + store(0x4016, 2) + copy(0x6000, 0x302) + copy(0x6001, 0x303)
        sub = store(0x4016, 1) + copy(0x4016, 0x6000) + copy(0x4017, 0x6001)
        image = board(program(main), program(sub))
        got = self.read(image, 4, "--panel", "dip=05,coin=0", "--peer-panel", "dip=FA,coin2=0,service=0-2",
                        "--peer-pads", "01/01,1=00/00")
        self.assertEqual(got, [0x28, 4, 0xD5, 0xF9])

    def test_access_during_handoff(self):
        # Put the sub read on the main write, one cycle later, and two
        # cycles later. The first access still reaches RAM. The second
        # depends on whether OUT1 has seen a GET. The last sees open bus.
        # Both CPUs start with the same seven reset cycles, then the
        # eight cycles of the reset handler and two six-cycle stores.
        main = program(store(0x4017, 0x40) + store(0x4016, 2))
        for parity in ("0", "1"):
            got = []
            for delay in (b"\xEA", b"\x24\x00", b"\xEA\xEA"):
                sub = program(store(0x6000, 0xC8) + delay + copy(0x6000, 0x300))
                image = board(main, sub)
                got += self.read(image, 1, "--vs-side", "sub", "--power-on-get-first", parity)
            self.assertEqual(got, [0xC8, 0x60 if parity == "1" else 0xC8, 0x60])

    def test_program_sockets_and_raid_layout(self):
        body = copy(0x8000, 0x300) + copy(0xA000, 0x301) + copy(0xC000, 0x302)
        for size, expected in ((8, [0x80, 0xA0, 0xC0]), (16, [0x80, 0xA0, 0xA7]),
                               (24, [0x80, 0xA7, 0xA7]), (32, [0xA7] * 3)):
            with self.subTest(size=size):
                image = board(program(body, size=size, fill=0xA7), program(body, size=size, fill=0xB3))
                self.assertEqual(self.read(image, 3), expected)
                self.assertEqual(self.read(image, 3, "--vs-side", "sub"),
                                 [0xB3 if v == 0xA7 else v for v in expected])
        # Type 6 has a dummy program in just the last socket of side two.
        sub = store(0x6000, 0xB1) + body
        main = pause(40) + store(0x4016, 2) + body + copy(0x6000, 0x303)
        raid = board(program(main, fill=0x39), program(sub, size=8), hardware=6, chr_pages=(1, 2))
        self.assertEqual(self.read(raid, 4), [0x39, 0x39, 0x39, 0xB1])
        self.assertEqual(self.read(raid, 3, "--vs-side", "sub"), [0x80, 0xA0, 0xC0])

    def test_chr_banks(self):
        # https://www.nesdev.org/wiki/NES_2.0#CHR-ROM_Area
        def tile(bank, slot):
            return (store(0x4016, bank << 2) + store(0x2006, 0) * 2 +
                    bytes.fromhex("AD 07 20") + copy(0x2007, slot))

        # The programs select opposite banks at the same time.
        main = program(tile(0, 0x300) + tile(1, 0x301))
        sub = program(tile(1, 0x300) + tile(0, 0x301))
        for pages in ((0x15, 0x29), (0x15, 0x29, 0x32, 0x46)):
            with self.subTest(pages=pages):
                image = board(main, sub, chr_pages=pages)
                self.assertEqual(self.read(image, 2, "--ppu-warmup", "off"), list(pages[:2]))
                self.assertEqual(self.read(image, 2, "--ppu-warmup", "off", "--vs-side", "sub"), list(pages[-2:][::-1]))

    def test_watchdog_on_sub_resets_both_cpus(self):
        # https://www.nesdev.org/wiki/Vs._System#Registers
        # INC $0300 records each reset. Polling only on the main side
        # must not keep either CPU running.
        boot = bytes.fromhex("EE 00 03")
        spin = program(boot)
        poll = program(boot + bytes.fromhex("AD 17 40 4C 08 E0"))
        for side in ("main", "sub"):
            self.assertEqual(self.read(board(poll, spin), 1, "--vs-side", side, cycles=2300000), [2])
            self.assertEqual(self.read(board(spin, poll), 1, "--vs-side", side, cycles=2300000), [1])

    def test_save_follows_the_ram(self):
        save = self.folder / "battery.sav"
        sub = program(copy(0x6000, 0x301) + store(0x6001, 0x99))
        for claim in (False, True):
            code = pause(50) + (store(0x4016, 2) if claim else b"")
            image = board(program(code + copy(0x6000, 0x300)), sub, battery=True)
            saved = bytearray(2048)
            saved[0] = 0x37
            save.write_bytes(saved)
            self.assertEqual(self.read(image, 1, "--save-ram", str(save)), [0x37 if claim else 0x60])
            saved[1] = 0x99
            self.assertEqual(save.read_bytes(), bytes(saved))
            self.assertEqual(self.read(image, 2, "--save-ram", str(save), "--vs-side", "sub")[1], 0x37)
            self.assertEqual(save.read_bytes(), bytes(saved))

    def test_power_cycle_reconnects_ram_and_resumes_peer_script(self):
        # The sub side increments RAM at each boot and copies in the
        # current A button. Each time the main side takes the chip away.
        save = self.folder / "battery.sav"
        save.write_bytes(bytes(2048))
        sub = bytes.fromhex("EE 00 60") + store(0x4016, 1) + copy(0x4016, 0x6001)
        main = pause(90) + store(0x4016, 2) + copy(0x6000, 0x300) + copy(0x6001, 0x301)
        image = board(program(main), program(sub), battery=True)
        mov = self.folder / "reset.rnm"
        mov.write_text(movie(POSITIONS[0], 1) + "f p - -\nf . - -\n", encoding="ascii")
        got = self.read(image, 2, "--save-ram", str(save), "--movie", str(mov),
                        "--peer-pads", "00/00,1=01/01", "--peer-panel", "coin=1", cycles=60000)
        self.assertEqual(got, [2, 0xA1])
        self.assertEqual(save.read_bytes(), bytes([2, 0xA1]) + bytes(2046))

    def test_two_screens(self):
        def paint(color):
            # $2007 increments v to $3F01. Leave palette space so forced
            # blank shows $3F00 on both RGB PPUs.
            # https://www.nesdev.org/wiki/PPU_palettes#The_background_palette_hack
            return program(store(0x2006, 0x3F) + store(0x2006, 0) + store(0x2007, color) + store(0x2006, 0) * 2)

        image = board(paint(0x14), paint(0x21))
        main, sub, other = [self.folder / (name + ".png") for name in ("main", "sub", "other")]
        r = self.play(image, "--png", str(main), "--peer-png", str(other), "--ppu-warmup", "off", cycles=60000)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.play(image, "--png", str(sub), "--vs-side", "sub", "--ppu-warmup", "off", cycles=60000)
        self.assertEqual(r.returncode, 0, r.stderr)
        # 2C03 $14 = 507, $21 = 357 in octal RGB.
        # https://www.nesdev.org/wiki/PPU_palettes#RGB
        self.assertEqual(decode_png(main.read_bytes())[2][120][128], (182, 0, 255))
        self.assertEqual(decode_png(sub.read_bytes())[2][120][128], (109, 182, 255))
        self.assertEqual(sub.read_bytes(), other.read_bytes())
        self.assertNotEqual(main.read_bytes(), other.read_bytes())

    def test_invalid_options_and_layouts(self):
        p = program(b"")
        pair = board(p, p)
        for args in (("--vs-side", "left"), ("--peer-pads", "01/100"), ("--peer-pads", "3=1/2,2=1/2"),
                     ("--peer-panel", "bad"), ("--save-state", self.rom.with_suffix(".state")),
                     ("--png", "same.png", "--peer-png", "same.png")):
            r = self.play(pair, *map(str, args))
            self.assertNotEqual(r.returncode, 0, args)
        self.assertNotEqual(self.play(board(p, p, hardware=0), "--vs-side", "sub").returncode, 0)
        self.assertNotEqual(self.play(board(p, p, chr_pages=(1, 2, 3))).returncode, 0)
        self.assertNotEqual(self.play(board(p, program(b"", size=8), hardware=5)).returncode, 0)
