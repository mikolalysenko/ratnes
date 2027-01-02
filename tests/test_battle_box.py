"""Drive both TC89102s with real BIT, LDA and STA instructions.

https://www.nesdev.org/wiki/Battle_Box
https://forums.nesdev.org/viewtopic.php?t=22685
https://www.kontest.ru/datasheet/toshiba/tc89101p.pdf pp. 3-7
"""
from pathlib import Path
import re
import tempfile
import unittest

from harness import ratnes
from test_devices import P1, P2, read, store, wait
from test_readers import once

HIGH, LOW = store(1), store(0)
BIT = bytes.fromhex("2C 17 40")
SWAP = HIGH + BIT + LOW
RESELECT = SWAP * 2


def send(value, n=16):
    # Loop until the bit on D4 differs from the desired bit. The last
    # BIT has toggled the JK flip-flop to the level that we want.
    body = bytearray()
    for i in range(n):
        branch = 0xD0 if (value >> i) & 1 else 0xF0
        body.extend(bytes.fromhex("A9 10") + BIT + bytes([branch, 0xFB]) + HIGH + LOW)
    return bytes(body)


def command(code, address=0):
    return send(code * 256 + address)


ENABLE = command(9)
DISABLE = command(11)
ERASE = command(12)
POLL = command(13)


def program(address, value):
    return command(6, address) + send(value)


def fetch(address):
    # D0 is on the pins immediately after falling edge 16. Clock
    # through a full word and one more bit to see DO release.
    return command(1, address) + (read(P2) + HIGH + LOW) * 16 + read(P2)


def invert(value):
    return [8 if value & (1 << i) == 0 else 0 for i in range(16)] + [0]


class BattleBox(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.rom = Path(folder.name) / "battle.nes"
        self.file = Path(folder.name) / "battle.sav"

    def play(self, body, n, *args, mask=8, cycles=20000):
        self.rom.write_bytes(once(body))
        where = [b"02FE"] + [b"%04X" % (0x300 + i) for i in range(n)]
        proc = ratnes("run", self.rom, "--console", "famicom", "--cycles", cycles,
                      "--battle-box", self.file, "--peek", b",".join(where).decode(), *args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        got = dict(re.findall(rb"peek ([0-9A-F]{4})=([0-9A-F]{2})", proc.stdout))
        self.assertEqual(got[b"02FE"], b"59", "the CPU did not finish the transfer")
        return [int(got[x], 16) & mask for x in where[1:]]

    def test_4027_returns_old_level_and_only_oe2_toggles_it(self):
        for pins in range(4):
            with self.subTest(pins=pins):
                body = read(P2) + read(P1) + read(P2) + read(P2)
                first = (pins & 2) << 3
                self.assertEqual(self.play(body, 4, "--battle-start", pins, mask=24),
                                 [first, 0, first ^ 16, first])

    def test_read_low_bit_first_from_both_chips(self):
        raw = bytearray(512)
        raw[0:2] = b"\x06\xA1"
        raw[510:512] = b"\x17\x43"
        self.file.write_bytes(raw)
        for pins in range(4):
            with self.subTest(pins=pins):
                first = SWAP if pins & 1 else b""
                body = first + fetch(0) + SWAP + fetch(127)
                self.assertEqual(self.play(body, 34, "--battle-start", pins), invert(0xA106) + invert(0x4317))
                self.assertEqual(self.file.read_bytes(), raw)

    def test_enable_is_local_and_program_survives_power_off(self):
        body = ENABLE + SWAP + program(51, 0x1094) + SWAP + program(81, 0xB354)
        self.play(body, 0)
        raw = bytearray([255] * 512)
        raw[162:164] = b"\x54\xB3"
        self.assertEqual(self.file.read_bytes(), raw)
        self.assertEqual(self.play(fetch(81) + SWAP + fetch(51), 34), invert(0xB354) + invert(0xFFFF))
        self.play(program(81, 0), 0)
        self.assertEqual(self.file.read_bytes(), raw)

    def test_disable_and_aborted_program_leave_old_contents(self):
        raw = bytes(range(256)) * 2
        self.file.write_bytes(raw)
        # The rising edge in SWAP still clocks one bit into the old
        # chip, leaving exactly fifteen data bits before deselection.
        body = ENABLE + RESELECT + command(6, 8) + send(0, 14) + RESELECT
        body += DISABLE + RESELECT + program(5, 0) + RESELECT + ERASE
        self.play(body, 0)
        self.assertEqual(self.file.read_bytes(), raw)

    def test_erase_targets_selected_chip_only(self):
        for blank in (0, 1):
            raw = bytes(range(256)) * 2
            self.file.write_bytes(raw)
            self.play(SWAP + ENABLE + RESELECT + ERASE, 0, "--battle-blank", blank)
            self.assertEqual(self.file.read_bytes(), raw[:256] + bytes([255 * blank]) * 256)

    def test_busy_monitor_changes_without_another_clock(self):
        body = ENABLE + RESELECT + program(1, 0x4321) + RESELECT
        body += POLL + read(P2) + wait(3000) + read(P2) + RESELECT + fetch(1)
        self.assertEqual(self.play(body, 19, "--battle-time", 2200), [8, 0] + invert(0x4321))

    def test_program_is_ignored_while_busy_and_other_chip_is_ready(self):
        body = ENABLE + RESELECT + ERASE + SWAP + POLL + read(P2)
        body += SWAP + program(0, 0x1234) + RESELECT + POLL + read(P2)
        self.assertEqual(self.play(body, 2, "--battle-time", "0/6000"), [0, 8])
        self.assertEqual(self.file.read_bytes(), bytes([255]) * 512)

    def test_zero_program_latency_repeated_write_replaces_ones_and_zeros(self):
        body = ENABLE + RESELECT + program(21, 0x00FF) + RESELECT + program(21, 0xFF00)
        self.assertEqual(self.play(body + RESELECT + fetch(21), 17, "--battle-time", 0), invert(0xFF00))
        self.assertEqual(self.file.read_bytes()[42:44], b"\x00\xFF")

    def test_invalid_files_and_options_do_not_overwrite_files(self):
        self.rom.write_bytes(once(b""))
        cmd = ("run", self.rom, "--cycles", 30)
        self.file.write_bytes(b"short")
        self.assertNotEqual(ratnes(*cmd, "--battle-box", self.file).returncode, 0)
        self.assertEqual(self.file.read_bytes(), b"short")
        self.file.unlink()
        for args in [("--battle-time", "3/4/5"), ("--battle-time", "4294967296"), ("--battle-blank", "2"),
                     ("--battle-start", "4"), ("--device", "party-tap:1"), ("--turbo-file", self.file),
                     ("--save-state", self.file), ("--record", self.file)]:
            with self.subTest(args=args):
                self.assertNotEqual(ratnes(*cmd, "--battle-box", self.file, *args).returncode, 0)
                self.assertFalse(self.file.exists())
        self.assertNotEqual(ratnes(*cmd, "--battle-start", 0).returncode, 0)
