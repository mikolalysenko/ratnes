"""Tests for the Famicom Disk System (`crates/cart/src/board/fds.rt`, `fds_drive.rt` and
`fds_sound.rt`), mapper 20.

What is expected comes from https://www.nesdev.org/wiki/Family_Computer_Disk_System,
https://www.nesdev.org/wiki/FDS_disk_format, https://www.nesdev.org/wiki/FDS_audio and the threads
that `fds.rt` names. The program in the place of Nintendo's is the tests' own.
"""
import math
import os
import random
import subprocess
from fractions import Fraction

import audio_checks
from cart_helpers import BoardCase
from fds_helpers import SIDE, block, crc_bits, disk_file, image, misc, player, reader, side_blocks, track, writer
from harness import RATNES, STATECHECK, ines, ratnes

PROGRAM = bytes((i * 7 + (i >> 8)) & 0xFF for i in range(8192))
# A bit takes 224 periods of the clock that the CPU divides by 12.
BIT = Fraction(224, 12)
READ, WRITE = 0x65, 0x61
CPU = 236250000 / 11 / 12


class FdsCase(BoardCase):
    def values(self, disks, cmds):
        return self.run_cmds(image(PROGRAM, disks), cmds)


class TestMemory(FdsCase):
    def test_ram_and_program(self):
        cmds = ["w %X %02X" % (a, a >> 8 ^ a & 0xFF) for a in (0x6000, 0x7FFF, 0x8000, 0xBEEF, 0xDFFF)]
        cmds += ["w E000 55", "w FFFF 55"]
        places = (0x6000, 0x7FFF, 0x8000, 0xBEEF, 0xDFFF, 0xE000, 0xE123, 0xFFFF, 0x4020, 0x4025, 0x5000)
        got = self.values(misc([]), cmds + ["r %X" % a for a in places])
        want = ["%02X" % (a >> 8 ^ a & 0xFF) for a in places[:5]]
        want += ["%02X" % PROGRAM[a - 0xE000] for a in places[5:8]] + ["--"] * 3
        self.assertEqual(got, want)

    def test_chr_is_ram_and_mirroring(self):
        cmds = ["pw 1234 5A;pr 1234;w 4023 01"]
        cmds += ["pw 2000 11;pw 2400 22;pw 2800 33;w 4025 %02X;%s;r 4030" % (c, "pr 2000;pr 2400;pr 2800")
                 for c in (0x26, 0x2E)]
        # Vertical mirroring first: $2800 is $2000. With bit 3 it is horizontal, and $2400 is $2000.
        got = self.values(misc([]), cmds)
        self.assertEqual(got, ["5A", "33", "22", "33", "00", "33", "33", "22", "08"])


class TestTimer(FdsCase):
    def fires(self, setup, cycles):
        """In which cycles after `setup` the IRQ begins, reading $4030 each time."""
        out = self.values(misc([]), [setup] + ["clk 1;irq;r 4030"] * cycles)
        return [i + 1 for i in range(cycles) if out[2 * i] == "1"], out

    def test_once(self):
        got, out = self.fires("w 4023 01;w 4020 0A;w 4021 00;w 4022 02", 60)
        self.assertEqual(got, [11])
        self.assertEqual(out[21], "01")

    def test_repeats(self):
        got, _ = self.fires("w 4023 01;w 4020 0A;w 4021 00;w 4022 03", 60)
        self.assertEqual(got, [11, 22, 33, 44, 55])

    def test_reload_outlives_a_stop(self):
        """Four games depend on it: https://forums.nesdev.org/viewtopic.php?t=16507"""
        got, _ = self.fires("w 4023 01;w 4020 05;w 4021 00;w 4022 02;clk 9;w 4022 00;w 4022 02", 20)
        self.assertEqual(got, [6])

    def test_reload_can_be_written_while_disabled(self):
        got, _ = self.fires("w 4023 00;w 4020 07;w 4021 00;w 4023 01;w 4022 02", 20)
        self.assertEqual(got, [8])

    def test_needs_the_disk_registers(self):
        self.assertEqual(self.fires("w 4023 00;w 4020 07;w 4021 00;w 4022 02", 20)[0], [])

    def test_acknowledged(self):
        start = "w 4023 01;w 4020 03;w 4021 00;w 4022 03;clk 4;irq;"
        for ack, left in (("r 4030", "0"), ("w 4022 00", "0"), ("w 4023 00", "0"), ("r 4031", "1"), ("w 4022 03", "1")):
            out = self.values(misc([]), [start + ack, "irq"])
            self.assertEqual((out[0], out[-1]), ("1", left), ack)


