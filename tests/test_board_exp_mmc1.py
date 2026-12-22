"""Tests for the experimental boards with an MMC1 (`crates/cart/src/board/exp_mmc1.rt`).

Nobody has described these boards, so there is no page to work a row out from. Each line of ROWS is a
chain of register writes and what a second reading of another emulator's source, FCEUmm's, shows after
each. Its libretro core showed the same as that reading in 360 images of random writes, and in 16 more of
483 and 613 that ran again after each of eight resets. So these rows pin that ratnes does what FCEUmm does.
They say nothing about a cartridge.
"""
import re
import subprocess
import unittest

from cart_helpers import BoardCase, info_cmd, nes2, parse_info
from harness import STATECHECK
from test_board_exp_mmc3 import CHR, NAMETABLES, PRG, READ_CHR, READ_PRG, READS

# At power-on and after each step: the four 8 KiB pages of PRG at $8000-$FFFF; the eight 1 KiB pages of CHR,
# or = for the first eight; and the nametables: H and V mirroring, 0 and 1 one screen. A step is a write, the
# five writes that load a register of the MMC1 (E000<1B), or a reset. The image has 2 MiB of PRG and 1 MiB of
# CHR.
ROWS = """
483: 00 01 0E 0F 000 001 002 003 004 005 006 007 0 | F2A6<1B 06 07 0E 0F 000 001 002 003 004 005 006 007 0 |
    8D1E<1D 06 07 0E 0F 000 001 002 003 000 001 002 003 1 |
    AD38<02 06 07 0E 0F 008 009 00A 00B 000 001 002 003 1 |
    8936<18 00 01 06 07 008 009 00A 00B 000 001 002 003 0 | reset 10 11 16 17 088 089 08A 08B 080 081 082 083 0 |
    reset 20 21 26 27 108 109 10A 10B 100 101 102 103 0 | D53D=88 26 27 2E 2F 108 109 10A 10B 100 101 102 103 0 |
    C7A6=58 26 27 2E 2F 108 109 10A 10B 100 101 102 103 0 |
    A93A=D4 26 27 2E 2F 108 109 10A 10B 100 101 102 103 0 | reset 30 31 32 33 180 181 182 183 184 185 186 187 V |
    DD90<1F 30 31 32 33 188 189 18A 18B 18C 18D 18E 18F V |
    A597=62 30 31 32 33 190 191 192 193 194 195 196 197 V | reset 34 35 36 37 1A0 1A1 1A2 1A3 1A4 1A5 1A6 1A7 V |
    reset 38 39 3A 3B 1C0 1C1 1C2 1C3 1C4 1C5 1C6 1C7 V | D54D<18 38 39 3A 3B 1C8 1C9 1CA 1CB 1CC 1CD 1CE 1CF V |
    reset 3C 3D 3E 3F 1E8 1E9 1EA 1EB 1E0 1E1 1E2 1E3 0 | CE1D<1D 3C 3D 3E 3F 1E8 1E9 1EA 1EB 1F4 1F5 1F6 1F7 0 |
    E82C<1E 3C 3D 3E 3F 1E8 1E9 1EA 1EB 1F4 1F5 1F6 1F7 0
498: 00 01 00 01 000 001 002 003 004 005 006 007 0 | B60C<1B 00 01 00 01 068 069 06A 06B 06C 06D 06E 06F 0 |
    61F3=EC 60 61 6E 6F 368 369 36A 36B 36C 36D 36E 36F 0 |
    E841<10 60 61 6E 6F 368 369 36A 36B 36C 36D 36E 36F 0 |
    6134=56 20 21 2E 2F 168 169 16A 16B 16C 16D 16E 16F 0 |
    7F04=08 08 09 0A 0B 068 069 06A 06B 06C 06D 06E 06F 0 |
    A8EB<04 08 09 0A 0B 010 011 012 013 014 015 016 017 0 |
    611A=6D 34 35 34 35 190 191 192 193 194 195 196 197 0 |
    6001=17 00 01 02 03 010 011 012 013 014 015 016 017 0 |
    9798<06 00 01 02 03 010 011 012 013 014 015 016 017 V |
    7FC4=79 88 89 8A 8B 210 211 212 213 214 215 216 217 V |
    602F=7C 10 11 12 13 090 091 092 093 094 095 096 097 V | 6002=50 04 05 04 05 010 011 012 013 014 015 016 017 V
498: 00 01 00 01 000 001 002 003 004 005 006 007 0 | 7FF7=27 60 61 6E 6F 300 301 302 303 304 305 306 307 0 |
    89C3<0B 60 61 60 61 300 301 302 303 304 305 306 307 H |
    B858<07 60 61 60 61 318 319 31A 31B 31C 31D 31E 31F H |
    E8D6<09 60 61 62 63 318 319 31A 31B 31C 31D 31E 31F H |
    F193<04 60 61 68 69 318 319 31A 31B 31C 31D 31E 31F H |
    6178=17 70 71 78 79 398 399 39A 39B 39C 39D 39E 39F H |
    EA9B<0F 70 71 7E 7F 398 399 39A 39B 39C 39D 39E 39F H |
    6101=54 00 01 02 03 018 019 01A 01B 01C 01D 01E 01F H |
    B0B3<0D 00 01 02 03 030 031 032 033 034 035 036 037 H |
    60AD=A9 10 11 1E 1F 0B0 0B1 0B2 0B3 0B4 0B5 0B6 0B7 H |
    A744<11 10 11 1E 1F 0C0 0C1 0C2 0C3 0C4 0C5 0C6 0C7 H | 89AC<01 1C 1D 1E 1F 0C0 0C1 0C2 0C3 0C4 0C5 0C6 0C7 1
499: 00 01 0E 0F 000 001 002 003 004 005 006 007 0 | 6136=C2 60 61 6E 6F 300 301 302 303 304 305 306 307 0 |
    9028<10 60 61 62 63 300 301 302 303 300 301 302 303 0 |
    6027=2F 70 71 72 73 380 381 382 383 380 381 382 383 0 |
    6113=6C 30 31 32 33 180 181 182 183 180 181 182 183 0 |
    F73B<11 30 31 32 33 180 181 182 183 180 181 182 183 0 |
    A48A<0F 30 31 32 33 1BC 1BD 1BE 1BF 180 181 182 183 0 |
    7F20=53 00 01 02 03 03C 03D 03E 03F 000 001 002 003 0 |
    7F08=42 80 81 82 83 03C 03D 03E 03F 000 001 002 003 0 |
    610C=E7 80 81 82 83 03C 03D 03E 03F 000 001 002 003 0 |
    6077=71 80 81 82 83 03C 03D 03E 03F 000 001 002 003 0 |
    B185<18 80 81 82 83 060 061 062 063 000 001 002 003 0 | 6120=1A 80 81 82 83 060 061 062 063 000 001 002 003 0
546: 00 01 00 01 = 0 | 904F=5C 9E 9F 9E 9F = 0 | 8031=45 20 21 3E 3F = 0 | A181<12 20 21 3E 3F = 0 |
    81C6<04 20 21 22 23 = V | 8125<0D 20 21 22 23 = 0 | E17C<10 20 21 22 23 = 0 | 8001=61 02 03 02 03 = 0 |
    8024=2B 48 49 4A 4B = 0 | 80E7=7D CC CD CE CF = V | E17A<10 CC CD CE CF = V | 903C=5A 20 21 3E 3F = V |
    8007=37 0E 0F 0E 0F = V
613: 00 01 0E 0F 000 001 002 003 004 005 006 007 0 | reset 10 10 1E 1F 080 081 080 081 080 080 080 080 V |
    FD5E<08 10 10 1E 1F 080 081 080 081 080 080 080 080 V | reset 20 21 2E 2F 100 101 102 103 104 105 106 107 0 |
    B3AE<04 20 21 2E 2F 110 111 112 113 114 115 116 117 0 |
    B532<0F 20 21 2E 2F 138 139 13A 13B 13C 13D 13E 13F 0 | reset 30 30 3E 3F 180 181 180 181 180 180 180 180 V |
    9DEC<1E 30 30 3E 3F 180 181 180 181 180 180 180 180 V |
    CFE2<08 30 30 3E 3F 180 181 180 181 180 180 180 180 V |
    BC22<16 30 30 3E 3F 180 181 180 181 180 180 180 180 H |
    8000=72 3E 30 30 3F 180 181 180 181 180 180 180 180 H |
    E37E<10 3E 30 30 3F 180 181 180 181 180 180 180 180 H |
    F8DB<0E 3E 30 30 3F 180 181 180 181 180 180 180 180 H |
    9A3A<1D 30 30 3E 3F 180 181 180 181 180 180 180 180 H | 8001=F2 30 30 3E 3F 180 181 1F2 1F3 180 180 180 180 H
613: 00 01 0E 0F 000 001 002 003 004 005 006 007 0 | reset 10 10 1E 1F 080 081 080 081 080 080 080 080 V |
    8000=C4 1E 10 10 1F 080 080 080 080 080 081 080 081 V |
    8001=A9 1E 10 10 1F 080 080 0A9 080 080 081 080 081 V |
    E2B3<0E 1E 10 10 1F 080 080 0A9 080 080 081 080 081 V |
    8001=11 1E 10 10 1F 080 080 091 080 080 081 080 081 V |
    CA4E<17 1E 10 10 1F 080 080 091 080 080 081 080 081 V |
    8000=47 1E 10 10 1F 080 081 080 081 080 080 091 080 V |
    8001=4C 1E 1C 10 1F 080 081 080 081 080 080 091 080 V |
    88CE<0E 10 1C 1E 1F 080 081 080 081 080 080 091 080 V |
    8001=7F 10 1C 1E 1F 0FE 0FF 080 081 080 080 091 080 V |
    AF1F<07 10 1C 1E 1F 0FE 0FF 080 081 080 080 091 080 V |
    8000=87 10 1C 1E 1F 080 080 091 080 0FE 0FF 080 081 V |
    ADAD<1E 10 1C 1E 1F 080 080 091 080 0FE 0FF 080 081 V | A000=40 10 1C 1E 1F 080 080 091 080 0FE 0FF 080 081 V
621: 00 01 1E 1F 000 001 002 003 004 005 006 007 0 | B166<02 00 01 1E 1F 008 009 00A 00B 00C 00D 00E 00F 0 |
    7F23=96 00 01 1E 1F 008 009 00A 00B 00C 00D 00E 00F 0 |
    6102=A4 00 01 1E 1F 008 009 00A 00B 00C 00D 00E 00F 0 |
    9AFF<0B 00 01 00 01 008 009 00A 00B 00C 00D 00E 00F H |
    EFBC<0F 00 01 1E 1F 008 009 00A 00B 00C 00D 00E 00F H |
    7F80=17 1C 1D 1E 1F 008 009 00A 00B 000 001 002 003 H |
    6040=D4 1E 1F 1E 1F 008 009 00A 00B 000 001 002 003 H |
    EE87<1D 1A 1B 1E 1F 008 009 00A 00B 000 001 002 003 H |
    A5F4<0B 1A 1B 1E 1F 02C 02D 02E 02F 000 001 002 003 H |
    7F40=7B 10 11 1A 1B 02C 02D 02E 02F 000 001 002 003 H |
    6180=2C 1A 1B 1E 1F 028 029 02A 02B 02C 02D 02E 02F 0 | 6024=16 18 19 1A 1B 02C 02D 02E 02F 000 001 002 003 V
637: 00 01 0E 0F 000 001 002 003 004 005 006 007 0 | 6102=8F 20 21 2E 2F 100 101 102 103 104 105 106 107 0 |
    60FC=2A C0 C1 C2 C3 200 201 202 203 204 205 206 207 0 |
    60A7=F8 70 71 70 71 380 381 382 383 384 385 386 387 0 |
    60FE=05 E0 E1 E0 E1 300 301 302 303 304 305 306 307 0 |
    A50C<1A E0 E1 E0 E1 368 369 36A 36B 36C 36D 36E 36F 0 |
    60F1=7D 10 11 1E 1F 0E8 0E9 0EA 0EB 0EC 0ED 0EE 0EF 0 |
    6120=03 00 01 0E 0F 068 069 06A 06B 06C 06D 06E 06F 0 |
    EE80<1B 06 07 0E 0F 068 069 06A 06B 06C 06D 06E 06F 0 |
    6025=24 54 55 56 57 2E8 2E9 2EA 2EB 2EC 2ED 2EE 2EF 0 |
    A575<09 54 55 56 57 2A0 2A1 2A2 2A3 2A4 2A5 2A6 2A7 0 |
    8483<0C 54 55 56 57 2A0 2A1 2A2 2A3 2A4 2A5 2A6 2A7 0 | A7E8<0C 54 55 56 57 2B0 2B1 2B2 2B3 2B4 2B5 2B6 2B7 0
638: 00 01 02 03 000 001 002 003 004 005 006 007 0 | 8C06<06 00 01 02 03 000 001 002 003 004 005 006 007 V |
    6001=4F 04 05 06 07 020 021 022 023 024 025 026 027 V |
    880F<01 04 05 06 07 020 021 022 023 024 025 026 027 1 |
    61E2=7D 88 89 8A 8B 040 041 042 043 044 045 046 047 1 |
    9817<16 88 89 8A 8B 040 041 042 043 040 041 042 043 V |
    6021=7F 84 85 86 87 020 021 022 023 020 021 022 023 V |
    CA8F<05 84 85 86 87 020 021 022 023 034 035 036 037 V |
    AF27<09 84 85 86 87 024 025 026 027 034 035 036 037 V |
    D81C<12 84 85 86 87 024 025 026 027 028 029 02A 02B V |
    6002=70 08 09 0A 0B 044 045 046 047 048 049 04A 04B V |
    A3B4<1C 08 09 0A 0B 050 051 052 053 048 049 04A 04B V | 6016=30 58 59 5A 5B 2D0 2D1 2D2 2D3 2C8 2C9 2CA 2CB V
"""
KINDS = (483, 498, 499, 546, 613, 621, 637, 638)
IDENTITY = ["%03X" % n for n in range(8)]


