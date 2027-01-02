"""Inject a measured PPU startup image and read it back through CPU instructions.

https://www.nesdev.org/wiki/PPU_power_up_state
https://www.nesdev.org/wiki/PPU_OAM
https://www.nesdev.org/wiki/PPU_palettes
"""
import tempfile
import unittest
from pathlib import Path

from harness import ratnes
from test_host import make_rnm, parse_peeks, spin
from test_pipe import PipeSession, make_rom, set_ppu_addr, write_ppu_byte


def probe():
    # Two PPUSTATUS reads, then reads from both physical pages of CIRAM
    # (horizontal mirroring), OAM, and both halves of the palette.
    code = bytearray.fromhex("AD0220 8500 AD0220 8501")
    for i, addr in enumerate([0x2000, 0x27FF, 0x2800, 0x2FFF], 2):
        set_ppu_addr(code, addr)
        code.extend((0xAD, 7, 0x20, 0xAD, 7, 0x20, 0x85, i))
    for i, addr in enumerate([0, 2, 254, 255], 6):
        code.extend((0xA9, addr, 0x8D, 3, 0x20, 0xAD, 4, 0x20, 0x85, i))
    for i, addr in enumerate([0, 0x10, 0x14, 0x18, 0x1C, 0x1F], 10):
        set_ppu_addr(code, 0x3F00 + addr)
        code.extend((0xAD, 7, 0x20, 0x85, i))
    # Change one byte of each type so a subsequent reset is distinguishable
    # from the startup image being installed a second time.
    write_ppu_byte(code, 0x2000, 0xDE)
    write_ppu_byte(code, 0x3F10, 0x2D)
    code += bytes.fromhex("A900 8D0320 A9AD 8D0420")
    spin(code)
    return make_rom(code)


def picture():
    ciram = bytearray(2048)
    ciram[0], ciram[1023], ciram[1024], ciram[-1] = 0x12, 0x34, 0x56, 0x78
    oam = bytearray(256)
    oam[0], oam[2], oam[254], oam[-1] = 0x81, 0xFF, 0x1C, 0x42
    palette = bytes(range(0xC1, 0xE1))
    return b"\xA0" + ciram + oam + palette


READS = bytes.fromhex("A020 12345678 81E30042 010105090D20")


class PowerOnPicture(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.rom = Path(folder.name) / "read.nes"
        self.rom.write_bytes(probe())
        self.raw = self.rom.with_suffix(".bin")
        self.raw.write_bytes(picture())
        self.args = ("--power-on-ppu", str(self.raw), "--ppu-warmup", "off")

    def read(self, *args):
        peek = ",".join("%04X" % i for i in range(16))
        done = ratnes("run", self.rom, "--cycles", 1000, "--peek", peek, *args)
        self.assertEqual(done.returncode, 0, done.stderr)
        return bytes(parse_peeks(done.stdout).values())

    def pipe(self, *args):
        p = PipeSession(str(self.rom), args)
        self.addCleanup(p.close)
        return p

    def test_early_status_and_ordinary_zero_start(self):
        for flags, want in [((), "0000"), (("--power-on-vblank",), "8000"),
                            (("--power-on-sprite-overflow",), "2020"),
                            (("--power-on-vblank", "--power-on-sprite-overflow"), "A020")]:
            with self.subTest(flags=flags):
                self.assertEqual(self.read(*flags)[:2], bytes.fromhex(want))

    def test_physical_pages_and_attribute_and_palette_wiring(self):
        self.assertEqual(self.read(*self.args), READS)
        self.raw.write_bytes(b"\0" + picture()[1:])
        self.assertEqual(self.read(*self.args, "--power-on-vblank"), b"\x80\0" + READS[2:])
        self.assertEqual(self.read(*self.args, "--power-on-palette", "zero"), bytes(2) + READS[2:10] + bytes(6))

    def test_reset_preserves_written_bytes_and_snapshot_replays(self):
        p = self.pipe(*self.args)
        start = p.binary("snapshot 1")
        p.step()
        self.assertEqual(p.cmd("peek 0000 16"), "ok peek 0000 " + READS.hex().upper())
        self.assertTrue(p.cmd("reset").startswith("ok reset"))
        self.assertEqual(p.cmd("peek 0002 10"), "ok peek 0002 DE345678ADE300422D2D")
        self.assertTrue(p.cmd("recall 1").startswith("ok"))
        self.assertEqual(p.binary("snapshot 2"), start)
        p.step()
        self.assertEqual(p.cmd("peek 0000 16"), "ok peek 0000 " + READS.hex().upper())

    def test_file_beats_movie_and_survives_power_cycle(self):
        movie = self.rom.with_suffix(".rnm")
        movie.write_bytes(make_rnm(self.rom.read_bytes(), ["f . ........ -", "f p ........ -"],
                                  extra_headers=["power-on.palette blargg-nes"]))
        for args, palette in [(self.args, READS[10:]), (self.args + ("--power-on-palette", "zero"), bytes(6))]:
            with self.subTest(palette=palette):
                self.raw.write_bytes(picture())
                p = self.pipe(*args, "--movie", str(movie))
                self.raw.unlink()  # Power cycling does not reopen the image.
                for _ in range(2):
                    p.step_movie()
                    self.assertEqual(p.cmd("peek 0000 16"), "ok peek 0000 " + (READS[:10] + palette).hex().upper())

    def test_refuse_unrepresentable_recording_and_bad_data(self):
        for command, limit in [("run", ("--cycles", 1)), ("pipe", ())]:
            def reject(args, message):
                done = ratnes(command, self.rom, *limit, *args)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn(message, done.stderr)
            dest = self.rom.with_suffix(".rnm")
            for options in [self.args[:2], ("--power-on-vblank",), ("--power-on-sprite-overflow",)]:
                reject((*options, "--record", dest), b"--record cannot be used")
                self.assertFalse(dest.exists())
            for data in (b"", picture()[:-1], picture() + b"\0"):
                self.raw.write_bytes(data)
                reject(self.args[:2], b"2337 bytes")
            for status in (1, 0x40, 0xFF):
                self.raw.write_bytes(bytes([status]) + bytes(2336))
                reject(self.args[:2], b"bits 7 and 5")
            self.raw.unlink()
            reject(self.args[:2], b"cannot read --power-on-ppu")
