"""Check a winning prefix directly from an image and either pad pairs or a native RNM."""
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
from tools.liftcheck.pack import pack


# Both ports in high strobe, one byte per A button in RAM.
READ = "a901 8d1640 ad1640 2901 8510 ad1740 2901 8511 4c0080"


def program(code=READ):
    body = bytes.fromhex(code)
    prg = bytearray(16384)
    prg[:len(body)] = body
    prg[-6:] = bytes.fromhex("0080 0080 0080")
    return prg


def gated_game(n=2):
    # Let PPU warm-up finish before enabling NMI. CLV normalizes
    # the remaining V bit from the two status reads. The two calls
    # to the counter can then run in consecutive paid frames.
    rom = bytearray(lift.controller_rom(n=n))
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


def affine_cert(n, *, bound=None, debit=0, wait=True, silent=True, goals=((1, 1, 255),)):
    """Four rows independent of n. Once started, price the remaining increments."""
    from tests.test_liftcheck_pot import WORD_8BIT, pack_cert_v2, pot_const, pot_up

    assert 2 <= n <= 255
    low, lt = lift.build_pad0_bit_dag(start_targets=[2, 3], no_start_targets=[1, 2])
    high, ht = lift.build_pad0_bit_dag(start_targets=[2, 3], no_start_targets=[2, 3])
    nodes = list(low)
    for tag, bit, width, a, b in high:
        if tag == lift.INPUT_SPLIT:
            nodes.append((tag, bit, width, a + len(low), b + len(low)))
        else:
            nodes.append((tag, bit, width, a + len(lt), b))
    active = lift.nmi_entry_member(h=0, count_val=0, targets=[], started=lift.TB_TRUE,
                                   input_root=len(low), idle_pc=0x8014)
    # The watched byte is a range. Requiring a fixed value here
    # would lose the induction step after the first increment.
    active["ram"] = [entry for entry in active["ram"] if entry[0] != 0]
    members = [
        lift.power_on_member(h=n, targets=[1, 2], started=lift.TB_FALSE),
        lift.nmi_entry_member(h=n, count_val=0, targets=[], started=lift.TB_FALSE,
                              input_root=0, idle_pc=0x8014),
        active,
        lift.all_states_member(),
    ]
    # One frame has already been paid on the first Start. After
    # n-2 increments the following tick discharges the last unit.
    price = pot_up(0, WORD_8BIT, 0, n - 2, n - 1 + debit, 1)
    return pack_cert_v2(n if bound is None else bound, goals, members,
                        [pot_const(), pot_const(), price, pot_const()],
                        wait_for_start=wait, require_dmc_silent=silent, max_nodes=16384,
                        input_nodes=nodes, extra_targets=lt + ht)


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
                         ("0", "none", "0", "27393"))

    def test_third_comparison_is_simultaneous(self):
        self.rom.write_bytes(gated_game())
        film = bytes(10) + bytes([8, 0]) * 3
        pair = (1, 1, 3, 0)
        triple = pair + ("--also", 0, 3)
        early = self.run_check(film, pair)
        self.assertEqual(early["billed"], "2")
        self.assertNotIn("ram[0]", early)
        self.run_check(film[:-2], triple, rejection="NoMatch")
        r = self.run_check(film, triple, config=(0, 238, 255, 1))
        self.assertEqual((r["billed"], r["frames"], r["ram[0]"]), ("3", "8", "3"))
        # The third test held one frame before the first two became true.
        self.run_check(film, pair + ("--also", 0, 1), rejection="NoMatch")
        for third in ((2048, 1), (0, 256)):
            self.run_check(film, pair + ("--also", *third), rejection="expected 0 through")
        self.run_check(film, pair + ("--other", 0, 3), rejection="expected --also")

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
            # Mapper zero also names NROM-368. The lifted address
            # map omits its extension, regardless of header format.
            (ines(program() * 3, chr_data=bytes(8192)), "Mapper"),
            (nes2(program() * 3, chr_data=bytes(8192)), "Mapper"),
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
                         ("7", "5", "2", "206077"))
        p = lift.run_liftcheck(image, gated_cert())
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), expected_lower())
        p = lift.run_liftcheck(image, gated_cert(bound=3))
        self.assertNotEqual(p.returncode, 0)
        self.assertIn("not covered", p.stderr)