def image(mapper, **more):
    if mapper == 546:
        return nes2(PRG, b"", mapper=546, chr_ram_shift=7, **more)
    return nes2(PRG, CHR, mapper=mapper, **more)


def lines():
    for line in re.sub(r"\n +", " ", ROWS.strip()).split("\n"):
        mapper, rest = line.split(":")
        yield int(mapper), [cell.split() for cell in rest.split("|")]


def do(step):
    """The commands of a step. The MMC1 ignores a write in the cycle after another, so time passes between them."""
    if step == "reset":
        return ["rst 0", "clk 2"]
    if "<" in step:
        address, value = step.split("<")
        return [x for bit in range(5) for x in ("w %s %02X" % (address, int(value, 16) >> bit & 1), "clk 2")]
    return ["w " + step.replace("=", " "), "clk 2"]


def steps(text):
    return [x for step in text.split() for x in do(step)]


class ExpMmc1Tests(BoardCase):
    def pages(self, mapper, text):
        """The pages of PRG after the steps of `text`."""
        return " ".join(self.run_cmds(image(mapper), steps(text) + READ_PRG))

    def tiles(self, mapper, text):
        got = self.run_cmds(image(mapper), steps(text) + READ_CHR)
        return ["".join(got[2 * i : 2 * i + 2])[1:] for i in range(8)]

    def test_banks(self):
        fill = ["pw %04X %02X" % (a, a >> 10) for a in range(0, 0x2000, 0x400)]
        for mapper, cells in lines():
            commands, names = list(fill) if mapper == 546 else [], [None] + [cell[0] for cell in cells[1:]]
            for name in names:
                commands += do(name) if name else []
                commands += ["pw %04X %02X" % (0x2000 + 0x400 * i, i) for i in range(4)] + READS
            got = self.run_cmds(image(mapper), commands)
            self.assertEqual(len(got), 25 * len(cells))
            for n, cell in enumerate(cells):
                with self.subTest(mapper=mapper, step=n, write=names[n]):
                    seen, wanted = got[25 * n : 25 * n + 25], cell[1:] if n else cell
                    self.assertEqual(seen[:4], wanted[:4])
                    if mapper != 546:
                        tiles = ["".join(seen[4 + 2 * i : 6 + 2 * i])[1:] for i in range(8)]
                        self.assertEqual(tiles, IDENTITY if wanted[4] == "=" else wanted[4:12])
                    self.assertEqual(" ".join(str(int(x, 16)) for x in seen[20:24]), NAMETABLES[wanted[-1]])

    def test_where_the_registers_are(self):
        """A write to each of these addresses changes the pages, or doesn't."""
        for mapper, heard, unheard in ((498, ("6024", "7F24"), ("5F24", "8024")), (499, ("6002", "7F02"), ("5F02", "8002")),
                                       (546, ("8022", "9022"), ("8122", "A022", "6022")), (621, ("6000", "7FFF"), ("5003", "8003")),
                                       (637, ("6002", "7F02"), ("5F02", "8002")), (638, ("6002", "7F02"), ("5F02", "8002"))):
            still = self.pages(mapper, "")
            for address in heard + unheard:
                with self.subTest(mapper=mapper, address=address):
                    self.assertEqual(self.pages(mapper, address + "=02") != still, address in heard)

    def test_499_locks_its_register(self):
        self.assertEqual(self.pages(499, "6002=00 6005=00"), "50 51 5E 5F")
        self.assertEqual(self.pages(499, "600A=00 6005=00"), "A0 A1 AE AF")
        self.assertEqual(self.pages(499, "600A=00 6005=00 reset 6005=00"), "50 51 5E 5F")

    def test_483_goes_through_seven_games(self):
        got = [self.pages(483, "reset " * n)[:5] for n in range(8)]
        self.assertEqual(got, ["00 01", "10 11", "20 21", "30 31", "34 35", "38 39", "3C 3D", "00 01"])

    def test_483_has_cnrom_games(self):
        # The latch is all of $8000-$FFFF, and the MMC1 hears nothing.
        for address in ("8000", "FFFF"):
            self.assertEqual(self.tiles(483, "reset reset reset %s=FE" % address)[0], "190")
        self.assertEqual(self.tiles(483, "reset reset reset 7FFF=FE")[0], "180")
        self.assertEqual(self.pages(483, "reset reset reset E000<03 reset reset reset reset"), "00 01 0E 0F")

    def test_613_has_two_chips(self):
        # The MMC3 is on after an odd number of resets, and each chip keeps what it had while the other is on.
        self.assertEqual(self.pages(613, "E000<03"), "06 07 0E 0F")
        self.assertEqual(self.pages(613, "E000<03 reset 8000=06 8001=05"), "15 10 1E 1F")
        self.assertEqual(self.pages(613, "E000<03 reset 8000=06 8001=05 reset"), "26 27 2E 2F")
        self.assertEqual(self.pages(613, "E000<03 reset 8000=06 8001=05 reset E000<01 reset"), "35 30 3E 3F")

    def test_613_interrupts(self):
        count = steps("C000=03 C001=00 E001=00") + ["clk 4", "pa 1000", "pa 0000"] * 6
        self.assertEqual(self.run_cmds(image(613), count + ["irq"]), ["0"])
        self.assertEqual(self.run_cmds(image(613), steps("reset") + count + ["irq"]), ["1"])
        self.assertEqual(self.run_cmds(image(613), steps("reset") + count + steps("E000=00") + ["irq"]), ["0"])
        self.assertEqual(self.run_cmds(image(613), steps("reset") + count + steps("reset") + ["irq"]), ["0"])

    def test_621_loads_a_register_at_once(self):
        # Two bits that the serial port already had are lost, and D7 sets the PRG mode as on the port.
        self.assertEqual(self.pages(621, "E000=01 E000=01 6003=00 E000<02"), "04 05 1E 1F")
        self.assertEqual(self.pages(621, "6000=00 6003=04"), "08 09 0A 0B")
        self.assertEqual(self.pages(621, "6000=00 6003=04 6002=80"), "08 09 1E 1F")

    def test_637_with_open_pads(self):
        got = self.run_cmds(image(637), ["r 8101"] + steps("6008=00") + ["r 8100", "r 8101", "r 8103", "r 8104"])
        self.assertEqual(got, ["00", "80", "80", "80", "FF"])

    def test_546_protects_its_tiles(self):
        look = ["pw 0000 12"] + steps("8080=00") + ["pw 0000 34", "pr 0000"] + steps("8000=00") + ["pw 0000 56", "pr 0000"]
        self.assertEqual(self.run_cmds(image(546), look), ["12", "56"])

    def test_ram_is_as_the_header_has_it(self):
        for mapper in KINDS:
            with self.subTest(mapper=mapper):
                self.assertEqual(self.run_cmds(image(mapper), ["w 6123 45", "r 6123"]), ["--"])
                got = self.run_cmds(image(mapper, prg_ram_shift=7), ["w 6123 45", "r 6123"])
                self.assertEqual(got, ["--" if mapper == 613 else "45"])
                # Bit 4 of the PRG register is the RAM's on 483 and 546.
                got = self.run_cmds(image(mapper, prg_ram_shift=7), ["w 6123 45", "clk 2"] + steps("E000<10") + ["r 6123"])
                self.assertEqual(got, ["--" if mapper in (483, 546, 613) else "45"])

    def test_a_reset_leaves_the_mmc1(self):
        for mapper, wanted in ((498, "08 09 08 09"), (499, "08 09 0E 0F"), (637, "08 09 0E 0F"), (621, "08 09 1E 1F")):
            with self.subTest(mapper=mapper):
                if mapper == 498:
                    self.assertEqual(self.pages(mapper, "E000<04 6020=00 reset 6020=00"), "08 09 0E 0F")
                else:
                    self.assertEqual(self.pages(mapper, "E000<04 reset"), wanted)

    def test_states(self):
        """Every kind goes through a savestate and back."""
        for mapper in KINDS:
            with self.subTest(mapper=mapper):
                path = self.rom(image(mapper))
                done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_info_says_that_they_are_experimental(self):
        for mapper in KINDS:
            with self.subTest(mapper=mapper):
                facts = dict(parse_info(info_cmd(self.rom(nes2(bytes(32768), bytes(8192), mapper=mapper))).stdout))
                self.assertEqual(facts["experimental"], "yes")
                self.assertNotEqual(facts["board"], "unknown")


if __name__ == "__main__":
    unittest.main()
