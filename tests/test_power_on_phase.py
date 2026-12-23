"""Synthetic tests for the power-on clock phase parameters.

Two parts of the CPU/PPU/APU phase are chosen at random by a console at
power-on and are parameters of ratnes (docs/nondeterminism.md):

- `get_first` (`--power-on-get-first`, RNM `power-on.get-first`): whether the
  CPU's first cycle is a GET or a PUT cycle. "At power-on, whether the first CPU
  cycle is get or put is random." https://www.nesdev.org/wiki/DMA
- `dot_offset` (`--power-on-dot-offset`, RNM `power-on.dot-offset`): which of
  the three dots of an NTSC CPU cycle the PPU's dots fall on. "for a given
  power-up PPU events can occur on one of three relative alignments with the
  CPU clock they fall within."
  https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_Clock_Alignment

Each test shows the parameter changing something a program can observe, and
that leaving it out is the same as giving the default.
"""
import hashlib
import os
import re
import tempfile
import unittest

from harness import ines, ratnes
from test_host import make_rnm
from exact_delay import _build_rom, _emit_exact_delay, _parse_peeks

TRACE_RE = re.compile(r"^([0-9A-F]{4})\s.*\bCYC:(\d+)")

# CPU cycles at which an NTSC `$2002` read lands on dot (241, 1), the dot that
# sets the vblank flag, at alignment 0 with a dot offset of `k`. A read there
# returns 0 and suppresses the flag for that frame
# (https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing). With rendering
# off every frame is 341 * 262 = 89,342 dots, the flag is set at linear dot
# 241 * 341 + 1 = 82,182 of each frame, and a read on CPU cycle C at alignment
# 0 comes before the first dot of its cycle: the flag's buffer freezes as M2
# rises (tests/test_pin_clock.py pins that relation). It sees 3 * C - 3 dots and
# the six that pass between the release of /RST and the CPU's reset sequence
# (https://www.nesdev.org/wiki/PPU_power_up_state). So
# 3 * C - 3 + 6 + k = 82,182 + 89,342 * frame:
SUPPRESS_CYCLE = {0: 27393, 2: 57173, 1: 86954}


def _race_rom(cycle):
    """Reads `$2002` on CPU cycle `cycle` into $10, then again 300 cycles later
    (still in the same vblank) into $11."""
    code = bytearray()
    _emit_exact_delay(code, cycle - 7 - 4)
    code.extend((
        0xAD, 0x02, 0x20,  # LDA $2002 (read on `cycle`)
        0x85, 0x10,        # STA $10
    ))
    _emit_exact_delay(code, 300)
    code.extend((
        0xAD, 0x02, 0x20,  # LDA $2002
        0x85, 0x11,        # STA $11
    ))
    spin = 0xC000 + len(code)
    code.extend((0x4C, spin & 0xFF, (spin >> 8) & 0xFF))
    return _build_rom(code)


def _nmi_rom(cycle):
    """Writes $80 to $2000 in the cycle `cycle` after the first instruction's first, then
    waits. The interrupt handler counts in $10 and turns interrupts off."""
    code = bytearray()
    _emit_exact_delay(code, cycle - 2 - 3)
    code += bytes((0xA9, 0x80, 0x8D, 0x00, 0x20))  # LDA #$80; STA $2000
    spin = 0xC000 + len(code)
    code += bytes((0x4C, spin & 0xFF, spin >> 8))
    # INC $10; LDA #0; STA $2000; RTI
    return _build_rom(code, bytes((0xE6, 0x10, 0xA9, 0x00, 0x8D, 0x00, 0x20, 0x40)))


def _dma_rom():
    """Starts an OAM DMA with `STA $4014`; the DMA holds the following NOP."""
    prg = bytearray(b"\xEA" * 16384)
    code = bytes((
        0xA9, 0x02,        # $8000 LDA #$02
        0x8D, 0x14, 0x40,  # $8002 STA $4014
        0xEA,              # $8005 NOP
        0x4C, 0x06, 0x80,  # $8006 JMP $8006
    ))
    prg[:len(code)] = code
    prg[0x3FFC] = 0x00
    prg[0x3FFD] = 0x80
    return ines(prg)


class PowerOnPhaseTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def path(self, name, data):
        p = os.path.join(self.dir.name, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def race(self, rom_path, cycle, *flags):
        done = ratnes("run", rom_path, "--region", "ntsc", "--cycles", cycle + 400,
                      "--peek", "0010,0011", *flags)
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        peeks = _parse_peeks(done.stdout)
        return (peeks["0010"] & 0x80, peeks["0011"] & 0x80)

    def dma_cycles(self, *flags):
        rom = self.path("dma.nes", _dma_rom())
        done = ratnes("run", rom, "--trace", "--cycles", 1200, *flags)
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        at = {}
        for line in done.stdout.decode("utf-8", errors="replace").splitlines():
            m = TRACE_RE.match(line)
            if m:
                at.setdefault(int(m.group(1), 16), int(m.group(2)))
        # The DMA holds the NOP's opcode fetch, and the trace stamps an
        # instruction on the cycle its fetch is first attempted (as in
        # tests/test_pin_dma.py): the NOP's 2 cycles aside, the time until the
        # JMP is the DMA.
        return at[0x8006] - at[0x8005] - 2

    def test_dot_offset_moves_the_vblank_race(self):
        # https://www.nesdev.org/wiki/PPU_frame_timing#CPU-PPU_Clock_Alignment
        # https://www.nesdev.org/wiki/PPU_frame_timing#VBL_Flag_Timing
        # Expected ($10 bit 7, $11 bit 7) for a read `d` dots after the
        # flag-setting dot: d < 0 reads 0 and the flag is set afterwards; d = 0
        # reads 0 and suppresses the flag; d > 0 reads 1 and clears it.
        def expect(d):
            if d < 0:
                return (0, 0x80)
            if d == 0:
                return (0, 0)
            return (0x80, 0)

        for k, cycle in SUPPRESS_CYCLE.items():
            rom = self.path(f"race{k}.nes", _race_rom(cycle))
            default = self.race(rom, cycle)
            self.assertEqual(default, self.race(rom, cycle, "--power-on-dot-offset", "0"))
            for offset in (0, 1, 2):
                got = self.race(rom, cycle, "--power-on-dot-offset", str(offset))
                self.assertEqual(got, expect(offset - k), f"read cycle {cycle}, dot offset {offset}")
            # NTSC has three dots per CPU cycle: offset 3 is offset 0.
            self.assertEqual(self.race(rom, cycle, "--power-on-dot-offset", "3"), default)

    def test_dot_offset_from_movie_header(self):
        # The RNM key `power-on.dot-offset` sets the same phase as the option,
        # and the option overrides the movie, as --power-on-palette does.
        cycle = SUPPRESS_CYCLE[2]
        rom_bytes = _race_rom(cycle)
        rom = self.path("race.nes", rom_bytes)
        frames = ["f . ........ -"] * 3
        header = [
            "rnm 1",
            f"rom-sha256 {hashlib.sha256(rom_bytes).hexdigest()}",
            "region ntsc",
            "power-on.ram fill:00",
            "power-on.alignment 0",
            "power-on.dot-offset 2",
            "port0 gamepad",
            "port1 none",
            "port2 none",
        ]
        mov = self.path("dot2.rnm", ("\n".join(header + frames) + "\n").encode())
        self.assertEqual(self.race(rom, cycle, "--movie", mov), (0, 0))
        self.assertEqual(self.race(rom, cycle, "--movie", mov, "--power-on-dot-offset", "0"), (0, 0x80))

        info = ratnes("movie", "info", mov)
        self.assertEqual(info.returncode, 0, info.stderr)
        text = info.stdout.decode()
        self.assertIn("power-on.dot-offset: 2\n", text)
        self.assertIn("power-on.get-first: 0\n", text)

    def test_phase_keys_round_trip_and_default_is_omitted(self):
        rom = self.path("dma.nes", _dma_rom())
        rec = os.path.join(self.dir.name, "rec.rnm")
        done = ratnes("run", rom, "--frames", 2, "--record", rec,
                      "--power-on-get-first", "1", "--power-on-dot-offset", "2")
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(rec, "rb") as f:
            text = f.read().decode()
        self.assertIn("power-on.get-first 1\n", text)
        self.assertIn("power-on.dot-offset 2\n", text)
        info = ratnes("movie", "info", rec).stdout.decode()
        self.assertIn("power-on.get-first: 1\n", info)
        self.assertIn("power-on.dot-offset: 2\n", info)

        plain = os.path.join(self.dir.name, "plain.rnm")
        done = ratnes("run", rom, "--frames", 2, "--record", plain)
        self.assertEqual(done.returncode, 0, done.stderr)
        with open(plain, "rb") as f:
            text = f.read().decode()
        self.assertNotIn("get-first", text)
        self.assertNotIn("dot-offset", text)

    def test_bad_phase_values_are_refused(self):
        rom = self.path("dma.nes", _dma_rom())
        for flag, value in (("--power-on-get-first", "2"), ("--power-on-get-first", "get"),
                            ("--power-on-dot-offset", "256"), ("--power-on-dot-offset", "x")):
            done = ratnes("run", rom, "--frames", 1, flag, value)
            self.assertNotEqual(done.returncode, 0, f"{flag} {value}")

    def test_register_writes_are_lost_until_the_documented_cycle(self):
        # "Writes to the following registers are ignored if earlier than ~29658 CPU clocks
        # after reset", and on a PAL console "until ~33132 CPU clocks after power and reset,
        # 9 clocks less than 311 scanlines": https://www.nesdev.org/wiki/PPU_power_up_state.
        # Counted from the first instruction, a write of $80 to $2000 is lost a cycle before
        # the page's figure and lets the next vertical blank interrupt two cycles after it,
        # in every clock phase. Without `nes::clock::RELEASE_LEAD` it would take two more.
        # PAL has a fourth dot offset, nine dots ahead: 311 lines less those and the seven
        # reset cycles are 33,131.1 cycles, so there the lost write is two cycles before.
        for region, figure, before, alignments, offsets in (("ntsc", 29658, 1, 4, 3), ("pal", 33132, 2, 5, 4)):
            for after, want in ((figure - before, 0), (figure + 2, 1)):
                image = _nmi_rom(after)
                rom = self.path(f"{region}{after}.nes", image)
                for alignment in range(alignments):
                    movie = self.path(f"{region}{alignment}.rnm", make_rnm(
                        image, ["f . ........ -"] * 4, alignment=alignment, region=region))
                    for offset in range(offsets):
                        done = ratnes("run", rom, "--movie", movie, "--region", region,
                                      "--cycles", after + 34000, "--peek", "0010",
                                      "--power-on-dot-offset", offset)
                        self.assertEqual(done.returncode, 0, done.stderr)
                        self.assertEqual(_parse_peeks(done.stdout)["0010"], want,
                                         f"{region}, write in cycle {after}, phase {alignment}, {offset}")

    def test_get_first_changes_the_oam_dma_length(self):
        # https://www.nesdev.org/wiki/DMA#OAM_DMA
        # OAM DMA takes 513 or 514 cycles depending on whether the CPU is halted
        # on a GET or a PUT cycle, so swapping GET and PUT at power-on changes
        # the length of a DMA started at the same CPU cycle.
        default = self.dma_cycles()
        self.assertEqual(default, self.dma_cycles("--power-on-get-first", "0"))
        flipped = self.dma_cycles("--power-on-get-first", "1")
        self.assertEqual(sorted((default, flipped)), [513, 514])
