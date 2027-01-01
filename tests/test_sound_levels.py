"""The levels of the five sound channels in every CPU cycle, against a simulation of the 2A03 transistor by transistor.

tools/hwtests/sound.py made the recordings and says what is in them. Each line is played to the sound chip alone: the same
writes and sample bytes in the same cycles. What comes out has to change in the same cycles and to the same levels."""
import os
import subprocess
import sys
import unittest

from harness import APUCHECK

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.join(HERE, "..", "tools", "hwtests")
sys.path.insert(0, TOOLS)
import sound

CHANNELS = ("pulse 1", "pulse 2", "triangle", "noise", "samples")


def script(cycles, shift, events):
    """The commands for apucheck, and the cycles in which something is written."""
    commands, busy, now = ["noise " + shift], [], 0
    for event in events:
        at, what = event.split(":")
        at = int(at)
        if at >= cycles:
            break
        if not busy or busy[-1] != at:
            if busy:
                commands += ["c 1", "lv"]
                now = busy[-1] + 1
            if at > now:
                commands.append("trace %d" % (at - now))
            busy.append(at)
        commands.append("w %s %s" % tuple(what.split("=")) if "=" in what else "supply " + what)
    commands += ["c 1", "lv", "trace %d" % (cycles - busy[-1] - 1)]
    return commands, busy


def play(cycles, shift, events):
    """The changes of the five levels: (cycle, levels), each in the cycle that it shows after."""
    commands, busy = script(cycles, shift, events)
    done = subprocess.run([APUCHECK], input=("\n".join(commands) + "\n").encode(), capture_output=True, timeout=60)
    if done.returncode:
        raise AssertionError(done.stderr.decode(errors="replace"))
    levels, busy = [], iter(busy)
    for line in done.stdout.decode().splitlines():
        numbers = [int(x) for x in line.split()]
        levels.append((numbers[0] - 1, numbers[1:]) if len(numbers) == 6 else (next(busy), numbers))
    return levels


class SoundLevelTests(unittest.TestCase):
    def check(self, *groups):
        seen, wrong = 0, []
        with open(os.path.join(TOOLS, "sound_expected.txt"), encoding="ascii") as f:
            for line in f:
                name, cycles, shift, *rest = line.split()
                if name.split("-")[0] not in groups:
                    continue
                seen += 1
                levels = play(int(cycles), shift, rest[5:])
                for k, channel in enumerate(CHANNELS):
                    if sound.digest([(cycle, now[k]) for cycle, now in levels]) != rest[k]:
                        wrong.append("%s: %s" % (name, channel))
        self.assertGreater(seen, 0)
        self.assertEqual(wrong, [], "%d programs" % seen)

    def test_random_programs(self):
        self.check("pulse", "triangle", "noise", "samples", "all")

    def test_length_counter_at_a_clock(self):
        self.check("length")

    def test_envelope_at_a_clock(self):
        self.check("envelope")

    def test_sweep_at_a_clock(self):
        self.check("sweep")

    def test_linear_counter_at_a_clock(self):
        self.check("linear")


if __name__ == "__main__":
    unittest.main()
