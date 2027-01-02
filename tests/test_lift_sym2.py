"""Tests for tools/lift/sym2 on a synthetic NROM-128 image (no file from outside the repository).

All addresses in the tests ($0012..$0020, $C000..$FFFF) belong to the small synthetic program
assembled by tools/lift/sym2/example.py.
  - 16-bit position $0012 (high) : $0013 (low);
  - Right adds 2 to the position through the subroutine `move` (one write site per byte);
  - Left+Right together add 10 through the subroutine `tele` (a second pair of write sites);
  - the "area" byte $0014 follows the position's high byte, written in the handler.

Run from the repository root with python3 -B -m unittest discover -s tests -p test_lift_sym2.py
"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from harness import need_c, RATNES

ROOT = Path(__file__).resolve().parents[1]
HERE = ROOT / "tools/lift/sym2"
sys.path.insert(0, str(ROOT))
from tools.lift.sym2.example import build_rom, pad_line


class Sym2Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        need_c("pthread.h")
        cls.tmp = tempfile.TemporaryDirectory(prefix="sym2_")
        cls.addClassCleanup(cls.tmp.cleanup)
        t = cls.tmp.name
        cls.bin = os.path.join(t, "sym2")
        subprocess.run([sys.executable, "-B", HERE / "build.py", cls.bin], check=True,
                       stdout=subprocess.PIPE, timeout=120)
        image, cls.labels = build_rom()
        cls.rom = os.path.join(t, "synth.nes")
        with open(cls.rom, "wb") as f:
            f.write(image)
        cls.cfg = os.path.join(t, "synth.cfg")
        with open(cls.cfg, "w") as f:
            f.write("pos 0012 0013\nkey 0014\narea 0014\n")
        # corpus: 20 idle steps, then 200 steps holding Right (never Left+Right)
        cls.pad = os.path.join(t, "corpus.step.pad")
        with open(cls.pad, "w") as f:
            f.write("# synthetic corpus\n")
            for k in range(220):
                f.write(pad_line(0x80 if k >= 20 else 0) + "\n")

    def run_bin(self, *args):
        r = subprocess.run([self.bin] + list(args), capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr + r.stdout)
        return r.stdout

    def test_selftest_matches_lift_step(self):
        out = self.run_bin("selftest", self.rom, self.pad)
        self.assertIn("220 steps ok", out)

    def confirm(self, path, *extra, rom=None):
        return subprocess.run([sys.executable, "-B", HERE / "confirm.py",
                               "--sym2", self.bin, "--emu", RATNES,
                               "--rom", rom or self.rom, "--pad", path, *extra],
                              capture_output=True, text=True, timeout=30)

    def test_confirm_with_console(self):
        rom = Path(self.tmp.name, "defined-status.nes")
        rom.write_bytes(build_rom(clear_overflow=True)[0])
        p = self.confirm(self.pad, "--peek", "0012,0013", "--at", "220", rom=rom)
        self.assertEqual(p.returncode, 0, p.stderr + p.stdout)
        self.assertIn("0012=01 0013=90", p.stdout)
        self.assertIn("steps=220/220", p.stdout)
        self.assertIn("status=MATCH", p.stdout)
        # In the original image the stacked status has a different V bit.
        p = self.confirm(self.pad)
        self.assertEqual(p.returncode, 1, p.stderr + p.stdout)
        self.assertIn("status=DIVERGED", p.stdout)
        self.assertIn("01FD:A4/E4", p.stdout)

    def test_incomplete_trace_is_not_a_match(self):
        bad = Path(self.tmp.name, "incomplete.nes")
        image = bytearray(Path(self.rom).read_bytes())
        # The corpus first reaches move on step 21. The lifted machine refuses opcode 02.
        image[16 + self.labels["move"] - 0xC000] = 0x02
        bad.write_bytes(image)
        output = Path(self.tmp.name, "incomplete.bin")
        p = subprocess.run([self.bin, "ramtrace", bad, self.pad, output],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(output.stat().st_size, (1 + 20) * 2048)
        self.assertIn("step 20:", p.stderr)
        check = subprocess.run([self.bin, "selftest", bad, self.pad], capture_output=True, timeout=15)
        self.assertEqual(check.returncode, 1, check.stderr)
        self.assertIn(b"FAIL", check.stdout)

    def test_eight_key_bytes_leave_room_for_the_area_flag(self):
        cfg = Path(self.tmp.name, "eight.cfg")
        cfg.write_text("pos 0012 0013\nkey 01 02 03 04 05 06 07 08\narea 0014\n")
        out = self.run_bin("measure", self.rom, cfg, self.pad)
        self.assertIn("areach=1 n=1 ", out)
        self.assertIn("areach=0 n=219 ", out)

    def test_unfinished_contract_is_inconclusive(self):
        path = Path(self.tmp.name, "partial.spec")
        start = "base %s 30 %04X\nexit rts\n" % (self.pad, self.labels["move"])
        path.write_text(start + "limit 1\nassert example 1\n")
        p = subprocess.run([self.bin, "contract", self.rom, path], capture_output=True, timeout=15)
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertIn(b"incomplete", p.stderr)
        self.assertNotIn(b"holds", p.stdout)
        for entry in ("in 0012 04 03", "assert bad 1 64 <<", "assert bad 1 0 /",
                      "assert bad 9223372036854775807 1 +", "assert bad 1bad"):
            with self.subTest(entry=entry):
                path.write_text(start + entry + "\n")
                p = subprocess.run([self.bin, "contract", self.rom, path], capture_output=True, timeout=15)
                self.assertEqual(p.returncode, 2, p.stderr)
                self.assertNotIn(b"holds", p.stdout)

    def test_materialize_requires_the_exact_prefix(self):
        folder = Path(self.tmp.name)
        name = folder / "two words.pad"
        name.write_text(pad_line(0x80) + "\n")
        walk = folder / "short.walk"
        full = folder / "two.full"
        walk.write_text("# prefix two words.pad 1\n" + pad_line(0) + "\n")
        self.run_bin("materialize", walk, full, name)
        self.assertEqual(full.read_text().splitlines(), [pad_line(0x80), pad_line(0)])
        walk.write_text("# prefix two words.pad 2\n" + pad_line(0x80) + "\n")
        p = subprocess.run([self.bin, "materialize", walk, full, name], capture_output=True, timeout=15)
        self.assertEqual(p.returncode, 2)

    def test_empty_and_reset_pads_cannot_confirm(self):
        bad = Path(self.tmp.name, "bad.step.pad")
        for contents in ("# no rows\n", pad_line(0) + " reset\n"):
            with self.subTest(contents=contents):
                bad.write_text(contents)
                p = self.confirm(bad)
                self.assertEqual(p.returncode, 2, p.stderr + p.stdout)
                self.assertNotIn("status=MATCH", p.stdout)

    def test_fuzz_odd_walk_count(self):
        folder = Path(self.tmp.name, "planner's outputs", "walks")
        self.run_bin("fuzz", self.rom, self.cfg, folder, "--threads", "4", "--walks", "7",
                     "--len", "3", "--", self.pad)
        self.assertIn("steps 21\n", (folder / "fuzz.txt").read_text())

    def test_invalid_search_parameters(self):
        folder = Path(self.tmp.name, "unused")
        for options in (["--threads", "0"], ["--width", "0"], ["--every", "0"], ["--len", "-1"]):
            with self.subTest(options=options):
                p = subprocess.run([self.bin, "beam", self.rom, self.cfg, folder,
                                    *options, "--", self.pad], capture_output=True, timeout=15)
                self.assertEqual(p.returncode, 2, p.stderr)

    def test_measure_reports_advance_sites_and_area(self):
        out = self.run_bin("measure", self.rom, self.cfg, self.pad)
        self.assertIn("steps 220", out)
        lo = "%04X" % self.labels["move_lo"]
        hi = "%04X" % self.labels["move_hi"]
        self.assertIn("site %s 0013" % lo, out)
        self.assertIn("site %s 0012" % hi, out)
        self.assertIn("sig %s;%s" % (lo, hi), out)
        maxima = [int(l.split("d=[")[1].split("]")[0].split(",")[1]) for l in out.splitlines() if l.startswith("class ")]
        self.assertEqual(max(maxima), 2)
        area = [l for l in out.splitlines() if l.startswith("area ")]
        self.assertTrue(area, out)
        self.assertIn("pc=%04X 00->01" % self.labels["area_store"], area[0])
        # the area byte changed in the step that carried the position from 254 to 256
        self.assertIn("pos=[254,254]", area[0])

    def test_fuzz_finds_left_right_and_writes_a_witness(self):
        out = os.path.join(self.tmp.name, "fuzz")
        self.run_bin("fuzz", self.rom, self.cfg, out, "--threads", "2", "--walks", "200", "--len", "40",
                     "--style", "2", "--big", "2", "--", self.pad)
        with open(os.path.join(out, "witnesses.tsv")) as f:
            idx = f.read()
        self.assertIn("big d=10", idx)
        wid = [l.split("\t")[0] for l in idx.splitlines() if "big d=10" in l][0]
        full = os.path.join(out, "full.step.pad")
        self.run_bin("materialize", os.path.join(out, wid + ".walk.pad"), full, self.pad)
        rep = self.run_bin("replay", self.rom, self.cfg, full)
        self.assertIn(" d=10 ", rep)
        tele = "%04X>0013" % self.labels["tele_lo"]
        self.assertIn(tele, rep)

    def test_beam_maximises_advance(self):
        out = os.path.join(self.tmp.name, "beam")
        self.run_bin("beam", self.rom, self.cfg, out, "--threads", "2", "--width", "4", "--len", "3",
                     "--every", "100", "--big", "2", "--", self.pad)
        with open(os.path.join(out, "witnesses.tsv")) as f:
            self.assertIn("big d=10", f.read())

    def test_contract_exhaustive_and_failing(self):
        spec = os.path.join(self.tmp.name, "move.spec")
        with open(spec, "w") as f:
            f.write("base %s 30 %04X\n" % (self.pad, self.labels["move"]))
            f.write("exit rts\n")
            f.write("in 0013 00 FF\nin 0012 00 FF\n")
            f.write("assert add2 post:12 256 * post:13 + pre:12 256 * pre:13 + 2 + 65536 % ==\n")
            f.write("assert wrong post:13 pre:13 3 + 256 % ==\n")
            f.write("measure lo post:13\nregfree 7\n")
        out = self.run_bin("contract", self.rom, spec)
        self.assertIn("combinations 65536 giveup 0 errors 0", out)
        self.assertIn("assert add2: holds", out)
        self.assertIn("assert wrong: FAILS (65536 failing)", out)
        self.assertIn("regdiff 0", out)
        self.assertIn("live-in not enumerated (base values): none", out)

    def test_classes_counts_key_variants_and_watch(self):
        key = os.path.join(self.tmp.name, "synth.key")
        with open(key, "w") as f:
            f.write("col 0012 0013 4\nwatch 0013\n")
            f.write("group area\nb 0014 FF\ngroup pos\nb 0012 FF\nr 0013 0013 FF\n")
            f.write("variant noarea area\nvariant nopos pos\n")
        out = self.run_bin("classes", self.rom, self.cfg, key, "-", "--walks", "64", "--len", "5", "--threads", "2",
                           "--style", "2", "--filter", "00", "--first", "--loo", "--", self.pad)
        self.assertIn("classes: 1 start states, 64 walks x 5 frames", out)
        lines = {l.split()[1]: l for l in out.splitlines() if l.startswith("variant ")}
        def distinct(name):
            return int(lines[name].split(" distinct ")[1].split()[0])
        self.assertIn("records 384 ", lines["full"])
        # the area byte stays 0 below position 256, so it splits nothing
        self.assertEqual(distinct("nopos"), 1)
        self.assertEqual(distinct("only:area"), 1)
        self.assertEqual(distinct("noarea"), distinct("full"))
        self.assertGreater(distinct("full"), 1)
        self.assertIn("maxframe 1@0", lines["nopos"])
        watch = [l for l in out.splitlines() if l.startswith("watch 0013")][0]
        self.assertNotIn("none", watch)
        self.assertTrue(("%04X" % self.labels["move_lo"]) in watch or ("%04X" % self.labels["tele_lo"]) in watch, watch)

    def test_classes_brackets_and_cuts(self):
        key = os.path.join(self.tmp.name, "synth_cuts.key")
        with open(key, "w") as f:
            f.write("col 0012 0013 4\n")
            f.write("group lowz\nz 0013\ngroup lowt\nt 0013 04 80\ngroup pos\nb 0012 FF\nb 0013 FF\n")
        done = "%04X" % self.labels["done"]
        move = "%04X" % self.labels["move"]
        out = self.run_bin("classes", self.rom, self.cfg, key, "-", "--walks", "64", "--len", "5", "--threads", "2",
                           "--style", "2", "--filter", "00", "--first", "--loo", "--cuts", done + "," + move,
                           "--", self.pad)
        self.assertIn("2 cuts", out)
        # every frame passes `done`; only frames with Right alone call `move`
        self.assertIn("cut %s reached in 320 of 320 frames" % done, out)
        reached = int([l for l in out.splitlines() if l.startswith("cut " + move)][0].split()[4])
        self.assertTrue(0 < reached < 320, reached)
        lines = {l.split()[1]: l for l in out.splitlines() if l.startswith("variant ")}
        def distinct(name):
            return int(lines[name].split(" distinct ")[1].split()[0])
        self.assertIn("records 384 ", lines["full"])
        self.assertIn("records 320 ", lines["full@" + done])
        self.assertIn("records %d " % reached, lines["full@" + move])
        # the zero test splits the start (low byte 0) from any moved state
        self.assertEqual(distinct("only:lowz"), 2)
        self.assertIn(distinct("only:lowt"), (2, 3))
        self.assertGreater(distinct("only:pos@" + done), 1)
        total = [l for l in out.splitlines() if l.startswith("total full ")][0]
        want = distinct("full") + distinct("full@" + done) + distinct("full@" + move)
        self.assertIn("distinct %d " % want, total)

    def test_classes_live(self):
        key = os.path.join(self.tmp.name, "synth_live.key")
        with open(key, "w") as f:
            f.write("group g\nb 0012 FF\nb 0013 FF\nb 0014 FF\nb 0015 FF\n")
        out = self.run_bin("classes", self.rom, self.cfg, key, "-", "--walks", "64", "--len", "5", "--threads", "2",
                           "--style", "2", "--filter", "00", "--first", "--live", "--", self.pad)
        live = {l.split()[1]: int(l.split()[2]) for l in out.splitlines() if l.startswith("live ")}
        # the area byte is compared every frame before any store; the high byte is read by the
        # compare at `done`; nothing touches $0015
        self.assertEqual(live["0014"], 320)
        self.assertEqual(live["0012"], 320)
        self.assertEqual(live["0015"], 0)
        self.assertIn("of 320 frames", out)

    def test_classes_cover(self):
        key = os.path.join(self.tmp.name, "synth_cov.key")
        with open(key, "w") as f:
            f.write("group g\nb 0012 FF\n")
        cov = os.path.join(self.tmp.name, "cover.txt")
        out = self.run_bin("classes", self.rom, self.cfg, key, "-", "--walks", "64", "--len", "5", "--threads", "2",
                           "--style", "2", "--filter", "00", "--first", "--cover", cov, "0014=00", "--", self.pad)
        self.assertIn("cover:", out)
        with open(cov) as f:
            lines = f.read().splitlines()
        frames = int(lines[0].split()[1])
        # the position stays below 256 in five frames, so every frame matches the condition
        self.assertEqual(frames, 320)
        pcs = {l.split()[1] for l in lines if l.startswith("pc ")}
        self.assertIn("%04X" % self.labels["nmi"], pcs)
        self.assertIn("%04X" % self.labels["move"], pcs)
        writes = {l.split()[1]: (l.split()[2], l.split()[3]) for l in lines if l.startswith("w ")}
        self.assertEqual(writes["%04X" % self.labels["move_lo"]], ("0013", "0013"))
        self.assertNotIn("%04X" % self.labels["area_store"], writes)
        regs = {l.split()[1]: l.split()[2:4] for l in lines if l.startswith("r ")}
        # the controller loop counts X down from 8 to 1; X is 0 when the loop exits
        self.assertEqual(regs["%04X" % self.labels["rd"]], ["01", "08"])
        self.assertEqual(regs["%04X" % self.labels["done"]], ["00", "00"])
        stack = {l.split()[1]: l.split()[6:8] for l in lines if l.startswith("r ")}
        # the NMI pushes three bytes on the stack the reset code set to $FF; the JSR to move two more
        self.assertEqual(stack["%04X" % self.labels["done"]], ["FC", "FC"])
        self.assertEqual(stack["%04X" % self.labels["move"]], ["FA", "FA"])


if __name__ == "__main__":
    unittest.main()
