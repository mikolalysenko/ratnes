# hist.py: groups the sampled addresses of a function into stretches, with the calls and constants near them.
import subprocess, sys, collections
exe, name, file = sys.argv[1:4]
hits = {}
for line in open(file):
    p = line.split()
    if len(p) == 2 and "%" not in line and p[1].isdigit():
        hits[int(p[0], 16)] = int(p[1])
lo, hi = min(hits), max(hits) + 16
text = subprocess.run(["objdump", "-d", "-C", "-l", "--no-show-raw-insn", f"--start-address={lo:#x}", f"--stop-address={hi:#x}", exe], capture_output=True, text=True).stdout.splitlines()
total = sum(hits.values())
size = 160
bins = collections.Counter()
for a, n in hits.items():
    bins[(a - lo) // size] += n
want = [b for b, n in bins.most_common(9)]
for b in want:
    print(f"## {lo + b * size:x}: {100 * bins[b] / total:.1f}%")
    for t in text:
        t = t.strip()
        head = t.split(":")[0]
        try:
            a = int(head, 16)
        except ValueError:
            continue
        if lo + b * size <= a < lo + (b + 1) * size:
            print(f"{hits.get(a, 0):4} {t[:110]}")
