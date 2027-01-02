"""Tests for NROM-368 (mapper 0, 46 KiB at $4800-$FFFF plus 2 KiB of padding).

Hardware reference:
- https://www.nesdev.org/wiki/NROM-368
"""
import os
import subprocess
import tempfile
import unittest

import host_screen
from cart_helpers import info_cmd, nes2, parse_info, run_cartcheck
from harness import STATECHECK, ines, need, ratnes


def _make_nrom368_prg():
    """Build a 49152-byte (3 x 16 KiB) NROM-368 PRG image:
    - 0x0000..0x0800: ignored padding (0xEE)
    - 0x0800..0xC000: unique bytes mapped linearly to CPU $4800-$FFFF."""
    buf = bytearray([0xEE] * 2048)
    for addr in range(0x4800, 0x10000):
        buf.append(((addr >> 8) ^ (addr & 0xFF)) & 0xFF)
    buf[0x4000:0x4003] = bytes([0x4C, 0x00, 0x80])
    buf[0xBFFC] = 0x00
    buf[0xBFFD] = 0x80
    return bytes(buf)


def padded_program():
    """Execute from the bottom of the extension and read all three banks."""
    prg = bytearray(_make_nrom368_prg())
    prg[0x0800:0x0800 + 18] = bytes.fromhex(
        "AD 00 60 85 20 AD 00 80 85 21 AD F9 FF 85 22 4C 0F 48")
    prg[-6:] = b"\x00\x48" * 3
    return ines(prg, bytes(8192))


class Nrom368Tests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write_rom(self, image, name="test.nes"):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as out:
            out.write(image)
        return path

    def check_cmds(self, image, cmds, name="test.nes"):
        path = self.write_rom(image, name)
        done = run_cartcheck(path, "\n".join(cmds) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout.decode("ascii").splitlines()

    def test_nrom368_linear_mapping_and_open_bus(self):
        prg = _make_nrom368_prg()
        for label, img in (
            ("nes2", nes2(prg, mapper=0, prg_ram_shift=0)),
            ("ines", ines(prg, mapper=0)),
        ):
            with self.subTest(fmt=label):
                out = self.check_cmds(img, [
                    "r 47FF", "r 4800", "r 5FFF", "r 6000", "r 7FFF",
                    "r 8000", "r BFFF", "r FFFB", "r FFFC", "r FFFD", "r FFFF",
                ], name=f"nrom368_{label}.nes")
                self.assertEqual(out, [
                    "--", "48", "A0", "60", "80",
                    "4C", "40", "04", "00", "80", "00",
                ])

    def test_nrom368_savestate_roundtrip(self):
        prg = _make_nrom368_prg()
        for img in (nes2(prg, mapper=0, prg_ram_shift=0), ines(prg),
                    nes2(prg, mapper=474, submapper=1), nes2(prg, mapper=474)):
            path = self.write_rom(img, "nrom368_state.nes")
            done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr)

    def test_info_normalizes_only_the_wiring(self):
        prg = _make_nrom368_prg()
        for img, fmt, ram in ((ines(prg), "ines", "8192"), (nes2(prg), "nes2", "0")):
            result = info_cmd(self.write_rom(img))
            self.assertEqual(result.returncode, 0, result.stderr)
            fields = dict(parse_info(result.stdout))
            self.assertEqual([fields[k] for k in ("format", "mapper", "submapper", "prg_rom", "prg_ram")],
                             [fmt, "474", "1", "49152", ram])

    def test_run_from_4800_and_search(self):
        path = self.write_rom(padded_program())
        run = ratnes("run", path, "--frames", 3, "--peek", "0020", "--peek", "0021", "--peek", "0022")
        self.assertEqual(run.returncode, 0, run.stderr)
        for key in (b"0020=60", b"0021=4C", b"0022=06"):
            self.assertIn(key, run.stdout)
        result = ratnes("search", path, "--buttons", "-,A", "--beam", 2, "--threads", 2,
                        "--score", "0020", "--goal", "eq:0020:60", "--max-depth", 2)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b"found depth 1", result.stdout)

    def test_rom_instead_of_ram_and_header_mirroring(self):
        prg = _make_nrom368_prg()
        for vertical in (0, 1):
            for img in (nes2(prg, mirroring=vertical), ines(prg, flags6=vertical)):
                out = self.check_cmds(img, [
                    "w 6000 FF", "w 7FFF AA", "w 8000 FF", "r 6000", "r 7FFF", "r 8000",
                    "pw 2000 11", "pw 2C00 22", "pr 2400", "pr 2800",
                ])
                self.assertEqual(out, ["60", "80", "4C"] + (["22", "11"] if vertical else ["11", "22"]))

    def test_conflicting_headers_keep_the_original_board(self):
        prg = _make_nrom368_prg()
        for img in (nes2(prg, trainer=bytes(512)), nes2(prg, battery=True),
                    nes2(prg, prg_ram_shift=7), nes2(prg, prg_nvram_shift=7),
                    ines(prg, flags6=2), ines(prg[:32768])):
            self.assertEqual(self.check_cmds(img, ["r 4800", "r 8000"]), ["--", "EE"])

    def test_screen_rejects_a_missing_line_or_shifted_character(self):
        name = "nrom368/test1.nes"
        rows = host_screen.nrom368_screen()
        for change in (b"", b"." * 32, b"..." + rows[2][2:-1].encode()):
            rows[2] = change.decode()
            outcome = host_screen.classify_screen(0, "\n".join(rows).encode(), rel=name)
            self.assertTrue(outcome.startswith("fail "))

    def test_nrom368_test1_rom_runs(self):
        rom_path = need(self, "nes-test-roms", "nrom368", "test1.nes")
        done = ratnes("run", rom_path, "--screen", "--cycles", 2000000)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode().splitlines(), host_screen.nrom368_screen())


if __name__ == "__main__":
    unittest.main()
