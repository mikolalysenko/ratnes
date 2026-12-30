"""The waits with which ppu.s finds the dot in which the vertical blank's flag rises, as a tree.

A look at $2002 after W cycles comes 3 W dots later, and a frame has 89342 of them, so after one frame the place of
a look in the frame can have moved by ..., -5, -2, 1, 4, ... dots, and after two by ..., -4, -1, 2, 5, ... At the start
the look came 0 to 20 dots after the first that finds the flag. Each node of the tree is a wait and a look, and its two
sons are what to do if the flag was down or up. All ways are equally long, and all end 2 dots before the first."""
import functools

FRAME, WIDE, END = 89342, 21, -2
MOVES = [(3 * w - n * FRAME, w) for n in (1, 2) for w in range(n * FRAME // 3 - 8, n * FRAME // 3 + 9)]


@functools.lru_cache(None)
def solve(lo, hi, depth):
    """The wait to take when the last look was at lo..hi-1, and the two subtrees; None if there is none."""
    if depth == 1:
        fit = [w for s, w in MOVES if lo + s == END]
        return (fit[0], None, None) if hi - lo == 1 and fit else None
    for s, w in sorted(MOVES, key=lambda m: (m[1] > FRAME // 2, abs(lo + hi + 2 * m[0]))):
        a, b = lo + s, hi + s
        no = solve(a, min(b, 0), depth - 1) if a < 0 else ()
        yes = solve(max(a, 0), b, depth - 1) if b > 0 else ()
        if no is not None and yes is not None:
            return (w, no, yes)
    return None


def waits():
    """(depth, {node: cycles from look to look}); node 1 is the first, 2n and 2n + 1 follow n for down and up."""
    depth = next(d for d in range(5, 8) if solve(0, WIDE, d))
    out = {}

    def walk(n, t, left):
        if t:
            out[n] = t[0]
            walk(2 * n, t[1], left - 1)
            walk(2 * n + 1, t[2], left - 1)

    walk(1, solve(0, WIDE, depth), depth)
    for p in range(WIDE):
        n, frames = 1, 0
        for _ in range(depth):
            p += 3 * out[n] - FRAME * (2 if out[n] > FRAME // 2 else 1)
            n = 2 * n + (p >= 0)
        assert p == END
    return depth, out


if __name__ == "__main__":
    d, w = waits()
    print(d, len(w), sorted(set(w.values())), max(w))
