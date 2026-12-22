"""Tests for the experimental boards with a few plain registers (`crates/cart/src/board/exp_regs.rt`).

Nobody has described these boards, so there is no page to work a row out from. Each line of ROWS is a
chain of register writes and what a second reading of another emulator's source, FCEUmm's, shows after
each. Up to 598 its libretro core showed the same as that reading in 324 images of random writes, and the
core at hand has none of the later numbers. So these rows pin that ratnes does what FCEUmm does. They say
nothing about a cartridge.
"""
import re
import subprocess
import unittest

from cart_helpers import BoardCase, info_cmd, nes2, parse_info
from harness import STATECHECK
from test_board_exp_mmc3 import CHR, NAMETABLES, PRG, READ_CHR, READ_PRG, READS, command

# At power-on and after each write: the four 8 KiB pages of PRG at $8000-$FFFF; the eight 1 KiB pages of CHR,
# or = for the first eight, or off; and the nametables: H and V mirroring, 0 and 1 one screen. The image has
# 2 MiB of PRG and 1 MiB of CHR, or 8 KiB for 181. Its header says horizontal mirroring.
ROWS = """
181.0: 00 01 FE FF = H | B3CA=B6 00 01 FE FF = H | B770=E1 00 01 FE FF off H | 8000=2A 00 01 FE FF = H |
    AEB7=00 00 01 FE FF = H | 8DED=E6 00 01 FE FF = H | 8D13=66 00 01 FE FF = H
239.0: 00 01 00 01 000 001 002 003 004 005 006 007 V | A870=56 E0 E1 E0 E1 380 381 382 383 384 385 386 387 H |
    8006=0C 0C 0D 0E 0F 030 031 032 033 034 035 036 037 V |
    926B=BF D6 D7 D6 D7 358 359 35A 35B 35C 35D 35E 35F V |
    A5B4=42 68 69 6A 6B 1A0 1A1 1A2 1A3 1A4 1A5 1A6 1A7 H |
    A44C=35 98 99 9A 9B 260 261 262 263 264 265 266 267 V |
    F0BC=DE 78 79 7A 7B 1E0 1E1 1E2 1E3 1E4 1E5 1E6 1E7 H
343.0: 00 01 02 03 = V | 5E1D=01 10 11 1E 1F = V | 4F2D=53 10 11 1E 1F = V | 593C=A8 80 81 82 83 = H |
    A7DD=27 8C 8D 8E 8F = H | 5484=A2 2E 2F 2E 2F = V | 9B33=6C 28 29 2E 2F = V | A465=1B 26 27 2E 2F = V |
    5767=06 66 67 6E 6F = V | 522A=2E E6 E7 EE EF = H | F069=C8 E0 E1 EE EF = H
343.1: 00 01 0E 0F = V | 5D89=E7 70 71 7E 7F = V | 95C0=FB 76 77 7E 7F = V | 50A1=F6 66 67 6E 6F = V |
    570C=7B B6 B7 BE BF = H | B668=70 B0 B1 BE BF = H | B5F7=1E BC BD BE BF = H | BDAD=3D BA BB BE BF = H |
    56AC=6C CA CB CE CF = H | 89FD=CE CC CD CE CF = H | 5E2D=26 6C 6D 6E 6F = V
486.0: 00 01 FE FF 000 001 000 001 000 000 000 000 H | 8EA0=EC 00 01 FE FF 0EC 0ED 000 001 000 000 000 000 H |
    8ABF=11 00 11 FE FF 0EC 0ED 000 001 000 000 000 000 H |
    8999=ED 00 11 FE FF 0EC 0ED 0EC 0ED 000 000 000 000 H |
    8EB2=2F 00 11 FE FF 0EC 0ED 0EC 0ED 02F 000 000 000 H |
    80A6=2A 2A 11 FE FF 0EC 0ED 0EC 0ED 02F 000 000 000 H |
    893F=0A 2A 0A FE FF 0EC 0ED 0EC 0ED 02F 000 000 000 H |
    83AF=04 2A 04 FE FF 0EC 0ED 0EC 0ED 02F 000 000 000 H |
    8CED=B7 2A 04 FE FF 0EC 0ED 0EC 0ED 02F 000 000 0B7 H |
    883F=FA 2A FA FE FF 0EC 0ED 0EC 0ED 02F 000 000 0B7 H |
    8060=F0 2A FA FE FF 0F0 0F1 0EC 0ED 02F 000 000 0B7 H
557.0: 00 01 0E 0F = V | 8F9C=A5 00 01 0E 0F = V | 82FD=9C 00 01 0E 0F = V | 8B12=B5 00 01 0E 0F = V |
    86EB=BF 00 01 0E 0F = H | 853D=EA 00 01 0E 0F = H | 70C7=24 00 01 0E 0F = H | 8E4E=EE 00 01 0E 0F = H |
    8A91=CE 0E 01 0E 0F = H | 83FB=28 08 01 0E 0F = H | 852A=DF 08 01 0E 0F = H
587.0: 00 01 00 01 = V | A0EF=71 E0 E1 E0 E1 = H | A056=5F B0 B1 BE BF = 0 | F02A=0A 10 11 1E 1F = V |
    9ADF=0D 10 11 10 11 = 0 | 8B35=84 00 01 02 03 = 0 | 608B=05 00 01 02 03 = 0 | 80E3=60 00 01 02 03 = 0 |
    9F12=27 0C 0D 0E 0F = 0 | BAAF=F8 00 01 02 03 = 1 | 9428=E0 00 01 02 03 = 0
588.0: 00 01 02 03 000 001 002 003 004 005 006 007 V | 4FA0=1C 00 01 02 03 000 001 002 003 004 005 006 007 V |
    F714=65 00 01 02 03 000 001 002 003 004 005 006 007 V |
    E09E=C1 10 11 12 13 008 009 00A 00B 00C 00D 00E 00F H |
    FE0C=06 10 11 12 13 008 009 00A 00B 00C 00D 00E 00F H |
    F25F=C9 10 11 12 13 008 009 00A 00B 00C 00D 00E 00F H |
    E000=59 14 15 16 17 048 049 04A 04B 04C 04D 04E 04F V |
    E692=5F 14 15 16 17 078 079 07A 07B 07C 07D 07E 07F V |
    E7E5=94 04 05 06 07 020 021 022 023 024 025 026 027 H |
    E821=EA 18 19 1A 1B 050 051 052 053 054 055 056 057 H |
    F8EE=87 18 19 1A 1B 050 051 052 053 054 055 056 057 H
598.0: 00 01 0E 0F = 0 | 9580=C8 10 11 1E 1F = 0 | 8000=61 12 13 1E 1F = 0 | 92B7=45 1A 1B 1E 1F = 0 |
    ABDA=B8 3A 3B 3E 3F = 0 | 9E35=FE 3A 3B 3E 3F = H | 9A07=25 3A 3B 3E 3F = H | 853D=69 32 33 3E 3F = H |
    A8BC=7F 3E 3F 3E 3F = H | A0AF=CE 1E 1F 1E 1F = H | A218=03 16 17 1E 1F = H
605.0: 00 01 02 03 = V | C4DB=23 44 45 46 47 = V | BC4B=3B 54 55 56 57 = H | C4AB=72 F4 F5 F6 F7 = H |
    A751=12 14 15 16 17 = V | C712=4E 1C 1D 1E 1F = V | 897D=C9 1C 1D 1E 1F = H | EB1A=F9 12 13 1E 1F = H |
    8C15=85 F0 F1 F2 F3 = H | B270=66 F0 F1 F2 F3 = V | B114=6E 02 03 06 07 = V
609.0: 00 00 00 00 = V | 4FFD=17 17 17 17 17 = V | 4380=CC CC CC CE CE = H | 5FD2=AF AE AF AE AF = H |
    4DA2=73 70 71 72 73 = V | 57C0=8B 8B 8B 8B 8B = H | 431D=9C 9C 9C 9C 9C = H | 5C77=A8 9C 9C 9C 9C = H |
    4199=78 78 79 7A 7B = V | 57F4=C1 C1 C1 C3 C3 = H | 5CE5=09 C1 C1 C3 C3 = H
614.0: 00 01 0E 0F = V | B797=8C 10 11 10 11 = H | 943F=77 70 71 7E 7F = V | FD86=D7 7E 7F 7E 7F = V |
    E0BF=8A 74 75 7E 7F = V | 9F4E=F8 60 61 62 63 = H | F429=91 60 61 62 63 = H | A568=CF 0C 0D 0E 0F = H |
    A202=9F 22 23 22 23 = H | D9EC=3E 2C 2D 2C 2D = H | E457=28 20 21 20 21 = H
615.0: 00 01 02 03 = V | 68E7=52 34 35 36 37 = V | 6BCF=9B 30 31 3E 3F = H | AB04=9F 3E 3F 3E 3F = H |
    7081=FA 76 77 76 77 = H | AFFB=B1 72 73 76 77 = H | 895C=AC 70 71 76 77 = H | 70F3=0B 18 19 1E 1F = V |
    61B5=BC 78 79 7E 7F = H | 60CF=75 78 79 7A 7B = V | 9C4E=52 78 79 7A 7B = V
640.0: 00 01 0E 0F = V | 81CB=9A 00 01 02 03 = V | C050=DF 0C 0D 0E 0F = V | C0A7=2C 08 09 0A 0B = V |
    8005=22 44 45 46 47 = V | 81FB=36 44 45 4E 4F = V | 8134=FD 44 45 44 45 = H | 80E4=E2 C4 C5 C4 C5 = H |
    8143=EB C4 C5 C6 C7 = H | C04D=1B C4 C5 C6 C7 = H | 8013=E4 C8 C9 CA CB = H
"""
KINDS = [tuple(map(int, line.split(":")[0].split("."))) for line in ROWS.strip().split("\n") if line[0] != " "]
IDENTITY = ["%03X" % n for n in range(8)]