class TestRefresh(FdsCase):
    """https://forums.nesdev.org/viewtopic.php?t=26359"""

    def test_quiet_without_ram(self):
        self.assertEqual(self.values(misc([]), ["w 4023 81;clk 100000;irq;r 4030"]), ["0", "00"])

    def busy(self, enable, count):
        """`count` cycles that all use the RAM, after the refresh has gone round once."""
        cmds = ["w 4023 %02X;clk 128" % enable] + ["w 6000 00;clk 1"] * count
        return self.values(misc([]), cmds + ["irq", "r 4030", "irq"])

    def test_interrupts(self):
        self.assertEqual(self.busy(0x81, 3245), ["0", "00", "0"])
        self.assertEqual(self.busy(0x81, 3246), ["1", "02", "0"])

    def test_only_when_enabled(self):
        self.assertEqual(self.busy(0x01, 3300), ["0", "00", "0"])

    def test_program_refreshes(self):
        """Reads of $E000 leave the RAM alone, and one of 26 cycles is enough."""
        cmds = ["w 4023 81"] + (["r 6000;clk 1"] * 24 + ["r E000;clk 1"]) * 300 + ["irq"]
        self.assertEqual(self.values(misc([]), cmds)[-1], "0")
        cmds = ["w 4023 81"] + (["r 6000;clk 1"] * 25 + ["r E000;clk 1"]) * 300 + ["irq"]
        self.assertEqual(self.values(misc([]), cmds)[-1], "1")


    def test_rows(self):
        """All 128 rows have to be refreshed. Until then the watchdog has the 4,095 cycles that $4023 gave it."""
        for before in ("", "clk 1000;w 4023 00;"):
            for free, left in ((127, 4095 - 127), (128, 3245)):
                for count, irq in ((left, "0"), (left + 1, "1")):
                    cmds = ["w 4023 81;" + before + "w 4023 81;clk %d" % free] + ["w 6000 00;clk 1"] * count + ["irq"]
                    self.assertEqual(self.values(misc([]), cmds), [irq], (before, free, count))

    def test_acknowledged_by_its_switch(self):
        """Clearing bit 7 of $4023 alone takes the interrupt back."""
        cmds = ["w 4023 81;clk 128"] + ["w 6000 00;clk 1"] * 3246 + ["irq;w 4023 01;irq;r 4030"]
        self.assertEqual(self.values(misc([]), cmds), ["1", "0", "00"])


class TestEnable(FdsCase):
    def test_clearing_resets(self):
        out = self.values(misc([]), ["w 4023 01;w 4026 05;w 4025 2D;r 4030;r 4033;w 4023 00;r 4030;r 4033",
                                     "w 4026 05;w 4025 2D;r 4030;r 4033;w 4023 01;r 4030;r 4033"])
        self.assertEqual(out, ["08", "85", "00", "7F", "00", "7F", "00", "7F"])


