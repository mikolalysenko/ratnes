"""Runs racecheck on single games: one.py EXE MODE FRAMES NAME .. (the start or a part of a title)."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import speed

exe, mode, frames, *names = sys.argv[1:]
folder = Path(os.environ.get("RATNES_GAMES", "/games")) / "nes-zips"
seed = os.environ.get("SEED", "5")
more = os.environ.get("MORE", "").split()
for name in names:
    title = speed.title(name)
    with tempfile.TemporaryDirectory() as temp:
        rom = Path(temp) / "game.nes"
        rom.write_bytes(speed.image(folder / (title + ".zip")))
        print("==", title, flush=True)
        subprocess.run([exe, mode, str(rom), frames, seed, *more])
