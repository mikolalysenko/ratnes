"""`run`, `pipe`, `serve` and `search` play the same inputs on the same console."""
import hashlib
import os
import subprocess
import tempfile
import unittest

from harness import RATNES, ratnes
from test_board_exp_onebus import image, vt_program
from test_host import make_rnm, parse_peeks, two_reads_rom
from test_pipe import PipeSession, pad_color_rom, parse_run_hash
from test_serve import sc


def frame_lines(path):
    with open(path, encoding="utf-8") as f:
        return [line.split() for line in f if line.startswith("f ")]


class Case(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)

    def write(self, name, data):
        path = os.path.join(self.dir.name, name)
        with open(path, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode())
        return path

    def pipe(self, rom, *args):
        s = PipeSession(rom, args)
        self.addCleanup(s.close)
        return s

    def serve(self, rom, movie_out=None):
        c = sc.ServeClient(RATNES, rom, movie_out=movie_out)
        self.addCleanup(c.close)
        return c


class Branches(Case):
    """A saved state brings back the inputs that led to it, and the place in the sound."""

    def test_serve_writes_the_inputs_of_the_slot_that_was_loaded(self):
        rom = self.write("color.nes", pad_color_rom())
        out = os.path.join(self.dir.name, "slots.rnm")
        for between in (True, False):
            with self.subTest(other_branch_as_long=between):
                c = self.serve(rom, out)
                for _ in range(4):
                    c.step(0, 0)
                c.save(0)
                want = hashlib.sha256(c.step(sc.BTN_A, 0).video).hexdigest()
                c.save(1)
                c.load(0)
                if between:
                    c.step(sc.BTN_B, 0)
                c.load(1)
                c.quit()
                self.assertEqual(c.wait(), 0)
                self.assertEqual([f[2] for f in frame_lines(out)], ["........"] * 4 + [".......A"])
                run = ratnes("run", rom, "--movie", out, "--hash")
                self.assertEqual(run.returncode, 0, run.stderr)
                self.assertEqual(parse_run_hash(run.stdout)[2], want)

    def test_serve_gives_the_same_sound_after_the_same_slot(self):
        c = self.serve(self.write("color.nes", pad_color_rom()))
        # A frame isn't a whole number of samples: how many come out of one depends on where the sound stood. After
        # some numbers of frames it stands almost where it was, so several are tried, none at all among them.
        for more in range(4):
            c.save(0)
            first = c.step(0, 0)
            for _ in range(more):
                c.step(0, 0)
            c.load(0)
            again = c.step(0, 0)
            self.assertEqual(len(first.audio), len(again.audio), more)
            self.assertEqual((first.total_cycles, first.audio, first.video), (again.total_cycles, again.audio, again.video), more)

    def test_pipe_records_the_way_to_the_state_that_was_loaded(self):
        rom = self.write("color.nes", pad_color_rom())
        out = os.path.join(self.dir.name, "pipe.rnm")
        one, two = (os.path.join(self.dir.name, n) for n in ("one.state", "two.state"))
        s = self.pipe(rom, "--record", out)
        s.step()
        self.assertTrue(s.cmd(f"save {one}").startswith("ok saved"))
        s.step(0x01)
        self.assertTrue(s.cmd(f"save {two}").startswith("ok saved"))
        self.assertTrue(s.cmd(f"load {one}").startswith("ok loaded 1 "))
        s.step(0x02)
        self.assertTrue(s.cmd(f"load {two}").startswith("ok loaded 2 "))
        s.step(0x80)
        want = s.cmd("hash").split()[-1]
        self.assertEqual(s.quit(), "ok bye")
        self.assertEqual([f[2] for f in frame_lines(out)], ["........", ".......A", "R......."])
        run = ratnes("run", rom, "--movie", out, "--hash")
        self.assertEqual(parse_run_hash(run.stdout)[2], want)

        # Nobody knows how the console came to a state of another session.
        s = self.pipe(rom, "--record", out)
        self.assertTrue(s.cmd(f"load {two}").startswith("err while recording"))
        self.assertEqual(s.cmd("ppu").split()[4], "0")
        s = self.pipe(rom)
        self.assertTrue(s.cmd(f"load {two}").startswith("ok loaded 2 "))

    def test_pipe_gives_the_same_sound_after_the_same_state(self):
        s = self.pipe(self.write("color.nes", pad_color_rom()))
        state = os.path.join(self.dir.name, "s.state")
        s.step()
        s.cmd(f"save {state}")
        runs = []
        for steps in (1, 2, 3):
            s.cmd(f"load {state}")
            runs.append([s.step() for _ in range(3)])
            for _ in range(steps):
                s.step()
        self.assertEqual(runs[0], runs[1])
        self.assertEqual(runs[0], runs[2])


