"""What was found out about Mike Tyson's Punch-Out!!, as checks: python3 -m tools.kit check games/punchout IMAGE"""
from tools.kit.checks import Check

from . import runs

CHECKS = [
    Check("image", runs.image, {"mapper": 9, "prg": 131072, "chr": 131072}, "the cartridge: an MMC2 with 128 KiB for each processor"),
    Check("credits", runs.credits, {"tried": 24, "ends": [926]},
          "runs/punchout-926.rnm shows the staff credits in the same frame, however the clocks stand at power-on", slow=True),
    Check("fight", runs.fight, {"tried": 24, "ends": [5856], "text": [9779]},
          "runs/punchout-5856.rnm beats Tyson and comes to THE END in the same frames, however the clocks stand at power-on", slow=True),
]
