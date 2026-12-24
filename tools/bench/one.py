"""Runs racecheck on single games: one.py EXE MODE FRAMES NAME .. (the start or a part of a title)."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import speed

exe, mode, frames, *names = sys.argv[1:]
folder = Path(os.environ.get("RATNES_GAMES", "/games")) / "nes-zips"
titles = sorted(p.stem for p in folder.glob("*.zip"))
seed = os.environ.get("SEED", "5")
for name in names:
    found = [t for t in titles if t.startswith(name)] or [t for t in titles if name in t]
    if not found:
        sys.exit(f"no game is called {name}")
    title = found[0]
    with tempfile.TemporaryDirectory() as temp:
        rom = Path(temp) / "game.nes"
        rom.write_bytes(speed.image(folder / (title + ".zip")))
        print("==", title, flush=True)
        subprocess.run([exe, mode, str(rom), frames, seed])
