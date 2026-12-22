"""Tests for the RAM cartridges (`crates/cart/src/board/ramcart.rt`): mappers 6, 8, 12 submapper
1, 17, 561 and 562.

Expected values come from the bank tables and register pictures of
https://www.nesdev.org/wiki/Super_Magic_Card, https://www.nesdev.org/wiki/INES_Mapper_006,
https://www.nesdev.org/wiki/INES_Mapper_012, https://www.nesdev.org/wiki/INES_Mapper_017,
https://www.nesdev.org/wiki/NES_2.0_Mapper_561 and
https://www.nesdev.org/wiki/NES_2.0_Mapper_562.
"""
import subprocess

from cart_helpers import BoardCase, nes2
from harness import STATECHECK, ines, ratnes

# Every byte of PRG is the number of its 8 KiB, and every byte of CHR that of its 1 KiB.
PRG = bytes(i // 0x2000 for i in range(0x80000))
CHR = bytes(i // 0x400 for i in range(0x40000))
SLOTS = "r 8000;r A000;r C000;r E000"
VALUES = (0x00, 0x01, 0x02, 0x07, 0x13, 0x25, 0x3A, 0x5C, 0x9E, 0xB7, 0xFF)


def latched(mode, v, custom):
    """The 8 KiB PRG banks of a latch mode, and its 8 KiB CHR bank or None where it stays."""
    pair = lambda bank: [2 * bank, 2 * bank + 1]
    if mode == 0:
        return pair(v & 7) + pair(7), 0
    if mode == 1:
        return pair(v >> 2 & 15) + pair(7), v & 3
    if mode == 2:
        return pair(v & 15) + pair(15), 0
    if mode == 3:
        return pair(15) + pair(v & 15), v >> 4 & 3
    if mode == 4:
        return pair(2 * (v >> 4 & 3)) + pair(2 * (v >> 4 & 3) + 1), v & 3
    if mode == 5:
        return pair(6) + pair(7), v & 3
    if custom and mode == 6:
        return [v & 15, v >> 4] + pair(7), None
    if custom:
        return [v & 14, v >> 4 | 1] + pair(7), None
    return pair(6) + pair(7), v & 1 if mode == 6 else 0


def hexed(values):
    return ["%02X" % v for v in values]


class RamCase(BoardCase):
    def image(self, mapper, submapper=1, prg=PRG, chr_data=CHR, **more):
        return nes2(prg, chr_data, mapper=mapper, submapper=submapper, **more)

    def check(self, image, pairs):
        """`pairs` of commands and what they print."""
        got = self.run_cmds(image, [cmds for cmds, _ in pairs])
        want = [word for _, words in pairs for word in words.split()]
        self.assertEqual(got, want)


class TestLatch(RamCase):
    def test_modes_of_the_header(self):
        for mapper in (6, 561, 562):
            for mode in range(8):
                cmds, want, shown = [], [], 0
                for v in VALUES:
                    banks, chr8 = latched(mode, v, mapper != 6)
                    shown = shown if chr8 is None else chr8
                    cmds.append("w 8000 %02X;%s;pr 0000;pr 1C00" % (v, SLOTS))
                    want += hexed(banks + [8 * shown, 8 * shown + 7])
                self.assertEqual(self.run_cmds(self.image(mapper, mode), cmds), want, (mapper, mode))

    def test_modes_of_the_register(self):
        for mapper in (6, 17, 561, 562):
            # 17 starts in its 4M mode with small CHR banks.
            image, shown = self.image(mapper), 0
            cmds, want = ["w 43FF 00"] + (["w 4500 46"] if mapper == 17 else []), []
            for mode in (3, 6, 0, 7, 5, 2, 4, 7, 1, 6):
                for v in VALUES:
                    banks, chr8 = latched(mode, v, mapper > 17)
                    cmds.append("w 42FF %02X;w FFFF %02X;%s;pr 0400" % (mode << 5, v, SLOTS))
                    shown = shown if chr8 is None else chr8
                    want += hexed(banks + [8 * shown + 1])
            self.assertEqual(self.run_cmds(image, cmds), want, mapper)

    def test_custom_modes_keep_the_last_chr_bank(self):
        """Bung's and Venus's modes 6 and 7."""
        for mapper in (561, 562):
            for mode in ("C0", "E0"):
                self.check(self.image(mapper), [("w 8000 02;pr 0000", "10"), ("w 42FF %s;pr 0000" % mode, "10"),
                                                ("w 8000 01;pr 0000", "10")])

    def test_older_headers(self):
        """Mapper 6 is UN1ROM then, and 8 GNROM in both."""
        for image, mode in ((ines(PRG[:0x40000], CHR[:0x8000], mapper=6), 1),
                            (ines(PRG[:0x40000], CHR[:0x8000], mapper=8), 4), (self.image(8, 0), 4)):
            cmds, want = [], []
            for v in VALUES:
                banks, chr8 = latched(mode, v, False)
                cmds.append("w C000 %02X;%s;pr 0000" % (v, SLOTS))
                want += hexed(banks + [8 * chr8])
            self.assertEqual(self.run_cmds(image, cmds), want)

    def test_a_smaller_image_repeats(self):
        image = self.image(6, 2, PRG[:0x20000], CHR[:0x2000])
        self.check(image, [("w 8000 09;" + SLOTS, "02 03 0E 0F"), ("w 42FF 20;w 8000 07;pr 0000;pr 1C00", "00 07")])

    def test_program_memory(self):
        """With bit 1 of the address clear it can be written, and the latch cannot."""
        for mapper in (6, 561, 562):
            self.check(self.image(mapper, 2), [
                ("w 8000 05;w 8123 77;r 8123;w 8000 05;r 8123", "0E 0A"),
                ("w 42FD 40;w 8123 5A;w FFFE A5;r 8123;r 8124;r FFFE;" + SLOTS, "5A 0A A5 0A 0B 1E 1F"),
                ("w 42FF 40;w 8000 04;r 8123;w 8000 05;r 8123;r FFFE", "08 5A A5")])

    def test_character_memory(self):
        """The first four modes let the PPU write it, whatever chooses the banks."""
        for mapper in (6, 561, 562):
            for mode in range(8):
                got = self.run_cmds(self.image(mapper, mode), ["pw 1234 E7;pr 1234;w 43FE 00;pw 1235 E8;pr 1235"])
                self.assertEqual(got, ["E7", "E8"] if mode < 4 else ["04", "04"], (mapper, mode))

    def test_mirroring(self):
        for mapper in (6, 17, 561, 562):
            for flag, want in ((0, "11 11 22 22"), (1, "11 22 11 22")):
                self.check(self.image(mapper, mirroring=flag), [
                    ("pw 2000 11;pw 2C00 22;pr 2000;pr 2400;pr 2800;pr 2C00", want)])
            self.check(self.image(mapper), [
                ("w 42FE 20;pw 2000 11;w 42FE 30;pw 2000 22", ""),
                ("w 42FE 20;pr 2000;pr 2400;pr 2800;pr 2C00", "11 11 11 11"),
                ("w 42FE 30;pr 2000;pr 2400;pr 2800;pr 2C00", "22 22 22 22"),
                ("w 42FF 20;pr 2000;pr 2400;pr 2800;pr 2C00", "11 22 11 22"),
                ("w 42FF 30;pr 2000;pr 2400;pr 2800;pr 2C00", "11 11 22 22")])


class TestBanks(RamCase):
    WRITES = "w 8000 14;w A000 2D;w C000 A6;w E000 FF"

    def test_2m(self):
        """Four registers with the CHR bank in their lower bits; the latch's modes write them too."""
        for mapper in (6, 17):
            self.check(self.image(mapper), [
                ("w 4500 42;w 43FF 00;" + self.WRITES, ""), ("w 43FE 01;%s;pr 0000" % SLOTS, "05 0B 29 3F 08"),
                ("w A000 22;%s;pr 0000" % SLOTS, "05 08 29 3F 10"), ("w 43FF 03;r C000;pr 0000", "0E 18")])
        self.check(self.image(561), [
            (self.WRITES + ";w 43FE 01;%s;pr 0000" % SLOTS, "05 0B 29 3F 08"),
            ("w 43FC 00;w 43FD 00;%s;pr 0000" % SLOTS, "05 0B 29 3F 08")])
        # Venus's has four bits of its own and a fifth for all, and `$4411` gives all six.
        self.check(self.image(562), [
            (self.WRITES + ";w 43FE 01;%s;pr 0000" % SLOTS, "05 0B 09 0F 08"),
            ("w 43FE 42;%s;pr 0000" % SLOTS, "15 1B 19 1F 10"), ("w 4411 80;" + SLOTS, "05 0B 29 3F"),
            ("w 43FF 00;%s" % SLOTS, "05 0B 29 3F"), ("w 4411 00;r C000", "0E")])

    def test_4m(self):
        for mapper in (6, 17):
            self.check(self.image(mapper), [
                ("w 4500 42;w 43FC 02", ""), ("w 4504 3E;w 4505 01;w 4506 20;w 4507 7F;%s;pr 0000" % SLOTS,
                                              "3E 01 20 3F 10")])
            # A write from $8000 on moves the CHR bank alone.
            self.check(self.image(mapper), [
                ("w 4500 42;w 43FC 00;w 4504 3E;w 4506 20;w 8000 15;w C000 17;r 8000;r C000;pr 0000", "3E 20 18")])
        # Outside that mode they are the 2M mode's.
        self.check(self.image(6), [("w 43FE 00;w 4504 15;w 4506 3E;%s;pr 0000" % SLOTS, "05 3D 0F 3F 10")])

    def test_where_the_banks_start(self):
        """The last four, for the two that start in the 4M mode."""
        for mapper in (12, 17):
            self.check(self.image(mapper, prg=PRG[:0x20000], chr_data=CHR[:0x20000]), [(SLOTS, "0C 0D 0E 0F")])

    def test_magic_card_4m(self):
        """What the header calls CHR ROM is in the upper half of PRG memory; CHR memory is empty."""
        self.check(self.image(12, prg=PRG[:0x20000], chr_data=CHR[:0x20000]), [
            ("w 4504 20;w 4505 21;w 4506 2F;w 4507 30;" + SLOTS, "00 08 78 00"),
            ("pr 0000;pr 1FFF;pw 0010 3C;pr 0010", "00 00 3C")])

    def test_small_chr_banks(self):
        regs = (0x80, 0x01, 0xFF, 0x13, 0x47, 0x2A, 0x00, 0xC8)
        reads = ";".join("pr %04X" % (0x400 * i + 5) for i in range(8))
        want = " ".join(hexed(regs))
        for mapper, first, on, off in ((17, 0x4510, "w 4500 47", "w 4500 46"), (6, 0x4510, "w 4500 47", "w 4500 46"),
                                       (562, 0x4400, "w 4411 40", "w 4411 00")):
            write = ";".join("w %04X %02X" % (first + i, v) for i, v in enumerate(regs))
            self.check(self.image(mapper), [
                ("w 43FF 03;%s;%s;%s" % (off, write, reads), "18 19 1A 1B 1C 1D 1E 1F"),
                (on + ";" + reads, want), ("pw 0405 EE;%s;w 8000 00;pr 0405" % off, "EE")])

    def test_mmc4_mode(self):
        """4 KiB banks, by the tile that the PPU read last; that read still has the old bank."""
        pairs = zip((20, 36, 48, 132), (0, 2, 4, 6))
        write = ";".join("w %04X %02X;w %04X %02X" % (0x4510 + at, v, 0x4511 + at, v) for v, at in pairs)
        self.check(self.image(17), [
            ("w 4500 43;%s;pr 0000;pr 0C00;pr 1000" % write, "14 17 30"),
            ("pr 0FE8;pr 0000;pr 0C00;pr 1000", "17 24 27 30"), ("pr 1FEF;pr 1000;pr 1C00;pr 0000", "33 84 87 24"),
            ("pr 0FD7;pr 0FE0;pr 0FF0;pr 0000", "27 27 27 24"), ("pr 0FDF;pr 0000;pr 1FD8;pr 1000", "27 14 87 30"),
            # Without the small banks the mode means nothing.
            ("w 4500 42;w 43FF 00;pr 0000;pr 0FE8;pr 0000", "00 03 00")])

    def test_small_banks_at_the_start(self):
        """A game that never chooses any sees the first 8 KiB."""
        self.check(self.image(17), [(";".join("pr %04X" % (0x400 * i) for i in range(8)), "00 01 02 03 04 05 06 07")])

    def test_nametables_in_chr_memory(self):
        self.check(self.image(17), [
            ("w 4518 10;w 4519 F1;w 451A 32;w 451B 10", ""), ("w 4500 45;pr 2000;pr 2400;pr 2800;pr 2FFF", "10 F1 32 10"),
            ("pw 2005 77;pr 2005;pr 2C05;pr 3005;pr 2405", "77 77 77 F1"), ("w 4510 10;pr 0005", "77"),
            # The console's own is as it was.
            ("w 4500 47;pr 2005", "00")])


class TestMemory(RamCase):
    def test_work_ram(self):
        """32 KiB behind $6000, by bits 4 and 5 of $4500."""
        self.check(self.image(17), [
            (";".join("w 4500 %02X;w 6000 %02X;w 7FFF %02X" % (0x47 + 16 * i, 0x11 * i, 0x80 + i) for i in range(4)), ""),
            (";".join("w 4500 %02X;r 6000;r 7FFF" % (0x47 + 16 * i) for i in (2, 0, 3, 1)), "22 82 00 80 33 83 11 81")])
        for mapper in (561, 562):
            self.check(self.image(mapper), [("w 6000 12;w 7FFF 34;r 6000;r 7FFF;r 5000;r 5FFF", "12 34 -- --")])

    def test_scratch_ram(self):
        """4 KiB at $5000, with copies of $4500 to $451F from $5500 on."""
        self.check(self.image(6), [
            ("w 5000 12;w 5FFF 34;r 5000;r 5FFF;r 5123", "12 34 00"), ("w 4502 9A;w 4512 99;w 451F 98", ""),
            ("r 5502;r 5512;r 551F;r 5520", "9A 99 98 00"), ("w 42FF 20;r 52FF", "00")])

    def test_state_registers(self):
        self.check(self.image(6), [
            ("r 4500;r 4501", "4F 03"), ("w 42FE B0;r 4500", "6E"), ("w 42FC 40;r 4500", "50"),
            ("w 42FF 20;w 8000 A7;r 4501;w 43FD 02;r 4501;w 43FC 01;r 4501;w 43FE 03;r 4501", "A7 A5 A4 A6"),
            ("r 4502;r 4510;r 42FF;r 43FF", "-- -- -- --")])
        self.check(self.image(561), [("r 4500;r 4501;r 4411;r 4400", "-- -- -- --")])
        self.check(self.image(562), [
            ("w 4403 5A;w 4407 A5;r 4403;r 4407;r 4401;w 4411 C2;r 4411", "5A A5 01 C2"),
            ("pa 0C10;r 4420;pa 1FFF;r 4420;pa 2C00;r 4420;pa 0000;r 4420", "5A A5 A5 00"), ("r 4500;r 4501", "-- --")])


class TestInterrupts(RamCase):
    def test_magic_card(self):
        """Up to 0. Any of the registers takes the interrupt back; $4503 starts it and $4501 stops."""
        self.check(self.image(17), [
            ("w 4502 FD;clk 9;irq", "0"), ("w 4502 FD;w 4503 FF;clk 2;irq;clk 1;irq;clk 100;irq", "0 1 1"),
            ("w 4502 FE;irq;w 4503 FF;clk 1;irq;clk 1;irq;w 4503 FF;irq", "0 0 1 0"),
            ("w 4502 FF;clk 1;irq;w 4501 00;irq;w 4502 FF;clk 9;irq", "1 0 0"),
            ("w 4502 00;w 4503 80;clk 32767;irq;clk 1;irq", "0 1")])

    def test_magic_card_by_a12(self):
        """Every rise counts, however soon after the last."""
        self.check(self.image(17), [
            ("w 4500 4F;pa 0000;w 4502 FD;w 4503 FF;clk 50;irq", "0"), ("pa 1000;pa 1FF0;pa 0000;pa 1000;irq", "0"),
            ("pa 2000;irq;pa 3000;irq", "0 1"), ("w 4502 FF;w 4503 FF;w 4500 47;pa 0000;pa 1000;irq;clk 1;irq", "0 1")])

    def test_disk_system(self):
        """1,792 master clocks are 149 1/3 CPU cycles, so every third takes 150."""
        for mapper in (6, 17, 561):
            self.check(self.image(mapper), [
                ("clk 1000;irq;w 4025 80;clk 149;irq;clk 1;irq", "0 0 1"), ("w 4024 00;irq;clk 148;irq;clk 1;irq", "0 0 1"),
                ("w 4024 FF;clk 148;irq;clk 1;irq", "0 1"), ("w 4024 00;clk 149;irq;clk 1;irq", "0 1"),
                ("w 4025 00;irq;clk 1000;irq", "0 0")])
        self.check(self.image(562), [("w 4025 80;clk 1000;irq", "0")])

    def test_super_game_doctor(self):
        """A second byte that isn't 0 starts it, and 0 stops it and takes the interrupt back."""
        self.check(self.image(561), [
            ("w 4100 FE;clk 5;irq;w 4100 FE;w 4101 FF;clk 1;irq;clk 1;irq", "0 0 1"), ("w 4100 00;irq", "1"),
            ("w 4101 00;irq;clk 70000;irq", "0 0"), ("w 4101 FF;clk 255;irq;clk 1;irq", "0 1")])

    def test_turbo_game_doctor(self):
        """A target. The counter runs on from $8000 to $FFFF, and a positive target takes it back."""
        self.check(self.image(562), [
            ("w 440C 00;w 440D 05;w 440C 80;clk 4;irq;clk 1;irq;r 440C;r 440D", "0 1 80 05"),
            ("w 440D 09;irq;clk 3;irq;clk 1;irq", "0 0 1"), ("w 440C 81;irq;clk 256;irq;r 440C;r 440D", "0 1 81 09"),
            ("w 440C 7F;irq;clk 50;irq;r 440C;r 440D", "0 0 80 00"),
            ("w 440D 00;w 440C FF;clk 32511;irq;clk 1;irq;clk 40000;r 440C;r 440D", "0 1 FF FF")])


class TestStart(RamCase):
    TRAINER = bytes(0x80 | i & 0x3F for i in range(512))

    def test_a_call(self):
        """A Magic Card's trainer is at $7000 and is called at $7003, before the game starts."""
        for mapper in (6, 8, 12):
            image = self.image(mapper, prg=PRG[:0x20000], trainer=self.TRAINER)
            last = "03 03" if mapper == 8 else "0F 0F"  # GNROM starts with its first bank.
            self.check(image, [
                ("r 7000;r 7003;r 71FF;w 7003 99;r 7003", "80 83 BF 99"), ("r 5FF0;r FFFC;r FFFD", "00 F0 5F"),
                (";".join("r 5FF%d" % i for i in range(6)), "20 03 70 6C FC FF"), ("r FFFC;r FFFD;r 5FF0", last + " 00")])
            # Without a trainer the game starts by itself.
            self.check(self.image(mapper, prg=PRG[:0x20000]), [("r FFFC;r FFFD;r 5FF0", last + " 00")])
            self.check(image, [("r FFFC;rst 1;r FFFC;r FFFD", "F0 " + last)])

    def test_a_jump(self):
        """A Super Magic Card's can load at four places, and starts instead of the game."""
        for submapper, at in enumerate((0x7000, 0x5D00, 0x5E00, 0x5F00)):
            image = self.image(17, submapper, trainer=self.TRAINER)
            self.check(image, [
                ("r %04X;r %04X;r %04X" % (at, at + 5, at + 0x1FF), "80 85 BF"),
                ("w %04X 42;r %04X;r %04X" % (at + 5, at + 5, at + 6), "42 86"),
                ("r FFFC;r FFFD;r FFFC;r FFFD", "00 %02X 3F 3F" % (at >> 8))])

    def test_a_described_trainer(self):
        """Bung's and Venus's: where it loads and what to call are in front of it."""
        for mapper in (561, 562):
            misc = bytes((0x34, 0x72, 0x40, 0x72)) + self.TRAINER[:100]
            self.check(self.image(mapper, misc=misc), [
                ("r 7233;r 7234;r 7235;r 7297;r 7298;w 7235 01;r 7235", "00 80 81 A3 00 01"),
                ("r FFFC;r FFFD;" + ";".join("r 5FF%d" % i for i in range(6)), "F0 5F 20 40 72 6C FC FF"),
                ("r FFFC;r FFFD;r 5FF0", "0F 0F --")])
            # Loaded, but nothing to call.
            self.check(self.image(mapper, misc=misc[:2] + bytes(2) + misc[4:]), [("r 7234;r FFFC;r FFFD", "80 0F 0F")])

    def test_a_console_starts_it(self):
        """The trainer leaves $5A for the game, which turns it into $55 and then sees no $5A."""
        put = b"\xA9\x5A\x85\x10"  # LDA #$5A, STA $10
        game = b"\xA5\x10\x49\x0F\x85\x10\x4C\x06\x80"  # LDA $10, EOR #$0F, STA $10, JMP $8006
        prg = bytearray(0x20000)
        for bank in range(0, 0x20000, 0x2000):
            prg[bank:bank + len(game)] = game
        prg[-4:-2] = b"\x00\x80"
        prg = bytes(prg)
        called = (b"\xEA" * 3 + put + b"\x60").ljust(512, b"\x00")
        jumped = (put + b"\x6C\xFC\xFF").ljust(512, b"\x00")
        described = b"\x00\x73\x02\x73\xEA\xEA" + put + b"\x60"
        for want, image in ((0x55, self.image(6, prg=prg, trainer=called)), (0x55, self.image(12, prg=prg, trainer=called)),
                            (0x55, self.image(17, 0, prg, trainer=jumped)), (0x55, self.image(17, 2, prg, trainer=jumped)),
                            (0x55, self.image(561, prg=prg, misc=described)), (0x55, self.image(562, prg=prg, misc=described)),
                            (0x0F, self.image(6, prg=prg)), (0x0F, self.image(17, prg=prg))):
            done = ratnes("run", self.rom(image), "--region", "ntsc", "--frames", 3, "--peek", "0010")
            self.assertEqual(done.returncode, 0, done.stderr)
            self.assertEqual(int(done.stdout.split(b"peek 0010=")[1][:2], 16), want)


class TestState(RamCase):
    def test_round_trip(self):
        # A program that writes what it counts to every place there is.
        loop = b"\xE8\x8A\x9D\x00\x45\x9D\x00\x44\x9D\xFC\x42\x9D\xFC\x43\x9D\x00\x60\x4C\x00\x80"
        prg = bytearray(b"\xEA" * 0x20000)
        for bank in range(0, 0x20000, 0x2000):
            prg[bank:bank + len(loop)] = loop
        prg[-4:-2] = b"\x00\x80"
        for mapper in (6, 8, 12, 17, 561, 562):
            path = self.rom(self.image(mapper, prg=bytes(prg)))
            done = subprocess.run([STATECHECK, "roundtrip", path, "200", "3"], capture_output=True, timeout=60)
            self.assertEqual(done.returncode, 0, (mapper, done.stdout + done.stderr))
