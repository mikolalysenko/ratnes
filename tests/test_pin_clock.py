"""At which master clock of a CPU cycle each side sees the other, in all four positions of the
clocks of an NTSC console.

A CPU cycle is 12 master clocks and a dot 4, so within a CPU cycle the PPU's dots begin at master
clocks 4, 8 and 12, or 3, 7 and 11, or 2, 6 and 10, or 1, 5 and 9, by the position in which the two
dividers woke (https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_Clock_Alignment). The chips
are a wire and some gates apart, so an access does not split the dots at one instant: each kind of
event has its own last master clock at which the access still sees it.

Every test here runs a short program in the four positions, with its access moved by a CPU cycle at
a time, so that the event falls on each master clock from 11 before the access's cycle to 24 after
its start, and compares what the program saw with one cutoff. Each cutoff so is pinned to one
master clock: a change of it by one, in either direction, changes the row of one position.

The cutoffs are the ones with which programs whose authors ran them on consoles print what they
print there, in each of the four positions:

- blargg's `ppu_vbl_nmi` and `vbl_nmi_timing`, whose author measured the flag, the interrupt and
  the sprite flags on a console by position (https://forums.nesdev.org/viewtopic.php?p=58523#p58523),
- AccuracyCoin (https://github.com/100thCoin/AccuracyCoin),
- blargg's `nmi_sync` (https://www.nesdev.org/wiki/Consistent_frame_synchronization),
- `split_scroll_test_v2`, for writes to $2006 (tests/test_suites.py).

`tests/test_clock_positions.py` runs those programs.
"""
import concurrent.futures
import os
import subprocess
import tempfile
import unittest

from harness import RATNES, ines
from screen_pictures import decode_png
from test_clock_edges import POSITIONS, movie

DOTS = 341 * 262
# The PPU is 6 dots into the picture as the CPU's first cycle begins, and `dot-offset` more
# (`clock::RELEASE_LEAD`, https://www.nesdev.org/wiki/PPU_power_up_state).
LEAD = 6
RESET = 7
RESULTS = 0x10


def tick(position, frame, line, dot, skipped=0):
    """The master clock, counted from the start of the CPU's first cycle, at which a dot begins."""
    alignment, dot_offset, _ = position
    count = frame * DOTS + line * 341 + dot + 1 - LEAD - dot_offset - skipped
    return 4 * count + alignment