class TestDrive(FdsCase):
    DATA = [bytes([1]) + b"*TESTS*" + bytes(range(48)), bytes([2, 1]), bytes(range(256))]

    def start(self, control=0x25):
        return "w 4023 01;w 4025 26;w 4025 %02X" % control

    def ready(self, cmds, **more):
        return self.values(misc([track(self.DATA)], **more), cmds)

    def test_status(self):
        off = "w 4023 01;r 4032;"
        self.assertEqual(self.ready([off]), ["42"])
        self.assertEqual(self.ready([off], protected=True), ["46"])
        self.assertEqual(self.ready([off], first=0), ["47"])
        self.assertEqual(self.ready([off + "disk 0;r 4032;disk 1;r 4032"]), ["42", "47", "42"])

    def test_gets_ready_and_goes_back(self):
        """Ready after 20 times 8 bits, and again after the end and 40 times 8 bits."""
        bits = 8 * len(track(self.DATA))
        bits += -bits % 128
        cycles = lambda n: int(n * BIT)
        out = self.ready([self.start(), "clk %d;r 4032" % cycles(158), "clk %d;r 4032" % cycles(6),
                          "clk %d;r 4032;r 4030" % cycles(bits - 10), "clk %d;r 4032;r 4030" % cycles(12),
                          "clk %d;r 4032" % cycles(312), "clk %d;r 4032;r 4030" % cycles(8)])
        self.assertEqual(out, ["42", "40", "40", "00", "42", "40", "42", "40", "00"])

    def reads(self, count, **more):
        """The bytes that a program gets that polls in every cycle, and when."""
        lead = int(BIT * 28200)
        cmds = [self.start(), "clk %d;w 4025 %02X" % (int(BIT * 170) + lead, READ)]
        out = self.ready(cmds + ["clk 1;r 4030;r 4031"] * count, **more)
        found = []
        for i in range(count):
            if int(out[2 * i], 16) & 0x80:
                found.append((i, int(out[2 * i + 1], 16), int(out[2 * i], 16)))
        return found

    def test_reads_a_block(self):
        found = self.reads(15000)
        want = block(self.DATA[0])[1:]
        self.assertGreater(len(found), 60)
        self.assertEqual(bytes(b for _, b, _ in found[:58]), want)
        # 149 1/3 cycles apart, and bit 4 is clear with the last byte of the CRC.
        times = [t for t, _, _ in found[:58]]
        self.assertEqual({b - a for a, b in zip(times, times[1:])}, {149, 150})
        self.assertEqual(round((times[57] - times[0]) * 3 / 57), 448)
        self.assertEqual(found[57][2] & 0x10, 0)
        self.assertEqual(found[55][2] & 0x10, 0x10)

    def test_flag_interrupts(self):
        lead = int(BIT * 28200)
        cmds = [self.start(), "clk %d;w 4025 E5" % (int(BIT * 170) + lead), "irq;clk 6000;irq;r 4030;irq;r 4031;irq"]
        out = self.ready(cmds)
        self.assertEqual((out[0], out[1], out[3], out[5]), ("0", "1", "1", "0"))

    def test_stopping_the_motor_ends_a_transfer(self):
        lead = int(BIT * 28200)
        cmds = [self.start(), "clk %d;w 4025 E5;clk 6000;irq;r 4030" % (int(BIT * 170) + lead)]
        out = self.ready(cmds + ["w 4025 E6;irq;r 4030;clk 6000;irq;r 4030"])
        # Later the head is on its way back, which is bit 6.
        self.assertEqual((out[0], out[2:]), ("1", ["0", "00", "0", "40"]))

    def test_motor_off_on_the_way(self):
        """The head goes home at once or from the end of the disk, by the image's second byte."""
        bits = 8 * len(track(self.DATA))
        bits += -bits % 128
        cycles = lambda n: int(n * BIT)
        begin = [self.start(), "clk %d;r 4032;w 4025 26;clk %d;w 4025 25;clk 100;r 4032" % (cycles(170), cycles(30))]
        # 20 times 8 bits after the start and 40 times 8 for the way back, in which the motor is on again.
        out = self.ready(begin + ["clk %d;r 4032" % cycles(270), "clk %d;r 4032" % cycles(30)], stops=True)
        self.assertEqual(out, ["40", "42", "42", "40"])
        # Else the head has all of the disk before it, and the same way back.
        out = self.ready(begin + ["clk %d;r 4032" % cycles(bits - 60), "clk %d;r 4030" % cycles(30),
                                  "clk %d;r 4032" % cycles(280), "clk %d;r 4032" % cycles(40)], stops=False)
        self.assertEqual(out, ["40", "42", "42", "40", "42", "40"])

    def test_waits_for_the_motor_again(self):
        """If the motor is off as the head gets home, it has to get up to speed again."""
        cycles = lambda n: int(n * BIT)
        out = self.ready([self.start(), "clk %d;r 4032;w 4025 26;clk %d;w 4025 25" % (cycles(170), cycles(400)),
                          "clk %d;r 4032" % cycles(155), "clk %d;r 4032" % cycles(10)], stops=True)
        self.assertEqual(out, ["40", "42", "40"])

    def erased(self, **more):
        """What is read first after a program wrote without a transfer until the first block was over."""
        over = 28300 + 8 * len(block(self.DATA[0])) + 400
        cmds = [self.start(0x21), "w 4024 FF;clk %d;w 4025 26;clk 20000" % int(BIT * (160 + over)), self.start()]
        cmds += ["clk %d;w 4025 65" % int(BIT * (170 + 28200))]
        out = self.ready(cmds + ["clk 1;r 4030;r 4031"] * 31000, **more)
        got = [int(b, 16) for s, b in zip(out[::2], out[1::2]) if int(s, 16) & 0x80]
        return bytes(got[:4])

    def test_zeros_without_a_transfer(self):
        self.assertEqual(self.erased(), block(self.DATA[1])[1:])

    def test_protected(self):
        self.assertEqual(self.erased(protected=True), block(self.DATA[0])[1:5])

    def test_writes_and_reads_back(self):
        """A block that the program sends, with the chip's CRC, between the first gap and the end."""
        rng = random.Random(5)
        data = bytes(rng.randrange(256) for _ in range(20))
        begin = int(BIT * 300)
        cmds = [self.start(0x21), "clk %d" % begin, "w 4024 80;w 4025 61;clk 25"]
        cmds += ["w 4024 %02X;clk 149;r 4030;clk %d" % (b, i % 3 == 0) for i, b in enumerate(data)]
        cmds += ["w 4025 71;clk 448;w 4025 21;clk 3000"]
        # Back to the first track, and then through the gap.
        cmds += ["w 4025 26;clk 20000", self.start(), "clk %d;w 4025 65" % int(BIT * 200)]
        out = self.ready(cmds + ["clk 1;r 4030;r 4031"] * 8000)
        out = out[len(data):]
        got = [(int(b, 16), int(s, 16)) for s, b in zip(out[::2], out[1::2]) if int(s, 16) & 0x80]
        want = block(data)[1:]
        self.assertEqual(bytes(b for b, _ in got[:len(want)]), want)
        self.assertEqual(got[len(want) - 1][1] & 0x10, 0)


