"""What a program sees of the PPU's registers, against the 2C02 itself, in all four positions of
the clocks.

The CPU and the PPU divide one crystal by 12 and by 4, and a console wakes with either divider at
any count, so an access of the CPU can end in any of four quarters of a dot
(https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_Clock_Alignment). What a register does within
a dot of the access depends on the quarter.

`expected/clock_edges.txt` holds programs of the kind that such effects show in, and what each
leaves in RAM on a switch-level simulation of the two chips, made from the netlists of Visual 2A03
and Visual 2C02 (https://www.nesdev.org/wiki/Visual_2C02), with a memory on the PPU's bus that
answers in 140 ns. The netlists are not in this repository. A program switches rendering on, accesses
the registers of its group twenty times or so with random values at random distances, switches
rendering off and reads back what is left. Random programs of a group were run on both machines, and
the file has the first six of each on which the two agree in all four positions; those on which they
don't are counted, with the reasons known, in docs/semantics-ppu.md.

A line of the file: the group (letters r and w for reads and writes, then the register; `rr` has two
reads in neighbouring cycles and INC $2007, `3v` writes $2003 in the vertical blank), the program's
number, the CPU cycles it takes, its code, and the bytes that it writes from $0300 on, for each
position.

`ConsoleTests` runs blargg's programs whose output depends on the position, for which the programs
themselves list what consoles print.
"""
import concurrent.futures
import os
import random
import subprocess
import tempfile
import unittest
import zlib

from harness import RATNES, need
from host_screen import EXPECTED_CRCS, clean_screen_lines

HERE = os.path.dirname(os.path.abspath(__file__))
ROWS = os.path.join(HERE, "expected", "clock_edges.txt")

# The four positions as `alignment`, `dot offset` and `get first` of a movie's power-on state, and
# the CPU cycle, counted from power-on, in which `boot` hands over in each.
POSITIONS = [(0, 0, 0), (3, 0, 0), (2, 2, 1), (1, 1, 1)]
STARTS = [176_856, 206_642, 176_857, 176_857]
PROGRAM = 0xC000
RESULTS = 0x0300


def memories():
    """Random pattern tables, nametables, palettes and OAM: the ones that the simulation had."""
    r = random.Random(1)
    chr_rom = bytes(r.randrange(256) if r.random() < 0.7 else 0 for _ in range(8192))
    nametables = bytes(r.randrange(256) for _ in range(2048))
    palettes = bytes(r.randrange(64) for _ in range(32))
    oam = bytearray()
    lines = [0, 1, 2, 3, 5, 8, 9, 12, 16, 20, 30, 60, 100, 200, 239, 240, 255]
    for i in range(64):
        y = r.choice(lines) if i else 1
        oam += bytes([y, r.randrange(256), r.randrange(256) & 0xE3, r.randrange(256) if i else 40])
    return chr_rom, nametables, palettes, bytes(oam)


def boot():
    """Fills the PPU's memories, renders a frame, and jumps to the program early in the next
    vertical blank with rendering off, `v` and `w` at 0 and OAM filled by DMA."""
    code = bytes.fromhex(
        "78 D8 A2 FF 9A EA EA"                          # SEI; CLD; LDX #$FF; TXS
        "A9 00 8D 00 20 8D 01 20"                       # $2000 and $2001 off
        "2C 02 20 2C 02 20 10 FB 2C 02 20 10 FB"        # two vertical blanks
        "A9 40 8D 17 40"                                # no frame interrupts
        "A9 20 8D 06 20 A9 00 8D 06 20 85 00 A9 E0 85 01 A2 08 A0 00"
        "B1 00 8D 07 20 C8 D0 F8 E6 01 CA D0 F3"        # $E000-$E7FF to $2000-$27FF
        "A9 3F 8D 06 20 A9 00 8D 06 20 A2 00"
        "BD 00 E8 8D 07 20 E8 E0 20 D0 F5"              # $E800-$E81F to the palettes
        "A2 00 BD 00 E9 9D 00 02 E8 D0 F7"              # $E900-$E9FF to $0200
        "2C 02 20 2C 02 20 10 FB A9 00 8D 03 20 A9 02 8D 14 40 A9 1E 8D 01 20"
        "2C 02 20 2C 02 20 10 FB A9 00 8D 01 20"        # one frame with rendering on
        "2C 02 20 2C 02 20 10 FB"
        "A9 00 8D 03 20 A9 02 8D 14 40"                 # OAM DMA
        "A9 00 8D 06 20 8D 06 20 8D 05 20 8D 05 20 85 00 85 01 A2 00 A0 00"
    )
    return code + bytes([0x4C, PROGRAM & 0xFF, PROGRAM >> 8])


def image(program):
    chr_rom, nametables, palettes, oam = memories()
    prg = bytearray(b"\xEA" * 32768)
    start = boot()
    prg[: len(start)] = start
    prg[0x1000] = prg[0x2000] = 0x40                    # RTI for NMI and IRQ
    prg[0x4000 : 0x4000 + len(program)] = program
    prg[0x6000:0x6800] = nametables
    prg[0x6800:0x6820] = palettes
    prg[0x6900:0x6A00] = oam
    prg[0x7FFA:] = bytes([0x00, 0x90, 0x00, 0x80, 0x00, 0xA0])
    return bytes([0x4E, 0x45, 0x53, 0x1A, 2, 1, 1, 0]) + bytes(8) + bytes(prg) + chr_rom


