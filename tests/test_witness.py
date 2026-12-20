"""Check a winning prefix directly from an image and two bytes per frame."""
import hashlib
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from cart_helpers import nes2
from harness import ines, ratnes
import test_liftcheck as lift
from test_liftcheck import LIFTCHECK
from test_search import write_empty_rnm


# Both ports in high strobe, one byte per A button in RAM.
READ = "a901 8d1640 ad1640 2901 8510 ad1740 2901 8511 4c0080"


def program(code=READ):
    body = bytes.fromhex(code)
    prg = bytearray(16384)
    prg[:len(body)] = body
    prg[-6:] = bytes.fromhex("0080 0080 0080")
    return prg


def gated_game():
    # Let PPU warm-up finish before enabling NMI. CLV normalizes
    # the remaining V bit from the two status reads. The two calls
    # to the counter can then run in consecutive paid frames.
    rom = bytearray(lift.controller_rom(n=2))
    reset = bytes.fromhex("78 a2ff 9a 2c0220 10fb 2c0220 10fb b8 a980 8d0020 4c1480")
    rom[16:16+len(reset)] = reset
    return bytes(rom)


def gated_cert(goals=((1, 1, 255),), bound=2, wait=True, silent=True, size=16384):
    low, lt = lift.build_pad0_bit_dag(start_targets=[3], no_start_targets=[1, 2])
    high, ht = lift.build_pad0_bit_dag(start_targets=[3], no_start_targets=[2])
    nodes = list(low)
    for k, bit, width, a, b in high:
        if k == lift.INPUT_SPLIT:
            nodes.append((k, bit, width, a + len(low), b + len(low)))
        else:
            nodes.append((k, bit, width, a + len(lt), b))
    members = [
        lift.power_on_member(h=bound, targets=[1, 2], started=lift.TB_FALSE),
        lift.nmi_entry_member(h=bound, count_val=0, targets=[], started=lift.TB_FALSE,
                              input_root=0, idle_pc=0x8014),
        lift.nmi_entry_member(h=bound-1, count_val=0, targets=[], started=lift.TB_TRUE,
                              input_root=len(low), idle_pc=0x8014),
        lift.all_states_member(),
    ]
    return lift.pack_cert(bound_t=bound, goals=list(goals), members=members,
                          wait_for_start=wait, require_dmc_silent=silent,
                          max_nodes=16384, input_nodes=nodes, extra_targets=lt + ht, prg_len=size)


def expected_lower():
    digest = hashlib.sha256(gated_game()[16:16+16384]).hexdigest()
    return ("accepted 2 clock=from-start flags=0x0003(wait_for_start=1,require_dmc_silent=1) "
            f"goals=0001&FF=01 prg_len=16384 prg_sha256={digest}")


class WitnessTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.rom = Path(d.name) / "buttons.nes"
        self.movie = Path(d.name) / "two.raw"
        self.rom.write_bytes(ines(program()))

    def run_check(self, raw, target=(16, 1, 17, 1), config=(), rejection=None):
        self.movie.write_bytes(bytes(raw))
        args = [LIFTCHECK, "witness", self.rom, self.movie, *map(str, target), *map(str, config)]
        p = subprocess.run(args, capture_output=True, text=True, timeout=30)
        self.assertEqual(p.returncode, int(rejection is not None), p.stderr + p.stdout)
        if rejection:
            self.assertIn(rejection, p.stderr)
            self.assertEqual(p.stdout, "")
            return
        self.assertTrue(p.stdout.startswith("witness "), p.stdout)
        return dict(part.split("=") for part in p.stdout.split()[1:])

    def test_inclusive_first_hit(self):
        # Start is free until first held, even when the controller
        # never shifts that bit out. Count the winning frame too.
        for start0, start1, first, billed in [
            (8, 0, "1", "2"), (0, 8, "1", "2"), (8, 8, "1", "2"), (0, 0, "none", "0")
        ]:
            with self.subTest(pads=(start0, start1)):
                r = self.run_check([0, 0, start0, start1, 1, 1, 9, 9])
                self.assertEqual((r["frames"], r["last"], r["start"], r["billed"]),
                                 ("3", "2", first, billed))
                self.assertEqual((r["ram[16]"], r["ram[17]"]), ("1", "1"))
                self.assertEqual((r["alignment"], r["ane"], r["lxa"], r["reload"]),
                                 ("0", "238", "255", "true"))
        r = self.run_check([1, 0, 0, 1, 1, 9, 0, 0])
        self.assertEqual((r["last"], r["start"], r["billed"]), ("2", "2", "1"))
        # Win even before Start, including a hit on the very first frame.
        r = self.run_check([1, 1, 8, 8])
        self.assertEqual((r["last"], r["start"], r["billed"], r["cycles_mod64"]),
                         ("0", "none", "0", "27395"))

    def test_alignment_and_trainer(self):
        self.rom.write_bytes(nes2(program(), trainer=bytes(512), prg_ram_shift=7, chr_ram_shift=7))
        r = self.run_check([8, 1, 1, 1], config=(255, 0, 199, 0))
        self.assertEqual((r["frames"], r["start"], r["billed"]), ("2", "0", "2"))
        self.assertEqual((r["alignment"], r["ane"], r["lxa"], r["reload"]),
                         ("255", "0", "199", "false"))

    def test_refuses_bad_input(self):
        self.run_check([], rejection="NoMatch")
        self.run_check([1, 0, 0, 1], rejection="NoMatch")
        self.run_check([1, 1, 0], rejection="OddLength")
        for target in ((2048, 1, 17, 1), (16, 256, 17, 1), (16, 1, 65536, 1)):
            self.run_check([1, 1], target, rejection="expected 0 through")
        self.run_check([1, 1], config=(0, 0, 0, 2), rejection="expected 0 through")
        self.run_check([1, 1], config=(0,), rejection="usage")
        for image, reason in [
            (b"invalid", "Image"),
            (ines(program(), mapper=1), "Mapper"),
            (nes2(program(), timing=1), "Region"),
            (nes2(program(), timing=3), "Region"),
            (ines(program("02")), "Unchecked"),
            (ines(program("8000 a901 8510 8511 4c0880")), "Unchecked"),
        ]:
            self.rom.write_bytes(image)
            self.run_check([1, 1], rejection=reason)

    def test_match_with_run_frame(self):
        movie = self.movie.with_suffix(".rnm")
        write_empty_rnm(movie, frames=0)
        header = movie.read_text().replace("port1 none", "port1 gamepad")
        movie.write_text(header + "f . ........ ........\nf . ........ ....T...\nf . .......A .......A\n")
        plain = ratnes("run", self.rom, "--movie", movie, "--frames", 3,
                       "--peek", "0010,0011", "--hash-every", 1)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        r = self.run_check([0, 0, 0, 8, 1, 1])
        self.assertIn(b"peek 0010=01", plain.stdout)
        self.assertIn(b"peek 0011=01", plain.stdout)
        times = re.findall(rb"^hash frame=\d+ cycles=(\d+)", plain.stdout, re.M)
        self.assertEqual(len(times), 3)
        self.assertEqual(times[-1].decode(), r["cycles_mod64"])

    def test_imported_movie_clock(self):
        # The FM2 lead row and its Reset marker are consumed at import.
        # Keep the following idle row. Start on pad 2 is frame 1.
        fm2 = self.movie.with_suffix(".fm2")
        rnm = self.movie.with_suffix(".rnm")
        fm2.write_bytes(b"version 3\nport0 1\nport1 1\nport2 0\n"
                        b"|1|........|........||\n|0|........|........||\n"
                        b"|0|........|....T...||\n|0|.......A|.......A||\n")
        converted = ratnes("movie", "convert", fm2, rnm)
        self.assertEqual(converted.returncode, 0, converted.stderr)
        rows = [s for s in rnm.read_text().splitlines() if s.startswith(("f ", "fraw ", "e "))]
        self.assertEqual(rows, ["f . ........ ........", "f . ........ ....T...", "f . .......A .......A"])
        plain = ratnes("run", self.rom, "--movie", fm2, "--frames", 3, "--hash-every", 1)
        self.assertEqual(plain.returncode, 0, plain.stderr)
        r = self.run_check([0, 0, 0, 8, 1, 1])
        times = re.findall(rb"^hash frame=\d+ cycles=(\d+)", plain.stdout, re.M)
        self.assertEqual(len(times), 3)
        self.assertEqual((r["last"], r["start"], r["billed"], r["cycles_mod64"]),
                         ("2", "1", "2", times[-1].decode()))

    def test_two_paid_frames(self):
        # The wait before pressing Start costs zero. A first hit on
        # the second paid frame makes the accepted threshold tight.
        image = gated_game()
        self.rom.write_bytes(image)
        film = bytes(10) + bytes([8, 0, 8, 0])
        r = self.run_check(film, (0, 2, 1, 1))
        self.assertEqual((r["frames"], r["start"], r["billed"], r["cycles_mod64"]),
                         ("7", "5", "2", "206079"))
        p = lift.run_liftcheck(image, gated_cert())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), expected_lower())
        p = lift.run_liftcheck(image, gated_cert(bound=3))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("not covered", p.stderr)