class TestSound(FdsCase):
    """A model of the page in Python beside the chip."""

    STEP = [0, 1, 2, 4, None, -4, -2, -1]

    def pitch(self, pitch, counter, gain):
        temp = counter * gain
        if temp & 0x0F and not temp & 0x800:
            temp += 0x20
        temp = (temp + 0x400) >> 4 & 0xFF
        return pitch * temp & 0xFFFFF

    def test_wave_and_table(self):
        rng = random.Random(11)
        for pitch, bend, gain, forced in ((0x123, 0x0, 0, 0), (0xFFF, 0x345, 20, 0), (0x400, 0x7FF, 63, 0),
                                          (0x222, 0x001, 33, 0x40)):
            wave = [rng.randrange(64) for _ in range(64)]
            table = [rng.randrange(8) for _ in range(32)]
            cmds = ["w 4023 02;w 408A FF;w 4089 80;w 4087 80;w 4085 00;w 4083 80"]
            cmds += ["w %X %02X" % (0x4040 + i, v) for i, v in enumerate(wave)]
            cmds += ["w 4088 %02X" % v for v in table]
            cmds += ["w 4089 01;w 4080 A0;w 4084 %02X;w 4086 %02X" % (0x80 | gain, bend & 0xFF)]
            cmds += ["w 4082 %02X;w 4087 %02X;w 4083 %02X" % (pitch & 0xFF, bend >> 8 | forced, pitch >> 8)]
            cmds += ["clk 16;snd;r 4091;r 4093;r 4097"] * 400
            out = self.values(misc([]), cmds)
            at, place, counter = 0, 0, 0
            for i in range(400):
                low = (place & 0xFFF) + bend
                if low >= 0x1000 or forced:
                    step = self.STEP[table[place >> 13]]
                    counter = 0 if step is None else (counter + step + 64) % 128 - 64
                    place = (place & 0x3F000) + 0x1000 & 0x3FFFF
                place = place & 0x3F000 | low & 0xFFF
                at = at + self.pitch(pitch, counter, gain) & 0xFFFFFF
                want = ["fds", str(wave[at >> 18]), "32", "1", "%02X" % (at >> 12 & 0xFF),
                        "%02X" % (place >> 5 & 0x7F), "%02X" % (counter & 0x7F)]
                self.assertEqual(out[7 * i:7 * i + 7], want, (pitch, bend, i))

    def test_envelopes(self):
        """A step each 8 (e + 1) (m + 1) cycles, up to 32 and down to 0."""
        for e, m in ((0, 1), (3, 0xE8), (63, 2)):
            period = 8 * (e + 1) * (m + 1)
            setup = "w 4023 02;w 408A %02X;w 4083 00;w 4080 9E;w 4084 82;" % m
            out = self.values(misc([]), [setup + "w 4080 %02X;w 4084 %02X" % (0x40 | e, e),
                                         "clk %d;r 4090;r 4092" % (period - 1), "clk 1;r 4090;r 4092"]
                              + ["clk %d;r 4090;r 4092" % period] * 3)
            self.assertEqual(out, ["5E", "42", "5F", "41", "60", "40", "60", "40", "60", "40"], (e, m))

    def test_envelopes_stop(self):
        """With a speed of 0, or bit 6 of $4083, which has them start their step again."""
        setup = "w 4023 02;w 4083 00;w 4080 9E;w 4080 00;"
        self.assertEqual(self.values(misc([]), [setup + "w 408A 00;clk 5000;r 4090"]), ["5E"])
        out = self.values(misc([]), [setup + "w 408A 09;clk 79;r 4090;w 4083 40;clk 5000;r 4090;w 4083 00",
                                     "clk 79;r 4090;clk 1;r 4090"])
        self.assertEqual(out, ["5E", "5E", "5E", "5D"])

    def test_envelopes_with_the_wave_held(self):
        """Four times as fast with bit 7 of $4083, which nobody has measured."""
        out = self.values(misc([]), ["w 4023 02;w 408A 09;w 4083 80;w 4080 9E;w 4080 00;clk 19;r 4090;clk 1;r 4090"])
        self.assertEqual(out, ["5E", "5D"])

    def test_places_start_again(self):
        """Bit 7 of $4087 clears the table's place inside its entry, bit 7 of $4083 the wave's, and so does $4023."""
        setup = "w 4023 02;w 4085 00;w 4086 FF;w 4087 03;w 4082 FF;w 4083 0F;w 4084 80;clk 48;r 4091;r 4093;"
        for stop, wave, table in (("w 4087 80", False, True), ("w 4083 80", True, False), ("w 4023 00;clk 1", True, False)):
            out = self.values(misc([]), [setup + stop + ";r 4091;r 4093"])
            self.assertNotIn("00", out[:2])
            self.assertEqual([out[2] == "00", out[3] == "00"], [wave, table], stop)

    def test_volume_waits_for_the_wave(self):
        setup = "w 4023 02;w 408A 00;w 4089 00;w 4083 80;w 4080 90;clk 1;snd;w 4082 00;w 4083 01"
        # 16 cycles add 256 times 64 to the wave's place, so its first sample lasts 256 cycles.
        out = self.values(misc([]), [setup, "clk 300;w 4080 A0;clk 100;snd;w 4080 80;clk 1;snd"])
        self.assertEqual([out[2], out[6], out[10]], ["16", "16", "0"])

    def test_memory(self):
        cmds = ["w 4023 02;w 4040 15;r 4040;w 4089 80;w 4040 15;w 407F FF;r 4040;r 407F;r 4041",
                "w 4089 00;r 4040;r 407F", "w 4080 BF;w 4084 A1;clk 1;r 4090;r 4092;snd"]
        self.assertEqual(self.values(misc([]), cmds),
                         ["40", "55", "7F", "40", "55", "55", "7F", "61", "fds", "21", "32", "0"])

    def test_off(self):
        cmds = ["w 4023 02;w 4089 00;w 4080 A0;w 4085 12;clk 1;r 4090;r 4097;w 4023 00;clk 1;r 4090;r 4097;snd"]
        self.assertEqual(self.values(misc([]), cmds), ["60", "12", "40", "00", "fds", "0", "0", "0"])


