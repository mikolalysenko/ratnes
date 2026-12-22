"""Tests for the experimental boards with a register for each bank (`crates/cart/src/board/exp_lone.rt`).

What 84 and 100 select is on their wiki pages, from emulators that no longer exist, 171 is as Mesen has it, and what the Study Box
has is on its own page: https://www.nesdev.org/wiki/INES_Mapper_084,
https://www.nesdev.org/wiki/INES_Mapper_100 and https://www.nesdev.org/wiki/Fukutake_Study_Box. 413 is what
FCEUmm does, whose libretro core showed the same banks as ratnes in 28 images of random writes.
"""
import subprocess
import unittest

from cart_helpers import BoardCase, info_cmd, nes2, parse_info
from harness import STATECHECK
from test_board_exp_mmc3 import CHR, PRG, READ_CHR, READ_PRG

# A ROM of speech whose bytes tell where they come from.
SPEECH = bytes((n * 37 + (n >> 8)) & 0xFF for n in range(4096))
# RAM at $6000 for the first two; the Study Box's two chips of 32 KiB, and its CHR RAM.
MORE = {84: {"prg_ram_shift": 7}, 100: {"prg_ram_shift": 7}, 171: {}, 186: {"prg_ram_shift": 10, "chr_ram_shift": 7},
        413: {"misc": SPEECH}}


def image(mapper, **more):
    chars = b"" if mapper == 186 else CHR
    prg = PRG[:0x40000] if mapper == 186 else PRG
    return nes2(prg, chars, mapper=mapper, **dict(MORE[mapper], **more))


def writes(text):
    return ["w " + " ".join(w.split("=")) for w in text.split()]


