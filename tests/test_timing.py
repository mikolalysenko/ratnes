"""Tests for `ratnes run --split ... --interval ...` exact event timing."""
from fractions import Fraction
import os
import re
import tempfile
import unittest

from harness import ines, ratnes
from test_host import make_rnm

NTSC_HZ = Fraction(236_250_000, 11)
PAL_HZ = Fraction(212_813_700, 8)

SPLIT_RE = re.compile(
    r"^split (\S+) at=(start|end) frame=(\d+) "
    r"start_master=(\d+) end_master=(\d+) master=(\d+) "
    r"time=(\d+:\d{2}:\d{2}\.\d{3}) exact=(\d+) \+ (\d+)/(\d+) s$"
)
INTERVAL_RE = re.compile(
    r"^interval (\S+)\.\.(\S+) from=(\S+):(start|end)@(\d+) to=(\S+):(start|end)@(\d+) "
    r"frames=(\d+) master=(\d+) time=(\d+:\d{2}:\d{2}\.\d{3}) exact=(\d+) \+ (\d+)/(\d+) s$"
)


def fmt_hms_ms_trunc(frac):
    total_ms = int(frac * 1000)
    secs, ms = divmod(total_ms, 1000)
    mins, secs = divmod(secs, 60)
    hours, mins = divmod(mins, 60)
    return f"{hours}:{mins:02d}:{secs:02d}.{ms:03d}"


def check_exact(testcase, frac, time_str, secs, rem_num, rem_den):
    secs, rem_num, rem_den = int(secs), int(rem_num), int(rem_den)
    testcase.assertEqual(Fraction(secs) + Fraction(rem_num, rem_den), frac)
    testcase.assertEqual(time_str, fmt_hms_ms_trunc(frac))
    testcase.assertLess(rem_num, rem_den)
    if rem_num == 0:
        testcase.assertEqual(rem_den, 1)


def ines_region(prg, pal=False):
    img = bytearray(ines(prg))
    if pal:
        img[9] = 0x01
    return bytes(img)


def build_counter_rom(pal=False):
    """Tiny NROM ROM whose NMI increments $00, reads pad1 into $01 (LSB=A, bit3=Start,
    bit7=Right), and increments $02 whenever A is held during the NMI."""
    # Reset at $C000:
    #   SEI; CLD; LDX #$FF; TXS; LDA #$00; STA $00; STA $01; STA $02
    # Wait for two vblanks? No, wait ~30000 cycles (NTSC PPU ignores $2000 write
    # early after power-on), then enable NMI ($80 -> $2000) and spin.
    reset = bytearray([
        0x78,             # SEI
        0xD8,             # CLD
        0xA2, 0xFF,       # LDX #$FF
        0x9A,             # TXS
        0xA9, 0x00,       # LDA #$00
        0x85, 0x00,       # STA $00
        0x85, 0x01,       # STA $01
        0x85, 0x02,       # STA $02
        # Wait loop (~60000 cycles so both NTSC and PAL PPU warm up completely)
        0xA0, 0x40,       # LDY #$40
        0xA2, 0x00,       # inner: LDX #$00
        0xCA,             # loop_x: DEX
        0xD0, 0xFD,       # BNE loop_x
        0x88,             # DEY
        0xD0, 0xF8,       # BNE inner
        # Clear any pending vblank flag by reading $2002, then enable NMI.
        0xAD, 0x02, 0x20, # LDA $2002
        0xA9, 0x80,       # LDA #$80
        0x8D, 0x00, 0x20, # STA $2000
        0x4C, 0x1F, 0xC0, # spin: JMP $C01F
    ])
    # Fix spin JMP target to actual offset of JMP instruction.
    spin_addr = 0xC000 + len(reset) - 3
    reset[-2] = spin_addr & 0xFF
    reset[-1] = (spin_addr >> 8) & 0xFF

    # NMI at $C100:
    #   PHA; TXA; PHA
    #   INC $00
    #   LDA #$01; STA $4016; LDA #$00; STA $4016
    #   LDX #$08
    # read_bit:
    #   LDA $4016; LSR A; ROR $01; DEX; BNE read_bit
    #   LDA $01; AND #$01; BEQ no_a; INC $02
    # no_a:
    #   PLA; TAX; PLA; RTI
    nmi = bytes([
        0x48,             # PHA
        0x8A,             # TXA
        0x48,             # PHA
        0xE6, 0x00,       # INC $00
        0xA9, 0x01,       # LDA #$01
        0x8D, 0x16, 0x40, # STA $4016
        0xA9, 0x00,       # LDA #$00
        0x8D, 0x16, 0x40, # STA $4016
        0xA2, 0x08,       # LDX #$08
        0xAD, 0x16, 0x40, # read_bit: LDA $4016
        0x4A,             # LSR A
        0x66, 0x01,       # ROR $01
        0xCA,             # DEX
        0xD0, 0xF7,       # BNE read_bit
        0xA5, 0x01,       # LDA $01
        0x29, 0x01,       # AND #$01
        0xF0, 0x02,       # BEQ no_a
        0xE6, 0x02,       # INC $02
        0x68,             # no_a: PLA
        0xAA,             # TAX
        0x68,             # PLA
        0x40,             # RTI
    ])

    prg = bytearray([0xEA] * 16384)
    prg[0x0000:len(reset)] = reset
    prg[0x0100:0x0100 + len(nmi)] = nmi
    # Vectors at $FFFA-$FFFF (offset $3FFA-$3FFF): NMI=$C100, RESET=$C000, IRQ=$C000
    prg[0x3FFA:0x4000] = bytes([0x00, 0xC1, 0x00, 0xC0, 0x00, 0xC0])
    return ines_region(prg, pal=pal)


