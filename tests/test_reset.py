"""Tests for the console's reset: what it reaches depends on the console (`--reset-wiring`).

On a front-loading NES it restarts the PPU at the top of the picture and the cartridge's lockout
chip; on a Famicom or a top-loading NES it reaches only the CPU.
https://www.nesdev.org/wiki/PPU_power_up_state, https://www.nesdev.org/wiki/INES_Mapper_037.
They pin those pages, not a console.
"""
import os
import subprocess
import tempfile
import unittest

from cart_helpers import nes2, run_cartcheck
from harness import RATNES, ines, ratnes

DOTS_FROM_THE_TOP = 241 * 341 + 1  # to the start of vertical blank


def nmi_count_rom():
    """Turns NMI on at once, with no wait for the PPU to warm up, and counts NMIs in $00."""
    prg = bytearray(b"\xEA" * 16384)
    code = b"\x78\xD8\xA2\xFF\x9A\xA9\x80\x8D\x00\x20"  # SEI; CLD; LDX #$FF; TXS; $2000 = $80
    code += b"\x4C\x0A\xC0"
    prg[:len(code)] = code
    prg[0x100:0x103] = b"\xE6\x00\x40"  # INC $00; RTI
    prg[0x3FFA:0x4000] = bytes([0x00, 0xC1, 0x00, 0xC0, 0x00, 0xC0])
    return ines(prg)


def nmi_log_rom(again):
    """NMIs count in $20 plus the number of the start. The first start turns them on; so does the
    second if `again`, and otherwise it leaves $2000 alone."""
    prg = bytearray(b"\xEA" * 16384)
    code = b"\x78\xE6\x10\xA6\x10"  # SEI; INC $10; LDX $10
    if not again:
        code += b"\xE0\x02\xB0\x0F"  # CPX #2; BCS the end
    code += b"\x2C\x02\x20\x10\xFB" * 2 + b"\xA9\x80\x8D\x00\x20"  # two vblanks; $2000 = $80
    end = 0xC000 + len(code)
    prg[:len(code) + 3] = code + bytes([0x4C, end & 0xFF, end >> 8])
    prg[0x100:0x105] = b"\xF6\x20\x40\xEA\xEA"  # INC $20,X; RTI
    prg[0x3FFA:0x4000] = bytes([0x00, 0xC1, 0x00, 0xC0, 0x00, 0xC0])
    return ines(prg)


def flag_log_rom():
    """Every start writes bit 7 of its first read of $2002 to $20 plus the number of the start."""
    prg = bytearray(b"\xEA" * 16384)
    code = b"\x78\xE6\x10\xA6\x10\xAD\x02\x20\x29\x80\x95\x20\x4C\x0C\xC0"
    prg[:len(code)] = code
    prg[0x3FFA:0x4000] = bytes([0x0C, 0xC0, 0x00, 0xC0, 0x0C, 0xC0])
    return ines(prg)


def fme7_counter_rom():
    """Mapper 69 with its counter of CPU cycles running, and the interrupt off."""
    code = b"\x78"
    for command, value in ((0x0E, 0xFF), (0x0F, 0xFF), (0x0D, 0x80)):
        code += bytes([0xA9, command, 0x8D, 0x00, 0x80, 0xA9, value, 0x8D, 0x00, 0xA0])
    end = 0xE000 + len(code)
    page = bytearray(b"\xEA" * 8192)
    page[:len(code) + 3] = code + bytes([0x4C, end & 0xFF, end >> 8])
    page[0x1FFA:0x2000] = b"\x00\xE0" * 3
    return nes2(bytes(page) * 16, bytes(8 * 1024), mapper=69)


def sections(path):
    """The parts of a save state by name; docs/savestate-format.md."""
    with open(path, "rb") as saved:
        state = saved.read()
    found, at = {}, 6
    while at < len(state):
        size = int.from_bytes(state[at + 4:at + 8], "little")
        found[state[at:at + 4].rstrip(b"\0").decode()] = state[at + 8:at + 8 + size]
        at += 8 + size
    return found