def movie(position, frames):
    alignment, dot_offset, get_first = position
    return (
        "rnm 1\nregion ntsc\npower-on.ram fill:00\n"
        f"power-on.alignment {alignment}\nport0 none\nport1 none\nport2 none\n"
        f"power-on.get-first {get_first}\npower-on.dot-offset {dot_offset}\n"
    ) + "f . - -\n" * frames


def write(path, content):
    with open(path, "wb") as f:
        f.write(content)


def ram_after(folder, name, program, cycles, position):
    """The console's RAM when `program` has run `cycles` cycles."""
    rom, mov = (os.path.join(folder, name + end) for end in (".nes", ".rnm"))
    write(rom, image(program))
    write(mov, movie(POSITIONS[position], 12).encode())
    # The 2C02G of the netlist is one of the chips on which a write to $2003 can copy rows of OAM.
    # https://www.nesdev.org/wiki/PPU_registers#OAMADDR_precautions
    command = [RATNES, "pipe", rom, "--movie", mov, "--oam-addr-copies", "on"]
    script = f"step_cycles {STARTS[position] + cycles} 00 00\npeek 0000 2048\nquit\n"
    r = subprocess.run(command, input=script, capture_output=True, text=True)
    lines = [line for line in r.stdout.split("\n") if line.startswith("ok peek")]
    if not lines:
        raise AssertionError(r.stdout[-300:] + r.stderr[-300:])
    return bytes.fromhex(lines[0].split()[-1])


class ChipTests(unittest.TestCase):
    def test_memories_are_the_ones_of_the_simulation(self):
        # `random` keeps its sequences from version to version for the calls above. If one ever
        # changed them, every row would fail, and this test says why.
        self.assertEqual(zlib.crc32(b"".join(memories())), 0x1B98D2B0)

    def test_programs_leave_what_they_leave_on_the_chip(self):
        with open(ROWS) as f:
            rows = [line.split() for line in f if not line.startswith("#")]
        jobs = []
        with tempfile.TemporaryDirectory(prefix="ratnes_edges_") as folder:
            with concurrent.futures.ThreadPoolExecutor(os.cpu_count()) as pool:
                for group, number, cycles, code, *chip in rows:
                    for position, want in enumerate(chip):
                        name = f"{group}_{number}_{position}"
                        run = pool.submit(ram_after, folder, name, bytes.fromhex(code),
                                          int(cycles), position)
                        jobs.append((group, number, position, bytes.fromhex(want), run))
            for group, number, position, want, run in jobs:
                with self.subTest(group=group, program=number, position=position):
                    got = run.result()[RESULTS : RESULTS + len(want)]
                    self.assertEqual(got.hex(), want.hex())
        self.assertEqual({group for group, *_ in rows}, set(
            "r7 w7 r4 w6 w5 w0 w1 r2 67 17 14 rr 3v 3s all".split()))


class ConsoleTests(unittest.TestCase):
    """blargg's programs whose source lists more than one right output, "depending on the CPU-PPU
    synchronization": each position gives one of them, and which one is as in the simulation.

    https://github.com/christopherpow/nes-test-roms/tree/master/dmc_dma_during_read4
    """

    def screen(self, rom, position):
        path = need(self, "nes-test-roms", "dmc_dma_during_read4", rom + ".nes")
        with tempfile.TemporaryDirectory(prefix="ratnes_edges_") as folder:
            mov = os.path.join(folder, "m.rnm")
            write(mov, movie(POSITIONS[position], 600).encode())
            r = subprocess.run([RATNES, "run", path, "--movie", mov, "--force", "--screen"],
                               capture_output=True, text=True, check=True)
        return clean_screen_lines(r.stdout)

    def assert_crcs(self, rom, crcs):
        self.assertLessEqual(set(crcs), EXPECTED_CRCS[f"dmc_dma_during_read4/{rom}.nes"])
        for position, crc in enumerate(crcs):
            with self.subTest(rom=rom, position=position):
                lines = self.screen(rom, position)
                self.assertEqual(lines[-1], crc, lines)

    def test_two_reads_in_neighbouring_cycles(self):
        # LDA $20FF,X: the CPU reads $2007 twice in a row. The second line printed is
        # "32 44 55 66 77", "22 33 44 55 66", "22 44 55 66 77" and "02 44 55 66 77".
        self.assert_crcs("double_2007_read", ["E52F41A5", "F018C287", "85CFD627", "440EF923"])

    def test_reads_that_a_dmc_dma_repeats(self):
        # A halted CPU reads $2007 again in each cycle.
        # https://www.nesdev.org/wiki/DMA#Register_conflicts
        self.assert_crcs("dma_2007_read", ["5E3DF9C4", "159A7A8F", "5E3DF9C4", "5E3DF9C4"])

    def test_writes_beside_a_dmc_dma_and_reads_before_a_write(self):
        for rom in ("dma_2007_write", "read_write_2007"):
            for position in range(4):
                with self.subTest(rom=rom, position=position):
                    lines = self.screen(rom, position)
                    self.assertIn("Passed", lines)


if __name__ == "__main__":
    unittest.main()
