import subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
import speed
import os
exe, mode, frames, *names = sys.argv[1:]
folder = Path(os.environ.get("RATNES_GAMES", "/games")) / "nes-zips"
for name in names:
    title = next(speed.games(name))
    archive = folder / (title + ".zip")
    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "game.nes"
        path.write_bytes(speed.image(archive))
        print("==", title)
        print(subprocess.run([exe, mode, str(path), frames], capture_output=True, text=True).stdout, flush=True)
