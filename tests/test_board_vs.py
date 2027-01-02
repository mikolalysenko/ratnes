"""Tests for the Vs. System's boards: its own, mapper 99 (`crates/cart/src/board/lone.rt`), and Namco's, which
have a chip beside a 108 (`crates/cart/src/board/paged_key.rt`).

What they expect is worked out from https://www.nesdev.org/wiki/INES_Mapper_099 and
https://www.nesdev.org/wiki/Vs._System. They pin those texts, not a console.
"""
import os
import re
import tempfile
import unittest

from cart_helpers import BoardCase, info_cmd, nes2, parse_info
from harness import ines, ratnes
from test_board_mmc1multi import rom
from test_board_mmc3ext import READ_PRG, TABLES, prg_rom
from test_board_mmc5 import _Asm


def image(prg=4, chr_pages=2, **more):
    size = {1: (13, 0), 2: (14, 0), 3: (13, 1), 4: (15, 0), 5: (13, 2), 6: (14, 1)}[prg]
    return nes2(prg_rom(prg), rom(2 * chr_pages, 4096), mapper=99, prg_exp=size, **more)


class VsBoardTests(BoardCase):
    def pages(self, prg, *cmds):
        got = self.run_cmds(image(prg), [*cmds, *READ_PRG])
        return [None if low == "--" else int(low, 16) for low in got[-8::2]]

    def test_prg(self):
        """Only the first socket's ROM can be a larger one, whose other half comes last in the image."""
        for data, page in (("04", 4), ("FF", 4), ("00", 0), ("FB", 0)):
            self.assertEqual(self.pages(5, "out " + data), [page, 1, 2, 3])
            self.assertEqual(self.pages(6, "out " + data), [page, 1, 2, 3])
            self.assertEqual(self.pages(4, "out " + data), [0, 1, 2, 3])
        self.assertEqual(self.pages(5), [0, 1, 2, 3])
        self.assertEqual(self.pages(5, "w 4016 04", "w 8000 04"), [0, 1, 2, 3])

    def test_empty_prg_sockets(self):
        """An image too small for the four sockets isn't there twice."""
        self.assertEqual(self.pages(3), [None, 0, 1, 2])
        self.assertEqual(self.pages(2, "out 04"), [None, None, 0, 1])
        self.assertEqual(self.pages(1), [None, None, None, 0])

    def test_chr(self):
        """The same pin picks 8 KiB of CHR; from an empty socket the PPU reads the address's low byte."""
        read = ["pr 0100", "pr 1100"]
        got = self.run_cmds(image(), [*read, "out 04", *read, "out 03", *read, "out 05", *read])
        self.assertEqual(got, "00 01 02 03 00 01 02 03".split())
        got = self.run_cmds(image(chr_pages=1), [*read, "out 04", *read, "pr 0A7E", "pr 1FA5", "out 00", *read])
        self.assertEqual(got, "00 01 00 00 7E A5 00 01".split())

    def test_ram(self):
        """2 KiB, four times over, even if the header asks for more."""
        for more in ({"prg_ram_shift": 5}, {"prg_ram_shift": 7}, {"prg_ram_shift": 0}):
            got = self.run_cmds(image(**more), ["w 6123 5A", "r 6123", "r 6923", "r 7123", "r 7923", "r 6124"])
            self.assertEqual(got, ["--"] * 5 if more == {"prg_ram_shift": 0} else ["5A"] * 4 + ["00"])

    def test_four_screens(self):
        """The nametables' RAM is the console's own, so no header changes it."""
        fill = ["pw %d%d00 %02X" % (2, low, value) for low, value in ((0, 0x11), (4, 0x22), (8, 0x33))] + ["pw 2C00 44"]
        for rom_image in (image(mirroring=0), image(mirroring=1), image(four_screen=True),
                          ines(prg_rom(4), rom(1, 8192), mapper=99)):
            self.assertEqual(self.run_cmds(rom_image, fill + TABLES), "11 22 33 44".split())

    def test_four_screens_with_any_mapper(self):
        """The games on other boards have the same console behind them, so MMC1's mirroring does nothing."""
        fill = ["pw %d%d00 %02X" % (2, low, value) for low, value in ((0, 0x11), (4, 0x22), (8, 0x33))] + ["pw 2C00 44"]
        for name in ("ines", "nes2"):
            for mapper in (1, 2, 151):
                plain = ines(prg_rom(4), rom(1, 8192), mapper=mapper) if name == "ines" else nes2(
                    prg_rom(4), rom(1, 8192), mapper=mapper)
                vs = bytearray(plain)
                vs[7] |= 1  # The console: https://www.nesdev.org/wiki/NES_2.0#Header
                with self.subTest(header=name, mapper=mapper):
                    self.assertEqual(self.run_cmds(bytes(vs), fill + TABLES), "11 22 33 44".split())
                    self.assertNotEqual(self.run_cmds(plain, fill + TABLES), "11 22 33 44".split())

    def test_program(self):
        """A program's own write to $4016 reaches the board, beside the controllers' strobe."""
        a = _Asm(0xE200)
        a.sei(), a.cld(), a.ldx_imm(0xFF), a.txs()
        a.ldx_imm(0)
        for value in (0x00, 0x04, 0x03, 0x05):
            a.lda_imm(value), a.sta_abs(0x4016)
            a.lda_abs(0x8100), a.emit(0x95, 0x10), a.inx()
        a.label("end")
        a.jmp("end")
        prg = bytearray(prg_rom(5))
        code = a.finish()
        prg[3 * 8192 + 0x200:3 * 8192 + 0x200 + len(code)] = code
        prg[3 * 8192 + 0x1FFA:3 * 8192 + 0x2000] = a.labels["end"].to_bytes(2, "little") + b"\x00\xE2" + b"\x00\xE2"
        path = self.rom(nes2(bytes(prg), rom(1, 8192), mapper=99, prg_exp=(13, 2)))
        done = ratnes("run", path, "--frames", 1, "--peek", "0010,0011,0012,0013")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.decode().split()[-7::2], ["0010=00", "0011=04", "0012=00", "0013=04"])



