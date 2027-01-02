"""What a program sees of the PPU's registers, against the 2C02 itself, in all four positions of
the clocks.

The CPU and the PPU divide one crystal by 12 and by 4, and a console wakes with either divider at
any count, so an access of the CPU can end in any of four quarters of a dot
(https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_Clock_Alignment). What a register does within
a dot of the access depends on the quarter.

`expected/clock_edges.txt` holds programs of the kind that such effects show in, and what each
leaves in RAM on a switch-level simulation of the two chips, made from the netlists of Visual 2A03
and Visual 2C02 (https://www.nesdev.org/wiki/Visual_2C02), with a memory on the PPU's bus that
answers in 140 ns, and with the console's delay between the chips, which the netlists do not have:
the PPU sees the CPU's lines 140 ns late, about as long as a signal takes there and back on a
console (docs/pinning.md, "The CPU's cycle among the dots"). Writes to $2006 end 23 ns later still in
the runs of `w6`, `67` and `all`, as a console requires ("$2006 misses a dot that $2001 still makes",
there). The netlists are not in this repository.
A program switches rendering on, accesses
the registers of its group twenty times or so with random values at random distances, switches
rendering off and reads back what is left. Random programs of a group were run on both machines, and
the file has the first six of each on which the two agree in all four positions; those on which they
don't are counted, with the reasons known, in docs/semantics-ppu.md.

A line of the file: the group (letters r and w for reads and writes, then the register; `rr` has two
reads in neighbouring cycles and INC $2007, `3v` writes $2003 in the vertical blank, `3s` twice while
rendering, `1o` writes $2001 and reads all of OAM, and `le` around dot 0 of the line after the picture or
of the pre-render line), the program's number, the CPU cycles it takes, its code, and the bytes that it
writes from $0300 on, for each position. `7rr`, `7rww` and `7rrww` aren't random: each has one instruction that
accesses $2007 two, three or four times in neighbouring cycles while rendering (LDA $20FF,X, INC $2007 and
INC $20FF,X, with X at 8). Its 24 programs begin it at 24 cycles in a row, so at every dot of a tile, and
read back through $2007 where it left `v`. `v304` writes $2000 at three cycles in a row at the end of the
pre-render line's copy of the vertical bits of `t` into `v`, with the nametable that `t` has already. In the
second program and the first position alone, the last copy, in dot 304, falls between M2's rise and the
CPU's byte: the PPU copies the nametable of the byte that was on the bus, $20, and draws the frame from
nametable 0. It is the race that https://www.nesdev.org/wiki/PPU_registers#Bit_0_race_condition describes for
dot 257, with bit 1. *Double Dragon* runs into it. `42` reads $2004 and then $2002, twelve times, while
sprites are evaluated, and its eight programs begin a cycle apart. The low five bits of $2002 come from the
latch behind the PPU's data pins, which follows OAM until the PPU sees M2 fall: in three of the positions
they are often not those of the byte that $2004 returned. `off` accesses $2007 in neighbouring cycles with
rendering off: INC $2007 and INC $20FF,X in the palettes, whose second write goes to both colours and never to
the memory beneath, and STA $20FF,X in a nametable.

`ConsoleTests` runs blargg's programs whose output depends on the position, for which the programs
themselves list what consoles print.
"""
import bisect
import concurrent.futures
import os
import random
import re
import subprocess
import tempfile
import unittest
import zlib

from harness import RATNES, need
from host_screen import EXPECTED_CRCS, clean_screen_lines
from screen_pictures import BACKDROP_GRAY, STAR_LEAK, decode_png

HERE = os.path.dirname(os.path.abspath(__file__))
ROWS = os.path.join(HERE, "expected", "clock_edges.txt")

# The four positions as `alignment`, `dot offset` and `get first` of a movie's power-on state, and
# the CPU cycle, counted from power-on, in which `boot` hands over in each.
POSITIONS = [(0, 0, 0), (3, 0, 0), (2, 2, 1), (1, 1, 1)]
STARTS = [206_642, 206_642, 176_857, 176_857]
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


def ram_after(folder, name, program, cycles, position, *options):
    """The console's RAM when `program` has run `cycles` cycles."""
    rom, mov = (os.path.join(folder, name + end) for end in (".nes", ".rnm"))
    write(rom, image(program))
    write(mov, movie(POSITIONS[position], 12).encode())
    # The 2C02G of the netlist is one of the chips on which a write to $2003 can copy rows of OAM.
    # https://www.nesdev.org/wiki/PPU_registers#OAMADDR_precautions
    command = [RATNES, "pipe", rom, "--movie", mov, "--oam-addr-copies", "on", *options]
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
            "r7 w7 r4 w6 w5 w0 w1 r2 67 17 14 rr all 1o 3v 3s w3 134 le 7rr 7rww 7rrww v304 42 off".split()))


