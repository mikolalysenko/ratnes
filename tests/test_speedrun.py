"""Tests for tools/speedrun, which judges speedruns with `ratnes` (docs/speedrun.md).

The runs are of synthetic ROMs. Where the tool states a number, the test gets it
from `ratnes run` by another way, or from the program and the movie it wrote.
Some tests put a false `ratnes` in front of the real one, to see what the tool
makes of an executable that fails.
"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction

from harness import RATNES, ines, ratnes
from test_host import make_rnm
from test_pin_clock import _build_rom, _emit_exact_delay, _parse_peeks
from test_timing import build_counter_rom

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "speedrun")
sys.path.append(os.path.join(ROOT, "tools"))

from speedrun import category as categories  # noqa: E402
from speedrun import claims, movies, regions, verdict  # noqa: E402

BLANK = "........"
START = "....T..."
A = ".......A"

# The counter ROM's NMI counts in $02 the frames on which A is held (tests/test_timing.py).
SPLITS = {"start": "press-any:T", "first": "ram:ge:0002:01", "end": "ram:ge:0002:03"}


def pads(count, held):
    """Controller 1 on `count` frames, blank but for the frames in `held`."""
    return [held.get(k, BLANK) for k in range(count)]


# Start on frame 4, and A on frames 8, 9 and 11: $02 is 3 at the end of frame 11.
RUN = pads(20, {4: START, 8: A, 9: A, 11: A})
# From the start of frame 4 to the end of frame 11.
RUN_FRAMES = 8


class Speedrun(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = folder.name

    def save(self, name, data):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as f:
            f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
        return path

    def rom(self, data=None, name="game.nes"):
        self.rom_bytes = data or build_counter_rom()
        return self.save(name, self.rom_bytes)

    def movie(self, pad1, name="run.rnm", rom=None, **kwargs):
        frames = [f if f.startswith("f") else "f . %s -" % f for f in pad1]
        return self.save(name, make_rnm(rom or self.rom_bytes, frames, **kwargs))

    def category(self, name="category.json", **changes):
        data = {
            "name": "Counter, three presses",
            "region": "ntsc",
            "rom-sha256": [hashlib.sha256(self.rom_bytes).hexdigest()],
            "splits": SPLITS,
            "interval": "start..end",
        }
        for key, value in changes.items():
            data[key.replace("_", "-")] = value
        return self.save(name, json.dumps({k: v for k, v in data.items() if v is not None}))

    def false_ratnes(self, body, name="false-ratnes"):
        """An executable that runs `body` with `args`, and `real(args)` to hand over to the real one."""
        path = self.save(name, "\n".join([
            "#!%s" % sys.executable,
            "import os, subprocess, sys",
            "args = sys.argv[1:]",
            "def real(args):",
            "    done = subprocess.run([%r] + args, stdout=-1, stderr=-1)" % os.path.abspath(RATNES),
            "    return done.returncode, done.stdout.decode(), done.stderr.decode()",
            "def leave(code, out='', err=''):",
            "    sys.stdout.write(out)",
            "    sys.stderr.write(err)",
            "    sys.stdout.flush()",
            "    sys.stderr.flush()",
            "    os._exit(code)",
            body,
            "leave(*real(args))",
        ]) + "\n")
        os.chmod(path, 0o755)
        return path

    def tool(self, *args, executable=RATNES):
        """The exit code, the output and stderr of `python3 tools/speedrun ...`."""
        env = dict(os.environ, RATNES=os.path.abspath(executable), PYTHONDONTWRITEBYTECODE="1")
        done = subprocess.run([sys.executable, TOOL] + [str(arg) for arg in args], env=env, timeout=600,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8")

    def judged(self, *args, **kwargs):
        """The exit code of a command and its JSON."""
        code, out, err = self.tool(*args, "--json", **kwargs)
        self.assertTrue(out, err)
        return code, json.loads(out)

    def after(self, rom, movie, frames):
        """CPU cycles and master clocks after so many frames, from `ratnes run --time`."""
        done = ratnes("run", rom, "--movie", movie, "--frames", frames, "--time")
        self.assertEqual(done.returncode, 0, done.stderr)
        printed = dict(line.split(": ") for line in done.stdout.decode().splitlines())
        return int(printed["cycles"]), int(printed["master"])

    def texts(self, receipt, check, result="failed"):
        return [r["text"] for r in receipt["reasons"] if r["check"] == check and r["result"] == result]


class SpeedrunVerify(Speedrun):
    def test_a_run_that_verifies(self):
        rom = self.rom()
        movie = self.movie(RUN)
        category = self.category()
        code, out, err = self.tool("verify", rom, movie, "--category", category, "--claim", "0:00.133")
        self.assertEqual((code, err), (0, ""), out)
        self.assertTrue(out.startswith("VERIFIED: Counter, three presses\n"), out)
        self.assertNotIn("REJECTED", out)

        code, receipt = self.judged("verify", rom, movie, "--category", category, "--claim", "0:00.133")
        self.assertEqual((code, receipt["verdict"], receipt["reasons"]), (0, "VERIFIED", []))
        self.assertEqual(set(receipt["checks"].values()), {"passed", "not asked"})
        self.assertEqual(receipt["checks"]["input-rules"], "not asked")
        interval = receipt["interval"]
        self.assertEqual(interval["frames"], RUN_FRAMES)
        self.assertEqual(interval["time"], "0:00:00.133")
        self.assertEqual(interval["master"], self.after(rom, movie, 12)[1] - self.after(rom, movie, 4)[1])
        # With rendering off no frame is short. A frame's end is seen on a CPU cycle, of 12 master clocks.
        self.assertLess(abs(interval["master"] - 8 * 341 * 262 * 4), 12)
        self.assertEqual(Fraction(interval["seconds"]["numerator"], interval["seconds"]["denominator"]),
                         Fraction(interval["master"] * 11, 236_250_000))
        frames = {name: split["frame"] for name, split in receipt["splits"].items()}
        self.assertEqual(frames, {"start": 4, "first": 8, "end": 11})

    def test_the_replay_in_a_receipt_is_the_whole_movie(self):
        rom = self.rom()
        movie = self.movie(RUN)
        _, receipt = self.judged("verify", rom, movie, "--category", self.category())
        state = os.path.join(self.dir, "state")
        done = ratnes("run", rom, "--movie", movie, "--time", "--save-state", state)
        printed = dict(line.split(": ") for line in done.stdout.decode().splitlines())
        for key in ("frames", "lag", "cycles", "master"):
            self.assertEqual(receipt["replay"][key], int(printed[key]))
        self.assertEqual(receipt["replay"]["frames"], len(RUN))
        with open(state, "rb") as f:
            self.assertEqual(receipt["final-state-sha256"], hashlib.sha256(f.read()).hexdigest())

    def test_a_claim_is_judged_within_the_tolerance(self):
        rom = self.rom()
        movie = self.movie(RUN)
        category = self.category()
        cases = [
            ("8f", None, 0), ("7f", None, 0), ("9f", None, 0), ("6f", None, 1), ("10f", None, 1),
            ("8f", 0, 0), ("7f", 0, 1), ("9f", 0, 1), ("6f", 2, 0), ("5f", 2, 1),
            ("0:00.133", 0, 0), ("0.133", 0, 0), ("0.134", 0, 0), ("0.135", 0, 1), ("0.131", 0, 1),
            ("0.116", None, 0), ("0.150", None, 0), ("0.099", None, 1), ("0.167", None, 1),
            ("1:00.133", None, 1), ("133", None, 1),
        ]
        for claim, tolerance, expected in cases:
            with self.subTest(claim=claim, tolerance=tolerance):
                extra = [] if tolerance is None else ["--tolerance", tolerance]
                code, receipt = self.judged("verify", rom, movie, "--category", category, "--claim", claim, *extra)
                self.assertEqual(code, expected, receipt["reasons"])
                self.assertEqual(receipt["verdict"], ["VERIFIED", "REJECTED"][expected])
                self.assertEqual(receipt["checks"]["claim"], ["passed", "failed"][expected])
                self.assertEqual(len(receipt["reasons"]), expected)

    def test_a_goal_that_never_happens(self):
        rom = self.rom()
        movie = self.movie(pads(20, {4: START, 8: A, 9: A}))
        code, out, _ = self.tool("verify", rom, movie, "--category", self.category(), "--claim", "8f")
        self.assertEqual(code, 1, out)
        self.assertTrue(out.startswith("REJECTED: "), out)
        code, receipt = self.judged("verify", rom, movie, "--category", self.category(), "--claim", "8f")
        self.assertEqual(code, 1)
        self.assertEqual(self.texts(receipt, "events"), ["'end' did not happen"])
        self.assertIsNone(receipt["interval"])
        # The replay is still described, and the claim is not judged against nothing.
        self.assertEqual(receipt["splits"]["first"]["frame"], 8)
        self.assertEqual(receipt["splits"]["end"], {"event": SPLITS["end"], "happened": False})
        self.assertEqual(receipt["checks"]["claim"], "not judged")
        self.assertIsNotNone(receipt["final-state-sha256"])

    def test_neither_end_happens(self):
        rom = self.rom()
        code, receipt = self.judged("verify", rom, self.movie(pads(12, {})), "--category", self.category())
        self.assertEqual(code, 1)
        self.assertEqual(self.texts(receipt, "events"), ["'start' and 'end' did not happen"])

    def test_a_split_between_the_ends_may_be_missing(self):
        rom = self.rom()
        category = self.category(splits=dict(SPLITS, never="pc=FFF0"))
        code, receipt = self.judged("verify", rom, self.movie(RUN), "--category", category)
        self.assertEqual((code, receipt["verdict"]), (0, "VERIFIED"), receipt["reasons"])
        self.assertEqual(receipt["interval"]["frames"], RUN_FRAMES)
        self.assertEqual(receipt["notes"], ["the split 'never' did not happen; it is not an end of the interval"])

    def test_start_after_end(self):
        rom = self.rom()
        movie = self.movie(pads(20, {5: A, 6: A, 7: A, 10: START}))
        for splits in (SPLITS, dict(SPLITS, never="pc=FFF0")):
            code, receipt = self.judged("verify", rom, movie, "--category", self.category(splits=splits))
            self.assertEqual((code, receipt["verdict"]), (1, "REJECTED"))
            self.assertEqual(self.texts(receipt, "order"),
                             ["'end' (frame 7) happened before 'start' (frame 10)"])
            self.assertEqual(receipt["checks"]["events"], "passed")
            self.assertIsNone(receipt["interval"])

    def test_start_and_end_at_one_instant(self):
        rom = self.rom()
        category = self.category(splits=dict(SPLITS, start="ram:ge:0002:03"))
        code, receipt = self.judged("verify", rom, self.movie(RUN), "--category", category)
        self.assertEqual(code, 1)
        self.assertEqual(self.texts(receipt, "order"), ["'end' happened at the same instant as 'start'"])

    def test_a_rom_that_the_category_does_not_accept(self):
        rom = self.rom()
        movie = self.movie(RUN)
        category = self.category(rom_sha256=["0" * 64])
        code, receipt = self.judged("verify", rom, movie, "--category", category)
        self.assertEqual((code, receipt["verdict"]), (1, "REJECTED"))
        self.assertEqual([r["check"] for r in receipt["reasons"]], ["rom"])
        # Any of several will do, in either case, and a category without a list takes any.
        digest = hashlib.sha256(self.rom_bytes).hexdigest()
        for accepted in (["0" * 64, digest.upper()], None):
            code, receipt = self.judged("verify", rom, movie, "--category", self.category(rom_sha256=accepted))
            self.assertEqual(code, 0, receipt["reasons"])
        self.assertIn("the category accepts any ROM", receipt["notes"])

    def test_a_movie_of_another_rom(self):
        rom = self.rom()
        movie = self.movie(RUN, rom=b"another ROM")
        code, receipt = self.judged("verify", rom, movie, "--category", self.category())
        self.assertEqual((code, receipt["verdict"]), (1, "REJECTED"))
        self.assertEqual([r["check"] for r in receipt["reasons"]], ["movie"])
        self.assertIn(hashlib.sha256(b"another ROM").hexdigest(), receipt["reasons"][0]["text"])
        # It was not replayed all the same.
        self.assertIsNone(receipt["replay"])
        # An FM2 names the MD5 of the ROM without its header.
        text = make_rnm(self.rom_bytes, ["f . %s -" % pad for pad in RUN]).decode()
        for digest, expected in ((hashlib.md5(self.rom_bytes[16:]).hexdigest(), 0), ("0" * 32, 1)):
            lines = ["rom-md5 " + digest if "rom-sha256" in line else line for line in text.splitlines()]
            movie = self.save("md5.rnm", "\n".join(lines) + "\n")
            code, receipt = self.judged("verify", rom, movie, "--category", self.category())
            self.assertEqual(code, expected, receipt["reasons"])
        self.assertIn("MD5", self.texts(receipt, "movie")[0])

    def test_a_movie_that_names_no_rom(self):
        rom = self.rom()
        text = make_rnm(self.rom_bytes, ["f . %s -" % pad for pad in RUN]).decode()
        movie = self.save("anon.rnm", "".join(line for line in text.splitlines(True) if "rom-sha256" not in line))
        code, receipt = self.judged("verify", rom, movie, "--category", self.category())
        self.assertEqual(code, 0)
        self.assertEqual(receipt["notes"], ["the movie does not say which ROM it was made for"])

    def test_the_wrong_region(self):
        rom = self.rom()
        movie = self.movie(RUN, region="pal")
        code, receipt = self.judged("verify", rom, movie, "--category", self.category())
        self.assertEqual((code, receipt["verdict"]), (1, "REJECTED"))
        self.assertEqual([r["check"] for r in receipt["reasons"]], ["region"])
        code, receipt = self.judged("verify", rom, movie, "--category", self.category(region="pal"), "--claim", "8f")
        self.assertEqual(code, 0, receipt["reasons"])
        self.assertEqual(Fraction(*receipt["interval"]["seconds"].values()),
                         Fraction(8 * 341 * 312 * 5 * 8, 212_813_700))
        # A ROM whose header states PAL refuses an NTSC movie.
        rom = self.rom(build_counter_rom(pal=True))
        code, receipt = self.judged("verify", rom, self.movie(RUN), "--category", self.category())
        self.assertEqual(code, 1)
        self.assertEqual(self.texts(receipt, "movie"),
                         ["the movie is for a console of region ntsc, and the ROM's header says pal"])

    def test_every_reason_is_given(self):
        rom = self.rom()
        movie = self.movie(pads(20, {4: START, 5: "RL......", 8: A, 9: A, 11: A}))
        category = self.category(rom_sha256=["1" * 64], input_rules={"opposite-directions": False})
        code, receipt = self.judged("verify", rom, movie, "--category", category, "--claim", "100f")
        self.assertEqual(code, 1)
        self.assertEqual([r["check"] for r in receipt["reasons"]], ["rom", "input-rules", "claim"])

    def test_an_fm2_movie(self):
        # Our frame k is the FM2's frame k + 1 (docs/movie-format.md).
        rom = self.rom()
        fm2 = os.path.join(self.dir, "run.fm2")
        self.assertEqual(ratnes("movie", "convert", self.movie(RUN), fm2).returncode, 0)
        rules = {"input-inside-frame": False, "max-presses-per-second": {"A": 2}}
        code, receipt = self.judged("verify", rom, fm2, "--category", self.category(input_rules=rules), "--claim", "8f")
        self.assertEqual((code, receipt["interval"]["frames"]), (0, 8), receipt["reasons"])
        rules["max-presses-per-second"]["A"] = 1
        code, receipt = self.judged("verify", rom, fm2, "--category", self.category(input_rules=rules))
        self.assertEqual((code, receipt["input-violations"][0]["frame"]), (1, 8))


class SpeedrunRules(Speedrun):
    def judge(self, frames, rules, **kwargs):
        rom = self.rom()
        movie = self.movie(frames, **kwargs)
        return self.judged("verify", rom, movie, "--category", self.category(input_rules=rules))

    def broken(self, frames, rules, **kwargs):
        """The frames of each violation. The run has to be sound but for them, and pass without the rule."""
        code, receipt = self.judge(frames, rules, **kwargs)
        self.assertEqual((code, receipt["verdict"]), (1, "REJECTED"), receipt["reasons"])
        self.assertEqual({r["check"] for r in receipt["reasons"]}, {"input-rules"})
        self.assertEqual(receipt["interval"]["frames"], RUN_FRAMES)
        self.assertEqual({v["rule"] for v in receipt["input-violations"]}, set(rules))
        code, allowed = self.judge(frames, {}, **kwargs)
        self.assertEqual(code, 0, allowed["reasons"])
        return [(v["frame"], v["last-frame"]) for v in receipt["input-violations"]]

    def test_input_that_breaks_no_rule(self):
        rules = {"opposite-directions": False, "controller-2": False, "reset": False,
                 "input-inside-frame": False, "max-presses-per-second": {"A": 2, "T": 1}}
        code, receipt = self.judge(RUN, rules)
        self.assertEqual((code, receipt["checks"]["input-rules"], receipt["input-violations"]), (0, "passed", []))

    def test_opposite_directions(self):
        frames = list(RUN)
        frames[6] = frames[7] = "RL......"
        frames[14] = "..DU...."
        frames[15] = "R..U...."
        self.assertEqual(self.broken(frames, {"opposite-directions": False}), [(6, 7), (14, 14)])
        # True allows what false forbids.
        self.assertEqual(self.judge(frames, {"opposite-directions": True})[0], 0)

    def test_controller_2(self):
        frames = ["f . %s %s" % (pad, A if k in (13, 14, 16) else BLANK) for k, pad in enumerate(RUN)]
        self.assertEqual(self.broken(frames, {"controller-2": False}, port1="gamepad"), [(13, 14), (16, 16)])

    def test_reset_and_power(self):
        frames = ["f . %s -" % pad for pad in RUN]
        frames[14] = "f r %s -" % BLANK
        frames[15] = "f r %s -" % BLANK
        frames[17] = "f p %s -" % BLANK
        # The button is held on frame 15, so there is one reset.
        self.assertEqual(self.broken(frames, {"reset": False}), [(14, 14), (17, 17)])

    def test_a_power_cycle_on_frame_0_is_the_power_on(self):
        frames = ["f . %s -" % pad for pad in RUN]
        frames[0] = "f p %s -" % BLANK
        self.assertEqual(self.judge(frames, {"reset": False})[0], 0)

    def test_presses_per_second(self):
        # A goes down on frames 8 and 11, twice; frame 9 only holds it.
        self.assertEqual(self.broken(RUN, {"max-presses-per-second": {"A": 1}}), [(8, 11)])
        self.assertEqual(self.judge(RUN, {"max-presses-per-second": {"A": 2}})[0], 0)
        self.assertEqual(self.judge(RUN, {"max-presses-per-second": {"B": 0}})[0], 0)

    def test_input_inside_a_frame(self):
        # `ratnes` says on which cycle frame 14 begins.
        rom = self.rom()
        begins = self.after(rom, self.movie(RUN), 14)[0]
        rules = {"input-inside-frame": False}
        late = ["e %d . ......B. ........" % (begins + 1000)]
        code, receipt = self.judge(RUN, rules, events=late)
        self.assertEqual(code, 1)
        self.assertEqual(receipt["input-violations"][0]["text"], "the input changes 1000 CPU cycles into the frame")
        self.assertEqual(self.broken(RUN, rules, events=late), [(14, 14)])
        # On the frame's first cycle, or without a change, or after the end, nothing is inside a frame.
        for cycle, pad in ((begins, "......B."), (begins + 1000, BLANK), (begins * 9, "......B.")):
            code, receipt = self.judge(RUN, rules, events=["e %d . %s ........" % (cycle, pad)])
            self.assertEqual(code, 0, receipt["reasons"])

    def test_opposite_directions_inside_a_frame(self):
        frames = list(RUN)
        frames[14] = "R......."
        rom = self.rom()
        ends = self.after(rom, self.movie(RUN), 15)[0]
        events = ["e %d . RL...... ........" % (ends - 5)]
        self.assertEqual(self.broken(frames, {"opposite-directions": False}, events=events), [(14, 14)])


class SpeedrunCannotJudge(Speedrun):
    """An error must be neither a VERIFIED nor a REJECTED."""

    def inconclusive(self, rom, movie, category, *args, **kwargs):
        code, out, _ = self.tool("verify", rom, movie, "--category", category, *args, **kwargs)
        self.assertEqual(code, 2, out)
        self.assertTrue(out.startswith("INCONCLUSIVE: "), out)
        code, receipt = self.judged("verify", rom, movie, "--category", category, *args, **kwargs)
        self.assertEqual((code, receipt["verdict"]), (2, "INCONCLUSIVE"))
        self.assertNotIn("failed", receipt["checks"].values())
        self.assertTrue(receipt["reasons"])
        return " / ".join(reason["text"] for reason in receipt["reasons"])

    def test_unsupported_movies(self):
        rom = self.rom()
        frames = ["f . %s -" % pad for pad in RUN]
        fraw = ["fraw 0 AA== - -"] * 20
        cases = [
            (dict(extra_headers=["savestate abc"]), frames, "savestate start"),
            (dict(extra_headers=["microphone 1"]), frames, "microphone"),
            (dict(extra_headers=["fourscore 1"]), fraw, "fourscore"),
            (dict(port0="zapper"), fraw, "port0"),
            (dict(port2="other:3"), frames, "expansion device"),
            (dict(extra_headers=["extra RAMInitSeed 5"]), frames, "RAMInitSeed"),
        ]
        for rules in ({}, {"opposite-directions": False}):
            for kwargs, lines, said in cases:
                with self.subTest(said=said, rules=rules):
                    movie = self.movie(lines, **kwargs)
                    self.assertIn(said, self.inconclusive(rom, movie, self.category(input_rules=rules)))

    def test_files_that_ratnes_cannot_read(self):
        rom = self.rom()
        self.inconclusive(rom, self.save("bad.rnm", "rnm 1\nnonsense\n"), self.category())
        self.inconclusive(rom, self.save("bad.txt", "rnm 1\n"), self.category())
        rom = self.rom(b"not a ROM image")
        self.inconclusive(rom, self.movie(RUN), self.category())
        # Mapper 98 has no board (tests/test_cart.py).
        rom = self.rom(ines(b"\xEA", mapper=98))
        self.assertIn("board is not supported", self.inconclusive(rom, self.movie(RUN), self.category()))

    def test_an_event_that_ratnes_does_not_know(self):
        rom = self.rom()
        category = self.category(splits=dict(SPLITS, end="ram:gt:0002:03"))
        self.assertIn("gt:0002:03", self.inconclusive(rom, self.movie(RUN), category))

    def test_an_executable_that_fails(self):
        rom = self.rom()
        movie = self.movie(RUN)
        category = self.category()
        in_run = "if args[0] == 'run':\n    "
        # These say so only while they are asked for 'end', and would replay the movie without it.
        with_end = ("missing_end = \"ratnes: split 'end' did not occur during the run\\n\"\n"
                    "if any(arg.startswith('end=') for arg in args):\n    ")
        cases = {
            "killed": in_run + "os.kill(os.getpid(), 4)",
            "silent failure": in_run + "leave(1)",
            "silent success": in_run + "leave(0)",
            "unknown failure": in_run + "leave(1, '', 'ratnes: something new\\n')",
            "missing split and more": with_end + "leave(1, '', missing_end + 'ratnes: something new\\n')",
            "missing split, other exit code": with_end + "leave(3, '', missing_end)",
            "always another missing split": in_run + "leave(1, '', \"ratnes: split '%s' did not occur during the run"
                                                     "\\n\" % args[args.index('--split') + 1].split('=')[0])",
            "output cut short": in_run + "code, out, err = real(args); leave(code, out[:-40], err)",
            "no interval": in_run + "code, out, err = real(args)\n"
                           "    leave(code, ''.join(l for l in out.splitlines(True) if 'interval' not in l), err)",
            "wrong interval": in_run + "code, out, err = real(args); leave(code, out.replace('frames=8', 'frames=7'))",
            "wrong time": in_run + "code, out, err = real(args); leave(code, out.replace('00.133', '00.132'))",
            "output after a failure": in_run + "code, out, err = real(args); leave(1, out, err)",
            "no movie info": "if args[:2] == ['movie', 'info']:\n    leave(0)",
            "no version": "if args == ['--version']:\n    leave(1)",
        }
        for name, body in cases.items():
            with self.subTest(name):
                self.inconclusive(rom, movie, category, executable=self.false_ratnes(body))
        killed = self.false_ratnes(cases["killed"])
        self.assertIn("killed by signal 4", self.inconclusive(rom, movie, category, executable=killed))
        # With the message alone the run is rejected, and without a fault it is verified.
        lost = self.false_ratnes(with_end + "leave(1, '', missing_end)")
        code, receipt = self.judged("verify", rom, movie, "--category", category, executable=lost)
        self.assertEqual((code, receipt["verdict"]), (1, "REJECTED"))
        code, _ = self.judged("verify", rom, movie, "--category", category, executable=self.false_ratnes(""))
        self.assertEqual(code, 0)

    def test_no_executable(self):
        rom = self.rom()
        movie = self.movie(RUN)
        self.inconclusive(rom, movie, self.category(), executable=os.path.join(self.dir, "nothing"))
        self.inconclusive(rom, movie, self.category(), executable=self.save("text", "not a program"))

    def test_a_replay_that_takes_too_long(self):
        rom = self.rom()
        slow = self.false_ratnes("if args[0] == 'run':\n    import time; time.sleep(30)")
        said = self.inconclusive(rom, self.movie(RUN), self.category(), "--timeout", "1", executable=slow)
        self.assertIn("stopped", said)

    def test_a_failed_check_stands_beside_an_error(self):
        rom = self.rom()
        movie = self.movie(pads(20, {4: START, 6: "RL......"}), extra_headers=["savestate abc"])
        category = self.category(input_rules={"opposite-directions": False})
        code, receipt = self.judged("verify", rom, movie, "--category", category)
        self.assertEqual((code, receipt["verdict"]), (1, "REJECTED"))
        self.assertEqual([(r["check"], r["result"]) for r in receipt["reasons"]],
                         [("input-rules", "failed"), ("replay", "not judged")])

    def test_a_fault_in_the_tool_is_no_verdict(self):
        # Python itself would leave with 1, which means REJECTED.
        rom = self.rom()
        script = ("import sys; sys.path.append(%r); from speedrun import cli, verdict; verdict.verify = None; "
                  "sys.exit(cli.main(sys.argv[1:]))" % os.path.join(ROOT, "tools"))
        done = subprocess.run([sys.executable, "-B", "-c", script, "verify", rom, self.movie(RUN), "--category",
                               self.category(), "--ratnes", RATNES], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual((done.returncode, done.stdout), (2, b""))
        self.assertIn(b"Traceback", done.stderr)

    def test_things_to_put_right_first(self):
        rom = self.rom()
        movie = self.movie(RUN)
        category = self.category()
        cases = [
            ("verify", rom, movie),
            ("verify", rom, movie, "--category", category, "--claim", "soon"),
            ("verify", rom, movie, "--category", category, "--tolerance", "-1"),
            ("verify", rom, movie, "--category", os.path.join(self.dir, "none.json")),
            ("verify", rom, os.path.join(self.dir, "none.rnm"), "--category", category),
            ("verify", os.path.join(self.dir, "none.nes"), movie, "--category", category),
            ("verify", rom, movie, "--category", category, "--receipt", os.path.join(self.dir, "no", "folder")),
            ("nothing",),
        ]
        for args in cases:
            with self.subTest(args=args):
                code, out, err = self.tool(*args)
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err)


class SpeedrunReceipt(Speedrun):
    def setUp(self):
        super().setUp()
        self.game = self.rom()
        self.run_movie = self.movie(RUN)
        self.rules = self.category(input_rules={"reset": False})
        self.receipt = os.path.join(self.dir, "receipt.json")

    def write(self, *args, movie=None, executable=RATNES):
        code, out, err = self.tool("verify", self.game, movie or self.run_movie, "--category", self.rules,
                                   "--receipt", self.receipt, *args, executable=executable)
        self.assertEqual(err, "")
        with open(self.receipt) as f:
            return code, json.load(f)

    def check(self, *args, movie=None, executable=RATNES):
        return self.judged("verify", self.game, movie or self.run_movie, "--category", self.rules,
                           "--check-receipt", self.receipt, *args, executable=executable)

    def test_a_receipt_checks_out(self):
        code, receipt = self.write("--claim", "0:00.133", "--tolerance", "2")
        self.assertEqual((code, receipt["verdict"]), (0, "VERIFIED"))
        with open(self.run_movie, "rb") as f:
            self.assertEqual(receipt["movie-sha256"], hashlib.sha256(f.read()).hexdigest())
        with open(RATNES, "rb") as f:
            self.assertEqual(receipt["executable-sha256"], hashlib.sha256(f.read()).hexdigest())
        self.assertEqual(receipt["rom-sha256"], hashlib.sha256(self.rom_bytes).hexdigest())
        self.assertEqual(receipt["ratnes-version"], ratnes("--version").stdout.decode().strip())
        self.assertEqual(receipt["power-on"]["ram"], "fill:00")
        self.assertEqual(receipt["power-on"]["alignment"], "0")
        self.assertEqual((receipt["claim"], receipt["tolerance-frames"]), ("0:00.133", 2))
        code, checked = self.check()
        self.assertEqual((code, checked["matches"], checked["differences"]), (0, True, []))
        code, out, _ = self.tool("verify", self.game, self.run_movie, "--category", self.rules,
                                 "--check-receipt", self.receipt)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("RECEIPT MATCHES"), out)

    def test_a_tampered_receipt_does_not(self):
        _, receipt = self.write("--claim", "8f")

        def interval(key, value):
            return lambda r: r["interval"].update({key: value})

        cases = {
            "interval/frames": interval("frames", 7),
            "interval/master": interval("master", receipt["interval"]["master"] - 1),
            "interval/seconds/numerator": lambda r: r["interval"]["seconds"].update(numerator=1),
            "splits/end/frame": lambda r: r["splits"]["end"].update(frame=10),
            "final-state-sha256": lambda r: r.update({"final-state-sha256": "0" * 64}),
            "rom-sha256": lambda r: r.update({"rom-sha256": "0" * 64}),
            "verdict": lambda r: r.update(verdict="REJECTED"),
            "power-on/alignment": lambda r: r["power-on"].update(alignment="1"),
            "executable-sha256": lambda r: r.update({"executable-sha256": "0" * 64}),
            "replay": lambda r: r.pop("replay"),
            "note": lambda r: r.update(note="trust me"),
        }
        for path, change in cases.items():
            with self.subTest(path):
                changed = json.loads(json.dumps(receipt))
                change(changed)
                with open(self.receipt, "w") as f:
                    json.dump(changed, f)
                code, checked = self.check()
                self.assertEqual((code, checked["matches"]), (1, False))
                self.assertTrue(all(d["value"].startswith(path) for d in checked["differences"]))
                code, out, _ = self.tool("verify", self.game, self.run_movie, "--category", self.rules,
                                         "--check-receipt", self.receipt)
                self.assertEqual(code, 1)
                self.assertTrue(out.startswith("RECEIPT DIFFERS"), out)

    def test_a_receipt_of_another_movie(self):
        self.write("--claim", "8f")
        code, checked = self.check(movie=self.movie(RUN + [BLANK], name="longer.rnm"))
        self.assertEqual(code, 1)
        changed = {d["value"] for d in checked["differences"]}
        self.assertIn("movie-sha256", changed)
        self.assertIn("final-state-sha256", changed)

    def test_a_receipt_of_a_run_that_was_rejected(self):
        code, receipt = self.write("--claim", "80f")
        self.assertEqual((code, receipt["verdict"]), (1, "REJECTED"))
        # It matches, but nobody may take the exit code for a VERIFIED.
        code, checked = self.check()
        self.assertEqual((code, checked["matches"], checked["now"]["verdict"]), (1, True, "REJECTED"))

    def test_an_error_does_not_confirm_a_receipt(self):
        self.write()
        code, checked = self.check(executable=self.false_ratnes("if args[0] == 'run':\n    leave(1)"))
        self.assertEqual((code, checked["matches"], checked["now"]["verdict"]), (2, False, "INCONCLUSIVE"))

    def test_another_executable_with_the_same_results(self):
        self.write()
        code, out, _ = self.tool("verify", self.game, self.run_movie, "--category", self.rules,
                                 "--check-receipt", self.receipt, executable=self.false_ratnes(""))
        self.assertEqual(code, 1)
        self.assertIn("Only the executable is another one.", out)

    def test_files_that_are_no_receipt(self):
        for text in ("{}", "[]", "nonsense", json.dumps({"format": verdict.FORMAT}),
                     json.dumps({"format": verdict.FORMAT, "claim": "soon", "tolerance-frames": 1})):
            with self.subTest(text):
                with open(self.receipt, "w") as f:
                    f.write(text)
                code, out, err = self.tool("verify", self.game, self.run_movie, "--category", self.rules,
                                           "--check-receipt", self.receipt)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("not a receipt", err)

    def test_nothing_in_a_receipt_says_whose_it_is(self):
        said = "ratnes: cannot open '/srv/somebody/secret/file' or %s\\n"
        faulty = self.false_ratnes("if args[0] == 'run':\n    leave(1, '', '%s' %% args[1])" % said)
        for executable in (RATNES, faulty):
            _, receipt = self.write(executable=executable)
            text = json.dumps(receipt)
            for word in (self.dir, os.path.basename(self.dir), "somebody", "secret", os.path.dirname(TOOL),
                         os.path.basename(self.run_movie)):
                self.assertNotIn(word, text)
        self.assertIn("file", receipt["reasons"][0]["text"])


# The CPU cycle on which a read of $2002 suppresses the first vblank flag if the PPU powers on
# two dots ahead at alignment 0, and sees nothing amiss if it is 0 dots or 1 dot ahead
# (tests/test_power_on_phase.py).
RACE_CYCLE = 27394


def race_rom():
    """Reads $2002 on RACE_CYCLE, and again 300 cycles later into $11. Then it sets $12 to 1,
    but 60,000 cycles (two frames) later if the second read had no vblank flag."""
    code = bytearray()
    _emit_exact_delay(code, RACE_CYCLE - 7 - 4)
    code.extend((0xAD, 0x02, 0x20))        # LDA $2002, which reads on RACE_CYCLE
    _emit_exact_delay(code, 300)
    code.extend((0xAD, 0x02, 0x20))        # LDA $2002
    code.extend((0x85, 0x11))              # STA $11
    code.extend((0x30, 0x03))              # BMI flagged
    late_jump = len(code)
    code.extend((0x4C, 0, 0))              # JMP late
    flagged = 0xC000 + len(code)
    code.extend((0xA9, 0x01, 0x85, 0x12))  # flagged: LDA #1; STA $12
    spin = 0xC000 + len(code)
    code.extend((0x4C, spin & 0xFF, spin >> 8))
    late = 0xC000 + len(code)
    code[late_jump + 1:late_jump + 3] = bytes((late & 0xFF, late >> 8))
    _emit_exact_delay(code, 60000)
    code.extend((0x4C, flagged & 0xFF, flagged >> 8))
    return _build_rom(code)


class SpeedrunPhases(Speedrun):
    def setUp(self):
        super().setUp()
        self.game = self.rom(race_rom())
        self.frames = pads(8, {0: START})

    def flag(self, alignment, dot_offset, get_first):
        """Bit 7 of $11 in one power-on state, from `ratnes run` alone."""
        movie = self.movie(self.frames, name="one.rnm", alignment=alignment)
        done = ratnes("run", self.game, "--movie", movie, "--peek", "0011",
                      "--power-on-dot-offset", dot_offset, "--power-on-get-first", get_first)
        self.assertEqual(done.returncode, 0, done.stderr)
        return bool(_parse_peeks(done.stdout)["0011"] & 0x80)

    def test_a_goal_that_depends_on_the_phase(self):
        category = self.category(splits={"start": "press-any:T", "end": "ram:ge:0011:80"})
        movie = self.movie(self.frames)
        code, report = self.judged("phases", self.game, movie, "--category", category, "--jobs", 3)
        self.assertEqual(code, 1)
        rows = report["states"]
        phases = [(r["alignment"], r["dot_offset"], r["get_first"]) for r in rows if r["ram"] == "fill:00"]
        self.assertEqual(phases, [(a, d, g) for a in range(4) for d in range(3) for g in range(2)])
        self.assertEqual([r["ram"] for r in rows[24:]], ["fill:ff", "stripes"])
        self.assertEqual([k for k, r in enumerate(rows) if r["recorded"]], [0])
        for row in rows[:24]:
            with self.subTest(row=row):
                reached = self.flag(row["alignment"], row["dot_offset"], row["get_first"])
                self.assertEqual(row["result"], "reached" if reached else "not reached")
                if row["alignment"] == 0:
                    self.assertEqual(reached, row["dot_offset"] < 2)
        count = report["count"]
        self.assertGreaterEqual(count["reached"], 4)
        self.assertGreaterEqual(count["not reached"], 2)
        self.assertEqual((sum(count.values()), count["not judged"]), (len(rows), 0))
        code, out, _ = self.tool("phases", self.game, movie, "--category", category)
        self.assertEqual(code, 1)
        self.assertIn("The goal is reached in %d of 26 power-on states." % count["reached"], out)

    def test_a_time_that_depends_on_the_phase(self):
        category = self.category(splits={"start": "press-any:T", "end": "ram:eq:0012:01"})
        code, report = self.judged("phases", self.game, self.movie(self.frames), "--category", category)
        self.assertEqual((code, report["count"]["reached"]), (0, 26))
        for row in report["states"][:24]:
            flagged = self.flag(row["alignment"], row["dot_offset"], row["get_first"])
            self.assertEqual(row["frames"], 2 if flagged else 4, row)
        slow = sum(row["frames"] == 4 for row in report["states"])
        self.assertGreaterEqual(slow, 2)
        _, out, _ = self.tool("phases", self.game, self.movie(self.frames), "--category", category)
        self.assertIn("  in 2 frames: %d states\n  in 4 frames: %d states\n" % (26 - slow, slow), out)

    def test_a_goal_that_depends_on_ram(self):
        # The program never writes $0300: the condition holds from the start, or never.
        category = self.category(splits={"start": "press-any:T", "end": "ram:eq:0300:FF"})
        movie = self.movie(self.frames, ram="fill:ff", alignment=6)
        _, report = self.judged("phases", self.game, movie, "--category", category, "--all")
        self.assertEqual(len(report["states"]), 3 * 24)
        for row in report["states"]:
            self.assertEqual(row["result"], "reached" if row["ram"] == "fill:ff" else "not reached", row)
        # Alignment 6 is alignment 2 on NTSC (crates/nes/src/clock.rt).
        recorded = [row for row in report["states"] if row["recorded"]]
        self.assertEqual([(r["ram"], r["alignment"]) for r in recorded], [("fill:ff", 2)])

    def test_the_phases_of_the_other_regions(self):
        # The PPU divides by 5 on both. A CPU cycle is 3.2 dots on PAL and 3 on Dendy.
        category = {"splits": {"start": "press-any:T", "end": "ram:eq:0012:01"}}
        for region, count in (("pal", 5 * 4 * 2), ("dendy", 5 * 3 * 2)):
            movie = self.movie(self.frames, region=region)
            _, report = self.judged("phases", self.game, movie, "--category", self.category(region=region, **category))
            self.assertEqual(len(report["states"]), count + 2)
            self.assertEqual(report["count"]["not judged"], 0)

    def test_an_error_is_not_a_lost_run(self):
        category = self.category(splits={"start": "press-any:T", "end": "ram:eq:0012:01"})
        faulty = self.false_ratnes("if args[0] == 'run' and 'state3.rnm' in args[3]:\n    leave(1)")
        movie = self.movie(self.frames)
        code, report = self.judged("phases", self.game, movie, "--category", category, executable=faulty)
        self.assertEqual(code, 2)
        self.assertEqual([k for k, r in enumerate(report["states"]) if r["result"] == "not judged"], [3])
        self.assertEqual(report["count"], {"reached": 25, "not reached": 0, "not judged": 1})


class SpeedrunCompare(Speedrun):
    def test_split_times_and_the_first_different_input(self):
        rom = self.rom()
        slow = pads(25, {4: START, 8: A, 9: A, 14: A})
        late = pads(25, {6: START, 10: A, 11: A, 13: A})
        paths = [self.movie(RUN), self.movie(slow, name="slow.rnm"), self.movie(late, name="late.rnm"),
                 self.movie(RUN, name="same.rnm"), self.movie(RUN + [BLANK], name="longer.rnm"),
                 self.movie(RUN[:10], name="cut.rnm")]
        code, report = self.judged("compare", rom, *paths, "--category", self.category())
        self.assertEqual(code, 0)
        first, slow, late, same, longer, cut = report["movies"]
        # The master clocks on which frames 4, 12 and 15 begin.
        start, end, slow_end = (self.after(rom, paths[1], frames)[1] for frames in (4, 12, 15))
        self.assertEqual(first["splits"]["end"],
                         {"frame": 11, "master": end, "since-start": {"frames": 8, "master": end - start}})
        self.assertEqual(slow["difference"], {"start": {"frames": 0, "master": 0}, "first": {"frames": 0, "master": 0},
                                              "end": {"frames": 3, "master": slow_end - end}})
        self.assertEqual(slow["first-different-input"],
                         {"frame": 11, "first": A + " " + BLANK, "this": BLANK + " " + BLANK})
        # Two frames late at the start is no difference in the time since then.
        self.assertEqual(late["difference"]["end"]["frames"], 0)
        self.assertLess(abs(late["difference"]["end"]["master"]), 12 + 12)
        self.assertEqual((late["first-different-input"]["frame"], late["splits"]["start"]["frame"]), (4, 6))
        self.assertEqual((same["input"], longer["input"], cut["input"]), ("same", "longer", "shorter"))
        self.assertIsNone(cut["splits"]["end"])
        self.assertNotIn("end", cut["difference"])
        code, out, _ = self.tool("compare", rom, *paths, "--category", self.category())
        self.assertEqual(code, 0)
        self.assertRegex(out, r"(?m)^end +0:00:00\.133 8f +0:00:00\.183 11f \(\+0:00:00\.049 \+3f\)")
        self.assertIn("Movie 2's input first differs on frame 11", out)

    def test_input_inside_a_frame_is_compared(self):
        rom = self.rom()
        begins = self.after(rom, self.movie(RUN), 14)[0]
        paths = [self.movie(RUN, name="%d.rnm" % after, events=["e %d . %s ........" % (begins + after, START)])
                 for after in (100, 101)]
        _, report = self.judged("compare", rom, *paths, "--category", self.category())
        found = report["movies"][1]["first-different-input"]
        self.assertEqual(found["frame"], 14)
        self.assertIn("+100", found["first"])
        self.assertIn("+101", found["this"])

    def test_a_movie_that_cannot_be_replayed(self):
        rom = self.rom()
        paths = [self.movie(RUN), self.movie(RUN, name="odd.rnm", extra_headers=["savestate abc"])]
        for order in (paths, paths[::-1]):
            code, report = self.judged("compare", rom, *order, "--category", self.category())
            self.assertEqual(code, 2)
            self.assertEqual(sorted(bool(row["problem"]) for row in report["movies"]), [False, True])
            self.assertEqual(self.tool("compare", rom, *order, "--category", self.category())[0], 2)


class SpeedrunInputs(Speedrun):
    def test_statistics(self):
        self.rom()
        frames = ["f . %s %s" % (A if k % 2 else BLANK, BLANK) for k in range(130)]
        frames[0] = "f . %s %s" % (START, BLANK)
        frames[50] = "f r RL...... ......B."
        frames[51] = "f . RL...... ........"
        movie = self.movie(frames, port1="gamepad")
        code, report = self.judged("inputs", movie)
        self.assertEqual((code, report["frames"], report["violations"]), (0, 130, None))
        # Frame 51 should have pressed A and did not. Any 60 frames hold 30 odd ones.
        self.assertEqual(report["buttons"]["1A"], {"presses": 64, "most-in-a-second": 30})
        self.assertEqual(report["buttons"]["1T"], {"presses": 1, "most-in-a-second": 1})
        self.assertEqual(report["buttons"]["2B"], {"presses": 1, "most-in-a-second": 1})
        self.assertNotIn("2A", report["buttons"])
        self.assertEqual(report["opposite-directions"],
                         [{"controller": 1, "buttons": "LR", "frame": 50, "last-frame": 51}])
        self.assertEqual(report["resets"], [{"frame": 50, "what": "reset"}])
        self.assertEqual((report["controller-2-frames"], report["last-input"]), (1, 129))
        self.assertEqual(report["changes-inside-frames"], 0)

    def test_violations(self):
        self.rom()
        movie = self.movie(RUN)
        for limit, expected in ((1, 1), (2, 0)):
            category = self.category(input_rules={"max-presses-per-second": {"A": limit}})
            code, report = self.judged("inputs", movie, "--category", category)
            self.assertEqual((code, len(report["violations"])), (expected, expected))
            code, out, _ = self.tool("inputs", movie, "--category", category)
            self.assertEqual(code, expected)
            self.assertIn("rules broken: %d\n" % expected, out)

    def test_a_movie_that_cannot_be_read(self):
        self.rom()
        for movie in (self.save("bad.rnm", "rnm 1\nnonsense\n"),
                      self.movie(["fraw 0 AA== - -"], port0="zapper")):
            code, out, err = self.tool("inputs", movie)
            self.assertEqual((code, out), (2, ""))
            self.assertTrue(err.startswith("speedrun: "), err)

    def test_events_without_a_replay(self):
        # Frame 14's true start is about where it is estimated to be.
        rom = self.rom()
        begins = self.after(rom, self.movie(RUN), 14)[0]
        self.assertLess(abs(regions.guessed_frame_start("ntsc", 14) - begins), 100)
        movie = self.movie(RUN, events=["e %d . %s ........" % (begins + 9000, A)])
        code, report = self.judged("inputs", movie)
        self.assertEqual((code, report["frames-are-exact"], report["changes-inside-frames"]), (0, False, 1))
        self.assertEqual(report["last-input"], 15)
        self.assertIn("estimates", self.tool("inputs", movie)[1])


class SpeedrunParts(unittest.TestCase):
    """The parts that need no executable."""

    def test_claims(self):
        cases = {"4:56.789": Fraction(296789, 1000), "0:04:56.789": Fraction(296789, 1000),
                 "1:02:03.5": Fraction(37235, 10), "296.789": Fraction(296789, 1000), "75": 75,
                 "75:00": 4500, "0:00.001": Fraction(1, 1000)}
        for text, seconds in cases.items():
            self.assertEqual(claims.parse(text), claims.Claim(None, seconds), text)
        self.assertEqual(claims.parse("1234f"), claims.Claim(1234, None))
        for text in ("", "f", "-1", "-5f", "1.5f", "4:60", "4:5", "4:5.6", "1:75:00", "1:2:03", "4:56.", ".5",
                     "1e3", "4:56.789 ", "4:56.789\n", "nan", "\u0664:56", "4;56", "1/2"):
            with self.subTest(text):
                self.assertRaises(ValueError, claims.parse, text)

    def test_a_claim_one_frame_off_is_within_one_frame(self):
        # A time is cut to the millisecond, so a claim a frame short may look a little shorter.
        frame = regions.frame_seconds("ntsc")
        for frames in range(100, 200):
            for off, within in ((-2, False), (-1, True), (0, True), (1, True), (2, False)):
                written = claims.clock((frames + off) * frame)
                claim = claims.parse(written)
                self.assertEqual(claims.holds(claim, frames, frames * frame, 1, "ntsc"), within, (frames, off))

    def test_category_files(self):
        good = {"name": "x", "region": "ntsc", "splits": {"a": "press:T", "b": "pc=C000"}, "interval": "a..b"}
        self.assertEqual(categories.Category(good, "").splits, good["splits"])
        bad = [
            {"nmae": "x"}, {"name": ""}, {"name": 5}, {"region": "usa"}, {"rom-sha256": []}, {"rom-sha256": ["12"]},
            {"rom-sha256": "0" * 64}, {"splits": {}}, {"splits": {"a b": "press:T"}}, {"splits": {"a": 5, "b": "x"}},
            {"splits": {"a": "press:T"}}, {"interval": "a"}, {"interval": "a..a"}, {"interval": "a..c"},
            {"interval": ["a", "b"]}, {"input-rules": []}, {"input-rules": {"resets": False}},
            {"input-rules": {"reset": 0}}, {"input-rules": {"reset": "no"}},
            {"input-rules": {"max-presses-per-second": 15}},
            {"input-rules": {"max-presses-per-second": {"X": 15}}},
            {"input-rules": {"max-presses-per-second": {"A": 1.5}}},
            {"input-rules": {"max-presses-per-second": {"A": True}}},
        ]
        for change in bad:
            with self.subTest(change):
                self.assertRaises(categories.CategoryError, categories.Category, dict(good, **change), "")
        for key in good:
            with self.subTest(missing=key):
                short = {k: v for k, v in good.items() if k != key}
                self.assertRaises(categories.CategoryError, categories.Category, short, "")
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, "category.json")
            text = json.dumps(good)
            for broken in ("{", text[:-1] + ', "name": "y"}', "[]", '"x"'):
                with open(path, "w") as f:
                    f.write(broken)
                self.assertRaises(categories.CategoryError, categories.load, path)
            with open(path, "w") as f:
                f.write(text)
            self.assertEqual(categories.load(path).sha256, hashlib.sha256(text.encode()).hexdigest())

    def test_the_example_in_the_documentation_loads(self):
        with open(os.path.join(ROOT, "docs", "speedrun.md"), encoding="utf-8") as f:
            example = f.read().split("```json\n")[1].split("```")[0]
        self.assertTrue(categories.Category(json.loads(example), "").has_rules())

    def movie(self, *lines):
        return movies.parse("\n".join(("rnm 1", "region ntsc") + lines) + "\n")

    def test_the_input_that_events_leave(self):
        # Frames begin on cycles 0, 100 and 200, and the replay ends on 300.
        movie = self.movie(
            "f . %s -" % A, "f . %s -" % BLANK, "f . %s -" % BLANK,
            "e 0 . ......B. ........",    # overwrites frame 0 before it is seen
            "e 50 . ......B. ........",   # no change
            "e 60 . ....T... ........",   # overwritten before it is seen
            "e 60 . ........ ........",
            "e 150 r ........ ........",
            "e 250 p ........ ........",
            "e 300 . ....T... ........")  # after the end
        spans = movies.timeline(movie, [0, 100, 200, 300], 300)
        off = (0, 0)
        self.assertEqual(spans, [
            [movies.Span(0, (2, 0), False, False), movies.Span(60, off, False, False)],
            [movies.Span(0, off, False, False), movies.Span(50, off, True, False)],
            [movies.Span(0, off, False, False), movies.Span(50, off, False, True)],
        ])
        self.assertEqual(movies.changes_inside(spans), [(0, 60), (1, 50), (2, 50)])
        self.assertEqual(movies.resets(spans), [(1, "reset"), (2, "power cycle")])
        self.assertEqual(movies.presses(spans)[0]["T"], [])

    def test_a_movie_of_events_alone(self):
        movie = self.movie("e 50 . .......A ........", "e 210 . ........ ........")
        spans = movies.timeline(movie, [0, 100, 200], 211)
        # Without `f` lines a frame does not release the button.
        self.assertEqual([[s.pads[0] for s in each] for each in spans], [[0, 1], [1], [1, 0]])
        self.assertEqual(movies.presses(spans)[0]["A"], [0])

    def test_presses_in_a_second(self):
        # 60 NTSC frames last 0.9983 s: presses 59 frames apart are in one second, 60 apart are not.
        self.assertEqual([regions.frames_per_second(r) for r in regions.REGIONS], [60, 50, 50])
        self.assertEqual(movies.most_in_a_second([0, 59], "ntsc"), 2)
        self.assertEqual(movies.most_in_a_second([0, 60], "ntsc"), 1)
        self.assertEqual(movies.most_in_a_second([0, 50], "pal"), 1)
        self.assertEqual(movies.most_in_a_second([], "ntsc"), 0)
        self.assertEqual(movies.too_fast([0, 59], 1, "ntsc"), [(0, 59)])
        self.assertEqual(movies.too_fast([0, 60], 1, "ntsc"), [])
        self.assertEqual(movies.too_fast([0, 2, 4, 200, 202], 1, "ntsc"), [(0, 4), (200, 202)])

    def test_a_judgement_needs_every_check(self):
        for left_out in verdict.CHECKS:
            judgement = verdict.Judgement()
            for name in verdict.CHECKS:
                if name != left_out:
                    judgement.passed(name)
            self.assertEqual(judgement.verdict(), "INCONCLUSIVE")
            judgement.passed(left_out)
            self.assertEqual(judgement.verdict(), "VERIFIED")
            judgement.failed(left_out, "")
            self.assertEqual(judgement.verdict(), "REJECTED")


if __name__ == "__main__":
    unittest.main()
