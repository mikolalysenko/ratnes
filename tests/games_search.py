"""Commercial-game search test for Super Mario Bros. (World).

Not named `test_*.py` so it never runs in the ordinary test suite or CI.
Run manually via `tools/builder.sh games` (requires `RATNES_GAMES`).
"""
import os
import re
import resource
import tempfile
import time
import unittest

from harness import ratnes

ROM_NAME = "Super Mario Bros. (World).nes"
FM2_NAME = "smb-warps-happylee.fm2"
START_FRAMES = 195
# Level 1-1 starts at page $006D = 0x00, pixel $0086 = 0x28.
# Target 0x0029, the first rightward pixel step from standstill. Allow time
# for both graph production and the independent replay of all transitions.
TARGET_HEX = "0029"
TARGET_VAL = int(TARGET_HEX, 16)
BUTTONS = "-,R,RB,RA,RBA,A,B,L"
MAX_DEPTH = 40
MAX_STATES = 20000


def _game_files():
    games_dir = os.environ.get("RATNES_GAMES", "")
    if not games_dir:
        return None, None
    return os.path.join(games_dir, ROM_NAME), os.path.join(games_dir, FM2_NAME)


def _peek_pos(rom, fm2, frame_count, *, save=None):
    done = ratnes(
        "run", rom,
        "--movie", fm2,
        "--frames", frame_count,
        "--peek", "006D,0086,000E",
        *(["--save-state", save] if save is not None else []),
        timeout=300,
    )
    if done.returncode != 0:
        raise RuntimeError(done.stderr.decode(errors="replace"))
    vals = {}
    for line in done.stdout.decode("utf-8").splitlines():
        if line.startswith("peek "):
            k, v = line[5:].split("=", 1)
            vals[k] = int(v, 16)
    return (vals["006D"] << 8) | vals["0086"], vals["000E"]