# The bytes at these addresses after INC $2007, and after INC $2007,X, on an RP2A03G with an RP2C02G: the
# readme of NES-INC2007Alignment, https://github.com/100thCoin/NES-INC2007Alignment. It numbers the positions by
# what its program finds, so ours, 0 to 3, are its phases 1, 2, 3 and 0. Every byte was $00 before, $55 was in
# the read buffer and $2110 the address.
PLACES = [0x2101, 0x2110, 0x2111, 0x2112, 0x2113, 0x2114, 0x2156]
ON_A_CONSOLE = {
    "INC": (bytes.fromhex("EE 07 20"), ["00 00 11 56 00 00 56"] * 3 + ["00 00 11 00 00 00 56"]),
    "INC,X": (bytes.fromhex("A2 08 FE FF 20"), [
        "00 00 00 12 56 00 56", "00 00 11 12 11 00 00", "01 00 00 12 01 00 00", "00 00 11 00 00 00 56"]),
}


def at(address):
    return bytes([0xA9, address >> 8, 0x8D, 6, 0x20, 0xA9, address & 0xFF, 0x8D, 6, 0x20])


class WritesInNeighbouringCyclesTests(unittest.TestCase):
    def test_rendering_off_on_a_console(self):
        clear = at(0x2100) + bytes.fromhex("A9 00 A2 60 8D 07 20 CA D0 FA")
        ready = at(0x2200) + bytes.fromhex("A9 55 8D 07 20") + at(0x2200) + bytes.fromhex("AD 07 20") + at(0x2110)
        back = b"".join(at(place) + bytes([0xAD, 7, 0x20, 0xAD, 7, 0x20, 0x8D, n, RESULTS >> 8])
                        for n, place in enumerate(PLACES))
        with tempfile.TemporaryDirectory(prefix="ratnes_inc_") as folder:
            for name, (instruction, consoles) in ON_A_CONSOLE.items():
                for position, want in enumerate(consoles):
                    with self.subTest(instruction=name, position=position):
                        ram = ram_after(folder, "inc", clear + ready + instruction + back, 1600, position)
                        self.assertEqual(ram[RESULTS : RESULTS + len(PLACES)].hex(" "), want)


# Where `bank_switcher` writes to its board, and the bank that comes in.
SWAPS = [(0x806D, 1), (0x8077, 0)]


def bank_switcher():
    """A CNROM image that never stops swapping two banks of CHR, one with all bits set and one with none."""
    code = bytes.fromhex(
        "78 D8 A2 FF 9A A9 00 8D 00 20 8D 01 20"        # SEI; CLD; LDX #$FF; TXS; $2000 and $2001 off
        "2C 02 20 2C 02 20 10 FB 2C 02 20 10 FB"        # two vertical blanks
        "A9 40 8D 17 40"                                # no frame interrupts
        "A9 20 8D 06 20 A9 00 8D 06 20 A2 08 A0 00 8D 07 20 88 D0 FA CA D0 F7"  # clear $2000-$27FF
        "A9 3F 8D 06 20 A9 00 8D 06 20"
        "A9 0F 8D 07 20 A9 16 8D 07 20 A9 2A 8D 07 20 A9 30 8D 07 20"           # four colours
        "2C 02 20 10 FB A9 00 8D 05 20 8D 05 20 8D 00 20 A9 0A 8D 01 20 A2 01 A0 00"
        "8E 00 90 EA EA EA EA EA EA EA 8C 00 90 EA EA EA EA EA"                 # STX $9000; STY $9000
    )
    loop = SWAPS[0][0]
    assert code[loop - 0x8000 :][:3] == b"\x8E\x00\x90"
    code += bytes([0x4C, loop & 0xFF, loop >> 8])
    prg = bytearray(b"\xFF" * 32768)
    prg[: len(code)] = code
    prg[0x7FFA:] = bytes([0x00, 0x80] * 3)
    head = bytes([0x4E, 0x45, 0x53, 0x1A, 2, 2, 0x31, 0]) + bytes(8)
    return head + bytes(prg) + b"\xFF" * 8192 + bytes(8192)