class Events(Case):
    """Inputs that change within a frame: docs/movie-format.md."""

    def movie(self, rom, frames, events):
        return self.write("m.rnm", make_rnm(rom, frames, events=events))

    def test_pipe_changes_the_pads_at_the_cycle(self):
        data = two_reads_rom()
        rom = self.write("two.nes", data)
        # The program reads $4016 in cycles 20 and 37.
        for cycle in (20, 21, 37, 38):
            events = [f"e {cycle} . .......A ........"]
            for frames in (["f . ........ -"], []):
                with self.subTest(cycle=cycle, frames=len(frames)):
                    movie = self.movie(data, frames, events)
                    s = self.pipe(rom, "--movie", movie)
                    s.step_movie()
                    got = tuple(int(s.cmd(f"peek 000{i}").split()[-1], 16) & 1 for i in (0, 1))
                    self.assertEqual(got, (int(cycle <= 20), int(cycle <= 37)))
                    self.assertEqual(s.cmd("step_movie"), "err end of movie")

    def test_pipe_and_run_agree_over_many_frames(self):
        data = pad_color_rom()
        rom = self.write("color.nes", data)
        frames = ["f . ........ -", "f . .......A -", "f p ......B. -", "f . ........ -", "f . R....... -", "f r ........ -"]
        frames += ["f . ........ -"] * 4
        events = ["e 30000 . ....T... ........", "e 30001 . .L...... ........", "e 95000 r .L...... ........",
                  "e 95002 . ........ ........", "e 160000 p ..D..... ........", "e 160000 . ...U.... ........"]
        movie = self.movie(data, frames, events)
        for length in range(1, len(frames) + 1):
            run = ratnes("run", rom, "--movie", movie, "--frames", length, "--hash", "--peek", "0000,0001")
            self.assertEqual(run.returncode, 0, run.stderr)
            peeks = parse_peeks(run.stdout)
            stepped, skipped = self.pipe(rom, "--movie", movie), self.pipe(rom, "--movie", movie)
            for _ in range(length):
                stepped.step_movie()
            self.assertEqual(skipped.cmd(f"skip_movie {length}").split()[:4], ["ok", "skipped", str(length), str(length)])
            for s in (stepped, skipped):
                self.assertEqual(s.cmd("hash").split()[-1], parse_run_hash(run.stdout)[2], length)
                self.assertEqual(s.cmd("peek 0000 2").split()[-1], "%02X%02X" % (peeks["0000"], peeks["0001"]))

    def test_pipe_and_run_have_the_same_sound(self):
        data = pad_color_rom()
        rom = self.write("color.nes", data)
        movie = self.movie(data, ["f . ........ -"] * 2 + ["f p ........ -"] + ["f . ........ -"] * 3,
                           ["e 40000 p ........ ........"])
        wav = os.path.join(self.dir.name, "run.wav")
        run = ratnes("run", rom, "--movie", movie, "--wav", wav)
        self.assertEqual(run.returncode, 0, run.stderr)
        with open(wav, "rb") as f:
            want = f.read()[44:]
        s = self.pipe(rom, "--movie", movie)
        self.assertEqual(b"".join(s.step_movie()[3] for _ in range(6)), want)

    def test_pipe_cannot_record_them(self):
        data = two_reads_rom()
        movie = self.movie(data, ["f . ........ -"], ["e 21 . .......A ........"])
        done = ratnes("pipe", self.write("two.nes", data), "--movie", movie, "--record",
                      os.path.join(self.dir.name, "out.rnm"))
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(b"e lines", done.stderr)


class Refusals(Case):
    def test_pipe_plays_no_movie_that_run_refuses(self):
        data = pad_color_rom()
        rom = self.write("color.nes", data)
        plain = make_rnm(data, ["f . ........ -"])
        cases = {
            "savestate": make_rnm(data, ["f . ........ -"], extra_headers=["savestate abcdef"]),
            "RAMInitOption": make_rnm(data, ["f . ........ -"], extra_headers=["extra RAMInitOption 1"]),
            "fds": make_rnm(data, ["f . ........ -"], extra_headers=["fds 1"]),
            "FDS disk insert": make_rnm(data, ["f +04 ........ -"]),
            "VS coin": make_rnm(data, ["f +10 ........ -"]),
            "powerpad": plain.replace(b"port0 gamepad", b"port0 powerpad").replace(b"f . ........ -", b"fraw 0 - - -"),
        }
        for what, movie in cases.items():
            with self.subTest(what):
                path = self.write("m.rnm", movie)
                run, pipe = (ratnes(command, rom, "--movie", path) for command in ("run", "pipe"))
                self.assertNotEqual(run.returncode, 0)
                self.assertNotEqual(pipe.returncode, 0, pipe.stdout)
                self.assertIn(what.encode(), run.stderr)
                self.assertEqual(run.stderr, pipe.stderr)


