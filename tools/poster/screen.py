"""The example screen, held the way the console holds it (name table, attribute table, pattern
table, palettes, sprites) and drawn by the equations printed on the poster.

The scene is original. `draw` paints 2-bit pixels, `Screen` cuts them into tiles and refuses
anything the hardware could not show.
"""
import facts

RGB = facts.palette()
BG = [0x31, 0x30, 0x3C, 0x2C, 0x31, 0x2A, 0x1A, 0x17, 0x31, 0x16, 0x37, 0x07, 0x31, 0x2A, 0x17, 0x07]
SP = [0x31, 0x16, 0x30, 0x0F, 0x31, 0x0F, 0x27, 0x30]
BALL = ["..1111..", ".112211.", "11221111", "11211111", "11111113", "11111133", ".111133.", "..3333.."]
CAT = ["..1.........1...", ".121.......121..", ".1221111111221..", ".1222222222221..", "122322222322221.", "122132222132221.",
       "122222332222221.", "122222112222221.", ".1222222222221..", "..112222222211..", "...122222222111.", "..1222333222221.",
       "..122233322221..", "..122233322221..", "..12212221221...", "..1111.1111....."]


def draw():
    px = [[0] * 256 for _ in range(240)]
    pal = [[0] * 16 for _ in range(15)]

    def block(x0, y0, x1, y1, p):
        for y in range(y0 // 16, y1 // 16):
            for x in range(x0 // 16, x1 // 16):
                pal[y][x] = p

    def disc(cx, cy, r, c, lo=0, hi=240):
        for y in range(max(lo, cy - r), min(hi, cy + r)):
            for x in range(max(0, cx - r), min(256, cx + r)):
                if (x - cx + .5) ** 2 + (y - cy + .5) ** 2 < r * r:
                    px[y][x] = c

    def rect(x0, y0, x1, y1, c):
        for y in range(y0, y1):
            for x in range(x0, x1):
                px[y][x] = c
    # clouds, palette 0
    for x, y in ((40, 48), (168, 32)):
        for dx, r in ((0, 8), (12, 12), (28, 11), (40, 7)):
            disc(x + dx, y + 8, r, 2, hi=y + 14)
        for dx, r in ((0, 7), (12, 11), (28, 10), (40, 6)):
            disc(x + dx, y + 7, r, 1, hi=y + 12)
    # tree, palette 1
    block(16, 112, 96, 208, 1)
    rect(52, 168, 60, 208, 3)
    for cx, cy, r in ((56, 136, 22), (40, 152, 17), (72, 152, 17)):
        disc(cx, cy, r, 2)
    for cx, cy, r in ((52, 132, 15), (37, 149, 11), (69, 149, 11)):
        disc(cx, cy, r, 1)
    for x in range(20, 92):
        for y in range(114, 170):
            if px[y][x] == 1 and (x * 3 + y * 5) % 16 == 0 and x % 8 in (2, 3, 6):
                px[y][x] = 2
    # house, palette 2
    block(128, 96, 240, 208, 2)
    for y in range(104, 144):
        half = 16 + (y - 104)
        for x in range(184 - half, 184 + half):
            row = (y - 104) // 8
            edge = (y - 104) % 8 == 7 or (x + 4 * (row % 2)) % 8 == 0
            px[y][x] = 3 if edge else 1
    rect(140, 144, 228, 208, 2)
    for y in range(144, 208, 8):
        for x in range(140, 228):
            px[y + 7][x] = 3 if (x // 4 + y // 8) % 4 == 0 else 2
    rect(140, 144, 228, 146, 3)
    rect(176, 168, 200, 208, 3); rect(178, 170, 198, 208, 1); rect(193, 188, 196, 191, 2)
    for x in (148, 208):
        rect(x, 160, x + 16, 180, 3); rect(x + 2, 162, x + 7, 169, 0); rect(x + 9, 162, x + 14, 169, 0)
        rect(x + 2, 171, x + 7, 178, 0); rect(x + 9, 171, x + 14, 178, 0)
    # ground, palette 3
    block(0, 208, 256, 240, 3)
    rect(0, 208, 256, 240, 2)
    for y in range(208, 240):
        for x in range(256):
            row = (y - 208) // 8
            if y < 214 + (x % 8 in (1, 2, 5)) + (x % 8 == 5):
                px[y][x] = 1
            elif y >= 216 and ((y % 8) == 7 or (x + 8 * (row % 2)) % 16 == 15):
                px[y][x] = 3
    return px, pal


class Screen:
    def __init__(self):
        px, pal = draw()
        self.vram, self.chr, seen = [0] * 1024, [0] * 8192, {}

        def tile(rows, table):
            key = (table, tuple(map(tuple, rows)))
            if key not in seen:
                n = seen[key] = sum(k[0] == table for k in seen)
                assert n < 256
                for y, r in enumerate(rows):
                    for plane in (0, 1):
                        self.chr[4096 * table + 16 * n + 8 * plane + y] = sum((c >> plane & 1) << (7 - x) for x, c in enumerate(r))
            return seen[key]
        tile([[0] * 8] * 8, 0)
        for ty in range(30):
            for tx in range(32):
                self.vram[32 * ty + tx] = tile([px[8 * ty + j][8 * tx:8 * tx + 8] for j in range(8)], 0)
        for by in range(15):
            for bx in range(16):
                self.vram[0x3C0 + by // 2 * 8 + bx // 2] |= pal[by][bx] << (2 * (bx % 2) + 4 * (by % 2))
        num = lambda rows: [[0 if c == "." else int(c) for c in r] for r in rows]
        cat = num(CAT)
        self.oam = [(199, tile(num(BALL), 1), 0, 112)]
        for j in (0, 8):
            for i in (0, 8):
                self.oam.append((191 + j, tile([r[i:i + 8] for r in cat[j:j + 8]], 1), 1, 88 + i))
        self.tiles = sum(k[0] == 0 for k in seen)

    def background(self, x, y):
        """Every intermediate value of the four printed equations, scroll (0, 0)."""
        ta = 0x2000 + 32 * (y // 8) + x // 8
        T = self.vram[ta - 0x2000]
        aa = 0x23C0 + 8 * (y // 32) + x // 32
        A = self.vram[aa - 0x2000]
        sh = 2 * (x // 16 % 2) + 4 * (y // 16 % 2)
        a = (A >> sh) % 4
        pa = 16 * T + y % 8
        lo, hi, k = self.chr[pa], self.chr[pa + 8], 7 - x % 8
        c = (lo >> k & 1) + 2 * (hi >> k & 1)
        col = BG[4 * a + c] if c else BG[0]
        return dict(ta=ta, T=T, aa=aa, A=A, sh=sh, a=a, pa=pa, lo=lo, hi=hi, k=k, c=c, col=col)

    def sprite(self, x, y):
        """The first sprite number at (x, y) that is not 0, else 0."""
        for sy, t, at, sx in self.oam:
            if 0 <= y - 1 - sy < 8 and 0 <= x - sx < 8:
                p, k = 4096 + 16 * t + y - 1 - sy, 7 - (x - sx)
                c = (self.chr[p] >> k & 1) + 2 * (self.chr[p + 8] >> k & 1)
                if c:
                    return c
        return 0

    def pixel(self, x, y):
        bg = self.background(x, y)
        for sy, t, at, sx in self.oam:
            if 0 <= y - 1 - sy < 8 and 0 <= x - sx < 8:
                p, k = 4096 + 16 * t + y - 1 - sy, 7 - (x - sx)
                c = (self.chr[p] >> k & 1) + 2 * (self.chr[p + 8] >> k & 1)
                if c:
                    return SP[4 * (at & 3) + c]
        return bg["col"]


if __name__ == "__main__":
    import sys
    from PIL import Image
    s = Screen(); print("tiles", s.tiles, s.background(171, 131))
    im = Image.new("RGB", (256, 240)); im.putdata([RGB[s.pixel(x, y)] for y in range(240) for x in range(256)])
    im.resize((1024, 960), 0).save(sys.argv[1])
