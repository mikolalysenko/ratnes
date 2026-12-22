"""An original drawing of a front-loading console and its controller, as vector shapes.

Everything is placed in millimetres on the real boxes (x right, y back, z up) and projected.
"""
import math

LIGHT, TOP, SIDE = "#D9D5CC", "#E9E6DE", "#BDB8AE"
DARK, DSIDE, BLACK, RED = "#6F6B68", "#565250", "#1A1918", "#E4132B"


def solid(ox, oy, k):
    """The projection of a solid whose near left corner is at (ox, oy), at k px per mm."""
    ex, ey = (.955, .235), (.50, -.40)
    p = lambda x, y, z: (ox + k * (x * ex[0] + y * ey[0]), oy + k * (x * ex[1] + y * ey[1] - z))

    def face(pts, fill, st="none", sw=0.0, extra=""):
        return f'<polygon points="{" ".join("%.2f,%.2f" % p(*q) for q in pts)}" fill="{fill}" stroke="{st}" stroke-width="{sw}" stroke-linejoin="round" {extra}/>'
    return p, face


def console(ox, oy, k):
    W, D, H, M, I = 256, 203, 89, 40, 9  # M: where the dark base ends; I: how far it tapers in
    p, f = solid(ox, oy, k)
    front = lambda x0, x1, z0, z1, c, y=0, **a: f([(x0, y, z0), (x1, y, z0), (x1, y, z1), (x0, y, z1)], c, **a)
    top = lambda x0, x1, y0, y1, c, z=H, **a: f([(x0, y0, z), (x1, y0, z), (x1, y1, z), (x0, y1, z)], c, **a)
    b = [f([(-2, 6, -5), (W + 10, 6, -5), (W + 22, D, -5), (0, D, -5)], "#000", extra='opacity=".13"'),
         f([(I, I, 0), (W - I, I, 0), (W, 0, M), (0, 0, M)], DARK), f([(W - I, I, 0), (W - I, D - I, 0), (W, D, M), (W, 0, M)], DSIDE),
         front(0, W, M, H, LIGHT), f([(W, 0, M), (W, D, M), (W, D, H), (W, 0, H)], SIDE), top(0, W, 0, D, TOP)]
    # the black band over the top and down the front, and the ribs beside it
    b += [top(168, 206, 0, D, BLACK), front(168, 206, M, H, BLACK), f([(168, 0, M), (206, 0, M), (205, I * .75, 10), (169, I * .75, 10)], BLACK)]
    for i in range(12):
        y = 88 + i * 9.5
        b += [top(210, 250, y, y + 3.2, "#A9A49A")]
    # the door, the seam
    b += [front(10, 160, M + 3, H, "none", st="#8F8A81", sw=1.3), top(10, 160, 0, 26, "none", st="#A9A49A", sw=1.1), front(0, W, M - .8, M + .8, "#4A4644")]
    b += [front(22, 78, 58, 61, RED), front(22, 62, 53.5, 55, RED)]  # where the maker's name would be
    lean = lambda x0, x1, z0, z1, c: f([(x0, I * (1 - z0 / M), z0), (x1, I * (1 - z0 / M), z0), (x1, I * (1 - z1 / M), z1), (x0, I * (1 - z1 / M), z1)], c)
    b += [lean(30, 60, 12, 26, "#3A3735"), lean(33, 57, 15, 24, "#8B8682"), lean(68, 98, 12, 26, "#3A3735"), lean(71, 95, 15, 24, "#8B8682"), lean(18, 22, 17, 21, RED)]
    for x in (172, 190):
        b += [lean(x, x + 12, 12, 34, "#3A3735"), lean(x + 2, x + 10, 14, 32, "#0C0B0B")]
    return "".join(b), p(178, 4, 22)


def controller(ox, oy, k):
    W, D, H = 123, 53, 11
    p, f = solid(ox, oy, k)
    top = lambda x0, x1, y0, y1, c, **a: f([(x0, y0, H), (x1, y0, H), (x1, y1, H), (x0, y1, H)], c, **a)
    disc = lambda x, y, r, c: f([(x + r * math.cos(t * math.pi / 24), y + r * math.sin(t * math.pi / 24), H) for t in range(48)], c)
    b = [f([(-1, 2, -3), (W + 6, 2, -3), (W + 9, D, -3), (0, D, -3)], "#000", extra='opacity=".13"'),
         f([(0, 0, 0), (W, 0, 0), (W, 0, H), (0, 0, H)], SIDE), f([(W, 0, 0), (W, D, 0), (W, D, H), (W, 0, H)], "#A29D93"), top(0, W, 0, D, TOP), top(4, W - 4, 4, D - 10, BLACK)]
    cross = lambda r, w, c: f([(23 + x, 23 + y, H) for x, y in ((-w, -r), (w, -r), (w, -w), (r, -w), (r, w), (w, w), (w, r), (-w, r), (-w, w), (-r, w), (-r, -w), (-w, -w))], c)
    b += [cross(12, 4.6, LIGHT), cross(11, 3.7, BLACK), disc(23, 23, 2.2, "#3A3735")]
    for y0, y1 in ((37.5, 43), (31, 35.5), (24.5, 29), (4, 8)):
        b += [top(42, 72, y0, y1, "#8B8682")]
    b += [top(42, 72, 10, 22.5, LIGHT)]
    b += [top(46, 55, 14, 18, BLACK), top(59, 68, 14, 18, BLACK)]
    for x in (78, 97.5):
        b += [top(x, x + 17, 10, 27, LIGHT), disc(x + 8.5, 18.5, 6.8, RED), disc(x + 8.5, 18.9, 5.4, "#F0384C")]
    b += [top(82, 110, 34, 36.5, RED)]
    return "".join(b), p(40, D, H * .5)


def scene(w, h):
    a, (x0, y0) = console(18, 214, 1.12)
    c, (x1, y1) = controller(470, 206, 2.35)
    d = f"M{x0:.1f},{y0:.1f}C{x0 + 25:.1f},{y0 + 75:.1f} {x1 - 175:.1f},{y1 + 120:.1f} {x1 - 135:.1f},{y1 + 20:.1f}S{x1 - 20:.1f},{y1 - 50:.1f} {x1:.1f},{y1 + 2:.1f}"
    cable = f'<path d="{d}" fill="none" stroke="{BLACK}" stroke-width="6" stroke-linecap="round"/>'
    return f'<svg width="{w}" height="{h}" viewBox="0 0 {w} {h}" xmlns="http://www.w3.org/2000/svg">{a}{cable}{c}</svg>'