class Skipping(Case):
    def test_the_frame_after_a_skip_is_the_one_after_as_many_steps(self):
        data = pad_color_rom()
        rom = self.write("color.nes", data)
        pads = ["........", ".......A", "R.......", "....T..."]
        movie = self.write("m.rnm", make_rnm(data, [f"f {'p' if i == 5 else '.'} {pads[i % 4]} -" for i in range(12)]))
        for count in (1, 4, 7, 11):
            a, b = self.pipe(rom, "--movie", movie), self.pipe(rom, "--movie", movie)
            for _ in range(count):
                a.step_movie()
            self.assertEqual(b.cmd(f"skip_movie {count}").split()[2:4], [str(count)] * 2)
            self.assertEqual(a.cmd("hash"), b.cmd("hash"), count)
            self.assertEqual(a.step_movie(), b.step_movie(), count)
            self.assertEqual(a.cmd("movie"), b.cmd("movie"))

    def test_it_stops_at_the_end(self):
        data = pad_color_rom()
        rom = self.write("color.nes", data)
        movie = self.write("m.rnm", make_rnm(data, ["f . ........ -"] * 5))
        s = self.pipe(rom, "--movie", movie)
        self.assertEqual(s.cmd("skip_movie 0").split()[:4], ["ok", "skipped", "0", "0"])
        self.assertEqual(s.cmd("skip_movie 99").split()[:5], ["ok", "skipped", "5", "5", "5"])
        stepped = self.pipe(rom, "--movie", movie)
        for _ in range(5):
            stepped.step_movie()
        self.assertEqual(s.cmd("hash"), stepped.cmd("hash"))
        self.assertEqual(s.cmd("skip_movie 1"), "err end of movie")
        self.assertEqual(s.cmd("skip_movie x"), "err invalid frame count")
        self.assertEqual(self.pipe(rom).cmd("skip_movie 1"), "err no movie loaded")


class OneBus(Case):
    """Consoles whose PPU reads the PRG ROM: the image has no CHR ROM of its own."""

    def setUp(self):
        super().setUp()
        self.image = image(256, 0, vt_program(), b"")
        self.rom = self.write("vt.nes", self.image)
        self.out = os.path.join(self.dir.name, "vt.rnm")

    def replays(self):
        run = ratnes("run", self.rom, "--movie", self.out, "--peek", "0010")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(parse_peeks(run.stdout)["0010"], 0x57)

    def test_a_recording_is_of_the_image(self):
        done = ratnes("run", self.rom, "--frames", 8, "--record", self.out)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.replays()
        os.unlink(self.out)
        s = self.pipe(self.rom, "--record", self.out)
        s.cmd("step_n 8 00 00")
        s.quit()
        self.replays()
        os.unlink(self.out)
        c = self.serve(self.rom, self.out)
        for _ in range(8):
            c.step(0, 0)
        c.quit()
        self.assertEqual(c.wait(), 0)
        self.replays()

    def test_search_refuses_them(self):
        self.write("n.rnm", make_rnm(self.image, ["f . ........ -"] * 8))
        for more in ((), ("--hold", 2)):
            done = ratnes("search", self.rom, "--start-movie", os.path.join(self.dir.name, "n.rnm"), "--start-frames", 8,
                          "--buttons", "-", "--goal", "eq:0010:57", "--max-depth", 0, *more)
            self.assertNotEqual(done.returncode, 0)
            self.assertIn(b"one bus", done.stderr)

    def test_beam_replays_with_one_bus(self):
        path = self.write("start.rnm", make_rnm(self.image, ["f . ........ -"]))
        done = ratnes("search", self.rom, "--start-movie", path, "--start-frames", 0,
                      "--buttons", "-,R,L,D,U,B,RB,LB,UB,DB,A,RA,LA,UA,DA,AB",
                      "--goal", "eq:0010:57", "--max-depth", 8, "--beam", 8,
                      "--score", "0010", "--threads", 2, "--write-movie", self.out)
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        self.assertIn(b"found depth", done.stdout)
        self.assertNotIn(b"Every sequence", done.stdout)
        self.replays()

    def test_opening_refuses_them(self):
        """Its checked model has another board here, for which it would state a bound that this console breaks."""
        done = ratnes("run", self.rom, "--frames", 8, "--cycles", 200_000, "--peek", "0010")
        self.assertEqual(parse_peeks(done.stdout)["0010"], 0x57)
        done = ratnes("opening", self.rom, "--goal", "eq:0010:57", "--cycles", 300_000)
        self.assertNotEqual(done.returncode, 0, done.stdout)
        self.assertIn(b"one bus", done.stderr)


if __name__ == "__main__":
    unittest.main()
