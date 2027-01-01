# relay.py EXE LIST FRAMES EVERY JOBS[,JOBS...]: replays one run in segments side by side (experiment).
# First pass: one process plays the run and saves the state after every EVERY frames. Second pass: a process for each
# segment loads the state at its start, plays its frames and saves; each end must be the next start, byte for byte.
import os, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
sys.path.insert(0, 'tools/bench'); import speed
F = Path('/games/nes-zips'); EXE, LIST, N, EVERY = sys.argv[1], sys.argv[2], int(sys.argv[3]), int(sys.argv[4])
JOBS = [int(j) for j in sys.argv[5].split(',')]
print('processors', os.cpu_count(), 'usable', len(os.sched_getaffinity(0)), 'quota', (Path('/sys/fs/cgroup/cpu.max').read_text().strip() if Path('/sys/fs/cgroup/cpu.max').exists() else '?'))
def pipe(rom, movie, lines):
    t = time.time()
    p = subprocess.run([EXE, 'pipe', str(rom), '--movie', str(movie), '--force'], input=('\n'.join(lines) + '\nquit\n').encode(), capture_output=True)
    return time.time() - t, p.stdout, p.stderr
def cut(text, first, count):
    lines = text.splitlines(); head = [l for l in lines if not l.startswith('|')]; body = [l for l in lines if l.startswith('|')]
    return '\n'.join(head + body[first:first + count]) + '\n'
with tempfile.TemporaryDirectory(dir='/dev/shm' if Path('/dev/shm').exists() else None) as t:
    t = Path(t)
    for name in speed.games('', LIST):
        rom = t / 'g.nes'; rom.write_bytes(speed.image(F / (name + '.zip'))); text = speed.buttons(N, 5, speed.is_pal(name))
        whole = t / 'g.fm2'; whole.write_text(text, encoding='utf-8'); pal = speed.is_pal(name)
        parts = N // EVERY; lines = []
        for k in range(parts): lines += ['skip_movie %d' % EVERY, 'save %s' % (t / ('s%d' % (k + 1)))]
        plain = pipe(rom, whole, ['skip_movie %d' % (parts * EVERY)])
        first = pipe(rom, whole, lines)
        if not (t / ('s%d' % parts)).exists(): print(name, 'first pass failed', first[1][-300:], first[2][-300:]); continue
        for k in range(parts): (t / ('m%d.fm2' % k)).write_text(cut(text, k * EVERY, EVERY), encoding='utf-8')
        def part(k):
            e = t / ('e%d' % (k + 1)); e.unlink(missing_ok=True)
            r = pipe(rom, t / ('m%d.fm2' % k), (['load %s' % (t / ('s%d' % k))] if k else []) + ['skip_movie %d' % EVERY, 'save %s' % e])
            return e.exists() and e.read_bytes() == (t / ('s%d' % (k + 1))).read_bytes(), r
        rate = (50 if pal else 60); out = '%-46s one process %6.1fx ' % (name[:46], parts * EVERY / rate / plain[0])
        for j in JOBS:
            a = time.time()
            with ThreadPoolExecutor(j) as pool: got = list(pool.map(part, range(parts)))
            b = time.time() - a; same = sum(g[0] for g in got)
            out += ' %d jobs %6.1fx (%d of %d ends equal)' % (j, parts * EVERY / rate / b, same, parts)
            if same < parts and j == JOBS[0]: bad = next(g for g in got if not g[0]); print('   first bad', bad[1][1][-200:], bad[1][2][-200:])
        print(out, 'state %d bytes' % (t / 's1').stat().st_size, flush=True)
        for f in t.iterdir(): f.unlink()
