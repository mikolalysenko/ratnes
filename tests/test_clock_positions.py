"""Test programs in all four positions that the clocks of an NTSC console can take at power-on.

"After power/reset, PPU is randomly in one of four synchronizations with CPU": blargg
(https://forums.nesdev.org/viewtopic.php?p=58523#p58523), who measured on a console which events of
their tests move by a dot in which of them. The other tests of this folder run in one position, the
one that the post calls "the preferred one for emulators and test ROMs". These run the programs that look
at the finest timing in the other three as well:

- blargg's own. In the position of the post's first row the NMI comes one dot sooner, and nothing
  else moves that ratnes's cutoffs could move (tests/test_pin_clock.py), so the programs that time
  the NMI must fail there, as they do on a console, and must print the table of one dot sooner. The
  post has four more events a dot sooner in that position, and two in others: the ends of the
  vertical blank and of the hit and overflow flags, and the overflow flag's start. No program of
  that author's prints them by the dot, and AccuracyCoin passes in every position without them (docs/pinning.md, "The CPU's cycle among the dots").
- AccuracyCoin, "designed for an NTSC console with an RP2A03G CPU and RP2C02G PPU"
  (https://github.com/100thCoin/AccuracyCoin): every test passes in every position but
  one of "$2004 behavior", which fails in a single position. There rendering goes off in the middle of
  OAM's access and a row of OAM is copied (https://www.nesdev.org/wiki/Errata#Video). That it is this
  position is UNPINNED.
- `nmi_sync`'s NTSC demo, whose reference lines give the one or two columns in which its line may
  begin (https://www.nesdev.org/wiki/Consistent_frame_synchronization).
"""
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
import tempfile
import unittest

import accuracycoin_matrix
from harness import RATNES, need
from screen_pictures import BLACK, decode_png
from test_clock_edges import POSITIONS, movie

# The position in which the PPU's dots begin at master clocks 3, 7 and 11 of the CPU's cycle.
SOONER = 1
SETS = {
    "ppu_vbl_nmi/rom_singles": 10, "vbl_nmi_timing": 7, "cpu_interrupts_v2/rom_singles": 5,
    "sprite_hit_tests_2005.10.05": 11, "sprite_overflow_tests": 5, "mmc3_test_2/rom_singles": 6,
    "blargg_ppu_tests_2005.09.15b": 5,
}
# These fail in every position: the first asks for another revision of the MMC3 than the fifth of
# its set, and the second for the palette that its author's console had at power-on.
ELSEWHERE = {"mmc3_test_2/rom_singles/6-MMC3_alt.nes", "blargg_ppu_tests_2005.09.15b/power_up_palette.nes"}
# The programs that time the NMI, or an interrupt that a scanline counter raises, by the dot.
NMI_SOONER = {
    "vbl_nmi_timing/2.vbl_timing.nes", "vbl_nmi_timing/3.even_odd_frames.nes",
    "vbl_nmi_timing/5.nmi_suppression.nes", "vbl_nmi_timing/6.nmi_disable.nes",
    "vbl_nmi_timing/7.nmi_timing.nes", "ppu_vbl_nmi/rom_singles/02-vbl_set_time.nes",
    "ppu_vbl_nmi/rom_singles/05-nmi_timing.nes", "ppu_vbl_nmi/rom_singles/06-suppression.nes",
    "ppu_vbl_nmi/rom_singles/08-nmi_off_timing.nes", "cpu_interrupts_v2/rom_singles/2-nmi_and_brk.nes",
    "mmc3_test_2/rom_singles/4-scanline_timing.nes",
}
# What four of them print, by the dot. The second list is the position in which the NMI is sooner.
TABLES = {
    "02-vbl_set_time": (
        ["00 - V", "01 - V", "02 - V", "03 - V", "04 - -", "05 V -", "06 V -", "07 V -", "08 V -"],
        ["00 - V", "01 - V", "02 - V", "03 - -", "04 - -", "05 V -", "06 V -", "07 V -", "08 V -"]),
    "05-nmi_timing": (
        ["00 4", "01 4", "02 4", "03 3", "04 3", "05 3", "06 3", "07 3", "08 3", "09 2"],
        ["00 4", "01 4", "02 3", "03 3", "04 3", "05 3", "06 3", "07 3", "08 2", "09 2"]),
    "06-suppression": (
        ["00 - N", "01 - N", "02 - N", "03 - N", "04 - -", "05 V -", "06 V -", "07 V N", "08 V N", "09 V N"],
        ["00 - N", "01 - N", "02 - N", "03 - -", "04 - -", "05 V -", "06 V N", "07 V N", "08 V N", "09 V N"]),
    "08-nmi_off_timing": (
        ["03 -", "04 -", "05 -", "06 -", "07 N", "08 N", "09 N", "0A N", "0B N", "0C N"],
        ["03 -", "04 -", "05 -", "06 N", "07 N", "08 N", "09 N", "0A N", "0B N", "0C N"]),
}


