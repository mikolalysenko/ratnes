"""What was found out about Castlevania III, as checks: python3 -m tools.kit check games/castlevania3 IMAGE"""
from tools.kit.checks import Check

from . import runs

CHECKS = [
    Check("image", runs.image, {"mapper": 5, "prg": 262144, "chr": 131072}, "the cartridge: an MMC5 with 256 KiB of program and 128 KiB of pictures"),
    Check("credits", runs.credits, {"start": 5, "credits": 15893, "last": 20122},
          "runs/castlevania3-15889.rnm goes from the Clock Tower to the staff credits, which run to their last screen", slow=True),
    Check("phases", runs.phases, {"tried": 24, "ends": ["0/0/0", "0/0/1", "0/0/2", "0/0/3"], "frames": [15893]},
          "the ways for the clocks to stand at power-on (dot-offset/get-first/alignment) in which that run works", slow=True),
]