class TestHelpers(FdsCase):
    def test_crc(self):
        """CRC-16/KERMIT of "123456789" is 0x2189."""
        self.assertEqual(crc_bits(b"123456789"), 0x2189)


class TestImages(FdsCase):
    """`.fds` files, and a program that reads them with the console running."""

    FILES = [bytes(range(256)) * 3, b"", b"last"]

    def paths(self, sides, header=True, program=None):
        out = [os.path.join(self.dir.name, name) for name in ("game.fds", "bios.bin", "game.nes")]
        with open(out[0], "wb") as f:
            f.write(disk_file(sides, header))
        with open(out[1], "wb") as f:
            f.write(reader() if program is None else program)
        return out

    def test_layout(self):
        sides = [side_blocks(0, self.FILES), side_blocks(1)]
        for header in (True, False):
            disk, bios, rom = self.paths(sides, header)
            done = ratnes("disk", disk, "--fds-bios", bios, "--out", rom)
            self.assertEqual(done.returncode, 0, done.stderr)
            with open(rom, "rb") as f:
                got = f.read()
            self.assertEqual(got[16:16 + 8192], reader())
            medium = got[16 + 8192:]
            self.assertEqual((medium[0], medium[8], len(medium)), (2, 1, 16 + 2 * SIDE))
            for i, blocks in enumerate(sides):
                want = track(blocks).ljust(SIDE, b"\0")
                self.assertEqual(medium[16 + i * SIDE:16 + (i + 1) * SIDE], want)
        info = ratnes("info", rom).stdout.decode()
        self.assertIn("mapper: 20\n", info)
        self.assertIn("board: Famicom Disk System\n", info)

    def peek(self, sides, frames, addresses, *more):
        disk, bios, _ = self.paths(sides)
        done = ratnes("run", disk, "--fds-bios", bios, "--frames", frames,
                      "--peek", ",".join("%X" % a for a in addresses), *more)
        self.assertEqual(done.returncode, 0, done.stderr)
        return [int(line.split()[-1].split("=")[-1].lstrip("$"), 16) for line in done.stdout.decode().split("\n") if line]

    def test_program_reads(self):
        sides = [side_blocks(0), side_blocks(1)]
        there = [0x12, 0x10] + list(range(0x300, 0x33A))
        want = [1, 0] + list(block(sides[0][0])[1:])
        self.assertEqual(self.peek(sides, 40, there), want)
        there = [0x12, 0x10] + list(range(0x340, 0x37A))
        want = [2, 0] + list(block(sides[1][0])[1:])
        self.assertEqual(self.peek(sides, 100, there, "--disk", "42=0,46=2"), want)

    def test_state_goes_on(self):
        disk, bios, rom = self.paths([side_blocks(0, self.FILES)])
        self.assertEqual(ratnes("disk", disk, "--fds-bios", bios, "--out", rom).returncode, 0)
        done = subprocess.run([STATECHECK, "roundtrip", rom, "200", "3"], capture_output=True, timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def movie(self, name, frames, commands, header=("fds 1",)):
        """A movie without buttons, with a command bitmask in some of its frames."""
        path = os.path.join(self.dir.name, name)
        if name.endswith(".fm2"):
            lines = ["version 3", "port0 1", "port1 0", "port2 0"] + list(header)
            lines += ["|%d|........|||" % commands.get(i - 1, 0) for i in range(frames + 1)]
        else:
            lines = ["rnm 1", "region ntsc", "power-on.ram fill:00", "power-on.alignment 0"]
            lines += ["port0 gamepad", "port1 none", "port2 none"] + list(header)
            lines += ["f %s ........ -" % ("+%02X" % commands[i] if i in commands else ".") for i in range(frames)]
        with open(path, "w") as f:
            f.write("\n".join(lines) + "\n")
        return path

    def test_movies_change_disks(self):
        """Bit 2 takes the disk out or puts it in, and bit 3 goes on to the next side while it is out."""
        sides = [side_blocks(0), side_blocks(1), side_blocks(2)]
        # The number of disks read, and the side that the last ones say they are.
        there = (0x12, 0x315, 0x355)
        for commands, want in (({}, [1, 0, 0]),
                               ({45: 4, 50: 4}, [2, 0, 0]),
                               ({45: 4, 47: 8, 50: 4}, [2, 0, 1]),
                               ({45: 4, 47: 8, 48: 8, 50: 4}, [2, 0, 2]),
                               ({45: 4, 47: 8, 48: 8, 49: 8, 50: 4}, [2, 0, 0]),
                               ({44: 8, 45: 4, 50: 4}, [2, 0, 0])):
            for name in ("m.rnm", "m.fm2"):
                movie = self.movie(name, 100, commands, ("FDS 1",) if name == "m.fm2" else ("fds 1",))
                got = self.peek(sides, 100, there, "--movie", movie, "--force")
                self.assertEqual(got, want, (name, commands))

    def test_recording_keeps_the_changes(self):
        sides = [side_blocks(0), side_blocks(1)]
        movie, copy = self.movie("a.rnm", 100, {45: 4, 47: 8, 50: 4}), os.path.join(self.dir.name, "b.rnm")
        there = (0x12, 0x355)
        self.assertEqual(self.peek(sides, 100, there, "--movie", movie, "--force", "--record", copy), [2, 1])
        with open(copy) as f:
            text = f.read()
        self.assertIn("\nfds 1\n", text)
        # The recording names the image that it was made with, so it needs no --force.
        self.assertEqual(self.peek(sides, 100, there, "--movie", copy), [2, 1])

    def test_movies_say_what_they_need(self):
        plain, disks = self.movie("p.rnm", 3, {}, ()), self.movie("d.rnm", 3, {1: 4})
        without = self.movie("w.rnm", 3, {1: 4}, ())
        found = [ratnes("movie", "info", path).stdout.decode() for path in (plain, disks, without)]
        self.assertIn("replayable: yes\n", found[0])
        self.assertIn("replayable: with a disk\n", found[1])
        self.assertIn("replayable: no (line 9: extra command bits 0x04 (FDS disk insert))\n", found[2])

    def saved(self, sides, program, *more):
        """The disk image that `--save-disk` leaves."""
        disk, bios, _ = self.paths(sides, program=program)
        out = os.path.join(self.dir.name, "after.fds")
        done = ratnes("run", disk, "--fds-bios", bios, "--save-disk", out, *more)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(out, "rb") as f:
            return f.read()

    def test_saves_what_was_there(self):
        """Blocks of every kind, one of them as long as they get, and more sides than one."""
        full = [bytes(range(256)) * 100, b"\x80" * 1000, bytes(3)]
        for sides in ([side_blocks(0, self.FILES), side_blocks(1), side_blocks(2, full)], [side_blocks(0)]):
            self.assertEqual(self.saved(sides, reader(), "--frames", 2), disk_file(sides))

    def test_saves_what_was_written(self):
        """A block over an old one, at a bit that isn't the first of a byte, with the files behind it left alone."""
        sides = [side_blocks(0, self.FILES), side_blocks(1)]
        new = bytes(reversed(sides[0][0]))[:-1]
        new = b"\x01" + new
        want = disk_file([[new] + sides[0][1:], sides[1]])
        self.assertNotEqual(want, disk_file(sides))
        self.assertEqual(self.saved(sides, writer(new), "--frames", 60), want)
        # A power cycle leaves the disk as it is. The program isn't ready to write again 3 frames later.
        cut = self.movie("p.rnm", 43, {})
        with open(cut) as f:
            lines = f.read().split("\n")
        lines[-4] = "f p ........ -"
        with open(cut, "w") as f:
            f.write("\n".join(lines))
        self.assertEqual(self.saved(sides, writer(new), "--movie", cut, "--force"), want)

    def test_older_blocks_end_a_side(self):
        """After a block in the wrong place comes what a program meant to be gone, if it wrote to the side."""
        sides = [side_blocks(0, self.FILES)]
        got = self.saved(sides, writer(b"\x02\x00"), "--frames", 60)
        self.assertEqual(got, disk_file([[]]))
        got = self.saved(sides, writer(b"\x01" + bytes(55)), "--frames", 60)
        self.assertEqual(got, disk_file([[b"\x01" + bytes(55)] + sides[0][1:]]))

    def test_other_commands_take_disks(self):
        sides = [side_blocks(0), side_blocks(1)]
        disk, bios, _ = self.paths(sides)
        self.assertEqual(ratnes("info", disk).stdout, b"format: disk\nsides: 2\n")
        for command in ("pipe", "serve"):
            self.assertNotEqual(ratnes(command, disk).returncode, 0)
            done = subprocess.run([RATNES, command, disk, "--fds-bios", bios], input=b"", capture_output=True, timeout=60)
            self.assertEqual(done.returncode, 0, (command, done.stderr))
        cartridge = os.path.join(self.dir.name, "cartridge.nes")
        with open(cartridge, "wb") as f:
            f.write(ines(bytes(16384), bytes(8192)))
        done = ratnes("run", cartridge, "--frames", 1, "--save-disk", disk)
        self.assertIn(b"--save-disk", done.stderr)
        self.assertNotEqual(done.returncode, 0)

    def loudness(self, writes, hertz):
        """The strength of one frequency, once Nintendo's 2 kHz filter has settled."""
        path = self.paths([side_blocks(0)], program=player(writes))
        self.assertEqual(ratnes("disk", path[0], "--fds-bios", path[1], "--out", path[2]).returncode, 0)
        got, error = audio_checks.render_wav(path[2], frames=24)
        self.assertIsNone(error)
        rate, samples = got
        part = samples[rate // 10:rate // 10 + rate // 4]
        turn = 2 * math.pi * hertz / rate
        window = [1 - math.cos(2 * math.pi * i / len(part)) for i in range(len(part))]
        return math.hypot(sum(s * w * math.cos(turn * i) for i, (s, w) in enumerate(zip(part, window))),
                          sum(s * w * math.sin(turn * i) for i, (s, w) in enumerate(zip(part, window))))

    def test_loudness(self):
        """2.4 times a pulse channel, behind a filter that has a frequency f lose 1 / sqrt(1 + (f / 2000)^2):
        https://www.nesdev.org/wiki/FDS_audio#Mixing"""
        console = self.loudness([(0x4015, 1), (0x4000, 0xBF), (0x4001, 0), (0x4002, 0xFD), (0x4003, 0)], CPU / 16 / 254)
        for pitch in (250, 1000, 4000):
            for master, part in ((0, 30), (3, 12)):
                hertz = CPU * pitch / 65536 / 64
                wave = [(0x4089, 0x80)] + [(0x4040 + i, 63 if i < 32 else 0) for i in range(64)]
                wave += [(0x4080, 0xA0), (0x4084, 0x80), (0x4087, 0x80), (0x4085, 0), (0x4089, master)]
                wave += [(0x4082, pitch & 0xFF), (0x4083, pitch >> 8)]
                want = 2.4 * part / 30 / math.hypot(1, hertz / 2000)
                self.assertAlmostEqual(self.loudness(wave, hertz) / console / want, 1, delta=0.03)

    def test_refusals(self):
        disk, bios, rom = self.paths([side_blocks(0)])
        self.assertIn(b"--fds-bios", ratnes("run", disk, "--frames", 1).stderr)
        self.assertIn(b"--disk", ratnes("run", disk, "--fds-bios", bios, "--frames", 1, "--disk", "5=1,4=2").stderr)
        short = self.paths([side_blocks(0)], program=bytes(100))[1]
        self.assertNotEqual(ratnes("disk", disk, "--fds-bios", short, "--out", rom).returncode, 0)