def write_rnm(path, pad0_frames, region="ntsc"):
    lines = [
        "rnm 1",
        f"region {region}",
        "power-on.ram fill:00",
        "power-on.alignment 0",
        "port0 gamepad",
        "port1 none",
        "port2 none",
    ]
    for p in pad0_frames:
        lines.append(f"f . {p} -")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")


def parse_output(stdout_bytes):
    splits = {}
    intervals = {}
    for line in stdout_bytes.decode("utf-8").splitlines():
        m = SPLIT_RE.match(line)
        if m:
            splits[m.group(1)] = {
                "at": m.group(2),
                "frame": int(m.group(3)),
                "start_master": int(m.group(4)),
                "end_master": int(m.group(5)),
                "master": int(m.group(6)),
                "time": m.group(7),
                "secs": int(m.group(8)),
                "rem_num": int(m.group(9)),
                "rem_den": int(m.group(10)),
            }
            continue
        m = INTERVAL_RE.match(line)
        if m:
            key = f"{m.group(1)}..{m.group(2)}"
            intervals[key] = {
                "from_name": m.group(3),
                "from_at": m.group(4),
                "from_frame": int(m.group(5)),
                "to_name": m.group(6),
                "to_at": m.group(7),
                "to_frame": int(m.group(8)),
                "frames": int(m.group(9)),
                "master": int(m.group(10)),
                "time": m.group(11),
                "secs": int(m.group(12)),
                "rem_num": int(m.group(13)),
                "rem_den": int(m.group(14)),
            }
    return splits, intervals


