"""Commercial-game timing test for Super Mario Bros. (World) using TASVideos
publication 1715 (`smb-warps-happylee.fm2`).

Not named `test_*.py` so it never runs in the ordinary test suite or CI.
Run inside the builder sandbox with:
    RATNES_TIMEOUT=2400 tools/builder.sh games TESTFLAGS='-k Timing'
"""
import os
import re
import unittest

from harness import ratnes

ROM_NAME = "Super Mario Bros. (World).nes"
FM2_NAME = "smb-warps-happylee.fm2"

# Per-level split conditions name game RAM beyond the three end-condition bytes that
# docs/optimality.md allows in this repository, so they are private, like the ROM: one
# "NAME EVENT" pair per line in RATNES_GAMES/smb-level-splits.txt, in route order. Without
# that file only the start, pair and end splits are checked.
SPLITS_NAME = "smb-level-splits.txt"


def _level_splits():
    games_dir = os.environ.get("RATNES_GAMES", "")
    path = os.path.join(games_dir, SPLITS_NAME) if games_dir else ""
    if not path or not os.path.exists(path):
        return []
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            parts = line.split()
            if len(parts) == 2 and not parts[0].startswith("#"):
                out.append((parts[0], parts[1]))
    return out


SPLIT_RE = re.compile(
    r"^split (\S+) at=(start|end) frame=(\d+) "
    r"start_master=(\d+) end_master=(\d+) master=(\d+) "
    r"time=(\d+:\d{2}:\d{2}\.\d{3}) exact=(\d+ \+ \d+/\d+ s)$"
)
INTERVAL_RE = re.compile(
    r"^interval (\S+)\.\.(\S+) from=(\S+):(start|end)@(\d+) to=(\S+):(start|end)@(\d+) "
    r"frames=(\d+) master=(\d+) time=(\d+:\d{2}:\d{2}\.\d{3}) exact=(\d+ \+ \d+/\d+ s)$"
)


def _game_files():
    games_dir = os.environ.get("RATNES_GAMES", "")
    if not games_dir:
        return None, None
    return os.path.join(games_dir, ROM_NAME), os.path.join(games_dir, FM2_NAME)


def _parse_timing(stdout_bytes):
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
                "exact": m.group(8),
            }
            continue
        m = INTERVAL_RE.match(line)
        if m:
            intervals[f"{m.group(1)}..{m.group(2)}"] = {
                "frames": int(m.group(9)),
                "master": int(m.group(10)),
                "time": m.group(11),
                "exact": m.group(12),
            }
    return splits, intervals


class SmbTiming(unittest.TestCase):
    def need_games(self):
        rom, fm2 = _game_files()
        if not rom or not os.path.exists(rom):
            self.skipTest(f"missing {ROM_NAME} in RATNES_GAMES")
        if not fm2 or not os.path.exists(fm2):
            self.skipTest(f"missing {FM2_NAME} in RATNES_GAMES")
        return rom, fm2

    def test_smb_warps_splits_and_interval(self):
        rom, fm2 = self.need_games()
        args = ["run", rom, "--movie", fm2, "--split", "start=press:T"]
        level_splits = _level_splits()
        for name, event in level_splits:
            args.extend(["--split", f"{name}={event}"])
        # Keep the broader lower-bound event visible in this replay.
        args.extend(["--split", "pair=ram:eq:0770:02,eq:075F:07"])
        args.extend(["--split", "end=ram:eq:0770:02,eq:075F:07,eq:075C:03"])
        args.extend(["--interval", "start..end"])

        ordered_names = ["start"] + [n for n, _ in level_splits] + ["end"]
        level_pairs = [
            (ordered_names[i], ordered_names[i + 1])
            for i in range(1, len(ordered_names) - 1)
        ]
        for a, b in level_pairs:
            args.extend(["--interval", f"{a}..{b}"])

        done = ratnes(*args, timeout=1800)
        self.assertEqual(done.returncode, 0, done.stderr.decode(errors="replace"))
        splits, intervals = _parse_timing(done.stdout)

        for name in ordered_names:
            self.assertIn(name, splits, f"missing split {name}")
        for i in range(len(ordered_names) - 1):
            a, b = ordered_names[i], ordered_names[i + 1]
            self.assertLessEqual(
                splits[a]["frame"],
                splits[b]["frame"],
                f"split {a} (frame {splits[a]['frame']}) after {b} (frame {splits[b]['frame']})",
            )
        self.assertIn("start..end", intervals)
        # This equality concerns #1715 only. Other routes need a separate check.
        self.assertIn("pair", splits)
        self.assertEqual(splits["pair"], splits["end"])

        print("\nSMB splits (smb-warps-happylee.fm2):")
        for name in ordered_names:
            s = splits[name]
            print(
                f"  {name:<5} at={s['at']:<5} frame={s['frame']:>5} "
                f"start={s['start_master']:>10} end={s['end_master']:>10} "
                f"time={s['time']} exact={s['exact']}"
            )

        iv = intervals["start..end"]
        print(
            f"\nInterval start..end: frames={iv['frames']} master={iv['master']} "
            f"time={iv['time']} exact={iv['exact']}"
        )

        print("\nLevel durations (enter -> next):")
        for a, b in level_pairs:
            lv = intervals[f"{a}..{b}"]
            print(
                f"  {a} -> {b:<3}: frames={lv['frames']:>4}  mod 21={lv['frames'] % 21:>2}  "
                f"master={lv['master']:>10}  time={lv['time']}"
            )


if __name__ == "__main__":
    unittest.main()
