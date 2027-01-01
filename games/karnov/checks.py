"""What was found out about Karnov, as checks: python3 -m tools.kit check games/karnov IMAGE"""
from tools.kit.checks import Check

from . import movie, prefix, route

CHECKS = [
    Check("route", route.check, {"mode_calls": 22, "camera": 2496, "setup": 14, "live": 376, "death": 544, "after_load": 3430, "frames": 3639},
          "least frames of the ordinary way through stage 9, under the premises in README.md"),
    Check("replay", movie.replay, {"start": 64, "end": 6262, "text": 6332, "frames": 6199, "clocks": 2215311840},
          "the time of win.rnm, from the first Start to the ending", slow=True),
    Check("ordinary", movie.ordinary, {"start": 64, "end": 4952, "text": 5022, "frames": 4889, "clocks": 1747162380},
          "the time of ordinary.rnm, the fastest run that plays stage 9 to its end", slow=True),
    Check("jump", movie.jump, {"start": 64, "end": 1548, "text": 1618, "frames": 1485, "clocks": 530688516},
          "the time of runs/karnov-1485.rnm, which jumps from stage 3 to the ending", slow=True),
    Check("phases", movie.phases, {"tried": 24, "ends": [
        "0/0/0", "0/0/1", "0/0/2", "0/0/3", "1/0/0", "1/0/1", "1/0/2", "1/0/3", "1/1/0", "1/1/1", "1/1/2", "1/1/3",
        "2/0/0", "2/0/1", "2/0/2", "2/0/3", "2/1/0", "2/1/1", "2/1/2", "2/1/3"]},
          "the ways for the clocks to stand at power-on (dot-offset/get-first/alignment) in which that run works", slow=True),
    Check("trace", movie.trace, {"camera": 2496, "init": 5235, "setup": 14, "live": 470, "death": 544, "nmi": 13, "sprite": 20315,
                                 "hit": 23964, "wait": 28376, "ram": "5ad16a95e99894c9"},
          "win.rnm goes the ordinary way, and keeps to the times that rules.py assumes", slow=True),
    Check("openings", movie.openings, {"openings": 6, "starts": 54},
          "from power-on to play, for each stage and each way in which the clocks can stand", slow=True),
    Check("prefix", prefix.check, {"frames": 222, "power_on": 270, "first_input": 210, "states": 118027},
          "no input ends the game in fewer frames from Start, on any stage", slow=True),
]