def run(path, position, frames, *args):
    """What `ratnes run` prints for a program started in the position."""
    with tempfile.TemporaryDirectory(prefix="ratnes_positions_") as folder:
        name = os.path.join(folder, "start.rnm")
        with open(name, "w") as f:
            f.write(movie(position, frames))
        done = subprocess.run([RATNES, "run", path, "--movie", name, "--force", *args],
                              capture_output=True, text=True, errors="replace", timeout=300)
    return done.stdout


def passes(path, position):
    text = run(path, position, 900, "--blargg")
    if "no-signature" in text:
        text = run(path, position, 600, "--screen")
    text = text.upper()
    return ("PASSED" in text or "$01" in text) and "FAILED" not in text


class PositionTests(unittest.TestCase):
    def pool(self, work, jobs):
        with ThreadPoolExecutor(os.cpu_count()) as pool:
            return list(zip(jobs, pool.map(lambda job: work(*job), jobs)))

    def test_programs_for_consoles(self):
        root = need(self, "nes-test-roms", "vbl_nmi_timing", "2.vbl_timing.nes").rsplit(os.sep, 2)[0]
        jobs = []
        for folder, count in SETS.items():
            names = sorted(name for name in os.listdir(os.path.join(root, *folder.split("/"))) if name.endswith(".nes"))
            self.assertEqual(len(names), count, folder)
            jobs += [(folder + "/" + name, position) for name in names for position in range(4)]
        results = self.pool(lambda rel, at: passes(os.path.join(root, *rel.split("/")), POSITIONS[at]), jobs)
        for (rel, position), passed in results:
            with self.subTest(rom=rel, position=position):
                fails = rel in ELSEWHERE or position == SOONER and rel in NMI_SOONER
                self.assertEqual(passed, not fails)

    def test_the_nmi_comes_a_dot_sooner_in_one_position(self):
        paths = {name: need(self, "nes-test-roms", "ppu_vbl_nmi", "rom_singles", name + ".nes") for name in TABLES}
        jobs = [(name, position) for name in TABLES for position in range(4)]
        for (name, position), text in self.pool(lambda n, at: run(paths[n], POSITIONS[at], 900, "--blargg"), jobs):
            with self.subTest(program=name, position=position):
                want = TABLES[name][position == SOONER]
                rows = [line.rstrip() for line in text.splitlines()]
                self.assertEqual([row for row in rows if row in set(want) or row[:2] in {w[:2] for w in want}
                                  and row[2:3] == " "], want)

    def test_accuracycoin(self):
        rom = need(self, "AccuracyCoin", "AccuracyCoin.nes")
        asm = need(self, "AccuracyCoin", "AccuracyCoin.asm")
        jobs = [(start,) for start in POSITIONS]
        for ((start,), found) in self.pool(lambda s: accuracycoin_matrix.run_accuracycoin(rom, asm, start=s), jobs):
            with self.subTest(start=start):
                _tests, results, _ram, _screen, errors = found
                self.assertEqual(errors, [])
                self.assertEqual(len(results), 147)
                failed = {name: result for name, result in results.items() if result != "pass"}
                copies = POSITIONS.index(start) == 2
                self.assertEqual(failed, {"PPU Misc. / Address $2004 behavior": "fail A"} if copies else {})

    def test_a_line_drawn_by_a_timed_write(self):
        path = need(self, "nes-test-roms", "nmi_sync", "demo_ntsc.nes")
        for position in range(4):
            with self.subTest(position=position), tempfile.TemporaryDirectory(prefix="ratnes_positions_") as td:
                run(path, POSITIONS[position], 124, "--png", os.path.join(td, "%d.png"), "--png-every", "1")
                found = []
                for frame in (120, 121, 122, 123):
                    with open(os.path.join(td, f"{frame}.png"), "rb") as f:
                        width, _, rows = decode_png(f.read())
                    found.append([next(x for x in range(width) if rows[y][x] != BLACK) for y in (119, 121, 123)])
                self.assertEqual([(top, bottom) for top, _, bottom in found], [(80, 80)] * 4)
                self.assertEqual([middle for _, middle, _ in found], [81, 80, 81, 80])


if __name__ == "__main__":
    unittest.main()
