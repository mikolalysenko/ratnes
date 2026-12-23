"""tools/compare/console_replay.py: records of a replay file reach the game that they were made for."""
import os
import random
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "tools", "compare"))

import console_replay  # noqa: E402
from harness import RATNES, ines  # noqa: E402

COUNT = 60


def game():
    """Reads both ports in the NMI of two frames out of three and keeps the bytes at $0300 and $0400."""
    reset = bytes.fromhex(
        "78 D8 A2 FF 9A E8 86 10 86 11"             # SEI; CLD; LDX #$FF; TXS; INX; STX $10; STX $11
        "2C 02 20 2C 02 20 10 FB 2C 02 20 10 FB"    # two vertical blanks
        "A9 80 8D 00 20")                           # NMI on
    here = 0x8000 + len(reset)
    reset += bytes([0x4C, here & 0xFF, here >> 8])
    nmi = bytes.fromhex(
        "E6 11 A5 11 C9 03 D0 05 A9 00 85 11 40"    # INC $11; every third time: STA $11 = 0; RTI
        "A6 10 A9 01 8D 16 40 A9 00 8D 16 40 A0 08" # LDX $10; strobe; LDY #8
        "AD 16 40 4A 3E 00 03 AD 17 40 4A 3E 00 04" # LDA $4016; LSR; ROL $0300,X; and port 2
        "88 D0 EF E6 10 40")                        # DEY; BNE; INC $10; RTI
    prg = bytearray(b"\xEA" * 16384)
    prg[: len(reset)] = reset
    prg[0x100 : 0x100 + len(nmi)] = nmi
    prg[0x3FFA:] = bytes([0x00, 0x81, 0x00, 0x80, 0x00, 0x81])
    return ines(bytes(prg))


class ConsoleReplayTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(prefix="ratnes_r08_test_")
        self.addCleanup(folder.cleanup)
        self.rom = os.path.join(folder.name, "game.nes")
        with open(self.rom, "wb") as f:
            f.write(game())
        r = random.Random(8)
        self.data = bytes(r.randrange(256) for _ in range(2 * COUNT))

    def test_bits(self):
        # A file has A in bit 7 and Right in bit 0, `pipe` the other way round.
        self.assertEqual(console_replay.records(b"\x80\x01\x10\x00", 0), [(0x01, 0x80), (0x08, 0)])
        self.assertEqual(console_replay.records(b"\x80\x01\x10\x00", 1), [(0x08, 0)])
        self.assertEqual(console_replay.records(b"\x80\x01", -2), [(0, 0), (0, 0), (0x01, 0x80)])

    def test_each_frame_that_reads_uses_up_a_record(self):
        pads = console_replay.records(self.data)
        for kind in ("frame", "polls"):
            with self.subTest(kind=kind):
                pipe = console_replay.PipeDriver(RATNES, self.rom)
                self.addCleanup(pipe.close)
                player = console_replay.Player(pipe)
                use = getattr(player, kind)
                done = 0
                while done < COUNT:
                    done += use(pads[done])
                player.frame((0, 0))
                self.assertEqual(self.read(pipe, COUNT), self.data)

    def test_a_vsync_file_uses_up_a_record_in_every_frame(self):
        pads = console_replay.records(self.data)
        pipe = console_replay.PipeDriver(RATNES, self.rom)
        self.addCleanup(pipe.close)
        player = console_replay.Player(pipe)
        met = []
        for pad, record in zip(pads, zip(self.data[::2], self.data[1::2])):
            lag = player.lag
            self.assertTrue(player.vsync(pad))
            if player.lag == lag:
                met.append(bytes(record))
        # The records of the frames that don't read are gone.
        self.assertIn(len(met), range(COUNT // 2, COUNT * 2 // 3 + 1))
        self.assertEqual(self.read(pipe, len(met)), b"".join(met))

    def read(self, pipe, count):
        """What the game kept, in the order of the file. It shifts the bits in from the right, A first."""
        ports = [bytes.fromhex(pipe.cmd(f"peek {at:04x} {count}").split()[-1]) for at in (0x0300, 0x0400)]
        return b"".join(bytes(pair) for pair in zip(*ports))

    def test_frames_without_a_read_are_counted(self):
        result = console_replay.play(RATNES, self.rom, console_replay.records(self.data), after=30)
        self.assertEqual((result["records"], result["played"]), (COUNT, COUNT))
        # Two frames of three read, and some go by before the first.
        self.assertIn(result["frames"] - 30, range(COUNT * 3 // 2, COUNT * 3 // 2 + 6))

    def test_the_phase_of_the_clocks_reaches_the_console(self):
        dots = []
        for dot_offset in (0, 1, 2):
            start = os.path.join(os.path.dirname(self.rom), "start.rnm")
            with open(start, "w", encoding="ascii") as f:
                f.write(console_replay.start_state("fill:00", 0, 1, dot_offset))
            pipe = console_replay.PipeDriver(RATNES, self.rom, start)
            self.addCleanup(pipe.close)
            pipe.cmd("step_cycles 10 00 00")
            dots.append(int(pipe.cmd("ppu").split()[3]))
        self.assertEqual([dot - dots[0] for dot in dots], [0, 1, 2])
        self.assertIn("power-on.get-first 1\n", console_replay.start_state("fill:00", 0, 1, 0))
        # Every phase plays all records.
        for get_first in (0, 1):
            result = console_replay.play(RATNES, self.rom, console_replay.records(self.data),
                                         get_first=get_first, dot_offset=2)
            self.assertEqual(result["played"], COUNT)


if __name__ == "__main__":
    unittest.main()
