"""Tests for the Famicom Disk System (`crates/cart/src/board/fds.rt`, `fds_drive.rt` and
`fds_sound.rt`), mapper 20.

What is expected comes from https://www.nesdev.org/wiki/Family_Computer_Disk_System,
https://www.nesdev.org/wiki/FDS_disk_format, https://www.nesdev.org/wiki/FDS_audio and the threads
that `fds.rt` names. The program in the place of Nintendo's is the tests' own.
"""
import os
import random
import subprocess
from fractions import Fraction

from cart_helpers import BoardCase
from fds_helpers import SIDE, block, crc_bits, disk_file, image, misc, reader, side_blocks, track
from harness import STATECHECK, ratnes

PROGRAM = bytes((i * 7 + (i >> 8)) & 0xFF for i in range(8192))
# A bit takes 224 periods of the clock that the CPU divides by 12.
BIT = Fraction(224, 12)
READ, WRITE = 0x65, 0x61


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

    def test_refusals(self):
        disk, bios, rom = self.paths([side_blocks(0)])
        self.assertIn(b"--fds-bios", ratnes("run", disk, "--frames", 1).stderr)
        self.assertIn(b"--disk", ratnes("run", disk, "--fds-bios", bios, "--frames", 1, "--disk", "5=1,4=2").stderr)
        short = self.paths([side_blocks(0)], program=bytes(100))[1]
        self.assertNotEqual(ratnes("disk", disk, "--fds-bios", short, "--out", rom).returncode, 0)
