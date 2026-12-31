# samewav.py NEW OLD LIST FRAMES: the same sound files from two builds
import subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, 'tools/bench'); import speed
new, old, listing, frames = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]; bad = n = 0
with tempfile.TemporaryDirectory() as t:
    t = Path(t); rom, movie = t / 'g.nes', t / 'g.fm2'
    for k, name in enumerate(speed.games('', listing)):
        z = Path('/games/nes-zips') / (name + '.zip')
        if not z.exists(): z = Path('/games/nes-zips') / (speed.title(name) + '.zip')
        rom.write_bytes(speed.image(z)); movie.write_text(speed.buttons(int(frames), 5, speed.is_pal(name)), encoding='utf-8'); got = []
        more = ['--console', 'famicom'] if k % 3 == 1 else []
        for exe in (new, old):
            o = subprocess.run([exe, 'run', str(rom), '--frames', frames, '--movie', str(movie), '--force', '--wav', str(t / 'w'), *more], capture_output=True, text=True)
            got.append((t / 'w').read_bytes() if (t / 'w').exists() else o.stderr[-200:]); (t / 'w').unlink(missing_ok=True)
        n += 1
        if got[0] != got[1] or len(got[0]) < 1000: bad += 1; print('DIFFERS', name, more, len(got[0]), len(got[1]), got[0][:100] if isinstance(got[0], str) else '')
print(n, 'games,', bad, 'differ,', len(got[0]), 'bytes in the last')
