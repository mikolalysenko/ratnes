#!/usr/bin/env python3
"""edrops.py CONFIG IMAGE CELL [CELL ..] [--temp CELL ..]: `edrop` lines for bytes whose sets creep (the writer's line CREEPS; cells in hex, e.g. 0EB 73D).
A routine that neither reads nor writes a byte, nor does anything it calls, need not know its value at the start: the caller keeps its own over the call.
If the contract knows it all the same, every new value of the caller sends the whole routine round once more. Prints one line `edrop ROUTINE CELL ..` for each
JSR target and each `segment` start whose code cannot reach the byte; lines that the config already has are left out. Add them at the end of the config.
--temp, for scratch bytes such as 00EB: also routines that touch the byte but on every way write it before they read it. If such a routine leaves without a store,
the caller no longer knows the byte, so only for bytes that nobody needs after the call.
Facts are only dropped, so a wrong line can make a book wider or keep it from closing, but never wrong; compare bound and exits, the checker decides.
Read from the code: direct, zero page and indexed operands (abs,X covers 256 bytes at 0200-03FF, sprites and picture buffers, 16 at 0700-077F, else 48; zp,X 24, as the tables of the object slots have 22 places); (zp),Y counts as 0500-06CF and, for safety, 0300-04FF."""
import sys
def main():
    arg = sys.argv[3:]; k = arg.index('--temp') if '--temp' in arg else len(arg); temp = [int(c, 16) for c in arg[k + 1:]]; cfg, img, cells = sys.argv[1], sys.argv[2], [int(c, 16) for c in arg[:k]] + temp; rom = open(img, 'rb').read()[16:16 + 32768]; b = lambda a: rom[(a - 0x8000) & 0x7FFF]
    op = {}; mode = {}; skip = {}; have = {}; segs = {}
    for l in open(cfg):
        w = l.split()
        if not w: continue
        if w[0] == 'op': op[int(w[1])] = w[2]; mode[int(w[1])] = w[3]
        elif w[0] == 'edrop': have.setdefault(int(w[1]), set()).update(map(int, w[2:]))
        elif w[0] == 'segment': segs[int(w[1])] = int(w[2])
    ln = {'imp': 1, 'acc': 1, 'imm': 2, 'zp': 2, 'zpx': 2, 'zpy': 2, 'izx': 2, 'izy': 2, 'rel': 2, 'abs': 3, 'abx': 3, 'aby': 3, 'ind': 3}
    def table(pc):      # JSR 8E04: a jump by A through the words behind it; as many as point into the ROM and lie before the nearest target
        t = []; p = pc + 3; end = 0x10000
        while p < end and 0x8000 <= (b(p) | b(p + 1) << 8) < 0xFFFA and len(t) < 64:
            x = b(p) | b(p + 1) << 8; t.append(x); p += 2
            if x >= p: end = min(end, x)
        return t
    memo = {}
    def body(start, stop=None):      # addresses touched directly, routines called
        if (start, stop) in memo: return memo[start, stop]
        seen = set(); todo = [start]; T = set(); C = set()
        while todo:
            p = todo.pop()
            if p in seen or p == stop or p < 0x8000: continue
            seen.add(p); o = b(p); n, m = op.get(o, '?'), mode.get(o, 'imp')
            if n == '?': continue
            x = b(p + 1) | (b(p + 2) << 8 if ln[m] == 3 else 0); q = p + ln[m]
            if n not in ('JSR', 'JMP') and m in ('zp', 'abs') and x < 0x2000: T.add(x & 0x7FF)
            elif m in ('zpx', 'zpy', 'izx'): T.update((x + i) & 255 for i in range(24))      # tables of the object slots: 22 places
            elif m in ('abx', 'aby') and x < 0x2000: T.update((x + i) & 0x7FF for i in range(256 if 0x200 <= x < 0x400 else 16 if 0x700 <= x < 0x780 else 48))
            elif m == 'izy': T.update((x, x + 1 & 255)); T.update(range(0x300, 0x6D0))
            if n == 'JSR':
                if x == 0x8E04: todo += table(p); T.update((4, 5, 6, 7)); continue      # it only uses these; its JMP (06) goes to the words of the table
                C.add(x); todo.append(q)
            elif n == 'JMP': todo += [x] if m == 'abs' else []; T.update(range(2048)) if m != 'abs' else None
            elif n in ('RTS', 'RTI', 'BRK'): pass
            elif m == 'rel': todo += [q, q + (b(p + 1) ^ 128) - 128]
            else: todo.append(q)
        memo[start, stop] = T, C; return memo[start, stop]
    def touch(start, stop=None):
        T, C = body(start, stop); T = set(T); done = set(); todo = list(C)
        while todo:
            c = todo.pop()
            if c in done: continue
            done.add(c); t, k = body(c); T |= t; todo += k
        return T, done
    first = {}
    def asks(start, c, stop=None, busy=()):      # (can the routine read c before it writes it, can it end without having written it)
        if (start, c, stop) in first: return first[start, c, stop]
        if start in busy: return False, False      # a call of itself: the other ways decide
        seen = set(); todo = [start]; rd = leave = False
        while todo:
            p = todo.pop()
            if p in seen or p < 0x8000: continue
            if p == stop: leave = True; continue
            seen.add(p); o = b(p); n, m = op.get(o, '?'), mode.get(o, 'imp')
            if n == '?': continue
            x = b(p + 1) | (b(p + 2) << 8 if ln[m] == 3 else 0); q = p + ln[m]
            if n == 'JSR':
                if x == 0x8E04: todo += table(p); continue
                a, l = asks(x, c, None, busy + (start,)); rd |= a
                if l: todo.append(q)
                continue
            if n == 'JMP': todo += [x] if m == 'abs' else []; rd |= m != 'abs'; continue
            if n in ('RTS', 'RTI'): leave = True; continue
            if n == 'BRK': continue
            st = n in ('STA', 'STX', 'STY')
            if m in ('zp', 'abs') and x == c:
                if st: continue
                rd = True; continue
            if not st and (m in ('zpx', 'zpy', 'izx') and (c - x) % 256 < 24 and c < 256 or m in ('abx', 'aby') and 0 <= c - x < 48 or m == 'izy' and (c in (x, x + 1 & 255) or 0x300 <= c < 0x6D0)): rd = True; continue
            if m == 'izy' and c in (x, x + 1 & 255): rd = True; continue
            todo += [q, q + (b(p + 1) ^ 128) - 128] if m == 'rel' else [q]
        if not busy: first[start, c, stop] = rd, leave
        return rd, leave
    top = b(0xFFFA) | b(0xFFFB) << 8; calls = touch(top)[1]
    for r in sorted((calls | set(segs)) - {0x8E04}):
        T = touch(r, segs.get(r))[0]; z = [c for c in cells if (c not in T or c in temp and not asks(r, c, segs.get(r))[0]) and c not in have.get(r, ())]
        if z: print('edrop', r, *z)
if __name__ == '__main__': main()