class SmbSearch(unittest.TestCase):
    def need_games(self):
        rom, fm2 = _game_files()
        if not rom or not os.path.exists(rom):
            self.skipTest(f"missing {ROM_NAME} in RATNES_GAMES")
        if not fm2 or not os.path.exists(fm2):
            self.skipTest(f"missing {FM2_NAME} in RATNES_GAMES")
        return rom, fm2

    def test_search_beats_or_matches_published_run(self):
        self.compare_with_run()

    def test_search_with_hint(self):
        self.compare_with_run("R,R,R,RB,R,R")

    def compare_with_run(self, hint=None):
        rom, fm2 = self.need_games()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        movie = os.path.join(tmp.name, "first-pixel.rnm")
        source = os.path.join(tmp.name, "published.bin")
        replay = os.path.join(tmp.name, "witness.bin")

        # The optimality clock can also start on pad 2. On #1715
        # its first split must agree with the pad-1-only split.
        clocks = ratnes("run", rom, "--movie", fm2, "--frames", START_FRAMES,
                        "--save-state", source,
                        "--split", "first=press:T", "--split", "either=press-any:T")
        self.assertEqual(clocks.returncode, 0, clocks.stderr)
        splits = dict(re.findall(rb"^split (\w+) (.*)$", clocks.stdout, re.MULTILINE))
        self.assertEqual(splits[b"first"], splits[b"either"])
        self.assertIn(b"at=start frame=40 ", splits[b"either"])

        t0 = time.perf_counter()
        proc = ratnes(
            "search", rom,
            "--start-movie", fm2,
            "--start-frames", START_FRAMES,
            "--buttons", BUTTONS,
            "--goal", f"ge:006D+0086:{TARGET_HEX}",
            "--avoid", "eq:000E:0B",
            "--max-depth", MAX_DEPTH,
            "--max-states", MAX_STATES,
            *(("--hint", hint) if hint else ()),
            "--write-movie", movie,
            timeout=1150,
        )
        elapsed = time.perf_counter() - t0
        # The builder is Linux. In a standalone run this is the largest
        # peak among the clock check and the search, in KiB.
        peak_kib = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
        stdout = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace") + stdout)

        m = re.search(r"^found depth (\d+) moves (.*)$", stdout, re.MULTILINE)
        self.assertIsNotNone(m, stdout)
        search_depth = int(m.group(1))
        search_moves = m.group(2)
        self.assertIn("Rules: --goal ge:006D+0086:0029 --avoid eq:000E:0B", stdout)
        self.assertIn("replays every recorded edge", stdout)
        self.assertIn("Prefix replay and the search must agree on the same CPU clock", stdout)
        self.assertIn("CPU clock checked on the prefix and every replayed edge.", stdout)
        self.assertIn("Boot checked from image bytes, selected region and zero-fill settings.", stdout)
        self.assertIn("Controller 2 is released and Reset is off", stdout)
        self.assertEqual(len(search_moves.split(",")), search_depth)
        self.assertLessEqual(set(search_moves.split(",")), set(BUTTONS.split(",")))

        # Check the actual output file through the independent host replay
        # path, including the root and the goal in the avoid condition.
        for d in range(search_depth + 1):
            x, status = _peek_pos(rom, movie, START_FRAMES + d, save=replay if d == 0 else None)
            self.assertNotEqual(status, 0x0B, d)
            self.assertEqual(x >= TARGET_VAL, d == search_depth, d)
            if d == 0:
                self.assertEqual(x, 0x28)
                # The emitted RNM must preserve the entire published root.
                with open(source, "rb") as src, open(replay, "rb") as dst:
                    original = src.read()
                    self.assertTrue(original)
                    self.assertTrue(original == dst.read(), "prefix state changed on RNM replay")

        total_states = 0
        total_expanded = 0
        layers = []
        for line in stdout.splitlines():
            lm = re.match(r"^depth \d+ states (\d+) expanded (\d+) duplicates (\d+) avoided (\d+)$", line)
            if lm:
                layers.append(int(lm.group(1)))
                total_states += int(lm.group(1))
                total_expanded += int(lm.group(2))
        # How many states are distinct depends on the dot in which the game sees a flag of $2002.
        # The fourth layer has 1404, 1383, 1384 or 1396, by the start's dot and by whether the
        # first cycle gets or puts. When reads of $2002 moved to their own master clock, the same
        # four figures went to other starts.
        self.assertEqual(layers[:5], [8, 48, 271, 1396, 6219])
        self.assertEqual(search_moves, "R,R,R,RB,R,R")
        self.assertEqual(total_expanded, 13794 if hint else 28026)

        # Replay the published run from START_FRAMES to find when it reaches TARGET_VAL.
        pub_frames = None
        for delta in range(0, 120):
            pos, status = _peek_pos(rom, fm2, START_FRAMES + delta)
            self.assertNotEqual(status, 0x0B, delta)
            if pos >= TARGET_VAL:
                pub_frames = delta
                break
        self.assertIsNotNone(pub_frames, f"published run did not reach {TARGET_HEX} within 120 frames")

        print(f"\n[SMB search target=0x{TARGET_HEX} from frame {START_FRAMES}]")
        print(stdout.rstrip())
        print(f"peak_child_rss_kib={peak_kib}")
        print(
            f"elapsed={elapsed:.2f}s states={total_states} expanded={total_expanded} "
            f"states/s={total_states / max(elapsed, 1e-9):.1f} "
            f"expanded/s={total_expanded / max(elapsed, 1e-9):.1f}"
        )
        print(f"published_run_frames={pub_frames} search_depth={search_depth} moves={search_moves}")
        if search_depth < pub_frames:
            print(f"FINDING: search reached 0x{TARGET_HEX} in {search_depth} frames, {pub_frames - search_depth} frame(s) faster than published run!")

        self.assertLessEqual(search_depth, pub_frames)
        self.assertEqual(search_depth, 6)

    def test_beam_search_to_second_screen(self):
        rom, fm2 = self.need_games()
        beam_target_hex = "0100"
        beam_target_val = int(beam_target_hex, 16)
        beam_width = 48

        with tempfile.TemporaryDirectory() as tmp_dir:
            out_movie = os.path.join(tmp_dir, "smb_beam.rnm")
            t0 = time.perf_counter()
            proc = ratnes(
                "search", rom,
                "--start-movie", fm2,
                "--start-frames", START_FRAMES,
                "--buttons", BUTTONS,
                "--goal", f"ge:006D+0086:{beam_target_hex}",
                "--avoid", "eq:000E:0B",
                "--max-depth", 400,
                "--max-states", MAX_STATES,
                "--beam", beam_width,
                "--score", "006D+0086+0400",
                "--write-movie", out_movie,
                timeout=900,
            )
            elapsed = time.perf_counter() - t0
            stdout = proc.stdout.decode("utf-8")
            self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace") + stdout)

            m = re.search(r"^found depth (\d+) frames (\d+) moves (.*)$", stdout, re.MULTILINE)
            self.assertIsNotNone(m, stdout)
            beam_depth = int(m.group(1))
            beam_frames = int(m.group(2))
            beam_moves = m.group(3)

            total_states = 0
            total_kept = 0
            total_expanded = 0
            for line in stdout.splitlines():
                lm = re.match(
                    r"^depth \d+ states (\d+) kept (\d+) best \S+ expanded (\d+) duplicates (\d+) avoided (\d+)$",
                    line,
                )
                if lm:
                    total_states += int(lm.group(1))
                    total_kept += int(lm.group(2))
                    total_expanded += int(lm.group(3))

            # Replay the movie the beam wrote as the certificate.
            replay = ratnes(
                "run", rom,
                "--movie", out_movie,
                "--peek", "006D,0086,000E",
                timeout=300,
            )
            self.assertEqual(replay.returncode, 0, replay.stderr.decode(errors="replace"))
            vals = {}
            for line in replay.stdout.decode("utf-8").splitlines():
                if line.startswith("peek "):
                    k, v = line[5:].split("=", 1)
                    vals[k] = int(v, 16)
            replayed_pos = (vals["006D"] << 8) | vals["0086"]
            replayed_status = vals["000E"]
            self.assertNotEqual(replayed_status, 0x0B, "beam movie ended dead")
            self.assertGreaterEqual(
                replayed_pos, beam_target_val,
                f"beam movie reached 0x{replayed_pos:04X}, below 0x{beam_target_hex}",
            )

        # Replay the published run from START_FRAMES to count its frames to the same goal.
        # Coarse step of 10 frames, then refine one frame at a time.
        pub_frames = None
        coarse = 0
        while coarse <= 400:
            pos, status = _peek_pos(rom, fm2, START_FRAMES + coarse)
            if status != 0x0B and pos >= beam_target_val:
                start_fine = max(0, coarse - 9)
                for delta in range(start_fine, coarse + 1):
                    p2, s2 = _peek_pos(rom, fm2, START_FRAMES + delta)
                    if s2 != 0x0B and p2 >= beam_target_val:
                        pub_frames = delta
                        break
                break
            coarse += 10
        self.assertIsNotNone(pub_frames, f"published run did not reach 0x{beam_target_hex} within 400 frames")

        diff = beam_frames - pub_frames
        print(f"\n[SMB beam search width={beam_width} target=0x{beam_target_hex} from frame {START_FRAMES}]")
        print(stdout.rstrip())
        print(
            f"elapsed={elapsed:.2f}s states={total_states} kept={total_kept} "
            f"expanded={total_expanded} expanded/s={total_expanded / max(elapsed, 1e-9):.1f}"
        )
        print(f"replayed_pos=0x{replayed_pos:04X} replayed_status=0x{replayed_status:02X}")
        print(f"beam_depth={beam_depth} beam_frames={beam_frames}")
        print(f"published_run_frames={pub_frames}")
        if diff < 0:
            print(f"difference={diff} frames (beam was {-diff} frame(s) faster than published run)")
        elif diff > 0:
            print(f"difference=+{diff} frames (beam was {diff} frame(s) slower than published run)")
        else:
            print("difference=0 frames (beam matched published run)")
        print(f"moves={beam_moves}")


if __name__ == "__main__":
    unittest.main()