def wait(cycles):
    """Code that takes exactly `cycles` CPU cycles, in no more than 90 bytes; X and Y end at 0."""
    assert cycles >= 20, cycles
    code = bytearray()
    outer = (cycles - 20) // 1286
    if outer:
        # LDY #n; L: LDX #0; M: DEX; BNE M; DEY; BNE L
        code += bytes([0xA0, outer, 0xA2, 0x00, 0xCA, 0xD0, 0xFD, 0x88, 0xD0, 0xF8])
        cycles -= 1 + outer * 1286
    inner = min(255, (cycles - 6) // 5)
    code += bytes([0xA2, inner, 0xCA, 0xD0, 0xFD])      # LDX #n; DEX; BNE
    cycles -= 1 + inner * 5
    if cycles % 2:
        code += b"\x24\x00"                             # BIT $00
        cycles -= 3
    return bytes(code) + b"\xEA" * (cycles // 2)


def image(code, nmi, sprites):
    """The program at $C000, the interrupt's at $F000, and OAM's content at $E000: `sprites`
    sprites with their first pixel at line 21, column 100. Every tile is opaque everywhere."""
    assert len(code) < 0x100, len(code)                 # no branch crosses a page
    prg = bytearray(b"\xEA" * 16384)
    prg[: len(code)] = code
    prg[0x3000 : 0x3000 + len(nmi)] = nmi
    prg[0x2000:0x2100] = bytes([20, 0, 0, 100]) * sprites + b"\xF0" * (256 - 4 * sprites)
    prg[0x3FFA:] = bytes([0x00, 0xF0, 0x00, 0xC0, 0x00, 0xF0])
    return ines(bytes(prg), b"\xFF" * 8192)


# LDA #0; STA $2003; TAX; L: LDA $E000,X; STA $2004; INX; BNE L
FILL_OAM = bytes.fromhex("A900 8D0320 AA BD00E0 8D0420 E8 D0F7")
FILL_OAM_CYCLES = 8 + 256 * 13 - 1


class Run:
    """A program that fills OAM and then runs `access` so that the access under test falls in a
    chosen cycle: it is made in the cycle `lead` after the first of `access`."""

    def __init__(self, access, lead, nmi=b"\x40", sprites=0):
        self.access, self.lead, self.nmi, self.sprites = access, lead, nmi, sprites

    def files(self, folder, position, cycle, frames):
        """The image and a movie of the position, with the access in the CPU's `cycle`th cycle
        counted from 0."""
        code = FILL_OAM + wait(cycle - self.lead - RESET - FILL_OAM_CYCLES) + self.access
        here = 0xC000 + len(code)
        code += bytes([0x4C, here & 0xFF, here >> 8])
        name = os.path.join(folder, "-".join(map(str, (*position, cycle))))
        with open(name + ".nes", "wb") as f:
            f.write(image(code, self.nmi, self.sprites))
        with open(name + ".rnm", "w") as f:
            f.write(movie(position, frames))
        return name + ".nes", name + ".rnm"

    def console(self, folder, position, cycle, then):
        """What `ratnes pipe` answers to the command `then`, 150 cycles after the access."""
        rom, mov = self.files(folder, position, cycle, 14)
        r = subprocess.run(
            [RATNES, "pipe", rom, "--movie", mov],
            input=f"step_cycles {cycle + 150} 00 00\n{then}\nquit\n", capture_output=True, text=True)
        lines = [line for line in r.stdout.split("\n") if line.startswith("ok " + then.split()[0])]
        if not lines:
            raise AssertionError(r.stdout[-300:] + r.stderr[-300:])
        return lines[0].split()[2:]

    def sees(self, folder, position, cycle):
        """RAM from RESULTS on."""
        return bytes.fromhex(self.console(folder, position, cycle, "peek 0000 64")[-1])[RESULTS:]


class Lead(Run):
    """Sees by how many dots the PPU is ahead of a console that skips none."""

    def sees(self, folder, position, cycle):
        line, dot = map(int, self.console(folder, position, cycle, "ppu")[:2])
        ran = (12 * (cycle + 150) - position[0]) // 4
        return (line * 341 + dot - ran - LEAD - position[1]) % DOTS


class Grey(Run):
    """Sees whether the pixel at line 100, column 100 has lost its colour in the frame of the access."""

    def sees(self, folder, position, cycle):
        frame = (12 * cycle // 4 + LEAD) // DOTS
        rom, mov = self.files(folder, position, cycle, frame + 1)
        png = rom + ".png"
        r = subprocess.run(
            [RATNES, "run", rom, "--movie", mov, "--force", "--frames", str(frame + 1), "--png", png],
            capture_output=True, text=True)
        if r.returncode:
            raise AssertionError(r.stderr[-300:])
        with open(png, "rb") as f:
            red, green, blue = decode_png(f.read())[2][100][100][:3]
        return red == green == blue


def sweep(program, event, frames):
    """What `program` sees when the event's dot begins `at` master clocks after the start of the
    access's cycle, for each `at` that three cycles in the four positions reach."""
    jobs = []
    for position in POSITIONS:
        for frame in frames:
            clock = event(position, frame)
            for shift in (-1, 0, 1):
                cycle = (clock - 1) // 12 + shift
                jobs.append((clock - 12 * cycle, position, cycle))
    seen = {}
    with tempfile.TemporaryDirectory() as folder, concurrent.futures.ThreadPoolExecutor(4) as pool:
        results = pool.map(lambda job: program.sees(folder, *job[1:]), jobs)
        for (at, position, _), result in zip(jobs, results):
            seen.setdefault(at, []).append((position, result))
    return seen


# LDA $2002; STA $10; LDA $2002; STA $11
READ_TWICE = bytes.fromhex("AD0220 8510 AD0220 8511")
NMI_ON = bytes.fromhex("A980 8D0020")               # LDA #$80; STA $2000
COUNT = bytes.fromhex("A200 E8E8E8E8E8E8")          # LDX #0; INX six times
STORE_X = bytes.fromhex("8610 40")                  # STX $10; RTI
TELL = bytes.fromhex("E610 40")                     # INC $10; RTI
RENDER = bytes.fromhex("A91E 8D0120")               # LDA #$1E; STA $2001
RENDER_OFF = bytes.fromhex("A900 8D0120")
# $3F00 = $21, light blue; $2006 = 0 so that the PPU shows it
BLUE = bytes.fromhex("2C0220 A93F 8D0620 A900 8D0620 A921 8D0720 A900 8D0620 8D0620")
BLUE_CYCLES = 4 + 6 * 4 + 4


def vblank_starts(position, frame):
    return tick(position, frame, 241, 1)


def vblank_ends(position, frame):
    return tick(position, frame, 261, 1)


def in_picture(line, dot):
    """A dot of a frame before which rendering was switched on in the vertical blank: if that was
    in an odd frame, that frame was a dot short."""
    return lambda position, frame: tick(position, frame, line, dot, (frame - 1) % 2)


class CutoffTests(unittest.TestCase):
    def pin(self, seen, cutoffs):
        """`cutoffs`: pairs of the last master clock and what is seen up to it, the last with None."""
        self.assertEqual(sorted(seen), list(range(-11, 25)))
        for at, runs in sorted(seen.items()):
            want = next(value for last, value in cutoffs if last is None or at <= last)
            for position, got in runs:
                with self.subTest(dot_at=at, position=position):
                    self.assertEqual(got, want)

    def flags(self, bit, lead, sprites, event, frames, cutoffs):
        """The flag at `bit` of $2002 in two reads, the first at the event."""
        access = RENDER + wait(lead) + READ_TWICE if lead else READ_TWICE
        seen = sweep(Run(access, 6 + lead + 3 if lead else 3, sprites=sprites), event, frames)
        both = {at: [(p, (ram[0] >> bit & 1, ram[1] >> bit & 1)) for p, ram in runs]
                for at, runs in seen.items()}
        self.pin(both, cutoffs)

    def test_a_read_sees_the_vertical_blank_begin(self):
        # The read is there first up to 2. From 3 to 7 it "will return 0 and never set the flag or
        # generate NMI for that frame": https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing
        self.flags(7, 0, 0, vblank_starts, (1, 2, 3), [(2, (1, 0)), (7, (0, 0)), (None, (0, 1))])

    def test_a_read_sees_the_vertical_blank_end(self):
        self.flags(7, 0, 0, vblank_ends, (1, 2, 3), [(2, (0, 0)), (None, (1, 0))])

    def test_a_read_sees_the_hit_of_sprite_0(self):
        # The hit at column x comes in the middle of dot x + 2, half a dot later than the flags
        # that a dot's start changes. https://www.nesdev.org/wiki/PPU_OAM#Sprite_0_hits
        self.flags(6, 4000, 1, in_picture(21, 102), (2, 4, 6), [(5, (1, 1)), (None, (0, 1))])

    def test_a_read_sees_the_sprite_overflow(self):
        # Eight sprites take dots 65 to 128; the ninth is found on dot 131.
        # https://www.nesdev.org/wiki/PPU_sprite_evaluation
        self.flags(5, 4000, 9, in_picture(20, 131), (2, 4, 6), [(7, (1, 1)), (None, (0, 1))])

    def test_a_read_sees_the_sprite_flags_end(self):
        for bit in (5, 6):
            with self.subTest(bit=bit):
                self.flags(bit, 31000, 9, in_picture(261, 1), (2, 4, 6),
                           [(7, (0, 0)), (None, (1, 0))])

    def test_the_cpu_sees_the_interrupt_begin(self):
        # The first INX is fetched in the access's cycle. An NMI seen by the end of it is taken after
        # that instruction. https://www.nesdev.org/wiki/CPU_interrupts
        program = Run(NMI_ON + wait(40) + COUNT, 48, nmi=STORE_X)
        seen = sweep(program, vblank_starts, (1, 2, 3))
        self.pin({at: [(p, ram[0]) for p, ram in runs] for at, runs in seen.items()},
                 [(7, 1), (None, 2)])

    def test_the_cpu_sees_the_interrupt_end(self):
        # The access is the write of $80 to $2000, which raises the interrupt while the flag stands.
        # AccuracyCoin's "NMI at VBlank end" fails in one position with 7.
        seen = sweep(Run(NMI_ON, 5, nmi=TELL), vblank_ends, (1, 2, 3))
        self.pin({at: [(p, ram[0]) for p, ram in runs] for at, runs in seen.items()},
                 [(6, 0), (None, 1)])

    def test_a_write_acts_when_m2_falls(self):
        # $2001 counts, on or off, for the length of an odd frame if M2 falls before dot 340 of
        # the pre-render line. https://www.nesdev.org/wiki/PPU_frame_timing#Even/Odd_Frames
        on, off = Lead(RENDER, 5), Lead(RENDER + wait(3000) + RENDER_OFF, 3011)
        for program, before, after in ((on, 0, 1), (off, 1, 0)):
            with self.subTest(switch=after):
                seen = sweep(program, lambda p, f: tick(p, f, 261, 340), (1, 3, 5))
                self.pin(seen, [(10, before), (None, after)])

    def test_a_write_to_2006_copies_the_address_a_little_later(self):
        # Dot 256 moves `v` down a line, from $2xxx to $3xxx here, and the write puts $3000 there. If
        # the copy comes first, the dot makes it $4000, and $2007 then reads a pattern and not the
        # nametable. The first dot that begins after 11 makes the copy, so dot 256 is the next one or
        # a later one from 16 on. $2001 has 10 above: COPY_DELAY in crates/nes/src/clock.rt says why.
        # https://forums.nesdev.org/viewtopic.php?p=231283#p231283
        access = RENDER + wait(31000) + bytes.fromhex("A930 8D0620 A200 8E0620 8E0120")
        read = wait(20) + bytes.fromhex("AD0720 AD0720 8510")
        seen = sweep(Run(access + read, 6 + 31000 + 11), in_picture(98, 256), (2, 4, 6))
        self.pin({at: [(p, ram[0]) for p, ram in runs] for at, runs in seen.items()},
                 [(15, 0x00), (None, 0xFF)])

    def test_a_byte_reaches_the_registers_that_follow_the_bus(self):
        # Greyscale follows the bus, and counts at the end of dot x + 3 for the pixel of column x.
        # `nmi_sync/demo_ntsc.nes` shows its line's edge where its author's console has it, in all
        # four positions, with 5 only. The register opens as M2 rises, before the CPU's byte is on
        # the bus: in one position a dot ends in between, with the operand's high byte still there.
        # Bit 0 of that is clear for STA $2001 and set for its mirror $2101.
        # https://www.nesdev.org/wiki/PPU_registers#Bit_0_race_condition
        for high, last in ((0x20, 6), (0x21, 5)):
            with self.subTest(high=high):
                grey = bytes([0xA9, 0x01, 0x8D, 0x01, high])
                program = Grey(BLUE + wait(1000) + grey, BLUE_CYCLES + 1005)
                seen = sweep(program, lambda p, f: tick(p, f, 100, 104), (1, 2, 3))
                self.pin(seen, [(last, False), (None, True)])

    def test_a_loop_that_waits_for_the_vertical_blank_can_miss_one(self):
        # LDA $2002; BPL: Super Mario Bros. starts with two of them. A read from 3 to 7 clocks before
        # the flag's dot finds nothing and keeps the flag from being set, so the loop goes on for a
        # whole frame more. One that comes earlier still finds the flag seven cycles later.
        # https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing
        loop = bytes.fromhex("AD0220 10FB E610")            # L: LDA $2002; BPL L; INC $10
        seen = sweep(Run(loop, 10), vblank_starts, (1, 2, 3))
        self.pin({at: [(p, ram[0]) for p, ram in runs] for at, runs in seen.items()},
                 [(2, 1), (7, 0), (None, 1)])


if __name__ == "__main__":
    unittest.main()
