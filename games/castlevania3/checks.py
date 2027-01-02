"""What was found out about Castlevania III, as checks: python3 -m tools.kit check games/castlevania3 IMAGE"""
from tools.kit.checks import Check

from . import prefix, runs

CHECKS = [
    Check("image", runs.image, {"mapper": 5, "prg": 262144, "chr": 131072}, "the cartridge: an MMC5 with 256 KiB of program and 128 KiB of pictures"),
    Check("title", runs.title, {"start": 10, "play": 301, "frames": 292},
          "from the first Start to play, both frames included, by replay on ratnes"),
    Check("prefix", prefix.check, {"steps": 289, "states": 46422},
          "first play or ending admitted by the menu model, in completed handler steps", slow=True),
    Check("credits", runs.credits, {"start": 5, "credits": 13762, "last": 17991},
          "runs/castlevania3-13758.rnm goes from the Clock Tower to the staff credits, which run to their last screen", slow=True),
    Check("phases", runs.phases, {"tried": 24, "ends": ["0/0/0"], "frames": [13762]},
          "the ways for the clocks to stand at power-on (dot-offset/get-first/alignment) in which that run works", slow=True),
]
