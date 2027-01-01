# same.py EXE LIST FRAMES [FIRST STEP]: blocks against single cycles on real games: pictures, sound, state
import re, subprocess, sys, tempfile, time
from pathlib import Path
sys.path.insert(0, 'tools/bench'); import speed
exe, listing, frames = sys.argv[1], sys.argv[2], int(sys.argv[3]); first, step = (int(sys.argv[4]), int(sys.argv[5])) if len(sys.argv) > 5 else (0, 1)
folder = Path('/games/nes-zips'); bad = n = empty = 0; t0 = time.time()
with tempfile.TemporaryDirectory() as t:
    t = Path(t); rom, movie = t / 'g.nes', t / 'g.fm2'
    for name in list(speed.games('', listing))[first::step]:
        z = folder / (name + '.zip')
        if not z.exists(): name = speed.title(name); z = folder / (name + '.zip')
        if not z.exists(): continue
        rom.write_bytes(speed.image(z)); movie.write_text(speed.buttons(frames, 5, speed.is_pal(name)), encoding='utf-8'); got = []
        for more in ([], ['--coverage', str(t / 'c')]):
            o = subprocess.run([exe, 'run', str(rom), '--frames', str(frames), '--movie', str(movie), '--force', '--hash-every', '1', '--save-state', str(t / 's'), '--wav', str(t / 'w'), *more], capture_output=True, text=True)
            pics = [l for l in o.stdout.splitlines() if 'sha256' in l]
            got.append((o.returncode, pics, (t / 's').read_bytes() if (t / 's').exists() else b'', (t / 'w').read_bytes() if (t / 'w').exists() else b''))
            for f in 'sw': (t / f).unlink(missing_ok=True)
        a, b = got; n += 1
        if a[0] != 0 or len(a[1]) != frames or len(a[3]) < 1000: empty += 1; print('EMPTY', name, 'exit', a[0], b[0], 'pictures', len(a[1]), 'sound', len(a[3]), o.stderr[-200:], flush=True)
        if a != b:
            bad += 1; k = next((i for i, (x, y) in enumerate(zip(a[1], b[1])) if x != y), None)
            print('DIFFERS', name, 'picture', k, 'state', a[2] == b[2], 'sound', a[3] == b[3], 'exit', a[0], b[0], len(a[1]), len(b[1]), flush=True)
        if time.time() - t0 > 520: print('stopped after', n); break
print(f'{n} games compared, {bad} differ, {empty} without a full run, {len(got[0][1])} pictures in the last')