class BracketTests(unittest.TestCase):
    film = bytes(10) + bytes([8, 0, 8, 0])

    def check(self, cert=None, film=None, goal=(0, 2, 1, 1), config=(), image=None, fail=None):
        with tempfile.TemporaryDirectory() as tmp:
            rom = Path(tmp) / "one.nes"
            blob = Path(tmp) / "lower.rlft"
            pads = Path(tmp) / "upper.raw"
            rom.write_bytes(gated_game() if image is None else image)
            blob.write_bytes(gated_cert() if cert is None else cert)
            pads.write_bytes(self.film if film is None else film)
            args = [LIFTCHECK, "bracket", rom, blob, pads, *map(str, goal), *map(str, config)]
            p = subprocess.run(args, capture_output=True, text=True, timeout=30)
        if fail is not None:
            status, msg = fail
            self.assertEqual(p.returncode, status, (p.stdout, p.stderr))
            self.assertIn(msg, p.stderr)
            self.assertEqual(p.stdout, "")
            return
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stderr, "")
        header, replay = p.stdout.splitlines()
        self.assertTrue(header.startswith("bracket "), header)
        self.assertTrue(replay.startswith("witness "), replay)
        return (dict(x.split("=") for x in line.split()[1:]) for line in (header, replay))

    def test_same_clock_and_program(self):
        h, r = self.check()
        self.assertEqual(h, {
            "lower": "2", "upper": "2", "equal": "true", "clock": "first-start-inclusive",
            "wait_for_start": "true", "require_dmc_silent": "true", "trainer": "false",
            "region": "NTSC", "mapper": "0", "ram_fill": "0", "prg_len": "16384",
            "prg_sha256": hashlib.sha256(gated_game()[16:16+16384]).hexdigest(),
        })
        self.assertEqual((r["frames"], r["last"], r["start"], r["billed"]), ("7", "6", "5", "2"))
        self.assertEqual((r["ram[0]"], r["ram[1]"]), ("2", "1"))
        # The second controller starts the clock. The program reads
        # only the first. The interval now has positive width.
        h, r = self.check(film=bytes([0, 8]) + self.film[2:], config=(1, 1, 2, 0))
        self.assertEqual((h["lower"], h["upper"], h["equal"]), ("2", "7", "false"))
        self.assertEqual((r["start"], r["alignment"], r["ane"], r["lxa"], r["reload"]),
                         ("0", "1", "1", "2", "false"))

    def test_implication(self):
        # The RAM[1] comparison alone suffices, even masked to bit 0.
        h, _ = self.check(gated_cert(goals=((1, 1, 1),)), goal=(1, 1, 0, 2))
        self.assertEqual(h["equal"], "true")
        # This file really checks against the program. Its extra
        # comparison cannot be inferred from the requested goal,
        # even though the supplied movie also passes that comparison.
        strict = gated_cert(goals=((1, 1, 255), (3, 0, 255)))
        p = lift.run_liftcheck(gated_game(), strict)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.check(strict, fail=(4, "Goal"))
        self.check(goal=(0, 2, 1, 3), fail=(4, "Goal"))
        self.check(gated_cert(goals=((1, 1, 255), (256, 0, 255))),
                   goal=(256, 0, 1, 1), fail=(4, "Goal"))

    def test_flags(self):
        for i, v in [(6, 0), (6, 1), (6, 2), (6, 7), (7, 1)]:
            blob = bytearray(gated_cert())
            blob[i] = v
            self.check(blob, fail=(2, "Flags"))

    def test_failures(self):
        for c in (gated_cert(bound=3), gated_cert()[:-1], bytes(4) + gated_cert()[4:]):
            self.check(c, fail=(2, "Certificate"))
        self.check(film=self.film[:-2], fail=(3, "NoMatch"))
        self.check(film=self.film[:-1], fail=(1, "OddLength"))
        self.check(config=(256, 1, 2, 0), fail=(1, "expected 0 through"))
        self.check(config=(0,), fail=(1, "usage"))
        # A shorter NMI program reaches the same goal right away.
        # A certificate for the old program cannot be reused here.
        bad = bytearray(gated_game())
        bad[80:89] = bytes.fromhex("a902 8500 a901 8501 40")
        self.check(image=bad, fail=(2, "Certificate"))

    def test_profile(self):
        prg = gated_game()[16:16+16384]
        for image, reason in [
            (b"bad", "Image"), (ines(prg, mapper=1), "Mapper"),
            (nes2(prg, timing=1), "Region"), (nes2(prg, timing=3), "Region"),
            (nes2(prg, submapper=1), "Profile"),
            (nes2(prg, trainer=bytes(512), prg_ram_shift=7, chr_ram_shift=7), "Profile"),
            (nes2(prg[:8192], prg_exp=(13, 0), chr_ram_shift=7), "Profile"),
        ]:
            self.check(image=image, fail=(1, reason))

    def test_ambiguous_header(self):
        for j, v in [(7, 1), (7, 4), (12, 0x41), (15, 0xff)]:
            image = bytearray(gated_game())
            image[j] = v
            self.check(image=image, fail=(1, "Profile"))

    def test_both_prg_sizes(self):
        p = gated_game()[16:16+16384]
        image = nes2(2 * p, chr_data=bytes(8192))
        h, _ = self.check(gated_cert(size=32768), image=image)
        self.assertEqual((h["prg_len"], h["prg_sha256"], h["equal"]),
                         ("32768", hashlib.sha256(2 * p).hexdigest(), "true"))
        self.check(gated_cert(size=16384), image=image, fail=(2, "Certificate"))
        # Unused CHR bytes and the header are not inputs to the hash.
        h2, _ = self.check(gated_cert(size=32768), image=ines(2 * p))
        self.assertEqual(h, h2)

    def test_literal_file_names(self):
        # Keep the old two-argument mode available for all ROM names.
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "bound").write_bytes(gated_cert())
            for name in ("witness", "bracket"):
                (Path(tmp) / name).write_bytes(gated_game())
                for extra in ([], ["--expect-bound", "2"], ["--expect-clock", "from-start",
                                                          "--expect-flags", "3", "--expect-dmc-silent", "1"]):
                    args = [Path(LIFTCHECK).resolve(), name, "bound", *extra]
                    p = subprocess.run(args, cwd=tmp, capture_output=True, text=True, timeout=30)
                    self.assertEqual(p.returncode, 0, p.stderr)
                    self.assertEqual(p.stdout.strip(), expected_lower())