class BoardTests(unittest.TestCase):
    def test_a_board_takes_a_write_when_m2_falls(self):
        """A tile's two pattern bytes come from the bank that is in as the PPU ends reading each.

        "For both reads and writes, data is only guaranteed or required to be valid at the falling
        edge of this signal" (https://www.nesdev.org/wiki/Cartridge_connector), M2. The new bank's
        byte then needs a memory's time to come out, so the PPU gets it in the first dot that has
        about 140 ns left. The console makes the write as the CPU samples its lines, at master
        clock 7: of the three dots of the cycle, one begins before that in position 0 and two in
        the others. UNPINNED: on a console the last of them may be up to two clocks later, by the
        speed of the board's parts, which would give the old byte to one dot more in position 0 or 3.
        The PPU reads the low byte of a tile's pattern up to dot 6 of eight and the high byte up to
        dot 8 (https://www.nesdev.org/wiki/PPU_rendering). So every write, whose dot the trace
        tells, says what the picture must be.
        """
        frames = 9
        with tempfile.TemporaryDirectory(prefix="ratnes_board_") as folder:
            rom, mov, png = (os.path.join(folder, n) for n in ("t.nes", "t.rnm", "t.png"))
            write(rom, bank_switcher())
            for position, start in enumerate(POSITIONS):
                write(mov, movie(start, frames).encode())
                run = [RATNES, "run", rom, "--movie", mov, "--force", "--trace", "--png", png]
                r = subprocess.run(run, capture_output=True, text=True)
                self.assertEqual(r.returncode, 0, r.stderr[-300:])
                swaps = swaps_of_the_last_picture(r.stdout, 1 if position == 0 else 2)
                self.assertGreater(len(swaps), 1000)
                with open(png, "rb") as f:
                    _, _, rows = decode_png(f.read())
                seen = {}
                for y in range(1, 240):
                    for column in range(32):
                        # The first two tiles of a line are read at the end of the line before.
                        line, dot = (y - 1, 320 + 8 * column) if column < 2 else (y, 8 * (column - 2))
                        low, high = (bank_at(swaps, line * 341 + dot + d) for d in (6, 8))
                        pixels = set(rows[y][8 * column : 8 * column + 8])
                        self.assertEqual(len(pixels), 1, (position, y, column))
                        seen.setdefault((low, high), set()).update(pixels)
                # Each of the four pairs has one colour of its own: no byte came from the wrong bank.
                self.assertEqual({pair: len(c) for pair, c in seen.items()},
                                 {(0, 0): 1, (0, 1): 1, (1, 0): 1, (1, 1): 1}, position)
                self.assertEqual(len(set.union(*seen.values())), 4)


def swaps_of_the_last_picture(trace, after):
    """Each write to the board: the first dot that ends with the new bank, `after` dots behind the first
    of the write's cycle, and the bank."""
    found = []
    for m in re.finditer(r"^([0-9A-F]{4})  A:.* PPU: *(\d+), *(\d+) CYC", trace, re.M):
        bank = dict(SWAPS).get(int(m[1], 16))
        if bank is not None:
            # The write is the instruction's fourth cycle, nine dots on.
            at = int(m[2]) * 341 + int(m[3]) + 9 + after
            if found and at < found[-1][0]:
                found = []
            found.append((at, bank))
    return found


def bank_at(swaps, dot):
    """The bank that a read ending with `dot` gets."""
    i = bisect.bisect_right(swaps, (dot, 2))
    return swaps[i - 1][1] if i else 1 - swaps[0][1]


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
        # "22 44 55 66 77", "02 44 55 66 77", "32 44 55 66 77" and "22 33 44 55 66".
        self.assert_crcs("double_2007_read", ["85CFD627", "440EF923", "E52F41A5", "F018C287"])

    def test_reads_that_a_dmc_dma_repeats(self):
        # A halted CPU reads $2007 again in each cycle.
        # https://www.nesdev.org/wiki/DMA#Register_conflicts
        self.assert_crcs("dma_2007_read", ["5E3DF9C4", "5E3DF9C4", "5E3DF9C4", "159A7A8F"])

    def test_a_background_switched_off_late(self):
        """scanline.nes switches the background off just before a block of stars. Which of the block's
        first pixels still show, in one frame of four, was read from the simulated chips running the
        image itself: 28 of them in two positions and 10 of those in the other two.

        https://github.com/christopherpow/nes-test-roms/tree/master/scanline
        """
        path = need(self, "nes-test-roms", "scanline", "scanline.nes")
        fewer = {5: [201], 11: [200, 201], 17: [201], 19: [200]}
        for position, leak in enumerate([STAR_LEAK, fewer, STAR_LEAK, fewer]):
            want = {(y + 24 * k, x) for k in (2, 3) for y, xs in leak.items() for x in xs}
            with self.subTest(position=position), tempfile.TemporaryDirectory(prefix="ratnes_edges_") as folder:
                mov = os.path.join(folder, "m.rnm")
                write(mov, movie(POSITIONS[position], 20).encode())
                subprocess.run([RATNES, "run", path, "--movie", mov, "--force", "--png",
                                os.path.join(folder, "%d.png"), "--png-every", "1"], check=True)
                seen = []
                for frame in (16, 17, 18, 19):
                    with open(os.path.join(folder, f"{frame}.png"), "rb") as f:
                        _, h, rows = decode_png(f.read())
                    seen.append({(y, x) for y in range(48, h) for x in range(192, 256)
                                 if rows[y][x] != BACKDROP_GRAY})
                self.assertEqual(sorted(map(len, seen)), [0, 0, 0, len(want)])
                self.assertIn(want, seen)

    def test_writes_beside_a_dmc_dma_and_reads_before_a_write(self):
        for rom in ("dma_2007_write", "read_write_2007"):
            for position in range(4):
                with self.subTest(rom=rom, position=position):
                    lines = self.screen(rom, position)
                    self.assertIn("Passed", lines)


if __name__ == "__main__":
    unittest.main()