# What the chip marked 127 gave on a board, read off the photograph of a screen that
# https://forums.nesdev.org/viewtopic.php?p=179715#p179715 links to.
CHIP_127 = bytes.fromhex("""
    FFFDF5F4B4B4A62E2F6F6F7DD5D49494 862E2F6F6B79D1D0929E8D656434B0A2
    0A0B4965769E9FCF4B59F1F4B69A8963 6A3BFFED57DA99F5E61EBFEF6B79D1F4
    B69A8D676E3FF9E75C91D2AE3DC56434 B0822A0F4D61769C95C00618A36C275A
    8971C21A9FED457298B5E20813EE2977 C815F68A1BEF4F7FFBD9F5D092BEAB6D
    6570B6B8834C077EAD75C61C91E20A3D C5643298836E0957E835D68A1BEF4B7B
    FFDDF3DA99F5E036BEAB6D6358B7FC85 568E3DE76A1DF5C23A99C76C37DAAF79
    C75AB9F7CE3BDFEF79F3DCB5F28C31E6 2C35E0063C834C275C8574821C836A0D
    71C036988140261AAD61461A99E1461A 9FED635A99F5E0129AAF6D6152BCB5C0
    0014A62C21460E39C1421C97CC215086""")
# What *TKO Boxing* wants of the chip marked 126: https://problemkaputt.de/everynes.htm#vssystemprotections
CHIP_126 = bytes.fromhex("FFBFB7979717574F6F6BEBA9B1909414 564E6F6BEBA9B190D45C3E2687831351")


def namco(hardware, console=1, mapper=206):
    """Mapper 206 with the header of a Vs. System whose byte 13 has `hardware` in its high half."""
    whole = bytearray(nes2(prg_rom(16), rom(64, 1024), mapper=mapper))
    whole[7] |= console
    whole[13] = hardware << 4
    return bytes(whole)


