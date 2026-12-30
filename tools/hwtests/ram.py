"""Writes the RAM that ratnes has after the test ROM, in hexadecimal, for score.py's --ram: ram.py RATNES [OPTIONS...]"""
import os
import sys
import tempfile

import build
import score

with tempfile.TemporaryDirectory() as folder:
    rom = os.path.join(folder, "tests.nes")
    with open(rom, "wb") as f:
        f.write(build.Rom(build.all_cases(), build.look_up(build.read_expected())).image())
    print(score.run_ratnes(sys.argv[1], rom, 6000, *sys.argv[2:]).hex())