class BracketTests(unittest.TestCase):
    film = bytes(10) + bytes([8, 0, 8, 0])

    def check(self, cert=None, film=None, goal=(0, 2, 1, 1), config=(), image=None, fail=None, pages=None):
        with tempfile.TemporaryDirectory() as tmp:
            rom = Path(tmp) / "one.nes"
            blob = Path(tmp) / "lower.rlft"
            pads = Path(tmp) / "upper.raw"
            rom.write_bytes(gated_game() if image is None else image)
            blob.write_bytes(gated_cert() if cert is None else cert)
            pads.write_bytes(self.film if film is None else film)
            args = [LIFTCHECK, "bracket", rom, blob, pads, *map(str, goal), *map(str, config)]
            if pages is not None:
                blocks = Path(tmp) / "pages.rblk"
                blocks.write_bytes(pages)
                args.extend(["--blocks", blocks])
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

    def test_cut_goal_and_full_movie(self):
        target = (1, 1, 3, 0, "--also", 0, 3)
        # The original lower proof names just the first comparison.
        # Neither the shorter movie nor the wrong third byte can win.
        meta, pages = pack(gated_cert())
        for cert, blocks in ((gated_cert(), None), (meta, pages), (affine_cert(2), None)):
            with self.subTest(packed=blocks is not None, size=len(cert)):
                self.check(cert, pages=blocks, goal=target, fail=(3, "NoMatch"))
                h, r = self.check(cert, pages=blocks, goal=target, film=self.film + bytes([8, 0]))
                self.assertEqual((h["lower"], h["upper"], r["ram[0]"]), ("2", "3", "3"))
        # A record implied only by the third comparison must be recognized.
        full = target[:-1] + (2,)
        # RLFT requires increasing address order, independent of CLI order.
        unordered = [(0, 2, 255), (3, 0, 255), (1, 1, 255)]
        self.check(gated_cert(unordered), goal=full, fail=(2, "Certificate"))
        for goals in ([(0, 2, 255)], [(0, 2, 2)], sorted(unordered)):
            with self.subTest(goals=goals):
                h, r = self.check(gated_cert(goals), goal=full)
                self.assertEqual((h["equal"], r["ram[0]"]), ("true", "2"))
        self.check(gated_cert([(0, 2, 255)]), goal=target, fail=(4, "Goal"))
        self.check(goal=target[:-2] + (2048, 0), fail=(1, "expected 0 through"))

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

    def test_packed_pair(self):
        meta, pages = pack(gated_cert())
        for cfg in ((), (1, 42, 33, 0)):
            self.assertEqual(tuple(self.check(config=cfg)),
                             tuple(self.check(meta, config=cfg, pages=pages)))
        for bad in (b"", pages[:-1], b"!" + pages[1:]):
            self.check(meta, pages=bad, fail=(2, "Certificate"))
        self.check(meta, pages=pages, goal=(0, 2, 1, 0), fail=(4, "Goal"))
        self.check(meta, pages=pages, film=bytes(16), fail=(3, "NoMatch"))
        self.check(affine_cert(2), pages=pages, fail=(2, "Certificate"))
        for cert, reason in ((gated_cert(bound=3), "Certificate"),
                             (gated_cert(silent=False), "Flags"),
                             (gated_cert(wait=False), "Flags")):
            other, blocks = pack(cert)
            self.check(other, pages=blocks, fail=(2, reason))

    def test_affine_counter(self):
        # One interval covers all live counter values. The upper
        # bound is checked on the console, including the free wait.
        sizes = set()
        for n in (2, 5, 40):
            with self.subTest(n=n):
                blob = affine_cert(n)
                sizes.add(len(blob))
                h, r = self.check(blob, film=bytes(10) + bytes([8, 0]) * n,
                                  goal=(0, n, 1, 1), image=gated_game(n))
                self.assertEqual((h["lower"], h["upper"], h["equal"]), (str(n), str(n), "true"))
                self.assertEqual((r["start"], r["billed"], r["ram[0]"]), ("5", str(n), str(n)))
        self.assertEqual(len(sizes), 1)

    def test_affine_terms_are_checked(self):
        good = affine_cert(2)
        for blob in (good[:-1], good + b"\0", good[:-64], affine_cert(2, bound=3),
                     affine_cert(2, debit=-1)):
            self.check(blob, fail=(2, "Certificate"))
        for blob in (affine_cert(2, silent=False), affine_cert(2, wait=False)):
            self.check(blob, fail=(2, "Flags"))
        self.check(good, goal=(0, 2, 1, 0), fail=(4, "Goal"))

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