def outer_bank_rom():
    """Mapper 37. Every start writes the 8 KiB page seen at $E000 to $20 plus the number of the
    start, then asks for the last game."""
    code = bytes([
        0x78, 0xE6, 0x10, 0xA6, 0x10,  # SEI; INC $10; LDX $10
        0xAD, 0x00, 0xFF, 0x95, 0x20,  # $20,X = page
        0xA9, 0x80, 0x8D, 0x01, 0xA0,  # the MMC3's RAM on
        0xA9, 0x07, 0x8D, 0x00, 0x60,  # the outer bank
        0x4C, 0x14, 0xE0,
    ])
    prg = bytearray()
    for page in range(32):
        data = bytearray(b"\xEA" * 8192)
        data[:len(code)] = code
        data[0x1F00] = page
        data[0x1FFA:0x2000] = b"\x14\xE0\x00\xE0\x14\xE0"
        prg += data
    return nes2(bytes(prg), bytes(256 * 1024), mapper=37)


class ResetTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def rom(self, image, name="reset.nes"):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as out:
            out.write(image)
        return path

    def pipe(self, path, commands, *options):
        """The replies to `commands`; `step` and `step_movie` send video, so use `run`."""
        done = subprocess.run([RATNES, "pipe", path, *options], input="\n".join(commands + ["quit"]).encode() + b"\n",
                              capture_output=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def reset_reply(self, path, frames, *options, peek="0000"):
        """After `frames` frames and a reset: the frame it took, the CPU cycles of that frame, and
        the bytes at `peek` ten frames on."""
        out = self.pipe(path, [f"step_n {frames} 00 00", "reset", "step_n 10 00 00", f"peek {peek}"], *options)
        words = [line.split() for line in out.split(b"\n")]
        stepped = [w for w in words if w[:2] == [b"ok", b"stepped"]]
        reset = [w for w in words if w[:2] == [b"ok", b"reset"]]
        self.assertEqual((len(stepped), len(reset)), (2, 1), words[0])
        before, after = int(stepped[0][4]), int(reset[0][3])
        peeked = [w[-1] for w in words if w[:1] == [b"ok"]][-2]
        return int(reset[0][2]) - int(stepped[0][3]), after - before, peeked.decode()

    def test_picture_restarts_on_a_front_loader(self):
        path = self.rom(nmi_count_rom())
        for options, dots in (((), DOTS_FROM_THE_TOP),
                              (("--reset-wiring", "front-loader"), DOTS_FROM_THE_TOP),
                              (("--reset-wiring", "ignored"), 262 * 341)):
            frames, cycles, _ = self.reset_reply(path, 5, *options)
            self.assertEqual(frames, 1)
            # The line falls in the first cycle of the frame.
            self.assertAlmostEqual(cycles, dots / 3, delta=2, msg=options)

    def place_after_reset(self, path, *options, before=()):
        """The PPU's line and dot after the CPU cycle in which the reset fell."""
        out = self.pipe(path, [*before, "step_n 5 00 00", "step_cycles 100 00 00", "step_cycles 1 00 00 reset", "ppu"],
                        *options)
        place = [line.split() for line in out.split(b"\n") if line.startswith(b"ok ppu ")][-1]
        return int(place[2]), int(place[3])

    def test_dot_of_the_restart(self):
        # /RST restarts the PPU's clock divider and the CPU's runs on, so the PPU can come out of a
        # reset at each of the dots that begin in a CPU cycle, whichever it was before.
        # https://www.nesdev.org/wiki/PPU_pinout
        path = self.rom(nmi_count_rom())
        for region, dots in (("ntsc", 3), ("pal", 4), ("dendy", 3)):
            line, first = self.place_after_reset(path, "--region", region)
            self.assertEqual(line, 0)
            for offset in range(dots + 2):
                want = (0, first + offset % dots)
                for options in (("--reset-dot-offset", str(offset)), ("--power-on-dot-offset", str(offset)),
                                ("--power-on-dot-offset", "1", "--reset-dot-offset", str(offset))):
                    with self.subTest(region=region, options=options):
                        self.assertEqual(self.place_after_reset(path, "--region", region, *options), want)
        moved = {self.place_after_reset(path, "--reset-wiring", "ignored", "--reset-dot-offset", n) for n in "012"}
        self.assertEqual(len(moved), 1)  # a reset that doesn't reach the PPU moves nothing

    def test_state_keeps_the_dot_of_the_restart(self):
        path = self.rom(nmi_count_rom())
        state = os.path.join(self.dir.name, "dot.state")
        self.pipe(path, [f"save {state}"], "--reset-dot-offset", "2")
        self.assertEqual(self.place_after_reset(path, before=[f"load {state}"]),
                         self.place_after_reset(path, "--reset-dot-offset", "2"))
        self.assertNotEqual(self.place_after_reset(path, before=[f"load {state}"]), self.place_after_reset(path))

    def test_warm_up_starts_again_on_a_front_loader(self):
        # The PPU ignores the first write to $2000 after power-on, and after a reset if that
        # reaches it. One that has been running takes it.
        path = self.rom(nmi_count_rom())
        self.assertEqual(self.reset_reply(path, 5)[2], "00")
        self.assertEqual(self.reset_reply(path, 5, "--reset-wiring", "ignored")[2], "0B")

    def nmis_around(self, wiring, offsets):
        """For a reset about `offset` cycles after the fourth frame's NMI is due: the NMIs that ran
        before it, and those in the 60 cycles after it."""
        path = self.rom(nmi_log_rom(False))
        got = {}
        for offset in offsets:
            out = self.pipe(path, ["step_n 3 00 00", f"step_cycles {29780 + offset} 00 00",
                                   "step_cycles 1 00 00 reset", "peek 0021 1", "step_cycles 60 00 00", "peek 0021 2"],
                            "--reset-wiring", wiring)
            peeks = [line.split()[-1].decode() for line in out.split(b"\n") if line.startswith(b"ok peek")]
            before = int(peeks[0], 16)
            got[offset] = (before, int(peeks[1][:2], 16) - before + int(peeks[1][2:], 16))
        return got

    def test_reset_uses_up_the_nmi(self):
        # Not in the wiki; measured on the 2A03's netlist (docs/compare-sweep.md, R3). An edge up to
        # the fourth of the reset sequence's seven cycles never runs; a later one does.
        for wiring in ("front-loader", "ignored"):
            got = self.nmis_around(wiring, range(-14, 30))
            late = [offset for offset, (_, after) in got.items() if after]
            # The frame before has had its NMI; the last offsets come after this one's.
            self.assertEqual((got[-14][0], got[29][0]), (1, 2), got)
            if wiring == "front-loader":
                # The PPU's reset turns NMI off, so there is no later edge.
                self.assertEqual(late, [], got)
            else:
                # The edges after the fourth cycle, and nothing between them and the ones before.
                self.assertTrue(late and late == list(range(-14, max(late) + 1)), got)

    def test_vblank_flag_survives(self):
        # "The VBL flag (PPUSTATUS bit 7) is random at power, and unchanged by reset." The reset here
        # falls just after the flag has risen, and the first read of the game's second start sees it.
        path = self.rom(flag_log_rom())
        for options in ((), ("--reset-wiring", "ignored")):
            self.assertEqual(self.reset_reply(path, 5, *options, peek="0021 2")[2], "0080", options)

    def test_lockout_chip_resets_mapper_37(self):
        # "if this multicart is used in a console without a functioning lockout chip, only a full
        # power cycle will get back to the menu"
        path = self.rom(outer_bank_rom())
        self.assertEqual(self.reset_reply(path, 5, peek="0021 2")[2], "0707")
        self.assertEqual(self.reset_reply(path, 5, "--reset-wiring", "ignored", peek="0021 2")[2], "071F")

    def held(self, path, cycles, *options, before=5):
        """The parts of the state as a reset has fallen, and after `cycles` more with the button down;
        with the frame, line and dot of each."""
        names = [os.path.join(self.dir.name, name) for name in ("fell", "held")]
        out = self.pipe(path, [f"step_n {before} 00 00", "step_cycles 1 00 00 reset", f"save {names[0]}",
                               f"hold_reset {cycles}", f"save {names[1]}"], *options)
        places = [[int(word) for word in line.split()[3:]] for line in out.split(b"\n") if line.startswith(b"ok cycles ")]
        return [sections(name) for name in names], places

    def test_only_a_famicoms_picture_goes_on_while_the_button_is_down(self):
        # /RST low "holds CPU in reset state, during which all CPU pins (except pin 2) are in high
        # impedance state", so the cartridge has no M2 to count. https://www.nesdev.org/wiki/CPU_pinout
        # "Famicom ties this signal directly to the +5V rail, which is why the screen does not clear as you
        # hold down the reset button." https://www.nesdev.org/wiki/PPU_pinout
        cycles = 100000
        for rom, name in ((nmi_count_rom(), "nmi.nes"), (fme7_counter_rom(), "fme7.nes")):
            path = self.rom(rom, name)
            for wiring in ("ignored", "front-loader"):
                with self.subTest(rom=name, wiring=wiring):
                    (fell, held), (start, end) = self.held(path, cycles, "--reset-wiring", wiring)
                    self.assertEqual(end[1] - start[1], cycles)
                    moved = {part for part in fell if fell[part] != held[part]}
                    dots = (end[0] - start[0]) * 262 * 341 + (end[2] - start[2]) * 341 + end[3] - start[3]
                    if wiring == "ignored":
                        self.assertIn("PPU", moved)
                        # A frame is counted from the line of the vertical blank, 21 lines before line 0.
                        self.assertEqual(dots % (262 * 341), 3 * cycles % (262 * 341))
                        self.assertEqual(end[0] - start[0], 3)
                    else:
                        self.assertNotIn("PPU", moved)
                        self.assertEqual(dots, 0)
                    self.assertFalse(moved & {"CPU", "APU", "DMA", "CART", "RAM", "PORT"}, moved)

    def test_a_front_loader_starts_the_same_after_any_time(self):
        path = self.rom(nmi_log_rom(True))
        seen = set()
        for cycles in (0, 1, 1000, 70001):
            out = self.pipe(path, ["step_n 7 00 00", "step_cycles 1 00 00 reset", f"hold_reset {cycles}",
                                   "step_n 9 00 00", "hash", "ppu", "peek 0000 40"])
            lines = [line.split() for line in out.split(b"\n")]
            place = next(words for words in lines if words[:2] == [b"ok", b"ppu"])
            # Not the count of all cycles, which has the time with the button down in it.
            seen.add((*place[2:5], place[6], next(words[-1] for words in lines if words[:2] == [b"ok", b"peek"])))
        self.assertEqual(len(seen), 1, seen)

    def test_an_nmi_while_the_button_is_down_never_runs(self):
        # Measured on the 2A03's netlist (docs/compare-sweep.md, R3): "An NMI latched before `/RST` falls
        # never runs", nor does one that falls while it is low.
        path = self.rom(nmi_log_rom(False))
        got = []
        for cycles in (0, 29781, 60000):
            out = self.pipe(path, ["step_n 5 00 00", "step_cycles 1000 00 00", "step_cycles 1 00 00 reset", "peek 0021 2",
                                   f"hold_reset {cycles}", "step_cycles 3000 00 00", "peek 0021 2"],
                            "--reset-wiring", "ignored")
            got.append([line.split()[-1] for line in out.split(b"\n") if line.startswith(b"ok peek")])
        for before, after in got:
            self.assertEqual(before, after, got)
            self.assertNotEqual(before, b"0000")

    def test_run_holds_the_button_of_a_movie(self):
        path = self.rom(nmi_log_rom(True))
        movie = os.path.join(self.dir.name, "press.rnm")
        with open(movie, "w", encoding="ascii") as out:
            out.write("rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\nport0 gamepad\nport1 gamepad\n"
                      "port2 none\n" + "f . ........ ........\n" * 6 + "f r ........ ........\n" + "f . ........ ........\n" * 5)
        for wiring in ("ignored", "front-loader"):
            for cycles in (0, 12345, 90000):
                with self.subTest(wiring=wiring, cycles=cycles):
                    ran, piped = (os.path.join(self.dir.name, name) for name in ("ran", "piped"))
                    done = ratnes("run", path, "--movie", movie, "--force", "--frames", "12", "--save-state", ran,
                                  "--reset-wiring", wiring, "--reset-hold", str(cycles))
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.pipe(path, ["step_n 6 00 00", "step_cycles 1 00 00 reset", f"hold_reset {cycles}", "step_n 6 00 00",
                                     f"save {piped}"], "--reset-wiring", wiring, "--movie", movie, "--force")
                    self.assertEqual(sections(ran), sections(piped))

    def test_the_pipe_holds_only_a_line_that_is_low(self):
        path = self.rom(nmi_count_rom())
        out = self.pipe(path, ["step_n 1 00 00", "hold_reset 5", "hold_reset", "hold_reset x"])
        self.assertIn(b"the reset line is not low", out)
        self.assertIn(b"usage: hold_reset <count>", out)

    def test_options(self):
        path = self.rom(nmi_count_rom())
        for command in (("run", path, "--frames", "1"), ("pipe", path)):
            bad = ratnes(*command, "--reset-wiring", "bogus")
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn(b"unknown --reset-wiring", bad.stderr)
        # A movie has no field for the wiring, so it can't be recorded.
        bad = ratnes("pipe", path, "--reset-wiring", "ignored", "--record", os.path.join(self.dir.name, "r.rnm"))
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn(b"--record cannot be used with --reset-wiring ignored", bad.stderr)
        for command in (("run", path, "--frames", "1"), ("pipe", path)):
            for value in ("256", "-1", "x"):
                bad = ratnes(*command, "--reset-dot-offset", value)
                self.assertNotEqual(bad.returncode, 0)
                self.assertIn(b"--reset-dot-offset", bad.stderr)
        bad = ratnes("pipe", path, "--reset-dot-offset", "1", "--record", os.path.join(self.dir.name, "r.rnm"))
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn(b"--record cannot be used with --reset-dot-offset", bad.stderr)

    def test_state_keeps_the_wiring(self):
        path = self.rom(nmi_count_rom())
        state = os.path.join(self.dir.name, "wired.state")
        self.pipe(path, ["step_n 5 00 00", f"save {state}"], "--reset-wiring", "ignored")
        out = self.pipe(path, [f"load {state}", "reset", "step_n 10 00 00", "peek 0000"])
        self.assertIn(b"0B", out.split(b"\n")[-3])


class BoardResetTests(unittest.TestCase):
    """`Cart::reset` alone, with and without a lockout chip."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def pages(self, mapper, writes, submapper=0, pages=128):
        prg = b"".join(bytes([page]) * 8192 for page in range(pages))
        path = os.path.join(self.dir.name, "board.nes")
        with open(path, "wb") as out:
            out.write(nes2(prg, bytes(256 * 1024), mapper=mapper, submapper=submapper))
        done = run_cartcheck(path, "\n".join(writes + ["r E000"]) + "\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        return int(done.stdout.split()[-1], 16)

    def test_37_hears_the_lockout_chip(self):
        self.assertEqual(self.pages(37, ["w 6000 07"], pages=32), 0x1F)
        self.assertEqual(self.pages(37, ["w 6000 07", "rst 1"], pages=32), 0x07)
        self.assertEqual(self.pages(37, ["w 6000 07", "rst 0"], pages=32), 0x1F)

    def test_45_and_52_reset_on_any_console(self):
        choose = ["w 6000 00", "w 6000 40", "w 6000 0F", "w 6000 70"]
        for lockout in "01":
            again = ["rst " + lockout]
            self.assertEqual(self.pages(45, choose), 0x4F)
            self.assertEqual(self.pages(45, choose + again), 0x3F)
            # The lock is off, and the next write is the first register's again.
            self.assertEqual(self.pages(45, choose + again + ["w 6000 00", "w 6000 40"]), 0x7F)
            for submapper in (0, 13, 14):
                self.assertEqual(self.pages(52, ["w 6000 FF"], submapper), 0x7F)
                self.assertEqual(self.pages(52, ["w 6000 FF"] + again, submapper), 0x1F)
                self.assertEqual(self.pages(52, ["w 6000 FF"] + again + ["w 6000 7F"], submapper), 0x7F)

    def test_others_do_not_notice(self):
        # The MMC3 has no reset line, and neither do the registers that 47 and 49 add.
        for mapper, writes, page in ((4, ["w 8000 46", "w 8001 05"], 0x7F), (47, ["w 6000 01"], 0x1F),
                                     (49, ["w 6000 C1"], 0x3F)):
            pages = 128 if mapper == 4 else 32 if mapper == 47 else 64
            self.assertEqual(self.pages(mapper, writes, pages=pages), page)
            self.assertEqual(self.pages(mapper, writes + ["rst 1"], pages=pages), page)


if __name__ == "__main__":
    unittest.main()