class ExpLoneTests(BoardCase):
    def prg(self, mapper, text):
        return " ".join(self.run_cmds(image(mapper), writes(text) + READ_PRG))

    def chr(self, mapper, text):
        got = self.run_cmds(image(mapper), writes(text) + READ_CHR)
        return " ".join("%03X" % (int(got[2 * n], 16) << 8 | int(got[2 * n + 1], 16)) for n in range(8))

    def tables(self, mapper, text, **more):
        """What four marks written to the nametables in turn leave in them."""
        marks = ["pw %04X %d" % (0x2000 + 0x400 * n, n + 1) for n in range(4)]
        reads = ["pr %04X" % (0x2000 + 0x400 * n) for n in range(4)]
        return "".join(v[1] for v in self.run_cmds(image(mapper, **more), writes(text) + marks + reads))

    def test_84(self):
        self.assertEqual(self.prg(84, ""), "00 01 FE FF")
        self.assertEqual(self.prg(84, "8000=12 8001=34 8002=56 8003=78"), "12 34 56 78")
        self.assertEqual(self.chr(84, ""), "000 001 002 003 004 005 006 007")
        self.assertEqual(self.chr(84, " ".join("A00%d=%02X" % (n, 0x90 + 3 * n) for n in range(8))),
                         "090 093 096 099 09C 09F 0A2 0A5")
        # No register is anywhere else.
        self.assertEqual(self.prg(84, "8004=12 8100=34 9000=56 C000=78 E000=9A"), "00 01 FE FF")
        self.assertEqual(self.chr(84, "A008=55 A100=55 B000=55"), "000 001 002 003 004 005 006 007")
        self.assertEqual([self.tables(84, text) for text in ("", "D000=00", "D000=01", "D001=01")],
                         ["3434", "3434", "2244", "3434"])

    def test_100_has_a_register_for_each_bank(self):
        self.assertEqual(self.prg(100, ""), "00 01 FE FF")
        self.assertEqual(self.prg(100, "8000=06 8001=12 8000=07 8001=34 8000=46 8001=56"), "12 34 56 FF")
        self.assertEqual(self.prg(100, "8000=47 8001=34"), "00 34 FE FF")
        self.assertEqual(self.chr(100, "8000=00 8001=21 8000=01 8001=42 8000=02 8001=63 8000=03 8001=64 "
                                       "8000=04 8001=65 8000=05 8001=66"), "020 021 042 043 063 064 065 066")
        self.assertEqual(self.chr(100, "8000=80 8001=21 8000=81 8001=42 8000=82 8001=63 8000=83 8001=64 "
                                       "8000=84 8001=65 8000=85 8001=66"), "063 064 065 066 020 021 042 043")
        # The index alone turns nothing round.
        self.assertEqual(self.chr(100, "8000=02 8001=63 8000=80"), "000 001 002 003 063 005 006 007")
        self.assertEqual(self.prg(100, "8000=06 8001=12 8000=46"), "12 01 FE FF")
        # By A15 to A13 and A0, as in an MMC3.
        self.assertEqual(self.prg(100, "9FFE=06 9FFF=12"), "12 01 FE FF")
        self.assertEqual([self.tables(100, text) for text in ("", "A000=01", "A000=00")], ["3434", "2244", "3434"])

    def test_100_starts_a_trainer(self):
        """The hacks jump to code that the image has as a trainer, at $7000."""
        trainer = bytes(range(256)) * 2
        self.assertEqual(self.run_cmds(image(100, trainer=trainer), ["r 7000", "r 7012", "r 71FF"]), ["00", "12", "FF"])

    def test_counters(self):
        """The MMC3's counter of the PPU's A12, whose registers 413 has at $8000 to $B000."""
        rise = "pa 0000;clk 8;pa 1000;irq".split(";")
        for mapper, setup, off in ((100, "C000=02 C001=00 E001=00", "E000=00"), (413, "8000=02 9000=00 B000=00", "A000=00")):
            with self.subTest(mapper=mapper):
                self.assertEqual(self.run_cmds(image(mapper), writes(setup) + rise * 3 + writes(off) + ["irq"] + rise * 3),
                                 list("001" "0" "000"))

    def test_171(self):
        self.assertEqual(self.prg(171, "F000=05 F080=06 8000=07"), "00 01 02 03")
        for text, wanted in (("", "000 001 002 003 000 001 002 003"), ("F000=05 F080=09", "014 015 016 017 024 025 026 027"),
                             ("FF7F=05 FFFF=09", "014 015 016 017 024 025 026 027"),
                             ("E000=05 E080=09 8000=05 A080=07", "000 001 002 003 000 001 002 003")):
            self.assertEqual(self.chr(171, text), wanted, text)
        self.assertEqual([self.tables(171, "F000=01", mirroring=n) for n in (0, 1)], ["2244", "3434"])

    def test_186_banks(self):
        reads = ["r 8100", "r A100", "r C100", "r E100"]
        for text, wanted in (("", "00 01 00 01"), ("4201=05", "0A 0B 00 01"), ("4201=FF", "1E 1F 00 01"),
                             ("8000=05 4205=05 4301=05", "00 01 00 01")):
            self.assertEqual(" ".join(self.run_cmds(image(186), writes(text) + reads)), wanted, text)

    def test_186_ram(self):
        """Four pages of 8 KiB at $6000, and four of 4 KiB at $5000, of which $4400 shows most of the first."""
        fill = []
        for n in range(4):
            fill += writes("4200=%02X 5000=%02X 5400=%02X 6000=%02X 7000=%02X" % (n << 6 | n, n + 1, n + 0x11, n + 0x21, n + 0x31))
        for n in range(4):
            for setting in (n << 6 | n, n << 6 | n | 0x3C):
                got = self.run_cmds(image(186), fill + writes("4200=%02X" % setting) + ["r 5000", "r 5400", "r 6000", "r 7000", "r 4400"])
                self.assertEqual([int(v, 16) for v in got], [n + 1, n + 0x11, n + 0x21, n + 0x31, 0x11])
        self.assertEqual(self.run_cmds(image(186), writes("4400=77 4FFF=88 4200=00") + ["r 5400", "r 5FFF", "r 43FF"]),
                         ["77", "88", "--"])

    def test_186_without_a_tape(self):
        reads = ["r 4200", "r 4201", "r 4202", "r 4203", "r 4204"]
        self.assertEqual(self.run_cmds(image(186), reads), ["00", "00", "40", "00", "--"])
        self.assertEqual(self.run_cmds(image(186), ["w 4202 03"] + reads + ["clk 100000", "irq"]),
                         ["00", "80", "40", "00", "--", "0"])

    def test_186_has_four_nametables(self):
        """Whatever the header says: they are on the board."""
        for more in ({}, {"mirroring": 1}, {"four_screen": True}):
            self.assertEqual(self.tables(186, "", **more), "1234", more)

    def test_413_banks(self):
        reads = ["r 5100", "r 6100"] + READ_PRG
        for text, wanted in (("", "-- 00 00 00 -- 04"), ("E000=05 E000=46 F000=87", "-- 05 06 07 -- 04"),
                             ("F123=3F", "-- 3F 00 00 -- 04")):
            got = self.run_cmds(image(413, misc=b""), writes(text) + reads)
            # $5000 has the second half of the first page, whose bytes there are $FF.
            self.assertEqual(" ".join(["--"] + got[1:]), wanted, text)
        far = bytearray(PRG)
        far[0x1123], far[0x7123] = 0xA1, 0xA7
        self.assertEqual(self.run_cmds(nes2(bytes(far), CHR, mapper=413), ["r 5123", "r D123"]), ["A1", "A7"])
        self.assertEqual(self.chr(413, "E000=C5"), "014 015 016 017 3F4 3F5 3F6 3F7")
        self.assertEqual([self.tables(413, "", mirroring=n) for n in (0, 1)], ["2244", "3434"])

    def place(self, at):
        """The 32 bits of a place in the speech, highest first, each on D7."""
        return ["w C000 %02X" % (0x80 if at >> n & 1 else 0x7F) for n in range(31, -1, -1)]

    def test_413_speech(self):
        reads = ["r C000", "r CFFF", "r C123"]
        for at in (0, 1, 0x123, 0xFFE):
            with self.subTest(at=at):
                still = [int(v, 16) for v in self.run_cmds(image(413), self.place(at) + reads)]
                self.assertEqual(still, [SPEECH[at]] * 3)
                moving = [int(v, 16) for v in self.run_cmds(image(413), self.place(at) + ["w D000 02"] + reads)]
                self.assertEqual(moving, [SPEECH[(at + n) % 4096] for n in range(3)])
        # Nothing else moves the place on, and it goes round.
        got = self.run_cmds(image(413), self.place(5) + ["w D000 02", "r D000", "r BFFF", "r 8000", "r C000"])
        self.assertEqual(int(got[-1], 16), SPEECH[5])
        got = self.run_cmds(image(413), self.place(0xFFFFFFFF) + ["w D000 02", "r C000", "r C000"])
        self.assertEqual([int(v, 16) for v in got], [SPEECH[4095], SPEECH[0]])
        self.assertEqual(self.run_cmds(image(413, misc=b""), ["r C000"]), ["--"])

    def test_states(self):
        for mapper in MORE:
            with self.subTest(mapper=mapper):
                done = subprocess.run([STATECHECK, "roundtrip", self.rom(image(mapper)), "200", "3"],
                                      capture_output=True, timeout=60)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_info_says_that_they_are_experimental(self):
        for mapper in list(MORE) + [636]:
            with self.subTest(mapper=mapper):
                facts = dict(parse_info(info_cmd(self.rom(nes2(bytes(32768), bytes(8192), mapper=mapper))).stdout))
                self.assertEqual(facts["experimental"], "yes")
                self.assertNotEqual(facts["board"], "unknown")


if __name__ == "__main__":
    unittest.main()
