"""Commercial-game search test for Super Mario Bros. (World).

Not named `test_*.py` so it never runs in the ordinary test suite or CI.
Run manually via `tools/builder.sh games` (requires `RATNES_GAMES`).
"""
import os
import re
import time
import unittest

from harness import ratnes

ROM_NAME = "Super Mario Bros. (World).nes"
FM2_NAME = "smb-warps-happylee.fm2"
START_FRAMES = 195
# Level 1-1 starts at page $006D = 0x00, pixel $0086 = 0x28.
# Target 0x0029 (first rightward pixel step from standstill) completes within
# ~2.3 minutes on the builder with the default --max-states 20000.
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


def _peek_pos(rom, fm2, frame_count):
    done = ratnes(
        "run", rom,
        "--movie", fm2,
        "--frames", frame_count,
        "--peek", "006D,0086,000E",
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
        rom, fm2 = self.need_games()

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
            timeout=600,
        )
        elapsed = time.perf_counter() - t0
        stdout = proc.stdout.decode("utf-8")
        self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace") + stdout)

        m = re.search(r"^found depth (\d+) moves (.*)$", stdout, re.MULTILINE)
        self.assertIsNotNone(m, stdout)
        search_depth = int(m.group(1))
        search_moves = m.group(2)

        total_states = 0
        total_expanded = 0
        for line in stdout.splitlines():
            lm = re.match(r"^depth \d+ states (\d+) expanded (\d+) duplicates (\d+) avoided (\d+)$", line)
            if lm:
                total_states += int(lm.group(1))
                total_expanded += int(lm.group(2))

        # Replay the published run from START_FRAMES to find when it reaches TARGET_VAL.
        pub_frames = None
        for delta in range(0, 120):
            pos, status = _peek_pos(rom, fm2, START_FRAMES + delta)
            if status != 0x0B and pos >= TARGET_VAL:
                pub_frames = delta
                break
        self.assertIsNotNone(pub_frames, f"published run did not reach {TARGET_HEX} within 120 frames")

        print(f"\n[SMB search target=0x{TARGET_HEX} from frame {START_FRAMES}]")
        print(stdout.rstrip())
        print(
            f"elapsed={elapsed:.2f}s states={total_states} expanded={total_expanded} "
            f"states/s={total_states / max(elapsed, 1e-9):.1f} "
            f"expanded/s={total_expanded / max(elapsed, 1e-9):.1f}"
        )
        print(f"published_run_frames={pub_frames} search_depth={search_depth} moves={search_moves}")
        if search_depth < pub_frames:
            print(f"FINDING: search reached 0x{TARGET_HEX} in {search_depth} frames, {pub_frames - search_depth} frame(s) faster than published run!")

        self.assertLessEqual(search_depth, pub_frames)


if __name__ == "__main__":
    unittest.main()