class Timing(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def _save(self, name, data):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as f:
            f.write(data)
        return path

    def _movie(self, name, pad0_frames, region="ntsc"):
        path = os.path.join(self.dir.name, name)
        write_rnm(path, pad0_frames, region=region)
        return path

    def _run_movie(self, rom, movie, *extra):
        return ratnes("run", rom, "--movie", movie, "--force", *extra)

    def test_press_and_ram_splits_and_intervals(self):
        # 20 frames (0..19):
        # - frame 0..3: idle
        # - frame 4: Start (T)
        # - frame 5: Start (T) still held (NOT a rising edge)
        # - frame 6..7: idle
        # - frame 8: A
        # - frame 9: A (still held)
        # - frame 10: idle
        # - frame 11: A (2nd rising edge of A)
        # - frame 12: R......A (Right+A together)
        # - frame 13..19: idle
        blank = "........"
        frames = [blank] * 20
        frames[4] = "....T..."
        frames[5] = "....T..."
        frames[8] = ".......A"
        frames[9] = ".......A"
        frames[11] = ".......A"
        frames[12] = "R......A"

        rom = self._save("ntsc.nes", build_counter_rom(pal=False))
        mov = self._movie("ntsc.rnm", frames, region="ntsc")
        done = self._run_movie(
            rom, mov,
            "--split", "start=press:T",
            "--split", "a1=press:A",
            "--split", "a2=press:A@2",
            "--split", "ra=press:RA",
            "--split", "ram_start=ram:eq:0001:08",
            "--split", "ram_a2=ram:eq:0001:01@2",
            "--split", "ram_done=ram:eq:0001:01,ge:0002:03",
            "--interval", "start..ram_done",
            "--interval", "start..a2",
            "--interval", "start..ram_start",
            "--interval", "ram_start..ram_done",
        )
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        splits, intervals = parse_output(done.stdout)

        # Press events fire at the start of their exact frame.
        self.assertEqual(splits["start"]["at"], "start")
        self.assertEqual(splits["start"]["frame"], 4)
        self.assertEqual(splits["start"]["master"], splits["start"]["start_master"])

        self.assertEqual(splits["a1"]["frame"], 8)
        self.assertEqual(splits["a2"]["frame"], 11)
        self.assertEqual(splits["ra"]["frame"], 12)

        # RAM events fire at the end of the frame whose NMI observed the buttons.
        self.assertEqual(splits["ram_start"]["at"], "end")
        self.assertEqual(splits["ram_start"]["frame"], 4)
        self.assertEqual(splits["ram_start"]["master"], splits["ram_start"]["end_master"])

        self.assertEqual(splits["ram_a2"]["frame"], 11)
        # By frame 11: A held on 8, 9, 11 -> $02 == 3 and $01 == 0x01.
        self.assertEqual(splits["ram_done"]["frame"], 11)

        # Check exact rational math for every split.
        for s in splits.values():
            check_exact(self, s["master"] / NTSC_HZ, s["time"], s["secs"], s["rem_num"], s["rem_den"])
            self.assertLess(s["start_master"], s["end_master"])

        # Same-frame press -> ram counts that 1 frame.
        iv_same = intervals["start..ram_start"]
        self.assertEqual(iv_same["frames"], 1)
        self.assertEqual(iv_same["master"], splits["start"]["end_master"] - splits["start"]["start_master"])
        check_exact(self, iv_same["master"] / NTSC_HZ, iv_same["time"], iv_same["secs"], iv_same["rem_num"], iv_same["rem_den"])

        # press -> press: frames 4..10 -> 7 frames (11 - 4).
        iv_pp = intervals["start..a2"]
        self.assertEqual(iv_pp["frames"], 7)
        self.assertEqual(iv_pp["master"], splits["a2"]["start_master"] - splits["start"]["start_master"])

        # press -> ram: start of frame 4 to end of frame 11 -> 8 frames (12 - 4).
        iv_pr = intervals["start..ram_done"]
        self.assertEqual(iv_pr["frames"], 8)
        self.assertEqual(iv_pr["from_at"], "start")
        self.assertEqual(iv_pr["to_at"], "end")
        self.assertEqual(iv_pr["master"], splits["ram_done"]["end_master"] - splits["start"]["start_master"])
        check_exact(self, iv_pr["master"] / NTSC_HZ, iv_pr["time"], iv_pr["secs"], iv_pr["rem_num"], iv_pr["rem_den"])

        # ram -> ram: end of frame 4 to end of frame 11 -> 7 frames (12 - 5).
        iv_rr = intervals["ram_start..ram_done"]
        self.assertEqual(iv_rr["frames"], 7)
        self.assertEqual(iv_rr["master"], splits["ram_done"]["end_master"] - splits["ram_start"]["end_master"])

    def test_warmup_through_vblank(self):
        # Use the default PPU power flag as a control. Check every NTSC
        # scanline carry through line 241 and both sides of the tick.
        from ppu_ref import PpuSession
        session = PpuSession(self.dir.name)
        script = []
        for _ in range(241):
            script.extend(("t 340", "w 0 0x80", "state", "t 1", "state"))
        script.extend(("t 1", "state", "t 1", "w 0 0x80", "state", "nmi",
                       "t 339", "state", "pos", "r 2", "state"))
        result = session.run(*script)
        self.assertEqual(len(result), 2 * 241 + 7)
        for state in result[:2 * 241 + 1]:
            self.assertIn("warm=1", state)
            self.assertIn("vbl=0", state)
        for state in [result[-6], result[-4]]:
            self.assertIn("warm=1", state)
            self.assertIn("vbl=1", state)
        self.assertEqual(result[-5], "0")
        self.assertEqual(result[-3], "242 0 0")
        self.assertEqual(int(result[-2], 16) & 0x80, 0x80)
        self.assertIn("vbl=0", result[-1])
        self.assertIn("warm=1", result[-1])
        # Disabling warm-up makes the same control write effective.
        control = session.run("warmup 0", "w 0 0x80", "t 82183", "nmi")
        self.assertEqual(control, ["1"])

    def test_ntsc_first_and_later_frame_cycles(self):
        # From scanline zero to the first vblank, then full frames.
        # The last program runs the DMC in loop mode and requests OAM
        # DMA repeatedly. The counters include the stolen CPU cycles.
        # https://www.nesdev.org/wiki/PPU_frame_timing
        # https://www.nesdev.org/wiki/DMA
        programs = {
            "blank": "4c 00 80",
            "draw": "a9 18 8d 01 20 4c 00 80",
            "dma": ("a9 4f 8d 10 40 a9 01 8d 13 40 a9 10 8d 15 40 "
                    "a9 18 8d 01 20 a9 02 8d 14 40 4c 0f 80"),
        }
        for name, program in programs.items():
            code = bytes.fromhex(program)
            prg = bytearray([0xEA]) * 16384
            prg[:len(code)] = code
            prg[-6:] = bytes([0, 128]) * 3
            image = ines(prg)
            rom = self._save(name + ".nes", image)
            lengths = set()
            for phase in (0, 1, 2, 3, 255):
                with self.subTest(program=name, alignment=phase):
                    commands = make_rnm(image, ["f . ........ -"] * 12, alignment=phase)
                    movie = self._save(name + ".rnm", commands)
                    r = ratnes("run", rom, "--movie", movie, "--hash-every", 1)
                    self.assertEqual(r.returncode, 0, r.stderr)
                    cycles = [int(s) for s in re.findall(
                        rb"^hash frame=\d+ cycles=(\d+)", r.stdout, re.M)]
                    self.assertEqual(len(cycles), 12)
                    self.assertEqual(cycles[0], 27393)
                    lengths.update(b - a for a, b in zip(cycles, cycles[1:]))
                    for k, n in enumerate(cycles):
                        self.assertLessEqual(82177 + 89341 * k, 3 * n)
                        self.assertLessEqual(3 * n, 82180 + 89342 * k)
            self.assertEqual(lengths, {29780, 29781})

    def test_ntsc_vs_pal_frame_duration(self):
        # 12 frames; Start on frame 3, Select on frame 8 -> 5 frames between presses.
        blank = "........"
        frames = [blank] * 12
        frames[3] = "....T..."
        frames[8] = ".....S.."

        ntsc_rom = self._save("ntsc.nes", build_counter_rom(pal=False))
        pal_rom = self._save("pal.nes", build_counter_rom(pal=True))
        ntsc_mov = self._movie("ntsc.rnm", frames, region="ntsc")
        pal_mov = self._movie("pal.rnm", frames, region="pal")

        r_ntsc = self._run_movie(
            ntsc_rom, ntsc_mov,
            "--split", "a=press:T", "--split", "b=press:S", "--interval", "a..b",
        )
        r_pal = self._run_movie(
            pal_rom, pal_mov,
            "--split", "a=press:T", "--split", "b=press:S", "--interval", "a..b",
        )
        self.assertEqual(r_ntsc.returncode, 0, r_ntsc.stderr.decode(errors="replace"))
        self.assertEqual(r_pal.returncode, 0, r_pal.stderr.decode(errors="replace"))

        s_ntsc, i_ntsc = parse_output(r_ntsc.stdout)
        s_pal, i_pal = parse_output(r_pal.stdout)

        # Same frame numbers, different master clocks and exact times.
        self.assertEqual(i_ntsc["a..b"]["frames"], 5)
        self.assertEqual(i_pal["a..b"]["frames"], 5)

        ntsc_frame_master = s_ntsc["a"]["end_master"] - s_ntsc["a"]["start_master"]
        pal_frame_master = s_pal["a"]["end_master"] - s_pal["a"]["start_master"]
        # NTSC: 341*262*4 = 357368 master clocks/frame (CPU-cycle aligned, div 12).
        # PAL:  341*312*5 = 531960 master clocks/frame (CPU-cycle aligned, div 16).
        self.assertAlmostEqual(ntsc_frame_master, 341 * 262 * 4, delta=12)
        self.assertAlmostEqual(pal_frame_master, 341 * 312 * 5, delta=16)
        self.assertEqual(ntsc_frame_master % 12, 0)
        self.assertEqual(pal_frame_master % 16, 0)

        ntsc_frac = i_ntsc["a..b"]["master"] / NTSC_HZ
        pal_frac = i_pal["a..b"]["master"] / PAL_HZ
        check_exact(self, ntsc_frac, i_ntsc["a..b"]["time"],
                    i_ntsc["a..b"]["secs"], i_ntsc["a..b"]["rem_num"], i_ntsc["a..b"]["rem_den"])
        check_exact(self, pal_frac, i_pal["a..b"]["time"],
                    i_pal["a..b"]["secs"], i_pal["a..b"]["rem_num"], i_pal["a..b"]["rem_den"])
        # 5 NTSC frames ~ 83 ms, 5 PAL frames ~ 100 ms.
        self.assertGreater(pal_frac, ntsc_frac)
        self.assertEqual(i_ntsc["a..b"]["time"], "0:00:00.083")
        self.assertEqual(i_pal["a..b"]["time"], "0:00:00.099")

    def test_rising_edge_at_frame_zero(self):
        frames = ["....T...", "....T...", "........", "....T..."]
        rom = self._save("z.nes", build_counter_rom(pal=False))
        mov = self._movie("z.rnm", frames, region="ntsc")
        done = self._run_movie(
            rom, mov,
            "--split", "t1=press:T",
            "--split", "t2=press:T@2",
            "--split", "r0=ram:eq:0000:00",
        )
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        splits, _ = parse_output(done.stdout)
        self.assertEqual(splits["t1"]["frame"], 0)
        self.assertEqual(splits["t1"]["start_master"], 0)
        self.assertEqual(splits["t2"]["frame"], 3)
        self.assertEqual(splits["r0"]["frame"], 0)

    def test_press_any_counts_rising_frames_on_either_controller(self):
        rom = self._save("pads.nes", build_counter_rom())
        movie = self._save("pads.rnm", (
            "rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\n"
            "port0 gamepad\nport1 gamepad\nport2 none\n"
            "f . R....... ....T..A\n"   # cannot combine Right on 1 and A on 2
            "f . ....T... ........\n"   # still held on either, first on 1
            "f . ........ R......A\n"
            "f . ....T... ....T...\n"   # only one more rising frame
        ).encode())
        run = self._run_movie(rom, movie,
                              "--split", "either=press-any:T", "--split", "one=press:T",
                              "--split", "combo=press-any:RA", "--split", "again=press-any:T@2",
                              "--interval", "either..again")
        self.assertEqual(run.returncode, 0, run.stderr)
        marks, times = parse_output(run.stdout)
        for i, name in enumerate(("either", "one", "combo", "again")):
            self.assertEqual(marks[name]["frame"], i)
            self.assertEqual(marks[name]["at"], "start")
        self.assertEqual(times["either..again"]["frames"], 3)

    def test_press_any_counts_one_cycle_without_changing_press(self):
        rom = self._save("clock.nes", build_counter_rom())
        movie = self._save("clock.rnm", (
            "rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\n"
            "port0 gamepad\nport1 gamepad\nport2 none\n"
            "f . ........ ........\n"
            "e 37 . ........ ....T...\n"
            "e 38 . ........ ........\n"
        ).encode())
        run = self._run_movie(rom, movie, "--split", "a=press-any:T",
                              "--split", "z=ram:eq:0000:00", "--interval", "a..z")
        self.assertEqual(run.returncode, 0, run.stderr)
        marks, times = parse_output(run.stdout)
        self.assertEqual(marks["a"]["master"], 0)
        self.assertEqual(times["a..z"]["frames"], 1)
        missing = self._run_movie(rom, movie, "--split", "one=press:T")
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn(b"split 'one' did not occur", missing.stderr)

    def test_missing_split_is_error_not_zero(self):
        rom = self._save("m.nes", build_counter_rom(pal=False))
        mov = self._movie("m.rnm", ["........"] * 6, region="ntsc")
        done = self._run_movie(
            rom, mov,
            "--split", "ok=press:T",
            "--split", "nope=ram:eq:0003:FF",
        )
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(b"ok", done.stderr)
        self.assertIn(b"nope", done.stderr)
        self.assertIn(b"did not occur", done.stderr)
        self.assertEqual(done.stdout, b"")

    def test_reversed_interval_and_bad_syntax(self):
        rom = self._save("e.nes", build_counter_rom(pal=False))
        mov = self._movie("e.rnm", ["........", "....T...", ".....S.."], region="ntsc")

        rev = self._run_movie(
            rom, mov,
            "--split", "a=press:T", "--split", "b=press:S", "--interval", "b..a",
        )
        self.assertNotEqual(rev.returncode, 0)
        self.assertIn(b"ends before it starts", rev.stderr)

        for bad in [
            ("--split", "noequals"),
            ("--split", "a=press:"),
            ("--split", "a=press:X"),
            ("--split", "a=press:T@0"),
            ("--split", "a=press-any:"),
            ("--split", "a=press-any:X"),
            ("--split", "a=press-any:T@0"),
            ("--split", "a=ram:"),
            ("--split", "a=ram:eq:0800:00"),
            ("--split", "a=bogus:123"),
            ("--split", "a=press:T", "--split", "a=press:S"),
            ("--split", "a=press:T", "--interval", "a..missing"),
            ("--split", "a=press:T", "--interval", "bad"),
        ]:
            done = self._run_movie(rom, mov, *bad)
            self.assertNotEqual(done.returncode, 0, f"expected failure for {bad}")


if __name__ == "__main__":
    unittest.main()
