"""Tests for the experimental boards with a VRC2 or a VRC4 (`crates/cart/src/board/exp_vrc.rt`).

Nobody has described these boards, so there is no page to work a row out from. Each line of ROWS is a
chain of register writes and what a second reading of another emulator's source, FCEUmm's, shows after
each. Its libretro core showed the same as that reading in 256 images of random writes. So these rows pin
that ratnes does what FCEUmm does. They say nothing about a cartridge.
"""
import re
import subprocess
import unittest

from cart_helpers import BoardCase, info_cmd, nes2, parse_info
from harness import STATECHECK
from test_board_exp_mmc3 import CHR, PRG, READ_CHR, READ_PRG, READS, command

# At power-on and after each write: the four 8 KiB pages of PRG at $8000-$FFFF; the eight 1 KiB pages of CHR;
# and the nametables: H and V mirroring, 0 and 1 one screen, or for 559 the page of each. The image has 2 MiB
# of PRG and 1 MiB of CHR.
ROWS = """
@@ROWS@@
"""
KINDS = ((559, 0), (563, 0), (563, 1), (565, 0), (570, 0), (571, 0), (571, 1), (571, 2), (617, 0), (617, 1), (635, 0))
TABLES = {"H": "0011", "V": "0101", "0": "0000", "1": "1111"}
# A tag in each page of the console's RAM, through the first nametable that shows it.
MARKS = ["pw 2000 00", "pw 2400 00", "pw 2800 00", "pw 2C00 00"]


def image(mapper, submapper=0, **more):
    return nes2(PRG, CHR, mapper=mapper, submapper=submapper, **more)


def lines():
    for line in re.sub(r"\n +", " ", ROWS.strip()).split("\n"):
        head, rest = line.split(":")
        mapper, submapper = map(int, head.split("."))
        yield mapper, submapper, [cell.split() for cell in rest.split("|")]


def writes(text):
    return [command(write) for write in text.split()]