class CycleTests(unittest.TestCase):
    header = ("rnm 1\nregion ntsc\npower-on.ram fill:00\npower-on.alignment 0\n"
              "port0 gamepad\nport1 gamepad\nport2 none\n")
    wait = "f . ........ ........\n"
    both = "f . .......A .......A\n"

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.rom = Path(d.name) / "inputs.nes"
        self.rom.write_bytes(ines(program()))
        self.movie = Path(d.name) / "input.rnm"
        self.cert = Path(d.name) / "file.rlft"

    def check(self, body, target=(16, 1, 17, 1), *, fail=None, cert=None, header=None, pages=None):
        self.movie.write_text((self.header if header is None else header) + body, encoding="utf-8")
        if cert is not None:
            self.cert.write_bytes(cert)
            args = ["bracket", self.rom, self.cert]
        else:
            args = ["witness", self.rom]
        opts = []
        if pages is not None:
            blocks = self.cert.with_suffix(".rblk")
            blocks.write_bytes(pages)
            opts = ["--blocks", blocks]
        p = subprocess.run([LIFTCHECK, *args, self.movie, *map(str, target), *opts, "--cycles"],
                           capture_output=True, text=True, timeout=30)
        if fail is not None:
            self.assertEqual(p.returncode, fail[0], (p.stdout, p.stderr))
            self.assertIn(fail[1], p.stderr)
            self.assertEqual(p.stdout, "")
            return
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stderr, "")
        lines = p.stdout.splitlines()
        self.assertEqual(len(lines), 1 + int(cert is not None))
        self.assertTrue(lines[-1].startswith("witness "), p.stdout)
        r = dict(s.split("=") for s in lines[-1].split()[1:])
        self.assertEqual(r["source"], "rnm-cycles")

        # Independent CLI playback must hit the same frame ends and charge
        # Start using the inputs that actually drove a cycle.
        a, x, b, y = target[:4]
        addrs = f"{a:04X},{b:04X}"
        if len(target) > 4:
            flag, third, value = target[4:]
            self.assertEqual(flag, "--also")
            addrs += f",{third:04X}"
        replay = ("run", self.rom, "--movie", self.movie, "--frames", r["frames"],
                  "--hash-every", 1, "--peek", addrs)
        run = ratnes(*replay, "--split", "first=press-any:T")
        if r["start"] == "none":
            # run requires all requested splits to occur. Assert that
            # exact failure before replaying without a required press.
            self.assertEqual(run.returncode, 1)
            self.assertEqual(run.stderr, b"ratnes: split 'first' did not occur during the run\n")
            self.assertNotIn(b"split first ", run.stdout)
            run = ratnes(*replay)
        self.assertEqual(run.returncode, 0, run.stderr)
        times = re.findall(rb"^hash frame=\d+ cycles=(\d+)", run.stdout, re.M)
        self.assertEqual(len(times), int(r["frames"]))
        self.assertEqual(r["cycles_mod64"], times[-1].decode())
        self.assertIn(f"peek {a:04X}={x:02X}".encode(), run.stdout)
        self.assertIn(f"peek {b:04X}={y:02X}".encode(), run.stdout)
        if len(target) > 4:
            self.assertIn(f"peek {third:04X}={value:02X}".encode(), run.stdout)
            self.assertEqual(r[f"ram[{third}]"], str(value))
        start = re.search(rb"^split first at=start frame=(\d+)", run.stdout, re.M)
        self.assertEqual(r["start"], start[1].decode() if start else "none")
        if cert is None:
            return r
        self.assertTrue(lines[0].startswith("bracket "), p.stdout)
        return r, dict(s.split("=") for s in lines[0].split()[1:])

    def test_three_cycle_movie_tests(self):
        self.rom.write_bytes(gated_game())
        step = "f . ....T... ........\n"
        film = self.wait * 5 + step * 2
        triple = (1, 1, 3, 0, "--also", 0, 3)
        self.check(film, triple, fail=(3, "NoMatch"))
        self.assertEqual(self.check(film + step, triple)["billed"], "3")
        meta, pages = pack(gated_cert())
        self.check(film, triple, cert=meta, pages=pages, fail=(3, "NoMatch"))
        r, h = self.check(film + step, triple, cert=meta, pages=pages)
        self.assertEqual((h["lower"], h["upper"], r["billed"]), ("2", "3", "3"))
        r, h = self.check(film, triple[:-1] + (2,), cert=gated_cert([(0, 2, 255)]))
        self.assertEqual((h["equal"], r["billed"]), ("true", "2"))

    def test_simultaneous_and_frame_precedence(self):
        # Overwritten Start never drives a cycle, either at boot or
        # just as a new frame supplies its own controls.
        r = self.check(self.wait + "e 0 . ....T... ........\ne 0 . .......A .......A\n")
        self.assertEqual((r["last"], r["start"], r["billed"]), ("0", "none", "0"))
        r = self.check(self.wait + "f . ....T... ........\n"
                       "e 27393 . ........ ....T...\ne 27393 . .......A .......A\n")
        self.assertEqual((r["last"], r["start"], r["billed"]), ("1", "none", "0"))
        self.check(self.both + "e 0 . ........ ........\n", fail=(3, "NoMatch"))

    def test_pulse_on_either_pad(self):
        for pads in ("....T... ........", "........ ....T..."):
            with self.subTest(pads=pads):
                for t in (1, 27392, 27393):
                    changes = f"e {t} . {pads}\ne {t+1} . ........ ........\n"
                    r = self.check(self.wait * 2 + self.both + changes)
                    first = int(t >= 27393)
                    self.assertEqual((r["frames"], r["start"], r["billed"]),
                                     ("3", str(first), str(3 - first)))
        # A transient mid-frame hit gives no victory. With a finite
        # frame list, an event just past the end cannot rescue it.
        self.check(self.both + "e 22000 . ........ ........\ne 27393 . .......A .......A\n",
                   fail=(3, "NoMatch"))

    def test_pure_event_duration_and_hold(self):
        down = "e 0 . .......A .......A\n"
        self.check("", fail=(3, "NoMatch"))
        self.check(down + "e 27391 . .......A .......A\n", fail=(3, "NoMatch"))
        r = self.check(down + "e 27392 . .......A .......A\n")
        self.assertEqual((r["last"], r["cycles_mod64"]), ("0", "27393"))
        # This program delays its first poll until frame 1.
        delay = "a220 a000 88 d0fd ca d0f8"
        jump = f"4c{len(bytes.fromhex(delay)):02x}80"
        self.rom.write_bytes(ines(program(delay + READ[:-6] + jump)))
        held = down + "e 58000 . ........ ........\n"
        self.assertEqual(self.check(held)["last"], "1")
        self.check(self.wait * 2 + held, fail=(3, "NoMatch"))

    def test_paired_movie(self):
        self.rom.write_bytes(gated_game())
        game = self.wait * 5 + "f . ....T... ........\n" * 2
        r, h = self.check(game, (0, 2, 1, 1), cert=gated_cert())
        self.assertEqual((h["lower"], h["upper"], h["equal"]), ("2", "2", "true"))
        self.assertEqual((r["start"], r["frames"], r["cycles_mod64"]), ("5", "7", "206077"))
        # A one-cycle press during the free opening makes the bill
        # larger, even though this program never reads the second pad.
        pulse = "e 27 . ........ ....T...\ne 28 . ........ ........\n"
        r, h = self.check(game + pulse, (0, 2, 1, 1), cert=gated_cert())
        self.assertEqual((h["lower"], h["upper"], h["equal"]), ("2", "7", "false"))
        self.assertEqual((r["start"], r["last"]), ("0", "6"))
        self.check(game, (0, 2, 1, 0), cert=gated_cert(), fail=(4, "Goal"))
        self.check(game, (0, 2, 1, 1), cert=gated_cert(bound=3), fail=(2, "Certificate"))

    def test_packed_paired_movie(self):
        self.rom.write_bytes(gated_game())
        game = self.wait * 5 + "f . ....T... ........\n" * 2
        goal = (0, 2, 1, 1)
        meta, pages = pack(gated_cert())
        self.assertEqual(self.check(game, goal, cert=gated_cert()),
                         self.check(game, goal, cert=meta, pages=pages))
        self.check(game, goal, cert=meta, pages=pages[:-1], fail=(2, "Certificate"))
        self.check(game, goal, cert=meta, pages=b"", fail=(2, "Certificate"))
        self.check(game, goal, pages=pages, fail=(1, "usage"))
        self.check(game, (0, 2, 1, 0), cert=meta, pages=pages, fail=(4, "Goal"))

    def test_affine_paired_movie(self):
        self.rom.write_bytes(gated_game(5))
        game = self.wait * 5 + "f . ....T... ........\n" * 5
        r, h = self.check(game, (0, 5, 1, 1), cert=affine_cert(5))
        self.assertEqual((h["lower"], h["upper"], h["equal"]), ("5", "5", "true"))
        self.assertEqual((r["start"], r["billed"], r["ram[0]"]), ("5", "5", "5"))
        self.check(game, (0, 5, 1, 1), cert=affine_cert(5, bound=6), fail=(2, "Certificate"))

    def test_power_on_palette(self):
        zero = self.header + "power-on.palette zero\n"
        preset = self.header + "power-on.palette blargg-nes\n"
        self.check(self.both, header=zero)
        self.check(self.both, header=preset, fail=(1, "Profile"))
        self.rom.write_bytes(gated_game())
        game = self.wait * 5 + "f . ....T... ........\n" * 2
        self.check(game, (0, 2, 1, 1), cert=gated_cert(), header=zero)
        self.check(game, (0, 2, 1, 1), cert=gated_cert(), header=preset, fail=(1, "Profile"))

    def test_power_on_clock_phase(self):
        # The witness boots at the default clock phase, so it refuses a movie
        # recorded at another one and accepts both keys written as 0.
        zero = self.header + "power-on.get-first 0\npower-on.dot-offset 0\n"
        self.check(self.both, header=zero)
        moved = ("power-on.get-first 1\n", "power-on.dot-offset 2\n")
        for key in moved:
            with self.subTest(key=key):
                self.check(self.both, header=self.header + key, fail=(1, "Profile"))
        self.rom.write_bytes(gated_game())
        game = self.wait * 5 + "f . ....T... ........\n" * 2
        self.check(game, (0, 2, 1, 1), cert=gated_cert(), header=zero)
        for key in moved:
            with self.subTest(key=key, cert=True):
                self.check(game, (0, 2, 1, 1), cert=gated_cert(), header=self.header + key,
                           fail=(1, "Profile"))

    def test_reject_commands_and_wrong_movie(self):
        for flag in ("r", "p", "rp"):
            for cmd in (f"f {flag} ........ ........\n", f"e 11 {flag} ........ ........\n"):
                with self.subTest(cmd=cmd):
                    self.check(self.both + cmd, fail=(1, "Command"))
        self.check(self.both + "e 9 . ........ ........\ne 3 . ........ ........\n",
                   fail=(1, "invalid RNM"))
        self.check(self.both, header=self.header.replace("ntsc", "pal"), fail=(1, "Profile"))
        self.check(self.both, header=self.header.replace("fill:00", "fill:01"), fail=(1, "Profile"))
        self.check(self.both, header=self.header + "rom-sha256 " + "a" * 64 + "\n",
                   fail=(1, "SHA-256 mismatch"))
        self.check(self.both, header=self.header + "rom-md5 " + "b" * 32 + "\n",
                   fail=(1, "MD5 mismatch"))
        self.check("f . .......A -\ne 0 . .......A .......A\n",
                   header=self.header.replace("port1 gamepad", "port1 none"),
                   fail=(1, "unplugged"))
        self.rom.write_bytes(ines(program("02")))
        self.check(self.both, fail=(5, "Unchecked"))