class ProtectionTests(BoardCase):
    def numbers(self, hardware, count, *before):
        got = self.run_cmds(namco(hardware), [*before, "r 5E00"] + ["r 5E01"] * count)
        self.assertEqual(got[-count - 1], "--")
        return bytes(int(one, 16) for one in got[-count:])

    def test_numbers(self):
        self.assertEqual(self.numbers(1, len(CHIP_127)).hex(), CHIP_127.hex())
        self.assertEqual(self.numbers(2, len(CHIP_126)).hex(), CHIP_126.hex())

    def test_start_again(self):
        """A read of $5E00 starts the numbers again from any place among them."""
        for hardware, numbers in ((1, CHIP_127), (2, CHIP_126)):
            for some in (1, 9, 40):
                self.assertEqual(self.numbers(hardware, 32, *["r 5E01"] * some), numbers[:32])

    def test_addresses(self):
        """The board's chip answered at $5600 and $5601 too, and nowhere else from $5000 to $5FFF."""
        for hardware, numbers in ((1, CHIP_127), (2, CHIP_126)):
            others = ["r %04X" % at for at in (0x5000, 0x5001, 0x5401, 0x5603, 0x5A01, 0x5E02, 0x5E03, 0x5E81, 0x5F01)]
            got = self.run_cmds(namco(hardware), ["r 5600", "r 5601", *others, "r 5E01", "r 5601"])
            self.assertEqual(got, ["--", "%02X" % numbers[0]] + ["--"] * 9 + ["%02X" % n for n in numbers[1:3]])

    def test_xevious(self):
        """The two questions of *Super Xevious*, and the answers that let it start."""
        answers = ["r 54FF", "r 5678", "r 578F", "r 5567"]
        got = self.run_cmds(namco(3), ["w 5098 38", "w 5132 9E", "w 5263 22", "w 5300 90", *answers,
                                       "w 5056 44", "w 51C8 72", "w 526A 9A", "w 5300 FE", *answers, "r 5300", "r 5800"])
        self.assertEqual(got, "05 01 89 37 05 00 D1 3E -- --".split())

    def test_info_calls_the_third_experimental(self):
        for hardware, said in ((0, "no"), (1, "no"), (2, "no"), (3, "yes")):
            with self.subTest(hardware=hardware):
                done = info_cmd(self.rom(namco(hardware)))
                self.assertEqual(dict(parse_info(done.stdout))["experimental"], said)

    def test_only_where_the_header_says(self):
        reads = ["r 5E00", "r 5E01", "r 54FF", "r 5678"]
        for rom_image in (namco(0), namco(1, console=0), namco(4), namco(1, mapper=88), namco(3, mapper=99)):
            self.assertEqual(self.run_cmds(rom_image, reads), ["--"] * 4)

    def test_banks(self):
        """The chip changes nothing of the 108."""
        setup = []
        for reg, value in enumerate((0x04, 0x0A, 0x10, 0x11, 0x12, 0x13, 0x03, 0x05)):
            setup += ["w 8000 %02X" % reg, "w 8001 %02X" % value]
        reads = READ_PRG + ["pr %04X" % (0x400 * slot + 0x100) for slot in range(8)]
        plain = self.run_cmds(namco(0), setup + reads)
        self.assertEqual(plain[-8:], "04 05 0A 0B 10 11 12 13".split())
        for hardware in (1, 2, 3):
            self.assertEqual(self.run_cmds(namco(hardware), setup + ["r 5E00", "r 5E01", "w 5300 FE"] + reads)[-len(plain):], plain)


class ProtectionConsoleTests(unittest.TestCase):
    def test_program(self):
        """A program gets the numbers, and no read of its takes two of them."""
        a = _Asm(0xE000)
        a.sei(), a.lda_imm(0x40), a.sta_abs(0x4017), a.lda_abs(0x5E00)
        for at in range(6):
            a.lda_abs(0x5E01), a.sta_zp(0x10 + at)
        a.label("end")
        a.lda_abs(0x4017)
        a.jmp("end")
        whole = bytearray(namco(1))
        code = a.finish()
        base = 16 + 15 * 8192
        whole[base:base + len(code)] = code
        whole[base + 0x1FFA:base + 0x2000] = bytes((0x00, 0xE0)) * 3
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "key.nes")
            with open(path, "wb") as out:
                out.write(whole)
            done = ratnes("run", path, "--frames", "4", "--peek", "0010,0011,0012,0013,0014,0015")
        self.assertEqual(done.returncode, 0, done.stderr)
        text = done.stdout if isinstance(done.stdout, str) else done.stdout.decode()
        self.assertEqual(re.findall(r"peek 001\d=(\w\w)", text), "FF FD F5 F4 B4 B4".split())

    def test_two_cpus_are_refused(self):
        """A Namco 108 cannot stand in for two mapper 99 boards. `info` still decodes the header."""
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "two.nes")
            for hardware in range(7):
                with self.subTest(hardware=hardware):
                    with open(path, "wb") as out:
                        out.write(namco(hardware))
                    self.assertEqual(ratnes("info", path).returncode, 0)
                    done = ratnes("run", path, "--frames", "1")
                    self.assertEqual(done.returncode != 0, hardware >= 5, done.stderr)
                    self.assertEqual(b"not supported" in done.stderr, hardware >= 5)


if __name__ == "__main__":
    unittest.main()