class ExpVrcTests(BoardCase):
    def pages(self, mapper, text, submapper=0, **more):
        """The pages of PRG after the writes of `text`."""
        return " ".join(self.run_cmds(image(mapper, submapper, **more), writes(text) + READ_PRG))

    def first_tile(self, mapper, text, submapper=0):
        got = self.run_cmds(image(mapper, submapper), writes(text) + READ_CHR[:2])
        return "".join(got)[1:]

    def test_banks(self):
        for mapper, submapper, cells in lines():
            commands, names = [], [None] + [cell[0] for cell in cells[1:]]
            for name in names:
                commands += [command(name)] if name else []
                # `ci` reads the console's RAM itself, so the board says which page a nametable is.
                commands += READ_PRG + READ_CHR
                for i in range(4):
                    commands += ["pw %04X 0%d" % (0x2000 + 0x400 * i, i + 1), "ci 0", "ci 400", "pw %04X 00" % (0x2000 + 0x400 * i)]
            got = self.run_cmds(image(mapper, submapper), commands)
            self.assertEqual(len(got), 28 * len(cells))
            for n, cell in enumerate(cells):
                with self.subTest(mapper=mapper, submapper=submapper, step=n, write=names[n]):
                    seen, wanted = got[28 * n : 28 * n + 28], cell[1:] if n else cell
                    self.assertEqual(seen[:4], wanted[:4])
                    self.assertEqual(["".join(seen[4 + 2 * i : 6 + 2 * i])[1:] for i in range(8)], wanted[4:12])
                    tables = "".join("0" if seen[20 + 2 * i] == "0%d" % (i + 1) else "1" for i in range(4))
                    self.assertEqual(tables, TABLES.get(wanted[12], wanted[12]))

    def test_the_lines_of_the_chip(self):
        """The chip's register 1, the high half of a CHR bank, is where its A0 says."""
        for mapper, submapper, before, high in ((559, 0, "", "B400=20"), (563, 0, "", "B001=02"), (565, 0, "", "B008=02"),
                                                (570, 0, "", "B001=02"), (571, 0, "", "B004=02"), (571, 0, "6010=00", "B008=02"),
                                                (571, 2, "7010=00", "B008=02"), (617, 0, "", "B001=02"), (617, 0, "", "B004=02"),
                                                (635, 0, "", "B004=02"), (635, 0, "6020=00", "B008=02"), (635, 0, "6030=00", "B004=02")):
            with self.subTest(mapper=mapper, submapper=submapper, before=before):
                low, both = self.first_tile(mapper, before, submapper), self.first_tile(mapper, before + " " + high, submapper)
                self.assertEqual(int(both, 16) - int(low, 16), 0x20)

    def test_where_the_registers_are(self):
        """A write to each of these addresses changes the pages, or doesn't."""
        for mapper, submapper, low, heard, unheard in ((570, 0, 0x02, (0x5000, 0x5F00), (0x4F00, 0x6000, 0x7F00)),
                                                       (571, 0, 0x02, (0x6000, 0x7F00), (0x5F00,)),
                                                       (571, 2, 0x02, (0x7000, 0x7F00), (0x5F00, 0x6F00)),
                                                       (617, 0, 0x02, (0x6000, 0x7F00), (0x5F00,)),
                                                       (635, 0, 0x02, (0x6000, 0x7F00), (0x5F00,)),
                                                       (563, 0, 0x18, (), (0x5F00, 0x6000, 0x7F00))):
            still = self.pages(mapper, "", submapper)
            for page in heard + unheard:
                with self.subTest(mapper=mapper, submapper=submapper, page="%04X" % page):
                    got = self.pages(mapper, "%04X=02" % (page | low), submapper)
                    self.assertEqual(got != still, page in heard)

    def test_locks(self):
        for mapper, submapper, lock in ((571, 0, "6001"), (571, 1, "6001"), (617, 0, "6008"), (617, 1, "6008"), (635, 0, "6001")):
            with self.subTest(mapper=mapper, submapper=submapper):
                locked = self.pages(mapper, lock + "=00", submapper)
                self.assertEqual(self.pages(mapper, lock + "=00 6022=00", submapper), locked)
                self.assertNotEqual(self.pages(mapper, "6022=00", submapper), locked)
                got = self.run_cmds(image(mapper, submapper), writes(lock + "=00") + ["rst 0"] + writes("6022=00") + READ_PRG)
                self.assertEqual(" ".join(got), self.pages(mapper, "6022=00", submapper))

    def test_571_switches_its_register_off_with_its_ram(self):
        # Bit 0 of the chip's register at $9008, whose A1 is the CPU's A3.
        self.assertEqual(self.pages(571, "9008=00 6004=00"), self.pages(571, ""))
        self.assertNotEqual(self.pages(571, "9008=01 6004=00"), self.pages(571, ""))
        got = self.run_cmds(image(571, prg_ram_shift=5), writes("6123=45") + ["r 6123", "r 6923"] + writes("9008=00") + ["r 6123"])
        self.assertEqual(got, ["45", "45", "--"])

    def test_ram(self):
        for mapper, submapper in KINDS:
            with self.subTest(mapper=mapper, submapper=submapper):
                # A VRC2 without RAM has a latch of one bit at $6000-$6FFF.
                got = self.run_cmds(image(mapper, submapper), writes("6123=45") + ["r 6123", "r 7123"])
                self.assertEqual(got, ["01" if mapper in (563, 565) else "--", "--"])
                # 8 KiB of RAM answer whatever the VRC4's switch says.
                off = "9800=00" if mapper == 559 else "9002=00" if mapper in (563, 570) else "9008=00" if mapper in (571, 617, 635) else "9004=00"
                got = self.run_cmds(image(mapper, submapper, prg_ram_shift=7), writes("6123=45 7123=67 " + off) + ["r 6123", "r 7123"])
                self.assertEqual(got, ["45", "00" if (mapper, submapper) == (571, 2) else "67"])

    def test_563_interrupts_every_sixteenth_fall_of_a12(self):
        fall = ["pa 1000", "pa 0000"]
        got = self.run_cmds(image(563), writes("F008=00") + fall * 15 + ["irq"] + fall + ["irq"])
        self.assertEqual(got, ["0", "1"])
        # Any write there takes the interrupt back; $F01C starts the count again and $F00C stops the interrupts.
        got = self.run_cmds(image(563), writes("F008=00") + fall * 16 + writes("F000=00") + ["irq"] + fall * 15 + ["irq"] + fall + ["irq"])
        self.assertEqual(got, ["0", "0", "1"])
        got = self.run_cmds(image(563), writes("F008=00") + fall * 9 + writes("F01C=00") + fall * 15 + ["irq"] + fall + ["irq"])
        self.assertEqual(got, ["0", "1"])
        self.assertEqual(self.run_cmds(image(563), writes("F008=00 F00C=00") + fall * 16 + ["irq"]), ["0"])
        self.assertEqual(self.run_cmds(image(563), writes("F008=00") + fall * 16 + ["rst 0", "irq"] + fall * 16 + ["irq"]), ["0", "0"])

    def test_565_counts_lines_of_112_cycles(self):
        # From 254 the second count, 64 cycles into the second line, gives 0.
        got = self.run_cmds(image(565), writes("F000=FE F004=01") + ["clk 175", "irq", "clk 1", "irq"])
        self.assertEqual(got, ["0", "1"])
        got = self.run_cmds(image(565), writes("F000=FE F004=01") + ["clk 176"] + writes("F000=FF") + ["irq", "clk 63", "irq", "clk 1", "irq"])
        self.assertEqual(got, ["0", "0", "1"])
        # Switched off, it takes the interrupt back in the next cycle.
        got = self.run_cmds(image(565), writes("F000=FF F004=01") + ["clk 64", "irq"] + writes("F004=00") + ["clk 1", "irq"])
        self.assertEqual(got, ["1", "0"])

    def test_the_vrc4_interrupts(self):
        # Cycle mode, from 254: the second cycle interrupts.
        for mapper, submapper, setup in ((559, 0, "F000=0E F400=F0 F800=06"), (570, 0, "F000=0E F001=0F F002=06"),
                                         (571, 0, "F000=0E F004=0F F008=06"), (617, 0, "F000=0E F001=0F F002=06"),
                                         (635, 0, "F000=0E F004=0F F008=06")):
            with self.subTest(mapper=mapper):
                got = self.run_cmds(image(mapper, submapper), writes(setup) + ["clk 1", "irq", "clk 1", "irq"])
                self.assertEqual(got, ["0", "1"])

    def test_reset(self):
        """A reset clears the register beside the chip, but not 559's, and leaves the chip alone."""
        for mapper, submapper, text, wanted in ((559, 0, "8000=05 9C00=03", "05 00 03 1F"), (563, 0, "8000=05 F018=02", "05 00 1E 1F"),
                                                (570, 0, "8000=05 5001=00", "05 00 0E 0F"), (617, 0, "8000=05 6001=00", "05 00 0E 0F"),
                                                (571, 0, "8000=05 6004=00", "00 01 00 01"), (635, 0, "8000=05 6002=00", "05 00 0E 0F")):
            with self.subTest(mapper=mapper):
                got = " ".join(self.run_cmds(image(mapper, submapper), writes(text) + ["rst 0"] + READ_PRG))
                if mapper == 635:
                    # The chip's banks come from the last game's half there.
                    self.assertEqual(got, self.pages(635, "8000=05"))
                else:
                    self.assertEqual(got, wanted)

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