def image(mapper, submapper=0, **more):
    return nes2(PRG, CHR[:8192] if mapper == 181 else CHR, mapper=mapper, submapper=submapper, mirroring=0, **more)


def lines():
    for line in re.sub(r"\n +", " ", ROWS.strip()).split("\n"):
        head, rest = line.split(":")
        mapper, submapper = map(int, head.split("."))
        yield mapper, submapper, [cell.split() for cell in rest.split("|")]


class ExpRegsTests(BoardCase):
    def pages(self, mapper, commands, submapper=0):
        """The pages of PRG after `commands`."""
        return " ".join(self.run_cmds(image(mapper, submapper), commands + READ_PRG))

    def test_banks(self):
        for mapper, submapper, cells in lines():
            commands, writes = [], [None] + [cell[0] for cell in cells[1:]]
            for write in writes:
                commands += [command(write)] if write else []
                commands += ["pw %04X %02X" % (0x2000 + 0x400 * i, i) for i in range(4)] + READS
            got = self.run_cmds(image(mapper, submapper), commands)
            self.assertEqual(len(got), 25 * len(cells))
            for n, cell in enumerate(cells):
                with self.subTest(mapper=mapper, submapper=submapper, step=n, write=writes[n]):
                    seen, wanted = got[25 * n : 25 * n + 25], cell[1:] if n else cell
                    self.assertEqual(seen[:4], wanted[:4])
                    tiles = ["".join(seen[4 + 2 * i : 6 + 2 * i])[1:] for i in range(8)]
                    if wanted[4] == "off":
                        self.assertEqual(seen[4:20], ["FF"] * 16)
                    else:
                        self.assertEqual(tiles, IDENTITY if wanted[4] == "=" else wanted[4:12])
                    self.assertEqual(" ".join(str(int(x, 16)) for x in seen[20:24]), NAMETABLES[wanted[-1]])

    def test_where_the_registers_are(self):
        """A write to each of these addresses changes the pages, or doesn't."""
        for mapper, data, heard, unheard in ((239, "00", ("8001", "FFF1"), ("6001", "5001")),
                                             (343, "03", ("5000", "5FFF", "8000", "FFFF"), ("4FFF", "6000")),
                                             (486, "05", ("8006", "9FFF"), ("A006", "FFFF", "6006")),
                                             (557, "05", (), ("A000", "FFFF", "7FFF")),
                                             (587, "FA", ("8000", "FFFF"), ("7FFF", "5000")),
                                             (588, "50", ("E000", "EFFF"), ("DFFF", "8000", "F000", "7000")),
                                             (598, "05", ("8000", "FFFF"), ("7FFF", "5000")),
                                             (605, "02", ("C000", "FFFF"), ("7FFF", "5000")),
                                             (609, "04", ("4100", "5FFF"), ("40FF", "5EFF", "6100", "8100")),
                                             (614, "05", ("C000", "FFFF"), ("7FFF", "5000")),
                                             (615, "02", ("6000", "7FFF"), ("5FFF", "8000", "FFFF")),
                                             (640, "05", ("6000", "7FFF", "8000", "C000"), ("5000", "4000"))):
            still = self.pages(mapper, [])
            for address in heard + unheard:
                with self.subTest(mapper=mapper, address=address):
                    self.assertEqual(self.pages(mapper, ["w %s %s" % (address, data)]) != still, address in heard)

    def test_557_is_a_108_whose_last_tile_bank_turns_the_nametables(self):
        marks = ["pw %04X %02X" % (0x2000 + 0x400 * i, i) for i in range(4)]
        for index, data, wanted in (("05", "20", "1 1 3 3"), ("05", "DF", "2 3 2 3"), ("0D", "20", "1 1 3 3"), ("04", "20", "2 3 2 3")):
            with self.subTest(index=index, data=data):
                got = self.run_cmds(image(557), ["w 8000 " + index, "w 8001 " + data] + marks + READS[20:24])
                self.assertEqual(" ".join(str(int(x, 16)) for x in got), wanted)
        self.assertEqual(self.pages(557, ["w 8000 06", "w 8001 35", "w 9FFE 07", "w 9FFF 0A"]), "05 0A 0E 0F")
        self.assertEqual(self.pages(557, ["w 8000 06", "w 8001 35", "w A000 07", "w A001 0A"]), "05 01 0E 0F")

    def test_343_has_bus_conflicts(self):
        # The page's number, 0E of the last 16 KiB, is on the bus at $C100, and 0F at $E100.
        for submapper in (0, 1):
            with self.subTest(submapper=submapper):
                self.assertEqual(self.pages(343, ["w 5000 01", "w C100 07"], submapper), "1C 1D 1E 1F")
                self.assertEqual(self.pages(343, ["w 5000 01", "w C100 05"], submapper), "18 19 1E 1F")

    def test_587_keeps_its_first_register_until_a_reset(self):
        # D7 sends the writes after it to the second register. The image has half of the banks that 82 names.
        self.assertEqual(self.pages(587, ["w 8000 82"]), "00 01 0E 0F")
        self.assertEqual(self.pages(587, ["w 8000 82", "w 8000 05"]), "0A 0B 0E 0F")
        self.assertEqual(self.pages(587, ["w 8000 82", "w 8000 05", "rst 0", "w 8000 0A"]), "10 11 1E 1F")

    def test_588_has_rom_at_6000(self):
        for data, wanted in (("00", "08"), ("05", "0D"), ("FF", "0F")):
            with self.subTest(data=data):
                self.assertEqual(self.run_cmds(image(588, prg_ram_shift=7), ["w 6100 55", "w F000 " + data, "r 6100", "r 7100"]), [wanted, "FF"])

    def test_640_has_four_bytes_that_a_reset_keeps(self):
        fill = ["w 500%d %02X" % (i, 0xA0 + i) for i in range(4)]
        got = self.run_cmds(image(640), ["r 5000"] + fill + ["r 5000", "r 5FFD", "r 5006", "r 5003", "rst 0", "r 5000", "r 5003", "r 4FFF"])
        self.assertEqual(got, ["00", "A0", "A1", "A2", "A3", "A0", "A3", "--"])

    def test_181_switches_its_tiles_off(self):
        got = self.run_cmds(image(181), ["pr 0400", "w 8000 01", "pr 0400", "w FFFF FE", "pr 0400"])
        self.assertEqual(got, ["01", "FF", "01"])
        ram = nes2(PRG, b"", mapper=181, chr_ram_shift=7)
        self.assertEqual(self.run_cmds(ram, ["pw 0000 12", "w 8000 01", "pw 0000 34", "pr 0000", "w 8000 00", "pr 0000"]), ["FF", "12"])

    def test_ram_is_as_the_header_has_it(self):
        for mapper, submapper in KINDS:
            if mapper == 588:
                continue
            with self.subTest(mapper=mapper, submapper=submapper):
                self.assertEqual(self.run_cmds(image(mapper, submapper), ["w 6123 45", "r 6123"]), ["--"])
                self.assertEqual(self.run_cmds(image(mapper, submapper, prg_ram_shift=7), ["w 6123 45", "r 6123"]), ["45"])

    def test_reset(self):
        """A reset clears the registers, but 181, 486 and 557 have nothing that notices one."""
        for mapper, submapper, cells in lines():
            with self.subTest(mapper=mapper, submapper=submapper):
                rom, writes = image(mapper, submapper), [command(cell[0]) for cell in cells[1:]]
                before, after, fresh = [self.run_cmds(rom, more + READ_PRG + READ_CHR) for more in (writes, writes + ["rst 0"], [])]
                self.assertEqual(after, before if mapper in (181, 486, 557) else fresh)

    def test_states(self):
        """Every kind goes through a savestate and back."""
        for mapper, submapper in KINDS:
            with self.subTest(mapper=mapper, submapper=submapper):
                path = self.rom(image(mapper, submapper))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_info_says_that_they_are_experimental(self):
        for mapper, submapper in KINDS:
            with self.subTest(mapper=mapper):
                done = info_cmd(self.rom(nes2(bytes(32768), bytes(8192), mapper=mapper, submapper=submapper)))
                facts = dict(parse_info(done.stdout))
                self.assertEqual(facts["experimental"], "yes")
                self.assertNotEqual(facts["board"], "unknown")


if __name__ == "__main__":
    unittest.main()
